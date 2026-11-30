import json
from pathlib import Path

p = Path("C:/tmp/dsbx-sp-s-mapa-impl24/DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json")
data = json.loads(p.read_text(encoding="utf-8"))
cap = data.get("certifying_capture") or {}
ys = []
band = []
for pid, patch in (cap.get("patches") or {}).items():
    for i, s in enumerate(patch.get("samples_256") or []):
        y, sb = float(s[0]), float(s[1])
        ys.append((pid, i, y, sb))
        if 0.0 < y <= 1.0:
            band.append((pid, i, y, sb))
for sid, s in (cap.get("surfaces") or {}).items():
    if isinstance(s, dict) and "terrain_y_m" in s:
        y = float(s["terrain_y_m"])
        ys.append((sid, -1, y, None))
        if 0.0 < y <= 1.0:
            band.append((sid, -1, y, None))
print("n", len(ys), "ymin", min(t[2] for t in ys), "ymax", max(t[2] for t in ys))
print("in_(0,1]", len(band))
for row in band[:40]:
    print(row)
