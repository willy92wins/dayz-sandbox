"""Dump samples.json meta and central-line sea values. Offline."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

SAMPLES = Path(r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_20261129T012637Z/datos/samples.json")
ARCHIVE = Path(r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda")
PROC = Path(r"C:/tmp/dsbx-sp-s-mapa-int/_encargo/r7/ref/procedencia.json")
PROC15 = Path(r"C:/tmp/dsbx-sp-s-mapa-int/_encargo/r15/procedencia_r15.json")
OUT = Path(r"C:/tmp/dsbx-sp-s-mapa-int/_encargo/r18/dump_meta_out.json")
SEA = 1.0
STEP = 3.75
WORLD = 15360.0
PATCHES = {
    "C2": {"roi": [3960, 545, 3975, 560], "kind": "ns"},
    "V3": {"roi": [3533, 1272, 3548, 1287], "kind": "ew"},
}


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


def main() -> None:
    raw = SAMPLES.read_bytes()
    doc = json.loads(raw)
    meta = doc.get("meta") or {}
    out: dict = {
        "samples_sha256": hashlib.sha256(raw).hexdigest(),
        "meta_keys": sorted(meta.keys()),
        "meta": {
            k: meta[k]
            for k in meta
            if k in (
                "hello",
                "expected_probe_ver",
                "started_utc",
                "done_utc",
                "run_id",
                "run",
                "build",
                "dry",
                "probe_ver",
                "git_head",
                "probe_stamp",
            )
            or True
        },
        "n_samples": len(doc.get("samples") or []),
        "n_done": sum(1 for s in doc.get("samples") or [] if s.get("status") == "done"),
    }
    # shrink meta if huge
    m2 = {}
    for k, v in meta.items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            m2[k] = v
        elif isinstance(v, dict):
            m2[k] = {kk: vv for kk, vv in v.items() if not isinstance(vv, (list, dict)) or kk in ("hello",)}
            if k == "hello" or isinstance(v.get("ev"), str):
                m2[k] = v
        else:
            m2[k] = f"<{type(v).__name__} len={len(v) if hasattr(v,'__len__') else '?'}>"
    out["meta_compact"] = m2

    rows = [s for s in doc["samples"] if s.get("status") == "done"]
    by = {(float(s["x"]), float(s["z"])): float(s["y"]) for s in rows}
    lines = {}
    for pid, spec in PATCHES.items():
        u0, v0, u1, v1 = spec["roi"]
        line = []
        for k in range(16):
            if spec["kind"] == "ns":
                r, c = k, 8
            else:
                r, c = 8, k
            x = STEP * float(u0 + c)
            z = WORLD - STEP * float(v0 + r)
            y = by.get((x, z))
            sea = None if y is None else (y <= SEA)
            line.append({"k": k, "r": r, "c": c, "x": x, "z": z, "y": y, "sea": sea})
        lines[pid] = line
        mar_in_band = [
            row
            for row in line
            if row["y"] is not None and SEA >= float(row["y"]) > 0.80
        ]
        out.setdefault("mar_in_080_100", {})[pid] = mar_in_band
        land = [row["y"] for row in line if row["y"] is not None and row["y"] > SEA]
        sea_ys = [row["y"] for row in line if row["y"] is not None and row["y"] <= SEA]
        out.setdefault("line_stats", {})[pid] = {
            "tierra_min": min(land) if land else None,
            "mar_max": max(sea_ys) if sea_ys else None,
            "n_mar_gt_080": len(mar_in_band),
        }
    out["lineas"] = lines

    proc = json.loads(PROC.read_text(encoding="utf-8"))
    ses = proc["sesiones"]
    out["r7_n_sesiones"] = len(ses)
    out["r7_runs"] = [s["run"] for s in ses]
    out["r7_done_sum"] = sum(int(s.get("done") or 0) for s in ses)
    if PROC15.is_file():
        p15 = json.loads(PROC15.read_text(encoding="utf-8"))
        out["r15_n_sesiones"] = len(p15["sesiones"])
        out["r15_runs"] = [s["run"] for s in p15["sesiones"]]
    runs_disk = sorted(p.name for p in ARCHIVE.glob("run_*") if p.is_dir() and (p / "datos" / "samples.json").is_file())
    out["runs_on_disk"] = runs_disk
    out["n_runs_on_disk"] = len(runs_disk)
    OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
