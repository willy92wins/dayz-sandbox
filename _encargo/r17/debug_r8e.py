from __future__ import annotations

import hashlib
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
old_eval = _load_s_mapa_eval_at_commit("efe577a", "s_mapa_eval_old_r8_debug5")
with tempfile.TemporaryDirectory() as tmp:
    pdir = Path(tmp) / "r8_01_sol"
    _build_synthetic_part(pdir, git_head=t.real_git_head, probe_stamp=t.real_probe_stamp)
    wrapped = _hist_part_sea0(pdir)
    fx = json.loads((wrapped / "samples" / "s_mapa_puntos.json").read_text(encoding="utf-8"))
    cert = json.loads((wrapped / "samples" / "s_mapa_certifying_capture.json").read_text(encoding="utf-8"))
    prov = json.loads((wrapped / "samples" / "map_provenance.json").read_text(encoding="utf-8"))
    frozen = old_eval._load_frozen_fixture()
    print("frozen acc ingame", (frozen.get("accreditation") or {}).get("accredited_ingame"), "build", (frozen.get("certifying_capture") or {}).get("certifying_build"))
    print("fx acc ingame", (fx.get("accreditation") or {}).get("accredited_ingame"), "build", (fx.get("certifying_capture") or {}).get("certifying_build"))
    print("mm fx frozen", len(old_eval._frozen_mismatches(fx, frozen)))
    print("mm cert", len(old_eval._frozen_mismatches({"certifying_capture": cert}, {"certifying_capture": fx.get("certifying_capture")})))
    fix_sha = f03_common.sha256_file_hex(wrapped / "samples" / "s_mapa_puntos.json")
    cert_sha = f03_common.sha256_file_hex(wrapped / "samples" / "s_mapa_certifying_capture.json")
    print("prov fix", prov.get("fixture_sha256") == fix_sha, "prov cert", prov.get("certifying_capture_sha256") == cert_sha)
    print("acc cert", (fx.get("accreditation") or {}).get("certifying_capture_sha256") == cert_sha)
    canonical_bytes = json.dumps(cert, indent=2, sort_keys=True).encode("utf-8")
    canonical_sha = hashlib.sha256(canonical_bytes).hexdigest()
    canonical_nl_sha = hashlib.sha256(canonical_bytes + b"\n").hexdigest()
    print("canonical", cert_sha in (canonical_sha, canonical_nl_sha), "cert_sha", cert_sha[:12], "can", canonical_sha[:12], "nl", canonical_nl_sha[:12])
    print("stamp", fx.get("accreditation", {}).get("certifying_probe_stamp"), cert.get("certifying_probe_stamp"))
    print("hello", (cert.get("certifying_hello") or {}).get("probe_ver"), (cert.get("certifying_hello") or {}).get("build"), cert.get("certifying_build"))
    print("sea", fx.get("sea_level_m"), (fx.get("accreditation") or {}).get("sea_level_m"), cert.get("sea_level_m"), prov.get("sea_level_m"))
