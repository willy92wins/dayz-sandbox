import json
import math
import sys

path = r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_20261122T133622Z/datos/samples.json"
with open(path, "r", encoding="utf-8") as f:
    data = json.load(f)
print(type(data))
if isinstance(data, dict):
    print("keys", list(data.keys())[:20])
    for k in list(data.keys())[:5]:
        v = data[k]
        print(k, type(v), (len(v) if hasattr(v, "__len__") else v))
    samples = data.get("samples") or data.get("muestras")
else:
    samples = data
print("n", len(samples))
print("first", json.dumps(samples[0])[:600])
