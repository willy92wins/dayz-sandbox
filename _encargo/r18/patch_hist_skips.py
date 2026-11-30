"""Sustituye `if not _hist_rejected_new_sea_level(...)` por subTest+skipTest."""
from __future__ import annotations

import re
from pathlib import Path

P = Path(r"C:/tmp/dsbx-sp-s-mapa-int/DayZSandbox_dev/qa/tests/test_s_mapa_offline.py")
text = P.read_text(encoding="utf-8")
pattern = re.compile(
    r"(?P<indent>[ \t]+)if not _hist_rejected_new_sea_level\((?P<arg>[^)]+)\):\n"
    r"(?P<body>(?:(?P=indent)    .+\n)+)"
)


def repl(m: re.Match) -> str:
    indent = m.group("indent")
    arg = m.group("arg")
    body = m.group("body")
    inner = []
    for line in body.splitlines(True):
        if line.startswith(indent + "    "):
            inner.append(indent + "        " + line[len(indent) + 4 :])
        else:
            inner.append(line)
    return (
        f"{indent}with self.subTest(\"hist_sea_level\"):\n"
        f"{indent}    if _hist_rejected_new_sea_level({arg}):\n"
        f"{indent}        self.skipTest(\"historico unaccredited_fixture (mar 0,0 vs 1,0)\")\n"
        + "".join(inner)
    )


new, n = pattern.subn(repl, text)
if "HIST_GUARD_COUNT" not in new:
    new = new.replace(
        "def _hist_rejected_new_sea_level(v: dict) -> bool:",
        f"HIST_GUARD_COUNT = {n}\n\ndef _hist_rejected_new_sea_level(v: dict) -> bool:",
        1,
    )
P.write_text(new, encoding="utf-8", newline="\n")
print("reemplazos", n)
