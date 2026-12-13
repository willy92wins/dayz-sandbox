"""S-perf guard-prf02: guarda adaptativa por operacion y job_free diferido.

Incluye unitarias de A/B, dos e2e offline que ejecutan el ``_run_window`` real con reloj virtual y puente falso
(el de latencias de Willy, con 21 semillas y el criterio (iii) sobre sus muestras juntas), el control con la
politica vieja (guarda de pase 1,3 s) y cuatro mutantes que deben dar rojo.
"""
from __future__ import annotations

import collections
import inspect
import json
import math
import random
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

DATA_DIR = Path(__file__).resolve().parent / "data"
WILLY_LAT = DATA_DIR / "sperf_lat_willy_20261130.json"
WILLY_SHA256 = "e0fc38c90bfe950d1fc516a942e11b0519146169b3b543652076a105c7be20b9"
# Semillas del barrido con latencias de Willy: la de siempre y las 20 siguientes. El criterio (iii) de ese barrido se
# juzga con las muestras de las 21 juntas (issue 52, decision del Auditor del 5-dic-2026; NOTES_s_perf_guard.md, 7).
WILLY_SEEDS = [20261130] + list(range(1, 21))
CONST_200_MS = 200.0
ZONE_OUTER_S = 2.3          # zona de guardas del informe (1,3 de pase + ~1,0 de cadena de snapshot)
UNRECOVERABLE_S = 0.6       # dentro de la guarda nueva ninguna op cabe: no se compara
GRID_PERIOD_S = 2.5         # terminales de los dos actores casi simultaneos, con fase que deriva frente a los checkpoints
GRID_OFFSET_S = 2.3         # fase por defecto (usos unitarios); los e2e barren PHASE_OFFSETS
PHASE_OFFSETS = [k * 0.25 for k in range(10)]  # barrido uniforme de todo [0, GRID_PERIOD_S)
# Cota (iii) del pool, ronda 5 (Neon5 §3): sobrecoste maximo de un actor cortado por un checkpoint =
# MAINT_OP_GUARD_S (0,60: espera hasta el checkpoint) + L_snap0_p90 (0,20: pagina 0 del snapshot antes del primer
# poll_cb) + L_poll_p90 (0,20: sondeo de ventana obligatorio en poll_cb cuando next_poll cae dentro de
# WINDOW_POLL_GUARD_S) + tick (0,03) = 1,03 s. Sustituye a LATENCY_MARGIN_S=0.75 (0,60+0,15: no derivable).
# Tope por fase (fases con >=4 muestras en zona), Neon6 §3: cota del pool + 0,10*N*(T_poll 1,00 + L_poll 0,20) con N
# actores a la vez; el barrido corre inc2, con 2: 1,27 s. Las dos cotas, por decision del Auditor del 5-dic-2026
# (issue 41). Ver NOTES_s_perf_guard.md "CAMBIO DE CRITERIO (iii)" y 6.4. Con latencias sorteadas se aplican a las
# muestras de las semillas de WILLY_SEEDS juntas (issue 52, NOTES 7).
LATENCY_BOUND_S = 0.60 + 0.20 + 0.20 + 0.03
POOL_LATENCY_CAP_S = LATENCY_BOUND_S
PER_PHASE_LATENCY_CAP_S = LATENCY_BOUND_S + 0.10 * 2 * (1.00 + 0.20)
# Limite PRF-03 entre emisiones de sondeo de ventana: cadena 2000+500 ms del
# oraculo (qa/s_perf_eval.py:2998 _poll_tol_ms=500.0 y :3131 2000.0+_poll_tol_ms;
# identico en qa/s_perf_eval_b.py:3329 y :3462). 2,5 s entre job_read de ventana.
PRF03_POLL_MAX_GAP_S = (2000.0 + 500.0) / 1000.0


