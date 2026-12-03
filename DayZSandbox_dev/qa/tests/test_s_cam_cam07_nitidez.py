"""Tests del umbral de nitidez del sujeto en CAM-07 y CAM-08 (t1)."""

import math
import sys
import unittest
from pathlib import Path

_QA_DIR = Path(__file__).resolve().parents[1]
if str(_QA_DIR) not in sys.path:
    sys.path.insert(0, str(_QA_DIR))

import s_cam_eval

_IMG_W = 64
_IMG_H = 64
_AMP_REF = 50.0
_ROI_BG = [0.0625, 0.0625, 0.4375, 0.4375]      # [4, 28) x [4, 28)
_ROI_SUBJ = [0.5625, 0.5625, 0.9375, 0.9375]    # [36, 60) x [36, 60)


def _make_gray(bg_ratio: float, subj_ratio: float) -> list[list[float]]:
    """Construye una imagen 64x64 cuya var_lap en cada ROI es ratio * var_lap(1.0)."""
    grid = [[128.0 for _ in range(_IMG_W)] for _ in range(_IMG_H)]
    amp_bg = _AMP_REF * math.sqrt(bg_ratio)
    amp_subj = _AMP_REF * math.sqrt(subj_ratio)
    # Relleno con margen de 2 px alrededor de cada ROI para que el borde
    # interior del Laplaciano 3x3 use solo píxeles de su propio patrón.
    for y in range(2, 30):
        row = grid[y]
        for x in range(2, 30):
            row[x] = 128.0 + (amp_bg if (x + y) % 2 == 0 else -amp_bg)
    for y in range(34, 62):
        row = grid[y]
        for x in range(34, 62):
            row[x] = 128.0 + (amp_subj if (x + y) % 2 == 0 else -amp_subj)
    return grid


def _pose_nk(extra: dict | None = None) -> dict:
    nk = {
        "active_b": 1.0,
        "enable_b": 1.0,
        "fov_rad": 0.70,
        "m00": 1.0, "m01": 0.0, "m02": 0.0,
        "m10": 0.0, "m11": 1.0, "m12": 0.0,
        "m20": 0.0, "m21": 0.0, "m22": 1.0,
        "pitch_deg": 0.0,
        "roll_deg": 0.0,
        "sent_focus_blur": 0.6,
        "sent_focus_dist_m": 3.5,
        "set_focus_calls_n": 1.0,
        "x_m": 0.0,
        "y_m": 0.0,
        "yaw_deg": 0.0,
        "z_m": 0.0,
    }
    if extra:
        nk.update(extra)
    return nk


def _base_rois() -> dict:
    return {
        "max_bracket_span_ms": 250.0,
        "max_pair_skew_ms": 150.0,
        "min_window_h": _IMG_H,
        "min_window_w": _IMG_W,
        "phase_windows_ms": {
            "t1": [0.0, 150.0],
            "t2": [1300.0, 1700.0],
            "t3": [2800.0, 3200.0],
            "t4": [5550.0, 6000.0],
        },
        "roi_bg_50m": list(_ROI_BG),
        "roi_subject_2m": list(_ROI_SUBJ),
    }


