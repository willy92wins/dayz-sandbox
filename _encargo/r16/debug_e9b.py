from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import f03_common
import fake_ext_map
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
    v0 = s_mapa_eval.evaluate(pdir, repo_root=ROOT)
    print("before", v0.get("exit_code"), v0.get("reasons"))
    ext = fake_ext_map.MapFakeExt(legacy_sea=True)
    ext._tide_m = lambda: 0.5
    bridge = pdir / "samples" / "bridge.jsonl"
    orig_lines = bridge.read_text(encoding="utf-8").splitlines()
    lines_out = []
    nmut = 0
    for line in orig_lines:
        row = json.loads(line)
        res = row.get("result") or {}
        packed = res.get("read") if isinstance(res, dict) else None
        if packed and row.get("ev") == "result":
            u = wire.unpack_payload(packed)
            if u and u.get("rows") and "y_m" in (u["rows"][0] or {}):
                changed = False
                for cell in u["rows"]:
                    y = float(cell["y_m"])
                    ns = ext._sea_b(y)
                    if ns != float(cell.get("sea_b") or 0):
                        changed = True
                    cell["sea_b"] = ns
                if changed:
                    nmut += 1
                    row["result"]["read"] = wire.pack_payload(
                        scalars_str=u.get("str") or {},
                        scalars_num=u.get("num") or {},
                        num_cols=u.get("ncol") or ["y_m", "sea_b"],
                        str_cols=u.get("scol") or [],
                        row_dicts=u["rows"],
                    )
        lines_out.append(json.dumps(row, separators=(",", ":")))
    bridge.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
    print("nmut", nmut)
    v = s_mapa_eval.evaluate(pdir, repo_root=ROOT)
    print("after", v.get("exit_code"), v.get("reasons"))
