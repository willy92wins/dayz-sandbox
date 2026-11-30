"""Recertifica V1 y V2 (costa natural) con las sesiones diag reales de la Ronda 1.

Uso:
    C:\\Python314\\python.exe _encargo/recertvu/recert_V1V2.py

Sin argumentos. Lee las sesiones de ``diag_sessions/`` (r2a, r3a, r3b) y escribe
``_encargo/recertvu/recert_V1V2.json`` de forma determinista.

Criterio de costa (el mismo de ``_encargo/r18/gen_fixture_r18.py`` y del oraculo,
NO se relaja):
  * ``coast_ns``: una sola transicion tierra->mar por la columna central (c=8) del
    parche 16x16 a 3,75 m; ``coast_ew``: fila central (r=8).
  * ``k*`` unico, ``3 <= k* <= 13``.
  * mar si ``y <= 1.0``; tierra de la linea central ``>= 1.20`` m; prominencia
    ``y_{k*-1} - 1.0 >= 0.20`` m.
  * 5 colocaciones (centro = punto certificado y +-2 celdas por la normal,
    ``|Delta| <= 1e-6``) ``placed`` y ``elevated == false`` en TODAS las sesiones.

Las 256 celdas del parche tienen que ser IDENTICAS (mismos ``float`` de ``y`` y
mismo ``sea_b``, byte a byte) en todas las sesiones donde aparece el punto.
Este script no modifica el oraculo, la fixture, el runner ni ningun mutante.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
QA = ROOT / "DayZSandbox_dev" / "qa"
if str(QA) not in sys.path:
    sys.path.insert(0, str(QA))

import s_mapa_eval as EV  # noqa: E402

SESSIONS_ROOT = HERE / "diag_sessions"
REF_SEL = ROOT / "_encargo" / "r7" / "ref" / "seleccion_final.json"
OUT = HERE / "recert_V1V2.json"

SEA_LEVEL = 1.0
LAND_MIN_REQ = 1.20
PROM_MIN_M = 0.20
STEP_M = 3.75
WORLD = 15360.0
SIDE = 16
MIN_SESSIONS = 2
K_MIN = 3
K_MAX = 13
NORMAL_OFFSETS = (-2, -1, 0, 1, 2)
ELEVATED_ROAD_M = 0.25
ELEVATED_RAY_M = 0.25
REQ_TOL_M = 1e-6

# Puntos elegidos por el Auditor. Reserva (si fallara alguno): R2A03 y R1A11.
# V2 usa la reserva R2A03: el elegido R2A17 (centro z=8640) viola la invariante
# geometrica de la fixture |z_j - S/2| >= 1500 m (§4.4/N11); R1A11 no vale
# porque el disco de 10 m no cabe en su ventana (certified_z - 10 < z0).
PUNTOS = {
    "V1": {
        "candidate": "R2A31",
        "feature_kind": "coast_ns",
        "expected_k": 8,
        "center_pedido": [12480.0, 3288.8],
    },
    "V2": {
        "candidate": "R2A03",
        "feature_kind": "coast_ns",
        "expected_k": 5,
        "center_pedido": [2400.0, 1567.5],
    },
}


class RecertError(RuntimeError):
    """Fallo claro y accionable de la recertificacion."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_jsonl(path: Path) -> list[dict]:
    rows: list[dict] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def matrix_key(rows: object) -> tuple:
    """Huella EXACTA (bytes IEEE-754 de ``y`` + ``sea_b``) de la matriz 16x16."""
    if not isinstance(rows, list) or len(rows) != SIDE:
        raise RecertError(f"matriz no 16x16: {type(rows).__name__} len={len(rows) if isinstance(rows, list) else '?'}")
    out = []
    for r in range(SIDE):
        row = rows[r]
        if not isinstance(row, list) or len(row) != SIDE:
            raise RecertError(f"fila {r} no 16x16")
        for c in range(SIDE):
            cell = row[c]
            if not isinstance(cell, list) or len(cell) != 2:
                raise RecertError(f"celda ({r},{c}) no es [y, sea_b]")
            y = float(cell[0])
            sb = float(cell[1])
            if sb not in (0.0, 1.0):
                raise RecertError(f"celda ({r},{c}) sea_b={sb!r} no es 0/1")
            out.append((struct.pack("<d", y), sb))
    return tuple(out)


