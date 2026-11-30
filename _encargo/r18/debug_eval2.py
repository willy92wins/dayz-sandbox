import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import s_mapa_eval
from tests import test_s_mapa_offline as T

T.SMapaOracleOfflineTests.setUpClass()
inst = T.SMapaOracleOfflineTests("test_r17_02_invalid_global_luma_range_runner")
inst.real_git_head = T.SMapaOracleOfflineTests.real_git_head
inst.real_probe_stamp = T.SMapaOracleOfflineTests.real_probe_stamp
with tempfile.TemporaryDirectory() as tmp:
    p2 = Path(tmp) / "ok"
    T._build_synthetic_part(
        p2,
        git_head=inst.real_git_head,
        probe_stamp=inst.real_probe_stamp,
    )
    fx = json.loads((p2 / "samples" / "s_mapa_puntos.json").read_text(encoding="utf-8"))
    cert = json.loads((p2 / "samples" / "s_mapa_certifying_capture.json").read_text(encoding="utf-8"))
    prov = json.loads((p2 / "samples" / "map_provenance.json").read_text(encoding="utf-8"))
    frozen = s_mapa_eval._load_frozen_fixture()
    mm = s_mapa_eval._frozen_mismatches(fx, frozen)
    print("mismatches", mm[:40], "n", len(mm))
    rec, err = s_mapa_eval._verify_certifying_capture(
        fx, cert, prov, p2 / "samples" / "s_mapa_puntos.json", p2 / "samples" / "s_mapa_certifying_capture.json", "offline", ROOT
    )
    print("err", err)
    print("derived", s_mapa_eval._derived_capture_accredited(cert, fx.get("accreditation") or {}, prov))
    print("git", cert.get("certifying_git_head"), "stamp", cert.get("certifying_probe_stamp"))
    print("hello", cert.get("certifying_hello"))
    print("acc stamp", (fx.get("accreditation") or {}).get("certifying_probe_stamp"))
