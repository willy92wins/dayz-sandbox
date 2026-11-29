"""Actualiza recert_C2V3_r15.json: productor, verificador, procedencia r15."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECERT = ROOT / "_encargo" / "r14" / "recert_C2V3_r15.json"
PROC = ROOT / "_encargo" / "r15" / "procedencia_r15.json"
SCRIPT = ROOT / "_encargo" / "r14" / "recert_C2V3_r15.py"
VERIF_PY = ROOT / "_encargo" / "r14" / "verif" / "verif_recert.py"
VERIF_OUT = ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json"


def sha(p: Path) -> str:
    h = hashlib.sha256()
    h.update(p.read_bytes())
    return h.hexdigest()


def main() -> int:
    data = json.loads(RECERT.read_text(encoding="utf-8"))
    data["script_sha256"] = sha(SCRIPT)
    data["producido_por"] = {
        "script": "_encargo/r14/recert_C2V3_r15.py",
        "productor": "Grok r14/r15 + RP",
        "script_sha256": sha(SCRIPT),
    }
    data["verificado_por"] = {
        "script": "_encargo/r14/verif/verif_recert.py",
        "salida": "_encargo/r14/verif/recert_verif_r15_salida.json",
        "script_sha256": sha(VERIF_PY),
        "salida_sha256": sha(VERIF_OUT),
        "escritor": "otro modelo (verificador independiente)",
    }
    proc = json.loads(PROC.read_text(encoding="utf-8"))
    data["procedencia"] = {
        "path": "_encargo/r15/procedencia_r15.json",
        "sha256": sha(PROC),
        "n_sesiones": len(proc["sesiones"]),
    }
    RECERT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print("n_sesiones", data["procedencia"]["n_sesiones"])
    print("script", data["script_sha256"])
    print("verif_out", data["verificado_por"]["salida_sha256"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
