#!/usr/bin/env python3
"""Runner de la partida de ambiente B7 (§7 brief 2026-12-02-m1-ambiente).

Una orden sin manos: servidor y cliente DayZDiag (modo `--real`, lanzados
por `run_amb_partida.ps1` con `f2p_server_ctl.ps1`), backend en proceso,
tres ambientes de la web (dia / nieve / noche) leidos a 0, 60 y 300 s,
una captura del cliente por ambiente, negativo sin nieve justo tras la
nieve y negativo `bad_args` al final. En `--dry` corre el mismo escenario
contra un peer falso en proceso, sin DayZ. La evidencia la juzga el
oraculo congelado `qa/amb_eval.py` (contrato `qa/AMB_EVIDENCIA.md`).

Diseno (calca `qa/live/f4_partida.py`, cuyas funciones se importan):
- El escenario es unico y habla con un `Peer` abstracto. Toda lectura
  sale del peer: en real, resultados del bridge capturados en el tap
  (`qa/live/f2p_tap.py`) tras pedir `/api/env/*` con la credencial
  humana, mas `GET /api/env` tras cada lectura; en seco, del motor
  falso de este fichero. El runner nunca escribe un valor esperado en
  un `read`.
- El negativo `bad_args` no pasa por la API HTTP (rechaza documentos
  invalidos con 422): se encola directo con
  `bridge.enqueue_order("env.apply", bad_args, role="server")`
  (`qa/AMB_EVIDENCIA.md` §4).
- Las capturas reales localizan la ventana SOLO por el PID del cliente
  (`qa/live/f4_diag_visual.py`: `CaptureGuard` + `WinWindows`): primer
  plano de otro PID = sin captura y sin entrada en `captures.json`,
  nunca una imagen del escritorio. Para la nieve se sacan tres
  capturas separadas 5 s y se deja la de mayor luz media como la del
  contrato; las otras dos quedan como `doc_nieve_extraN.png`.
- Sin sonda QA en el cliente (basta `@DayZSandbox`): la espera a que
  el jugador este en el mundo es `bridge.client_in_world()` mas una
  espera de asentamiento. No se puede garantizar que el jugador este
  al aire libre mirando al horizonte; se intenta con
  `f4_partida.place_player_spawn` sobre la copia de la mision y se
  declara en el manifiesto (`player_view_guaranteed: false`).

Solo biblioteca estandar en los imports estaticos (gate
`qa/tests/test_stdlib_only.py`); los modulos del producto y de `qa`
se cargan por ruta con `importlib`, como `qa/live/f4_partida.py`.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import importlib.util
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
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


_F4 = None
_DIAG = None
_AMB_EVAL = None
_F2P = None


def f4_mod():
    global _F4
    if _F4 is None:
        _F4 = _load_file_module("f4_partida_amb", QA_DIR / "live" / "f4_partida.py")
    return _F4


def diag_mod():
    global _DIAG
    if _DIAG is None:
        _DIAG = _load_file_module(
            "f4_diag_visual_amb", QA_DIR / "live" / "f4_diag_visual.py")
    return _DIAG


def amb_eval_mod():
    global _AMB_EVAL
    if _AMB_EVAL is None:
        _AMB_EVAL = _load_file_module("amb_eval_runner", QA_DIR / "amb_eval.py")
    return _AMB_EVAL


def f2p_mod():
    global _F2P
    if _F2P is None:
        _F2P = _load_file_module("f2p_partida_amb", QA_DIR / "live" / "f2p_partida.py")
    return _F2P


# Reutilizadas de f4_partida (importadas, no copiadas).
def _f4_attr(name):
    return getattr(f4_mod(), name)


# ---------------------------------------------------------------------------
# Constantes normativas (procedencia en qa/AMB_EVIDENCIA.md)
# ---------------------------------------------------------------------------

STEP_MS = 100  # paso virtual del peer falso (solo ordena su reloj)

DOC_DIA = {
    "doc_id": "d-amb-dia", "name": "Dia despejado",
    "ambiente": {"fecha": "2026-06-15", "hora": "12:00", "nubes": 0.05,
                 "niebla": 0.0, "lluvia": 0.0, "viento": 2.0},
}
DOC_NIEVE = {
    "doc_id": "d-amb-nieve", "name": "Amanecer con nieve",
    "ambiente": {"fecha": "2026-12-21", "hora": "07:30", "nubes": 0.8,
                 "niebla": 0.15, "lluvia": 0.0, "viento": 8.0, "nieve": 0.8},
}
DOC_SIN_NIEVE = {
    "doc_id": "d-amb-sinnieve", "name": "Sin nieve",
    "ambiente": {"fecha": "2026-06-15", "hora": "14:00", "nubes": 0.1,
                 "niebla": 0.0, "lluvia": 0.0, "viento": 2.0},
}
DOC_NOCHE = {
    "doc_id": "d-amb-noche", "name": "Noche lluviosa",
    "ambiente": {"fecha": "2026-09-14", "hora": "23:58", "nubes": 0.85,
                 "niebla": 0.2, "lluvia": 0.5, "viento": 4.0, "nieve": 0.0},
}
DOC_ORDER = (("doc_dia", DOC_DIA), ("doc_nieve", DOC_NIEVE),
             ("doc_noche", DOC_NOCHE))

# Args invalidos del negativo bad_args: mes 13 (DSBX_Env.c:22-25).
BAD_ARGS = {"f2": 1, "e_date": [2026, 13, 15, 0, 3], "e_over_m": 100,
            "e_fog_m": 0, "e_rain_m": 0, "e_wind_mmps": 1000, "e_snow_m": 500}

CAPTURE_DELAY_MS = 20000.0   # captura tras los 20 s del apply
SNOW_CAPTURE_GAP_MS = 5000.0
READ_MILESTONES_MS = (("60", 60000.0), ("300", 300000.0))


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    return _f4_attr("sha256_file")(path)


def write_json(path: Path, obj) -> None:
    _f4_attr("write_json")(path, obj)


def write_jsonl(path: Path, rows) -> None:
    _f4_attr("write_jsonl")(path, rows)


def load_base_doc() -> dict:
    return json.loads(
        (FIXTURES / "escena-sin-actores.json").read_text(encoding="utf-8"))


def make_doc(spec: dict) -> dict:
    """Documento de escena completo con el ambiente de `spec`."""
    doc = load_base_doc()
    doc["doc_id"] = spec["doc_id"]
    doc["name"] = spec["name"]
    doc["ambiente"] = copy.deepcopy(spec["ambiente"])
    return doc


def apply_args_from_ambient(amb: dict) -> dict:
    """Args de cable de env.apply (app/backend/env_live.py:79-94)."""
    y, mo, d = (int(x) for x in amb["fecha"].split("-"))
    h, mi = (int(x) for x in amb["hora"].split(":"))
    snow = amb.get("nieve")
    return {"f2": 1, "e_date": [y, mo, d, h, mi],
            "e_over_m": round(float(amb["nubes"]) * 1000),
            "e_fog_m": round(float(amb["niebla"]) * 1000),
            "e_rain_m": round(float(amb["lluvia"]) * 1000),
            "e_wind_mmps": round(float(amb["viento"]) * 1000),
            "e_snow_m": -1 if snow is None else round(float(snow) * 1000)}


def check_env_apply_args(args) -> str:
    """'' si valen, o 'bad_args' (DayZSandbox/scripts/3_Game/DSBX_Env.c:5-57)."""
    if not isinstance(args, dict):
        return "bad_args"
    e_date = args.get("e_date")
    if not isinstance(e_date, list) or len(e_date) != 5 or not all(
            isinstance(v, int) and not isinstance(v, bool) for v in e_date):
        return "bad_args"
    _y, mo, d, h, mi = e_date
    if not (1 <= mo <= 12 and 1 <= d <= 31 and 0 <= h <= 23 and 0 <= mi <= 59):
        return "bad_args"
    for key in ("e_over_m", "e_fog_m", "e_rain_m"):
        v = args.get(key)
        if not isinstance(v, int) or isinstance(v, bool) or not (0 <= v <= 1000):
            return "bad_args"
    wind = args.get("e_wind_mmps")
    if not isinstance(wind, int) or isinstance(wind, bool) \
            or not (0 <= wind <= 20000):
        return "bad_args"
    snow = args.get("e_snow_m")
    if not isinstance(snow, int) or isinstance(snow, bool) \
            or not (-1 <= snow <= 1000):
        return "bad_args"
    return ""


def judge_env_static(asked, env, hour_ok=None):
    """(match, diffs) de app/backend/env_live.py judge_env: la hora solo se juzga en la lectura del apply."""
    if asked is None or env is None:
        return None, []
    diffs = []
    if hour_ok is None:
        try:
            hour_ok = abs((datetime(*env["date"]) - datetime(*asked["e_date"])).total_seconds()) <= 60
        except (TypeError, ValueError):
            hour_ok = False
    if not hour_ok:
        diffs.append("hora")
    for got, want, name, tol in (("over_m", "e_over_m", "nubes", 10),
                                 ("fog_m", "e_fog_m", "niebla", 10),
                                 ("rain_m", "e_rain_m", "lluvia", 10),
                                 ("wind_mmps", "e_wind_mmps", "viento", 100)):
        if abs(int(env.get(got, 0)) - int(asked.get(want, 0))) > tol:
            diffs.append(name)
    if isinstance(asked.get("e_snow_m"), int) and asked["e_snow_m"] >= 0:
        if abs(int(env.get("snow_m", 0)) - asked["e_snow_m"]) > 10:
            diffs.append("nieve")
    return (len(diffs) == 0), diffs


# ---------------------------------------------------------------------------
# Mision y serverDZ.cfg (solo modo real, sobre la copia desechable)
# ---------------------------------------------------------------------------

_MISSION_WEATHER_RE = re.compile(
    r"(GetWeather|MissionWeather|SetDate|SetTime|GetOvercast|GetFog|"
    r"GetRain|GetSnowfall|SetWeatherUpdateFreeze|SetWind|"
    r"WeatherPhenomenon|\bweather\s*\.)", re.IGNORECASE)


def sanitize_mission_init(init_c: Path):
    """Quita de la COPIA las lineas de clima/hora; devuelve las quitadas.

    La mision b1 de F4 esta pensada para S-perf: si su `init.c` toca el
    clima o la hora tras el arranque, el mod manda sobre el clima pero
    la mision falsearia la medida. Sin lineas de clima no se toca nada.
    """
    path = Path(init_c)
    text = path.read_text(encoding="utf-8", errors="replace")
    kept, removed = [], []
    for line in text.splitlines():
        if _MISSION_WEATHER_RE.search(line):
            removed.append(line.strip())
        else:
            kept.append(line)
    if removed:
        path.write_bytes(("\n".join(kept) + "\n").encode("utf-8"))
    return removed


def parse_server_cfg(text: str):
    """(server_time_acceleration, server_night_time_acceleration) efectivos.

    Contrato §1: en `serverDZ.cfg`, 0 o 1 equivalen a 1.0 en el diurno;
    el nocturno es multiplicador sobre el diurno (defecto 1.0).
    """
    def _val(name):
        m = re.search(r"(?im)^\s*" + name + r"\s*=\s*([0-9]*\.?[0-9]+)\s*;", text or "")
        return float(m.group(1)) if m else None
    day = _val("serverTimeAcceleration")
    accel = 1.0 if day is None or day == 0 else day
    night = _val("serverNightTimeAcceleration")
    return accel, (1.0 if night is None else night)


# ---------------------------------------------------------------------------
# Peer abstracto
# ---------------------------------------------------------------------------

class Peer:
    name = "abstract"
    client_pid = 0

    def now_ms(self) -> float:
        raise NotImplementedError

    def sleep_ms(self, ms: float) -> None:
        raise NotImplementedError

    def sleep_until_ms(self, target_ms: float) -> None:
        delta = float(target_ms) - float(self.now_ms())
        if delta > 0:
            self.sleep_ms(delta)

    def wait_in_world(self, timeout_s: float = 180.0) -> dict:
        return {"ready": True, "reason": None, "waited_ms": 0.0,
                "source": "peer_default"}

    def set_doc(self, doc: dict) -> None:
        pass

    def apply(self, doc: dict) -> dict:
        raise NotImplementedError

    def read(self):
        """Op env.read, o None si la lectura se pierde (peer falso)."""
        raise NotImplementedError

    def get_api_env(self) -> dict:
        raise NotImplementedError

    def bad_args(self, args: dict) -> dict:
        raise NotImplementedError

    def capture(self, doc_key: str, seq: int):
        """{width,height,rgb,window_pid,window_title,t_ms} o None."""
        return None

    def close(self) -> None:
        pass


# ---------------------------------------------------------------------------
# Peer falso (modo --dry): ambiente falso en proceso, reloj virtual
# ---------------------------------------------------------------------------

_FAKE_BASE_RGB = {"doc_dia": (110, 170, 240), "doc_nieve": (225, 235, 248),
                  "doc_noche": (14, 20, 48)}


class FakePeer(Peer):
    """Ambiente falso: aplica y lee como `app/tests/fake_env.py`.

    El reloj del juego avanza 1:1 con el virtual desde la fecha del
    ultimo apply (truncado a minutos, como `World.GetDate`). Cada
    `faults` rompe un criterio en el propio peer: el runner no puede
    maquillarlo. `capture_other_pid` devuelve la ventana de otro PID.
    """

    name = "fake"

    def __init__(self, faults=None):
        self.faults = dict(faults or {})
        self.client_pid = 4242
        self._now = 0.0
        self._op_n = 0
        self._read_n = 0
        self._env = {"date": [2026, 6, 15, 12, 0], "over_m": 300, "fog_m": 0,
                     "rain_m": 0, "wind_mmps": 2000, "snow_m": 0, "frozen": 0}
        self._asked = None
        self._hour_ok = None
        self._last = None
        self._last_env = None
        self._base_dt = None
        self._base_now = 0.0
        self._doc_key = None
        self._not_ready_used = False
        self.apply_attempts = 0

    def now_ms(self) -> float:
        return float(self._now)

    def sleep_ms(self, ms: float) -> None:
        self._now += float(ms)

    def _next_op(self) -> str:
        self._op_n += 1
        return "rd-%d" % self._op_n

    def _current_env(self) -> dict:
        env = copy.deepcopy(self._env)
        if self._base_dt is not None:
            if self.faults.get("clock_stopped"):
                dt = self._base_dt
            else:
                dt = self._base_dt + timedelta(
                    seconds=(self._now - self._base_now) / 1000.0)
            env["date"] = [dt.year, dt.month, dt.day, dt.hour, dt.minute]
        if self.faults.get("rain_zero_at_300") and self._doc_key == "doc_noche" \
                and self._base_dt is not None \
                and (self._now - self._base_now) >= 240000.0:
            env["rain_m"] = 0
        return env

    def _done(self, verb: str) -> dict:
        op_id = self._next_op()
        env = self._current_env()
        self._last = {"op_id": op_id, "verb": verb, "status": "done",
                      "reason": None}
        self._last_env = copy.deepcopy(env)
        return {"t_req_ms": float(self._now), "t_result_ms": float(self._now),
                "op_id": op_id, "verb": verb, "status": "done",
                "reason": None, "read": {"env": env}}

    def apply(self, doc: dict) -> dict:
        self.apply_attempts += 1
        if self.faults.get("server_not_ready_once") and not self._not_ready_used:
            self._not_ready_used = True
            return {"t_req_ms": float(self._now),
                    "t_result_ms": float(self._now), "op_id": self._next_op(),
                    "verb": "env.apply", "status": "error",
                    "reason": "server_not_ready", "read": {}}
        args = apply_args_from_ambient(doc["ambiente"])
        self._asked = copy.deepcopy(args)
        self._doc_key = None
        for key, spec in (DOC_ORDER + (("neg_sin_nieve", DOC_SIN_NIEVE),)):
            if spec["doc_id"] == doc.get("doc_id"):
                self._doc_key = key
        self._base_dt = datetime(*args["e_date"])
        self._base_now = float(self._now)
        self._env = {"date": list(args["e_date"]), "over_m": args["e_over_m"],
                     "fog_m": args["e_fog_m"], "rain_m": args["e_rain_m"],
                     "wind_mmps": args["e_wind_mmps"],
                     "snow_m": self._env["snow_m"], "frozen": 1}
        if args["e_snow_m"] >= 0:
            self._env["snow_m"] = args["e_snow_m"]
        elif self.faults.get("snow_touched"):
            self._env["snow_m"] = 0
        op = self._done("env.apply")
        self._hour_ok = "hora" not in judge_env_static(args, op["read"]["env"])[1]
        return op

    def read(self):
        self._read_n += 1
        if self.faults.get("missing_reading") and self._read_n == 1:
            return None  # lectura perdida: el runner la deja ausente
        return self._done("env.read")

    def get_api_env(self) -> dict:
        env = copy.deepcopy(self._last_env) if self._last_env is not None else None
        match, diffs = judge_env_static(self._asked, env, self._hour_ok)
        return {"ok": True, "env": env, "age_ms": 0,
                "asked": copy.deepcopy(self._asked), "match": match,
                "diffs": diffs, "last": copy.deepcopy(self._last),
                "in_flight": None}

    def bad_args(self, args: dict) -> dict:
        op_id = self._next_op()
        if self.faults.get("bad_args_effect"):
            self._env["over_m"] = 900
            self._last = {"op_id": op_id, "verb": "env.apply",
                          "status": "done", "reason": None}
            self._last_env = self._current_env()
            return {"t_req_ms": float(self._now),
                    "t_result_ms": float(self._now), "op_id": op_id,
                    "verb": "env.apply", "args": copy.deepcopy(args),
                    "status": "done", "reason": None,
                    "read": {"env": self._current_env()}}
        bad = check_env_apply_args(args)
        self._last = {"op_id": op_id, "verb": "env.apply",
                      "status": "rejected", "reason": bad or "bad_args"}
        return {"t_req_ms": float(self._now), "t_result_ms": float(self._now),
                "op_id": op_id, "verb": "env.apply",
                "args": copy.deepcopy(args), "status": "rejected",
                "reason": bad or "bad_args", "read": {}}

    def capture(self, doc_key: str, seq: int):
        diag = diag_mod()
        base = _FAKE_BASE_RGB.get(doc_key, (128, 128, 128))
        img = diag.synthetic_image(float(seq * 7 + sum(map(ord, doc_key))))
        # Color del ambiente sobre la imagen sintetica (determinista).
        w, h = img["width"], img["height"]
        rgb = bytearray(w * h * 3)
        lift = seq * 6 if doc_key == "doc_nieve" else 0
        for i in range(w * h):
            rgb[i * 3] = min(255, base[0] + lift + (i % 13))
            rgb[i * 3 + 1] = min(255, base[1] + lift + (i % 7))
            rgb[i * 3 + 2] = min(255, base[2] + lift + (i % 5))
        pid = 99999 if self.faults.get("capture_other_pid") else self.client_pid
        return {"width": w, "height": h, "rgb": bytes(rgb),
                "window_pid": int(pid), "window_title": "DayZ",
                "t_ms": float(self._now)}


# ---------------------------------------------------------------------------
# Peer real: backend en proceso (via f4_partida.RealPeer) + tap
# ---------------------------------------------------------------------------

def _make_real_peer_class():
    f4 = f4_mod()

    class _RealPeer(f4.RealPeer):
        """RealPeer de F4 con verbos de ambiente y sin sonda QA.

        Hereda backend en proceso + tap + `_http`/`_result_for`/
        `now_ms`/`close` de `qa/live/f4_partida.py:802-1186`. La espera
        en el mundo no usa la sonda [DSBX_F4] (el cliente va sin
        `@DayZSandbox_QA_F4`): vale `bridge.client_in_world()`.
        """

        name = "real"

        def sleep_ms(self, ms: float) -> None:
            time.sleep(max(0.0, float(ms) / 1000.0))

        sleep_until_ms = Peer.sleep_until_ms

        def wait_in_world(self, timeout_s: float = 180.0) -> dict:
            # No vale bridge.client_in_world(): pide una escena reconciliada, que esta partida no usa, y el 2026-12-03 no se
            # cumplio en 180 s con los dos peers conectados. Basta con que los dos hayan hecho hello y sigan vivos.
            started = time.monotonic()
            deadline = started + float(timeout_s)

            def peers():
                with self.bridge.lock:
                    out = {role: {k: (p or {}).get(k) for k in ("lost", "epoch", "conn")}
                           for role, p in ((r, self.bridge.peers.get(r)) for r in ("server", "client"))}
                    out["reconciled"] = bool(self.bridge.reconciled)
                    return out

            alive_since = None
            while time.monotonic() < deadline:
                state = peers()
                if all(state[r]["conn"] is not None and not state[r]["lost"] for r in ("server", "client")):
                    alive_since = alive_since or time.monotonic()
                    if time.monotonic() - alive_since >= 10.0:
                        break
                else:
                    alive_since = None
                time.sleep(0.25)
            else:
                return {"ready": False, "reason": "sin_cliente_en_mundo",
                        "waited_ms": (time.monotonic() - started) * 1000.0,
                        "source": "bridge_peers", "peers": peers()}
            # Asentamiento tras el hello: carga de mundo y spawn, sin
            # sonda que lo confirme (declarado en el manifiesto).
            time.sleep(20.0)
            return {"ready": True, "reason": None,
                    "waited_ms": (time.monotonic() - started) * 1000.0,
                    "source": "bridge_peers+30s", "peers": peers()}

        def set_doc(self, doc: dict) -> None:
            # Mismo camino que app/tests/test_f2_live.py:184-188 (Env.set_doc).
            with self.backend.store.lock:
                self.backend.store._doc = copy.deepcopy(doc)
                self.backend.store._rev = self.backend.store._rev + 1

        def _env_op(self, path: str, body: dict, verb: str) -> dict:
            since = len(self.tap.records)
            t_req = float(self.now_ms())
            status, obj = self._http("POST", path, body)
            op_id = str(obj.get("op_id") or "") if isinstance(obj, dict) else ""
            if status != 200 or not op_id:
                reason = obj.get("code") if isinstance(obj, dict) else None
                return {"t_req_ms": t_req, "t_result_ms": float(self.now_ms()),
                        "op_id": op_id, "verb": verb, "status": "error",
                        "reason": reason or ("http_%d" % status), "read": {}}
            rec, res = self._result_for(op_id, since, 60.0)
            if res is None:
                return {"t_req_ms": t_req, "t_result_ms": float(self.now_ms()),
                        "op_id": op_id, "verb": verb, "status": "error",
                        "reason": "sin_resultado", "read": {}}
            # El tap ve el resultado un instante antes de que el backend lo procese: preguntar ya a /api/env daba la lectura
            # anterior (partida del 2026-12-03 19:43). Si en 3 s no lo ha procesado, se sigue y el oraculo lo vera.
            limit = time.monotonic() + 3.0
            while time.monotonic() < limit:
                last = self.get_api_env().get("last") or {}
                if last.get("op_id") == op_id:
                    break
                time.sleep(0.01)
            st = str(res.get("status") or "error")
            return {"t_req_ms": t_req, "t_result_ms": float(rec["t_ms"]),
                    "op_id": op_id, "verb": verb, "status": st,
                    "reason": res.get("reason"),
                    "read": res.get("read") if st == "done" else {}}

        def apply(self, doc: dict) -> dict:
            self.set_doc(doc)
            return self._env_op("/api/env/apply",
                                {"doc_id": doc["doc_id"]}, "env.apply")

        def read(self):
            return self._env_op("/api/env/read", {}, "env.read")

        def get_api_env(self) -> dict:
            _status, obj = self._http("GET", "/api/env")
            return obj if isinstance(obj, dict) else {"ok": False}

        def bad_args(self, args: dict) -> dict:
            since = len(self.tap.records)
            t_req = float(self.now_ms())
            ok, order = self.bridge.enqueue_order(
                "env.apply", copy.deepcopy(args), role="server")
            if not ok:
                return {"t_req_ms": t_req, "t_result_ms": float(self.now_ms()),
                        "op_id": "", "verb": "env.apply",
                        "args": copy.deepcopy(args), "status": "error",
                        "reason": "wire_cap_exceeded", "read": {}}
            rec, res = self._result_for(str(order["op_id"]), since, 60.0)
            if res is None:
                return {"t_req_ms": t_req, "t_result_ms": float(self.now_ms()),
                        "op_id": str(order["op_id"]), "verb": "env.apply",
                        "args": copy.deepcopy(args), "status": "error",
                        "reason": "sin_resultado", "read": {}}
            st = str(res.get("status") or "error")
            return {"t_req_ms": t_req, "t_result_ms": float(rec["t_ms"]),
                    "op_id": str(order["op_id"]), "verb": "env.apply",
                    "args": copy.deepcopy(args), "status": st,
                    "reason": res.get("reason"), "read": {}}

    return _RealPeer


class RealCapture:
    """Captura de la ventana del cliente por PID (f4_diag_visual)."""

    def __init__(self, client_pid: int):
        diag = diag_mod()
        self._diag = diag
        self.client_pid = int(client_pid)
        self._win = diag.WinWindows()
        self.gaps = []
        self._guard = diag.CaptureGuard(
            self.client_pid, self._win.list_windows,
            self._win.foreground_hwnd, self._win.capture_client,
            lambda key: None, focus_fn=self._win.focus)

    def capture(self, doc_key: str, seq: int):
        peer_t = None
        self._guard.focus_once_per_scene(doc_key, 0.0)
        img = self._guard.capture(doc_key, 0.0)
        self.gaps = list(self._guard.gaps)
        if img is None:
            return None
        # Titulo real de la ventana del PID (nunca selecciona, solo anota).
        win = diag_mod().find_window_for_pid(
            self._win.list_windows(), self.client_pid) or {}
        return {"width": img["width"], "height": img["height"],
                "rgb": img["rgb"], "window_pid": self.client_pid,
                "window_title": str(win.get("title") or "DayZ"),
                "t_ms": peer_t}


# ---------------------------------------------------------------------------
# Escenario (unico para seco y real)
# ---------------------------------------------------------------------------

class Runner:
    def __init__(self, run_dir: Path, peer: Peer, capture_peer=None):
        self.run_dir = Path(run_dir)
        self.peer = peer
        self.capture_peer = capture_peer if capture_peer is not None else peer
        self.log: list[dict] = []

    # -- piezas ---------------------------------------------------------
    def _apply_with_retry(self, doc: dict) -> dict:
        op = self.peer.apply(doc)
        if op.get("status") != "done" and op.get("reason") == "server_not_ready":
            # Un solo reintento si el servidor acaba de perder el lease.
            self.log.append({"event": "apply_retry_server_not_ready",
                             "doc_id": doc.get("doc_id"),
                             "t_ms": float(self.peer.now_ms())})
            self.peer.sleep_ms(2000.0)
            op = self.peer.apply(doc)
        return op

    def _capture_doc(self, doc_key: str, doc: dict, apply_result_ms: float,
                     captures: dict) -> None:
        diag = diag_mod()
        n = 3 if doc_key == "doc_nieve" else 1
        shots = []
        for seq in range(n):
            self.peer.sleep_until_ms(apply_result_ms + CAPTURE_DELAY_MS
                                     + seq * SNOW_CAPTURE_GAP_MS)
            shot = self.capture_peer.capture(doc_key, seq)
            if shot is None:
                self.log.append({"event": "capture_failed", "doc": doc_key,
                                 "seq": seq, "t_ms": float(self.peer.now_ms())})
                continue
            shot = dict(shot)
            shot["t_ms"] = float(self.peer.now_ms())
            shots.append((seq, shot))
        if not shots:
            return
        def _score(item):
            _seq, s = item
            return diag.image_metrics(s["width"], s["height"], s["rgb"]).get(
                "luz_media") or 0.0
        best_seq, best = max(shots, key=_score)
        cap_dir = self.run_dir / "captures"
        cap_dir.mkdir(parents=True, exist_ok=True)
        for seq, shot in shots:
            name = ("%s.png" % doc_key) if seq == best_seq else (
                "%s_extra%d.png" % (doc_key, seq + 1))
            (cap_dir / name).write_bytes(diag.encode_png(
                shot["width"], shot["height"], shot["rgb"]))
            if seq == best_seq:
                raw = (cap_dir / name).read_bytes()
                captures[doc_key] = {
                    "doc_id": doc["doc_id"], "path": "captures/%s" % name,
                    "t_ms": float(shot["t_ms"]),
                    "window_pid": int(shot["window_pid"]),
                    "window_title": str(shot["window_title"] or "DayZ"),
                    "sha256": hashlib.sha256(raw).hexdigest()}

    def _run_doc(self, doc_key: str, spec: dict, captures: dict) -> dict:
        peer = self.peer
        doc = make_doc(spec)
        apply_op = self._apply_with_retry(doc)
        bundle = {"doc": doc, "apply_op": apply_op, "readings": {}}
        if apply_op.get("status") != "done":
            return bundle
        t_apply = float(apply_op["t_result_ms"])
        readings = {"0": {**apply_op, "api_env": peer.get_api_env()}}
        self._capture_doc(doc_key, doc, t_apply, captures)
        for key, offset in READ_MILESTONES_MS:
            peer.sleep_until_ms(t_apply + offset)
            op = peer.read()
            if op is None:
                self.log.append({"event": "reading_lost", "doc": doc_key,
                                 "milestone": key})
                continue
            readings[key] = {**op, "api_env": peer.get_api_env()}
        bundle["readings"] = readings
        return bundle

    def run(self, manifest: dict) -> dict:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        peer = self.peer
        wait_info = peer.wait_in_world(180.0)
        write_json(self.run_dir / "in_world_wait.json", wait_info)
        if not wait_info.get("ready"):
            write_json(self.run_dir / "manifest.json", manifest)
            verdict = amb_eval_mod().evaluate(self.run_dir)
            write_json(self.run_dir / "verdict.json", verdict)
            return verdict

        captures: dict = {}
        bundles = {}
        # Orden §: dia, nieve, negativo sin nieve tras la nieve, noche.
        for doc_key, spec in DOC_ORDER[:2]:
            bundles[doc_key] = self._run_doc(doc_key, spec, captures)
            write_json(self.run_dir / ("%s.json" % doc_key), bundles[doc_key])

        # Negativo sin nieve: prereq con nieve 800, doc sin clave nieve.
        prereq = peer.read()
        neg_doc = make_doc(DOC_SIN_NIEVE)
        neg_apply = self._apply_with_retry(neg_doc)
        after = peer.read()
        neg = {"prereq_read": prereq, "doc": neg_doc, "apply_op": neg_apply,
               "after_read": after, "api_env": peer.get_api_env()}
        write_json(self.run_dir / "neg_sin_nieve.json", neg)

        noche_key, noche_spec = DOC_ORDER[2]
        bundles[noche_key] = self._run_doc(noche_key, noche_spec, captures)
        write_json(self.run_dir / ("%s.json" % noche_key), bundles[noche_key])

        # Negativo bad_args al final, sin cambios.
        before = peer.read()
        attempt = peer.bad_args(copy.deepcopy(BAD_ARGS))
        after_bad = peer.read()
        write_jsonl(self.run_dir / "neg_bad_args.jsonl", [
            {"before_read": before, "attempt_op": attempt,
             "after_read": after_bad}])

        write_json(self.run_dir / "captures.json", captures)
        write_json(self.run_dir / "manifest.json", manifest)
        write_json(self.run_dir / "amb_runner_log.json", self.log)
        verdict = amb_eval_mod().evaluate(self.run_dir)
        write_json(self.run_dir / "verdict.json", verdict)
        return verdict


# ---------------------------------------------------------------------------
# Procedencia (manifest) y modos seco/real
# ---------------------------------------------------------------------------

def build_manifest(*, git_head, git_dirty: bool, pbo_sha: str,
                   dayz_version: str, mod_server: str, mod_client: str,
                   client_pid: int, accel: float, night_accel: float,
                   dry: bool, extra: dict | None = None) -> dict:
    manifest = {
        "schema": "dsbx-amb-evidence/1",
        "git_head": git_head, "git_dirty": bool(git_dirty), "build": "diag",
        "dayz_version": dayz_version, "map": "chernarusplus",
        "pbo_sha256": pbo_sha,
        "mods": {"server": mod_server, "client": mod_client},
        "server_time_acceleration": float(accel),
        "server_night_time_acceleration": float(night_accel),
        "client_pid": int(client_pid), "started_utc": _utc_iso(),
        "t0_ms": 0.0,
        # Sin sonda en el cliente no se garantiza vista al horizonte.
        "player_view_guaranteed": False,
    }
    if dry:
        manifest["dry"] = True
    if extra:
        manifest.update(extra)
    return manifest


def run_dry(out_dir: Path, *, peer_factory=None) -> dict:
    out_dir = Path(out_dir)
    f4 = f4_mod()
    head, _dirty = f4.git_provenance(REPO_ROOT)
    peer = peer_factory() if peer_factory is not None else FakePeer()
    manifest = build_manifest(
        git_head=head or "0" * 40, git_dirty=False,
        pbo_sha=sha256_file(REPO_ROOT / "DayZSandbox" / "config.cpp"),
        dayz_version="dry-sin-dayz", mod_server="@DayZSandbox",
        mod_client="@DayZSandbox", client_pid=int(peer.client_pid),
        accel=1.0, night_accel=1.0, dry=True)
    try:
        return Runner(out_dir, peer).run(manifest)
    finally:
        peer.close()


def run_real(args) -> dict:
    f4 = f4_mod()
    out_dir, work = Path(args.out), Path(args.work_root)
    work.mkdir(parents=True, exist_ok=True)
    first_doc = make_doc(DOC_DIA)
    ctl = Path(args.server_ctl)
    state = {"server": {"pid": 0, "start_time": ""},
             "client": {"pid": 0, "start_time": ""}}

    def _write_pids():
        (work / "amb_pids_final.json").write_text(
            json.dumps(state, ensure_ascii=False) + "\n",
            encoding="utf-8", newline="\n")

    def _ctl(action):
        found = f4._server_ctl([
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

    extra: dict = {}
    peer = _make_real_peer_class()(
        work_dir=work / "backend", server_profile=args.server_profile,
        client_profile=args.client_profile, doc=first_doc)
    peer.start()  # backend+tap+dsbx_peer.json antes de arrancar DayZ
    try:
        init_c = work / "mission" / "mpmissions" / "dayzOffline.chernarusplus" / "init.c"
        if init_c.is_file():
            removed = sanitize_mission_init(init_c)
            extra["mission_init_removed"] = removed
            try:
                f4.place_player_spawn(init_c)
                extra["player_spawn_placed"] = True
            except Exception as exc:  # sin la llamada exacta no se inventa
                extra["player_spawn_placed"] = False
                extra["player_spawn_error"] = str(exc)
        _ctl("start")
        client_pid = int(state["client"]["pid"])
        if not client_pid:
            raise RuntimeError("ctl no devolvio PID de cliente")
        peer.client_pid = client_pid
        accel, night_accel = 1.0, 1.0
        if args.server_cfg and Path(args.server_cfg).is_file():
            accel, night_accel = parse_server_cfg(
                Path(args.server_cfg).read_text(encoding="utf-8", errors="replace"))
        head = args.git_head
        dirty = bool(args.git_dirty)
        if not head:
            head, dirty = f4.git_provenance(REPO_ROOT)
        manifest = build_manifest(
            git_head=head or "0" * 40, git_dirty=dirty,
            pbo_sha=sha256_file(Path(args.core_pbo)) if args.core_pbo else "0" * 64,
            dayz_version=args.dayz_version or "DayZDiag",
            mod_server=args.mod_server, mod_client=args.mod_client,
            client_pid=client_pid, accel=accel, night_accel=night_accel,
            dry=False, extra=extra)
        capture = RealCapture(client_pid)
        return Runner(out_dir, peer, capture_peer=capture).run(manifest)
    finally:
        peer.close()
        try:
            _ctl("stop")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# CLI (parametros como los de F4)
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Runner de la partida de ambiente (B7).")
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
    p.add_argument("--mod-server", default="")
    p.add_argument("--mod-client", default="")
    p.add_argument("--server-cfg", default="")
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
            args.work_root = str(Path(args.out).parent / "amb-work")
        verdict = run_real(args)
    print(json.dumps({"verdict": verdict["verdict"],
                      "exit_code": verdict["exit_code"],
                      "criteria": {k: v["verdict"]
                                   for k, v in verdict["criteria"].items()}},
                     ensure_ascii=False, sort_keys=True))
    return int(verdict["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
