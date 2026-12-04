"""Pruebas unitarias del oráculo F4 §7 (`qa/f4_eval.py`).

Solo biblioteca estándar (`unittest`). Todas las fixtures sintéticas se construyen
en directorios temporales dentro de cada test. La expectativa analítica usada en
los tests se verifica mediante valores calculados a mano e interpolación
geodésica independiente en SO(3) (sin copiar la implementación de `f4_eval.py`).
"""

from __future__ import annotations

import copy
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

QA_DIR = Path(__file__).resolve().parents[1]
DEV_ROOT = QA_DIR.parent
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import f4_eval  # noqa: E402


# ---------------------------------------------------------------------------
# Matemática independiente (SO(3) matriz exponencial + Horner) para fixtures
# ---------------------------------------------------------------------------


def _rot_ypr_dayz(yaw_deg: float, pitch_deg: float) -> list[list[float]]:
    """Matriz 3x3 R = R_y(yaw) * R_x(-pitch) con columnas [right, up, forward]."""
    yr = math.radians(yaw_deg)
    pr = math.radians(pitch_deg)
    cy, sy = math.cos(yr), math.sin(yr)
    cp, sp = math.cos(pr), math.sin(pr)
    return [
        [cy, -sy * sp, sy * cp],
        [0.0, cp, sp],
        [-sy, -cy * sp, cy * cp],
    ]


