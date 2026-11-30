import json
STEP, WORLD = 3.75, 15360.0
patches = {"C2": (3960, 545), "V3": (3533, 1272)}  # roi_px[0:2] de la adenda del 24-nov (a): C2 nsR04C31, V3 ewR10C27
pts = []
for pid, (u0, v0) in patches.items():
    for r in range(16):
        for c in range(16):
            pts.append({"id": f"{pid}:r{r:02d}c{c:02d}", "x": STEP * (u0 + c), "z": WORLD - STEP * (v0 + r),
                        "label": {"kind": "patch", "point": pid, "r": r, "c": c, "u0": u0, "v0": v0}})
out = {"session": "recogida_C2V3_r14", "rule": "adenda 24-nov (a): C2 nsR04C31 t40 y V3 ewR10C27 t84, 256 puntos por parche, x=3,75(u0+c), z=15360-3,75(v0+r)", "points": pts}
json.dump(out, open(r"C:/tmp/dsbx-sp-s-mapa-oraculo/_encargo/r14/puntos_recogida_C2V3.json", "w"), indent=1)
print(len(pts), pts[0], pts[-1]["id"])