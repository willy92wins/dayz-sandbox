"""Lanzador (app/launcher/studio.py): diagnóstico, preparación y arranque con un Steam falso."""
import argparse
import contextlib
import http.server
import io
import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from app.backend.validate import validate
from app.launcher import studio

ROOT = Path(__file__).resolve().parents[2]
RUNNING = {"steam.exe"}


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def touch(path, text=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        # Con espacios y tilde, como en un Windows real. La raíz se resuelve como las rutas del
        # lanzador: en la CI TEMP es un nombre corto 8.3 (RUNNER~1) y studio.Paths devuelve el largo.
        self.tmp = Path(tmp.name) / "Mi usuario ñ"
        self.tmp.mkdir(parents=True, exist_ok=True)
        self.tmp = self.tmp.resolve()
        self.steam = self.tmp / "Steam"
        self.lib = self.tmp / "Otra biblioteca"
        self.home = self.tmp / "estudio"
        self.mods = self.tmp / "mod"
        path = str(self.lib).replace("\\", "\\\\")
        touch(self.steam / "steamapps/libraryfolders.vdf",
              '"libraryfolders"\n{\n\t"1"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n' % path)
        for exe in ("DayZ_x64.exe", "DayZDiag_x64.exe", "DayZ_BE.exe"):
            touch(self.lib / "steamapps/common/DayZ" / exe)
        self.server = self.steam / "steamapps/common/DayZServer"
        touch(self.server / "DayZServer_x64.exe")
        touch(self.server / "mpmissions" / studio.MISSION / "init.c", "void main() {}")
        touch(self.server / "mpmissions" / studio.MISSION / "storage_1/players.db", "ajeno")
        self.build_id("100")
        touch(self.mods / "@DayZSandbox/addons/DayZSandbox.pbo")
        patcher = mock.patch.object(studio, "build_map", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(setattr, studio, "LANG", 0)

    def build_id(self, value):
        touch(self.steam / "steamapps/appmanifest_223350.acf", '"AppState"\n{\n\t"buildid"\t\t"%s"\n}\n' % value)

    def add_expansion(self):
        for wid, _name in studio.EXPANSION:
            touch(self.lib / "steamapps/workshop/content/221100" / wid / "addons/x.pbo")
        touch(self.mods / "@DayZSandbox_Expansion/addons/DayZSandbox_Expansion.pbo")

    def args(self, **kw):
        base = dict(home=str(self.home), build="diag", dayz=None, server=None, steam=str(self.steam),
                    mods=str(self.mods), port=2302, no_browser=True, no_game=False, dry_run=False, example=None)
        return argparse.Namespace(**{**base, **kw})

    def paths(self, **kw):
        return studio.Paths(self.args(**kw))

    def levels(self, **kw):
        images = kw.pop("images", RUNNING)
        a = self.args(**kw)
        with mock.patch.object(studio, "port_free", return_value=True):
            return {r[0]: r[1] for r in studio.check(studio.Paths(a), a, images=images)}


class Doctor(Base):
    def test_finds_everything_across_libraries(self):
        p = self.paths()
        self.assertEqual(p.client, self.lib / "steamapps/common/DayZ")
        self.assertEqual(p.server, self.server)
        lv = self.levels()
        for cid in ("dayz", "server", "mod", "steam", "game", "ports"):
            self.assertEqual(lv[cid], "ok", cid)
        self.assertEqual(lv["actors"], "warn")  # sin Expansion se avisa, no se bloquea
        self.assertEqual(lv["home"], "warn")  # start lo prepara solo

    def test_reports_each_missing_piece(self):
        (self.server / "mpmissions" / studio.MISSION / "init.c").unlink()
        (self.mods / "@DayZSandbox/addons/DayZSandbox.pbo").unlink()
        (self.lib / "steamapps/common/DayZ/DayZDiag_x64.exe").unlink()
        lv = self.levels(images={"dayz_x64.exe"})
        for cid in ("server", "mod", "exe", "steam", "game"):
            self.assertEqual(lv[cid], "fail", cid)

    def test_every_failure_says_how_to_fix_it(self):
        a = self.args(steam=str(self.tmp / "nada"), mods=str(self.tmp / "nada"))
        for lang in (0, 1):
            studio.LANG = lang
            for cid, level, msg, fix in studio.check(studio.Paths(a), a, images=set()):
                self.assertTrue(msg, cid)
                if level != "ok":
                    self.assertTrue(fix, cid)

    def test_doctor_writes_nothing(self):
        before = sorted(self.tmp.rglob("*"))
        with contextlib.redirect_stdout(io.StringIO()):
            studio.main(["doctor", "--home", str(self.home), "--steam", str(self.steam),
                         "--mods", str(self.mods)])
        self.assertEqual(sorted(self.tmp.rglob("*")), before)

    @unittest.skipUnless(sys.platform == "win32", "API de Windows")
    def test_running_images_sees_this_process(self):
        self.assertIn(Path(sys._base_executable).name.lower(), studio.running_images())

    def test_relative_paths_from_the_command_line_are_made_absolute(self):
        # --mods ../mods y compañía: el juego arranca con cwd en su propia carpeta y -mod= es relativo a ella.
        here = os.getcwd()
        try:
            os.chdir(self.tmp)
            p = studio.Paths(self.args(steam="Steam", dayz="Otra biblioteca/steamapps/common/DayZ",
                                       server="Steam/steamapps/common/DayZServer", mods="mod", home="estudio"))
        finally:
            os.chdir(here)
        self.assertEqual(p.mods, (self.tmp / "mod").resolve())
        self.assertEqual(p.client, (self.tmp / "Otra biblioteca/steamapps/common/DayZ").resolve())
        self.assertEqual(p.server, (self.tmp / "Steam/steamapps/common/DayZServer").resolve())
        self.assertEqual(p.home, (self.tmp / "estudio").resolve())
        self.assertTrue(p.server_manifest.is_file())  # --steam relativo también
        for mod in p.mod_list().split(";"):
            self.assertTrue(Path(mod).is_absolute(), mod)

    def test_busy_port_is_detected(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            self.assertFalse(studio.port_free(s.getsockname()[1]))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("0.0.0.0", 0))
            port = s.getsockname()[1]
            self.assertFalse(studio.port_free(port, udp=True))
        self.assertTrue(studio.port_free(port, udp=True))

    @unittest.skipUnless(sys.platform == "win32", "firewall de Windows")
    def test_checking_a_udp_port_opens_no_socket(self):
        # Abrir un UDP en todas las redes hace que Windows pregunte por el Python del ZIP la primera vez.
        with mock.patch.object(studio.socket, "socket", side_effect=AssertionError("abre un socket")):
            studio.port_free(2302, udp=True)


class Setup(Base):
    def run_setup(self, **kw):
        p = self.paths(**kw)
        studio.setup(p, say=lambda _m: None)
        return p

    def test_creates_a_usable_home_without_touching_dayz(self):
        before = {f: f.read_bytes() for d in (self.steam, self.lib) for f in d.rglob("*") if f.is_file()}
        p = self.run_setup()
        cfg = json.loads(p.config.read_text(encoding="utf-8"))
        self.assertEqual((cfg["port"], cfg["bridge_port"]), (8785, 8786))  # 8765 es de dayz-mcp
        keys = [cfg[k] for k in ("human_key", "ai_key", "peer_key")]
        self.assertEqual(len(set(keys)), 3)
        for profile in (p.profile_server, p.profile_client):
            peer = json.loads((profile / "dsbx_peer.json").read_text(encoding="utf-8"))
            self.assertEqual(peer, {"url": "http://127.0.0.1:%d/" % cfg["bridge_port"], "key": cfg["peer_key"]})
        self.assertTrue((p.mission / "init.c").is_file())
        self.assertFalse((p.mission / "storage_1").exists())
        after = {f: f.read_bytes() for d in (self.steam, self.lib) for f in d.rglob("*") if f.is_file()}
        self.assertEqual(after, before)

    def test_setup_is_repeatable_and_keeps_keys_and_scene(self):
        p = self.run_setup()
        cfg, scene = p.config.read_bytes(), (self.home / "data/scene.json").read_bytes()
        password = json.loads((self.home / "studio.json").read_text())["server_password"]
        self.run_setup()
        self.assertEqual(p.config.read_bytes(), cfg)
        self.assertEqual((self.home / "data/scene.json").read_bytes(), scene)
        self.assertEqual(json.loads((self.home / "studio.json").read_text())["server_password"], password)

    def test_a_broken_backend_json_is_refused_and_never_overwritten(self):
        p = self.run_setup()
        before = {f: f.read_bytes() for f in self.home.rglob("*") if f.is_file()}
        good = p.config.read_bytes()
        for broken in (good.rstrip()[:-1] + b",}\n", b"[]\n", b""):
            p.config.write_bytes(broken)
            with self.assertRaises(studio.StudioError) as ctx:
                studio.setup(p, say=lambda _m: None)
            self.assertIn(str(p.config), str(ctx.exception))
            self.assertEqual(p.config.read_bytes(), broken)  # ni pisado ni rotado
            p.config.write_bytes(good)
        self.assertEqual({f: f.read_bytes() for f in self.home.rglob("*") if f.is_file()}, before)

    def test_a_broken_studio_json_is_refused_and_never_overwritten(self):
        # Mismo defecto que backend.json: un studio.json roto no debe regenerar server_password en silencio.
        p = self.run_setup()
        state = p.home / "studio.json"
        before = {f: f.read_bytes() for f in self.home.rglob("*") if f.is_file()}
        good = state.read_bytes()
        for broken in (good.rstrip()[:-1] + b",}\n", b"[]\n", b""):
            state.write_bytes(broken)
            with self.assertRaises(studio.StudioError) as ctx:
                studio.setup(p, say=lambda _m: None)
            self.assertIn(str(state), str(ctx.exception))
            self.assertEqual(state.read_bytes(), broken)  # ni pisado ni con otra clave
            state.write_bytes(good)
        self.assertEqual({f: f.read_bytes() for f in self.home.rglob("*") if f.is_file()}, before)

    def test_sample_scene_matches_what_can_be_applied(self):
        catalog = json.loads((ROOT / "fixtures/catalog-m1.json").read_text(encoding="utf-8"))
        self.run_setup()
        saved = json.loads((self.home / "data/scene.json").read_text(encoding="utf-8"))
        self.assertEqual(validate(saved["doc"], catalog), [])
        self.assertFalse([e for e in saved["doc"]["entities"] if e["kind"] == "actor"])

    def test_first_scene_with_expansion_shows_every_gesture_inside_the_take(self):
        catalog = json.loads((ROOT / "fixtures/catalog-m1.json").read_text(encoding="utf-8"))
        self.add_expansion()
        self.run_setup()
        doc = json.loads((self.home / "data/scene.json").read_text(encoding="utf-8"))["doc"]
        self.assertEqual(validate(doc, catalog), [])
        self.assertEqual({e["kind"] for e in doc["entities"]}, {"actor", "objeto"})
        take_s = doc["cameras"][0]["keys"][-1]["t"]
        for actor in [e for e in doc["entities"] if e["kind"] == "actor"]:
            path = [actor] + actor["marks"]
            walk = sum(math.dist((a["x"], a["z"]), (b["x"], b["z"])) for a, b in zip(path, path[1:]))
            for g in actor["gestures"]:
                # 1,4 m/s es andar despacio; el gesto dura unos 1,6 s (medido en partida)
                self.assertLess(g.get("t", walk / 1.4) + 1.6, take_s, actor["name"])

    def test_first_scene_speaks_the_language_of_the_launcher(self):
        for lang, name in ((0, "Your first scene"), (1, "Tu primera escena")):
            with mock.patch.object(studio, "LANG", lang):
                doc = studio.first_scene(True)
            self.assertEqual(doc["name"], name)
            self.assertTrue(all(isinstance(t["name"], str) for t in doc["entities"] + doc["cameras"]))

    def test_trailer_scene_opens_in_its_own_folder(self):
        catalog = json.loads((ROOT / "fixtures/catalog-m1.json").read_text(encoding="utf-8"))
        for actors, kinds in ((True, {"actor", "objeto", "infectado", "animal"}), (False, {"objeto", "infectado", "animal"})):
            doc = studio.example_scene("trailer", actors)
            self.assertEqual(validate(doc, catalog), [])
            self.assertEqual({e["kind"] for e in doc["entities"]}, kinds)
        plain, trailer = (self.paths(home=None, example=x).home for x in (None, "trailer"))
        self.assertEqual(trailer, plain.with_name(plain.name + "-trailer"))

    def test_the_guide_opens_with_the_scene_the_launcher_leaves(self):
        web = (ROOT / "app/web/src/GuideBar.tsx").read_text(encoding="utf-8")
        self.assertIn("FIRST_SCENE_ID = '%s'" % studio.first_scene(True)["doc_id"], web)

    def test_expansion_patrols_start_off_and_the_choice_is_kept(self):
        rel = "expansion/settings/AIPatrolSettings.json"
        self.assertFalse((self.run_setup().mission / rel).exists())  # sin Expansion no pinta nada
        self.add_expansion()
        f = self.run_setup().mission / rel
        self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["Enabled"], 0)
        touch(f, '{"Enabled": 1}')
        self.run_setup()
        self.assertEqual(json.loads(f.read_text(encoding="utf-8"))["Enabled"], 1)

    def test_a_server_update_refreshes_the_game_files_and_keeps_what_is_yours(self):
        src = self.server / "mpmissions" / studio.MISSION
        for rel in ("db/types.xml", "cfgweather.xml", "env/wolf_territories.xml"):
            touch(src / rel, "v100")
        self.add_expansion()
        p = self.run_setup()
        mine = {"storage_1/players.db": "mi partida", "expansion/settings/AIPatrolSettings.json": '{"Enabled": 1}',
                "otro_mod/ajustes.json": "mio"}
        for rel, text in mine.items():
            touch(p.mission / rel, text)
        touch(src / "db/types.xml", "v101")
        touch(src / "env/wolf_territories.xml", "v101")
        (src / "cfgweather.xml").unlink()
        self.run_setup()  # misma versión del servidor: no se rehace nada
        self.assertEqual((p.mission / "db/types.xml").read_text(), "v100")
        self.build_id("101")
        self.run_setup()
        self.assertEqual((p.mission / "db/types.xml").read_text(), "v101")
        self.assertEqual((p.mission / "env/wolf_territories.xml").read_text(), "v101")
        self.assertFalse((p.mission / "cfgweather.xml").exists())  # DayZ ya no lo trae
        self.assertEqual({rel: (p.mission / rel).read_text() for rel in mine}, mine)

    def test_an_update_cut_halfway_loses_nothing_and_is_finished_the_next_time(self):
        src = self.server / "mpmissions" / studio.MISSION
        for rel in ("db/types.xml", "cfgweather.xml"):
            touch(src / rel, "v100")
        p = self.run_setup()
        touch(p.mission / "storage_1/players.db", "mi partida")
        for rel in ("db/types.xml", "cfgweather.xml"):
            touch(src / rel, "v101")
        self.build_id("101")
        real, cuts = os.replace, 0
        for allowed in range(20):
            left = [allowed]

            def cut(a, b):
                if p.mission in Path(b).parents:
                    if not left[0]:
                        raise PermissionError("cortado")
                    left[0] -= 1
                real(a, b)

            with mock.patch.object(studio.os, "replace", cut):
                try:
                    studio.copy_mission(p)
                    break
                except PermissionError:
                    cuts += 1
            self.assertEqual((p.mission / "storage_1/players.db").read_text(), "mi partida")
            self.assertNotIn("101/", (p.mission / studio.MARKER).read_text())
        self.assertGreaterEqual(cuts, 4)  # types, weather, init.c y la marca
        self.assertEqual((p.mission / "db/types.xml").read_text(), "v101")
        self.assertEqual((p.mission / "cfgweather.xml").read_text(), "v101")
        self.assertEqual((p.mission / "init.c").read_text(encoding="utf-8"), studio.INIT_C)
        self.assertEqual((p.mission / "storage_1/players.db").read_text(), "mi partida")
        self.assertFalse(studio.copy_mission(p))

    def test_leftovers_of_other_mods_stay_out(self):
        src = self.server / "mpmissions" / studio.MISSION
        for rel in ("dayz_mcp.json", "init.c.bak", "expansion/x.json", "db/types.xml", "db/types.xml.bak",
                    "db/OtroMod.xml", "env/wolf_territories.xml", "areaflags.map", "mapgrouppos.xml",
                    "mapgroupcluster01.xml", "cfggameplay.json", "cfgweather.xml"):
            touch(src / rel, "x")
        touch(src / "init.c", "class DeOtroMod: MissionServer {}")
        touch(src / "cfgeconomycore.xml", '<economycore><classes><rootclass name="a"/></classes>\n<ce folder="otro">\n'
              '<file name="t.xml" type="types"/>\n</ce><ce folder="b"/></economycore>')
        p = self.run_setup()
        got = {f.relative_to(p.mission).as_posix() for f in p.mission.rglob("*") if f.is_file()}
        self.assertEqual(got, {studio.MARKER, "init.c", "db/types.xml", "env/wolf_territories.xml", "areaflags.map",
                               "mapgrouppos.xml", "mapgroupcluster01.xml", "cfggameplay.json", "cfgweather.xml",
                               "cfgeconomycore.xml"})
        self.assertEqual((p.mission / "init.c").read_text(encoding="utf-8"), studio.INIT_C)
        self.assertEqual((p.mission / "cfgeconomycore.xml").read_text(encoding="utf-8"),
                         '<economycore><classes><rootclass name="a"/></classes>\n</economycore>')

    def test_a_mission_folder_that_is_not_ours_is_never_replaced(self):
        touch(self.home / "mission" / studio.MISSION / "init.c", "de otro")
        with self.assertRaises(studio.StudioError):
            self.run_setup()
        self.assertEqual((self.home / "mission" / studio.MISSION / "init.c").read_text(), "de otro")

    def test_battleye_goes_before_missions_only_in_retail(self):
        text = self.run_setup(build="retail").server_cfg.read_text()
        self.assertLess(text.index("BattlEye = 1;"), text.index("class Missions"))
        self.assertNotIn("BattlEye", self.run_setup(build="diag").server_cfg.read_text())


class Commands(Base):
    def test_diag(self):
        p = self.paths()
        srv, cli = studio.server_command(p, 2302), studio.client_command(p, 2302, "pw")
        self.assertTrue(srv[0].endswith("DayZDiag_x64.exe") and srv[1] == "-server")
        self.assertIn("-mod=" + str(self.mods / "@DayZSandbox"), srv)
        self.assertEqual([a for a in srv if a.startswith("-mod=")], [a for a in cli if a.startswith("-mod=")])
        self.assertIn("-password=pw", cli)

    def test_retail_goes_through_battleye(self):
        p = self.paths(build="retail")
        self.assertTrue(studio.server_command(p, 2302)[0].endswith("DayZServer_x64.exe"))
        cli = studio.client_command(p, 2302, "pw")
        self.assertTrue(cli[0].endswith("DayZ_BE.exe"))
        self.assertEqual(cli[1:6], ["0", "1", "1", "-exe", "DayZ_x64.exe"])

    def test_expansion_loads_first_and_adapter_last(self):
        self.add_expansion()
        mods = self.paths().mod_list().split(";")
        self.assertEqual([Path(m).name for m in mods],
                         [w for w, _n in studio.EXPANSION] + ["@DayZSandbox", "@DayZSandbox_Expansion"])

    def test_start_prepares_the_home_the_first_time(self):
        with mock.patch.object(studio, "check", return_value=[("home", "warn", "m", "f")]), \
                mock.patch.object(studio, "setup") as setup, mock.patch.object(studio, "start", return_value=0):
            self.assertEqual(studio.main(["start", "--home", str(self.home), "--steam", str(self.steam)]), 0)
        self.assertIs(setup.call_args.kwargs["say"], print)

    def test_dry_run_never_prepares_the_home(self):
        rows = [("home", "warn", "m", "f")]  # --home sin preparar: first_time sería True
        with mock.patch.object(studio, "check", return_value=rows), \
                mock.patch.object(studio, "setup") as setup, mock.patch.object(studio, "start", return_value=0) as start:
            rc = studio.main(["start", "--home", str(self.home), "--steam", str(self.steam), "--dry-run"])
        self.assertEqual(rc, 0)
        setup.assert_not_called()
        start.assert_called_once()
        self.assertFalse(self.home.exists())

    def test_dry_run_hides_the_password(self):
        p = self.paths()
        studio.setup(p, say=lambda _m: None)
        password = json.loads((self.home / "studio.json").read_text())["server_password"]
        out = []
        self.assertEqual(studio.start(p, self.args(dry_run=True), say=out.append), 0)
        self.assertEqual(len(out), 2)
        self.assertNotIn(password, "\n".join(out))


class ApiCall(unittest.TestCase):
    def test_call_ignores_proxy_environment(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"ok": True, "path": self.path,
                                   "auth": self.headers.get("Authorization")}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, _format, *_args):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        cfg = {"port": srv.server_address[1], "human_key": "k-test"}
        proxy = "http://127.0.0.1:9"
        # Se conserva el resto del entorno: sin SYSTEMROOT, Windows no puede iniciar SSL.
        env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
        env.update({"HTTP_PROXY": proxy, "HTTPS_PROXY": proxy})
        with mock.patch.dict(os.environ, env, clear=True):
            got = studio.Api(cfg).call("GET", "/api/status")
        self.assertEqual(got, {"ok": True, "path": "/api/status", "auth": "Bearer k-test"})


