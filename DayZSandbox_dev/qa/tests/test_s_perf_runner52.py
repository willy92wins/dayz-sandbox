"""S-perf: el reinicio del gesto tras un cierre rapido, con varias semillas (issue #52).

En la via clasica el gesto siguiente no se pide antes de ``EMOTE_RESTART_DELAY_S`` desde que se vio el terminal. Si
leer y registrar el terminal tardaba menos que eso, el pase seguia sin pedirlo y el arranque quedaba para otro pase:
el siguiente solo puede empezar tras otro sondeo de la ventana y, cerca de un checkpoint, tras la foto. Con las
latencias de Willy, en 21 semillas, pasaba en todos los cierres rapidos con presupuesto: hasta 2 s tarde, y mas de
medio segundo en mas de la mitad.

- ``ArranqueTrasCierreRapidoTests``: unitarias de ``_ActorDriver.maintain``; el pase espera lo que falta y pide el
  gesto, si la espera y la op caben en el presupuesto.
- ``ArranqueAplazadoBarridoTests``: el ``_run_window`` real con reloj virtual y puente falso, 21 semillas, fotos de
  1 y de 5 paginas. Ningun arranque que cabia se queda para otro pase, ninguno sale antes del retraso minimo y los
  invariantes del barrido (solapes, cadencia, liberaciones, regla 12, sondeo PRF-03) se cumplen en todas.
- ``CriterioVariasSemillasTests``: el criterio (iii) con las muestras de las 21 semillas juntas y las cotas de
  siempre, con fotos de 1 y de 5 paginas, y el control con la politica vieja.
"""
from __future__ import annotations

import json
import random
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

from qa import s_perf_run as r
from qa.tests import test_s_perf_guard as g
from qa.tests import test_s_perf_runner41 as t41

# La semilla del e2e y las 20 siguientes: las 21 con las que se midio la issue 52 y con las que se juzga el e2e.
SEMILLAS = g.WILLY_SEEDS
PAGINAS = (1, 5)
# Margen para no depender de la tolerancia de coma flotante con que el runner compara su presupuesto.
EPS_S = 1e-6


# --- Unitarias: el pase que cierra un terminal pide el gesto siguiente -----------------------------------------------


class _Reloj:
    """Reloj de las unitarias: lo avanzan las ops del puente y las esperas del runner. Con ``corto_s`` la primera
    espera vuelve ese tiempo antes de lo pedido."""

    def __init__(self, t=100.0, corto_s=0.0):
        self.t = float(t)
        self.corto_s = float(corto_s)
        self.esperas = []

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.esperas.append(float(seconds))
        self.t += float(seconds) - self.corto_s
        self.corto_s = 0.0


def _out(state="", job="", pages_n=2):
    payload = {"str": {"state": state}, "num": {"pages_n": pages_n}}
    if job:
        payload["str"]["job"] = job
    return types.SimpleNamespace(status="done", reason="", op_id="o", payload=payload)


def _gesto(actor, **campos):
    st = {"actor_id": actor, "job": f"j_{actor}", "next_poll": 0.0, "next_start": 0.0,
          "pending_free": "", "pending_out": None, "pending_seen": 0.0}
    st.update(campos)
    return st


