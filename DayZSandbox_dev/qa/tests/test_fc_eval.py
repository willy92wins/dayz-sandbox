"""Pruebas unitarias del oráculo de cámara libre FC1-FC5 y neg_busy (`qa/fc_eval.py`).

Solo biblioteca estándar (`unittest`). Todas las fixtures sintéticas se construyen en
directorios temporales dentro de cada test y todos los valores esperados se calculan
a mano en el propio test (sin reutilizar lógica interna del evaluador).
"""

from __future__ import annotations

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

import fc_eval  # noqa: E402


# ---------------------------------------------------------------------------
# Constructores de fixtures sintéticas (valores calculados a mano)
# ---------------------------------------------------------------------------


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _cam_read(
    *,
    active: int = 1,
    playing: int = 0,
    mode: str = "free",
    cam_id: str = "",
    t_ms: int = 0,
    dur_ms: int = 0,
    pose: list[int] | None = None,
    ground_mm: int = 148000,
    mark_seq: int = 0,
    marks: list[list[int]] | None = None,
) -> dict[str, Any]:
    if active == 0:
        return {
            "cam": {
                "active": 0,
                "playing": 0,
                "mode": "",
                "cam_id": "",
                "t_ms": 0,
                "dur_ms": 0,
                "pose": [0, 0, 0, 0, 0, 0],
                "ground_mm": 0,
                "mark_seq": mark_seq,
                "marks": [] if marks is None else [list(m) for m in marks],
            }
        }
    return {
        "cam": {
            "active": active,
            "playing": playing,
            "mode": mode,
            "cam_id": cam_id,
            "t_ms": t_ms,
            "dur_ms": dur_ms,
            "pose": [6100000, 150000, 7600000, 0, 0, 70000] if pose is None else list(pose),
            "ground_mm": ground_mm,
            "mark_seq": mark_seq,
            "marks": [] if marks is None else [list(m) for m in marks],
        }
    }


def _make_manifest(*, build: str = "diag", git_dirty: bool = False) -> dict[str, Any]:
    return {
        "schema": "dsbx-fc-evidence/1",
        "git_head": "a" * 40,
        "git_dirty": git_dirty,
        "build": build,
        "dayz_version": "1.30.164200",
        "pbo_sha256": {"core": "b" * 64, "qa_probe": "c" * 64},
        "mods": {
            "server": "@DayZSandbox",
            "client": "@DayZSandbox;@DayZSandbox_QA",
        },
        "started_utc": "2026-12-03T12:00:00Z",
        "t0_ms": 0.0,
        "t0_wall": "12:00:00.000",
    }


