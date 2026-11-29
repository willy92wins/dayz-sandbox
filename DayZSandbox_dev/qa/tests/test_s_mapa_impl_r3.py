"""Pruebas de implementacion S-mapa ronda 3: clasificacion a 1,0 y paridad fake/sonda."""

from __future__ import annotations

import json
import math
import re
import struct
import tempfile
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = QA_DIR.parents[1]
import sys

if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import fake_ext_map
import s_mapa_eval
import wire

MAP_C = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Map.c"
OLD_PROBE = QA_DIR / "tests" / "fixtures" / "DSBX_QA_X_Map.c.279597c"
SEA_CLASS_M = 1.0


def _strip_c_comments(txt: str) -> str:
    txt = re.sub(r"/\*.*?\*/", "", txt, flags=re.S)
    out = []
    for line in txt.splitlines(True):
        if "//" in line:
            line = line[: line.index("//")] + ("\n" if line.endswith("\n") else "")
        out.append(line)
    return "".join(out)


def _extract_seab_body(code: str) -> str:
    m = re.search(r"float\s+SeaB\s*\(\s*float\s+y\s*\)\s*\{", code)
    if not m:
        raise AssertionError("no esta SeaB")
    i = m.end()
    depth = 1
    while i < len(code) and depth:
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
        i += 1
    return code[m.end() : i - 1]


def _seab_from_probe(y: float) -> float:
    body = _extract_seab_body(_strip_c_comments(MAP_C.read_text(encoding="utf-8")))
    if re.search(r"y\s*<=\s*DSBX_QA_SEA_CLASS_M", body) is None:
        raise AssertionError("SeaB no clasifica con la constante")
    if "SurfaceIsSea" in body or "SurfaceGetSeaLevel" in body or "seaLevel" in body:
        raise AssertionError("SeaB usa marea o SurfaceIsSea")
    const_m = re.search(
        r"static\s+const\s+float\s+DSBX_QA_SEA_CLASS_M\s*=\s*([0-9.]+)\s*;",
        _strip_c_comments(MAP_C.read_text(encoding="utf-8")),
    )
    if const_m is None or const_m.group(1) != "1.0":
        raise AssertionError("DSBX_QA_SEA_CLASS_M no es 1.0")
    return 1.0 if float(y) <= SEA_CLASS_M else 0.0


def _nextafter32(x: float, toward: float) -> float:
    packed = struct.pack("<f", float(x))
    bits = struct.unpack("<I", packed)[0]
    if toward > x:
        bits += 1
    else:
        bits -= 1
    return float(struct.unpack("<f", struct.pack("<I", bits))[0])


def _found_prom_via_locate(yland: float, tide: float) -> tuple[float, float]:
    ext = fake_ext_map.MapFakeExt()
    ext._tide_m = lambda: float(tide)
    xmin, zmin, xmax, zmax = 0.0, 0.0, 56.25, 56.25
    samples = []
    for r in range(16):
        for c in range(16):
            if c == 8:
                if r < 8:
                    samples.append([yland, 0.0])
                else:
                    samples.append([0.2, 1.0])
            else:
                samples.append([yland if r < 8 else 0.2, 0.0 if r < 8 else 1.0])
    ext._patches = [((xmin, zmin, xmax, zmax), samples)]
    args = wire.pack_payload(
        scalars_str={"point_id": "C1", "feature_kind": "coast_ns", "mode_id": "calibrate"},
        scalars_num={"x_min_m": xmin, "z_min_m": zmin, "x_max_m": xmax, "z_max_m": zmax},
    )
    status, _reason, payload = ext._locate(wire.unpack_payload(args))
    u = wire.unpack_payload(payload)
    return float(u["num"].get("srv_feature_found_b") or 0.0), float(u["num"].get("prominence_m") or 0.0)