class ArranqueTrasCierreRapidoTests(unittest.TestCase):
    """Un pase de ``maintain`` sobre terminales ya acabados. El terminal se ve en T0 (el instante de emitir la
    lectura de la pagina 0): el gesto siguiente no puede salir antes de T0 + EMOTE_RESTART_DELAY_S."""

    T0 = 100.0
    ARRANQUE_S = 0.2
    FREE_S = 0.2

    def _pase(self, emotes, *, deadline=None, lectura_s=0.05, registro_s=0.05, limpio=True, en_marcha=(),
              allow_new=True, corto_s=0.0):
        reloj = _Reloj(self.T0, corto_s)
        drv = r._ActorDriver(mock.MagicMock(), "inc2", 4)
        drv.emotes = emotes
        eventos = []

        def read_job(ctx, job):
            eventos.append(("lectura", job, reloj.t))
            reloj.t += lectura_s
            return _out("running" if job in en_marcha else "done")

        def record(ctx, job, out, actor):
            eventos.append(("registro", actor, reloj.t))
            reloj.t += registro_s
            return {"cancel_req_tick_ms": 1.0, "cancel_clean_b": 1 if limpio else 0}

        def start(ctx, actor, *args, **kwargs):
            eventos.append(("arranque", actor, reloj.t))
            reloj.t += self.ARRANQUE_S
            return _out(job=f"n_{actor}")

        def free(ctx, job):
            eventos.append(("free", job, reloj.t))
            reloj.t += self.FREE_S

        with mock.patch.object(r, "_read_job", side_effect=read_job), \
                mock.patch.object(r, "_record_emote_cycle", side_effect=record), \
                mock.patch.object(r, "_start_emote", side_effect=start), \
                mock.patch.object(r, "_free_job", side_effect=free), \
                mock.patch.object(r.time, "monotonic", reloj.monotonic), \
                mock.patch.object(r.time, "sleep", reloj.sleep):
            drv.maintain(allow_new=allow_new, deadline=deadline)
        return drv, reloj, eventos

    @staticmethod
    def _arranques(eventos):
        return [(quien, t) for clase, quien, t in eventos if clase == "arranque"]

    def test_fast_close_restarts_in_the_same_pass_at_the_minimum_delay(self):
        # Lectura y registro en 0,10 s: al gesto siguiente le faltan 0,10 s. El pase los espera y lo pide.
        drv, reloj, eventos = self._pase([_gesto("a1")])
        arranques = self._arranques(eventos)
        self.assertEqual([quien for quien, _t in arranques], ["a1"],
                         "el pase que cerro el terminal no pidio el gesto siguiente")
        self.assertAlmostEqual(arranques[0][1], self.T0 + r.EMOTE_RESTART_DELAY_S, places=6)
        self.assertAlmostEqual(sum(reloj.esperas), r.EMOTE_RESTART_DELAY_S - 0.10, places=6)
        self.assertEqual(drv.emotes[0]["job"], "n_a1")
        # Regla 12: el free del trabajo viejo, despues del arranque del siguiente de ese actor.
        self.assertEqual([clase for clase, _q, _t in eventos], ["lectura", "registro", "arranque", "free"])
        self.assertEqual(drv._frees, [])

    def test_wait_that_ends_a_hair_early_still_restarts(self):
        # time.sleep puede volver un pelo antes de lo pedido (otro reloj, redondeo). El gesto se pide igual: el
        # pase ya espero lo que faltaba y no lo deja para otro por una decima de microsegundo.
        drv, reloj, eventos = self._pase([_gesto("a1")], corto_s=1e-7)
        arranques = self._arranques(eventos)
        self.assertEqual([quien for quien, _t in arranques], ["a1"], "el pase espero y no pidio el gesto")
        self.assertAlmostEqual(arranques[0][1], self.T0 + r.EMOTE_RESTART_DELAY_S, places=6)
        self.assertEqual(drv.emotes[0]["job"], "n_a1")

    def test_slow_close_restarts_without_waiting(self):
        # Control: con ops de 0,2 s el retraso minimo ya ha pasado al acabar el registro.
        drv, reloj, eventos = self._pase([_gesto("a1")], lectura_s=0.2, registro_s=0.2)
        arranques = self._arranques(eventos)
        self.assertEqual([quien for quien, _t in arranques], ["a1"])
        self.assertAlmostEqual(arranques[0][1], self.T0 + 0.4, places=6)
        self.assertEqual(reloj.esperas, [])

    def test_two_actors_closing_fast_both_restart_in_the_same_pass(self):
        drv, reloj, eventos = self._pase([_gesto("a1"), _gesto("a3")])
        arranques = self._arranques(eventos)
        self.assertEqual([quien for quien, _t in arranques], ["a1", "a3"],
                         "algun actor se queda sin gesto hasta otro pase")
        # a1 se ve en T0; su arranque dura 0,2 s y a3 se ve al acabar, en T0 + 0,4.
        self.assertAlmostEqual(arranques[0][1], self.T0 + r.EMOTE_RESTART_DELAY_S, places=6)
        self.assertAlmostEqual(arranques[1][1], self.T0 + 0.4 + r.EMOTE_RESTART_DELAY_S, places=6)
        self.assertEqual([clase for clase, _q, _t in eventos],
                         ["lectura", "registro", "arranque", "lectura", "registro", "arranque", "free", "free"])
        self.assertEqual([st["job"] for st in drv.emotes], ["n_a1", "n_a3"])

    def test_wait_counts_against_the_op_budget(self):
        # La espera y el arranque entran en el presupuesto por operacion: el arranque se emite en
        # T0 + EMOTE_RESTART_DELAY_S y necesita MAINT_OP_GUARD_S hasta el limite del pase.
        justo = self.T0 + r.EMOTE_RESTART_DELAY_S + r.MAINT_OP_GUARD_S
        drv, reloj, eventos = self._pase([_gesto("a1")], deadline=justo + 0.001)
        arranques = self._arranques(eventos)
        self.assertEqual([quien for quien, _t in arranques], ["a1"], "cabia y no se pidio")
        self.assertAlmostEqual(arranques[0][1], self.T0 + r.EMOTE_RESTART_DELAY_S, places=6)
        # Con 1 ms menos ya no cabe: ni se espera ni se pide, y el estado queda para el pase siguiente.
        drv, reloj, eventos = self._pase([_gesto("a1")], deadline=justo - 0.001)
        self.assertEqual(self._arranques(eventos), [])
        self.assertEqual(reloj.esperas, [], "espero un arranque que no cabia")
        self.assertEqual((drv.emotes[0]["job"], drv.emotes[0]["pending_free"]), ("", "j_a1"))
        self.assertAlmostEqual(drv.emotes[0]["next_start"], self.T0 + r.EMOTE_RESTART_DELAY_S, places=6)

    def test_wait_that_does_not_fit_leaves_the_pass_going(self):
        # Control: al acabar el cierre de a1 quedan 0,65 s. La espera de a1 no cabe (0,10 + 0,60), la lectura de a3
        # si (0,60): el pase no espera, no se corta y sigue con a3, como antes.
        drv, reloj, eventos = self._pase([_gesto("a1"), _gesto("a3")], deadline=self.T0 + 0.10 + 0.65,
                                         en_marcha=("j_a3",))
        self.assertEqual(self._arranques(eventos), [])
        self.assertEqual(reloj.esperas, [])
        self.assertEqual([(clase, quien) for clase, quien, _t in eventos],
                         [("lectura", "j_a1"), ("registro", "a1"), ("lectura", "j_a3")])
        self.assertAlmostEqual(eventos[-1][2], self.T0 + 0.10, places=6)

    def test_unclean_terminal_does_not_wait(self):
        # Control: sin limpieza el reinicio espera EMOTE_UNCLEAN_WAIT_S; eso no se espera dentro del pase.
        drv, reloj, eventos = self._pase([_gesto("a1")], limpio=False)
        self.assertEqual(self._arranques(eventos), [])
        self.assertEqual(reloj.esperas, [])
        self.assertEqual([clase for clase, _q, _t in eventos], ["lectura", "registro", "free"])
        self.assertAlmostEqual(drv.emotes[0]["next_start"], self.T0 + 0.10 + r.EMOTE_UNCLEAN_WAIT_S, places=6)

    def test_pending_start_within_the_delay_is_waited_for(self):
        # El terminal se cerro en un pase anterior y al arranque le faltan 0,05 s: se esperan.
        drv, reloj, eventos = self._pase([_gesto("a1", job="", next_start=self.T0 + 0.05, pending_free="j_old")])
        arranques = self._arranques(eventos)
        self.assertEqual([quien for quien, _t in arranques], ["a1"])
        self.assertAlmostEqual(arranques[0][1], self.T0 + 0.05, places=6)
        self.assertEqual([clase for clase, _q, _t in eventos], ["arranque", "free"])

    def test_start_further_than_the_delay_is_not_waited_for(self):
        # Control: una espera mayor que EMOTE_RESTART_DELAY_S no es la del reinicio limpio; queda para otro pase.
        lejos = self.T0 + r.EMOTE_RESTART_DELAY_S + 0.05
        drv, reloj, eventos = self._pase([_gesto("a1", job="", next_start=lejos, pending_free="j_old")])
        self.assertEqual(eventos, [])
        self.assertEqual(reloj.esperas, [])
        self.assertEqual(drv.emotes[0]["pending_free"], "j_old")

    def test_start_further_than_the_delay_does_not_cut_the_pass(self):
        # Control: un arranque que aun queda lejos (reinicio sucio pendiente) no corta el pase; el otro actor se lee.
        lejos = self.T0 + r.EMOTE_UNCLEAN_WAIT_S
        drv, reloj, eventos = self._pase([_gesto("a1", job="", next_start=lejos), _gesto("a3")],
                                         en_marcha=("j_a3",))
        self.assertEqual(reloj.esperas, [])
        self.assertEqual([(clase, quien) for clase, quien, _t in eventos], [("lectura", "j_a3")])

    def test_window_that_takes_no_new_gesture_does_not_wait(self):
        # Control: sin gesto siguiente (allow_new False) no hay nada que esperar; el free sale en el mismo pase.
        drv, reloj, eventos = self._pase([_gesto("a1")], allow_new=False)
        self.assertEqual(reloj.esperas, [])
        self.assertEqual([clase for clase, _q, _t in eventos], ["lectura", "registro", "free"])
        self.assertEqual(drv.emotes[0]["job"], "")


