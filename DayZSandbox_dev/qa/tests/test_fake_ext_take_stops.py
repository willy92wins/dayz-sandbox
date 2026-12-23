"""Peer falso de S-toma: que hace una parada (o la salida de seguridad) con lo que quedaba en marcha.

El oraculo exige estas reglas en las filas crudas; sin ellas el gate offline no podia dar PASA."""

import json
import types
import unittest
from unittest import mock

import fake_ext_take
import s_toma_mutants
import s_toma_run
import wire
from fake_ext_take import TakeFakeExt


class _Take(TakeFakeExt):
    """La extension con las filas en una lista; del peer solo usa el reloj, el frame y el lease."""

    def __init__(self, role):
        self.rows, self.now, self.lease = [], 0.0, True
        self.peer = types.SimpleNamespace(
            frame=0, role=role, lease_ms=3000.0, local_ms=lambda: self.now,
            lease_valid=lambda: self.lease, lease_age_ms=lambda: 3050.0)
        self.role, self.epoch, self.takes, self.arms = role, 1, {}, {}
        self.srv_obs, self.cli_watch, self.state_seq = {}, {}, 0
        self.jobs = types.SimpleNamespace(get_state=lambda jid: "running")

    def _append_srv(self, jid, t, tick, kind, subj="", so="", frame=None, **v):
        self.rows.append(dict(v, tick=tick, kind=kind, subj=subj, so=so))

    def _send_rpc(self, *_a, **_k):
        pass


def _take(ext, **over):
    t = ext._new_take("toma")
    t.update(arm_jid="arm", srv_jid="srv", go_send_tick=1000.0, disp_tick=1000.0, **over)
    return t


def _actor2(ext, t, tick):
    ext.rows.clear()
    ext._emit_srv_observer_at(t, "srv", tick, int(tick))
    row = [r for r in ext.rows if r["kind"] == "act_sample" and r["subj"] == "actor_2"][0]
    return row["v5"], row["v6"], row["v7"], row["v9"]


