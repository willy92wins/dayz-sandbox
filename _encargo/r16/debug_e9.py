from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import f03_common
import gate_core
import s_mapa_eval
import wire
from tests.test_s_mapa_offline import _build_synthetic_part

head = gate_core.git_harness(repo_root=ROOT)["git_head"]
stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=ROOT)
fx = s_mapa_eval._load_frozen_fixture()
with tempfile.TemporaryDirectory() as tmp:
    pdir = Path(tmp) / "e9"
    _build_synthetic_part(pdir, git_head=head, probe_stamp=stamp, custom_fixture=fx)
    bridge = pdir / "samples" / "bridge.jsonl"
    n = 0
    verbs = {}
    for line in bridge.read_text(encoding="utf-8").splitlines()[:30]:
        row = json.loads(line)
        n += 1
        print("keys", sorted(row.keys()), "ev", row.get("ev"), "verb", row.get("verb"), "result_keys", list((row.get("result") or {}).keys())[:8])
        packed = None
        if isinstance(row.get("result"), dict):
            packed = row["result"].get("read")
        if packed is None:
            packed = row.get("read")
        if packed:
            u = wire.unpack_payload(packed)
            print("  rows", len(u.get("rows") or []), "first", (u.get("rows") or [None])[0])
            break
    print("nlines", sum(1 for _ in bridge.open(encoding="utf-8")))