# --- e2e con varias semillas -----------------------------------------------------------------------------------------


def _willy(semilla):
    """Las latencias de Willy sorteadas con ``semilla``, la misma en cada fase (como ``test_e2e_willy_empirical``)."""
    lat = json.loads(g.WILLY_LAT.read_text(encoding="utf-8"))

    def make_draw():
        rng = random.Random(semilla)
        return lambda: rng.choice(lat)

    return make_draw


class _EspiaCierres:
    """Anota cada terminal cerrado (``_close_terminal``): cuando acabo el cierre, desde cuando puede pedirse el gesto
    siguiente y el limite del pase en que ocurrio. No cambia nada del pase."""

    def __init__(self):
        self.cierres = []
        self._deadline = None
        orig_close = r._ActorDriver._close_terminal
        orig_maintain = r._ActorDriver.maintain
        espia = self

        def close(drv, st, out, now, allow_new, seen_at=None):
            cyc = orig_close(drv, st, out, now, allow_new, seen_at=seen_at)
            espia.cierres.append({
                "bridge": r.f03_common.issue_one.__self__, "actor": st["actor_id"], "fin": r.time.monotonic(),
                "next_start": st["next_start"], "deadline": espia._deadline,
                # Terminal limpio con siguiente: el free queda retenido hasta el arranque (regla 12).
                "limpio": bool(allow_new and st.get("pending_free")),
            })
            return cyc

        def maintain(drv, allow_new, deadline=None, archive_deadline=None):
            espia._deadline = deadline
            return orig_maintain(drv, allow_new, deadline=deadline, archive_deadline=archive_deadline)

        self.close, self.maintain = close, maintain


