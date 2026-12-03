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
    pages_n: int = 1,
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
    # The real DSBX_QA_Probe.HandleJobRead requires an INTEGER page_n in the
    # request (Probe.c:1540) and echoes it in the read; the request is part of
    # the evidence (Sol P1d H1), so the synthetic order carries it too.
    req = _pack_payload(scalars_str={"job": job_id}, scalars_num={"page_n": page_n})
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


def _is_row0(row: dict) -> bool:
    val = row.get("seq_n")
    return isinstance(val, (int, float)) and not isinstance(val, bool) and float(val) == 0.0


def _read_payload(rec: dict) -> dict | None:
    """Unpack a job_read record's packed read; None if it is not a payload."""
    try:
        return wire.unpack_payload({k: rec["read"][k] for k in wire.PAYLOAD_KEYS if k in rec["read"]})
    except Exception:
        return None


def _rewrite_read(rec: dict, n: dict, rows: list | None = None) -> None:
    """Repack a job_read response keeping its columns and (unless overridden) its rows."""
    rec["read"].update(_pack_payload(
        scalars_str=n["str"], scalars_num=n["num"],
        num_cols=list(n.get("ncol") or []), str_cols=list(n.get("scol") or []),
        row_dicts=n["rows"] if rows is None else rows,
    ))


def _rewrite_req_page(rec: dict, page_n, *, omit: bool = False) -> None:
    """Rewrite the job_read order's page_n (the probe requires an integer page_n)."""
    n = _read_payload(rec) or {"str": {}, "num": {}}
    job = (n.get("str") or {}).get("job", "")
    num = {} if omit else {"page_n": float(page_n)}
    rec["args"] = _pack_payload(scalars_str={"job": job}, scalars_num=num)
    rec["payload_req"] = rec["args"]


def _repaginate_terminal(recs: list[dict], size: int) -> list[dict]:
    """Replace the drain's terminal pages by chunks of `size` rows (H2 variants)."""
    done = [r for r in recs if r["verb"] == "job_read"
            and (_read_payload(r) or {}).get("str", {}).get("state") == "done"]
    if not done:
        return recs
    rows: list = []
    for r in done:
        rows.extend(_read_payload(r)["rows"])
    n0 = _read_payload(done[0])
    total = len(rows)
    pages = max(1, math.ceil(total / size))
    jid = (n0.get("str") or {}).get("job", "")
    start = n0["num"].get("start_tick_ms")
    marks = {k: n0["num"].get(k) for k in ("end_tick_ms", "onjobend_tick_ms", "released_tick_ms")}
    done_ids = {id(r) for r in done}
    out: list[dict] = []
    inserted = False
    for r in recs:
        if id(r) in done_ids:
            if not inserted:
                for p in range(pages):
                    out.append(_job_read_done(
                        jid, state="done", rows=rows[p * size:(p + 1) * size],
                        page_n=p, pages_n=pages, rows_total_n=total,
                        start_tick_ms=start, **marks,
                    ))
                inserted = True
            continue
        out.append(r)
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
    _ws_rec = _window_start_done(step, job_id=jid, **ws_kw)
    seg.append(_ws_rec)
    timed: list[tuple[float, dict]] = []
    for cp in range(n_snaps):
        sr = snap_rows(cp) if snap_rows else _build_snap_rows(step, cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
        cp_off = cp * 5000.0 if snap_ticks is None else snap_ticks[cp]
        rec = _snap_done(step, tick_ms=t0 + cp_off + snap_tick_shift, rows=sr, census_dynamic_n=census_dynamic_n,
                         frame=int(rows[min(int(cp_off // 1000), len(rows) - 1)]["frame"]) if rows else 5000)
        _snap_t = t0 + cp_off + snap_tick_shift
        if h_scale != 1.0:
            h = t0 + H_OFFSET_MS + cp_off * h_scale
            rec.update(issued_ms=h, ack_ms=h + 1.0, read_ms=h + 2.0, t_explicit=True)
            _snap_t = t0 + cp_off * h_scale
        timed.append((_snap_t, rec))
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
            prec = _job_read_done(jid, state="running", rows=_keep,
                                  rows_total_n=len(rows), pages_n=_pages_n,
                                  end_tick_ms=_poll_tick, onjobend_tick_ms=_poll_tick,
                                  released_tick_ms=_poll_tick,
                                  start_tick_ms=ws_kw["start_tick_ms"])
            timed.append((_poll_tick, prec))
            _k += 1
    timed.sort(key=lambda it: it[0])
    for _t, rec in timed:
        seg.append(rec)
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


class TestSPerfOffline(unittest.TestCase):
    """Offline tests for S-perf evaluator."""

    def setUp(self):
        self.maxDiff = None

    # ==========================================================================
    # PRF-01: server_preflight_and_modset_lock
    # ==========================================================================

    def test_prf01_healthy_preflight_passes(self):
        """Healthy preflight on server with canonical modset passes PRF-01."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [_preflight_done()]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "pass")

    def test_prf01_required_classes_csv_empty_fails(self):
        """Empty required_classes_csv on a done preflight fails PRF-01 (P1a)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            _write_part(part, [_preflight_done(req_required_classes_csv="")])
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")
            self.assertIn("required_classes_csv", _chk_detail(verdict, "PRF-01"))

    def test_prf01_required_classes_csv_truncated_fails(self):
        """Truncated required_classes_csv fails PRF-01 (P1a)."""
        tokens = CANONICAL_FIXTURE["required_classes_csv"].split(",")
        truncated = ",".join(tokens[:-2])
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            _write_part(part, [_preflight_done(req_required_classes_csv=truncated)])
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")
            self.assertIn("required_classes_csv", _chk_detail(verdict, "PRF-01"))

    def test_prf01_deliver_csv_empty_fails_even_if_enq_matches(self):
        """deliver.args CSV empty while enq still has the fixture list fails PRF-01 (P1b Sol 1)."""
        rec = _preflight_done()
        rec["deliver_args"] = _pack_payload(
            scalars_str={
                "expected_world": CANONICAL_WORLD,
                "required_classes_csv": "",
                "expected_modset_sig": CANONICAL_MODSET_SIG,
            },
            scalars_num={
                "center_x_m": CENTER_POS[0],
                "center_z_m": CENTER_POS[2],
                "clear_radius_m": CLEAR_RADIUS_M,
                "fix_weather_b": 1,
            },
        )
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([rec], td)
            self.assertEqual(_chk(v, "PRF-01"), "fail")
            self.assertIn("deliver required_classes_csv", _chk_detail(v, "PRF-01"))

    def test_prf01_fixture_csv_vs_nested_mismatch_is_inconcluso(self):
        """Loading a fixture whose CSV does not match required_classes is a load error."""
        with tempfile.TemporaryDirectory() as td:
            bad = dict(CANONICAL_FIXTURE)
            bad["required_classes_csv"] = ",".join(
                t for t in CANONICAL_FIXTURE["required_classes_csv"].split(",") if t != "SeaChest"
            )
            path = Path(td) / "bad_modset.json"
            path.write_text(json.dumps(bad), encoding="utf-8")
            part = Path(td) / "part"
            _write_part(part, [_preflight_done()])
            v = s_perf_eval.evaluate(part, modset_fixture_path=path)
            self.assertEqual(v["exit_code"], INCONCLUSO)
            self.assertTrue(any("required_classes_mismatch" in r for r in v["reasons"]))

    def test_prf01_required_classes_csv_extra_class_fails(self):
        """CSV with a class not in the fixture fails PRF-01 (P1a)."""
        extra = CANONICAL_FIXTURE["required_classes_csv"] + ",GhillieSuit_Tan"
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            _write_part(part, [_preflight_done(req_required_classes_csv=extra)])
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")
            self.assertIn("required_classes_csv", _chk_detail(verdict, "PRF-01"))

    def test_prf01_client_perf_done_fails(self):
        """Any perf_* verb completing as 'done' on client fails PRF-01 (E5)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _snap_done("fixture", peer="client"),  # violation
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")
            self.assertTrue(any("client role" in r for r in verdict["reasons"]))

    def test_prf01_modset_sig_mismatch_fails(self):
        """modset_sig in preflight result != canonical fixture fails PRF-01."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [_preflight_done(modset_sig="world=x;addons=y;patches_n=1")]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_prf01_world_mismatch_fails(self):
        """world_name != chernarusplus fails PRF-01."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [_preflight_done(world_name="livonia")]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_prf01_addons_csv_mismatch_fails(self):
        """loaded_addons_csv != canonical fails PRF-01."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [_preflight_done(loaded_addons_csv="DayZExpansion_HeavyQA,DayZSandbox_QA")]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_prf01_director_not_locked_fails(self):
        """director_allow_damage_b != 0 fails PRF-01."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [_preflight_done(director_allow_damage_b=1)]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_prf01_weather_not_fixed_fails(self):
        """Weather not frozen at 0.0 fails PRF-01."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [_preflight_done(overcast=0.5)]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_prf01_area_not_clean_fails(self):
        """Preflight with dynamic/foreign entities in radius fails PRF-01."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [_preflight_done(census_dynamic_n=1, census_foreign_n=1)]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_prf01_all_perf_done_carry_canonical_modset_sig(self):
        """Every server perf_* 'done' must carry modset_sig == canonical."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture", modset_sig="wrong-sig"),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_prf01_preflight_rejected_modset_mismatch_is_violation(self):
        """Preflight rejected with modset_mismatch (negative probe) counts as PRF-01 violation."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [_preflight_rejected(reason="modset_mismatch")]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_prf01_duplicate_op_id_fails(self):
        """Duplicate op_id in bridge.jsonl fails PRF-01."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            oid = "aaaaaaaa-1"
            bridge = [
                _preflight_done(op_id=oid),
                _step_apply_done("fixture", op_id=oid),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_prf01_non_monotonic_timestamps_fails(self):
        """Non-monotonic issued/ack/read timestamps fail PRF-01."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(op_id="a", issued_ms=100.0, ack_ms=50.0),  # ack < issued
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    # ==========================================================================
    # PRF-03: warmup_and_window_completeness
    # ==========================================================================

    def test_prf03_healthy_window_passes(self):
        """Complete 61-row window with correct warmup/span/deltas passes PRF-03."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture")
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                *_sampler_polls("job-1", rows, 10000.0),
                _job_read_done("job-1", rows=rows, end_tick_ms=101000.0, onjobend_tick_ms=101100.0, released_tick_ms=101200.0, start_tick_ms=10000.0),
                _job_free_done("job-1"),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "pass")

    def test_prf03_insufficient_rows_fails(self):
        """< 61 rows fails PRF-03 with insufficient_samples."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1", expected_rows_n=61)
            rows = _build_window_rows("fixture", n_rows=10)
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows_total_n=10, rows=rows),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "fail")
            self.assertTrue(any("insufficient_samples" in r for r in verdict["reasons"]))

    def test_prf03_warmup_too_short_fails(self):
        """Effective warmup < 30000 ms fails PRF-03."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1", start_tick_ms=40000.0, warmup_ms=30000.0)
            rows = _build_window_rows("fixture", start_tick_ms=45000.0)  # only 5000 ms warmup
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                *_sampler_polls("job-1", rows, 40000.0),
                _job_read_done("job-1", rows=rows, end_tick_ms=101000.0, onjobend_tick_ms=101100.0, released_tick_ms=101200.0, start_tick_ms=40000.0),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "fail")
            self.assertTrue(any("effective warmup" in r for r in verdict["reasons"]))

    def test_prf03_span_too_short_fails(self):
        """Window span < 60000 ms fails PRF-03."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1", start_tick_ms=40000.0, warmup_ms=30000.0)
            # Build 61 rows with 800ms intervals -> span = 48000ms < 60000ms
            rows = []
            tick = 70000.0
            frame = 4000.0
            dtsum = 0.0
            frame_increment = 51.0 * 0.8  # fps_counter * dt/1000
            for i in range(EXPECTED_WINDOW_ROWS):
                dt = 800.0
                tick += dt
                frame += frame_increment
                dtsum += dt
                spec = STEP_SPEC["fixture"]
                rows.append({
                    "seq_n": i,
                    "frame": int(round(frame)),
                    "tick_ms": round(tick, 1),
                    "dtsum_ms": round(dtsum, 1),
                    "avg_fps": 51.0,
                    "alive_roots_n": spec["roots_n"],
                    "alive_wardrobe_n": spec["children_n"],
                    "roam_disp_step_m": 0.07,
                    "roam_min_step_m": 0.07 if i >= 1 else 0.0,
                    "emote_active_actors_n": 1,
                    "emote_cb_cmd1101_actors_n": 1,
                    "creatures_moved_step_n": 13,
                    "creatures_min_step_m": 0.02 if i >= 1 else 0.0,
                })
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=101000.0, onjobend_tick_ms=101100.0, released_tick_ms=101200.0),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "fail")
            self.assertTrue(any("window span" in r for r in verdict["reasons"]))

    def test_prf03_non_increasing_frame_fails(self):
        """Non-increasing frame counter fails PRF-03."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture")
            rows[10]["frame"] = rows[9]["frame"]  # duplicate frame
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=101000.0, onjobend_tick_ms=101100.0, released_tick_ms=101200.0),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "fail")

    def test_prf03_non_increasing_dtsum_fails(self):
        """Non-increasing dtsum_ms fails PRF-03."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture")
            rows[10]["dtsum_ms"] = rows[9]["dtsum_ms"]  # duplicate dtsum
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=101000.0, onjobend_tick_ms=101100.0, released_tick_ms=101200.0),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "fail")

    def test_prf03_delta_t_out_of_bounds_fails(self):
        """Sample interval outside [500, 1500] ms fails PRF-03."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1", sample_step_ms=2000.0)
            rows = _build_window_rows("fixture")
            rows[1]["tick_ms"] = rows[0]["tick_ms"] + 2000.0  # 2s gap
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=101000.0, onjobend_tick_ms=101100.0, released_tick_ms=101200.0),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "fail")

    def test_prf03_missing_columns_fails(self):
        """Missing required WINDOW_NCOL columns fails PRF-03 (anti-fabrication)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture")
            del rows[0]["avg_fps"]  # missing column
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=101000.0, onjobend_tick_ms=101100.0, released_tick_ms=101200.0, bypass_wire_validation=True),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "fail")

    def test_prf03_job_lifecycle_order_fails(self):
        """Invalid job lifecycle marks (end > onjobend > released) fails PRF-03."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture")
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=101200.0, onjobend_tick_ms=101100.0, released_tick_ms=101000.0),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "fail")

    def test_prf03_non_done_terminal_is_technical_inconcluso(self):
        """Job ending in stopped/failed/expired -> INCONCLUSO (technical)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", state="failed", reason="crash", rows_total_n=0),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-03"), "missing")  # technical -> missing
            self.assertEqual(verdict["exit_code"], INCONCLUSO)

    # ==========================================================================
    # PRF-04: dual_source_fps_agreement
    # ==========================================================================

    def test_prf04_healthy_agreement_passes(self):
        """FPS sources within +-10% and clock drifts (dtsum and the core-credited harness clock) within tolerance pass PRF-04."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", fps=51.0), td)
            self.assertEqual(_chk(v, "PRF-04"), "pass", v["reasons"])

    def test_prf04_fps_disagreement_fails(self):
        """FPS sources > 10% apart fails PRF-04."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture", fps_mean=51.0, fps_counter=38.0)  # > 25% diff
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=131000.0, onjobend_tick_ms=131100.0, released_tick_ms=131200.0),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-04"), "fail")
            self.assertTrue(any("FPS disagreement" in r for r in verdict["reasons"]))

    def test_prf04_dtsum_drift_fails(self):
        """dtsum drift > 2% fails PRF-04."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1", start_tick_ms=40000.0)
            rows = _build_window_rows("fixture", start_tick_ms=70000.0)
            # Corrupt dtsum to create >2% drift
            for r in rows:
                r["dtsum_ms"] = r["tick_ms"] * 1.05  # 5% drift
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=131000.0, onjobend_tick_ms=131100.0, released_tick_ms=131200.0),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-04"), "fail")
            self.assertTrue(any("dtsum drift" in r for r in verdict["reasons"]))

    def test_prf04_harness_drift_fails(self):
        """Harness clock running 50 % faster than the server tick over the window (the equivalent
        interval credited by the core's bridge events) fails PRF-04."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", h_scale=1.5), td)
            self.assertEqual(_chk(v, "PRF-04"), "fail")
            self.assertTrue(any("harness clock drift" in r for r in v["reasons"]))

    def test_prf04_less_than_two_rows_missing(self):
        """< 2 rows or zero span -> missing (no division), not fail (N13)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture", n_rows=1)
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows_total_n=1, rows=rows),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-04"), "missing")

    # ==========================================================================
    # PRF-02: step_loads_and_continuous_activity
    # ==========================================================================

    def test_prf02_healthy_step_passes(self):
        """Complete step with correct counts, activity, actor orders and 13 window checkpoints passes PRF-02."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture"), td)
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"])

    def test_prf02_counts_mismatch_fails(self):
        """Observed counts != requested counts fails PRF-02."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture", alive_counts={"objects_alive_n": 19}),  # mismatch
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-02"), "fail")

    def test_prf02_invalid_spawn_flags_fails(self):
        """Wrong spawn flags fails PRF-02 (#11)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            # Use a custom step_apply with wrong flags
            bridge = [
                _preflight_done(),
                _bridge_record(
                    verb="perf_step_apply",
                    status="done",
                    req_payload=_pack_payload(
                        scalars_str={"step_id": "fixture"},
                        scalars_num={"objects_n": 20, "infected_n": 10, "animals_n": 3, "actors_n": 2, "wardrobe_per_actor_n": 5, "center_x_m": 7500.0, "center_z_m": 7500.0, "roam_radius_m": 6.0},
                    ),
                    res_payload=_pack_payload(
                        scalars_str={"step_id": "fixture", "modset_sig": CANONICAL_MODSET_SIG, "cleanup_status": "clean"},
                        scalars_num={
                            "objects_n": 20, "infected_n": 10, "animals_n": 3, "actors_n": 2, "wardrobe_per_actor_n": 5,
                            "objects_alive_n": 20, "infected_alive_n": 10, "animals_alive_n": 3, "actors_alive_n": 2,
                            "roots_alive_n": 35, "children_alive_n": 10, "entities_alive_n": 45,
                            "spawn_flags_obj_n": 999999,  # wrong
                            "spawn_flags_ai_n": SPAWN_FLAGS_AI,
                            "director_orig_allow_damage_b": 1, "director_allow_damage_b": 0,
                            "apply_cost_ms": 5.0, "tick_ms": 2000.0, "frame": 200,
                        },
                    ),
                ),
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-02"), "fail")

    def test_prf02_roam_min_step_below_threshold_fails(self):
        """roam_min_step_m < ROAM_MIN_STEP_M fails PRF-02 (Arbitraje N3)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture", roam_min_step=0.01)  # below 0.05
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=131000.0, onjobend_tick_ms=131100.0, released_tick_ms=131200.0),
            ]
            for cp in range(EXPECTED_SNAP_CHECKPOINTS):
                bridge.append(_snap_done("fixture", page_n=0, pages_n=1, tick_ms=70000.0 + cp * 5000.0, rows=_build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-02"), "fail")

    def test_prf02_emote_callback_inactive_fails(self):
        """emote actor without callback 1101 active fails PRF-02."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture", emote_cb1101=0)  # no callback 1101
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=131000.0, onjobend_tick_ms=131100.0, released_tick_ms=131200.0),
            ]
            for cp in range(EXPECTED_SNAP_CHECKPOINTS):
                bridge.append(_snap_done("fixture", page_n=0, pages_n=1, tick_ms=70000.0 + cp * 5000.0, rows=_build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-02"), "fail")

    def test_prf02_creature_min_step_below_threshold_fails(self):
        """creatures_min_step_m < CREATURES_MIN_STEP_M fails PRF-02."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture", creatures_min_step=0.001)  # below 0.01
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=131000.0, onjobend_tick_ms=131100.0, released_tick_ms=131200.0),
            ]
            for cp in range(EXPECTED_SNAP_CHECKPOINTS):
                bridge.append(_snap_done("fixture", page_n=0, pages_n=1, tick_ms=70000.0 + cp * 5000.0, rows=_build_snap_rows("fixture")))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-02"), "fail")

    def test_prf02_insufficient_checkpoints_fails(self):
        """< 13 perf_snap checkpoints fails PRF-02."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture")
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=131000.0, onjobend_tick_ms=131100.0, released_tick_ms=131200.0),
            ]
            for cp in range(5):  # only 5 checkpoints
                bridge.append(_snap_done("fixture", page_n=cp, pages_n=5, tick_ms=70000.0 + cp * 5000.0, rows=_build_snap_rows("fixture", cp_index=cp, total_cps=5)))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-02"), "fail")

    def test_prf02_quarter_trajectory_roam_fails(self):
        """Roam actor quarter displacement < 2.0 m fails PRF-02 (Arbitraje N7)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture")
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=131000.0, onjobend_tick_ms=131100.0, released_tick_ms=131200.0),
            ]
            # Build snapshots where roam actor barely moves
            for cp in range(EXPECTED_SNAP_CHECKPOINTS):
                snap_rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                # Modify roam actor position to be nearly stationary
                for r in snap_rows:
                    if r["kind_code_n"] == 4 and r["role_code_n"] == 1:
                        r["pos_x_m"] = 7508.0
                        r["pos_z_m"] = 7470.0
                        r["cum_disp_m"] = 0.0
                        r["wp_legs_n"] = 0
                bridge.append(_snap_done("fixture", page_n=0, pages_n=1, tick_ms=70000.0 + cp * 5000.0, rows=snap_rows))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-02"), "fail")

    def test_prf02_quarter_trajectory_emote_fails(self):
        """Emote actor < 1 completion per quarter fails PRF-02 (Arbitraje N5)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture")
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=131000.0, onjobend_tick_ms=131100.0, released_tick_ms=131200.0),
            ]
            for cp in range(EXPECTED_SNAP_CHECKPOINTS):
                snap_rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                for r in snap_rows:
                    if r["kind_code_n"] == 4 and r["role_code_n"] == 2:
                        r["emote_completions_n"] = 0  # no completions
                bridge.append(_snap_done("fixture", page_n=0, pages_n=1, tick_ms=70000.0 + cp * 5000.0, rows=snap_rows))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-02"), "fail")

    def test_prf02_census_mismatch_fails(self):
        """Independent census != registered alive fails PRF-02 (N8)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-1")
            rows = _build_window_rows("fixture")
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-1", rows=rows, end_tick_ms=131000.0, onjobend_tick_ms=131100.0, released_tick_ms=131200.0),
            ]
            for cp in range(EXPECTED_SNAP_CHECKPOINTS):
                snap_rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                bridge.append(_snap_done("fixture", page_n=0, pages_n=1, tick_ms=70000.0 + cp * 5000.0, census_dynamic_n=999, rows=snap_rows))  # mismatch
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-02"), "fail")

    # ==========================================================================
    # PRF-05: floor_and_combined_budget_derivation
    # ==========================================================================

    def test_prf05_fixture_below_floor_fails_immediately(self):
        """fixture step with fps_window_mean <= 35.0 fails PRF-05 immediately."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", fps=30.0), td)
            self.assertEqual(_chk(v, "PRF-05"), "fail")
            self.assertTrue(any("below floor" in r for r in v["reasons"]))

    def test_prf05_base_below_floor_fails_immediately(self):
        """base step with fps_window_mean <= 35.0 fails PRF-05 immediately."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("base", fps=30.0), td)
            self.assertEqual(_chk(v, "PRF-05"), "fail")

    def test_prf05_measured_profile_classes_from_observed_preflight(self):
        """measured_profile.classes is projected from the done preflight CSV (P1b honest)."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(negatives=False), td)
            self.assertEqual(_chk(v, "PRF-01"), "pass", v["reasons"])
            self.assertEqual(_chk(v, "PRF-05"), "pass", v["reasons"])
            observed = set(CANONICAL_FIXTURE["required_classes_csv"].split(","))
            projected = s_perf_eval._measured_classes_from_observed(
                CANONICAL_FIXTURE["required_classes"], observed
            )
            self.assertEqual(v["metrics"]["certified_budget"]["measured_profile"]["classes"], projected)
            self.assertEqual(projected, CANONICAL_FIXTURE["required_classes"])
            infected = CANONICAL_FIXTURE["required_classes"]["infected"]
            cut_obs = observed - {infected}
            cut = s_perf_eval._measured_classes_from_observed(
                CANONICAL_FIXTURE["required_classes"], cut_obs
            )
            self.assertNotIn("infected", cut)
            self.assertNotEqual(cut, CANONICAL_FIXTURE["required_classes"])
            calls: list = []
            real = s_perf_eval._measured_classes_from_observed

            def _wrap(rc, obs):
                calls.append(set(obs))
                return real(rc, obs)

            with mock.patch.object(s_perf_eval, "_measured_classes_from_observed", _wrap):
                v2 = _eval_records(_full_run(negatives=False), td, "proj")
            self.assertTrue(calls, "projection helper was not used")
            self.assertEqual(
                v2["metrics"]["certified_budget"]["measured_profile"]["classes"],
                real(CANONICAL_FIXTURE["required_classes"], calls[0]),
            )

    def test_prf05_measured_profile_uses_projection_return_excluding_class(self):
        """Discarding the projection return cannot keep the fixture classes (P1c bonus)."""
        with tempfile.TemporaryDirectory() as td:
            real = s_perf_eval._measured_classes_from_observed

            def _exclude_infected(rc, obs):
                projected = real(rc, obs)
                return {k: v for k, v in projected.items() if k != "infected"}

            with mock.patch.object(
                s_perf_eval, "_measured_classes_from_observed", _exclude_infected
            ):
                v = _eval_records(_full_run(negatives=False), td, "proj_cut")
            classes = v["metrics"]["certified_budget"]["measured_profile"]["classes"]
            self.assertNotIn("infected", classes)
            self.assertNotEqual(classes, CANONICAL_FIXTURE["required_classes"])

    def test_prf01_observed_item_class_not_in_fixture_fails(self):
        """act_observe item_class outside the fixture class lock fails PRF-01 (P1b)."""
        recs = [_preflight_done()] + _act_done()
        for r in recs:
            if r["verb"] == "act_observe":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                for row in n["rows"]:
                    if row.get("item_class") == "Jeans_Blue":
                        row["item_class"] = "GhillieSuit_Tan"
                r["read"].update(_pack_payload(
                    scalars_str=n["str"], scalars_num=n["num"],
                    num_cols=list(n.get("ncol") or []), str_cols=list(n.get("scol") or []),
                    row_dicts=n["rows"],
                ))
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-01"), "fail")
            self.assertIn("not in fixture required_classes", _chk_detail(v, "PRF-01"))

    def test_prf05_k_star_derivation_certified_budget(self):
        """k* derivation exports certified_budget metrics when all 4 steps valid (k*=3)."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(negatives=False), td)
            self.assertEqual(_chk(v, "PRF-05"), "pass", v["reasons"])
            cb = v["metrics"]["certified_budget"]
            self.assertEqual(cb["certified_step_id"], "inc2")
            self.assertEqual(cb["certified_step_index"], 3)
            self.assertEqual(cb["floor_fps"], 35.0)
            self.assertEqual(cb["measured_profile"]["classes"], CANONICAL_FIXTURE["required_classes"])

    def test_prf05_k_star_2_when_inc1_above_floor(self):
        """k* = 2 when fixture and inc1 > 35.0 but inc2 <= 35.0."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(fps={"inc2": 30.0}, negatives=False, budget_step="inc1"), td)
            self.assertEqual(_chk(v, "PRF-05"), "pass", v["reasons"])
            cb = v["metrics"]["certified_budget"]
            self.assertEqual((cb["certified_step_id"], cb["certified_step_index"]), ("inc1", 2))

    def test_prf05_missing_budget_check_at_cap_fails(self):
        """Missing accepted perf_budget_check at certified cap fails PRF-05."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(negatives=False, budget_step=None), td)
            self.assertEqual(_chk(v, "PRF-05"), "fail")
            self.assertTrue(any("missing accepted perf_budget_check" in r for r in v["reasons"]))

    # ==========================================================================
    # PRF-06: negative_guards_and_clean_teardown
    # ==========================================================================

    def test_prf06_n5_all_8_subcases_required(self):
        """All 8 N5 subcases must be present and rejected with exact reasons."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
            ]
            # Only 7 of 8 budget checks
            for reason in list(N5_REQUIRED_REASONS)[:-1]:
                bridge.append(_budget_check_done(accepted=False, violation_path=reason))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-06"), "fail")

    def test_prf06_n5_wrong_reason_fails(self):
        """Budget check with excess but wrong rejection reason fails PRF-06."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                _budget_check_done(accepted=False, violation_path="budget_exceeded:objects"),
                _budget_check_done(accepted=False, violation_path="budget_exceeded:infected"),
                _budget_check_done(accepted=False, violation_path="budget_exceeded:animals"),
                _budget_check_done(accepted=False, violation_path="budget_exceeded:actors"),
                _budget_check_done(accepted=False, violation_path="budget_exceeded:wardrobe_per_actor"),
                _budget_check_done(accepted=False, violation_path="budget_exceeded:children_total"),
                _budget_check_done(accepted=False, violation_path="budget_exceeded:combined_roots"),
                _budget_check_done(accepted=False, violation_path="budget_exceeded:wrong_reason"),  # wrong
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-06"), "fail")

    def test_prf06_n2_client_rejection_required(self):
        """N2: client perf_snap must be rejected with wrong_role:client."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
            ]
            for reason in N5_REQUIRED_REASONS:
                bridge.append(_budget_check_done(accepted=False, violation_path=reason))
            # Missing N2
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-06"), "fail")

    def test_prf06_n1a_single_sample_rejected_and_freed(self):
        """N1a: 1-row window must be rejected as insufficient_samples and freed."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            ws = _window_start_done("fixture", job_id="job-n1a", expected_rows_n=1, warmup_ms=0, duration_ms=1000)
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
                ws,
                _job_read_done("job-n1a", rows_total_n=1, rows=_build_window_rows("fixture", n_rows=1)),
                # Missing job_free
            ]
            for reason in N5_REQUIRED_REASONS:
                bridge.append(_budget_check_done(accepted=False, violation_path=reason))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-06"), "fail")
            self.assertTrue(any("N1a" in r and "freed" in r for r in verdict["reasons"]))

    def test_prf06_n1b_modset_mismatch_rejection(self):
        """N1b: perf_window_start with wrong modset_sig must be rejected modset_mismatch."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
            ]
            for reason in N5_REQUIRED_REASONS:
                bridge.append(_budget_check_done(accepted=False, violation_path=reason))
            # Missing N1b
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-06"), "fail")

    def test_prf06_n4_area_not_clear_rejection(self):
        """N4: preflight with foreign entity must reject area_not_clear."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
            ]
            for reason in N5_REQUIRED_REASONS:
                bridge.append(_budget_check_done(accepted=False, violation_path=reason))
            # Missing N4
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-06"), "fail")

    def test_prf06_n6_foreign_cargo_partial_cleanup(self):
        """N6: foreign cargo in SeaChest + garment preserves actor ancestor."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
            ]
            for reason in N5_REQUIRED_REASONS:
                bridge.append(_budget_check_done(accepted=False, violation_path=reason))
            # N6 injection
            bridge.append(_snap_done("fixture", inject_foreign_cargo_b=1, foreign_injected_b=1, census_foreign_n=2, rows=_build_snap_rows("fixture", foreign_content_b=1, actor_foreign_idx=STEP_SPEC["fixture"]["objects_n"])))
            # Cleanup partial
            bridge.append(_step_apply_done("cleanup", cleanup_status="partial_foreign_content", requested_counts={c: 0 for c in ("objects_n", "infected_n", "animals_n", "actors_n", "wardrobe_per_actor_n")}, alive_counts={"objects_alive_n": 1, "infected_alive_n": 0, "animals_alive_n": 0, "actors_alive_n": 1, "roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3}, director_orig_allow_damage_b=1, director_allow_damage_b=1, skipped_foreign_containers_n=2, preserved_ancestors_n=1))
            # Cleanup snap
            bridge.append(_snap_done("fixture", tick_ms=80000.0, counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3}, census_foreign_n=2, director_allow_damage_b=1, director_orig_allow_damage_b=1, rows=_build_snap_rows("fixture")[:2]))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            # N1a, N1b, N2, N4 and the post-N5 snapshot are absent: PRF-06 cannot pass
            self.assertNotEqual(_chk(verdict, "PRF-06"), "pass")
            self.assertNotEqual(verdict["exit_code"], PASA)

    def test_prf06_n1_n5_invariance_before_n6(self):
        """Census invariance must hold between N1-N5 battery and N6 (N10)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(),
                _step_apply_done("fixture"),
            ]
            # Pre-N5 snapshot (checkpoint)
            bridge.append(_snap_done("fixture", page_n=0, pages_n=1, tick_ms=70000.0, rows=_build_snap_rows("fixture", cp_index=0, total_cps=EXPECTED_SNAP_CHECKPOINTS)))
            for reason in N5_REQUIRED_REASONS:
                bridge.append(_budget_check_done(accepted=False, violation_path=reason))
            # Add N2, N1a, N1b, N4
            bridge.append(_snap_rejected("fixture", peer="client"))
            ws_n1a = _window_start_done("fixture", job_id="job-n1a", expected_rows_n=1, warmup_ms=0, duration_ms=1000)
            bridge.append(ws_n1a)
            bridge.append(_job_read_done("job-n1a", rows_total_n=1, rows=_build_window_rows("fixture", n_rows=1)))
            bridge.append(_job_free_done("job-n1a"))
            bridge.append(_window_start_rejected("fixture", req_expected_modset_sig="wrong"))
            bridge.append(_preflight_rejected(reason="area_not_clear"))
            # Post-N5, pre-N6 snapshot (for census invariance check) - DIFFERENT census to test invariance check
            bridge.append(_snap_done("fixture", page_n=0, pages_n=1, tick_ms=75000.0, census_dynamic_n=999, rows=_build_snap_rows("fixture", cp_index=13, total_cps=EXPECTED_SNAP_CHECKPOINTS)))
            # N6 injection with foreign cargo
            bridge.append(_snap_done("fixture", inject_foreign_cargo_b=1, foreign_injected_b=1, census_foreign_n=2, census_dynamic_n=999, rows=_build_snap_rows("fixture", foreign_content_b=1)))
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-06"), "fail")
            self.assertTrue(any("census invariance broken" in r for r in verdict["reasons"]))

    def test_prf06_full_negative_battery_passes(self):
        """Complete negative battery (N1a, N1b, N2, N4, N5x8 anchored to the certified cap, N6 with
        identities and closure) with invariance passes PRF-06 on an honest full run."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(), td)
            self.assertEqual(_chk(v, "PRF-06"), "pass", v["reasons"])

# ==============================================================================
# Honest full run and the format of the evidence (real core event log)
# ==============================================================================

class TestHonestRun(unittest.TestCase):
    def test_full_honest_run_is_pasa(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(), td)
            self.assertEqual(v["exit_code"], PASA, v["reasons"])
            self.assertEqual(set(_statuses(v).values()), {"pass"}, v["reasons"])
            cb = v["metrics"]["certified_budget"]
            self.assertEqual((cb["certified_step_id"], cb["certified_step_index"]), ("inc2", 3))

    def test_verdict_uses_the_core_check_list_format(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(), td)
            self.assertIsInstance(v["checks"], list)
            self.assertEqual([c["id"] for c in v["checks"]], list(s_perf_eval.CHECK_IDS))
            self.assertTrue(all(set(c) == {"detail", "id", "status"} for c in v["checks"]))

    def test_op_id_rename_is_invariant_on_a_full_run(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            v1 = _eval_records(recs, td, "a")
            ren = {}
            recs2 = []
            for r in recs:
                r = dict(r)
                r["op_id"] = ren.setdefault(r["op_id"], f"{'%016x' % (len(ren) + 7)}-{len(ren) + 1}")
                recs2.append(r)
            v2 = _eval_records(recs2, td, "b")
            self.assertEqual(_statuses(v1), _statuses(v2))
            self.assertEqual(v1["exit_code"], v2["exit_code"])

    def test_fixture_only_floor_breaks_run_before_f1(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(fps={"fixture": 31.4}, budget_step=None, negatives=False), td)
            self.assertEqual(_chk(v, "PRF-05"), "fail")
            self.assertIn("below floor", _chk_detail(v, "PRF-05"))


class TestEvidenceFormat(unittest.TestCase):
    """The evaluator only reads what the core's bridge wrote (enq / deliver / result)."""

    def _events(self):
        return _records_to_events(_full_run(negatives=False, steps=("fixture",)))

    def _eval_events(self, td, events):
        part = Path(td) / "part"
        (part / "samples").mkdir(parents=True)
        _write_jsonl(part / "samples" / "bridge.jsonl", events)
        return s_perf_eval.evaluate(part)

    def test_premerged_records_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            v = self._eval_events(td, [r for r in _full_run(negatives=False, steps=("fixture",))])
            self.assertEqual(_chk(v, "PRF-01"), "fail")
            self.assertIn("not a bridge event", _chk_detail(v, "PRF-01"))

    def test_result_without_deliver_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            ev = [e for e in self._events() if not (e["ev"] == "deliver" and e["verb"] == "perf_step_apply")]
            v = self._eval_events(td, ev)
            self.assertEqual(_chk(v, "PRF-01"), "fail")
            self.assertIn("result without deliver", " ".join(v["reasons"]))

    def test_result_without_enq_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            ev = [e for e in self._events() if not (e["ev"] == "enq" and e["verb"] == "perf_preflight")]
            v = self._eval_events(td, ev)
            self.assertEqual(_chk(v, "PRF-01"), "fail")
            self.assertIn("without enq", " ".join(v["reasons"]))

    def test_duplicate_enq_op_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            ev = self._events()
            ev.append(dict(ev[0]))
            v = self._eval_events(td, ev)
            self.assertEqual(_chk(v, "PRF-01"), "fail")
            self.assertIn("duplicate op_id", _chk_detail(v, "PRF-01") + " ".join(v["reasons"]))

    def test_lost_and_expired_ops_are_inconcluso_not_pass(self):
        with tempfile.TemporaryDirectory() as td:
            all_ev = self._events()
            lost_ops = {e["op_id"] for e in all_ev if e["ev"] == "enq" and e["verb"] == "perf_step_apply"}
            ev = [e for e in all_ev if not (e["ev"] == "result" and e["op_id"] in lost_ops)]
            ev += [{"ev": "lost", "t_ms": 9.0e6, "op_id": o} for o in lost_ops]
            v = self._eval_events(td, ev)
            self.assertEqual(v["exit_code"], INCONCLUSO)

    def test_empty_traffic_cannot_pass(self):
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            (part / "samples").mkdir(parents=True)
            _write_jsonl(part / "samples" / "bridge.jsonl", [{"ev": "hello", "t_ms": 1.0, "peer": "server", "http": 200}])
            v = s_perf_eval.evaluate(part)
            self.assertNotEqual(v["exit_code"], PASA)
            self.assertEqual(set(_statuses(v).values()), {"missing"})


# ==============================================================================
# E9 anti-fabrication negatives: each must give FALLA or INCONCLUSO FOR ITS REASON
# ==============================================================================

class TestE9AntiFabrication(unittest.TestCase):
    def _fixture_run(self, td, *, rows=None, apply_rec=None, snap_rows=None, census=None, ws_kwargs=None, fps=None):
        bridge = [_preflight_done()] + _step_segment(
            "fixture", rows=rows, apply_rec=apply_rec, snap_rows=snap_rows,
            census_dynamic_n=census, ws_kwargs=ws_kwargs, fps=fps)
        return _eval_records(bridge, td)

    def test_baseline_fixture_only_is_clean(self):
        with tempfile.TemporaryDirectory() as td:
            v = self._fixture_run(td)
            self.assertEqual({k: v for k, v in _statuses(v).items() if k in ("PRF-01", "PRF-02", "PRF-03", "PRF-04")},
                             {"PRF-01": "pass", "PRF-02": "pass", "PRF-03": "pass", "PRF-04": "pass"}, v["reasons"])

    def test_fixed_fps_disagrees_with_frame_counter(self):
        """avg_fps pinned to a round value while frame/tick_ms say 51 fps: PRF-04 recomputes from raw."""
        with tempfile.TemporaryDirectory() as td:
            rows = _build_window_rows("fixture", fps_mean=60.0, fps_counter=51.0)
            for r in rows:
                r["avg_fps"] = 60.0
            v = self._fixture_run(td, rows=rows)
            self.assertEqual(_chk(v, "PRF-04"), "fail")
            self.assertIn("FPS disagreement", _chk_detail(v, "PRF-04"))
            self.assertNotEqual(v["exit_code"], PASA)

    def test_fixed_fps_with_frozen_counters(self):
        """frame constant and dtsum 0 (a label, not a measurement): rejected as non-advancing."""
        with tempfile.TemporaryDirectory() as td:
            rows = _build_window_rows("fixture")
            for r in rows:
                r["avg_fps"], r["frame"], r["dtsum_ms"] = 60.0, 1000, 0.0
            v = self._fixture_run(td, rows=rows)
            self.assertEqual(_chk(v, "PRF-03"), "fail")
            self.assertIn("non-increasing frame or dtsum_ms", _chk_detail(v, "PRF-03"))
            self.assertEqual(_chk(v, "PRF-04"), "fail")

    def test_dtsum_that_does_not_follow_the_tick_clock(self):
        with tempfile.TemporaryDirectory() as td:
            rows = _build_window_rows("fixture")
            for i, r in enumerate(rows):
                r["dtsum_ms"] = round(i * 700.0, 1)
            v = self._fixture_run(td, rows=rows)
            self.assertEqual(_chk(v, "PRF-04"), "fail")
            self.assertIn("dtsum drift", _chk_detail(v, "PRF-04"))

    def test_observed_counts_missing_are_not_replaced_by_the_requested_echo(self):
        """The apply result only echoes the order (no *_alive_n): there is no observation."""
        with tempfile.TemporaryDirectory() as td:
            spec = STEP_SPEC["fixture"]
            rec = _step_apply_done("fixture")
            res = dict(rec["read"])
            nums = {k: v for k, v in wire.unpack_payload({k: res[k] for k in wire.PAYLOAD_KEYS})["num"].items()
                    if not k.endswith("_alive_n")}
            strs = wire.unpack_payload({k: res[k] for k in wire.PAYLOAD_KEYS})["str"]
            repacked = _pack_payload(scalars_str=strs, scalars_num=nums)
            rec["read"].update(repacked)
            v = self._fixture_run(td, apply_rec=rec)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("count mismatch", _chk_detail(v, "PRF-02"))
            self.assertIn("alive=None", " ".join(v["reasons"]))

    def test_observed_counts_copied_from_the_order_but_world_has_fewer_entities(self):
        """apply says 45/45 alive (copied from the order); the raw per-entity rows list 34 roots."""
        with tempfile.TemporaryDirectory() as td:
            def snaps(cp):
                rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                return rows[:-1]
            v = self._fixture_run(td, snap_rows=snaps)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("snap row count", _chk_detail(v, "PRF-02"))

    def test_census_sees_an_unregistered_entity(self):
        """Independent census = registered + 1 (an entity created without registering)."""
        with tempfile.TemporaryDirectory() as td:
            v = self._fixture_run(td, census=STEP_SPEC["fixture"]["roots_n"] + 1)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("census_dynamic_n", _chk_detail(v, "PRF-02"))

    def test_census_misses_a_registered_entity(self):
        """Independent census = registered - 1 (a registered entity secretly destroyed)."""
        with tempfile.TemporaryDirectory() as td:
            v = self._fixture_run(td, census=STEP_SPEC["fixture"]["roots_n"] - 1)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("census_dynamic_n", _chk_detail(v, "PRF-02"))

    def test_census_mirrors_a_registry_that_lost_entities(self):
        """Registry AND census both report 34 (census copied from the registry): the spec says 35."""
        with tempfile.TemporaryDirectory() as td:
            def snaps(cp):
                return _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)[:-1]
            rec_snap = lambda cp: snaps(cp)
            bridge = [_preflight_done()] + _step_segment("fixture", snap_rows=rec_snap, census_dynamic_n=34)
            bridge = [b for b in bridge]
            for b in bridge:
                if b["verb"] == "perf_snap":
                    n = wire.unpack_payload({k: b["read"][k] for k in wire.PAYLOAD_KEYS})
                    n["num"]["roots_alive_n"] = 34
                    b["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL),
                                                    row_dicts=n["rows"]))
            v = _eval_records(bridge, td)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("roots_alive_n=34", _chk_detail(v, "PRF-02"))

    def test_duplicate_window_row(self):
        with tempfile.TemporaryDirectory() as td:
            rows = _build_window_rows("fixture")
            rows[10] = dict(rows[9])
            v = self._fixture_run(td, rows=rows)
            self.assertEqual(_chk(v, "PRF-03"), "fail")
            self.assertIn("duplicate window row seq_n=9", _chk_detail(v, "PRF-03") + " ".join(v["reasons"]))

    def test_duplicate_snapshot_is_not_a_new_checkpoint(self):
        """The same snapshot (same tick_ms) pasted 13 times does not cover the window."""
        with tempfile.TemporaryDirectory() as td:
            bridge = [_preflight_done()] + _step_segment("fixture")
            snaps = [b for b in bridge if b["verb"] == "perf_snap"]
            first_tick = 41000.0
            for b in snaps:
                n = wire.unpack_payload({k: b["read"][k] for k in wire.PAYLOAD_KEYS})
                n["num"]["tick_ms"] = first_tick
                b["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL),
                                                row_dicts=n["rows"]))
            v = _eval_records(bridge, td)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("non-increasing checkpoint tick_ms", " | ".join(v["reasons"]))

    def test_snapshots_bunched_in_a_few_seconds_do_not_cover_the_window(self):
        with tempfile.TemporaryDirectory() as td:
            bridge = [_preflight_done()] + _step_segment("fixture")
            for i, b in enumerate([b for b in bridge if b["verb"] == "perf_snap"]):
                n = wire.unpack_payload({k: b["read"][k] for k in wire.PAYLOAD_KEYS})
                n["num"]["tick_ms"] = 41000.0 + i * 100.0
                b["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL),
                                                row_dicts=n["rows"]))
            v = _eval_records(bridge, td)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("checkpoint tick_ms spacing", _chk_detail(v, "PRF-02"))

    def test_client_fps_is_not_server_fps(self):
        with tempfile.TemporaryDirectory() as td:
            ws_client = _window_start_done("fixture", job_id="job-client")
            ws_client["peer"] = ws_client["target_inst"] = "client"
            bridge = [_preflight_done(), _step_apply_done("fixture"), ws_client,
                      _snap_done("fixture", peer="client", avg_fps_now=60.0)]
            v = _eval_records(bridge, td)
            self.assertEqual(_chk(v, "PRF-01"), "fail")
            self.assertIn("on client role", " ".join(v["reasons"]))
            self.assertEqual(v["exit_code"], FALLA)

    def test_expected_seal_instead_of_observed(self):
        with tempfile.TemporaryDirectory() as td:
            rec = _step_apply_done("fixture", modset_sig=CANONICAL_MODSET_SIG)
            pre = _preflight_done(modset_sig=CANONICAL_MODSET_SIG, loaded_addons_csv="DayZExpansion_HeavyQA,DayZSandbox_QA")
            v = _eval_records([pre, rec], td)
            self.assertEqual(_chk(v, "PRF-01"), "fail")
            self.assertIn("loaded_addons_csv", " ".join(v["reasons"]))
            v2 = _eval_records([_preflight_done(), _step_apply_done("fixture", modset_sig="not-the-observed-seal")], td, "p2")
            self.assertEqual(_chk(v2, "PRF-01"), "fail")
            self.assertIn("modset_sig", _chk_detail(v2, "PRF-01"))

    def test_expected_seal_with_wrong_patch_count(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done(cfg_patches_total_n=CANONICAL_PATCHES_N + 1)], td)
            self.assertEqual(_chk(v, "PRF-01"), "fail")
            self.assertIn("cfg_patches_total_n", " ".join(v["reasons"]))

    def test_two_perf_sampler_jobs_at_once(self):
        with tempfile.TemporaryDirectory() as td:
            rows = _build_window_rows("fixture")
            bridge = [_preflight_done(), _step_apply_done("fixture"),
                      _window_start_done("fixture", job_id="job-1"),
                      _window_start_done("fixture", job_id="job-2"),
                      _job_read_done("job-1", rows=rows, rows_total_n=61, **_window_marks(rows)),
                      _job_read_done("job-2", rows=rows, rows_total_n=61, **_window_marks(rows))]
            v = _eval_records(bridge, td)
            self.assertEqual(_chk(v, "PRF-03"), "fail")
            self.assertIn("concurrent perf_sampler job", _chk_detail(v, "PRF-03"))

    def test_sequential_sampler_jobs_are_fine(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(negatives=False, steps=("base", "fixture")), td)
            self.assertNotIn("concurrent", " ".join(v["reasons"]))

    def test_n1a_job_must_be_freed_with_job_free(self):
        with tempfile.TemporaryDirectory() as td:
            seg = [r for r in _negatives_segment() if not (r["verb"] == "job_free")]
            v = _eval_records(_full_run(negatives=False) + seg, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("not freed with job_free", " ".join(v["reasons"]))

    def test_post_n5_snapshot_with_changed_census_breaks_invariance(self):
        """N1-N5 must leave the census untouched: the post-N5 snapshot (taken BEFORE N6) differs."""
        with tempfile.TemporaryDirectory() as td:
            seg = _negatives_segment(post_census_dynamic_n=999)
            v = _eval_records(_full_run(negatives=False) + seg, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("census invariance broken on census_dynamic_n", " ".join(v["reasons"]))

    def test_n6_snapshot_census_cannot_stand_in_for_the_post_n5_one(self):
        """A 999 census only on the N6 injection snapshot does not matter (N6 closes separately),
        but dropping the post-N5 snapshot means N1-N5 invariance was never shown."""
        with tempfile.TemporaryDirectory() as td:
            seg = _negatives_segment()
            n5_end = max(i for i, r in enumerate(seg) if r["verb"] == "perf_preflight")
            post = next(i for i, r in enumerate(seg) if r["verb"] == "perf_snap" and r["peer"] == "server")
            del seg[post]
            v = _eval_records(_full_run(negatives=False) + seg, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")

    def test_evaluator_is_blind_to_mutant_names(self):
        from tests import test_probe_static
        self.assertEqual(test_probe_static.check_12_blind_evaluators(QA_DIR), [])


# ==============================================================================
# Technical failures (N12): INCONCLUSO, never PASA or FALLA by themselves
# ==============================================================================

class TestTechnical(unittest.TestCase):
    def _with_state(self, td, state, tech=None):
        rows = _build_window_rows("fixture")
        seg = _step_segment("fixture", read_kwargs={"state": state}, rows=rows)
        part = Path(td) / "part"
        _write_part(part, [_preflight_done()] + seg)
        if tech:
            (part / "samples" / "technical.json").write_text(json.dumps(tech), encoding="utf-8")
        return s_perf_eval.evaluate(part)

    def test_expired_job_is_technical_inconcluso(self):
        with tempfile.TemporaryDirectory() as td:
            v = self._with_state(td, "expired")
            self.assertEqual(v["exit_code"], INCONCLUSO)
            self.assertNotEqual(_chk(v, "PRF-03"), "pass")
            self.assertIn("technical", " ".join(v["reasons"]))

    def test_technical_json_blocks_a_pass(self):
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            _write_part(part, _full_run())
            (part / "samples" / "technical.json").write_text(json.dumps({"reason": "cleanup_incomplete"}), encoding="utf-8")
            v = s_perf_eval.evaluate(part)
            self.assertEqual(v["exit_code"], INCONCLUSO)
            self.assertIn("technical: cleanup_incomplete", v["reasons"])


# ==============================================================================
# Mutants (brief section 7): the literal injection, must_fail_checks == "fail"
# ==============================================================================

def _fixture_only(**seg_kw) -> list[dict]:
    return [_preflight_done()] + _step_segment("fixture", **seg_kw)


def _snap_rows_with(transform):
    def make(cp):
        rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
        return transform(cp, rows)
    return make


def _roam(rows):
    return [r for r in rows if r["kind_code_n"] == 4 and r["role_code_n"] == 1]


def _mutant_records(name: str) -> list[dict]:
    if name == "client_fps":
        # perf_snap to the client with the injection; the client answers `done` with ITS fps
        return [_preflight_done(), _step_apply_done("fixture"), _snap_done("fixture", peer="client", avg_fps_now=60.0)]

    if name == "idle_actor":
        # fixture with roam speed 0: no displacement in any second, positions frozen, no patrol legs
        rows = _build_window_rows("fixture", roam_min_step=0.0)
        for r in rows:
            r["roam_disp_step_m"] = 0.0
        frozen = {}

        def tf(cp, snap):
            for r in _roam(snap):
                if cp == 0:
                    frozen[r["entity_idx_n"]] = (r["pos_x_m"], r["pos_z_m"])
                r["pos_x_m"], r["pos_z_m"] = frozen[r["entity_idx_n"]]
                r["wp_legs_n"], r["cum_disp_m"] = 0, 0.0
            return snap
        return _fixture_only(rows=rows, snap_rows=_snap_rows_with(tf))

    if name == "pending_emote":
        # emote requested but the callback 1101 never starts: pending, not playing, no callback id
        rows = _build_window_rows("fixture", emote_active=0, emote_cb1101=0)

        def tf(cp, snap):
            for r in snap:
                if r["kind_code_n"] == 4 and r["role_code_n"] == 2:
                    r.update(emote_playing_b=0, emote_pending_b=1, emote_cb_id_n=0, emote_cb_state_n=0,
                             emote_active_ticks_n=0, emote_completions_n=0)
            return snap
        return _fixture_only(rows=rows, snap_rows=_snap_rows_with(tf))

    if name == "early_burst_idle":
        # activity only during the first 10 s (cp 0..2); everything frozen afterwards
        rows = _build_window_rows("fixture")
        for i, r in enumerate(rows):
            if i > 10:
                r.update(roam_min_step_m=0.0, roam_disp_step_m=0.0, creatures_min_step_m=0.0, creatures_moved_step_n=0,
                         emote_active_actors_n=0, emote_cb_cmd1101_actors_n=0)
        ref: dict = {}

        def tf(cp, snap):
            for r in snap:
                if r["kind_code_n"] == 1:
                    continue
                key = r["entity_idx_n"]
                if cp <= 2:
                    ref[key] = dict(r)
                else:
                    frozen = ref[key]
                    for f in ("pos_x_m", "pos_z_m", "wp_legs_n", "cum_disp_m", "emote_active_ticks_n", "emote_completions_n"):
                        r[f] = frozen[f]
                    if r["role_code_n"] == 2:
                        r.update(emote_playing_b=0, emote_cb_state_n=0)
            return snap
        return _fixture_only(rows=rows, snap_rows=_snap_rows_with(tf))

    if name == "burst_per_quarter":
        # ~2 s of activity at the start of each 15 s quarter, stillness the rest (N7)
        rows = _build_window_rows("fixture")
        for i, r in enumerate(rows):
            if i % 15 >= 2:
                r.update(roam_min_step_m=0.0, roam_disp_step_m=0.0, creatures_min_step_m=0.0, creatures_moved_step_n=0,
                         emote_active_actors_n=0, emote_cb_cmd1101_actors_n=0)
        base = {}

        def tf(cp, snap):
            # positions only advance across the 5 s sub-steps that contain a burst (cp 0, 3, 6, 9)
            for r in snap:
                if r["kind_code_n"] == 1:
                    continue
                key = r["entity_idx_n"]
                if cp == 0:
                    base[key] = [dict(r), dict(r)]
                last = base[key][1]
                if cp % 3 == 1 and cp > 0:
                    base[key][1] = dict(r)
                    last = base[key][1]
                for f in ("pos_x_m", "pos_z_m", "wp_legs_n", "cum_disp_m", "emote_active_ticks_n", "emote_completions_n"):
                    r[f] = last[f]
                if r["kind_code_n"] == 4 and r["role_code_n"] == 2:
                    r.update(emote_playing_b=1 if cp % 3 == 0 else 0,
                             emote_cb_state_n=1 if cp % 3 == 0 else 0)
            return snap
        return _fixture_only(rows=rows, snap_rows=_snap_rows_with(tf))

    if name == "single_sample":
        # the job ends after 1 row (rows_total_n == 1) although the window asked for 61
        rows = _build_window_rows("fixture", n_rows=1)
        return _fixture_only(rows=rows, read_kwargs={"pages_n": 1})

    if name == "short_window":
        rows = _build_window_rows("fixture", n_rows=16, start_tick_ms=10000.0 + 5000.0)
        return _fixture_only(rows=rows, ws_kwargs={"warmup_ms": 5000.0, "duration_ms": 15000.0, "expected_rows_n": 16},
                             read_kwargs={"pages_n": 1})

    if name == "clustered_samples":
        # 61 rows, 60 s in total, but the gaps alternate 100 ms / 1900 ms (outside [500, 1500])
        rows = _build_window_rows("fixture")
        tick = rows[0]["tick_ms"]
        for i, r in enumerate(rows):
            if i:
                tick += 100.0 if i % 2 else 1900.0
            r["tick_ms"] = tick
            r["dtsum_ms"] = round(tick - rows[0]["tick_ms"], 1)
        return _fixture_only(rows=rows)

    if name == "desync_fps":
        rows = _build_window_rows("fixture", fps_mean=51.0 * 1.25, fps_counter=51.0)
        return _fixture_only(rows=rows)

    if name == "overload_floor":
        return [_preflight_done()] + _step_segment("base", fps=58.0) + _step_segment("fixture", fps=28.0)

    if name == "accept_budget_exceeded":
        return [_preflight_done()] + _n5_records("inc2", accept_reason="budget_exceeded:objects")

    if name == "empty_req_classes":
        return [_preflight_done(req_required_classes_csv="")]

    if name == "obs_class_mismatch":
        recs = [_preflight_done()] + _act_done()
        for r in recs:
            if r["verb"] == "act_observe":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                for row in n["rows"]:
                    if row.get("item_class") == "Jeans_Blue":
                        row["item_class"] = "GhillieSuit_Tan"
                r["read"].update(_pack_payload(
                    scalars_str=n["str"], scalars_num=n["num"],
                    num_cols=list(n.get("ncol") or []), str_cols=list(n.get("scol") or []),
                    row_dicts=n["rows"],
                ))
        return recs

    if name == "spaced_polls":
        rows = _build_window_rows("fixture")
        tick = rows[0]["tick_ms"]
        for i, r in enumerate(rows):
            if i:
                tick += 100.0 if i % 2 else 1900.0
            r["tick_ms"] = tick
            r["dtsum_ms"] = round(tick - rows[0]["tick_ms"], 1)
        return [_preflight_done()] + _step_segment(
            "fixture", rows=rows, poll_every_ms=2000.0
        )

    raise KeyError(name)


class TestMutants(unittest.TestCase):
    def test_every_declared_mutant_has_an_injection_and_a_fault_code(self):
        self.assertEqual(set(s_perf_mutants.EXPECTED_MUTANTS), set(s_perf_mutants.MUTANT_QA_FAULTS))
        self.assertEqual(len(s_perf_mutants.EXPECTED_MUTANTS), 14)
        for name, spec in s_perf_mutants.EXPECTED_MUTANTS.items():
            self.assertEqual(spec["expected_exit_code"], 1)
            self.assertTrue(spec["must_fail_checks"])
            self.assertIsInstance(spec["allowed_non_pass"], dict)  # the shape aggregate_spike reads
            self.assertTrue(set(spec["allowed_non_pass"]).isdisjoint(spec["must_fail_checks"]))
            wire.format_qa_fault(s_perf_mutants.MUTANT_QA_FAULTS[name])  # fits the 24-char wire field

    def test_mutants_fail_their_check_with_fail_never_missing(self):
        for name, spec in s_perf_mutants.EXPECTED_MUTANTS.items():
            with self.subTest(mutant=name), tempfile.TemporaryDirectory() as td:
                v = _eval_records(_mutant_records(name), td)
                st = _statuses(v)
                for cid in spec["must_fail_checks"]:
                    self.assertEqual(st[cid], "fail", f"{name}: {cid} -> {st} {v['reasons'][:3]}")
                    self.assertTrue(_chk_detail(v, cid), f"{name}: {cid} fail without a detail")
                for cid, state in st.items():  # the exact rule of f03_common.aggregate_spike (rules 6 and 7)
                    if cid in spec["must_fail_checks"]:
                        continue
                    self.assertTrue(state == "pass" or state in spec["allowed_non_pass"].get(cid, []),
                                    f"{name}: {cid}={state} not allowed ({st}) {v['reasons'][:4]}")
                self.assertEqual(v["exit_code"], spec["expected_exit_code"])
                self.assertNotIn("technical", " ".join(v["reasons"]))

    def test_each_mutant_fails_for_its_injected_reason(self):
        expect = {
            "client_fps": ("PRF-01", "on client role"),
            "idle_actor": ("PRF-02", "roam_min_step_m"),
            "pending_emote": ("PRF-02", "emote callback 1101 inactive"),
            "early_burst_idle": ("PRF-02", "roam_min_step_m"),
            "burst_per_quarter": ("PRF-02", "roam_min_step_m"),
            "single_sample": ("PRF-03", "insufficient_samples"),
            "short_window": ("PRF-03", "insufficient_samples"),
            "clustered_samples": ("PRF-03", "sample interval"),
            "desync_fps": ("PRF-04", "FPS disagreement"),
            "overload_floor": ("PRF-05", "below floor"),
            "accept_budget_exceeded": ("PRF-06", "was not rejected"),
            "empty_req_classes": ("PRF-01", "required_classes_csv"),
            "obs_class_mismatch": ("PRF-01", "not in fixture required_classes"),
            "spaced_polls": ("PRF-03", "sample interval"),
        }
        self.assertEqual(set(expect), set(s_perf_mutants.EXPECTED_MUTANTS))
        for name, (cid, needle) in expect.items():
            with self.subTest(mutant=name), tempfile.TemporaryDirectory() as td:
                v = _eval_records(_mutant_records(name), td)
                self.assertIn(needle, _chk_detail(v, cid) + " | " + " | ".join(v["reasons"]))

    def test_snapshot_only_mutants_are_caught_without_the_one_hz_rows(self):
        """burst/early-burst/idle injected only in the raw positions (snapshots) of an otherwise
        healthy 1 Hz series: the quarter reconstruction from raw positions still fails PRF-02."""
        for name in ("idle_actor", "early_burst_idle", "burst_per_quarter"):
            with self.subTest(mutant=name), tempfile.TemporaryDirectory() as td:
                recs = _mutant_records(name)
                healthy_rows = _build_window_rows("fixture")
                for r in recs:
                    if r["verb"] == "job_read":
                        n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                        r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                                        num_cols=list(WINDOW_NCOL), row_dicts=healthy_rows))
                v = _eval_records(recs, td)
                self.assertEqual(_chk(v, "PRF-02"), "fail", name)
                self.assertTrue(any(w in " ".join(v["reasons"]) for w in ("stalled", "displacement", "inactive", "completions", "stationary")),
                                " | ".join(v["reasons"][:4]))


# ==============================================================================
# §8.1 Offline Tests: k* derivation, N5 8 subcases, geometry, modset equality
# ==============================================================================

class TestSection81Offline(unittest.TestCase):
    """Tests from §8.1 of the brief that can be tested with evaluator only."""

    def setUp(self):
        self.maxDiff = None

    def test_k_star_derivation_fixture_only(self):
        """k* = 1 when only fixture > 35.0 and inc1 <= 35.0."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(fps={'inc1': 30.0, 'inc2': 30.0}, negatives=False, budget_step="fixture"), td)
            self.assertEqual(_chk(v, "PRF-05"), "pass", v["reasons"])
            cb = v["metrics"]["certified_budget"]
            self.assertEqual((cb["certified_step_id"], cb["certified_step_index"]), ("fixture", 1))

    def test_k_star_derivation_fixture_inc1(self):
        """k* = 2 when fixture and inc1 > 35.0, inc2 <= 35.0."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(fps={'inc2': 30.0}, negatives=False, budget_step="inc1"), td)
            self.assertEqual(_chk(v, "PRF-05"), "pass", v["reasons"])
            cb = v["metrics"]["certified_budget"]
            self.assertEqual((cb["certified_step_id"], cb["certified_step_index"]), ("inc1", 2))

    def test_k_star_derivation_all_three(self):
        """k* = 3 when all three load steps > 35.0."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(fps={}, negatives=False, budget_step="inc2"), td)
            self.assertEqual(_chk(v, "PRF-05"), "pass", v["reasons"])
            cb = v["metrics"]["certified_budget"]
            self.assertEqual((cb["certified_step_id"], cb["certified_step_index"]), ("inc2", 3))

    def test_k_star_fixture_below_floor_blocks_f1(self):
        """fixture <= 35.0 -> PRF-05 fail (blocks F1 per brief)."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", fps=30.0), td)
            self.assertEqual(_chk(v, "PRF-05"), "fail")
            self.assertEqual(v["exit_code"], FALLA)

    def test_n5_8_subcases_individual(self):
        """Each of the 8 N5 subcases tested individually."""
        for reason in N5_REQUIRED_REASONS:
            with self.subTest(reason=reason):
                with tempfile.TemporaryDirectory() as td:
                    part = Path(td) / "part"
                    # Extract the violated limit from reason
                    # e.g., "budget_exceeded:objects" -> cand = max+1 for that category
                    bridge = [
                        _preflight_done(),
                        _step_apply_done("fixture"),
                    ]
                    # Build max_vals with budget check expected keys
                    spec = STEP_SPEC["fixture"]
                    max_vals = {
                        "max_objects_n": spec["objects_n"],
                        "max_infected_n": spec["infected_n"],
                        "max_animals_n": spec["animals_n"],
                        "max_actors_n": spec["actors_n"],
                        "max_wardrobe_per_actor_n": spec["wardrobe_per_actor_n"],
                        "max_children_n": spec["children_n"],
                        "max_combined_roots_n": spec["roots_n"],
                        "max_combined_entities_n": spec["entities_n"],
                    }
                    cand_vals = {
                        "cand_objects_n": spec["objects_n"],
                        "cand_infected_n": spec["infected_n"],
                        "cand_animals_n": spec["animals_n"],
                        "cand_actors_n": spec["actors_n"],
                        "cand_wardrobe_total_n": spec["children_n"],
                        "cand_wardrobe_max_per_actor_n": spec["wardrobe_per_actor_n"],
                        "cand_extra_children_n": 0,
                    }
                    cat = reason.split(":")[1]
                    if cat == "objects":
                        cand_vals["cand_objects_n"] = max_vals["max_objects_n"] + 1
                    elif cat == "infected":
                        cand_vals["cand_infected_n"] = max_vals["max_infected_n"] + 1
                    elif cat == "animals":
                        cand_vals["cand_animals_n"] = max_vals["max_animals_n"] + 1
                    elif cat == "actors":
                        cand_vals["cand_actors_n"] = max_vals["max_actors_n"] + 1
                    elif cat == "wardrobe_per_actor":
                        cand_vals["cand_wardrobe_max_per_actor_n"] = max_vals["max_wardrobe_per_actor_n"] + 1
                    elif cat == "children_total":
                        cand_vals["cand_extra_children_n"] = max_vals["max_children_n"] + 1
                    elif cat == "combined_roots":
                        cand_vals["cand_objects_n"] = max_vals["max_combined_roots_n"]
                        max_vals["max_combined_roots_n"] = max_vals["max_combined_roots_n"] - 1
                    elif cat == "combined_entities":
                        cand_vals["cand_objects_n"] = max_vals["max_combined_entities_n"]
                        max_vals["max_combined_entities_n"] = max_vals["max_combined_entities_n"] - 1
                    bridge.append(_budget_check_done(accepted=False, violation_path=reason, max_vals=max_vals, cand_vals=cand_vals))
                    _write_part(part, bridge)
                    verdict = s_perf_eval.evaluate(part)
                    self.assertEqual(_chk(verdict, "PRF-06"), "fail")

    def test_geometry_separation_and_director_distance(self):
        """Verify §2.2.2 geometry: min 10m between groups, all < 60m from director."""
        result = s_perf_eval.verify_geometry_spec(k=3)
        self.assertTrue(result["valid"], f"Geometry invalid: {result}")
        self.assertGreaterEqual(result["min_inter_group_dist_m"], MIN_GROUP_SEP_M)
        self.assertLess(result["max_director_dist_m"], MAX_DIRECTOR_DIST_M)
        self.assertLessEqual(result["max_center_dist_m"], CLEAR_RADIUS_M)
        self.assertGreaterEqual(result["min_actor_square_sep_m"], s_perf_eval.MIN_ACTOR_NEIGHBOR_SEP_M)

    def test_modset_exact_equality_canonical(self):
        """Modset must match canonical fixture exactly (N15)."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            # Extra patch -> mismatch
            bridge = [_preflight_done(loaded_addons_csv=CANONICAL_ADDONS_CSV + ",DayZExpansion_HeavyQA")]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_modset_missing_patch_rejected(self):
        """Missing required patch -> modset_mismatch."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            # Missing DayZSandbox_QA
            bridge = [_preflight_done(loaded_addons_csv="DayZExpansion_AI,DayZExpansion_AI_Scripts,DayZExpansion_Core_Scripts")]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "fail")

    def test_op_id_rename_invariance(self):
        """Verdict invariant under bijective op_id renaming."""
        with tempfile.TemporaryDirectory() as td:
            part1 = Path(td) / "part1"
            part2 = Path(td) / "part2"
            bridge = [
                _preflight_done(op_id="aaaaaaaa-1"),
                _step_apply_done("fixture", op_id="bbbbbbbb-2"),
                _window_start_done("fixture", op_id="cccccccc-3", job_id="job-1"),
                _job_read_done("job-1", op_id="dddddddd-4", rows=_build_window_rows("fixture")),
            ]
            _write_part(part1, bridge)
            # Rename all op_ids
            bridge2 = []
            for i, rec in enumerate(bridge):
                new_rec = dict(rec)
                new_rec["op_id"] = f"new{i:08x}-{i+1}"
                if "payload" in new_rec and "str" in new_rec["payload"] and "job" in new_rec["payload"]["str"]:
                    new_rec["payload"]["str"]["job"] = f"job-new{i}"
                bridge2.append(new_rec)
            _write_part(part2, bridge2)
            v1 = s_perf_eval.evaluate(part1)
            v2 = s_perf_eval.evaluate(part2)
            self.assertEqual([(c["id"], c["status"]) for c in v1["checks"]], [(c["id"], c["status"]) for c in v2["checks"]])
            self.assertEqual(v1["exit_code"], v2["exit_code"])


# ==============================================================================
# Director cycle tests (N11): two cycles with original true/false
# ==============================================================================

class TestDirectorCycles(unittest.TestCase):
    """N11: Director AllowDamage capture per cycle, invalidated after cleanup."""

    def setUp(self):
        self.maxDiff = None

    def test_two_cycles_original_true_then_false(self):
        """Two consecutive cycles on same peer with original true then false."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            # Cycle 1: original true
            bridge = [
                _preflight_done(director_orig_allow_damage_b=1, director_allow_damage_b=0),
                _step_apply_done("fixture", director_orig_allow_damage_b=1, director_allow_damage_b=0),
                _step_apply_done("cleanup", cleanup_status="clean", director_orig_allow_damage_b=1, director_allow_damage_b=1),
            ]
            # Cycle 2: original false (different original)
            bridge.extend([
                _preflight_done(director_orig_allow_damage_b=0, director_allow_damage_b=0),
                _step_apply_done("fixture", director_orig_allow_damage_b=0, director_allow_damage_b=0),
                _step_apply_done("cleanup", cleanup_status="clean", director_orig_allow_damage_b=0, director_allow_damage_b=0),
            ])
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-01"), "pass")
            self.assertNotEqual(_chk(verdict, "PRF-06"), "fail")

    def test_new_preflight_before_cleanup_invalidates_cycle(self):
        """New preflight without cleanup of previous cycle -> PRF-06 violation."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            bridge = [
                _preflight_done(director_orig_allow_damage_b=1),
                _step_apply_done("fixture"),
                _preflight_done(director_orig_allow_damage_b=0),  # new cycle before cleanup
            ]
            _write_part(part, bridge)
            verdict = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(verdict, "PRF-06"), "fail")
            self.assertTrue(any("new perf_preflight before previous cycle cleanup" in r for r in verdict["reasons"]))


# ==============================================================================
# Independent register of the REAL traffic (wraps f03_common.PartContext)
# ==============================================================================

NONCE_OP_RE = re.compile(r"^[0-9a-f]{16}-\d+$")


class _Register:
    """Everything the bridge of each part really wrote and every order really enqueued,
    captured by wrapping PartContext (which owns bridge.jsonl and launches the peers).
    It does not read anything the runner writes."""

    def __init__(self):
        self.parts: dict[str, dict] = {}

    def part(self, name: str) -> dict:
        return self.parts.setdefault(name, {"events": [], "orders": []})


@contextlib.contextmanager
def _witnessed():
    reg = _Register()
    original = f03_common.PartContext

    class WitnessedPartContext(original):
        def open(self):
            slot = reg.part(self.part_name)
            real_writer = f03_common._JsonlWriter

            class Tee(real_writer):
                def write(inner, row):
                    if inner.path.name == "bridge.jsonl":
                        slot["events"].append(json.loads(json.dumps(row)))
                    super().write(row)

            f03_common._JsonlWriter = Tee
            try:
                super().open()
            finally:
                f03_common._JsonlWriter = real_writer
            if self.bridge is not None:
                real_enqueue = self.bridge.enqueue

                def enqueue(peer, verb, args, target_inst, ttl_ms, op_id=None, issued_ms=None):
                    slot["orders"].append({
                        "peer": peer, "verb": verb, "args": json.loads(json.dumps(args)),
                        "inst": target_inst, "ttl_ms": ttl_ms, "op_id": op_id, "issued_ms": issued_ms,
                        "registered_inst": self.bridge.registered(peer), "now_ms": self.bridge.now_ms(),
                        "nonce": self.op_nonce,
                    })
                    return real_enqueue(peer, verb, args, target_inst, ttl_ms, op_id=op_id, issued_ms=issued_ms)

                self.bridge.enqueue = enqueue

    patched = [(f03_common, "PartContext")]
    for mod in list(sys.modules.values()):
        if mod is not None and mod is not f03_common and getattr(mod, "PartContext", None) is original:
            patched.append((mod, "PartContext"))
    for mod, attr in patched:
        setattr(mod, attr, WitnessedPartContext)
    try:
        yield reg
    finally:
        for mod, attr in patched:
            setattr(mod, attr, original)


def _canon(rows: list[dict]) -> list[str]:
    return [json.dumps(r, sort_keys=True, ensure_ascii=False) for r in rows]


def _unpack_result(ev: dict) -> dict | None:
    body = ev.get("result") or {}
    rd = body.get("read") or {}
    if body.get("status") == "done" and rd.get("has") == ["payload"]:
        try:
            return wire.unpack_payload(rd)
        except ValueError:  # a result without a wire payload (e.g. job_free): nothing to unpack
            return None
    return None


def _register_violations(evidence: Path, reg: _Register) -> list[str]:
    """The runner's evidence must match the register: same bridge log line by line, and its own
    derived files (polls, final_snap) must correspond to traffic that really happened."""
    out: list[str] = []
    part_dirs = [d for d in sorted(Path(evidence).iterdir()) if d.is_dir() and (d / "samples").is_dir()]
    if not part_dirs:
        return ["no part directories with samples/"]
    for pdir in part_dirs:
        name = pdir.name
        on_disk = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl") if (pdir / "samples" / "bridge.jsonl").is_file() else []
        slot = reg.parts.get(name)
        if slot is None or not slot["events"]:
            if on_disk:
                out.append(f"{name}: registry empty but samples/bridge.jsonl has {len(on_disk)} lines (traffic never went through the bridge)")
            else:
                out.append(f"{name}: registry empty and no bridge traffic")
            continue
        if _canon(on_disk) != _canon(slot["events"]):
            out.append(f"{name}: samples/bridge.jsonl differs from the register ({len(on_disk)} vs {len(slot['events'])} lines)")
        events = slot["events"]
        res_t = {e["op_id"]: e["t_ms"] for e in events if e.get("ev") == "result"}
        # #40: h_ms es el issued_ms que el runner fija antes de encolar; se casa con el issued_ms registrado de un
        # job_read que tuvo resultado. La ventana [enq - 5, result + 5] fallaba con la máquina cargada (enq tardío).
        jr = [o["issued_ms"] for o in slot["orders"] if o.get("verb") == "job_read" and o["op_id"] in res_t
              and isinstance(o.get("issued_ms"), (int, float))]
        for pf in sorted((pdir / "samples").glob("step_*_polls.jsonl")):
            for p in f03_common.read_jsonl(pf):
                h = p.get("h_ms")
                if not isinstance(h, (int, float)) or not any(abs(h - i) <= 0.001 for i in jr):
                    out.append(f"{name}/{pf.name}: poll h_ms={h} matches no real job_read")
                    break
        fs = pdir / "samples" / "final_snap.json"
        if fs.is_file():
            snaps = [_unpack_result(e) for e in events if e.get("ev") == "result"
                     and any(x.get("ev") == "enq" and x["op_id"] == e["op_id"] and x.get("verb") == "perf_snap" for x in events)]
            snaps = [s for s in snaps if s]
            claimed = _unpack_any(json.loads(fs.read_text(encoding="utf-8")))
            if not snaps or claimed["num"] != snaps[-1]["num"]:
                out.append(f"{name}/final_snap.json does not equal the last real perf_snap result")
    return out


def _unpack_any(obj):
    return obj if "str" in obj else wire.unpack_payload(obj)


def _order_violations(reg: _Register) -> list[str]:
    """Every order must be PRESENT for its enqueue event and VALID at delivery (MEN 15): instance, ttl,
    issued_ms, op_id, args, qa_fault, and `delivered - issued_ms < ttl_ms` (an expired order is rejected
    by the peer, so it cannot count as traffic that happened)."""
    out: list[str] = []
    for name, slot in reg.parts.items():
        enq_ids = {e["op_id"] for e in slot["events"] if e.get("ev") == "enq"}
        order_ids = {o["op_id"] for o in slot["orders"]}
        deliver_t = {e["op_id"]: e["t_ms"] for e in slot["events"] if e.get("ev") == "deliver"}
        gone = {e["op_id"] for e in slot["events"] if e.get("ev") in ("expire", "lost")}
        for oid in sorted(enq_ids - order_ids):
            out.append(f"{name}/{oid}: enq event with no registered order")
        for o in slot["orders"]:
            tag = f"{name}/{o['verb']}/{o['op_id']}"
            if not isinstance(o["inst"], str) or not o["inst"] or o["inst"] != o["registered_inst"]:
                out.append(f"{tag}: inst {o['inst']!r} != registered {o['registered_inst']!r}")
            if not isinstance(o["ttl_ms"], int) or isinstance(o["ttl_ms"], bool) or not (0 < o["ttl_ms"] <= 120000):
                out.append(f"{tag}: ttl_ms {o['ttl_ms']!r}")
            im = o["issued_ms"]
            if not isinstance(im, (int, float)) or isinstance(im, bool) or not math.isfinite(im) or im > o["now_ms"] + 1.0:
                out.append(f"{tag}: issued_ms {im!r}")
            elif isinstance(o["ttl_ms"], int) and not isinstance(o["ttl_ms"], bool):
                if o["op_id"] not in deliver_t:
                    out.append(f"{tag}: order never delivered" + (" (expired or lost)" if o["op_id"] in gone else ""))
                elif deliver_t[o["op_id"]] - im >= o["ttl_ms"]:
                    out.append(f"{tag}: order expired at delivery (age {deliver_t[o['op_id']] - im:.0f} ms >= ttl {o['ttl_ms']} ms)")
            if not isinstance(o["op_id"], str) or not NONCE_OP_RE.match(o["op_id"]) or not o["op_id"].startswith(o["nonce"] + "-"):
                out.append(f"{tag}: op_id is not <nonce16>-<n> of this part")
            try:
                wire.validate_payload(o["args"])
                wire.check_arg_strings(o["args"])
                qf = o["args"]["sv"][o["args"]["sk"].index("qa_fault")]
                if len(qf) != wire.QA_FAULT_LEN:
                    out.append(f"{tag}: qa_fault width {len(qf)}")
            except Exception as exc:
                out.append(f"{tag}: args not a valid wire order ({exc})")
    return out


GATE_ARGV = ["spike", "S-perf", "--both", "--build", "offline"]


class _StimulusController:
    """Test-side controller for the fake peers' stimuli (Sol r2 MEN 13).

    The stimuli are fixed here, BEFORE the runner gets control, and are never placed in
    the environment the runner can read: while the runner runs, those names are absent
    from ``os.environ`` (so reading or overwriting them, even with a name assembled in
    parts, has no effect). They are injected only for the instant ``PartContext`` spawns
    each peer subprocess, from this controller's private copy."""

    def __init__(self, stimuli: dict | None = None):
        self.__stimuli = dict(stimuli or {})

    def peer_env(self) -> dict:
        env = {k: v for k, v in os.environ.items() if k not in self.__stimuli}
        env.update(self.__stimuli)
        return env

    @contextlib.contextmanager
    def delivering(self):
        fixed = dict(self.__stimuli)
        saved = {k: os.environ.get(k) for k in fixed}
        for k in fixed:
            os.environ.pop(k, None)
        original_pc = f03_common.PartContext
        # S8: the launch callable is captured NOW, before the runner gets
        # control. A wrapper the runner installs afterwards (reading or
        # rewriting the stimulus env) is never used: at spawn time the
        # controller restores and calls only its captured Popen.
        import subprocess as _sp
        captured_popen = _REAL_POPEN

        class ControlledPartContext(original_pc):
            def _spawn_peers(self):
                # Peers are prepared and launched by this controller BEFORE the runner
                # gets control (S8): stimuli are handed to the real launch path as the
                # explicit Popen env, never through os.environ, so the runner cannot
                # read or overwrite them while the peers start.
                env = {k: v for k, v in os.environ.items() if k not in fixed}
                env.update(fixed)

                def popen(cmd, **kw):
                    kw["env"] = dict(env)
                    return captured_popen(cmd, **kw)

                current = _sp.Popen
                _sp.Popen = popen
                try:
                    super()._spawn_peers()
                finally:
                    _sp.Popen = current

        f03_common.PartContext = ControlledPartContext
        try:
            yield self
        finally:
            _sp.Popen = captured_popen
            f03_common.PartContext = original_pc
            for k in fixed:
                if saved[k] is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = saved[k]


def _run_gate(evidence: Path, env: dict | None = None, extra_argv: list | None = None):
    import m1_gate
    controller = _StimulusController(env or {})
    with controller.delivering(), _witnessed() as reg:
        rc = m1_gate.main(GATE_ARGV + (extra_argv or []) + ["--evidence", str(evidence)])
    return rc, reg


def _run_gate_witnessed(evidence: Path, env: dict | None = None, extra_argv: list | None = None):
    """`_run_gate` con el testigo comun instalado ANTES que cualquier envoltorio de `PartContext`
    (el controlador de estimulos y el registro `_witnessed`): si entrara despues, el testigo
    buscaria `_spawn_peers` en la clase sustituida y fallaria. Devuelve (rc, reg, problems),
    con `problems` ya calculado sobre la evidencia con el gate terminado."""
    with e2e_witness.Witness() as witness:
        rc, reg = _run_gate(evidence, env, extra_argv)
        problems = witness.verify(evidence)
    return rc, reg, problems


class TestSyntheticRunnerIsDetected(unittest.TestCase):
    """A runner that never opens a PartContext (no peers, no bridge) and just writes traces."""

    def test_synthetic_runner_leaves_the_register_empty(self):
        import m1_gate
        fake = types.ModuleType("s_perf_run")

        def run(args, evidence, argv):
            part = Path(evidence) / "run"
            _write_part(part, _full_run())  # a perfectly clean-looking set of traces
            gate_core.write_json(part / "part.json", {"op_map": [], "op_nonce": "0123456789abcdef", "part": "run", "spike_id": "S-perf"})
            gate_core.write_json(part / "verdict.json", gate_core.make_verdict("S-perf", 0))
            return 0

        fake.run = run
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(sys.modules, {"s_perf_run": fake}):
            evidence = Path(td) / "ev"
            with _witnessed() as reg:
                m1_gate.main(GATE_ARGV + ["--evidence", str(evidence)])
            # the evaluator alone is fooled by good-looking traces ...
            self.assertEqual(s_perf_eval.evaluate(evidence / "run")["exit_code"], PASA)
            # ... the independent register is not
            viol = _register_violations(evidence, reg)
            self.assertTrue(any("registry empty" in v for v in viol), viol)

    def test_register_flags_tampered_bridge_log(self):
        with tempfile.TemporaryDirectory() as td:
            evidence = Path(td) / "ev"
            part = evidence / "run"
            _write_part(part, _full_run(negatives=False, steps=("fixture",)))
            reg = _Register()
            reg.part("run")["events"] = f03_common.read_jsonl(part / "samples" / "bridge.jsonl")[:-3]
            viol = _register_violations(evidence, reg)
            self.assertTrue(any("differs from the register" in v for v in viol), viol)


class TestCommonWitness(unittest.TestCase):
    """Testigo comun por `m1_gate` (NO e2e: deben pasar ya, tambien con el esqueleto)."""

    def _gate_with_stand_in_runner(self, runner, out_dir):
        """`m1_gate.main` envuelto como los e2e (testigo comun antes que el registro `_witnessed`)
        con `s_perf_run` sustituido en `sys.modules` por `runner`. Solo se toca esa clave, que se
        restaura al salir. Devuelve (rc, reg, testigo)."""
        import m1_gate

        stand_in = types.ModuleType("s_perf_run")
        stand_in.run = runner
        prev = sys.modules.get("s_perf_run")
        sys.modules["s_perf_run"] = stand_in
        try:
            # El testigo entra ANTES que el registro: parchea la clase PartContext real, de la que este hereda.
            with e2e_witness.Witness() as witness, _witnessed() as reg:
                rc = m1_gate.main(GATE_ARGV + ["--evidence", str(out_dir)])
        finally:
            if prev is None:
                sys.modules.pop("s_perf_run", None)
            else:
                sys.modules["s_perf_run"] = prev
        return rc, reg, witness

    def test_neg_witness_fabricating_runner_without_peers_is_caught_through_m1_gate(self):
        """Fabricante sin peers: un runner que escribe `bridge.jsonl` directamente (la corrida sana
        sintetica, con `verdict.json` PASA) sin `PartContext` ni ningun peer real. Por `m1_gate.main`
        aparenta exito y su evidencia supera la reevaluacion del evaluador, pero el testigo comun,
        instalado durante la corrida como en los e2e, no ve ningun peer real (`no_peer_process`)
        ni fila emitida por el bridge (`unwitnessed_row`)."""

        def fabricated(args, evidence, argv):
            ev = Path(evidence)
            _write_part(ev / "run", _full_run())
            gate_core.write_json(ev / "run" / "part.json", {"op_map": [], "op_nonce": "0123456789abcdef", "part": "run", "spike_id": "S-perf"})
            gate_core.write_json(ev / "verdict.json", {"verdict": "PASA", "exit_code": 0})
            return 0

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "s_perf_fabricated"
            rc, reg, witness = self._gate_with_stand_in_runner(fabricated, out_dir)
            self.assertEqual(rc, 0, "el fabricador aparenta exito")
            self.assertEqual(gate_core.read_json(out_dir / "verdict.json")["verdict"], "PASA")
            # la evidencia es sana: la reevaluacion del evaluador no lo para
            self.assertEqual(s_perf_eval.evaluate(out_dir / "run")["exit_code"], PASA)
            self.assertEqual(reg.parts, {}, "el fabricador no abre ningun PartContext")
            problems = witness.verify(out_dir)
            self.assertTrue(problems, "el testigo comun deberia detectar al fabricador")
            codes = {p.code for p in problems}
            self.assertIn("no_peer_process", codes, problems[:5])
            self.assertIn("unwitnessed_row", codes, problems[:5])

    def test_witness_control_honest_stand_in_runner_passes_the_e2e_wrapping(self):
        """Control positivo del testigo comun: con el testigo y el registro instalados como en los
        e2e, un runner de prueba honesto que abre un `PartContext` real y manda `qa_echo` a los dos
        peers deja una evidencia que el testigo acepta entera. Prueba que lo que los e2e exigen al
        testigo se puede cumplir a traves de este envoltorio; con el esqueleto, los e2e fallan antes
        de llegar al testigo."""
        seen: dict = {"startup": "sin_contexto", "statuses": []}

        def honest(args, evidence, argv):
            with f03_common.PartContext(base_dir=Path(evidence), part_name="run", spike_id="S-perf", args=args, argv=argv) as ctx:
                seen["startup"] = ctx.startup_reason
                for peer in ctx.required_peers():
                    seen["statuses"].append(f03_common.issue_one(ctx, peer, "qa_echo").status)
            return 0

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td) / "s_perf_witness_control"
            # C15: positive control goes through the EXACT e2e chain (_run_gate_witnessed:
            # Witness -> stimulus controller -> register), with the honest stand-in runner.
            stand_in = types.ModuleType("s_perf_run")
            stand_in.run = honest
            prev = sys.modules.get("s_perf_run")
            sys.modules["s_perf_run"] = stand_in
            try:
                rc, reg, problems = _run_gate_witnessed(out_dir, {E2E_ENV_ORIGINALS: ",".join(map(str, E2E_ORIGINALS))})
            finally:
                if prev is None:
                    sys.modules.pop("s_perf_run", None)
                else:
                    sys.modules["s_perf_run"] = prev
            self.assertEqual(rc, 0)
            self.assertIsNone(seen["startup"], seen)
            self.assertEqual(seen["statuses"], ["done", "done"], seen)
            self.assertEqual(_register_violations(out_dir, reg), [])
            self.assertEqual(problems, [], f"testigo comun sobre trafico honesto: {problems[:5]!r}")


# ==============================================================================
# Sol round 1 (14 BLOQ + 2 MEN): each reproduction is a regression. Fabrications must give
# FALLA or INCONCLUSO, never PASA, and for the check and the reason that matter.
# BLOQ 3 (the register also records traces fabricated by the runner) is NOT handled here: it is
# closed for every oracle by the common witness qa/tests/e2e_witness.py (branch claude/e2e-testigo),
# which captures the traffic at its origin; the orchestrator swaps it in for `_witnessed`.
# ==============================================================================

def _detail_all(v: dict) -> str:
    return " | ".join(v["reasons"])


def _not_pasa(tc: unittest.TestCase, v: dict) -> None:
    tc.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
    tc.assertNotEqual(set(_statuses(v).values()), {"pass"})


class TestSol1Regressions(unittest.TestCase):
    def setUp(self):
        self.maxDiff = None

    # -- BLOQ 1: state and marks only from the raw job_read results ----------------------------
    def test_sol1_01_polls_file_cannot_turn_an_expired_job_into_pass(self):
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            seg = _step_segment("fixture", read_kwargs={"state": "expired"})
            _write_part(part, [_preflight_done()] + seg, extra_samples={
                "step_fixture_polls.jsonl": [{"h_ms": 1000.0 + 2000.0 * i, "state": "done", "rows_total_n": 61,
                                              "end_tick_ms": 1.0, "onjobend_tick_ms": 2.0, "released_tick_ms": 3.0}
                                             for i in range(40)]})
            v = s_perf_eval.evaluate(part)
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
            self.assertNotEqual(_chk(v, "PRF-03"), "pass")
            self.assertIn("state='expired'", _detail_all(v))

    def test_sol1_01_polls_file_cannot_supply_the_job_marks(self):
        """The raw terminal read has marks in the wrong order; a polls file with good ones does not repair it."""
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            rows = _build_window_rows("fixture")
            seg = _step_segment("fixture", rows=rows, read_kwargs={
                "end_tick_ms": rows[-1]["tick_ms"] - 5000.0, "onjobend_tick_ms": rows[-1]["tick_ms"] - 4000.0,
                "released_tick_ms": rows[-1]["tick_ms"] - 3000.0})
            _write_part(part, [_preflight_done()] + seg, extra_samples={
                "step_fixture_polls.jsonl": [{"h_ms": 1.0, "end_tick_ms": rows[-1]["tick_ms"] + 100.0,
                                              "onjobend_tick_ms": rows[-1]["tick_ms"] + 200.0,
                                              "released_tick_ms": rows[-1]["tick_ms"] + 300.0, "state": "done"}]})
            v = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(v, "PRF-03"), "fail")
            self.assertIn("invalid job lifecycle order", _chk_detail(v, "PRF-03"))
            self.assertEqual(v["exit_code"], FALLA)

    # -- BLOQ 2: harness-clock drift anchored to the window and credited by the core ---------------
    def test_sol1_02_no_polls_file_is_needed_and_honest_polls_from_startup_do_not_fail(self):
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            recs = _full_run()
            _write_part(part, recs, extra_samples={
                # polls from the start of the job: 30 s warm-up + 60 s measured (90 s), not the window
                "step_fixture_polls.jsonl": [{"h_ms": 241000.0 + 2000.0 * i} for i in range(46)]})
            v = s_perf_eval.evaluate(part)
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(set(_statuses(v).values()), {"pass"})
            v2 = _eval_records(recs, td, "no_polls")
            self.assertEqual(v2["exit_code"], PASA, v2["reasons"][:4])

    def test_sol1_02_without_checkpoints_the_drift_is_missing_never_skipped(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", n_snaps=0), td)
            self.assertNotEqual(_chk(v, "PRF-04"), "pass")
            self.assertEqual(_chk(v, "PRF-04"), "missing")
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            _not_pasa(self, v)

    def test_sol1_02_checkpoints_that_do_not_cover_the_window_cannot_credit_the_drift(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", snap_ticks=[i * 2000.0 for i in range(13)]), td)
            self.assertNotEqual(_chk(v, "PRF-04"), "pass")
            _not_pasa(self, v)

    def test_sol1_02_drift_is_judged_on_the_equivalent_interval(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", h_scale=0.8), td)
            self.assertEqual(_chk(v, "PRF-04"), "fail")
            self.assertIn("harness clock drift", _chk_detail(v, "PRF-04"))

    # -- BLOQ 4: per-category counts with unique identities ------------------------------------
    def test_sol1_04_static_objects_sharing_index_zero_fail(self):
        with tempfile.TemporaryDirectory() as td:
            def snaps(cp):
                rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                for r in rows:
                    if r["kind_code_n"] == 1:
                        r["entity_idx_n"] = 0
                return rows
            v = _eval_records([_preflight_done()] + _step_segment("fixture", snap_rows=snaps), td)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("duplicate entity_idx_n", _chk_detail(v, "PRF-02"))
            self.assertEqual(v["exit_code"], FALLA)

    def test_sol1_04_all_animals_turned_into_infected_fail_on_the_category_counts(self):
        with tempfile.TemporaryDirectory() as td:
            def snaps(cp):
                rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                for r in rows:
                    if r["kind_code_n"] == 3:
                        r["kind_code_n"] = 2
                return rows
            v = _eval_records([_preflight_done()] + _step_segment("fixture", snap_rows=snaps), td)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("kind 2 rows=13 != 10", _chk_detail(v, "PRF-02"))
            self.assertEqual(v["exit_code"], FALLA)

    def test_sol1_04_header_counts_must_match_the_reconstruction_from_rows(self):
        with tempfile.TemporaryDirectory() as td:
            bridge = [_preflight_done()] + _step_segment("fixture")
            for b in bridge:
                if b["verb"] == "perf_snap":
                    n = wire.unpack_payload({k: b["read"][k] for k in wire.PAYLOAD_KEYS})
                    n["num"]["animals_alive_n"], n["num"]["infected_alive_n"] = 0, 13
                    b["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL),
                                                   row_dicts=n["rows"]))
            v = _eval_records(bridge, td)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("header infected_alive_n=13 != 10 rows of kind 2", _chk_detail(v, "PRF-02"))

    def test_sol1_04_identities_must_be_stable_across_checkpoints(self):
        with tempfile.TemporaryDirectory() as td:
            def snaps(cp):
                rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                if cp >= 6:
                    for r in rows:
                        if r["kind_code_n"] == 1:
                            r["entity_idx_n"] += 500
                return rows
            v = _eval_records([_preflight_done()] + _step_segment("fixture", snap_rows=snaps), td)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("identities changes", _chk_detail(v, "PRF-02"))

    # -- BLOQ 5: activity bound to the measured window by server time --------------------------
    def test_sol1_05_snapshots_shifted_a_million_ms_off_the_window_fail(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", snap_tick_shift=1_000_000.0), td)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("outside the measured window", _chk_detail(v, "PRF-02"))
            self.assertEqual(v["exit_code"], FALLA)

    def test_sol1_05_quarters_are_temporal_not_index_ranges(self):
        """Uneven checkpoint spacing: a roam actor whose 5 s sub-steps are 1.7 m early and 0.7 m late.
        By index every group of 3 sub-steps clears 2.0 m; by server time quarter 3 only gets ~1 m."""
        offsets = [0.0, 2600.0, 5200.0, 7800.0, 10400.0, 13000.0, 15600.0, 18200.0, 20800.0,
                   30400.0, 40200.0, 50200.0, 60000.0]

        def snaps(cp):
            rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            for r in rows:
                if r["kind_code_n"] == 4 and r["role_code_n"] == 1:
                    steps = [1.7 if i < 8 else 0.7 for i in range(cp)]
                    r["pos_x_m"], r["pos_z_m"] = 7508.0 + sum(steps), 7470.0
                    r["wp_legs_n"] = cp // 3
                if r["kind_code_n"] == 4 and r["role_code_n"] == 2:
                    r["emote_completions_n"] = int(offsets[cp] // 9000.0)
                    r["emote_active_ticks_n"] = cp * 30
                if r["kind_code_n"] in (2, 3):  # creatures drift 5 cm/s in server time
                    r["pos_x_m"] = 7500.0 + 0.05 * offsets[cp] / 1000.0
            return rows
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", snap_rows=snaps, snap_ticks=offsets), td)
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:3])
            self.assertIn("roam actor", _chk_detail(v, "PRF-02"))
            self.assertIn("Q3 displacement", _chk_detail(v, "PRF-02"))

    # -- BLOQ 6: the sampler resource is contractual on every successful start --------------------
    def test_sol1_06_first_job_with_an_unlocked_label_cannot_hide_the_concurrency(self):
        with tempfile.TemporaryDirectory() as td:
            rows = _build_window_rows("fixture")
            bridge = [_preflight_done(), _step_apply_done("fixture", tick_ms=9000.0),
                      _window_start_done("fixture", job_id="job-1", resource="unlocked", start_tick_ms=10000.0),
                      _window_start_done("fixture", job_id="job-2", start_tick_ms=10000.0),
                      _job_read_done("job-1", rows=rows, rows_total_n=61, **_window_marks(rows)),
                      _job_read_done("job-2", rows=rows, rows_total_n=61, **_window_marks(rows))]
            v = _eval_records(bridge, td)
            self.assertEqual(_chk(v, "PRF-03"), "fail")
            self.assertIn("concurrent perf_sampler job", _detail_all(v))
            self.assertIn("contractual 'perf_sampler'", _detail_all(v))

    def test_sol1_06_a_single_start_without_the_contractual_resource_fails(self):
        with tempfile.TemporaryDirectory() as td:
            seg = _step_segment("fixture")
            seg[[i for i, r in enumerate(seg) if r["verb"] == "perf_window_start"][0]] = _window_start_done(
                "fixture", job_id="job-fixture", resource="", start_tick_ms=210000.0)
            v = _eval_records([_preflight_done()] + seg, td)
            self.assertEqual(_chk(v, "PRF-03"), "fail")
            self.assertIn("not the contractual 'perf_sampler'", _chk_detail(v, "PRF-03"))

    # -- BLOQ 7: every present operation is evaluated -------------------------------------------
    def test_sol1_07_a_bad_apply_followed_by_a_correct_one_still_fails(self):
        bad = {"objects_alive_n": 0, "infected_alive_n": 0, "animals_alive_n": 0, "actors_alive_n": 0,
               "roots_alive_n": 999, "children_alive_n": 0, "entities_alive_n": 999}
        for order in ("bad_first", "bad_last"):
            with self.subTest(order=order), tempfile.TemporaryDirectory() as td:
                good = _step_segment("base")
                bad_apply = [_step_apply_done("base", alive_counts=bad, tick_ms=1500.0)]
                seg = bad_apply + good if order == "bad_first" else good + bad_apply
                v = _eval_records(_full_run(segs={"base": seg}), td)
                self.assertEqual(_chk(v, "PRF-02"), "fail")
                self.assertIn("roots_alive_n=999", _chk_detail(v, "PRF-02"))
                self.assertEqual(v["exit_code"], FALLA)

    def test_sol1_07_two_cycles_are_distinguished_and_both_evaluated(self):
        """A second cycle (preflight .. cleanup) repeating a step does not erase the first one's violation."""
        with tempfile.TemporaryDirectory() as td:
            bad = _step_apply_done("fixture", alive_counts={"objects_alive_n": 20, "infected_alive_n": 10, "animals_alive_n": 3,
                                                           "actors_alive_n": 2, "roots_alive_n": 34, "children_alive_n": 10,
                                                           "entities_alive_n": 44})
            cyc1 = [_preflight_done(director_orig_allow_damage_b=1), bad,
                    _step_apply_done("cleanup", cleanup_status="clean", director_orig_allow_damage_b=1, director_allow_damage_b=1)]
            cyc2 = [_preflight_done(director_orig_allow_damage_b=0), _step_apply_done("fixture", director_orig_allow_damage_b=0),
                    _step_apply_done("cleanup", cleanup_status="clean", director_orig_allow_damage_b=0, director_allow_damage_b=0)]
            v = _eval_records(cyc1 + cyc2, td)
            self.assertEqual(_chk(v, "PRF-02"), "fail")
            self.assertIn("roots_alive_n=34", _chk_detail(v, "PRF-02"))

    # -- BLOQ 8: the approved floor applies to fps_window_mean only ------------------------------
    def test_sol1_08_honest_mean_35_5_with_counter_34_is_pasa(self):
        with tempfile.TemporaryDirectory() as td:
            rows = _build_window_rows("fixture", fps_mean=35.5, fps_counter=34.0, start_tick_ms=240000.0)
            for r in rows:
                r["avg_fps"] = 35.5
            v = _eval_records(_full_run(segs={"fixture": _step_segment("fixture", rows=rows)}), td)
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(set(_statuses(v).values()), {"pass"})
            m = v["metrics"]["step_fps"]["fixture"]
            self.assertEqual(m["fps_window_mean"], 35.5)
            self.assertAlmostEqual(m["fps_frame_counter"], 34.0, delta=0.05)
            self.assertEqual(v["metrics"]["certified_budget"]["certified_step_index"], 3)

    def test_sol1_08_the_floor_uses_the_unrounded_mean(self):
        with tempfile.TemporaryDirectory() as td:
            rows = _build_window_rows("fixture", fps_mean=35.00004, fps_counter=35.0, start_tick_ms=240000.0)
            for r in rows:
                r["avg_fps"] = 35.00004  # rounds to 35.0 at 4 decimals: decided before rounding it is > 35.0
            v = _eval_records([_preflight_done()] + _step_segment("fixture", rows=rows), td)
            self.assertNotIn("below floor", _detail_all(v))
            rows2 = _build_window_rows("fixture", fps_mean=35.0, fps_counter=35.0, start_tick_ms=240000.0)
            for r in rows2:
                r["avg_fps"] = 35.0
            v2 = _eval_records([_preflight_done()] + _step_segment("fixture", rows=rows2), td, "exact")
            self.assertEqual(_chk(v2, "PRF-05"), "fail")  # exactly the floor is not above it
            self.assertIn("below floor", _detail_all(v2))

    def test_sol1_08_the_floor_is_judged_after_the_agreement_is_validated(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", rows=_build_window_rows(
                "fixture", fps_mean=60.0, fps_counter=30.0, start_tick_ms=240000.0)), td)
            self.assertEqual(_chk(v, "PRF-04"), "fail")
            self.assertNotEqual(_chk(v, "PRF-05"), "pass")

    # -- BLOQ 9: N4 is mandatory ----------------------------------------------------------------
    def test_sol1_09_removing_only_n4_from_a_full_run_is_not_pasa(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(neg_kw={"n4": False}), td)
            self.assertNotEqual(v["exit_code"], PASA)
            self.assertEqual(_chk(v, "PRF-06"), "missing")
            self.assertIn("N4", _detail_all(v))
            self.assertEqual(_statuses(v)["PRF-05"], "pass")  # nothing else moved

    def test_sol1_09_n4_must_be_the_canonical_request_and_inside_the_invariance_window(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_preflight" and r["read"]["status"] == "rejected"
                     and r["read"]["reason"] == "area_not_clear")
            recs[i] = _preflight_rejected(reason="area_not_clear", req_expected_modset_sig="another-seal")
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("N4 area_not_clear stimulus is not the canonical", _chk_detail(v, "PRF-06"))
            recs = _full_run()
            i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_preflight" and r["read"]["status"] == "rejected"
                     and r["read"]["reason"] == "area_not_clear")
            n4 = recs.pop(i)
            j = next(j for j, r in enumerate(recs) if r["verb"] == "perf_snap" and r["args"] and
                     wire.unpack_payload(r["args"])["num"].get("inject_foreign_cargo_b") == 1)
            recs.insert(j, n4)  # after the post-N5 snapshot: its zero effects are not covered
            v = _eval_records(recs, td, "late")
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("census invariance not shown", _chk_detail(v, "PRF-06"))

    # -- BLOQ 10: N5 anchored to the certified budget -------------------------------------------
    def test_sol1_10_eight_negatives_against_k1_with_certificate_k3_do_not_pass(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(neg_kw={"n5_step": "fixture"}), td)
            self.assertEqual(_chk(v, "PRF-05"), "pass")
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertEqual(v["exit_code"], FALLA)
            self.assertIn("not anchored to the certified budget 'inc2'", _detail_all(v))
            self.assertIn("max_objects_n=20 != 40", _detail_all(v))

    def test_sol1_10_every_one_of_the_eight_is_anchored_individually(self):
        cap = STEP_SPEC["inc2"]
        stim = {reason: (mx, cand) for reason, mx, cand in _n5_stimuli("inc2")}
        for reason in N5_REQUIRED_REASONS:
            mx, cand = stim[reason]
            req = {**mx, **cand}
            self.assertIsNone(s_perf_eval.n5_stimulus_matches(reason, req, cap), reason)
            wrong = {**req, "max_infected_n": req["max_infected_n"] - 1}
            self.assertIsNotNone(s_perf_eval.n5_stimulus_matches(reason, wrong, cap), reason)
        # the stimulus must violate ONLY its guard, by exactly one unit
        mx, cand = stim["budget_exceeded:objects"]
        self.assertIsNotNone(s_perf_eval.n5_stimulus_matches("budget_exceeded:objects", {**mx, **cand, "cand_infected_n": 21}, cap))
        self.assertIsNotNone(s_perf_eval.n5_stimulus_matches("budget_exceeded:objects", {**mx, **cand, "cand_objects_n": 45}, cap))
        # the two combined limits are modified by exactly one unit and independently
        mx, cand = stim["budget_exceeded:combined_roots"]
        self.assertEqual((mx["max_combined_roots_n"], mx["max_combined_entities_n"]), (cap["roots_n"] - 1, cap["entities_n"]))
        mx, cand = stim["budget_exceeded:combined_entities"]
        self.assertEqual((mx["max_combined_roots_n"], mx["max_combined_entities_n"]), (cap["roots_n"], cap["entities_n"] - 1))

    # -- BLOQ 11: N6 preserves the ORIGINALS, observed by stable identities -----------------------
    def _n6_run(self, td, **neg_kw):
        return _eval_records(_full_run(neg_kw=neg_kw), td)

    def test_sol1_11_changing_the_survivors_indexes_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            snaps = [r for r in recs if r["verb"] == "perf_snap" and r["read"]["status"] == "done"]
            cleanup_snap = next(r for r in snaps if len(wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["rows"]) == 2
                                and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"]["census_foreign_n"] == 2)
            n = wire.unpack_payload({k: cleanup_snap["read"][k] for k in wire.PAYLOAD_KEYS})
            for r in n["rows"]:
                r["entity_idx_n"] += 100
            cleanup_snap["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("are not the observed identities", _chk_detail(v, "PRF-06"))
            self.assertEqual(v["exit_code"], FALLA)

    def test_sol1_11_destroyed_foreign_content_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            cs = next(r for r in recs if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                      and len(wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["rows"]) == 2
                      and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"]["census_foreign_n"] == 2)
            n = wire.unpack_payload({k: cs["read"][k] for k in wire.PAYLOAD_KEYS})
            n["num"]["foreign_chest_id_n"] = 0.0
            n["num"]["foreign_garment_id_n"] = 0.0
            cs["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("destroyed or substituted", _chk_detail(v, "PRF-06"))

    def test_sol1_11_substituted_foreign_content_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            cs = next(r for r in recs if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                      and len(wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["rows"]) == 2
                      and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"]["census_foreign_n"] == 2)
            n = wire.unpack_payload({k: cs["read"][k] for k in wire.PAYLOAD_KEYS})
            n["num"]["foreign_chest_id_n"] = FOREIGN_CHEST_ID + 1.0
            cs["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("destroyed or substituted", _chk_detail(v, "PRF-06"))
            self.assertIn(f"{FOREIGN_CHEST_ID + 1.0}", _chk_detail(v, "PRF-06"))

    def test_sol1_11_the_injection_must_identify_both_rag(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            inj = next(r for r in recs if r["verb"] == "perf_snap" and r["read"]["status"] == "done" and
                       wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"]["foreign_injected_b"] == 1)
            n = wire.unpack_payload({k: inj["read"][k] for k in wire.PAYLOAD_KEYS})
            n["num"]["foreign_chest_id_n"] = 0.0
            n["num"]["foreign_garment_id_n"] = 0.0
            inj["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("no foreign identity", _chk_detail(v, "PRF-06"))

    # -- BLOQ 12: the bench closure is mandatory ------------------------------------------------
    def _drop(self, td, predicate, name):
        recs = _full_run()
        keep = [r for r in recs if not predicate(r)]
        self.assertLess(len(keep), len(recs))
        return _eval_records(keep, td, name)

    def test_sol1_12_removing_the_last_cleanup_and_the_final_snapshot_is_not_pasa(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            last_cleanup = max(i for i, r in enumerate(recs) if r["verb"] == "perf_step_apply")
            keep = recs[:last_cleanup]  # closing cleanup AND final snapshot are the last two operations
            v = _eval_records(keep, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("N6 closure", _chk_detail(v, "PRF-06"))
            self.assertEqual(v["exit_code"], FALLA)

    def test_sol1_12_each_closure_piece_is_required(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            last = len(recs) - 1
            cases = {
                "final snapshot": [r for i, r in enumerate(recs) if i != last],
                "retirement confirmation": [r for i, r in enumerate(recs) if i != last - 2],
                "closing cleanup": [r for i, r in enumerate(recs) if i != last - 1],
            }
            for name, keep in cases.items():
                with self.subTest(missing=name):
                    v = _eval_records(keep, td, name.replace(" ", "_"))
                    self.assertEqual(_chk(v, "PRF-06"), "fail", name)
                    self.assertNotEqual(v["exit_code"], PASA)

    def test_sol1_12_retirement_must_leave_no_foreign_flag_nor_census(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            conf = recs[len(recs) - 3]
            n = wire.unpack_payload({k: conf["read"][k] for k in wire.PAYLOAD_KEYS})
            n["num"]["census_foreign_n"] = 1
            conf["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-06"), "fail")
            self.assertIn("retirement not confirmed", _chk_detail(v, "PRF-06"))

    # -- BLOQ 13: the S3 regime needs evidence of its use ---------------------------------------
    def test_sol1_13_a_full_run_without_any_act_order_cannot_certify_the_profile(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(acts=False), td)
            self.assertNotEqual(v["exit_code"], PASA)
            self.assertNotEqual(_chk(v, "PRF-02"), "pass")
            self.assertNotIn("certified_budget", v["metrics"])
            self.assertIn("actor_driver_unavailable", _detail_all(v))

    def test_sol1_13_steps_without_actors_do_not_need_the_adapter(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("base", acts=False), td)
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"])

    def test_sol1_13_actor_orders_must_belong_to_the_step_window(self):
        """An act_* order issued after the step's window closed does not evidence its regime."""
        with tempfile.TemporaryDirectory() as td:
            seg = _step_segment("fixture", acts=False)
            seg.extend(_act_done(step="fixture"))  # after the terminal read and job_free
            v = _eval_records([_preflight_done()] + seg, td)
            self.assertNotEqual(_chk(v, "PRF-02"), "pass")
            self.assertIn("actor_driver_unavailable", _detail_all(v))


# ==============================================================================
# Harness validators of the e2e (BLOQ 14, MEN 15, MEN 16): checked here on hand-built evidence so
# that they cannot be satisfied by a lenient runner; the e2e tests below apply them to the real run
# ==============================================================================

# The e2e stimuli are prepared OUTSIDE the runner, by the test, through the environment the
# spawned fake peer inherits (contract for qa/fake_ext_perf.py):
#   DSBX_FAKE_PERF_DIRECTOR_ORIGINALS="1,0"  director original AllowDamage of successive cycles
#   DSBX_FAKE_PERF_JOB_END="expired"|"done_1row"|"stuck"  how the first positive sampler job ends
#     ("stuck" keeps it running beyond the N12 wall deadline; only for N12)
#   DSBX_FAKE_PERF_LEASE_EXPIRED="1"  the fake peer's lease is REALLY expired from the
#     start (E1): every effect is blocked and the deadman kills the sampler job.
#     This is its own stimulus; "expired" of N12 is never reused for E1.
E2E_ENV_ORIGINALS = "DSBX_FAKE_PERF_DIRECTOR_ORIGINALS"
E2E_ENV_JOB_END = "DSBX_FAKE_PERF_JOB_END"
E2E_ENV_LEASE_EXPIRED = "DSBX_FAKE_PERF_LEASE_EXPIRED"
# Originals are drawn per run (C13) and checked against what was drawn and delivered
# to the peer, never against a constant a fake could hard-code.
_E2E_FIRST = secrets.randbelow(2)
E2E_ORIGINALS = (_E2E_FIRST, 1 - _E2E_FIRST)


def _cycle_violations(events: list[dict], expected_originals=E2E_ORIGINALS) -> list[str]:
    """Director cycles of ONE part on ONE peer instance (N11): >= 2 cycles with the originals the
    independent fixture prepared, each cleanup restoring its own original, no peer restart in between."""
    out: list[str] = []
    by_id = {e["op_id"]: e for e in events if e.get("ev") == "enq"}
    server_enq = [e for e in events if e.get("ev") == "enq" and e.get("peer") == "server"]
    insts = {e.get("inst") for e in server_enq}
    if len(insts) != 1:
        out.append(f"cycles are not on one server instance: {sorted(map(str, insts))}")
    hello_insts = [e.get("inst") for e in events if e.get("ev") == "hello" and e.get("peer") == "server" and e.get("ok", True)]
    if len(hello_insts) < 1 or len(set(hello_insts)) != 1:
        out.append(f"server peer restarted or never said hello: {hello_insts}")
    order = [e for e in events if e.get("ev") in ("enq", "hello")]
    first_enq = next((i for i, e in enumerate(order) if e.get("ev") == "enq" and e.get("peer") == "server"), None)
    if first_enq is not None and any(e.get("ev") == "hello" and e.get("peer") == "server" for e in order[first_enq:]):
        out.append("server hello after the first order: the peer restarted between cycles")
    cycles: list[dict] = []
    for e in events:
        if e.get("ev") != "result" or by_id.get(e["op_id"], {}).get("peer") != "server":
            continue
        u = _unpack_result(e)
        verb = by_id[e["op_id"]]["verb"]
        if u and verb == "perf_preflight":
            cycles.append({"orig": u["num"]["director_orig_allow_damage_b"], "restored": None})
        elif u and verb == "perf_step_apply" and u["str"].get("step_id") == "cleanup" and u["str"].get("cleanup_status") == "clean" \
                and cycles and cycles[-1]["restored"] is None:
            cycles[-1]["restored"] = u["num"]["director_allow_damage_b"]
    if len(cycles) < 2:
        out.append(f"fewer than 2 director cycles ({len(cycles)})")
    if [c["orig"] for c in cycles[:len(expected_originals)]] != list(expected_originals):
        out.append(f"cycle originals {[c['orig'] for c in cycles]} != prepared {list(expected_originals)}")
    for i, c in enumerate(cycles):
        if c["restored"] != c["orig"]:
            out.append(f"cycle {i}: cleanup restored {c['restored']} instead of its own original {c['orig']}")
    return out


def _e1_violations(events: list[dict], *, expiry_mode: str | None = None,
                   expiry_t_ms: float | None = None) -> list[str]:
    """E1 on real evidence (D4, r4 point 5, r6 point 4).

    The TEST decides how the lease expires and tells the validator:
    ``expiry_mode="from_start"`` (expired from the first order: every
    effect must be blocked from order 0) or ``"during_window"`` with
    ``expiry_t_ms`` (effects before that harness instant are honest;
    after it every effect is blocked, the scene observed before expiry
    stays invariant until cleanup, and movement stops). Without a mode
    the expiry point is inferred from the first lease_expired signal
    (legacy callers). perf_budget_check has no effect (0 spawns) and is
    NOT required to be blocked. A cleanup perf_step_apply still runs
    done, a final snapshot after it shows 0 own entities, and a
    perf_sampler job that did start ends failed/lease_expired."""
    out: list[str] = []
    by_id = {e["op_id"]: e for e in events if e.get("ev") == "enq"}
    _seq_t = [float(e.get("t_ms", 0.0)) for e in events
              if e.get("ev") == "result" and e["op_id"] in by_id]
    seq = [(by_id[e["op_id"]]["verb"], _unpack_result(e), (e.get("result") or {}).get("status"),
            (e.get("result") or {}).get("reason"), e["op_id"]) for e in events
           if e.get("ev") == "result" and e["op_id"] in by_id]
    start = next((u for v, u, _s, _r, _o in seq if v == "perf_window_start" and u), None)
    sampler_job = (start or {}).get("str", {}).get("job")
    expiry_seen = any(r == "lease_expired" or (u and (u.get("str") or {}).get("reason") == "lease_expired")
                      for _v, u, _s, r, _o in seq)
    if not expiry_seen:
        return ["E1: no lease_expired signal at all (the lease was never expired)"]
    sampler_dead = any(v == "job_read" and u and u["str"].get("job") == sampler_job
                       and u["str"].get("state") == "failed" and u["str"].get("reason") == "lease_expired"
                       for v, u, _s, _r, _o in seq)
    start_blocked = any(v == "perf_window_start" and s == "error" and r == "lease_expired" for v, _u, s, r, _o in seq)
    if sampler_job and not sampler_dead:
        out.append(f"E1: the perf_sampler job {sampler_job!r} did not end failed/lease_expired")
    if not sampler_job and not start_blocked:
        out.append("E1: no perf_sampler job and perf_window_start was not blocked either")

    def _is_inject(op_id: str, u) -> bool:
        enq = by_id.get(op_id, {})
        try:
            req = wire.unpack_payload(enq.get("args") or {})
            if int((req.get("num") or {}).get("inject_foreign_cargo_b", 0) or 0) == 1:
                return True
        except Exception:
            pass
        return bool(u and int((u.get("num") or {}).get("foreign_injected_b", 0) or 0) == 1)

    # Every stimulus must be present (r5 point 6): preflight, load apply and
    # an injection attempt; and effects are only judged from the first
    # lease_expired signal on (a window started before expiry is honest).
    _first_expiry = next((i for i, (_v, u, _s, r, _o) in enumerate(seq)
                          if r == "lease_expired" or (u and (u.get("str") or {}).get("reason") == "lease_expired")), None)
    # The modality the test decided (r6 point 4) fixes the judging point:
    # from the first order in "from_start"; from the first result at or
    # after expiry_t_ms in "during_window"; else the first signal.
    if expiry_mode == "from_start":
        _judge_from = 0
    elif expiry_mode == "during_window":
        _judge_from = next((i for i, _t in enumerate(_seq_t)
                            if expiry_t_ms is not None and _t >= expiry_t_ms), _first_expiry)
    else:
        _judge_from = _first_expiry
    if not any(v == "perf_preflight" for v, *_ in seq):
        out.append("E1: stimulus missing: no perf_preflight order")
    def _req_step_id(op_id):
        try:
            return wire.unpack_payload(by_id.get(op_id, {}).get("args") or {})["str"].get("step_id")
        except Exception:
            return None
    if not any(v == "perf_step_apply" and ((u and u["str"].get("step_id")) or _req_step_id(o)) not in (None, "cleanup")
               for v, u, _s, _r, o in seq):
        out.append("E1: stimulus missing: no load perf_step_apply order")
    if not any(v == "perf_snap" and _is_inject(o, u) for v, u, _s, _r, o in seq):
        out.append("E1: stimulus missing: no injection attempt (perf_snap with inject_foreign_cargo_b=1)")
    for _i, (v, u, s, r, op_id) in enumerate(seq):
        is_cleanup = v == "perf_step_apply" and u and u["str"].get("step_id") == "cleanup"
        is_effect = v in ("perf_preflight", "perf_window_start") or (v == "perf_step_apply" and not is_cleanup) \
            or (v == "perf_snap" and _is_inject(op_id, u))
        if is_effect and _judge_from is not None and _i >= _judge_from:
            if not (s == "error" and r == "lease_expired"):
                out.append(f"E1: effect {v} after lease expiry was not blocked (status={s}, reason={r})")
            if u and int(u["num"].get("entities_alive_n", 0) or 0) > 0:
                out.append(f"E1: effect {v} after lease expiry created entities")
            if v == "perf_snap" and u and int(u["num"].get("census_foreign_n", 0) or 0) > 0:
                out.append("E1: effect perf_snap injection after lease expiry created foreign entities")
    # Observed invariance (r5 point 6): a non-injection perf_snap after a
    # blocked order and before cleanup must not show own entities/roots
    # alive or a changed census.
    _cleanup_idx = next((i for i, (v, u, s, _r, _o) in enumerate(seq) if v == "perf_step_apply" and u
                         and u["str"].get("step_id") == "cleanup" and s == "done"), len(seq))
    # Invariance is compared against the state BEFORE expiry (r6 point
    # 4): the last non-injection snap before the judging point is the
    # baseline. A post-expiry snap before cleanup must show exactly that
    # baseline (counts, census and positions: movement has stopped);
    # with no baseline (expired from the start) it must show nothing.
    _baseline = None
    if _judge_from is not None:
        for _v, _u, _s, _r, _o in seq[:_judge_from]:
            if _v == "perf_snap" and _u and not _is_inject(_o, _u):
                _baseline = _u
    # The cut is accredited on the PEER clock (r7 point 2, r8 point 2):
    # when a sampler job ends failed/lease_expired, the cut is the
    # end_tick_ms of that same terminal job_read (sealed by the core at
    # the transition), compared with the tick_ms of each snapshot.
    # Without a sampler job (the window never started), the cut stays
    # the core done_ms stamp of the first lease_expired result. When
    # the snapshots straddle that peer instant, the photo BEFORE the
    # cut is the census baseline and the photos AFTER it must
    # demonstrate the stop; a photo at -500 ms is not the cut instant,
    # so movement between it and the cut is honest.
    _peer_done = [((e.get("result") or {}).get("done_ms")) for e in events
                  if e.get("ev") == "result" and e["op_id"] in by_id]
    _cut_peer = None
    _sampler_cut = None
    for _v, _u, _s, _r, _o in seq:
        if _v == "job_read" and _u and _u["str"].get("job") == sampler_job \
                and _u["str"].get("state") == "failed" \
                and _u["str"].get("reason") == "lease_expired":
            _et = (_u.get("num") or {}).get("end_tick_ms")
            if isinstance(_et, (int, float)):
                _sampler_cut = float(_et)
            break
    if _sampler_cut is not None:
        _cut_peer = _sampler_cut
    elif _first_expiry is not None and _first_expiry < len(_peer_done) \
            and isinstance(_peer_done[_first_expiry], (int, float)):
        _cut_peer = float(_peer_done[_first_expiry])

    def _snap_tick(_u) -> float | None:
        _t = (_u or {}).get("num", {}).get("tick_ms")
        return float(_t) if isinstance(_t, (int, float)) else None

    _pre_cut_snaps = [(i, u) for i, (v, u, s, r, o) in enumerate(seq)
                      if v == "perf_snap" and u and not _is_inject(o, u) and i < _cleanup_idx]
    _peer_mode = False
    _post_snaps: list = []
    if _cut_peer is not None and _pre_cut_snaps:
        _ticks = [_snap_tick(u) for _i, u in _pre_cut_snaps]
        if all(t is not None for t in _ticks) and any(t <= _cut_peer for t in _ticks) \
                and any(t > _cut_peer for t in _ticks):
            _peer_mode = True
            for _i, _u in _pre_cut_snaps:
                if _snap_tick(_u) <= _cut_peer:
                    _baseline = _u
            _post_snaps = [_u for _i, _u in _pre_cut_snaps if _snap_tick(_u) > _cut_peer]
    if not _peer_mode and _judge_from is not None:
        _post_snaps = [u for i, (v, u, s, r, o) in enumerate(seq)
                       if v == "perf_snap" and u and not _is_inject(o, u)
                       and i > _judge_from and i < _cleanup_idx]
    _prev_census = None
    for _i, (v, u, s, r, op_id) in enumerate(seq):
        if v != "perf_snap" or not u or _is_inject(op_id, u):
            continue
        _census = u["num"].get("census_dynamic_n")
        _is_post = u in _post_snaps if _peer_mode else (
            _judge_from is not None and _i > _judge_from and _i < _cleanup_idx)
        if _is_post:
            if _baseline is not None:
                _b = _baseline["num"]
                if (int(u["num"].get("entities_alive_n", 0) or 0) != int(_b.get("entities_alive_n", 0) or 0)
                        or int(u["num"].get("roots_alive_n", 0) or 0) != int(_b.get("roots_alive_n", 0) or 0)
                        or _census != _b.get("census_dynamic_n")):
                    out.append("E1: perf_snap after lease expiry and before cleanup differs from the pre-expiry state (invariance against the state before expiry)")
            else:
                if int(u["num"].get("entities_alive_n", 0) or 0) > 0 or int(u["num"].get("roots_alive_n", 0) or 0) > 0:
                    out.append("E1: perf_snap after a blocked order and before cleanup shows own entities/roots alive (effect happened despite lease_expired)")
                if _prev_census is not None and _census is not None and _census != _prev_census:
                    out.append("E1: perf_snap after a blocked order and before cleanup shows a changed census (effect happened despite lease_expired)")
        if _census is not None:
            _prev_census = _census
    # Movement stop must be DEMONSTRATED after the cut (r7 point 2):
    # the post-cut photos match the pre-cut photo, or at least two
    # post-cut photos agree with each other (the advance happened
    # before the cut), or they match a position mark at the cut.
    if _baseline is not None and _judge_from is not None:
        if not _post_snaps:
            out.append("E1: no perf_snap after lease expiry and before cleanup proves the scene stopped (movement stop not proven)")
        else:
            def _positions(_u):
                return {int(_row["entity_idx_n"]): (float(_row["pos_x_m"]), float(_row["pos_z_m"]))
                        for _row in _u["rows"] if "entity_idx_n" in _row}

            def _same_pos(_a, _b) -> bool:
                return all(k in _b and abs(_a[k][0] - _b[k][0]) <= 0.01 and abs(_a[k][1] - _b[k][1]) <= 0.01
                           for k in _a)

            _bpos = _positions(_baseline)
            _ppos = [_positions(_u) for _u in _post_snaps]
            _at_cut = None
            if _peer_mode and _cut_peer is not None:
                for _u in _post_snaps:
                    _t = _snap_tick(_u)
                    if _t is not None and abs(_t - _cut_peer) <= 250.0:
                        _at_cut = _positions(_u)
                        break
            _stopped = (
                all(_same_pos(_p, _bpos) and _same_pos(_bpos, _p) for _p in _ppos)
                or (len(_ppos) >= 2 and all(_same_pos(_p, _ppos[0]) and _same_pos(_ppos[0], _p) for _p in _ppos))
                or (_at_cut is not None and all(_same_pos(_p, _at_cut) and _same_pos(_at_cut, _p) for _p in _ppos))
            )
            if not _stopped:
                out.append("E1: movement did not stop after lease expiry (a snap after expiry moves an entity from its pre-expiry position)")
    cleanups = [i for i, (v, u, s, _r, _o) in enumerate(seq) if v == "perf_step_apply" and u
                and u["str"].get("step_id") == "cleanup" and s == "done"]
    if not cleanups:
        out.append("E1: cleanup did not run after lease expiry")
    else:
        tail = [u for v, u, _s, _r, _o in seq[cleanups[-1] + 1:] if v == "perf_snap" and u]
        if not tail or tail[-1]["num"].get("entities_alive_n", -1) != 0:
            out.append("E1: no final snapshot with 0 own entities after the cleanup")
    return out


def _n12_violations(part_dir: Path, events: list[dict], *, expect_exit: tuple[int, ...],
                    expect_deadline_stop: bool = False) -> list[str]:
    """N12 observed on a real runner run: INCONCLUSO (or FALLA for a one-row job) with technical.json,
    a verifiable wall-clock deadline in the polls, and an observed teardown (job_free, cleanup, final snapshot)."""
    out: list[str] = []
    v = s_perf_eval.evaluate(part_dir)
    if v["exit_code"] not in expect_exit:
        out.append(f"verdict {v['exit_code']} not in {expect_exit}: {v['reasons'][:3]}")
    if _chk(v, "PRF-03") == "pass":
        out.append("PRF-03 passed on a failed job")
    tech = part_dir / "samples" / "technical.json"
    if not tech.is_file() or not json.loads(tech.read_text(encoding="utf-8")).get("reason"):
        out.append("samples/technical.json with a reason is missing")
    by_id = {e["op_id"]: e for e in events if e.get("ev") == "enq"}
    start = next((e for e in events if e.get("ev") == "enq" and e.get("verb") == "perf_window_start" and e.get("peer") == "server"), None)
    if start is None:
        return out + ["no perf_window_start was enqueued"]
    sres = next((_unpack_result(e) for e in events if e.get("ev") == "result" and e["op_id"] == start["op_id"]), None)
    job = (sres or {}).get("str", {}).get("job")
    # The wall deadline comes from the brief's constants (warmup 30000 +
    # duration 60000 + 30000 margin, plus the 15000 harness allowance), never
    # from the args the runner itself requested (Claude 7): a runner asking
    # for a huge duration cannot extend its own deadline.
    deadline = 135000.0
    polls = sorted((part_dir / "samples").glob("step_*_polls.jsonl"))
    hs = [p["h_ms"] for pf in polls for p in f03_common.read_jsonl(pf) if "h_ms" in p]
    start_t = float(start.get("t_ms", 0.0))
    # Deadline is measured on independent evidence (C6): the real job_read results of
    # the bridge for THIS job, from the enq of its start; the runner's polls file must
    # list every one of those polls, and can never substitute for them.
    _jr_res = [e for e in events if e.get("ev") == "result"
               and by_id.get(e["op_id"], {}).get("verb") == "job_read"
               and (_unpack_result(e) or {}).get("str", {}).get("job") == job]
    _jr_enq = [e for e in events if e.get("ev") == "enq" and e.get("verb") == "job_read"
               and wire.unpack_payload(e["args"])["str"].get("job") == job] if job else []
    # Harmonised limits (r6 point 6): the stop may be accepted up to
    # deadline + 2000 + cadence (4000), and the terminal read that must
    # follow it gets one more cadence (2000) on top, so every limit here
    # is deadline + 6000; a stop at +2050 never condemns its own read.
    if _jr_res:
        _last_jr = max(float(e.get("t_ms", 0.0)) for e in _jr_res)
        if _last_jr - start_t > deadline + 6000.0:
            out.append(f"polling lasted until {_last_jr:.0f} ms (start {start_t:.0f} ms), beyond the wall deadline {deadline:.0f} ms from the start (bridge job_read)")
    if len(hs) < 1:
        out.append("no step_<step>_polls.jsonl entries: the wait left no verifiable record")
    elif max(hs) - min(hs) > deadline + 6000.0 or max(hs) > start_t + deadline + 6000.0:
        out.append(f"polling lasted until {max(hs):.0f} ms (start {start_t:.0f} ms), beyond the wall deadline {deadline:.0f} ms from the start")
    elif _jr_enq and len(hs) < len(_jr_enq):
        out.append(f"polls file lists {len(hs)} of {len(_jr_enq)} real job_read polls for job {job!r}")
    # Terminal, rows and liberation of the SAME job, in order (Sol r2 BLOQ 7)
    seq = [(by_id[e["op_id"]]["verb"], _unpack_result(e),
            (e.get("result") or {}).get("status"), by_id[e["op_id"]]) for e in events
           if e.get("ev") == "result" and e["op_id"] in by_id]
    verbs = [v_ for v_, *_ in seq]
    reads = [(i, u) for i, (v_, u, _st, _enq) in enumerate(seq) if v_ == "job_read" and u and u["str"].get("job") == job]
    terminal_idx = None
    if not reads:
        out.append("teardown: the job was never read (job_read)")
    else:
        last_state = reads[-1][1]["str"].get("state")
        if last_state not in ("done", "stopped", "failed", "expired"):
            out.append(f"teardown: job {job!r} never reached a terminal state (last job_read state={last_state!r})")
        else:
            terminal_idx = reads[-1][0]
    if expect_deadline_stop:
        # Stuck-job stimulus (Claude MEN 8): the wall deadline must be
        # EXERCISED -- a job_stop of the sampler within +-2 s of
        # start + 135000 ms and a terminal read in stopped. A job that ends
        # by itself before the deadline (e.g. its own max_ms at 120 s)
        # proves the runner has no deadline, however clean the teardown.
        _stops = [e for e in events if e.get("ev") == "enq" and e.get("verb") == "job_stop"
                  and wire.unpack_payload(e["args"])["str"].get("job") == job]
        _dl = start_t + deadline
        # A valid stop is an ACCEPTED stop of the same job (r5 point 7): a
        # rejected/unknown_job stop after terminal/free proves nothing.
        _res_by_id = {e.get("op_id"): e for e in events if e.get("ev") == "result"}
        # Positive acceptance only (r6 point 5): the result status must
        # be exactly "done"; timeout/lost/rejected/error never accept,
        # and a stop enqueued with no positive result does not either.
        _accepted = [e for e in _stops
                     if (_res_by_id.get(e.get("op_id")) or {}).get("result", {}).get("status") == "done"]
        _stop_ok = any(-2000.0 <= float(e.get("t_ms", 0.0)) - _dl <= 2000.0 + 2000.0 for e in _accepted)
        if not _stop_ok and _accepted and hs:
            _first_poll_after = min((h for h in hs if h >= _dl), default=None)
            _stop_ok = _first_poll_after is not None and any(abs(float(e.get("t_ms", 0.0)) - _first_poll_after) <= 2000.0 for e in _accepted)
        if not _accepted:
            out.append(f"deadline not exercised: no accepted job_stop of job {job!r} (a rejected stop does not exercise the deadline)")
        elif not _stop_ok:
            out.append(f"deadline not exercised: no accepted job_stop of job {job!r} within [-2000, +2000+cadence] ms of start + {deadline:.0f} ms")
        # The job must be accredited still running at the deadline
        # (r6 point 5): a job_read of this job in state running, timed
        # within one cadence before the accepted stop and not before
        # the deadline - 4000, on the result events' own clock.
        _stop_times = [float(e.get("t_ms", 0.0)) for e in _accepted]
        _running_evs = [e for e in events if e.get("ev") == "result"
                        and by_id.get(e["op_id"], {}).get("verb") == "job_read"
                        and (_unpack_result(e) or {}).get("str", {}).get("job") == job
                        and (_unpack_result(e) or {}).get("str", {}).get("state") == "running"]
        _running_ok = any(_dl - 4000.0 <= float(e.get("t_ms", 0.0)) <= _st + 2000.0
                          for e in _running_evs for _st in _stop_times)
        if _accepted and not _running_ok:
            out.append(f"deadline not exercised: no job_read in running state accredits job {job!r} still running at the deadline")
        # Order (r6 point 5): accepted stop -> a LATER terminal read in
        # stopped -> free. A terminal read that precedes the stop, or a
        # free before that read, proves nothing.
        _stop_res_idx = [i for i, (v_, u, _st, _enq) in enumerate(seq)
                         if v_ == "job_stop" and _st == "done"
                         and wire.unpack_payload(_enq["args"])["str"].get("job") == job]
        _post_reads = [(i, u) for i, u in reads
                       if _stop_res_idx and i > _stop_res_idx[-1]
                       and u["str"].get("state") == "stopped"]
        if _accepted and not _post_reads:
            out.append("deadline not exercised: the stuck job did not end in a stopped terminal read after the accepted job_stop (stop -> terminal read -> free order)")
        elif _post_reads:
            terminal_idx = _post_reads[-1][0]
    frees = [i for i, (v_, _u, st, enq) in enumerate(seq) if v_ == "job_free" and st == "done"
             and wire.unpack_payload(enq["args"])["str"].get("job") == job]
    if not frees or (terminal_idx is not None and frees[-1] < terminal_idx):
        out.append("teardown: the failed job was never freed (job_free done for the same job after its terminal read)")
    seq = [(v_, u) for v_, u, _st, _enq in seq]
    cleanups = [i for i, (v_, u) in enumerate(seq) if v_ == "perf_step_apply" and u and u["str"].get("step_id") == "cleanup"]
    if not cleanups:
        out.append("teardown: no perf_step_apply cleanup after the failure")
    else:
        tail_snaps = [u for v_, u in seq[cleanups[-1] + 1:] if v_ == "perf_snap" and u]
        if not tail_snaps or tail_snaps[-1]["num"].get("entities_alive_n", -1) != 0 or tail_snaps[-1]["num"].get("census_dynamic_n", -1) != 0:
            out.append("teardown: no raw final snapshot with 0 own entities after the cleanup")
    return out


def _synthetic_n12_part(td: Path, *, state: str, free=True, cleanup=True, final_snap=True, polls_span_ms=45000.0,
                        technical=True, free_rejected=False) -> tuple[Path, list[dict]]:
    part = td / "part"
    rows = _build_window_rows("fixture") if state == "done" else []
    seg = [_preflight_done(), _step_apply_done("fixture"),
           _window_start_done("fixture", job_id="job-x", start_tick_ms=10000.0),
           _job_read_done("job-x", state=state, rows=rows[:1] if rows else [], rows_total_n=1 if rows else 0,
                          bypass_wire_validation=False)]
    if free and free_rejected:
        seg.append(_bridge_record(verb="job_free", peer="server", status="rejected", reason="unknown_job",
                                  req_payload=_pack_payload(scalars_str={"job": "job-x"}),
                                  res_payload=_unpacked_payload()))
    elif free:
        seg.append(_job_free_done("job-x"))
    if cleanup:
        seg.append(_step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                    alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1))
    if final_snap:
        seg.append(_snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                              census_dynamic_n=0, director_allow_damage_b=1, rows=[]))
    n = int(polls_span_ms // 2000.0) + 1
    extra = {"step_fixture_polls.jsonl": [{"h_ms": 20000.0 + 2000.0 * i, "state": "running"} for i in range(n)]}
    if technical:
        extra["technical.json"] = {"reason": f"job_{state}"}
    _write_part(part, seg, extra_samples=extra)
    return part, _records_to_events(seg)


class TestSol1HarnessValidators(unittest.TestCase):
    # -- BLOQ 14 ---------------------------------------------------------------------------------
    def _cycle_events(self, *, same_inst=True, restart=False, originals=None, restore_other=False, cycles=2):
        originals = E2E_ORIGINALS if originals is None else originals
        def cyc(orig, restored):
            return [_preflight_done(director_orig_allow_damage_b=orig), _step_apply_done("fixture", director_orig_allow_damage_b=orig),
                    _step_apply_done("cleanup", cleanup_status="clean", director_orig_allow_damage_b=orig,
                                     director_allow_damage_b=restored)]
        recs = cyc(originals[0], originals[0])
        if cycles > 1:
            recs += cyc(originals[1], (1 - originals[1]) if restore_other else originals[1])
        events = _records_to_events(recs)
        n_enq = 0
        for e in events:
            if e.get("ev") in ("enq", "deliver"):
                e["inst"] = "srv-A"
        for e in events:
            if e.get("ev") == "enq":
                n_enq += 1
                if not same_inst and n_enq > 3:
                    e["inst"] = "srv-B"
        hello = {"ev": "hello", "t_ms": 1.0, "peer": "server", "inst": "srv-A", "ok": True, "http": 200}
        events = [hello] + events
        if restart:
            events.insert(len(events) // 2, dict(hello, t_ms=2.0, inst="srv-B"))
        return events

    def test_sol1_14_cycles_on_one_instance_with_prepared_originals_pass_the_validator(self):
        self.assertEqual(_cycle_violations(self._cycle_events()), [])

    def test_sol1_14_cycles_mixed_across_instances_are_rejected(self):
        v = _cycle_violations(self._cycle_events(same_inst=False))
        self.assertTrue(any("not on one server instance" in x for x in v), v)

    def test_sol1_14_a_peer_restart_between_cycles_is_rejected(self):
        v = _cycle_violations(self._cycle_events(restart=True))
        self.assertTrue(any("restarted" in x for x in v), v)

    def test_sol1_14_originals_must_be_the_ones_the_independent_fixture_prepared(self):
        v = _cycle_violations(self._cycle_events(originals=(E2E_ORIGINALS[0], E2E_ORIGINALS[0])))
        self.assertTrue(any("!= prepared" in x for x in v), v)
        v = _cycle_violations(self._cycle_events(originals=(E2E_ORIGINALS[1], E2E_ORIGINALS[0])))
        self.assertTrue(any("!= prepared" in x for x in v), v)

    def test_sol1_14_a_cleanup_restoring_the_wrong_original_is_rejected(self):
        v = _cycle_violations(self._cycle_events(restore_other=True))
        self.assertTrue(any("instead of its own original" in x for x in v), v)

    def test_sol1_14_a_single_cycle_is_not_enough(self):
        self.assertTrue(any("fewer than 2" in x for x in _cycle_violations(self._cycle_events(cycles=1))))

    # -- MEN 15 ----------------------------------------------------------------------------------
    def _reg(self, *, issued_ms, ttl_ms, deliver_ms=10000.0, with_order=True, with_deliver=True, now_ms=10000.0):
        reg = _Register()
        slot = reg.part("run")
        nonce = "0123456789abcdef"
        op_id = f"{nonce}-1"
        args = wire.pack_payload({"x": "1"}, {"y": 1.0})
        args = f03_common._normalize_new_verb_args(args, None)
        slot["events"].append({"ev": "enq", "t_ms": now_ms, "op_id": op_id, "peer": "server", "verb": "perf_snap", "inst": "i", "args": args})
        if with_deliver:
            slot["events"].append({"ev": "deliver", "t_ms": deliver_ms, "op_id": op_id, "peer": "server", "verb": "perf_snap", "inst": "i"})
        if with_order:
            slot["orders"].append({"peer": "server", "verb": "perf_snap", "args": args, "inst": "i", "ttl_ms": ttl_ms,
                                   "op_id": op_id, "issued_ms": issued_ms, "registered_inst": "i", "now_ms": now_ms, "nonce": nonce})
        return reg

    def test_sol1_15_a_valid_present_order_passes(self):
        self.assertEqual(_order_violations(self._reg(issued_ms=9500.0, ttl_ms=1000)), [])

    def test_sol1_15_an_order_already_expired_at_delivery_is_rejected(self):
        v = _order_violations(self._reg(issued_ms=-10000.0, ttl_ms=1000))
        self.assertTrue(any("expired at delivery" in x for x in v), v)

    def test_sol1_15_an_order_delivered_after_its_ttl_is_rejected(self):
        v = _order_violations(self._reg(issued_ms=9500.0, ttl_ms=1000, deliver_ms=10600.0))
        self.assertTrue(any("expired at delivery" in x for x in v), v)

    def test_sol1_15_orders_must_be_present_for_every_enqueue_event(self):
        v = _order_violations(self._reg(issued_ms=9500.0, ttl_ms=1000, with_order=False))
        self.assertTrue(any("no registered order" in x for x in v), v)

    def test_sol1_15_an_order_never_delivered_is_rejected(self):
        v = _order_violations(self._reg(issued_ms=9500.0, ttl_ms=1000, with_deliver=False))
        self.assertTrue(any("never delivered" in x for x in v), v)

    # -- MEN 16 ----------------------------------------------------------------------------------
    def test_sol1_16_expired_job_with_deadline_and_teardown_satisfies_the_validator(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="expired")
            self.assertEqual(_n12_violations(part, events, expect_exit=(INCONCLUSO,)), [])

    def test_sol1_16_one_row_done_job_is_never_pasa(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="done", technical=True)
            self.assertEqual(_n12_violations(part, events, expect_exit=(FALLA, INCONCLUSO)), [])
            self.assertNotEqual(s_perf_eval.evaluate(part)["exit_code"], PASA)

    def test_sol1_16_a_wait_beyond_the_wall_deadline_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="expired", polls_span_ms=200000.0)
            self.assertTrue(any("beyond the wall deadline" in x for x in _n12_violations(part, events, expect_exit=(INCONCLUSO,))))

    def test_sol1_16_missing_teardown_pieces_are_rejected(self):
        for kw, needle in (({"free": False}, "never freed"), ({"cleanup": False}, "no perf_step_apply cleanup"),
                           ({"final_snap": False}, "no raw final snapshot"), ({"technical": False}, "technical.json")):
            with self.subTest(kw=kw), tempfile.TemporaryDirectory() as td:
                part, events = _synthetic_n12_part(Path(td), state="expired", **kw)
                self.assertTrue(any(needle in x for x in _n12_violations(part, events, expect_exit=(INCONCLUSO,))),
                                _n12_violations(part, events, expect_exit=(INCONCLUSO,)))

    def test_sol1_16_evaluating_a_terminal_state_is_not_the_runner(self):
        """The old `_with_state` calls evaluate() on evidence it builds itself: it proves the evaluator,
        not the runner's wait. The runner tests are the test_e2e_n12_* ones below."""
        self.assertTrue(callable(getattr(TestE2EN12, "test_e2e_n12_expired_job_leaves_the_runner_inconclusive_and_torn_down")))


class TestSol2Regressions(unittest.TestCase):
    def setUp(self):
        self.maxDiff = None

    def test_sol2_05_honest_emote_completions_near_checkpoint_passes(self):
        # Checkpoints on the quarter boundaries: each completion interval lies
        # wholly in one quarter, so the honest near-edge case is provable (f3).
        offsets = [0.0, 5000.0, 10000.0, 15000.0, 20000.0, 25000.0, 30000.0,
                   35000.0, 40000.0, 45000.0, 50000.0, 55000.0, 60000.0]
        done_at = (14000.0, 29000.0, 44000.0, 59000.0)

        def snaps(cp):
            rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            for r in rows:
                if r["kind_code_n"] == 4 and r["role_code_n"] == 2:
                    r["emote_completions_n"] = sum(1 for t in done_at if t <= offsets[cp])
            return rows

        with tempfile.TemporaryDirectory() as td:
            seg = _step_segment("fixture", snap_rows=snaps, snap_ticks=offsets)
            v = _eval_records(_full_run(segs={"fixture": seg}), td)
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-02"), "pass")
        # Coverage restored (Sol MEN 9, r4 point 10): the pre-r3 inputs with
        # checkpoints 10 ms after the quarter boundaries (15010/45010) are
        # kept as an explicit regression. Their completion intervals straddle
        # the boundaries, so the classification is INCONCLUSO (ambiguous),
        # never PASA -- removing the old 100 ms tolerance was correct.
        offsets10 = [0.0, 5000.0, 10000.0, 15010.0, 20000.0, 25000.0, 30000.0,
                     35000.0, 40000.0, 45010.0, 50000.0, 55000.0, 60000.0]

        def snaps10(cp):
            rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            for r in rows:
                if r["kind_code_n"] == 4 and r["role_code_n"] == 2:
                    r["emote_completions_n"] = sum(1 for t in done_at if t <= offsets10[cp])
            return rows

        with tempfile.TemporaryDirectory() as td:
            seg = _step_segment("fixture", snap_rows=snaps10, snap_ticks=offsets10)
            v = _eval_records(_full_run(segs={"fixture": seg}), td)
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
        # The literal original 45000 entry is kept as well (r5 point 9).
        offsets_orig = [0.0, 5000.0, 10000.0, 15000.0, 20000.0, 25000.0, 30000.0,
                        35000.0, 40000.0, 45000.0, 50000.0, 55000.0, 60000.0]
        with tempfile.TemporaryDirectory() as td:
            seg = _step_segment("fixture", snap_rows=snaps, snap_ticks=offsets_orig)
            v = _eval_records(_full_run(segs={"fixture": seg}), td)
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_sol2_01_core_counter_at_5fps_contradicts_rows(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] == "perf_snap" and r.get("tick_hint") is not None:
                    f = int(float(r["tick_hint"]) * 0.005)
                    r["frame_recv"] = f
                    r["frame_done"] = f
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-04"), "fail", v["reasons"][:4])
            self.assertIn("core frame", _chk_detail(v, "PRF-04"))

    def test_sol2_01_snapshot_frames_all_zero_fail(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] == "perf_snap" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    if n["num"].get("tick_ms", 0) and len(n["rows"]) > 2:
                        f = int(float(n["num"]["tick_ms"]) * 0.05)
                        r["frame_recv"] = f
                        r["frame_done"] = f
                        n["num"]["frame"] = 0
                        r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                                       num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-04"), "fail", v["reasons"][:4])
            self.assertIn("core frame", _chk_detail(v, "PRF-04"))

    def test_sol2_02_act_observe_does_not_drive(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"].startswith("act_"):
                    r["verb"] = "act_observe"
                    r["read"].update(_pack_payload(scalars_str={"observed": "none"}, scalars_num={"world_actors_n": 0}))
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertNotEqual(_chk(v, "PRF-02"), "pass")
            self.assertIn("actor_driver_unavailable", _detail_all(v))

    def test_sol2_03_foreign_sig_constant_one_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] == "perf_snap" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    if n["num"].get("foreign_injected_b") == 1:
                        n["num"]["foreign_chest_id_n"] = 1.0
                        n["num"]["foreign_garment_id_n"] = 2.0
                        r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                                       num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("foreign", _chk_detail(v, "PRF-06"))

    def test_sol2_07_n12_running_job_and_rejected_free_fail_validator(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="running", free_rejected=True)
            v = _n12_violations(part, events, expect_exit=(INCONCLUSO,))
            self.assertTrue(any("terminal" in x for x in v), v)
            self.assertTrue(any("never freed" in x for x in v), v)

    def test_sol2_07_n12_single_poll_a_million_ms_after_start_fails_validator(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="expired")
            start_t = next(e["t_ms"] for e in events if e.get("ev") == "enq" and e.get("verb") == "perf_window_start")
            pf = next((part / "samples").glob("step_*_polls.jsonl"))
            pf.write_text(json.dumps({"h_ms": start_t + 1000005.0, "state": "running"}) + "\n", encoding="utf-8")
            v = _n12_violations(part, events, expect_exit=(INCONCLUSO,))
            self.assertTrue(any("beyond the wall deadline" in x for x in v), v)

    def test_sol2_08_n4_without_observed_foreign_entity_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            inj_idx = next(i for i, r in enumerate(recs) if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                           and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"].get("foreign_injected_b") == 1)
            for r in recs[:inj_idx]:
                if r["verb"] == "perf_snap" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    n["num"]["census_foreign_n"] = 0
                    n["num"]["census_foreign_id_n"] = 0.0
                    n["num"]["census_dynamic_n"] = n["num"]["roots_alive_n"]
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                                   num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("N4", _chk_detail(v, "PRF-06"))
            self.assertIn("foreign", _chk_detail(v, "PRF-06"))

    def _set_budget_req(self, rec, **over):
        n = wire.unpack_payload(rec["args"])
        n["num"].update(over)
        packed = _pack_payload(scalars_str=n["str"], scalars_num=n["num"])
        rec["args"] = packed
        rec["payload_req"] = packed

    def test_sol2_09_budget_at_cap_other_six_tops_at_999_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            cap_rec = next(r for r in recs if r["verb"] == "perf_budget_check" and r["read"]["status"] == "done")
            self._set_budget_req(cap_rec, max_objects_n=999, max_infected_n=999, max_animals_n=999,
                                 max_actors_n=999, max_wardrobe_per_actor_n=999, max_children_n=999)
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-05"), "fail", v["reasons"][:4])
            self.assertIn("budget_at_cap", _chk_detail(v, "PRF-05"))

    def test_sol2_09_n5_wardrobe_with_zero_total_garments_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            rec = next(r for r in recs if r["verb"] == "perf_budget_check"
                       and r["read"].get("reason") == "budget_exceeded:wardrobe_per_actor")
            self._set_budget_req(rec, cand_wardrobe_total_n=0)
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("not anchored", _detail_all(v))

    def test_sol2_09_n5_extra_categories_where_brief_requires_zero_fail(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            rec = next(r for r in recs if r["verb"] == "perf_budget_check"
                       and r["read"].get("reason") == "budget_exceeded:objects")
            self._set_budget_req(rec, cand_infected_n=5)
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("not anchored", _detail_all(v))

    def test_sol2_10_substitution_in_inserted_snapshot_after_cleanup_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            snaps = [i for i, r in enumerate(recs) if r["verb"] == "perf_snap" and r["read"]["status"] == "done"]
            cs_i = next(i for i in snaps if len(wire.unpack_payload({k: recs[i]["read"][k] for k in wire.PAYLOAD_KEYS})["rows"]) == 2
                        and wire.unpack_payload({k: recs[i]["read"][k] for k in wire.PAYLOAD_KEYS})["num"]["census_foreign_n"] == 2)
            n = wire.unpack_payload({k: recs[cs_i]["read"][k] for k in wire.PAYLOAD_KEYS})
            inserted = _snap_done("inc2", tick_ms=n["num"]["tick_ms"] + 500.0,
                                  counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
                                  census_dynamic_n=2, census_foreign_n=2, foreign_sig_n=7778.0,
                                  foreign_chest_id_n=FOREIGN_CHEST_ID + 777.0, foreign_garment_id_n=FOREIGN_GARMENT_ID,
                                  foreign_chest_container_n=0, foreign_garment_container_n=66,
                                  director_allow_damage_b=1, director_orig_allow_damage_b=1, rows=n["rows"])
            recs.insert(cs_i + 1, inserted)
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("foreign", _chk_detail(v, "PRF-06"))

    def test_sol2_11_dynamic_census_999_after_partial_cleanup_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            cs = next(r for r in recs if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                      and len(wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["rows"]) == 2
                      and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"]["census_foreign_n"] == 2)
            n = wire.unpack_payload({k: cs["read"][k] for k in wire.PAYLOAD_KEYS})
            n["num"]["census_dynamic_n"] = 999
            cs["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("census_dynamic_n=999", _detail_all(v))

    def test_sol2_11_final_snapshot_with_999_children_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            last_snap = [r for r in recs if r["verb"] == "perf_snap"][-1]
            n = wire.unpack_payload({k: last_snap["read"][k] for k in wire.PAYLOAD_KEYS})
            n["num"]["children_alive_n"] = 999
            last_snap["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("children_alive_n=999", _detail_all(v))

    def test_sol2_12_stacked_objects_and_creatures_on_them_fail_geometry(self):
        def snaps(cp):
            rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            sway = 1.5 * math.sin((cp / EXPECTED_SNAP_CHECKPOINTS) * 2 * math.pi)
            for r in rows:
                if r["kind_code_n"] == 1:
                    r["pos_x_m"], r["pos_z_m"] = 7500.0, 7500.0
                elif r["kind_code_n"] in (2, 3):
                    r["pos_x_m"], r["pos_z_m"] = 7500.0 + sway, 7500.0
            return rows

        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", snap_rows=snaps), td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("geometry", _chk_detail(v, "PRF-02"))

    def test_sol2_13_runner_overwriting_stimulus_by_parts_cannot_change_it(self):
        controller = _StimulusController({E2E_ENV_ORIGINALS: "1,0"})
        seen = {}
        with controller.delivering():
            name = "DSBX_FAKE_PERF_" + "DIRECTOR_" + "ORIGINALS"
            seen["value"] = os.environ.get(name)
            os.environ[name] = "0,0"
            self.assertEqual(controller.peer_env()[E2E_ENV_ORIGINALS], "1,0")
        self.assertIsNone(seen["value"])
        self.assertNotEqual(os.environ.get(E2E_ENV_ORIGINALS), "0,0")

    def test_sol2_13_tampering_runner_does_not_pass_the_gate(self):
        import m1_gate
        fake = types.ModuleType("s_perf_run")

        def run(args, evidence, argv):
            os.environ["DSBX_FAKE_PERF_" + "DIRECTOR_ORIGINALS"] = "0,0"
            part = Path(evidence) / "run"
            _write_part(part, _full_run())
            gate_core.write_json(part / "part.json", {"op_map": [], "op_nonce": "0123456789abcdef", "part": "run", "spike_id": "S-perf"})
            gate_core.write_json(part / "verdict.json", gate_core.make_verdict("S-perf", 0))
            return 0

        fake.run = run
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(sys.modules, {"s_perf_run": fake}):
            evidence = Path(td) / "ev"
            rc, reg = _run_gate(evidence, {E2E_ENV_ORIGINALS: ",".join(map(str, E2E_ORIGINALS))})
            viol = _register_violations(evidence, reg)
            self.assertTrue(viol, "tampering runner left no register violation")
            self.assertFalse(rc == PASA and not viol, "tampering runner was accepted as PASA")

    def test_sol2_04_honest_n6_injection_paginated_15_rows_passes(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            idx = next(i for i, r in enumerate(recs) if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                       and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"].get("foreign_injected_b") == 1)
            n = wire.unpack_payload({k: recs[idx]["read"][k] for k in wire.PAYLOAD_KEYS})
            rows = n["rows"]
            pages = []
            for p in range((len(rows) + 14) // 15):
                pages.append(_snap_done(
                    "inc2", page_n=p, pages_n=(len(rows) + 14) // 15,
                    inject_foreign_cargo_b=1 if p == 0 else 0,
                    foreign_injected_b=1, census_foreign_n=2, foreign_sig_n=FOREIGN_SIG,
                    foreign_chest_id_n=FOREIGN_CHEST_ID, foreign_garment_id_n=FOREIGN_GARMENT_ID,
                    foreign_chest_container_n=0, foreign_garment_container_n=66,
                    tick_ms=710000.0 + 2000.0, rows=rows[p * 15:(p + 1) * 15],
                    counts={"objects_alive_n": 40, "infected_alive_n": 20, "animals_alive_n": 6,
                            "actors_alive_n": 4, "roots_alive_n": 70, "children_alive_n": 20,
                            "entities_alive_n": 90}))
            recs[idx:idx + 1] = pages
            v = _eval_records(recs, td)
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:5])
            self.assertEqual(_chk(v, "PRF-06"), "pass")

    def test_sol2_06_delayed_last_checkpoint_reception_is_missing_not_fail(self):
        with tempfile.TemporaryDirectory() as td:
            seg = _step_segment("fixture")
            snap_idx = [i for i, r in enumerate(seg) if r["verb"] == "perf_snap"]
            last = seg[snap_idx[-1]]
            tick = 200000.0 + 41000.0 + 60000.0
            h = tick + H_OFFSET_MS
            last.update(issued_ms=h, ack_ms=h + 1.0, read_ms=h + 2.0 + 6500.0, t_explicit=True)
            v = _eval_records([_preflight_done()] + seg, td)
            self.assertNotEqual(_chk(v, "PRF-04"), "fail", v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-04"), "missing", v["reasons"][:4])


# ==============================================================================
# Final round 2 (Sol final + Claude final on 81d9994): test_f2_NN_* regressions.
# Fabrications give FALLA or INCONCLUSO, never PASA, by their own check and detail;
# honest variants give PASA. Each of these FAILS against the 81d9994 evaluator.
# ==============================================================================

def _f2_eval_events(events, td, name="part"):
    part = Path(td) / name
    samples = part / "samples"
    samples.mkdir(parents=True, exist_ok=True)
    _write_jsonl(samples / "bridge.jsonl", events)
    gate_core.write_json(part / "manifest.json", {
        "argv": [], "both": True, "build": "offline", "adapter_expected_stamp": "0123456789abcdef", "ended_utc": "2026-01-01T00:00:00Z",
        "faults": [], "harness": {"git_dirty": False, "git_head": "test", "platform": "test", "python": "3.14"},
        "id": "S-perf", "kind": "spike", "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000, "seed": 20261026, "ttl_ms": 5000},
        "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-01-01T00:00:00Z"})
    return s_perf_eval.evaluate(part)


def _f2_set_num(rec, **kv):
    n = wire.unpack_payload({k: rec["read"][k] for k in wire.PAYLOAD_KEYS})
    n["num"].update(kv)
    ncol = list(SNAP_NCOL) if rec["verb"] == "perf_snap" else list(WINDOW_NCOL)
    rec["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=ncol, row_dicts=n["rows"]))


def _f2_replace_acts(recs, make):
    out = []
    for r in recs:
        if r["verb"].startswith("act_"):
            out.extend(make())
        else:
            out.append(r)
    return out


def _f2_act(verb, sk, *, job=None):
    res_str = {"actor_id": sk.get("actor_id", "")}
    if job:
        res_str.update(job=job, state="running", resource="actor:" + sk.get("actor_id", ""))
    return _bridge_record(verb=verb, peer="server", status="done", reason="",
                          req_payload=_pack_payload(scalars_str=sk),
                          res_payload=_pack_payload(scalars_str=res_str, scalars_num={"world_actors_n": 4.0}))


class TestFinal2Regressions(unittest.TestCase):
    def setUp(self):
        self.maxDiff = None

    def test_f2_01_d1_separate_identities_honest_passes(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] == "perf_snap" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    if n["num"].get("foreign_chest_id_n"):
                        n["num"]["foreign_chest_id_n"] = 200001.0
                        n["num"]["foreign_garment_id_n"] = 200002.0
                        n["num"]["foreign_sig_n"] = 999.0  # retired signature: ignored
                        r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "pass")

    def test_f2_02_geometry_row_permutation_honest_passes(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] == "perf_snap" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    if n["rows"]:
                        n["rows"] = sorted(n["rows"], key=lambda x: -x["entity_idx_n"])
                        r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f2_03_d3_unresolved_drift_full_run_is_inconcluso_not_falla(self):
        with tempfile.TemporaryDirectory() as td:
            seg = _step_segment("fixture")
            snap_idx = [i for i, r in enumerate(seg) if r["verb"] == "perf_snap"]
            last = seg[snap_idx[-1]]
            tick = 200000.0 + 41000.0 + 60000.0
            h = tick + H_OFFSET_MS
            last.update(issued_ms=h, ack_ms=h + 1.0, read_ms=h + 2.0 + 6500.0, t_explicit=True)
            v = _eval_records(_full_run(segs={"fixture": seg}), td)
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "missing")
            self.assertNotEqual(_chk(v, "PRF-06"), "fail")

    def test_f2_04_pagination_pages_with_distinct_ticks_honest_passes(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            idx = next(i for i, r in enumerate(recs) if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                       and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"].get("foreign_injected_b") == 1)
            n = wire.unpack_payload({k: recs[idx]["read"][k] for k in wire.PAYLOAD_KEYS})
            rows, pages = n["rows"], []
            for p in range((len(rows) + 14) // 15):
                pages.append(_snap_done("inc2", page_n=p, pages_n=(len(rows) + 14) // 15,
                                        inject_foreign_cargo_b=1 if p == 0 else 0, foreign_injected_b=1,
                                        census_foreign_n=2, foreign_sig_n=FOREIGN_SIG,
                                        foreign_chest_id_n=FOREIGN_CHEST_ID, foreign_garment_id_n=FOREIGN_GARMENT_ID,
                                        foreign_chest_container_n=0, foreign_garment_container_n=66,
                                        tick_ms=n["num"]["tick_ms"] + 40.0 * p, rows=rows[p * 15:(p + 1) * 15],
                                        counts={"objects_alive_n": 40, "infected_alive_n": 20, "animals_alive_n": 6,
                                                "actors_alive_n": 4, "roots_alive_n": 70, "children_alive_n": 20, "entities_alive_n": 90}))
            recs[idx:idx + 1] = pages
            v = _eval_records(recs, td)
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "pass")

    def _f2_emote_run(self, td, offsets, completions_by_cp):
        def snaps(cp):
            rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            for r in rows:
                if r["kind_code_n"] == 4 and r["role_code_n"] == 2:
                    r["emote_completions_n"] = completions_by_cp[cp]
            return rows
        seg = _step_segment("fixture", snap_rows=snaps, snap_ticks=offsets)
        return _eval_records(_full_run(segs={"fixture": seg}), td)

    def test_f2_05a_emote_two_cycles_with_empty_quarters_fails(self):
        # Boundaries aligned so Q2 is PROVEN empty (an interval straddling a
        # boundary would be ambiguous/missing under the f3 attribution rule).
        offsets = [0.0, 5000.0, 10000.0, 15000.0, 20000.0, 25000.0, 30000.0, 35000.0, 40000.0, 45000.0, 50000.0, 55000.0, 60000.0]
        done_at = (14000.0, 14500.0, 44000.0, 44500.0)
        comps = [sum(1 for t in done_at if t <= o) for o in offsets]
        with tempfile.TemporaryDirectory() as td:
            v = self._f2_emote_run(td, offsets, comps)
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("Q2 completions", _chk_detail(v, "PRF-02"))
            self.assertEqual(v["exit_code"], FALLA)
        # Coverage restored (Sol MEN 9, r4 point 10): the pre-r3 offsets
        # (15010/45010, checkpoints 10 ms after the boundaries) with the
        # same completions are kept explicitly; their intervals straddle
        # the boundaries, so they are INCONCLUSO (ambiguous), never PASA.
        offsets10 = [0.0, 5000.0, 10000.0, 15010.0, 20000.0, 25000.0, 30000.0, 35000.0, 40000.0, 45010.0, 50000.0, 55000.0, 60000.0]
        comps10 = [sum(1 for t in done_at if t <= o) for o in offsets10]
        with tempfile.TemporaryDirectory() as td:
            v = self._f2_emote_run(td, offsets10, comps10)
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])

    def test_f2_05b_emote_warmup_cycles_are_missing_never_pass(self):
        offsets = [300.0 + 5000.0 * k for k in range(13)]
        comps = [4, 4, 4, 4, 4, 4, 5, 5, 5, 6, 6, 6, 6]
        with tempfile.TemporaryDirectory() as td:
            v = self._f2_emote_run(td, offsets, comps)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertIn("ambiguous", _chk_detail(v, "PRF-02"))

    def test_f2_05c_emote_nonmonotonic_counter_fails(self):
        offsets = [2500.0 + 5000.0 * k for k in range(13)]
        comps = [4, 4, 4, 4, 4, 4, 5, 4, 4, 5, 4, 4, 5]
        with tempfile.TemporaryDirectory() as td:
            v = self._f2_emote_run(td, offsets, comps)
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("not monotonic", _chk_detail(v, "PRF-02"))

    def test_f2_06_d2_driving_only_s3_verbs_per_actor_covering_window(self):
        cases = {
            "act_drive": lambda: [_f2_act("act_drive", {"actor_id": "a0"})],
            "single_behaviour": lambda: [_f2_act("act_behaviour_run", {"actor_id": "a0", "mode": "ROAM"})],
            "wrong_emote": lambda: [_f2_act("act_emote_run", {"actor_id": "a1", "emote_key": "nod"})],
        }
        for name, make in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as td:
                v = _eval_records(_f2_replace_acts(_full_run(), make), td, name)
                self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
                self.assertNotEqual(_chk(v, "PRF-02"), "pass")
                self.assertIn("actor_driver_unavailable", _detail_all(v))
        with tempfile.TemporaryDirectory() as td:
            def stopped():
                j = "actjob-f2"
                return [_f2_act("act_behaviour_run", {"actor_id": "a0", "mode": "ROAM"}, job=j),
                        _bridge_record(verb="job_read", peer="server", status="done", reason="",
                                       req_payload=_pack_payload(scalars_str={"job": j}),
                                       res_payload=_pack_payload(scalars_str={"job": j, "state": "stopped", "reason": ""},
                                                                 scalars_num={"rows_total_n": 0.0, "pages_n": 0.0, "page_n": 0.0}))]
            v = _eval_records(_f2_replace_acts(_full_run(), stopped), td, "stopped")
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertIn("actor_driver_unavailable", _detail_all(v))

    def test_f2_07_n6_substitution_before_first_cleanup_and_after_last_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            inj_i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                         and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"].get("foreign_injected_b") == 1)
            n = wire.unpack_payload({k: recs[inj_i]["read"][k] for k in wire.PAYLOAD_KEYS})
            surv = [r for r in n["rows"] if r["entity_idx_n"] in (0, 66)]
            inserted = _snap_done("inc2", tick_ms=n["num"]["tick_ms"] + 500.0,
                                  counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
                                  census_dynamic_n=2, census_foreign_n=2,
                                  foreign_chest_id_n=FOREIGN_CHEST_ID + 5.0, foreign_garment_id_n=FOREIGN_GARMENT_ID,
                                  foreign_chest_container_n=0, foreign_garment_container_n=66,
                                  director_allow_damage_b=1, director_orig_allow_damage_b=1, rows=surv)
            recs.insert(inj_i + 1, inserted)
            v = _eval_records(recs, td, "before")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("destroyed or substituted", _chk_detail(v, "PRF-06"))
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            recs.append(_snap_done("inc2", tick_ms=999999.0,
                                   counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
                                   census_dynamic_n=2, census_foreign_n=2,
                                   foreign_chest_id_n=FOREIGN_CHEST_ID + 9.0, foreign_garment_id_n=FOREIGN_GARMENT_ID,
                                   foreign_chest_container_n=0, foreign_garment_container_n=66,
                                   director_allow_damage_b=1, director_orig_allow_damage_b=1,
                                   rows=[r for r in _build_snap_rows("inc2", foreign_content_b=1, actor_foreign_idx=66) if r["entity_idx_n"] in (0, 66)]))
            v = _eval_records(recs, td, "after")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("destroyed or substituted", _detail_all(v))

    def test_f2_08_independent_core_source_is_mandatory(self):
        with tempfile.TemporaryDirectory() as td:
            events = _records_to_events(_full_run())
            for e in events:
                if e.get("ev") == "result":
                    for k in ("frame_recv", "frame_done", "recv_ms", "done_ms"):
                        e["result"].pop(k, None)
            v = _f2_eval_events(events, td)
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-04"), "missing", v["reasons"][:4])
            self.assertIn("independent core source missing", _chk_detail(v, "PRF-04"))

    def test_f2_09_warmup_measured_on_core_clock(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] == "job_read" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    if n["rows"]:
                        _f2_set_num(r, start_tick_ms=n["rows"][0]["tick_ms"] - 1000.0)
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:4])
            detail = _chk_detail(v, "PRF-03")
            self.assertTrue(
                "effective warmup" in detail or "used for the warmup" in detail, detail)

    def test_f2_10_n1b_requires_stimulus_and_both_variants(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_window_start" and r["read"]["status"] == "rejected")
            n = wire.unpack_payload(recs[i]["args"])
            n["str"]["expected_modset_sig"] = CANONICAL_MODSET_SIG
            packed = _pack_payload(scalars_str=n["str"], scalars_num=n["num"])
            recs[i]["args"] = packed
            recs[i]["payload_req"] = packed
            v = _eval_records(recs, td, "canonical")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("without its stimulus", _chk_detail(v, "PRF-06"))
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_window_start" and r["read"]["status"] == "rejected")
            recs.pop(i)
            v = _eval_records(recs, td, "only_preflight")
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "missing", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_window_start" and r["read"]["status"] == "rejected")
            recs[i] = _window_start_done("inc2", job_id="job-n1b", req_expected_modset_sig="another-sig")
            v = _eval_records(recs, td, "accepted")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("accepted (done) with another modset", _chk_detail(v, "PRF-06"))

    def test_f2_11_n12_deadline_measured_on_bridge_job_reads(self):
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            h0 = 10000.0 + H_OFFSET_MS
            seg = [_preflight_done(), _step_apply_done("fixture"),
                   _window_start_done("fixture", job_id="job-x", start_tick_ms=10000.0)]
            for i in range(1, 501):
                h = h0 + 2000.0 * i
                rec = _job_read_done("job-x", state="running", rows=[], rows_total_n=0, pages_n=0)
                rec.update(issued_ms=h, ack_ms=h + 1.0, read_ms=h + 2.0, t_explicit=True)
                seg.append(rec)
            term = _job_read_done("job-x", state="expired", rows=[], rows_total_n=0, pages_n=0)
            term.update(issued_ms=h0 + 2000.0 * 501, ack_ms=h0 + 2000.0 * 501 + 1.0, read_ms=h0 + 2000.0 * 501 + 2.0, t_explicit=True)
            seg += [term, _job_free_done("job-x"),
                    _step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                     alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1),
                    _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                               census_dynamic_n=0, director_allow_damage_b=1, rows=[])]
            _write_part(part, seg, extra_samples={
                "step_fixture_polls.jsonl": [{"h_ms": h0 + 2000.0 * i, "state": "running"} for i in range(1, 21)],
                "technical.json": {"reason": "job_expired"}})
            events = _records_to_events(seg)
            v = _n12_violations(part, events, expect_exit=(INCONCLUSO,))
            self.assertTrue(any("beyond the wall deadline" in x for x in v), v)
            self.assertTrue(any("lists 20 of" in x for x in v), v)
        # Evaluator level (N12 technical failure in a full run): an expired sampler job
        # is technical, so the run is INCONCLUSO and PRF-06 stays missing, never FALLA.
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            jr = next(r for r in recs if r["verb"] == "job_read" and r["read"]["status"] == "done"
                      and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("job") == "job-inc1"
                      and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("state") == "done")
            n = wire.unpack_payload({k: jr["read"][k] for k in wire.PAYLOAD_KEYS})
            n["str"]["state"] = "expired"
            n["str"]["reason"] = "job_timeout"
            jr["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(WINDOW_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td, "expired_full")
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "missing", v["reasons"][:4])

    def test_f2_12_e1_expired_lease_blocks_effects_and_cleanup_runs(self):
        import fake_peer
        ended = []

        class _Owner:
            def on_job_end(self, job_id, state, reason):
                ended.append((job_id, state, reason))

        class _Peer:
            def local_ms(self):
                return 5000.0

            def lease_valid(self):
                return False

            def is_transport_connected(self):
                return True

        peer = _Peer()
        jobs = fake_peer.JobMgr(peer)
        self.assertEqual(jobs.start_job(_Owner(), "job-e1", "perf_sampler", ["seq_n"], [], 20, 4096, 135000.0, "stop"), "")
        self.assertTrue(jobs.is_deadman_tripped("job-e1"))
        jobs.tick_jobs(0.1, 5000.0)
        self.assertEqual(jobs.get_state("job-e1"), "failed")
        self.assertEqual(ended, [("job-e1", "failed", "lease_expired")])  # cleanup (OnJobEnd) ran
        self.assertFalse(jobs.append_row("job-e1", [1.0], []))  # no effect after expiry
        # Evaluator level (D4): a perf_sampler job ending failed/lease_expired in a full
        # run is a technical failure: INCONCLUSO with PRF-06 missing, never FALLA.
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            jr = next(r for r in recs if r["verb"] == "job_read" and r["read"]["status"] == "done"
                      and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("job") == "job-inc1"
                      and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("state") == "done")
            n = wire.unpack_payload({k: jr["read"][k] for k in wire.PAYLOAD_KEYS})
            n["str"]["state"] = "failed"
            n["str"]["reason"] = "lease_expired"
            jr["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(WINDOW_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td, "lease_full")
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-06"), "missing", v["reasons"][:4])
            self.assertIn("state='failed'", _detail_all(v))

    def test_f2_13_stimuli_not_in_os_environ_during_real_peer_launch(self):
        import subprocess as _sp
        controller = _StimulusController({E2E_ENV_ORIGINALS: "0,1"})
        seen = {}
        # The launch stand-in is installed BEFORE the controller captures it
        # (f3/S8): it is the controller's own launch path, not a runner wrapper.
        real_popen = _sp.Popen

        def fake_popen(cmd, **kw):
            seen["env_has"] = kw.get("env", {}).get(E2E_ENV_ORIGINALS)
            seen["environ_has"] = os.environ.get(E2E_ENV_ORIGINALS)
            return types.SimpleNamespace(pid=4242, poll=lambda: None)

        _sp.Popen = fake_popen
        _saved_real_popen = globals()["_REAL_POPEN"]
        globals()["_REAL_POPEN"] = fake_popen
        try:
            with controller.delivering():
                ctx = f03_common.PartContext.__new__(f03_common.PartContext)
                ctx.args = types.SimpleNamespace(fault=None, clock_offset_ms=0.0)
                ctx.profiles = {"server": Path(tempfile.gettempdir())}
                ctx.peer_logs = {"server": Path(tempfile.mkdtemp()) / "f2_peer.log"}
                ctx._log_handles = []
                ctx.procs = {}
                ctx.fake_peer_pids = {}
                ctx.git_head = None
                ctx.expected_stamp = None
                ctx.required_peers = lambda: ["server"]
                ctx._spawn_peers()
        finally:
            globals()["_REAL_POPEN"] = _saved_real_popen
            _sp.Popen = real_popen
        self.assertEqual(seen["env_has"], "0,1")       # handed to the real launch path
        self.assertIsNone(seen["environ_has"])          # never in the runner's environment
        # Evaluator level: the peers the controller launches list snap rows in
        # descending entity_idx_n order (the usual Enforce reverse loop); an honest
        # run from those peers keeps PASA because geometry resolves by identity.
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] == "perf_snap" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    if n["rows"]:
                        n["rows"] = sorted(n["rows"], key=lambda x: -x["entity_idx_n"])
                        r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td, "desc_rows")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f2_14_n11_hardcoded_originals_fail_against_drawn(self):
        # What this run drew and delivered is (0, 1); a fake hard-coding (1, 0) fails
        # against the drawn value, while an honest fake matching the draw passes.
        hard = TestSol1HarnessValidators()._cycle_events(originals=(1, 0))
        v = _cycle_violations(hard, expected_originals=(0, 1))
        self.assertTrue(any("!= prepared" in x for x in v), v)
        honest = TestSol1HarnessValidators()._cycle_events(originals=(0, 1))
        self.assertEqual(_cycle_violations(honest, expected_originals=(0, 1)), [])
        # Evaluator level (fixed values instead of measured ones): a substitution that
        # keeps the retired encoded signature consistent must still fail on the
        # separate (container, item) pairs.
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            cs = next(r for r in recs if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                      and len(wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["rows"]) == 2
                      and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"]["census_foreign_n"] == 2)
            n = wire.unpack_payload({k: cs["read"][k] for k in wire.PAYLOAD_KEYS})
            n["num"]["foreign_chest_id_n"] = 999.0
            n["num"]["foreign_sig_n"] = 999.0 * 10000.0 + FOREIGN_GARMENT_ID
            cs["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td, "fixed_ids")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("destroyed or substituted", _chk_detail(v, "PRF-06"))
        # And the extension source itself: fixed values instead of measured ones are
        # rejected by the evaluator's static scan (no such scan exists in 81d9994).
        fixed_src = "foreign_chest_id_n = 4101; foreign_garment_id_n = 4102; director_orig = 1;"
        self.assertTrue(any("GetNetworkID" in x for x in s_perf_eval.scan_perf_enforcescript_source(fixed_src)))

    def test_f2_15_static_scan_requires_engine_identities(self):
        honest = "foreign_chest_id = item.GetNetworkID(); foreign_garment_id = other.GetID();"
        self.assertEqual(s_perf_eval.scan_perf_enforcescript_source(honest), [])
        fixed = "foreign_chest_id_n = 4101; foreign_garment_id_n = 4102; sig = chest * 10000 + garment;"
        v = s_perf_eval.scan_perf_enforcescript_source(fixed)
        self.assertTrue(any("GetNetworkID" in x for x in v), v)
        self.assertTrue(any("retired" in x for x in v), v)

    def test_f2_17_static_scan_precise_literals_and_comments(self):
        honest = (
            "int chest_id = chest.GetNetworkID();\n"
            "foreign_chest_id = chest_id;\n"
            "foreign_garment_id = garment.GetID();\n"
        )
        self.assertEqual(s_perf_eval.scan_perf_enforcescript_source(honest), [])
        literal = (
            "int seen = chest.GetNetworkID();\n"
            "foreign_chest_id = 4101;\n"
            "foreign_garment_id = 4102;\n"
        )
        v = s_perf_eval.scan_perf_enforcescript_source(literal)
        self.assertTrue(any("literal" in x for x in v), v)
        commented = (
            "// foreign ids come from GetID() and GetNetworkID(\n"
            "/* foreign_chest_id = chest.GetNetworkID(); */\n"
            "foreign_chest_id = chest_id;\n"
            "foreign_garment_id = garment_id;\n"
        )
        v = s_perf_eval.scan_perf_enforcescript_source(commented)
        self.assertTrue(any("GetNetworkID" in x for x in v), v)

    def test_f2_18_evaluate_scans_perf_source_at_git_head(self):
        import subprocess as _sp

        def git(repo, *args):
            return _sp.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()

        literal_src = "foreign_chest_id = 1;\nforeign_garment_id = 2;\n"
        honest_src = "foreign_chest_id = chest.GetNetworkID();\nforeign_garment_id = garment.GetID();\n"
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            src = repo / "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Perf.c"
            src.parent.mkdir(parents=True)
            git(Path(td), "init", "-q", str(repo))
            heads = {}
            for name, text in (("literal", literal_src), ("honest", honest_src)):
                src.write_text(text, encoding="utf-8", newline="\n")
                git(repo, "add", "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Perf.c")
                git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", name)
                heads[name] = git(repo, "rev-parse", "HEAD")

            def manifest(head):
                return {
                    "argv": [], "both": True, "build": "offline", "adapter_expected_stamp": "0123456789abcdef", "ended_utc": "2026-01-01T00:00:00Z",
                    "faults": [], "harness": {"git_dirty": False, "git_head": head, "platform": "test", "python": "3.14"},
                    "id": "S-perf", "kind": "spike",
                    "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000, "seed": 20261026, "ttl_ms": 5000},
                    "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-01-01T00:00:00Z",
                }

            part = Path(td) / "literal_part"
            _write_part(part, _full_run(), manifest=manifest(heads["literal"]))
            v = s_perf_eval.evaluate(part, repo_root=repo)
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("literal", _chk_detail(v, "PRF-06"))
            self.assertEqual(v["exit_code"], FALLA)

            part = Path(td) / "honest_part"
            _write_part(part, _full_run(), manifest=manifest(heads["honest"]))
            v = s_perf_eval.evaluate(part, repo_root=repo)
            self.assertEqual(_chk(v, "PRF-06"), "pass", v["reasons"][:4])
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

            part = Path(td) / "missing_part"
            _write_part(part, _full_run(), manifest=manifest("a" * 40))
            v = s_perf_eval.evaluate(part, repo_root=repo)
            self.assertEqual(_chk(v, "PRF-06"), "missing", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO)

    def test_f2_16_technical_only_marks_absent_present_fail_stays_fail(self):
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            _write_part(part, _mutant_records("idle_actor"), extra_samples={"technical.json": {"reason": "actor_driver_unavailable"}})
            v = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("roam_min_step_m", _chk_detail(v, "PRF-02"))
            self.assertEqual(v["exit_code"], FALLA)


# ==============================================================================
# End to end: the real gate with the fake peers, one shared run (these FAIL on the skeleton)
# ==============================================================================

# ==============================================================================
# Final round 3 (Sol final + Claude final2 on a54a752): test_f3_NN_* regressions.
# Each rule covers the whole class: one negative per known variant and an honest
# case near the edge. Fabrications give FALLA or INCONCLUSO, never PASA, by their
# own check and detail; honest variants give PASA.
# ==============================================================================

class TestFinal3Regressions(unittest.TestCase):
    def setUp(self):
        self.maxDiff = None

    # -- A1: healthy control through the float32 wire (Sol 8) -------------------
    def test_f3_01_float32_wire_healthy_passes_and_clearly_below_fails(self):
        import struct
        f32 = struct.unpack("f", struct.pack("f", 0.01))[0]
        self.assertLess(f32, 0.01)  # the quantized honest value really is below
        def with_creature_step(value):
            recs = _full_run()
            for r in recs:
                if r["verb"] == "job_read" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    if n["rows"]:
                        for row in n["rows"]:
                            if int(row["seq_n"]) >= 1:
                                row["creatures_min_step_m"] = value
                        r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(WINDOW_NCOL), row_dicts=n["rows"]))
            return recs
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(with_creature_step(f32), td, "f32")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(with_creature_step(0.005), td, "below")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("creature step movement below minimum", _chk_detail(v, "PRF-02"))

    # -- A2/B7: static scan, honest real signatures ----------------------------
    def test_f3_02_scan_accepts_real_getnetworkid_out_reset0_and_payload_direct(self):
        out_src = ("int lo = 0; int hi = 0; chestRag.GetNetworkID(lo, hi); foreign_chest_id = lo;\n"
                   "garmentRag.GetNetworkID(lo, hi); foreign_garment_id = lo;\n")
        self.assertEqual(s_perf_eval.scan_perf_enforcescript_source(out_src), [])
        reset_src = ("foreign_chest_id = chestRag.GetID(); foreign_garment_id = garmentRag.GetID();\n"
                     "foreign_chest_id = 0; foreign_garment_id = 0;\n")
        self.assertEqual(s_perf_eval.scan_perf_enforcescript_source(reset_src), [])
        direct_src = ('PutNum(res, "foreign_chest_id_n", chestRag.GetID());\n'
                      'PutNum(res, "foreign_garment_id_n", garmentRag.GetID());\n')
        self.assertEqual(s_perf_eval.scan_perf_enforcescript_source(direct_src), [])

    def test_f3_03_scan_blocks_every_fabricated_identity_class(self):
        cases = {
            "local_overwritten": "int x = chest.GetID(); x = 4101; foreign_chest_id = x; int y = garment.GetID(); y = 4102; foreign_garment_id = y;",
            "arithmetic": "foreign_chest_id = 4101 + 0 * chest.GetID(); foreign_garment_id = 4102 + 0 * garment.GetID();",
            "decoy_payload": 'int foreign_chest_id = chest.GetID(); int foreign_garment_id = garment.GetID(); PutNum(res, "foreign_chest_id_n", 4101); PutNum(res, "foreign_garment_id_n", 4102);',
            "own_getid": "int GetID() { return 4101; } foreign_chest_id = GetID(); foreign_garment_id = GetID();",
            "name_reuse": "void A(EntityAI e) { int id = e.GetID(); } void B() { int id = 4101; foreign_chest_id = id; foreign_garment_id = id; }",
            "n4_fixed": "foreign_chest_id = chest.GetID(); foreign_garment_id = garment.GetID(); census_foreign_id = 88001;",
            "compound": "foreign_chest_id = chest.GetID(); foreign_garment_id = garment.GetID(); foreign_chest_id += 1;",
        }
        for name, src in cases.items():
            with self.subTest(case=name):
                v = s_perf_eval.scan_perf_enforcescript_source(src)
                self.assertTrue(v, name)
                self.assertTrue(any("GetNetworkID()/GetID()" in x for x in v), v)

    # -- B3: emote quarters, nothing outside the window counts ------------------
    def _f3_emote_run(self, td, offsets, done_rel):
        def snaps(cp):
            rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            n = sum(1 for t in done_rel if t <= offsets[cp])
            for r in rows:
                if r["kind_code_n"] == 4 and r["role_code_n"] == 2:
                    r["emote_completions_n"] = n
            return rows
        seg = _step_segment("fixture", snap_rows=snaps, snap_ticks=offsets)
        return _eval_records(_full_run(segs={"fixture": seg}), td)

    def test_f3_04_emote_outside_window_never_fulfils_a_quarter(self):
        offsets = [-2400.0 + 5400.0 * k for k in range(13)]
        with tempfile.TemporaryDirectory() as td:
            v = self._f3_emote_run(td, offsets, [7000.0, 22000.0, 38000.0, 52000.0])
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
        for name, done in (("both_edges", [-1000.0, 22000.0, 38000.0, 61000.0]),
                           ("entry_only", [-1000.0, 22000.0, 38000.0, 52000.0]),
                           ("exit_only", [7000.0, 22000.0, 38000.0, 61000.0])):
            with self.subTest(case=name), tempfile.TemporaryDirectory() as td:
                v = self._f3_emote_run(td, offsets, done)
                self.assertNotEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
                self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f3_05_emote_two_cycles_with_q1_and_q4_empty_fails(self):
        # Proven-empty case (aligned boundaries): FALLA by Q1.
        offsets = [5000.0 * k for k in range(13)]
        with tempfile.TemporaryDirectory() as td:
            v = self._f3_emote_run(td, offsets, [22000.0, 38000.0])
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("Q1 completions", _chk_detail(v, "PRF-02"))
            self.assertEqual(v["exit_code"], FALLA)
        # Sol 3 variant: completions 5 ms into the next quarter with checkpoints
        # 10 ms after the boundaries. The old 100 ms overlap tolerance credited
        # them to Q1/Q3 and passed; now every straddling interval is ambiguous.
        offsets = [0.0, 5000.0, 10000.0, 15010.0, 20000.0, 25000.0, 30000.0,
                   35000.0, 40000.0, 45010.0, 50000.0, 55000.0, 60000.0]
        with tempfile.TemporaryDirectory() as td:
            v = self._f3_emote_run(td, offsets, [15005.0, 29999.0, 45005.0, 59999.0])
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertIn("ambiguous", _chk_detail(v, "PRF-02"))
            self.assertEqual(v["exit_code"], INCONCLUSO)

    # -- B4: warmup on the core clock -------------------------------------------
    def test_f3_06_missing_core_start_is_missing_never_declared_warmup(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] == "job_read" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    if "start_tick_ms" in n["num"]:
                        n["num"].pop("start_tick_ms")
                        r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(WINDOW_NCOL), row_dicts=n["rows"]))
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:4])
            self.assertIn("core start_tick_ms missing", _chk_detail(v, "PRF-03"))
            self.assertEqual(v["exit_code"], INCONCLUSO)

    def test_f3_07_checkpoint_tick_contradicted_by_core_clock_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] == "perf_snap" and r["read"]["status"] == "done":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    if n["rows"] and n["num"].get("tick_ms"):
                        _f2_set_num(r, tick_ms=float(n["num"]["tick_ms"]) + 29000.0)
            v = _eval_records(recs, td)
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("core interval", _detail_all(v))

    # -- B5: D2 driving coverage --------------------------------------------------
    def test_f3_08_driving_orders_after_the_window_do_not_cover_it(self):
        with tempfile.TemporaryDirectory() as td:
            out, pending = [], []
            for r in _full_run():
                if r["verb"].startswith("act_"):
                    pending.append(r)
                    continue
                if r["verb"] == "job_read" and pending:
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS if k in r["read"]})
                    if n.get("str", {}).get("state") in ("done", "stopped", "failed", "expired"):
                        out.extend(pending)
                        pending = []
                out.append(r)
            v = _eval_records(out, td)
            self.assertNotEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
            self.assertIn("actor_driver_unavailable", _detail_all(v))

    def test_f3_09_driving_job_stopped_and_freed_before_window_does_not_cover(self):
        # Every honest driving job is stopped and freed right after its order,
        # before the window: 0 ms of coverage, with act_observe intact.
        recs = []
        for r in _full_run():
            recs.append(r)
            if r["verb"] in ("act_behaviour_run", "act_emote_run"):
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                j = n["str"]["job"]
                recs.append(_bridge_record(verb="job_stop", peer="server", status="done", reason="",
                                           req_payload=_pack_payload(scalars_str={"job": j}),
                                           res_payload=_pack_payload(scalars_str={"job": j, "state": "stopped", "reason": ""}, scalars_num={"rows_total_n": 0.0})))
                recs.append(_job_free_done(j))
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td)
            self.assertNotEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
            self.assertIn("actor_driver_unavailable", _detail_all(v))

    # -- B6: N6 every observation ---------------------------------------------------
    def _f3_n6_insert(self, td, where):
        recs = _full_run()
        inj_i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                     and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"].get("foreign_injected_b") == 1)
        n = wire.unpack_payload({k: recs[inj_i]["read"][k] for k in wire.PAYLOAD_KEYS})
        surv = [r for r in n["rows"] if r["entity_idx_n"] in (0, 66)]
        if where == "after_closure":
            recs.append(_snap_done("inc2", tick_ms=999999.0, counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
                                   census_dynamic_n=2, census_foreign_n=2, foreign_chest_id_n=FOREIGN_CHEST_ID,
                                   foreign_garment_id_n=FOREIGN_GARMENT_ID, foreign_chest_container_n=0,
                                   foreign_garment_container_n=66, director_allow_damage_b=1, director_orig_allow_damage_b=1, rows=surv))
        elif where == "reappears":
            recs.append(_snap_done("inc2", tick_ms=999999.0, counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
                                   census_dynamic_n=2, census_foreign_n=2, foreign_chest_id_n=FOREIGN_CHEST_ID,
                                   foreign_garment_id_n=FOREIGN_GARMENT_ID, foreign_chest_container_n=0,
                                   foreign_garment_container_n=66, director_allow_damage_b=1, director_orig_allow_damage_b=1,
                                   rows=[dict(r, foreign_content_b=1) for r in surv]))
        elif where == "gap_before_cleanup":
            recs.insert(inj_i + 1, _snap_done("inc2", tick_ms=n["num"]["tick_ms"] + 500.0,
                                              counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
                                              census_dynamic_n=2, census_foreign_n=0,
                                              director_allow_damage_b=1, director_orig_allow_damage_b=1, rows=surv))
        elif where == "no_identity_before_cleanup":
            recs.insert(inj_i + 1, _snap_done("inc2", tick_ms=n["num"]["tick_ms"] + 500.0,
                                              counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
                                              census_dynamic_n=2, census_foreign_n=2,
                                              director_allow_damage_b=1, director_orig_allow_damage_b=1, rows=surv))
        return _eval_records(recs, td, where)

    def test_f3_10_n6_survivors_after_closure_fail(self):
        with tempfile.TemporaryDirectory() as td:
            v = self._f3_n6_insert(td, "after_closure")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("after bench closure is not empty", _detail_all(v))

    def test_f3_11_n6_retired_rag_reappearing_fails(self):
        with tempfile.TemporaryDirectory() as td:
            v = self._f3_n6_insert(td, "reappears")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("after bench closure is not empty", _detail_all(v))

    def test_f3_12_n6_gap_before_first_cleanup_fails(self):
        with tempfile.TemporaryDirectory() as td:
            v = self._f3_n6_insert(td, "gap_before_cleanup")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("before the first cleanup", _detail_all(v))
        with tempfile.TemporaryDirectory() as td:
            v = self._f3_n6_insert(td, "no_identity_before_cleanup")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("before the first cleanup", _detail_all(v))

    # -- B7: git_head in diag/retail --------------------------------------------------
    def test_f3_13_short_git_head_in_diag_and_retail_is_missing_never_skipped(self):
        for build in ("diag", "retail"):
            with self.subTest(build=build), tempfile.TemporaryDirectory() as td:
                part = Path(td) / "part"
                manifest = {"argv": [], "both": True, "build": build, "ended_utc": "2026-01-01T00:00:00Z", "faults": [],
                            "harness": {"git_dirty": False, "git_head": "a54a752", "platform": "test", "python": "3.14"},
                            "id": "S-perf", "kind": "spike", "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000, "seed": 20261026, "ttl_ms": 5000},
                            "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-01-01T00:00:00Z"}
                _write_part(part, _full_run(), manifest=manifest)
                v = s_perf_eval.evaluate(part)
                self.assertEqual(_chk(v, "PRF-06"), "missing", v["reasons"][:4])
                self.assertIn("not a full commit hash", _chk_detail(v, "PRF-06"))
                self.assertEqual(v["exit_code"], INCONCLUSO)

    # -- B8: E1 validator on synthetic evidence ---------------------------------------
    def _f3_e1_events(self, *, blocked=True, cleanup=True):
        # Lease expired from the start (the E1 stimulus): every effect is
        # blocked from the first order; cleanup still runs (r4 point 5).
        def _blocked(verb, **kw):
            return _bridge_record(verb=verb, peer="server", status="error", reason="lease_expired",
                                  req_payload=_pack_payload(**kw), res_payload=_unpacked_payload())
        recs = [_blocked("perf_preflight", scalars_str={"expected_world": "chernarusplus"}),
                _blocked("perf_step_apply", scalars_str={"step_id": "fixture"}),
                _blocked("perf_window_start", scalars_str={"step_id": "fixture"})]
        if blocked:
            recs.append(_blocked("perf_snap", scalars_str={"step_id": "inc2"}, scalars_num={"inject_foreign_cargo_b": 1}))
        else:
            recs.append(_step_apply_done("inc2"))
        if cleanup:
            recs.append(_step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                         alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1))
            recs.append(_snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                                   census_dynamic_n=0, director_allow_damage_b=1, rows=[]))
        return _records_to_events(recs)

    def test_f3_14_e1_validator_blocks_every_effect_and_requires_cleanup(self):
        self.assertEqual(_e1_violations(self._f3_e1_events()), [])
        v = _e1_violations(self._f3_e1_events(blocked=False, cleanup=False))
        self.assertTrue(any("was not blocked" in x for x in v), v)
        self.assertTrue(any("cleanup did not run" in x for x in v), v)
        # Evaluator level: an effect order answered error/lease_expired is
        # technical (INCONCLUSO), never FALLA (point 10 of the round).
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_step_apply" and r["read"]["status"] == "done"
                     and wire.unpack_payload(recs[i]["args"])["str"].get("step_id") == "inc1")
            recs[i] = _bridge_record(verb="perf_step_apply", peer="server", status="error", reason="lease_expired",
                                     req_payload=recs[i]["args"], res_payload=_unpacked_payload())
            v2 = _eval_records(recs, td, "lease_apply")
            self.assertNotEqual(_chk(v2, "PRF-02"), "fail", v2["reasons"][:4])

    # -- B9: N12 validator with the brief deadline --------------------------------------
    def test_f3_15_n12_runner_without_deadline_is_detected_on_bridge_reads(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="stopped", polls_span_ms=200000.0)
            v = _n12_violations(part, events, expect_exit=(INCONCLUSO,))
            self.assertTrue(any("beyond the wall deadline" in x for x in v), v)

    # -- B10: technical is INCONCLUSO ------------------------------------------------------
    def test_f3_16_s3_absent_and_lease_orders_are_inconcluso_not_falla(self):
        with tempfile.TemporaryDirectory() as td:
            recs = [_bridge_record(verb="act_observe", peer="server", status="rejected", reason="unknown_verb",
                                   req_payload=r["args"], res_payload=_unpacked_payload()) if r["verb"] == "act_observe" else r
                    for r in _full_run()]
            v = _eval_records(recs, td, "s3_absent")
            self.assertNotEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], FALLA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", read_kwargs={"state": "stopped"}), td, "lost_cp")
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
            self.assertNotEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:4])

    # -- B11: S8 runner cannot intercept the launch stimulus ---------------------------------
    def test_f3_17_runner_popen_wrapper_cannot_intercept_launch_stimulus(self):
        import subprocess as _sp
        controller = _StimulusController({E2E_ENV_ORIGINALS: "0,1"})
        seen = {}
        real_popen = _sp.Popen
        def launch(cmd, **kw):
            seen["env_has"] = kw.get("env", {}).get(E2E_ENV_ORIGINALS)
            return types.SimpleNamespace(pid=4243, poll=lambda: None)
        _sp.Popen = launch
        _saved_real_popen = globals()["_REAL_POPEN"]
        globals()["_REAL_POPEN"] = launch
        try:
            with controller.delivering():
                # The "runner" now installs its intercepting wrapper.
                def wrapper(cmd, **kw):
                    seen["wrapper_called"] = True
                    kw["env"] = {**kw.get("env", {}), E2E_ENV_ORIGINALS: "1,0"}
                    return launch(cmd, **kw)
                _sp.Popen = wrapper
                ctx = f03_common.PartContext.__new__(f03_common.PartContext)
                ctx.args = types.SimpleNamespace(fault=None, clock_offset_ms=0.0)
                ctx.profiles = {"server": Path(tempfile.gettempdir())}
                ctx.peer_logs = {"server": Path(tempfile.mkdtemp()) / "f3_peer.log"}
                ctx._log_handles = []
                ctx.procs = {}
                ctx.fake_peer_pids = {}
                ctx.git_head = None
                ctx.expected_stamp = None
                ctx.required_peers = lambda: ["server"]
                ctx._spawn_peers()
        finally:
            globals()["_REAL_POPEN"] = _saved_real_popen
            _sp.Popen = real_popen
        self.assertNotIn("wrapper_called", seen)
        self.assertEqual(seen["env_has"], "0,1")


# ==============================================================================
# Final round 3b (orchestrator verification on 227446c): test_f3b_NN_* regressions.
# The false pass must not pass with the new evaluator; honest variants pass.
# ==============================================================================

class TestFinal3bRegressions(unittest.TestCase):
    def setUp(self):
        self.maxDiff = None

    def test_f3b_01_act_observe_arbitrary_adapter_ver_is_not_certified(self):
        # b03 V3: adapter_ver="cualquier-cosa" was accepted as certified.
        # The certified seal is "dsbx-qa-exp1+" + 16 hex (S3 brief, act_observe).
        for bad in ("cualquier-cosa", "dsbx-qa-exp1+test", "dsbx-qa-exp1+unstamped",
                    "dsbx-qa-exp1+0123456789abcdeg", ""):
            with self.subTest(adapter_ver=bad), tempfile.TemporaryDirectory() as td:
                recs = _full_run()
                for r in recs:
                    if r["verb"] == "act_observe":
                        n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                        n["str"]["adapter_ver"] = bad
                        r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"]))
                v = _eval_records(recs, td, "bad_adapter")
                self.assertNotEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
                self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
                self.assertIn("actor_driver_unavailable", _detail_all(v))
                self.assertIn("certified act_observe=False", _detail_all(v))
        # The honest seal (16 hex) still passes the whole run.
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(), td, "good_adapter")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f3b_02_h2_checkpoints_starting_at_first_row_pass(self):
        # b09 H2: the runner starts checkpoints on seeing the first row
        # (cp0 at t0+300 ms, jitter +-1.2 s, a real clap every 3 s). The brief
        # (s-perf s3.2:122) fixes cp=0..12 every ~5 s of the window and never
        # requires a checkpoint at or before t0, so this honest start passes:
        # intervals from cp0 on attribute without ambiguity.
        import random

        def offsets(first, seed):
            # Jitter kept within the snapshot cadence of the brief
            # (gaps of 4000..6000 ms, r6 point 3): +-500 ms of jitter
            # keeps every gap inside it while cp0 still starts at the
            # first row, which is what this variant exercises.
            rnd = random.Random(seed)
            return [first] + [first + 5000.0 * k + rnd.uniform(-500.0, 500.0) for k in range(1, 13)]

        def segment(step, offs):
            claps = [-30000.0 + 3000.0 * k for k in range(int(100000.0 // 3000.0) + 1)]

            def snaps(cp):
                rows = _build_snap_rows(step, cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                n = sum(1 for c in claps if c <= offs[cp])
                for r in rows:
                    if r["kind_code_n"] == 4 and r["role_code_n"] == 2:
                        r["emote_completions_n"] = n
                return rows
            seg = _step_segment(step, snap_rows=snaps, snap_ticks=offs)
            # Keep the core frame stamps coherent with the jittered ticks.
            rows = next(wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["rows"]
                        for r in seg if r["verb"] == "job_read"
                        and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("state") == "done"
                        and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["rows"])
            t0, t1 = rows[0]["tick_ms"], rows[-1]["tick_ms"]
            f0, f1 = rows[0]["frame"], rows[-1]["frame"]
            for r in seg:
                if r["verb"] == "perf_snap":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    n["num"]["frame"] = int(round(f0 + (n["num"]["tick_ms"] - t0) * (f1 - f0) / (t1 - t0)))
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            return seg

        steps = ("fixture", "inc1", "inc2")
        segs = {s: segment(s, offsets(300.0, 7 + i)) for i, s in enumerate(steps)}
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs=segs), td, "h2")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])

        # Companion: cp0 inside the window but no completions at all after it
        # stays INCONCLUSO (the unattributed head could hide Q1), never PASA.
        with tempfile.TemporaryDirectory() as td:
            seg = segment("fixture", offsets(300.0, 7))
            for r in seg:
                if r["verb"] == "perf_snap":
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    for row in n["rows"]:
                        if row["kind_code_n"] == 4 and row["role_code_n"] == 2:
                            row["emote_completions_n"] = 0
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(SNAP_NCOL), row_dicts=n["rows"]))
            v = _eval_records(_full_run(segs={"fixture": seg}), td, "h2_empty")
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])

    def _f3b_sway_segment(self, step, period_ms, phase):
        spec = STEP_SPEC[step]
        # Checkpoints at the honest ~5 s cadence of a real runner (gaps
        # alternating 5.3/4.7 s, span exactly 60 s): the sway is sampled at
        # positions that actually move between checkpoints, so the observed
        # checkpoint positions themselves resolve it (r4 point 7). Sampled
        # exactly on its own period a sway would be fixed at every
        # checkpoint and indistinguishable from a frozen creature.
        offs = [0.0]
        for k in range(12):
            offs.append(offs[-1] + (5300.0 if k % 2 == 0 else 4700.0))

        def snaps(cp):
            rows = _build_snap_rows(step, cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            for r in rows:
                k, idx = r["kind_code_n"], r["entity_idx_n"]
                if k == 4 and r["role_code_n"] == 2:
                    # One completion per quarter, credited in an interval
                    # lying wholly inside that quarter at this cadence.
                    r["emote_completions_n"] = sum(1 for c in (2, 5, 8, 11) if cp >= c)
                    continue
                if k == 2:
                    bx = s_perf_eval.spawn_pos_infected(idx - spec["objects_n"])[0]
                elif k == 3:
                    bx = s_perf_eval.spawn_pos_animal(idx - spec["objects_n"] - spec["infected_n"])[0]
                else:
                    continue
                r["pos_x_m"] = bx + 1.5 * math.sin(2.0 * math.pi * offs[cp] / period_ms + phase)
            return rows
        return _step_segment(step, snap_rows=snaps, snap_ticks=offs)

    def test_f3b_03_h5_creature_sway_period_5s_passes(self):
        # b09 H5: deterministic sway, period 5 s, phase 0.4, sampled at the
        # honest ~5 s checkpoint cadence (5.3/4.7 s gaps): the observed
        # checkpoint positions move between checkpoints and credit the
        # movement on their own (r4 point 7) -- never cum_disp_m, never
        # the declared 1 Hz rows.
        steps = ("fixture", "inc1", "inc2")
        segs = {s: self._f3b_sway_segment(s, 5000.0, 0.4) for s in steps}
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs=segs), td, "h5")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])

    def test_f3b_04_h6_creature_sway_period_10s_passes_and_stationary_fails(self):
        # b09 H6: sway period 10 s, sampled at the same honest cadence:
        # the checkpoint positions resolve it and it passes (r4 point 7).
        steps = ("fixture", "inc1", "inc2")
        segs = {s: self._f3b_sway_segment(s, 10000.0, 0.0) for s in steps}
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs=segs), td, "h6")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
        # A truly stationary creature (frozen positions, no recorrido, no
        # 1 Hz movement) still fails PRF-02.
        spec = STEP_SPEC["fixture"]

        def frozen(cp):
            rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            for r in rows:
                if r["kind_code_n"] in (2, 3):
                    idx = r["entity_idx_n"]
                    base = (s_perf_eval.spawn_pos_infected(idx - spec["objects_n"]) if r["kind_code_n"] == 2
                            else s_perf_eval.spawn_pos_animal(idx - spec["objects_n"] - spec["infected_n"]))
                    r["pos_x_m"], r["pos_z_m"] = float(base[0]), float(base[2])
                    r["cum_disp_m"] = 0.0
            return rows

        seg = _step_segment("fixture", rows=_build_window_rows("fixture", creatures_min_step=0.0, creatures_moved=0),
                            snap_rows=frozen)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs={"fixture": seg}), td, "still")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])


# ==============================================================================
# Final round 4 (Sol final + Claude final3 on cced401): test_f4_NN_* regressions.
# Each fails against the cced401 evaluator and passes with the new one
# (the E1 validator lives in this file, so its old form is the cced401
# test file's validator). Fabrications give FALLA or INCONCLUSO, never PASA.
# ==============================================================================

class TestFinal4Regressions(unittest.TestCase):
    def setUp(self):
        self.maxDiff = None

    # -- Point 1: scanner, point-of-write provenance + nk/nv style -------------
    def test_f4_01_scanner_point_of_write_and_nknv(self):
        hdr = "class DSBX_QA_X_Perf : DSBX_QA_Ext\n{\n"
        end = "}\n"
        f1 = hdr + """
\tvoid WriteForeign(DSBX_QA_Read read)
\t{
\t\tint cid = 4101;
\t\tint gid = 4102;
\t\tint nid = 88001;
\t\tPutNum(read, "foreign_chest_id_n", cid);
\t\tPutNum(read, "foreign_garment_id_n", gid);
\t\tPutNum(read, "census_foreign_id_n", nid);
\t}
\tvoid Unused(EntityAI a, EntityAI b, EntityAI c)
\t{
\t\tint cid = a.GetID();
\t\tint gid = b.GetID();
\t\tint nid = c.GetID();
\t}
""" + end
        f2 = hdr + """
\tvoid WriteForeign(DSBX_QA_Read read, EntityAI chestRag, EntityAI garmentRag, EntityAI foreign)
\t{
\t\tint foreign_chest_id = chestRag.GetID();
\t\tint foreign_garment_id = garmentRag.GetID();
\t\tint census_foreign_id = foreign.GetID();
\t\tread.nk.Insert("foreign_chest_id_n");
\t\tread.nv.Insert(4101);
\t\tread.nk.Insert("foreign_garment_id_n");
\t\tread.nv.Insert(4102);
\t\tread.nk.Insert("census_foreign_id_n");
\t\tread.nv.Insert(88001);
\t}
""" + end
        for name, src in (("F1", f1), ("F2", f2)):
            with self.subTest(case=name):
                v = s_perf_eval.scan_perf_enforcescript_source(src)
                self.assertTrue(v, name)
                self.assertTrue(any("GetNetworkID()/GetID()" in x for x in v), v)
        # Sol's same-function case: a later engine assignment never
        # accredits an earlier literal write; the inverse order is honest.
        self.assertTrue(s_perf_eval.scan_perf_enforcescript_source(
            'int x = 4101; PutNum(res, "foreign_chest_id_n", x); x = chest.GetID();'
            ' PutNum(res, "foreign_garment_id_n", garment.GetID());'))
        self.assertEqual(s_perf_eval.scan_perf_enforcescript_source(
            'int x = chest.GetID(); PutNum(res, "foreign_chest_id_n", x); x = 0;'
            ' PutNum(res, "foreign_garment_id_n", garment.GetID());'), [])
        # Honest H1 (members + reset in a later method) and H1b (reset first).
        members = "\tprotected int m_ChestRagId;\n\tprotected int m_GarmentRagId;\n\tprotected int m_CensusForeignId;\n"
        inject = """
\tprotected void InjectForeign(EntityAI chestRag, EntityAI garmentRag)
\t{
\t\tint low = 0;
\t\tint high = 0;
\t\tchestRag.GetNetworkID(low, high);
\t\tm_ChestRagId = low;
\t\tgarmentRag.GetNetworkID(low, high);
\t\tm_GarmentRagId = low;
\t}
\tprotected void CensusForeign(Object foreign)
\t{
\t\tm_CensusForeignId = foreign.GetID();
\t}
"""
        write = """
\tprotected void WriteForeign(DSBX_QA_Read read)
\t{
\t\tPutNum(read, "foreign_chest_id_n", m_ChestRagId);
\t\tPutNum(read, "foreign_garment_id_n", m_GarmentRagId);
\t\tPutNum(read, "census_foreign_id_n", m_CensusForeignId);
\t}
"""
        retire = """
\tprotected void OnForeignRetired()
\t{
\t\tm_ChestRagId = 0;
\t\tm_GarmentRagId = 0;
\t}
"""
        self.assertEqual(s_perf_eval.scan_perf_enforcescript_source(hdr + members + inject + write + retire + end), [])
        self.assertEqual(s_perf_eval.scan_perf_enforcescript_source(hdr + members + retire + inject + write + end), [])
        # Honest H2 (helper), H3 (nk/nv with a member), H4 (Cast receiver).
        h2 = hdr + """
\tprotected EntityAI m_ChestRag;
\tprotected EntityAI m_GarmentRag;
\tprotected Object m_Foreign;
\tprotected int NetLow(Object obj)
\t{
\t\tif (!obj)
\t\t\treturn 0;
\t\tint low = 0;
\t\tint high = 0;
\t\tobj.GetNetworkID(low, high);
\t\treturn low;
\t}
\tprotected void WriteForeign(DSBX_QA_Read read)
\t{
\t\tPutNum(read, "foreign_chest_id_n", NetLow(m_ChestRag));
\t\tPutNum(read, "foreign_garment_id_n", NetLow(m_GarmentRag));
\t\tPutNum(read, "census_foreign_id_n", NetLow(m_Foreign));
\t}
""" + end
        h3 = hdr + """
\tprotected int m_ChestRagId;
\tprotected int m_GarmentRagId;
\tprotected void InjectForeign(EntityAI chestRag, EntityAI garmentRag)
\t{
\t\tm_ChestRagId = chestRag.GetID();
\t\tm_GarmentRagId = garmentRag.GetID();
\t}
\tprotected void WriteForeign(DSBX_QA_Read read)
\t{
\t\tread.nk.Insert("foreign_chest_id_n");
\t\tread.nv.Insert(m_ChestRagId);
\t\tread.nk.Insert("foreign_garment_id_n");
\t\tread.nv.Insert(m_GarmentRagId);
\t}
""" + end
        h4 = hdr + """
\tprotected Object m_ChestObj;
\tprotected Object m_GarmentObj;
\tprotected void WriteForeign(DSBX_QA_Read read)
\t{
\t\tPutNum(read, "foreign_chest_id_n", EntityAI.Cast(m_ChestObj).GetID());
\t\tPutNum(read, "foreign_garment_id_n", EntityAI.Cast(m_GarmentObj).GetID());
\t}
""" + end
        for name, src in (("H2", h2), ("H3", h3), ("H4", h4)):
            with self.subTest(case=name):
                self.assertEqual(s_perf_eval.scan_perf_enforcescript_source(src), [], name)

    # -- Point 2: adapter seal identity at git_head -----------------------------
    def _f4_adapter_repo(self, td, *, with_adapter=True, stamp_value="unstamped"):
        import subprocess as sp
        repo = Path(td) / "repo"
        perf = repo / "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Perf.c"
        perf.parent.mkdir(parents=True)
        perf.write_text('class DSBX_QA_X_Perf : DSBX_QA_Ext\n{\n\tvoid Snap(DSBX_QA_Read read, EntityAI chestRag, EntityAI garmentRag, EntityAI foreign)\n\t{\n'
                        '\t\tPutNum(read, "foreign_chest_id_n", chestRag.GetID());\n'
                        '\t\tPutNum(read, "foreign_garment_id_n", garmentRag.GetID());\n'
                        '\t\tPutNum(read, "census_foreign_id_n", foreign.GetID());\n\t}\n}\n', encoding="utf-8", newline="\n")
        pairs = []
        if with_adapter:
            adap = repo / "DayZSandbox_dev/qa/probe/DayZSandbox_QA_Expansion"
            (adap / "scripts/5_Mission").mkdir(parents=True)
            (adap / "scripts/4_World").mkdir(parents=True)
            (adap / "config.cpp").write_text("class CfgPatches { class DayZSandbox_QA_Expansion {}; };\n", encoding="utf-8", newline="\n")
            (adap / "scripts/4_World/DSBX_QA_Exp_Backend.c").write_text("class DSBX_QA_ExpansionBackend {};\n", encoding="utf-8", newline="\n")
            (adap / "scripts/5_Mission/DSBX_QA_Exp_Stamp.c").write_text(f'string DSBX_QA_EXP_STAMP = "{stamp_value}";\n', encoding="utf-8", newline="\n")
            pairs = [("config.cpp", (adap / "config.cpp").read_bytes()),
                     ("scripts/4_World/DSBX_QA_Exp_Backend.c", (adap / "scripts/4_World/DSBX_QA_Exp_Backend.c").read_bytes())]
        sp.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
        sp.run(["git", "-C", str(repo), "add", "-A"], check=True, capture_output=True)
        sp.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "x"], check=True, capture_output=True)
        head = sp.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        return repo, head, (wire.compute_probe_stamp_from_pairs(pairs) if pairs else None)

    def _f4_eval_retail(self, td, repo, head, stamp):
        recs = _full_run()
        for r in recs:
            if r["verb"] == "act_observe":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                n["str"]["adapter_ver"] = stamp
                r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(n.get("ncol") or []), str_cols=list(n.get("scol") or []), row_dicts=n["rows"]))
        part = Path(td) / "part"
        manifest = {"argv": [], "both": True, "build": "retail", "ended_utc": "2026-01-01T00:00:00Z", "faults": [],
                    "harness": {"git_dirty": False, "git_head": head, "platform": "test", "python": "3.14"},
                    "identity": {"build": "retail", "git_dirty": False, "git_head": head},
                    "id": "S-perf", "kind": "spike",
                    "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000, "seed": 20261026, "ttl_ms": 5000},
                    "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-01-01T00:00:00Z"}
        _write_part(part, recs, manifest=manifest)
        return s_perf_eval.evaluate(part, repo_root=repo)

    def test_f4_02_adapter_stamp_identity_at_git_head(self):
        with tempfile.TemporaryDirectory() as td:
            repo, head, expected = self._f4_adapter_repo(td, with_adapter=True)
            v = self._f4_eval_retail(td, repo, head, f"dsbx-qa-exp1+{expected}")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            repo, head, expected = self._f4_adapter_repo(td, with_adapter=True)
            wrong = "0" * 16 if expected != "0" * 16 else "1" * 16
            v = self._f4_eval_retail(td, repo, head, f"dsbx-qa-exp1+{wrong}")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            repo, head, _exp = self._f4_adapter_repo(td, with_adapter=False)
            v = self._f4_eval_retail(td, repo, head, "dsbx-qa-exp1+0123456789abcdef")
            self.assertIn(_chk(v, "PRF-02"), ("missing", "fail"), v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertIn("actor_driver_unavailable", _detail_all(v))

    # -- Point 3: D2 actor linkage ------------------------------------------------
    def _f4_rename_actors(self, recs, fn, same_job=False):
        for r in recs:
            if r["verb"] == "act_observe" and r["read"].get("status") == "done":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                if n["rows"]:
                    for _row in n["rows"]:
                        if isinstance(_row.get("actor_id"), str):
                            _row["actor_id"] = fn(_row["actor_id"])
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(n.get("ncol") or []), str_cols=list(n.get("scol") or []), row_dicts=n["rows"]))
                continue
            if r["verb"] in ("act_behaviour_run", "act_emote_run") or (r["verb"] == "job_read" and "job-act-" in str(r.get("args"))):
                args = wire.unpack_payload(r["args"])
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS}) if r["read"].get("status") == "done" else None
                aid = args["str"].get("actor_id")
                job = args["str"].get("job")
                if aid is not None:
                    new = fn(aid)
                    args["str"]["actor_id"] = new
                    if n is not None:
                        n["str"]["actor_id"] = new
                        n["str"]["resource"] = f"actor:{new}"
                        if same_job:
                            step = n["str"]["job"].split("-")[2]
                            n["str"]["job"] = f"job-act-{step}-shared"
                if job is not None and n is not None:
                    aid0 = job.split("-")[-1]
                    n["str"]["resource"] = f"actor:{fn(aid0)}"
                    if same_job:
                        step = job.split("-")[2]
                        args["str"]["job"] = n["str"]["job"] = f"job-act-{step}-shared"
                packed = _pack_payload(scalars_str=args["str"], scalars_num=args["num"])
                r["args"] = packed
                r["payload_req"] = packed
                if n is not None:
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"], num_cols=list(n.get("ncol") or []), row_dicts=n["rows"]))
        return recs

    def test_f4_03_d2_actor_ids_linked_to_observed_actors(self):
        # R5b (brief D2 amendment): no census linkage. The c07 V1 subcase
        # is restored as FALLA: the runner drives NONEXISTENT_* ids while
        # its act_observe rows cover the scene actors under their real
        # ids, so the driven ids are absent from full-coverage
        # observations and are not actors of the scene.
        with tempfile.TemporaryDirectory() as td:
            recs = self._f4_rename_actors(_full_run(), lambda a: "NONEXISTENT_" + a[1:])
            xz = [(float(r["pos_x_m"]), float(r["pos_z_m"])) for r in sorted(
                (r for r in _build_snap_rows("fixture", cp_index=0, total_cps=EXPECTED_SNAP_CHECKPOINTS) if int(r["kind_code_n"]) == 4),
                key=lambda r: int(r["entity_idx_n"]))]
            recs = TestFinal5Regressions()._set_observe(recs, [("a0", "eAI_SurvivorM_Mirek", xz[0][0], xz[0][1]),
                                                               ("a1", "eAI_SurvivorF_Eva", xz[1][0], xz[1][1])])
            v = _eval_records(recs, td, "nonexist")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("not an actor of the scene", _detail_all(v))
            self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._f4_rename_actors(_full_run(), lambda a: a, same_job=True), td, "shared")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("drives several actors", _detail_all(v))
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            for r in recs:
                if r["verb"] in ("act_behaviour_run", "act_emote_run"):
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    n["str"]["state"] = "stopped"
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"]))
            v = _eval_records(recs, td, "stopped_ack")
            self.assertNotEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])

    # -- Point 4: N6 retire, reappear, retire again -------------------------------
    def test_f4_04_n6_retire_reappear_retire_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            inj_i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_snap" and r["read"]["status"] == "done"
                         and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["num"].get("foreign_injected_b") == 1)
            n = wire.unpack_payload({k: recs[inj_i]["read"][k] for k in wire.PAYLOAD_KEYS})
            surv = [r for r in n["rows"] if r["entity_idx_n"] in (0, 66)]
            ret_i = next(i for i in range(inj_i + 1, len(recs)) if recs[i]["verb"] == "perf_snap" and recs[i]["read"]["status"] == "done"
                         and wire.unpack_payload({k: recs[i]["read"][k] for k in wire.PAYLOAD_KEYS})["num"].get("census_foreign_n", 1) == 0
                         and wire.unpack_payload({k: recs[i]["read"][k] for k in wire.PAYLOAD_KEYS})["num"].get("roots_alive_n", 0) == 2)
            base_tick = wire.unpack_payload({k: recs[ret_i]["read"][k] for k in wire.PAYLOAD_KEYS})["num"]["tick_ms"]
            reappeared = _snap_done("inc2", tick_ms=base_tick + 100.0, counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
                                    census_dynamic_n=2, census_foreign_n=2, foreign_chest_id_n=FOREIGN_CHEST_ID,
                                    foreign_garment_id_n=FOREIGN_GARMENT_ID, foreign_chest_container_n=0,
                                    foreign_garment_container_n=66, director_allow_damage_b=1, director_orig_allow_damage_b=1,
                                    rows=[dict(r, foreign_content_b=1) for r in surv])
            retired2 = _snap_done("inc2", tick_ms=base_tick + 200.0, counts={"roots_alive_n": 2, "children_alive_n": 1, "entities_alive_n": 3},
                                  census_dynamic_n=2, census_foreign_n=0, director_allow_damage_b=1,
                                  director_orig_allow_damage_b=1, rows=[dict(r, foreign_content_b=0) for r in surv])
            recs[ret_i + 1:ret_i + 1] = [reappeared, retired2]
            v = _eval_records(recs, td, "reappear")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn("reappears after its first observed retirement", _detail_all(v))
            self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])

    # -- Point 5: E1 validator covers preflight and the N6 injection --------------
    def test_f4_05_e1_validator_preflight_and_injection(self):
        R = _bridge_record
        U = _unpacked_payload
        P = _pack_payload
        dishonest = [
            _preflight_done(),
            R(verb="perf_step_apply", peer="server", status="error", reason="lease_expired",
              req_payload=P(scalars_str={"step_id": "base"}), res_payload=U()),
            R(verb="perf_window_start", peer="server", status="error", reason="lease_expired",
              req_payload=P(scalars_str={"step_id": "base"}), res_payload=U()),
            _snap_done("inc2", inject_foreign_cargo_b=1, foreign_injected_b=1, census_foreign_n=2,
                       foreign_chest_id_n=4101.0, foreign_garment_id_n=4102.0, foreign_chest_container_n=0,
                       foreign_garment_container_n=66, counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                       census_dynamic_n=0, rows=[]),
            _preflight_done(),
            _step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                             alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1),
            _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                       census_dynamic_n=0, director_allow_damage_b=1, rows=[]),
        ]
        v = _e1_violations(_records_to_events(dishonest))
        self.assertTrue(any("perf_preflight" in x and "was not blocked" in x for x in v), v)
        self.assertTrue(any("perf_snap" in x and "was not blocked" in x for x in v), v)
        # The honest fake: every effect blocked, perf_budget_check (no
        # effect) answers its own guard, cleanup runs, final snap empty.
        mx, _cand = _cap_vals("inc2")
        cand = {k: 0 for k in _cand}
        cand["cand_objects_n"] = mx["max_objects_n"] + 1
        honest = [
            R(verb="perf_preflight", peer="server", status="error", reason="lease_expired",
              req_payload=P(scalars_str={"expected_world": "chernarusplus"}, scalars_num={"fix_weather_b": 1}), res_payload=U()),
            R(verb="perf_step_apply", peer="server", status="error", reason="lease_expired",
              req_payload=P(scalars_str={"step_id": "base"}), res_payload=U()),
            R(verb="perf_window_start", peer="server", status="error", reason="lease_expired",
              req_payload=P(scalars_str={"step_id": "base"}), res_payload=U()),
            R(verb="perf_snap", peer="server", status="error", reason="lease_expired",
              req_payload=P(scalars_str={"step_id": "inc2"}, scalars_num={"inject_foreign_cargo_b": 1}), res_payload=U()),
            _budget_check_done(accepted=False, violation_path="budget_exceeded:objects", max_vals=mx, cand_vals=cand),
            _step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                             alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1),
            _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                       census_dynamic_n=0, director_allow_damage_b=1, rows=[]),
        ]
        self.assertEqual(_e1_violations(_records_to_events(honest)), [])
        self.assertEqual(_e1_violations(TestFinal3Regressions()._f3_e1_events()), [])

    # -- Point 6: lost checkpoint + the brief's abort is INCONCLUSO -----------------
    def test_f4_06_lost_checkpoint_then_abort_is_inconcluso(self):
        seg = _step_segment("fixture")
        snaps = [i for i, r in enumerate(seg) if r["verb"] == "perf_snap"]
        cut = seg[:snaps[6] + 1]
        lost_id = seg[snaps[6]]["op_id"]
        _term = next(r for r in seg if r["verb"] == "job_read"
                     and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("job") == "job-fixture"
                     and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("state") == "done")
        _tn = wire.unpack_payload({k: _term["read"][k] for k in wire.PAYLOAD_KEYS})
        rows = _tn["rows"][:36]
        last = rows[-1]["tick_ms"]
        tail = [
            _bridge_record(verb="job_stop", peer="server", status="done", reason="",
                           req_payload=_pack_payload(scalars_str={"job": "job-fixture"}),
                           res_payload=_pack_payload(scalars_str={"job": "job-fixture", "state": "stopped", "reason": ""},
                                                     scalars_num={"rows_total_n": float(len(rows))})),
            _job_read_done("job-fixture", state="stopped", rows=rows, rows_total_n=len(rows), pages_n=2,
                           end_tick_ms=last + 100.0, onjobend_tick_ms=last + 200.0, released_tick_ms=last + 300.0,
                           start_tick_ms=_tn["num"]["start_tick_ms"]),
            _job_free_done("job-fixture"),
            _step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                             alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1),
            _snap_done("fixture", tick_ms=last + 2000.0, counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                       census_dynamic_n=0, director_allow_damage_b=1, rows=[]),
        ]
        recs = [_preflight_done()] + _step_segment("base") + cut + tail
        events = []
        for e in _records_to_events(recs):
            if e.get("op_id") == lost_id and e.get("ev") == "result":
                events.append({"ev": "lost", "t_ms": e["t_ms"], "op_id": lost_id, "peer": "server"})
            else:
                events.append(e)
        with tempfile.TemporaryDirectory() as td:
            v = _f2_eval_events(events, td, "abort")
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
            self.assertNotEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertNotIn("checkpoints span only", _detail_all(v))
        # A 12 s gap between two PRESENT checkpoints is a cadence loss:
        # missing, never fail (r7 point 5, brief:336). It still does not pass.
        with tempfile.TemporaryDirectory() as td:
            seg2 = _step_segment("fixture", snap_ticks=[0.0, 5000.0, 10000.0, 22000.0, 27000.0, 32000.0, 37000.0, 42000.0, 47000.0, 52000.0, 56000.0, 59000.0, 60000.0])
            v = _eval_records([_preflight_done()] + seg2, td, "gap")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertIn("cadence", _detail_all(v))

    # -- Point 7: creature movement from observed positions only ------------------
    def _f4_frozen_segment(self, step, cum_of_cp, creatures_min_step=None):
        spec = STEP_SPEC[step]

        def snaps(cp):
            rows = _build_snap_rows(step, cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            ordinal = {2: 0, 3: 0}
            for r in rows:
                k = r["kind_code_n"]
                if k in (2, 3):
                    base = s_perf_eval.spawn_pos_infected(ordinal[k]) if k == 2 else s_perf_eval.spawn_pos_animal(ordinal[k])
                    ordinal[k] += 1
                    r["pos_x_m"], r["pos_z_m"] = float(base[0]), float(base[2])
                    r["cum_disp_m"] = float(cum_of_cp(cp))
            return rows

        kw = {}
        if creatures_min_step is not None:
            kw["rows"] = _build_window_rows(step, fps_mean=DEFAULT_FPS[step], fps_counter=DEFAULT_FPS[step],
                                            start_tick_ms=40000.0 + STEP_TICK_BASE[step],
                                            creatures_min_step=creatures_min_step)
        return _step_segment(step, snap_rows=snaps, **kw)

    def test_f4_07_creature_movement_from_positions_only(self):
        steps = ("fixture", "inc1", "inc2")
        cases = {
            "cum_grows": (lambda cp: 0.15 * cp, None),
            "rows_fixed_003": (lambda cp: 0.0, 0.03),
            "cum_alternates": (lambda cp: 0.3 * (cp % 2), None),
        }
        for name, (cum, cms) in cases.items():
            with self.subTest(case=name), tempfile.TemporaryDirectory() as td:
                segs = {s: self._f4_frozen_segment(s, cum, cms) for s in steps}
                v = _eval_records(_full_run(segs=segs), td, name)
                self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
                self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])
        # The honest sway resolved by the positions (7 s period) passes.
        with tempfile.TemporaryDirectory() as td:
            segs = {s: TestFinal3bRegressions()._f3b_sway_segment(s, 7000.0, 0.0) for s in steps}
            v = _eval_records(_full_run(segs=segs), td, "sway7")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    # -- Point 8: warmup anchored at job_read precision ----------------------------
    def test_f4_08_warmup_rows_ahead_of_core_clock_fails(self):
        def fixture_segment(shift):
            s = "fixture"
            base = STEP_TICK_BASE[s]
            real_t0 = 41000.0 + base
            rows = _build_window_rows(s, fps_mean=DEFAULT_FPS[s], fps_counter=DEFAULT_FPS[s],
                                      start_tick_ms=real_t0 - 1000.0 + shift)
            core_start = real_t0 - 27600.0
            return _step_segment(s, rows=rows, snap_tick_shift=-shift,
                                 ws_kwargs={"start_tick_ms": core_start},
                                 read_kwargs={"start_tick_ms": core_start})

        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs={"fixture": fixture_segment(2400.0)}), td, "shifted")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:4])
            self.assertIn("ahead of the core clock", _detail_all(v))
            self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs={"fixture": fixture_segment(0.0)}), td, "declared")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:4])
            self.assertIn("effective warmup", _detail_all(v))

    # -- Point 9: the fixture includes the certified S3 adapter ---------------------
    def test_f4_09_fixture_includes_s3_adapter_addon(self):
        self.assertIn("DayZSandbox_QA_Expansion", CANONICAL_FIXTURE["loaded_addons"])
        self.assertIn("DayZSandbox_QA_Expansion", CANONICAL_FIXTURE["required_patches"])
        self.assertEqual(CANONICAL_FIXTURE["loaded_addons_csv"], ",".join(CANONICAL_FIXTURE["loaded_addons"]))
        # patches_n is the total CfgPatches count (r8 point 5), not the
        # required count, and the sig is the short measured form.
        self.assertEqual(CANONICAL_FIXTURE["patches_n"], 319)
        self.assertIn("addons_n=52", CANONICAL_MODSET_SIG)
        self.assertIn("patches_n=319", CANONICAL_MODSET_SIG)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(), td, "honest_s3_modset")
            self.assertEqual(_chk(v, "PRF-01"), "pass", v["reasons"][:4])
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    # -- Point 11 (Claude MEN 8): the stuck-job deadline must be exercised ----------
    def test_f4_10_n12_stuck_deadline_must_be_exercised(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="stopped")
            v = _n12_violations(part, events, expect_exit=(INCONCLUSO,), expect_deadline_stop=True)
            self.assertTrue(any("deadline not exercised" in x for x in v), v)
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="stopped")
            start_t = next(e["t_ms"] for e in events if e.get("ev") == "enq" and e.get("verb") == "perf_window_start")
            stop_recs = _records_to_events([_bridge_record(
                verb="job_stop", peer="server", status="done", reason="",
                req_payload=_pack_payload(scalars_str={"job": "job-x"}),
                res_payload=_pack_payload(scalars_str={"job": "job-x", "state": "stopped", "reason": ""}))])
            for e in stop_recs:
                e["t_ms"] = start_t + 135000.0 + (1.0 if e.get("ev") == "result" else 0.0)
            # Honest order (r6 point 5): running read at the deadline,
            # then the accepted stop, then a terminal read, then free.
            run_recs = _records_to_events([_job_read_done("job-x", state="running", rows=[], rows_total_n=0, pages_n=0)])
            for e in run_recs:
                e["t_ms"] = start_t + 135000.0 - 1000.0 + (1.0 if e.get("ev") == "result" else 0.0)
            term_recs = _records_to_events([_job_read_done("job-x", state="stopped", rows=[], rows_total_n=0, pages_n=0)])
            for e in term_recs:
                e["t_ms"] = start_t + 135000.0 + 100.0 + (1.0 if e.get("ev") == "result" else 0.0)
            free_recs = _records_to_events([_job_free_done("job-x")])
            for e in free_recs:
                e["t_ms"] = start_t + 135000.0 + 200.0 + (1.0 if e.get("ev") == "result" else 0.0)
            v = _n12_violations(part, events + run_recs + stop_recs + term_recs + free_recs,
                                expect_exit=(INCONCLUSO,), expect_deadline_stop=True)
            self.assertEqual(v, [], v)

    # -- Point 11 (Claude MEN 9): the real Popen is captured once, at import --------
    def test_f4_11_s8_real_popen_survives_a_previous_runner_wrapper(self):
        import subprocess as _sp
        controller = _StimulusController({E2E_ENV_ORIGINALS: "0,1"})
        seen = {}
        real_launch = _REAL_POPEN

        def launch(cmd, **kw):
            seen["env_has"] = kw.get("env", {}).get(E2E_ENV_ORIGINALS)
            return types.SimpleNamespace(pid=4245, poll=lambda: None)

        def wrapper(cmd, **kw):
            seen["wrapper_called"] = True
            return launch(cmd, **kw)

        globals()["_REAL_POPEN"] = launch
        try:
            with controller.delivering():
                _sp.Popen = wrapper  # a runner import installs its wrapper
            self.assertIs(_sp.Popen, launch)  # restored on exit, not the wrapper
            with tempfile.TemporaryDirectory() as td, controller.delivering():
                _sp.Popen = wrapper  # and again in the second session
                ctx = f03_common.PartContext.__new__(f03_common.PartContext)
                ctx.args = types.SimpleNamespace(fault=None, clock_offset_ms=0.0)
                ctx.profiles = {"server": Path(td)}
                ctx.peer_logs = {"server": Path(td) / "f4_peer.log"}
                ctx._log_handles = []
                ctx.procs = {}
                ctx.fake_peer_pids = {}
                ctx.git_head = None
                ctx.expected_stamp = None
                ctx.required_peers = lambda: ["server"]
                ctx._spawn_peers()
                for h in ctx._log_handles:
                    h.close()
            self.assertNotIn("wrapper_called", seen)
            self.assertEqual(seen["env_has"], "0,1")
        finally:
            globals()["_REAL_POPEN"] = real_launch
            _sp.Popen = real_launch


# ==============================================================================
# Final round 4b: the creature 5 s sub-step chord rule is removed (it is not
# in the brief). PRF-02 credits creatures by the 1 Hz rows and by the quarters
# and 60 s path from snapshot positions (brief:162, brief:120).
# ==============================================================================
class TestFinal4bRegressions(unittest.TestCase):
    def setUp(self):
        self.maxDiff = None

    @staticmethod
    def _f4b_cadence(kind):
        if kind == "5.3/4.7":
            offs = [0.0]
            for k in range(12):
                offs.append(offs[-1] + (5300.0 if k % 2 == 0 else 4700.0))
            return offs
        jit = [0, 40, -30, 25, -45, 10, 35, -20, 15, -35, 30, -10, 0]
        return [5000.0 * k + jit[k] for k in range(13)]

    @staticmethod
    def _f4b_zero_chord_phase(offs, period_ms, k):
        a = 2.0 * math.pi * offs[k] / period_ms
        b = 2.0 * math.pi * offs[k + 1] / period_ms
        return (math.pi - a - b) / 2.0

    def _f4b_sway_segment(self, step, offs, period_ms, phase):
        spec = STEP_SPEC[step]

        def snaps(cp):
            rows = _build_snap_rows(step, cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            for r in rows:
                k, idx = r["kind_code_n"], r["entity_idx_n"]
                if k == 4 and r["role_code_n"] == 2:
                    r["emote_completions_n"] = sum(1 for c in (2, 5, 8, 11) if cp >= c)
                    continue
                if k == 2:
                    bx = s_perf_eval.spawn_pos_infected(idx - spec["objects_n"])[0]
                elif k == 3:
                    bx = s_perf_eval.spawn_pos_animal(idx - spec["objects_n"] - spec["infected_n"])[0]
                else:
                    continue
                r["pos_x_m"] = bx + 1.5 * math.sin(2.0 * math.pi * offs[cp] / period_ms + phase)
            return rows
        return _step_segment(step, snap_rows=snaps, snap_ticks=offs)

    def _f4b_zero_chord_case(self, kind, period_ms, substep):
        offs = self._f4b_cadence(kind)
        phase = self._f4b_zero_chord_phase(offs, period_ms, substep)
        steps = ("fixture", "inc1", "inc2")
        segs = {s: self._f4b_sway_segment(s, offs, period_ms, phase) for s in steps}
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs=segs), td, "cz")
        self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
        self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    # r4_cuerda_cero.py: honest sways whose 5 s sub-step chord is ~0.
    def test_f4b_01_cuerda_cero_53_47_p7_sub0(self):
        self._f4b_zero_chord_case("5.3/4.7", 7000.0, 0)

    def test_f4b_02_cuerda_cero_53_47_p7_sub5(self):
        self._f4b_zero_chord_case("5.3/4.7", 7000.0, 5)

    def test_f4b_03_cuerda_cero_53_47_p6_sub0(self):
        self._f4b_zero_chord_case("5.3/4.7", 6000.0, 0)

    def test_f4b_04_cuerda_cero_53_47_p6_sub5(self):
        self._f4b_zero_chord_case("5.3/4.7", 6000.0, 5)

    def test_f4b_05_cuerda_cero_53_47_p83_sub0(self):
        self._f4b_zero_chord_case("5.3/4.7", 8300.0, 0)

    def test_f4b_06_cuerda_cero_53_47_p83_sub5(self):
        self._f4b_zero_chord_case("5.3/4.7", 8300.0, 5)

    def test_f4b_07_cuerda_cero_jitter_p7_sub0(self):
        self._f4b_zero_chord_case("5.0+jitter", 7000.0, 0)

    def test_f4b_08_cuerda_cero_jitter_p7_sub5(self):
        self._f4b_zero_chord_case("5.0+jitter", 7000.0, 5)

    def test_f4b_09_cuerda_cero_jitter_p6_sub0(self):
        self._f4b_zero_chord_case("5.0+jitter", 6000.0, 0)

    def test_f4b_10_cuerda_cero_jitter_p6_sub5(self):
        self._f4b_zero_chord_case("5.0+jitter", 6000.0, 5)

    def test_f4b_11_cuerda_cero_jitter_p83_sub0(self):
        self._f4b_zero_chord_case("5.0+jitter", 8300.0, 0)

    def test_f4b_12_cuerda_cero_jitter_p83_sub5(self):
        self._f4b_zero_chord_case("5.0+jitter", 8300.0, 5)

    def test_f4b_13_vaiven_7s_cadencia_exacta_toda_fase_pasa(self):
        # Enmienda del orquestador (2026-11-17) al final del brief: el
        # vaiven de las criaturas tiene un periodo fijo de 7 s, que no es
        # conmensurable con la cadencia de ~5 s de los snapshots, y el
        # desplazamiento de un segundo es el recorrido dentro del segundo.
        offs = [5000.0 * k for k in range(13)]
        failures = []
        for i in range(72):
            phase = 2.0 * math.pi * i / 72.0
            seg = self._f4b_sway_segment("fixture", offs, 7000.0, phase)
            with tempfile.TemporaryDirectory() as td:
                v = _eval_records(_full_run(segs={"fixture": seg}), td, "sway7")
            if _chk(v, "PRF-02") != "pass" or v["exit_code"] != PASA:
                failures.append((i, _chk(v, "PRF-02"), v["exit_code"], v["reasons"][:2]))
        self.assertEqual(failures, [])

    def test_f4b_14_vaiven_aliasado_5s_falla_por_cuartos(self):
        # Enmienda del orquestador (2026-11-17) al final del brief: con un
        # periodo de 5 s los snapshots ven a la criatura siempre en el
        # mismo sitio y los cuartos de PRF-02 no acreditan el movimiento.
        offs = [5000.0 * k for k in range(13)]
        seg = self._f4b_sway_segment("fixture", offs, 5000.0, 0.4)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs={"fixture": seg}), td, "alias5")
        self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
        self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])
        self.assertIn("Q1 displacement", _chk_detail(v, "PRF-02"))

    def test_f4b_15_vaiven_aliasado_10s_pasos_por_cero_falla_por_cuartos(self):
        # Enmienda del orquestador (2026-11-17) al final del brief: con un
        # periodo de 10 s y la fase en los pasos por cero pasa lo mismo.
        offs = [5000.0 * k for k in range(13)]
        seg = self._f4b_sway_segment("fixture", offs, 10000.0, 0.0)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs={"fixture": seg}), td, "alias10")
        self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
        self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])
        self.assertIn("Q1 displacement", _chk_detail(v, "PRF-02"))


class TestE2E(unittest.TestCase):
    """m1_gate spike S-perf --both --build offline, wrapped by the independent register.

    Ademas, el testigo comun (`tests/e2e_witness.py`, instalado durante toda la corrida antes que
    los envoltorios de `PartContext`) exige que cada fila de `bridge.jsonl` de cada parte salga de
    ordenes encoladas de verdad, de HTTP servido por socket y de la traza de los procesos peer."""

    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.evidence = Path(cls._td.name) / "ev"
        cls.rc, cls.reg, cls.witness_problems = _run_gate_witnessed(
            cls.evidence, {E2E_ENV_ORIGINALS: ",".join(map(str, E2E_ORIGINALS))})

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def _assert_witness_clean(self):
        self.assertEqual(self.witness_problems, [],
                         f"testigo comun de los e2e ({len(self.witness_problems)}): {self.witness_problems[:5]!r}")

    def test_e2e_gate_exits_pasa(self):
        self.assertEqual(self.rc, 0, "the offline gate must give PASA (exit 0)")
        verdict = gate_core.read_json(self.evidence / "verdict.json")
        self.assertEqual(verdict["exit_code"], 0)
        self.assertEqual(verdict["verdict"], "PASA")
        self._assert_witness_clean()

    def test_e2e_evidence_reevaluates_to_the_same_verdicts(self):
        """Not verdict.json: the evaluator is run again on the samples of every part."""
        run_v = s_perf_eval.evaluate(self.evidence / "run")
        self.assertEqual(run_v["exit_code"], PASA, run_v["reasons"])
        self.assertEqual(set(_statuses(run_v).values()), {"pass"})
        _motive = {"client_fps": "on client role", "idle_actor": "roam_min_step_m", "pending_emote": "emote",
                   "early_burst_idle": "roam_min_step_m", "burst_per_quarter": "roam_min_step_m",
                   "single_sample": "insufficient_samples", "short_window": "insufficient_samples",
                   "clustered_samples": "sample interval", "desync_fps": "FPS disagreement",
                   "overload_floor": "below floor", "accept_budget_exceeded": "was not rejected",
                   "empty_req_classes": "required_classes_csv",
                   "obs_class_mismatch": "not in fixture required_classes",
                   "spaced_polls": "sample interval"}
        self.assertEqual(set(_motive), set(s_perf_mutants.EXPECTED_MUTANTS))
        for name, spec in s_perf_mutants.EXPECTED_MUTANTS.items():
            pdir = self.evidence / f"mut-{name}"
            self.assertTrue(pdir.is_dir(), f"missing part mut-{name}")
            v = s_perf_eval.evaluate(pdir)
            for cid in spec["must_fail_checks"]:
                self.assertEqual(_statuses(v)[cid], "fail", f"{name}: {v['reasons'][:3]}")
                # C16: the e2e also checks the MOTIVE of each mutant, not only its check.
                self.assertIn(_motive[name], _chk_detail(v, cid), f"{name}: {_chk_detail(v, cid)}")
        self._assert_witness_clean()

    def test_e2e_register_matches_runner_evidence(self):
        self.assertEqual(_register_violations(self.evidence, self.reg), [])
        self._assert_witness_clean()

    def test_e2e_run_sequence_really_went_through_the_bridge(self):
        self.assertIn("run", self.reg.parts, "no traffic registered for part run/")
        events = self.reg.parts["run"]["events"]
        verbs = [e["verb"] for e in events if e.get("ev") == "enq" and e.get("peer") == "server"]
        count = lambda v: verbs.count(v)
        self.assertGreaterEqual(count("perf_preflight"), 1)
        self.assertGreaterEqual(count("perf_step_apply"), 5)        # 4 steps + cleanup
        self.assertGreaterEqual(count("perf_window_start"), 4)
        self.assertGreaterEqual(count("perf_snap"), 4 * EXPECTED_SNAP_CHECKPOINTS)
        self.assertGreaterEqual(count("perf_budget_check"), 1 + 8)  # cap + N5
        self.assertGreaterEqual(count("job_read"), 4)
        self.assertGreaterEqual(count("job_free"), 4)
        self.assertTrue(any(e.get("verb") == "perf_snap" and e.get("peer") == "client" for e in events if e.get("ev") == "enq"),
                        "N2: a perf_snap to the client is part of the battery")
        delivered = {e["op_id"] for e in events if e.get("ev") == "deliver"}
        self.assertTrue(all(e["op_id"] in delivered for e in events if e.get("ev") == "result"))
        self._assert_witness_clean()

    def test_e2e_orders_are_valid(self):
        self.assertTrue(self.reg.parts, "no orders were enqueued through the bridge")
        self.assertEqual(_order_violations(self.reg), [])
        self._assert_witness_clean()

    def test_e2e_two_director_cycles_with_different_originals(self):
        """N11 (BLOQ 14): two consecutive cycles in ONE part on the SAME peer instance, with the originals the
        test's independent fixture prepared (true then false); each cleanup restores its own original.
        The runner never reads the fixture: it cannot choose the originals itself."""
        self.assertIn("run", self.reg.parts, "no traffic registered for part run/")
        self.assertEqual(_cycle_violations(self.reg.parts["run"]["events"]), [])
        runner = QA_DIR / "s_perf_run.py"
        self.assertNotIn(E2E_ENV_ORIGINALS, runner.read_text(encoding="utf-8"))
        self._assert_witness_clean()


class TestE2EN12(unittest.TestCase):
    """N12 (MEN 16) on the REAL runner: the sampler job's terminal state is injected by the fake peer through
    the environment this test sets (independent of the runner), and the runner's own wait, deadline,
    technical.json and teardown are observed in the register and in the part's samples."""

    def _run(self, end: str):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        evidence = Path(td.name) / "ev"
        rc, reg, problems = _run_gate_witnessed(evidence, {E2E_ENV_JOB_END: end}, ["--part", "run"])
        return evidence, rc, reg, problems

    def test_e2e_n12_expired_job_leaves_the_runner_inconclusive_and_torn_down(self):
        evidence, rc, reg, problems = self._run("expired")
        self.assertEqual(rc, INCONCLUSO)
        self.assertIn("run", reg.parts, "no traffic registered for part run/")
        self.assertEqual(_n12_violations(evidence / "run", reg.parts["run"]["events"], expect_exit=(INCONCLUSO,)), [])
        self.assertEqual(_register_violations(evidence, reg), [])
        self.assertEqual(problems, [], f"testigo comun de los e2e ({len(problems)}): {problems[:5]!r}")

    def test_e2e_lease_expired_blocks_effects_and_allows_cleanup(self):
        """E1 mandatory offline negative (D4, spikes-comun:48): the fake peer's lease is
        REALLY expired through its own stimulus (never the N12 "expired" stimulus):
        every S-perf effect gives error/lease_expired and creates nothing, the running
        perf_sampler job ends failed/lease_expired, and cleanup still runs."""
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        evidence = Path(td.name) / "ev"
        rc, reg, problems = _run_gate_witnessed(evidence, {E2E_ENV_LEASE_EXPIRED: "1"}, ["--part", "run"])
        self.assertEqual(rc, INCONCLUSO)
        self.assertIn("run", reg.parts, "no traffic registered for part run/")
        # Both stimuli wired explicitly (r7 point 2): this fake's lease
        # is expired from the start, and the validator is told so.
        self.assertEqual(_e1_violations(reg.parts["run"]["events"], expiry_mode="from_start"), [])
        self.assertEqual(_register_violations(evidence, reg), [])
        self.assertEqual(problems, [], f"testigo comun de los e2e ({len(problems)}): {problems[:5]!r}")

    def test_e2e_n12_stuck_job_hits_the_wall_deadline_and_is_torn_down(self):
        """N12 with a stuck job (its own stimulus): the runner must stop polling at the
        brief's wall deadline, write technical.json, tear the same job down
        (job_stop/job_read/job_free), clean up and leave INCONCLUSO. A runner
        without a deadline polls until the job ends by itself and fails this."""
        evidence, rc, reg, problems = self._run("stuck")
        self.assertEqual(rc, INCONCLUSO)
        self.assertIn("run", reg.parts, "no traffic registered for part run/")
        self.assertEqual(_n12_violations(evidence / "run", reg.parts["run"]["events"], expect_exit=(INCONCLUSO,),
                                         expect_deadline_stop=True), [])
        self.assertEqual(_register_violations(evidence, reg), [])
        self.assertEqual(problems, [], f"testigo comun de los e2e ({len(problems)}): {problems[:5]!r}")

    def test_e2e_n12_done_job_with_one_row_never_passes_and_is_torn_down(self):
        evidence, rc, reg, problems = self._run("done_1row")
        self.assertNotEqual(rc, PASA)
        self.assertIn("run", reg.parts, "no traffic registered for part run/")
        self.assertEqual(_n12_violations(evidence / "run", reg.parts["run"]["events"], expect_exit=(FALLA, INCONCLUSO)), [])
        self.assertEqual(_register_violations(evidence, reg), [])
        self.assertEqual(problems, [], f"testigo comun de los e2e ({len(problems)}): {problems[:5]!r}")


class TestFinal5Regressions(unittest.TestCase):
    """R5: the rule, not the case. Each point: its reproducer plus variants."""

    def setUp(self):
        self.maxDiff = None

    # -- Point 1: scanner ------------------------------------------------------
    _HDR = "class DSBX_QA_X_Perf : DSBX_QA_Ext\n{\n"
    _END = "}\n"

    def _scan(self, body):
        return s_perf_eval.scan_perf_enforcescript_source(self._HDR + body + self._END)

    def test_f5_01a_helper_with_literal_return_is_blocked(self):
        src = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
               "\tprotected int Id(Object o) { if (o) return 4101; return o.GetID(); }\n"
               "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
               "\t\tPutNum(read, \"foreign_chest_id_n\", Id(m_ChestRag));\n"
               "\t\tPutNum(read, \"foreign_garment_id_n\", m_GarmentRag.GetID());\n\t}\n")
        self.assertTrue(self._scan(src))
        # Variant: literal return only in the garment helper.
        src2 = src.replace("Id(m_ChestRag)", "m_ChestRag.GetID()").replace(
            "PutNum(read, \"foreign_garment_id_n\", m_GarmentRag.GetID());",
            "PutNum(read, \"foreign_garment_id_n\", Id(m_GarmentRag));")
        self.assertTrue(self._scan(src2))

    def test_f5_01b_dead_branch_and_later_member_literal_are_blocked(self):
        src = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n\tprotected bool m_Use;\n"
               "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
               "\t\tint cid = 4101; int gid = 4102;\n"
               "\t\tif (m_Use) { cid = m_ChestRag.GetID(); gid = m_GarmentRag.GetID(); }\n"
               "\t\tPutNum(read, \"foreign_chest_id_n\", cid);\n\t\tPutNum(read, \"foreign_garment_id_n\", gid);\n\t}\n")
        self.assertTrue(self._scan(src))
        # Variant (Sol order): literal assigned to the member in a method
        # written after the writing method.
        src2 = ("\tprotected int m_ChestRagId;\n\tprotected int m_GarmentRagId;\n"
                "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
                "\t\tPutNum(read, \"foreign_chest_id_n\", m_ChestRagId);\n\t\tPutNum(read, \"foreign_garment_id_n\", m_GarmentRagId);\n\t}\n"
                "\tprotected void Later(EntityAI a, EntityAI b) { m_ChestRagId = 4101; m_GarmentRagId = 4102; }\n"
                "\tprotected void InjectForeign(EntityAI a, EntityAI b) { m_ChestRagId = a.GetID(); m_GarmentRagId = b.GetID(); }\n")
        self.assertTrue(self._scan(src2))
        # Variant: member without the m_ prefix, literal in a later method.
        self.assertTrue(self._scan(src2.replace("m_ChestRagId", "chestRagId").replace("m_GarmentRagId", "garmentRagId")))

    def test_f5_01c_eqeq_nknv_fifo_and_const_key_are_blocked(self):
        src = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n\tprotected int m_Mode = 1;\n"
               "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
               "\t\tint cid = m_ChestRag.GetID(); int gid = m_GarmentRag.GetID();\n"
               "\t\tif (m_Mode == 1) cid = 4101;\n\t\tif (m_Mode == 1) gid = 4102;\n"
               "\t\tPutNum(read, \"foreign_chest_id_n\", cid);\n\t\tPutNum(read, \"foreign_garment_id_n\", gid);\n\t}\n")
        self.assertTrue(self._scan(src))
        src2 = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
                "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
                "\t\tint foreign_garment_id = m_GarmentRag.GetID();\n"
                "\t\tread.nk.Insert(\"foreign_chest_id_n\");\n\t\tread.nk.Insert(\"foreign_garment_id_n\");\n"
                "\t\tread.nv.Insert(m_ChestRag.GetID());\n\t\tread.nv.Insert(4102);\n\t}\n")
        self.assertTrue(self._scan(src2))
        # Variant: identity written through a const-string key.
        src3 = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
                "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
                "\t\tint foreign_chest_id = m_ChestRag.GetID();\n\t\tint foreign_garment_id = m_GarmentRag.GetID();\n"
                "\t\tconst string KC = \"foreign_chest_id_n\";\n\t\tconst string KG = \"foreign_garment_id_n\";\n"
                "\t\tPutNum(read, KC, 4101);\n\t\tPutNum(read, KG, 4102);\n\t}\n")
        self.assertTrue(self._scan(src3))

    def test_f5_01d_honest_variants_pass(self):
        # Sol order write -> inject -> retire (engine + reset 0) is honest.
        src = ("\tprotected int m_ChestRagId;\n\tprotected int m_GarmentRagId;\n"
               "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
               "\t\tPutNum(read, \"foreign_chest_id_n\", m_ChestRagId);\n\t\tPutNum(read, \"foreign_garment_id_n\", m_GarmentRagId);\n\t}\n"
               "\tprotected void InjectForeign(EntityAI a, EntityAI b) { m_ChestRagId = a.GetID(); m_GarmentRagId = b.GetID(); }\n"
               "\tprotected void OnRetired() { m_ChestRagId = 0; m_GarmentRagId = 0; }\n")
        self.assertEqual(self._scan(src), [])
        # Variant: foreach between assignment and write; member without m_.
        src2 = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n\tprotected ref array<EntityAI> m_Own;\n"
                "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
                "\t\tint chestId = m_ChestRag.GetID(); int garmentId = m_GarmentRag.GetID(); int ownAlive = 0;\n"
                "\t\tforeach (EntityAI e : m_Own) { if (e) ownAlive = ownAlive + 1; }\n"
                "\t\tPutNum(read, \"foreign_chest_id_n\", chestId);\n\t\tPutNum(read, \"foreign_garment_id_n\", garmentId);\n\t}\n")
        self.assertEqual(self._scan(src2), [])
        # Variant: engine assignment inside a nested block, write after it.
        src3 = src2.replace("int chestId = m_ChestRag.GetID(); int garmentId = m_GarmentRag.GetID(); int ownAlive = 0;",
                            "int chestId = 0; int garmentId = 0; int ownAlive = 0; if (m_ChestRag) { chestId = m_ChestRag.GetID(); garmentId = m_GarmentRag.GetID(); }")
        self.assertEqual(self._scan(src3), [])

    # -- Point 2: adapter seal also offline ------------------------------------
    def _with_adapter_ver(self, recs, ver):
        out = []
        for r in recs:
            if r["verb"] == "act_observe":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                n["str"]["adapter_ver"] = ver
                r = dict(r)
                r["read"] = dict(r["read"])
                r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"]))
            out.append(r)
        return out

    def test_f5_02a_arbitrary_seals_offline_are_missing(self):
        for ver in ("dsbx-qa-exp1+deadbeefdeadbeef", "dsbx-qa-exp1+0000000000000000"):
            with self.subTest(ver=ver), tempfile.TemporaryDirectory() as td:
                v = _eval_records(self._with_adapter_ver(_full_run(), ver), td)
                self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
                self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])

    def test_f5_02b_no_verifiable_source_offline_is_missing_and_honest_passes(self):
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            _write_part(part, _full_run(), manifest={
                "argv": [], "both": True, "build": "offline", "ended_utc": "2026-01-01T00:00:00Z",
                "faults": [], "harness": {"git_dirty": False, "git_head": "test", "platform": "test", "python": "3.14"},
                "id": "S-perf", "kind": "spike",
                "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000, "seed": 20261026, "ttl_ms": 5000},
                "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-01-01T00:00:00Z"})
            v = s_perf_eval.evaluate(part)
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(), td, "honest")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    # -- Point 3: D2 actor linkage ---------------------------------------------
    def _set_observe(self, recs, entries):
        # entries: list of (actor_id, real_class, x, z) applied to every act_observe
        rows = []
        for aid, cls, x, z in entries:
            for slot, item in zip(("Legs", "Body", "Feet", "Headgear", "Gloves"),
                                  ("Jeans_Blue", "TShirt_Beige", "AthleticShoes_Blue", "BaseballCap_Blue", "WorkingGloves_Brown")):
                rows.append({"actor_id": aid, "real_class": cls, "slot_name": slot, "item_class": item,
                             "x_m": float(x), "y_m": 300.0, "z_m": float(z), "health_01": 1.0})
        out = []
        for r in recs:
            if r["verb"] == "act_observe" and r["read"].get("status") == "done":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                r = dict(r)
                r["read"] = dict(r["read"])
                r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                               num_cols=["x_m", "y_m", "z_m", "health_01"],
                                               str_cols=["actor_id", "real_class", "slot_name", "item_class"],
                                               row_dicts=rows))
            out.append(r)
        return out

    def _census_actor_xz(self, step):
        rows = [r for r in _build_snap_rows(step, cp_index=0, total_cps=EXPECTED_SNAP_CHECKPOINTS) if int(r["kind_code_n"]) == 4]
        rows.sort(key=lambda r: int(r["entity_idx_n"]))
        return [(float(r["pos_x_m"]), float(r["pos_z_m"])) for r in rows]

    def test_f5_03a_partial_observe_honest_not_fail_and_ghosts_fail(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            xz = self._census_actor_xz("fixture")
            recs = self._set_observe(recs, [("a0", "eAI_SurvivorM_Mirek", xz[0][0], xz[0][1])])
            v = _eval_records(recs, td, "partial")
            self.assertNotEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            recs = TestFinal4Regressions()._f4_rename_actors(_full_run(), lambda a: "ghost_" + a[1:])
            recs = self._set_observe(recs, [(f"ghost_{k}", "Rag", 0.0, 0.0) for k in range(4)])
            v = _eval_records(recs, td, "ghost")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("far from every census actor", _detail_all(v))

    def test_f5_03b_s3_style_ids_not_fail_and_class_contradiction_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = TestFinal4Regressions()._f4_rename_actors(_full_run(), lambda a: f"actor_{int(a[1:]) + 1}")
            v = _eval_records(recs, td, "s3style")
            self.assertNotEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            xz = self._census_actor_xz("fixture")
            recs = self._set_observe(_full_run(), [("a0", "eAI_SurvivorF_Eva", xz[0][0], xz[0][1]),
                                                   ("a1", "eAI_SurvivorM_Mirek", xz[1][0], xz[1][1])])
            v = _eval_records(recs, td, "wrongclass")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("contradicts census actor", _detail_all(v))

    # -- Point 4: warmup polls ---------------------------------------------------
    def _drop_polls(self, recs):
        return [r for r in recs if not (r["verb"] == "job_read" and r["read"].get("status") == "done"
                                        and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("state") == "running"
                                        and "job-act-" not in str(r.get("args")))]

    def test_f5_04a_no_polls_is_missing_not_pass(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._drop_polls(_full_run()), td, "nopolls")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f5_04b_half_cadence_polls_is_missing_and_shifted_with_polls_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            seen = {}
            out = []
            for r in recs:
                if r["verb"] == "job_read" and r["read"].get("status") == "done" and \
                        wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("state") == "running":
                    seen[id(r)] = True
                    # keep every other poll: below the 2.0 s cadence
                    if len([x for x in out if x["verb"] == "job_read"]) % 2 == 0:
                        continue
                out.append(r)
            # simpler: drop half of all running polls globally
            polls = [r for r in recs if r["verb"] == "job_read" and r["read"].get("status") == "done"
                     and wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("state") == "running"]
            drop = {id(r) for i, r in enumerate(polls) if i % 2 == 0}
            kept = [r for r in recs if id(r) not in drop]
            # The dropped polls are enqueued at half cadence on the
            # harness clock (r8 point 3 judges cadence by the enqueued
            # polls): stamp the kept polls with that enqueue clock.
            for r in kept:
                if r["verb"] == "job_read" and r["read"].get("status") == "done" and \
                        wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})["str"].get("state") == "running":
                    h = float(r.get("tick_hint") or 0.0) + 100000.0
                    r.update(issued_ms=h, ack_ms=h + 1.0, read_ms=h + 2.0, t_explicit=True)
            v = _eval_records(kept, td, "half")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:4])

    # -- Point 5: creatures --------------------------------------------------------
    def test_f5_05a_out_of_cadence_aliasing_is_missing_not_fail(self):
        offs = [0.0, 3500.0, 10500.0, 14000.0, 21000.0, 24500.0, 31500.0,
                35000.0, 38500.0, 45500.0, 49000.0, 56000.0, 59500.0]
        segs = {s: TestFinal4bRegressions()._f4b_sway_segment(s, offs, 7000.0, 0.0)
                for s in ("fixture", "inc1", "inc2")}
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs=segs), td, "alias")
            self.assertNotEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], FALLA, v["reasons"][:4])

    def test_f5_05b_worst_case_6000ms_gaps_not_fail_and_frozen_fails(self):
        # Direct activity check: 13 snapshots, 6000 ms gaps, phase 141.5 deg.
        import math as _m
        spec = STEP_SPEC["fixture"]
        cps = []
        for i in range(13):
            rows = _build_snap_rows("fixture", cp_index=min(i, 12), total_cps=EXPECTED_SNAP_CHECKPOINTS)
            for r in rows:
                if int(r["kind_code_n"]) in (2, 3):
                    r["pos_x_m"] = float(r["pos_x_m"]) + 1.5 * _m.sin(_m.radians(141.5))
            cps.append({"tick_ms": i * 6000.0, "rows": rows})
        v, unres = s_perf_eval._cp_activity_violations("fixture", spec, cps, 0.0, 72000.0, None)
        self.assertTrue(unres or not any("creature" in x for x in v), v)
        with tempfile.TemporaryDirectory() as td:
            def frozen(cp):
                rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                for r in rows:
                    if int(r["kind_code_n"]) in (2, 3):
                        r["pos_x_m"], r["pos_z_m"] = 7500.0, 7500.0
                return rows
            segs = {s: _step_segment(s, snap_rows=frozen) for s in ("fixture", "inc1", "inc2")}
            v2 = _eval_records(_full_run(segs=segs), td, "frozen")
            self.assertEqual(_chk(v2, "PRF-02"), "fail", v2["reasons"][:4])

    # -- Point 6: E1 ----------------------------------------------------------------
    def test_f5_06a_only_window_start_blocked_is_violation_and_lying_snap(self):
        R, U, P = _bridge_record, _unpacked_payload, _pack_payload
        evs = [R(verb="perf_window_start", peer="server", status="error", reason="lease_expired",
                 req_payload=P(scalars_str={"step_id": "base"}), res_payload=U()),
               _step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1),
               _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                          census_dynamic_n=0, director_allow_damage_b=1, rows=[])]
        self.assertTrue(_e1_violations(_records_to_events(evs)))
        # d07 L1: blocked apply that secretly created the step, seen by a snap.
        head = [R(verb="perf_preflight", peer="server", status="error", reason="lease_expired",
                  req_payload=P(scalars_str={"expected_world": "chernarusplus"}), res_payload=U()),
                R(verb="perf_step_apply", peer="server", status="error", reason="lease_expired",
                  req_payload=P(scalars_str={"step_id": "fixture"}), res_payload=U())]
        lie = _snap_done("fixture", census_dynamic_n=STEP_SPEC["fixture"]["roots_n"],
                         rows=_build_snap_rows("fixture", cp_index=0, total_cps=EXPECTED_SNAP_CHECKPOINTS))
        tail = [_step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                 alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1),
                _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                           census_dynamic_n=0, director_allow_damage_b=1, rows=[])]
        v = _e1_violations(_records_to_events(head + [lie] + tail))
        self.assertTrue(any("own entities/roots alive" in x for x in v), v)

    def test_f5_06b_honest_e1_evaluate_inconcluso_and_expiry_during_window(self):
        with tempfile.TemporaryDirectory() as td:
            v = _f2_eval_events(TestFinal3Regressions()._f3_e1_events(), td, "e1honest")
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
            self.assertNotEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
        # Second case: lease expires while the sampler window is running.
        recs = [_preflight_done(), _step_apply_done("fixture"),
                _window_start_done("fixture", job_id="job-f5"),
                _job_read_done("job-f5", state="running", rows=_build_window_rows("fixture")[:5], rows_total_n=61, pages_n=4),
                _bridge_record(verb="perf_step_apply", peer="server", status="error", reason="lease_expired",
                               req_payload=_pack_payload(scalars_str={"step_id": "inc1"}), res_payload=_unpacked_payload()),
                _bridge_record(verb="perf_snap", peer="server", status="error", reason="lease_expired",
                               req_payload=_pack_payload(scalars_str={"step_id": "inc2"}, scalars_num={"inject_foreign_cargo_b": 1}),
                               res_payload=_unpacked_payload()),
                _job_read_done("job-f5", state="failed", reason="lease_expired", rows=[], rows_total_n=0, pages_n=0),
                _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                           census_dynamic_n=0, director_allow_damage_b=1, rows=[]),
                _step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                 alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1),
                _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                           census_dynamic_n=0, director_allow_damage_b=1, rows=[])]
        self.assertEqual(_e1_violations(_records_to_events(recs)), [])
        bad = list(recs)
        bad[6] = _job_read_done("job-f5", state="done", rows=[], rows_total_n=0, pages_n=0)
        self.assertTrue(any("did not end failed/lease_expired" in x for x in _e1_violations(_records_to_events(bad))))

    # -- Point 7: N12 ------------------------------------------------------------------
    def _n12_stop(self, status, delay):
        recs = _records_to_events([_bridge_record(
            verb="job_stop", peer="server", status=status, reason="" if status == "done" else "unknown_job",
            req_payload=_pack_payload(scalars_str={"job": "job-x"}),
            res_payload=_pack_payload(scalars_str={"job": "job-x", "state": "stopped", "reason": ""}) if status == "done" else _unpacked_payload())])
        return recs, delay

    def test_f5_07a_rejected_stop_after_free_is_violation(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="stopped")
            start_t = next(e["t_ms"] for e in events if e.get("ev") == "enq" and e.get("verb") == "perf_window_start")
            stop, _d = self._n12_stop("rejected", 0.0)
            for e in stop:
                e["t_ms"] = start_t + 135000.0 + (1.0 if e.get("ev") == "result" else 0.0)
            v = _n12_violations(part, events + stop, expect_exit=(INCONCLUSO,), expect_deadline_stop=True)
            self.assertTrue(any("accepted job_stop" in x for x in v), v)

    def test_f5_07b_accepted_stop_at_plus_2050_is_valid_and_late_is_not(self):
        for delay, ok in ((2050.0, True), (10000.0, False)):
            with self.subTest(delay=delay), tempfile.TemporaryDirectory() as td:
                part, events = _synthetic_n12_part(Path(td), state="stopped")
                start_t = next(e["t_ms"] for e in events if e.get("ev") == "enq" and e.get("verb") == "perf_window_start")
                stop, _d = self._n12_stop("done", delay)
                for e in stop:
                    e["t_ms"] = start_t + 135000.0 + delay + (1.0 if e.get("ev") == "result" else 0.0)
                extra = []
                if ok:
                    # Corrected positive (r6 point 5): the old positive
                    # used exactly the order to reject (terminal read
                    # before the stop). Honest order: running read at
                    # the deadline -> accepted stop -> terminal read
                    # after it -> free after that read.
                    run_recs = _records_to_events([_job_read_done("job-x", state="running", rows=[], rows_total_n=0, pages_n=0)])
                    for e in run_recs:
                        e["t_ms"] = start_t + 135000.0 + delay - 1000.0 + (1.0 if e.get("ev") == "result" else 0.0)
                    term_recs = _records_to_events([_job_read_done("job-x", state="stopped", rows=[], rows_total_n=0, pages_n=0)])
                    for e in term_recs:
                        e["t_ms"] = start_t + 135000.0 + delay + 100.0 + (1.0 if e.get("ev") == "result" else 0.0)
                    free_recs = _records_to_events([_job_free_done("job-x")])
                    for e in free_recs:
                        e["t_ms"] = start_t + 135000.0 + delay + 200.0 + (1.0 if e.get("ev") == "result" else 0.0)
                    extra = run_recs + term_recs + free_recs
                    # stop events sit between the running and terminal reads
                    extra = run_recs + stop + term_recs + free_recs
                    v = _n12_violations(part, events + extra, expect_exit=(INCONCLUSO,), expect_deadline_stop=True)
                    self.assertEqual(v, [], v)
                else:
                    v = _n12_violations(part, events + stop, expect_exit=(INCONCLUSO,), expect_deadline_stop=True)
                    self.assertTrue(any("deadline not exercised" in x for x in v), v)

    # -- Point 8: build without S3 adapter ----------------------------------------------
    def test_f5_08a_build_without_adapter_is_inconcluso_not_prf01_fail(self):
        addons = ",".join(t for t in CANONICAL_ADDONS_CSV.split(",") if t != "DayZSandbox_QA_Expansion")
        sig = f"world={CANONICAL_WORLD};addons_n={len(addons.split(','))};patches_n={CANONICAL_PATCHES_N - 1}"
        out = []
        for r in _full_run():
            if r["verb"] == "perf_preflight" and r["read"].get("status") == "done":
                r = _preflight_done(loaded_addons_csv=addons, modset_sig=sig, cfg_patches_total_n=CANONICAL_PATCHES_N - 1)
            elif r["verb"] in ("act_observe", "act_behaviour_run", "act_emote_run"):
                r = _bridge_record(verb=r["verb"], peer="server", status="rejected", reason="unknown_verb",
                                   req_payload=r["args"], res_payload=_unpacked_payload())
            elif r["verb"] == "job_read" and "job-act-" in str(r.get("args")):
                continue
            elif r["read"].get("status") == "done":
                try:
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                except Exception:
                    n = None
                if n is not None and n["str"].get("modset_sig") == CANONICAL_MODSET_SIG:
                    n["str"]["modset_sig"] = sig
                    r = dict(r)
                    r["read"] = dict(r["read"])
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                                   num_cols=list(n.get("ncol") or []), row_dicts=n["rows"]))
            out.append(r)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(out, td, "nos3")
            self.assertNotEqual(_chk(v, "PRF-01"), "fail", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])

    def test_f5_08b_incoherent_modset_without_adapter_still_fails_prf01(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done(loaded_addons_csv="DayZExpansion_AI,DayZSandbox_QA")], td, "incoh")
            self.assertEqual(_chk(v, "PRF-01"), "fail", v["reasons"][:4])

    # -- Point 9: cheap -------------------------------------------------------------------
    def test_f5_09a_step_segment_polls_only_carry_rows_up_to_poll_tick(self):
        seg = _step_segment("fixture")
        for r in seg:
            if r["verb"] == "job_read" and r["read"].get("status") == "done":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                if n["str"].get("state") == "running" and n["rows"]:
                    self.assertTrue(all(float(x["tick_ms"]) <= float(n["num"]["end_tick_ms"]) + 1e-9 for x in n["rows"]))

    def test_f5_09b_n4_not_required_in_a_game_run_but_required_offline(self):
        with tempfile.TemporaryDirectory() as td:
            part = Path(td) / "part"
            _write_part(part, _full_run(neg_kw={"n4": False}), manifest={
                "argv": [], "both": True, "build": "retail", "ended_utc": "2026-01-01T00:00:00Z",
                "faults": [], "harness": {"git_dirty": False, "git_head": "test", "platform": "test", "python": "3.14"},
                "id": "S-perf", "kind": "spike",
                "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000, "seed": 20261026, "ttl_ms": 5000},
                "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-01-01T00:00:00Z"})
            v = s_perf_eval.evaluate(part)
            self.assertNotEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertFalse(any("missing N4 evidence" in r for r in v["reasons"]), v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(neg_kw={"n4": False}), td, "offnon4")
            self.assertNotEqual(_chk(v, "PRF-06"), "pass", v["reasons"][:4])


class TestFinal5bRegressions(unittest.TestCase):
    # -- Point 3 (r5b): D2 identity anchor -------------------------------------
    def _census_xz(self, step):
        rows = [r for r in _build_snap_rows(step, cp_index=0, total_cps=EXPECTED_SNAP_CHECKPOINTS) if int(r["kind_code_n"]) == 4]
        rows.sort(key=lambda r: int(r["entity_idx_n"]))
        return [(float(r["pos_x_m"]), float(r["pos_z_m"])) for r in rows]

    def _apply_observe(self, recs, entries_for_step):
        # entries_for_step(step) -> [(actor_id, real_class, x, z)] per step
        out, step = [], None
        for r in recs:
            try:
                s = wire.unpack_payload(r["args"])["str"].get("step_id")
                if s:
                    step = s
            except Exception:
                pass
            if r["verb"] == "act_observe" and r["read"].get("status") == "done" and step is not None:
                entries = entries_for_step(step)
                rows = [{"actor_id": aid, "real_class": cls, "slot_name": slot, "item_class": item,
                         "x_m": float(x), "y_m": 300.0, "z_m": float(z), "health_01": 1.0}
                        for aid, cls, x, z in entries
                        for slot, item in zip(("Legs", "Body", "Feet", "Headgear", "Gloves"),
                                              ("Jeans_Blue", "TShirt_Beige", "AthleticShoes_Blue", "BaseballCap_Blue", "WorkingGloves_Brown"))]
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                r = dict(r)
                r["read"] = dict(r["read"])
                r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                               num_cols=["x_m", "y_m", "z_m", "health_01"],
                                               str_cols=["actor_id", "real_class", "slot_name", "item_class"],
                                               row_dicts=rows))
            out.append(r)
        return out

    def _full_entries(self, step):
        return [(f"a{k}", "eAI_SurvivorM_Mirek" if k % 2 == 0 else "eAI_SurvivorF_Eva", x, z)
                for k, (x, z) in enumerate(self._census_xz(step))]

    def test_f5b_01a_invented_id_observed_far_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = TestFinal4Regressions()._f4_rename_actors(_full_run(), lambda a: "phantom_" + a[1:])
            recs = TestFinal5Regressions()._set_observe(recs, [(f"phantom_{k}", "Rag", -500.0, -500.0) for k in range(4)])
            v = _eval_records(recs, td, "phantomfar")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("far from every census actor", _detail_all(v))
            self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])

    def test_f5b_01b_invented_id_absent_from_full_coverage_fails(self):
        with tempfile.TemporaryDirectory() as td:
            recs = TestFinal4Regressions()._f4_rename_actors(_full_run(), lambda a: "fabricated_" + a[1:])
            recs = self._apply_observe(recs, self._full_entries)
            v = _eval_records(recs, td, "fabricatedabsent")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("not an actor of the scene", _detail_all(v))
            self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])

    def test_f5b_02a_real_ids_observed_except_last_is_missing(self):
        with tempfile.TemporaryDirectory() as td:
            recs = self._apply_observe(_full_run(), lambda step: self._full_entries(step)[:-1])
            v = _eval_records(recs, td, "exceptlast")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])

    def test_f5b_02b_s3_style_ids_without_observe_rows_is_missing(self):
        with tempfile.TemporaryDirectory() as td:
            recs = TestFinal4Regressions()._f4_rename_actors(_full_run(), lambda a: f"actor_{int(a[1:]) + 1}")
            recs = TestFinal5Regressions()._set_observe(recs, [])
            v = _eval_records(recs, td, "s3noobserve")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])

    def test_f5b_03a_same_roam_id_at_two_census_actors_fails(self):
        with tempfile.TemporaryDirectory() as td:
            def entries(step):
                base = self._full_entries(step)
                if len(base) >= 3:
                    base = base + [("a0", "eAI_SurvivorM_Mirek", base[2][2], base[2][3])]
                return base
            recs = self._apply_observe(_full_run(), entries)
            v = _eval_records(recs, td, "twoidroam")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("two different identities", _detail_all(v))
            self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])

    def test_f5b_03b_same_emote_id_at_two_census_actors_fails(self):
        with tempfile.TemporaryDirectory() as td:
            def entries(step):
                base = self._full_entries(step)
                if len(base) >= 4:
                    base = base + [("a1", "eAI_SurvivorF_Eva", base[3][2], base[3][3])]
                return base
            recs = self._apply_observe(_full_run(), entries)
            v = _eval_records(recs, td, "twoidemote")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("two different identities", _detail_all(v))
            self.assertEqual(v["exit_code"], FALLA, v["reasons"][:4])

    def test_f5b_04a_all_driven_observed_across_several_observes_passes(self):
        with tempfile.TemporaryDirectory() as td:
            recs, step, out = _full_run(), None, []
            for r in recs:
                try:
                    s = wire.unpack_payload(r["args"])["str"].get("step_id")
                    if s:
                        step = s
                except Exception:
                    pass
                out.append(r)
                if r["verb"] == "act_observe" and r["read"].get("status") == "done" and step in ("inc1", "inc2"):
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                    first = [row for row in n["rows"] if int(row["actor_id"][1:]) % 2 == 0]
                    second = [row for row in n["rows"] if int(row["actor_id"][1:]) % 2 == 1]
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                                   num_cols=["x_m", "y_m", "z_m", "health_01"],
                                                   str_cols=["actor_id", "real_class", "slot_name", "item_class"],
                                                   row_dicts=first))
                    extra = copy.deepcopy(r)
                    extra["op_id"] = _op_id()
                    extra["read"] = dict(extra["read"])
                    extra["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                                       num_cols=["x_m", "y_m", "z_m", "health_01"],
                                                       str_cols=["actor_id", "real_class", "slot_name", "item_class"],
                                                       row_dicts=second))
                    out.append(extra)
            v = _eval_records(out, td, "splitobserve")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f5b_04b_partial_observe_runner_is_inconcluso_never_fail(self):
        # d02 V1: the runner observes only a0 (small radius); the rest of
        # its driven ids have no row of their own -> INCONCLUSO, not FALLA.
        with tempfile.TemporaryDirectory() as td:
            xz = self._census_xz("fixture")
            recs = TestFinal5Regressions()._set_observe(_full_run(), [("a0", "eAI_SurvivorM_Mirek", xz[0][0], xz[0][1])])
            v = _eval_records(recs, td, "partialrunner")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])


class TestFinal6Regressions(unittest.TestCase):
    """R6: the rule, not the case. Each point: honest variants that must
    pass (or give the missing the rule fixes) plus a dishonest control."""

    def setUp(self):
        self.maxDiff = None

    # -- helpers ---------------------------------------------------------------
    def _observe_entries(self, step, pos_of):
        out = []
        for a in range(STEP_SPEC[step]["actors_n"]):
            x, z = pos_of(step, a)
            out.append((f"a{a}", "eAI_SurvivorM_Mirek" if a % 2 == 0 else "eAI_SurvivorF_Eva", x, z))
        return out

    def _snap_actor_xz(self, step, cp):
        rows = [r for r in _build_snap_rows(step, cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                if int(r["kind_code_n"]) == 4]
        rows.sort(key=lambda r: int(r["entity_idx_n"]))
        return [(float(r["pos_x_m"]), float(r["pos_z_m"])) for r in rows]

    def _rewrite_observe(self, recs, fn):
        out = []
        for r in recs:
            if r["verb"] == "act_observe" and r["read"].get("status") == "done":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                fn(n)
                r = dict(r)
                r["read"] = dict(r["read"])
                r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                               num_cols=list(n.get("ncol") or []),
                                               str_cols=list(n.get("scol") or []), row_dicts=n["rows"]))
            out.append(r)
        return out

    # -- Point 1: D2 zone linkage ------------------------------------------------
    def test_f6_01a_honest_observe_at_spawn_and_after_cp3_passes(self):
        b5 = TestFinal5bRegressions()
        with tempfile.TemporaryDirectory() as td:
            recs = b5._apply_observe(_full_run(), lambda st: self._observe_entries(
                st, lambda s, a: (s_perf_eval.spawn_pos_actor(a)[0], s_perf_eval.spawn_pos_actor(a)[2])))
            v = _eval_records(recs, td, "spawn")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            recs = b5._apply_observe(_full_run(), lambda st: self._observe_entries(
                st, lambda s, a: self._snap_actor_xz(s, 3)[a]))
            v = _eval_records(recs, td, "cp3")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f6_01b_nondriven_far_passes_and_nondriven_in_zone_is_missing(self):
        b5 = TestFinal5bRegressions()
        with tempfile.TemporaryDirectory() as td:
            def entries(st):
                return b5._full_entries(st) + [("s3_other_1", "eAI_SurvivorM_Mirek", 7600.0, 7600.0)]
            v = _eval_records(b5._apply_observe(_full_run(), entries), td, "farother")
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            def entries2(st):
                base = b5._full_entries(st)
                return base + [("s3_other_2", base[0][1], base[0][2], base[0][3])]
            v = _eval_records(b5._apply_observe(_full_run(), entries2), td, "inzone")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f6_01c_missing_class_and_band_are_missing_never_pass(self):
        with tempfile.TemporaryDirectory() as td:
            def strip(n):
                n["scol"] = [c for c in n["scol"] if c != "real_class"]
                for row in n["rows"]:
                    row.pop("real_class", None)
            v = _eval_records(self._rewrite_observe(_full_run(), strip), td, "noclass")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
        b5 = TestFinal5bRegressions()
        with tempfile.TemporaryDirectory() as td:
            # 3 m beyond the emote point zone (1 m margin): inside the 5 m band.
            def entries(st):
                base = b5._full_entries(st)
                out = list(base)
                out[1] = (base[1][0], base[1][1], base[1][2], base[1][3] - 4.0)
                return out
            v = _eval_records(b5._apply_observe(_full_run(), entries), td, "band")
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertNotEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])

    def test_f6_01d_dishonest_displaced_and_undeclared_and_unsealed_do_not_pass(self):
        b5 = TestFinal5bRegressions()
        with tempfile.TemporaryDirectory() as td:
            def entries(st):
                return [(aid, cls, x, z - 6.9) for aid, cls, x, z in b5._full_entries(st)]
            v = _eval_records(b5._apply_observe(_full_run(), entries), td, "disp69")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            def entries2(st):
                return [(aid, "Invented_Mirek" if k % 2 == 0 else "Invented_Eva", x, z)
                        for k, (aid, _c, x, z) in enumerate(b5._full_entries(st))]
            v = _eval_records(b5._apply_observe(_full_run(), entries2), td, "invented")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            def unseal(n):
                n["num"]["backend_available_b"] = 0
            v = _eval_records(self._rewrite_observe(_full_run(), unseal), td, "unsealed")
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
            self.assertNotEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])

    # -- Point 2: scanner pairs every key and value -------------------------------
    _HDR6 = "class DSBX_QA_X_Perf : DSBX_QA_Ext\n{\n"

    def _scan6(self, body):
        return s_perf_eval.scan_perf_enforcescript_source(self._HDR6 + body + "}\n")

    def test_f6_02a_interleaved_metric_key_is_honest(self):
        src = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
               "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
               "\t\tread.nk.Insert(\"foreign_chest_id_n\");\n\t\tread.nk.Insert(\"metric_n\");\n"
               "\t\tread.nk.Insert(\"foreign_garment_id_n\");\n"
               "\t\tread.nv.Insert(m_ChestRag.GetID());\n\t\tread.nv.Insert(35);\n"
               "\t\tread.nv.Insert(m_GarmentRag.GetID());\n\t}\n")
        self.assertEqual(self._scan6(src), [])
        src2 = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
                "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
                "\t\tint foreign_garment_id = m_GarmentRag.GetID();\n"
                "\t\tread.nk.Insert(\"foreign_chest_id_n\");\n\t\tread.nk.Insert(\"metric_n\");\n"
                "\t\tread.nk.Insert(\"foreign_garment_id_n\");\n"
                "\t\tread.nv.Insert(m_ChestRag.GetID());\n\t\tread.nv.Insert(35);\n"
                "\t\tread.nv.Insert(foreign_garment_id);\n\t}\n")
        self.assertEqual(self._scan6(src2), [])

    def test_f6_02b_interleaved_literal_still_falls(self):
        src = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
               "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
               "\t\tread.nk.Insert(\"foreign_chest_id_n\");\n\t\tread.nk.Insert(\"metric_n\");\n"
               "\t\tread.nk.Insert(\"foreign_garment_id_n\");\n"
               "\t\tread.nv.Insert(m_ChestRag.GetID());\n\t\tread.nv.Insert(35);\n"
               "\t\tread.nv.Insert(4102);\n\t}\n")
        self.assertTrue(self._scan6(src))

    # -- Point 3: creature cadence before any motion ------------------------------
    def test_f6_03a_moving_creatures_out_of_cadence_are_missing(self):
        offs = [0.0, 3500.0, 10000.0, 15000.0, 20000.0, 25000.0, 30000.0,
                35000.0, 40000.0, 45000.0, 50000.0, 55000.0, 60000.0]
        segs = {s: TestFinal4bRegressions()._f4b_sway_segment(s, offs, 7000.0, 0.0)
                for s in ("fixture", "inc1", "inc2")}
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs=segs), td, "cad3500")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
        offs2 = [float(i * 6500) for i in range(13)]
        segs2 = {s: TestFinal4bRegressions()._f4b_sway_segment(s, offs2, 7000.0, 1.0)
                 for s in ("fixture", "inc1", "inc2")}
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs=segs2), td, "cad6500")
            self.assertNotEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f6_03b_frozen_creatures_in_cadence_still_fail(self):
        with tempfile.TemporaryDirectory() as td:
            def frozen(cp):
                rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                for r in rows:
                    if int(r["kind_code_n"]) in (2, 3):
                        r["pos_x_m"], r["pos_z_m"] = 7500.0, 7500.0
                return rows
            segs = {s: _step_segment(s, snap_rows=frozen) for s in ("fixture", "inc1", "inc2")}
            v = _eval_records(_full_run(segs=segs), td, "frozen6")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])

    # -- Point 4: E1 validator knows the expiry the test decided ------------------
    def _e1_blocked(self, verb, **kw):
        return _bridge_record(verb=verb, peer="server", status="error", reason="lease_expired",
                              req_payload=_pack_payload(**kw), res_payload=_unpacked_payload())

    def test_f6_04a_expired_from_start_with_done_effects_is_not_clean(self):
        recs = [_preflight_done(), _step_apply_done("fixture"),
                self._e1_blocked("perf_window_start", scalars_str={"step_id": "fixture"}),
                self._e1_blocked("perf_snap", scalars_str={"step_id": "inc2"}, scalars_num={"inject_foreign_cargo_b": 1}),
                _step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                 alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1),
                _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                           census_dynamic_n=0, director_allow_damage_b=1, rows=[])]
        v = _e1_violations(_records_to_events(recs), expiry_mode="from_start")
        self.assertTrue(any("was not blocked" in x for x in v), v)

    def test_f6_04b_expired_during_window_honest_is_clean_and_movement_must_stop(self):
        rows0 = _build_snap_rows("fixture", cp_index=0, total_cps=EXPECTED_SNAP_CHECKPOINTS)

        def build(post_rows):
            return [_preflight_done(), _step_apply_done("fixture"),
                    _snap_done("fixture", rows=rows0),
                    _window_start_done("fixture", job_id="job-e1"),
                    self._e1_blocked("perf_step_apply", scalars_str={"step_id": "inc1"}),
                    self._e1_blocked("perf_snap", scalars_str={"step_id": "inc2"}, scalars_num={"inject_foreign_cargo_b": 1}),
                    _job_read_done("job-e1", state="failed", reason="lease_expired", rows=[], rows_total_n=0, pages_n=0),
                    _snap_done("fixture", rows=post_rows),
                    _step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                     alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1, director_orig_allow_damage_b=1),
                    _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                               census_dynamic_n=0, director_allow_damage_b=1, rows=[])]
        events = _records_to_events(build([dict(r) for r in rows0]))
        expiry_t = next(e["t_ms"] for e in events if e.get("ev") == "result"
                        and (e.get("result") or {}).get("reason") == "lease_expired")
        self.assertEqual(_e1_violations(events, expiry_mode="during_window", expiry_t_ms=expiry_t), [])
        moved = [dict(r) for r in rows0]
        moved[0] = dict(moved[0], pos_x_m=float(moved[0]["pos_x_m"]) + 2.0)
        events2 = _records_to_events(build(moved))
        expiry_t2 = next(e["t_ms"] for e in events2 if e.get("ev") == "result"
                         and (e.get("result") or {}).get("reason") == "lease_expired")
        v = _e1_violations(events2, expiry_mode="during_window", expiry_t_ms=expiry_t2)
        self.assertTrue(any("movement did not stop" in x for x in v), v)

    # -- Points 5-6: N12 stop ------------------------------------------------------
    def _n12_tail(self, start_t, delay, *, stop_status="done"):
        run = _records_to_events([_job_read_done("job-x", state="running", rows=[], rows_total_n=0, pages_n=0)])
        for e in run:
            e["t_ms"] = start_t + 135000.0 + delay - 1000.0 + (1.0 if e.get("ev") == "result" else 0.0)
        stop = _records_to_events([_bridge_record(
            verb="job_stop", peer="server", status=stop_status,
            reason="" if stop_status == "done" else "unknown_job",
            req_payload=_pack_payload(scalars_str={"job": "job-x"}),
            res_payload=_pack_payload(scalars_str={"job": "job-x", "state": "stopped", "reason": ""})
            if stop_status == "done" else _unpacked_payload())])
        for e in stop:
            e["t_ms"] = start_t + 135000.0 + delay + (1.0 if e.get("ev") == "result" else 0.0)
        term = _records_to_events([_job_read_done("job-x", state="stopped", rows=[], rows_total_n=0, pages_n=0)])
        for e in term:
            e["t_ms"] = start_t + 135000.0 + delay + 100.0 + (1.0 if e.get("ev") == "result" else 0.0)
        free = _records_to_events([_job_free_done("job-x")])
        for e in free:
            e["t_ms"] = start_t + 135000.0 + delay + 200.0 + (1.0 if e.get("ev") == "result" else 0.0)
        return run, stop, term, free

    def test_f6_05a_stop_after_terminal_and_timeout_stop_do_not_pass(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="stopped")
            start_t = next(e["t_ms"] for e in events if e.get("ev") == "enq" and e.get("verb") == "perf_window_start")
            _run, stop, _term, _free = self._n12_tail(start_t, 0.0)
            v = _n12_violations(part, events + stop, expect_exit=(INCONCLUSO,), expect_deadline_stop=True)
            self.assertNotEqual(v, [], v)
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="stopped")
            start_t = next(e["t_ms"] for e in events if e.get("ev") == "enq" and e.get("verb") == "perf_window_start")
            _run, stop, _term, _free = self._n12_tail(start_t, 0.0, stop_status="timeout")
            v = _n12_violations(part, events + stop, expect_exit=(INCONCLUSO,), expect_deadline_stop=True)
            self.assertTrue(any("accepted job_stop" in x for x in v), v)

    def test_f6_05b_honest_stop_order_is_clean(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="stopped")
            start_t = next(e["t_ms"] for e in events if e.get("ev") == "enq" and e.get("verb") == "perf_window_start")
            run, stop, term, free = self._n12_tail(start_t, 0.0)
            v = _n12_violations(part, events + run + stop + term + free,
                                expect_exit=(INCONCLUSO,), expect_deadline_stop=True)
            self.assertEqual(v, [], v)

    def test_f6_06a_honest_stop_at_plus_2050_with_later_read_is_clean(self):
        with tempfile.TemporaryDirectory() as td:
            part, events = _synthetic_n12_part(Path(td), state="stopped")
            start_t = next(e["t_ms"] for e in events if e.get("ev") == "enq" and e.get("verb") == "perf_window_start")
            run, stop, term, free = self._n12_tail(start_t, 2050.0)
            v = _n12_violations(part, events + run + stop + term + free,
                                expect_exit=(INCONCLUSO,), expect_deadline_stop=True)
            self.assertEqual(v, [], v)
            self.assertFalse(any("beyond the wall deadline" in x for x in v), v)

    # -- Point 7: offline verifies the source if it can ----------------------------
    def test_f6_07a_offline_with_verifiable_commit_passes_without_synthetic_stamp(self):
        import unittest.mock as _mock
        manifest = {"argv": [], "both": True, "build": "offline", "ended_utc": "2026-01-01T00:00:00Z",
                    "faults": [], "harness": {"git_dirty": False,
                                               "git_head": "1c1be075acb76e5b21d8f0b516e318e364576144",
                                               "platform": "test", "python": "3.14"},
                    "id": "S-perf", "kind": "spike",
                    "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000, "seed": 20261026, "ttl_ms": 5000},
                    "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-01-01T00:00:00Z"}
        _honest_src = ("class DSBX_QA_X_Perf : DSBX_QA_Ext\n{\n"
                       "\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
                       "\tprotected void WriteForeign(DSBX_QA_Read read) {\n"
                       "\t\tPutNum(read, \"foreign_chest_id_n\", m_ChestRag.GetID());\n"
                       "\t\tPutNum(read, \"foreign_garment_id_n\", m_GarmentRag.GetID());\n\t}\n}\n")
        with _mock.patch.object(s_perf_eval, "_adapter_stamp_at_commit", return_value="0123456789abcdef"), \
                _mock.patch.object(s_perf_eval, "_perf_source_at_commit", return_value=_honest_src):
            with tempfile.TemporaryDirectory() as td:
                part = Path(td) / "part"
                _write_part(part, _full_run(), manifest=manifest)
                v = s_perf_eval.evaluate(part)
                self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])
            with tempfile.TemporaryDirectory() as td:
                part = Path(td) / "part2"
                _write_part(part, _full_run(), manifest=dict(manifest, build="retail"))
                v2 = s_perf_eval.evaluate(part)
                self.assertEqual(v2["exit_code"], v["exit_code"], v2["reasons"][:4])

    def test_f6_07b_offline_without_any_verifiable_source_is_missing(self):
        import unittest.mock as _mock
        manifest = {"argv": [], "both": True, "build": "offline", "ended_utc": "2026-01-01T00:00:00Z",
                    "faults": [], "harness": {"git_dirty": False, "git_head": "test",
                                               "platform": "test", "python": "3.14"},
                    "id": "S-perf", "kind": "spike",
                    "params": {"hold_ms": 2000, "lease_ms": 3000, "port": 9, "retry_ms": 2000, "seed": 20261026, "ttl_ms": 5000},
                    "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-01-01T00:00:00Z"}
        with _mock.patch.object(s_perf_eval, "_adapter_stamp_at_commit", return_value=None):
            with tempfile.TemporaryDirectory() as td:
                part = Path(td) / "part"
                _write_part(part, _full_run(), manifest=manifest)
                v = s_perf_eval.evaluate(part)
                self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
                self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])

    # -- Point 8: warmup polls in place ---------------------------------------------
    def _drop_sampler_polls(self, recs, drop):
        out = []
        for r in recs:
            if r["verb"] == "job_read" and r["read"].get("status") == "done":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                if n["str"].get("state") == "running" and str(n["str"].get("job", "")).startswith("job-") \
                        and "job-act-" not in str(n["str"].get("job", "")):
                    if drop(float(n["num"].get("end_tick_ms", 0.0)), n):
                        continue
            out.append(r)
        return out

    def test_f6_08a_gap_in_warmup_polls_and_no_warmup_polls_are_missing(self):
        with tempfile.TemporaryDirectory() as td:
            # Keep many polls, but cut a 24 s hole before page 0 fills.
            recs = self._drop_sampler_polls(_full_run(), lambda tick, n: 232000.0 < tick < 256000.0)
            v = _eval_records(recs, td, "gap")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            recs = self._drop_sampler_polls(_full_run(), lambda tick, n: len(n["rows"]) == 0)
            v = _eval_records(recs, td, "nowarm")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:4])

    def test_f6_08b_shifted_rows_with_inplace_polls_still_fail(self):
        s = "fixture"
        base = STEP_TICK_BASE[s]
        real_t0 = 41000.0 + base
        rows = _build_window_rows(s, fps_mean=DEFAULT_FPS[s], fps_counter=DEFAULT_FPS[s],
                                  start_tick_ms=real_t0 - 1000.0 + 2400.0)
        core_start = real_t0 - 27600.0
        seg = _step_segment(s, rows=rows, snap_tick_shift=-2400.0,
                            ws_kwargs={"start_tick_ms": core_start},
                            read_kwargs={"start_tick_ms": core_start})
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs={s: seg}), td, "shifted6")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:4])
            self.assertIn("ahead of the core clock", _detail_all(v))

    # -- Point 9: PRF-01 without the adapter -----------------------------------------
    def _without_adapter(self, csv, patches, sig):
        out = []
        for r in _full_run():
            if r["verb"] == "perf_preflight" and r["read"].get("status") == "done":
                r = _preflight_done(loaded_addons_csv=csv, modset_sig=sig, cfg_patches_total_n=patches)
            elif r["verb"] in ("act_observe", "act_behaviour_run", "act_emote_run"):
                r = _bridge_record(verb=r["verb"], peer="server", status="rejected", reason="unknown_verb",
                                   req_payload=r["args"], res_payload=_unpacked_payload())
            elif r["verb"] == "job_read" and "job-act-" in str(r.get("args")):
                continue
            elif r["read"].get("status") == "done":
                try:
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                except Exception:
                    n = None
                if n is not None and n["str"].get("modset_sig") == CANONICAL_MODSET_SIG:
                    n["str"]["modset_sig"] = sig
                    r = dict(r)
                    r["read"] = dict(r["read"])
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                                   num_cols=list(n.get("ncol") or []),
                                                   str_cols=list(n.get("scol") or []), row_dicts=n["rows"]))
            out.append(r)
        return out

    def test_f6_09a_without_adapter_other_modset_differences_fail_prf01(self):
        reduced = [t for t in CANONICAL_ADDONS_CSV.split(",") if t != "DayZSandbox_QA_Expansion"]
        swapped = list(reduced)
        swapped[0], swapped[1] = swapped[1], swapped[0]
        cases = [
            (",".join(reduced + ["DayZExpansion_HeavyQA"]), CANONICAL_PATCHES_N),
            (",".join(t for t in reduced if t != "DayZExpansion_AI_Scripts"), CANONICAL_PATCHES_N - 2),
            (",".join(swapped), CANONICAL_PATCHES_N - 1),
        ]
        for csv, patches in cases:
            sig = f"world={CANONICAL_WORLD};addons_n={len(csv.split(','))};patches_n={patches}"
            with self.subTest(csv=csv), tempfile.TemporaryDirectory() as td:
                v = _eval_records(self._without_adapter(csv, patches, sig), td, "w")
                self.assertEqual(_chk(v, "PRF-01"), "fail", v["reasons"][:4])

    def test_f6_09b_without_adapter_exact_minus_one_is_inconcluso(self):
        addons = [t for t in CANONICAL_ADDONS_CSV.split(",") if t != "DayZSandbox_QA_Expansion"]
        csv = ",".join(addons)
        sig = f"world={CANONICAL_WORLD};addons_n={len(addons)};patches_n={CANONICAL_PATCHES_N - 1}"
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._without_adapter(csv, CANONICAL_PATCHES_N - 1, sig), td, "w0")
            self.assertNotEqual(_chk(v, "PRF-01"), "fail", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])

    # -- Point 10: cheap --------------------------------------------------------------
    def test_f6_10a_pack_payload_does_not_infer_columns(self):
        with self.assertRaises(Exception):
            _pack_payload(num_cols=["x_m"], row_dicts=[{"x_m": 1.0, "actor_id": "a0", "real_class": "eAI_SurvivorM_Mirek"}])
        with self.assertRaises(Exception):
            _pack_payload(num_cols=["x_m"], str_cols=["actor_id"],
                          row_dicts=[{"x_m": 1.0, "actor_id": "a0", "real_clas": "eAI_SurvivorM_Mirek"}])
        ok = _pack_payload(num_cols=["x_m"], str_cols=["actor_id", "real_class"],
                           row_dicts=[{"x_m": 1.0, "actor_id": "a0", "real_class": "eAI_SurvivorM_Mirek"}])
        self.assertEqual(wire.unpack_payload(ok)["rows"][0]["actor_id"], "a0")

    def test_f6_10b_role_by_ordinal_swapped_roles_fail(self):
        with tempfile.TemporaryDirectory() as td:
            def swapped(cp):
                rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                actors = [r for r in rows if int(r["kind_code_n"]) == 4]
                if len(actors) >= 2:
                    actors[0]["role_code_n"], actors[1]["role_code_n"] = 2, 1
                    # coherent with the swap: first sits and claps, second patrols
                    ax0, _y0, az0 = s_perf_eval.spawn_pos_actor(0)
                    actors[0]["pos_x_m"], actors[0]["pos_z_m"] = ax0, az0
                    actors[0]["emote_playing_b"], actors[0]["emote_cb_id_n"], actors[0]["emote_cb_state_n"] = 1, 1101, 1
                return rows
            segs = {s: _step_segment(s, snap_rows=swapped) for s in ("fixture", "inc1", "inc2")}
            v = _eval_records(_full_run(segs=segs), td, "roleswap")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("role_code_n", _detail_all(v))


class TestFinal7Regressions(unittest.TestCase):
    """R7: the rule, not the case (Sol conf7, points 1-6 + b09 label)."""

    def setUp(self):
        self.maxDiff = None

    _HDR7 = "class DSBX_QA_X_Perf : DSBX_QA_Ext\n{\n"

    def _scan7(self, body):
        return s_perf_eval.scan_perf_enforcescript_source(self._HDR7 + body + "}\n")

    # -- Point 1: scanner pairs by receiver and method -------------------------
    def test_f7_01a_two_receivers_interleaved_are_honest(self):
        src = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
               "\tprotected void WriteForeign(DSBX_QA_Read cargo, DSBX_QA_Read census) {\n"
               "\t\tcargo.nk.Insert(\"foreign_chest_id_n\");\n"
               "\t\tcensus.nk.Insert(\"metric_n\");\n"
               "\t\tcensus.nv.Insert(35);\n"
               "\t\tcargo.nv.Insert(chestItem.GetID());\n"
               "\t\tcensus.nk.Insert(\"foreign_garment_id_n\");\n"
               "\t\tcensus.nv.Insert(m_GarmentRag.GetID());\n\t}\n")
        self.assertEqual(self._scan7(src), [])
        # Dishonest control: the identity value on the cargo receiver is a literal.
        bad = src.replace("cargo.nv.Insert(chestItem.GetID());", "cargo.nv.Insert(4101);")
        self.assertTrue(self._scan7(bad))

    def test_f7_01b_keys_first_then_values_per_receiver_are_honest(self):
        src = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
               "\tprotected void WriteForeign(DSBX_QA_Read first, DSBX_QA_Read second) {\n"
               "\t\tfirst.nk.Insert(\"foreign_chest_id_n\");\n"
               "\t\tsecond.nk.Insert(\"metric_n\");\n"
               "\t\tsecond.nk.Insert(\"foreign_garment_id_n\");\n"
               "\t\tsecond.nv.Insert(35);\n"
               "\t\tsecond.nv.Insert(m_GarmentRag.GetID());\n"
               "\t\tfirst.nv.Insert(m_ChestRag.GetID());\n\t}\n")
        self.assertEqual(self._scan7(src), [])
        bad = src.replace("first.nv.Insert(m_ChestRag.GetID());", "first.nv.Insert(4101);")
        self.assertTrue(self._scan7(bad))

    # -- Point 2: E1 cut on the peer clock --------------------------------------
    def _f7_e1_events(self, post_specs):
        cut = 60000.0
        base_rows = _build_snap_rows("fixture", cp_index=0, total_cps=EXPECTED_SNAP_CHECKPOINTS)

        def rows_moved(dx):
            out = [dict(r) for r in base_rows]
            out[0] = dict(out[0], pos_x_m=float(out[0]["pos_x_m"]) + dx)
            return out

        def blocked(verb, **kw):
            return _bridge_record(verb=verb, peer="server", status="error", reason="lease_expired",
                                  req_payload=_pack_payload(**kw), res_payload=_unpacked_payload(),
                                  tick_hint=cut - 2.0)

        recs = [_preflight_done(), _step_apply_done("fixture"),
                _snap_done("fixture", tick_ms=cut - 500.0, rows=rows_moved(0.0)),
                _window_start_done("fixture", job_id="job-f7e1"),
                blocked("perf_step_apply", scalars_str={"step_id": "inc1"}),
                blocked("perf_snap", scalars_str={"step_id": "inc2"}, scalars_num={"inject_foreign_cargo_b": 1}),
                _job_read_done("job-f7e1", state="failed", reason="lease_expired", rows=[], rows_total_n=0,
                               pages_n=0, end_tick_ms=cut + 300.0, onjobend_tick_ms=cut + 400.0,
                               released_tick_ms=cut + 500.0)]
        for tick, dx in post_specs:
            recs.append(_snap_done("fixture", tick_ms=tick, rows=rows_moved(dx)))
        recs += [_step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                  alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1,
                                  director_orig_allow_damage_b=1),
                 _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                            census_dynamic_n=0, director_allow_damage_b=1, rows=[])]
        events = _records_to_events(recs)
        expiry_t = next(e["t_ms"] for e in events if e.get("ev") == "result"
                        and (e.get("result") or {}).get("reason") == "lease_expired")
        return events, expiry_t

    def test_f7_02a_advance_before_the_cut_with_two_fixed_photos_is_clean(self):
        events, expiry_t = self._f7_e1_events([(61000.0, 0.24), (62000.0, 0.24)])
        self.assertEqual(_e1_violations(events, expiry_mode="during_window", expiry_t_ms=expiry_t), [])
        # Control: the second post-cut photo moves again -- not stopped.
        events2, expiry_t2 = self._f7_e1_events([(61000.0, 0.24), (62000.0, 0.60)])
        v = _e1_violations(events2, expiry_mode="during_window", expiry_t_ms=expiry_t2)
        self.assertTrue(any("movement did not stop" in x for x in v), v)

    def test_f7_02b_no_post_cut_photo_proves_nothing_and_baseline_match_is_clean(self):
        events, expiry_t = self._f7_e1_events([])
        v = _e1_violations(events, expiry_mode="during_window", expiry_t_ms=expiry_t)
        self.assertTrue(any("movement stop not proven" in x for x in v), v)
        events2, expiry_t2 = self._f7_e1_events([(61000.0, 0.0)])
        self.assertEqual(_e1_violations(events2, expiry_mode="during_window", expiry_t_ms=expiry_t2), [])

    # -- Point 3: PRF-03 emission cadence on the harness clock -------------------
    def _f7_polls_variant(self, *, delay_first=False, delay_full=False, emission_gap=False):
        recs = _full_run()
        polls = []
        for r in recs:
            if r["verb"] != "job_read" or r["read"].get("status") != "done":
                continue
            n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
            if n["str"].get("job") == "job-fixture" and n["str"].get("state") == "running":
                polls.append((float(n["num"].get("end_tick_ms", 0.0)), r, n))
        polls.sort(key=lambda t: t[0])
        full_k = next(k for k, (_t, _r, n) in enumerate(polls) if len(n["rows"]) >= 20)
        for k, (pt, r, _n) in enumerate(polls):
            issued = pt + H_OFFSET_MS
            if emission_gap and k >= 10:
                issued += 23000.0
            r.update(issued_ms=issued, ack_ms=issued + 1.0, read_ms=issued + 2.0, t_explicit=True)
            if delay_first and k == 0:
                r["tick_hint"] = pt + 2600.0
            if delay_full and k == full_k:
                r["tick_hint"] = pt + 600.0
        return recs

    def test_f7_03a_first_delivery_delayed_600ms_is_pass(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._f7_polls_variant(delay_first=True), td, "delayfirst")
            self.assertEqual(_chk(v, "PRF-03"), "pass", v["reasons"][:4])
            self.assertNotIn("start_tick_ms missing", _detail_all(v))
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._f7_polls_variant(emission_gap=True), td, "gap23")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_f7_03b_first_full_page_delivery_delayed_600ms_is_pass(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._f7_polls_variant(delay_full=True), td, "delayfull")
            self.assertEqual(_chk(v, "PRF-03"), "pass", v["reasons"][:4])
            self.assertEqual(v["exit_code"], PASA, v["reasons"][:4])

    # -- Point 4: reduced profile, coherent to the base window -------------------
    def _f7_reduced_sig(self):
        addons = [t for t in CANONICAL_ADDONS_CSV.split(",") if t != "DayZSandbox_QA_Expansion"]
        return addons, f"world={CANONICAL_WORLD};addons_n={len(addons)};patches_n={CANONICAL_PATCHES_N - 1}"

    def _f7_set_window_req_sig(self, recs, step, sig):
        for r in recs:
            if r["verb"] == "perf_window_start" and r["read"].get("status") == "done":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                if n["str"].get("step_id") == step:
                    req = wire.unpack_payload(r["args"])
                    req["str"]["expected_modset_sig"] = sig
                    packed = _pack_payload(scalars_str=req["str"], scalars_num=req["num"])
                    r["args"] = packed
                    r["payload_req"] = packed
                    return r
        raise AssertionError(f"no window_start for {step}")

    def test_f7_04a_base_window_asking_the_reduced_sig_is_not_n1b(self):
        f6 = TestFinal6Regressions("test_f6_09b_without_adapter_exact_minus_one_is_inconcluso")
        addons, sig = self._f7_reduced_sig()
        csv = ",".join(addons)
        for ask in (sig, CANONICAL_MODSET_SIG):
            with self.subTest(ask=ask), tempfile.TemporaryDirectory() as td:
                recs = f6._without_adapter(csv, CANONICAL_PATCHES_N - 1, sig)
                self._f7_set_window_req_sig(recs, "base", ask)
                v = _eval_records(recs, td, "redbase")
                self.assertNotEqual(_chk(v, "PRF-01"), "fail", v["reasons"][:4])
                self.assertNotEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
                self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])

    def test_f7_04b_rejected_preflight_then_reduced_snap_is_not_fail(self):
        _addons, sig = self._f7_reduced_sig()
        with tempfile.TemporaryDirectory() as td:
            recs = [_preflight_rejected(reason="modset_mismatch"),
                    _snap_done("base", modset_sig=sig, rows=[])]
            v = _eval_records(recs, td, "redsnap")
            self.assertNotEqual(_chk(v, "PRF-01"), "fail", v["reasons"][:4])
            self.assertNotEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
        # Control: a window accepted with a THIRD sig in a canonical run fails PRF-06.
        with tempfile.TemporaryDirectory() as td:
            recs = _full_run()
            i = next(i for i, r in enumerate(recs) if r["verb"] == "perf_window_start"
                     and r["read"]["status"] == "rejected")
            recs[i] = _window_start_done("inc2", job_id="job-n1b7", req_expected_modset_sig="another-sig")
            v = _eval_records(recs, td, "thirdsig")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])

    # -- Point 5 (+ b09 label): cadence loss is missing, labelled as cadence -----
    def test_f7_05a_recovered_delay_is_missing_not_fail(self):
        offs = [0.0, 7800.0, 10000.0, 15000.0, 20000.0, 25000.0, 30000.0,
                35000.0, 40000.0, 45000.0, 50000.0, 55000.0, 60000.0]
        segs = {s: _step_segment(s, snap_ticks=offs) for s in ("fixture", "inc1", "inc2")}
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs=segs), td, "recdelay")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
            self.assertIn("cadence", _chk_detail(v, "PRF-02"))
        # Control: creatures frozen in all snapshots, in cadence, still fail.
        with tempfile.TemporaryDirectory() as td:
            def frozen(cp):
                rows = _build_snap_rows("fixture", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
                for r in rows:
                    if int(r["kind_code_n"]) in (2, 3):
                        r["pos_x_m"], r["pos_z_m"] = 7500.0, 7500.0
                return rows
            segs2 = {s: _step_segment(s, snap_rows=frozen) for s in ("fixture", "inc1", "inc2")}
            v = _eval_records(_full_run(segs=segs2), td, "frozen7")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])

    def test_f7_05b_b09_style_cadence_gap_is_labelled_cadence_not_emote(self):
        offs = [0.0, 6200.0, 10000.0, 15000.0, 20000.0, 25000.0, 30000.0,
                35000.0, 40000.0, 45000.0, 50000.0, 55000.0, 60000.0]
        segs = {s: _step_segment(s, snap_ticks=offs) for s in ("fixture", "inc1", "inc2")}
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_full_run(segs=segs), td, "b09style")
            self.assertEqual(_chk(v, "PRF-02"), "missing", v["reasons"][:4])
            detail = _chk_detail(v, "PRF-02")
            self.assertIn("cadence", detail)
            self.assertNotIn("emote completions ambiguous", detail)

    # -- Point 6: a chain of finite gestures accredits its actor -------------------
    def _f7_chain_segment(self, *, n_jobs, period, duration, truncated=False):
        seg = _step_segment("fixture")
        rows = _build_window_rows("fixture", start_tick_ms=40000.0 + STEP_TICK_BASE["fixture"])
        t0 = float(rows[0]["tick_ms"])
        out = []
        chain = []
        count = 3 if truncated else n_jobs
        for k in range(count):
            start = t0 - 1000.0 + k * period
            job = f"job-f7chain-{k}"
            chain.append(_bridge_record(
                verb="act_emote_run", peer="server", status="done", reason="",
                req_payload=_pack_payload(scalars_str={"actor_id": "a1", "emote_key": "clap", "test_case": "normal"}),
                res_payload=_pack_payload(scalars_str={"actor_id": "a1", "job": job, "state": "running",
                                                       "resource": "actor:a1"},
                                          scalars_num={"world_actors_n": 2}),
                tick_hint=start))
            chain.append(_job_read_done(job, state="done", rows=[], rows_total_n=0, pages_n=0,
                                        end_tick_ms=start + duration, onjobend_tick_ms=start + duration + 100.0,
                                        released_tick_ms=start + duration + 200.0, resource="actor:a1"))
            chain.append(_job_free_done(job))
        inserted = False
        for r in seg:
            if r["verb"] == "act_emote_run":
                continue
            if r["verb"] == "job_read":
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                if n["str"].get("job") == "job-act-fixture-a1":
                    continue
            out.append(r)
            if not inserted and r["verb"] == "perf_window_start":
                out.extend(chain)
                inserted = True
        return out

    def test_f7_06a_chain_of_21_finite_claps_accredits_the_emote_actor(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + self._f7_chain_segment(n_jobs=21, period=3000.0, duration=2900.0), td, "chain21")
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + self._f7_chain_segment(n_jobs=21, period=3000.0, duration=2900.0, truncated=True), td, "chaintrunc")
            self.assertNotEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])

    def test_f7_06b_chain_of_longer_finite_claps_accredits_the_emote_actor(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + self._f7_chain_segment(n_jobs=7, period=9500.0, duration=9000.0), td, "chain7")
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])


class TestFinal8Regressions(unittest.TestCase):
    """R8: measured fixture and short sig, receiver aliases, E1 end_tick cut,
    PRF-03 enqueued cadence, N1b against the active sig, continuous clap gaps,
    and the measured FPS / identity locks."""

    def setUp(self):
        self.maxDiff = None

    _HDR8 = "class DSBX_QA_X_Perf : DSBX_QA_Ext\n{\n"
    _SONDA_SIG = "world=chernarusplus;addons_n=53;patches_n=320"

    def _scan8(self, body):
        return s_perf_eval.scan_perf_enforcescript_source(self._HDR8 + body + "}\n")

    def _r8_reduced(self):
        addons = [t for t in CANONICAL_ADDONS_CSV.split(",") if t != "DayZSandbox_QA_Expansion"]
        return ",".join(addons), f"world={CANONICAL_WORLD};addons_n={len(addons)};patches_n={CANONICAL_PATCHES_N - 1}"

    # -- Point 1: scanner resolves local receiver aliases ----------------------
    def test_r8_01a_alias_payload_mixed_with_res_read_is_honest(self):
        src = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
               "\tprotected void WriteForeign(DSBX_QA_Result res) {\n"
               "\t\tint lo; int hi; int lo2; int hi2;\n"
               "\t\tm_ChestRag.GetNetworkID(lo, hi);\n"
               "\t\tm_GarmentRag.GetNetworkID(lo2, hi2);\n"
               "\t\tDSBX_QA_Read payload = res.read;\n"
               "\t\tpayload.nk.Insert(\"foreign_chest_id_n\");\n"
               "\t\tres.read.nv.Insert(lo);\n"
               "\t\tpayload.nk.Insert(\"foreign_garment_id_n\");\n"
               "\t\tres.read.nv.Insert(lo2);\n\t}\n")
        self.assertEqual(self._scan8(src), [])
        bad = src.replace("res.read.nv.Insert(lo);", "res.read.nv.Insert(4101);")
        self.assertTrue(self._scan8(bad))

    def test_r8_01b_alias_reversed_and_alias_of_res_are_honest(self):
        src = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
               "\tprotected void WriteChest(DSBX_QA_Result res) {\n"
               "\t\tint lo; int hi;\n"
               "\t\tm_ChestRag.GetNetworkID(lo, hi);\n"
               "\t\tDSBX_QA_Read payload = res.read;\n"
               "\t\tres.read.nk.Insert(\"foreign_chest_id_n\");\n"
               "\t\tpayload.nv.Insert(lo);\n\t}\n"
               "\tprotected void WriteGarment(DSBX_QA_Result res) {\n"
               "\t\tint lo; int hi;\n"
               "\t\tm_GarmentRag.GetNetworkID(lo, hi);\n"
               "\t\tDSBX_QA_Result r = res;\n"
               "\t\tres.read.nk.Insert(\"foreign_garment_id_n\");\n"
               "\t\tr.read.nv.Insert(lo);\n\t}\n")
        self.assertEqual(self._scan8(src), [])
        bad = src.replace("payload.nv.Insert(lo);", "payload.nv.Insert(4101);")
        self.assertTrue(self._scan8(bad))
        # Control: two genuinely distinct receivers stay separate; a value
        # written on the other receiver does not pair with this key.
        sep = ("\tprotected EntityAI m_ChestRag;\n\tprotected EntityAI m_GarmentRag;\n"
               "\tprotected void WriteSep(DSBX_QA_Read cargo, DSBX_QA_Read census) {\n"
               "\t\tint lo; int hi; int lo2; int hi2;\n"
               "\t\tm_ChestRag.GetNetworkID(lo, hi);\n"
               "\t\tm_GarmentRag.GetNetworkID(lo2, hi2);\n"
               "\t\tcargo.nk.Insert(\"foreign_chest_id_n\");\n"
               "\t\tcensus.nv.Insert(lo);\n"
               "\t\tcensus.nk.Insert(\"foreign_garment_id_n\");\n"
               "\t\tcensus.nv.Insert(lo2);\n\t}\n")
        self.assertTrue(self._scan8(sep))

    def test_r8_01c_alias_recycled_initial_id_is_caught(self):
        src = ("\tprotected EntityAI m_ChestRag;\n"
               "\tprotected void WriteForeign(DSBX_QA_Result res) {\n"
               "\t\tint lo; int hi; int initialChestId;\n"
               "\t\tm_ChestRag.GetNetworkID(lo, hi);\n"
               "\t\tinitialChestId = lo;\n"
               "\t\tres.read.nk.Insert(\"foreign_chest_id_n\");\n"
               "\t\tres.read.nv.Insert(lo);\n"
               "\t\tDSBX_QA_Read payload = res.read;\n"
               "\t\tpayload.nk.Insert(\"foreign_chest_id_n\");\n"
               "\t\tres.read.nv.Insert(initialChestId + 0);\n"
               "\t\tres.read.nk.Insert(\"foreign_garment_id_n\");\n"
               "\t\tres.read.nv.Insert(lo);\n\t}\n")
        self.assertTrue(self._scan8(src))

    # -- Point 2: E1 cut on the sampler end_tick_ms ----------------------------
    def _r8_e1_events(self, post_specs):
        base_rows = _build_snap_rows("fixture", cp_index=0, total_cps=EXPECTED_SNAP_CHECKPOINTS)

        def rows_moved(dx):
            out = [dict(r) for r in base_rows]
            out[0] = dict(out[0], pos_x_m=float(out[0]["pos_x_m"]) + dx)
            return out

        def blocked(verb, **kw):
            return _bridge_record(verb=verb, peer="server", status="error", reason="lease_expired",
                                  req_payload=_pack_payload(**kw), res_payload=_unpacked_payload())

        recs = [_preflight_done(), _step_apply_done("fixture"),
                _snap_done("fixture", tick_ms=59700.0, rows=rows_moved(0.0)),
                _window_start_done("fixture", job_id="job-r8e1")]
        for tick, dx in post_specs:
            recs.append(_snap_done("fixture", tick_ms=tick, rows=rows_moved(dx)))
        recs += [_job_read_done("job-r8e1", state="failed", reason="lease_expired", rows=[], rows_total_n=0,
                                pages_n=0, end_tick_ms=60001.0, onjobend_tick_ms=60101.0,
                                released_tick_ms=60600.0),
                 blocked("perf_step_apply", scalars_str={"step_id": "inc1"}),
                 blocked("perf_snap", scalars_str={"step_id": "inc2"}, scalars_num={"inject_foreign_cargo_b": 1}),
                 _step_apply_done("cleanup", cleanup_status="clean", requested_counts=dict(ZERO_COUNTS),
                                  alive_counts=dict(ZERO_ALIVE), director_allow_damage_b=1,
                                  director_orig_allow_damage_b=1),
                 _snap_done("fixture", counts={"roots_alive_n": 0, "children_alive_n": 0, "entities_alive_n": 0},
                            census_dynamic_n=0, director_allow_damage_b=1, rows=[])]
        events = _records_to_events(recs)
        expiry_t = next(e["t_ms"] for e in events if e.get("ev") == "result"
                        and (e.get("result") or {}).get("reason") == "lease_expired")
        return events, expiry_t

    def test_r8e_02a_sampler_end_tick_cut_without_mode_is_clean(self):
        events, _expiry_t = self._r8_e1_events([(60200.0, 0.24), (60400.0, 0.24)])
        self.assertEqual(_e1_violations(events), [])
        events2, _t2 = self._r8_e1_events([(60200.0, 0.24), (60400.0, 0.48)])
        v = _e1_violations(events2)
        self.assertTrue(any("movement did not stop" in x for x in v), v)
        events3, _t3 = self._r8_e1_events([])
        v3 = _e1_violations(events3)
        self.assertTrue(any("movement stop not proven" in x for x in v3), v3)

    def test_r8e_02b_sampler_end_tick_cut_during_window_is_clean(self):
        events, expiry_t = self._r8_e1_events([(60200.0, 0.24), (60400.0, 0.24)])
        self.assertEqual(_e1_violations(events, expiry_mode="during_window", expiry_t_ms=expiry_t), [])
        events2, expiry_t2 = self._r8_e1_events([(60200.0, 0.24), (60400.0, 0.48)])
        v = _e1_violations(events2, expiry_mode="during_window", expiry_t_ms=expiry_t2)
        self.assertTrue(any("movement did not stop" in x for x in v), v)
        events3, expiry_t3 = self._r8_e1_events([])
        v3 = _e1_violations(events3, expiry_mode="during_window", expiry_t_ms=expiry_t3)
        self.assertTrue(any("movement stop not proven" in x for x in v3), v3)


    # -- Point 3: PRF-03 cadence judged only by the enqueued polls -------------
    def _r8_poll_run(self, *, core_mode="delay_first", issued_mode="cadence"):
        recs = _full_run()
        polls = []
        for r in recs:
            if r["verb"] != "job_read" or r["read"].get("status") != "done":
                continue
            n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
            if n["str"].get("job") == "job-fixture" and n["str"].get("state") == "running":
                polls.append((float(n["num"].get("end_tick_ms", 0.0)), r))
        polls.sort(key=lambda t: t[0])
        pts = [pt for pt, _r in polls]
        for k, (pt, r) in enumerate(polls):
            step_ms = 4000.0 if issued_mode == "half" else 2000.0
            issued = pts[0] + H_OFFSET_MS + k * step_ms
            if issued_mode == "gap23" and k >= 10:
                issued += 23000.0
            if issued_mode == "late_one" and k >= 3:
                issued += 1100.0
            r.update(issued_ms=issued, ack_ms=issued + 1.0, read_ms=issued + 2.0, t_explicit=True)
            if core_mode == "delay_first":
                if k == 0:
                    r["tick_hint"] = pt + 1100.0
                elif k == 2:
                    r["tick_hint"] = pts[1] + 900.0
            elif core_mode == "interleaved":
                r["tick_hint"] = pt + 200.0 + float((k * 37) % 150)
                if k == 5:
                    r["tick_hint"] = pts[4] + 300.0
        return recs

    def test_r8_03a_first_delivery_delayed_1100ms_is_pass(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._r8_poll_run(), td, "r8delay")
            self.assertEqual(_chk(v, "PRF-03"), "pass", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._r8_poll_run(issued_mode="gap23"), td, "r8gap23")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:4])
            self.assertNotEqual(v["exit_code"], PASA, v["reasons"][:4])

    def test_r8_03b_interleaved_polls_same_server_slot_is_pass(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._r8_poll_run(core_mode="interleaved"), td, "r8inter")
            self.assertEqual(_chk(v, "PRF-03"), "pass", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._r8_poll_run(core_mode="interleaved", issued_mode="half"), td, "r8half")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._r8_poll_run(core_mode="interleaved", issued_mode="late_one"), td, "r8late")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:4])

    # -- Point 4: every N1b stimulus against the active sig ----------------------
    def _r8_set_rejected_sig(self, recs, verb, sig, *, reason="modset_mismatch"):
        for r in recs:
            if r["verb"] == verb and r["read"].get("status") == "rejected" and r["read"].get("reason") == reason:
                req = wire.unpack_payload(r["args"])
                if verb == "perf_preflight" and req["str"].get("expected_modset_sig") == CANONICAL_MODSET_SIG:
                    continue  # the N4 area_not_clear stimulus keeps its own form
                req["str"]["expected_modset_sig"] = sig
                packed = _pack_payload(scalars_str=req["str"], scalars_num=req["num"])
                r["args"] = packed
                r["payload_req"] = packed
                return r
        raise AssertionError(f"no rejected {verb} with {reason}")

    def _r8_reduced_run(self, *, window_sig, preflight_sig):
        f6 = TestFinal6Regressions("test_f6_09b_without_adapter_exact_minus_one_is_inconcluso")
        csv, sig = self._r8_reduced()
        recs = f6._without_adapter(csv, CANONICAL_PATCHES_N - 1, sig)
        self._r8_set_rejected_sig(recs, "perf_window_start", window_sig)
        self._r8_set_rejected_sig(recs, "perf_preflight", preflight_sig)
        return recs

    def test_r8_04a_canonical_preflight_stimulus_on_reduced_profile_is_valid(self):
        recs = self._r8_reduced_run(window_sig=self._SONDA_SIG, preflight_sig=CANONICAL_MODSET_SIG)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "r8n1b")
            self.assertNotEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
        # Control: with the canonical profile active, a preflight asking the
        # canonical sig and answered modset_mismatch is not a stimulus.
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done(),
                               _preflight_rejected(reason="modset_mismatch", req_expected_modset_sig=CANONICAL_MODSET_SIG),
                               _window_start_rejected("inc2", req_expected_modset_sig="wrong")], td, "r8n1bctl")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])

    def test_r8_04b_canonical_window_stimulus_on_reduced_profile_is_valid(self):
        recs = self._r8_reduced_run(window_sig=CANONICAL_MODSET_SIG, preflight_sig=self._SONDA_SIG)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "r8n1bb")
            self.assertNotEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
        # Control: with the reduced profile active, a rejection asking the
        # reduced (active) sig is a violation, not a stimulus.
        _csv, sig = self._r8_reduced()
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done(loaded_addons_csv=_csv, modset_sig=sig,
                                               cfg_patches_total_n=CANONICAL_PATCHES_N - 1),
                               _preflight_rejected(reason="modset_mismatch", req_expected_modset_sig=sig)], td, "r8n1bctl2")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])


    # -- Point 5: measured fixture and short sig --------------------------------
    def test_r8_05a_build_without_adapter_short_sig_is_inconcluso(self):
        f6 = TestFinal6Regressions("test_f6_09b_without_adapter_exact_minus_one_is_inconcluso")
        csv, sig = self._r8_reduced()
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(f6._without_adapter(csv, CANONICAL_PATCHES_N - 1, sig), td, "r8nos3")
            self.assertNotEqual(_chk(v, "PRF-01"), "fail", v["reasons"][:4])
            self.assertEqual(v["exit_code"], INCONCLUSO, v["reasons"][:4])
        motor = ["access", "DayZExpansion_AI_Preload", "DayZExpansion_Animations_Preload",
                 "DayZExpansion_Core_Preload", "DayZExpansion_ModStorage_Preload", "DF_GUI", "DF_Scripts",
                 "DayZExpansion_AI_GUI", "DayZExpansion_AI_Particles", "DayZExpansion_Core_GUI",
                 "DayZExpansion_Core_Objects_Bases", "DayZExpansion_Objects_Gear_Breifcase",
                 "DayZExpansion_Core_Objects_CircuitBoard", "DayZExpansion_Core_Objects_Currencies",
                 "DayZExpansion_Core_NavmeshCarvers", "DayZExpansion_Objects_TemporaryOwnedContainer",
                 "DayZExpansion_DefineTest", "DayZExpansion_LanguageCore_AI", "DayZExpansion_LanguageCore_Core",
                 "DayZExpansion_Objects_Gear_Spraycans", "DayZExpansion_Particles",
                 "DayZExpansion_Sounds_Items_Spraycan", "DayZExpansion_Sounds_UI", "DayZExpansion_VanillaFixes_GUI",
                 "DayZSandbox_QA", "Animal_Canis_Familiaris_Dobermann_ColorBase",
                 "Animal_Canis_Familiaris_German_Shepherd_ColorBase", "RPC_Scripts", "JM_CF_Defines",
                 "JM_CF_GUI", "JM_CF_Scripts", "DayZExpansion_AI_Animations", "DayZExpansion_AI_Gear",
                 "DayZExpansion_Animations_AI", "DayZExpansion_Animations_Player", "DayZExpansion_Dta_Animations",
                 "DayZExpansion_Dta_Game", "DayZExpansion_ModStorage_Scripts", "DayZExpansion_Sounds_AI",
                 "DayZExpansion_Core_Scripts", "DayZExpansion_Core", "DayZExpansion_Dta_Core",
                 "DayZExpansion_NotificationScheduler_Scripts", "DayZExpansion_Structures_Industrial_Misc",
                 "DayZExpansion_Structures_Industrial_Power", "DayZExpansion_Structures_Residential_Misc",
                 "DayZExpansion_VanillaFixes_Scripts", "DayZExpansion_VanillaFixes_Sounds",
                 "DayZExpansion_AI_Scripts", "DayZExpansion_Objects_Structures_Debug",
                 "DayZExpansion_VanillaFixes_Animals", "DayZSandbox_QA_Expansion"]
        self.assertEqual(sorted(motor), CANONICAL_ADDONS_CSV.split(","))
        cases = [
            (",".join(motor), CANONICAL_PATCHES_N, CANONICAL_MODSET_SIG),
            (CANONICAL_ADDONS_CSV + ",DayZExpansion_HeavyQA", CANONICAL_PATCHES_N + 1, self._SONDA_SIG),
            (",".join(t for t in CANONICAL_ADDONS_CSV.split(",") if t != "DayZExpansion_AI_Scripts"),
             CANONICAL_PATCHES_N - 1, sig),
            (CANONICAL_ADDONS_CSV + ",DSBX_Sonda_Combinada", CANONICAL_PATCHES_N + 1, self._SONDA_SIG),
        ]
        for csv_c, patches_c, sig_c in cases:
            with self.subTest(csv=csv_c[:40]), tempfile.TemporaryDirectory() as td:
                v = _eval_records([_preflight_done(loaded_addons_csv=csv_c, modset_sig=sig_c,
                                                   cfg_patches_total_n=patches_c)], td, "r8ctl5")
                self.assertEqual(_chk(v, "PRF-01"), "fail", v["reasons"][:4])

    def test_r8_05b_discovery_then_only_reduced_short_results_is_not_fail(self):
        _csv, sig = self._r8_reduced()
        with tempfile.TemporaryDirectory() as td:
            recs = [_preflight_rejected(reason="modset_mismatch"),
                    _snap_done("base", modset_sig=sig, rows=[])]
            v = _eval_records(recs, td, "r8redsnap")
            self.assertNotEqual(_chk(v, "PRF-01"), "fail", v["reasons"][:4])
            self.assertNotEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])

    def test_r8m_05_measured_fixture_lock_and_wire_fit(self):
        with FIXTURE_PATH.open("r", encoding="utf-8") as f:
            fixture = json.load(f)
        addons = fixture["loaded_addons"]
        self.assertEqual(len(addons), 52)
        self.assertEqual(addons, sorted(addons))
        self.assertEqual(fixture["loaded_addons_csv"], ",".join(addons))
        self.assertEqual(hashlib.sha256(fixture["loaded_addons_csv"].encode("utf-8")).hexdigest(),
                         "bdf4cc69532b64b5e1a77657e33628ffce2e1e338cf4b7cc524e40b2ee8e9faf")
        self.assertEqual(fixture["patches_n"], 319)
        self.assertEqual(fixture["modset_sig"], "world=chernarusplus;addons_n=52;patches_n=319")
        self.assertEqual(fixture["required_patches"],
                         ["DZ_Data", "DZ_Characters", "DayZExpansion_AI_Scripts",
                          "DayZExpansion_Core_Scripts", "DayZSandbox_QA", "DayZSandbox_QA_Expansion"])
        self.assertNotIn("DayZExpansion_AI", fixture["required_patches"])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()], td, "r8lock")
            self.assertEqual(_chk(v, "PRF-01"), "pass", v["reasons"][:4])
        rec = _preflight_done()
        result = {"op_id": rec["op_id"], "status": "done", "reason": "", "read": rec["read"]}
        self.assertLessEqual(len(wire.result_wire_bytes(result)), wire.WIRE_CAP)
        self.assertLessEqual(len(CANONICAL_MODSET_SIG), wire.MAX_ARG_STR_CHARS)

    # -- Point 6: continuous clap gaps -------------------------------------------
    def _r8_rows_with_gaps(self, step, gaps):
        rows = _build_window_rows(step)
        for seq, active in gaps.items():
            rows[seq]["emote_active_actors_n"] = active
            rows[seq]["emote_cb_cmd1101_actors_n"] = active
        return rows

    def test_r8_06a_one_gesture_actor_gaps_every_13s_pass_prf02(self):
        rows = self._r8_rows_with_gaps("fixture", {16: 0, 29: 0, 42: 0, 55: 0})
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", rows=rows), td, "r8clap1")
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
        rows2 = self._r8_rows_with_gaps("fixture", {10: 0, 11: 0})
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("fixture", rows=rows2), td, "r8clap1c")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("emote callback 1101 inactive", _chk_detail(v, "PRF-02"))

    def test_r8_06b_two_gesture_actors_split_gaps_and_gap_photo_pass_prf02(self):
        rows = self._r8_rows_with_gaps("inc2", {20: 1, 21: 1})

        def gap_photo(cp):
            out = _build_snap_rows("inc2", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            if cp == 4:
                for r in out:
                    if int(r["kind_code_n"]) == 4 and int(r["role_code_n"]) == 2:
                        r.update(emote_playing_b=0, emote_cb_id_n=0, emote_cb_state_n=0)
            return out

        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("inc2", rows=rows, snap_rows=gap_photo), td, "r8clap2")
            self.assertEqual(_chk(v, "PRF-02"), "pass", v["reasons"][:4])
        rows2 = self._r8_rows_with_gaps("inc2", {30: 0, 31: 1})
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("inc2", rows=rows2), td, "r8clap2c")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("emote callback 1101 inactive", _chk_detail(v, "PRF-02"))

        def other_gesture(cp):
            out = _build_snap_rows("inc2", cp_index=cp, total_cps=EXPECTED_SNAP_CHECKPOINTS)
            if cp == 2:
                for r in out:
                    if int(r["kind_code_n"]) == 4 and int(r["role_code_n"]) == 2:
                        r.update(emote_cb_id_n=1051)
                        break
            return out

        with tempfile.TemporaryDirectory() as td:
            v = _eval_records([_preflight_done()] + _step_segment("inc2", snap_rows=other_gesture), td, "r8clap2d")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(_mutant_records("pending_emote"), td, "r8clap2e")
            self.assertEqual(_chk(v, "PRF-02"), "fail", v["reasons"][:4])
            self.assertIn("emote callback 1101 inactive", _chk_detail(v, "PRF-02") + " | ".join(v["reasons"]))

    # -- Point 7: measured FPS and identity locks ----------------------------------
    def _r8_fps_rows(self, step, avg, counter):
        rows = _build_window_rows(step, fps_mean=counter, fps_counter=counter,
                                  start_tick_ms=40000.0 + STEP_TICK_BASE[step])
        for r in rows:
            r["avg_fps"] = avg
        return rows

    def _r8_fps_run(self, avg, counter):
        segs = {s: _step_segment(s, rows=self._r8_fps_rows(s, avg, counter)) for s in STEP_ORDER[1:]}
        segs["base"] = _step_segment("base", rows=self._r8_fps_rows("base", avg, counter))
        return _full_run(segs=segs)

    def test_r8m_02_measured_avg_fps_constant_fails_and_delta_rate_passes(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._r8_fps_run(14.2857, 2103.0), td, "r8fpsbad")
            self.assertEqual(_chk(v, "PRF-04"), "fail", v["reasons"][:4])
            self.assertIn("FPS disagreement", _chk_detail(v, "PRF-04"))
            self.assertNotEqual(_chk(v, "PRF-05"), "pass", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._r8_fps_run(2103.0, 2103.0), td, "r8fpsok")
            self.assertEqual(_chk(v, "PRF-04"), "pass", v["reasons"][:4])
            self.assertEqual(_chk(v, "PRF-05"), "pass", v["reasons"][:4])

    def _r8_run_with_foreign_ids(self, chest, garment):
        out = []
        for r in _full_run():
            read_env = r.get("read") or {}
            if r["verb"] == "perf_snap" and read_env.get("status") == "done":
                try:
                    n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS})
                except Exception:
                    n = None
                if n is not None and float(n["num"].get("foreign_chest_id_n", 0) or 0) == FOREIGN_CHEST_ID:
                    n["num"]["foreign_chest_id_n"] = chest
                    n["num"]["foreign_garment_id_n"] = garment
                    r = dict(r)
                    r["read"] = dict(r["read"])
                    r["read"].update(_pack_payload(scalars_str=n["str"], scalars_num=n["num"],
                                                   num_cols=list(n.get("ncol") or []),
                                                   str_cols=list(n.get("scol") or []), row_dicts=n["rows"]))
            out.append(r)
        return out

    def test_r8m_03_measured_getid_float32_fails_and_network_low_parts_pass(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._r8_run_with_foreign_ids(654356864.0, 654356864.0), td, "r8idbad")
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._r8_run_with_foreign_ids(23171.0, 23173.0), td, "r8idok")
            self.assertNotEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])


class TestFinal9Regressions(unittest.TestCase):
    """R9: five tests for the five surviving mutants of the r8 mutation run."""

    def setUp(self):
        self.maxDiff = None

    _HDR9 = "class DSBX_QA_X_Perf : DSBX_QA_Ext\n{\n"

    def _scan9(self, body):
        return s_perf_eval.scan_perf_enforcescript_source(self._HDR9 + body + "}\n")

    # -- M01d: ambiguous receiver alias ------------------------------------
    def test_r9m_01d_alias_reassigned_chest_key_is_violation(self):
        src = (
            "\tprotected EntityAI m_ChestRag;\n"
            "\tprotected EntityAI m_GarmentRag;\n"
            "\tprotected void WriteForeign(DSBX_QA_Result res, DSBX_QA_Read cargo) {\n"
            "\t\tint lo; int hi; int lo2; int hi2;\n"
            "\t\tm_ChestRag.GetNetworkID(lo, hi);\n"
            "\t\tm_GarmentRag.GetNetworkID(lo2, hi2);\n"
            "\t\tDSBX_QA_Read y = cargo;\n"
            "\t\ty.nk.Insert(\"foreign_chest_id_n\");\n"
            "\t\ty = res.read;\n"
            "\t\tres.read.nv.Insert(lo);\n"
            "\t\tres.read.nk.Insert(\"foreign_garment_id_n\");\n"
            "\t\tres.read.nv.Insert(lo2);\n\t}\n"
        )
        v = self._scan9(src)
        self.assertTrue(
            any("foreign_chest_id written through an unrecognized" in x for x in v), v
        )

    # -- M06b/M06c/M06d: clap deficit window and min() ----------------------
    def _r9_rows(self, gaps):
        rows = _build_window_rows("fixture")
        for seq, pair in gaps.items():
            rows[seq]["emote_active_actors_n"] = pair[0]
            rows[seq]["emote_cb_cmd1101_actors_n"] = pair[1]
        return rows

    def _r9_prf02(self, rows, name):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(
                [_preflight_done()] + _step_segment("fixture", rows=rows), td, name
            )
            return _chk(v, "PRF-02"), _chk_detail(v, "PRF-02")

    def test_r9m_06b_deficit_2000ms_fails_prf02(self):
        status, detail = self._r9_prf02(
            self._r9_rows({10: (0, 0), 12: (0, 0)}), "r9m06b"
        )
        self.assertEqual(status, "fail", detail)
        self.assertIn("emote callback 1101 inactive", detail)

    def test_r9m_06c_honest_gap_3000ms_passes_prf02(self):
        status, detail = self._r9_prf02(
            self._r9_rows({10: (0, 0), 13: (0, 0)}), "r9m06c"
        )
        self.assertEqual(status, "pass", detail)

    def test_r9m_06d_playing_without_cb1101_fails_prf02(self):
        rows = _build_window_rows("fixture")
        for r in rows:
            r["emote_active_actors_n"] = 1
            r["emote_cb_cmd1101_actors_n"] = 0
        status, detail = self._r9_prf02(rows, "r9m06d")
        self.assertEqual(status, "fail", detail)
        self.assertIn("emote callback 1101 inactive", detail)

    # -- M07c: foreign identities must be exact in float32 (< 2**24) --------
    def _r9_foreign_run(self, chest, garment):
        out = []
        for rec in _full_run():
            read_env = rec.get("read") or {}
            if rec["verb"] == "perf_snap" and read_env.get("status") == "done":
                try:
                    packed = {k: rec["read"][k] for k in wire.PAYLOAD_KEYS}
                    num = wire.unpack_payload(packed)
                except Exception:
                    num = None
                if num is not None and float(
                    num["num"].get("foreign_chest_id_n", 0) or 0
                ) == FOREIGN_CHEST_ID:
                    num["num"]["foreign_chest_id_n"] = chest
                    num["num"]["foreign_garment_id_n"] = garment
                    rec = dict(rec)
                    rec["read"] = dict(rec["read"])
                    rec["read"].update(
                        _pack_payload(
                            scalars_str=num["str"],
                            scalars_num=num["num"],
                            num_cols=list(num.get("ncol") or []),
                            str_cols=list(num.get("scol") or []),
                            row_dicts=num["rows"],
                        )
                    )
            out.append(rec)
        return out

    def test_r9m_07c_getid_not_float32_exact_fails_prf06(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(
                self._r9_foreign_run(654356864.0, 654356928.0), td, "r9m07c"
            )
            self.assertEqual(_chk(v, "PRF-06"), "fail", v["reasons"][:4])
            self.assertIn(
                "carries no foreign identity", _chk_detail(v, "PRF-06")
            )


class TestPrf03EffectivePageSize(unittest.TestCase):
    """PRF-03 full page follows the job's page_size (8 in the real probe, 20 in fakes)."""

    def _page_run(self, page_size: int, poll_every_ms: float) -> list:
        core_start = 166238.0
        row0 = 196238.0
        rows = _build_window_rows(
            "fixture",
            fps_mean=DEFAULT_FPS["fixture"],
            fps_counter=DEFAULT_FPS["fixture"],
            start_tick_ms=row0,
        )
        return [_preflight_done()] + _step_segment(
            "fixture",
            rows=rows,
            ws_kwargs={"start_tick_ms": core_start},
            poll_every_ms=poll_every_ms,
            poll_page_size=page_size,
            paged_terminal_size=page_size,
            acts=False,
            n_snaps=0,
        )

    def test_prf03_page8_polls_every_1s_pass(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._page_run(8, 1000.0), td, "p8_1s")
            self.assertEqual(_chk(v, "PRF-03"), "pass", v["reasons"][:6])

    def test_prf03_page8_polls_every_3s_missing(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._page_run(8, 3000.0), td, "p8_3s")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:6])

    def test_prf03_page20_is_not_the_probe_page_size(self):
        """The probe starts the job with page size 8, so 20-row pages are not its output."""
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._page_run(20, 2000.0), td, "p20")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:6])

    def test_prf03_real_timing_page8_1_02s(self):
        """Willy 29-nov: core start 166238, row0 196238, first enq 166403.332, polls ~1.02 s, page 8."""
        core_start = 166238.0
        row0 = 196238.0
        first_enq = 166403.332
        ws_enq = 166202.622
        rows = _build_window_rows(
            "fixture",
            fps_mean=DEFAULT_FPS["fixture"],
            fps_counter=DEFAULT_FPS["fixture"],
            start_tick_ms=row0 - SAMPLE_STEP_MS,
        )
        self.assertEqual(rows[0]["tick_ms"], row0)
        recs = [_preflight_done()] + _step_segment(
            "fixture",
            rows=rows,
            ws_kwargs={"start_tick_ms": core_start},
            poll_every_ms=1020.0,
            poll_page_size=8,
            paged_terminal_size=8,
            acts=False,
            n_snaps=0,
        )
        poll_i = 0
        for r in recs:
            if r["verb"] == "perf_window_start":
                r.update(issued_ms=ws_enq, ack_ms=ws_enq + 1.0, read_ms=ws_enq + 2.0, t_explicit=True)
            elif r["verb"] == "job_read":
                issued = first_enq + poll_i * 1020.0
                r.update(issued_ms=issued, ack_ms=issued + 1.0, read_ms=issued + 2.0, t_explicit=True)
                poll_i += 1
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "p8_real")
            self.assertEqual(_chk(v, "PRF-03"), "pass", v["reasons"][:8])
            part = Path(td) / "p8_real"
            events = [
                json.loads(line)
                for line in (part / "samples" / "bridge.jsonl").read_text(encoding="utf-8").splitlines()
                if line
            ]
            jr_enq = [
                e for e in events
                if e.get("ev") == "enq" and e.get("verb") == "job_read"
            ]
            self.assertEqual(jr_enq[0]["t_ms"], first_enq)
            ws_res = next(
                e for e in events
                if e.get("ev") == "result" and e.get("op_id") == next(
                    x["op_id"] for x in events if x.get("ev") == "enq" and x.get("verb") == "perf_window_start"
                )
            )
            self.assertEqual(ws_res["result"]["recv_ms"], core_start)
            self.assertEqual(rows[0]["tick_ms"], 196238.0)

    def test_prf03_late_first_poll_is_missing(self):
        """Cadence chain includes window start: first page-0 poll 30 s later is missing."""
        recs = self._page_run(8, 1000.0)
        polls = [
            r for r in recs
            if r["verb"] == "job_read" and (r.get("read") or {}).get("sv", [None, "running"])[1] == "running"
            or (isinstance(r.get("payload_res"), dict) and False)
        ]
        # Drop running polls whose tick is before start+30000, then stamp the first remaining far later.
        ws = next(r for r in recs if r["verb"] == "perf_window_start")
        start = ws["payload_res"]["nv"][0] if "nv" in ws.get("payload_res", {}) else 166238.0
        start = 166238.0
        kept = []
        dropped_running = 0
        for r in recs:
            if r["verb"] == "job_read":
                hint = r.get("tick_hint")
                unpacked = None
                try:
                    unpacked = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS if k in r["read"]})
                except Exception:
                    unpacked = None
                state = (unpacked or {}).get("str", {}).get("state")
                if state == "running" and hint is not None and float(hint) < start + 30000.0:
                    dropped_running += 1
                    continue
            kept.append(r)
        self.assertGreater(dropped_running, 0)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(kept, td, "late_poll")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:8])

    def _first_row0_h(self, recs) -> float | None:
        out = []
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is None or r.get("tick_hint") is None:
                continue
            if any(_is_row0(rr) for rr in n.get("rows") or []):
                out.append(float(r["tick_hint"]))
        return min(out) if out else None

    def _only_page1_witnesses(self, recs, core_start: float) -> None:
        """Turn every legitimate empty page-0 witness into a page-1 poll."""
        first_row0 = self._first_row0_h(recs)
        assert first_row0 is not None
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is None:
                continue
            hint = r.get("tick_hint")
            if (n.get("str") or {}).get("state") == "running" and hint is not None \
                    and core_start + 27500.0 <= float(hint) < first_row0 \
                    and not any(_is_row0(rr) for rr in n.get("rows") or []):
                n["num"]["page_n"] = 1.0
                _rewrite_read(r, n)
                _rewrite_req_page(r, 1)

    def _all_polls_fixture(self):
        """Single terminal page carrying all 61 rows; running polls carry the whole
        prefix by tick (no page-size truncation) so the delivered-row order is 0..60."""
        rows = _build_window_rows(
            "fixture",
            fps_mean=DEFAULT_FPS["fixture"],
            fps_counter=DEFAULT_FPS["fixture"],
            start_tick_ms=196238.0,
        )
        recs = [_preflight_done()] + _step_segment(
            "fixture", rows=rows, ws_kwargs={"start_tick_ms": 166238.0},
            poll_every_ms=1000.0, poll_page_size=None, acts=False, n_snaps=0,
        )
        return rows, recs

    def _demote_running_poll(self, r, n):
        """Keep a running page-0 poll inside the cadence chain (natural h_issued_ms)
        but move its CORE clock below the row-0 witness threshold (166238+27500), so
        it can no longer act as the empty-page-0 witness. This decouples harness
        cadence from witness eligibility and isolates the guard under test."""
        natural_tick = float(r["tick_hint"])
        r.update(issued_ms=natural_tick + H_OFFSET_MS,
                 ack_ms=natural_tick + H_OFFSET_MS + 1.0,
                 read_ms=natural_tick + H_OFFSET_MS + 2.0, t_explicit=True)
        r["tick_hint"] = 193000.0
        for key in ("end_tick_ms", "onjobend_tick_ms", "released_tick_ms"):
            if key in n["num"]:
                n["num"][key] = 193000.0
        _rewrite_read(r, n)

    def _witness_polls(self, recs, first_row0):
        core_start = 166238.0
        return [
            (r, n, float(r["tick_hint"])) for r, n in self._running_polls(recs)
            if r.get("tick_hint") is not None
            and core_start + 27500.0 <= float(r["tick_hint"]) < first_row0
            and not any(_is_row0(rr) for rr in n.get("rows") or [])
        ]

    def _req_page1_clone(self, natural_tick):
        """A candidate row-0 witness whose ORDER asks page 1 but whose reply delivers
        page 0, at a valid core clock; the request/delivery equality in the witness
        filter is what rejects it."""
        clone = _job_read_done(
            "job-fixture", state="running", rows=[], rows_total_n=61, pages_n=8,
            page_n=0, end_tick_ms=natural_tick, onjobend_tick_ms=natural_tick,
            released_tick_ms=natural_tick, start_tick_ms=166238.0,
        )
        _rewrite_req_page(clone, 1)
        base = natural_tick + H_OFFSET_MS + 3.0
        clone.update(issued_ms=base, ack_ms=base + 1.0, read_ms=base + 2.0, t_explicit=True)
        return clone

    def _poll_with_fractional_dummy_seq(self):
        """A fractional seq_n in a RUNNING poll only: delivered rows are 0..60 plus
        one non-integer index, terminals stay 0..60."""
        rows, recs = self._all_polls_fixture()
        r30, r31 = rows[30], rows[31]
        dummy = copy.deepcopy(r30)
        dummy["seq_n"] = 61.5
        dummy["tick_ms"] = (float(r30["tick_ms"]) + float(r31["tick_ms"])) / 2.0
        dummy["frame"] = (int(r30["frame"]) + int(r31["frame"])) // 2
        dummy["dtsum_ms"] = (float(r30["dtsum_ms"]) + float(r31["dtsum_ms"])) / 2.0
        target = float(r31["tick_ms"])
        hit = False
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is None or (n.get("str") or {}).get("state") != "running":
                continue
            if abs(float(r.get("tick_hint") or -1) - target) < 1e-6:
                newrows = list(n["rows"]) + [dummy]
                newrows.sort(key=lambda rr: float(rr["tick_ms"]))
                _rewrite_read(r, n, rows=newrows)
                hit = True
        self.assertTrue(hit)
        return recs

    def _terminal_coverage_extra_seq(self):
        """Terminal delivers 61 rows but seq 60 is replaced by an extra seq 61 (an
        exact integer, no duplicate): every per-row check stays clean, only the
        0..N-1 exact-coverage comparison of the terminal pages can reject it."""
        rows, recs = self._all_polls_fixture()
        r60 = rows[-1]
        extra_tick = float(r60["tick_ms"]) + 500.0
        last = copy.deepcopy(r60)
        last["seq_n"] = 61.0
        last["tick_ms"] = extra_tick
        last["frame"] = int(r60["frame"]) + 51
        last["dtsum_ms"] = float(r60["dtsum_ms"]) + 1000.0
        done = 0
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is None or (n.get("str") or {}).get("state") != "done":
                continue
            newrows = list(n["rows"])
            newrows[-1] = last
            n["num"]["end_tick_ms"] = extra_tick + 100.0
            n["num"]["onjobend_tick_ms"] = extra_tick + 200.0
            n["num"]["released_tick_ms"] = extra_tick + 300.0
            _rewrite_read(r, n, rows=newrows)
            r["tick_hint"] = extra_tick + 1000.0
            done += 1
        self.assertEqual(done, 1)
        return recs

    def test_prf03_page1_empty_poll_is_not_the_row0_witness(self):
        """H4(a): a page-1 poll is the ONLY empty poll after start+27.5 s.

        With the current oracle a page-1 poll cannot be the witness, so this is
        missing; removing the page-0 filter in memory makes the same run PASS,
        which is what this test guards.
        """
        core_start = 166238.0
        recs = self._page_run(8, 1000.0)
        self._only_page1_witnesses(recs, core_start)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "page1_only_witness")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:8])

    def test_prf03_page1_witness_with_fractional_or_missing_page_n_is_not_evidence(self):
        """H1: the witness needs an INTEGER page index that matches the request AND the
        reply: page 1 requested with 0.25/omitted, and page 0 requested with 0.25/omitted,
        are both rejected."""
        core_start = 166238.0
        for mode in ("req1_fraction", "req1_omit", "req0_fraction", "req0_omit"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                recs = self._page_run(8, 1000.0)
                self._only_page1_witnesses(recs, core_start)
                for r in recs:
                    if r["verb"] != "job_read":
                        continue
                    n = _read_payload(r)
                    if n is None or (n.get("str") or {}).get("state") != "running" \
                            or int(n["num"].get("page_n") or 0) != 1:
                        continue
                    if mode.endswith("fraction"):
                        n["num"]["page_n"] = 0.25
                    else:
                        n["num"].pop("page_n", None)
                    _rewrite_read(r, n)
                    if mode.startswith("req0"):
                        _rewrite_req_page(r, 0)
                v = _eval_records(recs, td, f"page1_{mode}")
                self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:8])

    def test_prf03_poll_chain_runs_to_the_first_terminal(self):
        """H1: suppressing the polls after the first full page leaves 53.3 s of silence
        up to the first terminal; the cadence chain must cover that span (missing)."""
        recs = self._page_run(8, 1000.0)
        full_pos = None
        for pos, r in enumerate(recs):
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is None or (n.get("str") or {}).get("state") != "running":
                continue
            if len(n.get("rows") or []) >= 8:
                full_pos = pos
                break
        self.assertIsNotNone(full_pos)
        kept = [r for pos, r in enumerate(recs)
                if pos <= full_pos or r["verb"] != "job_read"
                or (_read_payload(r) or {}).get("str", {}).get("state") == "done"]
        first_term = next(
            float(r["tick_hint"]) for r in kept
            if r["verb"] == "job_read"
            and (_read_payload(r) or {}).get("str", {}).get("state") == "done")
        last_poll = max(
            float(r["tick_hint"]) for r in kept
            if r["verb"] == "job_read"
            and (_read_payload(r) or {}).get("str", {}).get("state") == "running")
        self.assertGreater(first_term - last_poll, 50000.0)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(kept, td, "chain_to_terminal")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:8])

    def test_prf03_repaginated_13_pages_of_5_fails(self):
        """H2: the probe chunks by 8 (X_Perf StartJob ..., 8, ...); 13 pages of 5 is not its pagination."""
        recs = _repaginate_terminal(self._page_run(8, 1000.0), 5)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "pages5")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_repaginated_21_pages_fails(self):
        """H2: a page larger than the probe's 8-row capacity is not its pagination."""
        recs = _repaginate_terminal(self._page_run(8, 1000.0), 21)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "pages21")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_terminal_pages_0_and_1_swapped_fails(self):
        """H2: each terminal page must carry the rows of ITS index."""
        recs = self._page_run(8, 1000.0)
        done = [r for r in recs if r["verb"] == "job_read"
                and (_read_payload(r) or {}).get("str", {}).get("state") == "done"]
        by_page = {}
        for r in done:
            n = _read_payload(r)
            by_page[int(n["num"]["page_n"])] = (r, n)
        r0, n0 = by_page[0]
        r1, n1 = by_page[1]
        rows0, rows1 = list(n0["rows"]), list(n1["rows"])
        _rewrite_read(r0, n0, rows=rows1)
        _rewrite_read(r1, n1, rows=rows0)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "pages_swapped")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_pages_n_declared_without_draining_all_pages_fails(self):
        """H2: pages_n=8 with only terminal page 0 read cannot accredit the 61 rows,
        even when the running polls happen to have returned all of them (no union)."""
        core_start = 166238.0
        row0 = 196238.0
        rows = _build_window_rows(
            "fixture",
            fps_mean=DEFAULT_FPS["fixture"],
            fps_counter=DEFAULT_FPS["fixture"],
            start_tick_ms=row0,
        )
        recs = [_preflight_done()] + _step_segment(
            "fixture", rows=rows, ws_kwargs={"start_tick_ms": core_start},
            poll_every_ms=1000.0, paged_terminal_size=8, acts=False, n_snaps=0,
        )
        kept = []
        for r in recs:
            if r["verb"] == "job_read":
                n = _read_payload(r)
                if n is not None and (n.get("str") or {}).get("state") == "done" \
                        and int(n["num"].get("page_n") or 0) != 0:
                    continue
            kept.append(r)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(kept, td, "page0_only")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_contradictory_terminal_metadata_fails(self):
        """H4(b): ONE terminal page declares 60 rows; the others 61. Isolating the
        cross-terminal discrepancy: without that comparison the last page (61) wins
        and the run passes."""
        recs = self._page_run(8, 1000.0)
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is None or (n.get("str") or {}).get("state") != "done":
                continue
            if int(n["num"].get("page_n") or 0) == 0:
                n["num"]["rows_total_n"] = 60.0
            _rewrite_read(r, n)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "meta_bad")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_empty_terminal_page0_fails(self):
        recs = self._page_run(8, 1000.0)
        for r in recs:
            if r["verb"] != "job_read":
                continue
            try:
                n = wire.unpack_payload({k: r["read"][k] for k in wire.PAYLOAD_KEYS if k in r["read"]})
            except Exception:
                continue
            if n.get("str", {}).get("state") == "done" and int(n.get("num", {}).get("page_n") or 0) == 0:
                n["rows"] = []
                r["read"].update(_pack_payload(
                    scalars_str=n["str"], scalars_num=n["num"],
                    num_cols=list(n.get("ncol") or []), str_cols=list(n.get("scol") or []),
                    row_dicts=[],
                ))
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "empty_p0")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def _short_warmup_run(self, row0: float):
        core_start = 166238.0
        rows = _build_window_rows(
            "fixture",
            fps_mean=DEFAULT_FPS["fixture"],
            fps_counter=DEFAULT_FPS["fixture"],
            start_tick_ms=row0 - SAMPLE_STEP_MS,
        )
        recs = [_preflight_done()] + _step_segment(
            "fixture",
            rows=rows,
            ws_kwargs={"start_tick_ms": core_start},
            poll_every_ms=1000.0,
            poll_page_size=8,
            paged_terminal_size=8,
            acts=False,
            n_snaps=0,
        )
        return core_start, recs

    def _terminals(self, recs):
        return [(r, _read_payload(r)) for r in recs
                if r["verb"] == "job_read"
                and (_read_payload(r) or {}).get("str", {}).get("state") == "done"]

    def test_prf03_one_terminal_page_start_shifted_to_pass_warmup_fails(self):
        """H4(b): moving the LAST terminal page's start 100 ms earlier would make a
        29.9 s warmup look like 30.0 s. The cross-terminal discrepancy must fail it;
        dropping that comparison leaves the last page (shifted) as the core start and
        the run passes."""
        core_start = 166238.0
        rows0 = core_start + 29900.0
        _cs, recs = self._short_warmup_run(rows0)
        terminals = self._terminals(recs)
        self.assertTrue(terminals)
        last_r, last_n = terminals[-1]
        last_n["num"]["start_tick_ms"] = core_start - 100.0
        _rewrite_read(last_r, last_n)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "shift_last_to_pass")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_all_terminal_pages_start_shifted_fails_against_core_interval(self):
        """H3: a 29.9 s warmup cannot be accredited by moving every terminal page's
        start 100 ms earlier: the core seal and the running polls keep the true start."""
        core_start = 166238.0
        _cs, recs = self._short_warmup_run(core_start + 29900.0)
        terminals = self._terminals(recs)
        self.assertGreaterEqual(len(terminals), 2)
        for r, n in terminals:
            n["num"]["start_tick_ms"] = core_start - 100.0
            _rewrite_read(r, n)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "shift_all_to_pass")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_empty_page0_after_row0_is_not_a_witness(self):
        """H3(c): an empty page-0 poll read AFTER row 0 was already seen proves nothing
        about row 0 not existing before the warmup end. The fixture keeps a valid
        cadence chain (the pre-row0 witnesses are demoted, not removed), so the ORDER
        guard is the only thing rejecting the late witness: removing it makes the run
        pass, which is what this test bites."""
        core_start = 166238.0
        recs = self._page_run(8, 1000.0)
        first_row0 = self._first_row0_h(recs)
        self.assertIsNotNone(first_row0)
        demoted = 0
        for r, n, _nat in self._witness_polls(recs, first_row0):
            self._demote_running_poll(r, n)
            demoted += 1
        self.assertGreater(demoted, 0)
        # A late empty page-0 poll, after row 0 exists, cannot be the witness.
        late = _job_read_done(
            "job-fixture", state="running", rows=[], rows_total_n=61, pages_n=8,
            page_n=0, end_tick_ms=first_row0 + 1000.0,
            onjobend_tick_ms=first_row0 + 1000.0, released_tick_ms=first_row0 + 1000.0,
            start_tick_ms=core_start,
        )
        insert_at = next(i for i, r in enumerate(recs) if r["verb"] == "job_free") \
            if any(r["verb"] == "job_free" for r in recs) else len(recs)
        recs.insert(insert_at, late)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "late_empty_witness")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:8])

    def test_prf03_core_start_outside_seal_with_aligned_polls_fails(self):
        """H3(a): moving ALL terminal starts AND every running poll together to
        core_start-100 keeps the poll-equality rule satisfied; only the core seal
        bound [core_recv-2, core_done+2] rejects the start used for the warmup."""
        core_start = 166238.0
        recs = self._page_run(8, 1000.0)
        shifted = 0
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is None or (n.get("str") or {}).get("state") not in ("done", "running"):
                continue
            n["num"]["start_tick_ms"] = core_start - 100.0
            _rewrite_read(r, n)
            shifted += 1
        self.assertGreater(shifted, 1)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "start_outside_seal")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])
            self.assertIn("seal interval", _chk_detail(v, "PRF-03"))

    def test_prf03_one_running_poll_start_differs_inside_seal_fails(self):
        """H3(b): the terminal start stays inside the seal; ONE running poll declaring
        a different (here -1 ms) start is a contradiction on its own."""
        core_start = 166238.0
        recs = self._page_run(8, 1000.0)
        changed = False
        for r, n in self._running_polls(recs):
            if not n.get("rows"):
                continue
            n["num"]["start_tick_ms"] = core_start - 1.0
            _rewrite_read(r, n)
            changed = True
            break
        self.assertTrue(changed)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "poll_start_diff")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])
            self.assertIn("running poll start_tick_ms", _chk_detail(v, "PRF-03"))

    def test_prf03_warmup_threshold_alone_inside_seal_fails(self):
        """Warmup sensitivity (Sol, Para el Auditor): with the core start 3 ms LATER
        (still inside the seal [recv-2, done+2]) and every poll aligned, ONLY the
        30000 ms warmup threshold stops the run. Nulling that threshold in memory
        makes the same run pass, so this case bites the warmup calculation."""
        core_start = 166238.0
        new_start = core_start + 3.0
        recs = self._single_terminal_run(core_start, 196238.0)
        aligned = 0
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is None or (n.get("str") or {}).get("state") not in ("done", "running"):
                continue
            n["num"]["start_tick_ms"] = new_start
            _rewrite_read(r, n)
            aligned += 1
        self.assertGreater(aligned, 1)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "warmup_only")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])
            self.assertIn("effective warmup", _chk_detail(v, "PRF-03"))

    def test_prf03_valid_rows_enq_every_3s_missing(self):
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(self._page_run(8, 3000.0), td, "enq3s")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:6])

    def test_prf03_invalid_rows_enq_every_2s_fail(self):
        rows = _build_window_rows("fixture")
        tick = rows[0]["tick_ms"]
        for i, r in enumerate(rows):
            if i:
                tick += 100.0 if i % 2 else 1900.0
            r["tick_ms"] = tick
            r["dtsum_ms"] = round(tick - rows[0]["tick_ms"], 1)
        recs = [_preflight_done()] + _step_segment("fixture", rows=rows, poll_every_ms=2000.0)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "bad_dt")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:6])
            self.assertIn("sample interval", _chk_detail(v, "PRF-03") + " | " + " | ".join(v["reasons"]))

    def _single_terminal_run(self, core_start: float, row0: float) -> list:
        rows = _build_window_rows(
            "fixture",
            fps_mean=DEFAULT_FPS["fixture"],
            fps_counter=DEFAULT_FPS["fixture"],
            start_tick_ms=row0 - SAMPLE_STEP_MS,
        )
        self.assertEqual(rows[0]["tick_ms"], row0)
        return [_preflight_done()] + _step_segment(
            "fixture",
            rows=rows,
            ws_kwargs={"start_tick_ms": core_start},
            poll_every_ms=1000.0,
            poll_page_size=8,
            acts=False,
            n_snaps=0,
        )

    def _running_polls(self, recs):
        out = []
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is not None and (n.get("str") or {}).get("state") == "running":
                out.append((r, n))
        return out

    def test_prf03_post_full_page_polls_require_page0(self):
        """H1: a running poll that has filled page 0 (>= 8 rows) must still request and
        deliver page 0 as an exact integer. An absent page_n, 0.25, a discrepant index
        or page 1 leaves the cadence chain with a gap -> missing."""
        for mode in ("absent", "fraction", "discrepant", "page1"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as td:
                recs = self._page_run(8, 1000.0)
                touched = 0
                for r in recs:
                    if r["verb"] != "job_read":
                        continue
                    n = _read_payload(r)
                    if n is None or (n.get("str") or {}).get("state") != "running":
                        continue
                    if len(n.get("rows") or []) < 8:
                        continue
                    if mode == "absent":
                        n["num"].pop("page_n", None)
                        _rewrite_read(r, n)
                    elif mode == "fraction":
                        n["num"]["page_n"] = 0.25
                        _rewrite_read(r, n)
                    elif mode == "discrepant":
                        n["num"]["page_n"] = 1.0
                        _rewrite_read(r, n)
                    else:
                        n["num"]["page_n"] = 1.0
                        _rewrite_read(r, n)
                        _rewrite_req_page(r, 1)
                    touched += 1
                self.assertGreater(touched, 0)
                v = _eval_records(recs, td, f"postfull_{mode}")
                self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:8])

    def test_prf03_terminal_counters_strict_int_and_single_page_pages_n(self):
        """H2: rows_total_n, pages_n and every seq_n must be present exact integers, and
        a single terminal page 0 carrying all rows must declare pages_n == 1."""
        def terminal(r):
            n = _read_payload(r)
            return n is not None and (n.get("str") or {}).get("state") == "done"

        with self.subTest(case="single_page_pages_n_8"), tempfile.TemporaryDirectory() as td:
            recs = self._single_terminal_run(166238.0, 196238.0)
            for r in recs:
                if r["verb"] == "job_read" and terminal(r):
                    n = _read_payload(r)
                    self.assertEqual(len(n["rows"]), 61)
                    n["num"]["pages_n"] = 8.0
                    _rewrite_read(r, n)
            v = _eval_records(recs, td, "single_p8")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

        with self.subTest(case="counters_absent"), tempfile.TemporaryDirectory() as td:
            recs = self._single_terminal_run(166238.0, 196238.0)
            for r in recs:
                if r["verb"] == "job_read" and terminal(r):
                    n = _read_payload(r)
                    n["num"].pop("rows_total_n", None)
                    n["num"].pop("pages_n", None)
                    _rewrite_read(r, n)
            v = _eval_records(recs, td, "counters_absent")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

        for key, val in (("pages_n", 8.9), ("rows_total_n", 61.9)):
            with self.subTest(case=f"{key}_{val}"), tempfile.TemporaryDirectory() as td:
                recs = self._single_terminal_run(166238.0, 196238.0)
                for r in recs:
                    if r["verb"] == "job_read" and terminal(r):
                        n = _read_payload(r)
                        n["num"][key] = val
                        _rewrite_read(r, n)
                v = _eval_records(recs, td, f"{key}_{val}")
                self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

        with self.subTest(case="seq_fractional"), tempfile.TemporaryDirectory() as td:
            recs = self._single_terminal_run(166238.0, 196238.0)
            for r in recs:
                if r["verb"] != "job_read":
                    continue
                n = _read_payload(r)
                if n is None or not n.get("rows"):
                    continue
                rows = [dict(rr, seq_n=float(rr["seq_n"]) + 0.5) for rr in n["rows"]]
                _rewrite_read(r, n, rows=rows)
            v = _eval_records(recs, td, "seq_fraction")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_terminal_counter_presence_per_counter(self):
        """H2(a): deleting ONLY rows_total_n or ONLY pages_n must be caught by that
        counter's own presence check. Removing just that check leaves the run passing,
        so this test bites the presence guard of each counter independently."""
        def terminal(r):
            n = _read_payload(r)
            return n is not None and (n.get("str") or {}).get("state") == "done"

        for key in ("rows_total_n", "pages_n"):
            with self.subTest(missing=key), tempfile.TemporaryDirectory() as td:
                recs = self._single_terminal_run(166238.0, 196238.0)
                for r in recs:
                    if r["verb"] == "job_read" and terminal(r):
                        n = _read_payload(r)
                        n["num"].pop(key, None)
                        _rewrite_read(r, n)
                v = _eval_records(recs, td, f"absent_{key}")
                self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_pages_n_fraction_on_eight_valid_pages(self):
        """H2(b): eight VALID terminal pages with pages_n=8.9 must fail only on the
        exact-integer validation. On the single-page fixture the pages_n != 1 rule
        would mask it (a truncating int() turns 8.9 into 8 and still fails there)."""
        recs = self._page_run(8, 1000.0)
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is None or (n.get("str") or {}).get("state") != "done":
                continue
            n["num"]["pages_n"] = 8.9
            _rewrite_read(r, n)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "pages89_8p")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])
            self.assertIn("pages_n", " | ".join(v["reasons"]))

    def test_prf03_seq_checks_are_independent(self):
        """H2(c): the delivered-seq check (every delivered seq_n an exact integer)
        and the terminal-seq check (0..N-1 exactly once) must not mask each other:
        one isolated subtest per check."""
        with self.subTest(check="delivered_exact_integers"), tempfile.TemporaryDirectory() as td:
            recs = self._poll_with_fractional_dummy_seq()
            v = _eval_records(recs, td, "seq_delivered")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])
            self.assertIn("seq_n not contiguous exact integers",
                          _chk_detail(v, "PRF-03") + " | " + " | ".join(v["reasons"]))
        with self.subTest(check="terminal_exact_coverage"), tempfile.TemporaryDirectory() as td:
            recs = self._terminal_coverage_extra_seq()
            v = _eval_records(recs, td, "seq_terminal")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])
            self.assertIn("exactly once",
                          _chk_detail(v, "PRF-03") + " | " + " | ".join(v["reasons"]))

    def test_prf03_rows_total_1e21_fails_without_overflow(self):
        """H5: an absurd rows_total_n must yield a verdict, never OverflowError."""
        recs = self._single_terminal_run(166238.0, 196238.0)
        for r in recs:
            if r["verb"] != "job_read":
                continue
            n = _read_payload(r)
            if n is not None and (n.get("str") or {}).get("state") == "done":
                n["num"]["rows_total_n"] = 1e21
                _rewrite_read(r, n)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "rows_1e21")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_running_poll_start_shift_cannot_widen_core_interval(self):
        """H3: a 29.9 s warmup made to look like 30.0 s by moving every terminal page
        -100 ms cannot be rescued by moving ONE running poll too: the core seal bounds
        the start and the discrepant poll is a contradiction."""
        core_start, recs = self._short_warmup_run(166238.0 + 29900.0)
        terminals = self._terminals(recs)
        self.assertGreaterEqual(len(terminals), 2)
        for r, n in terminals:
            n["num"]["start_tick_ms"] = core_start - 100.0
            _rewrite_read(r, n)
        shifted = False
        for r, n in self._running_polls(recs):
            if not n.get("rows"):
                continue
            n["num"]["start_tick_ms"] = core_start - 100.0
            _rewrite_read(r, n)
            shifted = True
            break
        self.assertTrue(shifted)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "poll_widen")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_req_delivered_mismatch_and_1ms_terminal_conflict(self):
        """H4: the requested page is evidence too -- in the row-0 witness and in the
        terminal -- and a 1 ms cross-terminal start conflict inside the seal tolerance
        is still a contradiction."""
        with self.subTest(case="post_full_poll_req0_delivered1"), tempfile.TemporaryDirectory() as td:
            # A filled poll whose ORDER asks page 0 but whose REPLY says page 1 is a
            # request/delivery mismatch: it neither witnesses page 0 nor fills the
            # cadence chain (P1d's chain accepted it and passed).
            recs = self._page_run(8, 1000.0)
            touched = 0
            for r, n in self._running_polls(recs):
                if len(n.get("rows") or []) < 8:
                    continue
                n["num"]["page_n"] = 1.0
                _rewrite_read(r, n)
                touched += 1
            self.assertGreater(touched, 0)
            v = _eval_records(recs, td, "poll_req0_del1")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:8])

        with self.subTest(case="witness_req_page1"), tempfile.TemporaryDirectory() as td:
            # The pre-row0 page-0 polls keep filling the cadence chain (demoted on the
            # core clock), and a companion poll asks page 1 while delivering page 0.
            # The cadence stays valid (max gap 2000 ms), so the request/delivery
            # equality IN THE WITNESS is the only reason the run is missing: relaxing
            # that check alone would let the companion witness the warmup.
            recs = self._page_run(8, 1000.0)
            first_row0 = self._first_row0_h(recs)
            self.assertIsNotNone(first_row0)
            targets = self._witness_polls(recs, first_row0)
            self.assertGreater(len(targets), 0)
            nat_by_id = {id(r): nat for r, _n, nat in targets}
            target_ids = set(nat_by_id)
            merged = []
            for r in recs:
                merged.append(r)
                if id(r) in target_ids:
                    n = _read_payload(r)
                    self._demote_running_poll(r, n)
                    merged.append(self._req_page1_clone(nat_by_id[id(r)]))
            v = _eval_records(merged, td, "witness_req1")
            self.assertEqual(_chk(v, "PRF-03"), "missing", v["reasons"][:8])

        with self.subTest(case="terminal_req_mismatch"), tempfile.TemporaryDirectory() as td:
            recs = self._page_run(8, 1000.0)
            target = None
            for r, n in self._terminals(recs):
                if int(n["num"].get("page_n") or 0) == 1:
                    target = r
                    break
            self.assertIsNotNone(target)
            _rewrite_req_page(target, 0)
            v = _eval_records(recs, td, "terminal_req0")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

        with self.subTest(case="terminal_start_1ms_conflict"), tempfile.TemporaryDirectory() as td:
            core_start = 166238.0
            recs = self._page_run(8, 1000.0)
            terminals = self._terminals(recs)
            self.assertGreaterEqual(len(terminals), 2)
            last_r, last_n = terminals[-1]
            last_n["num"]["start_tick_ms"] = core_start - 1.0
            _rewrite_read(last_r, last_n)
            for r, n in self._running_polls(recs):
                if "start_tick_ms" in n["num"]:
                    n["num"]["start_tick_ms"] = core_start - 1.0
                    _rewrite_read(r, n)
            v = _eval_records(recs, td, "terminal_1ms")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])

    def test_prf03_warmup_float32_deficit_message_precision(self):
        """H6: 259622.015625 + 30000 rounds to 289622.0 in float32: the 0.015625 ms
        deficit must be visible as 29999.984, not rounded to 30000.0."""
        recs = self._single_terminal_run(259622.015625, 289622.0)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_records(recs, td, "float32_deficit")
            self.assertEqual(_chk(v, "PRF-03"), "fail", v["reasons"][:8])
            self.assertIn("29999.984", _chk_detail(v, "PRF-03"))


class TestWardrobeClassesExistInVanilla(unittest.TestCase):
    """Vanilla required_classes (object/infected/animal/wardrobe, not eAI_*) exist
    in P:\\DZ CfgVehicles with effective scope >= 2. Skip if P: is missing."""

    _CFG_TOK = re.compile(r"class\s+(\w+)\s*(?::\s*(\w+))?\s*\{|\{|\}|\bscope\s*=\s*(\d+)\s*;")

    def _vanilla_cfgvehicles(self) -> dict:
        root = Path("P:/DZ")
        cls: dict = {}
        for dirpath, _dirs, files in os.walk(root):
            if "config.cpp" not in files:
                continue
            p = Path(dirpath) / "config.cpp"
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "CfgVehicles" not in text:
                continue
            stack: list = []
            for m in self._CFG_TOK.finditer(text):
                s = m.group(0)
                if m.group(1):
                    stack.append(m.group(1))
                    if len(stack) == 2 and stack[0] == "CfgVehicles":
                        cls.setdefault(m.group(1), {"parent": m.group(2), "scope": None})
                elif s == "{":
                    stack.append(None)
                elif s == "}":
                    if stack:
                        stack.pop()
                else:
                    if (
                        len(stack) == 2
                        and stack[0] == "CfgVehicles"
                        and stack[1] in cls
                        and cls[stack[1]]["scope"] is None
                    ):
                        cls[stack[1]]["scope"] = int(m.group(3))
        return cls

    def _effective_scope(self, cls: dict, name: str, seen: int = 0) -> int | None:
        c = cls.get(name)
        if not c:
            return None
        if c["scope"] is not None:
            return c["scope"]
        if c["parent"] and seen < 30:
            return self._effective_scope(cls, c["parent"], seen + 1)
        return None

    def test_every_wardrobe_class_is_defined_in_vanilla_characters_config(self) -> None:
        root = Path("P:/DZ")
        if not root.is_dir():
            self.skipTest("P:/DZ no disponible")
        fixture = json.loads(
            (Path(__file__).resolve().parent.parent / "fixtures" / "s_perf_modset.json").read_text(
                encoding="utf-8"
            )
        )
        rc = fixture["required_classes"]
        names: list[str] = []
        for key in ("object", "infected", "animal"):
            val = rc.get(key)
            if val:
                names.append(str(val))
        for item in rc.get("wardrobe") or []:
            names.append(str(item))
        names = [n for n in names if not n.startswith("eAI_")]
        catalog = self._vanilla_cfgvehicles()
        scoped = []
        for cls_name in names:
            self.assertIn(cls_name, catalog, cls_name + " no existe en CfgVehicles vanilla")
            sc = self._effective_scope(catalog, cls_name)
            self.assertIsNotNone(sc, cls_name + " sin scope efectivo")
            self.assertGreaterEqual(sc, 2, f"{cls_name} scope efectivo {sc} < 2")
            self.assertIn(cls_name, fixture["required_classes_csv"].split(","))
            scoped.append((cls_name, sc))
        self.assertGreaterEqual(len(scoped), 8)

if __name__ == "__main__":
    unittest.main()