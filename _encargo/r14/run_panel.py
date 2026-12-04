"""py_compile + test_r14 + reeval + mutantes + discover (invocado por el productor)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
PY = sys.executable
HERE = Path(__file__).resolve().parent


def run(args: list[str], cwd: Path) -> int:
    print("==", " ".join(args), "cwd", cwd)
    r = subprocess.run(args, cwd=str(cwd))
    print("rc", r.returncode)
    return r.returncode


def main() -> int:
    files = [
        QA / "s_mapa_eval.py",
        QA / "tests" / "test_s_mapa_offline.py",
        HERE / "recert_C2V3.py",
        HERE / "mutar_r14.py",
        HERE / "run_r14_tests.py",
        HERE / "reeval_ref.py",
        HERE / "reeval_ref_banda_gris.py",
        HERE / "rojo_r13_C.py",
    ]
    rc = run([PY, "-m", "py_compile", *[str(p) for p in files]], ROOT)
    if rc != 0:
        return rc
    rc = run([PY, "-B", str(HERE / "run_r14_tests.py")], QA)
    if rc != 0:
        return rc
    return 0


if __name__ == "__main__":
    sys.exit(main())
