"""Cruces terminal/ROAM de s_perf_eval_b (Auditor 30-nov 10:45).

Nivel funcion: cps minimos de 13 checkpoints (1 roam + 1 gesto) y ops minimos
como dicts job_read/done; T7 usa la partida honesta de test_s_perf_offline.
"""
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import s_perf_eval_b as B  # noqa: E402
import test_s_perf_eval_b as TB  # noqa: E402
import test_s_perf_offline as T  # noqa: E402

T0 = 100000.0
T_END = 160000.0
CP_TICKS = [T0 + i * 5000.0 for i in range(13)]


def _spec():
    spec = dict(T.STEP_SPEC["fixture"])
    spec.update(infected_n=0, animals_n=0, actors_n=2)
    return spec


def _row(e_idx, kind, role, x, z, wp, comp, active_ticks):
    return {
        "entity_idx_n": e_idx, "kind_code_n": kind, "role_code_n": role,
        "alive_b": 1, "wardrobe_n": 5, "ai_agent_b": 1 if role == 1 else 0,
        "pos_x_m": float(x), "pos_y_m": 300.0, "pos_z_m": float(z),
        "cum_disp_m": 0.0, "wp_legs_n": float(wp),
        "emote_playing_b": 1 if role == 2 else 0, "emote_pending_b": 0,
        "emote_cb_id_n": B.EMOTE_CB_CMD_CLAP if role == 2 else 0,
        "emote_cb_state_n": 1 if role == 2 else 0,
        "emote_active_ticks_n": int(active_ticks),
        "emote_completions_n": float(comp), "foreign_content_b": 0,
    }


def _cps(wp_factor=1.0, comp_factor=1.0):
    cps = []
    for i, tick in enumerate(CP_TICKS):
        roam = _row(0, 4, 1, 7400.0 + 4.0 * i, 7500.0, 0.5 * i * wp_factor, 0, 0)
        emote = _row(1, 4, 2, 7510.0, 7500.0, 0, i * comp_factor, i * 30)
        cps.append({"tick_ms": tick, "rows": [roam, emote], "num": {}})
    return cps


def _cps_with_comp(comp):
    cps = _cps()
    for i, cp in enumerate(cps):
        cp["rows"][1]["emote_completions_n"] = float(comp[i])
    return cps


def _term_row(end, req_seq, **over):
    row = {
        "seq_n": req_seq, "req_seq_n": req_seq, "cb_inst_id": 5,
        "max_cb_inst_at_req_n": 4, "on_finish_called_b": 1,
        "raw_p_canceled_b": 0, "cancel_requested_b": 1,
        "req_tick_ms": end - 3000.0, "start_tick_ms": end - 2800.0,
        "cancel_req_tick_ms": end - 200.0, "end_tick_ms": float(end),
        "cleanup_tick_ms": end + 100.0, "tick_ms": float(end),
        "emote_key": "clap", "row_kind": "event", "emote_state": "playing",
        "observed_end_cause": "cb_canceled",
    }
    row.update(over)
    return row


def _ops(resource, job, rows):
    return [{"verb": "job_read", "status": "done",
             "payload": {"str": {"resource": resource, "job": job}, "num": {}, "rows": rows}}]


def _honest_term_ops():
    rows = [_term_row(T0 + 2500.0 + i * 5000.0, i + 1) for i in range(12)]
    return _ops("actor:a1", "j-emo", rows)


def _roam_rows(dest_scale=1.0, path_scale=1.0):
    pts = [(T0, 0.0, 0.0), (T0 + 20000.0, 2.0, 12.0), (T0 + 40000.0, 4.0, 24.0), (T_END, 6.0, 36.0)]
    return [{"seq_n": i, "tick_ms": t, "dtsum_ms": t - T0, "x_m": 7400.0, "z_m": 7500.0,
             "wp_x_m": 7402.0, "wp_z_m": 7502.0, "path_len_m": p * path_scale,
             "dest_reached_n": d * dest_scale, "legs_completed_n": d * dest_scale}
            for i, (t, d, p) in enumerate(pts)]


def _honest_roam_ops(**kw):
    return _ops("actor:a0", "j-roam", _roam_rows(**kw))


def _activity(cps, term_ops, roam_ops):
    return B._cp_activity_violations(
        "fixture", _spec(), cps, T0, T_END, None,
        terminals=B._emote_terminal_ticks(term_ops),
        roam_series=B._roam_dest_series(roam_ops))


