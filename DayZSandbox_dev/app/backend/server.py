"""Backend local de Sandbox (F1a): API HTTP y SSE sobre el almacén.

Uso, desde DayZSandbox_dev/:  python app/backend/server.py --config backend.json [--port N]
Solo biblioteca estándar. Brief: plans/2026-11-11-m1-f1a-brief.md §5.
"""
import argparse
import hashlib
import hmac
import json
import math
import os
import queue
import re
import secrets
import sys
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from app.backend.store import Store  # noqa: E402
from app.backend.lease import Leases  # noqa: E402
from app.backend.profile import Profile  # noqa: E402
from app.backend.bridge import Bridge  # noqa: E402
from app.backend.scene_live import SceneLive  # noqa: E402
from app.backend.camera_live import CameraLive  # noqa: E402
from app.backend.env_live import EnvLive  # noqa: E402
from app.backend.take_live import TAKE_LIVE, TakeLive  # noqa: E402
from app.version import VERSION  # noqa: E402

MAX_BODY = 1024 * 1024
CLIENT_QUEUE = 1000
PING_S = 15
TAKE_LOCKED = ("armada", "rodando")
MAP_WORLD_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
WAIT_MAX = 30
TICKET_TTL_S = 60.0  # vida de un tique de entrada (un solo uso)
DRAIN_S = 2.0  # tope total para descartar el cuerpo de un POST rechazado (C-02)
HUMAN = {"role": "human", "id": "web"}
AI = {"role": "ai", "id": "mcp"}
# Órdenes al juego: la persona siempre; la IA, solo con el permiso de sesión (I6).
GAME_PATHS = frozenset((
    "/api/apply", "/api/reset", "/api/camera/play", "/api/camera/stop", "/api/camera/free",
    "/api/env/apply", "/api/take/prepare", "/api/take/go", "/api/take/stop", "/api/take/repeat"))
TAKE_PATHS = frozenset(("/api/take/go", "/api/take/stop"))  # lo único que cabe con una toma viva

STATUS = {
    "conflict": 409, "stale_base": 409, "stale_apply": 409, "doc_changed": 409,
    "request_conflict": 409, "take_locked": 409, "ai_paused": 409, "ai_disconnected": 409,
    "already_reverted": 409, "nothing_to_undo": 409, "nothing_to_redo": 409,
    "entity_gone": 409, "busy_human": 409, "lease_expired": 409,
    "bad_op": 422, "invalid": 422, "bad_base": 422,
    "unauthorized": 401, "forbidden": 403, "author_mismatch": 403, "csrf_failed": 403,
    "bad_request": 400, "not_found": 404, "map_missing": 404, "internal": 500,
    "queue_full": 409, "wire_cap_exceeded": 500,
    "expansion_unavailable": 422, "actor_invalid": 422, "catalog_pending": 409,
    "map_mismatch": 409,
    "unknown_class": 422, "out_of_map": 422, "budget_exceeded": 422,
    "plan_too_large": 422, "scene_unsupported": 409,
    "client_not_in_game": 409, "camera_busy": 409,
    "env_busy": 409, "server_not_ready": 409,
    "no_director": 409, "take_busy": 409, "take_state": 409, "scene_not_observed": 409,
}


def now_ms():
    return int(time.time() * 1000)


def fail(code, msg, pointer=""):
    return {"ok": False, "code": code, "pointer": pointer, "msg": msg}


def _strip_weak_etag(tag):
    """Devuelve el opaque-tag entre comillas si es un entity-tag RFC 9110 válido, o None."""
    t = tag.strip()
    if t.startswith("W/"):
        t = t[2:]
    if len(t) >= 2 and t[0] == '"' and t[-1] == '"':
        return t
    return None


def _if_none_match_matches(header_values, current_etag):
    """Evalúa If-None-Match para GET/HEAD según RFC 9110 §13.1.2 (lista, W/ débil y *)."""
    if not header_values:
        return False
    target = _strip_weak_etag(current_etag)
    if target is None:
        return False
    values = [header_values] if isinstance(header_values, str) else list(header_values)
    combined = ",".join(values).strip()
    if not combined:
        return False
    if combined == "*":
        return True
    i = 0
    n = len(combined)
    while i < n:
        while i < n and combined[i] in " \t,":
            i += 1
        if i >= n:
            break
        if combined[i] == "*":
            # RFC 9110 §13.1.2: "*" solo vale como valor completo de la cabecera (arriba);
            # dentro de una lista no es un entity-tag y no coincide con nada.
            while i < n and combined[i] != ",":
                i += 1
            continue
        start = i
        if combined.startswith("W/", i):
            i += 2
        if i < n and combined[i] == '"':
            i += 1
            while i < n and combined[i] != '"':
                i += 1
            if i >= n:
                break
            i += 1
            token = combined[start:i]
            while i < n and combined[i] in " \t":
                i += 1
            if i < n and combined[i] != ",":
                while i < n and combined[i] != ",":
                    i += 1
                continue
            if _strip_weak_etag(token) == target:
                return True
        else:
            while i < n and combined[i] != ",":
                i += 1
    return False


class WebServer(ThreadingHTTPServer):
    # Con la cola de 5 que trae Python, Windows rechaza la sexta o séptima conexión de una ráfaga: la carga de la
    # web más una IA ya la llenan. Tiene que estar puesta antes de abrir el puerto.
    request_queue_size = 128


