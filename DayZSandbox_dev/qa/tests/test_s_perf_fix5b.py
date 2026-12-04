"""Partida real S-perf 03:16 (a44104d): PRF-02 solo por el callback 1101 (huecos de la cadena de gestos).

Los huecos eran: sondeo del job de gesto cada 1.5 s, snapshots (~1-2 s) sin mantenimiento de la cadena y
primeras filas de la ventana sin gesto (orden recien dada). Pruebas sin DayZ.
"""
from __future__ import annotations

import inspect
import types
import unittest
from unittest import mock


class EmoteChainGapTests(unittest.TestCase):

    def test_constants_bound_the_restart_gap(self):
        from qa import s_perf_run as r
        self.assertLessEqual(r.ACTOR_EMOTE_POLL_S, 0.5)
        self.assertGreaterEqual(r.EMOTE_SETTLE_S, 1.0)

    def test_start_waits_for_emotes_to_take_effect_only_when_there_are_emotes(self):
        from qa import s_perf_run as r
        sleeps = []

        def fake_call(ctx, verb, strs=None, nums=None, **kw):
            return types.SimpleNamespace(status="done", reason="", op_id="o", payload={"str": {"job": "j1"}})

        for n, expect in ((0, 0), (1, 0), (2, 1), (4, 1)):
            sleeps.clear()
            drv = r._ActorDriver(mock.MagicMock(), "inc1", n)
            with mock.patch.object(r, "_actor_call", fake_call), mock.patch.object(r.time, "sleep", sleeps.append):
                drv.start()
            self.assertEqual(len(drv.emotes), n // 2)
            self.assertEqual(sum(1 for s in sleeps if s == r.EMOTE_SETTLE_S), expect if n >= 2 else 0, n)

    def test_snapshots_keep_the_chain_alive_including_the_final_one(self):
        from qa import s_perf_run as r
        src = inspect.getsource(r._run_window)
        self.assertIn("_poll_and_maintain", src)
        self.assertIn("_maintain_only", src)
        self.assertNotIn("poll_cb=None", src)
        # el snapshot final no puede leer el job de la ventana (cerraria la ventana)
        body = src.split("def _maintain_only")[1].split("def _poll_and_maintain")[0]
        self.assertNotIn("_poll_if_due", body)
        self.assertIn("driver.maintain", body)

    def test_maintain_restarts_a_finished_emote_immediately(self):
        from qa import s_perf_run as r
        started = []

        def fake_call(ctx, verb, strs=None, nums=None, **kw):
            started.append(verb)
            return types.SimpleNamespace(status="done", reason="", op_id="o", payload={"str": {"job": "j2"}})

        drv = r._ActorDriver(mock.MagicMock(), "inc1", 2)
        drv.emotes = [{"actor_id": "a1", "job": "j1", "next_poll": 0.0, "next_start": 0.0}]
        done = types.SimpleNamespace(status="done", reason="", op_id="o", payload={"str": {"state": "done"}})
        with mock.patch.object(r, "_read_job", return_value=done), mock.patch.object(r, "_free_job"), \
                mock.patch.object(r, "_actor_call", fake_call), mock.patch.object(r, "EMOTE_RESTART_DELAY_S", 0.0):
            drv.maintain(allow_new=True)
        self.assertEqual(started, ["act_emote_run"])
        self.assertEqual(drv.emotes[0]["job"], "j2")

    def test_no_poll_before_first_poll_delay_and_fast_after(self):
        from qa import s_perf_run as r
        self.assertGreaterEqual(r.EMOTE_FIRST_POLL_S, 1.5)
        self.assertLessEqual(r.ACTOR_EMOTE_POLL_S, 0.2)
        reads = []
        running = types.SimpleNamespace(status="done", reason="", op_id="o", payload={"str": {"state": "running"}})
        drv = r._ActorDriver(mock.MagicMock(), "inc1", 2)
        now = r.time.monotonic()
        drv.emotes = [{"actor_id": "a1", "job": "j1", "next_poll": now + r.EMOTE_FIRST_POLL_S, "next_start": now}]
        with mock.patch.object(r, "_read_job", side_effect=lambda *a, **k: reads.append(1) or running):
            drv.maintain(allow_new=True)
            self.assertEqual(reads, [])
            drv.emotes[0]["next_poll"] = 0.0
            drv.maintain(allow_new=True)
        self.assertEqual(len(reads), 1)
        self.assertLess(drv.emotes[0]["next_poll"] - r.time.monotonic(), r.ACTOR_EMOTE_POLL_S + 0.05)


    def test_restart_waits_delay_and_window_poll_has_priority(self):
        from qa import s_perf_run as r
        self.assertGreaterEqual(r.EMOTE_RESTART_DELAY_S, 0.2)
        self.assertGreaterEqual(r.WINDOW_POLL_GUARD_S, 0.6)
        base = float(r.ACTOR_EMOTE_NUMS["finish_timeout_ms"])  # #12: ya no es 15 s (0da68e5: 5 s)`n        self.assertEqual(r._first_emote_finish_ms(0, 2), base)
        # Sin desfase por finish_timeout: el clap acaba solo a los 3,0 s (f3924d8) y
        # acortar el timeout solo cancelaria el primer gesto antes de su fin natural.
        self.assertEqual(r._first_emote_finish_ms(1, 2), base)
        self.assertEqual(r._first_emote_finish_ms(0, 1), base)
        src = open(r.__file__, encoding="utf-8").read()
        self.assertNotIn("driver.maintain(allow_new=terminal is None", src)
        self.assertGreaterEqual(src.count("if _maintain_ok():") + src.count("if _maintain_ok_main():"), 4)


if __name__ == "__main__":
    unittest.main()
