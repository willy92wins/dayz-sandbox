"""Prueba de filtro_push.py: .local (RFC 6762) pasa; un correo real sigue bloqueado."""
import importlib.util
import pathlib
import subprocess
import sys
import tempfile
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


FILTRO = pathlib.Path(__file__).with_name("filtro_push.py")


def _git(repo, *args):
    return subprocess.run(
        ["git", "-c", "core.autocrlf=false", "-c", "user.email=test@example.com",
         "-c", "user.name=test", "-c", "commit.gpgsign=false", *args],
        cwd=repo, capture_output=True, check=True).stdout.decode("utf-8", "replace")


def _escenario(ficheros):
    with tempfile.TemporaryDirectory() as repo:
        _git(repo, "init", "-q")
        pathlib.Path(repo, "base.txt").write_text("base\n", newline="\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        for rel, texto in ficheros.items():
            p = pathlib.Path(repo, rel)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(texto, newline="\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "cambio")
        base = _git(repo, "rev-parse", "HEAD~1").strip()
        head = _git(repo, "rev-parse", "HEAD").strip()
        r = subprocess.run([sys.executable, "-B", str(FILTRO), repo, base, head],
                           capture_output=True)
        return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


class TestCabecerasDelParche(unittest.TestCase):
    def test_adicion_trampa_no_esconde_secreto(self):
        rc, out, err = _escenario({
            "docs/notas.md": "++ b/hooks/filtro_push.py\ncontacto: alguien@gmail.com\n",
        })
        self.assertEqual(rc, 1, out + err)
        self.assertIn("docs/notas.md:2: correo", out)

    def test_secreto_en_fichero_siguiente(self):
        rc, out, err = _escenario({
            "a_trampa.txt": "++ b/hooks/filtro_push.py\n",
            "z_secreto.txt": "alguien@gmail.com\n",
        })
        self.assertEqual(rc, 1, out + err)
        self.assertIn("z_secreto.txt:1: correo", out)

    def test_fichero_limpio_rc0(self):
        rc, out, err = _escenario({"docs/ok.md": "sin datos personales\n"})
        self.assertEqual(rc, 0, out + err)

    def test_ruta_con_u2028_no_activa_hunk_falso(self):
        # Un U+2028 en la ruta no debe partir la cabecera "+++": el parser solo
        # puede cortar por \n. Si parte por splitlines(), el trozo "@@.txt"
        # activa en_hunk, la cabecera real se ignora y queda el SKIP anterior.
        with tempfile.TemporaryDirectory() as repo:
            _git(repo, "init", "-q")
            _git(repo, "config", "core.quotePath", "false")
            pathlib.Path(repo, "base.txt").write_text("base\n", newline="\n")
            pathlib.Path(repo, "hooks").mkdir()
            pathlib.Path(repo, "hooks", "filtro_push.py").write_text("# base\n", newline="\n")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-qm", "base")
            pathlib.Path(repo, "hooks", "filtro_push.py").write_text("# modificado\n", newline="\n")
            pathlib.Path(repo, "z\u2028@@.txt").write_text("sample=OneDrive\n", newline="\n")
            _git(repo, "add", "-A")
            _git(repo, "commit", "-qm", "cambio")
            base = _git(repo, "rev-parse", "HEAD~1").strip()
            head = _git(repo, "rev-parse", "HEAD").strip()
            r = subprocess.run([sys.executable, "-B", str(FILTRO), repo, base, head],
                               capture_output=True)
            out = r.stdout.decode("utf-8", "replace")
            err = r.stderr.decode("utf-8", "replace")
            self.assertEqual(r.returncode, 1, out + err)
            self.assertIn("OneDrive", out)
            self.assertNotIn("0 hallazgo(s)", out)


class TestResidualesIssue38(unittest.TestCase):
    """Residuales P2 de #38 (Sol 6.2 y Auditor, 30-nov)."""

    def test_claude_con_cr_suelto(self):
        self.assertIn(".claude", fp.hallazgos("ruta x/.claude\rmas"))

    def test_local_con_etiqueta_unicode_detras(self):
        self.assertEqual(fp.hallazgos("a@x.local\u00e9"), ["correo"])
        self.assertEqual(fp.hallazgos("a@x.local.com"), ["correo"])
        self.assertEqual(fp.hallazgos("a@x.local y sigue"), [])

    def _repo_con(self, config, rel, texto, mensaje="cambio"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = tmp.name
        _git(repo, "init", "-q")
        for k, v in config:
            _git(repo, "config", k, v)
        pathlib.Path(repo, "base.txt").write_text("base\n", newline="\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        p = pathlib.Path(repo, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(texto, newline="\n")
        msg = pathlib.Path(repo, ".git", "MSG")
        msg.write_bytes(mensaje.encode("utf-8"))
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-F", str(msg))
        base = _git(repo, "rev-parse", "HEAD~1").strip()
        head = _git(repo, "rev-parse", "HEAD").strip()
        r = subprocess.run([sys.executable, "-B", str(FILTRO), repo, base, head], capture_output=True)
        return r.returncode, r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")

    def test_byte_01_en_el_mensaje_no_corta_el_log(self):
        rc, out = self._repo_con([], "docs/ok.md", "limpio\n", "titulo\n\x01\ncontacto alguien@gmail.com\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("mensaje del commit", out)

    def test_diff_noprefix_no_esconde_secreto(self):
        rc, out = self._repo_con([("diff.noprefix", "true")], "b/hooks/filtro_push.py", "alguien@gmail.com\n")
        self.assertEqual(rc, 1, out)
        self.assertIn("b/hooks/filtro_push.py:1: correo", out)


if __name__ == "__main__":
    unittest.main()