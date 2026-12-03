"""Demuestra con el planificador de producto que F3 admite una escena con 9 actores."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from app.tests.test_actor_photo_cap import _actor, _doc, _validate


class TopeQ4(unittest.TestCase):
    def test_nueve_actores_en_una_escena_valida(self):
        actors = [_actor(i, 0) for i in range(1, 10)]
        result = _validate(_doc(actors))
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["actor_orders"]), 9)
        generations = {(args["doc_id"], args["rev"], args["hash"]) for args in result["actor_orders"]}
        self.assertEqual(len(generations), 1)
        print("F3 valida la escena y genera", len(result["actor_orders"]),
              "órdenes de actor.")


if __name__ == "__main__":
    unittest.main()


