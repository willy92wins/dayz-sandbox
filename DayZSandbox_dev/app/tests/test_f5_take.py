"""F5 parte 1: la toma sin juego (brief `plans/2026-11-28-m1-f5-tomas-1-brief.md` §6).

Oráculo de Claude, congelado para la lane de implementación. Backend y bridge reales,
mod falso con la toma de `fake_take.py` y la cámara de `fake_camera.py`.
"""
import copy
import hashlib
import json
import threading
import time
import unittest

from app.tests.test_f2_live import AK, DOC_ID, HK, LiveBase, wait_until

T_CAM = {"id": "cam-t", "name": "Travelín", "keys": [
    {"t": 0, "x": 6100.0, "y": 2.0, "z": 7600.0, "yaw": 10, "pitch": 0, "fov": 40, "focus": 5},
    {"t": 0.6, "x": 6110.0, "y": 2.5, "z": 7605.0, "yaw": 20, "pitch": -5, "fov": 35, "focus": 6}]}
LONG_CAM = {"id": "cam-l", "name": "Largo", "keys": [
    {"t": 0, "x": 6100.0, "y": 2.0, "z": 7600.0, "yaw": 10, "pitch": 0, "fov": 40, "focus": 5},
    {"t": 30, "x": 6110.0, "y": 2.5, "z": 7605.0, "yaw": 20, "pitch": -5, "fov": 35, "focus": 6}]}
FIX_CAM = {"id": "cam-f", "name": "Fija", "keys": [
    {"t": 0, "x": 6100.0, "y": 2.0, "z": 7600.0, "yaw": 10, "pitch": 0, "fov": 40, "focus": 5}]}
T_CAM_ARGS = {
    "cam_id": "cam-t",
    "c_t_ms": [0, 600],
    "c_x_mm": [6100000, 6110000],
    "c_y_mm": [2000, 2500],
    "c_z_mm": [7600000, 7605000],
    "c_yaw_mdeg": [10000, 20000],
    "c_pitch_mdeg": [0, -5000],
    "c_fov_mdeg": [40000, 35000],
    "c_focus_mm": [5000, 6000],
}
T_HASH = hashlib.sha256(json.dumps(T_CAM_ARGS, sort_keys=True, separators=(",", ":"))
                        .encode("utf-8")).hexdigest()[:16]
LIVE = ("preparando", "armada", "rodando")


def _read(take_id="tk-a-1", state="armada", origin="", t_ms=0, dur_ms=600, bad=None):
    return {"take": {"take_id": take_id, "state": state, "origin": origin, "t_ms": t_ms,
                     "dur_ms": dur_ms, "bad": [] if bad is None else bad}}


class TakeBase(LiveBase):
    cams = (FIX_CAM, T_CAM, LONG_CAM)
    apply_scene = True

    def setUp(self):
        self.env = self.make_env(bridge_kwargs={"enable_sweeper": True, "sweep_ms": 50})
        self.fake = self.start(self.env)
        self.assertTrue(wait_until(self.env.bridge.client_in_world, 10), "cliente fuera del mundo")
        doc = copy.deepcopy(self.env.snap()["doc"])
        doc["cameras"] = copy.deepcopy(list(self.cams))
        self.env.set_doc(doc)
        if self.apply_scene:
            self.apply_and_observe()

    # --- ayudas -----------------------------------------------------------
    def apply_and_observe(self):
        r = self.env.apply()
        self.assertTrue(r.get("ok"), r)
        self.env.wait_state(r["op_id"], "observado")

    def post(self, path, body=None, key=HK):
        return self.env.http("POST", path, {} if body is None else body, key=key)

    def prepare(self, cam_id="cam-t", key=HK, doc_id=None):
        return self.post("/api/take/prepare",
                         {"doc_id": doc_id or self.env.snap()["doc_id"], "cam_id": cam_id}, key=key)

    def take(self, key=HK):
        status, body = self.env.http("GET", "/api/take", key=key)
        self.assertEqual(status, 200, body)
        return body["take"]

    def wait_take(self, pred, desc, timeout=8.0):
        ok = wait_until(lambda: (lambda t: t is not None and pred(t))(self.take()), timeout)
        self.assertTrue(ok, "la toma no llego a %s: %s" % (desc, self.take()))
        return self.take()

    def wait_state(self, state, timeout=8.0):
        return self.wait_take(lambda t: t["state"] == state, state, timeout)

    def take_orders(self, verb=None):
        out = [o for o in self.env.bridge.orders.values() if o["verb"].startswith("take.")]
        if verb is not None:
            out = [o for o in out if o["verb"] == verb]
        return sorted(out, key=lambda o: o["_seq"])

    def armed(self, cam_id="cam-t"):
        status, body = self.prepare(cam_id)
        self.assertEqual(status, 200, body)
        t = self.wait_state("armada")
        self.assertEqual(t["take_id"], body["take_id"])
        return t["take_id"]

    def rolling(self, cam_id="cam-l"):
        tid = self.armed(cam_id)
        status, body = self.post("/api/take/go", {"take_id": tid})
        self.assertEqual(status, 200, body)
        self.wait_state("rodando")
        return tid

    def gate(self):
        with self.env.store.lock:
            return self.env.backend._gate({"role": "human"})