def _base_cam07_samples() -> dict:
    """Escena válida para CAM-06 y CAM-07 con sujeto a 0,57 en near2m y 0,01 en far50m."""
    sharp = _make_gray(1.0, 1.0)
    near2m = _make_gray(0.10, 0.57)
    far50m = _make_gray(1.0, 0.01)

    scenario = [
        {"ev": "dof_config", "mode": "offline", "phase": "SCAM-S0"},
    ]
    gray_cache = {
        "dof_before_reject.bmp": sharp,
        "dof_ctrl_far50m.bmp": far50m,
        "dof_ctrl_near2m.bmp": near2m,
        "dof_ctrl_noblur.bmp": sharp,
        "dof_ctrl_noblur_repeat.bmp": sharp,
    }

    for j in range(1, 5):
        nk = _pose_nk()
        scenario.append(
            {"ev": "state", "op_id": f"pre_{j}", "phase": "SCAM-S4", "read_nk": dict(nk), "step": f"pre_{j}"}
        )
        if j == 1:
            scenario.append(
                {
                    "ev": "capture",
                    "file": "dof_before_reject.bmp",
                    "phase": "SCAM-S4",
                    "window_h": _IMG_H,
                    "window_w": _IMG_W,
                }
            )
        scenario.append(
            {
                "ev": "op",
                "op_id": f"neg_{j}",
                "phase": "SCAM-S4",
                "reason": "bad_args",
                "status": "rejected",
                "step": f"neg_{j}",
            }
        )
        scenario.append(
            {"ev": "state", "op_id": f"post_{j}", "phase": "SCAM-S4", "read_nk": dict(nk), "step": f"post_{j}"}
        )
        scenario.append(
            {
                "ev": "capture",
                "file": f"dof_after_reject_{j}.bmp",
                "phase": "SCAM-S4",
                "window_h": _IMG_H,
                "window_w": _IMG_W,
            }
        )
        gray_cache[f"dof_after_reject_{j}.bmp"] = sharp

    for tag, fname in (
        ("noblur", "dof_ctrl_noblur.bmp"),
        ("near2m", "dof_ctrl_near2m.bmp"),
        ("far50m", "dof_ctrl_far50m.bmp"),
    ):
        nk = _pose_nk()
        scenario.append(
            {"ev": "state", "op_id": f"ctrl_{tag}_pre", "phase": "SCAM-S4", "read_nk": dict(nk), "step": f"ctrl_{tag}_pre"}
        )
        scenario.append(
            {
                "ev": "capture",
                "file": fname,
                "phase": "SCAM-S4",
                "post_step": f"ctrl_{tag}_post",
                "pre_step": f"ctrl_{tag}_pre",
                "window_h": _IMG_H,
                "window_w": _IMG_W,
            }
        )
        scenario.append(
            {"ev": "state", "op_id": f"ctrl_{tag}_post", "phase": "SCAM-S4", "read_nk": dict(nk), "step": f"ctrl_{tag}_post"}
        )

    scenario.append(
        {
            "ev": "state",
            "op_id": "post_reset",
            "phase": "SCAM-S4",
            "read_nk": _pose_nk({"sent_focus_blur": 0.0, "sent_focus_dist_m": 0.0}),
            "step": "post_reset",
        }
    )

    return {
        "_gray_cache": gray_cache,
        "captures": {},
        "fixtures_paths": {},
        "fixtures_rois": _base_rois(),
        "manifest": {"build": "offline"},
        "path_bad_columns": {},
        "paths": {},
        "scenario": scenario,
    }


