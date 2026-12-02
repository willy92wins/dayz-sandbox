"""Tests de regresion para saltos de frame por path_hold en CAM-08 (path_dof_fix)."""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import s_cam_eval
from tests import test_s_cam_offline as offline

# Indices en path_dof_fix (361 filas, 6000 ms) que caen en las cuatro ventanas
# de fase de s_cam_rois.json y dentro de max_pair_skew_ms respecto a dof_var_6s.
HOLD_INDEXES = {
    1: 2,    # 33.33 ms  en t1 [0, 150]
    2: 90,   # 1500.0 ms en t2 [1300, 1700]
    3: 180,  # 3000.0 ms en t3 [2800, 3200]
    4: 345,  # 5750.0 ms en t4 [5550, 6000]
}
HOLD_FRAME_JUMP = 1200.0


def _shift_frames_after(rows: list[dict], idx: int, delta: float) -> None:
    for i in range(idx + 1, len(rows)):
        rows[i]["frame"] = float(rows[i]["frame"]) + float(delta)


def _set_phase_dtsum(
    part_dir: Path, path_name: str, phase_k: int, pre_ms: float, post_ms: float
) -> None:
    def mutate(rows):
        for row in rows:
            if row.get("phase") != "SCAM-S4":
                continue
            if (
                row.get("ev") == "phase"
                and row.get("path") == path_name
                and row.get("phase_k") == phase_k
            ):
                row["pre_dtsum_ms"] = float(pre_ms)
                row["post_dtsum_ms"] = float(post_ms)
            elif row.get("ev") == "state" and row.get("step") == f"{path_name}_t{phase_k}_pre":
                row["read_nk"]["cam_dtsum_ms"] = float(pre_ms)
            elif row.get("ev") == "state" and row.get("step") == f"{path_name}_t{phase_k}_post":
                row["read_nk"]["cam_dtsum_ms"] = float(post_ms)

    offline._rewrite_jsonl(offline._scenario_path(part_dir), mutate)


def _sync_post_dof_fix_frame(part_dir: Path) -> None:
    fix_rows = offline._read_path_dicts(offline._samples(part_dir) / "path_dof_fix.jsonl")
    last_frame = float(fix_rows[-1]["frame"])

    def mutate(rows):
        for row in rows:
            if (
                row.get("ev") == "state"
                and row.get("phase") == "SCAM-S4"
                and row.get("step") == "post_dof_fix"
            ):
                row["read_nk"]["frame"] = last_frame + 10.0

    offline._rewrite_jsonl(offline._scenario_path(part_dir), mutate)


def _apply_valid_phase_holds(part_dir: Path) -> dict[int, float]:
    """Aplica los cuatro saltos de frame de path_hold alineados con sus fases."""
    fix_rows = offline._read_path_dicts(offline._samples(part_dir) / "path_dof_fix.jsonl")
    phase_dtsums = {k: float(fix_rows[idx]["dtsum_ms"]) for k, idx in HOLD_INDEXES.items()}

    def mutate_path(rows):
        for k in sorted(HOLD_INDEXES):
            _shift_frames_after(rows, HOLD_INDEXES[k], HOLD_FRAME_JUMP)

    offline._mutate_path(part_dir, "path_dof_fix", mutate_path)
    for k, dtsum in phase_dtsums.items():
        _set_phase_dtsum(part_dir, "dof_fixed_6s", k, dtsum, dtsum)
    _sync_post_dof_fix_frame(part_dir)
    return phase_dtsums


