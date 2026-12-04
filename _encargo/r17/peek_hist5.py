from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
src = subprocess.check_output(
    ["git", "-c", "core.autocrlf=false", "show", "efe577a:DayZSandbox_dev/qa/s_mapa_eval.py"],
    cwd=str(ROOT),
).decode("utf-8")
lines = src.splitlines()
for i in range(1445, 1480):
    print(f"{i+1}:{lines[i]}")
