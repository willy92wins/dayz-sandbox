from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = [
    "DayZSandbox_dev/qa/s_mapa_eval.py",
    "DayZSandbox_dev/qa/s_mapa_run.py",
    "DayZSandbox_dev/qa/fake_ext_map.py",
    "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c",
    "DayZSandbox_dev/qa/tests/test_s_mapa_offline.py",
    "DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py",
    "DayZSandbox_dev/qa/tests/fixtures/DSBX_QA_X_Map.c.279597c",
    "_encargo/r14/recert_C2V3_r15.py",
    "_encargo/r14/recert_C2V3_r15.json",
    "_encargo/r15/procedencia_r15.json",
    "_encargo/r15/gen_fixture_r15.py",
    "_encargo/r16/cotejo_independiente_C2V3.py",
    "_encargo/r14/verif/verif_recert.py",
    "_encargo/r14/verif/recert_verif_r15_salida.json",
    "_encargo/r17/cotejo_samples256.py",
    "_encargo/r17/cotejo_samples256_salida.json",
    "_encargo/r17/mutar_r17.py",
]


def main() -> None:
    for rel in FILES:
        p = ROOT / rel
        if not p.is_file():
            print("MISSING", rel)
            continue
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        print(f"{h}  {rel}")


if __name__ == "__main__":
    main()
