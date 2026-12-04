import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
OUT = ROOT / "_encargo" / "r15" / "discover_out.txt"
r = subprocess.run(
    [
        r"C:\Python314\python.exe",
        "-B",
        "-m",
        "unittest",
        "discover",
        "-s",
        "qa/tests",
        "-t",
        "qa",
        "-p",
        "test_s_mapa_offline.py",
    ],
    cwd=str(ROOT / "DayZSandbox_dev"),
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
)
text = (r.stdout or "") + (r.stderr or "")
OUT.write_text(text, encoding="utf-8")
print("rc", r.returncode)
print(text[-2500:])
sys.exit(r.returncode)
