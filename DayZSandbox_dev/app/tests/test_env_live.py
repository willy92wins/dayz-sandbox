"""Ambiente al juego (brief `plans/2026-12-02-m1-ambiente-brief.md` §6).

Oráculo de Claude, congelado para la lane de implementación. Backend y bridge reales,
mod falso con el ambiente de `fake_env.py` en el peer `server`.
"""
import copy
import time
import unittest

from app.tests.test_f2_live import AK, DOC_ID, HK, LiveBase, wait_until

# escena-basica-cine.json: 2026-09-14 06:10, nubes 0,35, niebla 0,12, lluvia 0, viento 3
BASE_ARGS = {"f2": 1, "e_date": [2026, 9, 14, 6, 10], "e_over_m": 350, "e_fog_m": 120,
             "e_rain_m": 0, "e_wind_mmps": 3000, "e_snow_m": -1}


def _ready(bridge):
    p = bridge.peer("server")
    return bool(bridge.reconciled and p and not p.get("lost"))


class EnvBase(LiveBase):
    BRIDGE_KW = None

    def setUp(self):
        self.env = self.make_env(bridge_kwargs=self.BRIDGE_KW) if self.BRIDGE_KW else self.make_env()
        self.fake = self.start(self.env)
        self.assertTrue(wait_until(lambda: _ready(self.env.bridge), 10), "servidor sin reconciliar")

    def post(self, path, body=None, key=HK):
        return self.env.http("POST", path, {} if body is None else body, key=key)

    def apply(self, key=HK, doc_id=DOC_ID):
        return self.post("/api/env/apply", {"doc_id": doc_id}, key=key)

    def state(self, key=HK):
        status, body = self.env.http("GET", "/api/env", key=key)
        self.assertEqual(status, 200, body)
        return body

    def env_orders(self):
        return [o for o in self.env.bridge.orders.values() if o["verb"].startswith("env.")]

    def wait_last(self, op_id, timeout=10.0):
        ok = wait_until(lambda: (self.state().get("last") or {}).get("op_id") == op_id, timeout)
        self.assertTrue(ok, "sin resultado de %s: %s" % (op_id, self.state()))
        return self.state()

    def set_ambiente(self, **changes):
        doc = copy.deepcopy(self.env.snap()["doc"])
        for k, v in changes.items():
            if v is None:
                doc["ambiente"].pop(k, None)
            else:
                doc["ambiente"][k] = v
        self.env.set_doc(doc)

    def cut_server(self):
        self.fake.cut_polls("server", 60000)
        time.sleep(0.4)


class E1Apply(EnvBase):
    def test_e1_args_exactos_rol_servidor_y_match(self):
        self.set_ambiente(nieve=0.7)
        status, body = self.apply()
        self.assertEqual(status, 200, body)
        op_id = body["op_id"]
        st = self.wait_last(op_id)
        order = self.env.bridge.orders[(self.env.bridge.session, op_id)]
        self.assertEqual(order["role"], "server")
        self.assertEqual(order["verb"], "env.apply")
        self.assertEqual(order["args"], dict(BASE_ARGS, e_snow_m=700))
        self.assertNotIn(op_id, [o["op_id"] for o in self.fake.client.received_orders])
        self.assertEqual(st["last"], {"op_id": op_id, "verb": "env.apply", "status": "done",
                                      "reason": None})
        self.assertEqual(st["env"]["snow_m"], 700)
        self.assertEqual(st["env"]["frozen"], 1)
        self.assertIs(st["match"], True)
        self.assertEqual(st["diffs"], [])
        self.assertEqual(st["asked"], dict(BASE_ARGS, e_snow_m=700))
        self.assertIsNone(st["in_flight"])
        self.assertIsInstance(st["age_ms"], int)


class E2SinNieve(EnvBase):
    def test_e2_sin_nieve_no_se_toca_ni_se_juzga(self):
        self.fake.env.state["snow_m"] = 900
        status, body = self.apply()
        st = self.wait_last(body["op_id"])
        order = self.env.bridge.orders[(self.env.bridge.session, body["op_id"])]
        self.assertEqual(order["args"], BASE_ARGS)
        self.assertEqual(st["env"]["snow_m"], 900)
        self.assertIs(st["match"], True)


