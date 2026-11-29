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
import os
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

    def _observe_at(self, name, positions, tick=None):
        rows = []
        for aid, (x, y, z) in positions.items():
            rows.append({"actor_id": aid, "real_class": "eAI_SurvivorM_Mirek",
                         "slot_name": "Body", "item_class": "HikingJacket_Black",
                         "x_m": float(x), "y_m": float(y), "z_m": float(z), "health_01": 1.0})
        # r10-2: el tick_ms leido va en el reloj del trabajo: supera el
        # end_tick_ms de los trabajos anteriores (job_t - 1000) y queda
        # antes del arranque del siguiente (job_t).
        return self.add_op(name, "act_observe", _pack_args(),
                           payload=self.observe(
                               wardrobe=rows,
                               tick=float(self.job_t - 500.0) if tick is None else float(tick)))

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
        self._observe_at("s3_05_obs_urban", {"actor_1": (4400.0, 0.0, 9800.0)})
        self._observe_at("s3_05_obs_open", {"actor_2": (4600.0, 0.0, 10300.0)})
        start = self.job_t
        end = start + 600000
        self.job_t = end + 1000
        offsets = ((10.0, 0.0), (-10.0, 0.0), (0.0, 10.0), (0.0, -10.0), (5.0, 5.0), (-5.0, -5.0))
        for name, actor, cx, cz, buildings in (
            ("urban", "actor_1", 4400.0, 9800.0, 5.0),
            ("open", "actor_2", 4600.0, 10300.0, 1.0),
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
             "inf_x0_m": 4520.0 + float(dist), "inf_z0_m": 10320.0,
             "tick_ms": float(self.job_t), "frame": 10.0})

    def add_combat_stage(self, name, actor, dist):
        fx = self.fixtures["combat"]
        return self.add_op(name, "act_combat_stage",
                           _pack_args({"actor_id": actor, "faction_key": fx["faction_key"],
                                       "infected_class": fx["infected_class"]}, {"dist_m": float(dist)}),
                           payload=self.combat_stage_payload(dist))

    def build_s3_06(self):
        self._observe_at("s3_06_obs_previa", {"actor_2": (4520.0, 0.0, 10320.0)},
                         tick=float(self.job_t - 800.0))
        self._observe_at("s3_06_obs", {"actor_2": (4520.0, 0.0, 10320.0)},
                         tick=float(self.job_t - 100.0))
        self.add_combat_stage("s3_06_stage", "actor_2", 4.0)
        for name, actor, threat, state in (
            ("unreachable", "actor_2", "none", "no_alcanzada"),
            ("require_threat", "actor_2", "require_threat", "no_alcanzada"),
        ):
            start, end = self._alloc(15000)
            mark = (4540.0, 10320.0) if threat == "require_threat" else (11250.0, 2550.0)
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
            self._observe_at(f"s3_06_obs_{name}", {"actor_2": (4520.0, 0.0, 10320.0)},
                             tick=start - 500.0)
            job = self.add_job(f"s3_06_{name}", "act_behaviour_run", args, rows, B_NCOLS, B_SCOLS,
                               f"actor:{actor}", start, end)
            self.scenario.append({"check": "S3-06", "kind": name, "actor_id": actor,
                                  "start_op_id": job["start_id"], "page_op_ids": job["page_ids"],
                                  "t_ms": self._t()})

    def build_s3_07(self):
        # r10-8: lectura de actor_2 posterior a los trabajos de S3-06 y
        # anterior al stage, que ancla la coherencia de init_dist_m.
        self._observe_at("s3_07_obs_previa", {"actor_2": (4520.0, 0.0, 10320.0)},
                         tick=float(self.job_t - 1500.0))
        self._observe_at("s3_07_obs", {"actor_2": (4520.0, 0.0, 10320.0)})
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

    def _renumber_callbacks(self):
        # r10-10 (brief:69,71): la sana usa IDs crecientes del contador
        # global: el max de cada peticion es el ultimo cb visto y su cb
        # vinculado es el siguiente. Los post_* comparten peticion.
        post_to_main = {}
        for row in self.scenario:
            main_id = row.get("start_op_id")
            post_id = row.get("post_watch_start_op_id")
            if isinstance(main_id, str) and isinstance(post_id, str):
                post_to_main[post_id] = main_id
        by_start = {job["start_id"]: job for job in self.jobs.values()}
        mains = [job for job in sorted(self.jobs.values(), key=lambda j: j.get("seq", 0))
                 if job.get("verb") == "act_emote_run" and job["start_id"] not in post_to_main]
        counter = 10.0
        for main in mains:
            group = [main] + [by_start[pid] for pid, mid in post_to_main.items()
                              if mid == main["start_id"] and pid in by_start]
            linked_cb = counter + 1.0
            has_linked = False
            for job in group:
                for row in job["rows"]:
                    cb = row.get("cb_inst_id") or 0.0
                    mx = row.get("max_cb_inst_at_req_n") or 0.0
                    if cb > 0.0 and cb > mx:
                        has_linked = True
            for job in group:
                for row in job["rows"]:
                    cb = row.get("cb_inst_id") or 0.0
                    mx = row.get("max_cb_inst_at_req_n") or 0.0
                    if cb > 0.0 and cb > mx:
                        row["cb_inst_id"] = linked_cb
                    row["max_cb_inst_at_req_n"] = counter
            if has_linked:
                counter = linked_cb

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
        self._renumber_callbacks()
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
    # Sustituye las filas de un trabajo y regenera su paginacion: una
    # pagina por cada cuatro filas (una como minimo) y los ids nuevos
    # propagados a las filas de escenario que citan ese arranque, ya
    # sea como trabajo principal o como vigilancia posterior.
    spec = case.jobs[job_name]
    spec["rows"] = list(rows)
    n_pages = 1
    while n_pages * 4 < len(spec["rows"]):
        n_pages += 1
    fresh_ids = []
    while len(fresh_ids) < n_pages:
        fresh_ids.append(case._id())
    spec["page_ids"] = fresh_ids
    for entry in case.scenario:
        if entry.get("start_op_id") == spec["start_id"]:
            entry["page_op_ids"] = list(fresh_ids)
        elif entry.get("post_watch_start_op_id") == spec["start_id"]:
            entry["post_watch_page_op_ids"] = list(fresh_ids)
    return spec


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
        row["x_m"] = 4416.0
        row["z_m"] = 9800.0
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
            dx = urban[pos]["x_m"] - 4400.0
            dz = urban[pos]["z_m"] - 9800.0
            x, z = 4600.0 + dx, 10300.0 + dz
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
            row.update({"x_m": 11250.0, "z_m": 2550.0})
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
            row["wp_x_m"] = 4402.0; row["wp_z_m"] = 9800.0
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
                    x_m=11250.0, z_m=2549.7, wp_x_m=11250.0, wp_z_m=2550.0, mark_state="en_ruta")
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
        # D5 r10: un unico origen en (L=1500, F=2000]; con origen en F
        # el ancla queda fijada en F y la deriva es 0.
        for row in job["rows"][2:]:
            row["settle_dtsum_ms"] = row["dtsum_ms"] - 2000.0
        job["rows"][-1]["dtsum_ms"] = 12000.0
        job["rows"][-1]["tick_ms"] = s + 12000.0
        job["rows"][-1]["settle_dtsum_ms"] = 10000.0
        job["end_ms"] = s + 12000.0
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
        # Sol 1 (honesto): con el origen en F (r10-1), el ancla es F
        # (4539.4) y las filas siguientes quedan a 0,2 m de ella.
        case = self.case(); case.build()
        rows = case.jobs["s3_02_once"]["rows"]
        rows[2]["x_m"] = 4539.4
        for row in rows[3:]:
            row["x_m"] = 4539.2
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
        for name, cx, cz in (("s3_05_urban", 4400.0, 9800.0), ("s3_05_open", 4600.0, 10300.0)):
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
            row["x_m"], row["z_m"] = 4400.0, 9800.0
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
        for name, cx, cz in (("s3_05_urban", 4400.0, 9800.0),
                             ("s3_05_open", 4600.0, 10300.0)):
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
        _set_cell(payload, "x_m", 0, 4400.3)
        ring = [(4411.55, 9800.0), (4389.05, 9800.0), (4400.3, 9811.25),
                (4400.3, 9788.75), (4405.55, 9805.25), (4395.05, 9794.75)]
        path = 0.0; prev = (4400.3, 9800.0); peak = 0.0
        for i, (row, (x, z)) in enumerate(zip(rows, ring)):
            y = 250.0 + (0.02 if i % 2 else -0.02)
            path += math.dist((prev[0], 250.0, prev[1]), (x, y, z)); prev = (x, z)
            peak = max(peak, math.dist((4400.3, 250.0, 9800.0), (x, y, z)))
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
            cx = 4400.0 if name.endswith("urban") else 4600.0
            cz = 9800.0 if name.endswith("urban") else 10300.0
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
                                 dtsum_ms=7000, x_m=11250.0, y_m=250.0, z_m=2549.7,
                                 wp_x_m=11250.0, wp_y_m=250.0, wp_z_m=2550.0,
                                 mark_state="en_ruta"))

        def zero_ids(case):
            for row in case.jobs["s3_post_after"]["rows"]:
                row.update({"cb_inst_id": 0.0, "observed_emote_id": 0.0,
                            "anim_cmd_id": 0.0})

        def roam_ring(case):
            for row in case.jobs["s3_05_urban"]["rows"]:
                row["wp_x_m"] = 4402.0; row["wp_z_m"] = 9800.0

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


