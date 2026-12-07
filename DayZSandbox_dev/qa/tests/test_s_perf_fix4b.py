"""Regresiones offline fix4/fix4b de la sonda S-perf: modelo fake de la sonda
(X_Actor/X_Perf), cierre N6 del runner y checkpoint final.

No tiene oraculo propio: comprueba invariantes del fake y del runner contra
las firmas reales de `s_perf_eval`.
"""

from __future__ import annotations

import os
import re
import types
import unittest
from pathlib import Path
from unittest import mock

import s_perf_eval

CLEAR_RADIUS_M = s_perf_eval.CLEAR_RADIUS_M


class TestFix4ProbeRegressions(unittest.TestCase):
    """fix4: the probe must keep the documented optional defaults and must not
    lose the first warmup tick to the float32 sum rounding."""

    QA = Path(__file__).resolve().parent.parent
    ACTOR = QA / "probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c"
    PERF = QA / "probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Perf.c"

    def test_actor_optional_args_keep_defaults(self):
        text = self.ACTOR.read_text(encoding="utf-8")
        for call, key, var in (
            ("GetStr", "threat_case", "threat"),
            ("GetNum", "settle_window_ms", "settleF"),
            ("GetNum", "combat_wait_ms", "combatWaitF"),
        ):
            self.assertNotIn(
                f'{call}(args, "{key}", {var});',
                text,
                f"optional {key} loses its default when omitted (the helper resets the out-param)",
            )

    def test_optional_numeric_reads_use_temporaries(self):
        """Radius/seed/timeouts/sample/post keep their defaults through a temporary
        out-param (X_Actor.c). Reverting any one to the default variable goes red."""
        text = self.ACTOR.read_text(encoding="utf-8")
        reads = (
            ("radius_m", "radiusTmp", "radiusF"),
            ("seed_n", "seedTmp", "seedF"),
            ("start_timeout_ms", "startTmp", "startTimeoutF"),
            ("finish_timeout_ms", "finishTmp", "finishTimeoutF"),
            ("sample_step_ms", "stepTmp", "stepF"),
            ("post_watch_ms", "postTmp", "postWatchF"),
        )
        for key, tmp, default_var in reads:
            with self.subTest(key=key):
                self.assertIn(
                    f'if (GetNum(args, "{key}", {tmp}))',
                    text,
                    f"optional {key} must be read into a temporary so the default survives omission",
                )
                if key == "sample_step_ms":
                    # DoBehaviourRun reads sample_step_ms into stepF as a mandatory arg.
                    self.assertNotIn(
                        f'if (GetNum(args, "sample_step_ms", {default_var}))',
                        text,
                        "optional emote sample_step_ms lost its temporary",
                    )
                    # Integracion con S3: DoBehaviourRun lee la clave obligatoria como `bool hasStep = GetNum(...)`.
                    self.assertNotIn(
                        f'GetNum(args, "sample_step_ms", {default_var});',
                        text.replace(f'bool hasStep = GetNum(args, "sample_step_ms", {default_var});', ""),
                        "optional emote sample_step_ms lost its temporary",
                    )
                else:
                    self.assertNotIn(
                        f'GetNum(args, "{key}", {default_var})',
                        text,
                        f"optional {key} loses its default when omitted (read into the default out-param)",
                    )

    @staticmethod
    def _fake_ext():
        import fake_ext_actor
        import fake_peer

        class _Peer:
            lease_ms = 3000.0
            frame = 0

            def local_ms(self):
                return 1000.0

            def lease_valid(self):
                return True

            def is_transport_connected(self):
                return True

        ext = fake_ext_actor.ActorFakeExt()
        peer = _Peer()
        jobs = fake_peer.JobMgr(peer)
        ext.init(peer, jobs)
        ext.core_start = 1000.0
        ext.actors["a0"] = {"x": 0.0, "z": 0.0, "real_class": "eAI_SurvivorM_Mirek", "items": []}
        ext.actors["a1"] = {"x": 1.0, "z": 1.0, "real_class": "eAI_SurvivorF_Eva", "items": []}
        return ext

    @staticmethod
    def _patch_probe_source(text):
        import fake_ext_actor

        class _Src:
            def __init__(self, body):
                self.body = body

            def read_text(self, encoding=None, errors=None):
                return self.body

        return mock.patch.object(fake_ext_actor, "PROBE_ACTOR_SRC", _Src(text))

    def _behaviour_runs(self, nums):
        return self._fake_ext()._behaviour_run(
            {"op_id": "op-beh", "qa_fault": ""},
            {"str": {"actor_id": "a0", "mode": "ROAM"}, "num": nums, "rows": []},
        )

    def _emote_runs(self, nums):
        return self._fake_ext()._emote_run(
            {"op_id": "op-emo", "qa_fault": ""},
            {
                "str": {"actor_id": "a1", "emote_key": "clap", "test_case": "normal"},
                "num": nums,
                "rows": [],
            },
        )

    def test_fake_rejects_omitted_threat_case_like_a_bare_probe(self):
        with self._patch_probe_source('GetStr(args, "threat_case", threat);'):
            out = self._behaviour_runs(
                {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "radius_m": 6.0,
                 "settle_window_ms": 10000.0}
            )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_omitted_settle_window_like_a_bare_probe(self):
        with self._patch_probe_source('GetNum(args, "settle_window_ms", settleF);'):
            out = self._behaviour_runs(
                {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "radius_m": 6.0}
            )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_omitted_radius_like_a_bare_probe(self):
        with self._patch_probe_source('GetNum(args, "radius_m", radiusF);'):
            out = self._behaviour_runs(
                {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "settle_window_ms": 10000.0}
            )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_omitted_combat_wait_like_a_bare_probe(self):
        with self._patch_probe_source('GetNum(args, "combat_wait_ms", combatWaitF);'):
            out = self._emote_runs(
                {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0}
            )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_explicit_zero_combat_wait(self):
        out = self._emote_runs(
            {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0,
             "combat_wait_ms": 0.0}
        )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_rejects_explicit_nonpositive_radius(self):
        out = self._behaviour_runs(
            {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "radius_m": 0.0,
             "settle_window_ms": 10000.0}
        )
        self.assertEqual(out[:2], ("rejected", "bad_args"))

    def test_fake_probe_model_accepts_the_real_s_perf_payload(self):
        import fake_ext_actor

        self.assertFalse(fake_ext_actor.probe_resets_optional("threat_case"))
        self.assertFalse(fake_ext_actor.probe_resets_optional("settle_window_ms"))
        self.assertFalse(fake_ext_actor.probe_resets_optional("radius_m"))
        self.assertFalse(fake_ext_actor.probe_resets_optional("combat_wait_ms"))

        import fake_peer

        class _Peer:
            lease_ms = 3000.0
            frame = 0

            def local_ms(self):
                return 1000.0

            def lease_valid(self):
                return True

            def is_transport_connected(self):
                return True

        ext = fake_ext_actor.ActorFakeExt()
        peer = _Peer()
        jobs = fake_peer.JobMgr(peer)
        ext.init(peer, jobs)
        ext.core_start = 1000.0
        ext.actors["a0"] = {"x": 0.0, "z": 0.0, "real_class": "eAI_SurvivorM_Mirek", "items": []}
        ext.actors["a1"] = {"x": 1.0, "z": 1.0, "real_class": "eAI_SurvivorF_Eva", "items": []}
        beh = ext._behaviour_run(
            {"op_id": "op-beh", "qa_fault": ""},
            {
                "str": {"actor_id": "a0", "mode": "ROAM"},
                "num": {"duration_ms": 50000000.0, "sample_step_ms": 20000.0, "radius_m": 6.0},
                "rows": [],
            },
        )
        self.assertEqual(beh[:2], ("done", ""))
        emo = ext._emote_run(
            {"op_id": "op-emo", "qa_fault": ""},
            {
                "str": {"actor_id": "a1", "emote_key": "clap", "test_case": "normal"},
                "num": {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0},
                "rows": [],
            },
        )
        self.assertEqual(emo[:2], ("done", ""))

    @staticmethod
    def _perf_outcome(status="done", op_id="op", str_=None, num=None):
        return types.SimpleNamespace(
            status=status, reason="", op_id=op_id,
            payload={"str": dict(str_ or {}), "num": dict(num or {})},
        )

    @staticmethod
    def _snap(outcome):
        return {"outcomes": [outcome], "rows": [], "last": outcome, "pages_n": 1}

    def test_n6_closure_requires_confirmation_cleanup_and_empty_census(self):
        """Brief 2026-11-14-m1-f0.3-s-perf-brief.md:151: a confirmed operator pass is not
        enough; the closing cleanup must be clean and the final snapshot must show 0 own
        entities. Confirmation + partial cleanup + 1 own entity must still run cycle 2."""
        import s_perf_run

        class _Ctx:
            def record_scenario(self, row):
                pass

        clean = self._perf_outcome(op_id="c2", str_={"cleanup_status": "clean"})
        partial = self._perf_outcome(op_id="c1", str_={"cleanup_status": "partial_foreign_content"})
        empty = self._snap(self._perf_outcome(op_id="final", num={"roots_alive_n": 0, "entities_alive_n": 0}))
        one_own = self._snap(self._perf_outcome(op_id="final", num={"roots_alive_n": 1, "entities_alive_n": 1}))

        def run(confirmed, cleanup, final):
            with (
                mock.patch.object(s_perf_run, "_snap_all", lambda ctx, step, **kw: self._snap(self._perf_outcome())),
                mock.patch.object(s_perf_run, "_cleanup", lambda ctx, fx, **kw: cleanup),
                mock.patch.object(s_perf_run.f03_common, "await_operator",
                                  lambda *a, **kw: {"ok": confirmed, "reason": ""}),
                mock.patch.object(s_perf_run, "_final_snap", lambda ctx, fx, **kw: final),
            ):
                return s_perf_run._n6_foreign(_Ctx(), {})

        self.assertTrue(run(True, clean, empty))
        self.assertFalse(run(False, clean, empty))
        self.assertFalse(run(True, partial, one_own))
        self.assertFalse(run(True, clean, one_own))

    def test_runner_skips_cycle2_preflight_after_failed_n6_teardown(self):
        import s_perf_run

        calls = {"pf2": 0}
        done = self._perf_outcome(op_id="done")
        partial = self._perf_outcome(op_id="c1", str_={"cleanup_status": "partial_foreign_content"})
        empty = self._snap(self._perf_outcome(op_id="snap", num={"roots_alive_n": 0, "entities_alive_n": 0}))

        def _pf2(ctx, fixture):
            calls["pf2"] += 1
            return done

        class _Ctx:
            def record_scenario(self, row):
                pass

        noop = lambda *a, **k: None
        with (
            mock.patch.object(s_perf_run, "_preflight_wait_director", lambda ctx, fx: done),
            mock.patch.object(s_perf_run, "_apply", lambda ctx, fx, step, **kw: done),
            mock.patch.object(s_perf_run, "_run_window", lambda ctx, fx, step: {}),
            # The REAL battery runs so the N6 result is propagated through both returns.
            mock.patch.object(s_perf_run, "_snap_all", lambda ctx, step, **kw: empty),
            mock.patch.object(s_perf_run, "_n1a_probe", noop),
            mock.patch.object(s_perf_run, "_n1b_probe", noop),
            mock.patch.object(s_perf_run, "_n2_client", noop),
            mock.patch.object(s_perf_run, "_budget_at_cap", noop),
            mock.patch.object(s_perf_run, "_n5_battery", noop),
            mock.patch.object(s_perf_run, "_n4_area", noop),
            mock.patch.object(s_perf_run, "_cleanup", lambda ctx, fx, **kw: partial),
            mock.patch.object(s_perf_run.f03_common, "await_operator", lambda *a, **k: {"ok": False}),
            mock.patch.object(s_perf_run, "_preflight", _pf2),
            mock.patch.object(s_perf_run, "_final_snap", lambda ctx, fx, **kw: empty),
            mock.patch.object(s_perf_run, "_fases", lambda: None),
            mock.patch.object(s_perf_run, "_fase_on", lambda fases, tag: True),
        ):
            s_perf_run._run_run_part(_Ctx())
        self.assertEqual(calls["pf2"], 0)

    def test_warmup_gate_uses_exact_elapsed(self):
        text = self.PERF.read_text(encoding="utf-8")
        self.assertNotIn("tickMs < m_StartTickMs + m_WarmupMs", text)
        self.assertIn("tickMs - m_StartTickMs < m_WarmupMs", text)

    def test_warmup_real_numbers_reproduce_the_rounding(self):
        import struct

        def f32(x):
            return struct.unpack("f", struct.pack("f", x))[0]

        start = f32(259622.015625)   # job start_tick_ms in the real run
        warmup = f32(30000.0)
        row0 = f32(289622.0)         # first tick_ms emitted by the real sampler
        self.assertEqual(f32(start + warmup), row0)
        self.assertLess(f32(row0 - start), warmup)
        row1 = f32(289622.25)
        self.assertGreaterEqual(f32(row1 - start), warmup)


