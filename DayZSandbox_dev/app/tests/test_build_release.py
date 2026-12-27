"""Empaquetado de la release (tools/build_release.py) sobre un repo de mentira."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "build_release.py"
VERSION = "9.8.7"
TOP = "DayZSandbox-" + VERSION + "/"


def put(path, data=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


class BuildRelease(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name) / "con espacio ñ"
        self.repo = self.tmp / "repo"
        self.dev = self.repo / "DayZSandbox_dev"
        self.mods = self.tmp / "mods"
        self.out = self.tmp / "out"
        put(self.repo / "LICENSE", "MIT de prueba\n")
        put(self.repo / "README.md", "hola\n")
        put(self.repo / "CHANGELOG.md", "cambios\n")
        put(self.repo / ".gitignore", "node_modules/\ndist/\n__pycache__/\n")
        d = self.dev
        put(d / "app/__init__.py")
        put(d / "app/version.py", 'VERSION = "%s"\n' % VERSION)
        for rel in ("backend/server.py", "launcher/studio.py", "mcp/facade.py", "tools/peer_config.py",
                    "tests/test_x.py"):
            put(d / "app" / rel, "# %s\n" % rel)
        put(d / "app/mcp/CO-10.md", "nota interna\n")
        put(d / "app/web/src/App.tsx", "fuente\n")
        put(d / "app/web/package.json", "{}\n")
        put(d / "app/web/package-lock.json", json.dumps({"lockfileVersion": 3, "packages": {
            "": {"name": "web"},
            "node_modules/bueno": {"version": "1.2.3", "license": "MIT"},
            "node_modules/@org/otro": {"version": "4.5.6", "license": "ISC"},
            "node_modules/solo-dev": {"version": "7.0.0", "license": "MIT", "dev": True}}}))
        for rel in ("catalog-m1.json", "escena-basica-cine.json", "escena-trailer.json", "primera-escena.json", "escena-f2p-2.json"):
            put(d / "fixtures" / rel, "{}\n")
        put(d / "schemas/scene.schema.json", "{}\n")
        put(d / "tools/mapa_satelite.py", "# mapa\n")
        put(d / "tools/verificar_mapa.py", "# interno\n")
        put(d / "bugs.md", "interno\n")
        # Ignorados por git, como en el repo de verdad.
        put(d / "app/web/dist/index.html", "<html></html>")
        put(d / "app/web/dist/assets/a.js", "1")
        put(d / "app/web/node_modules/bueno/LICENSE", "Texto de licencia de bueno")
        put(d / "app/web/node_modules/@org/otro/license.md", "Texto de licencia de otro")
        put(d / "app/backend/__pycache__/server.pyc", b"\0")
        put(self.mods / "@DayZSandbox/Addons/DayZSandbox.pbo", b"\0PBO-1")
        put(self.mods / "@DayZSandbox_Expansion/Addons/DayZSandbox_Expansion.pbo", b"\0PBO-2")
        self.git("init", "-q")
        self.commit()

    def git(self, *args):
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                               "-c", "core.autocrlf=false", "-C", str(self.repo), *args],
                              check=True, capture_output=True, text=True, env=env).stdout.strip()

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "x")

    def run_it(self, *extra, out=None):
        return subprocess.run([sys.executable, str(SCRIPT), "--root", str(self.repo), "--mods", str(self.mods),
                               "--out", str(out or self.out), *extra], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"))

    def build(self, *extra, out=None):
        r = self.run_it(*extra, out=out)
        self.assertEqual(r.returncode, 0, r.stderr)
        z = zipfile.ZipFile((out or self.out) / ("DayZSandbox-%s.zip" % VERSION))
        self.addCleanup(z.close)
        return z

    def refused(self, *extra):
        r = self.run_it(*extra)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertTrue(r.stderr.strip())
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(list(self.out.glob("*.zip")) if self.out.exists() else [])
        return r.stderr

    def test_contents_are_exact(self):
        want = {"LICENSE", "README.md", "CHANGELOG.md", "THIRD_PARTY_NOTICES.txt", "release.json",
                "Start DayZ Sandbox.cmd", "Open trailer scene.cmd", "Check setup.cmd", "Connect AI.cmd",
                "app/__init__.py", "app/version.py", "app/backend/server.py", "app/launcher/studio.py",
                "app/mcp/facade.py", "app/tools/peer_config.py", "app/web/dist/index.html",
                "app/web/dist/assets/a.js", "fixtures/catalog-m1.json", "fixtures/escena-basica-cine.json",
                "fixtures/escena-trailer.json", "fixtures/primera-escena.json", "schemas/scene.schema.json", "tools/mapa_satelite.py",
                "mod/@DayZSandbox/addons/DayZSandbox.pbo",
                "mod/@DayZSandbox_Expansion/addons/DayZSandbox_Expansion.pbo"}
        z = self.build()
        self.assertEqual(set(z.namelist()), {TOP + n for n in want})
        self.assertEqual(z.read(TOP + "mod/@DayZSandbox/addons/DayZSandbox.pbo"), b"\0PBO-1")

    def test_manifest_matches_every_file(self):
        z = self.build()
        m = json.loads(z.read(TOP + "release.json"))
        self.assertEqual((m["version"], m["commit"]), (VERSION, self.git("rev-parse", "HEAD")))
        got = {n[len(TOP):]: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()
               if n != TOP + "release.json"}
        self.assertEqual(m["files"], got)

    def test_checksum_file_and_reproducible(self):
        self.build()
        self.build(out=self.tmp / "out2")
        name = "DayZSandbox-%s.zip" % VERSION
        a, b = (self.out / name).read_bytes(), (self.tmp / "out2" / name).read_bytes()
        self.assertEqual(a, b)
        self.assertEqual((self.out / (name + ".sha256")).read_text(encoding="ascii"),
                         "%s  %s\n" % (hashlib.sha256(a).hexdigest(), name))

    def test_notices_cover_shipped_packages_only(self):
        text = self.build().read(TOP + "THIRD_PARTY_NOTICES.txt").decode("utf-8")
        for s in ("bueno 1.2.3", "Texto de licencia de bueno", "@org/otro 4.5.6", "Texto de licencia de otro"):
            self.assertIn(s, text)
        self.assertNotIn("solo-dev", text)

    def test_signatures_and_public_keys_travel(self):
        put(self.mods / "@DayZSandbox/Addons/DayZSandbox.pbo.k.bisign", b"s")
        put(self.mods / "@DayZSandbox/Keys/k.bikey", b"p")
        names = self.build().namelist()
        self.assertIn(TOP + "mod/@DayZSandbox/addons/DayZSandbox.pbo.k.bisign", names)
        self.assertIn(TOP + "mod/@DayZSandbox/keys/k.bikey", names)

    def test_private_key_is_never_packed(self):
        put(self.mods / "@DayZSandbox/Keys/k.BiPrivateKey", b"p")
        self.assertIn("biprivatekey", self.refused().lower())

    def test_dirty_or_untracked_repo_is_refused(self):
        put(self.dev / "app/backend/nuevo.py", "x")
        self.refused()
        self.commit()
        put(self.dev / "app/backend/server.py", "cambiado")
        self.refused()

    def test_missing_pieces_are_refused(self):
        for victim in (self.dev / "app/web/dist/index.html", self.mods / "@DayZSandbox/Addons/DayZSandbox.pbo",
                       self.mods / "@DayZSandbox_Expansion/Addons/DayZSandbox_Expansion.pbo"):
            data = victim.read_bytes()
            victim.unlink()
            self.assertIn(victim.name, self.refused())
            victim.write_bytes(data)

    def test_missing_source_is_refused(self):
        for rel in ("LICENSE", "DayZSandbox_dev/fixtures/primera-escena.json"):
            (self.repo / rel).unlink()
            self.commit()
            self.assertIn(Path(rel).name, self.refused())
            put(self.repo / rel, "{}")
            self.commit()

    def test_other_mods_next_to_ours_are_not_packed(self):
        put(self.mods / "@DeOtro/Addons/ajeno.pbo", b"x")
        self.assertFalse([n for n in self.build().namelist() if "DeOtro" in n])

    @unittest.skipUnless(sys.platform == "win32", "cmd.exe")
    def test_cmd_files_with_embedded_python_and_without_any(self):
        z = self.build()
        base = self.tmp / "carpeta con espacios" / TOP
        z.extractall(base.parent)
        cmd = 'cmd /d /s /c ""%s""' % (base / "Check setup.cmd")
        system = os.path.join(os.environ["SystemRoot"], "System32")
        r = subprocess.run(cmd, cwd=base, input="\n", capture_output=True, text=True, errors="replace",
                           timeout=60, env=dict(os.environ, PATH=system))
        self.assertEqual(r.returncode, 9)
        self.assertIn("Python 3.10 or later was not found", r.stdout)
        self.assertIn("pause", (base / "Check setup.cmd").read_text().split("Python incluido")[1].split("exit")[0])
        # Un ejecutable cualquiera hace de Python incluido: basta con ver que arranca desde esa ruta.
        put(base / "python/python.exe", Path(system, "where.exe").read_bytes())
        r = subprocess.run(cmd, cwd=base, input="\n", capture_output=True, text=True, errors="replace",
                           timeout=60, env=dict(os.environ, PATH=system))
        self.assertNotIn("Python 3 was not found", r.stdout)
        self.assertNotIn("carpeta", r.stderr)
        self.assertNotEqual(r.returncode, 9009)

    @unittest.skipUnless(sys.platform == "win32", "cmd.exe")
    def test_cmd_files_ignore_a_python_alias_that_does_not_answer(self):
        z = self.build()
        base = self.tmp / "carpeta con espacios" / TOP
        z.extractall(base.parent)
        cmd = 'cmd /d /s /c ""%s""' % (base / "Check setup.cmd")
        system = os.path.join(os.environ["SystemRoot"], "System32")
        for name in ("py.cmd", "python.cmd"):
            stubs = self.tmp / ("stub-" + name)
            put(stubs / name, "@echo off\r\nexit /b 9009\r\n")
            r = subprocess.run(cmd, cwd=base, input="\n", capture_output=True, text=True, errors="replace",
                               timeout=60, env=dict(os.environ, PATH=system + os.pathsep + str(stubs)))
            self.assertEqual(r.returncode, 9, (name, r.stdout, r.stderr))
            self.assertIn("Python 3.10 or later was not found", r.stdout, name)

    def test_license_text_must_exist(self):
        (self.dev / "app/web/node_modules/bueno/LICENSE").unlink()
        self.assertIn("bueno", self.refused())

    def test_personal_paths_are_refused_even_inside_a_pbo(self):
        for path, data in ((self.dev / "app/web/dist/assets/a.js", b'x="C:' + b'\\\\Users\\\\alguien\\\\x"'),
                           (self.mods / "@DayZSandbox/Addons/DayZSandbox.pbo", b"\0c:" + b"/users/alguien/x\0")):
            old = path.read_bytes()
            path.write_bytes(data)
            self.assertIn(path.name, self.refused())
            path.write_bytes(old)

    def test_existing_zip_is_not_overwritten(self):
        self.build()
        before = (self.out / ("DayZSandbox-%s.zip" % VERSION)).read_bytes()
        r = self.run_it()
        self.assertEqual(r.returncode, 2)
        self.assertEqual((self.out / ("DayZSandbox-%s.zip" % VERSION)).read_bytes(), before)

    def test_embedded_python_is_added(self):
        embed = self.tmp / "python-embed.zip"
        with zipfile.ZipFile(embed, "w") as z:
            z.writestr("python.exe", b"MZ")
            z.writestr("LICENSE.txt", "PSF")
        z = self.build("--python-embed", str(embed))
        self.assertEqual(z.read(TOP + "python/python.exe"), b"MZ")
        self.assertIn(TOP + "python/LICENSE.txt", z.namelist())

    def test_embedded_python_needs_python_exe_at_top(self):
        for name in ("Lib/python.exe", "python3.exe"):
            embed = self.tmp / "python-embed.zip"
            with zipfile.ZipFile(embed, "w") as z:
                z.writestr(name, b"MZ")
            self.assertIn("python.exe", self.refused("--python-embed", str(embed)))

    def test_cmd_files_ask_for_python_3_10_or_later_and_call_the_launcher(self):
        z = self.build()
        for name in ("Start DayZ Sandbox.cmd", "Check setup.cmd"):
            text = z.read(TOP + name).decode("ascii")
            self.assertIn("sys.version_info >= (3, 10)", text, name)
            # call: si py/python es un shim .cmd, sin el no se vuelve a set RC ni al pause.
            self.assertIn("call %PY% ", text, name)
            self.assertNotIn("\n%PY% ", text.replace("\r\n", "\n"), name)

    @unittest.skipUnless(sys.platform == "win32", "cmd.exe")
    def test_cmd_files_return_after_a_python_shim(self):
        put(self.dev / "app/launcher/studio.py", "import sys\nprint('ARGS', sys.argv[1:])\nsys.exit(3)\n")
        self.commit()
        z = self.build()
        base = self.tmp / "carpeta con espacios" / TOP
        z.extractall(base.parent)
        shim = self.tmp / "shim"
        put(shim / "python.cmd", '@echo off\r\n"%s" %%*\r\nexit /b %%ERRORLEVEL%%\r\n' % sys.executable)
        system = os.path.join(os.environ["SystemRoot"], "System32")
        env = dict(os.environ, PATH=system + os.pathsep + str(shim))
        r = subprocess.run('cmd /d /s /c ""%s"' % (base / "Start DayZ Sandbox.cmd"), cwd=base, input="\n",
                           capture_output=True, text=True, errors="replace", timeout=60, env=env)
        lines = [line for line in r.stdout.splitlines() if line.strip()]
        self.assertIn("ARGS ['start']", lines, r.stdout)
        self.assertGreater(len(lines), 1, r.stdout)  # volvió a set RC y al pause, que se ve en stdout
        self.assertEqual(r.returncode, 3)

    def test_embedded_python_with_directory_entries_is_added(self):
        embed = self.tmp / "python-embed.zip"
        with zipfile.ZipFile(embed, "w") as z:
            z.writestr("python.exe", b"MZ")
            z.writestr("Lib/", b"")
            z.writestr("Lib/os.py", b"# os\n")
        z = self.build("--python-embed", str(embed))
        names = z.namelist()
        self.assertIn(TOP + "python/python.exe", names)
        self.assertIn(TOP + "python/Lib/os.py", names)
        self.assertNotIn(TOP + "python/Lib/", names)

    def test_embedded_python_cannot_escape_its_folder(self):
        for bad in ("../fuera.txt", "/abs.txt", "C:/x.txt", "a/../../b.txt"):
            embed = self.tmp / "malo.zip"
            with zipfile.ZipFile(embed, "w") as z:
                z.writestr("python.exe", b"MZ")
                z.writestr(bad, b"x")
            self.refused("--python-embed", str(embed))

    @unittest.skipUnless(sys.platform == "win32", "cmd.exe")
    def test_cmd_files_run_the_launcher_from_a_path_with_spaces(self):
        put(self.dev / "app/launcher/studio.py", "import sys\nprint('ARGS', sys.argv[1:])\nsys.exit(3)\n")
        self.commit()
        z = self.build()
        z.extractall(self.tmp / "instalado aqui")
        base = self.tmp / "instalado aqui" / TOP
        for name, arg in (("Start DayZ Sandbox.cmd", "start"), ("Open trailer scene.cmd", "start --example trailer"),
                          ("Check setup.cmd", "doctor")):
            self.assertIn(b"\r\n", z.read(TOP + name))
            r = subprocess.run('cmd /d /s /c ""%s""' % (base / name), cwd=self.tmp, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, errors="replace", timeout=60)
            self.assertIn("ARGS %r" % arg.split(), r.stdout, r.stderr)
            self.assertEqual(r.returncode, 3)


if __name__ == "__main__":
    unittest.main()