class E3Credenciales(EnvBase):
    def test_e3_la_ia_lee_pero_no_aplica(self):
        status, res = self.apply(key=AK)
        self.assertEqual((status, res.get("code")), (403, "forbidden"))
        self.assertEqual(self.env_orders(), [])
        status, res = self.post("/api/env/read", key=AK)
        self.assertEqual(status, 200, res)
        st = self.wait_last(res["op_id"])
        self.assertEqual(st["last"]["verb"], "env.read")
        self.assertIsNone(st["match"])
        self.assertIsNone(st["asked"])
        self.state(key=AK)


class E4Conflictos(EnvBase):
    def test_e4_doc_changed_y_env_busy_sin_encolar(self):
        status, res = self.apply(doc_id="d-otro")
        self.assertEqual((status, res.get("code"), res.get("pointer")), (409, "doc_changed", "/doc_id"))
        self.assertEqual(self.env_orders(), [])
        self.cut_server()
        status, res = self.post("/api/env/read")
        self.assertEqual(status, 200, res)
        for path, body in (("/api/env/apply", {"doc_id": DOC_ID}), ("/api/env/read", {})):
            status, res2 = self.post(path, body)
            self.assertEqual((status, res2.get("code")), (409, "env_busy"), path)
        self.assertEqual(len(self.env_orders()), 1)

    def test_e4_server_not_ready_sin_encolar(self):
        self.fake.cut_polls("server", 60000)
        time.sleep(0.4)
        self.env.bridge.sweep(now=self.env.bridge._now() + 1.0)
        self.assertTrue(self.env.bridge.peer("server")["lost"])
        for path, body in (("/api/env/apply", {"doc_id": DOC_ID}), ("/api/env/read", {})):
            status, res = self.post(path, body)
            self.assertEqual((status, res.get("code")), (409, "server_not_ready"), path)
        self.assertEqual(self.env_orders(), [])


class E5Invalido(EnvBase):
    def test_e5_nieve_fuera_de_rango_es_422_sin_encolar(self):
        self.set_ambiente(nieve=1.5)
        status, res = self.apply()
        self.assertEqual((status, res.get("code"), res.get("pointer")), (422, "invalid", "/ambiente/nieve"))
        self.assertEqual(self.env_orders(), [])


class E6E7Juez(EnvBase):
    def test_e6_lluvia_desviada_no_coincide(self):
        self.fake.env.drift = {"rain_m": 50}
        status, body = self.apply()
        st = self.wait_last(body["op_id"])
        self.assertIs(st["match"], False)
        self.assertEqual(st["diffs"], ["lluvia"])

    def test_e6_tolerancias_en_el_borde(self):
        self.set_ambiente(nieve=0.5)
        self.fake.env.drift = {"over_m": 10, "fog_m": 10, "rain_m": 10, "wind_mmps": 100, "snow_m": 10}
        status, body = self.apply()
        st = self.wait_last(body["op_id"])
        self.assertIs(st["match"], True, st)
        self.fake.env.drift = {"over_m": 11, "fog_m": 11, "rain_m": 11, "wind_mmps": 101, "snow_m": 11}
        status, body = self.post("/api/env/read")
        st = self.wait_last(body["op_id"])
        self.assertIs(st["match"], False)
        self.assertEqual(st["diffs"], ["nubes", "niebla", "lluvia", "viento", "nieve"])

    def test_e7_hora_a_un_minuto_vale_y_a_dos_no(self):
        self.fake.env.drift = {"date": 1}
        status, body = self.apply()
        self.assertIs(self.wait_last(body["op_id"])["match"], True)
        self.fake.env.drift = {"date": 2}
        status, body = self.apply()
        st = self.wait_last(body["op_id"])
        self.assertIs(st["match"], False)
        self.assertEqual(st["diffs"], ["hora"])

    def test_e7_la_hora_se_juzga_solo_con_la_lectura_del_apply(self):
        # el reloj del juego avanza: una lectura posterior no juzga la hora, conserva la del apply
        status, body = self.apply()
        self.assertIs(self.wait_last(body["op_id"])["match"], True)
        self.fake.env.drift = {"date": 90}
        status, body = self.post("/api/env/read")
        st = self.wait_last(body["op_id"])
        self.assertIs(st["match"], True, st)
        self.assertEqual(st["diffs"], [])
        # ... pero si juzga el resto
        self.fake.env.drift = {"date": 90, "rain_m": 50}
        status, body = self.post("/api/env/read")
        st = self.wait_last(body["op_id"])
        self.assertEqual(st["diffs"], ["lluvia"])
        # una hora mal aplicada sigue mal aunque una lectura posterior cuadre
        self.fake.env.drift = {"date": 5}
        status, body = self.apply()
        self.assertEqual(self.wait_last(body["op_id"])["diffs"], ["hora"])
        self.fake.env.drift = {}
        status, body = self.post("/api/env/read")
        st = self.wait_last(body["op_id"])
        self.assertEqual(st["diffs"], ["hora"])