class FakeProc:
    def __init__(self, pid=4242, done=False):
        self.pid = pid
        self.done = done

    def poll(self):
        return 0 if self.done else None

    def terminate(self):
        self.done = True

    def wait(self, timeout=None):
        if not self.done:
            raise subprocess.TimeoutExpired("fake", timeout or 0)
        return 0


class DiesAfter(FakeProc):
    """FakeProc que sigue vivo unas cuantas consultas a poll() y luego termina."""

    def __init__(self, polls, pid=1):
        super().__init__(pid)
        self.polls = polls

    def poll(self):
        self.polls -= 1
        return 0 if self.polls <= 0 else None


class CleanUp(Base):
    def test_close_politely_resends_wm_close_until_timeout(self):
        proc = FakeProc()
        calls, said = [], []
        with mock.patch.object(studio, "LANG", 0), \
                mock.patch.object(studio, "close_windows", side_effect=calls.append):
            studio.close_politely(proc, "X", said.append, seconds=1)
        self.assertGreaterEqual(len(calls), 2, calls)
        self.assertEqual(set(calls), {proc.pid})
        self.assertEqual(said, [studio.t("still_open", "X")])

    def test_start_reports_a_backend_that_dies_while_waiting_for_the_server(self):
        p = self.paths()
        touch(p.config, json.dumps({"port": free_port(), "bridge_port": free_port()}))
        studio.setup(p, say=lambda _m: None)
        backend, server = DiesAfter(4, 1), FakeProc(2)
        said = []

        class FlakyApi:
            def __init__(self, cfg):
                self.base = "http://127.0.0.1:%d" % cfg["port"]
                self.calls = 0

            def status(self):
                self.calls += 1
                return {"server": False} if self.calls == 1 else None  # el backend solo contesta al principio

        with mock.patch.object(studio, "Api", FlakyApi), \
                mock.patch.object(studio, "server_command", return_value=["fake-server"]), \
                mock.patch.object(studio, "client_command", return_value=["fake-client"]), \
                mock.patch.object(studio.subprocess, "Popen", side_effect=[backend, server]), \
                mock.patch.object(studio, "close_politely"), mock.patch.object(studio.time, "sleep"):
            t0 = time.monotonic()
            rc = studio.start(p, self.args(), say=said.append)
        self.assertEqual(rc, 1)
        self.assertLess(time.monotonic() - t0, 10)  # sin esperar los 300 s del servidor
        self.assertIn(studio.t("backend_down", p.backend_log), said)
        self.assertNotIn(studio.t("server_down", p.profile_server), said)

    def test_close_within_keeps_one_deadline_across_ctrl_c(self):
        now = [0.0]
        seen = []

        def fake_close(proc, name, say, seconds=60):
            seen.append(seconds)
            if len(seen) == 1:
                now[0] += 15
                raise KeyboardInterrupt

        with mock.patch.object(studio, "close_politely", side_effect=fake_close), \
                mock.patch.object(studio.time, "monotonic", side_effect=lambda: now[0]):
            studio.close_within(FakeProc(), "X", lambda _m: None, seconds=60)
        self.assertEqual(seen, [60, 45])  # el segundo intento no vuelve a empezar la cuenta

    def test_start_cleanup_survives_a_second_ctrl_c(self):
        p = self.paths()
        touch(p.config, json.dumps({"port": free_port(), "bridge_port": free_port()}))
        studio.setup(p, say=lambda _m: None)
        backend, server, client = FakeProc(1), FakeProc(2, done=True), FakeProc(3)
        closed = []
        interrupted = []

        def fake_close(proc, name, say, seconds=60):
            closed.append((proc, name))
            if not interrupted:
                interrupted.append(True)
                raise KeyboardInterrupt

        class FakeApi:
            def __init__(self, cfg):
                self.base = "http://127.0.0.1:%d" % cfg["port"]

            def status(self):
                return {"server": True}

        with mock.patch.object(studio, "LANG", 0), \
                mock.patch.object(studio, "Api", FakeApi), \
                mock.patch.object(studio, "server_command", return_value=["fake-server"]), \
                mock.patch.object(studio, "client_command", return_value=["fake-client"]), \
                mock.patch.object(studio.subprocess, "Popen", side_effect=[backend, server, client]), \
                mock.patch.object(studio, "close_politely", side_effect=fake_close):
            rc = studio.start(p, self.args(), say=lambda _m: None)
        self.assertEqual(rc, 1)
        self.assertIn((server, "DayZ Server"), closed)
        self.assertTrue(backend.done)


