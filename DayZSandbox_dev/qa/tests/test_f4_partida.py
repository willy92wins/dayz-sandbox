"""Pruebas del runner de partida F4 (`qa/live/f4_partida.py --dry`).

La corrida seca completa (peer falso en proceso, sin DayZ) produce
evidencia que `qa/f4_eval.py` juzga PASA, y por cada criterio hay un
fake que se porta mal en ese criterio y el oraculo no da PASA: la
evidencia sale de las lecturas del falso (que interpola el camino con
matematica SO(3) propia, sin usar `f4_eval`), asi que un falso que
miente no puede salir verde (el runner no fabrica el PASA).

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


f4 = _load("f4_partida_under_test", QA_DIR / "live" / "f4_partida.py")
f4_eval = _load("f4_eval_under_test", QA_DIR / "f4_eval.py")


def _peer_factory(bad: str | None = None):
    """Fabrica de peers falsos; `bad` nombra el criterio que se rompe."""
    faults_by_bad = {
        "cam02_path": {"cam02_pose_offset_mm": 1000},
        "cam02_end": {"cam02_early_end": True},
        "cam01_pose": {"cam01_pose_offset_mm": 1000},
        "hud_hidden": {"hud_visible_during": True},
        "stop_restore": {"stop_post_hud_diff": True},
        "stop_restore_late": {"stop_control_late": True},
        "neg_busy": {"busy_accepts": True},
        "neg_bad_args": {"bad_args_accepts": True},
        "control_not_disabled": {"control_not_disabled": True},
        "view_stuck": {"view_stuck": True},
        "control_not_returned": {"control_not_returned": True},
        "cam02_no_release": {"cam02_no_release": True},
        "in_world_never": {"in_world_never": True},
        "in_world_gap": {"in_world_gap": True},
    }

    def make():
        return f4.FakePeer(faults=faults_by_bad.get(bad or "", {}))

    return make


class _DryCase(unittest.TestCase):
    def run_dry(self, bad: str | None = None) -> dict:
        tmp_root = Path(__file__).resolve().parent
        td = tempfile.TemporaryDirectory(prefix="f4-partida-test-", dir=str(tmp_root))
        self.addCleanup(td.cleanup)
        out = Path(td.name) / "run"
        self.run_out = out
        verdict = f4.run_dry(out, peer_factory=_peer_factory(bad))
        self.assertTrue((out / "verdict.json").is_file())
        on_disk = json.loads((out / "verdict.json").read_text(encoding="utf-8"))
        self.assertEqual(on_disk["verdict"], verdict["verdict"])
        return verdict


class TestDryCompletoPasa(_DryCase):
    def test_dry_completo_pasa(self):
        verdict = self.run_dry()
        self.assertEqual(verdict["verdict"], "PASA")
        self.assertEqual(verdict["exit_code"], 0)
        for cid in f4_eval.CRITERIA_ORDER:
            self.assertEqual(verdict["criteria"][cid]["verdict"], "PASA", cid)

    def test_dry_escribe_los_9_ficheros_del_contrato(self):
        self.run_dry()
        for name in ("manifest.json", "surface_y.json", "cam02_play.json",
                     "cam02_samples.jsonl", "cam01_play.json",
                     "hud_samples.jsonl", "stop_restore.json",
                     "view_samples.jsonl",
                     "neg_busy.json", "neg_bad_args.jsonl"):
            self.assertTrue((self.run_out / name).is_file(), name)


class TestFakeQueSePortaMal(_DryCase):
    """Un caso por criterio: el falso miente y el oraculo no da PASA."""

    def test_cam02_path_pose_desviada_falla(self):
        verdict = self.run_dry("cam02_path")
        self.assertEqual(verdict["criteria"]["cam02_path"]["verdict"], "FALLA")
        self.assertIn("desvio_posicion_cam02",
                      verdict["criteria"]["cam02_path"]["reason"] or "")
        self.assertEqual(verdict["verdict"], "FALLA")

    def test_cam02_end_fin_prematuro_falla(self):
        verdict = self.run_dry("cam02_end")
        self.assertEqual(verdict["criteria"]["cam02_end"]["verdict"], "FALLA")
        self.assertNotEqual(verdict["criteria"]["cam02_path"]["verdict"], "PASA")

    def test_cam01_pose_desviada_falla(self):
        verdict = self.run_dry("cam01_pose")
        self.assertEqual(verdict["criteria"]["cam01_pose"]["verdict"], "FALLA")
        self.assertIn("desvio_posicion_cam01",
                      verdict["criteria"]["cam01_pose"]["reason"] or "")

    def test_hud_visible_durante_camara_falla(self):
        verdict = self.run_dry("hud_hidden")
        self.assertEqual(verdict["criteria"]["hud_hidden"]["verdict"], "FALLA")
        self.assertIn("hud_visible_con_camara_activa",
                      verdict["criteria"]["hud_hidden"]["reason"] or "")

    def test_stop_hud_no_restaurado_falla(self):
        verdict = self.run_dry("stop_restore")
        self.assertEqual(verdict["criteria"]["stop_restore"]["verdict"], "FALLA")
        self.assertIn("hud_no_restaurado",
                      verdict["criteria"]["stop_restore"]["reason"] or "")

    def test_stop_control_tarde_falla(self):
        verdict = self.run_dry("stop_restore_late")
        self.assertEqual(verdict["criteria"]["stop_restore"]["verdict"], "FALLA")
        self.assertIn("control_devuelto_tarde",
                      verdict["criteria"]["stop_restore"]["reason"] or "")

    def test_neg_busy_segundo_play_aceptado_falla(self):
        verdict = self.run_dry("neg_busy")
        self.assertEqual(verdict["criteria"]["neg_busy"]["verdict"], "FALLA")
        self.assertIn("rechazo_busy_incorrecto",
                      verdict["criteria"]["neg_busy"]["reason"] or "")

    def test_vista_enganchada_falla(self):
        verdict = self.run_dry("view_stuck")
        self.assertEqual(verdict["criteria"]["view_restore"]["verdict"],
                         "FALLA")
        self.assertIn("vista_no_vuelve_al_jugador",
                      verdict["criteria"]["view_restore"]["reason"] or "")
        self.assertNotEqual(verdict["verdict"], "PASA")

    def test_control_sin_volver_tras_cam02_falla(self):
        verdict = self.run_dry("control_not_returned")
        self.assertEqual(verdict["criteria"]["cam02_release"]["verdict"],
                         "FALLA")
        self.assertIn("control_no_devuelto_cam02",
                      verdict["criteria"]["cam02_release"]["reason"] or "")
        self.assertNotEqual(verdict["verdict"], "PASA")

    def test_cam02_que_no_suelta_al_acabar_falla(self):
        verdict = self.run_dry("cam02_no_release")
        self.assertEqual(verdict["criteria"]["cam02_end"]["verdict"],
                         "FALLA")
        self.assertIn("cam02_no_solto_camara",
                      verdict["criteria"]["cam02_end"]["reason"] or "")
        self.assertNotEqual(verdict["verdict"], "PASA")

    def test_neg_bad_args_aceptados_falla(self):
        verdict = self.run_dry("neg_bad_args")
        self.assertEqual(verdict["criteria"]["neg_bad_args"]["verdict"], "FALLA")
        self.assertIn("rechazo_bad_args_incorrecto",
                      verdict["criteria"]["neg_bad_args"]["reason"] or "")


class TestParseProbeLine(unittest.TestCase):
    """Las lineas [DSBX_F4] de la sonda se parsean al formato del contrato."""

    def test_frame_line(self):
        line = ('[DSBX_F4] kind=frame frame=7 tick_ms=12345 '
                'read={"cam":{"active":1,"playing":1,"cam_id":"cam-02",'
                '"t_ms":100,"dur_ms":6000,"pose":[1,2,3,4,5,6]}} '
                'hud_mask=391 aux_mask=0 hud_vis=0 qb_vis=0 ctrl=1 cam_id=cam-02')
        ev = f4.parse_probe_line(line)
        self.assertEqual(ev["kind"], "frame")
        self.assertEqual(ev["read"]["cam"]["cam_id"], "cam-02")
        self.assertEqual(ev["hud_flags_mask"], 391)
        self.assertTrue(ev["control_disabled"])

    def test_surface_line(self):
        ev = f4.parse_probe_line(
            "[DSBX_F4] kind=surface cam=cam-02 k=1 x=6168 z=7614 sy=305.8 tick_ms=9")
        self.assertEqual(ev["kind"], "surface")
        self.assertEqual(ev["surface_y_m"], 305.8)

    def test_state_line_con_vista(self):
        ev = f4.parse_probe_line(
            "[DSBX_F4] kind=state frame=3 tick_ms=50 player_alive=1 "
            "loading=0 in_world=1 menu_open=0 menu_id=-1 "
            "view=6154.0,306.22,7610.0 vdir=0.469,-0.035,0.882 "
            "ppos=12968.0,6.0,8100.0")
        self.assertEqual(ev["kind"], "state")
        self.assertEqual(ev["view_pos_m"], [6154.0, 306.22, 7610.0])
        self.assertEqual(ev["player_pos_m"], [12968.0, 6.0, 8100.0])
        self.assertFalse(ev["menu_open"])

    def test_linea_ajena_none(self):
        self.assertIsNone(f4.parse_probe_line("[DSBX] otra cosa"))


class TestR2SondaYRunner(_DryCase):
    """R2: control real, barra/HUD vanilla y puerta in-world."""

    _READ = ('read={"cam":{"active":%d,"playing":1,"cam_id":"cam-02",'
             '"t_ms":100,"dur_ms":6000,"pose":[1,2,3,4,5,6]}}')

    def _frame_line(self, active=1, ctrl=1, mask=391):
        return ('[DSBX_F4] kind=frame frame=7 tick_ms=12345 '
                + (self._READ % active)
                + ' hud_mask=%d aux_mask=0 hud_vis=1 qb_vis=1 ctrl=%d '
                  'ctrl_mode=0 excl_menu=1 cam_id=cam-02' % (mask, ctrl))

    def test_control_no_se_deriva_de_active(self):
        # Camara activa pero control real NO cortado: no debe salir true.
        ev = f4.parse_probe_line(self._frame_line(active=1, ctrl=0))
        self.assertFalse(ev["control_disabled"])
        # Camara inactiva pero control cortado por otra causa: sale true.
        ev = f4.parse_probe_line(self._frame_line(active=0, ctrl=1))
        self.assertTrue(ev["control_disabled"])
        self.assertEqual(ev["control_mode"], 0)
        self.assertTrue(ev["input_exclude_menu"])

    def test_sonda_usa_api_real_de_control_y_estado(self):
        probe = (QA_DIR / "probe" / "DayZSandbox_QA_F4" / "scripts"
                 / "5_Mission" / "DSBX_QA_F4_Probe.c").read_text(encoding="utf-8")
        for needle in ("IsControlDisabled()", "GetControlDisabledMode()",
                       'IsInputExcludeActive("menu")', "IsElementVisible",
                       "kind=state", "IsAlive()", "IsLoading()",
                       "hudMask & 896", "hudMask & 2099"):
            self.assertIn(needle, probe)
        self.assertNotIn("(hudMask & 384) == 384", probe)
        self.assertNotIn("(hudMask & 3) == 3", probe)
        runner = (QA_DIR / "live" / "f4_partida.py").read_text(encoding="utf-8")
        self.assertNotIn("cam_active_control_state", runner + probe)

    def test_barra_rapida_cualquiera_de_los_tres_flags_oculta(self):
        # Caso malo de la partida real: mascara 327 (solo QUICKBAR_HIDE=256)
        # con qb_vis=1 de una sonda vieja; el runner debe decir oculta.
        for mask in (128, 256, 512, 327, 896):
            ev = f4.parse_probe_line(self._frame_line(mask=mask))
            self.assertFalse(ev["quickbar_visible"], mask)
        ev = f4.parse_probe_line(self._frame_line(mask=0))
        self.assertTrue(ev["quickbar_visible"])

    def test_hud_cualquiera_de_los_flags_oculta(self):
        for mask in (1, 2, 32, 2048, 3):
            ev = f4.parse_probe_line(self._frame_line(mask=mask))
            self.assertFalse(ev["hud_visible"], mask)
        # INVENTORY_OPEN (1024) fuerza HUD visible en vanilla.
        ev = f4.parse_probe_line(self._frame_line(mask=1 | 1024))
        self.assertTrue(ev["hud_visible"])
        ev = f4.parse_probe_line(self._frame_line(mask=0))
        self.assertTrue(ev["hud_visible"])

    def test_state_line_parse(self):
        ev = f4.parse_probe_line(
            "[DSBX_F4] kind=state frame=3 tick_ms=50 player_alive=1 "
            "loading=0 in_world=1")
        self.assertEqual(ev["kind"], "state")
        self.assertTrue(ev["in_world"])

    def test_ventana_estable_rechaza_hueco_de_2s(self):
        ticks = [i * 100.0 for i in range(30)] + \
                [5000.0 + i * 100.0 for i in range(30)]
        self.assertFalse(f4.stable_window(ticks)["ready"])
        ticks = [i * 100.0 for i in range(101)]
        self.assertTrue(f4.stable_window(ticks)["ready"])

    def test_sin_in_world_inconcluso_sin_play(self):
        verdict = self.run_dry("in_world_never")
        self.assertEqual(verdict["verdict"], "INCONCLUSO")
        self.assertFalse((self.run_out / "cam02_play.json").exists())
        wait = json.loads((self.run_out / "in_world_wait.json")
                          .read_text(encoding="utf-8"))
        self.assertFalse(wait["ready"])

    def test_huecos_in_world_inconcluso_sin_play(self):
        verdict = self.run_dry("in_world_gap")
        self.assertEqual(verdict["verdict"], "INCONCLUSO")
        self.assertFalse((self.run_out / "cam02_play.json").exists())

    def test_control_no_cortado_en_camara_falla_stop_restore(self):
        verdict = self.run_dry("control_not_disabled")
        self.assertEqual(verdict["criteria"]["stop_restore"]["verdict"], "FALLA")
        self.assertNotEqual(verdict["verdict"], "PASA")


class StaleLogTests(unittest.TestCase):
    """Los script logs de partidas anteriores no cuentan (Willy, 02-dic 17:36)."""

    LINE = ("[DSBX_F4] kind=state frame=%d tick_ms=%d player_alive=1 loading=0 "
            "in_world=1 menu_open=0 menu_id=-1\n")

    def _peer(self, d):
        return f4.RealPeer(work_dir=d / "w", server_profile=str(d),
                            client_profile=str(d), doc=f4.load_base_doc())

    def test_previous_log_is_ignored_and_new_one_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "script_viejo.log").write_text(self.LINE % (1, 1000), encoding="utf-8")
            peer = self._peer(d)
            peer._poll_probe()
            self.assertEqual(peer._raw_events, [])
            (d / "script_nuevo.log").write_text(self.LINE % (2, 2000), encoding="utf-8")
            peer._poll_probe()
            self.assertEqual([e["tick_ms"] for e in peer._raw_events], [2000])

    def test_half_written_line_waits(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            peer = self._peer(d)
            full = self.LINE % (2, 2000)
            f = d / "script_nuevo.log"
            f.write_bytes(full[:40].encode())
            peer._poll_probe()
            self.assertEqual(peer._raw_events, [])
            f.write_bytes(full.encode())
            peer._poll_probe()
            self.assertEqual(len(peer._raw_events), 1)

    def test_state_lines_do_not_break_control_after_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            peer = self._peer(d)
            (d / "script_nuevo.log").write_text(self.LINE % (2, 2000), encoding="utf-8")
            self.assertIsNone(peer.control_after_stop({"t_req_ms": 0.0}, timeout_s=0.2))


class ViewLineAndSpawnTests(unittest.TestCase):
    def test_state_line_with_scientific_notation(self):
        # Linea real de Willy (02-dic 18:48): se perdian todas las lecturas anteriores al primer play.
        ev = f4.parse_probe_line(
            "[DSBX_F4] kind=state frame=1500 tick_ms=62168 player_alive=1 loading=0 in_world=1 menu_open=0 menu_id=-1 "
            "view=10672.8,7.39671,2227.47 vdir=9.24418e-05,0,1 ppos=10672.8,5.74804,2227.4")
        self.assertEqual(ev["view_pos_m"], [10672.8, 7.39671, 2227.47])
        self.assertAlmostEqual(ev["view_dir"][0], 9.24418e-05)

    def test_spawn_is_placed_once_and_unknown_init_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "init.c"
            p.write_text("x = " + f4._SPAWN_CALL + ";", encoding="utf-8")
            f4.place_player_spawn(p)
            self.assertIn("SurfaceY(6130.0, 7660.0)", p.read_text(encoding="utf-8"))
            with self.assertRaises(RuntimeError):
                f4.place_player_spawn(p)


if __name__ == "__main__":
    unittest.main()