class TakeStopTests(unittest.TestCase):
    def test_stop_ends_the_running_gesture(self):
        ext = _Take("server")
        t = _take(ext, stop_tick=1600.0)
        self.assertEqual(_actor2(ext, t, 1500.0), (1.0, 1051.0, 13.0, 0.0))
        self.assertEqual(_actor2(ext, t, 1616.0), (0.0, 0.0, 0.0, 0.0))

    def test_pending_gesture_mutant_keeps_the_request_and_then_runs_it(self):
        ext = _Take("server")
        t = _take(ext, stop_tick=4000.0, pending_not_cancelled=True)
        self.assertEqual(_actor2(ext, t, 4100.0), (1.0, 1051.0, 13.0, 1.0))
        self.assertEqual(_actor2(ext, t, 4300.0), (1.0, 1000.0, 1.0, 0.0))
        t["pending_not_cancelled"] = False
        self.assertEqual(_actor2(ext, t, 4100.0), (0.0, 0.0, 0.0, 0.0))

    def test_stop_before_go_cancels_the_scheduled_dispatch(self):
        for stopped in (True, False):
            ext = _Take("server")
            t = _take(ext, mode="common_time")
            if stopped:
                t.update(stop_tick=500.0, terminal_emitted=True)
            ext.now = 1010.0
            with mock.patch.object(ext, "_emit_go") as go, \
                    mock.patch.object(ext, "_emit_dispatch") as disp:
                ext.on_tick(1.0 / 60.0)
            self.assertEqual((go.called, disp.called), (not stopped, not stopped))
            if stopped:
                self.assertEqual(_actor2(ext, t, 1100.0)[0], 0.0)

    def test_dead_man_terminal_reports_the_real_lease_age(self):
        ext = _Take("server")
        for origin, age in (("hombre_muerto", 3050.0), ("web", 120.0)):
            ext.rows.clear()
            t = _take(ext, stop_tick=1600.0, terminal_emitted=False)
            ext._emit_stop_rows(t, origin, 1.0)
            self.assertEqual([r["v4"] for r in ext.rows if r["kind"] == "take_terminal"], [age])

    def test_every_take_mutant_fits_the_wire_and_changes_the_take(self):
        def armed(fault):
            srv = _Take("server")
            srv.jobs.start_job = lambda *_a: ""
            srv.jobs.fill_start_read = lambda *_a: {}
            raw = wire.parse_qa_fault(wire.format_qa_fault(fault)) if fault else ""
            srv._arm({"op_id": "arm", "qa_fault": raw}, {"mode": "rpc", "take_id": "toma"}, {})
            return {k: v for k, v in srv.takes["toma"].items() if k != "fault"}

        healthy = armed("")
        # Estos dos no van en `take_arm`: uno reinicia el epoch y el otro va en `take_key_op`.
        elsewhere = {"peer_reiniciado_en_toma", "conflicto_tecla_ignorado"}
        for name in set(s_toma_mutants.EXPECTED_MUTANTS) - elsewhere:
            with self.subTest(name):
                self.assertNotEqual(armed(s_toma_run.WIRE_FAULTS.get(name, name)), healthy)

    def test_camera_mutants_armed_in_the_server_reach_the_client(self):
        """Se inyectan en `take_arm` (servidor); sin viajar en el RPC, el cliente no hacia nada y el mutante daba PASA."""
        seen = {}
        for fault in ("", "fase_muestreo_desplazada", "traza_cam_incompleta", "cam_desviada_b6"):
            srv, cli = _Take("server"), _Take("client")
            srv.jobs.start_job = lambda *_a: ""
            srv.jobs.fill_start_read = lambda *_a: {}
            tc = cli._new_take("toma")
            tc["cli_jid"] = "cli"
            cli.cli_watch["cli"] = ("toma", tc)
            cam = []
            cli._append_cli = lambda _j, _t, tick, kind, **v: cam.append((tick, v)) if kind == "frame_sample" else None
            srv._send_rpc = lambda kind, payload: cli.on_rpc(kind, json.loads(json.dumps(payload)))
            srv.now = cli.now = 1000.0
            srv._arm({"op_id": "arm", "qa_fault": fault}, {"mode": "rpc", "take_id": "toma"}, {})
            for frame in range(1, 151):
                srv.now = cli.now = 1000.0 + frame * 20.0
                srv.peer.frame = cli.peer.frame = frame
                srv.on_tick(0.02)
                cli._emit_cli_tick(cli.now)
            on = [(tick, v) for tick, v in cam if v["sandbox"] == 1.0]
            seen[fault] = (round(tc["go_recv_tick"] - on[0][0]), len(cam), round(on[-1][1]["pos"][0], 2))
        healthy = seen[""]
        self.assertLessEqual(healthy[0], 0)
        self.assertGreaterEqual(seen["fase_muestreo_desplazada"][0], 120)
        self.assertEqual(healthy[1] - seen["traza_cam_incompleta"][1], 50)
        self.assertAlmostEqual(seen["cam_desviada_b6"][2] - healthy[2], 0.85, places=1)

    def test_client_dates_the_stop_with_its_own_clock(self):
        ext = _Take("client")
        t = _take(ext, go_deliver_tick=1000.0)
        ext.now = 4343.0
        ext.on_rpc(fake_ext_take.RPC_STOP, {"take_id": "toma", "origin": "web", "stop_tick": 4000.0})
        self.assertEqual(t["stop_tick"], 4343.0)

    def test_client_safety_exit_is_terminal_after_reconnecting(self):
        ext = _Take("client")
        t = _take(ext, cli_jid="cli", go_deliver_tick=1000.0)
        ext._append_cli = lambda *_a, **_k: None
        ext.cli_watch["cli"] = ("toma", t)
        seen = []
        ext._emit_cli_frame = lambda _t, _jid, _now, active=False: seen.append(active)
        for ext.now, ext.lease in ((1500.0, True), (2000.0, False), (2500.0, True)):
            ext._emit_cli_tick(ext.now)
        self.assertEqual(seen, [True, False, False])
        self.assertEqual(t["stop_tick"], 2000.0)


if __name__ == "__main__":
    unittest.main()
