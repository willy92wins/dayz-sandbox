"""S-perf cadena de gestos por tiempo (encargo SPERF_GESTOS).

Escenario offline con reloj virtual: ops de puente de 0,2 s, paginas de
snapshot de 0,5 s (5 por checkpoint) y un clap que acaba SOLO a los 3,0 s
de arrancar en el motor (partida real f3924d8). Se mide el hueco entre el
final de un clap y el arranque del siguiente dentro de la ventana medida,
con 1 y con 2 actores de gesto. El puente falso reproduce la sonda:
``act_emote_run`` contesta ``busy`` si el trabajo anterior del actor sigue
vivo (DSBX_QA_Jobs.c StartJob: recurso ``actor:<id>`` aun no liberado) y lo
acepta si ya termino, aunque el runner aun no lo haya leido ni liberado.
"""
from __future__ import annotations

import collections
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import f03_common
import wire
from qa import s_perf_run as r

OP_S = 0.2
SNAP_PAGE_S = 0.5
CLAP_S = 3.0
ENGINE_LAG_S = 0.1  # arranque en el motor tras la peticion (hecho medido)


def _outcome(op_id, verb, payload, issued, clock_t, status="done", reason=""):
    return f03_common.OpOutcome(
        op_id=op_id, peer="server", verb=verb, status=status, reason=reason, dup=False,
        issued_ms=issued * 1000.0, recv_ms=clock_t * 1000.0, done_ms=clock_t * 1000.0,
        frame_recv=1, frame_done=1, read={}, payload=payload,
    )


def _norm_args(payload):
    if isinstance(payload, dict) and {"sk", "sv", "nk", "nv"} <= set(payload):
        return wire.unpack_payload(payload)
    return payload or {}


class VClock:
    def __init__(self, start=1000.0):
        self.t = float(start)

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += float(seconds)


