import unittest
from unittest import mock

import s_cam_run


class CaptureHwndRetryTests(unittest.TestCase):
    def test_missing_window_retries_then_reports_visible_titles(self):
        with mock.patch.object(s_cam_run, "find_dayz_window", return_value=None) as f, \
                mock.patch.object(s_cam_run.time, "sleep") as sl, \
                mock.patch.object(s_cam_run, "_visible_window_titles", return_value="'x':1x1"), \
                mock.patch.object(s_cam_run, "_restore_dayz_window_by_process", return_value=None) as rp, \
                mock.patch.object(s_cam_run, "_dayz_process_windows", return_value=[]):
            with self.assertRaises(RuntimeError) as cm:
                s_cam_run.capture_window(None, "unused.bmp")
        self.assertEqual(f.call_count, 20)
        self.assertEqual(sl.call_count, 20)
        self.assertIn("visibles: 'x':1x1", str(cm.exception))
        self.assertIn("dayz_proceso", str(cm.exception))
        rp.assert_called_once()

    def test_window_appearing_late_is_used(self):
        seq = [None, None, 4242]
        with mock.patch.object(s_cam_run, "find_dayz_window", side_effect=seq), \
                mock.patch.object(s_cam_run.time, "sleep"), \
                mock.patch.object(s_cam_run, "focus_window", side_effect=RuntimeError("stop-after-hwnd")):
            with self.assertRaises(RuntimeError) as cm:
                s_cam_run.capture_window(None, "unused.bmp")
        self.assertIn("stop-after-hwnd", str(cm.exception))

    def test_process_fallback_hwnd_is_used_when_title_search_fails(self):
        with mock.patch.object(s_cam_run, "find_dayz_window", return_value=None), \
                mock.patch.object(s_cam_run.time, "sleep"), \
                mock.patch.object(s_cam_run, "_restore_dayz_window_by_process", return_value=5150), \
                mock.patch.object(s_cam_run, "focus_window", side_effect=RuntimeError("focus")) as fw:
            with self.assertRaises(RuntimeError):
                s_cam_run.capture_window(None, "unused.bmp")
        fw.assert_called_once_with(5150)

    def test_restore_prefers_largest_and_restores_iconic(self):
        wins = [
            {"hwnd": 1, "title": "a", "visible": True, "iconic": False, "w": 700, "h": 400},
            {"hwnd": 2, "title": "", "visible": False, "iconic": False, "w": 1280, "h": 720},
        ]
        fake_user32 = mock.Mock()
        fake_ctypes_windll = mock.Mock(user32=fake_user32)
        with mock.patch.object(s_cam_run, "_dayz_process_windows", return_value=wins), \
                mock.patch.object(s_cam_run.ctypes, "windll", fake_ctypes_windll, create=True), \
                mock.patch.object(s_cam_run.time, "sleep"):
            hwnd = s_cam_run._restore_dayz_window_by_process()
        self.assertEqual(hwnd, 2)
        fake_user32.ShowWindow.assert_called_once_with(2, 8)


if __name__ == "__main__":
    unittest.main()
