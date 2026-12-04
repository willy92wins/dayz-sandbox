"""Pruebas de implementacion S-mapa ronda 2: mar fijo en 1,0 m.

No tocan el oraculo. Comprueban fake + sonda Enforce frente a la base 279597c.
"""

from __future__ import annotations

import math
import re
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

QA_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = QA_DIR.parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import fake_ext_map
import wire

MAP_C = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Map.c"
MAP_C_REL = "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c"
BASE_COPY = REPO_ROOT / "_encargo" / "impl2" / "DSBX_QA_X_Map.c.base279597c"
PARTIDA_Y_M = 0.1752
PARTIDA_TIDE_M = 0.639
BAND_Y_M = 0.85


def _strip_c_comments(txt: str) -> str:
    txt = re.sub(r"/\*.*?\*/", "", txt, flags=re.S)
    out = []
    for line in txt.splitlines(True):
        if "//" in line:
            line = line[: line.index("//")] + ("\n" if line.endswith("\n") else "")
        out.append(line)
    return "".join(out)


def _old_sea_b(y: float, tide: float) -> float:
    return 1.0 if y <= tide else 0.0


def _new_sea_b(y: float) -> float:
    return 1.0 if y <= fake_ext_map.SEA_CLASS_M else 0.0


class _ClockPeer:
    def __init__(self, ms: float):
        self._ms = float(ms)
        self.frame = 1

    def local_ms(self):
        return self._ms


