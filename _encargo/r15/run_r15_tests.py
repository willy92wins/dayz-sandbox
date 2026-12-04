"""Corre los tests r15 / r14 / r9_02_d en un proceso fresco."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

from tests import test_s_mapa_offline as T  # noqa: E402

DEFAULT = [
    "test_r9_02_d_controles",
    "test_r14_02_salto_sobre_tope_inconclusive",
    "test_r14_04_sea_b_siempre_1",
    "test_r14_05_sea_b_siempre_0",
    "test_r14_06_sonda_vieja_entre_marea_y_1",
    "test_r14_07_marea_fuera_rango",
    "test_r15_01_dt_06s_salto_015_inconclusive",
    "test_r15_02_probe_c_forbids_surfaceissea",
]


def main(names: list[str]) -> int:
    suite = unittest.TestSuite()
    for name in names:
        suite.addTest(T.SMapaOracleOfflineTests(name))
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if res.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or DEFAULT))
