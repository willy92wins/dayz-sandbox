"""Oráculo puro de la sonda S-burbuja (ronda H0/H1).

Evalúa la evidencia en disco conforme al contrato `qa/BURB_EVIDENCIA.md` y §4-§5 de
`plans/2026-12-01-s-burbuja-brief.md` (sin efectos secundarios en `evaluate(run_dir)`).

Solo biblioteca estándar. Códigos de salida (§5):
  0 -> gana H0 o H1
  1 -> ninguna de H0 y H1 gana
  2 -> falla un negativo (N1/N2/N3) o la evidencia es inválida/insuficiente
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constantes normativas (brief §2-§5 y contrato BURB_EVIDENCIA.md)
# ---------------------------------------------------------------------------

# [ASSUMPTION] Esquemas propios de evidencia e informe.
SCHEMA_MANIFEST = "dsbx-burb-evidence/1"
SCHEMA_REPORT = "dsbx-burb-report/1"

# Ronda actual: solo H0 y H1; las 6 distancias de §3 (en metros).
HYPOTHESES: tuple[str, ...] = ("H0", "H1")
DISTANCES_M: tuple[int, ...] = (500, 1000, 1500, 2000, 3000, 5000)

REQUIRED_BUILD = "diag"
REQUIRED_MAP = "chernarusplus"

EXIT_WINNER = 0
EXIT_NONE = 1
EXIT_INVALID = 2

RESULT_TEXT_GREY_ZONE = "ninguna de H0 y H1 (zona gris: H0 visible con p95 entre 2 y 3 s)"

# Criterios fijos de §4 (no modificar):
H0_P95_MAX_MS = 2000.0
H1_P95_MAX_MS = 3000.0
VISIBLE_TAIL_SAMPLES = 4
N2_MAX_DISAPPEAR_MS = 30000.0
N3_MAX_BODY_DRIFT_M = 0.5

# Cotas de suficiencia y continuidad de muestreo [ASSUMPTION]:
STOP_MIN_DURATION_MS = 19500.0
SAMPLE_PERIOD_MS = 250.0
MAX_SAMPLE_GAP_MS = 600.0
MIN_STOP_SAMPLES = 40
N2_CONFIRM_ABSENT_SAMPLES = 4
N2_CAM_POS_TOL_M = 0.5

SPECTATOR_PERIOD_MS = 500.0
SPECTATOR_MAX_GAP_MS = 1200.0
MIN_H1_SPECTATOR_CALLS = 20
SPECTATOR_POS_TOL_M = 5.0

SERVER_BODY_MAX_GAP_MS = 2000.0

_REQUIRED_NET_RANGES = ("networkRangeFar", "networkRangeDistantEffect")
_OPTIONAL_NET_RANGES = ("networkRangeClose", "networkRangeNear")
_INT32_MIN = -(1 << 31)
_INT32_MAX = (1 << 31) - 1
_HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


# ---------------------------------------------------------------------------
# Utilidades básicas
# ---------------------------------------------------------------------------


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _is_vec3(val: Any) -> bool:
    return isinstance(val, list) and len(val) == 3 and all(_is_finite(c) for c in val)


def _is_net_id(val: Any) -> bool:
    return (
        isinstance(val, list)
        and len(val) == 2
        and all(_is_int(c) and _INT32_MIN <= c <= _INT32_MAX for c in val)
        and not (val[0] == 0 and val[1] == 0)
    )


def _dist3(a: list[float], b: list[float]) -> float:
    return math.sqrt(
        (float(a[0]) - float(b[0])) ** 2
        + (float(a[1]) - float(b[1])) ** 2
        + (float(a[2]) - float(b[2])) ** 2
    )


def _is_hex(val: Any, pattern: re.Pattern[str]) -> bool:
    return isinstance(val, str) and pattern.fullmatch(val) is not None


def _mod_tokens(mod_arg: str) -> set[str]:
    tokens: set[str] = set()
    for part in mod_arg.split(";"):
        seg = part.strip().replace("\\", "/").rstrip("/")
        if not seg:
            continue
        base = seg.rsplit("/", 1)[-1].lstrip("@").strip().lower()
        if base:
            tokens.add(base)
    return tokens


def percentile_nearest_rank(values: list[float], pct: float) -> float:
    """Percentil nearest-rank: índice ceil(pct/100 * n) - 1 sobre la lista ordenada."""
    if not values:
        raise ValueError("values no puede estar vacio")
    ordered = sorted(float(v) for v in values)
    rank = max(1, math.ceil((pct / 100.0) * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def _read_json_obj(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file():
        return None, "archivo_ausente"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None, "json_corrupto"
    if not isinstance(data, dict):
        return None, "json_no_objeto"
    return data, None


def _read_jsonl_objs(path: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    if not path.is_file():
        return None, "archivo_ausente"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None, "jsonl_ilegible"
    rows: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            return None, "jsonl_corrupto"
        if not isinstance(obj, dict):
            return None, "jsonl_no_objeto"
        rows.append(obj)
    return rows, None


def _check_window_gaps(
    times: list[float],
    t_start: float,
    t_end: float,
    max_gap_ms: float,
) -> tuple[bool, float, str | None]:
    if not times:
        return False, t_end - t_start, "sin_muestras"
    lead = times[0] - t_start
    trail = t_end - times[-1]
    interior = max((times[i + 1] - times[i] for i in range(len(times) - 1)), default=0.0)
    max_gap = max(lead, trail, interior)
    if lead > max_gap_ms:
        return False, max_gap, "hueco_inicio"
    if interior > max_gap_ms:
        return False, max_gap, "hueco_interior"
    if trail > max_gap_ms:
        return False, max_gap, "hueco_fin"
    return True, max_gap, None


def _check_span_coverage(
    times: list[float],
    t_start: float,
    t_end: float,
    max_gap_ms: float,
) -> tuple[bool, float, str | None]:
    before = [t for t in times if t < t_start]
    inside = [t for t in times if t_start <= t <= t_end]
    after = [t for t in times if t > t_end]
    relevant: list[float] = []
    if before:
        relevant.append(before[-1])
    relevant.extend(inside)
    if after:
        relevant.append(after[0])
    if not relevant:
        return False, t_end - t_start, "sin_muestras"
    lead = max(0.0, relevant[0] - t_start)
    trail = max(0.0, t_end - relevant[-1])
    interior = max((relevant[i + 1] - relevant[i] for i in range(len(relevant) - 1)), default=0.0)
    max_gap = max(lead, trail, interior)
    if lead > max_gap_ms:
        return False, max_gap, "hueco_inicio"
    if interior > max_gap_ms:
        return False, max_gap, "hueco_interior"
    if trail > max_gap_ms:
        return False, max_gap, "hueco_fin"
    return True, max_gap, None


def _neg(status: str, reason: str | None, metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"status": status, "reason": reason, "metrics": {} if metrics is None else dict(metrics)}


def _invalid_report(reasons: list[str]) -> dict[str, Any]:
    first = reasons[0] if reasons else "evidencia_invalida"
    return {
        "schema": SCHEMA_REPORT,
        "status": "INVALIDO",
        "winner": None,
        "result_text": "sonda invalida",
        "exit_code": EXIT_INVALID,
        "invalid_reasons": list(reasons),
        "hypotheses": {
            "H0": {
                "all_visible": False,
                "p95_latency_ms": None,
                "p95_latency_s": None,
                "p95_limit_ms": H0_P95_MAX_MS,
                "meets_criteria": False,
            },
            "H1": {
                "all_visible": False,
                "p95_latency_ms": None,
                "p95_latency_s": None,
                "p95_limit_ms": H1_P95_MAX_MS,
                "meets_criteria": False,
            },
        },
        "table": [],
        "negatives": {
            "N1": _neg("INVALIDO", first),
            "N2": _neg("INVALIDO", first),
            "N3": _neg("INVALIDO", first),
        },
    }


# ---------------------------------------------------------------------------
# Validadores de ficheros estructurales
# ---------------------------------------------------------------------------


def _load_manifest(run_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    data, err = _read_json_obj(run_dir / "manifest.json")
    if data is None:
        return None, f"manifest:{err}"
    if data.get("schema") != SCHEMA_MANIFEST:
        return None, "manifest_schema_invalido"
    if not _is_hex(data.get("git_head"), _HEX40_RE):
        return None, "manifest_incompleto:git_head"
    if not isinstance(data.get("git_dirty"), bool):
        return None, "manifest_incompleto:git_dirty"
    if data["git_dirty"] is True:
        return None, "manifest_git_dirty"
    if data.get("build") != REQUIRED_BUILD:
        return None, "manifest_build_no_diag"
    ver = data.get("dayz_version")
    if not isinstance(ver, str) or not ver.strip():
        return None, "manifest_incompleto:dayz_version"
    pbos = data.get("pbo_sha256")
    if not isinstance(pbos, dict) or not pbos or "probe" not in pbos:
        return None, "manifest_incompleto:pbo_sha256"
    for key, val in pbos.items():
        if not isinstance(key, str) or not key.strip() or not _is_hex(val, _HEX64_RE):
            return None, f"manifest_pbo_sha256_invalido:{key}"
    mods = data.get("mods")
    if not isinstance(mods, dict):
        return None, "manifest_incompleto:mods"
    for role in ("server", "client"):
        mod_arg = mods.get(role)
        if not isinstance(mod_arg, str) or not mod_arg.strip():
            return None, f"manifest_incompleto:mods.{role}"
        if any("expansion" in tok for tok in _mod_tokens(mod_arg)):
            return None, f"manifest_expansion_prohibido:{role}"
    if data.get("map") != REQUIRED_MAP:
        return None, "manifest_mapa_no_chernarus"
    ranges = data.get("network_ranges")
    if not isinstance(ranges, dict):
        return None, "manifest_incompleto:network_ranges"
    for key in _REQUIRED_NET_RANGES:
        if key not in ranges:
            return None, f"manifest_incompleto:network_ranges.{key}"
    for key in _REQUIRED_NET_RANGES + _OPTIONAL_NET_RANGES:
        if key in ranges:
            val = ranges[key]
            if val is not None and (not _is_finite(val) or float(val) <= 0.0):
                return None, f"manifest_network_range_invalido:{key}"
    started = data.get("started_utc")
    if not isinstance(started, str) or not started.strip():
        return None, "manifest_incompleto:started_utc"
    t0 = data.get("t0_ms")
    if not _is_finite(t0) or float(t0) < 0.0:
        return None, "manifest_incompleto:t0_ms"
    return data, None


def _load_setup(run_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    data, err = _read_json_obj(run_dir / "setup.json")
    if data is None:
        return None, f"setup:{err}"
    if not _is_vec3(data.get("p0_m")):
        return None, "setup_p0_invalido"
    markers = data.get("markers")
    if not isinstance(markers, list) or len(markers) != len(DISTANCES_M):
        return None, "setup_marcadores_incompletos"

    by_id: dict[str, dict[str, Any]] = {}
    by_d: dict[int, dict[str, Any]] = {}
    seen_net_ids: set[tuple[int, int]] = set()

    for idx, rec in enumerate(markers):
        if not isinstance(rec, dict):
            return None, f"setup_marcador_invalido:{idx}"
        mid = rec.get("marker_id")
        d_m = rec.get("d_m")
        if not isinstance(mid, str) or not mid.strip() or mid in by_id:
            return None, f"setup_marker_id_invalido:{idx}"
        if not _is_int(d_m) or d_m not in DISTANCES_M or d_m in by_d:
            return None, f"setup_d_m_invalido:{idx}"
        if not _is_vec3(rec.get("pos_m")):
            return None, f"setup_pos_invalida:{mid}"
        b_id = rec.get("barrel_net_id")
        f_id = rec.get("fireplace_net_id")
        if not _is_net_id(b_id) or not _is_net_id(f_id):
            return None, f"setup_net_id_invalido:{mid}"
        for pair in ((b_id[0], b_id[1]), (f_id[0], f_id[1])):
            if pair in seen_net_ids:
                return None, f"setup_net_id_duplicado:{mid}"
            seen_net_ids.add(pair)
        by_id[mid] = rec
        by_d[d_m] = rec

    if set(by_d.keys()) != set(DISTANCES_M):
        return None, "setup_distancias_incompletas"

    deleted = data.get("deleted_marker")
    if not isinstance(deleted, dict):
        return None, "setup_deleted_marker_ausente"
    del_id = deleted.get("marker_id")
    if not isinstance(del_id, str) or not del_id.strip() or del_id in by_id:
        return None, "setup_deleted_marker_id_invalido"
    if not _is_int(deleted.get("d_m")) or deleted["d_m"] <= 0:
        return None, "setup_deleted_d_m_invalido"
    db_id = deleted.get("barrel_net_id")
    df_id = deleted.get("fireplace_net_id")
    if not _is_net_id(db_id) or not _is_net_id(df_id):
        return None, "setup_deleted_net_id_invalido"
    for pair in ((db_id[0], db_id[1]), (df_id[0], df_id[1])):
        if pair in seen_net_ids:
            return None, "setup_deleted_net_id_duplicado"
        seen_net_ids.add(pair)
    t_cre = deleted.get("t_created_ms")
    t_del = deleted.get("t_deleted_ms")
    if not _is_finite(t_cre) or not _is_finite(t_del) or float(t_del) < float(t_cre):
        return None, "setup_deleted_tiempos_invalidos"

    by_id[del_id] = deleted
    return {
        "p0_m": [float(c) for c in data["p0_m"]],
        "by_id": by_id,
        "by_d": by_d,
        "deleted": deleted,
    }, None


def _load_stops(run_dir: Path, setup: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    data, err = _read_json_obj(run_dir / "stops.json")
    if data is None:
        return None, f"stops:{err}"
    stops_raw = data.get("stops")
    expected_pairs = {(h, d) for h in HYPOTHESES for d in DISTANCES_M}
    if not isinstance(stops_raw, list) or len(stops_raw) != len(expected_pairs):
        return None, "stops_cantidad_invalida"

    by_id: dict[str, dict[str, Any]] = {}
    by_pair: dict[tuple[str, int], dict[str, Any]] = {}
    intervals: list[tuple[float, float, str]] = []

    for idx, rec in enumerate(stops_raw):
        if not isinstance(rec, dict):
            return None, f"stop_invalido:{idx}"
        sid = rec.get("stop_id")
        hyp = rec.get("hypothesis")
        d_m = rec.get("d_m")
        mid = rec.get("marker_id")
        if not isinstance(sid, str) or not sid.strip() or sid == "n2_hold" or sid in by_id:
            return None, f"stop_id_invalido:{idx}"
        if hyp not in HYPOTHESES or not _is_int(d_m) or d_m not in DISTANCES_M:
            return None, f"stop_clave_invalida:{sid}"
        if (hyp, d_m) in by_pair:
            return None, f"stop_duplicado:{hyp}_{d_m}"
        if mid != setup["by_d"][d_m]["marker_id"]:
            return None, f"stop_marker_no_coincide:{sid}"
        if not _is_vec3(rec.get("cam_pos_m")):
            return None, f"stop_cam_pos_invalida:{sid}"
        t_arr = rec.get("t_arrive_ms")
        t_end = rec.get("t_end_ms")
        if not _is_finite(t_arr) or not _is_finite(t_end):
            return None, f"stop_tiempos_invalidos:{sid}"
        if float(t_end) - float(t_arr) < STOP_MIN_DURATION_MS:
            return None, f"stop_duracion_insuficiente:{sid}"
        by_id[sid] = rec
        by_pair[(hyp, d_m)] = rec
        intervals.append((float(t_arr), float(t_end), sid))

    if set(by_pair.keys()) != expected_pairs:
        return None, "stops_pares_incompletos"

    n2 = data.get("n2_hold")
    if n2 is not None:
        if not isinstance(n2, dict):
            return None, "stops_n2_hold_invalido"
        if n2.get("marker_id") != setup["by_d"][5000]["marker_id"]:
            return None, "stops_n2_marker_invalido"
        if not _is_vec3(n2.get("cam_pos_m")):
            return None, "stops_n2_cam_pos_invalida"
        t_off = n2.get("t_stop_spectator_ms")
        t_n2_end = n2.get("t_end_ms")
        if not _is_finite(t_off) or not _is_finite(t_n2_end) or float(t_n2_end) <= float(t_off):
            return None, "stops_n2_tiempos_invalidos"
        if float(t_off) < float(by_pair[("H1", 5000)]["t_end_ms"]):
            return None, "stops_n2_antes_de_h1_5000"
        intervals.append((float(t_off), float(t_n2_end), "n2_hold"))

    intervals.sort(key=lambda item: (item[0], item[1]))
    for i in range(1, len(intervals)):
        if intervals[i][0] < intervals[i - 1][1]:
            return None, f"stops_solapados:{intervals[i - 1][2]}:{intervals[i][2]}"

    t_probe_end = max(float(s["t_end_ms"]) for s in stops_raw)
    if n2 is not None:
        t_probe_end = max(t_probe_end, float(n2["t_end_ms"]))

    return {
        "by_id": by_id,
        "by_pair": by_pair,
        "n2": n2,
        "t_probe_start": min(float(s["t_arrive_ms"]) for s in stops_raw),
        "t_probe_end": t_probe_end,
    }, None


def _load_client_samples(
    run_dir: Path,
    setup: dict[str, Any],
    stops_info: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]] | None, str | None]:
    rows, err = _read_jsonl_objs(run_dir / "client_samples.jsonl")
    if rows is None:
        return None, f"client_samples:{err}"
    if not rows:
        return None, "client_samples_vacio"

    grouped: dict[str, list[dict[str, Any]]] = {sid: [] for sid in stops_info["by_id"]}
    if stops_info["n2"] is not None:
        grouped["n2_hold"] = []
    prev_t: float | None = None

    for idx, rec in enumerate(rows):
        t_ms = rec.get("t_ms")
        phase = rec.get("phase")
        markers = rec.get("markers")
        if not _is_finite(t_ms):
            return None, f"client_sample_t_invalido:{idx}"
        t_f = float(t_ms)
        if prev_t is not None and t_f < prev_t:
            return None, f"client_sample_t_no_monotono:{idx}"
        prev_t = t_f

        if not isinstance(phase, str) or phase not in grouped:
            return None, f"client_sample_phase_invalida:{idx}"
        if phase == "n2_hold":
            w_start = float(stops_info["n2"]["t_stop_spectator_ms"])
            w_end = float(stops_info["n2"]["t_end_ms"])
        else:
            st = stops_info["by_id"][phase]
            w_start = float(st["t_arrive_ms"])
            w_end = float(st["t_end_ms"])
        if not (w_start <= t_f <= w_end):
            return None, f"client_sample_fuera_ventana:{phase}:{idx}"

        if not isinstance(markers, dict) or not markers:
            return None, f"client_sample_markers_invalidos:{idx}"
        for mid, entry in markers.items():
            ref = setup["by_id"].get(mid)
            if ref is None or not isinstance(entry, dict):
                return None, f"client_sample_marker_desconocido:{idx}:{mid}"
            if not _is_net_id(entry.get("barrel_net_id")) or entry["barrel_net_id"] != ref["barrel_net_id"]:
                return None, f"client_sample_barrel_net_id_no_coincide:{idx}:{mid}"
            if (
                not _is_net_id(entry.get("fireplace_net_id"))
                or entry["fireplace_net_id"] != ref["fireplace_net_id"]
            ):
                return None, f"client_sample_fireplace_net_id_no_coincide:{idx}:{mid}"
            if not isinstance(entry.get("barrel_exists"), bool):
                return None, f"client_sample_barrel_exists_invalido:{idx}:{mid}"
            if not isinstance(entry.get("fireplace_exists"), bool):
                return None, f"client_sample_fireplace_exists_invalido:{idx}:{mid}"

        grouped[phase].append(rec)

    return grouped, None


def _load_spectator_calls(run_dir: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    rows, err = _read_jsonl_objs(run_dir / "spectator_calls.jsonl")
    if rows is None:
        return None, f"spectator_calls:{err}"
    prev_t: float | None = None
    for idx, rec in enumerate(rows):
        t_ms = rec.get("t_ms")
        phase = rec.get("phase")
        if not _is_finite(t_ms):
            return None, f"spectator_call_t_invalido:{idx}"
        t_f = float(t_ms)
        if prev_t is not None and t_f < prev_t:
            return None, f"spectator_call_t_no_monotono:{idx}"
        prev_t = t_f
        if not isinstance(phase, str) or not phase.strip():
            return None, f"spectator_call_phase_invalida:{idx}"
        if not _is_vec3(rec.get("pos_m")):
            return None, f"spectator_call_pos_invalida:{idx}"
    return rows, None


# ---------------------------------------------------------------------------
# Evaluación de paradas, llamadas H1 y negativos N1/N2/N3
# ---------------------------------------------------------------------------


def _eval_stops(
    stops_info: dict[str, Any],
    samples_by_phase: dict[str, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[str]]:
    table: list[dict[str, Any]] = []
    reasons: list[str] = []

    for hyp in HYPOTHESES:
        for d_m in DISTANCES_M:
            st = stops_info["by_pair"][(hyp, d_m)]
            sid = st["stop_id"]
            mid = st["marker_id"]
            t_arr = float(st["t_arrive_ms"])
            t_end = float(st["t_end_ms"])
            rows = samples_by_phase[sid]

            if len(rows) < MIN_STOP_SAMPLES:
                reasons.append(f"stop_muestras_insuficientes:{sid}:{len(rows)}")
            times = [float(r["t_ms"]) for r in rows]
            gap_ok, max_gap, gap_reason = _check_window_gaps(times, t_arr, t_end, MAX_SAMPLE_GAP_MS)
            if not gap_ok:
                reasons.append(f"stop_hueco_muestreo:{sid}:{gap_reason}:{round(max_gap, 1)}ms")

            missing_marker = any(mid not in r["markers"] for r in rows)
            if missing_marker:
                reasons.append(f"stop_marcador_ausente_en_muestras:{sid}")
                table.append(
                    {
                        "hypothesis": hyp,
                        "d_m": d_m,
                        "d_km": d_m / 1000.0,
                        "visible": False,
                        "barrel_visible": False,
                        "fireplace_visible": False,
                        "latency_ms": None,
                        "latency_s": None,
                        "samples": len(rows),
                    }
                )
                continue

            tail = rows[-VISIBLE_TAIL_SAMPLES:] if len(rows) >= VISIBLE_TAIL_SAMPLES else []
            barrel_vis = bool(tail) and all(r["markers"][mid]["barrel_exists"] for r in tail)
            fire_vis = bool(tail) and all(r["markers"][mid]["fireplace_exists"] for r in tail)
            visible = bool(tail) and all(
                r["markers"][mid]["barrel_exists"] and r["markers"][mid]["fireplace_exists"]
                for r in tail
            )

            latency_ms: float | None = None
            for r in rows:
                entry = r["markers"][mid]
                if entry["barrel_exists"] and entry["fireplace_exists"]:
                    latency_ms = float(r["t_ms"]) - t_arr
                    break

            table.append(
                {
                    "hypothesis": hyp,
                    "d_m": d_m,
                    "d_km": d_m / 1000.0,
                    "visible": visible,
                    "barrel_visible": barrel_vis,
                    "fireplace_visible": fire_vis,
                    "latency_ms": latency_ms,
                    "latency_s": None if latency_ms is None else latency_ms / 1000.0,
                    "samples": len(rows),
                }
            )

    return table, reasons


def _eval_spectator_calls(
    stops_info: dict[str, Any],
    calls: list[dict[str, Any]],
) -> tuple[list[str], bool]:
    reasons: list[str] = []

    for d_m in DISTANCES_M:
        st = stops_info["by_pair"][("H0", d_m)]
        sid = st["stop_id"]
        t_arr = float(st["t_arrive_ms"])
        t_end = float(st["t_end_ms"])
        bad = [c for c in calls if c["phase"] == sid or t_arr <= float(c["t_ms"]) <= t_end]
        if bad:
            reasons.append(f"h0_con_update_spectator:{sid}:{len(bad)}")

    for d_m in DISTANCES_M:
        st = stops_info["by_pair"][("H1", d_m)]
        sid = st["stop_id"]
        t_arr = float(st["t_arrive_ms"])
        t_end = float(st["t_end_ms"])
        cam_pos = [float(c) for c in st["cam_pos_m"]]
        in_win = [c for c in calls if c["phase"] == sid]
        if any(not (t_arr <= float(c["t_ms"]) <= t_end) for c in in_win):
            reasons.append(f"h1_spectator_fuera_ventana:{sid}")
        if len(in_win) < MIN_H1_SPECTATOR_CALLS:
            reasons.append(f"h1_spectator_insuficientes:{sid}:{len(in_win)}")
        times = [float(c["t_ms"]) for c in in_win]
        gap_ok, max_gap, gap_reason = _check_window_gaps(times, t_arr, t_end, SPECTATOR_MAX_GAP_MS)
        if not gap_ok:
            reasons.append(f"h1_spectator_hueco:{sid}:{gap_reason}:{round(max_gap, 1)}ms")
        max_pos_err = max((_dist3(c["pos_m"], cam_pos) for c in in_win), default=0.0)
        if max_pos_err > SPECTATOR_POS_TOL_M:
            reasons.append(f"h1_spectator_pos_desviada:{sid}:{round(max_pos_err, 2)}m")

    n2 = stops_info["n2"]
    if n2 is not None:
        t_off = float(n2["t_stop_spectator_ms"])
        t_n2_end = float(n2["t_end_ms"])
        n2_bad = [
            c for c in calls if c["phase"] == "n2_hold" or t_off < float(c["t_ms"]) <= t_n2_end
        ]
    else:
        n2_bad = [c for c in calls if c["phase"] == "n2_hold"]
    return reasons, bool(n2_bad)


def _eval_n1(
    setup: dict[str, Any],
    stops_info: dict[str, Any],
    samples_by_phase: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    deleted = setup["deleted"]
    del_id = deleted["marker_id"]
    if float(deleted["t_deleted_ms"]) > stops_info["t_probe_start"]:
        return _neg(
            "INVALIDO",
            "n1_borrado_despues_de_parada",
            {
                "t_deleted_ms": float(deleted["t_deleted_ms"]),
                "first_stop_arrive_ms": stops_info["t_probe_start"],
            },
        )

    checked = 0
    missing_stops: list[str] = []
    for hyp in HYPOTHESES:
        for d_m in DISTANCES_M:
            sid = stops_info["by_pair"][(hyp, d_m)]["stop_id"]
            rows = samples_by_phase[sid]
            if not rows:
                missing_stops.append(sid)
                continue
            for r in rows:
                entry = r["markers"].get(del_id)
                if entry is None:
                    missing_stops.append(sid)
                    continue
                checked += 1
                if entry["barrel_exists"] or entry["fireplace_exists"]:
                    return _neg(
                        "FALLA",
                        "n1_marcador_borrado_existe",
                        {
                            "stop_id": sid,
                            "t_ms": float(r["t_ms"]),
                            "barrel_exists": entry["barrel_exists"],
                            "fireplace_exists": entry["fireplace_exists"],
                        },
                    )

    if missing_stops:
        return _neg("INVALIDO", "n1_sin_muestras_en_paradas", {"stops": sorted(set(missing_stops))})
    return _neg("PASA", None, {"samples_checked": checked})


def _eval_n2(
    stops_info: dict[str, Any],
    samples_by_phase: dict[str, list[dict[str, Any]]],
    n2_has_spectator_calls: bool,
    h0_5km_visible: bool,
) -> dict[str, Any]:
    if h0_5km_visible:
        return _neg(
            "NO_APLICA",
            "h0_5km_visible",
            {
                "h0_5km_visible": True,
                "n2_window_present": stops_info["n2"] is not None,
            },
        )

    n2 = stops_info["n2"]
    if n2 is None:
        return _neg("INVALIDO", "n2_ventana_ausente")

    h1_5k_cam = [float(c) for c in stops_info["by_pair"][("H1", 5000)]["cam_pos_m"]]
    n2_cam = [float(c) for c in n2["cam_pos_m"]]
    cam_drift_m = _dist3(n2_cam, h1_5k_cam)
    if cam_drift_m > N2_CAM_POS_TOL_M:
        return _neg(
            "INVALIDO",
            "n2_camara_movida",
            {"cam_drift_m": cam_drift_m, "limit_m": N2_CAM_POS_TOL_M},
        )

    if n2_has_spectator_calls:
        return _neg("INVALIDO", "n2_con_update_spectator")

    mid = n2["marker_id"]
    t_off = float(n2["t_stop_spectator_ms"])
    t_end = float(n2["t_end_ms"])
    rows = samples_by_phase["n2_hold"]

    if len(rows) < N2_CONFIRM_ABSENT_SAMPLES:
        return _neg("INVALIDO", "n2_muestras_insuficientes", {"samples": len(rows)})
    if any(mid not in r["markers"] for r in rows):
        return _neg("INVALIDO", "n2_marcador_5km_ausente_en_muestras")

    times = [float(r["t_ms"]) for r in rows]
    gap_ok, max_gap, gap_reason = _check_window_gaps(times, t_off, t_end, MAX_SAMPLE_GAP_MS)
    if not gap_ok:
        return _neg(
            "INVALIDO",
            f"n2_hueco_muestreo:{gap_reason}",
            {"max_gap_ms": max_gap, "limit_ms": MAX_SAMPLE_GAP_MS},
        )

    present = [
        r["markers"][mid]["barrel_exists"] or r["markers"][mid]["fireplace_exists"]
        for r in rows
    ]

    # Índice más temprano desde el que el marcador queda ausente hasta el final (>= 4 muestras).
    first_absent_idx: int | None = None
    last_present_idx = -1
    for i, flag in enumerate(present):
        if flag:
            last_present_idx = i
    cand = last_present_idx + 1
    if cand <= len(rows) - N2_CONFIRM_ABSENT_SAMPLES:
        first_absent_idx = cand

    if first_absent_idx is not None:
        disappear_ms = float(rows[first_absent_idx]["t_ms"]) - t_off
        metrics = {
            "disappear_ms": disappear_ms,
            "disappear_s": disappear_ms / 1000.0,
            "limit_ms": N2_MAX_DISAPPEAR_MS,
            "cam_drift_m": cam_drift_m,
            "samples": len(rows),
            "already_absent_from_h1": first_absent_idx == 0,
        }
        if disappear_ms <= N2_MAX_DISAPPEAR_MS:
            return _neg("PASA", None, metrics)
        return _neg("FALLA", "n2_desaparicion_tardia", metrics)

    span_ms = t_end - t_off
    metrics = {
        "window_ms": span_ms,
        "limit_ms": N2_MAX_DISAPPEAR_MS,
        "cam_drift_m": cam_drift_m,
        "samples": len(rows),
    }
    if last_present_idx >= 0 and float(rows[last_present_idx]["t_ms"]) - t_off >= N2_MAX_DISAPPEAR_MS:
        return _neg("FALLA", "n2_no_desaparece_en_30s", metrics)
    if span_ms < N2_MAX_DISAPPEAR_MS:
        return _neg("INVALIDO", "n2_ventana_demasiado_corta", metrics)
    return _neg("INVALIDO", "n2_sin_confirmacion_ausencia", metrics)


def _eval_n3(
    run_dir: Path,
    setup: dict[str, Any],
    stops_info: dict[str, Any],
) -> dict[str, Any]:
    rows, err = _read_jsonl_objs(run_dir / "server_body.jsonl")
    if rows is None:
        return _neg("INVALIDO", f"server_body:{err}")
    if not rows:
        return _neg("INVALIDO", "server_body_vacio")

    p0 = setup["p0_m"]
    prev_t: float | None = None
    times: list[float] = []
    max_drift_m = -1.0
    max_drift_t: float | None = None

    for idx, rec in enumerate(rows):
        t_ms = rec.get("t_ms")
        pos = rec.get("pos_m")
        if not _is_finite(t_ms) or not _is_vec3(pos):
            return _neg("INVALIDO", f"server_body_fila_invalida:{idx}")
        t_f = float(t_ms)
        if prev_t is not None and t_f < prev_t:
            return _neg("INVALIDO", f"server_body_t_no_monotono:{idx}")
        prev_t = t_f
        times.append(t_f)
        drift = _dist3(pos, p0)
        if drift > max_drift_m:
            max_drift_m = drift
            max_drift_t = t_f

    if max_drift_m > N3_MAX_BODY_DRIFT_M:
        return _neg(
            "FALLA",
            "n3_cuerpo_se_movio",
            {
                "max_drift_m": max_drift_m,
                "limit_m": N3_MAX_BODY_DRIFT_M,
                "t_ms": max_drift_t,
                "samples": len(rows),
            },
        )

    cov_ok, max_gap, gap_reason = _check_span_coverage(
        times,
        stops_info["t_probe_start"],
        stops_info["t_probe_end"],
        SERVER_BODY_MAX_GAP_MS,
    )
    if not cov_ok:
        return _neg(
            "INVALIDO",
            f"n3_hueco_muestreo:{gap_reason}",
            {"max_gap_ms": max_gap, "limit_ms": SERVER_BODY_MAX_GAP_MS, "samples": len(rows)},
        )

    return _neg(
        "PASA",
        None,
        {
            "max_drift_m": max_drift_m,
            "limit_m": N3_MAX_BODY_DRIFT_M,
            "max_gap_ms": max_gap,
            "samples": len(rows),
        },
    )


# ---------------------------------------------------------------------------
# Punto de entrada público y CLI
# ---------------------------------------------------------------------------


def evaluate(run_dir: str | Path) -> dict[str, Any]:
    """Evalúa una carpeta de evidencia S-burbuja sin efectos secundarios."""
    root = Path(run_dir)

    manifest, err = _load_manifest(root)
    if manifest is None:
        return _invalid_report([err or "manifest_invalido"])

    setup, err = _load_setup(root)
    if setup is None:
        return _invalid_report([err or "setup_invalido"])

    stops_info, err = _load_stops(root, setup)
    if stops_info is None:
        return _invalid_report([err or "stops_invalido"])

    samples_by_phase, err = _load_client_samples(root, setup, stops_info)
    if samples_by_phase is None:
        return _invalid_report([err or "client_samples_invalido"])

    spectator_calls, err = _load_spectator_calls(root)
    if spectator_calls is None:
        return _invalid_report([err or "spectator_calls_invalido"])

    table, stop_reasons = _eval_stops(stops_info, samples_by_phase)
    spec_reasons, n2_has_spec = _eval_spectator_calls(stops_info, spectator_calls)

    h0_5km_visible = any(
        r["hypothesis"] == "H0" and r["d_m"] == 5000 and r["visible"] for r in table
    )

    n1 = _eval_n1(setup, stops_info, samples_by_phase)
    n2 = _eval_n2(stops_info, samples_by_phase, n2_has_spec, h0_5km_visible)
    n3 = _eval_n3(root, setup, stops_info)
    negatives = {"N1": n1, "N2": n2, "N3": n3}

    invalid_reasons: list[str] = list(stop_reasons) + list(spec_reasons)
    for nid, nres in negatives.items():
        if nres["status"] not in ("PASA", "NO_APLICA"):
            tag = nres["reason"] or nres["status"].lower()
            invalid_reasons.append(f"{nid}:{tag}")

    limits = {"H0": H0_P95_MAX_MS, "H1": H1_P95_MAX_MS}
    hyp_summary: dict[str, dict[str, Any]] = {}
    for hyp in HYPOTHESES:
        h_rows = [r for r in table if r["hypothesis"] == hyp]
        all_vis = len(h_rows) == len(DISTANCES_M) and all(r["visible"] for r in h_rows)
        latencies = [r["latency_ms"] for r in h_rows if r["latency_ms"] is not None]
        p95_ms = (
            percentile_nearest_rank(latencies, 95.0)
            if len(latencies) == len(DISTANCES_M)
            else None
        )
        limit_ms = limits[hyp]
        meets = all_vis and p95_ms is not None and p95_ms <= limit_ms
        hyp_summary[hyp] = {
            "all_visible": all_vis,
            "p95_latency_ms": p95_ms,
            "p95_latency_s": None if p95_ms is None else p95_ms / 1000.0,
            "p95_limit_ms": limit_ms,
            "meets_criteria": meets,
        }

    if invalid_reasons:
        return {
            "schema": SCHEMA_REPORT,
            "status": "INVALIDO",
            "winner": None,
            "result_text": "sonda invalida",
            "exit_code": EXIT_INVALID,
            "invalid_reasons": invalid_reasons,
            "hypotheses": hyp_summary,
            "table": table,
            "negatives": negatives,
        }

    h0_p95 = hyp_summary["H0"]["p95_latency_ms"]
    if hyp_summary["H0"]["meets_criteria"]:
        status, winner, result_text, exit_code = "GANADOR", "H0", "H0", EXIT_WINNER
    elif (not hyp_summary["H0"]["all_visible"]) and hyp_summary["H1"]["meets_criteria"]:
        status, winner, result_text, exit_code = "GANADOR", "H1", "H1", EXIT_WINNER
    elif (
        hyp_summary["H0"]["all_visible"]
        and h0_p95 is not None
        and H0_P95_MAX_MS < h0_p95 <= H1_P95_MAX_MS
    ):
        status, winner, result_text, exit_code = (
            "NINGUNA",
            None,
            RESULT_TEXT_GREY_ZONE,
            EXIT_NONE,
        )
    else:
        status, winner, result_text, exit_code = (
            "NINGUNA",
            None,
            "ninguna de H0 y H1",
            EXIT_NONE,
        )

    return {
        "schema": SCHEMA_REPORT,
        "status": status,
        "winner": winner,
        "result_text": result_text,
        "exit_code": exit_code,
        "invalid_reasons": [],
        "hypotheses": hyp_summary,
        "table": table,
        "negatives": negatives,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluador puro de evidencia S-burbuja (H0/H1).")
    parser.add_argument("run_dir", help="Carpeta de evidencia de la corrida S-burbuja.")
    parser.add_argument("--out", help="Ruta opcional donde escribir informe.json.")
    args = parser.parse_args(argv)

    result = evaluate(args.run_dir)
    text = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(text.encode("utf-8"))
    else:
        sys.stdout.write(text)
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
