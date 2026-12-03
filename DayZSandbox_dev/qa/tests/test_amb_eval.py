"""Pruebas unitarias del oráculo de ambiente (B7, `qa/amb_eval.py`).

Solo biblioteca estándar (`unittest`). Todas las evidencias sintéticas se construyen
en directorios temporales con valores esperados escritos a mano (sin usar funciones
auxiliares de `amb_eval.py` para fabricar expectativas).
"""

from __future__ import annotations

import copy
import hashlib
import json
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from typing import Any

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import amb_eval  # noqa: E402


# ---------------------------------------------------------------------------
# Utilidades de fixtures sintéticas (valores esperados escritos a mano)
# ---------------------------------------------------------------------------

CLIENT_PID = 4242
GIT_HEAD = "a" * 40
PBO_SHA = "b" * 64


def _make_png(rgb: tuple[int, int, int]) -> bytes:
    """PNG 1x1 válido con color RGB distinto por captura (stdlib)."""

    def _chunk(ctype: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(ctype + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + ctype + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    scanline = bytes([0, rgb[0], rgb[1], rgb[2]])
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(scanline)) + _chunk(b"IEND", b"")


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    path.write_text(text, encoding="utf-8", newline="\n")


def _make_api_env(
    env: dict[str, Any],
    asked: dict[str, Any],
    op_id: str,
    verb: str,
    match: bool,
    diffs: list[str],
) -> dict[str, Any]:
    return {
        "ok": True,
        "env": copy.deepcopy(env),
        "age_ms": 15,
        "asked": copy.deepcopy(asked),
        "match": match,
        "diffs": list(diffs),
        "last": {"op_id": op_id, "verb": verb, "status": "done", "reason": None},
        "in_flight": None,
    }


def _build_valid_run(run_dir: Path) -> None:
    """Escribe una corrida sintética completa que pasa los 8 criterios a 1x."""
    _write_json(
        run_dir / "manifest.json",
        {
            "schema": "dsbx-amb-evidence/1",
            "git_head": GIT_HEAD,
            "git_dirty": False,
            "build": "diag",
            "dayz_version": "1.30.164200",
            "map": "chernarusplus",
            "pbo_sha256": PBO_SHA,
            "mods": {"server": "@DayZSandbox", "client": "@DayZSandbox"},
            "server_time_acceleration": 1.0,
            "server_night_time_acceleration": 1.0,
            "client_pid": CLIENT_PID,
            "started_utc": "2026-12-03T10:00:00Z",
            "t0_ms": 0.0,
        },
    )

    # 1) doc_dia: día despejado sin nieve (12:00 -> 12:01 -> 12:05)
    dia_asked = {
        "f2": 1,
        "e_date": [2026, 6, 15, 12, 0],
        "e_over_m": 50,
        "e_fog_m": 0,
        "e_rain_m": 0,
        "e_wind_mmps": 2000,
        "e_snow_m": -1,
    }
    dia_e0 = {"date": [2026, 6, 15, 12, 0], "over_m": 50, "fog_m": 0, "rain_m": 0, "wind_mmps": 2000, "snow_m": 0, "frozen": 1}
    dia_e60 = {"date": [2026, 6, 15, 12, 1], "over_m": 50, "fog_m": 0, "rain_m": 0, "wind_mmps": 2000, "snow_m": 0, "frozen": 1}
    dia_e300 = {"date": [2026, 6, 15, 12, 5], "over_m": 50, "fog_m": 0, "rain_m": 0, "wind_mmps": 2000, "snow_m": 0, "frozen": 1}
    _write_json(
        run_dir / "doc_dia.json",
        {
            "doc": {
                "schema": "dsbx.scene/1",
                "doc_id": "d-amb-dia",
                "name": "Dia despejado",
                "map": "chernarusplus",
                "ambiente": {"fecha": "2026-06-15", "hora": "12:00", "nubes": 0.05, "niebla": 0.0, "lluvia": 0.0, "viento": 2.0},
            },
            "apply_op": {"t_req_ms": 10000.0, "t_result_ms": 10100.0, "op_id": "rd-1", "verb": "env.apply", "status": "done", "reason": None, "read": {"env": dia_e0}},
            "readings": {
                "0": {"t_req_ms": 10000.0, "t_result_ms": 10100.0, "op_id": "rd-1", "verb": "env.apply", "status": "done", "reason": None, "read": {"env": dia_e0}, "api_env": _make_api_env(dia_e0, dia_asked, "rd-1", "env.apply", True, [])},
                "60": {"t_req_ms": 70000.0, "t_result_ms": 70100.0, "op_id": "rd-2", "verb": "env.read", "status": "done", "reason": None, "read": {"env": dia_e60}, "api_env": _make_api_env(dia_e60, dia_asked, "rd-2", "env.read", True, [])},
                "300": {"t_req_ms": 310000.0, "t_result_ms": 310100.0, "op_id": "rd-3", "verb": "env.read", "status": "done", "reason": None, "read": {"env": dia_e300}, "api_env": _make_api_env(dia_e300, dia_asked, "rd-3", "env.read", True, [])},
            },
        },
    )

    # 2) doc_nieve: amanecer nublado con viento 8 m/s y nieve 0,8 (07:30 -> 07:31 -> 07:35)
    nieve_asked = {
        "f2": 1,
        "e_date": [2026, 12, 21, 7, 30],
        "e_over_m": 800,
        "e_fog_m": 150,
        "e_rain_m": 0,
        "e_wind_mmps": 8000,
        "e_snow_m": 800,
    }
    nieve_e0 = {"date": [2026, 12, 21, 7, 30], "over_m": 800, "fog_m": 150, "rain_m": 0, "wind_mmps": 8000, "snow_m": 800, "frozen": 1}
    nieve_e60 = {"date": [2026, 12, 21, 7, 31], "over_m": 800, "fog_m": 150, "rain_m": 0, "wind_mmps": 8000, "snow_m": 800, "frozen": 1}
    nieve_e300 = {"date": [2026, 12, 21, 7, 35], "over_m": 800, "fog_m": 150, "rain_m": 0, "wind_mmps": 8000, "snow_m": 800, "frozen": 1}
    _write_json(
        run_dir / "doc_nieve.json",
        {
            "doc": {
                "schema": "dsbx.scene/1",
                "doc_id": "d-amb-nieve",
                "name": "Amanecer con nieve",
                "map": "chernarusplus",
                "ambiente": {"fecha": "2026-12-21", "hora": "07:30", "nubes": 0.8, "niebla": 0.15, "lluvia": 0.0, "viento": 8.0, "nieve": 0.8},
            },
            "apply_op": {"t_req_ms": 320000.0, "t_result_ms": 320100.0, "op_id": "rd-4", "verb": "env.apply", "status": "done", "reason": None, "read": {"env": nieve_e0}},
            "readings": {
                "0": {"t_req_ms": 320000.0, "t_result_ms": 320100.0, "op_id": "rd-4", "verb": "env.apply", "status": "done", "reason": None, "read": {"env": nieve_e0}, "api_env": _make_api_env(nieve_e0, nieve_asked, "rd-4", "env.apply", True, [])},
                "60": {"t_req_ms": 380000.0, "t_result_ms": 380100.0, "op_id": "rd-5", "verb": "env.read", "status": "done", "reason": None, "read": {"env": nieve_e60}, "api_env": _make_api_env(nieve_e60, nieve_asked, "rd-5", "env.read", True, [])},
                "300": {"t_req_ms": 620000.0, "t_result_ms": 620100.0, "op_id": "rd-6", "verb": "env.read", "status": "done", "reason": None, "read": {"env": nieve_e300}, "api_env": _make_api_env(nieve_e300, nieve_asked, "rd-6", "env.read", True, [])},
            },
        },
    )

    # 3) neg_sin_nieve: doc sin clave nieve tras nieve 0,8 -> snow_m sigue en 800
    sinnieve_asked = {
        "f2": 1,
        "e_date": [2026, 6, 15, 14, 0],
        "e_over_m": 100,
        "e_fog_m": 0,
        "e_rain_m": 0,
        "e_wind_mmps": 2000,
        "e_snow_m": -1,
    }
    sinnieve_env = {"date": [2026, 6, 15, 14, 0], "over_m": 100, "fog_m": 0, "rain_m": 0, "wind_mmps": 2000, "snow_m": 800, "frozen": 1}
    _write_json(
        run_dir / "neg_sin_nieve.json",
        {
            "prereq_read": {"t_req_ms": 625000.0, "t_result_ms": 625050.0, "op_id": "rd-7", "verb": "env.read", "status": "done", "reason": None, "read": {"env": nieve_e300}},
            "doc": {
                "schema": "dsbx.scene/1",
                "doc_id": "d-amb-sinnieve",
                "name": "Sin nieve",
                "map": "chernarusplus",
                "ambiente": {"fecha": "2026-06-15", "hora": "14:00", "nubes": 0.1, "niebla": 0.0, "lluvia": 0.0, "viento": 2.0},
            },
            "apply_op": {"t_req_ms": 626000.0, "t_result_ms": 626080.0, "op_id": "rd-8", "verb": "env.apply", "status": "done", "reason": None, "read": {"env": sinnieve_env}},
            "after_read": {"t_req_ms": 627000.0, "t_result_ms": 627060.0, "op_id": "rd-9", "verb": "env.read", "status": "done", "reason": None, "read": {"env": sinnieve_env}},
            "api_env": _make_api_env(sinnieve_env, sinnieve_asked, "rd-9", "env.read", True, []),
        },
    )

    # 4) doc_noche: noche con lluvia 0,5 y cruce de medianoche (23:58 -> 23:59 -> 00:03)
    noche_asked = {
        "f2": 1,
        "e_date": [2026, 9, 14, 23, 58],
        "e_over_m": 850,
        "e_fog_m": 200,
        "e_rain_m": 500,
        "e_wind_mmps": 4000,
        "e_snow_m": 0,
    }
    noche_e0 = {"date": [2026, 9, 14, 23, 58], "over_m": 850, "fog_m": 200, "rain_m": 500, "wind_mmps": 4000, "snow_m": 0, "frozen": 1}
    noche_e60 = {"date": [2026, 9, 14, 23, 59], "over_m": 850, "fog_m": 200, "rain_m": 500, "wind_mmps": 4000, "snow_m": 0, "frozen": 1}
    noche_e300 = {"date": [2026, 9, 15, 0, 3], "over_m": 850, "fog_m": 200, "rain_m": 500, "wind_mmps": 4000, "snow_m": 0, "frozen": 1}
    _write_json(
        run_dir / "doc_noche.json",
        {
            "doc": {
                "schema": "dsbx.scene/1",
                "doc_id": "d-amb-noche",
                "name": "Noche lluviosa",
                "map": "chernarusplus",
                "ambiente": {"fecha": "2026-09-14", "hora": "23:58", "nubes": 0.85, "niebla": 0.2, "lluvia": 0.5, "viento": 4.0, "nieve": 0.0},
            },
            "apply_op": {"t_req_ms": 640000.0, "t_result_ms": 640100.0, "op_id": "rd-10", "verb": "env.apply", "status": "done", "reason": None, "read": {"env": noche_e0}},
            "readings": {
                "0": {"t_req_ms": 640000.0, "t_result_ms": 640100.0, "op_id": "rd-10", "verb": "env.apply", "status": "done", "reason": None, "read": {"env": noche_e0}, "api_env": _make_api_env(noche_e0, noche_asked, "rd-10", "env.apply", True, [])},
                "60": {"t_req_ms": 700000.0, "t_result_ms": 700100.0, "op_id": "rd-11", "verb": "env.read", "status": "done", "reason": None, "read": {"env": noche_e60}, "api_env": _make_api_env(noche_e60, noche_asked, "rd-11", "env.read", True, [])},
                "300": {"t_req_ms": 940000.0, "t_result_ms": 940100.0, "op_id": "rd-12", "verb": "env.read", "status": "done", "reason": None, "read": {"env": noche_e300}, "api_env": _make_api_env(noche_e300, noche_asked, "rd-12", "env.read", True, [])},
            },
        },
    )

    # 5) neg_bad_args: mes 13 rechazado sin cambios
    _write_jsonl(
        run_dir / "neg_bad_args.jsonl",
        [
            {
                "before_read": {"t_req_ms": 950000.0, "t_result_ms": 950050.0, "op_id": "rd-13", "verb": "env.read", "status": "done", "reason": None, "read": {"env": noche_e300}},
                "attempt_op": {
                    "t_req_ms": 951000.0,
                    "t_result_ms": 951060.0,
                    "op_id": "rd-14",
                    "verb": "env.apply",
                    "args": {"f2": 1, "e_date": [2026, 13, 15, 0, 3], "e_over_m": 100, "e_fog_m": 0, "e_rain_m": 0, "e_wind_mmps": 1000, "e_snow_m": 500},
                    "status": "rejected",
                    "reason": "bad_args",
                    "read": {},
                },
                "after_read": {"t_req_ms": 952000.0, "t_result_ms": 952050.0, "op_id": "rd-15", "verb": "env.read", "status": "done", "reason": None, "read": {"env": noche_e300}},
            }
        ],
    )

    # 6) capturas: 3 PNG distintos del PID del cliente dentro de cada ventana
    cap_dir = run_dir / "captures"
    cap_dir.mkdir(parents=True, exist_ok=True)
    imgs = {
        "doc_dia": (_make_png((200, 220, 255)), "d-amb-dia", 20000.0),
        "doc_nieve": (_make_png((235, 240, 250)), "d-amb-nieve", 340000.0),
        "doc_noche": (_make_png((15, 20, 45)), "d-amb-noche", 660000.0),
    }
    cap_index: dict[str, Any] = {}
    for dk, (raw, doc_id, t_ms) in imgs.items():
        img_path = cap_dir / f"{dk}.png"
        img_path.write_bytes(raw)
        cap_index[dk] = {
            "doc_id": doc_id,
            "path": f"captures/{dk}.png",
            "t_ms": t_ms,
            "window_pid": CLIENT_PID,
            "window_title": "DayZ",
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
    _write_json(run_dir / "captures.json", cap_index)


# ---------------------------------------------------------------------------
# Tests por criterio y casos de ruptura
# ---------------------------------------------------------------------------


class TestAmbEvalBase(unittest.TestCase):
    def _make_run(self) -> Path:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name)
        _build_valid_run(root)
        return root

    def _mutate_json(self, path: Path, fn) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        fn(data)
        _write_json(path, data)


class TestBaselineAndManifest(TestAmbEvalBase):
    def test_baseline_all_pass(self) -> None:
        root = self._make_run()
        res = amb_eval.evaluate(root)
        self.assertEqual(res["schema"], "dsbx-amb-verdict/1")
        self.assertEqual(res["verdict"], "PASA", res)
        self.assertEqual(res["exit_code"], 0)
        for cid in amb_eval.CRITERIA_ORDER:
            self.assertEqual(res["criteria"][cid]["verdict"], "PASA", cid)
        # El informe declara explícitamente que el contenido visual lo revisa una persona
        self.assertTrue(res["human_review"]["required"])
        self.assertIn("NO juzga", res["human_review"]["note"])
        self.assertIs(res["criteria"]["capturas"]["metrics"]["visual_content_verified"], False)
        self.assertIs(res["criteria"]["capturas"]["metrics"]["requires_human_review"], True)

    def test_baseline_passes_with_4x_server_acceleration(self) -> None:
        root = self._make_run()
        self._mutate_json(root / "manifest.json", lambda m: m.update({"server_time_acceleration": 4.0}))

        # A 4x: +4 min a los 60 s y +20 min a los 300 s; el juez conserva el veredicto de hora del apply (match=True, diffs=[])
        def _upd_doc(d: dict[str, Any], dt60: list[int], dt300: list[int]) -> None:
            for rk, dt in (("60", dt60), ("300", dt300)):
                d["readings"][rk]["read"]["env"]["date"] = dt
                d["readings"][rk]["api_env"]["env"]["date"] = dt
                d["readings"][rk]["api_env"]["match"] = True
                d["readings"][rk]["api_env"]["diffs"] = []

        self._mutate_json(root / "doc_dia.json", lambda d: _upd_doc(d, [2026, 6, 15, 12, 4], [2026, 6, 15, 12, 20]))
        self._mutate_json(root / "doc_nieve.json", lambda d: _upd_doc(d, [2026, 12, 21, 7, 34], [2026, 12, 21, 7, 50]))
        self._mutate_json(root / "doc_noche.json", lambda d: _upd_doc(d, [2026, 9, 15, 0, 2], [2026, 9, 15, 0, 18]))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "PASA", res)
        self.assertEqual(res["criteria"]["reloj"]["metrics"]["doc_dia"]["metrics"]["measured_accel"], 4.0)

    def test_manifest_git_dirty_inconcluso(self) -> None:
        root = self._make_run()
        self._mutate_json(root / "manifest.json", lambda m: m.update({"git_dirty": True}))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["exit_code"], 2)
        for cid in amb_eval.CRITERIA_ORDER:
            self.assertEqual(res["criteria"][cid]["verdict"], "INCONCLUSO")
            self.assertEqual(res["criteria"][cid]["reason"], "git_dirty")

    def test_manifest_non_diag_inconcluso(self) -> None:
        root = self._make_run()
        self._mutate_json(root / "manifest.json", lambda m: m.update({"build": "retail"}))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["doc_dia"]["reason"], "manifest_build_no_diag")

    def test_manifest_missing_inconcluso(self) -> None:
        root = self._make_run()
        (root / "manifest.json").unlink()
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["doc_dia"]["reason"], "manifest_ausente")


