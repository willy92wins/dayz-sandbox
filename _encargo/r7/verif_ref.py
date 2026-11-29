import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))
import s_mapa_eval  # noqa: E402

REF = ROOT / "_encargo" / "r7" / "ref"

with open(REF / "seleccion_final.json", "r", encoding="utf-8") as f:
    sel = json.load(f)
with open(REF / "p_ground_final.json", "r", encoding="utf-8") as f:
    pg = json.load(f)

ymin = float(sel["rango_global"]["y_min_m"])
ymax = float(sel["rango_global"]["y_max_m"])

for pid, p in sel["parches"].items():
    roi = p["roi_px"]
    wroi = p["world_roi_m"]
    kind = p["feature_kind"]
    s = p["samples_256"]
    lumas = [s_mapa_eval.quantize_luma(float(y), float(sb), ymin, ymax) for y, sb in s]
    img = s_mapa_eval.detect_image_feature(lumas, roi, kind)
    world = s_mapa_eval.locate_world_feature_from_patch(s, wroi, kind, 0.0)
    cx, cz, cu, cv = p["certificadas_xzuv"]
    print(f"--- {pid} {kind} roi={roi} wroi={wroi}")
    print(f"  img_det={img}  cert_uv=({cu},{cv})")
    if world is None:
        print("  WORLD DETECTOR NONE")
        continue
    print(f"  world_det x={world['srv_x_m']:.6f} y={world['srv_y_m']:.6f} z={world['srv_z_m']:.6f}")
    print(f"  cert xz=({cx},{cz})  dx={world['srv_x_m']-cx:.6f} dz={world['srv_z_m']-cz:.6f}")
    print(f"  prominence={world['prominence_m']}")
    if img is not None:
        print(f"  img dx={img[0]-cu:.6f} dy={img[1]-cv:.6f}")
    # triangulacion de celdas interiores
    counts = {}
    for r in range(1, 15):
        for c in range(1, 15):
            cell = s_mapa_eval._patch_cell(s, roi, wroi[0] + 3.75 * (c + 0.25), wroi[3] - 3.75 * (r + 0.25))
            if cell is None:
                continue
            a, b, cc, d, fx, fy = cell
            if fx >= fy:
                t_ad = a + (b - a) * fx + (d - b) * fy
            else:
                t_ad = a + (cc - a) * fy + (d - cc) * fx
            if fx + fy <= 1.0:
                t_bc = a + (b - a) * fx + (cc - a) * fy
            else:
                t_bc = d + (cc - d) * (1.0 - fx) + (b - d) * (1.0 - fy)
            if abs(t_ad - t_bc) < 1e-9:
                counts["igual"] = counts.get("igual", 0) + 1
            elif t_ad > t_bc:
                counts["a-d"] = counts.get("a-d", 0) + 1
            else:
                counts["b-c"] = counts.get("b-c", 0) + 1
    print(f"  triangulacion celdas: {counts}")

print("=== P_GROUND")
roi = pg["roi_px"]
s = pg["samples_256"]
ys = [float(v[0]) for v in s]
print(f"roi={roi} y_centro={pg['y_centro_m']} y_min={min(ys)} y_max={max(ys)} u={pg['u']} v={pg['v']}")
# celda central: fila 8, columna 8 -> u=roi[0]+8, v=roi[1]+8
u = roi[0] + 8
v = roi[1] + 8
x = 3.75 * u
z = 15360.0 - 3.75 * v
print(f"centro x={x} z={z}")
print(f"interp={s_mapa_eval.interpolate_patch_surface(s, roi, x, z)}")
print(f"bounds={s_mapa_eval.triangulation_surface_bounds(s, roi, x, z)}")
counts = {}
for r in range(1, 15):
    for c in range(1, 15):
        cell = s_mapa_eval._patch_cell(s, roi, 3.75 * (roi[0] + c + 0.25), 15360.0 - 3.75 * (roi[1] + r + 0.25))
        a, b, cc, d, fx, fy = cell
        if fx >= fy:
            t_ad = a + (b - a) * fx + (d - b) * fy
        else:
            t_ad = a + (cc - a) * fy + (d - cc) * fx
        if fx + fy <= 1.0:
            t_bc = a + (b - a) * fx + (cc - a) * fy
        else:
            t_bc = d + (cc - d) * (1.0 - fx) + (b - d) * (1.0 - fy)
        if abs(t_ad - t_bc) < 1e-9:
            counts["igual"] = counts.get("igual", 0) + 1
        elif t_ad > t_bc:
            counts["a-d"] = counts.get("a-d", 0) + 1
        else:
            counts["b-c"] = counts.get("b-c", 0) + 1
print(f"triangulacion: {counts}")
