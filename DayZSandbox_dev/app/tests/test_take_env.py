"""B7: cada toma lleva al juego la hora y el clima del documento antes de armarse."""
import unittest

from app.backend.env_live import apply_args_from_ambient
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


if __name__ == "__main__":
    unittest.main()