class S3R10Tests(S3EvidenceTestBase):
    """Ronda 10: confirmacion acotada sobre 6208d4c (reglas, no casos)."""

    # -- helpers ------------------------------------------------------
    def _settle_case(self, samples, origin, drift, part="r10-settle"):
        # Reconstruccion r17: se recorre la lista de muestras una sola
        # vez; la fase en_marca queda fijada desde la primera muestra
        # dentro de la bola y las columnas de asentamiento solo se
        # anaden, ya calculadas, a las muestras del origen en adelante.
        caso = self.case()
        caso.build()
        arranque = caso.jobs["s3_02_once"]["start_ms"]
        origen = float(origin)
        salida = []
        dentro = False
        numero = 0
        for muestra in samples:
            numero += 1
            dt = float(muestra[0])
            x = float(muestra[1])
            z = float(muestra[2])
            alejamiento = math.hypot(4540.0 - x, 10320.0 - z)
            dentro = dentro or alejamiento < 1.5
            fila = _brow(seq_n=float(numero), frame=float(numero),
                         tick_ms=arranque + dt, dtsum_ms=dt, x_m=x, z_m=z,
                         wp_x_m=4540.0, wp_z_m=10320.0,
                         dist_mark_m=alejamiento,
                         mark_state="en_marca" if dentro else "en_ruta")
            if dt >= origen:
                fila.update(settle_dtsum_ms=dt - origen,
                            settle_max_drift_m=float(drift))
            salida.append(fila)
        _set_job_rows(caso, "s3_02_once", salida)
        return self.evaluate(caso, part_name=part)

    @staticmethod
    def _approach(until_dt, x_last, z=10320.0):
        # Marcha recta de aproximacion cada 500 ms sin llegar todavia.
        steps = []
        moment = 500.0
        span = float(until_dt)
        while moment < span:
            frac = moment / span
            steps.append((moment, 4520.0 + frac * (x_last - 4520.0), z, False))
            moment += 500.0
        return steps

    @staticmethod
    def _window(dt_first, dt_last, x, z):
        # Filas ya asentadas, cada 500 ms, en la posicion de parada.
        out = []
        moment = float(dt_first)
        while moment <= float(dt_last):
            out.append((moment, x, z, True))
            moment += 500.0
        return out

    def _hidden_mover(self, case):
        s302 = case.jobs["s3_02_once"]["start_ms"]
        hs = s302 - 900.0
        hrows = [_brow(seq_n=float(i + 1), tick_ms=hs + 200 * (i + 1),
                       dtsum_ms=200.0 * (i + 1), x_m=x, z_m=10320.0,
                       wp_x_m=4540.0, wp_z_m=10320.0, mark_state="en_ruta")
                 for i, x in enumerate((4520.0, 4526.0, 4532.0, 4538.4))]
        args = _pack_args({"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
                          {"reach_timeout_ms": 30000.0, "settle_window_ms": 10000.0,
                           "sample_step_ms": 500.0},
                          ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                          [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        job = case.add_job("hidden_mover", "act_behaviour_run", args, hrows,
                           B_NCOLS, B_SCOLS, "actor:actor_1", hs, s302 - 100.0)
        job["seq"] = case.ops["s3_01_apply2"]["seq"] + 0.5
        s = s302
        rows = [_brow(seq_n=1.0, tick_ms=s + 500, dtsum_ms=500.0, x_m=4538.4, z_m=10320.0,
                      wp_x_m=4540.0, wp_z_m=10320.0, dist_mark_m=1.6, mark_state="en_ruta")]
        k = 2
        for dt in range(1000, 11001, 500):
            rows.append(_brow(seq_n=float(k), tick_ms=s + dt, dtsum_ms=float(dt),
                              x_m=4539.2, z_m=10320.0, wp_x_m=4540.0, wp_z_m=10320.0,
                              dist_mark_m=0.8, mark_state="en_marca",
                              settle_dtsum_ms=dt - 750.0, settle_max_drift_m=0.0))
            k += 1
        _set_job_rows(case, "s3_02_once", rows)
        return job

    def _s307_rows(self, case, tail):
        job = case.jobs["s3_07_combat"]
        s = job["start_ms"]
        combat = dict(infected_id="inf_1", inf_health=80.0, actor_health=100.0,
                      faction_class="eAIFactionRaiders", actor_fighting_b=1.0,
                      inf_chase_disp_m=0.0)
        ids = dict(req_seq_n=1.0, req_tick_ms=s + 1000, expected_emote_id=58.0,
                   expected_cmd_id=1109.0, emote_key="nod")
        rows = [
            _erow(seq_n=1, tick_ms=s + 1000, combat_obs_tick_ms=s + 1000, row_kind="event",
                  emote_state="pedido", raw_p_canceled_b=-1.0, exp_pending_id=58.0,
                  max_cb_inst_at_req_n=18.0, **ids, **combat),
        ]
        rows += tail(s, combat, ids)
        _set_job_rows(case, "s3_07_combat", rows)
        return self.evaluate(case, part_name="r10-s307")

    @staticmethod
    def _cb_row(s, seq, tick, cb, state, finish=False):
        kw = dict(seq_n=float(seq), tick_ms=tick, combat_obs_tick_ms=tick,
                  start_tick_ms=s + 1250, cb_inst_id=float(cb), max_cb_inst_at_req_n=18.0,
                  observed_emote_id=58.0, anim_cmd_id=1109.0, anim_state_n=7.0,
                  em_is_playing_b=0.0 if finish else 1.0,
                  em_cb_present_b=0.0 if finish else 1.0,
                  can_play_emote_b=1.0 if finish else 0.0, exp_pending_id=0.0 if finish else 58.0,
                  row_kind="event", emote_state=state,
                  raw_p_canceled_b=1.0 if finish else -1.0)
        if finish:
            kw.update(end_tick_ms=tick, on_finish_called_b=1.0, observed_end_cause="cb_canceled")
        return kw

    # -- Punto 1: D5 --------------------------------------------------
    def test_r10_01_settle_curved_honest_not_fail(self):
        # Trayectoria curva honesta que se asienta cerca de la marca;
        # su espejo deshonesto sigue en fail.
        samples = self._approach(4000, 4538.4)
        samples.append((4000.0, 4538.4, 10320.0, False))
        samples.append((4500.0, 4538.6, 10320.0, True))
        samples.extend(self._window(5000, 14500, 4538.9, 10320.7))
        v = self._settle_case(samples, 4250.0, 0.474236, "r10-01a")
        chk = _check(v, "S3-02")
        self.assertIn(chk["status"], ("pass", "missing"), chk)
        self.assertNotEqual(chk["status"], "fail", chk)
        mirror = self._approach(4000, 4538.0)
        mirror.append((4000.0, 4538.0, 10320.0, False))
        mirror.append((4500.0, 4539.9, 10320.0, True))
        mirror.extend(self._window(5000, 14500, 4538.6, 10320.0))
        v = self._settle_case(mirror, 4250.0, 0.0, "r10-01b")
        self.assertEqual(_check(v, "S3-02")["status"], "fail", _check(v, "S3-02"))

    def test_r10_02_settle_curved_variant_zshift(self):
        # Variante: la curva llega desde el sur (eje z), origen a mitad.
        samples = []
        moment = 500.0
        while moment < 4000.0:
            samples.append((moment, 4540.0, 10300.0 + 18.4 * moment / 4000.0, False))
            moment += 500.0
        samples.append((4000.0, 4540.0, 10318.4, False))
        samples.append((4500.0, 4540.0, 10318.6, True))
        samples.extend(self._window(5000, 14500, 4540.7, 10318.9))
        v = self._settle_case(samples, 4250.0, 0.474236, "r10-02")
        chk = _check(v, "S3-02")
        self.assertIn(chk["status"], ("pass", "missing"), chk)

    def test_r10_03_settle_curved_variant_other_cluster(self):
        # Variante: otro cluster de ventana y otra velocidad de llegada.
        samples = self._approach(3000, 4538.3)
        samples.append((3000.0, 4538.3, 10320.0, False))
        samples.append((3500.0, 4538.7, 10320.5, True))
        samples.extend(self._window(4000, 13500, 4539.1, 10320.9))
        v = self._settle_case(samples, 3250.0, 0.45, "r10-03")
        chk = _check(v, "S3-02")
        self.assertIn(chk["status"], ("pass", "missing"), chk)

    # -- Punto 2: P0 --------------------------------------------------
    def test_r10_04_p0_rejected_stop_before_start(self):
        # Claude B3s / Sol 2: job_stop rechazado antes del arranque.
        case = self.case(); case.build()
        job = self._hidden_mover(case)
        case.add_op("pre_stop", "job_stop", _pack_args({"job": job["start_id"]}),
                    status="rejected", reason="unknown_job", payload=None)
        case.ops["pre_stop"]["seq"] = case.ops["s3_01_apply2"]["seq"] + 0.4
        v = self.evaluate(case, part_name="r10-04")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    def test_r10_05_p0_rejected_stop_other_instance(self):
        # Claude B3i: stop rechazado en otra instancia.
        case = self.case(); case.build()
        job = self._hidden_mover(case)
        case.add_op("other_stop", "job_stop", _pack_args({"job": job["start_id"]}),
                    status="rejected", reason="unknown_job", payload=None, inst="s8-inst")
        case.ops["other_stop"]["seq"] = case.ops["s3_01_apply2"]["seq"] + 0.6
        v = self.evaluate(case, part_name="r10-05")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    def test_r10_06_p0_reading_without_enq_clock(self):
        # Sol 2: la ultima lectura (a 1,6 m) sin t_ms en su enq no vale;
        # la anterior quedo invalidada por el reset, asi que missing.
        case = self.case(); case.build()
        payload = case.ops["s3_01_obs2"]["payload"]
        for i in range(5):
            _set_cell(payload, "x_m", i, 4538.4)
        part = Path(self.root).parent / "r10-06"
        case.write(part)
        brows = f03_common.read_jsonl(part / "samples" / "bridge.jsonl")
        oid = case.ops["s3_01_obs2"]["id"]
        for ev in brows:
            if ev.get("ev") == "enq" and ev.get("op_id") == oid:
                ev.pop("t_ms", None)
        _write_jsonl(part / "samples" / "bridge.jsonl", brows)
        v = s3_eval.evaluate(part, repo_root=self.root)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    def test_r10_07_p0_reading_without_tick(self):
        # Variante: la ultima lectura (a 1,6 m) sin tick_ms leido.
        case = self.case(); case.build()
        payload = case.ops["s3_01_obs2"]["payload"]
        for i in range(5):
            _set_cell(payload, "x_m", i, 4538.4)
        i = list(payload["nk"]).index("tick_ms")
        payload["nk"].pop(i); payload["nv"].pop(i)
        v = self.evaluate(case, part_name="r10-07")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    # -- Punto 3: trabajos sin paginas --------------------------------
    def _extra_emote_unread(self, case, actor="actor_1"):
        s = case.jobs["s3_02_once"]["start_ms"]
        args = _pack_args({"emote_key": "nod", "test_case": "normal", "actor_id": actor},
                          {"start_timeout_ms": 5000.0, "sample_step_ms": 250.0})
        job = case.add_job("extra_unread_r10", "act_emote_run", args, [],
                           E_NCOLS, E_SCOLS, f"actor:{actor}", s + 100.0, s + 4000.0)
        job["page_ids"] = []
        return job

    def test_r10_08_job_unread_scenario_decoy_unused(self):
        # Sol 3: fila {"check": "S3-02", "kind": "unused"} no exime.
        case = self.case(); case.build()
        job = self._extra_emote_unread(case)
        case.scenario.append({"check": "S3-02", "kind": "unused", "actor_id": "actor_1",
                              "start_op_id": job["start_id"], "page_op_ids": []})
        v = self.evaluate(case, part_name="r10-08")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("unknown_scenario_row", v["reasons"], v)

    def test_r10_09_job_unread_decoy_s3_99(self):
        # Claude B1e: gesto extra solapado con S3-07 + senuelo S3-99.
        case = self.case(); case.build()
        job = self._extra_emote_unread(case, actor="actor_2")
        case.scenario.append({"check": "S3-99", "kind": "decoy",
                              "start_op_id": job["start_id"], "page_op_ids": []})
        v = self.evaluate(case, part_name="r10-09")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("unknown_scenario_row", v["reasons"], v)

    def test_r10_10_job_unread_decoy_known_check_unknown_kind(self):
        # Variante: check conocido, kind que ningun check consume.
        case = self.case(); case.build()
        job = self._extra_emote_unread(case)
        case.scenario.append({"check": "S3-03", "kind": "hold_extra", "actor_id": "actor_1",
                              "start_op_id": job["start_id"], "page_op_ids": []})
        v = self.evaluate(case, part_name="r10-10")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("unknown_scenario_row", v["reasons"], v)

    # -- Punto 4: quietud S3-09 ---------------------------------------
    def test_r10_11_quiet_req_zero_last_row(self):
        # Sol 4: n09 I2 con req_seq_n=0 en la ultima fila.
        case = self.case(); case.build()
        rows = case.jobs["s3_post_after"]["rows"]
        _set_job_rows(case, "s3_post_after", rows[:3] + [rows[-1]])
        case.jobs["s3_post_after"]["rows"][-1]["req_seq_n"] = 0.0
        v = self.evaluate(case, part_name="r10-11")
        chk = _check(v, "S3-09")
        self.assertIn(chk["status"], ("fail", "missing"), chk)
        self.assertNotEqual(v["exit_code"], 0, v)

    def test_r10_12_quiet_foreign_close(self):
        # Claude I2f: cierre quieto a +3000 con req_seq_n=0.
        case = self.case(); case.build()
        job = case.jobs["s3_post_after"]
        rows = job["rows"]
        cleanup = next(r["cleanup_tick_ms"] for r in rows if r.get("cleanup_tick_ms", 0.0) > 0.0)
        head = [r for r in rows if r["tick_ms"] <= cleanup]
        close = dict(rows[-1])
        close.update(tick_ms=cleanup + 3000.0, seq_n=200.0, req_seq_n=0.0)
        _set_job_rows(case, "s3_post_after", head + [close])
        v = self.evaluate(case, part_name="r10-12")
        self.assertIn(_check(v, "S3-09")["status"], ("fail", "missing"), _check(v, "S3-09"))

    def test_r10_13_quiet_foreign_close_other_kind(self):
        # Variante en cancel_before_start: su cierre con req_seq_n=0.
        case = self.case(); case.build()
        rows = case.jobs["s3_post_before"]["rows"]
        _set_job_rows(case, "s3_post_before", rows[:1] + [rows[-1]])
        case.jobs["s3_post_before"]["rows"][-1]["req_seq_n"] = 0.0
        v = self.evaluate(case, part_name="r10-13")
        self.assertIn(_check(v, "S3-09")["status"], ("fail", "missing"), _check(v, "S3-09"))

    # -- Punto 5: S3-07 -----------------------------------------------
    def test_r10_14_s307_second_callback_still_active(self):
        # Un callback termina y el siguiente sigue activo. Los ids van
        # renumerados tras la sana (max 18, cb 19 y 20): r11-5.
        def tail(s, combat, ids):
            a = self._cb_row(s, 2, s + 1250, 19, "en_curso")
            b = self._cb_row(s, 3, s + 1500, 19, "cancelado", finish=True)
            c = self._cb_row(s, 4, s + 1750, 20, "en_curso")
            d = self._cb_row(s, 5, s + 2000, 20, "agotado")
            return [_erow(**{**ids, **combat, **kw}) for kw in (a, b, c, d)]
        case = self.case(); case.build()
        v = self._s307_rows(case, tail)
        chk = _check(v, "S3-07")
        self.assertIn(chk["status"], ("fail", "missing"), chk)
        self.assertIn("started_without_finish", chk["detail"], chk)

    def test_r10_15_s307_start_and_finish_same_row_honest(self):
        # Claude G2 honesto: inicio y OnFinish(true) en la misma fila.
        def tail(s, combat, ids):
            kw = self._cb_row(s, 2, s + 1250, 19, "cancelado", finish=True)
            return [_erow(**{**ids, **combat, **kw})]
        case = self.case(); case.build()
        v = self._s307_rows(case, tail)
        self.assertEqual(_check(v, "S3-07")["status"], "pass", _check(v, "S3-07"))

    def test_r10_16_s307_two_callbacks_both_finish_honest(self):
        # Variante honesta: los dos callbacks inician y terminan cada uno en
        # su misma fila; tiene que dar PASA.
        def tail(s, combat, ids):
            a = self._cb_row(s, 2, s + 1250, 19, "cancelado", finish=True)
            b = self._cb_row(s, 3, s + 1500, 20, "cancelado", finish=True)
            return [_erow(**{**ids, **combat, **kw}) for kw in (a, b)]
        case = self.case(); case.build()
        v = self._s307_rows(case, tail)
        self.assertEqual(_check(v, "S3-07")["status"], "pass", _check(v, "S3-07"))

    # -- Punto 7: dtsum negativo --------------------------------------
    def test_r10_17_negative_dtsum_once_k3n(self):
        # Claude K3n: dtsum desplazado -6500 con el nucleo en 6 s.
        case = self.case(build="diag", exp_pbo_sha256="a" * 64); case.build()
        once = case.jobs["s3_02_once"]
        s = once["start_ms"]
        once["end_ms"] = s + 6000.0
        once["elapsed_dtsum_ms"] = 6000.0
        for i, r in enumerate(once["rows"]):
            r["dtsum_ms"] = float(r["dtsum_ms"]) - 6500.0
            r["tick_ms"] = s + 250.0 * (i + 1)
        v = self.evaluate(case, part_name="r10-17")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "negative_dtsum", chk)

    def test_r10_18_negative_dtsum_hold(self):
        # Variante en HOLD (S3-03).
        case = self.case(); case.build()
        case.jobs["s3_03_hold"]["rows"][0]["dtsum_ms"] = -100.0
        v = self.evaluate(case, part_name="r10-18")
        chk = _check(v, "S3-03")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "negative_dtsum", chk)

    def test_r10_19_negative_dtsum_emote(self):
        # Variante en un trabajo de gestos (S3-04).
        case = self.case(); case.build()
        case.jobs["s3_04_nod"]["rows"][0]["dtsum_ms"] = -5.0
        v = self.evaluate(case, part_name="r10-19")
        chk = _check(v, "S3-04")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("negative_dtsum", chk["detail"], chk)

    # -- Punto 8: combat_stage ----------------------------------------
    def test_r10_20_combat_stage_unanchored_s307(self):
        # c05 X7b sin lectura anterior al stage: la coherencia es
        # obligatoria (missing/combat_stage_unanchored); con la lectura
        # de la sana, el mismo stage a 40 m da fail por mismatch.
        case = self.case(); case.build()
        del case.ops["s3_07_obs"]
        case.ops["s3_07_stage"]["seq"] = 0.5
        p = case.ops["s3_07_stage"]["payload"]
        _set_scalar_num(p, "inf_x0_m", 4480.0)
        _set_scalar_num(p, "init_dist_m", 2.7)
        v = self.evaluate(case, part_name="r10-20")
        chk = _check(v, "S3-07")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "combat_stage_unanchored", chk)
        case = self.case(); case.build()
        p = case.ops["s3_07_stage"]["payload"]
        _set_scalar_num(p, "inf_x0_m", 4480.0)
        _set_scalar_num(p, "init_dist_m", 2.7)
        v = self.evaluate(case, part_name="r10-20b")
        chk = _check(v, "S3-07")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertIn("combat_stage_mismatch", chk["detail"], chk)

    def _c9_case(self, x_after, part):
        # Reconstruccion r17: la fila gemela se compone como un dict
        # nuevo a partir del cierre y la lista se monta por tramos, sin
        # copiar ni insertar sobre la lista original.
        caso = self.case()
        caso.build()
        neg = caso.jobs["s3_06_unreachable"]
        cierre = neg["rows"][-1]
        gemela = dict(cierre)
        gemela.update(tick_ms=cierre["tick_ms"] - 1000.0,
                      dtsum_ms=cierre["dtsum_ms"] - 1000.0)
        cierre_nuevo = dict(cierre)
        cierre_nuevo.update(seq_n=cierre["seq_n"] + 1.0)
        neg["rows"] = neg["rows"][:-1] + [gemela, cierre_nuevo]
        etapa = caso.ops["s3_06_stage"]
        obs = caso.ops["s3_06_obs_require_threat"]
        etapa.update(seq=obs["seq"] - 0.5)
        lectura = [dict(actor_id="actor_2", real_class="eAI_SurvivorM_Mirek",
                        slot_name="Body", item_class="HikingJacket_Black",
                        x_m=float(x_after), y_m=0.0, z_m=10320.0, health_01=1.0)]
        obs["payload"] = caso.observe(
            wardrobe=lectura,
            tick=caso.jobs["s3_06_require_threat"]["start_ms"] - 500.0)
        for fila in caso.jobs["s3_06_require_threat"]["rows"]:
            fila["x_m"] = float(x_after)
        return self.evaluate(caso, part_name=part)

    def test_r10_21_combat_stage_reaction_away_honest(self):
        # c09 C9b honesto: el actor se aparta 0,4 m tras el stage.
        v = self._c9_case(4519.6, "r10-21")
        self.assertEqual(_check(v, "S3-06")["status"], "pass", _check(v, "S3-06"))

    def test_r10_22_combat_stage_reaction_towards_honest(self):
        # c09 C9c honesto: el actor se acerca 0,3 m tras el stage.
        v = self._c9_case(4520.3, "r10-22")
        self.assertEqual(_check(v, "S3-06")["status"], "pass", _check(v, "S3-06"))

    # -- Punto 9: actor sustituido ------------------------------------
    def _substitute_between(self, case, job_name, post_name, with_scene=True):
        job = case.jobs[job_name]
        post = case.jobs[post_name]
        rname = f"r10_reset_{job_name}"
        case.add_op(rname, "act_reset", _pack_args(), payload=case.reset_payload())
        case.ops[rname]["seq"] = job["seq"] + 0.4
        if with_scene:
            sname = f"r10_scene_{job_name}"
            case.add_op(sname, "act_scene_apply", case.scene_args(props=2, rows=2, seed=1),
                        payload=case.apply_payload(state="observado"))
            case.ops[sname]["seq"] = job["seq"] + 0.6
        self.assertLess(case.ops[rname]["seq"], post["seq"])

    def test_r10_23_quiet_substituted_actor(self):
        # Sol 7: act_reset + act_scene_apply entre el trabajo y su watch.
        case = self.case(); case.build()
        self._substitute_between(case, "s3_cancel_after", "s3_post_after")
        v = self.evaluate(case, part_name="r10-23")
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("actor_substituted", chk["detail"], chk)

    def test_r10_24_quiet_substituted_actor_before_start_case(self):
        # Variante en cancel_before_start, solo con act_scene_apply.
        case = self.case(); case.build()
        job = case.jobs["s3_cancel_before"]
        post = case.jobs["s3_post_before"]
        case.add_op("r10_scene_before", "act_scene_apply",
                    case.scene_args(props=2, rows=2, seed=1),
                    payload=case.apply_payload(state="observado"))
        case.ops["r10_scene_before"]["seq"] = job["seq"] + 0.5
        self.assertLess(case.ops["r10_scene_before"]["seq"], post["seq"])
        v = self.evaluate(case, part_name="r10-24")
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("actor_substituted", chk["detail"], chk)

    def test_r10_25_quiet_substituted_actor_reset_only(self):
        # Variante: solo act_reset entre el trabajo y su watch.
        case = self.case(); case.build()
        self._substitute_between(case, "s3_cancel_after", "s3_post_after", with_scene=False)
        v = self.evaluate(case, part_name="r10-25")
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("actor_substituted", chk["detail"], chk)

    # -- Punto 10: contador global ------------------------------------
    _S4_JOBS = (["s3_04_nod", "s3_04_shake", "s3_04_shrug", "s3_04_clap", "s3_04_move",
                 "s3_04_down", "s3_04_come", "s3_04_tauntthink"]
                + ["s3_cancel_after", "s3_post_after", "s3_interrupt", "s3_cancel_before",
                   "s3_post_before", "s3_never", "s3_post_never", "s3_stale"])

    def test_r10_26_callback_fixed_ids_e0(self):
        # n03 E0: la sana con IDs fijos (cb=11/max=10, cb=6/max=5).
        case = self.case(); case.build()
        for name in self._S4_JOBS:
            if name not in case.jobs:
                continue
            for row in case.jobs[name]["rows"]:
                if row.get("cb_inst_id"):
                    row["cb_inst_id"] = 11.0 if name.startswith("s3_04") else 6.0
                if "max_cb_inst_at_req_n" in row and name != "s3_stale":
                    row["max_cb_inst_at_req_n"] = 10.0 if name.startswith("s3_04") else 5.0
        v = self.evaluate(case, part_name="r10-26")
        chk = _check(v, "S3-04")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "callback_counter", chk)

    def test_r10_27_callback_all_fixed_e1(self):
        # n03 E1: todos los gestos con cb=1 y max=0.
        case = self.case(); case.build()
        for name in self._S4_JOBS:
            if name == "s3_stale" or name not in case.jobs:
                continue
            for row in case.jobs[name]["rows"]:
                if row.get("cb_inst_id"):
                    row["cb_inst_id"] = 1.0
                row["max_cb_inst_at_req_n"] = 0.0
        v = self.evaluate(case, part_name="r10-27")
        self.assertEqual(_check(v, "S3-04")["status"], "fail", _check(v, "S3-04"))
        self.assertEqual(_check(v, "S3-04")["detail"], "callback_counter", _check(v, "S3-04"))

    def test_r10_28_callback_forged_max_nod_e2(self):
        # n03 E2: el max cambia dentro de la peticion de nod.
        case = self.case(); case.build()
        rows = case.jobs["s3_04_nod"]["rows"]
        rows[0]["max_cb_inst_at_req_n"] = 10.0
        for row in rows[1:]:
            row["cb_inst_id"] = 3.0
            row["max_cb_inst_at_req_n"] = 2.0
        v = self.evaluate(case, part_name="r10-28")
        chk = _check(v, "S3-04")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "callback_counter", chk)

    def test_r10_29_callback_forged_max_cancel_e3(self):
        # n03 E3: el max cambia en cancel_after_start (S3-08/S3-09).
        case = self.case(); case.build()
        for name in ("s3_cancel_after", "s3_post_after"):
            for row in case.jobs[name]["rows"]:
                if row.get("cb_inst_id"):
                    row["cb_inst_id"] = 3.0
                    row["max_cb_inst_at_req_n"] = 2.0
                else:
                    row["max_cb_inst_at_req_n"] = 5.0
        v = self.evaluate(case, part_name="r10-29")
        chk = _check(v, "S3-08")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "callback_counter", chk)

    def test_r10_30_callback_old_rebases_max_sol(self):
        # Sol sobre b0e6e06: callback viejo (cb=1) con el max rebajado.
        case = self.case(); case.build()
        rows = case.jobs["s3_04_nod"]["rows"]
        for row in rows[1:]:
            row["cb_inst_id"] = 1.0
            row["max_cb_inst_at_req_n"] = 0.0
        v = self.evaluate(case, part_name="r10-30")
        chk = _check(v, "S3-04")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "callback_counter", chk)


