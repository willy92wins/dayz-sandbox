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

t = SMapaOracleOfflineTests("test_r8_01_sol_getid_cero_sin_ref")
t.setUpClass()
old_eval = _load_s_mapa_eval_at_commit("efe577a", "s_mapa_eval_old_r8_debug2")
with tempfile.TemporaryDirectory() as tmp:
    pdir = Path(tmp) / "r8_01_sol"
    _build_synthetic_part(pdir, git_head=t.real_git_head, probe_stamp=t.real_probe_stamp)
    wrapped = _hist_part_sea0(pdir)
    fx = json.loads((wrapped / "samples" / "s_mapa_puntos.json").read_text(encoding="utf-8"))
    frozen = old_eval._load_frozen_fixture()
    mm = old_eval._frozen_mismatches(fx, frozen)
    print("n_mismatch", len(mm))
    for row in mm[:25]:
        print(row)
