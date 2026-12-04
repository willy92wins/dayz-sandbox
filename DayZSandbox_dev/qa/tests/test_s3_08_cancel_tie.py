"""S3-08/cancel_after_start: el fin en el mismo milisegundo que la peticion.

Guarda de ``_eval_s3_08``: solo dan ``missing``
(``cancel_after_start:no_end_after_cancel``) la falta de un ``end_tick_ms > 0``
o un mayor ``end_tick_ms`` anterior a ``cancel_req_tick_ms``. El empate y
cualquier fin posterior pasan a la comprobacion del callback cancelado, que
sigue exigiendo la fila desde la cancelacion con ``on_finish_called_b == 1``,
``raw_p_canceled_b == 1``, ``observed_end_cause == "cb_canceled"`` y
``emote_state == "cancelado"``, y ninguna fila ``terminado``.
"""

import unittest

from tests.test_s3_offline import _check, S3EvidenceTestBase


class S3CancelTieTests(S3EvidenceTestBase):
    def _case_08(self):
        case = self.case()
        case.build(checks={"S3-00", "S3-08"})
        return case

    def _rows(self, case):
        return case.jobs["s3_cancel_after"]["rows"] + case.jobs["s3_post_after"]["rows"]

    def _cancel_tick(self, case):
        ticks = [row["cancel_req_tick_ms"] for row in self._rows(case)
                 if row["cancel_req_tick_ms"] > 0.0]
        return min(ticks)

    def _set_end_ticks(self, case, tick):
        for row in self._rows(case):
            if row["end_tick_ms"] > 0.0:
                row["end_tick_ms"] = tick

    def _finish_rows(self, case):
        rows = [row for row in case.jobs["s3_post_after"]["rows"]
                if row["on_finish_called_b"] == 1.0]
        if not rows:
            raise AssertionError("sin filas de fin cb_canceled")
        return rows

    def test_tie_end_equals_cancel_passes(self):
        case = self._case_08()
        cancel_tick = self._cancel_tick(case)
        self._set_end_ticks(case, cancel_tick)
        finish = self._finish_rows(case)[0]
        self.assertEqual(finish["end_tick_ms"], cancel_tick)
        verdict = self.evaluate(case, part_name="s3-08-tie")
        chk = _check(verdict, "S3-08")
        self.assertEqual(chk["status"], "pass", chk)

    def test_end_one_ms_after_cancel_passes(self):
        case = self._case_08()
        cancel_tick = self._cancel_tick(case)
        self._set_end_ticks(case, cancel_tick + 1.0)
        verdict = self.evaluate(case, part_name="s3-08-end-after")
        chk = _check(verdict, "S3-08")
        self.assertEqual(chk["status"], "pass", chk)

    def test_end_before_cancel_is_missing(self):
        case = self._case_08()
        cancel_tick = self._cancel_tick(case)
        self._set_end_ticks(case, cancel_tick - 1.0)
        verdict = self.evaluate(case, part_name="s3-08-end-before")
        chk = self.assert_not_pass(verdict, "S3-08", ("missing",))
        self.assertIn("cancel_after_start:no_end_after_cancel", chk["detail"])

    def test_no_end_tick_is_missing(self):
        case = self._case_08()
        for row in self._rows(case):
            row["end_tick_ms"] = 0.0
        verdict = self.evaluate(case, part_name="s3-08-no-end")
        chk = self.assert_not_pass(verdict, "S3-08", ("missing",))
        self.assertIn("cancel_after_start:no_end_after_cancel", chk["detail"])

    def test_tie_with_cb_normal_fails(self):
        case = self._case_08()
        cancel_tick = self._cancel_tick(case)
        self._set_end_ticks(case, cancel_tick)
        # Toda la vigilancia repite la fila de fin; sin ninguna que acredite
        # el callback cancelado, el caso ya no puede salir bien.
        for finish in self._finish_rows(case):
            finish["raw_p_canceled_b"] = 0.0
            finish["observed_end_cause"] = "cb_normal"
        verdict = self.evaluate(case, part_name="s3-08-tie-cb-normal")
        chk = self.assert_not_pass(verdict, "S3-08")
        self.assertIn("cancel_after_start:callback_not_canceled", chk["detail"])

    def test_tie_with_terminado_fails(self):
        case = self._case_08()
        cancel_tick = self._cancel_tick(case)
        self._set_end_ticks(case, cancel_tick)
        case.jobs["s3_post_after"]["rows"][-1]["emote_state"] = "terminado"
        verdict = self.evaluate(case, part_name="s3-08-tie-terminated")
        chk = self.assert_not_pass(verdict, "S3-08")
        self.assertIn("cancel_after_start:terminated", chk["detail"])


if __name__ == "__main__":
    unittest.main()
