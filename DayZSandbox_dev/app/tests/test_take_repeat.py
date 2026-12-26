"""B6: juez puro de repetibilidad y flujo de repetir toma con el mod falso."""
import copy
import threading
import time
import unittest

from app.backend.take_repeat import judge_repeat
from app.tests.fake_world import FakeWorld
from app.tests.test_f2_live import AK, HK, LiveBase, _load, wait_until


def _row(lid="act-01", cls="SurvivorM_Mirek", x=10.0, z=20.0, items=None,
         t_ms=0, mark_i=-1, mark_st="idle", y=0.0, yaw=0):
    return [lid, cls, round(x * 1000), round(y * 1000), round(z * 1000),
            round(yaw * 1000), list(items or []), mark_i, mark_st, t_ms]


def _read(rows):
    return {"actors": rows, "gestures": []}


def _exp(lid="act-01", cls="SurvivorM_Mirek", x=10.0, z=20.0, items=None):
    return [{"lid": lid, "cls": cls, "items": list(items or []),
             "mark": {"x": x, "z": z}}]


ITEMS = ["GorkaPants_Flat", "GorkaJacket_Flat"]


def _skew(cam=(18, 31), a1=(88, 95), a2=(40, 41), q4_fto=0):
    return {"cam_lo_ms": cam[0], "cam_hi_ms": cam[1],
            "actors": [{"actor_id": "a1", "kind": "move", "lo_ms": a1[0], "hi_ms": a1[1]},
                       {"actor_id": "a2", "kind": "gesture", "lo_ms": a2[0], "hi_ms": a2[1]}],
            "q4": [{"actor_id": "a1", "awake": 1, "fto": q4_fto, "halt": 1},
                   {"actor_id": "a2", "awake": 1, "fto": 0, "halt": 1}]}


class J1JuezPuro(unittest.TestCase):
    def test_pasa_con_lectura_valida_en_marca(self):
        r = judge_repeat(_exp(items=ITEMS), _read([_row(items=ITEMS)]))
        self.assertEqual(r["veredicto"], "PASA", r)
        self.assertEqual(r["motivos"], [])
        self.assertEqual(r["actores"]["act-01"]["veredicto"], "PASA")

    def test_conteo_falta_y_sobra(self):
        r = judge_repeat(_exp(items=ITEMS),
                         _read([_row("act-02", "SurvivorF_Linda", x=11, z=20,
                                     items=ITEMS)]))
        self.assertEqual(r["veredicto"], "FALLA", r)
        tipos = [m["tipo"] for m in r["motivos"]]
        self.assertIn("conteo", tipos)
        self.assertIn("conteo", r["actores"]["act-01"]["motivos"])
        # actor de mas con su clase
        r2 = judge_repeat(_exp(items=ITEMS),
                          _read([_row(items=ITEMS),
                                 _row("act-02", "SurvivorF_Linda", x=11, z=20, items=ITEMS)]))
        self.assertEqual(r2["veredicto"], "FALLA", r2)
        self.assertIn("conteo", r2["actores"]["act-02"]["motivos"])

    def test_personaje(self):
        r = judge_repeat(_exp(items=ITEMS),
                         _read([_row(cls="SurvivorF_Linda", items=ITEMS)]))
        self.assertEqual(r["veredicto"], "FALLA", r)
        self.assertIn("personaje", r["actores"]["act-01"]["motivos"])
        self.assertEqual([m["tipo"] for m in r["motivos"]], ["personaje"])

    def test_vestuario(self):
        r = judge_repeat(_exp(items=ITEMS), _read([_row(items=[ITEMS[0]])]))
        self.assertEqual(r["veredicto"], "FALLA", r)
        self.assertIn("vestuario", r["actores"]["act-01"]["motivos"])
        self.assertEqual([m["tipo"] for m in r["motivos"]], ["vestuario"])

    def test_marca_y_limite_exacto_de_1_5_m(self):
        # 1,499 m pasa
        r = judge_repeat(_exp(items=ITEMS), _read([_row(x=11.499, z=20, items=ITEMS)]))
        self.assertEqual(r["veredicto"], "PASA", r)
        # justo 1,5 m falla
        r2 = judge_repeat(_exp(items=ITEMS), _read([_row(x=11.5, z=20, items=ITEMS)]))
        self.assertEqual(r2["veredicto"], "FALLA", r2)
        self.assertIn("marca", r2["actores"]["act-01"]["motivos"])
        self.assertEqual([m["tipo"] for m in r2["motivos"]], ["marca"])

    def test_lectura_ausente_o_invalida_es_inconcluso_nunca_pasa(self):
        for obs in (None, {}, {"actors": "no"}, _read([["mal"]]),
                    {"actors": [_row(items=ITEMS)], "gestures": "x"}):
            r = judge_repeat(_exp(items=ITEMS), obs)
            self.assertEqual(r["veredicto"], "INCONCLUSO", (obs, r))
            self.assertNotEqual(r["veredicto"], "PASA")

    def test_compara_con_la_primera_observacion(self):
        first = _read([_row(items=ITEMS)])
        ok = judge_repeat(_exp(items=ITEMS), _read([_row(x=10.2, items=ITEMS)]), first)
        self.assertEqual(ok["veredicto"], "PASA", ok)
        malo = judge_repeat(_exp(items=ITEMS),
                            _read([_row(items=[ITEMS[0]])]), first)
        self.assertEqual(malo["veredicto"], "FALLA", malo)
        self.assertIn("vestuario", malo["actores"]["act-01"]["motivos"])
        lejos = judge_repeat(_exp(items=ITEMS),
                             _read([_row(x=11.6, items=ITEMS)]), first)
        self.assertEqual(lejos["veredicto"], "FALLA", lejos)

    def test_actor_muerto_es_inconcluso(self):
        dead = ["act-01", None, None, None, None, None, [], -1, "idle", 0]
        r = judge_repeat(_exp(items=ITEMS), _read([dead]))
        self.assertEqual(r["veredicto"], "INCONCLUSO", r)
        self.assertIn("muerto", r["actores"]["act-01"]["motivos"])
        self.assertEqual(r["actores"]["act-01"]["veredicto"], "INCONCLUSO")

    def test_actor_muerto_con_primera_lectura_no_es_falla_de_vestuario(self):
        # P2: un actor muerto deja INCONCLUSO; su vestuario vacio no es una FALLA de
        # vestuario al compararlo con la primera lectura.
        first = _read([_row(items=ITEMS)])
        dead = ["act-01", None, None, None, None, None, [], -1, "idle", 0]
        r = judge_repeat(_exp(items=ITEMS), _read([dead]), first)
        self.assertEqual(r["veredicto"], "INCONCLUSO", r)
        self.assertIn("muerto", r["actores"]["act-01"]["motivos"])
        self.assertFalse(any(m.get("tipo") == "vestuario" for m in r["motivos"]), r["motivos"])

    def test_primera_observacion_invalida_es_inconcluso(self):
        for first in ({}, {"actors": "roto"}, _read([["mal"]])):
            r = judge_repeat(_exp(items=ITEMS), _read([_row(items=ITEMS)]), first)
            self.assertEqual(r["veredicto"], "INCONCLUSO", (first, r))
            self.assertEqual(r["motivos"][0]["tipo"], "lectura", (first, r))

    def test_vestuario_distinto_de_la_primera_falla(self):
        first = _read([_row(items=ITEMS)])
        r = judge_repeat(_exp(items=[ITEMS[0]]),
                         _read([_row(items=[ITEMS[0]])]), first)
        self.assertEqual(r["veredicto"], "FALLA", r)
        self.assertIn("vestuario", r["actores"]["act-01"]["motivos"])
        self.assertTrue(any(m.get("tipo") == "vestuario"
                            and m.get("detalle") == "distinto_primera"
                            for m in r["motivos"]), r["motivos"])


