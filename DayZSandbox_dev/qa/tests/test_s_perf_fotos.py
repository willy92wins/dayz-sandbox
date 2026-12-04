"""S-perf: las 13 fotos de inc2 caben en la ventana sea cual sea la fase entre gestos y checkpoints.

Partida real del 4-dic en Willy (01b6473, PC en calma): con dos cadenas de gestos y cinco paginas por foto, el trabajo sin
prisa metido entre paginas retrasaba cada foto hasta empujar a la siguiente, y la ultima quedo fuera de la ventana. Se
ejecuta el ``_run_window`` real con reloj virtual y las latencias medidas en esa partida: 199 ms la op encadenada, 90 ms
tras una pausa y 20 ms el gesto que espera su hora.
"""
from __future__ import annotations

import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

from qa import s_perf_run as r
from qa.tests import test_s_perf_guard as g

FASES = 60


class _WillyBridge(g.FakeBridge):
    """Latencias de la partida real y claps de ~3,0 s que acaban solos."""

    def __init__(self, clock, rng):
        super().__init__(clock, lambda: 199.0)
        self.rng = rng
        self.last = 0.0

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        idle = self.clock.t - self.last
        if idle < 0.015:
            ms = 199.0
        elif idle < 0.1:
            ms = self.rng.uniform(110.0, 190.0)
        else:
            ms = 20.0 if verb == "act_emote_run" else 90.0
        if self.rng.random() < 0.02:  # un tiron suelto del servidor
            ms += self.rng.uniform(50.0, 400.0)
        self.draw_ms = lambda: ms
        out = super().issue_one(ctx, peer, verb, payload, **kwargs)
        self.last = self.clock.t
        return out

    def _act_emote(self, args, issued):
        actor_id = str((args.get("str") or {}).get("actor_id") or "")
        job = self._next_id("e")
        self.jobs[job] = {"actor": actor_id, "terminal": self.clock.t + self.rng.uniform(2.95, 3.1),
                          "status": "running"}
        self.emote_jobs.add(job)
        self.starts.append({"issued": issued, "actor": actor_id, "job": job})
        return g._outcome(self._next_id("o"), "act_emote_run", {"str": {"job": job}, "num": {}, "rows": []},
                          issued, self.clock.t), job

    def _snap(self, page_n):
        out, job = super()._snap(page_n)
        out.payload["num"]["pages_n"] = 5
        return out, job


def _partida(seed):
    rng = random.Random(seed)
    clock = g.VClock()
    bridge = _WillyBridge(clock, rng)
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.object(r.time, "monotonic", clock.monotonic), \
            mock.patch.object(r.time, "sleep", clock.sleep), \
            mock.patch.object(r.f03_common, "issue_one", bridge.issue_one), \
            mock.patch.object(r.f03_common, "read_job_pages", bridge.read_job_pages), \
            mock.patch.object(r, "EMOTE_SETTLE_S", rng.uniform(1.5, 2.6)):
        result = r._run_window(g.FakeCtx(clock, tmp), {}, "inc2")
    return bridge, result


class FotosEnVentanaTests(unittest.TestCase):
    def test_every_photo_counts_in_every_phase(self):
        malas = []
        for seed in range(FASES):
            bridge, result = _partida(seed)
            snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
            fotos = [op["result"] for op in snaps if op["page_n"] == 0]  # la sonda la hace al responder
            gaps = [(b - a) * 1000.0 for a, b in zip(fotos, fotos[1:])]
            fin = bridge.t0 + (r.WARMUP_MS + r.DURATION_MS) / 1000.0
            leido = next(op["issued"] for op in bridge.ops if op["verb"] == "job_read"
                         and op["job"] == bridge.window_job and op["result"] >= fin)
            fallos = []
            if result.get("fatal"):
                fallos.append("fatal")
            if len(fotos) != r.CP_COUNT or len(snaps) != 5 * r.CP_COUNT:
                fallos.append(f"{len(fotos)} fotos, {len(snaps)} paginas")
            if not all(4000.0 <= gap <= 6000.0 for gap in gaps):
                fallos.append(f"huecos {min(gaps):.0f}..{max(gaps):.0f} ms")
            # El oraculo solo cuenta las paginas anteriores a la lectura que ve acabada la ventana.
            if snaps[-1]["issued"] > leido:
                fallos.append("paginas despues de leer el final de la ventana")
            if g._analyze(bridge)["max_poll_gap"] > g.PRF03_POLL_MAX_GAP_S:
                fallos.append("sondeo de ventana a mas de 2,5 s")
            if any(bridge.releases[job] != 1 for job in bridge.emote_jobs):
                fallos.append("gestos sin liberar una sola vez")
            if fallos:
                malas.append((seed, fallos))
        self.assertEqual(malas, [], f"{len(malas)} de {FASES} fases")


if __name__ == "__main__":
    unittest.main()
