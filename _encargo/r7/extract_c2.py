import json

path = r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_20261122T133622Z/datos/samples.json"
with open(path, "r", encoding="utf-8") as f:
    data = json.load(f)
samples = data["samples"]

target = (13918.10, 13681.90)
best = min(samples, key=lambda s: (s["x"] - target[0]) ** 2 + (s["z"] - target[1]) ** 2)
print("nearest to target", best["x"], best["z"], best["y"], best["profile"], best["region"])

corners = [(13916.25, 13683.75), (13920.0, 13683.75), (13916.25, 13680.0), (13920.0, 13680.0)]
for c in corners:
    near = [s for s in samples if abs(s["x"] - c[0]) < 1e-3 and abs(s["z"] - c[1]) < 1e-3]
    if near:
        s = near[0]
        print("corner", c, "y", s["y"], "profile", s["profile"], "region", s["region"])
    else:
        print("corner", c, "MISSING")
