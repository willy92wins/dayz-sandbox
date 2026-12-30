"""Pruebas congeladas MM1-MM5 de plans/2026-12-30-mas-mapas-brief.md (grabar en más mapas).

Rojas en main 14d0c39: describen el contrato que la implementación tiene que cumplir sin
tocar este fichero. MM6 (compatibilidad) es el resto de la suite, verde y sin cambios
salvo los hello falsos, que pasan de "chernarus" a "chernarusplus" como en partida real.
"""
import copy
import io
import json
import shutil
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from app.backend.validate import validate
from app.launcher import studio
from tools.mapa_satelite import encode_png, main as satelite_main

from . import test_launcher as tl
from . import test_server as ts
from .test_mapa_satelite import _build_paa, _build_pbo, _decode_png_rgb
from .test_scene_live import SceneLiveBase
from .test_server_web import cookie_header, login, raw

ROOT = Path(__file__).resolve().parents[2]
SCENE = json.loads((ROOT / "fixtures" / "escena-basica-cine.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "fixtures" / "catalog-m1.json").read_text(encoding="utf-8"))
BUILD_MAP = studio.build_map  # el original: tl.Base lo parchea en cada prueba


def _codes(errs):
    return {(e.get("code"), e.get("pointer")) for e in errs}


# --- MM1: validador estático -------------------------------------------------------------

class MM1Validador(unittest.TestCase):
    def doc(self, world, x=None):
        d = copy.deepcopy(SCENE)
        d["map"] = world
        if x is not None:
            d["entities"][0]["x"] = x
        return d

    def test_otro_mundo_valida_sin_servidor(self):
        self.assertEqual(validate(self.doc("enoch", x=12000.0), CATALOG), [])
        self.assertEqual(validate(self.doc("sakhal"), CATALOG), [])
        self.assertEqual(validate(self.doc("deerisle", x=16000.0), CATALOG), [])

    def test_nombre_de_mundo_raro_es_bad_value(self):
        for bad in ("Enoch!", "", "../enoch", "a" * 65, "chernarus plus"):
            self.assertIn(("bad_value", "/map"), _codes(validate(self.doc(bad), CATALOG)), bad)

    def test_mayusculas_se_aceptan_como_el_mismo_mundo(self):
        # GetWorldName puede devolver otra capitalización; se compara en minúsculas.
        self.assertEqual(validate(self.doc("ChernarusPlus"), CATALOG), [])

    def test_cota_estatica_99999_en_mundo_desconocido(self):
        self.assertIn(("out_of_map", "/entities/0/x"),
                      _codes(validate(self.doc("enoch", x=100000.0), CATALOG)))

    def test_chernarus_sigue_cortando_en_15360(self):
        self.assertIn(("out_of_map", "/entities/0/x"),
                      _codes(validate(self.doc("chernarusplus", x=15361.0), CATALOG)))

    def test_con_world_size_del_servidor_manda_ese(self):
        errs = validate(self.doc("enoch", x=13000.0), CATALOG, world_size=12800)
        self.assertIn(("out_of_map", "/entities/0/x"), _codes(errs))
        self.assertEqual(validate(self.doc("enoch", x=12000.0), CATALOG, world_size=12800), [])

    def test_esquema_acepta_otro_mundo(self):
        schema = json.loads((ROOT / "schemas" / "scene.schema.json").read_text(encoding="utf-8"))
        prop = schema["properties"]["map"]
        self.assertNotIn("const", prop)
        self.assertEqual(prop.get("pattern"), "^[A-Za-z0-9_]{1,64}$")


# --- MM2: aplicar en vivo con un servidor de otro mundo ---------------------------------

class MM2AplicarEnOtroMundo(SceneLiveBase):
    def env_en(self, world, size):
        env = self.make_env()
        inst, _epoch = env.hello(world_size=size)
        env.bridge.peers["server"]["map"] = world
        self.assertTrue(env.catalog(inst))
        return env

    def test_escena_del_mismo_mundo_se_prepara(self):
        env = self.env_en("enoch", 12800)
        doc = copy.deepcopy(env.doc)
        doc["map"] = "enoch"
        for ent in doc["entities"]:
            ent["x"], ent["z"] = min(ent["x"], 12000.0), min(ent["z"], 12000.0)
        res = env.prepare(doc)
        self.assertTrue(res.get("ok"), res)

    def test_mismo_mundo_con_otra_capitalizacion(self):
        env = self.env_en("ChernarusPlus", 15360)
        self.assertTrue(env.prepare().get("ok"))

    def test_escena_de_otro_mundo_es_map_mismatch_sin_orden(self):
        env = self.env_en("enoch", 12800)
        before_orders, before_events = len(env.orders()), len(env.backend.ring)
        res = env.prepare()  # la escena del Store es chernarusplus
        self.assertEqual((res.get("ok"), res.get("code"), res.get("http"), res.get("pointer")),
                         (False, "map_mismatch", 409, "/map"))
        self.assertIn("enoch", res.get("msg", ""))
        self.assertIn("chernarusplus", res.get("msg", ""))
        self.assertEqual(len(env.orders()), before_orders)
        self.assertEqual(len(env.backend.ring), before_events)

    def test_mundo_del_servidor_manda_el_out_of_map(self):
        env = self.env_en("enoch", 12800)
        doc = copy.deepcopy(env.doc)
        doc["map"] = "enoch"
        for ent in doc["entities"]:
            ent["x"], ent["z"] = min(ent["x"], 12000.0), min(ent["z"], 12000.0)
        doc["entities"][0]["x"] = 13000.0
        res = env.prepare(doc)
        self.assertEqual((res.get("ok"), res.get("code")), (False, "out_of_map"))

    def test_map_mismatch_tiene_estado_http(self):
        from app.backend import scene_plan, server
        self.assertEqual(scene_plan.HTTP_STATUS.get("map_mismatch"), 409)
        self.assertEqual(server.STATUS.get("map_mismatch"), 409)


# --- MM3: /api/map por mundo --------------------------------------------------------------

class MM3MapaPorMundo(ts.Base):
    def map_dir(self, worlds, with_size=True):
        d = Path(tempfile.mkdtemp(prefix="dsbx-mm3-"))
        self.addCleanup(shutil.rmtree, d, True)
        for world, size in worlds.items():
            meta = {"px": 4, "origin": "top-left", "source": "prueba " + world}
            if with_size:
                meta.update(world_size_m=size, m_per_px=size / 4)
            (d / (world + ".json")).write_text(json.dumps(meta), encoding="utf-8")
            (d / (world + ".png")).write_bytes(encode_png(4, 4, bytes([30, 60, 90] * 16)))
        self.env.backend.map_dir = str(d)
        return d

    def server(self, world, size):
        # Solo lo que lee /api/map: el registro del servidor presentado.
        self.env.backend.bridge = types.SimpleNamespace(
            peers={"server": {"map": world, "world_size": size, "lost": False}},
            shutdown=lambda: None)

    def get(self, path):
        _, _, _, sid, _ = login(self.env)
        st, _h, _t, parsed = raw(self.env, "GET", path, headers={"Cookie": cookie_header(self.env, sid)})
        return st, parsed

    def test_sirve_la_imagen_del_mundo_del_servidor(self):
        self.map_dir({"chernarusplus": 15360, "enoch": 12800})
        self.server("enoch", 12800)
        st, meta = self.get("/api/map")
        self.assertEqual(st, 200)
        self.assertEqual((meta["world_size_m"], meta["source"]), (12800, "prueba enoch"))

    def test_sin_juego_usa_el_mundo_configurado(self):
        self.map_dir({"chernarusplus": 15360, "enoch": 12800})
        self.env.backend.map_world = "enoch"
        st, meta = self.get("/api/map")
        self.assertEqual((st, meta.get("world_size_m")), (200, 12800))

    def test_por_defecto_es_chernarusplus(self):
        self.map_dir({"chernarusplus": 15360})
        st, meta = self.get("/api/map")
        self.assertEqual((st, meta.get("world_size_m")), (200, 15360))

    def test_imagen_antigua_chernarus_sigue_valiendo(self):
        d = self.map_dir({"chernarus": 15360})  # instalaciones de antes: data/map/chernarus.png
        self.assertTrue((d / "chernarus.png").is_file())
        st, meta = self.get("/api/map")
        self.assertEqual((st, meta.get("world_size_m")), (200, 15360))

    def test_sin_imagen_de_ese_mundo_es_404_aunque_haya_otra(self):
        self.map_dir({"chernarusplus": 15360})
        self.server("enoch", 12800)
        for path in ("/api/map", "/api/map/image"):
            st, parsed = self.get(path)
            self.assertEqual((st, parsed.get("code")), (404, "map_missing"), path)

    def test_meta_sin_tamano_lo_toma_del_servidor(self):
        self.map_dir({"enoch": 12800}, with_size=False)
        self.server("enoch", 12800)
        st, meta = self.get("/api/map")
        self.assertEqual(st, 200)
        self.assertEqual((meta.get("world_size_m"), meta.get("m_per_px")), (12800, 3200))

    def test_nombre_de_mundo_raro_no_sale_de_la_carpeta(self):
        d = self.map_dir({"chernarusplus": 15360})
        (d.parent / "fuera.json").write_text("{}", encoding="utf-8")
        (d.parent / "fuera.png").write_bytes(encode_png(4, 4, bytes([1, 2, 3] * 16)))
        self.addCleanup((d.parent / "fuera.json").unlink, True)
        self.addCleanup((d.parent / "fuera.png").unlink, True)
        self.server("../fuera", 12800)
        st, parsed = self.get("/api/map")
        self.assertEqual((st, parsed.get("code")), (404, "map_missing"))


# --- MM4: lanzador con --map ---------------------------------------------------------------

class MM4Lanzador(tl.Base):
    def setUp(self):
        super().setUp()
        enoch = self.server / "mpmissions" / "dayzOffline.enoch"
        tl.touch(enoch / "init.c", "void main() {}")
        tl.touch(enoch / "cfgeconomycore.xml", "<economycore/>")

    def args(self, **kw):
        kw.setdefault("map", "chernarusplus")
        kw.setdefault("mission", None)
        return super().args(**kw)

    def test_mision_y_comandos_del_mundo_elegido(self):
        p = self.paths(map="enoch")
        self.assertEqual(p.mission.name, "dayzOffline.enoch")
        studio.setup(p, say=lambda _m: None)
        self.assertTrue((p.mission / "init.c").is_file())
        self.assertIn('template = "dayzOffline.enoch";', p.server_cfg.read_text())
        srv = studio.server_command(p, 2302)
        self.assertIn("-mission=%s" % p.mission, srv)
        cfg = json.loads(p.config.read_text(encoding="utf-8"))
        self.assertEqual(cfg.get("map"), "enoch")

    def test_cada_mundo_conserva_su_mision(self):
        cher = self.paths()
        studio.setup(cher, say=lambda _m: None)
        studio.setup(self.paths(map="enoch"), say=lambda _m: None)
        self.assertTrue((cher.mission / "init.c").is_file())
        self.assertEqual(cher.mission.name, studio.MISSION)

    def test_por_defecto_sigue_siendo_chernarus(self):
        p = self.paths()
        self.assertEqual(p.mission.name, "dayzOffline.chernarusplus")
        # Sin --map (Namespace antiguo, sin el atributo) también es Chernarus.
        self.assertEqual(tl.Base.args(self).__dict__.get("map"), None)
        self.assertEqual(studio.Paths(tl.Base.args(self)).mission.name, "dayzOffline.chernarusplus")

    def test_mundo_sin_mision_en_el_servidor_falla_en_el_diagnostico(self):
        lv = self.levels(map="nolohay")
        self.assertEqual(lv["server"], "fail")

    def setup_cli(self, world):
        out = io.StringIO()
        # running_images solo existe en Windows; la prueba no depende de él.
        with redirect_stdout(out), redirect_stderr(io.StringIO()), \
                mock.patch.object(studio, "running_images", return_value=tl.RUNNING):
            rc = studio.main(["setup", "--home", str(self.home), "--steam", str(self.steam),
                              "--mods", str(self.mods), "--map", world])
        return rc, out.getvalue()

    def test_mundo_sin_mision_no_prepara_nada(self):
        rc, out = self.setup_cli("nolohay")
        self.assertNotEqual(rc, 0)
        self.assertIn("nolohay", out)
        self.assertFalse((self.home / "mission").exists())
        rc, _out = self.setup_cli("enoch")  # control: el mismo comando con un mundo que sí está
        self.assertEqual(rc, 0)
        self.assertTrue((self.home / "mission" / "dayzOffline.enoch" / "init.c").is_file())

    def test_nombre_de_mundo_raro_lo_rechaza_la_linea_de_comandos(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            studio.main(["doctor", "--map", "../x"])
        self.assertEqual(ctx.exception.code, 2)

    def test_mision_propia_de_un_mapa_de_comunidad(self):
        own = self.tmp / "misiones" / "dayzOffline.deerisle"
        tl.touch(own / "init.c", "void main() {}")
        tl.touch(own / "cfgeconomycore.xml", "<economycore/>")
        p = self.paths(map="deerisle", mission=str(own))
        self.assertEqual(self.levels(map="deerisle", mission=str(own))["server"], "ok")
        studio.setup(p, say=lambda _m: None)
        self.assertIn('template = "dayzOffline.deerisle";', p.server_cfg.read_text())
        self.assertTrue((p.mission / "init.c").is_file())
        # Los ficheros de la misión salen de su carpeta, no de mpmissions del servidor.
        self.assertTrue((p.mission / "cfgeconomycore.xml").is_file())

    def scene_doc(self, p):
        cfg = json.loads(p.config.read_text(encoding="utf-8"))
        return json.loads(Path(cfg["scene"]).read_text(encoding="utf-8"))["doc"]

    def test_la_primera_escena_es_del_mundo_elegido_y_vacia(self):
        p = self.paths(map="enoch")
        studio.setup(p, say=lambda _m: None)
        doc = self.scene_doc(p)
        self.assertEqual((doc["map"], doc["entities"], doc["cameras"]), ("enoch", [], []))
        self.assertEqual(validate(doc, CATALOG), [])

    def test_cada_mundo_tiene_su_escena_y_chernarus_no_cambia(self):
        cher = self.paths()
        studio.setup(cher, say=lambda _m: None)
        cher_scene = self.home / "data" / "scene.json"  # la de siempre, para no perder escenas
        before = cher_scene.read_bytes()
        self.assertEqual(self.scene_doc(cher)["map"], "chernarusplus")
        enoch = self.paths(map="enoch")
        studio.setup(enoch, say=lambda _m: None)
        self.assertEqual(self.scene_doc(enoch)["map"], "enoch")
        self.assertEqual(cher_scene.read_bytes(), before)
        studio.setup(cher, say=lambda _m: None)
        self.assertEqual(self.scene_doc(cher)["map"], "chernarusplus")

    def test_la_imagen_se_genera_del_pbo_del_mundo(self):
        run = mock.Mock(return_value=types.SimpleNamespace(returncode=0, stdout="", stderr=""))
        with mock.patch.object(studio.subprocess, "run", run):
            self.assertTrue(BUILD_MAP(self.paths(map="enoch")))
        argv = [str(a) for a in run.call_args.args[0]]
        self.assertTrue(any(a.endswith("worlds_enoch_data.pbo") for a in argv), argv)
        self.assertEqual(argv[argv.index("--world") + 1], "enoch")


# --- MM5: generador de imagen para otros mundos -------------------------------------------

def _pbo_grid(n, skip=()):
    mip = b"\xe0\x07\x00\x00\x00\x00\x00\x00" * (32 * 32)  # verde liso
    paa = _build_paa([(128, 128, mip, False)])
    entries = [("layers/S_%03d_%03d_lco.paa" % (a, b), paa)
               for a in range(n) for b in range(n) if (a, b) not in skip]
    return _build_pbo(entries, props={"prefix": r"dz\worlds\enoch\data"})


class MM5Satelite(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="dsbx-mm5-"))
        self.addCleanup(shutil.rmtree, self.d, True)

    def run_cli(self, argv):
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            rc = satelite_main(argv)
        return rc, err.getvalue()

    def test_rejilla_deducida_y_ficheros_con_el_nombre_del_mundo(self):
        pbo = self.d / "worlds_enoch_data.pbo"
        pbo.write_bytes(_pbo_grid(2))
        out = self.d / "out"
        rc, err = self.run_cli(["--pbo", str(pbo), "--out", str(out), "--world", "enoch",
                                "--world-size", "12800"])
        self.assertEqual(rc, 0, err)
        meta = json.loads((out / "enoch.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["px"], meta["world_size_m"]), (240, 12800))
        self.assertAlmostEqual(meta["m_per_px"], 12800 / 240)
        w, h, _rgb = _decode_png_rgb((out / "enoch.png").read_bytes())
        self.assertEqual((w, h), (240, 240))
        self.assertFalse((out / "chernarus.png").exists())

    def test_sin_tamano_el_json_no_lo_inventa(self):
        pbo = self.d / "w.pbo"
        pbo.write_bytes(_pbo_grid(2))
        rc, err = self.run_cli(["--pbo", str(pbo), "--out", str(self.d / "o"), "--world", "enoch"])
        self.assertEqual(rc, 0, err)
        meta = json.loads((self.d / "o" / "enoch.json").read_text(encoding="utf-8"))
        self.assertNotIn("world_size_m", meta)
        self.assertNotIn("m_per_px", meta)
        self.assertEqual(meta["px"], 240)

    def test_rejilla_con_huecos_falla_y_no_escribe(self):
        pbo = self.d / "w.pbo"
        pbo.write_bytes(_pbo_grid(3, skip={(1, 2)}))
        rc, err = self.run_cli(["--pbo", str(pbo), "--out", str(self.d / "o"), "--world", "enoch"])
        self.assertNotEqual(rc, 0)
        self.assertIn("layers/s_001_002_lco.paa", err)
        self.assertFalse((self.d / "o" / "enoch.png").exists())

    def test_mundo_con_nombre_raro_falla(self):
        pbo = self.d / "w.pbo"
        pbo.write_bytes(_pbo_grid(2))
        rc, _err = self.run_cli(["--pbo", str(pbo), "--out", str(self.d / "o"), "--world", "../x"])
        self.assertNotEqual(rc, 0)
        self.assertFalse((self.d / "x.png").exists())


if __name__ == "__main__":
    unittest.main()
