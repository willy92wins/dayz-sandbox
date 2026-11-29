"""fix19 (S3): runner offline S0,S1,S4,S5 rojo sin wakeup y verde con wakeup.

Vive FUERA de test_s3_offline.py (fichero de oraculo congelado: debe coincidir
byte a byte con el commit sellado del oraculo, check_oracle_files).
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import f03_common
import gate_core
import m1_gate

QA_DIR = Path(__file__).resolve().parents[1]

class S3Fix19DormantE2ETests(unittest.TestCase):
    """fix19 C: runner offline S0,S1,S4,S5 rojo sin wakeup y verde con wakeup."""

    EXP = (QA_DIR / "probe" / "DayZSandbox_QA_Expansion" / "scripts" / "4_World"
           / "DSBX_QA_Exp_Backend.c")

    def _run_mini(self, tmp, *, exp_backend=None, dormant_ms=None):
        evidence = Path(tmp) / "evidence"
        env = {"DSBX_QA_FASES": "S0,S1,S4,S5"}
        if exp_backend is not None:
            env["DSBX_QA_EXP_BACKEND"] = str(exp_backend)
        if dormant_ms is not None:
            env["DSBX_QA_DORMANT_MS"] = str(dormant_ms)
        argv = ["spike", "S3", "--both", "--build", "offline", "--part", "run",
                "--evidence", str(evidence)]
        with mock.patch.dict(os.environ, env, clear=False):
            rc = m1_gate.main(argv)
        return rc, gate_core.read_json(evidence / "verdict.json"), evidence

    def _checks(self, verdict):
        return {c["id"]: c for c in verdict.get("checks", [])}

    def _scenario(self, evidence):
        return f03_common.read_jsonl(evidence / "run" / "samples" / "scenario.jsonl")

    def _cb_max(self, evidence, page_ids):
        wanted = set(page_ids)
        vals = []
        rows = f03_common.read_jsonl(evidence / "run" / "samples" / "bridge.jsonl")
        for ev in rows:
            if ev.get("ev") != "result" or ev.get("op_id") not in wanted:
                continue
            read = ((ev.get("result") or {}).get("read") or {})
            ncol = read.get("ncol") or []
            ncell = read.get("ncell") or []
            width = len(ncol)
            if not width:
                continue
            for i in range(int(read.get("rows") or 0)):
                row = dict(zip(ncol, ncell[i * width:(i + 1) * width]))
                if row.get("cb_inst_id") is not None:
                    vals.append(float(row["cb_inst_id"]))
        return max(vals) if vals else 0.0

    def _no_wake_source(self, tmp):
        text = self.EXP.read_text(encoding="utf-8")
        out = "\n".join(line for line in text.splitlines()
                        if "ai.DsbxWakeActor(" not in line) + "\n"
        path = Path(tmp) / "DSBX_QA_Exp_Backend_no_wake.c"
        path.write_text(out, encoding="utf-8")
        return path

    def test_e2e_mini_without_wakeup_reproduces_nod_never_started_and_stop_no_enq(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, verdict, evidence = self._run_mini(
                tmp, exp_backend=self._no_wake_source(tmp), dormant_ms=0)
            self.assertEqual(rc, 1, verdict)
            self.assertEqual(verdict["verdict"], "FALLA", verdict)
            checks = self._checks(verdict)
            self.assertEqual(checks["S3-04"]["status"], "fail", checks["S3-04"])
            self.assertEqual(checks["S3-04"]["detail"], "nod:never_started", checks["S3-04"])
            for cid in ("S3-08", "S3-09"):
                self.assertEqual(checks[cid]["status"], "missing", checks[cid])
                self.assertEqual(checks[cid]["detail"], "cancel_after_start:stop_no_enq",
                                 checks[cid])
            cancel = [r for r in self._scenario(evidence)
                      if r.get("kind") == "cancel_after_start"]
            self.assertTrue(cancel, "sin filas cancel_after_start")
            for row in cancel:
                self.assertNotIn("stop_op_id", row, row)

    def test_e2e_mini_with_wakeup_passes_and_cancel_after_start_enqueues_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, verdict, evidence = self._run_mini(
                tmp, exp_backend=self.EXP, dormant_ms=550)
            self.assertEqual(rc, 2, verdict)  # fases omitidas -> INCONCLUSO, no FALLA
            self.assertEqual(verdict["verdict"], "INCONCLUSO", verdict)
            checks = self._checks(verdict)
            for cid in ("S3-04", "S3-07", "S3-08", "S3-09"):
                self.assertEqual(checks[cid]["status"], "pass", checks[cid])
            scenario = self._scenario(evidence)
            nod = [r for r in scenario
                   if r.get("check") == "S3-04" and r.get("emote_key") == "nod"]
            self.assertTrue(nod, "sin fila nod de S3-04")
            self.assertGreater(self._cb_max(evidence, nod[0]["page_op_ids"]), 0.0, nod[0])
            cancel = [r for r in scenario if r.get("kind") == "cancel_after_start"]
            self.assertTrue(cancel, "sin filas cancel_after_start")
            for row in cancel:
                self.assertIn("stop_op_id", row, row)


if __name__ == "__main__":
    unittest.main()
