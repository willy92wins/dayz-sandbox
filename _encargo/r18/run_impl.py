import subprocess
import sys
from pathlib import Path

DEV = Path(__file__).resolve().parents[2] / "DayZSandbox_dev"
r = subprocess.run(
    [sys.executable, "-m", "unittest", "discover", "-s", "qa/tests", "-t", "qa", "-p", "test_s_mapa_impl*.py"],
    cwd=str(DEV),
)
sys.exit(r.returncode)
