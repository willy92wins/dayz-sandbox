import json
import pathlib
import shutil
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, r"C:\tmp\dsbx-sp-s3-impl24\DayZSandbox_dev\qa")
import m1_gate  # noqa: E402

ev = pathlib.Path(r"C:\tmp\dsbx-m1-noche\s3_partida\diag_fix17_evidence")
shutil.rmtree(ev, ignore_errors=True)
rc = m1_gate.main(["spike", "S3", "--both", "--build", "offline", "--evidence", str(ev)])
print("RC", rc)
for p in ev.rglob("verdict.json"):
    v = json.loads(p.read_text(encoding="utf-8"))
    print(
        p,
        v.get("error"),
        [(c["id"], c["status"], c["detail"]) for c in v.get("checks", []) if c["status"] != "pass"],
        v.get("reasons"),
    )
sys.exit(rc)
