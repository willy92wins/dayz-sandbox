import subprocess
from pathlib import Path

root = Path(r"C:/tmp/dsbx-sp-s-mapa-impl24")
out = Path(r"C:/tmp/dsbx-sp-s-mapa-impl24/_encargo/impl2/DSBX_QA_X_Map.c.base279597c")
rel = "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c"
proc = subprocess.run(
    ["git", "-c", "core.autocrlf=false", "show", f"279597c:{rel}"],
    cwd=str(root),
    capture_output=True,
    check=True,
)
out.write_bytes(proc.stdout)
print("wrote", out, "bytes", len(proc.stdout))