class E8Rechazo(EnvBase):
    def test_e8_rechazo_del_mod_no_cambia_la_lectura(self):
        status, body = self.apply()
        before = self.wait_last(body["op_id"])
        self.fake.env.reject = "weather_unavailable"
        status, body = self.apply()
        st = self.wait_last(body["op_id"])
        self.assertEqual(st["last"], {"op_id": body["op_id"], "verb": "env.apply",
                                      "status": "rejected", "reason": "weather_unavailable"})
        self.assertEqual(st["env"], before["env"])


class E9Perdidas(EnvBase):
    def test_e9_hello_nuevo_del_servidor_descarta(self):
        self.cut_server()
        status, body = self.apply()
        op_id = body["op_id"]
        self.fake.restart_peer("server")
        st = self.wait_last(op_id)
        self.assertEqual(st["last"], {"op_id": op_id, "verb": "env.apply", "status": "dropped",
                                      "reason": "conexion_perdida"})
        self.assertIsNone(st["in_flight"])


class E9Ttl(EnvBase):
    # TTL por debajo de la lease: el servidor sigue sondeando (no se pierde) y la orden caduca.
    BRIDGE_KW = {"ttl_ms": 400}

    def test_e9_ttl_vencido_es_sin_resultado(self):
        self.fake.server.drop_results_for_verb.add("env.apply")
        status, body = self.apply()
        op_id = body["op_id"]
        time.sleep(0.6)
        self.env.bridge.sweep()
        st = self.state()
        self.assertEqual(st["last"], {"op_id": op_id, "verb": "env.apply", "status": "dropped",
                                      "reason": "sin_resultado"})
        self.assertIsNone(st["in_flight"])
        self.assertFalse(self.env.bridge.peer("server")["lost"])


class E10LecturaRota(EnvBase):
    def test_e10_lectura_done_invalida_no_cambia_nada(self):
        status, body = self.apply()
        before = self.wait_last(body["op_id"])
        self.fake.env.break_next_read = True
        status, body = self.post("/api/env/read")
        op_id = body["op_id"]
        self.assertTrue(wait_until(lambda: any(r.get("op_id") == op_id
                                               for r in self.fake.server.sent_results), 5))
        time.sleep(0.3)
        st = self.state()
        self.assertEqual(st["last"], before["last"])
        self.assertEqual(st["env"], before["env"])
        self.assertEqual(st["in_flight"], op_id)


class V3Forma(unittest.TestCase):
    def test_v3_valid_env_read(self):
        from app.backend.env_live import valid_env_read
        good = {"env": {"date": [2026, 12, 21, 7, 30], "over_m": 800, "fog_m": 150, "rain_m": 0,
                        "wind_mmps": 6000, "snow_m": 700, "frozen": 1}}
        self.assertTrue(valid_env_read(good))

        def bad(**ch):
            r = copy.deepcopy(good)
            for k, v in ch.items():
                if v is KeyError:
                    del r["env"][k]
                else:
                    r["env"][k] = v
            return r

        cases = [
            {"env": good["env"], "x": 1},
            bad(extra=1), bad(frozen=KeyError),
            bad(date=[2026, 12, 21, 7]), bad(date=[2026, 13, 21, 7, 30]), bad(date=[2026, 12, 0, 7, 30]),
            bad(date=[2026, 12, 21, 24, 30]), bad(date=[2026, 12, 21, 7, 61]),
            bad(date=[2026, 12, 21, 7, True]),
            bad(over_m=1001), bad(fog_m=-1), bad(rain_m=0.5), bad(snow_m=True),
            bad(wind_mmps=100001), bad(wind_mmps=-1), bad(frozen=2), bad(frozen=True),
            {}, None, [],
        ]
        for c in cases:
            self.assertFalse(valid_env_read(c), c)

    def test_minuto_60_es_la_hora_siguiente(self):
        from app.backend.env_live import clean_date
        self.assertEqual(clean_date([2026, 9, 14, 12, 60]), [2026, 9, 14, 13, 0])
        self.assertEqual(clean_date([2026, 12, 31, 23, 60]), [2027, 1, 1, 0, 0])
        self.assertEqual(clean_date([2026, 9, 14, 12, 59]), [2026, 9, 14, 12, 59])


if __name__ == "__main__":
    unittest.main()
