from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))
from tests.test_s_mapa_offline import (  # noqa: E402
    REPO_ROOT,
    SMapaOracleOfflineTests,
    _build_synthetic_part,
    _hist_part_sea0,
    _load_s_mapa_eval_at_commit,
)
import f03_common

t = SMapaOracleOfflineTests("test_r8_01_sol_getid_cero_sin_ref")
t.setUpClass()
old_eval = _load_s_mapa_eval_at_commit("efe577a", "s_mapa_eval_old_r8_debug6")
with tempfile.TemporaryDirectory() as tmp:
    pdir = Path(tmp) / "r8_01_sol"
    _build_synthetic_part(pdir, git_head=t.real_git_head, probe_stamp=t.real_probe_stamp)
    wrapped = _hist_part_sea0(pdir)
    fx = json.loads((wrapped / "samples" / "s_mapa_puntos.json").read_text(encoding="utf-8"))
    cert = json.loads((wrapped / "samples" / "s_mapa_certifying_capture.json").read_text(encoding="utf-8"))
    prov = json.loads((wrapped / "samples" / "map_provenance.json").read_text(encoding="utf-8"))
    acc = fx.get("accreditation") or {}
    print("offline flags", acc.get("accredited_offline"), acc.get("accredited_ingame"))
    for key, exp in (
        ("world_name", "chernarusplus"),
        ("world_size_m", 15360.0),
        ("sea_level_m", 0.0),
        ("width_px", 4096),
        ("height_px", 4096),
        ("step_px_m", 3.75),
    ):
        vals = (fx.get(key), acc.get(key), cert.get(key), prov.get(key), exp)
        print(key, vals, all(v == exp for v in vals[:4]))
    head = cert.get("certifying_git_head")
    stamp = cert.get("certifying_probe_stamp")
    hist = f03_common.compute_probe_stamp_at_commit(head, repo_root=REPO_ROOT)
    print("stamp match", hist == stamp, hist, stamp)
    rec, err = old_eval._verify_certifying_capture(
        fx, cert, prov,
        wrapped / "samples" / "s_mapa_puntos.json",
        wrapped / "samples" / "s_mapa_certifying_capture.json",
        "offline",
        REPO_ROOT,
    )
    print("err", err)
