#!/usr/bin/env python3
"""Diagnostico visual de la camara del cliente (encargo F4-diag).

Cruza fotos de la ventana del cliente (5 fotos/s objetivo, reducidas a
~480 px) con la sonda [DSBX_F4] para confirmar o descartar: (1) imagen
congelada mientras el motor/pose sigue, (2) tras Esc+Esc con camara
activa la escena no se restaura (control/exclusiones/HUD/barra).

Seguridad de captura: la ventana se localiza SOLO por el PID del cliente
lanzado por el propio runner, nunca por el titulo. Antes de cada foto y
de cada tecla (solo Esc) se comprueba que la ventana en primer plano es
de ese PID; si no, ni foto ni tecla y se anota el hueco. El foco se pide
como mucho una vez al empezar cada escena, nunca en bucle.

Modos: --dry (sintetico, sin DayZ, reutiliza el peer falso y la mate-
matica de pose de qa/live/f4_partida.py sin tocarlo) y --real (mismo
arranque servidor+cliente que run_f4_partida.ps1 / f4_partida.run_real).

Solo biblioteca estandar (ctypes/zlib para captura y PNG en real).
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import re
import struct
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

QA_DIR = Path(__file__).resolve().parent.parent
DEV_ROOT = QA_DIR.parent
REPO_ROOT = DEV_ROOT.parent
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

TARGET_CAPTURE_FPS = 5.0
CAPTURE_INTERVAL_MS = 200.0
FRAME_GAP_MS = 200.0
FROZEN_DIFF_EPS = 1.0
FROZEN_MIN_MS = 400.0
POSE_MOVE_M = 0.05
POSE_MOVE_DEG = 0.5
TARGET_WIDTH = 480
RECENT_PROBE_MS = 1000.0
ESC_ATTRIBUTION_MS = 500.0
TRANSITION_FIELDS = ("menu_open", "excl_menu", "ctrl", "ctrl_mode",
                     "hud_mask", "qb_vis")
_SNAPSHOT_FIELDS = ("pose", "cam_t_ms", "dur_ms", "cam_active", "cam_id",
                    "playing", "control_disabled", "control_mode",
                    "input_exclude_menu", "hud_visible", "quickbar_visible",
                    "hud_flags_mask", "aux_vis_mask", "menu_open", "menu_id",
                    "frame", "kind", "tick_ms", "ctrl", "excl_menu",
                    "hud_mask", "qb_vis", "in_world")


def _load_f4():
    spec = importlib.util.spec_from_file_location(
        "f4_partida_diag", QA_DIR / "live" / "f4_partida.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


F4 = _load_f4()


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json(path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes((json.dumps(obj, ensure_ascii=False, indent=2,
                                       sort_keys=True) + "\n").encode("utf-8"))


def write_jsonl(path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n"
                   for r in rows)
    Path(path).write_bytes(text.encode("utf-8"))


# ---------------------------------------------------------------------------
# Imagenes RGB (dict width/height/rgb bytes), PNG y hoja de contactos
# ---------------------------------------------------------------------------

def image_hash(rgb: bytes) -> str:
    return hashlib.sha256(rgb).hexdigest()


def mean_abs_diff(a: bytes, b: bytes):
    if len(a) != len(b) or not a:
        return None
    return sum(abs(x - y) for x, y in zip(a, b)) / float(len(a))


def downscale_rgb(w: int, h: int, rgb: bytes, target_w: int = TARGET_WIDTH):
    if w <= target_w or w == 0:
        return w, h, rgb
    nh = max(1, int(round(h * target_w / float(w))))
    out = bytearray(target_w * nh * 3)
    for y in range(nh):
        sy = min(h - 1, int(y * h / nh))
        for x in range(target_w):
            sx = min(w - 1, int(x * w / target_w))
            src, dst = (sy * w + sx) * 3, (y * target_w + x) * 3
            out[dst:dst + 3] = rgb[src:src + 3]
    return target_w, nh, bytes(out)


def encode_png(w: int, h: int, rgb: bytes) -> bytes:
    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)
        raw.extend(rgb[y * stride:(y + 1) * stride])
    def chunk(kind, data):
        c = kind + data
        return struct.pack(">I", len(data)) + c + struct.pack(
            ">I", zlib.crc32(c) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def image_metrics(w: int, h: int, rgb: bytes) -> dict:
    """Nitidez = gradiente horizontal medio; luz = media de luminancia."""
    if not w or not h or len(rgb) < w * h * 3:
        return {"nitidez": None, "luz_media": None}
    total, grad, n, gn = 0.0, 0.0, 0, 0
    for y in range(h):
        base = y * w * 3
        prev = None
        for x in range(w):
            i = base + x * 3
            lum = (int(rgb[i]) + int(rgb[i + 1]) + int(rgb[i + 2])) / 3.0
            total += lum; n += 1
            if prev is not None:
                grad += abs(lum - prev); gn += 1
            prev = lum
    return {"nitidez": (grad / gn) if gn else 0.0,
            "luz_media": (total / n) if n else 0.0}


def synthetic_image(seed: float, w: int = 96, h: int = 54) -> dict:
    """Imagen sintetica determinista: cambia con seed, identica si seed igual."""
    s = int(seed)
    out = bytearray(w * h * 3)
    bx = (s * 7) % max(1, w - 16)
    for y in range(h):
        for x in range(w):
            i = (y * w + x) * 3
            out[i] = (x * 2 + s * 3) % 256
            out[i + 1] = (y * 4 + s * 5) % 256
            out[i + 2] = (x + y + s * 11) % 256
            if bx <= x < bx + 12 and 10 <= y < 30:
                out[i], out[i + 1], out[i + 2] = 255, 255, 0
    return {"width": w, "height": h, "rgb": bytes(out)}


def make_contact_sheet(images, cols: int = 3, thumb_w: int = 160):
    if not images:
        return None
    picked = images
    if len(picked) > 6:
        idx = [round(i * (len(picked) - 1) / 5.0) for i in range(6)]
        picked = [images[i] for i in idx]
    tw, th = thumb_w, max(1, int(round(picked[0]["height"] * thumb_w
                                       / float(picked[0]["width"]))))
    rows = (len(picked) + cols - 1) // cols
    cw, ch = cols * tw, rows * th
    canvas = bytearray([32] * (cw * ch * 3))
    for n, img in enumerate(picked):
        sw, sh, srgb = downscale_rgb(img["width"], img["height"],
                                     img["rgb"], tw)
        hh = min(th, sh)
        ox, oy = (n % cols) * tw, (n // cols) * th
        for y in range(hh):
            for x in range(tw):
                src = (y * sw + x) * 3
                dst = ((oy + y) * cw + ox + x) * 3
                canvas[dst:dst + 3] = srgb[src:src + 3]
    return {"width": cw, "height": ch, "rgb": bytes(canvas)}


# ---------------------------------------------------------------------------
# Ventana por PID (nunca por titulo) + guarda de foco/teclas
# ---------------------------------------------------------------------------

def find_window_for_pid(windows, client_pid: int):
    """Ventana visible del PID exacto; el titulo nunca selecciona."""
    for win in windows or []:
        if int(win.get("pid") or 0) == int(client_pid) and win.get("hwnd"):
            if win.get("visible", True):
                return win
    return None


class CaptureGuard:
    """Antes de foto/tecla: primer plano debe ser del PID del cliente."""

    def __init__(self, client_pid, list_windows, foreground_hwnd,
                 capture_fn, send_key_fn, focus_fn=None):
        self.client_pid = int(client_pid)
        self._list_windows = list_windows
        self._foreground_hwnd = foreground_hwnd
        self._capture_fn = capture_fn
        self._send_key_fn = send_key_fn
        self._focus_fn = focus_fn
        self.gaps: list[dict] = []
        self.key_events: list[dict] = []
        self._focused_scenes: set = set()
        self.focus_attempts: list[dict] = []

    def focus_once_per_scene(self, scene: str, t_ms: float) -> None:
        if scene in self._focused_scenes or self._focus_fn is None:
            return
        self._focused_scenes.add(scene)
        win = find_window_for_pid(self._list_windows(), self.client_pid)
        self.focus_attempts.append({"scene": scene, "t_ms": float(t_ms),
                                    "hwnd": win.get("hwnd") if win else None})
        if win:
            self._focus_fn(win)

    def _check(self, scene: str, t_ms: float, kind: str):
        windows = self._list_windows()
        target = find_window_for_pid(windows, self.client_pid)
        if target is None:
            reason = "ventana_cliente_no_encontrada_para_pid_%d" % self.client_pid
            self.gaps.append({"t_ms": float(t_ms), "scene": scene,
                              "kind": kind, "reason": reason})
            return None, reason
        fg = self._foreground_hwnd()
        if not fg:
            reason = "sin_ventana_en_primer_plano"
            self.gaps.append({"t_ms": float(t_ms), "scene": scene,
                              "kind": kind, "reason": reason})
            return None, reason
        fg_win = next((w for w in windows if w.get("hwnd") == fg), None)
        if fg_win is None or int(fg_win.get("pid") or 0) != self.client_pid:
            fg_pid = int(fg_win.get("pid") or 0) if fg_win else 0
            reason = ("primer_plano_de_otro_pid_%d" % fg_pid)
            self.gaps.append({"t_ms": float(t_ms), "scene": scene,
                              "kind": kind, "reason": reason,
                              "foreground_hwnd": fg,
                              "foreground_pid": fg_pid,
                              "foreground_title": (fg_win or {}).get("title", "")})
            return None, reason
        return target, None

    def capture(self, scene: str, t_ms: float):
        target, reason = self._check(scene, t_ms, "foto")
        if target is None:
            return None
        return self._capture_fn(target)

    def send_esc(self, scene: str, t_ms: float) -> bool:
        """Unica tecla permitida: Esc, y solo con el foco del cliente."""
        target, reason = self._check(scene, t_ms, "tecla")
        sent = False
        if target is not None:
            self._send_key_fn("ESC")
            sent = True
        self.key_events.append({"t_ms": float(t_ms), "scene": scene,
                                "key": "ESC", "sent": sent,
                                "reason": reason})
        return sent

    def send_esc_if(self, scene: str, t_ms: float, menu_open,
                    want_open: bool) -> bool:
        """Esc condicional: abrir solo si menu_open=0, cerrar solo si =1.

        Sin lectura reciente (menu_open=None) no se pulsa nada.
        """
        if menu_open is None:
            self.key_events.append({
                "t_ms": float(t_ms), "scene": scene, "key": "ESC",
                "sent": False, "reason": "sin_lectura_reciente_menu_open",
                "want_open": bool(want_open)})
            return False
        if want_open and menu_open:
            self.key_events.append({
                "t_ms": float(t_ms), "scene": scene, "key": "ESC",
                "sent": False, "reason": "menu_ya_abierto",
                "want_open": True})
            return False
        if not want_open and not menu_open:
            self.key_events.append({
                "t_ms": float(t_ms), "scene": scene, "key": "ESC",
                "sent": False, "reason": "menu_ya_cerrado",
                "want_open": False})
            return False
        return self.send_esc(scene, t_ms)

    def send_menu_if(self, scene: str, t_ms: float, menu_open,
                     want_open: bool) -> bool:
        """Menu por fichero (dsbx_f4_menu.txt): sin teclado ni foco.

        La sonda abre/cierra el menu al ver el fichero, asi que esta via
        NO exige que la ventana este en primer plano (las fotos si).
        Condicional como send_esc_if: sin lectura reciente no se pide,
        y no se pide lo que ya esta en el estado deseado.
        """
        if menu_open is None:
            self.key_events.append({
                "t_ms": float(t_ms), "scene": scene, "key": "MENU",
                "sent": False, "reason": "sin_lectura_reciente_menu_open",
                "want_open": bool(want_open), "via": "menu_file"})
            return False
        if want_open and menu_open:
            self.key_events.append({
                "t_ms": float(t_ms), "scene": scene, "key": "MENU",
                "sent": False, "reason": "menu_ya_abierto",
                "want_open": True, "via": "menu_file"})
            return False
        if not want_open and not menu_open:
            self.key_events.append({
                "t_ms": float(t_ms), "scene": scene, "key": "MENU",
                "sent": False, "reason": "menu_ya_cerrado",
                "want_open": False, "via": "menu_file"})
            return False
        self._send_key_fn("MENU")
        self.key_events.append({
            "t_ms": float(t_ms), "scene": scene, "key": "MENU",
            "sent": True, "reason": None, "want_open": bool(want_open),
            "via": "menu_file"})
        return True


# ---------------------------------------------------------------------------
# Sonda [DSBX_F4]: normalizacion y lectura mas cercana
# ---------------------------------------------------------------------------

_MENU_RE = re.compile(r"menu_open=(\d) menu_id=(-?\d+)")


def parse_diag_probe_line(line: str):
    ev = F4.parse_probe_line(line)
    if ev is None:
        return None
    m = _MENU_RE.search(line)
    ev["menu_open"] = (m.group(1) == "1") if m else None
    ev["menu_id"] = int(m.group(2)) if m else None
    return ev


def normalize_probe(ev: dict) -> dict:
    cam = {}
    if isinstance(ev.get("read"), dict):
        cam = ev["read"].get("cam") or {}
    active = cam.get("active")
    if active is None and ev.get("cam_active") is not None:
        active = ev.get("cam_active")
    ctrl = ev.get("control_disabled")
    excl = ev.get("input_exclude_menu")
    hmask = ev.get("hud_flags_mask")
    qb = ev.get("quickbar_visible")
    return {
        "t_ms": float(ev.get("t_ms", ev.get("tick_ms", 0.0))),
        "tick_ms": (float(ev["tick_ms"]) if ev.get("tick_ms") is not None
                    else None),
        "kind": ev.get("kind"),
        "frame": ev.get("frame"),
        "pose": list(cam.get("pose")) if cam.get("pose") else None,
        "cam_t_ms": cam.get("t_ms"), "dur_ms": cam.get("dur_ms"),
        "cam_active": int(active) if active is not None else None,
        "cam_id": cam.get("cam_id", ev.get("cam_id", "")),
        "playing": cam.get("playing"),
        "control_disabled": ctrl,
        "control_mode": ev.get("control_mode"),
        "input_exclude_menu": excl,
        "hud_visible": ev.get("hud_visible"),
        "quickbar_visible": qb,
        "hud_flags_mask": hmask,
        "aux_vis_mask": ev.get("aux_vis_mask"),
        "menu_open": ev.get("menu_open"), "menu_id": ev.get("menu_id"),
        "view_pos_m": ev.get("view_pos_m"), "view_dir": ev.get("view_dir"),
        "player_pos_m": ev.get("player_pos_m"),
        "in_world": ev.get("in_world"),
        "player_alive": ev.get("player_alive"),
        "loading": ev.get("loading"),
        # Alias crudos de la sonda (transiciones R2)
        "ctrl": ctrl, "excl_menu": excl, "hud_mask": hmask, "qb_vis": qb,
    }


def nearest_probe(t_ms: float, probes):
    if not probes:
        return None
    return min(probes, key=lambda p: abs(float(p["t_ms"]) - float(t_ms)))


def min_delay_offset(pairs) -> float:
    """Anclaje de relojes: menor retardo observado (arrival - tick)."""
    diffs = [float(a) - float(t) for a, t in (pairs or [])]
    return min(diffs) if diffs else 0.0


def reanchor_probes(probes, offset: float):
    out = []
    for p in probes or []:
        q = dict(p)
        if q.get("tick_ms") is not None:
            q["t_ms"] = float(q["tick_ms"]) + float(offset)
        out.append(q)
    return out


def nearest_probe_for_field(t_ms: float, probes, field: str,
                            candidates=None):
    pool = [p for p in (candidates if candidates is not None else probes or [])
            if p.get(field) is not None]
    if not pool:
        return None
    return min(pool, key=lambda p: abs(float(p["t_ms"]) - float(t_ms)))


def probe_snapshot_at(t_ms: float, probes, candidates=None) -> dict:
    """Lectura compuesta: cada campo de la sonda mas cercana que SI lo lleva.

    Las lineas state no traen HUD/control/pose y las frame no siempre
    traen in_world: mezclar una sola linea cercana inventa huecos.
    """
    pool = list(candidates if candidates is not None else probes or [])
    snap: dict = {"t_ms": float(t_ms)}
    deltas: dict = {}
    for f in _SNAPSHOT_FIELDS:
        src = nearest_probe_for_field(t_ms, pool, f, candidates=pool)
        snap[f] = src.get(f) if src else None
        deltas[f] = (abs(float(src["t_ms"]) - float(t_ms)) if src else None)
    snap["field_delta_ms"] = deltas
    return snap


def latest_field_value(probes, field: str, now_ms: float,
                       max_age_ms: float = RECENT_PROBE_MS):
    """Valor mas reciente de un campo y su edad; None si no hay reciente."""
    pool = [p for p in (probes or []) if p.get(field) is not None
            and float(p["t_ms"]) <= float(now_ms) + 1.0]
    if not pool:
        return None, None
    last = max(pool, key=lambda p: float(p["t_ms"]))
    age = float(now_ms) - float(last["t_ms"])
    if age > max_age_ms:
        return None, age
    return last.get(field), age


def state_series(probes):
    """Unica serie valida para huecos/fps: kind=state, una por frame."""
    seen, out = set(), []
    for p in sorted((probes or []), key=lambda q: (
            q.get("tick_ms") if q.get("tick_ms") is not None
            else q.get("t_ms", 0.0))):
        if p.get("kind") != "state":
            continue
        key = p.get("frame")
        if key is not None and key in seen:
            continue
        if key is not None:
            seen.add(key)
        out.append(p)
    return out


def _probe_tick(p) -> float:
    return float(p["tick_ms"]) if p.get("tick_ms") is not None \
        else float(p["t_ms"])


def frame_gaps_from_state(probes, scenes=None, threshold_ms: float = 200.0):
    series = state_series(probes)
    gaps = []
    for prev, cur in zip(series, series[1:]):
        gap = _probe_tick(cur) - _probe_tick(prev)
        if gap > threshold_ms:
            scene = None
            for s in (scenes or []):
                if float(s["start_ms"]) <= float(prev["t_ms"]) \
                        <= float(s["end_ms"]):
                    scene = s["id"]
            gaps.append({"scene": scene,
                         "prev_t_ms": float(prev["t_ms"]),
                         "t_ms": float(cur["t_ms"]),
                         "prev_tick_ms": _probe_tick(prev),
                         "tick_ms": _probe_tick(cur), "gap_ms": gap,
                         "frame_prev": prev.get("frame"),
                         "frame": cur.get("frame")})
    return gaps


def fps_from_state(probes, lo_ms: float, hi_ms: float):
    ps = [p for p in state_series(probes)
          if lo_ms <= float(p["t_ms"]) <= hi_ms and p.get("frame") is not None]
    if len(ps) < 2:
        return None
    dtick = _probe_tick(ps[-1]) - _probe_tick(ps[0])
    dframe = float(ps[-1]["frame"]) - float(ps[0]["frame"])
    if dtick <= 0 or dframe < 0:
        return None
    return dframe / (dtick / 1000.0)


def probe_transitions(probes, key_events=None, scenes=None):
    """Todas las transiciones de campos clave; ajena sin Esc runner <=500ms."""
    ordered = sorted((probes or []), key=lambda p: float(p["t_ms"]))
    esc_times = sorted(float(e["t_ms"]) for e in (key_events or [])
                       if e.get("sent"))
    out, last = [], {}
    for p in ordered:
        for f in TRANSITION_FIELDS:
            v = p.get(f)
            if v is None:
                continue
            if f in last and last[f] != v:
                t = float(p["t_ms"])
                attributed = any(0.0 <= t - et <= ESC_ATTRIBUTION_MS
                                 for et in esc_times)
                scene = None
                for s in (scenes or []):
                    if float(s["start_ms"]) <= t <= float(s["end_ms"]):
                        scene = s["id"]
                out.append({"field": f, "from": last[f], "to": v,
                            "t_ms": t, "tick_ms": p.get("tick_ms"),
                            "frame": p.get("frame"), "scene": scene,
                            "origen": "runner_esc" if attributed else "ajena",
                            "ajena": not attributed})
            last[f] = v
    return out


def analyze_script_log_text(text: str) -> dict:
    """Comprobacion contra el client_script.log crudo (lineas [DSBX_F4])."""
    probes, seen = [], set()
    for line in (text or "").splitlines():
        if "[DSBX_F4]" not in line:
            continue
        ev = parse_diag_probe_line(line)
        if ev is None:
            continue
        key = (ev.get("kind"), ev.get("frame"), ev.get("tick_ms"))
        if key in seen:
            continue
        seen.add(key)
        probes.append(normalize_probe(ev))
    states = state_series(probes)
    in_world = [p for p in states if p.get("in_world")]
    series = in_world if in_world else states
    gaps = []
    for prev, cur in zip(series, series[1:]):
        g = _probe_tick(cur) - _probe_tick(prev)
        if g > 200.0:
            gaps.append({"prev_tick_ms": _probe_tick(prev),
                         "tick_ms": _probe_tick(cur), "gap_ms": g})
    menu_tr, prev_v = [], None
    for p in sorted(probes, key=lambda q: float(q.get("tick_ms") or 0)):
        v = p.get("menu_open")
        if v is None:
            continue
        if prev_v is not None and v != prev_v:
            menu_tr.append({"from": prev_v, "to": v,
                            "tick_ms": p.get("tick_ms"),
                            "menu_id": p.get("menu_id")})
        prev_v = v
    ticks = [_probe_tick(p) for p in series]
    return {"state_count": len(states), "in_world_count": len(in_world),
            "first_in_world_tick_ms": (ticks[0] if ticks else None),
            "max_gap_ms": (max([b - a for a, b in zip(ticks, ticks[1:])])
                           if len(ticks) >= 2 else None),
            "gaps_over_200": gaps, "menu_transitions": menu_tr,
            "probes": probes}


def pose_distance_m(pa, pb) -> float:
    if not pa or not pb:
        return 0.0
    return math.sqrt(sum(((float(pa[i]) - float(pb[i])) / 1000.0) ** 2
                         for i in range(3)))


def pose_angle_deg(pa, pb) -> float:
    if not pa or not pb:
        return 0.0
    dyaw = abs((float(pa[3]) - float(pb[3]) + 180000.0) % 360000.0 - 180000.0)
    return max(dyaw, abs(float(pa[4]) - float(pb[4]))) / 1000.0


HUD_REQUIRED_BITS = 391  # mascara de ocultacion con camara (contrato §5)

def _field(p, *names):
    for n in names:
        if p.get(n) is not None:
            return p.get(n)
    return None


def menu_close_cam_active_report(probes, scenes) -> dict:
    """E/F3: en los 2 s tras cerrar el menu con la camara TODAVIA activa,
    frames con camara activa y excl_menu=0, ctrl=0 o algun bit de 391 a 0,
    y el tramo mas largo seguido de esos frames."""
    out: dict = {}
    ordered = sorted((probes or []), key=lambda p: float(p["t_ms"]))
    for s in (scenes or []):
        sid = s.get("id")
        if sid not in ("E", "F3"):
            continue
        esc2 = s.get("esc2_ms")
        if esc2 is None:
            out[sid] = {"estado": "no_concluyente",
                        "reason": "sin_cierre_de_menu_registrado",
                        "esc2_ms": None, "window_ms": 2000.0,
                        "cam_active_frames": 0,
                        "frames_cam_activa_con_fallo": 0,
                        "tramo_mas_largo_ms": 0.0}
            continue
        lo, hi = float(esc2), float(esc2) + 2000.0
        rows = [p for p in ordered if lo < float(p["t_ms"]) <= hi
                and p.get("cam_active") == 1]
        bad, longest, run_start, run_last = 0, 0.0, None, None
        for p in rows:
            excl = _field(p, "input_exclude_menu", "excl_menu")
            ctrl = _field(p, "control_disabled", "ctrl")
            mask = _field(p, "hud_flags_mask", "hud_mask")
            is_bad = (excl is False or ctrl is False
                      or (mask is not None
                          and (int(mask) & HUD_REQUIRED_BITS) != HUD_REQUIRED_BITS))
            if is_bad:
                bad += 1
                if run_start is None:
                    run_start = float(p["t_ms"])
                run_last = float(p["t_ms"])
                longest = max(longest, run_last - run_start)
            else:
                run_start, run_last = None, None
        out[sid] = {
            "estado": ("hallazgo" if bad else
                       ("sin_hallazgo" if rows else "no_concluyente")),
            "reason": (None if rows else "sin_frames_camara_activa_en_ventana"),
            "esc2_ms": lo, "window_ms": 2000.0,
            "cam_active_frames": len(rows),
            "frames_cam_activa_con_fallo": bad,
            "tramo_mas_largo_ms": float(longest)}
    return out


def post_stop_report(probes, scenes):
    """Escena G (tras stop, 5 s sin teclado): estado de control y de las
    exclusiones, y si la vista sigue al jugador (< 5 m de ppos)."""
    g = next((s for s in (scenes or []) if s.get("id") == "G"), None)
    if g is None:
        return None
    lo, hi = float(g["start_ms"]), float(g["end_ms"])
    ordered = sorted((p for p in (probes or [])
                      if lo <= float(p["t_ms"]) <= hi),
                     key=lambda p: float(p["t_ms"]))
    ctrl_rows = [p for p in ordered
                 if _field(p, "control_disabled", "ctrl") is not None]
    excl_rows = [p for p in ordered
                 if _field(p, "input_exclude_menu", "excl_menu") is not None]
    view_dists = []
    for p in ordered:
        if p.get("view_pos_m") and p.get("player_pos_m"):
            view_dists.append(math.sqrt(sum(
                (float(p["view_pos_m"][i]) - float(p["player_pos_m"][i])) ** 2
                for i in range(3))))
    follows = bool(view_dists) and max(view_dists) < 5.0
    return {
        "scene": "G", "start_ms": lo, "end_ms": hi,
        "duration_ms": hi - lo,
        "control_disabled": (_field(ctrl_rows[-1], "control_disabled", "ctrl")
                             if ctrl_rows else None),
        "control_disabled_frames": len(ctrl_rows),
        "input_exclude_menu": (_field(excl_rows[-1], "input_exclude_menu",
                                      "excl_menu") if excl_rows else None),
        "input_exclude_menu_frames": len(excl_rows),
        "view_samples": len(view_dists),
        "view_max_dist_m": (max(view_dists) if view_dists else None),
        "view_follows_player": follows,
        "estado": ("sin_hallazgo" if (ctrl_rows and follows) else
                   "no_concluyente")}


# ---------------------------------------------------------------------------
# Timeline + analisis (puro, lo prueban los tests con datos sinteticos)
# ---------------------------------------------------------------------------

def build_timeline(captures, probes) -> list:
    """Una fila por foto: t_ms, escena, hash, dif. media y sonda cercana."""
    rows, prev_by_scene = [], {}
    for cap in sorted(captures, key=lambda c: float(c["t_ms"])):
        img, scene = cap["image"], cap["scene"]
        prev = prev_by_scene.get(scene)
        diff = (mean_abs_diff(prev["rgb"], img["rgb"])
                if prev is not None else None)
        probe = probe_snapshot_at(cap["t_ms"], probes) if probes else None
        mets = image_metrics(img["width"], img["height"], img["rgb"])
        rows.append({
            "t_ms": float(cap["t_ms"]), "scene": scene,
            "file": cap.get("file", ""),
            "width": img["width"], "height": img["height"],
            "hash": image_hash(img["rgb"]), "mean_diff": diff,
            "nitidez": mets["nitidez"], "luz_media": mets["luz_media"],
            "probe": probe,
            "probe_delta_ms": (min([d for d in
                                    (probe.get("field_delta_ms") or {}).values()
                                    if d is not None], default=None)
                               if probe else None),
        })
        prev_by_scene[scene] = img
    return rows


_ESC_FIELDS = ("control_disabled", "input_exclude_menu", "hud_visible",
               "quickbar_visible", "cam_active", "cam_id", "menu_open",
               "menu_id")


def _pose_moved(pa, pb) -> bool:
    return (pose_distance_m(pa, pb) > POSE_MOVE_M
            or pose_angle_deg(pa, pb) > POSE_MOVE_DEG)


def analyze(timeline, probes, scenes, focus_gaps, key_events) -> dict:
    timeline = sorted(timeline or [], key=lambda r: float(r["t_ms"]))
    probes = sorted((probes or []), key=lambda p: float(p["t_ms"]))
    scenes = list(scenes or [])
    by_scene: dict = {}
    for row in timeline:
        by_scene.setdefault(row["scene"], []).append(row)
    scene_span = {}
    for s in scenes:
        scene_span[s["id"]] = (float(s["start_ms"]), float(s["end_ms"]))

    # (a) imagen congelada mientras la pose se mueve
    frozen, a_data = [], True
    for scene, rows in by_scene.items():
        run = []
        def flush(run=run, scene=scene):
            if len(run) >= 2:
                dur = float(run[-1]["t_ms"]) - float(run[0]["t_ms"])
                pa = (run[0].get("probe") or {}).get("pose")
                pb = (run[-1].get("probe") or {}).get("pose")
                cam_dt = 0
                ca = (run[0].get("probe") or {}).get("cam_t_ms")
                cb = (run[-1].get("probe") or {}).get("cam_t_ms")
                if ca is not None and cb is not None:
                    cam_dt = abs(int(cb) - int(ca))
                if dur >= FROZEN_MIN_MS and (_pose_moved(pa, pb)
                                             or cam_dt >= 100):
                    frozen.append({
                        "scene": scene, "start_ms": float(run[0]["t_ms"]),
                        "end_ms": float(run[-1]["t_ms"]),
                        "duration_ms": dur, "photos": len(run),
                        "pose_distance_m": pose_distance_m(pa, pb),
                        "pose_angle_deg": pose_angle_deg(pa, pb),
                        "cam_t_delta_ms": cam_dt})
        for idx, row in enumerate(rows):
            d = row.get("mean_diff")
            if d is not None and d <= FROZEN_DIFF_EPS:
                if not run and idx > 0:
                    run = [rows[idx - 1]]
                run.append(row)
            else:
                flush(run); run = []
        flush(run)
    for scene in ("B", "C", "D", "E"):
        rows = by_scene.get(scene, [])
        if len(rows) < 2 or not any((r.get("probe") or {}).get("pose")
                                   for r in rows):
            a_data = False
    a_estado = ("hallazgo" if frozen else
                ("sin_hallazgo" if a_data and timeline else "no_concluyente"))

    # Inicio limpio por escena (sin menu ni camara); si no, no concluyente
    escenas_estado = {}
    for s in scenes:
        pre = [p for p in probes if float(p["t_ms"]) <= float(s["start_ms"])]
        snap = probe_snapshot_at(float(s["start_ms"]), probes,
                                 candidates=pre) if pre else {}
        if s.get("inicio_limpio") is not None:
            clean = bool(s["inicio_limpio"])
        else:
            clean = (snap.get("menu_open") is False
                     and snap.get("cam_active") == 0)
        has_reading = (snap.get("menu_open") is not None
                       or snap.get("cam_active") is not None)
        escenas_estado[s["id"]] = {
            "inicio_limpio": bool(clean),
            "inicio": snap if has_reading else None,
            "estado": "concluyente" if clean else "no_concluyente",
            "reason": (None if clean else
                       ("sin_lectura_inicio" if not has_reading
                        else "inicio_sucio_menu_o_camara"))}

    # (b) huecos SOLO de kind=state (tick_ms/frame), nunca entre fotos
    gaps = frame_gaps_from_state(probes, scenes, FRAME_GAP_MS)
    b_estado = ("hallazgo" if gaps else
                ("sin_hallazgo" if state_series(probes)
                 else "no_concluyente"))

    # Transiciones de campos clave, ajenas sin Esc del runner en 500 ms
    transitions = probe_transitions(probes, key_events, scenes)

    # (c) antes / durante / despues de Esc (toda escena con Esc)
    esc, c_estados = {}, []
    for s in scenes:
        if s.get("esc1_ms") is None and s.get("esc2_ms") is None:
            continue
        esc1, esc2 = s.get("esc1_ms"), s.get("esc2_ms")
        entry = {"esc1_ms": esc1, "esc2_ms": esc2,
                 "esc1_sent": any(e["scene"] == s["id"] and e.get("sent")
                                  and abs(float(e["t_ms"]) - float(esc1 or 0)) < 1.0
                                  for e in (key_events or [])),
                 "before": None, "during": None, "after": None,
                 "changed_and_not_returned": [], "menu_opened": None,
                 "estado": "no_concluyente", "reason": None}
        if esc1 is None or esc2 is None or not probes:
            entry["reason"] = "sin_marcas_esc_o_sin_sonda"
            esc[s["id"]] = entry; c_estados.append("no_concluyente"); continue
        before_list = [p for p in probes if float(p["t_ms"]) < esc1]
        during_list = [p for p in probes if esc1 <= float(p["t_ms"]) < esc2]
        after_list = [p for p in probes if float(p["t_ms"]) >= esc2]
        # Cada campo de la lectura que SI lo lleva (state no trae HUD/ctrl)
        entry["before"] = (probe_snapshot_at(esc1, probes, before_list)
                           if before_list else None)
        entry["during"] = (probe_snapshot_at(esc2 - 1.0, probes, during_list)
                           if during_list else None)
        entry["after"] = (probe_snapshot_at(esc2, probes, after_list)
                          if after_list else None)
        entry["menu_opened"] = (any(p.get("menu_open") for p in during_list)
                                if during_list else None)
        if escenas_estado.get(s["id"], {}).get("estado") == "no_concluyente":
            entry["reason"] = "inicio_no_limpio"
            esc[s["id"]] = entry; c_estados.append("no_concluyente"); continue
        if not (before_list and during_list and after_list):
            entry["reason"] = "faltan_lecturas_antes_durante_o_despues"
            esc[s["id"]] = entry; c_estados.append("no_concluyente"); continue
        if all(p.get("menu_open") is None for p in during_list):
            entry["reason"] = "sonda_sin_campo_menu_open"
            esc[s["id"]] = entry; c_estados.append("no_concluyente"); continue
        b, d, a = entry["before"], entry["during"], entry["after"]
        changed = []
        for f in _ESC_FIELDS:
            if d.get(f) != b.get(f) and a.get(f) != b.get(f):
                changed.append(f)
        entry["changed_and_not_returned"] = changed
        entry["control_lost_after_esc"] = bool(
            b.get("control_disabled") and not a.get("control_disabled")
            and a.get("cam_active") == 1)
        stop_between = (s.get("stop_ms") is not None
                        and esc1 <= float(s["stop_ms"]) < esc2)
        if stop_between:
            # F2: tras el stop no se compara con el antes (con camara);
            # lo medible es menu cerrado y camara parada al cerrar.
            entry["estado"] = ("sin_hallazgo" if (
                a.get("menu_open") is False and a.get("cam_active") == 0)
                else "hallazgo")
            entry["reason"] = "stop_con_menu_abierto_entre_esc"
        elif entry["esc1_sent"] and entry["menu_opened"] is False:
            entry["estado"] = "hallazgo"
            entry["reason"] = "esc_enviado_y_menu_no_se_abrio"
        elif changed or entry["control_lost_after_esc"]:
            entry["estado"] = "hallazgo"
            entry["reason"] = "cambio_tras_esc_que_no_volvio"
        else:
            entry["estado"] = "sin_hallazgo"
        esc[s["id"]] = entry; c_estados.append(entry["estado"])
    if not esc:
        c_estado = "no_concluyente"
    elif "hallazgo" in c_estados:
        c_estado = "hallazgo"
    elif "no_concluyente" in c_estados:
        c_estado = "no_concluyente"
    else:
        c_estado = "sin_hallazgo"

    # (d) fps por escena SOLO de kind=state (frame/tick_ms), nunca fotos
    fps, d_ok = {}, True
    for s in scenes:
        fps[s["id"]] = fps_from_state(probes, float(s["start_ms"]),
                                      float(s["end_ms"]))
        if fps[s["id"]] is None:
            d_ok = False
    d_estado = "sin_hallazgo" if (d_ok and fps) else "no_concluyente"
    if fps and all(v is not None for v in fps.values()):
        d_estado = "medido"

    # (f) Nitidez/luz por foto contra A; vuelta tras cerrar menu / stop
    def _mean(vals):
        vals = [v for v in vals if v is not None]
        return (sum(vals) / len(vals)) if vals else None
    a_rows = by_scene.get("A", [])
    base_nit = _mean([r.get("nitidez") for r in a_rows])
    base_luz = _mean([r.get("luz_media") for r in a_rows])
    visual: dict = {"base_A": {"nitidez": base_nit, "luz_media": base_luz},
                    "por_escena": {}, "estado": "no_concluyente"}
    if base_nit and base_luz:
        visual["estado"] = "medido"
        scene_by_id = {s["id"]: s for s in scenes}
        for sid, rows in by_scene.items():
            if sid == "A":
                continue
            nit, luz = _mean([r.get("nitidez") for r in rows]), \
                _mean([r.get("luz_media") for r in rows])
            entry_v = {"nitidez_media": nit, "luz_media": luz,
                       "ratio_nitidez": (nit / base_nit if nit is not None
                                         else None),
                       "ratio_luz": (luz / base_luz if luz is not None
                                     else None),
                       "borroso": (nit is not None
                                   and nit < base_nit / 3.0),
                       "oscuro": (luz is not None
                                  and luz < base_luz / 2.0),
                       "vuelta_a_A": None}
            s = scene_by_id.get(sid, {})
            events = []
            if s.get("esc2_ms") is not None:
                events.append(("cierre_menu", float(s["esc2_ms"])))
            if s.get("stop_ms") is not None:
                events.append(("stop_camara", float(s["stop_ms"])))
            recs = []
            for label, et in events:
                hit = next((r for r in rows if float(r["t_ms"]) >= et
                            and r.get("nitidez") is not None
                            and r.get("luz_media") is not None
                            and r["nitidez"] >= 0.9 * base_nit
                            and r["luz_media"] >= 0.9 * base_luz), None)
                recs.append({"evento": label, "t_ms": et,
                             "vuelve": hit is not None,
                             "tiempo_ms": (float(hit["t_ms"]) - et
                                           if hit else None)})
            if recs:
                entry_v["vuelta_a_A"] = recs
            visual["por_escena"][sid] = entry_v

    # (e) fotos/s conseguidas y huecos por perdida de foco
    cap_fps = {}
    for s in scenes:
        lo, hi = float(s["start_ms"]), float(s["end_ms"])
        n = len(by_scene.get(s["id"], []))
        cap_fps[s["id"]] = (n / ((hi - lo) / 1000.0)) if hi > lo else None
    foto_gaps = [g for g in (focus_gaps or []) if g.get("kind") == "foto"]
    e_estado = ("no_concluyente" if not timeline else
                ("con_huecos" if foto_gaps else "sin_hallazgo"))

    return {
        "schema": "dsbx-f4-diag-visual/1", "generated_utc": _utc_iso(),
        "conclusiones": {
            "a_imagen_congelada_con_pose_en_movimiento": a_estado,
            "b_huecos_entre_frames": b_estado,
            "c_esc_restauracion": c_estado,
            "d_fps": d_estado, "e_captura": e_estado},
        "frozen_stretches": frozen, "frame_gaps": gaps, "esc": esc,
        "cierre_menu_cam_activa": menu_close_cam_active_report(probes, scenes),
        "post_stop_g": post_stop_report(probes, scenes),
        "transiciones": transitions, "escenas_estado": escenas_estado,
        "visual_vs_a": visual,
        "fps_por_escena": fps,
        "captura": {"objetivo_fotos_por_segundo": TARGET_CAPTURE_FPS,
                    "fotos_por_segundo_por_escena": cap_fps,
                    "total_fotos": len(timeline),
                    "huecos_foco": list(focus_gaps or []),
                    "huecos_foco_fotos": len(foto_gaps),
                    "teclas": list(key_events or [])},
        "escenas": scenes,
    }


def render_markdown(inf: dict) -> str:
    c = inf["conclusiones"]
    def estado_txt(e):
        return "no concluyente" if e == "no_concluyente" else e
    lines = ["# Diagnostico visual F4 (camara del cliente)", "",
             "Generado: %s" % inf["generated_utc"], "",
             "## Conclusiones", "",
             "- (a) Imagen congelada con pose en movimiento: **%s**"
             % estado_txt(c["a_imagen_congelada_con_pose_en_movimiento"]),
             "- (b) Huecos entre frames > 200 ms: **%s**"
             % estado_txt(c["b_huecos_entre_frames"]),
             "- (c) Restauracion tras Esc: **%s**"
             % estado_txt(c["c_esc_restauracion"]),
             "- (d) FPS por escena: **%s**" % estado_txt(c["d_fps"]),
             "- (e) Captura (fotos/s y foco): **%s**"
             % estado_txt(c["e_captura"]), "",
             "## (a) Tramos congelados", ""]
    if inf["frozen_stretches"]:
        for f in inf["frozen_stretches"]:
            lines.append("- escena %s: %.0f-%.0f ms (%.0f ms, %d fotos, "
                         "pose %.3f m / %.2f deg, cam_t %d ms)"
                         % (f["scene"], f["start_ms"], f["end_ms"],
                            f["duration_ms"], f["photos"],
                            f["pose_distance_m"], f["pose_angle_deg"],
                            f["cam_t_delta_ms"]))
    else:
        lines.append("- ninguno registrado con los datos disponibles")
    lines += ["", "## (b) Huecos > 200 ms", ""]
    if inf["frame_gaps"]:
        for g in inf["frame_gaps"]:
            lines.append("- escena %s: %.0f -> %.0f ms (hueco %.0f ms)"
                         % (g["scene"], g["prev_t_ms"], g["t_ms"], g["gap_ms"]))
    else:
        lines.append("- ninguno registrado con los datos disponibles")
    lines += ["", "## Transiciones (ajena = sin Esc del runner en 500 ms)", ""]
    for tr in inf.get("transiciones", []):
        lines.append("- %s %s->%s t=%.0f escena=%s origen=%s"
                     % (tr["field"], tr["from"], tr["to"], tr["t_ms"],
                        tr.get("scene"), tr["origen"]))
    if not inf.get("transiciones"):
        lines.append("- ninguna registrada con los datos disponibles")
    lines += ["", "## Nitidez/luz contra A (borroso <1/3, oscuro <1/2)", ""]
    vis = inf.get("visual_vs_a") or {}
    lines.append("- base A: nitidez=%s luz=%s estado=%s"
                 % (vis.get("base_A", {}).get("nitidez"),
                    vis.get("base_A", {}).get("luz_media"),
                    estado_txt(vis.get("estado", "no_concluyente"))))
    for sid, v in sorted((vis.get("por_escena") or {}).items()):
        lines.append("- %s: ratio_nitidez=%s ratio_luz=%s borroso=%s "
                     "oscuro=%s vuelta=%s"
                     % (sid, v.get("ratio_nitidez"), v.get("ratio_luz"),
                        v.get("borroso"), v.get("oscuro"),
                        v.get("vuelta_a_A")))
    lines += ["", "## Inicio de escena", ""]
    for sid, v in sorted((inf.get("escenas_estado") or {}).items()):
        lines.append("- %s: inicio_limpio=%s estado=%s motivo=%s"
                     % (sid, v.get("inicio_limpio"),
                        estado_txt(v.get("estado")), v.get("reason")))
    lines += ["", "## (c) Esc", ""]
    for sid, e in sorted(inf["esc"].items()):
        lines.append("- escena %s: estado=%s motivo=%s menu_abierto=%s "
                     "no_volvio=%s control_perdido_tras_esc=%s"
                     % (sid, estado_txt(e["estado"]), e.get("reason"),
                        e.get("menu_opened"),
                        ",".join(e["changed_and_not_returned"]) or "-",
                        e.get("control_lost_after_esc")))
        for phase in ("before", "during", "after"):
            p = e.get(phase)
            lines.append("  - %s: %s" % (phase, json.dumps(
                p, ensure_ascii=False, sort_keys=True) if p else "sin lectura"))
    lines += ["", "## Cierre de menu con camara activa (E/F3, 2 s)", ""]
    cmc = inf.get("cierre_menu_cam_activa") or {}
    if cmc:
        for sid, v in sorted(cmc.items()):
            lines.append("- %s: estado=%s frames_cam_activa=%s "
                         "frames_con_fallo=%s tramo_mas_largo_ms=%s"
                         % (sid, estado_txt(v.get("estado")),
                            v.get("cam_active_frames"),
                            v.get("frames_cam_activa_con_fallo"),
                            v.get("tramo_mas_largo_ms")))
    else:
        lines.append("- sin escenas E/F3 registradas")
    g = inf.get("post_stop_g")
    lines += ["", "## Escena G (tras stop, sin teclado)", ""]
    if g:
        lines.append("- G: estado=%s control_disabled=%s excl_menu=%s "
                     "vista_sigue_al_jugador=%s view_max_dist_m=%s"
                     % (estado_txt(g.get("estado")),
                        g.get("control_disabled"),
                        g.get("input_exclude_menu"),
                        g.get("view_follows_player"),
                        g.get("view_max_dist_m")))
    else:
        lines.append("- sin escena G registrada")
    lines += ["", "## (d) FPS por escena", ""]
    for sid, v in sorted(inf["fps_por_escena"].items()):
        lines.append("- %s: %s" % (sid, ("%.1f" % v) if v is not None
                                   else "no concluyente"))
    lines += ["", "## (e) Captura", "",
              "- fotos totales: %d (objetivo %.0f/s)"
              % (inf["captura"]["total_fotos"], TARGET_CAPTURE_FPS),
              "- huecos por foco en fotos: %d"
              % inf["captura"]["huecos_foco_fotos"]]
    for sid, v in sorted(
            inf["captura"]["fotos_por_segundo_por_escena"].items()):
        lines.append("- %s: %s fotos/s" % (sid, ("%.2f" % v)
                                           if v is not None else "-"))
    for g in inf["captura"]["huecos_foco"]:
        lines.append("- hueco %s escena %s t=%.0f: %s"
                     % (g.get("kind"), g.get("scene"), g.get("t_ms", 0),
                        g.get("reason")))
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Escritura comun de artefactos
# ---------------------------------------------------------------------------

def write_artifacts(out_dir, timeline, probes, scenes, guard, captures,
                    mode: str, client_pid: int) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_jsonl(out_dir / "timeline.jsonl", timeline)
    inf = analyze(timeline, probes, scenes, guard.gaps, guard.key_events)
    inf["mode"] = mode
    inf["client_pid"] = int(client_pid)
    inf["focus_attempts"] = guard.focus_attempts
    write_json(out_dir / "informe.json", inf)
    (out_dir / "informe.md").write_bytes(
        render_markdown(inf).encode("utf-8"))
    by_scene_img: dict = {}
    for cap in captures:
        by_scene_img.setdefault(cap["scene"], []).append(cap["image"])
    for scene, imgs in by_scene_img.items():
        sheet = make_contact_sheet(imgs)
        if sheet:
            (out_dir / ("contacto_%s.png" % scene)).write_bytes(
                encode_png(sheet["width"], sheet["height"], sheet["rgb"]))
    write_json(out_dir / "diag_manifest.json", {
        "schema": "dsbx-f4-diag-visual-run/1", "mode": mode,
        "generated_utc": _utc_iso(), "client_pid": int(client_pid),
        "photos": len(timeline), "focus_attempts": guard.focus_attempts})
    return inf


# ---------------------------------------------------------------------------
# Modo seco: escenas sinteticas reutilizando la pose de f4_partida
# ---------------------------------------------------------------------------

# id, dur_ms, cam, esc1_rel, esc2_rel, stop_rel
_SCENE_PLAN = (("A", 10000, None, None, None, None),
               ("A2", 8000, None, 0, 3000, None),
               ("B", 6000, "cam-02", None, None, None),
               ("C", 10000, "cam-01", None, None, None),
               ("D", 14500, "cam-02", 1500, 4500, None),
               ("E", 14500, "cam-01", 1500, 4500, None),
               ("F1", 8000, None, None, None, 100),
               ("F2", 14000, "cam-01", 1500, 6000, 2000),
               ("F3", 17500, "cam-01", 1500, 4500, 9500),
               ("G", 5000, None, None, None, None))


def _dry_probes_and_scenes():
    doc = F4.load_base_doc()
    keys = {}
    for cam_id in ("cam-01", "cam-02"):
        args = F4.wire_args(doc, cam_id)
        cols = [args[n] for n in F4._PLAY_ARRAYS]
        keys[cam_id] = [tuple(c[i] for c in cols) for i in range(len(cols[0]))]
    scenes, probes = [], []
    frame, t = 0, 0.0
    for sid, dur, cam_id, e1, e2, stop_rel in _SCENE_PLAN:
        start, end = t, t + dur
        scene = {"id": sid, "start_ms": float(start), "end_ms": float(end),
                 "inicio_limpio": True, "cam_id": cam_id,
                 "esc1_ms": float(start + e1) if e1 is not None else None,
                 "esc2_ms": float(start + e2) if e2 is not None else None,
                 "stop_ms": float(start + stop_rel)
                 if stop_rel is not None else None}
        scenes.append(scene)
        tt = float(start)
        while tt <= end:
            frame += 1
            rel = tt - start
            in_menu = (e1 is not None and e1 <= rel
                       and (e2 is None or rel < e2))
            cam_on = bool(cam_id) and rel > 0 and \
                (stop_rel is None or rel < stop_rel)
            _player = [12968.0, 6.0, 8100.0]
            _pose = None
            if cam_on:
                _ct0 = int(min(rel, 6000)) if cam_id == "cam-02" else 0
                _pose = F4._fake_pose_wire(keys[cam_id],
                                           F4.FAKE_SURFACE_Y[cam_id], _ct0)
            _view = ([float(v) / 1000.0 for v in _pose[:3]] if _pose
                     else [_player[0], _player[1] + 1.7, _player[2]])
            # state: una por frame, solo tick/frame/in_world/menu/vista
            probes.append({
                "t_ms": tt, "tick_ms": tt, "kind": "state", "frame": frame,
                "pose": None, "cam_t_ms": None, "dur_ms": None,
                "cam_active": None, "cam_id": None, "playing": None,
                "control_disabled": None, "control_mode": None,
                "input_exclude_menu": None, "hud_visible": None,
                "quickbar_visible": None, "hud_flags_mask": None,
                "aux_vis_mask": None, "menu_open": bool(in_menu),
                "menu_id": 9 if in_menu else -1, "in_world": True,
                "view_pos_m": _view, "view_dir": [0.0, 0.0, 1.0],
                "player_pos_m": list(_player),
                "ctrl": None, "excl_menu": None, "hud_mask": None,
                "qb_vis": None})
            if cam_on:
                ct = int(min(rel, 6000)) if cam_id == "cam-02" else 0
                pose = _pose
                probes.append({
                    "t_ms": tt, "tick_ms": tt, "kind": "frame",
                    "frame": frame, "pose": pose,
                    "cam_t_ms": ct, "dur_ms": 6000 if cam_id == "cam-02" else 0,
                    "cam_active": 1, "cam_id": cam_id,
                    "playing": 1 if (cam_id == "cam-02" and ct < 6000) else 0,
                    "control_disabled": True, "control_mode": 0,
                    "input_exclude_menu": True, "hud_visible": False,
                    "quickbar_visible": False, "hud_flags_mask": 391,
                    "aux_vis_mask": 0, "menu_open": bool(in_menu),
                    "menu_id": 9 if in_menu else -1, "in_world": None,
                    "ctrl": True, "excl_menu": True, "hud_mask": 391,
                    "qb_vis": False})
            else:
                probes.append({
                    "t_ms": tt, "tick_ms": tt, "kind": "hud", "frame": frame,
                    "pose": None, "cam_t_ms": None, "dur_ms": None,
                    "cam_active": 0, "cam_id": "", "playing": None,
                    "control_disabled": False, "control_mode": -1,
                    "input_exclude_menu": False,
                    "hud_visible": not in_menu,
                    "quickbar_visible": not in_menu,
                    "hud_flags_mask": 32 if in_menu else 0,
                    "aux_vis_mask": 127, "menu_open": bool(in_menu),
                    "menu_id": 9 if in_menu else -1, "in_world": None,
                    "ctrl": False, "excl_menu": False,
                    "hud_mask": 32 if in_menu else 0,
                    "qb_vis": not in_menu})
            tt += 50.0
        t = end
    return scenes, probes


def run_dry(out_dir) -> dict:
    out_dir = Path(out_dir)
    scenes, probes = _dry_probes_and_scenes()
    client_pid = 4242
    decoy = {"hwnd": 200, "pid": 9999, "title": "DayZ - Explorador",
             "visible": True}
    mine = {"hwnd": 100, "pid": client_pid, "title": "DayZDiag",
            "visible": True}
    state = {"now": 0.0}
    guard = CaptureGuard(
        client_pid, lambda: [decoy, mine], lambda: 100,
        lambda win: synthetic_image(state["now"] / 200.0),
        lambda key: None, focus_fn=lambda win: None)
    captures = []
    for scene in scenes:
        guard.focus_once_per_scene(scene["id"], scene["start_ms"])
        tt = float(scene["start_ms"])
        while tt <= float(scene["end_ms"]):
            state["now"] = tt
            if scene["esc1_ms"] is not None and abs(tt - scene["esc1_ms"]) < 1:
                guard.send_esc_if(scene["id"], tt, False, True)
            if scene["esc2_ms"] is not None and abs(tt - scene["esc2_ms"]) < 1:
                guard.send_esc_if(scene["id"], tt, True, False)
            img = guard.capture(scene["id"], tt)
            if img is not None:
                fname = "fotos/%s/%013d.png" % (scene["id"], int(tt))
                path = out_dir / fname
                path.parent.mkdir(parents=True, exist_ok=True)
                w, h, rgb = downscale_rgb(img["width"], img["height"],
                                          img["rgb"])
                path.write_bytes(encode_png(w, h, rgb))
                captures.append({"t_ms": tt, "scene": scene["id"],
                                 "image": {"width": w, "height": h,
                                           "rgb": rgb}, "file": fname})
            tt += CAPTURE_INTERVAL_MS
    timeline = build_timeline(captures, probes)
    inf = write_artifacts(out_dir, timeline, probes, scenes, guard,
                          captures, "dry", client_pid)
    print(json.dumps({"mode": "dry", "photos": len(timeline),
                      "conclusiones": inf["conclusiones"]},
                     ensure_ascii=False, sort_keys=True))
    return inf


# ---------------------------------------------------------------------------
# Modo real (Windows): captura del area cliente por PID con ctypes
# ---------------------------------------------------------------------------

class WinWindows:
    def __init__(self):
        import ctypes
        self.ctypes = ctypes
        self.user32 = ctypes.WinDLL("user32")
        self.gdi32 = ctypes.WinDLL("gdi32")
        self.kernel32 = ctypes.WinDLL("kernel32")
        vp, i = ctypes.c_void_p, ctypes.c_int
        for fn, res, args in (
                (self.user32.GetDC, vp, [vp]),
                (self.user32.ReleaseDC, i, [vp, vp]),
                (self.user32.GetForegroundWindow, vp, []),
                (self.gdi32.CreateCompatibleDC, vp, [vp]),
                (self.gdi32.CreateCompatibleBitmap, vp, [vp, i, i]),
                (self.gdi32.SelectObject, vp, [vp, vp]),
                (self.gdi32.DeleteObject, i, [vp]),
                (self.gdi32.DeleteDC, i, [vp]),
                (self.gdi32.SetStretchBltMode, i, [vp, i]),
                (self.gdi32.StretchBlt, i,
                 [vp, i, i, i, i, vp, i, i, i, i, ctypes.c_ulong]),
                (self.gdi32.GetDIBits, i,
                 [vp, vp, ctypes.c_uint, ctypes.c_uint, vp, vp,
                  ctypes.c_uint])):
            fn.restype, fn.argtypes = res, args
        # Coordenadas fisicas: con escalado de Windows, sin esto la captura sale recortada.
        try:
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        except OSError:
            pass

    def list_windows(self):
        ctypes = self.ctypes
        out = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def cb(hwnd, _lparam):
            pid = ctypes.c_ulong(0)
            self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            n = self.user32.GetWindowTextLengthW(hwnd)
            buf = ctypes.create_unicode_buffer(n + 1)
            self.user32.GetWindowTextW(hwnd, buf, n + 1)
            out.append({"hwnd": int(hwnd), "pid": int(pid.value),
                        "title": buf.value,
                        "visible": bool(self.user32.IsWindowVisible(hwnd))})
            return True
        self.user32.EnumWindows(WNDENUMPROC(cb), 0)
        return out

    def foreground_hwnd(self):
        return int(self.user32.GetForegroundWindow() or 0)

    def focus(self, win):
        # Windows niega SetForegroundWindow a un proceso de fondo: se adjunta a la cola del que tiene el foco.
        hwnd = self.ctypes.c_void_p(win["hwnd"])
        fg = self.user32.GetForegroundWindow()
        me = self.kernel32.GetCurrentThreadId()
        other = (self.user32.GetWindowThreadProcessId(
            self.ctypes.c_void_p(fg), None) if fg else 0)
        attached = bool(other and other != me and
                        self.user32.AttachThreadInput(me, other, True))
        self.user32.BringWindowToTop(hwnd)
        self.user32.SetForegroundWindow(hwnd)
        if attached:
            self.user32.AttachThreadInput(me, other, False)

    def send_esc(self):
        VK_ESCAPE = 0x1B
        # Con scan code y pulsacion de 60 ms: el juego lee el teclado por frame.
        self.user32.keybd_event(VK_ESCAPE, 0x01, 0, 0)
        time.sleep(0.06)
        self.user32.keybd_event(VK_ESCAPE, 0x01, 0x0002, 0)

    def capture_client(self, win):
        ctypes = self.ctypes
        hwnd = ctypes.c_void_p(win["hwnd"])
        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]
        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
        rect = RECT()
        if not self.user32.GetClientRect(hwnd, ctypes.byref(rect)):
            return None
        pt = POINT(0, 0)
        self.user32.ClientToScreen(hwnd, ctypes.byref(pt))
        w, h = rect.right - rect.left, rect.bottom - rect.top
        if w <= 0 or h <= 0:
            return None
        src_w, src_h = w, h
        if w > 480:  # reduce GDI: en Python puro no se llega a 5 fotos/s
            w, h = 480, max(1, round(src_h * 480 / src_w))
        screen = self.user32.GetDC(0)
        mem = self.gdi32.CreateCompatibleDC(screen)
        bmp = self.gdi32.CreateCompatibleBitmap(screen, w, h)
        old = self.gdi32.SelectObject(mem, bmp)
        try:
            self.gdi32.SetStretchBltMode(mem, 4)  # HALFTONE
            self.gdi32.StretchBlt(mem, 0, 0, w, h, screen, pt.x, pt.y,
                                  src_w, src_h, 0x00CC0020)
            class BMI(ctypes.Structure):
                _fields_ = [("biSize", ctypes.c_ulong),
                            ("biWidth", ctypes.c_long),
                            ("biHeight", ctypes.c_long),
                            ("biPlanes", ctypes.c_ushort),
                            ("biBitCount", ctypes.c_ushort),
                            ("biCompression", ctypes.c_ulong),
                            ("biSizeImage", ctypes.c_ulong),
                            ("biXPelsPerMeter", ctypes.c_long),
                            ("biYPelsPerMeter", ctypes.c_long),
                            ("biClrUsed", ctypes.c_ulong),
                            ("biClrImportant", ctypes.c_ulong)]
            bmi = BMI()
            bmi.biSize, bmi.biWidth, bmi.biHeight = ctypes.sizeof(BMI), w, -h
            bmi.biPlanes, bmi.biBitCount = 1, 32
            buf = (ctypes.c_ubyte * (w * h * 4))()
            self.gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bmi), 0)
            bgra = bytes(buf)
        finally:
            self.gdi32.SelectObject(mem, old)
            self.gdi32.DeleteObject(bmp)
            self.gdi32.DeleteDC(mem)
            self.user32.ReleaseDC(0, screen)
        rgb = bytearray(w * h * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
        return {"width": w, "height": h, "rgb": bytes(rgb)}


def _enrich_menu(peer, probes):
    """Une menu_open/menu_id del script log (parse_diag) por frame."""
    menu_by_frame = {}
    try:
        paths = sorted(Path(peer.client_profile).glob("script_*.log"))
    except OSError:
        paths = []
    for path in paths:
        try:
            text = path.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            continue
        for line in text.splitlines():
            if "[DSBX_F4]" not in line:
                continue
            ev = parse_diag_probe_line(line)
            if ev and ev.get("frame") is not None:
                menu_by_frame[ev["frame"]] = (ev.get("menu_open"),
                                              ev.get("menu_id"))
    for p in probes:
        if p.get("frame") in menu_by_frame:
            p["menu_open"], p["menu_id"] = menu_by_frame[p["frame"]]
    return probes


def run_real(args) -> dict:
    out_dir, work = Path(args.out), Path(args.work_root)
    work.mkdir(parents=True, exist_ok=True)
    doc = F4.load_base_doc()
    ctl = Path(args.server_ctl)
    state = {"server": {"pid": 0, "start_time": ""},
             "client": {"pid": 0, "start_time": ""}}

    def _write_pids():
        (work / "diag_pids_final.json").write_text(
            json.dumps(state, ensure_ascii=False) + "\n",
            encoding="utf-8", newline="\n")

    def _ctl(action):
        found = F4._server_ctl([
            ctl, "-Action", action, "-ServerExe", args.server_exe,
            "-ServerArgs", args.server_args, "-WorkingDir", args.working_dir,
            "-ProfileDir", args.server_profile,
            "-ServerPid", str(state["server"]["pid"]),
            "-ServerStart", state["server"]["start_time"],
            "-ClientExe", args.client_exe, "-ClientArgs", args.client_args,
            "-ClientWorkingDir", args.working_dir,
            "-ClientPid", str(state["client"]["pid"]),
            "-ClientStart", state["client"]["start_time"],
            "-ClientProfileDir", args.client_profile,
            "-ClientMods", args.mod_client, "-Port", str(args.port)])
        if action == "start" and found:
            state["server"] = {"pid": int(found[0].get("pid") or 0),
                               "start_time": str(found[0].get("start_time") or "")}
            if len(found) > 1:
                state["client"] = {"pid": int(found[1].get("pid") or 0),
                                   "start_time": str(found[1].get("start_time") or "")}
        _write_pids()
        return found

    peer = F4.RealPeer(work_dir=work / "backend",
                       server_profile=args.server_profile,
                       client_profile=args.client_profile, doc=doc)
    peer.start()
    win, guard, captures, scenes = None, None, [], []
    try:
        _ctl("start")
        client_pid = int(state["client"]["pid"])
        if not client_pid:
            raise RuntimeError("ctl no devolvio PID de cliente")
        win = WinWindows()
        guard = CaptureGuard(client_pid, win.list_windows,
                             win.foreground_hwnd, win.capture_client,
                             lambda key: (Path(args.client_profile)
                                          / "dsbx_f4_menu.txt").write_text(
                                 "toggle\n", encoding="ascii"),
                             focus_fn=win.focus)
        wait = peer.wait_in_world(180.0)
        write_json(out_dir / "in_world_wait.json", wait)
        if not wait.get("ready"):
            probes = [normalize_probe(e) for e in peer.probe_events()]
            empty = CaptureGuard(client_pid, lambda: [], lambda: 0,
                                 lambda w: None, lambda k: None)
            return write_artifacts(out_dir, [], probes, [], empty, [],
                                   "real", client_pid)

        def _probes_now():
            return _enrich_menu(peer, [normalize_probe(e)
                                       for e in peer.probe_events()])

        def _do_esc(sid, want_open):
            # Menu por fichero: no hace falta foco (las fotos si lo exigen).
            now = float(peer.now_ms())
            menu, _age = latest_field_value(_probes_now(), "menu_open", now)
            sent = guard.send_menu_if(sid, now, menu, want_open)
            if not sent:
                return False
            # Espera a ver el cambio de menu_open (tope 3 s) y anota si no.
            deadline = time.monotonic() + 3.0
            seen = False
            while time.monotonic() < deadline:
                m2, _a = latest_field_value(_probes_now(), "menu_open",
                                            float(peer.now_ms()))
                if m2 is not None and bool(m2) == bool(want_open):
                    seen = True
                    break
                time.sleep(0.05)
            if guard.key_events:
                guard.key_events[-1].update({
                    "menu_change_seen": bool(seen),
                    "menu_wait_ms": float(peer.now_ms()) - now,
                    "menu_timeout": not seen})
            return True

        def _ensure_clean(sid):
            # Inicio limpio: sin menu ni camara; si no se consigue, la
            # escena queda no concluyente en el analisis.
            now = float(peer.now_ms())
            ps = _probes_now()
            cam, _a = latest_field_value(ps, "cam_active", now)
            if cam == 1:
                peer.stop(); time.sleep(0.6)
            menu, _a = latest_field_value(_probes_now(), "menu_open",
                                          float(peer.now_ms()))
            if menu:
                _do_esc(sid, False); time.sleep(0.6)
            ps2 = _probes_now(); now2 = float(peer.now_ms())
            cam2, _a = latest_field_value(ps2, "cam_active", now2)
            menu2, _a = latest_field_value(ps2, "menu_open", now2)
            return cam2 == 0 and menu2 is False

        def run_scene(sid, seconds, actions=()):
            # actions: (offset_ms, tipo, arg) tipo play/stop/esc_open/esc_close
            clean_start = _ensure_clean(sid)
            start = float(peer.now_ms())
            scene = {"id": sid, "start_ms": start, "end_ms": start,
                     "inicio_limpio": bool(clean_start),
                     "cam_id": None, "esc1_ms": None, "esc2_ms": None,
                     "stop_ms": None}
            scenes.append(scene)
            guard.focus_once_per_scene(sid, start)
            pending = list(actions)
            deadline = time.monotonic() + seconds
            next_cap = 0.0
            while time.monotonic() < deadline:
                now = float(peer.now_ms())
                for act in list(pending):
                    if now - start >= act[0]:
                        pending.remove(act)
                        kind = act[1]
                        if kind == "play":
                            peer.play(act[2]); scene["cam_id"] = act[2]
                        elif kind == "stop":
                            scene["stop_ms"] = now; peer.stop()
                        elif kind == "esc_open":
                            scene["esc1_ms"] = now; _do_esc(sid, True)
                        elif kind == "esc_close":
                            scene["esc2_ms"] = now; _do_esc(sid, False)
                if time.monotonic() >= next_cap:
                    img = guard.capture(sid, now)
                    if img is not None:
                        fname = "fotos/%s/%013d.png" % (sid, int(now))
                        p = out_dir / fname
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_bytes(encode_png(img["width"], img["height"],
                                                 img["rgb"]))
                        captures.append({"t_ms": now, "scene": sid,
                                         "image": img, "file": fname})
                    next_cap = time.monotonic() + CAPTURE_INTERVAL_MS / 1000.0
                time.sleep(0.02)
            scene["end_ms"] = float(peer.now_ms())
            return scene

        run_scene("A", 10.0)
        run_scene("A2", 8.0, [(100.0, "esc_open", None),
                              (3100.0, "esc_close", None)])
        run_scene("B", 16.0, [(0.0, "play", "cam-02")])
        run_scene("C", 10.0, [(0.0, "play", "cam-01")])
        run_scene("D", 14.5, [(0.0, "play", "cam-02"),
                              (1500.0, "esc_open", None),
                              (4500.0, "esc_close", None)])
        run_scene("E", 14.5, [(0.0, "play", "cam-01"),
                              (1500.0, "esc_open", None),
                              (4500.0, "esc_close", None)])
        run_scene("F1", 8.0, [(100.0, "stop", None)])
        run_scene("F2", 14.0, [(0.0, "play", "cam-01"),
                               (1500.0, "esc_open", None),
                               (2000.0, "stop", None),
                               (6000.0, "esc_close", None)])
        run_scene("F3", 17.5, [(0.0, "play", "cam-01"),
                               (1500.0, "esc_open", None),
                               (4500.0, "esc_close", None),
                               (9500.0, "stop", None)])
        # G: 5 s tras stop, sin teclado; la sonda dice control/exclusiones
        # y si la vista sigue al jugador.
        run_scene("G", 5.0)
        probes = _probes_now()
        # Reanclaje por menor retardo observado (no la mediana de F4)
        raw = getattr(peer, "_raw_events", [])
        pairs = [(ev.get("_arrival_ms"), ev.get("tick_ms")) for ev in raw
                 if ev.get("_arrival_ms") is not None
                 and ev.get("tick_ms") is not None]
        if pairs:
            probes = reanchor_probes(probes, min_delay_offset(pairs))
        timeline = build_timeline(captures, probes)
        inf = write_artifacts(out_dir, timeline, probes, scenes, guard,
                              captures, "real", int(state["client"]["pid"]))
        print(json.dumps({"mode": "real", "photos": len(timeline),
                          "conclusiones": inf["conclusiones"]},
                         ensure_ascii=False, sort_keys=True))
        return inf
    finally:
        peer.close()
        try:
            _ctl("stop")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser():
    p = argparse.ArgumentParser(description="Diagnostico visual F4.")
    p.add_argument("--dry", action="store_true", help="sintetico, sin DayZ")
    p.add_argument("--real", action="store_true", help="DayZDiag real")
    p.add_argument("--out", required=True, help="carpeta de salida (nueva)")
    p.add_argument("--work-root", default="")
    p.add_argument("--server-ctl",
                   default=str(QA_DIR / "live" / "f2p_server_ctl.ps1"))
    p.add_argument("--server-exe", default="")
    p.add_argument("--server-args", default="")
    p.add_argument("--client-exe", default="")
    p.add_argument("--client-args", default="")
    p.add_argument("--working-dir", default="")
    p.add_argument("--server-profile", default="")
    p.add_argument("--client-profile", default="")
    p.add_argument("--core-pbo", default="")
    p.add_argument("--qa-pbo", default="")
    p.add_argument("--mod-server", default="")
    p.add_argument("--mod-client", default="")
    p.add_argument("--port", type=int, default=2302)
    p.add_argument("--dayz-version", default="")
    p.add_argument("--git-head", default="")
    p.add_argument("--git-dirty", action="store_true")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.dry == args.real:
        print("elige exactamente uno: --dry o --real", file=sys.stderr)
        return 2
    if args.dry:
        run_dry(Path(args.out))
    else:
        if not args.work_root:
            args.work_root = str(Path(args.out).parent / "f4-diag-work")
        run_real(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
