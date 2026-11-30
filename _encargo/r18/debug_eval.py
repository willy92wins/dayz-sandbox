import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import gate_core
import s_mapa_eval
from tests import test_s_mapa_offline as T

T.SMapaOracleOfflineTests.setUpClass()
inst = T.SMapaOracleOfflineTests("test_r17_01_invalid_global_luma_range_eval")
inst.real_git_head = T.SMapaOracleOfflineTests.real_git_head
inst.real_probe_stamp = T.SMapaOracleOfflineTests.real_probe_stamp
with tempfile.TemporaryDirectory() as tmp:
    pdir = Path(tmp) / "n16"
    T._build_synthetic_part(
        pdir,
        git_head=inst.real_git_head,
        probe_stamp=inst.real_probe_stamp,
        tamper_bg_without_tile_url=True,
    )
    v = s_mapa_eval.evaluate(pdir, repo_root=ROOT)
    print("n16", v.get("exit_code"), v.get("reasons"))
    p2 = Path(tmp) / "ok"
    T._build_synthetic_part(
        p2,
        git_head=inst.real_git_head,
        probe_stamp=inst.real_probe_stamp,
    )
    v2 = s_mapa_eval.evaluate(p2, repo_root=ROOT)
    print("ok", v2.get("exit_code"), v2.get("reasons"))
    fx = json.loads((p2 / "samples" / "s_mapa_puntos.json").read_text(encoding="utf-8"))
    print("kind", fx["certifying_capture"].get("capture_kind"), "ingame", fx["accreditation"].get("accredited_ingame"), "git", fx["certifying_capture"].get("certifying_git_head"))
    print("prov kind", json.loads((p2 / "samples" / "map_provenance.json").read_text(encoding="utf-8")).get("capture_kind"))
