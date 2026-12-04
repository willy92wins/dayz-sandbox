"""Pruebas unitarias de parada de camino (path_hold) en CAM-03 y CAM-09."""

import sys
import tempfile
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import s_cam_eval
from tests import test_s_cam_offline as tso

HOLD_INDEX = 120  # dtsum_ms == 2000.0 en linear_hud_6s (361 filas, 6000 ms)
HOLD_FRAMES = 15


def _nk_from_row(row: dict, *, frame: float, tick: float | None = None) -> dict:
    return tso._pose_nk(
        row["x_m"],
        row["y_m"],
        row["z_m"],
        row["yaw_deg"],
        row["pitch_deg"],
        row["roll_deg"],
        row["fov_rad"],
        cam_dtsum=row["dtsum_ms"],
        frame=frame,
        tick=row["tick_ms"] if tick is None else tick,
        aux=0.0,
    )


def _apply_frame_jump(path: Path, after_index: int, delta_frames: float) -> list[dict]:
    rows = tso._read_path_dicts(path)
    dt = tso.PATH_DURATION_MS / float(tso.PATH_COUNT - 1)
    for i in range(after_index + 1, len(rows)):
        rows[i]["frame"] = float(rows[i]["frame"]) + float(delta_frames)
        if delta_frames > 0:
            rows[i]["tick_ms"] = float(rows[i]["tick_ms"]) + float(delta_frames) * dt
    tso._write_path_jsonl(path, rows)
    return rows


def _write_held_run(part_dir: Path, *, jump_index: int = HOLD_INDEX) -> tuple[Path, dict]:
    """Corrida sana de S-cam con parada en linear_hud_6s a los 2000 ms."""
    tso.write_healthy(part_dir)
    samples = part_dir / "samples"
    hud_path = samples / "path_linear_hud.jsonl"
    hud_rows = _apply_frame_jump(hud_path, jump_index, HOLD_FRAMES)
    hold_row = hud_rows[HOLD_INDEX]
    hold_frame = float(hold_row["frame"])
    dt = tso.PATH_DURATION_MS / float(tso.PATH_COUNT - 1)

    pre_nk = _nk_from_row(
        hold_row,
        frame=hold_frame + 4.0,
        tick=float(hold_row["tick_ms"]) + 4.0 * dt,
    )
    post_nk = _nk_from_row(
        hold_row,
        frame=hold_frame + 11.0,
        tick=float(hold_row["tick_ms"]) + 11.0 * dt,
    )
    clean_nk = _nk_from_row(hold_row, frame=hold_frame)

    def mutate_scenario(rows: list[dict]) -> None:
        for row in rows:
            if row.get("phase") != "SCAM-S3":
                continue
            if row.get("ev") == "state" and row.get("step") == "pre_cap":
                row["read_nk"] = dict(pre_nk)
            elif row.get("ev") == "state" and row.get("step") == "post_cap":
                row["read_nk"] = dict(post_nk)
            elif row.get("ev") == "state" and row.get("step") == "clean_ref_state":
                row["read_nk"] = dict(clean_nk)
            elif row.get("ev") == "capture" and row.get("file") == "hud_during.bmp":
                row["frame"] = hold_frame + 7.0
                row["capture_tick_ms"] = float(hold_row["tick_ms"]) + 7.0 * dt

    tso._rewrite_jsonl(samples / "scenario.jsonl", mutate_scenario)
    return part_dir, hold_row


def _check_map(verdict: dict) -> dict[str, dict]:
    return {check["id"]: check for check in verdict["checks"]}


