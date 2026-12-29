"""Desfase de la toma y variacion entre tomas (F5 parte 2 §2 y §4.1)."""

_SKEW_KEYS = frozenset(("take_id", "cam_lo_ms", "cam_hi_ms", "actors", "q4", "next"))
_ACTOR_KEYS = frozenset(("actor_id", "kind", "lo_ms", "hi_ms"))
_Q4_KEYS = frozenset(("actor_id", "awake", "fto", "halt"))
_KINDS = frozenset(("move", "gesture"))
_MAX_MS = 60000


def _is_int(val):
    return isinstance(val, int) and not isinstance(val, bool)


def _valid_bounds(lo, hi):
    if not _is_int(lo) or not _is_int(hi):
        return False
    if lo == -1 and hi == -1:
        return True
    return 0 <= lo <= hi <= _MAX_MS


def valid_skew_read(read):
    """Forma de una página de take.skew (brief §2); `next` es la siguiente, o 0 en la última."""
    if not isinstance(read, dict) or set(read) != {"skew"}:
        return False
    skew = read.get("skew")
    if not isinstance(skew, dict) or set(skew) != _SKEW_KEYS:
        return False
    take_id = skew.get("take_id")
    if not isinstance(take_id, str) or take_id == "":
        return False
    try:
        if len(take_id.encode("utf-8")) > 64:
            return False
    except UnicodeEncodeError:
        return False
    if not _valid_bounds(skew.get("cam_lo_ms"), skew.get("cam_hi_ms")):
        return False
    if not _is_int(skew.get("next")) or skew["next"] < 0:
        return False
    actors = skew.get("actors")
    if not isinstance(actors, list):
        return False
    seen_actors = set()
    for a in actors:
        if not isinstance(a, dict) or set(a) != _ACTOR_KEYS:
            return False
        aid = a.get("actor_id")
        if not isinstance(aid, str) or aid == "" or aid in seen_actors:
            return False
        seen_actors.add(aid)
        kind = a.get("kind")
        if not isinstance(kind, str) or kind not in _KINDS:
            return False
        if not _valid_bounds(a.get("lo_ms"), a.get("hi_ms")):
            return False
    q4 = skew.get("q4")
    if not isinstance(q4, list):
        return False
    seen_q4 = set()
    for q in q4:
        if not isinstance(q, dict) or set(q) != _Q4_KEYS:
            return False
        aid = q.get("actor_id")
        if not isinstance(aid, str) or aid == "" or aid in seen_q4:
            return False
        seen_q4.add(aid)
        awake, fto, halt = q.get("awake"), q.get("fto"), q.get("halt")
        if not _is_int(awake) or awake not in (0, 1):
            return False
        if not _is_int(fto) or fto < 0:
            return False
        if not _is_int(halt) or halt not in (0, 1):
            return False
    return True


def join_pages(prev, page):
    """Une una página a lo ya leído, o None si no son de la misma lectura."""
    if prev is None:
        return page
    if any(prev[k] != page[k] for k in ("take_id", "cam_lo_ms", "cam_hi_ms")):
        return None
    out = dict(page, actors=prev["actors"] + page["actors"], q4=prev["q4"] + page["q4"])
    return out if valid_skew_read({"skew": out}) else None


def delta_of(skew):
    """Desfase de cada actor respecto de la camara: [a_lo - cam_hi, a_hi - cam_lo]."""
    cam_lo, cam_hi = skew["cam_lo_ms"], skew["cam_hi_ms"]
    cam_ok = cam_lo != -1 and cam_hi != -1
    out = []
    for a in skew["actors"]:
        if not cam_ok or a["lo_ms"] == -1 or a["hi_ms"] == -1:
            lo_ms, hi_ms = None, None
        else:
            lo_ms = a["lo_ms"] - cam_hi
            hi_ms = a["hi_ms"] - cam_lo
        out.append({
            "actor_id": a["actor_id"],
            "kind": a["kind"],
            "lo_ms": lo_ms,
            "hi_ms": hi_ms,
        })
    return out


def q4_ok(skew):
    """Cierta si y solo si toda entrada de q4 cumple awake == 1, fto == 0 y halt == 1."""
    return all(q["awake"] == 1 and q["fto"] == 0 and q["halt"] == 1 for q in skew["q4"])


def variation(deltas):
    """Variacion entre tomas para cada actor presente en todas ellas (orden de la primera)."""
    if not deltas:
        return []
    maps = [{a["actor_id"]: a for a in d} for d in deltas]
    out = []
    for first in deltas[0]:
        aid = first["actor_id"]
        if not all(aid in m for m in maps):
            continue
        entries = [m[aid] for m in maps]
        if any(e["lo_ms"] is None or e["hi_ms"] is None for e in entries):
            out.append({"actor_id": aid, "lo_ms": None, "hi_ms": None, "veredicto": "inconcluso"})
            continue
        hi = max(e["hi_ms"] for e in entries) - min(e["lo_ms"] for e in entries)
        lo = max(0, max(e["lo_ms"] for e in entries) - min(e["hi_ms"] for e in entries))
        if hi <= 100:
            ver = "pasa"
        elif lo > 100:
            ver = "falla"
        else:
            ver = "inconcluso"
        out.append({"actor_id": aid, "lo_ms": lo, "hi_ms": hi, "veredicto": ver})
    return out
