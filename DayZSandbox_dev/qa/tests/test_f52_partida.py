"""Pruebas del runner F5.2 (`qa/live/f52_partida.py`) en seco.

Un `--dry` completo con el peer falso que `qa/f52_eval.py` juzga con
los seis criterios en `pasa`, y por criterio un fake que se porta mal
(en el propio peer, nunca en el runner) y no da `pasa`: vista que no
vuelve, control que tarda 1,2 s, actor que sigue andando tras el stop,
segundo stop que crea otra transicion, tecla que no llega, chat que no
estaba abierto, lease que vence sin soltar la camara, dano sin
restaurar, variacion grande entre tomas y lectura de una toma mezclada
con otra. Solo biblioteca estandar (`unittest`).
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
DEV_ROOT = QA_DIR.parent
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import importlib.util  # noqa: E402


def _load_runner():
    path = QA_DIR / "live" / "f52_partida.py"
    spec = importlib.util.spec_from_file_location("f52_partida_test", str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


f52 = _load_runner()
import f52_eval  # noqa: E402


def _run_faults(faults=None, takes=None):
    tmp = tempfile.TemporaryDirectory()
    out = Path(tmp.name) / "run"
    verdict = f52.run_dry(
        out, peer_factory=lambda: f52.FakePeer(faults=faults), takes=takes)
    return tmp, out, verdict


class TestDryCompleto(unittest.TestCase):
    def test_dry_completo_pasa_los_seis_criterios(self) -> None:
        tmp, out, verdict = _run_faults()
        with tmp:
            self.assertEqual(verdict["verdict"], "pasa", verdict)
            self.assertEqual(verdict["exit_code"], 0)
            for cid in f52_eval.CRITERIA_ORDER:
                self.assertEqual(verdict["criteria"][cid]["verdict"], "pasa",
                                 "%s: %s" % (cid, verdict["criteria"][cid]))
            # El verdict.json de disco es el mismo que devuelve evaluate.
            on_disk = json.loads((out / "verdict.json").read_text(encoding="utf-8"))
            self.assertEqual(on_disk["verdict"], "pasa")
            self.assertEqual(f52_eval.evaluate(out)["verdict"], "pasa")
            for name in ("T1", "T2", "T3", "T4", "T5", "T6", "T7"):
                self.assertTrue((out / "takes" / ("%s.json" % name)).is_file(), name)
            self.assertTrue((out / "logs" / "server_script.log").is_file())
            self.assertTrue((out / "logs" / "client_script.log").is_file())

    def test_tomas_subset_deja_inconcluso_lo_no_jugado(self) -> None:
        tmp, _out, verdict = _run_faults(takes=("T4",))
        with tmp:
            self.assertEqual(verdict["criteria"]["P2"]["verdict"], "pasa", verdict)
            self.assertEqual(verdict["criteria"]["P1"]["verdict"], "inconcluso")
            self.assertEqual(verdict["criteria"]["P6"]["verdict"], "inconcluso")
            self.assertEqual(verdict["verdict"], "inconcluso")

    def test_tomas_invalidas_devuelven_2(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rc = f52.main(["--dry", "--out", str(Path(td) / "x"),
                           "--tomas", "T9"])
            self.assertEqual(rc, 2)


class TestFakesQueNoPasan(unittest.TestCase):
    def _assert_not_pasa(self, faults, criterion, expected=None):
        tmp, _out, verdict = _run_faults(faults=faults)
        with tmp:
            got = verdict["criteria"][criterion]["verdict"]
            self.assertNotEqual(got, "pasa",
                                "%s con %s: %s" % (criterion, faults, verdict))
            if expected is not None:
                self.assertEqual(got, expected,
                                 "%s con %s: %s" % (criterion, faults, verdict))
            return verdict

    def test_vista_que_no_vuelve(self) -> None:
        self._assert_not_pasa({"view_never_returns": True}, "P2", "falla")

    def test_control_que_tarda_1_2_s(self) -> None:
        self._assert_not_pasa({"control_delay_ms": 1200}, "P2", "falla")

    def test_actor_que_sigue_andando_tras_el_stop(self) -> None:
        verdict = self._assert_not_pasa({"actor_still_moving": True}, "P2", "falla")
        self.assertIn("actor", verdict["criteria"]["P2"]["reason"])

    def test_segundo_stop_crea_otra_transicion(self) -> None:
        self._assert_not_pasa({"second_stop_transition": True}, "P2", "falla")

    def test_tecla_que_no_llega(self) -> None:
        self._assert_not_pasa({"key_not_delivered": True}, "P3")

    def test_chat_que_no_estaba_abierto(self) -> None:
        self._assert_not_pasa({"chat_not_open": True}, "P3")

    def test_lease_vence_sin_soltar_la_camara(self) -> None:
        self._assert_not_pasa({"deadman_client_stuck": True}, "P4")

    def test_backend_parado_sin_hombre_muerto(self) -> None:
        self._assert_not_pasa({"deadman_no_release": True}, "P4")

    def test_dano_sin_restaurar(self) -> None:
        verdict = self._assert_not_pasa({"damage_not_restored": True}, "P4", "falla")
        self.assertIn("permiso_dano_no_restaurado",
                      verdict["criteria"]["P4"]["reason"])

    def test_variacion_grande_entre_tomas(self) -> None:
        self._assert_not_pasa({"variation_large": True}, "P1", "falla")

    def test_lectura_de_una_toma_mezclada_con_otra(self) -> None:
        verdict = self._assert_not_pasa({"probe_mixed_take": True}, "P2", "inconcluso")
        self.assertIn("probe_take_id_mezclado",
                      verdict["criteria"]["P2"]["reason"])


class TestLectoresDeLineas(unittest.TestCase):
    def test_state_con_notacion_cientifica(self) -> None:
        line = ("20:00:00.000 SCRIPT    (I): [DSBX_F52] kind=state frame=7 "
                "tick_ms=12345 player_alive=1 loading=0 in_world=1 "
                "menu_open=0 menu_id=-1 chat_open=0 "
                "view=6130.0,7.7,7660.0 vdir=9.2e-05,0.0,1.0 "
                "ppos=6130.0,6.0,7660.0")
        ev = f52.parse_f52_probe_line(line)
        self.assertIsNotNone(ev)
        self.assertAlmostEqual(ev["view_dir"][0], 9.2e-05)
        self.assertTrue(ev["in_world"])
        self.assertFalse(ev["chat_open"])

    def test_frame_con_read_y_chat(self) -> None:
        read = ('{"cam":{"active":1,"playing":1,"cam_id":"cam-02","t_ms":120,'
                '"dur_ms":10000,"pose":[1,2,3,0,0,0],"mode":"path",'
                '"ground_mm":1,"mark_seq":0,"marks":[]}}')
        line = ("[DSBX_F52] kind=frame frame=3 tick_ms=100 read=" + read +
                " hud_mask=391 aux_mask=0 hud_vis=0 qb_vis=0 ctrl=1 "
                "ctrl_mode=1 excl_menu=1 cam_id=cam-02 menu_open=1 "
                "menu_id=17 chat_open=1")
        ev = f52.parse_f52_probe_line(line)
        self.assertIsNotNone(ev)
        self.assertTrue(ev["control_disabled"])
        self.assertTrue(ev["chat_open"])
        self.assertEqual(ev["read"]["cam"]["cam_id"], "cam-02")

    def test_lineas_de_servidor_qa_take(self) -> None:
        read = ('{"take":{"take_id":"tk-1","state":"parada",'
                '"origin":"hombre_muerto","t_ms":10,"dur_ms":100,"bad":[]}}')
        lines = [
            "[DSBX_QA_TAKE] kind=take tick_ms=50 read=" + read,
            "[DSBX_QA_TAKE] kind=damage tick_ms=51 uid=u1 allow_damage=1 "
            "take_id=tk-1 state=parada",
            "[DSBX_QA_TAKE] kind=fto tick_ms=52 take_id=tk-1 before=2 after=2",
            "[DSBX] lease lost age_ms=3010 tick_ms=60",
        ]
        takes, damages, ftos = f52.parse_server_take_lines(lines)
        self.assertEqual(takes[0]["take"]["origin"], "hombre_muerto")
        self.assertTrue(damages[0]["allow_damage"])
        self.assertEqual(ftos[0]["before"], ftos[0]["after"])


class _StubInner:
    def __init__(self):
        self.tap = None
        self.backend = None
        self.client_profile = ""
        self.server_profile = ""
        self._stale_logs = set()
        self._log_offsets = {}
        self._raw_events = []
        self._tick = 0

    def now_ms(self):
        self._tick += 6000
        return float(self._tick)

    def _tick_offset(self):
        return 1000.0


def _real_peer_stub():
    peer = object.__new__(f52.RealPeer)
    peer._inner = _StubInner()
    peer._server_raw = []
    peer._server_offsets = {}
    peer._server_tick_diffs = []
    peer._stale_server = set()
    peer._last_obs_tick = 999
    peer._backend_stopped = False
    peer.client_pid = 0
    peer.photos_dir = None
    peer.doc = {}
    return peer


class _PeerApplyRealQueFalla(f52.FakePeer):
    """scene_apply real (RealPeer) con op que nunca llega a observado."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.backend = type("B", (), {"ops": {"op-1": {"state": "error"}}})()

    def _http(self, method, path, body=None, timeout=15.0):
        if path == "/api/scene":
            return 200, {"doc_id": f52.DOC_ID, "rev": 1, "hash": "e" * 64}
        if path == "/api/apply":
            return 200, {"op_id": "op-1"}
        return 200, {}

    def _timed(self, method, path, body=None):
        t = float(self.now_ms())
        status, obj = self._http(method, path, body)
        return status, obj, {"t_req_ms": t, "t_done_ms": float(self.now_ms())}

    scene_apply = f52.RealPeer.scene_apply


