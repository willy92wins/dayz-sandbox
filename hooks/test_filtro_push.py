"""Prueba de filtro_push.py: .local (RFC 6762) pasa; un correo real sigue bloqueado."""
import importlib.util
import pathlib
import unittest

spec = importlib.util.spec_from_file_location("filtro_push", pathlib.Path(__file__).with_name("filtro_push.py"))
fp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fp)


class TestReservados(unittest.TestCase):
    def test_local_pasa(self):
        self.assertEqual(fp.hallazgos('config("user.email", "qa@example.local")'), [])
        self.assertEqual(fp.hallazgos("a@host.local"), [])

    def test_correo_real_sigue_bloqueado(self):
        for c in ("alguien@gmail.com", "x@msn.com", "y@hotmail.es", "z@empresa.local.com"):
            self.assertEqual(fp.hallazgos(c), ["correo"], c)

    def test_reservados_previos_y_noreply(self):
        for c in ("a@example.com", "a@x.invalid", "a@x.test", "noreply@anthropic.com",
                  "1+u@users.noreply.github.com"):
            self.assertEqual(fp.hallazgos(c), [], c)

    def test_otros_patrones_intactos(self):
        self.assertIn("ruta de usuario", fp.hallazgos("C:\\Users\\alguien\\x"))
        self.assertIn("OneDrive", fp.hallazgos("OneDrive"))


if __name__ == "__main__":
    unittest.main()