class T1Preparar(TakeBase):
    def test_t1_ordenes_exactas_cam_lista_y_armada(self):
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        tid = body["take_id"]
        self.assertEqual(tid, "tk-%s-1" % self.env.bridge.session)
        t = self.wait_state("armada")
        snap = self.env.snap()
        self.assertEqual({k: t[k] for k in ("take_id", "doc_id", "rev", "cam_id", "origin", "reason",
                                            "bad", "t_ms", "dur_ms")},
                         {"take_id": tid, "doc_id": snap["doc_id"], "rev": snap["rev"],
                          "cam_id": "cam-t", "origin": None, "reason": None, "bad": [],
                          "t_ms": 0, "dur_ms": 600})
        load = self.take_orders("take.cam_load")
        prep = self.take_orders("take.prepare")
        arm = self.take_orders("take.arm")
        self.assertEqual((len(load), len(prep), len(arm)), (1, 1, 1))
        self.assertEqual(load[0]["role"], "client")
        self.assertEqual(load[0]["args"], dict(T_CAM_ARGS, f2=1, take_id=tid, cam_hash=T_HASH))
        self.assertEqual((prep[0]["role"], prep[0]["internal"]), ("server", True))
        self.assertEqual(prep[0]["args"], {"f2": 1, "take_id": tid, "cam_id": "cam-t",
                                           "rev": snap["rev"], "hash": snap["hash"], "dur_ms": 600})
        self.assertEqual((arm[0]["role"], arm[0]["internal"]), ("server", True))
        self.assertEqual(arm[0]["args"], {"f2": 1, "take_id": tid, "cam_hash": T_HASH})
        self.assertEqual(self.fake.take.state()["state"], "armada")
        self.assertEqual(self.gate(), "take_locked")
        self.assertEqual(self.take(key=AK)["state"], "armada")


class T2Rodar(TakeBase):
    def test_t2_rueda_suena_la_camara_y_termina(self):
        tid = self.armed()
        status, body = self.post("/api/take/go", {"take_id": tid})
        self.assertEqual(status, 200, body)
        go = self.take_orders("take.go")
        self.assertEqual(len(go), 1)
        self.assertEqual(go[0]["args"], {"f2": 1, "take_id": tid})
        self.assertTrue(wait_until(lambda: self.fake.camera.state()["playing"] == 1, 5),
                        self.fake.camera.state())
        self.assertEqual(self.fake.camera.state()["cam_id"], "cam-t")
        self.assertEqual(self.gate(), "take_locked")
        t = self.wait_state("terminada")
        self.assertEqual((t["t_ms"], t["dur_ms"], t["origin"]), (600, 600, None))
        self.assertEqual(self.fake.camera.state()["active"], 0)
        self.assertIsNone(self.gate())
        self.assertGreaterEqual(len(self.take_orders("take.read")), 1)
        status, res = self.post("/api/take/go", {"take_id": tid})
        self.assertEqual((status, res.get("code")), (409, "take_state"))
        self.assertEqual(len(self.take_orders("take.go")), 1)


