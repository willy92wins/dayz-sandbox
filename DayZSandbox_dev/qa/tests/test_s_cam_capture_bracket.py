import unittest
from types import SimpleNamespace
from unittest import mock

import s_cam_run


def _out(dt, job="J", state="running"):
    return SimpleNamespace(payload={"str": {"cam_job_id": job, "cam_job_state": state}, "num": {"cam_dtsum_ms": dt}})


class CaptureBracketTests(unittest.TestCase):
    def run_seq(self, dts, states=None):
        outs = iter([_out(d) for d in dts])
        with mock.patch.object(s_cam_run.time, "sleep"):
            return s_cam_run._poll_capture_bracket(None, "J", reader=lambda: next(outs))

    def test_picks_first_pair_with_valid_mid_and_span(self):
        pre, post = self.run_seq([1200, 1447, 1694, 1941, 2188, 2435])
        # pares: (1694,1941) medio 1817 fuera; (1941,2188) medio 2064 ok
        self.assertEqual(pre.payload["num"]["cam_dtsum_ms"], 1941)
        self.assertEqual(post.payload["num"]["cam_dtsum_ms"], 2188)

    def test_skips_pair_whose_span_is_too_wide(self):
        pre, post = self.run_seq([1700, 1950, 2000 + 0, 2240])
        # (1700,1950) medio 1825 fuera; (1950,2000) ancho 50 medio 1975 ok
        self.assertEqual((pre.payload["num"]["cam_dtsum_ms"], post.payload["num"]["cam_dtsum_ms"]), (1950, 2000))
        pre, post = self.run_seq([1800, 2052, 2290, 2536])
        # (1800,2052) ancho 252 > 245 se salta; (2052,2290) medio 2171 fuera; devuelve la ultima antes de pasarse
        self.assertEqual(pre.payload["num"]["cam_dtsum_ms"], 2052)

    def test_returns_last_pair_when_job_stops(self):
        outs = iter([_out(1500), _out(1750), _out(0, state="done")])
        with mock.patch.object(s_cam_run.time, "sleep"):
            pre, post = s_cam_run._poll_capture_bracket(None, "J", reader=lambda: next(outs))
        self.assertEqual(post.payload["str"]["cam_job_state"], "done")

    def test_accepts_span_249_and_waits_through_not_running_start(self):
        outs = iter([_out(0, state="queued"), _out(1800), _out(2049)])
        with mock.patch.object(s_cam_run.time, "sleep"):
            pre, post = s_cam_run._poll_capture_bracket(None, "J", reader=lambda: next(outs))
        self.assertEqual((pre.payload["num"]["cam_dtsum_ms"], post.payload["num"]["cam_dtsum_ms"]), (1800, 2049))


if __name__ == "__main__":
    unittest.main()