def _pct(values, q):
    if not values:
        return None
    vals = sorted(values)
    i = (len(vals) - 1) * q
    lo = int(i)
    hi = min(lo + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (i - lo)


def _outcome(op_id, verb, payload, issued, clock_t):
    return f03_common.OpOutcome(
        op_id=op_id, peer="server", verb=verb, status="done", reason="", dup=False,
        issued_ms=issued * 1000.0, recv_ms=clock_t * 1000.0, done_ms=clock_t * 1000.0,
        frame_recv=1, frame_done=1, read={}, payload=payload,
    )


def _norm_args(payload):
    if isinstance(payload, dict) and {"sk", "sv", "nk", "nv"} <= set(payload):
        return wire.unpack_payload(payload)
    return payload or {}


def _in_snapshot_cb():
    frame = inspect.currentframe()
    try:
        frame = frame.f_back
        while frame is not None:
            if frame.f_code.co_name in ("_poll_and_maintain", "_maintain_only"):
                return True
            frame = frame.f_back
    finally:
        del frame
    return False


# Los trabajos falsos de este fichero acaban en instantes arbitrarios: es la via clasica, la de los gestos que no
# acaban solos. La cadena por tiempo, con claps de 3,0 s, se prueba en test_s_perf_gestos.py.
_SIN_CADENA = mock.patch.multiple(r._ActorDriver, _timed_phase=lambda self, *a, **k: (set(), False),
                                  _quiet_deadline=lambda self, allow_new, deadline: deadline,
                                  timed_due=lambda self: False)


def setUpModule():
    _SIN_CADENA.start()


def tearDownModule():
    _SIN_CADENA.stop()


class VClock:
    def __init__(self, start=1000.0):
        self.t = float(start)

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += float(seconds)

    def advance(self, seconds):
        self.t += float(seconds)


class FakeBridge:
    """Puente falso: cada op avanza el reloj y los actores de gesto siguen una rejilla de terminales."""

    def __init__(self, clock, draw_ms):
        self.clock = clock
        self.draw_ms = draw_ms
        self.seq = 0
        self.t0 = None
        self.window_job = ""
        self.jobs = {}
        self.emote_jobs = set()
        self.roam_jobs = set()
        self.releases = collections.Counter()
        self.ops = []
        self.starts = []

    def _next_id(self, prefix):
        self.seq += 1
        return f"{prefix}{self.seq}"

    def _latency(self):
        return float(self.draw_ms()) / 1000.0

    def _next_terminal(self, now):
        if self.t0 is None:
            return now + 4.0
        base = self.t0 + GRID_OFFSET_S
        # Ningun job sintetico mas corto que EMOTE_FIRST_POLL_S+0,5 s: maintain no lee antes de ese
        # primer sondeo, y un terminal anterior inyecta latencia ciega ficticia que infla p90_out.
        k = int(math.floor((now + r.EMOTE_FIRST_POLL_S + 0.5 - base) / GRID_PERIOD_S)) + 1
        if k < 0:
            k = 0
        return base + k * GRID_PERIOD_S

    def _kind(self, verb, job):
        if verb == "act_emote_run":
            return "maint"
        if verb == "job_read":
            if job and job == self.window_job:
                return "poll"
            return "maint" if job in self.emote_jobs else "other"
        if verb == "job_free":
            return "maint" if job in self.emote_jobs else "other"
        if verb == "perf_snap":
            return "snap"
        return "other"

    def _record(self, verb, job, page_n, issued, in_snapshot):
        self.ops.append({
            "verb": verb, "job": job, "page_n": page_n, "issued": issued,
            "result": self.clock.t, "kind": self._kind(verb, job),
            "in_snapshot": bool(in_snapshot),
        })

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        page_n = int((args.get("num") or {}).get("page_n", 0) or 0)
        issued = self.clock.t
        in_snap = _in_snapshot_cb()
        self.clock.advance(self._latency())

        if verb == "job_read":
            out, job = self._job_read(job, page_n)
        elif verb == "act_emote_run":
            out, job = self._act_emote(args, issued)
        elif verb == "act_behaviour_run":
            out, job = self._act_roam(args)
        elif verb == "perf_window_start":
            out, job = self._window_start()
        elif verb == "perf_snap":
            out, job = self._snap(page_n)
        elif verb == "job_free":
            self.releases[job] += 1
            out = _outcome(self._next_id("o"), verb, {"str": {}, "num": {}, "rows": []},
                           issued, self.clock.t)
        elif verb == "job_stop":
            rec = self.jobs.get(job)
            if rec is not None:
                rec["status"] = "done"
                rec["terminal"] = self.clock.t
            out = _outcome(self._next_id("o"), verb, {"str": {}, "num": {}, "rows": []},
                           issued, self.clock.t)
        else:
            out = _outcome(self._next_id("o"), verb, {"str": {}, "num": {}, "rows": []},
                           issued, self.clock.t)
        self._record(verb, job, page_n, issued, in_snap)
        return out

    def _job_read(self, job, page_n):
        rec = self.jobs.get(job)
        if rec is None:
            state = ""
            num = {"pages_n": 1, "rows_total_n": 0}
            rows = []
        else:
            if rec["status"] == "running" and self.clock.t >= rec["terminal"]:
                rec["status"] = "done"
            state = rec["status"]
            if job in self.emote_jobs:
                term_ms = rec["terminal"] * 1000.0
                rows = []
                if page_n > 0 and state == "done":
                    rows = [{
                        "req_tick_ms": term_ms - 6000.0,
                        "start_tick_ms": term_ms - 5000.0,
                        "cancel_req_tick_ms": term_ms - 4000.0,
                        "cleanup_tick_ms": term_ms - 1000.0,
                        "end_tick_ms": term_ms,
                    }]
                num = {"pages_n": 2, "rows_total_n": 2, "end_tick_ms": term_ms}
            elif job == self.window_job:
                num = {"pages_n": 1, "rows_total_n": 61 if state == "done" else 0}
                rows = []
            else:
                num = {"pages_n": 1, "rows_total_n": 0}
                rows = []
        payload = {"str": {"state": state}, "num": num, "rows": rows}
        return _outcome(self._next_id("o"), "job_read", payload, self.clock.t, self.clock.t), job

    def _act_emote(self, args, issued):
        actor_id = str((args.get("str") or {}).get("actor_id") or "")
        job = self._next_id("e")
        terminal = self._next_terminal(self.clock.t)
        # Los actores de gesto que solapan comparten terminal (cierran ciclo a la vez): si el otro
        # ya tiene un terminal mas lejano, el nuevo lo hereda; si el nuevo exige uno mas lejano por
        # su duracion minima, el anterior se alarga hasta el mismo. Asi la agenda no desfasa el par.
        others = [rec for j, rec in self.jobs.items()
                  if j in self.emote_jobs and rec["status"] == "running" and rec["terminal"] > self.clock.t]
        if others:
            terminal = max([terminal] + [rec["terminal"] for rec in others])
            for rec in others:
                rec["terminal"] = terminal
        self.jobs[job] = {"actor": actor_id, "terminal": terminal, "status": "running"}
        self.emote_jobs.add(job)
        self.starts.append({"issued": issued, "actor": actor_id, "job": job})
        out = _outcome(self._next_id("o"), "act_emote_run",
                       {"str": {"job": job}, "num": {}, "rows": []}, issued, self.clock.t)
        return out, job

    def _act_roam(self, args):
        actor_id = str((args.get("str") or {}).get("actor_id") or "")
        job = self._next_id("b")
        self.jobs[job] = {"actor": actor_id, "terminal": float("inf"), "status": "running"}
        self.roam_jobs.add(job)
        out = _outcome(self._next_id("o"), "act_behaviour_run",
                       {"str": {"job": job}, "num": {}, "rows": []}, self.clock.t, self.clock.t)
        return out, job

    def _window_start(self):
        job = "win"
        self.window_job = job
        self.t0 = self.clock.t
        self.jobs[job] = {"actor": "", "terminal": self.t0 + r.WARMUP_MS / 1000.0 + r.DURATION_MS / 1000.0,
                          "status": "running"}
        out = _outcome(self._next_id("o"), "perf_window_start",
                       {"str": {"job": job}, "num": {}, "rows": []}, self.clock.t, self.clock.t)
        return out, job

    def _snap(self, page_n):
        out = _outcome(self._next_id("o"), "perf_snap",
                       {"str": {}, "num": {"pages_n": 1}, "rows": []}, self.clock.t, self.clock.t)
        return out, ""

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


# Politica vieja (8c82bc3): sin presupuesto por operacion y free inmediato. Se usa como control y como base de
# M-pase-07 (guarda fija por pase via _maintain_ok_main + MAINT_OP_GUARD_S).
def _legacy_maintain(self, allow_new, deadline=None, archive_deadline=None):
    now = r.time.monotonic()
    for st in self.emotes:
        pending_free = ""
        if st["job"]:
            if now >= st["next_poll"]:
                out = r._read_job(self.ctx, st["job"])
                st["next_poll"] = now + r.ACTOR_EMOTE_POLL_S
                state = r._job_state(out)
                if out.status in ("timeout", "lost"):
                    r._free_job(self.ctx, st["job"])
                    st["job"] = ""
                    st["next_start"] = now + 0.1
                elif state in r.TERMINAL_STATES:
                    cyc = r._record_emote_cycle(self.ctx, st["job"], out, st["actor_id"]) or {}
                    pending_free = st["job"]
                    st["job"] = ""
                    st["next_start"] = now + r.EMOTE_RESTART_DELAY_S
                    if cyc.get("cancel_req_tick_ms") and not cyc.get("cancel_clean_b"):
                        st["next_start"] = now + r.EMOTE_UNCLEAN_WAIT_S
        if not st["job"] and allow_new and r.time.monotonic() >= st["next_start"]:
            out = r._start_emote(self.ctx, st["actor_id"])
            job = str(out.payload.get("str", {}).get("job") or "") if out.status == "done" else ""
            if job:
                st["job"] = job
                st["next_poll"] = r.time.monotonic() + r.EMOTE_FIRST_POLL_S
            else:
                st["next_start"] = r.time.monotonic() + 0.1
        if pending_free:
            r._free_job(self.ctx, pending_free)


def _run_e2e(draw_ms, *, guard=None, maintain=None, grid_offset=None):
    clock = VClock()
    bridge = FakeBridge(clock, draw_ms)
    if grid_offset is not None:
        patches_extra = [mock.patch.object(sys.modules[__name__], "GRID_OFFSET_S", grid_offset)]
    else:
        patches_extra = []
    patches = [
        mock.patch.object(r.time, "monotonic", clock.monotonic),
        mock.patch.object(r.time, "sleep", clock.sleep),
        mock.patch.object(r.f03_common, "issue_one", bridge.issue_one),
        mock.patch.object(r.f03_common, "read_job_pages", bridge.read_job_pages),
    ]
    patches.extend(patches_extra)
    if guard is not None:
        patches.append(mock.patch.object(r, "MAINT_OP_GUARD_S", guard))
    if maintain is not None:
        patches.append(mock.patch.object(r._ActorDriver, "maintain", maintain))
    with tempfile.TemporaryDirectory() as tmp:
        ctx = FakeCtx(clock, tmp)
        for patch in patches:
            patch.start()
        try:
            result = r._run_window(ctx, {}, "inc2")
        finally:
            for patch in reversed(patches):
                patch.stop()
    return bridge, result


def _checkpoints(bridge):
    if bridge.t0 is None:
        return []
    base = [bridge.t0 + r.WARMUP_MS / 1000.0 + cp * r.SNAP_EVERY_MS / 1000.0 for cp in range(r.CP_COUNT)]
    return r._final_cp_lead(base)


def _p90_with_bounds(complete, bounds, take_max):
    """p90 de ``complete`` y de ``complete + bounds``: el peor de los dos (mayor si ``take_max``, si no menor).

    Una cota es un minimo de la latencia real, asi que contarla nunca puede mejorar el criterio (iii).
    """
    a, b = _pct(complete, 0.9), _pct(complete + bounds, 0.9)
    if a is None or b is None:
        return a if b is None else b
    return max(a, b) if take_max else min(a, b)


def _analyze(bridge):
    cps = _checkpoints(bridge)
    # Terminales de gesto cuyo actor no vuelve a arrancar antes del fin de la ventana: su latencia de
    # reinicio esta censurada por ese fin y solo se conoce la cota fin - terminal. La cota entra en el
    # p90 de su zona por el lado malo (p90_in nunca baja, p90_out nunca sube), porque la latencia real
    # es mayor o igual que la cota.
    censored = []
    fin = None if bridge.t0 is None else bridge.t0 + (r.WARMUP_MS + r.DURATION_MS) / 1000.0
    starts = [s for s in bridge.starts if fin is None or s["issued"] < fin]

    def terminal_in_window(t):
        return math.isfinite(t) and (fin is None or t < fin)

    if fin is not None:
        for job, rec in bridge.jobs.items():
            if job not in bridge.emote_jobs:
                continue
            terminal = rec["terminal"]
            if not terminal_in_window(terminal):
                continue
            if any(s["actor"] == rec["actor"] and s["issued"] > terminal for s in starts):
                continue
            ahead = [cp - terminal for cp in cps if cp >= terminal]
            if not ahead:
                zone = "out"
            elif min(ahead) < UNRECOVERABLE_S:
                zone = "unrecoverable"
            elif min(ahead) <= ZONE_OUTER_S:
                zone = "in"
            else:
                zone = "out"
            censored.append({"job": job, "actor": rec["actor"], "terminal": terminal,
                             "bound": fin - terminal, "zone": zone})
    overlaps = []
    for op in bridge.ops:
        # P2 R4: sin exclusion por in_snapshot: una op de callback que cruce el SIGUIENTE
        # checkpoint cuenta como solape (las de la pagina en curso no pueden cruzar el suyo).
        if op["kind"] != "maint":
            continue
        for cp in cps:
            if op["issued"] < cp < op["result"]:
                overlaps.append({"op": op, "cp": cp})
    snap_starts = [op["issued"] for op in bridge.ops if op["verb"] == "perf_snap" and op["page_n"] == 0]
    gaps = [b - a for a, b in zip(snap_starts, snap_starts[1:])]
    # Hueco entre emisiones de sondeo de ventana (PRF-03): job_read del job de
    # ventana hasta el primer terminal inclusive; el drain tras el terminal no
    # forma parte de la cadena del oraculo y no cuenta.
    poll_issues = []
    if bridge.window_job and bridge.window_job in bridge.jobs:
        _wterm = bridge.jobs[bridge.window_job]["terminal"]
        for op in bridge.ops:
            if op["verb"] == "job_read" and op["job"] == bridge.window_job:
                poll_issues.append(op["issued"])
                if op["result"] >= _wterm - 1e-9:
                    break
    poll_gaps = [b - a for a, b in zip(poll_issues, poll_issues[1:])]

    lat_in, lat_out, d_in = [], [], []
    for job, rec in bridge.jobs.items():
        if job not in bridge.emote_jobs:
            continue
        terminal = rec["terminal"]
        if not terminal_in_window(terminal):
            continue
        later = [s for s in starts if s["actor"] == rec["actor"] and s["issued"] > terminal]
        if not later:
            continue
        latency = min(s["issued"] for s in later) - terminal
        ahead = [cp - terminal for cp in cps if cp >= terminal]
        if not ahead:
            lat_out.append(latency)
            continue
        d = min(ahead)
        if d < UNRECOVERABLE_S:
            continue
        if d <= ZONE_OUTER_S:
            lat_in.append(latency)
            d_in.append(d)
        else:
            lat_out.append(latency)

    pair_in_zone = 0
    all_terms = [rec["terminal"] for job, rec in bridge.jobs.items()
                 if job in bridge.emote_jobs and terminal_in_window(rec["terminal"])]
    for t in all_terms:
        ahead = [cp - t for cp in cps if cp >= t]
        if not ahead or not (UNRECOVERABLE_S <= min(ahead) <= ZONE_OUTER_S):
            continue
        if sum(1 for u in all_terms if abs(u - t) <= 0.5) >= 2:
            pair_in_zone += 1

    missing = []
    for job in bridge.emote_jobs:
        if bridge.releases[job] != 1:
            missing.append((job, bridge.releases[job]))
    cotas_in = [c["bound"] for c in censored if c["zone"] == "in"]
    cotas_out = [c["bound"] for c in censored if c["zone"] == "out"]
    return {
        "cps": cps, "overlaps": overlaps, "snap_starts": snap_starts, "gaps": gaps,
        "poll_issues": poll_issues, "poll_gaps": poll_gaps,
        "max_poll_gap": max(poll_gaps) if poll_gaps else None,
        "lat_in": lat_in, "lat_out": lat_out, "d_in": d_in, "censored": censored,
        "p90_in": _p90_with_bounds(lat_in, cotas_in, True),
        "p90_out": _p90_with_bounds(lat_out, cotas_out, False),
        "pair_in_zone": pair_in_zone, "bad_releases": missing,
        "n_emote_jobs": len(bridge.emote_jobs),
    }


def _check_overlap(a):
    return (not a["overlaps"], f"solapes={len(a['overlaps'])} {a['overlaps'][:2]}")


def _check_cadence(a):
    bad = [g * 1000.0 for g in a["gaps"] if not (4000.0 <= g * 1000.0 <= 6000.0)]
    return (not bad, f"cadencias fuera de [4000,6000] ms: {bad}")


def _check_latency(a):
    if a["p90_in"] is None or a["p90_out"] is None:
        return (False, f"faltan muestras in/out: n_in={len(a['lat_in'])} n_out={len(a['lat_out'])}")
    ok = a["p90_in"] <= a["p90_out"] + POOL_LATENCY_CAP_S
    return (ok, f"p90_in={a['p90_in']*1000:.0f} ms p90_out={a['p90_out']*1000:.0f} ms "
                f"margen={POOL_LATENCY_CAP_S*1000:.0f} ms (n_in={len(a['lat_in'])} n_out={len(a['lat_out'])})")


def _check_release(a):
    return (not a["bad_releases"], f"jobs con free != 1: {a['bad_releases'][:5]}")


class GuardConstantsTests(unittest.TestCase):
    def test_op_guard_value_and_alias(self):
        self.assertAlmostEqual(r.MAINT_OP_GUARD_S, 0.6)
        self.assertAlmostEqual(r.SNAP_PRE_GUARD_S, r.MAINT_OP_GUARD_S)
        self.assertGreaterEqual(r.MAINT_OP_GUARD_S, 0.507 + 0.030)

    def test_main_loop_checks_per_op_guard_not_pass_guard(self):
        src = inspect.getsource(r)
        self.assertIn("(cp_times[cp_idx] - time.monotonic()) < MAINT_OP_GUARD_S", src)
        self.assertNotIn("SNAP_PRE_GUARD_S = 1.3", src)
        self.assertIn("deadline=_maintenance_deadline()", src)
        self.assertIn("if not self._fits(deadline):", inspect.getsource(r._ActorDriver.maintain))
        # Ronda 3: la guarda por op iba SOLO contra el siguiente checkpoint; el sondeo de ventana se
        # protegia al inicio del pase con WINDOW_POLL_GUARD_S (sin cambio de valor).
        # Ronda 8: la guarda por op tambien respeta el LIMITE PRF-03 del sondeo
        # (last_poll_issue + WINDOW_POLL_MAX_GAP_S - tick), no su programacion.
        deadline_src = inspect.getsource(r._run_window)
        maint_deadline = deadline_src.split("def _maintenance_deadline")[1].split("def _allow_new")[0]
        self.assertIn("last_poll_issue", maint_deadline)
        self.assertIn("WINDOW_POLL_MAX_GAP_S", maint_deadline)
        self.assertIn("min(cp, poll_deadline)", maint_deadline)
        # La rama SNAP_MIN_GAP_S no queda muerta: el deadline salta checkpoints ya vencidos.
        self.assertIn("if cp > now:", maint_deadline)
        self.assertIn("WINDOW_POLL_GUARD_S", deadline_src)
        self.assertAlmostEqual(r.WINDOW_POLL_GUARD_S, 0.70)
        self.assertAlmostEqual(r.WINDOW_POLL_MAX_GAP_S, PRF03_POLL_MAX_GAP_S)
        # Ronda 9 (Neon7 §2): el deadline reserva las paginas de snapshot
        # inevitables antes del siguiente sondeo. SNAP_PAGE_RESERVE_S es el
        # maximo medido de op de ventana en Willy (507 ms, NOTES §1), no un
        # valor elegido para pasar.
        self.assertAlmostEqual(r.SNAP_PAGE_RESERVE_S, 0.507)
        self.assertIn("snap_pages_reserved * SNAP_PAGE_RESERVE_S", maint_deadline)
        self.assertIn("_maintenance_deadline(snap_pages_remaining)", deadline_src)
        self.assertIn("1 if snap_pages_remaining > 0 else 0", deadline_src)
        self.assertIn("poll_cb(pages_n - 1)", inspect.getsource(r._snap_all))
        # Ronda 11 (Neon9 §3): sin sondeo de emergencia entre paginas;
        # pre-sondeo antes del _snap_all final a caber entero antes de
        # window_end_min, derivado de la emision de perf_window_start
        # (warmup_ms + duration_ms). Ronda 12 (Sol r7): el pre-sondeo se
        # emite SIEMPRE que quepa; la clausula de frescura de ronda 11
        # (not _maintain_ok() or now - last_poll_issue >=
        # SNAP_PAGE_RESERVE_S) lo omitia con 490 ms de edad y el hueco
        # salia 2551 ms > 2500 ms. Sin tocar cotas ni constantes
        # (MAINT_OP_GUARD_S/WINDOW_POLL_*/SNAP_PAGE_RESERVE_S/
        # FINAL_CP_LEAD_S ya asertadas arriba).
        run_src = inspect.getsource(r._run_window)
        self.assertNotIn("_emergency_window_poll", run_src)
        self.assertIn("t_window_start_issue = time.monotonic()", run_src)
        self.assertIn(
            "window_end_min = t_window_start_issue + (float(warmup_ms) + float(duration_ms)) / 1000.0",
            run_src)
        self.assertLess(run_src.index("t_window_start_issue = time.monotonic()"),
                        run_src.index('"perf_window_start"'))
        final_branch = run_src.split("if cp_idx == len(cp_times) - 1:")[1].split("_snap_all(ctx, step_id, poll_cb=_snap_cb)")[0]
        self.assertNotIn("now - last_poll_issue >= SNAP_PAGE_RESERVE_S", final_branch)
        # Ronda 13 (Neon10 camino A): el pre-sondeo se omite solo si ya
        # hay un sondeo emitido en o despues de cp-LOOP_TICK_S (ese ya
        # es el pre-sondeo); fuera de ese caso, ronda 12.
        self.assertIn("last_poll_issue < cp_times[cp_idx] - LOOP_TICK_S", final_branch)
        self.assertIn("now + MAINT_OP_GUARD_S < window_end_min", final_branch)
        self.assertIn("_poll_if_due(force=True)", final_branch)
        self.assertIn("if fatal:", final_branch)
        self.assertIn("now = time.monotonic()", final_branch)
        self.assertLess(final_branch.index("_poll_if_due(force=True)"),
                        final_branch.index("last_snap_start = now"))
        # P2 de Sol r6 (Neon9 §4), solo dos lineas: corte tras _snap_all
        # y en _maintain_only, sin cortar _snap_all a mitad de paginas.
        after_snap = run_src.split("_snap_all(ctx, step_id, poll_cb=_snap_cb)")[1].split("continue")[0]
        self.assertIn("if fatal:", after_snap)
        self.assertIn("break", after_snap)
        maint_only = run_src.split("def _maintain_only")[1].split("def _poll_and_maintain")[0]
        self.assertIn("if fatal:", maint_only)
        self.assertIn("return", maint_only)
        self.assertIn("_maintenance_deadline(snap_pages_remaining)", maint_only)


class DeferredFreeUnitTests(unittest.TestCase):
    def _driver(self):
        drv = r._ActorDriver(mock.MagicMock(), "inc2", 4)
        drv.emotes = [{"actor_id": "a1", "job": "j1", "next_poll": 0.0, "next_start": 0.0}]
        return drv

    def test_free_waits_in_queue_when_budget_is_short(self):
        drv = self._driver()
        clock = [100.0]
        done = types.SimpleNamespace(status="done", reason="", op_id="o",
                                     payload={"str": {"state": "done"}, "num": {"pages_n": 1}})

        def read_job(*a, **k):
            clock[0] += 0.2
            return done

        calls = []
        with mock.patch.object(r, "_read_job", side_effect=read_job), \
                mock.patch.object(r, "_record_emote_cycle", return_value={"cancel_req_tick_ms": 1.0, "cancel_clean_b": 1}), \
                mock.patch.object(r, "_free_job", side_effect=lambda *a, **k: calls.append("free")), \
                mock.patch.object(r, "_start_emote", side_effect=lambda *a, **k: calls.append("start") or done), \
                mock.patch.object(r.time, "monotonic", side_effect=lambda: clock[0]):
            drv.maintain(allow_new=True, deadline=100.62)
        self.assertEqual(calls, [])
        # Terminal limpio con siguiente: el free queda retenido por actor (regla #12), no en la cola
        # emitible por cualquier pase; el start tampoco cupo en el presupuesto.
        self.assertEqual(drv._frees, [])
        self.assertEqual(drv.emotes[0].get("pending_free"), "j1")
        self.assertEqual(drv.emotes[0]["job"], "")

    def test_deferred_free_is_emitted_once_in_a_later_pass(self):
        drv = self._driver()
        drv.emotes = []
        drv._frees = ["j1"]
        freed = []
        with mock.patch.object(r, "_free_job", side_effect=lambda ctx, job: freed.append(job)):
            drv.maintain(allow_new=False, deadline=None)
            drv.maintain(allow_new=False, deadline=None)
        self.assertEqual(freed, ["j1"])
        self.assertEqual(drv._frees, [])

    def test_pending_free_of_one_actor_is_not_flushed_by_another_actor(self):
        drv = self._driver()
        drv.emotes = [
            {"actor_id": "a1", "job": "", "next_poll": 0.0, "next_start": 1e18,
             "pending_free": "j_old", "pending_out": None},
            {"actor_id": "a3", "job": "", "next_poll": 0.0, "next_start": 0.0,
             "pending_free": "", "pending_out": None},
        ]
        freed = []
        nojob = types.SimpleNamespace(status="done", reason="", op_id="o",
                                      payload={"str": {}, "num": {}})
        with mock.patch.object(r, "_free_job", side_effect=lambda ctx, job: freed.append(job)), \
                mock.patch.object(r, "_start_emote", return_value=nojob):
            drv.maintain(allow_new=True, deadline=None)
        self.assertEqual(freed, [])
        self.assertEqual(drv.emotes[0]["pending_free"], "j_old")

    def test_pending_out_resumes_in_record_without_rereading_p0(self):
        drv = self._driver()
        done = types.SimpleNamespace(status="done", reason="", op_id="o",
                                     payload={"str": {"state": "done"}, "num": {"pages_n": 2}})
        started = types.SimpleNamespace(status="done", reason="", op_id="o",
                                        payload={"str": {"job": "j2"}, "num": {}})
        drv.emotes = [{"actor_id": "a1", "job": "j1", "next_poll": 1e18, "next_start": 0.0,
                       "pending_free": "", "pending_out": done}]
        reads, records, order = [], [], []
        with mock.patch.object(r, "_read_job", side_effect=lambda *a, **k: reads.append(1) or done), \
                mock.patch.object(r, "_record_emote_cycle",
                                  side_effect=lambda *a, **k: records.append(1) or
                                  {"cancel_req_tick_ms": 1.0, "cancel_clean_b": 1}), \
                mock.patch.object(r, "_start_emote",
                                  side_effect=lambda *a, **k: order.append("start") or started), \
                mock.patch.object(r, "_free_job", side_effect=lambda *a, **k: order.append("free")), \
                mock.patch.object(r, "EMOTE_RESTART_DELAY_S", 0.0):
            drv.maintain(allow_new=True, deadline=None)
        self.assertEqual(reads, [])
        self.assertEqual(records, [1])
        self.assertEqual(order, ["start", "free"])
        self.assertEqual(drv.emotes[0]["job"], "j2")
        self.assertIsNone(drv.emotes[0]["pending_out"])

    def test_pending_seen_restart_counts_from_detection_not_resume(self):
        # Neon §2.A.1: al reanudar pending_out, el reinicio limpio cuenta desde pending_seen;
        # con el codigo R3 (now de reanudacion + 0,2) el start no saldria en este pase.
        drv = self._driver()
        done = types.SimpleNamespace(status="done", reason="", op_id="o",
                                     payload={"str": {"state": "done"}, "num": {"pages_n": 2}})
        started = types.SimpleNamespace(status="done", reason="", op_id="o",
                                        payload={"str": {"job": "j2"}, "num": {}})
        drv.emotes = [{"actor_id": "a1", "job": "j1", "next_poll": 1e18, "next_start": 0.0,
                       "pending_free": "", "pending_out": done, "pending_seen": 99.0}]
        clock = [100.0]
        with mock.patch.object(r, "_record_emote_cycle",
                                  return_value={"cancel_req_tick_ms": 1.0, "cancel_clean_b": 1}), \
                mock.patch.object(r, "_start_emote", return_value=started), \
                mock.patch.object(r, "_free_job", side_effect=lambda *a, **k: None), \
                mock.patch.object(r.time, "monotonic", side_effect=lambda: clock[0]):
            drv.maintain(allow_new=True, deadline=None)
        self.assertEqual(drv.emotes[0]["job"], "j2")
        self.assertAlmostEqual(drv.emotes[0]["next_start"], 99.0 + r.EMOTE_RESTART_DELAY_S)
        self.assertEqual(drv.emotes[0].get("pending_seen"), 0.0)
        self.assertIsNone(drv.emotes[0]["pending_out"])

    def test_pending_out_served_before_new_terminal(self):
        # R6: tras el checkpoint, un actor con pending_out ya detectado (a3) no debe
        # esperar un ciclo entero de otro actor (a1) cuyo terminal se detecta despues.
        # La lista pone a a1 primero, como hacia la rotacion _rr en la traza R5.
        drv = self._driver()
        done = types.SimpleNamespace(status="done", reason="", op_id="o",
                                     payload={"str": {"state": "done"}, "num": {"pages_n": 1}})
        started = types.SimpleNamespace(status="done", reason="", op_id="o",
                                        payload={"str": {"job": "j_new"}, "num": {}})
        drv.emotes = [
            {"actor_id": "a1", "job": "j_a1", "next_poll": 0.0, "next_start": 0.0,
             "pending_free": "", "pending_out": None, "pending_seen": 0.0},
            {"actor_id": "a3", "job": "j_a3", "next_poll": 1e18, "next_start": 0.0,
             "pending_free": "", "pending_out": done, "pending_seen": 99.0},
        ]
        events = []
        clock = [100.0]
        with mock.patch.object(r, "_read_job", side_effect=lambda *a, **k: done), \
                mock.patch.object(r, "_record_emote_cycle",
                                  side_effect=lambda ctx, old, out, actor: events.append(
                                      ("record", actor)) or
                                  {"cancel_req_tick_ms": 1.0, "cancel_clean_b": 1}), \
                mock.patch.object(r, "_start_emote",
                                  side_effect=lambda ctx, actor: events.append(
                                      ("start", actor)) or started), \
                mock.patch.object(r, "_free_job", side_effect=lambda *a, **k: None), \
                mock.patch.object(r, "EMOTE_RESTART_DELAY_S", 0.0), \
                mock.patch.object(r.time, "monotonic", side_effect=lambda: clock[0]):
            drv.maintain(allow_new=True, deadline=None)
        self.assertTrue(events, "el pase debe registrar al menos un ciclo")
        self.assertEqual(events[0], ("record", "a3"),
                         f"el primero tras el checkpoint debe ser el pending_out (a3): {events}")
        self.assertEqual(events[1], ("start", "a3"),
                         f"a3 debe arrancar antes de que a1 reciba record/start: {events}")

    def test_record_done_start_pending_served_before_new_terminal(self):
        # R7 (Neon6 §2, segundo corte): A ya hizo read+record y quedo con
        # job=="" y next_start vencido, cortado por la guarda antes de su
        # act_emote_run; B tiene un terminal nuevo. Tras el checkpoint el
        # primer act_emote_run debe ser el de A, antes de cualquier read de B.
        # La rotacion _rr pone a B primero en el segundo pase (como en R6).
        drv = self._driver()
        done = types.SimpleNamespace(status="done", reason="", op_id="o",
                                     payload={"str": {"state": "done"}, "num": {"pages_n": 1}})
        started = types.SimpleNamespace(status="done", reason="", op_id="o",
                                        payload={"str": {"job": "j_new"}, "num": {}})
        drv.emotes = [
            {"actor_id": "a1", "job": "j_a1", "next_poll": 0.0, "next_start": 0.0,
             "pending_free": "", "pending_out": None, "pending_seen": 0.0},
            {"actor_id": "a3", "job": "j_a3", "next_poll": 0.0, "next_start": 0.0,
             "pending_free": "", "pending_out": None, "pending_seen": 0.0},
        ]
        actor_of_job = {"j_a1": "a1", "j_a3": "a3"}
        events = []
        clock = [100.0]

        def read_job(ctx, job):
            clock[0] += 0.2
            events.append(("read", actor_of_job[job]))
            return done

        with mock.patch.object(r, "_read_job", side_effect=read_job), \
                mock.patch.object(r, "_record_emote_cycle",
                                  side_effect=lambda ctx, old, out, actor: events.append(
                                      ("record", actor)) or
                                  {"cancel_req_tick_ms": 1.0, "cancel_clean_b": 1}), \
                mock.patch.object(r, "_start_emote",
                                  side_effect=lambda ctx, actor: events.append(
                                      ("start", actor)) or started), \
                mock.patch.object(r, "_free_job", side_effect=lambda *a, **k: None), \
                mock.patch.object(r, "EMOTE_RESTART_DELAY_S", 0.0), \
                mock.patch.object(r.time, "monotonic", side_effect=lambda: clock[0]):
            # Pase 1 (pre-checkpoint): record de a1 cabe, su start no (deadline).
            drv.maintain(allow_new=True, deadline=100.62)
            self.assertEqual(drv.emotes[0]["job"], "")
            self.assertIsNone(drv.emotes[0].get("pending_out"))
            events.clear()
            # Pase 2 (tras el checkpoint): sin guarda.
            drv.maintain(allow_new=True, deadline=None)
        starts = [e for e in events if e[0] == "start"]
        self.assertTrue(starts, f"el segundo pase debe arrancar a alguien: {events}")
        self.assertEqual(starts[0], ("start", "a1"),
                         f"el primer act_emote_run tras el checkpoint debe ser el del "
                         f"start pendiente (a1), antes de cualquier read de a3: {events}")
        first_start = events.index(("start", "a1"))
        self.assertFalse(any(e[0] == "read" and e[1] == "a3" for e in events[:first_start]),
                         f"ningun read de a3 debe preceder al start pendiente de a1: {events}")

    def test_finish_drains_the_queue_exactly_once(self):
        drv = self._driver()
        drv.emotes = []
        drv._frees = ["j1", "j2"]
        freed = []
        with mock.patch.object(r, "_free_job", side_effect=lambda ctx, job: freed.append(job)):
            drv.finish()
        self.assertEqual(freed, ["j1", "j2"])


class _RaisingBridge(FakeBridge):
    """Puente falso que lanza una excepcion en la N-esima lectura de sondeo del job de ventana (dentro del bucle
    principal de ``_run_window``), para ejercitar la ruta excepcional sin matar el resto del puente."""

    def __init__(self, clock, draw_ms, raise_on_poll):
        super().__init__(clock, draw_ms)
        self.raise_on_poll = int(raise_on_poll)
        self.window_polls = 0

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        if verb == "job_read" and job == self.window_job:
            self.window_polls += 1
            if self.window_polls == self.raise_on_poll:
                raise RuntimeError("bridge boom")
        return super().issue_one(ctx, peer, verb, payload, **kwargs)


class ExceptionSafetyTests(unittest.TestCase):
    """Regresion (Neon item 6): si una op del bucle principal lanza, ``_run_window`` debe liberar igualmente
    todos los jobs de gesto y de ROAM (``driver.finish`` en ``finally``). Antes, la excepcion saltaba el
    ``driver.finish()`` de despues del bucle y dejaba jobs vivos sin ``job_free``."""

    def _run(self):
        clock = VClock()
        bridge = _RaisingBridge(clock, lambda: CONST_200_MS, raise_on_poll=3)
        with tempfile.TemporaryDirectory() as tmp:
            ctx = FakeCtx(clock, tmp)
            with mock.patch.object(r.time, "monotonic", clock.monotonic), \
                    mock.patch.object(r.time, "sleep", clock.sleep), \
                    mock.patch.object(r.f03_common, "issue_one", bridge.issue_one), \
                    mock.patch.object(r.f03_common, "read_job_pages", bridge.read_job_pages):
                with self.assertRaises(RuntimeError):
                    r._run_window(ctx, {}, "inc2")
        return bridge

    def test_window_exception_still_frees_every_job_once(self):
        bridge = self._run()
        self.assertTrue(bridge.emote_jobs, "el escenario debe haber creado jobs de gesto")
        self.assertTrue(bridge.roam_jobs, "el escenario debe haber creado jobs ROAM")
        leaked = {j: bridge.releases[j] for j in (bridge.emote_jobs | bridge.roam_jobs)
                  if bridge.releases[j] != 1}
        self.assertEqual(leaked, {}, f"jobs sin liberar o liberados != 1 vez: {leaked}")


class _WindowStartRaisingBridge(FakeBridge):
    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        if verb == "perf_window_start":
            raise RuntimeError("window start boom")
        return super().issue_one(ctx, peer, verb, payload, **kwargs)


class _SecondEmoteRaisingBridge(FakeBridge):
    def __init__(self, clock, draw_ms):
        super().__init__(clock, draw_ms)
        self.emote_starts = 0

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        if verb == "act_emote_run":
            self.emote_starts += 1
            if self.emote_starts == 2:
                raise RuntimeError("second emote boom")
        return super().issue_one(ctx, peer, verb, payload, **kwargs)


class PreTryLeakTests(unittest.TestCase):
    """P1 R4: driver.start() y perf_window_start deben quedar cubiertos por finish()."""

    def _run_raising(self, bridge, clock):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = FakeCtx(clock, tmp)
            with mock.patch.object(r.time, "monotonic", clock.monotonic), \
                    mock.patch.object(r.time, "sleep", clock.sleep), \
                    mock.patch.object(r.f03_common, "issue_one", bridge.issue_one), \
                    mock.patch.object(r.f03_common, "read_job_pages", bridge.read_job_pages):
                with self.assertRaises(RuntimeError):
                    r._run_window(ctx, {}, "inc2")
        return bridge

    def _assert_each_job_freed_once(self, bridge):
        jobs = bridge.emote_jobs | bridge.roam_jobs
        self.assertTrue(jobs, "el escenario debe haber creado jobs")
        leaked = {j: bridge.releases[j] for j in jobs if bridge.releases[j] != 1}
        self.assertEqual(leaked, {}, f"cada job creado debe recibir exactamente 1 job_free: {leaked}")

    def test_exception_only_in_perf_window_start_frees_every_job_once(self):
        clock = VClock()
        bridge = self._run_raising(_WindowStartRaisingBridge(clock, lambda: CONST_200_MS), clock)
        self.assertEqual(len(bridge.roam_jobs), 2)
        self.assertEqual(len(bridge.emote_jobs), 2)
        self._assert_each_job_freed_once(bridge)

    def test_exception_in_second_start_emote_frees_created_jobs_once(self):
        clock = VClock()
        bridge = self._run_raising(_SecondEmoteRaisingBridge(clock, lambda: CONST_200_MS), clock)
        self.assertTrue(bridge.roam_jobs)
        self.assertTrue(bridge.emote_jobs)
        self._assert_each_job_freed_once(bridge)


class FinishRobustTests(unittest.TestCase):
    """P1 R4: un fallo en una op de cierre no deja sin liberar los demas ni pierde ids."""

    def _driver(self):
        drv = r._ActorDriver(mock.MagicMock(), "inc2", 4)
        drv.roams = [{"actor_id": "a0", "job": "b1"}, {"actor_id": "a2", "job": "b2"}]
        drv.emotes = [
            {"actor_id": "a1", "job": "e1", "next_poll": 0.0, "next_start": 0.0,
             "pending_free": "", "pending_out": None},
            {"actor_id": "a3", "job": "e2", "next_poll": 0.0, "next_start": 0.0,
             "pending_free": "", "pending_out": None},
        ]
        return drv

    def test_first_roam_read_failure_still_frees_all_and_reraises(self):
        drv = self._driver()
        done = types.SimpleNamespace(status="done", reason="", op_id="o",
                                     payload={"str": {"state": "done"}, "num": {"pages_n": 1}})
        reads = {"n": 0}

        def read_job(ctx, job):
            reads["n"] += 1
            if reads["n"] == 1:
                raise RuntimeError("first roam read boom")
            return done

        freed = []
        with mock.patch.object(r, "_read_job", side_effect=read_job), \
                mock.patch.object(r, "_stop_job", return_value=done), \
                mock.patch.object(r, "_record_emote_cycle",
                                  return_value={"cancel_req_tick_ms": 1.0, "cancel_clean_b": 1}), \
                mock.patch.object(r, "_free_job", side_effect=lambda ctx, job: freed.append(job)):
            with self.assertRaises(RuntimeError):
                drv.finish()
        self.assertEqual(freed, ["b1", "b2", "e1", "e2"])
        # Segunda llamada: ningun doble free (ids limpiados antes de liberar).
        with mock.patch.object(r, "_read_job", return_value=done), \
                mock.patch.object(r, "_stop_job", return_value=done), \
                mock.patch.object(r, "_record_emote_cycle", return_value={}), \
                mock.patch.object(r, "_free_job", side_effect=lambda ctx, job: freed.append(job)):
            drv.finish()
        self.assertEqual(freed, ["b1", "b2", "e1", "e2"])

    def test_free_failure_does_not_lose_queued_id_nor_double_free(self):
        drv = self._driver()
        drv.roams = []
        drv.emotes = []
        drv._frees = ["q1", "q2"]
        attempts = []

        def free_job(ctx, job):
            attempts.append(job)
            if job == "q1":
                raise RuntimeError("free q1 boom")

        with mock.patch.object(r, "_free_job", side_effect=free_job):
            with self.assertRaises(RuntimeError):
                drv.finish()
        self.assertEqual(attempts, ["q1", "q2"])
        with mock.patch.object(r, "_free_job", side_effect=free_job):
            drv.finish()
        self.assertEqual(attempts, ["q1", "q2"])


class _PollGapBridge(FakeBridge):
    """Escenario Sol R8 (P1): checkpoint no final de 5 paginas de 200 ms; tras p0
    quedan 500 ms a next_poll y ambos gestos listos (terminal limpio, 2 paginas);
    el poll_cb fuerza un job_read de ventana de 507 ms y despues corren ops de
    mantenimiento de 263 ms antes de leer p1. El sondeo previo al checkpoint se
    alinea (duracion ajustada) para dejar esos 500 ms tras p0."""

    SNAP_MS = 200.0
    POLL_MS = 507.0
    MAINT_MS = 263.0
    TARGET_CP_IDX = 1  # segundo checkpoint: no final

    def __init__(self, clock):
        super().__init__(clock, lambda: 200.0)
        self._lat_ms = 200.0
        self.cps = []
        self._pending_emotes = []

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        issued = self.clock.t
        if verb == "perf_snap":
            self._lat_ms = self.SNAP_MS
        elif verb == "job_read" and self.window_job and job == self.window_job:
            self._lat_ms = self.POLL_MS
            if self.cps:
                target = self.cps[self.TARGET_CP_IDX]
                # next_poll = issue + lat + 1,0; se busca next_poll = p0_end + 0,5
                # con p0_end ~= target + 0,2 (snap arranca en el checkpoint).
                align = target - issued - 0.3
                if 0.1 <= align <= 0.8:
                    self._lat_ms = align * 1000.0
        elif verb in ("act_emote_run", "job_free") or verb == "job_read":
            self._lat_ms = self.MAINT_MS
        else:
            self._lat_ms = 200.0
        self.draw_ms = lambda: self._lat_ms
        return super().issue_one(ctx, peer, verb, payload, **kwargs)

    def _snap(self, page_n):
        out, job = super()._snap(page_n)
        out.payload["num"]["pages_n"] = 5
        return out, job

    def _act_emote(self, args, issued):
        out, job = super()._act_emote(args, issued)
        if self.t0 is None:
            self.jobs[job]["terminal"] = float("inf")
            self._pending_emotes.append(job)
        else:
            self.jobs[job]["terminal"] = self.clock.t + 10000.0
        return out, job

    def _window_start(self):
        out, job = super()._window_start()
        cps = [self.t0 + r.WARMUP_MS / 1000.0 + cp * r.SNAP_EVERY_MS / 1000.0
               for cp in range(r.CP_COUNT)]
        self.cps = r._final_cp_lead(cps)
        target = self.cps[self.TARGET_CP_IDX]
        for j in self._pending_emotes:
            self.jobs[j]["terminal"] = target
        return out, job


class _ArmedPollGapBridge(_PollGapBridge):
    """Gestos que solo vencen en la pagina 0 del checkpoint objetivo: el
    terminal se arma ahi (no en _window_start), para que ningun poll_cb
    anterior lo consuma antes del escenario."""

    def __init__(self, clock):
        super().__init__(clock)
        self._armed = False

    def _window_start(self):
        out, job = super()._window_start()
        for j in self._pending_emotes:
            self.jobs[j]["terminal"] = float("inf")
        return out, job

    def _arm_at_target_p0(self, page_n):
        if (page_n == 0 and not self._armed and self.cps
                and self.clock.t >= self.cps[self.TARGET_CP_IDX] - 1e-9):
            self._armed = True
            for j in list(self.emote_jobs):
                if j in self.jobs:
                    self.jobs[j]["terminal"] = self.clock.t


class _SlowSnapPollGapBridge(_ArmedPollGapBridge):
    """Neon7 §2.1 (hueco a): como _PollGapBridge, pero las paginas del
    snapshot objetivo tardan 507 ms (maximo de op de ventana medido en
    Willy), no 200 ms. Las paginas anteriores siguen a 200 ms para que el
    snapshot objetivo arranque pegado a su checkpoint."""

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        if verb == "perf_snap" and self.cps:
            target = self.cps[self.TARGET_CP_IDX]
            self.SNAP_MS = 507.0 if self.clock.t >= target - 1e-6 else 200.0
        return super().issue_one(ctx, peer, verb, payload, **kwargs)

    def _snap(self, page_n):
        out, job = super()._snap(page_n)
        self._arm_at_target_p0(page_n)
        return out, job


class _FinalCpPollGapBridge(_PollGapBridge):
    """Neon7 §2.3 (hueco b): checkpoint FINAL con 5 paginas de 200 ms (los
    demas checkpoints llevan 1 pagina, como el barrido, para que el final
    arranque pegado a su checkpoint). _maintain_only no sondea entre
    paginas. El ultimo sondeo de ventana del bucle principal antes del
    checkpoint se alinea para emitir en target-0,834 s y terminar en
    target+0,107 s, de modo que tras p0 _maintain_ok() da True y corre
    mantenimiento antes de p1. Los gestos vencen en p0 del final."""

    TARGET_CP_IDX = r.CP_COUNT - 1

    def __init__(self, clock):
        super().__init__(clock)
        self._armed = False
        self._forced_lat_s = None

    def _latency(self):
        if self._forced_lat_s is not None:
            lat = self._forced_lat_s
            self._forced_lat_s = None
            return lat
        return FakeBridge._latency(self)

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        if (verb == "job_read" and self.window_job and job == self.window_job
                and self.cps and not _in_snapshot_cb()):
            target = self.cps[self.TARGET_CP_IDX]
            if target - 1.2 <= self.clock.t <= target - 0.1:
                self._forced_lat_s = target + 0.107 - self.clock.t
        return super().issue_one(ctx, peer, verb, payload, **kwargs)

    def _window_start(self):
        out, job = super()._window_start()
        for j in self._pending_emotes:
            self.jobs[j]["terminal"] = float("inf")
        return out, job

    def _snap(self, page_n):
        out, job = FakeBridge._snap(self, page_n)
        is_final_p0 = (page_n == 0 and self.cps
                       and self.clock.t >= self.cps[self.TARGET_CP_IDX] - 1e-9)
        if is_final_p0:
            out.payload["num"]["pages_n"] = 5
            if not self._armed:
                self._armed = True
                for j in list(self.emote_jobs):
                    if j in self.jobs:
                        self.jobs[j]["terminal"] = self.clock.t
        else:
            out.payload["num"]["pages_n"] = 1
        return out, job


class _FinalCpSlowPollGapBridge(_FinalCpPollGapBridge):
    """R10 (Sol r5 P1): checkpoint FINAL con 5 paginas de 507 ms (maximo
    medido en Willy), no 200 ms. Los demas checkpoints llevan 1 pagina de
    200 ms, como _FinalCpPollGapBridge, para que el final arranque pegado
    a su checkpoint. La ventana sigue running en el sondeo previo al final
    (su terminal es t0+warmup+duration, posterior a ese sondeo) y el
    sondeo posterior al snapshot la ve done."""

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        if verb == "perf_snap" and self.cps:
            target = self.cps[self.TARGET_CP_IDX]
            self.SNAP_MS = 507.0 if self.clock.t >= target - 1e-6 else 200.0
        return super().issue_one(ctx, peer, verb, payload, **kwargs)


class _SolR6FinalCpBridge(_FinalCpPollGapBridge):
    """R11 (Sol r6 P1): checkpoint FINAL con paginas [507, 507, 200, 200,
    200] ms y sondeo previo de 507 ms emitido en t0+88,001 con cp12 a
    t0+88,801. El sondeo anterior al previo se fuerza a terminar en
    target-1,805 para que el previo emita en target-0,800 (88,001) y
    termine en target-0,293 (88,508): next_poll - cp = 0,707 > 0,70, asi
    que _maintain_ok() da True en el cp y la politica de ronda 10 omite el
    pre-sondeo; la ventana vence en t_end (t0+90) entre p2 y p3."""

    PAGE_MS_FINAL = (507.0, 507.0, 200.0, 200.0, 200.0)

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        page_n = int((args.get("num") or {}).get("page_n", 0) or 0)
        if verb == "perf_snap" and self.cps:
            target = self.cps[self.TARGET_CP_IDX]
            self.SNAP_MS = (self.PAGE_MS_FINAL[page_n]
                            if self.clock.t >= target - 1e-6 else 200.0)
        if (verb == "job_read" and self.window_job and job == self.window_job
                and self.cps and not _in_snapshot_cb()):
            target = self.cps[self.TARGET_CP_IDX]
            if target - 2.5 <= self.clock.t <= target - 1.5:
                self._forced_lat_s = (target - 1.805) - self.clock.t
                return _PollGapBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
            if target - 1.2 <= self.clock.t <= target - 0.1:
                self._forced_lat_s = (target - 0.293) - self.clock.t
                return _PollGapBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
        return super().issue_one(ctx, peer, verb, payload, **kwargs)


class _SolR7FinalCpBridge(_FinalCpPollGapBridge):
    """R12 (Sol r7 P1): checkpoint FINAL con paginas [507, 507, 507, 270,
    270] ms (suma 2061 ms) y ultimo sondeo ordinario emitido en
    t0+88,315 con 400 ms (running, termina en t0+88,715), cp12 a
    t0+88,800: el sondeo tiene 490 ms (< SNAP_PAGE_RESERVE_S = 507 ms)
    y quedan 910 ms a next_poll (> WINDOW_POLL_GUARD_S), asi que la
    clausula de frescura de ronda 11 omite el pre-sondeo. La ventana
    vence en t_end (t0+90) entre p2 y p3. El sondeo anterior al ultimo
    se fuerza a terminar en target-1,485 para que next_poll caiga en
    target-0,485 (t0+88,315); los sondeos en [target-0,65, target+0,15]
    (el ultimo ordinario y, con el fix, el pre-sondeo) duran 400 ms."""

    PAGE_MS_FINAL = (507.0, 507.0, 507.0, 270.0, 270.0)

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        page_n = int((args.get("num") or {}).get("page_n", 0) or 0)
        if verb == "perf_snap" and self.cps:
            target = self.cps[self.TARGET_CP_IDX]
            self.SNAP_MS = (self.PAGE_MS_FINAL[page_n]
                            if self.clock.t >= target - 1e-6 else 200.0)
        if (verb == "job_read" and self.window_job and job == self.window_job
                and self.cps and not _in_snapshot_cb()):
            target = self.cps[self.TARGET_CP_IDX]
            if target - 2.5 <= self.clock.t <= target - 1.6:
                self._forced_lat_s = (target - 1.485) - self.clock.t
                return _PollGapBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
            if target - 0.65 <= self.clock.t <= target + 0.15:
                self._forced_lat_s = 0.400
                return _PollGapBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
        return super().issue_one(ctx, peer, verb, payload, **kwargs)


class _Neon10DoublePollFinalCpBridge(_FinalCpPollGapBridge):
    """R13 (Neon10 camino A): sondeo ordinario emitido 1 ms antes de
    cp_times[-1] con 400 ms, L_start 196 ms (window_end_min =
    t0+89,804), pre-sondeo de 507 ms si dispara, p0 de cp11 rapido
    (200 ms) y p0 de cp12 lento (507 ms). El sondeo anterior al
    ordinario se fuerza a terminar en target-1,007 para que
    next_poll caiga en target-0,007 y el tick de bucle emita el
    ordinario en target-0,001."""

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        page_n = int((args.get("num") or {}).get("page_n", 0) or 0)
        if verb == "perf_window_start":
            self.draw_ms = lambda: 196.0
            return FakeBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
        if verb == "perf_snap" and self.cps:
            target = self.cps[self.TARGET_CP_IDX]
            self.SNAP_MS = (507.0 if page_n == 0 and self.clock.t >= target - 1e-6
                            else 200.0)
        if (verb == "job_read" and self.window_job and job == self.window_job
                and self.cps and not _in_snapshot_cb()):
            target = self.cps[self.TARGET_CP_IDX]
            if target - 2.5 <= self.clock.t <= target - 1.5:
                self._forced_lat_s = (target - 1.007) - self.clock.t
                return _PollGapBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
            if target - 0.10 <= self.clock.t <= target + 0.15:
                self._forced_lat_s = 0.400
                return _PollGapBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
        return super().issue_one(ctx, peer, verb, payload, **kwargs)


class _SolR8FinalCpBridge(_SolR7FinalCpBridge):
    """R13 (Sol r8): como Sol r7 (ordinario 400 ms, paginas
    [507, 507, 507, 270, 270]) pero el pre-sondeo, emitido ya en o
    tras el cp final, dura 507 ms: hueco = 507 + 2061 = 2568 ms."""

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        if (verb == "job_read" and self.window_job and job == self.window_job
                and self.cps and not _in_snapshot_cb()):
            target = self.cps[self.TARGET_CP_IDX]
            if self.clock.t >= target - 1e-9:
                self._forced_lat_s = 0.507
                return _PollGapBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
        return super().issue_one(ctx, peer, verb, payload, **kwargs)


class _Neon10OverflowFinalCpBridge(_FinalCpPollGapBridge):
    """R13 (Neon10 camino B): cp11 con 4 paginas de 507 ms y
    poll_cb tras cada una (sondeo 507 ms + mantenimiento): su cadena
    (83914 -> 89811 ms) desborda cp12 (88800 ms) y al entrar en el cp
    final now + MAINT_OP_GUARD_S >= window_end_min (L_start 196 ms),
    asi que el pre-sondeo se omite con el ultimo sondeo ya viejo.
    Paginas del cp final: 5 x 360 ms (suma 1800 ms)."""

    def __init__(self, clock):
        super().__init__(clock)
        self._p0_seen = 0
        self._active_cp = -1

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        page_n = int((args.get("num") or {}).get("page_n", 0) or 0)
        if verb == "perf_window_start":
            self.draw_ms = lambda: 196.0
            return FakeBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
        if verb == "perf_snap" and self.cps:
            if page_n == 0:
                self._active_cp = self._p0_seen
                self._p0_seen += 1
            self.SNAP_MS = (507.0 if self._active_cp == r.CP_COUNT - 2
                            else 360.0 if self._active_cp == r.CP_COUNT - 1
                            else 200.0)
        return super().issue_one(ctx, peer, verb, payload, **kwargs)

    def _snap(self, page_n):
        out, job = super()._snap(page_n)
        if page_n == 0 and self._active_cp == r.CP_COUNT - 2:
            out.payload["num"]["pages_n"] = 4
        return out, job


class _P99FinalCpBridge(_SolR7FinalCpBridge):
    """R13 (p99 Willy): paginas del cp final 5 x 214 ms y sondeos de
    ventana (ordinario previo y pre-sondeo) de 214 ms."""

    PAGE_MS_FINAL = (214.0, 214.0, 214.0, 214.0, 214.0)

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        args = _norm_args(payload)
        job = str((args.get("str") or {}).get("job") or "")
        if (verb == "job_read" and self.window_job and job == self.window_job
                and self.cps and not _in_snapshot_cb()):
            target = self.cps[self.TARGET_CP_IDX]
            if target - 0.65 <= self.clock.t <= target + 0.65:
                self._forced_lat_s = 0.214
                return _PollGapBridge.issue_one(self, ctx, peer, verb, payload, **kwargs)
        return super().issue_one(ctx, peer, verb, payload, **kwargs)


class _LateThenFastSnapBridge(_PollGapBridge):
    """Partida real del 4-dic (inc2): un checkpoint sale ~0,95 s tarde y su pagina 0 tarda 200 ms; la pagina 0 del
    siguiente tarda 20 ms. Contando el hueco minimo desde la emision, las dos fotos quedaban a 3,87 s."""

    LATE_CP_IDX = 5
    LATE_S = 0.95

    def issue_one(self, ctx, peer, verb, payload=None, **kwargs):
        self.POLL_MS = 200.0
        page_n = int((_norm_args(payload).get("num") or {}).get("page_n", 0) or 0)
        if self.cps:
            left = self.cps[self.LATE_CP_IDX] - self.clock.t
            if 0.0 < left <= 1.1:
                self.POLL_MS = (left + self.LATE_S) * 1000.0
            if verb == "perf_snap":
                self.SNAP_MS = 20.0 if page_n == 0 and left < -4.0 else 200.0
        return super().issue_one(ctx, peer, verb, payload, **kwargs)

    def _window_start(self):
        out, job = super()._window_start()
        for j in self._pending_emotes:
            self.jobs[j]["terminal"] = float("inf")
        return out, job


class WindowPollGapTests(unittest.TestCase):
    """R8: ninguna op de mantenimiento puede empujar el sondeo de ventana por
    encima del limite PRF-03 (2,5 s entre emisiones), aunque el pase entre con
    WINDOW_POLL_GUARD_S cumplida al inicio."""

    def test_min_snapshot_gap_counts_from_the_photo_not_from_the_issue(self):
        bridge, result = self._run_bridge(_LateThenFastSnapBridge)
        self.assertFalse(result.get("fatal"))
        p0s = [op for op in bridge.ops if op["verb"] == "perf_snap" and op["page_n"] == 0]
        self.assertEqual(len(p0s), r.CP_COUNT)
        k = _LateThenFastSnapBridge.LATE_CP_IDX
        # El escenario se da de verdad: checkpoint tarde y lento, y el siguiente rapido.
        self.assertGreater(p0s[k]["issued"] - bridge.cps[k], 0.85)
        self.assertAlmostEqual(p0s[k]["result"] - p0s[k]["issued"], 0.200, delta=1e-6)
        self.assertAlmostEqual(p0s[k + 1]["result"] - p0s[k + 1]["issued"], 0.020, delta=1e-6)
        # La sonda hace la foto al responder (tick_ms == done_ms): el oraculo exige 4000..6000 ms entre fotos.
        gaps = [(b["result"] - a["result"]) * 1000.0 for a, b in zip(p0s, p0s[1:])]
        self.assertEqual([g for g in gaps if not 4000.0 <= g <= 6000.0], [], gaps)

    def _run(self):
        return self._run_bridge(_PollGapBridge)

    def _run_bridge(self, bridge_cls):
        clock = VClock()
        bridge = bridge_cls(clock)
        with tempfile.TemporaryDirectory() as tmp:
            ctx = FakeCtx(clock, tmp)
            with mock.patch.object(r.time, "monotonic", clock.monotonic), \
                    mock.patch.object(r.time, "sleep", clock.sleep), \
                    mock.patch.object(r.f03_common, "issue_one", bridge.issue_one), \
                    mock.patch.object(r.f03_common, "read_job_pages", bridge.read_job_pages):
                result = r._run_window(ctx, {}, "inc2")
        return bridge, result

    def test_window_poll_gap_inside_snapshot_stays_within_prf03(self):
        bridge, result = self._run()
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario Sol")
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        self.assertGreaterEqual(len(snaps), 10)
        # Checkpoint objetivo (no final): sus 5 paginas de 200 ms.
        target_cp = bridge.cps[_PollGapBridge.TARGET_CP_IDX]
        self.assertLess(_PollGapBridge.TARGET_CP_IDX, r.CP_COUNT - 1)
        p0 = next(op for op in snaps if op["page_n"] == 0 and op["issued"] >= target_cp - 1e-6)
        target_pages = [op for op in snaps if p0["issued"] - 1e-6 <= op["issued"]
                        and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in target_pages], [0, 1, 2, 3, 4])
        for op in target_pages:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.200, delta=1e-6)
        # Tras p0 quedan ~500 ms a next_poll (reconstruido: ultimo poll + 1,0 s).
        forced = next(op for op in polls if op["issued"] >= p0["result"] - 1e-6)
        prev = polls[polls.index(forced) - 1]
        next_poll_recon = prev["result"] + r.POLL_EVERY_MS / 1000.0
        self.assertAlmostEqual(next_poll_recon - p0["result"], 0.500, delta=0.05,
                               msg=f"tras p0 deben quedar 500 ms a next_poll: "
                                   f"{(next_poll_recon - p0['result'])*1000:.0f} ms")
        # El sondeo forzado dentro de poll_cb dura 507 ms.
        self.assertAlmostEqual(forced["result"] - forced["issued"], 0.507, delta=1e-6)
        # Ambos gestos listos tras el forzado. R9: con la reserva de una
        # pagina, el pase se corta antes y solo el primer actor hace record
        # en este intervalo; el segundo lo hace tras el siguiente sondeo
        # (mantenimiento diferido, no perdido).
        nxt = polls[polls.index(forced) + 1]
        maint = [op for op in bridge.ops if op["kind"] == "maint"
                 and forced["result"] - 1e-9 <= op["issued"] < nxt["issued"]]
        for op in maint:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.263, delta=1e-6)
        record_jobs = {op["job"] for op in maint if op["verb"] == "job_read" and op["page_n"] == 1}
        actors = {bridge.jobs[j]["actor"] for j in record_jobs}
        self.assertEqual(actors, {"a3"},
                         f"el primer gesto hace record tras el forzado: {actors}")
        nxt2 = polls[polls.index(forced) + 2]
        maint2 = [op for op in bridge.ops if op["kind"] == "maint"
                  and nxt["result"] - 1e-9 <= op["issued"] < nxt2["issued"]]
        record_jobs2 = {op["job"] for op in maint2 if op["verb"] == "job_read" and op["page_n"] == 1}
        actors2 = {bridge.jobs[j]["actor"] for j in record_jobs2}
        self.assertEqual(actors2, {"a1"},
                         f"el segundo gesto hace record tras el siguiente sondeo: {actors2}")
        # p1 (200 ms) se lee antes de volver a sondear.
        p1 = target_pages[1]
        self.assertAlmostEqual(p1["result"], nxt["issued"], delta=1e-6)
        # Aserto PRF-03: hueco entre emisiones de sondeo de ventana <= 2,5 s.
        gap = nxt["issued"] - forced["issued"]
        self.assertLessEqual(
            gap, PRF03_POLL_MAX_GAP_S,
            f"hueco entre sondeos de ventana {gap*1000:.0f} ms > "
            f"{PRF03_POLL_MAX_GAP_S*1000:.0f} ms (PRF-03) tras sondeo forzado "
            f"de 507 ms + {len(maint)} ops de 263 ms + p1 de 200 ms")
        # Y ningun hueco de la ventana (hasta el terminal) supera el limite.
        wterm = bridge.jobs[bridge.window_job]["terminal"]
        issues = []
        for op in polls:
            issues.append(op["issued"])
            if op["result"] >= wterm - 1e-9:
                break
        gaps = [b - a for a, b in zip(issues, issues[1:])]
        self.assertTrue(gaps)
        self.assertLessEqual(max(gaps), PRF03_POLL_MAX_GAP_S,
                             f"max hueco ventana {max(gaps)*1000:.0f} ms > 2500 ms")

    def test_window_poll_gap_with_slow_snapshot_page_stays_within_prf03(self):
        # R9 (a) Neon7 §2.1: mismo escenario que el test de ronda 8, pero la
        # pagina de snapshot que sigue al pase cortado tarda 507 ms (maximo
        # de op de ventana medido en Willy), no 200 ms. Esa pagina corre
        # inevitablemente entre el fin del mantenimiento y el siguiente
        # sondeo, asi que la guarda debe reservarla.
        bridge, result = self._run_bridge(_SlowSnapPollGapBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario Neon7 (a)")
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_SlowSnapPollGapBridge.TARGET_CP_IDX]
        self.assertLess(_SlowSnapPollGapBridge.TARGET_CP_IDX, r.CP_COUNT - 1)
        p0 = next(op for op in snaps if op["page_n"] == 0 and op["issued"] >= target_cp - 1e-6)
        target_pages = [op for op in snaps if p0["issued"] - 1e-6 <= op["issued"]
                        and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in target_pages], [0, 1, 2, 3, 4])
        for op in target_pages:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.507, delta=1e-6)
        forced = next(op for op in polls if op["issued"] >= p0["result"] - 1e-6)
        self.assertAlmostEqual(forced["result"] - forced["issued"], 0.507, delta=1e-6)
        nxt = polls[polls.index(forced) + 1]
        maint = [op for op in bridge.ops if op["kind"] == "maint"
                 and forced["result"] - 1e-9 <= op["issued"] < nxt["issued"]]
        self.assertTrue(maint, "debe correr mantenimiento tras el sondeo forzado")
        for op in maint:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.263, delta=1e-6)
        # Con la reserva de la pagina, solo el primer actor hace record en
        # este intervalo; el segundo lo hace tras el siguiente sondeo.
        record_jobs = {op["job"] for op in maint if op["verb"] == "job_read" and op["page_n"] == 1}
        actors = {bridge.jobs[j]["actor"] for j in record_jobs}
        self.assertEqual(actors, {"a3"},
                         f"el primer gesto hace record tras el forzado: {actors}")
        nxt2 = polls[polls.index(forced) + 2]
        maint2 = [op for op in bridge.ops if op["kind"] == "maint"
                  and nxt["result"] - 1e-9 <= op["issued"] < nxt2["issued"]]
        record_jobs2 = {op["job"] for op in maint2 if op["verb"] == "job_read" and op["page_n"] == 1}
        actors2 = {bridge.jobs[j]["actor"] for j in record_jobs2}
        self.assertEqual(actors2, {"a1"},
                         f"el segundo gesto hace record tras el siguiente sondeo: {actors2}")
        p1 = target_pages[1]
        self.assertAlmostEqual(p1["result"], nxt["issued"], delta=1e-6)
        gap = nxt["issued"] - forced["issued"]
        self.assertLessEqual(
            gap, PRF03_POLL_MAX_GAP_S,
            f"hueco entre sondeos de ventana {gap*1000:.0f} ms > "
            f"{PRF03_POLL_MAX_GAP_S*1000:.0f} ms (PRF-03) tras sondeo forzado "
            f"de 507 ms + {len(maint)} ops de 263 ms + pagina de snapshot de 507 ms")

    def test_final_checkpoint_pages_after_maintain_stay_within_prf03(self):
        # R9 (b) Neon7 §2.3: checkpoint FINAL de 5 paginas de 200 ms con
        # mantenimiento tras p0. _maintain_only no sondea entre paginas, asi
        # que las 4 paginas restantes (pages_n conocido tras p0) corren
        # inevitablemente antes del siguiente sondeo de ventana: la guarda
        # debe reservarlas todas.
        bridge, result = self._run_bridge(_FinalCpPollGapBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario Neon7 (b)")
        self.assertEqual(_FinalCpPollGapBridge.TARGET_CP_IDX, r.CP_COUNT - 1)
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_FinalCpPollGapBridge.TARGET_CP_IDX]
        p0 = next(op for op in snaps if op["page_n"] == 0 and op["issued"] >= target_cp - 1e-6)
        target_pages = [op for op in snaps if p0["issued"] - 1e-6 <= op["issued"]
                        and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in target_pages], [0, 1, 2, 3, 4])
        for op in target_pages:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.200, delta=1e-6)
        maint = [op for op in bridge.ops if op["kind"] == "maint"
                 and p0["result"] - 1e-9 <= op["issued"] < target_pages[1]["issued"]]
        # Sin la reserva (codigo de ronda 8) corrian 3 ops de 263 ms tras p0
        # y el hueco era 2730 ms. Con la reserva de las 4 paginas restantes
        # (4 * SNAP_PAGE_RESERVE_S tras conocer pages_n en p0) no cabe
        # ninguna op antes de p1: el mantenimiento queda diferido.
        self.assertEqual(maint, [],
                         f"la reserva de las paginas restantes debe diferir "
                         f"el mantenimiento tras p0: {maint}")
        for op in maint:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.263, delta=1e-6)
        prev_poll = [op for op in polls if op["issued"] < p0["issued"]][-1]
        next_poll = next(op for op in polls
                         if op["issued"] >= target_pages[-1]["result"] - 1e-6)
        gap = next_poll["issued"] - prev_poll["issued"]
        self.assertLessEqual(
            gap, PRF03_POLL_MAX_GAP_S,
            f"hueco entre sondeos de ventana {gap*1000:.0f} ms > "
            f"{PRF03_POLL_MAX_GAP_S*1000:.0f} ms (PRF-03) tras mantenimiento "
            f"tras p0 ({len(maint)} ops de 263 ms) + 4 paginas restantes de "
            f"200 ms del checkpoint final sin sondeo entre paginas")


    def test_final_checkpoint_slow_pages_prf02_safe_gap_at_physical_bound(self):
        # R11 (Sol r5 P1 + teorema de Neon9 §3): checkpoint FINAL con
        # pages_n=5 a 507 ms por pagina (5 x 507 = 2535 ms > 2500 ms solo
        # en paginas). Con FINAL_CP_LEAD_S = 1,2 s es fisicamente
        # imposible pasar PRF-02 y PRF-03 a la vez con 5x507 ms: sondear
        # entre paginas veria el terminal tras t_end (PRF-02 fail, peor),
        # y sin sondeo entre paginas el hueco irreducible es
        # L_pre + 5 x 507 ms > 2,5 s (PRF-03 missing = INCONCLUSO). Este
        # test prueba el compromiso documentado en NOTES §5: 0 sondeos
        # de ventana entre paginas (PRF-02 seguro) y hueco
        # <= L_pre + 5 x 507 ms (cota fisica de Neon9), NO <= 2,5 s;
        # subir FINAL_CP_LEAD_S para cerrar PRF-03 es decision del
        # Auditor. La ventana esta running en el sondeo previo al final
        # y done en el posterior.
        bridge, result = self._run_bridge(_FinalCpSlowPollGapBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario Sol R10")
        self.assertEqual(_FinalCpSlowPollGapBridge.TARGET_CP_IDX, r.CP_COUNT - 1)
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_FinalCpSlowPollGapBridge.TARGET_CP_IDX]
        p0 = next(op for op in snaps if op["page_n"] == 0 and op["issued"] >= target_cp - 1e-6)
        target_pages = [op for op in snaps if p0["issued"] - 1e-6 <= op["issued"]
                        and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in target_pages], [0, 1, 2, 3, 4])
        for op in target_pages:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.507, delta=1e-6)
        wterm = bridge.jobs[bridge.window_job]["terminal"]
        prev_poll = [op for op in polls if op["issued"] < p0["issued"]][-1]
        # Running en el sondeo previo: se emite (y termina) antes del terminal.
        self.assertLess(prev_poll["issued"], wterm)
        self.assertLess(prev_poll["result"], wterm + 0.6)
        # Done en un sondeo posterior al snapshot final.
        post = [op for op in polls if op["issued"] >= target_pages[-1]["result"] - 1e-6]
        self.assertTrue(post, "debe haber sondeo posterior al snapshot final")
        self.assertGreaterEqual(post[0]["result"], wterm - 1e-9)
        # PRF-02 seguro: ningun sondeo de ventana entre paginas del cp
        # final (el pre-sondeo va antes de p0 y el siguiente tras p4).
        between = [op for op in polls
                   if p0["issued"] - 1e-9 <= op["issued"] < target_pages[-1]["result"]]
        self.assertEqual(
            between, [],
            f"ningun sondeo de ventana entre paginas del cp final con "
            f"5 paginas de 507 ms: {[(round(op['issued']*1000), round(op['result']*1000)) for op in between]}")
        # Compromiso fisico (Neon9 §3): el hueco hasta el primer sondeo
        # que ve el terminal queda en la cota fisica L_pre + 5 x 507 ms
        # (aqui L_pre = 507 ms, hueco 3042 ms), por encima de los 2,5 s
        # de PRF-03: es un limite fisico con FINAL_CP_LEAD_S = 1,2 s,
        # no un verde de PRF-03.
        issues = []
        for op in polls:
            issues.append(op["issued"])
            if op["result"] >= wterm - 1e-9:
                break
        gaps = [b - a for a, b in zip(issues, issues[1:])]
        self.assertTrue(gaps)
        l_pre = prev_poll["result"] - prev_poll["issued"]
        physical_bound = l_pre + 5 * 0.507
        self.assertGreater(physical_bound, PRF03_POLL_MAX_GAP_S)
        self.assertLessEqual(
            max(gaps), physical_bound + 0.001,
            f"hueco entre sondeos de ventana {max(gaps)*1000:.0f} ms > "
            f"cota fisica L_pre + 5 x 507 ms ({physical_bound*1000:.0f} ms) "
            f"en checkpoint final con 5 paginas de 507 ms "
            f"(gaps={[round(g*1000) for g in gaps[-4:]]})")

    def test_final_checkpoint_nominal_no_window_poll_between_pages(self):
        # R10 (proteccion PRF-02, partida 02:48): caso nominal del cp
        # final, 5 paginas de 200 ms y ventana running hasta t_end. NO
        # debe emitirse ningun sondeo de ventana entre paginas del cp
        # final: ver el terminal dentro del snapshot descartaria las
        # paginas posteriores en el oraculo (PRF-02 fail). R11: ya no hay
        # guarda de emergencia; el pre-sondeo va antes de p0.
        bridge, result = self._run_bridge(_FinalCpPollGapBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el nominal R10")
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_FinalCpPollGapBridge.TARGET_CP_IDX]
        p0 = next(op for op in snaps if op["page_n"] == 0 and op["issued"] >= target_cp - 1e-6)
        target_pages = [op for op in snaps if p0["issued"] - 1e-6 <= op["issued"]
                        and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in target_pages], [0, 1, 2, 3, 4])
        for op in target_pages:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.200, delta=1e-6)
        wterm = bridge.jobs[bridge.window_job]["terminal"]
        # R11 (Neon9 §3, nota sobre este puente): el sondeo previo forzado
        # termina en target+0,107 con la emision ya vieja (>= 507 ms), asi
        # que el pre-sondeo SÍ dispara aqui y p4 acaba tras wterm
        # (pre-sondeo de 507 ms + 5 x 200 ms desde el cp). El aserto
        # auxiliar de ronda 10 (p4 antes del terminal) se sustituye por
        # este: no rompe PRF-02 porque entre paginas no se sondea (el
        # aserto siguiente), solo desplaza el fin del snapshot.
        self.assertGreater(target_pages[-1]["result"], wterm)
        between = [op for op in polls
                   if p0["issued"] - 1e-9 <= op["issued"] < target_pages[-1]["result"]]
        self.assertEqual(
            between, [],
            f"ningun sondeo de ventana entre paginas del cp final nominal: "
            f"{[(round(op['issued']*1000), round(op['result']*1000)) for op in between]}")

    def test_final_checkpoint_sol_r6_no_window_poll_between_pages(self):
        # R11 (Sol r6 P1, Neon9 §1): sondeo previo de 507 ms emitido en
        # t0+88,001, cp12 a t0+88,801 (next_poll - cp = 0,707 > 0,70: la
        # politica de ronda 10 omite el pre-sondeo) y paginas del cp final
        # [507, 507, 200, 200, 200] ms con la ventana done desde t_end.
        # NINGUN sondeo de ventana entre paginas del cp final puede ver el
        # terminal (en el oraculo cerraria la ventana y descartaria las
        # paginas siguientes: PRF-02 fail) y el hueco entre sondeos debe
        # quedar <= 2,5 s (PRF-03).
        bridge, result = self._run_bridge(_SolR6FinalCpBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario Sol r6")
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_SolR6FinalCpBridge.TARGET_CP_IDX]
        p0 = next(op for op in snaps if op["page_n"] == 0 and op["issued"] >= target_cp - 1e-6)
        target_pages = [op for op in snaps if p0["issued"] - 1e-6 <= op["issued"]
                        and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in target_pages], [0, 1, 2, 3, 4])
        for op, ms in zip(target_pages, _SolR6FinalCpBridge.PAGE_MS_FINAL):
            self.assertAlmostEqual(op["result"] - op["issued"], ms / 1000.0, delta=1e-6)
        wterm = bridge.jobs[bridge.window_job]["terminal"]
        self.assertAlmostEqual(wterm - bridge.t0, 90.0, delta=1e-6)
        # Escenario: sondeo previo de 507 ms emitido en t0+88,001 y cp12
        # a t0+88,801 (tolerancia de un tick de bucle). El previo se
        # localiza por su emision, porque con el fix el pre-sondeo del cp
        # se emite entre el previo y p0 (p0 ya no arranca en el cp).
        before = [op for op in polls if op["issued"] < p0["issued"]]
        prev_poll = min(before, key=lambda op: abs((op["issued"] - bridge.t0) - 88.001))
        self.assertAlmostEqual(prev_poll["result"] - prev_poll["issued"], 0.507, delta=0.01)
        self.assertAlmostEqual(prev_poll["issued"] - bridge.t0, 88.001, delta=0.01)
        self.assertAlmostEqual(target_cp - prev_poll["issued"], 0.799, delta=0.05)
        self.assertAlmostEqual(target_cp - bridge.t0, 88.800, delta=0.01)
        # PRF-02: ningun sondeo de ventana entre paginas del cp final (y
        # por tanto ninguno que vea el terminal y descarte paginas).
        between = [op for op in polls
                   if p0["issued"] - 1e-9 <= op["issued"] < target_pages[-1]["result"]]
        self.assertEqual(
            between, [],
            f"ningun sondeo de ventana entre paginas del cp final (Sol r6): "
            f"{[(round((op['issued']-bridge.t0)*1000), round((op['result']-bridge.t0)*1000)) for op in between]} "
            f"(ver el terminal aqui descartaria las paginas siguientes, PRF-02 fail)")
        # PRF-03: hueco entre emisiones hasta el primer sondeo que ve el
        # terminal <= 2,5 s.
        issues = []
        for op in polls:
            issues.append(op["issued"])
            if op["result"] >= wterm - 1e-9:
                break
        gaps = [b - a for a, b in zip(issues, issues[1:])]
        self.assertTrue(gaps)
        self.assertLessEqual(
            max(gaps), PRF03_POLL_MAX_GAP_S,
            f"hueco entre sondeos de ventana {max(gaps)*1000:.0f} ms > "
            f"{PRF03_POLL_MAX_GAP_S*1000:.0f} ms (PRF-03) en el escenario Sol r6 "
            f"(gaps={[round(g*1000) for g in gaps[-4:]]})")


    def test_final_checkpoint_sol_r7_gap_within_prf03(self):
        # R12 (Sol r7 P1): ultimo sondeo ordinario emitido en t0+88,315
        # con 400 ms (running), cp12 a t0+88,800 y paginas del cp final
        # [507, 507, 507, 270, 270] ms (suma 2061 ms), ventana done
        # desde t_end. El ultimo sondeo tiene 490 ms de edad en el cp
        # (< SNAP_PAGE_RESERVE_S) y quedan 910 ms a next_poll, asi que
        # la clausula de frescura de ronda 11 omite el pre-sondeo y el
        # hueco sale 2551 ms > 2500 ms. Con el pre-sondeo siempre que
        # quepa, el hueco es L_pre (400 ms) + 2061 ms = 2461 ms.
        bridge, result = self._run_bridge(_SolR7FinalCpBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario Sol r7")
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_SolR7FinalCpBridge.TARGET_CP_IDX]
        p0 = next(op for op in snaps if op["page_n"] == 0 and op["issued"] >= target_cp - 1e-6)
        target_pages = [op for op in snaps if p0["issued"] - 1e-6 <= op["issued"]
                        and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in target_pages], [0, 1, 2, 3, 4])
        for op, ms in zip(target_pages, _SolR7FinalCpBridge.PAGE_MS_FINAL):
            self.assertAlmostEqual(op["result"] - op["issued"], ms / 1000.0, delta=1e-6)
        wterm = bridge.jobs[bridge.window_job]["terminal"]
        self.assertAlmostEqual(wterm - bridge.t0, 90.0, delta=1e-6)
        # Escenario: ultimo sondeo ordinario de 400 ms emitido en
        # t0+88,315 y cp12 a t0+88,800 (tolerancia de un tick de bucle).
        # Se localiza por su emision, porque con el fix el pre-sondeo
        # del cp se emite entre ese sondeo y p0.
        before = [op for op in polls if op["issued"] < p0["issued"]]
        prev_poll = min(before, key=lambda op: abs((op["issued"] - bridge.t0) - 88.315))
        self.assertAlmostEqual(prev_poll["result"] - prev_poll["issued"], 0.400, delta=0.01)
        self.assertAlmostEqual(prev_poll["issued"] - bridge.t0, 88.315, delta=0.01)
        self.assertAlmostEqual(target_cp - prev_poll["issued"], 0.485, delta=0.05)
        self.assertAlmostEqual(target_cp - bridge.t0, 88.800, delta=0.01)
        # PRF-02: ningun sondeo de ventana entre paginas del cp final.
        between = [op for op in polls
                   if p0["issued"] - 1e-9 <= op["issued"] < target_pages[-1]["result"]]
        self.assertEqual(
            between, [],
            f"ningun sondeo de ventana entre paginas del cp final (Sol r7): "
            f"{[(round((op['issued']-bridge.t0)*1000), round((op['result']-bridge.t0)*1000)) for op in between]}")
        # PRF-03: hueco entre emisiones hasta el primer sondeo que ve
        # el terminal <= 2,5 s.
        issues = []
        for op in polls:
            issues.append(op["issued"])
            if op["result"] >= wterm - 1e-9:
                break
        gaps = [b - a for a, b in zip(issues, issues[1:])]
        self.assertTrue(gaps)
        self.assertLessEqual(
            max(gaps), PRF03_POLL_MAX_GAP_S,
            f"hueco entre sondeos de ventana {max(gaps)*1000:.0f} ms > "
            f"{PRF03_POLL_MAX_GAP_S*1000:.0f} ms (PRF-03) en el escenario Sol r7 "
            f"(gaps={[round(g*1000) for g in gaps[-4:]]})")


    def test_final_checkpoint_neon10_double_poll_no_cadence_break(self):
        # R13 (Neon10 camino A): sondeo ordinario emitido 1 ms antes de
        # cp_times[-1] con 400 ms, L_start 196 ms, pre-sondeo de 507 ms
        # si dispara, p0 de cp11 rapido y p0 de cp12 lento (507 ms).
        # Sin el fix hay DOS sondeos de ventana en
        # [cp_times[-1]-LOOP_TICK_S, inicio de p0 de cp12] y el hueco
        # cp11->cp12 (tick_ms de page_n 0, como mide
        # qa/s_perf_eval.py:2688-2698; en el puente, result de p0)
        # supera 6000 ms -> PRF-02 missing.
        bridge, result = self._run_bridge(_Neon10DoublePollFinalCpBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario Neon10 A")
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_Neon10DoublePollFinalCpBridge.TARGET_CP_IDX]
        self.assertAlmostEqual(target_cp - bridge.t0, 88.800, delta=0.01)
        start_op = next(op for op in bridge.ops if op["verb"] == "perf_window_start")
        self.assertAlmostEqual(start_op["result"] - start_op["issued"], 0.196, delta=1e-6)
        p0s = [op for op in snaps if op["page_n"] == 0]
        self.assertGreaterEqual(len(p0s), 2)
        p0_cp11, p0_cp12 = p0s[-2], p0s[-1]
        self.assertAlmostEqual(p0_cp11["result"] - p0_cp11["issued"], 0.200, delta=1e-6)
        self.assertAlmostEqual(p0_cp12["result"] - p0_cp12["issued"], 0.507, delta=1e-6)
        # Escenario: ordinario de 400 ms emitido ~1 ms antes del cp final.
        ordinary = [op for op in polls
                    if target_cp - 0.10 <= op["issued"] <= target_cp + 0.15]
        self.assertEqual(len(ordinary), 1,
                         f"ordinario esperado junto al cp final: "
                         f"{[(round((op['issued']-bridge.t0)*1000), round((op['result']-bridge.t0)*1000)) for op in polls[-6:]]}")
        self.assertAlmostEqual(ordinary[0]["result"] - ordinary[0]["issued"], 0.400, delta=1e-6)
        self.assertAlmostEqual(ordinary[0]["issued"] - bridge.t0, 88.799, delta=0.05)
        # Como mucho UN sondeo de ventana en la ventana del cp final.
        in_window = [op for op in polls
                     if target_cp - r.LOOP_TICK_S - 1e-9 <= op["issued"] < p0_cp12["issued"]]
        self.assertLessEqual(
            len(in_window), 1,
            f"como mucho un sondeo de ventana en [cp-LOOP_TICK, p0 cp12]: "
            f"{[(round((op['issued']-bridge.t0)*1000), round((op['result']-bridge.t0)*1000)) for op in in_window]}")
        # Cadencia cp11->cp12 por tick de p0 <= 6000 ms (PRF-02).
        cadence = p0_cp12["result"] - p0_cp11["result"]
        self.assertLessEqual(
            cadence, 6.0,
            f"hueco cp11->cp12 (tick p0) {cadence*1000:.0f} ms > 6000 ms "
            f"(PRF-02 missing, Neon10 camino A)")

    def test_physical_limit_sol_r8_gap_equals_lpre_plus_pages(self):
        """Limite fisico (Sol r8): NO aserta que PRF-03 pase; aserta la
        formula del limite (hueco == L_pre + suma de paginas + ticks)
        y que supera 2500 ms. Que el criterio cambie lo decide el
        Auditor."""
        bridge, result = self._run_bridge(_SolR8FinalCpBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario Sol r8")
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_SolR8FinalCpBridge.TARGET_CP_IDX]
        p0 = next(op for op in snaps if op["page_n"] == 0 and op["issued"] >= target_cp - 1e-6)
        pages = [op for op in snaps if p0["issued"] - 1e-6 <= op["issued"]
                 and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in pages], [0, 1, 2, 3, 4])
        for op, ms in zip(pages, _SolR8FinalCpBridge.PAGE_MS_FINAL):
            self.assertAlmostEqual(op["result"] - op["issued"], ms / 1000.0, delta=1e-6)
        between = [op for op in polls
                   if p0["issued"] - 1e-9 <= op["issued"] < pages[-1]["result"]]
        self.assertEqual(between, [], "sin sondeos entre paginas del cp final (Sol r8)")
        pre = [op for op in polls if op["issued"] < p0["issued"]][-1]
        self.assertAlmostEqual(pre["result"] - pre["issued"], 0.507, delta=1e-6)
        nxt = next(op for op in polls if op["issued"] >= pages[-1]["result"] - 1e-9)
        gap = nxt["issued"] - pre["issued"]
        pages_sum = sum(op["result"] - op["issued"] for op in pages)
        ticks = p0["issued"] - pre["result"]
        self.assertAlmostEqual(
            gap, 0.507 + pages_sum + ticks, delta=r.LOOP_TICK_S,
            msg=f"hueco {gap*1000:.0f} ms != L_pre 507 + paginas "
                f"{pages_sum*1000:.0f} + ticks {ticks*1000:.0f} (limite fisico Sol r8)")
        self.assertGreater(
            gap, PRF03_POLL_MAX_GAP_S,
            f"el limite fisico debe superar PRF-03 aqui: {gap*1000:.0f} ms")

    def test_physical_limit_neon10_cp11_overflow_gap_equals_age_plus_pages(self):
        """Limite fisico (Neon10 camino B): cp11 desborda cp12 y el
        pre-sondeo se omite por window_end_min. NO aserta que PRF-03
        pase; aserta la formula (hueco == edad del ultimo sondeo al
        emitir p0 del cp final + suma de paginas + ticks) y que
        supera 2500 ms. Que el criterio cambie lo decide el Auditor."""
        bridge, result = self._run_bridge(_Neon10OverflowFinalCpBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario Neon10 B")
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_Neon10OverflowFinalCpBridge.TARGET_CP_IDX]
        start_op = next(op for op in bridge.ops if op["verb"] == "perf_window_start")
        self.assertAlmostEqual(start_op["result"] - start_op["issued"], 0.196, delta=1e-6)
        window_end_min = start_op["issued"] + (r.WARMUP_MS + r.DURATION_MS) / 1000.0
        p0s = [op for op in snaps if op["page_n"] == 0]
        p0_cp11, p0_cp12 = p0s[-2], p0s[-1]
        # cp11: 4 paginas de 507 ms y cadena que termina tras cp12.
        cp11_pages = [op for op in snaps
                      if p0_cp11["issued"] - 1e-6 <= op["issued"] < p0_cp12["issued"]
                      and op["issued"] < target_cp + 1.5][:4]
        self.assertEqual([op["page_n"] for op in cp11_pages], [0, 1, 2, 3])
        for op in cp11_pages:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.507, delta=1e-6)
        self.assertGreater(p0_cp12["issued"], target_cp,
                            "cp11 desborda cp12: el cp final entra tarde")
        # Pre-sondeo omitido por window_end_min al entrar en el cp final.
        self.assertGreaterEqual(p0_cp12["issued"] + r.MAINT_OP_GUARD_S, window_end_min,
                                "el pre-sondeo no cabe antes de window_end_min")
        last_poll = [op for op in polls if op["issued"] < p0_cp12["issued"]][-1]
        age = p0_cp12["issued"] - last_poll["issued"]
        pages = [op for op in snaps if p0_cp12["issued"] - 1e-6 <= op["issued"]
                 and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in pages], [0, 1, 2, 3, 4])
        pages_sum = sum(op["result"] - op["issued"] for op in pages)
        self.assertAlmostEqual(pages_sum, 1.800, delta=1e-6)
        nxt = next(op for op in polls if op["issued"] >= pages[-1]["result"] - 1e-9)
        gap = nxt["issued"] - last_poll["issued"]
        ticks = nxt["issued"] - pages[-1]["result"]
        self.assertAlmostEqual(
            gap, age + pages_sum + ticks, delta=r.LOOP_TICK_S,
            msg=f"hueco {gap*1000:.0f} ms != edad {age*1000:.0f} + paginas "
                f"{pages_sum*1000:.0f} + ticks {ticks*1000:.0f} (limite fisico Neon10 B)")
        self.assertGreater(
            gap, PRF03_POLL_MAX_GAP_S,
            f"el limite fisico debe superar PRF-03 aqui: {gap*1000:.0f} ms")

    def test_physical_limit_p99_214ms_gap_within_prf03(self):
        """Limite fisico, lado que si cabe (p99 Willy 214 ms, NOTES
        seccion 1): paginas 5 x 214 ms con L_pre 214 ms y el sondeo
        previo en su alineacion del escenario: hueco ==
        L_pre + suma de paginas + ticks <= 2500 ms. Que el criterio
        cambie lo decide el Auditor."""
        bridge, result = self._run_bridge(_P99FinalCpBridge)
        self.assertFalse(result.get("fatal"), "ventana fatal en el escenario p99")
        polls = [op for op in bridge.ops
                 if op["verb"] == "job_read" and op["job"] == bridge.window_job]
        snaps = [op for op in bridge.ops if op["verb"] == "perf_snap"]
        target_cp = bridge.cps[_P99FinalCpBridge.TARGET_CP_IDX]
        p0 = next(op for op in snaps if op["page_n"] == 0 and op["issued"] >= target_cp - 1e-6)
        pages = [op for op in snaps if p0["issued"] - 1e-6 <= op["issued"]
                 and op["page_n"] in range(5)][:5]
        self.assertEqual([op["page_n"] for op in pages], [0, 1, 2, 3, 4])
        for op in pages:
            self.assertAlmostEqual(op["result"] - op["issued"], 0.214, delta=1e-6)
        pre = [op for op in polls if op["issued"] < p0["issued"]][-1]
        self.assertAlmostEqual(pre["result"] - pre["issued"], 0.214, delta=1e-6)
        nxt = next(op for op in polls if op["issued"] >= pages[-1]["result"] - 1e-9)
        gap = nxt["issued"] - pre["issued"]
        pages_sum = sum(op["result"] - op["issued"] for op in pages)
        ticks = (p0["issued"] - pre["result"]) + (nxt["issued"] - pages[-1]["result"])
        self.assertAlmostEqual(
            gap, 0.214 + pages_sum + ticks, delta=r.LOOP_TICK_S,
            msg=f"hueco {gap*1000:.0f} ms != L_pre 214 + paginas "
                f"{pages_sum*1000:.0f} + ticks {ticks*1000:.0f} (p99)")
        self.assertLessEqual(
            gap, PRF03_POLL_MAX_GAP_S,
            f"con ops a p99 214 ms el hueco debe caber en PRF-03: {gap*1000:.0f} ms")


