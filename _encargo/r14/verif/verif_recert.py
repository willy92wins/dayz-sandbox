"""Recuento independiente de C2 y V3 en los datos crudos de r7."""

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path


ARCHIVE = Path("C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda")
RULE_HASH = "2036b16d61e35c6bcb70e5bfb523908ac52ac033ea3c67fcb23996bd08725a9b"
SEA = 1.0
LAND_MIN = 1.20
SIDE = 16
PATCHES = {
    "C2": (3960, 545, "nsR04C31", [(k, 8) for k in range(SIDE)]),
    "V3": (3533, 1272, "ewR10C27", [(8, k) for k in range(SIDE)]),
}


def grid(u0, v0):
    return {
        (3.75 * (u0 + c), 15360.0 - 3.75 * (v0 + r)): (r, c)
        for r in range(SIDE)
        for c in range(SIDE)
    }


def measured(row):
    return row.get("status") == "done" and all(
        type(row.get(axis)) in (int, float) and math.isfinite(row[axis])
        for axis in ("x", "y", "z")
    )


def scan(pattern):
    grids = {name: grid(patch[0], patch[1]) for name, patch in PATCHES.items()}
    accepted = {name: defaultdict(set) for name in PATCHES}
    dry = {name: defaultdict(set) for name in PATCHES}
    files = []
    missing = []
    for directory in sorted(ARCHIVE.glob(pattern)):
        if not directory.is_dir():
            continue
        path = directory / "datos" / "samples.json"
        relative = path.relative_to(ARCHIVE).as_posix()
        if not path.is_file():
            missing.append(relative)
            continue
        raw = path.read_bytes()
        document = json.loads(raw)
        rows = document["samples"]
        meta = document["meta"]
        hello = meta.get("hello") or {}
        build = hello.get("build")
        is_dry = meta["dry"] or build == "offline"
        candidates = [row for row in rows if measured(row)]
        target = dry if is_dry else accepted
        counts = {}
        for name, coords in grids.items():
            cells = set()
            kinds = Counter()
            off_grid = set()
            u0, v0 = PATCHES[name][:2]
            x_min, z_max = 3.75 * u0, 15360.0 - 3.75 * v0
            span = 3.75 * (SIDE - 1)
            for row in candidates:
                xy = row["x"], row["z"]
                cell = coords.get(xy)
                if cell is not None:
                    cells.add(cell)
                    target[name][cell].add(row["y"])
                    label = row.get("label")
                    kind = label.get("kind") if isinstance(label, dict) else None
                    kinds[kind or "sin_etiqueta"] += 1
                elif x_min <= xy[0] <= x_min + span and z_max - span <= xy[1] <= z_max:
                    off_grid.add(xy)
            counts[name] = {
                "celdas": len(cells),
                "lecturas_por_kind": dict(sorted(kinds.items())),
                "xz_en_ventana_fuera_de_malla": sorted(off_grid),
            }
        files.append({
            "ruta": relative,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "meta_dry": meta["dry"],
            "hello_build": build,
            "hello_probe_ver": hello.get("probe_ver"),
            "filas": len(rows),
            "medidas_validas": len(candidates),
            "parches": counts,
        })
    return files, missing, accepted, dry


def summarize(name, measured_cells):
    u0, v0, pair, line = PATCHES[name]
    xy_by_cell = {cell: xy for xy, cell in grid(u0, v0).items()}
    line_rows = []
    for k, cell in enumerate(line):
        heights = sorted(measured_cells.get(cell, ()))
        x, z = xy_by_cell[cell]
        line_rows.append({"k": k, "x": x, "z": z, "y_m": heights})
    heights = [row["y_m"][0] for row in line_rows if len(row["y_m"]) == 1]
    k_star = land_min = last_land = first_sea = d1 = None
    if len(heights) == SIDE:
        classes = [y <= SEA for y in heights]
        for k in range(3, 14):
            if classes == [False] * k + [True] * (SIDE - k):
                k_star = k
                land_min = min(heights[:k])
                last_land, first_sea = heights[k - 1:k + 1]
                d1 = last_land - SEA
                break
    unique = sum(len(values) == 1 for values in measured_cells.values())
    center_passes = k_star == 8 and land_min >= LAND_MIN and last_land >= LAND_MIN
    return {
        "par": pair,
        "roi_px": [u0, v0, u0 + 15, v0 + 15],
        "celdas_medidas": len(measured_cells),
        "celdas_faltantes": SIDE ** 2 - len(measured_cells),
        "celdas_con_alturas_discrepantes": len(measured_cells) - unique,
        "linea_central": line_rows,
        "k_estrella": k_star,
        "tierra_min_m": land_min,
        "ultima_tierra_m": last_land,
        "primer_mar_m": first_sea,
        "D1_m": d1,
        "linea_cumple": center_passes,
        "veredicto_cobertura_y_linea": (
            "PASA" if unique == SIDE ** 2 and center_passes else "INCONCLUSO"
        ),
    }