class N6FinalFloatTolerance(unittest.TestCase):
    """Premortem Neon 02:20: el puente real puede serializar contadores Enforce como float/str ("0.0")."""

    def _final(self, v):
        from types import SimpleNamespace
        last = SimpleNamespace(status="done", payload={"num": {"roots_alive_n": v, "entities_alive_n": v}})
        return {"last": last, "rows": []}

    def test_zero_as_float_or_string_is_empty(self):
        from qa import s_perf_run as r
        for v in (0, 0.0, "0", "0.0"):
            self.assertTrue(r._n6_final_has_no_own_entities(self._final(v)), v)

    def test_nonzero_or_garbage_is_not_empty(self):
        from qa import s_perf_run as r
        for v in (1, 0.5, "1.0", "x", None):
            self.assertFalse(r._n6_final_has_no_own_entities(self._final(v)), v)


class EnforceNoLeadingOperatorTests(unittest.TestCase):
    """Compilacion real 02:28: Enforce Script da 'Syntax error' con `||`/`&&` al INICIO de linea (continuacion de expresion)."""

    def test_probe_sources_have_no_line_leading_logical_operator(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "probe")
        bad = []
        for dp, _dn, fns in os.walk(root):
            for fn in fns:
                if not fn.endswith(".c"):
                    continue
                p = os.path.join(dp, fn)
                with open(p, encoding="utf-8", errors="replace") as fh:
                    for i, line in enumerate(fh, 1):
                        s = line.lstrip()
                        if s.startswith("||") or s.startswith("&&"):
                            bad.append("%s:%d" % (os.path.relpath(p, root), i))
        self.assertEqual(bad, [])