def _collect_sweep(make_draw, **e2e_kw):
    """Corre el e2e en las 10 fases y devuelve analisis por fase + pool, sin asertar."""
    phases = []
    all_in, all_out, all_d = [], [], []
    all_censored = []
    for off in PHASE_OFFSETS:
        bridge, result = _run_e2e(make_draw(), grid_offset=off, **e2e_kw)
        a = _analyze(bridge)
        phases.append({"offset": off, "bridge": bridge, "result": result, "a": a,
                       "rule12": _rule12_violations(bridge)})
        all_in.extend(a["lat_in"])
        all_out.extend(a["lat_out"])
        all_d.extend(a["d_in"])
        all_censored.extend(a["censored"])
    cotas_in = [c["bound"] for c in all_censored if c["zone"] == "in"]
    cotas_out = [c["bound"] for c in all_censored if c["zone"] == "out"]
    return {
        "phases": phases, "lat_in": all_in, "lat_out": all_out, "d_in": all_d,
        "censored": all_censored,
        "p90_in": _p90_with_bounds(all_in, cotas_in, True),
        "p90_out": _p90_with_bounds(all_out, cotas_out, False),
        "pair_in_zone": sum(p["a"]["pair_in_zone"] for p in phases),
        "overlaps": sum(len(p["a"]["overlaps"]) for p in phases),
    }


