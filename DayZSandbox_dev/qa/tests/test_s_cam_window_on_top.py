import json
import tempfile
import unittest
from unittest import mock

import s_cam_run


class EnsureWindowOnTopTests(unittest.TestCase):
    def _fake_user32(self, tops):
        u = mock.Mock()
        def get_client_rect(hwnd, ref):
            ref._obj.right = 1280
            ref._obj.bottom = 720
            return 1
        u.GetClientRect.side_effect = get_client_rect
        u.ClientToScreen.return_value = 1
        u.WindowFromPoint.return_value = 99
        it = iter(tops)
        u.GetAncestor.side_effect = lambda *_a: next(it)
        return u

    def test_retries_until_client_is_on_top_and_logs_each_attempt(self):
        u = self._fake_user32([777, 777, 555])
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(s_cam_run.ctypes, "windll", mock.Mock(user32=u), create=True), \
                mock.patch.object(s_cam_run, "_window_info", return_value={"hwnd": 1}), \
                mock.patch.object(s_cam_run, "_dayz_process_windows", return_value=[]), \
                mock.patch.object(s_cam_run, "focus_window", return_value=True), \
                mock.patch.object(s_cam_run, "_restore_dayz_window_by_process", return_value=None), \
                mock.patch.object(s_cam_run.time, "sleep"):
            out = s_cam_run._ensure_window_on_top(555, tmp + "/hud_during.bmp")
            rows = [json.loads(x) for x in open(tmp + "/capture_diag.jsonl", encoding="utf-8")]
        self.assertEqual(out, 555)
        self.assertEqual([r["on_top"] for r in rows], [False, False, True])
        self.assertEqual(u.SetWindowPos.call_count, 2)

    def test_still_covered_after_retries_is_an_error_not_a_capture(self):
        u = self._fake_user32([777] * 6)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(s_cam_run.ctypes, "windll", mock.Mock(user32=u), create=True), \
                mock.patch.object(s_cam_run, "_window_info", return_value={"title": "Seguridad de Windows"}), \
                mock.patch.object(s_cam_run, "_dayz_process_windows", return_value=[]), \
                mock.patch.object(s_cam_run, "focus_window", return_value=True), \
                mock.patch.object(s_cam_run, "_restore_dayz_window_by_process", return_value=None), \
                mock.patch.object(s_cam_run.time, "sleep"):
            with self.assertRaisesRegex(RuntimeError, "tapada por.*Seguridad de Windows"):
                s_cam_run._ensure_window_on_top(555, tmp + "/hud_during.bmp")


if __name__ == "__main__":
    unittest.main()
