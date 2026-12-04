"""S-perf runner: S0 espera al jugador director (partida Willy 29-nov 13:13: preflight_rejected_no_director_player)."""
import unittest
from types import SimpleNamespace

import s_perf_run


class WaitDirectorTests(unittest.TestCase):
    def _run(self, seq, **kw):
        calls = []
        naps = []
        it = iter(seq)

        def fake_preflight(ctx, fixture, *, fault=None):
            calls.append(1)
            status, reason = next(it)
            return SimpleNamespace(status=status, reason=reason, op_id="x")

        orig = s_perf_run._preflight
        s_perf_run._preflight = fake_preflight
        try:
            out = s_perf_run._preflight_wait_director(None, {}, sleep=naps.append, **kw)
        finally:
            s_perf_run._preflight = orig
        return out, len(calls), naps

    def test_retries_until_director_arrives(self):
        out, n, naps = self._run([("rejected", "no_director_player")] * 3 + [("done", "")], wait_s=60, retry_s=5)
        self.assertEqual((out.status, n, len(naps)), ("done", 4, 3))

    def test_other_rejection_is_not_retried(self):
        out, n, naps = self._run([("rejected", "missing_class:X")], wait_s=60, retry_s=5)
        self.assertEqual((out.reason, n, len(naps)), ("missing_class:X", 1, 0))

    def test_gives_up_after_wait(self):
        out, n, naps = self._run([("rejected", "no_director_player")] * 20, wait_s=10, retry_s=5)
        self.assertEqual((out.reason, n, len(naps)), ("no_director_player", 3, 2))

    def test_run_and_mutant_parts_use_the_waiting_preflight(self):
        import inspect
        for fn in (s_perf_run._run_run_part, s_perf_run._run_mutant_part):
            src = inspect.getsource(fn)
            self.assertIn("_preflight_wait_director(ctx, fixture)", src)


if __name__ == "__main__":
    unittest.main()