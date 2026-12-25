"""Extension DSBX_QA_X_Take para fake_peer (prefijo take_, RPC 26102850..26102859).

Homologo Python de la extension Enforce de S-toma. Modela una toma completa en tiempo real sobre
el mundo simulado: preparacion de escena, armado con GO (rpc o common_time), despacho de actores,
observadores crudos de servidor y cliente, parada web o por tecla, proteccion del director y
limpieza al vencer el lease. Las filas llevan el esquema del contrato del evaluador (v1..v11,
row_kind, subject_id, state_or_origin) y los relojes del propio peer.

La coordinacion servidor->cliente usa las RPC UDP del fake_peer (26102850/51): el servidor envia
el GO y la parada al cliente, que las refleja en su watch. El `qa_fault` del mutante llega en la
orden `take_arm` y se aplica solo a la toma objetivo.
"""

import json
import math
from pathlib import Path

import wire
from fake_peer import FakeExt

PREFIX = "take_"
RPC_BASE = 26102850
RPC_GO = RPC_BASE
RPC_STOP = RPC_BASE + 1
RPC_CAM_EARLY = RPC_BASE + 2  # solo el mutante fase_muestreo_desplazada

FIX_DIR = Path(__file__).resolve().parent / "fixtures"
try:
    FIXTURE = json.loads((FIX_DIR / "s_toma_fixture.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    FIXTURE = {}

SRV_NCOL = ("srv_frame", "srv_tick_ms", "dtsum_ms", "take_dtsum_ms",
            "v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8", "v9", "v10", "v11")
SRV_SCOL = ("row_kind", "subject_id", "state_or_origin")
CLI_NCOL = ("cli_frame", "cli_tick_ms", "dtsum_ms", "take_dtsum_ms",
            "sandbox_cam_active_b", "hud_hidden_b", "quickbar_hide_flag_b", "quickbar_widget_visible_b",
            "cam_x_m", "cam_y_m", "cam_z_m", "cam_yaw_deg", "cam_pitch_deg", "cam_fov_deg",
            "ack_req_epoch_n", "ack_cur_epoch_n", "aux_n")
CLI_SCOL = ("row_kind", "detail", "ack_req_take_id", "ack_req_state", "ack_req_origin",
            "ack_resp_class", "ack_cur_take_id", "ack_cur_state", "ack_cur_origin")
BIND_NCOL = ("alt_idx",)
BIND_SCOL = ("action_name", "key_name")
B6_NCOL = ("x_m", "y_m", "z_m")
B6_SCOL = ("actor_id", "real_class", "slot_name", "item_class")

PAGE_SIZE = 4
MAX_ROWS = 8192
WATCH_MAX_MS = 120000.0

SERVER_VERBS = frozenset({
    "take_scene_prep", "take_srv_observe_start", "take_arm", "take_clock_ping", "take_stop",
})
CLIENT_VERBS = frozenset({
    "take_cam_prep", "take_cli_watch_start", "take_key_op", "take_clock_ping", "take_stop",
})

TAKE_STOP_ACTION = "UADsbxQaTakeStop"
CANDIDATES = ("kF9", "kF10", "kBackslash", "kRBracket")
DEFAULT_KEY = "kF9"
BUILD_VERSION = "1.30.164200"

LOOK_EPS_DEG = 0.5
PLAYER_YAW = 10.0
LOOK_YAW = 14.5

ACTOR1_SPEED = 1.5
ACTOR1_MOVE_MS = 2500.0


def _r3(v):
    return round(float(v), 3)


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise ValueError("not_a_number")
    return float(v)


def _catmull(p0, p1, p2, p3, u):
    u2 = u * u
    u3 = u2 * u
    return 0.5 * (2.0 * p1 + (-p0 + p2) * u + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u2
                  + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u3)


def _path_at(t_ms):
    path = FIXTURE.get("camera_path") or {}
    kfs = sorted(path.get("keyframes") or [], key=lambda k: float(k["t_ms"]))
    if not kfs:
        return [7500.0, 17.4, 7500.0], 0.0, -6.0, 0.75
    if t_ms <= float(kfs[0]["t_ms"]):
        k = kfs[0]
        return list(k["pos_m"]), float(k["yaw_deg"]), float(k["pitch_deg"]), float(k["fov_deg"])
    if t_ms >= float(kfs[-1]["t_ms"]):
        k = kfs[-1]
        return list(k["pos_m"]), float(k["yaw_deg"]), float(k["pitch_deg"]), float(k["fov_deg"])
    i = 0
    for j in range(len(kfs) - 1):
        if float(kfs[j]["t_ms"]) <= t_ms <= float(kfs[j + 1]["t_ms"]):
            i = j
            break
    k1, k2 = kfs[i], kfs[i + 1]
    k0 = kfs[i - 1] if i > 0 else k1
    k3 = kfs[i + 2] if i + 2 < len(kfs) else k2
    dt = float(k2["t_ms"]) - float(k1["t_ms"])
    u = (t_ms - float(k1["t_ms"])) / dt if dt > 0 else 0.0
    pos = [_catmull(float(k0["pos_m"][c]), float(k1["pos_m"][c]), float(k2["pos_m"][c]),
                    float(k3["pos_m"][c]), u) for c in range(3)]
    yaw = _catmull(float(k0["yaw_deg"]), float(k1["yaw_deg"]), float(k2["yaw_deg"]), float(k3["yaw_deg"]), u)
    pitch = _catmull(float(k0["pitch_deg"]), float(k1["pitch_deg"]), float(k2["pitch_deg"]),
                     float(k3["pitch_deg"]), u)
    fov = _catmull(float(k0["fov_deg"]), float(k1["fov_deg"]), float(k2["fov_deg"]), float(k3["fov_deg"]), u)
    return pos, yaw, pitch, fov


def _dist3(a, b):
    return math.sqrt(sum((float(a[i]) - float(b[i])) ** 2 for i in range(3)))


class TakeFakeExt(FakeExt):
    def __init__(self):
        self.peer = None
        self.jobs = None
        self.role = "server"
        self.seq = 0
        self.pings = 0
        self.keys = 0
        self.takes = {}
        self.srv_obs = {}
        self.cli_watch = {}
        self.arms = {}
        self.epoch = 1
        self.state_seq = 1
        self.director_id = "dir_main"
        self.director_uid = "qa-uid-dir-main"
        self._exp_cache = None
        self._last_frame = -1
        self._cli_last_frame = -1

    # ------------------------------------------------------------------ ciclo de vida
    def init(self, peer, jobs):
        self.peer = peer
        self.jobs = jobs
        self.role = str(getattr(peer, "role", "server"))

    def handles(self, verb, role):
        if role == "server":
            return verb in SERVER_VERBS
        if role == "client":
            return verb in CLIENT_VERBS
        return False

    # ------------------------------------------------------------------ utilidades
    def _now(self):
        return self.peer.local_ms()

    def _tick(self):
        return self._now()

    def _exp_stamp(self):
        if self._exp_cache is None:
            import s3_eval
            try:
                self._exp_cache = s3_eval.compute_exp_stamp_at_commit(self.peer.git_head)
            except Exception:
                self._exp_cache = ""
        return self._exp_cache

    def _observer_fields(self):
        return {"observer_stamp": self.peer.resolve_probe_ver(),
                "adapter_ver": "dsbx-qa-exp1+" + self._exp_stamp()}

    def _lease_ms(self):
        try:
            return float(getattr(self.peer, "lease_ms", 3000.0))
        except (AttributeError, TypeError, ValueError):
            return 3000.0

    def _new_take(self, take_id):
        t = self.takes.get(take_id)
        if t is None:
            t = {
                "take_id": take_id, "mode": "rpc", "fault": "", "epoch": self.epoch,
                "allow_pre": 1.0, "arm_tick": 0.0, "arm_frame": 0, "sched_srv": 0.0,
                "sched_cli": 0.0, "go_send_tick": 0.0, "disp_tick": 0.0, "go_emitted": False,
                "disp_emitted": False, "stop_tick": 0.0, "term_origin": "", "state": "idle",
                "go_delay_ms": 0.0, "stop_inject": "none", "arm_jid": "", "srv_jid": "",
                "cli_jid": "", "terminal_emitted": False, "cleanup_emitted": False,
                "lease_term": False, "cam_loaded": False, "path_hash": "", "ui_blocker": "",
                "go_deliver_tick": 0.0, "go_recv_tick": 0.0, "seq_rod": 0, "seq_par": 0,
                "actor1_lag": 0.0, "actor2_lag": 0.0, "actor2_disp_lag": 0.0,
                "cam_advance": 0.0, "cam_dev": None, "drop_cam_window": None,
                "no_restore": False, "pending_not_cancelled": False,
                "actor1_pos": None, "last_srv_frame": -1, "last_cli_frame": -1,
                "q4_done": False, "melee_done": False, "rpc_go_sent": False,
                "rpc_stop_sent": False, "restart_done": False,
            }
            self.takes[take_id] = t
        return t

    def _take_by_id(self, take_id):
        return self.takes.get(take_id)

    # ------------------------------------------------------------------ filas
    def _srv_nums(self, t, tick, kind, subj="", so="", v1=0.0, v2=0.0, v3=0.0, v4=0.0,
                  v5=0.0, v6=0.0, v7=0.0, v8=0.0, v9=0.0, v10=0.0, v11=0.0, frame=None):
        frame = self.peer.frame if frame is None else int(frame)
        disp = float(t.get("disp_tick") or 0.0)
        dtsum = float(tick)
        take_dt = (tick - disp) if disp else 0.0
        return ([frame, _r3(tick), _r3(dtsum), _r3(take_dt),
                 _r3(v1), _r3(v2), _r3(v3), _r3(v4), _r3(v5), _r3(v6), _r3(v7),
                 _r3(v8), _r3(v9), _r3(v10), _r3(v11)],
                [kind, subj, so])

    def _cli_nums(self, t, tick, kind, detail="", sandbox=0.0, hud=0.0, quick=0.0, widget=1.0,
                  pos=None, yaw=PLAYER_YAW, pitch=-6.0, fov=0.75, req_epoch=0.0, cur_epoch=0.0,
                  aux=0.0, req_tid="", req_state="", req_origin="", resp_class="",
                  cur_tid="", cur_state="", cur_origin="", frame=None):
        frame = self.peer.frame if frame is None else int(frame)
        # El reloj de toma arranca con la camara; con el mutante de fase, antes que el GO.
        go_del = float(t.get("cam_start_tick") or t.get("go_deliver_tick") or 0.0)
        dtsum = float(tick)
        take_dt = (tick - go_del) if go_del else 0.0
        pos = pos or [7500.0, 17.4, 7500.0]
        return ([frame, _r3(tick), _r3(dtsum), _r3(take_dt),
                 int(sandbox), int(hud), int(quick), int(widget),
                 _r3(pos[0]), _r3(pos[1]), _r3(pos[2]), _r3(yaw), _r3(pitch), _r3(fov),
                 _r3(req_epoch), _r3(cur_epoch), int(aux)],
                [kind, detail, req_tid, req_state, req_origin, resp_class, cur_tid, cur_state, cur_origin])

    def _append_srv(self, jid, t, tick, kind, **kw):
        n, s = self._srv_nums(t, tick, kind, **kw)
        self.jobs.append_row(jid, n, s)

    def _append_cli(self, jid, t, tick, kind, **kw):
        n, s = self._cli_nums(t, tick, kind, **kw)
        self.jobs.append_row(jid, n, s)

    # ------------------------------------------------------------------ ordenes de servidor
    def on_start_op(self, op, args_unpacked, raw_args):
        verb = op["verb"]
        strs = args_unpacked["str"]
        nums = args_unpacked["num"]
        if verb == "take_stop":
            return self._stop(args_unpacked)
        if not self.peer.lease_valid():
            return ("error", "lease_expired", wire.empty_payload())
        if verb == "take_scene_prep":
            return self._scene_prep(op, strs, nums)
        if verb == "take_cam_prep":
            return self._cam_prep(op, strs, nums)
        if verb == "take_srv_observe_start":
            return self._observe_start("server", op, strs, nums)
        if verb == "take_cli_watch_start":
            return self._observe_start("client", op, strs, nums)
        if verb == "take_arm":
            return self._arm(op, strs, nums)
        if verb == "take_clock_ping":
            self.pings += 1
            return ("done", "", wire.pack_payload(
                scalars_str={"state": "pong", "peer": self.role, "peer_role": self.role,
                             "observer_stamp": self.peer.resolve_probe_ver()},
                scalars_num={"tick_ms": _r3(self._tick()), "peer_tick_ms": _r3(self._tick()),
                             "peer_frame": self.peer.frame, "frame": self.peer.frame,
                             "dtsum_ms": _r3(self._tick()), "lease_ms": self._lease_ms(),
                             "last_ok_poll_ms": _r3(self._now())},
            ))
        if verb == "take_key_op":
            return self._key_op(strs, op.get("qa_fault", ""))
        return ("rejected", "unknown_verb", wire.empty_payload())

    def _scene_prep(self, op, strs, nums):
        take_id = strs.get("take_id", "")
        action = strs.get("op", "")
        if action not in ("apply", "reset", "observe", "revert", "verify", "status", "perturb_fixture",
                          "set_director", "restart_epoch", "release_held_ack"):
            return ("rejected", "bad_args", wire.empty_payload())
        t = self._new_take(take_id) if take_id else None
        if action == "reset" and t is not None:
            t["state"] = "reverted"
            t["allow_pre"] = 1.0
        if action == "set_director":
            self.director_id = strs.get("director_id", self.director_id)
            self.director_uid = strs.get("director_engine_uid", self.director_uid)
        if action == "restart_epoch":
            self.epoch += 1
            if t is not None:
                t["epoch"] = self.epoch
                t["state"] = "idle"
        if action == "apply" and t is not None:
            t["allow_pre"] = _num(nums.get("director_allow_dmg_pre_b", 1.0))
            t["state"] = "applied"
        if action == "verify" and t is not None:
            t["state"] = "verified"
        obs = self._observer_fields()
        b6_rows = []
        if action == "observe":
            for actor in FIXTURE.get("actors", []):
                mark = actor.get("mark_pos_m") or [0.0, 0.0, 0.0]
                for w in actor.get("wardrobe", []):
                    b6_rows.append({
                        "x_m": float(mark[0]), "y_m": float(mark[1]), "z_m": float(mark[2]),
                        "actor_id": actor["actor_id"], "real_class": actor["real_class"],
                        "slot_name": w["slot_name"], "item_class": w["item_class"],
                    })
        payload = wire.pack_payload(
            scalars_str={
                "take_id": take_id, "state": t["state"] if t else "reverted",
                "active_take_id": take_id, "take_state": t["state"] if t else "parada",
                "take_origin": "rpc", "director_id": self.director_id,
                "director_engine_uid": self.director_uid, "reg_engine_uid": self.director_uid,
                "sender_engine_uid": self.director_uid, "payload_sender_id": self.director_id,
                "adapter_ver": obs["adapter_ver"], "observer_stamp": obs["observer_stamp"],
                "err": "",
            },
            scalars_num={
                "tick_ms": _r3(self._tick()), "frame": self.peer.frame,
                "director_allow_dmg_pre_b": (t["allow_pre"] if t else 1.0),
                "actor_capable_b": 1.0, "director_present_b": 1.0, "spawn_infected_b": 1.0,
                "applied_b": 1.0 if action in ("apply", "verify") else 0.0,
                "scene_ok_b": 1.0, "observer_ok_b": 1.0,
                "director_allow_dmg_b": (t["allow_pre"] if t else 1.0),
                "director_health": 1.0, "director_alive_b": 1.0, "director_in_block_b": 0.0,
                "pending_cues_n": 2.0, "exp_emote_req_id_n": 0.0, "future_cues_fired_n": 0.0,
                "srv_key_rpc_recv_n": float(self.keys), "srv_key_rpc_rejected_n": 0.0,
                "transitions_n": float(1 if t and t.get("terminal_emitted") else 0),
                "restorations_n": float(1 if t and t.get("terminal_emitted") else 0),
                "ack_sent_n": float(1 if t and t.get("rpc_stop_sent") else 0),
                "held_acks_n": 0.0, "srv_epoch": float(self.epoch),
                "last_ok_poll_ms": _r3(self._now()), "lease_ms": self._lease_ms(),
                "term_frame": float(t.get("arm_frame", 0) if t else 0),
                "term_tick_ms": _r3(t.get("stop_tick", 0.0) if t else 0.0),
                "term_lease_age_ms": 0.0,
                "restore_frame": float(t.get("arm_frame", 0) if t else 0),
                "cleanup_end_frame": float(t.get("arm_frame", 0) if t else 0),
                "world_props_n": 2.0, "world_actors_n": float(len(FIXTURE.get("actors", []))),
            },
            num_cols=B6_NCOL if action == "observe" else None,
            str_cols=B6_SCOL if action == "observe" else None,
            row_dicts=b6_rows if action == "observe" else None,
        )
        return ("done", "", payload)

    def _cam_prep(self, op, strs, nums):
        action = strs.get("op", "")
        take_id = strs.get("take_id", "")
        if action not in ("load_path", "clear_path", "set_cache", "set_ui_blocker", "hold_next_go",
                          "release_held_go", "deliver_stale_msg", "reactivate_cam", "set_sender_id",
                          "set_go_delay", "status", "reset"):
            return ("rejected", "bad_args", wire.empty_payload())
        t = self._new_take(take_id) if take_id else None
        if action == "load_path":
            path_hash = strs.get("path_hash", "")
            if not path_hash:
                return ("rejected", "bad_args", wire.empty_payload())
            if t is not None:
                t["cam_loaded"] = True
                t["path_hash"] = path_hash
        elif action in ("clear_path", "reset"):
            if t is not None:
                t["cam_loaded"] = False
                t["path_hash"] = ""
        elif action == "set_ui_blocker":
            if t is not None:
                t["ui_blocker"] = strs.get("ui_blocker", "")
        elif action == "set_go_delay":
            if t is not None:
                t["go_delay_ms"] = _num(nums.get("go_delay_ms", 0.0))
        elif action == "deliver_stale_msg":
            pass
        elif action == "reactivate_cam":
            if t is not None:
                t["cam_loaded"] = True
        elif action == "set_cache":
            if t is not None:
                t["epoch"] = int(nums.get("cached_epoch", t["epoch"]))
        obs = self._observer_fields()
        payload = wire.pack_payload(
            scalars_str={
                "take_id": take_id, "state": "loaded" if (t and t.get("cam_loaded")) else "reset",
                "path_hash": (t or {}).get("path_hash", ""),
                "loaded_path_hash": (t or {}).get("path_hash", ""),
                "cli_cached_take_id": take_id, "cli_cached_state": (t or {}).get("state", "parada"),
                "cli_cached_origin": "rpc", "cli_cached_director_id": self.director_id,
                "pending_stop_take_id": "", "adapter_ver": obs["adapter_ver"],
                "observer_stamp": obs["observer_stamp"],
            },
            scalars_num={
                "tick_ms": _r3(self._tick()), "frame": self.peer.frame,
                "cam_ready_b": 1.0 if (t and t.get("cam_loaded")) else 0.0,
                "cam_loaded_b": 1.0 if (t and t.get("cam_loaded")) else 0.0,
                "sandbox_cam_active_b": 1.0 if (t and t.get("state") in ("armed", "running")) else 0.0,
                "hud_hidden_b": 1.0 if (t and t.get("state") in ("armed", "running")) else 0.0,
                "quickbar_hidden_b": 1.0 if (t and t.get("state") in ("armed", "running")) else 0.0,
                "quickbar_hide_flag_b": 1.0 if (t and t.get("state") in ("armed", "running")) else 0.0,
                "quickbar_widget_visible_b": 0.0 if (t and t.get("state") in ("armed", "running")) else 1.0,
                "menu_open_b": 1.0 if (t and t.get("ui_blocker") == "menu") else 0.0,
                "chat_open_b": 1.0 if (t and t.get("ui_blocker") == "chat") else 0.0,
                "pending_stop_b": 0.0, "late_go_ignored_n": 0.0, "stale_msg_ignored_n": 0.0,
                "cli_cached_epoch": float(self.epoch), "last_ok_poll_ms": _r3(self._now()),
                "lease_ms": self._lease_ms(), "cam_yaw_deg": PLAYER_YAW, "cam_pitch_deg": -6.0,
                "go_delay_ms": (t or {}).get("go_delay_ms", 0.0),
                "safety_exit_frame": 0.0, "safety_lease_age_ms": 0.0,
                "cli_state_seq": float(self.state_seq), "cli_state_recv_tick_ms": 0.0,
                "input_id": 77.0,
            },
        )
        return ("done", "", payload)

    def _observe_start(self, role, op, strs, nums):
        take_id = strs.get("take_id", "")
        watch_ms = _num(nums.get("watch_ms", 30000.0))
        if watch_ms <= 0.0:
            return ("rejected", "bad_args", wire.empty_payload())
        jid = op["op_id"]
        ncols = SRV_NCOL if role == "server" else CLI_NCOL
        scols = SRV_SCOL if role == "server" else CLI_SCOL
        err = self.jobs.start_job(self, jid, "take:" + role, list(ncols), list(scols), PAGE_SIZE,
                                  MAX_ROWS, max(WATCH_MAX_MS, watch_ms + 10000.0), "continue")
        if err:
            return ("rejected", err, wire.empty_payload())
        t = self._new_take(take_id) if take_id else self._new_take("segment")
        if take_id:
            if role == "server":
                t["srv_jid"] = jid
            else:
                t["cli_jid"] = jid
        if role == "server":
            self.srv_obs[jid] = (take_id, t)
        else:
            self.cli_watch[jid] = (take_id, t)
        # Primera fila cruda para que el trabajo no arranque vacio.
        if role == "server":
            self._emit_srv_observer(t, jid, self._tick(), quiet=True)
        else:
            self._emit_cli_frame(t, jid, self._tick(), active=False)
        return ("done", "", self.jobs.fill_start_read(jid, "take:" + role))

    def _arm(self, op, strs, nums):
        mode = strs.get("mode", "")
        if mode not in ("rpc", "common_time", "deadman"):
            return ("rejected", "bad_args", wire.empty_payload())
        expect_err = strs.get("expect_err", "")
        if expect_err:
            return ("error", expect_err, wire.empty_payload())
        take_id = strs.get("take_id", "")
        if not take_id:
            return ("rejected", "bad_args", wire.empty_payload())
        t = self._new_take(take_id)
        fault = op.get("qa_fault", "")
        t.update({
            "mode": mode, "fault": fault, "epoch": self.epoch, "state": "armed",
            "arm_tick": self._tick(), "arm_frame": self.peer.frame,
            "stop_inject": strs.get("stop_inject", "none"),
            "sched_srv": _num(nums.get("sched_srv_tick_ms", 1.0)),
            "sched_cli": _num(nums.get("sched_cli_tick_ms", 1.0)),
            "go_send_tick": self._tick(), "disp_tick": self._tick(),
            "go_emitted": False, "disp_emitted": False, "terminal_emitted": False,
            "cleanup_emitted": False, "lease_term": False, "seq_rod": 0, "seq_par": 0,
            "actor1_lag": 0.0, "actor2_lag": 0.0, "actor2_disp_lag": 0.0,
            "cam_advance": 0.0, "cam_dev": None, "drop_cam_window": None,
            "no_restore": False, "pending_not_cancelled": False, "q4_done": False,
            "melee_done": False, "rpc_go_sent": False, "rpc_stop_sent": False,
        })
        # Efectos del mutante sobre la toma objetivo.
        if fault == "despachar_desfasado":
            t["actor2_disp_lag"] = 160.0
            t["actor2_lag"] = 160.0
        elif fault == "jitter_gt_100ms":
            t["actor1_lag"] = 160.0
        elif fault == "fase_muestreo_desplazada":
            t["cam_advance"] = 150.0
        elif fault == "proteccion_retenida":
            t["no_restore"] = True
        elif fault == "traza_cam_incompleta":
            t["drop_cam_window"] = (1000.0, 2000.0)
        elif fault == "cam_desviada_b6":
            t["cam_dev"] = (0.85, 1050.0)
        elif fault == "gesto_pendiente":
            t["pending_not_cancelled"] = True
        jid = op["op_id"]
        err = self.jobs.start_job(self, jid, "take:arm", list(SRV_NCOL), list(SRV_SCOL),
                                  PAGE_SIZE, MAX_ROWS, WATCH_MAX_MS, "stop")
        if err:
            return ("rejected", err, wire.empty_payload())
        t["arm_jid"] = jid
        self.arms[jid] = take_id
        now = self._tick()
        if mode == "common_time" and t["sched_srv"] > now + 2000.0:
            # GO diferido: se emite cuando llegue el tick programado (o no llega si el lease vence antes).
            t["disp_tick"] = t["sched_srv"]
        else:
            t["disp_tick"] = now if mode != "common_time" else max(now, t["sched_srv"])
            if t["cam_advance"]:
                # La camara se activa ya; el GO y el despacho salen juntos `cam_advance` ms despues.
                t["disp_tick"] = t["go_send_tick"] = now + t["cam_advance"]
                self._send_rpc(RPC_CAM_EARLY, {"take_id": take_id})
            else:
                self._emit_go(t, jid, now)
                if mode != "common_time":
                    self._emit_dispatch(t, jid, now)
        self._append_srv(jid, t, now - 30.0, "arm_ready", subj=take_id, so="armada",
                         v1=t["allow_pre"], v2=1.0, v3=2.0, v4=0.0,
                         v5=t["sched_srv"], v6=t["sched_cli"], v7=0.0)
        return ("done", "", self.jobs.fill_start_read(jid, "take:arm"))

    def _emit_go(self, t, jid, tick):
        t["go_emitted"] = True
        t["go_send_tick"] = tick
        self._append_srv(jid, t, tick, "go_sent", subj=t["take_id"], so="rodando",
                         v1=float(self.peer.frame), v2=tick, v3=2.0, v4=0.0,
                         v5=t["sched_srv"], v6=t["sched_cli"], v7=0.0)
        self._append_srv(t.get("srv_jid") or "", t, tick, "rpc_emit", subj="TAKE_STATE", so="sent",
                         v1=40.0, v2=1.0) if t.get("srv_jid") else None
        self._send_rpc(RPC_GO, {
            "take_id": t["take_id"], "mode": t["mode"], "sched_cli": t["sched_cli"],
            "go_send_tick": t["go_send_tick"], "disp_tick": t["disp_tick"],
            "allow_pre": t["allow_pre"], "epoch": self.epoch, "go_delay_ms": t["go_delay_ms"],
            "origin": "rpc",
            # Los mutantes de camara se inyectan en `take_arm` (servidor) y actuan en el cliente, que es otro proceso.
            "drop_cam_window": t["drop_cam_window"], "cam_dev": t["cam_dev"],
        })
        t["rpc_go_sent"] = True

    def _emit_dispatch(self, t, jid, tick):
        if t["disp_emitted"]:
            return
        t["disp_emitted"] = True
        frame = self.peer.frame
        take_dt = 0.0 if t["mode"] == "common_time" else tick - t["disp_tick"]
        self._append_srv(jid, t, tick, "dispatch", subj="actor_1", so=t["mode"],
                         v1=float(frame), v2=tick)
        lag = t["actor2_disp_lag"]
        if lag:
            # El despacho de actor_2 se retrasa: fila con el tick y frame del momento real.
            t["actor2_disp_tick"] = tick + lag
        else:
            self._append_srv(jid, t, tick, "dispatch", subj="actor_2", so=t["mode"],
                             v1=float(frame), v2=tick)

    def _key_op(self, strs, fault=""):
        op = strs.get("op", "")
        action_name = strs.get("action_name", TAKE_STOP_ACTION)
        target = strs.get("target_key", "")
        rows = []
        bound = set()
        conflict = []
        if op == "audit_candidates":
            bound.add(DEFAULT_KEY)
            for k in CANDIDATES:
                rows.append({"alt_idx": 0, "action_name": action_name if k == DEFAULT_KEY else "", "key_name": k})
            rows.append({"alt_idx": 0, "action_name": "UAGear", "key_name": "kG"})
            if fault == "conflicto_tecla_ignorado":
                rows.append({"alt_idx": 0, "action_name": "UAGear", "key_name": DEFAULT_KEY})
                conflict.append("UAGear:kF9")
        elif op == "bind_key":
            bound.add(target)
            rows.append({"alt_idx": 0, "action_name": action_name, "key_name": target})
        elif op == "restore_bindings":
            bound.add(DEFAULT_KEY)
            rows.append({"alt_idx": 0, "action_name": action_name, "key_name": DEFAULT_KEY})
        else:
            return ("rejected", "bad_args", wire.empty_payload())
        read_s = {
            "bound_keys_csv": ",".join(sorted(bound)), "build_version": BUILD_VERSION,
            "conflicting_actions_csv": ",".join(conflict),
            "selected_alt_key": "kF10", "selected_def_key": DEFAULT_KEY,
        }
        if op == "audit_candidates":
            read_s.update({"candidate_keys_csv": ",".join(CANDIDATES),
                           "unbound_keys_csv": ",".join(k for k in CANDIDATES if k not in bound)})
        read_n = {"candidates_checked_n": float(len(CANDIDATES)), "conflict_count_alt": 0.0,
                  "conflict_count_def": float(len(conflict)), "export_called_b": 1.0,
                  "free_candidates_n": 3.0, "input_id": 77.0, "keys_n": float(self.keys + 1)}
        self.keys += 1
        return ("done", "", wire.pack_payload(read_s, read_n, list(BIND_NCOL), list(BIND_SCOL), rows))

    def _current_fault(self):
        for t in self.takes.values():
            if t.get("fault"):
                return t["fault"]
        return ""

    def _stop(self, args_unpacked):
        strs = args_unpacked["str"]
        take_id = strs.get("take_id", "")
        origin = strs.get("origin", "web")
        t = self.takes.get(take_id)
        if t is None:
            return ("done", "", wire.pack_payload(
                scalars_str={"take_id": take_id, "state": "stopped", "take_state": "parada",
                             "take_origin": origin},
                scalars_num={"tick_ms": _r3(self._tick()), "frame": self.peer.frame,
                             "closed_n": 0.0, "transitions_n": 1.0, "restorations_n": 1.0,
                             "allow_dmg_post_b": 1.0, "pending_cues_n": 0.0,
                             "exp_emote_req_id_n": 0.0, "future_cues_fired_n": 0.0,
                             "srv_frame": float(self.peer.frame), "srv_tick_ms": _r3(self._tick())},
            ))
        if t.get("terminal_emitted") and t.get("term_origin") == origin:
            return self._stop_payload(t, origin)
        term_origin = origin
        if t.get("fault") == "peer_reiniciado_en_toma" and origin == "web":
            term_origin = "abort_test"
        t["term_origin"] = term_origin
        t["stop_tick"] = self._tick()
        t["state"] = "parada"
        t["seq_par"] = self._next_seq()
        if origin == "juego":
            t["seq_rod"] = t.get("seq_rod") or self._next_seq()
        else:
            t["seq_rod"] = t.get("seq_rod") or self._next_seq()
        allow_post = 0.0 if t.get("no_restore") else t["allow_pre"]
        self._emit_stop_rows(t, term_origin, allow_post)
        self._send_rpc(RPC_STOP, {"take_id": take_id, "origin": term_origin,
                                  "stop_tick": t["stop_tick"], "epoch": self.epoch,
                                  "seq_par": t["seq_par"], "seq_rod": t["seq_rod"],
                                  "allow_post": allow_post})
        t["rpc_stop_sent"] = True
        return self._stop_payload(t, term_origin)

    def _stop_payload(self, t, origin):
        allow_post = 0.0 if t.get("no_restore") else t["allow_pre"]
        return ("done", "", wire.pack_payload(
            scalars_str={"take_id": t["take_id"], "state": "stopped", "take_state": "parada",
                         "take_origin": origin},
            scalars_num={"tick_ms": _r3(self._tick()), "frame": self.peer.frame,
                         "closed_n": 1.0, "transitions_n": 1.0, "restorations_n": 1.0,
                         "allow_dmg_post_b": allow_post, "pending_cues_n": 0.0,
                         "exp_emote_req_id_n": 0.0, "future_cues_fired_n": 0.0,
                         "srv_frame": float(self.peer.frame), "srv_tick_ms": _r3(t["stop_tick"]),
                         "dtsum_ms": _r3(t["stop_tick"] - t["arm_tick"] + 50.0),
                         "take_dtsum_ms": _r3(t["stop_tick"] - t["disp_tick"])},
        ))

    def _next_seq(self):
        self.state_seq += 1
        return self.state_seq

    def _emit_stop_rows(self, t, origin, allow_post):
        if t.get("terminal_emitted"):
            return
        t["terminal_emitted"] = True
        stop = t["stop_tick"]
        arm_jid = t.get("arm_jid") or ""
        srv_jid = t.get("srv_jid") or ""
        cli_jid = t.get("cli_jid") or ""
        so = "parada:" + origin
        stop_frame = self.peer.frame
        stop_dt = stop - t["disp_tick"]
        key_stop = origin == "juego"
        if arm_jid:
            self._append_srv(arm_jid, t, stop, "stop_obs", subj=t["take_id"], so=so,
                             v1=float(stop_frame), v2=0.0, v3=allow_post, v4=0.0, v5=0.0,
                             v6=1.0, v7=1.0, v8=1.0, v9=1.0, v10=0.0,
                             v11=1.0 if key_stop else 0.0)
            self._append_srv(arm_jid, t, stop + 1850.0, "post_stop_end", subj=t["take_id"], so=so,
                             v1=float(stop_frame), v2=t["allow_pre"], v3=allow_post, v4=0.0,
                             v5=0.0, v6=1.0, v7=1.0, v8=1.0, v9=1.0, v10=0.0,
                             v11=1.0 if key_stop else 0.0)
        if srv_jid:
            self._append_srv(srv_jid, t, stop, "take_terminal", subj=t["take_id"], so=so,
                             v1=float(stop_frame), v2=stop, v3=stop_dt,
                             v4=float(self.peer.lease_age_ms()) if origin == "hombre_muerto" else 120.0,
                             v5=float(stop_frame), v6=1.0, v7=1.0, v8=allow_post,
                             v9=0.0, v10=0.0, v11=0.0, frame=stop_frame)
            self._append_srv(srv_jid, t, stop + 16.0, "cleanup_done", subj=t["take_id"], so=so,
                             v1=float(stop_frame), v2=stop + 16.0, v3=allow_post, v4=1.0)
            if t.get("lease_term") or origin == "hombre_muerto":
                # Tras el vencimiento no hay emision (v2=0); v2=1 + v1>lease es FALLA
                # server_emitted_rpc_with_expired_lease (s_toma_eval.py:3926-3931).
                age = max(float(self._lease_ms()) + 1.0, stop - float(t.get("arm_tick") or stop))
                self._append_srv(srv_jid, t, stop + 4.0, "rpc_emit", subj="TAKE_STATE",
                                 so="blocked_lease", v1=age, v2=0.0)
            else:
                self._append_srv(srv_jid, t, stop + 4.0, "rpc_emit", subj="TAKE_STATE", so="sent",
                                 v1=120.0, v2=1.0)
            # La cobertura post-terminal la dan los observadores a su cadencia de
            # frame. Un barrido ralo (50 ms) mete huecos > 2*mediana en act_sample
            # y el oraculo mira toda la serie (_post_terminal_coverage_insufficient).
            if key_stop:
                self._append_srv(srv_jid, t, stop + 5.0, "key_rpc", subj=t["take_id"], so="accepted",
                                 v1=float(t["epoch"]), v2=0.0, v3=float(t["epoch"]))
                self._append_srv(srv_jid, t, stop + 25.0, "rpc_emit", subj="ACK", so="sent",
                                 v1=120.0, v2=1.0)
        if cli_jid:
            self._emit_cli_stop(t, cli_jid, stop, origin, allow_post)

    def _emit_cli_stop(self, t, jid, stop, origin, allow_post):
        self._append_cli(jid, t, stop, "take_state_recv", detail="dir_main",
                         cur_epoch=float(t["epoch"]), cur_tid=t["take_id"], cur_state="parada",
                         cur_origin=origin, aux=t.get("seq_par", 0))
        if origin == "juego":
            self._append_cli(jid, t, stop, "key_edge", detail="press_accepted", aux=1)
            self._append_cli(jid, t, stop + 1.0, "rpc_stop_sent", detail=t["take_id"], aux=0)
            self._append_cli(jid, t, stop + 25.0, "ack_recv", detail="stop_ack",
                             req_epoch=float(t["epoch"]), req_tid=t["take_id"], req_state="parada",
                             req_origin="juego", resp_class="first_terminal",
                             cur_epoch=float(t["epoch"]), cur_tid=t["take_id"], cur_state="parada",
                             cur_origin="juego", aux=t.get("seq_par", 0))
        if origin in ("hombre_muerto", "abort_test"):
            last_f = int(t.get("last_cli_frame") or self.peer.frame)
            for k in range(3):
                self._append_cli(jid, t, stop + 80.0 * (k + 1), "frame_sample", detail="released",
                                 sandbox=0.0, hud=0.0, quick=0.0, widget=1.0,
                                 yaw=PLAYER_YAW, frame=last_f + 1 + k)
            t["last_cli_frame"] = last_f + 3
        if origin == "abort_test":
            self._append_cli(jid, t, stop + 30.0, "cli_safety_exit", detail="lease_expired", aux=0)

    def _send_rpc(self, rpc_type, payload):
        try:
            self.peer.send_ext_rpc(rpc_type, payload)
        except Exception:
            pass

    # ------------------------------------------------------------------ ticks del servidor
    def on_tick(self, timeslice_s):
        now = self._tick()
        if self.role == "client":
            self._emit_cli_tick(now)
            return
        lease_ok = self.peer.lease_valid()
        for take_id, t in list(self.takes.items()):
            if not t.get("arm_jid"):
                continue
            arm_jid = t["arm_jid"]
            state = self.jobs.get_state(arm_jid)
            if state != "running":
                if not t.get("terminal_emitted") and state in ("failed", "expired", "stopped"):
                    t["stop_tick"] = now
                    t["term_origin"] = "hombre_muerto"
                    t["lease_term"] = True
                    self._emit_stop_rows(t, "hombre_muerto", t["allow_pre"])
                continue
            if not lease_ok:
                # Vencido el lease: no hay GO/despacho; terminal de hombre muerto una sola vez.
                if not t.get("terminal_emitted"):
                    t["stop_tick"] = now
                    t["term_origin"] = "hombre_muerto"
                    t["lease_term"] = True
                    self._emit_stop_rows(t, "hombre_muerto", t["allow_pre"])
                continue
            if t.get("terminal_emitted"):
                continue  # parada antes del GO: lo pendiente se cancela, no se despacha
            if t["cam_advance"] and not t["go_emitted"] and now >= t["disp_tick"]:
                t["disp_tick"] = now  # el origen del reloj de toma es el despacho real, no el previsto
            if (t["mode"] == "common_time" or t["cam_advance"]) and not t["go_emitted"] and now >= t["go_send_tick"] and now >= t["disp_tick"]:
                self._emit_go(t, arm_jid, now)
            if not t["disp_emitted"] and now >= t["disp_tick"]:
                self._emit_dispatch(t, arm_jid, now)
            if t.get("actor2_disp_tick") and not t.get("actor2_disp_done") and now >= t["actor2_disp_tick"]:
                self._append_srv(arm_jid, t, now, "dispatch", subj="actor_2", so=t["mode"],
                                 v1=float(self.peer.frame), v2=now)
                t["actor2_disp_done"] = True
        # Observadores del servidor.
        for jid, (take_id, t) in list(self.srv_obs.items()):
            if self.jobs.get_state(jid) != "running":
                self.srv_obs.pop(jid, None)
                continue
            self._emit_srv_observer(t, jid, now)

    def _emit_srv_observer(self, t, jid, tick, quiet=False):
        frame = int(self.peer.frame)
        last = t.get("last_srv_frame")
        if last is not None and int(last) >= 0 and frame == last:
            return
        t["last_srv_frame"] = frame
        self._emit_srv_observer_at(t, jid, tick, frame)

    def _emit_srv_observer_at(self, t, jid, tick, frame):
        disp = float(t.get("disp_tick") or 0.0)
        stop = float(t.get("stop_tick") or 0.0)
        armed = bool(t.get("arm_jid")) and disp > 0.0 and not (stop and stop < disp)
        a1_lag = float(t.get("actor1_lag") or 0.0)
        a2_lag = float(t.get("actor2_lag") or 0.0)
        # actor_1: en reposo antes del despacho; avanza hacia el destino hasta la parada.
        mark1 = FIXTURE.get("actors", [{}])[0].get("mark_pos_m", [102.0, 10.0, 104.0])
        dest1 = FIXTURE.get("actors", [{}])[0].get("dest_pos_m", [108.0, 10.0, 104.0])
        if not armed or tick < disp + a1_lag:
            p1, s1 = list(mark1), 0.0
        elif stop and tick >= stop:
            p1, s1 = t.get("last_actor1", list(mark1)), 0.0
        else:
            u = min(1.0, (tick - disp - a1_lag) / ACTOR1_MOVE_MS)
            p1 = [mark1[i] + (dest1[i] - mark1[i]) * u for i in range(3)]
            s1 = ACTOR1_SPEED if u < 1.0 else 0.0
        t["last_actor1"] = p1
        self._append_srv(jid, t, tick, "act_sample", subj="actor_1",
                         so="rodando" if armed and tick >= disp else "pre_go",
                         v1=p1[0], v2=p1[1], v3=p1[2], v4=s1, frame=frame)
        # actor_2: gesto pendiente y despues parada sin cues.
        mark2 = FIXTURE.get("actors", [{}, {}])[1].get("mark_pos_m", [104.0, 10.0, 104.0])
        if not armed or tick < disp + a2_lag:
            a2 = dict(v1=mark2[0], v2=mark2[1], v3=mark2[2], v5=0.0, v6=0.0, v7=0.0,
                      v8=10.0, v9=0.0, v10=2.0, v11=0.0)
        else:
            stopped = bool(stop) and tick >= stop
            kept = bool(t.get("pending_not_cancelled"))  # mutante: la peticion sobrevive a la parada
            pending = tick >= disp + 2600.0 and (not stopped or (kept and tick < disp + 3200.0))
            state, cmd, emote = 1.0, 1051.0, 13.0
            if stopped and not pending:
                # La parada interrumpe el gesto en bucle; el mutante arranca ademas el pendiente (gesto 1).
                state, cmd, emote = (1.0, 1000.0, 1.0) if kept else (0.0, 0.0, 0.0)
            a2 = dict(v1=mark2[0], v2=mark2[1], v3=mark2[2], v5=state, v6=cmd, v7=emote,
                      v8=11.0, v9=1.0 if pending else 0.0, v10=1.0 if pending else 0.0, v11=0.0)
        t["last_actor2"] = [a2["v1"], a2["v2"], a2["v3"]]
        self._append_srv(jid, t, tick, "act_sample", subj="actor_2",
                         so="rodando" if armed and tick >= disp else "pre_go", frame=frame, **a2)
        # director: permiso previo, 0 en la ventana protegida, restaurado despues.
        if stop and tick >= stop:
            allow = 0.0 if t.get("no_restore") else t.get("allow_pre", 1.0)
        elif t.get("arm_jid"):
            allow = 0.0
        else:
            allow = t.get("allow_pre", 1.0)
        emit_dir = bool(t.get("arm_jid")) or not t.get("did_dir_pre")
        if emit_dir:
            self._append_srv(jid, t, tick, "director_sample", subj="director",
                             so="rodando" if armed and tick >= disp else "pre_go",
                             v1=1.0, v2=1.0, v3=allow, v4=0.0, frame=frame)
            t["did_dir_pre"] = True
        # Q4: despierto con FTO 2, bajada a 0, HALT con waypoints y ONCE tras el GO.
        if armed and not t.get("q4_done") and (not t["cam_advance"] or tick >= disp + 6.0):
            for off, vals in ((-45.0, (0.0, 2.0, 0.0, 0.0)), (-35.0, (0.0, 0.0, 0.0, 0.0)),
                              (-25.0, (0.0, 0.0, 0.0, 2.0)), (6.0, (0.0, 0.0, 3.0, 2.0))):
                if tick >= disp + off:
                    for actor in ("actor_1", "actor_2"):
                        self._append_srv(jid, t, disp + off, "actor_state", subj=actor, so="precarga",
                                         v1=vals[0], v2=vals[1], v3=vals[2], v4=vals[3])
            t["q4_done"] = True
        # Un golpe protector dentro de la ventana.
        if armed and not t.get("melee_done") and tick >= disp + 1000.0 and (not stop or tick < stop):
            t["melee_done"] = True
            self._append_srv(jid, t, tick, "melee_hit", subj="infected_1", so="MeleeZombie",
                             v1=1.0, v2=1.0, v3=1.0, v4=1.1, v5=1.8, v6=0.0,
                             v7=1.0, v8=1.0, v9=0.0, v10=1.0, v11=0.0)

    # ------------------------------------------------------------------ ticks del cliente
    def _emit_cli_frame(self, t, jid, tick, active=False):
        frame = int(self.peer.frame)
        last = t.get("last_cli_frame")
        if last is not None and int(last) >= 0 and frame == last:
            return
        t["last_cli_frame"] = frame
        self._emit_cli_frame_at(t, jid, tick, active, frame)

    def _emit_cli_frame_at(self, t, jid, tick, active, frame):
        go_del = float(t.get("go_deliver_tick") or 0.0)
        stop = float(t.get("stop_tick") or 0.0)
        go_del = float(t.get("cam_start_tick") or go_del)
        if not go_del:
            self._append_cli(jid, t, tick, "frame_sample", detail="pre_go", sandbox=0.0,
                             hud=0.0, quick=0.0, widget=1.0, yaw=PLAYER_YAW, frame=frame)
            return
        take_dt = tick - go_del
        if active and stop and tick >= stop:
            active = False
        drop = False
        win = t.get("drop_cam_window")
        if win and win[0] <= take_dt < win[1]:
            drop = True
        if drop:
            return
        dev = t.get("cam_dev")
        pos, yaw, pitch, fov = _path_at(take_dt)
        if dev and take_dt >= dev[1]:
            pos = [pos[0] + dev[0], pos[1], pos[2]]
        yaw_out = PLAYER_YAW
        if stop and tick >= stop + 80.0:
            # Durante el corte el yaw no se mueve: un cambio antes del pulso
            # (que el runner marca al reconectar) tumba TOM-06 after_effects.
            connected = True
            try:
                connected = bool(self.peer.is_transport_connected())
            except Exception:
                connected = True
            if connected:
                yaw_out = LOOK_YAW
        self._append_cli(jid, t, tick, "frame_sample", detail="active" if active else "released",
                         sandbox=1.0 if active else 0.0, hud=1.0 if active else 0.0,
                         quick=1.0 if active else 0.0, widget=0.0 if active else 1.0,
                         pos=pos, yaw=yaw_out, pitch=pitch, fov=fov, frame=frame)

    def _emit_cli_tick(self, now):
        for jid, (take_id, t) in list(self.cli_watch.items()):
            if self.jobs.get_state(jid) != "running":
                self.cli_watch.pop(jid, None)
                continue
            if not self.peer.lease_valid():
                if not t.get("lease_term"):
                    t["lease_term"] = True
                    # La salida de seguridad es terminal para el cliente: al reconectar no reactiva la camara
                    # y el jugador recupera la mirada, aunque la parada del servidor no llegue.
                    if float(t.get("go_deliver_tick") or 0.0) and not t.get("stop_tick"):
                        t["stop_tick"] = now
                    self._append_cli(jid, t, now, "cli_safety_exit", detail="lease_expired", aux=0)
                self._emit_cli_frame(t, jid, now, active=False)
                continue
            go_del = float(t.get("go_deliver_tick") or 0.0)
            if not go_del and t.get("mode"):
                # El GO se programa al recibir la RPC; sin RPC no se activa.
                pass
            active = bool(go_del) and now >= go_del and (not t.get("stop_tick") or now < t["stop_tick"])
            if t.get("cam_early") and not go_del:
                active = True
                t.setdefault("cam_start_tick", now)
            self._emit_cli_frame(t, jid, now, active=active and not t.get("lease_term"))

    def on_rpc(self, rpc_type, payload):
        if not isinstance(payload, dict):
            return
        take_id = payload.get("take_id", "")
        t = self.takes.get(take_id)
        if t is None:
            return
        now = self._tick()
        if rpc_type == RPC_CAM_EARLY:
            t["cam_early"] = True
        elif rpc_type == RPC_GO:
            t["drop_cam_window"] = payload.get("drop_cam_window")
            t["cam_dev"] = payload.get("cam_dev")
            t["mode"] = payload.get("mode", "rpc")
            t["sched_cli"] = float(payload.get("sched_cli", 1.0) or 1.0)
            t["go_send_tick"] = float(payload.get("go_send_tick", now) or now)
            t["disp_tick"] = float(payload.get("disp_tick", now) or now)
            t["go_delay_ms"] = float(payload.get("go_delay_ms", 0.0) or 0.0)
            t["epoch"] = int(payload.get("epoch", self.epoch) or self.epoch)
            t["state"] = "running"
            t["go_recv_tick"] = now
            t["seq_rod"] = self._next_seq()
            jid = t.get("cli_jid") or ""
            if t["mode"] == "common_time":
                t["go_deliver_tick"] = max(now, t["sched_cli"])
            else:
                t["go_deliver_tick"] = now + t["go_delay_ms"]
            if jid:
                self._append_cli(jid, t, now, "go_recv", detail="rpc_go",
                                 aux=float(t["disp_tick"]))
                self._append_cli(jid, t, t["go_deliver_tick"], "go_deliver", detail="delivered",
                                 aux=float(t["disp_tick"]))
                self._append_cli(jid, t, t["go_deliver_tick"] + 10.0, "take_state_recv",
                                 detail="dir_main", cur_epoch=float(t["epoch"]),
                                 cur_tid=take_id, cur_state="rodando", cur_origin=t["mode"],
                                 aux=t["seq_rod"])
        elif rpc_type == RPC_STOP:
            t["term_origin"] = payload.get("origin", "web")
            # El `stop_tick` del RPC es del reloj del servidor; el cliente fecha la parada con el suyo.
            if not (t.get("lease_term") and t.get("stop_tick")):
                t["stop_tick"] = now
            t["state"] = "parada"
            t["seq_par"] = int(payload.get("seq_par", 0) or 0)
            t["seq_rod"] = int(payload.get("seq_rod", t.get("seq_rod", 0)) or 0)
            jid = t.get("cli_jid") or ""
            if jid:
                self._emit_cli_stop(t, jid, t["stop_tick"], t["term_origin"],
                                    float(payload.get("allow_post", 1.0)))

    def on_tick_client(self, timeslice_s):
        self._emit_cli_tick(self._tick())

    def on_job_end(self, job_id, state, reason):
        self.srv_obs.pop(job_id, None)
        self.cli_watch.pop(job_id, None)
        self.arms.pop(job_id, None)

    def on_shutdown(self):
        self.takes.clear()
        self.srv_obs.clear()
        self.cli_watch.clear()
        self.arms.clear()


def create_ext(peer, jobs):
    return TakeFakeExt()
