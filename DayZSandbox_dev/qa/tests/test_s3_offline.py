"""Suite offline del oraculo de S3 (E9): evaluador ciego, negativas y mutantes.

Construye evidencias sinteticas que siguen el esquema documentado en
``s3_eval.py`` y comprueba que el evaluador decide solo con lecturas crudas.
Los tests ``test_e2e_*`` corren el gate entero y hoy fallan porque la
implementacion es un esqueleto.
"""

import argparse
import copy
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import bridge_qa
import m1_gate

import f03_common
import gate_core
import s3_eval
import s3_mutants
import wire
from tests import e2e_witness

QA_DIR = Path(__file__).resolve().parents[1]
DEV_ROOT = QA_DIR.parent
REPO_TOP = DEV_ROOT.parent
FIXTURES_DIR = QA_DIR / "fixtures"


def _git(cwd, *args):
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


def _init_repo(root):
    dev = Path(root) / "DayZSandbox_dev"
    core = dev / "qa" / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission"
    core.mkdir(parents=True)
    (dev / "qa" / "probe" / "DayZSandbox_QA" / "config.cpp").write_bytes(b"class CfgPatches {};\n")
    (core / "DSBX_QA_Probe.c").write_bytes(b"class DSBX_QA_Probe {}\n// v1\n")
    (core / "DSBX_QA_Stamp.c").write_bytes(b'const string DSBX_QA_STAMP = "unstamped";\n')
    exp = dev / "qa" / "probe" / "DayZSandbox_QA_Expansion"
    (exp / "scripts" / "4_World").mkdir(parents=True)
    (exp / "scripts" / "4_World" / "DSBX_QA_Exp_Backend.c").write_bytes(b"class DSBX_QA_Exp_Backend {};\n")
    (exp / "scripts" / "5_Mission").mkdir(parents=True)
    (exp / "scripts" / "5_Mission" / "DSBX_QA_Exp_Stamp.c").write_bytes(
        b'const string DSBX_QA_EXP_STAMP = "unstamped";\n'
    )
    (dev / "qa" / "wire.py").write_bytes(f"WIRE_CAP = {int(wire.WIRE_CAP)}\n".encode("utf-8"))
    _git(root, "init")
    _git(root, "config", "user.email", "qa@example.invalid")
    _git(root, "config", "user.name", "QA")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "initial")
    return _git(root, "rev-parse", "HEAD").stdout.strip()


def _write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")


def _load_fixtures():
    return {
        "actors": gate_core.read_json(FIXTURES_DIR / "s3_actors_preset.json"),
        "marks": gate_core.read_json(FIXTURES_DIR / "s3_marks.json"),
        "emotes": gate_core.read_json(FIXTURES_DIR / "s3_emotes.json"),
        "combat": gate_core.read_json(FIXTURES_DIR / "s3_combat_qa.json"),
    }


B_NCOLS = (
    "seq_n", "frame", "tick_ms", "dtsum_ms", "x_m", "y_m", "z_m",
    "wp_x_m", "wp_y_m", "wp_z_m", "dist_center_m", "max_dist_tick_m",
    "dist_mark_m", "settle_dtsum_ms", "settle_max_drift_m", "path_len_m",
    "dest_reached_n", "legs_completed_n", "buildings_near_n", "ticks_checked_n",
    "out_of_radius_ticks_n", "actor_fighting_b", "actor_raised_b",
    "actor_health", "inf_health", "inf_chase_disp_m", "combat_obs_tick_ms",
)
B_SCOLS = ("mark_state", "faction_class", "infected_id")

E_NCOLS = (
    "seq_n", "periodic_seq_n", "frame", "tick_ms", "dtsum_ms", "req_seq_n",
    "cb_inst_id", "max_cb_inst_at_req_n", "expected_emote_id", "observed_emote_id",
    "expected_cmd_id", "anim_cmd_id", "anim_state_n", "on_finish_called_b",
    "raw_p_canceled_b", "cancel_requested_b", "stance_idx", "hands_empty_b",
    "can_play_emote_b", "em_is_playing_b", "em_cb_present_b", "exp_pending_id",
    "post_cleanup_cb_count_n", "foreign_cb_events_n", "req_tick_ms", "start_tick_ms",
    "cancel_req_tick_ms", "end_tick_ms", "cleanup_tick_ms", "actor_fighting_b",
    "actor_raised_b", "actor_health", "inf_health", "inf_chase_disp_m",
    "combat_obs_tick_ms",
)
E_SCOLS = ("emote_key", "row_kind", "emote_state", "observed_end_cause", "infected_id", "faction_class")

O_NCOLS = ("x_m", "y_m", "z_m", "health_01")
O_SCOLS = ("actor_id", "real_class", "slot_name", "item_class")


def _brow(**over):
    row = {k: 0.0 for k in B_NCOLS}
    row.update({k: "" for k in B_SCOLS})
    row.update(over)
    return row


def _erow(**over):
    row = {k: 0.0 for k in E_NCOLS}
    row.update({k: "" for k in E_SCOLS})
    row["raw_p_canceled_b"] = -1.0
    row["hands_empty_b"] = 1.0
    row["can_play_emote_b"] = 1.0
    row.update(over)
    return row


def _pack_args(strs=None, nums=None, ncols=None, scols=None, rows=None):
    packed = wire.pack_payload(
        scalars_str=strs,
        scalars_num=nums,
        num_cols=ncols,
        str_cols=scols,
        row_dicts=rows,
    )
    packed["sk"] = list(packed["sk"]) + ["qa_fault"]
    packed["sv"] = list(packed["sv"]) + [wire.QA_FAULT_NONE]
    wire.validate_payload(packed)
    return packed


def _read(payload):
    out = dict(payload)
    out["has"] = ["payload"]
    return out


def _set_arg_str(args, key, value):
    sk = list(args["sk"])
    sv = list(args["sv"])
    if key in sk:
        sv[sk.index(key)] = value
    else:
        sk.append(key)
        sv.append(value)
    args["sk"] = sk
    args["sv"] = sv


def _set_arg_num(args, key, value):
    nk = list(args["nk"])
    nv = list(args["nv"])
    if key in nk:
        nv[nk.index(key)] = value
    else:
        nk.append(key)
        nv.append(value)
    args["nk"] = nk
    args["nv"] = nv


def _set_cell(payload, col, row_index, value):
    ncol = list(payload["ncol"])
    scol = list(payload["scol"])
    if col in ncol:
        idx = ncol.index(col)
        payload["ncell"][row_index * len(ncol) + idx] = value
    elif col in scol:
        idx = scol.index(col)
        payload["scell"][row_index * len(scol) + idx] = value
    else:
        raise KeyError(col)


