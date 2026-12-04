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
print("head", head, "stamp", stamp)

with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp) / "p"
    T._build_synthetic_part(p, git_head=head, probe_stamp=stamp)
    import s_mapa_eval as EV
    v = EV.evaluate(p, repo_root=ROOT)
    print("new", v["exit_code"], v["reasons"])
    for rev in ("e64c0d1", "723d08c", "d92f798", "2ea0556"):
        mod = T._load_s_mapa_eval_at_commit(rev, "old_" + rev.replace("-", "_"))
        vo = mod.evaluate(p, repo_root=ROOT)
        print(rev, vo["exit_code"], vo["reasons"])