class ActorObservePerActorTests(unittest.TestCase):
    """Partida real S-perf 02:48: act_observe de area con 3-4 actores desborda las 14 filas (payload_overflow)."""

    def _driver(self, n):
        from qa import s_perf_run as r
        calls = []

        def fake_call(ctx, verb, strs=None, nums=None, **kw):
            calls.append((verb, dict(nums or {})))
            return types.SimpleNamespace(status="done", reason="", op_id="op%d" % len(calls), payload={})
        drv = r._ActorDriver(object(), "inc2", n)
        return r, drv, calls, fake_call

    def test_up_to_two_actors_keep_single_area_observe(self):
        r, drv, calls, fake = self._driver(2)
        with mock.patch.object(r, "_actor_call", fake):
            drv._observe_all()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1]["radius_m"], r.CLEAR_RADIUS_M)

    def test_three_or_four_actors_are_observed_one_by_one_around_spawn(self):
        from qa import s_perf_eval
        for n in (3, 4):
            r, drv, calls, fake = self._driver(n)
            with mock.patch.object(r, "_actor_call", fake):
                drv._observe_all()
            self.assertEqual(len(calls), n)
            for a, (verb, nums) in enumerate(calls):
                ax, _y, az = s_perf_eval.spawn_pos_actor(a)
                self.assertEqual((verb, nums["center_x_m"], nums["center_z_m"], nums["radius_m"]),
                                 ("act_observe", ax, az, r.OBS_ACTOR_RADIUS_M))
                self.assertLess(nums["radius_m"], 7.5)  # la rejilla es de 15 m

    def test_first_failure_is_returned_and_stops(self):
        from qa import s_perf_run as r
        n = {"i": 0}

        def fake_call(ctx, verb, strs=None, nums=None, **kw):
            n["i"] += 1
            st = "error" if n["i"] == 2 else "done"
            return types.SimpleNamespace(status=st, reason="x", op_id="o%d" % n["i"], payload={})
        drv = r._ActorDriver(object(), "inc2", 4)
        with mock.patch.object(r, "_actor_call", fake_call):
            out = drv._observe_all()
        self.assertEqual((out.status, n["i"]), ("error", 2))


