"""Pruebas del analisis de qa/live/f4_diag_visual.py con datos sinteticos.

Cubren: imagen congelada con pose en movimiento, hueco de frames,
control perdido tras Esc con camara activa, falta de datos =
no_concluyente, y que una ventana de otro PID con 'DayZ' en el titulo
nunca se captura ni recibe teclas. Solo stdlib; el modulo se carga por
ruta con importlib (gate test_stdlib_only.py).
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
DEV_ROOT = QA_DIR.parent
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


diag = _load("f4_diag_visual_under_test", QA_DIR / "live" / "f4_diag_visual.py")

POSE0 = [6154000, 306220, 7610000, 28000, -2000, 42000]
POSE1 = [6156000, 306500, 7612000, 20000, -2500, 39000]


def _probe(t, pose=POSE0, cam_t=0, **kw):
    base = {"t_ms": float(t), "tick_ms": float(t), "kind": "frame",
            "frame": int(t // 50),
            "pose": list(pose) if pose else None, "cam_t_ms": cam_t,
            "dur_ms": 6000, "cam_active": 1, "cam_id": "cam-02",
            "playing": 1, "control_disabled": True, "control_mode": 0,
            "input_exclude_menu": True, "hud_visible": False,
            "quickbar_visible": False, "hud_flags_mask": 391,
            "aux_vis_mask": 0, "menu_open": False, "menu_id": -1,
            "in_world": None}
    base.update(kw)
    # Alias crudos sincronizados con el campo canonico
    if "ctrl" not in kw:
        base["ctrl"] = base["control_disabled"]
    if "excl_menu" not in kw:
        base["excl_menu"] = base["input_exclude_menu"]
    if "hud_mask" not in kw:
        base["hud_mask"] = base["hud_flags_mask"]
    if "qb_vis" not in kw:
        base["qb_vis"] = base["quickbar_visible"]
    return base


def _state(t, frame=None, **kw):
    base = {"t_ms": float(t), "tick_ms": float(t), "kind": "state",
            "frame": int(t // 50) if frame is None else frame,
            "pose": None, "cam_t_ms": None, "dur_ms": None,
            "cam_active": None, "cam_id": None, "playing": None,
            "control_disabled": None, "control_mode": None,
            "input_exclude_menu": None, "hud_visible": None,
            "quickbar_visible": None, "hud_flags_mask": None,
            "aux_vis_mask": None, "menu_open": False, "menu_id": -1,
            "in_world": True, "ctrl": None, "excl_menu": None,
            "hud_mask": None, "qb_vis": None}
    base.update(kw)
    return base


def _row(t, scene, diff, probe, nitidez=None, luz=None):
    return {"t_ms": float(t), "scene": scene, "file": "", "width": 96,
            "height": 54, "hash": "x", "mean_diff": diff, "probe": probe,
            "nitidez": nitidez, "luz_media": luz, "probe_delta_ms": 0.0}


SCENES_DE = [
    {"id": "D", "start_ms": 0.0, "end_ms": 14500.0, "cam_id": "cam-02",
     "inicio_limpio": True, "esc1_ms": 1500.0, "esc2_ms": 4500.0},
    {"id": "E", "start_ms": 14500.0, "end_ms": 29000.0, "cam_id": "cam-01",
     "inicio_limpio": True, "esc1_ms": 16000.0, "esc2_ms": 19000.0},
]
KEYS_DE = [{"t_ms": 1500.0, "scene": "D", "key": "ESC", "sent": True,
            "reason": None},
           {"t_ms": 4500.0, "scene": "D", "key": "ESC", "sent": True,
            "reason": None},
           {"t_ms": 16000.0, "scene": "E", "key": "ESC", "sent": True,
            "reason": None},
           {"t_ms": 19000.0, "scene": "E", "key": "ESC", "sent": True,
            "reason": None}]


def _esc_probes(after_control=True, after_excl=True):
    probes = []
    for t in range(0, 14501, 500):
        in_menu = 1500 <= t < 4500
        after = t >= 4500
        probes.append(_probe(
            t, cam_t=t,
            menu_open=in_menu, menu_id=3 if in_menu else -1,
            control_disabled=(False if in_menu else
                              (after_control if after else True)),
            input_exclude_menu=(False if in_menu else
                                (after_excl if after else True))))
    for t in range(14500, 29001, 500):
        in_menu = 16000 <= t < 19000
        after = t >= 19000
        probes.append(_probe(
            t, cam_t=0, cam_id="cam-01",
            menu_open=in_menu, menu_id=3 if in_menu else -1,
            control_disabled=not in_menu,
            input_exclude_menu=not in_menu))
    return probes


class TestImagenCongelada(unittest.TestCase):
    def test_congelada_con_pose_en_movimiento_es_hallazgo(self):
        probes = [_probe(t, pose=POSE0 if t < 400 else POSE1, cam_t=t)
                  for t in (0, 200, 400, 600)]
        rows = [_row(0, "B", None, probes[0]),
                _row(200, "B", 0.0, probes[1]),
                _row(400, "B", 0.0, probes[2]),
                _row(600, "B", 0.0, probes[3])]
        scenes = [{"id": "B", "start_ms": 0.0, "end_ms": 6000.0,
                   "cam_id": "cam-02", "esc1_ms": None, "esc2_ms": None}]
        inf = diag.analyze(rows, probes, scenes, [], [])
        self.assertEqual(
            inf["conclusiones"]["a_imagen_congelada_con_pose_en_movimiento"],
            "hallazgo")
        self.assertEqual(len(inf["frozen_stretches"]), 1)
        self.assertGreaterEqual(inf["frozen_stretches"][0]["duration_ms"],
                                400.0)
        self.assertGreater(inf["frozen_stretches"][0]["pose_distance_m"],
                           0.05)

    def test_imagen_que_cambia_no_es_congelada(self):
        probes = [_probe(t, pose=POSE1, cam_t=t) for t in (0, 200, 400)]
        rows = [_row(0, "B", None, probes[0]), _row(200, "B", 25.0, probes[1]),
                _row(400, "B", 25.0, probes[2])]
        scenes = [{"id": s, "start_ms": 0.0, "end_ms": 10000.0,
                   "cam_id": "cam-02", "esc1_ms": None, "esc2_ms": None}
                  for s in ("B", "C", "D", "E")]
        rows += [_row(t, s, 25.0, probes[-1])
                 for s in ("C", "D", "E") for t in (200, 400)]
        inf = diag.analyze(rows, probes, scenes, [], [])
        self.assertEqual(inf["frozen_stretches"], [])


class TestHuecoFrames(unittest.TestCase):
    def test_hueco_mayor_200ms_detectado(self):
        # Solo kind=state (tick_ms/frame) cuenta, una por frame
        probes = [_state(0), _state(700)]
        rows = [_row(0, "A", None, probes[0]),
                _row(700, "A", 10.0, probes[1])]
        inf = diag.analyze(rows, probes, [], [], [])
        self.assertEqual(inf["conclusiones"]["b_huecos_entre_frames"],
                         "hallazgo")
        self.assertEqual(inf["frame_gaps"][0]["gap_ms"], 700.0)

    def test_sin_hueco_a_200ms_exactos(self):
        probes = [_state(0), _state(200)]
        rows = [_row(0, "A", None, probes[0]),
                _row(200, "A", 10.0, probes[1])]
        inf = diag.analyze(rows, probes, [], [], [])
        self.assertEqual(inf["frame_gaps"], [])

    def test_intervalo_entre_fotos_no_es_hueco_de_frames(self):
        # Fotos a 330 ms con state cada 50 ms: sin hueco (error R1)
        probes = [_state(t) for t in range(0, 1001, 50)]
        rows = [_row(t, "A", 10.0, probes[0]) for t in (0, 330, 660, 990)]
        inf = diag.analyze(rows, probes, [], [], [])
        self.assertEqual(inf["frame_gaps"], [])
        self.assertEqual(inf["conclusiones"]["b_huecos_entre_frames"],
                         "sin_hallazgo")

    def test_fps_solo_de_state_no_de_fotos_ni_frame(self):
        probes = [_state(t, frame=t // 100)
                  for t in range(0, 1001, 100)]  # 10 fps reales
        probes += [_probe(t) for t in range(0, 1001, 10)]  # frame: ignorado
        scenes = [{"id": "A", "start_ms": 0.0, "end_ms": 1000.0,
                   "inicio_limpio": True, "esc1_ms": None, "esc2_ms": None}]
        inf = diag.analyze([], probes, scenes, [], [])
        self.assertAlmostEqual(inf["fps_por_escena"]["A"], 10.0)


class TestEscControlPerdido(unittest.TestCase):
    def test_control_perdido_tras_esc_con_camara_activa(self):
        probes = _esc_probes(after_control=False, after_excl=False)
        rows = [_row(t, "D", 10.0, probes[0]) for t in (0, 200, 400)]
        inf = diag.analyze(rows, probes, SCENES_DE, [], KEYS_DE)
        self.assertEqual(inf["conclusiones"]["c_esc_restauracion"],
                         "hallazgo")
        esc_d = inf["esc"]["D"]
        self.assertTrue(esc_d["control_lost_after_esc"])
        self.assertIn("control_disabled",
                      esc_d["changed_and_not_returned"])
        self.assertIn("input_exclude_menu",
                      esc_d["changed_and_not_returned"])
        self.assertTrue(esc_d["menu_opened"])
        self.assertEqual(esc_d["after"]["cam_active"], 1)

    def test_restaurado_tras_esc_sin_hallazgo(self):
        probes = _esc_probes(after_control=True, after_excl=True)
        rows = [_row(t, "D", 10.0, probes[0]) for t in (0, 200, 400)]
        inf = diag.analyze(rows, probes, SCENES_DE, [], KEYS_DE)
        self.assertEqual(inf["esc"]["D"]["estado"], "sin_hallazgo")
        self.assertEqual(inf["esc"]["D"]["changed_and_not_returned"], [])

    def test_esc_sin_menu_abierto_es_hallazgo_anotado(self):
        probes = _esc_probes()
        for p in probes:
            p["menu_open"], p["menu_id"] = False, -1
        rows = [_row(t, "D", 10.0, probes[0]) for t in (0, 200, 400)]
        inf = diag.analyze(rows, probes, SCENES_DE, [], KEYS_DE)
        self.assertEqual(inf["esc"]["D"]["estado"], "hallazgo")
        self.assertEqual(inf["esc"]["D"]["reason"],
                         "esc_enviado_y_menu_no_se_abrio")


class TestFaltaDatosNoConcluyente(unittest.TestCase):
    def test_vacio_todo_no_concluyente(self):
        inf = diag.analyze([], [], SCENES_DE, [], [])
        for key, val in inf["conclusiones"].items():
            self.assertEqual(val, "no_concluyente", key)
        md = diag.render_markdown(inf)
        self.assertIn("no concluyente", md)
        self.assertNotIn("sin problema", md)

    def test_sin_sonda_esc_no_concluyente(self):
        rows = [_row(0, "D", None, None), _row(200, "D", 5.0, None)]
        inf = diag.analyze(rows, [], SCENES_DE, [], KEYS_DE)
        self.assertEqual(inf["conclusiones"]["c_esc_restauracion"],
                         "no_concluyente")
        self.assertEqual(inf["esc"]["D"]["reason"],
                         "sin_marcas_esc_o_sin_sonda")


class TestVentanaOtroPidNunca(unittest.TestCase):
    def _guard_trampa(self, calls):
        decoy = {"hwnd": 200, "pid": 9999, "title": "DayZ - Explorador",
                 "visible": True}
        mine = {"hwnd": 100, "pid": 111, "title": "", "visible": True}
        return diag.CaptureGuard(
            111, lambda: [decoy, mine], lambda: 200,
            lambda win: calls.append(("foto", win["hwnd"])) or
            diag.synthetic_image(1),
            lambda key: calls.append(("tecla", key)))

    def test_otro_pid_en_primer_plano_ni_foto_ni_tecla(self):
        calls = []
        guard = self._guard_trampa(calls)
        self.assertIsNone(guard.capture("A", 0.0))
        self.assertFalse(guard.send_esc("D", 1500.0))
        self.assertEqual(calls, [])
        self.assertEqual(len(guard.gaps), 2)
        self.assertTrue(all("otro_pid_9999" in g["reason"]
                            for g in guard.gaps))
        self.assertEqual(guard.key_events[0]["key"], "ESC")
        self.assertFalse(guard.key_events[0]["sent"])

    def test_busqueda_por_pid_ignora_titulo_dayz(self):
        windows = [{"hwnd": 200, "pid": 9999, "title": "DayZ",
                    "visible": True},
                   {"hwnd": 100, "pid": 111, "title": "otra cosa",
                    "visible": True}]
        self.assertEqual(diag.find_window_for_pid(windows, 111)["hwnd"], 100)
        self.assertIsNone(diag.find_window_for_pid(windows, 555))

    def test_con_foco_propio_si_captura_y_solo_esc(self):
        calls, keys = [], []
        mine = {"hwnd": 100, "pid": 111, "title": "", "visible": True}
        guard = diag.CaptureGuard(
            111, lambda: [mine], lambda: 100,
            lambda win: calls.append(win["hwnd"]) or diag.synthetic_image(2),
            lambda key: keys.append(key))
        self.assertIsNotNone(guard.capture("A", 0.0))
        self.assertTrue(guard.send_esc("D", 100.0))
        self.assertEqual(calls, [100])
        self.assertEqual(keys, ["ESC"])


class TestR3MenuPorFichero(unittest.TestCase):
    def test_menu_por_fichero_no_exige_primer_plano(self):
        calls = []
        decoy = {"hwnd": 200, "pid": 9999, "title": "DayZ - Explorador",
                 "visible": True}
        mine = {"hwnd": 100, "pid": 111, "title": "", "visible": True}
        guard = diag.CaptureGuard(
            111, lambda: [decoy, mine], lambda: 200,
            lambda win: calls.append(("foto", win["hwnd"])) or
            diag.synthetic_image(1),
            lambda key: calls.append(("menu", key)))
        # Sin primer plano propio: la foto no, el menu por fichero si.
        self.assertIsNone(guard.capture("E", 0.0))
        self.assertTrue(guard.send_menu_if("E", 10.0, False, True))
        self.assertEqual(calls, [("menu", "MENU")])
        self.assertEqual(guard.key_events[-1]["via"], "menu_file")
        # Condicional: ya abierto no se vuelve a pedir; sin lectura, no.
        self.assertFalse(guard.send_menu_if("E", 20.0, True, True))
        self.assertFalse(guard.send_menu_if("E", 30.0, None, True))
        self.assertEqual(len(calls), 1)

    def test_cierre_menu_con_camara_activa_cuenta_fallos_y_tramo(self):
        scenes = [{"id": "E", "start_ms": 0.0, "end_ms": 10000.0,
                   "cam_id": "cam-01", "inicio_limpio": True,
                   "esc1_ms": 1000.0, "esc2_ms": 4000.0}]
        probes = []
        for t in range(4000, 7001, 500):
            bad = t in (4500, 5000, 6000)
            probes.append(_probe(
                t, cam_id="cam-01", cam_t=0,
                control_disabled=not bad,
                input_exclude_menu=not bad,
                hud_flags_mask=0 if bad else 391))
        inf = diag.analyze([], probes, scenes, [], [])
        rep = inf["cierre_menu_cam_activa"]["E"]
        self.assertEqual(rep["cam_active_frames"], 4)
        self.assertEqual(rep["frames_cam_activa_con_fallo"], 3)
        self.assertEqual(rep["tramo_mas_largo_ms"], 500.0)
        self.assertEqual(rep["estado"], "hallazgo")
        md = diag.render_markdown(inf)
        self.assertIn("Cierre de menu con camara activa", md)

    def test_escena_G_tras_stop_en_plan_y_en_informe(self):
        ids = [s[0] for s in diag._SCENE_PLAN]
        self.assertIn("G", ids)
        g = [s for s in diag._SCENE_PLAN if s[0] == "G"][0]
        self.assertEqual(g[1], 5000)
        scenes = [{"id": "G", "start_ms": 0.0, "end_ms": 5000.0,
                   "inicio_limpio": True, "esc1_ms": None,
                   "esc2_ms": None, "stop_ms": None}]
        probes = [_state(t, view_pos_m=[100.0, 7.7, 200.0],
                         view_dir=[0.0, 0.0, 1.0],
                         player_pos_m=[100.0, 6.0, 200.0])
                  for t in range(0, 5001, 500)]
        probes += [_probe(t, cam_active=0, cam_id="", playing=0,
                          control_disabled=False,
                          input_exclude_menu=False)
                   for t in range(0, 5001, 500)]
        # _probe fija cam_active=1 por defecto en su base; G es sin camara
        for p in probes:
            if p["kind"] == "frame":
                p["cam_active"] = 0
        inf = diag.analyze([], probes, scenes, [], [])
        rep = inf["post_stop_g"]
        self.assertIsNotNone(rep)
        self.assertFalse(rep["control_disabled"])
        self.assertFalse(rep["input_exclude_menu"])
        self.assertTrue(rep["view_follows_player"])
        self.assertLess(rep["view_max_dist_m"], 5.0)


class TestSondaMenu(unittest.TestCase):
    def test_parse_linea_con_menu_al_final(self):
        line = ('[DSBX_F4] kind=frame frame=7 tick_ms=12345 '
                'read={"cam":{"active":1,"playing":1,"cam_id":"cam-02",'
                '"t_ms":100,"dur_ms":6000,"pose":[1,2,3,4,5,6]}} '
                'hud_mask=391 aux_mask=0 hud_vis=0 qb_vis=0 ctrl=1 '
                'ctrl_mode=0 excl_menu=1 cam_id=cam-02 '
                'menu_open=1 menu_id=3')
        ev = diag.parse_diag_probe_line(line)
        self.assertTrue(ev["menu_open"])
        self.assertEqual(ev["menu_id"], 3)
        self.assertTrue(ev["control_disabled"])

    def test_sonda_emite_menu_solo_lectura(self):
        probe = (QA_DIR / "probe" / "DayZSandbox_QA_F4" / "scripts"
                 / "5_Mission" / "DSBX_QA_F4_Probe.c").read_text(
                     encoding="utf-8")
        self.assertIn("GetUIManager().GetMenu()", probe)
        self.assertIn("menu_open=", probe)
        self.assertIn("menu_id=", probe)


class TestR2AnclajeYSnapshot(unittest.TestCase):
    def test_anclaje_menor_retardo_no_mediana(self):
        pairs = [(1000.0, 900.0), (1050.0, 900.0), (1200.0, 900.0)]
        self.assertEqual(diag.min_delay_offset(pairs), 100.0)
        out = diag.reanchor_probes([{"tick_ms": 900.0, "t_ms": 9999.0}],
                                    100.0)
        self.assertEqual(out[0]["t_ms"], 1000.0)

    def test_snapshot_campo_de_la_linea_que_si_lo_lleva(self):
        # state trae menu/in_world pero no ctrl; frame trae ctrl/pose
        probes = [_state(1000, menu_open=True, menu_id=9),
                  _probe(1040, control_disabled=True)]
        snap = diag.probe_snapshot_at(1020, probes)
        self.assertTrue(snap["menu_open"])
        self.assertTrue(snap["control_disabled"])
        self.assertIsNotNone(snap["pose"])

    def test_sin_lectura_reciente_no_hay_valor(self):
        val, age = diag.latest_field_value(
            [_probe(0, menu_open=False)], "menu_open", 5000.0)
        self.assertIsNone(val)
        self.assertEqual(age, 5000.0)


class TestR2TransicionesAjenas(unittest.TestCase):
    def test_reapertura_sin_esc_es_ajena_y_con_esc_no(self):
        probes = [_probe(0, menu_open=False), _probe(100, menu_open=True),
                  _probe(1000, menu_open=False), _probe(5000, menu_open=True)]
        keys = [{"t_ms": 90.0, "scene": "D", "key": "ESC", "sent": True,
                 "reason": None}]
        tr = [x for x in diag.probe_transitions(probes, keys, [])
              if x["field"] == "menu_open"]
        self.assertEqual(len(tr), 3)
        self.assertFalse(tr[0]["ajena"])       # Esc 10 ms antes
        self.assertTrue(tr[1]["ajena"])        # cierre sin Esc cercano
        self.assertTrue(tr[2]["ajena"])        # reapertura ajena (caso R1)
        self.assertEqual(tr[2]["origen"], "ajena")

    def test_transiciones_listan_todos_los_campos(self):
        probes = [_probe(0), _probe(100, control_disabled=False,
                                   input_exclude_menu=False,
                                   hud_flags_mask=0, quickbar_visible=True)]
        fields = {x["field"] for x in diag.probe_transitions(probes, [], [])}
        self.assertTrue({"ctrl", "excl_menu", "hud_mask", "qb_vis",
                         "ctrl_mode"} <= fields or
                        {"ctrl", "excl_menu", "hud_mask", "qb_vis"} <= fields)


class TestR2EscCondicional(unittest.TestCase):
    def _guard(self, keys):
        mine = {"hwnd": 100, "pid": 111, "title": "", "visible": True}
        return diag.CaptureGuard(111, lambda: [mine], lambda: 100,
                                 lambda w: diag.synthetic_image(1),
                                 lambda k: keys.append(k))

    def test_abrir_solo_si_cerrado_y_cerrar_solo_si_abierto(self):
        keys = []
        g = self._guard(keys)
        self.assertTrue(g.send_esc_if("A2", 0.0, False, True))
        self.assertFalse(g.send_esc_if("A2", 10.0, True, True))
        self.assertTrue(g.send_esc_if("A2", 20.0, True, False))
        self.assertFalse(g.send_esc_if("A2", 30.0, False, False))
        self.assertEqual(keys, ["ESC", "ESC"])

    def test_sin_lectura_reciente_no_se_pulsa(self):
        keys = []
        g = self._guard(keys)
        self.assertFalse(g.send_esc_if("D", 0.0, None, True))
        self.assertEqual(keys, [])
        self.assertEqual(g.key_events[-1]["reason"],
                         "sin_lectura_reciente_menu_open")


class TestR2EscenasEInicioLimpio(unittest.TestCase):
    def test_plan_tiene_A2_y_F_dividida(self):
        ids = [s[0] for s in diag._SCENE_PLAN]
        self.assertIn("A2", ids)
        self.assertEqual([i for i in ids if i.startswith("F")],
                         ["F1", "F2", "F3"])
        self.assertNotIn("F", ids)

    def test_inicio_sucio_es_no_concluyente(self):
        probes = _esc_probes()
        scenes = [dict(SCENES_DE[0], inicio_limpio=False)]
        inf = diag.analyze([], probes, scenes, [], KEYS_DE)
        self.assertEqual(inf["escenas_estado"]["D"]["estado"],
                         "no_concluyente")
        self.assertEqual(inf["esc"]["D"]["estado"], "no_concluyente")


class TestR2VisualContraA(unittest.TestCase):
    def test_metricas_imagen_y_umbrales(self):
        sharp = diag.synthetic_image(5)
        flat = {"width": 4, "height": 2, "rgb": bytes([10] * 24)}
        self.assertGreater(diag.image_metrics(96, 54, sharp["rgb"])
                           ["nitidez"], 0)
        self.assertEqual(diag.image_metrics(4, 2, flat["rgb"])["nitidez"],
                         0.0)
        scenes = [{"id": "A", "start_ms": 0.0, "end_ms": 1000.0,
                   "esc1_ms": None, "esc2_ms": None, "stop_ms": None},
                  {"id": "F1", "start_ms": 1000.0, "end_ms": 3000.0,
                   "esc1_ms": None, "esc2_ms": None, "stop_ms": 1100.0}]
        rows = [_row(0, "A", 1.0, None, nitidez=90.0, luz=100.0),
                _row(1200, "F1", 1.0, None, nitidez=10.0, luz=40.0),
                _row(1400, "F1", 1.0, None, nitidez=10.0, luz=40.0),
                _row(1600, "F1", 1.0, None, nitidez=10.0, luz=40.0),
                _row(1800, "F1", 1.0, None, nitidez=10.0, luz=40.0),
                _row(2000, "F1", 1.0, None, nitidez=95.0, luz=100.0)]
        inf = diag.analyze(rows, [_state(t) for t in range(0, 3001, 50)],
                           scenes, [], [])
        v = inf["visual_vs_a"]["por_escena"]["F1"]
        self.assertTrue(v["borroso"] or v["oscuro"])
        self.assertTrue(v["vuelta_a_A"][0]["vuelve"])
        self.assertEqual(v["vuelta_a_A"][0]["tiempo_ms"], 900.0)
        self.assertEqual(v["vuelta_a_A"][0]["evento"], "stop_camara")

    def test_timeline_lleva_nitidez_y_luz(self):
        img = diag.synthetic_image(3)
        rows = diag.build_timeline(
            [{"t_ms": 0.0, "scene": "A", "image": img, "file": "a.png"}],
            [_state(0)])
        self.assertIsNotNone(rows[0]["nitidez"])
        self.assertIsNotNone(rows[0]["luz_media"])


class TestR2LogReal(unittest.TestCase):
    LOG = Path(r"C:\tmp\dsbx-m1-noche\guarda\f4diag_r1\client_script.log")

    def test_log_crudo_sin_huecos_y_menu_en_124448(self):
        if not self.LOG.exists():
            self.skipTest("sin evidencia R1 en esta maquina")
        res = diag.analyze_script_log_text(
            self.LOG.read_text(encoding="utf-8", errors="replace"))
        self.assertEqual(res["gaps_over_200"], [])
        self.assertLessEqual(res["max_gap_ms"], 110.0)
        aperturas = [m for m in res["menu_transitions"]
                     if m["from"] is False and m["to"] is True]
        self.assertTrue(any(abs(m["tick_ms"] - 124448) <= 5
                            for m in aperturas), aperturas[:3])
        # reapertura ajena posterior (sin Esc del runner en ese instante)
        self.assertGreaterEqual(len(aperturas), 2)


class TestPngYTimeline(unittest.TestCase):
    def test_png_firma_y_timeline_hash(self):
        img = diag.synthetic_image(3)
        png = diag.encode_png(img["width"], img["height"], img["rgb"])
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        probes = [_probe(0), _probe(200, cam_t=200)]
        rows = diag.build_timeline(
            [{"t_ms": 0.0, "scene": "B", "image": img, "file": "a.png"},
             {"t_ms": 200.0, "scene": "B", "image": img, "file": "b.png"}],
            probes)
        self.assertEqual(rows[0]["hash"], rows[1]["hash"])
        self.assertIsNone(rows[0]["mean_diff"])
        self.assertEqual(rows[1]["mean_diff"], 0.0)
        self.assertEqual(rows[1]["probe"]["cam_t_ms"], 200)


if __name__ == "__main__":
    unittest.main()
