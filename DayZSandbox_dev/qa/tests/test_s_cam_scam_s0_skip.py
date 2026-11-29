"""SCAM-S0 desacoplado: sin operador el runner corre CAM-01..10 y S0 queda missing.

La corrida usa los peers falsos reales (``fake_peer.py`` + ``fake_ext_cam.py``)
en ``--build offline``; no se fabrica ningun DoF ni se escribe OPERATOR_DONE.
"""

import argparse
import json
import os
import tempfile
import unittest
from pathlib import Path

import gate_core
import s_cam_run

SKIP_ENV = "DSBX_QA_SCAM_S0_SKIP"


def _args(**overrides):
    args = argparse.Namespace(
        build="offline",
        both=True,
        ttl_ms=gate_core.DEFAULT_TTL_MS,
        retry_ms=gate_core.DEFAULT_RETRY_MS,
        lease_ms=gate_core.DEFAULT_LEASE_MS,
        hold_ms=gate_core.DEFAULT_HOLD_MS,
        seed=gate_core.DEFAULT_SEED,
        peer_timeout=20.0,
        pbo=None,
        fault=None,
        oracle_commit=None,
        server_profile=None,
        client_profile=None,
        product_pbo=None,
    )
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


def _scenario(part_dir):
    path = Path(part_dir) / "samples" / "scenario.jsonl"
    text = path.read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _checks(verdict):
    return {check["id"]: check for check in verdict["checks"]}


class ScamS0SkipTests(unittest.TestCase):
    def test_skip_env_runs_phases_and_leaves_scam_s0_missing(self):
        prev = os.environ.get(SKIP_ENV)
        os.environ[SKIP_ENV] = "1"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp) / "ev"
                verdict = s_cam_run.run_part(_args(), base, [], "run")
                part = base / "run"
                rows = [r for r in _scenario(part) if r.get("phase") == "SCAM-S0"]

                self.assertFalse((part / "OPERATOR_DONE").exists())
                self.assertFalse(any(r.get("ev") == "operator_done" for r in rows))
                timeouts = [r for r in rows if r.get("ev") == "operator_timeout"]
                self.assertEqual(len(timeouts), 1)
                self.assertEqual(timeouts[0].get("action"), "confirm_dof_and_windowed")
                dof = [r for r in rows if r.get("ev") == "dof_config"]
                self.assertEqual(len(dof), 1)
                self.assertIs(dof[0].get("accredited_b"), False)

                checks = _checks(verdict)
                self.assertEqual(sorted(checks), [f"CAM-{i:02d}" for i in range(1, 11)])
                for cid, check in checks.items():
                    self.assertFalse(
                        str(check["detail"]).startswith("internal:"), f"{cid}: {check}"
                    )
                for cid in ("CAM-07", "CAM-08"):
                    self.assertEqual(checks[cid]["status"], "missing", verdict)
                    self.assertIn(
                        checks[cid]["detail"],
                        ("no_dof_config", "dof_config_unaccredited"),
                        verdict,
                    )
                self.assertEqual(checks["CAM-01"]["status"], "pass", verdict)
                for cid in ("CAM-02", "CAM-03", "CAM-04", "CAM-05", "CAM-06", "CAM-09", "CAM-10"):
                    self.assertIn(checks[cid]["status"], ("pass", "fail"), verdict)
                self.assertNotEqual(verdict["verdict"], "PASA", verdict)
        finally:
            if prev is None:
                os.environ.pop(SKIP_ENV, None)
            else:
                os.environ[SKIP_ENV] = prev

    def test_without_skip_env_offline_s0_keeps_accrediting(self):
        prev = os.environ.pop(SKIP_ENV, None)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp) / "ev"
                verdict = s_cam_run.run_part(_args(), base, [], "run")
                rows = [r for r in _scenario(base / "run") if r.get("phase") == "SCAM-S0"]
                self.assertFalse(any(r.get("ev") == "operator_timeout" for r in rows))
                dof = [r for r in rows if r.get("ev") == "dof_config"]
                self.assertEqual(len(dof), 1)
                self.assertIs(dof[0].get("accredited_b"), True)
                self.assertEqual(dof[0].get("mode"), "offline")
                checks = _checks(verdict)
                for cid in ("CAM-07", "CAM-08"):
                    self.assertIn(checks[cid]["status"], ("pass", "fail"), verdict)
        finally:
            if prev is not None:
                os.environ[SKIP_ENV] = prev

    def test_skip_env_truthy_parser(self):
        prev = os.environ.get(SKIP_ENV)
        try:
            for value in ("1", "si", "SI", "true", "Yes", "on"):
                os.environ[SKIP_ENV] = value
                self.assertTrue(s_cam_run.scam_s0_skip_requested(), value)
            for value in ("", "0", "no", "off", "false"):
                os.environ[SKIP_ENV] = value
                self.assertFalse(s_cam_run.scam_s0_skip_requested(), value)
        finally:
            if prev is None:
                os.environ.pop(SKIP_ENV, None)
            else:
                os.environ[SKIP_ENV] = prev


if __name__ == "__main__":
    unittest.main()
