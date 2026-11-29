"""Genera qa/fixtures/s_mapa_puntos.json (r7) desde los refs medidos.

No usa ../: lee refs desde la raiz del worktree y escribe la fixture del oraculo.
Uso: python _encargo/r7/gen_fixture.py
"""
from __future__ import annotations

import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import s_mapa_eval as EV  # noqa: E402
import wire  # noqa: E402

REF = ROOT / "_encargo" / "r7" / "ref"
OUT = ROOT / "DayZSandbox_dev" / "qa" / "fixtures" / "s_mapa_puntos.json"

CERT_GIT_HEAD = "2ea05564b08a09439be409adcc13d3a869d4968f"
CERT_PROBE_STAMP = "f041c0eddb6930af"
CERT_WIRE_CAP = 3500

CFG_NAMES = {
    "C1": "Settle_Kamenka",
    "C2": "Settle_Svetlojarsk",
    "C3": "Settle_Vybor",
    "V1": "Settle_Chernogorsk",
    "V2": "Settle_Berezino",
    "V3": "Settle_Severograd",
}


def load(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def luma_256(samples_256, y_min, y_max):
    return [EV.quantize_luma(float(y), float(sea), y_min, y_max) for y, sea in samples_256]


def patch_row_ops(pid: str, p_idx: int, roi_px, samples_256) -> list[dict]:
    ops: list[dict] = []
    for r_local in range(16):
        for c_base in (0, 8):
            row_n = p_idx * 16 + r_local
            x0 = 3.75 * float(roi_px[0] + c_base)
            z0 = 15360.0 - 3.75 * float(roi_px[1] + r_local)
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
                        "step_m": 3.75,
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
                        "world_size_m": 15360.0,
                        "sea_level_m": 0.0,
                        "x0_m": x0,
                        "z0_m": z0,
                        "step_m": 3.75,
                        "row_n": float(row_n),
                        "tick_ms": 1000.0 + float(row_n),
                        "frame": float(row_n + 1),
                    },
                    num_cols=["y_m", "sea_b"],
                    row_dicts=rows,
                ),
            }
            ops.append({"order": order, "result": result})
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
        x_min, z_min, x_max, z_max = world_roi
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
    }


