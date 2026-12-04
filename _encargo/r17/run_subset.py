from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev"
PY = r"C:\Python314\python.exe"
cmd = [
    PY,
    "-m",
    "unittest",
    "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r15_02_probe_c_forbids_surfaceissea",
    "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r17_01_invalid_global_luma_range_eval",
    "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r17_02_invalid_global_luma_range_runner",
    "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r17_03_derived_capture_kind",
    "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r17_04_cotejo_samples256",
    "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r17_05_evaluate_stamp_is_part_head_not_frozen_probe",
    "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_fx8_01_fixture_medida",
    "qa.tests.test_s_mapa_impl_r3",
    "-v",
]
r = subprocess.run(cmd, cwd=str(QA), capture_output=True, text=True, encoding="utf-8", errors="replace")
(ROOT / "_encargo" / "r17" / "subset_out.txt").write_text(r.stdout + r.stderr, encoding="utf-8")
print(r.stdout[-6000:])
print(r.stderr[-3000:])
print("exit", r.returncode)
sys.exit(r.returncode)
