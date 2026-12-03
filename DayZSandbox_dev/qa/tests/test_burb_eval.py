"""Pruebas unitarias del oráculo S-burbuja (`qa/burb_eval.py`).

Solo biblioteca estándar (`unittest`). Cada prueba construye una corrida sintética
en un directorio temporal y comprueba valores calculados a mano.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

QA_DIR = Path(__file__).resolve().parents[1]
DEV_ROOT = QA_DIR.parent
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import burb_eval  # noqa: E402

DISTANCES = (500, 1000, 1500, 2000, 3000, 5000)
P0 = [4500.0, 339.0, 10200.0]
GIT_HEAD = "a" * 40
SHA_PROBE = "b" * 64


def _barrel_net_id(d: int) -> list[int]:
    return [10000 + d, 1]


def _fireplace_net_id(d: int) -> list[int]:
    return [20000 + d, 1]


def _write_json(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8", newline="\n")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    text = "".join(json.dumps(r) + "\n" for r in rows)
    path.write_text(text, encoding="utf-8", newline="\n")


def _build_run(
    run_dir: Path,
    *,
    h0_latencies: dict[int, float | None],
    h1_latencies: dict[int, float | None],
    n2_disappear_ms: float | None = 6000.0,
    include_n2: bool = True,
    n2_cam_pos_m: list[float] | None = None,
    partial_markers: dict[tuple[str, int], tuple[float | None, float | None]] | None = None,
    n1_corrupt: tuple[str, int] | None = None,
    n3_drift: tuple[int, float] | None = None,
    drop_samples: set[tuple[str, int]] | None = None,
    git_dirty: bool = False,
    extra_spectator_calls: list[dict[str, Any]] | None = None,
) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    partial = partial_markers or {}
    dropped = drop_samples or set()

    manifest = {
        "schema": "dsbx-burb-evidence/1",
        "git_head": GIT_HEAD,
        "git_dirty": git_dirty,
        "build": "diag",
        "dayz_version": "1.30.164200",
        "pbo_sha256": {"probe": SHA_PROBE},
        "mods": {"server": "@DayZSandbox_QA_Burb", "client": "@DayZSandbox_QA_Burb"},
        "map": "chernarusplus",
        "network_ranges": {
            "networkRangeClose": None,
            "networkRangeNear": None,
            "networkRangeFar": 1000,
            "networkRangeDistantEffect": 4000,
        },
        "started_utc": "2026-12-03T08:00:00Z",
        "t0_ms": 0.0,
    }
    _write_json(run_dir / "manifest.json", manifest)

    markers = [
        {
            "marker_id": f"m_{d}",
            "d_m": d,
            "pos_m": [P0[0] + float(d), P0[1], P0[2]],
            "barrel_net_id": _barrel_net_id(d),
            "fireplace_net_id": _fireplace_net_id(d),
        }
        for d in DISTANCES
    ]
    deleted_marker = {
        "marker_id": "n1_deleted",
        "d_m": 500,
        "barrel_net_id": [9001, 2],
        "fireplace_net_id": [9002, 2],
        "t_created_ms": 1000.0,
        "t_deleted_ms": 2000.0,
    }
    _write_json(
        run_dir / "setup.json",
        {"p0_m": list(P0), "markers": markers, "deleted_marker": deleted_marker},
    )

    stops: list[dict[str, Any]] = []
    client_rows: list[dict[str, Any]] = []
    spectator_rows: list[dict[str, Any]] = []

    k = 0
    for hyp, lat_map in (("H0", h0_latencies), ("H1", h1_latencies)):
        for d in DISTANCES:
            t_arr = 10000.0 + k * 25000.0
            t_end = t_arr + 20000.0
            sid = f"{hyp}_{d}"
            mid = f"m_{d}"
            cam_pos = [P0[0] + float(d), P0[1] + 30.0, P0[2]]
            stops.append(
                {
                    "stop_id": sid,
                    "hypothesis": hyp,
                    "d_m": d,
                    "marker_id": mid,
                    "cam_pos_m": cam_pos,
                    "t_arrive_ms": t_arr,
                    "t_end_ms": t_end,
                }
            )

            if (hyp, d) in partial:
                b_lat, f_lat = partial[(hyp, d)]
            else:
                b_lat = f_lat = lat_map[d]

            for i in range(81):
                if (sid, i) in dropped:
                    continue
                dt = i * 250.0
                t_ms = t_arr + dt
                n1_barrel = n1_corrupt == (sid, i)
                client_rows.append(
                    {
                        "t_ms": t_ms,
                        "phase": sid,
                        "markers": {
                            mid: {
                                "barrel_net_id": _barrel_net_id(d),
                                "barrel_exists": b_lat is not None and dt >= b_lat,
                                "fireplace_net_id": _fireplace_net_id(d),
                                "fireplace_exists": f_lat is not None and dt >= f_lat,
                            },
                            "n1_deleted": {
                                "barrel_net_id": [9001, 2],
                                "barrel_exists": n1_barrel,
                                "fireplace_net_id": [9002, 2],
                                "fireplace_exists": False,
                            },
                        },
                    }
                )

            if hyp == "H1":
                for j in range(41):
                    spectator_rows.append(
                        {
                            "t_ms": t_arr + j * 500.0,
                            "phase": sid,
                            "pos_m": list(cam_pos),
                        }
                    )
            k += 1

    t_n2_off = 306000.0
    t_n2_end = 337000.0
    h1_5k_cam = [P0[0] + 5000.0, P0[1] + 30.0, P0[2]]
    n2_hold: dict[str, Any] | None = None
    if include_n2:
        n2_hold = {
            "marker_id": "m_5000",
            "cam_pos_m": list(h1_5k_cam if n2_cam_pos_m is None else n2_cam_pos_m),
            "t_stop_spectator_ms": t_n2_off,
            "t_end_ms": t_n2_end,
        }
    _write_json(
        run_dir / "stops.json",
        {
            "stops": stops,
            "n2_hold": n2_hold,
        },
    )

    if include_n2:
        for i in range(125):
            dt = i * 250.0
            still_there = True if n2_disappear_ms is None else dt < n2_disappear_ms
            client_rows.append(
                {
                    "t_ms": t_n2_off + dt,
                    "phase": "n2_hold",
                    "markers": {
                        "m_5000": {
                            "barrel_net_id": _barrel_net_id(5000),
                            "barrel_exists": still_there,
                            "fireplace_net_id": _fireplace_net_id(5000),
                            "fireplace_exists": still_there,
                        }
                    },
                }
            )
    _write_jsonl(run_dir / "client_samples.jsonl", client_rows)

    if extra_spectator_calls:
        spectator_rows.extend(extra_spectator_calls)
        spectator_rows.sort(key=lambda r: float(r["t_ms"]))
    _write_jsonl(run_dir / "spectator_calls.jsonl", spectator_rows)

    body_rows: list[dict[str, Any]] = []
    for m in range(328):
        pos = list(P0)
        if n3_drift is not None and m == n3_drift[0]:
            pos[0] = P0[0] + n3_drift[1]
        body_rows.append({"t_ms": 10000.0 + m * 1000.0, "pos_m": pos})
    _write_jsonl(run_dir / "server_body.jsonl", body_rows)

    return run_dir


class BurbEvalTests(unittest.TestCase):
    def _row(self, report: dict[str, Any], hyp: str, d_m: int) -> dict[str, Any]:
        for row in report["table"]:
            if row["hypothesis"] == hyp and row["d_m"] == d_m:
                return row
        self.fail(f"Fila no encontrada para ({hyp}, {d_m})")

    def test_h0_gana(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1250.0, 5000: 2000.0}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1500.0}
        with tempfile.TemporaryDirectory() as tmp:
            # Con H0 viendo 5 km, el marcador de 5 km sigue presente en n2_hold y N2 queda NO_APLICA.
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n2_disappear_ms=None)
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 0)
        self.assertEqual(res["status"], "GANADOR")
        self.assertEqual(res["winner"], "H0")
        self.assertEqual(res["result_text"], "H0")
        self.assertEqual(res["invalid_reasons"], [])
        self.assertEqual(len(res["table"]), 12)

        # Valores a mano: p95 nearest-rank de [0, 250, 500, 750, 1250, 2000] = 2000.0 ms (<= 2000.0).
        self.assertTrue(res["hypotheses"]["H0"]["all_visible"])
        self.assertEqual(res["hypotheses"]["H0"]["p95_latency_ms"], 2000.0)
        self.assertEqual(res["hypotheses"]["H0"]["p95_latency_s"], 2.0)
        self.assertTrue(res["hypotheses"]["H0"]["meets_criteria"])
        self.assertEqual(res["hypotheses"]["H1"]["p95_latency_ms"], 1500.0)

        row_h0_5k = self._row(res, "H0", 5000)
        self.assertTrue(row_h0_5k["visible"])
        self.assertEqual(row_h0_5k["latency_ms"], 2000.0)
        self.assertEqual(row_h0_5k["latency_s"], 2.0)
        self.assertEqual(row_h0_5k["samples"], 81)

        self.assertEqual(res["negatives"]["N1"]["status"], "PASA")
        self.assertEqual(res["negatives"]["N1"]["metrics"]["samples_checked"], 972)
        self.assertEqual(res["negatives"]["N2"]["status"], "NO_APLICA")
        self.assertEqual(res["negatives"]["N2"]["reason"], "h0_5km_visible")
        self.assertEqual(res["negatives"]["N3"]["status"], "PASA")
        self.assertEqual(res["negatives"]["N3"]["metrics"]["max_drift_m"], 0.0)

    def test_n2_no_aplica_con_h0_ganadora(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1500.0}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1250.0}

        # Caso 1: ventana n2_hold presente con 5 km visible los 31 s -> N2 NO_APLICA y H0 gana.
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n2_disappear_ms=None)
            res = burb_eval.evaluate(run_dir)
            self.assertEqual(res["exit_code"], 0)
            self.assertEqual(res["status"], "GANADOR")
            self.assertEqual(res["winner"], "H0")
            self.assertEqual(res["invalid_reasons"], [])
            self.assertEqual(res["negatives"]["N2"]["status"], "NO_APLICA")
            self.assertEqual(res["negatives"]["N2"]["reason"], "h0_5km_visible")
            self.assertTrue(res["negatives"]["N2"]["metrics"]["n2_window_present"])

        # Caso 2: ventana n2_hold omitida (null) cuando H0 ya ve 5 km -> N2 NO_APLICA y H0 gana.
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, include_n2=False)
            res = burb_eval.evaluate(run_dir)
            self.assertEqual(res["exit_code"], 0)
            self.assertEqual(res["status"], "GANADOR")
            self.assertEqual(res["winner"], "H0")
            self.assertEqual(res["invalid_reasons"], [])
            self.assertEqual(res["negatives"]["N2"]["status"], "NO_APLICA")
            self.assertEqual(res["negatives"]["N2"]["reason"], "h0_5km_visible")
            self.assertFalse(res["negatives"]["N2"]["metrics"]["n2_window_present"])

    def test_h1_gana(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1 = {500: 0.0, 1000: 500.0, 1500: 1000.0, 2000: 1500.0, 3000: 2250.0, 5000: 3000.0}
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n2_disappear_ms=12500.0)
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 0)
        self.assertEqual(res["status"], "GANADOR")
        self.assertEqual(res["winner"], "H1")
        self.assertEqual(res["result_text"], "H1")
        self.assertFalse(res["hypotheses"]["H0"]["all_visible"])
        self.assertIsNone(res["hypotheses"]["H0"]["p95_latency_ms"])
        self.assertTrue(res["hypotheses"]["H1"]["all_visible"])
        # Valores a mano: p95 de [0, 500, 1000, 1500, 2250, 3000] = 3000.0 ms (<= 3000.0).
        self.assertEqual(res["hypotheses"]["H1"]["p95_latency_ms"], 3000.0)
        self.assertEqual(res["hypotheses"]["H1"]["p95_latency_s"], 3.0)
        self.assertFalse(self._row(res, "H0", 1500)["visible"])
        self.assertIsNone(self._row(res, "H0", 1500)["latency_ms"])
        self.assertTrue(self._row(res, "H1", 5000)["visible"])
        self.assertEqual(self._row(res, "H1", 5000)["latency_ms"], 3000.0)
        self.assertEqual(res["negatives"]["N2"]["status"], "PASA")
        self.assertEqual(res["negatives"]["N2"]["metrics"]["disappear_ms"], 12500.0)
        self.assertEqual(res["negatives"]["N2"]["metrics"]["cam_drift_m"], 0.0)

    def test_n2_bien_camara_quieta_desaparece_en_30s(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1250.0}
        with tempfile.TemporaryDirectory() as tmp:
            # Límite exacto: cámara quieta en 5 km, desaparece justo a los 30000.0 ms (<= 30 s).
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n2_disappear_ms=30000.0)
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 0)
        self.assertEqual(res["status"], "GANADOR")
        self.assertEqual(res["winner"], "H1")
        self.assertEqual(res["negatives"]["N2"]["status"], "PASA")
        self.assertEqual(res["negatives"]["N2"]["metrics"]["disappear_ms"], 30000.0)
        self.assertEqual(res["negatives"]["N2"]["metrics"]["disappear_s"], 30.0)
        self.assertEqual(res["negatives"]["N2"]["metrics"]["cam_drift_m"], 0.0)

    def test_ninguna_gana(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n2_disappear_ms=0.0)
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 1)
        self.assertEqual(res["status"], "NINGUNA")
        self.assertIsNone(res["winner"])
        self.assertEqual(res["result_text"], "ninguna de H0 y H1")
        self.assertEqual(res["invalid_reasons"], [])
        self.assertEqual(res["negatives"]["N1"]["status"], "PASA")
        self.assertEqual(res["negatives"]["N2"]["status"], "PASA")
        self.assertEqual(res["negatives"]["N2"]["metrics"]["disappear_ms"], 0.0)
        self.assertTrue(res["negatives"]["N2"]["metrics"]["already_absent_from_h1"])
        self.assertEqual(res["negatives"]["N3"]["status"], "PASA")

    def test_n1_roto_marcador_borrado_existe(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1250.0}
        with tempfile.TemporaryDirectory() as tmp:
            # Parada H1_1000 (k=7): t_arrive = 185000.0; muestra i=10 -> t_ms = 187500.0.
            run_dir = _build_run(
                Path(tmp),
                h0_latencies=h0,
                h1_latencies=h1,
                n1_corrupt=("H1_1000", 10),
            )
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 2)
        self.assertEqual(res["status"], "INVALIDO")
        self.assertIsNone(res["winner"])
        self.assertEqual(res["negatives"]["N1"]["status"], "FALLA")
        self.assertEqual(res["negatives"]["N1"]["reason"], "n1_marcador_borrado_existe")
        self.assertEqual(res["negatives"]["N1"]["metrics"]["stop_id"], "H1_1000")
        self.assertEqual(res["negatives"]["N1"]["metrics"]["t_ms"], 187500.0)
        self.assertTrue(res["negatives"]["N1"]["metrics"]["barrel_exists"])
        self.assertEqual(res["negatives"]["N2"]["status"], "PASA")
        self.assertEqual(res["negatives"]["N3"]["status"], "PASA")

    def test_n2_roto_5km_no_desaparece_en_30s(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1250.0}
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n2_disappear_ms=None)
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 2)
        self.assertEqual(res["status"], "INVALIDO")
        self.assertIsNone(res["winner"])
        self.assertEqual(res["negatives"]["N2"]["status"], "FALLA")
        self.assertEqual(res["negatives"]["N2"]["reason"], "n2_no_desaparece_en_30s")
        self.assertEqual(res["negatives"]["N2"]["metrics"]["window_ms"], 31000.0)

    def test_n2_roto_desaparece_tarde_30_25s(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1250.0}
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n2_disappear_ms=30250.0)
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 2)
        self.assertEqual(res["status"], "INVALIDO")
        self.assertEqual(res["negatives"]["N2"]["status"], "FALLA")
        self.assertEqual(res["negatives"]["N2"]["reason"], "n2_desaparicion_tardia")
        self.assertEqual(res["negatives"]["N2"]["metrics"]["disappear_ms"], 30250.0)

    def test_n2_roto_camara_movida_o_ventana_ausente(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1250.0}

        # Cámara soltada/vuelta a P0 durante n2_hold -> invalida N2.
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(
                Path(tmp),
                h0_latencies=h0,
                h1_latencies=h1,
                n2_disappear_ms=5000.0,
                n2_cam_pos_m=list(P0),
            )
            res = burb_eval.evaluate(run_dir)
            self.assertEqual(res["exit_code"], 2)
            self.assertEqual(res["status"], "INVALIDO")
            self.assertEqual(res["negatives"]["N2"]["status"], "INVALIDO")
            self.assertEqual(res["negatives"]["N2"]["reason"], "n2_camara_movida")

        # Ventana n2_hold omitida cuando H0 no ve 5 km -> invalida N2.
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, include_n2=False)
            res = burb_eval.evaluate(run_dir)
            self.assertEqual(res["exit_code"], 2)
            self.assertEqual(res["status"], "INVALIDO")
            self.assertEqual(res["negatives"]["N2"]["status"], "INVALIDO")
            self.assertEqual(res["negatives"]["N2"]["reason"], "n2_ventana_ausente")

    def test_n3_roto_cuerpo_se_mueve_0_6m(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1250.0}
        with tempfile.TemporaryDirectory() as tmp:
            # Muestra m=100 -> t_ms = 10000.0 + 100*1000.0 = 110000.0; deriva = 0.6 m (> 0.5 m).
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n3_drift=(100, 0.6))
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 2)
        self.assertEqual(res["status"], "INVALIDO")
        self.assertIsNone(res["winner"])
        self.assertEqual(res["negatives"]["N3"]["status"], "FALLA")
        self.assertEqual(res["negatives"]["N3"]["reason"], "n3_cuerpo_se_movio")
        self.assertAlmostEqual(res["negatives"]["N3"]["metrics"]["max_drift_m"], 0.6, places=9)
        self.assertEqual(res["negatives"]["N3"]["metrics"]["t_ms"], 110000.0)

    def test_latencia_p95_justo_por_encima_de_cota_h1(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        # p95 nearest-rank = 3250.0 ms = 3.25 s, justo por encima de 3.0 s.
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 1000.0, 3000: 1500.0, 5000: 3250.0}
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n2_disappear_ms=5000.0)
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 1)
        self.assertEqual(res["status"], "NINGUNA")
        self.assertIsNone(res["winner"])
        self.assertTrue(res["hypotheses"]["H1"]["all_visible"])
        self.assertEqual(res["hypotheses"]["H1"]["p95_latency_ms"], 3250.0)
        self.assertEqual(res["hypotheses"]["H1"]["p95_latency_s"], 3.25)
        self.assertFalse(res["hypotheses"]["H1"]["meets_criteria"])

    def test_latencia_p95_justo_por_encima_de_cota_h0(self) -> None:
        # Zona gris de §4: H0 tiene los 6 visibles pero p95 = 2250.0 ms (entre 2 y 3 s).
        # H1 exige que en H0 algún marcador no sea visible, así que queda NINGUNA y lo nombra.
        h0 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 2250.0}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1000.0}
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, n2_disappear_ms=None)
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 1)
        self.assertEqual(res["status"], "NINGUNA")
        self.assertIsNone(res["winner"])
        self.assertEqual(
            res["result_text"],
            "ninguna de H0 y H1 (zona gris: H0 visible con p95 entre 2 y 3 s)",
        )
        self.assertEqual(res["result_text"], burb_eval.RESULT_TEXT_GREY_ZONE)
        self.assertTrue(res["hypotheses"]["H0"]["all_visible"])
        self.assertEqual(res["hypotheses"]["H0"]["p95_latency_ms"], 2250.0)
        self.assertFalse(res["hypotheses"]["H0"]["meets_criteria"])
        self.assertEqual(res["negatives"]["N2"]["status"], "NO_APLICA")

        # Si H0 es visible pero con p95 > 3 s (fuera de la zona gris 2-3 s), vuelve al texto estándar.
        h0_slow = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 3250.0}
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0_slow, h1_latencies=h1, n2_disappear_ms=None)
            res_slow = burb_eval.evaluate(run_dir)

        self.assertEqual(res_slow["exit_code"], 1)
        self.assertEqual(res_slow["status"], "NINGUNA")
        self.assertEqual(res_slow["result_text"], "ninguna de H0 y H1")
        self.assertEqual(res_slow["negatives"]["N2"]["status"], "NO_APLICA")

    def test_setup_net_id_duplicado_invalida_sonda(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 500.0, 3000: 750.0, 5000: 1000.0}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 500.0, 3000: 750.0, 5000: 1000.0}

        # Id de red repetido entre m_500 (hoguera) y m_1500 (barril).
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1)
            setup_path = run_dir / "setup.json"
            setup_data = json.loads(setup_path.read_text(encoding="utf-8"))
            setup_data["markers"][2]["barrel_net_id"] = list(
                setup_data["markers"][0]["fireplace_net_id"]
            )
            _write_json(setup_path, setup_data)
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 2)
        self.assertEqual(res["status"], "INVALIDO")
        self.assertIsNone(res["winner"])
        self.assertEqual(res["invalid_reasons"], ["setup_net_id_duplicado:m_1500"])

        # Id de red repetido entre un marcador normal y el marcador borrado N1.
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1)
            setup_path = run_dir / "setup.json"
            setup_data = json.loads(setup_path.read_text(encoding="utf-8"))
            setup_data["deleted_marker"]["barrel_net_id"] = list(
                setup_data["markers"][0]["barrel_net_id"]
            )
            _write_json(setup_path, setup_data)
            res_del = burb_eval.evaluate(run_dir)

        self.assertEqual(res_del["exit_code"], 2)
        self.assertEqual(res_del["status"], "INVALIDO")
        self.assertEqual(res_del["invalid_reasons"], ["setup_deleted_net_id_duplicado"])

    def test_hueco_de_muestreo_invalida_sonda(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 500.0, 3000: 750.0, 5000: 1000.0}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 500.0, 3000: 750.0, 5000: 1000.0}
        with tempfile.TemporaryDirectory() as tmp:
            # Quitar 3 muestras seguidas (i=20,21,22) en H0_2000 -> hueco de 4*250 = 1000.0 ms (> 600 ms).
            run_dir = _build_run(
                Path(tmp),
                h0_latencies=h0,
                h1_latencies=h1,
                drop_samples={("H0_2000", 20), ("H0_2000", 21), ("H0_2000", 22)},
            )
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 2)
        self.assertEqual(res["status"], "INVALIDO")
        self.assertIsNone(res["winner"])
        self.assertIn("stop_hueco_muestreo:H0_2000:hueco_interior:1000.0ms", res["invalid_reasons"])
        self.assertEqual(self._row(res, "H0", 2000)["samples"], 78)

    def test_barril_visible_con_hoguera_ausente(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1000.0}
        with tempfile.TemporaryDirectory() as tmp:
            # En H1 a 5 km, el barril existe desde t=0 pero la hoguera nunca aparece.
            run_dir = _build_run(
                Path(tmp),
                h0_latencies=h0,
                h1_latencies=h1,
                partial_markers={("H1", 5000): (0.0, None)},
                n2_disappear_ms=5000.0,
            )
            res = burb_eval.evaluate(run_dir)

        self.assertEqual(res["exit_code"], 1)
        self.assertEqual(res["status"], "NINGUNA")
        self.assertIsNone(res["winner"])
        row = self._row(res, "H1", 5000)
        self.assertFalse(row["visible"])
        self.assertTrue(row["barrel_visible"])
        self.assertFalse(row["fireplace_visible"])
        self.assertIsNone(row["latency_ms"])
        self.assertEqual(row["samples"], 81)
        self.assertFalse(res["hypotheses"]["H1"]["all_visible"])

    def test_falta_dato_y_contaminacion_invalidan(self) -> None:
        h0 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 500.0, 3000: 750.0, 5000: 1000.0}
        h1 = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 500.0, 3000: 750.0, 5000: 1000.0}

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1, git_dirty=True)
            res = burb_eval.evaluate(run_dir)
            self.assertEqual(res["exit_code"], 2)
            self.assertIn("manifest_git_dirty", res["invalid_reasons"])

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(Path(tmp), h0_latencies=h0, h1_latencies=h1)
            (run_dir / "server_body.jsonl").unlink()
            res = burb_eval.evaluate(run_dir)
            self.assertEqual(res["exit_code"], 2)
            self.assertEqual(res["negatives"]["N3"]["status"], "INVALIDO")

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = _build_run(
                Path(tmp),
                h0_latencies=h0,
                h1_latencies=h1,
                extra_spectator_calls=[
                    {"t_ms": 15000.0, "phase": "H0_500", "pos_m": [5000.0, 369.0, 10200.0]}
                ],
            )
            res = burb_eval.evaluate(run_dir)
            self.assertEqual(res["exit_code"], 2)
            self.assertIn("h0_con_update_spectator:H0_500:1", res["invalid_reasons"])

    def test_cli_codigos_de_salida_y_archivo_out(self) -> None:
        h0_fail = {500: 0.0, 1000: 250.0, 1500: None, 2000: None, 3000: None, 5000: None}
        h1_ok = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0, 3000: 1000.0, 5000: 1250.0}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_win = _build_run(root / "win", h0_latencies=h0_fail, h1_latencies=h1_ok)
            out_path = root / "evidence" / "s-burbuja" / "informe.json"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc0 = burb_eval.main([str(run_win), "--out", str(out_path)])
            self.assertEqual(rc0, 0)
            self.assertEqual(buf.getvalue(), "")
            loaded = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(loaded["winner"], "H1")
            self.assertEqual(len(loaded["table"]), 12)

            run_none = _build_run(
                root / "none", h0_latencies=h0_fail, h1_latencies=h0_fail, n2_disappear_ms=0.0
            )
            buf1 = io.StringIO()
            with contextlib.redirect_stdout(buf1):
                rc1 = burb_eval.main([str(run_none)])
            self.assertEqual(rc1, 1)
            self.assertEqual(json.loads(buf1.getvalue())["status"], "NINGUNA")

            buf2 = io.StringIO()
            with contextlib.redirect_stdout(buf2):
                rc2 = burb_eval.main([str(root / "no_existe")])
            self.assertEqual(rc2, 2)
            self.assertEqual(json.loads(buf2.getvalue())["status"], "INVALIDO")


if __name__ == "__main__":
    unittest.main()
