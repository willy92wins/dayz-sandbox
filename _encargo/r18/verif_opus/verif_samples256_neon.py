#!/usr/bin/env python3
"""Independent verifier for C2 and V3 16x16 patches (raw samples.json vs fixture).

Built solely from Python 3 stdlib, raw samples.json, fixture JSON, brief
(2026-11-14-m1-f0.3-s-mapa-brief.md) and REGLA_COSTAS_r7.md, without reading
or importing any producer script.

Exit codes:
  0: All checks match (zero discrepancies and zero missing data).
  1: All required data present, but at least one discrepancy was found.
  2: Missing/unreadable input files, missing required keys, or incomplete grids.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
from typing import Any

DEFAULT_SAMPLES = (
    "C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/"
    "run_20261129T012637Z/datos/samples.json"
)
DEFAULT_FIXTURE = (
    "C:/tmp/dsbx-sp-s-mapa-int/DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json"
)
DEFAULT_EXPECTED_SAMPLES_SHA256 = (
    "ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9"
)

WORLD_SIZE_M = 15360.0
STEP_M = 3.75
GRID_N = 16
PATCH_CELLS = GRID_N * GRID_N
EXPECTED_TOTAL_SAMPLES = 512

SEA_LEVEL_M = 1.0
MIN_STEP_D1_M = 0.20
MIN_LAND_CENTERLINE_M = 1.20
ALT_SEA_BAND_LOW_M = 0.80

PATCH_SPECS: dict[str, dict[str, Any]] = {
    "C2": {
        "u0": 3960,
        "v0": 545,
        "feature_kind": "coast_ns",
        "fixture_list": "calibration_points",
    },
    "V3": {
        "u0": 3533,
        "v0": 1272,
        "feature_kind": "coast_ew",
        "fixture_list": "verification_points",
    },
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def is_finite_number(val: Any) -> bool:
    return (
        isinstance(val, (int, float))
        and not isinstance(val, bool)
        and math.isfinite(float(val))
    )


def is_strict_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def f32_value_and_bits(val: float) -> tuple[float, int]:
    packed = struct.pack("<f", float(val))
    f32_val = struct.unpack("<f", packed)[0]
    bits = struct.unpack("<I", packed)[0]
    return f32_val, bits


def f32_ulp_diff(bits_a: int, bits_b: int) -> int:
    def to_ordered(b: int) -> int:
        if (b & 0x80000000) == 0:
            return b ^ 0x80000000
        return (~b) & 0xFFFFFFFF

    return abs(to_ordered(bits_a) - to_ordered(bits_b))


def luma_brief(y_m: float, sea_b: float, y_min_m: float, y_max_m: float) -> int:
    """Normative luma formula from brief section 4.1(2) line 78."""
    if sea_b == 1.0:
        return 0
    val = 1.0 + 254.0 * (y_m - y_min_m) / (y_max_m - y_min_m)
    q = math.floor(val + 0.5)
    return min(255, max(1, int(q)))


def luma_brief_bankers(
    y_m: float, sea_b: float, y_min_m: float, y_max_m: float
) -> int:
    """Alternative rounding (Python round-to-even) of brief section 4.1(2)."""
    if sea_b == 1.0:
        return 0
    val = 1.0 + 254.0 * (y_m - y_min_m) / (y_max_m - y_min_m)
    q = round(val)
    return min(255, max(1, int(q)))


def luma_prompt_hypothesis(y_m: float, y_min_m: float, y_max_m: float) -> int:
    """Tentative hypothesis stated in prompt: round(255 * clamp_norm(y))."""
    yc = min(y_max_m, max(y_min_m, y_m))
    return int(round(255.0 * (yc - y_min_m) / (y_max_m - y_min_m)))


def expected_world_coords(u0: int, v0: int, r: int, c: int) -> tuple[float, float]:
    x_m = (u0 + c) * STEP_M
    z_m = WORLD_SIZE_M - (v0 + r) * STEP_M
    return x_m, z_m


def expected_roi_px(u0: int, v0: int) -> list[int]:
    return [u0, v0, u0 + GRID_N - 1, v0 + GRID_N - 1]


def expected_world_roi_m(u0: int, v0: int) -> list[float]:
    x_min = u0 * STEP_M
    x_max = (u0 + GRID_N - 1) * STEP_M
    z_max = WORLD_SIZE_M - v0 * STEP_M
    z_min = WORLD_SIZE_M - (v0 + GRID_N - 1) * STEP_M
    return [x_min, z_min, x_max, z_max]


def detect_coast_world(
    line_y_f32: list[float],
    line_sea_b: list[float],
    sea_level_m: float,
) -> dict[str, Any]:
    """Brief section 4.2(1) line 94 + Adenda 2026-11-24 (sea_level_m = 1.0)."""
    matching = [
        k_cand
        for k_cand in range(3, 14)
        if all(line_sea_b[k] == 0.0 for k in range(0, k_cand))
        and all(line_sea_b[k] == 1.0 for k in range(k_cand, GRID_N))
    ]
    transitions = [
        k
        for k in range(1, GRID_N)
        if line_sea_b[k - 1] != line_sea_b[k]
    ]
    result: dict[str, Any] = {
        "found": False,
        "k_star": None,
        "transitions_all": transitions,
        "sea_b_pattern": "".join("1" if s == 1.0 else "0" for s in line_sea_b),
        "y_land_edge_m": None,
        "y_sea_edge_m": None,
        "d1_m": None,
        "d1_ge_020": False,
        "min_land_y_m": None,
        "min_land_ge_120": False,
        "max_sea_y_m": None,
        "max_sea_le_100": False,
        "sea_indices_in_080_100": [],
        "rule_ok": False,
    }
    if len(matching) != 1:
        return result

    k_star = matching[0]
    y_land_edge = line_y_f32[k_star - 1]
    y_sea_edge = line_y_f32[k_star]
    d1_m = y_land_edge - sea_level_m
    land_ys = line_y_f32[:k_star]
    sea_ys = line_y_f32[k_star:]
    min_land_y = min(land_ys)
    max_sea_y = max(sea_ys)
    sea_in_080_100 = [
        {"k": k, "y_f32_m": line_y_f32[k]}
        for k in range(k_star, GRID_N)
        if ALT_SEA_BAND_LOW_M < line_y_f32[k] <= sea_level_m
    ]

    d1_ok = d1_m >= MIN_STEP_D1_M
    min_land_ok = min_land_y >= MIN_LAND_CENTERLINE_M
    max_sea_ok = max_sea_y <= sea_level_m
    rule_ok = d1_ok and min_land_ok and max_sea_ok

    result.update(
        {
            "found": True,
            "k_star": k_star,
            "y_land_edge_m": y_land_edge,
            "y_sea_edge_m": y_sea_edge,
            "d1_m": d1_m,
            "d1_ge_020": d1_ok,
            "min_land_y_m": min_land_y,
            "min_land_ge_120": min_land_ok,
            "max_sea_y_m": max_sea_y,
            "max_sea_le_100": max_sea_ok,
            "sea_indices_in_080_100": sea_in_080_100,
            "rule_ok": rule_ok,
        }
    )
    return result


def detect_coast_image(line_luma: list[int]) -> dict[str, Any]:
    """Brief section 4.2(1) line 91 image coast detector."""
    matching = [
        k_cand
        for k_cand in range(3, 14)
        if all(line_luma[k] >= 1 for k in range(0, k_cand))
        and all(line_luma[k] == 0 for k in range(k_cand, GRID_N))
    ]
    return {
        "found": len(matching) == 1,
        "k_star": matching[0] if len(matching) == 1 else None,
        "luma_line": list(line_luma),
    }


def certified_coords_from_k_star(
    u0: int, v0: int, feature_kind: str, k_star: int
) -> dict[str, float]:
    x_min, _z_min, _x_max, z_max = expected_world_roi_m(u0, v0)
    if feature_kind == "coast_ns":
        return {
            "u_px": float(u0 + 8),
            "v_px": float(v0) + (k_star - 0.5),
            "x_m": x_min + 8.0 * STEP_M,
            "z_m": z_max - (k_star - 0.5) * STEP_M,
            "land_edge_x_m": x_min + 8.0 * STEP_M,
            "land_edge_z_m": z_max - (k_star - 1) * STEP_M,
            "sea_edge_x_m": x_min + 8.0 * STEP_M,
            "sea_edge_z_m": z_max - k_star * STEP_M,
        }
    if feature_kind == "coast_ew":
        return {
            "u_px": float(u0) + (k_star - 0.5),
            "v_px": float(v0 + 8),
            "x_m": x_min + (k_star - 0.5) * STEP_M,
            "z_m": z_max - 8.0 * STEP_M,
            "land_edge_x_m": x_min + (k_star - 1) * STEP_M,
            "land_edge_z_m": z_max - 8.0 * STEP_M,
            "sea_edge_x_m": x_min + k_star * STEP_M,
            "sea_edge_z_m": z_max - 8.0 * STEP_M,
        }
    raise ValueError(f"Unsupported feature_kind: {feature_kind}")


def check_patch_row_ops(
    patch_obj: dict[str, Any],
    u0: int,
    v0: int,
    raw_grid: dict[tuple[int, int], dict[str, Any]],
) -> dict[str, Any]:
    """Optional consistency check against certifying_capture.patches[pid].patch_row_ops."""
    ops = patch_obj.get("patch_row_ops")
    if ops is None:
        return {"present": False, "n_ops": 0, "n_discrepancies": 0, "discrepancies": []}
    if not isinstance(ops, list):
        return {
            "present": True,
            "n_ops": 0,
            "n_discrepancies": 1,
            "discrepancies": [{"kind": "patch_row_ops_not_list"}],
        }

    x_min, _z_min, _x_max, z_max = expected_world_roi_m(u0, v0)
    seen: set[tuple[int, int]] = set()
    discrepancies: list[dict[str, Any]] = []

    for op_idx, op in enumerate(ops):
        if not isinstance(op, dict):
            discrepancies.append({"op_index": op_idx, "kind": "op_not_dict"})
            continue
        res = op.get("result")
        order = op.get("order")
        if not isinstance(res, dict) or not isinstance(order, dict):
            discrepancies.append({"op_index": op_idx, "kind": "missing_order_or_result"})
            continue
        if res.get("status") != "done":
            discrepancies.append(
                {
                    "op_index": op_idx,
                    "op_id": res.get("op_id"),
                    "kind": "status_not_done",
                    "status": res.get("status"),
                }
            )
            continue
        read = res.get("read")
        if not isinstance(read, dict):
            discrepancies.append({"op_index": op_idx, "kind": "missing_read"})
            continue
        nk = read.get("nk")
        nv = read.get("nv")
        ncol = read.get("ncol")
        ncell = read.get("ncell")
        rows = read.get("rows")
        if (
            not isinstance(nk, list)
            or not isinstance(nv, list)
            or len(nk) != len(nv)
            or ncol != ["y_m", "sea_b"]
            or not isinstance(ncell, list)
            or not is_strict_int(rows)
            or len(ncell) != rows * 2
        ):
            discrepancies.append(
                {
                    "op_index": op_idx,
                    "op_id": res.get("op_id"),
                    "kind": "malformed_read_table",
                }
            )
            continue

        nv_map = dict(zip(nk, nv))
        x0_m = nv_map.get("x0_m")
        z0_m = nv_map.get("z0_m")
        step_m = nv_map.get("step_m")
        sea_lvl = nv_map.get("sea_level_m")
        if (
            not is_finite_number(x0_m)
            or not is_finite_number(z0_m)
            or not is_finite_number(step_m)
            or float(step_m) != STEP_M
        ):
            discrepancies.append(
                {
                    "op_index": op_idx,
                    "op_id": res.get("op_id"),
                    "kind": "bad_op_geometry",
                    "x0_m": x0_m,
                    "z0_m": z0_m,
                    "step_m": step_m,
                }
            )
            continue
        if not is_finite_number(sea_lvl) or float(sea_lvl) != SEA_LEVEL_M:
            discrepancies.append(
                {
                    "op_index": op_idx,
                    "op_id": res.get("op_id"),
                    "kind": "bad_op_sea_level",
                    "sea_level_m": sea_lvl,
                }
            )

        for j in range(rows):
            x_cell = float(x0_m) + j * STEP_M
            z_cell = float(z0_m)
            c_float = (x_cell - x_min) / STEP_M
            r_float = (z_max - z_cell) / STEP_M
            c_idx = round(c_float)
            r_idx = round(r_float)
            if (
                c_float != float(c_idx)
                or r_float != float(r_idx)
                or not (0 <= r_idx < GRID_N and 0 <= c_idx < GRID_N)
            ):
                discrepancies.append(
                    {
                        "op_index": op_idx,
                        "op_id": res.get("op_id"),
                        "j": j,
                        "kind": "cell_out_of_patch_grid",
                        "x_cell": x_cell,
                        "z_cell": z_cell,
                    }
                )
                continue
            key = (r_idx, c_idx)
            if key in seen:
                discrepancies.append(
                    {
                        "op_index": op_idx,
                        "op_id": res.get("op_id"),
                        "r": r_idx,
                        "c": c_idx,
                        "kind": "duplicate_cell_in_patch_row_ops",
                    }
                )
                continue
            seen.add(key)

            y_op_raw = ncell[2 * j]
            sea_op_raw = ncell[2 * j + 1]
            if not is_finite_number(y_op_raw) or not is_finite_number(sea_op_raw):
                discrepancies.append(
                    {
                        "op_index": op_idx,
                        "r": r_idx,
                        "c": c_idx,
                        "kind": "non_numeric_cell_in_patch_row_ops",
                    }
                )
                continue
            raw_cell = raw_grid[key]
            y_op_f32, y_op_bits = f32_value_and_bits(float(y_op_raw))
            if y_op_bits != raw_cell["y_f32_bits"]:
                discrepancies.append(
                    {
                        "op_index": op_idx,
                        "r": r_idx,
                        "c": c_idx,
                        "kind": "patch_row_op_y_f32_mismatch",
                        "raw_f32": raw_cell["y_f32"],
                        "op_f32": y_op_f32,
                        "raw_bits_hex": f"0x{raw_cell['y_f32_bits']:08x}",
                        "op_bits_hex": f"0x{y_op_bits:08x}",
                    }
                )
            exp_sea = 1.0 if raw_cell["y_f32"] <= SEA_LEVEL_M else 0.0
            if float(sea_op_raw) != exp_sea:
                discrepancies.append(
                    {
                        "op_index": op_idx,
                        "r": r_idx,
                        "c": c_idx,
                        "kind": "patch_row_op_sea_mismatch",
                        "expected_sea_b": exp_sea,
                        "op_sea_b": sea_op_raw,
                    }
                )

    if len(seen) != PATCH_CELLS:
        discrepancies.append(
            {
                "kind": "patch_row_ops_incomplete_coverage",
                "covered_cells": len(seen),
                "expected_cells": PATCH_CELLS,
            }
        )

    return {
        "present": True,
        "n_ops": len(ops),
        "covered_cells": len(seen),
        "n_discrepancies": len(discrepancies),
        "discrepancies": discrepancies,
    }


def check_feature_locate_op(
    patch_obj: dict[str, Any],
    world_coast: dict[str, Any],
    cert_coords: dict[str, float] | None,
) -> dict[str, Any]:
    """Optional consistency check against certifying_capture.patches[pid].feature_locate_op."""
    op = patch_obj.get("feature_locate_op")
    if op is None:
        return {"present": False, "n_discrepancies": 0, "discrepancies": []}
    if not isinstance(op, dict):
        return {
            "present": True,
            "n_discrepancies": 1,
            "discrepancies": [{"kind": "feature_locate_op_not_dict"}],
        }
    discrepancies: list[dict[str, Any]] = []
    res = op.get("result")
    read = res.get("read") if isinstance(res, dict) else None
    if not isinstance(res, dict) or not isinstance(read, dict):
        return {
            "present": True,
            "n_discrepancies": 1,
            "discrepancies": [{"kind": "feature_locate_op_malformed"}],
        }
    if res.get("status") != "done":
        discrepancies.append({"kind": "feature_locate_status_not_done", "status": res.get("status")})

    nk = read.get("nk", [])
    nv = read.get("nv", [])
    if not isinstance(nk, list) or not isinstance(nv, list) or len(nk) != len(nv):
        discrepancies.append({"kind": "feature_locate_nk_nv_malformed"})
        return {"present": True, "n_discrepancies": len(discrepancies), "discrepancies": discrepancies}

    nv_map = dict(zip(nk, nv))
    if not world_coast["found"] or cert_coords is None:
        if nv_map.get("srv_feature_found_b") == 1.0:
            discrepancies.append({"kind": "feature_locate_claims_found_but_recompute_failed"})
        return {"present": True, "n_discrepancies": len(discrepancies), "discrepancies": discrepancies}

    if nv_map.get("srv_feature_found_b") != 1.0:
        discrepancies.append(
            {
                "kind": "srv_feature_found_b_mismatch",
                "observed": nv_map.get("srv_feature_found_b"),
                "expected": 1.0,
            }
        )
    if nv_map.get("srv_x_m") != cert_coords["x_m"]:
        discrepancies.append(
            {
                "kind": "srv_x_m_mismatch",
                "observed": nv_map.get("srv_x_m"),
                "expected": cert_coords["x_m"],
            }
        )
    if nv_map.get("srv_z_m") != cert_coords["z_m"]:
        discrepancies.append(
            {
                "kind": "srv_z_m_mismatch",
                "observed": nv_map.get("srv_z_m"),
                "expected": cert_coords["z_m"],
            }
        )

    srv_y = nv_map.get("srv_y_m")
    _, exp_y_bits = f32_value_and_bits(world_coast["y_land_edge_m"])
    if not is_finite_number(srv_y):
        discrepancies.append({"kind": "srv_y_m_non_numeric", "observed": srv_y})
    else:
        srv_y_f32, srv_y_bits = f32_value_and_bits(float(srv_y))
        if srv_y_bits != exp_y_bits:
            discrepancies.append(
                {
                    "kind": "srv_y_m_f32_mismatch",
                    "observed_f32": srv_y_f32,
                    "expected_f32": world_coast["y_land_edge_m"],
                }
            )

    prom = nv_map.get("prominence_m")
    if not is_finite_number(prom):
        discrepancies.append({"kind": "prominence_m_non_numeric", "observed": prom})
    else:
        _, prom_bits = f32_value_and_bits(float(prom))
        _, exp_d1_bits = f32_value_and_bits(world_coast["d1_m"])
        if prom_bits != exp_d1_bits:
            discrepancies.append(
                {
                    "kind": "prominence_m_f32_mismatch",
                    "observed": float(prom),
                    "expected": world_coast["d1_m"],
                }
            )

    ncell = read.get("ncell")
    ncol = read.get("ncol")
    rows = read.get("rows")
    if ncol == ["sx_m", "sz_m", "y_m", "sea_b"] and rows == 2 and isinstance(ncell, list) and len(ncell) == 8:
        expected_rows = [
            (
                cert_coords["land_edge_x_m"],
                cert_coords["land_edge_z_m"],
                world_coast["y_land_edge_m"],
                0.0,
            ),
            (
                cert_coords["sea_edge_x_m"],
                cert_coords["sea_edge_z_m"],
                world_coast["y_sea_edge_m"],
                1.0,
            ),
        ]
        for row_i, (ex_x, ex_z, ex_y, ex_sea) in enumerate(expected_rows):
            base = row_i * 4
            ox, oz, oy, osea = ncell[base : base + 4]
            if ox != ex_x or oz != ex_z or osea != ex_sea:
                discrepancies.append(
                    {
                        "kind": "feature_locate_ncell_coord_or_sea_mismatch",
                        "row": row_i,
                        "observed": [ox, oz, oy, osea],
                        "expected": [ex_x, ex_z, ex_y, ex_sea],
                    }
                )
            elif is_finite_number(oy):
                _, oy_bits = f32_value_and_bits(float(oy))
                _, ex_y_bits = f32_value_and_bits(ex_y)
                if oy_bits != ex_y_bits:
                    discrepancies.append(
                        {
                            "kind": "feature_locate_ncell_y_f32_mismatch",
                            "row": row_i,
                            "observed": float(oy),
                            "expected": ex_y,
                        }
                    )
            else:
                discrepancies.append(
                    {"kind": "feature_locate_ncell_y_non_numeric", "row": row_i}
                )
    else:
        discrepancies.append({"kind": "feature_locate_ncell_malformed"})

    return {
        "present": True,
        "n_discrepancies": len(discrepancies),
        "discrepancies": discrepancies,
    }


def check_top_level_point(
    fixture: dict[str, Any],
    pid: str,
    spec: dict[str, Any],
    world_coast: dict[str, Any],
    cert_coords: dict[str, float] | None,
) -> dict[str, Any]:
    """Cross-check calibration_points / verification_points entry for C2 / V3."""
    list_name = spec["fixture_list"]
    entries = fixture.get(list_name)
    if not isinstance(entries, list):
        return {
            "present": False,
            "list_name": list_name,
            "n_discrepancies": 1,
            "discrepancies": [{"kind": f"missing_list_{list_name}"}],
        }
    match = [e for e in entries if isinstance(e, dict) and e.get("point_id") == pid]
    if len(match) != 1:
        return {
            "present": False,
            "list_name": list_name,
            "n_discrepancies": 1,
            "discrepancies": [
                {"kind": "point_entry_count_mismatch", "count": len(match)}
            ],
        }
    entry = match[0]
    discrepancies: list[dict[str, Any]] = []
    u0, v0 = spec["u0"], spec["v0"]
    exp_roi = expected_roi_px(u0, v0)
    exp_wroi = expected_world_roi_m(u0, v0)

    if entry.get("feature_kind") != spec["feature_kind"]:
        discrepancies.append(
            {
                "kind": "top_level_feature_kind_mismatch",
                "observed": entry.get("feature_kind"),
                "expected": spec["feature_kind"],
            }
        )
    if entry.get("roi_px") != exp_roi:
        discrepancies.append(
            {
                "kind": "top_level_roi_px_mismatch",
                "observed": entry.get("roi_px"),
                "expected": exp_roi,
            }
        )
    if entry.get("world_roi_m") != exp_wroi:
        discrepancies.append(
            {
                "kind": "top_level_world_roi_m_mismatch",
                "observed": entry.get("world_roi_m"),
                "expected": exp_wroi,
            }
        )
    if world_coast["found"] and cert_coords is not None:
        for f_key, c_key in (
            ("certified_u_px", "u_px"),
            ("certified_v_px", "v_px"),
            ("certified_x_m", "x_m"),
            ("certified_z_m", "z_m"),
        ):
            if entry.get(f_key) != cert_coords[c_key]:
                discrepancies.append(
                    {
                        "kind": f"{f_key}_mismatch",
                        "observed": entry.get(f_key),
                        "expected": cert_coords[c_key],
                    }
                )
        cy = entry.get("certified_y_m")
        if not is_finite_number(cy):
            discrepancies.append({"kind": "certified_y_m_non_numeric", "observed": cy})
        else:
            cy_f32, cy_bits = f32_value_and_bits(float(cy))
            _, exp_y_bits = f32_value_and_bits(world_coast["y_land_edge_m"])
            if cy_bits != exp_y_bits:
                discrepancies.append(
                    {
                        "kind": "certified_y_m_f32_mismatch",
                        "observed_f32": cy_f32,
                        "expected_f32": world_coast["y_land_edge_m"],
                    }
                )

    return {
        "present": True,
        "list_name": list_name,
        "n_discrepancies": len(discrepancies),
        "discrepancies": discrepancies,
    }


def write_json_report(out_path: Path, report: dict[str, Any]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    out_path.write_text(text, encoding="utf-8")


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Independent verification of C2 and V3 256-cell patches against "
            "raw samples.json and fixture s_mapa_puntos.json."
        )
    )
    parser.add_argument(
        "--samples",
        default=DEFAULT_SAMPLES,
        help="Path to raw samples.json.",
    )
    parser.add_argument(
        "--fixture",
        default=DEFAULT_FIXTURE,
        help="Path to fixture s_mapa_puntos.json.",
    )
    parser.add_argument(
        "--expected-samples-sha256",
        default=DEFAULT_EXPECTED_SAMPLES_SHA256,
        help=(
            "Expected SHA-256 hex digest of samples.json "
            "(pass empty string '' to skip expected-hash check)."
        ),
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional output path for JSON summary report.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    samples_path = Path(args.samples)
    fixture_path = Path(args.fixture)
    out_path = Path(args.out) if args.out else None

    if out_path is not None:
        resolved_out = out_path.resolve()
        if resolved_out == samples_path.resolve() or resolved_out == fixture_path.resolve():
            print(
                "ERROR: --out must not point to --samples or --fixture.",
                file=sys.stderr,
            )
            return 2

    missing_data: list[str] = []
    global_discrepancies: list[dict[str, Any]] = []

    report: dict[str, Any] = {
        "verifier": "verif_samples256_opus.py",
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inputs": {
            "samples_path": str(samples_path),
            "samples_sha256": None,
            "expected_samples_sha256": args.expected_samples_sha256 or None,
            "samples_sha256_match": None,
            "fixture_path": str(fixture_path),
            "fixture_sha256": None,
        },
        "constants": {
            "world_size_m": WORLD_SIZE_M,
            "step_m": STEP_M,
            "sea_level_m": SEA_LEVEL_M,
            "min_step_d1_m": MIN_STEP_D1_M,
            "min_land_centerline_m": MIN_LAND_CENTERLINE_M,
            "luma_normative_formula": (
                "Brief 4.1(2) L78: 0 if sea_b==1.0 else "
                "min(255, max(1, floor(1.0 + 254.0*(y-y_min)/(y_max-y_min) + 0.5)))"
            ),
            "patch_luma_sha256_serialization": (
                "Brief 4.4(3) L146 & 4.4(4) L151: sha256(bytes(patch_luma_256))"
            ),
        },
        "raw_samples_audit": {},
        "fixture_metadata_checks": {},
        "patches": {},
        "missing_data": missing_data,
        "global_discrepancies": global_discrepancies,
        "exit_code": None,
        "verdict": None,
    }

    def finalize(code: int, verdict: str) -> int:
        report["exit_code"] = code
        report["verdict"] = verdict
        if out_path is not None:
            write_json_report(out_path, report)
        return code

    # 1. Load raw inputs and compute SHA-256
    if not samples_path.is_file():
        missing_data.append(f"samples file not found: {samples_path}")
    if not fixture_path.is_file():
        missing_data.append(f"fixture file not found: {fixture_path}")
    if missing_data:
        for msg in missing_data:
            print(f"MISSING_DATA: {msg}", file=sys.stderr)
        return finalize(2, "MISSING_DATA")

    try:
        samples_bytes = samples_path.read_bytes()
        samples_sha = sha256_bytes(samples_bytes)
        report["inputs"]["samples_sha256"] = samples_sha
        raw_doc = json.loads(samples_bytes.decode("utf-8"))
    except Exception as exc:
        missing_data.append(f"failed to read/parse samples.json: {exc}")
        print(f"MISSING_DATA: {missing_data[-1]}", file=sys.stderr)
        return finalize(2, "MISSING_DATA")

    try:
        fixture_bytes = fixture_path.read_bytes()
        fixture_sha = sha256_bytes(fixture_bytes)
        report["inputs"]["fixture_sha256"] = fixture_sha
        fixture_doc = json.loads(fixture_bytes.decode("utf-8"))
    except Exception as exc:
        missing_data.append(f"failed to read/parse fixture JSON: {exc}")
        print(f"MISSING_DATA: {missing_data[-1]}", file=sys.stderr)
        return finalize(2, "MISSING_DATA")

    if args.expected_samples_sha256:
        sha_match = samples_sha.lower() == args.expected_samples_sha256.lower()
        report["inputs"]["samples_sha256_match"] = sha_match
        if not sha_match:
            global_discrepancies.append(
                {
                    "kind": "samples_sha256_mismatch",
                    "observed": samples_sha,
                    "expected": args.expected_samples_sha256,
                }
            )

    # 2. Validate raw samples.json and reconstruct 16x16 grids
    if not isinstance(raw_doc, dict) or not isinstance(raw_doc.get("samples"), list):
        missing_data.append("samples.json missing top-level 'samples' list")
        print(f"MISSING_DATA: {missing_data[-1]}", file=sys.stderr)
        return finalize(2, "MISSING_DATA")

    raw_samples: list[Any] = raw_doc["samples"]
    if len(raw_samples) != EXPECTED_TOTAL_SAMPLES:
        global_discrepancies.append(
            {
                "kind": "total_samples_count_mismatch",
                "observed": len(raw_samples),
                "expected": EXPECTED_TOTAL_SAMPLES,
            }
        )

    raw_grids: dict[str, dict[tuple[int, int], dict[str, Any]]] = {
        pid: {} for pid in PATCH_SPECS
    }
    geom_discrepancies_by_patch: dict[str, list[dict[str, Any]]] = {
        pid: [] for pid in PATCH_SPECS
    }
    status_discrepancies_by_patch: dict[str, list[dict[str, Any]]] = {
        pid: [] for pid in PATCH_SPECS
    }
    seen_op_ids: set[str] = set()
    duplicate_op_ids: list[str] = []
    unexpected_entries: list[dict[str, Any]] = []

    for idx_s, entry in enumerate(raw_samples):
        if not isinstance(entry, dict):
            missing_data.append(f"samples[{idx_s}] is not a JSON object")
            continue
        label = entry.get("label")
        if not isinstance(label, dict):
            missing_data.append(f"samples[{idx_s}] missing 'label' object")
            continue
        pid = label.get("point")
        if pid not in PATCH_SPECS:
            unexpected_entries.append({"index": idx_s, "point": pid, "id": entry.get("id")})
            continue

        spec = PATCH_SPECS[pid]
        r = label.get("r")
        c = label.get("c")
        u0_lbl = label.get("u0")
        v0_lbl = label.get("v0")
        kind_lbl = label.get("kind")

        if not is_strict_int(r) or not is_strict_int(c) or not (0 <= r < GRID_N and 0 <= c < GRID_N):
            geom_discrepancies_by_patch[pid].append(
                {"index": idx_s, "id": entry.get("id"), "kind": "invalid_rc", "r": r, "c": c}
            )
            continue

        exp_id = f"{pid}:r{r:02d}c{c:02d}"
        if entry.get("id") != exp_id:
            geom_discrepancies_by_patch[pid].append(
                {
                    "r": r,
                    "c": c,
                    "kind": "sample_id_mismatch",
                    "observed": entry.get("id"),
                    "expected": exp_id,
                }
            )
        if kind_lbl != "patch":
            geom_discrepancies_by_patch[pid].append(
                {"r": r, "c": c, "kind": "label_kind_mismatch", "observed": kind_lbl}
            )
        if u0_lbl != spec["u0"] or v0_lbl != spec["v0"]:
            geom_discrepancies_by_patch[pid].append(
                {
                    "r": r,
                    "c": c,
                    "kind": "label_u0_v0_mismatch",
                    "observed": [u0_lbl, v0_lbl],
                    "expected": [spec["u0"], spec["v0"]],
                }
            )

        op_id = entry.get("op_id")
        if not isinstance(op_id, str) or not op_id:
            status_discrepancies_by_patch[pid].append(
                {"r": r, "c": c, "kind": "missing_op_id"}
            )
        elif op_id in seen_op_ids:
            duplicate_op_ids.append(op_id)
        else:
            seen_op_ids.add(op_id)

        status = entry.get("status")
        if status != "done":
            status_discrepancies_by_patch[pid].append(
                {"r": r, "c": c, "kind": "status_not_done", "status": status}
            )

        x_val = entry.get("x")
        z_val = entry.get("z")
        y_val = entry.get("y")
        if not is_finite_number(x_val) or not is_finite_number(z_val) or not is_finite_number(y_val):
            missing_data.append(f"{pid}:r{r:02d}c{c:02d} has missing/non-finite x, y, or z")
            continue

        x_f = float(x_val)
        z_f = float(z_val)
        y_f = float(y_val)
        exp_x, exp_z = expected_world_coords(spec["u0"], spec["v0"], r, c)
        if x_f != exp_x or z_f != exp_z:
            geom_discrepancies_by_patch[pid].append(
                {
                    "r": r,
                    "c": c,
                    "kind": "coord_xz_mismatch",
                    "observed": [x_f, z_f],
                    "expected": [exp_x, exp_z],
                    "delta": [x_f - exp_x, z_f - exp_z],
                }
            )

        try:
            y_f32, y_f32_bits = f32_value_and_bits(y_f)
        except OverflowError:
            missing_data.append(f"{pid}:r{r:02d}c{c:02d} y overflows float32: {y_f}")
            continue

        key = (r, c)
        if key in raw_grids[pid]:
            geom_discrepancies_by_patch[pid].append(
                {"r": r, "c": c, "kind": "duplicate_rc_in_raw_samples"}
            )
            continue

        raw_grids[pid][key] = {
            "r": r,
            "c": c,
            "x": x_f,
            "z": z_f,
            "y_raw": y_f,
            "y_f32": y_f32,
            "y_f32_bits": y_f32_bits,
            "status": status,
            "op_id": op_id,
        }

    if unexpected_entries:
        global_discrepancies.append(
            {
                "kind": "unexpected_point_entries_in_samples",
                "count": len(unexpected_entries),
                "examples": unexpected_entries[:10],
            }
        )
    if duplicate_op_ids:
        global_discrepancies.append(
            {
                "kind": "duplicate_op_ids_in_samples",
                "count": len(duplicate_op_ids),
                "examples": duplicate_op_ids[:10],
            }
        )

    for pid in PATCH_SPECS:
        if len(raw_grids[pid]) < PATCH_CELLS:
            missing_cells = [
                [r, c]
                for r in range(GRID_N)
                for c in range(GRID_N)
                if (r, c) not in raw_grids[pid]
            ]
            missing_data.append(
                f"raw samples for {pid} incomplete: {len(raw_grids[pid])}/{PATCH_CELLS} "
                f"(first missing: {missing_cells[:5]})"
            )

    report["raw_samples_audit"] = {
        "n_total_entries": len(raw_samples),
        "n_unique_op_ids": len(seen_op_ids),
        "n_duplicate_op_ids": len(duplicate_op_ids),
        "n_unexpected_entries": len(unexpected_entries),
        "cells_per_patch": {pid: len(raw_grids[pid]) for pid in PATCH_SPECS},
    }

    # 3. Validate fixture containers and metadata
    if not isinstance(fixture_doc, dict):
        missing_data.append("fixture root is not a JSON object")
        print("MISSING_DATA: fixture root is not a JSON object", file=sys.stderr)
        return finalize(2, "MISSING_DATA")

    cert_cap = fixture_doc.get("certifying_capture")
    if not isinstance(cert_cap, dict):
        missing_data.append("fixture missing 'certifying_capture' object")
    patches_obj = cert_cap.get("patches") if isinstance(cert_cap, dict) else None
    if not isinstance(patches_obj, dict):
        missing_data.append("fixture missing 'certifying_capture.patches' object")
    glr = cert_cap.get("global_luma_range") if isinstance(cert_cap, dict) else None
    if (
        not isinstance(glr, dict)
        or not is_finite_number(glr.get("y_min_m"))
        or not is_finite_number(glr.get("y_max_m"))
    ):
        missing_data.append(
            "fixture missing numeric 'certifying_capture.global_luma_range.{y_min_m,y_max_m}'"
        )

    if missing_data:
        for msg in missing_data:
            print(f"MISSING_DATA: {msg}", file=sys.stderr)
        return finalize(2, "MISSING_DATA")

    assert isinstance(cert_cap, dict)
    assert isinstance(patches_obj, dict)
    assert isinstance(glr, dict)

    y_min_m = float(glr["y_min_m"])
    y_max_m = float(glr["y_max_m"])
    if y_max_m <= y_min_m:
        missing_data.append(
            f"degenerate global_luma_range: y_min_m={y_min_m}, y_max_m={y_max_m}"
        )
        print(f"MISSING_DATA: {missing_data[-1]}", file=sys.stderr)
        return finalize(2, "MISSING_DATA")

    # Check sea_level_m and derived_from.samples_sha256 in fixture
    sea_level_checks = {
        "fixture.sea_level_m": fixture_doc.get("sea_level_m"),
        "accreditation.sea_level_m": (
            fixture_doc.get("accreditation", {}).get("sea_level_m")
            if isinstance(fixture_doc.get("accreditation"), dict)
            else None
        ),
        "certifying_capture.sea_level_m": cert_cap.get("sea_level_m"),
    }
    for k_name, v_lvl in sea_level_checks.items():
        if not is_finite_number(v_lvl) or float(v_lvl) != SEA_LEVEL_M:
            global_discrepancies.append(
                {
                    "kind": "sea_level_m_mismatch",
                    "field": k_name,
                    "observed": v_lvl,
                    "expected": SEA_LEVEL_M,
                }
            )

    derived_from = cert_cap.get("derived_from")
    derived_sha = (
        derived_from.get("samples_sha256")
        if isinstance(derived_from, dict)
        else None
    )
    if derived_sha is not None and derived_sha.lower() != samples_sha.lower():
        global_discrepancies.append(
            {
                "kind": "fixture_derived_from_samples_sha256_mismatch",
                "fixture_derived_from_sha256": derived_sha,
                "actual_samples_sha256": samples_sha,
            }
        )

    report["fixture_metadata_checks"] = {
        "global_luma_range": {"y_min_m": y_min_m, "y_max_m": y_max_m},
        "sea_level_checks": sea_level_checks,
        "derived_from_samples_sha256": derived_sha,
        "derived_from_samples_sha256_match": (
            None if derived_sha is None else (derived_sha.lower() == samples_sha.lower())
        ),
    }

    # 4. Per-patch verification for C2 and V3
    for pid, spec in PATCH_SPECS.items():
        u0 = spec["u0"]
        v0 = spec["v0"]
        feature_kind = spec["feature_kind"]
        patch_obj = patches_obj.get(pid)
        if not isinstance(patch_obj, dict):
            missing_data.append(f"fixture missing certifying_capture.patches.{pid}")
            continue

        fix_samples_256 = patch_obj.get("samples_256")
        fix_luma_256 = patch_obj.get("patch_luma_256")
        fix_luma_sha = patch_obj.get("patch_luma_sha256")
        fix_roi_px = patch_obj.get("roi_px")
        fix_world_roi_m = patch_obj.get("world_roi_m")

        patch_missing: list[str] = []
        if not isinstance(fix_samples_256, list) or len(fix_samples_256) < PATCH_CELLS:
            patch_missing.append(
                f"{pid}: samples_256 missing or len < {PATCH_CELLS}"
            )
        if not isinstance(fix_luma_256, list) or len(fix_luma_256) < PATCH_CELLS:
            patch_missing.append(
                f"{pid}: patch_luma_256 missing or len < {PATCH_CELLS}"
            )
        if not isinstance(fix_luma_sha, str) or not fix_luma_sha:
            patch_missing.append(f"{pid}: patch_luma_sha256 missing")
        if not isinstance(fix_roi_px, list):
            patch_missing.append(f"{pid}: roi_px missing")
        if not isinstance(fix_world_roi_m, list):
            patch_missing.append(f"{pid}: world_roi_m missing")

        if patch_missing:
            missing_data.extend(patch_missing)
            continue

        geom_diffs = list(geom_discrepancies_by_patch[pid])
        status_diffs = list(status_discrepancies_by_patch[pid])

        if len(fix_samples_256) != PATCH_CELLS:
            geom_diffs.append(
                {
                    "kind": "samples_256_len_mismatch",
                    "observed": len(fix_samples_256),
                    "expected": PATCH_CELLS,
                }
            )
        if len(fix_luma_256) != PATCH_CELLS:
            geom_diffs.append(
                {
                    "kind": "patch_luma_256_len_mismatch",
                    "observed": len(fix_luma_256),
                    "expected": PATCH_CELLS,
                }
            )

        exp_roi = expected_roi_px(u0, v0)
        exp_wroi = expected_world_roi_m(u0, v0)
        if fix_roi_px != exp_roi:
            geom_diffs.append(
                {
                    "kind": "patch_roi_px_mismatch",
                    "observed": fix_roi_px,
                    "expected": exp_roi,
                }
            )
        if fix_world_roi_m != exp_wroi:
            geom_diffs.append(
                {
                    "kind": "patch_world_roi_m_mismatch",
                    "observed": fix_world_roi_m,
                    "expected": exp_wroi,
                }
            )
        if patch_obj.get("feature_kind") != feature_kind:
            geom_diffs.append(
                {
                    "kind": "patch_feature_kind_mismatch",
                    "observed": patch_obj.get("feature_kind"),
                    "expected": feature_kind,
                }
            )

        y_f32_diffs: list[dict[str, Any]] = []
        y_f64_only_diffs = 0
        sea_diffs: list[dict[str, Any]] = []
        luma_brief_diffs: list[dict[str, Any]] = []
        luma_hyp_sea_diffs = 0
        luma_hyp_land_diffs = 0
        luma_hyp_examples: list[dict[str, Any]] = []
        near_sea_level_cells: list[dict[str, Any]] = []

        recomputed_luma_256: list[int] = []
        recomputed_sea_grid: list[list[float]] = [
            [0.0] * GRID_N for _ in range(GRID_N)
        ]
        raw_y_f32_grid: list[list[float]] = [
            [0.0] * GRID_N for _ in range(GRID_N)
        ]
        recomputed_luma_grid: list[list[int]] = [
            [0] * GRID_N for _ in range(GRID_N)
        ]
        fixture_luma_grid: list[list[int]] = [
            [0] * GRID_N for _ in range(GRID_N)
        ]
        fixture_luma_all_valid_bytes = True

        for r in range(GRID_N):
            for c in range(GRID_N):
                flat_idx = r * GRID_N + c
                raw_cell = raw_grids[pid][(r, c)]
                raw_y = raw_cell["y_raw"]
                raw_f32 = raw_cell["y_f32"]
                raw_bits = raw_cell["y_f32_bits"]
                raw_y_f32_grid[r][c] = raw_f32

                pair = fix_samples_256[flat_idx]
                if not isinstance(pair, list) or len(pair) != 2:
                    missing_data.append(
                        f"{pid}: samples_256[{flat_idx}] (r={r},c={c}) is not a 2-element pair"
                    )
                    continue
                fix_y_raw, fix_sea_raw = pair[0], pair[1]
                if not is_finite_number(fix_y_raw) or not is_finite_number(fix_sea_raw):
                    missing_data.append(
                        f"{pid}: samples_256[{flat_idx}] (r={r},c={c}) has non-finite values"
                    )
                    continue

                fix_y = float(fix_y_raw)
                fix_sea = float(fix_sea_raw)
                fix_f32, fix_bits = f32_value_and_bits(fix_y)

                # (b) Exact float32 bit comparison
                if raw_bits != fix_bits:
                    y_f32_diffs.append(
                        {
                            "r": r,
                            "c": c,
                            "idx": flat_idx,
                            "raw_y_f64": raw_y,
                            "fixture_y_f64": fix_y,
                            "raw_f32": raw_f32,
                            "fixture_f32": fix_f32,
                            "raw_bits_hex": f"0x{raw_bits:08x}",
                            "fixture_bits_hex": f"0x{fix_bits:08x}",
                            "ulp_diff": f32_ulp_diff(raw_bits, fix_bits),
                            "abs_diff": abs(raw_f32 - fix_f32),
                        }
                    )
                elif raw_y != fix_y:
                    y_f64_only_diffs += 1

                # (c) sea_b = (y_f32 <= 1.0)
                exp_sea = 1.0 if raw_f32 <= SEA_LEVEL_M else 0.0
                recomputed_sea_grid[r][c] = exp_sea
                if abs(raw_f32 - SEA_LEVEL_M) <= 0.05:
                    near_sea_level_cells.append(
                        {
                            "r": r,
                            "c": c,
                            "y_f32": raw_f32,
                            "sea_b": exp_sea,
                            "delta_from_1m": raw_f32 - SEA_LEVEL_M,
                        }
                    )
                if fix_sea != exp_sea:
                    sea_diffs.append(
                        {
                            "r": r,
                            "c": c,
                            "idx": flat_idx,
                            "raw_f32": raw_f32,
                            "expected_sea_b": exp_sea,
                            "fixture_sea_b": fix_sea,
                        }
                    )

                # (d) Luma comparison: normative Brief 4.1(2) vs fixture, plus prompt hypothesis diagnostic
                exp_luma = luma_brief(raw_f32, exp_sea, y_min_m, y_max_m)
                alt_luma_bankers = luma_brief_bankers(raw_f32, exp_sea, y_min_m, y_max_m)
                alt_luma_f64 = luma_brief(raw_y, exp_sea, y_min_m, y_max_m)
                hyp_luma = luma_prompt_hypothesis(raw_f32, y_min_m, y_max_m)

                recomputed_luma_256.append(exp_luma)
                recomputed_luma_grid[r][c] = exp_luma

                fix_luma = fix_luma_256[flat_idx]
                if not is_strict_int(fix_luma) or not (0 <= fix_luma <= 255):
                    fixture_luma_all_valid_bytes = False
                    luma_brief_diffs.append(
                        {
                            "r": r,
                            "c": c,
                            "idx": flat_idx,
                            "kind": "invalid_luma_byte",
                            "fixture_luma": fix_luma,
                            "brief_luma": exp_luma,
                        }
                    )
                    continue

                fixture_luma_grid[r][c] = fix_luma
                if fix_luma != exp_luma:
                    luma_brief_diffs.append(
                        {
                            "r": r,
                            "c": c,
                            "idx": flat_idx,
                            "y_f32": raw_f32,
                            "sea_b": exp_sea,
                            "fixture_luma": fix_luma,
                            "brief_luma": exp_luma,
                            "alt_brief_bankers_round": alt_luma_bankers,
                            "alt_brief_f64": alt_luma_f64,
                            "alt_prompt_hypothesis": hyp_luma,
                        }
                    )

                if fix_luma != hyp_luma:
                    if exp_sea == 1.0:
                        luma_hyp_sea_diffs += 1
                    else:
                        luma_hyp_land_diffs += 1
                    if len(luma_hyp_examples) < 10:
                        luma_hyp_examples.append(
                            {
                                "r": r,
                                "c": c,
                                "idx": flat_idx,
                                "y_f32": raw_f32,
                                "sea_b": exp_sea,
                                "fixture_luma": fix_luma,
                                "brief_luma": exp_luma,
                                "prompt_hypothesis_luma": hyp_luma,
                            }
                        )

        # (d2) patch_luma_sha256 check (Brief 4.4(3): sha256(bytes(patch_luma_256)))
        sha_recomputed = (
            sha256_bytes(bytes(recomputed_luma_256))
            if len(recomputed_luma_256) == PATCH_CELLS
            else None
        )
        sha_fixture_luma = (
            sha256_bytes(bytes(fix_luma_256[:PATCH_CELLS]))
            if fixture_luma_all_valid_bytes and len(fix_luma_256) >= PATCH_CELLS
            else None
        )
        luma_sha_match_fixture = (
            sha_fixture_luma is not None
            and sha_fixture_luma.lower() == fix_luma_sha.lower()
        )
        luma_sha_match_recomputed = (
            sha_recomputed is not None
            and sha_recomputed.lower() == fix_luma_sha.lower()
        )
        luma_sha_ok = luma_sha_match_fixture and luma_sha_match_recomputed

        # (e) Centerline coast rule (16 samples: c=8 for coast_ns, r=8 for coast_ew)
        centerline_cells: list[dict[str, Any]] = []
        line_y_f32: list[float] = []
        line_sea_b: list[float] = []
        line_luma_recomp: list[int] = []
        line_luma_fix: list[int] = []

        for k in range(GRID_N):
            r_k, c_k = (k, 8) if feature_kind == "coast_ns" else (8, k)
            raw_cell = raw_grids[pid][(r_k, c_k)]
            yk = raw_y_f32_grid[r_k][c_k]
            sk = recomputed_sea_grid[r_k][c_k]
            lk_rec = recomputed_luma_grid[r_k][c_k]
            lk_fix = fixture_luma_grid[r_k][c_k]
            line_y_f32.append(yk)
            line_sea_b.append(sk)
            line_luma_recomp.append(lk_rec)
            line_luma_fix.append(lk_fix)
            centerline_cells.append(
                {
                    "k": k,
                    "r": r_k,
                    "c": c_k,
                    "x_m": raw_cell["x"],
                    "z_m": raw_cell["z"],
                    "y_f32_m": yk,
                    "sea_b": sk,
                    "luma_recomputed": lk_rec,
                    "luma_fixture": lk_fix,
                }
            )

        world_coast = detect_coast_world(line_y_f32, line_sea_b, SEA_LEVEL_M)
        img_coast_recomp = detect_coast_image(line_luma_recomp)
        img_coast_fix = detect_coast_image(line_luma_fix)

        cert_coords = (
            certified_coords_from_k_star(u0, v0, feature_kind, world_coast["k_star"])
            if world_coast["found"]
            else None
        )

        centerline_rule_ok = (
            world_coast["rule_ok"]
            and img_coast_recomp["found"]
            and img_coast_fix["found"]
            and img_coast_recomp["k_star"] == world_coast["k_star"]
            and img_coast_fix["k_star"] == world_coast["k_star"]
        )

        # Cross-checks against auxiliary fixture sections
        row_ops_check = check_patch_row_ops(patch_obj, u0, v0, raw_grids[pid])
        loc_op_check = check_feature_locate_op(patch_obj, world_coast, cert_coords)
        top_pt_check = check_top_level_point(
            fixture_doc, pid, spec, world_coast, cert_coords
        )

        aux_discrepancies = (
            row_ops_check["n_discrepancies"]
            + loc_op_check["n_discrepancies"]
            + top_pt_check["n_discrepancies"]
        )

        patch_total_discrepancies = (
            len(geom_diffs)
            + len(status_diffs)
            + len(y_f32_diffs)
            + len(sea_diffs)
            + len(luma_brief_diffs)
            + (0 if luma_sha_ok else 1)
            + (0 if centerline_rule_ok else 1)
            + aux_discrepancies
        )

        report["patches"][pid] = {
            "feature_kind": feature_kind,
            "expected_u0_v0": [u0, v0],
            "expected_roi_px": exp_roi,
            "expected_world_roi_m": exp_wroi,
            "n_cells": len(raw_grids[pid]),
            "counts": {
                "geometry_discrepancies": len(geom_diffs),
                "status_discrepancies": len(status_diffs),
                "y_f32_bit_discrepancies": len(y_f32_diffs),
                "y_f64_only_diff_info": y_f64_only_diffs,
                "sea_b_discrepancies": len(sea_diffs),
                "luma_brief_discrepancies": len(luma_brief_diffs),
                "luma_sha256_ok": luma_sha_ok,
                "centerline_rule_ok": centerline_rule_ok,
                "aux_fixture_discrepancies": aux_discrepancies,
                "total_discrepancies": patch_total_discrepancies,
            },
            "luma_sha256": {
                "fixture_declared": fix_luma_sha,
                "sha256_bytes_fixture_luma": sha_fixture_luma,
                "sha256_bytes_recomputed_luma": sha_recomputed,
                "match_fixture_luma": luma_sha_match_fixture,
                "match_recomputed_luma": luma_sha_match_recomputed,
            },
            "luma_prompt_hypothesis_diagnostic": {
                "formula": "round(255 * (clamp(y, y_min, y_max) - y_min) / (y_max - y_min))",
                "disagreements_on_sea_cells": luma_hyp_sea_diffs,
                "disagreements_on_land_cells": luma_hyp_land_diffs,
                "total_disagreements": luma_hyp_sea_diffs + luma_hyp_land_diffs,
                "examples": luma_hyp_examples,
            },
            "centerline": {
                "axis": "c=8, r=0..15" if feature_kind == "coast_ns" else "r=8, c=0..15",
                "world_detector": world_coast,
                "image_detector_recomputed": img_coast_recomp,
                "image_detector_fixture": img_coast_fix,
                "reconstructed_certified_coords": cert_coords,
                "samples_16": centerline_cells,
            },
            "near_sea_level_cells_within_5cm": near_sea_level_cells,
            "auxiliary_checks": {
                "patch_row_ops": row_ops_check,
                "feature_locate_op": loc_op_check,
                "top_level_point": top_pt_check,
            },
            "discrepancies": {
                "geometry": geom_diffs,
                "status": status_diffs,
                "y_f32": y_f32_diffs,
                "sea_b": sea_diffs,
                "luma_brief": luma_brief_diffs,
            },
        }

    # 5. Compute final exit code
    if missing_data:
        exit_code = 2
        verdict = "MISSING_DATA"
    else:
        total_patch_disc = sum(
            p["counts"]["total_discrepancies"] for p in report["patches"].values()
        )
        total_disc = len(global_discrepancies) + total_patch_disc
        if total_disc > 0 or len(report["patches"]) != len(PATCH_SPECS):
            exit_code = 1
            verdict = "FAIL"
        else:
            exit_code = 0
            verdict = "PASS"

    # 6. Print concise summary table and key diagnostics
    print("=== VERIFICADOR INDEPENDIENTE C2 / V3 (verif_samples256_opus.py) ===")
    print(f"samples : {samples_path}")
    print(
        f"  sha256: {report['inputs']['samples_sha256']} "
        f"(expected match={report['inputs']['samples_sha256_match']})"
    )
    print(f"fixture : {fixture_path}")
    print(f"  sha256: {report['inputs']['fixture_sha256']}")
    print(
        f"luma_range: y_min_m={y_min_m}, y_max_m={y_max_m} | "
        f"luma_formula=Brief 4.1(2) | luma_sha=sha256(bytes(patch_luma_256))"
    )
    print()

    header = (
        f"{'Patch':<6} {'Kind':<9} {'Cells':>5} {'Geom':>5} {'Stat':>5} "
        f"{'Y_f32':>5} {'SeaB':>5} {'Luma':>5} {'LSha':>5} {'Aux':>5} "
        f"{'k*':>3} {'y[k*-1]':>9} {'D1':>8} {'MinLand':>8} {'Rule':>5}"
    )
    print(header)
    print("-" * len(header))
    for pid in PATCH_SPECS:
        p = report["patches"].get(pid)
        if not p:
            print(f"{pid:<6} MISSING")
            continue
        cnt = p["counts"]
        wc = p["centerline"]["world_detector"]
        k_str = str(wc["k_star"]) if wc["k_star"] is not None else "-"
        yk_str = f"{wc['y_land_edge_m']:.6f}" if wc["y_land_edge_m"] is not None else "-"
        d1_str = f"{wc['d1_m']:.6f}" if wc["d1_m"] is not None else "-"
        ml_str = f"{wc['min_land_y_m']:.6f}" if wc["min_land_y_m"] is not None else "-"
        print(
            f"{pid:<6} {p['feature_kind']:<9} {p['n_cells']:>5} "
            f"{cnt['geometry_discrepancies']:>5} {cnt['status_discrepancies']:>5} "
            f"{cnt['y_f32_bit_discrepancies']:>5} {cnt['sea_b_discrepancies']:>5} "
            f"{cnt['luma_brief_discrepancies']:>5} "
            f"{('OK' if cnt['luma_sha256_ok'] else 'FAIL'):>5} "
            f"{cnt['aux_fixture_discrepancies']:>5} "
            f"{k_str:>3} {yk_str:>9} {d1_str:>8} {ml_str:>8} "
            f"{('OK' if cnt['centerline_rule_ok'] else 'FAIL'):>5}"
        )

    print()
    for pid in PATCH_SPECS:
        p = report["patches"].get(pid)
        if not p:
            continue
        diag = p["luma_prompt_hypothesis_diagnostic"]
        wc = p["centerline"]["world_detector"]
        print(
            f"[{pid}] diag_hipotesis_luma_prompt: "
            f"{diag['total_disagreements']}/256 desacuerdos "
            f"(mar={diag['disagreements_on_sea_cells']}, tierra={diag['disagreements_on_land_cells']})"
        )
        print(
            f"[{pid}] centerline ({p['centerline']['axis']}): "
            f"sea_b={wc['sea_b_pattern']} max_sea_y={wc['max_sea_y_m']} "
            f"sea_en_(0.80,1.00]={len(wc['sea_indices_in_080_100'])}"
        )
        if p["counts"]["y_f64_only_diff_info"] > 0:
            print(
                f"[{pid}] info: {p['counts']['y_f64_only_diff_info']} celdas difieren solo en float64 (identicas en float32)"
            )
        for d_name, d_list in p["discrepancies"].items():
            if d_list:
                print(f"[{pid}] DISCREPANCIAS {d_name} ({len(d_list)}): {d_list[:3]}")

    if global_discrepancies:
        print(f"\nGLOBAL DISCREPANCIES ({len(global_discrepancies)}):")
        for gd in global_discrepancies:
            print(f"  - {gd}")

    if missing_data:
        print(f"\nMISSING DATA ({len(missing_data)}):")
        for md in missing_data:
            print(f"  - {md}")

    print(f"\nVERDICT: {verdict} (exit {exit_code})")
    if out_path is not None:
        print(f"JSON report written to: {out_path}")

    return finalize(exit_code, verdict)


if __name__ == "__main__":
    sys.exit(main())