def _base_cam08_samples() -> dict:
    """Escena válida para CAM-08 con sujeto en t1 a 0,57 respecto a fix_t1."""
    samples = _base_cam07_samples()
    scenario = samples["scenario"]
    gray_cache = samples["_gray_cache"]

    dof_var_keys = [
        {
            "focus_blur": 1.0, "focus_dist_m": 2.0, "fov_rad": 0.70,
            "pitch_deg": 0.0, "pos_x_m": 0.0, "pos_y_rel_m": 0.0, "pos_z_m": 0.0,
            "roll_deg": 0.0, "t_s": 0.0, "yaw_deg": 0.0,
        },
        {
            "focus_blur": 1.0, "focus_dist_m": 50.0, "fov_rad": 0.70,
            "pitch_deg": 0.0, "pos_x_m": 0.0, "pos_y_rel_m": 0.0, "pos_z_m": 0.0,
            "roll_deg": 0.0, "t_s": 3.0, "yaw_deg": 0.0,
        },
        {
            "focus_blur": 1.0, "focus_dist_m": 2.0, "fov_rad": 0.70,
            "pitch_deg": 0.0, "pos_x_m": 0.0, "pos_y_rel_m": 0.0, "pos_z_m": 0.0,
            "roll_deg": 0.0, "t_s": 6.0, "yaw_deg": 0.0,
        },
    ]
    samples["fixtures_paths"] = {
        "paths": {"dof_var_6s": {"keys": dof_var_keys, "pos_mode": "linear"}}
    }

    var_rows = []
    fix_rows = []
    for i in range(121):
        dtsum_ms = i * 50.0
        t_s = dtsum_ms / 1000.0
        ref_dist = (
            2.0 + (48.0 * t_s / 3.0)
            if t_s <= 3.0
            else 50.0 - (48.0 * (t_s - 3.0) / 3.0)
        )
        var_rows.append(
            {
                "dtsum_ms": dtsum_ms,
                "frame": float(100 + i),
                "sent_focus_blur": 1.0,
                "sent_focus_dist_m": ref_dist,
                "seq_n": float(i),
                "set_focus_calls_n": float(10 + i),
            }
        )
        fix_rows.append(
            {
                "dtsum_ms": dtsum_ms,
                "frame": float(300 + i),
                "sent_focus_blur": 0.0,
                "sent_focus_dist_m": 50.0,
                "seq_n": float(i),
                "set_focus_calls_n": float(200 + i),
            }
        )
    samples["paths"]["path_dof_var"] = var_rows
    samples["paths"]["path_dof_fix"] = fix_rows

    phase_dts = ((1, 50.0), (2, 1500.0), (3, 3000.0), (4, 5750.0))
    for path_name, prefix in (("dof_var_6s", "var"), ("dof_fixed_6s", "fix")):
        for k, dt_ms in phase_dts:
            pre_step = f"{path_name}_t{k}_pre"
            post_step = f"{path_name}_t{k}_post"
            scenario.append(
                {
                    "ev": "state",
                    "op_id": pre_step,
                    "phase": "SCAM-S4",
                    "read_nk": {"cam_dtsum_ms": dt_ms},
                    "step": pre_step,
                }
            )
            scenario.append(
                {
                    "ev": "state",
                    "op_id": post_step,
                    "phase": "SCAM-S4",
                    "read_nk": {"cam_dtsum_ms": dt_ms},
                    "step": post_step,
                }
            )
            scenario.append(
                {
                    "ev": "capture",
                    "file": f"{prefix}_t{k}.bmp",
                    "phase": "SCAM-S4",
                    "post_step": post_step,
                    "pre_step": pre_step,
                    "window_h": _IMG_H,
                    "window_w": _IMG_W,
                }
            )
            scenario.append(
                {
                    "ev": "phase",
                    "path": path_name,
                    "phase": "SCAM-S4",
                    "phase_k": k,
                    "post_dtsum_ms": dt_ms,
                    "post_step": post_step,
                    "pre_dtsum_ms": dt_ms,
                    "pre_step": pre_step,
                }
            )

    scenario.append(
        {
            "ev": "state",
            "op_id": "post_dof_var",
            "phase": "SCAM-S4",
            "read_nk": {"frame": 250.0, "sent_focus_blur": 0.0, "sent_focus_dist_m": 0.0},
            "read_sk": {"cam_job_state": ""},
            "step": "post_dof_var",
        }
    )
    scenario.append(
        {
            "ev": "state",
            "op_id": "post_dof_fix",
            "phase": "SCAM-S4",
            "read_nk": {"frame": 450.0, "sent_focus_blur": 0.0, "sent_focus_dist_m": 0.0},
            "read_sk": {"cam_job_state": ""},
            "step": "post_dof_fix",
        }
    )

    sharp = _make_gray(1.0, 1.0)
    for k in (1, 2, 3, 4):
        gray_cache[f"fix_t{k}.bmp"] = sharp
    gray_cache["var_t1.bmp"] = _make_gray(0.10, 0.57)
    gray_cache["var_t2.bmp"] = _make_gray(0.50, 0.50)
    gray_cache["var_t3.bmp"] = _make_gray(1.0, 0.01)
    gray_cache["var_t4.bmp"] = _make_gray(0.10, 0.57)

    return samples


class TestSCamSubjectSharpness(unittest.TestCase):
    def test_cam07_subject_057_passes(self):
        samples = _base_cam07_samples()
        res = s_cam_eval._check_cam_07(samples)
        self.assertEqual(res["status"], "pass", res)

    def test_cam07_subject_049_fails(self):
        samples = _base_cam07_samples()
        samples["_gray_cache"]["dof_ctrl_near2m.bmp"] = _make_gray(0.10, 0.49)
        res = s_cam_eval._check_cam_07(samples)
        self.assertEqual(res["status"], "fail", res)
        self.assertEqual(res["detail"], "subject_not_sharp_near2m")

    def test_cam07_subject_057_same_at_far50m_fails_selectivity(self):
        samples = _base_cam07_samples()
        samples["_gray_cache"]["dof_ctrl_far50m.bmp"] = _make_gray(1.0, 0.57)
        res = s_cam_eval._check_cam_07(samples)
        self.assertEqual(res["status"], "fail", res)
        self.assertEqual(res["detail"], "subject_not_selective_near2m_vs_far50m")

    def test_cam07_missing_far50m_is_missing(self):
        samples = _base_cam07_samples()
        del samples["_gray_cache"]["dof_ctrl_far50m.bmp"]
        res = s_cam_eval._check_cam_07(samples)
        self.assertEqual(res["status"], "missing", res)

    def test_cam08_t1_subject_057_passes(self):
        samples = _base_cam08_samples()
        res = s_cam_eval._check_cam_08(samples)
        self.assertEqual(res["status"], "pass", res)

    def test_cam08_t1_subject_049_fails(self):
        samples = _base_cam08_samples()
        samples["_gray_cache"]["var_t1.bmp"] = _make_gray(0.10, 0.49)
        res = s_cam_eval._check_cam_08(samples)
        self.assertEqual(res["status"], "fail", res)
        self.assertEqual(res["detail"], "subject_not_sharp_t1")


if __name__ == "__main__":
    unittest.main()