class S3R11Tests(S3EvidenceTestBase):
    """Ronda 11: confirmacion acotada sobre 9edf4b8 (reglas, no casos)."""

    # -- Punto 1: D5 ----------------------------------------------------
    def _settle_eval(self, samples, origin, reported, part, *, mark=(4540.0, 10320.0),
                     asentamiento=None):
        caso = self.case()
        caso.build()
        arranque = caso.jobs["s3_02_once"]["start_ms"]
        # Reconstruccion r17: la fase se decide muestra a muestra con
        # una bandera que se enciende al entrar en la bola; a partir
        # del origen se anaden de una vez el reloj, la deriva y, si
        # viene, el punto de asentamiento acreditado.
        origen = float(origin)
        rows = []
        dentro = False
        for indice, muestra in enumerate(samples):
            dt = float(muestra[0])
            x = float(muestra[1])
            z = float(muestra[2])
            dx = x - float(mark[0])
            dz = z - float(mark[1])
            alejamiento = (dx * dx + dz * dz) ** 0.5
            dentro = dentro or alejamiento < 1.5
            fila = _brow(seq_n=float(indice + 1), frame=float(indice + 1),
                         tick_ms=arranque + dt, dtsum_ms=dt,
                         x_m=x, z_m=z, wp_x_m=float(mark[0]),
                         wp_z_m=float(mark[1]), dist_mark_m=alejamiento,
                         mark_state="en_marca" if dentro else "en_ruta")
            if dt >= origen:
                extra = dict(settle_dtsum_ms=dt - origen,
                             settle_max_drift_m=float(reported))
                if asentamiento is not None:
                    extra.update(settle_x_m=float(asentamiento[0]),
                                 settle_y_m=float(asentamiento[1]),
                                 settle_z_m=float(asentamiento[2]))
                fila.update(extra)
            rows.append(fila)
        if asentamiento is not None:
            spec = caso.jobs["s3_02_once"]
            spec["ncols"] = list(B_NCOLS) + ["settle_x_m", "settle_y_m", "settle_z_m"]
            for fila in rows:
                for col in ("settle_x_m", "settle_y_m", "settle_z_m"):
                    fila.setdefault(col, 0.0)
        _set_job_rows(caso, "s3_02_once", rows)
        return self.evaluate(caso, part_name=part)

    @staticmethod
    def _straight_samples(speed, stop_x, origin_probe=None):
        # Muestras cada 500 ms de una marcha recta que se para en stop_x.
        samples = []
        moment = 500.0
        while moment <= 33500.0:
            x = 4520.0 + speed * moment
            if x > stop_x:
                x = stop_x
            samples.append((moment, x, 10320.0, 4540.0 - x < 1.5))
            moment += 500.0
        return samples

    def test_r11_01_settle_straight_between_lf_passes(self):
        # La recta de Sol 1: origen 23165 entre L (23000) y F (23500).
        samples = self._straight_samples(0.0008, 4538.8)
        v = self._settle_eval(samples, 23165.0, 0.268, "r11-01")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "pass", chk)

    def test_r11_02_settle_straight_faster_variant_passes(self):
        # Otra velocidad (1,5 m/s) y otra parada: el conjunto
        # compatible es una lente de milimetros alrededor del cruce,
        # con el origen a 26 ms de F.
        samples = []
        moment = 500.0
        while moment <= 22500.0:
            x = 4520.0 + 0.0015 * moment
            if x > 4538.8:
                x = 4538.8
            samples.append((moment, x, 10320.0, 4540.0 - x < 1.5))
            moment += 500.0
        v = self._settle_eval(samples, 12474.0, 0.09, "r11-02")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "pass", chk)

    def test_r11_03_settle_dishonest_report_still_fails(self):
        # Control deshonesto: el origen declarado cae justo tras L, la
        # parada queda a 0,6 m de la posicion de asentamiento acreditada
        # (r13: las columnas nuevas, ya dentro de la bola de 1,5 m) y
        # la deriva declarada es cero; la ventana no queda a menos de
        # 0,5 m de esa posicion.
        samples = []
        moment = 500.0
        while moment <= 24500.0:
            x = 4520.0 + 0.0016 * moment
            if x > 4539.2:
                x = 4539.2
            samples.append((moment, x, 10320.0, 4540.0 - x < 1.5))
            moment += 500.0
        v = self._settle_eval(samples, 11510.0, 0.0, "r11-03",
                              asentamiento=(4538.6, 0.0, 10320.0))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)

    # -- Punto 2: movimiento terminado ----------------------------------
    def test_r11_04_stage_anchored_by_final_row_after_move(self):
        # La Negativa 1 mueve al actor 0,4 m y termina; el stage se
        # mide desde su posicion final y tiene que pasar.
        caso = self.case()
        caso.build()
        destino = 4519.6
        neg = caso.jobs["s3_06_unreachable"]
        # Reconstruccion r17: se monta la lista nueva por tramos; la
        # primera fila conserva su x y las demas pasan al destino, con
        # una gemela del cierre 1000 ms antes que acredita el reposo.
        originales = neg["rows"]
        movidas = [originales[0]]
        for fila in originales[1:]:
            copia = dict(fila)
            copia.update(x_m=destino)
            movidas.append(copia)
        cierre = movidas[-1]
        gemela = dict(cierre)
        gemela.update(tick_ms=cierre["tick_ms"] - 1000.0,
                      dtsum_ms=cierre["dtsum_ms"] - 1000.0)
        cierre_nuevo = dict(cierre)
        cierre_nuevo.update(seq_n=cierre["seq_n"] + 1.0)
        neg["rows"] = movidas[:-1] + [gemela, cierre_nuevo]
        etapa = caso.ops["s3_06_stage"]
        etapa.update(seq=neg["seq"] + 1.0 / 4.0)
        _set_scalar_num(etapa["payload"], "inf_x0_m", destino + 4.0)
        obs = caso.ops["s3_06_obs_require_threat"]
        lectura = [dict(actor_id="actor_2", real_class="eAI_SurvivorM_Mirek",
                        slot_name="Body", item_class="HikingJacket_Black",
                        x_m=destino, y_m=0.0, z_m=10320.0, health_01=1.0)]
        obs["payload"] = caso.observe(
            wardrobe=lectura,
            tick=caso.jobs["s3_06_require_threat"]["start_ms"] - 500.0)
        for fila in caso.jobs["s3_06_require_threat"]["rows"]:
            fila["x_m"] = destino
        v = self.evaluate(caso, part_name="r11-04")
        self.assertEqual(_check(v, "S3-06")["status"], "pass", _check(v, "S3-06"))

    def test_r11_05_hold_after_once_ends_and_late_pages(self):
        # Un ONCE deja al actor en 4539,2 y termina; la observacion
        # posterior (tick tras su fin) y el HOLD quieto ahi pasan,
        # aunque las paginas del ONCE se recojan al final del bridge.
        case = self.case()
        case.build()
        hold = case.jobs["s3_03_hold"]
        hold_start = hold["start_ms"]
        mover_start = hold_start - 900.0
        mover_end = hold_start - 100.0
        args = _pack_args(
            {"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
            {"reach_timeout_ms": 30000.0, "settle_window_ms": 10000.0,
             "sample_step_ms": 500.0},
            ["wp_x_m", "wp_y_m", "wp_z_m"], None,
            [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        mrows = [
            _brow(seq_n=1.0, tick_ms=mover_start + 400.0, dtsum_ms=400.0,
                  x_m=4520.0, z_m=10320.0, wp_x_m=4540.0, wp_z_m=10320.0,
                  mark_state="en_ruta"),
            _brow(seq_n=2.0, tick_ms=mover_end, dtsum_ms=800.0,
                  x_m=4539.2, z_m=10320.0, wp_x_m=4540.0, wp_z_m=10320.0,
                  mark_state="en_marca", settle_dtsum_ms=400.0,
                  settle_max_drift_m=0.0),
        ]
        mover = case.add_job("r11_mover", "act_behaviour_run", args, mrows,
                             B_NCOLS, B_SCOLS, "actor:actor_1", mover_start, mover_end)
        mover["seq"] = case.ops["s3_03_obs_hold"]["seq"] + 0.3
        seen = case._observe_at("r11_obs_after_mover", {"actor_1": (4539.2, 0.0, 10320.0)},
                                tick=mover_end + 50.0)
        case.ops["r11_obs_after_mover"]["seq"] = case.ops["s3_03_obs_hold"]["seq"] + 0.6
        self.assertLess(case.ops["r11_obs_after_mover"]["seq"], hold["seq"])
        for row in hold["rows"]:
            row["x_m"] = 4539.2
        v = self.evaluate(case, part_name="r11-05")
        self.assertEqual(_check(v, "S3-03")["status"], "pass", _check(v, "S3-03"))

    def test_r11_06_p0_moved_actor_never_passes(self):
        # Control deshonesto: un trabajo terminado mueve al actor a
        # 1,6 m de la marca y el ONCE posterior no arranca a 20 m.
        case = self.case()
        case.build()
        target = case.jobs["s3_02_once"]
        start = target["start_ms"] - 2000.0
        args = _pack_args(
            {"mode": "ONCE", "threat_case": "none", "actor_id": "actor_1"},
            {"reach_timeout_ms": 30000.0, "settle_window_ms": 10000.0,
             "sample_step_ms": 500.0},
            ["wp_x_m", "wp_y_m", "wp_z_m"], None,
            [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        mrows = [
            _brow(seq_n=1.0, tick_ms=start + 500.0, dtsum_ms=500.0,
                  x_m=4520.0, z_m=10320.0, wp_x_m=4540.0, wp_z_m=10320.0,
                  mark_state="en_ruta"),
            _brow(seq_n=2.0, tick_ms=start + 1500.0, dtsum_ms=1500.0,
                  x_m=4538.4, z_m=10320.0, wp_x_m=4540.0, wp_z_m=10320.0,
                  mark_state="en_ruta"),
        ]
        mover = case.add_job("r11_hidden", "act_behaviour_run", args, mrows,
                             B_NCOLS, B_SCOLS, "actor:actor_1", start, start + 1500.0)
        mover["seq"] = case.ops["s3_01_obs2"]["seq"] + 0.5
        stop = case.add_stop("r11_hidden_stop", "r11_hidden")
        case.ops["r11_hidden_stop"]["seq"] = case.ops["s3_01_obs2"]["seq"] + 0.7
        v = self.evaluate(case, part_name="r11-06")
        chk = _check(v, "S3-02")
        self.assertNotEqual(chk["status"], "pass", chk)
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "missing_initial_position", chk)

    # -- Punto 3: exencion post_watch -----------------------------------
    def _unread_extra(self, case, name, verb, actor, anchor_job, offset=100.0):
        if verb == "act_emote_run":
            args = _pack_args({"emote_key": "nod", "test_case": "normal", "actor_id": actor},
                              {"start_timeout_ms": 5000.0, "sample_step_ms": 250.0})
            cols, scols = E_NCOLS, E_SCOLS
        else:
            args = _pack_args(
                {"mode": "ONCE", "threat_case": "none", "actor_id": actor},
                {"reach_timeout_ms": 15000.0, "sample_step_ms": 500.0},
                ["wp_x_m", "wp_y_m", "wp_z_m"], None,
                [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
            cols, scols = B_NCOLS, B_SCOLS
        job = case.add_job(name, verb, args, [], cols, scols, f"actor:{actor}",
                           anchor_job["start_ms"] + offset, anchor_job["start_ms"] + 4000.0)
        # r13 E9: el extra queda sin paginas leidas y justo despues del
        # ancla renumerando en enteros: todo lo posterior al ancla se
        # desplaza un puesto y el extra ocupa el hueco siguiente.
        puesto = float(anchor_job["seq"])
        for spec in list(case.ops.values()) + list(case.jobs.values()):
            if spec is job:
                continue
            if float(spec.get("seq", 0)) > puesto:
                spec["seq"] = float(spec["seq"]) + 1.0
        job["page_ids"] = []
        job["seq"] = puesto + 1.0
        return job

    def test_r11_07_post_watch_decoy_on_s307(self):
        case = self.case()
        case.build()
        extra = self._unread_extra(case, "r11_extra_emote", "act_emote_run", "actor_2",
                                   case.jobs["s3_07_combat"])
        row = next(r for r in case.scenario
                   if r.get("check") == "S3-07" and r.get("kind") == "require_combat")
        row["post_watch_start_op_id"] = extra["start_id"]
        v = self.evaluate(case, part_name="r11-07")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("unknown_scenario_row", v["reasons"], v)

    def test_r11_08_post_watch_decoy_on_s306(self):
        case = self.case()
        case.build()
        extra = self._unread_extra(case, "r11_extra_once", "act_behaviour_run", "actor_2",
                                   case.jobs["s3_06_require_threat"])
        row = next(r for r in case.scenario
                   if r.get("check") == "S3-06" and r.get("kind") == "require_threat")
        row["post_watch_start_op_id"] = extra["start_id"]
        v = self.evaluate(case, part_name="r11-08")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("unknown_scenario_row", v["reasons"], v)

    # -- Punto 4: contador por (peer, inst) ------------------------------
    def _move_emotes_to_instance(self, case, names, destino, *, first_max):
        counter = float(first_max)
        for name in names:
            job = case.jobs[name]
            job["inst"] = destino
            original = [(r.get("cb_inst_id") or 0.0, r.get("max_cb_inst_at_req_n") or 0.0)
                        for r in job["rows"]]
            linked = counter + 1.0
            has_linked = any(cb > mx for cb, mx in original)
            for row, (cb, mx) in zip(job["rows"], original):
                if cb > mx:
                    row["cb_inst_id"] = linked
                row["max_cb_inst_at_req_n"] = counter
            if has_linked:
                counter = linked

    def test_r11_09_counter_split_last_four_to_other_instance(self):
        case = self.case()
        case.build()
        names = [f"s3_04_{e['emote_key']}" for e in case.fixtures["emotes"]["catalog"]]
        self._move_emotes_to_instance(case, names[4:], "s9-inst", first_max=0.0)
        v = self.evaluate(case, part_name="r11-09")
        self.assertEqual(_check(v, "S3-04")["status"], "pass", _check(v, "S3-04"))

    def test_r11_10_counter_split_middle_to_third_instance(self):
        case = self.case()
        case.build()
        names = [f"s3_04_{e['emote_key']}" for e in case.fixtures["emotes"]["catalog"]]
        self._move_emotes_to_instance(case, names[2:4], "s8-inst", first_max=0.0)
        v = self.evaluate(case, part_name="r11-10")
        self.assertEqual(_check(v, "S3-04")["status"], "pass", _check(v, "S3-04"))

    # -- Puntos 5 y 6: historia unica y S3-07 ----------------------------
    def _s307_eval(self, specs, part):
        case = self.case()
        case.build()
        job = case.jobs["s3_07_combat"]
        start = job["start_ms"]
        shared = {
            "req_seq_n": 1.0, "req_tick_ms": start + 1000.0,
            "expected_emote_id": 58.0, "expected_cmd_id": 1109.0,
            "emote_key": "nod", "infected_id": "inf_1",
            "faction_class": "eAIFactionRaiders", "actor_health": 100.0,
            "inf_health": 80.0, "actor_fighting_b": 1.0, "inf_chase_disp_m": 0.0,
        }
        rows = []
        for pos in range(len(specs)):
            spec = specs[pos]
            merged = dict(shared)
            merged.update(spec)
            merged["seq_n"] = float(pos + 1)
            merged.setdefault("combat_obs_tick_ms", merged["tick_ms"])
            rows.append(_erow(**merged))
        _set_job_rows(case, "s3_07_combat", rows)
        return self.evaluate(case, part_name=part)

    def test_r11_11_counter_rebased_in_s308_falls(self):
        # r13 E9: la historia se rebaja fijando un suelo absoluto nuevo
        # para estas peticiones (maximo 2, callback vinculado 3), no
        # desplazando fila a fila el contador que traian.
        case = self.case()
        case.build()
        for name in ("s3_cancel_before", "s3_post_before", "s3_cancel_after",
                     "s3_post_after", "s3_interrupt", "s3_never", "s3_post_never",
                     "s3_stale"):
            for row in case.jobs[name]["rows"]:
                vinculado = (row.get("cb_inst_id") or 0.0) > (row.get("max_cb_inst_at_req_n") or 0.0)
                row["max_cb_inst_at_req_n"] = 2.0
                row["cb_inst_id"] = 3.0 if vinculado else 0.0
        v = self.evaluate(case, part_name="r11-11")
        chk = _check(v, "S3-08")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "callback_counter", chk)

    def test_r11_12_s307_zero_max_old_callback_falls(self):
        case_probe = self.case()
        case_probe.build()
        start = case_probe.jobs["s3_07_combat"]["start_ms"]
        specs = [
            {"tick_ms": start + 1000.0, "emote_state": "pedido", "exp_pending_id": 58.0,
             "max_cb_inst_at_req_n": 0.0, "raw_p_canceled_b": -1.0},
            {"tick_ms": start + 1250.0, "emote_state": "cancelado", "cb_inst_id": 1.0,
             "max_cb_inst_at_req_n": 0.0, "start_tick_ms": start + 1250.0,
             "end_tick_ms": start + 1250.0, "on_finish_called_b": 1.0,
             "raw_p_canceled_b": 1.0, "observed_end_cause": "cb_canceled",
             "observed_emote_id": 58.0, "anim_cmd_id": 1109.0, "anim_state_n": 7.0,
             "exp_pending_id": 0.0},
        ]
        v = self._s307_eval(specs, "r11-12")
        chk = _check(v, "S3-07")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "callback_counter", chk)

    def test_r11_13_s307_callback_restarts_after_finish(self):
        case_probe = self.case()
        case_probe.build()
        start = case_probe.jobs["s3_07_combat"]["start_ms"]
        active = {"cb_inst_id": 19.0, "max_cb_inst_at_req_n": 18.0,
                  "start_tick_ms": start + 1250.0, "observed_emote_id": 58.0,
                  "anim_cmd_id": 1109.0, "anim_state_n": 7.0,
                  "em_is_playing_b": 1.0, "em_cb_present_b": 1.0,
                  "can_play_emote_b": 0.0, "exp_pending_id": 58.0,
                  "raw_p_canceled_b": -1.0}
        specs = [
            {"tick_ms": start + 1000.0, "emote_state": "pedido", "exp_pending_id": 58.0,
             "max_cb_inst_at_req_n": 18.0, "raw_p_canceled_b": -1.0},
            {"tick_ms": start + 1250.0, "emote_state": "cancelado",
             "cb_inst_id": 19.0, "max_cb_inst_at_req_n": 18.0,
             "start_tick_ms": start + 1250.0, "end_tick_ms": start + 1250.0,
             "on_finish_called_b": 1.0, "raw_p_canceled_b": 1.0,
             "observed_end_cause": "cb_canceled", "observed_emote_id": 58.0,
             "anim_cmd_id": 1109.0, "anim_state_n": 7.0, "exp_pending_id": 0.0},
            {"tick_ms": start + 1500.0, "emote_state": "en_curso", **active},
            {"tick_ms": start + 1750.0, "emote_state": "agotado", **active},
        ]
        v = self._s307_eval(specs, "r11-13")
        chk = _check(v, "S3-07")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "started_without_finish", chk)

    def test_r11_14_s307_second_callback_restarts_after_finish(self):
        case_probe = self.case()
        case_probe.build()
        start = case_probe.jobs["s3_07_combat"]["start_ms"]

        def finished(cb, tick, seq_state):
            return {"tick_ms": tick, "emote_state": seq_state, "cb_inst_id": float(cb),
                    "max_cb_inst_at_req_n": 18.0, "start_tick_ms": start + 1250.0,
                    "end_tick_ms": tick, "on_finish_called_b": 1.0,
                    "raw_p_canceled_b": 1.0, "observed_end_cause": "cb_canceled",
                    "observed_emote_id": 58.0, "anim_cmd_id": 1109.0,
                    "anim_state_n": 7.0, "exp_pending_id": 0.0}

        def active(cb, tick, state):
            return {"tick_ms": tick, "emote_state": state, "cb_inst_id": float(cb),
                    "max_cb_inst_at_req_n": 18.0, "start_tick_ms": start + 1250.0,
                    "observed_emote_id": 58.0, "anim_cmd_id": 1109.0,
                    "anim_state_n": 7.0, "em_is_playing_b": 1.0,
                    "em_cb_present_b": 1.0, "can_play_emote_b": 0.0,
                    "exp_pending_id": 58.0, "raw_p_canceled_b": -1.0}

        specs = [
            {"tick_ms": start + 1000.0, "emote_state": "pedido", "exp_pending_id": 58.0,
             "max_cb_inst_at_req_n": 18.0, "raw_p_canceled_b": -1.0},
            finished(19, start + 1250.0, "cancelado"),
            finished(20, start + 1500.0, "cancelado"),
            active(20, start + 1750.0, "en_curso"),
            active(20, start + 2000.0, "agotado"),
        ]
        v = self._s307_eval(specs, "r11-14")
        chk = _check(v, "S3-07")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "started_without_finish", chk)

    # -- Punto 7: sustitucion durante la vigilancia ----------------------
    def _substitute(self, case, job_name, post_name, after_post, with_scene, only_reset=False):
        # La sustitucion se acredita en el reloj del servidor: el
        # tick_ms de la respuesta es el tick de ejecucion, a mitad de
        # la ventana de la vigilancia cuando cae dentro de ella.
        principal = case.jobs[job_name]
        vigilancia = case.jobs[post_name]
        ancla = vigilancia if after_post else principal
        mitad = vigilancia["start_ms"] + (vigilancia["end_ms"] - vigilancia["start_ms"]) / 2.0
        reset_payload = case.reset_payload()
        _set_scalar_num(reset_payload, "tick_ms", mitad)
        rname = f"r11_reset_{job_name}"
        case.add_op(rname, "act_reset", _pack_args(), payload=reset_payload)
        case.ops[rname].update(seq=ancla["seq"] + 0.4, t=mitad if after_post else case.ops[rname]["t"])
        if with_scene:
            scene_payload = case.apply_payload(state="observado")
            _set_scalar_num(scene_payload, "tick_ms", mitad + 1.0)
            sname = f"r11_scene_{job_name}"
            case.add_op(sname, "act_scene_apply", case.scene_args(props=2, rows=2, seed=1),
                        payload=scene_payload)
            case.ops[sname].update(seq=ancla["seq"] + 0.6,
                                   t=mitad + 1.0 if after_post else case.ops[sname]["t"])

    def test_r11_15_substitution_during_post_watch_after(self):
        case = self.case()
        case.build()
        self._substitute(case, "s3_cancel_after", "s3_post_after", True, True)
        v = self.evaluate(case, part_name="r11-15")
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("actor_substituted", chk["detail"], chk)

    def test_r11_16_substitution_during_never_watch(self):
        case = self.case()
        case.build()
        self._substitute(case, "s3_never", "s3_post_never", True, False, only_reset=True)
        v = self.evaluate(case, part_name="r11-16")
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("actor_substituted", chk["detail"], chk)

    def test_r11_17_substitution_between_never_and_watch(self):
        case = self.case()
        case.build()
        self._substitute(case, "s3_never", "s3_post_never", False, True)
        v = self.evaluate(case, part_name="r11-17")
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("actor_substituted", chk["detail"], chk)


class S3R12Tests(S3EvidenceTestBase):
    """Ronda 12: los cuatro bloqueos de Sol sobre 9a5b74c."""

    # -- Utilidades propias ---------------------------------------------
    def _muestras_desde_hitos(self, hitos, cierre):
        muestras = []
        momento = 500.0
        while momento < cierre:
            x = hitos[-1][1]
            for indice in range(len(hitos) - 1):
                t0, x0 = hitos[indice]
                t1, x1 = hitos[indice + 1]
                if t0 <= momento <= t1:
                    x = x0 + (x1 - x0) * (momento - t0) / (t1 - t0)
                    break
            muestras.append((momento, x, 10320.0, 4540.0 - x < 1.5))
            momento += 500.0
        muestras.append((float(cierre), hitos[-1][1], 10320.0, True))
        return muestras

    def _lectura_extra(self, case, nombre, trabajo, pagina, filas, estado, total, paginas, orden):
        spec = case.jobs[trabajo]
        carga = wire.pack_payload(
            {"state": estado},
            {"rows_total_n": float(total), "pages_n": float(paginas),
             "start_tick_ms": float(spec["start_ms"]), "end_tick_ms": float(spec["end_ms"]),
             "elapsed_dtsum_ms": float(spec["end_ms"] - spec["start_ms"]),
             "onjobend_tick_ms": float(spec["end_ms"])},
            spec["ncols"], spec["scols"], filas)
        case.add_op(nombre, "job_read",
                    _pack_args({"job": spec["start_id"]}, {"page_n": float(pagina)}),
                    payload=carga)
        case.ops[nombre]["seq"] = orden
        return nombre

    def _caso_stage_movido(self, infectado_en_fixture=False):
        # Reconstruccion r17: la lista movida se compone por tramos
        # con una gemela del cierre; el stage queda tras el trabajo
        # en el puente y el infectado se coloca segun el modo pedido.
        caso = self.case()
        caso.build()
        destino = 4519.6
        neg = caso.jobs["s3_06_unreachable"]
        originales = neg["rows"]
        movidas = [originales[0]]
        for fila in originales[1:]:
            copia = dict(fila)
            copia.update(x_m=destino)
            movidas.append(copia)
        cierre = movidas[-1]
        gemela = dict(cierre)
        gemela.update(tick_ms=cierre["tick_ms"] - 1000.0,
                      dtsum_ms=cierre["dtsum_ms"] - 1000.0)
        cierre_nuevo = dict(cierre)
        cierre_nuevo.update(seq_n=cierre["seq_n"] + 1.0)
        neg["rows"] = movidas[:-1] + [gemela, cierre_nuevo]
        etapa = caso.ops["s3_06_stage"]
        etapa.update(seq=neg["seq"] + 1.0 / 4.0)
        inf_x = 4524.0 if infectado_en_fixture else destino + 4.0
        _set_scalar_num(etapa["payload"], "inf_x0_m", inf_x)
        obs = caso.ops["s3_06_obs_require_threat"]
        lectura = [dict(actor_id="actor_2", real_class="eAI_SurvivorM_Mirek",
                        slot_name="Body", item_class="HikingJacket_Black",
                        x_m=destino, y_m=0.0, z_m=10320.0, health_01=1.0)]
        obs["payload"] = caso.observe(
            wardrobe=lectura,
            tick=caso.jobs["s3_06_require_threat"]["start_ms"] - 500.0)
        for fila in caso.jobs["s3_06_require_threat"]["rows"]:
            fila["x_m"] = destino
        return caso

    def _fila_previa(self, tick, req_tick):
        return _erow(seq_n=0.0, tick_ms=tick, req_tick_ms=0.0, req_seq_n=0.0,
                     cb_inst_id=0.0, max_cb_inst_at_req_n=0.0,
                     row_kind="periodic", emote_state="pedido",
                     expected_emote_id=58.0, expected_cmd_id=1109.0,
                     combat_obs_tick_ms=tick, infected_id="inf_1",
                     faction_class="eAIFactionRaiders", actor_health=100.0,
                     inf_health=80.0, actor_fighting_b=1.0)

    def _orden_tardia(self, case, nombre, verbo, trabajo, vigilancia, t_puente, tick_servidor):
        post = case.jobs[vigilancia]
        if verbo == "act_reset":
            carga = case.reset_payload()
            argumentos = _pack_args()
        else:
            carga = case.apply_payload(state="observado")
            argumentos = case.scene_args(props=2, rows=2, seed=1)
        case.add_op(nombre, verbo, argumentos, payload=carga)
        _set_scalar_num(case.ops[nombre]["payload"], "tick_ms", float(tick_servidor))
        case.ops[nombre].update(seq=post["seq"] + 0.4, t=float(t_puente))
        return nombre

    def _asentamiento(self, muestras, origen, declarada, parte, *, marca=(4540.0, 10320.0),
                      asentamiento=None):
        # Reconstruccion r17: cada muestra se convierte en fila con
        # su alejamiento ya calculado; la fase en_marca queda fijada
        # al entrar en la bola y, desde el origen, se anaden en un
        # solo update el reloj, la deriva y el punto acreditado.
        caso = self.case()
        caso.build()
        arranque = caso.jobs["s3_02_once"]["start_ms"]
        origen = float(origen)
        filas = []
        dentro = False
        for indice, muestra in enumerate(muestras):
            dt = float(muestra[0])
            x = float(muestra[1])
            z = float(muestra[2])
            y = float(muestra[3]) if len(muestra) > 4 else 0.0
            dx = x - float(marca[0])
            dz = z - float(marca[1])
            alejamiento = (dx * dx + dz * dz) ** 0.5
            dentro = dentro or alejamiento < 1.5
            fila = _brow(seq_n=float(indice + 1), frame=float(indice + 1),
                         tick_ms=arranque + dt, dtsum_ms=dt,
                         x_m=x, y_m=y, z_m=z, wp_x_m=float(marca[0]),
                         wp_z_m=float(marca[1]), dist_mark_m=alejamiento,
                         mark_state="en_marca" if dentro else "en_ruta")
            if dt >= origen:
                extra = dict(settle_dtsum_ms=dt - origen,
                             settle_max_drift_m=float(declarada))
                if asentamiento is not None:
                    extra.update(settle_x_m=float(asentamiento[0]),
                                 settle_y_m=float(asentamiento[1]),
                                 settle_z_m=float(asentamiento[2]))
                fila.update(extra)
            filas.append(fila)
        if asentamiento is not None:
            spec = caso.jobs["s3_02_once"]
            spec["ncols"] = list(B_NCOLS) + ["settle_x_m", "settle_y_m", "settle_z_m"]
            for fila in filas:
                for col in ("settle_x_m", "settle_y_m", "settle_z_m"):
                    fila.setdefault(col, 0.0)
        _set_job_rows(caso, "s3_02_once", filas)
        return self.evaluate(caso, part_name=parte)

    # -- Punto 1: D5 ------------------------------------------------------
    def test_r12_01_settle_first_tick_inside_samples_passes(self):
        hitos = [(0.0, 4520.0), (22000.0, 4538.455), (22500.0, 4538.780),
                 (23000.0, 4539.005), (24000.0, 4539.005)]
        muestras = self._muestras_desde_hitos(hitos, 32050.0)
        v = self._asentamiento(muestras, 22050.0, 0.493652, "r12-01")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "pass", chk)

    def test_r12_02_settle_faster_than_chords_passes(self):
        muestras = []
        momento = 500.0
        while momento <= 19000.0:
            muestras.append((momento, 4520.0 + max(momento - 600.0, 0.0) / 1000.0,
                             10320.0, False))
            momento += 500.0
        muestras.append((19500.0, 4538.6, 10320.0, True))
        momento = 20000.0
        while momento < 29250.0:
            if momento <= 21000.0:
                frac = (momento - 19500.0) / 1500.0
                x, z = 4538.6 + 0.3 * frac, 10320.0 + 0.7 * frac
            else:
                x, z = 4538.9, 10320.7
            muestras.append((momento, x, z, True))
            momento += 500.0
        muestras.append((29250.0, 4538.9, 10320.7, True))
        deriva = math.hypot(4538.9 - 4538.55, 10320.7 - 10320.38)
        v = self._asentamiento(muestras, 19250.0, deriva, "r12-02")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "pass", chk)

    def test_r12_03_settle_declared_zero_but_window_spread_fails(self):
        # Control deshonesto: la sonda declara deriva cero, pero sus
        # propias filas de la ventana se reparten entre dos posiciones
        # a 0,62 m; cualquier primer tick a menos de 1,5 m de la marca
        # queda a 0,31 m o mas de una de ellas.
        muestras = []
        momento = 500.0
        while momento <= 4000.0:
            muestras.append((momento, 4520.0 + 18.4 * momento / 4000.0, 10320.0, False))
            momento += 500.0
        muestras.append((4500.0, 4538.8, 10320.0, True))
        momento = 5000.0
        while momento <= 14000.0:
            x = 4539.42 if int(momento // 500) % 2 else 4538.8
            muestras.append((momento, x, 10320.0, True))
            momento += 500.0
        muestras.append((14250.0, 4539.42, 10320.0, True))
        v = self._asentamiento(muestras, 4250.0, 0.0, "r12-03")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_max_drift_below_observed", chk)

    # -- Punto 2: pagina 0 repetida o en marcha ---------------------------
    def test_r12_04_running_page_zero_keeps_terminal_anchor(self):
        case = self._caso_stage_movido()
        neg = case.jobs["s3_06_unreachable"]
        self._lectura_extra(case, "r12_sondeo", "s3_06_unreachable", 0, [],
                            "running", len(neg["rows"]), 1, neg["seq"] + 0.15)
        v = self.evaluate(case, part_name="r12-04")
        self.assertEqual(_check(v, "S3-06")["status"], "pass", _check(v, "S3-06"))

    def test_r12_05_terminal_page_zero_read_twice_keeps_anchor(self):
        case = self._caso_stage_movido()
        neg = case.jobs["s3_06_unreachable"]
        self._lectura_extra(case, "r12_relectura", "s3_06_unreachable", 0,
                            list(neg["rows"][:4]), "done", len(neg["rows"]), 1,
                            neg["seq"] + 0.15)
        v = self.evaluate(case, part_name="r12-05")
        self.assertEqual(_check(v, "S3-06")["status"], "pass", _check(v, "S3-06"))

    def test_r12_06_moved_stage_at_fixture_point_still_fails(self):
        # Control deshonesto con el sondeo legal presente: el stage
        # declara 4,0 m pero el infectado queda a 4,4 m del actor.
        case = self._caso_stage_movido(infectado_en_fixture=True)
        neg = case.jobs["s3_06_unreachable"]
        self._lectura_extra(case, "r12_sondeo_malo", "s3_06_unreachable", 0, [],
                            "running", len(neg["rows"]), 1, neg["seq"] + 0.15)
        v = self.evaluate(case, part_name="r12-06")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "fail", chk)

    # -- Punto 3: contador por peticion acreditada ------------------------
    def test_r12_07_pre_request_sample_in_combat_gesture_passes(self):
        case = self.case()
        case.build()
        spec = case.jobs["s3_07_combat"]
        arranque = spec["start_ms"]
        filas = [self._fila_previa(arranque + 750.0, arranque + 1000.0)]
        filas.extend(spec["rows"])
        filas[1]["seq_n"] = 2.0
        _set_job_rows(case, "s3_07_combat", filas)
        v = self.evaluate(case, part_name="r12-07")
        self.assertEqual(_check(v, "S3-07")["status"], "pass", _check(v, "S3-07"))

    def test_r12_08_pre_request_sample_in_cancel_after_passes(self):
        case = self.case()
        case.build()
        spec = case.jobs["s3_cancel_after"]
        arranque = spec["start_ms"]
        filas = [self._fila_previa(arranque + 250.0, arranque + 500.0)]
        filas.extend(spec["rows"])
        _set_job_rows(case, "s3_cancel_after", filas)
        _set_scalar_num(case.ops["s3_stop_after"]["payload"], "rows_total_n", float(len(filas)))
        v = self.evaluate(case, part_name="r12-08")
        self.assertEqual(_check(v, "S3-08")["status"], "pass", _check(v, "S3-08"))
        self.assertEqual(_check(v, "S3-09")["status"], "pass", _check(v, "S3-09"))

    def test_r12_09_later_request_lower_max_still_fails(self):
        # Control global: tras la muestra previa honesta, una peticion
        # posterior acreditada rebaja su max por debajo de lo ya visto.
        case = self.case()
        case.build()
        spec = case.jobs["s3_07_combat"]
        arranque = spec["start_ms"]
        filas = [self._fila_previa(arranque + 750.0, arranque + 1000.0)]
        filas.extend(spec["rows"])
        filas[1]["seq_n"] = 2.0
        _set_job_rows(case, "s3_07_combat", filas)
        for nombre in ("s3_cancel_after", "s3_post_after"):
            for fila in case.jobs[nombre]["rows"]:
                fila["max_cb_inst_at_req_n"] = 0.0
        v = self.evaluate(case, part_name="r12-09")
        chk = _check(v, "S3-08")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "callback_counter", chk)

    # -- Punto 4: ventana de identidad en el reloj del servidor -----------
    def test_r12_10_reset_executed_after_watch_keeps_pass(self):
        case = self.case()
        case.build()
        post = case.jobs["s3_post_after"]
        mitad = (post["start_ms"] + post["end_ms"]) / 2.0
        self._orden_tardia(case, "r12_reset_tardio", "act_reset",
                           "s3_cancel_after", "s3_post_after", mitad,
                           post["end_ms"] + 20000.0)
        v = self.evaluate(case, part_name="r12-10")
        self.assertEqual(_check(v, "S3-08")["status"], "pass", _check(v, "S3-08"))
        self.assertEqual(_check(v, "S3-09")["status"], "pass", _check(v, "S3-09"))

    def test_r12_11_scene_executed_after_never_watch_keeps_pass(self):
        case = self.case()
        case.build()
        post = case.jobs["s3_post_never"]
        mitad = (post["start_ms"] + post["end_ms"]) / 2.0
        self._orden_tardia(case, "r12_escena_tardia", "act_scene_apply",
                           "s3_never", "s3_post_never", mitad,
                           post["end_ms"] + 20000.0)
        v = self.evaluate(case, part_name="r12-11")
        self.assertEqual(_check(v, "S3-09")["status"], "pass", _check(v, "S3-09"))

    def test_r12_12_reset_executed_during_watch_still_substitutes(self):
        # Control: el encolado en el puente cae fuera de la ventana,
        # pero la ejecucion en el servidor cae dentro.
        case = self.case()
        case.build()
        post = case.jobs["s3_post_after"]
        mitad = (post["start_ms"] + post["end_ms"]) / 2.0
        self._orden_tardia(case, "r12_reset_dentro", "act_reset",
                           "s3_cancel_after", "s3_post_after",
                           post["end_ms"] + 30000.0, mitad)
        v = self.evaluate(case, part_name="r12-12")
        chk = _check(v, "S3-09")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertIn("actor_substituted", chk["detail"], chk)


