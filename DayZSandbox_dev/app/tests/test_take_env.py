"""B7: cada toma lleva al juego la hora y el clima del documento antes de armarse."""
import copy
import time
import unittest

from app.backend.env_live import CLIENT_DATE_S, apply_args_from_ambient
from app.tests.test_f5_take import TakeBase


class TomaConAmbiente(TakeBase):
    def asked(self):
        return apply_args_from_ambient(self.env.snap()["doc"]["ambiente"])

    def test_la_toma_se_arma_con_el_ambiente_puesto(self):
        self.assertEqual(self.fake.env.applied, [])
        self.armed()
        self.assertEqual(self.fake.env.applied, [self.asked()])
        self.assertEqual(self.fake.env.state["date"], self.asked()["e_date"])

    def test_cada_toma_lo_vuelve_a_poner(self):
        tid = self.armed()
        self.post("/api/take/stop", {"take_id": tid})
        self.wait_state("parada")
        self.fake.env.state["date"] = [2026, 6, 15, 10, 25]
        self.armed()
        self.assertEqual(self.fake.env.applied, [self.asked()] * 2)
        self.assertEqual(self.fake.env.state["date"], self.asked()["e_date"])

    def test_si_el_juego_lo_rechaza_no_se_arma(self):
        self.fake.env.reject = "bad_args"
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        t = self.wait_state("fallida")
        self.assertEqual(t["reason"], "env")
        self.assertEqual(self.take_orders("take.arm"), [])

    def test_espera_a_que_acabe_otra_orden_de_ambiente(self):
        self.fake.cut_polls("server", 300)
        status, body = self.post("/api/env/read")
        self.assertEqual(status, 200, body)
        self.armed()
        self.assertEqual(self.fake.env.applied, [self.asked()])

    def test_se_arma_cuando_la_hora_ya_se_ve_en_el_cliente(self):
        self.env.backend.env_live.client_date_s = 1.5
        t0 = time.monotonic()
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        t = self.wait_take(lambda t: t["env_wait"], "env_wait")
        self.assertEqual(t["state"], "preparando")
        self.assertEqual(self.take_orders("take.arm"), [])
        t = self.wait_state("armada")
        self.assertGreaterEqual(time.monotonic() - t0, 1.5)
        self.assertFalse(t["env_wait"])
        # Misma hora en la siguiente toma: el reloj del juego pudo avanzar, asi que espera igual.
        self.env.backend.env_live.client_date_s = 0.5
        self.post("/api/take/stop", {"take_id": t["take_id"]})
        self.wait_state("parada")
        t1 = time.monotonic()
        self.armed()
        self.assertGreaterEqual(time.monotonic() - t1, 0.5)

    def test_hora_en_punto_arma_aunque_el_motor_lea_minuto_60(self):
        self.env.backend.env_live.client_date_s = 0.05
        self.fake.env.min60 = True
        doc = copy.deepcopy(self.env.snap()["doc"])
        doc["ambiente"]["hora"] = "13:00"
        self.env.set_doc(doc)
        self.apply_and_observe()
        self.armed()
        self.assertEqual(self.env.backend.env_live._env["date"][3:], [13, 0])

    def test_lectura_fuera_de_tolerancia_no_arma_la_toma(self):
        self.env.backend.env_live.client_date_s = 0.05
        self.fake.env.drift = {"rain_m": 50}
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        t = self.wait_state("fallida")
        self.assertEqual(t["reason"], "env")
        self.assertEqual(self.take_orders("take.arm"), [])
        status, res = self.post("/api/take/go", {"take_id": body["take_id"]})
        self.assertEqual((status, res.get("code")), (409, "take_state"))

    def test_por_defecto_espera_mas_que_el_ciclo_del_motor(self):
        self.assertGreater(CLIENT_DATE_S, 15)


if __name__ == "__main__":
    unittest.main()
