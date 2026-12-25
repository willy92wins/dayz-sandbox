"""Juez puro de repetibilidad entre tomas (B6). Sin E/S; solo stdlib.

Recibe lo que pide el documento (por actor: personaje/clase, vestuario ya resuelto a
lista de prendas y marca {x, z} en metros) y una observacion de actores (`actor.observe`
o lista de filas). Devuelve `PASA` / `FALLA` / `INCONCLUSO` con motivos por actor:
`conteo`, `personaje`, `vestuario` y `marca`.

Una lectura ausente o invalida devuelve siempre `INCONCLUSO`, nunca `PASA`.
"""
import math
from collections import Counter

# (Counter se usa en _fail_motif para multiconjuntos de prendas)

from app.backend.actor_wire import valid_actor_read, valid_actor_row

REACH_MM = 1500  # < 1,5 m: 1500 mm exactos ya es FALLA


def _out(verdict, motivos, actores=None, **extra):
    rec = {
        "veredicto": verdict,
        "verdict": verdict,
        "motivos": motivos,
        "actores": actores or {},
    }
    rec.update(extra)
    return rec


def _norm_expected(expected):
    """Normaliza la lista/dict de actores esperados a una lista de dicts."""
    if expected is None:
        return []
    if isinstance(expected, dict):
        if isinstance(expected.get("actors"), list):
            raw = expected["actors"]
        else:
            raw = []
            for key, val in expected.items():
                if isinstance(val, dict):
                    item = dict(val)
                    item.setdefault("lid", key)
                    raw.append(item)
    elif isinstance(expected, list):
        raw = expected
    else:
        raise ValueError("expected debe ser lista o dict")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("cada actor esperado debe ser un dict")
        lid = item.get("lid", item.get("id", item.get("actor_id")))
        cls = item.get("cls", item.get("personaje", item.get("class")))
        items = item.get("items", item.get("prenda", item.get("prendas", [])))
        mark = item.get("mark")
        if not isinstance(mark, dict):
            mark = {"x": item.get("x"), "z": item.get("z")}
        out.append({
            "lid": lid,
            "cls": cls,
            "items": sorted(list(items or [])),
            "mark": {"x": float(mark.get("x") or 0.0), "z": float(mark.get("z") or 0.0)},
        })
    return out


def _rows_of(observation):
    """(filas, motivo_error). Acepta lectura completa, `{"actors": [...]}` o lista de filas."""
    if observation is None:
        return None, "sin_lectura"
    if isinstance(observation, dict):
        actors = observation.get("actors")
        if not isinstance(actors, list):
            return None, "lectura_invalida"
        if "gestures" in observation:
            if not valid_actor_read(observation):
                return None, "lectura_invalida"
        else:
            if not all(valid_actor_row(row) for row in actors):
                return None, "lectura_invalida"
            lids = [row[0] for row in actors]
            if len(lids) != len(set(lids)):
                return None, "lectura_invalida"
        return actors, None
    if isinstance(observation, list):
        if not all(valid_actor_row(row) for row in observation):
            return None, "lectura_invalida"
        lids = [row[0] for row in observation]
        if len(lids) != len(set(lids)):
            return None, "lectura_invalida"
        return observation, None
    return None, "lectura_invalida"


def _fail_motif(expected_items, got_items):
    ce, cg = Counter(expected_items or []), Counter(got_items or [])
    faltan, sobran = [], []
    for key in sorted(set(ce) | set(cg)):
        if ce[key] > cg[key]:
            faltan.extend([key] * (ce[key] - cg[key]))
        if cg[key] > ce[key]:
            sobran.extend([key] * (cg[key] - ce[key]))
    return faltan, sobran


def _dist_mm(row, mark):
    mx = round(float(mark["x"]) * 1000.0)
    mz = round(float(mark["z"]) * 1000.0)
    dx = int(row[2]) - mx
    dz = int(row[4]) - mz
    return math.hypot(dx, dz)


def _actor_entry(verdict, motifs):
    return {"veredicto": verdict, "verdict": verdict, "motivos": motifs}


def _add_actor_motif(actores, lid, motif, verdict="FALLA"):
    if lid not in actores:
        actores[lid] = _actor_entry(verdict, [])
    ent = actores[lid]
    if motif not in ent["motivos"]:
        ent["motivos"].append(motif)
    if verdict == "FALLA" or ent["veredicto"] == "PASA":
        ent["veredicto"] = verdict
        ent["verdict"] = verdict