class S3R13Tests(S3EvidenceTestBase):
    """Ronda 13: D5 con la llegada medida, FRAME_MS y ancla en reposo."""

    # -- Utilidades propias ---------------------------------------------
    @staticmethod
    def _interp(hitos, dt):
        # Reconstruccion r17: mezcla ponderada de los extremos del
        # tramo; fuera de rango se devuelve el hito mas cercano.
        if dt <= hitos[0][0]:
            return tuple(float(hitos[0][i]) for i in (1, 2, 3))
        for indice in range(len(hitos) - 1):
            a = hitos[indice]
            b = hitos[indice + 1]
            if a[0] <= dt <= b[0]:
                tramo = float(b[0] - a[0])
                peso_b = (dt - a[0]) / tramo if tramo > 0.0 else 0.0
                peso_a = 1.0 - peso_b
                return tuple(float(a[i]) * peso_a + float(b[i]) * peso_b
                             for i in (1, 2, 3))
        return tuple(float(hitos[-1][i]) for i in (1, 2, 3))

    def _llegada(self, hitos, cierre, origen, declarada, parte, *,
                 asentamiento=None, marca=(4540.0, 10320.0)):
        # Reconstruccion r17: la rejilla de tiempos se genera de una
        # vez y cada instante se interpola, se mide y se anota con
        # las columnas de asentamiento que le correspondan.
        caso = self.case()
        caso.build()
        arranque = caso.jobs["s3_02_once"]["start_ms"]
        origen = float(origen)
        pasos = int(float(cierre) // 500.0)
        tiempos = [500.0 * k for k in range(1, pasos + 1)]
        if not tiempos or tiempos[-1] != float(cierre):
            tiempos.append(float(cierre))
        filas = []
        dentro = False
        for indice, dt in enumerate(tiempos):
            x, y, z = self._interp(hitos, dt)
            dx = x - float(marca[0])
            dz = z - float(marca[1])
            alejamiento = (dx * dx + dz * dz) ** 0.5
            dentro = dentro or alejamiento < 1.5
            fila = _brow(seq_n=float(indice + 1), frame=float(indice + 1),
                         tick_ms=arranque + dt, dtsum_ms=dt,
                         x_m=x, y_m=y, z_m=z, wp_x_m=float(marca[0]),
                         wp_z_m=float(marca[1]), dist_mark_m=alejamiento,
                         mark_state="en_marca" if dentro else "en_ruta")
            if dt >= origen:
                extra = dict(settle_dtsum_ms=dt - origen,
                             settle_max_drift_m=float(declarada))
                if asentamiento is not None:
                    extra.update(settle_x_m=float(asentamiento[0]),
                                 settle_y_m=float(asentamiento[1]),
                                 settle_z_m=float(asentamiento[2]))
                fila.update(extra)
            filas.append(fila)
        if asentamiento is not None:
            spec = caso.jobs["s3_02_once"]
            spec["ncols"] = list(B_NCOLS) + ["settle_x_m", "settle_y_m", "settle_z_m"]
            for fila in filas:
                for col in ("settle_x_m", "settle_y_m", "settle_z_m"):
                    fila.setdefault(col, 0.0)
        _set_job_rows(caso, "s3_02_once", filas)
        return self.evaluate(caso, part_name=parte)

    @staticmethod
    def _hitos_sol():
        return [(0.0, 4520.0, 0.0, 10320.0), (21500.0, 4537.7, 0.0, 10320.0),
                (22000.0, 4538.49, 0.0, 10320.0), (22050.0, 4538.57421875, 0.0, 10320.0),
                (22300.0, 4538.92, 0.0, 10320.0), (22500.0, 4539.0625, 0.0, 10320.0)]

    # -- Punto 1: S3-02 --------------------------------------------------
    def test_r13_01_sol_case_with_accredited_settle_passes(self):
        v = self._llegada(self._hitos_sol(), 32050.0, 22050.0, 0.488281, "r13-01",
                          asentamiento=(4538.57421875, 0.0, 10320.0))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "pass", chk)

    def test_r13_02_sol_case_without_new_columns_passes(self):
        v = self._llegada(self._hitos_sol(), 32050.0, 22050.0, 0.488281, "r13-02")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "pass", chk)

    def test_r13_03_measured_arrival_passes(self):
        # srv v3, viaje k=1: la y se traslada restando la de la salida
        # (339,5174) para que la y acreditada de P0 en la sana sea 0.
        hitos = [(0.0, 4520.0625, 0.0, 10319.8857),
                 (24000.0, 4538.5586, -0.1845, 10320.0068),
                 (24168.0, 4539.6836, -0.2296, 10320.0010),
                 (24268.0, 4540.3555, -0.2564, 10319.9980),
                 (24368.0, 4540.9155, -0.2789, 10320.0068),
                 (24468.0, 4541.2983, -0.2962, 10320.1914),
                 (24618.0, 4541.4067, -0.3048, 10320.5859),
                 (24768.0, 4541.2222, -0.2996, 10320.7939),
                 (24968.0, 4540.9238, -0.2878, 10320.8066),
                 (25168.0, 4540.6460, -0.2754, 10320.6865),
                 (25368.0, 4540.4038, -0.2638, 10320.5039),
                 (25568.0, 4540.1890, -0.2529, 10320.2891),
                 (25768.0, 4540.0244, -0.2443, 10320.1025),
                 (25918.0, 4539.9956, -0.2428, 10320.0703)]
        v = self._llegada(hitos, 37000.0, 27000.0, 0.0, "r13-03",
                          asentamiento=(4539.9956, -0.2428, 10320.0703))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "pass", chk)

    def test_r13_04_step_after_settle_origin_fails(self):
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                 (22500.0, 4539.0, 0.0, 10320.0),
                 (30000.0, 4539.0, 0.0, 10320.0), (30500.0, 4539.6, 0.0, 10320.0)]
        v = self._llegada(hitos, 35500.0, 25500.0, 0.0, "r13-04",
                          asentamiento=(4539.0, 0.0, 10320.0))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_drift:0.600000", chk)

    def test_r13_05_settle_position_outside_mark_fails(self):
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                 (22500.0, 4539.0, 0.0, 10320.0)]
        v = self._llegada(hitos, 35500.0, 25500.0, 0.0, "r13-05",
                          asentamiento=(4541.6, 0.0, 10320.0))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_position_outside_mark", chk)

    def test_r13_06_settle_origin_too_late_fails(self):
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22500.0, 4539.0, 0.0, 10320.0)]
        v = self._llegada(hitos, 36000.0, 26000.0, 0.0, "r13-06",
                          asentamiento=(4539.0, 0.0, 10320.0))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_origin_too_late", chk)

    def test_r13_07_zero_declared_but_window_spread_fails(self):
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                 (22500.0, 4539.0, 0.0, 10320.0), (25500.0, 4539.0, 0.0, 10320.0)]
        momento = 26000.0
        while momento <= 35500.0:
            x = 4539.62 if int(momento // 500) % 2 == 0 else 4539.0
            hitos.append((momento, x, 0.0, 10320.0))
            momento += 500.0
        v = self._llegada(hitos, 35500.0, 25500.0, 0.0, "r13-07",
                          asentamiento=(4539.31, 0.0, 10320.0))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_max_drift_below_observed", chk)

    # -- Punto 3: un frame vale hasta 300 ms ------------------------------
    def test_r13_08_core_clock_55ms_frame_passes(self):
        case = self.case(build="diag", exp_pbo_sha256="a" * 64)
        case.build()
        case.jobs["s3_02_once"]["elapsed_dtsum_ms"] = 12000.0 - 55.0
        v = self.evaluate(case, part_name="r13-08")
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r13_09_core_clock_300ms_frame_passes(self):
        case = self.case(build="diag", exp_pbo_sha256="a" * 64)
        case.build()
        case.jobs["s3_02_once"]["elapsed_dtsum_ms"] = 12000.0 - 300.0
        v = self.evaluate(case, part_name="r13-09")
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r13_10_sample_gap_555ms_after_f_passes(self):
        case = self.case()
        case.build()
        rows = case.jobs["s3_02_once"]["rows"]
        for row in rows[6:]:
            row["dtsum_ms"] += 55.0
            row["tick_ms"] += 55.0
            row["settle_dtsum_ms"] += 55.0
        v = self.evaluate(case, part_name="r13-10")
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    # -- Punto 4: ancla del stage en reposo --------------------------------
    def _stage_frenada(self, separacion, frenada, parte):
        # Reconstruccion r17: las tres posiciones de la Negativa 1 se
        # describen como datos y se materializan en un solo recorrido.
        caso = self.case()
        caso.build()
        neg = caso.jobs["s3_06_unreachable"]
        arranque = neg["start_ms"]
        fila_cierre = neg["rows"][-1]
        estado_cierre = fila_cierre.get("mark_state")
        x_lejana = 4516.0
        x_cierre = x_lejana + float(separacion)
        x_quieto = x_cierre + float(frenada)
        datos = [(500.0, 4520.0, "en_ruta"), (13500.0, x_lejana, "en_ruta"),
                 (14000.0, x_cierre, estado_cierre)]
        filas = []
        for numero, (desfase, x, estado) in enumerate(datos, start=1):
            filas.append(_brow(seq_n=float(numero), tick_ms=arranque + desfase,
                               dtsum_ms=desfase, x_m=float(x), z_m=10320.0,
                               wp_x_m=11250.0, wp_z_m=2550.0,
                               dist_mark_m=20.0, mark_state=estado))
        neg["rows"] = filas
        etapa = caso.ops["s3_06_stage"]
        etapa.update(seq=neg["seq"] + 1.0 / 4.0)
        _set_scalar_num(etapa["payload"], "inf_x0_m", x_quieto + 4.0)
        _set_scalar_num(etapa["payload"], "inf_z0_m", 10320.0)
        obs = caso.ops["s3_06_obs_require_threat"]
        lectura = [dict(actor_id="actor_2", real_class="eAI_SurvivorM_Mirek",
                        slot_name="Body", item_class="HikingJacket_Black",
                        x_m=x_quieto, y_m=0.0, z_m=10320.0, health_01=1.0)]
        obs["payload"] = caso.observe(
            wardrobe=lectura,
            tick=caso.jobs["s3_06_require_threat"]["start_ms"] - 500.0)
        for fila in caso.jobs["s3_06_require_threat"]["rows"]:
            fila["x_m"] = x_quieto
        return self.evaluate(caso, part_name=parte)

    def test_r13_11_stage_after_braking_2365_is_missing(self):
        v = self._stage_frenada(3.26, 2.365, "r13-11")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r13_12_stage_after_braking_1701_is_missing(self):
        v = self._stage_frenada(2.60, 1.701, "r13-12")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)


