from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
src = subprocess.check_output(
    ["git", "-c", "core.autocrlf=false", "show", "efe577a:DayZSandbox_dev/qa/s_mapa_eval.py"],
    cwd=str(ROOT),
).decode("utf-8")
for pat in ("unaccredited_fixture", "_load_frozen_fixture", "FROZEN_FIXTURE"):
    print("==", pat, src.count(pat))
idx = src.find("unaccredited_fixture")
print(src[max(0, idx - 400) : idx + 400])
