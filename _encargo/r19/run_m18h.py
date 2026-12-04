from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "_encargo" / "r18"))
import mutar_r18 as m

EV = m.EV
old = EV.read_bytes()
s = old.decode("utf-8")
needle = "            if not _sea_class_exact(yv, sb, sea_level_m):\n                return _inconclusive(\"invalid_sea_classification\")\n"
print("n", s.count(needle))
EV.write_bytes(s.replace(needle, "").encode("utf-8"))
try:
    rc, out = m.run_eval(["test_r19_04_fake_umbral_120_o_marea_nunca_pasa"])
    print(out)
    print("rc", rc)
    print("fails", m.fail_names(out))
finally:
    EV.write_bytes(old)
    print("restored", EV.read_bytes() == old)
sys.exit(0 if rc != 0 else 1)
