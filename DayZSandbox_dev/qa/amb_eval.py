"""Oráculo puro de la partida de ambiente (B7, §7 de 2026-12-02-m1-ambiente-brief.md).

Evalúa la evidencia en disco conforme a `qa/AMB_EVIDENCIA.md` sin efectos secundarios.
Criterios:
  doc_dia, doc_nieve, doc_noche, reloj, juez, neg_sin_nieve, neg_bad_args, capturas.

Solo biblioteca estándar; independiente de `app.backend.env_live`.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import math
import re
import struct
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constantes normativas
# ---------------------------------------------------------------------------

SCHEMA_MANIFEST = "dsbx-amb-evidence/1"
SCHEMA_VERDICT = "dsbx-amb-verdict/1"

CRITERIA_ORDER = (
    "doc_dia",
    "doc_nieve",
    "doc_noche",
    "reloj",
    "juez",
    "neg_sin_nieve",
    "neg_bad_args",
    "capturas",
)
DOC_KEYS = ("doc_dia", "doc_nieve", "doc_noche")
READING_KEYS = ("0", "60", "300")
EXIT_CODES = {"PASA": 0, "FALLA": 1, "INCONCLUSO": 2}

REQUIRED_BUILD = "diag"
REQUIRED_MAP = "chernarusplus"
CORE_MOD_TOKEN = "dayzsandbox"

# Tolerancias de medida (brief §5.1 y §7)
TOL_PHEN_M = 10  # ±0,01 en milésimas
TOL_WIND_MMPS = 100  # ±0,1 m/s en mm/s
TOL_CLOCK_S = 60.0  # ±1 min

# Ventanas aceptables en segundos desde apply_op.t_result_ms (justificadas en AMB_EVIDENCIA.md §2.2)
READ_WINDOWS_S: dict[str, tuple[float, float]] = {
    "0": (0.0, 5.0),
    "60": (55.0, 65.0),
    "300": (295.0, 310.0),
}

MIN_SERVER_ACCEL = 0.1
MAX_SERVER_ACCEL = 24.0
MIN_NIGHT_ACCEL = 0.1
MAX_NIGHT_ACCEL = 64.0
MIN_CLOCK_ADVANCE_STRICT_MIN = 2.0
NEG_SIN_NIEVE_PREREQ_SNOW_M = 800

HUMAN_REVIEW_NOTE = (
    "El evaluador NO juzga el contenido visual de las capturas: "
    "una persona debe revisar doc_dia, doc_nieve (nieve cayendo) y doc_noche (luz acorde a la hora)."
)

_ENV_KEYS = frozenset({"date", "over_m", "fog_m", "rain_m", "wind_mmps", "snow_m", "frozen"})
_PHEN_KEYS = ("over_m", "fog_m", "rain_m", "snow_m")
_AMB_REQUIRED = ("fecha", "hora", "nubes", "niebla", "lluvia", "viento")
_AMB_ALLOWED = frozenset(_AMB_REQUIRED + ("nieve",))
_DIFF_FIELDS = frozenset({"hora", "nubes", "niebla", "lluvia", "viento", "nieve"})

_HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_FECHA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HORA_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# ---------------------------------------------------------------------------
# Utilidades básicas
# ---------------------------------------------------------------------------


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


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


def _criterion(verdict: str, reason: str | None, metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "verdict": verdict,
        "reason": reason,
        "metrics": {} if metrics is None else dict(metrics),
    }


def _aggregate_verdict(verdicts: list[str]) -> str:
    if any(v == "FALLA" for v in verdicts):
        return "FALLA"
    if any(v != "PASA" for v in verdicts):
        return "INCONCLUSO"
    return "PASA"


def _combine_subverdicts(parts: dict[str, dict[str, Any]], extra_metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    verdicts = [p["verdict"] for p in parts.values()]
    agg = _aggregate_verdict(verdicts)
    metrics: dict[str, Any] = dict(parts)
    if extra_metrics:
        metrics.update(extra_metrics)
    if agg == "PASA":
        return _criterion("PASA", None, metrics)
    target = "FALLA" if agg == "FALLA" else None
    reasons = [
        f"{k}:{p['reason']}" if p.get("reason") else k
        for k, p in parts.items()
        if (p["verdict"] == "FALLA" if target == "FALLA" else p["verdict"] != "PASA")
    ]
    return _criterion(agg, "; ".join(reasons), metrics)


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


# ---------------------------------------------------------------------------
# Validaciones independientes del cable, documento, args y juez (§3, §4, §5.1)
# ---------------------------------------------------------------------------


def valid_env_read(read: Any) -> bool:
    """Validación independiente de §3 (`plans/2026-12-02-m1-ambiente-brief.md:43`)."""
    if not isinstance(read, dict) or set(read) != {"env"}:
        return False
    env = read.get("env")
    if not isinstance(env, dict) or set(env) != _ENV_KEYS:
        return False
    date = env.get("date")
    if not isinstance(date, list) or len(date) != 5 or not all(_is_int(v) for v in date):
        return False
    _y, mo, d, h, mi = date
    if not (1 <= mo <= 12 and 1 <= d <= 31 and 0 <= h <= 23 and 0 <= mi <= 59):
        return False
    for key in _PHEN_KEYS:
        v = env.get(key)
        if not _is_int(v) or not (0 <= v <= 1000):
            return False
    wind = env.get("wind_mmps")
    if not _is_int(wind) or not (0 <= wind <= 100000):
        return False
    frozen = env.get("frozen")
    return _is_int(frozen) and frozen in (0, 1)


def _parse_env_date(date_list: list[int]) -> datetime.datetime | None:
    y, mo, d, h, mi = date_list
    try:
        return datetime.datetime(y, mo, d, h, mi)
    except ValueError:
        return None


def check_env_apply_args(args: Any) -> str:
    """Réplica exacta de la validación previa de `DSBX_Env.Apply` (`DSBX_Env.c:5-57`)."""
    if not isinstance(args, dict):
        return "bad_args"
    e_date = args.get("e_date")
    if not isinstance(e_date, list) or len(e_date) != 5 or not all(_is_int(v) for v in e_date):
        return "bad_args"
    _y, mo, d, h, mi = e_date
    if not (1 <= mo <= 12 and 1 <= d <= 31 and 0 <= h <= 23 and 0 <= mi <= 59):
        return "bad_args"
    for key in ("e_over_m", "e_fog_m", "e_rain_m"):
        v = args.get(key)
        if not _is_int(v) or not (0 <= v <= 1000):
            return "bad_args"
    wind = args.get("e_wind_mmps")
    if not _is_int(wind) or not (0 <= wind <= 20000):
        return "bad_args"
    snow = args.get("e_snow_m")
    if not _is_int(snow) or not (-1 <= snow <= 1000):
        return "bad_args"
    return ""


def parse_doc_ambient(doc: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Valida el documento de escena y deriva los valores esperados desde `doc.ambiente`."""
    if not isinstance(doc, dict):
        return None, "doc_invalido"
    doc_id = doc.get("doc_id")
    if not isinstance(doc_id, str) or not doc_id.strip():
        return None, "doc_id_invalido"
    if doc.get("map") != REQUIRED_MAP:
        return None, "doc_mapa_invalido"
    amb = doc.get("ambiente")
    if not isinstance(amb, dict):
        return None, "doc_ambiente_invalido"
    for k in amb:
        if k not in _AMB_ALLOWED:
            return None, f"doc_ambiente_campo_desconocido:{k}"
    for req in _AMB_REQUIRED:
        if req not in amb:
            return None, f"doc_ambiente_falta:{req}"

    fecha = amb["fecha"]
    hora = amb["hora"]
    if not isinstance(fecha, str) or not _FECHA_RE.fullmatch(fecha):
        return None, "doc_fecha_invalida"
    try:
        d_obj = datetime.date.fromisoformat(fecha)
    except ValueError:
        return None, "doc_fecha_invalida"
    if not isinstance(hora, str) or not _HORA_RE.fullmatch(hora):
        return None, "doc_hora_invalida"
    h_int, m_int = (int(x) for x in hora.split(":"))

    for key in ("nubes", "niebla", "lluvia"):
        v = amb[key]
        if not _is_finite(v) or not (0.0 <= float(v) <= 1.0):
            return None, f"doc_{key}_invalido"
    viento = amb["viento"]
    if not _is_finite(viento) or not (0.0 <= float(viento) <= 20.0):
        return None, "doc_viento_invalido"

    has_snow = "nieve" in amb
    e_snow_m = -1
    if has_snow:
        nieve = amb["nieve"]
        if not _is_finite(nieve) or not (0.0 <= float(nieve) <= 1.0):
            return None, "doc_nieve_invalida"
        e_snow_m = round(float(nieve) * 1000.0)

    expected_asked = {
        "f2": 1,
        "e_date": [d_obj.year, d_obj.month, d_obj.day, h_int, m_int],
        "e_over_m": round(float(amb["nubes"]) * 1000.0),
        "e_fog_m": round(float(amb["niebla"]) * 1000.0),
        "e_rain_m": round(float(amb["lluvia"]) * 1000.0),
        "e_wind_mmps": round(float(viento) * 1000.0),
        "e_snow_m": e_snow_m,
    }
    return {
        "doc_id": doc_id,
        "amb": amb,
        "expected_asked": expected_asked,
        "base_dt": datetime.datetime(d_obj.year, d_obj.month, d_obj.day, h_int, m_int),
        "has_snow": has_snow,
    }, None