def _pool_diff(sweep):
    if sweep["p90_in"] is None or sweep["p90_out"] is None:
        return None
    return sweep["p90_in"] - sweep["p90_out"]


def _criterion_iii(phases):
    """Los numeros del criterio (iii) con las muestras de ``phases`` juntas: fases (``offset`` y su ``a`` de
    ``_analyze``) de uno o de varios barridos con la misma rejilla. Por cada fase de la rejilla, ``p90_in - p90_out``
    con sus muestras de todos los barridos; en el pool, con todas; y la cobertura de la zona. Mismo estimador que
    ``_analyze``: las cotas de censura entran en el p90 de su zona por el lado malo. Con las fases de un solo barrido
    da lo mismo que ``_analyze`` en cada fase y que ``_collect_sweep`` en el pool.

    Issue 52: con una sola semilla una fase tiene pocas muestras completas en zona y su p90 es casi su peor muestra,
    asi que el tope por fase de un barrido sorteado dependia de la semilla."""
    by_offset = {}
    for p in phases:
        a = p["a"]
        acc = by_offset.setdefault(p["offset"], {"in": [], "out": [], "bounds_in": [], "bounds_out": [],
                                                 "pair_in_zone": 0, "d_in": []})
        acc["in"].extend(a["lat_in"])
        acc["out"].extend(a["lat_out"])
        acc["bounds_in"].extend(c["bound"] for c in a["censored"] if c["zone"] == "in")
        acc["bounds_out"].extend(c["bound"] for c in a["censored"] if c["zone"] == "out")
        acc["pair_in_zone"] += a["pair_in_zone"]
        acc["d_in"].extend(a["d_in"])

    def numbers(accs):
        lat_in = [x for acc in accs for x in acc["in"]]
        lat_out = [x for acc in accs for x in acc["out"]]
        p90_in = _p90_with_bounds(lat_in, [x for acc in accs for x in acc["bounds_in"]], True)
        p90_out = _p90_with_bounds(lat_out, [x for acc in accs for x in acc["bounds_out"]], False)
        return {"n_in": len(lat_in), "n_out": len(lat_out), "p90_in": p90_in, "p90_out": p90_out,
                "diff": None if p90_in is None or p90_out is None else p90_in - p90_out}

    return {"phases": {off: numbers([acc]) for off, acc in by_offset.items()},
            "pool": numbers(list(by_offset.values())),
            "pair_in_zone": sum(acc["pair_in_zone"] for acc in by_offset.values()),
            "d_in": [d for acc in by_offset.values() for d in acc["d_in"]]}


