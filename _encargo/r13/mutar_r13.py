"""Comprueba que los tests r11/r12/r13 matan los mutantes del orquestador (r13).

Uso: python _encargo/r13/mutar_r13.py [ruta_del_arbol]
Sin argumento usa la raiz de este worktree.  Aplica cada mutante a
qa/s_mapa_eval.py, corre los test_r11_*/r12_*/r13_* en un proceso fresco y
restaura.

r13: el control de la marea acepta la marea observada (rango [0,5; 1,0]) con un
tope de variacion entre lecturas consecutivas.  Los mutantes que lo rompen son:
aceptar cualquier valor (sin rango), quitar el tope de salto y volver al 0,0
fijo de la fixture.
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT
QA = WT / "DayZSandbox_dev" / "qa"
EV = QA / "s_mapa_eval.py"
RUNNER = ROOT / "_encargo" / "r13" / "run_r13_tests.py"

M = [
    ("M13a_acepta_cualquier_marea", "    if TIDE_MIN_M <= tide <= TIDE_MAX_M:", "    if True:"),
    ("M13b_sin_tope_salto", "        if prev is not None and abs(tide - prev) > TIDE_MAX_STEP_M:", "        if False:"),
    ("M13c_marea_fija_0", "    if TIDE_MIN_M <= tide <= TIDE_MAX_M:", "    if abs(tide - 0.0) <= 1e-3:"),
]


def main() -> int:
    orig = EV.read_bytes()
    h0 = hashlib.sha256(orig).hexdigest()
    ok = True
    try:
        for mid, old, new in M:
            s = orig.decode("utf-8")
            if s.count(old) != 1:
                print(f"!! {mid}: la cadena no aparece una sola vez")
                ok = False
                continue
            EV.write_bytes(s.replace(old, new).encode("utf-8"))
            r = subprocess.run(
                [sys.executable, "-B", str(RUNNER)],
                cwd=str(QA),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            last = [l for l in (r.stdout + r.stderr).splitlines() if l.startswith(("Ran", "OK", "FAILED"))]
            kills = r.returncode != 0
            print(f"== {mid}: {'MUERE' if kills else 'SOBREVIVE'} rc={r.returncode} {last}")
            if not kills:
                ok = False
            EV.write_bytes(orig)
    finally:
        EV.write_bytes(orig)
        print("restaurado", hashlib.sha256(EV.read_bytes()).hexdigest() == h0)
    print("RESULTADO:", "PASS" if ok else "FALLA")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
