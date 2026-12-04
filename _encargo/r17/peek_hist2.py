from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
src = subprocess.check_output(
    ["git", "-c", "core.autocrlf=false", "show", "efe577a:DayZSandbox_dev/qa/s_mapa_eval.py"],
    cwd=str(ROOT),
).decode("utf-8")
for m in re.finditer(r"^def \w+", src, re.M):
    if "cert" in m.group().lower() or "recon" in m.group().lower() or "accred" in m.group().lower():
        print(m.group(), m.start())