class Case:
    """Evidencia sintetica de una parte S3, construida en memoria y serializada."""

    def __init__(self, root, head, core_stamp, exp_stamp, *, build="offline", git_dirty=False,
                 exp_pbo_sha256=None, wire_cap=None, fixtures=None):
        self.root = Path(root)
        self.head = head
        self.core_stamp = core_stamp
        self.exp_stamp = exp_stamp
        self.build_kind = build
        self.git_dirty = git_dirty
        self.exp_pbo_sha256 = exp_pbo_sha256
        self.wire_cap = int(wire.WIRE_CAP if wire_cap is None else wire_cap)
        self.fixtures = fixtures or _load_fixtures()
        self.bridge = []
        self.scenario = []
        self.ops = {}
        self.jobs = {}
        self.t = 1000.0
        self.job_t = 2000.0
        self.n = 0
        self.nonce = "0123456789abcdef"

    def _id(self):
        self.n += 1
        return f"{self.nonce}-{self.n}"

    def _t(self, step=1.0):
        self.t = round(self.t + step, 3)
        return self.t

    def _alloc(self, duration, gap=1000.0):
        start = self.job_t
        end = start + duration
        self.job_t = end + gap
        return start, end

    def add_hellos(self, probe_ver=None):
        pv = probe_ver or f"dsbx-qa1+{self.core_stamp}"
        for role, inst in (("server", "server-inst"), ("client", "client-inst"),
                           ("server", "s8-inst"), ("server", "s9-inst")):
            self.bridge.append(
                {
                    "args": {"build": self.build_kind, "inst": inst, "peer": role, "probe_ver": pv, "proto": "qa0"},
                    "ev": "hello",
                    "http": 200,
                    "inst": inst,
                    "ok": True,
                    "peer": role,
                    "t_ms": self._t(),
                }
            )

    def _seq(self):
        self._build_seq = getattr(self, "_build_seq", 0) + 1
        return self._build_seq

    def add_op(self, name, verb, args, *, status="done", reason="", payload=None, inst="server-inst"):
        oid = self._id()
        self.ops[name] = {
            "seq": self._seq(),
            "id": oid,
            "inst": inst,
            "verb": verb,
            "args": args,
            "status": status,
            "reason": reason,
            "payload": payload,
            "t": self._t(),
        }
        return oid

    def add_stop(self, name, job_name, t=None):
        job = self.jobs[job_name]
        oid = self._id()
        self.ops[name] = {
            "seq": self._seq(),
            "id": oid,
            "inst": job["inst"],
            "verb": "job_stop",
            "args": _pack_args({"job": job["start_id"]}),
            "status": "done",
            "reason": "",
            "recv_ms": job["end_ms"],
            "payload": wire.pack_payload(scalars_str={"job": job["start_id"], "state": "stopped"},
                                         scalars_num={"rows_total_n": len(job["rows"])}),
            "t": job["end_ms"] if t is None else t,
        }
        return oid

    def add_job(self, name, verb, args, rows, ncols, scols, resource, start_ms, end_ms,
                start_status="done", start_reason="", inst="server-inst", state="done",
                onjobend_ms=None):
        oid = self._id()
        pages_n = max(1, math.ceil(len(rows) / 4)) if rows else 1
        page_ids = [self._id() for _ in range(pages_n)]
        self.jobs[name] = {
            "seq": self._seq(),
            "start_id": oid,
            "inst": inst,
            "page_ids": page_ids,
            "rows": rows,
            "ncols": list(ncols),
            "scols": list(scols),
            "args": args,
            "resource": resource,
            "start_ms": start_ms,
            "end_ms": end_ms,
            "verb": verb,
            "start_status": start_status,
            "start_reason": start_reason,
            "state": state,
            "onjobend_ms": end_ms if onjobend_ms is None else onjobend_ms,
        }
        return self.jobs[name]

    def observe(self, *, adapter_ver=None, backend_available=1.0,
                backend_class="DSBX_QA_ExpansionBackend", core_start=100.0,
                adapter_reg=200.0, tick=300.0, weather_frozen=1.0, hour=10.0,
                minute=0.0, fog=0.1, overcast=0.2, rain=0.0, world_props=0.0,
                world_actors=0.0, wardrobe=None, counters=None, first_effect=-1.0,
                mutations=0.0, stage=None):
        strs = {
            "core_ver": f"dsbx-qa1+{self.core_stamp}",
            "adapter_ver": f"dsbx-qa-exp1+{self.exp_stamp}" if adapter_ver is None else adapter_ver,
            "backend_class": backend_class,
            "last_op_id": "",
            "last_op_status": "",
            "last_op_reason": "",
        }
        nums = {
            "core_loaded_b": 1.0,
            "backend_available_b": backend_available,
            "core_start_tick_ms": core_start,
            "adapter_reg_tick_ms": adapter_reg,
            "weather_frozen_b": weather_frozen,
            "world_props_n": world_props,
            "world_actors_n": world_actors,
            "hour_n": hour,
            "minute_n": minute,
            "fog": fog,
            "overcast": overcast,
            "rain": rain,
            "last_op_validate_tick_ms": 0.0,
            "last_op_cap_drop_tick_ms": 0.0,
            "last_op_revalidate_tick_ms": 0.0,
            "last_op_first_effect_tick_ms": first_effect,
            "last_op_reject_tick_ms": 0.0,
            "last_op_spawned_props_ever_n": 0.0,
            "last_op_spawned_actors_ever_n": 0.0,
            "last_op_deleted_objects_ever_n": 0.0,
            "last_op_env_writes_ever_n": 0.0,
            "total_mutations_seq_n": mutations,
            "tick_ms": tick,
            "frame": 10.0,
        }
        if counters:
            nums.update(counters)
        if stage:
            nums.update(stage)
        return wire.pack_payload(strs, nums, O_NCOLS, O_SCOLS, wardrobe or [])

    def wardrobe_rows(self):
        rows = []
        for actor in self.fixtures["actors"]["actors"]:
            for item in actor["wardrobe"]:
                rows.append(
                    {
                        "actor_id": actor["actor_id"],
                        "real_class": "eAI_" + actor["character"],
                        "slot_name": item["slot"],
                        "item_class": item["item"],
                        "x_m": float(actor["x_m"]),
                        "y_m": 0.0,
                        "z_m": float(actor["z_m"]),
                        "health_01": 1.0,
                    }
                )
        return rows

    def apply_payload(self, *, state="observado", failed="", props=2.0, actors=2.0,
                      seeded=0.0, total=0.0, cleared=0.0, available=1.0):
        strs = {"apply_state": state, "failed_item": failed}
        nums = {
            "backend_available_b": available,
            "created_props_n": props,
            "created_actors_n": actors,
            "pre_gear_seeded_n": seeded,
            "pre_sweep_total_n": total,
            "pre_gear_cleared_n": cleared,
            "tick_ms": self._t(),
            "frame": 10.0,
        }
        return wire.pack_payload(strs, nums)

    def reset_payload(self):
        nums = {
            "deleted_actors_n": 2.0,
            "deleted_props_n": 2.0,
            "deleted_infected_n": 1.0,
            "tick_ms": self._t(),
            "frame": 10.0,
        }
        return wire.pack_payload(scalars_num=nums)

    def scene_args(self, *, props=2, rows=2, seed=None, cap_mode="normal", fail_slot=None,
                   hour=None, minute=None, fog=None, overcast=None, rain=None,
                   bad_char=None, bad_spec=None):
        strs = {"cap_mode": cap_mode}
        nums = {"props_n": float(props)}
        if seed is not None:
            nums["seed_pre_gear_b"] = float(seed)
        if fail_slot is not None:
            strs["fail_slot"] = fail_slot
        if hour is not None:
            nums["hour_n"] = float(hour)
        if minute is not None:
            nums["minute_n"] = float(minute)
        if fog is not None:
            nums["fog"] = float(fog)
        if overcast is not None:
            nums["overcast"] = float(overcast)
        if rain is not None:
            nums["rain"] = float(rain)
        if rows:
            row_dicts = []
            for pos, actor in enumerate(self.fixtures["actors"]["actors"][:rows]):
                row_dicts.append(
                    {
                        "actor_id": actor["actor_id"],
                        "character": bad_char if (pos == 0 and bad_char) else actor["character"],
                        "wardrobe_spec": bad_spec if (pos == 0 and bad_spec) else "",
                        "x_m": float(actor["x_m"]),
                        "z_m": float(actor["z_m"]),
                    }
                )
            return _pack_args(strs, nums, ["x_m", "z_m"], ["actor_id", "character", "wardrobe_spec"], row_dicts)
        return _pack_args(strs, nums)

    def _densify_quiet(self, rows, cleanup_tick, last_tick):
        # r9-5: filas periodicas cada 250 ms en la ventana de quietud.
        fillers = []
        seq = 100.0
        t = cleanup_tick + 250.0
        while t < last_tick:
            filler = dict(rows[-1])
            filler["seq_n"] = seq
            filler["tick_ms"] = float(t)
            filler["row_kind"] = "periodic"
            fillers.append(filler)
            seq += 1.0
            t += 250.0
        rows[-1:-1] = fillers
        return rows

    # ------------------------------------------------------------------ checks

    def build_s3_00(self):
        obs = self.add_op("s3_00_observe", "act_observe", _pack_args(), payload=self.observe(),
                          inst="server-inst")
        self.scenario.append(
            {"check": "S3-00", "kind": "handshake", "phase": "S0_handshake", "observe_op_id": obs, "t_ms": self._t()}
        )
        obs9 = self.add_op("s3_00_restore", "act_observe", _pack_args(), payload=self.observe(),
                           inst="s9-inst")
        self.scenario.append(
            {"check": "S3-00", "kind": "handshake", "phase": "S9_restore", "observe_op_id": obs9, "t_ms": self._t()}
        )

    def build_s3_01(self):
        base = self.add_op("s3_01_base", "act_observe", _pack_args(), payload=self.observe(weather_frozen=1.0))
        for case, reason in (("unknown_class", "unknown_class"), ("incompatible_slot", "incompatible_slot")):
            if case == "unknown_class":
                args = self.scene_args(props=2, rows=2, bad_char="SurvivorM_NoExiste")
            else:
                args = self.scene_args(props=2, rows=2, bad_spec="Headgear:HunterPants_Autumn")
            app = self.add_op(
                f"s3_01_apply_{case}", "act_scene_apply", args,
                status="rejected", reason=reason,
            )
            post = self.add_op(
                f"s3_01_post_{case}", "act_observe", _pack_args(),
                payload=self.observe(weather_frozen=1.0, world_props=0.0, world_actors=0.0),
            )
            self.scenario.append(
                {"check": "S3-01", "kind": "reject", "case": case,
                 "baseline_observe_op_id": base, "apply_op_id": app, "observe_op_id": post, "t_ms": self._t()}
            )
        part = self.add_op(
            "s3_01_partial", "act_scene_apply", self.scene_args(props=2, rows=2, fail_slot="Feet"),
            payload=self.apply_payload(state="parcial", failed="actor_1:Feet:AthleticShoes_Black"),
        )
        self.scenario.append({"check": "S3-01", "kind": "partial", "apply_op_id": part, "t_ms": self._t()})
        apply1 = self.add_op(
            "s3_01_apply1", "act_scene_apply", self.scene_args(props=2, rows=2, seed=1),
            payload=self.apply_payload(state="observado", seeded=2.0, total=4.0, cleared=4.0),
        )
        obs1 = self.add_op(
            "s3_01_obs1", "act_observe", _pack_args(),
            payload=self.observe(weather_frozen=1.0, world_props=2.0, world_actors=2.0,
                                 wardrobe=self.wardrobe_rows()),
        )
        reset = self.add_op("s3_01_reset", "act_reset", _pack_args(), payload=self.reset_payload())
        apply2 = self.add_op(
            "s3_01_apply2", "act_scene_apply", self.scene_args(props=2, rows=2, seed=1),
            payload=self.apply_payload(state="observado", seeded=2.0, total=4.0, cleared=4.0),
        )
        obs2 = self.add_op(
            "s3_01_obs2", "act_observe", _pack_args(),
            payload=self.observe(weather_frozen=1.0, world_props=2.0, world_actors=2.0,
                                 wardrobe=self.wardrobe_rows()),
        )
        self.scenario.append(
            {"check": "S3-01", "kind": "positive", "apply1_op_id": apply1, "observe1_op_id": obs1,
             "reset_op_id": reset, "apply2_op_id": apply2, "observe2_op_id": obs2, "t_ms": self._t()}
        )

    def build_s3_02(self):
        start, end = self._alloc(15000)
        args = _pack_args(
            {"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
            {"reach_timeout_ms": 30000.0, "settle_window_ms": 10000.0, "sample_step_ms": 500.0},
            ["wp_x_m", "wp_y_m", "wp_z_m"], None,
            [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}],
        )
        rows = [
            _brow(seq_n=1, frame=1, tick_ms=start + 500, dtsum_ms=500, x_m=4520.0, z_m=10320.0,
                  wp_x_m=4540.0, wp_z_m=10320.0, dist_mark_m=20.0, mark_state="en_ruta"),
            _brow(seq_n=2, frame=2, tick_ms=start + 1000, dtsum_ms=1500, x_m=4535.0, z_m=10320.0,
                  wp_x_m=4540.0, wp_z_m=10320.0, dist_mark_m=5.0, mark_state="en_ruta"),
            _brow(seq_n=3, frame=3, tick_ms=start + 2000, dtsum_ms=2000, x_m=4539.2, z_m=10320.0,
                  wp_x_m=4540.0, wp_z_m=10320.0, dist_mark_m=0.8, mark_state="en_marca",
                  settle_dtsum_ms=0, settle_max_drift_m=0.0),
        ]
        # r9-1: ventana de asentamiento muestreada cada 500 ms hasta
        # P_settle+10000 (origen 2000, cierre 12000).
        seq = 4
        for dt in range(2500, 12001, 500):
            rows.append(_brow(seq_n=seq, frame=seq, tick_ms=start + dt, dtsum_ms=float(dt),
                              x_m=4539.2, z_m=10320.0, wp_x_m=4540.0, wp_z_m=10320.0,
                              dist_mark_m=0.8, mark_state="en_marca",
                              settle_dtsum_ms=float(dt - 2000), settle_max_drift_m=0.0))
            seq += 1
        job = self.add_job("s3_02_once", "act_behaviour_run", args, rows, B_NCOLS, B_SCOLS,
                           "actor:actor_1", start, end)
        self.scenario.append(
            {"check": "S3-02", "kind": "once_reachable", "actor_id": "actor_1",
             "start_op_id": job["start_id"], "page_op_ids": job["page_ids"], "t_ms": self._t()}
        )

    def _observe_at(self, name, positions):
        rows = []
        for aid, (x, y, z) in positions.items():
            rows.append({"actor_id": aid, "real_class": "eAI_SurvivorM_Mirek",
                         "slot_name": "Body", "item_class": "HikingJacket_Black",
                         "x_m": float(x), "y_m": float(y), "z_m": float(z), "health_01": 1.0})
        return self.add_op(name, "act_observe", _pack_args(), payload=self.observe(wardrobe=rows))

    def build_s3_03(self):
        self._observe_at("s3_03_obs_hold", {"actor_1": (4520.0, 0.0, 10320.0)})
        start, end = self._alloc(12000)
        args = _pack_args(
            {"mode": "HOLD", "actor_id": "actor_1"},
            {"duration_ms": 10000.0, "sample_step_ms": 500.0},
        )
        rows = [
            _brow(seq_n=1, tick_ms=start + 5000, dtsum_ms=5000, x_m=4520.0, z_m=10320.0, max_dist_tick_m=0.0),
            _brow(seq_n=2, tick_ms=start + 8000, dtsum_ms=8000, x_m=4520.0, z_m=10320.0, max_dist_tick_m=0.0),
            _brow(seq_n=3, tick_ms=start + 10000, dtsum_ms=10000, x_m=4520.0, z_m=10320.0, max_dist_tick_m=0.0),
        ]
        hold = self.add_job("s3_03_hold", "act_behaviour_run", args, rows, B_NCOLS, B_SCOLS,
                            "actor:actor_1", start, end)
        self._observe_at("s3_03_obs_loop", {"actor_1": (4520.0, 0.0, 10320.0)})
        start2, end2 = self._alloc(65000)
        args2 = _pack_args(
            {"mode": "LOOP", "actor_id": "actor_1"},
            {"duration_ms": 60000.0, "sample_step_ms": 500.0},
            ["wp_x_m", "wp_y_m", "wp_z_m"], None,
            [{"wp_x_m": 4520.0, "wp_y_m": 0.0, "wp_z_m": 10320.0},
             {"wp_x_m": 4532.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}],
        )
        rows2 = [
            _brow(seq_n=1, tick_ms=start2 + 5000, dtsum_ms=5000, x_m=4520.0, z_m=10320.0,
                  wp_x_m=4520.0, wp_z_m=10320.0, mark_state="en_marca",
                  legs_completed_n=1.0, path_len_m=12.0),
            _brow(seq_n=2, tick_ms=start2 + 10000, dtsum_ms=10000, x_m=4532.0, z_m=10320.0,
                  wp_x_m=4532.0, wp_z_m=10320.0, mark_state="en_marca",
                  legs_completed_n=2.0, path_len_m=24.0),
            _brow(seq_n=3, tick_ms=start2 + 20000, dtsum_ms=20000, x_m=4520.0, z_m=10320.0,
                  wp_x_m=4520.0, wp_z_m=10320.0, mark_state="en_marca",
                  legs_completed_n=3.0, path_len_m=36.0),
            _brow(seq_n=4, tick_ms=start2 + 30000, dtsum_ms=30000, x_m=4532.0, z_m=10320.0,
                  wp_x_m=4532.0, wp_z_m=10320.0, mark_state="en_marca",
                  legs_completed_n=4.0, path_len_m=48.0),
            _brow(seq_n=5, tick_ms=start2 + 45000, dtsum_ms=45000, x_m=4520.0, z_m=10320.0,
                  wp_x_m=4520.0, wp_z_m=10320.0, mark_state="en_marca",
                  legs_completed_n=5.0, path_len_m=60.0),
            _brow(seq_n=6, tick_ms=start2 + 60000, dtsum_ms=60000, x_m=4532.0, z_m=10320.0,
                  wp_x_m=4532.0, wp_z_m=10320.0, mark_state="en_marca",
                  legs_completed_n=6.0, path_len_m=72.0),
        ]
        loop = self.add_job("s3_03_loop", "act_behaviour_run", args2, rows2, B_NCOLS, B_SCOLS,
                            "actor:actor_1", start2, end2)
        self.scenario.append({"check": "S3-03", "kind": "hold", "actor_id": "actor_1",
                              "start_op_id": hold["start_id"], "page_op_ids": hold["page_ids"], "t_ms": self._t()})
        self.scenario.append({"check": "S3-03", "kind": "loop", "actor_id": "actor_1",
                              "start_op_id": loop["start_id"], "page_op_ids": loop["page_ids"], "t_ms": self._t()})

    def build_s3_04(self):
        for entry in self.fixtures["emotes"]["catalog"]:
            key = entry["emote_key"]
            eid = float(entry["emote_id"])
            cid = float(entry["cmd_id"])
            start, end = self._alloc(4000)
            args = _pack_args(
                {"emote_key": key, "test_case": "normal", "actor_id": "actor_1"},
                {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
            )
            req = start + 100
            rows = [
                _erow(seq_n=1, req_seq_n=1.0, tick_ms=req, req_tick_ms=req,
                      expected_emote_id=eid, expected_cmd_id=cid, max_cb_inst_at_req_n=10.0,
                      emote_key=key, row_kind="event", emote_state="pedido", observed_end_cause=""),
                _erow(seq_n=2, req_seq_n=1.0, tick_ms=req + 500, req_tick_ms=req,
                      start_tick_ms=req + 500, expected_emote_id=eid, expected_cmd_id=cid,
                      cb_inst_id=11.0, max_cb_inst_at_req_n=10.0, observed_emote_id=eid,
                      anim_cmd_id=cid, anim_state_n=7.0, can_play_emote_b=0.0,
                      emote_key=key, row_kind="event", emote_state="en_curso", observed_end_cause=""),
                _erow(seq_n=3, req_seq_n=1.0, tick_ms=req + 3500, req_tick_ms=req,
                      start_tick_ms=req + 500, end_tick_ms=req + 3500, expected_emote_id=eid,
                      expected_cmd_id=cid, cb_inst_id=11.0, max_cb_inst_at_req_n=10.0,
                      observed_emote_id=eid, anim_cmd_id=cid, anim_state_n=7.0,
                      on_finish_called_b=1.0, raw_p_canceled_b=0.0, exp_pending_id=0.0,
                      emote_key=key, row_kind="event", emote_state="terminado",
                      observed_end_cause="cb_normal"),
            ]
            job = self.add_job(f"s3_04_{key}", "act_emote_run", args, rows, E_NCOLS, E_SCOLS,
                               "actor:actor_1", start, end)
            self.scenario.append({"check": "S3-04", "kind": "emote", "emote_key": key,
                                  "actor_id": "actor_1", "start_op_id": job["start_id"],
                                  "page_op_ids": job["page_ids"], "t_ms": self._t()})

    def build_s3_05(self):
        self._observe_at("s3_05_obs_urban", {"actor_1": (4600.0, 0.0, 10300.0)})
        self._observe_at("s3_05_obs_open", {"actor_2": (4400.0, 0.0, 9800.0)})
        start = self.job_t
        end = start + 600000
        self.job_t = end + 1000
        offsets = ((10.0, 0.0), (-10.0, 0.0), (0.0, 10.0), (0.0, -10.0), (5.0, 5.0), (-5.0, -5.0))
        for name, actor, cx, cz, buildings in (
            ("urban", "actor_1", 4600.0, 10300.0, 5.0),
            ("open", "actor_2", 4400.0, 9800.0, 1.0),
        ):
            args = _pack_args(
                {"mode": "ROAM", "actor_id": actor},
                {"radius_m": 15.0, "duration_ms": 600000.0, "sample_step_ms": 5000.0},
            )
            pts = [(cx + dx, cz + dz) for dx, dz in offsets]
            rows = []
            prev = None
            path = 0.0
            max_dc = 0.0
            for i, (x, z) in enumerate(pts):
                dc = math.hypot(x - cx, z - cz)
                if prev is not None:
                    path += math.hypot(x - prev[0], z - prev[1])
                prev = (x, z)
                max_dc = max(max_dc, dc)
                rows.append(
                    _brow(seq_n=float(i + 1), frame=float(i + 1), tick_ms=start + 120000 * i,
                          dtsum_ms=120000 * i, x_m=x, z_m=z,
                          wp_x_m=x, wp_y_m=0.0, wp_z_m=z, dist_center_m=dc,
                          max_dist_tick_m=max_dc, path_len_m=path, dest_reached_n=float(i + 1),
                          buildings_near_n=buildings, ticks_checked_n=1000.0,
                          out_of_radius_ticks_n=0.0, mark_state="en_marca")
                )
            job = self.add_job(f"s3_05_{name}", "act_behaviour_run", args, rows, B_NCOLS, B_SCOLS,
                               f"actor:{actor}", start, end)
            self.scenario.append({"check": "S3-05", "kind": f"roam_{name}", "actor_id": actor,
                                  "start_op_id": job["start_id"], "page_op_ids": job["page_ids"],
                                  "t_ms": self._t()})

    def combat_stage_payload(self, dist):
        return wire.pack_payload(
            {"infected_id": "inf_1", "faction_class": "eAIFactionRaiders"},
            {"init_dist_m": float(dist), "actor_health_init": 100.0, "inf_health_init": 80.0,
             "inf_x0_m": 4520.0 + float(dist), "inf_z0_m": 10320.0, "tick_ms": 500.0, "frame": 10.0})

    def add_combat_stage(self, name, actor, dist):
        fx = self.fixtures["combat"]
        return self.add_op(name, "act_combat_stage",
                           _pack_args({"actor_id": actor, "faction_key": fx["faction_key"],
                                       "infected_class": fx["infected_class"]}, {"dist_m": float(dist)}),
                           payload=self.combat_stage_payload(dist))

    def build_s3_06(self):
        self._observe_at("s3_06_obs", {"actor_2": (4520.0, 0.0, 10320.0)})
        self.add_combat_stage("s3_06_stage", "actor_2", 4.0)
        for name, actor, threat, state in (
            ("unreachable", "actor_2", "none", "no_alcanzada"),
            ("require_threat", "actor_2", "require_threat", "no_alcanzada"),
        ):
            start, end = self._alloc(15000)
            mark = (4540.0, 10320.0) if threat == "require_threat" else (4520.0, 10340.0)
            args = _pack_args(
                {"mode": "ONCE", "threat_case": threat, "actor_id": actor},
                {"reach_timeout_ms": 15000.0, "sample_step_ms": 500.0},
                ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                [{"wp_x_m": mark[0], "wp_y_m": 0.0, "wp_z_m": mark[1]}],
            )
            combat = {}
            if threat == "require_threat":
                combat = {
                    "faction_class": "eAIFactionRaiders",
                    "infected_id": "inf_1",
                    "inf_health": 80.0,
                    "actor_health": 100.0,
                    "actor_fighting_b": 1.0,
                    "inf_chase_disp_m": 0.0,
                    "combat_obs_tick_ms": start + 500,
                }
            rows = [
                _brow(seq_n=1, tick_ms=start + 500, dtsum_ms=500, dist_mark_m=20.0,
                      x_m=4520.0, z_m=10320.0, wp_x_m=mark[0], wp_z_m=mark[1],
                      mark_state="en_ruta", **combat),
                _brow(seq_n=2, tick_ms=start + 14000, dtsum_ms=14000, dist_mark_m=19.0,
                      x_m=4520.0, z_m=10321.0, wp_x_m=mark[0], wp_z_m=mark[1],
                      mark_state=state, **combat),
            ]
            self._observe_at(f"s3_06_obs_{name}", {"actor_2": (4520.0, 0.0, 10320.0)})
            job = self.add_job(f"s3_06_{name}", "act_behaviour_run", args, rows, B_NCOLS, B_SCOLS,
                               f"actor:{actor}", start, end)
            self.scenario.append({"check": "S3-06", "kind": name, "actor_id": actor,
                                  "start_op_id": job["start_id"], "page_op_ids": job["page_ids"],
                                  "t_ms": self._t()})

    def build_s3_07(self):
        self.add_combat_stage("s3_07_stage", "actor_2", 2.5)
        start, end = self._alloc(10000)
        args = _pack_args(
            {"test_case": "require_combat", "actor_id": "actor_2", "emote_key": "nod"},
            {"combat_wait_ms": 5000.0, "start_timeout_ms": 5000.0, "sample_step_ms": 250.0},
        )
        rows = [
            _erow(seq_n=1, req_seq_n=1.0, tick_ms=start + 1000, req_tick_ms=start + 1000,
                  combat_obs_tick_ms=start + 1000, infected_id="inf_1", inf_health=80.0,
                  actor_health=100.0, faction_class="eAIFactionRaiders", actor_fighting_b=1.0,
                  inf_chase_disp_m=0.0, emote_state="rechazado", raw_p_canceled_b=-1.0,
                  expected_emote_id=58.0, expected_cmd_id=1109.0),
        ]
        job = self.add_job("s3_07_combat", "act_emote_run", args, rows, E_NCOLS, E_SCOLS,
                           "actor:actor_2", start, end)
        self.scenario.append({"check": "S3-07", "kind": "require_combat", "actor_id": "actor_2",
                              "start_op_id": job["start_id"], "page_op_ids": job["page_ids"],
                              "t_ms": self._t()})

    def build_s3_08_09(self, want_08=True, want_09=True):
        unknown = self.add_op("s3_unknown", "act_emote_run",
                              _pack_args({"emote_key": "unknown_test_emote", "test_case": "normal",
                                          "actor_id": "actor_1"}), status="rejected", reason="unknown_emote")
        if want_08:
            self.scenario.append({"check": "S3-08", "kind": "unknown_emote", "op_id": unknown, "t_ms": self._t()})

        # cancel_before_start
        start, end = self._alloc(1000)
        cancel = start + 1000
        args = _pack_args({"emote_key": "nod", "test_case": "cancel_before_start", "actor_id": "actor_1"},
                          {"start_timeout_ms": 5000.0, "sample_step_ms": 250.0, "post_watch_ms": 3000.0})
        main_rows = [
            _erow(seq_n=1, req_seq_n=1.0, tick_ms=start + 500, req_tick_ms=start + 500,
                  can_play_emote_b=0.0, exp_pending_id=58.0, emote_key="nod",
                  row_kind="event", emote_state="pedido", observed_end_cause=""),
        ]
        before = self.add_job("s3_cancel_before", "act_emote_run", args, main_rows, E_NCOLS, E_SCOLS,
                              "actor:actor_1", start, end, state="stopped", onjobend_ms=cancel)
        stop_before = self.add_stop("s3_stop_before", "s3_cancel_before")
        pstart, pend = self._alloc(3000)
        post_args = _pack_args({"emote_key": "nod", "test_case": "post_stop_watch", "actor_id": "actor_1"},
                               {"sample_step_ms": 250.0, "post_watch_ms": 3000.0})
        post_rows = [
            _erow(seq_n=2, req_seq_n=1.0, tick_ms=cancel, req_tick_ms=start + 500,
                  cancel_req_tick_ms=cancel, cleanup_tick_ms=cancel, exp_pending_id=0.0,
                  emote_key="nod", row_kind="event", emote_state="cancelado", observed_end_cause=""),
            _erow(seq_n=3, req_seq_n=1.0, tick_ms=pstart + 1500, req_tick_ms=start + 500,
                  cancel_req_tick_ms=cancel, cleanup_tick_ms=cancel, exp_pending_id=0.0,
                  emote_key="nod", row_kind="periodic", emote_state="cancelado", observed_end_cause=""),
            _erow(seq_n=4, req_seq_n=1.0, tick_ms=pstart + 3000, req_tick_ms=start + 500,
                  cancel_req_tick_ms=cancel, cleanup_tick_ms=cancel, exp_pending_id=0.0,
                  emote_key="nod", row_kind="periodic", emote_state="cancelado", observed_end_cause=""),
        ]
        self._densify_quiet(post_rows, cancel, pstart + 3000)
        post_before = self.add_job("s3_post_before", "act_emote_run", post_args, post_rows, E_NCOLS, E_SCOLS,
                                   "actor:actor_1", pstart, pend)
        for check in (("S3-08", want_08), ("S3-09", want_09)):
            if check[1]:
                self.scenario.append({"check": check[0], "kind": "cancel_before_start", "actor_id": "actor_1",
                                      "start_op_id": before["start_id"], "page_op_ids": before["page_ids"],
                                      "stop_op_id": stop_before,
                                      "post_watch_start_op_id": post_before["start_id"],
                                      "post_watch_page_op_ids": post_before["page_ids"], "t_ms": self._t()})

        # cancel_after_start
        start, end = self._alloc(2800)
        cancel = start + 2000
        cleanup = start + 2800
        args = _pack_args({"emote_key": "nod", "test_case": "cancel_after_start", "actor_id": "actor_1"},
                          {"start_timeout_ms": 5000.0, "sample_step_ms": 250.0, "post_watch_ms": 3000.0})
        main_rows = [
            _erow(seq_n=1, req_seq_n=1.0, tick_ms=start + 500, req_tick_ms=start + 500,
                  exp_pending_id=58.0, emote_key="nod", row_kind="event", emote_state="pedido"),
            _erow(seq_n=2, req_seq_n=1.0, tick_ms=start + 1000, req_tick_ms=start + 500,
                  start_tick_ms=start + 1000, cb_inst_id=6.0, max_cb_inst_at_req_n=5.0,
                  expected_emote_id=58.0, observed_emote_id=58.0, expected_cmd_id=1109.0,
                  anim_cmd_id=1109.0, anim_state_n=7.0, can_play_emote_b=0.0,
                  em_is_playing_b=1.0, em_cb_present_b=1.0, exp_pending_id=58.0,
                  emote_key="nod", row_kind="event", emote_state="en_curso"),
            _erow(seq_n=3, req_seq_n=1.0, tick_ms=cancel, req_tick_ms=start + 500,
                  start_tick_ms=start + 1000, cancel_req_tick_ms=cancel, cb_inst_id=6.0,
                  max_cb_inst_at_req_n=5.0, expected_emote_id=58.0, observed_emote_id=58.0,
                  expected_cmd_id=1109.0, anim_cmd_id=1109.0, anim_state_n=7.0,
                  can_play_emote_b=0.0, em_is_playing_b=1.0, em_cb_present_b=1.0,
                  exp_pending_id=58.0, emote_key="nod", row_kind="event", emote_state="cancelado"),
            _erow(seq_n=4, req_seq_n=1.0, tick_ms=start + 2500, req_tick_ms=start + 500,
                  start_tick_ms=start + 1000, cancel_req_tick_ms=cancel, end_tick_ms=start + 2500,
                  cb_inst_id=6.0, max_cb_inst_at_req_n=5.0, expected_emote_id=58.0,
                  observed_emote_id=58.0, expected_cmd_id=1109.0, anim_cmd_id=1109.0,
                  anim_state_n=7.0, on_finish_called_b=1.0, raw_p_canceled_b=1.0,
                  can_play_emote_b=0.0, em_is_playing_b=1.0, em_cb_present_b=1.0,
                  exp_pending_id=58.0, emote_key="nod", row_kind="event",
                  emote_state="cancelado", observed_end_cause="cb_canceled"),
            _erow(seq_n=5, req_seq_n=1.0, tick_ms=cleanup, req_tick_ms=start + 500,
                  start_tick_ms=start + 1000, cancel_req_tick_ms=cancel, cleanup_tick_ms=cleanup,
                  end_tick_ms=start + 2500, cb_inst_id=6.0, max_cb_inst_at_req_n=5.0,
                  expected_emote_id=58.0, observed_emote_id=58.0, expected_cmd_id=1109.0,
                  anim_cmd_id=1109.0, anim_state_n=7.0, on_finish_called_b=1.0,
                  raw_p_canceled_b=1.0, emote_key="nod", row_kind="event",
                  emote_state="cancelado", observed_end_cause="cb_canceled"),
        ]
        after = self.add_job("s3_cancel_after", "act_emote_run", args, main_rows[:2], E_NCOLS, E_SCOLS,
                             "actor:actor_1", start, cancel, state="stopped", onjobend_ms=cancel)
        stop_after = self.add_stop("s3_stop_after", "s3_cancel_after")
        pstart, pend = self._alloc(3000)
        post_args = _pack_args({"emote_key": "nod", "test_case": "post_stop_watch", "actor_id": "actor_1"},
                               {"sample_step_ms": 250.0, "post_watch_ms": 3000.0})
        post_rows = list(main_rows[2:]) + [
            _erow(seq_n=6, req_seq_n=1.0, tick_ms=pstart + 1500, req_tick_ms=start + 500,
                  start_tick_ms=start + 1000, cancel_req_tick_ms=cancel, cleanup_tick_ms=cleanup,
                  end_tick_ms=start + 2500, cb_inst_id=6.0, max_cb_inst_at_req_n=5.0,
                  expected_emote_id=58.0, observed_emote_id=58.0, expected_cmd_id=1109.0,
                  anim_cmd_id=1109.0, anim_state_n=7.0, on_finish_called_b=1.0,
                  raw_p_canceled_b=1.0, emote_key="nod", row_kind="periodic",
                  emote_state="cancelado", observed_end_cause="cb_canceled"),
            _erow(seq_n=7, req_seq_n=1.0, tick_ms=pstart + 3000, req_tick_ms=start + 500,
                  start_tick_ms=start + 1000, cancel_req_tick_ms=cancel, cleanup_tick_ms=cleanup,
                  end_tick_ms=start + 2500, cb_inst_id=6.0, max_cb_inst_at_req_n=5.0,
                  expected_emote_id=58.0, observed_emote_id=58.0, expected_cmd_id=1109.0,
                  anim_cmd_id=1109.0, anim_state_n=7.0, on_finish_called_b=1.0,
                  raw_p_canceled_b=1.0, emote_key="nod", row_kind="periodic",
                  emote_state="cancelado", observed_end_cause="cb_canceled"),
        ]
        self._densify_quiet(post_rows, cleanup, pstart + 3000)
        post_after = self.add_job("s3_post_after", "act_emote_run", post_args, post_rows, E_NCOLS, E_SCOLS,
                                  "actor:actor_1", pstart, pend)
        for check in (("S3-08", want_08), ("S3-09", want_09)):
            if check[1]:
                self.scenario.append({"check": check[0], "kind": "cancel_after_start", "actor_id": "actor_1",
                                      "start_op_id": after["start_id"], "page_op_ids": after["page_ids"],
                                      "stop_op_id": stop_after,
                                      "post_watch_start_op_id": post_after["start_id"],
                                      "post_watch_page_op_ids": post_after["page_ids"], "t_ms": self._t()})

        # interrupt_between_samples
        start, end = self._alloc(1500)
        args = _pack_args({"emote_key": "nod", "test_case": "interrupt_between_samples", "actor_id": "actor_1"},
                          {"sample_step_ms": 500.0, "post_watch_ms": 3000.0})
        rows = [
            _erow(seq_n=1, req_seq_n=1.0, tick_ms=start + 100, req_tick_ms=start + 100,
                  periodic_seq_n=1.0, row_kind="periodic", emote_state="pedido",
                  expected_emote_id=58.0, expected_cmd_id=1109.0, exp_pending_id=58.0),
            _erow(seq_n=2, req_seq_n=1.0, tick_ms=start + 200, req_tick_ms=start + 100,
                  start_tick_ms=start + 200, cb_inst_id=6.0, max_cb_inst_at_req_n=5.0,
                  expected_emote_id=58.0, observed_emote_id=58.0, expected_cmd_id=1109.0,
                  anim_cmd_id=1109.0, anim_state_n=7.0, can_play_emote_b=0.0,
                  em_is_playing_b=1.0, em_cb_present_b=1.0, exp_pending_id=58.0,
                  row_kind="event", emote_state="en_curso"),
            _erow(seq_n=3, req_seq_n=1.0, tick_ms=start + 300, req_tick_ms=start + 100,
                  start_tick_ms=start + 200, cancel_req_tick_ms=start + 300, cb_inst_id=6.0,
                  max_cb_inst_at_req_n=5.0, expected_emote_id=58.0, observed_emote_id=58.0,
                  expected_cmd_id=1109.0, anim_cmd_id=1109.0, anim_state_n=7.0,
                  can_play_emote_b=0.0, em_is_playing_b=1.0, em_cb_present_b=1.0,
                  exp_pending_id=58.0, row_kind="event", emote_state="cancelado"),
            _erow(seq_n=4, req_seq_n=1.0, tick_ms=start + 400, req_tick_ms=start + 100,
                  start_tick_ms=start + 200, cancel_req_tick_ms=start + 300,
                  end_tick_ms=start + 400, cb_inst_id=6.0, max_cb_inst_at_req_n=5.0,
                  expected_emote_id=58.0, observed_emote_id=58.0, expected_cmd_id=1109.0,
                  anim_cmd_id=1109.0, anim_state_n=7.0, on_finish_called_b=1.0,
                  raw_p_canceled_b=1.0, can_play_emote_b=0.0, em_is_playing_b=1.0,
                  em_cb_present_b=1.0, exp_pending_id=58.0, row_kind="event",
                  emote_state="cancelado", observed_end_cause="cb_canceled"),
            _erow(seq_n=5, req_seq_n=1.0, tick_ms=start + 500, req_tick_ms=start + 100,
                  periodic_seq_n=2.0, row_kind="periodic", emote_state="cancelado",
                  cb_inst_id=6.0, max_cb_inst_at_req_n=5.0, observed_emote_id=58.0,
                  anim_cmd_id=1109.0,
                  expected_emote_id=58.0, expected_cmd_id=1109.0, exp_pending_id=58.0),
        ]
        interrupt = self.add_job("s3_interrupt", "act_emote_run", args, rows, E_NCOLS, E_SCOLS,
                                 "actor:actor_1", start, end, state="done")
        if want_08:
            self.scenario.append({"check": "S3-08", "kind": "interrupt_between_samples", "actor_id": "actor_1",
                                  "start_op_id": interrupt["start_id"], "page_op_ids": interrupt["page_ids"],
                                  "t_ms": self._t()})

        # never_starts
        start, end = self._alloc(8100)
        cancel = start + 5100
        args = _pack_args({"emote_key": "nod", "test_case": "never_starts", "actor_id": "actor_1"},
                          {"start_timeout_ms": 5000.0, "sample_step_ms": 250.0, "post_watch_ms": 3000.0})
        main_rows = [
            _erow(seq_n=1, req_seq_n=1.0, tick_ms=start + 100, req_tick_ms=start + 100,
                  can_play_emote_b=0.0, exp_pending_id=58.0, row_kind="event",
                  emote_state="pedido", expected_emote_id=58.0, expected_cmd_id=1109.0),
            _erow(seq_n=2, req_seq_n=1.0, tick_ms=cancel, req_tick_ms=start + 100,
                  cancel_req_tick_ms=cancel, cleanup_tick_ms=cancel, exp_pending_id=0.0,
                  row_kind="event", emote_state="agotado", expected_emote_id=58.0,
                  expected_cmd_id=1109.0),
            _erow(seq_n=3, req_seq_n=1.0, tick_ms=cancel + 1500, req_tick_ms=start + 100,
                  cancel_req_tick_ms=cancel, cleanup_tick_ms=cancel, exp_pending_id=0.0,
                  row_kind="periodic", emote_state="agotado", expected_emote_id=58.0,
                  expected_cmd_id=1109.0),
            _erow(seq_n=4, req_seq_n=1.0, tick_ms=cancel + 3000, req_tick_ms=start + 100,
                  cancel_req_tick_ms=cancel, cleanup_tick_ms=cancel, exp_pending_id=0.0,
                  row_kind="periodic", emote_state="agotado", expected_emote_id=58.0,
                  expected_cmd_id=1109.0),
        ]
        self._densify_quiet(main_rows, cancel, cancel + 3000)
        never = self.add_job("s3_never", "act_emote_run", args, main_rows, E_NCOLS, E_SCOLS,
                             "actor:actor_1", start, end, state="done")
        pstart, pend = self._alloc(3000)
        post_args = _pack_args({"emote_key": "nod", "test_case": "post_stop_watch", "actor_id": "actor_1"},
                               {"sample_step_ms": 250.0, "post_watch_ms": 3000.0})
        post_rows = [
            _erow(seq_n=1, req_seq_n=1.0, tick_ms=pstart + 1500, req_tick_ms=start + 100,
                  cancel_req_tick_ms=cancel, cleanup_tick_ms=cancel, exp_pending_id=0.0,
                  row_kind="periodic", emote_state="agotado", expected_emote_id=58.0,
                  expected_cmd_id=1109.0),
            _erow(seq_n=2, req_seq_n=1.0, tick_ms=pstart + 3000, req_tick_ms=start + 100,
                  cancel_req_tick_ms=cancel, cleanup_tick_ms=cancel, exp_pending_id=0.0,
                  row_kind="periodic", emote_state="agotado", expected_emote_id=58.0,
                  expected_cmd_id=1109.0),
        ]
        post_never = self.add_job("s3_post_never", "act_emote_run", post_args, post_rows, E_NCOLS, E_SCOLS,
                                  "actor:actor_1", pstart, pend)
        for check in (("S3-08", want_08), ("S3-09", want_09)):
            if check[1]:
                self.scenario.append({"check": check[0], "kind": "never_starts", "actor_id": "actor_1",
                                      "start_op_id": never["start_id"], "page_op_ids": never["page_ids"],
                                      "t_ms": self._t()})

        # stale_callback_isolation
        start, end = self._alloc(2500)
        args = _pack_args({"emote_key": "nod", "test_case": "stale_callback_isolation", "actor_id": "actor_1"},
                          {"sample_step_ms": 250.0, "post_watch_ms": 3000.0})
        rows = [
            _erow(seq_n=1, req_seq_n=1.0, tick_ms=start + 100, req_tick_ms=start + 100,
                  foreign_cb_events_n=1.0, exp_pending_id=58.0, row_kind="event",
                  emote_state="pedido", expected_emote_id=58.0, expected_cmd_id=1109.0),
            _erow(seq_n=2, req_seq_n=1.0, tick_ms=start + 1000, req_tick_ms=start + 100,
                  foreign_cb_events_n=1.0, cb_inst_id=5.0, max_cb_inst_at_req_n=5.0,
                  exp_pending_id=58.0, row_kind="event", emote_state="pedido",
                  expected_emote_id=58.0, expected_cmd_id=1109.0),
            _erow(seq_n=3, req_seq_n=1.0, tick_ms=start + 2000, req_tick_ms=start + 100,
                  foreign_cb_events_n=1.0, cancel_req_tick_ms=start + 2000,
                  cleanup_tick_ms=start + 2000, exp_pending_id=0.0, row_kind="event",
                  emote_state="cancelado", expected_emote_id=58.0, expected_cmd_id=1109.0),
        ]
        stale = self.add_job("s3_stale", "act_emote_run", args, rows, E_NCOLS, E_SCOLS,
                             "actor:actor_1", start, end, state="done")
        if want_08:
            self.scenario.append({"check": "S3-08", "kind": "stale_callback_isolation", "actor_id": "actor_1",
                                  "start_op_id": stale["start_id"], "page_op_ids": stale["page_ids"],
                                  "t_ms": self._t()})

    def build_s3_11(self):
        obs = self.add_op("s3_11_obs", "act_observe", _pack_args(),
                          payload=self.observe(backend_available=0.0, adapter_ver=""), inst="s8-inst")
        app = self.add_op("s3_11_apply", "act_scene_apply",
                          self.scene_args(props=2, rows=0, cap_mode="no_expansion"),
                          payload=self.apply_payload(props=2.0, actors=0.0), inst="s8-inst")
        post = self.add_op("s3_11_post", "act_observe", _pack_args(), payload=self.observe(world_props=2.0),
                           inst="s8-inst")
        self.scenario.append({"check": "S3-11", "kind": "observe_no_expansion", "observe_op_id": obs, "t_ms": self._t()})
        self.scenario.append({"check": "S3-11", "kind": "apply_props_only", "apply_op_id": app,
                              "observe_op_id": post, "t_ms": self._t()})

    def build_s3_12(self):
        for kind, cap_mode, stage in (
            ("capability_lost", "drop_after_validate",
             {"last_op_validate_tick_ms": 1000.0, "last_op_cap_drop_tick_ms": 1010.0,
              "last_op_revalidate_tick_ms": 1020.0, "last_op_reject_tick_ms": 1030.0}),
            ("no_expansion", "no_expansion", None),
        ):
            inst = "s8-inst" if kind == "no_expansion" else "server-inst"
            base = self.add_op(f"s3_12_base_{kind}", "act_observe", _pack_args(),
                               payload=self.observe(weather_frozen=1.0, mutations=5.0), inst=inst)
            app = self.add_op(f"s3_12_apply_{kind}", "act_scene_apply",
                              self.scene_args(props=2, rows=2, cap_mode=cap_mode),
                              status="rejected", reason="expansion_unavailable", inst=inst)
            post = self.add_op(f"s3_12_post_{kind}", "act_observe", _pack_args(),
                               payload=self.observe(weather_frozen=1.0, world_props=0.0,
                                                    world_actors=0.0, first_effect=-1.0,
                                                    mutations=5.0, stage=stage), inst=inst)
            self.scenario.append({"check": "S3-12", "kind": kind,
                                  "baseline_observe_op_id": base, "apply_op_id": app,
                                  "post_observe_op_id": post, "t_ms": self._t()})

    def build(self, checks=None):
        self.add_hellos()
        wanted = set(s3_eval.CHECK_IDS if checks is None else checks)
        if "S3-00" in wanted:
            self.build_s3_00()
        if "S3-01" in wanted:
            self.build_s3_01()
        if "S3-02" in wanted:
            self.build_s3_02()
        if "S3-03" in wanted:
            self.build_s3_03()
        if "S3-04" in wanted:
            self.build_s3_04()
        if "S3-05" in wanted:
            self.build_s3_05()
        if "S3-06" in wanted:
            self.build_s3_06()
        if "S3-07" in wanted:
            self.build_s3_07()
        if "S3-08" in wanted or "S3-09" in wanted:
            self.build_s3_08_09("S3-08" in wanted, "S3-09" in wanted)
        if "S3-11" in wanted:
            self.build_s3_11()
        if "S3-12" in wanted:
            self.build_s3_12()
        return self

    def write(self, part_dir):
        pdir = Path(part_dir)
        samples = pdir / "samples"
        samples.mkdir(parents=True, exist_ok=True)
        bridge = list(self.bridge)
        # El bridge se escribe en orden de construccion (ops y trabajos
        # intercalados como se emitieron), para acreditar lecturas previas.
        _ordered = sorted(
            [(s.get("seq", 0), "op", s) for s in self.ops.values()]
            + [(s.get("seq", 0), "job", s) for s in self.jobs.values()])
        _scenario_starts = set()
        for _srow in self.scenario:
            for _k in ("start_op_id", "post_watch_start_op_id"):
                if isinstance(_srow.get(_k), str):
                    _scenario_starts.add(_srow[_k])
        _emitted_pages = set()

        def _emit_pages(spec):
            oid = spec["start_id"]
            rows = spec["rows"]
            start = spec["start_ms"]
            end = spec["end_ms"]
            pages_n = max(1, math.ceil(len(rows) / 4)) if rows else 1
            for pno, pid in enumerate(spec["page_ids"]):
                chunk = rows[pno * 4:(pno + 1) * 4]
                pp = wire.pack_payload(
                    scalars_str={"state": spec.get("state", "done")},
                    scalars_num={"rows_total_n": len(rows), "pages_n": pages_n,
                                 "start_tick_ms": start, "end_tick_ms": end,
                                 "elapsed_dtsum_ms": float(spec.get("elapsed_dtsum_ms", end - start)),
                                 "onjobend_tick_ms": spec.get("onjobend_ms", end)},
                    num_cols=spec["ncols"],
                    str_cols=spec["scols"],
                    row_dicts=chunk,
                )
                bridge.append({"ev": "enq", "op_id": pid, "peer": "server", "inst": spec["inst"],
                               "verb": "job_read",
                               "args": _pack_args({"job": oid}, {"page_n": pno}), "t_ms": end})
                bridge.append({"ev": "result", "http": 200, "op_id": pid, "peer": "server",
                               "t_ms": end + 0.5,
                               "result": {"status": "done", "reason": "", "read": _read(pp)}})
            _emitted_pages.add(oid)

        for _seq, _kind, spec in _ordered:
            if _kind == "job":
                oid = spec["start_id"]
                # r9-4: acuse de arranque con la forma del nucleo
                # (FillStartRead: solo job/state/resource, sin ticks).
                start_payload = wire.pack_payload(
                    scalars_str={"job": oid, "resource": spec["resource"], "state": "running"},
                )
                bridge.append({"ev": "enq", "op_id": oid, "peer": "server", "inst": spec["inst"],
                               "verb": spec["verb"], "args": spec["args"], "t_ms": spec["start_ms"]})
                bridge.append({"ev": "result", "http": 200, "op_id": oid, "peer": "server",
                               "t_ms": spec["start_ms"] + 0.5,
                               "result": {"status": spec.get("start_status", "done"),
                                          "reason": spec.get("start_reason", ""),
                                          "read": _read(start_payload)}})
                # Trabajos del escenario: sus paginas van tras su
                # arranque en el bridge, antes de la lectura siguiente.
                if oid in _scenario_starts:
                    _emit_pages(spec)
                continue
            oid = spec["id"]
            bridge.append({"ev": "enq", "op_id": oid, "peer": "server", "inst": spec["inst"],
                           "verb": spec["verb"], "args": spec["args"], "t_ms": spec["t"]})
            read = _read(spec["payload"]) if spec["status"] == "done" and spec["payload"] is not None else {"has": []}
            result = {"status": spec["status"], "reason": spec["reason"], "read": read}
            if spec.get("recv_ms") is not None:
                result["recv_ms"] = spec["recv_ms"]
            bridge.append({"ev": "result", "http": 200, "op_id": oid, "peer": "server",
                           "t_ms": spec["t"] + 0.5,
                           "result": result})
        for spec in self.jobs.values():
            if spec["start_id"] not in _emitted_pages:
                _emit_pages(spec)
        _write_jsonl(samples / "bridge.jsonl", bridge)
        _write_jsonl(samples / "scenario.jsonl", self.scenario)
        gate_core.write_json(pdir / "part.json",
                             {"op_map": [], "op_nonce": self.nonce, "part": pdir.name, "spike_id": "S3"})
        gate_core.write_json(pdir / "manifest.json", self.manifest())

    def manifest(self):
        ident_params = {
            "hold_ms": 2000,
            "lease_ms": 3000,
            "retry_ms": 2000,
            "seed": 20261026,
            "ttl_ms": 5000,
            "wire_cap": self.wire_cap,
            "exp_probe_stamp": self.exp_stamp,
            "exp_pbo_sha256": self.exp_pbo_sha256,
        }
        return {
            "argv": [],
            "both": True,
            "build": self.build_kind,
            "ended_utc": "2026-11-15T00:00:10Z",
            "execution_identity": {
                "fake_peer_pids": {"client": 2, "server": 1},
                "key_sha256": {"client": "b" * 16, "server": "a" * 16},
                "peer_insts": {"client": ["client-inst"], "server": ["server-inst", "s8-inst", "s9-inst"]},
                "port": 9,
            },
            "faults": [],
            "harness": {"git_dirty": self.git_dirty, "git_head": self.head,
                        "platform": "test", "python": "3.14"},
            "id": "S3",
            "identity": {
                "build": self.build_kind,
                "git_dirty": self.git_dirty,
                "git_head": self.head,
                "params": ident_params,
                "pbo_sha256": None,
                "peer_builds": {"client": self.build_kind, "server": self.build_kind},
                "probe_stamp": self.core_stamp,
            },
            "kind": "spike",
            "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000,
                       "run_id": "abcd1234", "seed": 20261026, "ttl_ms": 5000},
            "schema": gate_core.SCHEMA_MANIFEST,
            "started_utc": "2026-11-15T00:00:00Z",
        }


