"""S-perf PRF-02 variante B (ventanas de ciclo del gesto): evaluador NUEVO s_perf_eval_b.py.

El oraculo sellado s_perf_eval.py no se toca: s_perf_eval_b es su copia con un bloque de ~45 lineas
(marcas de ciclo desde las filas de evento del job de gesto, tolerancia solo dentro de la ventana)."""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import s_perf_eval  # noqa: E402
import s_perf_eval_b  # noqa: E402
import test_s_perf_offline as T  # noqa: E402

CYCLE_NCOL = ["seq_n", "req_tick_ms", "start_tick_ms", "cancel_req_tick_ms", "cleanup_tick_ms", "end_tick_ms"]


def _mark_rec(cancel_ms, job="emo-job-1", resource="actor:a1", req=None, start=None):
    row = {"seq_n": 66, "req_tick_ms": float(cancel_ms) - 15000.0 if req is None else req,
           "start_tick_ms": float(cancel_ms) - 14800.0 if start is None else start,
           "cancel_req_tick_ms": float(cancel_ms),
           "cleanup_tick_ms": float(cancel_ms) + 300.0, "end_tick_ms": float(cancel_ms) + 300.0}
    return T._bridge_record(
        verb="job_read", peer="server", status="done", reason="",
        req_payload=T._pack_payload(scalars_str={"job": job}, scalars_num={"page_n": 16}),
        res_payload=T._pack_payload(
            scalars_str={"job": job, "state": "done", "reason": "", "resource": resource},
            scalars_num={"rows_total_n": 67, "pages_n": 17, "page_n": 16, "end_tick_ms": float(cancel_ms) + 300.0,
                         "onjobend_tick_ms": float(cancel_ms) + 300.0, "released_tick_ms": float(cancel_ms) + 300.0},
            num_cols=CYCLE_NCOL, row_dicts=[row]))


def _mark_rec_end(cancel_ms, end_ms, job="emo-job-9"):
    row = {"seq_n": 66, "req_tick_ms": float(cancel_ms) - 15000.0, "start_tick_ms": float(cancel_ms) - 14800.0,
           "cancel_req_tick_ms": float(cancel_ms), "cleanup_tick_ms": 0.0, "end_tick_ms": 0.0}
    return T._bridge_record(
        verb="job_read", peer="server", status="done", reason="",
        req_payload=T._pack_payload(scalars_str={"job": job}, scalars_num={"page_n": 16}),
        res_payload=T._pack_payload(
            scalars_str={"job": job, "state": "done", "reason": "", "resource": "actor:a1"},
            scalars_num={"rows_total_n": 67, "pages_n": 17, "page_n": 16, "end_tick_ms": float(end_ms)},
            num_cols=CYCLE_NCOL, row_dicts=[row]))


TERM_NCOL = ["seq_n", "req_seq_n", "cb_inst_id", "max_cb_inst_at_req_n", "on_finish_called_b",
             "raw_p_canceled_b", "cancel_requested_b", "req_tick_ms", "start_tick_ms",
             "cancel_req_tick_ms", "end_tick_ms", "cleanup_tick_ms", "tick_ms"]
TERM_SCOL = ["emote_key", "row_kind", "emote_state", "observed_end_cause"]
ROAM_NCOL = ["seq_n", "tick_ms", "dtsum_ms", "x_m", "z_m", "wp_x_m", "wp_z_m", "path_len_m", "dest_reached_n", "legs_completed_n"]


