from __future__ import annotations

import subprocess
import sys
from pathlib import Path

QA = Path(__file__).resolve().parents[2] / "DayZSandbox_dev"
r = subprocess.run(
    [r"C:\Python314\python.exe", "-m", "unittest", "discover", "-s", "qa/tests", "-t", "qa", "-p", "test_s_mapa_impl*.py", "-v"],
    cwd=str(QA),
)
sys.exit(r.returncode)