class StartEndToEnd(Base):
    """Backend de verdad; el servidor y el cliente del juego son procesos de mentira."""

    def test_start_waits_for_the_server_then_launches_the_client(self):
        p = self.paths()
        web, bridge = free_port(), free_port()
        touch(p.config, json.dumps({"port": web, "bridge_port": bridge}))
        touch(self.tmp / "web/index.html", "<html></html>")
        p.web = self.tmp / "web"
        studio.setup(p, say=lambda _m: None)
        ok = self.tmp / "cliente-arrancado"
        # Servidor falso: saluda al bridge con el dsbx_peer.json de su perfil y sondea hasta que el
        # cliente arranca; entonces se cierra, y con eso acaba start().
        server = [sys.executable, "-c", FAKE_SERVER, str(p.profile_server / "dsbx_peer.json"), str(ok), str(ROOT)]
        client = [sys.executable, "-c", "import sys,pathlib;pathlib.Path(sys.argv[1]).touch()", str(ok)]
        opened, said = [], []
        with mock.patch.object(studio, "server_command", return_value=server), \
                mock.patch.object(studio, "client_command", return_value=client), \
                mock.patch.object(studio.webbrowser, "open", side_effect=lambda u: opened.append(self.enter(u))):
            t0 = time.monotonic()
            studio.start(p, self.args(no_browser=False), say=said.append)
        self.assertTrue(ok.exists(), said)
        self.assertLess(time.monotonic() - t0, 60)
        self.assertEqual(opened, [(200, 401)])  # el tique entra una vez y solo una
        self.assertTrue(studio.port_free(web) and studio.port_free(bridge))
        log = p.backend_log.read_text(encoding="utf-8")
        cfg = json.loads(p.config.read_text(encoding="utf-8"))
        for k in ("human_key", "ai_key", "peer_key"):
            self.assertNotIn(cfg[k], log)

    def enter(self, url):
        base, _, ticket = url.partition("/#ticket=")
        codes = []
        for _ in range(2):
            req = urllib.request.Request(base + "/api/session", data=json.dumps({"ticket": ticket}).encode(),
                                         headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    codes.append(r.status)
            except urllib.error.HTTPError as e:
                codes.append(e.code)
                e.close()
        return tuple(codes)

    def test_a_server_that_dies_is_reported_and_leaves_nothing_running(self):
        p = self.paths()
        web = free_port()
        touch(p.config, json.dumps({"port": web, "bridge_port": free_port()}))
        studio.setup(p, say=lambda _m: None)
        said = []
        with mock.patch.object(studio, "server_command", return_value=[sys.executable, "-c", "pass"]):
            self.assertEqual(studio.start(p, self.args(), say=said.append), 1)
        self.assertIn(studio.t("server_down", p.profile_server), said)
        self.assertTrue(studio.port_free(web))


@unittest.skipUnless(sys.platform == "win32", "ventanas de Windows")
class Close(unittest.TestCase):
    def test_closes_the_window_of_our_process_and_never_kills(self):
        for code, closes in (("r.protocol('WM_DELETE_WINDOW', lambda: sys.exit(7))", True),
                             ("r.protocol('WM_DELETE_WINDOW', lambda: None)", False)):
            # Sin el lanzador del entorno virtual por medio: la ventana es de este mismo PID.
            proc = subprocess.Popen([sys._base_executable, "-c", "import sys, tkinter\nr = tkinter.Tk()\n" + code +
                                     "\nr.update()\nprint('ok', flush=True)\nr.after(20000, r.destroy)\nr.mainloop()"],
                                    stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(proc.stdout.readline().strip(), "ok")
                said = []
                studio.close_politely(proc, "X", said.append, seconds=15 if closes else 2)
                self.assertEqual(proc.poll(), 7 if closes else None)
                self.assertEqual(len(said), 0 if closes else 1)
            finally:
                proc.kill()
                proc.communicate()


FAKE_SERVER = """
import json, pathlib, sys, time
sys.path.insert(0, sys.argv[3])
from app.tests.fake_mod import FakeMod
cfg = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
fake = FakeMod(cfg['url'].rstrip('/'), cfg['key'])
end = time.monotonic() + 40
while time.monotonic() < end and not pathlib.Path(sys.argv[2]).exists():
    time.sleep(0.1)
fake.close()
"""


class ConnectAi(Base):
    def setUp(self):
        super().setUp()
        self.p = studio.Paths(self.args())
        self.said = []

    def connect(self, wanted=None, answers=(), found=("claude", "codex"), codes=(0,)):
        answers = iter(answers)
        codes = list(codes)
        with mock.patch.object(studio.shutil, "which", side_effect=lambda n: n + ".exe" if n in found else None), \
                mock.patch.object(studio.subprocess, "run", side_effect=lambda cmd, **kw: subprocess.CompletedProcess(
                    cmd, codes.pop(0) if len(codes) > 1 else codes[0], "", "roto")) as run:
            rc = studio.connect_ai(self.p, wanted, say=self.said.append, ask=lambda _q: next(answers))
        return rc, [c.args[0] for c in run.call_args_list]

    def prepare(self):
        touch(self.p.config, json.dumps({"ai_key": "clave-ia-secreta", "human_key": "clave-persona-secreta"}))

    def test_needs_a_prepared_studio(self):
        with self.assertRaises(studio.StudioError):
            self.connect()

    def test_a_broken_backend_json_is_named_instead_of_asking_for_a_first_start(self):
        touch(self.p.config, '{"ai_key": "clave-ia-secreta",}')
        with self.assertRaises(studio.StudioError) as cm:
            self.connect()
        self.assertIn(str(self.p.config), str(cm.exception))
        self.assertNotIn("secreta", str(cm.exception))

    def test_asks_and_changes_nothing_without_a_yes(self):
        self.prepare()
        self.assertEqual(self.connect(answers=("", "n")), (0, []))

    def test_registers_only_what_was_accepted_and_never_shows_a_key(self):
        self.prepare()
        rc, calls = self.connect(answers=("y", "n"))
        command = studio.facade_command(self.p)
        self.assertEqual((rc, calls), (0, [
            ["claude.exe", "mcp", "remove", "-s", "user", "dayz-sandbox"],
            ["claude.exe", "mcp", "add", "-s", "user", "dayz-sandbox", "--", *command]]))
        rc, calls = self.connect(wanted=["codex"])
        self.assertEqual((rc, calls), (0, [["codex.exe", "mcp", "add", "dayz-sandbox", "--", *command]]))
        self.assertNotIn("secreta", json.dumps(self.said) + json.dumps(calls))

    def test_failure_and_missing_client_are_reported(self):
        self.prepare()
        self.assertEqual(self.connect(wanted=["codex"], codes=(1,))[0], 1)
        self.assertTrue(any("roto" in line for line in self.said))
        self.assertEqual(self.connect(wanted=["claude"], found=()), (1, []))


class DefaultPort(unittest.TestCase):
    def test_backend_facade_and_launcher_share_it_and_it_is_not_dayz_mcp(self):
        from app.backend.server import load_config
        from app.mcp import facade
        with tempfile.TemporaryDirectory() as d:
            port = load_config(str(Path(d) / "backend.json"))["port"]
            cfg = Path(d) / "sin-puerto.json"
            cfg.write_text(json.dumps({"ai_key": "k"}), encoding="utf-8")
            with mock.patch.object(facade, "Backend") as backend, mock.patch.object(facade, "serve"), \
                    mock.patch.object(facade.sys, "stdin"), mock.patch.object(facade.sys, "stdout"):
                self.assertEqual(facade.main(["--config", str(cfg)]), 0)
        self.assertEqual({port, backend.call_args.args[0], studio.WEB_PORT}, {port})
        self.assertNotEqual(port, 8765)


class PackagedImports(unittest.TestCase):
    def test_runs_as_a_script_from_any_folder(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(ROOT / "app/launcher/studio.py"), "--version"],
                               cwd=d, capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, studio.VERSION))


if __name__ == "__main__":
    unittest.main()
