"""Ejecuta verif_recert --comparar contra artefactos r15."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = r"C:\Python314\python.exe"
script = ROOT / "_encargo" / "r14" / "verif" / "verif_recert.py"
outp = ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json"
log = ROOT / "_encargo" / "r17" / "verif_comparar_out.txt"
cmd = [
    PY,
    str(script),
    "--comparar",
    "--productor",
    str(ROOT / "_encargo" / "r14" / "recert_C2V3_r15.json"),
    "--procedencia",
    str(ROOT / "_encargo" / "r15" / "procedencia_r15.json"),
]
r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
outp.write_text(r.stdout, encoding="utf-8")
log.write_text(r.stdout + "\n---stderr---\n" + r.stderr, encoding="utf-8")
print("exit", r.returncode)
print("stdout_len", len(r.stdout))
sys.exit(r.returncode)