class GestosBridge:
    """Puente falso: clap natural de 3,0 s, busy como la sonda, snapshot 5x0,5 s."""

    def __init__(self, clock):
        self.clock = clock
        self.seq = 0
        self.t0 = None
        self.window_job = ""
        self.jobs = {}
        self.emote_jobs = set()
        self.roam_jobs = set()
        self.current = {}  # actor_id -> job de gesto vigente en la sonda
        self.releases = collections.Counter()
        self.reads = collections.Counter()
        self.starts = []  # {actor, issued, engine_start, job}
        self.cb_normal_jobs = set()
        self.ops = []

    def _next_id(self, prefix):
        self.seq += 1
        return f"{prefix}{self.seq}"

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        page_n = int((args.get("num") or {}).get("page_n", 0) or 0)
        issued = self.clock.t
        self.clock.t += SNAP_PAGE_S if verb == "perf_snap" else OP_S
        status, reason = "done", ""
        if verb == "job_read":
            out, job = self._job_read(job, page_n, issued)
        elif verb == "act_emote_run":
            out, job = self._act_emote(args, issued)
            status, reason = out.status, out.reason
        elif verb == "act_behaviour_run":
            out, job = self._act_roam(args, issued)
        elif verb == "perf_window_start":
            out, job = self._window_start(issued)
        elif verb == "perf_snap":
            out = _outcome(self._next_id("o"), verb,
                           {"str": {}, "num": {"pages_n": 5}, "rows": []}, issued, self.clock.t)
            job = ""
        elif verb == "job_free":
            self.releases[job] += 1
            out = _outcome(self._next_id("o"), verb, {"str": {}, "num": {}, "rows": []},
                           issued, self.clock.t)
        elif verb == "job_stop":
            rec = self.jobs.get(job)
            if rec is not None:
                rec["terminal"] = min(rec["terminal"], self.clock.t)
            out = _outcome(self._next_id("o"), verb, {"str": {}, "num": {}, "rows": []},
                           issued, self.clock.t)
        else:
            out = _outcome(self._next_id("o"), verb, {"str": {}, "num": {}, "rows": []},
                           issued, self.clock.t)
        self.ops.append({"verb": verb, "job": job, "issued": issued, "result": self.clock.t,
                         "status": status})
        return out

    def _act_emote(self, args, issued):
        actor_id = str((args.get("str") or {}).get("actor_id") or "")
        cur = self.current.get(actor_id)
        if cur and self.jobs[cur]["terminal"] > issued:
            # La sonda: StartJob devuelve "busy" (recurso actor:<id> vivo).
            return (_outcome(self._next_id("o"), "act_emote_run",
                             {"str": {}, "num": {}, "rows": []}, issued, self.clock.t,
                             status="rejected", reason="busy"), "")
        job = self._next_id("e")
        engine_start = self.clock.t + ENGINE_LAG_S
        self.jobs[job] = {"actor": actor_id, "engine_start": engine_start,
                          "terminal": engine_start + CLAP_S, "status": "running"}
        self.emote_jobs.add(job)
        self.current[actor_id] = job
        self.starts.append({"actor": actor_id, "issued": issued,
                            "engine_start": engine_start, "job": job})
        return (_outcome(self._next_id("o"), "act_emote_run",
                         {"str": {"job": job}, "num": {}, "rows": []}, issued, self.clock.t), job)

    def _act_roam(self, args, issued):
        actor_id = str((args.get("str") or {}).get("actor_id") or "")
        job = self._next_id("b")
        self.jobs[job] = {"actor": actor_id, "engine_start": self.clock.t,
                          "terminal": float("inf"), "status": "running"}
        self.roam_jobs.add(job)
        return (_outcome(self._next_id("o"), "act_behaviour_run",
                         {"str": {"job": job}, "num": {}, "rows": []}, issued, self.clock.t), job)

    def _window_start(self, issued):
        job = "win"
        self.window_job = job
        self.t0 = self.clock.t
        self.jobs[job] = {"actor": "", "engine_start": self.clock.t,
                          "terminal": self.t0 + r.WARMUP_MS / 1000.0 + r.DURATION_MS / 1000.0,
                          "status": "running"}
        return (_outcome(self._next_id("o"), "perf_window_start",
                         {"str": {"job": job}, "num": {}, "rows": []}, issued, self.clock.t), job)

    def _job_read(self, job, page_n, issued):
        self.reads[job] += 1
        rec = self.jobs.get(job)
        if rec is None:
            payload = {"str": {"state": ""}, "num": {"pages_n": 1, "rows_total_n": 0}, "rows": []}
            return _outcome(self._next_id("o"), "job_read", payload, issued, self.clock.t), job
        if rec["status"] == "running" and self.clock.t >= rec["terminal"]:
            rec["status"] = "done"
        state = rec["status"]
        rows = []
        num = {"pages_n": 1, "rows_total_n": 0}
        if job in self.emote_jobs:
            num = {"pages_n": 1, "rows_total_n": 12,
                   "start_tick_ms": rec["engine_start"] * 1000.0,
                   "end_tick_ms": rec["terminal"] * 1000.0 if state == "done" else 0.0}
            if state == "done":
                self.cb_normal_jobs.add(job)
                rows = [{
                    "req_tick_ms": (rec["engine_start"] - ENGINE_LAG_S) * 1000.0,
                    "start_tick_ms": rec["engine_start"] * 1000.0,
                    "cancel_req_tick_ms": 0.0, "cleanup_tick_ms": 0.0,
                    "end_tick_ms": rec["terminal"] * 1000.0,
                    "on_finish_called_b": 1.0, "observed_end_cause": "cb_normal",
                    "row_kind": "event",
                }]
        elif job == self.window_job:
            num = {"pages_n": 1, "rows_total_n": 61 if state == "done" else 0}
        payload = {"str": {"state": state}, "num": num, "rows": rows}
        return _outcome(self._next_id("o"), "job_read", payload, issued, self.clock.t), job

    def read_job_pages(self, ctx, peer, job_id, **kwargs):
        self.issue_one(ctx, peer, "job_read", wire.pack_payload({"job": job_id}, {"page_n": 0}))
        rows = [{"pad": 0} for _ in range(r.EXPECTED_ROWS)]
        out = _outcome(self._next_id("o"), "job_read",
                       {"str": {"state": "done"}, "num": {"pages_n": 1, "rows_total_n": len(rows)},
                        "rows": rows}, self.clock.t, self.clock.t)
        return {"outcomes": [out], "rows": rows, "num": {"pages_n": 1, "rows_total_n": len(rows)},
                "str": {"state": "done"}}