class T3PararWeb(TakeBase):
    def test_t3_parada_web_idempotente_y_take_state(self):
        tid = self.rolling()
        r1 = self.post("/api/take/stop", {"take_id": tid})
        r2 = self.post("/api/take/stop", {"take_id": tid})
        self.assertEqual(r1[0], 200, r1)
        self.assertIn(r2[0], (200, 409), r2)
        t = self.wait_state("parada")
        self.assertEqual(t["origin"], "web")
        self.assertEqual(len(self.take_orders("take.stop")), 1)
        self.assertEqual(self.fake.camera.state()["active"], 0)
        self.assertEqual([e for e in self.fake.take.events if e[0] == "parada"], [("parada", tid)])
        for path in ("/api/take/go", "/api/take/stop"):
            status, res = self.post(path, {"take_id": tid})
            self.assertEqual((status, res.get("code")), (409, "take_state"), path)
        self.assertIsNone(self.gate())


class T4StopPrimero(TakeBase):
    def test_t4_el_stop_sale_antes_que_la_lectura_pendiente(self):
        tid = self.rolling()
        # Barrera en el peer: bloquea nuevas entregas y espera a que termine el
        # poll entregador en vuelo (si lo hay), sin cortar los polls de
        # mantenimiento (deliver=0), que siguen refrescando el lease. Asi el
        # take.read pendiente no puede entregarse entre la comprobacion y el POST,
        # y take.stop queda encolado antes de soltar la barrera.
        self.assertTrue(self.fake.server.hold_deliveries(5.0), "el poll en vuelo no termino")
        try:
            self.assertTrue(wait_until(
                lambda: [o for o in self.take_orders("take.read") if o["bstate"] == "pendiente"],
                8.0), "sin take.read pendiente: %s" % self.take_orders("take.read"))
            n0 = len(self.fake.server.received_orders)
            status, body = self.post("/api/take/stop", {"take_id": tid})
            self.assertEqual(status, 200, body)
            self.assertTrue(wait_until(
                lambda: [o for o in self.take_orders("take.stop") if o["bstate"] == "pendiente"],
                2.0), "take.stop no encolado: %s" % self.take_orders("take.stop"))
        finally:
            self.fake.server.release_deliveries()
        self.wait_state("parada")
        after = [o["verb"] for o in self.fake.server.received_orders[n0:] if o["verb"].startswith("take.")]
        self.assertTrue(after, "el servidor no recibio nada")
        self.assertEqual(after[0], "take.stop", after)


class T5Tecla(TakeBase):
    def test_t5_tecla_para_con_origen_juego(self):
        tid = self.rolling()
        self.assertFalse(self.fake.take.press_stop_key(menu_open=True))
        time.sleep(0.4)
        self.assertEqual(self.take()["state"], "rodando")
        self.assertTrue(self.fake.take.press_stop_key())
        t = self.wait_state("parada")
        self.assertEqual((t["take_id"], t["origin"]), (tid, "juego"))
        self.assertEqual(self.fake.camera.state()["active"], 0)
        self.assertEqual(self.take_orders("take.stop"), [])

    def test_t5b_tecla_y_web_a_la_vez_una_sola_parada(self):
        tid = self.rolling()
        self.assertTrue(self.fake.take.press_stop_key())
        status, body = self.post("/api/take/stop", {"take_id": tid})
        self.assertIn(status, (200, 409), body)
        t = self.wait_state("parada")
        self.assertEqual(t["origin"], "juego")
        time.sleep(0.4)
        self.assertEqual(self.take()["origin"], "juego")
        self.assertEqual([e for e in self.fake.take.events if e[0] == "parada"], [("parada", tid)])


