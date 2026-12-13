"""S-perf: flecos de la guarda adaptativa del runner (PRF-02), issue #41.

Cada clase cierra un punto de la issue con el ``_run_window`` real, reloj virtual y puente falso:

- ``FinDeVentanaTests``: ningun sondeo puede leer el final de la ventana con la ultima foto pendiente.
- ``UltimoReinicioTests``: el clap que acaba dentro de la ventana no se queda sin reinicio.
- ``ControlCincoPaginasTests``: con fotos de 5 paginas, el e2e a 200 ms separa la politica nueva de la vieja.
- ``TerminalCensuradoTests``: ``_analyze`` no omite el terminal cuyo actor no vuelve a arrancar.
- ``TopePorFaseTests``: el criterio (iii) con el tope por fase de 2 actores, en una rejilla de 50 fases.
"""
from __future__ import annotations

import collections
import json
import random
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

from qa import s_perf_run as r
from qa.tests import test_s_perf_gestos as ge
from qa.tests import test_s_perf_guard as g

VENTANA_S = (r.WARMUP_MS + r.DURATION_MS) / 1000.0
POLL_S = r.POLL_EVERY_MS / 1000.0
CP_ANCHOR_TOL_S = 2.5  # el oraculo acepta la ultima foto hasta 2,5 s despues del fin (s_perf_eval.py: CP_ANCHOR_TOL_MS)


def _via_clasica(test):
    """Sin cadena de gestos por tiempo, como en test_s_perf_guard: el final de la ventana queda solo con sondeos y
    fotos, y el reloj virtual da siempre la misma traza."""
    g._SIN_CADENA.start()
    test.addCleanup(g._SIN_CADENA.stop)


def _run(bridge, step_id="inc2"):
    clock = bridge.clock
    with tempfile.TemporaryDirectory() as tmp, \
            mock.patch.object(r.time, "monotonic", clock.monotonic), \
            mock.patch.object(r.time, "sleep", clock.sleep), \
            mock.patch.object(r.f03_common, "issue_one", bridge.issue_one), \
            mock.patch.object(r.f03_common, "read_job_pages", bridge.read_job_pages):
        return r._run_window(g.FakeCtx(clock, tmp), {}, step_id)


# --- Punto 6: el sondeo de la ventana frente al fin de la ventana -------------------------------------------------


class _UltimaFotoTardeBridge(g.FakeBridge):
    """Un tiron de TIRON_S en la pagina 0 de la penultima foto: la ultima espera el hueco minimo entre fotos
    (SNAP_MIN_GAP_S) y sigue pendiente cuando la ventana acaba en el servidor.

    Ops de 200 ms, gestos que no acaban (el final queda solo con sondeos y fotos) y 5 paginas en la ultima foto."""

    TIRON_S = 2.45
    OP_S = 0.2

    def __init__(self, clock):
        super().__init__(clock, lambda: 1000.0 * self.OP_S)
        self.fotos = 0  # paginas 0 emitidas
        self.window_end_min = None  # cota inferior del fin de la ventana, como la calcula el runner
        self._lat_s = self.OP_S

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = g._norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        page_n = int((args.get("num") or {}).get("page_n", 0) or 0)
        self._lat_s = self._op_latency(verb, job, page_n)
        return super().issue_one(ctx, peer, verb, payload, **kwargs)

    def _latency(self):
        return self._lat_s

    def _op_latency(self, verb, job, page_n):
        if verb == "perf_window_start":
            self.window_end_min = self.clock.t + VENTANA_S
        if verb == "perf_snap" and page_n == 0:
            self.fotos += 1
            if self.fotos == r.CP_COUNT - 1:
                return self.OP_S + self.TIRON_S
        return self.OP_S

    def _act_emote(self, args, issued):
        out, job = super()._act_emote(args, issued)
        self.jobs[job]["terminal"] = float("inf")
        return out, job

    def _snap(self, page_n):
        out, job = super()._snap(page_n)
        out.payload["num"]["pages_n"] = 5 if self.fotos == r.CP_COUNT else 1
        return out, job


