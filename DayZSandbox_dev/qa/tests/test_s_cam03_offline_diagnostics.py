"""CLI and vector controls for the synthetic CAM-03 sidecar."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

from s_cam03_offline_diagnostics import fixtures, summarize


SIDE_CAR = QA_DIR / "s_cam03_offline_diagnostics.py"


class Cam03DiagnosticTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = subprocess.run(
            [sys.executable, str(SIDE_CAR)], check=True, capture_output=True, text=True,
        )
        cls.report = json.loads(result.stdout)

    def test_long_frame_separates_path_and_cadence(self):
        fixed, hitch = (self.report[name] for name in ("fixed_linear", "long_frame"))
        self.assertEqual((fixed["legacy_step_ratio"], hitch["legacy_step_ratio"]), (1, 4))
        self.assertEqual((fixed["max_path_residual"], hitch["max_path_residual"]), (0, 0))
        self.assertEqual((fixed["max_wall_interval_ms"], hitch["max_wall_interval_ms"]), (10, 40))

    def test_position_jump_is_not_a_cadence_spike(self):
        case = self.report["position_jump"]
        self.assertEqual(case["max_path_residual"], 50)
        self.assertEqual(case["max_wall_interval_ms"], 10)

    def test_compare_two_in_window_endpoints_and_keep_pause(self):
        quiet = self.report["pause_and_end"]
        drift = self.report["drift_during_pause"]
        self.assertEqual(quiet["aligned_rows"], [2, 3, 4, 5])
        self.assertEqual((quiet["max_path_residual"], drift["max_path_residual"]), (0, 3))
        self.assertEqual(quiet["legacy_max_step"], 969)

    def test_pause_fixtures_advance_clock_without_advancing_reference(self):
        for name in ("pause_and_end", "drift_during_pause"):
            with self.subTest(name=name):
                times, _, reference, _, _ = fixtures()[name]
                self.assertTrue(all(b > a for a, b in zip(times, times[1:])))
                self.assertEqual(reference[2], reference[3])

    def test_missing_wall_clock_is_not_inferred(self):
        self.assertIsNone(self.report["unmeasured_wall_clock"]["max_wall_interval_ms"])

    def test_equal_step_length_does_not_hide_wrong_direction(self):
        commands = [0, 10, 20]
        observed = [(0, 0, 0), (0, 0, 0), (0, 10, 0)]
        reference = [(0, 0, 0), (10, 0, 0), (10, 10, 0)]
        self.assertAlmostEqual(summarize(commands, observed, reference, 20)["max_path_residual"],
                               200 ** 0.5)

    def test_no_aligned_data_is_not_a_zero_residual(self):
        one = [(0, 0, 0)]
        result = summarize([0], one, one, 20)
        self.assertIsNone(result["max_path_residual"])
        self.assertEqual(result["aligned_rows"], [])
        self.assertIsNone(result["legacy_max_step"])


if __name__ == "__main__":
    unittest.main()