def _check_doc_profile(doc_key: str, parsed: dict[str, Any]) -> str | None:
    """Antitautología: comprueba que el documento cumple el perfil pedido en §7."""
    amb = parsed["amb"]
    dt: datetime.datetime = parsed["base_dt"]
    mins = dt.hour * 60 + dt.minute
    nubes = float(amb["nubes"])
    niebla = float(amb["niebla"])
    lluvia = float(amb["lluvia"])
    viento = float(amb["viento"])
    has_snow = bool(parsed["has_snow"])
    nieve = float(amb["nieve"]) if has_snow else None

    if doc_key == "doc_dia":
        if not (9 * 60 <= mins <= 17 * 60):
            return "perfil_doc_dia_hora"
        if nubes > 0.2 or niebla > 0.1 or abs(lluvia) > 1e-6:
            return "perfil_doc_dia_clima"
        if has_snow and nieve is not None and abs(nieve) > 1e-6:
            return "perfil_doc_dia_con_nieve"
        return None

    if doc_key == "doc_nieve":
        if not (5 * 60 <= mins <= 8 * 60 + 59):
            return "perfil_doc_nieve_hora"
        if nubes < 0.5:
            return "perfil_doc_nieve_sin_nubes"
        if abs(viento - 8.0) > 1e-6:
            return "perfil_doc_nieve_viento"
        if not has_snow or nieve is None or abs(nieve - 0.8) > 1e-6:
            return "perfil_doc_nieve_nieve"
        return None

    if doc_key == "doc_noche":
        if not (mins >= 21 * 60 or mins <= 3 * 60 + 59):
            return "perfil_doc_noche_hora"
        if abs(lluvia - 0.5) > 1e-6:
            return "perfil_doc_noche_lluvia"
        return None

    return "perfil_desconocido"


def independent_hour_ok(expected_asked: dict[str, Any], apply_env: dict[str, Any]) -> bool:
    """Veredicto independiente de la hora a partir de la lectura devuelta por `env.apply` (§5.1)."""
    asked_dt = _parse_env_date(expected_asked["e_date"])
    obs_dt = _parse_env_date(apply_env["date"])
    if asked_dt is None or obs_dt is None:
        return False
    return abs((obs_dt - asked_dt).total_seconds()) <= TOL_CLOCK_S


def independent_judge_env(
    expected_asked: dict[str, Any],
    raw_env: dict[str, Any],
    hour_ok: bool | None = None,
) -> tuple[bool, list[str]]:
    """Cálculo independiente del juez §5.1 desde el documento, el veredicto de hora del apply y la lectura cruda."""
    diffs: list[str] = []
    if hour_ok is None:
        if not independent_hour_ok(expected_asked, raw_env):
            diffs.append("hora")
    elif not hour_ok:
        diffs.append("hora")

    checks = (
        ("over_m", "e_over_m", "nubes", TOL_PHEN_M),
        ("fog_m", "e_fog_m", "niebla", TOL_PHEN_M),
        ("rain_m", "e_rain_m", "lluvia", TOL_PHEN_M),
        ("wind_mmps", "e_wind_mmps", "viento", TOL_WIND_MMPS),
    )
    for got_k, want_k, name, tol in checks:
        if abs(int(raw_env[got_k]) - int(expected_asked[want_k])) > tol:
            diffs.append(name)

    if int(expected_asked["e_snow_m"]) >= 0:
        if abs(int(raw_env["snow_m"]) - int(expected_asked["e_snow_m"])) > TOL_PHEN_M:
            diffs.append("nieve")

    return (len(diffs) == 0), diffs


