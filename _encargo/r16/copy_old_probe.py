"""Copia la sonda 279597c a qa/tests/fixtures y retira test_s_mapa_impl_r2.py."""
from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
src = ROOT / "_encargo" / "impl2" / "DSBX_QA_X_Map.c.base279597c"
dest_dir = ROOT / "DayZSandbox_dev" / "qa" / "tests" / "fixtures"
dest_dir.mkdir(parents=True, exist_ok=True)
dest = dest_dir / "DSBX_QA_X_Map.c.279597c"
if not src.is_file():
    raise SystemExit(f"falta {src}")
shutil.copyfile(src, dest)
h = hashlib.sha256(dest.read_bytes()).hexdigest()
meta = dest_dir / "DSBX_QA_X_Map.c.279597c.sha256"
meta.write_text(h + "\n", encoding="utf-8")
print("probe", dest.as_posix(), h)
r2 = ROOT / "DayZSandbox_dev" / "qa" / "tests" / "test_s_mapa_impl_r2.py"
if r2.is_file():
    r2.unlink()
    print("retirado", r2.as_posix())
else:
    print("r2 ya no estaba")
