#!/usr/bin/env python3
"""Runner de la partida F5.2 (GO real de la toma y desfase medido).

Ejecuta las siete tomas del contrato congelado `qa/F52_EVIDENCIA.md`
contra un cliente/servidor DayZDiag reales (modo `--real`, lanzados por
`run_f52_partida.ps1`) o contra un peer falso en proceso (modo `--dry`,
sin DayZ), y deja la evidencia que juzga `qa/f52_eval.py` mas
`verdict.json`.

Calca `qa/live/f4_partida.py`: en real reutiliza por import su
`RealPeer` (backend en proceso tras el tap, arranque por WMI via
`f2p_server_ctl.ps1`, espera de jugador en el mundo con 10 s sin huecos,
aparicion del jugador junto a la escena y cierre por WM_CLOSE de los PID
propios con su hora de arranque). La evidencia real sale de la API web
del producto (`/api/apply`, `/api/take/prepare`, `/go`, `/stop`,
`GET /api/take`), de las lecturas de cable capturadas en el tap
(`take.read`/`take.skew`/`actor.observe`/`camera.read`), de la sonda QA
de cliente `[DSBX_F52]` y de la sonda QA de servidor `[DSBX_QA_TAKE]`.
El runner nunca escribe un valor esperado en un `read`: si un campo no
se puede medir de verdad, se deja ausente.

La tecla Fin y la tecla de chat son pulsaciones reales del sistema
(SendInput con scancode) a la ventana del cliente propio, buscada por
PID y comprobada en primer plano justo antes de mandarlas; si la
ventana no esta delante, no se manda nada y el caso queda sin medir.
Solo biblioteca estandar.
"""

from __future__ import annotations

import argparse
import copy
import ctypes
import hashlib
import http.client
import importlib
import importlib.util
import json
import math
import os
import re
import struct
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

QA_DIR = Path(__file__).resolve().parent.parent
DEV_ROOT = QA_DIR.parent
REPO_ROOT = DEV_ROOT.parent
FIXTURES = DEV_ROOT / "fixtures"
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DOC_ID = "d-7c19e2a4"  # fixtures/escena-basica-cine.json:3
CAM_ID = "cam-02"
CAM_DUR_MS = 10000
LEASE_MS = 3000
STEP_MS = 100
TAKES_ALL = ("T1", "T2", "T3", "T4", "T5", "T6", "T7")
PROBE_VERSION = "dsbx-qa-f52/1"
DIRECTOR_UID_FAKE = "76561198000000001"

# Escena F5.2: jugador junto a la escena (como f4_partida.PLAYER_SPAWN_XZ)
# y 2 actores de Expansion a 10-20 m de el; camara de 3 claves y 10 s.
PLAYER_SPAWN_XZ = (6130.0, 7660.0)
CAM_KEYS = [
    {"t": 0, "x": 6154.0, "y": 2.1, "z": 7610.0, "yaw": 28, "pitch": -2, "fov": 42, "focus": 24},
    {"t": 5, "x": 6168.0, "y": 2.4, "z": 7614.0, "yaw": 8, "pitch": -3, "fov": 36, "focus": 16},
    {"t": 10, "x": 6182.0, "y": 1.9, "z": 7620.0, "yaw": -12, "pitch": -1, "fov": 30, "focus": 12},
]


def _load_file_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_F52_EVAL = None
_F4 = None


def f52_eval():
    global _F52_EVAL
    if _F52_EVAL is None:
        _F52_EVAL = _load_file_module("f52_eval_runner", QA_DIR / "f52_eval.py")
    return _F52_EVAL


def f4_module():
    global _F4
    if _F4 is None:
        _F4 = _load_file_module("f4_partida_runner", QA_DIR / "live" / "f4_partida.py")
    return _F4


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _wall_hhmmss_mmm() -> str:
    lt = time.localtime()
    return "%02d:%02d:%02d.%03d" % (
        lt.tm_hour, lt.tm_min, lt.tm_sec, int((time.time() % 1.0) * 1000))


def _wall_to_s(text: str):
    m = re.match(r"^(\d{2}):(\d{2}):(\d{2})\.(\d{3})$", str(text).strip())
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000.0


def _s_to_wall(total_s: float) -> str:
    total_s = total_s % 86400.0
    hh = int(total_s // 3600)
    mm = int((total_s % 3600) // 60)
    ss = int(total_s % 60)
    ms = int(round((total_s - int(total_s)) * 1000))
    if ms == 1000:
        ms = 999
    return "%02d:%02d:%02d.%03d" % (hh, mm, ss, ms)


def _median(values):
    vals = sorted(float(v) for v in values)
    if not vals:
        return None
    mid = len(vals) // 2
    if len(vals) % 2:
        return float(vals[mid])
    return (vals[mid - 1] + vals[mid]) / 2.0


def _p95(values):
    vals = sorted(float(v) for v in values)
    if not vals:
        return None
    idx = int(math.ceil(0.95 * len(vals))) - 1
    return float(vals[max(0, min(idx, len(vals) - 1))])


def _percentile(values, pct: float):
    vals = sorted(float(v) for v in values)
    if not vals:
        return None
    idx = int(math.ceil(float(pct) / 100.0 * len(vals))) - 1
    return float(vals[max(0, min(idx, len(vals) - 1))])


def clock_offset_ms(diffs):
    """Desfase reloj sonda->runner: percentil 1 de (llegada - tick).
    Una linea no puede llegar antes de escribirse, asi que el minimo
    practico (p1, robusto a un outlier) es el desfase, no la mediana."""
    return _percentile(diffs, 1)


def clock_residuals_from_diffs(diffs):
    """Residuos tras el desfase p1; su p95 es la incertidumbre."""
    off = clock_offset_ms(diffs)
    if off is None:
        return []
    return [float(d) - float(off) for d in diffs]


def _read_appended(path: Path, offsets: dict):
    """Lee solo los bytes nuevos de `path` desde el desfase guardado.

    Devuelve los bytes hasta el ultimo salto de linea completo y deja
    el desfase ahi; una linea a medio escribir se relee en el siguiente
    sondeo. Si el fichero se trunco, el desfase vuelve a 0.
    """
    key = str(path)
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            start = int(offsets.get(key, 0))
            if start > size:
                start = 0
            if start >= size:
                offsets[key] = start
                return b""
            fh.seek(start)
            data = fh.read()
    except OSError:
        return None
    end = data.rfind(b"\n") + 1
    if end <= 0:
        return b""
    offsets[key] = start + end
    return data[:end]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(
        (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    Path(path).write_bytes(text.encode("utf-8"))


def load_scene_doc() -> dict:
    """Documento de escena F5.2: la fixture basica con la camara de 10 s
    y los 2 actores de Expansion a 10-20 m del punto de aparicion."""
    doc = json.loads((FIXTURES / "escena-basica-cine.json").read_text(encoding="utf-8"))
    for cam in doc.get("cameras") or []:
        if isinstance(cam, dict) and cam.get("id") == CAM_ID:
            cam["keys"] = copy.deepcopy(CAM_KEYS)
    for ent in doc.get("entities") or []:
        if not isinstance(ent, dict):
            continue
        if ent.get("id") == "act-01":
            ent["x"], ent["z"] = 6140.0, 7650.0
            ent["behaviour"] = "ONCE"
            ent["marks"] = [{"x": 6145.0, "z": 7645.0}, {"x": 6150.0, "z": 7640.0}]
        elif ent.get("id") == "act-02":
            ent["x"], ent["z"] = 6142.0, 7672.0
            ent["gestures"] = [{"emote": "EmoteNod", "t": 0.0}]
    return doc


def git_provenance(repo_root: Path):
    def _git(*args):
        return subprocess.run(
            ["git", "-c", "safe.directory=%s" % Path(repo_root).as_posix(),
             "-C", str(repo_root), *args],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30)
    try:
        head = _git("rev-parse", "HEAD")
        if head.returncode != 0:
            return None, True
        dirty = _git("status", "--porcelain")
        return head.stdout.strip(), bool(dirty.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return None, True


# ---------------------------------------------------------------------------
# Win32: ventana propia, SendInput por scancode y captura de la ventana
# ---------------------------------------------------------------------------

VK_END_SCAN = 0x4F   # tecla Fin: scancode 0x4F con flag de tecla extendida
VK_END = 0x23        # VK_END
CHAT_SCAN = 0x1C     # Intro: UAChat = kReturn en el preset del cliente
VK_RETURN = 0x0D     # VK_RETURN
KEY_HOLD_S = 0.08    # el juego lee el teclado por frame: bajar y subir a la vez se puede perder
ESC_SCAN = 0x01      # tecla Esc: cierra el chat
VK_ESCAPE = 0x1B     # VK_ESCAPE
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
INPUT_KEYBOARD = 1


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_ulong), ("time", ctypes.c_ulong),
                ("dwExtraInfo", ctypes.c_void_p)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_long), ("dy", ctypes.c_long),
                ("mouseData", ctypes.c_ulong), ("dwFlags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.c_void_p)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_ulong), ("u", _INPUTUNION)]


def key_events(scan: int, vk: int, extended: bool):
    """Eventos (wVk, wScan, dwFlags) de una pulsacion: dos al bajar y
    dos al soltar, como el runner de S-cam. El primero lleva
    KEYEVENTF_SCANCODE con wVk=0; el segundo lleva el VK sin
    KEYEVENTF_SCANCODE. KEYEVENTF_EXTENDEDKEY va en los dos si aplica."""
    ext = KEYEVENTF_EXTENDEDKEY if extended else 0
    down = [(0, scan, KEYEVENTF_SCANCODE | ext), (vk, scan, ext)]
    up = [(0, scan, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP | ext),
          (vk, scan, KEYEVENTF_KEYUP | ext)]
    return down, up


def _make_input(w_vk: int, w_scan: int, flags: int):
    item = _INPUT(type=INPUT_KEYBOARD)
    item.u.ki = _KEYBDINPUT(w_vk, w_scan, flags, 0, None)
    return item


def find_window_for_pid(pid: int):
    """HWND visible principal del proceso `pid`, o None."""
    if not pid:
        return None
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _cb(hwnd, _lp):
        wpid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
        if int(wpid.value) == int(pid) and user32.IsWindowVisible(hwnd):
            found.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(_cb, 0)
    return found[0] if found else None


def window_is_foreground(hwnd) -> bool:
    if not hwnd:
        return False
    return int(ctypes.windll.user32.GetForegroundWindow() or 0) == int(hwnd)


APPLY_RETRY_MS = 60000.0
KEY_FIELDS = {"chat": ("raw_ret", "Intro"), "end": ("raw_end", "kEnd")}
_KEY_LINE_RE = re.compile(r"\[DSBX_F52_KEY\]((?: \w+=-?\d+)+)")


def parse_key_line(line: str):
    """Campos enteros de una linea [DSBX_F52_KEY] de la sonda, o None."""
    m = _KEY_LINE_RE.search(line)
    if m is None:
        return None
    return {k: int(v) for k, v in (part.split("=") for part in m.group(1).split())}


def beep() -> None:
    import winsound
    winsound.Beep(1200, 120)
    time.sleep(0.08)


def bring_to_front(hwnd, timeout_s: float = 3.0) -> bool:
    """Trae al frente la ventana del cliente propio; True si queda delante."""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    deadline = time.monotonic() + timeout_s
    while not window_is_foreground(hwnd):
        if time.monotonic() >= deadline:
            return False
        fg = user32.GetForegroundWindow()
        mine = int(kernel32.GetCurrentThreadId())
        other = int(user32.GetWindowThreadProcessId(ctypes.c_void_p(fg), None)) if fg else 0
        attached = bool(other and other != mine and user32.AttachThreadInput(mine, other, True))
        user32.ShowWindow(ctypes.c_void_p(hwnd), 5)  # SW_SHOW
        user32.BringWindowToTop(ctypes.c_void_p(hwnd))
        user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
        user32.SetFocus(ctypes.c_void_p(hwnd))
        if attached:
            user32.AttachThreadInput(mine, other, False)
        time.sleep(0.2)
    return True


def send_scancode(hwnd, scan: int, vk: int, extended: bool) -> bool:
    """Pulsacion real por SendInput; solo si la ventana esta en primer
    plano justo antes de mandar. Dos eventos al bajar y dos al soltar,
    con 80 ms entre bajar y soltar. True si SendInput acepto los 4."""
    if not window_is_foreground(hwnd):
        return False
    down, up = key_events(scan, vk, extended)
    user32 = ctypes.windll.user32
    sent = 0
    for batch in (down, up):
        arr = (_INPUT * len(batch))(*[_make_input(v, s, f) for v, s, f in batch])
        sent += int(user32.SendInput(len(batch), arr, ctypes.sizeof(_INPUT)))
        if batch is down:
            time.sleep(KEY_HOLD_S)
    return sent == 4


def capture_window_bmp(hwnd, out_path: Path):
    """Captura BMP solo de la ventana `hwnd` en `out_path`.

    Llama antes a SetProcessDpiAwarenessContext con el valor como
    puntero (ctypes.c_void_p(-4), PER_MONITOR_AWARE_V2) y comprueba que
    devuelve distinto de 0. Si la ventana esta tapada por otra (el punto
    central no es suyo) o cualquier paso falla, no guarda nada y
    devuelve None. Las fotos no son evidencia del veredicto.
    """
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        ok = user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        if not ok:
            return None
        rect = (ctypes.c_long * 4)()
        if not user32.GetWindowRect(hwnd, rect):
            return None
        left, top, right, bottom = int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])
        width, height = right - left, bottom - top
        if width <= 0 or height <= 0:
            return None
        cx, cy = left + width // 2, top + height // 2
        if int(user32.WindowFromPoint(ctypes.c_long(cx), ctypes.c_long(cy)) or 0) != int(hwnd):
            root = user32.GetAncestor(hwnd, 2)  # GA_ROOT
            if int(user32.WindowFromPoint(ctypes.c_long(cx), ctypes.c_long(cy)) or 0) != int(root or 0):
                return None
        hdc_win = user32.GetWindowDC(hwnd)
        hdc_mem = gdi32.CreateCompatibleDC(hdc_win)
        hbmp = gdi32.CreateCompatibleBitmap(hdc_win, width, height)
        try:
            gdi32.SelectObject(hdc_mem, hbmp)
            if not user32.PrintWindow(hwnd, hdc_mem, 2):  # PW_RENDERFULLCONTENT
                return None

            class _BIH(ctypes.Structure):
                _fields_ = [("biSize", ctypes.c_ulong), ("biWidth", ctypes.c_long),
                            ("biHeight", ctypes.c_long), ("biPlanes", ctypes.c_ushort),
                            ("biBitCount", ctypes.c_ushort), ("biCompression", ctypes.c_ulong),
                            ("biSizeImage", ctypes.c_ulong), ("biXPels", ctypes.c_long),
                            ("biYPels", ctypes.c_long), ("biClrUsed", ctypes.c_ulong),
                            ("biClrImportant", ctypes.c_ulong)]

            bih = _BIH(ctypes.sizeof(_BIH), width, -height, 1, 32, 0, width * height * 4, 0, 0, 0, 0)
            buf = (ctypes.c_ubyte * (width * height * 4))()
            if not gdi32.GetDIBits(hdc_mem, hbmp, 0, height, buf, ctypes.byref(bih), 0):
                return None
            pixels = bytes(buf)
        finally:
            gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(hwnd, hdc_win)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "wb") as fh:
            fh.write(b"BM" + struct.pack("<IHHI", 54 + len(pixels), 0, 0, 54))
            fh.write(struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0,
                                 len(pixels), 0, 0, 0, 0))
            fh.write(pixels)
        return str(out_path)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Lectura de lineas de la sonda de cliente [DSBX_F52]