def flatten_rows(rows: list[list[list[float]]]) -> list[list[float]]:
    return [[float(rows[r][c][0]), float(rows[r][c][1])] for r in range(SIDE) for c in range(SIDE)]


def verify_session_files(ses_dir: Path) -> dict:
    """Comprueba que los sha256 declarados en procedencia.json cuadran."""
    proc_path = ses_dir / "procedencia.json"
    if not proc_path.is_file():
        raise RecertError(f"{ses_dir.name}: falta procedencia.json")
    proc = load_json(proc_path)
    declared = proc.get("sha256_ficheros") or {}
    if not isinstance(declared, dict) or not declared:
        raise RecertError(f"{ses_dir.name}: procedencia.json sin sha256_ficheros")
    for name, decl in declared.items():
        f = ses_dir / name
        if not f.is_file():
            raise RecertError(f"{ses_dir.name}: falta {name} declarado en procedencia.json")
        got = sha256_file(f)
        if got != decl:
            raise RecertError(f"{ses_dir.name}: sha256 de {name} no cuadra: {got} != {decl}")
    return proc


def session_hello(manifest: dict, proc: dict) -> dict:
    ident = manifest.get("identity") or {}
    return {
        "hello": None,
        "nota": "las sesiones diag no incluyen linea hello; se cita la identidad del manifest",
        "build": ident.get("build"),
        "git_head": ident.get("git_head"),
        "probe_stamp": ident.get("probe_stamp"),
        "peer_builds": ident.get("peer_builds"),
        "solo_servidor_logica": proc.get("solo_servidor_logica"),
        "maquina": proc.get("maquina"),
        "execution_identity": manifest.get("execution_identity"),
    }


def collect_session(ses_dir: Path) -> dict:
    proc = verify_session_files(ses_dir)
    manifest = load_json(ses_dir / "manifest.json")
    part = load_json(ses_dir / "part.json")
    diag_path = ses_dir / "diag_r1.jsonl"
    lines = load_jsonl(diag_path)
    return {
        "sesion": ses_dir.name,
        "diag_path": diag_path,
        "diag_sha256": sha256_file(diag_path),
        "run": (manifest.get("params") or {}).get("run_id"),
        "utc_run": proc.get("utc_run"),
        "sello": (manifest.get("identity") or {}).get("probe_stamp"),
        "build": (manifest.get("identity") or {}).get("build"),
        "git_head": (manifest.get("identity") or {}).get("git_head"),
        "mode": part.get("mode"),
        "counts_as_evidence": part.get("counts_as_evidence"),
        "hello": session_hello(manifest, proc),
        "lines": lines,
        "procedencia": proc,
        "manifest": manifest,
    }


def iter_session_dirs(root: Path) -> list[Path]:
    if not root.is_dir():
        raise RecertError(f"no existe el directorio de sesiones: {root}")
    dirs = [d for d in sorted(root.iterdir()) if d.is_dir() and (d / "diag_r1.jsonl").is_file()]
    if not dirs:
        raise RecertError(f"no hay sesiones con diag_r1.jsonl en {root}")
    return dirs


def _check_identical(per_session: dict[str, tuple], candidate: str, sesiones: list[str]) -> None:
    first = sesiones[0]
    base = per_session[first]
    for s in sesiones[1:]:
        if per_session[s] != base:
            raise RecertError(
                f"{candidate}: la matriz 16x16 NO es identica entre {first} y {s} "
                f"(mismos y float y mismo sea_b exigidos)"
            )


def _require_identical_matrices(per_session_rows: dict[str, object], candidate: str) -> tuple:
    if len(per_session_rows) < 1:
        raise RecertError(f"{candidate}: sin matrices")
    keys = {s: matrix_key(rows) for s, rows in per_session_rows.items()}
    sesiones = list(per_session_rows.keys())
    _check_identical(keys, candidate, sesiones)
    return keys[sesiones[0]]


def require_identical_matrices(per_session_rows: dict[str, object], candidate: str = "punto") -> tuple:
    """Expuesta para tests: exige matrices identicas byte a byte entre sesiones."""
    return _require_identical_matrices(per_session_rows, candidate)


