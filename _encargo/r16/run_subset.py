from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
names = [
    "test_r9_02_d_controles",
    "test_r14_06_sonda_vieja_entre_marea_y_1",
    "test_r15_01_dt_06s_salto_015_inconclusive",
    "test_r15_02_probe_c_forbids_surfaceissea",
    "test_only_map03_changes_verdict_against_e64c0d1",
]
r = subprocess.run(
    [r"C:\Python314\python.exe", "-B", str(ROOT / "_encargo" / "r16" / "run_named_offline.py"), *names],
    cwd=str(QA),
)
sys.exit(r.returncode)