class E2EGuardTests(unittest.TestCase):
    # _assert_sweep y los demas se llaman tambien desde otros TestCase (test_s_perf_runner41/52) con su self: entre
    # ellos se llaman cualificados con la clase.
    def _assert_sweep(self, sweep, label):
        for p in sweep["phases"]:
            E2EGuardTests._assert_phase_invariants(self, p, label)
        E2EGuardTests._assert_iii(self, _criterion_iii(sweep["phases"]), label)
        return sweep

    def _assert_phase_invariants(self, p, label):
        """Lo que se cumple en cada fase de cada barrido, con cualquier semilla: todo menos el criterio (iii)."""
        off, a = p["offset"], p["a"]
        self.assertFalse(p["result"].get("fatal"), f"{label} fase {off}: ventana fatal")
        for name, check in (("overlap", _check_overlap), ("cadence", _check_cadence),
                            ("release", _check_release)):
            ok, detail = check(a)
            self.assertTrue(ok, f"{label} fase {off} {name}: {detail}")
        self.assertEqual(p["rule12"], [],
                         f"{label} fase {off} regla #12: {p['rule12'][:3]}")
        self.assertGreaterEqual(len(a["snap_starts"]), r.CP_COUNT,
                                f"{label} fase {off}: snapshots {len(a['snap_starts'])}")
        # R8 (ciego del gate, Sol P2): hueco maximo entre sondeos de ventana <= PRF-03.
        self.assertIsNotNone(a["max_poll_gap"],
                             f"{label} fase {off}: sin sondeos de ventana")
        self.assertLessEqual(
            a["max_poll_gap"], PRF03_POLL_MAX_GAP_S,
            f"{label} fase {off}: hueco max entre sondeos de ventana "
            f"{a['max_poll_gap']*1000:.0f} ms > {PRF03_POLL_MAX_GAP_S*1000:.0f} ms (PRF-03)")

    def _assert_iii(self, crit, label):
        """El criterio (iii) sobre los numeros de ``_criterion_iii``, de un barrido o de varias semillas juntas: tope
        por fase en las fases con 4 muestras completas en zona o mas, cobertura de la zona y cota del pool."""
        for off, ph in crit["phases"].items():
            if ph["n_in"] >= 4:
                self.assertIsNotNone(ph["p90_out"], f"{label} fase {off}: sin p90_out")
                self.assertLessEqual(
                    ph["diff"], PER_PHASE_LATENCY_CAP_S,
                    f"{label} fase {off}: diff por fase {ph['diff']*1000:.0f} ms > "
                    f"{PER_PHASE_LATENCY_CAP_S*1000:.0f} ms "
                    f"(cota del pool 1,03 s + 0,10*N*(T_poll+L_poll), N=2: 1,27 s; n_in={ph['n_in']})")
        self.assertGreaterEqual(crit["pair_in_zone"], 20,
                                f"{label}: cobertura sum(pair_in_zone)={crit['pair_in_zone']} < 20")
        self.assertTrue(any(0.6 <= d <= 1.3 for d in crit["d_in"]),
                        f"{label}: sin muestras en d en [0.6,1.3]: {sorted(crit['d_in'])[:10]}")
        self.assertTrue(any(1.3 < d <= 2.3 for d in crit["d_in"]),
                        f"{label}: sin muestras en d en (1.3,2.3]")
        pool = crit["pool"]
        self.assertIsNotNone(pool["diff"], f"{label}: faltan muestras pool in/out")
        self.assertLessEqual(
            pool["diff"], POOL_LATENCY_CAP_S,
            f"{label}: (iii) pool p90_in={pool['p90_in']*1000:.0f} ms "
            f"p90_out={pool['p90_out']*1000:.0f} ms diff={pool['diff']*1000:.0f} ms > "
            f"{POOL_LATENCY_CAP_S*1000:.0f} ms (n_in={pool['n_in']} n_out={pool['n_out']})")

    def test_e2e_200(self):
        sweep = _collect_sweep(lambda: (lambda: CONST_200_MS))
        self._assert_sweep(sweep, "e2e-200")

    def test_e2e_willy_empirical(self):
        import hashlib
        self.assertEqual(hashlib.sha256(WILLY_LAT.read_bytes()).hexdigest(), WILLY_SHA256)
        lat = json.loads(WILLY_LAT.read_text(encoding="utf-8"))
        self.assertEqual(len(lat), 1064)

        def draws(seed):
            def make_draw():
                rng = random.Random(seed)  # misma semilla en cada fase
                return lambda: rng.choice(lat)
            return make_draw

        # Issue 52: los invariantes, en cada fase del barrido de cada semilla; el criterio (iii), con las muestras de
        # las 21 semillas juntas. Con una sola, el tope por fase dependia de la semilla (NOTES_s_perf_guard.md, 7).
        phases = []
        for seed in WILLY_SEEDS:
            sweep = _collect_sweep(draws(seed))
            for p in sweep["phases"]:
                self._assert_phase_invariants(p, f"e2e-willy semilla {seed}")
                phases.append({"offset": p["offset"], "a": p["a"]})
        self.assertEqual(len(phases), len(WILLY_SEEDS) * len(PHASE_OFFSETS))
        self._assert_iii(_criterion_iii(phases), f"e2e-willy, {len(WILLY_SEEDS)} semillas juntas")