def _central_line(samples: list[list[float]], kind: str) -> list[list[float]]:
    if kind == "coast_ns":
        return [samples[k * SIDE + 8] for k in range(SIDE)]
    return [samples[8 * SIDE + k] for k in range(SIDE)]


def k_star_info(samples: list[list[float]], kind: str) -> dict:
    line = _central_line(samples, kind)
    sea = [1.0 if float(y) <= SEA_LEVEL else 0.0 for y, _sb in line]
    cands = [
        k
        for k in range(K_MIN, K_MAX + 1)
        if all(sea[i] == 0.0 for i in range(0, k)) and all(sea[i] == 1.0 for i in range(k, SIDE))
    ]
    if len(cands) != 1:
        raise RecertError(f"{kind}: corte no unico en la linea central: {cands}")
    k = cands[0]
    land_ys = [float(line[i][0]) for i in range(SIDE) if sea[i] == 0.0]
    sea_ys = [float(line[i][0]) for i in range(SIDE) if sea[i] == 1.0]
    return {
        "k_star": k,
        "sea_line": sea,
        "y_kstar_minus_1": float(line[k - 1][0]),
        "tierra_min_linea_m": min(land_ys),
        "sea_max_m": max(sea_ys) if sea_ys else None,
        "prominence_m": float(line[k - 1][0]) - SEA_LEVEL,
    }


def _recompute_elevated(place: dict) -> bool:
    terrain = float(place.get("terrain_y_m"))
    road = float(place.get("road_y_m", terrain))
    ray_b = float(place.get("ray_hit_b", 0.0))
    hit = float(place.get("hit_y_m", 0.0))
    return bool((road - terrain > ELEVATED_ROAD_M) or (ray_b == 1.0 and hit - terrain > ELEVATED_RAY_M))