# El lector acepta notacion cientifica en los flotantes (float.ToString()
# de Enforce puede dar 9.2e-05): el patron de vectores es [-+\d.,eE]+,
# como _STATE_RE de f4_partida.
# ---------------------------------------------------------------------------

_FLOAT = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_F52_FRAME_RE = re.compile(
    r"\[DSBX_F52\] kind=frame frame=(?P<frame>\d+) tick_ms=(?P<tick>\d+) "
    r"read=(?P<read>\{.*\}) hud_mask=(?P<hmask>\d+) aux_mask=(?P<amask>\d+) "
    r"hud_vis=(?P<hvis>\d) qb_vis=(?P<qvis>\d) ctrl=(?P<ctrl>\d)"
    r"(?: ctrl_mode=(?P<cmode>-?\d+) excl_menu=(?P<excl>\d))? cam_id=(?P<cam>\S*)"
    r"(?: menu_open=(?P<menu>\d) menu_id=(?P<mid>-?\d+))?"
    r"(?: chat_open=(?P<chat>\d))?")
_F52_HUD_RE = re.compile(
    r"\[DSBX_F52\] kind=hud frame=(?P<frame>\d+) tick_ms=(?P<tick>\d+) "
    r"hud_mask=(?P<hmask>\d+) aux_mask=(?P<amask>\d+) hud_vis=(?P<hvis>\d) "
    r"qb_vis=(?P<qvis>\d) ctrl=(?P<ctrl>\d)"
    r"(?: ctrl_mode=(?P<cmode>-?\d+) excl_menu=(?P<excl>\d))?"
    r" cam_active=(?P<active>\d) cam_id=(?P<cam>\S*)"
    r"(?: menu_open=(?P<menu>\d) menu_id=(?P<mid>-?\d+))?"
    r"(?: chat_open=(?P<chat>\d))?")
_F52_STATE_RE = re.compile(
    r"\[DSBX_F52\] kind=state frame=(?P<frame>\d+) tick_ms=(?P<tick>\d+) "
    r"player_alive=(?P<alive>\d) loading=(?P<loading>\d) in_world=(?P<inworld>\d)"
    r"(?: menu_open=(?P<menu>\d) menu_id=(?P<mid>-?\d+))?"
    r"(?: chat_open=(?P<chat>\d))?"
    r"(?: view=(?P<view>[-+\d.,eE]+) vdir=(?P<vdir>[-+\d.,eE]+)"
    r"(?: ppos=(?P<ppos>[-+\d.,eE]+))?)?")


def _vec3(text):
    if not text:
        return None
    try:
        vals = [float(v) for v in str(text).split(",")]
    except ValueError:
        return None
    return vals if len(vals) == 3 else None


def parse_f52_probe_line(line: str):
    """Una linea [DSBX_F52] del script log -> evento crudo (con tick)."""
    f4 = f4_module()
    m = _F52_FRAME_RE.search(line)
    if m:
        try:
            read = json.loads(m.group("read"))
        except ValueError:
            return None
        hmask = int(m.group("hmask"))
        return {"kind": "frame", "tick_ms": int(m.group("tick")),
                "frame": int(m.group("frame")), "read": read,
                "hud_visible": f4.hud_visible_from_mask(hmask),
                "quickbar_visible": f4.quickbar_visible_from_mask(hmask),
                "hud_flags_mask": hmask, "aux_vis_mask": int(m.group("amask")),
                "control_disabled": m.group("ctrl") == "1",
                "menu_open": (m.group("menu") == "1") if m.group("menu") else None,
                "menu_id": int(m.group("mid")) if m.group("mid") else None,
                "chat_open": (m.group("chat") == "1") if m.group("chat") else None,
                "cam_active": 1, "cam_id": m.group("cam")}
    m = _F52_HUD_RE.search(line)
    if m:
        hmask = int(m.group("hmask"))
        return {"kind": "hud", "tick_ms": int(m.group("tick")),
                "frame": int(m.group("frame")),
                "hud_visible": f4.hud_visible_from_mask(hmask),
                "quickbar_visible": f4.quickbar_visible_from_mask(hmask),
                "hud_flags_mask": hmask, "aux_vis_mask": int(m.group("amask")),
                "control_disabled": m.group("ctrl") == "1",
                "menu_open": (m.group("menu") == "1") if m.group("menu") else None,
                "menu_id": int(m.group("mid")) if m.group("mid") else None,
                "chat_open": (m.group("chat") == "1") if m.group("chat") else None,
                "cam_active": int(m.group("active")), "cam_id": m.group("cam")}
    m = _F52_STATE_RE.search(line)
    if m:
        return {"kind": "state", "tick_ms": int(m.group("tick")),
                "frame": int(m.group("frame")),
                "player_alive": m.group("alive") == "1",
                "loading": m.group("loading") == "1",
                "in_world": m.group("inworld") == "1",
                "menu_open": (m.group("menu") == "1") if m.group("menu") else None,
                "menu_id": int(m.group("mid")) if m.group("mid") else None,
                "chat_open": (m.group("chat") == "1") if m.group("chat") else None,
                "view_pos_m": _vec3(m.group("view")),
                "view_dir": _vec3(m.group("vdir")),
                "player_pos_m": _vec3(m.group("ppos"))}
    return None


_QA_TAKE_RE = re.compile(r"\[DSBX_QA_TAKE\]\s+kind=take\s+tick_ms=(\d+)\s+read=(\{.*\})\s*$")
_QA_DAMAGE_RE = re.compile(
    r"\[DSBX_QA_TAKE\]\s+kind=damage\s+tick_ms=(\d+)\s+uid=(\S+)\s+"
    r"allow_damage=([01])\s+take_id=(\S*)\s+state=(\S+)")
_QA_FTO_RE = re.compile(
    r"\[DSBX_QA_TAKE\]\s+kind=fto\s+tick_ms=(\d+)\s+take_id=(\S+)\s+before=(-?\d+)\s+after=(-?\d+)")


def parse_server_take_lines(lines):
    """Lineas [DSBX_QA_TAKE] -> (take_rows, damage_rows, fto_rows)."""
    takes, damages, ftos = [], [], []
    for raw in lines:
        mt = _QA_TAKE_RE.search(raw)
        if mt:
            try:
                read = json.loads(mt.group(2))
            except ValueError:
                continue
            if isinstance(read, dict) and isinstance(read.get("take"), dict):
                takes.append({"tick_ms": int(mt.group(1)), "read": read,
                              "take": read["take"]})
            continue
        md = _QA_DAMAGE_RE.search(raw)
        if md:
            damages.append({"tick_ms": int(md.group(1)), "uid": md.group(2),
                            "allow_damage": md.group(3) == "1",
                            "take_id": md.group(4), "state": md.group(5)})
            continue
        mf = _QA_FTO_RE.search(raw)
        if mf:
            ftos.append({"tick_ms": int(mf.group(1)), "take_id": mf.group(2),
                         "before": int(mf.group(3)), "after": int(mf.group(4))})
    return takes, damages, ftos


# ---------------------------------------------------------------------------
# Peer abstracto
# ---------------------------------------------------------------------------

class Peer:
    name = "abstract"
    is_real = False

    def now_ms(self) -> float:
        raise NotImplementedError

    def set_anchor(self, wall: str) -> None:
        pass

    def wait_in_world(self, timeout_s: float = 180.0) -> dict:
        return {"ready": True, "reason": None, "state_line_seen": True,
                "stable_ms": 10000.0, "max_gap_ms": 0.0,
                "waited_ms": 0.0, "source": "peer_default"}

    def scene_apply(self) -> dict:
        raise NotImplementedError

    def take_prepare(self):
        raise NotImplementedError

    def wait_state(self, state: str, timeout_ms: float = 30000.0) -> bool:
        deadline = self.now_ms() + timeout_ms
        while self.now_ms() <= deadline:
            take = (self.api_take() or {}).get("take") or {}
            if take.get("state") == state:
                return True
            self.sample_for_ms(100.0)
        return False

    def wait_terminal(self, timeout_ms: float = 45000.0) -> bool:
        deadline = self.now_ms() + timeout_ms
        while self.now_ms() <= deadline:
            take = (self.api_take() or {}).get("take") or {}
            if take.get("state") in ("terminada", "parada"):
                return True
            self.sample_for_ms(100.0)
        return False

    def api_take(self) -> dict:
        raise NotImplementedError

    def take_read(self) -> dict:
        raise NotImplementedError

    def skew_read(self):
        raise NotImplementedError

    def take_go(self, take_id: str) -> dict:
        raise NotImplementedError

    def take_stop(self, take_id: str) -> dict:
        raise NotImplementedError

    def actor_sample(self) -> dict:
        raise NotImplementedError

    def camera_read(self) -> dict:
        raise NotImplementedError

    def press_key(self, action: str):
        return None

    def probe_rows(self) -> list:
        return []

    def server_lines(self) -> list:
        return []

    def client_lines(self) -> list:
        return []

    def clock_residuals_ms(self) -> list:
        return []

    def server_tick_offset_ms(self):
        return None

    def director_uid(self):
        return None

    def fto_probe(self, take_id: str):
        return None

    def stop_backend(self) -> dict:
        return {"t_stop_ms": float(self.now_ms()), "exit_confirmed": False}

    def capture(self, tag: str):
        return None

    def sample_for_ms(self, duration_ms: float) -> None:
        pass

    def close(self) -> None:
        pass


