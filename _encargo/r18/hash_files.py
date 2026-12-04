import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
paths = [
    "_encargo/r14/verif/verif_recert.py",
    "_encargo/r18/cotejo_recert_vs_verif.py",
    "_encargo/r18/gen_fixture_r18.py",
    "_encargo/r18/recert_C2V3_r18.py",
    "_encargo/r18/mutar_r18.py",
    "_encargo/r17/cotejo_samples256.py",
    "_encargo/r17/opus/cotejo_independiente_C2V3.py",
    "DayZSandbox_dev/qa/s_mapa_eval.py",
    "DayZSandbox_dev/qa/s_mapa_run.py",
    "DayZSandbox_dev/qa/tests/test_s_mapa_offline.py",
    "DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json",
    "_encargo/r18/procedencia_r18.json",
    "_encargo/r18/recert_C2V3_r18.json",
    "_encargo/r14/verif/recert_verif_r15_salida.json",
    "_encargo/r17/cotejo_samples256_salida.json",
]
for rel in paths:
    p = ROOT / rel
    if not p.is_file():
        print("MISSING", rel)
        continue
    h = hashlib.sha256(p.read_bytes()).hexdigest()
    print(h, rel)
