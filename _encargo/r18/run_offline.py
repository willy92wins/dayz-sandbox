import subprocess
import sys
from pathlib import Path

QA = Path(__file__).resolve().parents[2] / "DayZSandbox_dev"
r = subprocess.run(
    [sys.executable, "-m", "unittest", "discover", "-s", "qa/tests", "-t", "qa", "-p", "test_s_mapa_offline.py"],
    cwd=str(QA),
)
sys.exit(r.returncode)
