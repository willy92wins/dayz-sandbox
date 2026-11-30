import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))
from tests import test_s_mapa_offline as T

NAMES = [
    "test_fx8_01_fixture_medida",
    "test_fx9_01_puente_medido",
    "test_fx9_02_puente_sin_prefijo_y_sello",
    "test_r9_01_b_hit_bajo",
    "test_r9_01_c_clase",
    "test_r7_01_fixture_real_acreditada",
    "test_coast_step_interpolated_surface_e64c0d1_fails_fixed_passes",
    "test_e2e_probe_map_c_single_create_object_ex_and_implemented",
]
suite = unittest.TestSuite()
for n in NAMES:
    suite.addTest(T.SMapaOracleOfflineTests(n))
res = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if res.wasSuccessful() else 1)