class T6HombreMuerto(TakeBase):
    def test_t6_sin_backend_la_toma_se_para_por_hombre_muerto(self):
        tid = self.rolling()
        self.fake.take.deadman_ms = 400
        self.fake.cut_polls("server", 1200)
        self.assertTrue(wait_until(lambda: self.fake.take.state()["state"] == "parada", 5))
        self.assertEqual(self.fake.camera.state()["active"], 0)
        t = self.wait_state("parada", timeout=10)
        self.assertEqual((t["take_id"], t["origin"]), (tid, "hombre_muerto"))


class T7Lecturas(TakeBase):
    def test_t7_lecturas_que_no_cumplen_dan_fallida(self):
        self.fake.take.fail_checks = ["env", "marks"]
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        t = self.wait_state("fallida")
        self.assertEqual((t["reason"], t["bad"], t["origin"]), ("checks", ["marks", "env"], None))
        time.sleep(0.3)
        self.assertEqual(self.take_orders("take.arm"), [])
        self.assertIsNone(self.gate())


class T8Errores(TakeBase):
    apply_scene = False

    def expect(self, res, status, code, pointer=None):
        self.assertEqual((res[0], res[1].get("code")), (status, code), res)
        if pointer is not None:
            self.assertEqual(res[1].get("pointer"), pointer, res)

    def test_t8_errores_en_orden_y_sin_encolar(self):
        doc_id = self.env.snap()["doc_id"]
        self.expect(self.prepare(key=AK), 403, "forbidden")
        self.expect(self.post("/api/take/prepare", {"doc_id": doc_id}), 400, "bad_request")
        self.expect(self.post("/api/take/prepare", {"doc_id": doc_id, "cam_id": ""}), 400, "bad_request")
        self.expect(self.post("/api/take/prepare", {"doc_id": 3, "cam_id": "cam-t"}), 400, "bad_request")
        self.expect(self.prepare(doc_id="d-otro"), 409, "doc_changed", "/doc_id")
        self.expect(self.prepare(cam_id="cam-x"), 404, "not_found", "/cam_id")
        self.expect(self.prepare(), 409, "scene_not_observed")
        self.apply_and_observe()
        self.expect(self.prepare(cam_id="cam-f"), 422, "invalid", "/cameras/0/keys")
        doc = copy.deepcopy(self.env.snap()["doc"])
        doc["cameras"][1]["name"] = "Otro nombre"
        self.env.set_doc(doc)
        self.expect(self.prepare(), 409, "scene_not_observed")
        self.apply_and_observe()
        self.assertEqual(self.take_orders(), [])
        self.assertIsNone(self.take())
        tid = self.armed()
        self.expect(self.prepare(), 409, "take_busy")
        self.post("/api/take/stop", {"take_id": tid})
        self.wait_state("parada")
        self.fake.restart_peer("client", epoch="e" * 32)
        self.assertTrue(wait_until(lambda: (self.env.bridge.peer("client") or {}).get("epoch") == "e" * 32))
        n = len(self.take_orders())
        self.expect(self.prepare(), 409, "no_director")
        self.assertEqual(len(self.take_orders()), n)

    def test_t8b_go_y_stop_sin_toma(self):
        self.apply_and_observe()
        self.expect(self.post("/api/take/go", {"take_id": "tk-x"}), 404, "not_found", "/take_id")
        self.expect(self.post("/api/take/stop", {"take_id": "tk-x"}), 404, "not_found", "/take_id")
        self.expect(self.post("/api/take/go", {"take_id": 7}), 400, "bad_request")
        self.assertEqual(self.take_orders(), [])


