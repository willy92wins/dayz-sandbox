"""DIAGNOSTICO-BANDA-GRIS: reevalúa la evidencia del 28-nov con la opcion B.

No es cierre.  sea_b=1 si y<=0,5; sea_b=0 si y>1,0; en (0,5; 1,0] acepta
sea_b == (y <= marea de ESA lectura).  Etiqueta DIAGNOSTICO-BANDA-GRIS.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QA = ROOT / "DayZSandbox_dev" / "qa"
sys.path.insert(0, str(QA))

import f03_common  # noqa: E402
import s_mapa_eval  # noqa: E402
import wire  # noqa: E402

PART = ROOT / "_encargo" / "r13" / "ref" / "evidence_smapa_20261128" / "run"
OUT = ROOT / "_encargo" / "r14" / "verdict_banda_gris_20261128.json"
LABEL = "DIAGNOSTICO-BANDA-GRIS"


def _tides_per_cell(part: Path) -> list[float]:
    prov = json.loads((part / "samples" / "map_provenance.json").read_text(encoding="utf-8"))
    order = list(prov["grid_op_ids"]) + list(prov["patch_op_ids"])
    tides_by_oid: dict[str, float] = {}
    for row in f03_common.read_jsonl(part / "samples" / "bridge.jsonl"):
        if row.get("ev") != "result" or not isinstance(row.get("result"), dict):
            continue
        res = row["result"]
        if res.get("status") != "done":
            continue
        try:
            u = wire.unpack_payload(res["read"])
        except ValueError:
            continue
        oid = res.get("op_id")
        if oid and "sea_level_m" in u["num"]:
            tides_by_oid[str(oid)] = float(u["num"]["sea_level_m"])
    seq: list[float] = []
    for oid in order:
        tide = tides_by_oid[str(oid)]
        seq.extend([tide] * 8)
    return seq


def main() -> int:
    seq = _tides_per_cell(PART)
    i = [0]
    orig = s_mapa_eval._sea_class_exact

    def gray(y_m: float, sea_b: float, level: float) -> bool:
        if i[0] >= len(seq):
            return orig(y_m, sea_b, level)
        tide = seq[i[0]]
        i[0] += 1
        if y_m <= 0.5:
            return sea_b == 1.0
        if y_m > 1.0:
            return sea_b == 0.0
        return sea_b == (1.0 if y_m <= tide else 0.0)

    s_mapa_eval._sea_class_exact = gray  # type: ignore[assignment]
    try:
        verdict = s_mapa_eval.evaluate(PART, repo_root=ROOT)
    finally:
        s_mapa_eval._sea_class_exact = orig  # type: ignore[assignment]
    verdict["etiqueta"] = LABEL
    verdict["nota"] = (
        "Atajo de diagnostico (opcion B). No cuenta como PASA ni cierra S-mapa. "
        f"Celdas clasificadas con banda gris: {i[0]} de {len(seq)}."
    )
    text = json.dumps(verdict, indent=2, sort_keys=True, ensure_ascii=False)
    print(LABEL)
    print(text)
    OUT.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
