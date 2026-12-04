from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
outp = ROOT / "_encargo" / "r17" / "discover_out.txt"
QA = ROOT / "DayZSandbox_dev"
with open(outp, "w", encoding="utf-8") as f:
    r = subprocess.run(
        [r"C:\Python314\python.exe", "-m", "unittest", "discover", "-s", "qa/tests", "-t", "qa", "-p", "test_s_mapa_offline.py"],
        cwd=str(QA),
        stdout=f,
        stderr=subprocess.STDOUT,
    )
print("exit", r.returncode)
sys.exit(r.returncode)
