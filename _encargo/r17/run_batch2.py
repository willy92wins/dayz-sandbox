from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = r"C:\Python314\python.exe"


def run(rel: str) -> int:
    p = ROOT / rel
    r = subprocess.run([PY, str(p)], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("==", rel, "exit", r.returncode)
    sys.stdout.write((r.stdout or "")[-3000:])
    if r.stderr:
        sys.stdout.write((r.stderr or "")[-1500:])
    return r.returncode


def main() -> int:
    src = ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json"
    shutil.copyfile(src, ROOT / "_encargo" / "r17" / "recert_verif_r15_salida.json")
    rc = run("_encargo/r14/recert_C2V3_r15.py")
    rc2 = run("_encargo/r16/cotejo_independiente_C2V3.py")
    return rc or rc2


if __name__ == "__main__":
    raise SystemExit(main())
