"""Regresiones de la fusion SCAM real r1 (fuera del oraculo).

Cada test es rojo con el codigo previo al arreglo: fija el comportamiento
que la corrida real necesita para CAM-02/05/06/09/10.
"""
from pathlib import Path
import json
import math
import unittest

import s_cam_eval

QA = Path(__file__).resolve().parents[1]
CAM_C = QA / "probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Cam.c"
RUN_PY = QA / "s_cam_run.py"
FAKE_PY = QA / "fake_ext_cam.py"
PATHS_FX = QA / "fixtures/s_cam_paths.json"
EVID = QA.parent.parent / "_encargo/scamr1/evidencia/path_catmull_scripted.jsonl"


def _ref_yaw_deg(keys, t_s):
    d = s_cam_eval._ref_dir(keys, t_s)
    return math.degrees(math.atan2(d[0], d[2]))


class TestScamFusionCamr1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cam = CAM_C.read_text(encoding="utf-8")
        cls.run_src = RUN_PY.read_text(encoding="utf-8")
        cls.fake = FAKE_PY.read_text(encoding="utf-8")

    def test_cam02_focus_before_injection(self):
        self.assertIn("def focus_window(", self.run_src)
        self.assertIn("def focus_dayz_window(", self.run_src)
        self.assertIn("SetForegroundWindow", self.run_src)
        self.assertIn("AttachThreadInput", self.run_src)
        # Los dos emisores (key_tap y key_hold) enfocan antes de inyectar.
        self.assertGreaterEqual(self.run_src.count("self._ensure_focus()"), 2)

    def test_cam06_capture_focus_and_printwindow(self):
        self.assertIn("PrintWindow(hwnd, mem_dc, 0x00000002)", self.run_src)
        self.assertIn("PW_RENDERFULLCONTENT", self.run_src)
        capture = self.run_src.split("def capture_window(", 1)[1]
        capture = capture.split("\ndef ", 1)[0]
        self.assertIn("focus_window(hwnd)", capture)
        self.assertIn("_capture_bgr", capture)
        # PrintWindow cuelga al cliente real: solo opt-in, nunca el primer modo por defecto.
        self.assertIn('modes = ("screen", "client")', capture)
        self.assertIn("DSBX_QA_CAPTURE_PRINTWINDOW", capture)

    def test_cam09_probe_ignores_unnamed_and_hud_panel(self):
        self.assertIn("bool ScanOverlaySubtree(Widget node, Widget hudPanel)", self.cam)
        self.assertIn("ScanOverlaySubtree(ws.GetChildren(), hudPanel)", self.cam)
        self.assertIn("hudScan.GetHudPanelWidget()", self.cam)
        self.assertIn('if (n == "")', self.cam)
        # El control positivo (m_TestOverlay) se sigue comprobando aparte.
        self.assertIn("m_TestOverlay", self.cam)

    def test_cam05_fixed_dtsum_passes_end_3s(self):
        self.assertIn("m_PathWarmupLeft = 6", self.cam)
        emit = self.cam.find("EmitPathRow(m_ActiveCamJobId, 0, 0.0")
        dtsum = self.cam.find("m_PathDtSumMs = m_PathDtSumMs + timeslice")
        self.assertGreaterEqual(emit, 0)
        self.assertGreater(dtsum, emit)
        between = self.cam[emit:dtsum]
        # La fila 0 se emite y el tick retorna antes de acumular su dt.
        self.assertIn("m_PathRow0Emitted = true", between)
        self.assertIn("return;", between)

    def test_cam05_numeric_timing_using_evidence(self):
        if not EVID.exists():
            self.skipTest("evidencia no disponible")
        rows = [
            json.loads(line)
            for line in EVID.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        fx = json.loads(PATHS_FX.read_text(encoding="utf-8"))
        keys = s_cam_eval._key_table(fx["paths"]["short_arc_6s"])
        t0 = rows[0][2]
        fixed_t = [(r[2] - t0) / 1000.0 for r in rows]
        old_t = [r[3] / 1000.0 for r in rows]

        i = min(range(len(fixed_t)), key=lambda k: abs(fixed_t[k] - 3.0))
        self.assertLessEqual(abs(fixed_t[i] - 3.0), 0.1)
        self.assertLess(fixed_t[i], 3.0)
        fixed_diff = abs(s_cam_eval._wrap180(_ref_yaw_deg(keys, fixed_t[i]) - (-179.0)))
        self.assertLess(fixed_diff, 1.0)

        j = min(range(len(old_t)), key=lambda k: abs(old_t[k] - 3.0))
        old_diff = abs(s_cam_eval._wrap180(_ref_yaw_deg(keys, old_t[j]) - (-179.0)))
        self.assertGreaterEqual(old_diff, 1.0)

    def test_cam10_sample_window_and_stop_settle(self):
        self.assertIn('"duration_ms": 6000.0', self.run_src)
        self.assertIn("_STOP_SETTLE_S = 0.30", self.run_src)
        hold = self.run_src.find('"pre_stop_hold"')
        settle = self.run_src.find("time.sleep(_STOP_SETTLE_S)")
        stop = self.run_src.find('"stop_op"')
        self.assertGreaterEqual(hold, 0)
        self.assertGreater(settle, hold)
        self.assertGreater(stop, settle)


if __name__ == "__main__":
    unittest.main()
