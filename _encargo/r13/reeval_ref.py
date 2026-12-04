"""Reevalua con el oraculo nuevo la evidencia ya capturada de la partida del 28-nov.

Equivale a ``m1_gate spike S-mapa --build diag --evaluate-only`` sobre la parte
``run``, pero llama directamente a ``s_mapa_eval.evaluate`` para no pasar por
``aggregate_spike`` (que exige las partes ``mut-*`` que esta evidencia no tiene).
El veredicto se imprime y se guarda junto a la evidencia.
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


def main() -> int:
    verdict = s_mapa_eval.evaluate(PART, repo_root=ROOT)
    text = json.dumps(verdict, indent=2, sort_keys=True, ensure_ascii=False)
    print(text)
    (PART.parent / "verdict_r13_new_oracle.json").write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
