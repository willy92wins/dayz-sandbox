from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
fx = json.loads((ROOT / "DayZSandbox_dev" / "qa" / "fixtures" / "s_mapa_puntos.json").read_text(encoding="utf-8"))
for pid in ("C1", "C3", "V1", "V2"):
    read = fx["certifying_capture"]["patches"][pid]["feature_locate_op"]["result"]["read"]
    print(pid, "nk", read.get("nk"), "nv6", (read.get("nv") or [None] * 7)[6] if read.get("nv") else None)