class T9DocCambia(TakeBase):
    def test_t9_documento_cambia_antes_de_armar(self):
        self.fake.cut_polls("client", 60000)
        time.sleep(0.4)
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        self.assertTrue(wait_until(lambda: self.fake.take.state()["state"] == "preparada", 5))
        doc = copy.deepcopy(self.env.snap()["doc"])
        doc["cameras"][0]["name"] = "Renombrada"
        self.env.set_doc(doc)
        self.fake.client.clear_poll_cut()
        t = self.wait_state("fallida")
        self.assertEqual(t["reason"], "doc_changed")
        time.sleep(0.3)
        self.assertEqual(self.take_orders("take.arm"), [])


class T10StopPreparando(TakeBase):
    def test_t10_parar_mientras_se_prepara(self):
        self.fake.cut_polls("client", 60000)
        time.sleep(0.4)
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        tid = body["take_id"]
        self.assertEqual(self.take()["state"], "preparando")
        status, res = self.post("/api/take/stop", {"take_id": tid})
        self.assertEqual(status, 200, res)
        t = self.wait_state("parada")
        self.assertEqual(t["origin"], "web")
        self.fake.client.clear_poll_cut()
        time.sleep(0.6)
        self.assertEqual(self.take_orders("take.arm"), [])
        self.assertEqual(self.take()["state"], "parada")


class T10bStopAntesDeArmar(TakeBase):
    def test_t10b_parada_pedida_no_arma_aunque_llegue_la_camara(self):
        self.fake.cut_polls("client", 60000)
        time.sleep(0.4)
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        self.assertTrue(wait_until(lambda: self.fake.take.state()["state"] == "preparada", 5))
        self.fake.cut_polls("server", 500)
        time.sleep(0.3)
        status, res = self.post("/api/take/stop", {"take_id": body["take_id"]})
        self.assertEqual(status, 200, res)
        self.fake.client.clear_poll_cut()
        self.assertTrue(wait_until(lambda: [o for o in self.take_orders("take.cam_load")
                                            if o["bstate"] == "terminal"], 5))
        t = self.wait_state("parada")
        self.assertEqual(t["origin"], "web")
        time.sleep(0.4)
        self.assertEqual(self.take_orders("take.arm"), [])


class T11EpochNuevo(TakeBase):
    def test_t11_mundo_reiniciado_con_la_toma_armada(self):
        self.armed()
        self.fake.restart_peer("server", epoch="f" * 32)
        t = self.wait_state("fallida", timeout=10)
        self.assertEqual(t["reason"], "mundo_reiniciado")
        self.assertIsNone(self.gate())


class T12Credenciales(TakeBase):
    def test_t12_la_ia_lee_pero_no_rueda_ni_para(self):
        tid = self.armed()
        for path in ("/api/take/go", "/api/take/stop"):
            status, res = self.post(path, {"take_id": tid}, key=AK)
            self.assertEqual((status, res.get("code")), (403, "forbidden"), path)
        self.assertEqual(self.take_orders("take.go"), [])
        self.assertEqual(self.take_orders("take.stop"), [])
        self.assertEqual(self.take(key=AK)["take_id"], tid)


class T13GoTardio(TakeBase):
    def test_t13_go_retenido_tras_la_tecla_no_reactiva_la_camara(self):
        self.fake.take.hold_go = True
        tid = self.rolling()
        self.assertEqual(self.fake.camera.state()["active"], 0)
        self.assertTrue(self.fake.take.press_stop_key())
        self.fake.take.release_go()
        self.assertEqual(self.fake.camera.state()["active"], 0)
        t = self.wait_state("parada")
        self.assertEqual((t["take_id"], t["origin"]), (tid, "juego"))


class T14Descartada(TakeBase):
    def test_t14_cam_load_descartada_por_ttl_da_fallida(self):
        self.fake.cut_polls("client", 60000)
        time.sleep(0.4)
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        t = self.wait_state("fallida", timeout=12)
        self.assertEqual(t["reason"], "sin_resultado")
        self.assertEqual(self.take_orders("take.arm"), [])



# --- F5 parte 2 (brief `plans/2026-12-02-m1-f5-tomas-2-brief.md` §4.2-§4.3) -------------------