def _rule12_violations(bridge):
    """Regla #12 op por op sobre la traza del puente: el job_free del job viejo de un actor no puede
    aparecer antes del act_emote_run del siguiente job de ESE actor. Sin siguiente en la traza (finish)
    no hay violacion."""
    violations = []
    free_idx = {}
    start_idx = {}
    for idx, op in enumerate(bridge.ops):
        if op["verb"] == "job_free" and op["job"] in bridge.emote_jobs and op["job"] not in free_idx:
            free_idx[op["job"]] = idx
        if op["verb"] == "act_emote_run" and op["job"]:
            start_idx.setdefault(op["job"], idx)
    by_actor = collections.defaultdict(list)
    for s in bridge.starts:
        by_actor[s["actor"]].append(s)
    for actor, starts in by_actor.items():
        starts = sorted(starts, key=lambda s: s["issued"])
        for prev, nxt in zip(starts, starts[1:]):
            fi = free_idx.get(prev["job"])
            si = start_idx.get(nxt["job"])
            if fi is not None and si is not None and fi < si:
                violations.append({
                    "actor": actor, "old_job": prev["job"], "next_job": nxt["job"],
                    "free_op_idx": fi, "start_op_idx": si,
                    "free_issued": bridge.ops[fi]["issued"], "start_issued": bridge.ops[si]["issued"],
                })
    return violations


