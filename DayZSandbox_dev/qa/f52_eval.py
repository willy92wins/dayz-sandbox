"""Oráculo puro de la partida F5.2 (GO real de la toma y desfase medido).

Evalúa la evidencia en disco conforme al contrato `qa/F52_EVIDENCIA.md` y los
criterios en partida P1–P6 de `plans/2026-12-02-m1-f5-tomas-2-brief.md` (§2–§5, §8)
y `plans/2026-12-02-tanda-willy-f52.md`.

Solo biblioteca estándar más imports sin modificar de `qa/f4_eval.py` y los
validadores puros del backend (`take_skew`, `take_live`, `camera_live`, `actor_wire`).
`evaluate(run_dir)` no tiene efectos secundarios y nunca escribe en disco.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

QA_DIR = Path(__file__).resolve().parent
DEV_ROOT = QA_DIR.parent
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import f4_eval  # noqa: E402
from app.backend.actor_wire import valid_actor_read  # noqa: E402
from app.backend.camera_live import valid_cam_read  # noqa: E402
from app.backend.take_live import valid_take_read  # noqa: E402
from app.backend.take_skew import delta_of, q4_ok, valid_skew_read, variation  # noqa: E402

# ---------------------------------------------------------------------------
# Constantes normativas con procedencia explícita
# ---------------------------------------------------------------------------

SCHEMA_MANIFEST = "dsbx-f52-evidence/1"
SCHEMA_VERDICT = "dsbx-f52-verdict/1"

CRITERIA_ORDER = ("P1", "P2", "P3", "P4", "P5", "P6")
TAKES_ORDER = ("T1", "T2", "T3", "T4", "T5", "T6", "T7")

# Veredictos en minúscula según contrato F5.2 y take_skew.py.
EXIT_CODES = {"pasa": 0, "falla": 1, "inconcluso": 2}

# Builds reales de DayZ (DSBX_Wire.c:160, bridge.py:463, qa/f3_eval.py:54).
VALID_BUILDS = frozenset({"diag", "retail"})
CORE_MOD_TOKEN = "dayzsandbox"
ADAPTER_MOD_TOKEN = "dayzsandbox_expansion"

# Los 8 gestos certificados del adaptador (DSBX_ExpEngine.c:172-183).
CERTIFIED_EMOTES = frozenset({
    "EmoteNod",
    "EmoteShake",
    "EmoteShrug",
    "EmoteClap",
    "EmoteMove",
    "EmoteDown",
    "EmoteCome",
    "EmoteTauntThink",
})

# Reutilizadas sin cambios de qa/f4_eval.py.
VIEW_PLAYER_MAX_DIST_M = f4_eval.VIEW_PLAYER_MAX_DIST_M  # 5.0 m (f4_eval.py:169)
HUD_REQUIRED_HIDE_MASK = f4_eval.HUD_REQUIRED_HIDE_MASK  # 387 (f4_eval.py:140)
CLOCK_JITTER_MS = f4_eval.CLOCK_JITTER_MS  # 50.0 ms (f4_eval.py:178)

# Cotas de P1–P6 (brief §5 y contrato F52_EVIDENCIA.md).
RESTORE_MAX_MS = 1000.0
STOP_WINDOW_MIN_MS = 2500.0
STOP_WINDOW_MAX_MS = 3500.0
ACTOR_STILL_MAX_DRIFT_M = 0.5  # ONCE_SETTLE_M (qa/f3_eval.py:91)
ACTOR_STILL_MIN_SPAN_MS = 2000.0
ACTOR_STILL_MAX_GAP_MS = 1000.0  # SAMPLE_MAX_GAP_MS (qa/f3_eval.py:93)
SECOND_STOP_MAX_DELAY_MS = 2000.0
NEG_MIN_WAIT_MS = 500.0
NEG_BRACKET_MAX_MS = 250.0
NATURAL_END_NEAR_TOL_MS = 500.0
DEADMAN_RELEASE_EXTRA_MS = 2000.0
DEADMAN_NATURAL_MARGIN_MS = 250.0
SERVER_DEADMAN_STUCK_MS = 1000
LEASE_MIN_MS = 1000
LEASE_MAX_MS = 60000
SKEW_LIMIT_MS = 100

_WALL_RE = re.compile(r"^(\d{2}):(\d{2}):(\d{2})\.(\d{3})$")
_LINE_WALL_RE = re.compile(r"^\s*(\d{2}:\d{2}:\d{2}\.\d{3})\b")
_LEASE_LOST_RE = re.compile(r"\[DSBX\]\s+lease lost\s+age_ms=(-?\d+)\s+tick_ms=(\d+)")
_QA_TAKE_RE = re.compile(r"\[DSBX_QA_TAKE\]\s+kind=take\s+tick_ms=(\d+)\s+read=(\{.*\})\s*$")
_QA_DAMAGE_RE = re.compile(
    r"\[DSBX_QA_TAKE\]\s+kind=damage\s+tick_ms=(\d+)\s+uid=(\S+)\s+allow_damage=([01])\s+take_id=(\S*)\s+state=(\S+)"
)


# ---------------------------------------------------------------------------
# Utilidades comunes (reutilizando primitivos de f4_eval)
# ---------------------------------------------------------------------------


def _criterion(verdict: str, reason: str | None, metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "verdict": verdict,
        "reason": reason,
        "metrics": {} if metrics is None else dict(metrics),
    }


def _aggregate_verdict(verdicts: list[str]) -> str:
    if any(v == "falla" for v in verdicts):
        return "falla"
    if any(v != "pasa" for v in verdicts):
        return "inconcluso"
    return "pasa"


def _combine_subverdicts(parts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    verdicts = [p["verdict"] for p in parts.values()]
    agg = _aggregate_verdict(verdicts)
    if agg == "pasa":
        return _criterion("pasa", None, parts)
    if agg == "falla":
        reasons = [
            f"{k}:{p['reason']}" if p.get("reason") else k
            for k, p in parts.items()
            if p["verdict"] == "falla"
        ]
        return _criterion("falla", "; ".join(reasons), parts)
    reasons = [
        f"{k}:{p['reason']}" if p.get("reason") else k
        for k, p in parts.items()
        if p["verdict"] != "pasa"
    ]
    return _criterion("inconcluso", "; ".join(reasons), parts)


def _valid_take_id(val: Any) -> bool:
    if not isinstance(val, str) or val == "":
        return False
    try:
        return len(val.encode("utf-8")) <= 64
    except UnicodeEncodeError:
        return False


def _wall_to_ms(val: Any) -> float | None:
    if not isinstance(val, str):
        return None
    m = _WALL_RE.fullmatch(val.strip())
    if m is None:
        return None
    hh, mm, ss, ms = int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4))
    if not (0 <= hh <= 23 and 0 <= mm <= 59 and 0 <= ss <= 59 and 0 <= ms <= 999):
        return None
    return float(((hh * 3600 + mm * 60 + ss) * 1000) + ms)


def _anchor_wall_to_harness_ms(wall_str: str, anchor_t_ms: float, anchor_wall_ms: float) -> float | None:
    line_ms = _wall_to_ms(wall_str)
    if line_ms is None:
        return None
    delta = line_ms - anchor_wall_ms
    if delta < -43_200_000.0:
        delta += 86_400_000.0
    elif delta > 43_200_000.0:
        delta -= 86_400_000.0
    return anchor_t_ms + delta


def _dist_xz_m(x1_mm: int, z1_mm: int, x2_mm: int, z2_mm: int) -> float:
    dx = (x2_mm - x1_mm) / 1000.0
    dz = (z2_mm - z1_mm) / 1000.0
    return math.hypot(dx, dz)


def _effective_uncertainty(manifest: dict[str, Any], take_data: dict[str, Any]) -> float:
    base = float(manifest["clock_uncertainty_ms"])
    override = take_data.get("clock_uncertainty_ms")
    if override is not None and f4_eval._is_finite(override) and float(override) >= 0.0:
        return max(base, float(override))
    return base


def _scene_actors(manifest: dict[str, Any]) -> tuple[str, str]:
    actors = manifest["scene"]["actors"]
    move_id = next(a["actor_id"] for a in actors if a["kind"] == "move")
    gesture_id = next(a["actor_id"] for a in actors if a["kind"] == "gesture")
    return move_id, gesture_id


# ---------------------------------------------------------------------------
# Validación del manifiesto y cabecera común de tomas
# ---------------------------------------------------------------------------


def _validate_manifest(run_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    manifest, err = f4_eval._read_json_obj(run_dir / "manifest.json")
    if manifest is None:
        return None, "manifest_ausente" if err == "archivo_ausente" else "manifest_corrupto"
    if manifest.get("schema") != SCHEMA_MANIFEST:
        return None, "manifest_schema_invalido"
    if not f4_eval._is_hex(manifest.get("git_head"), f4_eval._HEX40_RE):
        return None, "manifest_incompleto:git_head"
    if not isinstance(manifest.get("git_dirty"), bool):
        return None, "manifest_incompleto:git_dirty"
    if manifest["git_dirty"] is True:
        return None, "git_dirty"
    if manifest.get("build") not in VALID_BUILDS:
        return None, "manifest_build_invalido"
    dayz_ver = manifest.get("dayz_version")
    if not isinstance(dayz_ver, str) or not dayz_ver.strip():
        return None, "manifest_incompleto:dayz_version"
    probe_ver = manifest.get("probe_version")
    if not isinstance(probe_ver, str) or not probe_ver.strip():
        return None, "manifest_incompleto:probe_version"

    pbos = manifest.get("pbo_sha256")
    if not isinstance(pbos, dict):
        return None, "manifest_incompleto:pbo_sha256"
    for req_key in ("core", "adapter", "qa_probe_client"):
        if not f4_eval._is_hex(pbos.get(req_key), f4_eval._HEX64_RE):
            return None, f"manifest_incompleto:pbo_sha256.{req_key}"
    for k, v in pbos.items():
        if k in ("core", "adapter", "qa_probe_client"):
            continue
        if v is not None and not f4_eval._is_hex(v, f4_eval._HEX64_RE):
            return None, f"manifest_incompleto:pbo_sha256.{k}"

    mods = manifest.get("mods")
    if not isinstance(mods, dict):
        return None, "manifest_incompleto:mods"
    srv_mods = mods.get("server")
    cli_mods = mods.get("client")
    if not isinstance(srv_mods, str) or not srv_mods.strip():
        return None, "manifest_incompleto:mods.server"
    if not isinstance(cli_mods, str) or not cli_mods.strip():
        return None, "manifest_incompleto:mods.client"
    srv_tokens = f4_eval._mod_tokens(srv_mods)
    cli_tokens = f4_eval._mod_tokens(cli_mods)
    if CORE_MOD_TOKEN not in srv_tokens:
        return None, "manifest_mod_sin_core:server"
    if ADAPTER_MOD_TOKEN not in srv_tokens:
        return None, "manifest_mod_sin_adapter:server"
    if CORE_MOD_TOKEN not in cli_tokens:
        return None, "manifest_mod_sin_core:client"

    lease_ms = manifest.get("lease_ms")
    if not f4_eval._is_int(lease_ms) or not (LEASE_MIN_MS <= lease_ms <= LEASE_MAX_MS):
        return None, "manifest_incompleto:lease_ms"
    unc = manifest.get("clock_uncertainty_ms")
    if not f4_eval._is_finite(unc) or float(unc) < 0.0:
        return None, "manifest_incompleto:clock_uncertainty_ms"
    started = manifest.get("started_utc")
    if not isinstance(started, str) or not started.strip():
        return None, "manifest_incompleto:started_utc"
    if not f4_eval._is_finite(manifest.get("t0_ms")):
        return None, "manifest_incompleto:t0_ms"
    if _wall_to_ms(manifest.get("t0_wall")) is None:
        return None, "manifest_incompleto:t0_wall"

    scene = manifest.get("scene")
    if not isinstance(scene, dict):
        return None, "manifest_incompleto:scene"
    if not isinstance(scene.get("doc_id"), str) or not scene["doc_id"].strip():
        return None, "manifest_incompleto:scene.doc_id"
    if not f4_eval._is_int(scene.get("rev")) or scene["rev"] < 0:
        return None, "manifest_incompleto:scene.rev"
    if not isinstance(scene.get("cam_id"), str) or not scene["cam_id"].strip():
        return None, "manifest_incompleto:scene.cam_id"
    if not f4_eval._is_int(scene.get("cam_keys_n")) or scene["cam_keys_n"] < 2:
        return None, "manifest_escena_cam_menos_2_claves"
    if not f4_eval._is_int(scene.get("cam_dur_ms")) or scene["cam_dur_ms"] <= 0:
        return None, "manifest_incompleto:scene.cam_dur_ms"

    actors = scene.get("actors")
    if not isinstance(actors, list) or len(actors) != 2:
        return None, "manifest_escena_actores_invalidos"
    seen_ids: set[str] = set()
    move_n = 0
    gest_n = 0
    for a in actors:
        if not isinstance(a, dict):
            return None, "manifest_escena_actores_invalidos"
        aid = a.get("actor_id")
        if not isinstance(aid, str) or not aid.strip() or aid in seen_ids:
            return None, "manifest_escena_actores_invalidos"
        seen_ids.add(aid)
        kind = a.get("kind")
        if kind == "move":
            if a.get("behaviour") != "ONCE":
                return None, "manifest_escena_actor_no_once"
            move_n += 1
        elif kind == "gesture":
            if a.get("emote") not in CERTIFIED_EMOTES:
                return None, "manifest_escena_gesto_no_certificado"
            gest_n += 1
        else:
            return None, "manifest_escena_actores_invalidos"
    if move_n != 1 or gest_n != 1:
        return None, "manifest_escena_actores_invalidos"

    return manifest, None


def _scan_take_headers(run_dir: Path) -> dict[str, Any]:
    take_id_counts: dict[str, int] = {}
    apply_op_counts: dict[str, int] = {}
    prep_times: list[tuple[int, str, float]] = []
    for idx, name in enumerate(TAKES_ORDER):
        data, _ = f4_eval._read_json_obj(run_dir / "takes" / f"{name}.json")
        if data is None:
            continue
        tid = data.get("take_id")
        if _valid_take_id(tid):
            take_id_counts[tid] = take_id_counts.get(tid, 0) + 1
        sa = data.get("scene_apply")
        if isinstance(sa, dict) and isinstance(sa.get("op_id"), str) and sa["op_id"]:
            op_id = sa["op_id"]
            apply_op_counts[op_id] = apply_op_counts.get(op_id, 0) + 1
        prep = data.get("prepare")
        if isinstance(prep, dict) and f4_eval._is_finite(prep.get("t_req_ms")):
            prep_times.append((idx, name, float(prep["t_req_ms"])))

    order_bad: set[str] = set()
    for a_i in range(len(prep_times)):
        idx_a, name_a, t_a = prep_times[a_i]
        for b_i in range(a_i + 1, len(prep_times)):
            idx_b, name_b, t_b = prep_times[b_i]
            if idx_a < idx_b and t_a >= t_b:
                order_bad.add(name_a)
                order_bad.add(name_b)

    return {
        "take_id_counts": take_id_counts,
        "apply_op_counts": apply_op_counts,
        "order_bad": order_bad,
    }


def _load_take_common(
    run_dir: Path,
    name: str,
    manifest: dict[str, Any],
    scan: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    data, err = f4_eval._read_json_obj(run_dir / "takes" / f"{name}.json")
    if data is None:
        return None, f"{name}:{err}"
    tid = data.get("take_id")
    if not _valid_take_id(tid):
        return None, f"{name}:take_id_invalido"
    if scan["take_id_counts"].get(tid, 0) > 1:
        return None, f"{name}:take_id_duplicado"
    if name in scan["order_bad"]:
        return None, f"{name}:orden_tomas_invalido"

    scene = manifest["scene"]
    if (
        data.get("doc_id") != scene["doc_id"]
        or data.get("rev") != scene["rev"]
        or data.get("cam_id") != scene["cam_id"]
    ):
        return None, f"{name}:metadatos_escena_inconsistentes"

    sa = data.get("scene_apply")
    if not isinstance(sa, dict):
        return None, f"{name}:sin_scene_apply"
    op_id = sa.get("op_id")
    if not isinstance(op_id, str) or not op_id.strip():
        return None, f"{name}:scene_apply_op_id_invalido"
    if scan["apply_op_counts"].get(op_id, 0) > 1:
        return None, f"{name}:escena_no_reaplicada"
    if (
        not f4_eval._is_finite(sa.get("t_req_ms"))
        or not f4_eval._is_finite(sa.get("t_done_ms"))
        or float(sa["t_done_ms"]) < float(sa["t_req_ms"])
        or sa.get("status") not in ("observado", "done")
        or sa.get("doc_id") != scene["doc_id"]
        or sa.get("rev") != scene["rev"]
    ):
        return None, f"{name}:scene_apply_invalido"

    prep = data.get("prepare")
    if (
        not isinstance(prep, dict)
        or not f4_eval._is_finite(prep.get("t_req_ms"))
        or not f4_eval._is_finite(prep.get("t_done_ms"))
        or float(prep["t_done_ms"]) < float(prep["t_req_ms"])
        or prep.get("http_status") != 200
        or float(prep["t_req_ms"]) < float(sa["t_done_ms"])
    ):
        return None, f"{name}:prepare_invalido"

    go = data.get("go")
    if (
        not isinstance(go, dict)
        or not f4_eval._is_finite(go.get("t_req_ms"))
        or not f4_eval._is_finite(go.get("t_done_ms"))
        or float(go["t_done_ms"]) < float(go["t_req_ms"])
        or go.get("http_status") != 200
        or float(go["t_req_ms"]) < float(prep["t_done_ms"])
    ):
        return None, f"{name}:go_invalido"

    if "clock_uncertainty_ms" in data:
        u = data["clock_uncertainty_ms"]
        if not f4_eval._is_finite(u) or float(u) < 0.0:
            return None, f"{name}:clock_uncertainty_invalido"

    return data, None


def _load_probe_jsonl(
    path: Path,
    expected_take_id: str | None,
    *,
    require_chat_open: bool = False,
) -> tuple[list[dict[str, Any]] | None, str | None]:
    rows, err = f4_eval._read_jsonl_objs(path)
    if rows is None:
        return None, f"{path.name}:{err}"
    if not rows:
        return None, f"{path.name}:probe_vacio"

    prev_t: float | None = None
    for idx, rec in enumerate(rows):
        t_ms = rec.get("t_ms")
        if not f4_eval._is_finite(t_ms):
            return None, f"{path.name}:t_invalido:{idx}"
        t_f = float(t_ms)
        if prev_t is not None and t_f < prev_t:
            return None, f"{path.name}:t_no_monotono:{idx}"
        prev_t = t_f

        if rec.get("take_id") != expected_take_id:
            return None, f"{path.name}:probe_take_id_mezclado:{idx}"

        frame = rec.get("frame")
        if not f4_eval._is_int(frame) or frame < 0:
            return None, f"{path.name}:frame_invalido:{idx}"
        if "tick_ms" in rec and (not f4_eval._is_int(rec["tick_ms"]) or rec["tick_ms"] < 0):
            return None, f"{path.name}:tick_ms_invalido:{idx}"

        ca = rec.get("cam_active")
        cp = rec.get("cam_playing")
        cid = rec.get("cam_id")
        ct = rec.get("cam_t_ms")
        cd = rec.get("cam_dur_ms")
        if not f4_eval._is_int(ca) or ca not in (0, 1):
            return None, f"{path.name}:cam_active_invalido:{idx}"
        if not f4_eval._is_int(cp) or cp not in (0, 1) or (ca == 0 and cp != 0):
            return None, f"{path.name}:cam_playing_invalido:{idx}"
        if not isinstance(cid, str) or (ca == 0 and cid != "") or (ca == 1 and cid == ""):
            return None, f"{path.name}:cam_id_invalido:{idx}"
        if (
            not f4_eval._is_int(ct)
            or not f4_eval._is_int(cd)
            or ct < 0
            or cd < 0
            or ct > cd
            or (ca == 0 and (ct != 0 or cd != 0))
        ):
            return None, f"{path.name}:cam_tiempos_invalidos:{idx}"

        if not f4_eval._valid_hud_snapshot(rec, require_t_ms=True):
            return None, f"{path.name}:hud_invalido:{idx}"
        if not isinstance(rec.get("control_disabled"), bool):
            return None, f"{path.name}:control_disabled_invalido:{idx}"
        if not f4_eval._is_vec3(rec.get("view_pos_m")):
            return None, f"{path.name}:view_pos_invalido:{idx}"
        vdir = rec.get("view_dir")
        if not f4_eval._is_vec3(vdir):
            return None, f"{path.name}:view_dir_invalido:{idx}"
        if math.sqrt(float(vdir[0]) ** 2 + float(vdir[1]) ** 2 + float(vdir[2]) ** 2) <= 1e-6:
            return None, f"{path.name}:view_dir_cero:{idx}"
        if not f4_eval._is_vec3(rec.get("player_pos_m")):
            return None, f"{path.name}:player_pos_invalido:{idx}"
        if not isinstance(rec.get("menu_open"), bool):
            return None, f"{path.name}:menu_open_invalido:{idx}"
        menu_id = rec.get("menu_id")
        if not f4_eval._is_int(menu_id) or menu_id < -1:
            return None, f"{path.name}:menu_id_invalido:{idx}"
        if require_chat_open:
            if not isinstance(rec.get("chat_open"), bool):
                return None, f"{path.name}:chat_open_invalido:{idx}"
        elif "chat_open" in rec and not isinstance(rec["chat_open"], bool):
            return None, f"{path.name}:chat_open_invalido:{idx}"
        if "probe_key_seen" in rec and not isinstance(rec["probe_key_seen"], bool):
            return None, f"{path.name}:probe_key_seen_invalido:{idx}"

    return rows, None


def _is_hud_hidden_row(rec: dict[str, Any]) -> bool:
    return (
        rec["hud_visible"] is False
        and rec["quickbar_visible"] is False
        and (int(rec["hud_flags_mask"]) & HUD_REQUIRED_HIDE_MASK) == HUD_REQUIRED_HIDE_MASK
        and int(rec["aux_vis_mask"]) == 0
    )


def _is_restored_row(rec: dict[str, Any], pre_hud: tuple[bool, bool, int, int]) -> bool:
    return (
        rec["cam_active"] == 0
        and rec["control_disabled"] is False
        and f4_eval._hud_state_tuple(rec) == pre_hud
        and f4_eval._dist3(rec["view_pos_m"], rec["player_pos_m"]) <= VIEW_PLAYER_MAX_DIST_M
    )


def _diagnose_unrestored(rec: dict[str, Any], pre_hud: tuple[bool, bool, int, int]) -> str:
    if rec["cam_active"] != 0:
        return "camara_no_suelta"
    if rec["control_disabled"] is True:
        return "control_no_devuelto"
    if f4_eval._hud_state_tuple(rec) != pre_hud:
        return "hud_no_restaurado"
    if f4_eval._dist3(rec["view_pos_m"], rec["player_pos_m"]) > VIEW_PLAYER_MAX_DIST_M:
        return "vista_no_vuelve_al_jugador"
    return "estado_no_restaurado"


def _eval_probe_restore(
    rows: list[dict[str, Any]],
    *,
    t_go_req_ms: float,
    t_origin_lo: float,
    t_origin_hi: float,
    uncertainty_ms: float,
    max_restore_ms: float,
    active_before_ms: float,
    require_not_before_origin: bool,
) -> dict[str, Any]:
    """Evalúa línea base, antitautología activa y retorno real de cámara/control/HUD/vista."""
    first_active_idx = next((i for i, r in enumerate(rows) if r["cam_active"] == 1), None)
    if first_active_idx is None:
        return _criterion("inconcluso", "camara_inactiva_durante_toma")

    base_raw = [
        r
        for r in rows[:first_active_idx]
        if r["cam_active"] == 0 and float(r["t_ms"]) <= t_go_req_ms + CLOCK_JITTER_MS
    ]
    if not base_raw:
        return _criterion("inconcluso", "sin_linea_base")
    base_rows = [r for r in base_raw if r["menu_open"] is False]
    if not base_rows:
        return _criterion("inconcluso", "menu_abierto_en_linea_base")
    if any(r["control_disabled"] is True for r in base_rows):
        return _criterion("inconcluso", "control_cortado_en_linea_base")
    base_max_dist = max(f4_eval._dist3(r["view_pos_m"], r["player_pos_m"]) for r in base_rows)
    if base_max_dist > VIEW_PLAYER_MAX_DIST_M:
        return _criterion(
            "inconcluso",
            "vista_lejos_en_linea_base",
            {"baseline_max_dist_m": round(base_max_dist, 3), "max_player_dist_m": VIEW_PLAYER_MAX_DIST_M},
        )
    pre_hud = f4_eval._hud_state_tuple(base_rows[-1])

    # Antitautología durante la toma activa antes del disparo/fin.
    active_rows = [
        r
        for r in rows[first_active_idx:]
        if r["cam_active"] == 1
        and r["menu_open"] is False
        and float(r["t_ms"]) <= active_before_ms + uncertainty_ms
    ]
    if not active_rows:
        return _criterion("inconcluso", "sin_muestras_activas_antes_de_parada")

    if not any(r["control_disabled"] is True for r in active_rows):
        return _criterion("falla", "control_no_cortado_durante_toma")

    for r in active_rows:
        if not _is_hud_hidden_row(r):
            return _criterion(
                "falla",
                "hud_no_oculto_durante_toma",
                {"t_ms": r["t_ms"], "hud_flags_mask": r["hud_flags_mask"], "aux_vis_mask": r["aux_vis_mask"]},
            )

    max_active_dist = max(f4_eval._dist3(r["view_pos_m"], r["player_pos_m"]) for r in active_rows)
    if max_active_dist <= VIEW_PLAYER_MAX_DIST_M:
        return _criterion(
            "inconcluso",
            "vista_no_se_alejo_durante_toma",
            {"max_active_view_dist_m": round(max_active_dist, 3), "min_away_dist_m": VIEW_PLAYER_MAX_DIST_M},
        )

    if require_not_before_origin:
        premature = next(
            (
                r
                for r in rows[first_active_idx + 1 :]
                if float(r["t_ms"]) < t_origin_lo - uncertainty_ms and r["cam_active"] == 0
            ),
            None,
        )
        if premature is not None:
            return _criterion(
                "inconcluso",
                "camara_soltada_antes_de_disparo",
                {"premature_t_ms": premature["t_ms"], "origin_lo_ms": t_origin_lo, "uncertainty_ms": uncertainty_ms},
            )

    post_rows = [
        r
        for r in rows[first_active_idx:]
        if float(r["t_ms"]) >= t_origin_lo - uncertainty_ms and r["menu_open"] is False
    ]
    if not post_rows:
        return _criterion("inconcluso", "sin_muestras_post_disparo")

    first_ok_idx = next((i for i, r in enumerate(post_rows) if _is_restored_row(r, pre_hud)), None)
    last_post = post_rows[-1]
    obs_after_hi_ms = float(last_post["t_ms"]) - t_origin_hi - uncertainty_ms
    base_metrics: dict[str, Any] = {
        "t_rolling_start_ms": float(rows[first_active_idx]["t_ms"]),
        "t_origin_lo_ms": round(t_origin_lo, 3),
        "t_origin_hi_ms": round(t_origin_hi, 3),
        "uncertainty_ms": round(uncertainty_ms, 3),
        "max_restore_ms": max_restore_ms,
        "max_active_view_dist_m": round(max_active_dist, 3),
        "max_player_dist_m": VIEW_PLAYER_MAX_DIST_M,
        "post_samples_n": len(post_rows),
    }

    if first_ok_idx is None:
        fail_reason = _diagnose_unrestored(last_post, pre_hud)
        last_dist = f4_eval._dist3(last_post["view_pos_m"], last_post["player_pos_m"])
        extra = {**base_metrics, "obs_after_hi_ms": round(obs_after_hi_ms, 3), "last_view_dist_m": round(last_dist, 3)}
        if obs_after_hi_ms >= max_restore_ms:
            return _criterion("falla", fail_reason, extra)
        return _criterion("inconcluso", "ventana_post_insuficiente", extra)

    # Comprobar estabilidad posterior (prioridad FALLA sobre INCONCLUSO por incertidumbre).
    for later in post_rows[first_ok_idx + 1 :]:
        if not _is_restored_row(later, pre_hud):
            if later["cam_active"] != 0:
                rev_reason = "camara_reactivada_tras_retorno"
            elif later["control_disabled"] is True:
                rev_reason = "control_vuelve_a_cortarse"
            elif f4_eval._hud_state_tuple(later) != pre_hud:
                rev_reason = "hud_vuelve_a_cambiar"
            else:
                rev_reason = "vista_se_vuelve_a_alejar"
            return _criterion(
                "falla",
                rev_reason,
                {
                    **base_metrics,
                    "revert_t_ms": later["t_ms"],
                    "measured_dist_m": round(f4_eval._dist3(later["view_pos_m"], later["player_pos_m"]), 3),
                },
            )

    t_ok = float(post_rows[first_ok_idx]["t_ms"])
    hi_ms = (t_ok - t_origin_lo) + uncertainty_ms
    if first_ok_idx > 0:
        t_prev_bad = float(post_rows[first_ok_idx - 1]["t_ms"])
        lo_ms = (t_prev_bad - t_origin_hi) - uncertainty_ms
    else:
        lo_ms = -1.0

    ret_metrics = {
        **base_metrics,
        "restore_t_ms": round(t_ok, 3),
        "restore_view_dist_m": round(f4_eval._dist3(post_rows[first_ok_idx]["view_pos_m"], post_rows[first_ok_idx]["player_pos_m"]), 3),
        "latency_lo_ms": round(max(0.0, lo_ms), 3),
        "latency_hi_ms": round(hi_ms, 3),
        "hud_restored": dict(zip(f4_eval._HUD_STATE_KEYS, pre_hud)),
    }

    if lo_ms >= max_restore_ms:
        return _criterion("falla", "retorno_tardio", ret_metrics)
    if hi_ms >= max_restore_ms:
        return _criterion("inconcluso", "incertidumbre_supera_plazo", ret_metrics)

    return _criterion("pasa", None, ret_metrics)


# ---------------------------------------------------------------------------
# P1 y P5 (tomas T1, T2, T3)
# ---------------------------------------------------------------------------


def _cause_attribution(skews: list[dict[str, Any]], failing_actor_ids: list[str]) -> dict[str, Any]:
    """Separa causa entrega (cam_lo/cam_hi) frente a Expansion (a_lo/a_hi), brief §5/§6."""
    cam_los = [s["cam_lo_ms"] for s in skews if s["cam_lo_ms"] != -1 and s["cam_hi_ms"] != -1]
    cam_his = [s["cam_hi_ms"] for s in skews if s["cam_lo_ms"] != -1 and s["cam_hi_ms"] != -1]
    delivery_var = (max(cam_his) - min(cam_los)) if cam_los and cam_his else None
    delivery_lo_spread = (max(cam_los) - min(cam_los)) if cam_los else None
    delivery_max_span = max((h - l for l, h in zip(cam_los, cam_his)), default=None)
    delivery_bad = bool(
        (delivery_var is not None and delivery_var > SKEW_LIMIT_MS)
        or (delivery_lo_spread is not None and delivery_lo_spread > SKEW_LIMIT_MS)
        or (delivery_max_span is not None and delivery_max_span > SKEW_LIMIT_MS)
    )

    exp_actors: dict[str, dict[str, Any]] = {}
    exp_bad = False
    for aid in failing_actor_ids:
        alos: list[int] = []
        ahis: list[int] = []
        for s in skews:
            entry = next((a for a in s["actors"] if a["actor_id"] == aid), None)
            if entry and entry["lo_ms"] != -1 and entry["hi_ms"] != -1:
                alos.append(entry["lo_ms"])
                ahis.append(entry["hi_ms"])
        if len(alos) == len(skews):
            a_hi = max(ahis) - min(alos)
            a_lo = max(0, max(alos) - min(ahis))
            exp_actors[aid] = {"raw_lo_ms": a_lo, "raw_hi_ms": a_hi}
            if a_hi > SKEW_LIMIT_MS:
                exp_bad = True
        else:
            exp_actors[aid] = {"raw_lo_ms": None, "raw_hi_ms": None}

    if delivery_bad and exp_bad:
        cause = "ambas"
    elif delivery_bad:
        cause = "entrega"
    elif exp_bad:
        cause = "expansion"
    else:
        cause = "indeterminada"

    return {
        "cause": cause,
        "delivery_interval_var_ms": delivery_var,
        "delivery_cam_lo_spread_ms": delivery_lo_spread,
        "delivery_max_span_ms": delivery_max_span,
        "expansion_actors": exp_actors,
    }


def _load_t123(
    run_dir: Path,
    manifest: dict[str, Any],
    scan: dict[str, Any],
) -> tuple[list[dict[str, Any]] | None, str | None]:
    takes: list[dict[str, Any]] = []
    for name in ("T1", "T2", "T3"):
        data, err = _load_take_common(run_dir, name, manifest, scan)
        if data is None:
            return None, err
        takes.append(data)
    return takes, None


def _eval_p1(run_dir: Path, manifest: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
    takes, err = _load_t123(run_dir, manifest, scan)
    if takes is None:
        return _criterion("inconcluso", err)

    scene = manifest["scene"]
    move_id, gest_id = _scene_actors(manifest)
    expected_kinds = {move_id: "move", gest_id: "gesture"}

    skews: list[dict[str, Any]] = []
    deltas: list[list[dict[str, Any]]] = []
    q4_flags: list[bool] = []
    q4_complete_all = True
    take_ids: list[str] = []

    for name, data in zip(("T1", "T2", "T3"), takes):
        tid = data["take_id"]
        take_ids.append(tid)

        final_read = data.get("final_take_read")
        if not valid_take_read(final_read):
            return _criterion("inconcluso", f"{name}:final_take_read_invalido")
        trec = final_read["take"]
        if trec["take_id"] != tid:
            return _criterion("inconcluso", f"{name}:take_id_mezclado_en_final_read")
        if trec["state"] != "terminada" or trec["origin"] != "" or trec["t_ms"] != trec["dur_ms"] or trec["dur_ms"] != scene["cam_dur_ms"]:
            return _criterion(
                "falla",
                f"{name}:toma_no_termino_sola",
                {"take_id": tid, "final_take": trec, "expected_dur_ms": scene["cam_dur_ms"]},
            )

        skew_read = data.get("skew_read")
        if not valid_skew_read(skew_read):
            return _criterion("inconcluso", f"{name}:skew_read_invalido")
        skew = skew_read["skew"]
        if skew["take_id"] != tid:
            return _criterion("inconcluso", f"{name}:take_id_mezclado_en_skew")

        actor_map = {a["actor_id"]: a for a in skew["actors"]}
        for aid, ekind in expected_kinds.items():
            if aid not in actor_map:
                return _criterion("inconcluso", f"{name}:actor_ausente_en_skew:{aid}")
            if actor_map[aid]["kind"] != ekind:
                return _criterion("inconcluso", f"{name}:actor_kind_inconsistente:{aid}")

        q4_ids = {q["actor_id"] for q in skew["q4"]}
        if not ({move_id, gest_id} <= q4_ids):
            q4_complete_all = False

        d = delta_of(skew)
        ok_q4 = q4_ok(skew)
        skews.append(skew)
        deltas.append(d)
        q4_flags.append(ok_q4)

        api = data.get("api_take")
        if not isinstance(api, dict) or api.get("ok") is not True or not isinstance(api.get("take"), dict):
            return _criterion("inconcluso", f"{name}:api_take_invalido")
        atake = api["take"]
        if (
            atake.get("take_id") != tid
            or atake.get("doc_id") != scene["doc_id"]
            or atake.get("rev") != scene["rev"]
            or atake.get("cam_id") != scene["cam_id"]
        ):
            return _criterion("inconcluso", f"{name}:api_take_metadatos_inconsistentes")
        if atake.get("state") != "terminada" or atake.get("origin") is not None:
            return _criterion("falla", f"{name}:api_take_estado_inconsistente", {"api_state": atake.get("state")})
        expected_desfase = {"estado": "medido", "actores": d, "q4_ok": ok_q4}
        if atake.get("desfase") != expected_desfase:
            return _criterion(
                "falla",
                f"{name}:api_take_desfase_inconsistente",
                {"expected": expected_desfase, "observed": atake.get("desfase")},
            )

    raw_var = variation(deltas)
    # Regla §4.3 del brief para lo que devuelve GET /api/take.
    api_var_expected = [dict(item) for item in raw_var]
    if not all(q4_flags):
        for item in api_var_expected:
            if item["veredicto"] == "pasa":
                item["veredicto"] = "inconcluso"

    # Coherencia de GET /api/take.variacion en T3.
    t3_var = takes[2]["api_take"]["take"].get("variacion")
    if t3_var != {"tomas": 3, "actores": api_var_expected}:
        return _criterion(
            "falla",
            "T3:api_take_variacion_inconsistente",
            {"expected": {"tomas": 3, "actores": api_var_expected}, "observed": t3_var},
        )

    # Evaluación propia sobre los 2 actores de escena (sin aprobar con q4 vacío).
    eval_var = [dict(item) for item in api_var_expected]
    if not q4_complete_all:
        for item in eval_var:
            if item["veredicto"] == "pasa":
                item["veredicto"] = "inconcluso"

    by_id = {item["actor_id"]: item for item in eval_var}
    scene_items = [by_id[move_id], by_id[gest_id]]

    metrics: dict[str, Any] = {
        "take_ids": take_ids,
        "doc_id": scene["doc_id"],
        "rev": scene["rev"],
        "cam_id": scene["cam_id"],
        "q4_ok_per_take": q4_flags,
        "variation": scene_items,
    }

    failing = [it["actor_id"] for it in scene_items if it["veredicto"] == "falla"]
    if failing:
        metrics["cause_attribution"] = _cause_attribution(skews, failing)
        return _criterion("falla", "variacion_supera_100ms", metrics)

    if any(it["veredicto"] != "pasa" for it in scene_items):
        if not q4_complete_all or not all(q4_flags):
            return _criterion("inconcluso", "q4_no_acreditado", metrics)
        return _criterion("inconcluso", "variacion_inconclusa", metrics)

    return _criterion("pasa", None, metrics)


def _eval_p5(run_dir: Path, manifest: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
    takes, err = _load_t123(run_dir, manifest, scan)
    if takes is None:
        return _criterion("inconcluso", err)

    move_id, gest_id = _scene_actors(manifest)
    required_actors = {move_id, gest_id}

    per_take: dict[str, Any] = {}
    fto_checked = 0
    for name, data in zip(("T1", "T2", "T3"), takes):
        tid = data["take_id"]
        skew_read = data.get("skew_read")
        if not valid_skew_read(skew_read):
            return _criterion("inconcluso", f"{name}:skew_read_invalido")
        skew = skew_read["skew"]
        if skew["take_id"] != tid:
            return _criterion("inconcluso", f"{name}:take_id_mezclado_en_skew")

        q4_list = skew["q4"]
        q4_ids = {q["actor_id"] for q in q4_list}
        if not (required_actors <= q4_ids):
            return _criterion(
                "inconcluso",
                f"{name}:q4_sin_actores_escena",
                {"expected_actors": sorted(required_actors), "observed_actors": sorted(q4_ids)},
            )

        ok_q4 = q4_ok(skew)
        per_take[name] = {"take_id": tid, "q4_ok": ok_q4, "q4": q4_list}
        if not ok_q4:
            bad_entries = [
                q for q in q4_list if not (q["awake"] == 1 and q["fto"] == 0 and q["halt"] == 1)
            ]
            return _criterion("falla", f"{name}:q4_no_cumple", {"bad_entries": bad_entries, "takes": per_take})

        api = data.get("api_take")
        if isinstance(api, dict) and isinstance(api.get("take"), dict):
            desf = api["take"].get("desfase")
            if isinstance(desf, dict) and desf.get("estado") == "medido":
                if desf.get("q4_ok") is not ok_q4:
                    return _criterion(
                        "falla",
                        f"{name}:api_take_q4_inconsistente",
                        {"computed": ok_q4, "api_q4_ok": desf.get("q4_ok")},
                    )

        # s_eAI_FTO antes/después: el mod de producto NO lo expone (DSBX_ExpEngine.c:629-640,714-720).
        # Si una sonda de servidor opcional aporta fto_probe, se valida; si no, no se inventa ni bloquea.
        if "fto_probe" in data and data["fto_probe"] is not None:
            fp = data["fto_probe"]
            if (
                not isinstance(fp, dict)
                or not f4_eval._is_int(fp.get("before"))
                or not f4_eval._is_int(fp.get("after"))
                or fp["before"] < 0
                or fp["after"] < 0
            ):
                return _criterion("inconcluso", f"{name}:fto_probe_invalido")
            fto_checked += 1
            per_take[name]["fto_probe"] = {"before": fp["before"], "after": fp["after"]}
            if fp["after"] != fp["before"]:
                return _criterion(
                    "falla",
                    f"{name}:fto_no_restaurado",
                    {"before": fp["before"], "after": fp["after"], "takes": per_take},
                )

    return _criterion(
        "pasa",
        None,
        {
            "takes": per_take,
            "fto_restoration": "verified_by_optional_probe" if fto_checked == 3 else "not_exposed_by_mod",
        },
    )


# ---------------------------------------------------------------------------
# P2 (toma T4: stop por la web a los 3 s)
# ---------------------------------------------------------------------------


def _eval_t4_actors_still(
    data: dict[str, Any],
    manifest: dict[str, Any],
    t_stop_done_ms: float,
) -> dict[str, Any]:
    samples = data.get("actor_samples")
    if not isinstance(samples, list) or len(samples) < 2:
        return _criterion("inconcluso", "muestreo_actores_post_stop_insuficiente")

    move_id, gest_id = _scene_actors(manifest)
    scene_ids = (move_id, gest_id)

    parsed: list[tuple[float, dict[str, list[Any]], list[list[Any]]]] = []
    prev_t: float | None = None
    for idx, item in enumerate(samples):
        if not isinstance(item, dict) or not f4_eval._is_finite(item.get("t_ms")):
            return _criterion("inconcluso", f"actor_sample_invalido:{idx}")
        t_f = float(item["t_ms"])
        if prev_t is not None and t_f < prev_t:
            return _criterion("inconcluso", f"actor_sample_t_no_monotono:{idx}")
        if t_f < t_stop_done_ms - CLOCK_JITTER_MS:
            return _criterion("inconcluso", f"actor_sample_anterior_a_stop:{idx}")
        prev_t = t_f
        read = item.get("read")
        if not valid_actor_read(read):
            return _criterion("inconcluso", f"actor_sample_read_invalido:{idx}")
        amap = {row[0]: row for row in read["actors"]}
        for aid in scene_ids:
            if aid not in amap or amap[aid][1] is None:
                return _criterion("inconcluso", f"actor_ausente_o_muerto:{aid}:{idx}")
        parsed.append((t_f, amap, read["gestures"]))

    ts = [p[0] for p in parsed]
    span_ms = ts[-1] - ts[0]
    max_gap_ms = max((b - a for a, b in zip(ts, ts[1:])), default=0.0)

    # Comprobar violaciones reales antes que cobertura.
    first_amap = parsed[0][1]
    max_drift_by_actor: dict[str, float] = {aid: 0.0 for aid in scene_ids}

    for idx, (_t, amap, gestures) in enumerate(parsed):
        for aid in scene_ids:
            row = amap[aid]
            if row[8] != "idle":
                return _criterion(
                    "falla",
                    "actor_sigue_moviendose",
                    {"actor_id": aid, "sample_idx": idx, "mark_st": row[8]},
                )
            ref = first_amap[aid]
            drift = _dist_xz_m(ref[2], ref[4], row[2], row[4])
            if drift > max_drift_by_actor[aid]:
                max_drift_by_actor[aid] = drift
            if drift > ACTOR_STILL_MAX_DRIFT_M:
                return _criterion(
                    "falla",
                    "actor_se_desplaza_tras_stop",
                    {"actor_id": aid, "sample_idx": idx, "drift_m": round(drift, 4), "max_drift_m": ACTOR_STILL_MAX_DRIFT_M},
                )

        # Verificar que ningún gesto queda activo (requested/playing) tras el stop.
        last_by_key: dict[tuple[str, int], str] = {}
        for ev in gestures:
            if ev[0] in scene_ids:
                last_by_key[(ev[0], int(ev[1]))] = str(ev[2])
        for (aid, gi), st in last_by_key.items():
            if st in ("requested", "playing"):
                return _criterion(
                    "falla",
                    "gesto_sigue_activo_tras_stop",
                    {"actor_id": aid, "gi": gi, "state": st, "sample_idx": idx},
                )

    # Verificar que no aparece ningún evento nuevo de requested/playing entre la 1.ª y las siguientes muestras.
    baseline_gest = {
        (ev[0], int(ev[1]), str(ev[2]), int(ev[3]))
        for ev in parsed[0][2]
        if ev[0] in scene_ids
    }
    for idx, (_t, _amap, gestures) in enumerate(parsed[1:], start=1):
        for ev in gestures:
            if ev[0] in scene_ids and ev[2] in ("requested", "playing"):
                tup = (ev[0], int(ev[1]), str(ev[2]), int(ev[3]))
                if tup not in baseline_gest:
                    return _criterion(
                        "falla",
                        "gesto_nuevo_tras_stop",
                        {"actor_id": ev[0], "gi": ev[1], "state": ev[2], "sample_idx": idx},
                    )

    metrics = {
        "samples_n": len(parsed),
        "span_ms": round(span_ms, 3),
        "max_gap_ms": round(max_gap_ms, 3),
        "max_drift_m": {k: round(v, 4) for k, v in max_drift_by_actor.items()},
    }
    if span_ms < ACTOR_STILL_MIN_SPAN_MS:
        return _criterion("inconcluso", "ventana_actores_post_stop_insuficiente", metrics)
    if max_gap_ms > ACTOR_STILL_MAX_GAP_MS:
        return _criterion("inconcluso", "hueco_muestreo_actores_post_stop", metrics)

    return _criterion("pasa", None, metrics)


def _eval_t4_second_stop(
    data: dict[str, Any],
    final_take: dict[str, Any],
    t_first_stop_req: float,
) -> dict[str, Any]:
    ss = data.get("second_stop")
    if not isinstance(ss, dict):
        return _criterion("inconcluso", "sin_segundo_stop")
    if (
        not f4_eval._is_finite(ss.get("t_req_ms"))
        or not f4_eval._is_finite(ss.get("t_done_ms"))
        or float(ss["t_done_ms"]) < float(ss["t_req_ms"])
        or not f4_eval._is_int(ss.get("http_status"))
        or not isinstance(ss.get("response"), dict)
    ):
        return _criterion("inconcluso", "segundo_stop_invalido")

    delay_ms = float(ss["t_req_ms"]) - t_first_stop_req
    if delay_ms < 0.0 or delay_ms > SECOND_STOP_MAX_DELAY_MS:
        return _criterion("inconcluso", "segundo_stop_no_inmediato", {"delay_ms": round(delay_ms, 3)})

    after_read = ss.get("after_take_read")
    if not valid_take_read(after_read):
        return _criterion("inconcluso", "segundo_stop_after_read_invalido")
    after_take = after_read["take"]
    if after_take != final_take:
        return _criterion(
            "falla",
            "segundo_stop_produjo_transicion",
            {"before": final_take, "after": after_take},
        )

    after_api = ss.get("after_api_take")
    if after_api is not None:
        if not isinstance(after_api, dict) or after_api.get("ok") is not True or not isinstance(after_api.get("take"), dict):
            return _criterion("inconcluso", "segundo_stop_after_api_invalido")
        at = after_api["take"]
        if (
            at.get("take_id") != final_take["take_id"]
            or at.get("state") != final_take["state"]
            or at.get("origin") != (final_take["origin"] or None)
        ):
            return _criterion(
                "falla",
                "segundo_stop_produjo_transicion",
                {"before": final_take, "after_api_take": at},
            )

    http_st = ss["http_status"]
    resp = ss["response"]
    if http_st == 409:
        if resp.get("ok") is not False or resp.get("code") != "take_state":
            return _criterion("falla", "segundo_stop_409_inesperado", {"response": resp})
    elif http_st == 200:
        if resp.get("ok") is not True:
            return _criterion("falla", "segundo_stop_200_inesperado", {"response": resp})
    else:
        return _criterion("falla", "segundo_stop_http_inesperado", {"http_status": http_st, "response": resp})

    # Comprobar lista de transiciones observadas para T4.
    transitions = data.get("take_transitions")
    if not isinstance(transitions, list) or not transitions:
        return _criterion("inconcluso", "sin_take_transitions")
    tid = final_take["take_id"]
    parada_indices: list[int] = []
    prev_t: float | None = None
    for idx, tr in enumerate(transitions):
        if (
            not isinstance(tr, dict)
            or not f4_eval._is_finite(tr.get("t_ms"))
            or tr.get("take_id") != tid
            or not isinstance(tr.get("state"), str)
        ):
            return _criterion("inconcluso", f"take_transition_invalida:{idx}")
        t_f = float(tr["t_ms"])
        if prev_t is not None and t_f < prev_t:
            return _criterion("inconcluso", f"take_transition_no_monotona:{idx}")
        prev_t = t_f
        if tr["state"] == "parada":
            parada_indices.append(idx)

    if len(parada_indices) == 0:
        return _criterion("inconcluso", "sin_transicion_parada_en_historial")
    if len(parada_indices) > 1 or parada_indices[0] != len(transitions) - 1:
        return _criterion(
            "falla",
            "doble_transicion_en_stop",
            {"parada_indices": parada_indices, "transitions_n": len(transitions)},
        )

    return _criterion(
        "pasa",
        None,
        {"second_stop_delay_ms": round(delay_ms, 3), "http_status": http_st, "transitions_n": len(transitions)},
    )


def _eval_p2(run_dir: Path, manifest: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
    data, err = _load_take_common(run_dir, "T4", manifest, scan)
    if data is None:
        return _criterion("inconcluso", err)

    tid = data["take_id"]
    stop_op = data.get("stop_op")
    if (
        not isinstance(stop_op, dict)
        or not f4_eval._is_finite(stop_op.get("t_req_ms"))
        or not f4_eval._is_finite(stop_op.get("t_done_ms"))
        or float(stop_op["t_done_ms"]) < float(stop_op["t_req_ms"])
        or not f4_eval._is_int(stop_op.get("http_status"))
        or not isinstance(stop_op.get("response"), dict)
    ):
        return _criterion("inconcluso", "T4:stop_op_invalido")
    if stop_op["http_status"] != 200 or stop_op["response"].get("ok") is not True:
        return _criterion("falla", "T4:stop_op_rechazado", {"stop_op": stop_op})

    final_read = data.get("final_take_read")
    if not valid_take_read(final_read):
        return _criterion("inconcluso", "T4:final_take_read_invalido")
    final_take = final_read["take"]
    if final_take["take_id"] != tid:
        return _criterion("inconcluso", "T4:take_id_mezclado_en_final_read")

    if final_take["state"] != "parada" or final_take["origin"] != "web":
        state_res = _criterion("falla", "estado_no_parada_web", {"final_take": final_take})
    elif final_take["t_ms"] >= final_take["dur_ms"]:
        state_res = _criterion("inconcluso", "toma_ya_estaba_en_dur_ms", {"final_take": final_take})
    else:
        api = data.get("api_take")
        if not isinstance(api, dict) or api.get("ok") is not True or not isinstance(api.get("take"), dict):
            state_res = _criterion("inconcluso", "T4:api_take_invalido")
        elif (
            api["take"].get("take_id") != tid
            or api["take"].get("state") != "parada"
            or api["take"].get("origin") != "web"
        ):
            state_res = _criterion("falla", "api_take_inconsistente", {"api_take": api["take"]})
        else:
            state_res = _criterion("pasa", None, {"final_take": final_take})

    t_stop_req = float(stop_op["t_req_ms"])
    t_stop_done = float(stop_op["t_done_ms"])
    unc = _effective_uncertainty(manifest, data)

    probe_rows, p_err = _load_probe_jsonl(run_dir / "takes" / "T4_probe.jsonl", tid)
    if probe_rows is None:
        client_res = _criterion("inconcluso", p_err)
    else:
        first_act = next((r for r in probe_rows if r["cam_active"] == 1), None)
        if first_act is None:
            client_res = _criterion("inconcluso", "camara_inactiva_durante_toma")
        else:
            stop_at_ms = t_stop_req - float(first_act["t_ms"])
            if not (STOP_WINDOW_MIN_MS <= stop_at_ms <= STOP_WINDOW_MAX_MS):
                client_res = _criterion(
                    "inconcluso",
                    "stop_fuera_de_ventana_3s",
                    {"stop_at_ms": round(stop_at_ms, 3), "window_ms": [STOP_WINDOW_MIN_MS, STOP_WINDOW_MAX_MS]},
                )
            else:
                client_res = _eval_probe_restore(
                    probe_rows,
                    t_go_req_ms=float(data["go"]["t_req_ms"]),
                    t_origin_lo=t_stop_req,
                    t_origin_hi=t_stop_req,
                    uncertainty_ms=unc,
                    max_restore_ms=RESTORE_MAX_MS,
                    active_before_ms=t_stop_req,
                    require_not_before_origin=True,
                )
                client_res["metrics"]["stop_at_ms"] = round(stop_at_ms, 3)

    actors_res = _eval_t4_actors_still(data, manifest, t_stop_done)
    second_res = _eval_t4_second_stop(data, final_take, t_stop_req)

    return _combine_subverdicts({
        "state": state_res,
        "client_restore": client_res,
        "actors_still": actors_res,
        "second_stop": second_res,
    })


# ---------------------------------------------------------------------------
# P3 (toma T5: tecla Fin a los 3 s + negativos chat abierto y sin toma)
# ---------------------------------------------------------------------------


def _valid_key_press(obj: Any) -> bool:
    return (
        isinstance(obj, dict)
        and f4_eval._is_finite(obj.get("t_press_ms"))
        and isinstance(obj.get("key"), str)
        and bool(obj["key"].strip())
        and isinstance(obj.get("method"), str)
        and bool(obj["method"].strip())
        and isinstance(obj.get("target_window"), str)
        and bool(obj["target_window"].strip())
        and isinstance(obj.get("window_focused"), bool)
    )


def _key_delivery_proven(
    neg_kp: dict[str, Any],
    pos_kp: dict[str, Any] | None,
    pos_proved_juego: bool,
    probe_rows: list[dict[str, Any]],
    uncertainty_ms: float,
) -> tuple[bool, str]:
    t_press = float(neg_kp["t_press_ms"])
    if any(
        r.get("probe_key_seen") is True and abs(float(r["t_ms"]) - t_press) <= NEG_BRACKET_MAX_MS + uncertainty_ms
        for r in probe_rows
    ):
        return True, "probe_key_seen"
    if (
        pos_proved_juego
        and pos_kp is not None
        and neg_kp["window_focused"] is True
        and neg_kp["key"] == pos_kp["key"]
        and neg_kp["method"] == pos_kp["method"]
        and neg_kp["target_window"] == pos_kp["target_window"]
    ):
        return True, "same_channel_as_T5"
    return False, "not_proven"


def _eval_p3_neg_chat(
    run_dir: Path,
    neg: Any,
    pos_kp: dict[str, Any] | None,
    pos_proved_juego: bool,
    uncertainty_ms: float,
) -> dict[str, Any]:
    if not isinstance(neg, dict):
        return _criterion("inconcluso", "sin_neg_chat_open")
    neg_tid = neg.get("take_id")
    if not _valid_take_id(neg_tid):
        return _criterion("inconcluso", "neg_chat_take_id_invalido")
    kp = neg.get("key_press")
    if not _valid_key_press(kp):
        return _criterion("inconcluso", "neg_chat_key_press_invalido")
    if not f4_eval._is_finite(neg.get("t_after_ms")):
        return _criterion("inconcluso", "neg_chat_t_after_invalido")
    t_press = float(kp["t_press_ms"])
    t_after = float(neg["t_after_ms"])
    if t_after - t_press < NEG_MIN_WAIT_MS:
        return _criterion("inconcluso", "neg_chat_espera_insuficiente", {"wait_ms": round(t_after - t_press, 3)})

    bef_take = neg.get("before_take_read")
    aft_take = neg.get("after_take_read")
    bef_cam = neg.get("before_cam_read")
    aft_cam = neg.get("after_cam_read")
    if not (valid_take_read(bef_take) and valid_take_read(aft_take)):
        return _criterion("inconcluso", "neg_chat_take_read_invalido")
    if not (valid_cam_read(bef_cam) and valid_cam_read(aft_cam)):
        return _criterion("inconcluso", "neg_chat_cam_read_invalido")

    bt = bef_take["take"]
    at = aft_take["take"]
    if bt["take_id"] != neg_tid or at["take_id"] != neg_tid:
        return _criterion("inconcluso", "neg_chat_take_id_mezclado")
    if bt["state"] not in ("preparada", "armada", "rodando"):
        return _criterion("inconcluso", "neg_chat_sin_toma_viva", {"before_state": bt["state"]})

    probe_rows, p_err = _load_probe_jsonl(
        run_dir / "takes" / "T5_neg_chat_probe.jsonl",
        neg_tid,
        require_chat_open=True,
    )
    if probe_rows is None:
        return _criterion("inconcluso", p_err)

    # Primero comprobar violaciones claras de producto (prioridad FALLA).
    if at["state"] == "parada":
        return _criterion("falla", "tecla_paro_toma_con_chat_abierto", {"before_take": bt, "after_take": at})
    if bt["state"] in ("preparada", "armada") and at["state"] != bt["state"]:
        return _criterion("falla", "estado_toma_cambiado_con_chat_abierto", {"before_take": bt, "after_take": at})
    if bt["state"] == "rodando" and at["state"] == "terminada":
        return _criterion("inconcluso", "toma_termino_durante_neg_chat", {"before_take": bt, "after_take": at})
    if bt["state"] == "rodando" and (at["state"] != "rodando" or at["t_ms"] < bt["t_ms"]):
        return _criterion("falla", "estado_toma_cambiado_con_chat_abierto", {"before_take": bt, "after_take": at})

    bc = bef_cam["cam"]
    ac = aft_cam["cam"]
    if ac["active"] != bc["active"] or ac["mode"] != bc["mode"] or ac["cam_id"] != bc["cam_id"]:
        return _criterion("falla", "camara_cambiada_con_chat_abierto", {"before_cam": bc, "after_cam": ac})

    # Acreditar chat abierto de verdad envolviendo t_press_ms.
    win_before = [r for r in probe_rows if (t_press - NEG_BRACKET_MAX_MS - uncertainty_ms) <= float(r["t_ms"]) <= (t_press + uncertainty_ms)]
    win_after = [r for r in probe_rows if (t_press - uncertainty_ms) <= float(r["t_ms"]) <= (t_press + NEG_BRACKET_MAX_MS + uncertainty_ms)]
    bracket = win_before + [r for r in win_after if r not in win_before]
    if not win_before or not win_after:
        return _criterion("inconcluso", "chat_no_acreditado_abierto", {"reason_detail": "sin_muestras_en_pulsacion"})
    if not all(r["chat_open"] is True and r["menu_open"] is True and r["menu_id"] >= 0 for r in bracket):
        return _criterion("inconcluso", "chat_no_acreditado_abierto", {"reason_detail": "chat_o_menu_cerrado_en_pulsacion"})

    # Acreditar que la tecla llegó al juego.
    proven, via = _key_delivery_proven(kp, pos_kp, pos_proved_juego, probe_rows, uncertainty_ms)
    if not proven:
        return _criterion("inconcluso", "tecla_no_demostrada_en_juego")

    return _criterion(
        "pasa",
        None,
        {"take_id": neg_tid, "before_state": bt["state"], "key_proof": via, "bracket_samples_n": len(bracket)},
    )


def _eval_p3_neg_notake(
    run_dir: Path,
    neg: Any,
    pos_kp: dict[str, Any] | None,
    pos_proved_juego: bool,
    uncertainty_ms: float,
) -> dict[str, Any]:
    if not isinstance(neg, dict):
        return _criterion("inconcluso", "sin_neg_no_take")
    kp = neg.get("key_press")
    if not _valid_key_press(kp):
        return _criterion("inconcluso", "neg_notake_key_press_invalido")
    if not f4_eval._is_finite(neg.get("t_after_ms")):
        return _criterion("inconcluso", "neg_notake_t_after_invalido")
    t_press = float(kp["t_press_ms"])
    t_after = float(neg["t_after_ms"])
    if t_after - t_press < NEG_MIN_WAIT_MS:
        return _criterion("inconcluso", "neg_notake_espera_insuficiente", {"wait_ms": round(t_after - t_press, 3)})

    bef_take = neg.get("before_take_read")
    aft_take = neg.get("after_take_read")
    bef_cam = neg.get("before_cam_read")
    aft_cam = neg.get("after_cam_read")
    if not (valid_take_read(bef_take) and valid_take_read(aft_take)):
        return _criterion("inconcluso", "neg_notake_take_read_invalido")
    if not (valid_cam_read(bef_cam) and valid_cam_read(aft_cam)):
        return _criterion("inconcluso", "neg_notake_cam_read_invalido")

    bt = bef_take["take"]
    at = aft_take["take"]
    if bt["state"] not in ("ninguna", "terminada", "parada"):
        return _criterion("inconcluso", "neg_notake_con_toma_viva", {"before_state": bt["state"]})

    probe_rows, p_err = _load_probe_jsonl(
        run_dir / "takes" / "T5_neg_notake_probe.jsonl",
        None,
        require_chat_open=True,
    )
    if probe_rows is None:
        return _criterion("inconcluso", p_err)

    # Violaciones de producto primero (prioridad FALLA).
    if at != bt:
        return _criterion("falla", "estado_toma_cambiado_sin_toma", {"before_take": bt, "after_take": at})
    if aft_cam["cam"] != bef_cam["cam"]:
        return _criterion("falla", "camara_cambiada_sin_toma", {"before_cam": bef_cam["cam"], "after_cam": aft_cam["cam"]})

    post_probe = [r for r in probe_rows if float(r["t_ms"]) >= t_press - uncertainty_ms]
    if not post_probe:
        return _criterion("inconcluso", "neg_notake_sin_muestras_post")
    if any(r["cam_active"] != bef_cam["cam"]["active"] for r in post_probe):
        return _criterion("falla", "camara_cambiada_sin_toma")

    # Precondición: sin menú ni chat abiertos al pulsar.
    bracket = [
        r
        for r in probe_rows
        if (t_press - NEG_BRACKET_MAX_MS - uncertainty_ms) <= float(r["t_ms"]) <= (t_press + NEG_BRACKET_MAX_MS + uncertainty_ms)
    ]
    if not bracket:
        return _criterion("inconcluso", "neg_notake_sin_muestras_en_pulsacion")
    if any(r["menu_open"] is True or r["chat_open"] is True for r in bracket):
        return _criterion("inconcluso", "menu_o_chat_abierto_en_neg_notake")

    proven, via = _key_delivery_proven(kp, pos_kp, pos_proved_juego, probe_rows, uncertainty_ms)
    if not proven:
        return _criterion("inconcluso", "tecla_no_demostrada_en_juego")

    return _criterion("pasa", None, {"before_state": bt["state"], "key_proof": via, "bracket_samples_n": len(bracket)})


def _eval_p3(run_dir: Path, manifest: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
    data, err = _load_take_common(run_dir, "T5", manifest, scan)
    if data is None:
        return _criterion("inconcluso", err)

    tid = data["take_id"]
    unc = _effective_uncertainty(manifest, data)
    kp = data.get("key_press")
    pos_kp = kp if _valid_key_press(kp) else None

    pos_proved_juego = False
    if pos_kp is None:
        pos_res = _criterion("inconcluso", "T5:key_press_invalido")
    else:
        final_read = data.get("final_take_read")
        if not valid_take_read(final_read):
            pos_res = _criterion("inconcluso", "T5:final_take_read_invalido")
        elif final_read["take"]["take_id"] != tid:
            pos_res = _criterion("inconcluso", "T5:take_id_mezclado_en_final_read")
        else:
            ft = final_read["take"]
            if ft["state"] != "parada" or ft["origin"] != "juego":
                pos_res = _criterion("falla", "estado_no_parada_juego", {"final_take": ft})
            elif ft["t_ms"] >= ft["dur_ms"]:
                pos_res = _criterion("inconcluso", "toma_ya_estaba_en_dur_ms", {"final_take": ft})
            else:
                pos_proved_juego = True
                api = data.get("api_take")
                if not isinstance(api, dict) or api.get("ok") is not True or not isinstance(api.get("take"), dict):
                    pos_res = _criterion("inconcluso", "T5:api_take_invalido")
                elif (
                    api["take"].get("take_id") != tid
                    or api["take"].get("state") != "parada"
                    or api["take"].get("origin") != "juego"
                ):
                    pos_res = _criterion("falla", "api_take_inconsistente", {"api_take": api["take"]})
                else:
                    probe_rows, p_err = _load_probe_jsonl(run_dir / "takes" / "T5_probe.jsonl", tid)
                    if probe_rows is None:
                        pos_res = _criterion("inconcluso", p_err)
                    else:
                        first_act = next((r for r in probe_rows if r["cam_active"] == 1), None)
                        if first_act is None:
                            pos_res = _criterion("inconcluso", "camara_inactiva_durante_toma")
                        else:
                            t_press = float(pos_kp["t_press_ms"])
                            press_at_ms = t_press - float(first_act["t_ms"])
                            if not (STOP_WINDOW_MIN_MS <= press_at_ms <= STOP_WINDOW_MAX_MS):
                                pos_res = _criterion(
                                    "inconcluso",
                                    "tecla_fuera_de_ventana_3s",
                                    {"press_at_ms": round(press_at_ms, 3), "window_ms": [STOP_WINDOW_MIN_MS, STOP_WINDOW_MAX_MS]},
                                )
                            else:
                                pos_res = _eval_probe_restore(
                                    probe_rows,
                                    t_go_req_ms=float(data["go"]["t_req_ms"]),
                                    t_origin_lo=t_press,
                                    t_origin_hi=t_press,
                                    uncertainty_ms=unc,
                                    max_restore_ms=RESTORE_MAX_MS,
                                    active_before_ms=t_press,
                                    require_not_before_origin=True,
                                )
                                pos_res["metrics"]["press_at_ms"] = round(press_at_ms, 3)

    neg_chat_res = _eval_p3_neg_chat(run_dir, data.get("neg_chat_open"), pos_kp, pos_proved_juego, unc)
    neg_notake_res = _eval_p3_neg_notake(run_dir, data.get("neg_no_take"), pos_kp, pos_proved_juego, unc)

    return _combine_subverdicts({
        "positive": pos_res,
        "neg_chat_open": neg_chat_res,
        "neg_no_take": neg_notake_res,
    })


# ---------------------------------------------------------------------------
# P6 (toma T6: final natural del camino)
# ---------------------------------------------------------------------------


def _eval_p6(run_dir: Path, manifest: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
    data, err = _load_take_common(run_dir, "T6", manifest, scan)
    if data is None:
        return _criterion("inconcluso", err)

    tid = data["take_id"]
    scene = manifest["scene"]
    cam_dur_ms = int(scene["cam_dur_ms"])
    unc = _effective_uncertainty(manifest, data)

    final_read = data.get("final_take_read")
    if not valid_take_read(final_read):
        return _criterion("inconcluso", "T6:final_take_read_invalido")
    ft = final_read["take"]
    if ft["take_id"] != tid:
        return _criterion("inconcluso", "T6:take_id_mezclado_en_final_read")
    if ft["state"] != "terminada" or ft["origin"] != "" or ft["t_ms"] != ft["dur_ms"] or ft["dur_ms"] != cam_dur_ms:
        return _criterion("falla", "t6_no_termino_natural", {"final_take": ft, "expected_dur_ms": cam_dur_ms})

    api = data.get("api_take")
    if not isinstance(api, dict) or api.get("ok") is not True or not isinstance(api.get("take"), dict):
        return _criterion("inconcluso", "T6:api_take_invalido")
    if api["take"].get("take_id") != tid or api["take"].get("state") != "terminada" or api["take"].get("origin") is not None:
        return _criterion("falla", "T6:api_take_inconsistente", {"api_take": api["take"]})

    probe_rows, p_err = _load_probe_jsonl(run_dir / "takes" / "T6_probe.jsonl", tid)
    if probe_rows is None:
        return _criterion("inconcluso", p_err)

    first_active_idx = next((i for i, r in enumerate(probe_rows) if r["cam_active"] == 1), None)
    if first_active_idx is None:
        return _criterion("inconcluso", "camara_inactiva_durante_toma")

    end_idx = next(
        (i for i in range(first_active_idx + 1, len(probe_rows)) if probe_rows[i]["cam_active"] == 0),
        None,
    )
    if end_idx is None:
        t_first = float(probe_rows[first_active_idx]["t_ms"])
        t_last = float(probe_rows[-1]["t_ms"])
        if any(r["cam_active"] == 1 and r["cam_playing"] == 0 for r in probe_rows[first_active_idx:]):
            return _criterion("falla", "camara_no_se_solto_al_acabar")
        if (t_last - t_first) >= cam_dur_ms + RESTORE_MAX_MS + unc:
            return _criterion("falla", "camara_no_se_solto_al_acabar", {"elapsed_ms": round(t_last - t_first, 3)})
        return _criterion("inconcluso", "muestreo_cortado_antes_de_fin", {"elapsed_ms": round(t_last - t_first, 3)})

    active_span_rows = [r for r in probe_rows[first_active_idx:end_idx] if r["cam_active"] == 1]
    if any(r["cam_playing"] == 0 for r in active_span_rows):
        return _criterion("falla", "camara_no_se_solto_al_acabar")

    if any(r["cam_active"] == 1 for r in probe_rows[end_idx + 1 :]):
        return _criterion("falla", "camara_reactivada_tras_fin")

    last_active = active_span_rows[-1]
    first_inactive = probe_rows[end_idx]
    t_last_active = float(last_active["t_ms"])
    t_first_inactive = float(first_inactive["t_ms"])
    t_first_active = float(probe_rows[first_active_idx]["t_ms"])

    if (cam_dur_ms - int(last_active["cam_t_ms"])) > NATURAL_END_NEAR_TOL_MS:
        if (t_first_inactive - t_first_active) + unc < cam_dur_ms - NATURAL_END_NEAR_TOL_MS:
            return _criterion(
                "falla",
                "fin_prematuro_camara",
                {"last_cam_t_ms": last_active["cam_t_ms"], "cam_dur_ms": cam_dur_ms},
            )
        return _criterion(
            "inconcluso",
            "cobertura_final_camino_insuficiente",
            {"last_cam_t_ms": last_active["cam_t_ms"], "cam_dur_ms": cam_dur_ms},
        )

    res = _eval_probe_restore(
        probe_rows,
        t_go_req_ms=float(data["go"]["t_req_ms"]),
        t_origin_lo=t_last_active,
        t_origin_hi=t_first_inactive,
        uncertainty_ms=unc,
        max_restore_ms=RESTORE_MAX_MS,
        active_before_ms=t_last_active,
        require_not_before_origin=False,
    )
    res["metrics"]["last_active_cam_t_ms"] = int(last_active["cam_t_ms"])
    res["metrics"]["cam_dur_ms"] = cam_dur_ms
    return res


# ---------------------------------------------------------------------------
# P4 (toma T7: parada del backend → hombre muerto)
# ---------------------------------------------------------------------------


def _parse_server_script_log(
    log_path: Path,
    anchor_t_ms: float,
    anchor_wall_ms: float,
) -> tuple[dict[str, Any] | None, str | None]:
    if not log_path.is_file():
        return None, "server_script_log:archivo_ausente"
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, "server_script_log:ilegible"

    lease_lost: list[dict[str, Any]] = []
    take_rows: list[dict[str, Any]] = []
    damage_rows: list[dict[str, Any]] = []

    for line_no, raw in enumerate(text.splitlines(), start=1):
        wm = _LINE_WALL_RE.match(raw)
        t_harness: float | None = None
        if wm is not None:
            t_harness = _anchor_wall_to_harness_ms(wm.group(1), anchor_t_ms, anchor_wall_ms)

        ml = _LEASE_LOST_RE.search(raw)
        if ml is not None:
            lease_lost.append({
                "line": line_no,
                "age_ms": int(ml.group(1)),
                "tick_ms": int(ml.group(2)),
                "t_ms": t_harness,
            })
            continue

        if "[DSBX_QA_TAKE]" in raw:
            mt = _QA_TAKE_RE.search(raw)
            if mt is not None:
                try:
                    parsed_read = json.loads(mt.group(2))
                except ValueError:
                    return None, f"server_log_linea_corrupta:{line_no}"
                if not valid_take_read(parsed_read):
                    return None, f"server_log_take_read_invalido:{line_no}"
                take_rows.append({
                    "line": line_no,
                    "tick_ms": int(mt.group(1)),
                    "t_ms": t_harness,
                    "take": parsed_read["take"],
                })
                continue

            md = _QA_DAMAGE_RE.search(raw)
            if md is not None:
                damage_rows.append({
                    "line": line_no,
                    "tick_ms": int(md.group(1)),
                    "t_ms": t_harness,
                    "uid": md.group(2),
                    "allow_damage": int(md.group(3)) == 1,
                    "take_id": md.group(4),
                    "state": md.group(5),
                })
                continue

            if "kind=take" in raw or "kind=damage" in raw:
                return None, f"server_log_linea_corrupta:{line_no}"

    return {
        "lease_lost": lease_lost,
        "take_rows": take_rows,
        "damage_rows": damage_rows,
    }, None


def _eval_p4(run_dir: Path, manifest: dict[str, Any], scan: dict[str, Any]) -> dict[str, Any]:
    data, err = _load_take_common(run_dir, "T7", manifest, scan)
    if data is None:
        return _criterion("inconcluso", err)

    tid = data["take_id"]
    director_uid = data.get("director_uid")
    if not isinstance(director_uid, str) or not director_uid.strip():
        return _criterion("inconcluso", "T7:director_uid_invalido")

    bstop = data.get("backend_stop")
    if (
        not isinstance(bstop, dict)
        or not f4_eval._is_finite(bstop.get("t_stop_ms"))
        or not isinstance(bstop.get("exit_confirmed"), bool)
    ):
        return _criterion("inconcluso", "T7:backend_stop_invalido")
    if bstop["exit_confirmed"] is not True:
        return _criterion("inconcluso", "T7:backend_no_parado")

    t_backend_stop = float(bstop["t_stop_ms"])
    t_go_req = float(data["go"]["t_req_ms"])
    if t_backend_stop <= t_go_req:
        return _criterion("inconcluso", "T7:backend_parado_antes_de_go")

    lease_ms = int(manifest["lease_ms"])
    cam_dur_ms = int(manifest["scene"]["cam_dur_ms"])
    unc = _effective_uncertainty(manifest, data)

    anchor = data.get("log_anchor")
    if isinstance(anchor, dict) and f4_eval._is_finite(anchor.get("t_ms")) and _wall_to_ms(anchor.get("wall")) is not None:
        anchor_t_ms = float(anchor["t_ms"])
        anchor_wall_ms = float(_wall_to_ms(anchor["wall"]))  # type: ignore[arg-type]
    else:
        anchor_t_ms = float(manifest["t0_ms"])
        anchor_wall_ms = float(_wall_to_ms(manifest["t0_wall"]))  # type: ignore[arg-type]

    # 1) Servidor (log real): parada:hombre_muerto + lease lost + permiso de daño.
    parsed_log, log_err = _parse_server_script_log(run_dir / "logs" / "server_script.log", anchor_t_ms, anchor_wall_ms)
    tick_deadman: int | None = None
    if parsed_log is None:
        srv_res = _criterion("inconcluso", log_err)
        dmg_res = _criterion("inconcluso", log_err)
    else:
        t7_takes = [r for r in parsed_log["take_rows"] if r["take"]["take_id"] == tid]
        rodando_rows = [r for r in t7_takes if r["take"]["state"] == "rodando"]
        if not rodando_rows:
            srv_res = _criterion("inconcluso", "t7_sin_rodando_en_server_log")
        else:
            first_rodando_tick = rodando_rows[0]["tick_ms"]
            # Buscar lease lost posterior al rodando (y a la parada del backend si tiene hora de pared).
            lease_after = [r for r in parsed_log["lease_lost"] if r["tick_ms"] >= first_rodando_tick]
            if not lease_after:
                # Si aun sin lease_lost la toma acabó en terminada u otro origen, es FALLA.
                term_any = next(
                    (r for r in t7_takes if r["tick_ms"] >= first_rodando_tick and r["take"]["state"] in ("terminada", "parada")),
                    None,
                )
                if term_any is not None and term_any["take"]["state"] == "terminada":
                    srv_res = _criterion("falla", "t7_termino_sin_hombre_muerto", {"take": term_any["take"]})
                elif term_any is not None and term_any["take"]["origin"] != "hombre_muerto":
                    srv_res = _criterion("falla", "origen_parada_no_hombre_muerto", {"take": term_any["take"]})
                else:
                    srv_res = _criterion("inconcluso", "sin_lease_lost_en_server_log")
            else:
                ll = lease_after[0]
                if ll["t_ms"] is not None and ll["t_ms"] < t_backend_stop - unc:
                    srv_res = _criterion(
                        "inconcluso",
                        "lease_lost_anterior_a_parada_backend",
                        {"lease_lost_t_ms": round(ll["t_ms"], 3), "t_backend_stop_ms": t_backend_stop},
                    )
                elif ll["age_ms"] < lease_ms:
                    srv_res = _criterion("falla", "lease_perdido_prematuro", {"age_ms": ll["age_ms"], "lease_ms": lease_ms})
                else:
                    after_rodando = [r for r in t7_takes if r["tick_ms"] >= first_rodando_tick]
                    term_row = next(
                        (r for r in after_rodando if r["take"]["state"] in ("parada", "terminada")),
                        None,
                    )
                    if term_row is None:
                        still_rolling = [
                            r for r in after_rodando
                            if r["take"]["state"] == "rodando" and r["tick_ms"] >= ll["tick_ms"] + SERVER_DEADMAN_STUCK_MS
                        ]
                        if still_rolling:
                            srv_res = _criterion(
                                "falla",
                                "hombre_muerto_no_paro_toma",
                                {"lease_lost_tick_ms": ll["tick_ms"], "still_rolling_tick_ms": still_rolling[-1]["tick_ms"]},
                            )
                        else:
                            srv_res = _criterion("inconcluso", "sin_parada_hombre_muerto_en_server_log")
                    elif term_row["take"]["state"] == "terminada":
                        srv_res = _criterion("falla", "t7_termino_sin_hombre_muerto", {"take": term_row["take"]})
                    elif term_row["take"]["origin"] != "hombre_muerto":
                        srv_res = _criterion("falla", "origen_parada_no_hombre_muerto", {"take": term_row["take"]})
                    elif term_row["take"]["t_ms"] >= term_row["take"]["dur_ms"]:
                        srv_res = _criterion("inconcluso", "t7_parada_en_dur_ms", {"take": term_row["take"]})
                    else:
                        tick_deadman = term_row["tick_ms"]
                        srv_res = _criterion(
                            "pasa",
                            None,
                            {
                                "lease_lost_age_ms": ll["age_ms"],
                                "lease_lost_tick_ms": ll["tick_ms"],
                                "deadman_tick_ms": tick_deadman,
                                "final_take": term_row["take"],
                            },
                        )

        # Permiso de daño en el servidor (logs/server_script.log).
        t7_dmg = [
            r for r in parsed_log["damage_rows"]
            if r["uid"] == director_uid and r["take_id"] == tid
        ]
        dmg_before = [r for r in t7_dmg if r["state"] == "preparada"]
        dmg_during = [r for r in t7_dmg if r["state"] in ("armada", "rodando")]
        dmg_after = [
            r for r in t7_dmg
            if r["state"] == "parada" and (tick_deadman is None or r["tick_ms"] >= tick_deadman)
        ]

        if any(r["allow_damage"] is True for r in dmg_during):
            dmg_res = _criterion(
                "falla",
                "dano_no_desactivado_en_arm",
                {"during_samples": [{"tick_ms": r["tick_ms"], "allow_damage": r["allow_damage"], "state": r["state"]} for r in dmg_during]},
            )
        elif not dmg_before:
            dmg_res = _criterion("inconcluso", "damage_sin_muestra_before")
        elif not dmg_during:
            dmg_res = _criterion("inconcluso", "damage_sin_muestra_during")
        elif not dmg_after:
            dmg_res = _criterion("inconcluso", "damage_sin_muestra_after")
        else:
            before_val = dmg_before[-1]["allow_damage"]
            after_val = dmg_after[-1]["allow_damage"]
            if after_val != before_val:
                dmg_res = _criterion(
                    "falla",
                    "permiso_dano_no_restaurado",
                    {"allow_damage_before": before_val, "allow_damage_after": after_val, "director_uid": director_uid},
                )
            else:
                dmg_res = _criterion(
                    "pasa",
                    None,
                    {"allow_damage_before": before_val, "allow_damage_during": False, "allow_damage_after": after_val, "director_uid": director_uid},
                )

    # 2) Cliente (sonda real): la cámara se suelta y control/HUD/vista vuelven tras parar el backend.
    probe_rows, p_err = _load_probe_jsonl(run_dir / "takes" / "T7_probe.jsonl", tid)
    if probe_rows is None:
        cli_res = _criterion("inconcluso", p_err)
    else:
        first_act = next((r for r in probe_rows if r["cam_active"] == 1), None)
        if first_act is None:
            cli_res = _criterion("inconcluso", "camara_inactiva_durante_toma")
        elif t_backend_stop <= float(first_act["t_ms"]):
            cli_res = _criterion("inconcluso", "backend_parado_antes_de_camara_activa")
        else:
            deadman_budget_ms = float(lease_ms) + DEADMAN_RELEASE_EXTRA_MS
            cli_res = _eval_probe_restore(
                probe_rows,
                t_go_req_ms=t_go_req,
                t_origin_lo=t_backend_stop,
                t_origin_hi=t_backend_stop,
                uncertainty_ms=unc,
                max_restore_ms=deadman_budget_ms,
                active_before_ms=t_backend_stop,
                require_not_before_origin=True,
            )
            if cli_res["verdict"] == "pasa":
                t_rel = float(cli_res["metrics"]["restore_t_ms"])
                t_nat_end = float(first_act["t_ms"]) + cam_dur_ms
                if t_rel >= t_nat_end - DEADMAN_NATURAL_MARGIN_MS:
                    cli_res = _criterion(
                        "inconcluso",
                        "fin_coincide_con_duracion_camino",
                        {**cli_res["metrics"], "expected_natural_end_ms": round(t_nat_end, 3)},
                    )

    return _combine_subverdicts({
        "server_deadman": srv_res,
        "client_release": cli_res,
        "damage_restore": dmg_res,
    })


# ---------------------------------------------------------------------------
# Punto de entrada público y CLI
# ---------------------------------------------------------------------------


def evaluate(run_dir: str | Path) -> dict[str, Any]:
    """Evalúa la carpeta de evidencia F5.2 y devuelve el veredicto estructurado."""
    root = Path(run_dir)
    manifest, manifest_err = _validate_manifest(root)
    if manifest is None:
        criteria = {cid: _criterion("inconcluso", manifest_err) for cid in CRITERIA_ORDER}
        return {
            "schema": SCHEMA_VERDICT,
            "verdict": "inconcluso",
            "exit_code": EXIT_CODES["inconcluso"],
            "criteria": criteria,
        }

    scan = _scan_take_headers(root)
    criteria = {
        "P1": _eval_p1(root, manifest, scan),
        "P2": _eval_p2(root, manifest, scan),
        "P3": _eval_p3(root, manifest, scan),
        "P4": _eval_p4(root, manifest, scan),
        "P5": _eval_p5(root, manifest, scan),
        "P6": _eval_p6(root, manifest, scan),
    }
    global_verdict = _aggregate_verdict([criteria[cid]["verdict"] for cid in CRITERIA_ORDER])
    return {
        "schema": SCHEMA_VERDICT,
        "verdict": global_verdict,
        "exit_code": EXIT_CODES[global_verdict],
        "criteria": criteria,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluador puro de evidencia F5.2 en partida (P1-P6).")
    parser.add_argument("run_dir", help="Carpeta de evidencia de la corrida F5.2.")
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