def _accel_bounds(doc_key: str | None, manifest: dict[str, Any]) -> tuple[float, float]:
    day_a = float(manifest["server_time_acceleration"])
    raw_night = manifest.get("server_night_time_acceleration")
    night_mult = 1.0 if raw_night is None else float(raw_night)
    night_a = day_a * night_mult
    if doc_key == "doc_dia":
        return day_a, day_a
    if doc_key == "doc_noche":
        return night_a, night_a
    return min(day_a, night_a), max(day_a, night_a)


def _clock_within_tol(
    base_dt: datetime.datetime,
    obs_dt: datetime.datetime,
    elapsed_s: float,
    a_min: float,
    a_max: float,
) -> tuple[bool, dict[str, Any]]:
    """Comprueba `obs_dt` contra `base_dt + elapsed_s * [a_min, a_max]` a ±1 min con truncado a minuto."""
    obs_min = round((obs_dt - base_dt).total_seconds() / 60.0)
    min_exp_s = elapsed_s * a_min
    max_exp_s = elapsed_s * a_max
    min_allowed = math.floor((min_exp_s - TOL_CLOCK_S) / 60.0)
    max_allowed = math.floor((max_exp_s + TOL_CLOCK_S) / 60.0)
    ok = min_allowed <= obs_min <= max_allowed
    return ok, {
        "obs_advance_min": obs_min,
        "exp_advance_min_range": [round(min_exp_s / 60.0, 3), round(max_exp_s / 60.0, 3)],
        "allowed_min_range": [min_allowed, max_allowed],
    }


def _check_weather_values(expected_asked: dict[str, Any], raw_env: dict[str, Any]) -> list[str]:
    bad: list[str] = []
    if int(raw_env["frozen"]) != 1:
        bad.append("frozen")
    for got_k, want_k, name, tol in (
        ("over_m", "e_over_m", "nubes", TOL_PHEN_M),
        ("fog_m", "e_fog_m", "niebla", TOL_PHEN_M),
        ("rain_m", "e_rain_m", "lluvia", TOL_PHEN_M),
        ("wind_mmps", "e_wind_mmps", "viento", TOL_WIND_MMPS),
    ):
        if abs(int(raw_env[got_k]) - int(expected_asked[want_k])) > tol:
            bad.append(name)
    if int(expected_asked["e_snow_m"]) >= 0:
        if abs(int(raw_env["snow_m"]) - int(expected_asked["e_snow_m"])) > TOL_PHEN_M:
            bad.append("nieve")
    return bad


# ---------------------------------------------------------------------------
# Validación de manifiesto y carga de ficheros de documento
# ---------------------------------------------------------------------------


def _validate_manifest(run_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    manifest, err = _read_json_obj(run_dir / "manifest.json")
    if manifest is None:
        return None, "manifest_ausente" if err == "archivo_ausente" else "manifest_corrupto"
    if manifest.get("schema") != SCHEMA_MANIFEST:
        return None, "manifest_schema_invalido"
    if not _is_hex(manifest.get("git_head"), _HEX40_RE):
        return None, "manifest_incompleto:git_head"
    if not isinstance(manifest.get("git_dirty"), bool):
        return None, "manifest_incompleto:git_dirty"
    if manifest["git_dirty"] is True:
        return None, "git_dirty"
    if manifest.get("build") != REQUIRED_BUILD:
        return None, "manifest_build_no_diag"
    if not isinstance(manifest.get("dayz_version"), str) or not manifest["dayz_version"].strip():
        return None, "manifest_incompleto:dayz_version"
    if manifest.get("map") != REQUIRED_MAP:
        return None, "manifest_mapa_no_chernarus"
    if not _is_hex(manifest.get("pbo_sha256"), _HEX64_RE):
        return None, "manifest_incompleto:pbo_sha256"
    mods = manifest.get("mods")
    if not isinstance(mods, dict):
        return None, "manifest_incompleto:mods"
    for role in ("server", "client"):
        mod_arg = mods.get(role)
        if not isinstance(mod_arg, str) or not mod_arg.strip():
            return None, f"manifest_incompleto:mods.{role}"
        if CORE_MOD_TOKEN not in _mod_tokens(mod_arg):
            return None, f"manifest_mod_sin_core:{role}"
    accel = manifest.get("server_time_acceleration")
    if not _is_finite(accel) or not (MIN_SERVER_ACCEL <= float(accel) <= MAX_SERVER_ACCEL):
        return None, "manifest_incompleto:server_time_acceleration"
    if "server_night_time_acceleration" in manifest and manifest["server_night_time_acceleration"] is not None:
        n_accel = manifest["server_night_time_acceleration"]
        if not _is_finite(n_accel) or not (MIN_NIGHT_ACCEL <= float(n_accel) <= MAX_NIGHT_ACCEL):
            return None, "manifest_incompleto:server_night_time_acceleration"
    client_pid = manifest.get("client_pid")
    if not _is_int(client_pid) or client_pid <= 0:
        return None, "manifest_incompleto:client_pid"
    if not isinstance(manifest.get("started_utc"), str) or not manifest["started_utc"].strip():
        return None, "manifest_incompleto:started_utc"
    if not _is_finite(manifest.get("t0_ms")):
        return None, "manifest_incompleto:t0_ms"
    return manifest, None


def _load_doc_bundle(run_dir: Path, doc_key: str) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / f"{doc_key}.json")
    if data is None:
        return {"doc_key": doc_key, "error": f"{doc_key}:{err}"}
    parsed, derr = parse_doc_ambient(data.get("doc"))
    if parsed is None:
        return {"doc_key": doc_key, "error": f"{doc_key}:{derr}"}
    perr = _check_doc_profile(doc_key, parsed)
    if perr is not None:
        return {"doc_key": doc_key, "error": perr}

    apply_op = data.get("apply_op")
    readings = data.get("readings")
    return {
        "doc_key": doc_key,
        "error": None,
        "parsed": parsed,
        "apply_op": apply_op,
        "readings": readings,
    }


