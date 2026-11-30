import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
script = Path(r"C:\Users\guill\DayZ-Modding-Knowledge-Pack\tools\dayz-script-validator\scripts\script_validator.py")
OUT = ROOT / "_encargo" / "r15" / "linter_out.txt"
r = subprocess.run(
    [
        r"C:\Python314\python.exe",
        "-B",
        str(script),
        str(QA / "probe" / "DayZSandbox_QA"),
        "--vanilla-root",
        r"P:/scripts",
    ],
    cwd=str(QA),
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
)
text = (r.stdout or "") + (r.stderr or "")
OUT.write_text(text, encoding="utf-8")
print("rc", r.returncode)
print(text[-3000:])
try:
    data = json.loads(r.stdout)
    print("errors", data.get("errors"))
except Exception:
    pass
sys.exit(0)
