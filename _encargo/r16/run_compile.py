from __future__ import annotations

import py_compile
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
files = [
    ROOT / "DayZSandbox_dev" / "qa" / "s_mapa_eval.py",
    ROOT / "DayZSandbox_dev" / "qa" / "s_mapa_run.py",
    ROOT / "DayZSandbox_dev" / "qa" / "fake_ext_map.py",
    ROOT / "DayZSandbox_dev" / "qa" / "tests" / "test_s_mapa_offline.py",
    ROOT / "DayZSandbox_dev" / "qa" / "tests" / "test_s_mapa_impl_r3.py",
    ROOT / "_encargo" / "r16" / "cotejo_independiente_C2V3.py",
    ROOT / "_encargo" / "r14" / "recert_C2V3_r15.py",
    ROOT / "_encargo" / "r15" / "gen_fixture_r15.py",
    ROOT / "_encargo" / "r16" / "mutar_r16.py",
]
for f in files:
    py_compile.compile(str(f), doraise=True)
    print("ok", f.as_posix())
print("compile_ok")