_ZERO_CAM_READ = {"cam": {"active": 0, "playing": 0, "cam_id": "", "t_ms": 0,
                          "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0], "mode": "",
                          "ground_mm": 0, "mark_seq": 0, "marks": []}}
_PLAYER_POS = [6130.0, 6.0, 7660.0]


def _cam_view_at(cam_t_ms: int):
    """Posicion de camara falsa: interpolacion lineal entre claves."""
    keys = CAM_KEYS
    t_s = cam_t_ms / 1000.0
    if t_s <= keys[0]["t"]:
        k = keys[0]
        return [float(k["x"]), 306.0, float(k["z"])]
    if t_s >= keys[-1]["t"]:
        k = keys[-1]
        return [float(k["x"]), 306.0, float(k["z"])]
    for a, b in zip(keys, keys[1:]):
        if a["t"] <= t_s <= b["t"]:
            u = (t_s - a["t"]) / float(b["t"] - a["t"])
            return [a["x"] + (b["x"] - a["x"]) * u, 306.0,
                    a["z"] + (b["z"] - a["z"]) * u]
    k = keys[-1]
    return [float(k["x"]), 306.0, float(k["z"])]


class FakePeer(Peer):
    """Peer falso en proceso (modo --dry): reloj virtual de 100 ms.

    Emula el producto (backend TakeLive + mod) lo bastante para que el
    runner produzca evidencia con la misma forma que en real. Los
    `faults` rompen un criterio cada uno en el propio peer; el runner
    no puede maquillarlos:
      view_never_returns, control_delay_ms, actor_still_moving,
      second_stop_transition, key_not_delivered, chat_not_open,
      deadman_no_release, deadman_client_stuck, damage_not_restored,
      damage_before_false, variation_large, probe_mixed_take.
    """

    name = "fake"

    def __init__(self, doc=None, faults=None):
        self.doc = doc if doc is not None else load_scene_doc()
        self.faults = dict(faults or {})
        self._now = 0.0
        self._frame = 0
        self._rows: list[dict] = []
        self._server: list[str] = []
        self._anchor_wall_s = _wall_to_s(_utc_iso()[11:19]) if False else 72000.0
        self._take_n = 0
        self._apply_n = 0
        self.take_id = None
        self.state = "ninguna"
        self.origin = ""
        self._go_t = None
        self._cam_start_t = None
        self._terminal_t = None
        self._stop_info = None
        self._backend_alive = True
        self._deadman_at = None
        self._chat_open = False
        self._release_at = None
        self._desfase = None
        self._variacion = None
        self._skew_hist: list[dict] = []
        self._actor_x = 6140000
        self.director = DIRECTOR_UID_FAKE

    # -- reloj / ancla ---------------------------------------------------
    def now_ms(self) -> float:
        return float(self._now)

    def set_anchor(self, wall: str) -> None:
        s = _wall_to_s(wall)
        if s is not None:
            self._anchor_wall_s = float(s)

    def _wall(self, t_ms: float) -> str:
        return _s_to_wall(self._anchor_wall_s + float(t_ms) / 1000.0)

    def _tick(self) -> int:
        return 100000 + int(self._now)

    # -- sonda falsa -------------------------------------------------------
    _stuck_cam = False

    def _cam_active(self) -> bool:
        return self._cam_start_t is not None and (
            self.state == "rodando" or self._stuck_cam)

    def _cam_t(self) -> int:
        if not self._cam_active():
            return 0
        return int(self._now - self._cam_start_t)

    def _control_disabled(self) -> bool:
        if self._cam_active():
            return True
        if self._release_at is not None:
            delay = float(self.faults.get("control_delay_ms") or 0)
            if self._now - self._release_at < delay:
                return True
        return False

    def _emit_row(self) -> None:
        self._frame += 1
        active = self._cam_active()
        cam_t = self._cam_t() if active else 0
        if active:
            view = _cam_view_at(cam_t)
        elif self.faults.get("view_never_returns") and self._release_at is not None \
                and (self._now - self._release_at) < 1200.0:
            # Vista enganchada tras soltar la camara (1,2 s): no vuelve
            # al jugador dentro del plazo de 1 s que juzga el oraculo.
            view = _cam_view_at(CAM_DUR_MS)
        else:
            view = [_PLAYER_POS[0], _PLAYER_POS[1] + 1.7, _PLAYER_POS[2]]
        hidden = active
        row = {
            "t_ms": float(self._now), "take_id": None,
            "frame": self._frame, "tick_ms": self._tick(),
            "cam_active": 1 if active else 0,
            "cam_playing": 1 if active else 0,
            "cam_id": CAM_ID if active else "",
            "cam_t_ms": cam_t, "cam_dur_ms": CAM_DUR_MS if active else 0,
            "hud_visible": not hidden, "quickbar_visible": not hidden,
            "hud_flags_mask": 391 if hidden else 0,
            "aux_vis_mask": 0 if hidden else 127,
            "control_disabled": bool(self._control_disabled()),
            "view_pos_m": [float(v) for v in view],
            "view_dir": [0.0, 0.0, 1.0],
            "player_pos_m": list(_PLAYER_POS),
            "menu_open": bool(self._chat_open),
            "menu_id": 2 if self._chat_open else -1,
            "chat_open": bool(self._chat_open),
        }
        if self.faults.get("probe_mixed_take") and active:
            row["_take_id_override"] = "tk-fake-mezcla"
        self._rows.append(row)

    def _srv_take_line(self) -> None:
        read = self.take_read()
        blob = json.dumps(read, ensure_ascii=False, separators=(",", ":"))
        self._server.append(
            "%s SCRIPT    (I): [DSBX_QA_TAKE] kind=take tick_ms=%d read=%s"
            % (self._wall(self._now), self._tick(), blob))

    def _srv_damage_line(self) -> None:
        before = 0 if self.faults.get("damage_before_false") else 1
        if self.state in ("armada", "rodando"):
            allow = 1 if self.faults.get("damage_not_disabled") else 0
        elif self.state == "parada" and self.origin == "hombre_muerto" \
                and self.faults.get("damage_not_restored"):
            allow = 0 if before == 1 else 1
        else:
            allow = before
        self._server.append(
            "%s SCRIPT    (I): [DSBX_QA_TAKE] kind=damage tick_ms=%d uid=%s "
            "allow_damage=%d take_id=%s state=%s"
            % (self._wall(self._now), self._tick(), self.director, allow,
               self.take_id or "", self.state))

    def _srv_fto_line(self) -> None:
        after = 0 if self.faults.get("fto_not_restored") else 2
        self._server.append(
            "%s SCRIPT    (I): [DSBX_QA_TAKE] kind=fto tick_ms=%d take_id=%s "
            "before=2 after=%d"
            % (self._wall(self._now), self._tick(), self.take_id or "", after))

    def _set_state(self, state: str, origin: str = "") -> None:
        self.state = state
        self.origin = origin if state == "parada" else ""
        if state in ("terminada", "parada"):
            self._terminal_t = float(self._now)
            self._release_at = float(self._now)
            self._cam_start_t = None
            self._finish_skew()
            self._srv_take_line()
            self._srv_damage_line()
            self._srv_fto_line()
        else:
            self._srv_take_line()
            self._srv_damage_line()

    def _finish_skew(self) -> None:
        if self._desfase is not None or self.take_id is None:
            return
        idx = self._take_n
        big = bool(self.faults.get("variation_large")) and idx == 2
        skew = {
            "take_id": self.take_id, "cam_lo_ms": 18 + idx, "cam_hi_ms": 31 + idx,
            "actors": [
                {"actor_id": "act-01", "kind": "move",
                 "lo_ms": 250 if big else 88 + idx, "hi_ms": 260 if big else 95 + idx},
                {"actor_id": "act-02", "kind": "gesture",
                 "lo_ms": 42 + idx, "hi_ms": 50 + idx},
            ],
            "q4": [
                {"actor_id": "act-01", "awake": 1, "fto": 0, "halt": 1},
                {"actor_id": "act-02", "awake": 1, "fto": 0, "halt": 1},
            ],
        }
        self._cur_skew = skew
        skew_mod = importlib.import_module("app.backend.take_skew")
        delta_of, q4_ok, variation = skew_mod.delta_of, skew_mod.q4_ok, skew_mod.variation
        d = delta_of(skew)
        self._desfase = {"estado": "medido", "actores": d, "q4_ok": q4_ok(skew)}
        self._skew_hist.append(d)
        if len(self._skew_hist) >= 3:
            self._variacion = {"tomas": 3, "actores": variation(self._skew_hist[-3:])}

    _cur_skew = None

    # -- avance del reloj --------------------------------------------------
    def _step(self) -> None:
        self._now += float(STEP_MS)
        if self.state in ("preparada", "preparando"):
            self._set_state("armada")
        if self._deadman_at is not None and self._now >= self._deadman_at:
            self._deadman_at = None
            if self.state == "rodando" and not self.faults.get("deadman_no_release"):
                self._server.append(
                    "%s SCRIPT    (I): [DSBX] lease lost age_ms=%d tick_ms=%d"
                    % (self._wall(self._now), LEASE_MS + 10, self._tick()))
                if self.faults.get("deadman_client_stuck"):
                    # El servidor para la toma pero la camara del cliente
                    # sigue activa hasta el final natural del camino.
                    self.state = "parada"
                    self.origin = "hombre_muerto"
                    self._terminal_t = float(self._now)
                    self._stuck_cam = True
                    self._finish_skew()
                    self._srv_take_line()
                    self._srv_damage_line()
                    self._srv_fto_line()
                else:
                    self._set_state("parada", "hombre_muerto")
        if self._stuck_cam and self._cam_start_t is not None:
            if self._cam_t() >= CAM_DUR_MS:
                self._stuck_cam = False
                self._cam_start_t = None
                self._release_at = float(self._now)
        elif self.state == "rodando" and self._cam_start_t is not None:
            if self._cam_t() >= CAM_DUR_MS:
                self._set_state("terminada")
        self._emit_row()

    def sample_for_ms(self, duration_ms: float) -> None:
        end = float(self._now) + float(duration_ms)
        while float(self._now) < end:
            self._step()

    def wait_in_world(self, timeout_s: float = 180.0) -> dict:
        self.sample_for_ms(10000.0)
        return {"ready": True, "reason": None, "state_line_seen": True,
                "stable_ms": 10000.0, "max_gap_ms": 100.0,
                "waited_ms": 10000.0, "source": "fake_state"}

    # -- verbos --------------------------------------------------------------
    def scene_apply(self) -> dict:
        t_req = float(self._now)
        self._apply_n += 1
        self._emit_row()
        return {"op_id": "op-apply-%d" % self._apply_n,
                "t_req_ms": t_req, "t_done_ms": t_req,
                "status": "observado", "doc_id": DOC_ID, "rev": 1,
                "hash": "e" * 64}

    def take_prepare(self):
        t_req = float(self._now)
        self._take_n += 1
        self.take_id = "tk-fake-%d" % self._take_n
        self._desfase = None
        self._cur_skew = None
        if self._take_n < 3:
            self._variacion = None
        self._set_state("preparada")
        self._emit_row()
        return ({"t_req_ms": t_req, "t_done_ms": t_req, "http_status": 200},
                self.take_id)

    def _read_t_ms(self) -> int:
        if self.state == "rodando" and self._cam_start_t is not None:
            return min(self._cam_t(), CAM_DUR_MS)
        if self.state == "terminada":
            return CAM_DUR_MS
        if self.state == "parada" and self._go_t is not None:
            return min(int(self._terminal_t - self._go_t)
                       if self._terminal_t else 0, CAM_DUR_MS)
        return 0

    def api_take(self) -> dict:
        take = None
        if self.take_id is not None:
            # Sin pasar por take_read: un sondeo de la API no debe
            # consumir el glitch de una sola lectura de take_read.
            take = {"take_id": self.take_id, "doc_id": DOC_ID, "rev": 1,
                    "cam_id": CAM_ID, "state": self.state,
                    "origin": self.origin or None, "reason": None, "bad": [],
                    "t_ms": self._read_t_ms(), "dur_ms": CAM_DUR_MS,
                    "desfase": copy.deepcopy(self._desfase),
                    "variacion": copy.deepcopy(self._variacion)}
        return {"ok": True, "take": take}

    def take_read(self) -> dict:
        t_ms = self._read_t_ms()
        origin = self.origin
        if getattr(self, "_glitch_read", False):
            self._glitch_read = False
            origin = "juego"
        return {"take": {"take_id": self.take_id or "", "state": self.state,
                         "origin": origin, "t_ms": int(t_ms),
                         "dur_ms": CAM_DUR_MS if self.take_id else 0, "bad": []}}

    def skew_read(self):
        if self._cur_skew is None:
            return None
        return {"skew": copy.deepcopy(self._cur_skew)}

    def take_go(self, take_id: str) -> dict:
        t_req = float(self._now)
        if take_id == self.take_id and self.state == "armada":
            self._go_t = float(self._now)
            self._cam_start_t = float(self._now)
            self._set_state("rodando")
            self._emit_row()
            return {"t_req_ms": t_req, "t_done_ms": t_req, "http_status": 200}
        return {"t_req_ms": t_req, "t_done_ms": t_req, "http_status": 409}

    def take_stop(self, take_id: str) -> dict:
        t_req = float(self._now)
        if take_id != self.take_id or self.state not in ("preparada", "armada", "rodando"):
            if self.faults.get("second_stop_transition") \
                    and take_id == self.take_id and self.state == "parada":
                # Fallo inducido: el segundo stop crea otra transicion
                # (la siguiente lectura sale con otro origen y luego el
                # estado vuelve al de la parada web).
                self._glitch_read = True
            return {"t_req_ms": t_req, "t_done_ms": t_req, "http_status": 409,
                    "response": {"ok": False, "code": "take_state", "pointer": "",
                                 "msg": "La toma no esta viva"}}
        was_terminal = False
        self._stop_info = {"state": self.state}
        self._set_state("parada", "web")
        self._emit_row()
        return {"t_req_ms": t_req, "t_done_ms": t_req, "http_status": 200,
                "response": {"ok": True}}

    def actor_sample(self) -> dict:
        moving = bool(self.faults.get("actor_still_moving")) and self.state == "parada"
        if moving:
            self._actor_x += 700
        read = {
            "actors": [
                ["act-01", "SurvivorM_Mirek", self._actor_x, 305000, 7650000,
                 90000, [], -1, "moving" if moving else "idle", self._tick()],
                ["act-02", "SurvivorF_Linda", 6142000, 305000, 7672000,
                 180000, [], -1, "idle", self._tick()],
            ],
            "gestures": [["act-02", 0, "canceled", self._tick(), "stop"]],
        }
        return {"t_ms": float(self._now), "read": read}

    def camera_read(self) -> dict:
        if self._cam_active():
            cam = {"active": 1, "playing": 1, "cam_id": CAM_ID,
                   "t_ms": self._cam_t(), "dur_ms": CAM_DUR_MS,
                   "pose": [6154000, 306000, 7610000, 28000, -2000, 42000],
                   "mode": "path", "ground_mm": 304000, "mark_seq": 0, "marks": []}
            return {"cam": cam}
        return copy.deepcopy(_ZERO_CAM_READ)

    def press_key(self, action: str):
        t_press = float(self._now)
        if action == "chat":
            if not self.faults.get("chat_not_open"):
                self._chat_open = True
            self._emit_row()
            return {"t_press_ms": t_press, "key": "Intro",
                    "method": "win32_sendinput", "target_window": "DayZ",
                    "window_focused": True}
        if action == "esc":
            self._chat_open = False
            self._emit_row()
            return {"t_press_ms": t_press, "key": "kEscape",
                    "method": "win32_sendinput", "target_window": "DayZ",
                    "window_focused": True}
        # Fin (UADsbxTakeStop -> kEnd)
        kp = {"t_press_ms": t_press, "key": "kEnd",
              "method": "win32_sendinput", "target_window": "DayZ",
              "window_focused": True}
        if self.faults.get("key_not_delivered"):
            self._emit_row()
            return kp
        if self._chat_open:
            self._emit_row()
            return kp
        if self.state in ("preparada", "armada", "rodando"):
            self._set_state("parada", "juego")
        self._emit_row()
        return kp

    def clock_residuals_ms(self) -> list:
        if not self._rows:
            return []
        diffs = [float(r["t_ms"]) - float(r["tick_ms"]) for r in self._rows]
        return [abs(v) for v in clock_residuals_from_diffs(diffs)]

    def server_tick_offset_ms(self):
        return -100000.0

    def probe_rows(self) -> list:
        return copy.deepcopy(self._rows)

    def server_lines(self) -> list:
        return list(self._server)

    def client_lines(self) -> list:
        return ["[DSBX_F52] kind=hello tick_ms=%d" % self._tick()]

    def director_uid(self):
        return self.director

    def fto_probe(self, take_id: str):
        _t, _d, ftos = parse_server_take_lines(self._server)
        for row in ftos:
            if row["take_id"] == take_id:
                return {"before": row["before"], "after": row["after"]}
        return None

    def stop_backend(self) -> dict:
        t_stop = float(self._now)
        self._backend_alive = False
        if self.state == "rodando":
            self._deadman_at = float(self._now) + LEASE_MS
        self._emit_row()
        return {"t_stop_ms": t_stop, "exit_confirmed": True}