class TestEvalbTerminals(unittest.TestCase):
    def test_t1_honest_green(self):
        viol, unres = _activity(_cps(), _honest_term_ops(), _honest_roam_ops())
        self.assertEqual(viol, [], viol)
        self.assertFalse(unres)

    def test_t2_fabricated_completion_without_terminals(self):
        viol, _ = _activity(_cps(), [], _honest_roam_ops())
        self.assertTrue(any("completion without engine terminal" in v for v in viol), viol)
        # Sin argumento (legacy): el mensaje nombra la ausencia de job_read.
        viol2, _ = B._cp_activity_violations("fixture", _spec(), _cps(), T0, T_END, None,
                                             roam_series=B._roam_dest_series(_honest_roam_ops()))
        self.assertTrue(any("no job_read terminals" in v for v in viol2), viol2)

    def test_t3_completion_by_instance_change_not_terminal(self):
        variants = [
            {"on_finish_called_b": 0},
            {"cb_inst_id": 6},  # max + 2: cambio de instancia, nunca terminal
            {"observed_end_cause": "cb_instance_changed"},
            {"row_kind": "periodic"},
            {"end_tick_ms": 0.0},
        ]
        for over in variants:
            with self.subTest(over=over):
                rows = [_term_row(T0 + 2500.0 + i * 5000.0, i + 1, **over) for i in range(12)]
                viol, _ = _activity(_cps(), _ops("actor:a1", "j-emo", rows), _honest_roam_ops())
                self.assertTrue(any("completion without engine terminal" in v for v in viol), viol)

    def test_t4_wp_legs_duplicated(self):
        viol, _ = _activity(_cps(wp_factor=2.0), _honest_term_ops(), _honest_roam_ops())
        self.assertTrue(any("duplicated legs" in v for v in viol), viol)

    def test_t5_dest_reached_duplicated_physical_cap(self):
        # Control honesto (ratio ~6 m/tramo) verde a nivel puro.
        series = B._roam_dest_series(_honest_roam_ops())
        snap = {0: [(t, 0.5 * i) for i, t in enumerate(CP_TICKS)]}
        self.assertEqual(B._roam_series_violations("fixture", series, CP_TICKS, snap), [])
        # dest x2 coherente con wp x2: R2 pasa, R1 (tope fisico) salta.
        viol, _ = _activity(_cps(wp_factor=2.0), _honest_term_ops(), _honest_roam_ops(dest_scale=2.0))
        self.assertTrue(any("exceeds path_len_m" in v for v in viol), viol)
        # Ratio justo por debajo de 3.5 m/tramo -> rojo; a 6 m -> verde.
        tight = {"j1": [(T0, 0.0, 0.0), (T_END, 4.0, 10.0)]}
        self.assertTrue(any("exceeds path_len_m" in v
                            for v in B._roam_series_violations("fixture", tight, CP_TICKS, snap)))
        wide = {"j1": [(T0, 0.0, 0.0), (T_END, 4.0, 24.0)]}
        self.assertEqual(B._roam_series_violations("fixture", wide, CP_TICKS,
                                                   {0: [(CP_TICKS[0], 0.0), (CP_TICKS[-1], 4.0)]}), [])

    def test_t6_helpers(self):
        end = T0 + 2500.0
        dup = _ops("actor:a1", "j1", [_term_row(end, 7)]) + _ops("actor:a1", "j2", [_term_row(end, 7)])
        self.assertEqual(B._emote_terminal_ticks(dup), [end])  # dedupe (resource, req_seq, end)
        self.assertEqual(B._emote_terminal_ticks(_ops("actor:a1", "j1", [_term_row(end, 7, row_kind="periodic")])), [])
        self.assertEqual(B._emote_terminal_ticks(_ops("server:perf", "j1", [_term_row(end, 7)])), [])
        self.assertEqual(B._emote_terminal_ticks(_ops("actor:a1", "j1", [_term_row(end, 7, observed_end_cause="cb_normal")])), [end])
        ops = (_ops("actor:a0", "j-roam", _roam_rows())
               + _ops("actor:a2", "j-roam2", _roam_rows())
               + _ops("actor:a0", "j-roam", _roam_rows()))  # tick duplicado
        series = B._roam_dest_series(ops)
        self.assertEqual(sorted(series), ["j-roam", "j-roam2"])
        self.assertEqual(len(series["j-roam"]), 4)
        self.assertEqual(series["j-roam"][1], (T0 + 20000.0, 2.0, 12.0))
        pts = [(0.0, 0.0, 0.0), (10000.0, 1.0, 6.0), (20000.0, 3.0, 18.0), (30000.0, 4.0, 24.0)]
        self.assertEqual(B._roam_dest_upper_bound(pts, 5000.0, 25000.0), 4.0)
        self.assertEqual(B._roam_dest_upper_bound(pts, 15000.0, 25000.0), 3.0)
        self.assertEqual(B._roam_dest_upper_bound([], 0.0, 1.0), 0.0)

    def test_t7_integration_prf02(self):
        rows = T._build_window_rows("fixture")
        base = [T._preflight_done()] + T._step_segment("fixture", rows=rows)
        with tempfile.TemporaryDirectory() as td:
            v = TB._eval_b(base + TB._evidence_recs("fixture", rows), td, "honest")
        self.assertEqual(T._chk(v, "PRF-02"), "pass", T._chk_detail(v, "PRF-02"))
        with tempfile.TemporaryDirectory() as td:
            v2 = TB._eval_b(list(base), td, "noevidence")
        self.assertNotEqual(T._chk(v2, "PRF-02"), "pass", T._chk_detail(v2, "PRF-02"))

    def test_t8_frontier_terminal_one_to_one(self):
        bounds = [(0.0, 10000.0), (10000.0, 20000.0), (20000.0, 30000.0), (30000.0, 40000.0)]
        # Un solo terminal en la frontera Q1/Q2 respalda como mucho UNA completion.
        self.assertEqual(B._assign_terminals_1to1([1.0, 1.0, 0.0, 0.0], [10000.0], bounds),
                         [1, 0, 0, 0])
        # Control: dos terminales distintos -> los dos cuartos quedan respaldados.
        self.assertEqual(B._assign_terminals_1to1([1.0, 1.0, 0.0, 0.0], [5000.0, 15000.0], bounds),
                         [1, 1, 0, 0])
        # Integracion: 4 completions (1/cuarto) y solo 3 terminales, uno de frontera Q1/Q2.
        comp = [0, 0, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 4]
        mutant = [T0 + 15000.0, T0 + 35000.0, T0 + 50000.0]  # el 1o cae en la frontera Q1/Q2
        viol, _ = B._cp_activity_violations(
            "fixture", _spec(), _cps_with_comp(comp), T0, T_END, None,
            terminals=mutant, roam_series=B._roam_dest_series(_honest_roam_ops()))
        self.assertTrue(any("assignable 1:1" in v for v in viol), viol)
        # Control verde: se anade un terminal exclusivo de Q2.
        green = mutant + [T0 + 20000.0]
        viol_g, _ = B._cp_activity_violations(
            "fixture", _spec(), _cps_with_comp(comp), T0, T_END, None,
            terminals=green, roam_series=B._roam_dest_series(_honest_roam_ops()))
        self.assertEqual(viol_g, [], viol_g)

    def test_t9_inc2_like_frontier(self):
        bounds = [(0.0, 15000.0), (15000.0, 30000.0), (30000.0, 45000.0), (45000.0, 60000.0)]
        six = [32000.0, 40000.0, 45000.0, 48000.0, 52000.0, 56000.0]
        self.assertEqual(B._assign_terminals_1to1([0.0, 0.0, 3.0, 3.0], six, bounds),
                         [0, 0, 3, 3])
        five = [32000.0, 40000.0, 45000.0, 48000.0, 52000.0]
        m = B._assign_terminals_1to1([0.0, 0.0, 3.0, 3.0], five, bounds)
        self.assertEqual(m[2] + m[3], 5)  # un credito sin respaldo

    def test_t10_exact_matching_beats_greedy(self):
        bounds = [(0.0, 15000.0), (15000.0, 30000.0), (30000.0, 45000.0), (45000.0, 60000.0)]
        # B=15000 elegible para Q1 y Q2; A=5000 solo Q1. Un voraz que diera B a Q1
        # dejaria Q2 sin terminal; el maximo exacto reasigna A->Q1, B->Q2.
        self.assertEqual(
            B._assign_terminals_1to1([1.0, 1.0, 0.0, 0.0], [15000.0, 5000.0], bounds),
            [1, 1, 0, 0])

    def test_t11_roam_inconclusive(self):
        # dj=3, ds=6, n_ent=1 -> tolerancia 3 >= dj: no concluyente, no pass.
        series = B._roam_dest_series(_honest_roam_ops(dest_scale=0.5))
        snap = {0: [(t, 0.5 * i) for i, t in enumerate(CP_TICKS)]}
        viol, msg = B._roam_series_check("fixture", series, CP_TICKS, snap)
        self.assertEqual(viol, [])
        self.assertIsNotNone(msg)
        self.assertIn("inconclusive", msg)
        # Control verde: dj=15, ds=15, tolerancia 3 < dj -> ([], None).
        series15 = {"j1": [(T0, 0.0, 0.0), (T_END, 15.0, 60.0)]}
        snap15 = {0: [(t, 15.0 * i / 12.0) for i, t in enumerate(CP_TICKS)]}
        self.assertEqual(B._roam_series_check("fixture", series15, CP_TICKS, snap15), ([], None))
        # Control rojo: ds=30 >> dj+tol -> violacion, sin no-concluyente prioritario.
        snap30 = {0: [(t, 30.0 * i / 12.0) for i, t in enumerate(CP_TICKS)]}
        viol_r, msg_r = B._roam_series_check("fixture", series15, CP_TICKS, snap30)
        self.assertTrue(any("duplicated legs" in v for v in viol_r), viol_r)
        self.assertIsNone(msg_r)

    def test_t12_roam_inconclusive_integration(self):
        viol, unres = _activity(_cps(), _honest_term_ops(), _honest_roam_ops(dest_scale=0.5))
        self.assertEqual(viol, [], viol)
        self.assertIsInstance(unres, str)
        self.assertIn("inconclusive", unres)


if __name__ == "__main__":
    unittest.main()
