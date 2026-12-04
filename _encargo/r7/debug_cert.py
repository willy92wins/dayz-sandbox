import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import gate_core  # noqa: E402
import f03_common  # noqa: E402
import tests.test_s_mapa_offline as T  # noqa: E402

head = gate_core.git_harness(repo_root=ROOT)["git_head"]
stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=ROOT)
mod = T._load_s_mapa_eval_at_commit("2ea0556", "old_dbg")

with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp) / "p"
    T._build_synthetic_part(p, git_head=head, probe_stamp=stamp)
    fx = gate_core.read_json(p / "samples" / "s_mapa_puntos.json")
    cert = gate_core.read_json(p / "samples" / "s_mapa_certifying_capture.json")
    prov = gate_core.read_json(p / "samples" / "map_provenance.json")
    frozen = mod._load_frozen_fixture()
    print("frozen mismatch fixture:", mod._frozen_mismatches(fx, frozen))
    print("frozen mismatch cert:", mod._frozen_mismatches({"certifying_capture": cert}, {"certifying_capture": fx["certifying_capture"]}))
    print("fixture_sha prov", prov.get("fixture_sha256") == f03_common.sha256_file_hex(p / "samples" / "s_mapa_puntos.json"))
    print("cert_sha prov", prov.get("certifying_capture_sha256") == f03_common.sha256_file_hex(p / "samples" / "s_mapa_certifying_capture.json"))
    print("accred sha", fx["accreditation"]["certifying_capture_sha256"] == f03_common.sha256_file_hex(p / "samples" / "s_mapa_certifying_capture.json"))
    canonical = json.dumps(cert, indent=2, sort_keys=True).encode()
    import hashlib
    print("canonical", hashlib.sha256(canonical).hexdigest() == f03_common.sha256_file_hex(p / "samples" / "s_mapa_certifying_capture.json"))
    print("hist stamp", f03_common.compute_probe_stamp_at_commit(cert["certifying_git_head"], repo_root=ROOT) == cert["certifying_probe_stamp"])
    print("hist wire", f03_common.read_wire_cap_at_commit(cert["certifying_git_head"], repo_root=ROOT) == cert["certifying_wire_cap"])
    print("cert build", cert["certifying_build"], "hello build", cert["certifying_hello"]["build"], "hello probe", cert["certifying_hello"]["probe_ver"])
    print("accred", fx["accreditation"])