class FinalCheckpointLeadTests(unittest.TestCase):
    """Partida real S-perf 02:48: la ultima pagina del checkpoint 12 caia tras el terminal del job."""

    def test_only_last_checkpoint_moves_earlier_and_gap_stays_valid(self):
        from qa import s_perf_run as r, s_perf_eval as e
        base = [100.0 + 5.0 * i for i in range(13)]
        out = r._final_cp_lead(base)
        self.assertEqual(out[0], base[0])
        self.assertAlmostEqual(base[-1] - out[-1], r.FINAL_CP_LEAD_S)
        for x, y in zip(out, out[1:]):
            gap_ms = (y - x) * 1000.0
            self.assertGreaterEqual(gap_ms, e.CP_GAP_MIN_MS)
            self.assertLessEqual(gap_ms, e.CP_GAP_MAX_MS)
            # cadencia de criaturas del evaluador: [4000, 6000] ms con holgura nominal
            self.assertGreaterEqual(gap_ms, 4500.0)
            self.assertLessEqual(gap_ms, 5500.0)
            self.assertGreaterEqual(y - x, r.SNAP_MIN_GAP_S)

    def test_short_lists_untouched(self):
        from qa import s_perf_run as r
        self.assertEqual(r._final_cp_lead([5.0]), [5.0])
        self.assertEqual(r._final_cp_lead([]), [])