class FakeCtx:
    def __init__(self, clock, root):
        self.clock = clock
        self.samples_dir = Path(root)
        self.samples_dir.mkdir(parents=True, exist_ok=True)
        self.rows = []

    def record_scenario(self, row):
        self.rows.append(row)

    def now_h_ms(self):
        return int(self.clock.t * 1000.0)


def _run(step_id):
    clock = VClock()
    bridge = GestosBridge(clock)
    with tempfile.TemporaryDirectory() as tmp:
        ctx = FakeCtx(clock, tmp)
        with mock.patch.object(r.time, "monotonic", clock.monotonic), \
                mock.patch.object(r.time, "sleep", clock.sleep), \
                mock.patch.object(r.f03_common, "issue_one", bridge.issue_one), \
                mock.patch.object(r.f03_common, "read_job_pages", bridge.read_job_pages):
            result = r._run_window(ctx, {}, step_id)
    return bridge, ctx, result


def _gaps_in_window(bridge):
    """Hueco arranque_siguiente - fin_anterior, por actor, con el fin en la ventana medida."""
    lo = bridge.t0 + r.WARMUP_MS / 1000.0
    hi = bridge.t0 + (r.WARMUP_MS + r.DURATION_MS) / 1000.0
    gaps = []
    by_actor = collections.defaultdict(list)
    for s in bridge.starts:
        by_actor[s["actor"]].append(s)
    for actor, starts in by_actor.items():
        starts.sort(key=lambda s: s["engine_start"])
        for prev, nxt in zip(starts, starts[1:]):
            end = prev["engine_start"] + CLAP_S
            if lo <= end <= hi:
                # Solo cuenta el hueco DENTRO de la ventana medida: lo que
                # queda tras el cierre (hi) no lo ve ninguna fila de 1 Hz.
                gaps.append(min(nxt["engine_start"], hi) - end)
    return gaps


