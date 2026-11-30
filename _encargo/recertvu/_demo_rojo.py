"""Demuestra que tests de test_s_mapa_recert_recertvu.py se ponen ROJOS al
revertir la comprobacion que cubren. Restaura siempre el fichero original."""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
RECERT = ROOT / "_encargo" / "recertvu" / "recert_V1V2.py"
RECERT_JSON = ROOT / "_encargo" / "recertvu" / "recert_V1V2.json"
FIXTURE_PATH = QA / "fixtures" / "s_mapa_puntos.json"
PY = r"C:\Python314\python.exe"
STEP_M = 3.75
TEST = "qa/tests/test_s_mapa_recert_recertvu.py::RecertV1V2Tests::"
TEST_FX = TEST + "test_fixture_regenerada_v1v2_256_y_centro"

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
    (
        "a_req_tol_revertido",
        TEST + "test_colocacion_desplazada_falla",
        "REQ_TOL_M = 1e-6",
        "REQ_TOL_M = 1e9  # revertido",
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
    results: list[tuple[str, bool]] = []

    def note(mid: str, red: bool, tail: str) -> None:
        results.append((mid, red))
        print(f"{mid}: {'ROJO' if red else 'VERDE (no reverted?)'} -> {tail}")

    try:
        for mid, node, old, new in MUTS:
            src = orig.decode("utf-8")
            if src.count(old) != 1:
                print(f"!! {mid}: cadena {old!r} aparece {src.count(old)} veces")
                results.append((mid, False))
                continue
            RECERT.write_bytes(src.replace(old, new, 1).encode("utf-8"))
            passed, tail = run_test(node)
            note(mid, not passed, tail)
            RECERT.write_bytes(orig)

        # (e): apuntar el test a la fixture vieja de e5af606
        fx_e5af606 = subprocess.run(
            ["git", "-c", "core.autocrlf=false", "show", "e5af606:DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json"],
            cwd=str(ROOT),
            capture_output=True,
        ).stdout
        with tempfile.TemporaryDirectory() as tmp:
            old_path = Path(tmp) / "s_mapa_puntos_e5af606.json"
            old_path.write_bytes(fx_e5af606)
            passed, tail = run_test(TEST_FX, env={"DAYZ_RECERT_FIXTURE": str(old_path)})
            note("e_fixture_e5af606", not passed, tail)

        # (e): fixture con certified_z_m de V2 movido +3.75
        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        for p in fixture["verification_points"]:
            if p["point_id"] == "V2":
                p["certified_z_m"] = float(p["certified_z_m"]) + STEP_M
        with tempfile.TemporaryDirectory() as tmp:
            fx_path = Path(tmp) / "s_mapa_puntos_v2_z_mas_375.json"
            fx_path.write_text(json.dumps(fixture), encoding="utf-8")
            passed, tail = run_test(TEST_FX, env={"DAYZ_RECERT_FIXTURE": str(fx_path)})
            note("e_fixture_v2_z_mas_375", not passed, tail)

        # (e): recert con puntos.V2.certified_z_m movido +3.75
        recert = json.loads(RECERT_JSON.read_text(encoding="utf-8"))
        recert["puntos"]["V2"]["certified_z_m"] = (
            float(recert["puntos"]["V2"]["certified_z_m"]) + STEP_M
        )
        with tempfile.TemporaryDirectory() as tmp:
            rc_path = Path(tmp) / "recert_V1V2_v2_z_mas_375.json"
            rc_path.write_text(json.dumps(recert), encoding="utf-8")
            passed, tail = run_test(TEST_FX, env={"DAYZ_RECERT_JSON": str(rc_path)})
            note("e_recert_v2_z_mas_375", not passed, tail)
    finally:
        RECERT.write_bytes(orig)
        print("restaurado:", hashlib.sha256(RECERT.read_bytes()).hexdigest() == hashlib.sha256(orig).hexdigest())

    reds = sum(1 for _mid, red in results if red)
    total = len(results)
    todos = total > 0 and reds == total
    print(f"RESULTADO: {reds}/{total} rojos -> {'TODOS_ROJOS' if todos else 'ALGUNO_NO_ROJO'}")
    return 0 if todos else 1


if __name__ == "__main__":
    sys.exit(main())