# ---------------------------------------------------------------------------
# Peer real: f4_partida.RealPeer + API de toma + sondas F52
# ---------------------------------------------------------------------------

class RealPeer(Peer):
    """Partida real sobre `f4_partida.RealPeer` (backend en proceso tras
    el tap, sonda en el script log del cliente). Solo cambia el prefijo
    de la sonda ([DSBX_F52], con chat_open) y anade los verbos de toma
    por la API web real, las lecturas de cable del tap, la sonda de
    servidor del perfil del servidor, la tecla Fin/chat por SendInput y
    la captura de la ventana propia. El script log de una partida
    anterior no se lee nunca: los ficheros ya presentes en los perfiles
    al construir el peer quedan marcados como viejos y solo se leen los
    que nacen despues de arrancar."""

    name = "real"
    is_real = True
    # DayZ no dispara acciones UAInput con teclas inyectadas (SendInput llega a
    # KeyState, no a UADsbxTakeStop ni a la vanilla UAChat; medido el
    # 2026-12-03). Con --tecla-manual las pulsa una persona.
    manual_keys = False
    # Con --tecla-motor las pulsa la sonda con SyncedOverride, que si llega a Input.LocalPress (DayZDiag 1.30, medido el
    # 2026-12-03 con la ventana delante).
    engine_keys = False

    def __init__(self, *, work_dir: Path, server_profile: str,
                 client_profile: str, doc: dict):
        f4 = f4_module()
        self._inner = f4.RealPeer(work_dir=work_dir,
                                  server_profile=server_profile,
                                  client_profile=client_profile, doc=doc)
        self.doc = doc
        self.client_pid = 0
        self.photos_dir: Path | None = None
        self._server_raw: list[str] = []
        self._server_offsets: dict[str, int] = {}
        self._server_tick_diffs: list[float] = []
        self._stale_server = {q.name for q in Path(server_profile).glob(
            "script_*.log")} if server_profile else set()
        self._last_obs_tick = -1
        self._backend_stopped = False
        self.last_scene_rev = 1
        self.last_scene_hash = "0" * 64
        self._reader_lock = threading.Lock()
        self._reader_stop = threading.Event()
        self._reader_thread = None

    # -- hilo lector de logs (10 ms, durante toda la partida) -------------
    def _lock(self):
        lock = getattr(self, "_reader_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._reader_lock = lock
        return lock

    def _reader_loop(self) -> None:
        stop = getattr(self, "_reader_stop", None)
        while stop is not None and not stop.is_set():
            try:
                self._poll_probe()
                self._poll_server()
            except Exception:
                pass
            stop.wait(0.01)

    def _start_reader(self) -> None:
        if getattr(self, "_reader_thread", None) is not None:
            return
        self._reader_stop = threading.Event()
        thread = threading.Thread(target=self._reader_loop,
                                  name="f52-log-reader", daemon=True)
        self._reader_thread = thread
        thread.start()

    def _stop_reader(self) -> None:
        stop = getattr(self, "_reader_stop", None)
        if stop is not None:
            stop.set()
        thread = getattr(self, "_reader_thread", None)
        if thread is not None:
            thread.join(timeout=2.0)
            self._reader_thread = None

    # -- delegacion base ---------------------------------------------------
    def now_ms(self) -> float:
        return self._inner.now_ms()

    def start(self):
        self._inner.start()
        self._start_reader()
        return self

    def close(self) -> None:
        self._stop_reader()
        self._inner.close()

    def wait_in_world(self, timeout_s: float = 180.0) -> dict:
        # Como f4_partida.RealPeer.wait_in_world pero sondeando [DSBX_F52]:
        # jugador vivo y sin carga mas 10 s sin huecos > 100 ms.
        f4 = f4_module()
        started = time.monotonic()
        deadline = started + timeout_s
        inner = self._inner
        while time.monotonic() < deadline:
            self._poll_probe()
            events = self._events_snapshot()
            states = [ev for ev in events if ev["kind"] == "state"]
            in_world = [ev for ev in states if ev.get("in_world")]
            if in_world:
                first_tick = float(in_world[0]["tick_ms"])
                ticks = [float(ev["tick_ms"]) for ev in events
                         if ev["kind"] in ("state", "frame", "hud")
                         and float(ev["tick_ms"]) >= first_tick]
                info = f4.stable_window(ticks)
                if info["ready"]:
                    return {"ready": True, "reason": None,
                            "state_line_seen": True, **info,
                            "waited_ms": (time.monotonic() - started) * 1000.0,
                            "source": "probe_state"}
            time.sleep(0.05)
        events = self._events_snapshot()
        states = [ev for ev in events if ev["kind"] == "state"]
        ticks = [float(ev["tick_ms"]) for ev in events
                 if ev["kind"] in ("state", "frame", "hud")]
        info = f4.stable_window(ticks)
        return {**info, "ready": False,
                "reason": "sin_estado_in_world" if not any(
                    ev.get("in_world") for ev in states) else "sin_10s_estables",
                "state_line_seen": bool(states),
                "waited_ms": (time.monotonic() - started) * 1000.0,
                "source": "probe_state"}

    @property
    def backend(self):
        return self._inner.backend

    @property
    def tap(self):
        return self._inner.tap

    def _http(self, method, path, body=None, timeout=15.0):
        return self._inner._http(method, path, body, timeout)

    def _timed(self, method, path, body=None):
        t_req = float(self.now_ms())
        status, obj = self._http(method, path, body)
        return status, obj, {"t_req_ms": t_req, "t_done_ms": float(self.now_ms())}

    # -- sonda de cliente [DSBX_F52] ----------------------------------------
    def _poll_probe(self) -> None:
        with self._lock():
            self._poll_probe_locked()

    def _poll_probe_locked(self) -> None:
        inner = self._inner
        if not inner.client_profile:
            return
        try:
            paths = sorted(Path(inner.client_profile).glob("script_*.log"))
        except OSError:
            return
        for path in paths:
            if path.name in inner._stale_logs:
                continue
            data = _read_appended(path, inner._log_offsets)
            if not data:
                continue
            arrival = float(self.now_ms())
            for line in data.decode("utf-8", errors="replace").splitlines():
                key_ev = parse_key_line(line)
                if key_ev is not None:
                    self._key_events().append(key_ev)
                if "[DSBX_F52]" not in line:
                    continue
                ev = parse_f52_probe_line(line)
                if ev is None:
                    continue
                ev["_arrival_ms"] = arrival
                inner._raw_events.append(ev)

    def _poll_server(self) -> None:
        with self._lock():
            self._poll_server_locked()

    def _poll_server_locked(self) -> None:
        inner = self._inner
        if not inner.server_profile:
            return
        try:
            paths = sorted(Path(inner.server_profile).glob("script_*.log"))
        except OSError:
            return
        for path in paths:
            if path.name in self._stale_server:
                continue
            data = _read_appended(path, self._server_offsets)
            if not data:
                continue
            arrival = float(self.now_ms())
            for line in data.decode("utf-8", errors="replace").splitlines():
                self._server_raw.append(line)
                mtick = re.search(r"tick_ms=(\d+)", line)
                if mtick and ("[DSBX_QA_TAKE]" in line or "[DSBX]" in line):
                    self._server_tick_diffs.append(arrival - float(mtick.group(1)))

    def _events_snapshot(self) -> list:
        with self._lock():
            return list(self._inner._raw_events)

    def _client_offset_ms(self):
        diffs = [float(ev["_arrival_ms"]) - float(ev["tick_ms"])
                 for ev in self._events_snapshot() if "_arrival_ms" in ev]
        return clock_offset_ms(diffs)

    def sample_for_ms(self, duration_ms: float) -> None:
        deadline = time.monotonic() + float(duration_ms) / 1000.0
        while time.monotonic() < deadline:
            self._poll_probe()
            self._poll_server()
            time.sleep(0.05)
        self._poll_probe()
        self._poll_server()

    def probe_rows(self) -> list:
        self._poll_probe()
        events = self._events_snapshot()
        off = self._client_offset_ms()
        offset = float(off) if off is not None else 0.0
        states = {}
        for ev in events:
            if ev["kind"] == "state":
                states[int(ev["frame"])] = ev
        out = []
        for ev in events:
            if ev["kind"] not in ("frame", "hud"):
                continue
            st = states.get(int(ev["frame"]))
            if st is None or not st.get("view_pos_m") or not st.get("player_pos_m") \
                    or not st.get("view_dir"):
                continue
            if ev["kind"] == "frame":
                cam = (ev.get("read") or {}).get("cam") or {}
                active = 1
                cam_id = str(cam.get("cam_id") or "")
                cam_t = int(cam.get("t_ms") or 0)
                cam_dur = int(cam.get("dur_ms") or 0)
                playing = int(cam.get("playing") or 0)
            else:
                active = int(ev.get("cam_active") or 0)
                cam_id = str(ev.get("cam_id") or "") if active else ""
                cam_t = 0
                cam_dur = 0
                playing = 0
            chat = ev.get("chat_open")
            if chat is None:
                chat = st.get("chat_open")
            menu_open = ev.get("menu_open")
            if menu_open is None:
                menu_open = st.get("menu_open")
            menu_id = ev.get("menu_id")
            if menu_id is None:
                menu_id = st.get("menu_id")
            out.append({
                "t_ms": float(ev["tick_ms"]) + offset, "take_id": None,
                "frame": int(ev["frame"]), "tick_ms": int(ev["tick_ms"]),
                "cam_active": active, "cam_playing": playing,
                "cam_id": cam_id, "cam_t_ms": cam_t, "cam_dur_ms": cam_dur,
                "hud_visible": bool(ev["hud_visible"]),
                "quickbar_visible": bool(ev["quickbar_visible"]),
                "hud_flags_mask": int(ev["hud_flags_mask"]),
                "aux_vis_mask": int(ev["aux_vis_mask"]),
                "control_disabled": bool(ev["control_disabled"]),
                "view_pos_m": [float(v) for v in st["view_pos_m"]],
                "view_dir": [float(v) for v in st["view_dir"]],
                "player_pos_m": [float(v) for v in st["player_pos_m"]],
                "menu_open": bool(menu_open),
                "menu_id": int(menu_id) if menu_id is not None else -1,
                "chat_open": bool(chat),
            })
        out.sort(key=lambda r: float(r["t_ms"]))
        return out

    def clock_residuals_ms(self) -> list:
        self._poll_probe()
        events = self._events_snapshot()
        if not events:
            return []
        diffs = [float(ev["_arrival_ms"]) - float(ev["tick_ms"])
                 for ev in events if "_arrival_ms" in ev]
        return clock_residuals_from_diffs(diffs)

    def server_tick_offset_ms(self):
        self._poll_server()
        with self._lock():
            diffs = list(self._server_tick_diffs)
        return clock_offset_ms(diffs)

    def server_lines(self) -> list:
        self._poll_server()
        with self._lock():
            return list(self._server_raw)

    def _newest_log(self, profile: str, stale: set):
        if not profile:
            return None
        paths = [p for p in Path(profile).glob("script_*.log")
                 if p.name not in stale]
        if not paths:
            return None
        return max(paths, key=lambda p: p.stat().st_mtime)

    def client_lines(self) -> list:
        path = self._newest_log(self._inner.client_profile, self._inner._stale_logs)
        if path is None:
            return []
        return path.read_bytes().decode("utf-8", errors="replace").splitlines()

    def server_log_text(self) -> str:
        path = self._newest_log(self._inner.server_profile, self._stale_server)
        if path is None:
            lines = self.server_lines()
            return "\n".join(lines) + ("\n" if lines else "")
        return path.read_bytes().decode("utf-8", errors="replace")

    # -- lecturas de cable en el tap -----------------------------------------
    def _wire_read(self, verb: str, take_id: str | None = None):
        tap = self.tap
        if tap is None:
            return None
        verb_by_op = {}
        for rec in tap.records:
            if rec.get("path") == "/poll" and rec.get("dir") == "resp":
                for op in (rec.get("body") or {}).get("ops") or []:
                    if isinstance(op, dict) and op.get("op_id"):
                        verb_by_op[op["op_id"]] = op
        found = None
        for rec in tap.records:
            if rec.get("path") != "/result" or rec.get("dir") != "req":
                continue
            body = rec.get("body") or {}
            op = verb_by_op.get(body.get("op_id"))
            if not op or op.get("verb") != verb:
                continue
            read = body.get("read")
            if take_id is not None and isinstance(read, dict):
                inner_read = read.get("take") or read.get("skew") or {}
                if isinstance(inner_read, dict) and inner_read.get("take_id") not in (None, take_id):
                    continue
            if isinstance(read, dict):
                found = read
        return found

    def take_read(self):
        takes, _d, _f = parse_server_take_lines(self.server_lines())
        if takes:
            return copy.deepcopy(takes[-1]["read"])
        read = self._wire_read("take.read")
        if isinstance(read, dict) and isinstance(read.get("take"), dict):
            return read
        return None

    def skew_read(self):
        read = self._wire_read("take.skew")
        if isinstance(read, dict) and isinstance(read.get("skew"), dict):
            return read
        return None

    def camera_read(self):
        op = self._inner.camera_read()
        if not isinstance(op, dict) or op.get("status") not in (None, "done"):
            return None
        read = op.get("read")
        if isinstance(read, dict) and isinstance(read.get("cam"), dict):
            return read
        return None

    # -- API web de toma -------------------------------------------------------
    def scene_apply(self) -> dict:
        t_req = float(self.now_ms())
        _st, snap, _t = self._timed("GET", "/api/scene")
        if not isinstance(snap, dict) or not snap.get("doc_id"):
            return {"op_id": "", "t_req_ms": t_req,
                    "t_done_ms": float(self.now_ms()), "status": "sin_confirmar",
                    "doc_id": str(snap.get("doc_id") or "") if isinstance(snap, dict) else "",
                    "rev": int(snap.get("rev") or 0) if isinstance(snap, dict) else 0,
                    "hash": str(snap.get("hash") or "") if isinstance(snap, dict) else ""}
        rev = int(snap.get("rev") or 0)
        hash_ = str(snap.get("hash") or "")
        doc_id = str(snap.get("doc_id"))
        self.last_scene_rev = rev
        self.last_scene_hash = hash_
        t_req = float(self.now_ms())
        # Si el servidor acaba de perder el lease, el backend rechaza el apply
        # sin crear la operacion (04:43 del 2026-12-03: las siete tomas se
        # saltaron en 0,4 s). Se reintenta hasta 60 s y se anota el rechazo.
        rejected = []
        limit_ms = float(self.now_ms()) + APPLY_RETRY_MS
        while True:
            t_req = float(self.now_ms())
            status, body = self._http("POST", "/api/apply",
                                      {"doc_id": doc_id, "rev": rev, "hash": hash_})
            op_id = str(body.get("op_id") or "") if isinstance(body, dict) else ""
            if op_id:
                break
            rejected.append({"t_ms": t_req, "http_status": int(status),
                             "reason": str((body or {}).get("reason") or (body or {}).get("error") or "")
                             if isinstance(body, dict) else ""})
            if float(self.now_ms()) >= limit_ms:
                return {"op_id": "", "t_req_ms": t_req,
                        "t_done_ms": float(self.now_ms()), "status": "sin_confirmar",
                        "doc_id": doc_id, "rev": rev, "hash": hash_,
                        "rechazos": rejected[-5:]}
            self.sample_for_ms(1000.0)
        state = ""
        deadline_ms = float(self.now_ms()) + 120000.0
        while float(self.now_ms()) < deadline_ms:
            op = (self.backend.ops.get(op_id) or {}) if self.backend else {}
            state = str(op.get("state") or "")
            if state in ("observado", "done"):
                break
            self.sample_for_ms(100.0)
        return {"op_id": op_id, "t_req_ms": t_req,
                "t_done_ms": float(self.now_ms()),
                "status": state if state else "sin_confirmar",
                "doc_id": doc_id, "rev": rev, "hash": hash_}

    def take_prepare(self):
        t_req = float(self.now_ms())
        status, body = self._http("POST", "/api/take/prepare",
                                  {"doc_id": DOC_ID, "cam_id": CAM_ID})
        take_id = str(body.get("take_id") or "") if isinstance(body, dict) else ""
        return ({"t_req_ms": t_req, "t_done_ms": float(self.now_ms()),
                 "http_status": int(status)}, take_id or None)

    def api_take(self):
        if self._backend_stopped:
            return None
        _st, obj, _t = self._timed("GET", "/api/take")
        return obj if isinstance(obj, dict) else None

    def take_go(self, take_id: str) -> dict:
        t_req = float(self.now_ms())
        status, body = self._http("POST", "/api/take/go", {"take_id": take_id})
        return {"t_req_ms": t_req, "t_done_ms": float(self.now_ms()),
                "http_status": int(status)}

    def take_stop(self, take_id: str) -> dict:
        t_req = float(self.now_ms())
        status, body = self._http("POST", "/api/take/stop", {"take_id": take_id})
        return {"t_req_ms": t_req, "t_done_ms": float(self.now_ms()),
                "http_status": int(status),
                "response": body if isinstance(body, dict) else {}}

    def actor_sample(self):
        self._http("POST", "/api/actors/observe", {"doc_id": DOC_ID})
        deadline_ms = float(self.now_ms()) + 10000.0
        while float(self.now_ms()) < deadline_ms:
            _st, body, _t = self._timed("GET", "/api/actors/observation")
            obs = body.get("observation") if isinstance(body, dict) else None
            if isinstance(obs, dict):
                ticks = [r[9] for r in obs.get("actors") or []
                         if isinstance(r, list) and len(r) > 9]
                if ticks and max(ticks) > self._last_obs_tick:
                    self._last_obs_tick = max(ticks)
                    return {"t_ms": float(self.now_ms()), "read": obs}
            self.sample_for_ms(50.0)
        return None

    # -- teclado real y fotos ---------------------------------------------------
    def _key_events(self) -> list:
        events = getattr(self, "_key_log", None)
        if events is None:
            events = self._key_log = []
        return events

    def _wait_human_key(self, action: str, timeout_s: float = 20.0):
        """Avisa con pitidos (1 = Intro, 2 = Fin, 3 = Esc) y espera a que la
        sonda del cliente vea la tecla fisica. El instante es el tick del
        cliente en el que aparece pulsada, no el del aviso."""
        field, key = KEY_FIELDS[action]
        self._poll_probe()
        with self._lock():
            seen = len(self._key_events())
        for _ in range({"chat": 1, "end": 2, "esc": 3}[action]):
            beep()
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            self._poll_probe()
            with self._lock():
                new = self._key_events()[seen:]
            hit = next((ev for ev in new if ev.get(field) == 1), None)
            off = self._client_offset_ms()
            if hit is not None and off is not None:
                return {"t_press_ms": float(hit["tick_ms"]) + float(off), "key": key,
                        "method": "tecla_fisica", "target_window": "DayZ",
                        "window_focused": hit.get("game_focus") == 1}
            time.sleep(0.02)
        return None

    def _engine_key(self, action: str, timeout_s: float = 5.0):
        """Orden de tecla a la sonda del cliente. El instante es el tick del cliente en el que
        Input.LocalPress salta (Fin) o en el que la sonda abre o cierra el chat."""
        self._poll_probe()
        with self._lock():
            seen = len(self._key_events())
        self._key_seq = getattr(self, "_key_seq", 0) + 1
        path = Path(self._inner.client_profile) / "dsbx_qa_tecla.txt"
        tmp = path.with_suffix(".tmp")
        tmp.write_text("%d %s\n" % (self._key_seq, action), encoding="ascii", newline="\n")
        for intento in range(100):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                # El juego lo lee cada 30 ms y lo tiene abierto un instante.
                if intento == 99:
                    raise
                time.sleep(0.01)
        want = re.compile(r"\[DSBX_F52_ORDER\] tick_ms=(\d+) seq=%d done=1" % self._key_seq)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            self._poll_probe()
            off = self._client_offset_ms()
            if off is not None and action == "end":
                with self._lock():
                    hit = next((ev for ev in self._key_events()[seen:] if ev.get("stop") == 1), None)
                if hit is not None:
                    return {"t_press_ms": float(hit["tick_ms"]) + float(off), "key": "kEnd",
                            "method": "synced_override", "target_window": "DayZ",
                            "window_focused": hit.get("game_focus") == 1}
            elif off is not None:
                m = next((m for m in map(want.search, self._client_log_tail()) if m), None)
                if m is not None:
                    return {"t_press_ms": float(m.group(1)) + float(off), "key": action,
                            "method": "script_menu", "target_window": "DayZ", "window_focused": True}
            time.sleep(0.02)
        return None

    def _client_log_tail(self) -> list:
        path = self._newest_log(self._inner.client_profile, self._inner._stale_logs)
        if path is None:
            return []
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 262144))
            return fh.read().decode("utf-8", errors="replace").splitlines()

    def press_key(self, action: str):
        hwnd = find_window_for_pid(int(self.client_pid or 0))
        if not hwnd or not bring_to_front(hwnd):
            return None
        if self.engine_keys:
            return self._engine_key(action)
        if self.manual_keys:
            if action == "esc":
                beep()
                beep()
                beep()
                time.sleep(3.0)
                return None
            return self._wait_human_key(action)
        if action == "chat":
            scan, vk, ext, key = CHAT_SCAN, VK_RETURN, False, "Intro"
        elif action == "esc":
            scan, vk, ext, key = ESC_SCAN, VK_ESCAPE, False, "kEscape"
        else:
            scan, vk, ext, key = VK_END_SCAN, VK_END, True, "kEnd"
        t_press = float(self.now_ms())
        if not send_scancode(hwnd, scan, vk, ext):
            return None
        return {"t_press_ms": t_press, "key": key,
                "method": "win32_sendinput", "target_window": "DayZ",
                "window_focused": True}

    def capture(self, tag: str):
        if self.photos_dir is None:
            return None
        hwnd = find_window_for_pid(int(self.client_pid or 0))
        if not hwnd:
            return None
        return capture_window_bmp(hwnd, Path(self.photos_dir) / ("%s.bmp" % tag))

    # -- servidor QA / hombre muerto ----------------------------------------------
    def director_uid(self):
        _t, damages, _f = parse_server_take_lines(self.server_lines())
        for row in damages:
            if row["uid"]:
                return row["uid"]
        return None

    def fto_probe(self, take_id: str):
        _t, _d, ftos = parse_server_take_lines(self.server_lines())
        for row in ftos:
            if row["take_id"] == take_id:
                return {"before": row["before"], "after": row["after"]}
        return None

    def stop_backend(self) -> dict:
        t_stop = float(self.now_ms())
        inner = self._inner
        if inner.tap is not None:
            try:
                inner.tap.stop()
            except Exception:
                pass
            inner.tap = None
        if inner.backend is not None:
            try:
                inner.backend.shutdown()
            except Exception:
                pass
        self._backend_stopped = True
        confirmed = False
        if inner.backend is not None:
            try:
                conn = http.client.HTTPConnection("127.0.0.1", inner.backend.port,
                                                  timeout=2.0)
                conn.request("GET", "/api/take")
                conn.getresponse().read()
                conn.close()
                confirmed = False
            except OSError:
                confirmed = True
        return {"t_stop_ms": t_stop, "exit_confirmed": bool(confirmed)}