class TestDocCriteria(TestAmbEvalBase):
    def test_rain_returns_to_zero_at_300s_fails_doc_noche(self) -> None:
        root = self._make_run()

        def _break(d: dict[str, Any]) -> None:
            r300 = d["readings"]["300"]
            r300["read"]["env"]["rain_m"] = 0
            r300["api_env"]["env"]["rain_m"] = 0
            r300["api_env"]["match"] = False
            r300["api_env"]["diffs"] = ["lluvia"]

        self._mutate_json(root / "doc_noche.json", _break)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["exit_code"], 1)
        self.assertEqual(res["criteria"]["doc_noche"]["verdict"], "FALLA")
        self.assertIn("lluvia", res["criteria"]["doc_noche"]["reason"])
        # El juez dijo la verdad sobre el fallo -> juez sigue en PASA
        self.assertEqual(res["criteria"]["juez"]["verdict"], "PASA")
        self.assertEqual(res["criteria"]["doc_dia"]["verdict"], "PASA")
        self.assertEqual(res["criteria"]["doc_nieve"]["verdict"], "PASA")

    def test_frozen_zero_fails_doc_dia(self) -> None:
        root = self._make_run()

        def _break(d: dict[str, Any]) -> None:
            d["readings"]["60"]["read"]["env"]["frozen"] = 0
            d["readings"]["60"]["api_env"]["env"]["frozen"] = 0

        self._mutate_json(root / "doc_dia.json", _break)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["doc_dia"]["verdict"], "FALLA")
        self.assertIn("frozen", res["criteria"]["doc_dia"]["reason"])

    def test_wind_and_snow_tolerances_boundary_pass_and_fail(self) -> None:
        # Borde exacto: viento ±100 mm/s y nieve ±10 -> PASA
        root = self._make_run()

        def _edge_ok(d: dict[str, Any]) -> None:
            r60 = d["readings"]["60"]
            r60["read"]["env"]["wind_mmps"] = 8100
            r60["read"]["env"]["snow_m"] = 790
            r60["api_env"]["env"]["wind_mmps"] = 8100
            r60["api_env"]["env"]["snow_m"] = 790

        self._mutate_json(root / "doc_nieve.json", _edge_ok)
        self.assertEqual(amb_eval.evaluate(root)["verdict"], "PASA")

        # +101 mm/s en viento -> FALLA
        def _edge_fail(d: dict[str, Any]) -> None:
            r60 = d["readings"]["60"]
            r60["read"]["env"]["wind_mmps"] = 8101
            r60["api_env"]["env"]["wind_mmps"] = 8101
            r60["api_env"]["match"] = False
            r60["api_env"]["diffs"] = ["viento"]

        self._mutate_json(root / "doc_nieve.json", _edge_fail)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["doc_nieve"]["verdict"], "FALLA")
        self.assertIn("viento", res["criteria"]["doc_nieve"]["reason"])
        self.assertEqual(res["criteria"]["juez"]["verdict"], "PASA")

    def test_missing_60s_reading_is_inconcluso_never_pasa(self) -> None:
        root = self._make_run()
        self._mutate_json(root / "doc_dia.json", lambda d: d["readings"].pop("60"))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "INCONCLUSO")
        self.assertEqual(res["exit_code"], 2)
        self.assertEqual(res["criteria"]["doc_dia"]["verdict"], "INCONCLUSO")
        self.assertIn("lectura_ausente:60", res["criteria"]["doc_dia"]["reason"])
        self.assertEqual(res["criteria"]["reloj"]["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["juez"]["verdict"], "INCONCLUSO")

    def test_missing_60s_does_not_mask_proven_failure_at_300s(self) -> None:
        root = self._make_run()

        def _break(d: dict[str, Any]) -> None:
            d["readings"].pop("60")
            d["readings"]["300"]["read"]["env"]["rain_m"] = 0
            d["readings"]["300"]["api_env"]["env"]["rain_m"] = 0
            d["readings"]["300"]["api_env"]["match"] = False
            d["readings"]["300"]["api_env"]["diffs"] = ["lluvia"]

        self._mutate_json(root / "doc_noche.json", _break)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["doc_noche"]["verdict"], "FALLA")
        self.assertEqual(res["verdict"], "FALLA")

    def test_reading_outside_time_window_is_inconcluso(self) -> None:
        root = self._make_run()

        def _early_300(d: dict[str, Any]) -> None:
            # Lectura "300" tomada a los 120 s (reloj +2 min) -> fuera de ventana [295, 310]
            r300 = d["readings"]["300"]
            r300["t_req_ms"] = 130000.0
            r300["t_result_ms"] = 130100.0
            r300["read"]["env"]["date"] = [2026, 6, 15, 12, 2]
            r300["api_env"]["env"]["date"] = [2026, 6, 15, 12, 2]

        self._mutate_json(root / "doc_dia.json", _early_300)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["doc_dia"]["verdict"], "INCONCLUSO")
        self.assertIn("lectura_fuera_de_ventana:300", res["criteria"]["doc_dia"]["reason"])

    def test_expected_values_come_from_document_not_backend_asked(self) -> None:
        root = self._make_run()

        def _tamper_asked_and_game(d: dict[str, Any]) -> None:
            # El documento pide nubes=0.05 (50), pero el backend guardó asked=500 y el juego leyó 500
            for rk in ("0", "60", "300"):
                d["readings"][rk]["read"]["env"]["over_m"] = 500
                d["readings"][rk]["api_env"]["env"]["over_m"] = 500
                d["readings"][rk]["api_env"]["asked"]["e_over_m"] = 500

        self._mutate_json(root / "doc_dia.json", _tamper_asked_and_game)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["doc_dia"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["juez"]["verdict"], "FALLA")
        self.assertIn("api_env_asked_distinto_del_doc", res["criteria"]["juez"]["reason"])

    def test_doc_profile_antitautology_inconcluso(self) -> None:
        root = self._make_run()
        self._mutate_json(root / "doc_nieve.json", lambda d: d["doc"]["ambiente"].update({"nieve": 0.2}))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["doc_nieve"]["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["doc_nieve"]["reason"], "perfil_doc_nieve_nieve")


class TestReloj(TestAmbEvalBase):
    def test_reloj_stopped_fails(self) -> None:
        root = self._make_run()

        def _freeze_clock(d: dict[str, Any]) -> None:
            for rk in ("60", "300"):
                d["readings"][rk]["read"]["env"]["date"] = [2026, 6, 15, 12, 0]
                d["readings"][rk]["api_env"]["env"]["date"] = [2026, 6, 15, 12, 0]
                d["readings"][rk]["api_env"]["match"] = True
                d["readings"][rk]["api_env"]["diffs"] = []

        self._mutate_json(root / "doc_dia.json", _freeze_clock)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["reloj"]["verdict"], "FALLA")
        self.assertIn("reloj_parado", res["criteria"]["reloj"]["reason"])
        self.assertEqual(res["criteria"]["doc_dia"]["verdict"], "FALLA")

    def test_reloj_goes_backwards_fails(self) -> None:
        root = self._make_run()

        def _backwards(d: dict[str, Any]) -> None:
            d["readings"]["60"]["read"]["env"]["date"] = [2026, 6, 15, 11, 59]
            d["readings"]["60"]["api_env"]["env"]["date"] = [2026, 6, 15, 11, 59]

        self._mutate_json(root / "doc_dia.json", _backwards)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["reloj"]["verdict"], "FALLA")
        self.assertIn("reloj_retrocede", res["criteria"]["reloj"]["reason"])

    def test_reloj_wrong_speed_fails(self) -> None:
        root = self._make_run()

        def _too_fast(d: dict[str, Any]) -> None:
            d["readings"]["60"]["read"]["env"]["date"] = [2026, 6, 15, 12, 4]
            d["readings"]["60"]["api_env"]["env"]["date"] = [2026, 6, 15, 12, 4]
            d["readings"]["300"]["read"]["env"]["date"] = [2026, 6, 15, 12, 20]
            d["readings"]["300"]["api_env"]["env"]["date"] = [2026, 6, 15, 12, 20]

        self._mutate_json(root / "doc_dia.json", _too_fast)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["reloj"]["verdict"], "FALLA")
        self.assertIn("reloj_fuera_de_ritmo", res["criteria"]["reloj"]["reason"])