class RepeatBase(LiveBase):
    DOC = "escena-basica-cine.json"
    ACTOR_ENGINE = "expansion"

    def setUp(self):
        self.env = self.make_env(bridge_kwargs={"enable_sweeper": True, "sweep_ms": 50})
        self.fake = self.start(self.env, world=FakeWorld(), actor_engine=self.ACTOR_ENGINE)
        self.assertTrue(wait_until(self.env.bridge.client_in_world, 10), "cliente fuera del mundo")
        doc = _load(self.DOC)
        doc["doc_id"] = self.env.snap()["doc_id"]
        self.env.set_doc(doc)
        self.apply_and_observe()

    def apply_and_observe(self):
        r = self.env.apply()
        self.assertTrue(r.get("ok"), r)
        self.env.wait_state(r["op_id"], "observado")

    def post(self, path, body=None, key=HK):
        return self.env.http("POST", path, {} if body is None else body, key=key)

    def prepare(self, cam_id="cam-02"):
        return self.post("/api/take/prepare",
                         {"doc_id": self.env.snap()["doc_id"], "cam_id": cam_id})

    def get_live(self):
        status, body = self.env.http("GET", "/api/take", key=HK)
        self.assertEqual(status, 200, body)
        return body

    def live_until(self, pred, desc, timeout=10.0):
        ok = wait_until(lambda: pred(self.get_live()), timeout)
        self.assertTrue(ok, "no se llego a %s: %s" % (desc, self.get_live()))
        return self.get_live()

    def wait_state(self, state, timeout=10.0):
        return self.live_until(
            lambda b: b.get("take") is not None and b["take"]["state"] == state,
            "estado " + state, timeout)["take"]

    def wait_record(self, take_id, verdict, timeout=10.0):
        def pred(b):
            for r in b["repetibilidad"]["tomas"]:
                if r["take_id"] == take_id:
                    return r["veredicto"] == verdict
            return False
        return self.live_until(pred, "veredicto %s de %s" % (verdict, take_id), timeout)

    def make_take(self):
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        tid = body["take_id"]
        t = self.wait_state("armada")
        self.assertEqual(t["take_id"], tid)
        return tid

    def roll_take(self, tid):
        status, body = self.post("/api/take/go", {"take_id": tid})
        self.assertEqual(status, 200, body)
        self.wait_state("rodando")

    def stop_take(self, tid):
        status, body = self.post("/api/take/stop", {"take_id": tid})
        self.assertEqual(status, 200, body)
        self.wait_state("parada")

    def wait_desfase(self, estado="medido", timeout=10.0):
        b = self.live_until(
            lambda live: live.get("take") is not None
            and (live["take"].get("desfase") or {}).get("estado") == estado,
            "desfase " + estado, timeout)
        return b["take"]

    def record_of(self, live, tid):
        for r in live["repetibilidad"]["tomas"]:
            if r["take_id"] == tid:
                return r
        return None

    def env_last_id(self):
        body = self.env.http("GET", "/api/env", key=HK)[1]
        last = body.get("last") if isinstance(body, dict) else None
        return last.get("op_id") if isinstance(last, dict) else None

    def repeat(self, expect="PASA"):
        status, body = self.post("/api/take/repeat", {"doc_id": self.env.snap()["doc_id"]})
        self.assertEqual(status, 200, body)
        b = self.live_until(
            lambda live: live.get("repeat", {}).get("estado") in ("listo", "falla"),
            "repeat terminado", timeout=15.0)
        self.assertEqual(b["repeat"].get("veredicto"), expect, b["repeat"])
        return b

    def patch_observe(self, mutate):
        orig = self.fake.world.actor_observe

        def wrapped(order):
            status, reason, read = orig(order)
            if status == "done":
                read = mutate(copy.deepcopy(read))
            return status, reason, read

        self.fake.world.actor_observe = wrapped
        self.addCleanup(setattr, self.fake.world, "actor_observe", orig)


class R1TresTomas(RepeatBase):
    def test_tres_tomas_rodadas_con_reset_y_desfase_dan_pasa_conjunto(self):
        ids = []
        for i in range(3):
            if i > 0:
                b = self.repeat("PASA")
                self.assertEqual(b["repetibilidad"]["tomas"][-1]["veredicto"], "PASA")
            tid = self.make_take()
            ids.append(tid)
            self.wait_record(tid, "PASA")
            self.roll_take(tid)
            self.stop_take(tid)
            self.wait_desfase("medido")
        b = self.live_until(
            lambda live: live["repetibilidad"]["conjunto"] == "PASA",
            "conjunto PASA")
        rep = b["repetibilidad"]
        self.assertEqual([r["take_id"] for r in rep["tomas"]], ids)
        self.assertTrue(all(r["veredicto"] == "PASA" for r in rep["tomas"]))
        self.assertEqual(rep["conjunto"], "PASA")


class R6SinRodar(RepeatBase):
    def test_tres_preparar_parar_sin_rodar_no_da_pasa(self):
        ids = []
        for i in range(3):
            if i > 0:
                self.repeat("PASA")
            tid = self.make_take()
            ids.append(tid)
            self.wait_record(tid, "PASA")
            self.stop_take(tid)
        b = self.live_until(
            lambda live: len(live["repetibilidad"]["tomas"]) == 3,
            "3 tomas")
        rep = b["repetibilidad"]
        self.assertEqual([r["take_id"] for r in rep["tomas"]], ids)
        self.assertTrue(all(r["veredicto"] == "PASA" for r in rep["tomas"]))
        self.assertEqual(rep["conjunto"], "INCONCLUSO", rep)


class R7SinResetEntreTomas(RepeatBase):
    def test_tres_tomas_rodadas_sin_reset_no_dan_pasa(self):
        for _ in range(3):
            tid = self.make_take()
            self.wait_record(tid, "PASA")
            self.roll_take(tid)
            self.stop_take(tid)
            self.wait_desfase("medido")
        b = self.live_until(
            lambda live: len(live["repetibilidad"]["tomas"]) == 3,
            "3 tomas")
        rep = b["repetibilidad"]
        self.assertTrue(all(r["veredicto"] == "PASA" for r in rep["tomas"]))
        self.assertEqual(rep["conjunto"], "INCONCLUSO", rep)


class R7bSinDesfaseMedido(RepeatBase):
    def test_tres_tomas_sin_desfase_medido_no_dan_pasa(self):
        self.fake.take.skew_malformed = True
        for i in range(3):
            if i > 0:
                self.repeat("PASA")
            tid = self.make_take()
            self.wait_record(tid, "PASA")
            self.roll_take(tid)
            self.stop_take(tid)
            self.wait_desfase("sin_medir")
        b = self.live_until(
            lambda live: len(live["repetibilidad"]["tomas"]) == 3,
            "3 tomas")
        rep = b["repetibilidad"]
        self.assertEqual(rep["conjunto"], "INCONCLUSO", rep)


class R8PrepareDuranteRepeat(RepeatBase):
    def test_prepare_durante_observe_es_409_y_falla_no_deja_toma(self):
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        self.stop_take(tid)
        before = len(self.get_live()["repetibilidad"]["tomas"])
        orig = self.fake.world.actor_observe
        entered = threading.Event()
        release = threading.Event()

        def wrapped(order):
            entered.set()
            release.wait(10)
            status, reason, read = orig(order)
            if status == "done":
                read = copy.deepcopy(read)
                for row in read.get("actors") or []:
                    if row[0] == "act-01" and row[6]:
                        row[6] = row[6][:-1]
            return status, reason, read

        self.fake.world.actor_observe = wrapped
        self.addCleanup(setattr, self.fake.world, "actor_observe", orig)
        status, body = self.post("/api/take/repeat", {"doc_id": self.env.snap()["doc_id"]})
        try:
            self.assertEqual(status, 200, body)
            self.assertTrue(entered.wait(10), "el repeat no llego a actor.observe")
            repeat = self.get_live()["repeat"]
            self.assertEqual(repeat.get("estado"), "en_curso", repeat)
            self.assertEqual(repeat.get("fase"), "observe", repeat)
            status, res = self.prepare()
            self.assertEqual(status, 409, res)
            self.assertEqual(res.get("code"), "take_busy", res)
            self.assertNotIn("take_id", res)
            self.assertEqual(len(self.get_live()["repetibilidad"]["tomas"]), before)
        finally:
            release.set()
        b = self.live_until(
            lambda live: live.get("repeat", {}).get("estado") == "falla",
            "repeat falla", timeout=15.0)
        self.assertEqual(b["repeat"].get("veredicto"), "FALLA", b["repeat"])
        live = self.get_live()
        self.assertEqual(live["take"]["take_id"], tid, live["take"])
        self.assertEqual(live["take"]["state"], "parada", live["take"])
        self.assertEqual(len(live["repetibilidad"]["tomas"]), before)


class R9LecturaFrescaAlPreparar(RepeatBase):
    def test_prepare_no_reutiliza_foto_del_juez_del_repeat(self):
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        self.stop_take(tid)
        self.repeat("PASA")
        self.fake.world.actors.wardrobe_drop("act-01", "GorkaPants_Flat")
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        tid2 = body["take_id"]
        b = self.live_until(
            lambda live: self.record_of(live, tid2) is not None
            and self.record_of(live, tid2)["veredicto"] != "INCONCLUSO",
            "veredicto de la toma nueva", timeout=10.0)
        rec = self.record_of(b, tid2)
        self.assertEqual(rec["veredicto"], "FALLA", rec)
        self.assertTrue(any(m.get("tipo") == "vestuario" for m in rec["motivos"]),
                        rec["motivos"])


class R10PrimeraLecturaMala(RepeatBase):
    def test_primera_lectura_falla_no_es_referencia_permanente(self):
        self.fake.world.actors.wardrobe_drop("act-01", "GorkaPants_Flat")
        tid = self.make_take()
        self.wait_record(tid, "FALLA")
        self.stop_take(tid)
        self.fake.world.actors.wardrobe_add("act-01", "GorkaPants_Flat")
        self.repeat("PASA")
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        tid2 = body["take_id"]
        b = self.wait_record(tid2, "PASA")
        rec = self.record_of(b, tid2)
        self.assertEqual(rec["veredicto"], "PASA", rec)
        self.assertFalse(any(m.get("detalle") == "distinto_primera" for m in rec["motivos"]),
                         rec["motivos"])


