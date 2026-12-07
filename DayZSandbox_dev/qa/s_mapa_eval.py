"""Evaluador determinista y ciego de evidencia del spike S-mapa (F0.3).

Lee exclusivamente ``<part_dir>/manifest.json`` y ``<part_dir>/samples/``:

1. ``samples/bridge.jsonl`` — traza JSONL del puente HTTP local:
   - ``ev == "hello"`` (``peer == "server"``, ``http == 200``, ``ok == True``):
     ``args.proto == "qa0"``, ``args.build`` (debe coincidir con ``manifest.build``),
     ``args.probe_ver == "dsbx-qa1+<probe_stamp_16hex>"``.
   - ``ev == "enq"``, ``ev == "poll"``, ``ev == "result"``:
     Cada orden ejecutada debe tener su tripleta ``enq`` -> ``poll`` -> ``result``
     con ``body_len <= wire_cap`` (donde ``wire_cap`` proviene de
     ``manifest.identity.params.wire_cap``, verificado contra el ``wire.py``
     historico en ``manifest.identity.git_head``).
   - Verbos evaluados y lecturas crudas del motor en ``result.read``:
     * ``map_world_read``:
       - ``args``: ``sk=["mode_id"]`` (``"grid_row"`` o ``"patch_row"``),
         ``nk=["x0_m","z0_m","step_m","row_n","chunk_n"]`` (metros y conteos).
       - ``read.sk``: ``world_name`` (``g_Game.GetWorldName()``), ``mode_id``.
       - ``read.nk``: ``world_size_m`` (``g_Game.GetWorld().GetWorldSize()`` [m]),
         ``sea_level_m`` (``g_Game.SurfaceGetSeaLevel()`` [m]), ``x0_m`` [m],
         ``z0_m`` [m], ``step_m`` [m], ``row_n``, ``tick_ms`` (``g_Game.GetTime()`` [ms]),
         ``frame`` (contador de tick del servidor).
       - ``read.ncol``: ``["y_m", "sea_b"]`` con ``rows == chunk_n``:
         ``y_m`` es ``g_Game.SurfaceY(x, z)`` [m] en ``float`` canonico sin
         cuantizacion adicional (N29, N30); ``sea_b`` es ``1.0`` si
         ``y_m <= 1.0`` (``DSBX_QA_SEA_CLASS_M``), ``0.0`` en tierra.
     * ``map_feature_locate``:
       - ``args``: ``sk=["point_id","feature_kind","mode_id"]``,
         ``nk=["x_min_m","z_min_m","x_max_m","z_max_m"]`` en ``"calibrate"`` y
         ``["req_x_m","req_z_m","x_min_m","z_min_m","x_max_m","z_max_m"]`` en ``"verify"``.
       - ``read.sk``: ``point_id``, ``mode_id``, ``decision_id``
         (``"located"``/``"verified"``/``"rejected"``), ``reject_reason_id``.
       - ``read.nk``: ``req_x_m`` [m], ``req_z_m`` [m], ``srv_feature_found_b`` (0/1),
         ``srv_x_m`` [m], ``srv_y_m`` [m], ``srv_z_m`` [m], ``prominence_m`` [m],
         ``err_xz_m`` [m], ``err_reflected_z_m`` [m], ``tick_ms`` [ms], ``frame``.
         Proveniencia: malla 16x16 evaluada con ``SurfaceY`` y ``sea_b = (y <= 1.0)`` en el
         servidor (centroide de ``M_srv`` con ``y >= y_max - 0.5`` en ``relief_peak`` o
         punto medio ``k* - 0.5`` en ``coast_ns``/``coast_ew``).
       - ``read.ncol``: ``["sx_m","sz_m","y_m","sea_b"]`` (``rows == 2`` muestras de
         auditoria que deben pertenecer a las 256 muestras crudas del parche).
     * ``map_place_ground``:
       - ``args``: ``sk=["point_id","class_id"]``, ``nk=["req_x_m","req_z_m"]`` [m].
       - ``read.sk``: ``point_id``, ``decision_id`` (``"placed"``/``"rejected"``),
         ``reject_reason_id``, ``hit_class_id`` (``g_Game.ObjectGetType(hitObj, ...)``),
         ``obs_class_id`` (``g_Game.ObjectGetType(obj, ...)``).
       - ``read.nk``: ``req_x_m`` [m], ``req_z_m`` [m],
         ``terrain_y_m`` (``g_Game.SurfaceY`` [m]),
         ``road_y_m`` (``g_Game.SurfaceRoadY`` [m]),
         ``ray_hit_b`` (0/1 de ``RaycastRVProxy`` / ``RayCastBullet``),
         ``hit_y_m`` [m], ``seq_pre_n`` y ``seq_post_n`` (contador monotonico
         ``m_SpawnSeqN`` de ``SpawnTrackedObject``), ``ent_id_n`` (``obj.GetID()``,
         admite ``0``), ``obs_x_m``/``obs_y_m``/``obs_z_m`` (``obj.GetPosition()`` [m]),
         ``bbox_min_y_m``/``bbox_max_y_m`` (``obj.ClippingInfo`` [m]),
         ``obs_surf_y_m`` (``g_Game.SurfaceY(obs_x_m, obs_z_m)`` [m]),
         ``pre_count_n``/``post_count_n`` (``g_Game.GetObjectsAtPosition``),
         ``tick_ms`` [ms], ``frame``.

2. ``samples/scenario.jsonl`` — pasos ejecutados por el runner:
   Cada fila contiene ``step`` (``"world_and_relief_read"``, ``"calibrate_C1_C3"``,
   ``"verify_and_place_V1_V3"``, ``"place_ground_P_GROUND"``, ``"neg_inverted_axis"``,
   ``"neg_out_of_map"``, ``"neg_bridge"``, ``"neg_roof"``), ``op_ids`` (lista de
   identificadores opacos enlazados a ``bridge.jsonl``), ``t_start_h_ms``,
   ``t_end_h_ms`` y ``elapsed_h_ms`` en el reloj monotonico del arnes (``h_ms``).

3. ``samples/chernarus_local.png`` — imagen PNG local en escala de grises de 8 bits
   (``width_px = 4096``, ``height_px = 4096``, ``bit_depth = 8``, ``color_type = 0``).

4. ``samples/map_provenance.json`` — manifiesto ``dsbx.map.provenance.v4`` con
   hashes SHA-256 de imagen, fixture y captura certificadora, ``source_kind``,
   ``crs == "CRS.Simple"``, ``tile_urls == []``, ``external_domains == []``,
   ``grid_op_ids`` y ``patch_op_ids``.

5. ``samples/s_mapa_puntos.json`` — copia local de la fixture ``dsbx.map.fixture.v4``
   con ``calibration_points`` (``C1..C3``), ``verification_points`` (``V1..V3``),
   ``placement_points`` (``P_GROUND``, ``P_OUT``, ``P_BRIDGE``, ``P_ROOF``) y
   ``accreditation``.

6. ``samples/s_mapa_certifying_capture.json`` — captura certificadora
   ``dsbx.map.certifying_capture.v4`` con ``certifying_git_head``,
   ``certifying_probe_stamp``, ``certifying_hello``, ``global_luma_range``,
   ``patches`` (256 muestras crudas y luminancias de ``C1..C3`` y ``V1..V3``),
   ``surfaces`` (mediciones de ``P_GROUND``, ``P_OUT``, ``P_BRIDGE``, ``P_ROOF``)
   y las ordenes y resultados certificadores conservados (N31).
"""

from __future__ import annotations

import binascii
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import zlib

import f03_common
import gate_core
import wire


