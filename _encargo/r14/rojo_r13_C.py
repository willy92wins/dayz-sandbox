"""Corre los tests C (test_r14_01/02/03/08) contra el evaluador de r13.

Copia temporalmente _encargo/r13/_new_s_mapa_eval_backup.py sobre
DayZSandbox_dev/qa/s_mapa_eval.py, corre, restaura el evaluador r14.
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
EV = QA / "s_mapa_eval.py"
R13 = ROOT / "_encargo" / "r13" / "_new_s_mapa_eval_backup.py"
RUNNER = ROOT / "_encargo" / "r14" / "run_r14_tests.py"
C_TESTS = [
    "test_r14_01_hueco_06s_salto_008_pasa",
    "test_r14_02_salto_sobre_tope_inconclusive",
    "test_r14_03_hueco_gt_04s_salto_bajo_no_falso_inconcluso",
    "test_r14_08_tope_unitario",
]


def main() -> int:
    orig = EV.read_bytes()
    h0 = hashlib.sha256(orig).hexdigest()
    try:
        EV.write_bytes(R13.read_bytes())
        r = subprocess.run(
            [sys.executable, "-B", str(RUNNER), *C_TESTS],
            cwd=str(QA),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        print("--- stdout ---")
        print(r.stdout)
        print("--- stderr ---")
        print(r.stderr)
        print("rc", r.returncode)
        outp = ROOT / "_encargo" / "r14" / "rojo_r13_C.txt"
        outp.write_text(
            (r.stdout or "") + "\n" + (r.stderr or "") + f"\nrc={r.returncode}\n",
            encoding="utf-8",
        )
        return r.returncode
    finally:
        EV.write_bytes(orig)
        print("restaurado", hashlib.sha256(EV.read_bytes()).hexdigest() == h0)


if __name__ == "__main__":
    sys.exit(0 if main() != 0 else 1)