D_A1 = {"actor_id": "a1", "kind": "move", "lo_ms": 57, "hi_ms": 77}
D_A2 = {"actor_id": "a2", "kind": "gesture", "lo_ms": 9, "hi_ms": 23}


def _skew(a1=(88, 95), a2=(40, 41), cam=(18, 31), q4_fto=0):
    return {"cam_lo_ms": cam[0], "cam_hi_ms": cam[1],
            "actors": [{"actor_id": "a1", "kind": "move", "lo_ms": a1[0], "hi_ms": a1[1]},
                       {"actor_id": "a2", "kind": "gesture", "lo_ms": a2[0], "hi_ms": a2[1]}],
            "q4": [{"actor_id": "a1", "awake": 1, "fto": q4_fto, "halt": 1},
                   {"actor_id": "a2", "awake": 1, "fto": 0, "halt": 1}]}


class SkewBase(TakeBase):
    def full_take(self):
        tid = self.armed()
        status, body = self.post("/api/take/go", {"take_id": tid})
        self.assertEqual(status, 200, body)
        self.wait_state("terminada")
        return self.wait_take(lambda t: t["take_id"] == tid and t.get("desfase") is not None,
                              "desfase de %s" % tid)


class T15Desfase(SkewBase):
    def test_t15_al_terminar_se_mide_una_vez(self):
        t = self.full_take()
        self.assertEqual(t["desfase"], {"estado": "medido", "actores": [D_A1, D_A2], "q4_ok": True})
        self.assertIsNone(t["variacion"])
        time.sleep(0.5)
        sk = self.take_orders("take.skew")
        self.assertEqual(len(sk), 1)
        self.assertEqual((sk[0]["role"], sk[0]["internal"]), ("server", True))
        self.assertEqual(sk[0]["args"], {"f2": 1, "take_id": t["take_id"]})
        self.assertEqual(self.take(key=AK)["desfase"]["estado"], "medido")

    def test_t15b_lectura_malformada_queda_sin_medir(self):
        self.fake.take.skew_malformed = True
        tid = self.armed()
        self.post("/api/take/go", {"take_id": tid})
        self.wait_state("terminada")
        t = self.wait_take(lambda t: t.get("desfase") is not None, "sin_medir", timeout=15)
        self.assertEqual(t["desfase"], {"estado": "sin_medir"})
        self.assertEqual(t["state"], "terminada")
        self.assertIsNone(t["variacion"])


class T16Variacion(SkewBase):
    def test_t16_tres_tomas_pasan(self):
        for _ in range(2):
            t = self.full_take()
            self.assertIsNone(t["variacion"])  # con menos de 3 tomas medidas no hay variacion (G6)
        t = self.full_take()
        self.assertEqual(t["variacion"], {"tomas": 3, "actores": [
            {"actor_id": "a1", "lo_ms": 0, "hi_ms": 20, "veredicto": "pasa"},
            {"actor_id": "a2", "lo_ms": 0, "hi_ms": 14, "veredicto": "pasa"}]})

    def test_t16b_jitter_de_160_ms_falla(self):
        self.fake.take.skew_plan = [_skew(), _skew(a1=(248, 255)), _skew()]
        for _ in range(3):
            t = self.full_take()
        v = {a["actor_id"]: a for a in t["variacion"]["actores"]}
        self.assertEqual((v["a1"]["lo_ms"], v["a1"]["hi_ms"], v["a1"]["veredicto"]), (140, 180, "falla"))
        self.assertEqual(v["a2"]["veredicto"], "pasa")

    def test_t16c_q4_sin_acreditar_no_pasa(self):
        self.fake.take.skew_plan = [_skew(), _skew(), _skew(q4_fto=2)]
        for _ in range(3):
            t = self.full_take()
        self.assertFalse(t["desfase"]["q4_ok"])
        self.assertEqual([a["veredicto"] for a in t["variacion"]["actores"]],
                         ["inconcluso", "inconcluso"])

    def test_t16d_solo_cuentan_las_tres_ultimas(self):
        self.fake.take.skew_plan = [_skew(a1=(500, 510)), _skew(), _skew(), _skew()]
        for _ in range(4):
            t = self.full_take()
        self.assertEqual(t["variacion"]["actores"][0]["veredicto"], "pasa")