def _reinicios(bridge, cierres):
    """De cada cierre limpio de una fase: lo que tardo el arranque siguiente de ese actor desde que podia pedirse
    (``inf`` si no vuelve a arrancar) y si el pase que lo cerro tenia que haberlo pedido.

    Tenia que pedirlo si al acabar el cierre faltaba algo, como mucho EMOTE_RESTART_DELAY_S, para poder arrancar y
    el arranque, emitido en ese instante, cabia en el presupuesto por operacion del pase."""
    filas = []
    for c in cierres:
        if not c["limpio"]:
            continue
        siguientes = [s["issued"] for s in bridge.starts
                      if s["actor"] == c["actor"] and s["issued"] >= c["fin"] - EPS_S]
        retraso = (min(siguientes) - c["next_start"]) if siguientes else float("inf")
        falta = c["next_start"] - c["fin"]
        holgura = float("inf") if c["deadline"] is None else c["deadline"] - c["next_start"] - r.MAINT_OP_GUARD_S
        filas.append({"retraso": retraso, "falta": falta, "holgura": holgura,
                      "cabia": EPS_S < falta <= r.EMOTE_RESTART_DELAY_S and holgura >= EPS_S})
    return filas


def _barrido(paginas, semilla):
    """Un barrido e2e de la politica nueva (las 10 fases) con el espia de cierres. Los puentes no se guardan."""
    espia = _EspiaCierres()
    cls = g.FakeBridge if paginas == 1 else t41._CincoPaginasBridge
    with mock.patch.object(g, "FakeBridge", cls), \
            mock.patch.object(r._ActorDriver, "_close_terminal", espia.close):
        sweep = g._collect_sweep(_willy(semilla), maintain=espia.maintain)
    fases = []
    for p in sweep["phases"]:
        bridge = p["bridge"]
        fases.append({
            "offset": p["offset"], "a": p["a"], "rule12": p["rule12"], "fatal": bool(p["result"].get("fatal")),
            "paginas_foto": len([op for op in bridge.ops if op["verb"] == "perf_snap"]),
            "reinicios": _reinicios(bridge, [c for c in espia.cierres if c["bridge"] is bridge]),
        })
    return {"semilla": semilla, "fases": fases}


