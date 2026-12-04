"""Inspeccion minima del formato de samples.json de r7."""
from __future__ import annotations

import json
from pathlib import Path

P = Path(r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_20261122T133622Z/datos/samples.json")
with open(P, "r", encoding="utf-8") as f:
    data = json.load(f)
print("keys", list(data.keys())[:20])
s = data.get("samples")
print("type samples", type(s), "len", len(s) if hasattr(s, "__len__") else None)
if isinstance(s, list) and s:
    print("first keys", list(s[0].keys()) if isinstance(s[0], dict) else s[0])
    print("first", s[0])
