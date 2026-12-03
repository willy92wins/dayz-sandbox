"""Pruebas del runner de partida de ambiente (`qa/live/amb_partida.py --dry`).

La corrida seca completa (peer falso en proceso, sin DayZ) produce
evidencia que el oraculo real `qa/amb_eval.py` juzga PASA, y cada
fallo del peer falso (lluvia que vuelve a 0, reloj parado, nieve
tocada, `bad_args` con efecto, captura de otro PID, lectura perdida)
no da PASA: la evidencia sale de las lecturas del falso, asi que un
falso que miente no puede salir verde (el runner no fabrica el PASA).

Solo biblioteca estandar en imports estaticos; el runner y el oraculo
se cargan por ruta con `importlib` (gate `test_stdlib_only.py`).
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


amb = _load("amb_partida_under_test", QA_DIR / "live" / "amb_partida.py")
amb_eval = _load("amb_eval_under_test", QA_DIR / "amb_eval.py")


def _peer_factory(faults=None):
    def make():
        return amb.FakePeer(faults=faults or {})
    return make


class _DryCase(unittest.TestCase):
    def run_dry(self, faults=None) -> dict:
        tmp_root = Path(__file__).resolve().parent
        td = tempfile.TemporaryDirectory(prefix="amb-partida-test-", dir=str(tmp_root))
        self.addCleanup(td.cleanup)
        out = Path(td.name) / "run"
        self.run_out = out
        verdict = amb.run_dry(out, peer_factory=_peer_factory(faults))
        self.assertTrue((out / "verdict.json").is_file())
        on_disk = json.loads((out / "verdict.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["verdict"], verdict["verdict"])
        # El veredicto del runner es el del oraculo real sobre lo escrito.
        self.assertEqual(amb_eval.evaluate(out)["verdict"], verdict["verdict"])
        return verdict


class TestDryCompletoPasa(_DryCase):
    def test_dry_completo_pasa_con_oraculo_real(self):
        verdict = self.run_dry()
        self.assertEqual(verdict["verdict"], "PASA", verdict)
        self.assertEqual(verdict["exit_code"], 0)
        for cid in amb_eval.CRITERIA_ORDER:
            self.assertEqual(verdict["criteria"][cid]["verdict"], "PASA", cid)

    def test_dry_escribe_los_ficheros_del_contrato(self):
        self.run_dry()
        for name in ("manifest.json", "doc_dia.json", "doc_nieve.json",
                     "doc_noche.json", "neg_sin_nieve.json",
                     "neg_bad_args.jsonl", "captures.json",
                     "captures/doc_dia.png", "captures/doc_nieve.png",
                     "captures/doc_noche.png"):
            self.assertTrue((self.run_out / name).is_file(), name)

    def test_dry_nieve_deja_tres_capturas_y_una_es_la_del_contrato(self):
        self.run_dry()
        caps = sorted(p.name for p in (self.run_out / "captures").glob("doc_nieve*.png"))
        self.assertEqual(len(caps), 3, caps)
        index = json.loads((self.run_out / "captures.json").read_text(encoding="utf-8"))
        self.assertIn(Path(index["doc_nieve"]["path"]).name, caps)

    def test_reintento_tras_server_not_ready_pasa(self):
        verdict = self.run_dry({"server_not_ready_once": True})
        self.assertEqual(verdict["verdict"], "PASA", verdict)


class TestFakeQueSePortaMal(_DryCase):
    """Un caso por fallo: el falso miente y el oraculo no da PASA."""

    def test_lluvia_que_vuelve_a_cero_no_pasa(self):
        verdict = self.run_dry({"rain_zero_at_300": True})
        self.assertNotEqual(verdict["verdict"], "PASA")
        self.assertEqual(verdict["criteria"]["doc_noche"]["verdict"], "FALLA")

    def test_reloj_parado_no_pasa(self):
        verdict = self.run_dry({"clock_stopped": True})
        self.assertNotEqual(verdict["verdict"], "PASA")
        self.assertEqual(verdict["criteria"]["reloj"]["verdict"], "FALLA")

    def test_nieve_tocada_no_pasa(self):
        verdict = self.run_dry({"snow_touched": True})
        self.assertNotEqual(verdict["verdict"], "PASA")
        self.assertEqual(verdict["criteria"]["neg_sin_nieve"]["verdict"], "FALLA")

    def test_bad_args_con_efecto_no_pasa(self):
        verdict = self.run_dry({"bad_args_effect": True})
        self.assertNotEqual(verdict["verdict"], "PASA")
        self.assertEqual(verdict["criteria"]["neg_bad_args"]["verdict"], "FALLA")

    def test_captura_de_otro_pid_no_pasa(self):
        verdict = self.run_dry({"capture_other_pid": True})
        self.assertNotEqual(verdict["verdict"], "PASA")
        self.assertEqual(verdict["criteria"]["capturas"]["verdict"], "FALLA")
        self.assertIn("captura_pid_distinto",
                      verdict["criteria"]["capturas"]["reason"] or "")

    def test_lectura_perdida_no_pasa(self):
        verdict = self.run_dry({"missing_reading": True})
        self.assertNotEqual(verdict["verdict"], "PASA")
        self.assertEqual(verdict["criteria"]["doc_dia"]["verdict"], "INCONCLUSO")


class TestUtilidadesReales(unittest.TestCase):
    """Piezas del modo real comprobables sin DayZ."""

    def test_sanitize_mission_init_quita_clima_y_deja_el_resto(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_c = Path(tmp) / "init.c"
            init_c.write_text(
                "Weather weather = GetGame().GetWeather();\n"
                "weather.GetOvercast().Set(0.5, 0, 0);\n"
                "GetGame().GetWorld().SetDate(2026, 1, 1, 12, 0);\n"
                "player = CreatePlayer(identity, name, pos, 0, \"NONE\");\n",
                encoding="utf-8")
            removed = amb.sanitize_mission_init(init_c)
            self.assertEqual(len(removed), 3)
            rest = init_c.read_text(encoding="utf-8")
            self.assertIn("CreatePlayer", rest)
            self.assertNotIn("GetWeather", rest)

    def test_sanitize_mission_init_sin_clima_no_toca(self):
        with tempfile.TemporaryDirectory() as tmp:
            init_c = Path(tmp) / "init.c"
            init_c.write_text("player = CreatePlayer();\n", encoding="utf-8")
            self.assertEqual(amb.sanitize_mission_init(init_c), [])
            self.assertEqual(init_c.read_text(encoding="utf-8"),
                             "player = CreatePlayer();\n")

    def test_parse_server_cfg(self):
        accel, night = amb.parse_server_cfg(
            "serverTimeAcceleration = 0;\nserverNightTimeAcceleration = 4;\n")
        self.assertEqual((accel, night), (1.0, 4.0))
        self.assertEqual(amb.parse_server_cfg(""), (1.0, 1.0))



class RealPeerInterfaceTests(unittest.TestCase):
    """La partida del 2026-12-03 murio a los 20 s porque al peer real le faltaba un metodo que el falso si tiene."""

    def test_el_peer_real_tiene_todo_lo_que_usa_el_escenario(self):
        real = amb._make_real_peer_class()
        # La captura la hace RealCapture, no el peer.
        need = {n for n in vars(amb.Peer) if not n.startswith("_") and callable(getattr(amb.Peer, n))} - {"capture"}
        self.assertEqual(sorted(n for n in need if not callable(getattr(real, n, None))), [])

    def test_espera_a_que_el_backend_procese_el_resultado(self):
        import types
        peer = amb._make_real_peer_class().__new__(amb._make_real_peer_class())
        seen = iter([{"last": None}, {"last": {"op_id": "rd-0"}}, {"last": {"op_id": "rd-1"}}])
        asked = []

        def http(method, path, body=None):
            if method == "POST":
                return 200, {"op_id": "rd-1"}
            asked.append(path)
            return 200, next(seen)
        peer.tap = types.SimpleNamespace(records=[])
        peer.now_ms = lambda: 0.0
        peer._http = http
        peer._result_for = lambda op_id, since, timeout: ({"t_ms": 5.0}, {"status": "done", "read": {"env": {}}})
        self.assertEqual(peer.read()["status"], "done")
        self.assertEqual(len(asked), 3)


if __name__ == "__main__":
    unittest.main()
