"""Prueba del contrato booleano del validador con entradas JSON válidas."""
from pathlib import Path
import json
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "repo" / "DayZSandbox_dev"))
from app.backend.take_skew import valid_skew_read
from app.tests.test_f5_take import _skew


class SkewForma(unittest.TestCase):
    def test_tipo_invalido_devuelve_false(self):
        for kind in ([], {}, 1, None):
            with self.subTest(kind=kind):
                read = {"skew": dict(_skew(), take_id="tk-test")}
                read["skew"]["actors"][0]["kind"] = kind
                self.assertIs(valid_skew_read(json.loads(json.dumps(read))), False)

    def test_take_id_sin_representacion_utf8_devuelve_false(self):
        read = {"skew": dict(_skew(), take_id=chr(0xD800))}
        self.assertIs(valid_skew_read(json.loads(json.dumps(read))), False)

    def test_lectura_valida_devuelve_true(self):
        self.assertIs(valid_skew_read({"skew": dict(_skew(), take_id="tk-test")}), True)


if __name__ == "__main__":
    unittest.main()
