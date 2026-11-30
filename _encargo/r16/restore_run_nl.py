"""Restaura LF en s_mapa_run.py si el fichero tiene CRLF."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
p = ROOT / "DayZSandbox_dev" / "qa" / "s_mapa_run.py"
b = p.read_bytes()
if b"\r\n" in b:
    p.write_bytes(b.replace(b"\r\n", b"\n"))
    print("convertido CRLF->LF")
else:
    print("ya era LF")
print("len", len(p.read_bytes()))