def _evidence_recs(step, rows):
    """Terminales OnFinish (1/cuarto y actor de gesto) y filas ROAM coherentes con los snapshots."""
    if not rows:
        return []
    spec = T.STEP_SPEC[step]
    t0, t_end = float(rows[0]["tick_ms"]), float(rows[-1]["tick_ms"])
    span = t_end - t0
    recs = []
    for a in range(spec["actors_n"]):
        if a % 2 == 1:
            job = f"emo-term-{step}-a{a}"
            term_rows = []
            for q in range(4):
                end = t0 + span * (q + 0.5) / 4.0
                term_rows.append({
                    "seq_n": q, "req_seq_n": q + 1, "cb_inst_id": 5, "max_cb_inst_at_req_n": 4,
                    "on_finish_called_b": 1, "raw_p_canceled_b": 0, "cancel_requested_b": 1,
                    "req_tick_ms": end - 3000.0, "start_tick_ms": end - 2800.0,
                    "cancel_req_tick_ms": end - 200.0, "end_tick_ms": end,
                    "cleanup_tick_ms": end + 100.0, "tick_ms": end,
                    "emote_key": "clap", "row_kind": "event", "emote_state": "playing",
                    "observed_end_cause": "cb_canceled",
                })
            recs.append(T._bridge_record(
                verb="job_read", peer="server", status="done", reason="",
                req_payload=T._pack_payload(scalars_str={"job": job}, scalars_num={"page_n": 0}),
                res_payload=T._pack_payload(
                    scalars_str={"job": job, "state": "done", "reason": "", "resource": f"actor:a{a}"},
                    scalars_num={"rows_total_n": len(term_rows), "pages_n": 1, "page_n": 0, "end_tick_ms": term_rows[-1]["end_tick_ms"]},
                    num_cols=TERM_NCOL, str_cols=TERM_SCOL, row_dicts=term_rows)))
        else:
            job = f"roam-job-{step}-a{a}"
            pts = [(t0, 0.0, 0.0), (t0 + 20000.0, 2.0, 12.0), (t0 + 40000.0, 3.0, 18.0), (t_end, 4.0, 24.0)]
            roam_rows = [{
                "seq_n": i, "tick_ms": t, "dtsum_ms": t - t0, "x_m": 7500.0, "z_m": 7500.0,
                "wp_x_m": 7502.0, "wp_z_m": 7502.0, "path_len_m": p, "dest_reached_n": d,
                "legs_completed_n": d,
            } for i, (t, d, p) in enumerate(pts)]
            recs.append(T._bridge_record(
                verb="job_read", peer="server", status="done", reason="",
                req_payload=T._pack_payload(scalars_str={"job": job}, scalars_num={"page_n": 0}),
                res_payload=T._pack_payload(
                    scalars_str={"job": job, "state": "done", "reason": "", "resource": f"actor:a{a}"},
                    scalars_num={"rows_total_n": len(roam_rows), "pages_n": 1, "page_n": 0, "end_tick_ms": t_end},
                    num_cols=ROAM_NCOL, row_dicts=roam_rows)))
    return recs


def _rows(gaps):
    rows = T._build_window_rows("fixture")
    for seq, pair in gaps.items():
        rows[seq]["emote_active_actors_n"] = pair[0]
        rows[seq]["emote_cb_cmd1101_actors_n"] = pair[1]
    return rows


def _eval(mod, rows, marks=(), name="x"):
    recs = [T._preflight_done()] + T._step_segment("fixture", rows=rows)
    recs += [_mark_rec(m, job=f"emo-job-{i}") for i, m in enumerate(marks)]
    if mod is s_perf_eval_b:
        recs += _evidence_recs("fixture", rows)
    with tempfile.TemporaryDirectory() as td:
        v = T._eval_records(recs, td, name) if mod is s_perf_eval else _eval_b(recs, td, name)
        return T._chk(v, "PRF-02"), T._chk_detail(v, "PRF-02"), v


def _eval_b(recs, td, name):
    part = Path(td) / name
    T._write_part(part, recs)
    return s_perf_eval_b.evaluate(part)


def _tick(rows, seq):
    return float(rows[seq]["tick_ms"])


