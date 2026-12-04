"""Corre suites r22; escribe logs UTF-8 sin BOM."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA_PARENT = ROOT / "DayZSandbox_dev"
HERE = Path(__file__).resolve().parent
PY = sys.executable


def run(name: str, cmd: list[str], cwd: Path) -> int:
    outp = HERE / name
    r = subprocess.run(cmd, cwd=str(cwd), capture_output=True)
    text = (r.stdout or b"").decode("utf-8", errors="replace") + (r.stderr or b"").decode(
        "utf-8", errors="replace"
    )
    outp.write_text(text, encoding="utf-8", newline="\n")
    print(name, "rc", r.returncode, "bytes", outp.stat().st_size)
    return r.returncode


def main() -> int:
    rc1 = run(
        "smapa_r22_offline.txt",
        [PY, "-B", "-m", "unittest", "qa.tests.test_s_mapa_offline", "-v"],
        QA_PARENT,
    )
    rc2 = run(
        "smapa_r22_impl.txt",
        [PY, "-B", "-m", "unittest", "qa.tests.test_s_mapa_impl_r3", "-v"],
        QA_PARENT,
    )
    rc3 = run(
        "smapa_r22_mutar.txt",
        [PY, "-B", str(ROOT / "_encargo" / "r18" / "mutar_r18.py")],
        ROOT,
    )
    print("RCS", rc1, rc2, rc3)
    return 0 if rc1 == 0 and rc2 == 0 and rc3 == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