class _SondeoLentoBridge(_UltimaFotoTardeBridge):
    """El mismo final con un tiron algo menor: ahora toca un sondeo justo ANTES del fin de la ventana, y ese sondeo
    es lento. Tarda 507 ms, el maximo medido en una ventana real (NOTES_s_perf_guard.md, seccion 1): sale con la
    ventana abierta y el servidor lo contesta con la ventana ya acabada."""

    TIRON_S = 1.83
    SONDEO_LENTO_S = 0.507
    ZONA_LENTA_S = 0.5

    def _op_latency(self, verb, job, page_n):
        lat = super()._op_latency(verb, job, page_n)
        if (verb == "job_read" and job and job == self.window_job and self.fotos == r.CP_COUNT - 1
                and self.window_end_min - self.ZONA_LENTA_S <= self.clock.t < self.window_end_min):
            return self.SONDEO_LENTO_S
        return lat


class FinDeVentanaTests(unittest.TestCase):
    """El oraculo cierra la instancia en la primera lectura que da la ventana por acabada (s_perf_eval.py:2640-2645) y
    una pagina de foto posterior ya no es un checkpoint (s_perf_eval.py:2668-2673). Con la ultima foto pendiente,
    ningun sondeo de la ventana puede ser esa lectura."""

    def setUp(self):
        _via_clasica(self)

    def _final(self, bridge_cls):
        bridge = bridge_cls(g.VClock())
        result = _run(bridge)
        self.assertFalse(result.get("fatal"), "ventana fatal")
        fin = bridge.t0 + VENTANA_S
        polls = [op for op in bridge.ops if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        p0s = [op for op in snaps if op["page_n"] == 0]
        self.assertEqual(len(p0s), r.CP_COUNT)
        ultima = p0s[-1]
        # El escenario se da: la ultima foto sigue pendiente cuando acaba la ventana y todavia cuenta para el oraculo.
        self.assertGreater(ultima["issued"], bridge.window_end_min, "la ultima foto no llego tarde")
        self.assertLessEqual(ultima["result"], fin + CP_ANCHOR_TOL_S, "la ultima foto ya no contaria")
        cierre = next(op for op in polls if op["result"] >= fin)
        fuera = [op for op in snaps if op["issued"] > cierre["issued"]]
        return bridge, polls, ultima, cierre, fuera

    def test_poll_due_after_the_window_end_waits_for_the_last_photo(self):
        bridge, polls, ultima, cierre, fuera = self._final(_UltimaFotoTardeBridge)
        wem = bridge.window_end_min
        # Tocaba un sondeo entre el fin de la ventana y la ultima foto: emitido ahi, lee el final.
        previo = [op for op in polls if op["issued"] < wem][-1]
        toca = previo["result"] + POLL_S
        self.assertTrue(wem <= toca < ultima["issued"] - 0.1,
                        f"el sondeo no tocaba entre el fin y la ultima foto: {(toca - wem) * 1000:+.0f} ms del fin")
        self.assertEqual(
            len(fuera), 0,
            f"{len(fuera)} paginas de foto emitidas despues de leer el final de la ventana "
            f"(lectura emitida a {(cierre['issued'] - wem) * 1000:+.0f} ms del fin)")

    def test_slow_poll_issued_just_before_the_window_end_cannot_close_it(self):
        bridge, polls, ultima, cierre, fuera = self._final(_SondeoLentoBridge)
        wem = bridge.window_end_min
        # Tocaba un sondeo en los ultimos 300 ms antes del fin: a 507 ms, el servidor lo contesta con la ventana
        # acabada. El runner no puede saber cuanto va a tardar: un sondeo que no cabe entero antes del fin no sale.
        previo = [op for op in polls if op["issued"] < wem - _SondeoLentoBridge.ZONA_LENTA_S][-1]
        toca = previo["result"] + POLL_S
        self.assertTrue(wem - 0.3 <= toca <= wem - 0.05,
                        f"el sondeo no tocaba justo antes del fin: {(toca - wem) * 1000:+.0f} ms del fin")
        self.assertEqual(
            len(fuera), 0,
            f"{len(fuera)} paginas de foto emitidas despues de leer el final de la ventana "
            f"(lectura emitida a {(cierre['issued'] - wem) * 1000:+.0f} ms del fin, "
            f"contestada a {(cierre['result'] - wem) * 1000:+.0f} ms)")


# --- Punto 1: el ultimo reinicio de gesto de la ventana ------------------------------------------------------------


class _FotoFinalLentaBridge(ge.GestosBridge):
    """El patron del P2 de la issue: paginas de foto a 0,2 s, salvo las 4 ultimas de la foto final, a 0,507 s (el
    maximo medido en una ventana real, NOTES_s_perf_guard.md, seccion 1)."""

    def __init__(self, clock):
        super().__init__(clock)
        self.paginas = 0

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        page_s = 0.2
        if verb == "perf_snap":
            if self.paginas > 5 * (r.CP_COUNT - 1):
                page_s = 0.507
            self.paginas += 1
        with mock.patch.object(ge, "SNAP_PAGE_S", page_s):
            return super().issue_one(ctx, peer, verb, payload, **kwargs)


def _claps_de_cola(bridge, cola_s):
    """Claps que acaban en los ultimos ``cola_s`` de la ventana medida: (fin del clap, emision del arranque siguiente
    de ese actor, ese arranque en el motor). Los dos ultimos valen ``inf`` si el actor no vuelve a arrancar."""
    hi = bridge.t0 + VENTANA_S
    por_actor = collections.defaultdict(list)
    for start in bridge.starts:
        por_actor[start["actor"]].append((start["engine_start"], start["issued"]))
    claps = []
    for arranques in por_actor.values():
        arranques.sort()
        for i, (inicio, _emitido) in enumerate(arranques):
            fin_clap = inicio + ge.CLAP_S
            if not hi - cola_s <= fin_clap <= hi:
                continue
            siguiente, emitido = arranques[i + 1] if i + 1 < len(arranques) else (float("inf"), float("inf"))
            claps.append((fin_clap, emitido, siguiente))
    return claps


class UltimoReinicioTests(unittest.TestCase):
    """Cadena de gestos por tiempo. El P2 de la issue: con la foto final lenta, la reserva de paginas no deja pedir
    el gesto que vence durante la foto, y el runner de la PR #39 entraba en ``finish()`` sin pedirlo. El asentamiento
    inicial desplaza la cadena frente a las fotos un periodo de gesto entero: en cada fase, el clap que acaba en la
    cola de la ventana vuelve a pedirse siempre (tambien el que espera a que acabe la foto final) y el rato sin gesto
    dentro de la ventana no pasa del liston de test_s_perf_gestos."""

    FASES = [round(0.45 * k, 2) for k in range(8)]  # 0..3,15 s: un periodo de gesto (3,58 s)
    COLA_S = 3.5  # el clap dura 3,0 s: en la cola cae el ultimo de cada actor
    HUECO_MAX_S = 0.9  # el mismo liston que test_s_perf_gestos

    def _cola(self, bridge_cls, step_id):
        """Claps de la cola de todas las fases, y cuantos esperaron a que acabara la foto final para volver a pedirse."""
        claps, esperaron = [], 0
        for settle in self.FASES:
            with mock.patch.object(ge, "GestosBridge", bridge_cls), mock.patch.object(ge, "SNAP_PAGE_S", 0.2), \
                    mock.patch.object(r, "EMOTE_SETTLE_S", settle):
                bridge, _ctx, result = ge._run(step_id)
            self.assertFalse(result.get("fatal"), f"ventana fatal en {step_id}, fase {settle}")
            rechazados = [op for op in bridge.ops if op["verb"] == "act_emote_run" and op["status"] != "done"]
            self.assertEqual(rechazados, [], f"gestos rechazados en {step_id}, fase {settle}")
            snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
            self.assertEqual(len(snaps), 5 * r.CP_COUNT)
            self.assertLess(snaps[-5]["issued"], bridge.t0 + VENTANA_S, "la foto final empieza con la ventana acabada")
            cola = _claps_de_cola(bridge, self.COLA_S)
            esperaron += sum(1 for _fin, emitido, _sig in cola if snaps[-1]["result"] <= emitido < float("inf"))
            claps.extend((fin_clap, sig, min(sig, bridge.t0 + VENTANA_S) - fin_clap) for fin_clap, _emi, sig in cola)
        return claps, esperaron

    def test_last_clap_of_the_window_restarts_in_every_phase(self):
        for patron, bridge_cls in (("paginas a 0,2 s", ge.GestosBridge), ("foto final lenta", _FotoFinalLentaBridge)):
            for step_id, actores in (("inc1", 1), ("inc2", 2)):
                claps, esperaron = self._cola(bridge_cls, step_id)
                with self.subTest(patron=patron, step_id=step_id):
                    self.assertGreaterEqual(len(claps), len(self.FASES) * actores // 2,
                                            f"pocos claps en la cola de la ventana: {len(claps)}")
                    sin_reinicio = [round(fin_clap, 3) for fin_clap, sig, _hueco in claps if sig == float("inf")]
                    self.assertEqual(sin_reinicio, [], "claps de la cola cuyo actor no vuelve a pedirse")
                    huecos = sorted(hueco for _fin, _sig, hueco in claps)
                    self.assertLessEqual(
                        huecos[-1], self.HUECO_MAX_S,
                        f"un clap de la cola se queda {huecos[-1] * 1000:.0f} ms sin gesto dentro de la ventana "
                        f"(peores: {[round(h * 1000) for h in huecos[-4:]]})")
                    if bridge_cls is _FotoFinalLentaBridge:
                        # El escenario se da: la reserva de paginas retiene algun reinicio hasta despues de la foto.
                        self.assertGreaterEqual(esperaron, 1, "ningun reinicio espero a que acabara la foto final")


# --- Punto 5: control a 200 ms con fotos de 5 paginas --------------------------------------------------------------


class _CincoPaginasBridge(g.FakeBridge):
    """El puente del barrido e2e con fotos de 5 paginas, como las de inc2 en la partida real del 4-dic
    (test_s_perf_fotos.py). Con 1 pagina, a 200 ms constantes nada separa la politica nueva de la vieja."""

    def _snap(self, page_n):
        out, job = super()._snap(page_n)
        out.payload["num"]["pages_n"] = 5
        return out, job


class ControlCincoPaginasTests(unittest.TestCase):
    def setUp(self):
        _via_clasica(self)
        patch = mock.patch.object(g, "FakeBridge", _CincoPaginasBridge)
        patch.start()
        self.addCleanup(patch.stop)

    def test_new_policy_clears_the_e2e_bar_with_five_page_photos(self):
        sweep = g._collect_sweep(lambda: (lambda: g.CONST_200_MS))
        self.assertEqual({len([op for op in p["bridge"].ops if op["verb"] == "perf_snap"]) for p in sweep["phases"]},
                         {5 * r.CP_COUNT}, "las fotos del barrido no llevan 5 paginas")
        g.E2EGuardTests._assert_sweep(self, sweep, "e2e-200 con 5 paginas")

    def test_old_policy_overlaps_checkpoints_with_five_page_photos(self):
        sweep = g._collect_sweep(lambda: (lambda: g.CONST_200_MS), guard=1.3, maintain=g._legacy_maintain)
        for p in sweep["phases"]:
            self.assertFalse(p["result"].get("fatal"))
        fases = [p["offset"] for p in sweep["phases"] if p["a"]["overlaps"]]
        self.assertGreater(sweep["overlaps"], 0,
                           "la politica vieja (8c82bc3) deberia solapar checkpoints a 200 ms con fotos de 5 paginas")
        self.assertGreaterEqual(len(fases), 3, f"solapes en pocas fases: {fases}")
        self.assertTrue(g._sweep_is_red(sweep))


# --- Punto 3: terminal censurado en _analyze -----------------------------------------------------------------------


def _puente_sintetico(gestos, t0=1000.0):
    """Puente minimo para ``_analyze``. ``gestos`` = [(actor, terminal, arranque_siguiente | None), ...], en segundos
    del reloj del puente: cada terminal es un trabajo de gesto y cada arranque, el ``act_emote_run`` siguiente de ese
    actor."""
    jobs = {"win": {"actor": "", "terminal": t0 + VENTANA_S, "status": "done"}}
    emote_jobs = set()
    starts = []
    for i, (actor, terminal, siguiente) in enumerate(gestos):
        job = f"e{i}"
        jobs[job] = {"actor": actor, "terminal": terminal, "status": "done"}
        emote_jobs.add(job)
        if siguiente is not None:
            starts.append({"issued": siguiente, "actor": actor, "job": f"n{i}"})
    return types.SimpleNamespace(t0=t0, ops=[], jobs=jobs, emote_jobs=emote_jobs, starts=starts,
                                 releases=collections.Counter({job: 1 for job in emote_jobs}), window_job="win")


class TerminalCensuradoTests(unittest.TestCase):
    """Un terminal dentro de la ventana cuyo actor no vuelve a arrancar tiene la latencia censurada por el fin de la
    ventana: solo se sabe que es mayor o igual que ``fin - terminal``. ``_analyze`` lo lista en ``censored`` con esa cota y la
    cota entra en el p90 de su zona sin poder mejorar el criterio (iii): ``p90_in`` nunca baja y ``p90_out`` nunca
    sube por contarla. Las listas ``lat_in`` y ``lat_out`` siguen llevando solo las muestras completas."""

    def setUp(self):
        self.cps = g._checkpoints(_puente_sintetico([]))
        self.fin = 1000.0 + VENTANA_S

    def test_terminal_without_restart_is_listed_with_its_lower_bound(self):
        cps, fin = self.cps, self.fin
        a = g._analyze(_puente_sintetico([
            ("a1", cps[3] - 3.0, cps[3] - 2.5),  # fuera de zona, reinicio a 0,5 s
            ("a2", fin - 10.0, None),            # dentro de la ventana y no vuelve a arrancar
            ("a3", fin + 3.0, None),             # acaba con la ventana ya cerrada (lo para finish): no es censura
            ("a4", float("inf"), None),          # nunca acabo
            ("a1", fin - 6.0, fin - 5.5),        # otro actor arranca despues: no quita la censura de a2
        ]))
        self.assertEqual(len(a["censored"]), 1, a["censored"])
        cens = a["censored"][0]
        self.assertEqual((cens["job"], cens["actor"], cens["zone"]), ("e1", "a2", "out"))
        self.assertAlmostEqual(cens["terminal"], fin - 10.0)
        self.assertAlmostEqual(cens["bound"], 10.0)
        self.assertEqual(len(a["lat_out"]), 2)
        self.assertEqual(a["lat_in"], [])

    def test_restart_counts_only_before_window_end(self):
        for start, complete in ((59.5, True), (60.0, False),
                                (60.3, False), (None, False)):
            with self.subTest(start=start):
                bridge = _puente_sintetico([("a1", 58.0, start),
                                            ("a2", 57.0, 59.0)], t0=60.0 - VENTANA_S)
                with mock.patch.object(g, "_checkpoints", return_value=[59.9]):
                    a = g._analyze(bridge)
                self.assertEqual(a["lat_in"], [1.5] if complete else [])
                self.assertEqual(a["lat_out"], [2.0])
                self.assertEqual([(c["actor"], c["bound"]) for c in a["censored"]],
                                 [] if complete else [("a1", 2.0)])

    def test_terminal_at_or_after_end_is_not_an_observation(self):
        bridge = _puente_sintetico([
            ("a1", 60.0, 60.5), ("a2", 60.1, 60.5),
        ], t0=60.0 - VENTANA_S)
        with mock.patch.object(g, "_checkpoints", return_value=[61.0]):
            a = g._analyze(bridge)
        self.assertEqual((a["lat_in"], a["lat_out"], a["censored"]), ([], [], []))
        self.assertEqual(a["pair_in_zone"], 0)

    def test_unknown_window_end_keeps_observed_restarts(self):
        bridge = _puente_sintetico([("a1", 58.0, 60.3), ("a2", 57.0, None)])
        bridge.t0 = None
        a = g._analyze(bridge)
        self.assertEqual(a["lat_in"], [])
        self.assertEqual(a["censored"], [])
        self.assertEqual(len(a["lat_out"]), 1)
        self.assertAlmostEqual(a["lat_out"][0], 2.3)

    def test_bound_inside_the_guard_zone_enters_p90_in(self):
        cps, fin = self.cps, self.fin
        gestos = [("a1", cps[i] - 1.0, cps[i] - 0.8) for i in range(1, 10)]  # 9 en zona, reinicio a 0,2 s
        gestos.append(("a2", fin - 8.0, None))  # en zona (1,9 s antes de un checkpoint), al menos 8 s sin reinicio
        a = g._analyze(_puente_sintetico(gestos))
        self.assertEqual([c["zone"] for c in a["censored"]], ["in"])
        self.assertEqual((len(a["lat_in"]), len(a["d_in"])), (9, 9))
        self.assertAlmostEqual(a["p90_in"], g._pct([0.2] * 9 + [8.0], 0.9))

    def test_small_bound_inside_the_zone_does_not_lower_p90_in(self):
        cps = self.cps
        a = g._analyze(_puente_sintetico([
            ("a1", cps[2] - 1.0, cps[2] + 2.0),  # en zona, 3,0 s
            ("a1", cps[6] - 1.0, cps[6] + 3.0),  # en zona, 4,0 s
            ("a2", cps[12] - 0.7, None),         # en zona, cota 1,9 s: contada como muestra bajaria el p90
        ]))
        self.assertEqual([c["zone"] for c in a["censored"]], ["in"])
        self.assertAlmostEqual(a["censored"][0]["bound"], 1.9)
        self.assertAlmostEqual(a["p90_in"], g._pct([3.0, 4.0], 0.9))

    def test_bound_outside_the_zone_can_only_lower_p90_out(self):
        cps, fin = self.cps, self.fin
        base = [("a1", cps[2] - 3.0, cps[2] - 2.0),  # fuera de zona, 1,0 s
                ("a1", cps[6] - 3.0, cps[6] - 1.0)]  # fuera de zona, 2,0 s
        grande = g._analyze(_puente_sintetico(base + [("a2", fin - 20.0, None)]))  # cota 20 s: subiria el p90
        self.assertEqual([c["zone"] for c in grande["censored"]], ["out"])
        self.assertAlmostEqual(grande["p90_out"], g._pct([1.0, 2.0], 0.9))
        pequena = g._analyze(_puente_sintetico(base + [("a2", fin - 0.3, None)]))  # cota 0,3 s: lo baja
        self.assertEqual([c["zone"] for c in pequena["censored"]], ["out"])
        self.assertAlmostEqual(pequena["p90_out"], g._pct([0.3, 1.0, 2.0], 0.9))
        self.assertEqual((len(grande["lat_out"]), len(pequena["lat_out"])), (2, 2))

    def test_censored_terminal_too_close_to_a_checkpoint_is_listed_but_not_compared(self):
        cps = self.cps
        a = g._analyze(_puente_sintetico([
            ("a1", cps[2] - 1.0, cps[2] - 0.8),  # en zona, 0,2 s
            ("a1", cps[6] - 3.0, cps[6]),        # fuera de zona, 3,0 s
            ("a2", cps[12] - 0.3, None),         # a 0,3 s del checkpoint: ninguna op cabe; cota 1,5 s, no se compara
        ]))
        self.assertEqual([c["zone"] for c in a["censored"]], ["unrecoverable"])
        self.assertAlmostEqual(a["censored"][0]["bound"], 1.5)
        self.assertAlmostEqual(a["p90_in"], 0.2)   # contada en zona lo subiria
        self.assertAlmostEqual(a["p90_out"], 3.0)  # contada fuera de zona lo bajaria

    def test_sweep_pool_keeps_the_censored_bounds(self):
        cps, fin = self.cps, self.fin
        completos = [("a1", cps[1] - 1.0, cps[1] - 0.8),  # en zona, 0,2 s
                     ("a1", cps[3] - 3.0, cps[3] - 2.5)]  # fuera de zona, 0,5 s
        con_cota = completos + [("a2", fin - 8.0, None)]  # en zona, al menos 8 s sin reinicio
        fases = [con_cota, con_cota] + [completos] * (len(g.PHASE_OFFSETS) - 2)
        puentes = iter([_puente_sintetico(gestos) for gestos in fases])
        with mock.patch.object(g, "_run_e2e", lambda *a, **k: (next(puentes), {"fatal": False})):
            sweep = g._collect_sweep(lambda: None)
        self.assertEqual(len(sweep["censored"]), 2)
        self.assertEqual((len(sweep["lat_in"]), len(sweep["lat_out"])), (len(fases), len(fases)))
        self.assertAlmostEqual(sweep["p90_in"], g._pct([0.2] * len(fases) + [8.0, 8.0], 0.9))
        self.assertAlmostEqual(sweep["p90_out"], 0.5)


# --- Punto 4: tope por fase con 2 actores --------------------------------------------------------------------------

REJILLA_FINA = [round(k * 0.05, 2) for k in range(50)]  # [0, GRID_PERIOD_S) en pasos de 0,05 s: 5 veces la del e2e


def _willy():
    """Las latencias de Willy del e2e, con la misma semilla en cada fase (como ``test_e2e_willy_empirical``)."""
    lat = json.loads(g.WILLY_LAT.read_text(encoding="utf-8"))

    def make_draw():
        rng = random.Random(20261130)
        return lambda: rng.choice(lat)

    return make_draw


def _difs_por_fase(sweep):
    """``p90_in - p90_out`` de cada fase a la que se aplica el tope: las que tienen 4 muestras o mas en zona."""
    return {p["offset"]: p["a"]["p90_in"] - p["a"]["p90_out"] for p in sweep["phases"]
            if len(p["a"]["lat_in"]) >= 4 and p["a"]["p90_out"] is not None}


class TopePorFaseTests(unittest.TestCase):
    """El criterio (iii) como lo decidio el Auditor el 5-dic-2026: 1,03 s para el pool y 1,27 s para cada fase, la
    cota derivada con 2 actores a la vez (``cota del pool + 0,10*N*(T_poll + L_poll)``, N = 2).

    Con el tope por fase en 1,03 s el e2e pasaba por su rejilla de 10 fases: en una de 50, la politica nueva lo
    supera en algunas.

    La politica nueva se barre a 200 ms constantes y con fotos de 1 pagina, el caso para el que se derivo la cota:
    sin sorteo, el resultado no depende de ninguna semilla. Con latencias sorteadas el tope por fase de un solo
    barrido depende de la semilla: ese criterio se juzga con las muestras de 21 semillas juntas, en el e2e de Willy
    de test_s_perf_guard.py y, con fotos de 1 y de 5 paginas, en test_s_perf_runner52.py (NOTES_s_perf_guard.md,
    6.4 y 7)."""

    def setUp(self):
        _via_clasica(self)
        patch = mock.patch.object(g, "PHASE_OFFSETS", REJILLA_FINA)
        patch.start()
        self.addCleanup(patch.stop)

    def test_caps_are_the_derived_bounds(self):
        self.assertAlmostEqual(g.POOL_LATENCY_CAP_S, 1.03)
        self.assertAlmostEqual(g.PER_PHASE_LATENCY_CAP_S, g.POOL_LATENCY_CAP_S + 0.10 * 2 * (POLL_S + 0.20))
        self.assertAlmostEqual(g.PER_PHASE_LATENCY_CAP_S, 1.27)

    def test_new_policy_clears_the_e2e_bar_on_a_fine_grid(self):
        etiqueta = "rejilla fina, 1 pagina a 200 ms"
        sweep = g._collect_sweep(lambda: (lambda: g.CONST_200_MS))
        self.assertEqual(len(sweep["phases"]), len(REJILLA_FINA))
        difs = _difs_por_fase(sweep)
        self.assertGreaterEqual(len(difs), 20, f"el tope por fase se aplica a pocas fases: {len(difs)}")
        g.E2EGuardTests._assert_sweep(self, sweep, etiqueta)
        # Las dos cotas muerden: 1 ms por debajo de la peor fase, o del pool, ese mismo barrido ya no pasa.
        for cota, valor, aviso in (("PER_PHASE_LATENCY_CAP_S", max(difs.values()), "diff por fase"),
                                   ("POOL_LATENCY_CAP_S", g._pool_diff(sweep), "(iii) pool")):
            with mock.patch.object(g, cota, valor - 0.001), self.assertRaises(AssertionError) as rojo:
                g.E2EGuardTests._assert_sweep(self, sweep, etiqueta)
            self.assertIn(aviso, str(rojo.exception))

    def test_old_policy_breaks_the_per_phase_cap_on_the_fine_grid(self):
        sweep = g._collect_sweep(_willy(), guard=1.3, maintain=g._legacy_maintain)
        for p in sweep["phases"]:
            self.assertFalse(p["result"].get("fatal"))
        fuera = {fase: round(d * 1000) for fase, d in _difs_por_fase(sweep).items()
                 if d > g.PER_PHASE_LATENCY_CAP_S}
        self.assertGreaterEqual(
            len(fuera), 1, "la politica vieja (8c82bc3) deberia superar el tope por fase con latencias de Willy")


if __name__ == "__main__":
    unittest.main()
