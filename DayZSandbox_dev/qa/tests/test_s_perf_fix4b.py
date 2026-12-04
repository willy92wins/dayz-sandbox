"""Tests offline for spike S-perf evaluator (qa/s_perf_eval.py).

Covers:
- PRF-01..PRF-06 checks on synthetic evidence per s_perf_eval.py schema
- E9 anti-fabrication negatives (all must FAIL or INCONCLUSO, never PASS)
- 14 mutants from EXPECTED_MUTANTS with must_fail_checks in "fail", never "missing"
- §8.1 offline tests: k* derivation, N5 8 subcases, N6, geometry, modset equality
- test_sol1_NN_* regressions of Sol's round-1 findings (14 BLOQ + 2 MEN; BLOQ 3 is pending the common e2e witness)
- test_e2e_* tests that fail now (skeleton implementation)

Run: python -m unittest discover -s qa/tests -t qa -p test_s_perf_offline.py
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import math
import os
import re
import secrets
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import subprocess as _subprocess

import f03_common
import gate_core
import s_perf_eval
import s_perf_mutants
import wire

# The real Popen, captured ONCE at import (Claude MEN 9): a wrapper a runner
# installed in a previous session is never mistaken for the real launch.
_REAL_POPEN = _subprocess.Popen

PASA, FALLA, INCONCLUSO = 0, 1, 2  # codigos de gate_core.verdict_name
from tests import e2e_witness
from tests.synth import _write_jsonl


QA_DIR = Path(__file__).resolve().parents[1]
DEV_ROOT = QA_DIR.parent
FIXTURE_PATH = QA_DIR / "fixtures" / "s_perf_modset.json"

# --- Constants from evaluator and brief ---
STEP_SPEC = s_perf_eval.STEP_SPEC
STEP_ORDER = s_perf_eval.STEP_ORDER
WINDOW_NCOL = s_perf_eval.WINDOW_NCOL
SNAP_NCOL = s_perf_eval.SNAP_NCOL
PERF_VERBS = s_perf_eval.PERF_VERBS
EXPECTED_WINDOW_ROWS = s_perf_eval.EXPECTED_WINDOW_ROWS
WARMUP_MIN_MS = s_perf_eval.WARMUP_MIN_MS
WINDOW_MIN_MS = s_perf_eval.WINDOW_MIN_MS
WINDOW_MAX_MS = s_perf_eval.WINDOW_MAX_MS
SAMPLE_STEP_MS = s_perf_eval.SAMPLE_STEP_MS
SAMPLE_DT_MIN_MS = s_perf_eval.SAMPLE_DT_MIN_MS
SAMPLE_DT_MAX_MS = s_perf_eval.SAMPLE_DT_MAX_MS
FPS_REL_TOL = s_perf_eval.FPS_REL_TOL
DTSUM_DRIFT_TOL = s_perf_eval.DTSUM_DRIFT_TOL
HARNESS_DRIFT_TOL = s_perf_eval.HARNESS_DRIFT_TOL
FLOOR_FPS = s_perf_eval.FLOOR_FPS
ROAM_MIN_STEP_M = s_perf_eval.ROAM_MIN_STEP_M
CREATURES_MIN_STEP_M = s_perf_eval.CREATURES_MIN_STEP_M
ROAM_QUARTER_MIN_M = s_perf_eval.ROAM_QUARTER_MIN_M
ROAM_TOTAL_MIN_M = s_perf_eval.ROAM_TOTAL_MIN_M
ROAM_SUBSTEP_MIN_M = s_perf_eval.ROAM_SUBSTEP_MIN_M
ROAM_MIN_WP_LEGS = s_perf_eval.ROAM_MIN_WP_LEGS
CREATURES_QUARTER_MIN_M = s_perf_eval.CREATURES_QUARTER_MIN_M
CREATURES_TOTAL_MIN_M = s_perf_eval.CREATURES_TOTAL_MIN_M
EMOTE_QUARTER_MIN_COMPLETIONS = s_perf_eval.EMOTE_QUARTER_MIN_COMPLETIONS
EMOTE_TOTAL_MIN_COMPLETIONS = s_perf_eval.EMOTE_TOTAL_MIN_COMPLETIONS
EXPECTED_SNAP_CHECKPOINTS = s_perf_eval.EXPECTED_SNAP_CHECKPOINTS
N5_REQUIRED_REASONS = s_perf_eval.N5_REQUIRED_REASONS
SPAWN_FLAGS_OBJ = s_perf_eval.SPAWN_FLAGS_OBJ
SPAWN_FLAGS_AI = s_perf_eval.SPAWN_FLAGS_AI
FORBIDDEN_SPAWN_FLAG = s_perf_eval.FORBIDDEN_SPAWN_FLAG
EMOTE_CB_CMD_CLAP = s_perf_eval.EMOTE_CB_CMD_CLAP
CENTER_POS = s_perf_eval.CENTER_POS
DIRECTOR_POS = s_perf_eval.DIRECTOR_POS
CLEAR_RADIUS_M = s_perf_eval.CLEAR_RADIUS_M
MAX_DIRECTOR_DIST_M = s_perf_eval.MAX_DIRECTOR_DIST_M
MIN_GROUP_SEP_M = s_perf_eval.MIN_GROUP_SEP_M
CREATURE_SWAY_RADIUS_M = s_perf_eval.CREATURE_SWAY_RADIUS_M
ROAM_SQUARE_RADIUS_M = s_perf_eval.ROAM_SQUARE_RADIUS_M

# Load canonical fixture
with FIXTURE_PATH.open("r", encoding="utf-8") as f:
    CANONICAL_FIXTURE = json.load(f)

CANONICAL_WORLD = CANONICAL_FIXTURE["world"]
CANONICAL_ADDONS_CSV = CANONICAL_FIXTURE["loaded_addons_csv"]
CANONICAL_PATCHES_N = CANONICAL_FIXTURE["patches_n"]
CANONICAL_MODSET_SIG = CANONICAL_FIXTURE["modset_sig"]
REQUIRED_CLASSES = CANONICAL_FIXTURE["required_classes"]


# ==============================================================================
# Evidence Constructors (synthetic bridge.jsonl, samples, etc.)
# ==============================================================================

H_OFFSET_MS = 7000.0


def _now() -> float:
    return 1000.0


def _op_id() -> str:
    return f"{secrets.token_hex(8)}-{secrets.randbits(16)}"


def _pack_payload(
    scalars_str: dict | None = None,
    scalars_num: dict | None = None,
    num_cols: list | None = None,
    str_cols: list | None = None,
    row_dicts: list | None = None,
) -> dict:
    # No column inference (r6 point 10): an undeclared row key is a
    # schema defect the strict packer must keep visible; harnesses that
    # repack a read pass its original columns explicitly.
    return wire.pack_payload(
        scalars_str=scalars_str,
        scalars_num=scalars_num,
        num_cols=num_cols,
        str_cols=str_cols,
        row_dicts=row_dicts,
    )


def _unpacked_payload(
    str_vals: dict | None = None,
    num_vals: dict | None = None,
    rows: list | None = None,
    ncol: list | None = None,
    scol: list | None = None,
) -> dict:
    return {
        "str": str_vals or {},
        "num": num_vals or {},
        "ncol": ncol or [],
        "scol": scol or [],
        "rows": rows or [],
    }


def _bridge_record(
    verb: str,
    peer: str = "server",
    status: str = "done",
    reason: str = "",
    op_id: str | None = None,
    issued_ms: float | None = None,
    ack_ms: float | None = None,
    read_ms: float | None = None,
    req_payload: dict | None = None,
    res_payload: dict | None = None,
    ack_payload: dict | None = None,
    tick_hint: float | None = None,
    **extra,
) -> dict:
    oid = op_id or _op_id()
    t_explicit = issued_ms is not None or ack_ms is not None or read_ms is not None
    now = _now()
    i_ms = issued_ms or now
    a_ms = ack_ms or now + 1.0
    r_ms = read_ms or now + 2.0
    ack = ack_payload or {"status": "ok" if status == "done" else "rejected", "reason": reason}
    read_env = {
        "status": status,
        "reason": reason,
        "has": ["payload"] if status == "done" else [],
    }
    if res_payload:
        read_env.update(res_payload)
    return {
        "op_id": oid,
        "verb": verb,
        "peer": peer,
        "target_inst": peer,
        "issued_ms": i_ms,
        "ack_ms": a_ms,
        "read_ms": r_ms,
        "ack": ack,
        "read": read_env,
        "args": req_payload or {},
        "payload_req": req_payload or {},
        "payload_res": res_payload or {},
        "tick_hint": tick_hint,
        "t_explicit": t_explicit,
        **extra,
    }


def _preflight_done(
    *,
    op_id: str | None = None,
    world_name: str = CANONICAL_WORLD,
    loaded_addons_csv: str = CANONICAL_ADDONS_CSV,
    modset_sig: str = CANONICAL_MODSET_SIG,
    is_server_b: int = 1,
    players_n: int = 1,
    cfg_patches_total_n: int = CANONICAL_PATCHES_N,
    center_y_m: float = 300.0,
    director_x_m: float = DIRECTOR_POS[0],
    director_z_m: float = DIRECTOR_POS[2],
    director_orig_allow_damage_b: int = 1,
    director_allow_damage_b: int = 0,
    overcast: float = 0.0,
    rain: float = 0.0,
    fog: float = 0.0,
    census_dynamic_n: int = 0,
    census_foreign_n: int = 0,
    tick_ms: float = 1000.0,
    frame: int = 100,
    avg_fps_now: float = 58.0,
    req_expected_world: str = CANONICAL_WORLD,
    req_expected_modset_sig: str = CANONICAL_MODSET_SIG,
    req_required_classes_csv: str = CANONICAL_FIXTURE["required_classes_csv"],
    req_center_x_m: float = CENTER_POS[0],
    req_center_z_m: float = CENTER_POS[2],
    req_clear_radius_m: float = CLEAR_RADIUS_M,
    req_fix_weather_b: int = 1,
    issued_ms: float | None = None,
    ack_ms: float | None = None,
    read_ms: float | None = None,
) -> dict:
    req = _pack_payload(
        scalars_str={
            "expected_world": req_expected_world,
            "required_classes_csv": req_required_classes_csv,
            "expected_modset_sig": req_expected_modset_sig,
        },
        scalars_num={
            "center_x_m": req_center_x_m,
            "center_z_m": req_center_z_m,
            "clear_radius_m": req_clear_radius_m,
            "fix_weather_b": req_fix_weather_b,
        },
    )
    res = _pack_payload(
        scalars_str={
            "world_name": world_name,
            "loaded_addons_csv": loaded_addons_csv,
            "modset_sig": modset_sig,
        },
        scalars_num={
            "is_server_b": is_server_b,
            "players_n": players_n,
            "cfg_patches_total_n": cfg_patches_total_n,
            "center_y_m": center_y_m,
            "director_x_m": director_x_m,
            "director_z_m": director_z_m,
            "director_orig_allow_damage_b": director_orig_allow_damage_b,
            "director_allow_damage_b": director_allow_damage_b,
            "overcast": overcast,
            "rain": rain,
            "fog": fog,
            "census_dynamic_n": census_dynamic_n,
            "census_foreign_n": census_foreign_n,
            "tick_ms": tick_ms,
            "frame": frame,
            "avg_fps_now": avg_fps_now,
        },
    )
    return _bridge_record(
        verb="perf_preflight",
        peer="server",
        status="done",
        reason="",
        op_id=op_id,
        req_payload=req,
        res_payload=res,
        issued_ms=issued_ms,
        ack_ms=ack_ms,
        read_ms=read_ms,
        tick_hint=tick_ms,
    )


def _preflight_rejected(
    *,
    op_id: str | None = None,
    reason: str = "modset_mismatch",
    req_expected_modset_sig: str = CANONICAL_MODSET_SIG,
) -> dict:
    req = _pack_payload(
        scalars_str={
            "expected_world": CANONICAL_WORLD,
            "required_classes_csv": CANONICAL_FIXTURE["required_classes_csv"],
            "expected_modset_sig": req_expected_modset_sig,
        },
        scalars_num={
            "center_x_m": CENTER_POS[0],
            "center_z_m": CENTER_POS[2],
            "clear_radius_m": CLEAR_RADIUS_M,
            "fix_weather_b": 1,
        },
    )
    res = _unpacked_payload()
    return _bridge_record(
        verb="perf_preflight",
        peer="server",
        status="rejected",
        reason=reason,
        op_id=op_id,
        req_payload=req,
        res_payload=res,
    )


def _step_apply_done(
    step_id: str,
    *,
    op_id: str | None = None,
    modset_sig: str = CANONICAL_MODSET_SIG,
    cleanup_status: str = "clean",
    requested_counts: dict | None = None,
    alive_counts: dict | None = None,
    director_orig_allow_damage_b: int = 1,
    director_allow_damage_b: int = 0,
    apply_cost_ms: float = 5.0,
    tick_ms: float = 2000.0,
    frame: int = 200,
    skipped_foreign_containers_n: int = 0,
    preserved_ancestors_n: int = 0,
) -> dict:
    spec = STEP_SPEC.get(step_id, STEP_SPEC["fixture"])
    req_counts = requested_counts or {
        "objects_n": spec["objects_n"],
        "infected_n": spec["infected_n"],
        "animals_n": spec["animals_n"],
        "actors_n": spec["actors_n"],
        "wardrobe_per_actor_n": spec["wardrobe_per_actor_n"],
    }
    alive = alive_counts or {
        "objects_alive_n": spec["objects_n"],
        "infected_alive_n": spec["infected_n"],
        "animals_alive_n": spec["animals_n"],
        "actors_alive_n": spec["actors_n"],
        "roots_alive_n": spec["roots_n"],
        "children_alive_n": spec["children_n"],
        "entities_alive_n": spec["entities_n"],
    }
    req = _pack_payload(
        scalars_str={"step_id": step_id},
        scalars_num={
            **req_counts,
            "center_x_m": CENTER_POS[0],
            "center_z_m": CENTER_POS[2],
            "roam_radius_m": 6.0,
        },
    )
    res = _pack_payload(
        scalars_str={"step_id": step_id, "modset_sig": modset_sig, "cleanup_status": cleanup_status},
        scalars_num={
            **req_counts,
            **alive,
            "deleted_prev_roots_n": 0,
            "deleted_prev_children_n": 0,
            "skipped_foreign_containers_n": skipped_foreign_containers_n,
            "preserved_ancestors_n": preserved_ancestors_n,
            "spawn_flags_obj_n": SPAWN_FLAGS_OBJ,
            "spawn_flags_ai_n": SPAWN_FLAGS_AI,
            "director_orig_allow_damage_b": director_orig_allow_damage_b,
            "director_allow_damage_b": director_allow_damage_b,
            "apply_cost_ms": apply_cost_ms,
            "tick_ms": tick_ms,
            "frame": frame,
        },
    )
    return _bridge_record(
        verb="perf_step_apply",
        peer="server",
        status="done",
        reason="",
        op_id=op_id,
        req_payload=req,
        res_payload=res,
        tick_hint=tick_ms,
    )


def _step_apply_rejected(
    step_id: str,
    *,
    op_id: str | None = None,
    reason: str = "bad_args:step_id",
    req_step_id: str = "bad_step",
) -> dict:
    req = _pack_payload(
        scalars_str={"step_id": req_step_id},
        scalars_num={
            "objects_n": 0,
            "infected_n": 0,
            "animals_n": 0,
            "actors_n": 0,
            "wardrobe_per_actor_n": 5,
            "center_x_m": CENTER_POS[0],
            "center_z_m": CENTER_POS[2],
            "roam_radius_m": 6.0,
        },
    )
    res = _unpacked_payload()
    return _bridge_record(
        verb="perf_step_apply",
        peer="server",
        status="rejected",
        reason=reason,
        op_id=op_id,
        req_payload=req,
        res_payload=res,
    )


def _window_start_done(
    step_id: str,
    *,
    op_id: str | None = None,
    job_id: str | None = None,
    modset_sig: str = CANONICAL_MODSET_SIG,
    start_tick_ms: float = 10000.0,
    start_frame: int = 1000,
    warmup_ms: float = WARMUP_MIN_MS,
    duration_ms: float = WINDOW_MIN_MS,
    sample_step_ms: float = SAMPLE_STEP_MS,
    expected_rows_n: int = EXPECTED_WINDOW_ROWS,
    req_expected_modset_sig: str = CANONICAL_MODSET_SIG,
    resource: str = "perf_sampler",
) -> dict:
    jid = job_id or f"job-{secrets.token_hex(8)}"
    req = _pack_payload(
        scalars_str={"step_id": step_id, "expected_modset_sig": req_expected_modset_sig},
        scalars_num={
            "warmup_ms": warmup_ms,
            "duration_ms": duration_ms,
            "sample_step_ms": sample_step_ms,
        },
    )
    res = _pack_payload(
        scalars_str={
            "job": jid,
            "state": "running",
            "resource": resource,
            "step_id": step_id,
            "modset_sig": modset_sig,
        },
        scalars_num={
            "start_tick_ms": start_tick_ms,
            "start_frame": start_frame,
            "warmup_ms": warmup_ms,
            "duration_ms": duration_ms,
            "sample_step_ms": sample_step_ms,
            "expected_rows_n": expected_rows_n,
        },
    )
    return _bridge_record(
        verb="perf_window_start",
        peer="server",
        status="done",
        reason="",
        op_id=op_id,
        req_payload=req,
        res_payload=res,
        tick_hint=start_tick_ms,
    )


def _window_start_rejected(
    step_id: str,
    *,
    op_id: str | None = None,
    reason: str = "modset_mismatch",
    req_expected_modset_sig: str = "wrong-sig",
) -> dict:
    req = _pack_payload(
        scalars_str={"step_id": step_id, "expected_modset_sig": req_expected_modset_sig},
        scalars_num={
            "warmup_ms": WARMUP_MIN_MS,
            "duration_ms": WINDOW_MIN_MS,
            "sample_step_ms": SAMPLE_STEP_MS,
        },
    )
    res = _unpacked_payload()
    return _bridge_record(
        verb="perf_window_start",
        peer="server",
        status="rejected",
        reason=reason,
        op_id=op_id,
        req_payload=req,
        res_payload=res,
    )


def _job_read_done(
    job_id: str,
    *,
    op_id: str | None = None,
    state: str = "done",
    reason: str = "",
    rows_total_n: int = EXPECTED_WINDOW_ROWS,
    pages_n: int = 4,
    page_n: int = 0,
    end_tick_ms: float | None = None,
    onjobend_tick_ms: float | None = None,
    released_tick_ms: float | None = None,
    rows: list | None = None,
    bypass_wire_validation: bool = False,
    start_tick_ms: float | None = None,
    resource: str = "perf_sampler",
) -> dict:
    # Model the core (C19): the terminal job_read carries the JobMgr start_tick_ms,
    # resource and elapsed_dtsum_ms, as DSBX_QA_Probe.c:1580-1595 does.
    _core_nums = {}
    if start_tick_ms is not None:
        _core_nums = {"start_tick_ms": start_tick_ms, "elapsed_dtsum_ms": 90000.0}
    req = _pack_payload(scalars_str={"job": job_id})
    if bypass_wire_validation and rows is not None:
        # Use unpacked payload directly to allow rows with missing columns (for anti-fabrication tests)
        res = _unpacked_payload(
            str_vals={"job": job_id, "state": state, "reason": reason, "resource": resource},
            num_vals={
                "rows_total_n": rows_total_n,
                "pages_n": pages_n,
                "page_n": page_n,
                "end_tick_ms": end_tick_ms or 71000.0,
                "onjobend_tick_ms": onjobend_tick_ms or 71100.0,
                "released_tick_ms": released_tick_ms or 71200.0,
                **_core_nums,
            },
            rows=rows,
            ncol=list(WINDOW_NCOL),
            scol=[],
        )
    else:
        res = _pack_payload(
            scalars_str={"job": job_id, "state": state, "reason": reason, "resource": resource},
            scalars_num={
                "rows_total_n": rows_total_n,
                "pages_n": pages_n,
                "page_n": page_n,
                "end_tick_ms": end_tick_ms or 71000.0,
                "onjobend_tick_ms": onjobend_tick_ms or 71100.0,
                "released_tick_ms": released_tick_ms or 71200.0,
                **_core_nums,
            },
            num_cols=list(WINDOW_NCOL),
            row_dicts=rows or [],
        )
    return _bridge_record(
        verb="job_read",
        peer="server",
        status="done",
        reason="",
        op_id=op_id,
        req_payload=req,
        res_payload=res,
        tick_hint=(released_tick_ms or end_tick_ms),
    )


def _job_free_done(job_id: str, *, op_id: str | None = None) -> dict:
    req = _pack_payload(scalars_str={"job": job_id})
    res = _unpacked_payload()
    return _bridge_record(
        verb="job_free",
        peer="server",
        status="done",
        reason="",
        op_id=op_id,
        req_payload=req,
        res_payload=res,
    )


def _snap_done(
    step_id: str,
    *,
    op_id: str | None = None,
    page_n: int = 0,
    pages_n: int = 1,
    inject_foreign_cargo_b: int = 0,
    counts: dict | None = None,
    census_dynamic_n: int | None = None,
    census_foreign_n: int = 0,
    director_orig_allow_damage_b: int = 1,
    director_allow_damage_b: int = 0,
    foreign_injected_b: int = 0,
    tick_ms: float = 50000.0,
    frame: int = 5000,
    avg_fps_now: float = 51.0,
    rows: list | None = None,
    modset_sig: str = CANONICAL_MODSET_SIG,
    peer: str = "server",
    foreign_sig_n: float = 0.0,
    foreign_chest_id_n: float = 0.0,
    foreign_garment_id_n: float = 0.0,
    foreign_chest_container_n: float = 0.0,
    foreign_garment_container_n: float = 0.0,
    census_foreign_id_n: float = 0.0,
) -> dict:
    spec = STEP_SPEC.get(step_id, STEP_SPEC["fixture"])
    cnt = counts or {
        "objects_alive_n": spec["objects_n"],
        "infected_alive_n": spec["infected_n"],
        "animals_alive_n": spec["animals_n"],
        "actors_alive_n": spec["actors_n"],
        "roots_alive_n": spec["roots_n"],
        "children_alive_n": spec["children_n"],
        "entities_alive_n": spec["entities_n"],
    }
    census_dyn = census_dynamic_n if census_dynamic_n is not None else spec["roots_n"]
    req = _pack_payload(
        scalars_str={"step_id": step_id},
        scalars_num={"page_n": page_n, "inject_foreign_cargo_b": inject_foreign_cargo_b},
    )
    res = _pack_payload(
        scalars_str={"step_id": step_id, "modset_sig": modset_sig},
        scalars_num={
            **cnt,
            "page_n": page_n,
            "pages_n": pages_n,
            "census_dynamic_n": census_dyn,
            "census_foreign_n": census_foreign_n,
            "director_orig_allow_damage_b": director_orig_allow_damage_b,
            "director_allow_damage_b": director_allow_damage_b,
            "foreign_injected_b": foreign_injected_b,
            "foreign_sig_n": foreign_sig_n,
            "foreign_chest_id_n": foreign_chest_id_n,
            "foreign_garment_id_n": foreign_garment_id_n,
            "foreign_chest_container_n": foreign_chest_container_n,
            "foreign_garment_container_n": foreign_garment_container_n,
            "census_foreign_id_n": census_foreign_id_n,
            "tick_ms": tick_ms,
            "frame": frame,
            "avg_fps_now": avg_fps_now,
        },
        num_cols=list(SNAP_NCOL),
        row_dicts=rows or [],
    )
    return _bridge_record(
        verb="perf_snap",
        peer=peer,
        status="done",
        reason="",
        op_id=op_id,
        req_payload=req,
        res_payload=res,
        tick_hint=tick_ms,
    )


def _snap_rejected(
    step_id: str,
    *,
    op_id: str | None = None,
    reason: str = "wrong_role:client",
    peer: str = "client",
    req_page_n: int = 0,
) -> dict:
    req = _pack_payload(
        scalars_str={"step_id": step_id},
        scalars_num={"page_n": req_page_n, "inject_foreign_cargo_b": 0},
    )
    res = _unpacked_payload()
    return _bridge_record(
        verb="perf_snap",
        peer=peer,
        status="rejected",
        reason=reason,
        op_id=op_id,
        req_payload=req,
        res_payload=res,
    )


def _budget_check_done(
    *,
    op_id: str | None = None,
    expected_modset_sig: str = CANONICAL_MODSET_SIG,
    max_vals: dict | None = None,
    cand_vals: dict | None = None,
    accepted: bool = True,
    violation_path: str = "",
    headroom_roots_n: int = 0,
    headroom_entities_n: int = 0,
    spawned_orders_n: int = 0,
) -> dict:
    req = _pack_payload(
        scalars_str={"expected_modset_sig": expected_modset_sig},
        scalars_num={
            "max_objects_n": max_vals.get("max_objects_n", 40) if max_vals else 40,
            "max_infected_n": max_vals.get("max_infected_n", 20) if max_vals else 20,
            "max_animals_n": max_vals.get("max_animals_n", 6) if max_vals else 6,
            "max_actors_n": max_vals.get("max_actors_n", 4) if max_vals else 4,
            "max_wardrobe_per_actor_n": max_vals.get("max_wardrobe_per_actor_n", 5) if max_vals else 5,
            "max_children_n": max_vals.get("max_children_n", 20) if max_vals else 20,
            "max_combined_roots_n": max_vals.get("max_combined_roots_n", 70) if max_vals else 70,
            "max_combined_entities_n": max_vals.get("max_combined_entities_n", 90) if max_vals else 90,
            "cand_objects_n": cand_vals.get("cand_objects_n", 40) if cand_vals else 40,
            "cand_infected_n": cand_vals.get("cand_infected_n", 20) if cand_vals else 20,
            "cand_animals_n": cand_vals.get("cand_animals_n", 6) if cand_vals else 6,
            "cand_actors_n": cand_vals.get("cand_actors_n", 4) if cand_vals else 4,
            "cand_wardrobe_total_n": cand_vals.get("cand_wardrobe_total_n", 20) if cand_vals else 20,
            "cand_wardrobe_max_per_actor_n": cand_vals.get("cand_wardrobe_max_per_actor_n", 5) if cand_vals else 5,
            "cand_extra_children_n": cand_vals.get("cand_extra_children_n", 0) if cand_vals else 0,
        },
    )
    if accepted:
        res = _pack_payload(
            scalars_str={"budget_status": "accepted", "violation_path": ""},
            scalars_num={
                "cand_roots_n": sum(cand_vals.get(k, 0) for k in ("cand_objects_n", "cand_infected_n", "cand_animals_n", "cand_actors_n")) if cand_vals else 70,
                "cand_children_n": (cand_vals.get("cand_wardrobe_total_n", 0) + cand_vals.get("cand_extra_children_n", 0)) if cand_vals else 20,
                "cand_entities_n": sum(cand_vals.get(k, 0) for k in ("cand_objects_n", "cand_infected_n", "cand_animals_n", "cand_actors_n", "cand_wardrobe_total_n", "cand_extra_children_n")) if cand_vals else 90,
                "headroom_roots_n": headroom_roots_n,
                "headroom_entities_n": headroom_entities_n,
                "spawned_orders_n": spawned_orders_n,
            },
        )
        status, reason = "done", ""
    else:
        res = _unpacked_payload()
        status, reason = "rejected", violation_path
    return _bridge_record(
        verb="perf_budget_check",
        peer="server",
        status=status,
        reason=reason,
        op_id=op_id,
        req_payload=req,
        res_payload=res,
    )


def _build_window_rows(
    step_id: str,
    *,
    n_rows: int = EXPECTED_WINDOW_ROWS,
    start_tick_ms: float = 40000.0,
    start_frame: int = 4000,
    fps_mean: float = 51.0,
    fps_counter: float = 51.0,
    roam_min_step: float = ROAM_MIN_STEP_M,
    creatures_min_step: float = CREATURES_MIN_STEP_M,
    emote_active: int | None = None,
    emote_cb1101: int | None = None,
    creatures_moved: int | None = None,
    with_dtsum: bool = True,
    with_harness_drift: bool = False,
) -> list:
    spec = STEP_SPEC.get(step_id, STEP_SPEC["fixture"])
    # Default emote_active and emote_cb1101 to number of emote actors (actors_n // 2)
    if emote_active is None:
        emote_active = spec["actors_n"] // 2
    if emote_cb1101 is None:
        emote_cb1101 = spec["actors_n"] // 2
    # Default creatures_moved to total creatures (infected + animals)
    if creatures_moved is None:
        creatures_moved = spec["infected_n"] + spec["animals_n"]
    rows = []
    tick = start_tick_ms
    frame = float(start_frame)
    dtsum = 0.0
    frame_increment = fps_counter * SAMPLE_STEP_MS / 1000.0
    for i in range(n_rows):
        dt = SAMPLE_STEP_MS
        tick += dt
        frame += frame_increment
        if with_dtsum:
            dtsum += dt
        row = {
            "seq_n": i,
            "frame": int(round(frame)),
            "tick_ms": round(tick, 1),
            "dtsum_ms": round(dtsum, 1) if with_dtsum else round(tick - start_tick_ms, 1),
            "avg_fps": round(fps_mean + (i % 5 - 2) * 0.5, 2),
            "alive_roots_n": spec["roots_n"],
            "alive_wardrobe_n": spec["children_n"],
            "roam_disp_step_m": round(roam_min_step + 0.02, 3),
            "roam_min_step_m": round(roam_min_step, 3) if i >= 1 else 0.0,
            "emote_active_actors_n": emote_active if spec["actors_n"] >= 2 else 0,
            "emote_cb_cmd1101_actors_n": emote_cb1101 if spec["actors_n"] >= 2 else 0,
            "creatures_moved_step_n": creatures_moved if (spec["infected_n"] + spec["animals_n"]) > 0 else 0,
            "creatures_min_step_m": round(creatures_min_step, 3) if i >= 1 else 0.0,
        }
        rows.append(row)
    return rows


def _build_snap_rows(
    step_id: str,
    *,
    foreign_content_b: int = 0,
    actor_foreign_idx: int | None = None,
    cp_index: int = 0,
    total_cps: int = EXPECTED_SNAP_CHECKPOINTS,
) -> list:
    spec = STEP_SPEC.get(step_id, STEP_SPEC["fixture"])
    rows = []
    e_idx = 0
    # Objects
    for i in range(spec["objects_n"]):
        x, _, z = s_perf_eval.spawn_pos_object(i)
        rows.append({
            "entity_idx_n": e_idx,
            "kind_code_n": 1,
            "role_code_n": 0,
            "alive_b": 1,
            "wardrobe_n": 0,
            "ai_agent_b": 0,
            "pos_x_m": float(x),
            "pos_y_m": 300.0,
            "pos_z_m": float(z),
            "cum_disp_m": 0.0,
            "wp_legs_n": 0,
            "emote_playing_b": 0,
            "emote_pending_b": 0,
            "emote_cb_id_n": 0,
            "emote_cb_state_n": 0,
            "emote_active_ticks_n": 0,
            "emote_completions_n": 0,
            "foreign_content_b": 1 if (foreign_content_b and e_idx == 0) else 0,
        })
        e_idx += 1
    # Infected
    for i in range(spec["infected_n"]):
        x, _, z = s_perf_eval.spawn_pos_infected(i)
        # Sway ±1.5m over 60s, 13 checkpoints (5s intervals)
        sway_amplitude = CREATURE_SWAY_RADIUS_M
        phase = (cp_index / total_cps) * 2 * math.pi
        sway_x = sway_amplitude * math.sin(phase)
        rows.append({
            "entity_idx_n": e_idx,
            "kind_code_n": 2,
            "role_code_n": 3,
            "alive_b": 1,
            "wardrobe_n": 0,
            "ai_agent_b": 1,
            "pos_x_m": float(x + sway_x),
            "pos_y_m": 300.0,
            "pos_z_m": float(z),
            "cum_disp_m": abs(sway_x) * 2 * cp_index,  # cumulative
            "wp_legs_n": 0,
            "emote_playing_b": 0,
            "emote_pending_b": 0,
            "emote_cb_id_n": 0,
            "emote_cb_state_n": 0,
            "emote_active_ticks_n": 0,
            "emote_completions_n": 0,
            "foreign_content_b": 0,
        })
        e_idx += 1
    # Animals
    for i in range(spec["animals_n"]):
        x, _, z = s_perf_eval.spawn_pos_animal(i)
        sway_amplitude = CREATURE_SWAY_RADIUS_M
        phase = (cp_index / total_cps) * 2 * math.pi
        sway_x = sway_amplitude * math.sin(phase)
        rows.append({
            "entity_idx_n": e_idx,
            "kind_code_n": 3,
            "role_code_n": 3,
            "alive_b": 1,
            "wardrobe_n": 0,
            "ai_agent_b": 1,
            "pos_x_m": float(x + sway_x),
            "pos_y_m": 300.0,
            "pos_z_m": float(z),
            "cum_disp_m": abs(sway_x) * 2 * cp_index,
            "wp_legs_n": 0,
            "emote_playing_b": 0,
            "emote_pending_b": 0,
            "emote_cb_id_n": 0,
            "emote_cb_state_n": 0,
            "emote_active_ticks_n": 0,
            "emote_completions_n": 0,
            "foreign_content_b": 0,
        })
        e_idx += 1
    # Actors
    for a in range(spec["actors_n"]):
        ax, _, az = s_perf_eval.spawn_pos_actor(a)
        role = 1 if (a % 2 == 0) else 2
        is_foreign_actor = (foreign_content_b and actor_foreign_idx is not None and e_idx == actor_foreign_idx)
        if role == 1:
            # Roam actor: patrol square of radius 6m over 60s (48m perimeter)
            # 13 checkpoints (0-12) at 5s intervals
            # Each side = 12m, 4 sides = 48m total. Speed = 48m/60s = 0.8 m/s
            # Per 5s checkpoint: 4m displacement
            # Complete 1 leg (12m) every 3 checkpoints
            perimeter = 48.0
            speed = perimeter / 60.0  # 0.8 m/s
            dist_per_cp = speed * 5.0  # 4.0 m per checkpoint
            total_dist = cp_index * dist_per_cp
            # wp_legs: increments every 3 checkpoints (12m per leg)
            wp_legs = cp_index // 3
            # Position along square path
            side_len = 12.0
            path_pos = (cp_index * dist_per_cp) % perimeter
            side = int(path_pos / side_len)
            side_progress = (path_pos % side_len) / side_len
            radius = ROAM_SQUARE_RADIUS_M
            # Square centered at (ax, az) with radius 6m
            # Start at right side center: (ax + radius, az)
            if side == 0:
                # Right side: moving +Z (up)
                pos_x = ax + radius
                pos_z = az - radius + side_progress * 2 * radius
            elif side == 1:
                # Top side: moving -X (left)
                pos_x = ax + radius - side_progress * 2 * radius
                pos_z = az + radius
            elif side == 2:
                # Left side: moving -Z (down)
                pos_x = ax - radius
                pos_z = az + radius - side_progress * 2 * radius
            else:
                # Bottom side: moving +X (right)
                pos_x = ax - radius + side_progress * 2 * radius
                pos_z = az - radius
        else:
            # Emote actor: stationary
            pos_x = ax
            pos_z = az
            wp_legs = 0
            total_dist = 0.0
        rows.append({
            "entity_idx_n": e_idx,
            "kind_code_n": 4,
            "role_code_n": role,
            "alive_b": 1,
            "wardrobe_n": spec["wardrobe_per_actor_n"],
            "ai_agent_b": 1 if role == 1 else 0,
            "pos_x_m": float(pos_x),
            "pos_y_m": 300.0,
            "pos_z_m": float(pos_z),
            "cum_disp_m": total_dist,
            "wp_legs_n": wp_legs,
            "emote_playing_b": 1 if role == 2 else 0,
            "emote_pending_b": 0,
            "emote_cb_id_n": EMOTE_CB_CMD_CLAP if role == 2 else 0,
            "emote_cb_state_n": 1 if role == 2 else 0,
            "emote_active_ticks_n": cp_index * 30 if role == 2 else 0,
            "emote_completions_n": cp_index // 3 if role == 2 else 0,
            "foreign_content_b": 1 if is_foreign_actor else 0,
        })
        e_idx += 1
    return rows


def _chk(verdict: dict, cid: str) -> str:
    """Status of one check in the core verdict format (list of {id, status, detail})."""
    return next(c["status"] for c in verdict["checks"] if c["id"] == cid)


def _chk_detail(verdict: dict, cid: str) -> str:
    return next(c["detail"] for c in verdict["checks"] if c["id"] == cid)


def _records_to_events(records: list[dict]) -> list[dict]:
    """Expand the test's one-record-per-op builders into the REAL core event log
    (enq -> deliver -> result), the only format the evaluator accepts."""
    events: list[dict] = []
    last_h = 0.0
    for rec in records:
        if "ev" in rec:
            events.append(rec)
            continue
        rec = dict(rec)
        if not rec.get("t_explicit"):
            # A coherent harness clock: the instant the peer executed an order is its server tick
            # shifted by a constant (the two clocks run at the same rate), and strictly increasing
            # across the run. Operations without a tick follow their predecessor.
            hint = rec.get("tick_hint")
            h = max(last_h + 3.0, hint + H_OFFSET_MS) if hint is not None else last_h + 3.0
            rec["issued_ms"], rec["ack_ms"], rec["read_ms"] = h, h + 1.0, h + 2.0
        last_h = max(last_h, rec["read_ms"])
        read_env = dict(rec["read"])
        status = read_env.pop("status")
        reason = read_env.pop("reason", "")
        peer = rec["peer"]
        events.append({
            "ev": "enq", "t_ms": rec["issued_ms"], "op_id": rec["op_id"], "peer": peer,
            "verb": rec["verb"], "inst": rec.get("target_inst", peer), "args": rec.get("args") or {},
        })
        events.append({
            "ev": "deliver", "t_ms": rec["ack_ms"], "op_id": rec["op_id"], "peer": peer,
            "verb": rec["verb"], "inst": rec.get("target_inst", peer),
            "args": rec.get("deliver_args") if rec.get("deliver_args") is not None else (rec.get("args") or {}),
        })
        _frame = rec.get("frame_done")
        if _frame is None:
            try:
                _u = wire.unpack_payload(read_env) if "sk" in read_env else {}
                _frame = (_u.get("num") or {}).get("frame", 0)
            except Exception:
                _frame = 0
        # Model the core (C19): its recv_ms/done_ms stamps are on the SERVER tick clock
        # (DSBX_QA_Probe.c NowMs), not on the harness clock of deliver/result.
        _srv = rec.get("tick_hint") if rec.get("tick_hint") is not None else last_h - H_OFFSET_MS
        events.append({
            "ev": "result", "t_ms": rec["read_ms"], "http": 200, "op_id": rec["op_id"], "peer": peer,
            "result": {"op_id": rec["op_id"], "status": status, "reason": reason, "read": read_env,
                       "recv_ms": _srv, "done_ms": _srv + 2.0, "dup": False,
                       "frame_recv": rec.get("frame_recv", _frame), "frame_done": _frame},
        })
    return events


def _write_part(
    part_dir: Path,
    bridge_records: list[dict],
    *,
    extra_samples: dict[str, Any] | None = None,
    manifest: dict | None = None,
) -> None:
    samples = part_dir / "samples"
    samples.mkdir(parents=True, exist_ok=True)
    _write_jsonl(samples / "bridge.jsonl", _records_to_events(bridge_records))
    if extra_samples:
        for name, data in extra_samples.items():
            if name.endswith(".jsonl"):
                _write_jsonl(samples / name, data)
            else:
                (samples / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    if manifest:
        gate_core.write_json(part_dir / "manifest.json", manifest)
    else:
        gate_core.write_json(part_dir / "manifest.json", {
            "argv": [], "both": True, "build": "offline", "adapter_expected_stamp": "0123456789abcdef", "ended_utc": "2026-01-01T00:00:00Z",
            "faults": [], "harness": {"git_dirty": False, "git_head": "test", "platform": "test", "python": "3.14"},
            "id": "S-perf", "kind": "spike", "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000, "seed": 20261026, "ttl_ms": 5000},
            "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-01-01T00:00:00Z",
        })


DEFAULT_FPS = {"base": 58.0, "fixture": 51.0, "inc1": 44.0, "inc2": 38.5}
ZERO_COUNTS = {c: 0 for c in ("objects_n", "infected_n", "animals_n", "actors_n", "wardrobe_per_actor_n")}
ZERO_ALIVE = {
    "objects_alive_n": 0, "infected_alive_n": 0, "animals_alive_n": 0, "actors_alive_n": 0,
    "roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0,
}


def _window_marks(rows: list) -> dict:
    last = rows[-1]["tick_ms"] if rows else 0.0
    return {"end_tick_ms": last + 100.0, "onjobend_tick_ms": last + 200.0, "released_tick_ms": last + 300.0}


def _sampler_polls(job_id: str, rows: list, start_tick_ms: float) -> list:
    """Running page-0 polls every 2.0 s from the job start (brief:149),
    each carrying only rows with tick_ms <= the poll tick."""
    out = []
    if not rows:
        return out
    last = float(rows[-1]["tick_ms"])
    k = 0
    while start_tick_ms + k * 2000.0 <= last:
        pt = start_tick_ms + k * 2000.0
        out.append(_job_read_done(job_id, state="running", rows=[r for r in rows if float(r["tick_ms"]) <= pt],
                                  rows_total_n=len(rows), pages_n=4, end_tick_ms=pt,
                                  onjobend_tick_ms=pt, released_tick_ms=pt, start_tick_ms=start_tick_ms))
        k += 1
    return out


STEP_TICK_BASE = {"base": 0.0, "fixture": 200000.0, "inc1": 400000.0, "inc2": 600000.0}


def _act_done(verb: str = "act_behaviour_run", *, step: str = "fixture") -> list:
    """Orders of the certified S3 actor adapter (D2): act_observe certifying the adapter,
    plus one driving order per actor of the step (behaviour ROAM for even, emote clap for odd)."""
    spec = STEP_SPEC[step]
    _census_xz = [(float(r["pos_x_m"]), float(r["pos_z_m"])) for r in sorted(
        (r for r in _build_snap_rows(step, cp_index=0, total_cps=EXPECTED_SNAP_CHECKPOINTS) if int(r["kind_code_n"]) == 4),
        key=lambda r: int(r["entity_idx_n"]))]
    _observe_rows = [
        {"actor_id": f"a{a}", "real_class": "eAI_SurvivorM_Mirek" if a % 2 == 0 else "eAI_SurvivorF_Eva",
         "slot_name": slot, "item_class": item, "x_m": _census_xz[a][0], "y_m": 300.0, "z_m": _census_xz[a][1], "health_01": 1.0}
        for a in range(spec["actors_n"])
        for slot, item in zip(("Legs", "Body", "Feet", "Headgear", "Gloves"),
                              ("Jeans_Blue", "TShirt_Beige", "AthleticShoes_Blue", "BaseballCap_Blue", "WorkingGloves_Brown"))]
    out = [_bridge_record(
        verb="act_observe", peer="server", status="done", reason="",
        req_payload=_pack_payload(scalars_str={}, scalars_num={"center_x_m": CENTER_POS[0], "center_z_m": CENTER_POS[2], "radius_m": 65.0}),
        res_payload=_pack_payload(scalars_str={"adapter_ver": "dsbx-qa-exp1+0123456789abcdef", "core_ver": "dsbx-qa1+0123456789abcdef"},
                                  scalars_num={"backend_available_b": 1, "world_actors_n": spec["actors_n"]},
                                  num_cols=["x_m", "y_m", "z_m", "health_01"],
                                  str_cols=["actor_id", "real_class", "slot_name", "item_class"],
                                  row_dicts=_observe_rows),
    )]
    for a in range(spec["actors_n"]):
        if a % 2 == 0:
            out.append(_bridge_record(
                verb="act_behaviour_run", peer="server", status="done", reason="",
                req_payload=_pack_payload(scalars_str={"actor_id": f"a{a}", "mode": "ROAM"}),
                res_payload=_pack_payload(scalars_str={"actor_id": f"a{a}", "job": f"job-act-{step}-a{a}", "state": "running", "resource": f"actor:a{a}"}, scalars_num={"world_actors_n": spec["actors_n"]}),
            ))
        else:
            out.append(_bridge_record(
                verb="act_emote_run", peer="server", status="done", reason="",
                req_payload=_pack_payload(scalars_str={"actor_id": f"a{a}", "emote_key": "clap", "test_case": "normal"}),
                res_payload=_pack_payload(scalars_str={"actor_id": f"a{a}", "job": f"job-act-{step}-a{a}", "state": "running", "resource": f"actor:a{a}"}, scalars_num={"world_actors_n": spec["actors_n"]}),
            ))
    return out


def _step_segment(
    step: str,
    *,
    fps: float | None = None,
    rows: list | None = None,
    snap_rows=None,
    n_snaps: int = EXPECTED_SNAP_CHECKPOINTS,
    free: bool = True,
    job_id: str | None = None,
    ws_kwargs: dict | None = None,
    apply_rec: dict | None = None,
    read_kwargs: dict | None = None,
    census_dynamic_n: int | None = None,
    tick_base: float | None = None,
    acts: bool = True,
    h_scale: float = 1.0,
    snap_tick_shift: float = 0.0,
    snap_ticks: list | None = None,
    poll_every_ms: float = 2000.0,
    poll_page_size: int | None = None,
    paged_terminal_size: int | None = None,
) -> list[dict]:
    """apply -> actor orders -> window start -> n snapshots over the window -> terminal job_read -> job_free
    (the order of the brief §4.2 run sequence). Every step lives at its own server time (tick_base);
    the harness clock follows the server clock at `h_scale` (1.0 = same rate)."""
    fps = DEFAULT_FPS[step] if fps is None else fps
    base = STEP_TICK_BASE[step] if tick_base is None else tick_base
    jid = job_id or f"job-{step}"
    rows = (_build_window_rows(step, fps_mean=fps, fps_counter=fps, start_tick_ms=40000.0 + base)
            if rows is None else rows)
    t0 = rows[0]["tick_ms"] if rows else 41000.0 + base
    ws_kw = {"start_tick_ms": t0 - 31000.0}
    ws_kw.update(ws_kwargs or {})
    seg = [apply_rec or _step_apply_done(step, tick_ms=t0 - 32000.0)]
    if acts and STEP_SPEC[step]["actors_n"] > 0:
        seg.extend(_act_done(step=step))
    seg.append(_window_start_done(step, job_id=jid, **ws_kw))
    for cp in range(n_snaps):
        sr = snap_rows(cp) if snap_rows else _build_snap_rows(step, cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
        cp_off = cp * 5000.0 if snap_ticks is None else snap_ticks[cp]
        rec = _snap_done(step, tick_ms=t0 + cp_off + snap_tick_shift, rows=sr, census_dynamic_n=census_dynamic_n,
                         frame=int(rows[min(int(cp_off // 1000), len(rows) - 1)]["frame"]) if rows else 5000)
        if h_scale != 1.0:
            h = t0 + H_OFFSET_MS + cp_off * h_scale
            rec.update(issued_ms=h, ack_ms=h + 1.0, read_ms=h + 2.0, t_explicit=True)
        seg.append(rec)
    # Page-0 polls of the running sampler (brief:149: every 2.0 s) from
    # the JOB START, as an honest runner polls (r6 point 8): warmup polls
    # carry no rows yet, and each poll only carries rows with
    # tick_ms <= the poll tick (r5 point 9), stamped by the core then.
    if rows:
        _start_poll = float(ws_kw["start_tick_ms"]) + snap_tick_shift
        _last_poll = float(rows[-1]["tick_ms"]) + snap_tick_shift
        _k = 0
        while _start_poll + _k * poll_every_ms <= _last_poll:
            _poll_tick = _start_poll + _k * poll_every_ms
            _keep = [r for r in rows if float(r["tick_ms"]) <= _poll_tick - snap_tick_shift]
            if poll_page_size is not None:
                _keep = _keep[:poll_page_size]
            _pages_n = 4 if poll_page_size is None else max(1, math.ceil(len(rows) / poll_page_size))
            seg.append(_job_read_done(jid, state="running", rows=_keep,
                                      rows_total_n=len(rows), pages_n=_pages_n,
                                      end_tick_ms=_poll_tick, onjobend_tick_ms=_poll_tick,
                                      released_tick_ms=_poll_tick,
                                      start_tick_ms=ws_kw["start_tick_ms"]))
            _k += 1
    kw = {"rows": rows, "rows_total_n": len(rows), **_window_marks(rows)}
    kw.update(read_kwargs or {})
    kw.setdefault("start_tick_ms", ws_kw["start_tick_ms"])
    if paged_terminal_size:
        _ps = int(paged_terminal_size)
        _pages_n = max(1, math.ceil(len(rows) / _ps))
        _marks = _window_marks(rows)
        for _p in range(_pages_n):
            _chunk = rows[_p * _ps : (_p + 1) * _ps]
            seg.append(_job_read_done(
                jid, state="done", rows=_chunk, page_n=_p, pages_n=_pages_n,
                rows_total_n=len(rows), start_tick_ms=ws_kw["start_tick_ms"],
                **_marks,
            ))
    else:
        seg.append(_job_read_done(jid, **kw))
    if free:
        seg.append(_job_free_done(jid))
    if acts and STEP_SPEC[step]["actors_n"] > 0:
        # Post-window read of every driving job: still running, so the order
        # covered the whole window (D2 coverage evidence).
        for a in range(STEP_SPEC[step]["actors_n"]):
            seg.append(_job_read_done(f"job-act-{step}-a{a}", state="running", rows=[], rows_total_n=0, pages_n=0, resource=f"actor:a{a}"))
    return seg


def _cap_vals(step: str) -> tuple[dict, dict]:
    spec = STEP_SPEC[step]
    mx = {
        "max_objects_n": spec["objects_n"], "max_infected_n": spec["infected_n"],
        "max_animals_n": spec["animals_n"], "max_actors_n": spec["actors_n"],
        "max_wardrobe_per_actor_n": spec["wardrobe_per_actor_n"], "max_children_n": spec["children_n"],
        "max_combined_roots_n": spec["roots_n"], "max_combined_entities_n": spec["entities_n"],
    }
    cand = {
        "cand_objects_n": spec["objects_n"], "cand_infected_n": spec["infected_n"],
        "cand_animals_n": spec["animals_n"], "cand_actors_n": spec["actors_n"],
        "cand_wardrobe_total_n": spec["children_n"],
        "cand_wardrobe_max_per_actor_n": spec["wardrobe_per_actor_n"], "cand_extra_children_n": 0,
    }
    return mx, cand


def _budget_at_cap(step: str = "inc2") -> dict:
    mx, cand = _cap_vals(step)
    return _budget_check_done(accepted=True, max_vals=mx, cand_vals=cand)


def _n5_stimuli(step: str = "inc2") -> list[tuple[str, dict, dict]]:
    """The 8 isolated N5 calls of brief section 6 against the cap of `step`."""
    mx0, cap = _cap_vals(step)
    zero = {k: 0 for k in cap}
    out = []

    def add(reason, max_over=None, **cand_over):
        mx = dict(mx0)
        mx.update(max_over or {})
        cand = dict(zero)
        cand.update(cand_over)
        out.append((reason, mx, cand))

    add("budget_exceeded:objects", cand_objects_n=mx0["max_objects_n"] + 1)
    add("budget_exceeded:infected", cand_infected_n=mx0["max_infected_n"] + 1)
    add("budget_exceeded:animals", cand_animals_n=mx0["max_animals_n"] + 1)
    add("budget_exceeded:actors", cand_actors_n=mx0["max_actors_n"] + 1)
    add("budget_exceeded:wardrobe_per_actor", cand_actors_n=1, cand_wardrobe_total_n=6,
        cand_wardrobe_max_per_actor_n=6)
    add("budget_exceeded:children_total", cand_extra_children_n=mx0["max_children_n"] + 1)
    add("budget_exceeded:combined_roots", max_over={"max_combined_roots_n": mx0["max_combined_roots_n"] - 1}, **cap)
    add("budget_exceeded:combined_entities",
        max_over={"max_combined_entities_n": mx0["max_combined_entities_n"] - 1}, **cap)
    return out


def _n5_records(step: str = "inc2", *, accept_reason: str | None = None) -> list[dict]:
    recs = []
    for reason, mx, cand in _n5_stimuli(step):
        if reason == accept_reason:
            recs.append(_budget_check_done(accepted=True, max_vals=mx, cand_vals=cand))
        else:
            recs.append(_budget_check_done(accepted=False, violation_path=reason, max_vals=mx, cand_vals=cand))
    return recs


FOREIGN_CHEST_ID = 4101.0
FOREIGN_GARMENT_ID = 4102.0
FOREIGN_SIG = FOREIGN_CHEST_ID * 10000.0 + FOREIGN_GARMENT_ID


def _negatives_segment(step: str = "inc2", *, post_census_dynamic_n: int | None = None,
                       accept_reason: str | None = None, tick0: float | None = None,
                       closure: bool = True, n4: bool = True, rag_sig_after: float = FOREIGN_SIG,
                       n5_step: str | None = None) -> list[dict]:
    """Brief section 6: N5 x8, N2, N1a, N1b, N4, the post-N5 snapshot (closing N1-N5 BEFORE N6),
    then N6 + partial cleanup + retirement confirmation + closing cleanup + raw final snapshot."""
    spec = STEP_SPEC[step]
    tick0 = STEP_TICK_BASE[step] + 110000.0 if tick0 is None else tick0
    seg = _n5_records(n5_step or step, accept_reason=accept_reason)
    seg.append(_snap_rejected(step, peer="client"))
    seg.append(_window_start_done(step, job_id="job-n1a", expected_rows_n=1, warmup_ms=0, duration_ms=1000))
    seg.append(_job_read_done("job-n1a", rows_total_n=1, pages_n=1, rows=_build_window_rows(step, n_rows=1)))
    seg.append(_job_free_done("job-n1a"))
    seg.append(_window_start_rejected(step, req_expected_modset_sig="wrong"))
    seg.append(_preflight_rejected(reason="modset_mismatch", req_expected_modset_sig="wrong-preflight"))
    if n4:
        # The test prepares one foreign entity in the area and observes its identity before
        # and after the N4 rejection (it must survive the rejection untouched).
        seg.append(_snap_done(step, tick_ms=tick0 - 2000.0, census_dynamic_n=spec["roots_n"] + 1,
                              census_foreign_n=1, census_foreign_id_n=88001.0,
                              rows=_build_snap_rows(step, cp_index=13, total_cps=EXPECTED_SNAP_CHECKPOINTS)))
        seg.append(_preflight_rejected(reason="area_not_clear"))
        seg.append(_snap_done(step, tick_ms=tick0 - 1000.0, census_dynamic_n=spec["roots_n"] + 1,
                              census_foreign_n=1, census_foreign_id_n=88001.0,
                              rows=_build_snap_rows(step, cp_index=13, total_cps=EXPECTED_SNAP_CHECKPOINTS)))
    seg.append(_snap_done(step, tick_ms=tick0, census_dynamic_n=post_census_dynamic_n,
                          rows=_build_snap_rows(step, cp_index=13, total_cps=EXPECTED_SNAP_CHECKPOINTS)))
    actor_idx = spec["objects_n"] + spec["infected_n"] + spec["animals_n"]
    seg.append(_snap_done(step, inject_foreign_cargo_b=1, foreign_injected_b=1, census_foreign_n=2,
                          foreign_sig_n=FOREIGN_SIG, foreign_chest_id_n=FOREIGN_CHEST_ID,
                          foreign_garment_id_n=FOREIGN_GARMENT_ID, foreign_chest_container_n=0,
                          foreign_garment_container_n=actor_idx, tick_ms=tick0 + 2000.0,
                          rows=_build_snap_rows(step, foreign_content_b=1, actor_foreign_idx=actor_idx)))
    seg.append(_step_apply_done(
        "cleanup", cleanup_status="partial_foreign_content", requested_counts=dict(ZERO_COUNTS),
        alive_counts={"objects_alive_n": 1, "infected_alive_n": 0, "animals_alive_n": 0, "actors_alive_n": 1,
                      "roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
        director_orig_allow_damage_b=1, director_allow_damage_b=1, skipped_foreign_containers_n=2,
        preserved_ancestors_n=1, tick_ms=tick0 + 3000.0))
    surv = _build_snap_rows(step, foreign_content_b=1, actor_foreign_idx=actor_idx)
    for r in surv:
        if r["entity_idx_n"] == actor_idx:
            r["wardrobe_n"] = 1
    survivors = [surv[0], surv[actor_idx]]
    seg.append(_snap_done(
        step, tick_ms=tick0 + 4000.0, counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
        census_dynamic_n=2, census_foreign_n=2, foreign_sig_n=rag_sig_after,
        foreign_chest_id_n=FOREIGN_CHEST_ID, foreign_garment_id_n=FOREIGN_GARMENT_ID,
        foreign_chest_container_n=0, foreign_garment_container_n=actor_idx, director_allow_damage_b=1,
        director_orig_allow_damage_b=1, rows=survivors))
    if closure:
        # the operator retires both foreign items (bench_reset_foreign) and the snapshot confirms it
        retired = [dict(r, foreign_content_b=0) for r in survivors]
        seg.append(_snap_done(
            step, tick_ms=tick0 + 5000.0, counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
            census_dynamic_n=2, census_foreign_n=0, foreign_sig_n=0.0, director_allow_damage_b=1,
            director_orig_allow_damage_b=1, rows=retired))
        seg.append(_step_apply_done(
            "cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS), alive_counts=dict(ZERO_ALIVE),
            director_orig_allow_damage_b=1, director_allow_damage_b=1, tick_ms=tick0 + 5500.0))
        seg.append(_snap_done(
            step, tick_ms=tick0 + 6000.0, counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
            census_dynamic_n=0, census_foreign_n=0, director_allow_damage_b=1, director_orig_allow_damage_b=1, rows=[]))
    return seg


def _full_run(*, fps: dict | None = None, steps=STEP_ORDER, negatives: bool = True,
              budget_step: str | None = "inc2", segs: dict | None = None, acts: bool = True,
              neg_kw: dict | None = None) -> list[dict]:
    """A complete honest run (brief section 4.2): preflight, 4 steps, budget at the certified cap,
    negative battery with its closure."""
    fps = dict(DEFAULT_FPS, **(fps or {}))
    bridge = [_preflight_done()]
    for s in steps:
        bridge.extend((segs or {}).get(s) or _step_segment(s, fps=fps[s], acts=acts))
    if budget_step:
        bridge.append(_budget_at_cap(budget_step))
    if negatives:
        bridge.extend(_negatives_segment(budget_step or "inc2", **(neg_kw or {})))
    return bridge


def _eval_records(records: list[dict], td: str | Path, name: str = "part") -> dict:
    part = Path(td) / name
    _write_part(part, records)
    return s_perf_eval.evaluate(part)


def _statuses(verdict: dict) -> dict:
    return {c["id"]: c["status"] for c in verdict["checks"]}


class TestFix4ProbeRegressions(unittest.TestCase):
    """fix4: the probe must keep the documented optional defaults and must not
    lose the first warmup tick to the float32 sum rounding."""

    QA = Path(__file__).resolve().parent.parent
    ACTOR = QA / "probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c"
    PERF = QA / "probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Perf.c"

    def test_actor_optional_args_keep_defaults(self):
        text = self.ACTOR.read_text(encoding="utf-8")
        for call, key, var in (
            ("GetStr", "threat_case", "threat"),
            ("GetNum", "settle_window_ms", "settleF"),
            ("GetNum", "combat_wait_ms", "combatWaitF"),
        ):
            self.assertNotIn(
                f'{call}(args, "{key}", {var});',
                text,
                f"optional {key} loses its default when omitted (the helper resets the out-param)",
            )

    def test_optional_numeric_reads_use_temporaries(self):
        """Radius/seed/timeouts/sample/post keep their defaults through a temporary
        out-param (X_Actor.c). Reverting any one to the default variable goes red."""
        text = self.ACTOR.read_text(encoding="utf-8")
        reads = (
            ("radius_m", "radiusTmp", "radiusF"),
            ("seed_n", "seedTmp", "seedF"),
            ("start_timeout_ms", "startTmp", "startTimeoutF"),
            ("finish_timeout_ms", "finishTmp", "finishTimeoutF"),
            ("sample_step_ms", "stepTmp", "stepF"),
            ("post_watch_ms", "postTmp", "postWatchF"),
        )
        for key, tmp, default_var in reads:
            with self.subTest(key=key):
                self.assertIn(
                    f'if (GetNum(args, "{key}", {tmp}))',
                    text,
                    f"optional {key} must be read into a temporary so the default survives omission",
                )
                if key == "sample_step_ms":
                    # DoBehaviourRun reads sample_step_ms into stepF as a mandatory arg.
                    self.assertNotIn(
                        f'if (GetNum(args, "sample_step_ms", {default_var}))',
                        text,
                        "optional emote sample_step_ms lost its temporary",
                    )
                    # Integracion con S3: DoBehaviourRun lee la clave obligatoria como `bool hasStep = GetNum(...)`.
                    self.assertNotIn(
                        f'GetNum(args, "sample_step_ms", {default_var});',
                        text.replace(f'bool hasStep = GetNum(args, "sample_step_ms", {default_var});', ""),
                        "optional emote sample_step_ms lost its temporary",
                    )
                else:
                    self.assertNotIn(
                        f'GetNum(args, "{key}", {default_var})',
                        text,
                        f"optional {key} loses its default when omitted (read into the default out-param)",
                    )

    @staticmethod
    def _fake_ext():
        import fake_ext_actor
        import fake_peer

        class _Peer:
            lease_ms = 3000.0
            frame = 0

            def local_ms(self):
                return 1000.0

            def lease_valid(self):
                return True

            def is_transport_connected(self):
                return True

        ext = fake_ext_actor.ActorFakeExt()
        peer = _Peer()
        jobs = fake_peer.JobMgr(peer)
        ext.init(peer, jobs)
        ext.core_start = 1000.0
        ext.actors["a0"] = {"x": 0.0, "z": 0.0, "real_class": "eAI_SurvivorM_Mirek", "items": []}
        ext.actors["a1"] = {"x": 1.0, "z": 1.0, "real_class": "eAI_SurvivorF_Eva", "items": []}
        return ext

    @staticmethod
    def _patch_probe_source(text):
        import fake_ext_actor

        class _Src:
            def __init__(self, body):
                self.body = body

            def read_text(self, encoding=None, errors=None):
                return self.body

        return mock.patch.object(fake_ext_actor, "PROBE_ACTOR_SRC", _Src(text))

    def _behaviour_runs(self, nums):
        return self._fake_ext()._behaviour_run(
            {"op_id": "op-beh", "qa_fault": ""},
            {"str": {"actor_id": "a0", "mode": "ROAM"}, "num": nums, "rows": []},
        )

    def _emote_runs(self, nums):
        return self._fake_ext()._emote_run(
            {"op_id": "op-emo", "qa_fault": ""},
            {
                "str": {"actor_id": "a1", "emote_key": "clap", "test_case": "normal"},
                "num": nums,
                "rows": [],
            },
        )

    def test_fake_rejects_omitted_threat_case_like_a_bare_probe(self):
        with self._patch_probe_source('GetStr(args, "threat_case", threat);'):
            out = self._behaviour_runs(
                {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "radius_m": 6.0,
                 "settle_window_ms": 10000.0}
            )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_omitted_settle_window_like_a_bare_probe(self):
        with self._patch_probe_source('GetNum(args, "settle_window_ms", settleF);'):
            out = self._behaviour_runs(
                {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "radius_m": 6.0}
            )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_omitted_radius_like_a_bare_probe(self):
        with self._patch_probe_source('GetNum(args, "radius_m", radiusF);'):
            out = self._behaviour_runs(
                {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "settle_window_ms": 10000.0}
            )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_omitted_combat_wait_like_a_bare_probe(self):
        with self._patch_probe_source('GetNum(args, "combat_wait_ms", combatWaitF);'):
            out = self._emote_runs(
                {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0}
            )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_explicit_zero_combat_wait(self):
        out = self._emote_runs(
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0,
             "combat_wait_ms": 0.0}
        )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_explicit_nonpositive_radius(self):
        out = self._behaviour_runs(
            {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "radius_m": 0.0,
             "settle_window_ms": 10000.0}
        )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_probe_model_accepts_the_real_s_perf_payload(self):
        import fake_ext_actor

        self.assertFalse(fake_ext_actor.probe_resets_optional("threat_case"))
        self.assertFalse(fake_ext_actor.probe_resets_optional("settle_window_ms"))
        self.assertFalse(fake_ext_actor.probe_resets_optional("radius_m"))
        self.assertFalse(fake_ext_actor.probe_resets_optional("combat_wait_ms"))

        import fake_peer

        class _Peer:
            lease_ms = 3000.0
            frame = 0

            def local_ms(self):
                return 1000.0

            def lease_valid(self):
                return True

            def is_transport_connected(self):
                return True

        ext = fake_ext_actor.ActorFakeExt()
        peer = _Peer()
        jobs = fake_peer.JobMgr(peer)
        ext.init(peer, jobs)
        ext.core_start = 1000.0
        ext.actors["a0"] = {"x": 0.0, "z": 0.0, "real_class": "eAI_SurvivorM_Mirek", "items": []}
        ext.actors["a1"] = {"x": 1.0, "z": 1.0, "real_class": "eAI_SurvivorF_Eva", "items": []}
        beh = ext._behaviour_run(
            {"op_id": "op-beh", "qa_fault": ""},
            {
                "str": {"actor_id": "a0", "mode": "ROAM"},
                "num": {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "radius_m": 6.0},
                "rows": [],
            },
        )
        self.assertEqual(beh[:2], ("done", ""))
        emo = ext._emote_run(
            {"op_id": "op-emo", "qa_fault": ""},
            {
                "str": {"actor_id": "a1", "emote_key": "clap", "test_case": "normal"},
                "num": {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
                "rows": [],
            },
        )
        self.assertEqual(emo[:2], ("done", ""))

    @staticmethod
    def _perf_outcome(status="done", op_id="op", str_=None, num=None):
        return types.SimpleNamespace(
            status=status, reason="", op_id=op_id,
            payload={"str": dict(str_ or {}), "num": dict(num or {})},
        )

    @staticmethod
    def _snap(outcome):
        return {"outcomes": [outcome], "rows": [], "last": outcome, "pages_n": 1}

    def test_n6_closure_requires_confirmation_cleanup_and_empty_census(self):
        """Brief 2026-11-14-m1-f0.3-s-perf-brief.md:151: a confirmed operator pass is not
        enough; the closing cleanup must be clean and the final snapshot must show 0 own
        entities. Confirmation + partial cleanup + 1 own entity must still run cycle 2."""
        import s_perf_run

        class _Ctx:
            def record_scenario(self, row):
                pass

        clean = self._perf_outcome(op_id="c2", str_={"cleanup_status": "clean"})
        partial = self._perf_outcome(op_id="c1", str_={"cleanup_status": "partial_foreign_content"})
        empty = self._snap(self._perf_outcome(op_id="final", num={"roots_alive_n": 0, "entities_alive_n": 0}))
        one_own = self._snap(self._perf_outcome(op_id="final", num={"roots_alive_n": 1, "entities_alive_n": 1}))

        def run(confirmed, cleanup, final):
            with (
                mock.patch.object(s_perf_run, "_snap_all", lambda ctx, step, **kw: self._snap(self._perf_outcome())),
                mock.patch.object(s_perf_run, "_cleanup", lambda ctx, fx, **kw: cleanup),
                mock.patch.object(s_perf_run.f03_common, "await_operator",
                                  lambda *a, **kw: {"ok": confirmed, "reason": ""}),
                mock.patch.object(s_perf_run, "_final_snap", lambda ctx, fx, **kw: final),
            ):
                return s_perf_run._n6_foreign(_Ctx(), {})

        self.assertTrue(run(True, clean, empty))
        self.assertFalse(run(False, clean, empty))
        self.assertFalse(run(True, partial, one_own))
        self.assertFalse(run(True, clean, one_own))

    def test_runner_skips_cycle2_preflight_after_failed_n6_teardown(self):
        import s_perf_run

        calls = {"pf2": 0}
        done = self._perf_outcome(op_id="done")
        partial = self._perf_outcome(op_id="c1", str_={"cleanup_status": "partial_foreign_content"})
        empty = self._snap(self._perf_outcome(op_id="snap", num={"roots_alive_n": 0, "entities_alive_n": 0}))

        def _pf2(ctx, fixture):
            calls["pf2"] += 1
            return done

        class _Ctx:
            def record_scenario(self, row):
                pass

        noop = lambda *a, **k: None
        with (
            mock.patch.object(s_perf_run, "_preflight_wait_director", lambda ctx, fx: done),
            mock.patch.object(s_perf_run, "_apply", lambda ctx, fx, step, **kw: done),
            mock.patch.object(s_perf_run, "_run_window", lambda ctx, fx, step: {}),
            # The REAL battery runs so the N6 result is propagated through both returns.
            mock.patch.object(s_perf_run, "_snap_all", lambda ctx, step, **kw: empty),
            mock.patch.object(s_perf_run, "_n1a_probe", noop),
            mock.patch.object(s_perf_run, "_n1b_probe", noop),
            mock.patch.object(s_perf_run, "_n2_client", noop),
            mock.patch.object(s_perf_run, "_budget_at_cap", noop),
            mock.patch.object(s_perf_run, "_n5_battery", noop),
            mock.patch.object(s_perf_run, "_n4_area", noop),
            mock.patch.object(s_perf_run, "_cleanup", lambda ctx, fx, **kw: partial),
            mock.patch.object(s_perf_run.f03_common, "await_operator", lambda *a, **k: {"ok": False}),
            mock.patch.object(s_perf_run, "_preflight", _pf2),
            mock.patch.object(s_perf_run, "_final_snap", lambda ctx, fx, **kw: empty),
            mock.patch.object(s_perf_run, "_fases", lambda: None),
            mock.patch.object(s_perf_run, "_fase_on", lambda fases, tag: True),
        ):
            s_perf_run._run_run_part(_Ctx())
        self.assertEqual(calls["pf2"], 0)

    def test_warmup_gate_uses_exact_elapsed(self):
        text = self.PERF.read_text(encoding="utf-8")
        self.assertNotIn("tickMs < m_StartTickMs + m_WarmupMs", text)
        self.assertIn("tickMs - m_StartTickMs < m_WarmupMs", text)

    def test_warmup_real_numbers_reproduce_the_rounding(self):
        import struct

        def f32(x):
            return struct.unpack("f", struct.pack("f", x))[0]

        start = f32(259622.015625)   # job start_tick_ms in the real run
        warmup = f32(30000.0)
        row0 = f32(289622.0)         # first tick_ms emitted by the real sampler
        self.assertEqual(f32(start + warmup), row0)
        self.assertLess(f32(row0 - start), warmup)
        row1 = f32(289622.25)
        self.assertGreaterEqual(f32(row1 - start), warmup)


if __name__ == "__main__":
    unittest.main()

class N6FinalFloatTolerance(unittest.TestCase):
    """Premortem Neon 02:20: el puente real puede serializar contadores Enforce como float/str ("0.0")."""

    def _final(self, v):
        from types import SimpleNamespace
        last = SimpleNamespace(status="done", payload={"num": {"roots_alive_n": v, "entities_alive_n": v}})
        return {"last": last, "rows": []}

    def test_zero_as_float_or_string_is_empty(self):
        from qa import s_perf_run as r
        for v in (0, 0.0, "0", "0.0"):
            self.assertTrue(r._n6_final_has_no_own_entities(self._final(v)), v)

    def test_nonzero_or_garbage_is_not_empty(self):
        from qa import s_perf_run as r
        for v in (1, 0.5, "1.0", "x", None):
            self.assertFalse(r._n6_final_has_no_own_entities(self._final(v)), v)


class EnforceNoLeadingOperatorTests(unittest.TestCase):
    """Compilacion real 02:28: Enforce Script da 'Syntax error' con `||`/`&&` al INICIO de linea (continuacion de expresion)."""

    def test_probe_sources_have_no_line_leading_logical_operator(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "probe")
        bad = []
        for dp, _dn, fns in os.walk(root):
            for fn in fns:
                if not fn.endswith(".c"):
                    continue
                p = os.path.join(dp, fn)
                with open(p, encoding="utf-8", errors="replace") as fh:
                    for i, line in enumerate(fh, 1):
                        s = line.lstrip()
                        if s.startswith("||") or s.startswith("&&"):
                            bad.append("%s:%d" % (os.path.relpath(p, root), i))
        self.assertEqual(bad, [])


class ActorObservePerActorTests(unittest.TestCase):
    """Partida real S-perf 02:48: act_observe de area con 3-4 actores desborda las 14 filas (payload_overflow)."""

    def _driver(self, n):
        from qa import s_perf_run as r
        calls = []

        def fake_call(ctx, verb, strs=None, nums=None, **kw):
            calls.append((verb, dict(nums or {})))
            return types.SimpleNamespace(status="done", reason="", op_id="op%d" % len(calls), payload={})
        drv = r._ActorDriver(object(), "inc2", n)
        return r, drv, calls, fake_call

    def test_up_to_two_actors_keep_single_area_observe(self):
        r, drv, calls, fake = self._driver(2)
        with mock.patch.object(r, "_actor_call", fake):
            drv._observe_all()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1]["radius_m"], r.CLEAR_RADIUS_M)

    def test_three_or_four_actors_are_observed_one_by_one_around_spawn(self):
        from qa import s_perf_eval
        for n in (3, 4):
            r, drv, calls, fake = self._driver(n)
            with mock.patch.object(r, "_actor_call", fake):
                drv._observe_all()
            self.assertEqual(len(calls), n)
            for a, (verb, nums) in enumerate(calls):
                ax, _y, az = s_perf_eval.spawn_pos_actor(a)
                self.assertEqual((verb, nums["center_x_m"], nums["center_z_m"], nums["radius_m"]),
                                 ("act_observe", ax, az, r.OBS_ACTOR_RADIUS_M))
                self.assertLess(nums["radius_m"], 7.5)  # la rejilla es de 15 m

    def test_first_failure_is_returned_and_stops(self):
        from qa import s_perf_run as r
        n = {"i": 0}

        def fake_call(ctx, verb, strs=None, nums=None, **kw):
            n["i"] += 1
            st = "error" if n["i"] == 2 else "done"
            return types.SimpleNamespace(status=st, reason="x", op_id="o%d" % n["i"], payload={})
        drv = r._ActorDriver(object(), "inc2", 4)
        with mock.patch.object(r, "_actor_call", fake_call):
            out = drv._observe_all()
        self.assertEqual((out.status, n["i"]), ("error", 2))


class FinalCheckpointLeadTests(unittest.TestCase):
    """Partida real S-perf 02:48: la ultima pagina del checkpoint 12 caia tras el terminal del job."""

    def test_only_last_checkpoint_moves_earlier_and_gap_stays_valid(self):
        from qa import s_perf_run as r, s_perf_eval as e
        base = [100.0 + 5.0 * i for i in range(13)]
        out = r._final_cp_lead(base)
        self.assertEqual(out[0], base[0])
        self.assertAlmostEqual(base[-1] - out[-1], r.FINAL_CP_LEAD_S)
        for x, y in zip(out, out[1:]):
            gap_ms = (y - x) * 1000.0
            self.assertGreaterEqual(gap_ms, e.CP_GAP_MIN_MS)
            self.assertLessEqual(gap_ms, e.CP_GAP_MAX_MS)
            # cadencia de criaturas del evaluador: [4000, 6000] ms con holgura nominal
            self.assertGreaterEqual(gap_ms, 4500.0)
            self.assertLessEqual(gap_ms, 5500.0)
            self.assertGreaterEqual(y - x, r.SNAP_MIN_GAP_S)

    def test_short_lists_untouched(self):
        from qa import s_perf_run as r
        self.assertEqual(r._final_cp_lead([5.0]), [5.0])
        self.assertEqual(r._final_cp_lead([]), [])


class EnforceIntDivisionSpawnGridTests(unittest.TestCase):
    """Partida real S-perf 02:48: en Enforce `/` entre int da float: z = 7525 + (i / 10) * 2.5 derivaba 0,25 m por objeto
    (objeto 4 a 0,75 m de su spawn > 0,5 m) y el actor impar quedaba a 7,5 m en vez de 15 m. Se exige division exacta."""

    def test_spawn_grid_divisions_use_exact_multiples(self):
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "probe", "DayZSandbox_QA",
                         "scripts", "5_Mission", "DSBX_QA_X_Perf.c")
        with open(p, encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual(re.findall(r"\(\s*[ia]\s*/\s*\d+\s*\)\s*\*", src), [])
        for frag in ("((i - modI) / 10) * 2.5", "((i - modI) / 5) * 4.0", "((a - modI) / 2) * 15.0"):
            self.assertIn(frag, src)

    def test_exact_formula_matches_oracle_spawn_positions(self):
        from qa import s_perf_eval as e
        for i in range(40):
            modI = i % 10
            z = 7525.0 + float((i - modI) / 10) * 2.5
            self.assertAlmostEqual(z, e.spawn_pos_object(i)[2])
        for a in range(4):
            modI = a % 2
            self.assertAlmostEqual(7470.0 - float((a - modI) / 2) * 15.0, e.spawn_pos_actor(a)[2])