# ---------------------------------------------------------------------------
# Escenario F5.2 (unico para seco y real)
# ---------------------------------------------------------------------------

_PROBE_KEYS = ("t_ms", "take_id", "frame", "tick_ms", "cam_active",
               "cam_playing", "cam_id", "cam_t_ms", "cam_dur_ms",
               "hud_visible", "quickbar_visible", "hud_flags_mask",
               "aux_vis_mask", "control_disabled", "view_pos_m", "view_dir",
               "player_pos_m", "menu_open", "menu_id", "chat_open")


class Runner:
    def __init__(self, run_dir: Path, peer: Peer, *, takes=None):
        self.run_dir = Path(run_dir)
        self.peer = peer
        self.takes = tuple(takes) if takes else TAKES_ALL
        self.p1_diag = False
        self.t0_ms = 0.0
        self.t0_wall = _wall_hhmmss_mmm()

    # -- utilidades ---------------------------------------------------------
    def _photo(self, tag: str) -> None:
        if self.peer.is_real:
            self.peer.capture(tag)

    def _slice_probe(self, t_from: float, t_to: float, stamp) -> list:
        out = []
        for row in self.peer.probe_rows():
            t = float(row.get("t_ms") or 0.0)
            if t < float(t_from) or t > float(t_to):
                continue
            item = {}
            for key in _PROBE_KEYS:
                if key in row and row[key] is not None:
                    item[key] = row[key]
            item["t_ms"] = t
            item["take_id"] = row.get("_take_id_override", stamp)
            if row.get("probe_key_seen") is not None:
                item["probe_key_seen"] = bool(row["probe_key_seen"])
            out.append(item)
        out.sort(key=lambda r: float(r["t_ms"]))
        return out

    def _wait_until(self, t_target: float) -> None:
        while self.peer.now_ms() < float(t_target):
            self.peer.sample_for_ms(min(100.0, float(t_target) - self.peer.now_ms()))

    def _first_active_t(self, t_after: float):
        for row in self.peer.probe_rows():
            if float(row["t_ms"]) >= float(t_after) and int(row["cam_active"]) == 1:
                return float(row["t_ms"])
        return None

    def _wait_first_active(self, t_after: float, timeout_ms: float = 30000.0):
        deadline = self.peer.now_ms() + timeout_ms
        while self.peer.now_ms() <= deadline:
            got = self._first_active_t(t_after)
            if got is not None:
                return got
            self.peer.sample_for_ms(100.0)
        return None

    def _poll_until(self, fn, pred, timeout_ms: float):
        deadline = self.peer.now_ms() + timeout_ms
        last = fn()
        while not pred(last) and self.peer.now_ms() <= deadline:
            self.peer.sample_for_ms(100.0)
            last = fn()
        return last

    def _final_read(self, timeout_ms: float = 20000.0):
        return self._poll_until(
            self.peer.take_read,
            lambda r: isinstance(r, dict)
            and (r.get("take") or {}).get("state") in ("terminada", "parada"),
            timeout_ms)

    def _api_snapshot(self, timeout_ms: float = 20000.0):
        return self._poll_until(
            self.peer.api_take,
            lambda r: isinstance(r, dict)
            and (r.get("take") or {}).get("state") in ("terminada", "parada"),
            timeout_ms)

    @staticmethod
    def _apply_confirmed(scene_apply) -> bool:
        return isinstance(scene_apply, dict) \
            and scene_apply.get("status") in ("observado", "done")

    def _write_unlaunched(self, name: str, scene_apply: dict) -> None:
        obj = {"take_id": "", "doc_id": DOC_ID,
               "rev": int(scene_apply.get("rev") or 0), "cam_id": CAM_ID,
               "scene_apply": scene_apply}
        write_json(self.run_dir / "takes" / ("%s.json" % name), obj)

    def _server_transitions(self, take_id) -> list:
        offset = self.peer.server_tick_offset_ms()
        if offset is None or not take_id:
            return []
        takes, _d, _f = parse_server_take_lines(self.peer.server_lines())
        out = []
        for row in takes:
            take = row["take"]
            if take.get("take_id") != take_id:
                continue
            state = take.get("state")
            origin = take.get("origin") or None
            if out and out[-1]["state"] == state and out[-1]["origin"] == origin:
                continue
            out.append({"t_ms": float(row["tick_ms"]) + float(offset),
                        "take_id": take_id, "state": state, "origin": origin})
        return out

    def _apply_clock_uncertainty(self, manifest: dict) -> None:
        try:
            residuals = list(self.peer.clock_residuals_ms() or [])
        except Exception:
            residuals = []
        if residuals:
            manifest["clock_uncertainty_ms"] = _p95(residuals)
            manifest["clock_uncertainty_sample_n"] = len(residuals)
        else:
            manifest.pop("clock_uncertainty_ms", None)
            manifest.pop("clock_uncertainty_sample_n", None)

    def _header(self, scene_apply: dict, prepare: dict, go: dict, take_id: str) -> dict:
        return {"take_id": take_id, "doc_id": DOC_ID,
                "rev": int(scene_apply.get("rev") or 0), "cam_id": CAM_ID,
                "scene_apply": scene_apply, "prepare": prepare, "go": go}

    def _prepare_and_go(self):
        scene_apply = self.peer.scene_apply()
        if not self._apply_confirmed(scene_apply):
            return scene_apply, None, None, None
        prepare, take_id = self.peer.take_prepare()
        self.peer.wait_state("armada", 30000.0)
        go = self.peer.take_go(take_id or "")
        return scene_apply, prepare, go, take_id

    # -- tomas ----------------------------------------------------------------
    def _take_simple(self, name: str) -> None:
        scene_apply, prepare, go, take_id = self._prepare_and_go()
        if prepare is None:
            self._write_unlaunched(name, scene_apply)
            return
        obj = self._header(scene_apply, prepare, go, take_id or "")
        if name in ("T1", "T2", "T3") and go is not None:
            # Muestras de posicion de los dos actores cada ~200 ms
            # desde el GO hasta 3 s despues (separar causas en P1).
            samples = []
            end_ms = float(go["t_req_ms"]) + 3000.0
            while True:
                sample = self.peer.actor_sample()
                if sample is not None:
                    samples.append(sample)
                if self.peer.now_ms() >= end_ms:
                    break
                self.peer.sample_for_ms(
                    min(200.0, max(0.0, end_ms - self.peer.now_ms())))
            if samples:
                obj["actor_samples"] = samples
        self.peer.wait_terminal(60000.0)
        self.peer.sample_for_ms(1500.0)
        final_read = self._final_read()
        if final_read is not None:
            obj["final_take_read"] = final_read
        if name in ("T1", "T2", "T3"):
            skew = self._poll_until(self.peer.skew_read,
                                    lambda r: r is not None, 15000.0)
            if skew is not None:
                obj["skew_read"] = skew
            api_take = self._poll_until(
                self.peer.api_take,
                lambda r: isinstance(r, dict)
                and ((r.get("take") or {}).get("desfase") or {}).get("estado") == "medido",
                15000.0)
            if api_take is not None:
                obj["api_take"] = api_take
            fto = self.peer.fto_probe(take_id or "")
            if fto is not None:
                obj["fto_probe"] = fto
        else:
            api_take = self._api_snapshot()
            if api_take is not None:
                obj["api_take"] = api_take
        write_json(self.run_dir / "takes" / ("%s.json" % name), obj)
        if name in ("T1", "T2", "T3", "T6"):
            rows = self._slice_probe(float(prepare["t_req_ms"]),
                                     self.peer.now_ms(), take_id)
            write_jsonl(self.run_dir / "takes" / ("%s_probe.jsonl" % name), rows)

    def _take_t4(self) -> None:
        scene_apply = self.peer.scene_apply()
        if not self._apply_confirmed(scene_apply):
            self._write_unlaunched("T4", scene_apply)
            return
        prepare, take_id = self.peer.take_prepare()
        self.peer.wait_state("armada", 30000.0)
        go = self.peer.take_go(take_id or "")
        rolling = self._wait_first_active(float(go["t_req_ms"]))
        obj = self._header(scene_apply, prepare, go, take_id or "")
        if rolling is None:
            write_json(self.run_dir / "takes" / "T4.json", obj)
            return
        self._photo("T4_antes")
        self._wait_until(rolling + 3000.0)
        stop_op = self.peer.take_stop(take_id or "")
        obj["stop_op"] = stop_op
        self._photo("T4_durante")
        second = self.peer.take_stop(take_id or "")
        second_block: dict = {
            "t_req_ms": second["t_req_ms"], "t_done_ms": second["t_done_ms"],
            "http_status": second["http_status"],
            "response": second.get("response") or {},
        }
        obj["second_stop"] = second_block
        # Las lecturas tras el segundo stop se hacen cuando la toma ya
        # es terminal y han pasado al menos 3 s del segundo stop; en el
        # acto la toma puede seguir `rodando` en la sonda/API.
        self._poll_until(self.peer.api_take,
                         lambda r: isinstance(r, dict)
                         and (r.get("take") or {}).get("state")
                         in ("terminada", "parada"),
                         15000.0)
        self._wait_until(float(second["t_req_ms"]) + 3000.0)
        after_read = self.peer.take_read()
        if after_read is not None:
            second_block["after_take_read"] = after_read
        after_api = self.peer.api_take()
        if after_api is not None:
            second_block["after_api_take"] = after_api
        # Transiciones reales de la sonda de servidor, recogidas hasta
        # al menos 3 s despues del segundo stop.
        self._wait_until(float(second["t_req_ms"]) + 3000.0)
        transitions = self._server_transitions(take_id)
        if transitions:
            obj["take_transitions"] = transitions
        samples = []
        # Una muestra cada 600 ms. En la partida cada observacion ya tarda
        # unos 700 ms y no se espera mas: el evaluador no admite huecos de 1 s.
        t_first = self.peer.now_ms()
        for i in range(5):
            due = t_first + 600.0 * i
            if i and self.peer.now_ms() < due:
                self.peer.sample_for_ms(due - self.peer.now_ms())
            sample = self.peer.actor_sample()
            if sample is not None:
                samples.append(sample)
        if samples:
            obj["actor_samples"] = samples
        self._wait_until(float(stop_op["t_req_ms"]) + 1000.0)
        self._photo("T4_despues_1s")
        final_read = self._final_read()
        if final_read is not None:
            obj["final_take_read"] = final_read
        api_take = self._api_snapshot()
        if api_take is not None:
            obj["api_take"] = api_take
        write_json(self.run_dir / "takes" / "T4.json", obj)
        rows = self._slice_probe(float(prepare["t_req_ms"]),
                                 self.peer.now_ms(), take_id)
        write_jsonl(self.run_dir / "takes" / "T4_probe.jsonl", rows)

    def _take_t5(self) -> None:
        scene_apply = self.peer.scene_apply()
        if not self._apply_confirmed(scene_apply):
            self._write_unlaunched("T5", scene_apply)
            return
        prepare, take_id = self.peer.take_prepare()
        obj = self._header(scene_apply, prepare,
                           {"t_req_ms": float(prepare["t_done_ms"]),
                            "t_done_ms": float(prepare["t_done_ms"]),
                            "http_status": 200}, take_id or "")
        self.peer.wait_state("armada", 30000.0)

        if getattr(self.peer, "engine_keys", False):
            # A partir de aqui la sonda cierra el menu de pausa que DayZ abre al perder el foco.
            self.peer.press_key("limpia")
            self.peer.sample_for_ms(500.0)
        # Negativo con chat abierto sobre la toma armada (antes del GO).
        before_take = self.peer.take_read()
        before_cam = self.peer.camera_read()
        neg_start = self.peer.now_ms()
        chat_kp = self.peer.press_key("chat")
        chat_seen = False
        if chat_kp is not None:
            deadline = self.peer.now_ms() + 3000.0
            while self.peer.now_ms() <= deadline and not chat_seen:
                self.peer.sample_for_ms(100.0)
                chat_seen = any(
                    r.get("chat_open") is True
                    and float(r["t_ms"]) >= float(chat_kp["t_press_ms"])
                    for r in self.peer.probe_rows())
        neg_chat: dict = {"take_id": take_id}
        if before_take is not None:
            neg_chat["before_take_read"] = before_take
        if before_cam is not None:
            neg_chat["before_cam_read"] = before_cam
        if chat_kp is not None and chat_seen:
            # Margen para que la fila previa a abrir el chat quede fuera
            # de la ventana de +/-250 ms que el oraculo envuelve.
            self.peer.sample_for_ms(400.0)
            end_kp = self.peer.press_key("end")
            if end_kp is not None:
                neg_chat["key_press"] = end_kp
                self.peer.sample_for_ms(600.0)
        after_take = self.peer.take_read()
        if after_take is not None:
            neg_chat["after_take_read"] = after_take
        after_cam = self.peer.camera_read()
        if after_cam is not None:
            neg_chat["after_cam_read"] = after_cam
        neg_chat["t_after_ms"] = float(self.peer.now_ms())
        obj["neg_chat_open"] = neg_chat
        rows = self._slice_probe(neg_start, self.peer.now_ms(), take_id)
        write_jsonl(self.run_dir / "takes" / "T5_neg_chat_probe.jsonl", rows)
        self.peer.press_key("esc")
        self.peer.sample_for_ms(200.0)

        # Positiva: Fin a los 3 s de toma rodando.
        go = self.peer.take_go(take_id or "")
        obj["go"] = go
        rolling = self._wait_first_active(float(go["t_req_ms"]))
        if rolling is not None:
            self._photo("T5_antes")
            # A mano se avisa antes: la pulsacion tiene que caer en [2,5, 3,5] s.
            lead = 2500.0 if getattr(self.peer, "manual_keys", False) else 3000.0
            self._wait_until(rolling + lead)
            kp = self.peer.press_key("end")
            if kp is not None:
                obj["key_press"] = kp
            self._photo("T5_durante")
            self.peer.wait_terminal(60000.0)
            self.peer.sample_for_ms(1200.0)
            self._photo("T5_despues_1s")
        final_read = self._final_read()
        if final_read is not None:
            obj["final_take_read"] = final_read
        api_take = self._api_snapshot()
        if api_take is not None:
            obj["api_take"] = api_take
        rows = self._slice_probe(float(prepare["t_req_ms"]),
                                 self.peer.now_ms(), take_id)
        write_jsonl(self.run_dir / "takes" / "T5_probe.jsonl", rows)

        # Negativo sin toma viva: Fin tras la parada de la positiva.
        neg2_start = self.peer.now_ms()
        before2_take = self.peer.take_read()
        before2_cam = self.peer.camera_read()
        kp2 = self.peer.press_key("end")
        if kp2 is not None:
            self.peer.sample_for_ms(600.0)
        neg_notake: dict = {"t_after_ms": float(self.peer.now_ms())}
        if before2_take is not None:
            neg_notake["before_take_read"] = before2_take
        if before2_cam is not None:
            neg_notake["before_cam_read"] = before2_cam
        after2_take = self.peer.take_read()
        if after2_take is not None:
            neg_notake["after_take_read"] = after2_take
        after2_cam = self.peer.camera_read()
        if after2_cam is not None:
            neg_notake["after_cam_read"] = after2_cam
        if kp2 is not None:
            neg_notake["key_press"] = kp2
        obj["neg_no_take"] = neg_notake
        rows = self._slice_probe(neg2_start, self.peer.now_ms(), None)
        write_jsonl(self.run_dir / "takes" / "T5_neg_notake_probe.jsonl", rows)
        write_json(self.run_dir / "takes" / "T5.json", obj)

    def _take_t7(self) -> None:
        scene_apply, prepare, go, take_id = self._prepare_and_go()
        if prepare is None:
            self._write_unlaunched("T7", scene_apply)
            return
        obj = self._header(scene_apply, prepare, go, take_id or "")
        rolling = self._wait_first_active(float(go["t_req_ms"]))
        if rolling is not None:
            self._wait_until(rolling + 1000.0)
        self._photo("T7_antes")
        backend_stop = self.peer.stop_backend()
        obj["backend_stop"] = backend_stop
        self._photo("T7_durante")
        # Sin backend: se siguen leyendo los logs del juego hasta ver el
        # final en el servidor o agotar el tope (lease + margen).
        deadline = self.peer.now_ms() + LEASE_MS + 8000.0
        photo_done = False
        while self.peer.now_ms() <= deadline:
            self.peer.sample_for_ms(200.0)
            if not photo_done and self.peer.now_ms() >= float(backend_stop["t_stop_ms"]) + 1000.0:
                self._photo("T7_despues_1s")
                photo_done = True
            takes, _d, _f = parse_server_take_lines(self.peer.server_lines())
            if any(r["take"].get("take_id") == take_id
                   and r["take"].get("state") == "parada"
                   and r["take"].get("origin") == "hombre_muerto"
                   for r in takes):
                break
        self.peer.sample_for_ms(1200.0)
        uid = self.peer.director_uid()
        if uid:
            obj["director_uid"] = uid
        obj["log_anchor"] = {"t_ms": float(self.t0_ms), "wall": self.t0_wall}
        write_json(self.run_dir / "takes" / "T7.json", obj)
        rows = self._slice_probe(float(prepare["t_req_ms"]),
                                 self.peer.now_ms(), take_id)
        write_jsonl(self.run_dir / "takes" / "T7_probe.jsonl", rows)

    # -- comprobacion de la precarga (brief F5.2 §9) ---------------------------
    def _p1_diag(self) -> None:
        """GO a 0,4 y 1,4 s de prepare, y prepare + 5 s sin GO. Deja
        `p1_diag.json` aparte; no forma parte del veredicto."""
        out = {"go": [], "sin_go": None}
        for delay_ms in (400.0, 1400.0):
            scene = self.peer.scene_apply()
            prepare, take_id = self.peer.take_prepare()
            armed = self.peer.wait_state("armada", 30000.0)
            self._wait_until(float(prepare["t_req_ms"]) + delay_ms)
            go = self.peer.take_go(take_id or "")
            self.peer.wait_terminal(60000.0)
            skew = self._poll_until(self.peer.skew_read, lambda r: r is not None
                                    and ((r.get("skew") or {}).get("take_id") == take_id), 15000.0)
            out["go"].append({"pedido_ms": delay_ms, "take_id": take_id, "escena": scene.get("status"),
                              "armada": bool(armed), "go": go,
                              "go_tras_prepare_ms": float(go["t_req_ms"]) - float(prepare["t_req_ms"]),
                              "skew": skew})
        scene = self.peer.scene_apply()
        prepare, take_id = self.peer.take_prepare()
        samples = []
        while self.peer.now_ms() < float(prepare["t_req_ms"]) + 5000.0:
            sample = self.peer.actor_sample()
            if sample is not None:
                samples.append(sample)
        stop = self.peer.take_stop(take_id or "")
        xz = [(row[2] / 1000.0, row[4] / 1000.0) for s in samples
              for row in (s.get("read") or {}).get("actors") or [] if row[0] == "act-01"]
        drift = max((math.dist(xz[0], q) for q in xz), default=None) if xz else None
        out["sin_go"] = {"take_id": take_id, "escena": scene.get("status"), "muestras": len(xz),
                         "desplazamiento_max_m": drift, "stop": stop, "actor_samples": samples}
        write_json(self.run_dir / "p1_diag.json", out)
        self.peer.sample_for_ms(1000.0)

    # -- corrida ---------------------------------------------------------------
    def run(self, manifest: dict) -> dict:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        (self.run_dir / "takes").mkdir(parents=True, exist_ok=True)
        (self.run_dir / "logs").mkdir(parents=True, exist_ok=True)
        self.t0_ms = float(self.peer.now_ms())
        self.t0_wall = _wall_hhmmss_mmm()
        self.peer.set_anchor(self.t0_wall)
        manifest["t0_ms"] = float(self.t0_ms)
        manifest["t0_wall"] = self.t0_wall
        wait_info = self.peer.wait_in_world(180.0)
        write_json(self.run_dir / "in_world_wait.json", wait_info)
        if not wait_info.get("ready"):
            self._apply_clock_uncertainty(manifest)
            write_json(self.run_dir / "manifest.json", manifest)
            verdict = f52_eval().evaluate(self.run_dir)
            write_json(self.run_dir / "verdict.json", verdict)
            return verdict

        if getattr(self.peer, "engine_keys", False):
            # Desde aqui la sonda cierra el menu de pausa que DayZ abre al perder el foco: en la partida completa del
            # 2026-12-03 16:34 dejo P1 y P2 sin medir.
            self.peer.press_key("limpia")
            self.peer.sample_for_ms(500.0)
        if self.p1_diag:
            self._p1_diag()
        for name in TAKES_ALL:
            if name not in self.takes:
                continue
            if name in ("T1", "T2", "T3", "T6"):
                self._take_simple(name)
            elif name == "T4":
                self._take_t4()
            elif name == "T5":
                self._take_t5()
            elif name == "T7":
                self._take_t7()

        server_text = ""
        if self.peer.is_real and hasattr(self.peer, "server_log_text"):
            server_text = self.peer.server_log_text()
        if not server_text:
            lines = self.peer.server_lines()
            server_text = "\n".join(lines) + ("\n" if lines else "")
        (self.run_dir / "logs" / "server_script.log").write_bytes(
            server_text.encode("utf-8"))
        client_lines = self.peer.client_lines()
        (self.run_dir / "logs" / "client_script.log").write_bytes(
            ("\n".join(client_lines) + ("\n" if client_lines else "")).encode("utf-8"))

        self._apply_clock_uncertainty(manifest)
        write_json(self.run_dir / "manifest.json", manifest)
        verdict = f52_eval().evaluate(self.run_dir)
        write_json(self.run_dir / "verdict.json", verdict)
        return verdict


