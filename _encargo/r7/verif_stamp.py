import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))
import f03_common  # noqa: E402

for rev in ("2ea05564b08a09439be409adcc13d3a869d4968f", "dadc1ec"):
    try:
        stamp = f03_common.compute_probe_stamp_at_commit(rev, repo_root=ROOT)
        cap = f03_common.read_wire_cap_at_commit(rev, repo_root=ROOT)
        print(rev, stamp, cap)
    except Exception as exc:
        print(rev, "ERR", exc)
