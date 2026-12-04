from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev"
cmd = [
    r"C:\Python314\python.exe",
    "-m",
    "unittest",
    "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r8_01_sol_getid_cero_sin_ref",
    "-v",
]
r = subprocess.run(cmd, cwd=str(QA), capture_output=True, text=True, encoding="utf-8", errors="replace")
print(r.stdout[-4000:])
print(r.stderr[-2000:])
sys.exit(r.returncode)
