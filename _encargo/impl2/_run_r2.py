import subprocess
import sys
from pathlib import Path

py = r"C:\Python314\python.exe"
root = Path(r"C:/tmp/dsbx-sp-s-mapa-impl24/DayZSandbox_dev")
qa = root / "qa"
files = [
    qa / "fake_ext_map.py",
    qa / "tests" / "test_s_mapa_impl_r2.py",
]
r = subprocess.run([py, "-m", "py_compile", *[str(p) for p in files]], cwd=str(root))
print("py_compile", r.returncode)
r2 = subprocess.run(
    [py, "-m", "unittest", "qa.tests.test_s_mapa_impl_r2", "-v"],
    cwd=str(root),
)
print("r2_tests", r2.returncode)
sys.exit(r2.returncode or r.returncode)
