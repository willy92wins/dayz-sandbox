"""Declaracion de mutantes y codigos qa_fault de S-tiempo (brief §6, F0.3-0 §5.2)."""

import wire

EXPECTED_MUTANTS = {
    "forecast_only_overcast": {
        "expected_exit_code": 1,
        "must_fail_checks": ["ENV-02"],
        "allowed_non_pass": {"ENV-01": ["missing"]},
    },
    "forecast_only_fog": {
        "expected_exit_code": 1,
        "must_fail_checks": ["ENV-02"],
        "allowed_non_pass": {"ENV-01": ["missing"]},
    },
    "forecast_only_rain": {
        "expected_exit_code": 1,
        "must_fail_checks": ["ENV-02"],
        "allowed_non_pass": {"ENV-01": ["missing"]},
    },
    "time_drift": {
        "expected_exit_code": 1,
        "must_fail_checks": ["ENV-01"],
        "allowed_non_pass": {"ENV-02": ["missing"]},
    },
    "time_blip": {
        "expected_exit_code": 1,
        "must_fail_checks": ["ENV-01"],
        "allowed_non_pass": {"ENV-02": ["missing"]},
    },
    "bypass_range_gate": {
        "expected_exit_code": 1,
        "must_fail_checks": ["ENV-04"],
        "allowed_non_pass": {},
    },
}

EXPECTED_HARNESS_TESTS = {}

QA_FAULT_MUTANTS = (
    "forecast_only_overcast",
    "forecast_only_fog",
    "forecast_only_rain",
    "time_drift",
    "time_blip",
)

QA_FAULT_WIRE_CODES = {
    name: wire.format_qa_fault(name)
    for name in EXPECTED_MUTANTS
}