# ---------------------------------------------------------------------------
# Procedencia (manifest) y modos seco/real
# ---------------------------------------------------------------------------

def scene_manifest(rev: int) -> dict:
    return {"doc_id": DOC_ID, "rev": int(rev), "cam_id": CAM_ID,
            "cam_keys_n": len(CAM_KEYS), "cam_dur_ms": CAM_DUR_MS,
            "actors": [
                {"actor_id": "act-01", "kind": "move", "behaviour": "ONCE"},
                {"actor_id": "act-02", "kind": "gesture", "emote": "EmoteNod"},
            ]}


def build_manifest(*, git_head, git_dirty: bool, pbo_sha256: dict,
                   dayz_version: str, mod_server: str, mod_client: str,
                   rev: int, dry: bool) -> dict:
    manifest = {
        "schema": "dsbx-f52-evidence/1",
        "git_head": git_head,
        "git_dirty": bool(git_dirty),
        "build": "diag",
        "dayz_version": dayz_version,
        "probe_version": PROBE_VERSION,
        "pbo_sha256": dict(pbo_sha256),
        "mods": {"server": mod_server, "client": mod_client},
        "lease_ms": LEASE_MS,
        "started_utc": _utc_iso(),
        "t0_ms": 0.0,
        "t0_wall": _wall_hhmmss_mmm(),
        "scene": scene_manifest(rev),
    }
    if dry:
        manifest["dry"] = True
    return manifest


