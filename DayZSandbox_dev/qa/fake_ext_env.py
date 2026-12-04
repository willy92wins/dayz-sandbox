"""Extension de S-tiempo para fake_peer (prefijo env_, RPC 26102840..26102849).

Homologo offline de DSBX_QA_X_Env: verbos env_set, env_read y env_watch_start
sobre el JobMgr comun, con reloj del mundo simulado (sim_ms/sim_frame) que no
mueve peer.local_ms() (brief F0.3 S-tiempo §3, D3).
"""

import calendar
from datetime import datetime, timedelta, timezone
import math

import wire
from fake_peer import FakeExt

PREFIX = "env_"
RPC_BASE = 26102840

DATE_KEYS = ("year_n", "month_n", "day_n", "hour_n", "minute_n")
PHENOMENA = ("overcast", "fog", "rain")
ENV_SCALAR_KEYS = (
    "year_n", "month_n", "day_n", "hour_n", "minute_n", "applied_time_mult",
    "overcast_actual", "fog_actual", "rain_actual",
    "overcast_forecast", "fog_forecast", "rain_forecast",
    "weather_frozen_b", "mission_weather_b", "env_set_count_n",
    "tick_ms", "dtsum_ms", "frame", "set_tick_ms", "date_set_tick_ms",
    "conv_b", "conv_tick_ms", "conv_dtsum_ms", "conv_frame",
)
ENV_WATCH_COLS = [
    "seq_n", "row_kind_n", "frame", "tick_ms", "dtsum_ms",
    "year_n", "month_n", "day_n", "hour_n", "minute_n",
    "overcast_actual", "fog_actual", "rain_actual",
    "overcast_forecast", "fog_forecast", "rain_forecast",
    "weather_frozen_b", "mission_weather_b",
    "slice_frames_n", "slice_dur_dtsum_ms", "slice_max_dt_ms",
    "ov_min", "ov_max", "fog_min", "fog_max", "rain_min", "rain_max",
    "frozen_min_b", "mission_max_b",
    "worst_date_tick_ms", "worst_year_n", "worst_month_n", "worst_day_n",
    "worst_hour_n", "worst_minute_n",
]
_ALLOWED_SET_KEYS = frozenset(
    DATE_KEYS + PHENOMENA + ("time_mult", "interp_s", "min_dur_s", "ft_min_s", "ft_max_s")
)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _finite(val):
    return not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(float(val))


def _date_minutes(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=timezone.utc).timestamp() / 60.0


def _date_tuple(total_minutes):
    dt = _EPOCH + timedelta(minutes=int(total_minutes))
    return dt.year, dt.month, dt.day, dt.hour, dt.minute


def _validate_set_request(nums):
    """True si la solicitud env_set es valida (brief §3.2(1-3)); el peer la rechaza con bad_args."""
    if not isinstance(nums, dict) or not nums:
        return False
    for key, val in nums.items():
        if key not in _ALLOWED_SET_KEYS or not _finite(val):
            return False
    present_date = [k for k in DATE_KEYS if k in nums]
    if present_date:
        if len(present_date) != len(DATE_KEYS):
            return False
        for k in DATE_KEYS:
            if float(nums[k]) != math.floor(float(nums[k])):
                return False
        y, mo, d = int(nums["year_n"]), int(nums["month_n"]), int(nums["day_n"])
        h, mi = int(nums["hour_n"]), int(nums["minute_n"])
        if not (1970 <= y <= 2100 and 1 <= mo <= 12 and 0 <= h <= 23 and 0 <= mi <= 59):
            return False
        if not (1 <= d <= calendar.monthrange(y, mo)[1]):
            return False
    for p in PHENOMENA:
        if p in nums and not (0.0 <= float(nums[p]) <= 1.0):
            return False
    if "time_mult" in nums and not (0.0 < float(nums["time_mult"]) <= 64.0):
        return False
    for k in ("interp_s", "min_dur_s"):
        if k in nums and not (0.0 <= float(nums[k]) <= 3600.0):
            return False
    if "ft_min_s" in nums or "ft_max_s" in nums:
        ft_min = float(nums.get("ft_min_s", 60.0))
        ft_max = float(nums.get("ft_max_s", 120.0))
        if not (10.0 <= ft_min <= ft_max <= 3600.0):
            return False
    return bool(present_date) or "time_mult" in nums or any(p in nums for p in PHENOMENA)


