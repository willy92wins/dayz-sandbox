"""Desde DayZSandbox_dev: python -B ../../repro/skew_tardio.py -v."""
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.tests.test_f5_take import SkewBase


class SkewTardio(SkewBase):
    def test_tres_lecturas_validas_incluyen_la_tardia(self):
        primera = self.armed()
        entro = threading.Event()
        liberar = threading.Event()
        ejecutar = self.fake.take.execute

        def retener(role, verb, args):
            resultado = ejecutar(role, verb, args)
            if verb == "take.skew" and args["take_id"] == primera:
                entro.set()
                if not liberar.wait(3):
                    raise RuntimeError("no se libero la respuesta retenida")
            return resultado

        self.fake.take.execute = retener
        self.assertEqual(self.post("/api/take/go", {"take_id": primera})[0], 200)
        try:
            self.assertTrue(entro.wait(5), "el mod falso no leyó take.skew")
            self.assertIsNone(self.wait_state("terminada")["desfase"])
            status, segunda = self.prepare()
            self.assertEqual(status, 200, segunda)
        finally:
            liberar.set()

        self.wait_state("armada")
        self.assertEqual(self.post("/api/take/go", segunda)[0], 200)
        self.wait_take(lambda t: t["desfase"] is not None, "desfase segunda")
        tercera = self.full_take()
        ordenes = self.take_orders("take.skew")
        print("skew terminales:", [(o["args"]["take_id"], o["bstate"]) for o in ordenes],
              "muestras guardadas:", len(self.env.backend.take_live._skew_history),
              "variación tercera:", tercera["variacion"])
        self.assertEqual([o["bstate"] for o in ordenes], ["terminal"] * 3)
        self.assertIsNotNone(tercera["variacion"], "se perdió la primera lectura válida")
        self.assertEqual(tercera["variacion"]["tomas"], 3)
        historial = self.env.backend.take_live._skew_history
        self.assertEqual([h["take_id"] for h in historial], [primera, segunda["take_id"], tercera["take_id"]])


if __name__ == "__main__":
    unittest.main()
