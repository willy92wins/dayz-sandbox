"""Pruebas del runner S-burbuja (`qa/live/burb_partida.py --dry`).

La corrida seca contra el mundo falso deja la evidencia del contrato
`qa/BURB_EVIDENCIA.md` y el `informe.json` de `qa/burb_eval.py`: gana
H0 en un mundo donde H0 ve, gana H1 en otro donde solo H1 ve, no gana
ninguna en otro, y cada negativo roto (N1, N2, N3) invalida la sonda.

Solo biblioteca estandar; el runner y el oraculo se cargan por ruta.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
DEV_ROOT = QA_DIR.parent
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


burb = _load("burb_partida_under_test", QA_DIR / "live" / "burb_partida.py")


class _DryCase(unittest.TestCase):
    def run_world(self, world) -> dict:
        tmp_root = Path(__file__).resolve().parent
        td = tempfile.TemporaryDirectory(prefix="burb-partida-test-", dir=str(tmp_root))
        self.addCleanup(td.cleanup)
        out = Path(td.name) / "run"
        self.run_out = out
        report = burb.run_dry(out, world=world)
        self.assertTrue((out / "informe.json").is_file())
        on_disk = json.loads((out / "informe.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["status"], report["status"])
        self.assertEqual(on_disk["exit_code"], report["exit_code"])
        return report


class TestDryGanadores(_DryCase):
    def test_gana_h0(self):
        report = self.run_world(burb.world_h0_wins())
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["status"], "GANADOR")
        self.assertEqual(report["winner"], "H0")
        self.assertEqual(report["result_text"], "H0")
        self.assertEqual(len(report["table"]), 12)
        self.assertEqual(report["negatives"]["N2"]["status"], "NO_APLICA")

    def test_gana_h1(self):
        report = self.run_world(burb.world_h1_wins())
        self.assertEqual(report["exit_code"], 0)
        self.assertEqual(report["status"], "GANADOR")
        self.assertEqual(report["winner"], "H1")
        self.assertEqual(report["result_text"], "H1")
        self.assertEqual(report["negatives"]["N2"]["status"], "PASA")

    def test_ninguna_gana(self):
        report = self.run_world(burb.world_none())
        self.assertEqual(report["exit_code"], 1)
        self.assertEqual(report["status"], "NINGUNA")
        self.assertIsNone(report["winner"])
        self.assertEqual(report["invalid_reasons"], [])

    def test_escribe_los_6_ficheros_del_contrato(self):
        self.run_world(burb.world_h1_wins())
        for name in ("manifest.json", "setup.json", "stops.json",
                     "client_samples.jsonl", "spectator_calls.jsonl",
                     "server_body.jsonl", "informe.json"):
            self.assertTrue((self.run_out / name).is_file(), name)


class TestNegativosRotosInvalidan(_DryCase):
    def test_n1_roto_invalida(self):
        world = burb.world_h1_wins()
        world.n1_exists = True
        report = self.run_world(world)
        self.assertEqual(report["exit_code"], 2)
        self.assertEqual(report["status"], "INVALIDO")
        self.assertEqual(report["negatives"]["N1"]["status"], "FALLA")

    def test_n2_roto_invalida(self):
        world = burb.world_h1_wins()
        world.n2_never = True
        report = self.run_world(world)
        self.assertEqual(report["exit_code"], 2)
        self.assertEqual(report["status"], "INVALIDO")
        self.assertEqual(report["negatives"]["N2"]["status"], "FALLA")

    def test_n3_roto_invalida(self):
        world = burb.world_h1_wins()
        world.n3_drift_m = 0.6
        report = self.run_world(world)
        self.assertEqual(report["exit_code"], 2)
        self.assertEqual(report["status"], "INVALIDO")
        self.assertEqual(report["negatives"]["N3"]["status"], "FALLA")


class TestLogReal(unittest.TestCase):
    """Lineas tal como las escribe la sonda en DayZDiag (partida del 2026-12-03)."""

    SETUP = ("12:31:01.687 SCRIPT       : [DSBX_BURB_S] kind=setup tick_ms=57899 p0=2800,273.97,9900 t_created_ms=57876 "
             "t_deleted_ms=57899 m_500=993,0,994,0 pos=3300,302.91,9900 m_1000=995,0,996,0 pos=3800,362.96,9900 "
             "m_1500=997,0,998,0 pos=4300,340.43,9900 m_2000=999,0,1000,0 pos=4800,339,9900 m_3000=1001,0,1002,0 "
             "pos=5800,289.03,9900 m_5000=1003,0,1004,0 pos=7800,407.17,9900 n1_deleted=1005,0,1006,0 "
             "pos=3300,302.91,9900 control=1007,0,1008,0 pos=2815,274.1,9900")

    def _scenario(self, *client_lines):
        return burb.scenario_from_logs([(x, 70000.0) for x in client_lines], [(self.SETUP, 60000.0)])[0]

    def test_setup_con_todos_los_marcadores(self):
        setup = self._scenario()["setup"]
        self.assertEqual([m["barrel_net_id"] for m in setup["markers"]],
                         [[993, 0], [995, 0], [997, 0], [999, 0], [1001, 0], [1003, 0]])
        self.assertEqual(setup["deleted_marker"]["fireplace_net_id"], [1006, 0])

    def test_control_positivo(self):
        line = "12:31:14.000 SCRIPT       : [DSBX_BURB_C] kind=control tick_ms=69741 seen=%d"
        self.assertTrue(self._scenario(line % 1)["control_seen"])
        self.assertFalse(self._scenario(line % 0)["control_seen"])
        self.assertFalse(self._scenario()["control_seen"])


class TestControlPositivo(_DryCase):
    def test_sin_control_la_sonda_no_vale(self):
        world = burb.world_h1_wins()
        original = world.scenario if hasattr(world, "scenario") else world.build
        name = "scenario" if hasattr(world, "scenario") else "build"
        setattr(world, name, lambda *a, **k: dict(original(*a, **k), control_seen=False))
        report = self.run_world(world)
        self.assertEqual((report["status"], report["exit_code"]), ("INVALIDO", 2))
        self.assertIn("control_positivo_no_visto", report["invalid_reasons"])


class TestSondaEstatica(unittest.TestCase):
    def test_sonda_sin_expansion_ni_producto(self):
        probe = QA_DIR / "probe" / "DayZSandbox_QA_Burb"
        config = (probe / "config.cpp").read_text(encoding="utf-8")
        self.assertNotIn("Expansion", config)
        self.assertNotIn("DayZSandbox\"", config.replace("DayZSandbox_QA_Burb", ""))
        self.assertTrue((probe / "$PBOPREFIX$").is_file())
        self.assertTrue((probe / "include.lst").is_file())

    def test_rpc_propios_no_chocan(self):
        probe = QA_DIR / "probe" / "DayZSandbox_QA_Burb" / "scripts" / "5_Mission"
        server = (probe / "DSBX_QA_Burb_Server.c").read_text(encoding="utf-8")
        client = (probe / "DSBX_QA_Burb_Client.c").read_text(encoding="utf-8")
        code = "\n".join(
            ln.split("//", 1)[0] for ln in (server + client).splitlines())
        for rpc in ("26102900", "26102901", "26102902"):
            self.assertIn(rpc, code)
        self.assertNotIn("261028", code)
        self.assertNotIn("26102701", code)

    def test_sonda_sin_ternarios(self):
        probe = QA_DIR / "probe" / "DayZSandbox_QA_Burb" / "scripts" / "5_Mission"
        for name in ("DSBX_QA_Burb_Server.c", "DSBX_QA_Burb_Client.c"):
            text = (probe / name).read_text(encoding="utf-8")
            self.assertNotIn("?", text, name)


if __name__ == "__main__":
    unittest.main()
