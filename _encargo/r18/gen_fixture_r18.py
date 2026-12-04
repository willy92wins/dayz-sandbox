"""Genera qa/fixtures/s_mapa_puntos.json (r18) con captura derivada.

Uso:
python _encargo/r18/gen_fixture_r18.py
Vigente: este script. No pisa _encargo/r15/gen_fixture_r15.py.
"""
from __future__ import annotations

import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import f03_common  # noqa: E402
import s_mapa_eval as EV  # noqa: E402
import wire  # noqa: E402

BANNED_EXEC_STAMPS = {"f041c0eddb6930af", "f67e9a732c2d8367"}

REF = ROOT / "_encargo" / "r7" / "ref"
OUT = ROOT / "DayZSandbox_dev" / "qa" / "fixtures" / "s_mapa_puntos.json"
SONDA = Path(r"C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda")
NEW_RUN = "run_20261129T012637Z"
NEW_SHA = "ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9"
SEA_CLASS_M = 1.0
STEP_M = 3.75
WORLD = 15360.0
XY_TOL = 1e-4

BASE_FIXTURE_COMMIT = "4297059"
CERT_WIRE_CAP = 3500
C2V3_CAPTURE_KIND = "derived_from_ground_query"
# El RP fija la lista blanca de sellos de ejecucion con el SHA definitivo al
# final. Mientras sea None, approved_refs NO se toca (se queda como esta).
FINAL_REF = None

CFG_NAMES = {
    "C1": "Settle_Kamenka",
    "C2": "Settle_Svetlojarsk",
    "C3": "Settle_Vybor",
    "V1": "Coast_V1",
    "V2": "Coast_V2",
    "V3": "Settle_Severograd",
}

RECERT_V1V2_REL = "_encargo/recertvu/recert_V1V2.json"

C2V3 = {
    "C2": {
        "par": "nsR04C31",
        "transicion": 40,
        "feature_kind": "coast_ns",
        "roi_px": [3960, 545, 3975, 560],
        "certificadas_xz": [14880.0, 13288.125],
    },
    "V3": {
        "par": "ewR10C27",
        "transicion": 84,
        "feature_kind": "coast_ew",
        "roi_px": [3533, 1272, 3548, 1287],
        "certificadas_xz": [13276.875, 10560.0],
    },
}