class TestJuez(TestAmbEvalBase):
    def test_juez_match_true_when_reading_out_of_tolerance_fails(self) -> None:
        root = self._make_run()

        def _lie_rain(d: dict[str, Any]) -> None:
            r0 = d["readings"]["0"]
            r0["read"]["env"]["rain_m"] = 450
            r0["api_env"]["env"]["rain_m"] = 450
            # El juez miente: devuelve match=True, diffs=[] pese a lluvia desviada en -50
            r0["api_env"]["match"] = True
            r0["api_env"]["diffs"] = []

        self._mutate_json(root / "doc_noche.json", _lie_rain)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["juez"]["verdict"], "FALLA")
        self.assertIn("juez_no_coincide", res["criteria"]["juez"]["reason"])
        self.assertEqual(res["criteria"]["doc_noche"]["verdict"], "FALLA")

    def test_juez_old_rule_hora_diff_at_300s_fails(self) -> None:
        root = self._make_run()

        def _old_backend_300(d: dict[str, Any]) -> None:
            # Regla vieja: el reloj avanzó +5 min a los 300 s y el backend marca diffs=["hora"]
            d["readings"]["300"]["api_env"]["match"] = False
            d["readings"]["300"]["api_env"]["diffs"] = ["hora"]

        self._mutate_json(root / "doc_dia.json", _old_backend_300)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["exit_code"], 1)
        self.assertEqual(res["criteria"]["juez"]["verdict"], "FALLA")
        self.assertIn("juez_no_coincide", res["criteria"]["juez"]["reason"])
        m300 = res["criteria"]["juez"]["metrics"]["doc_dia:300"]["metrics"]
        self.assertIs(m300["exp_match"], True)
        self.assertEqual(m300["exp_diffs"], [])
        for cid in amb_eval.CRITERIA_ORDER:
            if cid != "juez":
                self.assertEqual(res["criteria"][cid]["verdict"], "PASA", cid)

    def test_juez_bad_hour_on_apply_persists_hora_across_all_three_readings(self) -> None:
        root = self._make_run()

        def _bad_apply_hour_honest_judge(d: dict[str, Any]) -> None:
            # El apply pidió 12:00 pero devolvió 12:05 (fuera de ±1 min); reloj avanza 12:05 -> 12:06 -> 12:10
            dates = {"0": [2026, 6, 15, 12, 5], "60": [2026, 6, 15, 12, 6], "300": [2026, 6, 15, 12, 10]}
            d["apply_op"]["read"]["env"]["date"] = dates["0"]
            for rk, dt in dates.items():
                d["readings"][rk]["read"]["env"]["date"] = dt
                d["readings"][rk]["api_env"]["env"]["date"] = dt
                d["readings"][rk]["api_env"]["match"] = False
                d["readings"][rk]["api_env"]["diffs"] = ["hora"]

        self._mutate_json(root / "doc_dia.json", _bad_apply_hour_honest_judge)
        res = amb_eval.evaluate(root)
        # El juez dijo la verdad conservando "hora" en las tres lecturas -> juez PASA; doc_dia y reloj FALLA
        self.assertEqual(res["criteria"]["juez"]["verdict"], "PASA", res["criteria"]["juez"])
        self.assertEqual(res["criteria"]["doc_dia"]["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["reloj"]["verdict"], "FALLA")
        self.assertEqual(res["verdict"], "FALLA")

        # Si el backend borra "hora" en una lectura posterior (incluso si la fecha leída cuadrara), juez FALLA
        def _drop_hora_at_300(d: dict[str, Any]) -> None:
            d["readings"]["300"]["read"]["env"]["date"] = [2026, 6, 15, 12, 0]
            d["readings"]["300"]["api_env"]["env"]["date"] = [2026, 6, 15, 12, 0]
            d["readings"]["300"]["api_env"]["match"] = True
            d["readings"]["300"]["api_env"]["diffs"] = []

        self._mutate_json(root / "doc_dia.json", _drop_hora_at_300)
        res2 = amb_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["juez"]["verdict"], "FALLA")
        self.assertIn("juez_no_coincide", res2["criteria"]["juez"]["reason"])
        m300 = res2["criteria"]["juez"]["metrics"]["doc_dia:300"]["metrics"]
        self.assertIs(m300["exp_match"], False)
        self.assertEqual(m300["exp_diffs"], ["hora"])

    def test_juez_bad_hour_on_apply_combines_with_weather_diff_later(self) -> None:
        root = self._make_run()

        def _bad_hour_and_later_clouds(d: dict[str, Any]) -> None:
            dates = {"0": [2026, 6, 15, 12, 5], "60": [2026, 6, 15, 12, 6], "300": [2026, 6, 15, 12, 10]}
            d["apply_op"]["read"]["env"]["date"] = dates["0"]
            for rk, dt in dates.items():
                d["readings"][rk]["read"]["env"]["date"] = dt
                d["readings"][rk]["api_env"]["env"]["date"] = dt
                d["readings"][rk]["api_env"]["match"] = False
                d["readings"][rk]["api_env"]["diffs"] = ["hora"]
            d["readings"]["300"]["read"]["env"]["over_m"] = 500
            d["readings"]["300"]["api_env"]["env"]["over_m"] = 500
            d["readings"]["300"]["api_env"]["diffs"] = ["hora", "nubes"]

        self._mutate_json(root / "doc_dia.json", _bad_hour_and_later_clouds)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["juez"]["verdict"], "PASA", res["criteria"]["juez"])

        # Si el backend solo reporta ["nubes"] y olvida "hora" del apply -> juez FALLA
        self._mutate_json(
            root / "doc_dia.json",
            lambda d: d["readings"]["300"]["api_env"].update({"diffs": ["nubes"]}),
        )
        res2 = amb_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["juez"]["verdict"], "FALLA")
        self.assertIn("juez_no_coincide", res2["criteria"]["juez"]["reason"])

    def test_juez_neg_sin_nieve_preserves_apply_hour_verdict(self) -> None:
        root = self._make_run()

        def _bad_neg_apply_hour(d: dict[str, Any]) -> None:
            d["apply_op"]["read"]["env"]["date"] = [2026, 6, 15, 14, 5]
            d["after_read"]["read"]["env"]["date"] = [2026, 6, 15, 14, 0]
            d["api_env"]["env"]["date"] = [2026, 6, 15, 14, 0]
            d["api_env"]["match"] = False
            d["api_env"]["diffs"] = ["hora"]

        self._mutate_json(root / "neg_sin_nieve.json", _bad_neg_apply_hour)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["juez"]["verdict"], "PASA", res["criteria"]["juez"])
        self.assertEqual(res["criteria"]["neg_sin_nieve"]["verdict"], "FALLA")

        self._mutate_json(
            root / "neg_sin_nieve.json",
            lambda d: d["api_env"].update({"match": True, "diffs": []}),
        )
        res2 = amb_eval.evaluate(root)
        self.assertEqual(res2["criteria"]["juez"]["verdict"], "FALLA")
        self.assertIn("neg_sin_nieve:juez_no_coincide", res2["criteria"]["juez"]["reason"])

    def test_juez_missing_api_env_inconcluso(self) -> None:
        root = self._make_run()
        self._mutate_json(root / "doc_nieve.json", lambda d: d["readings"]["60"].pop("api_env"))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["juez"]["verdict"], "INCONCLUSO")
        self.assertEqual(res["verdict"], "INCONCLUSO")