def _parse_tomas(text):
    if not text:
        return None
    out = []
    for part in str(text).split(","):
        name = part.strip().upper()
        if name not in TAKES_ALL:
            raise ValueError("toma desconocida: %s" % part)
        if name not in out:
            out.append(name)
    return tuple(out) or None


def run_dry(out_dir: Path, *, peer_factory=None, takes=None) -> dict:
    """Corrida completa sin DayZ: peer falso, evidencia y verdict.json."""
    out_dir = Path(out_dir)
    doc = load_scene_doc()
    head, _dirty = git_provenance(REPO_ROOT)
    probe_cfg = QA_DIR / "probe" / "DayZSandbox_QA_F52" / "config.cpp"
    manifest = build_manifest(
        git_head=head or "0" * 40, git_dirty=False,
        pbo_sha256={
            "core": sha256_file(REPO_ROOT / "DayZSandbox" / "config.cpp"),
            "adapter": sha256_file(REPO_ROOT / "DayZSandbox_Expansion" / "config.cpp"),
            "qa_probe_client": sha256_file(probe_cfg),
            "qa_probe_server": sha256_file(probe_cfg),
        },
        dayz_version="dry-sin-dayz",
        mod_server="@CF;@DayZSandbox;@DayZSandbox_Expansion;@DayZSandbox_QA_F52",
        mod_client="@CF;@DayZSandbox;@DayZSandbox_Expansion;@DayZSandbox_QA_F52",
        rev=1, dry=True)
    peer = peer_factory() if peer_factory is not None else FakePeer(doc)
    try:
        return Runner(out_dir, peer, takes=takes).run(manifest)
    finally:
        peer.close()