class Rule12TraceTests(unittest.TestCase):
    def test_e2e_trace_free_after_next_start_per_actor(self):
        bridge, result = _run_e2e(lambda: CONST_200_MS)
        self.assertFalse(result.get("fatal"))
        violations = _rule12_violations(bridge)
        self.assertEqual(violations, [],
                         f"regla #12: job_free antes del act_emote_run del siguiente del mismo actor: "
                         f"{violations[:3]}")


def _sweep_is_red(sweep):
    """Rojo agregado del barrido: solapes, cadencias, pool (iii), releases != 1 o regla #12."""
    if sweep["overlaps"] > 0:
        return True
    diff = _pool_diff(sweep)
    if diff is not None and diff > POOL_LATENCY_CAP_S:
        return True
    if any(p["a"]["bad_releases"] for p in sweep["phases"]):
        return True
    if any(p["rule12"] for p in sweep["phases"]):
        return True
    return any(not (4000.0 <= g * 1000.0 <= 6000.0)
               for p in sweep["phases"] for g in p["a"]["gaps"])


class ControlOldPolicyTests(unittest.TestCase):
    # Ronda 5 (§3 del encargo): a 200 ms ningun criterio estructural ni el pool de
    # latencia separa nuevo de viejo (ver tabla en NOTES); el control rojo se mantiene
    # donde si discrimina: willy, por regla #12 y por pool (iii) > 1,03 s.
    def test_control_viejo_200_no_discriminante(self):
        sweep = _collect_sweep(lambda: (lambda: CONST_200_MS),
                               guard=1.3, maintain=_legacy_maintain)
        for p in sweep["phases"]:
            self.assertFalse(p["result"].get("fatal"))
        self.assertGreater(sweep["pair_in_zone"], 0)
        rule12 = sum(len(p["rule12"]) for p in sweep["phases"])
        cad_bad = sum(1 for p in sweep["phases"] for g in p["a"]["gaps"]
                      if not (4000.0 <= g * 1000.0 <= 6000.0))
        rel_bad = sum(len(p["a"]["bad_releases"]) for p in sweep["phases"])
        self.assertEqual(
            (sweep["overlaps"], cad_bad, rel_bad, rule12), (0, 0, 0, 0),
            f"control viejo a 200 ms deberia ser no discriminante en estructura: "
            f"overlaps={sweep['overlaps']} cad_bad={cad_bad} rel_bad={rel_bad} rule12={rule12}")
        self.assertFalse(
            _sweep_is_red(sweep),
            f"control viejo a 200 ms no debe forzarse a rojo: "
            f"overlaps={sweep['overlaps']} pool_diff={_pool_diff(sweep)} rule12={rule12}")

    def test_control_viejo_willy_rojo_por_regla12_y_pool(self):
        lat = json.loads(WILLY_LAT.read_text(encoding="utf-8"))

        def make_draw():
            rng = random.Random(20261130)
            return lambda: rng.choice(lat)

        sweep = _collect_sweep(make_draw, guard=1.3, maintain=_legacy_maintain)
        for p in sweep["phases"]:
            self.assertFalse(p["result"].get("fatal"))
        self.assertGreater(sweep["pair_in_zone"], 0)
        rule12 = sum(len(p["rule12"]) for p in sweep["phases"])
        self.assertGreater(rule12, 0,
                           f"control viejo willy deberia violar regla #12: rule12={rule12}")
        diff = _pool_diff(sweep)
        self.assertIsNotNone(diff)
        self.assertGreater(
            diff, POOL_LATENCY_CAP_S,
            f"control viejo willy deberia superar el pool (iii): diff={diff*1000:.0f} ms")
        self.assertTrue(
            _sweep_is_red(sweep),
            f"control 8c82bc3 willy deberia dar ROJO agregado: "
            f"overlaps={sweep['overlaps']} pool_diff={diff} rule12={rule12}")


