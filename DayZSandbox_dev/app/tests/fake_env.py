"""Ambiente del servidor falso (brief `plans/2026-12-02-m1-ambiente-brief.md` §4 y §6).

Cumple el contrato del mod: valida antes de tocar nada, aplica con el clima congelado y
lee lo actual. La nieve solo cambia si `e_snow_m >= 0`. Ganchos de prueba: `drift`
(un campo leído distinto del pedido) y `reject` (motivo del rechazo). Solo pruebas.
"""
import threading

PHEN = ("e_over_m", "e_fog_m", "e_rain_m")


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def check_apply_args(args):
    """'' si los args de `env.apply` valen, o 'bad_args' (§4)."""
    if not isinstance(args, dict):
        return "bad_args"
    date = args.get("e_date")
    if not isinstance(date, list) or len(date) != 5 or not all(_int(v) for v in date):
        return "bad_args"
    _y, mo, d, h, mi = date
    if not (1 <= mo <= 12 and 1 <= d <= 31 and 0 <= h <= 23 and 0 <= mi <= 59):
        return "bad_args"
    for k in PHEN:
        v = args.get(k)
        if not _int(v) or not 0 <= v <= 1000:
            return "bad_args"
    wind = args.get("e_wind_mmps")
    if not _int(wind) or not 0 <= wind <= 20000:
        return "bad_args"
    snow = args.get("e_snow_m")
    if not _int(snow) or not -1 <= snow <= 1000:
        return "bad_args"
    return ""


class FakeEnv:
    def __init__(self):
        self._lock = threading.Lock()
        # Estado inicial del servidor: el del mundo antes de tocar nada.
        self.state = {"date": [2026, 6, 15, 12, 0], "over_m": 300, "fog_m": 0, "rain_m": 0,
                      "wind_mmps": 2000, "snow_m": 0, "frozen": 0}
        # solo pruebas
        self.min60 = False       # lee las horas en punto como hace el motor: 13:00 -> 12:60
        self.drift = {}          # campo de la lectura -> delta que se suma al leer
        self.reject = None       # motivo con el que se rechaza el siguiente apply
        self.break_next_read = False
        self.applied = []        # args de cada apply aceptado

    def _read_locked(self):
        env = {k: (list(v) if isinstance(v, list) else v) for k, v in self.state.items()}
        if self.min60 and env["date"][4] == 0 and env["date"][3] > 0:
            env["date"][3:] = [env["date"][3] - 1, 60]
        for field, delta in self.drift.items():
            if field == "date":
                y, mo, d, h, mi = env["date"]
                total = h * 60 + mi + int(delta)
                env["date"] = [y, mo, d, (total // 60) % 24, total % 60]
            else:
                env[field] = max(0, env[field] + int(delta))
        return {"env": env}

    def execute(self, verb, args):
        """(status, reason, read) para un verbo `env.*` en el peer server."""
        with self._lock:
            if verb == "env.read":
                return self._done_locked()
            if verb != "env.apply":
                return "rejected", "unknown_verb", {}
            if self.reject:
                reason, self.reject = self.reject, None
                return "rejected", reason, {}
            bad = check_apply_args(args)
            if bad:
                return "rejected", bad, {}
            self.applied.append(dict(args))
            self.state["date"] = list(args["e_date"])
            self.state["over_m"] = args["e_over_m"]
            self.state["fog_m"] = args["e_fog_m"]
            self.state["rain_m"] = args["e_rain_m"]
            self.state["wind_mmps"] = args["e_wind_mmps"]
            if args["e_snow_m"] >= 0:
                self.state["snow_m"] = args["e_snow_m"]
            self.state["frozen"] = 1
            return self._done_locked()

    def _done_locked(self):
        read = self._read_locked()
        if self.break_next_read:
            self.break_next_read = False
            read["env"]["frozen"] = 7
        return "done", None, read