_MEMO = {}


def _barridos(paginas):
    """Los barridos de las 21 semillas con fotos de ``paginas`` paginas, una sola vez para todo el modulo."""
    if paginas not in _MEMO:
        g._SIN_CADENA.start()
        try:
            _MEMO[paginas] = [_barrido(paginas, semilla) for semilla in SEMILLAS]
        finally:
            g._SIN_CADENA.stop()
    return _MEMO[paginas]


class ArranqueAplazadoBarridoTests(unittest.TestCase):
    """Las 21 semillas, con fotos de 1 y de 5 paginas: nada de lo que se aserta aqui depende de la semilla."""

    def _fases(self, paginas):
        for barrido in _barridos(paginas):
            for fase in barrido["fases"]:
                yield barrido["semilla"], fase

    def test_no_restart_that_fitted_is_left_for_another_pass(self):
        for paginas in PAGINAS:
            cabian = [(semilla, fase["offset"], fila) for semilla, fase in self._fases(paginas)
                      for fila in fase["reinicios"] if fila["cabia"]]
            tarde = sorted(((fila["retraso"], semilla, offset) for semilla, offset, fila in cabian
                            if fila["retraso"] > EPS_S), reverse=True)
            with self.subTest(paginas=paginas):
                # El escenario se da: hay cierres rapidos con presupuesto en todas las semillas.
                self.assertGreaterEqual(len(cabian), 20 * len(SEMILLAS),
                                        f"pocos cierres rapidos con presupuesto: {len(cabian)}")
                nunca = sum(1 for x in tarde if x[0] == float("inf"))
                peores = [(round(x[0] * 1000), x[1], x[2]) for x in tarde if x[0] != float("inf")][:4]
                self.assertEqual(
                    len(tarde), 0,
                    f"{len(tarde)} de {len(cabian)} arranques que cabian en el pase de su cierre salieron despues "
                    f"(mas de 0,5 s tarde: {sum(1 for x in tarde if x[0] > 0.5)}, de ellos {nunca} sin arranque "
                    f"hasta el fin de la ventana; peores, en ms, semilla y fase: {peores})")

    def test_no_restart_is_issued_before_the_minimum_delay(self):
        # Control: el reinicio limpio no sale antes de EMOTE_RESTART_DELAY_S desde que se vio el terminal.
        for paginas in PAGINAS:
            filas = [fila for _semilla, fase in self._fases(paginas) for fila in fase["reinicios"]]
            antes = [round(fila["retraso"] * 1000, 3) for fila in filas if fila["retraso"] < -EPS_S]
            with self.subTest(paginas=paginas):
                self.assertGreaterEqual(len(filas), 200 * len(SEMILLAS), f"pocos cierres limpios: {len(filas)}")
                self.assertEqual(antes, [], "arranques emitidos antes del retraso minimo (ms)")

    def test_sweep_invariants_hold_for_every_seed(self):
        for paginas in PAGINAS:
            for semilla, fase in self._fases(paginas):
                etiqueta = f"{paginas} pag, semilla {semilla}, fase {fase['offset']}"
                a = fase["a"]
                self.assertFalse(fase["fatal"], f"{etiqueta}: ventana fatal")
                self.assertEqual(fase["paginas_foto"], paginas * r.CP_COUNT, f"{etiqueta}: paginas de foto")
                for nombre, check in (("solapes", g._check_overlap), ("cadencia", g._check_cadence),
                                      ("liberaciones", g._check_release)):
                    ok, detalle = check(a)
                    self.assertTrue(ok, f"{etiqueta} {nombre}: {detalle}")
                self.assertEqual(fase["rule12"], [], f"{etiqueta} regla 12: {fase['rule12'][:3]}")
                self.assertIsNotNone(a["max_poll_gap"], f"{etiqueta}: sin sondeos de ventana")
                self.assertLessEqual(
                    a["max_poll_gap"], g.PRF03_POLL_MAX_GAP_S,
                    f"{etiqueta}: hueco entre sondeos de ventana {a['max_poll_gap'] * 1000:.0f} ms (PRF-03)")


