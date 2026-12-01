#!/usr/bin/env python3
"""Runner de la partida F3 (adaptador de Expansion AI, §9 del brief).

Ejecuta, contra un servidor DayZDiag real con `@DayZSandbox` +
`@DayZSandbox_Expansion` (modo `--real`, lanzado por
`run_f3_partida.ps1`), o contra un peer falso en proceso (modo `--dry`,
sin DayZ), los chequeos hello, C1, C2, C3, C4 y C5 de
`plans/2026-11-27-m1-f3-adaptador-brief.md` §9 y deja en disco la
evidencia del contrato congelado `qa/F3_EVIDENCIA.md`, que juzga
`qa/f3_eval.py` mediante `evaluate(run_dir)` al final de la corrida.

Diseño (calca `qa/live/f2p_partida.py`: backend real del producto, tap
HTTP entre el peer servidor y el bridge, cierre de procesos propios):

- El escenario es único y habla con un `Peer` abstracto. Toda la
  evidencia sale de respuestas del peer (resultados del bridge
  capturados en el tap en modo real; lecturas del motor falso en modo
  seco): el runner nunca escribe un valor esperado en un `read`.
- En modo real el backend corre EN PROCESO (hilos `Backend` +
  `Bridge` del producto, como `app/tests/test_f2_live.py` Env) tras el
  tap de `qa/live/f2p_tap.py`, y el servidor DayZ se arranca, se para
  y se rearranca con `qa/live/f2p_server_ctl.ps1` (WMI, WM_CLOSE con
  PID y hora de arranque). Sin cliente: el director es opcional y la
  partida §9 es solo de servidor.
- Los ensayos que el backend no expone por HTTP (un gesto suelto, la
  marca imposible, ROAM) se piden encolando en el bridge las mismas
  órdenes internas `actor.apply` que encola `SceneLive`
  (`app/backend/scene_live.py:775-783`), con args construidos por
  `app/backend/scene_plan.py:281` (`build_actor_orders`). Su resultado
  se recoge del tap (`/poll` + `/result`), igual que C1.
- El ancla `actor_id` de C3 y los eventos `emote_cb.jsonl` salen del
  script log del servidor del arranque 1: el adaptador imprime
  `[DSBX] exp_spawn lid=<lid> ent=<ent> t=<tick>`
  (`DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c:376`) al
  crear cada actor y `[DSBX] exp_emotecb lid=<lid|-> ent=<ent>
  gesture=<id> inst=<n> t=<tick>` (`DSBX_ExpEngine.c:819`) en cada
  `EmoteCB`. El runner parsea esas líneas (en seco, las del log falso
  que emite `FakePeer` con el mismo formato) y traduce el `t=` (tick
  del servidor, `TickInt()` = `GetTickTime()*1000`) a `t_ms` del arnés
  con la correspondencia tick↔t_ms de las lecturas `actor.observe`:
  cada muestra aporta el par (tick de la fila `row[9]`, `t_ms` del
  arnés de esa misma lectura) y la traducción es `t_ms = tick +
  mediana(t_ms - tick)` sobre todos los pares del arranque (ambos
  relojes avanzan 1:1 en tiempo real; la mediana absorbe la latencia
  de cada lectura). Sin líneas `exp_spawn` no hay ancla: `actor_id`
  se omite y el oráculo da INCONCLUSO, como manda el contrato.

Solo biblioteca estándar en los imports estáticos (gate
`qa/tests/test_stdlib_only.py`); los módulos del producto y de `qa`
se cargan por ruta con `importlib`, como `_load_tap_module` de
`qa/live/f2p_partida.py:46-55`.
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
import os
import re
import secrets
import socket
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


_F3_EVAL = None


def f3_eval():
    global _F3_EVAL
    if _F3_EVAL is None:
        _F3_EVAL = _load_file_module("f3_eval_runner", QA_DIR / "f3_eval.py")
    return _F3_EVAL


def scene_plan():
    return _app_module("app.backend.scene_plan")


# ---------------------------------------------------------------------------
# Constantes normativas (procedencia en qa/F3_EVIDENCIA.md)
# ---------------------------------------------------------------------------

# Los 8 gestos del catálogo (fixtures/catalog-m1.json, clave "emotes") con su
# constante vanilla ID_EMOTE_* según qa/tests/test_f3_eval.py:27-36 y
# DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c:130-141.
EMOTE_IDS = {
    "EmoteNod": 58,
    "EmoteShake": 59,
    "EmoteShrug": 60,
    "EmoteClap": 39,
    "EmoteMove": 52,
    "EmoteDown": 53,
    "EmoteCome": 54,
    "EmoteTauntThink": 51,
}

IMPOSSIBLE_MARK = {"x": 6250.0, "z": 7700.0}  # qa/F3_EVIDENCIA.md §5.2
SAMPLE_DT_MS = 500          # paso virtual del peer falso por lectura
SAMPLE_PERIOD_S = 0.4       # muestreo real: 2,5 Hz (jueces: hueco máx 1000 ms)
GLOBAL_BUDGET_S = 50 * 60   # duración total <= 50 min (encargo; ROAM incluido)

# Líneas del adaptador en el script log del servidor (DSBX_ExpEngine.c:376,819).
# `ent` puede contener espacios (ToString() de Enforce): se captura hasta el
# siguiente campo, no hasta el primer blanco.
_EXP_SPAWN_RE = re.compile(
    r"\[DSBX\] exp_spawn lid=(?P<lid>\S+) ent=(?P<ent>.+?) t=(?P<t>\d+)")
_EXP_EMOTECB_RE = re.compile(
    r"\[DSBX\] exp_emotecb lid=(?P<lid>\S+) ent=(?P<ent>.+?)"
    r" gesture=(?P<gesture>-?\d+) inst=(?P<inst>-?\d+) t=(?P<t>\d+)")


def parse_exp_log(lines):
    """Líneas exp_spawn/exp_emotecb -> ({lid: ent}, [(tick, lid, ent)], [cb]).

    El `ent` de `exp_spawn` es el ancla estable del actor durante la vida
    de esa entidad (cada Spawn recrea la entidad, DSBX_ExpEngine.c:334-347,
    así que el historial por tick dice qué ent estaba vigente en cada
    instante; el dict guarda el último de cada lid). En `exp_emotecb` con
    `lid=-` (el actor ya no está) manda el `ent` de la propia línea, que es
    el de esa entidad y puede coincidir con el ancla del lid reseteado.
    """
    spawns: dict[str, str] = {}
    spawn_hist: list = []
    cbs: list[dict] = []
    for line in lines or []:
        m = _EXP_SPAWN_RE.search(str(line))
        if m:
            ent = m.group("ent").strip()
            spawns[m.group("lid")] = ent
            spawn_hist.append((int(m.group("t")), m.group("lid"), ent))
            continue
        m = _EXP_EMOTECB_RE.search(str(line))
        if m:
            cbs.append({
                "lid": m.group("lid"), "ent": m.group("ent").strip(),
                "gesture_id": int(m.group("gesture")),
                "cb_inst_id": int(m.group("inst")),
                "tick_ms": int(m.group("t")),
            })
    return spawns, spawn_hist, cbs


def spawn_ent_at(spawn_hist, lid: str, tick_ms: int):
    """Ent del último exp_spawn de `lid` con tick <= `tick_ms` (o None)."""
    ent = None
    for tick, hist_lid, hist_ent in spawn_hist:
        if hist_lid == lid and tick <= tick_ms:
            ent = hist_ent
    return ent


def tick_offset_ms(anchors):
    """Offset tick->t_ms del arnés: mediana de (t_ms - tick) de los pares.

    `anchors` son los pares (tick de servidor `row[9]`, t_ms del arnés) de
    las lecturas `actor.observe` del arranque. Ambos relojes corren 1:1, así
    que un solo offset basta; la mediana absorbe la latencia variable de
    cada lectura. Sin pares no hay traducción posible (None).
    """
    if not anchors:
        return None
    offsets = sorted(float(h) - float(t) for t, h in anchors)
    n = len(offsets)
    mid = n // 2
    if n % 2:
        return offsets[mid]
    return (offsets[mid - 1] + offsets[mid]) / 2.0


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


def load_catalog() -> dict:
    return json.loads((FIXTURES / "catalog-m1.json").read_text(encoding="utf-8"))


def doc_variant(base: dict, lid: str, **changes) -> dict:
    """Copia del documento base con una entidad de actor modificada."""
    doc = copy.deepcopy(base)
    for ent in doc["entities"]:
        if ent.get("id") == lid:
            ent.update(changes)
    return doc


def actor_order_for(doc: dict, lid: str, catalog: dict) -> dict:
    orders = scene_plan().build_actor_orders(doc, 1, "0" * 64, catalog)
    for order in orders:
        if order["a_lid"] == lid:
            return order
    raise KeyError(lid)


def gesture_events(read, lid, gi):
    if not isinstance(read, dict):
        return []
    return [ev for ev in (read.get("gestures") or [])
            if isinstance(ev, list) and len(ev) >= 3 and ev[0] == lid and ev[1] == gi]


def row_for(read, lid):
    if not isinstance(read, dict):
        return None
    for row in read.get("actors") or []:
        if isinstance(row, list) and row and row[0] == lid:
            return row
    return None


# ---------------------------------------------------------------------------
# Peer abstracto
# ---------------------------------------------------------------------------

class Peer:
    """Lo que el escenario necesita de un arranque (real o falso).

    `now_ms()` es el reloj del arnés en ms (monotónico real en modo
    real; reloj virtual del motor falso en seco). Las filas `read`
    siempre vienen del peer, nunca del runner.
    """

    name = "abstract"

    def now_ms(self) -> float:
        raise NotImplementedError

    def hello_records(self, timeout_s: float) -> list:
        raise NotImplementedError

    def apply_doc(self, doc: dict):
        """Devuelve (http_status, body, actor_records, delivered)."""
        raise NotImplementedError

    def apply_actor(self, args: dict):
        """Una orden `actor.apply` suelta. Devuelve su registro o None."""
        raise NotImplementedError

    def observe(self) -> dict:
        raise NotImplementedError

    def reset_scene(self):
        """`actor.reset` vía reset de escena. Devuelve el registro o None."""
        raise NotImplementedError

    def actor_id(self, lid: str):
        return None

    def emote_cb_events(self) -> list:
        return []

    def script_log_lines(self) -> list:
        """Líneas del script log del servidor de este arranque (exp_*)."""
        return []

    def idle(self, ms: float) -> None:
        """Deja pasar el tiempo (ventana post-reset) observando."""
        time.sleep(max(0.0, float(ms) / 1000.0))

    def close(self) -> None:
        pass


# ---------------------------------------------------------------------------
# Peer falso (modo --dry): FakeActorEngine del repo, sin red ni DayZ
# ---------------------------------------------------------------------------

class FakePeer(Peer):
    """Servidor falso en proceso sobre `app.tests.fake_actor_engine`.

    El motor falso avanza con un reloj virtual: cada `observe()` es un
    paso de `SAMPLE_DT_MS`, así una corrida seca recorre los 10 min de
    ROAM sin esperarlos. La marca imposible del contrato se modela
    como terreno inalcanzable del mundo falso (en la partida real cae
    en el mar, brief v0.1b): el motor recibe su fallo `unreachable`
    público al aplicar esa marca, salvo que el test lo desactive.
    """

    name = "fake"

    def __init__(self, catalog=None, faults=None):
        eng_mod = _app_module("app.tests.fake_actor_engine")
        self._eng_mod = eng_mod
        self.catalog = catalog if catalog is not None else load_catalog()
        self.engine = eng_mod.FakeActorEngine(self.catalog, eng_mod.FakeClock(0))
        self.faults = dict(faults or {})
        self._inst = secrets.token_hex(16)
        self._epoch = secrets.token_hex(16)
        self._session = secrets.token_hex(8)
        self._actor_ids: dict[str, str] = {}
        self._cb: list[dict] = []
        self._cb_next = 1
        # Script log falso: las mismas líneas exp_spawn/exp_emotecb que el
        # adaptador real imprime en el script_*.log (DSBX_ExpEngine.c:376,819),
        # para que el runner las parsee por el mismo camino que en real.
        self.script_log: list[str] = []
        self._gesture_seen = 0
        self._scheduled_emotes: dict[tuple, str] = {}
        self._op_n = 0
        self._delivered: list[dict] = []
        self._post_reset_cb_at = None

    # -- reloj / identidad -------------------------------------------------
    def now_ms(self) -> float:
        return float(self.engine.clock.now_ms())

    def _next_op(self) -> str:
        self._op_n += 1
        return "rd-%d" % self._op_n

    def actor_id(self, lid: str):
        return self._actor_ids.get(lid)

    def emote_cb_events(self) -> list:
        return [dict(ev) for ev in self._cb]

    def script_log_lines(self) -> list:
        return list(self.script_log)

    # -- pasos del mundo ----------------------------------------------------
    def _sync_cb(self) -> None:
        gestures = self.engine.read()["gestures"]
        if self.faults.get("no_cb"):
            self._gesture_seen = len(gestures)
            return
        while self._gesture_seen < len(gestures):
            ev = gestures[self._gesture_seen]
            self._gesture_seen += 1
            if ev[2] == "requested":
                emote = self._scheduled_emotes.get((ev[0], ev[1]))
                self.script_log.append(
                    "[DSBX] exp_emotecb lid=%s ent=%s gesture=%d inst=%d t=%d"
                    % (ev[0], self._actor_ids.get(ev[0], "0:0"),
                       EMOTE_IDS.get(emote, 0), self._cb_next, int(ev[3])))
                self._cb_next += 1

    def _step(self, dt_ms: int) -> None:
        self.engine.step(int(dt_ms))
        if self._post_reset_cb_at is not None and self.now_ms() >= self._post_reset_cb_at[0]:
            at, lid, emote = self._post_reset_cb_at
            self._post_reset_cb_at = None
            # Tras el reset el actor ya no está en el motor: lid=- y el ent
            # de la propia línea, como en DSBX_ExpEngine.c:814-819.
            self.script_log.append(
                "[DSBX] exp_emotecb lid=- ent=%s gesture=%d inst=%d t=%d"
                % (self._actor_ids.get(lid, "0:0"),
                   EMOTE_IDS.get(emote, 0), self._cb_next, int(at)))
            self._cb_next += 1
        self._sync_cb()

    def observe(self) -> dict:
        dt = SAMPLE_DT_MS
        if self.faults.get("roam_gap_ms"):
            actor = self.engine._actors.get("act-01")
            if actor is not None and actor.behaviour == "ROAM":
                dt = int(self.faults["roam_gap_ms"])
        self._step(dt)
        return copy.deepcopy(self.engine.read())

    def idle(self, ms: float) -> None:
        remaining = float(ms)
        while remaining > 0:
            step = min(SAMPLE_DT_MS, int(math.ceil(remaining)))
            self._step(step)
            remaining -= step

    # -- verbos --------------------------------------------------------------
    def hello_records(self, timeout_s: float = 5.0) -> list:
        engine_name = self.faults.get("hello_engine", "expansion")
        t = self.now_ms()
        return [
            {"req_id": 0, "t_ms": t, "dir": "req", "method": "POST",
             "path": "/hello", "query": {},
             "body": {"proto": "dsbx1", "peer": "server", "inst": self._inst,
                      "epoch": self._epoch, "mod_ver": "0.1.0", "build": "diag",
                      "map": "chernarusplus", "world_size": 15360,
                      "modset": ["DayZSandbox", "DayZSandbox_Expansion"]
                      if engine_name == "expansion" else ["DayZSandbox"],
                      "actor_engine": engine_name, "scene": 1}},
            {"req_id": 0, "t_ms": t + 5.0, "dir": "resp", "method": "POST",
             "path": "/hello", "http": 200, "upstream_status": 200, "query": {},
             "body": {"ok": True, "session": self._session, "conn": 1,
                      "lease_ms": 3000, "hold_ms": 2000, "wire_cap": 3500}},
        ]

    def _apply_order(self, args: dict) -> dict:
        lid = args["a_lid"]
        eng = self.engine
        self._delivered.append({"op_id": self._next_op(), "verb": "actor.apply"})
        if lid in eng.apply_reject:
            return {"kind": "actor.apply", "t_ms": self.now_ms(),
                    "op_id": self._delivered[-1]["op_id"], "args": copy.deepcopy(args),
                    "status": "rejected", "reason": eng.apply_reject[lid],
                    "read": {"actors": [], "gestures": []}}
        if lid not in self._actor_ids:
            self._actor_ids[lid] = "12:%d" % (100 + len(self._actor_ids))
        if not self.faults.get("no_exp_spawn"):
            self.script_log.append(
                "[DSBX] exp_spawn lid=%s ent=%s t=%d"
                % (lid, self._actor_ids[lid], int(self.now_ms())))
        marks = [{"x": x / 1000.0, "z": z / 1000.0}
                 for x, z in zip(args["mk_x_mm"], args["mk_z_mm"])]
        if not self.faults.get("impossible_reachable"):
            for i, mk in enumerate(marks):
                if mk["x"] == IMPOSSIBLE_MARK["x"] and mk["z"] == IMPOSSIBLE_MARK["z"]:
                    eng.unreachable(lid, i)
        eng.despawn(lid)
        self._gesture_seen = len(eng.read()["gestures"])
        eng.spawn(lid, args["a_cls"], args["a_x_mm"] / 1000.0,
                  args["a_z_mm"] / 1000.0, args["a_yaw_mdeg"] / 1000.0,
                  items=list(args["a_items"]))
        eng.set_marks(lid, marks, args["a_behaviour"], args["a_roam_mm"] / 1000.0)
        for gi, emote in enumerate(args["g_emote"]):
            self._scheduled_emotes[(lid, gi)] = emote
        eng.schedule_gestures(lid, list(args["g_emote"]), list(args["g_at"]),
                              list(args["g_t_ms"]))
        if lid in eng.apply_error:
            status, reason = "error", eng.apply_error[lid]
        else:
            status, reason = "done", None
        read = {"actors": [r for r in eng.read()["actors"] if r[0] == lid],
                "gestures": [g for g in eng.read()["gestures"] if g[0] == lid]}
        return {"kind": "actor.apply", "t_ms": self.now_ms(),
                "op_id": self._delivered[-1]["op_id"], "args": copy.deepcopy(args),
                "status": status, "reason": reason, "read": read}

    def apply_actor(self, args: dict):
        return self._apply_order(args)

    def apply_doc(self, doc: dict):
        orders = scene_plan().build_actor_orders(doc, 1, "0" * 64, self.catalog)
        records = [self._apply_order(o) for o in orders]
        bad = [r for r in records if r["status"] != "done"]
        if bad:
            return 422, {"ok": False, "code": bad[0]["reason"] or "actor_error",
                         "errors": []}, records, list(self._delivered)
        return 200, {"ok": True, "op_id": "op-1"}, records, list(self._delivered)

    def apply_doc_without_adapter(self, doc: dict):
        """C5 en seco: la validación real del backend, sin motor."""
        if self.faults.get("c5_accepts"):
            return 200, {"ok": True}, [{"op_id": "rd-1", "verb": "actor.apply"}]
        res = scene_plan().validate_for_apply(
            doc, 1, "0" * 64, self.catalog, actor_engine="none")
        http = int(res.get("http", 422)) if isinstance(res, dict) else 422
        return http, res, []

    def reset_scene(self):
        lid = "act-01"
        emote = "EmoteClap"
        for gone in list(self.engine._actors):
            self.engine.despawn(gone)
        self._gesture_seen = 0
        rec = {"t_ms": self.now_ms(), "verb": "actor.reset",
               "op_id": self._next_op(), "status": "done", "reason": None,
               "read": {"actors": [], "gestures": []}}
        if self.faults.get("cb_after_reset"):
            self._post_reset_cb_at = (self.now_ms() + 400.0, lid, emote)
        return rec


# ---------------------------------------------------------------------------
# Peer real: backend en proceso + tap + servidor DayZ por server_ctl
# ---------------------------------------------------------------------------

class RealPeer(Peer):
    """Arranque real. El servidor DayZ ya lo arrancó `server_ctl start`
    (lo hace `run_real`); este peer levanta backend+tap, escribe
    `dsbx_peer.json` en el perfil del servidor y espera su `/hello`.
    """

    name = "real"

    def __init__(self, *, work_dir: Path, server_profile: str, catalog: dict,
                 clock=None):
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        self.server_profile = str(server_profile)
        self.catalog = catalog
        self._t0 = time.monotonic()
        self.human_key = secrets.token_urlsafe(32)
        self.ai_key = secrets.token_urlsafe(32)
        self.peer_key = secrets.token_urlsafe(32)
        self.backend = None
        self.bridge = None
        self.tap = None
        self._thread = None
        self._doc_id = load_base_doc()["doc_id"]
        # Tramo ya existente de cada script_*.log del perfil al arrancar
        # este peer: solo se lee lo que el servidor escriba desde aquí
        # (el perfil se reutiliza entre arranques y corridas).
        self._log_offsets: dict[str, int] = {}

    def now_ms(self) -> float:
        return (time.monotonic() - self._t0) * 1000.0

    def script_log_lines(self) -> list:
        lines: list[str] = []
        if not self.server_profile:
            return lines
        try:
            paths = sorted(Path(self.server_profile).glob("script_*.log"))
        except OSError:
            return lines
        for path in paths:
            try:
                data = path.read_bytes()
            except OSError:
                continue
            start = self._log_offsets.get(str(path), 0)
            if start > len(data):
                start = 0
            lines.extend(data[start:].decode("utf-8", errors="replace").splitlines())
        return lines

    # -- arranque ------------------------------------------------------------
    def start(self, scene_doc: dict):
        if self.server_profile:
            try:
                for path in Path(self.server_profile).glob("script_*.log"):
                    try:
                        self._log_offsets[str(path)] = path.stat().st_size
                    except OSError:
                        pass
            except OSError:
                pass
        server_mod = _app_module("app.backend.server")
        store_mod = _app_module("app.backend.store")
        tap_mod = _load_file_module("f2p_tap_f3", QA_DIR / "live" / "f2p_tap.py")
        scene_path = self.work_dir / "scene.json"
        scene_path.write_text(json.dumps({"rev": 1, "doc": scene_doc},
                                         ensure_ascii=False, sort_keys=True),
                              encoding="utf-8", newline="\n")
        store = store_mod.Store(str(scene_path), self.catalog)
        log = io.StringIO()
        backend = server_mod.Backend(
            store, self.human_key, self.ai_key, port=0, log=log,
            bridge_port=0, peer_key=self.peer_key,
            bridge_kwargs={"lease_ms": 3000, "hold_ms": 2000,
                           "retry_ms": 2000, "ttl_ms": 60000})
        self.backend = backend
        self.bridge = backend.bridge
        self._thread = threading.Thread(target=backend.serve_forever, daemon=True)
        self._thread.start()
        self.tap = tap_mod.Tap(backend.bridge.port,
                               clock=lambda: self.now_ms()).start()
        # El mod lee $profile:dsbx_peer.json y reintenta (ver
        # qa/live/f2p_partida.py:1935-1940); se escribe tras arrancar el tap.
        f2p = _load_file_module("f2p_partida_f3", QA_DIR / "live" / "f2p_partida.py")
        f2p.write_product_peer_configs(self.work_dir, self.peer_key,
                                       self.tap.port, (self.server_profile,))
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

    # -- HTTP al backend ------------------------------------------------------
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

    # -- tap -------------------------------------------------------------------
    def _tap_mark(self) -> int:
        return len(self.tap.records)

    def _poll_ops(self, since: int) -> dict:
        ops = {}
        for rec in self.tap.records[since:]:
            if rec.get("path") == "/poll" and rec.get("dir") == "resp":
                body = rec.get("body") or {}
                for op in body.get("ops") or []:
                    if isinstance(op, dict) and op.get("op_id"):
                        ops[op["op_id"]] = op
        return ops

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

    def delivered_since(self, since: int) -> list:
        out = []
        for op in self._poll_ops(since).values():
            out.append({"op_id": op["op_id"], "verb": op.get("verb")})
        return out

    # -- verbos ------------------------------------------------------------------
    def hello_records(self, timeout_s: float = 180.0) -> list:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            recs = [r for r in self.tap.records if r.get("path") == "/hello"]
            req_ids = {r["req_id"] for r in recs if r.get("dir") == "resp"
                       and r.get("http") == 200
                       and isinstance(r.get("body"), dict)
                       and r["body"].get("ok") is True}
            if req_ids:
                return [r for r in recs if r.get("req_id") in req_ids]
            time.sleep(0.1)
        return [r for r in self.tap.records if r.get("path") == "/hello"]

    def _wait_op(self, op_id: str, timeout_s: float = 120.0) -> dict:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            op = self.backend.ops.get(op_id)
            if op and op.get("state") in ("observado", "parcial", "fallido"):
                return dict(op)
            time.sleep(0.05)
        return dict(self.backend.ops.get(op_id) or {})

    def apply_doc(self, doc: dict):
        since = self._tap_mark()
        snap_rev, snap_hash = 1, "0" * 64
        with self.backend.store.lock:
            snap = self.backend.store.snapshot()
            snap_rev, snap_hash = snap["rev"], snap["hash"]
        status, body = 0, {}
        for _try in range(30):
            status, body = self._http("POST", "/api/apply",
                                      {"doc_id": doc["doc_id"], "rev": snap_rev,
                                       "hash": snap_hash})
            codes = [body.get("code")] if isinstance(body, dict) else []
            codes += [e.get("code") for e in (body.get("errors") or [])
                      if isinstance(e, dict)] if isinstance(body, dict) else []
            if "catalog_pending" not in codes:
                break
            time.sleep(2.0)  # el servidor aún sube el catálogo tras el hello
        records = []
        if status == 200 and isinstance(body, dict) and body.get("op_id"):
            self._wait_op(body["op_id"])
            time.sleep(0.3)
            ops = self._poll_ops(since)
            for op_id, op in ops.items():
                if op.get("verb") != "actor.apply":
                    continue
                rec, res = self._result_for(op_id, since, 5.0)
                if res is None:
                    continue
                records.append({
                    "kind": "actor.apply", "t_ms": float(rec["t_ms"]),
                    "op_id": op_id, "args": op.get("args"),
                    "status": res.get("status"), "reason": res.get("reason"),
                    "read": res.get("read"),
                })
        records.sort(key=lambda r: (r["args"] or {}).get("a_lid", ""))
        return status, body, records, self.delivered_since(since)

    def apply_actor(self, args: dict):
        since = self._tap_mark()
        ok, order = self.bridge.enqueue_order("actor.apply",
                                              copy.deepcopy(args), internal=True)
        if not ok:
            return {"kind": "actor.apply", "t_ms": self.now_ms(), "op_id": "",
                    "args": copy.deepcopy(args), "status": "error",
                    "reason": "wire_cap_exceeded",
                    "read": {"actors": [], "gestures": []}}
        order["f2"] = True
        order["purpose"] = "f3_runner"
        rec, res = self._result_for(order["op_id"], since, 60.0)
        if res is None:
            return {"kind": "actor.apply", "t_ms": self.now_ms(),
                    "op_id": order["op_id"], "args": copy.deepcopy(args),
                    "status": "error", "reason": "sin_resultado",
                    "read": {"actors": [], "gestures": []}}
        return {"kind": "actor.apply", "t_ms": float(rec["t_ms"]),
                "op_id": order["op_id"], "args": copy.deepcopy(args),
                "status": res.get("status"), "reason": res.get("reason"),
                "read": res.get("read")}

    def observe(self) -> dict:
        self._http("POST", "/api/actors/observe", {"doc_id": self._doc_id})
        deadline = time.monotonic() + 10.0
        last = None
        while time.monotonic() < deadline:
            _st, body = self._http("GET", "/api/actors/observation")
            obs = body.get("observation") if isinstance(body, dict) else None
            if isinstance(obs, dict):
                last = obs
                ticks = [r[9] for r in obs.get("actors") or []
                         if isinstance(r, list) and len(r) > 9]
                # Solo vale una foto con tick nuevo respecto a la anterior
                # devuelta: si no, el muestreo duplicaría muestras.
                if ticks and max(ticks) > getattr(self, "_last_obs_tick", -1):
                    self._last_obs_tick = max(ticks)
                    return obs
            time.sleep(0.05)
        return last if isinstance(last, dict) else {"actors": [], "gestures": []}

    def reset_scene(self):
        since = self._tap_mark()
        status, body = self._http("POST", "/api/reset", {"doc_id": self._doc_id})
        if status != 200 or not isinstance(body, dict) or not body.get("op_id"):
            return None
        self._wait_op(body["op_id"], timeout_s=60.0)
        time.sleep(0.3)
        for op_id, op in self._poll_ops(since).items():
            if op.get("verb") != "actor.reset":
                continue
            rec, res = self._result_for(op_id, since, 5.0)
            if res is None:
                continue
            return {"t_ms": float(rec["t_ms"]), "verb": "actor.reset",
                    "op_id": op_id, "status": res.get("status"),
                    "reason": res.get("reason"), "read": res.get("read")}
        return None

    def apply_doc_without_adapter(self, doc: dict):
        since = self._tap_mark()
        with self.backend.store.lock:
            snap = self.backend.store.snapshot()
        status, body = self._http("POST", "/api/apply",
                                  {"doc_id": doc["doc_id"], "rev": snap["rev"],
                                   "hash": snap["hash"]})
        time.sleep(0.5)
        return status, body, self.delivered_since(since)


# ---------------------------------------------------------------------------
# Escenario §9 (único para seco y real)
# ---------------------------------------------------------------------------

class Runner:
    def __init__(self, run_dir: Path, peer_factory, *, catalog=None,
                 sample_period_s: float = 0.0, deadline_s: float = GLOBAL_BUDGET_S):
        self.run_dir = Path(run_dir)
        self.peer_factory = peer_factory
        self.catalog = catalog if catalog is not None else load_catalog()
        self.base_doc = load_base_doc()
        # Periodo entre inicios de lectura (0 en seco: el reloj es virtual y
        # cada observe() avanza SAMPLE_DT_MS). En real, 0,4 s = 2,5 Hz, por
        # encima del 1 Hz que exigen judge_hold/judge_roam (hueco <= 1000 ms
        # entre ticks consecutivos de las muestras).
        self.sample_period_s = float(sample_period_s)
        self._wall_t0 = time.monotonic()
        self.deadline_s = float(deadline_s)
        # Pares (tick de servidor, t_ms del arnés) de cada actor.observe del
        # arranque: la correspondencia con la que se traduce el t= del
        # script log a t_ms (ver tick_offset_ms).
        self._tick_anchors: list = []

    def _over_deadline(self) -> bool:
        return (time.monotonic() - self._wall_t0) > self.deadline_s

    def _note_anchor(self, read, t_ms: float) -> None:
        if not isinstance(read, dict):
            return
        for row in read.get("actors") or []:
            if isinstance(row, list) and len(row) > 9 \
                    and isinstance(row[9], (int, float)) \
                    and not isinstance(row[9], bool):
                self._tick_anchors.append((float(row[9]), float(t_ms)))

    def _obs_line(self, peer, read) -> dict:
        t_ms = float(peer.now_ms())
        self._note_anchor(read, t_ms)
        return {"kind": "observe", "t_ms": t_ms,
                "verb": "actor.observe", "status": "done",
                "read": copy.deepcopy(read)}

    def _pace(self, slot: list) -> None:
        """Espera hasta el siguiente inicio pautado sin acumular retraso.

        `slot[0]` es el instante monotónico del siguiente inicio. Si una
        lectura tardó más que el periodo, el hueco perdido se descarta
        (slot = ahora) en vez de encadenar lecturas de recuperación: el
        ritmo se reanuda desde ahora y ninguna deuda se arrastra.
        """
        if self.sample_period_s <= 0:
            return
        slot[0] += self.sample_period_s
        delay = slot[0] - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        else:
            slot[0] = time.monotonic()

    def _sample(self, peer, lid, *, min_span_ms=None, until=None,
                max_wall_s=180.0, max_steps=None):
        """Muestrea `actor.observe` a >= 1 Hz y devuelve líneas `observe`.

        Los inicios de lectura van pautados cada `sample_period_s` desde un
        reloj absoluto (ver `_pace`), así el hueco entre ticks de muestras
        consecutivas queda muy por debajo de los 1000 ms de los jueces
        aunque cada lectura tarde.
        """
        lines = []
        wall0 = time.monotonic()
        slot = [wall0]
        first_tick = None
        steps = 0
        while True:
            read = peer.observe()
            row = row_for(read, lid)
            steps += 1
            if row is not None and lines:
                prev = row_for(lines[-1]["read"], lid)
                if prev is not None and row[9] <= prev[9]:
                    # Lectura repetida del peer real (la foto aún no cambió):
                    # no es una muestra nueva y rompería la serie creciente.
                    if time.monotonic() - wall0 > max_wall_s or self._over_deadline():
                        break
                    self._pace(slot)
                    continue
            lines.append(self._obs_line(peer, read))
            if row is not None:
                if first_tick is None:
                    first_tick = row[9]
                if until is not None and until(lines, read):
                    break
                if min_span_ms is not None and first_tick is not None \
                        and row[9] - first_tick >= min_span_ms:
                    break
            if max_steps is not None and steps >= max_steps:
                break
            if time.monotonic() - wall0 > max_wall_s or self._over_deadline():
                break
            self._pace(slot)
        return lines

    # -- fases ---------------------------------------------------------------
    def run_boot(self, peer, boot_dir: Path, *, with_adapter: bool):
        boot_dir.mkdir(parents=True, exist_ok=True)
        doc = self.base_doc
        hellos = peer.hello_records(timeout_s=180.0 if peer.name == "real" else 5.0)
        write_jsonl(boot_dir / "hello.jsonl", hellos)
        if not with_adapter:
            status, body, delivered = peer.apply_doc_without_adapter(doc)
            write_json(boot_dir / "c5_apply.json", {
                "t_ms": float(peer.now_ms()), "doc_id": doc["doc_id"],
                "actor_count": sum(1 for e in doc["entities"]
                                   if e.get("kind") == "actor"),
                "http_status": int(status), "body": body,
                "delivered_orders": delivered,
            })
            return

        wa = boot_dir
        self._tick_anchors = []
        # C1: apply de la escena básica (act-01 y act-02).
        _st, _body, records, _dl = peer.apply_doc(doc)
        write_jsonl(wa / "c1_apply.jsonl", records)

        # C2 normal: ONCE de act-01 con sus dos marcas de la fixture.
        act01 = next(e for e in doc["entities"] if e["id"] == "act-01")
        marks = [{"x": float(m["x"]), "z": float(m["z"])} for m in act01["marks"]]
        final = marks[-1]

        def _settled(lines, read):
            row = row_for(read, "act-01")
            if row is None:
                return False
            rows = [row_for(ln["read"], "act-01") for ln in lines]
            rows = [r for r in rows if r is not None]
            if not rows:
                return False
            arrived = [r for r in rows
                       if math.hypot(r[2] / 1000.0 - final["x"],
                                     r[4] / 1000.0 - final["z"]) < 0.5]
            if arrived and row[9] - arrived[0][9] >= 10000:
                return True
            # Tope por reloj del peer (en seco es virtual): si no llega,
            # el oráculo decide con la serie ya muestreada.
            return rows[-1][9] - rows[0][9] >= 40000

        lines = self._sample(peer, "act-01", until=_settled, max_wall_s=240.0)
        write_jsonl(wa / "c2_once_normal.jsonl",
                    [{"kind": "meta", "lid": "act-01", "behaviour": "ONCE",
                      "marks": marks}] + lines)

        # C2 imposible: misma orden ONCE con la marca imposible del contrato.
        imp_doc = doc_variant(doc, "act-01", marks=[dict(IMPOSSIBLE_MARK)],
                              gestures=[])
        peer.apply_actor(actor_order_for(imp_doc, "act-01", self.catalog))

        def _unreachable(lines, read):
            row = row_for(read, "act-01")
            if row is not None and row[7] == 0 and row[8] == "unreachable":
                return True
            # Sin unreachable, hay que cubrir de sobra la ventana de
            # atasco (STUCK_MS = 5000) para que el oráculo decida
            # FALLA/INCONCLUSO; el motor falso atasca al acercarse.
            rows = [row_for(ln["read"], "act-01") for ln in lines]
            rows = [r for r in rows if r is not None]
            return len(rows) >= 2 and rows[-1][9] - rows[0][9] >= 80000

        lines = self._sample(peer, "act-01", until=_unreachable,
                             max_wall_s=180.0)
        write_jsonl(wa / "c2_once_impossible.jsonl",
                    [{"kind": "meta", "lid": "act-01", "behaviour": "ONCE",
                      "mark_i": 0, "mark": dict(IMPOSSIBLE_MARK)}] + lines)

        # C3: los 8 gestos del catálogo, uno a uno (act-01 en HOLD, t=0).
        trials = []
        for emote in self.catalog["emotes"]:
            gdoc = doc_variant(doc, "act-01", behaviour="HOLD", marks=[],
                               gestures=[{"emote": emote, "t": 0}])
            peer.apply_actor(actor_order_for(gdoc, "act-01", self.catalog))

            def _finished(lines, read, _e=emote):
                evs = gesture_events(read, "act-01", 0)
                if any(ev[2] in ("finished", "canceled", "rejected",
                                 "expired") for ev in evs):
                    return True
                rows = [row_for(ln["read"], "act-01") for ln in lines]
                rows = [r for r in rows if r is not None]
                return len(rows) >= 2 and rows[-1][9] - rows[0][9] >= 30000

            lines = self._sample(peer, "act-01", until=_finished,
                                 max_wall_s=60.0)
            final_read = lines[-1]["read"] if lines else peer.observe()
            trial = {"kind": "gesture_trial", "emote": emote, "lid": "act-01",
                     "gi": 0, "t_ms": float(peer.now_ms()), "read": final_read}
            trials.append(trial)
        # c3_gestures.jsonl se escribe tras el reset, cuando ya se ha leído
        # el script log y se conoce el ent de exp_spawn de cada lid.

        # C4 HOLD: act-02 lleva HOLD desde la escena base; 10 s de muestreo.
        hold_lines = self._sample(peer, "act-02", min_span_ms=10000,
                                  max_wall_s=60.0)
        write_jsonl(wa / "c4_hold.jsonl",
                    [{"kind": "meta", "lid": "act-02", "behaviour": "HOLD"}]
                    + hold_lines)

        # C4 ROAM: act-01 en ROAM con el radio de la escena (15 m), 10 min
        # del reloj del peer (en seco, virtual; en real, 600 s de partida).
        rdoc = doc_variant(doc, "act-01", behaviour="ROAM", marks=[], gestures=[])
        peer.apply_actor(actor_order_for(rdoc, "act-01", self.catalog))
        roam_lines = self._sample(peer, "act-01", min_span_ms=600000,
                                  max_wall_s=660.0)
        write_jsonl(wa / "c4_roam.jsonl",
                    [{"kind": "meta", "lid": "act-01", "behaviour": "ROAM",
                      "p0": {"x": float(act01["x"]), "z": float(act01["z"])},
                      "radius_m": float(act01["roam"])}] + roam_lines)

        # C3 reset: gesto en vuelo + actor.reset (vía reset de escena).
        rdoc2 = doc_variant(doc, "act-01", behaviour="HOLD", marks=[],
                            gestures=[{"emote": "EmoteClap", "t": 0}])
        peer.apply_actor(actor_order_for(rdoc2, "act-01", self.catalog))
        pre = None
        wall0 = time.monotonic()
        slot = [wall0]
        pre_steps = 0
        while time.monotonic() - wall0 < 60.0 and pre_steps < 120 \
                and not self._over_deadline():
            pre_steps += 1
            read = peer.observe()
            self._note_anchor(read, float(peer.now_ms()))
            evs = gesture_events(read, "act-01", 0)
            states = [ev[2] for ev in evs]
            if "requested" in states and not any(
                    s in ("finished", "canceled", "rejected", "expired")
                    for s in states):
                pre = {"t_ms": float(peer.now_ms()), "status": "done",
                       "read": copy.deepcopy(read)}
                break
            self._pace(slot)
        if pre is None:
            read = peer.observe()
            self._note_anchor(read, float(peer.now_ms()))
            pre = {"t_ms": float(peer.now_ms()), "status": "done",
                   "read": copy.deepcopy(read)}
        reset_op = peer.reset_scene()
        start_t = float(pre["t_ms"])
        if reset_op is not None:
            # Ventana de observación tras el reset: >= 5000 ms (§6 regla 3).
            peer.idle(5500.0)
        # Script log del arranque 1 (en real, el tramo nuevo de los
        # script_*.log del perfil; en seco, el log falso del peer): ancla
        # actor_id = ent de exp_spawn del lid y eventos EmoteCB con el t=
        # del servidor traducido a t_ms del arnés (tick_offset_ms).
        spawns, spawn_hist, raw_cbs = parse_exp_log(peer.script_log_lines())
        offset = tick_offset_ms(self._tick_anchors)
        for trial in trials:
            if trial["lid"] in spawns:
                trial["actor_id"] = spawns[trial["lid"]]
        write_jsonl(wa / "c3_gestures.jsonl", trials)
        if reset_op is not None:
            reset_doc = {
                "lid": "act-01", "gi": 0, "emote": "EmoteClap",
                "pre_reset_observe": pre,
                "reset_op": reset_op,
                "observe_window": {"start_t_ms": start_t,
                                   "end_t_ms": float(peer.now_ms())},
            }
            if "act-01" in spawns:
                reset_doc["actor_id"] = spawns["act-01"]
                reset_doc["actor_id_source"] = "exp_spawn_ent"
            write_json(wa / "c3_reset.json", reset_doc)
        if offset is not None:
            cb_events = []
            for raw in raw_cbs:
                # Con lid conocido manda el ent del exp_spawn de ese lid
                # vigente en el tick del evento; con lid=- (actor ya fuera
                # del motor) manda el ent de la propia línea, que puede ser
                # el del actor reseteado.
                actor_id = raw["ent"] if raw["lid"] == "-" else (
                    spawn_ent_at(spawn_hist, raw["lid"], raw["tick_ms"])
                    or raw["ent"])
                cb_events.append({
                    "t_ms": float(raw["tick_ms"]) + offset,
                    "ev": "bound",
                    "actor_id": actor_id,
                    "cb_inst_id": int(raw["cb_inst_id"]),
                    "gesture_id": int(raw["gesture_id"]),
                })
            if cb_events:
                write_jsonl(wa / "emote_cb.jsonl", cb_events)

    def run(self, manifest: dict) -> Path:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        peer1 = self.peer_factory(with_adapter=True)
        try:
            self.run_boot(peer1, self.run_dir / "with_adapter", with_adapter=True)
        finally:
            peer1.close()
        peer2 = self.peer_factory(with_adapter=False)
        try:
            self.run_boot(peer2, self.run_dir / "without_adapter",
                          with_adapter=False)
        finally:
            peer2.close()
        write_json(self.run_dir / "manifest.json", manifest)
        verdict = f3_eval().evaluate(self.run_dir)
        write_json(self.run_dir / "verdict.json", verdict)
        return self.run_dir


# ---------------------------------------------------------------------------
# Procedencia (manifest)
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


def build_manifest(*, boots: dict, git_head, git_dirty: bool,
                   core_sha: str, adapter_sha: str, dry: bool) -> dict:
    manifest = {
        "schema": "dsbx-f3-evidence/1",
        "git_head": git_head,
        "git_dirty": bool(git_dirty),
        "build": "diag",
        "pbo_sha256": {"core": core_sha, "adapter": adapter_sha},
        "boots": boots,
        "director_uid": None,
    }
    if dry:
        # Corrida seca: procedencia sintética declarada (ver LEEME_f3.md).
        manifest["dry"] = True
    return manifest


# ---------------------------------------------------------------------------
# Modos seco y real
# ---------------------------------------------------------------------------

def run_dry(out_dir: Path, *, peer_factory=None) -> dict:
    """Corrida completa sin DayZ: peer falso, evidencia y verdict.json."""
    out_dir = Path(out_dir)
    catalog = load_catalog()
    boots = {}
    t_wall = {}
    for name in ("with_adapter", "without_adapter"):
        boots[name] = {
            "mod_arg": "@CF;@Dabs Framework;@DayZ-Expansion-Core;"
                       "@DayZ-Expansion-AI;@DayZSandbox"
                       + (";@DayZSandbox_Expansion" if name == "with_adapter" else ""),
            "started_utc": _utc_iso(), "t0_ms": 0.0, "t0_wall": _wall_hhmmss_mmm(),
        }
    head, _dirty = git_provenance(REPO_ROOT)
    manifest = build_manifest(
        boots=boots, git_head=head or "0" * 40, git_dirty=False,
        core_sha=sha256_file(REPO_ROOT / "DayZSandbox" / "config.cpp"),
        adapter_sha=sha256_file(REPO_ROOT / "DayZSandbox_Expansion" / "config.cpp"),
        dry=True)

    def factory(with_adapter=True):
        if peer_factory is not None:
            return peer_factory(with_adapter=with_adapter)
        if with_adapter:
            return FakePeer(catalog)
        return _FakeBoot2Peer(catalog)

    runner = Runner(out_dir, factory, catalog=catalog, sample_period_s=0.0)
    runner.run(manifest)
    return f3_eval().evaluate(out_dir)


class _FakeBoot2Peer(FakePeer):
    """Segundo arranque falso: motor "none" y apply rechazado (C5)."""

    def __init__(self, catalog, faults=None):
        super().__init__(catalog, faults=faults)
        self._inst = secrets.token_hex(16)
        self._epoch = secrets.token_hex(16)

    def hello_records(self, timeout_s: float = 5.0) -> list:
        recs = super().hello_records(timeout_s)
        recs[0]["body"]["actor_engine"] = \
            self.faults.get("boot2_engine", "none")
        recs[0]["body"]["modset"] = ["DayZSandbox"]
        return recs

    def apply_doc_without_adapter(self, doc: dict):
        return super().apply_doc_without_adapter(doc)


def _server_ctl(args: list, timeout_s: float = 300.0) -> dict:
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-File", str(args[0])] + [str(a) for a in args[1:]]
    out = subprocess.run(cmd, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=timeout_s)
    if out.returncode != 0:
        raise RuntimeError("f2p_server_ctl rc=%s: %s"
                           % (out.returncode, (out.stderr or out.stdout)[:500]))
    found = {}
    for line in (out.stdout or "").splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and "pid" in data and data.get("role") != "client":
            found = data
    return found


def run_real(args) -> dict:
    out_dir = Path(args.out)
    work = Path(args.work_root)
    work.mkdir(parents=True, exist_ok=True)
    catalog = load_catalog()
    base_doc = load_base_doc()
    ctl = Path(args.server_ctl)
    state = {"pid": 0, "start_time": ""}
    boots: dict[str, dict] = {}
    peers: list[RealPeer] = []

    def _ctl(action, server_args, mod_arg):
        found = _server_ctl([
            ctl, "-Action", action,
            "-ServerExe", args.server_exe, "-ServerArgs", server_args,
            "-WorkingDir", args.working_dir, "-ProfileDir", args.server_profile,
            "-ServerPid", str(state["pid"]), "-ServerStart", state["start_time"],
            "-Port", str(args.port),
        ])
        if action in ("start", "restart") and found:
            state["pid"] = int(found.get("pid") or 0)
            state["start_time"] = str(found.get("start_time") or "")
        (work / "f3_pids_final.json").write_text(
            json.dumps({"server": dict(state)}, ensure_ascii=False) + "\n",
            encoding="utf-8", newline="\n")
        return found

    head = args.git_head
    dirty = bool(args.git_dirty)
    if not head:
        head, dirty = git_provenance(REPO_ROOT)
    manifest_holder: dict[str, dict] = {}

    def factory(with_adapter=True):
        if with_adapter:
            mod_arg, srv_args = args.mod_with, args.server_args_with
        else:
            mod_arg, srv_args = args.mod_without, args.server_args_without
        if not with_adapter:
            # Boot 2: primero se para el servidor del boot 1 (WM_CLOSE por
            # server_ctl) para que el nuevo lea el dsbx_peer.json nuevo.
            _ctl("stop", args.server_args_with, args.mod_with)
            for peer in peers:
                peer.close()
            peers.clear()
        boot_t0 = time.monotonic()
        peer = RealPeer(work_dir=work / ("boot_with" if with_adapter else "boot_without"),
                        server_profile=args.server_profile, catalog=catalog)
        peer.start(base_doc)
        peers.append(peer)
        boots["with_adapter" if with_adapter else "without_adapter"] = {
            "mod_arg": mod_arg, "started_utc": _utc_iso(),
            "t0_ms": (boot_t0 - factory.wall_t0) * 1000.0
            if hasattr(factory, "wall_t0") else 0.0,
            "t0_wall": _wall_hhmmss_mmm(),
        }
        # Backend+tap+dsbx_peer.json ya están: ahora sí, el servidor (WMI).
        _ctl("start", srv_args, mod_arg)
        return peer

    factory.wall_t0 = time.monotonic()
    try:
        runner = Runner(out_dir, factory, catalog=catalog,
                        sample_period_s=SAMPLE_PERIOD_S)
        # El manifiesto se escribe al final de Runner.run; se construye
        # aquí con los boots ya conocidos tras cada arranque mediante un
        # cierre diferido: Runner.run lo recibe por referencia y los
        # boots se rellenan durante la corrida.
        manifest_holder["manifest"] = build_manifest(
            boots=boots, git_head=head or "0" * 40, git_dirty=dirty,
            core_sha=sha256_file(Path(args.core_pbo)),
            adapter_sha=sha256_file(Path(args.adapter_pbo)), dry=False)
        runner.run(manifest_holder["manifest"])
    finally:
        for peer in peers:
            peer.close()
        try:
            _ctl("stop", args.server_args_with, args.mod_with)
        except Exception:
            pass
    return f3_eval().evaluate(out_dir)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Runner de la partida F3 (§9).")
    p.add_argument("--dry", action="store_true", help="peer falso, sin DayZ")
    p.add_argument("--real", action="store_true", help="servidor DayZ real")
    p.add_argument("--out", required=True, help="carpeta de evidencia (nueva)")
    p.add_argument("--work-root", default="", help="carpeta de trabajo (real)")
    p.add_argument("--server-ctl", default=str(QA_DIR / "live" / "f2p_server_ctl.ps1"))
    p.add_argument("--server-exe", default="")
    p.add_argument("--server-args-with", default="")
    p.add_argument("--server-args-without", default="")
    p.add_argument("--mod-with", default="")
    p.add_argument("--mod-without", default="")
    p.add_argument("--working-dir", default="")
    p.add_argument("--server-profile", default="")
    p.add_argument("--core-pbo", default="")
    p.add_argument("--adapter-pbo", default="")
    p.add_argument("--port", type=int, default=2302)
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
            args.work_root = str(Path(args.out).parent / "f3-work")
        verdict = run_real(args)
    print(json.dumps({"verdict": verdict["verdict"],
                      "exit_code": verdict["exit_code"],
                      "criteria": {k: v["verdict"]
                                   for k, v in verdict["criteria"].items()}},
                     ensure_ascii=False, sort_keys=True))
    return int(verdict["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
