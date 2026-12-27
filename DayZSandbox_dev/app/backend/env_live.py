"""Ambiente vivo en el backend (brief ambiente §5.1): EnvLive.

Estado solo bajo el lock del bridge: la orden en vuelo, el ultimo resultado,
la ultima lectura valida y lo pedido en el ultimo apply.
"""
import copy
import datetime

from app.backend.validate import validate

ENV_VERBS = ("env.apply", "env.read")
_ENV_KEYS = ("date", "over_m", "fog_m", "rain_m", "wind_mmps", "snow_m", "frozen")
_PHEN = ("over_m", "fog_m", "rain_m", "snow_m")


def _is_int(val):
    return isinstance(val, int) and not isinstance(val, bool)


def clean_date(date):
    """Fecha del motor ya normalizada, o None si no es una fecha.

    Al leer una hora en punto, GetDate puede devolver el minuto 60 de la hora anterior
    (13:00 -> 12:60): se cuenta como la hora siguiente.
    """
    y, mo, d, h, mi = date
    if not 0 <= mi <= 60:
        return None
    try:
        t = datetime.datetime(y, mo, d, h) + datetime.timedelta(minutes=mi)
    except (ValueError, OverflowError):
        return None
    return [t.year, t.month, t.day, t.hour, t.minute]


def valid_env_read(read):
    """Forma de la lectura de ambiente (brief §3)."""
    if not isinstance(read, dict) or set(read) != {"env"}:
        return False
    env = read.get("env")
    if not isinstance(env, dict) or set(env) != set(_ENV_KEYS):
        return False
    date = env.get("date")
    if not isinstance(date, list) or len(date) != 5 or not all(_is_int(v) for v in date):
        return False
    if clean_date(date) is None:
        return False
    for key in _PHEN:
        v = env.get(key)
        if not _is_int(v) or not 0 <= v <= 1000:
            return False
    wind = env.get("wind_mmps")
    if not _is_int(wind) or not 0 <= wind <= 100000:
        return False
    frozen = env.get("frozen")
    return _is_int(frozen) and frozen in (0, 1)


def _fail(code, msg, pointer=""):
    return {"ok": False, "code": code, "pointer": pointer, "msg": msg}


def _date_minutes(date):
    y, mo, d, h, mi = date
    return datetime.datetime(y, mo, d, h, mi)


def judge_env(asked, env, hour_ok=None):
    """(match, diffs) del juez (brief §5.1). asked None -> (None, []).

    hour_ok: veredicto de la hora sacado de la lectura del propio apply. El reloj del juego sigue
    andando (y el servidor puede acelerarlo), asi que las lecturas posteriores no juzgan la hora:
    conservan ese veredicto. None (aun sin resultado del apply) -> se compara la fecha leida.
    """
    if asked is None or env is None:
        return None, []
    diffs = []
    if hour_ok is not None:
        if not hour_ok:
            diffs.append("hora")
        return _judge_rest(asked, env, diffs)
    try:
        delta = abs((_date_minutes(env["date"]) - _date_minutes(asked["e_date"])).total_seconds())
    except (KeyError, TypeError, ValueError):
        diffs.append("hora")
    else:
        if delta > 60:
            diffs.append("hora")
    return _judge_rest(asked, env, diffs)


def _judge_rest(asked, env, diffs):
    pairs = (("over_m", "e_over_m", "nubes", 10),
             ("fog_m", "e_fog_m", "niebla", 10),
             ("rain_m", "e_rain_m", "lluvia", 10),
             ("wind_mmps", "e_wind_mmps", "viento", 100))
    for got, want, name, tol in pairs:
        if abs(env.get(got, 0) - asked.get(want, 0)) > tol:
            diffs.append(name)
    snow_asked = asked.get("e_snow_m", -1)
    if _is_int(snow_asked) and snow_asked >= 0:
        if abs(env.get("snow_m", 0) - snow_asked) > 10:
            diffs.append("nieve")
    return (len(diffs) == 0), diffs


def apply_args_from_ambient(amb):
    """Args de env.apply desde el bloque ambiente del documento."""
    fecha, hora = amb["fecha"], amb["hora"]
    y, mo, d = [int(x) for x in fecha.split("-")]
    h, mi = [int(x) for x in hora.split(":")]
    snow = amb.get("nieve")
    e_snow = -1 if snow is None else round(float(snow) * 1000)
    return {
        "f2": 1,
        "e_date": [y, mo, d, h, mi],
        "e_over_m": round(float(amb["nubes"]) * 1000),
        "e_fog_m": round(float(amb["niebla"]) * 1000),
        "e_rain_m": round(float(amb["lluvia"]) * 1000),
        "e_wind_mmps": round(float(amb["viento"]) * 1000),
        "e_snow_m": e_snow,
    }


# El motor manda la fecha del servidor a los clientes cada 15 s (medido en retail el 27-dic-2026,
# saltos de luz a los 15, 30, 45 y 60 s). Hasta entonces la pantalla sigue con la hora anterior.
CLIENT_DATE_S = 16.0