class SMapaImplR3Tests(unittest.TestCase):
    def test_a_parse_seab_and_call_sites(self) -> None:
        code = _strip_c_comments(MAP_C.read_text(encoding="utf-8"))
        body = _extract_seab_body(code)
        self.assertRegex(body, r"y\s*<=\s*DSBX_QA_SEA_CLASS_M")
        const_m = re.search(r"static\s+const\s+float\s+DSBX_QA_SEA_CLASS_M\s*=\s*([0-9.]+)\s*;", code)
        self.assertIsNotNone(const_m)
        self.assertEqual(const_m.group(1), "1.0")
        self.assertNotIn("SurfaceIsSea", body)
        self.assertNotIn("SurfaceGetSeaLevel", body)
        self.assertEqual(code.count("SeaB("), 3)
        self.assertIn("float sb = SeaB(y);", code)
        self.assertIn("sb = SeaB(y);", code)
        self.assertNotIn("return y <= seaLevel;", code)
        self.assertNotIn("SurfaceIsSea", code)
        self.assertNotRegex(code, r"prom\s*=\s*[^\n]*seaLevel")
        self.assertIn("prom = yland - DSBX_QA_SEA_CLASS_M;", code)
        self.assertIn("PutNum(res.read, \"sea_level_m\", seaLevel)", code)
        self.assertIn("g_Game.SurfaceGetSeaLevel()", code)
        from tests.test_s_mapa_offline import _probe_c_problems

        self.assertEqual(_probe_c_problems(MAP_C.read_text(encoding="utf-8")), [])

    def test_b_parity_edges(self) -> None:
        above = _nextafter32(1.0, 2.0)
        below = _nextafter32(1.0, 0.0)
        cases = [
            1.0,
            above,
            below,
            0.85,
            -2.0,
            1.05,
            1.15,
        ]
        for y in cases:
            fake = fake_ext_map.MapFakeExt()._sea_b(y)
            self.assertEqual(_seab_from_probe(y), fake, y)
        nan_fake = fake_ext_map.MapFakeExt()._sea_b(float("nan"))
        self.assertEqual(nan_fake, 0.0)
        yland = 1.05
        f05, p05 = _found_prom_via_locate(yland, 0.5)
        f10, p10 = _found_prom_via_locate(yland, 1.0)
        self.assertEqual(f05, f10)
        self.assertAlmostEqual(p05, p10)
        self.assertAlmostEqual(p05, yland - 1.0)
        self.assertEqual(f05, 0.0)
        yland2 = 1.25
        f05b, p05b = _found_prom_via_locate(yland2, 0.5)
        f10b, p10b = _found_prom_via_locate(yland2, 1.0)
        self.assertEqual(f05b, f10b)
        self.assertEqual(f05b, 1.0)
        self.assertAlmostEqual(p05b, p10b)
        self.assertAlmostEqual(p05b, 0.25)

    def test_c_e9_legacy_fake_fails_oracle(self) -> None:
        self.assertTrue(OLD_PROBE.is_file())
        old = OLD_PROBE.read_text(encoding="utf-8")
        new = MAP_C.read_text(encoding="utf-8")
        self.assertIn("SurfaceIsSea", old)
        self.assertNotIn("SurfaceIsSea", _strip_c_comments(new))
        from tests.test_s_mapa_offline import _probe_c_problems

        self.assertIn("forbidden_token:SurfaceIsSea", _probe_c_problems(old))
        self.assertEqual(_probe_c_problems(new), [])
        fx = s_mapa_eval._load_frozen_fixture()
        self.assertEqual(float(fx["sea_level_m"]), 1.0)

        import f03_common
        import gate_core
        from tests.test_s_mapa_offline import _build_synthetic_part

        head = gate_core.git_harness(repo_root=REPO_ROOT)["git_head"]
        stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "e9"
            _build_synthetic_part(
                pdir,
                git_head=head,
                probe_stamp=stamp,
                custom_fixture=fx,
            )
            ext = fake_ext_map.MapFakeExt(legacy_sea=True)
            ext._tide_m = lambda: 0.5
            bridge = pdir / "samples" / "bridge.jsonl"
            lines_out = []
            mutated = False
            for line in bridge.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        nrows = int(packed.get("rows") or 0)
                        for ri in range(nrows):
                            y = float(ncell[ri * nc + yi])
                            new_sb = ext._sea_b(y)
                            old_sb = float(ncell[ri * nc + si])
                            if new_sb != old_sb:
                                mutated = True
                            ncell[ri * nc + si] = new_sb
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                lines_out.append(json.dumps(row, separators=(",", ":")))
            bridge.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
            self.assertTrue(mutated, "legacy_sea no cambio ningun sea_b")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertIn("invalid_sea_classification", v.get("reasons") or [])

    def test_c2_e9_surface_is_sea_y_gt_1(self) -> None:
        fx = s_mapa_eval._load_frozen_fixture()
        import f03_common
        import gate_core
        from tests.test_s_mapa_offline import _build_synthetic_part

        head = gate_core.git_harness(repo_root=REPO_ROOT)["git_head"]
        stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "e9sis"
            _build_synthetic_part(
                pdir,
                git_head=head,
                probe_stamp=stamp,
                custom_fixture=fx,
            )
            ext = fake_ext_map.MapFakeExt(legacy_sea=True)
            ext._surface_is_sea = lambda y: True
            bridge = pdir / "samples" / "bridge.jsonl"
            lines_out = []
            mutated = False
            for line in bridge.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        nrows = int(packed.get("rows") or 0)
                        for ri in range(nrows):
                            y = float(ncell[ri * nc + yi])
                            if y > 1.0:
                                ncell[ri * nc + si] = ext._sea_b(y)
                                mutated = True
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                lines_out.append(json.dumps(row, separators=(",", ":")))
            bridge.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
            self.assertTrue(mutated, "no hubo celda con y>1.0")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertIn("invalid_sea_classification", v.get("reasons") or [])

    def test_f_post_census_is_deferred_to_next_frame(self) -> None:
        """El censo posterior ocurre en OnTick, no en el frame del borrado."""
        code = _strip_c_comments(MAP_C.read_text(encoding="utf-8"))
        self.assertNotIn("m_Probe.m_Frame + 1", code)
        tick_at = code.index("override void OnTick(")
        tick_end = code.index("override void OnJobEnd(", tick_at)
        on_tick = code[tick_at:tick_end]
        self.assertIn("m_PostPending", on_tick)
        self.assertIn("GetObjectsAtPosition", on_tick)
        place_at = code.index("void DoPlaceGround(")
        place = code[place_at:]
        self.assertIn("m_PostCensusPos = censusPos;", place)
        self.assertIn("m_Probe.m_JobActive = true;", place)
        guard_at = place.index("if (delFrame > 0)")
        post_at = place.index("GetObjectsAtPosition(censusPos, 2.0, postObjs")
        self.assertLess(guard_at, post_at)
        self.assertIn("m_PostPending = true;", place[guard_at:post_at])
        self.assertIn("return;", place[guard_at:post_at])

    def test_d_d1_float32_edge(self) -> None:
        y32 = struct.unpack("<f", struct.pack("<f", 1.2))[0]
        d32 = y32 - 1.0
        self.assertGreaterEqual(d32, 0.20)
        f32, p32 = _found_prom_via_locate(y32, 0.5)
        self.assertEqual(f32, 1.0, (d32, p32))
        y64 = 1.2
        d64 = float(y64) - 1.0
        self.assertLess(d64, 0.20)
        f64, p64 = _found_prom_via_locate(y64, 0.5)
        self.assertEqual(f64, 1.0, (d64, p64))

    def test_e_old_probe_279597c_rejected_by_parser(self) -> None:
        old = OLD_PROBE.read_text(encoding="utf-8")
        from tests.test_s_mapa_offline import _probe_c_problems

        problems = _probe_c_problems(old)
        self.assertTrue(problems)
        self.assertIn("forbidden_token:SurfaceIsSea", problems)


if __name__ == "__main__":
    unittest.main()
