import glob
import json
import os

root = r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda"
corners = [(13916.25, 13683.75), (13920.0, 13683.75), (13916.25, 13680.0), (13920.0, 13680.0)]
found = {}
for p in glob.glob(os.path.join(root, "run_*", "datos", "samples.json")):
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    for s in data.get("samples", []):
        for c in corners:
            if abs(s["x"] - c[0]) < 1e-3 and abs(s["z"] - c[1]) < 1e-3:
                found.setdefault(c, []).append((os.path.basename(os.path.dirname(os.path.dirname(p))), s["y"], s.get("profile")))
for c in corners:
    print(c, found.get(c))