class R11SinActoresSinMotor(RepeatBase):
    DOC = "escena-sin-actores.json"
    ACTOR_ENGINE = "none"

    def test_repeat_sin_actores_vuelve_a_poner_la_escena_y_queda_listo(self):
        tid = self.make_take()
        self.stop_take(tid)
        status, body = self.post("/api/take/repeat", {"doc_id": self.env.snap()["doc_id"]})
        self.assertEqual(status, 200, body)
        b = self.live_until(
            lambda live: live.get("repeat", {}).get("estado") in ("listo", "falla"),
            "repeat terminado", timeout=15.0)
        # Sin Expansion y sin actores no hay nada que leer: la web puede preparar la siguiente
        # toma, pero nadie certifica que sea igual.
        self.assertEqual(b["repeat"]["estado"], "listo", b["repeat"])
        self.assertEqual(b["repeat"]["veredicto"], "INCONCLUSO", b["repeat"])
        self.assertEqual(b["repeat"]["motivos"], [{"tipo": "lectura", "detalle": "sin_motor"}])
        snap = self.env.snap()
        self.assertEqual([b["repeat"][k] for k in ("doc_id", "rev", "hash")],
                         [snap[k] for k in ("doc_id", "rev", "hash")])  # con ese sello prepara la web
        status, res = self.prepare()
        self.assertEqual(status, 200, res)
        self.assertTrue(res.get("ok"), res)
        t = self.wait_state("armada")
        self.assertEqual(t["take_id"], res["take_id"])


class R12ConActoresSinMotor(RepeatBase):
    def test_repeat_con_actores_sin_motor_falla_expansion_unavailable(self):
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        self.stop_take(tid)
        with self.env.bridge.cond:
            self.env.bridge.peers["server"]["actor_engine"] = "none"
        status, body = self.post("/api/take/repeat", {"doc_id": self.env.snap()["doc_id"]})
        self.assertEqual(status, 200, body)
        b = self.live_until(
            lambda live: live.get("repeat", {}).get("estado") == "falla",
            "repeat terminado", timeout=15.0)
        self.assertEqual(b["repeat"].get("motivo"), "expansion_unavailable", b["repeat"])


class R2VestuarioCambiado(RepeatBase):
    def test_vestuario_cambiado_en_la_segunda_prepare_rechaza(self):
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        self.stop_take(tid)

        def drop(read):
            for row in read["actors"]:
                if row[0] == "act-01" and row[6]:
                    row[6] = row[6][:-1]
            return read

        self.patch_observe(drop)
        b = self.repeat("FALLA")
        motivos = b["repeat"]["motivos"]
        self.assertTrue(any(m.get("tipo") == "vestuario" for m in motivos), motivos)
        status, res = self.prepare()
        self.assertEqual(status, 409, res)
        self.assertFalse(res.get("ok"), res)
        self.assertEqual(res.get("veredicto"), "FALLA", res)
        self.assertIn("wardrobe", res.get("bad", []), res)
        self.assertTrue(any(m.get("tipo") == "vestuario" for m in res.get("motivos", [])), res)


class R3ActorDeMas(RepeatBase):
    def test_actor_de_mas_prepare_rechaza(self):
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        self.stop_take(tid)

        def add(read):
            extra = _row("act-03", "SurvivorF_Linda", x=11.0, z=20.0, items=ITEMS, t_ms=1)
            read["actors"].append(extra)
            return read

        self.patch_observe(add)
        b = self.repeat("FALLA")
        self.assertTrue(any(m.get("tipo") == "conteo" for m in b["repeat"]["motivos"]),
                        b["repeat"]["motivos"])
        status, res = self.prepare()
        self.assertEqual(status, 409, res)
        self.assertEqual(res.get("veredicto"), "FALLA", res)
        self.assertTrue(any(m.get("tipo") == "conteo" for m in res.get("motivos", [])), res)


class R4LecturaVieja(RepeatBase):
    def apply_env(self):
        status, body = self.post("/api/env/apply", {"doc_id": self.env.snap()["doc_id"]})
        self.assertEqual(status, 200, body)
        ok = wait_until(lambda: self.env_last_id() == body["op_id"], 10)
        self.assertTrue(ok, self.env.http("GET", "/api/env", key=HK)[1])

    def test_lecturas_anteriores_a_la_ultima_toma_quedan_pendientes(self):
        self.apply_env()
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        b = self.live_until(
            lambda live: live["checks"]["wardrobe"] == "ok" and live["checks"]["env"] == "ok",
            "checks ok")
        self.assertEqual(b["take"]["checks"].keys(),
                         {"scene", "marks", "director", "cam"})
        self.stop_take(tid)
        b = self.get_live()
        self.assertEqual(b["checks"]["wardrobe"], "pending", b["checks"])
        self.assertEqual(b["checks"]["env"], "pending", b["checks"])

    def test_repetir_con_lectura_invalida_es_inconcluso_y_rechaza(self):
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        self.stop_take(tid)

        def bad(read):
            read["actors"] = "roto"
            return read

        self.patch_observe(bad)
        status, body = self.post("/api/take/repeat", {"doc_id": self.env.snap()["doc_id"]})
        self.assertEqual(status, 200, body)
        b = self.live_until(
            lambda live: live.get("repeat", {}).get("estado") in ("listo", "falla"),
            "repeat terminado", timeout=15.0)
        self.assertEqual(b["repeat"]["veredicto"], "INCONCLUSO", b["repeat"])
        status, res = self.prepare()
        self.assertEqual(status, 409, res)
        self.assertEqual(res.get("veredicto"), "INCONCLUSO", res)


class R5ChecksWardrobeEnv(RepeatBase):
    def test_checks_wardrobe_y_env_ok_bad_y_pendiente(self):
        status, body = self.post("/api/env/apply", {"doc_id": self.env.snap()["doc_id"]})
        self.assertEqual(status, 200, body)
        self.assertTrue(wait_until(lambda: self.env_last_id() == body["op_id"], 10))
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        b = self.live_until(
            lambda live: live["checks"]["wardrobe"] == "ok" and live["checks"]["env"] == "ok",
            "checks ok")
        self.assertEqual(b["checks"]["wardrobe"], "ok")
        self.assertEqual(b["checks"]["env"], "ok")
        # ambiente leido distinto del documento -> bad con motivo
        self.fake.env.drift = {"rain_m": 50}
        status, body = self.post("/api/env/read")
        self.assertEqual(status, 200, body)
        self.assertTrue(wait_until(lambda: self.env_last_id() == body["op_id"], 10))
        b = self.live_until(lambda live: live["checks"]["env"] == "bad", "env bad")
        self.assertIn("lluvia", b["checks_motivos"]["env"], b["checks_motivos"])


class R13CamarasEnLaClave(RepeatBase):
    """P1: el veredicto conjunto no mezcla tomas de camaras distintas."""

    def setUp(self):
        self.env = self.make_env(bridge_kwargs={"enable_sweeper": True, "sweep_ms": 50})
        self.fake = self.start(self.env, world=FakeWorld(), actor_engine=self.ACTOR_ENGINE)
        self.assertTrue(wait_until(self.env.bridge.client_in_world, 10), "cliente fuera del mundo")
        doc = _load(self.DOC)
        doc["doc_id"] = self.env.snap()["doc_id"]
        extra = copy.deepcopy(doc["cameras"][1])
        extra["id"] = "cam-extra"
        extra["name"] = "Otro recorrido"
        doc["cameras"].append(extra)
        self.env.set_doc(doc)
        self.apply_and_observe()

    def take_and_roll(self, cam_id):
        status, body = self.prepare(cam_id)
        self.assertEqual(status, 200, body)
        tid = body["take_id"]
        t = self.wait_state("armada")
        self.assertEqual(t["take_id"], tid)
        self.wait_record(tid, "PASA")
        self.roll_take(tid)
        self.stop_take(tid)
        self.wait_desfase("medido")
        return tid

    def test_tomas_de_camaras_distintas_no_dan_pasa_conjunto(self):
        t1 = self.take_and_roll("cam-02")
        self.repeat("PASA")
        t2 = self.take_and_roll("cam-extra")
        self.repeat("PASA")
        t3 = self.take_and_roll("cam-02")
        rep = self.get_live()["repetibilidad"]
        self.assertEqual(rep.get("cam_id"), "cam-02", rep)
        self.assertEqual([r["take_id"] for r in rep["tomas"]], [t1, t3], rep)
        self.assertEqual(rep["conjunto"], "INCONCLUSO", rep)
        # Tres tomas de la misma camara con resets si dan PASA (la de cam-extra no cuenta).
        self.repeat("PASA")
        t4 = self.take_and_roll("cam-02")
        b = self.live_until(
            lambda live: live["repetibilidad"]["conjunto"] == "PASA", "conjunto PASA cam-02")
        self.assertEqual([r["take_id"] for r in b["repetibilidad"]["tomas"]], [t1, t3, t4])
        self.assertNotIn(t2, [r["take_id"] for r in b["repetibilidad"]["tomas"]])


