"""Comprueba que los tests r11/r12 matan los mutantes del orquestador (r12).

Uso: python _encargo/r12/mutar_r12.py [ruta_del_arbol]
Sin argumento usa la raiz de este worktree.  Aplica cada mutante a
qa/s_mapa_eval.py, corre los test_r11_* y test_r12_* en un proceso fresco y
restaura.

r12: M07 deja de ser equivalente.  La comprobacion de recuento se movio delante
de ``pre_c - post_c`` y ahora tiene motivo propio (cleanup_count_mismatch); el
test_r12_01 la ejerce, de modo que M07 ya no sobrevive.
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
RUNNER = ROOT / "_encargo" / "r12" / "run_r12_tests.py"

M = [
    ("M02_mar_sin_y", "return y_m <= float(level)", "return True"),
    ("M06_tejado_sin_corte", 'return _inconclusive("fixture_surface_mismatch:P_ROOF")', "pass"),
    ("M07_limpieza_menos", 'if exact_vals["post_count_n"] < exact_vals["pre_count_n"]:', "if False:"),
    ("M09_sin_fugas", "leaked = [r for r in post_refs if r not in seen_pre_ref]", "leaked = []"),
    ("M11_censo_malformado", 'if id_val is None or id_val < 0 or phase not in ("pre", "post"):', "if False:"),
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