def check_placements(
    manifest: dict[str, list[dict]],
    candidate: str,
    cert_x_m: float,
    cert_z_m: float,
    kind: str,
) -> dict:
    """Exige las 5 colocaciones ``placed``/``elevated==false`` en TODAS las sesiones.

    Ademas, cada colocacion tiene que pedir el punto certificado desplazado por la
    normal: ``centro = punto certificado`` y ``+-2`` celdas por la normal, con
    ``|Delta| <= REQ_TOL_M``.
    """
    if kind == "coast_ns":
        exp_axis = "z"
    elif kind == "coast_ew":
        exp_axis = "x"
    else:
        raise RecertError(f"{candidate}: feature_kind desconocido {kind!r}")
    canonical = None
    per_session = {}
    for sesion, places in manifest.items():
        by_offset: dict[int, dict] = {}
        for p in places:
            off = p.get("offset_cells")
            if isinstance(off, bool) or not isinstance(off, int):
                raise RecertError(f"{candidate}/{sesion}: colocacion sin offset_cells entero")
            if off not in NORMAL_OFFSETS:
                raise RecertError(f"{candidate}/{sesion}: offset fuera de NORMAL_OFFSETS: {off}")
            if off in by_offset:
                raise RecertError(f"{candidate}/{sesion}: offset_cells duplicado: {off}")
            by_offset[off] = p
        missing = [o for o in NORMAL_OFFSETS if o not in by_offset]
        if missing:
            raise RecertError(f"{candidate}/{sesion}: faltan colocaciones en offsets {missing}")
        recs = []
        for off in NORMAL_OFFSETS:
            p = by_offset[off]
            if p.get("result") != "placed":
                raise RecertError(f"{candidate}/{sesion}@{off:+d}: result={p.get('result')!r} no es 'placed'")
            if p.get("elevated") is not False:
                raise RecertError(f"{candidate}/{sesion}@{off:+d}: elevated={p.get('elevated')!r} no es False")
            if _recompute_elevated(p):
                raise RecertError(
                    f"{candidate}/{sesion}@{off:+d}: elevacion recalculada contradice elevated=False "
                    f"(terrain={p.get('terrain_y_m')}, road={p.get('road_y_m')}, "
                    f"ray_hit_b={p.get('ray_hit_b')}, hit={p.get('hit_y_m')})"
                )
            req_x = p.get("req_x_m")
            req_z = p.get("req_z_m")
            if (
                isinstance(req_x, bool)
                or not isinstance(req_x, (int, float))
                or isinstance(req_z, bool)
                or not isinstance(req_z, (int, float))
            ):
                raise RecertError(
                    f"{candidate}/{sesion}@{off:+d}: req_x_m/req_z_m ausentes o no numericos "
                    f"(req_x_m={req_x!r}, req_z_m={req_z!r})"
                )
            req_x = float(req_x)
            req_z = float(req_z)
            if not (math.isfinite(req_x) and math.isfinite(req_z)):
                raise RecertError(
                    f"{candidate}/{sesion}@{off:+d}: req_x_m/req_z_m no finitos "
                    f"(req_x_m={req_x!r}, req_z_m={req_z!r})"
                )
            if kind == "coast_ns":
                exp_x = cert_x_m
                exp_z = cert_z_m + off * STEP_M
            else:
                exp_x = cert_x_m + off * STEP_M
                exp_z = cert_z_m
            dx = req_x - exp_x
            dz = req_z - exp_z
            # Negado del par <=: un NaN en dx/dz hace falsa la comparacion y cae en el raise.
            if not (abs(dx) <= REQ_TOL_M and abs(dz) <= REQ_TOL_M):
                raise RecertError(
                    f"{candidate}/{sesion}@{off:+d}: req_ desplazado respecto del punto "
                    f"certificado (pedido=({req_x}, {req_z}), esperado=({exp_x}, {exp_z}), "
                    f"offset={off}, sesion={sesion})"
                )
            if "axis" in p and p.get("axis") != exp_axis:
                raise RecertError(
                    f"{candidate}/{sesion}@{off:+d}: axis={p.get('axis')!r} no es {exp_axis!r}"
                )
            recs.append(
                {
                    "offset_cells": off,
                    "point_id": p.get("point_id"),
                    "terrain_y_m": float(p.get("terrain_y_m")),
                    "road_y_m": float(p.get("road_y_m", p.get("terrain_y_m"))),
                    "ray_hit_b": float(p.get("ray_hit_b", 0.0)),
                    "hit_y_m": float(p.get("hit_y_m", 0.0)),
                    "req_x_m": req_x,
                    "req_z_m": req_z,
                    "elevated": False,
                    "result": "placed",
                }
            )
        per_session[sesion] = recs
        if canonical is None:
            canonical = recs
        elif recs != canonical:
            raise RecertError(f"{candidate}: las colocaciones no coinciden entre sesiones ({sesion})")
    return {
        "colocaciones": canonical or [],
        "sesiones": list(manifest.keys()),
        "ok_all_sessions": True,
    }


