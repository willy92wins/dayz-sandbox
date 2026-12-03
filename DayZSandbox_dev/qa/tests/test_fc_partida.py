"""Pruebas del runner de partida FC (`qa/live/fc_partida.py --dry`).

La corrida seca completa (peer falso en proceso, sin DayZ) produce
evidencia que el evaluador real `qa/fc_eval.py` juzga PASA, y por cada
criterio hay un peer falso roto en ese criterio que no da PASA. El
lector de lineas de la sonda se prueba con lineas del formato exacto
que escribe `DSBX_QA_FC_Probe.c` (incluida notacion cientifica).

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


fc = _load("fc_partida_under_test", QA_DIR / "live" / "fc_partida.py")
fc_eval = _load("fc_eval_under_test", QA_DIR / "fc_eval.py")


def _peer_factory(bad: str | None = None):
    faults_by_bad = {
        "fc1": {"fc1_mark_pose_offset_mm": 1000},
        "fc2": {"fc2_player_drift_m": 5.0},
        "fc3": {"fc3_sink": True},
        "fc4": {"fc4_fast_pow_cap": 5},
        "fc5": {"fc5_hud_visible": True},
        "neg_busy": {"busy_accepts": True},
    }

    def make():
        return fc.FakePeer(faults=faults_by_bad.get(bad or "", {}))

    return make


class _DryCase(unittest.TestCase):
    def run_dry(self, bad: str | None = None) -> dict:
        tmp_root = Path(__file__).resolve().parent
        td = tempfile.TemporaryDirectory(prefix="fc-partida-test-", dir=str(tmp_root))
        self.addCleanup(td.cleanup)
        out = Path(td.name) / "run"
        self.run_out = out
        verdict = fc.run_dry(out, peer_factory=_peer_factory(bad))
        self.assertTrue((out / "verdict.json").is_file())
        on_disk = json.loads((out / "verdict.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["verdict"], verdict["verdict"])
        return verdict


class TestDryCompletoPasa(_DryCase):
    def test_dry_completo_pasa(self):
        verdict = self.run_dry()
        self.assertEqual(verdict["verdict"], "PASA")
        self.assertEqual(verdict["exit_code"], 0)
        for cid in fc_eval.CRITERIA_ORDER:
            self.assertEqual(verdict["criteria"][cid]["verdict"], "PASA", cid)

    def test_dry_escribe_los_ficheros_del_contrato(self):
        self.run_dry()
        for name in ("manifest.json", "fc1.json", "fc2.json", "fc3.json",
                     "fc4.json", "fc5.json", "neg_busy.json", "verdict.json"):
            self.assertTrue((self.run_out / name).is_file(), name)


class TestFakeRotoPorCriterio(_DryCase):
    def test_fc1_pose_de_marca_desviada_no_pasa(self):
        verdict = self.run_dry("fc1")
        self.assertEqual(verdict["criteria"]["fc1"]["verdict"], "FALLA")
        self.assertNotEqual(verdict["verdict"], "PASA")

    def test_fc2_jugador_se_mueve_no_pasa(self):
        verdict = self.run_dry("fc2")
        self.assertEqual(verdict["criteria"]["fc2"]["verdict"], "FALLA")
        self.assertIn("fc2_jugador_se_movio",
                      verdict["criteria"]["fc2"]["reason"] or "")

    def test_fc3_camara_se_hunde_no_pasa(self):
        verdict = self.run_dry("fc3")
        self.assertEqual(verdict["criteria"]["fc3"]["verdict"], "FALLA")
        self.assertIn("fc3_altura_cambio",
                      verdict["criteria"]["fc3"]["reason"] or "")

    def test_fc4_exponente_topado_no_pasa(self):
        verdict = self.run_dry("fc4")
        self.assertEqual(verdict["criteria"]["fc4"]["verdict"], "FALLA")

    def test_fc5_hud_visible_en_libre_no_pasa(self):
        verdict = self.run_dry("fc5")
        self.assertEqual(verdict["criteria"]["fc5"]["verdict"], "FALLA")

    def test_neg_busy_free_aceptado_no_pasa(self):
        verdict = self.run_dry("neg_busy")
        self.assertEqual(verdict["criteria"]["neg_busy"]["verdict"], "FALLA")
        self.assertIn("rechazo_busy_incorrecto",
                      verdict["criteria"]["neg_busy"]["reason"] or "")


# Lineas tal y como las escribe DSBX_QA_FC_Probe.c (Print con el
# prefijo [DSBX_FC] / [DSBX_FC_ORDER] y read= con el JSON de ReadJson).
_READ_FREE = ('{"cam":{"active":1,"playing":0,"mode":"free","cam_id":"",'
              '"t_ms":0,"dur_ms":0,"pose":[6150000,160000,7600000,0,-40000,70000],'
              '"ground_mm":148000,"mark_seq":1,'
              '"marks":[[1,6150000,160000,7600000,0,-40000,70000,148000]]}}')
FRAME_LINE = ('[DSBX_FC] kind=frame frame=12 tick_ms=34500 read=' + _READ_FREE +
              ' hud_mask=391 aux_mask=0 hud_vis=0 qb_vis=0 ctrl=1 ctrl_mode=0 '
              'excl_menu=1 cam_id= free_pow=6 hint=1 focus=1 '
              'view=6150.0,160.0,7600.0 ppos=6130.0,148.0,7660.0 '
              'menu_open=0 menu_id=-1')
HUD_LINE = ('[DSBX_FC] kind=hud frame=13 tick_ms=34600 hud_mask=0 aux_mask=127 '
            'hud_vis=1 qb_vis=1 ctrl=0 ctrl_mode=-1 excl_menu=0 cam_active=0 '
            'cam_id= free_pow=0 hint=0 focus=1 view=6130.0,149.7,7660.0 '
            'ppos=6130.0,148.0,7660.0 menu_open=0 menu_id=-1')
STATE_LINE = ('[DSBX_FC] kind=state frame=9 tick_ms=34000 player_alive=1 '
              'loading=0 in_world=1 focus=1 menu_open=0 menu_id=-1 '
              'view=6130.0,149.7,7660.0 vdir=9.24418e-05,0,1 '
              'ppos=6130.0,148.0,7660.0')
ORDER_LINE = ('[DSBX_FC_ORDER] tick_ms=35000 seq=4 verb=pulses '
              'action=UADsbxFcFaster phase=done done=1 ok=1 pdone=10 focus=1')


class TestParseProbeLine(unittest.TestCase):
    def test_frame_line_exacta(self):
        ev = fc.parse_probe_line(FRAME_LINE)
        self.assertEqual(ev["kind"], "frame")
        self.assertEqual(ev["read"]["cam"]["mode"], "free")
        self.assertEqual(ev["read"]["cam"]["marks"][0][0], 1)
        self.assertEqual(ev["hud_flags_mask"], 391)
        self.assertFalse(ev["hud_visible"])
        self.assertTrue(ev["control_disabled"])
        self.assertEqual(ev["free_pow"], 6)
        self.assertTrue(ev["mark_hint_visible"])
        self.assertTrue(ev["focus"])
        self.assertEqual(ev["player_pos_m"], [6130.0, 148.0, 7660.0])
        self.assertEqual(ev["view_pos_m"], [6150.0, 160.0, 7600.0])

    def test_hud_line_exacta(self):
        ev = fc.parse_probe_line(HUD_LINE)
        self.assertEqual(ev["kind"], "hud")
        self.assertEqual(ev["cam_active"], 0)
        self.assertTrue(ev["hud_visible"])
        self.assertFalse(ev["control_disabled"])
        self.assertEqual(ev["view_pos_m"], [6130.0, 149.7, 7660.0])

    def test_state_line_con_cientifica(self):
        ev = fc.parse_probe_line(STATE_LINE)
        self.assertEqual(ev["kind"], "state")
        self.assertTrue(ev["in_world"])
        self.assertTrue(ev["focus"])
        self.assertAlmostEqual(ev["view_dir"][0], 9.24418e-05)
        self.assertEqual(ev["player_pos_m"], [6130.0, 148.0, 7660.0])

    def test_order_line_exacta(self):
        ev = fc.parse_probe_line(ORDER_LINE)
        self.assertEqual(ev["kind"], "order")
        self.assertEqual(ev["seq"], 4)
        self.assertTrue(ev["done"])
        self.assertEqual(ev["pulses_done"], 10)
        self.assertEqual(ev["action"], "UADsbxFcFaster")

    def test_linea_ajena_none(self):
        self.assertIsNone(fc.parse_probe_line("[DSBX_F4] kind=frame otra"))
        self.assertIsNone(fc.parse_probe_line("texto sin prefijo"))

    def test_formato_sonda_y_runner_coinciden(self):
        probe = (QA_DIR / "probe" / "DayZSandbox_QA_FC" / "scripts"
                 / "5_Mission" / "DSBX_QA_FC_Probe.c").read_text(encoding="utf-8")
        for needle in ("[DSBX_FC] kind=frame frame=", "[DSBX_FC] kind=hud frame=",
                       "[DSBX_FC] kind=state frame=", "[DSBX_FC_ORDER] tick_ms=",
                       "free_pow=", "hint=", "focus=", "ppos=",
                       "SyncedOverride(action, 1.0, OverrideInputType.HOLD, false)",
                       "SyncedOverride(action, 1.0, OverrideInputType.PRESS, false)",
                       "SyncedRemoveOverride(action)",
                       "DSBX_QA_FC_FreePow()", "DSBX_QA_FC_MarkHintVisible()",
                       "dsbx_qa_fc.txt", "$profile:"):
            self.assertIn(needle, probe)


class TestSpawnYMarcas(unittest.TestCase):
    def test_spawn_fijado_una_sola_vez(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "init.c"
            p.write_text("x = " + fc._SPAWN_CALL + ";", encoding="utf-8")
            fc.place_player_spawn(p)
            self.assertIn("SurfaceY(6130.0, 7660.0)", p.read_text(encoding="utf-8"))
            with self.assertRaises(RuntimeError):
                fc.place_player_spawn(p)

    def test_marca_a_clave_d7(self):
        key, args = fc.mark_to_key_and_args(
            [3, 6150000, 152300, 7600000, 28000, -15000, 50000, 148100])
        self.assertEqual(key["y"], 4.2)
        self.assertEqual(args["c_y_mm"], [4200])
        self.assertEqual(args["c_t_ms"], [0])



class BackendRealTests(unittest.TestCase):
    """El backend de verdad acepta el documento y la camara de la marca (la partida del 2026-12-03 murio por un id no valido)."""

    def test_documento_y_camera_set(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            for name in ("s", "c", "w"):
                (root / name).mkdir()
            (root / "c" / "dsbx_qa_fc.txt").write_text("15 release UADsbxFcBack 1", encoding="ascii")
            peer = fc.RealPeer(work_dir=root / "w", server_profile=str(root / "s"),
                               client_profile=str(root / "c"), doc=fc.load_fc_doc())
            self.assertFalse((root / "c" / "dsbx_qa_fc.txt").exists(), "orden vieja sin borrar")
            peer.start()
            try:
                args = peer.set_mark_camera([1, 6150000, 152300, 7600000, 28000, -15000, 50000, 148100])
            finally:
                peer.close()
        self.assertEqual(args["cam_id"], fc.FC1_CAM_ID)


if __name__ == "__main__":
    unittest.main()
