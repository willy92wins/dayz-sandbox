import json, glob
from pathlib import Path
R = json.load(open(r"C:/tmp/dsbx-sp-s-mapa-oraculo/_encargo/r14/recogida_C2V3.json", encoding="utf-8"))
falt = {k: set(tuple(float(t) for t in (s.split() if isinstance(s, str) else s)) for s in v["muestras_faltan_xz"]) for k, v in R["parches"].items()}
tot = {k: 0 for k in falt}
for f in sorted(glob.glob(r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_*/datos/samples.json")):
    d = json.load(open(f, encoding="utf-8"))
    rows = d if isinstance(d, list) else d.get("samples", d.get("muestras", []))
    found = {k: 0 for k in falt}
    for r in rows:
        if isinstance(r, dict):
            x = r.get("x", r.get("x_m")); z = r.get("z", r.get("z_m"))
        else:
            x, z = r[0], r[1]
        if x is None: continue
        for k in falt:
            if (round(float(x), 3), round(float(z), 3)) in falt[k]:
                found[k] += 1
    print(Path(f).parent.parent.name, len(rows), found)
    for k in found: tot[k] += found[k]
print("TOTAL cubiertas de las faltantes", tot, {k: len(v) for k, v in falt.items()})