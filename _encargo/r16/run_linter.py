from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
val = Path(r"C:/Users/guill/DayZ-Modding-Knowledge-Pack/tools/dayz-script-validator/scripts/script_validator.py")
probe = ROOT / "DayZSandbox_dev" / "qa" / "probe" / "DayZSandbox_QA"
outp = ROOT / "_encargo" / "r16" / "linter_out.txt"
cmd = [r"C:\Python314\python.exe", str(val), str(probe), "--vanilla-root", "P:/scripts"]
r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
outp.write_text(r.stdout + "\n" + r.stderr, encoding="utf-8")
print("proc_exit", r.returncode)
text = r.stdout
try:
    data = json.loads(text[text.find("{") : text.rfind("}") + 1] if "{" in text else "{}")
except json.JSONDecodeError:
    data = {}
print("errors", data.get("errors"))
print("status", data.get("status"))
sys.exit(0 if not data.get("errors") else 1)
