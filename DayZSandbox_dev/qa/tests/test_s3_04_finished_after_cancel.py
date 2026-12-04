"""S3-04/CX-05: un cb_normal con cancelacion pedida no cuenta como terminado.

Guarda de ``_eval_s3_04``: si en alguna fila hasta la de fin
``cancel_requested_b != 0`` o ``0 < cancel_req_tick_ms <= end_tick_ms``,
la corrida sale ``<gesto>:finished_after_cancel``. Un cb_normal anterior a
la cancelacion (o sin cancelacion) sigue pasando.
"""

import unittest

from tests.test_s3_offline import (
    _check,
    _erow,
    _set_job_rows,
    S3EvidenceTestBase,
)

KEY = "move"


class S3FinishedAfterCancelTests(S3EvidenceTestBase):
    def _case_04(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-04"})
        return case

    def _rows(self, case, key=KEY):
        return case.jobs[f"s3_04_{key}"]["rows"]

    def _finish_row(self, case, key=KEY):
        for row in self._rows(case, key):
            if row.get("observed_end_cause") == "cb_normal":
                return row
        raise AssertionError("sin fila de fin cb_normal")

    def test_cb_normal_at_cancel_tick_fails(self):
        case = self._case_04()
        finish = self._finish_row(case)
        finish["end_tick_ms"] = finish["start_tick_ms"] + 15000.0
        finish["cancel_requested_b"] = 1.0
        finish["cancel_req_tick_ms"] = finish["end_tick_ms"]
        verdict = self.evaluate(case, part_name="s3-04-cancel-at-finish")
        chk = self.assert_not_pass(verdict, "S3-04")
        self.assertIn(f"{KEY}:finished_after_cancel", chk["detail"])

    def test_cb_normal_before_cancel_passes(self):
        case = self._case_04()
        rows = self._rows(case)
        finish = self._finish_row(case)
        end_tick = finish["end_tick_ms"]
        extra = _erow(
            seq_n=float(len(rows) + 1), req_seq_n=1.0,
            tick_ms=end_tick + 200.0, req_tick_ms=rows[0]["req_tick_ms"],
            start_tick_ms=finish["start_tick_ms"], end_tick_ms=end_tick,
            expected_emote_id=finish["expected_emote_id"],
            expected_cmd_id=finish["expected_cmd_id"],
            cb_inst_id=0.0,
            max_cb_inst_at_req_n=finish["max_cb_inst_at_req_n"],
            observed_emote_id=finish["observed_emote_id"],
            anim_cmd_id=finish["anim_cmd_id"], anim_state_n=finish["anim_state_n"],
            on_finish_called_b=1.0, raw_p_canceled_b=1.0, exp_pending_id=0.0,
            cancel_requested_b=1.0, cancel_req_tick_ms=end_tick + 100.0,
            emote_key=KEY, row_kind="event", emote_state="cancelado",
            observed_end_cause="cb_canceled",
        )
        _set_job_rows(case, f"s3_04_{KEY}", rows + [extra])
        verdict = self.evaluate(case, part_name="s3-04-cancel-after")
        self.assertEqual(_check(verdict, "S3-04")["status"], "pass", verdict)

    def test_healthy_full_run_keeps_04_08_09(self):
        case = self.case()
        case.build()
        verdict = self.evaluate(case, part_name="s3-04-healthy")
        for cid in ("S3-04", "S3-08", "S3-09"):
            chk = _check(verdict, cid)
            self.assertEqual(chk["status"], "pass", chk)

    def test_exact_border_without_cancel_passes(self):
        case = self._case_04()
        finish = self._finish_row(case)
        finish["end_tick_ms"] = finish["start_tick_ms"] + 15000.0
        verdict = self.evaluate(case, part_name="s3-04-border-ok")
        self.assertEqual(_check(verdict, "S3-04")["status"], "pass", verdict)

    def test_exact_border_with_cancel_requested_fails(self):
        case = self._case_04()
        finish = self._finish_row(case)
        finish["end_tick_ms"] = finish["start_tick_ms"] + 15000.0
        finish["cancel_requested_b"] = 1.0
        finish["cancel_req_tick_ms"] = finish["end_tick_ms"]
        verdict = self.evaluate(case, part_name="s3-04-border-cancel")
        chk = self.assert_not_pass(verdict, "S3-04")
        self.assertIn(f"{KEY}:finished_after_cancel", chk["detail"])

    def test_exact_border_with_cancel_tick_only_fails(self):
        case = self._case_04()
        finish = self._finish_row(case)
        finish["end_tick_ms"] = finish["start_tick_ms"] + 15000.0
        finish["cancel_requested_b"] = 0.0
        finish["cancel_req_tick_ms"] = finish["end_tick_ms"]
        verdict = self.evaluate(case, part_name="s3-04-border-tick")
        chk = self.assert_not_pass(verdict, "S3-04")
        self.assertIn(f"{KEY}:finished_after_cancel", chk["detail"])

    def test_cancel_before_finish_fails(self):
        case = self._case_04()
        rows = self._rows(case)
        finish = self._finish_row(case)
        cancel_tick = finish["end_tick_ms"] - 1.0
        rows[len(rows) - 2]["cancel_requested_b"] = 1.0
        rows[len(rows) - 2]["cancel_req_tick_ms"] = cancel_tick
        finish["cancel_requested_b"] = 1.0
        finish["cancel_req_tick_ms"] = cancel_tick
        verdict = self.evaluate(case, part_name="s3-04-cancel-before")
        chk = self.assert_not_pass(verdict, "S3-04")
        self.assertIn(f"{KEY}:finished_after_cancel", chk["detail"])

    def test_missing_cancel_column_is_missing(self):
        case = self._case_04()
        job = case.jobs[f"s3_04_{KEY}"]
        job["ncols"].remove("cancel_requested_b")
        for row in job["rows"]:
            row.pop("cancel_requested_b")
        verdict = self.evaluate(case, part_name="s3-04-no-column")
        chk = self.assert_not_pass(verdict, "S3-04", ("missing",))
        self.assertIn("missing_columns", chk["detail"])


if __name__ == "__main__":
    unittest.main()