class TestNegatives(TestAmbEvalBase):
    def test_neg_sin_nieve_snow_touched_fails(self) -> None:
        root = self._make_run()

        def _touch_snow(d: dict[str, Any]) -> None:
            d["apply_op"]["read"]["env"]["snow_m"] = 0
            d["after_read"]["read"]["env"]["snow_m"] = 0
            d["api_env"]["env"]["snow_m"] = 0

        self._mutate_json(root / "neg_sin_nieve.json", _touch_snow)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["neg_sin_nieve"]["verdict"], "FALLA")
        self.assertIn("nieve_tocada", res["criteria"]["neg_sin_nieve"]["reason"])
        for cid in amb_eval.CRITERIA_ORDER:
            if cid != "neg_sin_nieve":
                self.assertEqual(res["criteria"][cid]["verdict"], "PASA", cid)

    def test_neg_sin_nieve_prereq_without_800_inconcluso(self) -> None:
        root = self._make_run()
        self._mutate_json(root / "neg_sin_nieve.json", lambda d: d["prereq_read"]["read"]["env"].update({"snow_m": 0}))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["neg_sin_nieve"]["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["neg_sin_nieve"]["reason"], "neg_sin_nieve_prereq_sin_nieve_800")

    def test_neg_sin_nieve_doc_has_nieve_inconcluso(self) -> None:
        root = self._make_run()
        self._mutate_json(root / "neg_sin_nieve.json", lambda d: d["doc"]["ambiente"].update({"nieve": 0.8}))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["neg_sin_nieve"]["verdict"], "INCONCLUSO")
        self.assertEqual(res["criteria"]["neg_sin_nieve"]["reason"], "neg_sin_nieve_doc_trae_nieve")

    def test_neg_bad_args_changes_value_fails(self) -> None:
        root = self._make_run()
        rows = [json.loads(line) for line in (root / "neg_bad_args.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        rows[0]["after_read"]["read"]["env"]["over_m"] = 100
        _write_jsonl(root / "neg_bad_args.jsonl", rows)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["neg_bad_args"]["verdict"], "FALLA")
        self.assertIn("estado_cambiado_tras_bad_args", res["criteria"]["neg_bad_args"]["reason"])
        for cid in amb_eval.CRITERIA_ORDER:
            if cid != "neg_bad_args":
                self.assertEqual(res["criteria"][cid]["verdict"], "PASA", cid)

    def test_neg_bad_args_accepted_done_fails(self) -> None:
        root = self._make_run()
        rows = [json.loads(line) for line in (root / "neg_bad_args.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        rows[0]["attempt_op"]["status"] = "done"
        rows[0]["attempt_op"]["reason"] = None
        _write_jsonl(root / "neg_bad_args.jsonl", rows)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["neg_bad_args"]["verdict"], "FALLA")
        self.assertIn("rechazo_bad_args_incorrecto", res["criteria"]["neg_bad_args"]["reason"])

    def test_neg_bad_args_valid_args_inconcluso(self) -> None:
        root = self._make_run()
        rows = [json.loads(line) for line in (root / "neg_bad_args.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        rows[0]["attempt_op"]["args"]["e_date"] = [2026, 9, 15, 0, 3]
        _write_jsonl(root / "neg_bad_args.jsonl", rows)
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["neg_bad_args"]["verdict"], "INCONCLUSO")
        self.assertIn("args_no_invalidos", res["criteria"]["neg_bad_args"]["reason"])


class TestCapturas(TestAmbEvalBase):
    def test_captura_repetida_fails(self) -> None:
        root = self._make_run()
        # Copiar los bytes exactos de doc_dia.png a doc_nieve.png y actualizar sha256 declarado
        dup_bytes = (root / "captures" / "doc_dia.png").read_bytes()
        (root / "captures" / "doc_nieve.png").write_bytes(dup_bytes)
        self._mutate_json(
            root / "captures.json",
            lambda c: c["doc_nieve"].update({"sha256": hashlib.sha256(dup_bytes).hexdigest()}),
        )
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["capturas"]["verdict"], "FALLA")
        self.assertIn("captura_repetida", res["criteria"]["capturas"]["reason"])
        for cid in amb_eval.CRITERIA_ORDER:
            if cid != "capturas":
                self.assertEqual(res["criteria"][cid]["verdict"], "PASA", cid)

    def test_captura_otro_pid_fails(self) -> None:
        root = self._make_run()
        self._mutate_json(root / "captures.json", lambda c: c["doc_noche"].update({"window_pid": 99999}))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["verdict"], "FALLA")
        self.assertEqual(res["criteria"]["capturas"]["verdict"], "FALLA")
        self.assertIn("captura_pid_distinto", res["criteria"]["capturas"]["reason"])
        for cid in amb_eval.CRITERIA_ORDER:
            if cid != "capturas":
                self.assertEqual(res["criteria"][cid]["verdict"], "PASA", cid)

    def test_captura_fuera_de_ventana_ambiente_fails(self) -> None:
        root = self._make_run()
        # Captura de doc_dia hecha cuando ya está aplicado doc_nieve
        self._mutate_json(root / "captures.json", lambda c: c["doc_dia"].update({"t_ms": 350000.0}))
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["capturas"]["verdict"], "FALLA")
        self.assertIn("captura_despues_de_ventana", res["criteria"]["capturas"]["reason"])

    def test_captura_archivo_ausente_inconcluso(self) -> None:
        root = self._make_run()
        (root / "captures" / "doc_nieve.png").unlink()
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["capturas"]["verdict"], "INCONCLUSO")
        self.assertIn("captura_archivo_ausente", res["criteria"]["capturas"]["reason"])

    def test_captura_formato_corrupto_inconcluso(self) -> None:
        root = self._make_run()
        bad = b"esto no es una imagen"
        (root / "captures" / "doc_noche.png").write_bytes(bad)
        self._mutate_json(
            root / "captures.json",
            lambda c: c["doc_noche"].update({"sha256": hashlib.sha256(bad).hexdigest()}),
        )
        res = amb_eval.evaluate(root)
        self.assertEqual(res["criteria"]["capturas"]["verdict"], "INCONCLUSO")
        self.assertIn("captura_formato_invalido", res["criteria"]["capturas"]["reason"])


class TestWireHelpersAndCli(TestAmbEvalBase):
    def test_valid_env_read_rejects_bool_and_out_of_range(self) -> None:
        good = {"env": {"date": [2026, 12, 21, 7, 30], "over_m": 800, "fog_m": 150, "rain_m": 0, "wind_mmps": 6000, "snow_m": 700, "frozen": 1}}
        self.assertTrue(amb_eval.valid_env_read(good))
        bad_bool = copy.deepcopy(good)
        bad_bool["env"]["frozen"] = True
        self.assertFalse(amb_eval.valid_env_read(bad_bool))
        bad_wind = copy.deepcopy(good)
        bad_wind["env"]["wind_mmps"] = 100001
        self.assertFalse(amb_eval.valid_env_read(bad_wind))

    def test_cli_writes_verdict_file(self) -> None:
        root = self._make_run()
        out_file = root / "verdict.json"
        rc = amb_eval.main([str(root), "--out", str(out_file)])
        self.assertEqual(rc, 0)
        data = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(data["verdict"], "PASA")


if __name__ == "__main__":
    unittest.main()
