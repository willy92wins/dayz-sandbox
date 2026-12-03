"""Backend real + falso con TAKE_READY en una cola independiente de la respuesta HTTP."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.tests.test_f5_take import TakeBase


class ReadyTardio(TakeBase):
    def test_ready_llega_despues_del_primer_arm(self):
        execute = self.fake.take.execute
        ready_retenido = []
        instantes_arm = []

        def ejecutar(role, verb, args):
            if verb == "take.cam_load":
                resultado = execute(role, verb, args)
                if resultado[0] == "done":
                    with self.fake.take._lock:
                        ready_retenido.append(self.fake.take.loaded)
                        self.fake.take.loaded = None
                return resultado
            if verb == "take.arm":
                instantes_arm.append(time.monotonic())
                resultado = execute(role, verb, args)
                if resultado[:2] == ("rejected", "cam_not_ready"):
                    with self.fake.take._lock:
                        self.fake.take.loaded = ready_retenido.pop()
                return resultado
            return execute(role, verb, args)

        self.fake.take.execute = ejecutar
        self.assertEqual(self.prepare()[0], 200)
        toma = self.wait_state("armada")
        print("READY entregado después del primer ARM:",
              "órdenes ARM", len(self.take_orders("take.arm")),
              "backend", (toma["state"], toma["reason"]),
              "mod", self.fake.take.state()["state"])
        self.assertIsNone(toma["reason"])
        self.assertEqual(self.fake.take.state()["state"], "armada")
        self.assertEqual(len(self.take_orders("take.arm")), 2)
        self.assertEqual(len(instantes_arm), 2)
        self.assertGreaterEqual(instantes_arm[1] - instantes_arm[0], 0.250)


if __name__ == "__main__":
    unittest.main()