def _make_repo(tmp):
    root = Path(tmp) / "repo"
    root.mkdir()
    head = _init_repo(root)
    core_stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=root)
    exp_stamp = s3_eval.compute_exp_stamp_at_commit(head, repo_root=root)
    return root, head, core_stamp, exp_stamp


def _new_case(root, head, core_stamp, exp_stamp, **kwargs):
    return Case(root, head, core_stamp, exp_stamp, **kwargs)


def _set_job_rows(case, job_name, rows):
    job = case.jobs[job_name]
    job["rows"] = rows
    pages = max(1, math.ceil(len(rows) / 4)) if rows else 1
    job["page_ids"] = [case._id() for _ in range(pages)]
    for srow in case.scenario:
        if srow.get("start_op_id") == job["start_id"]:
            srow["page_op_ids"] = job["page_ids"]
        if srow.get("post_watch_start_op_id") == job["start_id"]:
            srow["post_watch_page_op_ids"] = job["page_ids"]
    return job


def _eval_case(case, root, part_name="part"):
    part = Path(root).parent / part_name
    case.write(part)
    return s3_eval.evaluate(part, repo_root=root)


def _check(verdict, cid):
    return next(c for c in verdict["checks"] if c["id"] == cid)


def _set_scalar_num(payload, key, value):
    nk = list(payload["nk"])
    nv = list(payload["nv"])
    if key in nk:
        nv[nk.index(key)] = value
    else:
        nk.append(key)
        nv.append(value)
    payload["nk"] = nk
    payload["nv"] = nv


def _set_scalar_str(payload, key, value):
    sk = list(payload["sk"])
    sv = list(payload["sv"])
    if key in sk:
        sv[sk.index(key)] = value
    else:
        sk.append(key)
        sv.append(value)
    payload["sk"] = sk
    payload["sv"] = sv


def _row(payload, col, row_index, value):
    _set_cell(payload, col, row_index, value)


def _set_all_observe_y(case, y):
    """Pone a ``y`` la altura de todas las lecturas act_observe del caso."""
    for spec in case.ops.values():
        payload = spec.get("payload")
        if not isinstance(payload, dict) or list(payload.get("ncol") or []) != list(O_NCOLS):
            continue
        idx = list(payload["ncol"]).index("y_m")
        width = len(payload["ncol"])
        for r in range(int(payload.get("rows", 0))):
            payload["ncell"][r * width + idx] = float(y)


def _append_payload_row(payload, num_vals, str_vals):
    payload["ncell"] = list(payload["ncell"]) + [num_vals[c] for c in payload["ncol"]]
    payload["scell"] = list(payload["scell"]) + [str_vals[c] for c in payload["scol"]]
    payload["rows"] += 1


def _reverse_payload_rows(payload):
    data = wire.unpack_payload(payload)
    rebuilt = wire.pack_payload(
        scalars_str=data["str"],
        scalars_num=data["num"],
        num_cols=data["ncol"],
        str_cols=data["scol"],
        row_dicts=list(reversed(data["rows"])),
    )
    payload.clear()
    payload.update(rebuilt)


def _bad_fixtures(tmpdir, *, emote_key="nod", emote_id=7):
    dst = Path(tmpdir) / "fixtures"
    shutil.copytree(FIXTURES_DIR, dst)
    emotes = gate_core.read_json(dst / "s3_emotes.json")
    for entry in emotes["catalog"]:
        if entry["emote_key"] == emote_key:
            entry["emote_id"] = emote_id
    gate_core.write_json(dst / "s3_emotes.json", emotes)
    return dst


