"""Corre los tests r14 (y r9_02_b) en un proceso fresco."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

from tests import test_s_mapa_offline as T  # noqa: E402

DEFAULT = [
    "test_r9_02_b_marea_fuera",
    "test_r14_01_hueco_06s_salto_008_pasa",
    "test_r14_02_salto_sobre_tope_inconclusive",
    "test_r14_03_hueco_gt_04s_salto_bajo_no_falso_inconcluso",
    "test_r14_04_sea_b_siempre_1",
    "test_r14_05_sea_b_siempre_0",
    "test_r14_06_sonda_vieja_entre_marea_y_1",
    "test_r14_07_marea_fuera_rango",
    "test_r14_08_tope_unitario",
]


def main(names: list[str]) -> int:
    suite = unittest.TestSuite()
    for name in names:
        suite.addTest(T.SMapaOracleOfflineTests(name))
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if res.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or DEFAULT))
