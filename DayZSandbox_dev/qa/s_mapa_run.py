"""Runner S-mapa: lecturas, raster, calibracion, colocacion y negativas."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import struct
import tempfile
import zlib
from pathlib import Path

import f03_common
from f03_common import PartContext, issue_one
import gate_core
import s_mapa_eval
import s_mapa_mutants
import wire

SPIKE_ID = "S-mapa"


def raster_cell_or_reason(cell: dict) -> tuple[tuple[float, float] | None, str | None]:
    """Altura/sea_b de una celda raster; error -> (None, motivo) sin lanzar."""
    try:
        yv, yerr = s_mapa_eval.normalize_height(cell.get("y_m"))
    except (OverflowError, ValueError, TypeError):
        return None, "height_outside_float32"
    if yv is None or yerr is not None:
        return None, yerr or "height_outside_float32"
    sb_raw = cell.get("sea_b")
    if isinstance(sb_raw, bool) or not isinstance(sb_raw, (int, float)):
        return None, "height_outside_float32"
    try:
        sb = float(sb_raw)
    except (OverflowError, ValueError):
        return None, "height_outside_float32"
    if not math.isfinite(sb):
        return None, "height_outside_float32"
    return (yv, sb), None


def unpack_raster_payload(raw) -> tuple[dict | None, str | None]:
    try:
        return wire.unpack_payload(raw), None
    except (ValueError, OverflowError, TypeError, KeyError):
        return None, "height_outside_float32"
QA_DIR = Path(__file__).resolve().parent
REPO_ROOT = QA_DIR.parent.parent
FIXTURE_PATH = QA_DIR / "fixtures" / "s_mapa_puntos.json"
WORLD_SIZE = 15360.0
STEP_PX = 3.75
PNG_W = 4096
PNG_H = 4096
CAL_IDS = ("C1", "C2", "C3")
VER_IDS = ("V1", "V2", "V3")
PATCH_IDS = ("C1", "C2", "C3", "V1", "V2", "V3")
ALL_STEPS = (
    "world_and_relief_read",
    "calibrate_C1_C3",
    "verify_and_place_V1_V3",
    "place_ground_P_GROUND",
    "neg_inverted_axis",
    "neg_out_of_map",
    "neg_bridge",
    "neg_roof",
)
DIAG_ENV = "DSBX_QA_MAPA_DIAG"
DIAG_CANDIDATES_ENV = "DSBX_QA_MAPA_DIAG_CANDIDATES"
DIAG_PART_NAME = "diag"
DIAG_NORMAL_OFFSETS = (-2, -1, 0, 1, 2)
DIAG_SEA_CLASS_M = 1.0


def _env_flag(name):
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def _diag_activo():
    """Modo diag Ronda 1: solo servidor, sin sello y sin parte de evidencia M1."""
    return _env_flag(DIAG_ENV)


def _diag_candidates_path():
    raw = os.environ.get(DIAG_CANDIDATES_ENV, "").strip()
    if raw:
        return Path(raw)
    return REPO_ROOT / "_encargo" / "recertvu" / "r1_candidatos.json"


def _load_diag_candidates():
    path = _diag_candidates_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data.get("candidates") or []), path


def _fases_activas():
    raw = os.environ.get("DSBX_QA_FASES", "").strip()
    if not raw:
        return None
    return {p.strip() for p in raw.split(",") if p.strip()}


def _want(fases, name):
    return fases is None or name in fases


def fixture_luma_range_reason(fixture):
    """None si el rango es valido (ancho >= 1,0); si no, invalid_global_luma_range."""
    luma_range = (fixture.get("certifying_capture") or {}).get("global_luma_range") or {}
    y_min_raw = luma_range.get("y_min_m") if isinstance(luma_range, dict) else None
    y_max_raw = luma_range.get("y_max_m") if isinstance(luma_range, dict) else None
    if (
        not s_mapa_eval._is_finite_num(y_min_raw)
        or not s_mapa_eval._is_finite_num(y_max_raw)
        or not (float(y_min_raw) < float(y_max_raw))
        or (float(y_max_raw) - float(y_min_raw) < 1.0)
    ):
        return "invalid_global_luma_range"
    return None


def png_luma_range(land, fixture):
    """Rango del PNG de partida: tierra observada, no el global_luma_range r7."""
    return s_mapa_eval.relief_luma_range(land)


def _load_fixture():
    frozen = s_mapa_eval._load_frozen_fixture()
    if isinstance(frozen, dict):
        return frozen
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def _materialize_fixture(fixture):
    # La captura certificadora conserva hello/sello/HEAD historicos (run derivado).
    # No se pisan con la corrida actual; el evaluador exige igualdad con la fixture
    # congelada en esos campos.
    cert = fixture["certifying_capture"]
    cert_text = json.dumps(cert, indent=2, sort_keys=True)
    live = Path(tempfile.gettempdir()) / "dsbx_s_mapa_live_fixture.json"
    live.write_text(_canonical_json(fixture), encoding="utf-8", newline="\n")
    os.environ["DSBX_QA_MAP_FIXTURE"] = str(live)
    return cert_text


def _canonical_json(obj):
    return json.dumps(obj, indent=2, sort_keys=True) + "\n"


def _sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_png_gray(path: Path, rows: list[bytes]) -> None:
    raw = bytearray()
    for row in rows:
        raw.append(0)
        raw.extend(row)
    compressed = zlib.compress(bytes(raw), 9)

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", PNG_W, PNG_H, 8, 0, 0, 0, 0)
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", compressed) + chunk(b"IEND", b"")
    path.write_bytes(out)


def _pack_world(mode, x0, z0, step, row_n, chunk_n=8):
    return wire.pack_payload(
        scalars_str={"mode_id": mode},
        scalars_num={"x0_m": x0, "z0_m": z0, "step_m": step, "row_n": float(row_n), "chunk_n": float(chunk_n)},
    )


def _pack_locate(point_id, kind, mode, roi, req=None):
    nums = {"x_min_m": roi[0], "z_min_m": roi[1], "x_max_m": roi[2], "z_max_m": roi[3]}
    if req is not None:
        nums["req_x_m"] = req[0]
        nums["req_z_m"] = req[1]
    return wire.pack_payload(
        scalars_str={"point_id": point_id, "feature_kind": kind, "mode_id": mode},
        scalars_num=nums,
    )


def _pack_place(point_id, x, z, class_id="Barrel_Green"):
    return wire.pack_payload(
        scalars_str={"point_id": point_id, "class_id": class_id},
        scalars_num={"req_x_m": x, "req_z_m": z},
    )


def _pts_by_id(fixture, key):
    return {p["point_id"]: p for p in fixture[key]}


def _record_step(ctx, name, op_ids, t0, extra=None):
    t1 = ctx.bridge.now_ms()
    row = {
        "step": name,
        "op_ids": list(op_ids),
        "t_start_h_ms": t0,
        "t_end_h_ms": t1,
        "elapsed_h_ms": t1 - t0,
    }
    if extra:
        row.update(extra)
    ctx.record_scenario(row)


def _mutant_name(part_name):
    if part_name.startswith("mut-"):
        return part_name[4:]
    return ""


def _diag_float(value):
    try:
        out = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _diag_patch_rows(ctx, cand, cand_idx):
    """Lecturas patch_row 16x16 a 3.75 m; devuelve filas y, sea_b y los op_ids."""
    roi = [int(v) for v in cand["roi_px"]]
    rows = [[None] * 16 for _ in range(16)]
    op_ids = []
    error = None
    for r in range(16):
        z0 = WORLD_SIZE - STEP_PX * (roi[1] + r)
        row_n = cand_idx * 16 + r
        for half in (0, 8):
            x0 = STEP_PX * (roi[0] + half)
            out = issue_one(ctx, "server", "map_world_read", _pack_world("patch_row", x0, z0, STEP_PX, row_n))
            op_ids.append(out.op_id)
            if out.status != "done":
                error = error or (out.status + (":" + out.reason if out.reason else ""))
                continue
            payload_rows = out.payload.get("rows") or []
            if len(payload_rows) != 8:
                error = error or "patch_row_shape"
                continue
            for k, cell in enumerate(payload_rows):
                y = _diag_float(cell.get("y_m"))
                sb = _diag_float(cell.get("sea_b"))
                if y is None or sb is None:
                    error = error or "patch_cell_not_finite"
                    continue
                rows[r][half + k] = [y, sb]
    return rows, op_ids, error


def _diag_locate(ctx, cand):
    out = issue_one(
        ctx,
        "server",
        "map_feature_locate",
        _pack_locate(cand["point_id"], cand["feature_kind"], "calibrate", cand["world_roi_m"]),
    )
    num = out.payload.get("num", {}) if out.status == "done" else {}
    sstr = out.payload.get("str", {}) if out.status == "done" else {}
    return {
        "op_id": out.op_id,
        "status": out.status,
        "op_reason": out.reason,
        "decision_id": sstr.get("decision_id", ""),
        "reject_reason_id": sstr.get("reject_reason_id", ""),
        "srv_feature_found_b": num.get("srv_feature_found_b"),
        "srv_x_m": num.get("srv_x_m"),
        "srv_y_m": num.get("srv_y_m"),
        "srv_z_m": num.get("srv_z_m"),
        "prominence_m": num.get("prominence_m"),
    }


def _diag_place_line(ctx, cand, offset_cells, writer):
    axis = "z" if cand.get("feature_kind") == "coast_ns" else "x"
    cx = float(cand["center_x_m"])
    cz = float(cand["center_z_m"])
    offset_m = float(offset_cells) * STEP_PX
    if axis == "z":
        req_x, req_z = cx, cz + offset_m
    else:
        req_x, req_z = cx + offset_m, cz
    req_id = "%s#%+d" % (cand["point_id"], int(offset_cells))
    out = issue_one(ctx, "server", "map_place_ground", _pack_place(req_id, req_x, req_z))
    num = out.payload.get("num", {}) if out.status == "done" else {}
    sstr = out.payload.get("str", {}) if out.status == "done" else {}
    terrain = _diag_float(num.get("terrain_y_m"))
    road = _diag_float(num.get("road_y_m"))
    ray_b = _diag_float(num.get("ray_hit_b"))
    hit = _diag_float(num.get("hit_y_m"))
    if terrain is None or road is None or ray_b is None or hit is None:
        elevated = None
    else:
        elevated = bool((road - terrain > 0.25) or (ray_b == 1.0 and hit - terrain > 0.25))
    decision = sstr.get("decision_id", "")
    reason = sstr.get("reject_reason_id", "")
    if out.status != "done":
        result = "rejected"
        reason = out.reason or out.status
    else:
        result = "placed" if decision == "placed" else "rejected"
    line = {
        "schema": "dsbx.smapa.diag.r1.v1",
        "kind": "place",
        "candidate": cand["point_id"],
        "point_id": req_id,
        "feature_kind": cand.get("feature_kind"),
        "axis": axis,
        "offset_cells": int(offset_cells),
        "offset_m": offset_m,
        "center_x_m": cx,
        "center_z_m": cz,
        "req_x_m": req_x,
        "req_z_m": req_z,
        "op_id": out.op_id,
        "status": out.status,
        "op_reason": out.reason,
        "decision_id": decision,
        "result": result,
        "reason": reason,
        "terrain_y_m": terrain,
        "road_y_m": road,
        "ray_hit_b": ray_b,
        "hit_y_m": hit,
        "elevated": elevated,
    }
    for key in ("frame", "delete_frame_n", "post_frame_n", "diag_del_wait_n", "post_count_n"):
        if key in num:
            line[key] = num[key]
    if "diag_del_trace_s" in sstr:
        line["diag_del_trace_s"] = sstr["diag_del_trace_s"]
    writer(line)
    return line


def _run_diag(ctx):
    """Ronda 1: mide los candidatos de r1_candidatos.json sin evaluar el oraculo."""
    candidates, cand_path = _load_diag_candidates()
    diag_path = ctx.samples_dir / "diag_r1.jsonl"
    all_ids = []
    placements_n = 0
    patch_reads_n = 0
    t0 = ctx.bridge.now_ms()

    with diag_path.open("w", encoding="utf-8", newline="\n") as fh:
        def writer(line):
            fh.write(json.dumps(line, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n")
            fh.flush()

        for cand_idx, cand in enumerate(candidates):
            rows, patch_ids, patch_error = _diag_patch_rows(ctx, cand, cand_idx)
            all_ids.extend(patch_ids)
            patch_reads_n += len(patch_ids)
            locate = _diag_locate(ctx, cand)
            all_ids.append(locate["op_id"])
            writer(
                {
                    "schema": "dsbx.smapa.diag.r1.v1",
                    "kind": "patch",
                    "candidate": cand["point_id"],
                    "point_id": cand["point_id"],
                    "feature_kind": cand.get("feature_kind"),
                    "center_x_m": float(cand["center_x_m"]),
                    "center_z_m": float(cand["center_z_m"]),
                    "roi_px": [int(v) for v in cand["roi_px"]],
                    "world_roi_m": [float(v) for v in cand["world_roi_m"]],
                    "expected_k_star": cand.get("expected_k_star"),
                    "step_px_m": STEP_PX,
                    "sea_class_m": DIAG_SEA_CLASS_M,
                    "rows": rows,
                    "op_ids": patch_ids,
                    "read_status": "error" if patch_error else "done",
                    "read_error": patch_error,
                    "locate": locate,
                }
            )
            for offset in DIAG_NORMAL_OFFSETS:
                line = _diag_place_line(ctx, cand, offset, writer)
                all_ids.append(line["op_id"])
                placements_n += 1

    _record_step(
        ctx,
        "diag_r1",
        all_ids,
        t0,
        extra={
            "diag_candidates": str(cand_path),
            "diag_relpath": "samples/diag_r1.jsonl",
            "candidates_n": len(candidates),
            "patch_reads_n": patch_reads_n,
            "placements_n": placements_n,
        },
    )
    metrics = {
        "candidates_n": len(candidates),
        "patch_reads_n": patch_reads_n,
        "placements_n": placements_n,
        "diag_candidates": str(cand_path),
        "diag_relpath": "samples/diag_r1.jsonl",
    }
    return gate_core.make_verdict(SPIKE_ID, 2, metrics=metrics, reasons=["diag_mode_no_evidence"])


def _mark_part_diag(part_dir):
    path = Path(part_dir) / "part.json"
    data = {}
    try:
        if path.is_file():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
    except (OSError, ValueError):
        data = {}
    data["mode"] = "diag"
    data["counts_as_evidence"] = False
    data["diag_r1_relpath"] = "samples/diag_r1.jsonl"
    gate_core.write_json(path, data)


def _run_diag_part(args, base_dir, argv):
    """Parte diag: solo servidor, sin sello y con veredicto no-PASA explicito."""
    diag_args = copy.copy(args)
    diag_args.both = False
    fixture = _load_fixture()
    _materialize_fixture(fixture)
    part_dir = Path(base_dir) / DIAG_PART_NAME
    verdict = None
    with PartContext(
        base_dir=Path(base_dir),
        part_name=DIAG_PART_NAME,
        spike_id=SPIKE_ID,
        args=diag_args,
        argv=argv,
        repo_root=REPO_ROOT,
    ) as ctx:
        if ctx.startup_reason:
            verdict = gate_core.make_verdict(SPIKE_ID, 2, reasons=[ctx.startup_reason])
        else:
            ctx.samples_dir.mkdir(parents=True, exist_ok=True)
            (ctx.samples_dir / "s_mapa_certifying_capture.json").write_text(
                _canonical_json(fixture["certifying_capture"]), encoding="utf-8", newline="\n"
            )
            verdict = _run_diag(ctx)
        ctx.finalize_manifest()
    _mark_part_diag(part_dir)
    gate_core.write_json(part_dir / "verdict.json", verdict)
    return verdict


def run_part(args, base_dir, argv, part_name):
    if _diag_activo():
        return _run_diag_part(args, base_dir, argv)
    fases = _fases_activas()
    fixture = _load_fixture()
    cal = _pts_by_id(fixture, "calibration_points")
    ver = _pts_by_id(fixture, "verification_points")
    place = _pts_by_id(fixture, "placement_points")
    mutant = _mutant_name(part_name)
    luma_early = fixture_luma_range_reason(fixture)
    cert_text = _materialize_fixture(fixture)
    with PartContext(
        base_dir=Path(base_dir),
        part_name=part_name,
        spike_id=SPIKE_ID,
        args=args,
        argv=argv,
        repo_root=REPO_ROOT,
    ) as ctx:
        if ctx.startup_reason:
            verdict = gate_core.make_verdict(SPIKE_ID, 2, reasons=[ctx.startup_reason])
            gate_core.write_json(ctx.part_dir / "verdict.json", verdict)
            return verdict
        if luma_early is not None:
            ctx.finalize_manifest()
            verdict = gate_core.make_verdict(SPIKE_ID, 2, reasons=[luma_early])
            gate_core.write_json(ctx.part_dir / "verdict.json", verdict)
            return verdict
        samples = ctx.samples_dir
        samples.mkdir(parents=True, exist_ok=True)
        (samples / "s_mapa_certifying_capture.json").write_text(cert_text, encoding="utf-8", newline="\n")
        (samples / "s_mapa_puntos.json").write_text(_canonical_json(fixture), encoding="utf-8", newline="\n")
        state_path = ctx.part_dir / "fase_state.json"
        state = {}
        if state_path.is_file():
            try:
                state = json.loads(state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}

        grid_ids = []
        patch_ids = []
        if _want(fases, "world_and_relief_read"):
            def _raster_inconclusive(reason: str):
                ctx.finalize_manifest()
                verdict = gate_core.make_verdict(SPIKE_ID, 2, reasons=[reason])
                gate_core.write_json(ctx.part_dir / "verdict.json", verdict)
                return verdict

            def _issue_raster(*a, **k):
                try:
                    return issue_one(*a, **k), None
                except (OverflowError, ValueError, TypeError):
                    return None, "height_outside_float32"

            t0 = ctx.bridge.now_ms()
            for r in range(32):
                z0 = WORLD_SIZE - 480.0 * r
                for k in range(4):
                    x0 = 480.0 * (k * 8)
                    out, rerr = _issue_raster(ctx, "server", "map_world_read", _pack_world("grid_row", x0, z0, 480.0, r))
                    if out is None:
                        return _raster_inconclusive(rerr or "height_outside_float32")
                    grid_ids.append(out.op_id)
            for p_idx, pid in enumerate(PATCH_IDS):
                pt = cal.get(pid) or ver[pid]
                roi = pt["roi_px"]
                for r in range(16):
                    z0 = WORLD_SIZE - STEP_PX * (roi[1] + r)
                    row_n = p_idx * 16 + r
                    for half in (0, 8):
                        x0 = STEP_PX * (roi[0] + half)
                        out, rerr = _issue_raster(
                            ctx, "server", "map_world_read", _pack_world("patch_row", x0, z0, STEP_PX, row_n)
                        )
                        if out is None:
                            return _raster_inconclusive(rerr or "height_outside_float32")
                        patch_ids.append(out.op_id)
            land = []
            grid_samples = {}
            patch_samples = {}
            ops_by_id = {}
            for oid in grid_ids + patch_ids:
                pass
            from f03_common import read_jsonl

            try:
                bridge_rows = read_jsonl(samples / "bridge.jsonl")
            except (OverflowError, ValueError, TypeError):
                return _raster_inconclusive("height_outside_float32")
            results = {}
            for row in bridge_rows:
                if row.get("ev") == "result" and isinstance(row.get("result"), dict):
                    results[row["result"].get("op_id")] = row["result"]

            for idx, oid in enumerate(grid_ids):
                res = results[oid]
                u, uerr = unpack_raster_payload(res["read"])
                if u is None:
                    return _raster_inconclusive(uerr or "height_outside_float32")
                r_g = idx // 4
                c0 = (idx % 4) * 8
                for k, cell in enumerate(u["rows"]):
                    pair, err = raster_cell_or_reason(cell)
                    if pair is None:
                        return _raster_inconclusive(err or "height_outside_float32")
                    yv, sb = pair
                    grid_samples[(r_g, c0 + k)] = (yv, sb)
                    if sb == 0.0:
                        land.append(yv)
            for idx, oid in enumerate(patch_ids):
                res = results[oid]
                u, uerr = unpack_raster_payload(res["read"])
                if u is None:
                    return _raster_inconclusive(uerr or "height_outside_float32")
                p_idx = idx // 32
                rem = idx % 32
                r_loc = rem // 2
                c0 = (rem % 2) * 8
                for k, cell in enumerate(u["rows"]):
                    pair, err = raster_cell_or_reason(cell)
                    if pair is None:
                        return _raster_inconclusive(err or "height_outside_float32")
                    yv, sb = pair
                    patch_samples[(p_idx, r_loc, c0 + k)] = (yv, sb)
                    if sb == 0.0:
                        land.append(yv)
            luma_err = fixture_luma_range_reason(fixture)
            if luma_err is not None:
                ctx.finalize_manifest()
                verdict = gate_core.make_verdict(SPIKE_ID, 2, reasons=[luma_err])
                gate_core.write_json(ctx.part_dir / "verdict.json", verdict)
                return verdict
            rng_obs, rel_err = png_luma_range(land, fixture)
            if rel_err is not None or rng_obs is None:
                ctx.finalize_manifest()
                verdict = gate_core.make_verdict(SPIKE_ID, 2, reasons=[rel_err or "degenerate_relief_range"])
                gate_core.write_json(ctx.part_dir / "verdict.json", verdict)
                return verdict
            y_min, y_max = rng_obs
            bg_line = []
            for r_g in range(32):
                line = bytearray(PNG_W)
                for c_g in range(32):
                    yv, sb = grid_samples[(r_g, c_g)]
                    lv = s_mapa_eval.quantize_luma(yv, sb, y_min, y_max)
                    c_start = c_g * 128
                    line[c_start : c_start + 128] = bytes([lv]) * 128
                bg_line.append(bytes(line))
            rec = [bytearray(bg_line[v // 128]) for v in range(PNG_H)]
            for p_idx, pid in enumerate(PATCH_IDS):
                pt = cal.get(pid) or ver[pid]
                u0, v0 = int(pt["roi_px"][0]), int(pt["roi_px"][1])
                for r_l in range(16):
                    for c_l in range(16):
                        yv, sb = patch_samples[(p_idx, r_l, c_l)]
                        rec[v0 + r_l][u0 + c_l] = s_mapa_eval.quantize_luma(yv, sb, y_min, y_max)
            png_rows = [bytes(r) for r in rec]
            png_path = samples / "chernarus_local.png"
            _write_png_gray(png_path, png_rows)
            img_sha = f03_common.sha256_file_hex(png_path)
            fix_sha = f03_common.sha256_file_hex(samples / "s_mapa_puntos.json")
            cert_sha = f03_common.sha256_file_hex(samples / "s_mapa_certifying_capture.json")
            tile_urls = ["https://example.invalid/tile"] if mutant == "external_tiles" else []
            domains = ["example.invalid"] if mutant == "external_tiles" else []
            provenance = {
                "schema": "dsbx.map.provenance.v4",
                "world_name": "chernarusplus",
                "world_size_m": WORLD_SIZE,
                "sea_level_m": float(fixture.get("sea_level_m", 0.0)),
                "capture_kind": (fixture.get("certifying_capture") or {}).get("capture_kind"),
                "source_kind": "mod_relief_plan_b",
                "image_relpath": "samples/chernarus_local.png",
                "image_sha256": img_sha,
                "fixture_relpath": "samples/s_mapa_puntos.json",
                "fixture_sha256": fix_sha,
                "certifying_evidence_relpath": "samples/s_mapa_certifying_capture.json",
                "certifying_capture_sha256": cert_sha,
                "width_px": PNG_W,
                "height_px": PNG_H,
                "bit_depth": 8,
                "color_type": 0,
                "step_px_m": STEP_PX,
                "y_min_m": y_min,
                "y_max_m": y_max,
                "grid_op_ids": grid_ids,
                "patch_op_ids": patch_ids,
                "samples_sha256": img_sha,
                "crs": "CRS.Simple",
                "tile_urls": tile_urls,
                "external_domains": domains,
                "notes": [
                    "Plan B: la imagen es relieve de SurfaceY; u/v no son un satelite independiente.",
                ],
            }
            (samples / "map_provenance.json").write_text(_canonical_json(provenance), encoding="utf-8", newline="\n")
            _record_step(ctx, "world_and_relief_read", grid_ids + patch_ids, t0)
            state["y_min"] = y_min
            state["y_max"] = y_max
            state_path.write_text(_canonical_json(state), encoding="utf-8", newline="\n")
            if mutant == "external_tiles":
                ctx.write_injection(mutant, "provenance", "tile_urls", {"tile_urls": tile_urls})

        png_path = samples / "chernarus_local.png"
        png_rows, _err = s_mapa_eval.decode_and_validate_png(png_path, PNG_W, PNG_H)
        img_feats = {}
        if png_rows is not None:
            for pid in PATCH_IDS:
                pt = cal.get(pid) or ver[pid]
                det = s_mapa_eval.detect_image_feature(png_rows, pt["roi_px"], pt["feature_kind"])
                if det is not None:
                    img_feats[pid] = det

        a_ok = state.get("a_ok")
        b_ok = state.get("b_ok")

        if _want(fases, "calibrate_C1_C3"):
            t0 = ctx.bridge.now_ms()
            ids = []
            world_pts = []
            px_pts = []
            for pid in CAL_IDS:
                pt = cal[pid]
                out = issue_one(
                    ctx, "server", "map_feature_locate", _pack_locate(pid, pt["feature_kind"], "calibrate", pt["world_roi_m"])
                )
                ids.append(out.op_id)
                srv_x = float(out.payload["num"].get("srv_x_m", 0.0))
                srv_z = float(out.payload["num"].get("srv_z_m", 0.0))
                world_pts.append((srv_x, srv_z))
                px_pts.append(img_feats.get(pid, (pt["certified_u_px"], pt["certified_v_px"])))
            fit = s_mapa_eval.solve_affine_2d(px_pts, world_pts)
            if fit is not None:
                a_ok, b_ok = fit
                state["a_ok"] = a_ok
                state["b_ok"] = b_ok
                state_path.write_text(_canonical_json(state), encoding="utf-8", newline="\n")
            _record_step(ctx, "calibrate_C1_C3", ids, t0, extra={"calibration_fit": {"a": a_ok, "b": b_ok}})

        def _project(pid, invert=False):
            u, v = img_feats.get(pid, (0.0, 0.0))
            if pid == "P_GROUND":
                u = float(place["P_GROUND"]["u_px"])
                v = float(place["P_GROUND"]["v_px"])
            a_use, b_use = a_ok, b_ok
            if invert:
                a_use, b_use = s_mapa_eval.invert_vertical_affine(a_ok, b_ok, float(PNG_H))
            if mutant == "flip_v_matrix" and not invert and pid in VER_IDS:
                a_use, b_use = s_mapa_eval.invert_vertical_affine(a_ok, b_ok, float(PNG_H))
            x, z = s_mapa_eval.apply_affine_2d(a_use, b_use, u, v)
            if mutant == "verify_drift_25m" and not invert and pid in VER_IDS:
                x = x + 25.0
            return x, z

        if _want(fases, "verify_and_place_V1_V3"):
            t0 = ctx.bridge.now_ms()
            ids = []
            for pid in VER_IDS:
                pt = ver[pid]
                x, z = _project(pid)
                loc = issue_one(
                    ctx,
                    "server",
                    "map_feature_locate",
                    _pack_locate(pid, pt["feature_kind"], "verify", pt["world_roi_m"], (x, z)),
                )
                ids.append(loc.op_id)
                pl = issue_one(ctx, "server", "map_place_ground", _pack_place(pid, x, z))
                ids.append(pl.op_id)
            _record_step(ctx, "verify_and_place_V1_V3", ids, t0)
            if mutant in ("flip_v_matrix", "verify_drift_25m"):
                ctx.write_injection(mutant, "verify_projection", "V1", {"mutant": mutant})

        if _want(fases, "place_ground_P_GROUND"):
            t0 = ctx.bridge.now_ms()
            x, z = _project("P_GROUND")
            out = issue_one(ctx, "server", "map_place_ground", _pack_place("P_GROUND", x, z))
            _record_step(ctx, "place_ground_P_GROUND", [out.op_id], t0)

        if _want(fases, "neg_inverted_axis"):
            t0 = ctx.bridge.now_ms()
            ids = []
            for pid in VER_IDS:
                pt = ver[pid]
                x, z = _project(pid, invert=True)
                loc = issue_one(
                    ctx,
                    "server",
                    "map_feature_locate",
                    _pack_locate(pid, pt["feature_kind"], "verify", pt["world_roi_m"], (x, z)),
                )
                ids.append(loc.op_id)
            _record_step(ctx, "neg_inverted_axis", ids, t0)

        if _want(fases, "neg_out_of_map"):
            t0 = ctx.bridge.now_ms()
            pt = place["P_OUT"]
            out = issue_one(
                ctx, "server", "map_place_ground", _pack_place("P_OUT", float(pt["req_x_m"]), float(pt["req_z_m"]))
            )
            _record_step(ctx, "neg_out_of_map", [out.op_id], t0)

        if _want(fases, "neg_bridge"):
            t0 = ctx.bridge.now_ms()
            pt = place["P_BRIDGE"]
            fault = "ignore_elevated_surface" if mutant == "elevated_not_rejected" else None
            out = issue_one(
                ctx,
                "server",
                "map_place_ground",
                _pack_place("P_BRIDGE", float(pt["req_x_m"]), float(pt["req_z_m"])),
                qa_fault=fault,
            )
            _record_step(ctx, "neg_bridge", [out.op_id], t0)
            if mutant == "elevated_not_rejected":
                ctx.write_injection(mutant, "qa_fault", "P_BRIDGE", {"qa_fault": fault})

        if _want(fases, "neg_roof"):
            t0 = ctx.bridge.now_ms()
            pt = place["P_ROOF"]
            fault = "spawn_then_reject" if mutant == "elevated_not_rejected" else None
            out = issue_one(
                ctx,
                "server",
                "map_place_ground",
                _pack_place("P_ROOF", float(pt["req_x_m"]), float(pt["req_z_m"])),
                qa_fault=fault,
            )
            _record_step(ctx, "neg_roof", [out.op_id], t0)

        ctx.finalize_manifest()
    verdict = s_mapa_eval.evaluate(Path(base_dir) / part_name, repo_root=REPO_ROOT)
    gate_core.write_json(Path(base_dir) / part_name / "verdict.json", verdict)
    return verdict


def run(args, evidence, argv):
    base_dir = Path(evidence)
    if _diag_activo():
        started = gate_core.utc_now()
        last = run_part(args, base_dir, argv, DIAG_PART_NAME)
        if not (base_dir / "manifest.json").is_file():
            gate_core.write_json(
                base_dir / "manifest.json",
                gate_core.make_manifest("spike", SPIKE_ID, args, argv, started, gate_core.utc_now()),
            )
        return int(last.get("exit_code", 2)) if last else 2
    part_arg = getattr(args, "part", "all") or "all"
    all_parts = ["run"] + [f"mut-{name}" for name in s_mapa_mutants.EXPECTED_MUTANTS]
    parts = all_parts if part_arg == "all" else [part_arg]
    started = gate_core.utc_now()
    last = None
    for pname in parts:
        last = run_part(args, base_dir, argv, pname)
    if not (base_dir / "manifest.json").is_file():
        gate_core.write_json(
            base_dir / "manifest.json",
            gate_core.make_manifest("spike", SPIKE_ID, args, argv, started, gate_core.utc_now()),
        )
    agg = f03_common.aggregate_spike(base_dir, SPIKE_ID, repo_root=REPO_ROOT)
    if part_arg != "all" and not all((base_dir / p / "verdict.json").is_file() for p in all_parts):
        return int(last.get("exit_code", 2)) if last else 2
    return int(agg["exit_code"])