def _mat_mul(a: list[list[float]], b: list[list[float]]) -> list[list[float]]:
    return [
        [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
        for i in range(3)
    ]


def _mat_t(a: list[list[float]]) -> list[list[float]]:
    return [[a[j][i] for j in range(3)] for i in range(3)]


def _so3_geodesic(ra: list[list[float]], rb: list[list[float]], u: float) -> list[list[float]]:
    """Geodésica en SO(3): R(u) = Ra * exp(u * log(Ra^T * Rb)) vía Rodrigues."""
    d = _mat_mul(_mat_t(ra), rb)
    tr = d[0][0] + d[1][1] + d[2][2]
    cos_a = max(-1.0, min(1.0, (tr - 1.0) * 0.5))
    alpha = math.acos(cos_a)
    if alpha < 1e-8:
        return ra
    inv = 1.0 / (2.0 * math.sin(alpha))
    kmat = [[(d[i][j] - d[j][i]) * inv for j in range(3)] for i in range(3)]
    k2 = _mat_mul(kmat, kmat)
    sa = math.sin(u * alpha)
    omc = 1.0 - math.cos(u * alpha)
    exp_m = [
        [(1.0 if i == j else 0.0) + sa * kmat[i][j] + omc * k2[i][j] for j in range(3)]
        for i in range(3)
    ]
    return _mat_mul(ra, exp_m)


def _independent_cam02_wire_pose(t_ms: int, surface_y: tuple[float, float, float]) -> list[int]:
    """Pose de cable [x_mm, y_mm, z_mm, yaw_mdeg, pitch_mdeg, fov_mdeg] independiente."""
    pts = [
        (6154.0, surface_y[0] + 2.1, 7610.0),
        (6168.0, surface_y[1] + 2.4, 7614.0),
        (6182.0, surface_y[2] + 1.9, 7620.0),
    ]
    yaws = (28.0, 8.0, -12.0)
    pitches = (-2.0, -3.0, -1.0)
    fovs = (42.0, 36.0, 30.0)

    if t_ms <= 0:
        pos = pts[0]
        yaw_deg, pitch_deg, fov_deg = yaws[0] % 360.0, pitches[0], fovs[0]
    elif t_ms >= 6000:
        pos = pts[2]
        yaw_deg, pitch_deg, fov_deg = yaws[2] % 360.0, pitches[2], fovs[2]
    else:
        if t_ms < 3000:
            k = 0
            u = t_ms / 3000.0
            p0, p1, p2, p3 = pts[0], pts[0], pts[1], pts[2]
        else:
            k = 1
            u = (t_ms - 3000) / 3000.0
            p0, p1, p2, p3 = pts[0], pts[1], pts[2], pts[2]
        coords = []
        for axis in range(3):
            a3 = -p0[axis] + 3.0 * p1[axis] - 3.0 * p2[axis] + p3[axis]
            a2 = 2.0 * p0[axis] - 5.0 * p1[axis] + 4.0 * p2[axis] - p3[axis]
            a1 = -p0[axis] + p2[axis]
            a0 = 2.0 * p1[axis]
            coords.append(0.5 * (((a3 * u + a2) * u + a1) * u + a0))
        pos = (coords[0], coords[1], coords[2])
        rmat = _so3_geodesic(_rot_ypr_dayz(yaws[k], pitches[k]), _rot_ypr_dayz(yaws[k + 1], pitches[k + 1]), u)
        fx, fy, fz = rmat[0][2], rmat[1][2], rmat[2][2]
        yaw_deg = math.degrees(math.atan2(fx, fz)) % 360.0
        pitch_deg = math.degrees(math.asin(max(-1.0, min(1.0, fy))))
        fov_deg = fovs[k] + (fovs[k + 1] - fovs[k]) * u

    yaw_mdeg = round(yaw_deg * 1000.0) % 360000
    return [
        round(pos[0] * 1000.0),
        round(pos[1] * 1000.0),
        round(pos[2] * 1000.0),
        yaw_mdeg,
        round(pitch_deg * 1000.0),
        round(fov_deg * 1000.0),
    ]


# ---------------------------------------------------------------------------
# Constructores de fixtures sintéticas
# ---------------------------------------------------------------------------


DEFAULT_SY_CAM01 = 312.45
DEFAULT_SY_CAM02 = (304.12, 305.80, 307.05)
DEFAULT_PLAYER_POS = (12968.0, 6.0, 8100.0)
DEFAULT_PLAYER_VIEW_OFFSET = (0.0, 1.7, 0.0)


def _wire_pose_to_pos_dir(pose: list[int]) -> tuple[list[float], list[float]]:
    pos = [round(pose[0] / 1000.0, 4), round(pose[1] / 1000.0, 4), round(pose[2] / 1000.0, 4)]
    yaw_r = math.radians(pose[3] / 1000.0)
    pitch_r = math.radians(pose[4] / 1000.0)
    cp = math.cos(pitch_r)
    vdir = [
        round(cp * math.sin(yaw_r), 6),
        round(math.sin(pitch_r), 6),
        round(cp * math.cos(yaw_r), 6),
    ]
    return pos, vdir


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    path.write_text(text, encoding="utf-8", newline="\n")


def _build_valid_run(
    root: Path,
    *,
    sy_cam01: float = DEFAULT_SY_CAM01,
    sy_cam02: tuple[float, float, float] = DEFAULT_SY_CAM02,
    cam02_step_ms: int = 100,
    cam02_end_elapsed_ms: float = 6050.0,
    cam02_release_latency_ms: float = 100.0,
    cam02_to_cam01_gap_ms: float = 250.0,
    pre_hud: dict[str, Any] | None = None,
    stop_restore_latency_ms: float = 120.0,
    player_pos_m: tuple[float, float, float] = DEFAULT_PLAYER_POS,
    player_view_offset_m: tuple[float, float, float] = DEFAULT_PLAYER_VIEW_OFFSET,
    view_return_after_cam02_ms: float = 100.0,
    view_return_after_stop_ms: float = 100.0,
) -> dict[str, Any]:
    """Escribe una carpeta de evidencia F4 (R3) completamente válida que debe dar PASA."""
    manifest = {
        "schema": "dsbx-f4-evidence/1",
        "git_head": "a" * 40,
        "git_dirty": False,
        "build": "diag",
        "dayz_version": "1.30.164200",
        "pbo_sha256": {"core": "b" * 64, "qa_probe": "c" * 64},
        "mods": {
            "server": "@DayZSandbox",
            "client": "@DayZSandbox;@DayZSandbox_QA",
        },
        "started_utc": "2026-12-02T00:00:00Z",
        "t0_ms": 0.0,
        "t0_wall": "00:00:00.000",
    }
    _write_json(root / "manifest.json", manifest)

    surface_y = {
        "map": "chernarusplus",
        "cam-01": [{"k": 0, "x_m": 6110.0, "z_m": 7580.0, "surface_y_m": sy_cam01}],
        "cam-02": [
            {"k": 0, "x_m": 6154.0, "z_m": 7610.0, "surface_y_m": sy_cam02[0]},
            {"k": 1, "x_m": 6168.0, "z_m": 7614.0, "surface_y_m": sy_cam02[1]},
            {"k": 2, "x_m": 6182.0, "z_m": 7620.0, "surface_y_m": sy_cam02[2]},
        ],
    }
    _write_json(root / "surface_y.json", surface_y)

    base_pre_hud = (
        dict(pre_hud)
        if pre_hud is not None
        else {
            "t_ms": 9900.0,
            "hud_visible": True,
            "quickbar_visible": True,
            "hud_flags_mask": 0,
            "aux_vis_mask": 127,
        }
    )

    t_start = 10020.0
    pose_0 = _independent_cam02_wire_pose(0, sy_cam02)
    cam02_play = {
        "t_req_ms": 10000.0,
        "t_start_ms": t_start,
        "t_done_ms": 10045.0,
        "op_id": "rd-1",
        "verb": "camera.play",
        "doc_id": "d-7c19e2a4",
        "cam_id": "cam-02",
        "args": copy.deepcopy(f4_eval.CAM02_WIRE_ARGS),
        "status": "done",
        "reason": None,
        "read": {
            "cam": {
                "active": 1,
                "playing": 1,
                "cam_id": "cam-02",
                "t_ms": 0,
                "dur_ms": 6000,
                "pose": pose_0,
                "mode": "path",
                "ground_mm": 0,
                "mark_seq": 0,
                "marks": [],
            }
        },
    }
    _write_json(root / "cam02_play.json", cam02_play)

    # Escala el reloj de pared linealmente para que el fin (suelta automática) caiga en cam02_end_elapsed_ms.
    scale = cam02_end_elapsed_ms / 6000.0
    ppos = [float(player_pos_m[0]), float(player_pos_m[1]), float(player_pos_m[2])]
    pview = [
        round(ppos[0] + player_view_offset_m[0], 4),
        round(ppos[1] + player_view_offset_m[1], 4),
        round(ppos[2] + player_view_offset_m[2], 4),
    ]
    pdir = [0.0, 0.0, 1.0]

    cam02_samples: list[dict[str, Any]] = []
    hud_samples: list[dict[str, Any]] = [
        {
            "t_ms": float(base_pre_hud["t_ms"]),
            "cam_active": 0,
            "cam_id": "",
            "hud_visible": bool(base_pre_hud["hud_visible"]),
            "quickbar_visible": bool(base_pre_hud["quickbar_visible"]),
            "hud_flags_mask": int(base_pre_hud["hud_flags_mask"]),
            "aux_vis_mask": int(base_pre_hud["aux_vis_mask"]),
            "control_disabled": False,
        }
    ]
    view_samples: list[dict[str, Any]] = [
        {
            "t_ms": float(base_pre_hud["t_ms"]),
            "view_pos_m": list(pview),
            "view_dir": list(pdir),
            "player_pos_m": list(ppos),
            "menu_open": False,
            "cam_active": 0,
            "cam_id": "",
        }
    ]
    frame = 0
    for cam_t in range(0, 6000, cam02_step_ms):
        t_wall = t_start + cam_t * scale
        pose = _independent_cam02_wire_pose(cam_t, sy_cam02)
        vpos, vdir = _wire_pose_to_pos_dir(pose)
        cam02_samples.append(
            {
                "t_ms": round(t_wall, 3),
                "source": "client_frame_log",
                "frame": frame,
                "read": {
                    "cam": {
                        "active": 1,
                        "playing": 1,
                        "cam_id": "cam-02",
                        "t_ms": cam_t,
                        "dur_ms": 6000,
                        "pose": pose,
                        "mode": "path",
                        "ground_mm": 0,
                        "mark_seq": 0,
                        "marks": [],
                    }
                },
            }
        )
        hud_samples.append(
            {
                "t_ms": round(t_wall, 3),
                "cam_active": 1,
                "cam_id": "cam-02",
                "hud_visible": False,
                "quickbar_visible": False,
                "hud_flags_mask": 391,
                "aux_vis_mask": 0,
                "control_disabled": True,
            }
        )
        view_samples.append(
            {
                "t_ms": round(t_wall, 3),
                "view_pos_m": vpos,
                "view_dir": vdir,
                "player_pos_m": list(ppos),
                "menu_open": False,
                "cam_active": 1,
                "cam_id": "cam-02",
            }
        )
        frame += 1

    # R2 (brief §10): al acabar cam-02, Tick llama a Stop() -> primera lectura inactiva (ZERO_CAM).
    t_end_wall = t_start + cam02_end_elapsed_ms
    cam02_samples.append(
        {
            "t_ms": round(t_end_wall, 3),
            "source": "client_hud_log",
            "frame": frame,
            "read": {"cam": copy.deepcopy(f4_eval.ZERO_CAM)},
        }
    )
    _write_jsonl(root / "cam02_samples.jsonl", cam02_samples)

    # Muestras kind=hud sin cámara activa tras el fin de cam-02 (antes de cam-01).
    if cam02_release_latency_ms > 200.0:
        hud_samples.append(
            {
                "t_ms": round(t_end_wall + 100.0, 3),
                "cam_active": 0,
                "cam_id": "",
                "hud_visible": bool(base_pre_hud["hud_visible"]),
                "quickbar_visible": bool(base_pre_hud["quickbar_visible"]),
                "hud_flags_mask": int(base_pre_hud["hud_flags_mask"]),
                "aux_vis_mask": int(base_pre_hud["aux_vis_mask"]),
                "control_disabled": True,
            }
        )
    t_rel_ok = t_end_wall + cam02_release_latency_ms
    for dt in (0.0, 100.0):
        hud_samples.append(
            {
                "t_ms": round(t_rel_ok + dt, 3),
                "cam_active": 0,
                "cam_id": "",
                "hud_visible": bool(base_pre_hud["hud_visible"]),
                "quickbar_visible": bool(base_pre_hud["quickbar_visible"]),
                "hud_flags_mask": int(base_pre_hud["hud_flags_mask"]),
                "aux_vis_mask": int(base_pre_hud["aux_vis_mask"]),
                "control_disabled": False,
            }
        )

    # cam-01 pose fija con D1 aplicada (sigue activa hasta stop)
    t_cam01 = t_rel_ok + cam02_to_cam01_gap_ms
    cam02_end_vpos, cam02_end_vdir = _wire_pose_to_pos_dir(
        _independent_cam02_wire_pose(6000, sy_cam02)
    )
    dt_v = 100.0
    while t_end_wall + dt_v < t_cam01:
        if dt_v < view_return_after_cam02_ms:
            vp, vd = list(cam02_end_vpos), list(cam02_end_vdir)
        else:
            vp, vd = list(pview), list(pdir)
        view_samples.append(
            {
                "t_ms": round(t_end_wall + dt_v, 3),
                "view_pos_m": vp,
                "view_dir": vd,
                "player_pos_m": list(ppos),
                "menu_open": False,
                "cam_active": 0,
                "cam_id": "",
            }
        )
        dt_v += 100.0

    cam01_pose_wire = [6110000, round((sy_cam01 + 12.0) * 1000.0), 7580000, 48000, -9000, 52000]
    cam01_vpos, cam01_vdir = _wire_pose_to_pos_dir(cam01_pose_wire)
    cam01_read_obj = {
        "cam": {
            "active": 1,
            "playing": 0,
            "cam_id": "cam-01",
            "t_ms": 0,
            "dur_ms": 0,
            "pose": cam01_pose_wire,
            "mode": "path",
            "ground_mm": 0,
            "mark_seq": 0,
            "marks": [],
        }
    }
    cam01_play = {
        "play_op": {
            "t_req_ms": t_cam01,
            "t_done_ms": t_cam01 + 35.0,
            "op_id": "rd-3",
            "verb": "camera.play",
            "doc_id": "d-7c19e2a4",
            "cam_id": "cam-01",
            "args": copy.deepcopy(f4_eval.CAM01_WIRE_ARGS),
            "status": "done",
            "reason": None,
            "read": copy.deepcopy(cam01_read_obj),
        },
        "read_op": {
            "t_req_ms": t_cam01 + 80.0,
            "t_done_ms": t_cam01 + 110.0,
            "op_id": "rd-4",
            "verb": "camera.read",
            "status": "done",
            "reason": None,
            "read": copy.deepcopy(cam01_read_obj),
        },
    }
    _write_json(root / "cam01_play.json", cam01_play)

    # Muestras de HUD y vista durante cam-01 (manteniendo hueco <= 250 ms dentro del tramo cam-01)
    for dt in (0.0, 100.0, 200.0):
        hud_samples.append(
            {
                "t_ms": round(t_cam01 + dt, 3),
                "cam_active": 1,
                "cam_id": "cam-01",
                "hud_visible": False,
                "quickbar_visible": False,
                "hud_flags_mask": 391,
                "aux_vis_mask": 0,
                "control_disabled": True,
            }
        )
        view_samples.append(
            {
                "t_ms": round(t_cam01 + dt, 3),
                "view_pos_m": list(cam01_vpos),
                "view_dir": list(cam01_vdir),
                "player_pos_m": list(ppos),
                "menu_open": False,
                "cam_active": 1,
                "cam_id": "cam-01",
            }
        )

    # stop_restore (sobre cam-01)
    t_stop_req = t_cam01 + 350.0
    post_stop_end_ms = (
        1400.0 if view_return_after_stop_ms >= 5000.0 else max(1200.0, view_return_after_stop_ms + 200.0)
    )
    for step_i in range(1, int(post_stop_end_ms // 100) + 1):
        dt = step_i * 100.0
        if dt < view_return_after_stop_ms:
            vp, vd = list(cam01_vpos), list(cam01_vdir)
        else:
            vp, vd = list(pview), list(pdir)
        view_samples.append(
            {
                "t_ms": round(t_stop_req + dt, 3),
                "view_pos_m": vp,
                "view_dir": vd,
                "player_pos_m": list(ppos),
                "menu_open": False,
                "cam_active": 0,
                "cam_id": "",
            }
        )
    _write_jsonl(root / "view_samples.jsonl", view_samples)
    post_hud = dict(base_pre_hud, t_ms=round(t_stop_req + stop_restore_latency_ms + 20.0, 3))
    hud_samples.append(
        {
            "t_ms": float(post_hud["t_ms"]),
            "cam_active": 0,
            "cam_id": "",
            "hud_visible": bool(post_hud["hud_visible"]),
            "quickbar_visible": bool(post_hud["quickbar_visible"]),
            "hud_flags_mask": int(post_hud["hud_flags_mask"]),
            "aux_vis_mask": int(post_hud["aux_vis_mask"]),
            "control_disabled": False,
        }
    )
    _write_jsonl(root / "hud_samples.jsonl", hud_samples)

    stop_restore = {
        "pre_play_hud": base_pre_hud,
        "during_cam_control": {"t_ms": round(t_cam01 + 50.0, 3), "control_disabled": True},
        "stop_op": {
            "t_req_ms": t_stop_req,
            "t_done_ms": t_stop_req + 40.0,
            "op_id": "rd-5",
            "verb": "camera.stop",
            "status": "done",
            "reason": None,
            "read": {"cam": copy.deepcopy(f4_eval.ZERO_CAM)},
        },
        "control_restored": {
            "restored": True,
            "t_ms": t_stop_req + stop_restore_latency_ms,
            "method": "uapi_enabled_check",
        },
        "post_stop_hud": post_hud,
    }
    _write_json(root / "stop_restore.json", stop_restore)

    # neg_busy (durante cam-02 en curso)
    neg_busy = {
        "before_read": {
            "t_ms": t_start + 1500.0,
            "verb": "camera.read",
            "status": "done",
            "read": {
                "cam": {
                    "active": 1,
                    "playing": 1,
                    "cam_id": "cam-02",
                    "t_ms": 1500,
                    "dur_ms": 6000,
                    "pose": _independent_cam02_wire_pose(1500, sy_cam02),
                    "mode": "path",
                    "ground_mm": 0,
                    "mark_seq": 0,
                    "marks": [],
                }
            },
        },
        "attempt_op": {
            "t_req_ms": t_start + 1550.0,
            "t_done_ms": t_start + 1590.0,
            "op_id": "rd-2",
            "verb": "camera.play",
            "attempted_cam_id": "cam-01",
            "status": "rejected",
            "reason": "busy",
            "read": {},
        },
        "after_read": {
            "t_ms": t_start + 1650.0,
            "verb": "camera.read",
            "status": "done",
            "read": {
                "cam": {
                    "active": 1,
                    "playing": 1,
                    "cam_id": "cam-02",
                    "t_ms": 1650,
                    "dur_ms": 6000,
                    "pose": _independent_cam02_wire_pose(1650, sy_cam02),
                    "mode": "path",
                    "ground_mm": 0,
                    "mark_seq": 0,
                    "marks": [],
                }
            },
        },
    }
    _write_json(root / "neg_busy.json", neg_busy)

    # neg_bad_args (tras stop, cámara inactiva, con c_t_ms[0] != 0)
    t_bad = t_stop_req + 1000.0
    neg_bad_args = [
        {
            "before_read": {
                "t_ms": t_bad,
                "verb": "camera.read",
                "status": "done",
                "read": {"cam": copy.deepcopy(f4_eval.ZERO_CAM)},
            },
            "attempt_op": {
                "t_req_ms": t_bad + 50.0,
                "t_done_ms": t_bad + 85.0,
                "op_id": "rd-6",
                "verb": "camera.play",
                "args": {
                    "f2": 1,
                    "cam_id": "cam-bad",
                    "c_t_ms": [100],
                    "c_x_mm": [6110000],
                    "c_y_mm": [12000],
                    "c_z_mm": [7580000],
                    "c_yaw_mdeg": [48000],
                    "c_pitch_mdeg": [-9000],
                    "c_fov_mdeg": [52000],
                    "c_focus_mm": [70000],
                },
                "status": "rejected",
                "reason": "bad_args",
                "read": {},
            },
            "after_read": {
                "t_ms": t_bad + 130.0,
                "verb": "camera.read",
                "status": "done",
                "read": {"cam": copy.deepcopy(f4_eval.ZERO_CAM)},
            },
        }
    ]
    _write_jsonl(root / "neg_bad_args.jsonl", neg_bad_args)

    return {
        "manifest": manifest,
        "surface_y": surface_y,
        "cam02_play": cam02_play,
        "cam02_samples": cam02_samples,
        "cam01_play": cam01_play,
        "hud_samples": hud_samples,
        "stop_restore": stop_restore,
        "view_samples": view_samples,
        "neg_busy": neg_busy,
        "neg_bad_args": neg_bad_args,
    }


# ---------------------------------------------------------------------------
# Tests de matemática analítica con valores calculados a mano
# ---------------------------------------------------------------------------


class TestAnalyticalExpectationHandCalculated(unittest.TestCase):
    """Comprueba la expectativa analítica de §4.2 frente a valores calculados a mano."""

    def test_cam02_catmull_rom_and_fov_hand_calculated_flat_terrain(self) -> None:
        # Cálculo manual para cam-02 con SurfaceY = [300.0, 300.0, 300.0]:
        # K0 = (6154, 302.1, 7610), K1 = (6168, 302.4, 7614), K2 = (6182, 301.9, 7620)
        # En t=1500 ms (tramo 0, u=0.5, P_{-1}=K0): p = 0.5*K0 + 0.5625*K1 - 0.0625*K2
        #   x = 0.5*6154 + 0.5625*6168 - 0.0625*6182 = 6160.125
        #   y = 0.5*302.1 + 0.5625*302.4 - 0.0625*301.9 = 302.28125
        #   z = 0.5*7610 + 0.5625*7614 - 0.0625*7620 = 7611.625
        #   fov = (42 + 36) / 2 = 39.0
        # En t=4500 ms (tramo 1, u=0.5, P_3=K2): p = -0.0625*K0 + 0.5625*K1 + 0.5*K2
        #   x = -0.0625*6154 + 0.5625*6168 + 0.5*6182 = 6175.875
        #   y = -0.0625*302.1 + 0.5625*302.4 + 0.5*301.9 = 302.16875
        #   z = -0.0625*7610 + 0.5625*7614 + 0.5*7620 = 7617.25
        #   fov = (36 + 30) / 2 = 33.0
        sy = [300.0, 300.0, 300.0]

        p_mid0 = f4_eval.expected_pose_at(f4_eval.CAM02_KEYS, sy, 1500.0)
        self.assertAlmostEqual(p_mid0["x_m"], 6160.125, places=6)
        self.assertAlmostEqual(p_mid0["y_m"], 302.28125, places=6)
        self.assertAlmostEqual(p_mid0["z_m"], 7611.625, places=6)
        self.assertAlmostEqual(p_mid0["fov_deg"], 39.0, places=6)
        # Orientación entre (28°, -2°) y (8°, -3°): muy próxima a (18°, -2.54°)
        self.assertLess(f4_eval.dir_angle_deg(p_mid0["yaw_deg"], p_mid0["pitch_deg"], 18.0, -2.5), 0.1)

        p_mid1 = f4_eval.expected_pose_at(f4_eval.CAM02_KEYS, sy, 4500.0)
        self.assertAlmostEqual(p_mid1["x_m"], 6175.875, places=6)
        self.assertAlmostEqual(p_mid1["y_m"], 302.16875, places=6)
        self.assertAlmostEqual(p_mid1["z_m"], 7617.25, places=6)
        self.assertAlmostEqual(p_mid1["fov_deg"], 33.0, places=6)
        # Orientación por arco corto entre 8° y 348° (-12°) pasa por ~358°, NO por 178°
        self.assertLess(f4_eval.dir_angle_deg(p_mid1["yaw_deg"], p_mid1["pitch_deg"], 358.0, -2.0), 0.1)

    def test_d1_applied_before_catmull_rom_hand_calculated_sloped_terrain(self) -> None:
        # SurfaceY = [300.0, 304.0, 312.0] => y_abs = [302.1, 306.4, 313.9]
        # t=1500 ms: 0.5*302.1 + 0.5625*306.4 - 0.0625*313.9 = 303.78125
        # t=4500 ms: -0.0625*302.1 + 0.5625*306.4 + 0.5*313.9 = 310.41875
        sy = [300.0, 304.0, 312.0]
        p1500 = f4_eval.expected_pose_at(f4_eval.CAM02_KEYS, sy, 1500.0)
        p4500 = f4_eval.expected_pose_at(f4_eval.CAM02_KEYS, sy, 4500.0)
        self.assertAlmostEqual(p1500["y_m"], 303.78125, places=6)
        self.assertAlmostEqual(p4500["y_m"], 310.41875, places=6)

    def test_slerp_short_arc_wraparound_and_linear_two_keys_hand_calculated(self) -> None:
        # 2 claves (posición lineal, slerp puro en yaw cruzando 0°/360°):
        # K0=(100, 10+50=60, 200, yaw=350°, pitch=0°, fov=40°)
        # K1=(120, 20+50=70, 240, yaw=10°,  pitch=0°, fov=60°)
        keys = (
            {"t": 0.0, "x": 100.0, "y": 10.0, "z": 200.0, "yaw": 350.0, "pitch": 0.0, "fov": 40.0, "focus": 10.0},
            {"t": 2.0, "x": 120.0, "y": 20.0, "z": 240.0, "yaw": 10.0, "pitch": 0.0, "fov": 60.0, "focus": 10.0},
        )
        sy = [50.0, 50.0]

        p25 = f4_eval.expected_pose_at(keys, sy, 500.0)
        self.assertAlmostEqual(p25["x_m"], 105.0, places=6)
        self.assertAlmostEqual(p25["y_m"], 62.5, places=6)
        self.assertAlmostEqual(p25["z_m"], 210.0, places=6)
        self.assertAlmostEqual(p25["fov_deg"], 45.0, places=6)
        self.assertLess(f4_eval.dir_angle_deg(p25["yaw_deg"], p25["pitch_deg"], 355.0, 0.0), 1e-6)

        p50 = f4_eval.expected_pose_at(keys, sy, 1000.0)
        self.assertLess(f4_eval.dir_angle_deg(p50["yaw_deg"], p50["pitch_deg"], 0.0, 0.0), 1e-6)

        p75 = f4_eval.expected_pose_at(keys, sy, 1500.0)
        self.assertLess(f4_eval.dir_angle_deg(p75["yaw_deg"], p75["pitch_deg"], 5.0, 0.0), 1e-6)

    def test_pure_pitch_slerp_hand_calculated(self) -> None:
        keys = (
            {"t": 0.0, "x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0, "pitch": 0.0, "fov": 50.0, "focus": 5.0},
            {"t": 2.0, "x": 0.0, "y": 0.0, "z": 0.0, "yaw": 0.0, "pitch": 60.0, "fov": 50.0, "focus": 5.0},
        )
        p50 = f4_eval.expected_pose_at(keys, [0.0, 0.0], 1000.0)
        self.assertAlmostEqual(p50["pitch_deg"], 30.0, places=6)
        self.assertLess(f4_eval.dir_angle_deg(p50["yaw_deg"], p50["pitch_deg"], 0.0, 30.0), 1e-6)


# ---------------------------------------------------------------------------
# Tests end-to-end del evaluador por criterio
# ---------------------------------------------------------------------------


class TestF4Eval(unittest.TestCase):
    def _make_run(self, **kwargs: Any) -> tuple[tempfile.TemporaryDirectory[str], Path, dict[str, Any]]:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        data = _build_valid_run(root, **kwargs)
        return td, root, data

    # --- Global PASA y sin efectos secundarios ---

    def test_full_valid_run_passes_and_is_pure(self) -> None:
        _, root, _ = self._make_run()
        before_files = sorted(p.name for p in root.iterdir())
        res = f4_eval.evaluate(root)
        after_files = sorted(p.name for p in root.iterdir())
        self.assertEqual(before_files, after_files)
        self.assertEqual(res["schema"], f4_eval.SCHEMA_VERDICT)
        self.assertEqual(res["verdict"], "PASA", res)
        self.assertEqual(res["exit_code"], 0)
        for cid in f4_eval.CRITERIA_ORDER:
            self.assertEqual(res["criteria"][cid]["verdict"], "PASA", (cid, res["criteria"][cid]))

    # --- Manifest ---

    def test_manifest_missing_or_dirty_or_non_diag_makes_all_inconcluso(self) -> None:
        _, root, data = self._make_run()
        (root / "manifest.json").unlink()
        res = f4_eval.evaluate(root)
        self.assertEqual((res["verdict"], res["exit_code"]), ("INCONCLUSO", 2))
        self.assertTrue(all(c["verdict"] == "INCONCLUSO" for c in res["criteria"].values()))

        # git_dirty = True
        m_dirty = copy.deepcopy(data["manifest"])
        m_dirty["git_dirty"] = True
        _write_json(root / "manifest.json", m_dirty)
        res_dirty = f4_eval.evaluate(root)
        self.assertEqual(res_dirty["verdict"], "INCONCLUSO")
        self.assertEqual(res_dirty["criteria"]["cam02_path"]["reason"], "git_dirty")

        # build = "retail" (F4 §7 exige DayZDiag)
        m_retail = copy.deepcopy(data["manifest"])
        m_retail["build"] = "retail"
        _write_json(root / "manifest.json", m_retail)
        res_retail = f4_eval.evaluate(root)
        self.assertEqual(res_retail["verdict"], "INCONCLUSO")
        self.assertEqual(res_retail["criteria"]["cam02_path"]["reason"], "manifest_build_no_diag")

        # falta DayZSandbox en -mod= del cliente
        m_nomod = copy.deepcopy(data["manifest"])
        m_nomod["mods"]["client"] = "@CF;@DayZSandbox_QA"
        _write_json(root / "manifest.json", m_nomod)
        res_nomod = f4_eval.evaluate(root)
        self.assertEqual(res_nomod["verdict"], "INCONCLUSO")
        self.assertEqual(res_nomod["criteria"]["cam02_path"]["reason"], "manifest_mod_sin_core:client")

    # --- Criterio 1: cam02_path ---

    def test_cam02_path_fails_on_0_6m_deviation_in_one_sample(self) -> None:
        _, root, data = self._make_run()
        samples = copy.deepcopy(data["cam02_samples"])
        samples[15]["read"]["cam"]["pose"][0] += 600  # +0.6 m en X en t=1500 ms
        _write_jsonl(root / "cam02_samples.jsonl", samples)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["exit_code"], 1)

    def test_cam02_path_fails_on_linear_position_instead_of_catmull_rom(self) -> None:
        # En t=1500 ms (u=0.5), lineal da x=6161.0 mientras Catmull-Rom da 6160.125 (error 0.875 m > 0.5 m).
        _, root, data = self._make_run(sy_cam02=(300.0, 300.0, 300.0))
        samples = copy.deepcopy(data["cam02_samples"])
        samples[15]["read"]["cam"]["pose"][0] = 6161000
        _write_jsonl(root / "cam02_samples.jsonl", samples)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")

    def test_cam02_path_fails_on_0_6deg_orientation_or_fov_deviation(self) -> None:
        _, root, data = self._make_run()
        samples = copy.deepcopy(data["cam02_samples"])
        samples[20]["read"]["cam"]["pose"][3] = (samples[20]["read"]["cam"]["pose"][3] + 600) % 360000
        _write_jsonl(root / "cam02_samples.jsonl", samples)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam02_path"]["reason"], "desvio_orientacion_cam02")

        # Desvío de FOV de 0.6°
        samples2 = copy.deepcopy(data["cam02_samples"])
        samples2[20]["read"]["cam"]["pose"][5] += 600
        _write_jsonl(root / "cam02_samples.jsonl", samples2)
        res2 = f4_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res2["criteria"]["cam02_path"]["reason"], "desvio_fov_cam02")

    def test_cam02_path_fails_if_d1_missing_or_cam_t_goes_backwards(self) -> None:
        _, root, data = self._make_run()
        samples = copy.deepcopy(data["cam02_samples"])
        samples[5]["read"]["cam"]["pose"][1] = 2200  # altura sin SurfaceY
        _write_jsonl(root / "cam02_samples.jsonl", samples)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")

        samples2 = copy.deepcopy(data["cam02_samples"])
        samples2[10]["read"]["cam"]["t_ms"] = samples2[9]["read"]["cam"]["t_ms"] - 50
        _write_jsonl(root / "cam02_samples.jsonl", samples2)
        res2 = f4_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res2["criteria"]["cam02_path"]["reason"], "cam_t_ms_retrocede")

    def test_cam02_path_inconcluso_on_insufficient_samples_or_large_gap_or_missing_surface_y(self) -> None:
        # Pocas muestras (11 muestras cada 600 ms -> < 30 muestras)
        _, root, _ = self._make_run(cam02_step_ms=600)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["cam02_path"]["reason"], "muestras_insuficientes")
        self.assertEqual(res["verdict"], "INCONCLUSO")

        # Suficientes muestras (>= 30) pero con un hueco de 400 ms (> 250 ms)
        _, root2, data2 = self._make_run(cam02_step_ms=100)
        gapped = [s for s in data2["cam02_samples"] if s["read"]["cam"]["t_ms"] not in (2100, 2200, 2300)]
        _write_jsonl(root2 / "cam02_samples.jsonl", gapped)
        res2 = f4_eval.evaluate(root2)
        self.assertEqual(res2["criteria"]["cam02_path"]["verdict"], "INCONCLUSO")
        self.assertEqual(res2["criteria"]["cam02_path"]["reason"], "hueco_cam_t_ms_excedido")

        # Ausencia de surface_y.json
        _, root3, _ = self._make_run()
        (root3 / "surface_y.json").unlink()
        res3 = f4_eval.evaluate(root3)
        self.assertEqual(res3["criteria"]["cam02_path"]["verdict"], "INCONCLUSO")
        self.assertEqual(res3["criteria"]["cam01_pose"]["verdict"], "INCONCLUSO")

    def test_cam02_path_falla_beats_inconcluso_when_deviation_observed_early(self) -> None:
        _, root, data = self._make_run()
        short_bad = copy.deepcopy(data["cam02_samples"][:5])
        short_bad[2]["read"]["cam"]["pose"][0] += 700
        _write_jsonl(root / "cam02_samples.jsonl", short_bad)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")

    def test_cam02_path_ignores_inactive_rows_and_does_not_count_them_for_coverage(self) -> None:
        _, root, data = self._make_run()
        samples = copy.deepcopy(data["cam02_samples"])
        # Añadir múltiples lecturas inactivas (ZERO_CAM) tras la suelta no debe romper cam02_path.
        last_t = samples[-1]["t_ms"]
        for k in range(1, 5):
            samples.append(
                {
                    "t_ms": round(last_t + k * 100.0, 3),
                    "source": "client_hud_log",
                    "frame": samples[-1]["frame"] + k,
                    "read": {"cam": copy.deepcopy(f4_eval.ZERO_CAM)},
                }
            )
        _write_jsonl(root / "cam02_samples.jsonl", samples)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "PASA")
        self.assertEqual(res["criteria"]["cam02_path"]["metrics"]["samples_n"], 60)

        # Rellenar con 35 muestras inactivas sobre solo 10 activas sigue siendo INCONCLUSO.
        _, root2, data2 = self._make_run(cam02_step_ms=600)
        padded = copy.deepcopy(data2["cam02_samples"])
        t0 = padded[-1]["t_ms"]
        for k in range(1, 36):
            padded.append(
                {
                    "t_ms": round(t0 + k * 50.0, 3),
                    "source": "client_hud_log",
                    "frame": padded[-1]["frame"] + k,
                    "read": {"cam": copy.deepcopy(f4_eval.ZERO_CAM)},
                }
            )
        _write_jsonl(root2 / "cam02_samples.jsonl", padded)
        res2 = f4_eval.evaluate(root2)
        self.assertEqual(res2["criteria"]["cam02_path"]["verdict"], "INCONCLUSO")
        self.assertEqual(res2["criteria"]["cam02_path"]["reason"], "muestras_insuficientes")

    def test_cam02_path_admits_first_frame_player_view_lag_and_reports_metrics(self) -> None:
        _, root, data = self._make_run()
        player_view_pose = [
            round(DEFAULT_PLAYER_POS[0] * 1000),
            round((DEFAULT_PLAYER_POS[1] + 1.7) * 1000),
            round(DEFAULT_PLAYER_POS[2] * 1000),
            5,
            0,
            41960,
        ]
        # Caso real (2026-12-02 18:48): primera muestra activa a cam_t=20 ms con la vista del jugador;
        # view_samples no tiene fila en ese mismo frame sino en el siguiente (~100 ms después, <= 250 ms).
        samples = copy.deepcopy(data["cam02_samples"])
        samples[0]["read"]["cam"]["t_ms"] = 20
        samples[0]["read"]["cam"]["pose"] = list(player_view_pose)
        _write_jsonl(root / "cam02_samples.jsonl", samples)

        vs = [r for r in data["view_samples"] if r["t_ms"] != samples[0]["t_ms"]]
        _write_jsonl(root / "view_samples.jsonl", vs)

        res = f4_eval.evaluate(root)
        self.assertEqual(res["verdict"], "PASA", res)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "PASA")
        self.assertEqual(res["criteria"]["view_restore"]["verdict"], "PASA")
        metrics = res["criteria"]["cam02_path"]["metrics"]
        self.assertIn("first_frame_view_lag", metrics)
        lag = metrics["first_frame_view_lag"]
        self.assertEqual(lag["sample_idx"], 0)
        self.assertEqual(lag["cam_t_ms"], 20)
        self.assertGreater(lag["pos_err_m"], 6000.0)
        self.assertGreater(lag["ori_err_deg"], 20.0)
        self.assertAlmostEqual(lag["dist_to_player_m"], 1.7, places=3)
        self.assertLessEqual(lag["view_time_delta_ms"], f4_eval.CAM02_FIRST_FRAME_VIEW_MATCH_MAX_MS)
        # Cobertura del inicio y conteo de muestras medidos desde la primera muestra que cumple.
        self.assertEqual(metrics["first_cam_t_ms"], 100)
        self.assertEqual(metrics["samples_n"], 59)

        # Frontera cam_t = 100 ms: admitida (con segunda muestra en cam_t = 150 ms).
        samples_100 = copy.deepcopy(data["cam02_samples"])
        samples_100[0]["read"]["cam"]["t_ms"] = 100
        samples_100[0]["read"]["cam"]["pose"] = list(player_view_pose)
        samples_100[1]["read"]["cam"]["t_ms"] = 150
        samples_100[1]["read"]["cam"]["pose"] = _independent_cam02_wire_pose(150, DEFAULT_SY_CAM02)
        _write_jsonl(root / "cam02_samples.jsonl", samples_100)
        res_100 = f4_eval.evaluate(root)
        self.assertEqual(res_100["criteria"]["cam02_path"]["verdict"], "PASA")
        self.assertEqual(res_100["criteria"]["cam02_path"]["metrics"]["first_cam_t_ms"], 150)

        # Frontera cam_t = 101 ms (> 100 ms): NO admitida -> FALLA.
        samples_101 = copy.deepcopy(samples_100)
        samples_101[0]["read"]["cam"]["t_ms"] = 101
        _write_jsonl(root / "cam02_samples.jsonl", samples_101)
        res_101 = f4_eval.evaluate(root)
        self.assertEqual(res_101["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res_101["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertNotIn("first_frame_view_lag", res_101["criteria"]["cam02_path"]["metrics"])

        # Cobertura del inicio medida con la primera muestra que cumple: si la 2.ª llega en cam_t=300 ms (> 250 ms) -> INCONCLUSO.
        samples_late_start = [samples[0]] + samples[3:]
        _write_jsonl(root / "cam02_samples.jsonl", samples_late_start)
        res_late_start = f4_eval.evaluate(root)
        self.assertEqual(res_late_start["criteria"]["cam02_path"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_late_start["criteria"]["cam02_path"]["reason"], "inicio_cam02_no_cubierto")
        self.assertEqual(res_late_start["criteria"]["cam02_path"]["metrics"]["first_cam_t_ms"], 300)
        self.assertIn("first_frame_view_lag", res_late_start["criteria"]["cam02_path"]["metrics"])

    def test_cam02_path_fails_on_two_initial_deviated_samples(self) -> None:
        _, root, data = self._make_run()
        player_view_pose = [
            round(DEFAULT_PLAYER_POS[0] * 1000),
            round((DEFAULT_PLAYER_POS[1] + 1.7) * 1000),
            round(DEFAULT_PLAYER_POS[2] * 1000),
            5,
            0,
            41960,
        ]
        samples = copy.deepcopy(data["cam02_samples"])
        samples[0]["read"]["cam"]["t_ms"] = 20
        samples[0]["read"]["cam"]["pose"] = list(player_view_pose)
        samples[1]["read"]["cam"]["pose"] = list(player_view_pose)
        _write_jsonl(root / "cam02_samples.jsonl", samples)

        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertNotIn("first_frame_view_lag", res["criteria"]["cam02_path"]["metrics"])
        self.assertEqual(res["verdict"], "FALLA")

    def test_cam02_path_fails_when_first_sample_deviated_not_at_player_position(self) -> None:
        _, root, data = self._make_run()
        # Primera muestra desviada a 20 m del jugador (>= VIEW_PLAYER_MAX_DIST_M) -> FALLA.
        samples_far = copy.deepcopy(data["cam02_samples"])
        samples_far[0]["read"]["cam"]["t_ms"] = 20
        samples_far[0]["read"]["cam"]["pose"] = [
            round((DEFAULT_PLAYER_POS[0] + 20.0) * 1000),
            round((DEFAULT_PLAYER_POS[1] + 1.7) * 1000),
            round(DEFAULT_PLAYER_POS[2] * 1000),
            5,
            0,
            41960,
        ]
        _write_jsonl(root / "cam02_samples.jsonl", samples_far)
        res_far = f4_eval.evaluate(root)
        self.assertEqual(res_far["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res_far["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertNotIn("first_frame_view_lag", res_far["criteria"]["cam02_path"]["metrics"])

        # Primera muestra desviada +2 m respecto a cam-02 (tampoco en el jugador) -> FALLA.
        samples_off = copy.deepcopy(data["cam02_samples"])
        samples_off[0]["read"]["cam"]["pose"][0] += 2000
        _write_jsonl(root / "cam02_samples.jsonl", samples_off)
        res_off = f4_eval.evaluate(root)
        self.assertEqual(res_off["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res_off["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertNotIn("first_frame_view_lag", res_off["criteria"]["cam02_path"]["metrics"])

    def test_cam02_path_fails_when_mid_path_sample_deviated_even_at_player_position(self) -> None:
        _, root, data = self._make_run()
        player_view_pose = [
            round(DEFAULT_PLAYER_POS[0] * 1000),
            round((DEFAULT_PLAYER_POS[1] + 1.7) * 1000),
            round(DEFAULT_PLAYER_POS[2] * 1000),
            5,
            0,
            41960,
        ]
        # Muestra a mitad de recorrido con la posición del jugador -> FALLA (solo la primera puede admitirse).
        samples = copy.deepcopy(data["cam02_samples"])
        samples[20]["read"]["cam"]["pose"] = list(player_view_pose)
        _write_jsonl(root / "cam02_samples.jsonl", samples)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertNotIn("first_frame_view_lag", res["criteria"]["cam02_path"]["metrics"])
        self.assertEqual(res["criteria"]["cam02_path"]["metrics"]["worst"]["sample_idx"], 20)

        # Incluso si la primera sí se admite, una desviada a mitad sigue siendo FALLA.
        samples_both = copy.deepcopy(samples)
        samples_both[0]["read"]["cam"]["t_ms"] = 20
        samples_both[0]["read"]["cam"]["pose"] = list(player_view_pose)
        _write_jsonl(root / "cam02_samples.jsonl", samples_both)
        res_both = f4_eval.evaluate(root)
        self.assertEqual(res_both["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res_both["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertEqual(res_both["criteria"]["cam02_path"]["metrics"]["worst"]["sample_idx"], 20)
        self.assertIn("first_frame_view_lag", res_both["criteria"]["cam02_path"]["metrics"])

    def test_cam02_path_fails_when_first_frame_lag_has_no_nearby_view_reading(self) -> None:
        _, root, data = self._make_run()
        player_view_pose = [
            round(DEFAULT_PLAYER_POS[0] * 1000),
            round((DEFAULT_PLAYER_POS[1] + 1.7) * 1000),
            round(DEFAULT_PLAYER_POS[2] * 1000),
            5,
            0,
            41960,
        ]
        samples = copy.deepcopy(data["cam02_samples"])
        samples[0]["read"]["cam"]["t_ms"] = 20
        samples[0]["read"]["cam"]["pose"] = list(player_view_pose)
        _write_jsonl(root / "cam02_samples.jsonl", samples)

        # 1) Sin fichero view_samples.jsonl -> no se admite -> FALLA.
        (root / "view_samples.jsonl").unlink()
        res_missing = f4_eval.evaluate(root)
        self.assertEqual(res_missing["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res_missing["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertNotIn("first_frame_view_lag", res_missing["criteria"]["cam02_path"]["metrics"])

        # 2) view_samples.jsonl presente, pero ninguna lectura a <= 250 ms de la primera muestra -> FALLA.
        t0 = float(samples[0]["t_ms"])
        vs_far = [r for r in data["view_samples"] if abs(float(r["t_ms"]) - t0) > 250.0]
        _write_jsonl(root / "view_samples.jsonl", vs_far)
        res_far = f4_eval.evaluate(root)
        self.assertEqual(res_far["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res_far["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertNotIn("first_frame_view_lag", res_far["criteria"]["cam02_path"]["metrics"])

    def test_cam02_path_fails_when_first_sample_lagged_and_second_sample_bad(self) -> None:
        _, root, data = self._make_run()
        player_view_pose = [
            round(DEFAULT_PLAYER_POS[0] * 1000),
            round((DEFAULT_PLAYER_POS[1] + 1.7) * 1000),
            round(DEFAULT_PLAYER_POS[2] * 1000),
            5,
            0,
            41960,
        ]
        # Primera muestra en posición del jugador, pero la segunda incumple posición (+0,6 m) -> FALLA.
        s_pos = copy.deepcopy(data["cam02_samples"])
        s_pos[0]["read"]["cam"]["t_ms"] = 20
        s_pos[0]["read"]["cam"]["pose"] = list(player_view_pose)
        s_pos[1]["read"]["cam"]["pose"][0] += 600
        _write_jsonl(root / "cam02_samples.jsonl", s_pos)
        res_pos = f4_eval.evaluate(root)
        self.assertEqual(res_pos["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertEqual(res_pos["criteria"]["cam02_path"]["reason"], "desvio_posicion_cam02")
        self.assertNotIn("first_frame_view_lag", res_pos["criteria"]["cam02_path"]["metrics"])

        # Segunda muestra incumple orientación (+0,6°) -> FALLA (la 1.ª tampoco se admite).
        s_ori = copy.deepcopy(data["cam02_samples"])
        s_ori[0]["read"]["cam"]["t_ms"] = 20
        s_ori[0]["read"]["cam"]["pose"] = list(player_view_pose)
        s_ori[1]["read"]["cam"]["pose"][3] = (s_ori[1]["read"]["cam"]["pose"][3] + 600) % 360000
        _write_jsonl(root / "cam02_samples.jsonl", s_ori)
        res_ori = f4_eval.evaluate(root)
        self.assertEqual(res_ori["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertNotIn("first_frame_view_lag", res_ori["criteria"]["cam02_path"]["metrics"])

        # Segunda muestra incumple FOV (+0,6°) -> FALLA (la 1.ª tampoco se admite).
        s_fov = copy.deepcopy(data["cam02_samples"])
        s_fov[0]["read"]["cam"]["t_ms"] = 20
        s_fov[0]["read"]["cam"]["pose"] = list(player_view_pose)
        s_fov[1]["read"]["cam"]["pose"][5] += 600
        _write_jsonl(root / "cam02_samples.jsonl", s_fov)
        res_fov = f4_eval.evaluate(root)
        self.assertEqual(res_fov["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertNotIn("first_frame_view_lag", res_fov["criteria"]["cam02_path"]["metrics"])

    # --- Criterio 2: cam02_end ---

    def test_cam02_end_boundaries_pass_and_6_4s_or_5_9s_fail(self) -> None:
        for ok_ms in (6000.0, 6150.0, 6300.0):
            _, root, _ = self._make_run(cam02_end_elapsed_ms=ok_ms)
            res = f4_eval.evaluate(root)
            self.assertEqual(res["criteria"]["cam02_end"]["verdict"], "PASA", ok_ms)

        # Fin a 6,4 s -> FALLA
        _, root_late, _ = self._make_run(cam02_end_elapsed_ms=6400.0)
        res_late = f4_eval.evaluate(root_late)
        self.assertEqual(res_late["criteria"]["cam02_end"]["verdict"], "FALLA")
        self.assertEqual(res_late["criteria"]["cam02_end"]["reason"], "fin_tardio")

        # Fin prematuro a 5,9 s -> FALLA
        _, root_early, _ = self._make_run(cam02_end_elapsed_ms=5900.0)
        res_early = f4_eval.evaluate(root_early)
        self.assertEqual(res_early["criteria"]["cam02_end"]["verdict"], "FALLA")
        self.assertEqual(res_early["criteria"]["cam02_end"]["reason"], "fin_prematuro")

    def test_cam02_end_fails_when_camera_does_not_release_playing_zero(self) -> None:
        # Comportamiento antiguo (R1): active=1, playing=0 en t_ms=6000 -> ahora FALLA (no soltó).
        _, root, data = self._make_run()
        no_release = copy.deepcopy(data["cam02_samples"])
        no_release[-1] = {
            "t_ms": no_release[-1]["t_ms"],
            "source": "client_frame_log",
            "frame": no_release[-1]["frame"],
            "read": {
                "cam": {
                    "active": 1,
                    "playing": 0,
                    "cam_id": "cam-02",
                    "t_ms": 6000,
                    "dur_ms": 6000,
                    "pose": _independent_cam02_wire_pose(6000, DEFAULT_SY_CAM02),
                    "mode": "path",
                    "ground_mm": 0,
                    "mark_seq": 0,
                    "marks": [],
                }
            },
        }
        _write_jsonl(root / "cam02_samples.jsonl", no_release)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_end"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam02_end"]["reason"], "cam02_no_solto_camara")
        self.assertEqual(res["criteria"]["cam02_release"]["verdict"], "INCONCLUSO")

        # Aunque luego llegue un active=0 (p. ej. por stop externo), haber quedado active=1, playing=0 es FALLA.
        no_release_then_zero = copy.deepcopy(no_release)
        no_release_then_zero.append(
            {
                "t_ms": round(no_release[-1]["t_ms"] + 100.0, 3),
                "source": "client_hud_log",
                "frame": no_release[-1]["frame"] + 1,
                "read": {"cam": copy.deepcopy(f4_eval.ZERO_CAM)},
            }
        )
        _write_jsonl(root / "cam02_samples.jsonl", no_release_then_zero)
        res2 = f4_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["cam02_end"]["verdict"], "FALLA")
        self.assertEqual(res2["criteria"]["cam02_end"]["reason"], "cam02_no_solto_camara")

    def test_cam02_end_never_stops_or_reactivates_fails_and_truncated_or_gapped_is_inconcluso(self) -> None:
        # Sigue active=1, playing=1 más allá de 6,3 s -> FALLA
        _, root, data = self._make_run(cam02_end_elapsed_ms=6400.0)
        still_playing = copy.deepcopy(data["cam02_samples"])
        still_playing[-1] = {
            "t_ms": still_playing[-1]["t_ms"],
            "source": "client_frame_log",
            "frame": still_playing[-1]["frame"],
            "read": {
                "cam": {
                    "active": 1,
                    "playing": 1,
                    "cam_id": "cam-02",
                    "t_ms": 5999,
                    "dur_ms": 6000,
                    "pose": _independent_cam02_wire_pose(5999, DEFAULT_SY_CAM02),
                    "mode": "path",
                    "ground_mm": 0,
                    "mark_seq": 0,
                    "marks": [],
                }
            },
        }
        _write_jsonl(root / "cam02_samples.jsonl", still_playing)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_end"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam02_end"]["reason"], "cam02_no_termino_en_plazo")

        # Reactivación tras primera lectura inactiva -> FALLA
        _, root_re, data_re = self._make_run()
        reactivated = copy.deepcopy(data_re["cam02_samples"])
        reactivated.append(
            {
                "t_ms": round(reactivated[-1]["t_ms"] + 50.0, 3),
                "source": "client_frame_log",
                "frame": reactivated[-1]["frame"] + 1,
                "read": {
                    "cam": {
                        "active": 1,
                        "playing": 1,
                        "cam_id": "cam-02",
                        "t_ms": 5950,
                        "dur_ms": 6000,
                        "pose": _independent_cam02_wire_pose(5950, DEFAULT_SY_CAM02),
                        "mode": "path",
                        "ground_mm": 0,
                        "mark_seq": 0,
                        "marks": [],
                    }
                },
            }
        )
        _write_jsonl(root_re / "cam02_samples.jsonl", reactivated)
        res_re = f4_eval.evaluate(root_re)
        self.assertEqual(res_re["criteria"]["cam02_end"]["verdict"], "FALLA")
        self.assertEqual(res_re["criteria"]["cam02_end"]["reason"], "cam02_reactivada_tras_fin")

        # Muestreo cortado en 5,5 s sin ver fin -> INCONCLUSO
        _, root2, data2 = self._make_run()
        _write_jsonl(root2 / "cam02_samples.jsonl", data2["cam02_samples"][:55])
        res2 = f4_eval.evaluate(root2)
        self.assertEqual(res2["criteria"]["cam02_end"]["verdict"], "INCONCLUSO")
        self.assertEqual(res2["criteria"]["cam02_end"]["reason"], "muestreo_cortado_antes_de_fin")

        # Hueco > 250 ms justo en la transición active 1 -> 0 -> INCONCLUSO
        _, root3, data3 = self._make_run(cam02_step_ms=100, cam02_end_elapsed_ms=6100.0)
        gapped_end = data3["cam02_samples"][:-4] + [data3["cam02_samples"][-1]]
        _write_jsonl(root3 / "cam02_samples.jsonl", gapped_end)
        res3 = f4_eval.evaluate(root3)
        self.assertEqual(res3["criteria"]["cam02_end"]["verdict"], "INCONCLUSO")
        self.assertEqual(res3["criteria"]["cam02_end"]["reason"], "hueco_en_transicion_fin")

    # --- Criterio 3 (R2): cam02_release ---

    def test_cam02_release_passes_and_preserves_previously_hidden_hud(self) -> None:
        hidden_pre = {
            "t_ms": 9900.0,
            "hud_visible": False,
            "quickbar_visible": False,
            "hud_flags_mask": 2,
            "aux_vis_mask": 0,
        }
        _, root, _ = self._make_run(pre_hud=hidden_pre, cam02_release_latency_ms=150.0)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_release"]["verdict"], "PASA")
        self.assertEqual(res["criteria"]["stop_restore"]["verdict"], "PASA")

        # Incluso si falta stop_restore.json, cam02_release sigue PASA con hud_samples.jsonl completo.
        (root / "stop_restore.json").unlink()
        res2 = f4_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["cam02_release"]["verdict"], "PASA")
        self.assertEqual(res2["criteria"]["stop_restore"]["verdict"], "INCONCLUSO")

    def test_cam02_release_fails_at_1_2s_or_control_never_returns_or_not_disabled(self) -> None:
        # Control vuelve a 1,2 s (>= 1 s) tras el final -> FALLA
        _, root_late, _ = self._make_run(cam02_release_latency_ms=1200.0)
        res_late = f4_eval.evaluate(root_late)
        self.assertEqual(res_late["criteria"]["cam02_release"]["verdict"], "FALLA")
        self.assertEqual(res_late["criteria"]["cam02_release"]["reason"], "control_devuelto_tarde_cam02")
        self.assertEqual(res_late["verdict"], "FALLA")

        # Control nunca vuelve tras >= 1 s de observación post-fin -> FALLA
        _, root_never, data_never = self._make_run(cam02_release_latency_ms=1200.0)
        hud_never = copy.deepcopy(data_never["hud_samples"])
        t_end_wall = data_never["cam02_samples"][-1]["t_ms"]
        t_cam01 = data_never["cam01_play"]["play_op"]["t_req_ms"]
        for r in hud_never:
            if r["cam_active"] == 0 and t_end_wall <= r["t_ms"] < t_cam01:
                r["control_disabled"] = True
        _write_jsonl(root_never / "hud_samples.jsonl", hud_never)
        res_never = f4_eval.evaluate(root_never)
        self.assertEqual(res_never["criteria"]["cam02_release"]["verdict"], "FALLA")
        self.assertEqual(res_never["criteria"]["cam02_release"]["reason"], "control_no_devuelto_cam02")

        # Antitautología: control nunca cortado durante cam-02 -> FALLA
        _, root_nodis, data_nodis = self._make_run()
        hud_nodis = copy.deepcopy(data_nodis["hud_samples"])
        for r in hud_nodis:
            if r["cam_active"] == 1 and r["cam_id"] == "cam-02":
                r["control_disabled"] = False
        _write_jsonl(root_nodis / "hud_samples.jsonl", hud_nodis)
        res_nodis = f4_eval.evaluate(root_nodis)
        self.assertEqual(res_nodis["criteria"]["cam02_release"]["verdict"], "FALLA")
        self.assertEqual(res_nodis["criteria"]["cam02_release"]["reason"], "control_no_cortado_durante_cam02")

    def test_cam02_release_fails_when_hud_or_quickbar_differs_after_end(self) -> None:
        _, root, data = self._make_run()
        t_end_wall = data["cam02_samples"][-1]["t_ms"]
        t_cam01 = data["cam01_play"]["play_op"]["t_req_ms"]

        for field, bad_val in (
            ("hud_visible", False),
            ("quickbar_visible", False),
            ("hud_flags_mask", 256),
            ("aux_vis_mask", 0),
        ):
            hud_bad = copy.deepcopy(data["hud_samples"])
            for r in hud_bad:
                if r["cam_active"] == 0 and t_end_wall <= r["t_ms"] < t_cam01:
                    r[field] = bad_val
            _write_jsonl(root / "hud_samples.jsonl", hud_bad)
            res = f4_eval.evaluate(root)
            self.assertEqual(res["criteria"]["cam02_release"]["verdict"], "FALLA", field)
            self.assertEqual(
                res["criteria"]["cam02_release"]["reason"], "hud_no_restaurado_tras_cam02", field
            )

    def test_cam02_release_inconcluso_on_missing_post_end_samples_or_short_window(self) -> None:
        _, root, data = self._make_run()
        t_end_wall = data["cam02_samples"][-1]["t_ms"]
        t_cam01 = data["cam01_play"]["play_op"]["t_req_ms"]

        # Sin muestras inactivas tras el final de cam-02 (antes de cam-01) -> INCONCLUSO
        no_post = [
            r for r in data["hud_samples"] if not (r["cam_active"] == 0 and t_end_wall <= r["t_ms"] < t_cam01)
        ]
        _write_jsonl(root / "hud_samples.jsonl", no_post)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_release"]["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["cam02_release"]["reason"], "sin_muestras_tras_fin_cam02")
        # El resto de criterios (incluido hud_hidden) siguen PASA.
        self.assertEqual(res["criteria"]["hud_hidden"]["verdict"], "PASA")

        # Muestras tras el final sin campo control_disabled -> INCONCLUSO
        no_ctrl = copy.deepcopy(data["hud_samples"])
        for r in no_ctrl:
            if r["cam_active"] == 0 and t_end_wall <= r["t_ms"] < t_cam01:
                del r["control_disabled"]
        _write_jsonl(root / "hud_samples.jsonl", no_ctrl)
        res_noctrl = f4_eval.evaluate(root)
        self.assertEqual(res_noctrl["criteria"]["cam02_release"]["verdict"], "INCONCLUSO")
        self.assertEqual(
            res_noctrl["criteria"]["cam02_release"]["reason"], "cam02_release_sin_control_disabled"
        )

        # Control sigue True en una ventana post-fin corta (< 1 s) antes de cam-01 -> INCONCLUSO
        short_win = copy.deepcopy(data["hud_samples"])
        for r in short_win:
            if r["cam_active"] == 0 and t_end_wall <= r["t_ms"] < t_cam01:
                r["control_disabled"] = True
        _write_jsonl(root / "hud_samples.jsonl", short_win)
        res_short = f4_eval.evaluate(root)
        self.assertEqual(res_short["criteria"]["cam02_release"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_short["criteria"]["cam02_release"]["reason"], "ventana_post_fin_insuficiente")

    # --- Criterio 3: cam01_pose ---

    def test_cam01_pose_fails_on_position_angle_fov_or_missing_d1(self) -> None:
        # Desvío de 0,06 m (>= 0,05 m)
        _, root, data = self._make_run()
        bad_pos = copy.deepcopy(data["cam01_play"])
        bad_pos["read_op"]["read"]["cam"]["pose"][0] += 60
        _write_json(root / "cam01_play.json", bad_pos)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam01_pose"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["cam01_pose"]["reason"], "desvio_posicion_cam01")

        # Sin D1 (y=12 m en vez de SurfaceY+12 m)
        bad_d1 = copy.deepcopy(data["cam01_play"])
        bad_d1["read_op"]["read"]["cam"]["pose"][1] = 12000
        _write_json(root / "cam01_play.json", bad_d1)
        res_d1 = f4_eval.evaluate(root)
        self.assertEqual(res_d1["criteria"]["cam01_pose"]["verdict"], "FALLA")
        self.assertEqual(res_d1["criteria"]["cam01_pose"]["reason"], "desvio_posicion_cam01")

        # Desvío de orientación de 0,6°
        bad_ori = copy.deepcopy(data["cam01_play"])
        bad_ori["read_op"]["read"]["cam"]["pose"][4] -= 600
        _write_json(root / "cam01_play.json", bad_ori)
        res_ori = f4_eval.evaluate(root)
        self.assertEqual(res_ori["criteria"]["cam01_pose"]["verdict"], "FALLA")
        self.assertEqual(res_ori["criteria"]["cam01_pose"]["reason"], "desvio_orientacion_cam01")

        # Desvío de FOV de 0,6°
        bad_fov = copy.deepcopy(data["cam01_play"])
        bad_fov["read_op"]["read"]["cam"]["pose"][5] += 600
        _write_json(root / "cam01_play.json", bad_fov)
        res_fov = f4_eval.evaluate(root)
        self.assertEqual(res_fov["criteria"]["cam01_pose"]["verdict"], "FALLA")
        self.assertEqual(res_fov["criteria"]["cam01_pose"]["reason"], "desvio_fov_cam01")

    def test_cam01_pose_inconcluso_when_file_or_read_op_missing(self) -> None:
        _, root, data = self._make_run()
        (root / "cam01_play.json").unlink()
        self.assertEqual(f4_eval.evaluate(root)["criteria"]["cam01_pose"]["verdict"], "INCONCLUSO")

        no_read = copy.deepcopy(data["cam01_play"])
        del no_read["read_op"]
        _write_json(root / "cam01_play.json", no_read)
        self.assertEqual(f4_eval.evaluate(root)["criteria"]["cam01_pose"]["verdict"], "INCONCLUSO")

    # --- Criterio 4: hud_hidden ---

    def test_hud_hidden_fails_when_hud_or_quickbar_or_aux_visible_in_one_sample(self) -> None:
        _, root, data = self._make_run()

        # HUD visible en una muestra
        h1 = copy.deepcopy(data["hud_samples"])
        h1[10]["hud_visible"] = True
        _write_jsonl(root / "hud_samples.jsonl", h1)
        res1 = f4_eval.evaluate(root)
        self.assertEqual(res1["criteria"]["hud_hidden"]["verdict"], "FALLA")
        self.assertEqual(res1["criteria"]["hud_hidden"]["reason"], "hud_visible_con_camara_activa")

        # Barra rápida visible en una muestra
        h2 = copy.deepcopy(data["hud_samples"])
        h2[10]["quickbar_visible"] = True
        _write_jsonl(root / "hud_samples.jsonl", h2)
        res2 = f4_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["hud_hidden"]["verdict"], "FALLA")
        self.assertEqual(res2["criteria"]["hud_hidden"]["reason"], "quickbar_visible_con_camara_activa")

        # Falta flag QUICKBAR_HIDE (bit 256)
        h3 = copy.deepcopy(data["hud_samples"])
        h3[10]["hud_flags_mask"] = 391 & ~256
        _write_jsonl(root / "hud_samples.jsonl", h3)
        res3 = f4_eval.evaluate(root)
        self.assertEqual(res3["criteria"]["hud_hidden"]["verdict"], "FALLA")
        self.assertEqual(res3["criteria"]["hud_hidden"]["reason"], "hud_flags_ocultacion_incompletos")

        # Widget auxiliar visible (p. ej. crosshair)
        h4 = copy.deepcopy(data["hud_samples"])
        h4[10]["aux_vis_mask"] = 2
        _write_jsonl(root / "hud_samples.jsonl", h4)
        res4 = f4_eval.evaluate(root)
        self.assertEqual(res4["criteria"]["hud_hidden"]["verdict"], "FALLA")
        self.assertEqual(res4["criteria"]["hud_hidden"]["reason"], "aux_widgets_visibles")

    def test_hud_hidden_inconcluso_on_missing_or_sparse_or_missing_cam01(self) -> None:
        _, root, data = self._make_run()
        (root / "hud_samples.jsonl").unlink()
        self.assertEqual(f4_eval.evaluate(root)["criteria"]["hud_hidden"]["verdict"], "INCONCLUSO")

        # Solo 10 muestras
        _write_jsonl(root / "hud_samples.jsonl", data["hud_samples"][:10])
        res_few = f4_eval.evaluate(root)
        self.assertEqual(res_few["criteria"]["hud_hidden"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_few["criteria"]["hud_hidden"]["reason"], "hud_muestras_insuficientes")

        # Sin cobertura de cam-01
        only_cam02 = [r for r in data["hud_samples"] if r["cam_id"] == "cam-02"]
        _write_jsonl(root / "hud_samples.jsonl", only_cam02)
        res_no_c1 = f4_eval.evaluate(root)
        self.assertEqual(res_no_c1["criteria"]["hud_hidden"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_no_c1["criteria"]["hud_hidden"]["reason"], "hud_sin_cobertura_cam01")

    def test_hud_hidden_ignores_inactive_camera_samples(self) -> None:
        _, root, data = self._make_run()
        # Las filas con cam_active=0 tienen HUD y barra rápida visibles y no deben hacer fallar hud_hidden.
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["hud_hidden"]["verdict"], "PASA")
        # 60 filas activas de cam-02 + 3 de cam-01 = 63 (las filas cam_active=0 no suman).
        self.assertEqual(res["criteria"]["hud_hidden"]["metrics"]["active_samples_n"], 63)

        # Con solo 10 filas activas + 40 inactivas, hud_hidden sigue INCONCLUSO (no cuentan las inactivas).
        few_active = [r for r in data["hud_samples"] if r["cam_active"] == 1][:10]
        base_t = few_active[-1]["t_ms"]
        for k in range(1, 41):
            few_active.append(
                {
                    "t_ms": round(base_t + k * 50.0, 3),
                    "cam_active": 0,
                    "cam_id": "",
                    "hud_visible": True,
                    "quickbar_visible": True,
                    "hud_flags_mask": 0,
                    "aux_vis_mask": 127,
                    "control_disabled": False,
                }
            )
        _write_jsonl(root / "hud_samples.jsonl", few_active)
        res2 = f4_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["hud_hidden"]["verdict"], "INCONCLUSO")
        self.assertEqual(res2["criteria"]["hud_hidden"]["reason"], "hud_muestras_insuficientes")

    # --- Criterio 5: stop_restore ---

    def test_stop_restore_preserves_previously_hidden_hud(self) -> None:
        # Si antes del play el HUD estaba oculto, stop debe dejarlo oculto (no forzarlo visible).
        hidden_pre = {
            "t_ms": 9900.0,
            "hud_visible": False,
            "quickbar_visible": False,
            "hud_flags_mask": 2,
            "aux_vis_mask": 0,
        }
        _, root, _ = self._make_run(pre_hud=hidden_pre, stop_restore_latency_ms=200.0)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["stop_restore"]["verdict"], "PASA")

    def test_stop_with_free_camera_marks_is_idle(self) -> None:
        # Las marcas de la cámara libre sobreviven a la parada: la cámara está inactiva igual.
        _, root, data = self._make_run()
        sr = copy.deepcopy(data["stop_restore"])
        sr["stop_op"]["read"]["cam"].update(
            mark_seq=1, marks=[[1, 6110000, 324450, 7580000, 48000, -9000, 52000, 1500]])
        _write_json(root / "stop_restore.json", sr)
        self.assertEqual(f4_eval.evaluate(root)["criteria"]["stop_restore"]["verdict"], "PASA")

    def test_stop_restore_fails_at_1_2s_or_hud_mismatch_or_control_not_disabled(self) -> None:
        # Control devuelto a 1,2 s (>= 1 s) -> FALLA
        _, root, data = self._make_run(stop_restore_latency_ms=1200.0)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["stop_restore"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["stop_restore"]["reason"], "control_devuelto_tarde")

        # HUD distinto tras stop -> FALLA
        sr_hud = copy.deepcopy(data["stop_restore"])
        sr_hud["control_restored"]["t_ms"] = sr_hud["stop_op"]["t_req_ms"] + 100.0
        sr_hud["post_stop_hud"]["quickbar_visible"] = False
        _write_json(root / "stop_restore.json", sr_hud)
        res_hud = f4_eval.evaluate(root)
        self.assertEqual(res_hud["criteria"]["stop_restore"]["verdict"], "FALLA")
        self.assertEqual(res_hud["criteria"]["stop_restore"]["reason"], "hud_no_restaurado_igual_que_antes")

        # Control nunca se cortó durante la cámara -> FALLA
        sr_ctrl = copy.deepcopy(data["stop_restore"])
        sr_ctrl["control_restored"]["t_ms"] = sr_ctrl["stop_op"]["t_req_ms"] + 100.0
        sr_ctrl["during_cam_control"]["control_disabled"] = False
        _write_json(root / "stop_restore.json", sr_ctrl)
        res_ctrl = f4_eval.evaluate(root)
        self.assertEqual(res_ctrl["criteria"]["stop_restore"]["verdict"], "FALLA")
        self.assertEqual(res_ctrl["criteria"]["stop_restore"]["reason"], "control_no_cortado_durante_camara")

    def test_stop_restore_inconcluso_on_missing_or_negative_latency(self) -> None:
        _, root, data = self._make_run()
        sr_neg = copy.deepcopy(data["stop_restore"])
        sr_neg["control_restored"]["t_ms"] = sr_neg["stop_op"]["t_req_ms"] - 10.0
        _write_json(root / "stop_restore.json", sr_neg)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["stop_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["stop_restore"]["reason"], "latencia_retorno_negativa")

        (root / "stop_restore.json").unlink()
        self.assertEqual(f4_eval.evaluate(root)["criteria"]["stop_restore"]["verdict"], "INCONCLUSO")

    # --- Criterio 7 (R3): view_restore ---

    def test_view_restore_passes_in_first_and_third_person_and_without_cam_active(self) -> None:
        # 1.ª persona (~1,7 m)
        _, root_1pp, data_1pp = self._make_run(player_view_offset_m=(0.0, 1.7, 0.0))
        res_1pp = f4_eval.evaluate(root_1pp)
        self.assertEqual(res_1pp["verdict"], "PASA", res_1pp)
        self.assertEqual(res_1pp["criteria"]["view_restore"]["verdict"], "PASA")
        self.assertAlmostEqual(
            res_1pp["criteria"]["view_restore"]["metrics"]["baseline_dist_m"], 1.7, places=2
        )

        # 3.ª persona (~3,16 m detrás del hombro, <= VIEW_PLAYER_MAX_DIST_M = 5,0 m)
        _, root_3pp, _ = self._make_run(player_view_offset_m=(0.0, 1.8, -2.6))
        res_3pp = f4_eval.evaluate(root_3pp)
        self.assertEqual(res_3pp["verdict"], "PASA", res_3pp)
        self.assertEqual(res_3pp["criteria"]["view_restore"]["verdict"], "PASA")
        self.assertGreater(res_3pp["criteria"]["view_restore"]["metrics"]["baseline_dist_m"], 3.0)
        self.assertLessEqual(
            res_3pp["criteria"]["view_restore"]["metrics"]["baseline_dist_m"],
            f4_eval.VIEW_PLAYER_MAX_DIST_M,
        )

        # Sin campos opcionales cam_active/cam_id también PASA (segmentación por marcas temporales)
        stripped = [
            {k: v for k, v in r.items() if k not in ("cam_active", "cam_id")}
            for r in data_1pp["view_samples"]
        ]
        _write_jsonl(root_1pp / "view_samples.jsonl", stripped)
        res_no_ca = f4_eval.evaluate(root_1pp)
        self.assertEqual(res_no_ca["criteria"]["view_restore"]["verdict"], "PASA", res_no_ca)
        self.assertEqual(res_no_ca["verdict"], "PASA")

    def test_view_restore_fails_when_view_stuck_after_cam02(self) -> None:
        # Fallo real 2026-12-02 17:42: vuelven control y HUD tras cam-02, pero la vista queda enganchada.
        _, root, _ = self._make_run(
            cam02_to_cam01_gap_ms=1300.0,
            view_return_after_cam02_ms=99999.0,
        )
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_release"]["verdict"], "PASA")
        self.assertEqual(res["criteria"]["stop_restore"]["verdict"], "PASA")
        self.assertEqual(res["criteria"]["view_restore"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["view_restore"]["reason"], "vista_no_vuelve_al_jugador")
        self.assertEqual(res["criteria"]["view_restore"]["metrics"]["primary_phase"], "cam02_release")
        self.assertGreater(res["criteria"]["view_restore"]["metrics"]["measured_dist_m"], 6000.0)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["exit_code"], 1)

    def test_view_restore_fails_when_view_stuck_after_stop(self) -> None:
        # Fallo real 2026-12-02 17:42: tras stop sobre cam-01 vuelven control y HUD, pero la vista queda enganchada.
        _, root, _ = self._make_run(view_return_after_stop_ms=99999.0)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["cam02_release"]["verdict"], "PASA")
        self.assertEqual(res["criteria"]["stop_restore"]["verdict"], "PASA")
        self.assertEqual(res["criteria"]["view_restore"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["view_restore"]["reason"], "vista_no_vuelve_al_jugador")
        self.assertEqual(res["criteria"]["view_restore"]["metrics"]["primary_phase"], "stop")
        self.assertEqual(res["criteria"]["view_restore"]["metrics"]["after_cam02"]["verdict"], "PASA")
        self.assertGreater(res["criteria"]["view_restore"]["metrics"]["measured_dist_m"], 6000.0)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["exit_code"], 1)

    def test_view_restore_fails_when_view_returns_at_1_2s(self) -> None:
        # Vuelta tardía a 1,2 s tras cam-02 -> FALLA distinto de vista_no_vuelve_al_jugador
        _, root_c2, _ = self._make_run(
            cam02_to_cam01_gap_ms=1500.0,
            view_return_after_cam02_ms=1200.0,
        )
        res_c2 = f4_eval.evaluate(root_c2)
        self.assertEqual(res_c2["criteria"]["view_restore"]["verdict"], "FALLA")
        self.assertEqual(res_c2["criteria"]["view_restore"]["reason"], "vista_vuelve_tarde")
        self.assertEqual(res_c2["verdict"], "FALLA")

        # Vuelta tardía a 1,2 s tras stop -> FALLA vista_vuelve_tarde
        _, root_st, _ = self._make_run(view_return_after_stop_ms=1200.0)
        res_st = f4_eval.evaluate(root_st)
        self.assertEqual(res_st["criteria"]["view_restore"]["verdict"], "FALLA")
        self.assertEqual(res_st["criteria"]["view_restore"]["reason"], "vista_vuelve_tarde")
        self.assertEqual(res_st["verdict"], "FALLA")

    def test_view_restore_fails_when_view_returns_and_drifts_away_again(self) -> None:
        # Vuelve en plazo tras cam-02 y se vuelve a alejar antes de cam-01 -> FALLA
        _, root_c2, data_c2 = self._make_run()
        t_end_wall = data_c2["cam02_samples"][-1]["t_ms"]
        t_cam01 = data_c2["cam01_play"]["play_op"]["t_req_ms"]
        vs_c2 = copy.deepcopy(data_c2["view_samples"])
        post_c2_idxs = [
            i for i, r in enumerate(vs_c2) if r["cam_active"] == 0 and t_end_wall <= r["t_ms"] < t_cam01
        ]
        self.assertGreaterEqual(len(post_c2_idxs), 3)
        vs_c2[post_c2_idxs[-1]]["view_pos_m"] = [6182.0, 308.95, 7620.0]
        _write_jsonl(root_c2 / "view_samples.jsonl", vs_c2)
        res_c2 = f4_eval.evaluate(root_c2)
        self.assertEqual(res_c2["criteria"]["view_restore"]["verdict"], "FALLA")
        self.assertEqual(res_c2["criteria"]["view_restore"]["reason"], "vista_se_vuelve_a_alejar")
        self.assertGreater(res_c2["criteria"]["view_restore"]["metrics"]["measured_dist_m"], 6000.0)

        # Vuelve en plazo tras stop y luego vuelve a escaparse -> FALLA
        _, root_st, data_st = self._make_run()
        t_stop_req = data_st["stop_restore"]["stop_op"]["t_req_ms"]
        vs_st = copy.deepcopy(data_st["view_samples"])
        post_st_idxs = [
            i for i, r in enumerate(vs_st) if r["cam_active"] == 0 and r["t_ms"] >= t_stop_req
        ]
        self.assertGreaterEqual(len(post_st_idxs), 4)
        vs_st[post_st_idxs[3]]["view_pos_m"] = [6110.0, 324.45, 7580.0]
        _write_jsonl(root_st / "view_samples.jsonl", vs_st)
        res_st = f4_eval.evaluate(root_st)
        self.assertEqual(res_st["criteria"]["view_restore"]["verdict"], "FALLA")
        self.assertEqual(res_st["criteria"]["view_restore"]["reason"], "vista_se_vuelve_a_alejar")
        self.assertGreater(res_st["criteria"]["view_restore"]["metrics"]["measured_dist_m"], 6000.0)

    def test_view_restore_inconcluso_on_missing_data_or_gaps_crossing_one_second(self) -> None:
        # 1) Falta view_samples.jsonl -> INCONCLUSO global
        _, root, data = self._make_run()
        (root / "view_samples.jsonl").unlink()
        res_missing = f4_eval.evaluate(root)
        self.assertEqual(res_missing["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_missing["criteria"]["view_restore"]["reason"], "view_samples:archivo_ausente")
        self.assertEqual(res_missing["verdict"], "INCONCLUSO")
        self.assertEqual(res_missing["exit_code"], 2)

        # 2) Sin muestras tras el fin de cam-02
        t_end_wall = data["cam02_samples"][-1]["t_ms"]
        t_cam01 = data["cam01_play"]["play_op"]["t_req_ms"]
        no_post_c2 = [
            r for r in data["view_samples"] if not (r["cam_active"] == 0 and t_end_wall <= r["t_ms"] < t_cam01)
        ]
        _write_jsonl(root / "view_samples.jsonl", no_post_c2)
        res_no_c2 = f4_eval.evaluate(root)
        self.assertEqual(res_no_c2["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_no_c2["criteria"]["view_restore"]["reason"], "view_sin_muestras_tras_cam02")

        # 3) Sin muestras tras stop
        t_stop_req = data["stop_restore"]["stop_op"]["t_req_ms"]
        no_post_st = [
            r for r in data["view_samples"] if not (r["cam_active"] == 0 and r["t_ms"] >= t_stop_req)
        ]
        _write_jsonl(root / "view_samples.jsonl", no_post_st)
        res_no_st = f4_eval.evaluate(root)
        self.assertEqual(res_no_st["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_no_st["criteria"]["view_restore"]["reason"], "view_sin_muestras_tras_stop")

        # 4) Hueco que cruza el segundo en la transición lejos -> cerca tras stop (lejos a 0,5 s, cerca a 1,2 s)
        vs_gap = [r for r in data["view_samples"] if r["t_ms"] < t_stop_req]
        cam01_pos = [6110.0, 324.45, 7580.0]
        ppos = list(DEFAULT_PLAYER_POS)
        pview = [ppos[0], ppos[1] + 1.7, ppos[2]]
        vs_gap.append(
            {
                "t_ms": round(t_stop_req + 500.0, 3),
                "view_pos_m": cam01_pos,
                "view_dir": [0.0, 0.0, 1.0],
                "player_pos_m": ppos,
                "menu_open": False,
                "cam_active": 0,
                "cam_id": "",
            }
        )
        vs_gap.append(
            {
                "t_ms": round(t_stop_req + 1200.0, 3),
                "view_pos_m": pview,
                "view_dir": [0.0, 0.0, 1.0],
                "player_pos_m": ppos,
                "menu_open": False,
                "cam_active": 0,
                "cam_id": "",
            }
        )
        _write_jsonl(root / "view_samples.jsonl", vs_gap)
        res_gap = f4_eval.evaluate(root)
        self.assertEqual(res_gap["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_gap["criteria"]["view_restore"]["reason"], "view_hueco_cruza_plazo_stop")

        # 5) Primera muestra post-stop llega ya a 1,2 s (hueco [0, 1,2 s] cruza el segundo) -> INCONCLUSO
        vs_first_late = [r for r in data["view_samples"] if r["t_ms"] < t_stop_req] + [vs_gap[-1]]
        _write_jsonl(root / "view_samples.jsonl", vs_first_late)
        res_first_late = f4_eval.evaluate(root)
        self.assertEqual(res_first_late["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(
            res_first_late["criteria"]["view_restore"]["reason"], "view_hueco_cruza_plazo_stop"
        )

        # 6) Ventana post-cam-02 corta (< 1 s) con vista aún lejos -> INCONCLUSO
        _, root_short, _ = self._make_run(view_return_after_cam02_ms=99999.0)
        res_short = f4_eval.evaluate(root_short)
        self.assertEqual(res_short["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(
            res_short["criteria"]["view_restore"]["reason"], "view_ventana_post_insuficiente_cam02"
        )

    def test_view_restore_inconcluso_on_bad_baseline(self) -> None:
        # Línea base pre-play con la vista a 25 m del jugador (> VIEW_PLAYER_MAX_DIST_M) -> INCONCLUSO
        _, root, data = self._make_run()
        vs_bad = copy.deepcopy(data["view_samples"])
        vs_bad[0]["view_pos_m"] = [
            DEFAULT_PLAYER_POS[0] + 25.0,
            DEFAULT_PLAYER_POS[1] + 1.7,
            DEFAULT_PLAYER_POS[2],
        ]
        _write_jsonl(root / "view_samples.jsonl", vs_bad)
        res_bad = f4_eval.evaluate(root)
        self.assertEqual(res_bad["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(
            res_bad["criteria"]["view_restore"]["reason"], "view_linea_base_lejos_del_jugador"
        )

        # Sin muestra de línea base antes del primer play -> INCONCLUSO
        _write_jsonl(root / "view_samples.jsonl", data["view_samples"][1:])
        res_none = f4_eval.evaluate(root)
        self.assertEqual(res_none["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_none["criteria"]["view_restore"]["reason"], "view_sin_linea_base")

    def test_view_restore_inconcluso_when_active_camera_never_moved_away_or_off_pose(self) -> None:
        _, root, data = self._make_run()
        pview = [DEFAULT_PLAYER_POS[0], DEFAULT_PLAYER_POS[1] + 1.7, DEFAULT_PLAYER_POS[2]]

        # Antitautología: durante cam-02 la vista nunca se alejó del jugador -> INCONCLUSO
        vs_c2_near = copy.deepcopy(data["view_samples"])
        for r in vs_c2_near:
            if r["cam_active"] == 1 and r["cam_id"] == "cam-02":
                r["view_pos_m"] = list(pview)
        _write_jsonl(root / "view_samples.jsonl", vs_c2_near)
        res_c2_near = f4_eval.evaluate(root)
        self.assertEqual(res_c2_near["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_c2_near["criteria"]["view_restore"]["reason"], "view_cam02_no_se_alejo")

        # Antitautología: durante cam-01 la vista nunca se alejó del jugador -> INCONCLUSO
        vs_c1_near = copy.deepcopy(data["view_samples"])
        for r in vs_c1_near:
            if r["cam_active"] == 1 and r["cam_id"] == "cam-01":
                r["view_pos_m"] = list(pview)
        _write_jsonl(root / "view_samples.jsonl", vs_c1_near)
        res_c1_near = f4_eval.evaluate(root)
        self.assertEqual(res_c1_near["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(res_c1_near["criteria"]["view_restore"]["reason"], "view_cam01_no_se_alejo")

        # Antitautología: durante cam-02 la vista está lejos del jugador pero no en la pose de la cámara -> INCONCLUSO
        vs_c2_off = copy.deepcopy(data["view_samples"])
        for r in vs_c2_off:
            if r["cam_active"] == 1 and r["cam_id"] == "cam-02":
                r["view_pos_m"] = [
                    DEFAULT_PLAYER_POS[0] + 500.0,
                    DEFAULT_PLAYER_POS[1] + 20.0,
                    DEFAULT_PLAYER_POS[2],
                ]
        _write_jsonl(root / "view_samples.jsonl", vs_c2_off)
        res_c2_off = f4_eval.evaluate(root)
        self.assertEqual(res_c2_off["criteria"]["view_restore"]["verdict"], "INCONCLUSO")
        self.assertEqual(
            res_c2_off["criteria"]["view_restore"]["reason"], "view_cam02_no_en_pose_camara"
        )

    # --- Criterio 6: neg_busy ---

    def test_neg_busy_fails_when_state_changes_or_not_rejected_busy(self) -> None:
        _, root, data = self._make_run()

        # busy rechaza pero cambia el cam_id en el estado posterior -> FALLA
        nb1 = copy.deepcopy(data["neg_busy"])
        nb1["after_read"]["read"]["cam"]["cam_id"] = "cam-01"
        _write_json(root / "neg_busy.json", nb1)
        res1 = f4_eval.evaluate(root)
        self.assertEqual(res1["criteria"]["neg_busy"]["verdict"], "FALLA")
        self.assertEqual(res1["criteria"]["neg_busy"]["reason"], "cam_id_cambiado_tras_busy")

        # busy reinicia el camino (t_ms retrocede) -> FALLA
        nb2 = copy.deepcopy(data["neg_busy"])
        nb2["after_read"]["read"]["cam"]["t_ms"] = 50
        _write_json(root / "neg_busy.json", nb2)
        res2 = f4_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["neg_busy"]["verdict"], "FALLA")
        self.assertEqual(res2["criteria"]["neg_busy"]["reason"], "camino_reiniciado_tras_busy")

        # No devuelve rejected/busy -> FALLA
        nb3 = copy.deepcopy(data["neg_busy"])
        nb3["attempt_op"]["status"] = "done"
        nb3["attempt_op"]["reason"] = None
        _write_json(root / "neg_busy.json", nb3)
        res3 = f4_eval.evaluate(root)
        self.assertEqual(res3["criteria"]["neg_busy"]["verdict"], "FALLA")
        self.assertEqual(res3["criteria"]["neg_busy"]["reason"], "rechazo_busy_incorrecto")

    def test_neg_busy_inconcluso_when_not_playing_before_or_missing(self) -> None:
        _, root, data = self._make_run()
        nb = copy.deepcopy(data["neg_busy"])
        nb["before_read"]["read"]["cam"]["playing"] = 0
        _write_json(root / "neg_busy.json", nb)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["neg_busy"]["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["neg_busy"]["reason"], "precondicion_no_playing")

        (root / "neg_busy.json").unlink()
        self.assertEqual(f4_eval.evaluate(root)["criteria"]["neg_busy"]["verdict"], "INCONCLUSO")

    # --- Criterio 7: neg_bad_args ---

    def test_neg_bad_args_fails_when_accepted_or_changes_state(self) -> None:
        _, root, data = self._make_run()

        # Aceptado en vez de rejected/bad_args -> FALLA
        ba1 = copy.deepcopy(data["neg_bad_args"])
        ba1[0]["attempt_op"]["status"] = "done"
        ba1[0]["attempt_op"]["reason"] = None
        _write_jsonl(root / "neg_bad_args.jsonl", ba1)
        res1 = f4_eval.evaluate(root)
        self.assertEqual(res1["criteria"]["neg_bad_args"]["verdict"], "FALLA")
        self.assertIn("rechazo_bad_args_incorrecto", res1["criteria"]["neg_bad_args"]["reason"])

        # Rechaza bad_args pero activa la cámara -> FALLA
        ba2 = copy.deepcopy(data["neg_bad_args"])
        ba2[0]["after_read"]["read"]["cam"] = {
            "active": 1,
            "playing": 0,
            "cam_id": "cam-bad",
            "t_ms": 0,
            "dur_ms": 0,
            "pose": [6110000, 324450, 7580000, 48000, -9000, 52000],
            "mode": "path",
            "ground_mm": 0,
            "mark_seq": 0,
            "marks": [],
        }
        _write_jsonl(root / "neg_bad_args.jsonl", ba2)
        res2 = f4_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["neg_bad_args"]["verdict"], "FALLA")
        self.assertIn("estado_cambiado_tras_bad_args", res2["criteria"]["neg_bad_args"]["reason"])

    def test_neg_bad_args_inconcluso_when_args_actually_valid_or_missing(self) -> None:
        _, root, data = self._make_run()

        # Antitautología: si los args enviados eran en realidad válidos -> INCONCLUSO
        ba_valid = copy.deepcopy(data["neg_bad_args"])
        ba_valid[0]["attempt_op"]["args"]["c_t_ms"] = [0]
        _write_jsonl(root / "neg_bad_args.jsonl", ba_valid)
        res = f4_eval.evaluate(root)
        self.assertEqual(res["criteria"]["neg_bad_args"]["verdict"], "INCONCLUSO")
        self.assertIn("args_no_invalidos", res["criteria"]["neg_bad_args"]["reason"])

        (root / "neg_bad_args.jsonl").unlink()
        self.assertEqual(f4_eval.evaluate(root)["criteria"]["neg_bad_args"]["verdict"], "INCONCLUSO")


if __name__ == "__main__":
    unittest.main()
