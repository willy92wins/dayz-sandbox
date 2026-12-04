from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
r = subprocess.run(
    [
        r"C:\Python314\python.exe",
        "-m",
        "unittest",
        "qa.tests.test_s_mapa_offline.SMapaOracleOfflineTests.test_r17_06_e64c0d1_wrapper_not_unaccredited",
        "-v",
    ],
    cwd=str(ROOT / "DayZSandbox_dev"),
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
)
print(r.stdout)
print(r.stderr[-1500:])
sys.exit(r.returncode)
