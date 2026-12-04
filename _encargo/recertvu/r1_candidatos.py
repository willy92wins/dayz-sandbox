"""R1: propone candidatos de costa natural para V1/V2 y mide su superficie.

Objetivo (fix2): medir en una partida real de solo servidor, SIN sello y sin
tocar el oraculo, `terrain_y`, `road_y`, `ray_hit_b`, `hit_y` y
`elevated == (road_y - terrain_y > 0.25) or (ray_hit_b == 1 and hit_y - terrain_y > 0.25)`
para una lista de candidatos de costa natural.  V1/V2 deben acabar en suelo no
elevado antes de recertificar.

Criterio de costa (mismo que `_encargo/r18/gen_fixture_r18.py` y el oraculo):
  * `coast_ns`: una unica transicion tierra->mar a lo largo de z en la linea
    central (columna 8 de un parche 16x16); `coast_ew`: la misma transicion a lo
    largo de x (fila 8).
  * k* (indice de la primera celda de mar) unico; 3 <= k* <= 13.
  * `prominence_m = yland - 1.0 >= 0.20` (mar si y <= 1.0 m).

Uso offline (generar candidatos desde un bridge.jsonl real que contenga las
lecturas `map_world_read` de la rejilla 32x32 de 480 m):

  C:\\Python314\\python.exe _encargo\\fix2\\r1_candidatos.py gen \\
      --bridge <bridge.jsonl> --out _encargo/fix2/r1_candidatos.json

  Por defecto usa la evidencia b473de4; si no existe, cae a la rejilla real
  disponible en `_encargo/r13/ref/evidence_smapa_20261128/run/samples/bridge.jsonl`
  (se declara `source` en la salida: son alturas de rejilla 480 m, NO la medida
  final a 3.75 m).

Uso en la partida real (modo `diag` del runner, `DSBX_QA_MAPA_DIAG=1`):
  `qa/s_mapa_run.py` emite, por cada candidato, 32 lecturas `patch_row` 16x16 a
  3.75 m, un `map_feature_locate` (mode=calibrate) y `map_place_ground` en el
  centro y en +-2 celdas a lo largo de la normal a la costa, y vuelca
  `samples/diag_r1.jsonl` (lineas `patch` y `place`).  Despues:

  C:\\Python314\\python.exe _encargo\\diag\\r1_candidatos.py measure \\
      --diag <evidence>/diag/samples/diag_r1.jsonl \\
      --candidates _encargo/diag/r1_candidatos.json \\
      --markdown <evidence>/diag_r1.md

`measure --diag` NO inventa nada: lee las lecturas reales.  Un candidato sin
parche o sin las 5 colocaciones se marca no certificable.  `--bridge` conserva
el modo antiguo (solo colocaciones, sin k*).

Este script no modifica el oraculo, la fixture, el runner ni ningun mutante.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
if str(QA) not in sys.path:
    sys.path.insert(0, str(QA))

import s_mapa_eval  # noqa: E402
import wire  # noqa: E402

DEFAULT_BRIDGE = Path(
    r"C:\tmp\dsbx-m1-noche\dia_res\smapa_b473de4_p1_portatil\smapa_scam_partida_b473de4_20261129T144247Z\bridge.jsonl"
)
FALLBACK_BRIDGE = ROOT / "_encargo" / "r13" / "ref" / "evidence_smapa_20261128" / "run" / "samples" / "bridge.jsonl"
SEA_CLASS_M = 1.0
STEP_M = 3.75
GRID_STEP_M = 480.0
WORLD_M = 15360.0
PATCH_CELLS = 16
COAST_K_MIN = 3
COAST_K_MAX = 13
PROM_MIN_M = 0.20
CENTRAL_LAND_MIN_M = 1.20
DIAG_NORMAL_OFFSETS = (-2, -1, 0, 1, 2)
MAX_LAND_Y_M = 8.0
MIN_SEP_M = 500.0
KEEP_REFS = ("C1", "C2", "C3", "V1", "V2", "V3")


def _read_rows(path: Path) -> list[dict]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _grid_from_bridge(rows: list[dict]) -> tuple[dict[tuple[int, int], float], dict, int]:
    """Reconstruye la rejilla 32x32 (480 m) de las lecturas grid_row."""
    ygrid: dict[tuple[int, int], float] = {}
    meta = {}
    n_rows_ops = 0
    for row in rows:
        if row.get("ev") != "result" or not isinstance(row.get("result"), dict):
            continue
        if row["result"].get("status") != "done":
            continue
        try:
            u = wire.unpack_payload(row["result"]["read"])
        except ValueError:
            continue
        if u["str"].get("mode_id") != "grid_row":
            continue
        num = u["num"]
        x0 = float(num["x0_m"])
        z0 = float(num["z0_m"])
        step = float(num["step_m"])
        row_n = int(round(float(num["row_n"])))
        cols = u.get("ncol") or []
        if "y_m" not in cols:
            continue
        yi = cols.index("y_m")
        n_rows_ops += 1
        for k, cell in enumerate(u.get("rows") or []):
            y = float(cell[cols[yi]])
            c = int(round((x0 + k * step) / step))
            ygrid[(row_n, c)] = y
        meta = {"x0_m": x0, "z0_m": z0, "step_m": step, "world_size_m": float(num.get("world_size_m", WORLD_M))}
    return ygrid, meta, n_rows_ops


def _ref_centers(fx: dict) -> list[tuple[float, float, str]]:
    out = []
    for key in ("calibration_points", "verification_points"):
        for p in fx.get(key) or []:
            if p.get("point_id") in KEEP_REFS:
                out.append((float(p["certified_x_m"]), float(p["certified_z_m"]), p["point_id"]))
    return out


def _snap_patch(cx: float, cz: float) -> tuple[list[int], list[float]]:
    """Parche 16x16 de 3.75 m centrado lo mas cerca posible de (cx, cz)."""
    u0 = int(round((cx - 30.0) / STEP_M))
    v0 = int(round((WORLD_M - (cz + 30.0)) / STEP_M))
    u0 = max(0, min(4096 - PATCH_CELLS, u0))
    v0 = max(0, min(4096 - PATCH_CELLS, v0))
    roi_px = [u0, v0, u0 + PATCH_CELLS - 1, v0 + PATCH_CELLS - 1]
    world_roi = [
        STEP_M * float(u0),
        WORLD_M - STEP_M * float(v0 + PATCH_CELLS - 1),
        STEP_M * float(u0 + PATCH_CELLS - 1),
        WORLD_M - STEP_M * float(v0),
    ]
    return roi_px, world_roi


def _sea(y: float) -> bool:
    return float(y) <= SEA_CLASS_M


def _candidates_from_grid(ygrid: dict[tuple[int, int], float], meta: dict, fx: dict) -> list[dict]:
    if not ygrid:
        return []
    n = int(round(float(meta.get("world_size_m", WORLD_M)) / GRID_STEP_M))
    step = float(meta.get("step_m", GRID_STEP_M))
    refs = _ref_centers(fx)
    cands: list[dict] = []

    def add(kind: str, cx: float, cz: float, yland: float, k_star: int, detail: str) -> None:
        if not (0.0 <= cx <= WORLD_M and 0.0 <= cz <= WORLD_M):
            return
        if yland > MAX_LAND_Y_M:
            return
        prom = yland - SEA_CLASS_M
        if prom < PROM_MIN_M:
            return
        for rx, rz, rid in refs:
            if math.hypot(cx - rx, cz - rz) < MIN_SEP_M:
                return
        for other in cands:
            if math.hypot(cx - other["center_x_m"], cz - other["center_z_m"]) < MIN_SEP_M:
                return
        roi_px, world_roi = _snap_patch(cx, cz)
        if kind == "coast_ns":
            k_local = int(round((world_roi[3] - cz) / STEP_M))
        else:
            k_local = int(round((cx - world_roi[0]) / STEP_M))
        cands.append(
            {
                "point_id": "",
                "feature_kind": kind,
                "center_x_m": round(cx, 3),
                "center_z_m": round(cz, 3),
                "roi_px": roi_px,
                "world_roi_m": world_roi,
                "coarse_land_y_m": round(yland, 3),
                "coarse_prominence_m": round(prom, 3),
                "expected_k_star": k_local,
                "source_detail": detail,
            }
        )

    # coast_ns: columna fija, transicion tierra (norte, r menor) -> mar (sur).
    for c in range(n):
        col = [_sea(ygrid.get((r, c), 0.0)) for r in range(n)]
        transitions = [r for r in range(1, n) if not col[r - 1] and col[r]]
        if len(transitions) != 1:
            continue
        r_cross = transitions[0]
        if not (COAST_K_MIN <= r_cross <= COAST_K_MAX + (n - PATCH_CELLS)):
            pass
        yland = float(ygrid.get((r_cross - 1, c), 0.0))
        cx = c * step
        cz = WORLD_M - (r_cross - 0.5) * step
        add("coast_ns", cx, cz, yland, r_cross, "grid_row col=%d r_cross=%d" % (c, r_cross))

    # coast_ew: fila fija, transicion tierra (oeste, c menor) -> mar (este).
    for r in range(n):
        line = [_sea(ygrid.get((r, c), 0.0)) for c in range(n)]
        transitions = [c for c in range(1, n) if not line[c - 1] and line[c]]
        if len(transitions) != 1:
            continue
        c_cross = transitions[0]
        yland = float(ygrid.get((r, c_cross - 1), 0.0))
        cx = (c_cross - 0.5) * step
        cz = WORLD_M - r * step
        add("coast_ew", cx, cz, yland, c_cross, "grid_row r=%d c_cross=%d" % (r, c_cross))

    cands.sort(key=lambda d: (d["coarse_land_y_m"], -d["coarse_prominence_m"]))
    for i, cand in enumerate(cands[:12], start=1):
        cand["point_id"] = "R1A%02d" % i
    return cands[:12]


def _place_args(cand: dict) -> dict:
    return wire.pack_payload(
        scalars_str={"point_id": cand["point_id"], "class_id": "Barrel_Green"},
        scalars_num={"req_x_m": float(cand["center_x_m"]), "req_z_m": float(cand["center_z_m"])},
    )


def cmd_gen(args: argparse.Namespace) -> int:
    bridge = Path(args.bridge) if args.bridge else DEFAULT_BRIDGE
    source = str(bridge)
    if not bridge.is_file():
        if not FALLBACK_BRIDGE.is_file():
            print(
                json.dumps(
                    {
                        "ok": False,
                        "error": "missing_grid_bridge",
                        "bridge": source,
                        "fallback": str(FALLBACK_BRIDGE),
                        "pendiente": "una corrida diag real con map_world_read grid_row (32x32 a 480 m)",
                    },
                    indent=2,
                )
            )
            return 2
        bridge = FALLBACK_BRIDGE
        source = str(bridge) + " (fallback: rejilla real, no b473de4)"
    fx = s_mapa_eval._load_frozen_fixture() or {}
    ygrid, meta, n_ops = _grid_from_bridge(_read_rows(bridge))
    cands = _candidates_from_grid(ygrid, meta, fx)
    out = {
        "ok": bool(cands),
        "source_bridge": source,
        "grid_ops_n": n_ops,
        "grid_step_m": meta.get("step_m"),
        "criterion": {
            "coast_k": [COAST_K_MIN, COAST_K_MAX],
            "prominence_min_m": PROM_MIN_M,
            "max_land_y_m": MAX_LAND_Y_M,
            "sea_class_m": SEA_CLASS_M,
            "min_sep_from_certified_m": MIN_SEP_M,
        },
        "note": (
            "coarse_* sale de la rejilla de 480 m; terrain_y/road_y/ray_hit_b/hit_y "
            "son PENDIENTES de medir a 3.75 m con map_place_ground en la partida real"
        ),
        "candidates": cands,
    }
    text = json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if cands else 1


def _result_payloads(rows: list[dict]) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    for row in rows:
        if row.get("ev") != "result" or not isinstance(row.get("result"), dict):
            continue
        if row["result"].get("status") != "done":
            continue
        try:
            u = wire.unpack_payload(row["result"]["read"])
        except ValueError:
            continue
        pid = u["str"].get("point_id", "")
        if "seq_pre_n" in u["num"]:
            out[(pid, "place")] = u
        elif "srv_x_m" in u["num"]:
            out[(pid, "locate")] = u
    return out


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _finite(value):
    try:
        out = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _analyse_patch(line: dict | None) -> dict:
    """k* unico, tierra/prominencia/mar de la linea central del parche 16x16."""
    res = {
        "patch_present": line is not None,
        "k_star": None,
        "k_star_candidates": [],
        "central_land_min": None,
        "sea_max": None,
        "land_y_m": None,
        "prominence_m": None,
        "patch_ok": False,
        "patch_reasons": [],
    }
    if line is None:
        res["patch_reasons"].append("patch_missing")
        return res
    if line.get("read_status") != "done":
        res["patch_reasons"].append("patch_read_error:%s" % (line.get("read_error") or line.get("read_status")))
    rows = line.get("rows")
    if not isinstance(rows, list) or len(rows) != PATCH_CELLS:
        res["patch_reasons"].append("patch_shape_invalid")
        return res
    grid = []
    for row in rows:
        if not isinstance(row, list) or len(row) != PATCH_CELLS:
            res["patch_reasons"].append("patch_shape_invalid")
            return res
        vals = []
        for cell in row:
            if not isinstance(cell, (list, tuple)) or not cell:
                res["patch_reasons"].append("patch_cell_invalid")
                return res
            y = _finite(cell[0])
            if y is None:
                res["patch_reasons"].append("patch_cell_not_finite")
                return res
            vals.append(y)
        grid.append(vals)
    kind = line.get("feature_kind")
    if kind == "coast_ns":
        line_y = [grid[r][8] for r in range(PATCH_CELLS)]
    elif kind == "coast_ew":
        line_y = [grid[8][c] for c in range(PATCH_CELLS)]
    else:
        res["patch_reasons"].append("feature_kind_unknown")
        return res
    k_cands = [
        k
        for k in range(COAST_K_MIN, COAST_K_MAX + 1)
        if all(line_y[t] > SEA_CLASS_M for t in range(k))
        and all(line_y[t] <= SEA_CLASS_M for t in range(k, PATCH_CELLS))
    ]
    res["k_star_candidates"] = k_cands
    if len(k_cands) != 1:
        res["patch_reasons"].append("k_star_not_unique")
        return res
    k = k_cands[0]
    land = line_y[:k]
    sea = line_y[k:]
    res["k_star"] = k
    res["central_land_min"] = min(land)
    res["sea_max"] = max(sea)
    res["land_y_m"] = line_y[k - 1]
    res["prominence_m"] = line_y[k - 1] - SEA_CLASS_M
    reasons = []
    if res["central_land_min"] < CENTRAL_LAND_MIN_M:
        reasons.append("central_land_below_1.20")
    if res["sea_max"] > SEA_CLASS_M:
        reasons.append("sea_above_1.0")
    if res["prominence_m"] < PROM_MIN_M:
        reasons.append("prominence_below_0.20")
    res["patch_reasons"] = reasons
    res["patch_ok"] = not reasons
    return res


def _analyse_places(place_lines: list[dict]) -> dict:
    by_offset = {}
    for line in place_lines:
        offset = line.get("offset_cells")
        if isinstance(offset, int) and not isinstance(offset, bool):
            by_offset[offset] = line
    missing = [o for o in DIAG_NORMAL_OFFSETS if o not in by_offset]
    rejected = [
        {"offset_cells": o, "reason": by_offset[o].get("reason") or by_offset[o].get("result")}
        for o in DIAG_NORMAL_OFFSETS
        if o in by_offset and by_offset[o].get("result") != "placed"
    ]
    elevated = [o for o in DIAG_NORMAL_OFFSETS if o in by_offset and by_offset[o].get("elevated") is True]
    return {
        "place_n": len(place_lines),
        "missing_offsets": missing,
        "rejected": rejected,
        "elevated_offsets": elevated,
        "placed_all": not missing and not rejected,
        "elevated_any": bool(elevated),
    }


def _measure_row(cand: dict, patch_line: dict | None, place_lines: list[dict]) -> dict:
    patch = _analyse_patch(patch_line)
    places = _analyse_places(place_lines)
    locate = (patch_line or {}).get("locate") or {}
    reasons = []
    if not patch["patch_present"]:
        reasons.append("patch_missing")
    reasons.extend(patch["patch_reasons"])
    if places["place_n"] == 0:
        reasons.append("no_placements")
    if places["missing_offsets"]:
        reasons.append("missing_offsets:%s" % ",".join("%+d" % o for o in places["missing_offsets"]))
    if places["rejected"]:
        reasons.append("not_all_placed")
    if places["elevated_any"]:
        reasons.append("elevated_any")
    if not cand.get("point_id"):
        reasons.append("candidate_without_id")
    return {
        "point_id": cand.get("point_id"),
        "feature_kind": cand.get("feature_kind"),
        "center_x_m": cand.get("center_x_m"),
        "center_z_m": cand.get("center_z_m"),
        "measured": bool(patch["patch_present"] or places["place_n"]),
        "locate_decision_id": locate.get("decision_id"),
        "locate_status": locate.get("status"),
        "expected_k_star": cand.get("expected_k_star"),
        "k_star": patch["k_star"],
        "k_star_candidates": patch["k_star_candidates"],
        "central_land_min": patch["central_land_min"],
        "sea_max": patch["sea_max"],
        "land_y_m": patch["land_y_m"],
        "prominence_m": patch["prominence_m"],
        "patch_ok": patch["patch_ok"],
        "place_n": places["place_n"],
        "missing_offsets": places["missing_offsets"],
        "rejected_offsets": places["rejected"],
        "placed_all": places["placed_all"],
        "elevated_any": places["elevated_any"],
        "verdict": "no" if reasons else "certificable",
        "reasons": reasons,
    }


def _fmt(value, digits=3):
    if value is None:
        return "-"
    return ("%." + str(digits) + "f") % float(value)


def _markdown_table(rows: list[dict]) -> str:
    head = (
        "| point_id | kind | x_m | z_m | k* | land_min | sea_max | prom | placed_all | elevated_any | verdict |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|\n"
    )
    out = [head]
    for r in rows:
        out.append(
            "| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |\n"
            % (
                r["point_id"],
                r["feature_kind"],
                _fmt(r["center_x_m"], 1),
                _fmt(r["center_z_m"], 1),
                "?" if r["k_star"] is None else str(r["k_star"]),
                _fmt(r["central_land_min"]),
                _fmt(r["sea_max"]),
                _fmt(r["prominence_m"]),
                "si" if r["placed_all"] else "no",
                "si" if r["elevated_any"] else "no",
                r["verdict"],
            )
        )
    return "".join(out)


def _cmd_measure_diag(args: argparse.Namespace) -> int:
    diag_path = Path(args.diag)
    if not diag_path.is_file():
        print(json.dumps({"ok": False, "error": "missing_diag", "diag": str(diag_path)}, indent=2))
        return 2
    cands = json.loads(Path(args.candidates).read_text(encoding="utf-8")).get("candidates") or []
    patch_by = {}
    places_by: dict[str, list[dict]] = {}
    for line in _read_jsonl(diag_path):
        cid = line.get("candidate") or line.get("point_id")
        if line.get("kind") == "patch":
            patch_by[cid] = line
        elif line.get("kind") == "place":
            places_by.setdefault(cid, []).append(line)
    rows = [_measure_row(cand, patch_by.get(cand.get("point_id")), places_by.get(cand.get("point_id"), [])) for cand in cands]
    certificable_n = sum(1 for r in rows if r["verdict"] == "certificable")
    markdown = _markdown_table(rows)
    out = {
        "ok": True,
        "diag": str(diag_path),
        "candidates": str(args.candidates),
        "summary": {
            "candidates_n": len(rows),
            "certificable_n": certificable_n,
            "not_certificable_n": len(rows) - certificable_n,
            "criterion": {
                "coast_k": [COAST_K_MIN, COAST_K_MAX],
                "central_land_min_m": CENTRAL_LAND_MIN_M,
                "sea_class_m": SEA_CLASS_M,
                "prominence_min_m": PROM_MIN_M,
                "normal_offsets_cells": list(DIAG_NORMAL_OFFSETS),
            },
        },
        "rows": rows,
        "markdown": markdown,
    }
    print(json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False))
    if getattr(args, "markdown", ""):
        Path(args.markdown).write_text(markdown + "\n", encoding="utf-8", newline="\n")
    return 0


def cmd_measure(args: argparse.Namespace) -> int:
    if getattr(args, "diag", ""):
        return _cmd_measure_diag(args)
    bridge = Path(args.bridge)
    if not bridge.is_file():
        print(json.dumps({"ok": False, "error": "missing_bridge", "bridge": str(bridge)}, indent=2))
        return 2
    cands = json.loads(Path(args.candidates).read_text(encoding="utf-8")).get("candidates") or []
    payloads = _result_payloads(_read_rows(bridge))
    table = []
    for cand in cands:
        pid = cand["point_id"]
        place = payloads.get((pid, "place"))
        row = {
            "point_id": pid,
            "feature_kind": cand.get("feature_kind"),
            "center_x_m": cand.get("center_x_m"),
            "center_z_m": cand.get("center_z_m"),
            "measured": place is not None,
        }
        if place is not None:
            terrain = float(place["num"].get("terrain_y_m", 0.0))
            road = float(place["num"].get("road_y_m", terrain))
            ray_b = float(place["num"].get("ray_hit_b", 0.0))
            hit = float(place["num"].get("hit_y_m", 0.0))
            row.update(
                {
                    "terrain_y_m": terrain,
                    "road_y_m": road,
                    "ray_hit_b": ray_b,
                    "hit_y_m": hit,
                    "elevated": bool((road - terrain > 0.25) or (ray_b == 1.0 and hit - terrain > 0.25)),
                    "decision_id": place["str"].get("decision_id"),
                    "reject_reason_id": place["str"].get("reject_reason_id"),
                }
            )
        table.append(row)
    print(json.dumps({"ok": True, "bridge": str(bridge), "rows": table}, indent=2, sort_keys=True, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="R1 candidatos de costa natural (V1/V2)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen", help="propone 8-12 candidatos desde una rejilla real")
    g.add_argument("--bridge", default="")
    g.add_argument("--out", default="")
    g.set_defaults(func=cmd_gen)
    m = sub.add_parser("measure", help="mide terrain/road/ray/hit de un bridge diag real")
    m.add_argument("--bridge", default="")
    m.add_argument("--diag", default="")
    m.add_argument("--candidates", required=True)
    m.add_argument("--markdown", default="")
    m.set_defaults(func=cmd_measure)
    args = ap.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