class R14RevisionVigente(RepeatBase):
    """P2: editar el documento deja de mostrar el PASA de la revision anterior."""

    def test_editar_el_documento_resetea_la_repetibilidad_mostrada(self):
        for i in range(3):
            if i > 0:
                self.repeat("PASA")
            tid = self.make_take()
            self.wait_record(tid, "PASA")
            self.roll_take(tid)
            self.stop_take(tid)
            self.wait_desfase("medido")
        b = self.live_until(
            lambda live: live["repetibilidad"]["conjunto"] == "PASA", "conjunto PASA")
        self.assertEqual(len(b["repetibilidad"]["tomas"]), 3)
        doc = copy.deepcopy(self.env.snap()["doc"])
        doc["cameras"][1]["name"] = "Otro nombre"
        self.env.set_doc(doc)
        snap = self.env.snap()
        rep = self.get_live()["repetibilidad"]
        self.assertEqual((rep["doc_id"], rep["rev"], rep["hash"]),
                         (snap["doc_id"], snap["rev"], snap["hash"]), rep)
        self.assertEqual(rep["tomas"], [], rep)
        self.assertEqual(rep["conjunto"], "INCONCLUSO", rep)


class R15MarcaNoEsVestuario(RepeatBase):
    """P2: un fallo exclusivo de marca se refleja en marcas, no en vestuario."""

    def test_falla_solo_de_marca_marca_bad_y_wardrobe_ok(self):
        def move(read):
            for row in read["actors"]:
                if row[0] == "act-01":
                    row[2] = int(row[2]) + 5000  # 5 m fuera de su marca
            return read

        self.patch_observe(move)
        tid = self.make_take()
        b = self.wait_record(tid, "FALLA")
        rec = self.record_of(b, tid)
        self.assertEqual(sorted({m.get("tipo") for m in rec["motivos"]}), ["marca"],
                         rec["motivos"])
        live = self.get_live()
        self.assertEqual(live["checks"]["wardrobe"], "ok", live["checks"])
        self.assertEqual(live["checks"]["marks"], "bad", live["checks"])
        self.assertEqual(live["checks_motivos"]["wardrobe"], [], live["checks_motivos"])
        self.assertTrue(any(m.get("tipo") == "marca"
                            for m in live["checks_motivos"]["marks"]), live["checks_motivos"])


class R16LecturaTardiaTrasParar(unittest.TestCase):
    """P1: una lectura de actores que llega con la toma ya rodada no certifica su preparacion."""

    def make_live(self, state="parada", rolled=True, read_id="op-2", mono=12.0,
                  rolled_mono=None):
        from types import SimpleNamespace
        from app.backend.take_live import TakeLive

        sl = SimpleNamespace(_actor_observation=_read([_row(items=ITEMS)]),
                             _actor_observation_mono=mono,
                             _actor_observation_read_id=read_id)
        bridge = SimpleNamespace(backend=SimpleNamespace(scene_live=sl),
                                 session="s", orders={("s", "op-2"): {"bstate": "ejecutando"}})
        tl = TakeLive(bridge)
        tl._stale_before = 10.0
        tl._take = {"take_id": "tk-1", "state": state, "rolled": rolled,
                    "rolled_mono": rolled_mono}
        rec = {"take_id": "tk-1", "doc_id": "d-1", "rev": 2, "hash": "h",
               "veredicto": "INCONCLUSO",
               "motivos": [{"tipo": "lectura", "detalle": "sin_lectura"}],
               "actores": {}, "obs_mono": None}
        tl._history.append(rec)
        tl._judge_wait = {"take_id": "tk-1", "rec": rec, "expected": _exp(items=ITEMS),
                          "doc_id": "d-1", "rev": 2, "hash": "h", "phase": "observe",
                          "not_before": 5.0, "read_id": "op-2"}
        return tl, rec, sl

    def test_lectura_tardia_con_la_toma_parada_no_da_pasa(self):
        tl, rec, _sl = self.make_live()
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)

    def test_lectura_tardia_con_la_toma_rodando_no_da_pasa(self):
        tl, rec, _sl = self.make_live(state="rodando", rolled=True)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)

    def test_lectura_de_antes_de_la_invalidacion_no_da_pasa(self):
        tl, rec, _sl = self.make_live(state="armada", rolled=False, mono=9.0)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)

    def test_lectura_de_otro_read_id_no_da_pasa(self):
        tl, rec, _sl = self.make_live(state="armada", rolled=False, read_id="op-viejo")
        tl._advance_judge_wait_locked()
        # Sigue esperando: la lectura no es de esta peticion.
        self.assertIsNotNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)

    def test_lectura_fresca_con_la_toma_armada_si_juzga(self):
        tl, rec, _sl = self.make_live(state="armada", rolled=False)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "PASA", rec)

    def test_lectura_antes_de_rodar_con_barrido_posterior_si_juzga(self):
        # P2: la lectura llego antes de rodar; el barrido corre tras el acuse de Go.
        tl, rec, _sl = self.make_live(state="rodando", rolled=True, mono=11.0,
                                      rolled_mono=12.0)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "PASA", rec)

    def test_lectura_despues_de_rodar_no_certifica(self):
        tl, rec, _sl = self.make_live(state="rodando", rolled=True, mono=13.0,
                                      rolled_mono=12.0)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)


class R17LecturaDeOtraPeticion(unittest.TestCase):
    """P1: la frescura de la observacion se ata al read_id pedido."""

    def test_observacion_de_otro_read_id_no_cuenta(self):
        from types import SimpleNamespace
        from app.backend.take_live import TakeLive

        sl = SimpleNamespace(_actor_observation={"actors": [], "gestures": []},
                             _actor_observation_mono=10.0,
                             _actor_observation_read_id="op-1")
        tl = TakeLive(SimpleNamespace(backend=SimpleNamespace(scene_live=sl)))
        self.assertEqual(tl._fresh_observation_locked(5.0, "op-2"), (None, None))
        obs, mono = tl._fresh_observation_locked(5.0, "op-1")
        self.assertIsNotNone(obs)
        self.assertEqual(mono, 10.0)
        self.assertEqual(tl._fresh_observation_locked(11.0, "op-1"), (None, None))


class R18LecturasRealesAntesYDespuesDeRodar(RepeatBase):
    """P2/P1-3: lecturas reales de actor.observe en el flujo de la toma, con barrido manual."""

    def setUp(self):
        self.env = self.make_env(bridge_kwargs={"enable_sweeper": False})
        self.fake = self.start(self.env, world=FakeWorld(), actor_engine=self.ACTOR_ENGINE)
        self.assertTrue(wait_until(self.env.bridge.client_in_world, 10), "cliente fuera del mundo")
        doc = _load(self.DOC)
        doc["doc_id"] = self.env.snap()["doc_id"]
        self.env.set_doc(doc)
        self.apply_and_observe()

    def observation_read_id(self):
        return getattr(self.env.backend.scene_live, "_actor_observation_read_id", None)

    def test_lectura_valida_antes_de_rodar_no_se_pierde_si_el_barrido_corre_tras_go(self):
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        tid = body["take_id"]
        self.wait_state("armada")
        self.assertIsNotNone(self.env.backend.take_live._judge_wait)
        self.env.bridge.sweep()  # arranca actor.observe
        self.assertTrue(wait_until(lambda: self.observation_read_id() is not None, 10),
                        "no llego la lectura de actor.observe")
        rec = self.record_of(self.get_live(), tid)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)
        status, body = self.post("/api/take/go", {"take_id": tid})
        self.assertEqual(status, 200, body)
        t = self.wait_state("rodando")
        self.assertIsNotNone(t)
        self.assertIsNotNone(self.env.backend.take_live._take.get("rolled_mono"))
        self.env.bridge.sweep()  # el barrido corre despues del acuse de Go
        rec = self.wait_record(tid, "PASA")
        self.assertEqual(self.record_of(rec, tid)["veredicto"], "PASA")
        self.assertIsNone(self.env.backend.take_live._judge_wait)

    def test_lectura_tardia_real_tras_parar_no_certifica(self):
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        tid = body["take_id"]
        self.wait_state("armada")
        # La tecla del juego para la toma. La lectura take.read va delante de actor.observe:
        # el acuse de parada llega primero y la lectura de actores, valida, llega despues.
        self.assertTrue(self.fake.take.press_stop_key())
        ok, read_order = self.env.bridge.enqueue_order(
            "take.read", {"f2": 1}, internal=True, role="server")
        self.assertTrue(ok)
        op_id = read_order["op_id"]
        self.env.bridge.sweep()  # arranca actor.observe, detras del take.read
        obs_orders = [o for o in self.env.bridge.orders.values()
                      if o.get("verb") == "actor.observe"]
        self.assertTrue(obs_orders, "no se encolo actor.observe")
        obs_op = obs_orders[-1]["op_id"]
        self.wait_state("parada")
        stop_stale = self.env.backend.take_live._stale_before
        self.assertTrue(wait_until(lambda: self.observation_read_id() == obs_op, 10),
                        "la lectura tardia no llego a scene_live")
        self.env.bridge.sweep()
        live = self.get_live()
        rec = self.record_of(live, tid)
        self.assertIsNotNone(rec, live)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)
        self.assertNotIn("obs_mono", rec)
        self.assertTrue(any(m.get("tipo") == "lectura" and m.get("detalle") == "sin_lectura"
                            for m in rec["motivos"]), rec["motivos"])
        self.assertEqual(live["checks"]["wardrobe"], "pending", live["checks"])
        sl = self.env.backend.scene_live
        self.assertNotEqual(obs_op, op_id)
        self.assertGreaterEqual(sl._actor_observation_mono, stop_stale,
                                (sl._actor_observation_mono, stop_stale,
                                 self.env.backend.take_live._stale_before))