def _server_ctl(args: list, timeout_s: float = 300.0) -> list:
    f4 = f4_module()
    return f4._server_ctl(args, timeout_s)


def run_real(args) -> dict:
    out_dir = Path(args.out)
    work = Path(args.work_root)
    work.mkdir(parents=True, exist_ok=True)
    doc = load_scene_doc()
    ctl = Path(args.server_ctl)
    state = {"server": {"pid": 0, "start_time": ""},
             "client": {"pid": 0, "start_time": ""}}

    def _write_pids():
        (work / "f52_pids_final.json").write_text(
            json.dumps(state, ensure_ascii=False) + "\n",
            encoding="utf-8", newline="\n")

    def _ctl(action):
        found = _server_ctl([
            ctl, "-Action", action,
            "-ServerExe", args.server_exe, "-ServerArgs", args.server_args,
            "-WorkingDir", args.working_dir, "-ProfileDir", args.server_profile,
            "-ServerPid", str(state["server"]["pid"]),
            "-ServerStart", state["server"]["start_time"],
            "-ClientExe", args.client_exe, "-ClientArgs", args.client_args,
            "-ClientWorkingDir", args.working_dir,
            "-ClientPid", str(state["client"]["pid"]),
            "-ClientStart", state["client"]["start_time"],
            "-ClientProfileDir", args.client_profile,
            "-ClientMods", args.mod_client,
            "-Port", str(args.port),
        ])
        if action == "start" and found:
            state["server"] = {"pid": int(found[0].get("pid") or 0),
                               "start_time": str(found[0].get("start_time") or "")}
            if len(found) > 1:
                state["client"] = {"pid": int(found[1].get("pid") or 0),
                                   "start_time": str(found[1].get("start_time") or "")}
        _write_pids()
        return found

    head = args.git_head
    dirty = bool(args.git_dirty)
    if not head:
        head, dirty = git_provenance(REPO_ROOT)
    manifest = build_manifest(
        git_head=head or "0" * 40, git_dirty=dirty,
        pbo_sha256={
            "core": sha256_file(Path(args.core_pbo)),
            "adapter": sha256_file(Path(args.adapter_pbo)),
            "qa_probe_client": sha256_file(Path(args.qa_pbo)),
            "qa_probe_server": sha256_file(Path(args.qa_pbo)),
        },
        dayz_version=args.dayz_version or "DayZDiag",
        mod_server=args.mod_server, mod_client=args.mod_client,
        rev=1, dry=False)

    peer = RealPeer(work_dir=work / "backend",
                    server_profile=args.server_profile,
                    client_profile=args.client_profile, doc=doc)
    peer.photos_dir = out_dir / "photos"
    peer.start()  # backend+tap+dsbx_peer.json antes de arrancar DayZ
    try:
        f4 = f4_module()
        f4.place_player_spawn(work / "mission" / "mpmissions"
                              / "dayzOffline.chernarusplus" / "init.c")
        _ctl("start")
        peer.client_pid = int(state["client"]["pid"] or 0)
        peer.manual_keys = bool(getattr(args, "tecla_manual", False))
        peer.engine_keys = bool(getattr(args, "tecla_motor", False))
        # Una orden de una partida anterior se ejecutaria al entrar.
        (Path(args.client_profile) / "dsbx_qa_tecla.txt").unlink(missing_ok=True)
        manifest["scene"] = scene_manifest(peer.last_scene_rev or 1)
        runner = Runner(out_dir, peer,
                      takes=_parse_tomas(args.tomas))
        runner.p1_diag = bool(getattr(args, "p1_diag", False))
        return runner.run(manifest)
    finally:
        peer.close()
        try:
            _ctl("stop")
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Runner de la partida F5.2.")
    p.add_argument("--dry", action="store_true", help="peer falso, sin DayZ")
    p.add_argument("--real", action="store_true", help="DayZDiag real")
    p.add_argument("--out", required=True, help="carpeta de evidencia (nueva)")
    p.add_argument("--tomas", default="",
                   help="lista T1,T4,... para repetir solo unas tomas")
    p.add_argument("--work-root", default="", help="carpeta de trabajo (real)")
    p.add_argument("--server-ctl", default=str(QA_DIR / "live" / "f2p_server_ctl.ps1"))
    p.add_argument("--server-exe", default="")
    p.add_argument("--server-args", default="")
    p.add_argument("--client-exe", default="")
    p.add_argument("--client-args", default="")
    p.add_argument("--working-dir", default="")
    p.add_argument("--server-profile", default="")
    p.add_argument("--client-profile", default="")
    p.add_argument("--core-pbo", default="")
    p.add_argument("--adapter-pbo", default="")
    p.add_argument("--qa-pbo", default="")
    p.add_argument("--mod-server", default="")
    p.add_argument("--mod-client", default="")
    p.add_argument("--port", type=int, default=2302)
    p.add_argument("--dayz-version", default="")
    p.add_argument("--git-head", default="")
    p.add_argument("--git-dirty", action="store_true")
    p.add_argument("--p1-diag", action="store_true",
                   help="antes de las tomas, GO a 0,4 y 1,4 s de prepare y 5 s sin GO")
    p.add_argument("--tecla-motor", action="store_true",
                   help="la sonda del cliente pulsa Fin con SyncedOverride (solo DayZDiag)")
    p.add_argument("--tecla-manual", action="store_true",
                   help="Intro, Fin y Esc las pulsa una persona al oir 1, 2 o 3 pitidos")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.dry == args.real:
        print("elige exactamente uno: --dry o --real", file=sys.stderr)
        return 2
    try:
        takes = _parse_tomas(args.tomas)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if args.dry:
        verdict = run_dry(Path(args.out), takes=takes)
    else:
        if not args.work_root:
            args.work_root = str(Path(args.out).parent / "f52-work")
        verdict = run_real(args)
    print(json.dumps({"verdict": verdict["verdict"],
                      "exit_code": verdict["exit_code"],
                      "criteria": {k: v["verdict"]
                                   for k, v in verdict["criteria"].items()}},
                     ensure_ascii=False, sort_keys=True))
    return int(verdict["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
