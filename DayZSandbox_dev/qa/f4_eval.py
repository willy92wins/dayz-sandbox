"""Oráculo puro de la partida F4 §7 y §10 (cámara del cliente).

Evalúa la evidencia en disco conforme al contrato `qa/F4_EVIDENCIA.md` y §7/§10 de
`plans/2026-11-28-m1-f4-camara-1-brief.md` (commit `d0b5277`, ronda 4):
  cam02_path, cam02_end, cam02_release, cam01_pose, hud_hidden, stop_restore,
  view_restore, neg_busy, neg_bad_args.

Solo biblioteca estándar (más `app.backend.camera_live.valid_cam_read`, también stdlib).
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

DEV_ROOT = Path(__file__).resolve().parent.parent
if str(DEV_ROOT) not in sys.path:
    sys.path.insert(0, str(DEV_ROOT))

from app.backend.camera_live import valid_cam_read  # noqa: E402

# ---------------------------------------------------------------------------
# Constantes normativas con procedencia explícita
# ---------------------------------------------------------------------------

# [ASSUMPTION] Esquemas propios de evidencia y veredicto F4 (patrón qa/f3_eval.py:44-45).
SCHEMA_MANIFEST = "dsbx-f4-evidence/1"
SCHEMA_VERDICT = "dsbx-f4-verdict/1"

# Orden normativo de los 9 criterios de §7, §10 y R3 (brief:164,188; F4_EVIDENCIA.md §6.1).
CRITERIA_ORDER = (
    "cam02_path",
    "cam02_end",
    "cam02_release",
    "cam01_pose",
    "hud_hidden",
    "stop_restore",
    "view_restore",
    "neg_busy",
    "neg_bad_args",
)

# Códigos de salida de la suite QA (qa/gate_core.py:79-88, qa/f3_eval.py:51).
EXIT_CODES = {"PASA": 0, "FALLA": 1, "INCONCLUSO": 2}

# Build obligatoria para F4 §7 (plans/2026-11-28-m1-f4-camara-1-brief.md:164 «Compilar en DayZDiag»;
# valores de wire en DayZSandbox/scripts/3_Game/DSBX_Wire.c:160 y app/backend/bridge.py:463).
REQUIRED_BUILD = "diag"

# Identificador de mod base en -mod= (qa/f3_eval.py:57).
CORE_MOD_TOKEN = "dayzsandbox"

# Tope de claves de cámara (DSBX_Const.c:52, app/backend/camera_live.py:10, brief §2 D5:23).
CAM_MAX_KEYS = 32

# Umbral de slerp -> lerp lineal (DSBX_CamClient.c:352, brief §4.2:80).
CAM_SLERP_LINEAR_DOT = 0.9995

# Claves normativas de cam-01 (fixtures/escena-basica-cine.json:85-91).
CAM01_ID = "cam-01"
CAM01_KEYS: tuple[dict[str, float], ...] = (
    {"t": 0.0, "x": 6110.0, "y": 12.0, "z": 7580.0, "yaw": 48.0, "pitch": -9.0, "fov": 52.0, "focus": 70.0},
)
# Args de cable esperados para cam-01 (app/backend/camera_live.py:92-103).
CAM01_WIRE_ARGS: dict[str, Any] = {
    "f2": 1,
    "cam_id": "cam-01",
    "c_t_ms": [0],
    "c_x_mm": [6110000],
    "c_y_mm": [12000],
    "c_z_mm": [7580000],
    "c_yaw_mdeg": [48000],
    "c_pitch_mdeg": [-9000],
    "c_fov_mdeg": [52000],
    "c_focus_mm": [70000],
}

# Claves normativas de cam-02 (fixtures/escena-basica-cine.json:92-100).
CAM02_ID = "cam-02"
CAM02_KEYS: tuple[dict[str, float], ...] = (
    {"t": 0.0, "x": 6154.0, "y": 2.1, "z": 7610.0, "yaw": 28.0, "pitch": -2.0, "fov": 42.0, "focus": 24.0},
    {"t": 3.0, "x": 6168.0, "y": 2.4, "z": 7614.0, "yaw": 8.0, "pitch": -3.0, "fov": 36.0, "focus": 16.0},
    {"t": 6.0, "x": 6182.0, "y": 1.9, "z": 7620.0, "yaw": -12.0, "pitch": -1.0, "fov": 30.0, "focus": 12.0},
)
# Args de cable esperados para cam-02 (plans/2026-11-28-m1-f4-camara-1-brief.md §3.1:30-38).
CAM02_WIRE_ARGS: dict[str, Any] = {
    "f2": 1,
    "cam_id": "cam-02",
    "c_t_ms": [0, 3000, 6000],
    "c_x_mm": [6154000, 6168000, 6182000],
    "c_y_mm": [2100, 2400, 1900],
    "c_z_mm": [7610000, 7614000, 7620000],
    "c_yaw_mdeg": [28000, 8000, 348000],
    "c_pitch_mdeg": [-2000, -3000, -1000],
    "c_fov_mdeg": [42000, 36000, 30000],
    "c_focus_mm": [24000, 16000, 12000],
}
CAM02_DUR_MS = 6000

# Cotas de cam02_path y cam02_end (plans/2026-11-28-m1-f4-camara-1-brief.md §7:164):
# - CAM02_POS_TOL_M: «< 0,5 m» (estricto).
# - CAM02_ANG_TOL_DEG: «< 0,5°» (estricto; aplicado a dirección 3D y a FOV).
# - CAM02_END_MIN_MS / CAM02_END_MAX_MS: «fin entre 6,0 y 6,3 s» (cerrado [6000, 6300] ms).
# - CAM02_MIN_SAMPLES / CAM02_MAX_GAP_MS: [ASSUMPTION] suficiencia de muestreo para 6 s a ~5 m/s:
#   al menos 30 muestras (media >= 5 Hz) y ningún hueco > 250 ms (permite bajones de FPS en Diag
#   o sondeo rápido, pero impide aprobar trazas ralas o con lagunas grandes).
# - CAM02_FIRST_FRAME_MAX_CAM_T_MS / CAM02_FIRST_FRAME_VIEW_MATCH_MAX_MS (ronda 4, 2026-12-02):
#   el motor aplica la cámara activa en el frame siguiente a la activación, por lo que la primera
#   muestra activa puede leer todavía la vista del jugador en GetCurrentCameraPosition(). Solo se
#   admite esa primera muestra si cam_t <= 100 ms, su posición está a < VIEW_PLAYER_MAX_DIST_M de
#   player_pos_m en la lectura más cercana de view_samples.jsonl (a <= 250 ms) y la segunda muestra
#   activa ya cumple las cotas.
CAM02_POS_TOL_M = 0.5
CAM02_ANG_TOL_DEG = 0.5
CAM02_END_MIN_MS = 6000.0
CAM02_END_MAX_MS = 6300.0
CAM02_MIN_SAMPLES = 30
CAM02_MAX_GAP_MS = 250.0
CAM02_FIRST_FRAME_MAX_CAM_T_MS = 100
CAM02_FIRST_FRAME_VIEW_MATCH_MAX_MS = 250.0

# Cotas de cam01_pose (plans/2026-11-28-m1-f4-camara-1-brief.md §7:164):
# - CAM01_POS_TOL_M: «< 0,05 m» (estricto, con D1 aplicada).
# - CAM01_ANG_TOL_DEG: «< 0,5°» (estricto; dirección 3D y FOV).
CAM01_POS_TOL_M = 0.05
CAM01_ANG_TOL_DEG = 0.5

# Cotas de hud_hidden (DSBX_CamClient.c:34-41,456-570,608-615; brief §7:164):
# - HUD_REQUIRED_HIDE_MASK: HUD_DISABLE(1) | HUD_HIDE(2) | QUICKBAR_DISABLE(128) | QUICKBAR_HIDE(256) = 387.
# - HUD_FLAGS_MAX_MASK: 12 bits (0..4095) en ReadHudFlagsMask (DSBX_CamClient.c:468-517).
# - HUD_AUX_MAX_MASK: 7 bits (0..127) en ReadAuxVisMask (DSBX_CamClient.c:34-41,558-569).
# - HUD_MIN_SAMPLES / HUD_MAX_GAP_MS / HUD_MIN_CAM02_SPAN_MS: [ASSUMPTION] cobertura mínima
#   coherente con cam02_path (≥ 30 muestras activas, ventana cam-02 ≥ 5,5 s, huecos ≤ 250 ms).
HUD_REQUIRED_HIDE_MASK = 1 | 2 | 128 | 256
HUD_FLAGS_MAX_MASK = (1 << 12) - 1
HUD_AUX_MAX_MASK = (1 << 7) - 1
HUD_MIN_SAMPLES = 30
HUD_MAX_GAP_MS = 250.0
HUD_MIN_CAM02_SPAN_MS = 5500.0

# Cota de cam02_release (brief §7:164 y §10:188, commit d0b5277: tras acabar cam-02 la cámara
# se suelta sola y devuelve control, HUD y barra rápida en < 1 s).
CAM02_RELEASE_MAX_MS = 1000.0

# Cota de stop_restore (plans/2026-11-28-m1-f4-camara-1-brief.md §7:164 «en < 1 s»).
STOP_RESTORE_MAX_MS = 1000.0

# Cotas de view_restore (ronda 3, 2026-12-02: tras suelta de cam-02 y tras stop la vista del
# motor debe volver al jugador en < 1 s y mantenerse hasta el siguiente play; DSBX_CamClient.c:312-336,
# DSBX_QA_F4_Probe.c:107-154):
# - VIEW_PLAYER_MAX_DIST_M (5,0 m): [ASSUMPTION] distancia euclídea 3D máxima entre
#   GetCurrentCameraPosition() y GetPlayer().GetPosition() (pies del jugador) para considerar que
#   la vista pertenece al jugador. Cubre 1.ª persona (~0,35 m tumbado a ~1,75 m de pie; ~1,7 m
#   medidos en la partida real del 2026-12-02) y 3.ª persona (DayZPlayerCamera3rdPerson*: ~1,5-3,5 m
#   desde los pies, hasta ~4,0 m en carrera/salto/terreno inclinado, con margen hasta 5,0 m) sin
#   enmascarar una cámara de escena enganchada.
# - VIEW_ACTIVE_MIN_DIST_M (10,0 m): [ASSUMPTION] distancia mínima al jugador durante cámara activa
#   para antitautología (2x VIEW_PLAYER_MAX_DIST_M; incluso justo bajo cam-01 a +12 m se cumple).
# - VIEW_ACTIVE_CAM_POS_TOL_M (1,0 m): [ASSUMPTION] tolerancia máxima entre view_pos_m y la pose de
#   la cámara activa para confirmar que la vista se colocó en la cámara (absorbe ~100 ms de desfase
#   temporal a ~5 m/s en cam-02 más CAM02_POS_TOL_M = 0,5 m).
# - VIEW_RESTORE_MAX_MS (1000,0 ms): mismo plazo < 1 s que CAM02_RELEASE_MAX_MS y STOP_RESTORE_MAX_MS.
VIEW_PLAYER_MAX_DIST_M = 5.0
VIEW_ACTIVE_MIN_DIST_M = 10.0
VIEW_ACTIVE_CAM_POS_TOL_M = 1.0
VIEW_RESTORE_MAX_MS = 1000.0

# Rangos de cordura para surface_y.json [ASSUMPTION] y tolerancia de anclaje de reloj.
SURFACE_Y_MIN_M = -1000.0
SURFACE_Y_MAX_M = 10000.0
SURFACE_COORD_TOL_M = 1e-3
CLOCK_JITTER_MS = 50.0

# Estado inactivo canónico de cámara (brief §3.3:62, `valid_cam_read`). Los cuatro últimos campos los añadió la parte 2
# de F4 (PR #44). Las marcas de la cámara libre (`mark_seq`, `marks`) se conservan con la cámara parada, así que no
# cuentan para decidir si está inactiva: `_cam_idle`.
ZERO_CAM: dict[str, Any] = {
    "active": 0,
    "playing": 0,
    "cam_id": "",
    "t_ms": 0,
    "dur_ms": 0,
    "pose": [0, 0, 0, 0, 0, 0],
    "mode": "",
    "ground_mm": 0,
    "mark_seq": 0,
    "marks": [],
}
_IDLE_KEYS = ("active", "playing", "cam_id", "t_ms", "dur_ms", "pose", "mode", "ground_mm")

VALID_SAMPLE_SOURCES = frozenset({"client_frame_log", "client_hud_log", "camera_read"})
_PLAY_ARRAYS = (
    "c_t_ms",
    "c_x_mm",
    "c_y_mm",
    "c_z_mm",
    "c_yaw_mdeg",
    "c_pitch_mdeg",
    "c_fov_mdeg",
    "c_focus_mm",
)
_HUD_STATE_KEYS = ("hud_visible", "quickbar_visible", "hud_flags_mask", "aux_vis_mask")

_HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


# ---------------------------------------------------------------------------
# Matemática analítica de §4.2 (Catmull-Rom, slerp, FOV lerp, D1)
# ---------------------------------------------------------------------------


def ypr_to_quat(yaw_deg: float, pitch_deg: float) -> tuple[float, float, float, float]:
    """Cuaternión unitario (x, y, z, w) equivalente a Math3D.YawPitchRollMatrix(yaw, pitch, 0).

    Sistema de DayZ (+X derecha/este, +Y arriba, +Z adelante/norte; roll=0 en M1, brief §4.2:85):
    forward = (sin(yaw)*cos(pitch), sin(pitch), cos(yaw)*cos(pitch)), consistente con
    DSBX_CamClient.ReadJson (Atan2(dir[0], dir[2]) y Asin(dir[1]), DSBX_CamClient.c:218-241).
    R(yaw, pitch) = R_y(yaw) * R_x(-pitch) => q = q_y(yaw) * q_x(-pitch).
    """
    hy = math.radians(yaw_deg) * 0.5
    hp = math.radians(pitch_deg) * 0.5
    sy, cy = math.sin(hy), math.cos(hy)
    sp, cp = math.sin(hp), math.cos(hp)
    qx = -cy * sp
    qy = sy * cp
    qz = sy * sp
    qw = cy * cp
    norm = math.sqrt(qx * qx + qy * qy + qz * qz + qw * qw)
    if norm <= 1e-12:
        return (0.0, 0.0, 0.0, 1.0)
    return (qx / norm, qy / norm, qz / norm, qw / norm)


def slerp_quat(
    qa: tuple[float, float, float, float],
    qb: tuple[float, float, float, float],
    u: float,
) -> tuple[float, float, float, float]:
    """Interpolación esférica por arco corto (DSBX_CamClient.c:313-386, brief §4.2:80,85)."""
    na = math.sqrt(sum(c * c for c in qa))
    ax, ay, az, aw = (c / na for c in qa) if na > 1e-6 else (0.0, 0.0, 0.0, 1.0)
    nb = math.sqrt(sum(c * c for c in qb))
    bx, by, bz, bw = (c / nb for c in qb) if nb > 1e-6 else (0.0, 0.0, 0.0, 1.0)

    dot = ax * bx + ay * by + az * bz + aw * bw
    if dot < 0.0:
        bx, by, bz, bw = -bx, -by, -bz, -bw
        dot = -dot

    if dot > CAM_SLERP_LINEAR_DOT:
        ox = ax + u * (bx - ax)
        oy = ay + u * (by - ay)
        oz = az + u * (bz - az)
        ow = aw + u * (bw - aw)
    else:
        dc = max(-1.0, min(1.0, dot))
        omega = math.acos(dc)
        sin_o = math.sin(omega)
        if abs(sin_o) <= 1e-12:
            ox, oy, oz, ow = ax, ay, az, aw
        else:
            w0 = math.sin((1.0 - u) * omega) / sin_o
            w1 = math.sin(u * omega) / sin_o
            ox = w0 * ax + w1 * bx
            oy = w0 * ay + w1 * by
            oz = w0 * az + w1 * bz
            ow = w0 * aw + w1 * bw

    no = math.sqrt(ox * ox + oy * oy + oz * oz + ow * ow)
    if no <= 1e-6:
        return (0.0, 0.0, 0.0, 1.0)
    return (ox / no, oy / no, oz / no, ow / no)


def quat_to_forward(q: tuple[float, float, float, float]) -> tuple[float, float, float]:
    """Vector adelante (+Z rotado por q) correspondiente a GetCurrentCameraDirection()."""
    qx, qy, qz, qw = q
    fx = 2.0 * (qx * qz + qw * qy)
    fy = 2.0 * (qy * qz - qw * qx)
    fz = 1.0 - 2.0 * (qx * qx + qy * qy)
    norm = math.sqrt(fx * fx + fy * fy + fz * fz)
    if norm <= 1e-12:
        return (0.0, 0.0, 1.0)
    return (fx / norm, fy / norm, fz / norm)


def yaw_pitch_to_forward(yaw_deg: float, pitch_deg: float) -> tuple[float, float, float]:
    """Dirección unitaria de cámara desde (yaw_deg, pitch_deg) (DSBX_CamClient.c:218-241)."""
    yr = math.radians(yaw_deg)
    pr = math.radians(pitch_deg)
    cp = math.cos(pr)
    return (cp * math.sin(yr), math.sin(pr), cp * math.cos(yr))


def forward_to_yaw_pitch_deg(fwd: tuple[float, float, float]) -> tuple[float, float]:
    """Convierte vector dirección unitario a (yaw_deg in [0, 360), pitch_deg in [-90, 90])."""
    fx, fy, fz = fwd
    yaw_deg = math.degrees(math.atan2(fx, fz)) % 360.0
    dy = max(-1.0, min(1.0, fy))
    pitch_deg = math.degrees(math.asin(dy))
    return yaw_deg, pitch_deg


def dir_angle_deg(yaw1_deg: float, pitch1_deg: float, yaw2_deg: float, pitch2_deg: float) -> float:
    """Ángulo geodésico en grados entre dos direcciones de vista (inmune al cruce 0°/360°)."""
    a = yaw_pitch_to_forward(yaw1_deg, pitch1_deg)
    b = yaw_pitch_to_forward(yaw2_deg, pitch2_deg)
    dot = max(-1.0, min(1.0, a[0] * b[0] + a[1] * b[1] + a[2] * b[2]))
    return math.degrees(math.acos(dot))


def catmull_rom_pos(
    p0: tuple[float, float, float],
    p1: tuple[float, float, float],
    p2: tuple[float, float, float],
    p3: tuple[float, float, float],
    u: float,
) -> tuple[float, float, float]:
    """Catmull-Rom uniforme en 3D (brief §4.2:84, DSBX_CamClient.c:624-629)."""
    u2 = u * u
    u3 = u2 * u
    out: list[float] = []
    for i in range(3):
        c0 = 2.0 * p1[i]
        c1 = (-p0[i] + p2[i]) * u
        c2 = (2.0 * p0[i] - 5.0 * p1[i] + 4.0 * p2[i] - p3[i]) * u2
        c3 = (-p0[i] + 3.0 * p1[i] - 3.0 * p2[i] + p3[i]) * u3
        out.append(0.5 * (c0 + c1 + c2 + c3))
    return (out[0], out[1], out[2])


def expected_pose_at(
    keys: tuple[dict[str, float], ...] | list[dict[str, float]],
    surface_y_m: list[float],
    t_ms: float,
) -> dict[str, float]:
    """Expectativa analítica de §4.2 en `t_ms` (con D1 aplicada antes de interpolar)."""
    n = len(keys)
    if n < 1 or len(surface_y_m) != n:
        raise ValueError("keys y surface_y_m deben tener la misma longitud >= 1")

    key_t = [float(round(float(k["t"]) * 1000.0)) for k in keys]
    pts = [
        (float(k["x"]), float(surface_y_m[i]) + float(k["y"]), float(k["z"]))
        for i, k in enumerate(keys)
    ]
    quats = [ypr_to_quat(float(k["yaw"]) % 360.0, float(k["pitch"])) for k in keys]
    fovs = [float(k["fov"]) for k in keys]

    if n == 1 or t_ms <= key_t[0]:
        return {
            "x_m": pts[0][0],
            "y_m": pts[0][1],
            "z_m": pts[0][2],
            "yaw_deg": float(keys[0]["yaw"]) % 360.0,
            "pitch_deg": float(keys[0]["pitch"]),
            "fov_deg": fovs[0],
        }
    if t_ms >= key_t[-1]:
        return {
            "x_m": pts[-1][0],
            "y_m": pts[-1][1],
            "z_m": pts[-1][2],
            "yaw_deg": float(keys[-1]["yaw"]) % 360.0,
            "pitch_deg": float(keys[-1]["pitch"]),
            "fov_deg": fovs[-1],
        }

    k = 0
    while k < n - 1 and not (key_t[k] <= t_ms < key_t[k + 1]):
        k += 1
    span = key_t[k + 1] - key_t[k]
    u = (t_ms - key_t[k]) / span if span > 0.0 else 0.0

    p1 = pts[k]
    p2 = pts[k + 1]
    if n == 2:
        pos = (
            p1[0] + (p2[0] - p1[0]) * u,
            p1[1] + (p2[1] - p1[1]) * u,
            p1[2] + (p2[2] - p1[2]) * u,
        )
    else:
        p0 = pts[k - 1] if k > 0 else p1
        p3 = pts[k + 2] if k + 2 < n else p2
        pos = catmull_rom_pos(p0, p1, p2, p3, u)

    q_interp = slerp_quat(quats[k], quats[k + 1], u)
    yaw_deg, pitch_deg = forward_to_yaw_pitch_deg(quat_to_forward(q_interp))
    fov_deg = fovs[k] + (fovs[k + 1] - fovs[k]) * u

    return {
        "x_m": pos[0],
        "y_m": pos[1],
        "z_m": pos[2],
        "yaw_deg": yaw_deg,
        "pitch_deg": pitch_deg,
        "fov_deg": fov_deg,
    }


def pose_errors(pose_wire: list[int], expected: dict[str, float]) -> dict[str, float]:
    """Calcula errores 3D (m), orientación geodésica (°) y FOV (°) entre pose de cable y expectativa."""
    x_m = pose_wire[0] / 1000.0
    y_m = pose_wire[1] / 1000.0
    z_m = pose_wire[2] / 1000.0
    yaw_deg = pose_wire[3] / 1000.0
    pitch_deg = pose_wire[4] / 1000.0
    fov_deg = pose_wire[5] / 1000.0

    pos_err_m = math.sqrt(
        (x_m - expected["x_m"]) ** 2
        + (y_m - expected["y_m"]) ** 2
        + (z_m - expected["z_m"]) ** 2
    )
    ori_err_deg = dir_angle_deg(yaw_deg, pitch_deg, expected["yaw_deg"], expected["pitch_deg"])
    fov_err_deg = abs(fov_deg - expected["fov_deg"])
    return {
        "pos_err_m": pos_err_m,
        "ori_err_deg": ori_err_deg,
        "fov_err_deg": fov_err_deg,
    }


def check_play_args(args: Any) -> str:
    """Replica exacta de validación previa de DSBX_CamClient.Play (DSBX_CamClient.c:55-108)."""
    if not isinstance(args, dict):
        return "bad_args"
    cam_id = args.get("cam_id")
    if not isinstance(cam_id, str) or cam_id == "":
        return "bad_args"
    arrays = [args.get(name) for name in _PLAY_ARRAYS]
    if not all(isinstance(arr, list) and all(_is_int(v) for v in arr) for arr in arrays):
        return "bad_args"
    n = len(arrays[0])
    if n < 1 or n > CAM_MAX_KEYS or any(len(arr) != n for arr in arrays):
        return "bad_args"
    c_t, _x, _y, _z, c_yaw, c_pitch, c_fov, c_focus = arrays
    if c_t[0] != 0:
        return "bad_args"
    for i in range(n):
        if i > 0 and c_t[i] <= c_t[i - 1]:
            return "bad_args"
        if not (0 <= c_yaw[i] < 360000):
            return "bad_args"
        if not (-90000 <= c_pitch[i] <= 90000):
            return "bad_args"
        if not (0 < c_fov[i] < 180000):
            return "bad_args"
        if c_focus[i] <= 0:
            return "bad_args"
    return ""


# ---------------------------------------------------------------------------
# Utilidades de lectura y validación
# ---------------------------------------------------------------------------


def _cam_idle(cam: dict[str, Any]) -> bool:
    return all(cam.get(k) == ZERO_CAM[k] for k in _IDLE_KEYS)


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _is_vec3(val: Any) -> bool:
    return isinstance(val, list) and len(val) == 3 and all(_is_finite(c) for c in val)


def _dist3(
    a: list[float] | tuple[float, float, float],
    b: list[float] | tuple[float, float, float],
) -> float:
    return math.sqrt(
        (float(a[0]) - float(b[0])) ** 2
        + (float(a[1]) - float(b[1])) ** 2
        + (float(a[2]) - float(b[2])) ** 2
    )


def _is_hex(val: Any, pattern: re.Pattern[str]) -> bool:
    return isinstance(val, str) and pattern.fullmatch(val) is not None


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


def _mod_tokens(mod_arg: str) -> set[str]:
    """Extrae nombres de mod normalizados de un argumento `-mod=` separado por `;`."""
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


# ---------------------------------------------------------------------------
# Validación de manifiesto, surface_y y cargadores comunes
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


def _load_surface_y_for(
    run_dir: Path,
    cam_id: str,
    keys: tuple[dict[str, float], ...],
) -> tuple[list[float] | None, str | None]:
    data, err = _read_json_obj(run_dir / "surface_y.json")
    if data is None:
        return None, f"surface_y:{err}"
    entries = data.get(cam_id)
    if not isinstance(entries, list) or len(entries) != len(keys):
        return None, f"surface_y_incompleto:{cam_id}"
    out: list[float] = []
    for idx, (entry, key) in enumerate(zip(entries, keys)):
        if not isinstance(entry, dict):
            return None, f"surface_y_entrada_invalida:{cam_id}:{idx}"
        if not _is_int(entry.get("k")) or entry["k"] != idx:
            return None, f"surface_y_indice_invalido:{cam_id}:{idx}"
        xm = entry.get("x_m")
        zm = entry.get("z_m")
        sy = entry.get("surface_y_m")
        if not (_is_finite(xm) and _is_finite(zm) and _is_finite(sy)):
            return None, f"surface_y_valor_invalido:{cam_id}:{idx}"
        if (
            abs(float(xm) - float(key["x"])) > SURFACE_COORD_TOL_M
            or abs(float(zm) - float(key["z"])) > SURFACE_COORD_TOL_M
        ):
            return None, f"surface_y_coord_no_coincide:{cam_id}:{idx}"
        sy_f = float(sy)
        if not (SURFACE_Y_MIN_M <= sy_f <= SURFACE_Y_MAX_M):
            return None, f"surface_y_fuera_rango:{cam_id}:{idx}"
        out.append(sy_f)
    return out, None


def _load_cam02_play(run_dir: Path) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """Carga cam02_play.json. Devuelve (data, verdict_override, reason)."""
    data, err = _read_json_obj(run_dir / "cam02_play.json")
    if data is None:
        return None, "INCONCLUSO", f"cam02_play:{err}"
    if data.get("verb") != "camera.play" or data.get("cam_id") != CAM02_ID:
        return None, "INCONCLUSO", "cam02_play_cabecera_invalida"
    if not (_is_finite(data.get("t_req_ms")) and _is_finite(data.get("t_start_ms")) and _is_finite(data.get("t_done_ms"))):
        return None, "INCONCLUSO", "cam02_play_tiempos_invalidos"
    t_req = float(data["t_req_ms"])
    t_start = float(data["t_start_ms"])
    t_done = float(data["t_done_ms"])
    if t_done < t_req or t_start < t_req - CLOCK_JITTER_MS or t_start > t_done + CLOCK_JITTER_MS:
        return None, "INCONCLUSO", "cam02_play_orden_tiempos_invalido"
    args = data.get("args")
    if args is not None and args != CAM02_WIRE_ARGS:
        return None, "INCONCLUSO", "cam02_args_distintos_fixture"
    status = data.get("status")
    if status not in ("done", "rejected", "error"):
        return None, "INCONCLUSO", "cam02_play_status_invalido"
    if status != "done":
        return data, "FALLA", f"cam02_play_{status}:{data.get('reason')}"
    read = data.get("read")
    if not valid_cam_read(read):
        return None, "INCONCLUSO", "cam02_play_lectura_invalida"
    cam = read["cam"]
    if cam["active"] != 1 or cam["cam_id"] != CAM02_ID or cam["dur_ms"] != CAM02_DUR_MS:
        return data, "FALLA", "cam02_play_estado_invalido"
    return data, None, None


def _load_cam02_samples(run_dir: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    rows, err = _read_jsonl_objs(run_dir / "cam02_samples.jsonl")
    if rows is None:
        return None, f"cam02_samples:{err}"
    if not rows:
        return None, "cam02_samples_vacio"
    prev_t: float | None = None
    for idx, rec in enumerate(rows):
        t_ms = rec.get("t_ms")
        source = rec.get("source")
        frame = rec.get("frame")
        read = rec.get("read")
        if not _is_finite(t_ms):
            return None, f"cam02_muestra_t_invalido:{idx}"
        if source not in VALID_SAMPLE_SOURCES:
            return None, f"cam02_muestra_source_invalido:{idx}"
        if frame is not None and (not _is_int(frame) or frame < 0):
            return None, f"cam02_muestra_frame_invalido:{idx}"
        if not valid_cam_read(read):
            return None, f"cam02_muestra_lectura_invalida:{idx}"
        if source == "client_hud_log" and read["cam"]["active"] != 0:
            return None, f"cam02_muestra_source_invalido:{idx}"
        t_f = float(t_ms)
        if prev_t is not None and t_f < prev_t:
            return None, f"cam02_muestra_t_no_monotono:{idx}"
        prev_t = t_f
    return rows, None


def _load_hud_samples(run_dir: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    rows, err = _read_jsonl_objs(run_dir / "hud_samples.jsonl")
    if rows is None:
        return None, f"hud_samples:{err}"
    if not rows:
        return None, "hud_samples_vacio"
    prev_t: float | None = None
    for idx, rec in enumerate(rows):
        if not _valid_hud_snapshot(rec, require_t_ms=True):
            return None, f"hud_muestra_invalida:{idx}"
        cam_active = rec.get("cam_active")
        cam_id = rec.get("cam_id")
        if not _is_int(cam_active) or cam_active not in (0, 1) or not isinstance(cam_id, str):
            return None, f"hud_muestra_cam_invalida:{idx}"
        if cam_active == 1 and not cam_id:
            return None, f"hud_muestra_sin_cam_id:{idx}"
        if "control_disabled" in rec and not isinstance(rec["control_disabled"], bool):
            return None, f"hud_muestra_control_invalido:{idx}"
        t_f = float(rec["t_ms"])
        if prev_t is not None and t_f < prev_t:
            return None, f"hud_t_no_monotono:{idx}"
        prev_t = t_f
    return rows, None


def _load_view_samples(run_dir: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    rows, err = _read_jsonl_objs(run_dir / "view_samples.jsonl")
    if rows is None:
        return None, f"view_samples:{err}"
    if not rows:
        return None, "view_samples_vacio"
    prev_t: float | None = None
    has_cam_active_first = "cam_active" in rows[0]
    for idx, rec in enumerate(rows):
        t_ms = rec.get("t_ms")
        if not _is_finite(t_ms):
            return None, f"view_muestra_t_invalido:{idx}"
        if not _is_vec3(rec.get("view_pos_m")):
            return None, f"view_muestra_view_pos_invalido:{idx}"
        vdir = rec.get("view_dir")
        if not _is_vec3(vdir):
            return None, f"view_muestra_view_dir_invalido:{idx}"
        vnorm = math.sqrt(float(vdir[0]) ** 2 + float(vdir[1]) ** 2 + float(vdir[2]) ** 2)
        if vnorm <= 1e-6:
            return None, f"view_muestra_view_dir_cero:{idx}"
        if not _is_vec3(rec.get("player_pos_m")):
            return None, f"view_muestra_player_pos_invalido:{idx}"
        if not isinstance(rec.get("menu_open"), bool):
            return None, f"view_muestra_menu_open_invalido:{idx}"
        if ("cam_active" in rec) != has_cam_active_first:
            return None, f"view_muestra_cam_inconsistente:{idx}"
        if has_cam_active_first:
            ca = rec["cam_active"]
            if not _is_int(ca) or ca not in (0, 1):
                return None, f"view_muestra_cam_active_invalido:{idx}"
            if "cam_id" in rec:
                cid = rec["cam_id"]
                if not isinstance(cid, str):
                    return None, f"view_muestra_cam_id_invalido:{idx}"
                if ca == 1 and cid == "":
                    return None, f"view_muestra_sin_cam_id:{idx}"
                if ca == 0 and cid != "":
                    return None, f"view_muestra_cam_id_con_inactiva:{idx}"
        elif "cam_id" in rec and not isinstance(rec["cam_id"], str):
            return None, f"view_muestra_cam_id_invalido:{idx}"
        frame = rec.get("frame")
        if frame is not None and (not _is_int(frame) or frame < 0):
            return None, f"view_muestra_frame_invalido:{idx}"
        t_f = float(t_ms)
        if prev_t is not None and t_f < prev_t:
            return None, f"view_t_no_monotono:{idx}"
        prev_t = t_f
    return rows, None


# ---------------------------------------------------------------------------
# Evaluación por criterio
# ---------------------------------------------------------------------------


def _cam02_errs_within_tol(errs: dict[str, float]) -> bool:
    return (
        errs["pos_err_m"] < CAM02_POS_TOL_M
        and errs["ori_err_deg"] < CAM02_ANG_TOL_DEG
        and errs["fov_err_deg"] < CAM02_ANG_TOL_DEG
    )


def _match_first_frame_view_lag(
    run_dir: Path,
    first_entry: dict[str, Any],
    second_entry: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """Comprueba si la primera muestra activa desviada cumple las 3 condiciones de lag de 1 frame (R4)."""
    if second_entry is None:
        return None
    if first_entry["cam_t_ms"] > CAM02_FIRST_FRAME_MAX_CAM_T_MS:
        return None
    if not _cam02_errs_within_tol(second_entry["errs"]):
        return None

    view_rows, _ = _load_view_samples(run_dir)
    if not view_rows:
        return None

    sample_t_ms = float(first_entry["wall_t_ms"])
    nearest = min(view_rows, key=lambda r: abs(float(r["t_ms"]) - sample_t_ms))
    view_dt_ms = abs(float(nearest["t_ms"]) - sample_t_ms)
    if view_dt_ms > CAM02_FIRST_FRAME_VIEW_MATCH_MAX_MS:
        return None

    pose = first_entry["rec"]["read"]["cam"]["pose"]
    sample_pos_m = (pose[0] / 1000.0, pose[1] / 1000.0, pose[2] / 1000.0)
    dist_to_player_m = _dist3(sample_pos_m, nearest["player_pos_m"])
    if dist_to_player_m >= VIEW_PLAYER_MAX_DIST_M:
        return None

    errs = first_entry["errs"]
    return {
        "sample_idx": first_entry["sample_idx"],
        "t_ms": round(sample_t_ms, 3),
        "cam_t_ms": first_entry["cam_t_ms"],
        "pos_err_m": round(errs["pos_err_m"], 6),
        "ori_err_deg": round(errs["ori_err_deg"], 6),
        "fov_err_deg": round(errs["fov_err_deg"], 6),
        "dist_to_player_m": round(dist_to_player_m, 6),
        "view_sample_t_ms": round(float(nearest["t_ms"]), 3),
        "view_time_delta_ms": round(view_dt_ms, 3),
    }


def _eval_cam02_path(run_dir: Path) -> dict[str, Any]:
    play_data, override_v, override_r = _load_cam02_play(run_dir)
    if override_v is not None:
        return _criterion(override_v, override_r)
    assert play_data is not None

    surface_y, sy_err = _load_surface_y_for(run_dir, CAM02_ID, CAM02_KEYS)
    if surface_y is None:
        return _criterion("INCONCLUSO", sy_err)

    samples, s_err = _load_cam02_samples(run_dir)
    if samples is None:
        return _criterion("INCONCLUSO", s_err)

    prev_cam_t: int | None = None
    active_entries: list[dict[str, Any]] = []

    for idx, rec in enumerate(samples):
        cam = rec["read"]["cam"]
        # cam02_path solo juzga muestras con la cámara activa (R2: al soltar sola hay filas active=0).
        if cam["active"] != 1:
            continue
        if cam["cam_id"] != CAM02_ID or cam["dur_ms"] != CAM02_DUR_MS:
            return _criterion(
                "FALLA",
                "estado_cam02_invalido",
                {"sample_idx": idx, "cam": cam},
            )
        cur_cam_t = int(cam["t_ms"])
        if prev_cam_t is not None and cur_cam_t < prev_cam_t:
            return _criterion(
                "FALLA",
                "cam_t_ms_retrocede",
                {"sample_idx": idx, "prev_cam_t_ms": prev_cam_t, "cam_t_ms": cur_cam_t},
            )
        prev_cam_t = cur_cam_t

        exp = expected_pose_at(CAM02_KEYS, surface_y, float(cur_cam_t))
        errs = pose_errors(cam["pose"], exp)
        active_entries.append(
            {
                "sample_idx": idx,
                "rec": rec,
                "cam_t_ms": cur_cam_t,
                "wall_t_ms": float(rec["t_ms"]),
                "errs": errs,
            }
        )

    if not active_entries:
        return _criterion("INCONCLUSO", "cam02_sin_muestras_activas", {"total_rows_n": len(samples)})

    # R4: admitir únicamente la primera muestra activa si el motor aún devolvió la vista del jugador
    # en el frame de activación (cam_t <= 100 ms, posición a < VIEW_PLAYER_MAX_DIST_M de player_pos_m
    # en la lectura más cercana de view_samples.jsonl a <= 250 ms, y la segunda muestra ya cumple).
    first_frame_view_lag: dict[str, Any] | None = None
    eval_entries = active_entries
    if not _cam02_errs_within_tol(active_entries[0]["errs"]):
        second_entry = active_entries[1] if len(active_entries) >= 2 else None
        admitted = _match_first_frame_view_lag(run_dir, active_entries[0], second_entry)
        if admitted is not None:
            first_frame_view_lag = admitted
            eval_entries = active_entries[1:]

    max_pos_err = 0.0
    max_ori_err = 0.0
    max_fov_err = 0.0
    worst_pos_sample: dict[str, Any] | None = None
    worst_ori_sample: dict[str, Any] | None = None
    worst_fov_sample: dict[str, Any] | None = None

    for entry in eval_entries:
        idx = entry["sample_idx"]
        cur_cam_t = entry["cam_t_ms"]
        errs = entry["errs"]
        if errs["pos_err_m"] >= max_pos_err:
            max_pos_err = errs["pos_err_m"]
            worst_pos_sample = {"sample_idx": idx, "cam_t_ms": cur_cam_t, **errs}
        if errs["ori_err_deg"] >= max_ori_err:
            max_ori_err = errs["ori_err_deg"]
            worst_ori_sample = {"sample_idx": idx, "cam_t_ms": cur_cam_t, **errs}
        if errs["fov_err_deg"] >= max_fov_err:
            max_fov_err = errs["fov_err_deg"]
            worst_fov_sample = {"sample_idx": idx, "cam_t_ms": cur_cam_t, **errs}

    # FALLA por desvío tiene prioridad sobre cobertura insuficiente.
    base_metrics: dict[str, Any] = {
        "samples_n": len(eval_entries),
        "total_rows_n": len(samples),
        "max_pos_err_m": round(max_pos_err, 6),
        "max_ori_err_deg": round(max_ori_err, 6),
        "max_fov_err_deg": round(max_fov_err, 6),
        "sources": sorted({str(e["rec"]["source"]) for e in eval_entries}),
    }
    if first_frame_view_lag is not None:
        base_metrics["first_frame_view_lag"] = first_frame_view_lag

    if max_pos_err >= CAM02_POS_TOL_M:
        return _criterion(
            "FALLA",
            "desvio_posicion_cam02",
            {**base_metrics, "tol_m": CAM02_POS_TOL_M, "worst": worst_pos_sample},
        )
    if max_ori_err >= CAM02_ANG_TOL_DEG:
        return _criterion(
            "FALLA",
            "desvio_orientacion_cam02",
            {**base_metrics, "tol_deg": CAM02_ANG_TOL_DEG, "worst": worst_ori_sample},
        )
    if max_fov_err >= CAM02_ANG_TOL_DEG:
        return _criterion(
            "FALLA",
            "desvio_fov_cam02",
            {**base_metrics, "tol_deg": CAM02_ANG_TOL_DEG, "worst": worst_fov_sample},
        )

    # Suficiencia de muestreo (INCONCLUSO si es escaso o tiene huecos grandes).
    # La cobertura del inicio (first_cam_t_ms <= 250) se mide con la primera muestra que cumple.
    cam_ts = [int(e["cam_t_ms"]) for e in eval_entries]
    wall_ts_active = [float(e["wall_t_ms"]) for e in eval_entries]
    max_cam_gap_ms = max((b - a for a, b in zip(cam_ts, cam_ts[1:])), default=0)
    max_wall_gap_ms = max(
        (b - a for a, b in zip(wall_ts_active, wall_ts_active[1:])), default=0.0
    )
    cov_metrics = {
        **base_metrics,
        "first_cam_t_ms": cam_ts[0],
        "last_cam_t_ms": cam_ts[-1],
        "max_cam_gap_ms": max_cam_gap_ms,
        "max_wall_gap_ms": round(max_wall_gap_ms, 3),
    }

    if len(eval_entries) < CAM02_MIN_SAMPLES:
        return _criterion(
            "INCONCLUSO",
            "muestras_insuficientes",
            {**cov_metrics, "min_samples": CAM02_MIN_SAMPLES},
        )
    if cam_ts[0] > CAM02_MAX_GAP_MS:
        return _criterion(
            "INCONCLUSO",
            "inicio_cam02_no_cubierto",
            {**cov_metrics, "max_start_t_ms": CAM02_MAX_GAP_MS},
        )
    if (CAM02_DUR_MS - cam_ts[-1]) > CAM02_MAX_GAP_MS:
        return _criterion(
            "INCONCLUSO",
            "fin_cam02_no_cubierto",
            {**cov_metrics, "dur_ms": CAM02_DUR_MS, "max_end_gap_ms": CAM02_MAX_GAP_MS},
        )
    if max_cam_gap_ms > CAM02_MAX_GAP_MS:
        return _criterion(
            "INCONCLUSO",
            "hueco_cam_t_ms_excedido",
            {**cov_metrics, "max_gap_ms": CAM02_MAX_GAP_MS},
        )
    if max_wall_gap_ms > CAM02_MAX_GAP_MS:
        return _criterion(
            "INCONCLUSO",
            "hueco_wall_ms_excedido",
            {**cov_metrics, "max_gap_ms": CAM02_MAX_GAP_MS},
        )
    has_seg0 = any(0 < t < 3000 for t in cam_ts)
    has_seg1 = any(3000 < t < 6000 for t in cam_ts)
    if not (has_seg0 and has_seg1):
        return _criterion(
            "INCONCLUSO",
            "tramos_interiores_no_cubiertos",
            {**cov_metrics, "has_seg0": has_seg0, "has_seg1": has_seg1},
        )

    return _criterion("PASA", None, cov_metrics)


def _eval_cam02_end(run_dir: Path) -> dict[str, Any]:
    play_data, override_v, override_r = _load_cam02_play(run_dir)
    if override_v is not None:
        return _criterion(override_v, override_r)
    assert play_data is not None

    samples, s_err = _load_cam02_samples(run_dir)
    if samples is None:
        return _criterion("INCONCLUSO", s_err)

    t_start = float(play_data["t_start_ms"])

    # R2 (brief §10:188, DSBX_CamClient.c:289-295): al acabar cam-02 la cámara se suelta sola.
    # Cualquier lectura active=1, playing=0 de cam-02 es FALLA (la cámara no se soltó).
    for idx, rec in enumerate(samples):
        cam = rec["read"]["cam"]
        if cam["active"] == 1 and cam["playing"] == 0 and cam["cam_id"] == CAM02_ID:
            return _criterion(
                "FALLA",
                "cam02_no_solto_camara",
                {"sample_idx": idx, "t_ms": rec["t_ms"], "cam": cam},
            )
        if cam["active"] == 1 and (cam["cam_id"] != CAM02_ID or cam["dur_ms"] != CAM02_DUR_MS):
            return _criterion(
                "FALLA",
                "estado_fin_cam02_invalido",
                {"sample_idx": idx, "cam": cam},
            )

    first_playing_idx = next(
        (
            i
            for i, rec in enumerate(samples)
            if rec["read"]["cam"]["active"] == 1
            and rec["read"]["cam"]["playing"] == 1
            and rec["read"]["cam"]["cam_id"] == CAM02_ID
        ),
        None,
    )
    if first_playing_idx is None:
        return _criterion("INCONCLUSO", "sin_muestra_playing_previa")

    if float(samples[first_playing_idx]["t_ms"]) < t_start - CLOCK_JITTER_MS:
        return _criterion(
            "INCONCLUSO",
            "muestras_previas_al_inicio",
            {"t_start_ms": t_start, "first_sample_t_ms": float(samples[first_playing_idx]["t_ms"])},
        )

    end_idx = next(
        (
            i
            for i in range(first_playing_idx + 1, len(samples))
            if samples[i]["read"]["cam"]["active"] == 0
        ),
        None,
    )
    if end_idx is None:
        max_elapsed = float(samples[-1]["t_ms"]) - t_start
        if max_elapsed > CAM02_END_MAX_MS:
            return _criterion(
                "FALLA",
                "cam02_no_termino_en_plazo",
                {"last_elapsed_ms": round(max_elapsed, 3), "max_ms": CAM02_END_MAX_MS},
            )
        return _criterion(
            "INCONCLUSO",
            "muestreo_cortado_antes_de_fin",
            {"last_elapsed_ms": round(max_elapsed, 3), "max_ms": CAM02_END_MAX_MS},
        )

    end_rec = samples[end_idx]
    end_cam = end_rec["read"]["cam"]
    if not _cam_idle(end_cam):
        return _criterion(
            "FALLA",
            "estado_fin_cam02_invalido",
            {"end_sample_idx": end_idx, "cam": end_cam},
        )

    if any(r["read"]["cam"]["active"] == 1 for r in samples[end_idx + 1 :]):
        return _criterion("FALLA", "cam02_reactivada_tras_fin", {"end_sample_idx": end_idx})

    prev_rec = samples[end_idx - 1]
    elapsed_ms = float(end_rec["t_ms"]) - t_start
    if elapsed_ms < 0.0:
        return _criterion("INCONCLUSO", "duracion_negativa", {"elapsed_ms": elapsed_ms})

    prev_elapsed_ms = float(prev_rec["t_ms"]) - t_start
    bracket_ms = float(end_rec["t_ms"]) - float(prev_rec["t_ms"])
    metrics = {
        "elapsed_ms": round(elapsed_ms, 3),
        "prev_playing_elapsed_ms": round(prev_elapsed_ms, 3),
        "transition_bracket_ms": round(bracket_ms, 3),
        "last_playing_cam_t_ms": int(prev_rec["read"]["cam"]["t_ms"]),
        "min_ms": CAM02_END_MIN_MS,
        "max_ms": CAM02_END_MAX_MS,
    }

    if elapsed_ms < CAM02_END_MIN_MS:
        return _criterion("FALLA", "fin_prematuro", metrics)
    if prev_elapsed_ms > CAM02_END_MAX_MS:
        return _criterion("FALLA", "fin_tardio", metrics)
    if elapsed_ms > CAM02_END_MAX_MS and bracket_ms <= CAM02_MAX_GAP_MS:
        return _criterion("FALLA", "fin_tardio", metrics)
    if bracket_ms > CAM02_MAX_GAP_MS:
        return _criterion(
            "INCONCLUSO",
            "hueco_en_transicion_fin",
            {**metrics, "max_gap_ms": CAM02_MAX_GAP_MS},
        )
    if elapsed_ms > CAM02_END_MAX_MS:
        return _criterion("FALLA", "fin_tardio", metrics)

    return _criterion("PASA", None, metrics)


def _eval_cam02_release(run_dir: Path) -> dict[str, Any]:
    """Evalúa la devolución automática de control, HUD y barra rápida tras el fin de cam-02."""
    play_data, override_v, override_r = _load_cam02_play(run_dir)
    if override_v is not None:
        return _criterion("INCONCLUSO", f"cam02_play:{override_r}")
    assert play_data is not None

    samples, s_err = _load_cam02_samples(run_dir)
    if samples is None:
        return _criterion("INCONCLUSO", s_err)

    first_playing_idx = next(
        (
            i
            for i, rec in enumerate(samples)
            if rec["read"]["cam"]["active"] == 1
            and rec["read"]["cam"]["playing"] == 1
            and rec["read"]["cam"]["cam_id"] == CAM02_ID
        ),
        None,
    )
    if first_playing_idx is None:
        return _criterion("INCONCLUSO", "cam02_sin_transicion_inactiva")

    end_idx = next(
        (
            i
            for i in range(first_playing_idx + 1, len(samples))
            if samples[i]["read"]["cam"]["active"] == 0
        ),
        None,
    )
    if end_idx is None:
        return _criterion("INCONCLUSO", "cam02_sin_transicion_inactiva")

    last_playing_idx = max(
        i
        for i in range(end_idx)
        if samples[i]["read"]["cam"]["active"] == 1
        and samples[i]["read"]["cam"]["playing"] == 1
        and samples[i]["read"]["cam"]["cam_id"] == CAM02_ID
    )
    t_prev = float(samples[last_playing_idx]["t_ms"])
    t_end = float(samples[end_idx]["t_ms"])
    t_cam02_req = float(play_data["t_req_ms"])

    hud_rows, h_err = _load_hud_samples(run_dir)
    if hud_rows is None:
        return _criterion("INCONCLUSO", h_err)

    # Respaldo opcional de stop_restore.json para pre_play_hud / during_cam_control / tope temporal.
    sr_data, _ = _read_json_obj(run_dir / "stop_restore.json")

    first_active_hud_idx = next(
        (i for i, r in enumerate(hud_rows) if r["cam_active"] == 1),
        len(hud_rows),
    )
    pre_candidates = [
        r
        for r in hud_rows[:first_active_hud_idx]
        if r["cam_active"] == 0 and float(r["t_ms"]) <= t_cam02_req + CLOCK_JITTER_MS
    ]
    pre_hud: dict[str, Any] | None = pre_candidates[-1] if pre_candidates else None
    if pre_hud is None and sr_data is not None:
        sr_pre = sr_data.get("pre_play_hud")
        if _valid_hud_snapshot(sr_pre, require_t_ms=True) and float(sr_pre["t_ms"]) <= t_cam02_req + CLOCK_JITTER_MS:
            pre_hud = sr_pre
    if pre_hud is None:
        return _criterion("INCONCLUSO", "cam02_release_sin_pre_play_hud")

    # Antitautología: confirmar que el control sí estuvo cortado durante cam-02.
    cam02_ctrl_rows = [
        r
        for r in hud_rows
        if r["cam_active"] == 1
        and r["cam_id"] == CAM02_ID
        and float(r["t_ms"]) <= t_end + CLOCK_JITTER_MS
        and "control_disabled" in r
    ]
    if cam02_ctrl_rows:
        if not any(r["control_disabled"] is True for r in cam02_ctrl_rows):
            return _criterion("FALLA", "control_no_cortado_durante_cam02")
    else:
        sr_during = sr_data.get("during_cam_control") if sr_data is not None else None
        if (
            isinstance(sr_during, dict)
            and _is_finite(sr_during.get("t_ms"))
            and isinstance(sr_during.get("control_disabled"), bool)
            and (t_cam02_req - CLOCK_JITTER_MS) <= float(sr_during["t_ms"]) <= (t_end + CLOCK_JITTER_MS)
        ):
            if sr_during["control_disabled"] is False:
                return _criterion("FALLA", "control_no_cortado_durante_cam02")
        else:
            return _criterion("INCONCLUSO", "cam02_release_sin_control_durante_cam02")

    # Tope superior de la ventana post-fin (antes de cam-01 o camera.stop).
    caps: list[float] = []
    cam01_data, _ = _read_json_obj(run_dir / "cam01_play.json")
    if cam01_data is not None:
        c1_play = cam01_data.get("play_op")
        if isinstance(c1_play, dict) and _is_finite(c1_play.get("t_req_ms")):
            t_c1 = float(c1_play["t_req_ms"])
            if t_c1 > t_prev:
                caps.append(t_c1)
    if sr_data is not None:
        sr_stop = sr_data.get("stop_op")
        if isinstance(sr_stop, dict) and _is_finite(sr_stop.get("t_req_ms")):
            t_st = float(sr_stop["t_req_ms"])
            if t_st > t_prev:
                caps.append(t_st)
    t_upper = min(caps) if caps else None

    post_rows: list[dict[str, Any]] = []
    for r in hud_rows:
        rt = float(r["t_ms"])
        if rt < t_prev:
            continue
        if t_upper is not None and rt >= t_upper:
            break
        if r["cam_active"] == 1:
            if not post_rows and r["cam_id"] == CAM02_ID and (rt < t_end or rt == t_prev):
                continue
            break
        post_rows.append(r)

    if not post_rows:
        return _criterion(
            "INCONCLUSO",
            "sin_muestras_tras_fin_cam02",
            {"t_prev_playing_ms": round(t_prev, 3), "t_end_ms": round(t_end, 3)},
        )

    if any("control_disabled" not in r for r in post_rows):
        return _criterion(
            "INCONCLUSO",
            "cam02_release_sin_control_disabled",
            {"post_samples_n": len(post_rows)},
        )

    pre_state = _hud_state_tuple(pre_hud)
    obs_after_end_ms = float(post_rows[-1]["t_ms"]) - t_end
    base_metrics: dict[str, Any] = {
        "post_samples_n": len(post_rows),
        "t_prev_playing_ms": round(t_prev, 3),
        "t_end_ms": round(t_end, 3),
        "obs_after_end_ms": round(obs_after_end_ms, 3),
        "max_ms": CAM02_RELEASE_MAX_MS,
    }

    ctrl_ok_idx = next((i for i, r in enumerate(post_rows) if r["control_disabled"] is False), None)
    if ctrl_ok_idx is None:
        if obs_after_end_ms >= CAM02_RELEASE_MAX_MS:
            return _criterion("FALLA", "control_no_devuelto_cam02", base_metrics)
        return _criterion("INCONCLUSO", "ventana_post_fin_insuficiente", base_metrics)

    t_ctrl = float(post_rows[ctrl_ok_idx]["t_ms"])
    ctrl_lat_min = t_ctrl - t_end
    ctrl_lat_max = t_ctrl - t_prev
    ctrl_metrics = {
        **base_metrics,
        "control_latency_min_ms": round(ctrl_lat_min, 3),
        "control_latency_max_ms": round(ctrl_lat_max, 3),
    }

    if ctrl_lat_min >= CAM02_RELEASE_MAX_MS:
        return _criterion("FALLA", "control_devuelto_tarde_cam02", ctrl_metrics)

    if any(r["control_disabled"] is True for r in post_rows[ctrl_ok_idx + 1 :]):
        return _criterion("FALLA", "control_vuelve_a_cortarse_tras_fin_cam02", ctrl_metrics)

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
            "hud_no_restaurado_tras_cam02",
            {
                **ctrl_metrics,
                "pre_play_hud": dict(zip(_HUD_STATE_KEYS, pre_state)),
                "post_cam02_hud": dict(zip(_HUD_STATE_KEYS, last_state)),
            },
        )

    t_both = float(post_rows[both_ok_idx]["t_ms"])
    both_lat_min = t_both - t_end
    both_lat_max = t_both - t_prev
    rel_metrics = {
        **ctrl_metrics,
        "release_latency_min_ms": round(both_lat_min, 3),
        "release_latency_max_ms": round(both_lat_max, 3),
    }

    if both_lat_min >= CAM02_RELEASE_MAX_MS:
        return _criterion("FALLA", "hud_restaurado_tarde_cam02", rel_metrics)

    bad_later = next((r for r in post_rows[both_ok_idx + 1 :] if _hud_state_tuple(r) != pre_state), None)
    if bad_later is not None:
        return _criterion(
            "FALLA",
            "hud_no_restaurado_tras_cam02",
            {
                **rel_metrics,
                "pre_play_hud": dict(zip(_HUD_STATE_KEYS, pre_state)),
                "post_cam02_hud": dict(zip(_HUD_STATE_KEYS, _hud_state_tuple(bad_later))),
            },
        )

    if both_lat_max >= CAM02_RELEASE_MAX_MS:
        return _criterion("INCONCLUSO", "incertidumbre_fin_supera_plazo_release", rel_metrics)

    return _criterion(
        "PASA",
        None,
        {**rel_metrics, "hud_restored": dict(zip(_HUD_STATE_KEYS, pre_state))},
    )


def _eval_cam01_pose(run_dir: Path) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "cam01_play.json")
    if data is None:
        return _criterion("INCONCLUSO", f"cam01_play:{err}")

    surface_y, sy_err = _load_surface_y_for(run_dir, CAM01_ID, CAM01_KEYS)
    if surface_y is None:
        return _criterion("INCONCLUSO", sy_err)

    play_op = data.get("play_op")
    read_op = data.get("read_op")
    if not isinstance(play_op, dict) or not isinstance(read_op, dict):
        return _criterion("INCONCLUSO", "cam01_ops_ausentes")

    if play_op.get("verb") != "camera.play" or read_op.get("verb") != "camera.read":
        return _criterion("INCONCLUSO", "cam01_verbos_invalidos")
    if not (
        _is_finite(play_op.get("t_req_ms"))
        and _is_finite(play_op.get("t_done_ms"))
        and _is_finite(read_op.get("t_req_ms"))
        and _is_finite(read_op.get("t_done_ms"))
    ):
        return _criterion("INCONCLUSO", "cam01_tiempos_invalidos")
    if float(read_op["t_req_ms"]) < float(play_op["t_req_ms"]):
        return _criterion("INCONCLUSO", "cam01_read_anterior_a_play")

    args = play_op.get("args")
    if args is not None and args != CAM01_WIRE_ARGS:
        return _criterion("INCONCLUSO", "cam01_args_distintos_fixture")

    for label, op in (("play", play_op), ("read", read_op)):
        st = op.get("status")
        if st not in ("done", "rejected", "error"):
            return _criterion("INCONCLUSO", f"cam01_{label}_status_invalido")
        if st != "done":
            return _criterion(
                "FALLA",
                f"cam01_{label}_{st}:{op.get('reason')}",
                {"op": label, "status": st, "reason": op.get("reason")},
            )
        if not valid_cam_read(op.get("read")):
            return _criterion("INCONCLUSO", f"cam01_{label}_lectura_invalida")

    play_cam = play_op["read"]["cam"]
    read_cam = read_op["read"]["cam"]
    for label, cam in (("play", play_cam), ("read", read_cam)):
        if (
            cam["active"] != 1
            or cam["playing"] != 0
            or cam["cam_id"] != CAM01_ID
            or cam["t_ms"] != 0
            or cam["dur_ms"] != 0
        ):
            return _criterion(
                "FALLA",
                f"cam01_{label}_estado_invalido",
                {"op": label, "cam": cam},
            )

    exp = expected_pose_at(CAM01_KEYS, surface_y, 0.0)
    errs = pose_errors(read_cam["pose"], exp)
    play_errs = pose_errors(play_cam["pose"], exp)
    metrics = {
        "surface_y_m": surface_y[0],
        "expected_y_abs_m": exp["y_m"],
        "pos_err_m": round(errs["pos_err_m"], 6),
        "ori_err_deg": round(errs["ori_err_deg"], 6),
        "fov_err_deg": round(errs["fov_err_deg"], 6),
        "play_pos_err_m": round(play_errs["pos_err_m"], 6),
        "tol_m": CAM01_POS_TOL_M,
        "tol_deg": CAM01_ANG_TOL_DEG,
    }
    if errs["pos_err_m"] >= CAM01_POS_TOL_M:
        return _criterion("FALLA", "desvio_posicion_cam01", metrics)
    if errs["ori_err_deg"] >= CAM01_ANG_TOL_DEG:
        return _criterion("FALLA", "desvio_orientacion_cam01", metrics)
    if errs["fov_err_deg"] >= CAM01_ANG_TOL_DEG:
        return _criterion("FALLA", "desvio_fov_cam01", metrics)

    return _criterion("PASA", None, metrics)


def _eval_hud_hidden(run_dir: Path) -> dict[str, Any]:
    rows, err = _load_hud_samples(run_dir)
    if rows is None:
        return _criterion("INCONCLUSO", err)

    active_rows: list[dict[str, Any]] = []
    contiguous_runs: list[list[float]] = []
    cur_run: list[float] | None = None
    prev_active_cam_id: str | None = None

    for rec in rows:
        t_f = float(rec["t_ms"])
        if rec["cam_active"] == 1:
            cam_id = str(rec["cam_id"])
            active_rows.append(rec)
            if cur_run is None or cam_id != prev_active_cam_id:
                cur_run = []
                contiguous_runs.append(cur_run)
            cur_run.append(t_f)
            prev_active_cam_id = cam_id
        else:
            cur_run = None
            prev_active_cam_id = None

    if not active_rows:
        return _criterion("INCONCLUSO", "hud_sin_muestras_activas")

    # Comprobar FALLA en todas las muestras activas antes que la cobertura.
    for idx, rec in enumerate(active_rows):
        if rec["hud_visible"] is True:
            return _criterion(
                "FALLA",
                "hud_visible_con_camara_activa",
                {"active_idx": idx, "t_ms": rec["t_ms"], "cam_id": rec["cam_id"]},
            )
        if rec["quickbar_visible"] is True:
            return _criterion(
                "FALLA",
                "quickbar_visible_con_camara_activa",
                {"active_idx": idx, "t_ms": rec["t_ms"], "cam_id": rec["cam_id"]},
            )
        fmask = int(rec["hud_flags_mask"])
        if (fmask & HUD_REQUIRED_HIDE_MASK) != HUD_REQUIRED_HIDE_MASK:
            return _criterion(
                "FALLA",
                "hud_flags_ocultacion_incompletos",
                {
                    "active_idx": idx,
                    "t_ms": rec["t_ms"],
                    "hud_flags_mask": fmask,
                    "required_mask": HUD_REQUIRED_HIDE_MASK,
                },
            )
        amask = int(rec["aux_vis_mask"])
        if amask != 0:
            return _criterion(
                "FALLA",
                "aux_widgets_visibles",
                {"active_idx": idx, "t_ms": rec["t_ms"], "aux_vis_mask": amask},
            )

    cam02_ts = [float(r["t_ms"]) for r in active_rows if r["cam_id"] == CAM02_ID]
    cam01_ts = [float(r["t_ms"]) for r in active_rows if r["cam_id"] == CAM01_ID]
    max_gap_ms = max(
        (b - a for run in contiguous_runs for a, b in zip(run, run[1:])),
        default=0.0,
    )
    cam02_span_ms = (cam02_ts[-1] - cam02_ts[0]) if len(cam02_ts) >= 2 else 0.0
    metrics = {
        "active_samples_n": len(active_rows),
        "cam02_samples_n": len(cam02_ts),
        "cam01_samples_n": len(cam01_ts),
        "cam02_span_ms": round(cam02_span_ms, 3),
        "max_gap_ms": round(max_gap_ms, 3),
    }

    if len(active_rows) < HUD_MIN_SAMPLES:
        return _criterion(
            "INCONCLUSO",
            "hud_muestras_insuficientes",
            {**metrics, "min_samples": HUD_MIN_SAMPLES},
        )
    if not cam02_ts:
        return _criterion("INCONCLUSO", "hud_sin_cobertura_cam02", metrics)
    if not cam01_ts:
        return _criterion("INCONCLUSO", "hud_sin_cobertura_cam01", metrics)
    if cam02_span_ms < HUD_MIN_CAM02_SPAN_MS:
        return _criterion(
            "INCONCLUSO",
            "hud_ventana_cam02_insuficiente",
            {**metrics, "min_span_ms": HUD_MIN_CAM02_SPAN_MS},
        )
    if max_gap_ms > HUD_MAX_GAP_MS:
        return _criterion(
            "INCONCLUSO",
            "hud_hueco_muestreo",
            {**metrics, "max_allowed_gap_ms": HUD_MAX_GAP_MS},
        )

    return _criterion("PASA", None, metrics)


def _eval_stop_restore(run_dir: Path) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "stop_restore.json")
    if data is None:
        return _criterion("INCONCLUSO", f"stop_restore:{err}")

    pre_hud = data.get("pre_play_hud")
    post_hud = data.get("post_stop_hud")
    during_ctrl = data.get("during_cam_control")
    stop_op = data.get("stop_op")
    ctrl_restored = data.get("control_restored")

    if not _valid_hud_snapshot(pre_hud, require_t_ms=True):
        return _criterion("INCONCLUSO", "pre_play_hud_invalido")
    if not _valid_hud_snapshot(post_hud, require_t_ms=True):
        return _criterion("INCONCLUSO", "post_stop_hud_invalido")
    if (
        not isinstance(during_ctrl, dict)
        or not _is_finite(during_ctrl.get("t_ms"))
        or not isinstance(during_ctrl.get("control_disabled"), bool)
    ):
        return _criterion("INCONCLUSO", "during_cam_control_invalido")
    if (
        not isinstance(stop_op, dict)
        or stop_op.get("verb") != "camera.stop"
        or not _is_finite(stop_op.get("t_req_ms"))
        or not _is_finite(stop_op.get("t_done_ms"))
        or stop_op.get("status") not in ("done", "rejected", "error")
    ):
        return _criterion("INCONCLUSO", "stop_op_invalido")
    if (
        not isinstance(ctrl_restored, dict)
        or not isinstance(ctrl_restored.get("restored"), bool)
        or (ctrl_restored["restored"] is True and not _is_finite(ctrl_restored.get("t_ms")))
    ):
        return _criterion("INCONCLUSO", "control_restored_invalido")

    t_pre = float(pre_hud["t_ms"])
    t_during = float(during_ctrl["t_ms"])
    t_stop_req = float(stop_op["t_req_ms"])
    t_stop_done = float(stop_op["t_done_ms"])
    t_post = float(post_hud["t_ms"])

    if t_stop_done < t_stop_req or t_during < t_pre or t_during > t_stop_req or t_post < t_stop_req:
        return _criterion("INCONCLUSO", "stop_restore_orden_tiempos_invalido")

    if during_ctrl["control_disabled"] is False:
        return _criterion("FALLA", "control_no_cortado_durante_camara")

    if stop_op["status"] != "done":
        return _criterion(
            "FALLA",
            f"camera_stop_{stop_op['status']}:{stop_op.get('reason')}",
            {"status": stop_op["status"], "reason": stop_op.get("reason")},
        )
    if not valid_cam_read(stop_op.get("read")):
        return _criterion("INCONCLUSO", "stop_op_lectura_invalida")
    if not _cam_idle(stop_op["read"]["cam"]):
        return _criterion(
            "FALLA",
            "camara_no_desactivada_tras_stop",
            {"cam": stop_op["read"]["cam"]},
        )

    if ctrl_restored["restored"] is False:
        return _criterion("FALLA", "control_no_devuelto")

    latency_ms = float(ctrl_restored["t_ms"]) - t_stop_req
    if latency_ms < 0.0:
        return _criterion("INCONCLUSO", "latencia_retorno_negativa", {"latency_ms": latency_ms})
    if latency_ms >= STOP_RESTORE_MAX_MS:
        return _criterion(
            "FALLA",
            "control_devuelto_tarde",
            {"latency_ms": round(latency_ms, 3), "max_ms": STOP_RESTORE_MAX_MS},
        )

    pre_state = _hud_state_tuple(pre_hud)
    post_state = _hud_state_tuple(post_hud)
    if post_state != pre_state:
        return _criterion(
            "FALLA",
            "hud_no_restaurado_igual_que_antes",
            {
                "pre_play_hud": dict(zip(_HUD_STATE_KEYS, pre_state)),
                "post_stop_hud": dict(zip(_HUD_STATE_KEYS, post_state)),
            },
        )

    return _criterion(
        "PASA",
        None,
        {
            "control_restore_ms": round(latency_ms, 3),
            "stop_rtt_ms": round(t_stop_done - t_stop_req, 3),
            "hud_restored": dict(zip(_HUD_STATE_KEYS, post_state)),
        },
    )


def _cam02_pose_pos_at(
    t_ms: float,
    active_poses: list[tuple[float, tuple[float, float, float]]],
) -> tuple[float, float, float] | None:
    if not active_poses:
        return None
    t_first, p_first = active_poses[0]
    if t_ms <= t_first:
        return p_first if (t_first - t_ms) <= CLOCK_JITTER_MS else None
    t_last, p_last = active_poses[-1]
    if t_ms >= t_last:
        return p_last if (t_ms - t_last) <= CLOCK_JITTER_MS else None
    for (ta, pa), (tb, pb) in zip(active_poses, active_poses[1:]):
        if ta <= t_ms <= tb:
            span = tb - ta
            if span <= 1e-9:
                return pa
            if span <= CAM02_MAX_GAP_MS:
                u = (t_ms - ta) / span
                return (
                    pa[0] + (pb[0] - pa[0]) * u,
                    pa[1] + (pb[1] - pa[1]) * u,
                    pa[2] + (pb[2] - pa[2]) * u,
                )
            if (t_ms - ta) <= CAM02_MAX_GAP_MS and (t_ms - ta) <= (tb - t_ms):
                return pa
            if (tb - t_ms) <= CAM02_MAX_GAP_MS:
                return pb
            return None
    return None


def _eval_view_return_window(
    phase: str,
    post_raw: list[dict[str, Any]],
    *,
    t_prev: float,
    t_end: float,
    t_upper: float | None,
) -> dict[str, Any]:
    if not post_raw:
        return _criterion(
            "INCONCLUSO",
            f"view_sin_muestras_tras_{phase}",
            {"t_prev_ms": round(t_prev, 3), "t_end_ms": round(t_end, 3)},
        )

    post_rows = [r for r in post_raw if r["menu_open"] is False]
    if not post_rows:
        return _criterion(
            "INCONCLUSO",
            f"view_menu_abierto_tras_{phase}",
            {"raw_samples_n": len(post_raw), "t_end_ms": round(t_end, 3)},
        )

    dists = [_dist3(r["view_pos_m"], r["player_pos_m"]) for r in post_rows]
    obs_after_end_ms = float(post_rows[-1]["t_ms"]) - t_end
    base_metrics: dict[str, Any] = {
        "post_samples_n": len(post_rows),
        "t_prev_ms": round(t_prev, 3),
        "t_end_ms": round(t_end, 3),
        "obs_after_end_ms": round(obs_after_end_ms, 3),
        "min_dist_m": round(min(dists), 3),
        "max_dist_m": round(max(dists), 3),
        "max_player_dist_m": VIEW_PLAYER_MAX_DIST_M,
        "max_ms": VIEW_RESTORE_MAX_MS,
    }

    first_ok_idx = next((i for i, d in enumerate(dists) if d <= VIEW_PLAYER_MAX_DIST_M), None)
    if first_ok_idx is None:
        measured = round(dists[-1], 3)
        if obs_after_end_ms >= VIEW_RESTORE_MAX_MS:
            return _criterion(
                "FALLA",
                "vista_no_vuelve_al_jugador",
                {**base_metrics, "measured_dist_m": measured},
            )
        return _criterion(
            "INCONCLUSO",
            f"view_ventana_post_insuficiente_{phase}",
            {**base_metrics, "measured_dist_m": measured},
        )

    t_ok = float(post_rows[first_ok_idx]["t_ms"])
    lat_min = max(0.0, t_ok - t_end)
    lat_max = t_ok - t_prev
    ret_metrics: dict[str, Any] = {
        **base_metrics,
        "restore_t_ms": round(t_ok, 3),
        "restore_dist_m": round(dists[first_ok_idx], 3),
        "restore_latency_min_ms": round(lat_min, 3),
        "restore_latency_max_ms": round(lat_max, 3),
    }

    # 1) FALLA probado: a >= 1 s tras t_end la vista seguía lejos y solo volvió después.
    if first_ok_idx > 0:
        t_last_far = float(post_rows[first_ok_idx - 1]["t_ms"])
        if (t_last_far - t_end) >= VIEW_RESTORE_MAX_MS:
            return _criterion(
                "FALLA",
                "vista_vuelve_tarde",
                {
                    **ret_metrics,
                    "last_far_elapsed_ms": round(t_last_far - t_end, 3),
                    "measured_dist_m": round(dists[first_ok_idx - 1], 3),
                },
            )

    # 2) FALLA probado (prioridad sobre INCONCLUSO por huecos): volvió y se fue otra vez.
    drift_idx = next(
        (i for i in range(first_ok_idx + 1, len(post_rows)) if dists[i] > VIEW_PLAYER_MAX_DIST_M),
        None,
    )
    if drift_idx is not None:
        return _criterion(
            "FALLA",
            "vista_se_vuelve_a_alejar",
            {
                **ret_metrics,
                "drift_t_ms": round(float(post_rows[drift_idx]["t_ms"]), 3),
                "measured_dist_m": round(dists[drift_idx], 3),
            },
        )

    # 3) INCONCLUSO: huecos o incertidumbre que cruzan el segundo.
    if first_ok_idx == 0 and (t_ok - t_end) >= VIEW_RESTORE_MAX_MS:
        return _criterion(
            "INCONCLUSO",
            f"view_hueco_cruza_plazo_{phase}",
            {**ret_metrics, "gap_ms": round(t_ok - t_end, 3)},
        )
    if first_ok_idx > 0:
        t_before = float(post_rows[first_ok_idx - 1]["t_ms"])
        if (t_before - t_end) < VIEW_RESTORE_MAX_MS <= (t_ok - t_end):
            return _criterion(
                "INCONCLUSO",
                f"view_hueco_cruza_plazo_{phase}",
                {
                    **ret_metrics,
                    "prev_far_elapsed_ms": round(t_before - t_end, 3),
                    "gap_ms": round(t_ok - t_before, 3),
                },
            )
    if (t_ok - t_end) < VIEW_RESTORE_MAX_MS <= (t_ok - t_prev):
        return _criterion(
            "INCONCLUSO",
            f"view_hueco_cruza_plazo_{phase}",
            {**ret_metrics, "transition_bracket_ms": round(t_end - t_prev, 3)},
        )

    post_ts = [float(r["t_ms"]) for r in post_rows[first_ok_idx:]]
    max_post_gap = max((b - a for a, b in zip(post_ts, post_ts[1:])), default=0.0)
    if t_upper is not None:
        trailing_gap = t_upper - post_ts[-1]
        if trailing_gap > max_post_gap:
            max_post_gap = trailing_gap
    if max_post_gap >= VIEW_RESTORE_MAX_MS:
        return _criterion(
            "INCONCLUSO",
            f"view_hueco_en_ventana_{phase}",
            {**ret_metrics, "max_post_gap_ms": round(max_post_gap, 3)},
        )

    if (t_ok - t_end) >= VIEW_RESTORE_MAX_MS:
        return _criterion("FALLA", "vista_vuelve_tarde", ret_metrics)

    return _criterion(
        "PASA",
        None,
        {
            **ret_metrics,
            "max_post_dist_m": round(max(dists[first_ok_idx:]), 3),
            "max_post_gap_ms": round(max_post_gap, 3),
        },
    )


def _eval_view_phase_cam02(
    run_dir: Path,
    view_rows: list[dict[str, Any]],
    *,
    has_cam_active: bool,
    t_cam02_start: float,
    t_c1_req: float | None,
    t_stop_req: float | None,
) -> dict[str, Any]:
    samples, s_err = _load_cam02_samples(run_dir)
    if samples is None:
        return _criterion("INCONCLUSO", s_err)

    first_playing_idx = next(
        (
            i
            for i, rec in enumerate(samples)
            if rec["read"]["cam"]["active"] == 1
            and rec["read"]["cam"]["playing"] == 1
            and rec["read"]["cam"]["cam_id"] == CAM02_ID
        ),
        None,
    )
    if first_playing_idx is None:
        return _criterion("INCONCLUSO", "view_sin_transicion_cam02")

    end_idx = next(
        (
            i
            for i in range(first_playing_idx + 1, len(samples))
            if samples[i]["read"]["cam"]["active"] == 0
        ),
        None,
    )
    if end_idx is None:
        return _criterion("INCONCLUSO", "view_sin_transicion_cam02")

    last_playing_idx = max(
        i
        for i in range(end_idx)
        if samples[i]["read"]["cam"]["active"] == 1
        and samples[i]["read"]["cam"]["playing"] == 1
        and samples[i]["read"]["cam"]["cam_id"] == CAM02_ID
    )
    t_prev = float(samples[last_playing_idx]["t_ms"])
    t_end = float(samples[end_idx]["t_ms"])

    active_cam02_poses: list[tuple[float, tuple[float, float, float]]] = []
    for rec in samples[:end_idx]:
        cam = rec["read"]["cam"]
        if cam["active"] == 1 and cam["cam_id"] == CAM02_ID:
            p = cam["pose"]
            active_cam02_poses.append(
                (float(rec["t_ms"]), (p[0] / 1000.0, p[1] / 1000.0, p[2] / 1000.0))
            )

    # Antitautología durante cam-02: vista lejos del jugador y en la pose de la cámara.
    if has_cam_active:
        active_rows = [
            r
            for r in view_rows
            if r["cam_active"] == 1
            and r["menu_open"] is False
            and (
                r["cam_id"] == CAM02_ID
                if "cam_id" in r
                else (t_cam02_start - CLOCK_JITTER_MS) <= float(r["t_ms"]) <= (t_end + CLOCK_JITTER_MS)
            )
        ]
    else:
        active_rows = [
            r
            for r in view_rows
            if r["menu_open"] is False and t_cam02_start <= float(r["t_ms"]) <= t_prev
        ]

    if not active_rows:
        return _criterion("INCONCLUSO", "view_sin_muestras_activas_cam02")

    max_active_player_dist = 0.0
    min_cam_pose_err: float | None = None
    antitaut_ok = False
    for r in active_rows:
        dp = _dist3(r["view_pos_m"], r["player_pos_m"])
        if dp > max_active_player_dist:
            max_active_player_dist = dp
        if dp >= VIEW_ACTIVE_MIN_DIST_M:
            cpos = _cam02_pose_pos_at(float(r["t_ms"]), active_cam02_poses)
            if cpos is not None:
                dc = _dist3(r["view_pos_m"], cpos)
                if min_cam_pose_err is None or dc < min_cam_pose_err:
                    min_cam_pose_err = dc
                if dc <= VIEW_ACTIVE_CAM_POS_TOL_M:
                    antitaut_ok = True

    if max_active_player_dist < VIEW_ACTIVE_MIN_DIST_M:
        return _criterion(
            "INCONCLUSO",
            "view_cam02_no_se_alejo",
            {
                "max_active_player_dist_m": round(max_active_player_dist, 3),
                "active_min_dist_m": VIEW_ACTIVE_MIN_DIST_M,
            },
        )
    if not antitaut_ok:
        return _criterion(
            "INCONCLUSO",
            "view_cam02_no_en_pose_camara",
            {
                "max_active_player_dist_m": round(max_active_player_dist, 3),
                "min_cam_pose_err_m": None if min_cam_pose_err is None else round(min_cam_pose_err, 3),
                "active_cam_pos_tol_m": VIEW_ACTIVE_CAM_POS_TOL_M,
            },
        )

    caps = [t for t in (t_c1_req, t_stop_req) if t is not None and t > t_prev]
    t_upper = min(caps) if caps else None

    post_raw: list[dict[str, Any]] = []
    if has_cam_active:
        for r in view_rows:
            rt = float(r["t_ms"])
            if rt < t_prev:
                continue
            if t_upper is not None and rt >= t_upper:
                break
            if r["cam_active"] == 1:
                if (
                    not post_raw
                    and r.get("cam_id", CAM02_ID) == CAM02_ID
                    and (rt < t_end or rt == t_prev)
                ):
                    continue
                if t_upper is None or rt < t_upper:
                    t_upper = rt
                break
            post_raw.append(r)
    else:
        for r in view_rows:
            rt = float(r["t_ms"])
            if rt < t_end:
                continue
            if t_upper is not None and rt >= t_upper:
                break
            post_raw.append(r)

    res = _eval_view_return_window(
        "cam02",
        post_raw,
        t_prev=t_prev,
        t_end=t_end,
        t_upper=t_upper,
    )
    res["metrics"]["active_samples_n"] = len(active_rows)
    res["metrics"]["max_active_player_dist_m"] = round(max_active_player_dist, 3)
    if min_cam_pose_err is not None:
        res["metrics"]["min_cam_pose_err_m"] = round(min_cam_pose_err, 3)
    return res


def _eval_view_phase_stop(
    view_rows: list[dict[str, Any]],
    *,
    has_cam_active: bool,
    t_c1_req: float | None,
    cam01_pose_pos: tuple[float, float, float] | None,
    t_stop_req: float | None,
    t_stop_done: float | None,
    stop_status: str | None,
) -> dict[str, Any]:
    if t_stop_req is None or t_stop_done is None:
        return _criterion("INCONCLUSO", "view_sin_stop_op")
    if stop_status != "done":
        return _criterion("INCONCLUSO", f"view_stop_op_no_done:{stop_status}")
    if t_c1_req is None or cam01_pose_pos is None:
        return _criterion("INCONCLUSO", "view_sin_cam01_play")

    # Antitautología durante cam-01: vista lejos del jugador y en la pose de cam-01.
    if has_cam_active:
        active_rows = [
            r
            for r in view_rows
            if r["cam_active"] == 1
            and r["menu_open"] is False
            and (
                r["cam_id"] == CAM01_ID
                if "cam_id" in r
                else (t_c1_req - CLOCK_JITTER_MS) <= float(r["t_ms"]) <= (t_stop_done + CLOCK_JITTER_MS)
            )
        ]
    else:
        active_rows = [
            r
            for r in view_rows
            if r["menu_open"] is False and t_c1_req <= float(r["t_ms"]) <= t_stop_req
        ]

    if not active_rows:
        return _criterion("INCONCLUSO", "view_sin_muestras_activas_cam01")

    max_active_player_dist = 0.0
    min_cam_pose_err: float | None = None
    antitaut_ok = False
    for r in active_rows:
        dp = _dist3(r["view_pos_m"], r["player_pos_m"])
        if dp > max_active_player_dist:
            max_active_player_dist = dp
        if dp >= VIEW_ACTIVE_MIN_DIST_M:
            dc = _dist3(r["view_pos_m"], cam01_pose_pos)
            if min_cam_pose_err is None or dc < min_cam_pose_err:
                min_cam_pose_err = dc
            if dc <= VIEW_ACTIVE_CAM_POS_TOL_M:
                antitaut_ok = True

    if max_active_player_dist < VIEW_ACTIVE_MIN_DIST_M:
        return _criterion(
            "INCONCLUSO",
            "view_cam01_no_se_alejo",
            {
                "max_active_player_dist_m": round(max_active_player_dist, 3),
                "active_min_dist_m": VIEW_ACTIVE_MIN_DIST_M,
            },
        )
    if not antitaut_ok:
        return _criterion(
            "INCONCLUSO",
            "view_cam01_no_en_pose_camara",
            {
                "max_active_player_dist_m": round(max_active_player_dist, 3),
                "min_cam_pose_err_m": None if min_cam_pose_err is None else round(min_cam_pose_err, 3),
                "active_cam_pos_tol_m": VIEW_ACTIVE_CAM_POS_TOL_M,
            },
        )

    post_raw: list[dict[str, Any]] = []
    t_upper: float | None = None
    if has_cam_active:
        for r in view_rows:
            rt = float(r["t_ms"])
            if rt < t_stop_req:
                continue
            if r["cam_active"] == 1:
                if (
                    not post_raw
                    and rt <= t_stop_done + CLOCK_JITTER_MS
                    and r.get("cam_id", CAM01_ID) == CAM01_ID
                ):
                    continue
                t_upper = rt
                break
            post_raw.append(r)
    else:
        for r in view_rows:
            rt = float(r["t_ms"])
            if rt >= t_stop_req:
                post_raw.append(r)

    res = _eval_view_return_window(
        "stop",
        post_raw,
        t_prev=t_stop_req,
        t_end=t_stop_req,
        t_upper=t_upper,
    )
    res["metrics"]["active_samples_n"] = len(active_rows)
    res["metrics"]["max_active_player_dist_m"] = round(max_active_player_dist, 3)
    if min_cam_pose_err is not None:
        res["metrics"]["min_cam_pose_err_m"] = round(min_cam_pose_err, 3)
    return res


def _eval_view_restore(run_dir: Path) -> dict[str, Any]:
    """Evalúa que la vista del motor vuelve al jugador en < 1 s tras cam-02 y tras stop."""
    view_rows, v_err = _load_view_samples(run_dir)
    if view_rows is None:
        return _criterion("INCONCLUSO", v_err)

    play_data, override_v, override_r = _load_cam02_play(run_dir)
    if override_v is not None:
        return _criterion("INCONCLUSO", f"cam02_play:{override_r}")
    assert play_data is not None

    t_cam02_req = float(play_data["t_req_ms"])
    t_cam02_start = float(play_data["t_start_ms"])
    has_cam_active = "cam_active" in view_rows[0]

    # 1. Línea base: antes del primer play, la vista debe estar cerca del jugador.
    if has_cam_active:
        first_active_idx = next(
            (i for i, r in enumerate(view_rows) if r["cam_active"] == 1),
            len(view_rows),
        )
        base_raw = [
            r
            for r in view_rows[:first_active_idx]
            if r["cam_active"] == 0 and float(r["t_ms"]) <= t_cam02_req + CLOCK_JITTER_MS
        ]
    else:
        base_raw = [
            r
            for r in view_rows
            if float(r["t_ms"]) <= t_cam02_req
            and (t_cam02_start <= t_cam02_req or float(r["t_ms"]) < t_cam02_start)
        ]

    if not base_raw:
        return _criterion("INCONCLUSO", "view_sin_linea_base")
    base_rows = [r for r in base_raw if r["menu_open"] is False]
    if not base_rows:
        return _criterion(
            "INCONCLUSO",
            "view_menu_abierto_en_linea_base",
            {"baseline_raw_n": len(base_raw)},
        )

    base_dists = [_dist3(r["view_pos_m"], r["player_pos_m"]) for r in base_rows]
    base_last_dist = base_dists[-1]
    base_max_dist = max(base_dists)
    if base_max_dist > VIEW_PLAYER_MAX_DIST_M:
        return _criterion(
            "INCONCLUSO",
            "view_linea_base_lejos_del_jugador",
            {
                "baseline_dist_m": round(base_last_dist, 3),
                "baseline_max_dist_m": round(base_max_dist, 3),
                "max_player_dist_m": VIEW_PLAYER_MAX_DIST_M,
                "baseline_samples_n": len(base_rows),
            },
        )

    cam01_data, _ = _read_json_obj(run_dir / "cam01_play.json")
    sr_data, _ = _read_json_obj(run_dir / "stop_restore.json")

    t_c1_req: float | None = None
    cam01_pose_pos: tuple[float, float, float] | None = None
    if cam01_data is not None:
        c1_play = cam01_data.get("play_op")
        c1_read = cam01_data.get("read_op")
        if isinstance(c1_play, dict) and _is_finite(c1_play.get("t_req_ms")):
            t_c1_req = float(c1_play["t_req_ms"])
        for op in (c1_read, c1_play):
            if (
                isinstance(op, dict)
                and op.get("status") == "done"
                and valid_cam_read(op.get("read"))
                and op["read"]["cam"]["active"] == 1
                and op["read"]["cam"]["cam_id"] == CAM01_ID
            ):
                p = op["read"]["cam"]["pose"]
                cam01_pose_pos = (p[0] / 1000.0, p[1] / 1000.0, p[2] / 1000.0)
                break

    t_stop_req: float | None = None
    t_stop_done: float | None = None
    stop_status: str | None = None
    if sr_data is not None:
        sr_stop = sr_data.get("stop_op")
        if (
            isinstance(sr_stop, dict)
            and sr_stop.get("verb") == "camera.stop"
            and _is_finite(sr_stop.get("t_req_ms"))
            and _is_finite(sr_stop.get("t_done_ms"))
        ):
            t_stop_req = float(sr_stop["t_req_ms"])
            t_stop_done = float(sr_stop["t_done_ms"])
            if isinstance(sr_stop.get("status"), str):
                stop_status = sr_stop["status"]

    res_cam02 = _eval_view_phase_cam02(
        run_dir,
        view_rows,
        has_cam_active=has_cam_active,
        t_cam02_start=t_cam02_start,
        t_c1_req=t_c1_req,
        t_stop_req=t_stop_req,
    )
    res_stop = _eval_view_phase_stop(
        view_rows,
        has_cam_active=has_cam_active,
        t_c1_req=t_c1_req,
        cam01_pose_pos=cam01_pose_pos,
        t_stop_req=t_stop_req,
        t_stop_done=t_stop_done,
        stop_status=stop_status,
    )

    metrics: dict[str, Any] = {
        "baseline_dist_m": round(base_last_dist, 3),
        "baseline_max_dist_m": round(base_max_dist, 3),
        "baseline_samples_n": len(base_rows),
        "max_player_dist_m": VIEW_PLAYER_MAX_DIST_M,
        "active_min_dist_m": VIEW_ACTIVE_MIN_DIST_M,
        "active_cam_pos_tol_m": VIEW_ACTIVE_CAM_POS_TOL_M,
        "max_ms": VIEW_RESTORE_MAX_MS,
        "after_cam02": res_cam02,
        "after_stop": res_stop,
    }

    phases = (("cam02_release", res_cam02), ("stop", res_stop))
    failed = [(name, r) for name, r in phases if r["verdict"] == "FALLA"]
    if failed:
        primary_name, primary_res = next(
            ((n, r) for n, r in failed if r["reason"] == "vista_no_vuelve_al_jugador"),
            failed[0],
        )
        fail_metrics: dict[str, Any] = {
            **metrics,
            "failed_phases": [n for n, _ in failed],
            "primary_phase": primary_name,
        }
        if "measured_dist_m" in primary_res.get("metrics", {}):
            fail_metrics["measured_dist_m"] = primary_res["metrics"]["measured_dist_m"]
        return _criterion("FALLA", primary_res["reason"], fail_metrics)

    inconclusive = [(name, r) for name, r in phases if r["verdict"] != "PASA"]
    if inconclusive:
        reasons: list[str] = []
        for _, r in inconclusive:
            rr = r.get("reason")
            if rr and rr not in reasons:
                reasons.append(rr)
        return _criterion(
            "INCONCLUSO",
            "; ".join(reasons) if reasons else "view_restore_inconcluso",
            metrics,
        )

    return _criterion("PASA", None, metrics)


def _valid_read_envelope(obj: Any) -> bool:
    return (
        isinstance(obj, dict)
        and _is_finite(obj.get("t_ms"))
        and obj.get("verb") == "camera.read"
        and obj.get("status") in ("done", "rejected", "error")
    )


def _eval_neg_busy(run_dir: Path) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "neg_busy.json")
    if data is None:
        return _criterion("INCONCLUSO", f"neg_busy:{err}")

    before = data.get("before_read")
    attempt = data.get("attempt_op")
    after = data.get("after_read")

    if not _valid_read_envelope(before) or not _valid_read_envelope(after):
        return _criterion("INCONCLUSO", "neg_busy_lecturas_invalidas")
    if (
        not isinstance(attempt, dict)
        or attempt.get("verb") != "camera.play"
        or not _is_finite(attempt.get("t_req_ms"))
        or not _is_finite(attempt.get("t_done_ms"))
        or attempt.get("status") not in ("done", "rejected", "error")
        or not isinstance(attempt.get("attempted_cam_id"), str)
        or not attempt["attempted_cam_id"]
    ):
        return _criterion("INCONCLUSO", "neg_busy_attempt_invalido")

    t_bef = float(before["t_ms"])
    t_req = float(attempt["t_req_ms"])
    t_done = float(attempt["t_done_ms"])
    t_aft = float(after["t_ms"])
    if not (t_bef <= t_req <= t_done <= t_aft):
        return _criterion("INCONCLUSO", "neg_busy_orden_tiempos_invalido")

    if before["status"] != "done" or not valid_cam_read(before.get("read")):
        return _criterion("INCONCLUSO", "neg_busy_before_read_invalido")
    before_cam = before["read"]["cam"]
    if before_cam["active"] != 1 or before_cam["playing"] != 1:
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
            "attempted_cam_id": attempt["attempted_cam_id"],
            "before_t_ms": before_cam["t_ms"],
            "after_t_ms": after_cam["t_ms"],
        },
    )


def _eval_one_bad_args(rec: dict[str, Any]) -> dict[str, Any]:
    before = rec.get("before_read")
    attempt = rec.get("attempt_op")
    after = rec.get("after_read")

    if not _valid_read_envelope(before) or not _valid_read_envelope(after):
        return _criterion("INCONCLUSO", "bad_args_lecturas_invalidas")
    if (
        not isinstance(attempt, dict)
        or attempt.get("verb") != "camera.play"
        or not _is_finite(attempt.get("t_req_ms"))
        or not _is_finite(attempt.get("t_done_ms"))
        or attempt.get("status") not in ("done", "rejected", "error")
        or not isinstance(attempt.get("args"), dict)
    ):
        return _criterion("INCONCLUSO", "bad_args_attempt_invalido")

    t_bef = float(before["t_ms"])
    t_req = float(attempt["t_req_ms"])
    t_done = float(attempt["t_done_ms"])
    t_aft = float(after["t_ms"])
    if not (t_bef <= t_req <= t_done <= t_aft):
        return _criterion("INCONCLUSO", "bad_args_orden_tiempos_invalido")

    if before["status"] != "done" or not valid_cam_read(before.get("read")):
        return _criterion("INCONCLUSO", "bad_args_before_read_invalido")

    # Antitautología: verificar que los args enviados son realmente f2=1 e inválidos.
    args = attempt["args"]
    if not _is_int(args.get("f2")) or args["f2"] != 1:
        return _criterion("INCONCLUSO", "bad_args_sin_f2_1")
    if check_play_args(args) == "":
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
        return _criterion(
            "FALLA",
            f"after_read_fallo:{after['status']}",
            {"status": after["status"], "reason": after.get("reason")},
        )
    if not valid_cam_read(after.get("read")):
        return _criterion("INCONCLUSO", "bad_args_after_read_invalido")

    before_cam = before["read"]["cam"]
    after_cam = after["read"]["cam"]

    if before_cam["active"] == 0:
        if not _cam_idle(after_cam):
            return _criterion(
                "FALLA",
                "estado_cambiado_tras_bad_args",
                {"before_cam": before_cam, "after_cam": after_cam},
            )
    elif before_cam["playing"] == 0:
        if (
            after_cam["active"] != 1
            or after_cam["playing"] != 0
            or after_cam["cam_id"] != before_cam["cam_id"]
            or after_cam["t_ms"] != before_cam["t_ms"]
            or after_cam["dur_ms"] != before_cam["dur_ms"]
        ):
            return _criterion(
                "FALLA",
                "estado_cambiado_tras_bad_args",
                {"before_cam": before_cam, "after_cam": after_cam},
            )
        ref = {
            "x_m": before_cam["pose"][0] / 1000.0,
            "y_m": before_cam["pose"][1] / 1000.0,
            "z_m": before_cam["pose"][2] / 1000.0,
            "yaw_deg": before_cam["pose"][3] / 1000.0,
            "pitch_deg": before_cam["pose"][4] / 1000.0,
            "fov_deg": before_cam["pose"][5] / 1000.0,
        }
        errs = pose_errors(after_cam["pose"], ref)
        if (
            errs["pos_err_m"] >= CAM01_POS_TOL_M
            or errs["ori_err_deg"] >= CAM01_ANG_TOL_DEG
            or errs["fov_err_deg"] >= CAM01_ANG_TOL_DEG
        ):
            return _criterion(
                "FALLA",
                "pose_cambiada_tras_bad_args",
                {"errs": errs, "before_cam": before_cam, "after_cam": after_cam},
            )
    else:
        if (
            after_cam["active"] != 1
            or after_cam["cam_id"] != before_cam["cam_id"]
            or after_cam["dur_ms"] != before_cam["dur_ms"]
            or after_cam["t_ms"] < before_cam["t_ms"]
        ):
            return _criterion(
                "FALLA",
                "estado_cambiado_tras_bad_args",
                {"before_cam": before_cam, "after_cam": after_cam},
            )

    before_hud = rec.get("before_hud")
    after_hud = rec.get("after_hud")
    if before_hud is not None or after_hud is not None:
        if not _valid_hud_snapshot(before_hud, require_t_ms=False) or not _valid_hud_snapshot(
            after_hud, require_t_ms=False
        ):
            return _criterion("INCONCLUSO", "bad_args_hud_invalido")
        if _hud_state_tuple(before_hud) != _hud_state_tuple(after_hud):
            return _criterion(
                "FALLA",
                "hud_cambiado_tras_bad_args",
                {"before_hud": before_hud, "after_hud": after_hud},
            )

    return _criterion(
        "PASA",
        None,
        {"before_active": before_cam["active"], "before_cam_id": before_cam["cam_id"]},
    )


def _eval_neg_bad_args(run_dir: Path) -> dict[str, Any]:
    rows, err = _read_jsonl_objs(run_dir / "neg_bad_args.jsonl")
    if rows is None:
        return _criterion("INCONCLUSO", f"neg_bad_args:{err}")
    if not rows:
        return _criterion("INCONCLUSO", "neg_bad_args_vacio")

    parts = {f"case_{i}": _eval_one_bad_args(rec) for i, rec in enumerate(rows)}
    return _combine_subverdicts(parts)


# ---------------------------------------------------------------------------
# Punto de entrada público
# ---------------------------------------------------------------------------


def evaluate(run_dir: str | Path) -> dict[str, Any]:
    """Evalúa la carpeta de evidencia F4 y devuelve el veredicto estructurado."""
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

    criteria = {
        "cam02_path": _eval_cam02_path(root),
        "cam02_end": _eval_cam02_end(root),
        "cam02_release": _eval_cam02_release(root),
        "cam01_pose": _eval_cam01_pose(root),
        "hud_hidden": _eval_hud_hidden(root),
        "stop_restore": _eval_stop_restore(root),
        "view_restore": _eval_view_restore(root),
        "neg_busy": _eval_neg_busy(root),
        "neg_bad_args": _eval_neg_bad_args(root),
    }
    global_verdict = _aggregate_verdict([criteria[cid]["verdict"] for cid in CRITERIA_ORDER])
    return {
        "schema": SCHEMA_VERDICT,
        "verdict": global_verdict,
        "exit_code": EXIT_CODES[global_verdict],
        "criteria": criteria,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluador puro de evidencia F4 §7.")
    parser.add_argument("run_dir", help="Carpeta de evidencia de la corrida F4.")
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