class R19RevisionYResultadoAlPreparar(RepeatBase):
    """P1: el servidor valida la revision y el resultado del repeat al preparar."""

    def stamp(self):
        snap = self.env.snap()
        return {"doc_id": snap["doc_id"], "rev": snap["rev"], "hash": snap["hash"]}

    def post_prepare(self, stamp, cam_id="cam-02", extra=None):
        body = dict(stamp, cam_id=cam_id)
        body.update(extra or {})
        return self.post("/api/take/prepare", body)

    def repeat_with(self, stamp):
        status, body = self.post("/api/take/repeat", stamp)
        self.assertEqual(status, 200, body)
        return self.live_until(
            lambda live: live.get("repeat", {}).get("estado") in ("listo", "falla"),
            "repeat terminado", timeout=15.0)

    def test_prepare_y_repeat_validan_revision_y_resultado(self):
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        self.stop_take(tid)
        old = self.stamp()
        b = self.repeat_with(old)
        rep = b["repeat"]
        self.assertEqual((rep["doc_id"], rep["rev"], rep["hash"]),
                         (old["doc_id"], old["rev"], old["hash"]), rep)
        # tipos del sello opcional
        status, res = self.post_prepare(old, extra={"rev": "x"})
        self.assertEqual((status, res.get("pointer")), (400, "/rev"), res)
        status, res = self.post_prepare(old, extra={"hash": ""})
        self.assertEqual((status, res.get("pointer")), (400, "/hash"), res)
        # sello que no es el del snapshot vigente
        status, res = self.post_prepare(dict(old, rev=old["rev"] - 1))
        self.assertEqual((status, res.get("code")), (409, "doc_changed"), res)
        status, res = self.post("/api/take/repeat", dict(old, hash="0" * 64))
        self.assertEqual((status, res.get("code")), (409, "doc_changed"), res)
        # el documento cambia despues del repeat listo y antes del prepare automatico
        doc = copy.deepcopy(self.env.snap()["doc"])
        doc["cameras"][1]["name"] = "Otro nombre"
        self.env.set_doc(doc)
        self.apply_and_observe()
        new = self.stamp()
        self.assertNotEqual(new["rev"], old["rev"])
        # navegador con la revision vieja: el servidor lo rechaza
        status, res = self.post_prepare(old)
        self.assertEqual((status, res.get("code")), (409, "doc_changed"), res)
        # navegador al dia: el resultado pendiente es de otra revision; se descarta y
        # el prepare manual con el sello vigente sigue (P2 de Sol r2).
        status, body = self.post_prepare(new)
        self.assertEqual(status, 200, body)
        t = self.wait_state("armada")
        self.assertEqual(t["take_id"], body["take_id"])
        self.stop_take(t["take_id"])
        # repetir y preparar sobre la revision nueva si vale
        b = self.repeat_with(new)
        rep = b["repeat"]
        self.assertEqual((rep["doc_id"], rep["rev"], rep["hash"]),
                         (new["doc_id"], new["rev"], new["hash"]), rep)
        self.assertEqual(rep.get("estado"), "listo", rep)
        status, body = self.post_prepare(new)
        self.assertEqual(status, 200, body)
        t = self.wait_state("armada")
        self.assertEqual(t["take_id"], body["take_id"])

    def test_documento_cambia_entre_el_listo_del_repeat_y_el_prepare(self):
        # TOCTOU: el 'listo' del repeat es de la revision vieja; el documento cambia
        # justo antes del POST de prepare y el servidor rechaza el sello viejo.
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        self.stop_take(tid)
        old = self.stamp()
        b = self.repeat_with(old)
        rep = b["repeat"]
        self.assertEqual(rep.get("estado"), "listo", rep)
        self.assertEqual((rep["doc_id"], rep["rev"], rep["hash"]),
                         (old["doc_id"], old["rev"], old["hash"]), rep)
        # El documento cambia entre el 'listo' y el prepare, sin reaplicar todavia.
        doc = copy.deepcopy(self.env.snap()["doc"])
        doc["cameras"][1]["name"] = "Plano cambiado a mitad"
        self.env.set_doc(doc)
        new = self.stamp()
        self.assertNotEqual(new["rev"], old["rev"])
        # El navegador que aun no vio el cambio manda el sello del 'listo': 409.
        status, res = self.post_prepare(old)
        self.assertEqual((status, res.get("code"), res.get("pointer")),
                         (409, "doc_changed", "/rev"), res)
        live = self.get_live()
        self.assertEqual((live["take"]["take_id"], live["take"]["state"]),
                         (tid, "parada"), live["take"])
        # Con el sello vigente tampoco se prepara: la revision nueva no se ha aplicado.
        status, res = self.post_prepare(new)
        self.assertEqual((status, res.get("code")), (409, "scene_not_observed"), res)
        self.apply_and_observe()
        status, body = self.post_prepare(new)
        self.assertEqual(status, 200, body)
        t = self.wait_state("armada")
        self.assertEqual(t["take_id"], body["take_id"])


class R20DesfaseSinMuestras(RepeatBase):
    """P1: un acuse valido con marcas -1 (o sin Q4) no cuenta como desfase medido."""

    def tres_tomas(self, skews):
        self.fake.take.skew_plan = list(skews)
        for i in range(3):
            if i > 0:
                self.repeat("PASA")
            tid = self.make_take()
            self.wait_record(tid, "PASA")
            self.roll_take(tid)
            self.stop_take(tid)
            self.wait_desfase("medido")
        return self.live_until(
            lambda live: len(live["repetibilidad"]["tomas"]) == 3,
            "3 tomas", timeout=10.0)

    def test_escena_quieta_sin_filas_de_desfase_da_pasa_y_con_movimiento_no(self):
        # El mod solo manda filas de actores que andan o hacen un gesto (issue 75).
        vacio = dict(_skew(), actors=[])
        b = self.tres_tomas([vacio, vacio, vacio])
        self.assertEqual(b["repetibilidad"]["conjunto"], "INCONCLUSO", b["repetibilidad"])
        self.repeat("PASA")
        doc = copy.deepcopy(self.env.snap()["doc"])
        for ent in doc["entities"]:
            if ent["kind"] == "actor":
                ent.update(behaviour="HOLD", marks=[], gestures=[])
        self.env.set_doc(doc)
        self.apply_and_observe()
        b = self.tres_tomas([vacio, vacio, vacio])
        self.assertEqual(b["repetibilidad"]["conjunto"], "PASA", b["repetibilidad"])

    def test_tres_tomas_con_camara_menos_uno_no_dan_pasa_conjunto(self):
        sin = _skew(cam=(-1, -1))
        b = self.tres_tomas([sin, sin, sin])
        self.assertEqual(b["take"]["variacion"]["actores"][0]["veredicto"], "inconcluso",
                         b["take"]["variacion"])
        self.assertEqual(b["repetibilidad"]["conjunto"], "INCONCLUSO", b["repetibilidad"])

    def test_tres_tomas_con_q4_sin_acreditar_no_dan_pasa_conjunto(self):
        b = self.tres_tomas([_skew(), _skew(), _skew(q4_fto=2)])
        self.assertEqual(b["take"]["variacion"]["actores"][0]["veredicto"], "inconcluso",
                         b["take"]["variacion"])
        self.assertEqual(b["repetibilidad"]["conjunto"], "INCONCLUSO", b["repetibilidad"])


class R21FotoDeTomaNoSePisa(RepeatBase):
    """P2: otra lectura manual de actores no borra la foto que espera el juez."""

    def setUp(self):
        self.env = self.make_env(bridge_kwargs={"enable_sweeper": False})
        self.fake = self.start(self.env, world=FakeWorld(), actor_engine=self.ACTOR_ENGINE)
        self.assertTrue(wait_until(self.env.bridge.client_in_world, 10), "cliente fuera del mundo")
        doc = _load(self.DOC)
        doc["doc_id"] = self.env.snap()["doc_id"]
        self.env.set_doc(doc)
        self.apply_and_observe()

    def observation_read_id(self):
        return getattr(self.env.backend.scene_live, "_actor_observation_read_id", None)

    def test_segunda_lectura_manual_no_pierde_la_foto_de_la_toma(self):
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        tid = body["take_id"]
        self.wait_state("armada")
        self.env.bridge.sweep()  # arranca el actor.observe de la toma
        first_op = self.env.backend.take_live._judge_wait["read_id"]
        self.assertTrue(wait_until(lambda: self.observation_read_id() == first_op, 10),
                        "la primera lectura no llego")
        # Antes del siguiente barrido, otra lectura manual pisa la "ultima" foto.
        status, res = self.post("/api/actors/observe", {"doc_id": self.env.snap()["doc_id"]})
        self.assertEqual(status, 200, res)
        second_op = res.get("read_id")
        self.assertNotEqual(second_op, first_op)
        self.assertTrue(wait_until(lambda: self.observation_read_id() == second_op, 10),
                        "la segunda lectura no llego")
        self.env.bridge.sweep()  # el juez consume la foto de la toma (la primera)
        rec = self.record_of(self.get_live(), tid)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["veredicto"], "PASA", rec)
        self.assertFalse(any(m.get("tipo") == "lectura" for m in rec["motivos"]), rec["motivos"])
        self.assertIsNone(self.env.backend.take_live._judge_wait)


