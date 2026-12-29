"""Toma viva en el backend (F5 parte 1 §3-§4): TakeLive.

Estado solo bajo el lock del bridge.
"""
import copy
import hashlib
import json
import time

from app.backend.camera_live import play_args_from_keys
from app.backend.env_live import apply_args_from_ambient, judge_env
from app.backend.take_repeat import judge_repeat
from app.backend.take_skew import delta_of, join_pages, q4_ok, variation

CHECKS = ("scene", "marks", "wardrobe", "env", "director")
TAKE_LIVE = ("preparando", "armada", "rodando")
TAKE_READ_MS = 250
TAKE_ARM_RETRY_MS = 250
TAKE_ARM_WINDOW_MS = 3000
_CAM_NINE = ("cam_id", "c_t_ms", "c_x_mm", "c_y_mm", "c_z_mm", "c_yaw_mdeg",
             "c_pitch_mdeg", "c_fov_mdeg", "c_focus_mm")
_TAKE_KEYS = ("take_id", "state", "origin", "t_ms", "dur_ms", "bad")
_READY_KEYS = ("take_id", "cam_hash")
_STATES = ("ninguna", "preparada", "armada", "rodando", "terminada", "parada")
_ORIGINS = ("", "web", "juego", "hombre_muerto")
_FAIL_VERBS = ("take.cam_load", "take.prepare", "take.arm", "take.go")
_WARDROBE_TIPOS = frozenset(("conteo", "personaje", "vestuario", "muerto", "lectura"))


def _is_int(val):
    return isinstance(val, int) and not isinstance(val, bool)


def _wardrobe_failed(motivos):
    """Un fallo del juez toca al vestuario salvo que sea exclusivamente de marca."""
    tipos = {m.get("tipo") for m in (motivos or []) if isinstance(m, dict)}
    return not tipos or bool(tipos & _WARDROBE_TIPOS)


def _nadie_se_mueve(doc):
    """Sin actores, o todos en HOLD y sin gestos: el juego no manda filas de desfase y no falta ninguna."""
    return all(ent.get("behaviour") == "HOLD" and not ent.get("gestures")
               for ent in (doc.get("entities") or []) if ent.get("kind") == "actor")


def _desfase_cuenta(desfase, quietos=False):
    """Cuenta en el conjunto solo un desfase con muestras reales y Q4 acreditado.

    Una lista de actores vacia solo vale si en la escena no se mueve nadie (`quietos`)."""
    if not isinstance(desfase, dict) or desfase.get("estado") != "medido":
        return False
    if desfase.get("q4_ok") is not True:
        return False
    actores = desfase.get("actores")
    if not isinstance(actores, list) or not (actores or quietos):
        return False
    return all(isinstance(a, dict) and a.get("lo_ms") is not None
               and a.get("hi_ms") is not None for a in actores)


def _fail(code, msg, pointer=""):
    return {"ok": False, "code": code, "pointer": pointer, "msg": msg}


def valid_take_read(read):
    """Forma de la lectura de toma (brief §3.2)."""
    if not isinstance(read, dict) or set(read) != {"take"}:
        return False
    take = read.get("take")
    if not isinstance(take, dict) or set(take) != set(_TAKE_KEYS):
        return False
    take_id = take.get("take_id")
    if not isinstance(take_id, str) or len(take_id.encode("utf-8")) > 64:
        return False
    state = take.get("state")
    if state not in _STATES:
        return False
    origin = take.get("origin")
    if origin not in _ORIGINS:
        return False
    if (origin != "") != (state == "parada"):
        return False
    t_ms, dur_ms = take.get("t_ms"), take.get("dur_ms")
    if not _is_int(t_ms) or not _is_int(dur_ms) or t_ms < 0 or t_ms > dur_ms:
        return False
    if state in ("ninguna", "preparada", "armada") and t_ms != 0:
        return False
    if state == "terminada" and t_ms != dur_ms:
        return False
    bad = take.get("bad")
    if not isinstance(bad, list):
        return False
    if len(bad) != len(set(bad)):
        return False
    if any(name not in CHECKS for name in bad):
        return False
    if bad and state != "preparada":
        return False
    if state == "ninguna":
        return take_id == "" and dur_ms == 0
    return take_id != ""


def valid_ready_read(read):
    """Forma de la lectura de take.cam_load (brief §3.3)."""
    if not isinstance(read, dict) or set(read) != {"ready"}:
        return False
    ready = read.get("ready")
    if not isinstance(ready, dict) or set(ready) != set(_READY_KEYS):
        return False
    tid, h = ready.get("take_id"), ready.get("cam_hash")
    return isinstance(tid, str) and tid != "" and isinstance(h, str) and h != ""


