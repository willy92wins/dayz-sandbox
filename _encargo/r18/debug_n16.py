import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))
import unittest
from tests.test_s_mapa_offline import SMapaOracleOfflineTests

class T(SMapaOracleOfflineTests):
    def runTest(self):
        pass

t = T("test_brief_specific_negatives_n15_n16_n19_n22_n24_n25_n29_n30_n31")
t.setUpClass()
# don't run full; just n16 via the method is long. use unittest.
unittest.TextTestRunner(verbosity=2).run(
    unittest.defaultTestLoader.loadTestsFromName(
        "test_r17_01_invalid_global_luma_range_eval",
        module=__import__("tests.test_s_mapa_offline", fromlist=["x"]),
    )
)
