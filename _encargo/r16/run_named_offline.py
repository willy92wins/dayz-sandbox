"""Corre tests nombrados de test_s_mapa_offline."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

from tests import test_s_mapa_offline as T  # noqa: E402


def main(names: list[str]) -> int:
    suite = unittest.TestSuite()
    for name in names:
        suite.addTest(T.SMapaOracleOfflineTests(name))
    res = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if res.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
