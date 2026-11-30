import unittest
from unittest import mock

import s_cam_run


class CaptureHwndRetryTests(unittest.TestCase):
    def test_missing_window_retries_then_reports_visible_titles(self):
        with mock.patch.object(s_cam_run, "find_dayz_window", return_value=None) as f, mock.patch.object(
            s_cam_run.time, "sleep"
        ) as sl, mock.patch.object(s_cam_run, "_visible_window_titles", return_value="'x':1x1"):
            with self.assertRaises(RuntimeError) as cm:
                s_cam_run.capture_window(None, "unused.bmp")
        self.assertEqual(f.call_count, 20)
        self.assertEqual(sl.call_count, 20)
        self.assertIn("visibles: 'x':1x1", str(cm.exception))

    def test_window_appearing_late_is_used(self):
        seq = [None, None, 4242]
        with mock.patch.object(s_cam_run, "find_dayz_window", side_effect=seq), mock.patch.object(
            s_cam_run.time, "sleep"
        ), mock.patch.object(s_cam_run, "focus_window", side_effect=RuntimeError("stop-after-hwnd")):
            with self.assertRaises(RuntimeError) as cm:
                s_cam_run.capture_window(None, "unused.bmp")
        self.assertIn("stop-after-hwnd", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
