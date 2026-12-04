"""Pruebas r4 de la implementacion S-cam (fuera del oraculo)."""
from pathlib import Path
import unittest

QA = Path(__file__).resolve().parents[1]
CAM_C = QA / "probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Cam.c"
RUN_PY = QA / "s_cam_run.py"
FAKE_PY = QA / "fake_ext_cam.py"


class TestScamR4Impl(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cam = CAM_C.read_text(encoding="utf-8")
        cls.run_src = RUN_PY.read_text(encoding="utf-8")
        cls.fake = FAKE_PY.read_text(encoding="utf-8")

    def test_cam02_free_cam_reads_input_without_focus(self):
        self.assertIn('LocalValue("UAMoveForward", false)', self.cam)
        self.assertIn("_VK_CODES", self.run_src)

    def test_cam03_path_warmup_before_dtsum(self):
        self.assertIn("m_PathWarmupLeft", self.cam)
        self.assertIn("m_PathWarmupLeft = 6", self.cam)
        self.assertIn("if (m_PathWarmupLeft > 0)", self.cam)

    def test_cam06_cam09_crosshair_is_engine_noise_and_hud_off(self):
        self.assertIn('n.IndexOf("cross")', self.cam)
        self.assertIn("hud.ShowHud(false)", self.cam)

    def test_cam07_override_dof_from_apply_cam_focus(self):
        self.assertIn("g_Game.OverrideDOF(true, distM, focusLen, focusLenNear, blur * blurMul, depthOffset)", self.cam)
        self.assertIn("g_Game.OverrideDOF(false, 0.0, 0.0, 0.0, 0.0, 1.0)", self.cam)
        self.assertNotIn("Depth of Field activado en Opciones", self.run_src)

    def test_cam08_path_hold_brackets_capture(self):
        self.assertIn('GetNum(args, "path_hold_b", holdB)', self.cam)
        self.assertIn('"path_hold_b"', self.fake)
        self.assertIn("path_hold=1.0", self.run_src)
        self.assertIn("path_hold=0.0", self.run_src)

    def test_cam10_defer_camera_destroy_on_job_end(self):
        self.assertIn("m_PendingDestroyCameras", self.cam)
        self.assertIn("m_PendingDestroyCameras = true", self.cam)
        self.assertIn("pre_stop_hold", self.run_src)


if __name__ == "__main__":
    unittest.main()
