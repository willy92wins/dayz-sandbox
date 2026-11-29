from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
paths = [
    "DayZSandbox_dev/qa/s_mapa_eval.py",
    "DayZSandbox_dev/qa/s_mapa_run.py",
    "DayZSandbox_dev/qa/f03_common.py",
    "DayZSandbox_dev/qa/fake_ext_map.py",
    "DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json",
    "DayZSandbox_dev/qa/tests/test_s_mapa_offline.py",
    "DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py",
    "_encargo/r18/gen_fixture_r18.py",
    "_encargo/r18/procedencia_r18.json",
    "_encargo/r18/recert_C2V3_r18.py",
    "_encargo/r18/recert_C2V3_r18.json",
    "_encargo/r18/cotejo_recert_vs_verif.py",
    "_encargo/r18/cotejo_recert_vs_verif_salida.json",
    "_encargo/r18/mutar_r18.py",
]
for rel in paths:
    p = ROOT / rel
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    print(f"{h}  {rel}")
