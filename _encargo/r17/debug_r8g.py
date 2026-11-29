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
old_eval = _load_s_mapa_eval_at_commit("efe577a", "s_mapa_eval_old_r8_debug7")
orig = old_eval._verify_certifying_capture
src = orig.__code__.co_consts
# brute: wrap json.dumps path by evaluating with traceback via sys.settrace
hits = []

def tracer(frame, event, arg):
    if event == "return" and frame.f_code.co_name == "_verify_certifying_capture":
        if arg is not None and isinstance(arg, tuple) and len(arg) == 2 and arg[0] is None:
            hits.append(frame.f_lineno)
    return tracer

sys.settrace(tracer)
with tempfile.TemporaryDirectory() as tmp:
    pdir = Path(tmp) / "r8_01_sol"
    _build_synthetic_part(pdir, git_head=t.real_git_head, probe_stamp=t.real_probe_stamp)
    wrapped = _hist_part_sea0(pdir)
    fx = json.loads((wrapped / "samples" / "s_mapa_puntos.json").read_text(encoding="utf-8"))
    cert = json.loads((wrapped / "samples" / "s_mapa_certifying_capture.json").read_text(encoding="utf-8"))
    prov = json.loads((wrapped / "samples" / "map_provenance.json").read_text(encoding="utf-8"))
    rec, err = old_eval._verify_certifying_capture(
        fx, cert, prov,
        wrapped / "samples" / "s_mapa_puntos.json",
        wrapped / "samples" / "s_mapa_certifying_capture.json",
        "offline",
        REPO_ROOT,
    )
    print("err", err, "line", hits)
sys.settrace(None)