class TestSCamCam09Hold(unittest.TestCase):
    def test_valid_hold_passes_cam03_and_cam09(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir, _ = _write_held_run(Path(tmp) / "run")
            verdict = s_cam_eval.evaluate(pdir)
            checks = _check_map(verdict)
            self.assertEqual(checks["CAM-03"]["status"], "pass", checks["CAM-03"])
            self.assertEqual(checks["CAM-09"]["status"], "pass", checks["CAM-09"])
            self.assertEqual(verdict["exit_code"], 0, verdict)

    def test_jump_at_other_dtsum_fails_cam03(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir, _ = _write_held_run(Path(tmp) / "run", jump_index=180)
            verdict = s_cam_eval.evaluate(pdir)
            checks = _check_map(verdict)
            self.assertEqual(checks["CAM-03"]["status"], "fail", checks["CAM-03"])
            self.assertEqual(
                checks["CAM-03"]["detail"],
                "path_linear_hud_frame_not_contiguous",
                checks["CAM-03"],
            )

    def test_two_jumps_in_path_linear_hud_fails_cam03(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir, _ = _write_held_run(Path(tmp) / "run")
            _apply_frame_jump(pdir / "samples" / "path_linear_hud.jsonl", 180, 10.0)
            verdict = s_cam_eval.evaluate(pdir)
            checks = _check_map(verdict)
            self.assertEqual(checks["CAM-03"]["status"], "fail", checks["CAM-03"])
            self.assertEqual(
                checks["CAM-03"]["detail"],
                "path_linear_hud_frame_not_contiguous",
                checks["CAM-03"],
            )

    def test_jump_in_path_catmull_scripted_fails_cam03(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir, _ = _write_held_run(Path(tmp) / "run")
            _apply_frame_jump(
                pdir / "samples" / "path_catmull_scripted.jsonl",
                HOLD_INDEX,
                HOLD_FRAMES,
            )
            verdict = s_cam_eval.evaluate(pdir)
            checks = _check_map(verdict)
            self.assertEqual(checks["CAM-03"]["status"], "fail", checks["CAM-03"])
            self.assertEqual(
                checks["CAM-03"]["detail"],
                "path_catmull_scripted_frame_not_contiguous",
                checks["CAM-03"],
            )

    def test_backward_jump_at_hold_dtsum_fails_cam03(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir, _ = _write_held_run(Path(tmp) / "run")
            hud_path = pdir / "samples" / "path_linear_hud.jsonl"
            rows = tso._read_path_dicts(hud_path)
            for i in range(HOLD_INDEX + 1, len(rows)):
                rows[i]["frame"] = float(rows[i]["frame"]) - (HOLD_FRAMES + 5.0)
            tso._write_path_jsonl(hud_path, rows)
            verdict = s_cam_eval.evaluate(pdir)
            checks = _check_map(verdict)
            self.assertEqual(checks["CAM-03"]["status"], "fail", checks["CAM-03"])
            self.assertEqual(
                checks["CAM-03"]["detail"],
                "path_linear_hud_frame_not_contiguous",
                checks["CAM-03"],
            )

    def test_distinct_dtsum_readings_with_jump_fails_cam03(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir, _ = _write_held_run(Path(tmp) / "run")

            def mutate(rows: list[dict]) -> None:
                for row in rows:
                    if (
                        row.get("ev") == "state"
                        and row.get("phase") == "SCAM-S3"
                        and row.get("step") == "post_cap"
                    ):
                        row["read_nk"]["cam_dtsum_ms"] = (
                            float(row["read_nk"]["cam_dtsum_ms"]) + 50.0
                        )

            tso._rewrite_jsonl(pdir / "samples" / "scenario.jsonl", mutate)
            verdict = s_cam_eval.evaluate(pdir)
            checks = _check_map(verdict)
            self.assertEqual(checks["CAM-03"]["status"], "fail", checks["CAM-03"])
            self.assertEqual(
                checks["CAM-03"]["detail"],
                "path_linear_hud_frame_not_contiguous",
                checks["CAM-03"],
            )
            self.assertEqual(checks["CAM-09"]["status"], "missing", checks["CAM-09"])

    def test_post_cap_moved_during_hold_is_missing_in_cam09(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir, _ = _write_held_run(Path(tmp) / "run")

            def mutate(rows: list[dict]) -> None:
                for row in rows:
                    if (
                        row.get("ev") == "state"
                        and row.get("phase") == "SCAM-S3"
                        and row.get("step") == "post_cap"
                    ):
                        row["read_nk"]["x_m"] = float(row["read_nk"]["x_m"]) + 0.2

            tso._rewrite_jsonl(pdir / "samples" / "scenario.jsonl", mutate)
            verdict = s_cam_eval.evaluate(pdir)
            checks = _check_map(verdict)
            self.assertEqual(checks["CAM-09"]["status"], "missing", checks["CAM-09"])
            self.assertEqual(
                checks["CAM-09"]["detail"],
                "capture_post_not_anchored",
                checks["CAM-09"],
            )

    def test_reading_frame_before_anchor_row_is_missing_in_cam09(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir, hold_row = _write_held_run(Path(tmp) / "run")
            hold_frame = float(hold_row["frame"])

            def mutate(rows: list[dict]) -> None:
                for row in rows:
                    if (
                        row.get("ev") == "state"
                        and row.get("phase") == "SCAM-S3"
                        and row.get("step") == "pre_cap"
                    ):
                        row["read_nk"]["frame"] = hold_frame - 1.0

            tso._rewrite_jsonl(pdir / "samples" / "scenario.jsonl", mutate)
            verdict = s_cam_eval.evaluate(pdir)
            checks = _check_map(verdict)
            self.assertEqual(checks["CAM-09"]["status"], "missing", checks["CAM-09"])
            self.assertEqual(
                checks["CAM-09"]["detail"],
                "capture_pre_not_anchored",
                checks["CAM-09"],
            )


if __name__ == "__main__":
    unittest.main()