class MutantTests(unittest.TestCase):
    def test_m_guarda_corta_solapa(self):
        sweep = _collect_sweep(lambda: (lambda: CONST_200_MS), guard=0.15)
        self.assertTrue(_sweep_is_red(sweep),
                        f"M-guarda-corta deberia dar ROJO agregado: overlaps={sweep['overlaps']} "
                        f"pool_diff={_pool_diff(sweep)}")

    def test_m_pase_07_solapa(self):
        sweep = _collect_sweep(lambda: (lambda: CONST_200_MS),
                               guard=0.7, maintain=_legacy_maintain)
        self.assertTrue(_sweep_is_red(sweep),
                        f"M-pase-07 deberia dar ROJO agregado: overlaps={sweep['overlaps']} "
                        f"pool_diff={_pool_diff(sweep)}")

    def test_m_fuga_never_flushes(self):
        def never_flush(self, deadline=None):
            return None

        # control en verde (una fase basta para el contraste de releases)
        bridge2, result2 = _run_e2e(lambda: CONST_200_MS)
        self.assertFalse(result2.get("fatal"))
        ok, detail = _check_release(_analyze(bridge2))
        self.assertTrue(ok, f"control sin mutante deberia liberar exactamente una vez: {detail}")
        with mock.patch.object(r._ActorDriver, "_flush_frees", never_flush):
            sweep = _collect_sweep(lambda: (lambda: CONST_200_MS))
        self.assertTrue(any(p["a"]["bad_releases"] for p in sweep["phases"]),
                        "M-fuga deberia dar ROJO en el barrido (releases != 1)")

    def test_m_doble_emits_twice(self):
        def double_flush(self, deadline=None):
            if self._frees and self._fits(deadline):
                r._free_job(self.ctx, self._frees[0])

        with mock.patch.object(r._ActorDriver, "_flush_frees", double_flush):
            sweep = _collect_sweep(lambda: (lambda: CONST_200_MS))
        self.assertTrue(any(p["a"]["bad_releases"] for p in sweep["phases"]),
                        "M-doble deberia dar ROJO en el barrido (releases != 1)")


if __name__ == "__main__":
    unittest.main()