def certify_punto(label: str, spec: dict, sessions: list[dict], y_min: float, y_max: float) -> dict:
    candidate = spec["candidate"]
    kind = spec["feature_kind"]
    patch_by_ses: dict[str, dict] = {}
    places_by_ses: dict[str, list[dict]] = {}
    for ses in sessions:
        patches = [x for x in ses["lines"] if x.get("kind") == "patch" and x.get("candidate") == candidate]
        places = [x for x in ses["lines"] if x.get("kind") == "place" and x.get("candidate") == candidate]
        if patches:
            if len(patches) != 1:
                raise RecertError(f"{candidate}/{ses['sesion']}: {len(patches)} parches (se espera 1)")
            patch_by_ses[ses["sesion"]] = patches[0]
        if places:
            places_by_ses[ses["sesion"]] = places
    if len(patch_by_ses) < MIN_SESSIONS:
        raise RecertError(
            f"{candidate}: solo {len(patch_by_ses)} sesion(es) con parche; se exigen >= {MIN_SESSIONS} "
            f"({sorted(patch_by_ses)})"
        )
    missing_places = [s for s in patch_by_ses if s not in places_by_ses]
    if missing_places:
        raise RecertError(f"{candidate}: sesiones sin colocaciones: {missing_places}")
    orphan_places = [s for s in places_by_ses if s not in patch_by_ses]
    if orphan_places:
        raise RecertError(
            f"{candidate}: sesiones con colocaciones huerfanas (sin parche): {orphan_places}"
        )

    rows_by_ses = {}
    meta_by_ses = {}
    for sesion, pt in patch_by_ses.items():
        if pt.get("read_status") != "done":
            raise RecertError(f"{candidate}/{sesion}: read_status={pt.get('read_status')!r}")
        rows_by_ses[sesion] = pt.get("rows")
        meta_by_ses[sesion] = {
            "roi_px": [int(v) for v in pt["roi_px"]],
            "world_roi_m": [float(v) for v in pt["world_roi_m"]],
            "feature_kind": pt.get("feature_kind"),
            "center_x_m": float(pt["center_x_m"]),
            "center_z_m": float(pt["center_z_m"]),
        }
    first = sorted(rows_by_ses)[0]
    base_meta = meta_by_ses[first]
    for sesion, meta in meta_by_ses.items():
        if meta["feature_kind"] != kind:
            raise RecertError(f"{candidate}/{sesion}: feature_kind={meta['feature_kind']!r} != {kind!r}")
        if meta["roi_px"] != base_meta["roi_px"]:
            raise RecertError(f"{candidate}/{sesion}: roi_px distinto ({meta['roi_px']} vs {base_meta['roi_px']})")
        if meta["world_roi_m"] != base_meta["world_roi_m"]:
            raise RecertError(f"{candidate}/{sesion}: world_roi_m distinto")
    matrix_key_val = require_identical_matrices(rows_by_ses, candidate)

    roi_px = base_meta["roi_px"]
    world_roi = base_meta["world_roi_m"]
    rows = rows_by_ses[first]
    samples = flatten_rows(rows)

    det = EV.locate_world_feature_from_patch(samples, world_roi, kind, SEA_LEVEL)
    if det is None:
        raise RecertError(f"{candidate}: locate_world_feature_from_patch devuelve None (no certificable)")
    k = int(det["k_star"])
    if k != int(spec["expected_k"]):
        raise RecertError(f"{candidate}: k* medido {k} != esperado {spec['expected_k']}")
    kinfo = k_star_info(samples, kind)
    if kinfo["k_star"] != k:
        raise RecertError(f"{candidate}: k* de la linea central {kinfo['k_star']} != oraculo {k}")
    if kinfo["tierra_min_linea_m"] < LAND_MIN_REQ:
        raise RecertError(
            f"{candidate}: tierra minima de la linea central {kinfo['tierra_min_linea_m']} < {LAND_MIN_REQ}"
        )
    if kinfo["prominence_m"] < PROM_MIN_M:
        raise RecertError(f"{candidate}: prominencia {kinfo['prominence_m']} < {PROM_MIN_M}")
    if kinfo["sea_max_m"] is not None and kinfo["sea_max_m"] > SEA_LEVEL:
        raise RecertError(f"{candidate}: mar {kinfo['sea_max_m']} > {SEA_LEVEL}")

    lumas = [EV.quantize_luma(float(y), float(sb), y_min, y_max) for y, sb in samples]
    img = EV.detect_image_feature(lumas, roi_px, kind)
    if img is None:
        raise RecertError(f"{candidate}: detect_image_feature devuelve None")
    cu, cv = float(img[0]), float(img[1])

    placements = check_placements(
        {s: places_by_ses[s] for s in patch_by_ses},
        candidate,
        float(det["srv_x_m"]),
        float(det["srv_z_m"]),
        kind,
    )

    celdas = []
    for r in range(SIDE):
        for c in range(SIDE):
            u = roi_px[0] + c
            v = roi_px[1] + r
            x = STEP_M * float(u)
            z = WORLD - STEP_M * float(v)
            y = float(rows[r][c][0])
            sb = float(rows[r][c][1])
            celdas.append(
                {
                    "r": r,
                    "c": c,
                    "u": u,
                    "v": v,
                    "x": x,
                    "z": z,
                    "y": y,
                    "sea_b": sb,
                }
            )

    sesiones = sorted(patch_by_ses)
    return {
        "point_id": label,
        "candidate": candidate,
        "feature_kind": kind,
        "roi_px": roi_px,
        "world_roi_m": world_roi,
        "center_pedido": [float(spec["center_pedido"][0]), float(spec["center_pedido"][1])],
        "samples_256": samples,
        "n_muestras": len(samples),
        "celdas": celdas,
        "k_star": k,
        "k_star_info": kinfo,
        "tierra_min_linea_m": kinfo["tierra_min_linea_m"],
        "prominence_m": kinfo["prominence_m"],
        "sea_max_m": kinfo["sea_max_m"],
        "certified_x_m": float(det["srv_x_m"]),
        "certified_y_m": float(det["srv_y_m"]),
        "certified_z_m": float(det["srv_z_m"]),
        "certified_u_px": cu,
        "certified_v_px": cv,
        "matrix_sha256": sha256_bytes(repr(matrix_key_val).encode("utf-8")),
        "colocaciones": placements["colocaciones"],
        "colocaciones_sesiones": placements["sesiones"],
        "sesiones": sesiones,
        "entradas": [
            {
                "sesion": s,
                "run": next(x["run"] for x in sessions if x["sesion"] == s),
                "sello": next(x["sello"] for x in sessions if x["sesion"] == s),
                "build": next(x["build"] for x in sessions if x["sesion"] == s),
                "git_head": next(x["git_head"] for x in sessions if x["sesion"] == s),
                "diag_sha256": next(x["diag_sha256"] for x in sessions if x["sesion"] == s),
            }
            for s in sesiones
        ],
        "veredicto": "PASA",
    }


