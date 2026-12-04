from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# cambios del evaluador desde a36ed57 (antes de r16; recogida 01:26Z es r15)
diff = subprocess.check_output(
    ["git", "-C", str(ROOT), "diff", "-U0", "a36ed57", "--", "DayZSandbox_dev/qa/s_mapa_eval.py"],
    encoding="utf-8",
    errors="replace",
)
for line in diff.splitlines():
    if line.startswith("@@"):
        print(line)