class S3EvidenceTestBase(unittest.TestCase):
    """Repositorio git sintetico y evaluacion de una parte construida en memoria."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root, self.head, self.core, self.exp = _make_repo(self._tmp.name)

    def case(self, **kwargs):
        return _new_case(self.root, self.head, self.core, self.exp, **kwargs)

    def evaluate(self, case, part_name="part", fixtures_dir=None):
        part = Path(self.root).parent / part_name
        case.write(part)
        return s3_eval.evaluate(part, repo_root=self.root, fixtures_dir=fixtures_dir)

    def assert_not_pass(self, verdict, cid, statuses=("fail",)):
        chk = _check(verdict, cid)
        self.assertIn(chk["status"], statuses, chk)
        self.assertNotEqual(verdict["exit_code"], 0, verdict)
        return chk


class S3HealthyRunTests(unittest.TestCase):
    def test_healthy_full_run_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, head, core, exp = _make_repo(tmp)
            case = _new_case(root, head, core, exp)
            case.build()
            verdict = _eval_case(case, root, "run")
            self.assertEqual(verdict["exit_code"], 0, verdict)
            self.assertEqual(verdict["verdict"], "PASA")
            for c in verdict["checks"]:
                self.assertEqual(c["status"], "pass", c)
            self.assertEqual(verdict["c4_m1"], "PASA")
            self.assertEqual(verdict["c4_m2"], "pendiente")
            self.assertEqual(verdict["c4_status"], "m1=PASA; m2=pendiente")


class S3CheckNegativeTests(S3EvidenceTestBase):
    """Una negativa por check: la corrida sana con una sola alteracion que lo viola."""

    def test_neg_s3_00_observed_adapter_stamp(self):
        case = self.case()
        case.build()
        _set_scalar_str(case.ops["s3_00_observe"]["payload"], "adapter_ver",
                        "dsbx-qa-exp1+deadbeefdeadbeef")
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-00", ("missing",))
        self.assertIn("artifact_unverified", chk["detail"])

    def test_neg_s3_01_pre_gear_sweep_incomplete(self):
        case = self.case()
        case.build()
        _set_scalar_num(case.ops["s3_01_apply1"]["payload"], "pre_gear_cleared_n", 0.0)
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-01")
        self.assertIn("pre_gear_sweep", chk["detail"])

    def test_neg_s3_02_initial_distance_not_twenty(self):
        # D1: la posicion inicial sale de la acreditada (observe previo),
        # no de la fila 0; la negativa mueve ambas a 21 m de la marca.
        case = self.case()
        case.build()
        case.jobs["s3_02_once"]["rows"][0]["x_m"] = 4519.0
        # r8: manda la ultima lectura vigente (obs2); se mueven ambas.
        for op_name in ("s3_01_obs1", "s3_01_obs2"):
            payload = case.ops[op_name]["payload"]
            for i in range(5):
                _set_cell(payload, "x_m", i, 4519.0)
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-02")
        self.assertIn("initial_distance:21.000000", chk["detail"])

    def test_neg_s3_03_loop_window_short(self):
        case = self.case()
        case.build()
        last = case.jobs["s3_03_loop"]["rows"][-1]
        last["dtsum_ms"] = 59000.0
        last["tick_ms"] = 59000.0
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-03")
        self.assertIn("loop_window_short", chk["detail"])

    def test_neg_s3_04_wrong_observed_emote(self):
        case = self.case()
        case.build()
        for row in case.jobs["s3_04_nod"]["rows"]:
            row["observed_emote_id"] = 59.0
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-04")
        self.assertIn("nod:observed_ids", chk["detail"])

    def test_neg_s3_05_roam_leaves_radius(self):
        case = self.case()
        case.build()
        row = case.jobs["s3_05_urban"]["rows"][2]
        row["x_m"] = 4616.0
        row["z_m"] = 10300.0
        row["dist_center_m"] = 16.0
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-05")
        self.assertIn("outside_radius", chk["detail"])

    def test_neg_s3_06_unreachable_marked_as_reached(self):
        case = self.case()
        case.build()
        case.jobs["s3_06_unreachable"]["rows"][-1]["mark_state"] = "en_marca"
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-06")
        self.assertIn("en_marca", chk["detail"])

    def test_neg_s3_07_combat_emote_terminated(self):
        case = self.case()
        case.build()
        case.jobs["s3_07_combat"]["rows"][0]["emote_state"] = "terminado"
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-07")
        self.assertIn("terminated_under_combat", chk["detail"])

    def test_neg_s3_08_cancellation_only_as_label(self):
        case = self.case()
        case.build()
        for row in case.jobs["s3_cancel_before"]["rows"] + case.jobs["s3_post_before"]["rows"]:
            row["emote_state"] = "agotado"
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-08")
        self.assertIn("cancel_before_start:not_canceled", chk["detail"])

    def test_neg_s3_09_drain_over_limit(self):
        case = self.case()
        case.build()
        start = case.jobs["s3_cancel_after"]["start_ms"]
        for row in case.jobs["s3_post_after"]["rows"]:
            if row.get("cleanup_tick_ms"):
                row["cleanup_tick_ms"] = start + 3500.0
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-09")
        self.assertIn("cancel_after_start:drain_too_long", chk["detail"])

    def test_neg_s3_10_fixture_contradicts_catalog(self):
        case = self.case()
        case.build(checks={"S3-00"})
        bad = _bad_fixtures(self._tmp.name, emote_key="nod", emote_id=7)
        verdict = self.evaluate(case, fixtures_dir=bad)
        chk = self.assert_not_pass(verdict, "S3-10")
        self.assertIn("emote_catalog_mismatch", chk["detail"])

    def test_neg_s3_11_backend_still_available_without_expansion(self):
        case = self.case()
        case.build()
        _set_scalar_num(case.ops["s3_11_obs"]["payload"], "backend_available_b", 1.0)
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-11")
        self.assertIn("backend_still_available", chk["detail"])

    def test_neg_s3_12_effect_before_reject(self):
        case = self.case()
        case.build()
        _set_scalar_num(case.ops["s3_12_post_capability_lost"]["payload"],
                        "last_op_spawned_props_ever_n", 2.0)
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-12")
        self.assertIn("counter_last_op_spawned_props_ever_n", chk["detail"])


class S3SolBlockingNegativeTests(S3EvidenceTestBase):
    """Una negativa por cada BLOQ de Sol: reproduce la fabricacion y exige FALLA/INCONCLUSO."""

    def test_neg_sol01_scene_without_live_entities(self):
        case = self.case()
        case.build()
        _set_scalar_num(case.ops["s3_01_obs1"]["payload"], "world_props_n", 0.0)
        _set_scalar_num(case.ops["s3_01_obs1"]["payload"], "world_actors_n", 0.0)
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-01")
        self.assertIn("world_counts_before_reset", chk["detail"])

    def test_neg_sol02_invented_motion_and_duration(self):
        case = self.case()
        case.build()
        for row in case.jobs["s3_02_once"]["rows"]:
            row["dtsum_ms"] = 500.0
        for row in case.jobs["s3_03_hold"]["rows"]:
            row["dtsum_ms"] = 5000.0
        verdict = self.evaluate(case)
        c02 = self.assert_not_pass(verdict, "S3-02")
        c03 = self.assert_not_pass(verdict, "S3-03")
        self.assertIn("dtsum_not_growing", c02["detail"])
        self.assertIn("hold_dtsum_not_growing", c03["detail"])

    def test_neg_sol03_labels_instead_of_native_events(self):
        case = self.case()
        case.build()
        for row in case.jobs["s3_04_nod"]["rows"]:
            row["cb_inst_id"] = 10.0
            row["observed_emote_id"] = 58.0
            row["anim_cmd_id"] = 1109.0
            row["anim_state_n"] = 7.0
        case.jobs["s3_post_after"]["rows"][1].update(
            {"raw_p_canceled_b": 0.0, "observed_end_cause": "cb_normal", "emote_state": "terminado"}
        )
        verdict = self.evaluate(case)
        c04 = self.assert_not_pass(verdict, "S3-04")
        c08 = self.assert_not_pass(verdict, "S3-08")
        self.assertIn("nod:never_started", c04["detail"])
        self.assertIn("cancel_after_start", c08["detail"])

    def test_neg_sol04_binding_negatives_omitted(self):
        case = self.case()
        case.build(checks={"S3-00"})
        verdict = self.evaluate(case)
        for cid in ("S3-06", "S3-08", "S3-12"):
            chk = self.assert_not_pass(verdict, cid, ("missing",))
            self.assertIn("no_scenario", chk["detail"])
        self.assertEqual(verdict["exit_code"], 2, verdict)

    def test_neg_sol05_injection_absent_from_evidence(self):
        details = []
        for label in (wire.QA_FAULT_NONE, "wrong_emote_played", "fault:wrong_emote_played"):
            case = self.case()
            case.build()
            for row in case.jobs["s3_04_nod"]["rows"]:
                row["observed_emote_id"] = 59.0
            _set_arg_str(case.jobs["s3_04_nod"]["args"], "qa_fault", label)
            verdict = self.evaluate(case)
            chk = self.assert_not_pass(verdict, "S3-04")
            self.assertIn("nod:observed_ids", chk["detail"])
            details.append(chk["detail"])
        self.assertEqual(len(set(details)), 1, details)

    def test_neg_sol06_backend_not_observable(self):
        case = self.case()
        case.build()
        _set_scalar_num(case.ops["s3_00_observe"]["payload"], "backend_available_b", 0.0)
        verdict = self.evaluate(case)
        chk = self.assert_not_pass(verdict, "S3-00")
        self.assertIn("backend_unavailable", chk["detail"])

    def test_neg_sol07_expected_stamp_instead_of_observed(self):
        diag = self.case(build="diag")
        diag.build()
        verdict = self.evaluate(diag)
        self.assertEqual(verdict["exit_code"], 2, verdict)
        self.assertIn("artifact_unverified", verdict["reasons"])

        case = self.case()
        case.build()
        _set_scalar_str(case.ops["s3_00_observe"]["payload"], "adapter_ver",
                        f"dsbx-qa-exp1+{'0' * 16}")
        verdict = self.evaluate(case, part_name="part-stamp")
        chk = self.assert_not_pass(verdict, "S3-00", ("missing",))
        self.assertIn("artifact_unverified", chk["detail"])

    def test_neg_sol08_e1_without_cleanup(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-09"})
        for row in case.jobs["s3_cancel_after"]["rows"] + case.jobs["s3_post_after"]["rows"]:
            row["cleanup_tick_ms"] = 0.0
        verdict = self.evaluate(case, part_name="part-no-cleanup")
        chk = self.assert_not_pass(verdict, "S3-09", ("missing",))
        self.assertIn("cancel_after_start:no_cancel_or_cleanup", chk["detail"])
        self.assertEqual(verdict["exit_code"], 2, verdict)

        case = self.case()
        case.build(checks={"S3-00", "S3-09"})
        case.jobs["s3_cancel_after"]["start_status"] = "rejected"
        case.jobs["s3_cancel_after"]["start_reason"] = "lease_expired"
        verdict = self.evaluate(case, part_name="part-lease-expired")
        chk = self.assert_not_pass(verdict, "S3-09", ("missing",))
        self.assertIn("status:rejected", chk["detail"])
        self.assertEqual(verdict["exit_code"], 2, verdict)

    def test_neg_sol09_two_jobs_on_same_actor(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-02", "S3-03"})
        s2 = case.jobs["s3_02_once"]
        hold = case.jobs["s3_03_hold"]
        hold["start_ms"] = s2["start_ms"] + 1000.0
        hold["end_ms"] = s2["start_ms"] + 4000.0
        verdict = self.evaluate(case)
        self.assertEqual(verdict["exit_code"], 2, verdict)
        self.assertIn("actor_resource_overlap", verdict["reasons"])

    def test_neg_sol10_fixture_contradicts_approved_catalog(self):
        case = self.case()
        case.build()
        bad = _bad_fixtures(self._tmp.name, emote_key="shake", emote_id=41)
        verdict = self.evaluate(case, part_name="part-bad-fixture", fixtures_dir=bad)
        chk = self.assert_not_pass(verdict, "S3-10")
        self.assertIn("emote_catalog_mismatch", chk["detail"])


class S3SolR1BlockingNegativeTests(S3EvidenceTestBase):
    """Negativas de la ronda 4: cada BLOQ de Sol con su reproduccion y motivo."""

    def test_neg_sol1_03_motion_from_observed_positions(self):
        # r7b: S3-01 aporta la lectura (act_observe) que acredita la
        # posicion inicial; sin ella S3-02 seria missing, no never_reached.
        case = self.case()
        case.build(checks={"S3-00", "S3-01", "S3-02", "S3-03"})
        for row in case.jobs["s3_02_once"]["rows"]:
            row.update({"x_m": 4520.0, "z_m": 10320.0, "dist_mark_m": 0.8,
                        "mark_state": "en_marca"})
        verdict = self.evaluate(case, part_name="sol1-03-once")
        chk = self.assert_not_pass(verdict, "S3-02")
        self.assertIn("never_reached", chk["detail"])

        case = self.case()
        case.build(checks={"S3-00", "S3-03"})
        for row in case.jobs["s3_03_loop"]["rows"]:
            row.update({"x_m": 4520.0, "z_m": 10320.0, "wp_x_m": 4520.0, "wp_z_m": 10320.0})
        verdict = self.evaluate(case, part_name="sol1-03-loop")
        chk = self.assert_not_pass(verdict, "S3-03")
        self.assertIn("legs_below_three", chk["detail"])

    def test_neg_sol1_04_gesture_identity_whole_sequence(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-04"})
        case.jobs["s3_04_nod"]["rows"][1]["observed_emote_id"] = 59.0
        verdict = self.evaluate(case, part_name="sol1-04-observed")
        chk = self.assert_not_pass(verdict, "S3-04")
        self.assertIn("nod:observed_ids", chk["detail"])

        case = self.case()
        case.build(checks={"S3-00", "S3-04"})
        case.jobs["s3_04_nod"]["rows"][2]["cb_inst_id"] = 5.0
        verdict = self.evaluate(case, part_name="sol1-04-callback")
        chk = self.assert_not_pass(verdict, "S3-04")
        self.assertIn("nod:callback_changed", chk["detail"])

        case = self.case()
        case.build(checks={"S3-00", "S3-04"})
        case.jobs["s3_04_nod"]["rows"][2]["req_seq_n"] = 2.0
        verdict = self.evaluate(case, part_name="sol1-04-reqseq")
        chk = self.assert_not_pass(verdict, "S3-04")
        self.assertIn("nod:req_seq_mismatch", chk["detail"])

    def test_neg_sol1_05_legacy_resources_and_exclusion(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-02", "S3-03"})
        s2 = case.jobs["s3_02_once"]
        hold = case.jobs["s3_03_hold"]
        s2["resource"] = "act_behaviour"
        hold["resource"] = "act_emote"
        hold["start_ms"] = s2["start_ms"] + 1000.0
        hold["end_ms"] = s2["start_ms"] + 4000.0
        verdict = self.evaluate(case, part_name="sol1-05-resources")
        self.assertEqual(verdict["exit_code"], 2, verdict)
        self.assertTrue(any("actor_resource_mismatch" in r for r in verdict["reasons"]), verdict)

    def test_neg_sol1_06_pages_incomplete_or_foreign(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08"})
        case.jobs["s3_interrupt"]["page_ids"] = case.jobs["s3_interrupt"]["page_ids"][:1]
        verdict = self.evaluate(case, part_name="sol1-06-pages")
        chk = self.assert_not_pass(verdict, "S3-08", ("missing",))
        self.assertIn("interrupt_between_samples:page_no_enq", chk["detail"])

        case = self.case()
        case.build(checks={"S3-00", "S3-08"})
        case.jobs["s3_interrupt"]["inst"] = "ghost-inst"
        verdict = self.evaluate(case, part_name="sol1-06-inst")
        chk = self.assert_not_pass(verdict, "S3-08", ("missing",))
        self.assertIn("interrupt_between_samples:unknown_instance", chk["detail"])

    def test_neg_sol1_07_restarts_mandatory(self):
        # S9 se exige cuando la parte corre S8 (S3-11); ver ronda 6.
        case = self.case()
        case.build(checks={"S3-00", "S3-11"})
        case.scenario = [r for r in case.scenario
                         if r.get("phase") != "S9_restore"]
        verdict = self.evaluate(case, part_name="sol1-07-nos9")
        chk = self.assert_not_pass(verdict, "S3-00", ("missing",))
        self.assertIn("missing_phases", chk["detail"])

        case = self.case()
        case.build(checks={"S3-00", "S3-11"})
        case.ops["s3_00_restore"]["inst"] = "server-inst"
        verdict = self.evaluate(case, part_name="sol1-07-sameinst")
        chk = self.assert_not_pass(verdict, "S3-00", ("missing",))
        self.assertIn("restart_not_accredited", chk["detail"])

    def test_neg_sol1_08_stop_must_be_effective(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08"})
        row = next(r for r in case.scenario
                   if r.get("check") == "S3-08" and r.get("kind") == "cancel_after_start")
        row["stop_op_id"] = "stop-after"
        verdict = self.evaluate(case, part_name="sol1-08-invented")
        chk = self.assert_not_pass(verdict, "S3-08", ("missing",))
        self.assertIn("cancel_after_start:stop_no_enq", chk["detail"])

        case = self.case()
        case.build(checks={"S3-00", "S3-08"})
        case.jobs["s3_cancel_after"]["state"] = "done"
        verdict = self.evaluate(case, part_name="sol1-08-done")
        chk = self.assert_not_pass(verdict, "S3-08", ("missing",))
        self.assertIn("cancel_after_start:job_not_stopped", chk["detail"])

    def test_neg_sol1_09_interruption_never_terminates(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08"})
        start = case.jobs["s3_interrupt"]["start_ms"]
        case.jobs["s3_interrupt"]["rows"].append(
            _erow(seq_n=6, req_seq_n=1.0, tick_ms=start + 600, req_tick_ms=start + 100,
                  start_tick_ms=start + 200, cancel_req_tick_ms=start + 300,
                  end_tick_ms=0.0, on_finish_called_b=1.0,
                  raw_p_canceled_b=0.0, emote_state="terminado",
                  observed_end_cause="cb_normal")
        )
        verdict = self.evaluate(case, part_name="sol1-09-terminated")
        chk = self.assert_not_pass(verdict, "S3-08")
        self.assertIn("interrupt_between_samples:terminated", chk["detail"])

    def test_neg_sol1_11_wardrobe_order_independent(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-01"})
        _reverse_payload_rows(case.ops["s3_01_obs1"]["payload"])
        _reverse_payload_rows(case.ops["s3_01_obs2"]["payload"])
        verdict = self.evaluate(case, part_name="sol1-11-order")
        self.assertEqual(_check(verdict, "S3-01")["status"], "pass", verdict)
        self.assertNotEqual(verdict["exit_code"], 1, verdict)

    def test_neg_sol1_12_environments_by_location_and_census(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-05"})
        urban = case.jobs["s3_05_urban"]["rows"]
        open_rows = case.jobs["s3_05_open"]["rows"]
        for pos, row in enumerate(open_rows):
            dx = urban[pos]["x_m"] - 4600.0
            dz = urban[pos]["z_m"] - 10300.0
            x, z = 4400.0 + dx, 9800.0 + dz
            row.update({"x_m": x, "z_m": z, "wp_x_m": x, "wp_z_m": z})
        verdict = self.evaluate(case, part_name="sol1-12-identical")
        self.assertEqual(_check(verdict, "S3-05")["status"], "pass", verdict)

        case = self.case()
        case.build(checks={"S3-00", "S3-05"})
        for row in case.jobs["s3_05_open"]["rows"]:
            row["buildings_near_n"] = 3.0
        verdict = self.evaluate(case, part_name="sol1-12-open-census")
        chk = self.assert_not_pass(verdict, "S3-05", ("missing",))
        self.assertIn("open:too_many_buildings", chk["detail"])

        case = self.case()
        case.build(checks={"S3-00", "S3-05"})
        for row in case.jobs["s3_05_urban"]["rows"]:
            row["buildings_near_n"] = 0.0
        verdict = self.evaluate(case, part_name="sol1-12-urban-census")
        chk = self.assert_not_pass(verdict, "S3-05", ("missing",))
        self.assertIn("urban:not_enough_buildings", chk["detail"])

    def test_neg_sol1_13_binding_negatives_exact(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-01"})
        rows = [r for r in case.scenario
                if r.get("check") == "S3-01" and r.get("kind") == "reject"]
        slot = next(r for r in rows if r.get("case") == "incompatible_slot")
        slot["case"] = "unknown_class"
        verdict = self.evaluate(case, part_name="sol1-13-dup")
        chk = self.assert_not_pass(verdict, "S3-01")
        self.assertIn("reject_cases", chk["detail"])


def _mut_roam_out_of_radius(case):
    # Brief:184: el destino sale a 22 m y vuelve antes de la muestra siguiente;
    # las muestras quedan dentro y solo lo delatan los contadores por tick.
    for row in case.jobs["s3_05_urban"]["rows"][2:]:
        row.update({"out_of_radius_ticks_n": 18.0, "max_dist_tick_m": 22.0})


def _mut_roam_stand_still(case):
    rows = case.jobs["s3_05_urban"]["rows"]
    x0 = rows[0]["x_m"]
    z0 = rows[0]["z_m"]
    for row in rows:
        row.update({"x_m": x0, "z_m": z0, "wp_x_m": x0, "wp_z_m": z0,
                    "path_len_m": 0.0, "dest_reached_n": 0.0})


def _mut_fsm_is_final_as_reached(case):
    case.jobs["s3_06_unreachable"]["rows"][-1]["mark_state"] = "en_marca"


def _mut_wrong_emote_cmd(case):
    for row in case.jobs["s3_04_nod"]["rows"]:
        row["observed_emote_id"] = 59.0


def _mut_stale_callback_contamination(case):
    for row in case.jobs["s3_stale"]["rows"]:
        row["cb_inst_id"] = 5.0
        row["max_cb_inst_at_req_n"] = 5.0
        row["observed_emote_id"] = 58.0
        row["anim_cmd_id"] = 1109.0
        row["anim_state_n"] = 7.0
    case.jobs["s3_stale"]["rows"][-1]["emote_state"] = "terminado"


def _mut_canceled_emote_as_done(case):
    case.jobs["s3_post_after"]["rows"][1].update(
        {"raw_p_canceled_b": 0.0, "observed_end_cause": "cb_normal", "emote_state": "terminado"}
    )


def _mut_late_emote_after_timeout(case):
    for row in case.jobs["s3_never"]["rows"]:
        row["exp_pending_id"] = 58.0
        row["post_cleanup_cb_count_n"] = 1.0


def _mut_no_clear_on_stop_after_start(case):
    for row in case.jobs["s3_post_after"]["rows"]:
        row["exp_pending_id"] = 58.0


def _mut_combat_emote_as_done(case):
    case.jobs["s3_07_combat"]["rows"][0]["emote_state"] = "terminado"


def _mut_extra_default_gear(case):
    _set_scalar_num(case.ops["s3_01_apply1"]["payload"], "pre_gear_cleared_n", 0.0)
    _append_payload_row(
        case.ops["s3_01_obs1"]["payload"],
        {"x_m": 4520.0, "y_m": 0.0, "z_m": 10320.0, "health_01": 1.0},
        {"actor_id": "actor_1", "real_class": "eAI_SurvivorM_Mirek",
         "slot_name": "Armband", "item_class": "Armband_Red"},
    )


def _mut_props_before_actor_check(case):
    payload = case.ops["s3_12_post_capability_lost"]["payload"]
    _set_scalar_num(payload, "last_op_spawned_props_ever_n", 2.0)
    _set_scalar_num(payload, "last_op_deleted_objects_ever_n", 2.0)
    _set_scalar_num(payload, "last_op_env_writes_ever_n", 1.0)


_MUTATIONS = {
    "roam_out_of_radius": _mut_roam_out_of_radius,
    "roam_stand_still": _mut_roam_stand_still,
    "fsm_is_final_as_reached": _mut_fsm_is_final_as_reached,
    "wrong_emote_cmd": _mut_wrong_emote_cmd,
    "stale_callback_contamination": _mut_stale_callback_contamination,
    "canceled_emote_as_done": _mut_canceled_emote_as_done,
    "late_emote_after_timeout": _mut_late_emote_after_timeout,
    "no_clear_on_stop_after_start": _mut_no_clear_on_stop_after_start,
    "combat_emote_as_done": _mut_combat_emote_as_done,
    "extra_default_gear": _mut_extra_default_gear,
    "props_before_actor_check": _mut_props_before_actor_check,
}


_MUTANT_DETAILS = {
    "roam_stand_still": ("S3-05", "path_below_forty"),
    "extra_default_gear": ("S3-01", "pre_gear_sweep"),
}


class S3Round5RegressionTests(S3EvidenceTestBase):
    """Ronda 5: puntos del implementador (1-3), BLOQ 14 y MEN 15."""

    def test_reg_stop_check_not_mixing_bridge_and_peer_clocks(self):
        # El enq del job_stop lleva t_ms del arnes (bridge, cerca de 0) y las
        # filas tick_ms del peer (muy mayores): no son comparables. La
        # correspondencia acreditada es end_tick_ms del job_read (peer).
        case = self.case()
        case.build(checks={"S3-00", "S3-08", "S3-09"})
        case.ops["s3_stop_after"]["t"] = 1.0
        case.ops["s3_stop_before"]["t"] = 1.0
        verdict = self.evaluate(case, part_name="reg-clock-offset")
        self.assertEqual(_check(verdict, "S3-08")["status"], "pass", verdict)
        self.assertEqual(_check(verdict, "S3-09")["status"], "pass", verdict)

    def test_reg_never_starts_closes_done_without_stop(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08", "S3-09"})
        never_rows = [r for r in case.scenario if r.get("kind") == "never_starts"]
        self.assertTrue(never_rows)
        for row in never_rows:
            self.assertNotIn("stop_op_id", row, row)
        self.assertEqual(case.jobs["s3_never"]["state"], "done")
        verdict = self.evaluate(case, part_name="reg-never-done")
        self.assertEqual(_check(verdict, "S3-08")["status"], "pass", verdict)
        self.assertEqual(_check(verdict, "S3-09")["status"], "pass", verdict)

    def test_reg_missing_adapter_stamp_is_missing_not_fail(self):
        for label, mutate in (
            ("empty", lambda c: _set_scalar_str(
                c.ops["s3_00_observe"]["payload"], "adapter_ver", "")),
            ("unstamped", lambda c: _set_scalar_str(
                c.ops["s3_00_observe"]["payload"], "adapter_ver",
                "dsbx-qa-exp1+unstamped")),
        ):
            with self.subTest(adapter_ver=label):
                case = self.case()
                case.build(checks={"S3-00"})
                mutate(case)
                verdict = self.evaluate(case, part_name=f"reg-stamp-{label}")
                chk = self.assert_not_pass(verdict, "S3-00", ("missing",))
                self.assertIn("artifact_unverified", chk["detail"])
                self.assertEqual(verdict["exit_code"], 2, verdict)

    def test_neg_men15_extra_gear_seen_in_observed_inventory(self):
        # Sin tocar contadores: la prenda de mas esta en el inventario
        # observado y solo eso ya pone S3-01 en fail por el vestuario.
        case = self.case()
        case.build(checks={"S3-00", "S3-01"})
        _append_payload_row(
            case.ops["s3_01_obs1"]["payload"],
            {"x_m": 4520.0, "y_m": 0.0, "z_m": 10320.0, "health_01": 1.0},
            {"actor_id": "actor_1", "real_class": "eAI_SurvivorM_Mirek",
             "slot_name": "Armband", "item_class": "Armband_Red"},
        )
        verdict = self.evaluate(case, part_name="men15-extra-gear")
        chk = self.assert_not_pass(verdict, "S3-01")
        self.assertIn("wardrobe_before_reset", chk["detail"])

    def test_neg_men15_roam_stand_still_seen_in_positions(self):
        # Posiciones observadas inmoviles aunque los contadores reportados
        # digan que hubo recorrido: el evaluador mide las posiciones.
        case = self.case()
        case.build(checks={"S3-00", "S3-05"})
        rows = case.jobs["s3_05_urban"]["rows"]
        x0, z0 = rows[0]["x_m"], rows[0]["z_m"]
        for row in rows:
            row.update({"x_m": x0, "z_m": z0, "wp_x_m": x0, "wp_z_m": z0})
        verdict = self.evaluate(case, part_name="men15-stand-still")
        chk = self.assert_not_pass(verdict, "S3-05")
        self.assertIn("path_below_forty", chk["detail"])


class S3Round6RegressionTests(S3EvidenceTestBase):
    """Ronda 6: PASA falsos y rechazos a un honesto de las revisiones de c6db7e3."""

    def test_reg_r6_stop_chain_and_rows_after_stop(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08", "S3-09"})
        verdict = self.evaluate(case, part_name="r6-stop-ok")
        self.assertEqual(_check(verdict, "S3-08")["status"], "pass", verdict)
        self.assertEqual(_check(verdict, "S3-09")["status"], "pass", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-08", "S3-09"})
        job = case.jobs["s3_cancel_after"]
        job["rows"].append(_erow(seq_n=99, req_seq_n=1.0, tick_ms=job["end_ms"] + 500,
                                  req_tick_ms=job["start_ms"] + 500, emote_key="nod",
                                  row_kind="periodic", emote_state="cancelado"))
        verdict = self.evaluate(case, part_name="r6-stop-late-row")
        self.assertNotEqual(_check(verdict, "S3-08")["status"], "pass", verdict)

    def test_reg_r6_row_after_end_tick_fails(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08", "S3-09"})
        job = case.jobs["s3_cancel_after"]
        job["rows"].append(_erow(seq_n=99, req_seq_n=1.0, tick_ms=job["end_ms"] + 500,
                                  req_tick_ms=job["start_ms"] + 500, emote_key="nod",
                                  row_kind="periodic", emote_state="cancelado"))
        _set_scalar_num(case.ops["s3_stop_after"]["payload"], "rows_total_n", float(len(job["rows"])))
        verdict = self.evaluate(case, part_name="r6-row-after-end")
        self.assertIn("rows_changed_after_stop", _check(verdict, "S3-08")["detail"], verdict)

    def test_reg_r6_cancel_self_before_stop_is_fail(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08", "S3-09"})
        job = case.jobs["s3_cancel_after"]
        job["end_ms"] = job["start_ms"] + 7700.0
        job["onjobend_ms"] = job["start_ms"] + 7700.0
        case.ops["s3_stop_after"]["recv_ms"] = job["end_ms"]
        verdict = self.evaluate(case, part_name="r6-stop-chain")
        self.assertNotEqual(_check(verdict, "S3-08")["status"], "pass", verdict)

    def test_reg_r6_once_mark_from_order_and_dtsum_window(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-02"})
        for row in case.jobs["s3_02_once"]["rows"]:
            row.update({"x_m": 4520.0, "z_m": 10320.0})
            if row["seq_n"] >= 2:
                row.update({"wp_x_m": 4520.2, "wp_z_m": 10320.0, "mark_state": "en_marca"})
        verdict = self.evaluate(case, part_name="r6-once-fake-mark")
        self.assertNotEqual(_check(verdict, "S3-02")["status"], "pass", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-02"})
        for row in case.jobs["s3_02_once"]["rows"]:
            row["dtsum_ms"] = row["dtsum_ms"] * 0.1
        verdict = self.evaluate(case, part_name="r6-once-dtsum")
        self.assertNotEqual(_check(verdict, "S3-02")["status"], "pass", verdict)

    def test_reg_r6_loop_straight_and_boundary_missing(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-03"})
        for i, row in enumerate(case.jobs["s3_03_loop"]["rows"]):
            x = 4520.0 + 7.2 * i
            row.update({"x_m": x, "wp_x_m": x})
        verdict = self.evaluate(case, part_name="r6-loop-straight")
        self.assertNotEqual(_check(verdict, "S3-03")["status"], "pass", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-02"})
        row = case.jobs["s3_02_once"]["rows"][2]
        row.update({"x_m": 4540.0 - 1.500005, "z_m": 10320.0})
        verdict = self.evaluate(case, part_name="r6-boundary")
        self.assertEqual(_check(verdict, "S3-02")["status"], "missing", verdict)

    def test_reg_r6_s306_raw_distance_and_timeout_tick(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-06"})
        for row in case.jobs["s3_06_unreachable"]["rows"]:
            row.update({"x_m": 4520.0, "z_m": 10340.0})
        verdict = self.evaluate(case, part_name="r6-s306-raw")
        self.assertNotEqual(_check(verdict, "S3-06")["status"], "pass", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-06"})
        job = case.jobs["s3_06_unreachable"]
        job["rows"][-1]["tick_ms"] = job["start_ms"] + 15016.0
        verdict = self.evaluate(case, part_name="r6-s306-tick")
        self.assertEqual(_check(verdict, "S3-06")["status"], "pass", verdict)

    def test_reg_r6_roam_tick_counters(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-05"})
        for row in case.jobs["s3_05_urban"]["rows"][2:]:
            row.update({"out_of_radius_ticks_n": 18.0, "max_dist_tick_m": 22.0})
        verdict = self.evaluate(case, part_name="r6-roam-ticks")
        self.assertEqual(_check(verdict, "S3-05")["status"], "fail", verdict)

    def test_reg_r6_actor_from_args_and_s8_instance(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-02", "S3-03"})
        for row in case.scenario:
            row.pop("actor_id", None)
        hold = case.jobs["s3_03_hold"]
        once = case.jobs["s3_02_once"]
        hold["start_ms"] = once["start_ms"] + 1000.0
        hold["end_ms"] = once["start_ms"] + 4000.0
        verdict = self.evaluate(case, part_name="r6-actor-args")
        self.assertEqual(verdict["exit_code"], 2, verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-11"})
        case.ops["s3_11_apply"]["inst"] = "server-inst"
        case.ops["s3_11_post"]["inst"] = "server-inst"
        verdict = self.evaluate(case, part_name="r6-s8-inst")
        self.assertNotEqual(_check(verdict, "S3-11")["status"], "pass", verdict)

    def test_reg_r6_callback_identity_in_cancel_and_normal(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08", "S3-09"})
        for row in case.jobs["s3_post_after"]["rows"]:
            if row.get("cb_inst_id"):
                row["cb_inst_id"] = 5.0
        verdict = self.evaluate(case, part_name="r6-cb-foreign")
        self.assertNotEqual(_check(verdict, "S3-08")["status"], "pass", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-04"})
        case.jobs["s3_04_nod"]["rows"][2]["anim_cmd_id"] = 1110.0
        verdict = self.evaluate(case, part_name="r6-anim-cmd")
        self.assertNotEqual(_check(verdict, "S3-04")["status"], "pass", verdict)

    def test_reg_r6_full_wardrobe_spec_and_part_scope(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-01"})
        args = case.ops["s3_01_apply_incompatible_slot"]["args"]
        _set_cell(args, "wardrobe_spec", 0,
                  "Headgear:HunterPants_Autumn;Body:HikingJacket_Black;Legs:CargoPants_Black;"
                  "Feet:AthleticShoes_Black;Back:AssaultBag_Black")
        verdict = self.evaluate(case, part_name="r6-full-spec")
        self.assertEqual(_check(verdict, "S3-01")["status"], "pass", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-05"})
        case.scenario = [r for r in case.scenario if r.get("phase") != "S9_restore"]
        verdict = self.evaluate(case, part_name="r6-s0-only")
        self.assertEqual(_check(verdict, "S3-00")["status"], "pass", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-12"})
        case.scenario = [r for r in case.scenario
                         if not (r.get("check") == "S3-12" and r.get("kind") == "no_expansion")]
        verdict = self.evaluate(case, part_name="r6-s7-only-pass")
        self.assertEqual(_check(verdict, "S3-12")["status"], "missing", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-12"})
        case.scenario = [r for r in case.scenario
                         if not (r.get("check") == "S3-12" and r.get("kind") == "no_expansion")]
        _set_scalar_num(case.ops["s3_12_post_capability_lost"]["payload"],
                        "last_op_spawned_props_ever_n", 2.0)
        verdict = self.evaluate(case, part_name="r6-s7-only-fail")
        self.assertEqual(_check(verdict, "S3-12")["status"], "fail", verdict)

    def test_reg_r6_stage_negatives(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-06"})
        for row in case.jobs["s3_06_require_threat"]["rows"]:
            row["actor_fighting_b"] = 0.0
        verdict = self.evaluate(case, part_name="r6-neg-threat")
        self.assertEqual(_check(verdict, "S3-06")["status"], "missing", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-08"})
        for row in case.jobs["s3_never"]["rows"]:
            row["emote_state"] = "terminado"
        verdict = self.evaluate(case, part_name="r6-neg-never")
        self.assertNotEqual(_check(verdict, "S3-08")["status"], "pass", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-11", "S3-12"})
        _set_scalar_num(case.ops["s3_12_post_no_expansion"]["payload"],
                        "last_op_spawned_props_ever_n", 2.0)
        verdict = self.evaluate(case, part_name="r6-neg-s8")
        self.assertEqual(_check(verdict, "S3-12")["status"], "fail", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-11"})
        _set_scalar_str(case.ops["s3_00_restore"]["payload"], "adapter_ver",
                        "dsbx-qa-exp1+deadbeefdeadbeef")
        verdict = self.evaluate(case, part_name="r6-neg-s9")
        self.assertEqual(_check(verdict, "S3-00")["status"], "missing", verdict)

    def test_reg_r6_build_mismatch_and_invariance(self):
        case = self.case()
        case.build(checks={"S3-00"})
        for ev in case.bridge:
            if ev.get("ev") == "hello":
                ev["args"]["build"] = "retail"
        verdict = self.evaluate(case, part_name="r6-build-mismatch")
        self.assertEqual(verdict["exit_code"], 2, verdict)
        self.assertIn("build_mismatch", verdict["reasons"], verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-02"})
        clean = self.evaluate(case, part_name="r6-clean")
        part = Path(self.root).parent / "r6-clean"
        gate_core.write_json(part / "injection.json", {"applied": True, "x": 1})
        gate_core.write_json(part / "part.json", {"renamed": True})
        dirty = s3_eval.evaluate(part, repo_root=self.root)
        self.assertEqual([c["status"] for c in dirty["checks"]],
                         [c["status"] for c in clean["checks"]])

    def test_reg_r6_page_sizes_within_wire_cap(self):
        case = self.case()
        case.build()
        part = Path(self.root).parent / "r6-pages"
        case.write(part)
        import json as _json
        for line in (part / "samples" / "bridge.jsonl").read_text(encoding="utf-8").splitlines():
            ev = _json.loads(line)
            if ev.get("ev") == "result":
                body = _json.dumps(ev, ensure_ascii=False).encode("utf-8")
                self.assertLessEqual(len(body), wire.WIRE_CAP, ev.get("op_id"))

    def test_reg_r6_brief_cases_cursor_tree_exppbo_combat_n28(self):
        # Cursor en vivo (N16): el inicio cae en la pagina 1 (>=5a fila) y se lee.
        case = self.case()
        case.build(checks={"S3-00", "S3-04"})
        rows = case.jobs["s3_04_nod"]["rows"]
        req = rows[0]["req_tick_ms"]
        pre = [_erow(seq_n=float(i + 1), req_seq_n=1.0, tick_ms=req - 400 + 100 * i,
                     req_tick_ms=req, expected_emote_id=58.0, expected_cmd_id=1109.0,
                     max_cb_inst_at_req_n=10.0, emote_key="nod", row_kind="periodic",
                     emote_state="pedido", observed_end_cause="") for i in range(4)]
        for row in rows:
            row["seq_n"] = row["seq_n"] + 4.0
        case.jobs["s3_04_nod"]["rows"] = pre + rows
        job = case.jobs["s3_04_nod"]
        pages = math.ceil(len(job["rows"]) / 4)
        job["page_ids"] = [case._id() for _ in range(pages)]
        for srow in case.scenario:
            if srow.get("emote_key") == "nod":
                srow["page_op_ids"] = job["page_ids"]
        verdict = self.evaluate(case, part_name="r6-cursor-page1")
        self.assertEqual(_check(verdict, "S3-04")["status"], "pass", verdict)
        # Arbol sin commitear (N25): los sellos salen de git_head, no del arbol.
        probe = (self.root / "DayZSandbox_dev" / "qa" / "probe" / "DayZSandbox_QA"
                 / "scripts" / "5_Mission" / "DSBX_QA_Probe.c")
        probe.write_bytes(probe.read_bytes() + b"// sin commitear\n")
        backend = (self.root / "DayZSandbox_dev" / "qa" / "probe" / "DayZSandbox_QA_Expansion"
                   / "scripts" / "4_World" / "DSBX_QA_Exp_Backend.c")
        backend.write_bytes(backend.read_bytes() + b"// sin commitear\n")
        case = self.case()
        case.build(checks={"S3-00"})
        verdict = self.evaluate(case, part_name="r6-dirty-tree")
        self.assertEqual(_check(verdict, "S3-00")["status"], "pass", verdict)
        # DSBX_QA_EXP_PBO en diag (N26): sin sha -> INCONCLUSO; con sha -> pasa.
        case = self.case(build="diag", exp_pbo_sha256=None)
        case.build(checks={"S3-00"})
        verdict = self.evaluate(case, part_name="r6-exp-missing")
        self.assertEqual(verdict["exit_code"], 2, verdict)
        self.assertIn("artifact_unverified", verdict["reasons"], verdict)
        case = self.case(build="diag", exp_pbo_sha256="a" * 64)
        case.build(checks={"S3-00"})
        verdict = self.evaluate(case, part_name="r6-exp-ok")
        self.assertEqual(_check(verdict, "S3-00")["status"], "pass", verdict)
        # Combate terminado y despues se pide el gesto (N27): missing, nunca fail/pass.
        case = self.case()
        case.build(checks={"S3-00", "S3-07"})
        row = case.jobs["s3_07_combat"]["rows"][0]
        row.update({"actor_fighting_b": 0.0, "inf_health": 0.0, "emote_state": "terminado"})
        verdict = self.evaluate(case, part_name="r6-combat-ended")
        self.assertEqual(_check(verdict, "S3-07")["status"], "missing", verdict)
        # N28 aislada: actores presentes pero decorado omitido en la positiva.
        case = self.case()
        case.build(checks={"S3-00", "S3-01"})
        _set_scalar_num(case.ops["s3_01_obs1"]["payload"], "world_props_n", 0.0)
        verdict = self.evaluate(case, part_name="r6-n28-no-props")
        self.assertEqual(_check(verdict, "S3-01")["status"], "fail", verdict)

    def test_reg_r6_interrupt_and_stale_done_without_stop(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08"})
        verdict = self.evaluate(case, part_name="r6-done-nostop")
        self.assertEqual(_check(verdict, "S3-08")["status"], "pass", verdict)

    def test_reg_r6_never_failed_is_missing_and_pre_rows_required(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08", "S3-09"})
        case.jobs["s3_never"]["state"] = "failed"
        verdict = self.evaluate(case, part_name="r6-never-failed")
        self.assertEqual(_check(verdict, "S3-08")["status"], "missing", verdict)
        case = self.case()
        case.build(checks={"S3-00", "S3-08"})
        case.jobs["s3_cancel_before"]["rows"] = []
        case.ops["s3_stop_before"]["payload"] = case.ops["s3_stop_before"]["payload"]
        verdict = self.evaluate(case, part_name="r6-no-pre")
        self.assertNotEqual(_check(verdict, "S3-08")["status"], "pass", verdict)


class S3R7Tests(S3EvidenceTestBase):
    """Ronda 7: cada test_r7_NN cubre el punto NN del encargo."""

    def test_r7_02_mark_from_order_after_arrival(self):
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["rows"][4]["wp_x_m"] = 5000.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "mark_not_ordered", chk)
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["rows"][4]["wp_z_m"] = 5000.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "mark_not_ordered", chk)

    def test_r7_02b_mark_y_ignored(self):
        # r7b: el wp_y_m de la orden y de las filas no se compara ni
        # decide nada; la marca se ancla solo en (x, z).
        case = self.case(); case.build()
        args = case.jobs["s3_02_once"]["args"]
        idx = list(args["ncol"]).index("wp_y_m")
        args["ncell"][idx] = 100.0
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r7_04_s302_actor_already_moving_first_row(self):
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["rows"][0]["x_m"] = 4520.75
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r7_08_once_settle_9500(self):
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["rows"][-1]["settle_dtsum_ms"] = 9500.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_window_short", chk)

    def test_r7_12_sample_step_validated_once(self):
        case = self.case(); case.build()
        _set_arg_num(case.jobs["s3_02_once"]["args"], "sample_step_ms", 60000.0)
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "sample_step", chk)

    def test_r7_01_roam_real_height_passes(self):
        case = self.case(); case.build()
        _set_all_observe_y(case, 250.0)
        for name in ("s3_05_urban", "s3_05_open"):
            for row in case.jobs[name]["rows"]:
                row["y_m"] = 250.0; row["wp_y_m"] = 250.0
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-05")["status"], "pass", _check(v, "S3-05"))

    def test_r7_09_roam_infraccion_not_forgotten(self):
        case = self.case(); case.build()
        case.jobs["s3_05_urban"]["rows"][2]["out_of_radius_ticks_n"] = 18.0
        case.jobs["s3_05_urban"]["rows"][2]["max_dist_tick_m"] = 22.0
        v = self.evaluate(case)
        chk = _check(v, "S3-05")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "urban:out_of_radius_ticks", chk)

    def test_r7_09b_roam_counter_decreases(self):
        case = self.case(); case.build()
        case.jobs["s3_05_urban"]["rows"][3]["path_len_m"] = 0.0
        v = self.evaluate(case)
        chk = _check(v, "S3-05")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "urban:counter_decreased:path_len_m", chk)

    def test_r7_10_roam_dest_outside_ring(self):
        case = self.case(); case.build()
        for row in case.jobs["s3_05_urban"]["rows"]:
            row["wp_x_m"] = 4602.0; row["wp_z_m"] = 10300.0
        v = self.evaluate(case)
        chk = _check(v, "S3-05")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "urban:dest_outside_ring", chk)

    def test_r7_11_resource_extra_job_not_in_scenario(self):
        case = self.case(); case.build()
        start = case.jobs["s3_02_once"]["start_ms"]
        args = _pack_args({"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
                          {"reach_timeout_ms": 30000.0, "sample_step_ms": 500.0},
                          ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                          [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        case.add_job("extra_once", "act_behaviour_run", args,
                     [_brow(seq_n=1, tick_ms=start + 500, dtsum_ms=500, x_m=4520.0, z_m=10320.0)],
                     B_NCOLS, B_SCOLS, "act_behaviour", start, start + 1000)
        v = self.evaluate(case)
        self.assertNotEqual(v["exit_code"], 0, v)
        self.assertIn("actor_resource_mismatch:actor_1", v["reasons"], v)

    def test_r7_11b_resource_missing_actor_id(self):
        case = self.case(); case.build()
        start = case.jobs["s3_02_once"]["start_ms"] + 999999
        args = _pack_args({"mode": "ONCE", "threat_case": "none"},
                          {"reach_timeout_ms": 30000.0, "sample_step_ms": 500.0},
                          ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                          [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        case.add_job("extra_noid", "act_behaviour_run", args,
                     [_brow(seq_n=1, tick_ms=start + 500, dtsum_ms=500, x_m=4520.0, z_m=10320.0)],
                     B_NCOLS, B_SCOLS, "act_behaviour", start, start + 1000)
        v = self.evaluate(case)
        self.assertIn("actor_id_missing", v["reasons"], v)

    def test_r7_14_s306_raw_distance_all_rows(self):
        case = self.case(); case.build()
        rows = case.jobs["s3_06_unreachable"]["rows"]
        mid = _brow(seq_n=99, tick_ms=rows[0]["tick_ms"] + 6500, dtsum_ms=7000,
                    x_m=4520.0, z_m=10339.7, wp_x_m=4520.0, wp_z_m=10340.0, mark_state="en_ruta")
        rows.insert(1, mid)
        v = self.evaluate(case)
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "unreachable:en_marca", chk)

    def test_r7_12b_s306_sample_step_timeout(self):
        case = self.case(); case.build()
        _set_arg_num(case.jobs["s3_06_unreachable"]["args"], "sample_step_ms", 60000.0)
        v = self.evaluate(case)
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "unreachable:sample_step", chk)

    def test_r7_06_callback_identity_zero(self):
        case = self.case(); case.build()
        for row in case.jobs["s3_post_after"]["rows"]:
            row["cb_inst_id"] = 0.0; row["observed_emote_id"] = 0.0; row["anim_cmd_id"] = 0.0
        v = self.evaluate(case)
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("callback_identity_missing", chk["detail"], chk)

    def test_r7_06b_callback_wrong_gesture(self):
        # Todo el caso coherent a "shake" (59/1110) pero la orden es "nod":
        # solo el ancla enq+catalogo lo caza.
        case = self.case(); case.build()
        for name in ("s3_cancel_after", "s3_post_after"):
            for row in case.jobs[name]["rows"]:
                row["expected_emote_id"] = 59.0; row["expected_cmd_id"] = 1110.0
                if row["observed_emote_id"]:
                    row["observed_emote_id"] = 59.0
                if row["anim_cmd_id"]:
                    row["anim_cmd_id"] = 1110.0
                if row.get("emote_key"):
                    row["emote_key"] = "shake"
        v = self.evaluate(case)
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("gesture_changed", chk["detail"], chk)

    def test_r7_07_stop_ack_rows_total(self):
        case = self.case(); case.build()
        stop = case.ops["s3_stop_after"]
        _set_scalar_num(stop["payload"], "rows_total_n", 99.0)
        v = self.evaluate(case)
        chk = _check(v, "S3-08")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("stop_ack_mismatch:rows_total", chk["detail"], chk)

    def test_r7_05_stale_without_cancel_row_passes(self):
        case = self.case(); case.build()
        for row in case.jobs["s3_stale"]["rows"] if "s3_stale" in case.jobs else []:
            row["cancel_req_tick_ms"] = 0.0
        # nombre real del trabajo stale en el builder
        for name, job in case.jobs.items():
            if "stale" in name:
                for row in job["rows"]:
                    row["cancel_req_tick_ms"] = 0.0
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-08")["status"], "pass", _check(v, "S3-08"))

    def test_r7_17_combat_stage_required(self):
        case = self.case(); case.build()
        del case.ops["s3_07_stage"]
        v = self.evaluate(case)
        chk = _check(v, "S3-07")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "no_combat_stage", chk)

    def test_r7_18_s312_capability_on_s0_instance(self):
        case = self.case(); case.build()
        case.ops["s3_12_base_capability_lost"]["inst"] = "s8-inst"
        case.ops["s3_12_apply_capability_lost"]["inst"] = "s8-inst"
        case.ops["s3_12_post_capability_lost"]["inst"] = "s8-inst"
        v = self.evaluate(case)
        chk = _check(v, "S3-12")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("not_on_s0_instance", chk["detail"], chk)

    def test_r7_19_unknown_emote_known_key(self):
        case = self.case(); case.build()
        _set_arg_str(case.ops["s3_unknown"]["args"], "emote_key", "nod")
        v = self.evaluate(case)
        chk = _check(v, "S3-08")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("known_emote_key", chk["detail"], chk)

    def test_r7_20_post_stop_same_instance(self):
        case = self.case(); case.build()
        case.jobs["s3_post_after"]["inst"] = "s8-inst"
        v = self.evaluate(case)
        chk = _check(v, "S3-08")
        self.assertIn(chk["status"], ("fail", "missing"), chk)
        self.assertIn("post_not_same_instance", chk["detail"], chk)

    def test_r7_21_failed_job_not_evidence(self):
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["state"] = "failed"
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "job_not_done", chk)

    def test_r7_03_e1_once_moving_before_expiry(self):
        # El ONCE anda antes de caducar (fila 0 ya desplazada): no se
        # exige x==4520 en todas las filas; la posicion acreditada manda.
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["rows"][0]["x_m"] = 4521.5
        case.jobs["s3_02_once"]["rows"][1]["x_m"] = 4530.0
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r7_15_emote_job_failed_lease_not_evidence(self):
        case = self.case(); case.build()
        case.jobs["s3_04_nod"]["state"] = "failed"
        v = self.evaluate(case)
        chk = _check(v, "S3-04")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("job_not_done", chk["detail"], chk)

    def test_r7_16_wire_full_pages_and_poll_len(self):
        # brief:234.1: paginas llenas con float de 6 decimales
        # <= WIRE_CAP-16 (body_len observado), y poll sano/mutante de
        # igual longitud (24 "_"). Se miden las dos paginas: la de
        # comportamiento y la de gestos, que es la mayor (brief:103).
        rows = [_brow(**{k: 1234.123456 for k in B_NCOLS}) for _ in range(4)]
        payload = wire.pack_payload({}, {}, B_NCOLS, B_SCOLS, rows)
        body = wire.result_wire_bytes({"status": "done", "read": _read(payload)})
        self.assertLessEqual(len(body), wire.WIRE_CAP - 16, len(body))
        self.assertLessEqual(len(body), wire.WIRE_CAP, len(body))
        erows = []
        for i in range(4):
            erows.append(_erow(**{k: 1234.123456 for k in E_NCOLS},
                               emote_key="tauntthink", row_kind="periodic",
                               emote_state="cancelado", observed_end_cause="cb_canceled",
                               infected_id="inf_1", faction_class="eAIFactionRaiders"))
        epayload = wire.pack_payload({}, {}, E_NCOLS, E_SCOLS, erows)
        ebody = wire.result_wire_bytes({"status": "done", "read": _read(epayload)})
        # r9 MENOR 20: la pagina de gestos tambien contra WIRE_CAP-16.
        self.assertLessEqual(len(ebody), wire.WIRE_CAP - 16, len(ebody))
        healthy = wire.poll_wire_bytes({"op": "act_behaviour_run", "qa_fault": wire.format_qa_fault(None)})
        mutant = wire.poll_wire_bytes({"op": "act_behaviour_run", "qa_fault": wire.format_qa_fault("roam_out")})
        self.assertEqual(len(healthy), len(mutant))
        self.assertLessEqual(len(healthy), wire.WIRE_CAP, len(healthy))
        self.assertEqual(wire.format_qa_fault(None), "_" * 24)
        # Y la corrida sana con floats de 6 decimales a altura real pasa.
        case = self.case(); case.build()
        _set_all_observe_y(case, 250.123456)
        for name in ("s3_05_urban", "s3_05_open"):
            for row in case.jobs[name]["rows"]:
                row["y_m"] = 250.123456; row["wp_y_m"] = 250.123456
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-05")["status"], "pass", _check(v, "S3-05"))

    def test_r7_22_loop_order_as_set(self):
        case = self.case(); case.build()
        args = case.jobs["s3_03_loop"]["args"]
        # Intercambia M0/M1 en la orden (ncol: 2 filas x 3 cols).
        args["ncell"] = [4532.0, 0.0, 10320.0, 4520.0, 0.0, 10320.0]
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-03")["status"], "pass", _check(v, "S3-03"))

    def test_r7_25_invariance_variants(self):
        # MENOR25/brief:240: renombrar carpeta y op_ids no cambia el veredicto.
        case = self.case(); case.build()
        v1 = self.evaluate(case, part_name="r7-part-a")
        case2 = self.case(); case2.build()
        v2 = self.evaluate(case2, part_name="r7-part-b-renamed")
        self.assertEqual([c["status"] for c in v1["checks"]], [c["status"] for c in v2["checks"]])
        self.assertEqual(v1["exit_code"], 0, v1)

    def test_r7b_01_h1_surface_height_passes(self):
        # H1 de s3_final_fakes: y_m = wp_y_m = 250 (SurfaceY real).
        case = self.case(); case.build()
        _set_all_observe_y(case, 250.0)
        for job in case.jobs.values():
            for row in job["rows"]:
                if "y_m" in row:
                    row["y_m"] = 250.0; row["wp_y_m"] = 250.0
        v = self.evaluate(case)
        for cid in ("S3-02", "S3-03", "S3-06"):
            self.assertEqual(_check(v, cid)["status"], "pass", _check(v, cid))

    def test_r7b_01b_h1b_echoed_mark_passes(self):
        # H1b: la sonda devuelve la marca tal como la recibio (wp_y_m=0)
        # con el actor a 250 m; la llegada se mide en (x, z).
        case = self.case(); case.build()
        _set_all_observe_y(case, 250.0)
        for job in case.jobs.values():
            for row in job["rows"]:
                if "y_m" in row:
                    row["y_m"] = 250.0; row["wp_y_m"] = 0.0
        v = self.evaluate(case)
        for cid in ("S3-02", "S3-03"):
            self.assertEqual(_check(v, cid)["status"], "pass", _check(v, cid))

    def test_r7b_02_g2_settle_sampled_passes(self):
        # G2: cierre a P_settle+10000, muestreado cada 500 ms.
        case = self.case(); case.build()
        job = case.jobs["s3_02_once"]
        s = job["start_ms"]
        # D5 r9: un unico origen 1600, en (L=1500, F=2000].
        for row in job["rows"][2:]:
            row["settle_dtsum_ms"] = row["dtsum_ms"] - 1600.0
        job["rows"][-1]["dtsum_ms"] = 11600.0
        job["rows"][-1]["tick_ms"] = s + 11600.0
        job["rows"][-1]["settle_dtsum_ms"] = 10000.0
        job["end_ms"] = s + 11600.0
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))
        # Sol r6/3: 9500 declarados al cierre.
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["rows"][-1]["settle_dtsum_ms"] = 9500.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_window_short", chk)

    def test_r7b_02c_settle_declared_10000_but_samples_less(self):
        # La sonda declara un origen fuera del tramo (L, F].
        case = self.case(); case.build()
        rows = case.jobs["s3_02_once"]["rows"]
        rows[-1]["settle_dtsum_ms"] = 11000.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_dtsum_mismatch", chk)

    def test_r7b_03_no_reading_no_accredited_position(self):
        # Sin act_observe ni lectura de act_scene_apply: solo queda el
        # ancla de la fixture, que es supuesta; tiene que ser missing.
        case = self.case(); case.build(checks={"S3-00", "S3-02"})
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    def test_r7_13_loop_initial_arrival_not_a_leg(self):
        case = self.case(); case.build()
        rows = case.jobs["s3_03_loop"]["rows"][:3]
        rows[2]["dtsum_ms"] = 60000.0
        rows[2]["legs_completed_n"] = 2.0
        case.jobs["s3_03_loop"]["rows"] = rows
        del case.jobs["s3_03_loop"]["page_ids"][1:]
        v = self.evaluate(case)
        chk = _check(v, "S3-03")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertTrue(chk["detail"].startswith("legs_below_three"), chk)


class S3R8Tests(S3EvidenceTestBase):
    """Ronda 8: cada test_r8_NN cubre un punto del encargo r8."""

    def test_r8_01_settle_single_origin(self):
        # Sol 1: cierre que implica otro origen (1750) que el resto (2000).
        case = self.case(); case.build()
        rows = case.jobs["s3_02_once"]["rows"]
        rows[-1]["settle_dtsum_ms"] = rows[-1]["dtsum_ms"] - 1750.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "settle_origin_ambiguous", chk)

    def test_r8_02_settle_gap_too_wide(self):
        # Claude 1: L=1000, F=6000 con paso validado de 500.
        case = self.case(); case.build()
        rows = case.jobs["s3_02_once"]["rows"]
        rows[1]["dtsum_ms"] = 1000.0
        for row in rows[2:]:
            row["dtsum_ms"] += 4000.0
            row["tick_ms"] += 4000.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "settle_gap_too_wide", chk)

    def test_r8_03_settle_anchor_segment_honest(self):
        # Sol 1 (honesto al borde): P_settle=4539, F=4539.4, despues 4538.6.
        case = self.case(); case.build()
        rows = case.jobs["s3_02_once"]["rows"]
        rows[2]["x_m"] = 4539.4
        for row in rows[3:]:
            row["x_m"] = 4538.6
            row["settle_max_drift_m"] = 0.4
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r8_04_initial_last_reading(self):
        # Sol 3/Claude 2: manda la ultima lectura, no la primera.
        case = self.case(); case.build()
        payload = case.ops["s3_01_obs2"]["payload"]
        for i in range(5):
            _set_cell(payload, "x_m", i, 4538.4)
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "initial_distance:1.600000", chk)

    def test_r8_05_initial_scene_echo_not_reading(self):
        # Sol 3: el eco de act_scene_apply (lo pedido) no es lectura.
        case = self.case(); case.build(checks={"S3-00", "S3-01", "S3-02"})
        del case.ops["s3_01_obs1"]
        del case.ops["s3_01_obs2"]
        case.add_op("echo_apply", "act_scene_apply", case.scene_args(props=2, rows=2, seed=1),
                    payload=case.observe(wardrobe=case.wardrobe_rows()))
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    def test_r8_06_initial_other_instance_and_reset(self):
        # Sol 3: lectura de otra instancia no vale; la de S1 quedo tras
        # el reset, invalidada.
        case = self.case(); case.build()
        case.ops["s3_01_obs2"]["inst"] = "s8-inst"
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    def test_r8_07_roam_p0_height_from_reading(self):
        # Sol 4: P0 completo de la lectura; filas a y=20 con P0 a y=0.
        case = self.case(); case.build()
        for name in ("s3_05_urban", "s3_05_open"):
            for row in case.jobs[name]["rows"]:
                row["y_m"] = 20.0; row["wp_y_m"] = 20.0
        v = self.evaluate(case)
        chk = _check(v, "S3-05")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertTrue(chk["detail"].startswith("urban:"), chk)

    def test_r8_08_roam_arrival_echoed_mark_honest(self):
        # Sol 5 (honesto): actor a 250 m, wp_y_m=0 devuelto tal cual.
        case = self.case(); case.build()
        _set_all_observe_y(case, 250.0)
        for name in ("s3_05_urban", "s3_05_open"):
            for row in case.jobs[name]["rows"]:
                row["y_m"] = 250.0; row["wp_y_m"] = 0.0
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-05")["status"], "pass", _check(v, "S3-05"))

    def test_r8_09_roam_slope_honest_and_center_mismatch(self):
        # Claude 11 (honesto): pendiente del 12 % desde el P0 leido.
        case = self.case(); case.build()
        _set_all_observe_y(case, 250.0)
        for name, cx, cz in (("s3_05_urban", 4600.0, 10300.0), ("s3_05_open", 4400.0, 9800.0)):
            rows = case.jobs[name]["rows"]
            peak = 0.0
            for row in rows:
                row["y_m"] = 250.0 + 0.12 * (row["x_m"] - cx)
                row["wp_y_m"] = row["y_m"]
                peak = max(peak, math.dist((cx, 250.0, cz), (row["x_m"], row["y_m"], row["z_m"])))
            for row in rows:
                row["max_dist_tick_m"] = peak
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-05")["status"], "pass", _check(v, "S3-05"))
        # Y si la lectura no esta en el centro de la fixture: missing.
        case = self.case(); case.build()
        payload = case.ops["s3_05_obs_urban"]["payload"]
        _set_cell(payload, "x_m", 0, 4700.0)
        v = self.evaluate(case)
        chk = _check(v, "S3-05")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("center_mismatch", chk["detail"], chk)

    def test_r8_10_roam_duration_must_be_contract(self):
        case = self.case(); case.build()
        _set_arg_num(case.jobs["s3_05_urban"]["args"], "duration_ms", 1200000.0)
        v = self.evaluate(case)
        chk = _check(v, "S3-05")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "urban:duration", chk)

    def test_r8_11_loop_legs_only_in_window(self):
        case = self.case(); case.build()
        rows = case.jobs["s3_03_loop"]["rows"]
        for i, row in enumerate(rows[2:]):
            row["dtsum_ms"] = 70000.0 + 5000.0 * i
            row["tick_ms"] = case.jobs["s3_03_loop"]["start_ms"] + row["dtsum_ms"]
        v = self.evaluate(case)
        chk = _check(v, "S3-03")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertTrue(chk["detail"].startswith("legs_below_three"), chk)

    def test_r8_12_roam_movement_only_after_window(self):
        case = self.case(); case.build()
        job = case.jobs["s3_05_urban"]
        rows = job["rows"]
        dests = [(r["wp_x_m"], r["wp_z_m"]) for r in rows]
        for row in rows:
            row["x_m"], row["z_m"] = 4600.0, 10300.0
        s = job["start_ms"]
        for i, (x, z) in enumerate(dests[:4]):
            rows.append(_brow(seq_n=90.0 + i, tick_ms=s + 660000.0 + 1000.0 * i,
                              dtsum_ms=660000.0 + 1000.0 * i, x_m=x, z_m=z,
                              wp_x_m=x, wp_z_m=z, max_dist_tick_m=14.0,
                              path_len_m=100.0, dest_reached_n=10.0,
                              buildings_near_n=5.0, ticks_checked_n=1000.0,
                              mark_state="en_marca"))
        job["page_ids"].append(case._id())
        v = self.evaluate(case)
        chk = _check(v, "S3-05")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("path_below_forty", chk["detail"], chk)

    def test_r8_13_stop_ack_required(self):
        case = self.case(); case.build()
        case.ops["s3_stop_after"]["payload"] = None
        v = self.evaluate(case)
        chk = _check(v, "S3-08")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("stop_ack_missing", chk["detail"], chk)
        case = self.case(); case.build()
        payload = case.ops["s3_stop_after"]["payload"]
        idx = list(payload["nk"]).index("rows_total_n")
        payload["nk"].pop(idx); payload["nv"].pop(idx)
        v = self.evaluate(case)
        chk = _check(v, "S3-08")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("stop_ack_mismatch:rows_total", chk["detail"], chk)

    def test_r8_14_resource_job_without_pages(self):
        # Sol 7/Claude 7: sin paginas no es ausencia de conflicto.
        case = self.case(); case.build()
        start = case.jobs["s3_02_once"]["start_ms"]
        args = _pack_args({"mode": "ONCE", "threat_case": "none"},
                          {"reach_timeout_ms": 30000.0, "sample_step_ms": 500.0},
                          ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                          [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        job = case.add_job("extra_nopages", "act_behaviour_run", args,
                           [_brow(seq_n=1, tick_ms=start + 500, dtsum_ms=500,
                                  x_m=4520.0, z_m=10320.0)],
                           B_NCOLS, B_SCOLS, "act_behaviour", start, start + 1000)
        job["page_ids"] = []
        v = self.evaluate(case)
        self.assertIn("actor_id_missing", v["reasons"], v)
        self.assertNotEqual(v["exit_code"], 0, v)

    def test_r8_15_resource_cursor_reading_not_terminal(self):
        # Sol 7: una lectura de cursor en running no tapa el trabajo.
        case = self.case(); case.build()
        start = case.jobs["s3_02_once"]["start_ms"]
        args = _pack_args({"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
                          {"reach_timeout_ms": 30000.0, "sample_step_ms": 500.0},
                          ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                          [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        job = case.add_job("extra_cursor", "act_behaviour_run", args,
                           [_brow(seq_n=1, tick_ms=start + 500, dtsum_ms=500,
                                  x_m=4520.0, z_m=10320.0)],
                           B_NCOLS, B_SCOLS, "act_behaviour", start, start + 1000)
        cursor_payload = wire.pack_payload(
            scalars_str={"state": "running"},
            scalars_num={"rows_total_n": 1.0, "pages_n": 1.0,
                         "start_tick_ms": start, "end_tick_ms": 0.0,
                         "onjobend_tick_ms": 0.0},
            num_cols=B_NCOLS, str_cols=B_SCOLS,
            row_dicts=[_brow(seq_n=1, tick_ms=start + 500, dtsum_ms=500,
                             x_m=4520.0, z_m=10320.0)])
        case.add_op("extra_cursor_read", "job_read",
                    _pack_args({"job": job["start_id"]}, {"page_n": 0.0}),
                    payload=cursor_payload)
        v = self.evaluate(case)
        self.assertIn("actor_resource_mismatch:actor_1", v["reasons"], v)
        self.assertNotEqual(v["exit_code"], 0, v)

    def test_r8_16_cumulative_once_and_hold(self):
        # Sol 8: infraccion acumulativa borrada al cierre.
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["rows"][3]["settle_max_drift_m"] = 3.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_max_drift", chk)
        case = self.case(); case.build()
        case.jobs["s3_03_hold"]["rows"][0]["max_dist_tick_m"] = 3.0
        v = self.evaluate(case)
        chk = _check(v, "S3-03")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "hold_max_dist", chk)

    def test_r8_17_callback_zero_never_starts(self):
        # Claude 3: cb_inst_id=0 y max=-1 no empieza ni termina.
        case = self.case(); case.build()
        for row in case.jobs["s3_04_nod"]["rows"]:
            row["cb_inst_id"] = 0.0; row["max_cb_inst_at_req_n"] = -1.0
        v = self.evaluate(case)
        chk = _check(v, "S3-04")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "nod:never_started", chk)
        case = self.case(); case.build()
        for name in ("s3_cancel_after", "s3_post_after"):
            for row in case.jobs[name]["rows"]:
                if row["cb_inst_id"]:
                    row["cb_inst_id"] = 0.0
                row["max_cb_inst_at_req_n"] = -1.0
        v = self.evaluate(case)
        self.assertNotEqual(_check(v, "S3-08")["status"], "pass", _check(v, "S3-08"))
        self.assertNotEqual(_check(v, "S3-09")["status"], "pass", _check(v, "S3-09"))

    def test_r8_18_stale_finish_with_zero_id(self):
        # Claude 4: OnFinish(false) con cb_inst_id=0 no es atribuible.
        case = self.case(); case.build()
        row = case.jobs["s3_stale"]["rows"][1]
        row["on_finish_called_b"] = 1.0; row["raw_p_canceled_b"] = 0.0
        row["cb_inst_id"] = 0.0; row["observed_end_cause"] = "cb_normal"
        v = self.evaluate(case)
        chk = _check(v, "S3-08")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("stale_callback_finish", chk["detail"], chk)

    def test_r8_19_s307_raw_finish_not_label(self):
        # Claude 5: terminado se decide por el OnFinish crudo.
        case = self.case(); case.build()
        start = case.jobs["s3_07_combat"]["start_ms"]
        case.jobs["s3_07_combat"]["rows"].append(_erow(
            seq_n=2, req_seq_n=1.0, tick_ms=start + 2000, req_tick_ms=start + 1000,
            combat_obs_tick_ms=start + 1000, infected_id="inf_1", inf_health=80.0,
            actor_health=100.0, faction_class="eAIFactionRaiders", actor_fighting_b=1.0,
            on_finish_called_b=1.0, raw_p_canceled_b=0.0,
            expected_emote_id=58.0, expected_cmd_id=1109.0,
            emote_state="en_curso", observed_end_cause="cb_normal"))
        v = self.evaluate(case)
        chk = _check(v, "S3-07")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "terminated_under_combat", chk)

    def test_r8_20_s309_req_zero_rows_restart(self):
        # Claude 6: filas req_seq_n=0 con gesto rearrancado tras limpieza.
        case = self.case(); case.build()
        cleanup = case.jobs["s3_post_after"]["rows"][-1]["tick_ms"]
        case.jobs["s3_post_after"]["rows"].append(_erow(
            seq_n=99, req_seq_n=0.0, tick_ms=cleanup + 500,
            em_is_playing_b=1.0, em_cb_present_b=1.0,
            post_cleanup_cb_count_n=1.0, exp_pending_id=58.0, cb_inst_id=7.0,
            emote_state="en_curso"))
        _job_pa = case.jobs["s3_post_after"]
        while len(_job_pa["page_ids"]) < math.ceil(len(_job_pa["rows"]) / 4):
            _job_pa["page_ids"].append(case._id())
        v = self.evaluate(case)
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("gesture_restarted_after_cleanup", chk["detail"], chk)

    def test_r8_21_hold_settle_three_cm_honest(self):
        # Claude 11 (honesto): asentamiento de 3 cm, HOLD bajo 0,5 m.
        case = self.case(); case.build()
        rows = case.jobs["s3_03_hold"]["rows"]
        for row, x in zip(rows, (4520.03, 4519.98, 4520.0)):
            row["x_m"] = x; row["max_dist_tick_m"] = 0.03
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-03")["status"], "pass", _check(v, "S3-03"))

    def test_r8_22_hold_noise_and_extra_actor_honest(self):
        # Claude 11/M9 (honesto): ruido de +-2 cm y un actor sobrante
        # en la lectura no suspenden a HOLD.
        case = self.case(); case.build()
        payload = case.ops["s3_03_obs_hold"]["payload"]
        _append_payload_row(payload,
                            {"x_m": 9000.0, "y_m": 0.0, "z_m": 9000.0, "health_01": 1.0},
                            {"actor_id": "actor_extra", "real_class": "eAI_SurvivorM_Mirek",
                             "slot_name": "Body", "item_class": "HikingJacket_Black"})
        rows = case.jobs["s3_03_hold"]["rows"]
        for row, y in zip(rows, (0.02, -0.02, 0.0)):
            row["y_m"] = y; row["max_dist_tick_m"] = 0.02
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-03")["status"], "pass", _check(v, "S3-03"))

    def test_r8_23_combat_stage_after_job(self):
        case = self.case(); case.build()
        del case.ops["s3_07_stage"]
        case.add_combat_stage("s3_07_stage_late", "actor_2", 2.5)
        v = self.evaluate(case)
        chk = _check(v, "S3-07")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "no_combat_stage", chk)

    def test_r8_24_mutations_counter_decrease(self):
        case = self.case(); case.build()
        _set_scalar_num(case.ops["s3_12_post_capability_lost"]["payload"],
                        "total_mutations_seq_n", 2.0)
        v = self.evaluate(case)
        chk = _check(v, "S3-12")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("mutations_decreased", chk["detail"], chk)

    def test_r8_25_emote_sample_step_validated(self):
        case = self.case(); case.build()
        _set_arg_num(case.jobs["s3_interrupt"]["args"], "sample_step_ms", 60000.0)
        v = self.evaluate(case)
        chk = _check(v, "S3-08")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("sample_step", chk["detail"], chk)

    def test_r8_26_reach_bracket_straddles_timeout(self):
        # MEN17 (honesto al borde): llegada real a 29,8 s, F a 30,2 s.
        case = self.case(); case.build()
        job = case.jobs["s3_02_once"]
        s = job["start_ms"]
        job["rows"][1]["tick_ms"] = s + 29800.0
        job["rows"][2]["tick_ms"] = s + 30200.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "reach_bracket_straddles_timeout", chk)


class S3R8bTests(S3EvidenceTestBase):
    """Ronda 8b: altura real (y=250) con evidencia coherente.

    Coherente = lecturas previas (act_observe, P0), filas y marcas a la
    misma altura real. Los scripts de las pasadas solo subian las filas
    a 250 y dejaban las lecturas a y=0: eso es incoherente y el
    evaluador lo rechaza bien (ver test_r8b_06).
    """

    def _height_sane(self, wp_y=250.0):
        case = self.case(); case.build()
        _set_all_observe_y(case, 250.0)
        for job in case.jobs.values():
            for row in job["rows"]:
                if "y_m" in row:
                    row["y_m"] = 250.0
                if "wp_y_m" in row:
                    row["wp_y_m"] = wp_y
        return case

    def test_r8b_01_flat_height_250_full_passes(self):
        # Caso 1/3/4 coherente: todo a y=250 (observes + filas + wp_y).
        v = self.evaluate(self._height_sane(250.0))
        self.assertEqual(v["exit_code"], 0, v)
        for c in v["checks"]:
            self.assertEqual(c["status"], "pass", c)
        # H1b coherente: wp_y_m=0 (eco de la orden), actor a 250.
        v = self.evaluate(self._height_sane(0.0), part_name="part-wp0")
        self.assertEqual(v["exit_code"], 0, v)
        for c in v["checks"]:
            self.assertEqual(c["status"], "pass", c)

    def test_r8b_02_roam_slope_12pct_passes(self):
        # Caso 2 (h01 H1) coherente: pendiente del 12 % desde el P0
        # leido a 250; el centro de la fixture solo ancla P0 en (x, z).
        # Si el evaluador usara (cx, 0, cz) en 3D, dc seria ~250 m.
        case = self.case(); case.build()
        _set_all_observe_y(case, 250.0)
        for name, cx, cz in (("s3_05_urban", 4600.0, 10300.0),
                             ("s3_05_open", 4400.0, 9800.0)):
            rows = case.jobs[name]["rows"]
            peak = 0.0
            for row in rows:
                row["y_m"] = 250.0 + 0.12 * (row["x_m"] - cx)
                row["wp_y_m"] = row["y_m"]
                peak = max(peak, math.dist((cx, 250.0, cz),
                                           (row["x_m"], row["y_m"], row["z_m"])))
            for row in rows:
                row["max_dist_tick_m"] = peak
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-05")["status"], "pass", _check(v, "S3-05"))

    def test_r8b_03_roam_honest_variants_pass(self):
        # h01 coherente: ruido de +-2 cm, wp_y_m=0 sin SurfaceY, spawn
        # desplazado 0,3 m y destinos en los bordes del anillo.
        case = self.case(); case.build()
        _set_all_observe_y(case, 250.0)
        rows = case.jobs["s3_05_urban"]["rows"]
        # Spawn 0,3 m al este: lectura y filas se desplazan juntas.
        payload = case.ops["s3_05_obs_urban"]["payload"]
        _set_cell(payload, "x_m", 0, 4600.3)
        ring = [(4611.55, 10300.0), (4589.05, 10300.0), (4600.3, 10311.25),
                (4600.3, 10288.75), (4605.55, 10305.25), (4595.05, 10294.75)]
        path = 0.0; prev = (4600.3, 10300.0); peak = 0.0
        for i, (row, (x, z)) in enumerate(zip(rows, ring)):
            y = 250.0 + (0.02 if i % 2 else -0.02)
            path += math.dist((prev[0], 250.0, prev[1]), (x, y, z)); prev = (x, z)
            peak = max(peak, math.dist((4600.3, 250.0, 10300.0), (x, y, z)))
            row.update({"x_m": x, "z_m": z, "y_m": y, "wp_x_m": x, "wp_y_m": 0.0,
                        "wp_z_m": z, "path_len_m": path, "max_dist_tick_m": peak})
        for row in case.jobs["s3_05_open"]["rows"]:
            row["y_m"] = 250.0; row["wp_y_m"] = 0.0
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-05")["status"], "pass", _check(v, "S3-05"))

    def test_r8b_04_noise_2cm_full_passes(self):
        # Sana con ruido de +-2 cm en y en todos los trabajos de
        # comportamiento; la sonda declara lo del builder (0 de deriva).
        # Con a7c10b6 cae S3-02 por settle_max_drift_below_observed
        # (1e-6); con el eps de HOLD/ROAM pasa.
        case = self._height_sane(250.0)
        for name in ("s3_05_urban", "s3_05_open"):
            rows = case.jobs[name]["rows"]
            cx = 4600.0 if name.endswith("urban") else 4400.0
            cz = 10300.0 if name.endswith("urban") else 9800.0
            peak = 0.0
            for i, row in enumerate(rows):
                row["y_m"] = 250.0 + (0.02 if i % 2 else -0.02)
                peak = max(peak, math.dist((cx, 250.0, cz),
                                           (row["x_m"], row["y_m"], row["z_m"])))
            for row in rows:
                row["max_dist_tick_m"] = peak
        for name in ("s3_02_once", "s3_03_hold", "s3_03_loop",
                     "s3_06_unreachable", "s3_06_require_threat"):
            for i, row in enumerate(case.jobs[name]["rows"]):
                row["y_m"] = 250.0 + (0.02 if i % 2 else -0.02)
        v = self.evaluate(case)
        self.assertEqual(v["exit_code"], 0, v)
        for c in v["checks"]:
            self.assertEqual(c["status"], "pass", c)

    def test_r8b_05_settle_drift_below_observed_still_fails(self):
        # La negativa del eps: deriva real de 0,3 m declarada como 0
        # sigue cayendo por SU detail (0 + 0,05 < 0,3).
        case = self._height_sane(250.0)
        rows = case.jobs["s3_02_once"]["rows"]
        rows[3]["x_m"] = 4539.5; rows[4]["x_m"] = 4539.5
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_max_drift_below_observed", chk)

    def test_r8b_06_incoherent_height_still_rejected(self):
        # Lo que hacian los scripts: filas a 250 con lecturas a y=0.
        # Incoherente: el rechazo es correcto y se conserva.
        case = self.case(); case.build()
        for job in case.jobs.values():
            for row in job["rows"]:
                if "y_m" in row:
                    row["y_m"] = 250.0; row["wp_y_m"] = 250.0
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-02")["status"], "fail", _check(v, "S3-02"))
        self.assertEqual(_check(v, "S3-02")["detail"], "never_reached", _check(v, "S3-02"))
        self.assertEqual(_check(v, "S3-03")["detail"], "hold_moved", _check(v, "S3-03"))
        self.assertEqual(_check(v, "S3-05")["detail"], "urban:outside_radius",
                         _check(v, "S3-05"))

    def test_r8b_07_fabrications_on_height_sane_still_fail(self):
        # Las fabricaciones conocidas, sobre la sana a y=250 coherente:
        # cada una cae por su check y su detail, no por la altura.
        def legs2(case):
            case.jobs["s3_03_loop"]["rows"][-1]["legs_completed_n"] = 2.0

        def unreachable_reached(case):
            rows = case.jobs["s3_06_unreachable"]["rows"]
            rows.insert(1, _brow(seq_n=99, tick_ms=rows[0]["tick_ms"] + 6500,
                                 dtsum_ms=7000, x_m=4520.0, y_m=250.0, z_m=10339.7,
                                 wp_x_m=4520.0, wp_y_m=250.0, wp_z_m=10340.0,
                                 mark_state="en_ruta"))

        def zero_ids(case):
            for row in case.jobs["s3_post_after"]["rows"]:
                row.update({"cb_inst_id": 0.0, "observed_emote_id": 0.0,
                            "anim_cmd_id": 0.0})

        def roam_ring(case):
            for row in case.jobs["s3_05_urban"]["rows"]:
                row["wp_x_m"] = 4602.0; row["wp_z_m"] = 10300.0

        def roam_out_ticks(case):
            case.jobs["s3_05_urban"]["rows"][2]["out_of_radius_ticks_n"] = 18.0
            case.jobs["s3_05_urban"]["rows"][2]["max_dist_tick_m"] = 22.0

        def settle_short(case):
            case.jobs["s3_02_once"]["rows"][-1]["settle_dtsum_ms"] = 9500.0

        def known_emote(case):
            _set_arg_str(case.ops["s3_unknown"]["args"], "emote_key", "nod")

        def stop_ack(case):
            _set_scalar_num(case.ops["s3_stop_after"]["payload"], "rows_total_n", 7.0)

        def post_other_inst(case):
            case.jobs["s3_post_after"]["inst"] = "s9-inst"

        def hold_counter(case):
            case.jobs["s3_03_hold"]["rows"][0]["max_dist_tick_m"] = 3.0

        for label, fn, cid, needle in (
            ("F1 loop 2 legs", legs2, "S3-03", "legs_below_three:2"),
            ("F2 unreachable reached", unreachable_reached, "S3-06", "en_marca"),
            ("F3 callback ids 0", zero_ids, "S3-09", "callback_identity_missing"),
            ("F5 roam fuera del anillo", roam_ring, "S3-05", "dest_outside_ring"),
            ("F5b roam out ticks", roam_out_ticks, "S3-05", "out_of_radius_ticks"),
            ("F7 settle 9500", settle_short, "S3-02", "settle_window_short"),
            ("F8 unknown con key conocida", known_emote, "S3-08", "known_emote_key"),
            ("F9 stop ack rows_total", stop_ack, "S3-08", "stop_ack_mismatch:rows_total"),
            ("F10 post en otra instancia", post_other_inst, "S3-08", "post_not_same_instance"),
            ("F4b hold max_dist 3", hold_counter, "S3-03", "hold_max_dist"),
        ):
            with self.subTest(fabricacion=label):
                case = self._height_sane(250.0)
                fn(case)
                v = self.evaluate(case, part_name="fab-" + label.split()[0])
                chk = _check(v, cid)
                self.assertEqual(chk["status"], "fail", (label, chk))
                self.assertIn(needle, chk["detail"], (label, chk))


class S3R9Tests(S3EvidenceTestBase):
    """Ronda 9: confirmacion acotada sobre b0e6e06."""

    def test_r9_01_settle_single_anchor_truncated(self):
        # n01 A1: vuelve a la posicion de L tras F.
        case = self.case(); case.build()
        rows = case.jobs["s3_02_once"]["rows"]
        rows[1]["x_m"] = 4537.0
        rows[2]["x_m"] = 4539.0
        for row in rows[3:]:
            row["x_m"] = 4537.2; row["settle_max_drift_m"] = 0.1
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertIn(chk["status"], ("fail", "missing"), chk)
        self.assertNotEqual(v["exit_code"], 0, v)
        # Sol 1: F y la siguiente a 1,3 m, sin ancla unica posible.
        case = self.case(); case.build()
        rows = case.jobs["s3_02_once"]["rows"]
        rows[1]["x_m"] = 4538.0
        rows[2]["x_m"] = 4539.9
        for row in rows[3:]:
            row["x_m"] = 4538.6; row["settle_max_drift_m"] = 0.4
        v = self.evaluate(case, part_name="r9-01b")
        chk = _check(v, "S3-02")
        self.assertIn(chk["status"], ("fail", "missing"), chk)

    def test_r9_02_settle_gap_one_frame(self):
        # n01 A2: hueco L->F de 999 ms.
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["rows"][1]["dtsum_ms"] = 1001.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "settle_gap_too_wide", chk)
        # Honesto al borde: hueco de 540 ms (500 + frame).
        case = self.case(); case.build()
        case.jobs["s3_02_once"]["rows"][1]["dtsum_ms"] = 1460.0
        v = self.evaluate(case, part_name="r9-02b")
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r9_03_settle_sparse_after_f(self):
        # n01 A3: una sola fila tras F, 10 s despues.
        case = self.case(); case.build()
        rows = case.jobs["s3_02_once"]["rows"]
        _set_job_rows(case, "s3_02_once", rows[:3] + [rows[-1]])
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "settle_sample_gap", chk)

    def test_r9_04_core_clock_once_hold_roam(self):
        # n05 K3/K1/K2 en diag: filas por encima del elapsed del nucleo.
        case = self.case(build="diag", exp_pbo_sha256="a" * 64); case.build()
        case.jobs["s3_02_once"]["elapsed_dtsum_ms"] = 6000.0
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "core_clock_exceeded", chk)
        case = self.case(build="diag", exp_pbo_sha256="a" * 64); case.build()
        case.jobs["s3_03_hold"]["elapsed_dtsum_ms"] = 5000.0
        v = self.evaluate(case, part_name="r9-04-hold")
        self.assertEqual(_check(v, "S3-03")["status"], "fail", _check(v, "S3-03"))
        self.assertIn("core_clock", _check(v, "S3-03")["detail"])
        case = self.case(build="diag", exp_pbo_sha256="a" * 64); case.build()
        for name in ("s3_05_urban", "s3_05_open"):
            case.jobs[name]["elapsed_dtsum_ms"] = 60000.0
        v = self.evaluate(case, part_name="r9-04-roam")
        self.assertEqual(_check(v, "S3-05")["status"], "fail", _check(v, "S3-05"))
        self.assertIn("core_clock", _check(v, "S3-05")["detail"])

    def test_r9_05_p0_future_reading(self):
        # Sol 3: lectura de obs2 100 s despues del fin del ONCE.
        case = self.case(); case.build()
        end = case.jobs["s3_02_once"]["end_ms"]
        case.ops["s3_01_obs2"]["t"] = end + 100000.0
        _set_scalar_num(case.ops["s3_01_obs2"]["payload"], "tick_ms", end + 100000.0)
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    def test_r9_06_p0_prior_behaviour_unfinished(self):
        # n02 B3: ONCE oculto encolado antes de obs2, aun en marcha en ella.
        case = self.case(); case.build()
        s = case.jobs["s3_02_once"]["start_ms"]
        hrows = [_brow(seq_n=float(i + 1), tick_ms=s - 900 + 200 * (i + 1),
                       dtsum_ms=200.0 * (i + 1), x_m=x, z_m=10320.0,
                       wp_x_m=4540.0, wp_z_m=10320.0, mark_state="en_ruta")
                 for i, x in enumerate((4520.0, 4526.0, 4532.0, 4538.4))]
        args = _pack_args({"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
                          {"reach_timeout_ms": 30000.0, "settle_window_ms": 10000.0,
                           "sample_step_ms": 500.0},
                          ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                          [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        job = case.add_job("hidden_mover", "act_behaviour_run", args, hrows,
                           B_NCOLS, B_SCOLS, "actor:actor_1", s - 900, s - 100)
        job["seq"] = case.ops["s3_01_apply2"]["seq"] + 0.5
        job["page_ids"] = []
        payload = wire.pack_payload(
            scalars_str={"state": "done"},
            scalars_num={"rows_total_n": 4.0, "pages_n": 1.0, "start_tick_ms": s - 900,
                         "end_tick_ms": s - 100, "onjobend_tick_ms": s - 100,
                         "elapsed_dtsum_ms": 800.0},
            num_cols=B_NCOLS, str_cols=B_SCOLS, row_dicts=hrows)
        case.add_op("hidden_read", "job_read",
                    _pack_args({"job": job["start_id"]}, {"page_n": 0.0}), payload=payload)
        v = self.evaluate(case)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    def test_r9_07_job_unread_real_ack(self):
        # n02 B0 sana con acuses reales pasa; B1r sin paginas es missing.
        v = self.evaluate(self.case().build())
        self.assertEqual(v["exit_code"], 0, v)
        case = self.case(); case.build()
        s = case.jobs["s3_02_once"]["start_ms"]
        args = _pack_args({"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
                          {"reach_timeout_ms": 30000.0, "sample_step_ms": 500.0},
                          ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                          [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        job = case.add_job("extra_unread", "act_behaviour_run", args,
                           [_brow(seq_n=1, tick_ms=s + 500, dtsum_ms=500, x_m=4520.0, z_m=10320.0)],
                           B_NCOLS, B_SCOLS, "actor:actor_1", s + 100, s + 9000)
        job["page_ids"] = []
        v = self.evaluate(case, part_name="r9-07b")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("job_unread", v["reasons"], v)

    def test_r9_08_quiet_req_zero_row(self):
        # Sol 5: fila req_seq_n=0 tras la limpieza con can_play=0.
        case = self.case(); case.build()
        job = case.jobs["s3_post_after"]
        last = job["rows"][-1]
        extra = dict(last)
        extra.update({"seq_n": 99.0, "req_seq_n": 0.0, "tick_ms": last["tick_ms"] + 100.0,
                      "can_play_emote_b": 0.0})
        job["rows"].append(extra)
        while len(job["page_ids"]) < math.ceil(len(job["rows"]) / 4):
            job["page_ids"].append(case._id())
        v = self.evaluate(case)
        chk = _check(v, "S3-09")
        self.assertIn(chk["status"], ("fail", "missing"), chk)
        self.assertIn("hands_still_blocked", chk["detail"], chk)

    def test_r9_09_quiet_sparse_window(self):
        # n09 I2: quietud de 3 s con solo limpieza y cierre.
        case = self.case(); case.build()
        rows = case.jobs["s3_post_after"]["rows"]
        _set_job_rows(case, "s3_post_after", rows[:3] + [rows[-1]])
        v = self.evaluate(case)
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("quiet_sample_gap", chk["detail"], chk)

    def test_r9_10_s307_started_without_finish(self):
        # n03 G1: empieza bajo combate y nunca se observa su fin.
        case = self.case(); case.build()
        job = case.jobs["s3_07_combat"]
        s = job["start_ms"]
        combat = dict(infected_id="inf_1", inf_health=80.0, actor_health=100.0,
                      faction_class="eAIFactionRaiders", actor_fighting_b=1.0, inf_chase_disp_m=0.0)
        ids = dict(req_seq_n=1.0, req_tick_ms=s + 1000, expected_emote_id=58.0,
                   expected_cmd_id=1109.0, emote_key="nod")
        rows = [
            _erow(seq_n=1, tick_ms=s + 1000, combat_obs_tick_ms=s + 1000, row_kind="event",
                  emote_state="pedido", raw_p_canceled_b=-1.0, exp_pending_id=58.0, **ids, **combat),
            _erow(seq_n=2, tick_ms=s + 1250, combat_obs_tick_ms=s + 1250, start_tick_ms=s + 1250,
                  cb_inst_id=6.0, max_cb_inst_at_req_n=5.0, observed_emote_id=58.0, anim_cmd_id=1109.0,
                  anim_state_n=7.0, em_is_playing_b=1.0, em_cb_present_b=1.0, can_play_emote_b=0.0,
                  exp_pending_id=58.0, row_kind="event", emote_state="en_curso",
                  raw_p_canceled_b=-1.0, **ids, **combat),
            _erow(seq_n=3, tick_ms=s + 1500, combat_obs_tick_ms=s + 1500, start_tick_ms=s + 1250,
                  cb_inst_id=6.0, max_cb_inst_at_req_n=5.0, observed_emote_id=58.0, anim_cmd_id=1109.0,
                  anim_state_n=7.0, em_is_playing_b=1.0, em_cb_present_b=1.0, can_play_emote_b=0.0,
                  exp_pending_id=58.0, row_kind="periodic", emote_state="agotado",
                  raw_p_canceled_b=-1.0, **ids, **combat),
        ]
        _set_job_rows(case, "s3_07_combat", rows)
        v = self.evaluate(case)
        chk = _check(v, "S3-07")
        self.assertIn(chk["status"], ("fail", "missing"), chk)
        self.assertIn("started_without_finish", chk["detail"], chk)
        # MENOR 15: sin emote_key en la orden.
        case = self.case(); case.build()
        a = case.jobs["s3_07_combat"]["args"]
        i = list(a["sk"]).index("emote_key")
        a["sk"].pop(i); a["sv"].pop(i)
        v = self.evaluate(case, part_name="r9-10b")
        self.assertEqual(_check(v, "S3-07")["status"], "fail", _check(v, "S3-07"))
        self.assertIn("emote_key", _check(v, "S3-07")["detail"])

    def test_r9_11_combat_stage_measured_distance(self):
        # n07 H1/H2 pasan; el M2 viejo (40 m) sigue cayendo.
        case = self.case(); case.build()
        p = case.ops["s3_06_stage"]["payload"]
        _set_scalar_num(p, "init_dist_m", 3.99963)
        _set_scalar_num(p, "inf_x0_m", 4523.99963)
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-06")["status"], "pass", _check(v, "S3-06"))
        case = self.case(); case.build()
        _set_scalar_num(case.ops["s3_07_stage"]["payload"], "init_dist_m", 2.50031)
        v = self.evaluate(case, part_name="r9-11b")
        self.assertEqual(_check(v, "S3-07")["status"], "pass", _check(v, "S3-07"))
        case = self.case(); case.build()
        _set_scalar_num(case.ops["s3_06_stage"]["payload"], "init_dist_m", 40.0)
        v = self.evaluate(case, part_name="r9-11c")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("combat_stage_mismatch", chk["detail"], chk)

    def test_r9_12_close_row_repeats_dtsum(self):
        # n07 H3: periodica y cierre en el mismo tick.
        case = self.case(); case.build()
        rows = case.jobs["s3_03_hold"]["rows"]
        close = dict(rows[-1]); close["seq_n"] = rows[-1]["seq_n"] + 1.0
        _set_job_rows(case, "s3_03_hold", rows + [close])
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-03")["status"], "pass", _check(v, "S3-03"))
        # test_neg_sol02 sigue cayendo: todo constante.
        case = self.case(); case.build()
        for row in case.jobs["s3_03_hold"]["rows"]:
            row["dtsum_ms"] = 5000.0
        v = self.evaluate(case, part_name="r9-12b")
        self.assertEqual(_check(v, "S3-03")["status"], "fail", _check(v, "S3-03"))

    def test_r9_13_mark_tolerance_1e3(self):
        # n07 H5 (latente): marcas con tolerancia 1e-3, no igualdad.
        case = self.case(); case.build()
        for row in case.jobs["s3_02_once"]["rows"]:
            row["wp_x_m"] = 4540.0008
        v = self.evaluate(case)
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r9_14_exp_pbo_equals_core(self):
        # n11 MENOR 17.
        case = self.case(build="diag", exp_pbo_sha256="a" * 64); case.build()
        orig = case.manifest

        def man():
            m = orig(); m["identity"]["pbo_sha256"] = "a" * 64; return m
        case.manifest = man
        v = self.evaluate(case)
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("artifact_unverified", v["reasons"], v)

    def test_r9_15_runner_cases_simulated(self):
        # Punto 8: (4) gate offline con arbol sucio, (5) runner diag
        # simulado sin EXP_PBO o igual a --pbo, (N16) cursor pages_n>1.
        import os
        with tempfile.TemporaryDirectory() as tmp:
            root, head, core, exp = _make_repo(tmp)
            dev = root / "DayZSandbox_dev"
            (dev / "qa" / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission"
             / "DSBX_QA_W_Actor.c").write_bytes(b"class DSBX_QA_W_Actor {};\n// sucio\n")
            (dev / "qa" / "probe" / "DayZSandbox_QA_Expansion" / "scripts" / "4_World"
             / "DSBX_QA_Exp_Backend.c").write_bytes(b"class DSBX_QA_Exp_Backend {};\n// sucio\n")
            self.assertEqual(f03_common.compute_probe_stamp_at_commit(head, repo_root=root), core)
            self.assertEqual(s3_eval.compute_exp_stamp_at_commit(head, repo_root=root), exp)
            case = _new_case(root, head, core, exp); case.build()
            v = _eval_case(case, root, part_name="r9-dirty")
            self.assertEqual(v["exit_code"], 0, v)
        # (5) runner diag simulado por su interfaz de gate.
        import types as _types

        def _sim_run(args, evidence, argv):
            ev = Path(evidence)
            pbo = getattr(args, "pbo", None)
            exp_pbo = os.environ.get("DSBX_QA_EXP_PBO") or ""
            ok = bool(exp_pbo) and Path(exp_pbo).is_file() and Path(exp_pbo).suffix.lower() == ".pbo" \
                and (not pbo or Path(exp_pbo).resolve() != Path(pbo).resolve())
            code = 0 if ok else 2
            reasons = [] if ok else ["artifact_unverified"]
            gate_core.write_json(ev / "manifest.json",
                                 gate_core.make_manifest("spike", "S3", args, argv,
                                                         gate_core.utc_now(), gate_core.utc_now()))
            gate_core.write_json(ev / "verdict.json", gate_core.make_verdict("S3", code, reasons=reasons))
            return code

        fake_mod = _types.ModuleType("s3_run"); fake_mod.run = _sim_run
        saved = sys.modules.get("s3_run"); sys.modules["s3_run"] = fake_mod
        try:
            with tempfile.TemporaryDirectory() as tmp:
                prof = Path(tmp) / "prof"; prof.mkdir()
                pbo = Path(tmp) / "core.pbo"; pbo.write_bytes(b"PBO")
                old = os.environ.pop("DSBX_QA_EXP_PBO", None)
                try:
                    rc = m1_gate.main(["spike", "S3", "--both", "--build", "diag",
                                       "--evidence", str(Path(tmp) / "ev1"), "--pbo", str(pbo),
                                       "--server-profile", str(prof), "--client-profile", str(prof)])
                    self.assertEqual(rc, 2)
                    self.assertIn("artifact_unverified",
                                  gate_core.read_json(Path(tmp) / "ev1" / "verdict.json")["reasons"])
                    os.environ["DSBX_QA_EXP_PBO"] = str(pbo)
                    rc = m1_gate.main(["spike", "S3", "--both", "--build", "diag",
                                       "--evidence", str(Path(tmp) / "ev2"), "--pbo", str(pbo),
                                       "--server-profile", str(prof), "--client-profile", str(prof)])
                    self.assertEqual(rc, 2)
                finally:
                    if old is None:
                        os.environ.pop("DSBX_QA_EXP_PBO", None)
                    else:
                        os.environ["DSBX_QA_EXP_PBO"] = old
        finally:
            if saved is None:
                sys.modules.pop("s3_run", None)
            else:
                sys.modules["s3_run"] = saved
        # (N16) cursor sobre trabajo con pages_n > 1.
        case = self.case(); case.build()
        part = Path(self._tmp.name) / "r9-cursor"
        case.write(part)
        rows = f03_common.read_jsonl(part / "samples" / "bridge.jsonl")
        idx = s3_eval._index_bridge(rows)
        job, err = s3_eval._job(idx, case.jobs["s3_02_once"]["start_id"],
                                case.jobs["s3_02_once"]["page_ids"])
        self.assertEqual(err, "", job)
        self.assertGreater(float(job["meta"]["num"]["pages_n"]), 1.0, job["meta"])
        self.assertGreater(len(job["rows"]), 4, job["rows"])


class S3MutantTests(S3EvidenceTestBase):
    """Cada mutante de EXPECTED_MUTANTS sale exit 1 con sus must_fail_checks en fail."""

    def test_expected_mutants_fail_only_their_checks(self):
        self.assertEqual(set(_MUTATIONS), set(s3_mutants.EXPECTED_MUTANTS))
        for name, spec in s3_mutants.EXPECTED_MUTANTS.items():
            with self.subTest(mutant=name):
                self.assertEqual(spec["expected_exit_code"], 1)
                must = list(spec["must_fail_checks"])
                self.assertEqual(len(must), 1, spec)
                case = self.case()
                case.build(checks={"S3-00", must[0]})
                _MUTATIONS[name](case)
                verdict = self.evaluate(case, part_name=f"mut-{name}")
                self.assertEqual(verdict["exit_code"], spec["expected_exit_code"], verdict)
                self.assertEqual(verdict["verdict"], "FALLA", verdict)
                for cid in must:
                    self.assertEqual(_check(verdict, cid)["status"], "fail",
                                     _check(verdict, cid))
                for cid, allowed in spec["allowed_non_pass"].items():
                    self.assertIn(_check(verdict, cid)["status"], allowed,
                                  f"{name}:{cid}")
                self.assertEqual(_check(verdict, "S3-00")["status"], "pass", name)
                self.assertEqual(_check(verdict, "S3-10")["status"], "pass", name)
                if name in _MUTANT_DETAILS:
                    cid, needle = _MUTANT_DETAILS[name]
                    self.assertIn(needle, _check(verdict, cid)["detail"], name)

    def test_n30_canceled_as_done_part_accepted(self):
        case = self.case()
        case.build()
        _mut_canceled_emote_as_done(case)
        verdict = self.evaluate(case, part_name="n30")
        self.assertEqual(_check(verdict, "S3-08")["status"], "fail", verdict)
        self.assertEqual(_check(verdict, "S3-09")["status"], "pass", verdict)
        self.assertEqual(verdict["exit_code"], 1, verdict)
        self.assertEqual(verdict["verdict"], "FALLA", verdict)
        # MENOR 19 / N30: el agregador acepta la parte (run sana + 11 mutantes).
        base = Path(self._tmp.name) / "agg-n30"
        run_case = self.case()
        run_case.nonce = "0000000000000000"
        run_case.build()
        run_part = base / "run"
        run_case.write(run_part)
        gate_core.write_json(run_part / "verdict.json",
                             s3_eval.evaluate(run_part, repo_root=self.root))
        for idx, (name, spec) in enumerate(s3_mutants.EXPECTED_MUTANTS.items(), start=1):
            mcase = self.case()
            mcase.nonce = f"{idx:016x}"
            mcase.build(checks={"S3-00", spec["must_fail_checks"][0]})
            _MUTATIONS[name](mcase)
            mpart = base / f"mut-{name}"
            mcase.write(mpart)
            gate_core.write_json(mpart / "verdict.json",
                                 s3_eval.evaluate(mpart, repo_root=self.root))
            gate_core.write_json(mpart / "injection.json",
                                 {"applied": True, "observable_effect": {"mutant": name}})
        agg = f03_common.aggregate_spike(base, "S3", repo_root=self.root)
        self.assertEqual(agg["exit_code"], 0, agg)
        # Partes con identidad distinta (p. ej. otro exp_pbo/stamp) -> mixed_parts.
        mpart = base / "mut-wrong_emote_cmd" / "manifest.json"
        man = gate_core.read_json(mpart)
        man["identity"]["params"] = dict(man["identity"]["params"], exp_probe_stamp="0" * 16)
        gate_core.write_json(mpart, man)
        agg2 = f03_common.aggregate_spike(base, "S3", repo_root=self.root)
        self.assertEqual(agg2["exit_code"], 2, agg2)
        self.assertIn("mixed_parts", agg2["reasons"], agg2)


class S3E2ETests(unittest.TestCase):
    """Extremo a extremo: el gate real produce evidencias que el evaluador reevalua."""

    def _gate(self, tmp, *extra, witness=None):
        evidence = Path(tmp) / "evidence"
        argv = ["spike", "S3", "--both", "--build", "offline",
                "--evidence", str(evidence), *extra]
        if witness is None:
            return m1_gate.main(argv), evidence
        with witness:
            return m1_gate.main(argv), evidence

    def _parts(self, evidence):
        if not evidence.is_dir():
            return []
        return [p for p in sorted(evidence.iterdir())
                if p.is_dir() and (p / "manifest.json").is_file() and (p / "samples").is_dir()]

    def _assert_orders_valid(self, part):
        rows = f03_common.read_jsonl(part / "samples" / "bridge.jsonl")
        hellos = {}
        for ev in rows:
            if ev.get("ev") == "hello" and ev.get("http") == 200:
                hellos.setdefault(ev.get("peer"), set()).add(ev.get("inst"))
        manifest = gate_core.read_json(part / "manifest.json")
        ttl = (manifest.get("params") or {}).get("ttl_ms")
        self.assertIsInstance(ttl, int, part)
        self.assertGreater(ttl, 0, part)
        enq = [ev for ev in rows if ev.get("ev") == "enq"]
        self.assertTrue(enq, part)
        delivered = {}
        for ev in rows:
            if ev.get("ev") in ("deliver", "expire") and isinstance(ev.get("op_id"), str):
                delivered.setdefault(ev["op_id"], []).append(ev)
        for ev in enq:
            self.assertIsInstance(ev.get("inst"), str, ev)
            self.assertTrue(ev["inst"], ev)
            self.assertIn(ev["inst"], hellos.get(ev.get("peer"), set()), ev)
            self.assertIsInstance(ev.get("t_ms"), (int, float), ev)
            self.assertGreater(ev["t_ms"], 0, ev)
            args = ev.get("args") or {}
            sk = list(args.get("sk") or [])
            sv = list(args.get("sv") or [])
            # El bridge retira qa_fault antes de registrar el enq
            # (bridge_qa._strip_qa_fault): la orden honesta llega sin el.
            self.assertNotIn("qa_fault", sk, ev)
            self.assertIn(ev.get("op_id"), delivered, ev)
            if "ttl_ms" in ev:
                self.assertEqual(ev["ttl_ms"], ttl, ev)
            if "issued_ms" in ev:
                self.assertIsNotNone(ev["issued_ms"], ev)

    def _assert_witness_orders(self, witness, part):
        manifest = gate_core.read_json(part / "manifest.json")
        ttl = (manifest.get("params") or {}).get("ttl_ms")
        enqueues = [e for e in witness._enqueues if e.get("ok")]
        self.assertTrue(enqueues, part)
        for rec in enqueues:
            self.assertIsInstance(rec.get("ttl_ms"), int, rec)
            self.assertGreater(rec["ttl_ms"], 0, rec)
            if isinstance(ttl, int):
                self.assertEqual(rec["ttl_ms"], ttl, rec)
            self.assertIsNotNone(rec.get("issued_ms"), rec)

    def test_e2e_full_run_reevaluate_and_orders(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = e2e_witness.Witness()
            rc, evidence = self._gate(tmp, witness=w)
            self.assertEqual(rc, 0)
            self.assertEqual(w.verify(evidence), [])
            parts = self._parts(evidence)
            self.assertTrue(parts, "el gate no dejo ninguna parte evaluable")
            self.assertIn("run", [p.name for p in parts])
            root = gate_core.read_json(evidence / "verdict.json")
            self.assertEqual(root["verdict"], "PASA", root)
            for part in parts:
                stored = gate_core.read_json(part / "verdict.json")
                fresh = s3_eval.evaluate(part, repo_root=REPO_TOP)
                self.assertEqual(fresh["exit_code"], stored["exit_code"], part.name)
                self.assertEqual(fresh["verdict"], stored["verdict"], part.name)
                self._assert_orders_valid(part)
                self._assert_witness_orders(w, part)

    def test_e2e_evaluate_only_preserves_verdict(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = e2e_witness.Witness()
            rc, evidence = self._gate(tmp, witness=w)
            self.assertEqual(rc, 0)
            self.assertEqual(w.verify(evidence), [])
            parts = self._parts(evidence)
            self.assertTrue(parts, "el gate no dejo ninguna parte evaluable")
            before = {p.name: (p / "verdict.json").read_bytes() for p in parts}
            rc, _ = self._gate(tmp, "--evaluate-only")
            self.assertEqual(rc, 0)
            for part in parts:
                self.assertEqual((part / "verdict.json").read_bytes(), before[part.name], part.name)

    def test_runner_without_peers_detected_by_witness(self):
        # No es e2e: tiene que pasar ya. Un runner que escribe a mano la
        # evidencia sana de Case, sin PartContext ni peers, pasa el gate
        # pero el testigo comun lo detecta por no_peer_process.
        with tempfile.TemporaryDirectory() as tmp:
            root, head, core, exp = _make_repo(tmp)

            def fabricator_run(args, evidence, argv):
                ev = Path(evidence)
                case = _new_case(root, head, core, exp)
                case.build()
                part = ev / "run"
                case.write(part)
                verdict = s3_eval.evaluate(part, repo_root=root)
                gate_core.write_json(part / "verdict.json", verdict)
                started = gate_core.utc_now()
                gate_core.write_json(
                    ev / "manifest.json",
                    gate_core.make_manifest("spike", "S3", args, argv, started, gate_core.utc_now()),
                )
                gate_core.write_json(ev / "verdict.json", verdict)
                return int(verdict["exit_code"])

            fake_mod = types.ModuleType("s3_run")
            fake_mod.run = fabricator_run
            saved = sys.modules.get("s3_run")
            sys.modules["s3_run"] = fake_mod
            try:
                ev_dir = Path(tmp) / "fabricated"
                with e2e_witness.Witness() as w:
                    rc = m1_gate.main(["spike", "S3", "--both", "--build", "offline",
                                       "--evidence", str(ev_dir)])
                self.assertEqual(rc, 0)
                problems = w.verify(ev_dir)
                codes = {p.code for p in problems}
                self.assertIn("no_peer_process", codes, problems)
                self.assertTrue(problems, problems)
            finally:
                if saved is None:
                    sys.modules.pop("s3_run", None)
                else:
                    sys.modules["s3_run"] = saved

    def test_reg_honest_order_without_qa_fault(self):
        # Regresion honesta: el bridge retira qa_fault del enq registrado,
        # asi que una orden sin esa clave tiene que validar.
        with tempfile.TemporaryDirectory() as tmp:
            part = Path(tmp) / "run"
            (part / "samples").mkdir(parents=True)
            gate_core.write_json(part / "manifest.json", {"params": {"ttl_ms": 5000}})
            args = _pack_args({"mode": "ONCE"}, {"reach_timeout_ms": 30000.0})
            sk = list(args["sk"])
            sv = list(args["sv"])
            idx = sk.index("qa_fault")
            sk.pop(idx)
            sv.pop(idx)
            args["sk"] = sk
            args["sv"] = sv
            rows = [
                {"ev": "hello", "http": 200, "peer": "server", "inst": "server-inst",
                 "ok": True, "t_ms": 1.0},
                {"ev": "enq", "op_id": "op-1", "peer": "server", "inst": "server-inst",
                 "verb": "act_behaviour_run", "args": args, "t_ms": 2.0},
                {"ev": "deliver", "op_id": "op-1", "peer": "server", "t_ms": 3.0},
                {"ev": "result", "http": 200, "op_id": "op-1", "peer": "server",
                 "t_ms": 4.0, "result": {"status": "done", "reason": ""}},
            ]
            _write_jsonl(part / "samples" / "bridge.jsonl", rows)
            self._assert_orders_valid(part)

    def test_e2e_r7_16_runner_cases_real_interfaces(self):
        # Punto 16 (brief:234-240) por interfaces reales, en carpetas
        # de evidencia distintas por invocacion (m1_gate devuelve 2 si
        # se reutiliza una carpeta no vacia con --part all):
        # (1) paginas llenas y poll ya cubiertos en test_r7_16_*;
        # (4) arbol modificado sin commitear: los sellos salen de
        #     git_head y la corrida offline da 0 PASA;
        # (5) DSBX_QA_EXP_PBO en diag simulado e invocaciones --part
        #     separadas con identidades distintas -> mixed_parts;
        # (N16) cursor vivo: job_read en running con pages_n > 1 y
        #     avance a la ultima pagina por su interfaz real.
        import os

        # (4) por la interfaz del evaluador sobre un repo sintetico.
        with tempfile.TemporaryDirectory() as tmp:
            root, head, core, exp = _make_repo(tmp)
            dev = root / "DayZSandbox_dev"
            (dev / "qa" / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission"
             / "DSBX_QA_W_Actor.c").write_bytes(b"class DSBX_QA_W_Actor {};\n// sin commitear\n")
            (dev / "qa" / "probe" / "DayZSandbox_QA_Expansion" / "scripts" / "4_World"
             / "DSBX_QA_Exp_Backend.c").write_bytes(b"class DSBX_QA_Exp_Backend {};\n// sin commitear\n")
            case = _new_case(root, head, core, exp)
            case.build()
            v = _eval_case(case, root, part_name="dirty-part")
            self.assertEqual(v["exit_code"], 0, v)

        # (5a) diag simulado sin EXP_PBO: 2 INCONCLUSO artifact_unverified.
        with tempfile.TemporaryDirectory() as tmp:
            root, head, core, exp = _make_repo(tmp)
            case = _new_case(root, head, core, exp, build="diag", exp_pbo_sha256=None)
            case.build()
            v = _eval_case(case, root, part_name="diag-part")
            self.assertEqual(v["exit_code"], 2, v)
            self.assertIn("artifact_unverified", v["reasons"], v)
            # (5b) dos invocaciones --part con exp_pbo_sha256
            # distintos -> aggregate_spike da mixed_parts.
            base = Path(tmp) / "agg-diag"
            run_case = _new_case(root, head, core, exp, build="diag", exp_pbo_sha256="a" * 64)
            run_case.nonce = "0000000000000000"
            run_case.build()
            run_part = base / "run"
            run_case.write(run_part)
            gate_core.write_json(run_part / "verdict.json",
                                 s3_eval.evaluate(run_part, repo_root=root))
            for idx, (name, spec) in enumerate(s3_mutants.EXPECTED_MUTANTS.items(), start=1):
                sha = "b" * 64 if name == "wrong_emote_cmd" else "a" * 64
                c = _new_case(root, head, core, exp, build="diag", exp_pbo_sha256=sha)
                c.nonce = f"{idx:016x}"
                c.build(checks={"S3-00", spec["must_fail_checks"][0]})
                _MUTATIONS[name](c)
                part = base / f"mut-{name}"
                c.write(part)
                gate_core.write_json(part / "verdict.json",
                                     s3_eval.evaluate(part, repo_root=root))
                gate_core.write_json(part / "injection.json",
                                     {"applied": True, "observable_effect": {"mutant": name}})
            agg = f03_common.aggregate_spike(base, "S3", repo_root=root)
            self.assertEqual(agg["exit_code"], 2, agg)
            self.assertIn("mixed_parts", agg["reasons"], agg)

        # (N16 + gate) por PartContext y por el gate, carpeta distinta.
        args = argparse.Namespace(
            build="offline", both=True, ttl_ms=1000, retry_ms=300,
            lease_ms=600, hold_ms=300, seed=20261026, peer_timeout=20,
            pbo=None, fault=None, server_profile=None, client_profile=None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            with f03_common.PartContext(
                base_dir=Path(tmp) / "n16", part_name="run", spike_id="S3", args=args, argv=[]
            ) as ctx:
                self.assertIsNone(ctx.startup_reason)
                scene_case = _new_case(Path(tmp), "0" * 40, "0" * 16, "0" * 16)
                scene = f03_common.issue_one(
                    ctx, "server", "act_scene_apply", scene_case.scene_args(props=2, rows=2, seed=1))
                self.assertEqual(scene.status, "done", scene)
                job = f03_common.issue_one(
                    ctx, "server", "act_behaviour_run",
                    _pack_args({"mode": "ROAM", "actor_id": "actor_1"},
                               {"radius_m": 15.0, "duration_ms": 600000.0,
                                "sample_step_ms": 5000.0}))
                self.assertEqual(job.status, "done", job)
                # Cursor vivo: primera pagina en running y avance.
                first = f03_common.issue_one(
                    ctx, "server", "job_read",
                    _pack_args({"job": job.op_id}, {"page_n": 0.0, "cursor_page_n": 0.0}))
                self.assertEqual(first.status, "done", first)
                pages_n = first.payload["num"].get("pages_n")
                self.assertIsNotNone(pages_n, first)
                if pages_n > 1:
                    cursor = int(pages_n) - 1
                    last = f03_common.issue_one(
                        ctx, "server", "job_read",
                        _pack_args({"job": job.op_id},
                                   {"page_n": float(cursor), "cursor_page_n": float(cursor)}))
                    self.assertEqual(last.status, "done", last)
            rc, evidence = self._gate(str(Path(tmp) / "gate-a"), "--part", "run")
            self.assertEqual(rc, 0, evidence)
            self.assertTrue(self._parts(evidence), evidence)
            pbo = Path(tmp) / "exp.pbo"
            pbo.write_bytes(b"PBO")
            old = os.environ.get("DSBX_QA_EXP_PBO")
            os.environ["DSBX_QA_EXP_PBO"] = str(pbo)
            try:
                rc2, evidence2 = self._gate(str(Path(tmp) / "gate-b"))
            finally:
                if old is None:
                    os.environ.pop("DSBX_QA_EXP_PBO", None)
                else:
                    os.environ["DSBX_QA_EXP_PBO"] = old
            self.assertEqual(rc2, 0, evidence2)

    def test_e2e_lease_expired_blocks_effects_and_allows_cleanup(self):
        # E1 (r8): la orden que caduca nunca llega al peer por el bridge
        # (503 en el corte y renovacion del lease al reconectar), asi que
        # la guarda se aisla en proceso con reloj virtual, y la limpieza
        # local durante la desconexion se acredita aparte en el e2e.
        import fake_ext_actor
        import fake_peer

        class _StubPeer:
            frame = 1

            def __init__(self, valid):
                self._valid = valid
                self.now = 1000.0

            def lease_valid(self):
                return self._valid

            def local_ms(self):
                return self.now

        # r9-7: primero se crean los actores y se mandan argumentos
        # validos (freeze_b incluido), como valida X_Base antes del lease.
        _scene_valid = _pack_args(
            {"cap_mode": "normal"}, {"props_n": 2.0},
            ["x_m", "z_m"], ["actor_id", "character", "wardrobe_spec"],
            [{"actor_id": "actor_1", "character": "SurvivorM_Mirek", "wardrobe_spec": "",
              "x_m": 4520.0, "z_m": 10320.0},
             {"actor_id": "actor_2", "character": "SurvivorF_Eva", "wardrobe_spec": "",
              "x_m": 4524.0, "z_m": 10324.0}])
        for verb, packed in (
            ("act_scene_apply", _scene_valid),
            ("act_behaviour_run", _pack_args(
                {"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
                {"reach_timeout_ms": 60000.0, "sample_step_ms": 500.0},
                ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])),
            ("act_emote_run", _pack_args(
                {"emote_key": "nod", "test_case": "normal", "actor_id": "actor_1"},
                {"start_timeout_ms": 5000.0, "sample_step_ms": 250.0})),
            ("act_combat_stage", _pack_args(
                {"actor_id": "actor_1", "faction_key": "qa_hostile",
                 "infected_class": "ZmbM_PatrolNormal_Autumn"}, {"dist_m": 4.0})),
            ("act_env_freeze", _pack_args({}, {"freeze_b": 1.0})),
        ):
            peer = _StubPeer(valid=True)
            jobs = fake_peer.JobMgr(peer)
            ext = fake_ext_actor.create_ext(peer, jobs)
            ext.init(peer, jobs)
            if verb != "act_scene_apply":
                _st, _rs, _pl = ext.on_start_op(
                    {"verb": "act_scene_apply", "op_id": "guard-create", "qa_fault": None},
                    wire.unpack_payload(_scene_valid), _scene_valid)
                self.assertEqual(_st, "done", (verb, _st, _rs))
            peer._valid = False
            status, reason, _payload = ext.on_start_op(
                {"verb": verb, "op_id": "guard-op", "qa_fault": None},
                wire.unpack_payload(packed), packed)
            self.assertEqual((status, reason), ("error", "lease_expired"), verb)
            self.assertEqual(jobs.live_count(), 0, verb)
        peer = _StubPeer(valid=False)
        jobs = fake_peer.JobMgr(peer)
        ext = fake_ext_actor.create_ext(peer, jobs)
        ext.init(peer, jobs)
        packed = _pack_args()
        status, reason, _payload = ext.on_start_op(
            {"verb": "act_reset", "op_id": "guard-reset", "qa_fault": None},
            wire.unpack_payload(packed), packed)
        self.assertEqual(status, "done", (status, reason))

        # E2E: orden durante el corte = no entregada y sin efecto; el
        # trabajo y el gesto pendiente mueren en local al caducar.
        args = argparse.Namespace(
            build="offline", both=True, ttl_ms=1000, retry_ms=300,
            lease_ms=600, hold_ms=300, seed=20261026, peer_timeout=20,
            pbo=None, fault=None, server_profile=None, client_profile=None,
        )
        with tempfile.TemporaryDirectory() as tmp:
            with f03_common.PartContext(
                base_dir=Path(tmp), part_name="run", spike_id="S3", args=args, argv=[]
            ) as ctx:
                self.assertIsNone(ctx.startup_reason)
                scene_case = _new_case(Path(tmp), "0" * 40, "0" * 16, "0" * 16)
                scene = f03_common.issue_one(
                    ctx, "server", "act_scene_apply", scene_case.scene_args(props=2, rows=2, seed=1)
                )
                self.assertEqual(scene.status, "done", scene)
                base = f03_common.issue_one(ctx, "server", "act_observe", _pack_args())
                self.assertEqual(base.status, "done", base)
                base_props = base.payload["num"].get("world_props_n")
                base_actors = base.payload["num"].get("world_actors_n")
                base_mut = base.payload["num"].get("total_mutations_seq_n")
                self.assertEqual(base_actors, 2.0, base)
                job = f03_common.issue_one(
                    ctx, "server", "act_behaviour_run",
                    _pack_args({"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
                               {"reach_timeout_ms": 60000.0, "settle_window_ms": 10000.0,
                                "sample_step_ms": 500.0},
                               ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                               [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}]),
                )
                self.assertEqual(job.status, "done", job)
                emote = f03_common.issue_one(
                    ctx, "server", "act_emote_run",
                    _pack_args({"emote_key": "nod", "test_case": "cancel_after_start",
                                "actor_id": "actor_2"},
                               {"start_timeout_ms": 5000.0, "sample_step_ms": 250.0,
                                "post_watch_ms": 3000.0}),
                )
                self.assertEqual(emote.status, "done", emote)
                ctx.bridge.cut("server", ctx.lease_ms + 4000)
                time.sleep((ctx.lease_ms + 800) / 1000.0)
                blocked = f03_common.issue_one(
                    ctx, "server", "act_scene_apply",
                    _pack_args({"cap_mode": "normal"}, {"props_n": 2.0}),
                    timeout_ms=800,
                )
                # Durante el corte la orden no se entrega: nunca "done".
                self.assertNotEqual(blocked.status, "done", blocked)
                time.sleep(3.5)
                paged = f03_common.read_job_pages(ctx, "server", job.op_id)
                self.assertEqual(paged["state"], "failed", paged)
                self.assertEqual(paged["reason"], "lease_expired", paged)
                end_tick = paged["num"].get("end_tick_ms")
                self.assertIsNotNone(end_tick, paged)
                rows = paged.get("rows") or []
                for row in rows:
                    if row.get("tick_ms") is not None:
                        self.assertLessEqual(row["tick_ms"], end_tick, row)
                # El gesto de verdad pendiente quedo retirado en local.
                epaged = f03_common.read_job_pages(ctx, "server", emote.op_id)
                self.assertEqual(epaged["state"], "failed", epaged)
                self.assertEqual(epaged["reason"], "lease_expired", epaged)
                erows = epaged.get("rows") or []
                self.assertTrue(erows, epaged)
                self.assertEqual(erows[-1].get("exp_pending_id"), 0.0, erows[-1])
                after = f03_common.issue_one(ctx, "server", "act_observe", _pack_args())
                self.assertEqual(after.status, "done", after)
                self.assertEqual(after.payload["num"].get("world_props_n"), base_props)
                self.assertEqual(after.payload["num"].get("world_actors_n"), base_actors)
                self.assertEqual(after.payload["num"].get("total_mutations_seq_n"), base_mut)
                if rows:
                    last = rows[-1]
                    obs_rows = [r for r in after.payload["rows"] if r.get("actor_id") == "actor_1"]
                    self.assertTrue(obs_rows, after)
                    self.assertAlmostEqual(obs_rows[0]["x_m"], last["x_m"], delta=0.6)
                    self.assertAlmostEqual(obs_rows[0]["z_m"], last["z_m"], delta=0.6)
                # Tras reconectar, la limpieza sigue funcionando.
                cleanup = f03_common.issue_one(ctx, "server", "act_reset", _pack_args())
                self.assertEqual(cleanup.status, "done", cleanup)
                cleaned = f03_common.issue_one(ctx, "server", "act_observe", _pack_args())
                self.assertEqual(cleaned.status, "done", cleaned)
                self.assertEqual(cleaned.payload["num"].get("world_actors_n"), 0.0, cleaned)
                self.assertEqual(cleaned.payload["num"].get("world_props_n"), 0.0, cleaned)


if __name__ == "__main__":
    unittest.main()
