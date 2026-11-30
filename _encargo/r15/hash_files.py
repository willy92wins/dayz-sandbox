import hashlib
from pathlib import Path

root = Path(__file__).resolve().parents[2]
paths = [
    "DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json",
    "DayZSandbox_dev/qa/s_mapa_eval.py",
    "DayZSandbox_dev/qa/s_mapa_run.py",
    "DayZSandbox_dev/qa/fake_ext_map.py",
    "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c",
    "DayZSandbox_dev/qa/tests/test_s_mapa_offline.py",
    "DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py",
    "_encargo/r15/gen_fixture_r15.py",
    "_encargo/r15/mutar_r15.py",
    "_encargo/r15/procedencia_r15.json",
]
for rel in paths:
    p = root / rel
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    print(f"{h}  {rel}  {p.stat().st_size}")