class R22PendienteDeOtraRevisionNoBloquea(RepeatBase):
    """P2: un 'listo' de otra revision no bloquea el prepare manual con sello vigente."""

    def setUp(self):
        self.env = self.make_env(bridge_kwargs={"enable_sweeper": True, "sweep_ms": 50})
        self.fake = self.start(self.env, world=FakeWorld(), actor_engine=self.ACTOR_ENGINE)
        self.assertTrue(wait_until(self.env.bridge.client_in_world, 10), "cliente fuera del mundo")
        doc = _load(self.DOC)
        doc["doc_id"] = self.env.snap()["doc_id"]
        extra = copy.deepcopy(doc["cameras"][1])
        extra["id"] = "cam-extra"
        extra["name"] = "Otro recorrido"
        doc["cameras"].append(extra)
        self.env.set_doc(doc)
        self.apply_and_observe()

    def test_prepare_manual_con_otra_camara_tras_borrar_la_anterior(self):
        tid = self.make_take()
        self.wait_record(tid, "PASA")
        self.stop_take(tid)
        self.repeat("PASA")  # deja un 'listo' de la revision vieja sin consumir
        doc = copy.deepcopy(self.env.snap()["doc"])
        doc["cameras"] = [c for c in doc["cameras"] if c["id"] != "cam-02"]
        self.env.set_doc(doc)
        self.apply_and_observe()
        snap = self.env.snap()
        status, body = self.post("/api/take/prepare", {
            "doc_id": snap["doc_id"], "cam_id": "cam-extra",
            "rev": snap["rev"], "hash": snap["hash"]})
        self.assertEqual(status, 200, body)
        t = self.wait_state("armada")
        self.assertEqual(t["take_id"], body["take_id"])
        self.assertEqual(t["cam_id"], "cam-extra")


class R23FallaRodadaNoDesaparece(RepeatBase):
    """P1: una toma rodada en FALLA cuenta para el conjunto aunque su desfase no sume."""

    def test_falla_rodada_con_desfase_que_no_cuenta_da_conjunto_falla(self):
        self.fake.take.skew_plan = [_skew(), _skew(q4_fto=2), _skew(), _skew()]
        t1 = self.make_take()
        self.wait_record(t1, "PASA")
        self.roll_take(t1)
        self.stop_take(t1)
        self.wait_desfase("medido")
        self.repeat("PASA")
        self.fake.world.actors.wardrobe_drop("act-01", "GorkaPants_Flat")
        t2 = self.make_take()
        self.wait_record(t2, "FALLA")
        self.roll_take(t2)
        self.stop_take(t2)
        self.wait_desfase("medido")
        self.fake.world.actors.wardrobe_add("act-01", "GorkaPants_Flat")
        for _ in range(2):
            self.repeat("PASA")
            t = self.make_take()
            self.wait_record(t, "PASA")
            self.roll_take(t)
            self.stop_take(t)
            self.wait_desfase("medido")
        rep = self.get_live()["repetibilidad"]
        self.assertEqual([r["veredicto"] for r in rep["tomas"]],
                         ["PASA", "FALLA", "PASA", "PASA"], rep)
        self.assertEqual(rep["conjunto"], "FALLA", rep)

    def test_falla_sin_rodar_no_da_conjunto_falla(self):
        self.fake.take.skew_plan = [_skew(), _skew(), _skew(), _skew()]
        t1 = self.make_take()
        self.wait_record(t1, "PASA")
        self.roll_take(t1)
        self.stop_take(t1)
        self.wait_desfase("medido")
        self.repeat("PASA")
        self.fake.world.actors.wardrobe_drop("act-01", "GorkaPants_Flat")
        t2 = self.make_take()
        self.wait_record(t2, "FALLA")
        self.stop_take(t2)
        self.fake.world.actors.wardrobe_add("act-01", "GorkaPants_Flat")
        for _ in range(2):
            self.repeat("PASA")
            t = self.make_take()
            self.wait_record(t, "PASA")
            self.roll_take(t)
            self.stop_take(t)
            self.wait_desfase("medido")
        rep = self.get_live()["repetibilidad"]
        self.assertEqual([r["veredicto"] for r in rep["tomas"]],
                         ["PASA", "FALLA", "PASA", "PASA"], rep)
        self.assertEqual(rep["conjunto"], "PASA", rep)


class R24TomaTerminadaDeUnaPieza(unittest.TestCase):
    """P2: una toma que termina sin lectura previa en 'rodando' cuenta como rodada."""

    def make_live(self, state="armada"):
        from types import SimpleNamespace
        from app.backend.take_live import TakeLive

        snap = {"doc_id": "d1", "rev": 1, "hash": "h1", "doc": {}}
        bridge = SimpleNamespace(
            backend=SimpleNamespace(ops={}, store=SimpleNamespace(snapshot=lambda: snap),
                                    scene_live=None, take_state="armada"),
            session="s", orders={}, peers={"server": {}}, _now=lambda: 10.0,
            enqueue_order=lambda *a, **k: (True, {"op_id": "op-1"}))
        tl = TakeLive(bridge)
        tl._take = {"take_id": "tk-1", "seq": 1, "doc_id": "d1", "rev": 1, "hash": "h1",
                    "cam_id": "c1", "state": state, "origin": None, "reason": None,
                    "bad": [], "t_ms": 0, "dur_ms": 100, "rolled": False,
                    "rolled_mono": None, "skew_enqueued": False, "desfase": None,
                    "variacion": None}
        rec = {"take_id": "tk-1", "seq": 1, "doc_id": "d1", "rev": 1, "hash": "h1",
               "cam_id": "c1", "veredicto": "FALLA", "motivos": [{"tipo": "vestuario"}],
               "actores": {}, "obs_mono": 9.0, "rolled": False, "desfase": None,
               "resets": 0}
        tl._history.append(rec)
        return tl, rec

    def test_terminada_sin_lectura_previa_en_rodando_cuenta_como_rodada(self):
        tl, rec = self.make_live()
        tl.on_result_locked(
            {"verb": "take.read", "args": {"f2": 1}}, "done", None,
            {"take": {"take_id": "tk-1", "state": "terminada", "origin": "",
                      "t_ms": 100, "dur_ms": 100, "bad": []}})
        self.assertTrue(tl._take["rolled"])
        self.assertIsNotNone(tl._take["rolled_mono"])
        self.assertTrue(rec["rolled"])
        self.assertTrue(tl._take["skew_enqueued"])
        rep = tl._repetibilidad_locked(tl._take)
        self.assertEqual(rep["conjunto"], "FALLA", rep)

    def test_parada_rodando_sin_lectura_previa_cuenta_como_rodada(self):
        tl, rec = self.make_live(state="rodando")
        tl.on_result_locked(
            {"verb": "take.read", "args": {"f2": 1}}, "done", None,
            {"take": {"take_id": "tk-1", "state": "parada", "origin": "juego",
                      "t_ms": 100, "dur_ms": 100, "bad": []}})
        self.assertTrue(tl._take["rolled"])
        self.assertTrue(rec["rolled"])
        rep = tl._repetibilidad_locked(tl._take)
        self.assertEqual(rep["conjunto"], "FALLA", rep)

    def test_parada_sin_rodar_no_cuenta_como_rodada(self):
        tl, rec = self.make_live()
        tl.on_result_locked(
            {"verb": "take.read", "args": {"f2": 1}}, "done", None,
            {"take": {"take_id": "tk-1", "state": "parada", "origin": "web",
                      "t_ms": 0, "dur_ms": 100, "bad": []}})
        self.assertFalse(tl._take["rolled"])
        self.assertFalse(rec["rolled"])
        rep = tl._repetibilidad_locked(tl._take)
        self.assertEqual(rep["conjunto"], "INCONCLUSO", rep)


