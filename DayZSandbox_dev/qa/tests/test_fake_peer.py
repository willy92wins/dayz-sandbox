"""Peer falso: orden P5, rafaga sin bloquear el frame y el contador de fallos."""

import math
import os
import queue
import socket
import statistics
import threading
import time
import unittest
from unittest import mock

import fake_peer
from bridge_qa import full_args
from fake_peer import Peer


def _peer():
    peer = Peer("unused", "server", 9, 60, None)
    peer.inst = "aa" * 16
    peer.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    return peer


def _op(op_id, inst, issued_ms=0, ttl_ms=5000):
    return {
        "args": full_args({}),
        "inst": inst,
        "issued_ms": issued_ms,
        "op_id": op_id,
        "ttl_ms": ttl_ms,
        "verb": "srv_read",
    }


class _VirtualClock:
    """Reloj virtual para ``_frame_loop``: ``sleep`` avanza el tiempo."""

    def __init__(self, peer, limit=0.5):
        self.peer = peer
        self.t = 0.0
        self.limit = limit

    def perf_counter(self):
        return self.t

    def monotonic(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds
        if self.t > self.limit:
            self.peer.alive = False


class _QuantizedClock:
    """Reloj de prueba como el de Windows: ``perf_counter`` fino y ``monotonic`` a saltos de 15,625 ms."""

    TICK = 0.015625

    def __init__(self, peer, phase=0.0, limit=100.0):
        self.peer = peer
        self.t = 0.0
        self.phase = float(phase)
        self.limit = limit

    def perf_counter(self):
        return self.t

    def monotonic(self):
        return math.floor((self.phase + self.t) / self.TICK) * self.TICK

    def sleep(self, seconds):
        self.t += seconds
        if self.t > self.limit:
            self.peer.alive = False


class FakePeerTests(unittest.TestCase):
    def tearDown(self):
        if getattr(self, "peer", None) is not None:
            self.peer.alive = False
            self.peer.udp.close()

    def test_sol10_repeat_checks_instance_and_ttl_before_cache(self):
        self.peer = _peer()
        bucket = []
        self.peer.cache["again"] = {
            "dup": False,
            "op_id": "again",
            "read": {"has": ["frame"]},
            "reason": "",
            "status": "done",
        }
        self.peer._start_op(_op("again", "zz" * 16), 0, 0, bucket)
        self.assertEqual(bucket[0]["status"], "rejected")
        self.assertEqual(bucket[0]["reason"], "stale_instance")
        bucket.clear()
        self.peer._start_op(_op("again", self.peer.inst, issued_ms=0, ttl_ms=1), 50, 0, bucket)
        self.assertEqual(bucket[0]["reason"], "expired")

    def test_sol10_same_op_twice_in_one_batch_is_a_duplicate(self):
        self.peer = _peer()
        self.peer.frame = 3
        bucket = []
        done = threading.Event()
        op = _op("new", self.peer.inst, issued_ms=0, ttl_ms=5000)
        self.peer.inbox.put(([op, dict(op)], 0, bucket, done))
        self.peer._pump()
        self.peer.frame += 1
        self.peer._pump()
        self.peer.frame += 1
        self.peer._pump()
        self.assertTrue(done.is_set())
        self.assertEqual([row["status"] for row in bucket], ["done", "done"])
        self.assertIs(bucket[0]["dup"], False)
        self.assertIs(bucket[1]["dup"], True)

    def test_sol13_burst_does_not_stall_frames(self):
        self.peer = _peer()
        sink = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sink.bind(("127.0.0.1", 0))
        self.peer.rpc_port = sink.getsockname()[1]
        self.addCleanup(sink.close)
        thread = threading.Thread(target=self.peer._frame_loop, daemon=True)
        thread.start()
        bucket = []
        done = threading.Event()
        op = _op("burst", self.peer.inst, ttl_ms=60000)
        op["verb"] = "rpc_burst"
        op["args"] = full_args(
            {
                "client_inst": "cc" * 16,
                "count": 40,
                "interval_ms": 300,
                "pos": [7200, 360, 7200],
                "seq0": 1000,
                "ypr": [90, 0, 0],
            }
        )
        self.peer.inbox.put(([op], 0, bucket, done))
        time.sleep(0.2)
        start = self.peer.frame
        time.sleep(1.0)
        rate = self.peer.frame - start
        self.assertGreater(rate, 10)
        self.assertFalse(done.is_set())
        self.peer.alive = False
        thread.join(timeout=2)

    def _loop_frames(self, slow_at=None):
        """Corre ``_frame_loop`` en este hilo con reloj virtual y apunta los dt."""
        peer = _peer()
        self.addCleanup(peer.udp.close)
        clock = _VirtualClock(peer)
        dts = []

        def pump():
            if slow_at is not None and peer.frame == slow_at:
                clock.t += 0.08

        peer._apply = lambda: None
        peer._drain_rpc = lambda: None
        peer._pump = pump
        peer._step_extensions_and_jobs = lambda dt_s: dts.append(dt_s)
        with mock.patch.object(fake_peer, "time", clock):
            peer._frame_loop()
        return peer, dts

    def test_fixed_step_holds_dt_and_does_not_skip_frames(self):
        prev = os.environ.get("DSBX_FAKE_PEER_FIXED_STEP")
        try:
            os.environ["DSBX_FAKE_PEER_FIXED_STEP"] = "1"
            peer_fixed, dts_fixed = self._loop_frames(slow_at=10)
            peer_clean, dts_clean = self._loop_frames()
            os.environ.pop("DSBX_FAKE_PEER_FIXED_STEP", None)
            peer_real, dts_real = self._loop_frames(slow_at=10)
        finally:
            if prev is None:
                os.environ.pop("DSBX_FAKE_PEER_FIXED_STEP", None)
            else:
                os.environ["DSBX_FAKE_PEER_FIXED_STEP"] = prev

        for dt in dts_fixed:
            self.assertEqual(dt, 1.0 / 60.0)
        for dt in dts_clean:
            self.assertEqual(dt, 1.0 / 60.0)
        self.assertEqual(peer_fixed.frame, peer_clean.frame)
        self.assertGreaterEqual(len(dts_real), 11)
        self.assertGreaterEqual(dts_real[10], 0.08 - 1e-9)
        self.assertLess(peer_real.frame, peer_fixed.frame)

    def test_frame_clock_fills_a_host_pause_without_gaps_or_stale_orders(self):
        """Una pausa de 80 ms deja huecos de mas de dos frames en el reloj real y ninguno con el reloj por frames."""
        def ticks(on):
            peer = _peer()
            self.addCleanup(peer.udp.close)
            clock = _VirtualClock(peer)
            peer.t0 = clock.monotonic()
            rows, pumped = [], []

            def step(_dt):
                rows.append(peer.local_ms())
                if peer.frame == 10:
                    clock.t += 0.08

            peer._apply = peer._drain_rpc = lambda: None
            peer._pump = lambda: pumped.append(peer.local_ms() - (clock.monotonic() - peer.t0) * 1000.0)
            peer._step_extensions_and_jobs = step
            with mock.patch.dict(os.environ, {"DSBX_FAKE_PEER_FRAME_CLOCK": "1" if on else ""}), \
                    mock.patch.object(fake_peer, "time", clock):
                peer._frame_loop()
            return [b - a for a, b in zip(rows, rows[1:])], pumped

        gaps, pumped = ticks(True)
        self.assertLess(max(gaps), 2000.0 / 60.0)
        self.assertGreaterEqual(min(gaps), 0.0)
        self.assertTrue(pumped)
        self.assertGreater(min(pumped), -1.0, "se atendio una orden con el tick atrasado")
        self.assertGreater(max(ticks(False)[0]), 79.0)

    def test_only_page_reads_are_served_between_frames(self):
        peer = self.peer = _peer()
        self.assertFalse(peer._only_page_reads_waiting())
        for verb, expected in (("job_read", True), ("take_clock_ping", False)):
            peer.inbox = queue.Queue()
            peer.inbox.put(([dict(_op("A", peer.inst), verb=verb)], 0, [], threading.Event()))
            self.assertEqual(peer._only_page_reads_waiting(), expected, verb)

    def _batch(self, ops, ttl_b):
        fog_before = self.peer.fog
        bucket = []
        done = threading.Event()
        clock = {"t": 1_000.0}

        def mono():
            return clock["t"]

        burst = _op("A", self.peer.inst, issued_ms=0, ttl_ms=5000)
        burst["verb"] = "rpc_burst"
        burst["args"] = full_args(
            {"count": 5, "interval_ms": 50, "pos": [1, 2, 3], "seq0": 1, "ypr": [0, 0, 0], "client_inst": "cc" * 16}
        )
        other = _op("B", self.peer.inst, issued_ms=0, ttl_ms=ttl_b)
        other["verb"] = "ambient_set"
        other["args"] = full_args({"fog": 0.4})
        self.peer.frame = 0
        with mock.patch("fake_peer.time.monotonic", mono):
            self.peer.inbox.put(([burst, other], 0, bucket, done))
            for _ in range(40):
                self.peer._pump()
                self.peer.frame += 1
                clock["t"] += 1.0 / 60.0
                if done.is_set():
                    break
        self.assertTrue(done.is_set())
        return bucket, fog_before

    def test_sol20_batch_reception_starts_the_ttl_clock(self):
        self.peer = _peer()
        bucket, fog_before = self._batch(None, 50)
        second = bucket[1]
        self.assertEqual(second["status"], "rejected")
        self.assertEqual(second["reason"], "expired")
        self.assertEqual(self.peer.fog, fog_before)
        self.peer.cache.clear()
        self.peer.jobs.clear()
        self.peer.burst = None
        self.peer._batch = None
        bucket, _fog = self._batch(None, 5000)
        self.assertEqual(bucket[1]["status"], "done")

    def test_sol21_burst_count_zero_sends_nothing(self):
        self.peer = _peer()
        sink = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sink.bind(("127.0.0.1", 0))
        sink.settimeout(0.05)
        self.peer.rpc_port = sink.getsockname()[1]
        self.addCleanup(sink.close)
        bucket = []
        done = threading.Event()
        op = _op("zero", self.peer.inst, ttl_ms=5000)
        op["verb"] = "rpc_burst"
        op["args"] = full_args({"count": 0, "interval_ms": 50, "client_inst": "cc" * 16})
        self.peer.inbox.put(([op], 0, bucket, done))
        self.peer._pump()
        self.peer.frame += 1
        self.peer._pump()
        self.assertTrue(done.is_set())
        self.assertEqual(bucket[0]["status"], "done")
        with self.assertRaises(socket.timeout):
            sink.recvfrom(2048)

    def _run_quantized(self, phase_ms, pause_ms=0.0, pause_frame=10, frames=900, page_reads=False):
        """Corre ``_frame_loop`` con ``perf_counter`` fino y ``monotonic`` cuantizado a 15,625 ms."""
        peer = _peer()
        self.addCleanup(peer.udp.close)
        clock = _QuantizedClock(peer, phase=phase_ms / 1000.0)
        peer.t0 = clock.monotonic()
        stats = {}
        step_locals = []
        series = []
        between = []

        def apply():
            stats[peer.frame] = {"drain": 0, "pump": 0}
            if peer.frame >= frames:
                peer.alive = False

        def drain():
            stats[peer.frame]["drain"] += 1

        def pump():
            stats[peer.frame]["pump"] += 1
            if page_reads:
                between.append(peer.local_ms())
                series.append(peer.local_ms())

        def step(_dt):
            now_ms = peer.local_ms()
            step_locals.append(now_ms)
            series.append(now_ms)
            if pause_ms and peer.frame == pause_frame:
                clock.t += pause_ms / 1000.0

        peer._apply = apply
        peer._drain_rpc = drain
        peer._pump = pump
        peer._step_extensions_and_jobs = step
        if page_reads:
            op = _op("page", peer.inst, ttl_ms=60000)
            op["verb"] = "job_read"
            peer.inbox.put(([op], 0, [], threading.Event()))
        with mock.patch.dict(os.environ, {"DSBX_FAKE_PEER_FRAME_CLOCK": "1"}), \
                mock.patch.object(fake_peer, "time", clock):
            peer._frame_loop()
        return stats, step_locals, series, between

    def test_frame_clock_does_not_skip_frames_with_a_quantized_monotonic(self):
        """Cualquier fase del tick de 15,625 ms: los 900 frames llaman a _drain_rpc y _pump."""
        for phase_ms in range(16):
            stats, _step, _series, _between = self._run_quantized(phase_ms, frames=900)
            self.assertEqual(sorted(stats), list(range(1, 901)), "phase %d ms" % phase_ms)
            skipped = [
                (frame, row["drain"], row["pump"])
                for frame, row in sorted(stats.items())
                if row["drain"] != 1 or row["pump"] != 1
            ]
            self.assertEqual(
                skipped, [],
                "phase %d ms: %d frames sin _drain_rpc/_pump (%s)" % (phase_ms, len(skipped), skipped[:7]),
            )

    def test_frame_clock_fills_a_real_pause_with_a_quantized_monotonic(self):
        """Pausa real de 60/80 ms con monotonic cuantizado: ningun hueco de local_ms supera dos medianas."""
        for pause_ms in (60.0, 80.0):
            for phase_ms in (0, 5, 9, 12, 15):
                _stats, step_locals, _series, _between = self._run_quantized(
                    phase_ms, pause_ms=pause_ms, pause_frame=10, frames=60
                )
                gaps = [b - a for a, b in zip(step_locals, step_locals[1:])]
                self.assertTrue(gaps)
                med = statistics.median(gaps)
                self.assertGreaterEqual(min(gaps), 0.0, "pause %s phase %d" % (pause_ms, phase_ms))
                self.assertLessEqual(
                    max(gaps), 2.0 * med,
                    "pause %s phase %d: hueco %.1f ms > 2*med %.1f ms" % (pause_ms, phase_ms, max(gaps), 2.0 * med),
                )

    def test_frame_clock_local_ms_never_goes_backwards_with_a_quantized_monotonic(self):
        """local_ms() es monotono no decreciente en cada frame y entre frames con job_read esperando."""
        for phase_ms in range(16):
            _stats, _step, series, between = self._run_quantized(phase_ms, frames=120, page_reads=True)
            self.assertTrue(between, "phase %d: la ruta entre frames no se ejecuto" % phase_ms)
            for i, (a, b) in enumerate(zip(series, series[1:])):
                self.assertGreaterEqual(
                    b, a - 1e-6,
                    "phase %d: local_ms retrocede %.3f ms en la muestra %d (%.3f -> %.3f)" % (
                        phase_ms, a - b, i, a, b),
                )
