import types
import unittest
from unittest import mock


class FreeAfterStartTests(unittest.TestCase):
    def test_next_emote_is_requested_before_job_free(self):
        from qa import s_perf_run as r
        order = []

        def fake_call(ctx, verb, strs=None, nums=None, **kw):
            order.append(verb)
            return types.SimpleNamespace(status="done", reason="", op_id="o", payload={"str": {"job": "j2"}})

        drv = r._ActorDriver(mock.MagicMock(), "inc1", 2)
        drv.emotes = [{"actor_id": "a1", "job": "j1", "next_poll": 0.0, "next_start": 0.0}]
        done = types.SimpleNamespace(status="done", reason="", op_id="o", payload={"str": {"state": "done"}})
        with mock.patch.object(r, "_read_job", return_value=done), \
                mock.patch.object(r, "_record_emote_cycle", return_value={"cancel_req_tick_ms": 1.0, "cancel_clean_b": 1}), \
                mock.patch.object(r, "_free_job", side_effect=lambda *a, **k: order.append("job_free")), \
                mock.patch.object(r, "_actor_call", fake_call), mock.patch.object(r, "EMOTE_RESTART_DELAY_S", 0.0):
            drv.maintain(allow_new=True)
        self.assertEqual(order, ["act_emote_run", "job_free"])
        self.assertEqual(drv.emotes[0]["job"], "j2")

    def test_unclean_terminal_still_waits_and_frees(self):
        from qa import s_perf_run as r
        order = []
        drv = r._ActorDriver(mock.MagicMock(), "inc1", 2)
        drv.emotes = [{"actor_id": "a1", "job": "j1", "next_poll": 0.0, "next_start": 0.0}]
        done = types.SimpleNamespace(status="done", reason="", op_id="o", payload={"str": {"state": "done"}})
        with mock.patch.object(r, "_read_job", return_value=done), \
                mock.patch.object(r, "_record_emote_cycle", return_value={"cancel_req_tick_ms": 1.0, "cancel_clean_b": 0}), \
                mock.patch.object(r, "_free_job", side_effect=lambda *a, **k: order.append("job_free")), \
                mock.patch.object(r, "_actor_call", side_effect=lambda *a, **k: order.append("start")):
            drv.maintain(allow_new=True)
        self.assertEqual(order, ["job_free"])
        self.assertEqual(drv.emotes[0]["job"], "")
        self.assertGreater(drv.emotes[0]["next_start"], r.time.monotonic() + 1.0)


if __name__ == "__main__":
    unittest.main()


class SnapshotPreGuardTests(unittest.TestCase):
    def test_main_loop_maintain_respects_next_checkpoint(self):
        import inspect
        from qa import s_perf_run as r
        src = open(r.__file__, encoding='utf-8').read()
        # #13 paso de guarda fija por pase (1,3 s) a guarda adaptativa por operacion (guard-prf02).
        self.assertGreaterEqual(r.MAINT_OP_GUARD_S, 0.6)
        self.assertAlmostEqual(r.SNAP_PRE_GUARD_S, r.MAINT_OP_GUARD_S)
        self.assertIn('def _maintain_ok_main', src)
        self.assertIn('(cp_times[cp_idx] - time.monotonic()) < MAINT_OP_GUARD_S', src)
        maintain = inspect.getsource(r._ActorDriver.maintain)
        self.assertIn('if not self._fits(deadline):', maintain)
        self.assertIn('_flush_frees', maintain)
        window = inspect.getsource(r._run_window)
        self.assertIn('deadline=_maintenance_deadline()', window)
        # dentro de un snapshot maintain sigue por poll_cb (_maintain_ok, sin guard de checkpoint)
        body = window.split('def _poll_and_maintain')[1].split('while True:')[0]
        self.assertIn('_maintain_ok()', body)
        self.assertNotIn('_maintain_ok_main', body)