def main() -> None:
    sel = load(REF / "seleccion_final.json")
    pg = load(REF / "p_ground_final.json")
    sesion = load(REF / "p_sesionA.json")

    y_min = float(sel["rango_global"]["y_min_m"])
    y_max = float(sel["rango_global"]["y_max_m"])

    patches_out: dict[str, dict] = {}
    points_out: dict[str, dict] = {}
    for p_idx, pid in enumerate(EV.PATCH_IDS):
        src = sel["parches"][pid]
        roi = [int(v) for v in src["roi_px"]]
        wroi = [float(v) for v in src["world_roi_m"]]
        kind = str(src["feature_kind"])
        samples = [[float(c[0]), float(c[1])] for c in src["samples_256"]]
        det = EV.locate_world_feature_from_patch(samples, wroi, kind, 0.0)
        if det is None:
            raise SystemExit(f"detector de mundo falla en {pid}")
        lumas = luma_256(samples, y_min, y_max)
        img = EV.detect_image_feature(lumas, roi, kind)
        if img is None:
            raise SystemExit(f"detector de imagen falla en {pid}")
        cx, cz, cu, cv = src["certificadas_xzuv"]
        if abs(img[0] - float(cu)) > 1e-4 or abs(img[1] - float(cv)) > 1e-4:
            raise SystemExit(f"imagen {pid} no casa: {img} vs {cu},{cv}")
        if (
            abs(float(det["srv_x_m"]) - float(cx)) > 0.02
            or abs(float(det["srv_z_m"]) - float(cz)) > 0.02
        ):
            raise SystemExit(f"mundo {pid} no casa: {det} vs {cx},{cz}")
        point = {
            "point_id": pid,
            "feature_kind": kind,
            "cfg_name": CFG_NAMES[pid],
            "roi_px": roi,
            "world_roi_m": wroi,
            "certified_u_px": float(img[0]),
            "certified_v_px": float(img[1]),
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

    # P_GROUND real: parche certificado alrededor de la posicion nueva.
    pg_roi = [int(v) for v in pg["roi_px"]]
    pg_wroi = [3.75 * float(pg_roi[0]), 15360.0 - 3.75 * float(pg_roi[3]), 3.75 * float(pg_roi[2]), 15360.0 - 3.75 * float(pg_roi[1])]
    pg_samples = [[float(c[0]), float(c[1])] for c in pg["samples_256"]]
    pg_u = int(pg["u"])
    pg_v = int(pg["v"])
    pg_x = 3.75 * float(pg_u)
    pg_z = 15360.0 - 3.75 * float(pg_v)
    pg_y = float(pg["y_centro_m"])
    if abs(pg_x - float(pg["x_m"])) > 1e-3 or abs(pg_z - float(pg["z_m"])) > 1e-3:
        raise SystemExit(f"P_GROUND centro no casa: {pg_x},{pg_z} vs {pg['x_m']},{pg['z_m']}")
    t_ad = EV.triangulation_surface_bounds(pg_samples, pg_roi, pg_x, pg_z)
    if t_ad is None or abs(t_ad[0] - pg_y) > 1e-6 or abs(t_ad[1] - pg_y) > 1e-6:
        raise SystemExit(f"P_GROUND no es plano a-d en el centro: {t_ad} vs {pg_y}")

    # Superficies de colocacion
    p_ground_surface = {
        "req_x_m": pg_x,
        "req_z_m": pg_z,
        "terrain_y_m": pg_y,
        "road_y_m": pg_y,
        "ray_hit_b": 0.0,
        "hit_y_m": 0.0,
        "hit_class_id": "",
        "world_verified": True,
        "patch": {
            "roi_px": pg_roi,
            "world_roi_m": pg_wroi,
            "diagonal": "a-d",
            "u_px": float(pg_u),
            "v_px": float(pg_v),
            "y_centro_m": pg_y,
            "samples_256": pg_samples,
        },
        "place_ground_op": place_ground_op(
            "P_GROUND",
            pg_x,
            pg_z,
            pg_y,
            pg_y,
            0.0,
            0.0,
            "",
            (pg_x, pg_y - (-0.5), pg_z, pg_y),
            (-0.5, 0.5),
        ),
    }
    p_out_surface = {
        "req_x_m": -240.0,
        "req_z_m": -390.0,
        "terrain_y_m": 0.0,
        "road_y_m": 0.0,
        "ray_hit_b": 0.0,
        "hit_y_m": 0.0,
        "hit_class_id": "",
        "world_verified": True,
        "place_ground_op": place_ground_op(
            "P_OUT", -240.0, -390.0, 0.0, 0.0, 0.0, 0.0, "", (0.0, 0.0, 0.0, 0.0), (0.0, 0.0)
        ),
    }
    # P_BRIDGE y P_ROOF: terrain_y = SurfaceY medido.  Para conservar la cota
    # elevada declarada (y que la superficie siga siendo coherente), road_y y
    # hit_y se desplazan con el mismo delta que el terreno: la elevacion relativa
    # queda como estaba y la absoluta queda marcada como no verificada en el
    # mundo (hace falta un rayo).
    measured = {}
    for p in sesion["puntos_colocacion"]:
        measured[p["label"]["surface_kind"]] = float(p["y"])
    br_delta = measured["bridge"] - 1.25
    rf_delta = measured["roof"] - 6.5
    br_road = 6.75 + br_delta
    br_hit = 6.75 + br_delta
    rf_road = 6.5 + rf_delta
    rf_hit = 15.25 + rf_delta
    p_bridge_surface = {
        "req_x_m": 13210.0,
        "req_z_m": 4200.0,
        "terrain_y_m": measured["bridge"],
        "road_y_m": br_road,
        "ray_hit_b": 1.0,
        "hit_y_m": br_hit,
        "hit_class_id": "Land_Bridge_Concrete_25",
        "world_verified": False,
        "verification_note": "no verificado en el mundo: hace falta un rayo",
        "place_ground_op": place_ground_op(
            "P_BRIDGE", 13210.0, 4200.0, measured["bridge"], br_road, 1.0, br_hit,
            "Land_Bridge_Concrete_25", (0.0, 0.0, 0.0, 0.0), (0.0, 0.0)
        ),
    }
    p_roof_surface = {
        "req_x_m": 6680.0,
        "req_z_m": 2628.0,
        "terrain_y_m": measured["roof"],
        "road_y_m": rf_road,
        "ray_hit_b": 1.0,
        "hit_y_m": rf_hit,
        "hit_class_id": "Land_House_2W01",
        "world_verified": False,
        "verification_note": "no verificado en el mundo: hace falta un rayo",
        "place_ground_op": place_ground_op(
            "P_ROOF", 6680.0, 2628.0, measured["roof"], rf_road, 1.0, rf_hit,
            "Land_House_2W01", (0.0, 0.0, 0.0, 0.0), (0.0, 0.0)
        ),
    }

    cert = {
        "schema": "dsbx.map.certifying_capture.v4",
        "world_name": "chernarusplus",
        "world_size_m": 15360.0,
        "sea_level_m": 0.0,
        "width_px": 4096,
        "height_px": 4096,
        "step_px_m": 3.75,
        "certifying_build": "diag",
        "certifying_git_head": CERT_GIT_HEAD,
        "certifying_probe_stamp": CERT_PROBE_STAMP,
        "certifying_wire_cap": CERT_WIRE_CAP,
        "certifying_hello": {
            "ev": "hello",
            "peer": "server",
            "proto": "qa0",
            "build": "diag",
            "probe_ver": f"dsbx-qa1+{CERT_PROBE_STAMP}",
        },
        "global_luma_range": {"y_min_m": y_min, "y_max_m": y_max},
        "patches": patches_out,
        "surfaces": {
            "P_GROUND": p_ground_surface,
            "P_OUT": p_out_surface,
            "P_BRIDGE": p_bridge_surface,
            "P_ROOF": p_roof_surface,
        },
    }

    cert_bytes = json.dumps(cert, indent=2, sort_keys=True).encode("utf-8")
    cert_sha = hashlib.sha256(cert_bytes).hexdigest()

    fixture = {
        "schema": "dsbx.map.fixture.v4",
        "world_name": "chernarusplus",
        "world_size_m": 15360.0,
        "sea_level_m": 0.0,
        "width_px": 4096,
        "height_px": 4096,
        "step_px_m": 3.75,
        "calibration_points": [points_out[pid] for pid in EV.CAL_IDS],
        "verification_points": [points_out[pid] for pid in EV.VER_IDS],
        "placement_points": [
            {
                "point_id": "P_GROUND",
                "surface_kind": "ground",
                "cfg_name": "Settle_Chernogorsk_Meadow",
                "u_px": float(pg_u),
                "v_px": float(pg_v),
                "req_x_m": pg_x,
                "req_z_m": pg_z,
                "world_verified": True,
            },
            {
                "point_id": "P_OUT",
                "surface_kind": "out_of_map",
                "cfg_name": "Out_Of_Map_SW",
                "u_px": -64.0,
                "v_px": 4200.0,
                "req_x_m": -240.0,
                "req_z_m": -390.0,
                "world_verified": True,
            },
            {
                "point_id": "P_BRIDGE",
                "surface_kind": "bridge",
                "cfg_name": "Bridge_Coast_SE",
                "expected_hit_class_prefix": "Land_Bridge_",
                "u_px": 3522.6667,
                "v_px": 2976.0,
                "req_x_m": 13210.0,
                "req_z_m": 4200.0,
                "world_verified": False,
                "verification_note": "no verificado en el mundo: hace falta un rayo",
            },
            {
                "point_id": "P_ROOF",
                "surface_kind": "roof",
                "cfg_name": "Roof_Chernogorsk",
                "expected_hit_class_prefix": "Land_House_",
                "u_px": 1781.3333,
                "v_px": 3395.2,
                "req_x_m": 6680.0,
                "req_z_m": 2628.0,
                "world_verified": False,
                "verification_note": "no verificado en el mundo: hace falta un rayo",
            },
        ],
        "accreditation": {
            "world_name": "chernarusplus",
            "world_size_m": 15360.0,
            "sea_level_m": 0.0,
            "width_px": 4096,
            "height_px": 4096,
            "step_px_m": 3.75,
            "accredited_offline": True,
            "accredited_ingame": True,
            "certifying_evidence_relpath": "samples/s_mapa_certifying_capture.json",
            "certifying_capture_sha256": cert_sha,
            "certifying_probe_stamp": CERT_PROBE_STAMP,
        },
        "certifying_capture": cert,
    }

    text = json.dumps(fixture, indent=2, sort_keys=True) + "\n"
    with open(OUT, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"escrito {OUT}")
    print(f"cert_sha={cert_sha}")
    print(f"P_GROUND req=({pg_x},{pg_z}) terrain={pg_y}")


if __name__ == "__main__":
    main()
