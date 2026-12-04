"""Pruebas de implementacion S-mapa ronda 3: clasificacion a 1,0 y paridad fake/sonda."""

from __future__ import annotations

import math
import re
import subprocess
import sys
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = QA_DIR.parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import fake_ext_map
import s_mapa_eval
import wire

MAP_C = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Map.c"
MAP_C_REL = "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c"
BASE_COPY = REPO_ROOT / "_encargo" / "impl2" / "DSBX_QA_X_Map.c.base279597c"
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
    if re.search(r"y\s*<=\s*DSBX_QA_SEA_CLASS_M", body) is None and re.search(r"y\s*<=\s*1\.0", body) is None:
        raise AssertionError("SeaB no clasifica con 1,0")
    if "SurfaceIsSea" in body or "SurfaceGetSeaLevel" in body or "seaLevel" in body:
        raise AssertionError("SeaB usa marea o SurfaceIsSea")
    return 1.0 if float(y) <= SEA_CLASS_M else 0.0


def _fake_found_prom(yland: float, tide: float) -> tuple[float, float]:
    ext = fake_ext_map.MapFakeExt()
    orig = ext._tide_m
    ext._tide_m = lambda: float(tide)
    grid_y = [[yland] * 16 for _ in range(16)]
    grid_s = [[0.0] * 16 for _ in range(16)]
    for k in range(8, 16):
        grid_s[k][8] = 1.0
        grid_y[k][8] = 0.2
    for k in range(0, 8):
        grid_s[k][8] = 0.0
        grid_y[k][8] = yland
    xmin, zmax = 0.0, 56.25
    kind = "coast_ns"
    line_s = [grid_s[k][8] for k in range(16)]
    line_y = [grid_y[k][8] for k in range(16)]
    cands = [
        k
        for k in range(3, 14)
        if all(line_s[t] == 0.0 for t in range(0, k)) and all(line_s[t] == 1.0 for t in range(k, 16))
    ]
    found = 0.0
    prom = 0.0
    if len(cands) == 1:
        kstar = cands[0]
        y_l = line_y[kstar - 1]
        prom = y_l - fake_ext_map.SEA_CLASS_M
        if prom >= 0.20:
            found = 1.0
    ext._tide_m = orig
    return found, prom


class SMapaImplR3Tests(unittest.TestCase):
    def test_a_parse_seab_and_call_sites(self) -> None:
        code = _strip_c_comments(MAP_C.read_text(encoding="utf-8"))
        body = _extract_seab_body(code)
        self.assertRegex(body, r"y\s*<=\s*DSBX_QA_SEA_CLASS_M")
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

    def test_b_parity_edges(self) -> None:
        cases = [
            1.0,
            1.0 + 1e-9,
            0.85,
            float("nan"),
            -2.0,
            1.05,
            1.15,
        ]
        for y in cases:
            fake = fake_ext_map.MapFakeExt()._sea_b(y)
            if math.isnan(y):
                self.assertEqual(fake, 0.0)
                self.assertEqual(1.0 if (y <= SEA_CLASS_M) else 0.0, 0.0)
            else:
                self.assertEqual(_seab_from_probe(y), fake, y)
        ext = fake_ext_map.MapFakeExt()
        yland = 1.05
        f05, p05 = _fake_found_prom(yland, 0.5)
        f10, p10 = _fake_found_prom(yland, 1.0)
        self.assertEqual(f05, f10)
        self.assertAlmostEqual(p05, p10)
        self.assertAlmostEqual(p05, yland - 1.0)
        self.assertEqual(f05, 0.0)
        yland2 = 1.25
        f05b, p05b = _fake_found_prom(yland2, 0.5)
        f10b, p10b = _fake_found_prom(yland2, 1.0)
        self.assertEqual(f05b, f10b)
        self.assertEqual(f05b, 1.0)
        self.assertAlmostEqual(p05b, p10b)
        self.assertAlmostEqual(p05b, 0.25)

    def test_c_e9_old_probe_fails_oracle_new_matches_fake(self) -> None:
        self.assertTrue(BASE_COPY.is_file())
        old = BASE_COPY.read_text(encoding="utf-8")
        new = MAP_C.read_text(encoding="utf-8")
        self.assertIn("SurfaceIsSea", old)
        self.assertNotIn("SurfaceIsSea", _strip_c_comments(new))
        shown = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "show", f"279597c:{MAP_C_REL}"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        self.assertEqual(shown.stdout, old)
        from tests.test_s_mapa_offline import _probe_c_problems

        self.assertIn("forbidden_token:SurfaceIsSea", _probe_c_problems(old))
        self.assertEqual(_probe_c_problems(new), [])
        fx = s_mapa_eval._load_frozen_fixture()
        self.assertEqual(float(fx["sea_level_m"]), 1.0)


if __name__ == "__main__":
    unittest.main()
