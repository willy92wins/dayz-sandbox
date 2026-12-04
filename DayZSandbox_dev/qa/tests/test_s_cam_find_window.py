"""find_dayz_window solo acepta ventanas del proceso del juego (partida del 02-dic)."""
import ctypes
import sys
import unittest
from ctypes import wintypes
from unittest import mock

import s_cam_run


def _win(hwnd, w, h, title="DayZ", visible=True, iconic=False):
    return {"hwnd": hwnd, "title": title, "visible": visible, "iconic": iconic, "w": w, "h": h}


class FindWindowTests(unittest.TestCase):
    def _find(self, wins):
        with mock.patch.object(s_cam_run, "_dayz_process_windows", return_value=wins):
            return s_cam_run.find_dayz_window()

    def test_largest_visible_process_window(self):
        self.assertEqual(self._find([_win(1, 700, 400), _win(2, 1295, 757)]), 2)

    def test_hidden_iconic_and_small_are_rejected(self):
        self.assertIsNone(self._find([
            _win(1, 1295, 757, visible=False), _win(2, 1295, 757, iconic=True), _win(3, 320, 200)]))

    @unittest.skipUnless(sys.platform == "win32", "ventanas reales de Windows")
    def test_foreign_window_titled_dayz_is_never_chosen(self):
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW; WS_POPUP | WS_VISIBLE; fuera de la pantalla para no molestar.
        hwnd = user32.CreateWindowExW(0x08000080, "Static", "DayZ Projects - Explorador de archivos",
                                      0x90000000, -30000, -30000, 4000, 3000, None, None, None, None)
        self.assertTrue(hwnd)
        try:
            self.assertNotEqual(s_cam_run.find_dayz_window(), int(hwnd))
        finally:
            user32.DestroyWindow(hwnd)


if __name__ == "__main__":
    unittest.main()
