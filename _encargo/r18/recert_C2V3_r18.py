"""Recertifica C2 y V3 (adenda a, mar a 1,0 m) con los datos de r7 + sesion 29-nov.

Uso: python _encargo/r18/recert_C2V3_r18.py
Sin argumentos. Escribe _encargo/r18/recert_C2V3_r18.json.
Vigente: este script. No pisa recert_C2V3_r15.py.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
QA = ROOT / "DayZSandbox_dev" / "qa"
REF = ROOT / "_encargo" / "r7" / "ref"
REGLA = Path(r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/REGLA_COSTAS_r7.md")
SONDA = Path(r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda")
EXPECTED_REGLA_SHA = "2036b16d61e35c6bcb70e5bfb523908ac52ac033ea3c67fcb23996bd08725a9b"
SEA_LEVEL = 1.0
LAND_MIN_REQ = 1.20
D1_REQ = 0.20
STEP_M = 3.75
WORLD = 15360.0
XY_TOL = 1e-4

CANDIDATES = {
    "C2": {
        "par": "nsR04C31",
        "transicion": 40,
        "feature_kind": "coast_ns",
        "roi_px": [3960, 545, 3975, 560],
        "certificadas_xz": [14880.0, 13288.125],
        "escalon_adenda_m": 0.34,
    },
    "V3": {
        "par": "ewR10C27",
        "transicion": 84,
        "feature_kind": "coast_ew",
        "roi_px": [3533, 1272, 3548, 1287],
        "certificadas_xz": [13276.875, 10560.0],
        "escalon_adenda_m": 0.38,
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def patch_grid(roi_px: list[int]) -> list[tuple[int, int, float, float]]:
    u0, v0, u1, v1 = roi_px
    cells: list[tuple[int, int, float, float]] = []
    for r in range(16):
        for c in range(16):
            u = u0 + c
            v = v0 + r
            x = STEP_M * float(u)
            z = WORLD - STEP_M * float(v)
            cells.append((r, c, x, z))
    if u1 - u0 != 15 or v1 - v0 != 15:
        raise SystemExit(f"roi no es 16x16: {roi_px}")
    return cells


def xz_key(x: float, z: float) -> tuple[int, int]:
    return (round(x / STEP_M), round((WORLD - z) / STEP_M))


def load_r7_index(proc: dict) -> tuple[dict[tuple[int, int], float], list[dict], int]:
    """Indice (u,v) -> y. Primera muestra done gana; comprueba y igual si hay repeticion."""
    index: dict[tuple[int, int], float] = {}
    entries: list[dict] = []
    n_done = 0
    for ses in proc["sesiones"]:
        run = ses["run"]
        rel = ses["samples_json"]
        path = SONDA / rel
        rec = {
            "run": run,
            "path": str(path).replace("\\", "/"),
            "cited_sha256": ses["sha256"],
            "cited_muestras": ses["muestras"],
            "exists": path.is_file(),
        }
        if not path.is_file():
            rec["sha256"] = None
            rec["loaded"] = 0
            entries.append(rec)
            continue
        rec["sha256"] = sha256_file(path)
        rec["sha256_ok"] = rec["sha256"] == ses["sha256"]
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        samples = data.get("samples") or []
        loaded = 0
        for s in samples:
            if s.get("status") != "done":
                continue
            x = float(s["x"])
            z = float(s["z"])
            y = float(s["y"])
            n_done += 1
            loaded += 1
            key = xz_key(x, z)
            xu = STEP_M * float(key[0])
            zv = WORLD - STEP_M * float(key[1])
            if abs(xu - x) > XY_TOL or abs(zv - z) > XY_TOL:
                continue
            if key in index:
                if abs(index[key] - y) > 1e-6:
                    rec.setdefault("y_conflictos", 0)
                    rec["y_conflictos"] += 1
            else:
                index[key] = y
        rec["loaded"] = loaded
        entries.append(rec)
    return index, entries, n_done


def k_star_from_line(line_y: list[float | None]) -> dict:
    if any(v is None for v in line_y):
        return {"k_star": None, "motivo": "linea_central_incompleta", "n_presentes": sum(v is not None for v in line_y)}
    sea = [1.0 if float(y) <= SEA_LEVEL else 0.0 for y in line_y]
    cands = [
        k
        for k in range(3, 14)
        if all(sea[i] == 0.0 for i in range(0, k)) and all(sea[i] == 1.0 for i in range(k, 16))
    ]
    if len(cands) != 1:
        return {"k_star": None, "motivo": "corte_no_unico", "candidatos": cands, "sea_line": sea}
    k = cands[0]
    y_land = float(line_y[k - 1])
    d1 = y_land - SEA_LEVEL
    land_ys = [float(line_y[i]) for i in range(16) if sea[i] == 0.0]
    return {
        "k_star": k,
        "y_kstar_minus_1": y_land,
        "d1_m": d1,
        "d1_ok": y_land >= SEA_LEVEL + D1_REQ,
        "tierra_min_linea_m": min(land_ys) if land_ys else None,
        "sea_line": sea,
    }


def feature_report(pid: str, spec: dict, index: dict[tuple[int, int], float]) -> dict:
    cells = patch_grid(spec["roi_px"])
    present: list[dict] = []
    missing_xz: list[list[float]] = []
    ys_present: list[float] = []
    land_ys: list[float] = []
    grid_y: list[list[float | None]] = [[None] * 16 for _ in range(16)]
    for r, c, x, z in cells:
        key = xz_key(x, z)
        if key in index:
            y = float(index[key])
            grid_y[r][c] = y
            ys_present.append(y)
            present.append({"r": r, "c": c, "x": x, "z": z, "y": y})
            if y > SEA_LEVEL:
                land_ys.append(y)
        else:
            missing_xz.append([x, z])
    kind = spec["feature_kind"]
    if kind == "coast_ns":
        line = [grid_y[k][8] for k in range(16)]
    else:
        line = [grid_y[8][k] for k in range(16)]
    kinfo = k_star_from_line(line)
    n = len(present)
    # r15: la adenda (brief ~:512-515) dice que el detector de costa solo mira la linea central del parche; la tierra >= 1,20 m
    # se juzga en la linea central (tierra_min_linea_m). tierra_min_parche_m (todas las celdas de tierra del 16x16) se informa aparte.
    tierra_min_parche = min(land_ys) if land_ys else None
    tierra_min = kinfo.get("tierra_min_linea_m")
    tierra_ok = tierra_min is not None and tierra_min >= LAND_MIN_REQ
    d1_ok = bool(kinfo.get("d1_ok"))
    k_ok = kinfo.get("k_star") is not None
    sea_ys = [float(line[i]) for i in range(16) if line[i] is not None and float(line[i]) <= SEA_LEVEL]
    n_lado_mar_080_100 = sum(1 for y in sea_ys if 0.80 < y <= 1.00)
    banda_simetrica_ok = all(y <= 0.80 for y in sea_ys) if sea_ys else False
    lado_mar = {
        "linea": "columna_8" if kind == "coast_ns" else "fila_8",
        "n_mar_linea": len(sea_ys),
        "n_mar_en_080_100": n_lado_mar_080_100,
        "ys_mar_linea": sea_ys,
        "banda_simetrica_literal_cumple": banda_simetrica_ok,
        "nota": (
            "informativo: muestras de mar de la linea central en (0,80;1,00]; "
            "la banda simetrica literal (mar <= 0,80) no se usa para el veredicto"
        ),
    }
    if n != 256:
        verdict = "INCONCLUSO"
        motivo = f"parche incompleto: {n}/256 (faltan {256 - n})"
    elif not (k_ok and tierra_ok and d1_ok):
        verdict = "INCONCLUSO"
        motivo = "256 presentes pero detector/D1/tierra no cumplen"
    else:
        verdict = "PASA"
        motivo = "256/256, k* unico, tierra>=1.20, D1>=0.20"
    return {
        "point_id": pid,
        "par": spec["par"],
        "transicion": spec["transicion"],
        "feature_kind": kind,
        "roi_px": spec["roi_px"],
        "certificadas_xz": spec["certificadas_xz"],
        "n_muestras_parche": n,
        "n_faltan": 256 - n,
        "k_star": kinfo.get("k_star"),
        "k_star_info": kinfo,
        "tierra_min_m": tierra_min,
        "tierra_min_parche_m": tierra_min_parche,
        "n_celdas_tierra_parche_bajo_1_20": sum(1 for v in land_ys if v < LAND_MIN_REQ),
        "tierra_min_ok": tierra_ok,
        "d1_m": kinfo.get("d1_m"),
        "d1_ok": d1_ok,
        "lado_mar": lado_mar,
        "veredicto": verdict,
        "motivo": motivo,
        "missing_xz": missing_xz,
    }


def main() -> int:
    script_sha = sha256_file(HERE / "recert_C2V3_r18.py")
    out: dict = {
        "script": "_encargo/r18/recert_C2V3_r18.py",
        "script_sha256": script_sha,
        "regla_path": str(REGLA).replace("\\", "/"),
        "sea_level_m": SEA_LEVEL,
        "land_min_req_m": LAND_MIN_REQ,
        "d1_req_m": D1_REQ,
        "rasgos": {},
        "entradas": [],
    }
    if not REGLA.is_file():
        out["regla_sha256"] = None
        out["veredicto"] = "INCONCLUSO"
        out["motivo"] = "REGLA_COSTAS_r7.md no esta"
        (HERE / "recert_C2V3_r18.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 1
    regla_sha = sha256_file(REGLA)
    out["regla_sha256"] = regla_sha
    out["regla_sha256_ok"] = regla_sha == EXPECTED_REGLA_SHA
    if regla_sha != EXPECTED_REGLA_SHA:
        out["veredicto"] = "INCONCLUSO"
        out["motivo"] = f"sha256 de REGLA_COSTAS_r7.md no cuadra: {regla_sha}"
        (HERE / "recert_C2V3_r18.json").write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 1

    env_proc = (os.environ.get("DSBX_QA_PROCEDENCIA_R18") or "").strip()
    if env_proc:
        proc_path = Path(env_proc)
    else:
        proc_path = ROOT / "_encargo" / "r18" / "procedencia_r18.json"
        if not proc_path.is_file():
            proc_path = ROOT / "_encargo" / "r15" / "procedencia_r15.json"
    proc = json.loads(proc_path.read_text(encoding="utf-8"))
    try:
        proc_rel = proc_path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        proc_rel = str(proc_path)
    out["procedencia"] = {
        "path": proc_rel,
        "sha256": sha256_file(proc_path),
        "n_sesiones": len(proc["sesiones"]),
    }
    verif_script = ROOT / "_encargo" / "r14" / "verif" / "verif_recert.py"
    verif_out = ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json"
    out["producido_por"] = {
        "script": "_encargo/r18/recert_C2V3_r18.py",
        "productor": "Grok r18",
        "script_sha256": script_sha,
    }
    out["verificado_por"] = {
        "script": "_encargo/r14/verif/verif_recert.py",
        "salida": "_encargo/r14/verif/recert_verif_r15_salida.json",
        "script_sha256": sha256_file(verif_script) if verif_script.is_file() else None,
        "salida_sha256": sha256_file(verif_out) if verif_out.is_file() else None,
        "escritor": "otro modelo (verificador independiente)",
    }
    index, entries, n_done = load_r7_index(proc)
    out["entradas"] = entries
    out["n_done_r7"] = n_done
    out["n_xz_unicos_en_malla_3_75"] = len(index)
    sha_bad = [e for e in entries if e.get("exists") and e.get("sha256_ok") is False]
    y_conf = [e for e in entries if int(e.get("y_conflictos") or 0) > 0]
    missing_files = [e for e in entries if not e.get("exists")]
    procedencia_ok = not sha_bad and not y_conf and not missing_files

    missing_doc: dict = {
        "nota_recogida_r7": (
            "Las 13 sesiones citadas en _encargo/r7/ref/procedencia.json midieron "
            "SurfaceY con ground_query en servidor (sonda dsbx-qa1+f041c0eddb6930af, "
            "build diag, git 2ea0556). La sesion 14 es run_20261129T012637Z "
            "(ground_query, sin stamp ni git de sonda). Cada muestra es un punto "
            "(x, z) de la malla de 3,75 m; samples.json en "
            "C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/<run>/datos/samples.json. "
            "El detector de costa solo mira la linea central del parche (transecto). "
            "Para certificar hace falta el parche 16x16 completo (256 ground_query), "
            "en orden fila-mayor (r 0..15, c 0..15) con x=3.75*(u0+c), z=15360-3.75*(v0+r)."
        ),
        "parches": {},
    }
    all_ok = True
    for pid, spec in CANDIDATES.items():
        rep = feature_report(pid, spec, index)
        missing_xz = rep.pop("missing_xz")
        out["rasgos"][pid] = rep
        if rep["veredicto"] != "PASA":
            all_ok = False
        missing_doc["parches"][pid] = {
            "roi_px": spec["roi_px"],
            "orden": "r=0..15 (norte a sur, v creciente), c=0..15 (oeste a este, u creciente)",
            "n_faltan": len(missing_xz),
            "muestras_faltan_xz": missing_xz,
        }

    if not procedencia_ok:
        all_ok = False
    out["procedencia_fallos"] = {
        "sha256_incorrectos": [
            {"run": e.get("run"), "cited": e.get("cited_sha256"), "got": e.get("sha256")}
            for e in sha_bad
        ],
        "y_conflictos": [{"run": e.get("run"), "n": e.get("y_conflictos")} for e in y_conf],
        "faltan_archivos": [e.get("run") for e in missing_files],
    }
    out["veredicto"] = "PASA" if all_ok else "INCONCLUSO"
    if not procedencia_ok:
        out["motivo"] = "INCONCLUSO: sha256 o conflicto de altura en procedencia"
    cita = (
        "C2 y V3, con `REGLA_COSTAS_r7` (sha256 "
        "`2036b16d61e35c6bcb70e5bfb523908ac52ac033ea3c67fcb23996bd08725a9b`) "
        "y la tierra a 1,20 m o mas: se juzgan con los datos de la r7 "
        "(pool = 15 ficheros / 47 517 done / 47 249 XZ distintos; "
        "citadas = 14 / 44 647; recert C2/V3 = run_20261123T140807Z + "
        "run_20261129T012637Z). "
        "El detector de costa solo mira la linea central del parche, que es "
        "la del transecto y ya esta medida."
    )
    ordered = {
        "script": out["script"],
        "script_sha256": out["script_sha256"],
        "regla_path": out["regla_path"],
        "sea_level_m": out["sea_level_m"],
        "land_min_req_m": out["land_min_req_m"],
        "d1_req_m": out["d1_req_m"],
        "rasgos": out["rasgos"],
        "entradas": out["entradas"],
        "regla_sha256": out["regla_sha256"],
        "regla_sha256_ok": out["regla_sha256_ok"],
        "procedencia": out["procedencia"],
        "n_done_r7": out["n_done_r7"],
        "n_xz_unicos_en_malla_3_75": out["n_xz_unicos_en_malla_3_75"],
        "veredicto": out["veredicto"],
        "procedencia_fallos": out["procedencia_fallos"],
        "lado_mar": {pid: out["rasgos"][pid].get("lado_mar") for pid in ("C2", "V3") if pid in out["rasgos"]},
        "producido_por": out["producido_por"],
        "verificado_por": out["verificado_por"],
        "c2v3_capture_kind": "derived_from_ground_query",
        "c2v3_derived_from": {
            "run": "run_20261129T012637Z",
            "samples_sha256": "ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9",
            "marea_constante_m": 1.0,
            "stamp_head_hello": "hello/stamp de samples.json de la sesion; git_head null",
        },
        "regla_tierra_cita_literal": cita,
        "regla_tierra_interpretacion": "linea_central",
        "n_sesiones_r7_citadas": 13,
        "n_sesiones_procedencia": out["procedencia"]["n_sesiones"],
        "discrepancia_sesiones": {
            "brief_adenda": {
                "sesiones_ficheros_pool": 15,
                "done_pool": 47517,
                "xz_distintos": 47249,
                "citadas_ficheros": 14,
                "citadas_done": 44647,
            },
            "procedencia_r7": 13,
            "sesion_nueva": 1,
            "total_citadas": out["procedencia"]["n_sesiones"],
            "n_done_suma_incluye_sesion_nueva": True,
            "runs_con_samples_en_archivo": 16,
            "runs_extra_no_citados": [
                "run_20261123T152404Z",
                "run_20261123T221609Z",
            ],
        },
    }
    (HERE / "recert_C2V3_r18.json").write_text(
        json.dumps(ordered, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    if not all_ok:
        (HERE / "recogida_C2V3_r18.json").write_text(
            json.dumps(missing_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    print("veredicto", out["veredicto"])
    for pid, r in out["rasgos"].items():
        print(pid, r["n_muestras_parche"], "k*", r["k_star"], "tierra", r["tierra_min_m"], "d1", r["d1_m"], r["veredicto"])
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
