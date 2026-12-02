"""Oráculo puro de la partida F3 (adaptador de Expansion AI).

Evalúa la evidencia en disco conforme al contrato `qa/F3_EVIDENCIA.md` y §9 de
`plans/2026-11-27-m1-f3-adaptador-brief.md` (hello, C1, C2, C3, C4, C5).

Solo biblioteca estándar (más los jueces y validadores puros del propio repo en
`app/backend/actor_judge.py` y `app/backend/actor_wire.py`, que también son solo stdlib).
`evaluate(run_dir)` no tiene efectos secundarios y nunca escribe en disco.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

DEV_ROOT = Path(__file__).resolve().parent.parent
if str(DEV_ROOT) not in sys.path:
    sys.path.insert(0, str(DEV_ROOT))

from app.backend.actor_judge import (  # noqa: E402
    judge_gesture,
    judge_hold,
    judge_identity,
    judge_mark,
    judge_roam,
)
from app.backend.actor_wire import (  # noqa: E402
    _MAX_WORLD_SIZE,
    valid_actor_read,
    valid_actor_row,
)

# ---------------------------------------------------------------------------
# Constantes normativas con procedencia explícita
# ---------------------------------------------------------------------------

# [ASSUMPTION] Esquemas propios de evidencia y veredicto F3 (patrón qa/gate_core.py:13-14).
SCHEMA_MANIFEST = "dsbx-f3-evidence/1"
SCHEMA_VERDICT = "dsbx-f3-verdict/1"

# Orden normativo de criterios (plans/2026-11-27-m1-f3-adaptador-brief.md §9:279-284).
CRITERIA_ORDER = ("hello", "C1", "C2", "C3", "C4", "C5")

# Códigos de salida de la suite QA (qa/gate_core.py:79-88).
EXIT_CODES = {"PASA": 0, "FALLA": 1, "INCONCLUSO": 2}

# Builds válidas en /hello (app/backend/bridge.py:442; DSBX_Wire.c:160).
VALID_BUILDS = frozenset({"diag", "retail"})

# Identificadores de mod en -mod= (DayZSandbox_Expansion/config.cpp:3,16).
CORE_MOD_TOKEN = "dayzsandbox"
ADAPTER_MOD_TOKEN = "dayzsandbox_expansion"

# Expectativa normativa C1 de fixtures/escena-basica-cine.json:15-49 y
# fixtures/catalog-m1.json:66-80 (partisano y civil).
C1_EXPECTED_ACTORS: dict[str, dict[str, Any]] = {
    "act-01": {
        "cls": "SurvivorM_Mirek",
        "items": (
            "GorkaEJacket_Flat",
            "GorkaPants_Flat",
            "MilitaryBoots_Black",
            "TacticalGloves_Black",
            "BalaclavaMask_Black",
        ),
    },
    "act-02": {
        "cls": "SurvivorF_Linda",
        "items": (
            "Hoodie_Grey",
            "Jeans_Blue",
            "AthleticShoes_Grey",
            "BaseballCap_Blue",
            "TaloonBag_Blue",
        ),
    },
}

# C2 (ONCE normal y marca imposible):
# - ONCE_REACH_M: app/backend/actor_judge.py:102, DSBX_ExpEngine.c:4, product-spec.md:75.
# - ONCE_SETTLE_M / ONCE_SETTLE_MS: app/backend/actor_judge.py:103-104, product-spec.md:75.
# - SAMPLE_MAX_GAP_MS: app/backend/actor_judge.py:105,197,226 (cobertura mínima 1 Hz).
# - IMPOSSIBLE_STUCK_MS: DSBX_ExpEngine.c:6 (DSBX_ExpConst.STUCK_MS = 5000).
ONCE_REACH_M = 1.5
ONCE_SETTLE_M = 0.5
ONCE_SETTLE_MS = 10_000
SAMPLE_MAX_GAP_MS = 1_000
IMPOSSIBLE_STUCK_MS = 5_000

# C3 (8 gestos del catálogo y reset en mitad de un gesto):
# - CATALOG_EMOTES: fixtures/catalog-m1.json:96-105, DSBX_ExpEngine.c:130-141, brief §5.1 y §9:282.
# - RESET_QUIET_MS: [ASSUMPTION] igual a DSBX_ExpConst.START_TIMEOUT_MS (DSBX_ExpEngine.c:9),
#   ventana mínima post-reset sin nuevo EmoteCB para acreditar que el gesto no arranca tarde.
# - GESTURE_TERMINAL_STATES: app/backend/actor_judge.py:7.
CATALOG_EMOTES = (
    "EmoteNod",
    "EmoteShake",
    "EmoteShrug",
    "EmoteClap",
    "EmoteMove",
    "EmoteDown",
    "EmoteCome",
    "EmoteTauntThink",
)
RESET_QUIET_MS = 5_000
GESTURE_TERMINAL_STATES = frozenset({"finished", "canceled", "rejected", "expired"})

# C4 (HOLD quieto 10 s; ROAM 10 min dentro del radio de la escena):
# - HOLD_WINDOW_MS: literal de brief §9:283 («HOLD quieto 10 s»).
# - HOLD_QUIET_TOL_M: definición de «quieto» (deriva horizontal XZ estrictamente < 0.5 m
#   respecto a la primera muestra), de app/backend/actor_judge.py:197 y product-spec.md:75.
# - ROAM_WINDOW_MS: literal de brief §9:283 («ROAM 10 min dentro del radio»).
# - ROAM_SCENE_RADIUS_M: radio de fixtures/escena-basica-cine.json:25,44 ("roam": 15).
# - ROAM_MIN_PATH_M / ROAM_MIN_STOPS_N: [ASSUMPTION] cotas antitautología de
#   app/tests/test_actor_judge.py:314 (impiden aprobar un actor congelado como ROAM).
# - ROAM_STOP_MS / ROAM_STOP_SPEED_MPS: app/backend/actor_judge.py:224-225.
HOLD_WINDOW_MS = 10_000
HOLD_QUIET_TOL_M = 0.5
ROAM_WINDOW_MS = 600_000
ROAM_SCENE_RADIUS_M = 15.0
ROAM_MIN_PATH_M = 40.0
ROAM_MIN_STOPS_N = 4
ROAM_STOP_MS = 1_000
ROAM_STOP_SPEED_MPS = 0.2

# C5 (arranque sin adaptador):
# - C5_EXPECTED_HTTP / C5_EXPECTED_CODE: app/backend/scene_plan.py:59,675-687,
#   app/backend/server.py:46, DSBX_ActorOps.c:24, brief §9:284.
# - C5_FORBIDDEN_VERBS: product-spec.md:78 («se rechaza entera antes de aplicar nada»).
C5_EXPECTED_HTTP = 422
C5_EXPECTED_CODE = "expansion_unavailable"
C5_FORBIDDEN_VERBS = frozenset({"scene.apply", "actor.apply"})

_HEX16_RE = re.compile(r"^[0-9a-fA-F]{16}$")
_HEX32_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_HEX40_RE = re.compile(r"^[0-9a-fA-F]{40}$")
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_ACT_LID_RE = re.compile(r"^act-(0[1-9]|[1-9]\d+)$")
_DOC_ID_RE = re.compile(r"^d-[0-9a-f]{8}$")


# ---------------------------------------------------------------------------
# Utilidades de lectura y validación
# ---------------------------------------------------------------------------


def _is_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_finite(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _is_hex(val: Any, pattern: re.Pattern[str]) -> bool:
    return isinstance(val, str) and pattern.fullmatch(val) is not None


def _is_valid_lid(val: Any) -> bool:
    return isinstance(val, str) and len(val) <= 10 and _ACT_LID_RE.fullmatch(val) is not None


def _is_valid_actor_id(val: Any) -> bool:
    return isinstance(val, str) and bool(val) and val == val.strip() and val != "0:0"


def _criterion(verdict: str, reason: str | None, metrics: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "verdict": verdict,
        "reason": reason,
        "metrics": {} if metrics is None else dict(metrics),
    }


def _aggregate_verdict(verdicts: list[str]) -> str:
    if any(v == "FALLA" for v in verdicts):
        return "FALLA"
    if any(v != "PASA" for v in verdicts):
        return "INCONCLUSO"
    return "PASA"


def _combine_subverdicts(parts: dict[str, dict[str, Any]]) -> dict[str, Any]:
    verdicts = [p["verdict"] for p in parts.values()]
    agg = _aggregate_verdict(verdicts)
    if agg == "PASA":
        return _criterion("PASA", None, parts)
    if agg == "FALLA":
        reasons = [
            f"{k}:{p['reason']}" if p.get("reason") else k
            for k, p in parts.items()
            if p["verdict"] == "FALLA"
        ]
        return _criterion("FALLA", "; ".join(reasons), parts)
    reasons = [
        f"{k}:{p['reason']}" if p.get("reason") else k
        for k, p in parts.items()
        if p["verdict"] != "PASA"
    ]
    return _criterion("INCONCLUSO", "; ".join(reasons), parts)


def _read_json_obj(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    if not path.is_file():
        return None, "archivo_ausente"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None, "json_corrupto"
    if not isinstance(data, dict):
        return None, "json_no_objeto"
    return data, None


def _read_jsonl_objs(path: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    if not path.is_file():
        return None, "archivo_ausente"
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None, "jsonl_ilegible"
    rows: list[dict[str, Any]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            return None, "jsonl_corrupto"
        if not isinstance(obj, dict):
            return None, "jsonl_no_objeto"
        rows.append(obj)
    return rows, None


def _mod_tokens(mod_arg: str) -> set[str]:
    """Extrae nombres de mod normalizados de un argumento `-mod=` separado por `;`."""
    tokens: set[str] = set()
    for part in mod_arg.split(";"):
        seg = part.strip().replace("\\", "/").rstrip("/")
        if not seg:
            continue
        base = seg.rsplit("/", 1)[-1].lstrip("@").strip().lower()
        if base:
            tokens.add(base)
    return tokens


# ---------------------------------------------------------------------------
# Validación de manifiesto y parseo de /hello
# ---------------------------------------------------------------------------


def _validate_manifest(run_dir: Path) -> tuple[dict[str, Any] | None, str | None]:
    manifest, err = _read_json_obj(run_dir / "manifest.json")
    if manifest is None:
        return None, "manifest_ausente" if err == "archivo_ausente" else "manifest_corrupto"
    if manifest.get("schema") != SCHEMA_MANIFEST:
        return None, "manifest_schema_invalido"
    if not _is_hex(manifest.get("git_head"), _HEX40_RE):
        return None, "manifest_incompleto:git_head"
    if not isinstance(manifest.get("git_dirty"), bool):
        return None, "manifest_incompleto:git_dirty"
    if manifest["git_dirty"] is True:
        return None, "git_dirty"
    if manifest.get("build") not in VALID_BUILDS:
        return None, "manifest_incompleto:build"
    pbos = manifest.get("pbo_sha256")
    if (
        not isinstance(pbos, dict)
        or not _is_hex(pbos.get("core"), _HEX64_RE)
        or not _is_hex(pbos.get("adapter"), _HEX64_RE)
    ):
        return None, "manifest_incompleto:pbo_sha256"
    boots = manifest.get("boots")
    if not isinstance(boots, dict):
        return None, "manifest_incompleto:boots"
    director_uid = manifest.get("director_uid")
    if director_uid is not None and not isinstance(director_uid, str):
        return None, "manifest_incompleto:director_uid"
    return manifest, None


def _boot_mod_arg(manifest: dict[str, Any], boot_name: str) -> str | None:
    boots = manifest.get("boots")
    if not isinstance(boots, dict):
        return None
    boot = boots.get(boot_name)
    if not isinstance(boot, dict):
        return None
    mod_arg = boot.get("mod_arg")
    if not isinstance(mod_arg, str) or not mod_arg.strip():
        return None
    return mod_arg


def _parse_accepted_server_hellos(path: Path) -> tuple[list[dict[str, Any]] | None, str | None]:
    records, err = _read_jsonl_objs(path)
    if records is None:
        return None, err
    reqs: dict[int, dict[str, Any]] = {}
    resps: dict[int, dict[str, Any]] = {}
    for rec in records:
        if rec.get("path") != "/hello":
            continue
        rid = rec.get("req_id")
        direction = rec.get("dir")
        if not _is_int(rid) or direction not in ("req", "resp"):
            return None, "hello_registro_invalido"
        if direction == "req":
            if rid in reqs:
                return None, "hello_req_id_duplicado"
            reqs[rid] = rec
        else:
            if rid in resps:
                return None, "hello_req_id_duplicado"
            resps[rid] = rec

    accepted: list[dict[str, Any]] = []
    for rid in sorted(resps):
        resp = resps[rid]
        req = reqs.get(rid)
        if req is None:
            return None, "hello_resp_sin_req"
        rbody = req.get("body")
        sbody = resp.get("body")
        if not isinstance(rbody, dict) or rbody.get("peer") != "server":
            continue
        if resp.get("http") != 200 or not isinstance(sbody, dict) or sbody.get("ok") is not True:
            continue
        if rbody.get("proto") != "dsbx1":
            return None, "hello_proto_invalido"
        inst = rbody.get("inst")
        epoch = rbody.get("epoch")
        session = sbody.get("session")
        world_size = rbody.get("world_size")
        if not _is_hex(inst, _HEX32_RE) or not _is_hex(epoch, _HEX32_RE) or not _is_hex(session, _HEX16_RE):
            return None, "hello_identidad_invalida"
        if not _is_int(world_size) or world_size < 0:
            return None, "hello_world_size_invalido"
        accepted.append(
            {
                "req_id": rid,
                "t_ms": float(resp["t_ms"]) if _is_finite(resp.get("t_ms")) else None,
                "inst": inst,
                "epoch": epoch,
                "session": session,
                "build": rbody.get("build"),
                "world_size": world_size,
                "actor_engine": rbody.get("actor_engine"),
                "scene": rbody.get("scene"),
                "map": rbody.get("map"),
                "mod_ver": rbody.get("mod_ver"),
                "modset": rbody.get("modset"),
            }
        )
    return accepted, None


# ---------------------------------------------------------------------------
# Evaluación por criterio: hello, C1, C2, C3, C4, C5
# ---------------------------------------------------------------------------


def _eval_hello(run_dir: Path, manifest: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    mod_arg = _boot_mod_arg(manifest, "with_adapter")
    if mod_arg is None:
        return _criterion("INCONCLUSO", "sin_mod_arg_with_adapter"), []
    tokens = _mod_tokens(mod_arg)
    if CORE_MOD_TOKEN not in tokens or ADAPTER_MOD_TOKEN not in tokens:
        return _criterion(
            "INCONCLUSO",
            "mod_arg_with_adapter_incompleto",
            {"mod_tokens": sorted(tokens)},
        ), []

    hellos, err = _parse_accepted_server_hellos(run_dir / "with_adapter" / "hello.jsonl")
    if hellos is None:
        return _criterion("INCONCLUSO", f"hello:{err}"), []
    if not hellos:
        return _criterion("INCONCLUSO", "sin_hello_servidor"), []

    for h in hellos:
        if h["build"] != manifest["build"]:
            return _criterion(
                "INCONCLUSO",
                "build_mismatch",
                {"manifest_build": manifest["build"], "hello_build": h["build"]},
            ), hellos
    for h in hellos:
        if h["actor_engine"] != "expansion":
            return _criterion(
                "FALLA",
                f"actor_engine_distinto_de_expansion:{h['actor_engine']}",
                {"actor_engine": h["actor_engine"], "inst": h["inst"], "epoch": h["epoch"]},
            ), hellos
        if not (_is_int(h["scene"]) and h["scene"] == 1):
            return _criterion(
                "FALLA",
                f"scene_cap_invalida:{h['scene']}",
                {"scene": h["scene"]},
            ), hellos

    first = hellos[0]
    return _criterion(
        "PASA",
        None,
        {
            "actor_engine": first["actor_engine"],
            "hellos_n": len(hellos),
            "inst": first["inst"],
            "epoch": first["epoch"],
            "world_size": first["world_size"],
        },
    ), hellos


def _eval_c1(run_dir: Path, world_size: int) -> dict[str, Any]:
    rows, err = _read_jsonl_objs(run_dir / "with_adapter" / "c1_apply.jsonl")
    if rows is None:
        return _criterion("INCONCLUSO", f"c1_apply:{err}")
    if not rows:
        return _criterion("INCONCLUSO", "c1_apply_vacio")

    by_lid: dict[str, list[dict[str, Any]]] = {}
    for rec in rows:
        if rec.get("kind") != "actor.apply":
            return _criterion("INCONCLUSO", "c1_registro_invalido")
        lid = None
        args = rec.get("args")
        if isinstance(args, dict) and isinstance(args.get("a_lid"), str):
            lid = args["a_lid"]
        else:
            read = rec.get("read")
            if (
                isinstance(read, dict)
                and isinstance(read.get("actors"), list)
                and len(read["actors"]) == 1
                and isinstance(read["actors"][0], list)
                and read["actors"][0]
                and isinstance(read["actors"][0][0], str)
            ):
                lid = read["actors"][0][0]
        if not _is_valid_lid(lid):
            return _criterion("INCONCLUSO", "c1_lid_invalido")
        by_lid.setdefault(lid, []).append(rec)

    parts: dict[str, dict[str, Any]] = {}
    for lid, expected in C1_EXPECTED_ACTORS.items():
        entries = by_lid.get(lid)
        if not entries:
            parts[lid] = _criterion("INCONCLUSO", "actor_ausente")
            continue
        if len(entries) > 1:
            parts[lid] = _criterion("INCONCLUSO", "actor_apply_duplicado")
            continue
        rec = entries[0]
        args = rec.get("args")
        if args is not None:
            if not isinstance(args, dict):
                parts[lid] = _criterion("INCONCLUSO", "args_invalidos")
                continue
            if args.get("a_cls") != expected["cls"] or not isinstance(args.get("a_items"), list) or (
                Counter(args["a_items"]) != Counter(expected["items"])
            ):
                parts[lid] = _criterion("INCONCLUSO", "fixture_c1_distinta")
                continue
        status = rec.get("status")
        if status not in ("done", "rejected", "error"):
            parts[lid] = _criterion("INCONCLUSO", "status_invalido")
            continue
        if status != "done":
            parts[lid] = _criterion(
                "FALLA",
                f"actor_apply_{status}:{rec.get('reason')}",
                {"status": status, "reason": rec.get("reason")},
            )
            continue
        read = rec.get("read")
        if not valid_actor_read(read, world_size=world_size) or len(read["actors"]) != 1:
            parts[lid] = _criterion("INCONCLUSO", "lectura_invalida")
            continue
        row = read["actors"][0]
        if row[0] != lid:
            parts[lid] = _criterion("INCONCLUSO", "lid_no_coincide")
            continue
        res = judge_identity({"cls": expected["cls"], "items": list(expected["items"])}, row)
        extra = {k: v for k, v in res.items() if k not in ("verdict", "why")}
        parts[lid] = _criterion(res["verdict"], res["why"], extra)

    return _combine_subverdicts(parts)


def _load_observe_series(
    path: Path,
    expected_behaviour: str,
    world_size: int,
) -> tuple[dict[str, Any] | None, list[list[Any]] | None, str | None]:
    records, err = _read_jsonl_objs(path)
    if records is None:
        return None, None, err
    metas = [r for r in records if r.get("kind") == "meta"]
    observes = [r for r in records if r.get("kind") == "observe"]
    if len(metas) != 1 or len(metas) + len(observes) != len(records):
        return None, None, "meta_o_kind_invalido"
    meta = metas[0]
    lid = meta.get("lid")
    if not _is_valid_lid(lid) or meta.get("behaviour") != expected_behaviour:
        return None, None, "meta_invalida"
    rows: list[list[Any]] = []
    for obs in observes:
        if obs.get("verb") != "actor.observe" or obs.get("status") != "done":
            return meta, None, "observe_invalido"
        read = obs.get("read")
        if not valid_actor_read(read, world_size=world_size):
            return meta, None, "lectura_invalida"
        matched = [r for r in read["actors"] if r[0] == lid]
        if len(matched) != 1:
            return meta, None, "actor_ausente_en_muestra"
        rows.append(matched[0])
    return meta, rows, None


def _valid_point(pt: Any) -> bool:
    return isinstance(pt, dict) and _is_finite(pt.get("x")) and _is_finite(pt.get("z"))


def _basic_samples_error(rows: list[list[Any]]) -> str | None:
    """Valida forma, lid único, t_ms estrictamente creciente, no vacío y vivo."""
    if not rows:
        return "sin_cobertura"
    lids = set()
    prev_t = None
    for row in rows:
        if not valid_actor_row(row):
            return "lectura_invalida"
        lids.add(row[0])
        t = row[9]
        if prev_t is not None and t <= prev_t:
            return "lectura_invalida"
        prev_t = t
    if len(lids) != 1:
        return "lectura_invalida"
    if any(row[1] is None for row in rows):
        return "muerto"
    return None


def _eval_c2_once_normal(run_dir: Path, world_size: int) -> dict[str, Any]:
    meta, rows, err = _load_observe_series(
        run_dir / "with_adapter" / "c2_once_normal.jsonl", "ONCE", world_size
    )
    if err is not None or meta is None or rows is None:
        return _criterion("INCONCLUSO", f"once_normal:{err}")
    marks = meta.get("marks")
    if not isinstance(marks, list) or not marks or not all(_valid_point(m) for m in marks):
        return _criterion("INCONCLUSO", "marcas_invalidas")

    basic_err = _basic_samples_error(rows)
    if basic_err is not None:
        # Incluso si muere después, ver unreachable en filas válidas ya es un FALLA real.
        if basic_err == "muerto" and any(r[8] == "unreachable" for r in rows if valid_actor_row(r)):
            return _criterion("FALLA", "unreachable_en_once_normal")
        return _criterion("INCONCLUSO", basic_err)

    unreachable_rows = [r for r in rows if r[8] == "unreachable"]
    if unreachable_rows:
        return _criterion(
            "FALLA",
            "unreachable_en_once_normal",
            {"first_unreachable_mark_i": unreachable_rows[0][7], "first_t_ms": unreachable_rows[0][9]},
        )

    mark_results = []
    prev_t0: int | None = None
    last_idx = len(marks) - 1
    for i, mk in enumerate(marks):
        settle_ms = ONCE_SETTLE_MS if i == last_idx else 0
        res = judge_mark(
            rows,
            i,
            {"x": float(mk["x"]), "z": float(mk["z"])},
            reach_m=ONCE_REACH_M,
            settle_m=ONCE_SETTLE_M,
            settle_ms=settle_ms,
            max_gap_ms=SAMPLE_MAX_GAP_MS,
        )
        mark_results.append({"mark_i": i, **res})
        if res["verdict"] != "PASA":
            return _criterion(res["verdict"], f"marca_{i}:{res['why']}", {"marks": mark_results})
        cur_t0 = res.get("t0")
        if prev_t0 is not None and cur_t0 is not None and cur_t0 < prev_t0:
            return _criterion("FALLA", "orden_marcas_roto", {"marks": mark_results})
        prev_t0 = cur_t0

    return _criterion("PASA", None, {"marks": mark_results, "samples_n": len(rows)})


def _eval_c2_once_impossible(run_dir: Path, world_size: int) -> dict[str, Any]:
    meta, rows, err = _load_observe_series(
        run_dir / "with_adapter" / "c2_once_impossible.jsonl", "ONCE", world_size
    )
    if err is not None or meta is None or rows is None:
        return _criterion("INCONCLUSO", f"once_impossible:{err}")
    mark_i = meta.get("mark_i")
    mark = meta.get("mark")
    if not _is_int(mark_i) or mark_i < 0 or not _valid_point(mark):
        return _criterion("INCONCLUSO", "marca_imposible_invalida")

    basic_err = _basic_samples_error(rows)
    if basic_err is not None:
        return _criterion("INCONCLUSO", basic_err)

    mx, mz = float(mark["x"]), float(mark["z"])
    jm = judge_mark(
        rows,
        mark_i,
        {"x": mx, "z": mz},
        reach_m=ONCE_REACH_M,
        settle_m=ONCE_SETTLE_M,
        settle_ms=ONCE_SETTLE_MS,
        max_gap_ms=SAMPLE_MAX_GAP_MS,
    )
    if jm["verdict"] == "PASA":
        return _criterion("FALLA", "marca_imposible_dio_pasa", {"judge_mark": jm})

    min_dist = min(math.hypot(r[2] / 1000.0 - mx, r[4] / 1000.0 - mz) for r in rows)
    if min_dist < ONCE_REACH_M:
        return _criterion(
            "FALLA",
            "marca_imposible_alcanzada",
            {"min_dist_m": min_dist, "reach_m": ONCE_REACH_M},
        )

    saw_unreachable = any(r[7] == mark_i and r[8] == "unreachable" for r in rows)
    span_ms = rows[-1][9] - rows[0][9]
    max_gap_ms = max((b[9] - a[9] for a, b in zip(rows, rows[1:])), default=0)

    if saw_unreachable:
        return _criterion(
            "PASA",
            None,
            {"min_dist_m": min_dist, "span_ms": span_ms, "judge_mark": jm},
        )

    if span_ms < IMPOSSIBLE_STUCK_MS or max_gap_ms > SAMPLE_MAX_GAP_MS:
        return _criterion(
            "INCONCLUSO",
            "ventana_insuficiente_sin_unreachable",
            {"span_ms": span_ms, "max_gap_ms": max_gap_ms, "required_ms": IMPOSSIBLE_STUCK_MS},
        )

    return _criterion(
        "FALLA",
        "marca_imposible_sin_unreachable",
        {"min_dist_m": min_dist, "span_ms": span_ms},
    )


def _eval_c2(run_dir: Path, world_size: int) -> dict[str, Any]:
    return _combine_subverdicts(
        {
            "once_normal": _eval_c2_once_normal(run_dir, world_size),
            "once_impossible": _eval_c2_once_impossible(run_dir, world_size),
        }
    )


def _eval_c3_catalog(run_dir: Path, world_size: int) -> dict[str, Any]:
    records, err = _read_jsonl_objs(run_dir / "with_adapter" / "c3_gestures.jsonl")
    if records is None:
        return _criterion("INCONCLUSO", f"c3_gestures:{err}")
    if not records:
        return _criterion("INCONCLUSO", "c3_gestures_vacio")

    by_emote: dict[str, list[dict[str, Any]]] = {}
    unknown: list[str] = []
    for rec in records:
        if rec.get("kind") != "gesture_trial":
            return _criterion("INCONCLUSO", "c3_registro_invalido")
        emote = rec.get("emote")
        if not isinstance(emote, str):
            return _criterion("INCONCLUSO", "c3_emote_invalido")
        if emote not in CATALOG_EMOTES:
            unknown.append(emote)
            continue
        by_emote.setdefault(emote, []).append(rec)

    parts: dict[str, dict[str, Any]] = {}
    if unknown:
        parts["desconocidos"] = _criterion("INCONCLUSO", f"gesto_desconocido:{','.join(sorted(set(unknown)))}")

    for emote in CATALOG_EMOTES:
        trials = by_emote.get(emote)
        if not trials:
            parts[emote] = _criterion("INCONCLUSO", "gesto_faltante")
            continue
        if len(trials) > 1:
            parts[emote] = _criterion("INCONCLUSO", "gesto_duplicado")
            continue
        trial = trials[0]
        lid = trial.get("lid")
        gi = trial.get("gi")
        read = trial.get("read")
        if not _is_valid_lid(lid) or not _is_int(gi) or gi < 0 or gi > 63:
            parts[emote] = _criterion("INCONCLUSO", "trial_invalido")
            continue
        if not valid_actor_read(read, world_size=world_size):
            parts[emote] = _criterion("INCONCLUSO", "lectura_invalida")
            continue
        res = judge_gesture(read["gestures"], lid, gi)
        parts[emote] = _criterion(res["verdict"], res["why"])

    return _combine_subverdicts(parts)


def _eval_c3_reset(run_dir: Path, manifest: dict[str, Any], world_size: int) -> dict[str, Any]:
    data, err = _read_json_obj(run_dir / "with_adapter" / "c3_reset.json")
    if data is None:
        return _criterion("INCONCLUSO", f"c3_reset:{err}")

    lid = data.get("lid")
    gi = data.get("gi")
    emote = data.get("emote")
    actor_id = data.get("actor_id")
    if not _is_valid_lid(lid) or not _is_int(gi) or gi < 0 or gi > 63 or emote not in CATALOG_EMOTES:
        return _criterion("INCONCLUSO", "c3_reset_cabecera_invalida")

    reset_op = data.get("reset_op")
    if (
        not isinstance(reset_op, dict)
        or reset_op.get("verb") != "actor.reset"
        or not _is_finite(reset_op.get("t_ms"))
        or reset_op.get("status") not in ("done", "rejected", "error")
    ):
        return _criterion("INCONCLUSO", "reset_op_invalido")

    if reset_op["status"] != "done":
        return _criterion(
            "FALLA",
            f"actor_reset_{reset_op['status']}:{reset_op.get('reason')}",
            {"status": reset_op["status"], "reason": reset_op.get("reason")},
        )

    reset_read = reset_op.get("read")
    if not valid_actor_read(reset_read, world_size=world_size):
        return _criterion("INCONCLUSO", "lectura_reset_invalida")
    if reset_read["actors"] != [] or reset_read["gestures"] != []:
        return _criterion(
            "FALLA",
            "foto_reset_no_vacia",
            {"actors_n": len(reset_read["actors"]), "gestures_n": len(reset_read["gestures"])},
        )

    director_uid = manifest.get("director_uid")
    if (
        not _is_valid_actor_id(actor_id)
        or data.get("actor_id_source") == "player_uid"
        or (isinstance(director_uid, str) and director_uid and actor_id == director_uid)
    ):
        return _criterion("INCONCLUSO", "ancla_identidad_actor_invalida")

    cb_events, cb_err = _read_jsonl_objs(run_dir / "with_adapter" / "emote_cb.jsonl")
    if cb_events is None:
        return _criterion("INCONCLUSO", f"emote_cb:{cb_err}")

    for ev in cb_events:
        if (
            ev.get("ev") != "bound"
            or not _is_finite(ev.get("t_ms"))
            or not _is_valid_actor_id(ev.get("actor_id"))
            or not _is_int(ev.get("cb_inst_id"))
            or ev["cb_inst_id"] <= 0
            or not _is_int(ev.get("gesture_id"))
        ):
            return _criterion("INCONCLUSO", "emote_cb_invalido")

    reset_t = float(reset_op["t_ms"])
    pre_cbs = [ev for ev in cb_events if float(ev["t_ms"]) <= reset_t]

    # Comprobar FALLA (nuevo EmoteCB del actor tras el reset) antes de cobertura/actividad.
    post_actor_cbs = [
        ev
        for ev in cb_events
        if ev["actor_id"] == actor_id and float(ev["t_ms"]) > reset_t
    ]
    if post_actor_cbs:
        return _criterion(
            "FALLA",
            "emote_cb_nuevo_tras_reset",
            {
                "actor_id": actor_id,
                "reset_t_ms": reset_t,
                "offending_cb": post_actor_cbs[0],
            },
        )

    # Verificar que el reset se disparó en mitad de un gesto (requested sin terminal previo).
    pre_obs = data.get("pre_reset_observe")
    if (
        not isinstance(pre_obs, dict)
        or pre_obs.get("status") != "done"
        or not _is_finite(pre_obs.get("t_ms"))
        or float(pre_obs["t_ms"]) > reset_t
        or not valid_actor_read(pre_obs.get("read"), world_size=world_size)
    ):
        return _criterion("INCONCLUSO", "pre_reset_observe_invalido")

    pre_ev = [
        ev for ev in pre_obs["read"]["gestures"] if ev[0] == lid and ev[1] == gi
    ]
    has_requested = any(ev[2] == "requested" for ev in pre_ev)
    has_terminal = any(ev[2] in GESTURE_TERMINAL_STATES for ev in pre_ev)
    if not has_requested or has_terminal:
        return _criterion(
            "INCONCLUSO",
            "reset_no_en_mitad_de_gesto",
            {"pre_states": [ev[2] for ev in pre_ev]},
        )

    # Verificar ventana de observación post-reset y actividad real del observador EmoteCB.
    win = data.get("observe_window")
    if (
        not isinstance(win, dict)
        or not _is_finite(win.get("start_t_ms"))
        or not _is_finite(win.get("end_t_ms"))
    ):
        return _criterion("INCONCLUSO", "ventana_post_reset_invalida")
    start_t = float(win["start_t_ms"])
    end_t = float(win["end_t_ms"])
    quiet_ms = end_t - reset_t
    if start_t > reset_t or quiet_ms < RESET_QUIET_MS:
        return _criterion(
            "INCONCLUSO",
            "ventana_post_reset_insuficiente",
            {"quiet_ms": quiet_ms, "required_ms": RESET_QUIET_MS},
        )

    if not pre_cbs:
        return _criterion("INCONCLUSO", "observador_emote_cb_sin_actividad")

    return _criterion(
        "PASA",
        None,
        {
            "actor_id": actor_id,
            "emote": emote,
            "pre_cbs_n": len(pre_cbs),
            "post_other_cbs_n": sum(
                1 for ev in cb_events if float(ev["t_ms"]) > reset_t and ev["actor_id"] != actor_id
            ),
            "quiet_ms": quiet_ms,
        },
    )


def _eval_c3(run_dir: Path, manifest: dict[str, Any], world_size: int) -> dict[str, Any]:
    return _combine_subverdicts(
        {
            "catalog_8": _eval_c3_catalog(run_dir, world_size),
            "reset_mid_gesture": _eval_c3_reset(run_dir, manifest, world_size),
        }
    )


def _eval_c4_hold(run_dir: Path, world_size: int) -> dict[str, Any]:
    meta, rows, err = _load_observe_series(
        run_dir / "with_adapter" / "c4_hold.jsonl", "HOLD", world_size
    )
    if err is not None or meta is None or rows is None:
        return _criterion("INCONCLUSO", f"hold:{err}")
    res = judge_hold(
        rows,
        window_ms=HOLD_WINDOW_MS,
        settle_m=HOLD_QUIET_TOL_M,
        max_gap_ms=SAMPLE_MAX_GAP_MS,
    )
    extra = {k: v for k, v in res.items() if k not in ("verdict", "why")}
    extra["samples_n"] = len(rows)
    return _criterion(res["verdict"], res["why"], extra)


def _eval_c4_roam(run_dir: Path, world_size: int) -> dict[str, Any]:
    meta, rows, err = _load_observe_series(
        run_dir / "with_adapter" / "c4_roam.jsonl", "ROAM", world_size
    )
    if err is not None or meta is None or rows is None:
        return _criterion("INCONCLUSO", f"roam:{err}")
    p0 = meta.get("p0")
    radius_m = meta.get("radius_m")
    if not _valid_point(p0) or not _is_finite(radius_m) or float(radius_m) <= 0.0:
        return _criterion("INCONCLUSO", "meta_roam_invalida")
    if abs(float(radius_m) - ROAM_SCENE_RADIUS_M) > 1e-6:
        return _criterion(
            "INCONCLUSO",
            "radio_roam_distinto_escena",
            {"radius_m": float(radius_m), "expected_radius_m": ROAM_SCENE_RADIUS_M},
        )
    res = judge_roam(
        rows,
        {"x": float(p0["x"]), "z": float(p0["z"])},
        radius_m=ROAM_SCENE_RADIUS_M,
        window_ms=ROAM_WINDOW_MS,
        min_path_m=ROAM_MIN_PATH_M,
        min_stops_n=ROAM_MIN_STOPS_N,
        stop_ms=ROAM_STOP_MS,
        stop_speed_mps=ROAM_STOP_SPEED_MPS,
        max_gap_ms=SAMPLE_MAX_GAP_MS,
    )
    extra = {k: v for k, v in res.items() if k not in ("verdict", "why")}
    extra["samples_n"] = len(rows)
    return _criterion(res["verdict"], res["why"], extra)


def _eval_c4(run_dir: Path, world_size: int) -> dict[str, Any]:
    return _combine_subverdicts(
        {
            "hold": _eval_c4_hold(run_dir, world_size),
            "roam": _eval_c4_roam(run_dir, world_size),
        }
    )


def _eval_c5(
    run_dir: Path,
    manifest: dict[str, Any],
    boot1_hellos: list[dict[str, Any]],
) -> dict[str, Any]:
    # Subveredicto 1: arranque sin adaptador + /hello == "none"
    mod_arg = _boot_mod_arg(manifest, "without_adapter")
    if mod_arg is None:
        hello_part = _criterion("INCONCLUSO", "sin_mod_arg_without_adapter")
    else:
        tokens = _mod_tokens(mod_arg)
        if CORE_MOD_TOKEN not in tokens:
            hello_part = _criterion("INCONCLUSO", "sin_core_en_mod_c5", {"mod_tokens": sorted(tokens)})
        elif ADAPTER_MOD_TOKEN in tokens:
            hello_part = _criterion("INCONCLUSO", "adaptador_presente_en_mod_c5", {"mod_tokens": sorted(tokens)})
        else:
            hellos, err = _parse_accepted_server_hellos(run_dir / "without_adapter" / "hello.jsonl")
            if hellos is None:
                hello_part = _criterion("INCONCLUSO", f"hello_c5:{err}")
            elif not hellos:
                hello_part = _criterion("INCONCLUSO", "sin_hello_c5")
            else:
                boot1_insts = {h["inst"] for h in boot1_hellos}
                boot1_epochs = {h["epoch"] for h in boot1_hellos}
                bad_engine = next((h for h in hellos if h["actor_engine"] != "none"), None)
                if bad_engine is not None:
                    hello_part = _criterion(
                        "FALLA",
                        f"c5_actor_engine_distinto_de_none:{bad_engine['actor_engine']}",
                        {"actor_engine": bad_engine["actor_engine"]},
                    )
                elif any(h["build"] != manifest["build"] for h in hellos):
                    hello_part = _criterion("INCONCLUSO", "c5_build_mismatch")
                elif any(h["inst"] in boot1_insts or h["epoch"] in boot1_epochs for h in hellos):
                    hello_part = _criterion("INCONCLUSO", "c5_mismo_arranque_que_boot1")
                else:
                    hello_part = _criterion(
                        "PASA",
                        None,
                        {
                            "actor_engine": "none",
                            "inst": hellos[0]["inst"],
                            "epoch": hellos[0]["epoch"],
                        },
                    )

    # Subveredicto 2: rechazo de escena con actores con expansion_unavailable y 0 órdenes entregadas
    c5_apply, err = _read_json_obj(run_dir / "without_adapter" / "c5_apply.json")
    if c5_apply is None:
        apply_part = _criterion("INCONCLUSO", f"c5_apply:{err}")
    else:
        doc_id = c5_apply.get("doc_id")
        actor_count = c5_apply.get("actor_count")
        http_status = c5_apply.get("http_status")
        body = c5_apply.get("body")
        delivered = c5_apply.get("delivered_orders")
        if not (isinstance(doc_id, str) and _DOC_ID_RE.fullmatch(doc_id)):
            apply_part = _criterion("INCONCLUSO", "c5_doc_id_invalido")
        elif not _is_int(actor_count) or actor_count < 1:
            apply_part = _criterion("INCONCLUSO", "c5_escena_sin_actores")
        elif not _is_int(http_status) or not isinstance(body, dict):
            apply_part = _criterion("INCONCLUSO", "c5_respuesta_invalida")
        elif not isinstance(delivered, list) or not all(isinstance(o, dict) for o in delivered):
            apply_part = _criterion("INCONCLUSO", "c5_sin_traza_entregas")
        else:
            forbidden = [
                o.get("verb") for o in delivered if o.get("verb") in C5_FORBIDDEN_VERBS
            ]
            if forbidden:
                apply_part = _criterion(
                    "FALLA",
                    "c5_orden_entregada_sin_adaptador",
                    {"forbidden_verbs": forbidden},
                )
            else:
                errors = body.get("errors")
                errors_ok = (
                    isinstance(errors, list)
                    and len(errors) >= actor_count
                    and all(
                        isinstance(e, dict) and e.get("code") == C5_EXPECTED_CODE
                        for e in errors
                    )
                )
                if (
                    http_status != C5_EXPECTED_HTTP
                    or body.get("ok") is not False
                    or body.get("code") != C5_EXPECTED_CODE
                    or not errors_ok
                ):
                    apply_part = _criterion(
                        "FALLA",
                        "c5_rechazo_invalido",
                        {
                            "http_status": http_status,
                            "code": body.get("code"),
                            "ok": body.get("ok"),
                            "errors_n": len(errors) if isinstance(errors, list) else None,
                        },
                    )
                else:
                    apply_part = _criterion(
                        "PASA",
                        None,
                        {
                            "http_status": http_status,
                            "code": body["code"],
                            "errors_n": len(errors),
                            "delivered_orders_n": len(delivered),
                        },
                    )

    return _combine_subverdicts({"hello_none": hello_part, "apply_rejected": apply_part})


# ---------------------------------------------------------------------------
# Punto de entrada público
# ---------------------------------------------------------------------------


def evaluate(run_dir: str | Path) -> dict[str, Any]:
    """Evalúa la carpeta de evidencia F3 y devuelve el veredicto estructurado."""
    root = Path(run_dir)
    manifest, manifest_err = _validate_manifest(root)
    if manifest is None:
        criteria = {
            cid: _criterion("INCONCLUSO", manifest_err) for cid in CRITERIA_ORDER
        }
        return {
            "schema": SCHEMA_VERDICT,
            "verdict": "INCONCLUSO",
            "exit_code": EXIT_CODES["INCONCLUSO"],
            "criteria": criteria,
        }

    hello_res, boot1_hellos = _eval_hello(root, manifest)
    world_size = (
        boot1_hellos[0]["world_size"]
        if boot1_hellos and boot1_hellos[0]["world_size"] > 0
        else _MAX_WORLD_SIZE
    )

    criteria = {
        "hello": hello_res,
        "C1": _eval_c1(root, world_size),
        "C2": _eval_c2(root, world_size),
        "C3": _eval_c3(root, manifest, world_size),
        "C4": _eval_c4(root, world_size),
        "C5": _eval_c5(root, manifest, boot1_hellos),
    }
    global_verdict = _aggregate_verdict([criteria[cid]["verdict"] for cid in CRITERIA_ORDER])
    return {
        "schema": SCHEMA_VERDICT,
        "verdict": global_verdict,
        "exit_code": EXIT_CODES[global_verdict],
        "criteria": criteria,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluador puro de evidencia F3.")
    parser.add_argument("run_dir", help="Carpeta de evidencia de la corrida F3.")
    parser.add_argument("--out", help="Ruta opcional donde escribir verdict.json.")
    args = parser.parse_args(argv)
    result = evaluate(args.run_dir)
    text = json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(text.encode("utf-8"))
    else:
        sys.stdout.write(text)
    return int(result["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