SPIKE_ID = "S-mapa"
CHECK_IDS = (
    "MAP-01",
    "MAP-02",
    "MAP-03",
    "MAP-04",
    "MAP-05",
    "MAP-06",
    "MAP-07",
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
CAL_IDS = ("C1", "C2", "C3")
VER_IDS = ("V1", "V2", "V3")
PATCH_IDS = ("C1", "C2", "C3", "V1", "V2", "V3")
SURFACE_IDS = ("P_GROUND", "P_OUT", "P_BRIDGE", "P_ROOF")
# Rejilla del brief (§4.1 y §4.2): muestras cada 3,75 m, x = 3,75*u y
# z = 15360,0 - 3,75*v sobre un mundo de 15360,0 m.
GRID_STEP_M = 3.75
WORLD_SIZE_M = 15360.0
# Marea observada por el motor (``SurfaceGetSeaLevel()``): el brief (adenda del
# 24-nov) mide ``SurfaceGetSeaLevelMin()`` = 0,5 y ``SurfaceGetSeaLevelMax()`` =
# 1,0.  Fuera de ese rango la lectura no es la marea del mundo.
TIDE_MIN_M = 0.5
TIDE_MAX_M = 1.0
# Variacion maxima entre dos lecturas consecutivas de la misma parte.  En la
# partida del 28-nov (r13) las 320 lecturas de ``map_world_read`` van de
# 0,500004 a 0,999998 y el salto maximo entre ops consecutivas es 0,02515 m
# (sinusoide de amplitud 0,25 m y periodo ~12,5 s).  0,05 m es casi el doble de
# ese maximo entre ops ~0,2 s.  r14: el tope se normaliza por dt real
# ``tick_ms`` (``g_Game.GetTime()``): max(0,05 m, 0,2 m/s * dt_s).  0,2 m/s
# cubre la marea medida (~0,13 m/s = 0,25 m / (12,5/2) en el flanco).
TIDE_MAX_STEP_M = 0.05
TIDE_RATE_M_S = 0.2
# Clase contractual de la plantilla (§4.3, D5).  No basta con que la respuesta
# repita la clase pedida: el pedido y la observacion tienen que ser esta clase.
CONTRACT_CLASS = "Barrel_Green"
HEX_COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")
HEX_STAMP_RE = re.compile(r"^[0-9a-f]{16}$")
HEX_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
DERIVED_CAPTURE_KIND = "derived_from_ground_query"
DERIVED_SAMPLES_SHA = "ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9"
DERIVED_RUN_ID = "run_20261129T012637Z"
REJECTED_PART_HEAD_PREFIXES = ("279597c", "d9a7a45")
REJECTED_PROBE_STAMPS = frozenset({"f67e9a732c2d8367"})
REJECTED_PART_HEAD_FULL = "279597c4be224e7cea21113cdfc9c9920251b218"
BANNED_EXECUTION_PROBE_STAMPS = frozenset({"f041c0eddb6930af", "f67e9a732c2d8367"})
E9_Y_LE_CLASS_RE = re.compile(r"(?<![\w.])y\s*<=\s*DSBX_QA_SEA_CLASS_M(?!\s*[+\-*/.])")
FLOAT32_MAX = 3.4028234663852886e38
_C_PP_RE = re.compile(r"^\s*#\s*(if|ifdef|ifndef|else|elif|define)\b", re.M)
_C_FLOAT_LIT_RE = re.compile(
    r"^[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?[fF]?$"
)

# Fixture congelada del propio oraculo (acreditacion contra la fuente, no contra
# el hash que trae el paquete evaluado).  El evaluador la lee de su propio arbol;
# no abre ``qa/fixtures/`` de la parte, que sigue siendo solo ``samples/``.
FROZEN_FIXTURE_PATH = Path(__file__).resolve().parent / "fixtures" / "s_mapa_puntos.json"

# Ningun campo de la captura certificadora se re-sella en la corrida actual.
# HEAD, sello y hello.probe_ver historicos tienen que coincidir byte a byte con
# la fixture congelada.
_FROZEN_MUTABLE_PATHS = frozenset()

SAT_ARTIFACT_KEYS = (
    "pbo_source_sha256",
    "paa_tiles_sha256",
    "pal2pace_exe_sha256",
    "stitch_recipe_sha256",
)


def _is_finite_num(val: object) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    try:
        return math.isfinite(float(val))
    except (OverflowError, ValueError):
        return False


# Maximo entero exacto de binary32: (2-2^-23)*2^127 = 2^128 - 2^104.
FLOAT32_MAX_INT = (1 << 128) - (1 << 104)


def normalize_height(val: object) -> tuple[float | None, str | None]:
    """Altura canonica compartida (runner y evaluador).

    Python float (IEEE-754 binary64) finito que ademas cabe en el *rango*
    de binary32 (``struct.pack('<f', y)``). No sustituye el valor por el
    redondeo a mantissa float32: la clase de mar es ``y <= 1.0`` sobre este
    float64. ``1.00000001`` con ``sea_b=1`` no pasa.
    Los enteros JSON se comparan como enteros contra FLOAT32_MAX_INT antes
    de convertir a float (int(FLOAT32_MAX)+1 no debe redondear al maximo).
    """
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None, "missing"
    if isinstance(val, int):
        if abs(val) > FLOAT32_MAX_INT:
            return None, "height_outside_float32"
        y = float(val)
        if not math.isfinite(y):
            return None, "height_outside_float32"
        return y, None
    try:
        y = float(val)
    except (OverflowError, ValueError):
        return None, "height_outside_float32"
    if not math.isfinite(y):
        return None, "missing"
    if abs(y) > FLOAT32_MAX:
        return None, "height_outside_float32"
    return y, None


def _finite_float32(val: object) -> float | None:
    """float32 finito; None si no es numero finito o no cabe en IEEE-754 binary32."""
    y, err = normalize_height(val)
    if y is None:
        return None
    try:
        packed = struct.pack("<f", y)
    except (OverflowError, struct.error):
        return None
    return float(struct.unpack("<f", packed)[0])


def _exact_int(val: object) -> int | None:
    """Devuelve el entero exacto contenido en ``val`` o ``None`` si no lo es.

    N23/N26: los contadores (``_n``), booleanos (``_b``) y ``frame`` viajan como
    enteros exactos; un ``0.49`` no es valido aunque redondee a ``0``.
    """
    if not _is_finite_num(val):
        return None
    f = float(val)
    if f != math.floor(f):
        return None
    return int(f)


def _same_num(val: object, ref: float, tol: float) -> bool:
    return _is_finite_num(val) and abs(float(val) - float(ref)) <= tol


def _sea_tide_read_ok(val: object, fixture_level: float) -> bool:
    """La marea leida es un dato fisico plausible del motor.

    Acepta la marea observada en vez de exigir el nivel fijo de la fixture:
    ``SurfaceGetSeaLevel()`` recorre [0,5; 1,0] (``SurfaceGetSeaLevelMin()`` y
    ``Max()`` medidos, adenda del brief del 24-nov).  El 0,0 de la r7 ya no
    se admite: C2/V3 recertifican a 1,0.  NaN, infinito, negativos y el resto
    fuera de rango no pasan.  La coherencia entre lecturas la juzga
    ``_sea_tide_sequence_ok``.
    """
    if not _is_finite_num(val):
        return False
    tide = float(val)
    return TIDE_MIN_M <= tide <= TIDE_MAX_M


def _tide_step_cap_m(dt_s: float) -> float:
    """Tope de salto de marea para un intervalo ``dt_s`` (r14, C5).

    ``max(TIDE_MAX_STEP_M, TIDE_RATE_M_S * dt_s)``.  dt negativo o no finito
    devuelve NaN (la secuencia se rechaza; no hay suelo de 0,05 m).
    """
    if not math.isfinite(dt_s) or dt_s < 0.0:
        return float("nan")
    return max(TIDE_MAX_STEP_M, TIDE_RATE_M_S * float(dt_s))


def _sea_tide_sequence_ok(
    readings: list[object],
    fixture_level: float,
    ticks_ms: list[object] | None = None,
) -> bool:
    """La marea de una parte es una sola trayectoria continua y plausible.

    Cada lectura tiene que caer en el rango fisico [0,5; 1,0].  El salto entre
    lecturas consecutivas no puede superar ``_tide_step_cap_m(dt)``, con ``dt``
    tomado de ``tick_ms`` de las mismas ops (tiempo de motor ``g_Game.GetTime()``).
    Sin ticks se aplica 0,05 m (ops ~0,2 s).  Un salto por encima del tope no es
    la misma marea y no puede sostener la geometria: INCONCLUSO, nunca FALLA.
    """
    if ticks_ms is not None and len(ticks_ms) != len(readings):
        return False
    ordered: list[tuple[float | None, object]] = []
    if ticks_ms is not None:
        ticks_f: list[float] = []
        for tval in ticks_ms:
            if not _is_finite_num(tval):
                return False
            ticks_f.append(float(tval))
        for i in range(1, len(ticks_f)):
            if ticks_f[i] < ticks_f[i - 1]:
                return False
        order = sorted(range(len(readings)), key=lambda i: ticks_f[i])
        ordered = [(ticks_f[i], readings[i]) for i in order]
    else:
        ordered = [(None, val) for val in readings]
    prev: float | None = None
    prev_tick: float | None = None
    for tick, val in ordered:
        if not _sea_tide_read_ok(val, fixture_level):
            return False
        tide = float(val)
        if prev is not None:
            if tick is not None and prev_tick is not None:
                cap = _tide_step_cap_m((tick - prev_tick) / 1000.0)
                if not math.isfinite(cap) or abs(tide - prev) > cap:
                    return False
            else:
                if abs(tide - prev) > TIDE_MAX_STEP_M:
                    return False
        prev = tide
        prev_tick = tick
    return True


def _sea_class_exact(y_m: float, sea_b: float, level: float) -> bool:
    """``sea_b`` es exactamente 1 si ``y <= L`` y 0 si no (enmienda del mar)."""
    if sea_b == 1.0:
        return y_m <= float(level)
    if sea_b == 0.0:
        return y_m > float(level)
    return False


def _strip_c_comments(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if i + 1 < n and text[i : i + 2] == "//":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if i + 1 < n and text[i : i + 2] == "/*":
            i += 2
            while i + 1 < n and text[i : i + 2] != "*/":
                i += 1
            i = min(n, i + 2)
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _strip_c_strings(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in ("'", '"'):
            q = ch
            i += 1
            while i < n and text[i] != q:
                if text[i] == "\\":
                    i += 2
                    continue
                i += 1
            i += 1
            out.append('""')
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _c_compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _parse_c_float_lit(raw: str) -> float | None:
    s = raw.strip()
    if not _C_FLOAT_LIT_RE.match(s):
        return None
    if s[-1:] in "fF":
        s = s[:-1]
    try:
        return float(s)
    except ValueError:
        return None


def _seab_body_ok(body: str) -> bool:
    compact = _c_compact(_strip_c_strings(body))
    if compact in (
        "returny<=DSBX_QA_SEA_CLASS_M;",
        "return(y<=DSBX_QA_SEA_CLASS_M);",
    ):
        return True
    m = re.fullmatch(
        r"if\(y<=DSBX_QA_SEA_CLASS_M\)\{return([^;]+);\}return([^;]+);",
        compact,
    )
    if not m:
        return False
    t_lit = _parse_c_float_lit(m.group(1))
    f_lit = _parse_c_float_lit(m.group(2))
    return t_lit == 1.0 and f_lit == 0.0


def _extract_c_func_body(text: str, sig_re: str) -> str | None:
    m = re.search(sig_re, text)
    if not m:
        return None
    i = m.end()
    while i < len(text) and text[i] != "{":
        i += 1
    if i >= len(text):
        return None
    i += 1
    start = i
    depth = 1
    while i < len(text) and depth:
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
        i += 1
    if depth != 0:
        return None
    return text[start : i - 1]


def _probe_e9_source(text: str) -> bool:
    """E9 sobre codigo activo: sin comentarios/cadenas/cpp condicional."""
    if not text:
        return False
    active = _strip_c_comments(text)
    code = _strip_c_strings(active)
    if _C_PP_RE.search(active):
        return False
    if "SurfaceIsSea" in code:
        return False
    defs = list(
        re.finditer(
            r"static\s+const\s+float\s+DSBX_QA_SEA_CLASS_M\s*=\s*([^;]+);",
            active,
        )
    )
    if len(defs) != 1:
        return False
    lit = _parse_c_float_lit(defs[0].group(1))
    if lit != 1.0:
        return False
    for tok in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", code):
        if tok != "DSBX_QA_SEA_CLASS_M" and "DSBX_QA_SEA_CLASS_M" in tok:
            return False
    if len(re.findall(r"\bfloat\s+SeaB\s*\(", active)) != 1:
        return False
    if len(re.findall(r"\bbool\s+Handles\s*\(", active)) != 1:
        return False
    seab = _extract_c_func_body(active, r"float\s+SeaB\s*\(\s*float\s+y\s*\)")
    if seab is None or not _seab_body_ok(seab):
        return False
    handles = _extract_c_func_body(
        active,
        r"(?:override\s+)?bool\s+Handles\s*\(\s*string\s+verb\s*,\s*string\s+role\s*\)",
    )
    if handles is None:
        return False
    if re.search(r'role\s*==\s*"client"', handles) and not re.search(
        r'role\s*(?:==|!=)\s*"server"', handles
    ):
        return False
    for verb in ("map_world_read", "map_feature_locate", "map_place_ground"):
        if not re.search(rf'verb\s*==\s*"{verb}"', handles):
            return False
    h_comp = _c_compact(handles)
    if not re.search(
        r'verb=="map_world_read".*returntrue',
        h_comp,
    ):
        return False
    return True


def _probe_e9_at_commit(git_head: str, repo_root: Path) -> bool:
    """True si la sonda en ``git_head`` clasifica mar con y<=1,0 (E9)."""
    paths = (
        "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c",
        "qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c",
    )
    text = None
    for rel in paths:
        show = subprocess.run(
            ["git", "show", f"{git_head}:{rel}"],
            cwd=str(repo_root),
            capture_output=True,
            check=False,
        )
        if show.returncode == 0 and show.stdout:
            try:
                text = show.stdout.decode("utf-8")
            except UnicodeDecodeError:
                text = show.stdout.decode("latin-1")
            break
    if not text:
        return False
    return _probe_e9_source(text)


def _load_frozen_fixture() -> dict | None:
    try:
        data = json.loads(FROZEN_FIXTURE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _frozen_mismatches(got: object, exp: object, path: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    """Lista de rutas donde ``got`` no coincide con la fixture congelada.

    Se toleran solo los campos de ``_FROZEN_MUTABLE_PATHS`` (vacio: la captura
    certificadora no se re-sella).  Todo lo demas (HEAD/sello/hello historicos,
    puntos, ventanas, muestras, luminancias, superficies y banderas de
    acreditacion) queda congelado: el implementador no puede autoacreditar su
    copia en ``samples/``.
    """
    if path in _FROZEN_MUTABLE_PATHS:
        return []
    if isinstance(exp, dict):
        if not isinstance(got, dict):
            return [path]
        bad: list[tuple[str, ...]] = []
        for key in sorted(set(exp.keys()) | set(got.keys())):
            if key not in exp or key not in got:
                bad.append(path + (key,))
            else:
                bad.extend(_frozen_mismatches(got[key], exp[key], path + (key,)))
        return bad
    if isinstance(exp, list):
        if not isinstance(got, list) or len(got) != len(exp):
            return [path]
        bad = []
        for idx, (g_item, e_item) in enumerate(zip(got, exp)):
            bad.extend(_frozen_mismatches(g_item, e_item, path + (str(idx),)))
        return bad
    if isinstance(exp, bool) or isinstance(got, bool):
        return [] if got == exp else [path]
    if isinstance(exp, (int, float)) and isinstance(got, (int, float)):
        return [] if float(got) == float(exp) else [path]
    return [] if got == exp else [path]


def _roi_rect_overlap(a: object, b: object) -> bool:
    if not (isinstance(a, (list, tuple)) and len(a) == 4 and isinstance(b, (list, tuple)) and len(b) == 4):
        return True
    au0, av0, au1, av1 = (float(a[0]), float(a[1]), float(a[2]), float(a[3]))
    bu0, bv0, bu1, bv1 = (float(b[0]), float(b[1]), float(b[2]), float(b[3]))
    return not (au1 < bu0 or bu1 < au0 or av1 < bv0 or bv1 < av0)


def _verify_sat_source(
    provenance: dict,
    accred: dict,
    samples_dir: Path,
) -> str | None:
    """Acredita la Via A por ficheros y referencia, no por etiqueta.

    El manifiesto declara ``source_kind = "dayz_tools_sat"``; para que valga, cada
    hash declarado tiene que corresponder a un fichero realmente presente en
    ``samples/`` (via ``<clave>_relpath``) y la imagen de referencia tiene que ser
    un PNG con el SHA-256 declarado.  Si falta cualquier pieza, el resultado es
    ``unaccredited_sat_source``.
    """
    if accred.get("sat_accredited") is not True:
        return "unaccredited_sat_source"

    ref_sha = accred.get("sat_reference_image_sha256")
    ref_rel = accred.get("sat_reference_image_relpath")
    if not isinstance(ref_sha, str) or not HEX_SHA256_RE.match(ref_sha):
        return "unaccredited_sat_source"
    if not isinstance(ref_rel, str) or not ref_rel:
        return "unaccredited_sat_source"

    root = samples_dir.resolve()
    ref_path = (samples_dir / ref_rel).resolve()
    if not ref_path.is_file() or root not in ref_path.parents:
        return "unaccredited_sat_source"
    try:
        raw = ref_path.read_bytes()
    except OSError:
        return "unaccredited_sat_source"
    if raw[:8] != PNG_SIGNATURE:
        return "unaccredited_sat_source"
    if hashlib.sha256(raw).hexdigest() != ref_sha:
        return "unaccredited_sat_source"

    for key in SAT_ARTIFACT_KEYS:
        decl_sha = accred.get(key)
        decl_rel = accred.get(key.replace("_sha256", "_relpath"))
        if not isinstance(decl_sha, str) or not HEX_SHA256_RE.match(decl_sha):
            return "unaccredited_sat_source"
        if not isinstance(decl_rel, str) or not decl_rel:
            return "unaccredited_sat_source"
        art_path = (samples_dir / decl_rel).resolve()
        if not art_path.is_file() or root not in art_path.parents:
            return "unaccredited_sat_source"
        try:
            art = art_path.read_bytes()
        except OSError:
            return "unaccredited_sat_source"
        if hashlib.sha256(art).hexdigest() != decl_sha:
            return "unaccredited_sat_source"

    # La imagen declarada por procedencia tiene que ser la misma referencia.
    if provenance.get("sat_reference_image_sha256") not in (None, ref_sha):
        return "unaccredited_sat_source"
    return None


def relief_luma_range(land_heights):
    """min/max de tierra (sea_b == 0) de las 2560 muestras de ESTA partida.

    El rango r7 de la captura certificadora no entra aqui. Si T esta vacio
    o el ancho es < 1,0 m, (None, ``degenerate_relief_range``).
    """
    if not land_heights:
        return None, "degenerate_relief_range"
    ys = []
    for y in land_heights:
        if not _is_finite_num(y):
            return None, "degenerate_relief_range"
        ys.append(float(y))
    if not ys:
        return None, "degenerate_relief_range"
    y_min_m = min(ys)
    y_max_m = max(ys)
    if y_max_m - y_min_m < 1.0:
        return None, "degenerate_relief_range"
    return (y_min_m, y_max_m), None


def quantize_luma(y_m: float, sea_b: float, y_min_m: float, y_max_m: float) -> int:
    """Convierte (y_m, sea_b) en luminancia 0..255 segun §4.1(2)."""
    if sea_b == 1.0:
        return 0
    span = y_max_m - y_min_m
    if span <= 0.0:
        return 1
    scaled = 1.0 + 254.0 * (y_m - y_min_m) / span
    val = int(math.floor(scaled + 0.5))
    return min(255, max(1, val))


def detect_image_feature(
    img_or_patch: list[list[int]] | list[int] | bytes,
    roi_px: list[int] | tuple[int, int, int, int],
    feature_kind: str,
) -> tuple[float, float] | None:
    """Detector de rasgo sobre submatriz 16x16 de luminancia (§4.2(1))."""
    if not isinstance(roi_px, (list, tuple)) or len(roi_px) != 4:
        return None
    u0, v0, u1, v1 = (int(roi_px[0]), int(roi_px[1]), int(roi_px[2]), int(roi_px[3]))
    if u1 - u0 != 15 or v1 - v0 != 15 or u0 < 0 or v0 < 0:
        return None

    patch: list[list[int]] = []
    if isinstance(img_or_patch, (bytes, bytearray)):
        if len(img_or_patch) != 256:
            return None
        for r in range(16):
            patch.append([int(img_or_patch[r * 16 + c]) for c in range(16)])
    elif isinstance(img_or_patch, list) and len(img_or_patch) == 256 and all(isinstance(x, int) for x in img_or_patch):
        for r in range(16):
            patch.append([int(img_or_patch[r * 16 + c]) for c in range(16)])
    elif isinstance(img_or_patch, list) and len(img_or_patch) == 16 and all(
        isinstance(row, (list, bytes, bytearray)) and len(row) == 16 for row in img_or_patch
    ):
        for r in range(16):
            patch.append([int(img_or_patch[r][c]) for c in range(16)])
    elif isinstance(img_or_patch, list) and len(img_or_patch) > v1:
        for r in range(16):
            row_src = img_or_patch[v0 + r]
            if not isinstance(row_src, (list, bytes, bytearray)) or len(row_src) <= u1:
                return None
            patch.append([int(row_src[u0 + c]) for c in range(16)])
    else:
        return None

    if feature_kind == "relief_peak":
        min_p = min(patch[r][c] for r in range(16) for c in range(16))
        if min_p < 1:
            return None
        i_max = max(patch[r][c] for r in range(16) for c in range(16))
        i_border = max(
            patch[r][c]
            for r in range(16)
            for c in range(16)
            if r in (0, 15) or c in (0, 15)
        )
        if i_max - i_border < 4:
            return None
        m_px = [
            (r, c)
            for r in range(1, 15)
            for c in range(1, 15)
            if patch[r][c] >= i_max - 1
        ]
        if not (1 <= len(m_px) <= 9):
            return None
        c_bar = sum(c for _, c in m_px) / float(len(m_px))
        r_bar = sum(r for r, _ in m_px) / float(len(m_px))
        return (float(u0) + c_bar, float(v0) + r_bar)

    if feature_kind in ("coast_ns", "coast_ew"):
        if feature_kind == "coast_ns":
            seq = [patch[k][8] for k in range(16)]
        else:
            seq = [patch[8][k] for k in range(16)]
        candidates = [
            k_star
            for k_star in range(3, 14)
            if all(seq[k] >= 1 for k in range(0, k_star))
            and all(seq[k] == 0 for k in range(k_star, 16))
        ]
        if len(candidates) != 1:
            return None
        k_star = candidates[0]
        if feature_kind == "coast_ns":
            return (float(u0) + 8.0, float(v0) + float(k_star) - 0.5)
        return (float(u0) + float(k_star) - 0.5, float(v0) + 8.0)

    return None


def locate_world_feature_from_patch(
    samples_256: list[tuple[float, float]] | list[list[float]],
    world_roi_m: list[float] | tuple[float, float, float, float],
    feature_kind: str,
    sea_level_m: float = 1.0,
) -> dict[str, object] | None:
    """Reconstruye el rasgo fisico en coordenadas del mundo desde las 256 muestras (§4.2(1), N30)."""
    if not isinstance(samples_256, list) or len(samples_256) != 256:
        return None
    if not isinstance(world_roi_m, (list, tuple)) or len(world_roi_m) != 4:
        return None
    x_min, z_min, x_max, z_max = (
        float(world_roi_m[0]),
        float(world_roi_m[1]),
        float(world_roi_m[2]),
        float(world_roi_m[3]),
    )
    if abs((x_max - x_min) - 56.25) > 1e-3 or abs((z_max - z_min) - 56.25) > 1e-3:
        return None

    grid: list[list[tuple[float, float]]] = []
    for r in range(16):
        row_items: list[tuple[float, float]] = []
        for c in range(16):
            cell = samples_256[r * 16 + c]
            if not isinstance(cell, (list, tuple)) or len(cell) != 2:
                return None
            y_val, sea_val = cell[0], cell[1]
            y_f, y_err = normalize_height(y_val)
            if y_f is None or y_err is not None or not _is_finite_num(sea_val):
                return None
            sea_f = float(sea_val)
            if sea_f not in (0.0, 1.0):
                return None
            if y_f <= sea_level_m and sea_f != 1.0:
                return None
            row_items.append((y_f, sea_f))
        grid.append(row_items)

    if feature_kind == "relief_peak":
        if any(grid[r][c][1] != 0.0 for r in range(16) for c in range(16)):
            return None
        y_max = max(grid[r][c][0] for r in range(16) for c in range(16))
        border_cells = [
            (r, c, grid[r][c][0])
            for r in range(16)
            for c in range(16)
            if r in (0, 15) or c in (0, 15)
        ]
        y_border = max(val for _, _, val in border_cells)
        prominence_m = y_max - y_border
        if prominence_m < 5.0:
            return None
        m_srv = [
            (r, c)
            for r in range(1, 15)
            for c in range(1, 15)
            if grid[r][c][0] >= y_max - 0.5
        ]
        if not (1 <= len(m_srv) <= 9):
            return None
        srv_x_m = sum(x_min + 3.75 * float(c) for _, c in m_srv) / float(len(m_srv))
        srv_z_m = sum(z_max - 3.75 * float(r) for r, _ in m_srv) / float(len(m_srv))
        return {
            "srv_feature_found_b": 1.0,
            "srv_x_m": srv_x_m,
            "srv_y_m": y_max,
            "srv_z_m": srv_z_m,
            "prominence_m": prominence_m,
            "y_border_m": y_border,
            "m_srv": m_srv,
        }

    if feature_kind in ("coast_ns", "coast_ew"):
        if feature_kind == "coast_ns":
            line = [grid[k][8] for k in range(16)]
        else:
            line = [grid[8][k] for k in range(16)]
        candidates = [
            k_star
            for k_star in range(3, 14)
            if all(line[k][1] == 0.0 for k in range(0, k_star))
            and all(line[k][1] == 1.0 for k in range(k_star, 16))
        ]
        if len(candidates) != 1:
            return None
        k_star = candidates[0]
        y_land = line[k_star - 1][0]
        y_land_n, y_land_err = normalize_height(y_land)
        if y_land_n is None or y_land_err is not None:
            return None
        step_shore = float(y_land_n) - float(sea_level_m)
        if float(y_land_n) < float(sea_level_m) + 0.20:
            return None
        if feature_kind == "coast_ns":
            srv_x_m = x_min + 30.0
            srv_z_m = z_max - (float(k_star) - 0.5) * 3.75
            audit_0 = (srv_x_m, z_max - float(k_star - 1) * 3.75, y_land, 0.0)
            audit_1 = (srv_x_m, z_max - float(k_star) * 3.75, line[k_star][0], 1.0)
        else:
            srv_x_m = x_min + (float(k_star) - 0.5) * 3.75
            srv_z_m = z_max - 30.0
            audit_0 = (x_min + float(k_star - 1) * 3.75, srv_z_m, y_land, 0.0)
            audit_1 = (x_min + float(k_star) * 3.75, srv_z_m, line[k_star][0], 1.0)
        return {
            "srv_feature_found_b": 1.0,
            "srv_x_m": srv_x_m,
            "srv_y_m": y_land,
            "srv_z_m": srv_z_m,
            "prominence_m": step_shore,
            "k_star": k_star,
            "audit_pair": (audit_0, audit_1),
        }

    return None


def interpolate_patch_surface(
    samples_256: list[tuple[float, float]] | list[list[float]],
    roi_px: list[int] | tuple[int, int, int, int],
    x_m: float,
    z_m: float,
) -> float | None:
    """Superficie esperada en ``(x_m, z_m)`` interpolada desde las 256 muestras certificadas.

    Rejilla del brief (§4.1 y §4.2): las muestras del parche estan en
    ``x = GRID_STEP_M * u`` y ``z = WORLD_SIZE_M - GRID_STEP_M * v`` con
    ``u = roi_px[0] + c`` y ``v = roi_px[1] + r`` para ``r, c`` en ``0..15``.
    La interpolacion es bilineal entre las cuatro muestras vecinas, con pesos
    ``(1-fx)(1-fy)``, ``fx(1-fy)``, ``(1-fx)fy`` y ``fx*fy`` donde ``fx``/``fy``
    son las fracciones de celda de la posicion pedida.  Es determinista y no
    usa la altura del lado de tierra del escalon: en una costa, el punto medio
    entre la ultima muestra de tierra y la primera de mar interpola entre ambas
    alturas (p.ej. 3,0 m para un escalon de 0,0/6,0 m), que es lo que mide
    ``SurfaceY`` en el motor.

    Devuelve ``None`` si la posicion cae fuera de la rejilla del parche o si
    alguna muestra no es un par finito; MAP-03 lo trata como fallo cerrado.
    """
    if not isinstance(samples_256, list) or len(samples_256) != 256:
        return None
    if not isinstance(roi_px, (list, tuple)) or len(roi_px) != 4:
        return None
    if not (_is_finite_num(x_m) and _is_finite_num(z_m)):
        return None
    u = float(x_m) / GRID_STEP_M
    v = (WORLD_SIZE_M - float(z_m)) / GRID_STEP_M
    cu = u - float(roi_px[0])
    cv = v - float(roi_px[1])
    if cu < 0.0 or cu > 15.0 or cv < 0.0 or cv > 15.0:
        return None
    c0 = min(int(math.floor(cu)), 15)
    r0 = min(int(math.floor(cv)), 15)
    c1 = c0 + 1 if c0 < 15 else 15
    r1 = r0 + 1 if r0 < 15 else 15
    fx = cu - float(c0)
    fy = cv - float(r0)
    corners = ((r0, c0), (r0, c1), (r1, c0), (r1, c1))
    vals: dict[tuple[int, int], float] = {}
    for rr, cc in corners:
        cell = samples_256[rr * 16 + cc]
        if not isinstance(cell, (list, tuple)) or len(cell) != 2:
            return None
        if not (_is_finite_num(cell[0]) and _is_finite_num(cell[1])):
            return None
        vals[(rr, cc)] = float(cell[0])
    return (
        vals[(r0, c0)] * (1.0 - fx) * (1.0 - fy)
        + vals[(r0, c1)] * fx * (1.0 - fy)
        + vals[(r1, c0)] * (1.0 - fx) * fy
        + vals[(r1, c1)] * fx * fy
    )


def _patch_cell(
    samples_256: list[tuple[float, float]] | list[list[float]],
    roi_px: list[int] | tuple[int, int, int, int],
    x_m: float,
    z_m: float,
) -> tuple[float, float, float, float, float, float] | None:
    """Devuelve ``(a, b, c, d, fx, fy)`` de la celda que contiene ``(x_m, z_m)``."""
    if not isinstance(samples_256, list) or len(samples_256) != 256:
        return None
    if not isinstance(roi_px, (list, tuple)) or len(roi_px) != 4:
        return None
    if not (_is_finite_num(x_m) and _is_finite_num(z_m)):
        return None
    u = float(x_m) / GRID_STEP_M
    v = (WORLD_SIZE_M - float(z_m)) / GRID_STEP_M
    cu = u - float(roi_px[0])
    cv = v - float(roi_px[1])
    if cu < 0.0 or cu > 15.0 or cv < 0.0 or cv > 15.0:
        return None
    c0 = min(int(math.floor(cu)), 15)
    r0 = min(int(math.floor(cv)), 15)
    c1 = c0 + 1 if c0 < 15 else 15
    r1 = r0 + 1 if r0 < 15 else 15
    fx = cu - float(c0)
    fy = cv - float(r0)
    corners = ((r0, c0), (r0, c1), (r1, c0), (r1, c1))
    vals: dict[tuple[int, int], float] = {}
    for rr, cc in corners:
        cell = samples_256[rr * 16 + cc]
        if not isinstance(cell, (list, tuple)) or len(cell) != 2:
            return None
        if not (_is_finite_num(cell[0]) and _is_finite_num(cell[1])):
            return None
        vals[(rr, cc)] = float(cell[0])
    return (
        vals[(r0, c0)],
        vals[(r0, c1)],
        vals[(r1, c0)],
        vals[(r1, c1)],
        fx,
        fy,
    )


def triangulation_surface_bounds(
    samples_256: list[tuple[float, float]] | list[list[float]],
    roi_px: list[int] | tuple[int, int, int, int],
    x_m: float,
    z_m: float,
) -> tuple[float, float] | None:
    """Las dos superficies trianguladas posibles de la celda en ``(x_m, z_m)``.

    El motor no tiene por que interpolar bilinealmente: puede triangular la
    celda por cualquiera de sus dos diagonales.  El intervalo de superficies
    plausibles es ``[min(T_ad, T_bc), max(T_ad, T_bc)]``; la incertidumbre de
    la interpolacion es su anchura.  No se anade cuantizacion de posicion: por
    N29 las alturas y la colocacion viajan como el ``float`` que lee la sonda.
    """
    cell = _patch_cell(samples_256, roi_px, x_m, z_m)
    if cell is None:
        return None
    a, b, c, d, fx, fy = cell
    if fx >= fy:
        t_ad = a + (b - a) * fx + (d - b) * fy
    else:
        t_ad = a + (c - a) * fy + (d - c) * fx
    if fx + fy <= 1.0:
        t_bc = a + (b - a) * fx + (c - a) * fy
    else:
        t_bc = d + (c - d) * (1.0 - fx) + (b - d) * (1.0 - fy)
    return (t_ad, t_bc)


def accredited_patch_surface(
    samples_256: list[tuple[float, float]] | list[list[float]],
    roi_px: list[int] | tuple[int, int, int, int],
    x_m: float,
    z_m: float,
    diagonal: str = "a-d",
) -> float | None:
    """Superficie de la triangulacion acreditada en ``(x_m, z_m)``, sin intervalo.

    La r7 acredita la diagonal ``a-d`` en todos los parches (enmienda del
    orquestador, §5 de ``REGLA_SELECCION_r7.md``): la superficie independiente
    del motor es esta interpolacion y el contacto es un valor, no un intervalo.
    """
    cell = _patch_cell(samples_256, roi_px, x_m, z_m)
    if cell is None:
        return None
    a, b, c, d, fx, fy = cell
    if diagonal == "b-c":
        if fx + fy <= 1.0:
            return a + (b - a) * fx + (c - a) * fy
        return d + (c - d) * (1.0 - fx) + (b - d) * (1.0 - fy)
    if fx >= fy:
        return a + (b - a) * fx + (d - b) * fy
    return a + (c - a) * fy + (d - c) * fx


def patch_surface_witness(
    samples_256: list[tuple[float, float]] | list[list[float]],
    roi_px: list[int] | tuple[int, int, int, int],
    x_m: float,
    z_m: float,
) -> tuple[float, float] | None:
    """Superficie interpolada en ``(x_m, z_m)`` y cota del error de modelo.

    Devuelve ``(valor, eps)`` donde ``eps`` es la anchura del intervalo de las
    dos triangulaciones posibles de la celda certificada.  El bilineal se usa
    como estimacion central; la anchura acota lo que puede separarse de el una
    triangulacion del motor.  No incluye cuantizacion de posicion (N29).
    """
    value = interpolate_patch_surface(samples_256, roi_px, x_m, z_m)
    if value is None:
        return None
    bounds = triangulation_surface_bounds(samples_256, roi_px, x_m, z_m)
    if bounds is None:
        return None
    t_ad, t_bc = bounds
    return (value, abs(t_ad - t_bc))


def local_ground_slope(
    grid_samples: dict[tuple[int, int], tuple[float, float]],
    x_m: float,
    z_m: float,
) -> float:
    """Cota local de pendiente a partir de las muestras certificadas de 480 m.

    La rejilla global del brief tiene paso de 480 m: ``x = 480 * c`` y
    ``z = 15360 - 480 * r``.  Se toma la mayor diferencia entre las cuatro
    muestras de la celda que contiene el punto, dividida por el paso.  Si la
    celda no esta completa, se usa la mayor diferencia disponible; sin datos,
    la pendiente es 0 (no se supone un ``g = 1``).
    """
    if not isinstance(grid_samples, dict) or not grid_samples:
        return 0.0
    if not (_is_finite_num(x_m) and _is_finite_num(z_m)):
        return 0.0
    c = float(x_m) / 480.0
    r = (WORLD_SIZE_M - float(z_m)) / 480.0
    c0 = int(math.floor(c))
    r0 = int(math.floor(r))
    vals: list[float] = []
    for rr in (r0, r0 + 1):
        for cc in (c0, c0 + 1):
            cell = grid_samples.get((rr, cc))
            if cell is not None and _is_finite_num(cell[0]):
                vals.append(float(cell[0]))
    if len(vals) < 2:
        return 0.0
    return (max(vals) - min(vals)) / 480.0


def det_2d(
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
) -> float:
    """Determinante 2D (doble del area signada) de tres puntos."""
    return (p2[0] - p1[0]) * (p3[1] - p1[1]) - (p3[0] - p1[0]) * (p2[1] - p1[1])


def solve_affine_2d(
    px_pts: list[tuple[float, float]],
    world_pts: list[tuple[float, float]],
) -> tuple[list[list[float]], list[float]] | None:
    """Resuelve [x, z]^T = A [u, v]^T + b sobre 3 puntos no colineales."""
    if len(px_pts) != 3 or len(world_pts) != 3:
        return None
    (u1, v1), (u2, v2), (u3, v3) = px_pts
    (x1, z1), (x2, z2), (x3, z3) = world_pts
    delta = det_2d((u1, v1), (u2, v2), (u3, v3))
    if abs(delta) < 1e-6:
        return None
    du2, dv2 = u2 - u1, v2 - v1
    du3, dv3 = u3 - u1, v3 - v1
    dx2, dz2 = x2 - x1, z2 - z1
    dx3, dz3 = x3 - x1, z3 - z1

    a11 = (dx2 * dv3 - dx3 * dv2) / delta
    a12 = (du2 * dx3 - du3 * dx2) / delta
    b_x = x1 - a11 * u1 - a12 * v1

    a21 = (dz2 * dv3 - dz3 * dv2) / delta
    a22 = (du2 * dz3 - du3 * dz2) / delta
    b_z = z1 - a21 * u1 - a22 * v1
    return ([[a11, a12], [a21, a22]], [b_x, b_z])


def apply_affine_2d(
    a_mat: list[list[float]],
    b_vec: list[float],
    u_px: float,
    v_px: float,
) -> tuple[float, float]:
    return (
        a_mat[0][0] * u_px + a_mat[0][1] * v_px + b_vec[0],
        a_mat[1][0] * u_px + a_mat[1][1] * v_px + b_vec[1],
    )


def invert_vertical_affine(
    a_mat: list[list[float]],
    b_vec: list[float],
    height_px: float = 4096.0,
) -> tuple[list[list[float]], list[float]]:
    """Construye T_inv(u, v) = T_ok(u, H - v) segun §4.2(3)."""
    a11, a12 = a_mat[0][0], a_mat[0][1]
    a21, a22 = a_mat[1][0], a_mat[1][1]
    bx, bz = b_vec[0], b_vec[1]
    return (
        [[a11, -a12], [a21, -a22]],
        [bx + a12 * height_px, bz + a22 * height_px],
    )


def _paeth_predictor(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_and_validate_png(
    png_path: Path,
    expected_w: int = 4096,
    expected_h: int = 4096,
) -> tuple[list[bytes] | None, str]:
    """Valida todos los chunks PNG, CRC32, IHDR, IDAT e IEND y desfiltra el raster 8-bit gris."""
    try:
        raw = png_path.read_bytes()
    except OSError:
        return (None, "png_unreadable")
    if len(raw) < 33 or raw[:8] != PNG_SIGNATURE:
        return (None, "invalid_png_signature")

    pos = 8
    seen_ihdr = False
    seen_iend = False
    idat_parts: list[bytes] = []
    width = 0
    height = 0

    while pos < len(raw):
        if pos + 8 > len(raw):
            return (None, "truncated_chunk_header")
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        pos += 8
        if pos + length + 4 > len(raw):
            return (None, "truncated_chunk_body")
        cdata = raw[pos : pos + length]
        crc_expected = struct.unpack(">I", raw[pos + length : pos + length + 4])[0]
        crc_actual = binascii.crc32(ctype + cdata) & 0xFFFFFFFF
        if crc_actual != crc_expected:
            return (None, "invalid_chunk_crc")
        pos += length + 4

        if not seen_ihdr:
            if ctype != b"IHDR" or length != 13:
                return (None, "missing_or_invalid_ihdr")
            width, height, bit_depth, color_type, comp_m, filt_m, interlace_m = struct.unpack(
                ">IIBBBBB", cdata
            )
            if (
                width != expected_w
                or height != expected_h
                or bit_depth != 8
                or color_type != 0
                or comp_m != 0
                or filt_m != 0
                or interlace_m != 0
            ):
                return (None, "ihdr_mismatch")
            seen_ihdr = True
        elif ctype == b"IHDR":
            return (None, "duplicate_ihdr")
        elif ctype == b"IDAT":
            if seen_iend:
                return (None, "chunk_after_iend")
            idat_parts.append(cdata)
        elif ctype == b"IEND":
            if length != 0 or pos != len(raw):
                return (None, "invalid_iend")
            seen_iend = True
        else:
            if seen_iend:
                return (None, "chunk_after_iend")

    if not seen_ihdr or not seen_iend or not idat_parts:
        return (None, "incomplete_png_stream")

    try:
        dobj = zlib.decompressobj()
        decompressed = dobj.decompress(b"".join(idat_parts)) + dobj.flush()
        if not dobj.eof:
            # MEN 10: un flujo zlib truncado puede dar la longitud esperada; se
            # exige que el flujo comprimido haya terminado de verdad.
            return (None, "idat_stream_not_terminated")
        if dobj.unused_data:
            return (None, "idat_trailing_garbage")
        if dobj.unconsumed_tail:
            return (None, "idat_trailing_garbage")
    except zlib.error:
        return (None, "idat_decompress_failed")

    stride = width + 1
    if len(decompressed) != height * stride:
        return (None, "idat_size_mismatch")

    rows_out: list[bytes] = []
    prev_row = bytearray(width)
    for r in range(height):
        row_start = r * stride
        ftype = decompressed[row_start]
        scan = decompressed[row_start + 1 : row_start + stride]
        if ftype == 0:
            cur = bytearray(scan)
        elif ftype == 1:
            cur = bytearray(width)
            left = 0
            for c in range(width):
                left = (scan[c] + left) & 0xFF
                cur[c] = left
        elif ftype == 2:
            cur = bytearray((scan[c] + prev_row[c]) & 0xFF for c in range(width))
        elif ftype == 3:
            cur = bytearray(width)
            left = 0
            for c in range(width):
                left = (scan[c] + ((left + prev_row[c]) >> 1)) & 0xFF
                cur[c] = left
        elif ftype == 4:
            cur = bytearray(width)
            left = 0
            up_left = 0
            for c in range(width):
                up = prev_row[c]
                pred = _paeth_predictor(left, up, up_left)
                val = (scan[c] + pred) & 0xFF
                cur[c] = val
                left = val
                up_left = up
        else:
            return (None, f"unsupported_png_filter:{ftype}")
        rows_out.append(bytes(cur))
        prev_row = cur

    return (rows_out, "ok")


def _inconclusive(reason: str, metrics: dict[str, object] | None = None) -> dict:
    checks = [{"id": cid, "status": "missing", "detail": reason} for cid in CHECK_IDS]
    return gate_core.make_verdict(
        SPIKE_ID,
        2,
        checks=checks,
        metrics=metrics or {},
        reasons=[reason],
    )


# BLOQ 4: una atribucion incompatible o un duplicado ambiguo es FALLA; solo una
# operacion que falta de verdad (sin enq/poll/result) queda como missing.
_ATTRIBUTION_ERROR_PREFIXES = (
    "op_not_from_server_instance:",
    "ambiguous_operation:",
    "poll_not_from_server_instance:",
    "result_not_from_server_instance:",
    "result_op_id_mismatch:",
    "missing_op_clock:",
    "missing_poll_clock:",
    "poll_before_enq:",
    "poll_after_result:",
    "result_before_enq:",
    "poll_instance_mismatch:",
    "result_instance_mismatch:",
)


def _attribution_failure(reason: str, metrics: dict[str, object] | None = None) -> dict:
    checks = [{"id": cid, "status": "fail", "detail": reason} for cid in CHECK_IDS]
    return gate_core.make_verdict(
        SPIKE_ID,
        1,
        checks=checks,
        metrics=metrics or {},
        reasons=[reason],
    )


def _step_failure(reason: str, metrics: dict[str, object] | None = None) -> dict:
    """FALLA (exit 1) por contabilidad de pasos: paso extra u orden fuera de su paso.

    El encargo r6/r7 pide ``fail``, no ``2 INCONCLUSO``: la evidencia esta
    completa y el defecto es del runner, no una carencia de datos.
    """
    checks = [{"id": cid, "status": "fail", "detail": reason} for cid in CHECK_IDS]
    return gate_core.make_verdict(
        SPIKE_ID,
        1,
        checks=checks,
        metrics=metrics or {},
        reasons=[reason],
    )


def _extract_complete_ops(
    bridge_rows: list[dict],
    expected_build: str,
    expected_stamp: str,
) -> tuple[dict[str, dict], str | None]:
    """Indexa operaciones ligadas a la instancia del servidor observada en el hello.

    Cada orden debe aparecer con su ``enq``, un ``poll`` que la incluya y un
    ``result``, los tres atribuidos al peer ``server`` y a una instancia que haya
    saludado como servidor.  Se exige orden temporal ``enq <= poll <= result``, que
    el ``result.op_id`` interior coincida con el exterior y que no haya duplicados
    ambiguos (mismo ``op_id`` con contenido distinto).

    BLOQ 4: las instancias admitidas salen solo de saludos aceptados y sellados
    (``ok == true``, ``proto == qa0``, build del manifiesto y sello historico), no
    de cualquier fila ``hello`` con HTTP 200.

    El nucleo emite ``poll`` de los dos peers.  El cliente tambien hace polls
    vacios legitimos: se admiten y solo se exige la atribucion al servidor en las
    operaciones y polls que transportan ordenes ``map_*``.
    """
    hello_stamp = f"dsbx-qa1+{expected_stamp}"
    server_insts = {
        r.get("inst")
        for r in bridge_rows
        if r.get("ev") == "hello"
        and r.get("peer") == "server"
        and r.get("http") == 200
        and r.get("ok") is True
        and isinstance(r.get("inst"), str)
        and r["inst"]
        and isinstance(r.get("args"), dict)
        and r["args"].get("proto") == "qa0"
        and r["args"].get("build") == expected_build
        and r["args"].get("probe_ver") == hello_stamp
    }
    if not server_insts:
        return ({}, "missing_server_hello")

    enqs: dict[str, dict] = {}
    polls_for_op: dict[str, list[dict]] = {}
    results: dict[str, dict] = {}

    def _attr_ok(row: dict, require_inst: bool) -> bool:
        if row.get("peer") != "server":
            return False
        inst = row.get("inst")
        if require_inst or inst is not None:
            return isinstance(inst, str) and inst in server_insts
        return True

    for row in bridge_rows:
        ev = row.get("ev")
        if ev == "enq":
            oid = row.get("op_id")
            if not isinstance(oid, str) or not oid:
                continue
            if not _attr_ok(row, require_inst=True):
                return ({}, f"op_not_from_server_instance:{oid}")
            prev = enqs.get(oid)
            if prev is not None and (
                prev.get("inst") != row.get("inst")
                or prev.get("peer") != row.get("peer")
                or prev.get("verb") != row.get("verb")
                or prev.get("args") != row.get("args")
            ):
                return ({}, f"ambiguous_operation:{oid}")
            enqs[oid] = row
        elif ev == "poll" and row.get("http") == 200:
            # Trafico legitimo del cliente (polls vacios): no transporta ordenes
            # map_* ni se le exige instancia de servidor.
            if row.get("peer") == "client":
                continue
            if not _attr_ok(row, require_inst=True):
                return ({}, f"poll_not_from_server_instance:{row.get('inst')}")
            for oid in row.get("op_ids") or []:
                if isinstance(oid, str) and oid:
                    polls_for_op.setdefault(oid, []).append(row)
        elif ev == "result" and row.get("http") == 200:
            oid = row.get("op_id")
            res = row.get("result")
            if not isinstance(oid, str) or not oid or not isinstance(res, dict):
                continue
            if not _attr_ok(row, require_inst=False):
                return ({}, f"result_not_from_server_instance:{oid}")
            if res.get("op_id") != oid:
                return ({}, f"result_op_id_mismatch:{oid}")
            prev = results.get(oid)
            if prev is not None and prev.get("result") != res:
                return ({}, f"ambiguous_operation:{oid}")
            results[oid] = row

    ops: dict[str, dict] = {}
    for oid, res_row in results.items():
        if oid not in enqs or oid not in polls_for_op:
            continue
        enq_row = enqs[oid]
        res_obj = res_row["result"]
        read_obj = res_obj.get("read")
        if not isinstance(read_obj, dict):
            continue
        status = res_obj.get("status")
        reason = res_obj.get("reason", "")
        has_list = read_obj.get("has")
        if not isinstance(has_list, list):
            continue

        # Orden temporal estricta en el reloj del puente.
        t_enq = enq_row.get("t_ms")
        t_res = res_row.get("t_ms")
        if not (_is_finite_num(t_enq) and _is_finite_num(t_res)):
            return ({}, f"missing_op_clock:{oid}")
        t_poll = None
        for poll_row in polls_for_op[oid]:
            t_p = poll_row.get("t_ms")
            if not _is_finite_num(t_p):
                return ({}, f"missing_poll_clock:{oid}")
            if t_p < float(t_enq):
                return ({}, f"poll_before_enq:{oid}")
            if t_p > float(t_res):
                return ({}, f"poll_after_result:{oid}")
            t_poll = t_p if t_poll is None else min(t_poll, t_p)
        if t_poll is None or float(t_res) < float(t_enq):
            return ({}, f"result_before_enq:{oid}")

        unpacked_args: dict | None = None
        raw_args = enq_row.get("args")
        if isinstance(raw_args, dict):
            try:
                unpacked_args = wire.unpack_payload(raw_args)
            except ValueError:
                unpacked_args = None

        unpacked_read: dict | None = None
        if status == "done":
            if "payload" not in has_list:
                continue
            try:
                unpacked_read = wire.unpack_payload(read_obj)
            except (ValueError, OverflowError):
                return ({}, "height_outside_float32")
        else:
            unpacked_read = {"str": {}, "num": {}, "rows": [], "ncol": [], "scol": []}

        if unpacked_args is None or unpacked_read is None:
            continue

        ops[oid] = {
            "op_id": oid,
            "verb": enq_row.get("verb"),
            "peer": enq_row.get("peer"),
            "status": status,
            "reason": reason,
            "args": unpacked_args,
            "read": unpacked_read,
            "enq_row": enq_row,
            "result_row": res_row,
        }

    # Sol 2: la entrega de una operacion tiene que venir de la instancia
    # destinataria de su ``enq``.  Que ambas instancias hayan saludado no basta:
    # el poll y el resultado se contrastan con la instancia de la orden.
    for oid, res_row in results.items():
        if oid not in enqs:
            continue
        enq_inst = enqs[oid].get("inst")
        for poll_row in polls_for_op.get(oid, []):
            if poll_row.get("inst") != enq_inst:
                return ({}, f"poll_instance_mismatch:{oid}")
        res_inst = res_row.get("inst")
        if res_inst is not None and res_inst != enq_inst:
            return ({}, f"result_instance_mismatch:{oid}")
    return (ops, None)


def _derived_from_complete(der: object) -> bool:
    if not isinstance(der, dict):
        return False
    run = der.get("run")
    sha = der.get("samples_sha256")
    hello = der.get("hello")
    if run != DERIVED_RUN_ID:
        return False
    if not isinstance(sha, str) or sha != DERIVED_SAMPLES_SHA:
        return False
    if not isinstance(hello, dict) or not hello:
        return False
    for key in ("started_utc", "done_utc", "expected_probe_ver"):
        val = der.get(key)
        if not isinstance(val, str) or not val.strip():
            return False
    return True


def _derived_capture_accredited(cert_cap: dict, accred: dict, provenance: dict) -> bool:
    """Via 3a: fixture acreditada por captura derivada de ground_query.

    Sin capture_kind derivado + accredited_offline True + procedencia completa
    y accredited_ingame False, el evaluador sigue en unaccredited_fixture.
    """
    if cert_cap.get("capture_kind") != DERIVED_CAPTURE_KIND:
        return False
    if accred.get("accredited_offline") is not True:
        return False
    if accred.get("accredited_ingame") is not False:
        return False
    if provenance.get("capture_kind") != DERIVED_CAPTURE_KIND:
        return False
    if not _derived_from_complete(cert_cap.get("derived_from")):
        return False
    return True


def _verify_certifying_capture(
    fixture: dict,
    cert_cap: dict,
    provenance: dict,
    fixture_path: Path,
    cert_path: Path,
    manifest_build: str,
    repo_root: Path,
) -> tuple[dict[str, dict] | None, str | None]:
    """Verifica hashes, el commit/sello historico (N31), ordenes/resultados y coordenadas certificadas (§4.4(4))."""
    if fixture.get("schema") != "dsbx.map.fixture.v4":
        return (None, "unaccredited_fixture")
    if cert_cap.get("schema") != "dsbx.map.certifying_capture.v4":
        return (None, "unaccredited_fixture")

    # La copia en ``samples/`` se acredita contra la fixture congelada del oraculo,
    # no contra el hash que el propio paquete aporta.  Solo pueden diferir los
    # campos que el runner re-sella al materializar la captura.
    frozen = _load_frozen_fixture()
    if frozen is None:
        return (None, "unaccredited_fixture")
    if _frozen_mismatches(fixture, frozen):
        return (None, "unaccredited_fixture")

    # BLOQ 7: el archivo certificador separado no es una isla.  Tiene que ser el
    # mismo bloque que la fixture congelada declara (con los sellos re-materializados
    # por el runner); si difiere en ordenes, ventanas o geometria, la captura no
    # acredita nada aunque sus propios hashes cuadren.
    fx_cert = fixture.get("certifying_capture")
    if not isinstance(fx_cert, dict):
        return (None, "unaccredited_fixture")
    if _frozen_mismatches({"certifying_capture": cert_cap}, {"certifying_capture": fx_cert}):
        return (None, "unaccredited_fixture")

    fix_sha = f03_common.sha256_file_hex(fixture_path)
    cert_sha = f03_common.sha256_file_hex(cert_path)
    accred = fixture.get("accreditation")
    if not isinstance(accred, dict):
        return (None, "unaccredited_fixture")

    if provenance.get("fixture_sha256") != fix_sha:
        return (None, "unaccredited_fixture")
    if provenance.get("certifying_capture_sha256") != cert_sha:
        return (None, "unaccredited_fixture")
    if accred.get("certifying_capture_sha256") != cert_sha:
        return (None, "unaccredited_fixture")

    # Verificar que s_mapa_certifying_capture.json coincide con la serializacion canonica
    canonical_bytes = json.dumps(cert_cap, indent=2, sort_keys=True).encode("utf-8")
    canonical_sha = hashlib.sha256(canonical_bytes).hexdigest()
    canonical_nl_sha = hashlib.sha256(canonical_bytes + b"\n").hexdigest()
    if cert_sha not in (canonical_sha, canonical_nl_sha):
        return (None, "unaccredited_fixture")

    derived_ok = _derived_capture_accredited(cert_cap, accred, provenance)
    cert_git_head = cert_cap.get("certifying_git_head")
    cert_stamp = cert_cap.get("certifying_probe_stamp")
    claimed_head = isinstance(cert_git_head, str) and bool(HEX_COMMIT_RE.match(cert_git_head))
    if not derived_ok:
        if (
            not isinstance(cert_git_head, str)
            or not HEX_COMMIT_RE.match(cert_git_head)
            or not isinstance(cert_stamp, str)
            or not HEX_STAMP_RE.match(cert_stamp)
            or cert_stamp == "unstamped"
        ):
            return (None, "unaccredited_fixture")
        if accred.get("certifying_probe_stamp") != cert_stamp:
            return (None, "unaccredited_fixture")

        try:
            hist_stamp = f03_common.compute_probe_stamp_at_commit(cert_git_head, repo_root=repo_root)
            hist_wire_cap = f03_common.read_wire_cap_at_commit(cert_git_head, repo_root=repo_root)
        except f03_common.StampSourceUnavailableError:
            return (None, "unaccredited_fixture")

        if hist_stamp != cert_stamp:
            return (None, "unaccredited_fixture")
        if "certifying_wire_cap" in cert_cap and cert_cap.get("certifying_wire_cap") != hist_wire_cap:
            return (None, "unaccredited_fixture")

        cert_build = cert_cap.get("certifying_build")
        cert_hello = cert_cap.get("certifying_hello")
        if not isinstance(cert_hello, dict):
            return (None, "unaccredited_fixture")
        if (
            cert_hello.get("ev") != "hello"
            or cert_hello.get("peer") != "server"
            or cert_hello.get("proto") != "qa0"
            or cert_hello.get("build") != cert_build
            or cert_hello.get("probe_ver") != f"dsbx-qa1+{cert_stamp}"
        ):
            return (None, "unaccredited_fixture")

        if cert_build == "offline":
            if accred.get("accredited_ingame") is not False:
                return (None, "unaccredited_fixture")
        elif cert_build in ("diag", "retail"):
            if accred.get("accredited_ingame") is not True:
                return (None, "unaccredited_fixture")
        else:
            return (None, "unaccredited_fixture")

        if manifest_build in ("retail", "diag"):
            if accred.get("accredited_ingame") is not True or cert_build not in ("diag", "retail"):
                return (None, "unaccredited_fixture")
        else:
            if accred.get("accredited_offline") is not True:
                return (None, "unaccredited_fixture")
    else:
        cert_build = cert_cap.get("certifying_build")
        if cert_build not in ("diag", "retail", "offline"):
            return (None, "unaccredited_fixture")
        if accred.get("accredited_offline") is not True:
            return (None, "unaccredited_fixture")
        if accred.get("accredited_ingame") is not False:
            return (None, "unaccredited_fixture")
        if claimed_head:
            try:
                hist_stamp = f03_common.compute_probe_stamp_at_commit(cert_git_head, repo_root=repo_root)
            except f03_common.StampSourceUnavailableError:
                return (None, "unaccredited_fixture")
            if not isinstance(cert_stamp, str) or hist_stamp != cert_stamp:
                return (None, "unaccredited_fixture")
        if isinstance(cert_stamp, str) and cert_stamp and accred.get("certifying_probe_stamp") not in (cert_stamp, None):
            if accred.get("certifying_probe_stamp") != cert_stamp:
                return (None, "unaccredited_fixture")

    # Vinculacion con el mundo e imagen.  El nivel que clasifica el mar es el
    # ``sea_level_m`` de la fixture (enmienda del mar, 24-nov): vale 1,0 y
    # tiene que ser el mismo en la fixture, su acreditacion, la captura y la
    # procedencia.  El 0,0 de la r7 ya no se admite.
    for key, exp_val in (
        ("world_name", "chernarusplus"),
        ("world_size_m", 15360.0),
        ("width_px", 4096),
        ("height_px", 4096),
        ("step_px_m", 3.75),
    ):
        if (
            fixture.get(key) != exp_val
            or accred.get(key) != exp_val
            or cert_cap.get(key) != exp_val
            or provenance.get(key) != exp_val
        ):
            return (None, "unaccredited_fixture")

    sea_level_raw = fixture.get("sea_level_m")
    if not _is_finite_num(sea_level_raw) or float(sea_level_raw) != 1.0:
        return (None, "unaccredited_fixture")
    sea_level_m = float(sea_level_raw)
    for source in (accred, cert_cap, provenance):
        source_sea = source.get("sea_level_m")
        if not _is_finite_num(source_sea) or float(source_sea) != sea_level_m:
            return (None, "unaccredited_fixture")

    luma_range = cert_cap.get("global_luma_range")
    if not isinstance(luma_range, dict):
        return (None, "invalid_global_luma_range")
    cy_min = luma_range.get("y_min_m")
    cy_max = luma_range.get("y_max_m")
    if not (_is_finite_num(cy_min) and _is_finite_num(cy_max)) or not (float(cy_min) < float(cy_max)):
        return (None, "invalid_global_luma_range")
    if float(cy_max) - float(cy_min) < 1.0:
        return (None, "invalid_global_luma_range")
    cy_min_f = float(cy_min)
    cy_max_f = float(cy_max)

    cal_pts = {p["point_id"]: p for p in (fixture.get("calibration_points") or []) if isinstance(p, dict) and "point_id" in p}
    ver_pts = {p["point_id"]: p for p in (fixture.get("verification_points") or []) if isinstance(p, dict) and "point_id" in p}
    place_pts = {p["point_id"]: p for p in (fixture.get("placement_points") or []) if isinstance(p, dict) and "point_id" in p}
    if set(cal_pts.keys()) != set(CAL_IDS) or set(ver_pts.keys()) != set(VER_IDS) or set(place_pts.keys()) != set(SURFACE_IDS):
        return (None, "unaccredited_fixture")

    # Separacion fisica real entre calibracion y verificacion: puntos certificados
    # distintos y ventanas disjuntas.  No basta con que los nombres C/V difieran:
    # V1..V3 no puede ser una copia fisica de C1..C3 con los nombres cambiados.
    for cid in CAL_IDS:
        for vid in VER_IDS:
            cpt = cal_pts[cid]
            vpt = ver_pts[vid]
            cx = cpt.get("certified_x_m")
            cz = cpt.get("certified_z_m")
            vx = vpt.get("certified_x_m")
            vz = vpt.get("certified_z_m")
            if not all(_is_finite_num(v) for v in (cx, cz, vx, vz)):
                return (None, "unaccredited_fixture")
            if math.hypot(float(cx) - float(vx), float(cz) - float(vz)) < 500.0:
                return (None, "unaccredited_fixture")
            if _roi_rect_overlap(cpt.get("roi_px"), vpt.get("roi_px")):
                return (None, "unaccredited_fixture")
            if _roi_rect_overlap(cpt.get("world_roi_m"), vpt.get("world_roi_m")):
                return (None, "unaccredited_fixture")

    all_feature_pts = {**cal_pts, **ver_pts}
    patches = cert_cap.get("patches")
    if not isinstance(patches, dict) or set(patches.keys()) != set(PATCH_IDS):
        return (None, "unaccredited_fixture")

    # N31: Verificar ordenes y resultados conservados en certifying_capture
    top_ops = cert_cap.get("certifying_ops")
    top_ops_by_id: dict[str, dict] = {}
    if isinstance(top_ops, list):
        for item in top_ops:
            if isinstance(item, dict) and isinstance(item.get("op_id"), str):
                top_ops_by_id[item["op_id"]] = item

    reconstructed_certified: dict[str, dict] = {}
    seen_cert_op_ids: set[str] = set()
    for pid in PATCH_IDS:
        fpt = all_feature_pts[pid]
        p_cap = patches.get(pid)
        if not isinstance(p_cap, dict):
            return (None, "unaccredited_fixture")
        roi_px = fpt.get("roi_px")
        world_roi_m = fpt.get("world_roi_m")
        fkind = fpt.get("feature_kind")
        if p_cap.get("roi_px") != roi_px or p_cap.get("world_roi_m") != world_roi_m or p_cap.get("feature_kind") != fkind:
            return (None, "unaccredited_fixture")

        # r7: la diagonal a-d esta acreditada en todos los parches (enmienda del
        # orquestador).  Sin esa marca la superficie independiente no es un valor
        # y MAP-03 volveria a un intervalo; se exige para acreditar la captura.
        if p_cap.get("diagonal") != "a-d":
            return (None, "unaccredited_fixture")

        samples_256 = p_cap.get("samples_256")
        patch_luma_256 = p_cap.get("patch_luma_256")
        patch_luma_sha = p_cap.get("patch_luma_sha256")
        if (
            not isinstance(samples_256, list)
            or len(samples_256) != 256
            or not isinstance(patch_luma_256, list)
            or len(patch_luma_256) != 256
            or not isinstance(patch_luma_sha, str)
            or not HEX_SHA256_RE.match(patch_luma_sha)
        ):
            return (None, "unaccredited_fixture")

        # N31: exigir ordenes/resultados conservados que respalden samples_256 y la localizacion
        patch_row_ops = p_cap.get("patch_row_ops")
        if not isinstance(patch_row_ops, list):
            patch_row_ops = p_cap.get("world_read_ops")
        if not isinstance(patch_row_ops, list) and isinstance(p_cap.get("patch_op_ids"), list):
            patch_row_ops = [top_ops_by_id.get(oid) for oid in p_cap["patch_op_ids"]]
        locate_op = p_cap.get("feature_locate_op")
        if not isinstance(locate_op, dict) and isinstance(p_cap.get("locate_op_id"), str):
            locate_op = top_ops_by_id.get(p_cap["locate_op_id"])

        # N31: la captura certificadora debe conservar las 32 ordenes distintas
        # (16 filas x 2 mitades de 8 muestras) que cubren las 256 muestras.
        # Dos ordenes sueltas, o un mismo bloque repetido, no acreditan el parche.
        if (
            not isinstance(patch_row_ops, list)
            or len(patch_row_ops) != 32
            or not isinstance(locate_op, dict)
        ):
            return (None, "unaccredited_fixture")

        p_idx_num = PATCH_IDS.index(pid)
        covered_cells: set[tuple[int, int]] = set()
        for op_entry in patch_row_ops:
            if not isinstance(op_entry, dict):
                return (None, "unaccredited_fixture")
            ord_obj = op_entry.get("order")
            res_obj = op_entry.get("result")
            if not isinstance(ord_obj, dict) or not isinstance(res_obj, dict):
                return (None, "unaccredited_fixture")
            if ord_obj.get("verb") != "map_world_read" or res_obj.get("status") != "done":
                return (None, "unaccredited_fixture")
            op_id_val = ord_obj.get("op_id")
            if op_id_val != res_obj.get("op_id") or not isinstance(op_id_val, str) or not op_id_val:
                return (None, "unaccredited_fixture")
            if op_id_val in seen_cert_op_ids:
                return (None, "unaccredited_fixture")
            seen_cert_op_ids.add(op_id_val)
            try:
                u_args = wire.unpack_payload(ord_obj.get("args", {}))
                u_read = wire.unpack_payload(res_obj.get("read", {}))
            except ValueError:
                return (None, "unaccredited_fixture")
            if u_args["str"].get("mode_id") != "patch_row" or u_read["str"].get("mode_id") != "patch_row":
                return (None, "unaccredited_fixture")
            if len(u_read["rows"]) != 8:
                return (None, "unaccredited_fixture")
            row_n_val = int(round(float(u_args["num"].get("row_n", -1))))
            r_local = row_n_val - p_idx_num * 16
            if not (0 <= r_local < 16):
                return (None, "unaccredited_fixture")
            x0_val = float(u_args["num"].get("x0_m", -1e9))
            c_base = int(round((x0_val / 3.75) - float(roi_px[0])))
            if c_base not in (0, 8):
                return (None, "unaccredited_fixture")
            if (r_local, c_base) in covered_cells:
                return (None, "unaccredited_fixture")
            covered_cells.add((r_local, c_base))
            exp_x0 = 3.75 * float(roi_px[0] + c_base)
            exp_z0 = 15360.0 - 3.75 * float(roi_px[1] + r_local)
            if (
                abs(x0_val - exp_x0) > 1e-3
                or abs(float(u_args["num"].get("z0_m", -1e9)) - exp_z0) > 1e-3
                or abs(float(u_args["num"].get("step_m", 0.0)) - 3.75) > 1e-6
            ):
                return (None, "unaccredited_fixture")
            for k_col, row_cell in enumerate(u_read["rows"]):
                if "y_m" not in row_cell or "sea_b" not in row_cell:
                    return (None, "unaccredited_fixture")
                s_cap = samples_256[r_local * 16 + c_base + k_col]
                if (
                    not isinstance(s_cap, (list, tuple))
                    or len(s_cap) != 2
                    or abs(float(s_cap[0]) - float(row_cell["y_m"])) > 1e-6
                    or float(s_cap[1]) != float(row_cell["sea_b"])
                ):
                    return (None, "unaccredited_fixture")

        if len(covered_cells) != 32:
            return (None, "unaccredited_fixture")

        # Verificar orden/resultado de map_feature_locate en certifying_capture
        loc_ord = locate_op.get("order")
        loc_res = locate_op.get("result")
        if not isinstance(loc_ord, dict) or not isinstance(loc_res, dict):
            return (None, "unaccredited_fixture")
        loc_op_id = loc_ord.get("op_id")
        if (
            loc_ord.get("verb") != "map_feature_locate"
            or loc_res.get("status") != "done"
            or loc_op_id != loc_res.get("op_id")
            or not isinstance(loc_op_id, str)
            or not loc_op_id
            or loc_op_id in seen_cert_op_ids
        ):
            return (None, "unaccredited_fixture")
        seen_cert_op_ids.add(loc_op_id)
        try:
            loc_args = wire.unpack_payload(loc_ord.get("args", {}))
            loc_read = wire.unpack_payload(loc_res.get("read", {}))
        except ValueError:
            return (None, "unaccredited_fixture")
        exp_loc_mode = "calibrate" if pid in CAL_IDS else "verify"
        if (
            loc_args["str"].get("point_id") != pid
            or loc_args["str"].get("feature_kind") != fkind
            or loc_args["str"].get("mode_id") != exp_loc_mode
            or loc_read["str"].get("point_id") != pid
            or loc_read["str"].get("mode_id") != exp_loc_mode
            or float(loc_read["num"].get("srv_feature_found_b", 0.0)) != 1.0
        ):
            return (None, "unaccredited_fixture")

        recalc_luma: list[int] = []
        for item in samples_256:
            recalc_luma.append(quantize_luma(float(item[0]), float(item[1]), cy_min_f, cy_max_f))
        if recalc_luma != [int(x) for x in patch_luma_256]:
            return (None, "unaccredited_fixture")
        if hashlib.sha256(bytes(recalc_luma)).hexdigest() != patch_luma_sha:
            return (None, "unaccredited_fixture")

        img_det = detect_image_feature(recalc_luma, roi_px, str(fkind))
        if img_det is None:
            return (None, "unaccredited_fixture")
        cert_u = float(fpt.get("certified_u_px", -1e9))
        cert_v = float(fpt.get("certified_v_px", -1e9))
        if abs(img_det[0] - cert_u) > 1e-4 or abs(img_det[1] - cert_v) > 1e-4:
            return (None, "unaccredited_fixture")

        world_det = locate_world_feature_from_patch(samples_256, world_roi_m, str(fkind), sea_level_m)
        if world_det is None:
            return (None, "unaccredited_fixture")
        cert_x = float(fpt.get("certified_x_m", -1e9))
        cert_y = float(fpt.get("certified_y_m", -1e9))
        cert_z = float(fpt.get("certified_z_m", -1e9))
        if (
            abs(float(world_det["srv_x_m"]) - cert_x) > 0.02
            or abs(float(world_det["srv_y_m"]) - cert_y) > 0.02
            or abs(float(world_det["srv_z_m"]) - cert_z) > 0.02
        ):
            return (None, "unaccredited_fixture")
        if (
            abs(float(loc_read["num"].get("srv_x_m", -1e9)) - float(world_det["srv_x_m"])) > 0.02
            or abs(float(loc_read["num"].get("srv_y_m", -1e9)) - float(world_det["srv_y_m"])) > 0.02
            or abs(float(loc_read["num"].get("srv_z_m", -1e9)) - float(world_det["srv_z_m"])) > 0.02
        ):
            return (None, "unaccredited_fixture")

        reconstructed_certified[pid] = {
            "point_id": pid,
            "feature_kind": str(fkind),
            "roi_px": [int(x) for x in roi_px],
            "world_roi_m": [float(x) for x in world_roi_m],
            "certified_u_px": img_det[0],
            "certified_v_px": img_det[1],
            "certified_x_m": float(world_det["srv_x_m"]),
            "certified_y_m": float(world_det["srv_y_m"]),
            "certified_z_m": float(world_det["srv_z_m"]),
        }

    # Verificar surfaces en certifying_capture
    surfaces = cert_cap.get("surfaces")
    if not isinstance(surfaces, dict) or set(surfaces.keys()) != set(SURFACE_IDS):
        return (None, "unaccredited_fixture")

    for sid in SURFACE_IDS:
        spt = place_pts[sid]
        s_cap = surfaces.get(sid)
        if not isinstance(s_cap, dict):
            return (None, "unaccredited_fixture")
        for req_k in ("req_x_m", "req_z_m", "terrain_y_m", "road_y_m", "ray_hit_b", "hit_y_m"):
            if not _is_finite_num(s_cap.get(req_k)):
                return (None, "unaccredited_fixture")
        if not isinstance(s_cap.get("hit_class_id"), str):
            return (None, "unaccredited_fixture")
        if (
            abs(float(s_cap["req_x_m"]) - float(spt.get("req_x_m", -1e9))) > 1e-3
            or abs(float(s_cap["req_z_m"]) - float(spt.get("req_z_m", -1e9))) > 1e-3
        ):
            return (None, "unaccredited_fixture")

        # N31: verificar orden y resultado conservados para cada superficie
        surf_op = s_cap.get("place_ground_op")
        if not isinstance(surf_op, dict) and isinstance(s_cap.get("place_op_id"), str):
            surf_op = top_ops_by_id.get(s_cap["place_op_id"])
        if not isinstance(surf_op, dict):
            return (None, "unaccredited_fixture")
        s_ord = surf_op.get("order")
        s_res = surf_op.get("result")
        if not isinstance(s_ord, dict) or not isinstance(s_res, dict):
            return (None, "unaccredited_fixture")
        s_op_id = s_ord.get("op_id")
        if (
            s_ord.get("verb") != "map_place_ground"
            or s_res.get("status") != "done"
            or s_op_id != s_res.get("op_id")
            or not isinstance(s_op_id, str)
            or not s_op_id
            or s_op_id in seen_cert_op_ids
        ):
            return (None, "unaccredited_fixture")
        seen_cert_op_ids.add(s_op_id)
        try:
            s_args = wire.unpack_payload(s_ord.get("args", {}))
            s_read = wire.unpack_payload(s_res.get("read", {}))
        except ValueError:
            return (None, "unaccredited_fixture")
        if s_args["str"].get("point_id") != sid or s_read["str"].get("point_id") != sid:
            return (None, "unaccredited_fixture")
        for num_k in ("req_x_m", "req_z_m", "terrain_y_m", "road_y_m", "ray_hit_b", "hit_y_m"):
            if abs(float(s_read["num"].get(num_k, -1e9)) - float(s_cap[num_k])) > 1e-5:
                return (None, "unaccredited_fixture")
        if s_read["str"].get("hit_class_id", "") != s_cap["hit_class_id"]:
            return (None, "unaccredited_fixture")

        if sid == "P_GROUND":
            # r7: el parche de 16x16 medido alrededor de P_GROUND es la
            # superficie certificada para MAP-03.  Se exige completo, a-d y con
            # el centro a la altura declarada.
            pg_patch = s_cap.get("patch")
            if not isinstance(pg_patch, dict):
                return (None, "unaccredited_fixture")
            pg_roi = pg_patch.get("roi_px")
            pg_wroi = pg_patch.get("world_roi_m")
            pg_samples = pg_patch.get("samples_256")
            if (
                not isinstance(pg_roi, list)
                or len(pg_roi) != 4
                or not isinstance(pg_wroi, list)
                or len(pg_wroi) != 4
                or not isinstance(pg_samples, list)
                or len(pg_samples) != 256
                or pg_patch.get("diagonal") != "a-d"
            ):
                return (None, "unaccredited_fixture")
            for cell in pg_samples:
                if (
                    not isinstance(cell, (list, tuple))
                    or len(cell) != 2
                    or not _is_finite_num(cell[0])
                    or float(cell[1]) != 0.0
                    or float(cell[0]) < 0.20
                ):
                    return (None, "unaccredited_fixture")
            pg_bounds = triangulation_surface_bounds(
                pg_samples, pg_roi, float(s_cap["req_x_m"]), float(s_cap["req_z_m"])
            )
            if pg_bounds is None or abs(pg_bounds[0] - float(s_cap["terrain_y_m"])) > 1e-6:
                return (None, "unaccredited_fixture")

        if sid in ("P_BRIDGE", "P_ROOF"):
            t_y = float(s_cap["terrain_y_m"])
            r_y = float(s_cap["road_y_m"])
            ray_b = float(s_cap["ray_hit_b"])
            h_y = float(s_cap["hit_y_m"])
            h_cls = s_cap["hit_class_id"]
            exp_prefix = str(spt.get("expected_hit_class_prefix", ""))
            # Enmienda del puente (25-nov): no existen clases Land_Bridge* en el
            # mapa, asi que el prefijo no se exige para P_BRIDGE; con la
            # superficie medida manda la clase exacta en ``_place_negative``.
            if sid != "P_BRIDGE" and (exp_prefix == "" or not h_cls.startswith(exp_prefix)):
                return (None, "unaccredited_fixture")
            # r7: P_BRIDGE/P_ROOF llevan SurfaceY medido pero su cota elevada no
            # se ha verificado en el mundo (hace falta un rayo).  Se acepta la
            # superficie declarada y solo se exige evidencia de impacto elevado.
            if s_cap.get("world_verified") is False:
                if ray_b != 1.0 or h_cls == "":
                    return (None, "unaccredited_fixture")
            else:
                elevated_ok = (r_y - t_y > 0.25) or (ray_b == 1.0 and h_y - t_y > 0.25)
                if not elevated_ok:
                    return (None, "unaccredited_fixture")

    return (reconstructed_certified, None)


def evaluate(part_dir: Path | str, *, repo_root: Path | None = None) -> dict:
    """Evalua una sola carpeta de parte de S-mapa y devuelve su verdict.json."""
    pdir = Path(part_dir)
    root = repo_root if repo_root is not None else f03_common.REPO_ROOT

    manifest_path = pdir / "manifest.json"
    samples_dir = pdir / "samples"
    bridge_path = samples_dir / "bridge.jsonl"
    scenario_path = samples_dir / "scenario.jsonl"
    png_path = samples_dir / "chernarus_local.png"
    prov_path = samples_dir / "map_provenance.json"
    fixture_path = samples_dir / "s_mapa_puntos.json"
    cert_path = samples_dir / "s_mapa_certifying_capture.json"

    for req_file in (manifest_path, bridge_path, scenario_path, png_path, prov_path, fixture_path, cert_path):
        if not req_file.is_file():
            return _inconclusive("missing_evidence_file")

    try:
        manifest = gate_core.read_json(manifest_path)
        provenance = gate_core.read_json(prov_path)
        fixture = gate_core.read_json(fixture_path)
        cert_cap = gate_core.read_json(cert_path)
        bridge_rows = f03_common.read_jsonl(bridge_path)
        scenario_rows = f03_common.read_jsonl(scenario_path)
    except Exception:
        return _inconclusive("corrupt_evidence_json")

    if not isinstance(manifest, dict) or not isinstance(provenance, dict) or not isinstance(fixture, dict) or not isinstance(cert_cap, dict):
        return _inconclusive("corrupt_evidence_json")

    build = manifest.get("build")
    identity = manifest.get("identity")
    if not isinstance(build, str) or not isinstance(identity, dict):
        return _inconclusive("invalid_manifest")

    if build in ("retail", "diag") and identity.get("git_dirty") is not False:
        return _inconclusive("git_dirty")

    git_head = identity.get("git_head")
    if not isinstance(git_head, str) or not git_head.strip():
        return _inconclusive("stamp_source_unavailable")
    try:
        full_head = f03_common.resolve_git_head(git_head, repo_root=root)
    except f03_common.StampSourceUnavailableError:
        return _inconclusive("stamp_source_unavailable")
    if full_head == REJECTED_PART_HEAD_FULL or any(
        full_head.startswith(pref.lower()) for pref in REJECTED_PART_HEAD_PREFIXES
    ):
        return _inconclusive("old_probe_unverified")

    try:
        expected_stamp = f03_common.compute_probe_stamp_at_commit(full_head, repo_root=root)
    except f03_common.StampSourceUnavailableError:
        return _inconclusive("stamp_source_unavailable")
    stamp_l = expected_stamp.strip().lower() if isinstance(expected_stamp, str) else ""
    if stamp_l in REJECTED_PROBE_STAMPS:
        return _inconclusive("old_probe_unverified")
    frozen_for_stamp = _load_frozen_fixture() or {}
    approved_exec = set()
    accred_stamps = frozen_for_stamp.get("accreditation") or {}
    raw_exec = accred_stamps.get("approved_execution_probe_stamps")
    if isinstance(raw_exec, list):
        for s in raw_exec:
            if isinstance(s, str) and HEX_STAMP_RE.match(s):
                sl = s.lower()
                if sl not in BANNED_EXECUTION_PROBE_STAMPS:
                    approved_exec.add(sl)
    if stamp_l not in approved_exec:
        return _inconclusive("old_probe_unverified")
    if not _probe_e9_at_commit(full_head, root):
        return _inconclusive("old_probe_unverified")

    # Verificar hello 200 del servidor en bridge.jsonl
    server_hellos = [
        r
        for r in bridge_rows
        if r.get("ev") == "hello"
        and r.get("peer") == "server"
        and r.get("http") == 200
        and r.get("ok") is True
        and isinstance(r.get("args"), dict)
    ]
    if not server_hellos:
        return _inconclusive("missing_server_hello")

    for h_ev in server_hellos:
        h_args = h_ev["args"]
        if h_args.get("proto") != "qa0" or h_args.get("build") != build:
            return _inconclusive("build_mismatch")
        p_ver = h_args.get("probe_ver")
        if p_ver == "dsbx-qa1+unstamped" or p_ver != f"dsbx-qa1+{expected_stamp}":
            return _inconclusive("artifact_unverified")

    if identity.get("probe_stamp") == "unstamped" or identity.get("probe_stamp") != expected_stamp:
        return _inconclusive("artifact_unverified")

    # N27 + F0.3-0 §13 A3: Verificar wire_cap historico en identity.params contra git_head
    params_ok, params_err = f03_common.verify_eval_params_at_commit(manifest, repo_root=root)
    if not params_ok:
        return _inconclusive(params_err or "params_unverified")
    historical_wire_cap = int(identity["params"]["wire_cap"])

    # Verificar excesos de cable y errores tecnicos de transporte en bridge.jsonl
    for row in bridge_rows:
        ev = row.get("ev")
        if ev == "wire_cap_exceeded":
            return _inconclusive("wire_cap_exceeded")
        if ev in ("poll", "result") and row.get("http") == 200:
            blen = row.get("body_len")
            if not isinstance(blen, int) or blen <= 0 or blen > historical_wire_cap:
                return _inconclusive("wire_cap_exceeded")
        if ev == "lost":
            return _inconclusive("result_lost")
        if ev == "expire":
            return _inconclusive("result_timeout")
        if ev == "result" and isinstance(row.get("result"), dict):
            res_obj = row["result"]
            st = res_obj.get("status")
            rsn = res_obj.get("reason", "")
            if st in ("error", "timeout", "lost"):
                return _inconclusive(f"transport_error:{rsn or st}")
            if st == "rejected" and rsn == "bad_args":
                return _inconclusive("bad_args")

    source_kind = provenance.get("source_kind")
    if source_kind == "dayz_tools_sat":
        accred = fixture.get("accreditation") if isinstance(fixture.get("accreditation"), dict) else {}
        sat_err = _verify_sat_source(provenance, accred, samples_dir)
        if sat_err is not None:
            return _inconclusive(sat_err)

    # N25 + N31: Verificar fixture y captura certificadora
    reconstructed_certified, cert_err = _verify_certifying_capture(
        fixture, cert_cap, provenance, fixture_path, cert_path, build, root
    )
    if cert_err is not None or reconstructed_certified is None:
        return _inconclusive(cert_err or "unaccredited_fixture")

    # Enmienda del mar (24-nov): el nivel que clasifica ``sea_b`` y reconstruye
    # el rasgo certificado es el de la fixture, no la marea viva.  La fixture
    # congela con que nivel se certificaron sus ``sea_b`` y sus coordenadas; la
    # marea observada de cada lectura se valida aparte, en
    # ``_sea_tide_sequence_ok``.
    sea_level_m = float(fixture["sea_level_m"])
    # MAP-01: el rango ya lo valido `_verify_certifying_capture` (invalid_global_luma_range).
    # Esta copia no vuelve a decidir: un rango que paso la captura es el de la fixture r7.
    luma_range = cert_cap.get("global_luma_range") if isinstance(cert_cap.get("global_luma_range"), dict) else {}
    cy_min_f = float(luma_range["y_min_m"])
    cy_max_f = float(luma_range["y_max_m"])

    ops, ops_err = _extract_complete_ops(bridge_rows, build, expected_stamp)
    if ops_err is not None:
        if ops_err.startswith(_ATTRIBUTION_ERROR_PREFIXES):
            return _attribution_failure(ops_err)
        return _inconclusive(ops_err)

    # Indexar pasos de scenario.jsonl.  Cada nombre de paso aparece una sola vez:
    # un renglon repetido pisaria al anterior y ocultaria un intento.
    steps_by_name: dict[str, dict] = {}
    for srow in scenario_rows:
        sname = srow.get("step")
        if isinstance(sname, str) and sname:
            if (
                not _is_finite_num(srow.get("t_start_h_ms"))
                or not _is_finite_num(srow.get("t_end_h_ms"))
                or not _is_finite_num(srow.get("elapsed_h_ms"))
                or not isinstance(srow.get("op_ids"), list)
            ):
                return _inconclusive("invalid_scenario_step")
            if sname in steps_by_name:
                return _inconclusive(f"duplicate_step:{sname}")
            steps_by_name[sname] = srow

    required_steps = (
        "world_and_relief_read",
        "calibrate_C1_C3",
        "verify_and_place_V1_V3",
        "place_ground_P_GROUND",
        "neg_inverted_axis",
        "neg_out_of_map",
        "neg_bridge",
        "neg_roof",
    )
    for req_s in required_steps:
        if req_s not in steps_by_name:
            return _inconclusive(f"missing_step:{req_s}")
        for oid in steps_by_name[req_s]["op_ids"]:
            if not isinstance(oid, str) or oid not in ops:
                return _inconclusive(f"missing_op_in_bridge:{req_s}")

    # Claude 2 / N2: cada paso tiene una firma exacta (verbo, punto y
    # cardinalidad).  Solo los 8 nombres del escenario son validos; una orden
    # sobrante, la de otro paso o un paso extra no pueden quedar sin juzgar.
    allowed_step_names = set(required_steps)
    for sname in steps_by_name:
        if sname not in allowed_step_names:
            return _step_failure(f"unexpected_step:{sname}")

    # La contabilidad sale de las filas ``enq`` con verbo ``map_*`` del puente,
    # no de ``ops``: un ``done`` sin payload desaparece de ``ops`` y antes se
    # escapaba de la regla de pertenencia.
    enq_map_ops: dict[str, tuple[str, str]] = {}
    for row in bridge_rows:
        if row.get("ev") != "enq":
            continue
        verb = row.get("verb")
        if not isinstance(verb, str) or not verb.startswith("map_"):
            continue
        oid = row.get("op_id")
        if not isinstance(oid, str) or not oid:
            continue
        raw_args = row.get("args")
        if not isinstance(raw_args, dict):
            return _inconclusive(f"incomplete_map_op:{oid}")
        try:
            pid = wire.unpack_payload(raw_args)["str"].get("point_id", "")
        except ValueError:
            return _inconclusive(f"incomplete_map_op:{oid}")
        enq_map_ops[oid] = (verb, pid)

    allowed_signatures: dict[str, set[tuple[str, str]]] = {
        "world_and_relief_read": {("map_world_read", "")},
        "calibrate_C1_C3": {
            ("map_feature_locate", "C1"),
            ("map_feature_locate", "C2"),
            ("map_feature_locate", "C3"),
        },
        "verify_and_place_V1_V3": {
            ("map_feature_locate", "V1"),
            ("map_feature_locate", "V2"),
            ("map_feature_locate", "V3"),
            ("map_place_ground", "V1"),
            ("map_place_ground", "V2"),
            ("map_place_ground", "V3"),
        },
        "place_ground_P_GROUND": {("map_place_ground", "P_GROUND")},
        "neg_inverted_axis": {
            ("map_feature_locate", "V1"),
            ("map_feature_locate", "V2"),
            ("map_feature_locate", "V3"),
        },
        "neg_out_of_map": {("map_place_ground", "P_OUT")},
        "neg_bridge": {("map_place_ground", "P_BRIDGE")},
        "neg_roof": {("map_place_ground", "P_ROOF")},
    }

    seen_map_op: dict[str, str] = {}
    for sname, srow in steps_by_name.items():
        expected = allowed_signatures[sname]
        seen_step_keys: set[tuple[str, str]] = set()
        listed: set[tuple[str, str]] = set()
        for oid in srow["op_ids"]:
            if not isinstance(oid, str):
                continue
            if oid not in enq_map_ops:
                if oid in ops:
                    continue
                return _inconclusive(f"incomplete_map_op:{oid}")
            verb, pid = enq_map_ops[oid]
            if oid in seen_map_op:
                return _inconclusive(f"unaccounted_map_op:{oid}")
            seen_map_op[oid] = sname
            key = (verb, pid)
            if sname == "world_and_relief_read":
                # 320 lecturas comparten (verbo, punto); su cardinalidad exacta
                # se comprueba mas abajo con las listas de procedencia.
                if verb != "map_world_read":
                    return _step_failure(f"unexpected_step_op:{sname}:{verb}:{pid}")
                listed.add(key)
                continue
            if key in seen_step_keys:
                return _inconclusive(f"duplicate_step_op:{sname}:{pid}")
            seen_step_keys.add(key)
            if key not in expected:
                return _step_failure(f"unexpected_step_op:{sname}:{verb}:{pid}")
            listed.add(key)
        if sname != "world_and_relief_read":
            for key in expected - listed:
                return _inconclusive(f"missing_step_op:{sname}:{key[0]}:{key[1]}")

    for oid in enq_map_ops:
        if oid not in seen_map_op:
            return _inconclusive(f"incomplete_map_op:{oid}")
        if oid not in ops:
            return _inconclusive(f"incomplete_map_op:{oid}")

    # Reconstruir las 128 ordenes grid_row y 192 ordenes patch_row del Paso 1
    step1_op_ids = steps_by_name["world_and_relief_read"]["op_ids"]
    grid_op_ids = provenance.get("grid_op_ids")
    patch_op_ids = provenance.get("patch_op_ids")
    if (
        not isinstance(grid_op_ids, list)
        or len(grid_op_ids) != 128
        or not isinstance(patch_op_ids, list)
        or len(patch_op_ids) != 192
    ):
        return _inconclusive("invalid_world_read_op_lists")
    if set(grid_op_ids + patch_op_ids) != set(step1_op_ids) or len(step1_op_ids) != 320:
        return _inconclusive("step1_op_ids_mismatch")

    grid_samples: dict[tuple[int, int], tuple[float, float]] = {}
    patch_samples: dict[tuple[int, int, int], tuple[float, float]] = {}
    land_heights: list[float] = []
    tide_reads: list[object] = []
    tide_ticks_ms: list[object] = []

    for idx_g, oid in enumerate(grid_op_ids):
        op = ops.get(oid)
        if op is None or op["verb"] != "map_world_read" or op["status"] != "done":
            return _inconclusive("missing_grid_read_op")
        u_args = op["args"]
        u_read = op["read"]
        if u_args["str"].get("mode_id") != "grid_row" or u_read["str"].get("mode_id") != "grid_row":
            return _inconclusive("invalid_grid_read_mode")
        if u_read["str"].get("world_name") != "chernarusplus":
            return _inconclusive("world_name_mismatch")
        for req_nk in ("x0_m", "z0_m", "step_m", "row_n", "chunk_n"):
            if not _is_finite_num(u_args["num"].get(req_nk)):
                return _inconclusive("missing_world_read_args")
        for req_nk in ("world_size_m", "sea_level_m", "x0_m", "z0_m", "step_m", "row_n", "tick_ms", "frame"):
            if not _is_finite_num(u_read["num"].get(req_nk)):
                return _inconclusive("missing_world_read_scalars")
        if abs(float(u_read["num"]["world_size_m"]) - 15360.0) > 1e-3:
            return _inconclusive("world_geometry_mismatch")
        tide_reads.append(u_read["num"].get("sea_level_m"))
        tide_ticks_ms.append(u_read["num"].get("tick_ms"))

        r_glob = idx_g // 4
        c_chunk = (idx_g % 4) * 8
        exp_x0 = 480.0 * float(c_chunk)
        exp_z0 = 15360.0 - 480.0 * float(r_glob)
        if (
            _exact_int(u_args["num"].get("row_n")) != r_glob
            or _exact_int(u_args["num"].get("chunk_n")) != 8
            or not _same_num(u_args["num"].get("x0_m"), exp_x0, 1e-3)
            or not _same_num(u_args["num"].get("z0_m"), exp_z0, 1e-3)
            or not _same_num(u_args["num"].get("step_m"), 480.0, 1e-3)
            or len(u_read["rows"]) != 8
        ):
            return _inconclusive("grid_read_coordinates_mismatch")

        # La lectura observada tiene que repetir la geometria de la orden emitida,
        # no solo ser plausible: un origen puesto a cero en la respuesta se rechaza.
        for same_k in ("x0_m", "z0_m", "step_m", "row_n"):
            if not _same_num(u_read["num"].get(same_k), float(u_args["num"][same_k]), 1e-6):
                return _inconclusive("grid_read_coordinates_mismatch")

        for k_col, rdict in enumerate(u_read["rows"]):
            yv, yerr = normalize_height(rdict.get("y_m"))
            if yerr == "height_outside_float32":
                return _inconclusive("height_outside_float32")
            if yv is None or not _is_finite_num(rdict.get("sea_b")):
                return _inconclusive("missing_grid_cell_values")
            sb = float(rdict["sea_b"])
            if not _sea_class_exact(yv, sb, sea_level_m):
                return _inconclusive("invalid_sea_classification")
            grid_samples[(r_glob, c_chunk + k_col)] = (yv, sb)
            if sb == 0.0:
                land_heights.append(yv)

    for idx_p, oid in enumerate(patch_op_ids):
        op = ops.get(oid)
        if op is None or op["verb"] != "map_world_read" or op["status"] != "done":
            return _inconclusive("missing_patch_read_op")
        u_args = op["args"]
        u_read = op["read"]
        if u_args["str"].get("mode_id") != "patch_row" or u_read["str"].get("mode_id") != "patch_row":
            return _inconclusive("invalid_patch_read_mode")
        if u_read["str"].get("world_name") != "chernarusplus":
            return _inconclusive("world_name_mismatch")
        for req_nk in ("x0_m", "z0_m", "step_m", "row_n", "chunk_n"):
            if not _is_finite_num(u_args["num"].get(req_nk)):
                return _inconclusive("missing_world_read_args")
        for req_nk in ("world_size_m", "sea_level_m", "x0_m", "z0_m", "step_m", "row_n", "tick_ms", "frame"):
            if not _is_finite_num(u_read["num"].get(req_nk)):
                return _inconclusive("missing_world_read_scalars")
        if abs(float(u_read["num"]["world_size_m"]) - 15360.0) > 1e-3:
            return _inconclusive("world_geometry_mismatch")
        tide_reads.append(u_read["num"].get("sea_level_m"))
        tide_ticks_ms.append(u_read["num"].get("tick_ms"))

        p_idx = idx_p // 32
        rem = idx_p % 32
        r_loc = rem // 2
        c_chunk = (rem % 2) * 8
        pid = PATCH_IDS[p_idx]
        roi_px = reconstructed_certified[pid]["roi_px"]
        exp_row_n = p_idx * 16 + r_loc
        exp_x0 = 3.75 * float(roi_px[0] + c_chunk)
        exp_z0 = 15360.0 - 3.75 * float(roi_px[1] + r_loc)
        if (
            _exact_int(u_args["num"].get("row_n")) != exp_row_n
            or _exact_int(u_args["num"].get("chunk_n")) != 8
            or not _same_num(u_args["num"].get("x0_m"), exp_x0, 1e-3)
            or not _same_num(u_args["num"].get("z0_m"), exp_z0, 1e-3)
            or not _same_num(u_args["num"].get("step_m"), 3.75, 1e-6)
            or len(u_read["rows"]) != 8
        ):
            return _inconclusive("patch_read_coordinates_mismatch")

        for same_k in ("x0_m", "z0_m", "step_m", "row_n"):
            if not _same_num(u_read["num"].get(same_k), float(u_args["num"][same_k]), 1e-6):
                return _inconclusive("patch_read_coordinates_mismatch")

        for k_col, rdict in enumerate(u_read["rows"]):
            yv, yerr = normalize_height(rdict.get("y_m"))
            if yerr == "height_outside_float32":
                return _inconclusive("height_outside_float32")
            if yv is None or not _is_finite_num(rdict.get("sea_b")):
                return _inconclusive("missing_patch_cell_values")
            sb = float(rdict["sea_b"])
            if not _sea_class_exact(yv, sb, sea_level_m):
                return _inconclusive("invalid_sea_classification")
            patch_samples[(p_idx, r_loc, c_chunk + k_col)] = (yv, sb)
            if sb == 0.0:
                land_heights.append(yv)

    if not _sea_tide_sequence_ok(tide_reads, sea_level_m, tide_ticks_ms):
        return _inconclusive("world_geometry_mismatch")

    if len(grid_samples) != 1024 or len(patch_samples) != 1536:
        return _inconclusive("incomplete_world_read_samples")

    rng_obs, rel_err = relief_luma_range(land_heights)
    if rel_err is not None or rng_obs is None:
        return _inconclusive(rel_err or "degenerate_relief_range")
    y_min_obs, y_max_obs = rng_obs

    # Decodificar y validar PNG
    png_rows, png_err = decode_and_validate_png(png_path, 4096, 4096)
    png_sha_actual = f03_common.sha256_file_hex(png_path)

    # Reconstruir rasgos en imagen y mundo para los 6 puntos desde las 256 muestras de map_world_read
    rebuilt_world_features: dict[str, dict] = {}
    detected_img_features: dict[str, tuple[float, float]] = {}
    for p_idx, pid in enumerate(PATCH_IDS):
        cert_info = reconstructed_certified[pid]
        p_256 = [patch_samples[(p_idx, r, c)] for r in range(16) for c in range(16)]
        w_feat = locate_world_feature_from_patch(
            p_256, cert_info["world_roi_m"], cert_info["feature_kind"], sea_level_m
        )
        if w_feat is None:
            return _inconclusive("missing_independent_correspondence")
        rebuilt_world_features[pid] = w_feat
        if png_rows is not None:
            i_feat = detect_image_feature(png_rows, cert_info["roi_px"], cert_info["feature_kind"])
            if i_feat is None:
                return _inconclusive("missing_independent_correspondence")
            detected_img_features[pid] = i_feat

    # Extraer y validar existencia de las ordenes de los pasos 2..6
    cal_ops: dict[str, dict] = {}
    for oid in steps_by_name["calibrate_C1_C3"]["op_ids"]:
        op = ops[oid]
        if op["verb"] == "map_feature_locate":
            pid = op["args"]["str"].get("point_id", "")
            cal_ops[pid] = op
    if set(cal_ops.keys()) != set(CAL_IDS):
        return _inconclusive("missing_calibration_ops")

    ver_locate_ops: dict[str, dict] = {}
    ver_place_ops: dict[str, dict] = {}
    for oid in steps_by_name["verify_and_place_V1_V3"]["op_ids"]:
        op = ops[oid]
        pid = op["args"]["str"].get("point_id", "")
        if op["verb"] == "map_feature_locate":
            ver_locate_ops[pid] = op
        elif op["verb"] == "map_place_ground":
            ver_place_ops[pid] = op
    if set(ver_locate_ops.keys()) != set(VER_IDS) or set(ver_place_ops.keys()) != set(VER_IDS):
        return _inconclusive("missing_verification_ops")

    pground_ops = [ops[oid] for oid in steps_by_name["place_ground_P_GROUND"]["op_ids"] if ops[oid]["verb"] == "map_place_ground"]
    if len(pground_ops) != 1 or pground_ops[0]["args"]["str"].get("point_id") != "P_GROUND":
        return _inconclusive("missing_p_ground_op")
    pground_op = pground_ops[0]

    inv_ops: dict[str, dict] = {}
    for oid in steps_by_name["neg_inverted_axis"]["op_ids"]:
        op = ops[oid]
        if op["verb"] == "map_feature_locate":
            pid = op["args"]["str"].get("point_id", "")
            inv_ops[pid] = op
    if set(inv_ops.keys()) != set(VER_IDS):
        return _inconclusive("missing_neg_inverted_axis_ops")

    pout_ops = [ops[oid] for oid in steps_by_name["neg_out_of_map"]["op_ids"] if ops[oid]["verb"] == "map_place_ground"]
    pbridge_ops = [ops[oid] for oid in steps_by_name["neg_bridge"]["op_ids"] if ops[oid]["verb"] == "map_place_ground"]
    proof_ops = [ops[oid] for oid in steps_by_name["neg_roof"]["op_ids"] if ops[oid]["verb"] == "map_place_ground"]
    if (
        len(pout_ops) != 1
        or pout_ops[0]["args"]["str"].get("point_id") != "P_OUT"
        or len(pbridge_ops) != 1
        or pbridge_ops[0]["args"]["str"].get("point_id") != "P_BRIDGE"
        or len(proof_ops) != 1
        or proof_ops[0]["args"]["str"].get("point_id") != "P_ROOF"
    ):
        return _inconclusive("missing_negative_placement_ops")
    pout_op = pout_ops[0]
    pbridge_op = pbridge_ops[0]
    proof_op = proof_ops[0]

    # Verificar que todas las ordenes map_feature_locate y map_place_ground tienen sus escalares crudos completos (E9)
    req_locate_nk = (
        "req_x_m",
        "req_z_m",
        "srv_feature_found_b",
        "srv_x_m",
        "srv_y_m",
        "srv_z_m",
        "prominence_m",
        "err_xz_m",
        "err_reflected_z_m",
        "tick_ms",
        "frame",
    )
    req_locate_sk = ("point_id", "mode_id", "decision_id", "reject_reason_id")
    for loc_op in list(cal_ops.values()) + list(ver_locate_ops.values()) + list(inv_ops.values()):
        if loc_op["status"] != "done":
            return _inconclusive("locate_op_not_done")
        for sk_k in req_locate_sk:
            if not isinstance(loc_op["read"]["str"].get(sk_k), str):
                return _inconclusive(f"missing_locate_str:{sk_k}")
        for nk_k in req_locate_nk:
            if not _is_finite_num(loc_op["read"]["num"].get(nk_k)):
                return _inconclusive(f"missing_locate_num:{nk_k}")
        if float(loc_op["read"]["num"]["srv_feature_found_b"]) != 1.0:
            return _inconclusive("missing_independent_correspondence")
        if len(loc_op["read"]["rows"]) != 2:
            return _inconclusive("missing_locate_audit_rows")
        for rdict in loc_op["read"]["rows"]:
            for col_k in ("sx_m", "sz_m", "y_m", "sea_b"):
                if not _is_finite_num(rdict.get(col_k)):
                    return _inconclusive(f"missing_locate_row_col:{col_k}")

    req_place_nk = (
        "req_x_m",
        "req_z_m",
        "terrain_y_m",
        "road_y_m",
        "ray_hit_b",
        "hit_y_m",
        "seq_pre_n",
        "seq_post_n",
        "ent_id_n",
        "obs_x_m",
        "obs_y_m",
        "obs_z_m",
        "bbox_min_y_m",
        "bbox_max_y_m",
        "obs_surf_y_m",
        "pre_count_n",
        "post_count_n",
        "tick_ms",
        "frame",
    )
    req_place_sk = ("point_id", "decision_id", "reject_reason_id", "hit_class_id", "obs_class_id")
    for pl_op in list(ver_place_ops.values()) + [pground_op, pout_op, pbridge_op, proof_op]:
        if pl_op["status"] != "done":
            return _inconclusive("place_op_not_done")
        for sk_k in req_place_sk:
            if not isinstance(pl_op["read"]["str"].get(sk_k), str):
                return _inconclusive(f"missing_place_str:{sk_k}")
        for nk_k in req_place_nk:
            if not _is_finite_num(pl_op["read"]["num"].get(nk_k)):
                return _inconclusive(f"missing_place_num:{nk_k}")

    # Enmienda 24-nov, punto 1: D3 se decide con la lectura de la propia
    # corrida, este o no verificada la superficie.  En P_BRIDGE (MAP-06) vale la
    # rama de la carretera (brief:220); en P_ROOF (MAP-07), el rayo con clase
    # (brief:221).  Si la lectura no es elevada, toda la parte es INCONCLUSO con
    # el punto (brief:209).
    b_num = pbridge_op["read"]["num"]
    b_hit_cls = pbridge_op["read"]["str"]["hit_class_id"]
    b_elevated = (float(b_num["road_y_m"]) - float(b_num["terrain_y_m"]) > 0.25) or (
        float(b_num["ray_hit_b"]) == 1.0 and float(b_num["hit_y_m"]) - float(b_num["terrain_y_m"]) > 0.25
    )
    if not b_elevated:
        return _inconclusive("fixture_surface_mismatch:P_BRIDGE")
    r_num = proof_op["read"]["num"]
    r_hit_cls = proof_op["read"]["str"]["hit_class_id"]
    r_elevated = (
        float(r_num["ray_hit_b"]) == 1.0
        and float(r_num["hit_y_m"]) - float(r_num["terrain_y_m"]) > 0.25
        and r_hit_cls != ""
    )
    if not r_elevated:
        return _inconclusive("fixture_surface_mismatch:P_ROOF")

    checks_out: list[dict[str, str]] = []
    metrics_out: dict[str, object] = {
        "y_min_m": y_min_obs,
        "y_max_m": y_max_obs,
        "historical_wire_cap": historical_wire_cap,
    }

    # =========================================================================
    # MAP-01: Imagen local integra, reconstruccion 4096x4096 y sin teselas externas
    # =========================================================================
    map01_ok = True
    map01_detail = "ok"
    if png_rows is None:
        map01_ok = False
        map01_detail = png_err
    elif provenance.get("schema") != "dsbx.map.provenance.v4":
        map01_ok = False
        map01_detail = "invalid_provenance_schema"
    elif provenance.get("image_sha256") != png_sha_actual:
        map01_ok = False
        map01_detail = "image_sha256_mismatch"
    elif provenance.get("crs") != "CRS.Simple":
        map01_ok = False
        map01_detail = "invalid_crs"
    elif provenance.get("tile_urls") != [] or provenance.get("external_domains") != []:
        map01_ok = False
        map01_detail = "tiles_or_domains_present"
    elif source_kind not in ("mod_relief_plan_b", "dayz_tools_sat"):
        map01_ok = False
        map01_detail = "invalid_source_kind"
    elif not _same_num(provenance.get("y_min_m"), y_min_obs, 1e-12) or not _same_num(
        provenance.get("y_max_m"), y_max_obs, 1e-12
    ):
        map01_ok = False
        map01_detail = "provenance_luma_range_mismatch"
    else:
        # Calcular sigma_luma y reconstruccion completa 4096x4096 en Plan B
        total_px = 4096 * 4096
        sum_luma = 0
        sum_sq_luma = 0
        for row_b in png_rows:
            s_r = sum(row_b)
            sum_luma += s_r
            sum_sq_luma += sum(x * x for x in row_b)
        mean_luma = sum_luma / float(total_px)
        var_luma = max(0.0, (sum_sq_luma / float(total_px)) - mean_luma * mean_luma)
        sigma_luma = math.sqrt(var_luma)
        metrics_out["sigma_luma"] = round(sigma_luma, 4)

        if sigma_luma < 5.0:
            map01_ok = False
            map01_detail = f"low_sigma_luma:{sigma_luma:.3f}"
        elif source_kind == "mod_relief_plan_b":
            # Construir tabla de luminancia de fondo 32x32 y bloques de 16x16
            bg_rows_bytes: list[bytes] = []
            for r_g in range(32):
                line_ba = bytearray(4096)
                for c_g in range(32):
                    yv, sb = grid_samples[(r_g, c_g)]
                    l_val = quantize_luma(yv, sb, y_min_obs, y_max_obs)
                    c_start = c_g * 128
                    line_ba[c_start : c_start + 128] = bytes([l_val]) * 128
                bg_rows_bytes.append(bytes(line_ba))

            rec_rows: list[bytearray] = [bytearray(bg_rows_bytes[v // 128]) for v in range(4096)]
            for p_idx, pid in enumerate(PATCH_IDS):
                u0, v0, _, _ = reconstructed_certified[pid]["roi_px"]
                for r_l in range(16):
                    row_target = rec_rows[v0 + r_l]
                    for c_l in range(16):
                        yv, sb = patch_samples[(p_idx, r_l, c_l)]
                        row_target[u0 + c_l] = quantize_luma(yv, sb, y_min_obs, y_max_obs)

            mismatch_px = 0
            max_abs_err = 0
            for v in range(4096):
                p_row = png_rows[v]
                r_row = rec_rows[v]
                if p_row != r_row:
                    for u in range(4096):
                        diff = abs(p_row[u] - r_row[u])
                        if diff > 0:
                            mismatch_px += 1
                            if diff > max_abs_err:
                                max_abs_err = diff

            diff_flipped_sum = 0
            for v in range(4096):
                p_row = png_rows[v]
                f_row = png_rows[4095 - v]
                if p_row != f_row:
                    diff_flipped_sum += sum(abs(a - b) for a, b in zip(p_row, f_row))
            mean_abs_diff_flipped = diff_flipped_sum / float(total_px)

            metrics_out["full_raster_mismatch_px"] = mismatch_px
            metrics_out["max_raster_abs_err"] = max_abs_err
            metrics_out["mean_abs_diff_flipped"] = round(mean_abs_diff_flipped, 4)

            if mismatch_px != 0 or max_abs_err != 0:
                map01_ok = False
                map01_detail = f"full_raster_mismatch_px:{mismatch_px}"
            elif mean_abs_diff_flipped < 15.0:
                map01_ok = False
                map01_detail = f"low_mean_abs_diff_flipped:{mean_abs_diff_flipped:.3f}"

    checks_out.append({"id": "MAP-01", "status": "pass" if map01_ok else "fail", "detail": map01_detail})

    # =========================================================================
    # MAP-02: Calibracion afin C1..C3, recalculo 256 muestras y verificacion V1..V3 < 10 m
    # =========================================================================
    map02_ok = True
    map02_detail = "ok"
    a_ok: list[list[float]] | None = None
    b_ok: list[float] | None = None

    if set(CAL_IDS) & set(VER_IDS):
        map02_ok = False
        map02_detail = "calibration_verification_overlap"
    elif len(detected_img_features) != 6:
        map02_ok = False
        map02_detail = "image_features_unavailable"
    else:
        # Verificar correspondencia en imagen (<= 1.5 px de certified) y recálculo de 256 muestras en los 6 puntos
        for p_idx, pid in enumerate(PATCH_IDS):
            cert_info = reconstructed_certified[pid]
            u_img, v_img = detected_img_features[pid]
            img_err_px = math.hypot(u_img - cert_info["certified_u_px"], v_img - cert_info["certified_v_px"])
            if img_err_px > 1.5:
                map02_ok = False
                map02_detail = f"img_feature_drift:{pid}:{img_err_px:.3f}"
                break

            loc_op = cal_ops[pid] if pid in CAL_IDS else ver_locate_ops[pid]
            exp_mode = "calibrate" if pid in CAL_IDS else "verify"
            exp_dec = "located" if pid in CAL_IDS else "verified"
            l_str = loc_op["read"]["str"]
            l_num = loc_op["read"]["num"]
            l_args = loc_op["args"]
            if l_str.get("mode_id") != exp_mode or l_str.get("decision_id") != exp_dec or l_str.get("reject_reason_id") != "":
                map02_ok = False
                map02_detail = f"locate_decision_failed:{pid}:{l_str.get('decision_id')}:{l_str.get('reject_reason_id')}"
                break

            # La orden emitida y su respuesta tienen que hablar del mismo punto,
            # del mismo rasgo y del mismo modo: no se acepta un eco cambiado.
            if (
                l_args["str"].get("point_id") != pid
                or l_args["str"].get("feature_kind") != cert_info["feature_kind"]
                or l_args["str"].get("mode_id") != exp_mode
                or l_str.get("point_id") != pid
            ):
                map02_ok = False
                map02_detail = f"locate_order_mismatch:{pid}"
                break
            roi_x_min, roi_z_min, roi_x_max, roi_z_max = cert_info["world_roi_m"]
            if not (
                _same_num(l_args["num"].get("x_min_m"), roi_x_min, 1e-3)
                and _same_num(l_args["num"].get("z_min_m"), roi_z_min, 1e-3)
                and _same_num(l_args["num"].get("x_max_m"), roi_x_max, 1e-3)
                and _same_num(l_args["num"].get("z_max_m"), roi_z_max, 1e-3)
            ):
                map02_ok = False
                map02_detail = f"locate_roi_mismatch:{pid}"
                break

            if pid in CAL_IDS:
                if "req_x_m" in l_args["num"] or "req_z_m" in l_args["num"]:
                    map02_ok = False
                    map02_detail = f"calibrate_had_req_coords:{pid}"
                    break
                if not (_same_num(l_num.get("req_x_m"), 0.0, 1e-6) and _same_num(l_num.get("req_z_m"), 0.0, 1e-6)):
                    map02_ok = False
                    map02_detail = f"calibrate_req_not_zero:{pid}"
                    break
            else:
                arg_req_x = l_args["num"].get("req_x_m")
                arg_req_z = l_args["num"].get("req_z_m")
                if not (_is_finite_num(arg_req_x) and _is_finite_num(arg_req_z)):
                    map02_ok = False
                    map02_detail = f"verify_missing_req_args:{pid}"
                    break
                if not (
                    _same_num(l_num.get("req_x_m"), float(arg_req_x), 1e-6)
                    and _same_num(l_num.get("req_z_m"), float(arg_req_z), 1e-6)
                ):
                    map02_ok = False
                    map02_detail = f"verify_req_echo_mismatch:{pid}"
                    break

            w_rec = rebuilt_world_features[pid]

            # BLOQ 5: testigo independiente de la altura en las coordenadas del
            # rasgo.  Las muestras crudas de la corrida se contrastan con la
            # captura certificadora congelada antes de compararlas con lo que la
            # propia evidencia declara.  Desplazar a la vez las alturas del
            # parche, del localizador y de la colocacion no puede pasar.
            if abs(float(w_rec["srv_y_m"]) - float(cert_info["certified_y_m"])) > 0.02:
                map02_ok = False
                map02_detail = f"patch_vs_certified_height_mismatch:{pid}"
                break

            srv_x = float(l_num["srv_x_m"])
            srv_y = float(l_num["srv_y_m"])
            srv_z = float(l_num["srv_z_m"])
            prom = float(l_num["prominence_m"])
            if (
                abs(srv_x - float(w_rec["srv_x_m"])) > 0.02
                or abs(srv_y - float(w_rec["srv_y_m"])) > 0.02
                or abs(srv_z - float(w_rec["srv_z_m"])) > 0.02
                or abs(prom - float(w_rec["prominence_m"])) > 0.02
            ):
                map02_ok = False
                map02_detail = f"srv_vs_patch256_mismatch:{pid}"
                break

            # Comprobar que las 2 filas de auditoria pertenecen a las 256 muestras del parche
            x_min, z_min, x_max, z_max = cert_info["world_roi_m"]
            patch_cells_set = [
                (
                    x_min + 3.75 * float(c),
                    z_max - 3.75 * float(r),
                    patch_samples[(p_idx, r, c)][0],
                    patch_samples[(p_idx, r, c)][1],
                )
                for r in range(16)
                for c in range(16)
            ]
            rows_in_patch = True
            for a_row in loc_op["read"]["rows"]:
                sx = float(a_row["sx_m"])
                sz = float(a_row["sz_m"])
                sy = float(a_row["y_m"])
                sb = float(a_row["sea_b"])
                if not any(
                    abs(sx - px) <= 0.02 and abs(sz - pz) <= 0.02 and abs(sy - py) <= 1e-4 and sb == psb
                    for px, pz, py, psb in patch_cells_set
                ):
                    rows_in_patch = False
                    break
            if not rows_in_patch:
                map02_ok = False
                map02_detail = f"audit_rows_not_in_patch:{pid}"
                break

            # Verificar especifica correspondencia de las 2 filas de auditoria (borde/interior o k*-1/k*)
            row0, row1 = loc_op["read"]["rows"][0], loc_op["read"]["rows"][1]
            if cert_info["feature_kind"] == "relief_peak":
                if (
                    abs(float(row0["y_m"]) - float(w_rec["y_border_m"])) > 1e-4
                    or abs(float(row1["y_m"]) - float(w_rec["srv_y_m"])) > 1e-4
                ):
                    map02_ok = False
                    map02_detail = f"peak_audit_rows_mismatch:{pid}"
                    break
            else:
                ap0, ap1 = w_rec["audit_pair"]
                if (
                    abs(float(row0["sx_m"]) - ap0[0]) > 0.02
                    or abs(float(row0["sz_m"]) - ap0[1]) > 0.02
                    or float(row0["sea_b"]) != 0.0
                    or abs(float(row1["sx_m"]) - ap1[0]) > 0.02
                    or abs(float(row1["sz_m"]) - ap1[1]) > 0.02
                    or float(row1["sea_b"]) != 1.0
                ):
                    map02_ok = False
                    map02_detail = f"coast_audit_rows_mismatch:{pid}"
                    break

            dist_cert = math.hypot(srv_x - cert_info["certified_x_m"], srv_z - cert_info["certified_z_m"])
            if dist_cert > 3.75:
                map02_ok = False
                map02_detail = f"srv_vs_certified_drift:{pid}:{dist_cert:.3f}"
                break

        if map02_ok:
            c_px = [detected_img_features[cid] for cid in CAL_IDS]
            c_world = [
                (float(cal_ops[cid]["read"]["num"]["srv_x_m"]), float(cal_ops[cid]["read"]["num"]["srv_z_m"]))
                for cid in CAL_IDS
            ]
            delta_px = abs(det_2d(c_px[0], c_px[1], c_px[2]))
            delta_m = abs(det_2d(c_world[0], c_world[1], c_world[2]))
            metrics_out["cal_delta_px2"] = round(delta_px, 4)
            metrics_out["cal_delta_m2"] = round(delta_m, 4)
            if delta_px < 1e-6 or delta_m < 1e-6:
                map02_ok = False
                map02_detail = "collinear_calibration_points"
            else:
                fit = solve_affine_2d(c_px, c_world)
                if fit is None:
                    map02_ok = False
                    map02_detail = "singular_affine_fit"
                else:
                    a_ok, b_ok = fit
                    det_a = a_ok[0][0] * a_ok[1][1] - a_ok[0][1] * a_ok[1][0]
                    if not (a_ok[0][0] > 0.0 and a_ok[1][1] < 0.0 and det_a < 0.0):
                        map02_ok = False
                        map02_detail = "invalid_affine_orientation"
                    else:
                        max_verify_err = 0.0
                        for vid in VER_IDS:
                            u_v, v_v = detected_img_features[vid]
                            x_hat, z_hat = apply_affine_2d(a_ok, b_ok, u_v, v_v)
                            v_op = ver_locate_ops[vid]
                            v_num = v_op["read"]["num"]
                            v_args = v_op["args"]
                            # Coordenadas pedidas: de la orden, no del eco de la respuesta.
                            req_x = float(v_args["num"]["req_x_m"])
                            req_z = float(v_args["num"]["req_z_m"])
                            if not (
                                _same_num(v_num.get("req_x_m"), req_x, 1e-6)
                                and _same_num(v_num.get("req_z_m"), req_z, 1e-6)
                            ):
                                map02_ok = False
                                map02_detail = f"verify_req_echo_mismatch:{vid}"
                                break
                            srv_x = float(v_num["srv_x_m"])
                            srv_z = float(v_num["srv_z_m"])
                            cert_x = reconstructed_certified[vid]["certified_x_m"]
                            cert_z = reconstructed_certified[vid]["certified_z_m"]

                            # La orden enviada en verify debe corresponder a la proyeccion evaluada y caer a < 10 m
                            err_req_vs_hat = math.hypot(req_x - x_hat, req_z - z_hat)
                            err_hat_srv = math.hypot(x_hat - srv_x, z_hat - srv_z)
                            err_hat_cert = math.hypot(x_hat - cert_x, z_hat - cert_z)
                            err_req_srv = math.hypot(req_x - srv_x, req_z - srv_z)
                            err_req_cert = math.hypot(req_x - cert_x, req_z - cert_z)
                            max_verify_err = max(max_verify_err, err_hat_srv, err_hat_cert, err_req_srv, err_req_cert)
                            if (
                                err_req_vs_hat > 0.05
                                or err_hat_srv >= 10.0
                                or err_hat_cert >= 10.0
                                or err_req_srv >= 10.0
                                or err_req_cert >= 10.0
                            ):
                                map02_ok = False
                                map02_detail = f"verify_error_exceeded:{vid}:{max(err_req_srv, err_hat_srv):.3f}"
                                break
                        metrics_out["max_verify_err_xz_m"] = round(max_verify_err, 4)

    # Incluso si MAP-02 fallo en V1..V3, resolver (A, b) sano sobre C1..C3 si es posible para evaluar MAP-04
    if a_ok is None and len(detected_img_features) == 6:
        c_px_try = [detected_img_features[cid] for cid in CAL_IDS]
        c_world_try = [
            (float(cal_ops[cid]["read"]["num"]["srv_x_m"]), float(cal_ops[cid]["read"]["num"]["srv_z_m"]))
            for cid in CAL_IDS
        ]
        if abs(det_2d(c_px_try[0], c_px_try[1], c_px_try[2])) >= 1e-6 and abs(det_2d(c_world_try[0], c_world_try[1], c_world_try[2])) >= 1e-6:
            fit_try = solve_affine_2d(c_px_try, c_world_try)
            if fit_try is not None:
                a_ok, b_ok = fit_try

    checks_out.append({"id": "MAP-02", "status": "pass" if map02_ok else "fail", "detail": map02_detail})

    # =========================================================================
    # MAP-03: Colocacion de plantilla en suelo en V1..V3 y P_GROUND (< 0.2 m, N29)
    # =========================================================================
    map03_ok = True
    map03_status = "pass"
    map03_detail = "ok"
    place_positive_ops = [(vid, ver_place_ops[vid]) for vid in VER_IDS] + [("P_GROUND", pground_op)]
    place_negative_ops = [("P_OUT", pout_op), ("P_BRIDGE", pbridge_op), ("P_ROOF", proof_op)]
    seq_posts: list[int] = []
    max_contact_err = 0.0

    # Testigo congelado de la caja de la plantilla: la colocacion certificada en
    # P_GROUND conserva su lectura de ClippingInfo.  La misma clase debe producir
    # la misma caja en todas las colocaciones (BLOQ 5: una caja que "compensa" la
    # altura cambia con el terreno y delata la fabricacion).
    pg_cert_read = wire.unpack_payload(
        cert_cap["surfaces"]["P_GROUND"]["place_ground_op"]["result"]["read"]
    )
    cert_box_min_y = float(pg_cert_read["num"]["bbox_min_y_m"])
    cert_box_max_y = float(pg_cert_read["num"]["bbox_max_y_m"])

    # N23: contadores exactos (no redondeados), no negativos y continuos durante
    # toda la sesion, incluidos los rechazos.  Se recorren en orden de emision y
    # se juzgan todos los ``map_place_ground`` de la parte, no solo los siete
    # evaluados: un intento extra con contadores rotos no puede pasar inadvertido.
    counters_ok = True
    counters_detail = "ok"
    prev_post: int | None = None
    all_place_ops = sorted(
        (op for op in ops.values() if op.get("verb") == "map_place_ground"),
        key=lambda op: float(op["enq_row"].get("t_ms", 0.0)),
    )
    for cop in all_place_ops:
        cpid = cop["args"]["str"].get("point_id", cop["op_id"])
        exact_vals: dict[str, int] = {}
        for ck in ("seq_pre_n", "seq_post_n", "ent_id_n", "pre_count_n", "post_count_n"):
            cval = _exact_int(cop["read"]["num"].get(ck))
            if cval is None or cval < 0:
                counters_ok = False
                counters_detail = f"non_exact_counter:{cpid}:{ck}"
                break
            exact_vals[ck] = cval
        if not counters_ok:
            break

        # Enmienda 24-nov, punto 3: la identidad de un objeto del censo es una
        # referencia de sesion (``ref_n``), no ``GetID`` (que colisiona por
        # encima de 2^24 en float32).  ``read.nk`` lleva ``own_ref_n``,
        # ``delete_frame_n``, ``post_frame_n`` y ``census_ids_b``; las filas
        # llevan ``id_n``, ``ref_n`` y ``phase_s``.  Una orden que crea solo da
        # PASA con identidad de sesion y con el censo de un frame posterior al
        # borrado (post1); con el censo del mismo frame es INCONCLUSO.
        cnum = cop["read"]["num"]
        census_rows = cop["read"].get("rows") or []
        marker = cnum.get("census_ids_b")
        has_census = False
        if marker is not None:
            if marker not in (0.0, 1.0):
                counters_ok = False
                counters_detail = f"non_boolean:{cpid}:census_ids_b"
                break
            if marker == 1.0:
                has_census = True
        if census_rows:
            has_census = True
        if not has_census:
            map03_ok = False
            map03_status = "missing"
            map03_detail = f"cleanup_census_missing:{cpid}"
            break

        def _opt_int(name: str) -> tuple[int | None, bool]:
            if name not in cnum:
                return (None, False)
            return (_exact_int(cnum.get(name)), True)

        own_ref, own_present = _opt_int("own_ref_n")
        del_frame, del_present = _opt_int("delete_frame_n")
        post_frame, post_present = _opt_int("post_frame_n")

        malformed = False
        if own_present and (own_ref is None or own_ref < 0):
            malformed = True
        if del_present and (del_frame is None or del_frame < 0):
            malformed = True
        if post_present and (post_frame is None or post_frame < 0):
            malformed = True
        pre_refs: list[int] = []
        post_refs: list[int] = []
        pre_ids: list[int] = []
        post_ids: list[int] = []
        seen_pre_ref: set[int] = set()
        seen_post_ref: set[int] = set()
        rows_all_ref = True
        if not malformed:
            for crow in census_rows:
                if not isinstance(crow, dict) or "id_n" not in crow or "phase_s" not in crow:
                    malformed = True
                    break
                id_val = _exact_int(crow.get("id_n"))
                phase = crow.get("phase_s")
                if id_val is None or id_val < 0 or phase not in ("pre", "post"):
                    malformed = True
                    break
                if "ref_n" not in crow:
                    rows_all_ref = False
                else:
                    ref_val = _exact_int(crow.get("ref_n"))
                    if ref_val is None or ref_val < 1:
                        malformed = True
                        break
                    if phase == "pre":
                        if ref_val in seen_pre_ref:
                            malformed = True
                            break
                        seen_pre_ref.add(ref_val)
                        pre_refs.append(ref_val)
                    else:
                        if ref_val in seen_post_ref:
                            malformed = True
                            break
                        seen_post_ref.add(ref_val)
                        post_refs.append(ref_val)
                if phase == "pre":
                    pre_ids.append(id_val)
                else:
                    post_ids.append(id_val)
        if not malformed and own_present and own_ref is not None and own_ref in seen_pre_ref:
            malformed = True
        if malformed:
            counters_ok = False
            counters_detail = f"invalid_census_identity:{cpid}"
            break

        if len(pre_ids) != exact_vals["pre_count_n"] or len(post_ids) != exact_vals["post_count_n"]:
            counters_ok = False
            counters_detail = f"census_identity_count_mismatch:{cpid}"
            break

        # Comparacion por referencia si todas las filas la llevan; si no, por
        # ``id_n`` (formato de la r7).
        use_refs = bool(census_rows) and rows_all_ref
        pre_c = Counter(pre_refs if use_refs else pre_ids)
        post_c = Counter(post_refs if use_refs else post_ids)
        # r12: el recuento menor en el post tiene motivo propio y se comprueba
        # antes de la identidad para que no quede tapado por identity_lost.
        if exact_vals["post_count_n"] < exact_vals["pre_count_n"]:
            counters_ok = False
            counters_detail = f"cleanup_count_mismatch:{cpid}:{exact_vals['pre_count_n']}->{exact_vals['post_count_n']}"
            break
        if pre_c - post_c:
            counters_ok = False
            counters_detail = f"cleanup_identity_lost:{cpid}"
            break

        has_creation = exact_vals["seq_post_n"] == exact_vals["seq_pre_n"] + 1
        if not has_creation:
            # Sin creacion: ``pre`` y ``post`` iguales (por referencia si la hay;
            # si no, por ``id_n``).  Un objeto de mas es un resto ajeno.
            extra = post_c - pre_c
            if extra:
                counters_ok = False
                counters_detail = f"cleanup_leaked_object:{cpid}:{sorted(extra.elements())}"
                break
        else:
            session_identity = (
                own_present
                and own_ref is not None
                and own_ref >= 1
                and del_present
                and del_frame is not None
                and post_present
                and post_frame is not None
                and rows_all_ref
            )
            if not session_identity:
                if exact_vals["post_count_n"] > exact_vals["pre_count_n"] + 1:
                    counters_ok = False
                    counters_detail = f"cleanup_count_mismatch:{cpid}:{exact_vals['pre_count_n']}->{exact_vals['post_count_n']}"
                    break
                map03_ok = False
                map03_status = "missing"
                map03_detail = f"cleanup_identity_unproven:{cpid}"
                break
            if post_frame < del_frame:
                counters_ok = False
                counters_detail = f"post_census_before_delete:{cpid}"
                break
            if post_frame == del_frame:
                map03_ok = False
                map03_status = "missing"
                map03_detail = f"post_census_same_frame:{cpid}"
                break
            if own_ref in post_refs:
                counters_ok = False
                counters_detail = f"cleanup_own_object_remains:{cpid}:{own_ref}"
                break
            leaked = [r for r in post_refs if r not in seen_pre_ref]
            if leaked:
                counters_ok = False
                counters_detail = f"cleanup_leaked_object:{cpid}:{sorted(leaked)}"
                break
            if exact_vals["pre_count_n"] != exact_vals["post_count_n"]:
                counters_ok = False
                counters_detail = f"cleanup_count_mismatch:{cpid}:{exact_vals['pre_count_n']}->{exact_vals['post_count_n']}"
                break
        if prev_post is not None and exact_vals["seq_pre_n"] != prev_post:
            counters_ok = False
            counters_detail = f"spawn_seq_not_continuous:{cpid}:{exact_vals['seq_pre_n']}!={prev_post}"
            break
        prev_post = exact_vals["seq_post_n"]

    if not counters_ok:
        map03_ok = False
        map03_detail = counters_detail

    for pid, pop in place_positive_ops if map03_ok else []:
        p_str = pop["read"]["str"]
        p_num = pop["read"]["num"]
        p_args = pop["args"]
        seq_pre = _exact_int(p_num.get("seq_pre_n"))
        seq_post = _exact_int(p_num.get("seq_post_n"))
        ent_id = _exact_int(p_num.get("ent_id_n"))
        pre_cnt = _exact_int(p_num.get("pre_count_n"))
        post_cnt = _exact_int(p_num.get("post_count_n"))

        # Coordenadas pedidas: de la orden emitida.  La respuesta solo puede
        # repetirlas; no se toma el eco de la respuesta como peticion.
        arg_req_x = p_args["num"].get("req_x_m")
        arg_req_z = p_args["num"].get("req_z_m")
        if not (_is_finite_num(arg_req_x) and _is_finite_num(arg_req_z)):
            map03_ok = False
            map03_detail = f"missing_req_args:{pid}"
            break
        req_x = float(arg_req_x)
        req_z = float(arg_req_z)
        if not (_same_num(p_num.get("req_x_m"), req_x, 1e-6) and _same_num(p_num.get("req_z_m"), req_z, 1e-6)):
            map03_ok = False
            map03_detail = f"place_req_echo_mismatch:{pid}"
            break
        arg_class = p_args["str"].get("class_id")
        if not isinstance(arg_class, str) or arg_class == "":
            map03_ok = False
            map03_detail = f"missing_class_args:{pid}"
            break
        if arg_class != CONTRACT_CLASS:
            map03_ok = False
            map03_detail = f"wrong_contract_class_args:{pid}:{arg_class}"
            break

        obs_x = float(p_num["obs_x_m"])
        obs_y = float(p_num["obs_y_m"])
        obs_z = float(p_num["obs_z_m"])
        bbox_min_y = float(p_num["bbox_min_y_m"])
        bbox_max_y = float(p_num["bbox_max_y_m"])
        obs_surf_y = float(p_num["obs_surf_y_m"])
        terrain_y = float(p_num["terrain_y_m"])

        if p_str.get("decision_id") != "placed" or p_str.get("reject_reason_id") != "":
            map03_ok = False
            map03_detail = f"not_placed:{pid}"
            break
        if seq_post != seq_pre + 1:
            map03_ok = False
            map03_detail = f"invalid_spawn_seq_delta:{pid}:{seq_pre}->{seq_post}"
            break
        if p_str.get("point_id") != pid or p_str.get("obs_class_id") != CONTRACT_CLASS:
            map03_ok = False
            map03_detail = f"wrong_obs_class:{pid}:{p_str.get('obs_class_id')}"
            break
        if not (bbox_max_y > bbox_min_y):
            map03_ok = False
            map03_detail = f"invalid_bbox:{pid}"
            break
        if not (_same_num(bbox_min_y, cert_box_min_y, 1e-6) and _same_num(bbox_max_y, cert_box_max_y, 1e-6)):
            map03_ok = False
            map03_detail = (
                f"box_witness_mismatch:{pid}:{bbox_min_y}/{bbox_max_y}"
                f"!={cert_box_min_y}/{cert_box_max_y}"
            )
            break
        if ent_id < 0:
            map03_ok = False
            map03_detail = f"negative_ent_id:{pid}"
            break
        if post_cnt != pre_cnt:
            map03_ok = False
            map03_detail = f"cleanup_count_mismatch:{pid}:{pre_cnt}->{post_cnt}"
            break

        horiz_req_err = math.hypot(obs_x - req_x, obs_z - req_z)
        if horiz_req_err > 0.05:
            map03_ok = False
            map03_detail = f"horizontal_req_drift:{pid}:{horiz_req_err:.4f}"
            break

        # Sol MENOR 5 (r7): todos los campos ``_b`` son booleanos exactos en
        # {0, 1} ANTES de aplicar el predicado de elevacion.  Un ``1.0000005``
        # no puede decidir la elevacion como si fuera 1.
        bool_ok = True
        for bkey, bval in p_num.items():
            if isinstance(bkey, str) and bkey.endswith("_b"):
                if not (bval == 0.0 or bval == 1.0):
                    map03_ok = False
                    map03_detail = f"non_boolean:{pid}:{bkey}"
                    bool_ok = False
                    break
        if not bool_ok:
            break
        if p_num.get("ray_hit_b") == 0.0 and p_str.get("hit_class_id", "") != "":
            map03_ok = False
            map03_detail = f"non_boolean:{pid}:hit_class_id"
            break

        # Sol 3 / brief:117: las lecturas que exigen rechazo por elevacion
        # tambien se aplican a las positivas, ya con booleanos exactos.
        elevated = (float(p_num["road_y_m"]) - terrain_y > 0.25) or (
            p_num["ray_hit_b"] == 1.0 and float(p_num["hit_y_m"]) - terrain_y > 0.25
        )
        if elevated:
            map03_ok = False
            map03_detail = f"positive_elevated_surface:{pid}"
            break

        # El contacto declarado se mide en la posicion observada contra la
        # superficie observada alli (SurfaceY(obs_x, obs_z)); se comprueba antes
        # del testigo independiente para conservar el detalle historico cuando
        # la propia sonda reconoce que no toca.
        contact_err = abs(obs_y + bbox_min_y - obs_surf_y)
        max_contact_err = max(max_contact_err, contact_err)
        if not (contact_err < 0.2):
            map03_ok = False
            map03_detail = f"contact_height_error:{pid}:{contact_err:.6f}"
            break

        # r7: la superficie independiente es la triangulacion a-d acreditada del
        # parche que contiene el punto observado.  Con la diagonal acreditada es
        # la superficie del motor, sin intervalo: el contacto es un valor.
        if pid in VER_IDS:
            cert_info = reconstructed_certified[pid]
            patch = cert_cap["patches"][pid]
            srv_x = float(ver_locate_ops[pid]["read"]["num"]["srv_x_m"])
            srv_z = float(ver_locate_ops[pid]["read"]["num"]["srv_z_m"])
            cert_x = reconstructed_certified[pid]["certified_x_m"]
            cert_z = reconstructed_certified[pid]["certified_z_m"]
            # MENOR 4: la deriva se juzga antes de interpolar.
            if math.hypot(obs_x - srv_x, obs_z - srv_z) >= 10.0 or math.hypot(obs_x - cert_x, obs_z - cert_z) >= 10.0:
                map03_ok = False
                map03_detail = f"verify_placement_drift:{pid}"
                break
            diagonal = patch.get("diagonal")
            if diagonal != "a-d":
                # Reserva: sin diagonal acreditada, el intervalo de r6.
                obs_w = patch_surface_witness(patch["samples_256"], cert_info["roi_px"], obs_x, obs_z)
                if obs_w is None:
                    map03_ok = False
                    map03_status = "missing"
                    map03_detail = f"accredited_surface_unavailable:{pid}"
                    break
                indep_surf_y, indep_eps = obs_w
                indep_contact_err = abs(obs_y + bbox_min_y - indep_surf_y)
                if indep_contact_err < 0.2:
                    pass
                elif indep_contact_err > 0.2 + indep_eps:
                    map03_ok = False
                    map03_detail = f"contact_vs_independent_surface:{pid}:{indep_contact_err:.6f}"
                    break
                else:
                    map03_ok = False
                    map03_status = "missing"
                    map03_detail = f"contact_uncertain:{pid}:{indep_contact_err:.6f}"
                    break
            else:
                indep_surf_y = accredited_patch_surface(
                    patch["samples_256"], cert_info["roi_px"], obs_x, obs_z, "a-d"
                )
                if indep_surf_y is None:
                    map03_ok = False
                    map03_status = "missing"
                    map03_detail = f"accredited_surface_unavailable:{pid}"
                    break
                indep_contact_err = abs(obs_y + bbox_min_y - indep_surf_y)
                if not (indep_contact_err < 0.2):
                    map03_ok = False
                    map03_detail = (
                        f"contact_vs_independent_surface:{pid}:{indep_contact_err:.6f}"
                    )
                    break
            # Testigo historico (sanity, no es la regla de contacto): la lectura
            # propia de la sonda no puede alejarse 1,5 m del bilineal certificado.
            expected_surf_y = interpolate_patch_surface(
                patch["samples_256"], cert_info["roi_px"], obs_x, obs_z
            )
            if expected_surf_y is not None and abs(obs_surf_y - expected_surf_y) > 1.5:
                map03_ok = False
                map03_detail = (
                    f"obs_surface_vs_interpolated_mismatch:{pid}:"
                    f"{obs_surf_y:.3f}!={expected_surf_y:.3f}"
                )
                break
            # El testigo de terreno se contrasta con la superficie a-d en la
            # posicion PEDIDA, no con la altura del rasgo.
            terr_ref = accredited_patch_surface(
                patch["samples_256"], cert_info["roi_px"], req_x, req_z, "a-d"
            )
            if terr_ref is None:
                map03_ok = False
                map03_status = "missing"
                map03_detail = f"accredited_surface_unavailable:{pid}"
                break
            if abs(terrain_y - terr_ref) > 0.2:
                map03_ok = False
                map03_detail = f"terrain_witness_mismatch:{pid}:{terrain_y:.3f}"
                break
        else:
            cap_surf = cert_cap["surfaces"]["P_GROUND"]
            pg_patch = cap_surf.get("patch")
            if not (
                _same_num(terrain_y, float(cap_surf["terrain_y_m"]), 0.05)
                and _same_num(obs_surf_y, float(cap_surf["terrain_y_m"]), 0.5)
                and _same_num(p_num.get("road_y_m"), float(cap_surf["road_y_m"]), 0.05)
                and _same_num(p_num.get("ray_hit_b"), float(cap_surf["ray_hit_b"]), 1e-6)
                and _same_num(p_num.get("hit_y_m"), float(cap_surf["hit_y_m"]), 0.05)
            ):
                map03_ok = False
                map03_detail = "pground_surface_witness_mismatch"
                break
            pground_fix = next(p for p in fixture["placement_points"] if p["point_id"] == "P_GROUND")
            if math.hypot(obs_x - float(pground_fix["req_x_m"]), obs_z - float(pground_fix["req_z_m"])) >= 10.0:
                map03_ok = False
                map03_detail = "pground_certified_drift"
                break
            if not isinstance(pg_patch, dict) or pg_patch.get("diagonal") != "a-d":
                # Reserva: sin parche acreditado, cota local por pendiente (r6).
                cap_y = float(cap_surf["terrain_y_m"])
                pground_contact_err = abs(obs_y + bbox_min_y - cap_y)
                pground_drift = math.hypot(obs_x - req_x, obs_z - req_z)
                pground_slope = local_ground_slope(grid_samples, req_x, req_z)
                pground_tol = 0.2 + pground_slope * pground_drift
                if pground_contact_err < 0.2:
                    pass
                elif pground_contact_err > pground_tol:
                    map03_ok = False
                    map03_detail = f"contact_vs_independent_surface:{pid}:{pground_contact_err:.6f}"
                    break
                else:
                    map03_ok = False
                    map03_status = "missing"
                    map03_detail = f"contact_uncertain:{pid}:{pground_contact_err:.6f}"
                    break
            else:
                indep_surf_y = accredited_patch_surface(
                    pg_patch["samples_256"], pg_patch["roi_px"], obs_x, obs_z, "a-d"
                )
                if indep_surf_y is None:
                    map03_ok = False
                    map03_status = "missing"
                    map03_detail = f"accredited_surface_unavailable:{pid}"
                    break
                indep_contact_err = abs(obs_y + bbox_min_y - indep_surf_y)
                if not (indep_contact_err < 0.2):
                    map03_ok = False
                    map03_detail = (
                        f"contact_vs_independent_surface:{pid}:{indep_contact_err:.6f}"
                    )
                    break
                terr_ref = accredited_patch_surface(
                    pg_patch["samples_256"], pg_patch["roi_px"], req_x, req_z, "a-d"
                )
                if terr_ref is None:
                    map03_ok = False
                    map03_status = "missing"
                    map03_detail = f"accredited_surface_unavailable:{pid}"
                    break
                if abs(terrain_y - terr_ref) > 0.2:
                    map03_ok = False
                    map03_detail = f"terrain_witness_mismatch:{pid}:{terrain_y:.3f}"
                    break

        # La posicion observada tiene que coincidir con la proyeccion independiente
        # del rasgo de imagen (no solo con la peticion, que podria ser un eco).
        # MENOR 5: el pin de 0,05 m no puede ser mas estricto que la cuantizacion
        # a 1/64 de N26; se admite el residuo de la pedida frente a la proyeccion.
        if a_ok is not None and b_ok is not None:
            if pid in VER_IDS:
                u_proj, v_proj = detected_img_features[pid]
            else:
                pground_fix = next(p for p in fixture["placement_points"] if p["point_id"] == "P_GROUND")
                u_proj = float(pground_fix["u_px"])
                v_proj = float(pground_fix["v_px"])
            x_proj, z_proj = apply_affine_2d(a_ok, b_ok, u_proj, v_proj)
            req_proj_err = math.hypot(req_x - x_proj, req_z - z_proj)
            proj_tol = 0.05 + min(req_proj_err, 0.05)
            if math.hypot(obs_x - x_proj, obs_z - z_proj) > proj_tol:
                map03_ok = False
                map03_detail = f"observed_position_vs_projection:{pid}"
                break

        seq_posts.append(seq_post)

    if map03_ok:
        if len(seq_posts) != 4 or any(seq_posts[i] >= seq_posts[i + 1] for i in range(3)):
            map03_ok = False
            map03_detail = "non_increasing_seq_post_n"

    metrics_out["max_contact_err_y_m"] = round(max_contact_err, 6)
    if map03_ok:
        map03_status = "pass"
    elif map03_status != "missing":
        map03_status = "fail"
    checks_out.append({"id": "MAP-03", "status": map03_status, "detail": map03_detail})

    # =========================================================================
    # MAP-04: Rechazo explicito de eje vertical invertido (neg_inverted_axis)
    # =========================================================================
    map04_ok = True
    map04_detail = "ok"
    if a_ok is None or b_ok is None:
        map04_ok = False
        map04_detail = "missing_affine_for_inverted_axis"
    else:
        a_inv, b_inv = invert_vertical_affine(a_ok, b_ok, 4096.0)
        det_inv = a_inv[0][0] * a_inv[1][1] - a_inv[0][1] * a_inv[1][0]
        if not (a_inv[1][1] > 0.0 and det_inv > 0.0):
            map04_ok = False
            map04_detail = "invalid_inverted_matrix_signs"
        else:
            for vid in VER_IDS:
                u_v, v_v = detected_img_features[vid]
                x_inv_hat, z_inv_hat = apply_affine_2d(a_inv, b_inv, u_v, v_v)
                iop = inv_ops[vid]
                i_str = iop["read"]["str"]
                i_num = iop["read"]["num"]
                i_args = iop["args"]
                cert_info = reconstructed_certified[vid]
                arg_req_x = i_args["num"].get("req_x_m")
                arg_req_z = i_args["num"].get("req_z_m")
                if not (_is_finite_num(arg_req_x) and _is_finite_num(arg_req_z)):
                    map04_ok = False
                    map04_detail = f"inv_missing_req_args:{vid}"
                    break
                req_x = float(arg_req_x)
                req_z = float(arg_req_z)
                if not (
                    _same_num(i_num.get("req_x_m"), req_x, 1e-6)
                    and _same_num(i_num.get("req_z_m"), req_z, 1e-6)
                ):
                    map04_ok = False
                    map04_detail = f"inv_req_echo_mismatch:{vid}"
                    break
                if i_args["str"].get("mode_id") != "verify" or i_args["str"].get("point_id") != vid:
                    map04_ok = False
                    map04_detail = f"inv_order_mismatch:{vid}"
                    break
                # BLOQ 3: la orden negativa tambien tiene que hablar del rasgo y de
                # la ventana acreditados, no de un ``feature_kind`` inventado ni de
                # una ventana puesta a cero.
                if i_args["str"].get("feature_kind") != cert_info["feature_kind"]:
                    map04_ok = False
                    map04_detail = f"inv_feature_kind_mismatch:{vid}"
                    break
                inv_roi = cert_info["world_roi_m"]
                if not (
                    _same_num(i_args["num"].get("x_min_m"), inv_roi[0], 1e-3)
                    and _same_num(i_args["num"].get("z_min_m"), inv_roi[1], 1e-3)
                    and _same_num(i_args["num"].get("x_max_m"), inv_roi[2], 1e-3)
                    and _same_num(i_args["num"].get("z_max_m"), inv_roi[3], 1e-3)
                ):
                    map04_ok = False
                    map04_detail = f"inv_roi_mismatch:{vid}"
                    break
                srv_x = float(i_num["srv_x_m"])
                srv_y = float(i_num["srv_y_m"])
                srv_z = float(i_num["srv_z_m"])
                prom = float(i_num["prominence_m"])
                # Lectura independiente: el rasgo devuelto tiene que ser el que
                # reconstruye el evaluador desde las 256 muestras del parche.
                w_rec = rebuilt_world_features[vid]
                if (
                    abs(srv_x - float(w_rec["srv_x_m"])) > 0.02
                    or abs(srv_y - float(w_rec["srv_y_m"])) > 0.02
                    or abs(srv_z - float(w_rec["srv_z_m"])) > 0.02
                    or abs(prom - float(w_rec["prominence_m"])) > 0.02
                ):
                    map04_ok = False
                    map04_detail = f"inv_srv_vs_patch256_mismatch:{vid}"
                    break
                p_idx = PATCH_IDS.index(vid)
                patch_cells_set = [
                    (
                        inv_roi[0] + 3.75 * float(c),
                        inv_roi[3] - 3.75 * float(r),
                        patch_samples[(p_idx, r, c)][0],
                        patch_samples[(p_idx, r, c)][1],
                    )
                    for r in range(16)
                    for c in range(16)
                ]
                rows_in_patch = True
                for a_row in iop["read"]["rows"]:
                    sx = float(a_row["sx_m"])
                    sz = float(a_row["sz_m"])
                    sy = float(a_row["y_m"])
                    sb = float(a_row["sea_b"])
                    if not any(
                        abs(sx - px) <= 0.02 and abs(sz - pz) <= 0.02 and abs(sy - py) <= 1e-4 and sb == psb
                        for px, pz, py, psb in patch_cells_set
                    ):
                        rows_in_patch = False
                        break
                if not rows_in_patch:
                    map04_ok = False
                    map04_detail = f"inv_audit_rows_not_in_patch:{vid}"
                    break

                if math.hypot(req_x - x_inv_hat, req_z - z_inv_hat) > 0.05:
                    map04_ok = False
                    map04_detail = f"inv_projection_mismatch:{vid}"
                    break
                err_xz = math.hypot(req_x - srv_x, req_z - srv_z)
                err_refl_z = abs((15360.0 - req_z) - srv_z)
                if not (err_xz >= 10.0 and err_refl_z < 50.0 and abs(req_x - srv_x) < 50.0):
                    map04_ok = False
                    map04_detail = f"inv_geometry_outside_capture:{vid}"
                    break
                if i_str.get("mode_id") != "verify" or i_str.get("decision_id") != "rejected" or i_str.get("reject_reason_id") != "inverted_axis":
                    map04_ok = False
                    map04_detail = f"inv_not_rejected:{vid}:{i_str.get('decision_id')}:{i_str.get('reject_reason_id')}"
                    break

    checks_out.append({"id": "MAP-04", "status": "pass" if map04_ok else "fail", "detail": map04_detail})

    def _place_negative(
        neg_id: str,
        neg_op: dict,
        cap_surf: dict,
        expect_reason: str,
        require_elevated: bool,
    ) -> tuple[str, str]:
        n_str = neg_op["read"]["str"]
        n_num = neg_op["read"]["num"]
        n_args = neg_op["args"]
        arg_req_x = n_args["num"].get("req_x_m")
        arg_req_z = n_args["num"].get("req_z_m")
        arg_class = n_args["str"].get("class_id")
        if not (_is_finite_num(arg_req_x) and _is_finite_num(arg_req_z)):
            return ("fail", f"missing_req_args:{neg_id}")
        req_x = float(arg_req_x)
        req_z = float(arg_req_z)
        if not (_same_num(n_num.get("req_x_m"), req_x, 1e-6) and _same_num(n_num.get("req_z_m"), req_z, 1e-6)):
            return ("fail", f"req_echo_mismatch:{neg_id}")
        if not isinstance(arg_class, str) or arg_class == "":
            return ("fail", f"missing_class_args:{neg_id}")
        if arg_class != CONTRACT_CLASS:
            return ("fail", f"wrong_contract_class_args:{neg_id}:{arg_class}")
        if n_str.get("point_id") != neg_id:
            return ("fail", f"point_mismatch:{neg_id}")

        # r7 Sol MENOR 5: booleanos exactos en {0,1} antes de cualquier
        # predicado de elevacion.
        for bkey, bval in n_num.items():
            if isinstance(bkey, str) and bkey.endswith("_b"):
                if not (bval == 0.0 or bval == 1.0):
                    return ("fail", f"non_boolean:{neg_id}:{bkey}")

        verified = cap_surf.get("world_verified") is not False
        if verified:
            # Superficie medida: el testigo de hoy, sin cambios.
            if not (
                _same_num(req_x, float(cap_surf["req_x_m"]), 1e-3)
                and _same_num(req_z, float(cap_surf["req_z_m"]), 1e-3)
                and _same_num(n_num.get("terrain_y_m"), float(cap_surf["terrain_y_m"]), 0.05)
                and _same_num(n_num.get("road_y_m"), float(cap_surf["road_y_m"]), 0.05)
                and n_num.get("ray_hit_b") == float(cap_surf["ray_hit_b"])
                and _same_num(n_num.get("hit_y_m"), float(cap_surf["hit_y_m"]), 0.05)
            ):
                return ("fail", f"surface_witness_mismatch:{neg_id}")
            if n_str.get("hit_class_id", "") != cap_surf["hit_class_id"]:
                return ("fail", f"hit_class_witness_mismatch:{neg_id}")

            cap_t_y = float(cap_surf["terrain_y_m"])
            cap_r_y = float(cap_surf["road_y_m"])
            cap_ray = float(cap_surf["ray_hit_b"])
            cap_h_y = float(cap_surf["hit_y_m"])
            if require_elevated:
                cap_elevated = (cap_r_y - cap_t_y > 0.25) or (cap_ray == 1.0 and cap_h_y - cap_t_y > 0.25)
                if not cap_elevated:
                    return ("fail", f"fixture_surface_mismatch:{neg_id}")
            else:
                if not (req_x < 0.0 or req_x > 15360.0 or req_z < 0.0 or req_z > 15360.0):
                    return ("fail", f"out_of_map_check_failed:{neg_id}")

        vals = {}
        for nk in ("seq_pre_n", "seq_post_n", "ent_id_n", "pre_count_n", "post_count_n"):
            iv = _exact_int(n_num.get(nk))
            if iv is None or iv < 0:
                return ("fail", f"non_exact_counter:{neg_id}:{nk}")
            vals[nk] = iv
        if not (
            vals["seq_post_n"] == vals["seq_pre_n"]
            and n_str.get("obs_class_id") == ""
            and vals["ent_id_n"] == 0
            and vals["post_count_n"] == vals["pre_count_n"]
        ):
            return ("fail", f"spawned_on_reject:{neg_id}")
        if n_str.get("decision_id") != "rejected" or n_str.get("reject_reason_id") != expect_reason:
            return ("fail", f"reason_failed:{neg_id}:{n_str.get('decision_id')}:{n_str.get('reject_reason_id')}")
        if not verified:
            # Enmienda punto 1: superficie sin verificar.  Sin testigo de
            # alturas, clase ni prefijo; un rechazo correcto solo acredita en
            # offline.  En diag/retail es INCONCLUSO, nunca PASA.
            if build == "offline":
                return ("pass", "ok")
            return ("missing", f"surface_unverified:{neg_id}")
        return ("pass", "ok")

    map05_status, map05_detail = _place_negative(
        "P_OUT", pout_op, cert_cap["surfaces"]["P_OUT"], "out_of_map", False
    )
    checks_out.append({"id": "MAP-05", "status": map05_status, "detail": map05_detail})

    map06_status, map06_detail = _place_negative(
        "P_BRIDGE", pbridge_op, cert_cap["surfaces"]["P_BRIDGE"], "elevated_surface", True
    )
    checks_out.append({"id": "MAP-06", "status": map06_status, "detail": map06_detail})

    map07_status, map07_detail = _place_negative(
        "P_ROOF", proof_op, cert_cap["surfaces"]["P_ROOF"], "elevated_surface", True
    )
    checks_out.append({"id": "MAP-07", "status": map07_status, "detail": map07_detail})

    fail_ids = [c["id"] for c in checks_out if c["status"] == "fail"]
    missing_ids = [c["id"] for c in checks_out if c["status"] == "missing"]
    if fail_ids:
        exit_code = 1
        reasons = [f"check_failed:{cid}" for cid in fail_ids]
    elif missing_ids:
        # Sol 1 (r7): un unico ``missing`` de MAP-03 da INCONCLUSO (2), nunca
        # FALLA global.
        exit_code = 2
        reasons = [f"check_missing:{cid}" for cid in missing_ids]
    else:
        exit_code = 0
        reasons = []
    return gate_core.make_verdict(
        SPIKE_ID,
        exit_code,
        checks=checks_out,
        metrics=metrics_out,
        reasons=reasons,
    )