# --- El criterio (iii) con las muestras de las 21 semillas juntas ----------------------------------------------------


def _barridos_viejos(paginas):
    """Control: la politica vieja (8c82bc3, guarda fija de pase de 1,3 s) con las mismas semillas, una sola vez."""
    clave = ("vieja", paginas)
    if clave not in _MEMO:
        cls = g.FakeBridge if paginas == 1 else t41._CincoPaginasBridge
        g._SIN_CADENA.start()
        try:
            barridos = []
            for semilla in SEMILLAS:
                with mock.patch.object(g, "FakeBridge", cls):
                    sweep = g._collect_sweep(_willy(semilla), guard=1.3, maintain=g._legacy_maintain)
                barridos.append({"semilla": semilla,
                                 "fases": [{"offset": p["offset"], "a": p["a"]} for p in sweep["phases"]]})
            _MEMO[clave] = barridos
        finally:
            g._SIN_CADENA.stop()
    return _MEMO[clave]


def _criterio(barridos):
    """Los numeros del criterio (iii) con las fases de todos los barridos juntas (``_criterion_iii``)."""
    return g._criterion_iii([fase for barrido in barridos for fase in barrido["fases"]])


class CriterioVariasSemillasTests(unittest.TestCase):
    """El criterio (iii) del barrido con latencias de Willy, con las muestras de las 21 semillas juntas y las cotas de
    siempre: 1,27 s por fase y 1,03 s el pool (decision del Auditor del 5-dic-2026, NOTES_s_perf_guard.md, 7). Con
    una sola semilla una fase tiene pocas muestras completas en zona y su p90 es casi su peor muestra, asi que el
    tope por fase dependia de la semilla. Con estas 21, 7 de las 10 fases pasan de 100 muestras y la que menos tiene
    14. Se juzgan, como en ``_assert_sweep``, las fases con 4 o mas: con otros grupos de 21 semillas alguna fase se
    queda por debajo."""

    def test_new_policy_meets_both_caps_with_the_seeds_pooled(self):
        for paginas in PAGINAS:
            crit = _criterio(_barridos(paginas))
            etiqueta = f"{paginas} pag, {len(SEMILLAS)} semillas juntas"
            with self.subTest(paginas=paginas):
                g.E2EGuardTests._assert_iii(self, crit, etiqueta)
                # Las dos cotas muerden: 1 ms por debajo de la peor fase juzgada, o del pool, esos barridos ya no
                # pasan.
                peor = max(ph["diff"] for ph in crit["phases"].values() if ph["n_in"] >= 4)
                for cota, valor, aviso in (("PER_PHASE_LATENCY_CAP_S", peor, "diff por fase"),
                                           ("POOL_LATENCY_CAP_S", crit["pool"]["diff"], "(iii) pool")):
                    with mock.patch.object(g, cota, valor - 0.001), self.assertRaises(AssertionError) as rojo:
                        g.E2EGuardTests._assert_iii(self, crit, etiqueta)
                    self.assertIn(aviso, str(rojo.exception))

    def test_old_policy_breaks_the_pool_cap_with_the_seeds_pooled(self):
        # Control: con las mismas semillas juntas, la politica vieja supera la cota del pool con 1 y con 5 paginas.
        for paginas in PAGINAS:
            crit = _criterio(_barridos_viejos(paginas))
            with self.subTest(paginas=paginas):
                self.assertIsNotNone(crit["pool"]["diff"])
                self.assertGreater(
                    crit["pool"]["diff"], g.POOL_LATENCY_CAP_S,
                    f"{paginas} pag: la politica vieja (8c82bc3) deberia superar la cota del pool con las semillas "
                    f"juntas: {crit['pool']['diff'] * 1000:.0f} ms")


if __name__ == "__main__":
    unittest.main()