def _check_op_times(op: Any, expected_verbs: tuple[str, ...]) -> tuple[dict[str, Any] | None, str | None]:
    if not isinstance(op, dict):
        return None, "op_no_objeto"
    if op.get("verb") not in expected_verbs:
        return None, "op_verb_invalido"
    op_id = op.get("op_id")
    if not isinstance(op_id, str) or not op_id.strip():
        return None, "op_id_invalido"
    t_req = op.get("t_req_ms")
    t_res = op.get("t_result_ms")
    if not (_is_finite(t_req) and _is_finite(t_res)):
        return None, "op_tiempos_invalidos"
    if float(t_res) < float(t_req):
        return None, "op_orden_tiempos_invalido"
    status = op.get("status")
    if status not in ("done", "rejected", "error", "dropped"):
        return None, "op_status_invalido"
    return op, None


# ---------------------------------------------------------------------------
# Evaluación de criterios: doc_dia, doc_nieve, doc_noche
# ---------------------------------------------------------------------------


def _eval_doc(bundle: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    if bundle.get("error"):
        return _criterion("INCONCLUSO", bundle["error"])

    doc_key = bundle["doc_key"]
    parsed = bundle["parsed"]
    expected_asked = parsed["expected_asked"]
    base_dt: datetime.datetime = parsed["base_dt"]
    a_min, a_max = _accel_bounds(doc_key, manifest)

    apply_op, aerr = _check_op_times(bundle.get("apply_op"), ("env.apply",))
    if apply_op is None:
        return _criterion("INCONCLUSO", f"apply_op:{aerr}")
    if apply_op["status"] != "done":
        return _criterion("FALLA", f"apply_{apply_op['status']}:{apply_op.get('reason')}")
    if not valid_env_read(apply_op.get("read")):
        return _criterion("INCONCLUSO", "apply_lectura_invalida")

    readings = bundle.get("readings")
    if not isinstance(readings, dict):
        return _criterion("INCONCLUSO", "readings_invalido")

    t_apply_res = float(apply_op["t_result_ms"])
    failures: list[str] = []
    inconclusives: list[str] = []
    metrics_readings: dict[str, Any] = {}

    for rk in READING_KEYS:
        rec = readings.get(rk)
        if rec is None:
            inconclusives.append(f"lectura_ausente:{rk}")
            continue
        allowed_verbs = ("env.apply", "env.read") if rk == "0" else ("env.read",)
        op, oerr = _check_op_times(rec, allowed_verbs)
        if op is None:
            inconclusives.append(f"lectura_{rk}:{oerr}")
            continue
        if op["status"] != "done":
            failures.append(f"lectura_{rk}_{op['status']}:{op.get('reason')}")
            continue
        if not valid_env_read(op.get("read")):
            inconclusives.append(f"lectura_invalida:{rk}")
            continue

        raw_env = op["read"]["env"]
        obs_dt = _parse_env_date(raw_env["date"])
        if obs_dt is None:
            inconclusives.append(f"fecha_calendario_invalida:{rk}")
            continue

        elapsed_s = (float(op["t_result_ms"]) - t_apply_res) / 1000.0
        bad_fields = _check_weather_values(expected_asked, raw_env)
        clock_info: dict[str, Any] | None = None
        if bad_fields:
            failures.append(f"lectura_{rk}_fuera_tolerancia:{','.join(bad_fields)}")

        lo, hi = READ_WINDOWS_S[rk]
        if elapsed_s < 0.0:
            inconclusives.append(f"orden_tiempos_invalido:{rk}")
        else:
            clock_ok, clock_info = _clock_within_tol(base_dt, obs_dt, elapsed_s, a_min, a_max)
            if not clock_ok:
                failures.append(f"lectura_{rk}_hora_fuera_tolerancia")
            if not (lo <= elapsed_s <= hi):
                inconclusives.append(f"lectura_fuera_de_ventana:{rk}")

        metrics_readings[rk] = {
            "elapsed_s": round(elapsed_s, 3),
            "env": raw_env,
            "bad_fields": bad_fields,
            "clock": clock_info,
        }

    metrics = {
        "doc_id": parsed["doc_id"],
        "expected_asked": expected_asked,
        "accel_range": [a_min, a_max],
        "readings": metrics_readings,
    }
    if failures:
        return _criterion("FALLA", "; ".join(failures), metrics)
    if inconclusives:
        return _criterion("INCONCLUSO", "; ".join(inconclusives), metrics)
    return _criterion("PASA", None, metrics)


# ---------------------------------------------------------------------------
# Evaluación de `reloj`
# ---------------------------------------------------------------------------


def _eval_reloj_one(bundle: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    if bundle.get("error"):
        return _criterion("INCONCLUSO", bundle["error"])
    apply_op, aerr = _check_op_times(bundle.get("apply_op"), ("env.apply",))
    if apply_op is None or apply_op["status"] != "done":
        return _criterion("INCONCLUSO", f"apply_op:{aerr or apply_op['status']}")
    readings = bundle.get("readings")
    if not isinstance(readings, dict):
        return _criterion("INCONCLUSO", "readings_invalido")

    doc_key = bundle["doc_key"]
    base_dt: datetime.datetime = bundle["parsed"]["base_dt"]
    a_min, a_max = _accel_bounds(doc_key, manifest)
    t_apply_res = float(apply_op["t_result_ms"])

    pts: dict[str, tuple[float, float, datetime.datetime]] = {}
    inconclusives: list[str] = []
    failures: list[str] = []

    for rk in READING_KEYS:
        rec = readings.get(rk)
        if rec is None:
            inconclusives.append(f"lectura_ausente:{rk}")
            continue
        allowed_verbs = ("env.apply", "env.read") if rk == "0" else ("env.read",)
        op, oerr = _check_op_times(rec, allowed_verbs)
        if op is None or op["status"] != "done" or not valid_env_read(op.get("read")):
            inconclusives.append(f"lectura_invalida:{rk}")
            continue
        obs_dt = _parse_env_date(op["read"]["env"]["date"])
        if obs_dt is None:
            inconclusives.append(f"fecha_invalida:{rk}")
            continue
        t_res = float(op["t_result_ms"])
        elapsed_s = (t_res - t_apply_res) / 1000.0
        if elapsed_s < 0.0:
            inconclusives.append(f"orden_tiempos_invalido:{rk}")
            continue
        lo, hi = READ_WINDOWS_S[rk]
        if not (lo <= elapsed_s <= hi):
            inconclusives.append(f"lectura_fuera_de_ventana:{rk}")
        ok_clk, _ = _clock_within_tol(base_dt, obs_dt, elapsed_s, a_min, a_max)
        if not ok_clk:
            failures.append(f"reloj_fuera_de_ritmo:{rk}")
        pts[rk] = (t_res, elapsed_s, obs_dt)

    # Monotonicidad entre los hitos disponibles
    ordered_present = [pts[rk] for rk in READING_KEYS if rk in pts]
    for i in range(1, len(ordered_present)):
        if ordered_present[i][2] < ordered_present[i - 1][2]:
            failures.append("reloj_retrocede")
            break

    # Avance estricto
    measured_accel: float | None = None
    if "0" in pts and "300" in pts:
        dt_real_s = (pts["300"][0] - pts["0"][0]) / 1000.0
        dt_game_s = (pts["300"][2] - pts["0"][2]).total_seconds()
        if dt_real_s > 0.0:
            measured_accel = round(dt_game_s / dt_real_s, 3)
            min_exp_300_min = (dt_real_s * a_min) / 60.0
            if min_exp_300_min >= MIN_CLOCK_ADVANCE_STRICT_MIN:
                if pts["300"][2] <= pts["0"][2]:
                    failures.append("reloj_parado:0_a_300")
                if "60" in pts and pts["300"][2] <= pts["60"][2]:
                    failures.append("reloj_parado:60_a_300")
            elif pts["300"][2] <= pts["0"][2]:
                inconclusives.append("aceleracion_insuficiente_para_probar_avance")

    if "0" in pts and "60" in pts:
        dt_real_60_s = (pts["60"][0] - pts["0"][0]) / 1000.0
        if dt_real_60_s > 0.0 and (dt_real_60_s * a_min) / 60.0 >= MIN_CLOCK_ADVANCE_STRICT_MIN:
            if pts["60"][2] <= pts["0"][2]:
                failures.append("reloj_parado:0_a_60")

    metrics = {
        "accel_range": [a_min, a_max],
        "measured_accel": measured_accel,
        "dates": {rk: pts[rk][2].strftime("%Y-%m-%d %H:%M") for rk in READING_KEYS if rk in pts},
    }
    if failures:
        return _criterion("FALLA", "; ".join(failures), metrics)
    if inconclusives:
        return _criterion("INCONCLUSO", "; ".join(inconclusives), metrics)
    return _criterion("PASA", None, metrics)


def _eval_reloj(doc_bundles: dict[str, dict[str, Any]], manifest: dict[str, Any]) -> dict[str, Any]:
    parts = {dk: _eval_reloj_one(doc_bundles[dk], manifest) for dk in DOC_KEYS}
    return _combine_subverdicts(parts)


# ---------------------------------------------------------------------------
# Evaluación de `juez`
# ---------------------------------------------------------------------------


def _eval_juez_point(
    expected_asked: dict[str, Any],
    op: dict[str, Any] | None,
    api_env: Any,
    hour_ok: bool,
) -> dict[str, Any]:
    if op is None:
        return _criterion("INCONCLUSO", "lectura_ausente")
    if op.get("status") != "done" or not valid_env_read(op.get("read")):
        return _criterion("INCONCLUSO", "lectura_cruda_invalida")
    if not isinstance(api_env, dict):
        return _criterion("INCONCLUSO", "api_env_ausente")
    if api_env.get("ok") is not True:
        return _criterion("INCONCLUSO", "api_env_ok_invalido")
    if not valid_env_read({"env": api_env.get("env")}):
        return _criterion("INCONCLUSO", "api_env_env_invalido")
    if not isinstance(api_env.get("match"), bool):
        return _criterion("INCONCLUSO", "api_env_match_invalido")
    got_diffs = api_env.get("diffs")
    if not isinstance(got_diffs, list) or not all(isinstance(d, str) for d in got_diffs):
        return _criterion("INCONCLUSO", "api_env_diffs_invalido")
    if not isinstance(api_env.get("asked"), dict) or not isinstance(api_env.get("last"), dict):
        return _criterion("INCONCLUSO", "api_env_incompleto")

    if api_env["last"].get("op_id") != op.get("op_id"):
        return _criterion(
            "INCONCLUSO",
            "api_env_op_id_no_coincide",
            {"api_op_id": api_env["last"].get("op_id"), "read_op_id": op.get("op_id")},
        )

    raw_env = op["read"]["env"]
    if api_env["env"] != raw_env:
        return _criterion("FALLA", "api_env_lectura_alterada", {"api_env": api_env["env"], "raw_env": raw_env})

    if api_env["asked"] != expected_asked:
        return _criterion(
            "FALLA",
            "api_env_asked_distinto_del_doc",
            {"api_asked": api_env["asked"], "expected_asked": expected_asked},
        )

    exp_match, exp_diffs = independent_judge_env(expected_asked, raw_env, hour_ok=hour_ok)
    got_match = api_env["match"]
    has_dups = len(got_diffs) != len(set(got_diffs))
    unknown_fields = [d for d in got_diffs if d not in _DIFF_FIELDS]
    if got_match is not exp_match or has_dups or unknown_fields or set(got_diffs) != set(exp_diffs):
        return _criterion(
            "FALLA",
            "juez_no_coincide",
            {
                "got_match": got_match,
                "exp_match": exp_match,
                "got_diffs": got_diffs,
                "exp_diffs": exp_diffs,
                "apply_hour_ok": hour_ok,
            },
        )

    return _criterion("PASA", None, {"match": got_match, "diffs": got_diffs, "apply_hour_ok": hour_ok})


def _eval_juez(doc_bundles: dict[str, dict[str, Any]], neg_sin_nieve_ctx: dict[str, Any] | None) -> dict[str, Any]:
    parts: dict[str, dict[str, Any]] = {}
    for dk in DOC_KEYS:
        b = doc_bundles[dk]
        if b.get("error"):
            parts[dk] = _criterion("INCONCLUSO", b["error"])
            continue
        apply_op, aerr = _check_op_times(b.get("apply_op"), ("env.apply",))
        if apply_op is None or apply_op["status"] != "done" or not valid_env_read(apply_op.get("read")):
            reason = aerr if apply_op is None else (
                apply_op["status"] if apply_op["status"] != "done" else "lectura_invalida"
            )
            parts[dk] = _criterion("INCONCLUSO", f"apply_op:{reason}")
            continue
        readings = b.get("readings")
        if not isinstance(readings, dict):
            parts[dk] = _criterion("INCONCLUSO", "readings_invalido")
            continue
        expected_asked = b["parsed"]["expected_asked"]
        apply_hour_ok = independent_hour_ok(expected_asked, apply_op["read"]["env"])
        for rk in READING_KEYS:
            rec = readings.get(rk)
            if not isinstance(rec, dict):
                parts[f"{dk}:{rk}"] = _criterion("INCONCLUSO", "lectura_ausente")
            else:
                parts[f"{dk}:{rk}"] = _eval_juez_point(
                    expected_asked,
                    rec,
                    rec.get("api_env"),
                    hour_ok=apply_hour_ok,
                )

    if neg_sin_nieve_ctx is not None:
        neg_apply = neg_sin_nieve_ctx.get("apply_op")
        if (
            not isinstance(neg_apply, dict)
            or neg_apply.get("status") != "done"
            or not valid_env_read(neg_apply.get("read"))
        ):
            parts["neg_sin_nieve"] = _criterion("INCONCLUSO", "neg_sin_nieve_apply_invalido")
        else:
            neg_hour_ok = independent_hour_ok(
                neg_sin_nieve_ctx["expected_asked"],
                neg_apply["read"]["env"],
            )
            parts["neg_sin_nieve"] = _eval_juez_point(
                neg_sin_nieve_ctx["expected_asked"],
                neg_sin_nieve_ctx["after_read"],
                neg_sin_nieve_ctx["api_env"],
                hour_ok=neg_hour_ok,
            )
    else:
        parts["neg_sin_nieve"] = _criterion("INCONCLUSO", "neg_sin_nieve_no_disponible")

    return _combine_subverdicts(parts)


# ---------------------------------------------------------------------------
# Evaluación de `neg_sin_nieve`
# ---------------------------------------------------------------------------


def _eval_neg_sin_nieve(run_dir: Path, manifest: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
    data, err = _read_json_obj(run_dir / "neg_sin_nieve.json")
    if data is None:
        return _criterion("INCONCLUSO", f"neg_sin_nieve:{err}"), None

    parsed, derr = parse_doc_ambient(data.get("doc"))
    if parsed is None:
        return _criterion("INCONCLUSO", f"neg_sin_nieve:{derr}"), None
    if parsed["has_snow"]:
        return _criterion("INCONCLUSO", "neg_sin_nieve_doc_trae_nieve"), None

    prereq, perr = _check_op_times(data.get("prereq_read"), ("env.read", "env.apply"))
    apply_op, aerr = _check_op_times(data.get("apply_op"), ("env.apply",))
    after, rerr = _check_op_times(data.get("after_read"), ("env.read",))
    if prereq is None or apply_op is None or after is None:
        return _criterion("INCONCLUSO", f"neg_sin_nieve_op_invalida:{perr or aerr or rerr}"), None

    if not (
        float(prereq["t_result_ms"])
        <= float(apply_op["t_req_ms"])
        <= float(apply_op["t_result_ms"])
        <= float(after["t_req_ms"])
        <= float(after["t_result_ms"])
    ):
        return _criterion("INCONCLUSO", "neg_sin_nieve_orden_tiempos_invalido"), None

    if prereq["status"] != "done" or not valid_env_read(prereq.get("read")):
        return _criterion("INCONCLUSO", "neg_sin_nieve_prereq_invalido"), None

    prereq_snow = int(prereq["read"]["env"]["snow_m"])
    if abs(prereq_snow - NEG_SIN_NIEVE_PREREQ_SNOW_M) > TOL_PHEN_M:
        return _criterion(
            "INCONCLUSO",
            "neg_sin_nieve_prereq_sin_nieve_800",
            {"prereq_snow_m": prereq_snow},
        ), None

    juez_ctx = {
        "expected_asked": parsed["expected_asked"],
        "apply_op": apply_op,
        "after_read": after,
        "api_env": data.get("api_env"),
        "apply_t_req_ms": float(apply_op["t_req_ms"]),
    }

    if apply_op["status"] != "done":
        return _criterion("FALLA", f"apply_{apply_op['status']}:{apply_op.get('reason')}"), juez_ctx
    if not valid_env_read(apply_op.get("read")):
        return _criterion("INCONCLUSO", "neg_sin_nieve_apply_lectura_invalida"), juez_ctx
    if after["status"] != "done":
        return _criterion("FALLA", f"after_{after['status']}:{after.get('reason')}"), juez_ctx
    if not valid_env_read(after.get("read")):
        return _criterion("INCONCLUSO", "neg_sin_nieve_after_lectura_invalida"), juez_ctx

    a_min, a_max = _accel_bounds(None, manifest)
    t_apply_res = float(apply_op["t_result_ms"])
    failures: list[str] = []

    for label, op in (("apply", apply_op), ("after", after)):
        env = op["read"]["env"]
        snow_m = int(env["snow_m"])
        if abs(snow_m - prereq_snow) > TOL_PHEN_M or abs(snow_m - NEG_SIN_NIEVE_PREREQ_SNOW_M) > TOL_PHEN_M:
            failures.append(f"nieve_tocada:{label}={snow_m}")
        bad_other = _check_weather_values(parsed["expected_asked"], env)
        if bad_other:
            failures.append(f"otros_campos_{label}:{','.join(bad_other)}")
        obs_dt = _parse_env_date(env["date"])
        if obs_dt is None:
            return _criterion("INCONCLUSO", f"neg_sin_nieve_fecha_invalida:{label}"), juez_ctx
        elapsed_s = max(0.0, (float(op["t_result_ms"]) - t_apply_res) / 1000.0)
        ok_clk, _ = _clock_within_tol(parsed["base_dt"], obs_dt, elapsed_s, a_min, a_max)
        if not ok_clk:
            failures.append(f"hora_no_aplicada:{label}")

    metrics = {
        "prereq_snow_m": prereq_snow,
        "apply_snow_m": int(apply_op["read"]["env"]["snow_m"]),
        "after_snow_m": int(after["read"]["env"]["snow_m"]),
    }
    if failures:
        return _criterion("FALLA", "; ".join(failures), metrics), juez_ctx
    return _criterion("PASA", None, metrics), juez_ctx


# ---------------------------------------------------------------------------
# Evaluación de `neg_bad_args`
# ---------------------------------------------------------------------------


def _eval_one_bad_args(rec: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    before, berr = _check_op_times(rec.get("before_read"), ("env.read",))
    attempt, aerr = _check_op_times(rec.get("attempt_op"), ("env.apply",))
    after, rerr = _check_op_times(rec.get("after_read"), ("env.read",))
    if before is None or attempt is None or after is None:
        return _criterion("INCONCLUSO", f"bad_args_op_invalida:{berr or aerr or rerr}")

    if not (
        float(before["t_result_ms"])
        <= float(attempt["t_req_ms"])
        <= float(attempt["t_result_ms"])
        <= float(after["t_req_ms"])
        <= float(after["t_result_ms"])
    ):
        return _criterion("INCONCLUSO", "bad_args_orden_tiempos_invalido")

    if before["status"] != "done" or not valid_env_read(before.get("read")):
        return _criterion("INCONCLUSO", "bad_args_before_invalido")
    before_env = before["read"]["env"]
    before_dt = _parse_env_date(before_env["date"])
    if before_dt is None:
        return _criterion("INCONCLUSO", "bad_args_before_fecha_invalida")

    args = attempt.get("args")
    if not isinstance(args, dict) or not _is_int(args.get("f2")) or args["f2"] != 1:
        return _criterion("INCONCLUSO", "bad_args_sin_f2_1")
    if check_env_apply_args(args) == "":
        return _criterion("INCONCLUSO", "args_no_invalidos")

    if attempt["status"] != "rejected" or attempt.get("reason") != "bad_args":
        return _criterion(
            "FALLA",
            "rechazo_bad_args_incorrecto",
            {"status": attempt["status"], "reason": attempt.get("reason")},
        )
    if attempt.get("read") != {}:
        return _criterion("FALLA", "read_no_vacio_en_rechazo", {"read": attempt.get("read")})

    if after["status"] != "done":
        return _criterion("FALLA", f"after_read_{after['status']}:{after.get('reason')}")
    if not valid_env_read(after.get("read")):
        return _criterion("INCONCLUSO", "bad_args_after_invalido")

    after_env = after["read"]["env"]
    after_dt = _parse_env_date(after_env["date"])
    if after_dt is None:
        return _criterion("INCONCLUSO", "bad_args_after_fecha_invalida")

    changed: list[str] = []
    if int(after_env["frozen"]) != int(before_env["frozen"]):
        changed.append("frozen")
    for k in _PHEN_KEYS:
        if abs(int(after_env[k]) - int(before_env[k])) > TOL_PHEN_M:
            changed.append(k)
    if abs(int(after_env["wind_mmps"]) - int(before_env["wind_mmps"])) > TOL_WIND_MMPS:
        changed.append("wind_mmps")

    a_min, a_max = _accel_bounds(None, manifest)
    elapsed_s = (float(after["t_result_ms"]) - float(before["t_result_ms"])) / 1000.0
    ok_clk, _ = _clock_within_tol(before_dt, after_dt, elapsed_s, a_min, a_max)
    if after_dt < before_dt or not ok_clk:
        changed.append("date")

    if changed:
        return _criterion(
            "FALLA",
            f"estado_cambiado_tras_bad_args:{','.join(changed)}",
            {"changed": changed, "before": before_env, "after": after_env},
        )
    return _criterion("PASA", None, {"before": before_env, "after": after_env})


def _eval_neg_bad_args(run_dir: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    rows, err = _read_jsonl_objs(run_dir / "neg_bad_args.jsonl")
    if rows is None:
        return _criterion("INCONCLUSO", f"neg_bad_args:{err}")
    if not rows:
        return _criterion("INCONCLUSO", "neg_bad_args_vacio")
    parts = {f"case_{i}": _eval_one_bad_args(rec, manifest) for i, rec in enumerate(rows)}
    return _combine_subverdicts(parts)


# ---------------------------------------------------------------------------
# Evaluación de `capturas`
# ---------------------------------------------------------------------------


def _inspect_image_bytes(raw: bytes) -> dict[str, Any] | None:
    if len(raw) >= 24 and raw.startswith(b"\x89PNG\r\n\x1a\n") and raw[12:16] == b"IHDR":
        w, h = struct.unpack(">II", raw[16:24])
        if w > 0 and h > 0:
            return {"format": "png", "width": w, "height": h, "bytes": len(raw)}
        return None
    if len(raw) >= 16 and raw.startswith(b"\xff\xd8\xff"):
        return {"format": "jpeg", "bytes": len(raw)}
    if len(raw) >= 26 and raw.startswith(b"BM"):
        w, h = struct.unpack("<ii", raw[18:26])
        if w > 0 and h != 0:
            return {"format": "bmp", "width": w, "height": abs(h), "bytes": len(raw)}
        return None
    return None


def _capture_review_meta() -> dict[str, Any]:
    return {
        "visual_content_verified": False,
        "requires_human_review": True,
        "human_review_note": HUMAN_REVIEW_NOTE,
    }


def _eval_capturas(
    run_dir: Path,
    manifest: dict[str, Any],
    doc_bundles: dict[str, dict[str, Any]],
    neg_sin_nieve_ctx: dict[str, Any] | None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    review_files: dict[str, Any] = {}
    meta = _capture_review_meta()

    data, err = _read_json_obj(run_dir / "captures.json")
    if data is None:
        return _criterion("INCONCLUSO", f"captures:{err}", meta), review_files

    client_pid = int(manifest["client_pid"])
    resolved_root = run_dir.resolve()

    # Recolectar todos los apply para detectar solapamiento de ambientes
    all_applies: list[tuple[str, float]] = []
    for dk in DOC_KEYS:
        b = doc_bundles[dk]
        ap = b.get("apply_op")
        if isinstance(ap, dict) and _is_finite(ap.get("t_req_ms")):
            all_applies.append((dk, float(ap["t_req_ms"])))
    if neg_sin_nieve_ctx is not None and _is_finite(neg_sin_nieve_ctx.get("apply_t_req_ms")):
        all_applies.append(("neg_sin_nieve", float(neg_sin_nieve_ctx["apply_t_req_ms"])))

    parts: dict[str, dict[str, Any]] = {}
    seen_sha: dict[str, str] = {}
    seen_path: dict[str, str] = {}

    for dk in DOC_KEYS:
        entry = data.get(dk)
        if not isinstance(entry, dict):
            parts[dk] = _criterion("INCONCLUSO", "captura_ausente")
            continue

        rel_path = entry.get("path")
        t_ms = entry.get("t_ms")
        win_pid = entry.get("window_pid")
        win_title = entry.get("window_title")
        doc_id = entry.get("doc_id")
        decl_sha = entry.get("sha256")

        if (
            not isinstance(rel_path, str)
            or not rel_path.strip()
            or not _is_finite(t_ms)
            or not _is_int(win_pid)
            or win_pid <= 0
            or not isinstance(win_title, str)
            or not win_title.strip()
            or not isinstance(doc_id, str)
            or not doc_id.strip()
            or not _is_hex(decl_sha, _HEX64_RE)
        ):
            parts[dk] = _criterion("INCONCLUSO", "captura_metadatos_invalidos")
            continue

        p_obj = Path(rel_path)
        if p_obj.is_absolute():
            parts[dk] = _criterion("INCONCLUSO", "captura_ruta_absoluta")
            continue
        try:
            resolved_img = (resolved_root / p_obj).resolve()
            resolved_img.relative_to(resolved_root)
        except (OSError, ValueError):
            parts[dk] = _criterion("INCONCLUSO", "captura_ruta_fuera_de_run_dir")
            continue

        if not resolved_img.is_file():
            parts[dk] = _criterion("INCONCLUSO", "captura_archivo_ausente")
            continue
        try:
            raw = resolved_img.read_bytes()
        except OSError:
            parts[dk] = _criterion("INCONCLUSO", "captura_archivo_ilegible")
            continue
        if not raw:
            parts[dk] = _criterion("INCONCLUSO", "captura_archivo_vacio")
            continue

        img_info = _inspect_image_bytes(raw)
        if img_info is None:
            parts[dk] = _criterion("INCONCLUSO", "captura_formato_invalido")
            continue

        actual_sha = hashlib.sha256(raw).hexdigest()
        review_files[dk] = {"path": rel_path, "sha256": actual_sha, "window_pid": win_pid, "t_ms": float(t_ms)}

        failures: list[str] = []
        inconclusives: list[str] = []

        if actual_sha.lower() != decl_sha.lower():
            failures.append("captura_sha256_no_coincide")
        if int(win_pid) != client_pid:
            failures.append(f"captura_pid_distinto:{win_pid}!={client_pid}")

        path_key = str(resolved_img).lower()
        if path_key in seen_path:
            failures.append(f"captura_repetida:misma_ruta_que_{seen_path[path_key]}")
        else:
            seen_path[path_key] = dk

        if actual_sha in seen_sha:
            failures.append(f"captura_repetida:mismo_sha256_que_{seen_sha[actual_sha]}")
        else:
            seen_sha[actual_sha] = dk

        b = doc_bundles[dk]
        if b.get("error"):
            inconclusives.append("captura_sin_doc_valido")
        else:
            if doc_id != b["parsed"]["doc_id"]:
                failures.append("captura_doc_id_no_coincide")
            ap = b.get("apply_op")
            rd = b.get("readings") if isinstance(b.get("readings"), dict) else {}
            r300 = rd.get("300") if isinstance(rd, dict) else None
            t_cap = float(t_ms)
            t_start = float(ap["t_result_ms"]) if isinstance(ap, dict) and _is_finite(ap.get("t_result_ms")) else None
            t_end = (
                float(r300["t_result_ms"])
                if isinstance(r300, dict) and _is_finite(r300.get("t_result_ms"))
                else None
            )
            if t_start is not None and t_cap < t_start:
                failures.append("captura_antes_de_apply")
            if t_end is not None and t_cap > t_end:
                failures.append("captura_despues_de_ventana")
            if t_start is not None:
                for other_k, other_req in all_applies:
                    if other_k != dk and t_start < other_req <= t_cap:
                        failures.append(f"captura_otro_ambiente_encima:{other_k}")
                        break
            if t_start is None or t_end is None:
                inconclusives.append("captura_sin_ventana_doc")

        cap_metrics = {
            "path": rel_path,
            "sha256": actual_sha,
            "window_pid": win_pid,
            "window_title": win_title,
            "t_ms": float(t_ms),
            "image": img_info,
        }
        if failures:
            parts[dk] = _criterion("FALLA", "; ".join(failures), cap_metrics)
        elif inconclusives:
            parts[dk] = _criterion("INCONCLUSO", "; ".join(inconclusives), cap_metrics)
        else:
            parts[dk] = _criterion("PASA", None, cap_metrics)

    return _combine_subverdicts(parts, extra_metrics=meta), review_files


# ---------------------------------------------------------------------------
# Punto de entrada público
# ---------------------------------------------------------------------------


def evaluate(run_dir: str | Path) -> dict[str, Any]:
    """Evalúa la carpeta de evidencia de ambiente (B7) sin efectos secundarios."""
    root = Path(run_dir)
    manifest, manifest_err = _validate_manifest(root)
    if manifest is None:
        criteria = {
            cid: _criterion("INCONCLUSO", manifest_err, _capture_review_meta() if cid == "capturas" else None)
            for cid in CRITERIA_ORDER
        }
        return {
            "schema": SCHEMA_VERDICT,
            "verdict": "INCONCLUSO",
            "exit_code": EXIT_CODES["INCONCLUSO"],
            "human_review": {"required": True, "note": HUMAN_REVIEW_NOTE, "captures": {}},
            "criteria": criteria,
        }

    doc_bundles = {dk: _load_doc_bundle(root, dk) for dk in DOC_KEYS}
    neg_sin_nieve_res, neg_sin_nieve_ctx = _eval_neg_sin_nieve(root, manifest)
    capturas_res, review_files = _eval_capturas(root, manifest, doc_bundles, neg_sin_nieve_ctx)

    criteria = {
        "doc_dia": _eval_doc(doc_bundles["doc_dia"], manifest),
        "doc_nieve": _eval_doc(doc_bundles["doc_nieve"], manifest),
        "doc_noche": _eval_doc(doc_bundles["doc_noche"], manifest),
        "reloj": _eval_reloj(doc_bundles, manifest),
        "juez": _eval_juez(doc_bundles, neg_sin_nieve_ctx),
        "neg_sin_nieve": neg_sin_nieve_res,
        "neg_bad_args": _eval_neg_bad_args(root, manifest),
        "capturas": capturas_res,
    }
    global_verdict = _aggregate_verdict([criteria[cid]["verdict"] for cid in CRITERIA_ORDER])
    return {
        "schema": SCHEMA_VERDICT,
        "verdict": global_verdict,
        "exit_code": EXIT_CODES[global_verdict],
        "human_review": {"required": True, "note": HUMAN_REVIEW_NOTE, "captures": review_files},
        "criteria": criteria,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluador puro de evidencia de ambiente (B7 §7).")
    parser.add_argument("run_dir", help="Carpeta de evidencia de la corrida de ambiente.")
    parser.add_argument("--out", help="Ruta opcional donde escribir verdict.json.")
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
