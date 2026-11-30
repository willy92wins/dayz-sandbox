from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = "_encargo/r14/verif/verif_recert.py"
live = ROOT / PATH
h_live = hashlib.sha256(live.read_bytes()).hexdigest()
blob = subprocess.check_output(
    ["git", "show", "4297059:" + PATH],
    cwd=str(ROOT),
)
h_blob = hashlib.sha256(blob).hexdigest()
print("live", h_live)
print("blob4297059", h_blob)
print("equal", h_live == h_blob)
sys.exit(0 if h_live == h_blob else 1)
