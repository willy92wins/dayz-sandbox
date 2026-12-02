"""S-perf #11: wp_legs_n por dest_reached (una vez por destino), cancel acotado opt-in y espera tras terminal sin limpieza."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path
from unittest import mock

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import s_perf_run  # noqa: E402

ACTOR_C = (QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Actor.c").read_text(encoding="utf-8")
PERF_C = (QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Perf.c").read_text(encoding="utf-8")


class ProbeTextTests(unittest.TestCase):
    def test_dest_reached_counts_once_per_destination(self) -> None:
        # El ROAM cuenta la primera entrada a < ARRIVE_M del destino y rearma m_DestArrived solo al mandar otro destino.
        self.assertEqual(len(re.findall(r"run\.m_DestArrived\s*=\s*true", ACTOR_C)), 1)
        self.assertEqual(len(re.findall(r"run\.m_DestReached\s*=\s*run\.m_DestReached\s*\+\s*1", ACTOR_C)), 1)
        self.assertRegex(ACTOR_C, r"if \(!run\.m_DestArrived && Dist3P0Y\(pos, run\.m_Wp, run\.m_P0\) < DSBX_QA_ACT_ARRIVE_M\)")
        self.assertIn("run.m_DestArrived = false;", ACTOR_C)

    def test_perf_wp_legs_from_dest_reached_only(self) -> None:
        self.assertIn("RoamDestReached(", PERF_C)
        self.assertNotIn("ROAM_LEG_MIN_M", PERF_C)
        self.assertNotIn("m_LegAnchor", PERF_C)

    def test_probe_early_cut_is_off_when_s_perf_opts_in(self):
        # fa9e8b5 (02-dic): el cierre anticipado de S3 cortaba el clap de S-perf a ~3 s y PRF-02 fallaba.
        src = (Path(__file__).resolve().parents[1] / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission"
               / "DSBX_QA_X_Actor.c").read_text(encoding="utf-8")
        self.assertIn("bool cutEarly = req.m_OnFinish == 0 && req.m_CancelRetryMs <= 0.0;", src)
        self.assertEqual(src.count("if (cutEarly && "), 2)
        self.assertEqual(src.count("if (req.m_OnFinish == 0 && StickyAdditiveKey"), 0)

    def test_cancel_retry_is_opt_in(self) -> None:
        self.assertIn("m_CancelRetryMs = 0.0;", ACTOR_C)
        self.assertIn("req.m_CancelRetryMs > 0.0", ACTOR_C)
        self.assertEqual(s_perf_run.ACTOR_EMOTE_NUMS["cancel_retry_ms"], 400.0)


class _Out:
    def __init__(self, state: str) -> None:
        self.status = "done"
        self.payload = {"str": {"state": state}}


class UncleanWaitTests(unittest.TestCase):
    def _maintain_once(self, cyc: dict) -> float:
        drv = s_perf_run._ActorDriver(mock.Mock(), "fixture", 4)
        drv.emotes = [{"actor_id": "a1", "job": "j1", "next_poll": 0.0, "next_start": 0.0}]
        with mock.patch.object(s_perf_run, "_read_job", return_value=_Out("done")), \
                mock.patch.object(s_perf_run, "_free_job"), \
                mock.patch.object(s_perf_run, "_record_emote_cycle", return_value=cyc), \
                mock.patch.object(s_perf_run.time, "monotonic", return_value=100.0):
            drv.maintain(False)
        self.assertEqual(drv.emotes[0]["job"], "")
        return drv.emotes[0]["next_start"] - 100.0

    def test_clean_terminal_restarts_after_normal_delay(self) -> None:
        d = self._maintain_once({"cancel_req_tick_ms": 1000.0, "cancel_clean_b": 1})
        self.assertAlmostEqual(d, s_perf_run.EMOTE_RESTART_DELAY_S)

    def test_unclean_terminal_waits_longer(self) -> None:
        d = self._maintain_once({"cancel_req_tick_ms": 1000.0, "cancel_clean_b": 0})
        self.assertAlmostEqual(d, s_perf_run.EMOTE_UNCLEAN_WAIT_S)

    def test_no_marks_keeps_normal_delay(self) -> None:
        d = self._maintain_once({})
        self.assertAlmostEqual(d, s_perf_run.EMOTE_RESTART_DELAY_S)

    def test_cycle_row_carries_cancel_timing(self) -> None:
        ctx = mock.Mock()
        out = mock.Mock()
        out.status = "done"
        out.payload = {"str": {"state": "done"}, "num": {"pages_n": 1, "rows_total_n": 1, "end_tick_ms": 9000.0},
                       "rows": [{"req_tick_ms": 1000.0, "start_tick_ms": 1100.0, "cancel_req_tick_ms": 7100.0,
                                 "cleanup_tick_ms": 7600.0, "end_tick_ms": 7700.0}]}
        row = s_perf_run._record_emote_cycle(ctx, "j", out, "a1")
        self.assertEqual(row["cancel_clean_b"], 1)
        self.assertAlmostEqual(row["cancel_to_cleanup_ms"], 500.0)
        self.assertAlmostEqual(row["cancel_to_end_ms"], 600.0)
        out.payload["rows"][0]["cleanup_tick_ms"] = 0.0
        row = s_perf_run._record_emote_cycle(ctx, "j", out, "a1")
        self.assertEqual(row["cancel_clean_b"], 0)
        self.assertIsNone(row["cancel_to_cleanup_ms"])


if __name__ == "__main__":
    unittest.main()