class EnforceIntDivisionSpawnGridTests(unittest.TestCase):
    """Partida real S-perf 02:48: en Enforce `/` entre int da float: z = 7525 + (i / 10) * 2.5 derivaba 0,25 m por objeto
    (objeto 4 a 0,75 m de su spawn > 0,5 m) y el actor impar quedaba a 7,5 m en vez de 15 m. Se exige division exacta."""

    def test_spawn_grid_divisions_use_exact_multiples(self):
        p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "probe", "DayZSandbox_QA",
                         "scripts", "5_Mission", "DSBX_QA_X_Perf.c")
        with open(p, encoding="utf-8") as fh:
            src = fh.read()
        self.assertEqual(re.findall(r"\(\s*[ia]\s*/\s*\d+\s*\)\s*\*", src), [])
        for frag in ("((i - modI) / 10) * 2.5", "((i - modI) / 5) * 4.0", "((a - modI) / 2) * 15.0"):
            self.assertIn(frag, src)

    def test_exact_formula_matches_oracle_spawn_positions(self):
        from qa import s_perf_eval as e
        for i in range(40):
            modI = i % 10
            z = 7525.0 + float((i - modI) / 10) * 2.5
            self.assertAlmostEqual(z, e.spawn_pos_object(i)[2])
        for a in range(4):
            modI = a % 2
            self.assertAlmostEqual(7470.0 - float((a - modI) / 2) * 15.0, e.spawn_pos_actor(a)[2])


if __name__ == "__main__":
    unittest.main()
