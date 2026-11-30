"""Demuestra que tests de test_s_mapa_recert_recertvu.py se ponen ROJOS al
revertir la comprobacion que cubren. Restaura siempre el fichero original."""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
RECERT = ROOT / "_encargo" / "recertvu" / "recert_V1V2.py"
PY = r"C:\Python314\python.exe"
TEST = "qa/tests/test_s_mapa_recert_recertvu.py::RecertV1V2Tests::"

MUTS = [
    (
        "b_matriz_distinta",
        TEST + "test_matriz_distinta_en_una_sesion_falla",
        "        if per_session[s] != base:",
        "        if False:  # revertido: no compara matrices",
    ),
    (
        "c_colocacion_elevada",
        TEST + "test_colocacion_elevada_falla",
        '            if p.get("elevated") is not False:',
        "            if False:  # revertido: no mira elevated",
    ),
    (
        "d_una_sola_sesion",
        TEST + "test_una_sola_sesion_falla",
        "MIN_SESSIONS = 2",
        "MIN_SESSIONS = 1  # revertido",
    ),
]


def run_test(node: str, env=None) -> tuple[bool, str]:
    e = dict(os.environ)
    if env:
        e.update(env)
    r = subprocess.run(
        [PY, "-m", "pytest", node, "-q", "-p", "no:cacheprovider"],
        cwd=str(ROOT / "DayZSandbox_dev"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=e,
    )
    out = (r.stdout + r.stderr).strip().splitlines()
    tail = out[-1] if out else ""
    return r.returncode == 0, tail


def main() -> int:
    orig = RECERT.read_bytes()
    ok = True
    try:
        for mid, node, old, new in MUTS:
            src = orig.decode("utf-8")
            if src.count(old) != 1:
                print(f"!! {mid}: cadena {old!r} aparece {src.count(old)} veces")
                ok = False
                continue
            RECERT.write_bytes(src.replace(old, new, 1).encode("utf-8"))
            passed, tail = run_test(node)
            print(f"{mid}: {'VERDE (no reverted?)' if passed else 'ROJO'} -> {tail}")
            if passed:
                ok = False
            RECERT.write_bytes(orig)
        # (e): apuntar el test a la fixture vieja de HEAD
        old_fx = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "show", "HEAD:DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json"],
            cwd=str(ROOT),
            capture_output=True,
        ).stdout
        with tempfile.TemporaryDirectory() as tmp:
            old_path = Path(tmp) / "s_mapa_puntos_HEAD.json"
            old_path.write_bytes(old_fx)
            passed, tail = run_test(
                TEST + "test_fixture_regenerada_v1v2_256_y_centro",
                env={"DAYZ_RECERT_FIXTURE": str(old_path)},
            )
            print(f"e_fixture_vieja: {'VERDE (no reverted?)' if passed else 'ROJO'} -> {tail}")
            if passed:
                ok = False
    finally:
        RECERT.write_bytes(orig)
        print("restaurado:", hashlib.sha256(RECERT.read_bytes()).hexdigest() == hashlib.sha256(orig).hexdigest())
    print("RESULTADO:", "CUATRO_ROJOS" if ok else "ALGUNO_NO_ROJO")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