class R25LecturaTrasGoNoCertifica(unittest.TestCase):
    """P1/P2: la espera del juez se cierra por causalidad y no pierde la foto previa a Go."""

    def make_live(self):
        from types import SimpleNamespace
        from app.backend.take_live import TakeLive

        clock = [10.0]
        orders = {}
        enq = []
        observations = {}

        def enqueue(verb, args, internal=False, role="server", op_id=None):
            order = {"op_id": "op-%d" % (len(enq) + 1), "verb": verb,
                     "args": copy.deepcopy(args or {}), "bstate": "pendiente",
                     "_seq": len(enq), "internal": bool(internal)}
            enq.append(verb)
            orders[("s", order["op_id"])] = order
            return True, order

        def request_observe(doc_id):
            ok, order = bridge.enqueue_order(
                "actor.observe", {"f2": 1, "doc_id": doc_id}, internal=True)
            return {"ok": True, "read_id": order["op_id"]}

        sl = SimpleNamespace(
            _actor_engine_locked=lambda: "expansion",
            request_actor_observe_locked=request_observe,
            actor_observation_by_read_locked=lambda rid: (
                observations[rid] if rid in observations else (None, None)),
            _actor_observe_op_id=None)
        snap = {"doc_id": "d-1", "rev": 2, "hash": "h"}
        backend = SimpleNamespace(
            scene_live=sl, ops={}, take_state=None,
            store=SimpleNamespace(snapshot=lambda: dict(snap)))
        bridge = SimpleNamespace(
            backend=backend, session="s", orders=orders, peers={"server": {}},
            _now=lambda: clock[0], enqueue_order=enqueue)
        tl = TakeLive(bridge)
        tl._stale_before = 0.0
        tl._take = {"take_id": "tk-1", "seq": 1, "doc_id": "d-1", "rev": 2,
                    "hash": "h", "cam_id": "c1", "state": "armada", "origin": None,
                    "reason": None, "bad": [], "t_ms": 0, "dur_ms": 100,
                    "rolled": False, "rolled_mono": None, "skew_enqueued": False,
                    "desfase": None, "variacion": None, "stop_requested": False}
        rec = {"take_id": "tk-1", "seq": 1, "doc_id": "d-1", "rev": 2, "hash": "h",
               "cam_id": "c1", "veredicto": "INCONCLUSO",
               "motivos": [{"tipo": "lectura", "detalle": "sin_lectura"}],
               "actores": {}, "obs_mono": None, "rolled": False, "desfase": None,
               "resets": 0}
        tl._history.append(rec)
        tl._judge_wait = {"take_id": "tk-1", "rec": rec, "expected": _exp(items=ITEMS),
                          "doc_id": "d-1", "rev": 2, "hash": "h", "phase": "start",
                          "not_before": None, "read_id": None}
        return tl, rec, {"clock": clock, "enq": enq, "observations": observations}

    def go_ack(self, tl):
        tl.on_result_locked(
            {"verb": "take.go", "args": {"f2": 1, "take_id": "tk-1"}}, "done", None,
            {"take": {"take_id": "tk-1", "state": "rodando", "origin": "",
                      "t_ms": 0, "dur_ms": 100, "bad": []}})

    def test_observacion_pedida_despues_de_go_no_certifica(self):
        tl, rec, st = self.make_live()
        self.assertEqual(tl.request_go_locked("tk-1"), {"ok": True})
        tl._advance_judge_wait_locked()  # pide actor.observe, detras de take.go
        self.assertEqual(st["enq"], ["take.go", "actor.observe"])
        obs_op = tl._judge_wait["read_id"]
        st["clock"][0] = 11.0
        self.go_ack(tl)
        st["observations"][obs_op] = (_read([_row(items=ITEMS)]), 11.0)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)

    def test_observacion_pedida_antes_de_go_mismo_tick_certifica(self):
        tl, rec, st = self.make_live()
        tl._advance_judge_wait_locked()  # pide actor.observe antes de Go
        self.assertEqual(st["enq"], ["actor.observe"])
        obs_op = tl._judge_wait["read_id"]
        st["clock"][0] = 11.0
        st["observations"][obs_op] = (_read([_row(items=ITEMS)]), 11.0)
        self.assertEqual(tl.request_go_locked("tk-1"), {"ok": True})
        self.assertEqual(st["enq"], ["actor.observe", "take.go"])
        self.go_ack(tl)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "PASA", rec)

    def stop_before_sweep(self, tl, st, keep_reading):
        tl._advance_judge_wait_locked()
        obs_op = tl._judge_wait["read_id"]
        st["clock"][0] = 10.0
        rows = [_row(items=ITEMS)] if keep_reading else [_row(items=[ITEMS[0]])]
        st["observations"][obs_op] = (_read(rows), 10.0)
        self.assertEqual(tl.request_go_locked("tk-1"), {"ok": True})
        st["clock"][0] = 11.0
        self.go_ack(tl)
        st["clock"][0] = 12.0
        tl.on_result_locked(
            {"verb": "take.read", "args": {"f2": 1}}, "done", None,
            {"take": {"take_id": "tk-1", "state": "parada", "origin": "juego",
                      "t_ms": 50, "dur_ms": 100, "bad": []}})

    def test_lectura_pre_go_con_falla_no_se_pierde_si_la_toma_para_antes_del_barrido(self):
        tl, rec, st = self.make_live()
        self.stop_before_sweep(tl, st, keep_reading=False)
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "FALLA", rec)

    def test_lectura_pre_go_buena_no_se_pierde_si_la_toma_para_antes_del_barrido(self):
        tl, rec, st = self.make_live()
        self.stop_before_sweep(tl, st, keep_reading=True)
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "PASA", rec)


class R27RelojFijoAlPreparar(unittest.TestCase):
    """P2: con el reloj parado (mono == prep_mono) la foto anterior a preparar no certifica."""

    def make_live(self, engine="none", obs_mono=10.0):
        from types import SimpleNamespace
        from app.backend.take_live import TakeLive

        doc = {"entities": [{"kind": "actor", "id": "act-01", "cls": "SurvivorM_Mirek",
                             "wardrobe": None, "x": 10.0, "z": 20.0}]}
        snap = {"doc_id": "d-1", "rev": 2, "hash": "h", "doc": doc}
        sl = SimpleNamespace(
            _actor_observation=_read([_row(items=[])]),
            _actor_observation_mono=obs_mono,
            _actor_observation_read_id="op-viejo",
            actor_observation_by_read_locked=lambda rid: (None, None),
            _actor_engine_locked=lambda: engine)
        backend = SimpleNamespace(
            scene_live=sl, ops={}, take_state=None,
            store=SimpleNamespace(catalog={"wardrobe_items": {}},
                                  snapshot=lambda: dict(snap)))
        bridge = SimpleNamespace(
            backend=backend, session="s", orders={}, peers={"server": {}},
            _now=lambda: 10.0, enqueue_order=lambda *a, **k: (True, {"op_id": "op-n"}))
        tl = TakeLive(bridge)
        tl._stale_before = 0.0
        take = {"take_id": "tk-1", "seq": 1, "cam_id": "c1"}
        tl._take = take
        tl._schedule_auto_judge_locked(take, snap, 10.0)
        return tl, tl._history[-1]

    def test_reloj_fijo_sin_motor_no_certifica_con_la_foto_anterior(self):
        tl, rec = self.make_live(engine="none", obs_mono=10.0)
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)
        self.assertEqual(rec["motivos"], [{"tipo": "lectura", "detalle": "sin_motor"}], rec)

    def test_reloj_fijo_con_motor_espera_su_propia_lectura(self):
        tl, rec = self.make_live(engine="expansion", obs_mono=10.0)
        self.assertIsNotNone(tl._judge_wait)
        self.assertEqual(tl._judge_wait["phase"], "start")
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)

    def test_sin_motor_no_certifica_aunque_la_foto_sea_posterior(self):
        # El atajo de la foto existente no puede saltarse el chequeo de motor.
        tl, rec = self.make_live(engine="none", obs_mono=10.5)
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)
        self.assertEqual(rec["motivos"], [{"tipo": "lectura", "detalle": "sin_motor"}], rec)

    def test_lectura_estrictamente_posterior_con_motor_si_certifica(self):
        tl, rec = self.make_live(engine="expansion", obs_mono=10.5)
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "PASA", rec)