def cam_hash_of(cam_args):
    blob = json.dumps(cam_args, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()[:16]


class TakeLive:
    """Coordinador de toma (F5) acoplado a un Bridge y su Backend."""

    def __init__(self, bridge):
        self.bridge = bridge
        self.backend = bridge.backend
        self._n = 0
        self._take = None
        self._skew_history = []
        self._pending_skew = {}
        self._skew_parts = {}
        # B6: repetibilidad entre tomas (juez puro en take_repeat.py)
        self._stale_before = 0.0
        self._repeat_run = None
        self._repeat_pending = None
        self._repeat_last = None
        self._history = []
        self._first_obs = {}
        self._judge_wait = None
        self._resets_observed = 0
        self._reset_seen = set()
        self._stale_seq = 0

    def _live(self):
        t = self._take
        return t is not None and t["state"] in TAKE_LIVE

    def _sync_locked(self):
        t = self._take
        self.backend.take_state = "libre" if t is None else t["state"]

    def _checks_locked(self, t):
        prepared = t.get("checks_at") is not None
        bad = t.get("bad") or []
        out = {}
        for name in ("scene", "marks", "director"):
            if name in bad:
                out[name] = "bad"
            elif prepared:
                out[name] = "ok"
            else:
                out[name] = "pending"
        if t.get("cam_ready"):
            out["cam"] = "ok"
        elif t["state"] == "fallida" and t.get("reason") == "cam_not_ready":
            out["cam"] = "bad"
        else:
            out["cam"] = "pending"
        return out

    # --- B6: repetibilidad -------------------------------------------------

    def _expected_actors_locked(self, doc):
        cat = self.backend.store.catalog
        items_by = cat.get("wardrobe_items") if isinstance(cat, dict) else {}
        if not isinstance(items_by, dict):
            items_by = {}
        out = []
        for ent in (doc.get("entities") or []):
            if not isinstance(ent, dict) or ent.get("kind") != "actor":
                continue
            wd = ent.get("wardrobe")
            items = items_by.get(wd) if isinstance(wd, str) else []
            out.append({
                "lid": ent.get("id"),
                "cls": ent.get("cls"),
                "items": list(items or []),
                "mark": {"x": ent.get("x", 0.0), "z": ent.get("z", 0.0)},
            })
        return out

    def _note_resets_locked(self):
        """Cuenta cada `scene.reset` que llega a estado `observado` una sola vez."""
        for op_id, op in self.backend.ops.items():
            if not isinstance(op, dict) or op.get("verb") != "scene.reset":
                continue
            if op.get("state") == "observado" and op_id not in self._reset_seen:
                self._reset_seen.add(op_id)
                self._resets_observed += 1

    def _fresh_observation_locked(self, not_before, read_id=None, strict=False):
        """Foto de actores posterior a `not_before` (o estrictamente posterior si `strict`)."""
        sl = self.backend.scene_live
        if sl is None:
            return None, None

        def fresh(mono):
            if mono is None:
                return False
            return mono > not_before if strict else mono >= not_before

        # La foto de una peticion concreta se conserva aunque otra lectura posterior
        # pise la "ultima" de SceneLive antes de que el juez la consuma.
        by_read = getattr(sl, "actor_observation_by_read_locked", None)
        if read_id is not None and callable(by_read):
            obs, mono = by_read(read_id)
            if obs is None or not fresh(mono):
                return None, None
            return copy.deepcopy(obs), mono
        obs = getattr(sl, "_actor_observation", None)
        mono = getattr(sl, "_actor_observation_mono", None)
        if obs is None or not fresh(mono):
            return None, None
        # La lectura tiene que ser la de esta peticion (read_id), no otra en vuelo.
        if read_id is not None and getattr(sl, "_actor_observation_read_id", None) != read_id:
            return None, None
        return copy.deepcopy(obs), mono

    def _next_order_seq_locked(self):
        """Secuencia que tendra la proxima orden que se encole en el bridge."""
        top = -1
        for o in (getattr(self.bridge, "orders", None) or {}).values():
            if isinstance(o, dict) and _is_int(o.get("_seq")) and o["_seq"] > top:
                top = o["_seq"]
        nxt = getattr(self.bridge, "_seq", None)
        if _is_int(nxt):
            top = max(top, nxt - 1)
        return top + 1

    def _invalidate_readings_locked(self):
        """Marca como viejas todas las lecturas pedidas hasta ahora (fin de toma o reset)."""
        self._stale_before = self.bridge._now()
        self._stale_seq = self._next_order_seq_locked()

    def _reading_stale_locked(self, read_id, mono):
        """True si la lectura es anterior a la ultima invalidacion.

        Manda la causalidad por secuencia de encolado (`_seq`), no el reloj: una lectura
        y un `scene.reset` en el mismo tick ya no se confunden. Si la orden no se puede
        situar (sin `_seq`), se cae al reloj y en la duda la lectura es vieja.
        """
        order = self._order_for_op_locked(read_id)
        seq = order.get("_seq") if order is not None else None
        if _is_int(seq):
            return seq < self._stale_seq
        return mono is None or mono <= self._stale_before

    def _actor_observe_active_locked(self):
        sl = self.backend.scene_live
        if sl is None:
            return None
        oid = getattr(sl, "_actor_observe_op_id", None)
        if oid is None:
            return None
        order = self.bridge.orders.get((self.bridge.session, oid))
        if order is not None and order.get("bstate") in ("pendiente", "ejecutando"):
            return oid
        return None

    def _order_terminal_locked(self, op_id):
        if op_id is None:
            return True
        order = self.bridge.orders.get((self.bridge.session, op_id))
        if order is None:
            return True
        pending = getattr(self.backend.scene_live, "actor_read_pending_locked", None)
        if callable(pending) and pending(op_id):
            return False
        return order.get("bstate") in ("terminal", "descartada")

    def _start_actor_observe_locked(self, doc_id):
        if self._actor_observe_active_locked() is not None:
            return {"ok": True, "wait": True}
        if self.backend.scene_live is None:
            return _fail("scene_unsupported", "El servidor no soporta escena F2")
        not_before = self.bridge._now()
        res = self.backend.scene_live.request_actor_observe_locked(doc_id)
        if not isinstance(res, dict) or not res.get("ok"):
            return res if isinstance(res, dict) else _fail("scene_unsupported", "Sin lectura de actores")
        return {"ok": True, "wait": False, "read_id": res.get("read_id"),
                "not_before": not_before}

    def _motivos_text(self, judge):
        parts = []
        for m in judge.get("motivos") or []:
            if not isinstance(m, dict):
                continue
            tipo = m.get("tipo")
            actor = m.get("actor")
            if tipo == "conteo":
                if actor:
                    det = m.get("detalle")
                    parts.append("%s: %s" % (actor, det or "conteo"))
                else:
                    parts.append("conteo (faltan %s, sobran %s)" % (
                        ", ".join(m.get("faltan") or []) or "-",
                        ", ".join(m.get("sobran") or []) or "-"))
            elif actor:
                parts.append("%s: %s" % (actor, tipo))
            else:
                parts.append(str(tipo))
        seen = []
        for p in parts:
            if p not in seen:
                seen.append(p)
        return ", ".join(seen)

    def _repeat_reject_locked(self, judge):
        motivos = copy.deepcopy(judge.get("motivos") or [])
        tipos = {m.get("tipo") for m in motivos if isinstance(m, dict)}
        bad = []
        if _wardrobe_failed(motivos):
            bad.append("wardrobe")
        if "marca" in tipos:
            bad.append("marks")
        if tipos & {"escena", "doc_changed"}:
            bad.append("scene")
        bad = sorted(set(bad))
        detalle = self._motivos_text(judge)
        msg = "La escena no vuelve igual: " + detalle if detalle else \
            "La escena no vuelve igual (%s)" % judge.get("veredicto", "INCONCLUSO")
        res = _fail("checks", msg)
        res["bad"] = bad
        res["veredicto"] = judge.get("veredicto", "INCONCLUSO")
        res["motivos"] = motivos
        res["actores"] = copy.deepcopy(judge.get("actores") or {})
        return res

    def _history_record_locked(self, take_id, seq, doc_id, rev, h, cam_id):
        return {
            "take_id": take_id, "seq": seq, "doc_id": doc_id, "rev": rev, "hash": h,
            "cam_id": cam_id,
            "veredicto": "INCONCLUSO", "motivos": [
                {"tipo": "lectura", "detalle": "sin_lectura"}],
            "actores": {}, "obs_mono": None, "obs_read_id": None,
            "rolled": False, "desfase": None,
            "resets": self._resets_observed,
        }

    def _sync_record_take_locked(self, t):
        rec = self._record_for_take_locked(t["take_id"])
        if rec is None:
            return
        rec["rolled"] = bool(t.get("rolled"))
        rec["desfase"] = copy.deepcopy(t.get("desfase"))

    def _judge_into_record_locked(self, rec, judge, observation, obs_mono, read_id=None):
        rec["veredicto"] = judge.get("veredicto", "INCONCLUSO")
        rec["motivos"] = copy.deepcopy(judge.get("motivos") or [])
        rec["actores"] = copy.deepcopy(judge.get("actores") or {})
        rec["obs_mono"] = obs_mono
        rec["obs_read_id"] = read_id
        key = (rec["doc_id"], rec["rev"], rec["hash"])
        # Solo una lectura que cuadra con el documento sirve de referencia permanente.
        if observation is not None and judge.get("veredicto") == "PASA" \
                and key not in self._first_obs:
            self._first_obs[key] = copy.deepcopy(observation)

    def _record_for_take_locked(self, take_id):
        for rec in reversed(self._history):
            if rec["take_id"] == take_id:
                return rec
        return None

    def _repeat_fail_locked(self, detalle, tipo="escena"):
        if self._repeat_run is None:
            return
        run = self._repeat_run
        judge = {
            "veredicto": "INCONCLUSO", "verdict": "INCONCLUSO",
            "motivos": [{"tipo": tipo, "detalle": detalle}], "actores": {},
        }
        self._repeat_pending = None
        if detalle != "expansion_unavailable":
            self._repeat_pending = {
                "doc_id": run["doc_id"], "rev": run["rev"], "hash": run["hash"],
                "observation": None, "obs_mono": None, "judge": judge,
            }
        self._repeat_last = {"estado": "falla", "veredicto": "INCONCLUSO",
                             "motivo": detalle, "motivos": copy.deepcopy(judge["motivos"]),
                             "doc_id": run["doc_id"], "rev": run["rev"], "hash": run["hash"]}
        self._repeat_run = None

    def _advance_repeat_locked(self):
        run = self._repeat_run
        if run is None:
            return
        self._note_resets_locked()
        phase = run["phase"]
        if phase == "reset":
            op = self.backend.ops.get(run.get("reset_op_id"))
            state = op.get("state") if isinstance(op, dict) else None
            if state == "observado":
                self._note_resets_locked()
                snap = self.backend.store.snapshot()
                if (snap["doc_id"], snap["rev"], snap["hash"]) != \
                        (run["doc_id"], run["rev"], run["hash"]):
                    self._repeat_fail_locked("doc_changed", "doc_changed")
                    return
                res = self.backend.apply(run["doc_id"], run["rev"], run["hash"])
                if not isinstance(res, dict) or not res.get("ok"):
                    code = res.get("code") if isinstance(res, dict) else None
                    if code == "expansion_unavailable":
                        self._repeat_fail_locked("expansion_unavailable", "lectura")
                    else:
                        self._repeat_fail_locked("apply_failed", "escena")
                    return
                run["apply_op_id"] = res.get("op_id")
                run["phase"] = "apply"
            elif state in ("parcial", "fallido"):
                rsn = op.get("reason") if isinstance(op, dict) else None
                if rsn == "expansion_unavailable":
                    self._repeat_fail_locked("expansion_unavailable", "lectura")
                else:
                    self._repeat_fail_locked("reset_failed", "escena")
            return
        if phase == "apply":
            op = self.backend.ops.get(run.get("apply_op_id"))
            state = op.get("state") if isinstance(op, dict) else None
            if state == "observado":
                el = getattr(self.backend, "env_live", None)
                if el is not None and not run.get("env_requested"):
                    run["env_requested"] = True
                    try:
                        el.request_read_locked()
                    except Exception:
                        pass
                run["phase"] = "observe_start"
            elif state in ("parcial", "fallido"):
                rsn = op.get("reason") if isinstance(op, dict) else None
                if rsn == "expansion_unavailable":
                    self._repeat_fail_locked("expansion_unavailable", "lectura")
                else:
                    self._repeat_fail_locked("apply_failed", "escena")
            return
        if phase == "observe_start":
            res = self._start_actor_observe_locked(run["doc_id"])
            if res.get("wait"):
                return
            if not res.get("ok"):
                if res.get("code") == "expansion_unavailable" and \
                        not self._expected_actors_locked(self.backend.store.snapshot()["doc"]):
                    # Sin Expansion y sin actores no hay nada que leer: la escena ya se ha vuelto a
                    # poner y se puede rodar. El veredicto sigue sin certificar que sea igual.
                    self._repeat_pending = None
                    self._repeat_last = {
                        "estado": "listo", "veredicto": "INCONCLUSO",
                        "motivos": [{"tipo": "lectura", "detalle": "sin_motor"}],
                        "doc_id": run["doc_id"], "rev": run["rev"], "hash": run["hash"]}
                    self._repeat_run = None
                    return
                self._repeat_fail_locked(res.get("code", "lectura_ausente"), "lectura")
                return
            run["observe_read_id"] = res["read_id"]
            run["observe_not_before"] = res["not_before"]
            run["phase"] = "observe"
            return
        if phase == "observe":
            obs, mono = self._fresh_observation_locked(run["observe_not_before"],
                                                       run.get("observe_read_id"))
            terminal = self._order_terminal_locked(run.get("observe_read_id"))
            if obs is None and not terminal:
                return
            snap = self.backend.store.snapshot()
            if (snap["doc_id"], snap["rev"], snap["hash"]) != \
                    (run["doc_id"], run["rev"], run["hash"]):
                self._repeat_fail_locked("doc_changed", "doc_changed")
                return
            expected = self._expected_actors_locked(snap["doc"])
            key = (run["doc_id"], run["rev"], run["hash"])
            judge = judge_repeat(expected, obs, self._first_obs.get(key))
            self._repeat_pending = {
                "doc_id": run["doc_id"], "rev": run["rev"], "hash": run["hash"],
                "observation": copy.deepcopy(obs) if obs is not None else None,
                "obs_mono": mono, "judge": judge,
            }
            self._repeat_last = {
                "estado": "listo" if judge.get("veredicto") == "PASA" else "falla",
                "veredicto": judge.get("veredicto"),
                "motivos": copy.deepcopy(judge.get("motivos") or []),
                "doc_id": run["doc_id"], "rev": run["rev"], "hash": run["hash"],
            }
            self._repeat_run = None
            return

    def _schedule_auto_judge_locked(self, t, snap, prep_mono):
        doc_id, rev = snap["doc_id"], snap["rev"]
        h = snap["hash"]
        key = (doc_id, rev, h)
        rec = self._history_record_locked(t["take_id"], t["seq"], doc_id, rev, h,
                                          t.get("cam_id"))
        self._history.append(rec)
        expected = self._expected_actors_locked(snap["doc"])
        sl = self.backend.scene_live
        if sl is None or sl._actor_engine_locked() != "expansion":
            # Sin motor de actores no hay lectura que valga, ni la que ya hubiera.
            rec["motivos"] = [{"tipo": "lectura", "detalle": "sin_motor"}]
            return
        # Solo vale una lectura estrictamente posterior al inicio de esta preparacion
        # (nunca la del reset, la toma previa ni el juez del repeat). Con el reloj parado
        # (`mono == prep_mono`) la foto que ya hubiera es anterior y no cuenta.
        obs, mono = self._fresh_observation_locked(prep_mono, strict=True)
        if obs is not None:
            judge = judge_repeat(expected, obs, self._first_obs.get(key))
            self._judge_into_record_locked(rec, judge, obs, mono)
            return
        self._judge_wait = {
            "take_id": t["take_id"], "rec": rec, "expected": expected,
            "doc_id": doc_id, "rev": rev, "hash": h,
            "phase": "start", "not_before": None, "read_id": None,
        }

    def _judge_wait_evidence_locked(self, wait, obs, mono):
        key = (wait["doc_id"], wait["rev"], wait["hash"])
        judge = judge_repeat(wait["expected"], obs, self._first_obs.get(key))
        self._judge_into_record_locked(wait["rec"], judge, obs, mono, wait.get("read_id"))

    def _order_for_op_locked(self, op_id):
        if op_id is None:
            return None
        orders = getattr(self.bridge, "orders", None) or {}
        session = getattr(self.bridge, "session", None)
        order = orders.get((session, op_id))
        return order if isinstance(order, dict) else None

    def _take_go_order_locked(self, take_id):
        orders = getattr(self.bridge, "orders", None) or {}
        found = None
        for order in orders.values():
            if not isinstance(order, dict) or order.get("verb") != "take.go":
                continue
            if (order.get("args") or {}).get("take_id") != take_id:
                continue
            if found is None or order.get("_seq", 0) < found.get("_seq", 0):
                found = order
        return found

    def _judge_wait_after_go_locked(self, wait, take_id):
        """Causalidad exacta: la lectura no vale si se pidio despues de `take.go`."""
        if wait.get("post_go"):
            return True
        obs_order = self._order_for_op_locked(wait.get("read_id"))
        go_order = self._take_go_order_locked(take_id)
        if obs_order is None or go_order is None:
            return False
        obs_seq = obs_order.get("_seq")
        go_seq = go_order.get("_seq")
        if obs_seq is None or go_seq is None:
            return False
        return obs_seq > go_seq

    def _consume_pre_go_judge_locked(self, wait, t):
        """Consume la foto de una lectura causalmente anterior a Go (una sola vez)."""
        if wait["phase"] != "observe":
            return False
        if self._judge_wait_after_go_locked(wait, t["take_id"]):
            return False
        obs, mono = self._fresh_observation_locked(
            wait["not_before"], wait.get("read_id"))
        rolled_mono = t.get("rolled_mono")
        if obs is None or mono is None or rolled_mono is None:
            return False
        if mono > rolled_mono or self._reading_stale_locked(wait.get("read_id"), mono):
            return False
        self._judge_wait_evidence_locked(wait, obs, mono)
        return True

    def _close_judge_wait_on_roll_locked(self, t):
        """Al pasar `rolled` a True se cierra la espera en el acto, sin perder la foto previa."""
        wait = self._judge_wait
        if wait is None:
            return
        if t is None or wait["take_id"] != t["take_id"] or not t.get("rolled"):
            return
        self._consume_pre_go_judge_locked(wait, t)
        self._judge_wait = None

    def _advance_judge_wait_locked(self):
        wait = self._judge_wait
        if wait is None:
            return
        t = self._take
        if t is None or t["take_id"] != wait["take_id"]:
            # B6: la toma ya no existe; una lectura posterior no certifica.
            self._judge_wait = None
            return
        if t.get("rolled"):
            # Si la lectura valida ya habia llegado (y se pidio) antes de rodar, se
            # aprovecha aunque el barrido corra despues del acuse de Go; si llega
            # despues o se pidio detras de take.go, no certifica nada.
            self._consume_pre_go_judge_locked(wait, t)
            self._judge_wait = None
            return
        if t["state"] not in TAKE_LIVE:
            # B6: la toma ya no esta en preparacion; una lectura posterior no la certifica.
            self._judge_wait = None
            return
        if wait["phase"] == "start":
            res = self._start_actor_observe_locked(wait["doc_id"])
            if res.get("wait"):
                return
            if not res.get("ok"):
                wait["rec"]["motivos"] = [
                    {"tipo": "lectura", "detalle": res.get("code", "lectura_ausente")}]
                self._judge_wait = None
                return
            wait["read_id"] = res["read_id"]
            wait["not_before"] = res["not_before"]
            wait["phase"] = "observe"
            return
        if wait["phase"] == "observe":
            if wait.get("post_go"):
                # Se pidio detras de take.go: cuando llegue, se cierra sin juzgar.
                obs, mono = self._fresh_observation_locked(
                    wait["not_before"], wait.get("read_id"))
                terminal = self._order_terminal_locked(wait.get("read_id"))
                if obs is None and not terminal:
                    return
                self._judge_wait = None
                return
            obs, mono = self._fresh_observation_locked(wait["not_before"], wait.get("read_id"))
            terminal = self._order_terminal_locked(wait.get("read_id"))
            if obs is None and not terminal:
                return
            if obs is not None and self._reading_stale_locked(wait.get("read_id"), mono):
                # Lectura anterior a la ultima invalidacion (fin de toma o reset).
                obs, mono = None, None
            self._judge_wait_evidence_locked(wait, obs, mono)
            self._judge_wait = None

    def _extended_checks_locked(self, t):
        if t is not None:
            checks = self._checks_locked(t)
        else:
            checks = {"scene": "pending", "marks": "pending",
                      "director": "pending", "cam": "pending"}
        motivos = {"marks": []}
        # wardrobe: veredicto del juez para esta toma, solo si la lectura es posterior
        # al ultimo reset o al final de la ultima toma
        w_state = "pending"
        w_mot = []
        if t is not None:
            rec = self._record_for_take_locked(t["take_id"])
            if rec is not None and rec.get("obs_mono") is not None \
                    and not self._reading_stale_locked(rec.get("obs_read_id"),
                                                       rec["obs_mono"]):
                v = rec.get("veredicto")
                rec_mot = rec.get("motivos") or []
                if v == "PASA":
                    w_state = "ok"
                elif v == "FALLA":
                    # Un fallo exclusivo de marca no es un fallo de vestuario.
                    w_state = "bad" if _wardrobe_failed(rec_mot) else "ok"
                else:
                    w_state = "pending"
                w_mot = [copy.deepcopy(m) for m in rec_mot
                         if not (isinstance(m, dict) and m.get("tipo") == "marca")]
                marca_mot = [copy.deepcopy(m) for m in rec_mot
                             if isinstance(m, dict) and m.get("tipo") == "marca"]
                if marca_mot:
                    # P2: el motivo de marca se refleja en Actores en su marca inicial.
                    checks["marks"] = "bad"
                    motivos["marks"] = marca_mot
        checks["wardrobe"] = w_state
        motivos["wardrobe"] = w_mot
        # env: ultima lectura de ambiente contra lo que pide el documento
        e_state = "pending"
        e_diffs = []
        snap = self.backend.store.snapshot()
        doc = snap["doc"]
        if t is not None and (t["doc_id"], t["rev"], t["hash"]) != \
                (snap["doc_id"], snap["rev"], snap["hash"]):
            doc = None
        el = getattr(self.backend, "env_live", None)
        if doc is not None and el is not None:
            env = getattr(el, "_env", None)
            mono = getattr(el, "_env_mono", None)
            if env is not None and mono is not None and mono >= self._stale_before:
                try:
                    asked = apply_args_from_ambient(doc.get("ambiente") or {})
                except Exception:
                    asked = None
                if asked is not None:
                    hour_ok = getattr(el, "_hour_ok", None) \
                        if getattr(el, "_asked", None) == asked else None
                    match, diffs = judge_env(asked, env, hour_ok)
                    if match is True:
                        e_state = "ok"
                    elif match is False:
                        e_state = "bad"
                    e_diffs = list(diffs or [])
        checks["env"] = e_state
        motivos["env"] = e_diffs
        return checks, motivos

    def _repetibilidad_locked(self, t):
        self._note_resets_locked()
        # La serie es la del documento vigente (editar cambia la revision) y de una
        # sola camara: tomas de recorridos distintos no se mezclan.
        snap = self.backend.store.snapshot()
        key = (snap["doc_id"], snap["rev"], snap["hash"])
        cam_id = t["cam_id"] if t is not None else ""
        recs = [r for r in self._history
                if (r["doc_id"], r["rev"], r["hash"], r.get("cam_id")) == key + (cam_id,)]
        recs.sort(key=lambda r: r["seq"])
        tomas = [{
            "take_id": r["take_id"], "veredicto": r["veredicto"],
            "motivos": copy.deepcopy(r["motivos"]),
            "actores": copy.deepcopy(r.get("actores") or {}),
        } for r in recs]
        # Una FALLA se mira en todas las tomas que llegaron a rodar, aunque su desfase
        # no sume para PASA: si no, desaparece y el conjunto certifica de mas.
        rodadas = [r for r in recs if r.get("rolled")]
        # Solo cuentan para llegar a PASA las tomas rodadas de verdad y con desfase
        # medido con muestras.
        quietos = _nadie_se_mueve(snap["doc"])
        medidas = [r for r in rodadas if _desfase_cuenta(r.get("desfase"), quietos)]
        # Y entre tomas consecutivas contadas tiene que haber un reset observado.
        encadenadas = []
        for r in medidas:
            if r["veredicto"] != "PASA":
                continue
            if not encadenadas or (r.get("resets") or 0) > (encadenadas[-1].get("resets") or 0):
                encadenadas.append(r)
        if any(r["veredicto"] == "FALLA" for r in rodadas):
            conjunto = "FALLA"
        elif len(encadenadas) >= 3:
            conjunto = "PASA"
        else:
            conjunto = "INCONCLUSO"
        return {
            "doc_id": key[0], "rev": key[1], "hash": key[2], "cam_id": cam_id,
            "tomas": tomas, "conjunto": conjunto,
            "veredicto_conjunto": conjunto, "min_tomas": 3,
        }

    def _repeat_state_locked(self):
        run = self._repeat_run
        if run is not None:
            return {"estado": "en_curso", "fase": run.get("phase"),
                    "doc_id": run.get("doc_id"), "rev": run.get("rev"),
                    "hash": run.get("hash")}
        if self._repeat_last is not None:
            return copy.deepcopy(self._repeat_last)
        return {"estado": "inactivo"}

    def snapshot_locked(self):
        in_world = self.bridge.client_in_world()
        if self._take is None:
            checks, motivos = self._extended_checks_locked(None)
            return {"ok": True, "in_world": in_world, "take": None,
                    "checks": checks, "checks_motivos": motivos,
                    "repetibilidad": self._repetibilidad_locked(None),
                    "repeat": self._repeat_state_locked()}
        t = self._take
        origin = t["origin"] if t["state"] == "parada" else None
        reason = t["reason"] if t["state"] == "fallida" else None
        checks, motivos = self._extended_checks_locked(t)
        return {"ok": True, "in_world": in_world, "take": {
            "take_id": t["take_id"], "doc_id": t["doc_id"], "rev": t["rev"],
            "cam_id": t["cam_id"], "state": t["state"], "origin": origin,
            "reason": reason, "bad": list(t["bad"]), "t_ms": t["t_ms"],
            "dur_ms": t["dur_ms"],
            "desfase": copy.deepcopy(t.get("desfase")),
            "variacion": copy.deepcopy(t.get("variacion")),
            "checks": self._checks_locked(t),
            "checks_at": t.get("checks_at"),
            "env_wait": bool(t["state"] == "preparando" and t.get("env_done")
                             and not t.get("env_ready")),
        }, "checks": checks, "checks_motivos": motivos,
            "repetibilidad": self._repetibilidad_locked(t),
            "repeat": self._repeat_state_locked()}

    def _order_live_locked(self, verb, take_id=None):
        for o in self.bridge.orders.values():
            if o.get("verb") == verb and o.get("bstate") in ("pendiente", "ejecutando"):
                if take_id is None or (o.get("args") or {}).get("take_id") == take_id:
                    return o
        return None

    def _finish_locked(self, state, origin=None, reason=None):
        if not self._live():
            return
        t = self._take
        was_rolling = t.get("rolled") or t["state"] == "rodando" \
            or state == "terminada" or t.get("t_ms", 0) > 0
        if was_rolling and not t.get("rolled"):
            # Si la toma termina de una pieza (sin lectura previa en 'rodando') llego a
            # rodar igualmente: su registro cuenta en la serie de repetibilidad.
            t["rolled"] = True
            if t.get("rolled_mono") is None:
                t["rolled_mono"] = self.bridge._now()
        t["state"] = state
        t["origin"] = origin if state == "parada" else None
        t["reason"] = reason if state == "fallida" else None
        if was_rolling:
            # Cierra la espera del juez con la foto previa a Go antes de invalidar lecturas.
            self._close_judge_wait_on_roll_locked(t)
        if state in ("terminada", "parada", "fallida"):
            # B6: una lectura anterior a la ultima toma ya no cuenta como ok
            self._invalidate_readings_locked()
        self._sync_locked()
        if state in ("terminada", "parada") and was_rolling and not t.get("skew_enqueued"):
            t["skew_enqueued"] = True
            if not self._ask_skew_locked(t, 1):
                t["desfase"] = {"estado": "sin_medir"}
                self._sync_record_take_locked(t)
        self._sync_record_take_locked(t)

    def _ask_skew_locked(self, t, page):
        ok, _order = self.bridge.enqueue_order(
            "take.skew", {"f2": 1, "take_id": t["take_id"], "pg": page},
            internal=True, role="server")
        if ok:
            self._pending_skew[t["take_id"]] = t
        return ok

    def _update_variation_locked(self, t):
        if t is None or (t.get("desfase") or {}).get("estado") != "medido":
            return
        key = (t["doc_id"], t["rev"], t["cam_id"])
        same = [h for h in self._skew_history
                if (h["doc_id"], h["rev"], h["cam_id"]) == key and h["seq"] <= t["seq"]]
        if len(same) >= 3:
            last3 = same[-3:]
            var_actores = variation([h["actores"] for h in last3])
            if not all(h["q4_ok"] for h in last3):
                for item in var_actores:
                    if item["veredicto"] == "pasa":
                        item["veredicto"] = "inconcluso"
            t["variacion"] = {"tomas": 3, "actores": var_actores}

    def _record_skew_locked(self, t, actores, ok_q4):
        self._skew_history.append({
            "seq": t["seq"], "take_id": t["take_id"],
            "doc_id": t["doc_id"], "rev": t["rev"], "cam_id": t["cam_id"],
            "actores": copy.deepcopy(actores), "q4_ok": bool(ok_q4),
        })
        self._skew_history.sort(key=lambda h: h["seq"])
        if len(self._skew_history) > 20:
            self._skew_history = self._skew_history[-20:]
        self._update_variation_locked(t)
        if self._take is not None and self._take is not t:
            self._update_variation_locked(self._take)

    def _maybe_arm_locked(self):
        t = self._take
        if t is None or t["state"] != "preparando" or t.get("stop_requested"):
            return
        if not t.get("prepare_ok") or not t.get("cam_ready") or not t.get("env_ready"):
            return
        if self._order_live_locked("take.arm", t["take_id"]) is not None:
            return
        snap = self.backend.store.snapshot()
        if snap["rev"] != t["rev"] or snap["hash"] != t["hash"]:
            self._finish_locked("fallida", reason="doc_changed")
            return
        args = {"f2": 1, "take_id": t["take_id"], "cam_hash": t["cam_hash"]}
        self.bridge.enqueue_order("take.arm", args, internal=True, role="server")

    def _request_env_locked(self, t):
        """B7: cada toma lleva al juego la hora y el clima de su documento antes de armarse."""
        if t.get("env_ready") or t.get("env_op_id") is not None:
            return
        res = self.backend.env_live.request_apply_locked(t["doc_id"])
        if res.get("ok"):
            t["env_op_id"] = res["op_id"]
        elif res.get("code") == "doc_changed":
            self._finish_locked("fallida", reason="doc_changed")
        elif res.get("code") not in ("env_busy", "server_not_ready"):
            self._finish_locked("fallida", reason="env")
        # env_busy o server_not_ready: se reintenta en el siguiente tick

    def on_env_order_locked(self, op_id, done):
        t = self._take
        if t is None or t["state"] != "preparando" or t.get("env_op_id") != op_id:
            return
        if not done:
            self._finish_locked("fallida", reason="env")
            return
        t["env_done"] = True
        self._env_seen_locked(t)

    def _env_seen_locked(self, t):
        """Puesta en el servidor no basta: se arma cuando la hora ya se ve en el cliente."""
        if t.get("env_ready") or not t.get("env_done"):
            return
        if self.backend.env_live.client_wait_locked() > 0:
            return
        t["env_ready"] = True
        self._maybe_arm_locked()

    def on_dropped_locked(self, order, reason):
        if not isinstance(order, dict):
            return
        verb = order.get("verb")
        if verb == "take.skew":
            tid = (order.get("args") or {}).get("take_id")
            self._skew_parts.pop(tid, None)
            rec = self._pending_skew.pop(tid, None)
            if rec is None and self._take is not None and tid == self._take["take_id"]:
                rec = self._take
            if rec is not None and rec.get("desfase") is None:
                rec["desfase"] = {"estado": "sin_medir"}
                self._sync_record_take_locked(rec)
            return
        if verb not in _FAIL_VERBS:
            return
        if not self._live():
            return
        tid = (order.get("args") or {}).get("take_id")
        if tid != self._take["take_id"]:
            return
        self._finish_locked("fallida", reason=reason)

    def on_server_hello_locked(self, peer_record):
        if not self._live():
            return
        epoch = peer_record.get("epoch") if isinstance(peer_record, dict) else None
        if epoch is not None and epoch != self._take.get("epoch"):
            self._finish_locked("fallida", reason="mundo_reiniciado")

    def on_result_locked(self, order, status, reason, read):
        if not isinstance(order, dict):
            return
        verb = order.get("verb")
        if not isinstance(verb, str) or not verb.startswith("take."):
            return
        args = order.get("args") or {}
        t = self._take
        if verb == "take.skew":
            tid = args.get("take_id")
            rec_skew = self._pending_skew.pop(tid, None)
            if rec_skew is None:
                if t is not None and tid == t["take_id"]:
                    rec_skew = t
                else:
                    return
            prev = self._skew_parts.pop(tid, None)
            if rec_skew.get("desfase") is not None:
                return
            if status != "done":
                rec_skew["desfase"] = {"estado": "sin_medir"}
                self._sync_record_take_locked(rec_skew)
                return
            skew = (read or {}).get("skew")
            if isinstance(skew, dict):
                skew = join_pages(prev, skew)
            if isinstance(skew, dict) and skew.get("next", 0) > args.get("pg", 1):
                if self._ask_skew_locked(rec_skew, skew["next"]):
                    self._skew_parts[tid] = skew
                    return
                skew = None
            if not isinstance(skew, dict) or skew.get("take_id") != rec_skew["take_id"]:
                rec_skew["desfase"] = {"estado": "sin_medir"}
                self._sync_record_take_locked(rec_skew)
                return
            actores = delta_of(skew)
            ok_q4 = q4_ok(skew)
            rec_skew["desfase"] = {"estado": "medido", "actores": actores, "q4_ok": ok_q4}
            self._sync_record_take_locked(rec_skew)
            self._record_skew_locked(rec_skew, actores, ok_q4)
            return
        if t is None:
            return
        if verb == "take.cam_load":
            oid = args.get("take_id")
        elif verb == "take.read":
            oid = None if not isinstance(read, dict) else (read.get("take") or {}).get("take_id")
        else:
            oid = args.get("take_id")
        if verb != "take.read" and oid != t["take_id"]:
            return
        if verb == "take.read" and status == "done":
            rec = read.get("take") if isinstance(read, dict) else None
            if not isinstance(rec, dict) or rec.get("take_id") != t["take_id"]:
                return
        if t["state"] not in TAKE_LIVE:
            return
        if verb in ("take.read", "take.stop") and status in ("rejected", "error"):
            if verb == "take.stop" and status == "rejected" and reason == "unknown_take" \
                    and t["state"] == "preparando":
                self._finish_locked("parada", origin="web")
            return
        if verb == "take.arm" and status == "rejected" and reason == "cam_not_ready" \
                and t["state"] == "preparando" and not t.get("stop_requested"):
            now = self.bridge._now()
            if t.get("arm_retry_start_mono") is None:
                t["arm_retry_start_mono"] = now
                t["arm_retry_next_mono"] = now + TAKE_ARM_RETRY_MS / 1000.0
                return
            if (now - t["arm_retry_start_mono"]) * 1000.0 >= TAKE_ARM_WINDOW_MS:
                t["arm_retry_next_mono"] = None
                self._finish_locked("fallida", reason="cam_not_ready")
                return
            t["arm_retry_next_mono"] = now + TAKE_ARM_RETRY_MS / 1000.0
            return
        if status in ("rejected", "error"):
            if verb in _FAIL_VERBS:
                self._finish_locked("fallida", reason=reason)
            return
        if status != "done":
            return
        rec = (read or {}).get("take") if verb != "take.cam_load" else None
        if verb == "take.cam_load":
            ready = (read or {}).get("ready") or {}
            if ready.get("take_id") != t["take_id"] or ready.get("cam_hash") != t["cam_hash"]:
                self._finish_locked("fallida", reason="cam_not_ready")
                return
            t["cam_ready"] = True
            self._maybe_arm_locked()
            return
        if isinstance(rec, dict) and rec.get("state") in ("terminada", "parada"):
            t["t_ms"] = rec.get("t_ms", t["t_ms"])
            t["dur_ms"] = rec.get("dur_ms", t["dur_ms"])
            origin = rec.get("origin") or None
            if rec["state"] == "parada":
                self._finish_locked("parada", origin=origin)
            else:
                self._finish_locked("terminada")
            return
        if verb == "take.prepare":
            t["checks_at"] = int(time.time() * 1000)
            bad = list(rec.get("bad") or []) if isinstance(rec, dict) else []
            t["bad"] = bad
            if bad:
                self._finish_locked("fallida", reason="checks")
                return
            t["prepare_ok"] = True
            self._maybe_arm_locked()
            return
        if verb == "take.arm" and isinstance(rec, dict) and rec.get("state") == "armada":
            t["state"] = "armada"
            t["arm_retry_start_mono"] = None
            t["arm_retry_next_mono"] = None
            self._sync_locked()
            return
        if verb == "take.go" and isinstance(rec, dict) and rec.get("state") == "rodando":
            t["state"] = "rodando"
            if not t.get("rolled"):
                t["rolled"] = True
                t["rolled_mono"] = self.bridge._now()
            self._sync_locked()
            self._sync_record_take_locked(t)
            self._close_judge_wait_on_roll_locked(t)
            return
        if verb == "take.read" and isinstance(rec, dict) and rec.get("state") == "rodando":
            if not t.get("rolled"):
                t["rolled"] = True
                t["rolled_mono"] = self.bridge._now()
            t["t_ms"] = rec.get("t_ms", t["t_ms"])
            t["dur_ms"] = rec.get("dur_ms", t["dur_ms"])
            self._sync_record_take_locked(t)
            self._close_judge_wait_on_roll_locked(t)

    def tick_locked(self):
        self._advance_repeat_locked()
        self._advance_judge_wait_locked()
        if not self._live():
            return
        srv = self.bridge.peers.get("server") or {}
        if not srv or srv.get("lost"):
            return
        t = self._take
        now = self.bridge._now()
        if t.get("stop_requested") and self._order_live_locked("take.stop") is None:
            self.bridge.enqueue_order(
                "take.stop", {"f2": 1, "take_id": t["take_id"]},
                internal=True, role="server")
        if t["state"] == "preparando" and not t.get("stop_requested"):
            self._request_env_locked(t)
            if not self._live():
                return
            self._env_seen_locked(t)
        if t["state"] == "preparando" and not t.get("stop_requested") \
                and t.get("arm_retry_start_mono") is not None:
            if (now - t["arm_retry_start_mono"]) * 1000.0 >= TAKE_ARM_WINDOW_MS:
                if self._order_live_locked("take.arm", t["take_id"]) is None:
                    t["arm_retry_next_mono"] = None
                    self._finish_locked("fallida", reason="cam_not_ready")
                    return
            elif t.get("arm_retry_next_mono") is not None and now >= t["arm_retry_next_mono"] \
                    and self._order_live_locked("take.arm", t["take_id"]) is None:
                t["arm_retry_next_mono"] = None
                self._maybe_arm_locked()
        if t["state"] in ("armada", "rodando"):
            if self._order_live_locked("take.read") is None:
                last = t.get("last_read_mono")
                if last is None or (now - last) * 1000.0 >= TAKE_READ_MS:
                    ok, _order = self.bridge.enqueue_order(
                        "take.read", {"f2": 1}, internal=True, role="server")
                    if ok:
                        t["last_read_mono"] = now

    def request_prepare_locked(self, doc_id, cam_id, rev=None, hash=None):
        self._note_resets_locked()
        prep_mono = self.bridge._now()
        snap = self.backend.store.snapshot()
        if doc_id != snap["doc_id"]:
            return _fail("doc_changed", "documento distinto", "/doc_id")
        if rev is not None and rev != snap["rev"]:
            return _fail("doc_changed", "El documento cambió", "/rev")
        if hash is not None and hash != snap["hash"]:
            return _fail("doc_changed", "El documento cambió", "/hash")
        cameras = snap["doc"].get("cameras") or []
        idx = None
        cam = None
        for i, c in enumerate(cameras):
            if isinstance(c, dict) and c.get("id") == cam_id:
                idx = i
                cam = c
                break
        if cam is None:
            return _fail("not_found", "No existe esa camara", "/cam_id")
        if not self.bridge.client_in_world():
            return _fail("no_director", "El cliente no esta en el mundo")
        if self._live():
            return _fail("take_busy", "Hay una toma en curso")
        if self._repeat_run is not None:
            return _fail("take_busy", "Hay una repeticion en curso")
        ops = list(self.backend.ops.values())
        last = ops[-1] if ops else None
        verb = last.get("verb") if last else None
        if last is None or verb not in (None, "scene.apply") \
                or last.get("state") != "observado" \
                or last.get("rev") != snap["rev"] or last.get("hash") != snap["hash"]:
            return _fail("scene_not_observed", "Aplica la escena antes de preparar")
        pending = self._repeat_pending
        if isinstance(pending, dict) and \
                (pending.get("doc_id"), pending.get("rev"), pending.get("hash")) != \
                (snap["doc_id"], snap["rev"], snap["hash"]):
            # P2: el resultado de una repeticion de otra revision ya no vale; se
            # descarta para que el prepare manual con el sello vigente siga.
            self._repeat_pending = None
            pending = None
        if isinstance(pending, dict):
            judge = pending.get("judge")
            if not isinstance(judge, dict):
                self._repeat_pending = None
                pending = None
            elif judge.get("veredicto") != "PASA":
                return self._repeat_reject_locked(judge)
        has_pending = isinstance(pending, dict)
        all_keys = cam.get("keys") if isinstance(cam.get("keys"), list) else []
        if len(all_keys) < 2:
            return _fail("invalid", "Una camara con una sola clave no sirve",
                         "/cameras/%d/keys" % idx)
        built = play_args_from_keys(self.bridge, cam_id, idx, all_keys,
                                    list(range(len(all_keys))), collapse_t=False)
        if not built.get("ok"):
            return built
        play_args = built["args"]
        cam_args = {k: copy.deepcopy(play_args[k]) for k in _CAM_NINE}
        cam_hash = cam_hash_of(cam_args)
        dur_ms = play_args["c_t_ms"][-1]
        self._n += 1
        take_id = "tk-%s-%d" % (self.bridge.session, self._n)
        load_args = dict(cam_args, f2=1, take_id=take_id, cam_hash=cam_hash)
        prep_args = {"f2": 1, "take_id": take_id, "cam_id": cam_id,
                     "rev": snap["rev"], "hash": snap["hash"], "dur_ms": dur_ms}
        ok1, o1 = self.bridge.enqueue_order("take.cam_load", load_args, role="client")
        if not ok1:
            self._n -= 1
            return _fail("plan_too_large", "La orden no cabe en el cable")
        ok2, _o2 = self.bridge.enqueue_order(
            "take.prepare", prep_args, internal=True, role="server")
        if not ok2:
            self.bridge.orders.pop((self.bridge.session, o1["op_id"]), None)
            self._n -= 1
            return _fail("plan_too_large", "La orden no cabe en el cable")
        srv = self.bridge.peers.get("server") or {}
        self._take = {
            "seq": self._n,
            "take_id": take_id, "doc_id": snap["doc_id"], "rev": snap["rev"],
            "hash": snap["hash"], "cam_id": cam_id, "cam_hash": cam_hash,
            "state": "preparando", "origin": None, "reason": None, "bad": [],
            "checks_at": None,
            "t_ms": 0, "dur_ms": dur_ms, "cam_ready": False, "prepare_ok": False,
            "stop_requested": False, "last_read_mono": None,
            "arm_retry_start_mono": None, "arm_retry_next_mono": None,
            "env_op_id": None, "env_done": False,
            "env_ready": getattr(self.backend, "env_live", None) is None,
            "epoch": srv.get("epoch"),
            "rolled": False, "rolled_mono": None, "skew_enqueued": False,
            "desfase": None, "variacion": None,
        }
        if has_pending:
            self._repeat_pending = None
        self._schedule_auto_judge_locked(self._take, snap, prep_mono)
        self._request_env_locked(self._take)
        self._sync_locked()
        return {"ok": True, "take_id": take_id}

    def request_go_locked(self, take_id):
        t = self._take
        if t is None or t["take_id"] != take_id:
            return _fail("not_found", "No existe esa toma", "/take_id")
        if t["state"] != "armada" or t.get("stop_requested") \
                or self._order_live_locked("take.go", take_id) is not None:
            return _fail("take_state", "La toma no esta armada")
        ok, _order = self.bridge.enqueue_order(
            "take.go", {"f2": 1, "take_id": take_id}, internal=True, role="server")
        if not ok:
            return _fail("plan_too_large", "La orden no cabe en el cable")
        wait = self._judge_wait
        if wait is not None and wait.get("take_id") == take_id:
            # P1: si la lectura del juez aun no se habia pedido, cualquier observacion
            # que se pida ahora quedara detras de take.go y no puede certificar la toma.
            if wait.get("phase") == "start":
                wait["post_go"] = True
        return {"ok": True}

    def request_stop_locked(self, take_id):
        t = self._take
        if t is None or t["take_id"] != take_id:
            return _fail("not_found", "No existe esa toma", "/take_id")
        if t["state"] not in TAKE_LIVE:
            return _fail("take_state", "La toma no esta viva")
        t["stop_requested"] = True
        if self._order_live_locked("take.stop") is None:
            self.bridge.enqueue_order(
                "take.stop", {"f2": 1, "take_id": take_id},
                internal=True, role="server")
        return {"ok": True}

    def on_scene_reset_locked(self):
        """B6: un reset de escena invalida las lecturas anteriores como prueba."""
        self._invalidate_readings_locked()
        self._repeat_pending = None
        self._note_resets_locked()

    def request_repeat_locked(self, doc_id, rev=None, hash=None):
        """B6: prepara la repeticion de una toma (reset, apply, actor.observe y juez)."""
        snap = self.backend.store.snapshot()
        if doc_id != snap["doc_id"]:
            return _fail("doc_changed", "documento distinto", "/doc_id")
        if rev is not None and rev != snap["rev"]:
            return _fail("doc_changed", "documento distinto", "/rev")
        if hash is not None and hash != snap["hash"]:
            return _fail("doc_changed", "documento distinto", "/hash")
        if not self.bridge.client_in_world():
            return _fail("no_director", "El cliente no esta en el mundo")
        if self._live() or self._repeat_run is not None:
            return _fail("take_busy", "Hay una toma en curso")
        t = self._take
        if t is None or t["state"] not in ("terminada", "parada"):
            return _fail("take_state", "La toma anterior no ha terminado")
        if self.backend.scene_live is None:
            return _fail("scene_unsupported", "El servidor no soporta escena F2")
        ok, info = self.backend.scene_live.enqueue_reset_locked(None, doc_id)
        if not ok:
            return info if isinstance(info, dict) else _fail("internal", "No se pudo resetear")
        reset_op_id = info.get("op_id") if isinstance(info, dict) else None
        self._repeat_pending = None
        self._repeat_last = None
        self._invalidate_readings_locked()
        self._repeat_run = {
            "phase": "reset", "doc_id": snap["doc_id"], "rev": snap["rev"],
            "hash": snap["hash"], "reset_op_id": reset_op_id,
            "started_mono": self.bridge._now(),
        }
        return {"ok": True, "op_id": reset_op_id, "state": "reseteando",
                "doc_id": snap["doc_id"], "rev": snap["rev"], "hash": snap["hash"]}
