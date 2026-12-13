"""Synthetic CAM-03 diagnostics. Does not run or replace the evaluator."""

from __future__ import annotations

import json
from math import dist
from statistics import median


def summarize(command_ms, observed, reference, end_ms, wall_ms=None):
    """Report separate legacy steps, aligned path residuals, and capture cadence."""
    if len(command_ms) != len(observed) or len(observed) != len(reference):
        raise ValueError("one observation and one reference per command row")
    if wall_ms is not None and len(wall_ms) != len(observed):
        raise ValueError("one wall timestamp per observation")
    steps = [dist(a, b) for a, b in zip(observed, observed[1:])]
    median_step = median(steps) if steps else None
    residuals = []
    for i in range(2, len(observed)):
        if max(command_ms[i - 1], command_ms[i]) > end_ms + 1e-6:
            continue
        observed_delta = tuple(b - a for a, b in zip(observed[i - 1], observed[i]))
        expected_delta = tuple(b - a for a, b in zip(reference[i - 2], reference[i - 1]))
        residuals.append({"row": i, "residual": dist(observed_delta, expected_delta)})
    wall_intervals = None
    if wall_ms is not None:
        wall_intervals = [b - a for a, b in zip(wall_ms, wall_ms[1:])]
        if any(interval <= 0 for interval in wall_intervals):
            raise ValueError("wall timestamps must be strictly increasing")
    return {
        "legacy_max_step": max(steps, default=None),
        "legacy_median_step": median_step,
        "legacy_step_ratio": max(steps) / median_step if median_step else None,
        "aligned_rows": [pair["row"] for pair in residuals],
        "max_path_residual": max((pair["residual"] for pair in residuals), default=None),
        "max_wall_interval_ms": max(wall_intervals or (), default=None),
    }


def fixtures():
    regular = (0, 10, 20, 30, 40, 50)
    hitch = (0, 10, 20, 60, 70, 80)
    pause_time = (0, 10, 20, 30, 40, 50, 60)
    pause_reference = (0, 10, 20, 20, 30, 40, 50)
    pause_wall = (0, 10, 20, 50, 60, 70, 80)
    hitch_observed = (0, 0, 10, 20, 60, 70)
    return {
        "fixed_linear": (regular, (0, 0, 10, 20, 30, 40), regular, 50, regular),
        "long_frame": (hitch, hitch_observed, hitch, 80, hitch),
        "position_jump": (regular, (0, 0, 10, 70, 30, 40), regular, 50, regular),
        "pause_and_end": (pause_time, (-50, 0, 10, 20, 20, 30, 999), pause_reference, 50, pause_wall),
        "drift_during_pause": (
            pause_time, (-50, 0, 10, 20, 23, 30, 999), pause_reference, 50, pause_wall,
        ),
        "unmeasured_wall_clock": (hitch, hitch_observed, hitch, 80, None),
    }


def main():
    report = {}
    for case, (command, observed_x, reference_x, end, wall) in fixtures().items():
        observed = [(x, 0, 0) for x in observed_x]
        reference = [(x, 0, 0) for x in reference_x]
        report[case] = summarize(command, observed, reference, end, wall)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
