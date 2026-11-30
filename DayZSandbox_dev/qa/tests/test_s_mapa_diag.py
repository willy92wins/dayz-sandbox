"""Tests del modo diag R1 de S-mapa (medicion sin sello).

Cubren:
  * diag desactivado => camino normal identico y `_run_diag_part` no se invoca;
  * diag activado => 12 candidatos x (32 patch_row + 1 locate + 5 place);
  * el modo diag no emite un veredicto PASA ni un part.json de evidencia valida;
  * `measure --diag` no certifica si un solo punto del vecindario cae.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

QA_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = QA_DIR.parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import f03_common
import s_mapa_run
import wire

CAND_PATH = REPO_ROOT / "_encargo" / "recertvu" / "r1_candidatos.json"
R1_MOD_PATH = REPO_ROOT / "_encargo" / "recertvu" / "r1_candidatos.py"


def _load_r1():
    mod = types.ModuleType("r1_candidatos_diag_test")
    mod.__file__ = str(R1_MOD_PATH)
    source = R1_MOD_PATH.read_text(encoding="utf-8")
    exec(compile(source, str(R1_MOD_PATH), "exec"), mod.__dict__)
    return mod


@contextlib.contextmanager
def _env_vars(set_vars=None, unset=()):
    set_vars = dict(set_vars or {})
    keys = list(set_vars) + list(unset)
    saved = {k: os.environ.get(k) for k in keys}
    try:
        for key in unset:
            os.environ.pop(key, None)
        os.environ.update(set_vars)
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def _args():
    return types.SimpleNamespace(build="offline", both=False, part="run", fault=None)


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows), encoding="utf-8", newline="\n")


def _patch_rows(kind: str, k_star: int = 8, land_y: float = 2.0, sea_y: float = 0.5) -> list[list[list[float]]]:
    rows = [[[land_y, 0.0] for _ in range(16)] for _ in range(16)]
    if kind == "coast_ns":
        for r in range(k_star, 16):
            for c in range(16):
                rows[r][c] = [sea_y, 1.0]
    else:
        for c in range(k_star, 16):
            for r in range(16):
                rows[r][c] = [sea_y, 1.0]
    return rows


def _patch_line(cand: dict, kind: str) -> dict:
    return {
        "schema": "dsbx.smapa.diag.r1.v1",
        "kind": "patch",
        "candidate": cand["point_id"],
        "point_id": cand["point_id"],
        "feature_kind": kind,
        "center_x_m": cand["center_x_m"],
        "center_z_m": cand["center_z_m"],
        "roi_px": cand["roi_px"],
        "world_roi_m": cand["world_roi_m"],
        "expected_k_star": cand.get("expected_k_star"),
        "step_px_m": 3.75,
        "sea_class_m": 1.0,
        "rows": _patch_rows(kind),
        "op_ids": [],
        "read_status": "done",
        "read_error": None,
        "locate": {"op_id": "loc", "status": "done", "decision_id": "located"},
    }


def _place_lines(cand: dict) -> list[dict]:
    out = []
    axis = "z" if cand["feature_kind"] == "coast_ns" else "x"
    for offset in (-2, -1, 0, 1, 2):
        off_m = offset * 3.75
        req_x = cand["center_x_m"] if axis == "z" else cand["center_x_m"] + off_m
        req_z = cand["center_z_m"] + off_m if axis == "z" else cand["center_z_m"]
        out.append(
            {
                "schema": "dsbx.smapa.diag.r1.v1",
                "kind": "place",
                "candidate": cand["point_id"],
                "point_id": "%s#%+d" % (cand["point_id"], offset),
                "feature_kind": cand["feature_kind"],
                "axis": axis,
                "offset_cells": offset,
                "offset_m": off_m,
                "center_x_m": cand["center_x_m"],
                "center_z_m": cand["center_z_m"],
                "req_x_m": req_x,
                "req_z_m": req_z,
                "op_id": "p%+d" % offset,
                "status": "done",
                "op_reason": "",
                "decision_id": "placed",
                "result": "placed",
                "reason": "",
                "terrain_y_m": 2.0,
                "road_y_m": 2.0,
                "ray_hit_b": 0.0,
                "hit_y_m": 0.0,
                "elevated": False,
            }
        )
    return out


class _StubCtx:
    def __init__(self, **kwargs):
        self.part_dir = Path(kwargs["base_dir"]) / kwargs["part_name"]
        self.samples_dir = self.part_dir / "samples"
        self.startup_reason = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def finalize_manifest(self):
        return {}


class TestDiagFlag(unittest.TestCase):
    def test_flag_off_by_default_and_accepted_values(self):
        for value in (None, "", "0", "false", "off"):
            with _env_vars(unset=(s_mapa_run.DIAG_ENV,) if value is None else (), set_vars={} if value is None else {s_mapa_run.DIAG_ENV: value}):
                self.assertFalse(s_mapa_run._diag_activo(), value)
        for value in ("1", "true", "yes", "on"):
            with _env_vars(set_vars={s_mapa_run.DIAG_ENV: value}):
                self.assertTrue(s_mapa_run._diag_activo(), value)

    def test_diag_disabled_keeps_normal_path(self):
        fixture = {
            "calibration_points": [],
            "verification_points": [],
            "placement_points": [],
            "certifying_capture": {
                "global_luma_range": {"y_min_m": 0.0, "y_max_m": 0.5},
                "capture_kind": "derived",
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            with _env_vars(unset=(s_mapa_run.DIAG_ENV, s_mapa_run.DIAG_CANDIDATES_ENV)):
                with mock.patch.object(s_mapa_run, "_load_fixture", return_value=fixture), mock.patch.object(
                    s_mapa_run, "PartContext", _StubCtx
                ), mock.patch.object(s_mapa_run, "_run_diag_part") as diag_part:
                    verdict = s_mapa_run.run_part(_args(), tmp, [], "run")
        self.assertEqual(int(verdict["exit_code"]), 2)
        self.assertEqual(verdict["reasons"], ["invalid_global_luma_range"])
        diag_part.assert_not_called()
        self.assertFalse((Path(tmp) / "diag").exists())


class TestDiagRunnerE2E(unittest.TestCase):
    def test_diag_emits_12x5_orders_and_never_pasa(self):
        candidates = json.loads(CAND_PATH.read_text(encoding="utf-8"))["candidates"]
        self.assertEqual(len(candidates), 12)
        with tempfile.TemporaryDirectory() as tmp:
            ev = Path(tmp)
            with _env_vars(
                set_vars={s_mapa_run.DIAG_ENV: "1"},
                unset=(s_mapa_run.DIAG_CANDIDATES_ENV, "DSBX_QA_MAP_FIXTURE"),
            ), mock.patch.object(s_mapa_run, "_diag_candidates_path", return_value=CAND_PATH):
                code = s_mapa_run.run(_args(), ev, ["spike", "S-mapa", "--build", "offline"])
            self.assertEqual(code, 2)

            part = ev / s_mapa_run.DIAG_PART_NAME
            part_json = json.loads((part / "part.json").read_text(encoding="utf-8"))
            self.assertEqual(part_json.get("mode"), "diag")
            self.assertFalse(part_json.get("counts_as_evidence"))
            verdict = json.loads((part / "verdict.json").read_text(encoding="utf-8"))
            self.assertNotEqual(verdict.get("verdict"), "PASA")
            self.assertEqual(int(verdict["exit_code"]), 2)
            self.assertIn("diag_mode_no_evidence", verdict["reasons"])
            self.assertTrue((ev / "manifest.json").is_file())

            bridge_rows = f03_common.read_jsonl(part / "samples" / "bridge.jsonl")
            enq: dict[str, list[dict]] = {}
            for row in bridge_rows:
                if row.get("ev") == "enq":
                    enq.setdefault(row.get("verb"), []).append(row)
            self.assertEqual(len(enq.get("map_world_read", [])), 12 * 32)
            self.assertEqual(len(enq.get("map_feature_locate", [])), 12)
            self.assertEqual(len(enq.get("map_place_ground", [])), 12 * 5)
            for row in enq["map_feature_locate"]:
                u = wire.unpack_payload(row["args"])
                self.assertEqual(u["str"].get("mode_id"), "calibrate")
            for row in enq["map_place_ground"]:
                u = wire.unpack_payload(row["args"])
                self.assertEqual(u["str"].get("class_id"), "Barrel_Green")
                self.assertTrue(u["str"].get("point_id", "").startswith("R1A"))

            diag_lines = f03_common.read_jsonl(part / "samples" / "diag_r1.jsonl")
            patches = [r for r in diag_lines if r.get("kind") == "patch"]
            places = [r for r in diag_lines if r.get("kind") == "place"]
            self.assertEqual(len(patches), 12)
            self.assertEqual(len(places), 60)
            for cand in candidates:
                pid = cand["point_id"]
                cand_places = [r for r in places if r.get("candidate") == pid]
                self.assertEqual(len(cand_places), 5, pid)
                self.assertEqual({r["offset_cells"] for r in cand_places}, {-2, -1, 0, 1, 2})
                axis = "z" if cand["feature_kind"] == "coast_ns" else "x"
                self.assertTrue(all(r["axis"] == axis for r in cand_places))
                for r in cand_places:
                    self.assertEqual(r["req_x_m"], cand["center_x_m"] if axis == "z" else cand["center_x_m"] + r["offset_m"])
                    self.assertEqual(r["req_z_m"], cand["center_z_m"] + r["offset_m"] if axis == "z" else cand["center_z_m"])


class TestMeasureDiag(unittest.TestCase):
    def _run_measure(self, diag_path: Path, cand_path: Path) -> dict:
        r1 = _load_r1()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = r1.main(["measure", "--diag", str(diag_path), "--candidates", str(cand_path)])
        self.assertEqual(code, 0, buf.getvalue())
        return json.loads(buf.getvalue())

    def _setup(self, tmp: Path) -> tuple[Path, Path, dict]:
        cands = json.loads(CAND_PATH.read_text(encoding="utf-8"))["candidates"]
        cand = cands[0]
        cand_path = tmp / "cands.json"
        cand_path.write_text(json.dumps({"candidates": [cand]}, indent=2), encoding="utf-8")
        kind = cand["feature_kind"]
        lines = [_patch_line(cand, kind)] + _place_lines(cand)
        diag_path = tmp / "diag_r1.jsonl"
        _write_jsonl(diag_path, lines)
        return diag_path, cand_path, cand

    def test_certifiable_requires_every_neighbourhood_point(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            diag_path, cand_path, cand = self._setup(tmp)
            out = self._run_measure(diag_path, cand_path)
            row = out["rows"][0]
            self.assertEqual(row["verdict"], "certificable", row)
            self.assertTrue(row["placed_all"])
            self.assertFalse(row["elevated_any"])
            self.assertEqual(row["k_star"], 8)
            self.assertAlmostEqual(row["central_land_min"], 2.0)
            self.assertAlmostEqual(row["sea_max"], 0.5)
            self.assertAlmostEqual(row["prominence_m"], 1.0)
            self.assertEqual(out["summary"]["certificable_n"], 1)
            self.assertIn("| R1A01 |", out["markdown"])

            lines = json.loads(json.dumps(f03_common.read_jsonl(diag_path)))
            for line in lines:
                if line.get("kind") == "place" and line.get("offset_cells") == 2:
                    line["result"] = "rejected"
                    line["reason"] = "elevated_surface"
            _write_jsonl(diag_path, lines)
            out = self._run_measure(diag_path, cand_path)
            row = out["rows"][0]
            self.assertEqual(row["verdict"], "no", row)
            self.assertIn("not_all_placed", row["reasons"])

    def test_elevated_single_point_blocks_certificate(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            diag_path, cand_path, _cand = self._setup(tmp)
            lines = json.loads(json.dumps(f03_common.read_jsonl(diag_path)))
            for line in lines:
                if line.get("kind") == "place" and line.get("offset_cells") == -1:
                    line["elevated"] = True
            _write_jsonl(diag_path, lines)
            out = self._run_measure(diag_path, cand_path)
            row = out["rows"][0]
            self.assertEqual(row["verdict"], "no", row)
            self.assertTrue(row["elevated_any"])
            self.assertIn("elevated_any", row["reasons"])

    def test_missing_point_or_patch_is_not_invented(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            diag_path, cand_path, _cand = self._setup(tmp)
            lines = json.loads(json.dumps(f03_common.read_jsonl(diag_path)))
            lines = [r for r in lines if not (r.get("kind") == "place" and r.get("offset_cells") == -2)]
            _write_jsonl(diag_path, lines)
            out = self._run_measure(diag_path, cand_path)
            row = out["rows"][0]
            self.assertEqual(row["verdict"], "no", row)
            self.assertIn(-2, row["missing_offsets"])
            self.assertFalse(row["placed_all"])

            lines = [r for r in lines if r.get("kind") != "patch"]
            _write_jsonl(diag_path, lines)
            out = self._run_measure(diag_path, cand_path)
            row = out["rows"][0]
            self.assertEqual(row["verdict"], "no", row)
            self.assertIn("patch_missing", row["reasons"])

            _write_jsonl(diag_path, [])
            out = self._run_measure(diag_path, cand_path)
            row = out["rows"][0]
            self.assertEqual(row["verdict"], "no", row)
            self.assertFalse(row["measured"])
            self.assertIn("patch_missing", row["reasons"])
            self.assertIn("no_placements", row["reasons"])

    def test_non_unique_k_star_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            diag_path, cand_path, cand = self._setup(tmp)
            lines = json.loads(json.dumps(f03_common.read_jsonl(diag_path)))
            for line in lines:
                if line.get("kind") == "patch":
                    line["rows"] = [[[2.0, 0.0] for _ in range(16)] for _ in range(16)]
            _write_jsonl(diag_path, lines)
            out = self._run_measure(diag_path, cand_path)
            row = out["rows"][0]
            self.assertEqual(row["verdict"], "no", row)
            self.assertIsNone(row["k_star"])
            self.assertIn("k_star_not_unique", row["reasons"])


if __name__ == "__main__":
    unittest.main()
