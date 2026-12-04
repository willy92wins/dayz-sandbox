import subprocess
import sys
from pathlib import Path

QA = Path(__file__).resolve().parents[2] / "DayZSandbox_dev"
names = [
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_fixture_geometry_and_accreditation_invariants",
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_brief_specific_negatives_n15_n16_n19_n22_n24_n25_n29_n30_n31",
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_men_recongelado_two_accreditation_states",
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_neg_sol09_implementer_cannot_self_accredit",
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r17_01_invalid_global_luma_range_eval",
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r8_02_diag_sin_verificar",
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r17_02_invalid_global_luma_range_runner",
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r18_01_derived_missing_capture_kind_unaccredited",
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r18_05_part_head_279597c_inconclusive",
    "tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_fx8_01_fixture_medida",
]
r = subprocess.run([sys.executable, "-m", "unittest", *names, "-v"], cwd=str(QA))
sys.exit(r.returncode)