def compare(result, accepted, producer_path=None, procedencia_path=None, recogida_path=None):
    r14 = Path(__file__).resolve().parents[1]
    ref_path = Path(procedencia_path) if procedencia_path else (r14.parent / "r15" / "procedencia_r15.json")
    ref = json.loads(ref_path.read_bytes())
    prod_p = Path(producer_path) if producer_path else (r14 / "recert_C2V3_r15.json")
    producer = json.loads(prod_p.read_bytes())
    rec_p = Path(recogida_path) if recogida_path else (r14 / "recogida_C2V3_r15.json")
    collection = json.loads(rec_p.read_bytes()) if rec_p.is_file() else {"parches": {}}
    on_disk = {Path(row["ruta"]).parts[0]: row for row in result["runs"]}
    reference = {row["run"]: row for row in ref["sesiones"]}
    producer_runs = {row["run"]: row for row in producer["entradas"]}
    input_checks = {}
    for name, entry in producer_runs.items():
        live = on_disk[name]
        cited = reference[name]
        input_checks[name] = {
            "sha256_coincide": live["sha256"] == cited["sha256"] == entry["cited_sha256"] == entry["sha256"],
            "filas_coinciden": live["filas"] == cited["muestras"] == entry["cited_muestras"] == entry["loaded"],
            "ruta_coincide": Path(entry["path"]) == ARCHIVE / live["ruta"]
            and cited["samples_json"] == live["ruta"],
        }
    result_checks = {}
    for name, (u0, v0, _, _) in PATCHES.items():
        own = result["parches_r7"][name]
        other = producer["rasgos"][name]
        missing = [list(xz) for xz, cell in grid(u0, v0).items() if cell not in accepted[name]]
        collect = collection["parches"][name]
        expected = {
            "par": own["par"],
            "roi_px": own["roi_px"],
            "n_muestras_parche": own["celdas_medidas"],
            "n_faltan": own["celdas_faltantes"],
            "k_star": own["k_estrella"],
            "tierra_min_m": own["tierra_min_m"],
            "d1_m": own["D1_m"],
        }
        result_checks[name] = {key: other.get(key) == value for key, value in expected.items()}
        own_v = own["veredicto_cobertura_y_linea"]
        other_v = other.get("veredicto")
        result_checks[name]["veredicto"] = (
            other_v == own_v
            or (own_v == "PASA" and other_v == "OK")
            or (own_v == "INCONCLUSO" and other_v == "INCONCLUSO")
        )
        result_checks[name]["sea_line"] = other["k_star_info"]["sea_line"] == [
            float(row["y_m"][0] <= SEA) for row in own["linea_central"]
        ]
        if collect:
            result_checks[name]["recogida_exacta_y_en_orden"] = (
                collect.get("roi_px") == own["roi_px"] and collect.get("n_faltan") == len(missing)
                and collect.get("muestras_faltan_xz") == missing
            )
        else:
            result_checks[name]["recogida_exacta_y_en_orden"] = own["celdas_faltantes"] == 0 and len(missing) == 0
    return {
        "sha256_regla_coincide": producer["regla_sha256"] == result["regla_sha256"],
        "sha256_procedencia_coincide": (
            hashlib.sha256(ref_path.read_bytes()).hexdigest() == producer["procedencia"]["sha256"]
        ),
        "mismas_sesiones_citadas": producer_runs.keys() == reference.keys(),
        "sesiones_citadas": input_checks,
        "sesiones_adicionales": sorted(on_disk.keys() - producer_runs.keys()),
        "rasgos": result_checks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comparar", action="store_true", help="contrasta después con los JSON del productor")
    parser.add_argument("--productor", default="", help="JSON del productor (r15 por defecto)")
    parser.add_argument("--procedencia", default="", help="procedencia JSON (r15 por defecto)")
    parser.add_argument("--recogida", default="", help="recogida JSON opcional")
    args = parser.parse_args()
    rule = ARCHIVE / "REGLA_COSTAS_r7.md"
    digest = hashlib.sha256(rule.read_bytes()).hexdigest()
    if digest != RULE_HASH:
        raise SystemExit(f"SHA256 de la regla no coincide: {digest}")
    runs, missing, accepted, dry_in_runs = scan("run_*")
    dry_files, dry_missing, dry_named, dry_cells = scan("dry_*")
    if not runs:
        raise SystemExit("No se encontró ningún samples.json en run_*/datos")
    result = {
        "archivo_fuente": ARCHIVE.as_posix(),
        "regla_sha256": digest,
        "runs": runs,
        "runs_sin_samples": missing,
        "filas_en_runs": sum(file["filas"] for file in runs),
        "parches_r7": {name: summarize(name, cells) for name, cells in accepted.items()},
        "directorios_dry": {
            "archivos": dry_files,
            "sin_samples": dry_missing,
            "parches_offline": {name: summarize(name, cells) for name, cells in dry_cells.items()},
            "cobertura_no_offline": {name: len(cells) for name, cells in dry_named.items()},
        },
        "cobertura_offline_en_runs": {name: len(cells) for name, cells in dry_in_runs.items()},
    }
    if args.comparar:
        result["contraste"] = compare(
            result,
            accepted,
            producer_path=args.productor or None,
            procedencia_path=args.procedencia or None,
            recogida_path=args.recogida or None,
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
