#!/usr/bin/env python3
"""Runner de la partida de camara libre FC1-FC5 y neg_busy sin persona.

Calca `qa/live/f4_partida.py`: un escenario unico habla con un `Peer`
abstracto; en `--dry` un peer falso en proceso simula la camara libre
(cinematica propia, reloj virtual de 100 ms) y en `--real` el backend
del producto corre en proceso tras el tap (`qa/live/f2p_tap.py`), la
camara se arranca/lee/reproduce por `/api/camera/*` con la credencial
humana y las teclas las pulsa la sonda `DayZSandbox_QA_FC` con
SyncedOverride (ordenes en `$profile:dsbx_qa_fc.txt`, lineas
`[DSBX_FC]`/`[DSBX_FC_ORDER]` en el script log del cliente). La
evidencia es la del contrato congelado `qa/FC_EVIDENCIA.md` y la juzga
`qa/fc_eval.py` -> `verdict.json`. La `instruccion` de cada paso dice
lo que hizo la sonda, que sustituye a la persona.

FC3 sin raton: se reproduce por la API una camara fija que mira a
-40 grados (`cam-08` en el documento del runner), se entra en libre
desde ella (D4: Free empieza en la pose de camara activa) y se mantiene
W. FC4 rapido mantiene W 0,7 s a 320 m/s (~224 m desde la aparicion,
dentro del mapa); FC1 usa 4 pulsaciones de "mas rapido" (80 m/s) para
los ~50 m y los ~200 m. Si un paso pierde el foco de la ventana, se
repite una vez y se anota `focus_repeats` en su fichero.

Solo biblioteca estandar en los imports estaticos (gate
`qa/tests/test_stdlib_only.py`); los modulos del producto y de `qa` se
cargan por ruta con `importlib`.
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


_FC_EVAL = None


def fc_eval():
    global _FC_EVAL
    if _FC_EVAL is None:
        _FC_EVAL = _load_file_module("fc_eval_runner", QA_DIR / "fc_eval.py")
    return _FC_EVAL


DOC_ID = "d-7c19e2a4"  # fixtures/escena-basica-cine.json:3
STEP_MS = 100
GLOBAL_BUDGET_S = 50 * 60

# Aparicion fijada por place_player_spawn (como f4_partida.py): campo
# abierto y alto junto a la escena.
PLAYER_SPAWN_XZ = (6130.0, 7660.0)
_SPAWN_CALL = 'CreatePlayer( identity, characterName, pos, 0, "NONE" )'
FAKE_GROUND_M = 148.0
PLAYER_POS_M = [6130.0, FAKE_GROUND_M, 7660.0]

ACT_FORWARD = "UADsbxFcForward"
ACT_BACK = "UADsbxFcBack"
ACT_LEFT = "UADsbxFcLeft"
ACT_RIGHT = "UADsbxFcRight"
ACT_UP = "UADsbxFcUp"
ACT_DOWN = "UADsbxFcDown"
ACT_FASTER = "UADsbxFcFaster"
ACT_SLOWER = "UADsbxFcSlower"
ACT_MARK = "UADsbxFcMark"
ACT_EXIT = "UADsbxFcExit"

FC3_CAM_ID = "cam-08"
FC1_CAM_ID = "cam-09"
# Camara fija de FC3: sobre la aparicion, mirando a -40 grados.
FC3_KEY = {"t": 0, "x": 6130.0, "y": 12.0, "z": 7660.0, "yaw": 0,
           "pitch": -40, "fov": 70, "focus": 10}
FC1_PLACEHOLDER_KEY = {"t": 0, "x": 6130.0, "y": 12.0, "z": 7660.0,
                       "yaw": 0, "pitch": 0, "fov": 70, "focus": 10}

# Guion de pasos de la sonda (duraciones en ms del arnes).
FC2_PLAN = ((ACT_UP, 4000), (ACT_FORWARD, 4000), (ACT_BACK, 4000),
            (ACT_RIGHT, 4000), (ACT_LEFT, 4000), (ACT_DOWN, 4000))
FC4_FAST_HOLD_MS = 700
FC4_SLOW_HOLD_MS = 2500
FC1_PRE_POW_PULSES = 4
FC1_BEFORE_HOLD_MS = 800
FC1_AFTER_HOLD_MS = 3000
FC3_HOLD_MS = 3000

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


def load_base_doc() -> dict:
    return json.loads((FIXTURES / "escena-basica-cine.json").read_text(encoding="utf-8"))


def load_fc_doc() -> dict:
    """Documento del runner: la fixture mas cam-08 (fija, -40 grados)
    y cam-09 (una clave que el runner reescribe con la marca por D7)."""
    doc = load_base_doc()
    cams = doc.setdefault("cameras", [])
    ids = {c.get("id") for c in cams if isinstance(c, dict)}
    if FC3_CAM_ID not in ids:
        cams.append({"id": FC3_CAM_ID, "name": "FC3 fija mirando abajo",
                     "keys": [copy.deepcopy(FC3_KEY)]})
    if FC1_CAM_ID not in ids:
        cams.append({"id": FC1_CAM_ID, "name": "FC1 marca",
                     "keys": [copy.deepcopy(FC1_PLACEHOLDER_KEY)]})
    return doc


def wire_args(doc: dict, cam_id: str) -> dict:
    """Args de cable de camera.play (todas las claves) de una camara."""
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


def mark_to_key_and_args(mark_entry) -> tuple:
    """Marca de cable [seq,x,y,z,yaw,pitch,fov,ground] (mm/mdeg) ->
    (clave de documento, args de cable de una clave) por D7:
    y del documento = (y_mm - ground_mm) / 1000."""
    _seq, mx, my, mz, myaw, mpitch, mfov, mground = [int(v) for v in mark_entry]
    y_rel_m = (my - mground) / 1000.0
    key = {"t": 0, "x": mx / 1000.0, "y": y_rel_m, "z": mz / 1000.0,
           "yaw": (myaw % 360000) / 1000.0, "pitch": mpitch / 1000.0,
           "fov": mfov / 1000.0, "focus": 10.0}
    args = {"f2": 1, "cam_id": FC1_CAM_ID, "c_t_ms": [0],
            "c_x_mm": [mx], "c_y_mm": [my - mground], "c_z_mm": [mz],
            "c_yaw_mdeg": [myaw % 360000], "c_pitch_mdeg": [mpitch],
            "c_fov_mdeg": [mfov], "c_focus_mm": [10000]}
    return key, args


def place_player_spawn(init_c: Path) -> None:
    """Fija la aparicion en la COPIA de la mision de esta partida."""
    text = init_c.read_bytes().decode("utf-8")
    if text.count(_SPAWN_CALL) != 1:
        raise RuntimeError("init.c sin la llamada esperada a CreatePlayer")
    x, z = PLAYER_SPAWN_XZ
    point = "Vector(%.1f, GetGame().SurfaceY(%.1f, %.1f), %.1f)" % (x, x, z, z)
    init_c.write_bytes(text.replace(
        _SPAWN_CALL, _SPAWN_CALL.replace(" pos,", " %s," % point)).encode("utf-8"))


# ---------------------------------------------------------------------------
# Peer abstracto
# ---------------------------------------------------------------------------

class Peer:
    name = "abstract"

    def now_ms(self) -> float:
        raise NotImplementedError

    def wait_in_world(self, timeout_s: float = 180.0) -> dict:
        return {"ready": True, "reason": None, "state_line_seen": True,
                "stable_ms": 10000.0, "max_gap_ms": 0.0,
                "waited_ms": 0.0, "source": "peer_default"}

    def probe_hud_now(self, timeout_s: float = 30.0):
        return None

    def probe_events(self) -> list:
        return []

    def free_op(self) -> dict:
        raise NotImplementedError

    def camera_read(self) -> dict:
        raise NotImplementedError

    def stop(self) -> dict:
        raise NotImplementedError

    def play_path(self, cam_id: str) -> dict:
        raise NotImplementedError

    def play_key(self, cam_id: str, args: dict) -> dict:
        raise NotImplementedError

    def set_mark_camera(self, mark_entry) -> dict:
        raise NotImplementedError

    def key_press(self, action: str) -> dict:
        raise NotImplementedError

    def key_pulses(self, action: str, count: int) -> dict:
        raise NotImplementedError

    def hold(self, action: str, duration_ms: float) -> None:
        raise NotImplementedError

    def sample_for_ms(self, duration_ms: float) -> None:
        pass

    def focus_lost_between(self, t0_ms: float, t1_ms: float) -> bool:
        return False

    def ensure_focus(self) -> bool:
        return True

    def close(self) -> None:
        pass


_ZERO_CAM = {"active": 0, "playing": 0, "mode": "", "cam_id": "",
             "t_ms": 0, "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0],
             "ground_mm": 0, "mark_seq": 0, "marks": []}


# ---------------------------------------------------------------------------
# Peer falso (modo --dry): camara libre simulada, reloj virtual
# ---------------------------------------------------------------------------

class FakePeer(Peer):
    """Simula DSBX_CamClient: camino cam-02, libre con LocalValue por
    accion mantenida, LocalPress de un frame para Mark/Faster/Slower/
    Exit, tope de suelo SurfaceY+0,3 y marcas. Los `faults` rompen un
    criterio cada uno en el propio peer."""

    name = "fake"

    def __init__(self, doc=None, faults=None):
        self.doc = doc if doc is not None else load_fc_doc()
        self.faults = dict(faults or {})
        self._now = 0.0
        self._op_n = 0
        self._frame = 0
        self._events: list[dict] = []
        self._mode = ""
        self._active = False
        self._playing = False
        self._cam_id = ""
        self._path_keys = None
        self._path_start = 0.0
        self._path_dur = 0
        self._static_pose = None
        self._free_pos = [PLAYER_POS_M[0], PLAYER_POS_M[1] + 1.7, PLAYER_POS_M[2]]
        self._free_yaw = 0.0
        self._free_pitch = 0.0
        self._free_fov = 70.0
        self._free_pow = 0
        self._marks: list = []
        self._mark_seq = 0
        self._hint_left_ms = 0.0
        self._hold_action = None
        self._fc1_args = None

    def now_ms(self) -> float:
        return float(self._now)

    def _next_op(self) -> str:
        self._op_n += 1
        return "rd-%d" % self._op_n

    # -- estado ---------------------------------------------------------
    def _path_pose(self):
        keys = self._path_keys
        cam_t = int(self._now - self._path_start)
        pts = []
        for k in keys:
            pts.append((float(k[1]) / 1000.0, FAKE_GROUND_M + float(k[2]) / 1000.0,
                        float(k[3]) / 1000.0, float(k[4]) / 1000.0,
                        float(k[5]) / 1000.0, float(k[6]) / 1000.0, int(k[0])))
        if cam_t <= pts[0][6]:
            p = pts[0]
        elif cam_t >= pts[-1][6]:
            p = pts[-1]
        else:
            i = 0
            while not (pts[i][6] <= cam_t < pts[i + 1][6]):
                i += 1
            u = (cam_t - pts[i][6]) / float(pts[i + 1][6] - pts[i][6])
            a, b = pts[i], pts[i + 1]
            p = tuple(a[j] + (b[j] - a[j]) * u for j in range(6)) + (cam_t,)
        return [round(p[0] * 1000), round(p[1] * 1000), round(p[2] * 1000),
                round(p[3] * 1000) % 360000, round(p[4] * 1000),
                round(p[5] * 1000)]

    def _state(self) -> dict:
        if not self._active:
            cam = copy.deepcopy(_ZERO_CAM)
            cam["mark_seq"] = self._mark_seq
            cam["marks"] = copy.deepcopy(self._marks)
            return cam
        if self._mode == "free":
            pose = [round(self._free_pos[0] * 1000), round(self._free_pos[1] * 1000),
                    round(self._free_pos[2] * 1000),
                    round(self._free_yaw * 1000) % 360000,
                    round(self._free_pitch * 1000), round(self._free_fov * 1000)]
            ground = round(FAKE_GROUND_M * 1000)
        elif self._playing:
            pose = self._path_pose()
            ground = round(FAKE_GROUND_M * 1000)
        else:
            pose = list(self._static_pose)
            ground = round(FAKE_GROUND_M * 1000)
        return {"active": 1, "playing": 1 if self._playing else 0,
                "mode": self._mode, "cam_id": self._cam_id,
                "t_ms": int(self._now - self._path_start) if self._playing else 0,
                "dur_ms": int(self._path_dur) if self._playing else 0,
                "pose": pose, "ground_mm": ground,
                "mark_seq": self._mark_seq, "marks": copy.deepcopy(self._marks)}

    def _hud_fields(self) -> dict:
        if self._active:
            visible = bool(self.faults.get("fc5_hud_visible"))
            return {"hud_visible": visible, "quickbar_visible": visible,
                    "hud_flags_mask": 391, "aux_vis_mask": 0,
                    "control_disabled": True}
        return {"hud_visible": True, "quickbar_visible": True,
                "hud_flags_mask": 0, "aux_vis_mask": 127,
                "control_disabled": False}

    def _player_pos(self) -> list:
        pos = list(PLAYER_POS_M)
        if self.faults.get("fc2_player_drift_m") and self._mode == "free":
            # Deriva progresiva durante el libre: el cuerpo se va moviendo.
            frac = min(1.0, getattr(self, "_free_move_s", 0.0) / 10.0)
            pos[2] += float(self.faults["fc2_player_drift_m"]) * frac
        return pos

    def _emit(self, kind: str) -> None:
        state = self._state()
        hud = self._hud_fields()
        self._frame += 1
        view = [float(v) / 1000.0 for v in state["pose"][:3]] if state["active"] \
            else [PLAYER_POS_M[0], PLAYER_POS_M[1] + 1.7, PLAYER_POS_M[2]]
        ev = {"kind": kind, "t_ms": float(self._now), "tick_ms": int(self._now),
              "frame": self._frame, "source": "client_frame_log",
              "hud_visible": hud["hud_visible"],
              "quickbar_visible": hud["quickbar_visible"],
              "hud_flags_mask": hud["hud_flags_mask"],
              "aux_vis_mask": hud["aux_vis_mask"],
              "control_disabled": hud["control_disabled"],
              "cam_active": int(state["active"]),
              "mode": state["mode"], "cam_id": state["cam_id"],
              "free_pow": int(self._free_pow) if self._mode == "free" else 0,
              "mark_hint_visible": bool(self._hint_left_ms > 0),
              "focus": True, "menu_open": False,
              "view_pos_m": view, "player_pos_m": self._player_pos()}
        if kind in ("frame", "state"):
            ev["read"] = {"cam": state}
        if kind == "state":
            ev.update({"player_alive": True, "loading": False, "in_world": True})
        self._events.append(ev)

    def _apply_hold(self, dt_s: float) -> None:
        if self._mode != "free" or not self._hold_action:
            return
        self._free_move_s = getattr(self, "_free_move_s", 0.0) + dt_s
        speed = 5.0 * (2.0 ** self._free_pow)
        yr = math.radians(self._free_yaw)
        fwd = (math.sin(yr), math.cos(yr))
        right = (math.cos(yr), -math.sin(yr))
        act = self._hold_action
        if act == ACT_FORWARD:
            self._free_pos[0] += fwd[0] * speed * dt_s
            self._free_pos[2] += fwd[1] * speed * dt_s
            if self.faults.get("fc3_sink"):
                self._free_pos[1] -= speed * dt_s * 0.5
        elif act == ACT_BACK:
            self._free_pos[0] -= fwd[0] * speed * dt_s
            self._free_pos[2] -= fwd[1] * speed * dt_s
        elif act == ACT_RIGHT:
            self._free_pos[0] += right[0] * speed * dt_s
            self._free_pos[2] += right[1] * speed * dt_s
        elif act == ACT_LEFT:
            self._free_pos[0] -= right[0] * speed * dt_s
            self._free_pos[2] -= right[1] * speed * dt_s
        elif act == ACT_UP:
            self._free_pos[1] += speed * dt_s
        elif act == ACT_DOWN:
            self._free_pos[1] -= speed * dt_s
        if self._free_pos[1] < FAKE_GROUND_M + 0.3:
            self._free_pos[1] = FAKE_GROUND_M + 0.3

    def _step(self, ms: int = STEP_MS) -> None:
        self._now += float(ms)
        if self._hint_left_ms > 0:
            self._hint_left_ms -= float(ms)
        if self._playing and int(self._now - self._path_start) >= self._path_dur:
            self._active = False
            self._playing = False
            self._mode = ""
            self._cam_id = ""
            self._emit("hud")
            self._emit("state")
            return
        self._apply_hold(float(ms) / 1000.0)
        self._emit("frame" if self._active else "hud")
        self._emit("state")

    def sample_for_ms(self, duration_ms: float) -> None:
        end = float(self._now) + float(duration_ms)
        while float(self._now) < end:
            self._step(STEP_MS)

    def wait_in_world(self, timeout_s: float = 180.0) -> dict:
        for _i in range(101):
            self._emit("state")
            self._emit("hud" if not self._active else "frame")
            self._now += float(STEP_MS)
        return {"ready": True, "reason": None, "state_line_seen": True,
                "stable_ms": 10000.0, "max_gap_ms": 0.0,
                "waited_ms": 10100.0, "source": "fake_state"}

    def probe_hud_now(self, timeout_s: float = 30.0):
        hud = self._hud_fields()
        return {"t_ms": float(self._now), **hud}

    def probe_events(self) -> list:
        return copy.deepcopy(self._events)

    # -- verbos de camara -------------------------------------------------
    def _op(self, verb: str, status: str = "done", reason=None, read=None) -> dict:
        t = float(self._now)
        return {"t_req_ms": t, "t_done_ms": t, "op_id": self._next_op(),
                "verb": verb, "status": status, "reason": reason,
                "read": {"cam": self._state()} if read is None else read}

    def free_op(self) -> dict:
        if self._playing and not self.faults.get("busy_accepts"):
            return self._op("camera.free", "rejected", "busy", {})
        if self._active and self._mode == "path" and not self._playing:
            pose = self._state()["pose"]
            self._free_pos = [float(v) / 1000.0 for v in pose[:3]]
            self._free_yaw = float(pose[3]) / 1000.0
            self._free_pitch = float(pose[4]) / 1000.0
            self._free_fov = float(pose[5]) / 1000.0
        elif not self._active:
            self._free_pos = [PLAYER_POS_M[0], PLAYER_POS_M[1] + 1.7, PLAYER_POS_M[2]]
            self._free_yaw = 0.0
            self._free_pitch = 0.0
            self._free_fov = 70.0
        self._active = True
        self._playing = False
        self._mode = "free"
        self._cam_id = ""
        self._free_pow = 0
        self._emit("frame")
        return self._op("camera.free")

    def camera_read(self) -> dict:
        return self._op("camera.read")

    def stop(self) -> dict:
        self._active = False
        self._playing = False
        self._mode = ""
        self._cam_id = ""
        self._hold_action = None
        self._emit("hud")
        return self._op("camera.stop", read={"cam": self._state()})

    def play_path(self, cam_id: str) -> dict:
        args = wire_args(self.doc, cam_id)
        cols = [args[name] for name in _PLAY_ARRAYS]
        self._path_keys = [tuple(c[i] for c in cols) for i in range(len(cols[0]))]
        self._path_dur = int(self._path_keys[-1][0])
        self._path_start = float(self._now)
        self._active = True
        self._playing = self._path_dur > 0
        self._mode = "path"
        self._cam_id = cam_id
        self._emit("frame")
        op = self._op("camera.play")
        op["cam_id"] = cam_id
        op["args"] = args
        return op

    def play_key(self, cam_id: str, args: dict) -> dict:
        if cam_id == FC1_CAM_ID and self._fc1_args is not None:
            args = self._fc1_args
        x = float(args["c_x_mm"][0]) / 1000.0
        y = FAKE_GROUND_M + float(args["c_y_mm"][0]) / 1000.0
        if cam_id == FC1_CAM_ID and self.faults.get("fc1_mark_pose_offset_mm"):
            x += float(self.faults["fc1_mark_pose_offset_mm"]) / 1000.0
        pose = [round(x * 1000), round(y * 1000), int(args["c_z_mm"][0]),
                int(args["c_yaw_mdeg"][0]) % 360000,
                int(args["c_pitch_mdeg"][0]), int(args["c_fov_mdeg"][0])]
        self._active = True
        self._playing = False
        self._mode = "path"
        self._cam_id = cam_id
        self._static_pose = pose
        self._emit("frame")
        op = self._op("camera.play")
        op["cam_id"] = cam_id
        op["args"] = copy.deepcopy(args)
        return op

    def set_mark_camera(self, mark_entry) -> dict:
        _key, args = mark_to_key_and_args(mark_entry)
        self._fc1_args = copy.deepcopy(args)
        return args

    # -- teclas -------------------------------------------------------------
    def _press_effect(self, action: str) -> None:
        if self._mode != "free":
            return
        if action == ACT_MARK:
            self._mark_seq += 1
            pose = self._state()["pose"]
            self._marks.append([self._mark_seq] + list(pose)
                               + [round(FAKE_GROUND_M * 1000)])
            if len(self._marks) > 32:
                self._marks = self._marks[-32:]
            self._hint_left_ms = 1500.0
        elif action == ACT_FASTER:
            cap = 5 if self.faults.get("fc4_fast_pow_cap") else 6
            self._free_pow = min(cap, self._free_pow + 1)
        elif action == ACT_SLOWER:
            self._free_pow = max(-3, self._free_pow - 1)
        elif action == ACT_EXIT:
            self._active = False
            self._playing = False
            self._mode = ""
            self._cam_id = ""
            self._hold_action = None
            self._hint_left_ms = 0.0  # Stop() del producto oculta el aviso

    def key_press(self, action: str) -> dict:
        t_key = float(self._now)
        self._press_effect(action)
        self._step(STEP_MS)
        return {"t_key_ms": t_key, "pulses_done": 1}

    def key_pulses(self, action: str, count: int) -> dict:
        t_key = float(self._now)
        for _i in range(int(count)):
            self._press_effect(action)
            self._step(STEP_MS)   # frame con la accion ya leida
            self._step(STEP_MS)   # frame sin la accion entre pulsaciones
        return {"t_key_ms": t_key, "pulses_done": int(count)}

    def hold(self, action: str, duration_ms: float) -> None:
        self._hold_action = action
        self.sample_for_ms(float(duration_ms))
        self._hold_action = None
        self._step(STEP_MS)


# ---------------------------------------------------------------------------
# Lector de lineas de la sonda FC (formato exacto de DSBX_QA_FC_Probe.c)
# ---------------------------------------------------------------------------

_FRAME_RE = re.compile(
    r"\[DSBX_FC\] kind=frame frame=(?P<frame>\d+) tick_ms=(?P<tick>\d+) "
    r"read=(?P<read>\{.*\}) hud_mask=(?P<hmask>\d+) aux_mask=(?P<amask>\d+) "
    r"hud_vis=(?P<hvis>\d) qb_vis=(?P<qvis>\d) ctrl=(?P<ctrl>\d) "
    r"ctrl_mode=(?P<cmode>-?\d+) excl_menu=(?P<excl>\d) cam_id=(?P<cam>\S*) "
    r"free_pow=(?P<pow>-?\d+) hint=(?P<hint>\d) focus=(?P<focus>\d)"
    r"(?: view=(?P<view>[-+\d.,eE]+))?(?: ppos=(?P<ppos>[-+\d.,eE]+))?"
    r" menu_open=(?P<menu>\d) menu_id=(?P<mid>-?\d+)")
_HUD_RE = re.compile(
    r"\[DSBX_FC\] kind=hud frame=(?P<frame>\d+) tick_ms=(?P<tick>\d+) "
    r"hud_mask=(?P<hmask>\d+) aux_mask=(?P<amask>\d+) hud_vis=(?P<hvis>\d) "
    r"qb_vis=(?P<qvis>\d) ctrl=(?P<ctrl>\d) ctrl_mode=(?P<cmode>-?\d+) "
    r"excl_menu=(?P<excl>\d) cam_active=(?P<active>\d) cam_id=(?P<cam>\S*) "
    r"free_pow=(?P<pow>-?\d+) hint=(?P<hint>\d) focus=(?P<focus>\d)"
    r"(?: view=(?P<view>[-+\d.,eE]+))?(?: ppos=(?P<ppos>[-+\d.,eE]+))?"
    r" menu_open=(?P<menu>\d) menu_id=(?P<mid>-?\d+)")
_STATE_RE = re.compile(
    r"\[DSBX_FC\] kind=state frame=(?P<frame>\d+) tick_ms=(?P<tick>\d+) "
    r"player_alive=(?P<alive>\d) loading=(?P<loading>\d) in_world=(?P<inworld>\d) "
    r"focus=(?P<focus>\d) menu_open=(?P<menu>\d) menu_id=(?P<mid>-?\d+)"
    r"(?: view=(?P<view>[-+\d.,eE]+) vdir=(?P<vdir>[-+\d.,eE]+)"
    r"(?: ppos=(?P<ppos>[-+\d.,eE]+))?)?")
_ORDER_RE = re.compile(
    r"\[DSBX_FC_ORDER\] tick_ms=(?P<tick>\d+) seq=(?P<seq>\d+) "
    r"verb=(?P<verb>\S+) action=(?P<action>\S+) phase=(?P<phase>\S+) "
    r"done=(?P<done>\d) ok=(?P<ok>\d) pdone=(?P<pdone>\d+) focus=(?P<focus>\d)")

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


def _vec(txt):
    if not txt:
        return None
    try:
        vals = [float(v) for v in txt.split(",")]
    except ValueError:
        return None
    return vals if len(vals) == 3 else None


def parse_probe_line(line: str):
    """Una linea [DSBX_FC]/[DSBX_FC_ORDER] del script log -> evento o None."""
    m = _ORDER_RE.search(line)
    if m:
        return {"kind": "order", "tick_ms": int(m.group("tick")),
                "seq": int(m.group("seq")), "verb": m.group("verb"),
                "action": m.group("action"), "phase": m.group("phase"),
                "done": m.group("done") == "1", "ok": m.group("ok") == "1",
                "pulses_done": int(m.group("pdone")),
                "focus": m.group("focus") == "1"}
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
                "control_mode": int(m.group("cmode")),
                "input_exclude_menu": m.group("excl") == "1",
                "cam_active": int(read["cam"]["active"]),
                "mode": read["cam"]["mode"], "cam_id": m.group("cam"),
                "free_pow": int(m.group("pow")),
                "mark_hint_visible": m.group("hint") == "1",
                "focus": m.group("focus") == "1",
                "view_pos_m": _vec(m.group("view")),
                "player_pos_m": _vec(m.group("ppos")),
                "menu_open": m.group("menu") == "1"}
    m = _HUD_RE.search(line)
    if m:
        hmask = int(m.group("hmask"))
        return {"kind": "hud", "tick_ms": int(m.group("tick")),
                "frame": int(m.group("frame")), "source": "client_hud_log",
                "hud_visible": hud_visible_from_mask(hmask),
                "quickbar_visible": quickbar_visible_from_mask(hmask),
                "hud_flags_mask": hmask,
                "aux_vis_mask": int(m.group("amask")),
                "control_disabled": m.group("ctrl") == "1",
                "control_mode": int(m.group("cmode")),
                "input_exclude_menu": m.group("excl") == "1",
                "cam_active": int(m.group("active")), "mode": "",
                "cam_id": m.group("cam"),
                "free_pow": int(m.group("pow")),
                "mark_hint_visible": m.group("hint") == "1",
                "focus": m.group("focus") == "1",
                "view_pos_m": _vec(m.group("view")),
                "player_pos_m": _vec(m.group("ppos")),
                "menu_open": m.group("menu") == "1"}
    m = _STATE_RE.search(line)
    if m:
        return {"kind": "state", "tick_ms": int(m.group("tick")),
                "frame": int(m.group("frame")),
                "player_alive": m.group("alive") == "1",
                "loading": m.group("loading") == "1",
                "in_world": m.group("inworld") == "1",
                "focus": m.group("focus") == "1",
                "menu_open": m.group("menu") == "1",
                "menu_id": int(m.group("mid")),
                "view_pos_m": _vec(m.group("view")),
                "view_dir": _vec(m.group("vdir")),
                "player_pos_m": _vec(m.group("ppos"))}
    return None


# ---------------------------------------------------------------------------
# Peer real: backend en proceso + tap + sonda FC en el script log
# ---------------------------------------------------------------------------

class RealPeer(Peer):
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
        self._orders: list[dict] = []
        self._log_offsets: dict[str, int] = {}
        self._key_seq = 0
        self._scene_rev = 1
        self._front_log: list[tuple[float, bool]] = []
        self.client_pid = 0
        self._stale_logs = {q.name for q in Path(client_profile).glob(
            "script_*.log")} if client_profile else set()
        if client_profile:
            # Una orden de la partida anterior se ejecutaria al entrar y dejaria por vistas las nuevas, que empiezan en 1
            # (partida del 2026-12-03 19:17).
            (Path(client_profile) / "dsbx_qa_fc.txt").unlink(missing_ok=True)

    def now_ms(self) -> float:
        return (time.monotonic() - self._t0) * 1000.0

    def start(self):
        server_mod = _app_module("app.backend.server")
        store_mod = _app_module("app.backend.store")
        tap_mod = _load_file_module("f2p_tap_fc", QA_DIR / "live" / "f2p_tap.py")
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
        f2p = _load_file_module("f2p_partida_fc", QA_DIR / "live" / "f2p_partida.py")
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

    # -- foco de la ventana --------------------------------------------------
    # El foco de verdad es el de Windows. HasGameFocus() de la sonda vale 1 hasta en la pantalla de carga: en la partida del
    # 2026-12-03 20:00 la ventana no estuvo delante hasta el segundo 60 y las teclas de FC3, FC1 y FC2 no llegaron.
    def _window(self):
        import ctypes
        user32 = ctypes.windll.user32
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def _cb(hwnd, _lp):
            pid = ctypes.c_ulong(0)
            user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
            if int(pid.value) == int(self.client_pid) and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
                found.append(int(hwnd))
                return False
            return True

        user32.EnumWindows(_cb, 0)
        return found[0] if found else None

    def is_front(self) -> bool:
        import ctypes
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        hwnd = self._window() if self.client_pid else None
        return bool(hwnd) and int(user32.GetForegroundWindow() or 0) == hwnd

    def bring_to_front(self, timeout_s: float = 5.0) -> bool:
        """Trae al frente la ventana del cliente propio; True solo si Windows dice que esta delante."""
        import ctypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        deadline = time.monotonic() + timeout_s
        while not self.is_front():
            hwnd = self._window() if self.client_pid else None
            if time.monotonic() >= deadline or not hwnd:
                return False
            fg = user32.GetForegroundWindow()
            mine = int(kernel32.GetCurrentThreadId())
            other = int(user32.GetWindowThreadProcessId(ctypes.c_void_p(fg), None)) if fg else 0
            attached = bool(other and other != mine and user32.AttachThreadInput(mine, other, True))
            user32.ShowWindow(ctypes.c_void_p(hwnd), 5)
            user32.BringWindowToTop(ctypes.c_void_p(hwnd))
            user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
            user32.SetFocus(ctypes.c_void_p(hwnd))
            if attached:
                user32.AttachThreadInput(mine, other, False)
            time.sleep(0.2)
        return True

    def ensure_focus(self) -> bool:
        if not self.bring_to_front():
            raise RuntimeError("la ventana del juego no queda delante: las teclas no llegarian")
        return True

    def focus_lost_between(self, t0_ms: float, t1_ms: float) -> bool:
        return any(float(t0_ms) <= t <= float(t1_ms) and not front for t, front in self._front_log)

    # -- HTTP al backend (credencial humana) ----------------------------------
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

    def free_op(self) -> dict:
        return self._camera_op("/api/camera/free", {}, "camera.free")

    def camera_read(self) -> dict:
        return self._camera_op("/api/camera/read", {}, "camera.read")

    def stop(self) -> dict:
        return self._camera_op("/api/camera/stop", {}, "camera.stop")

    def play_path(self, cam_id: str) -> dict:
        op = self._camera_op("/api/camera/play",
                             {"doc_id": DOC_ID, "cam_id": cam_id}, "camera.play")
        op["cam_id"] = cam_id
        try:
            op["args"] = wire_args(self.doc, cam_id)
        except KeyError:
            pass
        return op

    def play_key(self, cam_id: str, args: dict) -> dict:
        op = self._camera_op("/api/camera/play",
                             {"doc_id": DOC_ID, "cam_id": cam_id, "key": 0},
                             "camera.play")
        op["cam_id"] = cam_id
        op["args"] = copy.deepcopy(args)
        return op

    def set_mark_camera(self, mark_entry) -> dict:
        key, args = mark_to_key_and_args(mark_entry)
        status, obj = self._http("POST", "/api/scene/ops", {
            "doc_id": DOC_ID, "request_id": secrets.token_hex(8),
            "base_rev": int(self._scene_rev), "label": "FC1 marca",
            "ops": [{"name": "camera.set", "target": FC1_CAM_ID,
                     "args": {"keys": [key]}}]})
        if status != 200 or not (isinstance(obj, dict) and obj.get("ok")):
            raise RuntimeError("camera.set de cam-09 fallo: %s %s" % (status, obj))
        if isinstance(obj, dict) and isinstance(obj.get("rev"), int):
            self._scene_rev = int(obj["rev"])
        else:
            self._scene_rev += 1
        return args

    # -- sonda del cliente -----------------------------------------------------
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
            end = data.rfind(b"\n") + 1
            if start >= end:
                continue
            self._log_offsets[str(path)] = end
            arrival = float(self.now_ms())
            for line in data[start:end].decode("utf-8", errors="replace").splitlines():
                if "(E): @" in line and "DayZSandbox_QA_FC/" in line:
                    raise RuntimeError("la sonda no compila: " + line.strip())
                if "[DSBX_FC" not in line:
                    continue
                ev = parse_probe_line(line)
                if ev is None:
                    continue
                ev["_arrival_ms"] = arrival
                if ev["kind"] == "order":
                    self._orders.append(ev)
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

    def sample_for_ms(self, duration_ms: float) -> None:
        deadline = time.monotonic() + float(duration_ms) / 1000.0
        while time.monotonic() < deadline:
            self._poll_probe()
            self._front_log.append((self.now_ms(), self.is_front()))
            time.sleep(0.02)
        self._poll_probe()

    # -- teclas por la sonda ---------------------------------------------------
    def _key_order(self, verb: str, action: str, count: int,
                   timeout_s: float = 60.0) -> dict:
        self.ensure_focus()
        self._key_seq += 1
        seq = self._key_seq
        profile = Path(self.client_profile)
        profile.mkdir(parents=True, exist_ok=True)
        data = ("%d %s %s %d\n" % (seq, verb, action, int(count))).encode("utf-8")
        for intento in range(100):
            try:
                (profile / "dsbx_qa_fc.txt").write_bytes(data)
                break
            except PermissionError:
                # El juego lo lee varias veces por segundo y lo tiene abierto un instante (partida del 2026-12-03 16:58).
                if intento == 99:
                    raise
                time.sleep(0.01)
        deadline = time.monotonic() + timeout_s
        armed_t = None
        offset = self._tick_offset()
        while time.monotonic() < deadline:
            self._poll_probe()
            self._front_log.append((self.now_ms(), self.is_front()))
            offset = self._tick_offset()
            for ev in self._orders:
                if ev["seq"] != seq:
                    continue
                if ev["phase"] == "armed" and armed_t is None:
                    armed_t = float(ev["tick_ms"]) + offset
                if ev["done"]:
                    return {"t_key_ms": float(armed_t if armed_t is not None
                                              else float(ev["tick_ms"]) + offset),
                            "pulses_done": int(ev["pulses_done"]),
                            "ok": bool(ev["ok"])}
            time.sleep(0.02)
        raise RuntimeError("orden de tecla sin respuesta: %s %s" % (verb, action))

    def key_press(self, action: str) -> dict:
        return self._key_order("press", action, 1)

    def key_pulses(self, action: str, count: int) -> dict:
        return self._key_order("pulses", action, int(count),
                               timeout_s=30.0 + 2.0 * int(count))

    def hold(self, action: str, duration_ms: float) -> None:
        self._key_order("hold", action, 1)
        try:
            self.sample_for_ms(float(duration_ms))
        finally:
            self._key_order("release", action, 1)


# ---------------------------------------------------------------------------
# Escenario FC (unico para seco y real)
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
        self.doc = load_fc_doc()
        self.pre_hud = None

    # -- muestras ---------------------------------------------------------
    def _events(self) -> list:
        return sorted(self.peer.probe_events(), key=lambda e: float(e["t_ms"]))

    def _frame_samples(self, t0: float, t1: float, *, with_player=False,
                       with_pow=False) -> list:
        out = []
        for ev in self._events():
            if ev.get("kind") != "frame" or not ev.get("read"):
                continue
            if not (t0 - 50.0 <= float(ev["t_ms"]) <= t1 + 50.0):
                continue
            row = {"t_ms": float(ev["t_ms"]), "frame": int(ev.get("frame", len(out))),
                   "source": "client_frame_log", "read": ev["read"]}
            if with_player:
                if ev.get("player_pos_m") is not None:
                    row["player_pos_m"] = [float(v) for v in ev["player_pos_m"]]
                row["menu_open"] = bool(ev.get("menu_open") or False)
                row["control_disabled"] = bool(ev.get("control_disabled"))
            if with_pow and ev.get("free_pow") is not None:
                row["free_pow"] = int(ev["free_pow"])
            out.append(row)
        return out

    def _fc5_rows(self, t0: float, t1: float) -> list:
        out = []
        for ev in self._events():
            if ev.get("kind") not in ("frame", "hud"):
                continue
            if not (t0 - 50.0 <= float(ev["t_ms"]) <= t1 + 50.0):
                continue
            if ev.get("view_pos_m") is None or ev.get("player_pos_m") is None:
                continue
            row = {"t_ms": float(ev["t_ms"]), "frame": int(ev.get("frame", len(out))),
                   "source": "client_frame_log" if ev["kind"] == "frame" else "client_hud_log",
                   "cam_active": int(ev.get("cam_active", 0)),
                   "mode": str(ev.get("mode") or ""),
                   **_hud4(ev),
                   "control_disabled": bool(ev.get("control_disabled")),
                   "menu_open": bool(ev.get("menu_open") or False),
                   "mark_hint_visible": bool(ev.get("mark_hint_visible")),
                   "view_pos_m": [float(v) for v in ev["view_pos_m"]],
                   "player_pos_m": [float(v) for v in ev["player_pos_m"]]}
            out.append(row)
        return out

    def _step(self, builder):
        """Ejecuta un paso; si perdio el foco, lo repite una vez y anota."""
        t_start = float(self.peer.now_ms())
        data = builder()
        repeats = 0
        if self.peer.focus_lost_between(t_start, float(self.peer.now_ms())):
            repeats = 1
            try:
                self.peer.stop()
            except Exception:
                pass
            self.peer.sample_for_ms(300)
            data = builder()
        if isinstance(data, dict):
            data["focus_repeats"] = repeats
        return data

    # -- criterios ----------------------------------------------------------
    def build_neg_busy(self) -> dict:
        peer = self.peer
        play = peer.play_path("cam-02")
        peer.sample_for_ms(1500)
        before = peer.camera_read()
        attempt = peer.free_op()
        attempt.pop("args", None)
        after = peer.camera_read()
        tries = 0
        while after.get("status") != "done" and tries < 2:
            peer.sample_for_ms(100)
            after = peer.camera_read()
            tries += 1
        try:
            peer.stop()
        except Exception:
            pass
        peer.sample_for_ms(300)
        return {"before_read": _read_envelope(before),
                "attempt_op": attempt,
                "after_read": _read_envelope(after)}

    def build_fc3(self) -> dict:
        peer = self.peer
        peer.play_key(FC3_CAM_ID, wire_args(self.doc, FC3_CAM_ID))
        peer.sample_for_ms(300)
        peer.free_op()
        t0 = float(peer.now_ms())
        peer.hold(ACT_FORWARD, FC3_HOLD_MS)
        peer.sample_for_ms(200)
        t1 = float(peer.now_ms())
        samples = self._frame_samples(t0, t1)
        try:
            peer.key_press(ACT_EXIT)
        except Exception:
            pass
        peer.sample_for_ms(300)
        return {"paso": {
            "instruccion": "Sonda: reproduce cam-08 (pitch -40), entra en libre desde ella y mantiene solo W 3 s.",
            "t_inicio": t0, "t_fin": t1, "samples": samples}}

    def build_fc1(self) -> dict:
        peer = self.peer
        free_op = peer.free_op()
        t0 = float(peer.now_ms())
        peer.key_pulses(ACT_FASTER, FC1_PRE_POW_PULSES)
        peer.hold(ACT_FORWARD, FC1_BEFORE_HOLD_MS)
        peer.key_press(ACT_MARK)
        peer.hold(ACT_FORWARD, FC1_AFTER_HOLD_MS)
        peer.sample_for_ms(200)
        t1 = float(peer.now_ms())
        samples = self._frame_samples(t0, t1)
        marked_seq = None
        mark_entry = None
        base_seq = int(free_op["read"]["cam"]["mark_seq"]) if free_op.get("read") else 0
        for row in samples:
            for item in row["read"]["cam"]["marks"]:
                if int(item[0]) > base_seq:
                    marked_seq = int(item[0])
                    mark_entry = list(item)
        if marked_seq is None:
            read_now = peer.camera_read()
            cam = (read_now.get("read") or {}).get("cam") or {}
            for item in cam.get("marks") or []:
                if int(item[0]) > base_seq:
                    marked_seq = int(item[0])
                    mark_entry = list(item)
        args = peer.set_mark_camera(mark_entry) if mark_entry else {}
        play_op = peer.play_key(FC1_CAM_ID, args)
        read_op = peer.camera_read()
        try:
            peer.stop()
        except Exception:
            pass
        peer.sample_for_ms(300)
        return {"free_op": free_op,
                "paso": {
                    "instruccion": "Sonda: en libre, 4x mas rapido, W ~50 m, Espacio (Marcar pose), W ~200 m.",
                    "t_inicio": t0, "t_fin": t1, "samples": samples},
                "marked_seq": marked_seq if marked_seq is not None else base_seq,
                "play_op": play_op, "read_op": read_op}

    def build_fc2(self) -> dict:
        peer = self.peer
        peer.free_op()
        t0 = float(peer.now_ms())
        for action, dur in FC2_PLAN:
            peer.hold(action, dur)
        peer.sample_for_ms(200)
        t1 = float(peer.now_ms())
        samples = self._frame_samples(t0, t1, with_player=True)
        try:
            peer.key_press(ACT_EXIT)
        except Exception:
            pass
        peer.sample_for_ms(300)
        return {"paso": {
            "instruccion": "Sonda: en libre mantiene E, W, S, D, A y Q 4 s cada una (24 s, seis direcciones).",
            "t_inicio": t0, "t_fin": t1, "samples": samples}}

    def build_fc5(self) -> dict:
        peer = self.peer
        peer.free_op()
        t0 = float(peer.now_ms())
        peer.sample_for_ms(700)
        peer.key_press(ACT_MARK)
        peer.sample_for_ms(900)
        t1 = float(peer.now_ms())
        libre = {"instruccion": "Sonda: en libre espera con HUD oculto y pulsa Espacio una vez (aviso de marca).",
                 "t_inicio": t0, "t_fin": t1,
                 "samples": self._fc5_rows(t0, t1)}
        s0 = float(peer.now_ms())
        peer.sample_for_ms(250)
        exit_res = peer.key_press(ACT_EXIT)
        peer.sample_for_ms(2500)
        s1 = float(peer.now_ms())
        salir = {"instruccion": "Sonda: pulsa Retroceso (Salir) y espera a que vuelvan control y HUD.",
                 "t_inicio": s0, "t_fin": s1,
                 "t_exit_key_ms": float(exit_res["t_key_ms"]),
                 "samples": self._fc5_rows(s0, s1)}
        return {"pre_free_hud": self.pre_hud, "paso_libre": libre,
                "paso_salir": salir}

    def _fc4_phase(self, action: str, hold_ms: int, texto: str) -> dict:
        peer = self.peer
        peer.free_op()
        # La camara da un ultimo salto de 1 cm al activarse; si entra en el tramo, la velocidad se promedia desde ahi
        # (partida del 2026-12-03 20:00: 177 m/s medidos con 320 reales).
        peer.sample_for_ms(300)
        t0 = float(peer.now_ms())
        res = peer.key_pulses(action, 10)
        peer.hold(ACT_FORWARD, hold_ms)
        peer.sample_for_ms(200)
        t1 = float(peer.now_ms())
        phase = {"instruccion": texto, "t_inicio": t0, "t_fin": t1,
                 "pulses_recorded": int(res.get("pulses_done", 0)),
                 "samples": self._frame_samples(t0, t1, with_pow=True)}
        try:
            peer.key_press(ACT_EXIT)
        except Exception:
            pass
        peer.sample_for_ms(300)
        return phase

    def build_fc4(self) -> dict:
        fast = self._fc4_phase(
            ACT_FASTER, FC4_FAST_HOLD_MS,
            "Sonda: 10x mas rapido (rueda arriba) y mantiene solo W 0,7 s.")
        slow = self._fc4_phase(
            ACT_SLOWER, FC4_SLOW_HOLD_MS,
            "Sonda: entra en libre (exponente 0), 10x mas lento (rueda abajo) y mantiene solo W 2,5 s.")
        return {"fast": fast, "slow": slow}

    # -- corrida --------------------------------------------------------------
    def run(self, manifest: dict) -> dict:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        peer = self.peer
        wait_info = peer.wait_in_world(180.0)
        write_json(self.run_dir / "in_world_wait.json", wait_info)
        if not wait_info.get("ready"):
            write_json(self.run_dir / "manifest.json", manifest)
            verdict = fc_eval().evaluate(self.run_dir)
            write_json(self.run_dir / "verdict.json", verdict)
            return verdict
        pre = peer.probe_hud_now()
        if pre is not None:
            self.pre_hud = {"t_ms": float(pre["t_ms"]), **_hud4(pre)}
        write_json(self.run_dir / "neg_busy.json",
                   self._step(self.build_neg_busy))
        write_json(self.run_dir / "fc3.json", self._step(self.build_fc3))
        write_json(self.run_dir / "fc1.json", self._step(self.build_fc1))
        write_json(self.run_dir / "fc2.json", self._step(self.build_fc2))
        write_json(self.run_dir / "fc5.json", self._step(self.build_fc5))
        write_json(self.run_dir / "fc4.json", self._step(self.build_fc4))
        write_json(self.run_dir / "manifest.json", manifest)
        verdict = fc_eval().evaluate(self.run_dir)
        write_json(self.run_dir / "verdict.json", verdict)
        return verdict


# ---------------------------------------------------------------------------
# Procedencia y modos
# ---------------------------------------------------------------------------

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


def build_manifest(*, git_head, git_dirty: bool, core_sha: str,
                   qa_sha, dayz_version: str, mod_server: str,
                   mod_client: str, dry: bool) -> dict:
    manifest = {
        "schema": "dsbx-fc-evidence/1",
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
        manifest["dry"] = True
    return manifest


def run_dry(out_dir: Path, *, peer_factory=None) -> dict:
    out_dir = Path(out_dir)
    doc = load_fc_doc()
    head, _dirty = git_provenance(REPO_ROOT)
    manifest = build_manifest(
        git_head=head or "0" * 40, git_dirty=False,
        core_sha=sha256_file(REPO_ROOT / "DayZSandbox" / "config.cpp"),
        qa_sha=sha256_file(
            QA_DIR / "probe" / "DayZSandbox_QA_FC" / "config.cpp"),
        dayz_version="dry-sin-dayz",
        mod_server="@DayZSandbox;@DayZSandbox_Expansion",
        mod_client="@DayZSandbox;@DayZSandbox_Expansion;@DayZSandbox_QA_FC",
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
    doc = load_fc_doc()
    ctl = Path(args.server_ctl)
    state = {"server": {"pid": 0, "start_time": ""},
             "client": {"pid": 0, "start_time": ""}}

    def _write_pids():
        (work / "fc_pids_final.json").write_text(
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
    peer.start()
    try:
        place_player_spawn(work / "mission" / "mpmissions"
                           / "dayzOffline.chernarusplus" / "init.c")
        _ctl("start")
        peer.client_pid = int(state["client"]["pid"] or 0)
        peer.bring_to_front()
        return Runner(out_dir, peer).run(manifest)
    finally:
        peer.close()
        try:
            _ctl("stop")
        except Exception:
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Runner de la partida FC1-FC5 sin persona.")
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
            args.work_root = str(Path(args.out).parent / "fc-work")
        verdict = run_real(args)
    print(json.dumps({"verdict": verdict["verdict"],
                      "exit_code": verdict["exit_code"],
                      "criteria": {k: v["verdict"]
                                   for k, v in verdict["criteria"].items()}},
                     ensure_ascii=False, sort_keys=True))
    return int(verdict["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())