def _sessions_root_label(sessions_root: Path) -> str:
    """Etiqueta determinista: relativa POSIX dentro de ROOT, o fuera_del_repo/<name>."""
    p = Path(sessions_root).resolve()
    try:
        rel = p.relative_to(ROOT)
    except ValueError:
        return "<fuera_del_repo>/" + p.name
    return rel.as_posix()


def certify(sessions_root: Path = SESSIONS_ROOT, ref_sel: Path = REF_SEL) -> dict:
    sel = load_json(ref_sel)
    y_min = float(sel["rango_global"]["y_min_m"])
    y_max = float(sel["rango_global"]["y_max_m"])
    dirs = iter_session_dirs(sessions_root)
    sessions = [collect_session(d) for d in dirs]

    script_path = Path(__file__).resolve()
    out: dict = {
        "script": script_path.relative_to(ROOT).as_posix() if ROOT in script_path.parents else str(script_path),
        "script_sha256": sha256_file(script_path),
        "sea_level_m": SEA_LEVEL,
        "land_min_req_m": LAND_MIN_REQ,
        "prominence_min_m": PROM_MIN_M,
        "step_m": STEP_M,
        "world_size_m": WORLD,
        "sessions_root": _sessions_root_label(sessions_root),
        "sesiones_disponibles": [s["sesion"] for s in sessions],
        "rango_global": {"y_min_m": y_min, "y_max_m": y_max},
        "puntos": {},
        "veredicto": "PASA",
    }
    for label, spec in PUNTOS.items():
        out["puntos"][label] = certify_punto(label, spec, sessions, y_min, y_max)

    used = sorted({s for p in out["puntos"].values() for s in p["sesiones"]})
    out["sesiones_usadas"] = used
    out["sesiones"] = [
        {
            "sesion": s["sesion"],
            "run": s["run"],
            "utc_run": s["utc_run"],
            "sello": s["sello"],
            "build": s["build"],
            "git_head": s["git_head"],
            "mode": s["mode"],
            "counts_as_evidence": s["counts_as_evidence"],
            "diag_sha256": s["diag_sha256"],
            "hello": s["hello"],
        }
        for s in sessions
        if s["sesion"] in used
    ]
    return out


def main() -> int:
    try:
        out = certify()
    except RecertError as exc:
        print(f"RECERT FALLA: {exc}")
        return 1
    text = json.dumps(out, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print(f"escrito {OUT}")
    print(f"sha256={sha256_file(OUT)}")
    for label, p in out["puntos"].items():
        print(
            f"{label} ({p['candidate']}) k*={p['k_star']} "
            f"cert=({p['certified_x_m']},{p['certified_y_m']},{p['certified_z_m']}) "
            f"tierra_min={p['tierra_min_linea_m']} prom={p['prominence_m']} "
            f"sesiones={p['sesiones']} colocaciones={len(p['colocaciones'])} veredicto={p['veredicto']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