def judge_repeat(expected, observation, first_observation=None):
    """Juzga que la observacion de actores vuelve a ser la del documento.

    `expected`: lista de actores esperados (cls/items/mark) o dict lid -> actor.
    `observation`: lectura de `actor.observe` (dict o filas); None/invalida -> INCONCLUSO.
    `first_observation`: lectura de la primera toma del mismo documento, si la hay; se
    compara con ella (mismos actores, personaje, vestuario y a < 1,5 m de su posicion).
    """
    expected_actors = _norm_expected(expected)
    rows, err = _rows_of(observation)
    if err is not None:
        return _out("INCONCLUSO", [{"tipo": "lectura", "detalle": err}])

    # La primera lectura tambien tiene que ser valida para que la comparacion valga.
    first_rows = None
    if first_observation is not None:
        first_rows, ferr = _rows_of(first_observation)
        if ferr is not None:
            return _out("INCONCLUSO", [{"tipo": "lectura", "detalle": "primera_" + ferr}])

    motivos = []
    actores = {}
    falla = False
    inconcluso = False

    expected_by_lid = {}
    for exp in expected_actors:
        lid = exp["lid"]
        if not isinstance(lid, str) or not lid:
            return _out("INCONCLUSO", [{"tipo": "lectura", "detalle": "esperado_invalido"}])
        expected_by_lid[lid] = exp
    obs_by_lid = {}
    dead_lids = set()
    for row in rows:
        lid = row[0]
        obs_by_lid[lid] = row
        if row[1] is None:
            dead_lids.add(lid)

    # conteo: actores que faltan o sobran, agrupados por clase
    missing_lids = [lid for lid in expected_by_lid if lid not in obs_by_lid]
    extra_lids = [lid for lid in obs_by_lid if lid not in expected_by_lid]
    if missing_lids or extra_lids:
        falla = True
        faltan_cls = sorted(expected_by_lid[lid]["cls"] for lid in missing_lids)
        sobran_cls = sorted(obs_by_lid[lid][1] for lid in extra_lids
                            if obs_by_lid[lid][1] is not None)
        motivos.append({"tipo": "conteo", "actor": None,
                        "faltan": faltan_cls, "sobran": sobran_cls})
    for lid in missing_lids:
        _add_actor_motif(actores, lid, "conteo")
        motivos.append({"tipo": "conteo", "actor": lid, "detalle": "falta"})
    for lid in extra_lids:
        _add_actor_motif(actores, lid, "conteo")
        motivos.append({"tipo": "conteo", "actor": lid, "detalle": "sobra"})

    # por actor: personaje, vestuario, marca
    for lid, exp in expected_by_lid.items():
        row = obs_by_lid.get(lid)
        if row is None:
            continue
        if lid in dead_lids:
            inconcluso = True
            _add_actor_motif(actores, lid, "muerto", verdict="INCONCLUSO")
            motivos.append({"tipo": "muerto", "actor": lid})
            continue
        ok_actor = True
        if row[1] != exp["cls"]:
            ok_actor = False
            falla = True
            _add_actor_motif(actores, lid, "personaje")
            motivos.append({"tipo": "personaje", "actor": lid,
                            "esperado": exp["cls"], "leido": row[1]})
        faltan, sobran = _fail_motif(exp["items"], row[6])
        if faltan or sobran:
            ok_actor = False
            falla = True
            _add_actor_motif(actores, lid, "vestuario")
            motivos.append({"tipo": "vestuario", "actor": lid,
                            "faltan": sorted(faltan), "sobran": sorted(sobran)})
        d_mm = _dist_mm(row, exp["mark"])
        if d_mm >= REACH_MM:
            ok_actor = False
            falla = True
            _add_actor_motif(actores, lid, "marca")
            motivos.append({"tipo": "marca", "actor": lid,
                            "distancia_m": round(d_mm / 1000.0, 3)})
        if ok_actor:
            actores.setdefault(lid, _actor_entry("PASA", []))

    # comparacion con la observacion de la primera toma del mismo documento
    if first_rows is not None:
        first_by_lid = {row[0]: row for row in first_rows}
        for lid in expected_by_lid:
            if lid not in first_by_lid:
                falla = True
                _add_actor_motif(actores, lid, "conteo")
                motivos.append({"tipo": "conteo", "actor": lid, "detalle": "falta_primera"})
        for lid in obs_by_lid:
            if lid not in first_by_lid:
                falla = True
                _add_actor_motif(actores, lid, "conteo")
                motivos.append({"tipo": "conteo", "actor": lid, "detalle": "sobra_primera"})
        for lid, row in obs_by_lid.items():
            first = first_by_lid.get(lid)
            if first is None:
                continue
            if lid not in expected_by_lid:
                continue
            if lid in dead_lids:
                # Un actor muerto ya deja el veredicto en INCONCLUSO: no se compara su
                # vestuario (vacio) con la primera lectura como si fuera FALLA.
                continue
            if row[1] is not None and first[1] is not None and row[1] != first[1]:
                falla = True
                _add_actor_motif(actores, lid, "personaje")
                motivos.append({"tipo": "personaje", "actor": lid, "detalle": "distinto_primera"})
            faltan, sobran = _fail_motif(first[6], row[6])
            if faltan or sobran:
                falla = True
                _add_actor_motif(actores, lid, "vestuario")
                motivos.append({"tipo": "vestuario", "actor": lid,
                                "detalle": "distinto_primera",
                                "faltan": sorted(faltan), "sobran": sorted(sobran)})
            # La posicion no se compara con la primera toma: B6 (product-spec.md:65) pide
            # cada actor a < 1,5 m de su marca, que ya se juzga arriba contra el documento.

    if falla:
        verdict = "FALLA"
    elif inconcluso:
        verdict = "INCONCLUSO"
    else:
        verdict = "PASA"
    # orden estable de actores en la salida
    actores = {k: actores[k] for k in sorted(actores)}
    return _out(verdict, motivos, actores)


# alias por si el llamador prefiere el nombre largo
judge_repeatability = judge_repeat