class T17NoRodo(SkewBase):
    def test_t17_parada_a_mitad_se_mide(self):
        tid = self.rolling()
        self.post("/api/take/stop", {"take_id": tid})
        self.wait_state("parada")
        t = self.wait_take(lambda t: t.get("desfase") is not None, "desfase")
        self.assertEqual(t["desfase"]["estado"], "medido")

    def test_t17b_sin_rodar_no_se_mide(self):
        tid = self.armed()
        self.post("/api/take/stop", {"take_id": tid})
        self.wait_state("parada")
        time.sleep(0.8)
        self.assertEqual(self.take_orders("take.skew"), [])
        self.assertIsNone(self.take()["desfase"])
        self.assertIsNone(self.take()["variacion"])


class T18RevNuevo(SkewBase):
    def test_t18_cambiar_el_rev_reinicia_la_serie(self):
        self.full_take()
        self.full_take()
        doc = copy.deepcopy(self.env.snap()["doc"])
        doc["cameras"][2]["name"] = "Otro"
        self.env.set_doc(doc)
        self.apply_and_observe()
        t = self.full_take()
        self.assertIsNone(t["variacion"])
        self.full_take()
        t = self.full_take()
        self.assertEqual(t["variacion"]["tomas"], 3)


class T19Sol(SkewBase):
    """Revision de Sol de F5 parte 2 (plans/f5take2-sol.md): SOL-03, SOL-08 y SOL-10 en el backend."""

    def _hold(self, verb, pred):
        """Retiene la respuesta del mod falso a `verb` mientras pred(args) hasta liberar."""
        entered, release = threading.Event(), threading.Event()
        execute = self.fake.take.execute

        def held(role, v, args):
            res = execute(role, v, args)
            if v == verb and pred(args) and res[0] == "done":
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("no se libero la respuesta retenida")
            return res

        self.fake.take.execute = held
        return entered, release

    def test_t19a_sol10_un_segundo_go_en_vuelo_se_rechaza_y_la_toma_rueda(self):
        tid = self.armed("cam-l")
        entered, release = self._hold("take.go", lambda a: True)
        self.assertEqual(self.post("/api/take/go", {"take_id": tid})[0], 200)
        try:
            self.assertTrue(entered.wait(5), "el mod falso no ejecuto el primer GO")
            status, res = self.post("/api/take/go", {"take_id": tid})
        finally:
            release.set()
        self.assertEqual((status, res.get("code")), (409, "take_state"))
        self.assertEqual(len(self.take_orders("take.go")), 1)
        self.assertEqual(self.wait_state("rodando")["reason"], None)

    def test_t19b_sol03_ready_tardio_se_reintenta_y_arma(self):
        execute = self.fake.take.execute
        held = []

        def late_ready(role, verb, args):
            res = execute(role, verb, args)
            if verb == "take.cam_load" and res[0] == "done":
                with self.fake.take._lock:
                    held.append(self.fake.take.loaded)
                    self.fake.take.loaded = None
            elif verb == "take.arm" and res[:2] == ("rejected", "cam_not_ready") and held:
                with self.fake.take._lock:
                    self.fake.take.loaded = held.pop()
            return res

        self.fake.take.execute = late_ready
        self.assertEqual(self.prepare()[0], 200)
        self.wait_state("armada")
        self.assertGreaterEqual(len(self.take_orders("take.arm")), 2)

    def test_t19c_sol03_sin_ready_acaba_fallida_cam_not_ready(self):
        execute = self.fake.take.execute

        def never_ready(role, verb, args):
            res = execute(role, verb, args)
            if verb == "take.cam_load" and res[0] == "done":
                with self.fake.take._lock:
                    self.fake.take.loaded = None
            return res

        self.fake.take.execute = never_ready
        self.assertEqual(self.prepare()[0], 200)
        t = self.wait_state("fallida", timeout=15.0)
        self.assertEqual(t["reason"], "cam_not_ready")

    def test_t19d_sol08_la_lectura_tardia_de_la_toma_anterior_cuenta(self):
        first = self.armed()
        entered, release = self._hold("take.skew", lambda a: a["take_id"] == first)
        self.assertEqual(self.post("/api/take/go", {"take_id": first})[0], 200)
        try:
            self.assertTrue(entered.wait(5), "el mod falso no leyo take.skew")
            self.wait_state("terminada")
            status, second = self.prepare()
            self.assertEqual(status, 200, second)
        finally:
            release.set()
        self.wait_state("armada")
        self.assertEqual(self.post("/api/take/go", second)[0], 200)
        self.wait_take(lambda t: t["desfase"] is not None, "desfase de la segunda")
        third = self.full_take()
        self.assertIsNotNone(third["variacion"], "se perdio la lectura tardia de la primera toma")
        self.assertEqual(third["variacion"]["tomas"], 3)