class GestureGapTests(unittest.TestCase):
    def _check(self, step_id, n_emote_actors):
        bridge, ctx, result = _run(step_id)
        self.assertFalse(result.get("fatal"), f"ventana fatal en {step_id}: {result}")
        gaps = _gaps_in_window(bridge)
        self.assertGreaterEqual(len(gaps), 8 * n_emote_actors,
                                f"pocos ciclos medidos en {step_id}: {len(gaps)}")
        gaps_sorted = sorted(gaps)
        median = gaps_sorted[len(gaps_sorted) // 2]
        print(f"[gestos {step_id}] n={len(gaps)} median={median*1000:.0f} ms "
              f"max={max(gaps)*1000:.0f} ms")
        self.assertLessEqual(max(gaps), 0.9,
                             f"hueco maximo {max(gaps)*1000:.0f} ms > 900 ms en {step_id} "
                             f"(gaps={[round(g*1000) for g in gaps_sorted[-5:]]})")
        self.assertLess(median, 0.6,
                        f"hueco habitual (mediana) {median*1000:.0f} ms >= 600 ms en {step_id}")
        # El oraculo sellado da PRF-02 por fallido con un solo act_* rechazado.
        rejected = [op for op in bridge.ops if op["verb"] == "act_emote_run" and op["status"] != "done"]
        self.assertEqual(rejected, [], f"gestos rechazados en {step_id}")
        # PRF-03: 2000+500 ms entre sondeos de ventana, tambien con las esperas de la cadena por tiempo.
        polls = [op["issued"] for op in bridge.ops if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        self.assertGreater(len(polls), 20)
        # El checkpoint final lee 5 paginas seguidas sin sondeo: ese hueco lo cubre test_s_perf_guard.py.
        fin = bridge.t0 + (r.WARMUP_MS + r.DURATION_MS) / 1000.0 - 2.5
        self.assertLessEqual(max(b - a for a, b in zip(polls, polls[1:]) if a < fin), 2.5)
        # Prueba 2: un solo job_free por trabajo, ningun trabajo sin leer,
        # terminales cb_normal en la evidencia leida.
        bad_free = {j: bridge.releases[j] for j in bridge.emote_jobs if bridge.releases[j] != 1}
        self.assertEqual(bad_free, {}, f"job_free != 1 en {step_id}: {bad_free}")
        unread = [j for j in bridge.emote_jobs if bridge.reads[j] < 1]
        self.assertEqual(unread, [], f"trabajos de gesto sin leer en {step_id}: {unread}")
        self.assertEqual(bridge.cb_normal_jobs, bridge.emote_jobs,
                         f"trabajos sin terminal cb_normal leido en {step_id}: "
                         f"{bridge.emote_jobs - bridge.cb_normal_jobs}")
        cycles = [row for row in ctx.rows if row.get("check") == "emote_cycle"]
        self.assertEqual(len(cycles), len(bridge.emote_jobs),
                         f"emote_cycle {len(cycles)} != jobs {len(bridge.emote_jobs)} en {step_id}")

    def test_gap_one_emote_actor(self):
        self._check("inc1", 1)

    def test_gap_two_emote_actors(self):
        self._check("inc2", 2)


class RealLatencyTests(unittest.TestCase):
    """Con las latencias de la partida real 263f0ae un hueco de 1 s deja dos filas seguidas sin clap (PRF-02)."""

    def test_gap_and_cadence_with_real_latencies(self):
        for page_s in (0.2, 0.35):
            for op_s in (0.1, 0.17, 0.2, 0.22):
                for step_id in ("inc1", "inc2"):
                    with self.subTest(page_s=page_s, op_s=op_s, step_id=step_id),                             mock.patch.multiple(sys.modules[__name__], SNAP_PAGE_S=page_s, OP_S=op_s):
                        bridge, _ctx, result = _run(step_id)
                        self.assertFalse(result.get("fatal"))
                        self.assertLessEqual(max(_gaps_in_window(bridge)), 0.85)
                        self.assertEqual([op for op in bridge.ops if op["verb"] == "act_emote_run"
                                          and op["status"] != "done"], [])
                        snaps = [op["issued"] for op in bridge.ops if op["verb"] == "perf_snap"][::5]
                        self.assertEqual(len(snaps), r.CP_COUNT)
                        self.assertGreaterEqual(min(b - a for a, b in zip(snaps, snaps[1:])), 4.0)


class FakePeerClapTimingTests(unittest.TestCase):
    def test_fake_clap_finishes_alone_at_3s_with_cancel_retry(self):
        import fake_ext_actor as fa

        ext = fa.ActorFakeExt()
        ext.catalog = {"clap": (1101, 1101)}
        ext.peer = types.SimpleNamespace(frame=1)
        ext.actors = {"a1": {"x": 0.0, "z": 0.0, "items": []}}
        req = fa.Req(ext, 1, "a1", "clap", "normal", "", 1000.0,
                     {"sample_step_ms": 250.0, "start_timeout_ms": 5000.0,
                      "finish_timeout_ms": 5000.0, "cancel_retry_ms": 400.0})
        req.tick(1300.0)  # liga el callback (start_due = req + 300 ms)
        self.assertGreater(req.start_tick, 0.0)
        for now in (2000.0, 3000.0, 4299.0):
            req.tick(now)
            self.assertEqual(req.on_finish, 0, f"clap cerro antes de 3,0 s (now={now})")
        req.tick(4300.0)
        self.assertEqual(req.on_finish, 1)
        self.assertEqual(req.cause, "cb_normal")
        self.assertAlmostEqual(req.end_tick - req.start_tick, 3000.0, delta=1.0)


if __name__ == "__main__":
    unittest.main()