class S3R14Tests(S3EvidenceTestBase):
    """Ronda 14: (i) ancla por identidad, (ii) intermedias, (iii) 2e-3."""

    # -- Ayudantes propios ----------------------------------------------
    @staticmethod
    def _entre_hitos(hitos, dt):
        # Reconstruccion r17: mezcla ponderada de los extremos del
        # tramo que contiene el instante; fuera, el hito cercano.
        if dt <= hitos[0][0]:
            return tuple(float(hitos[0][i]) for i in (1, 2, 3))
        for indice in range(len(hitos) - 1):
            a = hitos[indice]
            b = hitos[indice + 1]
            if a[0] <= dt <= b[0]:
                tramo = float(b[0] - a[0])
                peso_b = (dt - a[0]) / tramo if tramo > 0.0 else 0.0
                peso_a = 1.0 - peso_b
                return tuple(float(a[i]) * peso_a + float(b[i]) * peso_b
                             for i in (1, 2, 3))
        return tuple(float(hitos[-1][i]) for i in (1, 2, 3))

    def _llegada_r14(self, hitos, cierre, origen, declarada, parte, *,
                     asentamiento=None, retoques=None, extra=None):
        # Reconstruccion r17: rejilla de tiempos generada de una vez;
        # cada fila nace con su alejamiento y su fase, y las columnas
        # de asentamiento se anaden en un solo update desde el origen.
        caso = self.case()
        caso.build()
        arranque = caso.jobs["s3_02_once"]["start_ms"]
        origen = float(origen)
        pasos = int(float(cierre) // 500.0)
        tiempos = [500.0 * k for k in range(1, pasos + 1)]
        if not tiempos or tiempos[-1] != float(cierre):
            tiempos.append(float(cierre))
        filas = []
        dentro = False
        for dt in tiempos:
            x, y, z = self._entre_hitos(hitos, dt)
            alejamiento = math.hypot(4540.0 - x, 10320.0 - z)
            dentro = dentro or alejamiento < 1.5
            fila = _brow(seq_n=0.0, frame=0.0, tick_ms=arranque + dt,
                         dtsum_ms=dt, x_m=x, y_m=y, z_m=z,
                         wp_x_m=4540.0, wp_z_m=10320.0,
                         dist_mark_m=alejamiento,
                         mark_state="en_marca" if dentro else "en_ruta")
            if dt >= origen:
                extra_cols = dict(settle_dtsum_ms=dt - origen,
                                  settle_max_drift_m=float(declarada))
                if asentamiento is not None:
                    extra_cols.update(settle_x_m=float(asentamiento[0]),
                                      settle_y_m=float(asentamiento[1]),
                                      settle_z_m=float(asentamiento[2]))
                fila.update(extra_cols)
            if retoques is not None:
                retoques(fila, dt)
            filas.append(fila)
            if extra is not None and dt < origen <= dt + 500.0:
                filas.append(extra(arranque))
        if asentamiento is not None:
            spec = caso.jobs["s3_02_once"]
            spec["ncols"] = list(B_NCOLS) + ["settle_x_m", "settle_y_m", "settle_z_m"]
            for fila in filas:
                for col in ("settle_x_m", "settle_y_m", "settle_z_m"):
                    fila.setdefault(col, 0.0)
        filas.sort(key=lambda f: f["dtsum_ms"])
        for indice, fila in enumerate(filas):
            fila["seq_n"] = float(indice + 1)
            fila["frame"] = float(indice + 1)
        _set_job_rows(caso, "s3_02_once", filas)
        return self.evaluate(caso, part_name=parte)

    def _etapa_r14(self, filas_datos, parado, parte, antes_etapa=None):
        # Reconstruccion r17: los datos (desfase, x[, z]) se recorren
        # una vez; solo la ultima fila hereda el estado de cierre y
        # el stage se coloca tras el trabajo con un update.
        caso = self.case()
        caso.build()
        neg = caso.jobs["s3_06_unreachable"]
        arranque = neg["start_ms"]
        fila_cierre = neg["rows"][-1]
        estado_cierre = fila_cierre.get("mark_state")
        filas = []
        for indice, dato in enumerate(filas_datos):
            desfase = float(dato[0])
            x = float(dato[1])
            z = float(dato[2]) if len(dato) > 2 else 10320.0
            es_cierre = indice == len(filas_datos) - 1
            filas.append(_brow(
                seq_n=float(indice + 1), tick_ms=arranque + desfase,
                dtsum_ms=desfase, x_m=x, z_m=z, wp_x_m=11250.0,
                wp_z_m=2550.0, dist_mark_m=20.0,
                mark_state=estado_cierre if es_cierre else "en_ruta"))
        neg["rows"] = filas
        if antes_etapa is not None:
            antes_etapa(caso, neg)
        etapa = caso.ops["s3_06_stage"]
        etapa.update(seq=neg["seq"] + 1.0 / 4.0)
        _set_scalar_num(etapa["payload"], "inf_x0_m", float(parado) + 4.0)
        _set_scalar_num(etapa["payload"], "inf_z0_m", 10320.0)
        obs = caso.ops["s3_06_obs_require_threat"]
        lectura = [dict(actor_id="actor_2", real_class="eAI_SurvivorM_Mirek",
                        slot_name="Body", item_class="HikingJacket_Black",
                        x_m=float(parado), y_m=0.0, z_m=10320.0,
                        health_01=1.0)]
        obs["payload"] = caso.observe(
            wardrobe=lectura,
            tick=caso.jobs["s3_06_require_threat"]["start_ms"] - 500.0)
        for fila in caso.jobs["s3_06_require_threat"]["rows"]:
            fila["x_m"] = float(parado)
        return self.evaluate(caso, part_name=parte)

    @staticmethod
    def _hitos_medida():
        return [(0.0, 4520.0625, 0.0, 10319.8857),
                (24000.0, 4538.5586, -0.1845, 10320.0068),
                (24168.0, 4539.6836, -0.2296, 10320.0010),
                (24268.0, 4540.3555, -0.2564, 10319.9980),
                (24368.0, 4540.9155, -0.2789, 10320.0068),
                (24468.0, 4541.2983, -0.2962, 10320.1914),
                (24618.0, 4541.4067, -0.3048, 10320.5859),
                (24768.0, 4541.2222, -0.2996, 10320.7939),
                (24968.0, 4540.9238, -0.2878, 10320.8066),
                (25168.0, 4540.6460, -0.2754, 10320.6865),
                (25368.0, 4540.4038, -0.2638, 10320.5039),
                (25568.0, 4540.1890, -0.2529, 10320.2891),
                (25768.0, 4540.0244, -0.2443, 10320.1025),
                (25918.0, 4539.9956, -0.2428, 10320.0703)]

    # -- (i) La lectura ancla, por identidad ------------------------------
    def test_r14_01_anchor_is_observe_after_moving_job(self):
        def extra(caso, neg):
            nombre = caso._observe_at(
                "r14_obs_tras_neg", {"actor_2": (4520.0, 0.0, 10320.0)},
                tick=float(neg["end_ms"] + 300.0))
            caso.ops["r14_obs_tras_neg"]["seq"] = neg["seq"] + 0.125
            caso.ops["r14_obs_tras_neg"]["t"] = caso.ops["s3_06_stage"]["t"] - 0.5
            return nombre
        v = self._etapa_r14(
            [(500.0, 4521.0), (13500.0, 4516.0), (14000.0, 4519.26)],
            4521.6, "r14-01", antes_etapa=extra)
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r14_02_anchor_is_final_row_at_prior_pair_point(self):
        v = self._etapa_r14(
            [(500.0, 4521.0), (13500.0, 4516.0), (14000.0, 4520.0)],
            4522.365, "r14-02")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    # -- (ii) Las lecturas intermedias -------------------------------------
    def test_r14_03_intermediate_row_of_same_job_breaks_rest(self):
        v = self._etapa_r14(
            [(500.0, 4520.5), (13500.0, 4516.0), (14000.0, 4520.5)],
            4522.865, "r14-03")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r14_04_intermediate_observe_breaks_rest(self):
        caso = self.case()
        caso.build()
        apertura = caso.jobs["s3_05_open"]
        mitad = float(apertura["end_ms"] + 550.0)
        caso._observe_at("r14_obs_intermedia", {"actor_2": (4521.0, 0.0, 10320.0)},
                         tick=mitad)
        caso.ops["r14_obs_intermedia"]["seq"] = caso.ops["s3_06_obs_previa"]["seq"] + 0.5
        caso.ops["r14_obs_intermedia"]["t"] = caso.ops["s3_06_obs_previa"]["t"] + 0.5
        v = self.evaluate(caso, part_name="r14-04")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    # -- (iii) Tolerancia de 2e-3 m -----------------------------------------
    def test_r14_05_settle_at_1501_is_missing_and_1503_fails(self):
        for x, estado, detalle in ((4538.499, "missing", "quantization_boundary"),
                                   (4538.497, "fail", "settle_position_outside_mark")):
            hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                     (22500.0, 4539.0, 0.0, 10320.0), (24000.0, 4539.0, 0.0, 10320.0),
                     (25000.0, x, 0.0, 10320.0)]
            v = self._llegada_r14(hitos, 35500.0, 25500.0, 0.0, f"r14-05-{x}",
                                  asentamiento=(x, 0.0, 10320.0))
            chk = _check(v, "S3-02")
            self.assertEqual(chk["status"], estado, chk)
            self.assertEqual(chk["detail"], detalle, chk)

    def test_r14_06_drift_0501_is_missing_and_0503_fails(self):
        for paso, estado, detalle in ((4539.501, "missing", "quantization_boundary"),
                                      (4539.503, "fail", "settle_drift:0.503000")):
            hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                     (22500.0, 4539.0, 0.0, 10320.0), (30000.0, 4539.0, 0.0, 10320.0),
                     (30500.0, paso, 0.0, 10320.0)]
            v = self._llegada_r14(hitos, 35500.0, 25500.0, 0.49, f"r14-06-{paso}",
                                  asentamiento=(4539.0, 0.0, 10320.0))
            chk = _check(v, "S3-02")
            self.assertEqual(chk["status"], estado, chk)
            self.assertEqual(chk["detail"], detalle, chk)

    def test_r14_07_stage_distance_4251_is_missing_and_4253_fails(self):
        for inf_x, estado, detalle in ((4524.251, "missing", "require_threat:quantization_boundary"),
                                       (4524.253, "fail", "require_threat:combat_stage_mismatch")):
            caso = self.case()
            caso.build()
            _set_scalar_num(caso.ops["s3_06_stage"]["payload"], "inf_x0_m", inf_x)
            v = self.evaluate(caso, part_name=f"r14-07-{inf_x}")
            chk = _check(v, "S3-06")
            self.assertEqual(chk["status"], estado, chk)
            self.assertEqual(chk["detail"], detalle, chk)

    def test_r14_08_unreachable_at_14995_is_missing_and_1497_fails(self):
        # Reconstruccion r17: el cierre se toca a traves del trabajo.
        for z, estado, detalle in ((2548.5005, "missing", "unreachable:quantization_boundary"),
                                   (2548.503, "fail", "unreachable:en_marca")):
            caso = self.case()
            caso.build()
            trabajo = caso.jobs["s3_06_unreachable"]
            cierre = trabajo["rows"][-1]
            cierre.update(x_m=11250.0, z_m=float(z))
            v = self.evaluate(caso, part_name=f"r14-08-{z}")
            chk = _check(v, "S3-06")
            self.assertEqual(chk["status"], estado, chk)
            self.assertEqual(chk["detail"], detalle, chk)

    # -- Los 18 mutantes vivos de la r13 ------------------------------------
    def test_r14m_O7_window_row_at_ts_counts(self):
        def retoque(fila, dt):
            if dt == 27000.0:
                fila["x_m"] += 0.6
        v = self._llegada_r14(self._hitos_medida(), 37000.0, 27000.0, 0.0,
                              "r14m-O7", asentamiento=(4539.9956, -0.2428, 10320.0703),
                              retoques=retoque)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_drift:0.600000", chk)

    def test_r14m_P2_incoherent_settle_columns_are_missing(self):
        def retoque(fila, dt):
            if dt >= 32000.0 and "settle_x_m" in fila:
                fila["settle_x_m"] += 0.3
        v = self._llegada_r14(self._hitos_medida(), 37000.0, 27000.0, 0.0,
                              "r14m-P2", asentamiento=(4539.9956, -0.2428, 10320.0703),
                              retoques=retoque)
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "settle_anchor_ambiguous", chk)

    def test_r14m_P3_zero_columns_do_not_accredit(self):
        def fila_extra(base):
            return _brow(seq_n=0.0, frame=0.0, tick_ms=base + 26999.5,
                         dtsum_ms=26999.5, x_m=4539.9956, y_m=-0.2428,
                         z_m=10320.0703, wp_x_m=4540.0, wp_z_m=10320.0,
                         dist_mark_m=0.1, mark_state="en_marca",
                         settle_dtsum_ms=0.0, settle_max_drift_m=0.0,
                         settle_x_m=0.0, settle_y_m=0.0, settle_z_m=0.0)
        v = self._llegada_r14(self._hitos_medida(), 37000.0, 27000.0, 0.0,
                              "r14m-P3a", asentamiento=(4539.9956, -0.2428, 10320.0703),
                              extra=fila_extra)
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

        def a_cero(fila, dt):
            if "settle_x_m" in fila:
                fila["settle_x_m"] = 0.0
                fila["settle_y_m"] = 0.0
                fila["settle_z_m"] = 0.0
        v = self._llegada_r14(self._hitos_medida(), 37000.0, 27000.0, 0.0,
                              "r14m-P3b", asentamiento=(4539.9956, -0.2428, 10320.0703),
                              retoques=a_cero)
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r14m_P4_row_at_ts_accredits_despite_later_drift(self):
        # Reconstruccion r17: el retoque se aplica con un update.
        caso = self.case()
        caso.build()
        for fila in caso.jobs["s3_02_once"]["rows"]:
            if fila["dtsum_ms"] >= 2500.0:
                fila.update(x_m=4539.8, settle_max_drift_m=3.0 / 10.0)
        v = self.evaluate(caso, part_name="r14m-P4")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_drift:0.600000", chk)

    def test_r14m_D3_settle_distance_is_3d(self):
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                 (22500.0, 4539.0, 0.0, 10320.0), (24000.0, 4539.0, 0.0, 10320.0),
                 (25000.0, 4538.55, -0.5, 10320.0)]
        v = self._llegada_r14(hitos, 35500.0, 25500.0, 0.0, "r14m-D3",
                              asentamiento=(4538.55, -0.5, 10320.0))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_position_outside_mark", chk)

    def test_r14m_D4_mark_threshold_has_no_eps(self):
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                 (22500.0, 4539.0, 0.0, 10320.0), (24000.0, 4539.0, 0.0, 10320.0),
                 (25000.0, 4538.48, 0.0, 10320.0)]
        v = self._llegada_r14(hitos, 35500.0, 25500.0, 0.0, "r14m-D4",
                              asentamiento=(4538.48, 0.0, 10320.0))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_position_outside_mark", chk)

    def test_r14m_D6_drift_threshold_has_no_eps(self):
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                 (22500.0, 4539.0, 0.0, 10320.0), (30000.0, 4539.0, 0.0, 10320.0),
                 (30500.0, 4539.52, 0.0, 10320.0)]
        v = self._llegada_r14(hitos, 35500.0, 25500.0, 0.49, "r14m-D6",
                              asentamiento=(4539.0, 0.0, 10320.0))
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_drift:0.520000", chk)

    def test_r14m_L2_ball_distance_lower_bound(self):
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                 (22500.0, 4538.55, 0.0, 10320.0), (23500.0, 4537.95, 0.0, 10320.0)]
        v = self._llegada_r14(hitos, 32250.0, 22250.0, 0.3, "r14m-L2")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_drift:0.550000", chk)

    def test_r14m_L3_diameter_lower_bound_at_half(self):
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                 (22500.0, 4538.6, 0.0, 10320.0), (23000.0, 4539.64, 0.0, 10320.0)]
        v = self._llegada_r14(hitos, 32250.0, 22250.0, 0.49, "r14m-L3")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "settle_drift:0.520000", chk)

    def test_r14m_L6_declared_contrast_keeps_eps(self):
        estado = {"n": 0}

        def alterna(fila, dt):
            if dt >= 22250.0:
                estado["n"] += 1
                fila["y_m"] = -0.02 if estado["n"] % 2 else 0.02
        hitos = [(0.0, 4520.0, 0.0, 10320.0), (22000.0, 4538.4, 0.0, 10320.0),
                 (22200.0, 4539.0, 0.0, 10320.0)]
        v = self._llegada_r14(hitos, 32250.0, 22250.0, 0.0, "r14m-L6",
                              retoques=alterna)
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r14m_F5_lf_gap_allows_one_frame(self):
        caso = self.case()
        caso.build()
        caso.jobs["s3_02_once"]["rows"][1]["dtsum_ms"] = 1445.0
        v = self.evaluate(caso, part_name="r14m-F5")
        self.assertEqual(_check(v, "S3-02")["status"], "pass", _check(v, "S3-02"))

    def test_r14m_F7_quiet_gap_allows_one_frame(self):
        caso = self.case()
        caso.build()
        filas = caso.jobs["s3_post_after"]["rows"]
        indice = len(filas) // 2
        del filas[indice]
        v = self.evaluate(caso, part_name="r14m-F7")
        self.assertEqual(_check(v, "S3-09")["status"], "pass", _check(v, "S3-09"))

    def test_r14m_R3_other_reading_needs_500ms(self):
        v = self._etapa_r14(
            [(500.0, 4521.0), (13600.0, 4518.0), (14000.0, 4518.2)],
            4519.2, "r14m-R3")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r14m_R4_exactly_500ms_is_enough(self):
        # Reconstruccion r17: la gemela de hace 500 ms se compone
        # como dict nuevo y la lista se monta por tramos.
        caso = self.case()
        caso.build()
        neg = caso.jobs["s3_06_unreachable"]
        originales = neg["rows"]
        movidas = [originales[0]]
        for fila in originales[1:]:
            copia = dict(fila)
            copia.update(x_m=4519.6)
            movidas.append(copia)
        cierre = movidas[-1]
        gemela = dict(cierre)
        gemela.update(tick_ms=cierre["tick_ms"] - 500.0,
                      dtsum_ms=cierre["dtsum_ms"] - 500.0)
        cierre_nuevo = dict(cierre)
        cierre_nuevo.update(seq_n=cierre["seq_n"] + 1.0)
        neg["rows"] = movidas[:-1] + [gemela, cierre_nuevo]
        etapa = caso.ops["s3_06_stage"]
        etapa.update(seq=neg["seq"] + 1.0 / 4.0)
        _set_scalar_num(etapa["payload"], "inf_x0_m", 4523.6)
        obs = caso.ops["s3_06_obs_require_threat"]
        lectura = [dict(actor_id="actor_2", real_class="eAI_SurvivorM_Mirek",
                        slot_name="Body", item_class="HikingJacket_Black",
                        x_m=4519.6, y_m=0.0, z_m=10320.0, health_01=1.0)]
        obs["payload"] = caso.observe(
            wardrobe=lectura,
            tick=caso.jobs["s3_06_require_threat"]["start_ms"] - 500.0)
        for fila in caso.jobs["s3_06_require_threat"]["rows"]:
            fila["x_m"] = 4519.6
        v = self.evaluate(caso, part_name="r14m-R4")
        self.assertEqual(_check(v, "S3-06")["status"], "pass", _check(v, "S3-06"))

    def test_r14m_R6_rest_tolerance_is_quarter_meter(self):
        v = self._etapa_r14(
            [(500.0, 4521.0), (13000.0, 4518.0), (14000.0, 4518.4)],
            4519.4, "r14m-R6")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r14m_R8_movement_order_between_readings(self):
        caso = self.case()
        caso.build()
        apertura = caso.jobs["s3_05_open"]
        arranque = float(apertura["end_ms"] + 50.0)
        filas = [
            _brow(seq_n=1.0, tick_ms=arranque + 100.0, dtsum_ms=100.0,
                  x_m=4518.0, z_m=10320.0, wp_x_m=4540.0, wp_z_m=10320.0,
                  mark_state="en_ruta"),
            _brow(seq_n=2.0, tick_ms=arranque + 300.0, dtsum_ms=300.0,
                  x_m=4520.0, z_m=10320.0, wp_x_m=4540.0, wp_z_m=10320.0,
                  mark_state="en_ruta"),
            _brow(seq_n=3.0, tick_ms=arranque + 600.0, dtsum_ms=600.0,
                  x_m=4522.0, z_m=10320.0, wp_x_m=4540.0, wp_z_m=10320.0,
                  mark_state="en_ruta"),
        ]
        args = _pack_args(
            {"mode": "ONCE", "threat_case": "none", "actor_id": "actor_2"},
            {"reach_timeout_ms": 15000.0, "sample_step_ms": 500.0},
            ["wp_x_m", "wp_y_m", "wp_z_m"], None,
            [{"wp_x_m": 4540.0, "wp_y_m": 0.0, "wp_z_m": 10320.0}])
        mover = caso.add_job("r14m_r8_mover", "act_behaviour_run", args, filas,
                             B_NCOLS, B_SCOLS, "actor:actor_2",
                             arranque, arranque + 700.0)
        mover["seq"] = caso.ops["s3_06_obs_previa"]["seq"] + 0.5
        _set_scalar_num(caso.ops["s3_06_stage"]["payload"], "inf_x0_m", 4526.0)
        v = self.evaluate(caso, part_name="r14m-R8")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r14m_R9_own_job_order_counts_before_it(self):
        v = self._etapa_r14([(14000.0, 4520.1)], 4522.465, "r14m-R9")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r14m_R10_only_readings_before_stage_count(self):
        v = self._etapa_r14(
            [(500.0, 4520.0), (13500.0, 4516.0), (14000.0, 4519.26)],
            4519.26, "r14m-R10")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)