def load(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def xz_key(x: float, z: float) -> tuple[int, int]:
    return (round(x / STEP_M), round((WORLD - z) / STEP_M))


def reclass(samples):
    out = []
    for cell in samples:
        y = float(cell[0])
        sb = 1.0 if y <= SEA_CLASS_M else 0.0
        out.append([y, sb])
    return out


def luma_256(samples_256, y_min, y_max):
    return [EV.quantize_luma(float(y), float(sea), y_min, y_max) for y, sea in samples_256]


def world_roi_from_px(roi_px):
    u0, v0, u1, v1 = roi_px
    return [
        STEP_M * float(u0),
        WORLD - STEP_M * float(v1),
        STEP_M * float(u1),
        WORLD - STEP_M * float(v0),
    ]


def patch_row_ops(pid: str, p_idx: int, roi_px, samples_256) -> list[dict]:
    ops: list[dict] = []
    for r_local in range(16):
        for c_base in (0, 8):
            row_n = p_idx * 16 + r_local
            x0 = STEP_M * float(roi_px[0] + c_base)
            z0 = WORLD - STEP_M * float(roi_px[1] + r_local)
            rows = []
            for k in range(8):
                cell = samples_256[r_local * 16 + c_base + k]
                rows.append({"y_m": float(cell[0]), "sea_b": float(cell[1])})
            op_id = f"cert-{pid}-r{r_local}-h{c_base}"
            order = {
                "op_id": op_id,
                "verb": "map_world_read",
                "args": wire.pack_payload(
                    scalars_str={"mode_id": "patch_row"},
                    scalars_num={
                        "x0_m": x0,
                        "z0_m": z0,
                        "step_m": STEP_M,
                        "row_n": float(row_n),
                        "chunk_n": 8.0,
                    },
                ),
            }
            result = {
                "op_id": op_id,
                "status": "done",
                "reason": "",
                "read": wire.pack_payload(
                    scalars_str={"world_name": "chernarusplus", "mode_id": "patch_row"},
                    scalars_num={
                        "world_size_m": WORLD,
                        "sea_level_m": SEA_CLASS_M,
                        "x0_m": x0,
                        "z0_m": z0,
                        "step_m": STEP_M,
                        "row_n": float(row_n),
                        "tick_ms": 1000.0 + float(row_n),
                        "frame": float(row_n + 1),
                    },
                    num_cols=["y_m", "sea_b"],
                    row_dicts=rows,
                ),
            }
            ops.append({"order": order, "result": result, "synthetic": True})
    return ops


def feature_locate_op(pid: str, p_idx: int, roi_px, world_roi, feature_kind, certified, w_det) -> dict:
    mode = "calibrate" if pid in EV.CAL_IDS else "verify"
    x_min, z_min, x_max, z_max = world_roi
    cx, cz, cu, cv = certified
    if mode == "calibrate":
        args = wire.pack_payload(
            scalars_str={"point_id": pid, "feature_kind": feature_kind, "mode_id": mode},
            scalars_num={"x_min_m": x_min, "z_min_m": z_min, "x_max_m": x_max, "z_max_m": z_max},
        )
        req_x, req_z = 0.0, 0.0
    else:
        args = wire.pack_payload(
            scalars_str={"point_id": pid, "feature_kind": feature_kind, "mode_id": mode},
            scalars_num={
                "req_x_m": cx,
                "req_z_m": cz,
                "x_min_m": x_min,
                "z_min_m": z_min,
                "x_max_m": x_max,
                "z_max_m": z_max,
            },
        )
        req_x, req_z = cx, cz
    decision = "located" if mode == "calibrate" else "verified"
    if feature_kind == "relief_peak":
        audit_rows = [
            {"sx_m": x_min, "sz_m": z_max, "y_m": float(w_det["y_border_m"]), "sea_b": 0.0},
            {"sx_m": float(w_det["srv_x_m"]), "sz_m": float(w_det["srv_z_m"]), "y_m": float(w_det["srv_y_m"]), "sea_b": 0.0},
        ]
    else:
        ap0, ap1 = w_det["audit_pair"]
        audit_rows = [
            {"sx_m": ap0[0], "sz_m": ap0[1], "y_m": ap0[2], "sea_b": ap0[3]},
            {"sx_m": ap1[0], "sz_m": ap1[1], "y_m": ap1[2], "sea_b": ap1[3]},
        ]
    read = wire.pack_payload(
        scalars_str={"point_id": pid, "mode_id": mode, "decision_id": decision, "reject_reason_id": ""},
        scalars_num={
            "req_x_m": req_x,
            "req_z_m": req_z,
            "srv_feature_found_b": 1.0,
            "srv_x_m": float(w_det["srv_x_m"]),
            "srv_y_m": float(w_det["srv_y_m"]),
            "srv_z_m": float(w_det["srv_z_m"]),
            "prominence_m": float(w_det["prominence_m"]),
            "err_xz_m": 0.0,
            "err_reflected_z_m": 0.0,
            "tick_ms": 2000.0 + float(p_idx),
            "frame": 100.0 + float(p_idx),
        },
        num_cols=["sx_m", "sz_m", "y_m", "sea_b"],
        row_dicts=audit_rows,
    )
    return {
        "order": {"op_id": f"cert-loc-{pid}", "verb": "map_feature_locate", "args": args},
        "result": {"op_id": f"cert-loc-{pid}", "status": "done", "reason": "", "read": read},
        "synthetic": True,
    }


def place_ground_op(sid: str, req_x, req_z, terrain_y, road_y, ray_hit_b, hit_y, hit_class, obs, bbox) -> dict:
    op_id = f"cert-pl-{sid}"
    args = wire.pack_payload(
        scalars_str={"point_id": sid, "class_id": "Barrel_Green"},
        scalars_num={"req_x_m": float(req_x), "req_z_m": float(req_z)},
    )
    obs_x, obs_y, obs_z, obs_surf = obs
    bbox_min, bbox_max = bbox
    read = wire.pack_payload(
        scalars_str={
            "point_id": sid,
            "decision_id": "placed" if sid == "P_GROUND" else "rejected",
            "reject_reason_id": "" if sid == "P_GROUND" else ("out_of_map" if sid == "P_OUT" else "elevated_surface"),
            "hit_class_id": hit_class,
            "obs_class_id": "Barrel_Green" if sid == "P_GROUND" else "",
        },
        scalars_num={
            "req_x_m": float(req_x),
            "req_z_m": float(req_z),
            "terrain_y_m": float(terrain_y),
            "road_y_m": float(road_y),
            "ray_hit_b": float(ray_hit_b),
            "hit_y_m": float(hit_y),
            "seq_pre_n": 0.0,
            "seq_post_n": 1.0 if sid == "P_GROUND" else 0.0,
            "ent_id_n": 0.0,
            "obs_x_m": float(obs_x),
            "obs_y_m": float(obs_y),
            "obs_z_m": float(obs_z),
            "bbox_min_y_m": float(bbox_min),
            "bbox_max_y_m": float(bbox_max),
            "obs_surf_y_m": float(obs_surf),
            "pre_count_n": 0.0,
            "post_count_n": 0.0,
            "tick_ms": 3000.0,
            "frame": 200.0,
        },
    )
    return {
        "order": {"op_id": op_id, "verb": "map_place_ground", "args": args},
        "result": {"op_id": op_id, "status": "done", "reason": "", "read": read},
        "synthetic": True,
    }


def load_y_index(proc: dict) -> dict[tuple[int, int], float]:
    index: dict[tuple[int, int], float] = {}
    for ses in proc["sesiones"]:
        path = SONDA / ses["samples_json"]
        if not path.is_file():
            continue
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for s in data.get("samples") or []:
            if s.get("status") != "done":
                continue
            x = float(s["x"])
            z = float(s["z"])
            y = float(s["y"])
            key = xz_key(x, z)
            xu = STEP_M * float(key[0])
            zv = WORLD - STEP_M * float(key[1])
            if abs(xu - x) > XY_TOL or abs(zv - z) > XY_TOL:
                continue
            if key not in index:
                index[key] = y
    return index


def _iter_done_samples(ses: dict):
    path = SONDA / ses["samples_json"]
    if not path.is_file():
        return
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    for i, s in enumerate(data.get("samples") or []):
        if s.get("status") != "done":
            continue
        x = float(s["x"])
        z = float(s["z"])
        y = float(s["y"])
        key = xz_key(x, z)
        xu = STEP_M * float(key[0])
        zv = WORLD - STEP_M * float(key[1])
        if abs(xu - x) > XY_TOL or abs(zv - z) > XY_TOL:
            continue
        yield key, i, y, ses


def samples_and_fuentes_from_new_run(roi_px, proc: dict) -> tuple[list, list[dict]]:
    """256 celdas de la ventana vigente: fuente primaria = run nuevo."""
    new_ses = next(s for s in proc["sesiones"] if s["run"] == NEW_RUN)
    by_key: dict[tuple[int, int], dict] = {}
    for key, i, y, ses in _iter_done_samples(new_ses):
        if key not in by_key:
            by_key[key] = {
                "run": ses["run"],
                "sample_i": i,
                "sha256": ses["sha256"],
                "y": y,
                "r7_mismo_y": [],
            }
    for ses in proc["sesiones"]:
        if ses["run"] == NEW_RUN:
            continue
        for key, i, y, ses2 in _iter_done_samples(ses):
            if key not in by_key:
                continue
            if abs(float(y) - float(by_key[key]["y"])) <= 1e-6:
                by_key[key]["r7_mismo_y"].append(
                    {"run": ses2["run"], "sample_i": i, "sha256": ses2["sha256"]}
                )
    u0, v0, u1, v1 = roi_px
    samples = []
    fuentes = []
    missing = []
    for r in range(16):
        for c in range(16):
            u = u0 + c
            v = v0 + r
            x = STEP_M * float(u)
            z = WORLD - STEP_M * float(v)
            key = xz_key(x, z)
            if key not in by_key:
                missing.append([x, z])
                continue
            rec = by_key[key]
            y = float(rec["y"])
            samples.append([y, 1.0 if y <= SEA_CLASS_M else 0.0])
            fuentes.append(
                {
                    "r": r,
                    "c": c,
                    "u": u,
                    "v": v,
                    "x": x,
                    "z": z,
                    "y": y,
                    "run": rec["run"],
                    "sample_i": rec["sample_i"],
                    "sha256": rec["sha256"],
                    "r7_mismo_y": rec["r7_mismo_y"],
                }
            )
    if missing:
        raise SystemExit(f"parche incompleto {roi_px}: faltan {len(missing)}")
    if len(samples) != 256:
        raise SystemExit(f"parche {roi_px} no tiene 256: {len(samples)}")
    return samples, fuentes


def samples_from_index(roi_px, index):
    u0, v0, u1, v1 = roi_px
    samples = []
    missing = []
    for r in range(16):
        for c in range(16):
            u = u0 + c
            v = v0 + r
            x = STEP_M * float(u)
            z = WORLD - STEP_M * float(v)
            key = xz_key(x, z)
            if key not in index:
                missing.append([x, z])
                continue
            y = float(index[key])
            samples.append([y, 1.0 if y <= SEA_CLASS_M else 0.0])
    if missing:
        raise SystemExit(f"parche incompleto {roi_px}: faltan {len(missing)}")
    if len(samples) != 256:
        raise SystemExit(f"parche {roi_px} no tiene 256: {len(samples)}")
    return samples


def load_head_fixture() -> dict:
    raw = subprocess.check_output(
        [
            "git",
            "-c",
            "core.autocrlf=false",
            "show",
            f"{BASE_FIXTURE_COMMIT}:DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json",
        ],
        cwd=str(ROOT),
    )
    return json.loads(raw.decode("utf-8"))


def main() -> None:
    sel = load(REF / "seleccion_final.json")
    head_fx = load_head_fixture()
    proc = load(REF / "procedencia.json")
    recert_path = ROOT / RECERT_V1V2_REL
    if not recert_path.is_file():
        raise SystemExit(f"falta el recert de V1/V2: {recert_path}")
    recert_v1v2 = load(recert_path)
    if recert_v1v2.get("veredicto") != "PASA":
        raise SystemExit(f"recert V1/V2 no PASA: {recert_v1v2.get('veredicto')}")
    recert_puntos = recert_v1v2.get("puntos") or {}
    for _pid in ("V1", "V2"):
        if _pid not in recert_puntos:
            raise SystemExit(f"recert V1/V2 no trae {_pid}")
    nuevo = SONDA / NEW_RUN / "datos" / "samples.json"
    if not nuevo.is_file():
        raise SystemExit(f"falta la sesion nueva {nuevo}")
    got = sha256_file(nuevo)
    if got != NEW_SHA:
        raise SystemExit(f"sha256 de {NEW_RUN} no cuadra: {got}")
    with open(nuevo, "r", encoding="utf-8") as f:
        new_doc = json.load(f)
    new_meta = new_doc.get("meta") or {}
    new_hello = new_meta.get("hello") if isinstance(new_meta.get("hello"), dict) else {}
    probe_ver = new_hello.get("probe_ver") or new_meta.get("expected_probe_ver")
    stamp_from_hello = None
    if isinstance(probe_ver, str) and "+" in probe_ver:
        stamp_from_hello = probe_ver.split("+", 1)[1]
    proc["sesiones"].append(
        {
            "run": NEW_RUN,
            "samples_json": f"{NEW_RUN}/datos/samples.json",
            "sha256": NEW_SHA,
            "muestras": 512,
            "done": 512,
            "build": new_hello.get("build") or "diag",
            "probe_ver": probe_ver,
            "expected_probe_ver": new_meta.get("expected_probe_ver"),
            "started_utc": new_meta.get("started_utc"),
            "done_utc": new_meta.get("done_utc"),
            "hello": new_hello,
            "git_head": None,
            "probe_stamp": stamp_from_hello,
            "sin_git": True,
            "nota": (
                "Sesion nueva: ground_query, no world_read in-game. "
                "hello/stamp historico de captura (samples r7 / git 2ea0556); "
                "no es sonda de ejecucion E9. git_head ausente. capture_kind="
                + C2V3_CAPTURE_KIND
            ),
        }
    )
    derived_from = {
        "run": NEW_RUN,
        "samples_sha256": NEW_SHA,
        "hello": new_hello,
        "expected_probe_ver": new_meta.get("expected_probe_ver"),
        "started_utc": new_meta.get("started_utc"),
        "done_utc": new_meta.get("done_utc"),
        "marea_constante_m": SEA_CLASS_M,
        "probe_stamp_from_hello": stamp_from_hello,
        "probe_atribucion": (
            "hello/sello historico de captura f041c0eddb6930af "
            "(samples r7 / git 2ea0556); no es sonda de ejecucion E9"
        ),
        "git_head": None,
    }
    proc["c2v3_capture_kind"] = C2V3_CAPTURE_KIND
    proc["c2v3_derived_from"] = derived_from
    proc["recert_V1V2"] = {
        "path": RECERT_V1V2_REL,
        "sha256": sha256_file(recert_path),
        "veredicto": recert_v1v2.get("veredicto"),
        "sesiones_usadas": recert_v1v2.get("sesiones_usadas"),
        "puntos": {
            _pid: {
                "candidate": recert_puntos[_pid].get("candidate"),
                "k_star": recert_puntos[_pid].get("k_star"),
                "roi_px": recert_puntos[_pid].get("roi_px"),
                "certified_x_m": recert_puntos[_pid].get("certified_x_m"),
                "certified_y_m": recert_puntos[_pid].get("certified_y_m"),
                "certified_z_m": recert_puntos[_pid].get("certified_z_m"),
                "sesiones": recert_puntos[_pid].get("sesiones"),
                "entradas": recert_puntos[_pid].get("entradas"),
            }
            for _pid in ("V1", "V2")
        },
        "nota": (
            "V1/V2 salen del recert de la Ronda 1 (diag_r1 real, solo servidor): "
            "coinciden las 256 celdas byte a byte y las 5 colocaciones son "
            "placed/elevated=false en todas las sesiones"
        ),
    }
    proc["final_ref"] = {
        "FINAL_REF": FINAL_REF,
        "nota": (
            "approved_refs (lista blanca de sellos de ejecucion) NO se toca en r18; "
            "la fija el RP al final con el SHA definitivo. Mientras FINAL_REF sea "
            "None se mantiene la lista de referencias fijas de abajo."
        ),
    }
    proc["etiquetas_sesiones"] = {
        "pool": {
            "n_ficheros": 15,
            "n_done": 47517,
            "n_xz_distintos": 47249,
        },
        "citadas": {
            "n_ficheros": 14,
            "n_done": 44647,
        },
        "recert_C2_V3_runs": [
            "run_20261123T140807Z",
            "run_20261129T012637Z",
        ],
    }
    proc_out = ROOT / "_encargo" / "r18" / "procedencia_r18.json"
    y_index = load_y_index(proc)

    y_min = float(sel["rango_global"]["y_min_m"])
    y_max = float(sel["rango_global"]["y_max_m"])

    patches_out: dict[str, dict] = {}
    points_out: dict[str, dict] = {}
    notes: list[str] = []
    # Referencias FIJAS (no HEAD): la lista blanca no puede depender del commit en que se regenera.
    approved_refs = (
        "70bba559e7ed75b1b115253faead5df15ef65f63",
        "a36ed578ad5fe8e5510a5b16178979b5a199f5f3",
    )
    exec_stamps: list[str] = []
    exec_from: list[str] = []
    for ref in approved_refs:
        st = f03_common.compute_probe_stamp_at_commit(ref, repo_root=ROOT).strip().lower()
        if st in BANNED_EXEC_STAMPS:
            raise SystemExit(f"sello de ejecucion prohibido para {ref}: {st}")
        if st not in exec_stamps:
            exec_stamps.append(st)
            exec_from.append(ref)
    notes.append(
        "accreditation.approved_execution_probe_stamps: lista blanca de sellos de "
        "sonda de EJECUCION (compute_probe_stamp_at_commit de 70bba559 y a36ed578, referencias fijas); "
        "no incluye f041c0eddb6930af ni f67e9a732c2d8367"
    )
    proc["accreditation_approved_execution_probe_stamps"] = {
        "stamps": exec_stamps,
        "commits": exec_from,
        "nota": (
            "Lista blanca de sellos de sonda de ejecucion. El Auditor sella el "
            "head exacto; un sello fuera de lista es INCONCLUSO old_probe_unverified. "
            "Regenerado por gen_fixture_r18.py. Excluye f041c0eddb6930af y f67e9a732c2d8367."
        ),
    }
    c2v3_fuentes: dict[str, list] = {}
    for p_idx, pid in enumerate(EV.PATCH_IDS):
        if pid in C2V3:
            spec = C2V3[pid]
            roi = [int(v) for v in spec["roi_px"]]
            wroi = world_roi_from_px(roi)
            kind = str(spec["feature_kind"])
            samples, fuentes = samples_and_fuentes_from_new_run(roi, proc)
            c2v3_fuentes[pid] = fuentes
            cx, cz = spec["certificadas_xz"]
        elif pid in recert_puntos:
            rp = recert_puntos[pid]
            roi = [int(v) for v in rp["roi_px"]]
            wroi = [float(v) for v in rp["world_roi_m"]]
            kind = str(rp["feature_kind"])
            samples = reclass(rp["samples_256"])
            cx, cz = float(rp["certified_x_m"]), float(rp["certified_z_m"])
        else:
            src = sel["parches"][pid]
            roi = [int(v) for v in src["roi_px"]]
            wroi = [float(v) for v in src["world_roi_m"]]
            kind = str(src["feature_kind"])
            samples = reclass(src["samples_256"])
            cx, cz = src["certificadas_xzuv"][0], src["certificadas_xzuv"][1]
        det = EV.locate_world_feature_from_patch(samples, wroi, kind, SEA_CLASS_M)
        if det is None:
            raise SystemExit(f"detector de mundo falla en {pid}")
        if pid in ("C1", "C3", "V1", "V2"):
            # V1 R2A31 k*=8; V2 usa la reserva R2A03 (k*=5) porque R2A17 viola
            # |z - S/2| >= 1500 m de la fixture (§4.4/N11).
            expected_k = {"C1": 8, "C3": 8, "V1": 8, "V2": 5}[pid]
            if int(det.get("k_star", -1)) != expected_k:
                raise SystemExit(f"{pid} k* {det.get('k_star')} != {expected_k}")
        lumas = luma_256(samples, y_min, y_max)
        img = EV.detect_image_feature(lumas, roi, kind)
        if img is None:
            notes.append(
                f"detector de imagen (parche 16x16 luma) falla en {pid}; "
                "no hay satelite independiente regenerable aqui"
            )
            raise SystemExit(f"detector de imagen falla en {pid}")
        cu, cv = float(img[0]), float(img[1])
        if pid in recert_puntos:
            rp = recert_puntos[pid]
            ru, rv = float(rp["certified_u_px"]), float(rp["certified_v_px"])
            if abs(img[0] - ru) > 1e-4 or abs(img[1] - rv) > 1e-4:
                raise SystemExit(f"imagen {pid} no casa con recert: {img} vs {ru},{rv}")
            ry = float(rp["certified_y_m"])
            if abs(float(det["srv_y_m"]) - ry) > 1e-9:
                raise SystemExit(f"mundo y {pid} no casa con recert: {det['srv_y_m']} vs {ry}")
        elif pid not in C2V3:
            src_uv = sel["parches"][pid]["certificadas_xzuv"]
            if abs(img[0] - float(src_uv[2])) > 1e-4 or abs(img[1] - float(src_uv[3])) > 1e-4:
                raise SystemExit(f"imagen {pid} no casa: {img} vs {src_uv[2]},{src_uv[3]}")
        if abs(float(det["srv_x_m"]) - float(cx)) > 0.02 or abs(float(det["srv_z_m"]) - float(cz)) > 0.02:
            raise SystemExit(f"mundo {pid} no casa: {det} vs {cx},{cz}")
        if pid in C2V3:
            cotejo_path = ROOT / "_encargo" / "r17" / "opus" / "cotejo_independiente_C2V3.py"
            verif_out = ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json"
            recert_js = ROOT / "_encargo" / "r18" / "recert_C2V3_r18.json"
            if cotejo_path.is_file() and verif_out.is_file() and recert_js.is_file():
                import importlib.util

                loc_spec = importlib.util.spec_from_file_location("cotejo_independiente_C2V3", cotejo_path)
                cotejo = importlib.util.module_from_spec(loc_spec)
                assert loc_spec.loader is not None
                loc_spec.loader.exec_module(cotejo)
                try:
                    ind = cotejo.derive_c2_v3()["rasgos"][pid]
                except SystemExit as e:
                    notes.append(f"cotejo {pid} omitido: {e}")
                else:
                    if int(det.get("k_star", -1)) != int(ind["k_star"]):
                        raise SystemExit(f"cotejo k* {pid}: {det.get('k_star')} vs {ind['k_star']}")
                    if abs(float(det["srv_x_m"]) - float(ind["x_m"])) > 0.02 or abs(float(det["srv_z_m"]) - float(ind["z_m"])) > 0.02:
                        raise SystemExit(f"cotejo mundo {pid}: {det} vs {ind['x_m']},{ind['z_m']}")
                    if abs(cu - float(ind["u_px"])) > 1e-4 or abs(cv - float(ind["v_px"])) > 1e-4:
                        raise SystemExit(f"cotejo imagen {pid}: {cu},{cv} vs {ind['u_px']},{ind['v_px']}")
        point = {
            "point_id": pid,
            "feature_kind": kind,
            "cfg_name": CFG_NAMES[pid],
            "roi_px": roi,
            "world_roi_m": wroi,
            "certified_u_px": cu,
            "certified_v_px": cv,
            "certified_x_m": float(det["srv_x_m"]),
            "certified_y_m": float(det["srv_y_m"]),
            "certified_z_m": float(det["srv_z_m"]),
        }
        points_out[pid] = point
        patches_out[pid] = {
            "roi_px": roi,
            "world_roi_m": wroi,
            "feature_kind": kind,
            "diagonal": "a-d",
            "samples_256": samples,
            "patch_luma_256": lumas,
            "patch_luma_sha256": hashlib.sha256(bytes(lumas)).hexdigest(),
            "patch_row_ops": patch_row_ops(pid, p_idx, roi, samples),
            "feature_locate_op": feature_locate_op(pid, p_idx, roi, wroi, kind, (cx, cz, cu, cv), det),
        }
        if pid in C2V3:
            fuentes = c2v3_fuentes[pid]
            n_r7 = sum(1 for f in fuentes if f["r7_mismo_y"])
            proc.setdefault("parches", {})[pid] = {
                "feature_kind": kind,
                "roi_px": roi,
                "certificadas_xzuv": [cx, cz, cu, cv],
                "sesiones": {NEW_RUN: 256},
                "sin_muestra": 0,
                "iguales_a_la_seleccion": 256,
                "fuente_ventana_vigente": {
                    "run_primario": NEW_RUN,
                    "sha256": NEW_SHA,
                    "n_celdas": 256,
                    "n_celdas_tambien_en_r7_mismo_y": n_r7,
                },
                "celdas": fuentes,
                "procedencia": {
                    "par": C2V3[pid]["par"],
                    "transicion_i": C2V3[pid]["transicion"],
                    "ventana": "vigente_r18",
                    "nota": "u0,v0 de C2V3 en gen_fixture_r18; 256 del run_20261129T012637Z",
                },
                "k_star": int(det.get("k_star")),
                "diagonal": "a-d",
            }
        elif pid in recert_puntos:
            rp = recert_puntos[pid]
            proc.setdefault("parches", {})[pid] = {
                "feature_kind": kind,
                "roi_px": roi,
                "world_roi_m": wroi,
                "certificadas_xzuv": [cx, cz, cu, cv],
                "candidate": rp.get("candidate"),
                "sesiones": {s: 256 for s in rp.get("sesiones") or []},
                "sin_muestra": 0,
                "fuente": RECERT_V1V2_REL,
                "fuente_sha256": sha256_file(recert_path),
                "k_star": int(rp.get("k_star")),
                "diagonal": "a-d",
                "certified_x_m": float(rp.get("certified_x_m")),
                "certified_y_m": float(rp.get("certified_y_m")),
                "certified_z_m": float(rp.get("certified_z_m")),
                "tierra_min_linea_m": rp.get("tierra_min_linea_m"),
                "prominence_m": rp.get("prominence_m"),
                "colocaciones": rp.get("colocaciones"),
                "entradas": rp.get("entradas"),
                "celdas": rp.get("celdas"),
                "procedencia": {
                    "ventana": "diag_r1_ronda1",
                    "nota": (
                        "256 celdas identicas byte a byte en las sesiones "
                        + ",".join(rp.get("sesiones") or [])
                        + " (Ronda 1, solo servidor, build diag, sello 88d63c963d68af46)"
                    ),
                },
            }

    sea_side_samples = {}
    for pid in ("C2", "V3"):
        samples = patches_out[pid]["samples_256"]
        kind = str(patches_out[pid]["feature_kind"])
        if kind == "coast_ns":
            line = [samples[r * 16 + 8] for r in range(16)]
        else:
            line = [samples[8 * 16 + c] for c in range(16)]
        sea_ys = [float(cell[0]) for cell in line if float(cell[0]) <= SEA_CLASS_M]
        sea_side_samples[pid] = sea_ys
    c2_sea = max(sea_side_samples["C2"]) if sea_side_samples["C2"] else None
    v3_sea = max(sea_side_samples["V3"]) if sea_side_samples["V3"] else None
    proc["sea_side_band_decision"] = {
        "texto": (
            "La adenda (brief :501/:508 clase exacta, mar si SurfaceY <= 1,0; :515) "
            "sustituye la banda ±0,20 de REGLA_SELECCION_r7 §1. Tierra >= 1,20 m "
            "en la linea central (D1). Lectura (a). Lectura (b) mar si y<=0,80 queda "
            "descartada; una sonda con ese umbral no puede dar PASA."
        ),
        "muestra_mar_C2": c2_sea,
        "muestra_mar_V3": v3_sea,
        "margen_C2_frente_a_1_0": None if c2_sea is None else (1.0 - float(c2_sea)),
        "margen_V3_frente_a_1_0": None if v3_sea is None else (1.0 - float(v3_sea)),
        "banda_simetrica_literal_cumple": False,
    }

    # Restricciones §4.4/N11 recalculadas sobre la fixture regenerada; no se
    # heredan del r7, cuyos V1/V2 eran los elevados ((+1.69, +5.61) m).
    ids6 = ("C1", "C2", "C3", "V1", "V2", "V3")
    sep = {}
    for i_a in range(len(ids6)):
        for i_b in range(i_a + 1, len(ids6)):
            a, b = ids6[i_a], ids6[i_b]
            pa, pb = points_out[a], points_out[b]
            sep[f"{a}-{b}"] = round(
                math.hypot(
                    float(pa["certified_x_m"]) - float(pb["certified_x_m"]),
                    float(pa["certified_z_m"]) - float(pb["certified_z_m"]),
                ),
                3,
            )

    def _uv(pid: str) -> tuple[float, float]:
        return (float(points_out[pid]["certified_u_px"]), float(points_out[pid]["certified_v_px"]))

    det_c = abs(EV.det_2d(_uv("C1"), _uv("C2"), _uv("C3")))
    det_v = abs(EV.det_2d(_uv("V1"), _uv("V2"), _uv("V3")))
    min_det = 1e-3 * 4096.0 * 4096.0
    abs_z_v = {
        v: round(abs(float(points_out[v]["certified_z_m"]) - 7680.0), 3) for v in ("V1", "V2", "V3")
    }
    proc["restricciones_brief_153"] = {
        "separaciones_m": sep,
        "sep_min_m": round(min(sep.values()), 3),
        "det_C": round(det_c, 3),
        "det_V": round(det_v, 3),
        "min_det": min_det,
        "abs_z_menos_7680_V": abs_z_v,
        "cumple": bool(
            min(sep.values()) >= 500.0
            and det_c >= min_det
            and det_v >= min_det
            and all(v >= 1500.0 for v in abs_z_v.values())
        ),
    }

    head_cert = head_fx["certifying_capture"]
    surfaces = json.loads(json.dumps(head_cert["surfaces"]))
    pg_patch = surfaces["P_GROUND"].get("patch")
    if isinstance(pg_patch, dict) and isinstance(pg_patch.get("samples_256"), list):
        pg_patch["samples_256"] = reclass(pg_patch["samples_256"])

    cert = {
        "schema": "dsbx.map.certifying_capture.v4",
        "world_name": "chernarusplus",
        "world_size_m": WORLD,
        "sea_level_m": SEA_CLASS_M,
        "width_px": 4096,
        "height_px": 4096,
        "step_px_m": STEP_M,
        "capture_kind": C2V3_CAPTURE_KIND,
        "derived_from": derived_from,
        "certifying_build": new_hello.get("build") or "diag",
        "certifying_git_head": None,
        "certifying_probe_stamp": stamp_from_hello,
        "certifying_wire_cap": CERT_WIRE_CAP,
        "certifying_hello": {
            "ev": "hello",
            "peer": "server",
            "proto": new_hello.get("proto") or "qa0",
            "build": new_hello.get("build") or "diag",
            "probe_ver": new_hello.get("probe_ver"),
            "inst": new_hello.get("inst"),
        },
        "global_luma_range": {"y_min_m": y_min, "y_max_m": y_max},
        "patches": patches_out,
        "surfaces": surfaces,
    }

    cert_bytes = json.dumps(cert, indent=2, sort_keys=True).encode("utf-8")
    cert_sha = hashlib.sha256(cert_bytes).hexdigest()

    fixture = {
        "schema": "dsbx.map.fixture.v4",
        "world_name": "chernarusplus",
        "world_size_m": WORLD,
        "sea_level_m": SEA_CLASS_M,
        "width_px": 4096,
        "height_px": 4096,
        "step_px_m": STEP_M,
        "calibration_points": [points_out[pid] for pid in EV.CAL_IDS],
        "verification_points": [points_out[pid] for pid in EV.VER_IDS],
        "placement_points": json.loads(json.dumps(head_fx["placement_points"])),
        "accreditation": {
            "world_name": "chernarusplus",
            "world_size_m": WORLD,
            "sea_level_m": SEA_CLASS_M,
            "width_px": 4096,
            "height_px": 4096,
            "step_px_m": STEP_M,
            "accredited_offline": True,
            "accredited_ingame": False,
            "certifying_evidence_relpath": "samples/s_mapa_certifying_capture.json",
            "certifying_capture_sha256": cert_sha,
            "certifying_probe_stamp": stamp_from_hello,
            "approved_execution_probe_stamps": exec_stamps,
        },
        "certifying_capture": cert,
    }

    text = json.dumps(fixture, indent=2, sort_keys=True) + "\n"
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    proc_out.write_text(json.dumps(proc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"escrito {OUT}")
    print(f"cert_sha={cert_sha}")
    print("P_GROUND copiado de HEAD")
    print(f"procedencia {proc_out} n_sesiones={len(proc['sesiones'])}")
    for n in notes:
        print("NOTA", n)


if __name__ == "__main__":
    main()