class Backend:
    """Une el almacén con HTTP: credenciales, gate (pausa y toma), cola de órdenes y SSE."""

    def __init__(self, store, human_key, ai_key, port=0, horizon=1000, log=None, clock=time.monotonic,
                 web_root=None, bridge_port=None, peer_key=None, bridge_kwargs=None,
                 profile_path=None, schema_path=None, map_dir=None, map_world=None):
        if not human_key or not ai_key or human_key == ai_key:
            raise ValueError("human_key y ai_key deben ser distintas y no vacías")
        if peer_key is not None and (not peer_key or peer_key == human_key or peer_key == ai_key):
            raise ValueError("human_key, ai_key y peer_key deben ser distintas y no vacías")
        if bridge_port is not None and not peer_key:
            raise ValueError("human_key, ai_key y peer_key deben ser distintas y no vacías")
        self.profile = Profile(store, profile_path=profile_path, schema_path=schema_path)
        self.store = store
        self.clock = clock
        self.web_root = web_root
        self.map_dir = map_dir
        self.map_world = map_world or "chernarusplus"
        self.sessions = {}
        self._sessions_lock = threading.Lock()
        self._tickets = {}  # tique de entrada -> caducidad en clock()
        self.op_mono = {}
        self.drain_s = DRAIN_S
        self._keys = ((human_key, HUMAN), (ai_key, AI))
        self.horizon = horizon
        self.log = log if log is not None else sys.stderr
        self.paused = False
        self.ai_last_call = None  # clock() de la última petición de la IA (F6-web parte 2 §2.1)
        self.ai_revoked = False  # «Desconectar» (plan de coedición §2.3): hasta reiniciar el backend
        self.ai_granted = False  # permiso de sesión (I6): solo en memoria, así que un reinicio lo apaga
        self.ai_clients = set()  # colas SSE abiertas con la clave de la IA
        self.take_state = "libre"
        self.seq = 0
        self.ring = deque(maxlen=horizon)  # (seq, tipo, data_json)
        self.clients = set()
        self.ops = {}  # op_id -> {op_id, state, rev, hash, at_ms}
        self._op_n = 0
        store.gate = self._gate
        store.on_commit = self._on_commit
        self.leases = Leases(clock=clock)
        self.changed = threading.Condition(store.lock)  # despierta a /api/scene/changes
        store.busy = self._busy
        self.httpd = WebServer(("127.0.0.1", port), Handler)
        self.httpd.daemon_threads = True
        self.httpd.block_on_close = False
        self.httpd.backend = self
        self.bridge = None
        self.scene_live = None
        self.camera_live = None
        self.env_live = None
        self.take_live = None
        self.observation = None
        if bridge_port is not None:
            self.bridge = Bridge(self, peer_key, port=bridge_port, clock=self.clock,
                                 log=self.log, **(bridge_kwargs or {}))
            self.scene_live = SceneLive(self.bridge)
            self.camera_live = CameraLive(self.bridge)
            self.env_live = EnvLive(self.bridge)
            self.take_live = TakeLive(self.bridge)

    @property
    def port(self):
        return self.httpd.server_address[1]

    def serve_forever(self):
        self.httpd.serve_forever(poll_interval=0.1)

    def shutdown(self):
        if self.bridge is not None:
            self.bridge.shutdown()
        self.httpd.shutdown()
        with self.store.lock:
            for q in list(self.clients):
                self._close_client(q)
        self.httpd.server_close()

    # --- dentro del candado del almacén -------------------------------
    def _gate(self, author):
        if self.take_state in TAKE_LOCKED:
            return "take_locked"
        if author["role"] == "ai" and self.paused:
            return "ai_paused"
        return None

    def _on_commit(self, record):
        self._emit("scene.commit", record)
        self.changed.notify_all()

    def _busy(self, author, fp):
        self.expire_leases()
        if author["role"] == "ai" and self.leases.busy(fp):
            return "busy_human"
        return None

    def expire_leases(self):
        with self.store.lock:
            for l in self.leases.expire():
                self._emit("lease.state", {"lease_id": l["lease_id"], "target": l["target"],
                                           "field": l["field"], "state": "caducada"})

    def lease_take(self, target, field):
        with self.store.lock:
            doc = self.store.snapshot()["doc"]
            ids = {e["id"] for e in doc["entities"]} | {c["id"] for c in doc["cameras"]} | {"ambiente"}
            if target not in ids:
                return fail("entity_gone", "No existe " + target, "/target")
            self.expire_leases()
            l = self.leases.take(target, field)
            self._emit("lease.state", {"lease_id": l["lease_id"], "target": target, "field": field, "state": "viva"})
            return {"ok": True, "lease_id": l["lease_id"], "expires_in": self.leases.ttl}

    def lease_renew(self, lease_id):
        with self.store.lock:
            self.expire_leases()
            if self.leases.renew(lease_id) is None:
                return fail("lease_expired", "El préstamo caducó o no existe")
            return {"ok": True, "expires_in": self.leases.ttl}

    def lease_release(self, lease_id):
        with self.store.lock:
            self.expire_leases()
            l = self.leases.release(lease_id)
            if l is not None:
                self._emit("lease.state", {"lease_id": lease_id, "target": l["target"],
                                           "field": l["field"], "state": "soltada"})
            return {"ok": True}

    def changes(self, since_rev, timeout_s):
        with self.store.lock:
            rev = self.store.snapshot()["rev"]
            if since_rev > rev:
                return fail("bad_base", "since_rev futura", "/since_rev")
            recs = self.store.records_since(since_rev)
            if recs is None:
                r = fail("stale_base", "since_rev fuera del horizonte", "/since_rev")
                r["current"] = self.store.snapshot()
                return r
            if not recs and timeout_s > 0:
                self.changed.wait_for(lambda: self.store.records_since(since_rev) != [], timeout_s)
                recs = self.store.records_since(since_rev) or []
            snap = self.store.snapshot()
            return {"ok": True, "rev": snap["rev"], "hash": snap["hash"], "batches": recs}

    def apply_request(self, author, doc_id, rev, hash_):
        with self.store.lock:
            frozen = self.store.freeze(doc_id, rev, hash_)
            if not frozen.get("ok"):
                return frozen
            self._emit("apply.request", {"rev": rev, "hash": hash_, "author": author, "at_ms": now_ms()})
            return {"ok": True}

    def _emit(self, kind, data):
        self.seq += 1
        ev = (self.seq, kind, json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        self.ring.append(ev)
        for q in list(self.clients):
            try:
                q.put_nowait(ev)
            except queue.Full:
                self._close_client(q)

    def _close_client(self, q):
        self.clients.discard(q)
        while True:  # deja sitio para el aviso de cierre
            try:
                q.get_nowait()
            except queue.Empty:
                break
        q.put_nowait(None)

    def subscribe(self, last_event_id):
        """Devuelve la cola del cliente, ya con la repetición o la instantánea."""
        q = queue.Queue(maxsize=CLIENT_QUEUE)
        with self.store.lock:
            first = self.ring[0][0] if self.ring else self.seq + 1
            if last_event_id is not None and first - 1 <= last_event_id <= self.seq \
                    and self.seq - last_event_id <= CLIENT_QUEUE:
                replay = 0
                for ev in self.ring:
                    if ev[0] > last_event_id:
                        q.put_nowait(ev)
                        replay += 1
                q.replay_after = replay
            else:
                snap = self.store.snapshot()
                now = self.clock()
                ops = []
                for op in self.ops.values():
                    item = dict(op)
                    item["age_ms"] = int((now - self.op_mono.get(op["op_id"], now)) * 1000)
                    ops.append(item)
                data = {"rev": snap["rev"], "hash": snap["hash"], "doc_id": snap["doc_id"],
                        "doc": snap["doc"], "ops": ops}
                q.put_nowait((self.seq, "snapshot", json.dumps(data, ensure_ascii=False, separators=(",", ":"))))
                q.replay_after = None
            self.clients.add(q)
        return q

    def unsubscribe(self, q):
        with self.store.lock:
            self.clients.discard(q)
            self.ai_clients.discard(q)

    def coedit_view(self):
        """GET /api/coedit (F6-web parte 2 §2.1): pausa, última llamada de la IA, pilas e historial."""
        with self.store.lock:
            paused = self.paused
            last = self.ai_last_call
        age = None if last is None else max(0, int((self.clock() - last) * 1000))
        view = {"ok": True, "paused": paused, "ai_last_call_age_ms": age, "ai_revoked": self.ai_revoked,
                "ai_granted": self.ai_granted}
        view.update(self.store.coedit_view(HUMAN))
        return view

    def set_paused(self, paused):
        with self.store.lock:
            self.paused = paused
            self._emit("ai.state", {"paused": paused})
        return {"ok": True, "paused": paused}

    def disconnect_ai(self):
        """POST /api/ai/disconnect: la clave de la IA deja de valer hasta reiniciar el backend."""
        with self.store.lock:
            self.ai_revoked = True
            self.ai_granted = False
            for q in list(self.ai_clients):
                self.ai_clients.discard(q)
                self._close_client(q)
            self._emit("ai.state", {"paused": self.paused, "revoked": True})
        return {"ok": True, "revoked": True}

    def set_granted(self, granted):
        """POST /api/ai/grant (I6): la IA puede aplicar y rodar, o deja de poder, desde ya."""
        with self.store.lock:
            if granted and self.ai_revoked:
                return fail("ai_disconnected", "La IA está desconectada hasta reiniciar el backend")
            self.ai_granted = granted
            self._emit("ai.state", {"paused": self.paused, "granted": granted})
        return {"ok": True, "granted": granted}

    def ai_view(self):
        """GET /api/ai: sus permisos y cómo van las últimas órdenes al juego."""
        with self.store.lock:
            return {"ok": True, "granted": self.ai_granted, "paused": self.paused,
                    "ops": [dict(op) for op in list(self.ops.values())[-10:]]}

    def denied(self, author, path):
        """Por qué este autor no puede dar esa orden al juego, o None. Con el candado tomado."""
        if author["role"] == "human":
            return None
        if author["role"] != "ai" or self.ai_revoked or not self.ai_granted:
            return fail("forbidden", "La persona no ha dado permiso a la IA para aplicar y rodar "
                                     "(web, pestaña IA)")
        if self.paused:
            return fail("ai_paused", "La IA está en pausa")
        if self.take_state in TAKE_LIVE and path not in TAKE_PATHS:
            return fail("take_locked", "Hay una toma en curso")
        return None

    def game_order(self, author, path, fn, *args):
        """Permiso y orden bajo el mismo candado: tras cortar el permiso no entra ninguna más."""
        with self.store.lock:
            return self.denied(author, path) or fn(*args)

    def set_op_state(self, op_id, state, origin, reason=None):
        with self.store.lock:
            op = self.ops[op_id]
            op["state"] = state
            op["origin"] = origin
            op["reason"] = reason
            op["at_ms"] = now_ms()
            self.op_mono[op_id] = self.clock()
            self._emit("op.state", dict(op))
            return dict(op)

    def apply(self, doc_id, rev, hash_):
        with self.store.lock:
            frozen = self.store.freeze(doc_id, rev, hash_)
            if not frozen.get("ok"):
                return frozen
            if self.bridge is not None and self.scene_live is not None \
                    and self.scene_live.server_has_scene_locked():
                # D1/A10: con un peer con escena, apply es una orden F2. SceneLive
                # valida (§4.1), crea la fila de la API y la encola; Backend no
                # crea otra fila.
                res = self.scene_live.prepare_apply_locked(
                    frozen["doc"], frozen["rev"], frozen["hash"])
                if not res.get("ok"):
                    return res
                if self.scene_live._scene_queue_len_locked() >= self.bridge.queue_max:
                    return fail("queue_full", "Cola del bridge llena")
                ok, order = self.scene_live.enqueue_apply_locked(
                    None, res["plan"], res["expectation"],
                    actor_orders=res.get("actor_orders"))
                if not ok:
                    return order
                return {"ok": True, "op_id": order["op_id"]}
            if self.bridge is not None and self.bridge.live_scene_count() >= self.bridge.queue_max:
                return fail("queue_full", "Cola del bridge llena")
            self._op_n += 1
            op = {"op_id": "op-%d" % self._op_n, "state": "pendiente",
                  "rev": frozen["rev"], "hash": frozen["hash"], "at_ms": now_ms(),
                  "origin": "backend", "reason": None}
            if self.bridge is not None:
                ok, info = self.bridge.enqueue_scene_apply(op["op_id"], doc_id,
                                                           frozen["rev"], frozen["hash"])
                if not ok:
                    self._op_n -= 1
                    return fail(info, "La orden no cabe en el cable")
            self.ops[op["op_id"]] = op
            self.op_mono[op["op_id"]] = self.clock()
            self._emit("op.state", dict(op))
            return {"ok": True, "op_id": op["op_id"]}

    def reset(self, doc_id):
        """POST /api/reset (§4.2/A11): delega en SceneLive; sin bridge, 409."""
        with self.store.lock:
            if self.bridge is None or self.scene_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            ok, info = self.scene_live.enqueue_reset_locked(None, doc_id)
            if not ok:
                return info
            return {"ok": True, "op_id": info["op_id"]}

    def request_observe(self, doc_id):
        """POST /api/observe (§4.2): lectura `now` interna a traves de SceneLive."""
        with self.store.lock:
            if self.bridge is None or self.scene_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.scene_live.request_observe_locked(doc_id)

    def request_actor_observe(self, doc_id):
        """POST /api/actors/observe (F3-offline-2 §5)."""
        with self.store.lock:
            if self.bridge is None or self.scene_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.scene_live.request_actor_observe_locked(doc_id)

    def get_actor_observation(self):
        """GET /api/actors/observation (F3-offline-2 §5): siempre 200, con null sin lectura."""
        if self.scene_live is None:
            return {"ok": True, "observation": None, "age_ms": None}
        with self.store.lock:
            return self.scene_live.actor_observation_locked()

    def request_camera_play(self, doc_id, cam_id, key=None):
        with self.store.lock:
            if self.bridge is None or self.camera_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.camera_live.request_play_locked(doc_id, cam_id, key)

    def request_camera_stop(self):
        with self.store.lock:
            if self.bridge is None or self.camera_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.camera_live.request_stop_locked()

    def request_camera_read(self):
        with self.store.lock:
            if self.bridge is None or self.camera_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.camera_live.request_read_locked()

    def request_camera_free(self):
        with self.store.lock:
            if self.bridge is None or self.camera_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.camera_live.request_free_locked()

    def get_camera(self):
        """GET /api/camera: ultima lectura valida, last e in_flight. Siempre 200."""
        if self.camera_live is None:
            return {"ok": True, "cam": None, "age_ms": None, "last": None, "in_flight": None}
        with self.store.lock:
            return self.camera_live.snapshot_locked()

    def request_env_apply(self, doc_id):
        with self.store.lock:
            if self.bridge is None or self.env_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.env_live.request_apply_locked(doc_id)

    def request_env_read(self):
        with self.store.lock:
            if self.bridge is None or self.env_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.env_live.request_read_locked()

    def get_env(self):
        """GET /api/env: ultima lectura valida, asked, match, last e in_flight. Siempre 200."""
        if self.env_live is None:
            return {"ok": True, "env": None, "age_ms": None, "asked": None, "match": None,
                    "diffs": [], "last": None, "in_flight": None}
        with self.store.lock:
            return self.env_live.snapshot_locked()

    def get_take(self):
        """GET /api/take: ultima toma. Siempre 200."""
        if self.take_live is None:
            in_world = bool(self.bridge.client_in_world()) if self.bridge is not None else False
            return {"ok": True, "in_world": in_world, "take": None}
        with self.store.lock:
            return self.take_live.snapshot_locked()

    def request_take_prepare(self, doc_id, cam_id, rev=None, hash=None):
        with self.store.lock:
            if self.bridge is None or self.take_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.take_live.request_prepare_locked(doc_id, cam_id, rev=rev, hash=hash)

    def request_take_go(self, take_id):
        with self.store.lock:
            if self.bridge is None or self.take_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.take_live.request_go_locked(take_id)

    def request_take_stop(self, take_id):
        with self.store.lock:
            if self.bridge is None or self.take_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.take_live.request_stop_locked(take_id)

    def request_take_repeat(self, doc_id, rev=None, hash=None):
        """B6: reset + apply + actor.observe + juez de repetibilidad."""
        with self.store.lock:
            if self.bridge is None or self.take_live is None:
                return fail("scene_unsupported", "El servidor no soporta escena F2")
            return self.take_live.request_repeat_locked(doc_id, rev=rev, hash=hash)

    def get_observation(self):
        """GET /api/observation (§4.2): ultima lectura `now` y su antiguedad.

        SceneLive guarda el objeto en el campo `Backend.observation` (§4.2); el
        metodo no puede llamarse igual que el campo o lo sombrearia en la instancia.
        """
        with self.store.lock:
            if self.scene_live is None:
                return {"ok": True, "observation": None, "age_ms": None}
            return self.scene_live.observation_locked()

    def _live_server_peer(self):
        """Registro del peer servidor presentado y no perdido, o None."""
        bridge = self.bridge
        peers = getattr(bridge, "peers", None) if bridge is not None else None
        if not isinstance(peers, dict):
            return None
        srv = peers.get("server")
        if isinstance(srv, dict) and not srv.get("lost"):
            return srv
        return None

    def map_world_name(self):
        """Mundo cuya imagen sirve /api/map: el del hello vigente o el de la configuracion."""
        srv = self._live_server_peer()
        if srv is not None and isinstance(srv.get("map"), str) and srv["map"]:
            return srv["map"]
        return self.map_world or "chernarusplus"

    def map_world_size(self):
        """`world_size` del hello vigente, o None si no hay servidor."""
        srv = self._live_server_peer()
        if srv is not None and isinstance(srv.get("world_size"), (int, float)) \
                and not isinstance(srv.get("world_size"), bool):
            return srv["world_size"]
        return None

    def map_paths(self):
        if not self.map_dir:
            return None
        world = self.map_world_name()
        if not isinstance(world, str):
            return None
        world = world.lower()
        if not MAP_WORLD_RE.fullmatch(world):
            return None
        names = [world]
        if world == "chernarusplus":
            names.append("chernarus")  # instalaciones de antes: data/map/chernarus.*
        for name in names:
            meta = os.path.join(self.map_dir, name + ".json")
            img = os.path.join(self.map_dir, name + ".png")
            if os.path.isfile(meta) and os.path.isfile(img):
                return meta, img
        return None

    def author_for(self, header):
        token = header[7:] if header and header.startswith("Bearer ") else None
        found = None
        for key, author in self._keys:
            if token is not None and hmac.compare_digest(token.encode(), key.encode()):
                found = author
        if found is AI and self.ai_revoked:
            return None
        return found

    def create_session(self):
        sid = secrets.token_urlsafe(32)
        csrf = secrets.token_urlsafe(32)
        with self._sessions_lock:
            self.sessions[sid] = {"csrf": csrf}
        return sid, csrf

    def create_ticket(self):
        """Tique de un solo uso para que el lanzador abra la web sin poner la clave en la URL."""
        now = self.clock()
        ticket = secrets.token_urlsafe(32)
        with self._sessions_lock:
            self._tickets = {t: end for t, end in self._tickets.items() if end > now}
            self._tickets[ticket] = now + TICKET_TTL_S
        return ticket

    def redeem_ticket(self, ticket):
        if not isinstance(ticket, str):
            return False
        with self._sessions_lock:
            end = self._tickets.pop(ticket, None)
        return end is not None and self.clock() < end

    def status(self):
        """Lo que mira el lanzador: versión y si el servidor y el cliente del juego hablan."""
        peer = self.bridge.peer("server") if self.bridge is not None else None
        return {"ok": True, "version": VERSION,
                "server": bool(peer and not peer.get("lost")),
                "client": bool(self.bridge is not None and self.bridge.client_alive())}

    def session_for(self, cookie_header, port):
        if not cookie_header:
            return None
        name = "dsbx_session_%d" % port
        for part in cookie_header.split(";"):
            key, sep, value = part.strip().partition("=")
            if not sep or key.strip() != name:
                continue
            sid = value.strip()
            with self._sessions_lock:
                session = self.sessions.get(sid)
                if session is not None:
                    return {"csrf": session["csrf"]}
        return None

    def human_key_matches(self, key):
        if not isinstance(key, str):
            return False
        try:
            raw = key.encode("utf-8")
        except UnicodeEncodeError:  # un sustituto aislado ("\ud800") no es la clave: 401, no excepción (C-03)
            return False
        return hmac.compare_digest(raw, self._keys[0][0].encode())


class Handler(BaseHTTPRequestHandler):
    server_version = "DsbxBackend/1"
    sys_version = ""

    def log_message(self, fmt, *args):
        b = self.server.backend
        b.log.write("%s %s\n" % (self.log_date_time_string(), fmt % args))

    @property
    def backend(self):
        return self.server.backend

    def send_json(self, status, obj, headers=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in headers or ():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_static(self, status, body, content_type, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-cache")
        for name, value in extra or ():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_result(self, result):
        status = 200 if result.get("ok") else STATUS.get(result.get("code"), 409)
        self.send_json(status, result)

    def _allowed_hosts(self):
        port = self.backend.port
        return ("127.0.0.1:%d" % port, "localhost:%d" % port)

    def discard_body(self):
        """Descarta sin parsear el cuerpo de un POST rechazado antes de leerlo.

        Con un plazo total (`drain_s`): un cliente que anuncia un cuerpo y no lo manda no
        retiene el hilo; se responde igual y se cierra la conexión (C-02).
        """
        if self.command != "POST" or getattr(self, "_body_gone", False):
            return
        self._body_gone = True
        self.close_connection = True
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return
        if length <= 0 or length > MAX_BODY:
            return
        deadline = time.monotonic() + self.backend.drain_s
        remaining = length
        try:
            while remaining > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    return
                self.connection.settimeout(left)
                chunk = self.rfile.read1(min(65536, remaining))
                if not chunk:
                    return
                remaining -= len(chunk)
        except (OSError, ValueError):  # TimeoutError es OSError: plazo agotado o conexión rota
            return
        finally:
            self.connection.settimeout(None)

    def check_host(self):
        if self.headers.get("Host") not in self._allowed_hosts():
            self.discard_body()
            self.send_json(403, fail("forbidden", "Host u Origin no permitido"))
            return False
        return True

    def check_host_origin(self):
        """Host y Origin como hasta F1-co. Devuelve True si la petición puede seguir."""
        if not self.check_host():
            return False
        origin = self.headers.get("Origin")
        if origin is not None and origin not in ["http://" + h for h in self._allowed_hosts()]:
            self.discard_body()
            self.send_json(403, fail("forbidden", "Host u Origin no permitido"))
            return False
        return True

    def authenticate(self):
        """Bearer si trae Authorization; si no, cookie. (autor, vía, sesión) o None."""
        if self.headers.get("Authorization") is not None:
            author = self.backend.author_for(self.headers.get("Authorization"))
            if author is None:
                self.discard_body()
                self.send_json(401, fail("unauthorized", "Credencial no válida"))
                return None
            if author["role"] == "ai":
                self.backend.ai_last_call = self.backend.clock()
            return author, "bearer", None
        session = self.backend.session_for(self.headers.get("Cookie"), self.backend.port)
        if session is None:
            self.discard_body()
            self.send_json(401, fail("unauthorized", "Credencial no válida"))
            return None
        return HUMAN, "cookie", session

    def check_csrf(self, session):
        origin = self.headers.get("Origin")
        token = self.headers.get("X-CSRF-Token")
        allowed = ["http://" + h for h in self._allowed_hosts()]
        if origin not in allowed or token is None or session is None or \
                not hmac.compare_digest(token.encode(), session["csrf"].encode()):
            self.discard_body()
            self.send_json(403, fail("csrf_failed", "CSRF no válido"))
            return False
        return True

    def serve_static(self, path):
        web_root = self.backend.web_root
        if path == "/":
            index = os.path.join(web_root, "index.html") if web_root else None
            if not index or not os.path.isfile(index):
                body = "Web sin construir: en app/web, npm ci --ignore-scripts y después npm run build".encode("utf-8")
                self.send_static(503, body, "text/plain; charset=utf-8")
                return
            with open(index, "rb") as f:
                body = f.read()
            self.send_static(200, body, "text/html; charset=utf-8",
                             extra=(("Content-Security-Policy",
                                     "default-src 'self'; frame-ancestors 'none'"),))
            return
        name = path[len("/assets/"):]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*\.(js|css)", name) or not web_root:
            self.send_json(404, fail("not_found", "Ruta desconocida"))
            return
        target = os.path.join(web_root, "assets", name)
        if not os.path.isfile(target):
            self.send_json(404, fail("not_found", "Ruta desconocida"))
            return
        with open(target, "rb") as f:
            body = f.read()
        ctype = "text/javascript; charset=utf-8" if name.endswith(".js") else "text/css; charset=utf-8"
        self.send_static(200, body, ctype)

    def read_body(self, author):
        """Cuerpo JSON como dict, o None si ya respondió."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            self.send_json(400, fail("bad_request", "Cuerpo ausente o mayor de 1 MiB"))
            return None
        try:
            raw = self.rfile.read(length) if length else b""
            self._body_gone = True
            body = json.loads(raw.decode("utf-8")) if length else {}
        except (UnicodeDecodeError, ValueError):
            self.send_json(400, fail("bad_request", "JSON ilegible"))
            return None
        if not isinstance(body, dict):
            self.send_json(400, fail("bad_request", "El cuerpo tiene que ser un objeto JSON"))
            return None
        if author is not None and "author" in body:
            given = body.pop("author")
            if not (isinstance(given, dict) and given.get("role") == author["role"]
                    and given.get("id", author["id"]) == author["id"]):
                self.send_json(403, fail("author_mismatch", "El autor no casa con la credencial", "/author"))
                return None
        return body

    def fields(self, body, spec):
        """Comprueba tipos del sobre; devuelve la lista de valores o None si ya respondió."""
        values = []
        for name, types in spec:
            v = body.get(name)
            if not isinstance(v, types) or isinstance(v, bool) and bool not in types:
                self.send_json(400, fail("bad_request", "Falta o tiene mal tipo: " + name, "/" + name))
                return None
            values.append(v)
        return values

    def _optional_stamp(self, body):
        """`rev` y `hash` opcionales para atar prepare/repeat a la revision que vio la web."""
        rev = body.get("rev")
        h = body.get("hash")
        if "rev" in body and (not isinstance(rev, int) or isinstance(rev, bool) or rev < 0):
            self.send_json(400, fail("bad_request", "Tiene mal tipo: rev", "/rev"))
            return False, None
        if "hash" in body and (not isinstance(h, str) or not h):
            self.send_json(400, fail("bad_request", "Tiene mal tipo: hash", "/hash"))
            return False, None
        return (rev if "rev" in body else None), (h if "hash" in body else None)

    def do_GET(self):
        if not self.check_host_origin():
            return
        url = urlsplit(self.path)
        if url.path == "/" or url.path.startswith("/assets/"):
            self.serve_static(url.path)
            return
        if not url.path.startswith("/api/"):
            self.send_json(404, fail("not_found", "Ruta desconocida"))
            return
        auth = self.authenticate()
        if auth is None:
            return
        author = auth[0]
        if url.path == "/api/session":
            self.send_json(200, {"ok": True})
            return
        if self.path == "/api/scene":
            self.send_json(200, self.backend.store.snapshot())
        elif self.path == "/api/status":
            self.send_json(200, self.backend.status())
        elif self.path == "/api/schema":
            self.send_json(*self.backend.profile.get_schema())
        elif self.path == "/api/catalog":
            self.send_json(200, self.backend.profile.get_catalog())
        elif self.path == "/api/profile":
            if author["role"] != "human":
                self.send_json(403, fail("forbidden", "Solo la persona lee el perfil"))
            else:
                self.send_json(200, self.backend.profile.get_profile())
        elif self.path == "/api/ai":
            self.send_json(200, self.backend.ai_view())
        elif self.path == "/api/coedit":
            if author["role"] != "human":
                self.send_json(403, fail("forbidden", "Solo la persona lee la vista de coedición"))
            else:
                self.send_json(200, self.backend.coedit_view())
        elif url.path == "/api/scene/changes":
            q = parse_qs(url.query)
            try:
                since = int(q["since_rev"][0])
                wait = min(max(float(q.get("timeout_s", ["0"])[0]), 0.0), WAIT_MAX)
            except (KeyError, ValueError):
                self.send_json(400, fail("bad_request", "since_rev o timeout_s no válidos"))
                return
            self.send_result(self.backend.changes(since, wait))
        elif url.path == "/api/events":
            self.stream_events(author)
        elif url.path == "/api/observation":
            self.send_json(200, self.backend.get_observation())
        elif url.path == "/api/actors/observation":
            self.send_json(200, self.backend.get_actor_observation())
        elif url.path == "/api/camera":
            self.send_json(200, self.backend.get_camera())
        elif url.path == "/api/env":
            self.send_json(200, self.backend.get_env())
        elif url.path == "/api/take":
            self.send_json(200, self.backend.get_take())
        elif url.path == "/api/map":
            ws = self.backend.map_world_size()
            if not (
                isinstance(ws, (int, float))
                and not isinstance(ws, bool)
                and ws > 0
                and (isinstance(ws, int) or math.isfinite(ws))
            ):
                ws = None
            paths = self.backend.map_paths()
            if paths is None:
                err = fail("map_missing", "Falta la imagen del mapa: python tools/mapa_satelite.py")
                if ws is not None:
                    err["world_size_m"] = ws
                self.send_json(404, err)
            else:
                try:
                    with open(paths[0], encoding="utf-8") as f:
                        meta = json.load(f)
                except (OSError, ValueError):
                    err = fail("map_missing", "Falta la imagen del mapa: python tools/mapa_satelite.py")
                    if ws is not None:
                        err["world_size_m"] = ws
                    self.send_json(404, err)
                    return
                if isinstance(meta, dict) and "world_size_m" not in meta and ws is not None:
                    meta["world_size_m"] = ws
                    px = meta.get("px")
                    if isinstance(px, (int, float)) and not isinstance(px, bool) and px > 0:
                        meta["m_per_px"] = ws / px
                self.send_json(200, meta)
        elif url.path == "/api/map/image":
            paths = self.backend.map_paths()
            if paths is None:
                self.send_json(404, fail("map_missing", "Falta la imagen del mapa: python tools/mapa_satelite.py"))
            else:
                try:
                    with open(paths[1], "rb") as f:
                        body = f.read()
                except OSError:
                    self.send_json(404, fail("map_missing", "Falta la imagen del mapa: python tools/mapa_satelite.py"))
                    return
                etag = '"' + hashlib.sha256(body).hexdigest() + '"'
                if _if_none_match_matches(self.headers.get_all("If-None-Match"), etag):
                    self.send_response(304)
                    self.send_header("ETag", etag)
                    self.send_header("Cache-Control", "private, no-cache")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cache-Control", "private, no-cache")
                self.send_header("ETag", etag)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        else:
            self.send_json(404, fail("not_found", "Ruta desconocida"))

    def do_POST(self):
        if not self.check_host():
            return
        path = urlsplit(self.path).path
        if path == "/api/session":
            if not self.check_host_origin():
                return
            body = self.read_body(None)
            if body is None:
                return
            # Una credencial o la otra: con las dos a la vez no entra nadie.
            valid = "key" in body and self.backend.human_key_matches(body["key"])
            if "ticket" in body:
                valid = "key" not in body and self.backend.redeem_ticket(body["ticket"])
            if not valid:
                self.send_json(401, fail("unauthorized", "Credencial no válida"))
                return
            sid, csrf = self.backend.create_session()
            cookie = "dsbx_session_%d=%s; HttpOnly; SameSite=Strict; Path=/" % (self.backend.port, sid)
            self.send_json(200, {"ok": True, "csrf": csrf}, headers=(("Set-Cookie", cookie),))
            return
        if not path.startswith("/api/"):
            if not self.check_host_origin():
                return
            self.send_json(404, fail("not_found", "Ruta desconocida"))
            return
        # Con cookie, el CSRF se exige antes de leer el cuerpo y manda su código;
        # con Bearer o sin credencial manda el Origin genérico de F1a.
        if self.headers.get("Authorization") is None:
            session = self.backend.session_for(self.headers.get("Cookie"), self.backend.port)
            if session is not None:
                if not self.check_csrf(session):
                    return
                author = HUMAN
                body = self.read_body(author)
                if body is None:
                    return
                try:
                    self.route_post(author, body)
                except Exception:  # nunca filtra detalles (ni claves) al cliente
                    self.send_json(500, fail("internal", "Error interno"))
                    raise
                return
        if not self.check_host_origin():
            return
        auth = self.authenticate()
        if auth is None:
            return
        author = auth[0]
        body = self.read_body(author)
        if body is None:
            return
        try:
            self.route_post(author, body)
        except Exception:  # nunca filtra detalles (ni claves) al cliente
            self.send_json(500, fail("internal", "Error interno"))
            raise

    def route_post(self, author, body):
        store, path = self.backend.store, self.path
        human = author["role"] == "human"
        if path in GAME_PATHS:  # antes de mirar el cuerpo; game_order lo repite al dar la orden
            with store.lock:
                denied = self.backend.denied(author, path)
            if denied is not None:
                self.send_result(denied)
                return
        if path == "/api/scene/ops":
            v = self.fields(body, [("doc_id", (str,)), ("request_id", (str,)), ("base_rev", (int,)),
                                   ("label", (str, type(None))), ("ops", (list,))])
            if v is not None:
                doc_id, request_id, base_rev, label, ops = v
                self.send_result(store.commit(author, request_id, doc_id, base_rev, label, ops))
        elif path in ("/api/scene/undo", "/api/scene/redo"):
            v = self.fields(body, [("doc_id", (str,)), ("request_id", (str,))])
            if v is not None:
                fn = store.undo if path.endswith("undo") else store.redo
                self.send_result(fn(author, v[1], v[0]))
        elif path.startswith("/api/scene/batches/") and path.endswith("/revert"):
            batch_id = path[len("/api/scene/batches/"):-len("/revert")]
            if not human:
                self.send_json(403, fail("forbidden", "Solo la persona revierte tandas"))
                return
            v = self.fields(body, [("doc_id", (str,)), ("request_id", (str,))])
            if v is not None:
                self.send_result(store.revert_batch(author, v[1], v[0], batch_id))
        elif path == "/api/ai/pause":
            if not human:
                self.send_json(403, fail("forbidden", "Solo la persona pausa a la IA"))
                return
            v = self.fields(body, [("paused", (bool,))])
            if v is not None:
                self.send_json(200, self.backend.set_paused(v[0]))
        elif path == "/api/ai/grant":
            if not human:
                self.send_json(403, fail("forbidden", "Solo la persona da permiso a la IA"))
                return
            v = self.fields(body, [("granted", (bool,))])
            if v is not None:
                self.send_result(self.backend.set_granted(v[0]))
        elif path == "/api/ai/disconnect":
            if not human:
                self.send_json(403, fail("forbidden", "Solo la persona desconecta a la IA"))
                return
            self.send_json(200, self.backend.disconnect_ai())
        elif path == "/api/scene/validate":
            v = self.fields(body, [("doc_id", (str,)), ("base_rev", (int,)), ("ops", (list,))])
            if v is not None:
                self.send_result(store.check(author, *v))
        elif path == "/api/apply/request":
            v = self.fields(body, [("doc_id", (str,)), ("rev", (int,)), ("hash", (str,))])
            if v is not None:
                self.send_result(self.backend.apply_request(author, *v))
        elif path == "/api/lease" or path.startswith("/api/lease/"):
            if not human:
                self.send_json(403, fail("forbidden", "Solo la persona pide préstamos"))
                return
            parts = path.split("/")  # ['', 'api', 'lease', <id>, <acción>]
            if path == "/api/lease":
                target, field = body.get("target"), body.get("field")
                if not isinstance(target, str) or not isinstance(field, (str, type(None))):
                    self.send_json(400, fail("bad_request", "target o field no válidos", "/target"))
                    return
                self.send_result(self.backend.lease_take(target, field))
            elif len(parts) == 5 and parts[4] == "renew":
                self.send_result(self.backend.lease_renew(parts[3]))
            elif len(parts) == 5 and parts[4] == "release":
                self.send_result(self.backend.lease_release(parts[3]))
            else:
                self.send_json(404, fail("not_found", "Ruta desconocida"))
        elif path == "/api/session/ticket":
            if not human:
                self.send_json(403, fail("forbidden", "Solo la persona abre sesión"))
                return
            self.send_json(200, {"ok": True, "ticket": self.backend.create_ticket()})
        elif path == "/api/apply":
            v = self.fields(body, [("doc_id", (str,)), ("rev", (int,)), ("hash", (str,))])
            if v is not None:
                self.send_result(self.backend.game_order(author, path, self.backend.apply, *v))
        elif path == "/api/profile":
            if not human:
                self.send_json(403, fail("forbidden", "Solo la persona guarda el perfil"))
                return
            length = int(self.headers.get("Content-Length") or 0)
            self.send_json(*self.backend.profile.save_profile(body, length))
        elif path == "/api/reset":
            v = self.fields(body, [("doc_id", (str,))])
            if v is not None:
                self.send_result(self.backend.game_order(author, path, self.backend.reset, v[0]))
        elif path == "/api/observe":
            v = self.fields(body, [("doc_id", (str,))])
            if v is not None:
                self.send_result(self.backend.request_observe(v[0]))
        elif path == "/api/actors/observe":
            v = self.fields(body, [("doc_id", (str,))])
            if v is not None:
                res = self.backend.request_actor_observe(v[0])
                # §5: `expansion_unavailable` va con el 409 de la respuesta, sin tocar el 422 de F2.
                status = 200 if res.get("ok") else res.get("http") or STATUS.get(res.get("code"), 409)
                self.send_json(status, res)
        elif path == "/api/camera/play":
            v = self.fields(body, [("doc_id", (str,)), ("cam_id", (str,))])
            if v is not None:
                key = None
                if "key" in body:
                    kv = body["key"]
                    if not isinstance(kv, int) or isinstance(kv, bool):
                        self.send_json(400, fail("bad_request", "Falta o tiene mal tipo: key", "/key"))
                        return
                    key = kv
                self.send_result(self.backend.game_order(
                    author, path, self.backend.request_camera_play, v[0], v[1], key))
        elif path == "/api/camera/stop":
            self.send_result(self.backend.game_order(author, path, self.backend.request_camera_stop))
        elif path == "/api/camera/read":
            self.send_result(self.backend.request_camera_read())
        elif path == "/api/camera/free":
            self.send_result(self.backend.game_order(author, path, self.backend.request_camera_free))
        elif path == "/api/env/apply":
            v = self.fields(body, [("doc_id", (str,))])
            if v is not None:
                self.send_result(self.backend.game_order(author, path, self.backend.request_env_apply, v[0]))
        elif path == "/api/env/read":
            self.send_result(self.backend.request_env_read())
        elif path == "/api/take/prepare":
            v = self.fields(body, [("doc_id", (str,)), ("cam_id", (str,))])
            if v is not None:
                if not v[0] or not v[1]:
                    self.send_json(400, fail("bad_request", "Falta o tiene mal tipo: cam_id",
                                             "/cam_id" if v[0] else "/doc_id"))
                    return
                rev, h = self._optional_stamp(body)
                if rev is False:
                    return
                self.send_result(self.backend.game_order(author, path, self.backend.request_take_prepare,
                                                         v[0], v[1], rev, h))
        elif path == "/api/take/go":
            v = self.fields(body, [("take_id", (str,))])
            if v is not None:
                if not v[0]:
                    self.send_json(400, fail("bad_request", "Falta o tiene mal tipo: take_id",
                                             "/take_id"))
                    return
                self.send_result(self.backend.game_order(author, path, self.backend.request_take_go, v[0]))
        elif path == "/api/take/stop":
            v = self.fields(body, [("take_id", (str,))])
            if v is not None:
                if not v[0]:
                    self.send_json(400, fail("bad_request", "Falta o tiene mal tipo: take_id",
                                             "/take_id"))
                    return
                self.send_result(self.backend.game_order(author, path, self.backend.request_take_stop, v[0]))
        elif path == "/api/take/repeat":
            v = self.fields(body, [("doc_id", (str,))])
            if v is not None:
                if not v[0]:
                    self.send_json(400, fail("bad_request", "Falta o tiene mal tipo: doc_id",
                                             "/doc_id"))
                    return
                rev, h = self._optional_stamp(body)
                if rev is False:
                    return
                self.send_result(self.backend.game_order(author, path, self.backend.request_take_repeat,
                                                         v[0], rev, h))
        else:
            self.send_json(404, fail("not_found", "Ruta desconocida"))

    def stream_events(self, author):
        raw = self.headers.get("Last-Event-ID")
        last = None
        if raw is not None:
            try:
                last = int(raw)
            except ValueError:
                last = None
        if last is None:
            raw_query = parse_qs(urlsplit(self.path).query).get("last_event_id", [None])[0]
            if raw_query is not None:
                try:
                    last = int(raw_query)
                except ValueError:
                    last = None
        q = self.backend.subscribe(last)
        wants_replay_complete = parse_qs(urlsplit(self.path).query).get("replay_complete") == ["1"]
        replay_after = getattr(q, "replay_after", None) if wants_replay_complete else None
        if author["role"] == "ai":
            with self.backend.store.lock:
                if self.backend.ai_revoked:
                    self.backend._close_client(q)
                else:
                    self.backend.ai_clients.add(q)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.flush()
            if replay_after == 0:
                self.wfile.write(b"event: replay.complete\ndata: {}\n\n")
                self.wfile.flush()
                replay_after = None
            while True:
                try:
                    ev = q.get(timeout=PING_S)
                except queue.Empty:
                    self.backend.expire_leases()
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                if ev is None:  # cola llena o apagado: el cliente vuelve con snapshot
                    break
                seq, kind, data = ev
                self.wfile.write(("id: %d\nevent: %s\ndata: %s\n\n" % (seq, kind, data)).encode("utf-8"))
                self.wfile.flush()
                if replay_after is not None:
                    replay_after -= 1
                    if replay_after == 0:
                        self.wfile.write(b"event: replay.complete\ndata: {}\n\n")
                        self.wfile.flush()
                        replay_after = None
        except OSError:
            pass
        finally:
            self.backend.unsubscribe(q)
            self.close_connection = True


def load_config(path, persist_peer_key=False):
    """Lee backend.json y completa lo que falte.

    Un fichero nuevo se escribe con todas sus claves. Uno ya existente solo se reescribe si le falta
    `human_key` o `ai_key`, o si le falta `peer_key` y `persist_peer_key` es verdadero, que es lo
    que pide `main`: así `peer_key` queda guardada desde el primer arranque del backend con bridge
    (brief F1b-bridge §2.1) y la puede leer el mod falso con `--config`.
    """
    cfg = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    # 8765 es de dayz-mcp: con ese valor, la fachada podría mandar su clave a otro programa.
    defaults = {"port": 8785, "bridge_port": 8766, "scene": "data/scene.json", "catalog": "fixtures/catalog-m1.json",
                "web": "app/web/dist", "map_dir": "data/mapa"}
    changed = not os.path.exists(path)
    for k, v in defaults.items():
        cfg.setdefault(k, v)
    for k in ("human_key", "ai_key"):
        if not cfg.get(k):
            cfg[k] = secrets.token_urlsafe(32)
            changed = True
    if not cfg.get("peer_key"):
        cfg["peer_key"] = secrets.token_urlsafe(32)
        while cfg["peer_key"] in (cfg.get("human_key"), cfg.get("ai_key")):
            cfg["peer_key"] = secrets.token_urlsafe(32)
        if persist_peer_key:
            changed = True
    if changed:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    return cfg


def main(argv=None):
    ap = argparse.ArgumentParser(description="Backend local de Sandbox (F1a)")
    ap.add_argument("--config", required=True)
    ap.add_argument("--port", type=int)
    ap.add_argument("--bridge-port", type=int,
                    help="puerto del bridge dsbx1; con --port 0 y sin este, también efímero")
    args = ap.parse_args(argv)
    cfg = load_config(args.config, persist_peer_key=True)
    if args.bridge_port is not None:
        bridge_port = args.bridge_port
    elif args.port == 0:
        bridge_port = 0  # puertos efímeros: no choca con un backend que ya esté escuchando
    else:
        bridge_port = cfg.get("bridge_port")
    try:
        with open(cfg["catalog"], encoding="utf-8") as f:
            catalog = json.load(f)
        scene_dir = os.path.dirname(os.path.abspath(cfg["scene"]))
        os.makedirs(scene_dir, exist_ok=True)
        store = Store(cfg["scene"], catalog)
    except Exception as e:  # escena o catálogo ilegible o inválido: no se sobrescribe nada
        print("No se puede abrir la escena o el catálogo: %s" % e, file=sys.stderr)
        return 2
    try:
        backend = Backend(store, cfg["human_key"], cfg["ai_key"],
                          port=args.port if args.port is not None else cfg["port"],
                          web_root=cfg.get("web"), bridge_port=bridge_port,
                          peer_key=cfg.get("peer_key"), map_dir=cfg.get("map_dir"),
                          map_world=cfg.get("map"))
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2
    print("Escuchando en http://127.0.0.1:%d" % backend.port, flush=True)
    if backend.bridge is not None:
        print("Bridge dsbx1 en 127.0.0.1:%d" % backend.bridge.port, flush=True)
    try:
        backend.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        backend.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