class _PeerTransicionExtra(f52.FakePeer):
    def take_stop(self, take_id):
        was_parada = self.state == "parada"
        out = super().take_stop(take_id)
        if was_parada and take_id == self.take_id:
            for state, origin in (("rodando", ""), ("parada", "web")):
                read = {"take": {"take_id": take_id, "state": state,
                                 "origin": origin, "t_ms": 10, "dur_ms": 10000, "bad": []}}
                blob = json.dumps(read, separators=(",", ":"))
                self._server.append(
                    "%s SCRIPT    (I): [DSBX_QA_TAKE] kind=take tick_ms=%d read=%s"
                    % (self._wall(self._now), self._tick(), blob))
        return out


class _PeerCamRealQueFalla(f52.FakePeer):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._inner = type("I", (), {
            "camera_read": lambda self_: {"status": "error", "read": {}}})()

    camera_read = f52.RealPeer.camera_read


class _PeerRelojConJitter(f52.FakePeer):
    def clock_residuals_ms(self):
        return [1500.0] * 20


class TestRutaRealNoFabrica(unittest.TestCase):
    def test_1_scene_apply_sin_confirmar_no_lanza_toma(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        out = Path(tmp.name) / "run"
        with tmp:
            verdict = f52.run_dry(out, peer_factory=lambda: _PeerApplyRealQueFalla())
            self.assertNotEqual(verdict["criteria"]["P1"]["verdict"], "pasa", verdict)
            t1 = json.loads((out / "takes" / "T1.json").read_text(encoding="utf-8"))
            self.assertNotIn(t1["scene_apply"]["status"], ("observado", "done"))

    def test_2_transicion_extra_de_servidor_no_pasa_p2(self) -> None:
        tmp2 = tempfile.TemporaryDirectory()
        out2 = Path(tmp2.name) / "run"
        with tmp2:
            verdict = f52.run_dry(out2, peer_factory=lambda: _PeerTransicionExtra())
            self.assertNotEqual(verdict["criteria"]["P2"]["verdict"], "pasa", verdict)
            t4 = json.loads((out2 / "takes" / "T4.json").read_text(encoding="utf-8"))
            estados = [t["state"] for t in t4["take_transitions"]]
            self.assertEqual(estados.count("parada"), 2, t4["take_transitions"])

    def test_3_camera_read_real_que_falla_no_pasa_p3(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        out = Path(tmp.name) / "run"
        with tmp:
            verdict = f52.run_dry(out, peer_factory=lambda: _PeerCamRealQueFalla())
            self.assertNotEqual(verdict["criteria"]["P3"]["verdict"], "pasa", verdict)
            t5 = json.loads((out / "takes" / "T5.json").read_text(encoding="utf-8"))
            self.assertNotIn("before_cam_read", t5["neg_chat_open"])

    def test_3_take_read_y_actor_sin_lectura_ausentes(self) -> None:
        peer = _real_peer_stub()
        self.assertIsNone(peer.take_read())
        peer2 = _real_peer_stub()
        obs = {"actors": [["act-01", "X", 1, 2, 3, 0, [], -1, "idle", 1]], "gestures": []}
        peer2._inner._http = lambda m, p, b=None, t=15.0: (200, {"observation": obs})
        peer2._http = lambda m, p, b=None, t=15.0: peer2._inner._http(m, p, b, t)
        import types as _t
        peer2._timed = _t.MethodType(f52.RealPeer._timed, peer2)
        peer2.sample_for_ms = lambda ms: None
        self.assertIsNone(peer2.actor_sample())

    def test_4_incertidumbre_desde_datos_no_pasa(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        out = Path(tmp.name) / "run"
        with tmp:
            verdict = f52.run_dry(out, peer_factory=lambda: _PeerRelojConJitter())
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["clock_uncertainty_ms"], 1500.0)
            self.assertEqual(manifest["clock_uncertainty_sample_n"], 20)
            self.assertNotEqual(verdict["criteria"]["P2"]["verdict"], "pasa", verdict)

    def test_4_residuos_reales_p95(self) -> None:
        peer = _real_peer_stub()
        peer._inner._raw_events = [
            {"kind": "state", "tick_ms": 100, "_arrival_ms": 1100.0},
            {"kind": "state", "tick_ms": 200, "_arrival_ms": 1300.0},
            {"kind": "state", "tick_ms": 300, "_arrival_ms": 1400.0},
        ]
        res = peer.clock_residuals_ms()
        self.assertEqual(sorted(res), [0.0, 100.0, 100.0])
        self.assertEqual(f52._p95(res), 100.0)

    def test_5_sondeo_incremental_con_log_que_crece(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            prof = Path(td)
            log = prof / "script_2026.log"
            line = ("20:00:00.000 SCRIPT    (I): [DSBX_F52] kind=state frame=%d "
                    "tick_ms=%d player_alive=1 loading=0 in_world=1 "
                    "menu_open=0 menu_id=-1 chat_open=0 "
                    "view=6130.0,7.7,7660.0 vdir=0.0,0.0,1.0 ppos=6130.0,6.0,7660.0\n")
            log.write_text((line % (1, 1000)) + (line % (2, 1100)), encoding="utf-8")
            peer = _real_peer_stub()
            peer._inner.client_profile = str(prof)
            peer._inner.now_ms = lambda: 5000.0
            peer._poll_probe()
            self.assertEqual(len(peer._inner._raw_events), 2)
            off1 = peer._inner._log_offsets[str(log)]
            self.assertEqual(off1, log.stat().st_size)
            with open(log, "a", encoding="utf-8") as fh:
                fh.write(line % (3, 1200))
            peer._poll_probe()
            self.assertEqual(len(peer._inner._raw_events), 3)
            self.assertGreater(peer._inner._log_offsets[str(log)], off1)
            self.assertEqual(peer._inner._log_offsets[str(log)], log.stat().st_size)


class _PeerTakeReadTardio(f52.FakePeer):
    """take_read sigue en rodando 2,5 s tras la parada (como la sonda
    real, que tarda en reflejar el terminal); api_take no tiene lag."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self._lag_until = None
        self._bypass_api = False

    def _set_state(self, state, origin=""):
        super()._set_state(state, origin)
        if state == "parada":
            self._lag_until = float(self._now) + 2500.0

    def take_read(self):
        if (self._lag_until is not None and not self._bypass_api
                and float(self._now) < self._lag_until
                and self.state == "parada"):
            return {"take": {"take_id": self.take_id or "",
                             "state": "rodando", "origin": "",
                             "t_ms": 0, "dur_ms": f52.CAM_DUR_MS,
                             "bad": []}}
        return super().take_read()

    def api_take(self):
        self._bypass_api = True
        try:
            return super().api_take()
        finally:
            self._bypass_api = False


# Lineas copiadas tal cual de la partida real f52_r1 (solo lectura,
# C:\tmp\dsbx-m1-noche\guarda\f52_r1\logs\server_script.log).
_REAL_DAMAGE_WRAPPED = (
    "02:38:00.164 SCRIPT       : string line = '[DSBX_QA_TAKE] "
    "kind=damage tick_ms=103951 "
    "uid=uid-de-prueba-0000000000000000000000000000= "
    "allow_damage=1 take_id=tk-00408e40af1daa4e-1 state=preparada'")
_REAL_TAKE_LINE = (
    '02:38:00.164 SCRIPT       : [DSBX_QA_TAKE] kind=take '
    'tick_ms=103951 read={"take":{"take_id":"tk-00408e40af1daa4e-1",'
    '"state":"preparada","origin":"","t_ms":0,"dur_ms":10000,'
    '"bad":[]}}')


def _strip_print_wrapper(line):
    import re as _re
    m = _re.match(r"^(.*SCRIPT\s*:\s*)string \w+ = '(.*)'$", line)
    return (m.group(1) + m.group(2)) if m else line


class TestRonda3(unittest.TestCase):
    def test_r3_1_tecla_doble_evento_y_input_40(self) -> None:
        import ctypes
        self.assertEqual(ctypes.sizeof(f52._INPUT), 40)
        self.assertEqual(ctypes.sizeof(f52._INPUTUNION), 32)
        down, up = f52.key_events(0x4F, 0x23, True)
        ext = f52.KEYEVENTF_EXTENDEDKEY
        self.assertEqual(down, [(0, 0x4F, f52.KEYEVENTF_SCANCODE | ext),
                                (0x23, 0x4F, ext)])
        self.assertEqual(up, [(0, 0x4F, f52.KEYEVENTF_SCANCODE
                               | f52.KEYEVENTF_KEYUP | ext),
                              (0x23, 0x4F, f52.KEYEVENTF_KEYUP | ext)])
        down2, up2 = f52.key_events(0x1C, 0x0D, False)
        self.assertEqual(down2, [(0, 0x1C, f52.KEYEVENTF_SCANCODE),
                                 (0x0D, 0x1C, 0)])
        self.assertEqual(up2[1], (0x0D, 0x1C, f52.KEYEVENTF_KEYUP))
        down3, _up3 = f52.key_events(0x01, 0x1B, False)
        self.assertEqual(down3[1], (0x1B, 0x01, 0))
        self.assertEqual(f52.KEY_HOLD_S, 0.08)

    def test_r3_2_print_expresion_y_lector_con_lineas_reales(self) -> None:
        import re as _re
        probe_dir = (QA_DIR / "probe" / "DayZSandbox_QA_F52"
                     / "scripts" / "5_Mission")
        for name in ("DSBX_QA_F52_Probe.c",
                     "DSBX_QA_F52_ServerProbe.c"):
            text = (probe_dir / name).read_text(encoding="utf-8")
            bare = _re.findall(r"Print\(\s*[A-Za-z_]\w*\s*\)", text)
            self.assertEqual(bare, [], "%s: Print(variable) %s" % (name, bare))
            self.assertIn('Print("" +', text, name)
        lines = [_strip_print_wrapper(_REAL_DAMAGE_WRAPPED),
                 _REAL_TAKE_LINE]
        takes, damages, _ftos = f52.parse_server_take_lines(lines)
        self.assertEqual(damages[0]["state"], "preparada")
        self.assertEqual(takes[0]["take"]["state"], "preparada")
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "server_script.log"
            log.write_text("\n".join(lines) + "\n", encoding="utf-8")
            parsed, err = f52_eval._parse_server_script_log(log, 0.0, 0.0)
            self.assertIsNone(err)
            self.assertEqual(parsed["damage_rows"][0]["state"],
                             "preparada")
            self.assertEqual(parsed["take_rows"][0]["take"]["state"],
                             "preparada")

    def test_r3_3_sonda_servidor_no_inunda(self) -> None:
        text = (QA_DIR / "probe" / "DayZSandbox_QA_F52" / "scripts"
                / "5_Mission" / "DSBX_QA_F52_ServerProbe.c").read_text(
                    encoding="utf-8")
        self.assertIn("m_LastTakeKey", text)
        self.assertIn('takeId + "|" + state + "|" + origin', text)
        self.assertIn(">= 100", text)
        self.assertNotIn(">= 500", text)
        self.assertNotIn("EmitDamage(takeId, state, changed)", text)

    def test_r3_4_reloj_p1_no_mediana(self) -> None:
        self.assertEqual(f52.clock_offset_ms([600.0] * 20 + [100.0]),
                         100.0)
        self.assertEqual(
            sorted(f52.clock_residuals_from_diffs(
                [100.0] + [600.0] * 20)),
            [0.0] + [500.0] * 20)
        peer = _real_peer_stub()
        peer._inner._raw_events = (
            [{"kind": "state", "tick_ms": 1000, "_arrival_ms": 1100.0}]
            + [{"kind": "state", "tick_ms": 1000 + i,
                "_arrival_ms": 1600.0 + i} for i in range(20)])
        self.assertEqual(sorted(peer.clock_residuals_ms()),
                         [0.0] + [500.0] * 20)
        peer._server_tick_diffs = [100.0] + [600.0] * 20
        self.assertEqual(peer.server_tick_offset_ms(), 100.0)
        self.assertIsNotNone(peer._lock())

    def test_r3_5_segundo_stop_lee_tras_terminal_y_3s(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        out = Path(tmp.name) / "run"
        with tmp:
            peer = _PeerTakeReadTardio()
            f52.run_dry(out, peer_factory=lambda: peer, takes=("T4",))
            t4 = json.loads((out / "takes" / "T4.json").read_text(
                encoding="utf-8"))
            after = t4["second_stop"]["after_take_read"]["take"]
            self.assertIn(after["state"], ("parada", "terminada"), t4)
            after_api = t4["second_stop"]["after_api_take"]["take"]
            self.assertEqual(after_api["state"], "parada", t4)

    def test_r3_6_gesto_en_t_cero(self) -> None:
        doc = f52.load_scene_doc()
        for ent in doc.get("entities") or []:
            if ent.get("id") == "act-02":
                self.assertEqual(ent["gestures"][0]["t"], 0.0)

    def test_r3_7_t1_t3_probe_y_actor_samples(self) -> None:
        tmp, out, verdict = _run_faults(takes=("T1", "T2", "T3"))
        with tmp:
            for name in ("T1", "T2", "T3"):
                self.assertTrue(
                    (out / "takes" / ("%s_probe.jsonl" % name)).is_file(),
                    name)
                data = json.loads(
                    (out / "takes" / ("%s.json" % name)).read_text(
                        encoding="utf-8"))
                samples = data.get("actor_samples") or []
                self.assertGreaterEqual(len(samples), 10, name)
                go_t = float(data["go"]["t_req_ms"])
                times = [float(s["t_ms"]) for s in samples]
                self.assertGreaterEqual(times[0], go_t, name)
                self.assertGreaterEqual(times[-1], go_t + 2900.0, name)


class TestTeclaManual(unittest.TestCase):
    LINE = ("03:38:48.269 SCRIPT       : [DSBX_F52_KEY] tick_ms=144352 raw_end=1 raw_ret=0 "
            "stop=1 stop_nofocus=1 chat=0 game_focus=1")

    def test_linea_real_de_la_sonda(self):
        ev = f52.parse_key_line(self.LINE)
        self.assertEqual((ev["tick_ms"], ev["raw_end"], ev["raw_ret"], ev["game_focus"]), (144352, 1, 0, 1))
        self.assertIsNone(f52.parse_key_line("[DSBX_F52] kind=state tick_ms=1"))

    def _peer(self, arrivals):
        peer = _real_peer_stub()
        peer._client_offset_ms = lambda: 1000.0
        calls = iter(arrivals)

        def poll():
            for line in next(calls, []):
                peer._key_events().append(f52.parse_key_line(line))
        peer._poll_probe = poll
        return peer

    def test_el_instante_es_el_de_la_tecla_y_no_el_del_aviso(self):
        vieja = self.LINE.replace("144352", "100")
        peer = self._peer([[vieja], [], [self.LINE]])
        with mock.patch.object(f52, "beep"), mock.patch.object(f52.time, "sleep"):
            kp = peer._wait_human_key("end", timeout_s=2.0)
        self.assertEqual((kp["t_press_ms"], kp["key"], kp["method"]), (145352.0, "kEnd", "tecla_fisica"))

    def test_sin_tecla_o_con_otra_tecla_no_hay_pulsacion(self):
        otra = self.LINE.replace("raw_end=1 raw_ret=0", "raw_end=0 raw_ret=1")
        peer = self._peer([[], [otra]])
        with mock.patch.object(f52, "beep"):
            self.assertIsNone(peer._wait_human_key("end", timeout_s=0.2))


class EngineKeyTests(unittest.TestCase):
    """Teclas por SyncedOverride: el runner deja la orden y el instante sale del log del cliente."""

    def _peer(self, tmp, answer):
        import threading
        import types
        peer = f52.RealPeer.__new__(f52.RealPeer)
        peer._inner = types.SimpleNamespace(client_profile=str(tmp), _stale_logs=set())
        lock = threading.Lock()
        peer._lock = lambda: lock
        peer._client_offset_ms = lambda: 1000.0
        order = Path(tmp) / "dsbx_qa_tecla.txt"

        def poll():
            if order.exists():
                answer(peer, order.read_text(encoding="ascii").split())
                order.unlink()
        peer._poll_probe = poll
        return peer

    def test_fin_usa_el_tick_en_que_salta_la_accion(self):
        def answer(peer, parts):
            self.assertEqual(parts, ["1", "end"])
            peer._key_events().append({"tick_ms": 5000, "raw_end": 0, "stop": 1, "game_focus": 1})
        with tempfile.TemporaryDirectory() as tmp:
            kp = self._peer(tmp, answer)._engine_key("end", timeout_s=1.0)
        self.assertEqual(kp, {"t_press_ms": 6000.0, "key": "kEnd", "method": "synced_override",
                              "target_window": "DayZ", "window_focused": True})

    def test_fin_que_no_llega_no_se_inventa(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(self._peer(tmp, lambda peer, parts: None)._engine_key("end", timeout_s=0.1))

    def test_chat_confirma_por_la_orden_hecha(self):
        def answer(peer, parts):
            (Path(peer._inner.client_profile) / "script_x.log").write_text(
                "SCRIPT : [DSBX_F52_ORDER] tick_ms=7000 seq=1 done=1\n", encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            kp = self._peer(tmp, answer)._engine_key("chat", timeout_s=1.0)
        self.assertEqual((kp["t_press_ms"], kp["method"]), (8000.0, "script_menu"))

if __name__ == "__main__":
    unittest.main()
