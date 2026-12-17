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

    def test_repeat_no_bloquea_prepare_sin_motor(self):
        tid = self.make_take()
        self.stop_take(tid)
        status, body = self.post("/api/take/repeat", {"doc_id": self.env.snap()["doc_id"]})
        self.assertEqual(status, 200, body)
        b = self.live_until(
            lambda live: live.get("repeat", {}).get("estado") == "falla",
            "repeat terminado", timeout=15.0)
        self.assertEqual(b["repeat"].get("motivo"), "expansion_unavailable", b["repeat"])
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


if __name__ == "__main__":
    unittest.main()