class V1Lecturas(unittest.TestCase):
    def test_v1_valid_take_read_y_valid_ready_read(self):
        from app.backend.take_live import valid_ready_read, valid_take_read
        good = [
            {"take": {"take_id": "", "state": "ninguna", "origin": "", "t_ms": 0, "dur_ms": 0, "bad": []}},
            _read(state="preparada", bad=["marks", "env"]),
            _read(state="preparada"),
            _read(state="armada"),
            _read(state="rodando", t_ms=300),
            _read(state="terminada", t_ms=600),
            _read(state="parada", origin="web", t_ms=200),
            _read(state="parada", origin="juego", t_ms=0),
            _read(state="parada", origin="hombre_muerto", t_ms=600),
            _read(take_id="t" * 64),
        ]
        for r in good:
            self.assertTrue(valid_take_read(r), r)
        bad = [
            None, [], {}, {"take": None},
            dict(_read(), extra=1),
            {"take": dict(_read()["take"], extra=1)},
            {"take": {k: v for k, v in _read()["take"].items() if k != "bad"}},
            _read(take_id="t" * 65),
            _read(take_id=3),
            _read(state="lista"),
            _read(state="parada"),
            _read(state="rodando", origin="web"),
            _read(state="parada", origin="otro"),
            _read(t_ms=True),
            _read(state="rodando", t_ms=700),
            _read(state="rodando", t_ms=-1),
            _read(dur_ms=1.5),
            _read(state="armada", t_ms=10),
            _read(state="preparada", t_ms=10),
            _read(state="terminada", t_ms=500),
            _read(state="preparada", bad=["marks", "marks"]),
            _read(state="preparada", bad=["luz"]),
            _read(state="armada", bad=["marks"]),
            _read(state="preparada", bad="marks"),
            {"take": {"take_id": "tk", "state": "ninguna", "origin": "", "t_ms": 0, "dur_ms": 0, "bad": []}},
            {"take": {"take_id": "", "state": "ninguna", "origin": "", "t_ms": 0, "dur_ms": 5, "bad": []}},
            _read(take_id=""),
        ]
        for r in bad:
            self.assertFalse(valid_take_read(r), r)
        self.assertTrue(valid_ready_read({"ready": {"take_id": "tk-1", "cam_hash": "ab"}}))
        for r in (None, {}, {"ready": {"take_id": "tk-1"}}, {"ready": {"take_id": "", "cam_hash": "ab"}},
                  {"ready": {"take_id": "tk-1", "cam_hash": ""}},
                  {"ready": {"take_id": "tk-1", "cam_hash": "ab", "x": 1}},
                  {"ready": {"take_id": "tk-1", "cam_hash": 3}},
                  {"ready": {"take_id": "tk-1", "cam_hash": "ab"}, "x": 1}):
            self.assertFalse(valid_ready_read(r), r)


if __name__ == "__main__":
    unittest.main()