class SMapaImplR2Tests(unittest.TestCase):
    def test_a_fake_classifies_band_between_tide_and_one(self) -> None:
        """sea_b=1 si y<=1,0 aunque y este por encima de la marea de esa lectura."""
        ext = fake_ext_map.MapFakeExt()
        ext.peer = _ClockPeer(0.0)
        tide = ext._tide_m()
        self.assertGreaterEqual(tide, 0.5)
        self.assertLessEqual(tide, 1.0)
        y_band = (tide + fake_ext_map.SEA_CLASS_M) / 2.0
        self.assertGreater(y_band, tide)
        self.assertLessEqual(y_band, fake_ext_map.SEA_CLASS_M)
        ext._surfaces["R2_BAND"] = {
            "req_x_m": 9000.0,
            "req_z_m": 9000.0,
            "terrain_y_m": y_band,
        }
        payload = ext._world_read(
            {
                "str": {"mode_id": "grid_row"},
                "num": {
                    "x0_m": 9000.0,
                    "z0_m": 9000.0,
                    "step_m": 1.0,
                    "row_n": 0.0,
                    "chunk_n": 1.0,
                },
            }
        )
        status, _reason, packed = payload
        self.assertEqual(status, "done")
        u = wire.unpack_payload(packed)
        published = float(u["num"]["sea_level_m"])
        self.assertAlmostEqual(published, tide, places=9)
        row = u["rows"][0]
        self.assertAlmostEqual(float(row["y_m"]), y_band, places=9)
        self.assertEqual(float(row["sea_b"]), 1.0)

        ext._surfaces["R2_PARTIDA"] = {
            "req_x_m": 9100.0,
            "req_z_m": 9100.0,
            "terrain_y_m": PARTIDA_Y_M,
        }
        status2, _, packed2 = ext._world_read(
            {
                "str": {"mode_id": "grid_row"},
                "num": {
                    "x0_m": 9100.0,
                    "z0_m": 9100.0,
                    "step_m": 1.0,
                    "row_n": 0.0,
                    "chunk_n": 1.0,
                },
            }
        )
        self.assertEqual(status2, "done")
        u2 = wire.unpack_payload(packed2)
        self.assertEqual(float(u2["rows"][0]["sea_b"]), 1.0)
        old_partida = _old_sea_b(PARTIDA_Y_M, PARTIDA_TIDE_M)
        new_partida = _new_sea_b(PARTIDA_Y_M)
        self.assertEqual(old_partida, 1.0)
        self.assertEqual(new_partida, 1.0)
        self.assertEqual(_old_sea_b(BAND_Y_M, PARTIDA_TIDE_M), 0.0)
        self.assertEqual(_new_sea_b(BAND_Y_M), 1.0)

    def test_b_old_probe_fails_new_probe_passes_on_band(self) -> None:
        self.assertTrue(BASE_COPY.is_file(), "falta la copia git show 279597c en _encargo/impl2/")
        old_txt = BASE_COPY.read_text(encoding="utf-8")
        self.assertIn("SurfaceIsSea", old_txt)
        self.assertIn("y <= seaLevel", old_txt)
        new_txt = MAP_C.read_text(encoding="utf-8")
        self.assertIn("DSBX_QA_SEA_CLASS_M", new_txt)
        self.assertNotIn("y <= seaLevel", _strip_c_comments(new_txt))
        y = BAND_Y_M
        tide = PARTIDA_TIDE_M
        self.assertEqual(_old_sea_b(y, tide), 0.0)
        self.assertEqual(_new_sea_b(y), 1.0)
        with self.assertRaises(AssertionError):
            self.assertEqual(_old_sea_b(y, tide), 1.0)
        self.assertEqual(_new_sea_b(y), 1.0)

    def test_c_static_no_classify_with_tide_or_surfaceissea(self) -> None:
        code = _strip_c_comments(MAP_C.read_text(encoding="utf-8"))
        if_blocks = re.findall(r"\bif\s*\((.*?)\)", code, flags=re.S)
        joined = "\n".join(if_blocks)
        self.assertNotIn("SurfaceIsSea", joined)
        self.assertNotIn("SurfaceGetSeaLevel", joined)
        assigns = re.findall(r"seaLevel\s*=\s*g_Game\.SurfaceGetSeaLevel\s*\(\s*\)", code)
        self.assertGreaterEqual(len(assigns), 2)
        self.assertIn("PutNum(res.read, \"sea_level_m\", seaLevel)", code)
        self.assertIn("DSBX_QA_SEA_CLASS_M", code)
        self.assertRegex(code, r"y\s*<=\s*DSBX_QA_SEA_CLASS_M")

    def test_d_e9_probe_copy_differs_from_base_on_sea_lines(self) -> None:
        """E9 de implementacion: la copia de la sonda en el arbol no es la de 279597c.

        El E9 del oraculo (test_s_mapa_offline / s_mapa_eval ~2119) exige escalares
        crudos completos en locate/place. Aqui se compara el .c contra la base.
        """
        self.assertTrue(BASE_COPY.is_file())
        old = BASE_COPY.read_bytes()
        new = MAP_C.read_bytes()
        self.assertNotEqual(old, new)
        old_txt = BASE_COPY.read_text(encoding="utf-8")
        new_txt = MAP_C.read_text(encoding="utf-8")
        self.assertIn("if (g_Game.SurfaceIsSea(x, z) || y <= seaLevel)", old_txt)
        self.assertNotIn("if (g_Game.SurfaceIsSea(x, z) || y <= seaLevel)", new_txt)
        shown = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "show", f"279597c:{MAP_C_REL}"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            check=True,
        )
        self.assertEqual(shown.stdout, old)

    def test_tide_range_and_period(self) -> None:
        ext = fake_ext_map.MapFakeExt()
        values = []
        for ms in (0.0, 3125.0, 6250.0, 9375.0, 12500.0):
            ext.peer = _ClockPeer(ms)
            values.append(ext._tide_m())
        self.assertAlmostEqual(values[0], 0.75, places=9)
        self.assertAlmostEqual(values[2], 0.75, places=6)
        self.assertTrue(all(0.5 - 1e-9 <= v <= 1.0 + 1e-9 for v in values))
        self.assertGreater(max(values), 0.9)
        self.assertLess(min(values), 0.6)
        self.assertAlmostEqual(values[0], values[4], places=9)
        self.assertTrue(math.isfinite(values[1]))


if __name__ == "__main__":
    unittest.main()