class EnvFakeExt(FakeExt):
    def __init__(self):
        super().__init__()
        self.peer = None
        self.jobs = None
        self.sim_tick_ms = 0.0
        self.sim_frame = 0
        self.applied_time_mult = 0.0
        self.effective_mult = 0.0
        self.active_fault = ""
        self.frozen = False
        self.mission = True
        self.env_set_count = 0
        self.has_set = False
        self.last_set_tick_ms = -1.0
        self.last_set_frame = -1
        self.last_set_dtsum_ms = 0.0
        self.date_set_tick_ms = -1.0
        self.base_date_min = _date_minutes(2026, 1, 1, 0, 0)
        self.date_origin_tick_ms = 0.0
        self.conv_b = 0.0
        self.conv_tick_ms = -1.0
        self.conv_dtsum_ms = -1.0
        self.conv_frame = -1.0
        self.blip_started = False
        self.blip_restored = False
        self.blip_offset_min = 0.0
        self.ph = {
            p: {"actual": 0.0, "forecast": 0.0, "start": 0.0, "target": 0.0,
                "dur_ms": 0.0, "elapsed_ms": 0.0, "active": False}
            for p in PHENOMENA
        }
        self.buffer_row = None
        self.watch = None

    def init(self, peer, jobs):
        self.peer = peer
        self.jobs = jobs

    def handles(self, verb, role):
        return role == "server" and verb in ("env_set", "env_read", "env_watch_start")

    # ---------- lecturas del mundo simulado ----------

    def _current_date_float_min(self):
        elapsed = (self.sim_tick_ms - self.date_origin_tick_ms) / 60000.0
        return self.base_date_min + elapsed * self.effective_mult + self.blip_offset_min

    def _date_ints(self):
        return _date_tuple(math.floor(self._current_date_float_min()))

    def _expected_min(self, tick_ms):
        elapsed = (float(tick_ms) - self.date_origin_tick_ms) / 60000.0
        return self.base_date_min + elapsed * self.applied_time_mult

    def _frame_date_err_min(self, tick_ms, date_ints):
        actual_min = _date_minutes(*date_ints)
        return abs(actual_min - self._expected_min(tick_ms))

    def _readings(self):
        y, mo, d, h, mi = self._date_ints()
        return {
            "year_n": float(y), "month_n": float(mo), "day_n": float(d),
            "hour_n": float(h), "minute_n": float(mi),
            "overcast_actual": float(self.ph["overcast"]["actual"]),
            "fog_actual": float(self.ph["fog"]["actual"]),
            "rain_actual": float(self.ph["rain"]["actual"]),
            "overcast_forecast": float(self.ph["overcast"]["forecast"]),
            "fog_forecast": float(self.ph["fog"]["forecast"]),
            "rain_forecast": float(self.ph["rain"]["forecast"]),
            "weather_frozen_b": 1.0 if self.frozen else 0.0,
            "mission_weather_b": 1.0 if self.mission else 0.0,
        }

    def _snapshot(self):
        snap = self._readings()
        snap["applied_time_mult"] = float(self.applied_time_mult)
        snap["env_set_count_n"] = float(self.env_set_count)
        snap["tick_ms"] = float(self.sim_tick_ms)
        snap["dtsum_ms"] = float(self.last_set_dtsum_ms) if self.has_set else 0.0
        snap["frame"] = float(self.sim_frame)
        snap["set_tick_ms"] = float(self.last_set_tick_ms)
        snap["date_set_tick_ms"] = float(self.date_set_tick_ms)
        snap["conv_b"] = float(self.conv_b)
        snap["conv_tick_ms"] = float(self.conv_tick_ms)
        snap["conv_dtsum_ms"] = float(self.conv_dtsum_ms)
        snap["conv_frame"] = float(self.conv_frame)
        return {k: float(snap[k]) for k in ENV_SCALAR_KEYS}

    def _predicate_holds(self, readings=None):
        r = readings if readings is not None else self._readings()
        for p in PHENOMENA:
            if abs(r[f"{p}_actual"] - r[f"{p}_forecast"]) > 0.01:
                return False
        return r["weather_frozen_b"] == 1.0 and r["mission_weather_b"] == 0.0

    def _make_row(self, kind, slice_frames, slice_dur, slice_max_dt, single=True, p=None):
        r = self._readings()
        if single:
            ov_min = ov_max = r["overcast_actual"]
            fog_min = fog_max = r["fog_actual"]
            rain_min = rain_max = r["rain_actual"]
            frozen_min = r["weather_frozen_b"]
            mission_max = r["mission_weather_b"]
            worst_tick = float(self.sim_tick_ms)
            worst_date = (r["year_n"], r["month_n"], r["day_n"], r["hour_n"], r["minute_n"])
        else:
            ov_min, ov_max = p["ov_min"], p["ov_max"]
            fog_min, fog_max = p["fog_min"], p["fog_max"]
            rain_min, rain_max = p["rain_min"], p["rain_max"]
            frozen_min, mission_max = p["frozen_min"], p["mission_max"]
            if p["worst_err"] >= 0.0:
                worst_tick = p["worst_tick"]
                worst_date = p["worst_date"]
            else:
                worst_tick = float(self.sim_tick_ms)
                worst_date = (r["year_n"], r["month_n"], r["day_n"], r["hour_n"], r["minute_n"])
        values = {
            "seq_n": float(self.watch["seq"]) if self.watch else 0.0,
            "row_kind_n": float(kind),
            "frame": float(self.sim_frame),
            "tick_ms": float(self.sim_tick_ms),
            "dtsum_ms": float(self.last_set_dtsum_ms) if self.has_set else 0.0,
            "year_n": r["year_n"], "month_n": r["month_n"], "day_n": r["day_n"],
            "hour_n": r["hour_n"], "minute_n": r["minute_n"],
            "overcast_actual": r["overcast_actual"], "fog_actual": r["fog_actual"],
            "rain_actual": r["rain_actual"],
            "overcast_forecast": r["overcast_forecast"], "fog_forecast": r["fog_forecast"],
            "rain_forecast": r["rain_forecast"],
            "weather_frozen_b": r["weather_frozen_b"], "mission_weather_b": r["mission_weather_b"],
            "slice_frames_n": float(slice_frames),
            "slice_dur_dtsum_ms": float(slice_dur),
            "slice_max_dt_ms": float(slice_max_dt),
            "ov_min": float(ov_min), "ov_max": float(ov_max),
            "fog_min": float(fog_min), "fog_max": float(fog_max),
            "rain_min": float(rain_min), "rain_max": float(rain_max),
            "frozen_min_b": float(frozen_min), "mission_max_b": float(mission_max),
            "worst_date_tick_ms": float(worst_tick),
            "worst_year_n": float(worst_date[0]), "worst_month_n": float(worst_date[1]),
            "worst_day_n": float(worst_date[2]), "worst_hour_n": float(worst_date[3]),
            "worst_minute_n": float(worst_date[4]),
        }
        return [values[c] for c in ENV_WATCH_COLS], r

    def _new_p(self, tick_ms, dtsum_ms, frame):
        return {
            "start_tick": float(tick_ms), "start_dtsum": float(dtsum_ms),
            "cut_frame": float(frame), "frames": 0, "max_dt": 0.0,
            "ov_min": 1e9, "ov_max": -1e9, "fog_min": 1e9, "fog_max": -1e9,
            "rain_min": 1e9, "rain_max": -1e9, "frozen_min": 1.0, "mission_max": 0.0,
            "worst_err": -1.0, "worst_tick": float(tick_ms), "worst_date": self._date_ints(),
        }

    def _emit(self, kind, slice_frames, slice_dur, slice_max_dt, single=True, p=None):
        if self.watch is None:
            return False
        vals, readings = self._make_row(kind, slice_frames, slice_dur, slice_max_dt, single=single, p=p)
        vals[0] = float(self.watch["seq"])
        ok = self.jobs.append_row(self.watch["job_id"], vals, [])
        if ok:
            self.watch["seq"] += 1
            self.watch["last_readings"] = readings
        return ok

    # ---------- verbos ----------

    def on_start_op(self, op, args_unpacked, raw_args):
        verb = op["verb"]
        if verb == "env_set":
            return self._op_env_set(op, args_unpacked)
        if verb == "env_read":
            return self._op_env_read(args_unpacked)
        if verb == "env_watch_start":
            return self._op_watch_start(op, args_unpacked)
        return ("rejected", "unknown_verb", wire.empty_payload())

    def _op_env_set(self, op, args_unpacked):
        nums = args_unpacked["num"]
        if not _validate_set_request(nums):
            return ("rejected", "bad_args", wire.empty_payload())
        if not self.peer.lease_valid():
            return ("error", "lease_expired", wire.empty_payload())
        fault = op.get("qa_fault", "")
        interp_s = float(nums.get("interp_s", 0.0))
        self.env_set_count += 1
        self.has_set = True
        self.active_fault = fault
        self.last_set_tick_ms = float(self.sim_tick_ms)
        self.last_set_frame = int(self.sim_frame)
        self.last_set_dtsum_ms = 0.0
        self.frozen = True
        self.mission = False
        self.blip_started = False
        self.blip_restored = False
        self.blip_offset_min = 0.0
        if all(k in nums for k in DATE_KEYS):
            self.base_date_min = _date_minutes(
                int(nums["year_n"]), int(nums["month_n"]), int(nums["day_n"]),
                int(nums["hour_n"]), int(nums["minute_n"]),
            )
            self.date_origin_tick_ms = float(self.sim_tick_ms)
            self.date_set_tick_ms = float(self.sim_tick_ms)
        if "time_mult" in nums:
            self.applied_time_mult = float(nums["time_mult"])
            self.effective_mult = 12.0 if fault == "time_drift" else float(nums["time_mult"])
        for p in PHENOMENA:
            if p not in nums:
                continue
            val = float(nums[p])
            state = self.ph[p]
            state["forecast"] = val
            eff_interp = 600.0 if fault == f"forecast_only_{p}" else interp_s
            if eff_interp <= 0.0:
                state["actual"] = val
                state["active"] = False
            else:
                state["start"] = state["actual"]
                state["target"] = val
                state["dur_ms"] = eff_interp * 1000.0
                state["elapsed_ms"] = 0.0
                state["active"] = True
        if self._predicate_holds():
            self.conv_b = 1.0
            self.conv_tick_ms = float(self.sim_tick_ms)
            self.conv_dtsum_ms = 0.0
            self.conv_frame = float(self.sim_frame)
            kind = 1.0
        else:
            self.conv_b = 0.0
            self.conv_tick_ms = -1.0
            self.conv_dtsum_ms = -1.0
            self.conv_frame = -1.0
            kind = 0.0
        snap = self._snapshot()
        # Fila del frame del env_set (brief §3.2(6) y watch(2)): seq_n=0 del futuro trabajo.
        saved_watch = self.watch
        self.watch = {"seq": 0}
        vals, readings = self._make_row(kind, 1.0, 0.0, 0.0, single=True)
        self.watch = saved_watch
        self.buffer_row = (vals, readings)
        return ("done", "", wire.pack_payload(scalars_num=snap))

    def _op_env_read(self, args_unpacked):
        nums = args_unpacked["num"]
        for key, val in nums.items():
            if key != "sim_dt_ms" or not _finite(val) or float(val) < 0.0:
                return ("rejected", "bad_args", wire.empty_payload())
        sim_dt = float(nums.get("sim_dt_ms", 0.0))
        remaining = sim_dt
        while remaining > 0.0:
            step = min(100.0, remaining)
            self.on_tick(step / 1000.0)
            remaining -= step
        return ("done", "", wire.pack_payload(scalars_num=self._snapshot()))

    def _op_watch_start(self, op, args_unpacked):
        nums = args_unpacked["num"]
        for key, val in nums.items():
            if key not in ("duration_ms", "sample_step_ms", "converge_budget_ms", "sim_run_ms"):
                return ("rejected", "bad_args", wire.empty_payload())
            if not _finite(val):
                return ("rejected", "bad_args", wire.empty_payload())
        if "duration_ms" not in nums or "sample_step_ms" not in nums:
            return ("rejected", "bad_args", wire.empty_payload())
        duration_ms = float(nums["duration_ms"])
        sample_step_ms = float(nums["sample_step_ms"])
        budget_ms = float(nums.get("converge_budget_ms", 1000.0))
        sim_run_ms = float(nums.get("sim_run_ms", 0.0))
        if duration_ms <= 0.0 or sample_step_ms <= 0.0 or budget_ms <= 0.0 or sim_run_ms < 0.0:
            return ("rejected", "bad_args", wire.empty_payload())
        if not self.peer.lease_valid():
            return ("error", "lease_expired", wire.empty_payload())
        job_id = op["op_id"]
        err = self.jobs.start_job(
            self, job_id, "env", list(ENV_WATCH_COLS), [], 4, 4096, 900000.0, "stop"
        )
        if err != "":
            return ("rejected", err, wire.empty_payload())
        self.watch = {
            "job_id": job_id, "duration_ms": duration_ms, "sample_step_ms": sample_step_ms,
            "budget_ms": budget_ms, "seq": 0, "phase2": False, "timeout_done": False,
            "event_n": 0, "p": None, "last_readings": None,
        }
        if self.buffer_row is not None:
            vals, readings = self.buffer_row
            vals = list(vals)
            vals[0] = 0.0
            if self.jobs.append_row(job_id, vals, []):
                self.watch["seq"] = 1
                self.watch["last_readings"] = readings
            seq0_kind = float(vals[1])
        else:
            self._emit(1.0 if self.conv_b == 1.0 else 0.0, 1.0, 0.0, 0.0, single=True)
            seq0_kind = 1.0 if self.conv_b == 1.0 else 0.0
        if seq0_kind == 1.0:
            self.watch["phase2"] = True
            conv_dtsum = float(self.conv_dtsum_ms) if self.conv_b == 1.0 else 0.0
            self.watch["p"] = self._new_p(self.sim_tick_ms, conv_dtsum, self.last_set_frame)
            # La primera rodaja se mide desde CONV (frame y dtsum del env_set convergido).
            if self.buffer_row is not None:
                brow = self.buffer_row[0]
                self.watch["p"] = self._new_p(float(brow[3]), float(brow[4]), float(brow[2]))
        if sim_run_ms > 0.0:
            steps = 0
            max_steps = int(sim_run_ms / 100.0) + 200
            while self.jobs.get_state(job_id) == "running" and steps < max_steps:
                self.on_tick(0.1)
                steps += 1
                if steps > int(sim_run_ms / 100.0) and self.jobs.get_state(job_id) != "running":
                    break
        return ("done", "", self.jobs.fill_start_read(job_id, "env"))

    # ---------- avance por frame ----------

    def on_tick(self, timeslice_s):
        dt_ms = float(timeslice_s) * 1000.0
        self.sim_tick_ms += dt_ms
        self.sim_frame += 1
        if self.has_set:
            self.last_set_dtsum_ms += dt_ms
        for state in self.ph.values():
            if state["active"]:
                state["elapsed_ms"] += dt_ms
                frac = min(1.0, state["elapsed_ms"] / state["dur_ms"]) if state["dur_ms"] > 0.0 else 1.0
                state["actual"] = state["start"] + (state["target"] - state["start"]) * frac
                if frac >= 1.0:
                    state["active"] = False
        watch_running = (
            self.watch is not None and self.jobs is not None
            and self.jobs.get_state(self.watch["job_id"]) == "running"
        )
        # Efecto time_blip (brief §3.2 watch(3)): SetDate +10 min a los 5 s y restauracion a los 10 s.
        if self.has_set and self.active_fault == "time_blip":
            if watch_running and self.jobs.is_deadman_tripped(self.watch["job_id"]):
                self.jobs.end_job(self.watch["job_id"], "failed", "lease_expired")
                return
            if not self.blip_started and self.last_set_dtsum_ms >= 5000.0:
                self.blip_started = True
                self.blip_offset_min = 10.0
            if not self.blip_restored and self.last_set_dtsum_ms >= 10000.0:
                self.blip_restored = True
                self.blip_offset_min = 0.0
        if self.has_set and self.conv_b == 0.0 and self._predicate_holds():
            self.conv_b = 1.0
            self.conv_tick_ms = float(self.sim_tick_ms)
            self.conv_dtsum_ms = float(self.last_set_dtsum_ms)
            self.conv_frame = float(self.sim_frame)
        if not watch_running:
            return
        w = self.watch
        if self.jobs.is_deadman_tripped(w["job_id"]):
            self.jobs.end_job(w["job_id"], "failed", "lease_expired")
            return
        readings = self._readings()
        if not w["phase2"]:
            if self.conv_b == 1.0:
                self._emit(1.0, 1.0, 0.0, dt_ms, single=True)
                w["phase2"] = True
                w["p"] = self._new_p(self.sim_tick_ms, self.last_set_dtsum_ms, self.sim_frame)
                return
            if not w["timeout_done"] and (
                float(self.sim_tick_ms) - float(self.last_set_tick_ms) > w["budget_ms"]
                or float(self.last_set_dtsum_ms) > w["budget_ms"]
            ):
                self._emit(2.0, 1.0, dt_ms, dt_ms, single=True)
                w["timeout_done"] = True
                w["phase2"] = True
                w["p"] = self._new_p(self.sim_tick_ms, self.last_set_dtsum_ms, self.sim_frame)
                return
            return
        p = w["p"]
        p["frames"] += 1
        p["max_dt"] = max(p["max_dt"], dt_ms)
        p["ov_min"] = min(p["ov_min"], readings["overcast_actual"])
        p["ov_max"] = max(p["ov_max"], readings["overcast_actual"])
        p["fog_min"] = min(p["fog_min"], readings["fog_actual"])
        p["fog_max"] = max(p["fog_max"], readings["fog_actual"])
        p["rain_min"] = min(p["rain_min"], readings["rain_actual"])
        p["rain_max"] = max(p["rain_max"], readings["rain_actual"])
        p["frozen_min"] = min(p["frozen_min"], readings["weather_frozen_b"])
        p["mission_max"] = max(p["mission_max"], readings["mission_weather_b"])
        date_ints = self._date_ints()
        err = self._frame_date_err_min(float(self.sim_tick_ms), date_ints)
        if err > p["worst_err"]:
            p["worst_err"] = err
            p["worst_tick"] = float(self.sim_tick_ms)
            p["worst_date"] = date_ints
        # Fila EVENT sin reiniciar p_* (brief §3.2 watch(3)).
        last = w["last_readings"]
        if last is not None and w["event_n"] < 64:
            date_changed = any(
                readings[k] != last[k] for k in ("year_n", "month_n", "day_n", "hour_n", "minute_n")
            )
            weather_changed = any(
                abs(readings[f"{ph}_actual"] - last[f"{ph}_actual"]) > 0.005 for ph in PHENOMENA
            )
            flags_changed = (
                readings["weather_frozen_b"] != last["weather_frozen_b"]
                or readings["mission_weather_b"] != last["mission_weather_b"]
            )
            if weather_changed or flags_changed or (date_changed and err > 0.5):
                if self._emit(4.0, 1.0, dt_ms, dt_ms, single=True):
                    w["event_n"] += 1
        origin_tick = float(self.conv_tick_ms) if self.conv_b == 1.0 else float(self.last_set_tick_ms)
        origin_dtsum = float(self.conv_dtsum_ms) if self.conv_b == 1.0 else 0.0
        if (
            float(self.last_set_dtsum_ms) - origin_dtsum >= w["duration_ms"]
            and float(self.sim_tick_ms) - origin_tick >= w["duration_ms"]
        ):
            slice_frames = float(self.sim_frame) - float(p["cut_frame"])
            slice_dur = float(self.last_set_dtsum_ms) - float(p["start_dtsum"])
            self._emit(5.0, slice_frames, slice_dur, float(p["max_dt"]), single=False, p=p)
            self.jobs.end_job(w["job_id"], "done", "")
            return
        if float(self.last_set_dtsum_ms) - float(p["start_dtsum"]) >= w["sample_step_ms"]:
            slice_frames = float(self.sim_frame) - float(p["cut_frame"])
            slice_dur = float(self.last_set_dtsum_ms) - float(p["start_dtsum"])
            self._emit(3.0, slice_frames, slice_dur, float(p["max_dt"]), single=False, p=p)
            w["p"] = self._new_p(self.sim_tick_ms, self.last_set_dtsum_ms, self.sim_frame)

    def on_job_end(self, job_id, state, reason):
        if self.watch is not None and self.watch["job_id"] == job_id:
            self.watch = None

    def on_shutdown(self):
        self.watch = None


def create_ext(peer, jobs):
    ext = EnvFakeExt()
    ext.init(peer, jobs)
    return ext