class SCamCam08HoldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._root = Path(tempfile.mkdtemp(prefix="s_cam_cam08_hold_"))
        cls._base = offline.write_healthy(cls._root / "base_hold")
        cls._phase_dtsums = _apply_valid_phase_holds(cls._base)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._root, ignore_errors=True)

    def _part(self, name: str) -> Path:
        part = self._root / name
        shutil.copytree(self._base, part)
        return part

    def test_jumps_at_phases_do_not_fail_fix_frame(self):
        """Saltos de frame en las cuatro fases de dof_fixed_6s no dan fix_frame y pasan."""
        part = self._part("jumps_at_phases")
        verdict = s_cam_eval.evaluate(part)
        checks = offline._checks_by_id(verdict)
        self.assertEqual(checks["CAM-08"]["status"], "pass", verdict)
        self.assertNotEqual(checks["CAM-08"]["detail"], "fix_frame", verdict)
        self.assertEqual(verdict["exit_code"], 0, verdict)

    def test_jump_without_phase_fails_fix_frame(self):
        """Un salto de frame fuera de cualquier fase sigue dando fail/fix_frame."""
        part = self._part("jump_without_phase")
        offline._mutate_path(
            part, "path_dof_fix", lambda rows: _shift_frames_after(rows, 50, HOLD_FRAME_JUMP)
        )
        _sync_post_dof_fix_frame(part)
        verdict = s_cam_eval.evaluate(part)
        checks = offline._checks_by_id(verdict)
        self.assertEqual(checks["CAM-08"]["status"], "fail", verdict)
        self.assertEqual(checks["CAM-08"]["detail"], "fix_frame", verdict)

    def test_two_jumps_same_phase_fails_fix_frame(self):
        """Una misma fase no puede justificar dos saltos de frame aunque ambos entren en 1 ms."""
        part = self._part("two_jumps_same_phase")
        idx = HOLD_INDEXES[2]

        def mutate(rows):
            # La fila idx+1 queda a 0.5 ms de la fase t2 (dentro de 1 ms),
            # pero t2 ya se consumo en el salto idx -> idx+1.
            rows[idx + 1]["dtsum_ms"] = float(rows[idx]["dtsum_ms"]) + 0.5
            _shift_frames_after(rows, idx + 1, HOLD_FRAME_JUMP)

        offline._mutate_path(part, "path_dof_fix", mutate)
        _sync_post_dof_fix_frame(part)
        verdict = s_cam_eval.evaluate(part)
        checks = offline._checks_by_id(verdict)
        self.assertEqual(checks["CAM-08"]["status"], "fail", verdict)
        self.assertEqual(checks["CAM-08"]["detail"], "fix_frame", verdict)

    def test_phase_pre_differs_from_post_fails_fix_frame(self):
        """Una fase con pre_dtsum_ms distinto de post_dtsum_ms no justifica el salto."""
        part = self._part("phase_pre_ne_post")
        t2_ms = self._phase_dtsums[2]
        _set_phase_dtsum(part, "dof_fixed_6s", 2, t2_ms, t2_ms + 20.0)
        verdict = s_cam_eval.evaluate(part)
        checks = offline._checks_by_id(verdict)
        self.assertEqual(checks["CAM-08"]["status"], "fail", verdict)
        self.assertEqual(checks["CAM-08"]["detail"], "fix_frame", verdict)

    def test_other_path_phase_does_not_justify_jump(self):
        """Una fase del otro camino (dof_var_6s) nunca justifica un salto en path_dof_fix."""
        part = self._part("other_path_phase")
        # Fila 87: dtsum_ms = 1450.0 ms, dentro de la ventana t2 [1300, 1700],
        # distinta de t2 de dof_fixed_6s (1500.0 ms).
        other_idx = 87
        other_ms = float(
            offline._read_path_dicts(offline._samples(part) / "path_dof_fix.jsonl")[other_idx][
                "dtsum_ms"
            ]
        )
        _set_phase_dtsum(part, "dof_var_6s", 2, other_ms, other_ms)
        offline._mutate_path(
            part, "path_dof_fix", lambda rows: _shift_frames_after(rows, other_idx, HOLD_FRAME_JUMP)
        )
        _sync_post_dof_fix_frame(part)
        verdict = s_cam_eval.evaluate(part)
        checks = offline._checks_by_id(verdict)
        self.assertEqual(checks["CAM-08"]["status"], "fail", verdict)
        self.assertEqual(checks["CAM-08"]["detail"], "fix_frame", verdict)

    def test_backward_frame_in_phase_fails_fix_frame(self):
        """Un salto de frame hacia atras dentro de una fase es siempre fail/fix_frame."""
        part = self._part("backward_frame_in_phase")
        offline._mutate_path(
            part,
            "path_dof_fix",
            lambda rows: _shift_frames_after(rows, HOLD_INDEXES[2], -(HOLD_FRAME_JUMP + 5.0)),
        )
        _sync_post_dof_fix_frame(part)
        verdict = s_cam_eval.evaluate(part)
        checks = offline._checks_by_id(verdict)
        self.assertEqual(checks["CAM-08"]["status"], "fail", verdict)
        self.assertEqual(checks["CAM-08"]["detail"], "fix_frame", verdict)

    def test_zero_frame_step_in_phase_fails_fix_frame(self):
        """Un salto de 0 frames (frame repetido) dentro de una fase es siempre fail/fix_frame."""
        part = self._part("zero_frame_step_in_phase")
        offline._mutate_path(
            part,
            "path_dof_fix",
            lambda rows: _shift_frames_after(rows, HOLD_INDEXES[2], -(HOLD_FRAME_JUMP + 1.0)),
        )
        _sync_post_dof_fix_frame(part)
        verdict = s_cam_eval.evaluate(part)
        checks = offline._checks_by_id(verdict)
        self.assertEqual(checks["CAM-08"]["status"], "fail", verdict)
        self.assertEqual(checks["CAM-08"]["detail"], "fix_frame", verdict)


if __name__ == "__main__":
    unittest.main()
