import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))
import s_mapa_eval as EV

SESS = Path(r"_encargo/recertvu/diag_sessions")
CAND = {"V1": "R2A31", "V2": "R2A17"}

for label, cand in CAND.items():
    print("====", label, cand)
    mats = {}
    for ses in ["r2a", "r3a", "r3b"]:
        p = SESS / ses / "diag_r1.jsonl"
        lines = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
        patches = [x for x in lines if x.get("kind") == "patch" and x.get("candidate") == cand]
        places = [x for x in lines if x.get("kind") == "place" and x.get("candidate") == cand]
        print(ses, "patches", len(patches), "places", len(places))
        for pt in patches:
            rows = pt["rows"]
            print("  kind", pt.get("feature_kind"), "roi", pt.get("roi_px"), "world", pt.get("world_roi_m"), "read", pt.get("read_status"))
            # locate via oracle
            det = EV.locate_world_feature_from_patch(rows, pt["world_roi_m"], pt["feature_kind"], 1.0)
            print("  det", {k: det[k] for k in ("k_star", "srv_x_m", "srv_y_m", "srv_z_m", "prominence_m")} if det else None)
            key = json.dumps(rows, sort_keys=True)
            mats.setdefault(key, []).append(ses)
            print("  locate.line", pt.get("locate"))
        for pl in places:
            print("   place", pl.get("point_id"), pl.get("offset_cells"), round(pl.get("terrain_y_m"),4), pl.get("elevated"), pl.get("result"))
    print("distinct matrices:", len(mats), [v for v in mats.values()])
