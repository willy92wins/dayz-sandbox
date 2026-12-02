"""Dos POST GO mientras el primer GO todavía está en vuelo."""
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.tests.test_f5_take import TakeBase, wait_until


class GoDuplicado(TakeBase):
    def test_el_segundo_post_no_falla_la_toma_que_ya_roda(self):
        tid = self.armed("cam-l")
        entro = threading.Event()
        liberar = threading.Event()
        ejecutar = self.fake.take.execute

        def retener(role, verb, args):
            resultado = ejecutar(role, verb, args)
            if verb == "take.go" and resultado[0] == "done":
                entro.set()
                if not liberar.wait(3):
                    raise RuntimeError("no se libero el primer GO")
            return resultado

        self.fake.take.execute = retener
        self.assertEqual(self.post("/api/take/go", {"take_id": tid})[0], 200)
        try:
            self.assertTrue(entro.wait(5), "el mod falso no ejecutó el primer GO")
            self.assertEqual(self.take()["state"], "armada")
            segundo = self.post("/api/take/go", {"take_id": tid})
        finally:
            liberar.set()

        self.assertTrue(wait_until(lambda: all(
            order["bstate"] == "terminal" for order in self.take_orders("take.go")), 3))
        backend = self.take()
        print("segundo POST:", (segundo[0], segundo[1].get("code")), "órdenes GO:", len(self.take_orders("take.go")),
              "backend:", (backend["state"], backend["reason"]),
              "mod:", self.fake.take.state()["state"])
        self.assertEqual((segundo[0], segundo[1].get("code")), (409, "take_state"))
        self.assertEqual(len(self.take_orders("take.go")), 1)
        self.assertEqual(backend["state"], "rodando")
        self.assertIsNone(backend["reason"])
        self.assertEqual(self.fake.take.state()["state"], "rodando")


if __name__ == "__main__":
    unittest.main()