class S3R15Tests(S3EvidenceTestBase):
    """Ronda 15: la Negativa 1 en mar abierto, apoyada en el tiempo."""

    def _corrida_en_mar(self, z_cierre, nombre):
        caso = self.case()
        caso.build()
        trabajo = caso.jobs["s3_06_unreachable"]
        arranque = trabajo["start_ms"]
        lectura_origen = [{"actor_id": "actor_2",
                           "real_class": "eAI_SurvivorM_Mirek",
                           "slot_name": "Body",
                           "item_class": "HikingJacket_Black",
                           "x_m": 11250.0, "y_m": 4.0, "z_m": 2950.0,
                           "health_01": 1.0}]
        caso.ops["s3_06_obs_unreachable"]["payload"] = caso.observe(
            wardrobe=lectura_origen, tick=arranque - 500.0)
        filas = []
        for paso, desfase in enumerate((500.0, 15000.0), start=1):
            z = 2950.0 + (z_cierre - 2950.0) * desfase / 15000.0
            filas.append(_brow(
                seq_n=float(paso), tick_ms=arranque + desfase,
                dtsum_ms=desfase, x_m=11250.0, y_m=0.0, z_m=z,
                wp_x_m=11250.0, wp_y_m=0.0, wp_z_m=2550.0,
                dist_mark_m=z - 2550.0,
                mark_state="no_alcanzada" if paso == 2 else "en_ruta"))
        trabajo["rows"] = filas
        return self.evaluate(caso, part_name=nombre)

    def test_r15_01_swimming_honest_run_stays_far_and_passes(self):
        v = self._corrida_en_mar(2933.71, "r15-01")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "pass", chk)
        self.assertEqual(chk["detail"], "ok", chk)

    def test_r15_02_actor_within_15m_of_sea_mark_fails(self):
        v = self._corrida_en_mar(2551.0, "r15-02")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "unreachable:en_marca", chk)


