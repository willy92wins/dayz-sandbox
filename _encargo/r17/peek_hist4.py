from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
src = subprocess.check_output(
    ["git", "-c", "core.autocrlf=false", "show", "efe577a:DayZSandbox_dev/qa/s_mapa_eval.py"],
    cwd=str(ROOT),
).decode("utf-8")
i = src.find("def _verify_certifying_capture")
print(src[i + 4500 : i + 9000])
