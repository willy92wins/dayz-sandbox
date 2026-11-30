"""Guarda stdout de verif_recert --comparar en recert_verif_r15_salida.json."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
script = ROOT / "_encargo" / "r14" / "verif" / "verif_recert.py"
outp = ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json"
copy = ROOT / "_encargo" / "r18" / "recert_verif_r15_salida.json"
r = subprocess.run(
    [sys.executable, str(script), "--comparar"],
    cwd=str(ROOT),
    capture_output=True,
)
if r.returncode != 0:
    sys.stderr.buffer.write(r.stderr)
    raise SystemExit(r.returncode)
outp.write_bytes(r.stdout)
copy.write_bytes(r.stdout)
print("wrote", outp, "bytes", len(r.stdout))
