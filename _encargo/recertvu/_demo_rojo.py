"""Demuestra que tests de test_s_mapa_recert_recertvu.py se ponen ROJOS al
revertir la comprobacion que cubren. Restaura siempre el fichero original.

Un mutante cuenta como ROJO solo si pytest devolvio ``rc == 1`` Y la salida
contiene ``1 failed`` Y el test objetivo en una linea ``FAILED`` Y NO es un
fallo de ejecucion (``No module named`` ni error/errores de coleccion). En
cualquier otro caso es ``NO_EJECUTADO`` y el resultado global es
``ALGUNO_NO_ROJO`` con ``rc != 0``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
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
TEST_REQ = TEST + "test_recert_json_req_coherente"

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
    (
        "v_offset_duplicado_revertido",
        TEST + "test_colocacion_desplazada_falla",
        "            if off in by_offset:",
        "            if False:  # revertido: no rechaza offset duplicado",
    ),
    (
        "vii_huerfanas_revertido",
        TEST + "test_colocacion_desplazada_falla",
        "    if orphan_places:",
        "    if False:  # revertido: no rechaza colocaciones huerfanas",
    ),
]


def run_test(node: str, env=None) -> tuple[int, str]:
    e = dict(os.environ)
    if env:
        e.update(env)
    r = subprocess.run(
        [PY, "-m", "pytest", node, "-q", "-rf", "-p", "no:cacheprovider"],
        cwd=str(ROOT / "DayZSandbox_dev"),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=e,
    )
    return r.returncode, (r.stdout + r.stderr)


def _is_collection_error(output: str) -> bool:
    low = output.lower()
    return (
        "No module named" in output
        or "error collecting" in low
        or "errors during collection" in low
        or re.search(r"^ERRORS?$", output, re.MULTILINE) is not None
    )


def classify(node: str, rc: int, output: str) -> tuple[bool, str]:
    """ROJO solo si el test objetivo falla de verdad (no un error de coleccion)."""
    if "No module named" in output:
        return False, "NO_EJECUTADO(No module named)"
    if _is_collection_error(output):
        return False, "NO_EJECUTADO(error de coleccion)"
    if rc != 1:
        return False, f"NO_EJECUTADO(rc={rc})"
    if "1 failed" not in output:
        return False, "NO_EJECUTADO(sin '1 failed')"
    if f"FAILED {node}" not in output:
        return False, "NO_EJECUTADO(sin 'FAILED <test>')"
    return True, "ROJO"


def _tail(output: str) -> str:
    out = output.strip().splitlines()
    return out[-1] if out else ""


def main() -> int:
    orig = RECERT.read_bytes()
    results: list[tuple[str, bool]] = []

    def note(mid: str, red: bool, detail: str, output: str) -> None:
        results.append((mid, red))
        print(f"{mid}: {'ROJO' if red else detail} -> {_tail(output)}")

    try:
        for mid, node, old, new in MUTS:
            src = orig.decode("utf-8")
            if src.count(old) != 1:
                print(f"!! {mid}: cadena {old!r} aparece {src.count(old)} veces")
                results.append((mid, False))
                continue
            RECERT.write_bytes(src.replace(old, new, 1).encode("utf-8"))
            rc, output = run_test(node)
            red, detail = classify(node, rc, output)
            note(mid, red, detail, output)
            RECERT.write_bytes(orig)

        # (e): apuntar el test a la fixture vieja de e5af606. ``git show`` con
        # check=True y salida no vacia; si falla, abortar con error.
        try:
            git_show = subprocess.run(
                [
                    "git",
                    "-c",
                    "core.autocrlf=false",
                    "show",
                    "e5af606:DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json",
                ],
                cwd=str(ROOT),
                capture_output=True,
                check=True,
            )
            fx_e5af606 = git_show.stdout
        except subprocess.CalledProcessError as exc:
            raise SystemExit(f"ERROR: git show e5af606 fallo (rc={exc.returncode}): {exc.stderr!r}")
        if not fx_e5af606:
            raise SystemExit("ERROR: git show e5af606 devolvio salida vacia")
        with tempfile.TemporaryDirectory() as tmp:
            old_path = Path(tmp) / "s_mapa_puntos_e5af606.json"
            old_path.write_bytes(fx_e5af606)
            rc, output = run_test(TEST_FX, env={"DAYZ_RECERT_FIXTURE": str(old_path)})
            red, detail = classify(TEST_FX, rc, output)
            note("e_fixture_e5af606", red, detail, output)

        # (e): fixture con certified_z_m de V2 movido +3.75
        fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        for p in fixture["verification_points"]:
            if p["point_id"] == "V2":
                p["certified_z_m"] = float(p["certified_z_m"]) + STEP_M
        with tempfile.TemporaryDirectory() as tmp:
            fx_path = Path(tmp) / "s_mapa_puntos_v2_z_mas_375.json"
            fx_path.write_text(json.dumps(fixture), encoding="utf-8")
            rc, output = run_test(TEST_FX, env={"DAYZ_RECERT_FIXTURE": str(fx_path)})
            red, detail = classify(TEST_FX, rc, output)
            note("e_fixture_v2_z_mas_375", red, detail, output)

        # (e): recert con puntos.V2.certified_z_m movido +3.75
        recert = json.loads(RECERT_JSON.read_text(encoding="utf-8"))
        recert["puntos"]["V2"]["certified_z_m"] = (
            float(recert["puntos"]["V2"]["certified_z_m"]) + STEP_M
        )
        with tempfile.TemporaryDirectory() as tmp:
            rc_path = Path(tmp) / "recert_V1V2_v2_z_mas_375.json"
            rc_path.write_text(json.dumps(recert), encoding="utf-8")
            rc, output = run_test(TEST_FX, env={"DAYZ_RECERT_JSON": str(rc_path)})
            red, detail = classify(TEST_FX, rc, output)
            note("e_recert_v2_z_mas_375", red, detail, output)

        # B3: rojo de datos del JSON del recert. Todas las colocaciones con
        # ``req_*`` centradas salvo ``V2[offset 0].req_z_m = cert + 100`` -> el
        # test no-xfail ``test_recert_json_req_coherente`` tiene que fallar.
        recert_req = json.loads(RECERT_JSON.read_text(encoding="utf-8"))
        for label in ("V1", "V2"):
            p = recert_req["puntos"][label]
            cx = float(p["certified_x_m"])
            cz = float(p["certified_z_m"])
            kind = p["feature_kind"]
            for c in p["colocaciones"]:
                off = c["offset_cells"]
                if kind == "coast_ns":
                    ex, ez = cx, cz + off * STEP_M
                else:
                    ex, ez = cx + off * STEP_M, cz
                c["req_x_m"] = ex
                c["req_z_m"] = ez
        v2 = recert_req["puntos"]["V2"]
        for c in v2["colocaciones"]:
            if c["offset_cells"] == 0:
                c["req_z_m"] = float(v2["certified_z_m"]) + 100.0
        with tempfile.TemporaryDirectory() as tmp:
            req_path = Path(tmp) / "recert_V1V2_req_v2_z_mas_100.json"
            req_path.write_text(json.dumps(recert_req), encoding="utf-8")
            rc, output = run_test(TEST_REQ, env={"DAYZ_RECERT_JSON": str(req_path)})
            red, detail = classify(TEST_REQ, rc, output)
            note("b3_recert_json_req_v2_z_mas_100", red, detail, output)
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
