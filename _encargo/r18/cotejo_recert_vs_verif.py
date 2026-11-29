"""Cotejo estricto recert r18 (productor) vs numeros PROPIOS de verif_recert.

No relaja PASA==OK, None==None ni claves ausentes. Clave que falte en un
lado = fallo. Exige all() de los booleanos COMPARABLES de contraste.

El bloque contraste de verif_recert compara contra _encargo/r14/recert_C2V3.json
y _encargo/r14/recogida_C2V3.json (productor r14, 16/256), no contra recert r18.
Esos campos se listan en CONTRASTE_EXCLUIDOS; nada se excluye en silencio.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERIF_OUT = ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json"
RECERT = ROOT / "_encargo" / "r18" / "recert_C2V3_r18.json"
OUT = ROOT / "_encargo" / "r18" / "cotejo_recert_vs_verif_salida.json"

# Campos de contraste.rasgos.{C2,V3}.* que NO son comparables recert-r18 vs verif.
CONTRASTE_EXCLUIDOS = {
    "n_muestras_parche": (
        "contraste los compara con recert r14 (C2/V3 n_muestras_parche=16, "
        "solo linea central). verif propio y recert r18 tienen 256. "
        "r14 recert_C2V3.json no incluye run_20261129T012637Z."
    ),
    "n_faltan": (
        "contraste vs recert r14 n_faltan=240. verif propio y recert r18: 0. "
        "Misma causa: productor r14 sin la sesion del 29-nov (512 done)."
    ),
    "veredicto": (
        "contraste vs recert r14 veredicto=INCONCLUSO (parche 16/256). "
        "verif propio y recert r18 emiten PASA. No es vocabulario: es el "
        "productor r14 distinto. El cotejo de rasgos r18 vs verif si exige PASA==PASA."
    ),
    "recogida_exacta_y_en_orden": (
        "contraste usa _encargo/r14/recogida_C2V3.json (n_faltan=240, lista "
        "de xz de la linea). verif cuenta faltantes sobre TODAS las sesiones "
        "en disco (16 runs, 0 faltan). La recogida r14 no es la de r18."
    ),
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def all_bools(obj, path=""):
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            found.extend(all_bools(v, f"{path}.{k}" if path else k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found.extend(all_bools(v, f"{path}[{i}]"))
    elif isinstance(obj, bool):
        found.append((path, obj))
    return found


def exact_eq(a, b, path, errs):
    if type(a) is not type(b) and not (
        isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool) and not isinstance(b, bool)
    ):
        if a is None or b is None:
            errs.append({"path": path, "err": "null_mismatch", "a": a, "b": b})
            return
        errs.append({"path": path, "err": "type", "ta": type(a).__name__, "tb": type(b).__name__})
        return
    if isinstance(a, dict):
        keys = set(a) | set(b)
        for k in sorted(keys):
            p = f"{path}.{k}" if path else k
            if k not in a or k not in b:
                errs.append({"path": p, "err": "clave_ausente", "en_a": k in a, "en_b": k in b})
                continue
            exact_eq(a[k], b[k], p, errs)
        return
    if isinstance(a, list):
        if len(a) != len(b):
            errs.append({"path": path, "err": "len", "na": len(a), "nb": len(b)})
            return
        for i, (x, y) in enumerate(zip(a, b)):
            exact_eq(x, y, f"{path}[{i}]", errs)
        return
    if isinstance(a, float) or isinstance(b, float):
        if float(a) != float(b):
            errs.append({"path": path, "err": "float", "a": a, "b": b})
        return
    if a != b:
        errs.append({"path": path, "err": "ne", "a": a, "b": b})


def rasgo_from_verif(own: dict) -> dict:
    return {
        "par": own["par"],
        "roi_px": own["roi_px"],
        "n_muestras_parche": own["celdas_medidas"],
        "n_faltan": own["celdas_faltantes"],
        "k_star": own["k_estrella"],
        "tierra_min_m": own["tierra_min_m"],
        "d1_m": own["D1_m"],
        "veredicto": own["veredicto_cobertura_y_linea"],
    }


def cotejo_from_objects(verif: dict, recert: dict) -> dict:
    """Cotejo en memoria. Exige veredicto global PASA y procedencia_fallos vacio."""
    report = {"ok": True, "errores": []}
    if "veredicto" not in recert:
        report["ok"] = False
        report["errores"].append({"err": "falta_veredicto_global"})
    elif recert.get("veredicto") != "PASA":
        report["ok"] = False
        report["errores"].append({"err": "veredicto_global", "got": recert.get("veredicto")})
    if "procedencia_fallos" not in recert:
        report["ok"] = False
        report["errores"].append({"err": "falta_procedencia_fallos"})
    else:
        pf = recert["procedencia_fallos"]
        if not isinstance(pf, dict):
            report["ok"] = False
            report["errores"].append({"err": "procedencia_fallos_tipo"})
        else:
            for k in ("sha256_incorrectos", "y_conflictos", "faltan_archivos"):
                if k not in pf:
                    report["ok"] = False
                    report["errores"].append({"err": "falta_procedencia_fallos_campo", "campo": k})
                elif pf[k]:
                    report["ok"] = False
                    report["errores"].append({"err": "procedencia_fallos_no_vacio", "campo": k})
    motivo = recert.get("motivo")
    if motivo:
        report["ok"] = False
        report["errores"].append({"err": "motivo_presente", "got": motivo})
    contraste = verif.get("contraste")
    if not isinstance(contraste, dict):
        report["ok"] = False
        report["errores"].append({"err": "sin_contraste"})
        report["contraste_all_true"] = False
        return report
    report["contraste_excluidos"] = {
        k: {"motivo": v} for k, v in CONTRASTE_EXCLUIDOS.items()
    }
    bools = all_bools(contraste)
    comparable = []
    excluded_hits = []
    for path, val in bools:
        leaf = path.rsplit(".", 1)[-1]
        if leaf in CONTRASTE_EXCLUIDOS:
            excluded_hits.append({"path": path, "valor": val})
            continue
        comparable.append((path, val))
    falsos_comp = [p for p, v in comparable if not v]
    EXPECTED_N_COMPARABLES = 54
    report["contraste_n_bool"] = len(bools)
    report["contraste_n_bool_comparables"] = len(comparable)
    report["contraste_n_bool_comparables_esperados"] = EXPECTED_N_COMPARABLES
    report["contraste_excluidos_hits"] = excluded_hits
    report["contraste_all_true"] = bool(comparable) and not falsos_comp
    if len(comparable) != EXPECTED_N_COMPARABLES:
        report["ok"] = False
        report["errores"].append(
            {
                "err": "contraste_n_comparables",
                "n": len(comparable),
                "esperados": EXPECTED_N_COMPARABLES,
            }
        )
    if not comparable or falsos_comp:
        report["ok"] = False
        report["errores"].append(
            {
                "err": "contraste_bool_comparables",
                "n": len(comparable),
                "falsos": falsos_comp,
            }
        )
    for pid in ("C2", "V3"):
        own = verif["parches_r7"][pid]
        derived = rasgo_from_verif(own)
        other = recert["rasgos"][pid]
        errs = []
        for key, value in derived.items():
            if key not in other:
                errs.append({"path": f"{pid}.{key}", "err": "clave_ausente_recert"})
                continue
            exact_eq(other[key], value, f"{pid}.{key}", errs)
        report.setdefault("veredicto_lado_a_lado", {})[pid] = {
            "verif": own["veredicto_cobertura_y_linea"],
            "recert": recert["rasgos"][pid]["veredicto"],
        }
        report.setdefault("rasgos_errs", {})[pid] = errs
        if errs:
            report["ok"] = False
            report["errores"].extend(errs)
    return report


def main() -> int:
    if not VERIF_OUT.is_file() or not RECERT.is_file():
        print("faltan recert o verif")
        return 1
    raw = VERIF_OUT.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    verif = json.loads(raw.decode("utf-8"))
    recert = json.loads(RECERT.read_text(encoding="utf-8"))
    report = cotejo_from_objects(verif, recert)
    report["verif_path"] = VERIF_OUT.as_posix()
    report["verif_sha256"] = sha256_file(VERIF_OUT)
    report["recert_path"] = RECERT.as_posix()
    report["recert_sha256"] = sha256_file(RECERT)
    if not isinstance(verif.get("contraste"), dict):
        OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(json.dumps({"ok": False, "motivo": "sin_contraste"}))
        return 1
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"ok": report["ok"], "n_err": len(report["errores"]), "contraste_all_true": report["contraste_all_true"]}))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
