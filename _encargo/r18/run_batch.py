"""Orquesta gen_fixture, recert, verif --comparar y cotejos."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable


def run(args, cwd=None) -> int:
    print("+", *args)
    r = subprocess.run(args, cwd=str(cwd or ROOT))
    print("rc", r.returncode)
    return r.returncode


def main() -> int:
    rc = 0
    rc |= run([PY, str(ROOT / "_encargo" / "r18" / "gen_fixture_r18.py")])
    rc |= run([PY, str(ROOT / "_encargo" / "r18" / "recert_C2V3_r18.py")])
    verif = ROOT / "_encargo" / "r14" / "verif" / "verif_recert.py"
    outp = ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json"
    with open(outp, "w", encoding="utf-8", newline="\n") as f:
        r = subprocess.run([PY, str(verif), "--comparar"], cwd=str(ROOT), stdout=f, stderr=subprocess.PIPE, text=True)
        print("verif rc", r.returncode)
        if r.stderr:
            print(r.stderr[-2000:])
        rc |= r.returncode
    rc |= run([PY, str(ROOT / "_encargo" / "r17" / "cotejo_samples256.py")])
    rc |= run([PY, str(ROOT / "_encargo" / "r17" / "opus" / "cotejo_independiente_C2V3.py")])
    rc |= run([PY, str(ROOT / "_encargo" / "r18" / "cotejo_recert_vs_verif.py")])
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
