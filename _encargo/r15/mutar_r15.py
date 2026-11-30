"""Mutantes r15 (condicion 3 del Auditor) sobre s_mapa_eval.py.

Uso: python _encargo/r15/mutar_r15.py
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

RUNNER = ROOT / "_encargo" / "r15" / "run_r15_tests.py"

M = [
    (
        "M15a_sea_b_siempre_1",
        "    if sea_b == 1.0:\n        return y_m <= float(level)",
        "    if sea_b == 1.0:\n        return True",
    ),
    (
        "M15b_sea_b_siempre_0",
        "    if sea_b == 0.0:\n        return y_m > float(level)",
        "    if sea_b == 0.0:\n        return True",
    ),
    (
        "M15c_nivel_fijo_0",
        "    if not _is_finite_num(sea_level_raw) or float(sea_level_raw) != 1.0:",
        "    if not _is_finite_num(sea_level_raw) or float(sea_level_raw) not in (0.0, 1.0):",
    ),
    (
        "M15d_sonda_vieja_clasifica_con_marea",
        "            if not _sea_class_exact(yv, sb, sea_level_m):",
        "            if not _sea_class_exact(yv, sb, float(u_read[\"num\"].get(\"sea_level_m\") or 0.0)):",
    ),
    (
        "M15e_marea_fuera_rango",
        "    return TIDE_MIN_M <= tide <= TIDE_MAX_M",
        "    return True",
    ),
    (
        "M15f_salto_marea_sin_tope",
        "                if not math.isfinite(cap) or abs(tide - prev) > cap:",
        "                if False:",
    ),
]


def main() -> int:
    orig = EV.read_bytes()
    h0 = hashlib.sha256(orig).hexdigest()
    ok = True
    py = r"C:\Python314\python.exe"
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
                [py, "-B", str(RUNNER)],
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
