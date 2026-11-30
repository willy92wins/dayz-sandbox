"""Corre los tests r11/r12/r13 en un proceso fresco (para la comprobacion de mutantes)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

from tests import test_s_mapa_offline as T  # noqa: E402

DEFAULT = [
    "test_r11_01_mar_sin_y",
    "test_r11_02_tejado_sin_corte",
    "test_r11_03_sin_fugas",
    "test_r11_04_censo_malformado",
    "test_r12_01_limpieza_menos",
    "test_r13_01_marea_observada",
    "test_r13_02_marea_basura",
    "test_r13_03_salto_incoherente_corta",
]


def main(names: list[str]) -> int:
    suite = unittest.TestSuite()
    for name in names:
        suite.addTest(T.SMapaOracleOfflineTests(name))
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if res.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or DEFAULT))
