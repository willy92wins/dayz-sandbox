"""Comprueba que los tests r14 matan los mutantes del orquestador (r14).

Uso: python _encargo/r14/mutar_r14.py [ruta_del_arbol]
Sin argumento usa la raiz de este worktree.  Aplica cada mutante a
qa/s_mapa_eval.py, corre los test_r14_* (y test_r9_02_b) en un proceso fresco y
restaura.

r14: mar fijo en 1,0 para clasificar; marea observada en [0,5; 1,0] con tope
normalizado por dt.  Los mutantes: sea_b siempre 1; sea_b siempre 0; nivel
fijo 0,0; clasificar con la marea (sonda vieja); aceptar marea fuera de rango;
quitar el tope de salto.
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
RUNNER = ROOT / "_encargo" / "r14" / "run_r14_tests.py"

M = [
    (
        "M14a_sea_b_siempre_1",
        "    if sea_b == 1.0:\n        return y_m <= float(level)",
        "    if sea_b == 1.0:\n        return True",
    ),
    (
        "M14b_sea_b_siempre_0",
        "    if sea_b == 0.0:\n        return y_m > float(level)",
        "    if sea_b == 0.0:\n        return True",
    ),
    (
        "M14c_nivel_fijo_0",
        "    if TIDE_MIN_M <= tide <= TIDE_MAX_M:",
        "    if abs(tide - 0.0) <= 1e-3:",
    ),
    (
        "M14d_sonda_vieja_clasifica_con_marea",
        "            if not _sea_class_exact(yv, sb, sea_level_m):",
        "            if not _sea_class_exact(yv, sb, float(u_read[\"num\"].get(\"sea_level_m\") or 0.0)):",
    ),
    (
        "M14e_marea_fuera_rango",
        "    if TIDE_MIN_M <= tide <= TIDE_MAX_M:",
        "    if True:",
    ),
    (
        "M14f_sin_tope_salto",
        "            if abs(tide - prev) > cap:",
        "            if False:",
    ),
]


def main() -> int:
    orig = EV.read_bytes()
    h0 = hashlib.sha256(orig).hexdigest()
    ok = True
    try:
        for mid, old, new in M:
            s = orig.decode("utf-8")
            n = s.count(old)
            if n < 1:
                print(f"!! {mid}: la cadena no aparece")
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
            print(f"== {mid}: {'MUERE' if kills else 'SOBREVIVE'} rc={r.returncode} n={n} {last}")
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
