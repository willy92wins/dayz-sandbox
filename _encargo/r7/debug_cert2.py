import json
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import gate_core  # noqa: E402
import f03_common  # noqa: E402
import tests.test_s_mapa_offline as T  # noqa: E402

head = gate_core.git_harness(repo_root=ROOT)["git_head"]
stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=ROOT)

src = T._git_run(ROOT, "show", "2ea0556:DayZSandbox_dev/qa/s_mapa_eval.py").stdout
lines = src.splitlines()
out = []
for i, line in enumerate(lines, 1):
    if 'return (None, "unaccredited_fixture")' in line:
        line = line.replace('return (None, "unaccredited_fixture")', f'return (None, "unaccredited_fixture:{i}")')
    out.append(line)
src2 = "\n".join(out)
real_path = QA / "s_mapa_eval.py"
mod = types.ModuleType("old_trace")
mod.__file__ = str(real_path)
sys.modules["old_trace"] = mod
exec(compile(src2, str(real_path), "exec"), mod.__dict__)

with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp) / "p"
    T._build_synthetic_part(p, git_head=head, probe_stamp=stamp)
    fx = gate_core.read_json(p / "samples" / "s_mapa_puntos.json")
    cert = gate_core.read_json(p / "samples" / "s_mapa_certifying_capture.json")
    prov = gate_core.read_json(p / "samples" / "map_provenance.json")
    res, err = mod._verify_certifying_capture(
        fx, cert, prov,
        p / "samples" / "s_mapa_puntos.json",
        p / "samples" / "s_mapa_certifying_capture.json",
        "offline", ROOT,
    )
    print("err", err)
