import json
import sys

path = sys.argv[1]
with open(path, "r", encoding="utf-8") as f:
    data = json.load(f)
if "puntos_colocacion" in data:
    for p in data["puntos_colocacion"]:
        print(json.dumps(p, sort_keys=True))
for pid, p in data.get("parches", {}).items():
    print(pid, "roi", p["roi_px"], "world", p["world_roi_m"], "cls", p.get("clasificacion_celdas"))
    print("  samples first:", p["samples_256"][:4], "last:", p["samples_256"][-2:])
