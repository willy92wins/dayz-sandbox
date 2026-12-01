"""Pruebas del runner de partida F3 (`qa/live/f3_partida.py --dry`).

La corrida seca completa (peer falso en proceso, sin DayZ) produce
evidencia que `qa/f3_eval.py` juzga PASA, y cada criterio tiene al
menos un caso en el que el falso se porta mal y el oráculo da FALLA o
INCONCLUSO: la evidencia sale de las lecturas del falso, así que un
falso que miente no puede salir verde (el runner no fabrica el PASA).

Solo biblioteca estándar en imports estáticos; el runner y el oráculo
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


f3 = _load("f3_partida_under_test", QA_DIR / "live" / "f3_partida.py")
f3_eval = _load("f3_eval_under_test", QA_DIR / "f3_eval.py")


def _peer_factory(bad: str | None = None):
    """Fábrica de peers falsos; `bad` nombra el criterio que se rompe."""
    catalog = f3.load_catalog()

    def make(with_adapter: bool = True):
        if not with_adapter:
            faults = {"c5_accepts": True} if bad == "C5" else None
            return f3._FakeBoot2Peer(catalog, faults=faults)
        faults = {}
        if bad == "hello":
            faults["hello_engine"] = "none"
        elif bad == "C3":
            faults["cb_after_reset"] = True
        elif bad == "C3-inconcluso":
            faults["no_cb"] = True
        elif bad == "C3-sin-spawn":
            faults["no_exp_spawn"] = True
        elif bad == "C4-hueco":
            faults["roam_gap_ms"] = 1500
        peer = f3.FakePeer(catalog, faults=faults)
        if bad == "C1":
            # Una prenda de más en act-01 al nacer (equipo sin barrer).
            peer.engine.wardrobe_add("act-01", "BandageDressing")
        elif bad == "C2":
            # La marca 0 del ONCE normal se atasca: unreachable indebido.
            peer.engine.unreachable("act-01", 0)
        elif bad == "C4":
            # act-02 (HOLD) deriva 0,6 m oscilando: no está quieto.
            peer.engine.jitter("act-02", 0.6)
        return peer

    return make


class _DryCase(unittest.TestCase):
    def run_dry(self, bad: str | None = None) -> dict:
        tmp_root = Path(__file__).resolve().parent
        td = tempfile.TemporaryDirectory(prefix="f3-partida-test-", dir=str(tmp_root))
        self.addCleanup(td.cleanup)
        out = Path(td.name) / "run"
        self.run_out = out
        verdict = f3.run_dry(out, peer_factory=_peer_factory(bad))
        self.assertTrue((out / "verdict.json").is_file())
        on_disk = json.loads((out / "verdict.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["verdict"], verdict["verdict"])
        return verdict


class TestDryCompletoPasa(_DryCase):
    def test_dry_completo_pasa(self):
        verdict = self.run_dry()
        self.assertEqual(verdict["verdict"], "PASA")
        self.assertEqual(verdict["exit_code"], 0)
        for cid in f3_eval.CRITERIA_ORDER:
            self.assertEqual(verdict["criteria"][cid]["verdict"], "PASA", cid)


class TestFakeQueSePortaMal(_DryCase):
    """Un caso por criterio: el falso miente y el oráculo no da PASA."""

    def test_hello_engine_none_falla(self):
        verdict = self.run_dry("hello")
        self.assertEqual(verdict["criteria"]["hello"]["verdict"], "FALLA")
        self.assertEqual(verdict["verdict"], "FALLA")

    def test_c1_prenda_extra_falla(self):
        verdict = self.run_dry("C1")
        self.assertEqual(verdict["criteria"]["C1"]["verdict"], "FALLA")
        self.assertIn("vestuario", verdict["criteria"]["C1"]["reason"] or "")

    def test_c2_unreachable_en_once_normal_falla(self):
        verdict = self.run_dry("C2")
        self.assertEqual(verdict["criteria"]["C2"]["verdict"], "FALLA")
        self.assertIn("unreachable", verdict["criteria"]["C2"]["reason"] or "")

    def test_c3_emote_cb_tras_reset_falla(self):
        verdict = self.run_dry("C3")
        self.assertEqual(verdict["criteria"]["C3"]["verdict"], "FALLA")
        self.assertIn("emote_cb_nuevo_tras_reset",
                      verdict["criteria"]["C3"]["reason"] or "")

    def test_c3_sin_observador_emote_cb_inconcluso(self):
        verdict = self.run_dry("C3-inconcluso")
        self.assertEqual(verdict["criteria"]["C3"]["verdict"], "INCONCLUSO")

    def test_c3_ancla_exp_spawn_presente_y_pasa(self):
        verdict = self.run_dry()
        self.assertEqual(verdict["criteria"]["C3"]["verdict"], "PASA")
        wa = self.run_out / "with_adapter"
        reset = json.loads((wa / "c3_reset.json").read_text(encoding="utf-8"))
        self.assertEqual(reset["actor_id_source"], "exp_spawn_ent")
        self.assertTrue(reset["actor_id"])
        self.assertNotEqual(reset["actor_id"], "0:0")
        cbs = [json.loads(ln) for ln in
               (wa / "emote_cb.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertTrue(cbs)
        reset_t = float(reset["reset_op"]["t_ms"])
        for ev in cbs:
            self.assertEqual(ev["ev"], "bound")
            self.assertGreaterEqual(ev["cb_inst_id"], 1)
        self.assertTrue(any(float(ev["t_ms"]) <= reset_t for ev in cbs))
        self.assertFalse(any(
            ev["actor_id"] == reset["actor_id"] and float(ev["t_ms"]) > reset_t
            for ev in cbs))

    def test_c3_sin_lineas_exp_spawn_inconcluso(self):
        verdict = self.run_dry("C3-sin-spawn")
        self.assertEqual(verdict["criteria"]["C3"]["verdict"], "INCONCLUSO")
        self.assertIn("ancla_identidad_actor_invalida",
                      verdict["criteria"]["C3"]["reason"] or "")
        reset = json.loads(
            (self.run_out / "with_adapter" / "c3_reset.json")
            .read_text(encoding="utf-8"))
        self.assertNotIn("actor_id", reset)

    def test_c4_roam_con_hueco_mayor_1000_no_pasa(self):
        verdict = self.run_dry("C4-hueco")
        self.assertNotEqual(verdict["criteria"]["C4"]["verdict"], "PASA")
        self.assertEqual(verdict["criteria"]["C4"]["verdict"], "INCONCLUSO")

    def test_c4_hold_con_deriva_falla(self):
        verdict = self.run_dry("C4")
        self.assertEqual(verdict["criteria"]["C4"]["verdict"], "FALLA")
        self.assertIn("se_mueve", verdict["criteria"]["C4"]["reason"] or "")

    def test_c5_apply_aceptado_sin_adaptador_falla(self):
        verdict = self.run_dry("C5")
        self.assertEqual(verdict["criteria"]["C5"]["verdict"], "FALLA")


if __name__ == "__main__":
    unittest.main()
