"""Dump e2e S-mapa offline verdict reasons."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import f03_common  # noqa: E402
import m1_gate  # noqa: E402
import s_mapa_run  # noqa: F401, E402
from tests import test_s_mapa_offline as T  # noqa: E402

_RECORD = T._RECORD
e2e_witness = T.e2e_witness


def main() -> int:
    _RECORD.bridge.clear()
    _RECORD.contexts.clear()
    tmp = tempfile.mkdtemp(prefix="e2e_r15_")
    ev_dir = Path(tmp) / "ev_offline"
    writer_cls = T._recording_writer_factory()
    ctx_cls = T._recording_part_context_class()
    with mock.patch.object(f03_common, "_JsonlWriter", writer_cls), mock.patch.object(
        f03_common, "PartContext", ctx_cls
    ), mock.patch.object(s_mapa_run, "PartContext", ctx_cls, create=True):
        with e2e_witness.Witness() as witness:
            rc = m1_gate.main(
                [
                    "spike",
                    "S-mapa",
                    "--both",
                    "--build",
                    "offline",
                    "--evidence",
                    str(ev_dir),
                ]
            )
    print("rc", rc)
    print("ev_dir", ev_dir)
    vp = ev_dir / "verdict.json"
    if vp.is_file():
        v = json.loads(vp.read_text(encoding="utf-8"))
        print("verdict", json.dumps({k: v.get(k) for k in ("exit_code", "verdict", "reasons", "error")}, ensure_ascii=True))
        for c in v.get("checks") or []:
            if c.get("status") != "pass":
                print("check", c)
    else:
        print("no verdict.json")
        for p in sorted(ev_dir.rglob("*"))[:40]:
            print(p)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
