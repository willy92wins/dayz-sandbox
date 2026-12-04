"""Pruebas offline R3 (DPI + preconfirm). Fuera del oraculo."""
import ctypes
import datetime
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

QA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(QA))
import s_cam_run  # noqa: E402


class TestScamR3DpiPreconfirm(unittest.TestCase):
    def setUp(self):
        s_cam_run._DPI_AWARE_DONE = False
        s_cam_run._DPI_AWARE_RESULT = ""

    def test_dpi_order_per_monitor_v2_first(self):
        calls = []

        class FakeUser:
            def SetProcessDpiAwarenessContext(self, ctx):
                calls.append(("ctx", ctypes.c_ssize_t(ctx.value).value))
                return 1

            def SetProcessDPIAware(self):
                calls.append(("legacy",))
                return 1

        class FakeShcore:
            def SetProcessDpiAwareness(self, v):
                calls.append(("aware", int(v)))
                return 0

        class FakeWindll:
            user32 = FakeUser()
            shcore = FakeShcore()

        orig = getattr(ctypes, "windll", None)
        ctypes.windll = FakeWindll()
        try:
            s_cam_run._DPI_AWARE_DONE = False
            result = s_cam_run.ensure_process_dpi_aware()
            result2 = s_cam_run.ensure_process_dpi_aware()
        finally:
            if orig is None:
                delattr(ctypes, "windll")
            else:
                ctypes.windll = orig
        self.assertEqual(result, "per_monitor_v2")
        self.assertEqual(result2, "per_monitor_v2")
        self.assertEqual(calls, [("ctx", -4)])

    def test_dpi_fallback_then_unavailable_without_windll(self):
        orig = getattr(ctypes, "windll", None)
        if hasattr(ctypes, "windll"):
            delattr(ctypes, "windll")
        try:
            s_cam_run._DPI_AWARE_DONE = False
            result = s_cam_run.ensure_process_dpi_aware()
        finally:
            if orig is not None:
                ctypes.windll = orig
        self.assertEqual(result, "no_windll")

    def test_dpi_fallback_order_when_context_raises(self):
        calls = []

        class FakeUser:
            def SetProcessDpiAwarenessContext(self, ctx):
                calls.append(("ctx", ctypes.c_ssize_t(ctx.value).value))
                raise OSError("no")

            def SetProcessDPIAware(self):
                calls.append(("legacy",))
                return 1

        class FakeShcore:
            def SetProcessDpiAwareness(self, v):
                calls.append(("aware", int(v)))
                return 0

        class FakeWindll:
            user32 = FakeUser()
            shcore = FakeShcore()

        orig = getattr(ctypes, "windll", None)
        ctypes.windll = FakeWindll()
        try:
            s_cam_run._DPI_AWARE_DONE = False
            result = s_cam_run.ensure_process_dpi_aware()
        finally:
            if orig is None:
                delattr(ctypes, "windll")
            else:
                ctypes.windll = orig
        self.assertEqual(result, "per_monitor")
        self.assertEqual(calls[0], ("ctx", -4))
        self.assertEqual(calls[1], ("aware", 2))

    def test_dpi_call_that_returns_failure_is_not_success(self):
        class FakeUser:
            def SetProcessDpiAwarenessContext(self, ctx):
                return 0

            def SetProcessDPIAware(self):
                return 0

        class FakeShcore:
            def SetProcessDpiAwareness(self, v):
                return -2147024891  # E_ACCESSDENIED

        class FakeWindll:
            user32 = FakeUser()
            shcore = FakeShcore()

        orig = getattr(ctypes, "windll", None)
        ctypes.windll = FakeWindll()
        try:
            result = s_cam_run.ensure_process_dpi_aware()
        finally:
            if orig is None:
                delattr(ctypes, "windll")
            else:
                ctypes.windll = orig
        self.assertEqual(result, "unavailable")

    @unittest.skipUnless(sys.platform == "win32", "API de Windows")
    def test_dpi_awareness_is_real_in_a_fresh_process(self):
        code = (
            "import ctypes, sys; sys.path.insert(0, sys.argv[1]); import s_cam_run; "
            "s_cam_run.ensure_process_dpi_aware(); u = ctypes.windll.user32; "
            "u.GetThreadDpiAwarenessContext.restype = ctypes.c_void_p; "
            "print(u.GetAwarenessFromDpiAwarenessContext(ctypes.c_void_p(u.GetThreadDpiAwarenessContext())))"
        )
        out = subprocess.run([sys.executable, "-c", code, str(QA)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), "2", out.stderr)  # DPI_AWARENESS_PER_MONITOR_AWARE

    def test_preconfirm_valid_file(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        text = (
            "dof=si\nventana=si\norigen=confirmar_scam_s0.ps1\nutc="
            + now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            + "\n"
        )
        ok, reason = s_cam_run.preconfirm_file_is_valid(text, now_utc=now)
        self.assertTrue(ok, reason)
        self.assertEqual(reason, "ok")

    def test_preconfirm_expired_asks(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        old = now - datetime.timedelta(minutes=31)
        text = (
            "dof=si\nventana=si\norigen=confirmar_scam_s0.ps1\nutc="
            + old.replace(microsecond=0).isoformat().replace("+00:00", "Z")
            + "\n"
        )
        ok, reason = s_cam_run.preconfirm_file_is_valid(text, now_utc=now)
        self.assertFalse(ok)
        self.assertEqual(reason, "utc_age")

    def test_preconfirm_env_records_operator_done(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        recorded = []

        class Ctx:
            def record_scenario(self, ev):
                recorded.append(ev)

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "preconfirm.txt"
            path.write_text(
                "dof=si\nventana=si\norigen=confirmar_scam_s0.ps1\nutc="
                + now.replace(microsecond=0).isoformat().replace("+00:00", "Z")
                + "\n",
                encoding="utf-8",
            )
            prev = os.environ.get("DSBX_QA_SCAM_S0_PRECONFIRM")
            os.environ["DSBX_QA_SCAM_S0_PRECONFIRM"] = str(path)
            try:
                self.assertTrue(s_cam_run.try_scam_s0_preconfirm(Ctx()))
            finally:
                if prev is None:
                    os.environ.pop("DSBX_QA_SCAM_S0_PRECONFIRM", None)
                else:
                    os.environ["DSBX_QA_SCAM_S0_PRECONFIRM"] = prev
        self.assertEqual(recorded[0]["ev"], "operator_done")
        self.assertEqual(recorded[0]["mode"], "preconfirm")
        self.assertEqual(recorded[0]["action"], "confirm_dof_and_windowed")

    def test_pathncol_does_not_include_ovl_vis_src(self):
        src = (
            QA / "probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Cam.c"
        ).read_text(encoding="utf-8")
        start = src.index("m_PathNcol = new array<string>();")
        end = src.index("m_SampleNcol = new array<string>();")
        block = src[start:end]
        self.assertNotIn('Insert("ovl_vis_src")', block)
        self.assertNotIn('Insert("ovl_vis_name")', block)
        self.assertIn('Insert("ovl_vis_b")', block)
        self.assertIn('AddNk(res.read, "ovl_vis_src"', src)


if __name__ == "__main__":
    unittest.main()
