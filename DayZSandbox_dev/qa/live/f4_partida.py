#!/usr/bin/env python3
"""Runner de la partida F4 §7 (camara del cliente, brief 2026-11-28 §7).

Ejecuta, contra un servidor y un cliente DayZDiag reales (modo `--real`,
lanzados por `run_f4_partida.ps1` con `f2p_server_ctl.ps1` por WMI), o
contra un peer falso en proceso (modo `--dry`, sin DayZ), los escenarios
del contrato congelado `qa/F4_EVIDENCIA.md`: play de cam-02 muestreado
por frame, play de cam-01 + read, stop con retorno de control, y los
negativos busy y bad_args. Deja en disco la evidencia de ese contrato y
al final `f4_eval.evaluate(run_dir)` -> `verdict.json`.

Diseno (calca `qa/live/f3_partida.py`):

- El escenario es unico y habla con un `Peer` abstracto. Toda la
  evidencia sale de respuestas del peer: en real, resultados del bridge
  capturados en el tap (`qa/live/f2p_tap.py`) tras pedir
  `/api/camera/*` con la credencial humana (D3: play/stop solo la
  persona), mas las lineas `[DSBX_F4]` de la sonda QA de cliente
  (`qa/probe/DayZSandbox_QA_F4`) en el script log del perfil del
  cliente; en seco, del motor falso de este fichero. El runner nunca
  escribe un valor esperado en un `read`: los args de cable que anota
  son los que el backend construye desde la fixture (los mismos que
  juzga el oraculo), y las poses salen del peer.
- El negativo bad_args no pasa por la API HTTP (lee camaras validadas
  del almacen): se encola directo con
  `bridge.enqueue_order("camera.play", bad_args, role="client")`
  (`qa/F4_EVIDENCIA.md` §7.2).
- Las muestras por frame no las emite el producto (`F4_EVIDENCIA.md`
  §0): las emite la sonda por frame en el cliente. Su `tick_ms`
  (GetTickTime del cliente) se ancla al reloj monotonico del arnes por
  la hora de llegada de cada linea al runner (mediana de
  llegada - tick sobre las lineas ya vistas).
- En real el backend corre EN PROCESO (hilos `Backend` + `Bridge` del
  producto tras el tap, como en f3) y servidor+cliente se arrancan y
  paran con `f2p_server_ctl.ps1` (WMI, WM_CLOSE con PID y hora de
  arranque; nunca se mata un proceso).

Solo biblioteca estandar en los imports estaticos (gate
`qa/tests/test_stdlib_only.py`); los modulos del producto y de `qa` se
cargan por ruta con `importlib`, como `_load_tap_module` de
`qa/live/f2p_partida.py`.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import http.client
import importlib
import importlib.util
import io
import json
import math
import re
import secrets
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


def _load_file_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _app_module(name: str):
    return importlib.import_module(name)


_F4_EVAL = None


def f4_eval():
    global _F4_EVAL
    if _F4_EVAL is None:
        _F4_EVAL = _load_file_module("f4_eval_runner", QA_DIR / "f4_eval.py")
    return _F4_EVAL


# ---------------------------------------------------------------------------
# Constantes normativas (procedencia en qa/F4_EVIDENCIA.md)
# ---------------------------------------------------------------------------

DOC_ID = "d-7c19e2a4"  # fixtures/escena-basica-cine.json:3
STEP_MS = 100           # paso virtual del peer falso por frame (10 Hz)
GLOBAL_BUDGET_S = 50 * 60

# Terreno falso del peer seco (el real lo lee la sonda con SurfaceY).
FAKE_SURFACE_Y = {"cam-01": [312.45], "cam-02": [304.12, 305.80, 307.05]}

# Args invalidos del negativo bad_args: c_t_ms[0] != 0 (DSBX_CamClient.c:76).
BAD_ARGS = {
    "f2": 1, "cam_id": "cam-bad", "c_t_ms": [100], "c_x_mm": [6110000],
    "c_y_mm": [12000], "c_z_mm": [7580000], "c_yaw_mdeg": [48000],
    "c_pitch_mdeg": [-9000], "c_fov_mdeg": [52000], "c_focus_mm": [70000],
}

_PLAY_ARRAYS = ("c_t_ms", "c_x_mm", "c_y_mm", "c_z_mm", "c_yaw_mdeg",
                "c_pitch_mdeg", "c_fov_mdeg", "c_focus_mm")


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _wall_hhmmss_mmm() -> str:
    lt = time.localtime()
    return "%02d:%02d:%02d.%03d" % (lt.tm_hour, lt.tm_min, lt.tm_sec,
                                    int((time.time() % 1.0) * 1000))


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


def load_base_doc() -> dict:
    return json.loads((FIXTURES / "escena-basica-cine.json").read_text(encoding="utf-8"))


def wire_args(doc: dict, cam_id: str) -> dict:
    """Args de cable de camera.play para una camara del documento.

    Replica la conversion de `app/backend/camera_live.py:92-103` que el
    backend aplica al pedir el play por HTTP, para anotar en la
    evidencia los args que realmente viajan (el oraculo los compara con
    sus constantes si estan presentes).
    """
    for cam in doc.get("cameras") or []:
        if isinstance(cam, dict) and cam.get("id") == cam_id:
            keys = cam.get("keys") or []
            return {
                "f2": 1, "cam_id": cam_id,
                "c_t_ms": [round(float(k["t"]) * 1000) for k in keys],
                "c_x_mm": [round(float(k["x"]) * 1000) for k in keys],
                "c_y_mm": [round(float(k["y"]) * 1000) for k in keys],
                "c_z_mm": [round(float(k["z"]) * 1000) for k in keys],
                "c_yaw_mdeg": [round(float(k["yaw"]) * 1000) % 360000 for k in keys],
                "c_pitch_mdeg": [round(float(k["pitch"]) * 1000) for k in keys],
                "c_fov_mdeg": [round(float(k["fov"]) * 1000) for k in keys],
                "c_focus_mm": [round(float(k["focus"]) * 1000) for k in keys],
            }
    raise KeyError(cam_id)


def check_play_args(args) -> str:
    """'' si los args de camera.play valen, o 'bad_args' (DSBX_CamClient.c:55-108)."""
    if not isinstance(args, dict) or not isinstance(args.get("cam_id"), str) \
            or not args["cam_id"]:
        return "bad_args"
    arrays = [args.get(name) for name in _PLAY_ARRAYS]
    if not all(isinstance(a, list) and all(
            isinstance(v, int) and not isinstance(v, bool) for v in a) for a in arrays):
        return "bad_args"
    n = len(arrays[0])
    if n < 1 or n > 32 or any(len(a) != n for a in arrays):
        return "bad_args"
    c_t, _x, _y, _z, yaw, pitch, fov, focus = arrays
    if c_t[0] != 0:
        return "bad_args"
    for i in range(n):
        if i > 0 and c_t[i] <= c_t[i - 1]:
            return "bad_args"
        if not (0 <= yaw[i] < 360000 and -90000 <= pitch[i] <= 90000
                and 0 < fov[i] < 180000 and focus[i] > 0):
            return "bad_args"
    return ""


# ---------------------------------------------------------------------------
# Matematica independiente del peer falso (SO(3) por matrices, como la
# fixture independiente de qa/tests/test_f4_eval.py: no usa f4_eval)
# ---------------------------------------------------------------------------

def _rot_ypr(yaw_deg: float, pitch_deg: float):
    yr, pr = math.radians(yaw_deg), math.radians(pitch_deg)
    cy, sy, cp, sp = math.cos(yr), math.sin(yr), math.cos(pr), math.sin(pr)
    return [[cy, -sy * sp, sy * cp], [0.0, cp, sp], [-sy, -cy * sp, cy * cp]]


def _mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
            for i in range(3)]


def _mat_t(a):
    return [[a[j][i] for j in range(3)] for i in range(3)]


def _so3_geodesic(ra, rb, u: float):
    d = _mat_mul(_mat_t(ra), rb)
    tr = d[0][0] + d[1][1] + d[2][2]
    alpha = math.acos(max(-1.0, min(1.0, (tr - 1.0) * 0.5)))
    if alpha < 1e-8:
        return ra
    inv = 1.0 / (2.0 * math.sin(alpha))
    kmat = [[(d[i][j] - d[j][i]) * inv for j in range(3)] for i in range(3)]
    k2 = _mat_mul(kmat, kmat)
    sa, omc = math.sin(u * alpha), 1.0 - math.cos(u * alpha)
    exp_m = [[(1.0 if i == j else 0.0) + sa * kmat[i][j] + omc * k2[i][j]
              for j in range(3)] for i in range(3)]
    return _mat_mul(ra, exp_m)


def _fake_pose_wire(keys, surface_y, t_ms: int):
    """Pose de cable del peer falso en t_ms (Catmull-Rom + geodesica + D1)."""
    pts = [(float(k[1]) / 1000.0, surface_y[i] + float(k[2]) / 1000.0,
            float(k[3]) / 1000.0) for i, k in enumerate(keys)]
    yaws = [float(k[4]) / 1000.0 for k in keys]
    pitches = [float(k[5]) / 1000.0 for k in keys]
    fovs = [float(k[6]) / 1000.0 for k in keys]
    times = [int(k[0]) for k in keys]
    if len(keys) == 1 or t_ms <= times[0]:
        pos, yaw, pitch, fov = pts[0], yaws[0] % 360.0, pitches[0], fovs[0]
    elif t_ms >= times[-1]:
        pos, yaw, pitch, fov = pts[-1], yaws[-1] % 360.0, pitches[-1], fovs[-1]
    else:
        k = 0
        while not (times[k] <= t_ms < times[k + 1]):
            k += 1
        u = (t_ms - times[k]) / float(times[k + 1] - times[k])
        p1, p2 = pts[k], pts[k + 1]
        if len(keys) == 2:
            pos = tuple(p1[i] + (p2[i] - p1[i]) * u for i in range(3))
        else:
            p0 = pts[k - 1] if k > 0 else p1
            p3 = pts[k + 2] if k + 2 < len(pts) else p2
            coords = []
            for axis in range(3):
                a3 = -p0[axis] + 3.0 * p1[axis] - 3.0 * p2[axis] + p3[axis]
                a2 = 2.0 * p0[axis] - 5.0 * p1[axis] + 4.0 * p2[axis] - p3[axis]
                a1 = -p0[axis] + p2[axis]
                a0 = 2.0 * p1[axis]
                coords.append(0.5 * (((a3 * u + a2) * u + a1) * u + a0))
            pos = tuple(coords)
        rmat = _so3_geodesic(_rot_ypr(yaws[k], pitches[k]),
                             _rot_ypr(yaws[k + 1], pitches[k + 1]), u)
        fx, fy, fz = rmat[0][2], rmat[1][2], rmat[2][2]
        yaw = math.degrees(math.atan2(fx, fz)) % 360.0
        pitch = math.degrees(math.asin(max(-1.0, min(1.0, fy))))
        fov = fovs[k] + (fovs[k + 1] - fovs[k]) * u
    return [round(pos[0] * 1000.0), round(pos[1] * 1000.0), round(pos[2] * 1000.0),
            round(yaw * 1000.0) % 360000, round(pitch * 1000.0), round(fov * 1000.0)]


# ---------------------------------------------------------------------------
# Peer abstracto
# ---------------------------------------------------------------------------

class Peer:
    """Lo que el escenario necesita (real o falso).

    `now_ms()` es el reloj del arnes en ms. Los `read` siempre vienen
    del peer, nunca del runner. Los eventos de sonda son dicts con
    `kind` ("frame"|"hud"), `t_ms` del arnes y los campos de HUD y
    control que pide el contrato.
    """

    name = "abstract"

    def now_ms(self) -> float:
        raise NotImplementedError

    def wait_ready(self, timeout_s: float) -> bool:
        return True

    def wait_in_world(self, timeout_s: float = 180.0) -> dict:
        return {"ready": True, "reason": None, "state_line_seen": True,
                "stable_ms": 10000.0, "max_gap_ms": 0.0,
                "waited_ms": 0.0, "source": "peer_default"}

    def probe_surface(self, timeout_s: float = 30.0):
        return None

    def probe_hud_now(self, timeout_s: float = 30.0):
        return None

    def probe_events(self) -> list:
        return []

    def play(self, cam_id: str) -> dict:
        raise NotImplementedError

    def camera_read(self) -> dict:
        raise NotImplementedError

    def stop(self) -> dict:
        raise NotImplementedError

    def bad_args_play(self, args: dict) -> dict:
        raise NotImplementedError

    def advance_until_cam_t(self, target_ms: int, timeout_s: float = 60.0) -> None:
        pass

    def advance_until_stopped(self, timeout_s: float = 30.0) -> None:
        pass

    def advance_after_cam01(self) -> None:
        pass

    def sample_for_ms(self, duration_ms: float) -> None:
        pass

    def control_after_stop(self, stop_op: dict, timeout_s: float = 30.0):
        return None

    def close(self) -> None:
        pass


_ZERO_CAM = {"active": 0, "playing": 0, "cam_id": "", "t_ms": 0,
             "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0],
             "mode": "", "ground_mm": 0, "mark_seq": 0, "marks": []}


# ---------------------------------------------------------------------------
# Peer falso (modo --dry): camara falsa en proceso, reloj virtual
# ---------------------------------------------------------------------------

class FakePeer(Peer):
    """Camara falsa: interpola el camino de verdad (Catmull/geodesica).

    Cada avance de `advance_*` es un paso de STEP_MS del reloj virtual y
    genera un evento de frame con la lectura de ese instante, como la
    sonda real por frame. Los `faults` de las pruebas rompen un criterio
    cada uno en el propio peer: el runner no puede maquillarlo.
    """

    name = "fake"

    def __init__(self, doc=None, faults=None, surface_y=None):
        self.doc = doc if doc is not None else load_base_doc()
        self.faults = dict(faults or {})
        self.surface_y = copy.deepcopy(surface_y or FAKE_SURFACE_Y)
        self._now = 0.0
        self._op_n = 0
        self._frame = 0
        self._events: list[dict] = []
        self._cam_id = ""
        self._keys = None       # claves de cable de la camara activa
        self._cam_surface: list = []
        self._start = 0.0       # now_ms del play vigente
        self._active = False
        self._last_cam_view_pos = None  # ultima pose de camara (vista)

    def now_ms(self) -> float:
        return float(self._now)

    def _next_op(self) -> str:
        self._op_n += 1
        return "rd-%d" % self._op_n

    # -- estado de la camara falsa -------------------------------------
    def _dur_ms(self) -> int:
        if not self._keys:
            return 0
        dur = int(self._keys[-1][0])
        if self.faults.get("cam02_early_end") and self._cam_id == "cam-02":
            return 5000
        return dur

    # Posicion fija del jugador falso: lejos de las camaras de la fixture.
    PLAYER_POS_M = [12968.0, 6.0, 8100.0]

    def _state(self) -> dict:
        if not self._active or not self._keys:
            return copy.deepcopy(_ZERO_CAM)
        dur = self._dur_ms()
        cam_t = int(self._now - self._start)
        if dur > 0 and cam_t >= dur:
            if self.faults.get("cam02_no_release") and self._cam_id == "cam-02":
                cam_t, playing = dur, 0  # fallo inducido: no suelta al acabar
            else:
                # Producto nuevo (brief §10): al acabar el camino la camara
                # se suelta sola y la lectura pasa a inactiva a ceros.
                return copy.deepcopy(_ZERO_CAM)
        elif dur == 0:
            cam_t, playing = 0, 0
        else:
            playing = 1
        pose = _fake_pose_wire(self._keys, self._cam_surface, cam_t)
        if self._cam_id == "cam-02" and self.faults.get("cam02_pose_offset_mm"):
            pose[0] += int(self.faults["cam02_pose_offset_mm"])
        if self._cam_id == "cam-01" and self.faults.get("cam01_pose_offset_mm"):
            pose[0] += int(self.faults["cam01_pose_offset_mm"])
        return {"active": 1, "playing": playing, "cam_id": self._cam_id,
                "t_ms": int(cam_t), "dur_ms": int(dur), "pose": pose,
                "mode": "path", "ground_mm": 0, "mark_seq": 0, "marks": []}

    _control_disabled = False

    def _hud_fields(self) -> dict:
        if self._active:
            visible = bool(self.faults.get("hud_visible_during"))
            return {"hud_visible": visible,
                    "quickbar_visible": visible,
                    "hud_flags_mask": 391, "aux_vis_mask": 0,
                    "control_disabled": bool(self._control_disabled)}
        aux = 0 if self.faults.get("stop_post_hud_diff") and self._stopped_once \
            else 127
        return {"hud_visible": True, "quickbar_visible": True,
                "hud_flags_mask": 0, "aux_vis_mask": aux,
                "control_disabled": bool(self._control_disabled)}

    def _view_fields(self) -> dict:
        state = self._state()
        if state["active"] == 1:
            pos = [float(v) / 1000.0 for v in state["pose"][:3]]
            self._last_cam_view_pos = list(pos)
            yaw = math.radians(float(state["pose"][3]) / 1000.0)
            pitch = math.radians(float(state["pose"][4]) / 1000.0)
            cp = math.cos(pitch)
            view_dir = [cp * math.sin(yaw), math.sin(pitch), cp * math.cos(yaw)]
            return {"view_pos_m": pos, "view_dir": view_dir,
                    "player_pos_m": list(self.PLAYER_POS_M),
                    "menu_open": False, "cam_active": 1,
                    "cam_id": str(state["cam_id"])}
        if self.faults.get("view_stuck") and self._last_cam_view_pos is not None:
            pos = list(self._last_cam_view_pos)  # fallo: vista enganchada
        else:
            pos = [self.PLAYER_POS_M[0], self.PLAYER_POS_M[1] + 1.7,
                   self.PLAYER_POS_M[2]]
        return {"view_pos_m": pos, "view_dir": [0.0, 0.0, 1.0],
                "player_pos_m": list(self.PLAYER_POS_M),
                "menu_open": False, "cam_active": 0, "cam_id": ""}

    def _emit_state(self) -> None:
        in_world = not self.faults.get("in_world_never")
        self._frame += 0  # el contador lo llevan frame/hud; state lo comparte
        self._events.append({
            "kind": "state", "t_ms": float(self._now),
            "tick_ms": int(self._now), "frame": self._frame,
            "player_alive": bool(in_world), "loading": not in_world,
            "in_world": bool(in_world), **self._view_fields()})

    def _emit_hud(self) -> None:
        state = self._state()
        hud = self._hud_fields()
        self._frame += 1
        self._events.append({
            "kind": "hud", "t_ms": float(self._now), "frame": self._frame,
            "cam_active": int(state["active"]),
            "cam_id": str(state["cam_id"]) if state["active"] else "",
            "hud_visible": hud["hud_visible"],
            "quickbar_visible": hud["quickbar_visible"],
            "hud_flags_mask": hud["hud_flags_mask"],
            "aux_vis_mask": hud["aux_vis_mask"],
            "control_disabled": hud["control_disabled"]})

    def wait_in_world(self, timeout_s: float = 180.0) -> dict:
        cap_ms = float(timeout_s) * 1000.0
        waited = 0.0
        ticks: list[float] = []
        while waited <= cap_ms:
            if self.faults.get("in_world_gap") and waited > 0 \
                    and int(waited) % 5000 == 0:
                self._now += 2000.0
                waited += 2000.0
            self._emit_state()
            self._emit_hud()
            ticks.append(float(self._now))
            info = stable_window(ticks)
            if info["ready"] and not self.faults.get("in_world_never"):
                return {"ready": True, "reason": None,
                        "state_line_seen": True, **info,
                        "waited_ms": float(waited), "source": "fake_state"}
            self._now += float(STEP_MS)
            waited += float(STEP_MS)
        info = stable_window(ticks)
        return {**info, "ready": False,
                "reason": "sin_estado_in_world" if self.faults.get("in_world_never")
                else "sin_10s_estables",
                "state_line_seen": not self.faults.get("in_world_never"),
                "waited_ms": float(waited), "source": "fake_state"}

    _stopped_once = False

    def _emit_frame(self) -> None:
        state = self._state()
        hud = self._hud_fields()
        self._frame += 1
        self._events.append({
            "kind": "frame", "t_ms": float(self._now), "frame": self._frame,
            "source": "client_frame_log", "read": {"cam": state},
            "hud_visible": hud["hud_visible"],
            "quickbar_visible": hud["quickbar_visible"],
            "hud_flags_mask": hud["hud_flags_mask"],
            "aux_vis_mask": hud["aux_vis_mask"],
            "control_disabled": hud["control_disabled"],
        })

    def _release_if_finished(self) -> bool:
        """Suelta automatica al acabar un camino con duracion (§10)."""
        if not self._active or not self._keys:
            return False
        if self._state()["active"] == 0 and not self.faults.get(
                "cam02_no_release"):
            self._active = False
            self._keys = None
            self._cam_id = ""
            if not self.faults.get("control_not_returned"):
                self._control_disabled = False
            return True
        return False

    def _step(self, ms: int) -> None:
        self._now += float(ms)
        if self._active:
            if self._release_if_finished():
                self._emit_hud()
                self._emit_state()
                return
            self._emit_frame()
            self._emit_state()
            return
        self._emit_hud()
        self._emit_state()

    def sample_for_ms(self, duration_ms: float) -> None:
        end = float(self._now) + float(duration_ms)
        while float(self._now) < end:
            self._step(STEP_MS)

    # -- sonda ------------------------------------------------------------
    def probe_surface(self, timeout_s: float = 30.0):
        doc = self.doc
        out = {"map": doc.get("map", "chernarusplus")}
        for cam_id in ("cam-01", "cam-02"):
            args = wire_args(doc, cam_id)
            sy = self.surface_y[cam_id]
            out[cam_id] = [
                {"k": i, "x_m": args["c_x_mm"][i] / 1000.0,
                 "z_m": args["c_z_mm"][i] / 1000.0, "surface_y_m": float(sy[i])}
                for i in range(len(sy))]
        return out

    def probe_hud_now(self, timeout_s: float = 30.0):
        hud = self._hud_fields()
        return {"t_ms": float(self._now), **hud}

    def probe_events(self) -> list:
        return copy.deepcopy(self._events)

    # -- verbos -------------------------------------------------------------
    def _do_play(self, args: dict) -> dict:
        t_req = float(self._now)
        op_id = self._next_op()
        bad = check_play_args(args)
        if bad and not self.faults.get("bad_args_accepts"):
            return {"t_req_ms": t_req, "t_done_ms": t_req, "op_id": op_id,
                    "verb": "camera.play", "cam_id": args.get("cam_id"),
                    "args": copy.deepcopy(args), "status": "rejected",
                    "reason": bad, "read": {}}
        state = self._state()
        if state["playing"] == 1 and not self.faults.get("busy_accepts"):
            return {"t_req_ms": t_req, "t_done_ms": t_req, "op_id": op_id,
                    "verb": "camera.play", "cam_id": args.get("cam_id"),
                    "attempted_cam_id": args.get("cam_id"),
                    "args": copy.deepcopy(args), "status": "rejected",
                    "reason": "busy", "read": {}}
        cols = [args[name] for name in _PLAY_ARRAYS]
        self._keys = [tuple(c[i] for c in cols) for i in range(len(cols[0]))]
        self._cam_id = str(args["cam_id"])
        self._cam_surface = list(
            self.surface_y.get(self._cam_id)
            or [300.0] * len(self._keys))
        self._start = float(self._now)
        self._active = True
        self._control_disabled = not self.faults.get("control_not_disabled")
        self._emit_frame()
        self._emit_state()
        return {"t_req_ms": t_req, "t_done_ms": t_req, "op_id": op_id,
                "verb": "camera.play", "cam_id": self._cam_id,
                "args": copy.deepcopy(args), "status": "done", "reason": None,
                "read": {"cam": self._state()}}

    def play(self, cam_id: str) -> dict:
        return self._do_play(wire_args(self.doc, cam_id))

    def bad_args_play(self, args: dict) -> dict:
        return self._do_play(args)

    def camera_read(self) -> dict:
        t_req = float(self._now)
        return {"t_req_ms": t_req, "t_done_ms": t_req, "op_id": self._next_op(),
                "verb": "camera.read", "status": "done", "reason": None,
                "read": {"cam": self._state()}}

    def stop(self) -> dict:
        t_req = float(self._now)
        self._control_disabled = False
        self._active = False
        self._keys = None
        self._cam_id = ""
        self._stopped_once = True
        self._emit_hud()
        self._emit_state()
        return {"t_req_ms": t_req, "t_done_ms": t_req, "op_id": self._next_op(),
                "verb": "camera.stop", "status": "done", "reason": None,
                "read": {"cam": copy.deepcopy(_ZERO_CAM)}}

    # -- avance ---------------------------------------------------------------
    def advance_until_cam_t(self, target_ms: int, timeout_s: float = 60.0) -> None:
        while self._active and self._state()["playing"] == 1 \
                and self._state()["t_ms"] < target_ms:
            self._step(STEP_MS)

    def advance_until_stopped(self, timeout_s: float = 30.0) -> None:
        while self._active and self._state()["playing"] == 1:
            self._step(STEP_MS)
        if self._active:
            self._step(STEP_MS)  # una muestra mas ya parada, como la sonda

    def advance_after_cam01(self) -> None:
        for _i in range(3):
            self._step(STEP_MS)

    def control_after_stop(self, stop_op: dict, timeout_s: float = 30.0):
        self._now += 100.0
        latency_extra = 1500.0 if self.faults.get("stop_control_late") else 0.0
        hud = self.probe_hud_now()
        return {"restored": True,
                "t_ms": float(stop_op["t_req_ms"]) + 100.0 + latency_extra,
                "method": "mission_iscontrol_disabled", "post_hud": hud}


# ---------------------------------------------------------------------------
# Peer real: backend en proceso + tap + sonda en el script log del cliente
# ---------------------------------------------------------------------------

_FRAME_RE = re.compile(
    r"\[DSBX_F4\] kind=frame frame=(?P<frame>\d+) tick_ms=(?P<tick>\d+) "
    r"read=(?P<read>\{.*\}) hud_mask=(?P<hmask>\d+) aux_mask=(?P<amask>\d+) "
    r"hud_vis=(?P<hvis>\d) qb_vis=(?P<qvis>\d) ctrl=(?P<ctrl>\d)"
    r"(?: ctrl_mode=(?P<cmode>-?\d+) excl_menu=(?P<excl>\d))? cam_id=(?P<cam>\S*)")
_HUD_RE = re.compile(
    r"\[DSBX_F4\] kind=hud frame=(?P<frame>\d+) tick_ms=(?P<tick>\d+) "
    r"hud_mask=(?P<hmask>\d+) aux_mask=(?P<amask>\d+) hud_vis=(?P<hvis>\d) "
    r"qb_vis=(?P<qvis>\d) ctrl=(?P<ctrl>\d)"
    r"(?: ctrl_mode=(?P<cmode>-?\d+) excl_menu=(?P<excl>\d))?"
    r" cam_active=(?P<active>\d) cam_id=(?P<cam>\S*)")
_STATE_RE = re.compile(
    r"\[DSBX_F4\] kind=state frame=(?P<frame>\d+) tick_ms=(?P<tick>\d+) "
    r"player_alive=(?P<alive>\d) loading=(?P<loading>\d) in_world=(?P<inworld>\d)"
    r"(?: menu_open=(?P<menu>\d) menu_id=(?P<mid>-?\d+))?"
    r"(?: view=(?P<view>[-+\d.,eE]+) vdir=(?P<vdir>[-+\d.,eE]+)"
    r"(?: ppos=(?P<ppos>[-+\d.,eE]+))?)?")


# Criterio vanilla de visibilidad (P:\scripts\5_mission\gui\
# ingamehudvisibility.c:42-43,138,156,161-165): la barra rapida se oculta
# con CUALQUIERA de QUICKBAR_DISABLE|QUICKBAR_HIDE|QUICKBAR_GLOBAL
# (128|256|512=896) y el HUD con cualquiera de HUD_DISABLE|HUD_HIDE|
# MENU_OPEN|UNCONSCIOUS (1|2|32|2048, mas VEHICLE=16 en el panel
# izquierdo) salvo que INVENTORY_OPEN (1024) este activo. El runner
# re-deriva la visibilidad de la mascara con este criterio y no se fia
# de los campos *_vis que emita una sonda vieja.
QUICKBAR_HIDE_MASK = 128 | 256 | 512
HUD_HIDE_MASK = 1 | 2 | 32 | 2048 | 16
HUD_INVENTORY_OPEN = 1024


def quickbar_visible_from_mask(mask: int) -> bool:
    return (int(mask) & QUICKBAR_HIDE_MASK) == 0


def hud_visible_from_mask(mask: int) -> bool:
    mask = int(mask)
    if mask & HUD_INVENTORY_OPEN:
        return True
    return (mask & HUD_HIDE_MASK) == 0


def stable_window(ticks_ms, required_ms: float = 10000.0,
                  max_gap_ms: float = 100.0) -> dict:
    """Tramo seguido sin huecos > max_gap_ms que cubra required_ms."""
    ticks = sorted(float(t) for t in ticks_ms)
    best_span = 0.0
    worst_gap = 0.0
    run_start = None
    prev = None
    for t in ticks:
        if prev is None or (t - prev) > max_gap_ms:
            if prev is not None:
                worst_gap = max(worst_gap, t - prev)
            run_start = t
        prev = t
        if run_start is not None:
            best_span = max(best_span, t - run_start)
        if best_span >= required_ms:
            break
    return {"ready": best_span >= required_ms,
            "stable_ms": float(best_span), "max_gap_ms": float(worst_gap)}
_SURFACE_RE = re.compile(
    r"\[DSBX_F4\] kind=surface cam=(?P<cam>\S+) k=(?P<k>\d+) x=(?P<x>[-\d.]+) "
    r"z=(?P<z>[-\d.]+) sy=(?P<sy>[-\d.]+) tick_ms=(?P<tick>\d+)")


def parse_probe_line(line: str):
    """Una linea [DSBX_F4] del script log -> evento crudo (con tick) o None."""
    m = _FRAME_RE.search(line)
    if m:
        try:
            read = json.loads(m.group("read"))
        except ValueError:
            return None
        hmask = int(m.group("hmask"))
        return {"kind": "frame", "tick_ms": int(m.group("tick")),
                "frame": int(m.group("frame")), "source": "client_frame_log",
                "read": read, "hud_visible": hud_visible_from_mask(hmask),
                "quickbar_visible": quickbar_visible_from_mask(hmask),
                "hud_flags_mask": hmask,
                "aux_vis_mask": int(m.group("amask")),
                "control_disabled": m.group("ctrl") == "1",
                "control_mode": int(m.group("cmode")) if m.group("cmode") else None,
                "input_exclude_menu": m.group("excl") == "1" if m.group("excl") else None}
    m = _HUD_RE.search(line)
    if m:
        hmask = int(m.group("hmask"))
        return {"kind": "hud", "tick_ms": int(m.group("tick")),
                "frame": int(m.group("frame")),
                "hud_visible": hud_visible_from_mask(hmask),
                "quickbar_visible": quickbar_visible_from_mask(hmask),
                "hud_flags_mask": hmask,
                "aux_vis_mask": int(m.group("amask")),
                "control_disabled": m.group("ctrl") == "1",
                "control_mode": int(m.group("cmode")) if m.group("cmode") else None,
                "input_exclude_menu": m.group("excl") == "1" if m.group("excl") else None,
                "cam_active": int(m.group("active")),
                "cam_id": m.group("cam")}
    m = _STATE_RE.search(line)
    if m:
        def _vec(txt):
            if not txt:
                return None
            try:
                vals = [float(v) for v in txt.split(",")]
            except ValueError:
                return None
            return vals if len(vals) == 3 else None
        return {"kind": "state", "tick_ms": int(m.group("tick")),
                "frame": int(m.group("frame")),
                "player_alive": m.group("alive") == "1",
                "loading": m.group("loading") == "1",
                "in_world": m.group("inworld") == "1",
                "menu_open": (m.group("menu") == "1")
                if m.group("menu") else None,
                "menu_id": int(m.group("mid")) if m.group("mid") else None,
                "view_pos_m": _vec(m.group("view")),
                "view_dir": _vec(m.group("vdir")),
                "player_pos_m": _vec(m.group("ppos"))}
    m = _SURFACE_RE.search(line)
    if m:
        return {"kind": "surface", "tick_ms": int(m.group("tick")),
                "cam_id": m.group("cam"), "k": int(m.group("k")),
                "x_m": float(m.group("x")), "z_m": float(m.group("z")),
                "surface_y_m": float(m.group("sy"))}
    return None


# El jugador aparece junto a la escena (a 45-85 m de cam-01 y cam-02). Con la aparicion aleatoria quedaba a ~7 km, y al
# soltar la camara el cliente recargaba el mundo: un frame de 350-680 ms justo en el final que se mide.
PLAYER_SPAWN_XZ = (6130.0, 7660.0)
_SPAWN_CALL = 'CreatePlayer( identity, characterName, pos, 0, "NONE" )'


def place_player_spawn(init_c: Path) -> None:
    """Fija la aparicion en la COPIA de la mision de esta partida."""
    text = init_c.read_bytes().decode("utf-8")
    if text.count(_SPAWN_CALL) != 1:
        raise RuntimeError("init.c sin la llamada esperada a CreatePlayer")
    x, z = PLAYER_SPAWN_XZ
    point = "Vector(%.1f, GetGame().SurfaceY(%.1f, %.1f), %.1f)" % (x, x, z, z)
    init_c.write_bytes(text.replace(
        _SPAWN_CALL, _SPAWN_CALL.replace(" pos,", " %s," % point)).encode("utf-8"))


class RealPeer(Peer):
    """Partida real. Servidor y cliente DayZDiag ya los arranco
    `f2p_server_ctl.ps1 start` (lo hace `run_real`); este peer levanta
    backend+tap, escribe `dsbx_peer.json` en los dos perfiles y pide las
    ordenes de camara por `/api/camera/*` con la credencial humana.
    """

    name = "real"

    def __init__(self, *, work_dir: Path, server_profile: str,
                 client_profile: str, doc: dict):
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.server_profile = str(server_profile)
        self.client_profile = str(client_profile)
        self.doc = doc
        self._t0 = time.monotonic()
        self.human_key = secrets.token_urlsafe(32)
        self.ai_key = secrets.token_urlsafe(32)
        self.peer_key = secrets.token_urlsafe(32)
        self.backend = None
        self.bridge = None
        self.tap = None
        self._thread = None
        self._raw_events: list[dict] = []
        self._surface: dict[str, dict[int, dict]] = {}
        self._log_offsets: dict[str, int] = {}
        # Los logs que ya estaban en el perfil son de partidas anteriores. Leerlos dio "jugador en el mundo" en 0,1 s
        # y la camara se lanzo en la pantalla de carga (Willy, 02-dic 17:36).
        self._stale_logs = {q.name for q in Path(client_profile).glob(
            "script_*.log")} if client_profile else set()

    def now_ms(self) -> float:
        return (time.monotonic() - self._t0) * 1000.0

    # -- arranque ---------------------------------------------------------
    def start(self):
        server_mod = _app_module("app.backend.server")
        store_mod = _app_module("app.backend.store")
        tap_mod = _load_file_module("f2p_tap_f4", QA_DIR / "live" / "f2p_tap.py")
        catalog = json.loads(
            (FIXTURES / "catalog-m1.json").read_text(encoding="utf-8"))
        scene_path = self.work_dir / "scene.json"
        scene_path.write_text(json.dumps({"rev": 1, "doc": self.doc},
                                         ensure_ascii=False, sort_keys=True),
                              encoding="utf-8", newline="\n")
        store = store_mod.Store(str(scene_path), catalog)
        backend = server_mod.Backend(
            store, self.human_key, self.ai_key, port=0, log=io.StringIO(),
            bridge_port=0, peer_key=self.peer_key,
            bridge_kwargs={"lease_ms": 3000, "hold_ms": 2000,
                           "retry_ms": 2000, "ttl_ms": 60000})
        self.backend = backend
        self.bridge = backend.bridge
        self._thread = threading.Thread(target=backend.serve_forever, daemon=True)
        self._thread.start()
        self.tap = tap_mod.Tap(backend.bridge.port,
                               clock=lambda: self.now_ms()).start()
        f2p = _load_file_module("f2p_partida_f4", QA_DIR / "live" / "f2p_partida.py")
        f2p.write_product_peer_configs(
            self.work_dir, self.peer_key, self.tap.port,
            (self.server_profile, self.client_profile))
        return self

    def close(self) -> None:
        if self.tap is not None:
            try:
                self.tap.stop()
            except Exception:
                pass
            self.tap = None
        if self.backend is not None:
            try:
                self.backend.shutdown()
            except Exception:
                pass
            self.backend = None

    def wait_ready(self, timeout_s: float = 180.0) -> bool:
        # Compat: ya no basta bridge.client_in_world() (cierto en la
        # pantalla de carga); la puerta real es wait_in_world().
        return bool(self.wait_in_world(timeout_s)["ready"])

    def wait_in_world(self, timeout_s: float = 180.0) -> dict:
        started = time.monotonic()
        deadline = started + timeout_s
        last_observe = 0.0
        while time.monotonic() < deadline:
            self._poll_probe()
            states = [ev for ev in self._raw_events if ev["kind"] == "state"]
            in_world = [ev for ev in states if ev.get("in_world")]
            if in_world:
                first_tick = float(in_world[0]["tick_ms"])
                ticks = [float(ev["tick_ms"]) for ev in self._raw_events
                         if ev["kind"] in ("state", "frame", "hud")
                         and float(ev["tick_ms"]) >= first_tick]
                info = stable_window(ticks)
                if info["ready"]:
                    return {"ready": True, "reason": None,
                            "state_line_seen": True, **info,
                            "waited_ms": (time.monotonic() - started) * 1000.0,
                            "source": "probe_state"}
            if time.monotonic() - last_observe > 5.0:
                last_observe = time.monotonic()
                try:
                    self._http("POST", "/api/observe", {"doc_id": DOC_ID})
                except Exception:
                    pass
            time.sleep(0.05)
        states = [ev for ev in self._raw_events if ev["kind"] == "state"]
        ticks = [float(ev["tick_ms"]) for ev in self._raw_events
                 if ev["kind"] in ("state", "frame", "hud")]
        info = stable_window(ticks)
        return {**info, "ready": False,
                "reason": "sin_estado_in_world" if not any(
                    ev.get("in_world") for ev in states) else "sin_10s_estables",
                "state_line_seen": bool(states),
                "waited_ms": (time.monotonic() - started) * 1000.0,
                "source": "probe_state"}

    # -- HTTP al backend ----------------------------------------------------
    def _http(self, method, path, body=None, timeout=15.0):
        conn = http.client.HTTPConnection("127.0.0.1", self.backend.port,
                                          timeout=timeout)
        headers = {"Authorization": "Bearer " + self.human_key}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=data, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            status = int(resp.status)
        finally:
            conn.close()
        try:
            obj = json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            obj = {}
        return status, obj

    def _result_for(self, op_id: str, since: int, timeout_s: float):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            for rec in self.tap.records[since:]:
                if rec.get("path") == "/result" and rec.get("dir") == "req":
                    body = rec.get("body") or {}
                    if body.get("op_id") == op_id:
                        return rec, body
            time.sleep(0.05)
        return None, None

    def _camera_op(self, path: str, body: dict, verb: str) -> dict:
        since = len(self.tap.records)
        t_req = float(self.now_ms())
        status, obj = self._http("POST", path, body)
        op_id = str(obj.get("op_id") or "") if isinstance(obj, dict) else ""
        if status != 200 or not op_id:
            reason = obj.get("code") if isinstance(obj, dict) else None
            return {"t_req_ms": t_req, "t_done_ms": float(self.now_ms()),
                    "op_id": op_id, "verb": verb, "status": "error",
                    "reason": reason or ("http_%d" % status), "read": {}}
        rec, res = self._result_for(op_id, since, 60.0)
        if res is None:
            return {"t_req_ms": t_req, "t_done_ms": float(self.now_ms()),
                    "op_id": op_id, "verb": verb, "status": "error",
                    "reason": "sin_resultado", "read": {}}
        st = str(res.get("status") or "error")
        return {"t_req_ms": t_req, "t_done_ms": float(rec["t_ms"]),
                "op_id": op_id, "verb": verb, "status": st,
                "reason": res.get("reason"),
                "read": res.get("read") if st == "done" else {}}

    def play(self, cam_id: str) -> dict:
        op = self._camera_op("/api/camera/play",
                             {"doc_id": DOC_ID, "cam_id": cam_id}, "camera.play")
        op["cam_id"] = cam_id
        op["doc_id"] = DOC_ID
        try:
            op["args"] = wire_args(self.doc, cam_id)
        except KeyError:
            pass
        return op

    def camera_read(self) -> dict:
        return self._camera_op("/api/camera/read", {}, "camera.read")

    def stop(self) -> dict:
        return self._camera_op("/api/camera/stop", {}, "camera.stop")

    def bad_args_play(self, args: dict) -> dict:
        since = len(self.tap.records)
        t_req = float(self.now_ms())
        ok, order = self.bridge.enqueue_order(
            "camera.play", copy.deepcopy(args), role="client")
        if not ok:
            return {"t_req_ms": t_req, "t_done_ms": float(self.now_ms()),
                    "op_id": "", "verb": "camera.play",
                    "args": copy.deepcopy(args), "status": "error",
                    "reason": "wire_cap_exceeded", "read": {}}
        rec, res = self._result_for(str(order["op_id"]), since, 60.0)
        if res is None:
            return {"t_req_ms": t_req, "t_done_ms": float(self.now_ms()),
                    "op_id": str(order["op_id"]), "verb": "camera.play",
                    "args": copy.deepcopy(args), "status": "error",
                    "reason": "sin_resultado", "read": {}}
        st = str(res.get("status") or "error")
        return {"t_req_ms": t_req, "t_done_ms": float(rec["t_ms"]),
                "op_id": str(order["op_id"]), "verb": "camera.play",
                "args": copy.deepcopy(args), "status": st,
                "reason": res.get("reason"), "read": {}}

    # -- sonda del cliente (script log) --------------------------------------
    def _poll_probe(self) -> None:
        if not self.client_profile:
            return
        try:
            paths = sorted(Path(self.client_profile).glob("script_*.log"))
        except OSError:
            return
        for path in paths:
            if path.name in self._stale_logs:
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            start = self._log_offsets.get(str(path), 0)
            if start > len(data):
                start = 0
            # Solo lineas completas: el juego puede estar a medio escribir la ultima.
            end = data.rfind(b"\n") + 1
            if start >= end:
                continue
            self._log_offsets[str(path)] = end
            arrival = float(self.now_ms())
            for line in data[start:end].decode("utf-8", errors="replace").splitlines():
                if "[DSBX_F4]" not in line:
                    continue
                ev = parse_probe_line(line)
                if ev is None:
                    continue
                ev["_arrival_ms"] = arrival
                if ev["kind"] == "surface":
                    self._surface.setdefault(ev["cam_id"], {})[ev["k"]] = ev
                else:
                    self._raw_events.append(ev)

    def _tick_offset(self) -> float:
        diffs = sorted(ev["_arrival_ms"] - float(ev["tick_ms"])
                       for ev in self._raw_events)
        if not diffs:
            return 0.0
        mid = len(diffs) // 2
        if len(diffs) % 2:
            return float(diffs[mid])
        return (diffs[mid - 1] + diffs[mid]) / 2.0

    def probe_events(self) -> list:
        self._poll_probe()
        offset = self._tick_offset()
        out = []
        for ev in self._raw_events:
            item = {k: v for k, v in ev.items() if not k.startswith("_")}
            item["t_ms"] = float(ev["tick_ms"]) + offset
            out.append(item)
        out.sort(key=lambda e: e["t_ms"])
        return out

    def probe_surface(self, timeout_s: float = 60.0):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            self._poll_probe()
            if len(self._surface.get("cam-01", {})) >= 1 \
                    and len(self._surface.get("cam-02", {})) >= 3:
                break
            time.sleep(0.05)
        if not self._surface:
            return None
        out = {"map": self.doc.get("map", "chernarusplus")}
        for cam_id in ("cam-01", "cam-02"):
            rows = self._surface.get(cam_id, {})
            out[cam_id] = [dict(rows[k]) for k in sorted(rows)]
            for row in out[cam_id]:
                row.pop("kind", None)
                row.pop("tick_ms", None)
                row.pop("cam_id", None)
        return out

    def probe_hud_now(self, timeout_s: float = 60.0):
        deadline = time.monotonic() + timeout_s
        seen = len(self._raw_events)
        while time.monotonic() < deadline:
            self._poll_probe()
            hud = [ev for ev in self._raw_events[seen:]
                   if ev["kind"] in ("hud", "frame")]
            if hud:
                ev = hud[-1]
                return {"t_ms": float(ev["tick_ms"]) + self._tick_offset(),
                        "hud_visible": ev["hud_visible"],
                        "quickbar_visible": ev["quickbar_visible"],
                        "hud_flags_mask": ev["hud_flags_mask"],
                        "aux_vis_mask": ev["aux_vis_mask"],
                        "control_disabled": ev["control_disabled"]}
            time.sleep(0.05)
        events = self.probe_events()
        if not events:
            return None
        ev = events[-1]
        return {"t_ms": float(ev["t_ms"]), "hud_visible": ev["hud_visible"],
                "quickbar_visible": ev["quickbar_visible"],
                "hud_flags_mask": ev["hud_flags_mask"],
                "aux_vis_mask": ev["aux_vis_mask"],
                "control_disabled": ev["control_disabled"]}

    def _wait_frame(self, pred, timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            self._poll_probe()
            for ev in self._raw_events:
                if ev["kind"] == "frame" and pred(ev["read"]["cam"]):
                    return True
            time.sleep(0.05)
        return False

    def advance_until_cam_t(self, target_ms: int, timeout_s: float = 60.0) -> None:
        self._wait_frame(
            lambda cam: cam.get("cam_id") == "cam-02"
            and cam.get("playing") == 1 and cam.get("t_ms", 0) >= target_ms,
            timeout_s)

    def advance_until_stopped(self, timeout_s: float = 30.0) -> None:
        # Producto nuevo: al acabar cam-02 no hay frame playing=0, hay
        # suelta (active=0) que la sonda anuncia con kind=hud cam_active=0.
        start_idx = len(self._raw_events)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            self._poll_probe()
            for ev in self._raw_events[start_idx:]:
                if ev["kind"] == "hud" and int(ev.get("cam_active", 1)) == 0:
                    return
                if ev["kind"] == "frame" and \
                        ev["read"]["cam"].get("active") == 0:
                    return
            time.sleep(0.05)

    def sample_for_ms(self, duration_ms: float) -> None:
        deadline = time.monotonic() + float(duration_ms) / 1000.0
        while time.monotonic() < deadline:
            self._poll_probe()
            time.sleep(0.05)
        self._poll_probe()

    def advance_after_cam01(self) -> None:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            self._poll_probe()
            n = sum(1 for ev in self._raw_events
                    if ev["kind"] == "frame"
                    and ev["read"]["cam"].get("cam_id") == "cam-01")
            if n >= 3:
                return
            time.sleep(0.05)

    def control_after_stop(self, stop_op: dict, timeout_s: float = 30.0):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            self._poll_probe()
            offset = self._tick_offset()
            for ev in self._raw_events:
                if ev["kind"] not in ("frame", "hud"):
                    continue  # kind=state no lleva control ni HUD
                t_ms = float(ev["tick_ms"]) + offset
                if t_ms >= float(stop_op["t_req_ms"]) \
                        and not ev["control_disabled"]:
                    hud = {"t_ms": t_ms, "hud_visible": ev["hud_visible"],
                           "quickbar_visible": ev["quickbar_visible"],
                           "hud_flags_mask": ev["hud_flags_mask"],
                           "aux_vis_mask": ev["aux_vis_mask"]}
                    return {"restored": True, "t_ms": t_ms,
                            "method": "mission_iscontrol_disabled",
                            "post_hud": hud}
            time.sleep(0.05)
        return None


# ---------------------------------------------------------------------------
# Escenario §7 (unico para seco y real)
# ---------------------------------------------------------------------------

def _hud4(obj: dict) -> dict:
    return {"hud_visible": bool(obj["hud_visible"]),
            "quickbar_visible": bool(obj["quickbar_visible"]),
            "hud_flags_mask": int(obj["hud_flags_mask"]),
            "aux_vis_mask": int(obj["aux_vis_mask"])}


def _read_envelope(op: dict) -> dict:
    return {"t_ms": float(op["t_req_ms"]), "verb": str(op["verb"]),
            "status": str(op["status"]), "read": op.get("read") or {}}


class Runner:
    def __init__(self, run_dir: Path, peer: Peer):
        self.run_dir = Path(run_dir)
        self.peer = peer
        self.doc = load_base_doc()

    def run(self, manifest: dict) -> dict:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        peer = self.peer
        wait_info = peer.wait_in_world(180.0)
        write_json(self.run_dir / "in_world_wait.json", wait_info)
        if not wait_info.get("ready"):
            # INCONCLUSO tecnico: sin play ni evidencia fabricada.
            write_json(self.run_dir / "manifest.json", manifest)
            verdict = f4_eval().evaluate(self.run_dir)
            write_json(self.run_dir / "verdict.json", verdict)
            return verdict

        surface = peer.probe_surface()
        if surface is not None:
            write_json(self.run_dir / "surface_y.json", surface)
        pre = peer.probe_hud_now()
        pre_hud = None
        if pre is not None:
            pre_hud = {"t_ms": float(pre["t_ms"]), **_hud4(pre)}

        # cam-02 completo, con el negativo busy en mitad del camino.
        cam02_play = peer.play("cam-02")
        cam02_play["t_start_ms"] = float(cam02_play["t_done_ms"])
        write_json(self.run_dir / "cam02_play.json", cam02_play)

        peer.advance_until_cam_t(1500)
        busy = None
        if cam02_play.get("status") == "done":
            before = peer.camera_read()
            attempt = peer.play("cam-01")
            attempt["attempted_cam_id"] = "cam-01"
            attempt.pop("cam_id", None)
            after = peer.camera_read()
            # El intento sale con cam-02 sonando; si la lectura posterior
            # falla en el bridge, se reintenta mientras sigue sonando.
            tries = 0
            while after.get("status") != "done" and tries < 2:
                peer.sample_for_ms(100)
                after = peer.camera_read()
                tries += 1
            busy = {"before_read": _read_envelope(before),
                    "attempt_op": attempt,
                    "after_read": _read_envelope(after)}
            write_json(self.run_dir / "neg_busy.json", busy)
        peer.advance_until_stopped()
        # Tras el fin de cam-02 se sigue muestreando >= 2 s antes de cam-01.
        peer.sample_for_ms(2100)

        # cam-01: pose fija + read posterior.
        cam01_play = peer.play("cam-01")
        peer.advance_after_cam01()
        cam01_read = peer.camera_read()
        write_json(self.run_dir / "cam01_play.json",
                   {"play_op": cam01_play, "read_op": cam01_read})

        # stop y retorno de control/HUD.
        frames0 = [ev for ev in peer.probe_events()
                   if ev.get("kind") == "frame"]
        during = next(
            (ev for ev in frames0
             if ev["read"]["cam"].get("cam_id") == "cam-02"),
            None)
        stop_op = peer.stop()
        restored_info = peer.control_after_stop(stop_op)
        # Tras stop se sigue muestreando >= 2 s antes de cerrar.
        peer.sample_for_ms(2100)

        # bad_args tras el stop, con la camara inactiva.
        before = peer.camera_read()
        attempt = peer.bad_args_play(copy.deepcopy(BAD_ARGS))
        after = peer.camera_read()
        write_jsonl(self.run_dir / "neg_bad_args.jsonl", [{
            "before_read": _read_envelope(before),
            "attempt_op": attempt,
            "after_read": _read_envelope(after),
        }])

        # Evidencia de la sonda, recogida al final: frames, hud y state.
        events = sorted(peer.probe_events(), key=lambda e: float(e["t_ms"]))
        frames = [ev for ev in events if ev.get("kind") == "frame"]
        cam02_samples = [
            {"t_ms": float(ev["t_ms"]), "source": "client_frame_log",
             "frame": int(ev.get("frame", i)), "read": ev["read"]}
            for i, ev in enumerate(frames)
            if ev["read"]["cam"].get("cam_id") == "cam-02"
            and float(ev["t_ms"]) >= float(cam02_play["t_req_ms"])]
        # Primera lectura inactiva tras el fin: linea kind=hud de la sonda.
        first_active_t = cam02_samples[0]["t_ms"] if cam02_samples else None
        if first_active_t is not None:
            for ev in events:
                if ev.get("kind") == "hud" \
                        and int(ev.get("cam_active", 1)) == 0 \
                        and float(ev["t_ms"]) > float(first_active_t):
                    cam02_samples.append({
                        "t_ms": float(ev["t_ms"]),
                        "source": "client_hud_log",
                        "frame": int(ev.get("frame", len(cam02_samples))),
                        "read": {"cam": copy.deepcopy(_ZERO_CAM)}})
                    break
            cam02_samples.sort(key=lambda r: float(r["t_ms"]))
        if cam02_samples:
            write_jsonl(self.run_dir / "cam02_samples.jsonl", cam02_samples)
        hud_samples = []
        for ev in events:
            if ev.get("kind") == "frame":
                hud_samples.append({
                    "t_ms": float(ev["t_ms"]), "cam_active": 1,
                    "cam_id": str(ev["read"]["cam"].get("cam_id", "")),
                    **_hud4(ev),
                    "control_disabled": bool(ev["control_disabled"])})
            elif ev.get("kind") == "hud":
                hud_samples.append({
                    "t_ms": float(ev["t_ms"]),
                    "cam_active": int(ev.get("cam_active", 0)),
                    "cam_id": str(ev.get("cam_id") or ""),
                    **_hud4(ev),
                    "control_disabled": bool(ev["control_disabled"])})
        if hud_samples:
            write_jsonl(self.run_dir / "hud_samples.jsonl", hud_samples)
        view_samples = []
        for ev in events:
            if ev.get("kind") != "state" or not ev.get("view_pos_m") \
                    or not ev.get("view_dir") or not ev.get("player_pos_m"):
                continue
            row = {"t_ms": float(ev["t_ms"]),
                   "view_pos_m": [float(v) for v in ev["view_pos_m"]],
                   "view_dir": [float(v) for v in ev["view_dir"]],
                   "player_pos_m": [float(v) for v in ev["player_pos_m"]],
                   "menu_open": bool(ev.get("menu_open") or False)}
            if ev.get("cam_active") is not None:
                row["cam_active"] = int(ev["cam_active"])
                row["cam_id"] = str(ev.get("cam_id") or "")
            if ev.get("frame") is not None:
                row["frame"] = int(ev["frame"])
            view_samples.append(row)
        if view_samples:
            write_jsonl(self.run_dir / "view_samples.jsonl", view_samples)

        if pre_hud is not None and during is not None \
                and restored_info is not None:
            stop_doc = {
                "pre_play_hud": pre_hud,
                "during_cam_control": {
                    "t_ms": float(during["t_ms"]),
                    "control_disabled": bool(during["control_disabled"])},
                "stop_op": stop_op,
                "control_restored": {
                    "restored": bool(restored_info["restored"]),
                    "t_ms": float(restored_info["t_ms"]),
                    "method": str(restored_info["method"])},
                "post_stop_hud": {
                    "t_ms": float(restored_info["post_hud"]["t_ms"]),
                    **_hud4(restored_info["post_hud"])},
            }
            write_json(self.run_dir / "stop_restore.json", stop_doc)

        write_json(self.run_dir / "manifest.json", manifest)
        verdict = f4_eval().evaluate(self.run_dir)
        write_json(self.run_dir / "verdict.json", verdict)
        return verdict


# ---------------------------------------------------------------------------
# Procedencia (manifest) y modos seco/real
# ---------------------------------------------------------------------------

def git_provenance(repo_root: Path):
    """(git_head, git_dirty) reales; (None, True) si git no responde."""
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


def build_manifest(*, git_head, git_dirty: bool, core_sha: str,
                   qa_sha, dayz_version: str, mod_server: str,
                   mod_client: str, dry: bool) -> dict:
    manifest = {
        "schema": "dsbx-f4-evidence/1",
        "git_head": git_head,
        "git_dirty": bool(git_dirty),
        "build": "diag",
        "dayz_version": dayz_version,
        "pbo_sha256": {"core": core_sha, "qa_probe": qa_sha},
        "mods": {"server": mod_server, "client": mod_client},
        "started_utc": _utc_iso(),
        "t0_ms": 0.0,
        "t0_wall": _wall_hhmmss_mmm(),
    }
    if dry:
        # Corrida seca: procedencia sintetica declarada (ver LEEME_f4.md).
        manifest["dry"] = True
    return manifest


EXPANSION_MODS = ("1559212036", "2545327648", "2291785308",
                  "2793893086", "2792982069")  # qa/live/LEEME_f3.md:10-12


def run_dry(out_dir: Path, *, peer_factory=None) -> dict:
    """Corrida completa sin DayZ: peer falso, evidencia y verdict.json."""
    out_dir = Path(out_dir)
    doc = load_base_doc()
    head, _dirty = git_provenance(REPO_ROOT)
    manifest = build_manifest(
        git_head=head or "0" * 40, git_dirty=False,
        core_sha=sha256_file(REPO_ROOT / "DayZSandbox" / "config.cpp"),
        qa_sha=sha256_file(
            QA_DIR / "probe" / "DayZSandbox_QA_F4" / "config.cpp"),
        dayz_version="dry-sin-dayz",
        mod_server="@DayZSandbox;@DayZSandbox_Expansion",
        mod_client="@DayZSandbox;@DayZSandbox_Expansion;@DayZSandbox_QA_F4",
        dry=True)
    peer = peer_factory() if peer_factory is not None else FakePeer(doc)
    try:
        return Runner(out_dir, peer).run(manifest)
    finally:
        peer.close()


def _server_ctl(args: list, timeout_s: float = 300.0) -> list:
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-File", str(args[0])] + [str(a) for a in args[1:]]
    out = subprocess.run(cmd, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=timeout_s)
    if out.returncode != 0:
        raise RuntimeError("f2p_server_ctl rc=%s: %s"
                           % (out.returncode, (out.stderr or out.stdout)[:500]))
    found = []
    for line in (out.stdout or "").splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and "pid" in data:
            found.append(data)
    return found


def run_real(args) -> dict:
    out_dir = Path(args.out)
    work = Path(args.work_root)
    work.mkdir(parents=True, exist_ok=True)
    doc = load_base_doc()
    ctl = Path(args.server_ctl)
    state = {"server": {"pid": 0, "start_time": ""},
             "client": {"pid": 0, "start_time": ""}}

    def _write_pids():
        (work / "f4_pids_final.json").write_text(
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
            # El ctl emite primero el servidor y despues el cliente.
            state["server"] = {"pid": int(found[0].get("pid") or 0),
                               "start_time": str(found[0].get("start_time") or "")}
            if len(found) > 1:
                state["client"] = {
                    "pid": int(found[1].get("pid") or 0),
                    "start_time": str(found[1].get("start_time") or "")}
        _write_pids()
        return found

    head = args.git_head
    dirty = bool(args.git_dirty)
    if not head:
        head, dirty = git_provenance(REPO_ROOT)
    manifest = build_manifest(
        git_head=head or "0" * 40, git_dirty=dirty,
        core_sha=sha256_file(Path(args.core_pbo)),
        qa_sha=sha256_file(Path(args.qa_pbo)) if args.qa_pbo else None,
        dayz_version=args.dayz_version or "DayZDiag",
        mod_server=args.mod_server, mod_client=args.mod_client, dry=False)

    peer = RealPeer(work_dir=work / "backend", server_profile=args.server_profile,
                    client_profile=args.client_profile, doc=doc)
    peer.start()  # backend+tap+dsbx_peer.json antes de arrancar DayZ
    try:
        place_player_spawn(work / "mission" / "mpmissions"
                           / "dayzOffline.chernarusplus" / "init.c")
        _ctl("start")
        return Runner(out_dir, peer).run(manifest)
    finally:
        peer.close()
        try:
            _ctl("stop")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Runner de la partida F4 (§7).")
    p.add_argument("--dry", action="store_true", help="peer falso, sin DayZ")
    p.add_argument("--real", action="store_true", help="DayZDiag real")
    p.add_argument("--out", required=True, help="carpeta de evidencia (nueva)")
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
        verdict = run_dry(Path(args.out))
    else:
        if not args.work_root:
            args.work_root = str(Path(args.out).parent / "f4-work")
        verdict = run_real(args)
    print(json.dumps({"verdict": verdict["verdict"],
                      "exit_code": verdict["exit_code"],
                      "criteria": {k: v["verdict"]
                                   for k, v in verdict["criteria"].items()}},
                     ensure_ascii=False, sort_keys=True))
    return int(verdict["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())