class EnvLive:
    """Coordinador de ambiente acoplado a un Bridge y su Backend."""

    def __init__(self, bridge):
        self.bridge = bridge
        self.backend = bridge.backend
        self._in_flight = None
        self._last = None
        self._env = None
        self._env_mono = None
        self._asked = None
        self._hour_ok = None
        self.client_date_s = CLIENT_DATE_S
        self._date_key = None
        self._date_mono = None

    def client_wait_locked(self):
        """Segundos que faltan para que la ultima hora puesta se vea en el cliente."""
        if self._date_mono is None:
            return 0.0
        return max(0.0, self.client_date_s - (self.bridge._now() - self._date_mono))

    def _in_flight_order_locked(self):
        if self._in_flight is None:
            return None
        order = self.bridge.orders.get((self.bridge.session, self._in_flight))
        if order is not None and order.get("bstate") in ("pendiente", "ejecutando"):
            return order
        self._in_flight = None
        return None

    def snapshot_locked(self):
        """GET /api/env: ultima lectura, asked, match, last e in_flight."""
        age_ms = None
        env = None
        if self._env is not None and self._env_mono is not None:
            env = copy.deepcopy(self._env)
            age_ms = int((self.bridge._now() - self._env_mono) * 1000)
        asked = copy.deepcopy(self._asked) if self._asked is not None else None
        match, diffs = judge_env(asked, env, self._hour_ok)
        inflight = self._in_flight_order_locked()
        last = copy.deepcopy(self._last) if self._last is not None else None
        return {
            "ok": True,
            "env": env,
            "age_ms": age_ms,
            "asked": asked,
            "match": match,
            "diffs": diffs,
            "last": last,
            "in_flight": inflight["op_id"] if inflight is not None else None,
        }

    def on_dropped_locked(self, order, reason):
        if not isinstance(order, dict) or order.get("verb") not in ENV_VERBS:
            return
        if self._in_flight == order.get("op_id"):
            self._in_flight = None
        self._last = {
            "op_id": order["op_id"], "verb": order["verb"],
            "status": "dropped", "reason": reason,
        }
        self._tell_take_locked(order, False)

    def on_result_locked(self, order, status, reason, read):
        if not isinstance(order, dict) or order.get("verb") not in ENV_VERBS:
            return
        if self._in_flight == order.get("op_id"):
            self._in_flight = None
        if status == "done":
            self._env = copy.deepcopy(read.get("env"))
            self._env["date"] = clean_date(self._env["date"])
            self._env_mono = self.bridge._now()
            done = True
            if order.get("verb") == "env.apply" and self._asked is not None:
                match, d = judge_env(self._asked, self._env)
                self._hour_ok = "hora" not in d
                # El reloj del juego puede avanzar entre dos applies aunque el documento pida la
                # misma hora: cada apply reinicia la espera hasta que el cliente la vea.
                srv = self.bridge.peers.get("server") or {}
                self._date_key = (srv.get("epoch"), tuple(self._asked["e_date"]))
                self._date_mono = self.bridge._now()
                # Una lectura fuera de tolerancia no da exito a la toma (cae como apply fallido).
                done = match
            self._last = {
                "op_id": order["op_id"], "verb": order["verb"],
                "status": "done", "reason": None,
            }
            self._tell_take_locked(order, done)
            return
        self._last = {
            "op_id": order["op_id"], "verb": order["verb"],
            "status": status, "reason": reason,
        }
        self._tell_take_locked(order, False)

    def _tell_take_locked(self, order, done):
        """La toma que se prepara espera a su propio env.apply (B7)."""
        tl = getattr(self.backend, "take_live", None)
        if tl is not None:
            tl.on_env_order_locked(order["op_id"], done)

    def _busy_locked(self):
        return self._in_flight_order_locked() is not None

    def _server_ready_locked(self):
        srv = self.bridge.peers.get("server")
        return bool(srv and not srv.get("lost"))

    def _enqueue_locked(self, verb, args, asked=None):
        if not self._server_ready_locked():
            return _fail("server_not_ready", "El servidor no esta conectado")
        if self._busy_locked():
            return _fail("env_busy", "Hay una orden de ambiente en vuelo")
        ok, order = self.bridge.enqueue_order(verb, args, role="server")
        if not ok:
            return _fail("plan_too_large", "La orden no cabe en el cable")
        self._in_flight = order["op_id"]
        if asked is not None:
            self._asked = copy.deepcopy(asked)
            self._hour_ok = None
        return {"ok": True, "op_id": order["op_id"]}

    def request_read_locked(self):
        return self._enqueue_locked("env.read", {"f2": 1})

    def request_apply_locked(self, doc_id):
        snap = self.backend.store.snapshot()
        if doc_id != snap["doc_id"]:
            return _fail("doc_changed", "documento distinto", "/doc_id")
        if not self._server_ready_locked():
            return _fail("server_not_ready", "El servidor no esta conectado")
        if self._busy_locked():
            return _fail("env_busy", "Hay una orden de ambiente en vuelo")
        errors = validate(snap["doc"], self.backend.store.catalog) or []
        amb_errs = [e for e in errors if str(e.get("pointer", "")).startswith("/ambiente/")]
        if amb_errs:
            e = amb_errs[0]
            return _fail("invalid", e.get("msg", "invalido"), e.get("pointer", "/ambiente"))
        amb = snap["doc"].get("ambiente") or {}
        args = apply_args_from_ambient(amb)
        return self._enqueue_locked("env.apply", args, asked=args)
