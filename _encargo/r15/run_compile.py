import py_compile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
files = [
    ROOT / "DayZSandbox_dev" / "qa" / "s_mapa_eval.py",
    ROOT / "DayZSandbox_dev" / "qa" / "s_mapa_run.py",
    ROOT / "DayZSandbox_dev" / "qa" / "fake_ext_map.py",
    ROOT / "DayZSandbox_dev" / "qa" / "tests" / "test_s_mapa_offline.py",
    ROOT / "DayZSandbox_dev" / "qa" / "tests" / "test_s_mapa_impl_r3.py",
]
for p in files:
    py_compile.compile(str(p), doraise=True)
    print("ok", p.name)
