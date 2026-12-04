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
import gate_core

t = SMapaOracleOfflineTests("test_r8_01_sol_getid_cero_sin_ref")
t.setUpClass()
old_eval = _load_s_mapa_eval_at_commit("efe577a", "s_mapa_eval_old_r8_debug3")
with tempfile.TemporaryDirectory() as tmp:
    pdir = Path(tmp) / "r8_01_sol"
    _build_synthetic_part(pdir, git_head=t.real_git_head, probe_stamp=t.real_probe_stamp)
    wrapped = _hist_part_sea0(pdir)
    fx = json.loads((wrapped / "samples" / "s_mapa_puntos.json").read_text(encoding="utf-8"))
    cert = json.loads((wrapped / "samples" / "s_mapa_certifying_capture.json").read_text(encoding="utf-8"))
    prov = json.loads((wrapped / "samples" / "map_provenance.json").read_text(encoding="utf-8"))
    man = json.loads((wrapped / "manifest.json").read_text(encoding="utf-8"))
    rec, err = old_eval._reconstruct_certified(
        fx,
        cert,
        prov,
        wrapped / "samples" / "s_mapa_puntos.json",
        wrapped / "samples" / "s_mapa_certifying_capture.json",
        man.get("build"),
        REPO_ROOT,
    )
    print("err", err)
    print("sea fx", fx.get("sea_level_m"), "acc", (fx.get("accreditation") or {}).get("sea_level_m"), "cert", cert.get("sea_level_m"), "prov", prov.get("sea_level_m"))
    print("acc sha", (fx.get("accreditation") or {}).get("certifying_capture_sha256")[:16])
    print("file sha", f03_common.sha256_file_hex(wrapped / "samples" / "s_mapa_certifying_capture.json")[:16])