def _make_fc1(
    *,
    move_before_m: float = 50.0,
    move_after_m: float = 200.0,
    include_mark: bool = True,
    read_pose_delta: tuple[int, int, int, int, int, int] = (10, 10, 0, 100, 0, 100),
    play_args_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """FC1 válido por defecto:
    - Inicio: (6100.0, 150.0, 7600.0), ground=148.0
    - Marca seq=1 en x = 6100 + move_before_m, y = 152.3, z = 7600, yaw=28°, pitch=-15°, fov=50°, ground=148.1
      Con move_before_m=50.0 -> dist_before = sqrt(50^2 + 2.3^2) = 50.052872... m
    - Tras marcar: x = mark_x + move_after_m -> dist_after = move_after_m (200.0 m)
    - D7: c_y_mm = 152300 - 148100 = 4200
    - Lectura tras play: marca + (10 mm, 10 mm, 0, +0.1° yaw, 0 pitch, +0.1° fov)
      -> pos_err = sqrt(0.01^2 + 0.01^2) = 0.014142 m < 0.05 m
      -> ori_err = ~0.09659° < 0.5°
      -> fov_err = 0.1° < 0.5°
    """
    start_x_mm = 6100000
    mark_x_mm = round((6100.0 + move_before_m) * 1000.0)
    mark_y_mm = 152300
    mark_z_mm = 7600000
    mark_yaw = 28000
    mark_pitch = -15000
    mark_fov = 50000
    mark_ground = 148100
    mark_entry = [1, mark_x_mm, mark_y_mm, mark_z_mm, mark_yaw, mark_pitch, mark_fov, mark_ground]
    final_x_mm = round((6100.0 + move_before_m + move_after_m) * 1000.0)

    samples: list[dict[str, Any]] = [
        {
            "t_ms": 10100.0,
            "frame": 100,
            "source": "client_frame_log",
            "read": _cam_read(pose=[start_x_mm, 150000, mark_z_mm, 0, 0, 70000], ground_mm=148000),
        },
        {
            "t_ms": 15000.0,
            "frame": 200,
            "source": "client_frame_log",
            "read": _cam_read(
                pose=[(start_x_mm + mark_x_mm) // 2, 151150, mark_z_mm, 14000, -7500, 60000],
                ground_mm=148050,
            ),
        },
        {
            "t_ms": 20000.0,
            "frame": 300,
            "source": "client_frame_log",
            "read": _cam_read(
                pose=[mark_x_mm, mark_y_mm, mark_z_mm, mark_yaw, mark_pitch, mark_fov],
                ground_mm=mark_ground,
            ),
        },
        {
            "t_ms": 20050.0,
            "frame": 301,
            "source": "client_frame_log",
            "read": _cam_read(
                pose=[mark_x_mm, mark_y_mm, mark_z_mm, mark_yaw, mark_pitch, mark_fov],
                ground_mm=mark_ground,
                mark_seq=1 if include_mark else 0,
                marks=[mark_entry] if include_mark else [],
            ),
        },
        {
            "t_ms": 40000.0,
            "frame": 700,
            "source": "client_frame_log",
            "read": _cam_read(
                pose=[final_x_mm, mark_y_mm, mark_z_mm, mark_yaw, mark_pitch, mark_fov],
                ground_mm=148500,
                mark_seq=1 if include_mark else 0,
                marks=[mark_entry] if include_mark else [],
            ),
        },
    ]

    obs_pose = [
        mark_x_mm + read_pose_delta[0],
        mark_y_mm + read_pose_delta[1],
        mark_z_mm + read_pose_delta[2],
        (mark_yaw + read_pose_delta[3]) % 360000,
        mark_pitch + read_pose_delta[4],
        mark_fov + read_pose_delta[5],
    ]
    args = {
        "f2": 1,
        "cam_id": "cam-fc1",
        "c_t_ms": [0],
        "c_x_mm": [mark_x_mm],
        "c_y_mm": [mark_y_mm - mark_ground],
        "c_z_mm": [mark_z_mm],
        "c_yaw_mdeg": [mark_yaw],
        "c_pitch_mdeg": [mark_pitch],
        "c_fov_mdeg": [mark_fov],
        "c_focus_mm": [10000],
    }
    if play_args_override is not None:
        args = play_args_override

    marks_after = [mark_entry] if include_mark else []
    seq_after = 1 if include_mark else 0
    return {
        "free_op": {
            "t_req_ms": 10000.0,
            "t_done_ms": 10040.0,
            "op_id": "rd-1",
            "verb": "camera.free",
            "status": "done",
            "reason": None,
            "read": _cam_read(pose=[start_x_mm, 150000, mark_z_mm, 0, 0, 70000], ground_mm=148000),
        },
        "paso": {
            "instruccion": "En cámara libre, muévete unos 50 m, pulsa Espacio y muévete unos 200 m.",
            "t_inicio": 10050.0,
            "t_fin": 40500.0,
            "samples": samples,
        },
        "marked_seq": 1,
        "play_op": {
            "t_req_ms": 41000.0,
            "t_done_ms": 41045.0,
            "op_id": "rd-2",
            "verb": "camera.play",
            "cam_id": "cam-fc1",
            "args": args,
            "status": "done",
            "reason": None,
            "read": _cam_read(
                mode="path",
                cam_id="cam-fc1",
                pose=obs_pose,
                ground_mm=mark_ground,
                mark_seq=seq_after,
                marks=marks_after,
            ),
        },
        "read_op": {
            "t_req_ms": 41100.0,
            "t_done_ms": 41135.0,
            "op_id": "rd-3",
            "verb": "camera.read",
            "status": "done",
            "reason": None,
            "read": _cam_read(
                mode="path",
                cam_id="cam-fc1",
                pose=obs_pose,
                ground_mm=mark_ground,
                mark_seq=seq_after,
                marks=marks_after,
            ),
        },
    }


def _make_fc2(
    *,
    steps_per_dir: int = 35,
    dt_ms: float = 100.0,
    yaw_deg: float = 0.0,
    omit_dir: str | None = None,
    player_drift_z_m: float = 0.02,
    control_disabled: bool = True,
    idle_tail_steps: int = 0,
) -> dict[str, Any]:
    """FC2 válido por defecto: 6 tramos de 3,5 s = 21,0 s a 5,0 m/s -> 17,5 m en cada dirección."""
    yr = math.radians(yaw_deg)
    fwd = (math.sin(yr), 0.0, math.cos(yr))
    right = (math.cos(yr), 0.0, -math.sin(yr))
    up = (0.0, 1.0, 0.0)
    dir_vecs = [
        ("forward", fwd),
        ("back", (-fwd[0], 0.0, -fwd[2])),
        ("right", right),
        ("left", (-right[0], 0.0, -right[2])),
        ("up", up),
        ("down", (0.0, -1.0, 0.0)),
    ]
    x, y, z = 6150.0, 160.0, 7600.0
    t = 50000.0
    p_base = [6100.0, 148.0, 7600.0]
    samples: list[dict[str, Any]] = []
    frame = 2000
    total_move_steps = steps_per_dir * len(dir_vecs)

    def _append(cur_t: float, cx: float, cy: float, cz: float, pz_off: float, fr: int) -> None:
        samples.append(
            {
                "t_ms": cur_t,
                "frame": fr,
                "source": "client_frame_log",
                "read": _cam_read(
                    pose=[round(cx * 1000), round(cy * 1000), round(cz * 1000), round(yaw_deg * 1000) % 360000, 0, 70000],
                    ground_mm=148000,
                ),
                "player_pos_m": [p_base[0], p_base[1], round(p_base[2] + pz_off, 6)],
                "menu_open": False,
                "control_disabled": control_disabled,
            }
        )

    _append(t, x, y, z, 0.0, frame)
    step_count = 0
    step_dist = 5.0 * (dt_ms / 1000.0)
    for name, vec in dir_vecs:
        for _ in range(steps_per_dir):
            step_count += 1
            t += dt_ms
            frame += 1
            if name != omit_dir:
                x += vec[0] * step_dist
                y += vec[1] * step_dist
                z += vec[2] * step_dist
            frac = step_count / max(1, total_move_steps)
            _append(t, x, y, z, player_drift_z_m * frac, frame)

    for _ in range(idle_tail_steps):
        t += dt_ms
        frame += 1
        _append(t, x, y, z, player_drift_z_m, frame)

    return {
        "paso": {
            "instruccion": "Durante al menos 20 s, mueve la cámara libre en las seis direcciones con W, S, A, D, E y Q.",
            "t_inicio": 50000.0,
            "t_fin": t + 50.0,
            "samples": samples,
        }
    }


def _make_fc3(
    *,
    pitch_deg: float = -45.0,
    steps: int = 30,
    step_fwd_m: float = 0.5,
    step_dy_m: float = 0.0,
    start_y_m: float = 160.0,
    start_ground_m: float = 148.0,
    step_dground_m: float = 0.0,
    peak_y_bump_m: float = 0.0,
) -> dict[str, Any]:
    """FC3 válido por defecto: pitch=-45°, 30 pasos de 0,5 m = 15,0 m hacia +Z, altura constante."""
    t = 75000.0
    z = 7600.0
    y = start_y_m
    g = start_ground_m
    samples: list[dict[str, Any]] = []
    for i in range(steps + 1):
        yi = y + (peak_y_bump_m if i == steps // 2 else 0.0)
        samples.append(
            {
                "t_ms": t,
                "frame": 3800 + i,
                "source": "client_frame_log",
                "read": _cam_read(
                    pose=[6150000, round(yi * 1000), round(z * 1000), 0, round(pitch_deg * 1000), 70000],
                    ground_mm=round(g * 1000),
                ),
            }
        )
        t += 100.0
        z += step_fwd_m
        y += step_dy_m
        g += step_dground_m
    return {
        "paso": {
            "instruccion": "Sube >= 5 m, mira al suelo (pitch <= -25°) y mantén solo W durante 2-3 s.",
            "t_inicio": 75000.0,
            "t_fin": samples[-1]["t_ms"] + 50.0,
            "samples": samples,
        }
    }


def _make_fc4_phase(
    *,
    instruccion: str,
    t0: float,
    speed_mps: float,
    steps: int = 10,
    dt_ms: float = 100.0,
    pulses_recorded: int | None = None,
    free_pows: list[int] | None = None,
) -> dict[str, Any]:
    x = 6150.0
    t = t0
    samples: list[dict[str, Any]] = []
    for i in range(steps + 1):
        rec: dict[str, Any] = {
            "t_ms": t,
            "frame": 4400 + i,
            "source": "client_frame_log",
            "read": _cam_read(
                pose=[round(x * 1000.0), 160000, 7600000, 90000, 0, 70000],
                ground_mm=148000,
            ),
        }
        if free_pows is not None:
            rec["free_pow"] = free_pows[min(i, len(free_pows) - 1)]
        samples.append(rec)
        t += dt_ms
        x += speed_mps * (dt_ms / 1000.0)
    phase: dict[str, Any] = {
        "instruccion": instruccion,
        "t_inicio": t0,
        "t_fin": samples[-1]["t_ms"] + 50.0,
        "samples": samples,
    }
    if pulses_recorded is not None:
        phase["pulses_recorded"] = pulses_recorded
    return phase


def _make_fc4(
    *,
    fast_speed_mps: float = 320.0,
    slow_speed_mps: float = 0.625,
    fast_steps: int = 10,
    slow_steps: int = 10,
    fast_pulses: int | None = None,
    slow_pulses: int | None = None,
    fast_pows: list[int] | None = None,
    slow_pows: list[int] | None = None,
) -> dict[str, Any]:
    return {
        "fast": _make_fc4_phase(
            instruccion="Pulsa 10 veces más rápido y mantén solo W ~1 s.",
            t0=85000.0,
            speed_mps=fast_speed_mps,
            steps=fast_steps,
            pulses_recorded=fast_pulses,
            free_pows=fast_pows,
        ),
        "slow": _make_fc4_phase(
            instruccion="Pulsa 10 veces más lento y mantén solo W ~2 s.",
            t0=95000.0,
            speed_mps=slow_speed_mps,
            steps=slow_steps,
            pulses_recorded=slow_pulses,
            free_pows=slow_pows,
        ),
    }


def _make_fc5(
    *,
    t_exit_key_ms: float | None = None,
    exit_transition_gap_ms: float = 50.0,
    restore_delay_after_end_ms: float = 0.0,
    include_view: bool = True,
    include_mark_hint: bool = True,
) -> dict[str, Any]:
    pre_hud = {
        "t_ms": 9900.0,
        "hud_visible": True,
        "quickbar_visible": True,
        "hud_flags_mask": 0,
        "aux_vis_mask": 127,
    }
    libre_samples: list[dict[str, Any]] = []
    for i in range(15):
        rec: dict[str, Any] = {
            "t_ms": 103000.0 + i * 100.0,
            "frame": 5100 + i,
            "source": "client_frame_log",
            "cam_active": 1,
            "mode": "free",
            "hud_visible": False,
            "quickbar_visible": False,
            "hud_flags_mask": 391,
            "aux_vis_mask": 0,
            "control_disabled": True,
            "menu_open": False,
        }
        if include_mark_hint:
            rec["mark_hint_visible"] = (5 <= i <= 7)
        libre_samples.append(rec)

    t_prev = 106000.0
    t_end = t_prev + exit_transition_gap_ms
    salir_samples: list[dict[str, Any]] = [
        {
            "t_ms": t_prev,
            "frame": 5250,
            "source": "client_frame_log",
            "cam_active": 1,
            "mode": "free",
            "hud_visible": False,
            "quickbar_visible": False,
            "hud_flags_mask": 391,
            "aux_vis_mask": 0,
            "control_disabled": True,
            "menu_open": False,
        }
    ]
    if include_view:
        salir_samples[0]["view_pos_m"] = [6150.0, 160.0, 7600.0]
        salir_samples[0]["player_pos_m"] = [6100.0, 148.0, 7600.0]
    if include_mark_hint:
        salir_samples[0]["mark_hint_visible"] = False

    # Muestras post-salida hasta al menos 1200 ms después de t_end.
    for step_idx in range(13):
        t_cur = t_end + step_idx * 100.0
        restored = (t_cur - t_end) >= restore_delay_after_end_ms
        row: dict[str, Any] = {
            "t_ms": t_cur,
            "frame": 5251 + step_idx,
            "source": "client_hud_log",
            "cam_active": 0,
            "mode": "",
            "hud_visible": True if restored else False,
            "quickbar_visible": True if restored else False,
            "hud_flags_mask": 0 if restored else 391,
            "aux_vis_mask": 127 if restored else 0,
            "control_disabled": False if restored else True,
            "menu_open": False,
        }
        if include_view:
            row["view_pos_m"] = [6100.0, 149.7, 7600.0] if restored else [6150.0, 160.0, 7600.0]
            row["player_pos_m"] = [6100.0, 148.0, 7600.0]
        if include_mark_hint:
            row["mark_hint_visible"] = False
        salir_samples.append(row)

    paso_salir: dict[str, Any] = {
        "instruccion": "Pulsa Retroceso (Salir) para soltar la cámara libre y recuperar control y HUD.",
        "t_inicio": 105950.0,
        "t_fin": salir_samples[-1]["t_ms"] + 50.0,
        "samples": salir_samples,
    }
    if t_exit_key_ms is not None:
        paso_salir["t_exit_key_ms"] = t_exit_key_ms

    return {
        "pre_free_hud": pre_hud,
        "paso_libre": {
            "instruccion": "En cámara libre, comprueba HUD oculto y pulsa Espacio una vez.",
            "t_inicio": 102950.0,
            "t_fin": 104500.0,
            "samples": libre_samples,
        },
        "paso_salir": paso_salir,
    }


def _make_neg_busy() -> dict[str, Any]:
    mark_entry = [1, 6150000, 152300, 7600000, 28000, -15000, 50000, 148100]
    return {
        "before_read": {
            "t_ms": 110000.0,
            "verb": "camera.read",
            "status": "done",
            "read": _cam_read(
                active=1,
                playing=1,
                mode="path",
                cam_id="cam-02",
                t_ms=1200,
                dur_ms=6000,
                pose=[6158000, 306300, 7611000, 21000, -2300, 40000],
                ground_mm=304200,
                mark_seq=1,
                marks=[mark_entry],
            ),
        },
        "attempt_op": {
            "t_req_ms": 110050.0,
            "t_done_ms": 110090.0,
            "op_id": "rd-10",
            "verb": "camera.free",
            "args": {"f2": 1},
            "status": "rejected",
            "reason": "busy",
            "read": {},
        },
        "after_read": {
            "t_ms": 110150.0,
            "verb": "camera.read",
            "status": "done",
            "read": _cam_read(
                active=1,
                playing=1,
                mode="path",
                cam_id="cam-02",
                t_ms=1350,
                dur_ms=6000,
                pose=[6158600, 306310, 7611200, 20000, -2350, 39700],
                ground_mm=304210,
                mark_seq=1,
                marks=[mark_entry],
            ),
        },
    }


def _build_valid_run(root: Path, *, build: str = "diag", git_dirty: bool = False) -> None:
    _write_json(root / "manifest.json", _make_manifest(build=build, git_dirty=git_dirty))
    _write_json(root / "fc1.json", _make_fc1())
    _write_json(root / "fc2.json", _make_fc2())
    _write_json(root / "fc3.json", _make_fc3())
    _write_json(root / "fc4.json", _make_fc4())
    _write_json(root / "fc5.json", _make_fc5())
    _write_json(root / "neg_busy.json", _make_neg_busy())


# ---------------------------------------------------------------------------
# Tests: manifiesto, agregación global y evaluación aislada por criterio
# ---------------------------------------------------------------------------


class TestManifestAndGlobal(unittest.TestCase):
    def test_full_valid_run_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_valid_run(root)
            res = fc_eval.evaluate(root)
            self.assertEqual(res["schema"], "dsbx-fc-verdict/1")
            self.assertEqual(res["verdict"], "PASA")
            self.assertEqual(res["exit_code"], 0)
            self.assertEqual(tuple(res["criteria"].keys()), fc_eval.CRITERIA_ORDER)
            for cid in fc_eval.CRITERIA_ORDER:
                self.assertEqual(res["criteria"][cid]["verdict"], "PASA", msg=cid)
                self.assertIsNone(res["criteria"][cid]["reason"], msg=cid)

    def test_retail_build_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_valid_run(root, build="retail")
            res = fc_eval.evaluate(root)
            self.assertEqual(res["verdict"], "PASA")
            self.assertEqual(res["exit_code"], 0)

    def test_manifest_dirty_forces_all_inconcluso(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _build_valid_run(root, git_dirty=True)
            res = fc_eval.evaluate(root)
            self.assertEqual(res["verdict"], "INCONCLUSO")
            self.assertEqual(res["exit_code"], 2)
            for cid in fc_eval.CRITERIA_ORDER:
                self.assertEqual(res["criteria"][cid]["verdict"], "INCONCLUSO")
                self.assertEqual(res["criteria"][cid]["reason"], "git_dirty")

    def test_manifest_missing_forces_all_inconcluso(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_json(root / "fc1.json", _make_fc1())
            res = fc_eval.evaluate(root)
            self.assertEqual(res["verdict"], "INCONCLUSO")
            self.assertEqual(res["criteria"]["fc1"]["reason"], "manifest_ausente")

    def test_single_criterion_isolated_reevaluation(self) -> None:
        """Evaluar un único criterio repetido funciona sin los ficheros de los demás."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_json(root / "manifest.json", _make_manifest())
            _write_json(root / "fc3.json", _make_fc3())
            res = fc_eval.evaluate_criterion(root, "fc3")
            self.assertEqual(res["verdict"], "PASA")
            full = fc_eval.evaluate(root)
            self.assertEqual(full["criteria"]["fc3"]["verdict"], "PASA")
            self.assertEqual(full["criteria"]["fc1"]["verdict"], "INCONCLUSO")
            self.assertEqual(full["verdict"], "INCONCLUSO")

    def test_global_aggregation_falla_beats_inconcluso(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_json(root / "manifest.json", _make_manifest())
            # fc1 ausente -> INCONCLUSO; fc3 con deriva > 0,05 m -> FALLA.
            _write_json(root / "fc3.json", _make_fc3(step_dy_m=-0.2))
            res = fc_eval.evaluate(root)
            self.assertEqual(res["criteria"]["fc1"]["verdict"], "INCONCLUSO")
            self.assertEqual(res["criteria"]["fc3"]["verdict"], "FALLA")
            self.assertEqual(res["verdict"], "FALLA")
            self.assertEqual(res["exit_code"], 1)


# ---------------------------------------------------------------------------
# Tests: FC1 (mover ~50 m -> marcar -> mover ~200 m -> 1 clave -> play)
# ---------------------------------------------------------------------------


class TestFC1(unittest.TestCase):
    def _eval(self, fc1_obj: dict[str, Any]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_json(root / "manifest.json", _make_manifest())
            _write_json(root / "fc1.json", fc1_obj)
            return fc_eval.evaluate_criterion(root, "fc1")

    def test_fc1_pass_with_hand_checked_metrics(self) -> None:
        res = self._eval(_make_fc1())
        self.assertEqual(res["verdict"], "PASA")
        m = res["metrics"]
        # sqrt(50^2 + 2.3^2) = 50.052872... m
        self.assertAlmostEqual(m["dist_before_mark_m"], 50.053, places=3)
        self.assertAlmostEqual(m["dist_after_mark_m"], 200.0, places=3)
        # sqrt(0.01^2 + 0.01^2) = 0.014142 m
        self.assertAlmostEqual(m["pos_err_m"], 0.014142, places=5)
        # cos(15°) * 0.1° = 0.09659258°
        self.assertAlmostEqual(m["ori_err_deg"], 0.096593, places=4)
        self.assertAlmostEqual(m["fov_err_deg"], 0.1, places=5)
        # Incertidumbre temporal de marca = 20050 - 20000 = 50.0 ms
        self.assertEqual(m["mark_uncertainty_ms"], 50.0)

    def test_fc1_fail_free_op_rejected(self) -> None:
        obj = _make_fc1()
        obj["free_op"]["status"] = "rejected"
        obj["free_op"]["reason"] = "busy"
        obj["free_op"]["read"] = {}
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc1_free_rejected:busy")

    def test_fc1_fail_play_op_rejected(self) -> None:
        obj = _make_fc1()
        obj["play_op"]["status"] = "rejected"
        obj["play_op"]["reason"] = "bad_args"
        obj["play_op"]["read"] = {}
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc1_play_rejected:bad_args")

    def test_fc1_fail_position_error_over_5cm(self) -> None:
        # Desvío en X de +60 mm = 0,06 m >= 0,05 m.
        res = self._eval(_make_fc1(read_pose_delta=(60, 0, 0, 0, 0, 0)))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc1_desvio_posicion")
        self.assertAlmostEqual(res["metrics"]["pos_err_m"], 0.06, places=5)

    def test_fc1_fail_d7_surface_y_omitted(self) -> None:
        # Si faltase SurfaceY al reproducir, y_obs = 4,2 m en vez de 152,3 m (desvío = 148,1 m).
        res = self._eval(_make_fc1(read_pose_delta=(0, -148100, 0, 0, 0, 0)))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc1_desvio_posicion")
        self.assertAlmostEqual(res["metrics"]["pos_err_m"], 148.1, places=3)

    def test_fc1_fail_orientation_error_over_half_deg(self) -> None:
        # Desvío en pitch de -600 mdeg = 0,6° >= 0,5°.
        res = self._eval(_make_fc1(read_pose_delta=(0, 0, 0, 0, -600, 0)))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc1_desvio_orientacion")
        self.assertAlmostEqual(res["metrics"]["ori_err_deg"], 0.6, places=4)

    def test_fc1_fail_fov_error_over_half_deg(self) -> None:
        # Desvío en FOV de +600 mdeg = 0,6° >= 0,5°.
        res = self._eval(_make_fc1(read_pose_delta=(0, 0, 0, 0, 0, 600)))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc1_desvio_fov")
        self.assertAlmostEqual(res["metrics"]["fov_err_deg"], 0.6, places=4)

    def test_fc1_fail_wrong_play_state(self) -> None:
        obj = _make_fc1()
        obj["read_op"]["read"]["cam"]["playing"] = 1
        obj["read_op"]["read"]["cam"]["dur_ms"] = 1000
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc1_read_estado_invalido")

    def test_fc1_fail_mark_not_preserved(self) -> None:
        obj = _make_fc1()
        obj["read_op"]["read"]["cam"]["marks"] = []
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc1_marca_no_conservada")

    def test_fc1_inconcluso_step_no_mark(self) -> None:
        res = self._eval(_make_fc1(include_mark=False))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc1_sin_marca_repetir")

    def test_fc1_inconcluso_step_too_short_before_mark(self) -> None:
        # Solo 10 m en X antes de marcar -> sqrt(10^2 + 2.3^2) = 10.261 m < 25.0 m.
        res = self._eval(_make_fc1(move_before_m=10.0))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc1_desplazamiento_previo_insuficiente_repetir")
        self.assertAlmostEqual(res["metrics"]["dist_before_mark_m"], 10.261, places=3)

    def test_fc1_inconcluso_step_too_short_after_mark(self) -> None:
        # Solo 30 m después de marcar (< 100.0 m).
        res = self._eval(_make_fc1(move_after_m=30.0))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc1_desplazamiento_posterior_insuficiente_repetir")
        self.assertAlmostEqual(res["metrics"]["dist_after_mark_m"], 30.0, places=3)

    def test_fc1_inconcluso_play_args_wrong_camera(self) -> None:
        bad_args = {
            "f2": 1,
            "cam_id": "cam-otra",
            "c_t_ms": [0],
            "c_x_mm": [6999000],
            "c_y_mm": [4200],
            "c_z_mm": [7600000],
            "c_yaw_mdeg": [28000],
            "c_pitch_mdeg": [-15000],
            "c_fov_mdeg": [50000],
            "c_focus_mm": [10000],
        }
        res = self._eval(_make_fc1(play_args_override=bad_args))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc1_play_args_no_coinciden_con_marca")


# ---------------------------------------------------------------------------
# Tests: FC2 (20 s en 6 direcciones; jugador <= 0,1 m; mutante INPUT_EXCLUDE_ALL)
# ---------------------------------------------------------------------------


class TestFC2(unittest.TestCase):
    def _eval(self, fc2_obj: dict[str, Any]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_json(root / "manifest.json", _make_manifest())
            _write_json(root / "fc2.json", fc2_obj)
            return fc_eval.evaluate_criterion(root, "fc2")

    def test_fc2_pass_six_dirs_21s_and_rotated_yaw(self) -> None:
        res = self._eval(_make_fc2(yaw_deg=90.0, player_drift_z_m=0.05))
        self.assertEqual(res["verdict"], "PASA")
        m = res["metrics"]
        self.assertEqual(m["free_span_ms"], 21000.0)
        self.assertEqual(m["moving_ms"], 21000.0)
        self.assertAlmostEqual(m["max_player_disp_m"], 0.05, places=5)
        for d in fc_eval.FC2_DIRECTIONS:
            self.assertAlmostEqual(m["dir_travel_m"][d], 17.5, places=2)

    def test_fc2_pass_exact_boundary_0_1m(self) -> None:
        res = self._eval(_make_fc2(player_drift_z_m=0.1))
        self.assertEqual(res["verdict"], "PASA")
        self.assertAlmostEqual(res["metrics"]["max_player_disp_m"], 0.1, places=5)

    def test_fc2_fail_player_moved_over_0_1m(self) -> None:
        res = self._eval(_make_fc2(player_drift_z_m=0.15))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc2_jugador_se_movio")
        self.assertAlmostEqual(res["metrics"]["max_player_disp_m"], 0.15, places=5)

    def test_fc2_fail_input_exclude_all_mutant(self) -> None:
        """Mutante §6.1:116: sin INPUT_EXCLUDE_ALL la cámara vuela en 6 dirs y el jugador camina 12 m."""
        res = self._eval(_make_fc2(player_drift_z_m=12.0, control_disabled=False))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc2_jugador_se_movio")
        self.assertAlmostEqual(res["metrics"]["max_player_disp_m"], 12.0, places=3)
        self.assertIs(res["metrics"]["control_disabled_all_true"], False)

    def test_fc2_inconcluso_step_missing_direction_even_if_player_moved(self) -> None:
        """Si la persona no movió en las 6 direcciones, siempre es INCONCLUSO (nunca FALLA)."""
        res = self._eval(_make_fc2(omit_dir="down", player_drift_z_m=5.0))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc2_faltan_direcciones_repetir:down")
        self.assertEqual(res["metrics"]["missing_dirs"], ["down"])

    def test_fc2_inconcluso_step_duration_under_20s(self) -> None:
        # 6 tramos x 20 pasos x 100 ms = 12 000 ms < 20 000 ms.
        res = self._eval(_make_fc2(steps_per_dir=20))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc2_duracion_insuficiente_repetir")
        self.assertEqual(res["metrics"]["free_span_ms"], 12000.0)

    def test_fc2_inconcluso_step_mostly_stationary(self) -> None:
        # 6 tramos x 10 pasos = 6 s en movimiento + 150 pasos quieto = 21 s totales pero solo 6 s moviéndose.
        res = self._eval(_make_fc2(steps_per_dir=10, idle_tail_steps=150))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc2_tiempo_en_movimiento_insuficiente_repetir")
        self.assertEqual(res["metrics"]["free_span_ms"], 21000.0)
        self.assertEqual(res["metrics"]["moving_ms"], 6000.0)


# ---------------------------------------------------------------------------
# Tests: FC3 (mirar al suelo y pulsar W -> altura no cambia > 0,05 m)
# ---------------------------------------------------------------------------


class TestFC3(unittest.TestCase):
    def _eval(self, fc3_obj: dict[str, Any]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_json(root / "manifest.json", _make_manifest())
            _write_json(root / "fc3.json", fc3_obj)
            return fc_eval.evaluate_criterion(root, "fc3")

    def test_fc3_pass_flat_height(self) -> None:
        # 30 pasos x 0,5 m = 15,0 m; pico interno de +0,02 m <= 0,05 m.
        res = self._eval(_make_fc3(peak_y_bump_m=0.02))
        self.assertEqual(res["verdict"], "PASA")
        self.assertAlmostEqual(res["metrics"]["forward_dist_m"], 15.0, places=3)
        self.assertAlmostEqual(res["metrics"]["height_drift_m"], 0.02, places=5)

    def test_fc3_fail_camera_sinks_when_looking_down(self) -> None:
        # D2 roto: al mirar a -45°, cada paso de 0,5 m baja 0,35 m (30 * 0,35 = 10,5 m).
        res = self._eval(_make_fc3(step_dy_m=-0.35))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc3_altura_cambio")
        self.assertAlmostEqual(res["metrics"]["height_drift_m"], 10.5, places=3)

    def test_fc3_fail_height_rises_away_from_ground(self) -> None:
        # Sube +0,08 m estando a 12 m del suelo (no es roce de terreno).
        res = self._eval(_make_fc3(peak_y_bump_m=0.08))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fc3_altura_cambio")
        self.assertAlmostEqual(res["metrics"]["height_drift_m"], 0.08, places=5)

    def test_fc3_inconcluso_step_did_not_look_down(self) -> None:
        # Pitch = -10° (no alcanzó <= -25°).
        res = self._eval(_make_fc3(pitch_deg=-10.0))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc3_no_miro_abajo_repetir")
        self.assertEqual(res["metrics"]["min_pitch_deg"], -10.0)

    def test_fc3_inconcluso_step_did_not_advance_enough(self) -> None:
        # 4 pasos x 0,5 m = 2,0 m < 5,0 m.
        res = self._eval(_make_fc3(steps=4, step_fwd_m=0.5))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc3_no_avanzo_repetir")
        self.assertAlmostEqual(res["metrics"]["forward_dist_m"], 2.0, places=3)

    def test_fc3_inconcluso_terrain_slope_clamp(self) -> None:
        # Empieza pegada al tope SurfaceY + 0,30 m y el terreno sube +0,02 m/paso (+0,60 m).
        res = self._eval(
            _make_fc3(
                start_y_m=148.30,
                start_ground_m=148.00,
                step_dy_m=0.02,
                step_dground_m=0.02,
            )
        )
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fc3_roce_terreno_repetir")
        self.assertAlmostEqual(res["metrics"]["height_drift_m"], 0.6, places=3)


# ---------------------------------------------------------------------------
# Tests: FC4 (10x más rápido -> 2^6, 10x más lento -> 2^-3)
# ---------------------------------------------------------------------------


class TestFC4(unittest.TestCase):
    def _eval(self, fc4_obj: dict[str, Any]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_json(root / "manifest.json", _make_manifest())
            _write_json(root / "fc4.json", fc4_obj)
            return fc_eval.evaluate_criterion(root, "fc4")

    def test_fc4_pass_kinematic_only(self) -> None:
        # 320,0 m/s (2^6 = 64) y 0,625 m/s (2^-3 = 0,125) sin free_pow.
        res = self._eval(_make_fc4())
        self.assertEqual(res["verdict"], "PASA")
        fast_m = res["metrics"]["fast"]["metrics"]
        slow_m = res["metrics"]["slow"]["metrics"]
        self.assertAlmostEqual(fast_m["v_avg_mps"], 320.0, places=3)
        self.assertEqual(fast_m["inferred_pow"], 6)
        self.assertAlmostEqual(slow_m["v_avg_mps"], 0.625, places=3)
        self.assertEqual(slow_m["inferred_pow"], -3)

    def test_fc4_pass_with_free_pow_telemetry(self) -> None:
        res = self._eval(
            _make_fc4(
                fast_pulses=10,
                slow_pulses=10,
                fast_pows=[0, 1, 2, 3, 4, 5, 6, 6, 6, 6, 6],
                slow_pows=[6, 4, 2, 0, -1, -2, -3, -3, -3, -3, -3],
            )
        )
        self.assertEqual(res["verdict"], "PASA")
        self.assertEqual(res["metrics"]["fast"]["metrics"]["settled_free_pow"], 6)
        self.assertEqual(res["metrics"]["slow"]["metrics"]["settled_free_pow"], -3)

    def test_fc4_fail_fast_unclamped_pow7(self) -> None:
        res = self._eval(_make_fc4(fast_speed_mps=640.0))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fast:fc4_fast_velocidad_fuera_de_cota")
        self.assertEqual(res["metrics"]["fast"]["metrics"]["inferred_pow"], 7)

    def test_fc4_fail_fast_stopped_at_pow5(self) -> None:
        res = self._eval(_make_fc4(fast_speed_mps=160.0))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fast:fc4_fast_velocidad_fuera_de_cota")
        self.assertEqual(res["metrics"]["fast"]["metrics"]["inferred_pow"], 5)

    def test_fc4_fail_slow_unclamped_pow_minus4(self) -> None:
        res = self._eval(_make_fc4(slow_speed_mps=0.3125))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "slow:fc4_slow_velocidad_fuera_de_cota")
        self.assertEqual(res["metrics"]["slow"]["metrics"]["inferred_pow"], -4)

    def test_fc4_fail_slow_unclamped_pow_minus10(self) -> None:
        # Sin tope inferior (2^-10 = 0,00488 m/s): 20 pasos de 100 ms -> ~10 mm en 2 s -> FALLA, no INCONCLUSO.
        res = self._eval(_make_fc4(slow_speed_mps=5.0 * (2.0 ** -10), slow_steps=20))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "slow:fc4_slow_velocidad_fuera_de_cota")

    def test_fc4_fail_slow_stuck_at_base_speed(self) -> None:
        res = self._eval(_make_fc4(slow_speed_mps=5.0))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "slow:fc4_slow_velocidad_fuera_de_cota")
        self.assertEqual(res["metrics"]["slow"]["metrics"]["inferred_pow"], 0)

    def test_fc4_fail_free_pow_mismatch(self) -> None:
        res = self._eval(_make_fc4(fast_pows=[0, 2, 4, 6, 7, 7, 7, 7, 7, 7, 7]))
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "fast:fc4_fast_free_pow_incorrecto")

    def test_fc4_inconcluso_step_no_movement_without_free_pow(self) -> None:
        res = self._eval(_make_fc4(fast_speed_mps=0.0))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fast:fc4_fast_sin_movimiento_repetir")

    def test_fc4_inconcluso_step_fewer_than_10_pulses(self) -> None:
        res = self._eval(_make_fc4(fast_pulses=7))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fast:fc4_fast_pulsaciones_insuficientes_repetir")

    def test_fc4_inconcluso_free_pow_unchanged_without_pulses(self) -> None:
        res = self._eval(_make_fc4(fast_speed_mps=0.0, fast_pows=[0] * 11))
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "fast:fc4_fast_sin_cambio_ni_pulsaciones_repetir")


# ---------------------------------------------------------------------------
# Tests: FC5 (HUD oculto en modo libre; Salir restaura control y HUD < 1 s)
# ---------------------------------------------------------------------------


class TestFC5(unittest.TestCase):
    def _eval(self, fc5_obj: dict[str, Any]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_json(root / "manifest.json", _make_manifest())
            _write_json(root / "fc5.json", fc5_obj)
            return fc_eval.evaluate_criterion(root, "fc5")

    def test_fc5_pass_without_key_timestamp(self) -> None:
        res = self._eval(_make_fc5())
        self.assertEqual(res["verdict"], "PASA")
        self.assertIs(res["metrics"]["libre"]["metrics"]["mark_hint_seen"], True)
        salir_m = res["metrics"]["salir"]["metrics"]
        self.assertEqual(salir_m["latency_origin"], "deactivation_transition")
        self.assertIs(salir_m["excludes_os_input_delay"], True)
        self.assertEqual(salir_m["transition_uncertainty_ms"], 50.0)
        self.assertEqual(salir_m["restore_latency_min_ms"], 0.0)
        self.assertEqual(salir_m["restore_latency_max_ms"], 50.0)

    def test_fc5_pass_with_key_timestamp(self) -> None:
        # Tecla Retroceso en 106020 ms, inactivo y restaurado en 106050 ms -> latencia = 30 ms.
        res = self._eval(_make_fc5(t_exit_key_ms=106020.0))
        self.assertEqual(res["verdict"], "PASA")
        salir_m = res["metrics"]["salir"]["metrics"]
        self.assertEqual(salir_m["latency_origin"], "exit_key_timestamp")
        self.assertIs(salir_m["excludes_os_input_delay"], False)
        self.assertEqual(salir_m["restore_latency_min_ms"], 30.0)
        self.assertEqual(salir_m["restore_latency_max_ms"], 30.0)

    def test_fc5_fail_hud_visible_in_free(self) -> None:
        obj = _make_fc5()
        obj["paso_libre"]["samples"][4]["hud_visible"] = True
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "libre:fc5_hud_visible_en_modo_libre")

    def test_fc5_fail_quickbar_visible_in_free(self) -> None:
        obj = _make_fc5()
        obj["paso_libre"]["samples"][4]["quickbar_visible"] = True
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "libre:fc5_quickbar_visible_en_modo_libre")

    def test_fc5_fail_hud_flags_incomplete_in_free(self) -> None:
        obj = _make_fc5()
        obj["paso_libre"]["samples"][4]["hud_flags_mask"] = 3  # faltan QUICKBAR_DISABLE|HIDE (128|256)
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "libre:fc5_hud_flags_ocultacion_incompletos")

    def test_fc5_fail_aux_widgets_visible_in_free(self) -> None:
        obj = _make_fc5()
        obj["paso_libre"]["samples"][4]["aux_vis_mask"] = 2
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "libre:fc5_aux_widgets_visibles_en_modo_libre")

    def test_fc5_fail_control_not_disabled_in_free(self) -> None:
        obj = _make_fc5()
        for r in obj["paso_libre"]["samples"]:
            r["control_disabled"] = False
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "libre:fc5_control_no_cortado_en_modo_libre")

    def test_fc5_fail_control_never_restored(self) -> None:
        obj = _make_fc5(restore_delay_after_end_ms=5000.0)
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "salir:fc5_control_no_devuelto")

    def test_fc5_fail_control_restored_late(self) -> None:
        # Restaurado a 1100 ms tras t_end (>= 1000 ms).
        obj = _make_fc5(restore_delay_after_end_ms=1100.0)
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "salir:fc5_control_devuelto_tarde")
        self.assertEqual(res["metrics"]["salir"]["metrics"]["control_latency_min_ms"], 1100.0)

    def test_fc5_fail_hud_not_restored_to_pre_state(self) -> None:
        obj = _make_fc5()
        for r in obj["paso_salir"]["samples"][1:]:
            r["aux_vis_mask"] = 63  # antes era 127
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "salir:fc5_hud_no_restaurado")

    def test_fc5_fail_mark_hint_stuck_visible_after_exit(self) -> None:
        obj = _make_fc5()
        obj["paso_salir"]["samples"][2]["mark_hint_visible"] = True
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "salir:fc5_aviso_marca_sigue_visible_tras_salir")

    def test_fc5_fail_view_stuck_away_from_player(self) -> None:
        obj = _make_fc5()
        for r in obj["paso_salir"]["samples"][1:]:
            r["view_pos_m"] = [6150.0, 160.0, 7600.0]  # 51,42 m del jugador
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "salir:fc5_vista_no_vuelve_al_jugador")

    def test_fc5_fail_exit_key_did_not_deactivate(self) -> None:
        obj = _make_fc5(t_exit_key_ms=106020.0)
        for r in obj["paso_salir"]["samples"]:
            r["cam_active"] = 1
            r["mode"] = "free"
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "salir:fc5_salir_no_desactivo_camara")

    def test_fc5_inconcluso_step_no_exit_without_key_timestamp(self) -> None:
        obj = _make_fc5()
        for r in obj["paso_salir"]["samples"]:
            r["cam_active"] = 1
            r["mode"] = "free"
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "salir:fc5_sin_salida_detectada_repetir")

    def test_fc5_inconcluso_transition_uncertainty_crosses_1s(self) -> None:
        # t_prev=106000, t_end=106900 (hueco 900 ms), restaurado en 107100 -> lat_min=200 < 1000, lat_max=1100 >= 1000.
        obj = _make_fc5(exit_transition_gap_ms=900.0, restore_delay_after_end_ms=200.0)
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "salir:fc5_incertidumbre_supera_plazo")

    def test_fc5_inconcluso_menu_open_blocked_control_restore(self) -> None:
        obj = _make_fc5(restore_delay_after_end_ms=5000.0)
        for r in obj["paso_salir"]["samples"][1:]:
            r["menu_open"] = True
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "salir:fc5_menu_abierto_en_salida_repetir")


# ---------------------------------------------------------------------------
# Tests: neg_busy (camera.free con un camino sonando da rejected/busy sin efecto)
# ---------------------------------------------------------------------------


class TestNegBusy(unittest.TestCase):
    def _eval(self, neg_obj: dict[str, Any]) -> dict[str, Any]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_json(root / "manifest.json", _make_manifest())
            _write_json(root / "neg_busy.json", neg_obj)
            return fc_eval.evaluate_criterion(root, "neg_busy")

    def test_neg_busy_pass(self) -> None:
        res = self._eval(_make_neg_busy())
        self.assertEqual(res["verdict"], "PASA")
        self.assertEqual(res["metrics"]["playing_cam_id"], "cam-02")
        self.assertEqual(res["metrics"]["before_t_ms"], 1200)
        self.assertEqual(res["metrics"]["after_t_ms"], 1350)

    def test_neg_busy_fail_accepted_instead_of_rejected(self) -> None:
        obj = _make_neg_busy()
        obj["attempt_op"]["status"] = "done"
        obj["attempt_op"]["reason"] = None
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "rechazo_busy_incorrecto")

    def test_neg_busy_fail_wrong_reason(self) -> None:
        obj = _make_neg_busy()
        obj["attempt_op"]["reason"] = "bad_args"
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "rechazo_busy_incorrecto")

    def test_neg_busy_fail_nonempty_read_on_reject(self) -> None:
        obj = _make_neg_busy()
        obj["attempt_op"]["read"] = _cam_read(active=0)
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "read_no_vacio_en_rechazo")

    def test_neg_busy_fail_mode_switched_to_free(self) -> None:
        obj = _make_neg_busy()
        obj["after_read"]["read"] = _cam_read(active=1, playing=0, mode="free", cam_id="")
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "modo_cambiado_tras_busy")

    def test_neg_busy_fail_path_stopped_prematurely(self) -> None:
        obj = _make_neg_busy()
        obj["after_read"]["read"]["cam"]["playing"] = 0
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "camino_detenido_prematuramente_tras_busy")

    def test_neg_busy_fail_marks_altered(self) -> None:
        obj = _make_neg_busy()
        obj["after_read"]["read"]["cam"]["marks"] = []
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["reason"], "marcas_alteradas_tras_busy")

    def test_neg_busy_inconcluso_step_not_playing_before(self) -> None:
        obj = _make_neg_busy()
        obj["before_read"]["read"] = _cam_read(active=0)
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "precondicion_no_playing")

    def test_neg_busy_inconcluso_path_finished_during_test(self) -> None:
        obj = _make_neg_busy()
        obj["after_read"]["read"]["cam"]["playing"] = 0
        obj["after_read"]["read"]["cam"]["t_ms"] = 6000
        res = self._eval(obj)
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["reason"], "camino_termino_durante_prueba_busy")


if __name__ == "__main__":
    unittest.main()