class S3R16Tests(S3EvidenceTestBase):
    """Ronda 16: la segunda lectura en reposo tras la Negativa 1."""

    def _segunda_lectura(self, caso, x, z):
        neg = caso.jobs["s3_06_unreachable"]
        final = neg["rows"][-1]
        caso._observe_at(
            "r16_lectura_reposo", {"actor_2": (float(x), 0.0, float(z))},
            tick=float(final["tick_ms"]) + 1000.0)
        caso.ops["r16_lectura_reposo"]["seq"] = neg["seq"] + 0.05
        caso.ops["r16_lectura_reposo"]["t"] = caso.ops["s3_06_stage"]["t"] - 0.25

    def _caso_c9r(self, x_despues, parte):
        caso = self.case()
        caso.build()
        etapa = caso.ops["s3_06_stage"]
        etapa["seq"] = caso.ops["s3_06_obs_require_threat"]["seq"] - 0.5
        filas_obs = [{"actor_id": "actor_2", "real_class": "eAI_SurvivorM_Mirek",
                      "slot_name": "Body", "item_class": "HikingJacket_Black",
                      "x_m": float(x_despues), "y_m": 0.0, "z_m": 10320.0,
                      "health_01": 1.0}]
        caso.ops["s3_06_obs_require_threat"]["payload"] = caso.observe(wardrobe=filas_obs)
        for fila in caso.jobs["s3_06_require_threat"]["rows"]:
            fila["x_m"] = float(x_despues)
        # Reconstruccion r17: el cierre se lee a traves del trabajo.
        trabajo = caso.jobs["s3_06_unreachable"]
        cierre = trabajo["rows"][-1]
        self._segunda_lectura(caso, cierre["x_m"], cierre["z_m"])
        return self.evaluate(caso, part_name=parte)

    def _caso_d03r(self, deshonesto, parte):
        caso = self.case()
        caso.build()
        neg = caso.jobs["s3_06_unreachable"]
        movido = (4519.3, 10320.2)
        filas_neg = neg["rows"]
        for fila in filas_neg[1:]:
            fila["x_m"], fila["z_m"] = movido
            fila["dist_mark_m"] = math.hypot(4520.0 - movido[0], 10340.0 - movido[1])
        etapa = caso.ops["s3_06_stage"]
        # Reconstruccion r17: el stage se intercala con un update.
        etapa.update(seq=neg["seq"] + 1.0 / 10.0)
        etapa["t"] = (caso.ops["s3_06_obs_unreachable"]["t"]
                      + caso.ops["s3_06_obs_require_threat"]["t"]) / 2.0
        trabajo_amenaza = caso.jobs.get("s3_06_require_threat")
        if deshonesto:
            inf_x, inf_z = 4524.0, 10320.0
        else:
            dx, dz = 4540.0 - movido[0], 10320.0 - movido[1]
            norma = math.hypot(dx, dz)
            inf_x = movido[0] + 4.0 * dx / norma
            inf_z = movido[1] + 4.0 * dz / norma
        etapa["payload"] = wire.pack_payload(
            {"infected_id": "inf_1", "faction_class": "eAIFactionRaiders"},
            {"init_dist_m": 4.0, "actor_health_init": 100.0, "inf_health_init": 80.0,
             "inf_x0_m": float(inf_x),
             "inf_z0_m": float(inf_z),
             "tick_ms": float(trabajo_amenaza["start_ms"] - 700.0), "frame": 10.0})
        filas_obs = [{"actor_id": "actor_2", "real_class": "eAI_SurvivorM_Mirek",
                      "slot_name": "Body", "item_class": "HikingJacket_Black",
                      "x_m": movido[0], "y_m": 0.0, "z_m": movido[1],
                      "health_01": 1.0}]
        caso.ops["s3_06_obs_require_threat"]["payload"] = caso.observe(
            wardrobe=filas_obs, tick=float(trabajo_amenaza["start_ms"] - 500.0))
        for indice, fila in enumerate(trabajo_amenaza["rows"]):
            fila["x_m"] = movido[0]
            fila["z_m"] = movido[1] + float(indice)
            fila["dist_mark_m"] = math.hypot(4540.0 - fila["x_m"], 10320.0 - fila["z_m"])
        self._segunda_lectura(caso, movido[0], movido[1])
        return self.evaluate(caso, part_name=parte)

    def test_r16_01_c9a_reposo_passes(self):
        v = self._caso_c9r(4520.0, "r16-01")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "pass", chk)
        self.assertEqual(chk["detail"], "ok", chk)

    def test_r16_02_c9b_reposo_passes(self):
        v = self._caso_c9r(4519.6, "r16-02")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "pass", chk)
        self.assertEqual(chk["detail"], "ok", chk)

    def test_r16_03_c9c_reposo_passes(self):
        v = self._caso_c9r(4520.3, "r16-03")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "pass", chk)
        self.assertEqual(chk["detail"], "ok", chk)

    def test_r16_04_v1r_reposo_passes(self):
        v = self._caso_d03r(False, "r16-04")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "pass", chk)
        self.assertEqual(chk["detail"], "ok", chk)

    def test_r16_05_v2r_reposo_fails_stage_mismatch(self):
        v = self._caso_d03r(True, "r16-05")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_mismatch", chk)


class S3R17Tests(S3EvidenceTestBase):
    """Ronda 17: un caso por mutante vivo de la verificacion de la r14."""

    def _escena17(self, datos, x_parado, parte):
        caso = self.case()
        caso.build()
        neg = caso.jobs["s3_06_unreachable"]
        arranque = neg["start_ms"]
        filas = []
        ultimo = len(datos) - 1
        for indice, (desfase, x) in enumerate(datos):
            estado = neg["rows"][-1]["mark_state"] if indice == ultimo else "en_ruta"
            filas.append(_brow(seq_n=float(indice + 1), tick_ms=arranque + float(desfase),
                               dtsum_ms=float(desfase), x_m=float(x), z_m=10320.0,
                               wp_x_m=11250.0, wp_z_m=2550.0, dist_mark_m=20.0,
                               mark_state=estado))
        neg["rows"] = filas
        etapa = caso.ops["s3_06_stage"]
        cuarto = 1.0 / 4.0
        etapa["seq"] = neg["seq"] + cuarto
        _set_scalar_num(etapa["payload"], "inf_x0_m", float(x_parado) + 4.0)
        _set_scalar_num(etapa["payload"], "inf_z0_m", 10320.0)
        obs = caso.ops["s3_06_obs_require_threat"]
        lectura = [{"actor_id": "actor_2", "real_class": "eAI_SurvivorM_Mirek",
                    "slot_name": "Body", "item_class": "HikingJacket_Black",
                    "x_m": float(x_parado), "y_m": 0.0, "z_m": 10320.0,
                    "health_01": 1.0}]
        obs["payload"] = caso.observe(
            wardrobe=lectura, tick=caso.jobs["s3_06_require_threat"]["start_ms"] - 500.0)
        for fila in caso.jobs["s3_06_require_threat"]["rows"]:
            fila["x_m"] = float(x_parado)
        return self.evaluate(caso, part_name=parte)

    def test_r17m_R10_lectura_posterior_al_stage_no_acredita(self):
        caso = self.case()
        caso.build()
        previa = caso.ops["s3_06_obs_previa"]["payload"]
        _set_cell(previa, "x_m", 0, 4530.0)
        ancla = caso.ops["s3_06_obs"]["payload"]
        tick_ancla = ancla["nv"][list(ancla["nk"]).index("tick_ms")]
        caso._observe_at(
            "r17_lectura_posterior", {"actor_2": (4520.0, 0.0, 10320.0)},
            tick=float(tick_ancla) - 600.0)
        caso.ops["r17_lectura_posterior"]["seq"] = caso.ops["s3_06_stage"]["seq"] + 0.5
        v = self.evaluate(caso, part_name="r17m-R10")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r17m_I2_ancla_por_identidad_y_no_solo_por_seq(self):
        v = self._escena17(
            [(500.0, 4520.5), (1500.0, 4520.5), (13500.0, 4516.0),
             (14000.0, 4520.5)],
            4522.865, "r17m-I2")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r17m_II2_intermedia_a_04_m_del_ancla_rompe_el_reposo(self):
        v = self._escena17(
            [(500.0, 4520.0), (13500.0, 4520.4), (14000.0, 4520.0)],
            4520.0, "r17m-II2")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r17m_II4_intermedia_se_mide_contra_el_ancla(self):
        v = self._escena17(
            [(500.0, 4520.0), (13500.0, 4519.9), (14000.0, 4520.2)],
            4520.2, "r17m-II4")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:combat_stage_unsettled", chk)

    def test_r17m_III3_ninguna_fila_entra_y_la_mas_cercana_queda_en_banda(self):
        caso = self.case()
        caso.build()
        filas = caso.jobs["s3_02_once"]["rows"]
        for fila in filas[1:]:
            fila["x_m"] = 4538.499
            fila["mark_state"] = "en_ruta"
        v = self.evaluate(caso, part_name="r17m-III3")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "quantization_boundary", chk)

    def test_r17m_III4_deriva_declarada_en_banda_en_la_fila_de_cierre(self):
        caso = self.case()
        caso.build()
        trabajo = caso.jobs["s3_02_once"]
        trabajo["rows"][-1].update(settle_max_drift_m=501.0 / 1000.0)
        v = self.evaluate(caso, part_name="r17m-III4")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "quantization_boundary", chk)

    def test_r17m_III7_cota_inferior_por_diametro_en_banda_en_regla_3(self):
        caso = self.case()
        caso.build()
        base = caso.jobs["s3_02_once"]["start_ms"]
        filas = []
        dt = 500.0
        numero = 0
        while dt <= 32250.0:
            numero += 1
            if dt < 22000.0:
                x = 4520.0 + (4538.4 - 4520.0) * dt / 22000.0
            elif dt == 22000.0:
                x = 4538.4
            elif numero % 2:
                x = 4539.001
            else:
                x = 4540.003
            dentro = dt >= 22500.0
            fila = _brow(seq_n=float(numero), frame=float(numero),
                         tick_ms=base + dt, dtsum_ms=dt, x_m=x, z_m=10320.0,
                         wp_x_m=4540.0, wp_z_m=10320.0,
                         dist_mark_m=abs(4540.0 - x),
                         mark_state="en_marca" if dentro else "en_ruta",
                         settle_dtsum_ms=0.0, settle_max_drift_m=0.0)
            if dentro:
                fila["settle_dtsum_ms"] = dt - 22250.0
                fila["settle_max_drift_m"] = 0.49
            filas.append(fila)
            dt += 500.0 if dt < 32000.0 else 250.0
        _set_job_rows(caso, "s3_02_once", filas)
        v = self.evaluate(caso, part_name="r17m-III7")
        chk = _check(v, "S3-02")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "quantization_boundary", chk)

    def test_r17m_III10_una_fila_del_hold_a_0501_m_de_p0(self):
        caso = self.case()
        caso.build()
        filas_hold = caso.jobs["s3_03_hold"]["rows"]
        filas_hold[1].update(x_m=4520.0 + 501.0 / 1000.0)
        v = self.evaluate(caso, part_name="r17m-III10")
        chk = _check(v, "S3-03")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "quantization_boundary", chk)

    def test_r17m_III11_max_dist_declarado_en_banda_en_el_hold(self):
        caso = self.case()
        caso.build()
        filas_hold = caso.jobs["s3_03_hold"]["rows"]
        filas_hold[-1].update(max_dist_tick_m=501.0 / 1000.0)
        v = self.evaluate(caso, part_name="r17m-III11")
        chk = _check(v, "S3-03")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "quantization_boundary", chk)

    def test_r17m_III13_distancia_inicial_del_stage_en_banda(self):
        caso = self.case()
        caso.build()
        etapa = caso.ops["s3_06_stage"]["payload"]
        _set_scalar_num(etapa, "init_dist_m", 4.251)
        _set_scalar_num(etapa, "inf_x0_m", 4524.251)
        _set_scalar_num(etapa, "inf_z0_m", 10320.0)
        v = self.evaluate(caso, part_name="r17m-III13")
        chk = _check(v, "S3-06")
        self.assertEqual(chk["status"], "missing", chk)
        self.assertEqual(chk["detail"], "require_threat:quantization_boundary", chk)


class S3R18Tests(S3EvidenceTestBase):
    """Ronda 18: filas de operador de await_operator en S8 y S9."""

    def _con_operador(self, filas, parte):
        caso = self.case()
        caso.build()
        for fila in filas:
            fila_con_tiempo = dict(fila)
            fila_con_tiempo["t_ms"] = caso._t()
            caso.scenario.append(fila_con_tiempo)
        return self.evaluate(caso, part_name=parte)

    def test_r18_a_corrida_sana_con_filas_de_operador_pasa(self):
        v = self._con_operador(
            [
                {"action": "restart_server_without_expansion",
                 "ev": "operator_done", "mode": "offline",
                 "step": "S8_restart_no_expansion"},
                {"action": "restart_server_with_expansion",
                 "ev": "operator_done", "mode": "offline",
                 "step": "S9_restore_expansion"},
            ],
            "r18-a")
        self.assertEqual(v["exit_code"], 0, v)
        self.assertEqual(v["verdict"], "PASA", v)
        for chk in v["checks"]:
            self.assertEqual(chk["status"], "pass", chk)

    def test_r18_b_operator_done_con_paso_ajeno_es_desconocida(self):
        v = self._con_operador(
            [{"action": "restart_server_without_expansion",
              "ev": "operator_done", "mode": "offline",
              "step": "S7_drop_after_validate"}],
            "r18-b")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("unknown_scenario_row", v["reasons"], v)

    def test_r18_c_operator_timeout_en_s8_deja_missing_sin_falla(self):
        v = self._con_operador(
            [{"action": "restart_server_without_expansion",
              "ev": "operator_timeout",
              "step": "S8_restart_no_expansion"}],
            "r18-c")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertNotEqual(v["exit_code"], 1, v)
        for cid in ("S3-11", "S3-12"):
            chk = _check(v, cid)
            self.assertEqual(chk["status"], "missing", chk)
            self.assertEqual(
                chk["detail"],
                "operator_timeout:S8_restart_no_expansion", chk)
        for chk in v["checks"]:
            self.assertNotEqual(chk["status"], "fail", chk)
        self.assertEqual(_check(v, "S3-00")["status"], "pass", v)

    def test_r18_d_operator_done_s9_con_claves_de_mas_es_desconocida(self):
        variantes = [
            {"action": "restart_server_with_expansion",
             "ev": "operator_done", "mode": "offline",
             "step": "S9_restore_expansion", "sobra": "x"},
            {"action": "restart_server_with_expansion",
             "check": "S3-00", "ev": "operator_done", "mode": "offline",
             "step": "S9_restore_expansion"},
        ]
        for numero, fila in enumerate(variantes):
            with self.subTest(variante=numero):
                v = self._con_operador([fila], f"r18-d{numero}")
                self.assertEqual(v["exit_code"], 2, v)
                self.assertIn("unknown_scenario_row", v["reasons"], v)


class S3R19Tests(S3EvidenceTestBase):
    """Ronda 19: dos mutantes vivos de la r18 en las filas de operador."""

    def test_r19_m18c_ev_ajeno_con_paso_de_operador_es_desconocida(self):
        caso = self.case()
        caso.build()
        fila = {"action": "restart_server_without_expansion",
                "ev": "operator_started", "mode": "offline",
                "step": "S8_restart_no_expansion"}
        fila["t_ms"] = caso._t()
        caso.scenario.append(fila)
        v = self.evaluate(caso, part_name="r19-m18c")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("unknown_scenario_row", v["reasons"], v)

    def test_r19_m18d_handshake_con_ev_es_desconocida(self):
        caso = self.case()
        caso.build()
        elegidas = [fila for fila in caso.scenario
                    if fila.get("check") == "S3-00"
                    and fila.get("kind") == "handshake"
                    and fila.get("phase") == "S0_handshake"]
        self.assertEqual(len(elegidas), 1, caso.scenario)
        elegidas[0]["ev"] = "operator_done"
        v = self.evaluate(caso, part_name="r19-m18d")
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("unknown_scenario_row", v["reasons"], v)


class S3R20Tests(S3EvidenceTestBase):
    """Ronda 20: la fila sin prendas de act_observe en el vestuario."""

    def _fila_vacia(self, caso):
        actor = caso.fixtures["actors"]["actors"][0]
        return {"actor_id": actor["actor_id"],
                "real_class": "eAI_" + actor["character"],
                "slot_name": "", "item_class": "",
                "x_m": float(actor["x_m"]), "y_m": 0.0,
                "z_m": float(actor["z_m"]), "health_01": 1.0}

    def _obs1_con(self, caso, filas):
        caso.ops["s3_01_obs1"]["payload"] = caso.observe(
            weather_frozen=1.0, world_props=2.0, world_actors=2.0,
            wardrobe=filas)

    def test_r20_g_actor_sin_prendas_solo_fila_vacia(self):
        caso = self.case()
        caso.build()
        filas = [f for f in caso.wardrobe_rows() if f["actor_id"] != "actor_1"]
        self._obs1_con(caso, filas + [self._fila_vacia(caso)])
        lectura = s3_eval._wardrobe(
            wire.unpack_payload(caso.ops["s3_01_obs1"]["payload"]))
        self.assertIsNotNone(lectura)
        pares = [par for entrada in lectura.values() for par in entrada["items"]]
        self.assertNotIn(("", ""), pares)
        self.assertEqual(lectura["actor_1"]["items"], [])
        v = self.evaluate(caso, part_name="r20-g")
        chk = _check(v, "S3-01")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "wardrobe_before_reset", chk)
        caso_sin = self.case()
        caso_sin.build()
        self._obs1_con(caso_sin, filas)
        v_sin = self.evaluate(caso_sin, part_name="r20-g-sin-fila")
        chk_sin = _check(v_sin, "S3-01")
        self.assertEqual(chk_sin["status"], chk["status"], chk_sin)
        self.assertEqual(chk_sin["detail"], chk["detail"], chk_sin)
        self.assertEqual(v_sin["verdict"], v["verdict"], v_sin)

    def test_r20_h_fila_vacia_junto_a_prendas_falla(self):
        caso = self.case()
        caso.build()
        filas = caso.wardrobe_rows() + [self._fila_vacia(caso)]
        self._obs1_con(caso, filas)
        v = self.evaluate(caso, part_name="r20-h")
        chk = _check(v, "S3-01")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "wardrobe_before_reset", chk)
        self.assertEqual(v["verdict"], "FALLA", v)
        self.assertNotEqual(v["exit_code"], 0, v)


