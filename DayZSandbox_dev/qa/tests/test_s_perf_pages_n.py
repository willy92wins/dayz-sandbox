"""S-perf #41: ``pages_n`` malo en la sonda no puede tumbar el runner.

Un solo helper ``_pages_n(payload)`` normaliza ``payload["num"]["pages_n"]`` a un entero >= 1 y nunca
lanza; los cinco lectores del runner (``_snap_all``, ``_record_emote_cycle``, ``_archive_pending`` y los
dos pasos de ``_ActorDriver.maintain``) lo usan. La tabla fija el contrato: ausente, None, 0, negativo,
booleano, no numerico, no finito o fraccionario valen 1; un entero como float (4.0) vale 4.
"""
from __future__ import annotations

import sys
import types
import unittest
from pathlib import Path
from unittest import mock

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

from qa import s_perf_run as r

_MISSING = object()


def _out(payload, status="done"):
    return types.SimpleNamespace(status=status, reason="", op_id="o", payload=payload)


class PagesNTableTests(unittest.TestCase):
    """Contrato de ``_pages_n``: entero >= 1, nunca lanza."""

    def _check(self, payload, expected, label):
        try:
            got = r._pages_n(payload)
        except Exception as exc:  # noqa: BLE001 - el contrato es "nunca lanza"
            self.fail(f"{label}: _pages_n lanzo {type(exc).__name__}: {exc}")
        self.assertIsInstance(got, int, label)
        self.assertGreaterEqual(got, 1, label)
        self.assertEqual(got, expected, label)

    def test_value_table(self):
        cases = [
            ("ausente", _MISSING, 1),
            ("None", None, 1),
            ("cero", 0, 1),
            ("negativo", -3, 1),
            ("negativo float", -1.0, 1),
            ("texto no numerico", "x", 1),
            ("texto vacio", "", 1),
            ("NaN", float("nan"), 1),
            ("infinito", float("inf"), 1),
            ("-infinito", float("-inf"), 1),
            ("True", True, 1),
            ("False", False, 1),
            ("fraccionario", 4.5, 1),
            ("fraccionario negativo", -2.5, 1),
            ("lista", [3], 1),
            ("dict", {"n": 3}, 1),
            ("bytes no numericos", b"x", 1),
            ("objeto", object(), 1),
            ("entero", 4, 4),
            ("entero float", 4.0, 4),
            ("entero float dos", 2.0, 2),
            ("texto entero", "4", 4),
            ("texto entero float", "4.0", 4),
            ("entero enorme no convertible a float", 10 ** 400, 1),
        ]
        for label, value, expected in cases:
            with self.subTest(label):
                payload = {"num": {}} if value is _MISSING else {"num": {"pages_n": value}}
                self._check(payload, expected, label)

    def test_payload_shapes_never_raise(self):
        cases = [
            ("payload None", None, 1),
            ("payload sin num", {}, 1),
            ("num None", {"num": None}, 1),
            ("num lista", {"num": []}, 1),
            ("num texto", {"num": "x"}, 1),
            ("payload lista", [], 1),
            ("payload texto", "x", 1),
            ("payload entero", 3, 1),
        ]
        for label, payload, expected in cases:
            with self.subTest(label):
                self._check(payload, expected, label)


class PagesNSiteTests(unittest.TestCase):
    """Un caso por sitio de uso: un ``pages_n`` malo no lanza y vale 1 pagina."""

    def test_snap_all_bad_pages_n_emits_only_page_zero(self):
        bad = _out({"str": {"state": "done"}, "num": {"pages_n": "x"}, "rows": [{"id": 1}]})
        pages = []
        polled = []

        def fake_snap_page(ctx, step_id, page_n, inject=0, *, fault=None):
            pages.append(page_n)
            return bad

        with mock.patch.object(r, "_snap_page", side_effect=fake_snap_page):
            res = r._snap_all(mock.Mock(), "fixture", poll_cb=polled.append)
        self.assertEqual(pages, [0])
        self.assertEqual(res["pages_n"], 1)
        self.assertEqual(len(res["outcomes"]), 1)
        self.assertEqual(polled, [0])

    def test_record_emote_cycle_bad_pages_n_reads_no_extra_page(self):
        ctx = mock.Mock()
        out = _out({"str": {"state": "done"}, "num": {"pages_n": [1]}, "rows": []})
        with mock.patch.object(r.f03_common, "issue_one") as issue:
            row = r._record_emote_cycle(ctx, "j1", out, "a1")
        self.assertNotIn("error", row)
        self.assertEqual(row["pages_n"], 1)
        issue.assert_not_called()

    def test_archive_pending_bad_pages_n_archives_and_frees_once(self):
        drv = r._ActorDriver(mock.Mock(), "fixture", 2)
        out = _out({"str": {"state": "done"}, "num": {"pages_n": "x"}, "rows": []})
        drv._archive = [{"job": "j1", "actor_id": "a1", "out": out}]
        calls = []
        with mock.patch.object(r, "_record_emote_cycle",
                               side_effect=lambda *a: calls.append(a) or {}), \
                mock.patch.object(r, "_free_job"):
            drv._archive_pending(None)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1:], ("j1", out, "a1"))
        self.assertEqual(drv._archive, [])

    def test_maintain_pending_out_bad_pages_n_closes_terminal(self):
        drv = r._ActorDriver(mock.Mock(), "fixture", 2)
        out = _out({"str": {"state": "done"}, "num": {"pages_n": "x"}})
        drv.emotes = [{"actor_id": "a1", "job": "", "next_poll": 0.0, "next_start": 1e9,
                       "pending_out": out, "pending_seen": 1.0, "pending_free": ""}]
        closed = []
        with mock.patch.object(drv, "_close_terminal",
                               side_effect=lambda *a, **k: closed.append((a, k)) or {}), \
                mock.patch.object(r, "_free_job"):
            drv.maintain(allow_new=True)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0][0][1], out)

    def test_maintain_terminal_bad_pages_n_closes_terminal(self):
        drv = r._ActorDriver(mock.Mock(), "fixture", 2)
        out = _out({"str": {"state": "done"}, "num": {"pages_n": object()}})
        drv.emotes = [{"actor_id": "a1", "job": "j1", "next_poll": 0.0, "next_start": 1e9,
                       "pending_free": ""}]
        closed = []
        with mock.patch.object(r, "_read_job", return_value=out), \
                mock.patch.object(drv, "_close_terminal",
                                  side_effect=lambda *a, **k: closed.append((a, k)) or {}), \
                mock.patch.object(r, "_free_job"):
            drv.maintain(allow_new=True)
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0][0][1], out)


if __name__ == "__main__":
    unittest.main()
