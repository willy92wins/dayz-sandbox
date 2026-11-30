"""Marca capture_kind en procedencia_r15.json sin reformatear de mas."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
P = ROOT / "_encargo" / "r15" / "procedencia_r15.json"

CITA = (
    "C2 y V3, con `REGLA_COSTAS_r7` (sha256 "
    "`2036b16d61e35c6bcb70e5bfb523908ac52ac033ea3c67fcb23996bd08725a9b`) "
    "y la tierra a 1,20 m o mas: se juzgan con los datos de la r7 "
    "(15 sesiones, 47 249 puntos). El detector de costa solo mira la "
    "linea central del parche, que es la del transecto y ya esta medida."
)


def main() -> None:
    data = json.loads(P.read_text(encoding="utf-8"))
    data["c2v3_capture_kind"] = "derived_from_ground_query"
    data["c2v3_derived_from"] = {
        "run": "run_20261129T012637Z",
        "samples_sha256": "ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9",
        "marea_constante_m": 1.0,
        "stamp_head_hello": "copiados del commit base 4297059",
    }
    data["regla_tierra_cita_literal"] = CITA
    data["regla_tierra_interpretacion"] = "linea_central"
    last = data["sesiones"][-1]
    if last["run"] == "run_20261129T012637Z":
        last["git_head"] = None
        last["probe_stamp"] = None
        last["sin_stamp_ni_git"] = True
        last["nota"] = (
            "Sesion nueva: ground_query, no world_read in-game. "
            "No tiene stamp ni git de sonda. capture_kind=derived_from_ground_query"
        )
    P.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print("ok", last["run"], data["c2v3_capture_kind"])


if __name__ == "__main__":
    main()
