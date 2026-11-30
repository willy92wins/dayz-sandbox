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
