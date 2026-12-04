"""Reevalua con el oraculo r14 la evidencia del 28-nov.

Llama a s_mapa_eval.evaluate sobre la parte run.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import s_mapa_eval  # noqa: E402

PART = ROOT / "_encargo" / "r13" / "ref" / "evidence_smapa_20261128" / "run"
OUT = ROOT / "_encargo" / "r14" / "verdict_r14_evidence_20261128.json"


def main() -> int:
    verdict = s_mapa_eval.evaluate(PART, repo_root=ROOT)
    text = json.dumps(verdict, indent=2, sort_keys=True, ensure_ascii=False)
    print(text)
    OUT.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