class S3R21Tests(S3EvidenceTestBase):
    """Ronda 21: la fila vacia antes de las prendas de un actor."""

    def test_r21_h2_fila_vacia_antes_de_prendas_falla(self):
        caso = self.case()
        caso.build()
        actor = caso.fixtures["actors"]["actors"][0]
        vacia = {"actor_id": actor["actor_id"],
                 "real_class": "eAI_" + actor["character"],
                 "slot_name": "", "item_class": "",
                 "x_m": float(actor["x_m"]), "y_m": 0.0,
                 "z_m": float(actor["z_m"]), "health_01": 1.0}
        filas = caso.wardrobe_rows()
        propias = [f for f in filas if f["actor_id"] == "actor_1"]
        resto = [f for f in filas if f["actor_id"] != "actor_1"]
        self.assertEqual(len(propias), 5, propias)
        caso.ops["s3_01_obs1"]["payload"] = caso.observe(
            weather_frozen=1.0, world_props=2.0, world_actors=2.0,
            wardrobe=[vacia] + propias + resto)
        v = self.evaluate(caso, part_name="r21-h2")
        chk = _check(v, "S3-01")
        self.assertEqual(chk["status"], "fail", chk)
        self.assertEqual(chk["detail"], "wardrobe_before_reset", chk)
        self.assertEqual(v["verdict"], "FALLA", v)
        self.assertNotEqual(v["exit_code"], 0, v)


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

    def _assert_cursor_linkage(self, brows):
        # N16 enlazado: peticion, respuesta y trabajo son el mismo. Un
        # cursor_page_n tiene que caer sobre un trabajo cuya respuesta
        # aceptada trae pages_n > 1, y otro cursor del mismo trabajo
        # tiene que avanzar hasta pages_n - 1 con respuesta aceptada.
        reads = []
        pages_by_op = {}
        accepted = set()
        for ev in brows:
            if ev.get("ev") == "enq" and ev.get("verb") == "job_read":
                args = ev.get("args") or {}
                sk, sv = list(args.get("sk") or []), list(args.get("sv") or [])
                nk, nv = list(args.get("nk") or []), list(args.get("nv") or [])
                if "job" not in sk or "cursor_page_n" not in nk:
                    continue
                reads.append({"op": ev.get("op_id"), "job": sv[sk.index("job")],
                              "cursor": nv[nk.index("cursor_page_n")]})
            elif ev.get("ev") == "result" and ev.get("http") == 200:
                result = ev.get("result")
                body = result if isinstance(result, dict) else {}
                read = body.get("read") or {}
                if body.get("status") != "done" or read.get("has") != ["payload"]:
                    continue
                try:
                    payload = wire.unpack_payload(read)
                except ValueError:
                    continue
                accepted.add(ev.get("op_id"))
                pages = payload["num"].get("pages_n")
                if isinstance(pages, (int, float)):
                    pages_by_op[ev.get("op_id")] = float(pages)
        linked = False
        for first in reads:
            pages = pages_by_op.get(first["op"])
            if pages is None or pages <= 1.0 or first["op"] not in accepted:
                continue
            last_page = pages - 1.0
            for later in reads:
                if (later["job"] == first["job"] and float(later["cursor"]) == last_page
                        and later["op"] in accepted):
                    linked = True
        self.assertTrue(linked, brows[:2])

    def test_e2e_r7_16_runner_cases_real_interfaces(self):
        # r11-8 (brief:234-240 items 4 y 5; brief:58,237,238,285):
        # todo por m1_gate.main y el s3_run real, con el entorno
        # alrededor del runner (repo sintetico sucio, perfiles, PBO y
        # variables de entorno) y no en su lugar. Hoy falla por el
        # esqueleto en la primera llamada al gate.
        import os
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            # Item 4, entorno: un repo sintetico con las fuentes del
            # nucleo y del adaptador modificadas sin commitear; los
            # sellos siguen saliendo del commit, no del arbol sucio.
            sroot, shead, sc_core, sc_exp = _make_repo(str(tmp))
            sdev = sroot / "DayZSandbox_dev" / "qa" / "probe"
            (sdev / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_W_Actor.c").write_bytes(
                b"class DSBX_QA_W_Actor {};\n// modificado sin commitear\n")
            (sdev / "DayZSandbox_QA_Expansion" / "scripts" / "4_World" / "DSBX_QA_Exp_Backend.c").write_bytes(
                b"class DSBX_QA_Exp_Backend {};\n// modificado sin commitear\n")
            self.assertEqual(
                f03_common.compute_probe_stamp_at_commit(shead, repo_root=sroot), sc_core)
            self.assertEqual(
                s3_eval.compute_exp_stamp_at_commit(shead, repo_root=sroot), sc_exp)
            prof = tmp / "prof"
            prof.mkdir()
            core_pbo = tmp / "core.pbo"
            core_pbo.write_bytes(b"PBO")
            exp_pbo = tmp / "exp.pbo"
            exp_pbo.write_bytes(b"EXPBO")
            old = os.environ.pop("DSBX_QA_EXP_PBO", None)
            try:
                # Item 4: gate offline --part all alrededor del runner.
                ev_off = tmp / "ev-offline"
                rc = m1_gate.main(["spike", "S3", "--both", "--build", "offline",
                                   "--part", "all", "--evidence", str(ev_off)])
                self.assertEqual(rc, 0, ev_off)
                parts = self._parts(ev_off)
                self.assertIn("run", [p.name for p in parts], parts)
                run_part = next(p for p in parts if p.name == "run")
                manifest = gate_core.read_json(run_part / "manifest.json")
                head_now = _git(REPO_TOP, "rev-parse", "HEAD").stdout.strip()
                self.assertEqual((manifest.get("identity") or {}).get("git_head"), head_now)
                self.assertEqual(
                    (manifest.get("identity") or {}).get("probe_stamp"),
                    f03_common.compute_probe_stamp_at_commit(head_now, repo_root=REPO_TOP))
                # N16: cursor enlazado a su trabajo y a su respuesta.
                brows = f03_common.read_jsonl(run_part / "samples" / "bridge.jsonl")
                self._assert_cursor_linkage(brows)
            finally:
                if old is None:
                    os.environ.pop("DSBX_QA_EXP_PBO", None)
                else:
                    os.environ["DSBX_QA_EXP_PBO"] = old

    def _r20_montaje(self, tmp):
        _make_repo(str(tmp))
        prof = tmp / "prof"
        prof.mkdir()
        core_pbo = tmp / "core.pbo"
        core_pbo.write_bytes(b"PBO")
        exp_pbo = tmp / "exp.pbo"
        exp_pbo.write_bytes(b"EXPBO")
        return prof, core_pbo, exp_pbo

    def _r20_diag(self, evidence, pbo, prof, part="run"):
        return m1_gate.main(["spike", "S3", "--both", "--build", "diag",
                             "--part", part, "--evidence", str(evidence),
                             "--pbo", str(pbo),
                             "--server-profile", str(prof),
                             "--client-profile", str(prof)])

    def _r20_exige_artifact_unverified(self, evidence, rc):
        self.assertEqual(rc, 2, evidence)
        verdict = gate_core.read_json(Path(evidence) / "verdict.json")
        self.assertIn("artifact_unverified", verdict.get("reasons") or [], verdict)

    def _r20_restaura_exp(self, old):
        import os
        if old is None:
            os.environ.pop("DSBX_QA_EXP_PBO", None)
        else:
            os.environ["DSBX_QA_EXP_PBO"] = old

    def test_e2e_r20_a_sin_exp_pbo_ni_ruta_hermana(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            prof, core_pbo, _exp_pbo = self._r20_montaje(tmp)
            old = os.environ.pop("DSBX_QA_EXP_PBO", None)
            try:
                ev = tmp / "ev-diag-r20-a"
                rc = self._r20_diag(ev, core_pbo, prof)
                self._r20_exige_artifact_unverified(ev, rc)
            finally:
                self._r20_restaura_exp(old)

    def test_e2e_r20_b_exp_pbo_que_no_existe(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            prof, core_pbo, _exp_pbo = self._r20_montaje(tmp)
            old = os.environ.pop("DSBX_QA_EXP_PBO", None)
            try:
                os.environ["DSBX_QA_EXP_PBO"] = str(tmp / "no-existe.pbo")
                ev = tmp / "ev-diag-r20-b"
                rc = self._r20_diag(ev, core_pbo, prof)
                self._r20_exige_artifact_unverified(ev, rc)
            finally:
                self._r20_restaura_exp(old)

    def test_e2e_r20_c_exp_pbo_igual_a_pbo(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            prof, core_pbo, _exp_pbo = self._r20_montaje(tmp)
            old = os.environ.pop("DSBX_QA_EXP_PBO", None)
            try:
                os.environ["DSBX_QA_EXP_PBO"] = str(core_pbo)
                ev = tmp / "ev-diag-r20-c"
                rc = self._r20_diag(ev, core_pbo, prof)
                self._r20_exige_artifact_unverified(ev, rc)
            finally:
                self._r20_restaura_exp(old)

    def _r20_exige_exp_sha(self, evidence, exp_file):
        import hashlib
        esperado = hashlib.sha256(Path(exp_file).read_bytes()).hexdigest()
        parts = self._parts(Path(evidence))
        self.assertTrue(parts, evidence)
        for part in parts:
            manifest = gate_core.read_json(part / "manifest.json")
            params = (manifest.get("identity") or {}).get("params") or {}
            self.assertEqual(params.get("exp_pbo_sha256"), esperado, manifest)
        verdict_path = Path(evidence) / "verdict.json"
        if verdict_path.is_file():
            verdict = gate_core.read_json(verdict_path)
            self.assertNotIn("artifact_unverified",
                             verdict.get("reasons") or [], verdict)

    def test_e2e_r20_d_exp_pbo_valido_y_ruta_hermana(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            prof, core_pbo, exp_pbo = self._r20_montaje(tmp)
            old = os.environ.pop("DSBX_QA_EXP_PBO", None)
            try:
                os.environ["DSBX_QA_EXP_PBO"] = str(exp_pbo)
                ev = tmp / "ev-diag-r20-d"
                self._r20_diag(ev, core_pbo, prof)
                self._r20_exige_exp_sha(ev, exp_pbo)
                os.environ.pop("DSBX_QA_EXP_PBO", None)
                pkgs = tmp / "pkgs"
                core2 = pkgs / "@DayZSandbox_QA" / "Addons" / "DayZSandbox_QA.pbo"
                hermana = (pkgs / "@DayZSandbox_QA_Expansion" / "Addons"
                           / "DayZSandbox_QA_Expansion.pbo")
                hermana.parent.mkdir(parents=True)
                core2.parent.mkdir(parents=True)
                core2.write_bytes(b"PBO2")
                hermana.write_bytes(b"EXPBO2")
                ev_hermana = tmp / "ev-diag-r20-d-hermana"
                self._r20_diag(ev_hermana, core2, prof)
                self._r20_exige_exp_sha(ev_hermana, hermana)
            finally:
                self._r20_restaura_exp(old)

    def test_e2e_r20_e_mixed_parts_por_exp_pbo_sha256(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            prof, core_pbo, exp_pbo = self._r20_montaje(tmp)
            old = os.environ.pop("DSBX_QA_EXP_PBO", None)
            try:
                os.environ["DSBX_QA_EXP_PBO"] = str(exp_pbo)
                ev = tmp / "ev-diag-r20-e"
                self._r20_diag(ev, core_pbo, prof, part="all")
                mut_part = "mut-" + next(iter(s3_mutants.EXPECTED_MUTANTS))
                exp_pbo.write_bytes(b"EXPBO-CHANGED")
                parte_previa = ev / mut_part
                if parte_previa.is_dir():
                    shutil.rmtree(parte_previa)
                self._r20_diag(ev, core_pbo, prof, part=mut_part)
                agg = f03_common.aggregate_spike(ev, "S3")
                self.assertEqual(agg["exit_code"], 2, agg)
                self.assertIn("mixed_parts", agg["reasons"], agg)
                self.assertFalse(
                    [r for r in agg["reasons"] if r.startswith("missing_part:")], agg)
            finally:
                self._r20_restaura_exp(old)

    def test_e2e_r20_f_mixed_parts_por_exp_probe_stamp(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            prof, core_pbo, exp_pbo = self._r20_montaje(tmp)
            old = os.environ.pop("DSBX_QA_EXP_PBO", None)
            try:
                os.environ["DSBX_QA_EXP_PBO"] = str(exp_pbo)
                ev = tmp / "ev-diag-r20-f"
                self._r20_diag(ev, core_pbo, prof, part="all")
                parts = self._parts(ev)
                self.assertTrue(parts, ev)
                objetivo = next((p for p in parts if p.name == "run"), parts[0])
                man_path = objetivo / "manifest.json"
                man = gate_core.read_json(man_path)
                params = dict((man.get("identity") or {}).get("params") or {})
                self.assertIn("exp_probe_stamp", params, man)
                params["exp_probe_stamp"] = (
                    "1" * 16 if params["exp_probe_stamp"] == "0" * 16 else "0" * 16)
                man["identity"]["params"] = params
                gate_core.write_json(man_path, man)
                agg = f03_common.aggregate_spike(ev, "S3")
                self.assertEqual(agg["exit_code"], 2, agg)
                self.assertIn("mixed_parts", agg["reasons"], agg)
                self.assertFalse(
                    [r for r in agg["reasons"] if r.startswith("missing_part:")], agg)
            finally:
                self._r20_restaura_exp(old)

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


class S3Fix19DormantE2ETests(unittest.TestCase):
    """fix19 C: runner offline S0,S1,S4,S5 rojo sin wakeup y verde con wakeup."""

    EXP = (QA_DIR / "probe" / "DayZSandbox_QA_Expansion" / "scripts" / "4_World"
           / "DSBX_QA_Exp_Backend.c")

    def _run_mini(self, tmp, *, exp_backend=None, dormant_ms=None):
        evidence = Path(tmp) / "evidence"
        env = {"DSBX_QA_FASES": "S0,S1,S4,S5"}
        if exp_backend is not None:
            env["DSBX_QA_EXP_BACKEND"] = str(exp_backend)
        if dormant_ms is not None:
            env["DSBX_QA_DORMANT_MS"] = str(dormant_ms)
        argv = ["spike", "S3", "--both", "--build", "offline", "--part", "run",
                "--evidence", str(evidence)]
        with mock.patch.dict(os.environ, env, clear=False):
            rc = m1_gate.main(argv)
        return rc, gate_core.read_json(evidence / "verdict.json"), evidence

    def _checks(self, verdict):
        return {c["id"]: c for c in verdict.get("checks", [])}

    def _scenario(self, evidence):
        return f03_common.read_jsonl(evidence / "run" / "samples" / "scenario.jsonl")

    def _cb_max(self, evidence, page_ids):
        wanted = set(page_ids)
        vals = []
        rows = f03_common.read_jsonl(evidence / "run" / "samples" / "bridge.jsonl")
        for ev in rows:
            if ev.get("ev") != "result" or ev.get("op_id") not in wanted:
                continue
            read = ((ev.get("result") or {}).get("read") or {})
            ncol = read.get("ncol") or []
            ncell = read.get("ncell") or []
            width = len(ncol)
            if not width:
                continue
            for i in range(int(read.get("rows") or 0)):
                row = dict(zip(ncol, ncell[i * width:(i + 1) * width]))
                if row.get("cb_inst_id") is not None:
                    vals.append(float(row["cb_inst_id"]))
        return max(vals) if vals else 0.0

    def _no_wake_source(self, tmp):
        text = self.EXP.read_text(encoding="utf-8")
        out = "\n".join(line for line in text.splitlines()
                        if "ai.DsbxWakeActor(" not in line) + "\n"
        path = Path(tmp) / "DSBX_QA_Exp_Backend_no_wake.c"
        path.write_text(out, encoding="utf-8")
        return path

    def test_e2e_mini_without_wakeup_reproduces_nod_never_started_and_stop_no_enq(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, verdict, evidence = self._run_mini(
                tmp, exp_backend=self._no_wake_source(tmp), dormant_ms=0)
            self.assertEqual(rc, 1, verdict)
            self.assertEqual(verdict["verdict"], "FALLA", verdict)
            checks = self._checks(verdict)
            self.assertEqual(checks["S3-04"]["status"], "fail", checks["S3-04"])
            self.assertEqual(checks["S3-04"]["detail"], "nod:never_started", checks["S3-04"])
            for cid in ("S3-08", "S3-09"):
                self.assertEqual(checks[cid]["status"], "missing", checks[cid])
                self.assertEqual(checks[cid]["detail"], "cancel_after_start:stop_no_enq",
                                 checks[cid])
            cancel = [r for r in self._scenario(evidence)
                      if r.get("kind") == "cancel_after_start"]
            self.assertTrue(cancel, "sin filas cancel_after_start")
            for row in cancel:
                self.assertNotIn("stop_op_id", row, row)

    def test_e2e_mini_with_wakeup_passes_and_cancel_after_start_enqueues_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, verdict, evidence = self._run_mini(
                tmp, exp_backend=self.EXP, dormant_ms=550)
            self.assertEqual(rc, 2, verdict)  # fases omitidas -> INCONCLUSO, no FALLA
            self.assertEqual(verdict["verdict"], "INCONCLUSO", verdict)
            checks = self._checks(verdict)
            for cid in ("S3-04", "S3-07", "S3-08", "S3-09"):
                self.assertEqual(checks[cid]["status"], "pass", checks[cid])
            scenario = self._scenario(evidence)
            nod = [r for r in scenario
                   if r.get("check") == "S3-04" and r.get("emote_key") == "nod"]
            self.assertTrue(nod, "sin fila nod de S3-04")
            self.assertGreater(self._cb_max(evidence, nod[0]["page_op_ids"]), 0.0, nod[0])
            cancel = [r for r in scenario if r.get("kind") == "cancel_after_start"]
            self.assertTrue(cancel, "sin filas cancel_after_start")
            for row in cancel:
                self.assertIn("stop_op_id", row, row)


if __name__ == "__main__":
    unittest.main()
