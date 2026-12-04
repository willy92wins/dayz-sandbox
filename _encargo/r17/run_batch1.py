from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = r"C:\Python314\python.exe"


def run(rel: str) -> int:
    p = ROOT / rel
    r = subprocess.run([PY, str(p)], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("==", rel, "exit", r.returncode)
    sys.stdout.write(r.stdout[-4000:] if r.stdout else "")
    if r.stderr:
        sys.stdout.write(r.stderr[-2000:])
    return r.returncode


def main() -> int:
    rc = 0
    for rel in (
        "_encargo/r17/patch_procedencia.py",
        "_encargo/r14/recert_C2V3_r15.py",
        "_encargo/r17/cotejo_samples256.py",
    ):
        c = run(rel)
        if c != 0:
            rc = c
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
