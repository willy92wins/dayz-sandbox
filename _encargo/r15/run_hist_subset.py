import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))
from tests import test_s_mapa_offline as T

NAMES = [
    "test_only_map03_changes_verdict_against_e64c0d1",
    "test_r5_01_contact_needs_independent_surface",
    "test_r5_04_all_attempts_are_judged",
    "test_r8_02_motor_medido",
]
suite = unittest.TestSuite()
for n in NAMES:
    suite.addTest(T.SMapaOracleOfflineTests(n))
res = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if res.wasSuccessful() else 1)
