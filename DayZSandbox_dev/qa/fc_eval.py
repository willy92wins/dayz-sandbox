"""Oráculo puro de la partida de cámara libre (FC1-FC5 y neg_busy).

Evalúa la evidencia en disco conforme al contrato `qa/FC_EVIDENCIA.md` y §6.1 de
`plans/2026-12-01-m1-f4-camara-2-brief.md`:
  fc1, fc2, fc3, fc4, fc5, neg_busy.

Solo biblioteca estándar (más `app.backend.camera_live.valid_cam_read`, también stdlib).
`evaluate(run_dir)` y `evaluate_criterion(run_dir, criterion_id)` no tienen efectos
secundarios y nunca escriben en disco.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from pathlib import Path
from typing import Any

DEV_ROOT = Path(__file__).resolve().parent.parent
if str(DEV_ROOT) not in sys.path:
    sys.path.insert(0, str(DEV_ROOT))

from app.backend.camera_live import valid_cam_read  # noqa: E402

# ---------------------------------------------------------------------------
# Constantes normativas con procedencia explícita (path:line)
# ---------------------------------------------------------------------------

# [ASSUMPTION] Esquemas de evidencia y veredicto FC (patrón qa/f4_eval.py:33-34).
SCHEMA_MANIFEST = "dsbx-fc-evidence/1"
SCHEMA_VERDICT = "dsbx-fc-verdict/1"

# Orden normativo de los 6 criterios de §6.1 (plans/2026-12-01-m1-f4-camara-2-brief.md:111-116).
CRITERIA_ORDER = (
    "fc1",
    "fc2",
    "fc3",
    "fc4",
    "fc5",
    "neg_busy",
)

# Códigos de salida de la suite QA (qa/f4_eval.py:50).
EXIT_CODES = {"PASA": 0, "FALLA": 1, "INCONCLUSO": 2}

# Valores de build permitidos en el cable (DayZSandbox/scripts/3_Game/DSBX_Wire.c:160,
# app/backend/bridge.py:483; plans/2026-12-02-tanda-willy-trailer.md:45 permite diag y retail).
ALLOWED_BUILDS = frozenset({"diag", "retail"})

# Identificador de mod base en -mod= (qa/f4_eval.py:57).
CORE_MOD_TOKEN = "dayzsandbox"

# Tolerancia de anclaje de reloj, hueco máximo de muestreo y épsilon de coma flotante
# (qa/f4_eval.py:124,144,178; FLOAT_EPS evita falsos FALLA por redondeo IEEE-754 en cotas cerradas <=).
CLOCK_JITTER_MS = 50.0
FC_MAX_GAP_MS = 250.0
FLOAT_EPS = 1e-9

# Constantes del mod (DayZSandbox/scripts/3_Game/DSBX_Const.c:53-56;
# plans/2026-12-01-m1-f4-camara-2-brief.md §2 D2:19, §4.1:56).
CAM_MAX_MARKS = 32
CAM_FREE_SPEED = 5.0
CAM_FREE_POW_MIN = -3
CAM_FREE_POW_MAX = 6

# Cotas de FC1 (plans/2026-12-01-m1-f4-camara-2-brief.md §6.1:111):
# - FC1_POS_TOL_M: «< 0,05 m» (estricto).
# - FC1_ANG_TOL_DEG: «< 0,5°» (estricto; dirección 3D y FOV [ASSUMPTION], igual que qa/f4_eval.py:130).
# - FC1_MIN_MOVE_BEFORE_MARK_M / FC1_MIN_MOVE_AFTER_MARK_M: [ASSUMPTION] umbrales de paso
#   realizado (50 % de los «50 m» previos y «200 m» posteriores estimados a ojo por la persona).
# - FC1_ARGS_MM_TOL / FC1_ARGS_MDEG_TOL: tolerancia de redondeo en args D7 (app/backend/scene_plan.py:45).
FC1_POS_TOL_M = 0.05
FC1_ANG_TOL_DEG = 0.5
FC1_MIN_MOVE_BEFORE_MARK_M = 25.0
FC1_MIN_MOVE_AFTER_MARK_M = 100.0
FC1_ARGS_MM_TOL = 2
FC1_ARGS_MDEG_TOL = 2

# Cotas de FC2 (plans/2026-12-01-m1-f4-camara-2-brief.md §6.1:112):
# - FC2_MIN_DURATION_MS: «moviéndose 20 s».
# - FC2_MAX_PLAYER_DISP_M: «el cuerpo del jugador no se mueve más de 0,1 m» (cerrado <= 0,1 m).
# - FC2_MIN_MOVING_MS / FC2_MIN_DIR_TRAVEL_M / FC2_MIN_STEP_*: [ASSUMPTION] umbrales de paso
#   realizado en las 6 direcciones (W, S, A, D, E, Q) filtrando cuantización de 1 mm.
FC2_MIN_DURATION_MS = 20000.0
FC2_MIN_MOVING_MS = 15000.0
FC2_MIN_DIR_TRAVEL_M = 1.0
FC2_MIN_STEP_DISP_M = 0.003
FC2_MIN_STEP_SPEED_MPS = 0.25
FC2_MAX_PLAYER_DISP_M = 0.1
FC2_DIRECTIONS = ("forward", "back", "left", "right", "up", "down")

# Cotas de FC3 (plans/2026-12-01-m1-f4-camara-2-brief.md §6.1:113, §4.2:61;
# DayZSandbox/scripts/5_Mission/DSBX_CamClient.c:502-506):
# - FC3_MAX_HEIGHT_DRIFT_M: «la altura no cambia más de 0,05 m» (cerrado <= 0,05 m).
# - FC3_GROUND_CLEARANCE_M: «nunca baja de 0,3 m sobre SurfaceY» (DSBX_CamClient.c:503).
# - FC3_MIN_LOOK_DOWN_PITCH_DEG / FC3_MIN_FORWARD_DIST_M: [ASSUMPTION] «mirar al suelo y pulsar W».
FC3_MAX_HEIGHT_DRIFT_M = 0.05
FC3_MIN_LOOK_DOWN_PITCH_DEG = -25.0
FC3_MIN_FORWARD_DIST_M = 5.0
FC3_MIN_STEP_DISP_M = 0.003
FC3_MIN_STEP_SPEED_MPS = 0.25
FC3_GROUND_CLEARANCE_M = 0.3
FC3_GROUND_CLAMP_MARGIN_M = 0.05

# Cotas de FC4 (plans/2026-12-01-m1-f4-camara-2-brief.md §6.1:114;
# DayZSandbox/scripts/3_Game/DSBX_Const.c:54-56; DSBX_CamClient.c:442-455,495):
# - 10 pulsaciones de «más rápido» -> 2^6 = 64 (320,0 m/s); 10 de «más lento» -> 2^-3 = 0,125 (0,625 m/s).
# - FC4_SPEED_REL_TOL / FC4_MIN_STEADY_MS / FC4_MIN_MOVING_SAMPLES: [ASSUMPTION] tolerancia
#   ±15 % sobre velocidad horizontal sostenida (separa limpiamente potencias adyacentes de 2).
FC4_REQUIRED_PULSES = 10
FC4_FAST_POW = CAM_FREE_POW_MAX
FC4_SLOW_POW = CAM_FREE_POW_MIN
FC4_FAST_MULT = 2.0 ** FC4_FAST_POW
FC4_SLOW_MULT = 2.0 ** FC4_SLOW_POW
FC4_FAST_SPEED_MPS = CAM_FREE_SPEED * FC4_FAST_MULT
FC4_SLOW_SPEED_MPS = CAM_FREE_SPEED * FC4_SLOW_MULT
FC4_SPEED_REL_TOL = 0.15
FC4_MIN_STEADY_MS = 300.0
FC4_MIN_MOVING_SAMPLES = 4

# Cotas de FC5 (plans/2026-12-01-m1-f4-camara-2-brief.md §6.1:115;
# reutiliza máscaras y cotas de qa/f4_eval.py:140-142,152,169 y DSBX_CamClient.c:4,55-62,835-1035):
# - HUD_REQUIRED_HIDE_MASK = 1 | 2 | 128 | 256 = 387.
# - FC5_RESTORE_MAX_MS: «devuelve el control en < 1 s con el HUD de antes» (estricto < 1000 ms).
HUD_REQUIRED_HIDE_MASK = 1 | 2 | 128 | 256
HUD_FLAGS_MAX_MASK = (1 << 12) - 1
HUD_AUX_MAX_MASK = (1 << 7) - 1
FC5_RESTORE_MAX_MS = 1000.0
FC5_MIN_FREE_SAMPLES = 10
FC5_MIN_FREE_SPAN_MS = 1000.0
VIEW_PLAYER_MAX_DIST_M = 5.0

VALID_SAMPLE_SOURCES = frozenset({"client_frame_log", "client_hud_log", "camera_read"})
_HUD_STATE_KEYS = ("hud_visible", "quickbar_visible", "hud_flags_mask", "aux_vis_mask")
_HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


# ---------------------------------------------------------------------------
# Utilidades geométricas y de validación (reutilizan convenciones de f4_eval.py)
# ---------------------------------------------------------------------------


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _is_vec3(val: Any) -> bool:
    return isinstance(val, list) and len(val) == 3 and all(_is_finite(c) for c in val)


def _is_hex(val: Any, pattern: re.Pattern[str]) -> bool:
    return isinstance(val, str) and pattern.fullmatch(val) is not None


def _dist3(
    a: list[float] | tuple[float, float, float],
    b: list[float] | tuple[float, float, float],
) -> float:
    return math.sqrt(
        (float(a[0]) - float(b[0])) ** 2
        + (float(a[1]) - float(b[1])) ** 2
        + (float(a[2]) - float(b[2])) ** 2
    )


def yaw_pitch_to_forward(yaw_deg: float, pitch_deg: float) -> tuple[float, float, float]:
    """Dirección unitaria de cámara desde (yaw_deg, pitch_deg) (DSBX_CamClient.c:272-296)."""
    yr = math.radians(yaw_deg)
    pr = math.radians(pitch_deg)
    cp = math.cos(pr)
    return (cp * math.sin(yr), math.sin(pr), cp * math.cos(yr))


def dir_angle_deg(yaw1_deg: float, pitch1_deg: float, yaw2_deg: float, pitch2_deg: float) -> float:
    """Ángulo geodésico en grados entre dos direcciones de vista (inmune al cruce 0°/360°)."""
    a = yaw_pitch_to_forward(yaw1_deg, pitch1_deg)
    b = yaw_pitch_to_forward(yaw2_deg, pitch2_deg)
    dot = max(-1.0, min(1.0, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]))
    return math.degrees(math.acos(dot))


def pose_errors_wire(pose_obs: list[int], pose_ref: list[int]) -> dict[str, float]:
    """Errores 3D (m), orientación geodésica (°) y FOV (°) entre dos poses de cable de 6 enteros."""
    pos_err_m = _dist3(
        (pose_obs[0] / 1000.0, pose_obs[1] / 1000.0, pose_obs[2] / 1000.0),
        (pose_ref[0] / 1000.0, pose_ref[1] / 1000.0, pose_ref[2] / 1000.0),
    )
    ori_err_deg = dir_angle_deg(
        pose_obs[3] / 1000.0,
        pose_obs[4] / 1000.0,
        pose_ref[3] / 1000.0,
        pose_ref[4] / 1000.0,
    )
    fov_err_deg = abs(pose_obs[5] - pose_ref[5]) / 1000.0
    return {
        "pos_err_m": pos_err_m,
        "ori_err_deg": ori_err_deg,
        "fov_err_deg": fov_err_deg,
    }


def _midpoint_yaw_rad(yaw0_deg: float, yaw1_deg: float) -> float:
    """Yaw medio en radianes por el arco más corto (inmune al cruce 0°/360°)."""
    diff = (yaw1_deg - yaw0_deg + 180.0) % 360.0 - 180.0
    mid_deg = (yaw0_deg + 0.5 * diff) % 360.0
    return math.radians(mid_deg)


def _mdeg_mod_diff(a: int, b: int) -> int:
    d = abs((a - b) % 360000)
    return min(d, 360000 - d)


def _pose_pos_m(pose: list[int]) -> tuple[float, float, float]:
    return (pose[0] / 1000.0, pose[1] / 1000.0, pose[2] / 1000.0)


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


def _combine_subverdicts(parts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    verdicts = [p["verdict"] for p in parts.values()]
    agg = _aggregate_verdict(verdicts)
    if agg == "PASA":
        return _criterion("PASA", None, parts)
    if agg == "FALLA":
        reasons = [
            f"{k}:{p['reason']}" if p.get("reason") else k
            for k, p in parts.items()
            if p["verdict"] == "FALLA"
        ]
        return _criterion("FALLA", "; ".join(reasons), parts)
    reasons = [
        f"{k}:{p['reason']}" if p.get("reason") else k
        for k, p in parts.items()
        if p["verdict"] != "PASA"
    ]
    return _criterion("INCONCLUSO", "; ".join(reasons), parts)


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


def _mod_tokens(mod_arg: str) -> set[str]:
    """Extrae nombres de mod normalizados de un argumento `-mod=` separado por `;` (qa/f4_eval.py:557)."""
    tokens: set[str] = set()
    for part in mod_arg.split(";"):
        seg = part.strip().replace("\\", "/").rstrip("/")
        if not seg:
            continue
        base = seg.rsplit("/", 1)[-1].lstrip("@").strip().lower()
        if base:
            tokens.add(base)
    return tokens


def _valid_hud_snapshot(obj: Any, *, require_t_ms: bool = True) -> bool:
    if not isinstance(obj, dict):
        return False
    if require_t_ms and not _is_finite(obj.get("t_ms")):
        return False
    if not isinstance(obj.get("hud_visible"), bool):
        return False
    if not isinstance(obj.get("quickbar_visible"), bool):
        return False
    fmask = obj.get("hud_flags_mask")
    amask = obj.get("aux_vis_mask")
    if not _is_int(fmask) or not (0 <= fmask <= HUD_FLAGS_MAX_MASK):
        return False
    if not _is_int(amask) or not (0 <= amask <= HUD_AUX_MAX_MASK):
        return False
    return True


def _hud_state_tuple(obj: dict[str, Any]) -> tuple[bool, bool, int, int]:
    return (
        bool(obj["hud_visible"]),
        bool(obj["quickbar_visible"]),
        int(obj["hud_flags_mask"]),
        int(obj["aux_vis_mask"]),
    )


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
    if manifest.get("build") not in ALLOWED_BUILDS:
        return None, "manifest_build_invalido"
    dayz_ver = manifest.get("dayz_version")
    if not isinstance(dayz_ver, str) or not dayz_ver.strip():
        return None, "manifest_incompleto:dayz_version"
    pbos = manifest.get("pbo_sha256")
    if not isinstance(pbos, dict) or not _is_hex(pbos.get("core"), _HEX64_RE):
        return None, "manifest_incompleto:pbo_sha256"
    qa_sha = pbos.get("qa_probe")
    if qa_sha is not None and not _is_hex(qa_sha, _HEX64_RE):
        return None, "manifest_incompleto:pbo_sha256.qa_probe"
    mods = manifest.get("mods")
    if not isinstance(mods, dict):
        return None, "manifest_incompleto:mods"
    for role in ("server", "client"):
        mod_arg = mods.get(role)
        if not isinstance(mod_arg, str) or not mod_arg.strip():
            return None, f"manifest_incompleto:mods.{role}"
        if CORE_MOD_TOKEN not in _mod_tokens(mod_arg):
            return None, f"manifest_mod_sin_core:{role}"
    return manifest, None


def _validate_step(
    step_obj: Any,
    label: str,
) -> tuple[tuple[str, float, float, list[dict[str, Any]]] | None, str | None]:
    """Valida el envoltorio común de un paso humano: instruccion, t_inicio, t_fin, samples."""
    if not isinstance(step_obj, dict):
        return None, f"{label}_ausente_o_invalido"
    instr = step_obj.get("instruccion")
    if not isinstance(instr, str) or not instr.strip():
        return None, f"{label}_sin_instruccion"
    t_ini = step_obj.get("t_inicio")
    t_fin = step_obj.get("t_fin")
    if not (_is_finite(t_ini) and _is_finite(t_fin)):
        return None, f"{label}_intervalo_invalido"
    t_ini_f = float(t_ini)
    t_fin_f = float(t_fin)
    if t_fin_f <= t_ini_f:
        return None, f"{label}_intervalo_no_creciente"
    samples = step_obj.get("samples")
    if not isinstance(samples, list) or not samples:
        return None, f"{label}_sin_muestras_repetir"
    prev_t: float | None = None
    for idx, rec in enumerate(samples):
        if not isinstance(rec, dict):
            return None, f"{label}_muestra_no_objeto:{idx}"
        t_ms = rec.get("t_ms")
        if not _is_finite(t_ms):
            return None, f"{label}_muestra_t_invalido:{idx}"
        t_f = float(t_ms)
        if prev_t is not None and t_f < prev_t:
            return None, f"{label}_muestra_t_no_monotono:{idx}"
        if t_f < t_ini_f - CLOCK_JITTER_MS or t_f > t_fin_f + CLOCK_JITTER_MS:
            return None, f"{label}_muestra_fuera_de_intervalo:{idx}"
        frame = rec.get("frame")
        if frame is not None and (not _is_int(frame) or frame < 0):
            return None, f"{label}_muestra_frame_invalido:{idx}"
        source = rec.get("source")
        if source is not None and source not in VALID_SAMPLE_SOURCES:
            return None, f"{label}_muestra_source_invalido:{idx}"
        prev_t = t_f
    return (instr.strip(), t_ini_f, t_fin_f, samples), None


def _valid_op_envelope(op: Any, expected_verb: str) -> bool:
    return (
        isinstance(op, dict)
        and op.get("verb") == expected_verb
        and _is_finite(op.get("t_req_ms"))
        and _is_finite(op.get("t_done_ms"))
        and float(op["t_done_ms"]) >= float(op["t_req_ms"])
        and op.get("status") in ("done", "rejected", "error")
    )


def _valid_read_envelope(obj: Any) -> bool:
    return (
        isinstance(obj, dict)
        and _is_finite(obj.get("t_ms"))
        and obj.get("verb") == "camera.read"
        and obj.get("status") in ("done", "rejected", "error")
    )


# ---------------------------------------------------------------------------
# FC1: cámara libre -> ~50 m -> Marcar pose -> ~200 m -> 1 clave -> play + read
# ---------------------------------------------------------------------------


def _validate_fc1_play_args(args: Any, mark_entry: list[int]) -> str | None:
    """Comprueba que play_op.args (si existe) es de 1 clave y coincide con la marca por D7."""
    if not isinstance(args, dict):
        return "fc1_play_args_invalidos"
    if args.get("f2") != 1 or not _is_int(args.get("f2")):
        return "fc1_play_args_sin_f2_1"
    arr_names = (
        "c_t_ms", "c_x_mm", "c_y_mm", "c_z_mm",
        "c_yaw_mdeg", "c_pitch_mdeg", "c_fov_mdeg", "c_focus_mm",
    )
    for name in arr_names:
        arr = args.get(name)
        if not isinstance(arr, list) or len(arr) != 1 or not _is_int(arr[0]):
            return f"fc1_play_args_no_una_clave:{name}"
    if args["c_t_ms"][0] != 0:
        return "fc1_play_args_t0_distinto_cero"

    _seq, mx_mm, my_mm, mz_mm, myaw, mpitch, mfov, mground = mark_entry
    expected_y_rel_mm = my_mm - mground
    if (
        abs(args["c_x_mm"][0] - mx_mm) > FC1_ARGS_MM_TOL
        or abs(args["c_y_mm"][0] - expected_y_rel_mm) > FC1_ARGS_MM_TOL
        or abs(args["c_z_mm"][0] - mz_mm) > FC1_ARGS_MM_TOL
        or _mdeg_mod_diff(args["c_yaw_mdeg"][0], myaw) > FC1_ARGS_MDEG_TOL
        or abs(args["c_pitch_mdeg"][0] - mpitch) > FC1_ARGS_MDEG_TOL
        or abs(args["c_fov_mdeg"][0] - mfov) > FC1_ARGS_MDEG_TOL
    ):
        return "fc1_play_args_no_coinciden_con_marca"
    return None


def _eval_fc1(run_dir: Path) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "fc1.json")
    if data is None:
        return _criterion("INCONCLUSO", f"fc1:{err}")

    free_op = data.get("free_op")
    if not _valid_op_envelope(free_op, "camera.free"):
        return _criterion("INCONCLUSO", "fc1_free_op_invalido")
    if free_op["status"] != "done":
        return _criterion(
            "FALLA",
            f"fc1_free_{free_op['status']}:{free_op.get('reason')}",
            {"status": free_op["status"], "reason": free_op.get("reason")},
        )
    if not valid_cam_read(free_op.get("read")):
        return _criterion("INCONCLUSO", "fc1_free_lectura_invalida")
    free_cam = free_op["read"]["cam"]
    if (
        free_cam["active"] != 1
        or free_cam["playing"] != 0
        or free_cam["mode"] != "free"
        or free_cam["cam_id"] != ""
    ):
        return _criterion("FALLA", "fc1_free_estado_invalido", {"cam": free_cam})

    step_parsed, step_err = _validate_step(data.get("paso"), "fc1_paso")
    if step_parsed is None:
        return _criterion("INCONCLUSO", step_err)
    _instr, _t_ini, _t_fin, samples = step_parsed

    for idx, rec in enumerate(samples):
        if not valid_cam_read(rec.get("read")):
            return _criterion("INCONCLUSO", f"fc1_muestra_lectura_invalida:{idx}")

    free_samples = [
        s for s in samples
        if s["read"]["cam"]["active"] == 1 and s["read"]["cam"]["mode"] == "free"
    ]
    if len(free_samples) < 2:
        return _criterion(
            "INCONCLUSO",
            "fc1_sin_muestras_libres_repetir",
            {"free_samples_n": len(free_samples)},
        )

    initial_mark_seq = int(free_cam["mark_seq"])
    marked_seq = data.get("marked_seq")
    if not _is_int(marked_seq) or marked_seq <= initial_mark_seq:
        return _criterion(
            "INCONCLUSO",
            "fc1_sin_marca_repetir",
            {"initial_mark_seq": initial_mark_seq, "marked_seq": marked_seq},
        )

    mark_idx: int | None = None
    mark_entry: list[int] | None = None
    for idx, s in enumerate(free_samples):
        for item in s["read"]["cam"]["marks"]:
            if item[0] == marked_seq:
                mark_idx = idx
                mark_entry = list(item)
                break
        if mark_idx is not None:
            break

    if mark_idx is None or mark_entry is None:
        return _criterion(
            "INCONCLUSO",
            "fc1_sin_marca_repetir",
            {"initial_mark_seq": initial_mark_seq, "marked_seq": marked_seq},
        )

    mark_uncertainty_ms: float | None = None
    if mark_idx > 0:
        mark_uncertainty_ms = float(free_samples[mark_idx]["t_ms"]) - float(free_samples[mark_idx - 1]["t_ms"])

    start_pos_m = _pose_pos_m(free_samples[0]["read"]["cam"]["pose"])
    mark_pose = mark_entry[1:7]
    mark_pos_m = _pose_pos_m(mark_pose)
    final_free_pos_m = _pose_pos_m(free_samples[-1]["read"]["cam"]["pose"])

    dist_before_mark_m = _dist3(start_pos_m, mark_pos_m)
    dist_after_mark_m = _dist3(mark_pos_m, final_free_pos_m)
    max_dist_after_mark_m = max(
        (_dist3(mark_pos_m, _pose_pos_m(s["read"]["cam"]["pose"])) for s in free_samples[mark_idx:]),
        default=0.0,
    )

    step_metrics: dict[str, Any] = {
        "marked_seq": marked_seq,
        "mark_ground_mm": mark_entry[7],
        "free_samples_n": len(free_samples),
        "dist_before_mark_m": round(dist_before_mark_m, 3),
        "min_move_before_mark_m": FC1_MIN_MOVE_BEFORE_MARK_M,
        "dist_after_mark_m": round(dist_after_mark_m, 3),
        "max_dist_after_mark_m": round(max_dist_after_mark_m, 3),
        "min_move_after_mark_m": FC1_MIN_MOVE_AFTER_MARK_M,
        "mark_uncertainty_ms": None if mark_uncertainty_ms is None else round(mark_uncertainty_ms, 3),
    }

    if dist_before_mark_m < FC1_MIN_MOVE_BEFORE_MARK_M:
        return _criterion("INCONCLUSO", "fc1_desplazamiento_previo_insuficiente_repetir", step_metrics)
    if dist_after_mark_m < FC1_MIN_MOVE_AFTER_MARK_M:
        return _criterion("INCONCLUSO", "fc1_desplazamiento_posterior_insuficiente_repetir", step_metrics)

    play_op = data.get("play_op")
    read_op = data.get("read_op")
    if not _valid_op_envelope(play_op, "camera.play") or not _valid_op_envelope(read_op, "camera.read"):
        return _criterion("INCONCLUSO", "fc1_play_o_read_op_invalido", step_metrics)

    t_last_free = float(free_samples[-1]["t_ms"])
    if float(play_op["t_req_ms"]) < t_last_free - CLOCK_JITTER_MS:
        return _criterion("INCONCLUSO", "fc1_play_anterior_a_recorrido", step_metrics)
    if float(read_op["t_req_ms"]) < float(play_op["t_req_ms"]):
        return _criterion("INCONCLUSO", "fc1_read_anterior_a_play", step_metrics)

    if "args" in play_op and play_op["args"] is not None:
        args_err = _validate_fc1_play_args(play_op["args"], mark_entry)
        if args_err is not None:
            return _criterion("INCONCLUSO", args_err, step_metrics)

    for label, op in (("play", play_op), ("read", read_op)):
        if op["status"] != "done":
            return _criterion(
                "FALLA",
                f"fc1_{label}_{op['status']}:{op.get('reason')}",
                {**step_metrics, "op": label, "status": op["status"], "reason": op.get("reason")},
            )
        if not valid_cam_read(op.get("read")):
            return _criterion("INCONCLUSO", f"fc1_{label}_lectura_invalida", step_metrics)

    play_cam = play_op["read"]["cam"]
    read_cam = read_op["read"]["cam"]
    for label, cam in (("play", play_cam), ("read", read_cam)):
        if (
            cam["active"] != 1
            or cam["playing"] != 0
            or cam["mode"] != "path"
            or cam["cam_id"] == ""
            or cam["t_ms"] != 0
            or cam["dur_ms"] != 0
        ):
            return _criterion(
                "FALLA",
                f"fc1_{label}_estado_invalido",
                {**step_metrics, "op": label, "cam": cam},
            )
    if read_cam["cam_id"] != play_cam["cam_id"]:
        return _criterion(
            "FALLA",
            "fc1_cam_id_inconsistente",
            {**step_metrics, "play_cam_id": play_cam["cam_id"], "read_cam_id": read_cam["cam_id"]},
        )

    if read_cam["mark_seq"] - marked_seq < CAM_MAX_MARKS:
        kept = any(item[0] == marked_seq for item in read_cam["marks"])
        if not kept:
            return _criterion("FALLA", "fc1_marca_no_conservada", step_metrics)

    errs = pose_errors_wire(read_cam["pose"], mark_pose)
    play_errs = pose_errors_wire(play_cam["pose"], mark_pose)
    metrics = {
        **step_metrics,
        "cam_id": read_cam["cam_id"],
        "pos_err_m": round(errs["pos_err_m"], 6),
        "ori_err_deg": round(errs["ori_err_deg"], 6),
        "fov_err_deg": round(errs["fov_err_deg"], 6),
        "play_pos_err_m": round(play_errs["pos_err_m"], 6),
        "tol_m": FC1_POS_TOL_M,
        "tol_deg": FC1_ANG_TOL_DEG,
    }
    if errs["pos_err_m"] >= FC1_POS_TOL_M:
        return _criterion("FALLA", "fc1_desvio_posicion", metrics)
    if errs["ori_err_deg"] >= FC1_ANG_TOL_DEG:
        return _criterion("FALLA", "fc1_desvio_orientacion", metrics)
    if errs["fov_err_deg"] >= FC1_ANG_TOL_DEG:
        return _criterion("FALLA", "fc1_desvio_fov", metrics)

    return _criterion("PASA", None, metrics)


# ---------------------------------------------------------------------------
# FC2: cámara libre moviéndose 20 s en 6 direcciones; jugador <= 0,1 m
# ---------------------------------------------------------------------------


def _eval_fc2(run_dir: Path) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "fc2.json")
    if data is None:
        return _criterion("INCONCLUSO", f"fc2:{err}")

    step_parsed, step_err = _validate_step(data.get("paso"), "fc2_paso")
    if step_parsed is None:
        return _criterion("INCONCLUSO", step_err)
    _instr, _t_ini, _t_fin, samples = step_parsed

    for idx, rec in enumerate(samples):
        if not valid_cam_read(rec.get("read")):
            return _criterion("INCONCLUSO", f"fc2_muestra_lectura_invalida:{idx}")
        if not _is_vec3(rec.get("player_pos_m")):
            return _criterion("INCONCLUSO", f"fc2_muestra_player_pos_invalido:{idx}")
        if "menu_open" in rec and not isinstance(rec["menu_open"], bool):
            return _criterion("INCONCLUSO", f"fc2_muestra_menu_open_invalido:{idx}")
        if "control_disabled" in rec and not isinstance(rec["control_disabled"], bool):
            return _criterion("INCONCLUSO", f"fc2_muestra_control_invalido:{idx}")

    free_samples = [
        s for s in samples
        if s["read"]["cam"]["active"] == 1 and s["read"]["cam"]["mode"] == "free"
    ]
    if len(free_samples) < 2:
        return _criterion(
            "INCONCLUSO",
            "fc2_sin_muestras_libres_repetir",
            {"free_samples_n": len(free_samples)},
        )

    if all(s.get("menu_open") is True for s in free_samples):
        return _criterion("INCONCLUSO", "fc2_menu_abierto_repetir", {"free_samples_n": len(free_samples)})

    travel: dict[str, float] = {d: 0.0 for d in FC2_DIRECTIONS}
    moving_ms = 0.0
    max_gap_ms = 0.0
    for i in range(1, len(free_samples)):
        s0 = free_samples[i - 1]
        s1 = free_samples[i]
        dt_ms = float(s1["t_ms"]) - float(s0["t_ms"])
        if dt_ms > max_gap_ms:
            max_gap_ms = dt_ms
        if dt_ms <= 0.0:
            continue
        dt_s = dt_ms / 1000.0
        p0 = s0["read"]["cam"]["pose"]
        p1 = s1["read"]["cam"]["pose"]
        dx = (p1[0] - p0[0]) / 1000.0
        dy = (p1[1] - p0[1]) / 1000.0
        dz = (p1[2] - p0[2]) / 1000.0
        speed3 = math.sqrt(dx * dx + dy * dy + dz * dz) / dt_s
        if speed3 >= FC2_MIN_STEP_SPEED_MPS:
            moving_ms += dt_ms
        mid_yaw = _midpoint_yaw_rad(p0[3] / 1000.0, p1[3] / 1000.0)
        d_fwd = dx * math.sin(mid_yaw) + dz * math.cos(mid_yaw)
        d_right = dx * math.cos(mid_yaw) - dz * math.sin(mid_yaw)
        d_up = dy
        for val, pos_key, neg_key in (
            (d_fwd, "forward", "back"),
            (d_right, "right", "left"),
            (d_up, "up", "down"),
        ):
            if abs(val) >= FC2_MIN_STEP_DISP_M and (abs(val) / dt_s) >= FC2_MIN_STEP_SPEED_MPS:
                if val > 0.0:
                    travel[pos_key] += val
                else:
                    travel[neg_key] += -val

    free_span_ms = float(free_samples[-1]["t_ms"]) - float(free_samples[0]["t_ms"])
    p0_player = free_samples[0]["player_pos_m"]
    max_player_disp_m = max(_dist3(p0_player, s["player_pos_m"]) for s in free_samples)
    ctrl_vals = [s["control_disabled"] for s in free_samples if "control_disabled" in s]
    missing_dirs = [d for d in FC2_DIRECTIONS if travel[d] < FC2_MIN_DIR_TRAVEL_M]

    metrics: dict[str, Any] = {
        "free_samples_n": len(free_samples),
        "free_span_ms": round(free_span_ms, 3),
        "min_duration_ms": FC2_MIN_DURATION_MS,
        "moving_ms": round(moving_ms, 3),
        "min_moving_ms": FC2_MIN_MOVING_MS,
        "max_gap_ms": round(max_gap_ms, 3),
        "max_allowed_gap_ms": FC_MAX_GAP_MS,
        "dir_travel_m": {k: round(v, 3) for k, v in travel.items()},
        "min_dir_travel_m": FC2_MIN_DIR_TRAVEL_M,
        "missing_dirs": missing_dirs,
        "max_player_disp_m": round(max_player_disp_m, 6),
        "max_allowed_player_disp_m": FC2_MAX_PLAYER_DISP_M,
        "control_disabled_all_true": None if not ctrl_vals else all(ctrl_vals),
    }

    # Primero comprobar que el paso ocurrió de verdad (nunca PASA ni FALLA si faltó).
    if missing_dirs:
        return _criterion("INCONCLUSO", f"fc2_faltan_direcciones_repetir:{','.join(missing_dirs)}", metrics)
    if free_span_ms < FC2_MIN_DURATION_MS:
        return _criterion("INCONCLUSO", "fc2_duracion_insuficiente_repetir", metrics)
    if moving_ms < FC2_MIN_MOVING_MS:
        return _criterion("INCONCLUSO", "fc2_tiempo_en_movimiento_insuficiente_repetir", metrics)
    if max_gap_ms > FC_MAX_GAP_MS:
        return _criterion("INCONCLUSO", "fc2_hueco_muestreo_repetir", metrics)

    if max_player_disp_m > FC2_MAX_PLAYER_DISP_M + FLOAT_EPS:
        return _criterion("FALLA", "fc2_jugador_se_movio", metrics)

    return _criterion("PASA", None, metrics)


# ---------------------------------------------------------------------------
# FC3: mirar al suelo y pulsar W -> altura no cambia más de 0,05 m (D2)
# ---------------------------------------------------------------------------


def _eval_fc3(run_dir: Path) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "fc3.json")
    if data is None:
        return _criterion("INCONCLUSO", f"fc3:{err}")

    step_parsed, step_err = _validate_step(data.get("paso"), "fc3_paso")
    if step_parsed is None:
        return _criterion("INCONCLUSO", step_err)
    _instr, _t_ini, _t_fin, samples = step_parsed

    for idx, rec in enumerate(samples):
        if not valid_cam_read(rec.get("read")):
            return _criterion("INCONCLUSO", f"fc3_muestra_lectura_invalida:{idx}")

    free_samples = [
        s for s in samples
        if s["read"]["cam"]["active"] == 1 and s["read"]["cam"]["mode"] == "free"
    ]
    if len(free_samples) < 2:
        return _criterion(
            "INCONCLUSO",
            "fc3_sin_muestras_libres_repetir",
            {"free_samples_n": len(free_samples)},
        )

    # Tramos contiguos con la cámara mirando hacia abajo (pitch <= -25°).
    look_down_segs: list[list[dict[str, Any]]] = []
    cur_seg: list[dict[str, Any]] = []
    min_pitch_seen = min(s["read"]["cam"]["pose"][4] / 1000.0 for s in free_samples)
    for s in free_samples:
        pitch_deg = s["read"]["cam"]["pose"][4] / 1000.0
        if pitch_deg <= FC3_MIN_LOOK_DOWN_PITCH_DEG:
            cur_seg.append(s)
        else:
            if len(cur_seg) >= 2:
                look_down_segs.append(cur_seg)
            cur_seg = []
    if len(cur_seg) >= 2:
        look_down_segs.append(cur_seg)

    if not look_down_segs:
        return _criterion(
            "INCONCLUSO",
            "fc3_no_miro_abajo_repetir",
            {
                "free_samples_n": len(free_samples),
                "min_pitch_deg": round(min_pitch_seen, 3),
                "required_pitch_deg": FC3_MIN_LOOK_DOWN_PITCH_DEG,
            },
        )

    # Elegir el tramo mirando abajo con mayor avance frontal horizontal (W).
    best_seg: list[dict[str, Any]] | None = None
    best_fwd = -1.0
    best_first_k = -1
    best_last_k = -1

    for seg in look_down_segs:
        fwd_total = 0.0
        first_k: int | None = None
        last_k: int | None = None
        for k in range(len(seg) - 1):
            s0 = seg[k]
            s1 = seg[k + 1]
            dt_s = (float(s1["t_ms"]) - float(s0["t_ms"])) / 1000.0
            if dt_s <= 0.0:
                continue
            p0 = s0["read"]["cam"]["pose"]
            p1 = s1["read"]["cam"]["pose"]
            dx = (p1[0] - p0[0]) / 1000.0
            dz = (p1[2] - p0[2]) / 1000.0
            mid_yaw = _midpoint_yaw_rad(p0[3] / 1000.0, p1[3] / 1000.0)
            d_fwd = dx * math.sin(mid_yaw) + dz * math.cos(mid_yaw)
            if d_fwd >= FC3_MIN_STEP_DISP_M and (d_fwd / dt_s) >= FC3_MIN_STEP_SPEED_MPS:
                fwd_total += d_fwd
                if first_k is None:
                    first_k = k
                last_k = k
        if fwd_total > best_fwd:
            best_fwd = fwd_total
            best_seg = seg
            best_first_k = -1 if first_k is None else first_k
            best_last_k = -1 if last_k is None else last_k

    if best_seg is None or best_first_k < 0 or best_fwd < FC3_MIN_FORWARD_DIST_M:
        return _criterion(
            "INCONCLUSO",
            "fc3_no_avanzo_repetir",
            {
                "free_samples_n": len(free_samples),
                "min_pitch_deg": round(min_pitch_seen, 3),
                "forward_dist_m": round(max(0.0, best_fwd), 3),
                "min_forward_dist_m": FC3_MIN_FORWARD_DIST_M,
            },
        )

    win = best_seg[best_first_k : best_last_k + 2]
    ys = [s["read"]["cam"]["pose"][1] / 1000.0 for s in win]
    grounds = [s["read"]["cam"]["ground_mm"] / 1000.0 for s in win]
    pitches = [s["read"]["cam"]["pose"][4] / 1000.0 for s in win]
    max_gap_ms = max(
        (float(win[i]["t_ms"]) - float(win[i - 1]["t_ms"]) for i in range(1, len(win))),
        default=0.0,
    )
    y_start = ys[0]
    y_min = min(ys)
    y_max = max(ys)
    height_drift_m = y_max - y_min
    min_clearance_m = min(y - g for y, g in zip(ys, grounds))

    metrics: dict[str, Any] = {
        "window_samples_n": len(win),
        "window_span_ms": round(float(win[-1]["t_ms"]) - float(win[0]["t_ms"]), 3),
        "max_gap_ms": round(max_gap_ms, 3),
        "max_allowed_gap_ms": FC_MAX_GAP_MS,
        "forward_dist_m": round(best_fwd, 3),
        "min_forward_dist_m": FC3_MIN_FORWARD_DIST_M,
        "min_pitch_deg": round(min(pitches), 3),
        "max_pitch_deg": round(max(pitches), 3),
        "y_start_m": round(y_start, 4),
        "y_min_m": round(y_min, 4),
        "y_max_m": round(y_max, 4),
        "height_drift_m": round(height_drift_m, 6),
        "max_height_drift_m": FC3_MAX_HEIGHT_DRIFT_M,
        "min_ground_clearance_m": round(min_clearance_m, 4),
    }

    if height_drift_m > FC3_MAX_HEIGHT_DRIFT_M + FLOAT_EPS:
        sank = (y_start - y_min) > FC3_MAX_HEIGHT_DRIFT_M + FLOAT_EPS
        max_idx = ys.index(y_max)
        clearance_at_max = ys[max_idx] - grounds[max_idx]
        ground_rose = (max(grounds) - grounds[0]) > FC3_MAX_HEIGHT_DRIFT_M + FLOAT_EPS
        if (
            not sank
            and clearance_at_max <= (FC3_GROUND_CLEARANCE_M + FC3_GROUND_CLAMP_MARGIN_M)
            and ground_rose
        ):
            return _criterion("INCONCLUSO", "fc3_roce_terreno_repetir", metrics)
        return _criterion("FALLA", "fc3_altura_cambio", metrics)

    if max_gap_ms > FC_MAX_GAP_MS:
        return _criterion("INCONCLUSO", "fc3_hueco_muestreo_repetir", metrics)

    return _criterion("PASA", None, metrics)


# ---------------------------------------------------------------------------
# FC4: 10x más rápido -> 2^6 (320 m/s), 10x más lento -> 2^-3 (0,625 m/s)
# ---------------------------------------------------------------------------


def _eval_fc4_phase(phase_obj: Any, phase_name: str, expected_pow: int) -> dict[str, Any]:
    step_parsed, step_err = _validate_step(phase_obj, f"fc4_{phase_name}")
    if step_parsed is None:
        return _criterion("INCONCLUSO", step_err)
    _instr, _t_ini, _t_fin, samples = step_parsed

    pulses = phase_obj.get("pulses_recorded")
    if pulses is not None:
        if not _is_int(pulses) or pulses < 0:
            return _criterion("INCONCLUSO", f"fc4_{phase_name}_pulses_invalido")
        if pulses < FC4_REQUIRED_PULSES:
            return _criterion(
                "INCONCLUSO",
                f"fc4_{phase_name}_pulsaciones_insuficientes_repetir",
                {"pulses_recorded": pulses, "required_pulses": FC4_REQUIRED_PULSES},
            )

    free_pows: list[int] = []
    for idx, rec in enumerate(samples):
        if not valid_cam_read(rec.get("read")):
            return _criterion("INCONCLUSO", f"fc4_{phase_name}_muestra_lectura_invalida:{idx}")
        if "free_pow" in rec and rec["free_pow"] is not None:
            if not _is_int(rec["free_pow"]):
                return _criterion("INCONCLUSO", f"fc4_{phase_name}_free_pow_invalido:{idx}")
            free_pows.append(int(rec["free_pow"]))

    free_samples = [
        s for s in samples
        if s["read"]["cam"]["active"] == 1 and s["read"]["cam"]["mode"] == "free"
    ]
    if len(free_samples) < 2:
        return _criterion(
            "INCONCLUSO",
            f"fc4_{phase_name}_sin_muestras_libres_repetir",
            {"free_samples_n": len(free_samples)},
        )

    expected_mult = 2.0 ** expected_pow
    expected_speed = CAM_FREE_SPEED * expected_mult
    speed_lo = expected_speed * (1.0 - FC4_SPEED_REL_TOL)
    speed_hi = expected_speed * (1.0 + FC4_SPEED_REL_TOL)

    # Ventana cinemática: del primer cambio en (x_mm, z_mm) al último.
    change_indices: list[int] = []
    for i in range(1, len(free_samples)):
        p0 = free_samples[i - 1]["read"]["cam"]["pose"]
        p1 = free_samples[i]["read"]["cam"]["pose"]
        if p1[0] != p0[0] or p1[2] != p0[2]:
            change_indices.append(i)

    has_kinematic = False
    v_avg_mps: float | None = None
    v_median_mps: float | None = None
    measured_mult: float | None = None
    inferred_pow: int | None = None
    speed_unc_mps: float | None = None
    moving_ms = 0.0
    win_max_gap_ms = 0.0
    moving_samples_n = 0

    if change_indices:
        w_start = change_indices[0] - 1
        w_end = change_indices[-1]
        win = free_samples[w_start : w_end + 1]
        moving_samples_n = len(win)
        moving_ms = float(win[-1]["t_ms"]) - float(win[0]["t_ms"])
        steps: list[tuple[float, float, float]] = []
        for i in range(1, len(win)):
            dt_ms = float(win[i]["t_ms"]) - float(win[i - 1]["t_ms"])
            if dt_ms > win_max_gap_ms:
                win_max_gap_ms = dt_ms
            if dt_ms <= 0.0:
                continue
            dt_s = dt_ms / 1000.0
            p0 = win[i - 1]["read"]["cam"]["pose"]
            p1 = win[i]["read"]["cam"]["pose"]
            dh = math.hypot((p1[0] - p0[0]) / 1000.0, (p1[2] - p0[2]) / 1000.0)
            steps.append((dt_s, dh, dh / dt_s))
        if moving_samples_n >= FC4_MIN_MOVING_SAMPLES and moving_ms >= FC4_MIN_STEADY_MS and len(steps) >= 3:
            trimmed = steps[1:-1]
            interior = trimmed if sum(s[0] for s in trimmed) >= 0.1 else steps
            sum_dt = sum(s[0] for s in interior)
            sum_dh = sum(s[1] for s in interior)
            if sum_dt > 0.0:
                has_kinematic = True
                v_avg_mps = sum_dh / sum_dt
                v_median_mps = float(statistics.median([s[2] for s in interior]))
                measured_mult = v_avg_mps / CAM_FREE_SPEED
                inferred_pow = round(math.log2(measured_mult)) if measured_mult > 0.0 else None
                speed_unc_mps = 0.002 / sum_dt

    has_free_pow = len(free_pows) > 0
    settled_pow = free_pows[-1] if has_free_pow else None

    metrics: dict[str, Any] = {
        "expected_pow": expected_pow,
        "expected_mult": expected_mult,
        "expected_speed_mps": expected_speed,
        "speed_band_mps": [round(speed_lo, 5), round(speed_hi, 5)],
        "pulses_recorded": pulses,
        "settled_free_pow": settled_pow,
        "moving_samples_n": moving_samples_n,
        "moving_ms": round(moving_ms, 3),
        "min_steady_ms": FC4_MIN_STEADY_MS,
        "v_avg_mps": None if v_avg_mps is None else round(v_avg_mps, 5),
        "v_median_mps": None if v_median_mps is None else round(v_median_mps, 5),
        "measured_mult": None if measured_mult is None else round(measured_mult, 5),
        "inferred_pow": inferred_pow,
        "speed_quantization_uncertainty_mps": None if speed_unc_mps is None else round(speed_unc_mps, 5),
        "max_gap_ms": round(win_max_gap_ms, 3),
    }

    if not has_kinematic and not has_free_pow:
        return _criterion("INCONCLUSO", f"fc4_{phase_name}_sin_movimiento_repetir", metrics)

    if has_free_pow:
        pow_changed = len(set(free_pows)) > 1
        if not has_kinematic and pulses is None and not pow_changed and settled_pow != expected_pow:
            return _criterion("INCONCLUSO", f"fc4_{phase_name}_sin_cambio_ni_pulsaciones_repetir", metrics)
        if settled_pow != expected_pow:
            return _criterion("FALLA", f"fc4_{phase_name}_free_pow_incorrecto", metrics)

    if has_kinematic:
        assert v_avg_mps is not None
        if not (speed_lo - FLOAT_EPS <= v_avg_mps <= speed_hi + FLOAT_EPS):
            return _criterion("FALLA", f"fc4_{phase_name}_velocidad_fuera_de_cota", metrics)
        if win_max_gap_ms > FC_MAX_GAP_MS:
            return _criterion("INCONCLUSO", f"fc4_{phase_name}_hueco_muestreo_repetir", metrics)

    return _criterion("PASA", None, metrics)


def _eval_fc4(run_dir: Path) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "fc4.json")
    if data is None:
        return _criterion("INCONCLUSO", f"fc4:{err}")

    res_fast = _eval_fc4_phase(data.get("fast"), "fast", FC4_FAST_POW)
    res_slow = _eval_fc4_phase(data.get("slow"), "slow", FC4_SLOW_POW)
    return _combine_subverdicts({"fast": res_fast, "slow": res_slow})


# ---------------------------------------------------------------------------
# FC5: HUD/barra rápida ocultos en modo libre; «Salir» restaura en < 1 s
# ---------------------------------------------------------------------------


def _validate_fc5_sample(rec: dict[str, Any], label: str, idx: int) -> str | None:
    if not _valid_hud_snapshot(rec, require_t_ms=True):
        return f"{label}_hud_invalido:{idx}"
    cam_active = rec.get("cam_active")
    if not _is_int(cam_active) or cam_active not in (0, 1):
        return f"{label}_cam_active_invalido:{idx}"
    if not isinstance(rec.get("control_disabled"), bool):
        return f"{label}_control_disabled_invalido:{idx}"
    if "read" in rec and rec["read"] is not None:
        if not valid_cam_read(rec["read"]):
            return f"{label}_read_invalido:{idx}"
        if rec["read"]["cam"]["active"] != cam_active:
            return f"{label}_cam_active_inconsistente:{idx}"
    if "mode" in rec and rec["mode"] is not None:
        mode = rec["mode"]
        if mode not in ("", "free", "path"):
            return f"{label}_mode_invalido:{idx}"
        if (mode == "") != (cam_active == 0):
            return f"{label}_mode_inconsistente:{idx}"
        if "read" in rec and rec["read"] is not None and rec["read"]["cam"]["mode"] != mode:
            return f"{label}_mode_read_inconsistente:{idx}"
    if "menu_open" in rec and not isinstance(rec["menu_open"], bool):
        return f"{label}_menu_open_invalido:{idx}"
    if "mark_hint_visible" in rec and not isinstance(rec["mark_hint_visible"], bool):
        return f"{label}_mark_hint_invalido:{idx}"
    has_vp = "view_pos_m" in rec and rec["view_pos_m"] is not None
    has_pp = "player_pos_m" in rec and rec["player_pos_m"] is not None
    if has_vp != has_pp:
        return f"{label}_vista_incompleta:{idx}"
    if has_vp and (not _is_vec3(rec["view_pos_m"]) or not _is_vec3(rec["player_pos_m"])):
        return f"{label}_vista_invalida:{idx}"
    return None


def _is_free_mode_row(rec: dict[str, Any]) -> bool:
    if rec["cam_active"] != 1:
        return False
    if "read" in rec and rec["read"] is not None:
        return rec["read"]["cam"]["mode"] == "free"
    if "mode" in rec and rec["mode"] is not None:
        return rec["mode"] == "free"
    return True


def _eval_fc5_libre(step_obj: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    step_parsed, step_err = _validate_step(step_obj, "fc5_libre")
    if step_parsed is None:
        return _criterion("INCONCLUSO", step_err), []
    _instr, _t_ini, _t_fin, samples = step_parsed

    for idx, rec in enumerate(samples):
        s_err = _validate_fc5_sample(rec, "fc5_libre", idx)
        if s_err is not None:
            return _criterion("INCONCLUSO", s_err), []

    active_rows = [r for r in samples if _is_free_mode_row(r)]
    if not active_rows:
        return _criterion("INCONCLUSO", "fc5_sin_muestras_libres_repetir"), []

    # Comprobar FALLA en todas las muestras activas antes que la cobertura.
    for idx, rec in enumerate(active_rows):
        if rec["hud_visible"] is True:
            return (
                _criterion(
                    "FALLA",
                    "fc5_hud_visible_en_modo_libre",
                    {"active_idx": idx, "t_ms": rec["t_ms"]},
                ),
                active_rows,
            )
        if rec["quickbar_visible"] is True:
            return (
                _criterion(
                    "FALLA",
                    "fc5_quickbar_visible_en_modo_libre",
                    {"active_idx": idx, "t_ms": rec["t_ms"]},
                ),
                active_rows,
            )
        fmask = int(rec["hud_flags_mask"])
        if (fmask & HUD_REQUIRED_HIDE_MASK) != HUD_REQUIRED_HIDE_MASK:
            return (
                _criterion(
                    "FALLA",
                    "fc5_hud_flags_ocultacion_incompletos",
                    {
                        "active_idx": idx,
                        "t_ms": rec["t_ms"],
                        "hud_flags_mask": fmask,
                        "required_mask": HUD_REQUIRED_HIDE_MASK,
                    },
                ),
                active_rows,
            )
        amask = int(rec["aux_vis_mask"])
        if amask != 0:
            return (
                _criterion(
                    "FALLA",
                    "fc5_aux_widgets_visibles_en_modo_libre",
                    {"active_idx": idx, "t_ms": rec["t_ms"], "aux_vis_mask": amask},
                ),
                active_rows,
            )

    if not any(r["control_disabled"] is True for r in active_rows):
        return _criterion("FALLA", "fc5_control_no_cortado_en_modo_libre"), active_rows

    span_ms = float(active_rows[-1]["t_ms"]) - float(active_rows[0]["t_ms"])
    max_gap_ms = max(
        (float(active_rows[i]["t_ms"]) - float(active_rows[i - 1]["t_ms"]) for i in range(1, len(active_rows))),
        default=0.0,
    )
    hint_seen = any(r.get("mark_hint_visible") is True for r in active_rows)
    metrics = {
        "active_samples_n": len(active_rows),
        "span_ms": round(span_ms, 3),
        "max_gap_ms": round(max_gap_ms, 3),
        "min_samples": FC5_MIN_FREE_SAMPLES,
        "min_span_ms": FC5_MIN_FREE_SPAN_MS,
        "mark_hint_seen": hint_seen,
    }
    if len(active_rows) < FC5_MIN_FREE_SAMPLES:
        return _criterion("INCONCLUSO", "fc5_libre_muestras_insuficientes_repetir", metrics), active_rows
    if span_ms < FC5_MIN_FREE_SPAN_MS:
        return _criterion("INCONCLUSO", "fc5_libre_ventana_insuficiente_repetir", metrics), active_rows
    if max_gap_ms > FC_MAX_GAP_MS:
        return _criterion("INCONCLUSO", "fc5_libre_hueco_muestreo_repetir", metrics), active_rows

    return _criterion("PASA", None, metrics), active_rows


def _eval_fc5_salir(
    step_obj: Any,
    pre_free_hud: dict[str, Any],
    libre_active_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    step_parsed, step_err = _validate_step(step_obj, "fc5_salir")
    if step_parsed is None:
        return _criterion("INCONCLUSO", step_err)
    _instr, t_ini, t_fin, samples = step_parsed

    for idx, rec in enumerate(samples):
        s_err = _validate_fc5_sample(rec, "fc5_salir", idx)
        if s_err is not None:
            return _criterion("INCONCLUSO", s_err)

    t_exit_key = step_obj.get("t_exit_key_ms")
    if t_exit_key is not None:
        if not _is_finite(t_exit_key):
            return _criterion("INCONCLUSO", "fc5_t_exit_key_invalido")
        t_exit_key_f = float(t_exit_key)
        if t_exit_key_f < t_ini - CLOCK_JITTER_MS or t_exit_key_f > t_fin + CLOCK_JITTER_MS:
            return _criterion("INCONCLUSO", "fc5_t_exit_key_fuera_de_intervalo")
    else:
        t_exit_key_f = None

    first_inactive_idx = next((i for i, r in enumerate(samples) if r["cam_active"] == 0), None)
    if first_inactive_idx is None:
        if t_exit_key_f is not None:
            obs_after_key = float(samples[-1]["t_ms"]) - t_exit_key_f
            m = {
                "t_exit_key_ms": round(t_exit_key_f, 3),
                "obs_after_key_ms": round(obs_after_key, 3),
                "max_ms": FC5_RESTORE_MAX_MS,
            }
            if obs_after_key >= FC5_RESTORE_MAX_MS:
                return _criterion("FALLA", "fc5_salir_no_desactivo_camara", m)
            return _criterion("INCONCLUSO", "fc5_ventana_tras_tecla_insuficiente_repetir", m)
        return _criterion("INCONCLUSO", "fc5_sin_salida_detectada_repetir")

    if first_inactive_idx > 0:
        t_prev = float(samples[first_inactive_idx - 1]["t_ms"])
    elif (
        libre_active_rows
        and float(samples[0]["t_ms"]) >= float(libre_active_rows[-1]["t_ms"])
        and (float(samples[0]["t_ms"]) - float(libre_active_rows[-1]["t_ms"])) <= FC_MAX_GAP_MS
    ):
        t_prev = float(libre_active_rows[-1]["t_ms"])
    else:
        return _criterion("INCONCLUSO", "fc5_sin_transicion_activo_a_inactivo_repetir")

    t_end = float(samples[first_inactive_idx]["t_ms"])
    post_rows = samples[first_inactive_idx:]

    if any(r["cam_active"] == 1 for r in post_rows):
        return _criterion("FALLA", "fc5_camara_reactivada_tras_salir")

    if t_exit_key_f is not None and t_end < t_exit_key_f - CLOCK_JITTER_MS:
        return _criterion(
            "INCONCLUSO",
            "fc5_t_exit_key_posterior_a_salida",
            {"t_exit_key_ms": round(t_exit_key_f, 3), "t_end_ms": round(t_end, 3)},
        )

    if t_exit_key_f is not None:
        t_ref_lo = t_exit_key_f
        t_ref_hi = t_exit_key_f
        latency_origin = "exit_key_timestamp"
        excludes_os_input_delay = False
        transition_unc_ms = 0.0
    else:
        t_ref_lo = t_prev
        t_ref_hi = t_end
        latency_origin = "deactivation_transition"
        excludes_os_input_delay = True
        transition_unc_ms = t_end - t_prev

    if all(r.get("menu_open") is True for r in post_rows):
        return _criterion(
            "INCONCLUSO",
            "fc5_menu_abierto_en_salida_repetir",
            {"post_samples_n": len(post_rows)},
        )

    if any(r.get("mark_hint_visible") is True for r in post_rows):
        return _criterion("FALLA", "fc5_aviso_marca_sigue_visible_tras_salir")

    has_view_first = "view_pos_m" in post_rows[0] and post_rows[0]["view_pos_m"] is not None
    if any(("view_pos_m" in r and r["view_pos_m"] is not None) != has_view_first for r in post_rows):
        return _criterion("INCONCLUSO", "fc5_salir_vista_inconsistente")

    pre_state = _hud_state_tuple(pre_free_hud)
    obs_after_ref_ms = float(post_rows[-1]["t_ms"]) - t_ref_hi
    base_metrics: dict[str, Any] = {
        "post_samples_n": len(post_rows),
        "t_prev_active_ms": round(t_prev, 3),
        "t_first_inactive_ms": round(t_end, 3),
        "t_exit_key_ms": None if t_exit_key_f is None else round(t_exit_key_f, 3),
        "latency_origin": latency_origin,
        "excludes_os_input_delay": excludes_os_input_delay,
        "transition_uncertainty_ms": round(transition_unc_ms, 3),
        "obs_after_ref_ms": round(obs_after_ref_ms, 3),
        "max_ms": FC5_RESTORE_MAX_MS,
    }

    # 1. Control del jugador devuelto en < 1 s y estable.
    ctrl_ok_idx = next((i for i, r in enumerate(post_rows) if r["control_disabled"] is False), None)
    if ctrl_ok_idx is None:
        if any(r.get("menu_open") is True for r in post_rows):
            return _criterion("INCONCLUSO", "fc5_menu_abierto_en_salida_repetir", base_metrics)
        if obs_after_ref_ms >= FC5_RESTORE_MAX_MS:
            return _criterion("FALLA", "fc5_control_no_devuelto", base_metrics)
        return _criterion("INCONCLUSO", "fc5_ventana_post_salida_insuficiente_repetir", base_metrics)

    t_ctrl = float(post_rows[ctrl_ok_idx]["t_ms"])
    ctrl_lat_min = t_ctrl - t_ref_hi
    ctrl_lat_max = t_ctrl - t_ref_lo
    ctrl_metrics = {
        **base_metrics,
        "control_latency_min_ms": round(ctrl_lat_min, 3),
        "control_latency_max_ms": round(ctrl_lat_max, 3),
    }
    if ctrl_lat_min >= FC5_RESTORE_MAX_MS:
        if any(r.get("menu_open") is True for r in post_rows[:ctrl_ok_idx]):
            return _criterion("INCONCLUSO", "fc5_menu_abierto_en_salida_repetir", ctrl_metrics)
        return _criterion("FALLA", "fc5_control_devuelto_tarde", ctrl_metrics)
    if any(r["control_disabled"] is True for r in post_rows[ctrl_ok_idx + 1 :]):
        return _criterion("FALLA", "fc5_control_vuelve_a_cortarse", ctrl_metrics)

    # 2. HUD y barra rápida exactos al estado previo en < 1 s y estables.
    both_ok_idx = next(
        (
            i
            for i, r in enumerate(post_rows)
            if r["control_disabled"] is False and _hud_state_tuple(r) == pre_state
        ),
        None,
    )
    if both_ok_idx is None:
        last_state = _hud_state_tuple(post_rows[-1])
        return _criterion(
            "FALLA",
            "fc5_hud_no_restaurado",
            {
                **ctrl_metrics,
                "pre_free_hud": dict(zip(_HUD_STATE_KEYS, pre_state)),
                "post_exit_hud": dict(zip(_HUD_STATE_KEYS, last_state)),
            },
        )

    t_both = float(post_rows[both_ok_idx]["t_ms"])
    both_lat_min = t_both - t_ref_hi
    both_lat_max = t_both - t_ref_lo
    rel_metrics: dict[str, Any] = {
        **ctrl_metrics,
        "hud_latency_min_ms": round(both_lat_min, 3),
        "hud_latency_max_ms": round(both_lat_max, 3),
    }
    if both_lat_min >= FC5_RESTORE_MAX_MS:
        return _criterion("FALLA", "fc5_hud_restaurado_tarde", rel_metrics)
    bad_hud_later = next((r for r in post_rows[both_ok_idx + 1 :] if _hud_state_tuple(r) != pre_state), None)
    if bad_hud_later is not None:
        return _criterion(
            "FALLA",
            "fc5_hud_no_restaurado",
            {
                **rel_metrics,
                "pre_free_hud": dict(zip(_HUD_STATE_KEYS, pre_state)),
                "post_exit_hud": dict(zip(_HUD_STATE_KEYS, _hud_state_tuple(bad_hud_later))),
            },
        )

    t_all_ok = t_both

    # 3. Retorno de la vista del motor al jugador si view_pos_m/player_pos_m vienen presentes.
    if has_view_first:
        view_ok_idx = next(
            (
                i
                for i, r in enumerate(post_rows)
                if _dist3(r["view_pos_m"], r["player_pos_m"]) <= VIEW_PLAYER_MAX_DIST_M
            ),
            None,
        )
        if view_ok_idx is None:
            last_dist = _dist3(post_rows[-1]["view_pos_m"], post_rows[-1]["player_pos_m"])
            vm = {**rel_metrics, "measured_dist_m": round(last_dist, 3), "max_player_dist_m": VIEW_PLAYER_MAX_DIST_M}
            if obs_after_ref_ms >= FC5_RESTORE_MAX_MS:
                return _criterion("FALLA", "fc5_vista_no_vuelve_al_jugador", vm)
            return _criterion("INCONCLUSO", "fc5_ventana_post_salida_insuficiente_repetir", vm)

        t_view = float(post_rows[view_ok_idx]["t_ms"])
        view_lat_min = t_view - t_ref_hi
        view_lat_max = t_view - t_ref_lo
        rel_metrics["view_latency_min_ms"] = round(view_lat_min, 3)
        rel_metrics["view_latency_max_ms"] = round(view_lat_max, 3)
        rel_metrics["max_player_dist_m"] = VIEW_PLAYER_MAX_DIST_M
        if view_lat_min >= FC5_RESTORE_MAX_MS:
            return _criterion("FALLA", "fc5_vista_vuelve_tarde", rel_metrics)
        drift_row = next(
            (
                r
                for r in post_rows[view_ok_idx + 1 :]
                if _dist3(r["view_pos_m"], r["player_pos_m"]) > VIEW_PLAYER_MAX_DIST_M
            ),
            None,
        )
        if drift_row is not None:
            drift_dist = _dist3(drift_row["view_pos_m"], drift_row["player_pos_m"])
            return _criterion(
                "FALLA",
                "fc5_vista_se_vuelve_a_alejar",
                {**rel_metrics, "measured_dist_m": round(drift_dist, 3)},
            )
        if t_view > t_all_ok:
            t_all_ok = t_view

    all_lat_min = t_all_ok - t_ref_hi
    all_lat_max = t_all_ok - t_ref_lo
    rel_metrics["restore_latency_min_ms"] = round(all_lat_min, 3)
    rel_metrics["restore_latency_max_ms"] = round(all_lat_max, 3)

    if all_lat_max >= FC5_RESTORE_MAX_MS:
        return _criterion("INCONCLUSO", "fc5_incertidumbre_supera_plazo", rel_metrics)

    return _criterion(
        "PASA",
        None,
        {**rel_metrics, "hud_restored": dict(zip(_HUD_STATE_KEYS, pre_state))},
    )


def _eval_fc5(run_dir: Path) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "fc5.json")
    if data is None:
        return _criterion("INCONCLUSO", f"fc5:{err}")

    pre_free_hud = data.get("pre_free_hud")
    if not _valid_hud_snapshot(pre_free_hud, require_t_ms=True):
        return _criterion("INCONCLUSO", "fc5_pre_free_hud_invalido")

    res_libre, libre_active_rows = _eval_fc5_libre(data.get("paso_libre"))
    res_salir = _eval_fc5_salir(data.get("paso_salir"), pre_free_hud, libre_active_rows)
    return _combine_subverdicts({"libre": res_libre, "salir": res_salir})


# ---------------------------------------------------------------------------
# Negativo: camera.free con un camino sonando da rejected/busy sin efecto
# ---------------------------------------------------------------------------


def _eval_neg_busy(run_dir: Path) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "neg_busy.json")
    if data is None:
        return _criterion("INCONCLUSO", f"neg_busy:{err}")

    before = data.get("before_read")
    attempt = data.get("attempt_op")
    after = data.get("after_read")

    if not _valid_read_envelope(before) or not _valid_read_envelope(after):
        return _criterion("INCONCLUSO", "neg_busy_lecturas_invalidas")
    if not _valid_op_envelope(attempt, "camera.free"):
        return _criterion("INCONCLUSO", "neg_busy_attempt_invalido")
    if "args" in attempt and attempt["args"] is not None:
        if attempt["args"] != {"f2": 1}:
            return _criterion("INCONCLUSO", "neg_busy_attempt_args_invalidos")

    t_bef = float(before["t_ms"])
    t_req = float(attempt["t_req_ms"])
    t_done = float(attempt["t_done_ms"])
    t_aft = float(after["t_ms"])
    if not (t_bef <= t_req <= t_done <= t_aft):
        return _criterion("INCONCLUSO", "neg_busy_orden_tiempos_invalido")

    if before["status"] != "done" or not valid_cam_read(before.get("read")):
        return _criterion("INCONCLUSO", "neg_busy_before_read_invalido")
    before_cam = before["read"]["cam"]
    if before_cam["active"] != 1 or before_cam["playing"] != 1 or before_cam["mode"] != "path":
        return _criterion(
            "INCONCLUSO",
            "precondicion_no_playing",
            {"before_cam": before_cam},
        )

    if attempt["status"] != "rejected" or attempt.get("reason") != "busy":
        return _criterion(
            "FALLA",
            "rechazo_busy_incorrecto",
            {"status": attempt["status"], "reason": attempt.get("reason")},
        )
    if attempt.get("read") != {}:
        return _criterion("FALLA", "read_no_vacio_en_rechazo", {"read": attempt.get("read")})

    if after["status"] != "done":
        return _criterion(
            "FALLA",
            f"after_read_fallo:{after['status']}",
            {"status": after["status"], "reason": after.get("reason")},
        )
    if not valid_cam_read(after.get("read")):
        return _criterion("INCONCLUSO", "neg_busy_after_read_invalido")
    after_cam = after["read"]["cam"]

    if after_cam["active"] != 1:
        return _criterion("FALLA", "camara_desactivada_tras_busy", {"after_cam": after_cam})
    if after_cam["mode"] != "path":
        return _criterion(
            "FALLA",
            "modo_cambiado_tras_busy",
            {"before_mode": before_cam["mode"], "after_mode": after_cam["mode"]},
        )
    if after_cam["cam_id"] != before_cam["cam_id"]:
        return _criterion(
            "FALLA",
            "cam_id_cambiado_tras_busy",
            {"before_cam_id": before_cam["cam_id"], "after_cam_id": after_cam["cam_id"]},
        )
    if after_cam["dur_ms"] != before_cam["dur_ms"]:
        return _criterion(
            "FALLA",
            "dur_ms_cambiado_tras_busy",
            {"before_dur_ms": before_cam["dur_ms"], "after_dur_ms": after_cam["dur_ms"]},
        )
    if after_cam["t_ms"] < before_cam["t_ms"]:
        return _criterion(
            "FALLA",
            "camino_reiniciado_tras_busy",
            {"before_t_ms": before_cam["t_ms"], "after_t_ms": after_cam["t_ms"]},
        )
    if after_cam["mark_seq"] != before_cam["mark_seq"] or after_cam["marks"] != before_cam["marks"]:
        return _criterion(
            "FALLA",
            "marcas_alteradas_tras_busy",
            {"before_mark_seq": before_cam["mark_seq"], "after_mark_seq": after_cam["mark_seq"]},
        )
    if after_cam["playing"] != 1:
        if after_cam["t_ms"] < after_cam["dur_ms"]:
            return _criterion(
                "FALLA",
                "camino_detenido_prematuramente_tras_busy",
                {"after_cam": after_cam},
            )
        return _criterion(
            "INCONCLUSO",
            "camino_termino_durante_prueba_busy",
            {"before_t_ms": before_cam["t_ms"], "after_t_ms": after_cam["t_ms"]},
        )

    return _criterion(
        "PASA",
        None,
        {
            "playing_cam_id": before_cam["cam_id"],
            "before_t_ms": before_cam["t_ms"],
            "after_t_ms": after_cam["t_ms"],
        },
    )


# ---------------------------------------------------------------------------
# Puntos de entrada públicos
# ---------------------------------------------------------------------------


_EVALUATORS = {
    "fc1": _eval_fc1,
    "fc2": _eval_fc2,
    "fc3": _eval_fc3,
    "fc4": _eval_fc4,
    "fc5": _eval_fc5,
    "neg_busy": _eval_neg_busy,
}


def evaluate_criterion(run_dir: str | Path, criterion_id: str) -> dict[str, Any]:
    """Evalúa un único criterio de forma aislada (permite repetir un solo paso)."""
    if criterion_id not in _EVALUATORS:
        raise ValueError(f"Criterio desconocido: {criterion_id}")
    root = Path(run_dir)
    manifest, manifest_err = _validate_manifest(root)
    if manifest is None:
        return _criterion("INCONCLUSO", manifest_err)
    return _EVALUATORS[criterion_id](root)


def evaluate(run_dir: str | Path) -> dict[str, Any]:
    """Evalúa la carpeta de evidencia FC1-FC5 y devuelve el veredicto estructurado."""
    root = Path(run_dir)
    manifest, manifest_err = _validate_manifest(root)
    if manifest is None:
        criteria = {cid: _criterion("INCONCLUSO", manifest_err) for cid in CRITERIA_ORDER}
        return {
            "schema": SCHEMA_VERDICT,
            "verdict": "INCONCLUSO",
            "exit_code": EXIT_CODES["INCONCLUSO"],
            "criteria": criteria,
        }

    criteria = {cid: _EVALUATORS[cid](root) for cid in CRITERIA_ORDER}
    global_verdict = _aggregate_verdict([criteria[cid]["verdict"] for cid in CRITERIA_ORDER])
    return {
        "schema": SCHEMA_VERDICT,
        "verdict": global_verdict,
        "exit_code": EXIT_CODES[global_verdict],
        "criteria": criteria,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluador puro de evidencia cámara libre FC1-FC5.")
    parser.add_argument("run_dir", help="Carpeta de evidencia de la corrida FC.")
    parser.add_argument("--only", choices=CRITERIA_ORDER, help="Evalúa únicamente un criterio.")
    parser.add_argument("--out", help="Ruta opcional donde escribir el JSON de salida.")
    args = parser.parse_args(argv)
    if args.only:
        res = evaluate_criterion(args.run_dir, args.only)
        result: dict[str, Any] = {
            "schema": SCHEMA_VERDICT,
            "verdict": res["verdict"],
            "exit_code": EXIT_CODES[res["verdict"]],
            "criteria": {args.only: res},
        }
    else:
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
