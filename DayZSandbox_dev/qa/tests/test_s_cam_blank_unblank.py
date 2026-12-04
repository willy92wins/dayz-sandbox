import unittest
from unittest import mock

import s_cam_run


class BlankFrameTests(unittest.TestCase):
    def test_white_and_black_flat_frames_are_blank(self):
        w, h = 64, 36
        self.assertTrue(s_cam_run._frame_is_blank(bytes([250]) * (w * h * 3), w, h))
        self.assertTrue(s_cam_run._frame_is_blank(bytes([0]) * (w * h * 3), w, h))

    def test_textured_or_mid_gray_is_not_blank(self):
        w, h = 64, 36
        tex = bytes((i * 37) % 256 for i in range(w * h * 3))
        self.assertFalse(s_cam_run._frame_is_blank(tex, w, h))
        self.assertFalse(s_cam_run._frame_is_blank(bytes([128]) * (w * h * 3), w, h))


class CaptureUnblankLoopTests(unittest.TestCase):
    def test_capture_retries_with_unblank_until_not_blank(self):
        w, h = 64, 36
        white = bytes([250]) * (w * h * 3)
        tex = bytes((i * 37) % 256 for i in range(w * h * 3))
        frames = iter([white, white, tex])
        u = mock.Mock()
        def grc(hwnd, ref):
            ref._obj.right = w; ref._obj.bottom = h
            return 1
        u.GetClientRect.side_effect = grc
        with mock.patch.object(s_cam_run.ctypes, "windll", mock.Mock(user32=u), create=True), \
                mock.patch.object(s_cam_run, "ensure_process_dpi_aware"), \
                mock.patch.object(s_cam_run, "focus_window", return_value=True), \
                mock.patch.object(s_cam_run, "_ensure_window_on_top", side_effect=lambda hw, _p: hw), \
                mock.patch.object(s_cam_run, "_capture_bgr", side_effect=lambda *a: next(frames)), \
                mock.patch.object(s_cam_run, "_unblank_window") as ub, \
                mock.patch.object(s_cam_run, "write_bmp24") as wr:
            self.assertEqual(s_cam_run.capture_window(5, "x.bmp"), (w, h))
        self.assertEqual(ub.call_count, 1)
        self.assertEqual(wr.call_args[0][3], tex)


if __name__ == "__main__":
    unittest.main()

