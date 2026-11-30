"""SCAM-S0 desacoplado: sin operador el runner corre CAM-01..10 y S0 queda missing.

La corrida usa los peers falsos reales (``fake_peer.py`` + ``fake_ext_cam.py``)
en ``--build offline``; no se fabrica ningun DoF ni se escribe OPERATOR_DONE.
"""

import argparse
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import gate_core
import s_cam_eval
import s_cam_run

SKIP_ENV = "DSBX_QA_SCAM_S0_SKIP"
S0_SKIP_EVENTS = ("operator_timeout", "dof_config", "operator_done", "s0_capture_error")


class _FakeCtx:
    """Contexto minimo para ejercitar la rama skip de ``_run_scam_s0``."""

    def __init__(self, part_dir, build):
        self.part_dir = Path(part_dir)
        (self.part_dir / "samples").mkdir(parents=True, exist_ok=True)
        self.build = build
        self.rows = []
        self.operator_timed_out = False

    def record_scenario(self, row):
        self.rows.append(dict(row))

    def now_h_ms(self):
        return 0.0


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


def _s0_skip_diag_rows(work_dir):
    """Corre la rama skip con ``ctx.build="diag"`` y una ventana 1280x720 real.

    Devuelve las filas que el runner registra en SCAM-S0. El HWND esta
    localizado y la captura funciona; sin operador, el DoF no puede quedar
    acreditado aunque el oraculo evalue con el manifiesto en ``diag``.
    """
    ctx = _FakeCtx(work_dir, "diag")
    paths_fx, rois = s_cam_run._load_fixtures()
    with mock.patch.object(
        s_cam_run, "_issue_op", return_value=SimpleNamespace(payload={"num": {}, "str": {}})
    ), mock.patch.object(s_cam_run, "_read_state", return_value=None), mock.patch.object(
        s_cam_run, "find_dayz_window", return_value=4242
    ), mock.patch.object(s_cam_run, "capture_window", return_value=(1280, 720)):
        s_cam_run._run_scam_s0(ctx, paths_fx, rois)
    return ctx.rows


def _write_diag_part(src_part, dst_part, diag_rows):
    """Copia la parte offline y la reevalua con build diag y las filas S0 dadas."""
    shutil.copytree(str(src_part), str(dst_part))
    kept = [
        row
        for row in _scenario(src_part)
        if not (row.get("phase") == "SCAM-S0" and row.get("ev") in S0_SKIP_EVENTS)
    ]
    lines = "".join(
        json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n"
        for row in kept + list(diag_rows)
    )
    (dst_part / "samples" / "scenario.jsonl").write_text(lines, encoding="utf-8")
    manifest = json.loads((dst_part / "manifest.json").read_text(encoding="utf-8"))
    manifest["build"] = "diag"
    manifest.setdefault("identity", {})["build"] = "diag"
    gate_core.write_json(dst_part / "manifest.json", manifest)
    return dst_part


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
                self.assertEqual(float(dof[0].get("mad_bg_50m")), 0.0)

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

    def test_skip_env_diag_keeps_scam_s0_unaccredited(self):
        prev = os.environ.get(SKIP_ENV)
        os.environ[SKIP_ENV] = "1"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp) / "ev"
                s_cam_run.run_part(_args(), base, [], "run")
                diag_rows = _s0_skip_diag_rows(Path(tmp) / "diag_s0")

                self.assertEqual(
                    len([r for r in diag_rows if r.get("ev") == "operator_timeout"]), 1
                )
                self.assertFalse(any(r.get("ev") == "operator_done" for r in diag_rows))
                dof = [r for r in diag_rows if r.get("ev") == "dof_config"]
                self.assertEqual(len(dof), 1)
                self.assertIs(dof[0].get("accredited_b"), False)
                self.assertEqual(float(dof[0].get("mad_bg_50m")), 0.0)
                self.assertGreaterEqual(float(dof[0].get("window_w")), 1280.0)
                self.assertGreaterEqual(float(dof[0].get("window_h")), 720.0)

                diag_part = _write_diag_part(base / "run", Path(tmp) / "diag" / "run", diag_rows)
                diag_verdict = s_cam_eval.evaluate(diag_part)
                checks = _checks(diag_verdict)
                for cid in ("CAM-07", "CAM-08"):
                    self.assertEqual(checks[cid]["status"], "missing", diag_verdict)
                    self.assertEqual(
                        checks[cid]["detail"], "dof_config_unaccredited", diag_verdict
                    )
                self.assertEqual(diag_verdict["verdict"], "INCONCLUSO", diag_verdict)
                self.assertNotEqual(diag_verdict["verdict"], "FALLA", diag_verdict)
        finally:
            if prev is None:
                os.environ.pop(SKIP_ENV, None)
            else:
                os.environ[SKIP_ENV] = prev

    def test_capture_getclientrect_failure_is_expendable(self):
        prev = os.environ.get(SKIP_ENV)
        os.environ[SKIP_ENV] = "1"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp) / "ev"
                with mock.patch.object(
                    s_cam_run, "find_dayz_window", return_value=777
                ), mock.patch.object(
                    s_cam_run,
                    "capture_window",
                    side_effect=RuntimeError("GetClientRect failed"),
                ):
                    verdict = s_cam_run.run_part(_args(), base, [], "run")
                part = base / "run"
                rows = _scenario(part)

                self.assertFalse((part / "OPERATOR_DONE").exists())
                self.assertFalse(any(r.get("ev") == "operator_done" for r in rows))
                s0 = [r for r in rows if r.get("phase") == "SCAM-S0"]
                self.assertEqual(
                    len([r for r in s0 if r.get("ev") == "operator_timeout"]), 1
                )
                dof = [r for r in s0 if r.get("ev") == "dof_config"]
                self.assertEqual(len(dof), 1)
                self.assertIs(dof[0].get("accredited_b"), False)
                self.assertEqual(float(dof[0].get("mad_bg_50m")), 0.0)
                capture_errors = [r for r in s0 if r.get("ev") == "s0_capture_error"]
                self.assertEqual(len(capture_errors), 1)
                self.assertEqual(capture_errors[0].get("error_type"), "RuntimeError")
                self.assertIn("GetClientRect failed", capture_errors[0].get("error", ""))

                for phase in ("SCAM-S1", "SCAM-S2", "SCAM-S3", "SCAM-S4", "SCAM-S5"):
                    self.assertTrue(
                        any(r.get("phase") == phase for r in rows), f"{phase} no corrio"
                    )
                checks = _checks(verdict)
                for cid, check in checks.items():
                    self.assertFalse(
                        str(check["detail"]).startswith("internal:"), f"{cid}: {check}"
                    )
                self.assertNotEqual(verdict["verdict"], "PASA", verdict)
                self.assertEqual(verdict["verdict"], "INCONCLUSO", verdict)
        finally:
            if prev is None:
                os.environ.pop(SKIP_ENV, None)
            else:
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
