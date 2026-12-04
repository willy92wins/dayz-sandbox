"""Cotejo de las 256 celdas C2/V3 contra samples.json crudos.

No importa gen_fixture_r15, recert_C2V3_r15 ni verif_recert.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = Path(
    r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_20261129T012637Z/datos/samples.json"
)
EXPECTED_SAMPLES_SHA = "ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9"
FIXTURE = ROOT / "DayZSandbox_dev" / "qa" / "fixtures" / "s_mapa_puntos.json"
OUT = ROOT / "_encargo" / "r17" / "cotejo_samples256_salida.json"
SEL = ROOT / "_encargo" / "r7" / "ref" / "seleccion_final.json"
BRIEF_LUMA = {"y_min_m": -11.17496109008789, "y_max_m": 6.0}
SEA = 1.0
STEP_M = 3.75
WORLD = 15360.0
SIDE = 16
PATCHES = {
    "C2": [3960, 545, 3975, 560],
    "V3": [3533, 1272, 3548, 1287],
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", float(x)))[0]


def quantize_luma(y_m: float, sea_b: float, y_min_m: float, y_max_m: float) -> int:
    if sea_b == 1.0:
        return 0
    span = y_max_m - y_min_m
    if span <= 0.0:
        return 1
    scaled = 1.0 + 254.0 * (y_m - y_min_m) / span
    val = int(math.floor(scaled + 0.5))
    return min(255, max(1, val))


def cell_grid(roi):
    u0, v0 = roi[0], roi[1]
    out = {}
    for r in range(SIDE):
        for c in range(SIDE):
            x = STEP_M * float(u0 + c)
            z = WORLD - STEP_M * float(v0 + r)
            out[(x, z)] = (r, c)
    return out


def main() -> int:
    raw = SAMPLES.read_bytes()
    samples_sha = sha256_bytes(raw)
    fx_sha = sha256_file(FIXTURE)
    out = {
        "samples_path": SAMPLES.as_posix(),
        "samples_sha256": samples_sha,
        "samples_sha256_ok": samples_sha == EXPECTED_SAMPLES_SHA,
        "fixture_path": "DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json",
        "fixture_sha256": fx_sha,
        "sea_class_m": SEA,
        "parches": {},
        "ok": True,
    }
    if samples_sha != EXPECTED_SAMPLES_SHA:
        out["ok"] = False
        out["motivo"] = "sha256 de samples.json no cuadra"
        OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps({"ok": False, "motivo": out["motivo"]}))
        return 1
    doc = json.loads(raw)
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    cert = fx["certifying_capture"]
    sel = json.loads(SEL.read_text(encoding="utf-8"))
    y_min = float(sel["rango_global"]["y_min_m"])
    y_max = float(sel["rango_global"]["y_max_m"])
    fx_range = cert.get("global_luma_range") or {}
    out["luma_range_brief"] = BRIEF_LUMA
    out["luma_range_r7"] = {"y_min_m": y_min, "y_max_m": y_max}
    out["luma_range_fixture"] = fx_range
    out["luma_range_ok"] = (
        float(fx_range.get("y_min_m")) == y_min
        and float(fx_range.get("y_max_m")) == y_max
        and abs(y_min - BRIEF_LUMA["y_min_m"]) < 1e-12
        and abs(y_max - BRIEF_LUMA["y_max_m"]) < 1e-12
    )
    if not out["luma_range_ok"]:
        out["ok"] = False
    rows = [s for s in doc["samples"] if s.get("status") == "done"]
    for pid, roi in PATCHES.items():
        grid = cell_grid(roi)
        by_cell: dict[tuple[int, int], set[float]] = defaultdict(set)
        for s in rows:
            xy = (float(s["x"]), float(s["z"]))
            cell = grid.get(xy)
            if cell is None:
                continue
            by_cell[cell].add(float(s["y"]))
        patch = cert["patches"][pid]
        samples_256 = patch["samples_256"]
        lumas = patch["patch_luma_256"]
        ops = patch["patch_row_ops"]
        n_mismatch = 0
        n_luma = 0
        n_ym_not_unique = 0
        n_ops = 0
        detail = []
        for r in range(SIDE):
            for c in range(SIDE):
                heights = sorted(by_cell.get((r, c), ()))
                if len(heights) != 1:
                    n_ym_not_unique += 1
                    detail.append({"r": r, "c": c, "y_m": heights, "err": "y_m_not_unique"})
                    continue
                y_raw = heights[0]
                y = f32(y_raw)
                sea_b = 1.0 if y <= SEA else 0.0
                fx_y = float(samples_256[r * SIDE + c][0])
                fx_sb = float(samples_256[r * SIDE + c][1])
                if f32(fx_y) != y or fx_sb != sea_b:
                    n_mismatch += 1
                    detail.append(
                        {
                            "r": r,
                            "c": c,
                            "y_crudo": y_raw,
                            "y_f32": y,
                            "sea_b": sea_b,
                            "fx_y": fx_y,
                            "fx_sb": fx_sb,
                            "err": "y_or_sea_b",
                        }
                    )
                luma = quantize_luma(fx_y, fx_sb, y_min, y_max)
                if int(lumas[r * SIDE + c]) != luma:
                    n_luma += 1
                    detail.append({"r": r, "c": c, "luma": luma, "fx": lumas[r * SIDE + c], "err": "luma"})
        for r_local in range(SIDE):
            for c_base in (0, 8):
                op = next(
                    o
                    for o in ops
                    if o["order"]["op_id"] == f"cert-{pid}-r{r_local}-h{c_base}"
                )
                packed = op["result"]["read"]
                ncol = packed.get("ncol") or []
                ncell = packed.get("ncell") or []
                yi = ncol.index("y_m")
                si = ncol.index("sea_b")
                nc = len(ncol)
                for k in range(8):
                    c = c_base + k
                    fx_y = float(samples_256[r_local * SIDE + c][0])
                    fx_sb = float(samples_256[r_local * SIDE + c][1])
                    oy = float(ncell[k * nc + yi])
                    osb = float(ncell[k * nc + si])
                    if oy != fx_y or osb != fx_sb:
                        n_ops += 1
        ok_p = (
            n_ym_not_unique == 0
            and n_mismatch == 0
            and n_luma == 0
            and n_ops == 0
            and len(by_cell) == 256
        )
        out["parches"][pid] = {
            "roi_px": roi,
            "celdas": len(by_cell),
            "n_ym_not_unique": n_ym_not_unique,
            "n_y_sea_mismatch": n_mismatch,
            "n_luma_mismatch": n_luma,
            "n_ops_mismatch": n_ops,
            "ok": ok_p,
            "detalle": detail[:8],
        }
        if not ok_p:
            out["ok"] = False
    payload = {k: v for k, v in out.items() if k != "salida_sha256"}
    text_wo = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    payload["salida_sha256"] = sha256_bytes(text_wo.encode("utf-8"))
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    OUT.write_text(text, encoding="utf-8", newline="\n")
    out = payload
    print(json.dumps({"ok": out["ok"], "salida_sha256": out["salida_sha256"], "parches": {k: v["ok"] for k, v in out["parches"].items()}}))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