class R28InvalidacionMismoTick(unittest.TestCase):
    """P2: una lectura anterior al reset no vale aunque el reset caiga en su mismo tick."""

    def make_live(self, phase="observe", rolled=False, rolled_mono=None):
        from types import SimpleNamespace
        from app.backend.take_live import TakeLive

        clock = [10.0]
        orders = {}
        observations = {}

        def enqueue(verb, args, internal=False, role="server"):
            order = {"op_id": "op-%d" % (len(orders) + 1), "verb": verb,
                     "args": copy.deepcopy(args or {}), "bstate": "pendiente",
                     "_seq": len(orders), "internal": bool(internal)}
            orders[("s", order["op_id"])] = order
            return True, order

        sl = SimpleNamespace(
            _actor_engine_locked=lambda: "expansion",
            _actor_observe_op_id=None,
            actor_observation_by_read_locked=lambda rid: (
                observations[rid] if rid in observations else (None, None)))
        snap = {"doc_id": "d-1", "rev": 2, "hash": "h"}
        backend = SimpleNamespace(
            scene_live=sl, ops={}, take_state=None,
            store=SimpleNamespace(snapshot=lambda: dict(snap)))
        bridge = SimpleNamespace(
            backend=backend, session="s", orders=orders, peers={"server": {}},
            _now=lambda: clock[0], enqueue_order=enqueue)
        tl = TakeLive(bridge)
        tl._take = {"take_id": "tk-1", "seq": 1, "doc_id": "d-1", "rev": 2, "hash": "h",
                    "cam_id": "c1", "state": "armada", "origin": None, "reason": None,
                    "bad": [], "t_ms": 0, "dur_ms": 100, "rolled": rolled,
                    "rolled_mono": rolled_mono, "skew_enqueued": False, "desfase": None,
                    "variacion": None, "stop_requested": False}
        rec = {"take_id": "tk-1", "seq": 1, "doc_id": "d-1", "rev": 2, "hash": "h",
               "cam_id": "c1", "veredicto": "INCONCLUSO",
               "motivos": [{"tipo": "lectura", "detalle": "sin_lectura"}],
               "actores": {}, "obs_mono": None, "obs_read_id": None, "rolled": rolled,
               "desfase": None, "resets": 0}
        tl._history.append(rec)
        return tl, rec, {"clock": clock, "orders": orders, "observations": observations}

    def judge_wait(self, rec, read_id):
        return {"take_id": "tk-1", "rec": rec, "expected": _exp(items=[]),
                "doc_id": "d-1", "rev": 2, "hash": "h", "phase": "observe",
                "not_before": 10.0, "read_id": read_id}

    def test_lectura_anterior_al_reset_en_el_mismo_tick_no_certifica(self):
        tl, rec, st = self.make_live()
        _ok, obs_order = tl.bridge.enqueue_order(
            "actor.observe", {"f2": 1, "doc_id": "d-1"}, internal=True)
        obs_op = obs_order["op_id"]
        tl._judge_wait = self.judge_wait(rec, obs_op)
        st["observations"][obs_op] = (_read([_row(items=[])]), 10.0)
        tl.on_scene_reset_locked()  # mismo tick: _stale_before == mono de la lectura
        self.assertEqual(tl._stale_before, 10.0)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)

    def test_lectura_pre_go_anterior_al_reset_en_el_mismo_tick_no_certifica(self):
        tl, rec, st = self.make_live(rolled=True, rolled_mono=11.0)
        _ok, obs_order = tl.bridge.enqueue_order(
            "actor.observe", {"f2": 1, "doc_id": "d-1"}, internal=True)
        _ok, _go_order = tl.bridge.enqueue_order(
            "take.go", {"f2": 1, "take_id": "tk-1"}, internal=True)
        obs_op = obs_order["op_id"]
        tl._judge_wait = self.judge_wait(rec, obs_op)
        st["observations"][obs_op] = (_read([_row(items=[])]), 10.0)
        tl.on_scene_reset_locked()
        self.assertEqual(tl._stale_before, 10.0)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "INCONCLUSO", rec)

    def test_lectura_pedida_despues_del_reset_en_el_mismo_tick_si_certifica(self):
        tl, rec, st = self.make_live()
        tl.on_scene_reset_locked()
        _ok, obs_order = tl.bridge.enqueue_order(
            "actor.observe", {"f2": 1, "doc_id": "d-1"}, internal=True)
        obs_op = obs_order["op_id"]
        tl._judge_wait = self.judge_wait(rec, obs_op)
        st["observations"][obs_op] = (_read([_row(items=[])]), 10.0)
        tl._advance_judge_wait_locked()
        self.assertIsNone(tl._judge_wait)
        self.assertEqual(rec["veredicto"], "PASA", rec)


class R29MensajePrepararManual(RepeatBase):
    """P3: el prepare manual no habla de repeticiones cuando cambia el documento."""

    def test_sello_viejo_en_preparar_manual_no_menciona_la_repeticion(self):
        snap = self.env.snap()
        status, res = self.post("/api/take/prepare", {
            "doc_id": snap["doc_id"], "cam_id": "cam-02",
            "rev": snap["rev"] - 1, "hash": snap["hash"]})
        self.assertEqual((status, res.get("code"), res.get("pointer")),
                         (409, "doc_changed", "/rev"), res)
        self.assertEqual(res.get("msg"), "El documento cambió", res)
        status, res = self.post("/api/take/prepare", {
            "doc_id": snap["doc_id"], "cam_id": "cam-02",
            "rev": snap["rev"], "hash": "0" * len(snap["hash"])})
        self.assertEqual((status, res.get("code"), res.get("pointer")),
                         (409, "doc_changed", "/hash"), res)
        self.assertEqual(res.get("msg"), "El documento cambió", res)


class R30PostGoSoloSiSeEncola(unittest.TestCase):
    """P3: la espera del juez solo pasa a post_go si `take.go` se encolo de verdad."""

    def make_live(self, ok_go):
        from types import SimpleNamespace
        from app.backend.take_live import TakeLive

        enq = []
        snap = {"doc_id": "d1", "rev": 1, "hash": "h1", "doc": {}}
        bridge = SimpleNamespace(
            backend=SimpleNamespace(ops={}, store=SimpleNamespace(snapshot=lambda: snap),
                                    scene_live=None, take_state="armada"),
            session="s", orders={}, peers={"server": {}}, _now=lambda: 10.0,
            enqueue_order=lambda verb, *a, **k: (enq.append(verb) or ok_go, {"op_id": "op-1"}))
        tl = TakeLive(bridge)
        tl._take = {"take_id": "tk-1", "seq": 1, "doc_id": "d1", "rev": 1, "hash": "h1",
                    "cam_id": "c1", "state": "armada", "origin": None, "reason": None,
                    "bad": [], "t_ms": 0, "dur_ms": 100, "rolled": False,
                    "rolled_mono": None, "skew_enqueued": False, "desfase": None,
                    "variacion": None, "stop_requested": False}
        rec = {"take_id": "tk-1", "seq": 1, "doc_id": "d1", "rev": 1, "hash": "h1",
               "cam_id": "c1", "veredicto": "INCONCLUSO",
               "motivos": [{"tipo": "lectura", "detalle": "sin_lectura"}],
               "actores": {}, "obs_mono": None, "rolled": False, "desfase": None,
               "resets": 0}
        tl._history.append(rec)
        wait = {"take_id": "tk-1", "rec": rec, "expected": _exp(items=[]),
                "doc_id": "d1", "rev": 1, "hash": "h1", "phase": "start",
                "not_before": None, "read_id": None}
        tl._judge_wait = wait
        return tl, wait

    def test_go_que_no_cabe_no_marca_post_go(self):
        tl, wait = self.make_live(ok_go=False)
        res = tl.request_go_locked("tk-1")
        self.assertFalse(res.get("ok"), res)
        self.assertEqual(res.get("code"), "plan_too_large", res)
        self.assertFalse(wait.get("post_go"), wait)

    def test_go_encolado_marca_post_go(self):
        tl, wait = self.make_live(ok_go=True)
        self.assertEqual(tl.request_go_locked("tk-1"), {"ok": True})
        self.assertTrue(wait.get("post_go"), wait)


class R26ParadaConTmsSinAcuseRodando(unittest.TestCase):
    """P2: una parada con t_ms > 0 cuenta como rodada aunque no llegase el acuse de Go."""

    def make_live(self):
        from types import SimpleNamespace
        from app.backend.take_live import TakeLive

        enq = []
        snap = {"doc_id": "d1", "rev": 1, "hash": "h1", "doc": {}}
        bridge = SimpleNamespace(
            backend=SimpleNamespace(ops={}, store=SimpleNamespace(snapshot=lambda: snap),
                                    scene_live=None, take_state="armada"),
            session="s", orders={}, peers={"server": {}}, _now=lambda: 10.0,
            enqueue_order=lambda verb, *a, **k: (enq.append(verb) or True, {"op_id": "op-1"}))
        tl = TakeLive(bridge)
        tl._take = {"take_id": "tk-1", "seq": 1, "doc_id": "d1", "rev": 1, "hash": "h1",
                    "cam_id": "c1", "state": "armada", "origin": None, "reason": None,
                    "bad": [], "t_ms": 0, "dur_ms": 100, "rolled": False,
                    "rolled_mono": None, "skew_enqueued": False, "desfase": None,
                    "variacion": None, "stop_requested": False}
        rec = {"take_id": "tk-1", "seq": 1, "doc_id": "d1", "rev": 1, "hash": "h1",
               "cam_id": "c1", "veredicto": "FALLA", "motivos": [{"tipo": "vestuario"}],
               "actores": {}, "obs_mono": 9.0, "rolled": False, "desfase": None,
               "resets": 0}
        tl._history.append(rec)
        return tl, rec, enq

    def test_parada_con_tms_mayor_que_cero_cuenta_como_rodada(self):
        tl, rec, enq = self.make_live()
        tl.on_result_locked(
            {"verb": "take.read", "args": {"f2": 1}}, "done", None,
            {"take": {"take_id": "tk-1", "state": "parada", "origin": "juego",
                      "t_ms": 50, "dur_ms": 100, "bad": []}})
        self.assertTrue(tl._take["rolled"])
        self.assertIsNotNone(tl._take["rolled_mono"])
        self.assertTrue(rec["rolled"])
        self.assertTrue(tl._take["skew_enqueued"])
        self.assertIn("take.skew", enq)
        rep = tl._repetibilidad_locked(tl._take)
        self.assertEqual(rep["conjunto"], "FALLA", rep)

    def test_parada_con_tms_cero_sigue_sin_contar_como_rodada(self):
        tl, rec, enq = self.make_live()
        tl.on_result_locked(
            {"verb": "take.read", "args": {"f2": 1}}, "done", None,
            {"take": {"take_id": "tk-1", "state": "parada", "origin": "web",
                      "t_ms": 0, "dur_ms": 100, "bad": []}})
        self.assertFalse(tl._take["rolled"])
        self.assertFalse(rec["rolled"])
        self.assertEqual(enq, [])
        rep = tl._repetibilidad_locked(tl._take)
        self.assertEqual(rep["conjunto"], "INCONCLUSO", rep)


if __name__ == "__main__":
    unittest.main()
