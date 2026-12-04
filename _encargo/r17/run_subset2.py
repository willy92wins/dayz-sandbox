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
    "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_fx8_01_fixture_medida",
    "-v",
]
r = subprocess.run(cmd, cwd=str(QA), capture_output=True, text=True, encoding="utf-8", errors="replace")
print(r.stdout)
print(r.stderr[-2000:])
sys.exit(r.returncode)
