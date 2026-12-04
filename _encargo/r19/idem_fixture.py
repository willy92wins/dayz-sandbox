from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = sys.executable
FX = ROOT / "DayZSandbox_dev" / "qa" / "fixtures" / "s_mapa_puntos.json"
REC = ROOT / "_encargo" / "r18" / "recert_C2V3_r18.json"
GEN = ROOT / "_encargo" / "r18" / "gen_fixture_r18.py"
RCS = ROOT / "_encargo" / "r18" / "recert_C2V3_r18.py"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def run(script: Path) -> None:
    r = subprocess.run([PY, str(script)], cwd=str(ROOT), capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.returncode != 0:
        raise SystemExit(r.returncode)


print("sha_fx_before", sha(FX))
print("sha_rec_before", sha(REC))
run(GEN)
a = sha(FX)
print("sha_fx_pass1", a)
run(GEN)
b = sha(FX)
print("sha_fx_pass2", b)
print("fx_idempotent", a == b)
run(RCS)
c = sha(REC)
print("sha_rec_pass1", c)
run(RCS)
d = sha(REC)
print("sha_rec_pass2", d)
print("rec_idempotent", c == d)
sys.exit(0 if a == b == "26d04526066bdfa58ce9e207dbd41a136d529c6d84e0a179d51ae3c68a245c84" and c == d else 1)
