"""Derivacion independiente de C2/V3: verificador + samples crudos.

No importa gen_fixture_r15 ni recert_C2V3_r15.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VERIF_OUT = ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json"
RECERT = ROOT / "_encargo" / "r18" / "recert_C2V3_r18.json"
# Los samples crudos de las 256 celdas se cotejan en _encargo/r17/cotejo_samples256.py.
SEA = 1.0
STEP_M = 3.75
WORLD = 15360.0
LAND_MIN = 1.20
D1_REQ = 0.20
N = 256

PATCHES = {
    "C2": {"kind": "coast_ns", "roi_px": [3960, 545, 3975, 560]},
    "V3": {"kind": "coast_ew", "roi_px": [3533, 1272, 3548, 1287]},
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def k_star_from_ys(ys: list[float]) -> int | None:
    classes = [float(y) <= SEA for y in ys]
    for k in range(3, 14):
        if classes == [False] * k + [True] * (16 - k):
            return k
    return None


def xz_uv(x: float, z: float) -> tuple[float, float]:
    return (x / STEP_M, (WORLD - z) / STEP_M)


def derive_from_line(line: list[dict], kind: str) -> dict:
    for row in line:
        ys_cell = row.get("y_m") or []
        if len(ys_cell) != 1:
            raise SystemExit(f"y_m no unico en k={row.get('k')}: {ys_cell}")
    ys = [float(row["y_m"][0]) for row in line]
    k = k_star_from_ys(ys)
    if k is None:
        raise SystemExit("k* no unico en linea del verificador")
    a = line[k - 1]
    b = line[k]
    x = 0.5 * (float(a["x"]) + float(b["x"]))
    z = 0.5 * (float(a["z"]) + float(b["z"]))
    u, v = xz_uv(x, z)
    d1 = float(a["y_m"][0]) - SEA
    land_min = min(ys[:k])
    if land_min < LAND_MIN or d1 < D1_REQ:
        raise SystemExit(f"linea no cumple tierra/D1: {land_min} {d1}")
    return {
        "k_star": k,
        "x_m": x,
        "z_m": z,
        "u_px": u,
        "v_px": v,
        "d1_m": d1,
        "tierra_min_m": land_min,
        "kind": kind,
        "y_km1": float(a["y_m"][0]),
        "y_k": float(b["y_m"][0]),
    }


def load_verif() -> dict:
    raw = VERIF_OUT.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    return json.loads(raw.decode("utf-8"))


def derive_c2_v3() -> dict:
    verif = load_verif()
    got_verif = sha256_file(VERIF_OUT)
    recert = json.loads(RECERT.read_text(encoding="utf-8"))
    declared = (recert.get("verificado_por") or {}).get("salida_sha256")
    if declared != got_verif:
        raise SystemExit(
            f"sha de la salida del verificador {got_verif} != declarado en recert {declared}"
        )
    out = {
        "verificado_por": {
            "script": "_encargo/r14/verif/verif_recert.py",
            "salida": "_encargo/r14/verif/recert_verif_r15_salida.json",
            "salida_sha256": got_verif,
            "script_sha256": sha256_file(ROOT / "_encargo" / "r14" / "verif" / "verif_recert.py"),
            "sha_coincide_con_recert": True,
        },
        "nota_plan_b": (
            "u,v salen de x,z por la rejilla 3,75 m. El detector de imagen "
            "del oraculo (luma de SurfaceY, Plan B) no es un satelite independiente."
        ),
        "rasgos": {},
    }
    parches = verif["parches_r7"]
    for pid, spec in PATCHES.items():
        line = parches[pid]["linea_central"]
        if len(line) != 16:
            raise SystemExit(f"{pid}: linea_central no tiene 16")
        d = derive_from_line(line, spec["kind"])
        d["roi_px"] = list(spec["roi_px"])
        d["k_estrella_verif"] = parches[pid]["k_estrella"]
        if d["k_star"] != parches[pid]["k_estrella"]:
            raise SystemExit(f"{pid}: k* deriva {d['k_star']} vs verif {parches[pid]['k_estrella']}")
        out["rasgos"][pid] = d
    return out


def _all_bools(obj, path=""):
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            found.extend(_all_bools(v, f"{path}.{k}" if path else k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found.extend(_all_bools(v, f"{path}[{i}]"))
    elif isinstance(obj, bool):
        found.append((path, obj))
    return found


def main() -> int:
    verif = load_verif()
    contraste = verif.get("contraste")
    if not isinstance(contraste, dict):
        raise SystemExit("verif sin contraste: corre verif_recert.py --comparar")
    bools = _all_bools(contraste)
    if not bools:
        raise SystemExit("contraste sin booleanos")
    if not all(v for _, v in bools):
        bad = [p for p, v in bools if not v]
        raise SystemExit(f"contraste no todo true: {bad}")
    d = derive_c2_v3()
    d["contraste_all_true"] = True
    d["contraste_n_bool"] = len(bools)
    dest = ROOT / "_encargo" / "r16" / "cotejo_independiente_C2V3.json"
    dest.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: {p: {kk: vv for kk, vv in r.items() if kk != "kind"} for p, r in d["rasgos"].items()} for k in ("rasgos",) if k}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