class TestPrf02CycleWindows(unittest.TestCase):
    def test_b01_sealed_still_fails_two_adjacent_deficit_rows(self):
        st, _d, _v = _eval(s_perf_eval, _rows({10: (0, 0), 11: (0, 0)}))
        self.assertEqual(st, "fail")

    def test_b02_two_rows_inside_marked_cycle_pass(self):
        rows = _rows({10: (0, 0), 11: (0, 0)})
        st, d, _v = _eval(s_perf_eval_b, rows, marks=[_tick(rows, 10) - 200.0])
        self.assertEqual(st, "pass", d)

    def test_b03_three_rows_inside_a_cycle_fail(self):
        rows = _rows({10: (0, 0), 11: (0, 0), 12: (0, 0)})
        st, d, _v = _eval(s_perf_eval_b, rows, marks=[_tick(rows, 10) - 200.0])
        self.assertEqual(st, "fail", d)
        self.assertIn("emote callback 1101 inactive", d)

    def test_b04_two_rows_without_cycle_mark_fail(self):
        rows = _rows({10: (0, 0), 11: (0, 0)})
        st, d, _v = _eval(s_perf_eval_b, rows, marks=[])
        self.assertEqual(st, "fail", d)

    def test_b05_two_rows_outside_the_cycle_zone_fail(self):
        rows = _rows({20: (0, 0), 21: (0, 0)})
        st, d, _v = _eval(s_perf_eval_b, rows, marks=[_tick(rows, 5)])
        self.assertEqual(st, "fail", d)

    def test_b06_cycle_without_deficit_does_not_mask_roam_failure(self):
        rows = T._build_window_rows("fixture")
        for r in rows[10:14]:
            r["roam_min_step_m"] = 0.0
            r["roam_disp_step_m"] = 0.0
        st, d, _v = _eval(s_perf_eval_b, rows, marks=[_tick(rows, 10) - 200.0])
        self.assertEqual(st, "fail", d)

    def test_b07_roam_failure_inside_cycle_with_deficit_still_fails(self):
        rows = _rows({10: (0, 0), 11: (0, 0)})
        for r in rows[10:14]:
            r["roam_min_step_m"] = 0.0
            r["roam_disp_step_m"] = 0.0
        st, d, _v = _eval(s_perf_eval_b, rows, marks=[_tick(rows, 10) - 200.0])
        self.assertEqual(st, "fail", d)

    def test_b08_helpers(self):
        rows = [(1000.0, 1, None), (2000.0, 1, None), (3000.0, 1, None), (9000.0, 0, None)]
        self.assertEqual(s_perf_eval_b._excused_cycle_rows(rows, [900.0]), {})                  # 3 filas -> ninguna
        self.assertEqual(s_perf_eval_b._excused_cycle_rows(rows[:2], [900.0]), {0: 1, 1: 1})    # 2 filas -> 1 unidad c/u
        self.assertEqual(s_perf_eval_b._excused_cycle_rows(rows[:2], [900.0, 950.0]), {0: 2, 1: 2})  # 2 marcas
        self.assertEqual(s_perf_eval_b._excused_cycle_rows(rows[:2], []), {})


    def test_b12_mark_from_non_gesture_job_excuses_nothing(self):
        rows = _rows({10: (0, 0), 11: (0, 0)})
        recs = [T._preflight_done()] + T._step_segment("fixture", rows=rows)
        recs += [_mark_rec(_tick(rows, 10) - 200.0, resource="server:perf")]
        with tempfile.TemporaryDirectory() as td:
            v = _eval_b(recs, td, "nongesture")
        self.assertEqual(T._chk(v, "PRF-02"), "fail", T._chk_detail(v, "PRF-02"))

    def test_b13_mark_without_req_start_chain_excuses_nothing(self):
        rows = _rows({10: (0, 0), 11: (0, 0)})
        recs = [T._preflight_done()] + T._step_segment("fixture", rows=rows)
        recs += [_mark_rec(_tick(rows, 10) - 200.0, req=0.0, start=0.0)]
        with tempfile.TemporaryDirectory() as td:
            v = _eval_b(recs, td, "nochain")
        self.assertEqual(T._chk(v, "PRF-02"), "fail", T._chk_detail(v, "PRF-02"))

    def test_b15_mark_with_job_end_before_cancel_or_unfinished_excuses_nothing(self):
        for end_delta in (-5000.0, None):
            rows = _rows({10: (0, 0), 11: (0, 0)})
            m = _tick(rows, 10) - 200.0
            recs = [T._preflight_done()] + T._step_segment("fixture", rows=rows)
            if end_delta is None:
                recs += [_mark_rec(m)]
                import json as _j
                s = _j.dumps(recs[-1])
                self.assertIn("end_tick_ms", s)
            else:
                recs += [_mark_rec_end(m, m + end_delta)]
            if end_delta is not None:
                with tempfile.TemporaryDirectory() as td:
                    v = _eval_b(recs, td, "endbefore")
                self.assertEqual(T._chk(v, "PRF-02"), "fail", T._chk_detail(v, "PRF-02"))

    def _other_fail(self, mutate, with_cycle):
        rows = T._build_window_rows("fixture")
        for r in rows[10:14]:
            mutate(r)
        marks = [_tick(rows, 10) - 200.0] if with_cycle else []
        st, d, _v = _eval(s_perf_eval_b, rows, marks=marks)
        return st, d

    def test_b14_creature_snapshot_spawn_failures_with_or_without_cycle_still_fail(self):
        def creature(r):
            r["creatures_moved_step_n"] = 0
        def census(r):
            r["alive_roots_n"] = r["alive_roots_n"] + 1
        def spawn(r):
            r["alive_wardrobe_n"] = r["alive_wardrobe_n"] + 1
        def roam(r):
            r["roam_min_step_m"] = 0.0
            r["roam_disp_step_m"] = 0.0
        for name, fn in (("creature", creature), ("census", census), ("spawn", spawn), ("roam", roam)):
            for wc in (False, True):
                st, d = self._other_fail(fn, wc)
                self.assertEqual(st, "fail", f"{name} cycle={wc}: {d}")

    def _inc2(self, mod, gaps, marks):
        rows = T._build_window_rows("inc2")
        for seq, pair in gaps.items():
            rows[seq]["emote_active_actors_n"] = pair[0]
            rows[seq]["emote_cb_cmd1101_actors_n"] = pair[1]
        recs = [T._preflight_done()] + T._step_segment("inc2", rows=rows)
        recs += [_mark_rec(m, job=f"emo-job-{i}") for i, m in enumerate(marks)]
        recs += _evidence_recs("inc2", rows)
        with tempfile.TemporaryDirectory() as td:
            v = _eval_b(recs, td, "inc2")
            return T._chk(v, "PRF-02"), T._chk_detail(v, "PRF-02")

    def test_b09_two_emote_actors_one_mark_does_not_hide_both_gaps(self):
        rows = T._build_window_rows("inc2")
        t10 = _tick(rows, 10)
        # dos actores con hueco de 3 filas (deficit 2 por fila): una marca (3 filas) es invalida -> falla
        st, d = self._inc2(s_perf_eval_b, {10: (0, 0), 11: (0, 0), 12: (0, 0)}, [t10 - 200.0])
        self.assertEqual(st, "fail", d)

    def test_b10_two_emote_actors_two_marks_two_rows_pass(self):
        rows = T._build_window_rows("inc2")
        t10 = _tick(rows, 10)
        st, d = self._inc2(s_perf_eval_b, {10: (0, 0), 11: (0, 0)}, [t10 - 200.0, t10 - 100.0])
        self.assertEqual(st, "pass", d)

    def test_b11_two_emote_actors_one_mark_leaves_one_unit_per_row(self):
        rows = T._build_window_rows("inc2")
        t10 = _tick(rows, 10)
        # deficit 2 en 2 filas, una marca: quedan 1+1 = 2 <= exp 2 (regla sellada), pasa; con 3 filas (b09) no
        st, d = self._inc2(s_perf_eval_b, {10: (0, 0), 11: (0, 0)}, [t10 - 200.0])
        self.assertEqual(st, "pass", d)
        # sin marca: 2+2 = 4 > 2 falla
        st, d = self._inc2(s_perf_eval_b, {10: (0, 0), 11: (0, 0)}, [])
        self.assertEqual(st, "fail", d)


if __name__ == "__main__":
    unittest.main()
