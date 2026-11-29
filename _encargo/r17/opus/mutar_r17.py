"""Mutantes r17: todos los de r16 + M16d en todas las apariciones y nuevos."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
EV = QA / "s_mapa_eval.py"
FAKE = QA / "fake_ext_map.py"
PROBE = QA / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Map.c"
PY = r"C:\Python314\python.exe"

EVAL_TESTS = [
    "test_r14_04_sea_b_siempre_1",
    "test_r14_05_sea_b_siempre_0",
    "test_r9_02_d_controles",
    "test_r14_06_sonda_vieja_entre_marea_y_1",
    "test_r14_07_marea_fuera_rango",
    "test_r15_01_dt_06s_salto_015_inconclusive",
]
IMPL_CMD = [PY, "-m", "unittest", "qa.tests.test_s_mapa_impl_r3", "-v"]


def run_eval(names: list[str]) -> tuple[int, str]:
    cmd = [PY, "-B", str(ROOT / "_encargo" / "r16" / "run_named_offline.py"), *names]
    r = subprocess.run(cmd, cwd=str(QA), capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


def run_impl() -> tuple[int, str]:
    r = subprocess.run(IMPL_CMD, cwd=str(QA.parent), capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout + r.stderr


def fail_names(out: str) -> list[str]:
    found = []
    for m in re.finditer(r"^FAIL: (\S+)", out, re.M):
        found.append(m.group(1))
    for m in re.finditer(r"^ERROR: (\S+)", out, re.M):
        found.append(m.group(1))
    return found


M = [
    (
        "M16a_sea_b_siempre_1",
        EV,
        "    if sea_b == 1.0:\n        return y_m <= float(level)",
        "    if sea_b == 1.0:\n        return True",
        "eval",
        EVAL_TESTS,
        "clasificacion sea_b=1 siempre verdadera",
        False,
    ),
    (
        "M16b_sea_b_siempre_0",
        EV,
        "    if sea_b == 0.0:\n        return y_m > float(level)",
        "    if sea_b == 0.0:\n        return True",
        "eval",
        EVAL_TESTS,
        "clasificacion sea_b=0 siempre verdadera",
        False,
    ),
    (
        "M16c_nivel_fijo_0",
        EV,
        "    if not _is_finite_num(sea_level_raw) or float(sea_level_raw) != 1.0:",
        "    if not _is_finite_num(sea_level_raw) or float(sea_level_raw) not in (0.0, 1.0):",
        "eval",
        EVAL_TESTS,
        "acepta fixture a 0,0",
        False,
    ),
    (
        "M16d_sonda_vieja_clasifica_con_marea",
        EV,
        "            if not _sea_class_exact(yv, sb, sea_level_m):",
        "            if not _sea_class_exact(yv, sb, float(u_read[\"num\"].get(\"sea_level_m\") or 0.0)):",
        "eval",
        EVAL_TESTS,
        "clasifica con marea viva (parche y malla)",
        True,
    ),
    (
        "M16e_marea_fuera_rango",
        EV,
        "    return TIDE_MIN_M <= tide <= TIDE_MAX_M",
        "    return True",
        "eval",
        EVAL_TESTS,
        "acepta marea fuera de [0,5;1,0]",
        False,
    ),
    (
        "M16f_salto_marea_sin_tope",
        EV,
        "                if not math.isfinite(cap) or abs(tide - prev) > cap:",
        "                if False:",
        "eval",
        EVAL_TESTS,
        "no aplica tope de salto",
        False,
    ),
    (
        "M16g_tope_fijo_005",
        EV,
        "    return max(TIDE_MAX_STEP_M, TIDE_RATE_M_S * float(dt_s))",
        "    return TIDE_MAX_STEP_M",
        "eval",
        ["test_r14_08_tope_unitario", "test_r15_01_dt_06s_salto_015_inconclusive"],
        "tope fijo 0,05 sin normalizar por dt",
        False,
    ),
    (
        "M16h_constante_sonda_0",
        PROBE,
        "static const float DSBX_QA_SEA_CLASS_M = 1.0;",
        "static const float DSBX_QA_SEA_CLASS_M = 0.0;",
        "impl",
        [],
        "constante de la sonda a 0,0",
        False,
    ),
    (
        "M16i_prom_con_marea_locate",
        FAKE,
        "                prom = yland - SEA_CLASS_M",
        "                prom = yland - float(self._tide_m())",
        "impl",
        [],
        "prom con marea en locate del fake",
        False,
    ),
    (
        "M17a_seab_offset",
        PROBE,
        "if (y <= DSBX_QA_SEA_CLASS_M)",
        "if (y <= DSBX_QA_SEA_CLASS_M - 0.5)",
        "impl",
        [],
        "SeaB con constante menos 0,5",
        False,
    ),
    (
        "M17b_prom_alias_seaLevel",
        PROBE,
        "prom = yland - DSBX_QA_SEA_CLASS_M;",
        "float b = seaLevel;\n\t\t\t\tprom = yland - b;",
        "impl",
        [],
        "prom = yland - b con b=seaLevel",
        False,
    ),
]


def main() -> int:
    orig = {p: p.read_bytes() for p in {EV, FAKE, PROBE}}
    ok = True
    try:
        for mid, path, old, new, kind, names, why, all_occ in M:
            s = orig[path].decode("utf-8")
            n = s.count(old)
            if n < 1:
                print(f"!! {mid}: cadena ausente")
                ok = False
                continue
            if all_occ:
                path.write_bytes(s.replace(old, new).encode("utf-8"))
            else:
                path.write_bytes(s.replace(old, new, 1).encode("utf-8"))
            if kind == "eval":
                rc, out = run_eval(names)
            else:
                rc, out = run_impl()
            kills = rc != 0
            fn = fail_names(out)
            print(f"== {mid}: {'MUERE' if kills else 'SOBREVIVE'} rc={rc} n={n}")
            print(f"   motivo: {why}")
            print(f"   tests: {fn or ['(rc!=0 sin FAIL parseado)']}")
            last = [l for l in out.splitlines() if l.startswith(("Ran", "OK", "FAILED"))]
            print(f"   {last}")
            if not kills:
                ok = False
            path.write_bytes(orig[path])
    finally:
        for p, b in orig.items():
            p.write_bytes(b)
        print("restaurado", all(p.read_bytes() == orig[p] for p in orig))
    print("RESULTADO:", "TODOS_MUEREN" if ok else "ALGUNO_SOBREVIVE")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
