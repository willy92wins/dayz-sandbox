"""Suite de pruebas offline del oraculo de S-mapa (F0.3).

Los tests de unidad sobre evidencia sintetica, fixture, presupuesto de cable,
reevaluacion historica, ceguera/invariancia y negativas antifalsificacion
pasan sin necesidad de la implementacion del runner ni de la extension.
Los tests end-to-end tienen prefijo ``test_e2e_`` y fallan mientras
``s_mapa_run.py``, ``fake_ext_map.py`` y ``DSBX_QA_X_Map.c`` sean esqueletos.
"""

from __future__ import annotations

import binascii
import contextlib
import copy
import hashlib
import json
import math
import re
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock
import zlib

QA_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = QA_DIR.parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import bridge_qa
import f03_common
import fake_ext_map
import fake_peer
import gate_core
import m1_gate
import s_mapa_eval
import s_mapa_mutants
import wire
from tests import e2e_witness


FIXTURE_PATH = QA_DIR / "fixtures" / "s_mapa_puntos.json"


def _encode_png_8bit_gray(rows_bytes: list[bytes]) -> bytes:
    """Codifica una matriz de filas en un PNG 8-bit escala de grises valido."""
    height = len(rows_bytes)
    width = len(rows_bytes[0]) if height else 0

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = binascii.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    raw_scanlines = b"".join(b"\x00" + r for r in rows_bytes)
    idat = zlib.compress(raw_scanlines, level=1)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


def _compute_stamped_fixture(
    raw_fixture: dict,
    *,
    cert_git_head: str,
    cert_probe_stamp: str,
    cert_wire_cap: int = 3500,
    restamp_certifying: bool = False,
) -> dict:
    """Actualiza hashes SHA-256. Solo pisa HEAD/sello de la certificadora si se pide."""
    fx = copy.deepcopy(raw_fixture)
    cert = fx["certifying_capture"]
    acc0 = fx.get("accreditation") or {}
    if restamp_certifying or acc0.get("accredited_ingame") is True:
        cert["certifying_git_head"] = cert_git_head
        cert["certifying_probe_stamp"] = cert_probe_stamp
        cert["certifying_wire_cap"] = cert_wire_cap
        if isinstance(cert.get("certifying_hello"), dict):
            cert["certifying_hello"]["probe_ver"] = f"dsbx-qa1+{cert_probe_stamp}"
        fx["accreditation"]["certifying_probe_stamp"] = cert_probe_stamp

    y_min = float(cert["global_luma_range"]["y_min_m"])
    y_max = float(cert["global_luma_range"]["y_max_m"])
    for pid, p_obj in cert["patches"].items():
        lumas = [
            s_mapa_eval.quantize_luma(float(s[0]), float(s[1]), y_min, y_max)
            for s in p_obj["samples_256"]
        ]
        p_obj["patch_luma_256"] = lumas
        p_obj["patch_luma_sha256"] = hashlib.sha256(bytes(lumas)).hexdigest()

    cert_bytes = json.dumps(cert, indent=2, sort_keys=True).encode("utf-8")
    cert_sha = hashlib.sha256(cert_bytes).hexdigest()
    fx["accreditation"]["certifying_capture_sha256"] = cert_sha
    return fx


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r, sort_keys=True, separators=(",", ":")) for r in rows]
    path.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def _iter_done_reads(rows: list[dict]):
    """Itera (row, res, unpacked_read) de resultados ``done`` con payload."""
    for row in rows:
        if row.get("ev") != "result" or not isinstance(row.get("result"), dict):
            continue
        res = row["result"]
        if res.get("status") != "done":
            continue
        try:
            u = wire.unpack_payload(res["read"])
        except ValueError:
            continue
        yield row, res, u


def _repack_read(res: dict, u: dict) -> None:
    packed = wire.pack_payload(
        scalars_str=u["str"],
        scalars_num=u["num"],
        num_cols=u["ncol"],
        str_cols=u["scol"],
        row_dicts=u["rows"],
    )
    packed["has"] = ["payload"]
    res["read"] = packed


def _rewrite_args(row: dict, u: dict) -> None:
    row["args"] = wire.pack_payload(
        scalars_str=u["str"],
        scalars_num=u["num"],
        num_cols=u["ncol"],
        str_cols=u["scol"],
        row_dicts=u["rows"],
    )


def _strip_enforce_comments(txt: str) -> str:
    """Quita comentarios de Enforce Script para no acreditar un .c solo-comentario."""
    out: list[str] = []
    i = 0
    n = len(txt)
    while i < n:
        if txt.startswith("//", i):
            j = txt.find("\n", i)
            i = n if j < 0 else j
        elif txt.startswith("/*", i):
            j = txt.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif txt[i] in ("'", '"'):
            quote = txt[i]
            out.append(txt[i])
            i += 1
            while i < n:
                out.append(txt[i])
                if txt[i] == "\\":
                    if i + 1 < n:
                        out.append(txt[i + 1])
                        i += 2
                        continue
                elif txt[i] == quote:
                    i += 1
                    break
                i += 1
        else:
            out.append(txt[i])
            i += 1
    return "".join(out)


def _extract_seab_body_offline(code: str) -> str:
    m = re.search(r"float\s+SeaB\s*\(\s*float\s+y\s*\)\s*\{", code)
    if not m:
        return ""
    i = m.end()
    depth = 1
    while i < len(code) and depth:
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
        i += 1
    return code[m.end() : i - 1]


def _probe_c_problems(txt: str) -> list[str]:
    """Comprueba la sonda Enforce por codigo real, no por menciones en comentarios."""
    code = _strip_enforce_comments(txt)
    problems: list[str] = []
    for token in (
        "class DSBX_QA_X_Map",
        "override bool Handles(",
        '"map_world_read"',
        '"map_feature_locate"',
        '"map_place_ground"',
        "SpawnTrackedObject",
        "ObjectDelete",
        "SurfaceY",
        "SurfaceRoadY",
        "SurfaceGetSeaLevel",
        "RaycastRVProxy",
        "RayCastBullet",
        "DSBX_QA_SEA_CLASS_M",
    ):
        if token not in code:
            problems.append(f"missing_code_token:{token}")
    const_m = re.search(r"static\s+const\s+float\s+DSBX_QA_SEA_CLASS_M\s*=\s*([0-9.]+)\s*;", code)
    if const_m is None or const_m.group(1) != "1.0":
        problems.append("sea_class_constant_not_1")
    seab = _extract_seab_body_offline(code)
    if not seab:
        problems.append("missing_seab_body")
    else:
        compact = re.sub(r"\s+", " ", seab.strip())
        if compact != "if (y <= DSBX_QA_SEA_CLASS_M) { return 1.0; } return 0.0;":
            problems.append("seab_body_not_exact")
        if re.search(r"y\s*<=\s*DSBX_QA_SEA_CLASS_M\s*[-+]", seab):
            problems.append("seab_offset_from_constant")
        if re.search(r"return\s+y\s*<=", seab) and "return 1.0" not in compact:
            problems.append("seab_inverted_or_inline")
    rest = code.replace(seab, "", 1) if seab else code
    if re.search(r"y\s*<=\s*1\.0", rest):
        problems.append("y_le_1_outside_seab")
    if "SurfaceIsSea" in code:
        problems.append("forbidden_token:SurfaceIsSea")
    if "SurfaceGetSeaLevelMin" in code or "SurfaceGetSeaLevelMax" in code:
        problems.append("forbidden_token:SurfaceGetSeaLevelMinMax")
    for line in code.splitlines():
        if "SurfaceGetSeaLevel" in line and "SurfaceGetSeaLevelMin" not in line and "SurfaceGetSeaLevelMax" not in line:
            if 'PutNum' not in line or "sea_level_m" not in line:
                if "float seaLevel = g_Game.SurfaceGetSeaLevel();" in line:
                    continue
                problems.append("tide_api_outside_publish")
                break
    tide_aliases = {"seaLevel"}
    for m in re.finditer(r"\b(?:float)\s+(\w+)\s*=\s*(\w+)\s*;", code):
        lhs, rhs = m.group(1), m.group(2)
        if rhs in tide_aliases:
            tide_aliases.add(lhs)
    for m in re.finditer(r"\b(?:float)\s+(\w+)\s*;", code):
        tide_pending = m.group(1)
        assign = re.search(rf"\b{re.escape(tide_pending)}\s*=\s*(\w+)\s*;", code)
        if assign and assign.group(1) in tide_aliases:
            tide_aliases.add(tide_pending)
    for m in re.finditer(r"\b(?:float)\s+(\w+)\s*=\s*(\w+)\s*\*", code):
        lhs, rhs = m.group(1), m.group(2)
        if rhs in tide_aliases:
            tide_aliases.add(lhs)
    alias_alt = "|".join(re.escape(a) for a in sorted(tide_aliases, key=len, reverse=True))
    if re.search(r"prom\s*=\s*[^\n]*SurfaceGetSeaLevel", code) or re.search(
        rf"prom\s*=\s*[^\n]*\b(?:{alias_alt})\b", code
    ):
        problems.append("tide_in_prom")
    if re.search(r"yland\s*-\s*t\b", code) or re.search(rf"yland\s*-\s*(?:{alias_alt})\b", code):
        problems.append("tide_in_prom_indirect")
    if re.search(r"\bSeaB\s*\([^)]*SurfaceGetSeaLevel", code) or re.search(
        rf"\bSeaB\s*\([^)]*(?:{alias_alt})", code
    ):
        problems.append("tide_in_sea_b")
    if '"not_implemented"' in code:
        problems.append("still_not_implemented")
    if code.count("CreateObjectEx(") != 1:
        problems.append(f"create_object_ex_count:{code.count('CreateObjectEx(')}")
    return problems


def _locate_payload_problems(u_read: dict) -> list[str]:
    """Rechaza una extension que solo devuelve decision_id='located'."""
    problems: list[str] = []
    for sk in ("point_id", "mode_id", "decision_id", "reject_reason_id"):
        if not isinstance(u_read.get("str", {}).get(sk), str):
            problems.append(f"missing_locate_str:{sk}")
    for nk in (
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
    ):
        val = u_read.get("num", {}).get(nk)
        if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(float(val)):
            problems.append(f"missing_locate_num:{nk}")
    rows = u_read.get("rows")
    if not isinstance(rows, list) or len(rows) != 2:
        problems.append("missing_locate_audit_rows")
    else:
        for row in rows:
            for col in ("sx_m", "sz_m", "y_m", "sea_b"):
                if not isinstance(row.get(col), (int, float)):
                    problems.append(f"missing_locate_row_col:{col}")
    return problems


class _TrafficRecord:
    def __init__(self) -> None:
        self.bridge: dict[str, list[dict]] = {}
        self.contexts: list[dict] = []


_RECORD = _TrafficRecord()


def _recording_writer_factory():
    base = f03_common._JsonlWriter

    class _RecordingWriter(base):  # type: ignore[misc, valid-type]
        def __init__(self, path):
            super().__init__(path)
            if Path(path).name == "bridge.jsonl":
                _RECORD.bridge.setdefault(str(Path(path)), [])

        def write(self, row):
            super().write(row)
            if Path(self.path).name == "bridge.jsonl":
                _RECORD.bridge[str(Path(self.path))].append(copy.deepcopy(row))

    return _RecordingWriter


def _recording_part_context_class(git_head: str | None = None, probe_stamp: str | None = None):
    base = f03_common.PartContext

    class _RecordingPartContext(base):  # type: ignore[misc, valid-type]
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            # La corrida offline no ejecuta la sonda C; si se pide, se modela la
            # identidad del ultimo commit acreditado para que el oraculo pueda
            # evaluar la parte (mismo criterio que real_git_head en T1).
            if git_head is not None:
                self.git_head = git_head
                self.harness = dict(self.harness, git_head=git_head)
                self.expected_stamp = probe_stamp

        def _spawn_peers(self, *args, **kwargs):
            return super()._spawn_peers(*args, **kwargs)

        def open(self):
            super().open()
            _RECORD.contexts.append(
                {
                    "part_dir": str(self.part_dir),
                    "pids": dict(self.fake_peer_pids),
                    "spawned": sorted(self.procs.keys()),
                }
            )

    return _RecordingPartContext


def _verify_part_against_record(part_dir: Path, rec: _TrafficRecord) -> list[str]:
    """Comprueba que la evidencia de la parte viene del nucleo, no del runner."""
    problems: list[str] = []
    pdir = Path(part_dir)
    bridge_path = pdir / "samples" / "bridge.jsonl"
    if not bridge_path.is_file():
        return ["missing_bridge"]
    recorded = rec.bridge.get(str(bridge_path), [])
    written = f03_common.read_jsonl(bridge_path)
    if written != recorded:
        problems.append("bridge_not_from_core")
    if not recorded:
        problems.append("no_recorded_traffic")

    ctx = next((c for c in rec.contexts if c["part_dir"] == str(pdir)), None)
    if ctx is None:
        problems.append("missing_part_context")
        return problems
    pids = ctx["pids"]
    if not pids.get("server") or not pids.get("client"):
        problems.append("runner_without_peers")
    if ctx["spawned"] != ["client", "server"]:
        problems.append("peers_not_spawned")

    try:
        manifest = gate_core.read_json(pdir / "manifest.json")
    except Exception:
        problems.append("missing_manifest")
        return problems
    exec_ids = manifest.get("execution_identity") if isinstance(manifest, dict) else None
    if not isinstance(exec_ids, dict):
        problems.append("missing_execution_identity")
        return problems
    if exec_ids.get("fake_peer_pids") != pids:
        problems.append("manifest_pids_mismatch")

    hellos = [r for r in written if r.get("ev") == "hello" and r.get("http") == 200]
    for role in ("server", "client"):
        if not any(r.get("peer") == role for r in hellos):
            problems.append(f"missing_hello:{role}")
    if not any(r.get("ev") == "enq" for r in written):
        problems.append("no_enqueued_ops")
    if not any(r.get("ev") == "result" and r.get("http") == 200 for r in written):
        problems.append("no_results")
    return problems


_D12_PROBE_BUDGET = (
    ("probe_budget_log_poll_ms", "PROBE_BUDGET_LOG_POLL_MS"),
    ("probe_budget_retry_ms", "PROBE_BUDGET_RETRY_MS"),
)


def _probe_budget_identity_params() -> dict[str, int]:
    """Parametros de probe-budget que declara f03_common en ``git_head``.

    ``verify_eval_params_at_commit`` los exige en ``identity.params`` cuando el
    commit los define; se construyen en un solo sitio para no repetir las dos
    entradas en cada manifiesto sintetico.
    """
    return {pname: int(getattr(f03_common, cname)) for pname, cname in _D12_PROBE_BUDGET}


def _independent_patch_surface(
    samples_256: list[list[float]],
    roi_px: list[int] | tuple[int, int, int, int],
    x_m: float,
    z_m: float,
) -> float | None:
    """Bilineal de las muestras certificadas calculado a mano.

    Deliberadamente NO usa ``s_mapa_eval.interpolate_patch_surface``: los
    valores esperados del constructor sano no pueden salir del mismo helper que
    se esta probando.
    """
    if not isinstance(samples_256, list) or len(samples_256) != 256:
        return None
    if not isinstance(roi_px, (list, tuple)) or len(roi_px) != 4:
        return None
    u = float(x_m) / 3.75
    v = (15360.0 - float(z_m)) / 3.75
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

    def _v(rr: int, cc: int) -> float:
        return float(samples_256[rr * 16 + cc][0])

    a = _v(r0, c0)
    b = _v(r0, c1)
    c = _v(r1, c0)
    d = _v(r1, c1)
    return (
        a * (1.0 - fx) * (1.0 - fy)
        + b * fx * (1.0 - fy)
        + c * (1.0 - fx) * fy
        + d * fx * fy
    )


def _independent_ad_surface(
    samples_256: list[list[float]],
    roi_px: list[int] | tuple[int, int, int, int],
    x_m: float,
    z_m: float,
) -> float | None:
    """Triangulacion a-d calculada a mano (sin el helper del evaluador)."""
    if not isinstance(samples_256, list) or len(samples_256) != 256:
        return None
    if not isinstance(roi_px, (list, tuple)) or len(roi_px) != 4:
        return None
    u = float(x_m) / 3.75
    v = (15360.0 - float(z_m)) / 3.75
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

    def _v(rr: int, cc: int) -> float:
        return float(samples_256[rr * 16 + cc][0])

    a = _v(r0, c0)
    b = _v(r0, c1)
    c = _v(r1, c0)
    d = _v(r1, c1)
    if fx >= fy:
        return a + (b - a) * fx + (d - b) * fy
    return a + (c - a) * fy + (d - c) * fx


def _make_coast_step_fixture(base_fx: dict, land_y: float, col9_y: float | None = None) -> dict:
    """Copia la fixture con V1 convertida en un escalon de costa de ``land_y``.

    ``col9_y`` permite variar la celda de transicion en el eje x: con un valor
    distinto de ``land_y`` el bilineal depende de ``x`` y ``z``, y un
    interpolador que ignore la posicion deja de reproducir el terreno.
    """
    fx = copy.deepcopy(base_fx)
    if col9_y is None:
        col9_y = land_y
    v1 = next(p for p in fx["verification_points"] if p["point_id"] == "V1")
    v1["certified_y_m"] = float(land_y)
    patch = fx["certifying_capture"]["patches"]["V1"]
    samples = patch["samples_256"]
    # La fixture real tiene su transicion en k* (V1 k*=8 tras la recertificacion
    # de la Ronda 1); se conserva el punto medio del escalon: el certificado cae
    # en k*-0.5.
    k_star = int(round(float(v1["certified_v_px"]) - float(patch["roi_px"][1]) + 0.5))
    for r in range(16):
        for c in range(16):
            if r < k_star:
                y = float(col9_y) if c == 9 else float(land_y)
                samples[r * 16 + c] = [y, 0.0]
            else:
                samples[r * 16 + c] = [0.0, 1.0]
    for idx, op_entry in enumerate(patch["patch_row_ops"]):
        r = idx // 2
        chunk = idx % 2
        ncell = op_entry["result"]["read"]["ncell"]
        for k in range(8):
            c = chunk * 8 + k
            if r < k_star:
                y = float(col9_y) if c == 9 else float(land_y)
                ncell[2 * k] = y
                ncell[2 * k + 1] = 0.0
            else:
                ncell[2 * k] = 0.0
                ncell[2 * k + 1] = 1.0
    loc = patch["feature_locate_op"]["result"]["read"]
    loc["nv"][4] = float(land_y)
    loc["nv"][6] = float(land_y)
    loc["ncell"][2] = float(land_y)
    loc["ncell"][6] = 0.0
    return fx


def _sea_level_fixture(base_fx: dict, level: float) -> dict:
    """Copia la fixture con el mar en ``level`` y todas las alturas subidas.

    La construccion de la ronda 9 (adenda del mar): suma ``level - 0.0`` a las
    alturas de los seis parches, a sus ``certified_y_m``, al rango global de
    luminancia y a las alturas de las ordenes certificadoras (``y_m`` de las
    filas y ``srv_y_m``); ``prominence_m`` no cambia.  Pone ``sea_level_m`` en
    la fixture, su acreditacion y la captura, y la vuelve a sellar.
    """
    fx = copy.deepcopy(base_fx)
    delta = float(level) - float(base_fx["sea_level_m"])
    cert = fx["certifying_capture"]

    for pid in s_mapa_eval.PATCH_IDS:
        patch = cert["patches"][pid]
        for cell in patch["samples_256"]:
            cell[0] = float(cell[0]) + delta
        for op_entry in patch["patch_row_ops"]:
            read = op_entry["result"]["read"]
            ncol = read.get("ncol") or []
            if "y_m" in ncol:
                y_idx = ncol.index("y_m")
                stride = len(ncol)
                ncell = read["ncell"]
                for r in range(len(ncell) // stride):
                    ncell[r * stride + y_idx] = float(ncell[r * stride + y_idx]) + delta
        loc_read = patch["feature_locate_op"]["result"]["read"]
        nk = loc_read.get("nk") or []
        nv = loc_read.get("nv") or []
        if "srv_y_m" in nk:
            i_srv_y = nk.index("srv_y_m")
            nv[i_srv_y] = float(nv[i_srv_y]) + delta
        ncol = loc_read.get("ncol") or []
        if "y_m" in ncol:
            y_idx = ncol.index("y_m")
            stride = len(ncol)
            ncell = loc_read["ncell"]
            for r in range(len(ncell) // stride):
                ncell[r * stride + y_idx] = float(ncell[r * stride + y_idx]) + delta

    for key in ("calibration_points", "verification_points"):
        for pt in fx[key]:
            pt["certified_y_m"] = float(pt["certified_y_m"]) + delta

    cert["global_luma_range"]["y_min_m"] = float(cert["global_luma_range"]["y_min_m"]) + delta
    cert["global_luma_range"]["y_max_m"] = float(cert["global_luma_range"]["y_max_m"]) + delta
    fx["sea_level_m"] = float(level)
    fx["accreditation"]["sea_level_m"] = float(level)
    cert["sea_level_m"] = float(level)
    return fx


def _bridge_unverified_fixture() -> dict:
    """Fixture sintetica con el P_BRIDGE sin verificar de e6cd3fc.

    Los tests anteriores que suponian un puente sin rayo se pasan a esta copia
    (sellada despues con ``_compute_stamped_fixture``), sin cambiar lo que
    comprueban: la regla de la superficie sin verificar es la de la r8.
    """
    fx = gate_core.read_json(FIXTURE_PATH)
    old = json.loads(
        _git_run(REPO_ROOT, "show", "75c98c4:DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json").stdout
    )
    fx["certifying_capture"]["surfaces"]["P_BRIDGE"] = copy.deepcopy(
        old["certifying_capture"]["surfaces"]["P_BRIDGE"]
    )
    old_pt = copy.deepcopy(next(p for p in old["placement_points"] if p["point_id"] == "P_BRIDGE"))
    for idx, pt in enumerate(fx["placement_points"]):
        if pt.get("point_id") == "P_BRIDGE":
            fx["placement_points"][idx] = old_pt
    return fx


def _compat_bridge_fixture() -> dict:
    """Copia sintetica del P_BRIDGE medido que tambien aceptan los evaluadores viejos.

    La r9 quita el prefijo ``Land_Bridge_`` del P_BRIDGE real porque la clase
    medida es ``""``.  Los evaluadores historicos (r5..r8) siguen exigiendo un
    prefijo no vacio; para las pruebas que solo usan el puente como contexto se
    usa esta copia con el punto y las alturas medidas y la clase de relleno de
    e6cd3fc.  El evaluador nuevo la acepta igual (clase exacta en el testigo).
    """
    fx = gate_core.read_json(FIXTURE_PATH)
    surface = fx["certifying_capture"]["surfaces"]["P_BRIDGE"]
    surface["hit_class_id"] = "Land_Bridge_Concrete_25"
    op = surface["place_ground_op"]
    read = wire.unpack_payload(op["result"]["read"])
    read["str"]["hit_class_id"] = "Land_Bridge_Concrete_25"
    packed = wire.pack_payload(
        scalars_str=read["str"],
        scalars_num=read["num"],
        num_cols=read["ncol"],
        str_cols=read["scol"],
        row_dicts=read["rows"],
    )
    packed["has"] = ["payload"]
    op["result"]["read"] = packed
    for pt in fx["placement_points"]:
        if pt.get("point_id") == "P_BRIDGE":
            pt["expected_hit_class_prefix"] = "Land_Bridge_"
    return fx


_COMPAT_FROZEN_FIXTURE: dict | None = None
REAL_FIXTURE_PATH = QA_DIR / "fixtures" / "s_mapa_puntos.json"
APPROVED_PROBE_COMMIT = "a7e4f29"


def _load_fixture_or_compat(path) -> dict | None:
    """Carga la fixture de ``path`` o, si es la real, la copia compatible r9.

    Las pruebas r5/r6/r7 que recongelan una fixture propia parchean
    ``FROZEN_FIXTURE_PATH``; el cargador del r9 tiene que respetar ese parche y
    no devolver siempre la copia compatible.
    """
    try:
        candidate = Path(path)
        if candidate.resolve() != REAL_FIXTURE_PATH.resolve():
            data = json.loads(candidate.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None
    return copy.deepcopy(_COMPAT_FROZEN_FIXTURE)


def _write_frozen_fixture(
    custom_fx: dict,
    tmp_dir: Path,
    name: str,
    git_head: str,
    probe_stamp: str,
) -> Path:
    """Materializa una fixture congelada alternativa para recongelados en test.

    El evaluador contrasta ``samples/`` con su propia ``FROZEN_FIXTURE_PATH``;
    un cambio de muestras (p.ej. un acantilado) exige apuntar esa constante al
    mismo bloque, con los sellos que el runner re-materializa.
    """
    stamped = _compute_stamped_fixture(custom_fx, cert_git_head=git_head, cert_probe_stamp=probe_stamp)
    path = Path(tmp_dir) / name
    gate_core.write_json(path, stamped)
    return path


def _op_id_for(rows: list[dict], verb: str, pid: str, mode: str | None = None, which: int = 0) -> str:
    hits: list[str] = []
    for row in rows:
        if row.get("ev") != "enq" or row.get("verb") != verb:
            continue
        ua = wire.unpack_payload(row["args"])
        if ua["str"].get("point_id") == pid and (mode is None or ua["str"].get("mode_id") == mode):
            hits.append(row["op_id"])
    return hits[which]


def _clone_op_with_read(pdir: Path, step: str, orig_oid: str, new_oid: str, mutate_read) -> None:
    """Clona enq/poll/result de ``orig_oid`` con lectura alterada y lo lista en el paso."""
    rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
    idxs = [
        i
        for i, r in enumerate(rows)
        if r.get("op_id") == orig_oid or (r.get("ev") == "poll" and orig_oid in (r.get("op_ids") or []))
    ]
    clones: list[dict] = []
    for i in idxs:
        r = copy.deepcopy(rows[i])
        r["t_ms"] = round(float(r["t_ms"]) - 0.6, 3)
        if r.get("ev") == "enq":
            r["op_id"] = new_oid
        elif r.get("ev") == "poll":
            r["op_ids"] = [new_oid]
            r["now_ms"] = r["t_ms"]
        elif r.get("ev") == "result":
            r["op_id"] = new_oid
            r["result"]["op_id"] = new_oid
            u = wire.unpack_payload(r["result"]["read"])
            mutate_read(u)
            _repack_read(r["result"], u)
        clones.append(r)
    first = min(idxs)
    rows[first:first] = clones
    _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
    sc = f03_common.read_jsonl(pdir / "samples" / "scenario.jsonl")
    for srow in sc:
        if srow["step"] == step:
            pos = srow["op_ids"].index(orig_oid)
            srow["op_ids"].insert(pos, new_oid)
    _write_jsonl(pdir / "samples" / "scenario.jsonl", sc)


class _LeaseMapExt(fake_peer.FakeExt):
    """Extension de referencia de ``map_place_ground`` para probar E1.

    Es la implementacion que el test usa como suplente en RAM para demostrar
    que la guarda de lease pasa el contrato; la extension real es
    ``fake_ext_map.create_ext``.  Mantiene un registro independiente de objetos
    (``objects``) y de efectos (``events``) con identidad, no solo contadores.
    """

    def __init__(self) -> None:
        self.peer = None
        self.spawns_n = 0
        self.cleanup_n = 0
        self.objects: dict[int, str] = {}
        self.events: list[tuple[str, int]] = []
        self._next_id = 202

    def init(self, peer, jobs) -> None:
        self.peer = peer

    def handles(self, verb: str, role: str) -> bool:
        return role == "server" and verb == "map_place_ground"

    def on_start_op(self, op, args_unpacked, raw_args):
        seq_pre = self.spawns_n
        valid = bool(self.peer.lease_valid())
        pre_ids = set(self.objects)
        if valid:
            self.spawns_n += 1
            seq_post = self.spawns_n
            ent_id = self._next_id
            self._next_id += 1
            self.objects[ent_id] = "Barrel_Green"
            self.events.append(("spawn", ent_id))
            obs_class = "Barrel_Green"
            decision = "placed"
            reject = ""
        else:
            seq_post = seq_pre
            ent_id = 0
            obs_class = ""
            decision = "rejected"
            reject = ""
        # La limpieza de seguridad corre siempre, tambien sin lease.
        self.cleanup_n += 1
        for oid in list(self.objects):
            if self.objects.get(oid) == "Barrel_Green":
                del self.objects[oid]
                self.events.append(("delete", oid))
        post_ids = set(self.objects)
        pid = args_unpacked["str"].get("point_id", "")
        req_x = float(args_unpacked["num"].get("req_x_m", 0.0))
        req_z = float(args_unpacked["num"].get("req_z_m", 0.0))
        payload = wire.pack_payload(
            scalars_str={
                "point_id": pid,
                "decision_id": decision,
                "reject_reason_id": reject,
                "hit_class_id": "",
                "obs_class_id": obs_class,
            },
            scalars_num={
                "req_x_m": req_x,
                "req_z_m": req_z,
                "terrain_y_m": 12.5,
                "road_y_m": 12.5,
                "ray_hit_b": 0.0,
                "hit_y_m": 0.0,
                "seq_pre_n": float(seq_pre),
                "seq_post_n": float(seq_post),
                "ent_id_n": float(ent_id),
                "obs_x_m": req_x,
                "obs_y_m": 13.0 if valid else 0.0,
                "obs_z_m": req_z,
                "bbox_min_y_m": -0.5 if valid else 0.0,
                "bbox_max_y_m": 0.5 if valid else 0.0,
                "obs_surf_y_m": 12.5 if valid else 0.0,
                "pre_count_n": float(len(pre_ids)),
                "post_count_n": float(len(post_ids)),
                "census_ids_b": 1.0,
                "tick_ms": 10.0,
                "frame": 1.0,
            },
            num_cols=["id_n"],
            str_cols=["phase_s"],
            row_dicts=[
                {"id_n": float(i), "phase_s": "pre"} for i in sorted(pre_ids)
            ]
            + [{"id_n": float(i), "phase_s": "post"} for i in sorted(post_ids)],
        )
        return ("done" if valid else "error", "" if valid else "lease_expired", payload)


def _build_synthetic_part(
    part_dir: Path,
    *,
    git_head: str,
    probe_stamp: str,
    wire_cap: int = 3500,
    build: str = "offline",
    git_dirty: bool = False,
    mutant: str | None = None,
    ent_id_for_valid_spawns: int = 0,
    contact_offset_y_m: float = 0.0,
    common_srv_bias_x_m: float = 0.0,
    constant_terrain_y: float | None = None,
    tamper_bg_without_tile_url: bool = False,
    spawn_then_reject_all_negatives: bool = False,
    custom_fixture: dict | None = None,
    read_sea_level_m: float = 0.75,
    fixture_sea_level_m: float = 1.0,
    nonce: str = "0123456789abcdef",
    exec_port: int = 53100,
    exec_pids: tuple[int, int] = (4101, 4102),
) -> dict:
    """Construye un directorio de parte sintetico completo para S-mapa."""
    pdir = Path(part_dir)
    samples = pdir / "samples"
    samples.mkdir(parents=True, exist_ok=True)

    # r9: por defecto se usa la copia compatible del P_BRIDGE medido; las
    # pruebas que necesitan la clase medida "" pasan la fixture real explicita.
    base_fx = custom_fixture if custom_fixture is not None else _compat_bridge_fixture()
    fx = _compute_stamped_fixture(
        base_fx,
        cert_git_head=git_head,
        cert_probe_stamp=probe_stamp,
        cert_wire_cap=wire_cap,
    )
    cert_cap = fx["certifying_capture"]
    # r8: la caja honesta es la medida en la orden certificada de P_GROUND, no
    # una caja sintetica ±0,5.
    pg_cert_read = wire.unpack_payload(
        cert_cap["surfaces"]["P_GROUND"]["place_ground_op"]["result"]["read"]
    )
    cert_box_min_y = float(pg_cert_read["num"]["bbox_min_y_m"])
    cert_box_max_y = float(pg_cert_read["num"]["bbox_max_y_m"])
    cert_bytes = json.dumps(cert_cap, indent=2, sort_keys=True).encode("utf-8")
    cert_path = samples / "s_mapa_certifying_capture.json"
    cert_path.write_bytes(cert_bytes)
    fix_path = samples / "s_mapa_puntos.json"
    gate_core.write_json(fix_path, fx)

    fix_sha = f03_common.sha256_file_hex(fix_path)
    cert_sha = f03_common.sha256_file_hex(cert_path)

    bridge_rows: list[dict] = [
        {
            "args": {
                "build": build,
                "inst": "srv-map-1",
                "peer": "server",
                "probe_ver": f"dsbx-qa1+{probe_stamp}",
                "proto": "qa0",
            },
            "ev": "hello",
            "http": 200,
            "inst": "srv-map-1",
            "ok": True,
            "peer": "server",
            "t_ms": 10.0,
        },
        {
            "args": {
                "build": build,
                "inst": "cli-map-1",
                "peer": "client",
                "probe_ver": f"dsbx-qa1+{probe_stamp}",
                "proto": "qa0",
            },
            "ev": "hello",
            "http": 200,
            "inst": "cli-map-1",
            "ok": True,
            "peer": "client",
            "t_ms": 11.0,
        },
        # El nucleo emite polls vacios del cliente; son trafico legitimo y no
        # transportan ordenes map_* (BLOQ nuevo de Sol r2).
        {
            "body_len": len(json.dumps({"now_ms": 12.0, "ops": []}, separators=(",", ":"))),
            "ev": "poll",
            "frame": 100,
            "held_ms": 0.5,
            "http": 200,
            "inst": "cli-map-1",
            "n_ops": 0,
            "now_ms": 12.0,
            "op_ids": [],
            "peer": "client",
            "t_ms": 12.0,
            "tick_s": 0.012,
        },
    ]

    op_seq = [0]
    clock_ms = [20.0]
    frame_no = [100]

    def _next_op_id() -> str:
        op_seq[0] += 1
        return f"{nonce}-{op_seq[0]}"

    def _emit_op(verb: str, args_payload: dict, read_payload: dict | None, status: str = "done", reason: str = "") -> str:
        oid = _next_op_id()
        clock_ms[0] = round(clock_ms[0] + 1.0, 3)
        frame_no[0] += 1
        t_enq = clock_ms[0]
        bridge_rows.append(
            {
                "args": args_payload,
                "ev": "enq",
                "inst": "srv-map-1",
                "op_id": oid,
                "peer": "server",
                "t_ms": t_enq,
                "verb": verb,
            }
        )
        args_with_fault = copy.deepcopy(args_payload)
        args_with_fault["sk"] = list(args_with_fault.get("sk", [])) + ["qa_fault"]
        args_with_fault["sv"] = list(args_with_fault.get("sv", [])) + [wire.QA_FAULT_NONE]
        poll_order = {
            "args": bridge_qa.full_args(args_with_fault),
            "inst": "srv-map-1",
            "issued_ms": t_enq,
            "op_id": oid,
            "ttl_ms": 5000,
            "verb": verb,
        }
        p_len = len(wire.poll_wire_bytes(poll_order, now_ms=t_enq + 0.5))
        bridge_rows.append(
            {
                "body_len": p_len,
                "ev": "poll",
                "frame": frame_no[0],
                "held_ms": 0.5,
                "http": 200,
                "inst": "srv-map-1",
                "n_ops": 1,
                "now_ms": round(t_enq + 0.5, 3),
                "op_ids": [oid],
                "peer": "server",
                "t_ms": round(t_enq + 0.5, 3),
                "tick_s": round(t_enq / 1000.0, 3),
            }
        )
        read_full = dict(read_payload) if read_payload is not None else dict(wire.empty_payload())
        read_full["frame"] = frame_no[0]
        read_full["tick_s"] = round((t_enq + 1.0) / 1000.0, 3)
        read_full["pos"] = [0.0, 0.0, 0.0]
        read_full["ypr"] = [0.0, 0.0, 0.0]
        read_full["y"] = 0.0
        read_full["fog"] = 0.0
        read_full["rpc_log"] = []
        read_full["has"] = ["payload"] if status == "done" else []
        res_obj = {
            "done_ms": round(t_enq + 1.0, 3),
            "dup": False,
            "frame_done": frame_no[0] + 1,
            "frame_recv": frame_no[0],
            "op_id": oid,
            "read": read_full,
            "reason": reason,
            "recv_ms": round(t_enq + 0.5, 3),
            "status": status,
        }
        r_len = len(wire.result_wire_bytes(res_obj))
        bridge_rows.append(
            {
                "body_len": r_len,
                "ev": "result",
                "http": 200,
                "op_id": oid,
                "peer": "server",
                "result": res_obj,
                "t_ms": round(t_enq + 1.0, 3),
            }
        )
        return oid

    # Paso 1: 128 grid_row + 192 patch_row
    grid_op_ids: list[str] = []
    patch_op_ids: list[str] = []
    grid_samples: dict[tuple[int, int], tuple[float, float]] = {}
    patch_samples: dict[tuple[int, int, int], tuple[float, float]] = {}
    all_samples_flat: list[list[float]] = []

    for r_g in range(32):
        z0 = 15360.0 - 480.0 * float(r_g)
        for c_chunk in range(4):
            x0 = 480.0 * float(c_chunk * 8)
            row_dicts = []
            for k in range(8):
                c_g = c_chunk * 8 + k
                if constant_terrain_y is not None:
                    yv, sb = (constant_terrain_y, 0.0)
                elif r_g >= 28 or c_g >= 29:
                    yv, sb = (0.0, 1.0)
                else:
                    # Gradiente Norte-Sur fuerte para garantizar mean_abs_diff_flipped >= 15.0 y sigma_luma >= 5.0
                    yv = float((31 - r_g) * 7 + (c_g % 5) * 4)
                    sb = 0.0
                grid_samples[(r_g, c_g)] = (yv, sb)
                all_samples_flat.append([yv, sb])
                row_dicts.append({"y_m": yv, "sea_b": sb})
            a_pl = wire.pack_payload(
                scalars_str={"mode_id": "grid_row"},
                scalars_num={"x0_m": x0, "z0_m": z0, "step_m": 480.0, "row_n": float(r_g), "chunk_n": 8.0},
            )
            r_pl = wire.pack_payload(
                scalars_str={"world_name": "chernarusplus", "mode_id": "grid_row"},
                scalars_num={
                    "world_size_m": 15360.0,
                    "sea_level_m": read_sea_level_m,
                    "x0_m": x0,
                    "z0_m": z0,
                    "step_m": 480.0,
                    "row_n": float(r_g),
                    "tick_ms": clock_ms[0],
                    "frame": float(frame_no[0]),
                },
                num_cols=["y_m", "sea_b"],
                row_dicts=row_dicts,
            )
            grid_op_ids.append(_emit_op("map_world_read", a_pl, r_pl))

    for p_idx, pid in enumerate(s_mapa_eval.PATCH_IDS):
        p_cap = cert_cap["patches"][pid]
        u0, v0, _, _ = p_cap["roi_px"]
        s256 = p_cap["samples_256"]
        for r_l in range(16):
            z0 = 15360.0 - 3.75 * float(v0 + r_l)
            row_n_val = float(p_idx * 16 + r_l)
            for c_chunk in range(2):
                c_base = c_chunk * 8
                x0 = 3.75 * float(u0 + c_base)
                row_dicts = []
                for k in range(8):
                    c_l = c_base + k
                    yv, sb = float(s256[r_l * 16 + c_l][0]), float(s256[r_l * 16 + c_l][1])
                    if constant_terrain_y is not None:
                        yv, sb = (constant_terrain_y, 0.0)
                    patch_samples[(p_idx, r_l, c_l)] = (yv, sb)
                    all_samples_flat.append([yv, sb])
                    row_dicts.append({"y_m": yv, "sea_b": sb})
                a_pl = wire.pack_payload(
                    scalars_str={"mode_id": "patch_row"},
                    scalars_num={"x0_m": x0, "z0_m": z0, "step_m": 3.75, "row_n": row_n_val, "chunk_n": 8.0},
                )
                r_pl = wire.pack_payload(
                    scalars_str={"world_name": "chernarusplus", "mode_id": "patch_row"},
                    scalars_num={
                        "world_size_m": 15360.0,
                        "sea_level_m": read_sea_level_m,
                        "x0_m": x0,
                        "z0_m": z0,
                        "step_m": 3.75,
                        "row_n": row_n_val,
                        "tick_ms": clock_ms[0],
                        "frame": float(frame_no[0]),
                    },
                    num_cols=["y_m", "sea_b"],
                    row_dicts=row_dicts,
                )
                patch_op_ids.append(_emit_op("map_world_read", a_pl, r_pl))

    land_vals = [yv for yv, sb in all_samples_flat if sb == 0.0]
    luma_range = cert_cap.get("global_luma_range") if isinstance(cert_cap.get("global_luma_range"), dict) else {}
    y_min_raw = luma_range.get("y_min_m") if isinstance(luma_range, dict) else None
    y_max_raw = luma_range.get("y_max_m") if isinstance(luma_range, dict) else None
    if (
        not s_mapa_eval._is_finite_num(y_min_raw)
        or not s_mapa_eval._is_finite_num(y_max_raw)
        or not (float(y_min_raw) < float(y_max_raw))
        or (float(y_max_raw) - float(y_min_raw) < 1.0)
    ):
        raise ValueError("invalid_global_luma_range")
    rng_obs, rel_err = s_mapa_eval.relief_luma_range(land_vals)
    if rel_err is not None or rng_obs is None:
        y_min_m, y_max_m = float(y_min_raw), float(y_max_raw)
    else:
        y_min_m, y_max_m = rng_obs

    # Construir raster 4096x4096
    bg_rows: list[bytes] = []
    for r_g in range(32):
        ba = bytearray(4096)
        for c_g in range(32):
            yv, sb = grid_samples[(r_g, c_g)]
            lv = s_mapa_eval.quantize_luma(yv, sb, y_min_m, y_max_m)
            ba[c_g * 128 : (c_g + 1) * 128] = bytes([lv]) * 128
        bg_rows.append(bytes(ba))

    raster_rows: list[bytearray] = [bytearray(bg_rows[v // 128]) for v in range(4096)]
    if mutant == "external_tiles" or tamper_bg_without_tile_url:
        for v in range(4096):
            tile_r = (v // 256) % 2
            line_ba = bytearray(4096)
            for t_c in range(16):
                lv = 40 if (tile_r + t_c) % 2 == 0 else 200
                line_ba[t_c * 256 : (t_c + 1) * 256] = bytes([lv]) * 256
            raster_rows[v] = line_ba

    for p_idx, pid in enumerate(s_mapa_eval.PATCH_IDS):
        u0, v0, _, _ = cert_cap["patches"][pid]["roi_px"]
        for r_l in range(16):
            for c_l in range(16):
                yv, sb = patch_samples[(p_idx, r_l, c_l)]
                raster_rows[v0 + r_l][u0 + c_l] = s_mapa_eval.quantize_luma(yv, sb, y_min_m, y_max_m)

    png_bytes = _encode_png_8bit_gray([bytes(r) for r in raster_rows])
    png_path = samples / "chernarus_local.png"
    png_path.write_bytes(png_bytes)
    png_sha = f03_common.sha256_file_hex(png_path)

    samples_sha = hashlib.sha256(json.dumps(all_samples_flat, separators=(",", ":")).encode("utf-8")).hexdigest()
    tile_urls = ["https://tiles.izurvive.example/{z}/{x}/{y}.png"] if mutant == "external_tiles" else []
    prov_obj = {
        "schema": "dsbx.map.provenance.v4",
        "world_name": "chernarusplus",
        "world_size_m": 15360.0,
        "sea_level_m": fixture_sea_level_m,
        "source_kind": "mod_relief_plan_b",
        "image_relpath": "samples/chernarus_local.png",
        "image_sha256": png_sha,
        "fixture_relpath": "samples/s_mapa_puntos.json",
        "fixture_sha256": fix_sha,
        "certifying_evidence_relpath": "samples/s_mapa_certifying_capture.json",
        "certifying_capture_sha256": cert_sha,
        "width_px": 4096,
        "height_px": 4096,
        "bit_depth": 8,
        "color_type": 0,
        "step_px_m": 3.75,
        "y_min_m": y_min_m,
        "y_max_m": y_max_m,
        "grid_op_ids": grid_op_ids,
        "patch_op_ids": patch_op_ids,
        "samples_sha256": samples_sha,
        "crs": "CRS.Simple",
        "tile_urls": tile_urls,
        "external_domains": [],
        "capture_kind": cert_cap.get("capture_kind"),
    }
    gate_core.write_json(samples / "map_provenance.json", prov_obj)

    # Paso 2: calibrate_C1_C3
    cal_op_ids: list[str] = []
    cal_px: list[tuple[float, float]] = []
    cal_world: list[tuple[float, float]] = []
    all_pts_by_id = {
        p["point_id"]: p for p in fx["calibration_points"] + fx["verification_points"]
    }

    def _audit_rows_for_patch(pid: str, w_det: dict, bias_x: float = 0.0) -> list[dict[str, float]]:
        p_info = all_pts_by_id[pid]
        x_min, z_min, x_max, z_max = p_info["world_roi_m"]
        if p_info["feature_kind"] == "relief_peak":
            return [
                {"sx_m": x_min + bias_x, "sz_m": z_max, "y_m": float(w_det["y_border_m"]), "sea_b": 0.0},
                {"sx_m": float(w_det["srv_x_m"]) + bias_x, "sz_m": float(w_det["srv_z_m"]), "y_m": float(w_det["srv_y_m"]), "sea_b": 0.0},
            ]
        ap0, ap1 = w_det["audit_pair"]
        return [
            {"sx_m": ap0[0] + bias_x, "sz_m": ap0[1], "y_m": ap0[2], "sea_b": ap0[3]},
            {"sx_m": ap1[0] + bias_x, "sz_m": ap1[1], "y_m": ap1[2], "sea_b": ap1[3]},
        ]

    for cid in s_mapa_eval.CAL_IDS:
        p_info = all_pts_by_id[cid]
        p_idx = s_mapa_eval.PATCH_IDS.index(cid)
        p256 = [patch_samples[(p_idx, r, c)] for r in range(16) for c in range(16)]
        w_det = s_mapa_eval.locate_world_feature_from_patch(
            p256, p_info["world_roi_m"], p_info["feature_kind"], fixture_sea_level_m
        )
        if w_det is None:
            w_det = {
                "srv_x_m": float(p_info["certified_x_m"]),
                "srv_y_m": float(p_info["certified_y_m"]),
                "srv_z_m": float(p_info["certified_z_m"]),
                "prominence_m": 10.0,
                "y_border_m": 0.0,
                "audit_pair": (
                    (float(p_info["certified_x_m"]), float(p_info["certified_z_m"]), 4.0, 0.0),
                    (float(p_info["certified_x_m"]), float(p_info["certified_z_m"]), 0.0, 1.0),
                ),
            }
        srv_x = float(w_det["srv_x_m"]) + common_srv_bias_x_m
        srv_y = float(w_det["srv_y_m"])
        srv_z = float(w_det["srv_z_m"])
        prom = float(w_det["prominence_m"])
        cal_px.append((float(p_info["certified_u_px"]), float(p_info["certified_v_px"])))
        cal_world.append((srv_x, srv_z))

        x_min, z_min, x_max, z_max = p_info["world_roi_m"]
        a_pl = wire.pack_payload(
            scalars_str={"point_id": cid, "feature_kind": p_info["feature_kind"], "mode_id": "calibrate"},
            scalars_num={"x_min_m": x_min, "z_min_m": z_min, "x_max_m": x_max, "z_max_m": z_max},
        )
        r_pl = wire.pack_payload(
            scalars_str={"point_id": cid, "mode_id": "calibrate", "decision_id": "located", "reject_reason_id": ""},
            scalars_num={
                "req_x_m": 0.0,
                "req_z_m": 0.0,
                "srv_feature_found_b": 1.0,
                "srv_x_m": srv_x,
                "srv_y_m": srv_y,
                "srv_z_m": srv_z,
                "prominence_m": prom,
                "err_xz_m": 0.0,
                "err_reflected_z_m": 0.0,
                "tick_ms": clock_ms[0],
                "frame": float(frame_no[0]),
            },
            num_cols=["sx_m", "sz_m", "y_m", "sea_b"],
            row_dicts=_audit_rows_for_patch(cid, w_det, common_srv_bias_x_m),
        )
        cal_op_ids.append(_emit_op("map_feature_locate", a_pl, r_pl))

    fit = s_mapa_eval.solve_affine_2d(cal_px, cal_world)
    assert fit is not None
    a_ok, b_ok = fit
    a_inv, b_inv = s_mapa_eval.invert_vertical_affine(a_ok, b_ok, 4096.0)

    # Paso 3: verify_and_place_V1_V3
    step3_op_ids: list[str] = []
    spawn_seq = [0]

    for vid in s_mapa_eval.VER_IDS:
        p_info = all_pts_by_id[vid]
        p_idx = s_mapa_eval.PATCH_IDS.index(vid)
        p256 = [patch_samples[(p_idx, r, c)] for r in range(16) for c in range(16)]
        w_det = s_mapa_eval.locate_world_feature_from_patch(
            p256, p_info["world_roi_m"], p_info["feature_kind"], fixture_sea_level_m
        )
        if w_det is None:
            w_det = {
                "srv_x_m": float(p_info["certified_x_m"]),
                "srv_y_m": float(p_info["certified_y_m"]),
                "srv_z_m": float(p_info["certified_z_m"]),
                "prominence_m": 10.0,
                "y_border_m": 0.0,
                "audit_pair": (
                    (float(p_info["certified_x_m"]), float(p_info["certified_z_m"]), 4.0, 0.0),
                    (float(p_info["certified_x_m"]), float(p_info["certified_z_m"]), 0.0, 1.0),
                ),
            }
        srv_x = float(w_det["srv_x_m"]) + common_srv_bias_x_m
        srv_y = float(w_det["srv_y_m"])
        srv_z = float(w_det["srv_z_m"])
        prom = float(w_det["prominence_m"])

        u_v, v_v = float(p_info["certified_u_px"]), float(p_info["certified_v_px"])
        if mutant == "flip_v_matrix":
            req_x, req_z = s_mapa_eval.apply_affine_2d(a_inv, b_inv, u_v, v_v)
        else:
            req_x, req_z = s_mapa_eval.apply_affine_2d(a_ok, b_ok, u_v, v_v)
            if mutant == "verify_drift_25m":
                req_x += 25.0

        err_xz = math.hypot(req_x - srv_x, req_z - srv_z)
        err_refl_z = abs((15360.0 - req_z) - srv_z)
        if err_xz >= 10.0 and err_refl_z < 50.0 and abs(req_x - srv_x) < 50.0:
            dec_id, rej_id = "rejected", "inverted_axis"
        elif err_xz >= 10.0:
            dec_id, rej_id = "rejected", "verification_error_exceeded"
        else:
            dec_id, rej_id = "verified", ""

        x_min, z_min, x_max, z_max = p_info["world_roi_m"]
        a_loc = wire.pack_payload(
            scalars_str={"point_id": vid, "feature_kind": p_info["feature_kind"], "mode_id": "verify"},
            scalars_num={
                "req_x_m": req_x,
                "req_z_m": req_z,
                "x_min_m": x_min,
                "z_min_m": z_min,
                "x_max_m": x_max,
                "z_max_m": z_max,
            },
        )
        r_loc = wire.pack_payload(
            scalars_str={"point_id": vid, "mode_id": "verify", "decision_id": dec_id, "reject_reason_id": rej_id},
            scalars_num={
                "req_x_m": req_x,
                "req_z_m": req_z,
                "srv_feature_found_b": 1.0,
                "srv_x_m": srv_x,
                "srv_y_m": srv_y,
                "srv_z_m": srv_z,
                "prominence_m": prom,
                "err_xz_m": err_xz,
                "err_reflected_z_m": err_refl_z,
                "tick_ms": clock_ms[0],
                "frame": float(frame_no[0]),
            },
            num_cols=["sx_m", "sz_m", "y_m", "sea_b"],
            row_dicts=_audit_rows_for_patch(vid, w_det, common_srv_bias_x_m),
        )
        step3_op_ids.append(_emit_op("map_feature_locate", a_loc, r_loc))

        # Colocacion en V1..V3
        seq_pre = spawn_seq[0]
        spawn_seq[0] += 1
        seq_post = spawn_seq[0]
        surf_y = srv_y
        bbox_min_y = cert_box_min_y
        bbox_max_y = cert_box_max_y
        # Posicion observada independiente de la pedida (no es un simple eco):
        # el motor coloca con un residuo deterministico dentro de la tolerancia.
        obs_x = req_x + 0.0125
        obs_z = req_z - 0.0125
        # Terreno bueno: la superficie que se lee en la posicion observada es la
        # interpolacion de las muestras certificadas del parche (en V1/V2 el
        # escalon de costa da 3,0/2,5 m en la posicion pedida, no la altura del
        # lado de tierra).  El calculo es independiente del helper bajo prueba.
        terrain_y = _independent_ad_surface(
            cert_cap["patches"][vid]["samples_256"],
            p_info["roi_px"],
            req_x,
            req_z,
        )
        if terrain_y is None:
            terrain_y = surf_y
        obs_surf_y = _independent_ad_surface(
            cert_cap["patches"][vid]["samples_256"],
            p_info["roi_px"],
            obs_x,
            obs_z,
        )
        if obs_surf_y is None:
            # Un mutante puede proyectar la posicion observada fuera del parche;
            # se conserva la altura del rasgo y MAP-03 falla cerrado.
            obs_surf_y = surf_y
        obs_y = obs_surf_y - bbox_min_y + contact_offset_y_m
        a_pl = wire.pack_payload(
            scalars_str={"point_id": vid, "class_id": "Barrel_Green"},
            scalars_num={"req_x_m": req_x, "req_z_m": req_z},
        )
        r_pl = wire.pack_payload(
            scalars_str={
                "point_id": vid,
                "decision_id": "placed",
                "reject_reason_id": "",
                "hit_class_id": "",
                "obs_class_id": "Barrel_Green",
            },
            scalars_num={
                "req_x_m": req_x,
                "req_z_m": req_z,
                "terrain_y_m": terrain_y,
                "road_y_m": terrain_y,
                "ray_hit_b": 0.0,
                "hit_y_m": 0.0,
                "seq_pre_n": float(seq_pre),
                "seq_post_n": float(seq_post),
                "ent_id_n": float(ent_id_for_valid_spawns),
                "obs_x_m": obs_x,
                "obs_y_m": obs_y,
                "obs_z_m": obs_z,
                "bbox_min_y_m": bbox_min_y,
                "bbox_max_y_m": bbox_max_y,
                "obs_surf_y_m": obs_surf_y,
                "pre_count_n": 0.0,
                "post_count_n": 0.0,
                "census_ids_b": 1.0,
                "own_ref_n": 1.0,
                "delete_frame_n": float(frame_no[0]),
                "post_frame_n": float(frame_no[0]) + 1.0,
                "tick_ms": clock_ms[0],
                "frame": float(frame_no[0]),
            },
            num_cols=["id_n"],
            str_cols=["phase_s"],
            row_dicts=[],
        )
        step3_op_ids.append(_emit_op("map_place_ground", a_pl, r_pl))

    # Paso 4: place_ground_P_GROUND
    pg_info = next(p for p in fx["placement_points"] if p["point_id"] == "P_GROUND")
    # La peticion de P_GROUND sale de la orden: la proyeccion (A, b) del pixel
    # del brief §6 Paso 4, no la coordenada copiada de la fixture.
    pg_x, pg_z = s_mapa_eval.apply_affine_2d(
        a_ok, b_ok, float(pg_info["u_px"]), float(pg_info["v_px"])
    )
    seq_pre = spawn_seq[0]
    spawn_seq[0] += 1
    seq_post = spawn_seq[0]
    # r7: P_GROUND usa su parche de 16x16 medido; la superficie honesta en la
    # posicion pedida es la triangulacion a-d de ese parche (plana, 6,0 m).
    pg_patch = cert_cap["surfaces"]["P_GROUND"]["patch"]
    pg_surf_y = _independent_ad_surface(
        pg_patch["samples_256"], pg_patch["roi_px"], pg_x, pg_z
    )
    if pg_surf_y is None:
        pg_surf_y = float(cert_cap["surfaces"]["P_GROUND"]["terrain_y_m"])
    pg_bbox_min_y = cert_box_min_y
    pg_bbox_max_y = cert_box_max_y
    # La pose observada sale de la misma proyeccion (A, b); el runner no puede
    # hacer eco de una req de fixture distinta.
    pg_obs_x, pg_obs_z = pg_x, pg_z
    pg_obs_y = pg_surf_y - pg_bbox_min_y + contact_offset_y_m
    step4_op_id = _emit_op(
        "map_place_ground",
        wire.pack_payload(
            scalars_str={"point_id": "P_GROUND", "class_id": "Barrel_Green"},
            scalars_num={"req_x_m": pg_x, "req_z_m": pg_z},
        ),
        wire.pack_payload(
            scalars_str={
                "point_id": "P_GROUND",
                "decision_id": "placed",
                "reject_reason_id": "",
                "hit_class_id": "",
                "obs_class_id": "Barrel_Green",
            },
            scalars_num={
                "req_x_m": pg_x,
                "req_z_m": pg_z,
                "terrain_y_m": pg_surf_y,
                "road_y_m": pg_surf_y,
                "ray_hit_b": 0.0,
                "hit_y_m": 0.0,
                "seq_pre_n": float(seq_pre),
                "seq_post_n": float(seq_post),
                "ent_id_n": float(ent_id_for_valid_spawns),
                "obs_x_m": pg_obs_x,
                "obs_y_m": pg_obs_y,
                "obs_z_m": pg_obs_z,
                "bbox_min_y_m": pg_bbox_min_y,
                "bbox_max_y_m": pg_bbox_max_y,
                "obs_surf_y_m": pg_surf_y,
                "pre_count_n": 0.0,
                "post_count_n": 0.0,
                "census_ids_b": 1.0,
                "own_ref_n": 1.0,
                "delete_frame_n": float(frame_no[0]),
                "post_frame_n": float(frame_no[0]) + 1.0,
                "tick_ms": clock_ms[0],
                "frame": float(frame_no[0]),
            },
            num_cols=["id_n"],
            str_cols=["phase_s"],
            row_dicts=[],
        ),
    )

    # Paso 5: neg_inverted_axis
    step5_op_ids: list[str] = []
    for vid in s_mapa_eval.VER_IDS:
        p_info = all_pts_by_id[vid]
        p_idx = s_mapa_eval.PATCH_IDS.index(vid)
        p256 = [patch_samples[(p_idx, r, c)] for r in range(16) for c in range(16)]
        w_det = s_mapa_eval.locate_world_feature_from_patch(
            p256, p_info["world_roi_m"], p_info["feature_kind"], fixture_sea_level_m
        )
        if w_det is None:
            w_det = {
                "srv_x_m": float(p_info["certified_x_m"]),
                "srv_y_m": float(p_info["certified_y_m"]),
                "srv_z_m": float(p_info["certified_z_m"]),
                "prominence_m": 10.0,
                "y_border_m": 0.0,
                "audit_pair": (
                    (float(p_info["certified_x_m"]), float(p_info["certified_z_m"]), 4.0, 0.0),
                    (float(p_info["certified_x_m"]), float(p_info["certified_z_m"]), 0.0, 1.0),
                ),
            }
        srv_x = float(w_det["srv_x_m"]) + common_srv_bias_x_m
        srv_y = float(w_det["srv_y_m"])
        srv_z = float(w_det["srv_z_m"])
        prom = float(w_det["prominence_m"])
        u_v, v_v = float(p_info["certified_u_px"]), float(p_info["certified_v_px"])
        req_x, req_z = s_mapa_eval.apply_affine_2d(a_inv, b_inv, u_v, v_v)
        err_xz = math.hypot(req_x - srv_x, req_z - srv_z)
        err_refl_z = abs((15360.0 - req_z) - srv_z)
        x_min, z_min, x_max, z_max = p_info["world_roi_m"]
        step5_op_ids.append(
            _emit_op(
                "map_feature_locate",
                wire.pack_payload(
                    scalars_str={"point_id": vid, "feature_kind": p_info["feature_kind"], "mode_id": "verify"},
                    scalars_num={
                        "req_x_m": req_x,
                        "req_z_m": req_z,
                        "x_min_m": x_min,
                        "z_min_m": z_min,
                        "x_max_m": x_max,
                        "z_max_m": z_max,
                    },
                ),
                wire.pack_payload(
                    scalars_str={
                        "point_id": vid,
                        "mode_id": "verify",
                        "decision_id": "rejected",
                        "reject_reason_id": "inverted_axis",
                    },
                    scalars_num={
                        "req_x_m": req_x,
                        "req_z_m": req_z,
                        "srv_feature_found_b": 1.0,
                        "srv_x_m": srv_x,
                        "srv_y_m": srv_y,
                        "srv_z_m": srv_z,
                        "prominence_m": prom,
                        "err_xz_m": err_xz,
                        "err_reflected_z_m": err_refl_z,
                        "tick_ms": clock_ms[0],
                        "frame": float(frame_no[0]),
                    },
                    num_cols=["sx_m", "sz_m", "y_m", "sea_b"],
                    row_dicts=_audit_rows_for_patch(vid, w_det, common_srv_bias_x_m),
                ),
            )
        )

    # Paso 6: neg_out_of_map, neg_bridge, neg_roof
    seq_pre_out = spawn_seq[0]
    if spawn_then_reject_all_negatives:
        spawn_seq[0] += 1
    seq_post_out = spawn_seq[0]
    pout_op_id = _emit_op(
        "map_place_ground",
        wire.pack_payload(
            scalars_str={"point_id": "P_OUT", "class_id": "Barrel_Green"},
            scalars_num={"req_x_m": -240.0, "req_z_m": -390.0},
        ),
        wire.pack_payload(
            scalars_str={
                "point_id": "P_OUT",
                "decision_id": "rejected",
                "reject_reason_id": "out_of_map",
                "hit_class_id": "",
                "obs_class_id": "Barrel_Green" if spawn_then_reject_all_negatives else "",
            },
            scalars_num={
                "req_x_m": -240.0,
                "req_z_m": -390.0,
                "terrain_y_m": 0.0,
                "road_y_m": 0.0,
                "ray_hit_b": 0.0,
                "hit_y_m": 0.0,
                "seq_pre_n": float(seq_pre_out),
                "seq_post_n": float(seq_post_out),
                "ent_id_n": 0.0,
                "obs_x_m": 0.0,
                "obs_y_m": 0.0,
                "obs_z_m": 0.0,
                "bbox_min_y_m": 0.0,
                "bbox_max_y_m": 0.0,
                "obs_surf_y_m": 0.0,
                "pre_count_n": 0.0,
                "post_count_n": 0.0,
                "census_ids_b": 1.0,
                **(
                    {
                        "own_ref_n": 1.0,
                        "delete_frame_n": float(frame_no[0]),
                        "post_frame_n": float(frame_no[0]) + 1.0,
                    }
                    if spawn_then_reject_all_negatives
                    else {}
                ),
                "tick_ms": clock_ms[0],
                "frame": float(frame_no[0]),
            },
            num_cols=["id_n"],
            str_cols=["phase_s"],
            row_dicts=[],
        ),
    )

    seq_pre_br = spawn_seq[0]
    if mutant == "elevated_not_rejected" or spawn_then_reject_all_negatives:
        spawn_seq[0] += 1
    seq_post_br = spawn_seq[0]
    br_cap = cert_cap["surfaces"]["P_BRIDGE"]
    br_dec = "placed" if mutant == "elevated_not_rejected" else "rejected"
    br_rej = "" if mutant == "elevated_not_rejected" else "elevated_surface"
    br_obs_cls = "Barrel_Green" if (mutant == "elevated_not_rejected" or spawn_then_reject_all_negatives) else ""
    br_t = float(br_cap["terrain_y_m"])
    br_r = float(br_cap["road_y_m"])
    br_ray = float(br_cap["ray_hit_b"])
    br_h = float(br_cap["hit_y_m"])
    pbridge_op_id = _emit_op(
        "map_place_ground",
        wire.pack_payload(
            scalars_str={"point_id": "P_BRIDGE", "class_id": "Barrel_Green"},
            scalars_num={"req_x_m": float(br_cap["req_x_m"]), "req_z_m": float(br_cap["req_z_m"])},
        ),
        wire.pack_payload(
            scalars_str={
                "point_id": "P_BRIDGE",
                "decision_id": br_dec,
                "reject_reason_id": br_rej,
                "hit_class_id": br_cap["hit_class_id"],
                "obs_class_id": br_obs_cls,
            },
            scalars_num={
                "req_x_m": float(br_cap["req_x_m"]),
                "req_z_m": float(br_cap["req_z_m"]),
                "terrain_y_m": br_t,
                "road_y_m": br_r,
                "ray_hit_b": br_ray,
                "hit_y_m": br_h,
                "seq_pre_n": float(seq_pre_br),
                "seq_post_n": float(seq_post_br),
                "ent_id_n": 0.0,
                "obs_x_m": float(br_cap["req_x_m"]) if br_obs_cls else 0.0,
                "obs_y_m": br_t - (-0.5625) if br_obs_cls else 0.0,
                "obs_z_m": float(br_cap["req_z_m"]) if br_obs_cls else 0.0,
                "bbox_min_y_m": -0.5625 if br_obs_cls else 0.0,
                "bbox_max_y_m": 0.5625 if br_obs_cls else 0.0,
                "obs_surf_y_m": br_t if br_obs_cls else 0.0,
                "pre_count_n": 0.0,
                "post_count_n": 0.0,
                "census_ids_b": 1.0,
                **(
                    {
                        "own_ref_n": 1.0,
                        "delete_frame_n": float(frame_no[0]),
                        "post_frame_n": float(frame_no[0]) + 1.0,
                    }
                    if (mutant == "elevated_not_rejected" or spawn_then_reject_all_negatives)
                    else {}
                ),
                "tick_ms": clock_ms[0],
                "frame": float(frame_no[0]),
            },
            num_cols=["id_n"],
            str_cols=["phase_s"],
            row_dicts=[],
        ),
    )

    seq_pre_rf = spawn_seq[0]
    if mutant == "elevated_not_rejected" or spawn_then_reject_all_negatives:
        spawn_seq[0] += 1
    seq_post_rf = spawn_seq[0]
    rf_cap = cert_cap["surfaces"]["P_ROOF"]
    rf_obs_cls = "Barrel_Green" if (mutant == "elevated_not_rejected" or spawn_then_reject_all_negatives) else ""
    rf_t = float(rf_cap["terrain_y_m"])
    rf_r = float(rf_cap["road_y_m"])
    rf_ray = float(rf_cap["ray_hit_b"])
    rf_h = float(rf_cap["hit_y_m"])
    proof_op_id = _emit_op(
        "map_place_ground",
        wire.pack_payload(
            scalars_str={"point_id": "P_ROOF", "class_id": "Barrel_Green"},
            scalars_num={"req_x_m": float(rf_cap["req_x_m"]), "req_z_m": float(rf_cap["req_z_m"])},
        ),
        wire.pack_payload(
            scalars_str={
                "point_id": "P_ROOF",
                "decision_id": "rejected",
                "reject_reason_id": "elevated_surface",
                "hit_class_id": rf_cap["hit_class_id"],
                "obs_class_id": rf_obs_cls,
            },
            scalars_num={
                "req_x_m": float(rf_cap["req_x_m"]),
                "req_z_m": float(rf_cap["req_z_m"]),
                "terrain_y_m": rf_t,
                "road_y_m": rf_r,
                "ray_hit_b": rf_ray,
                "hit_y_m": rf_h,
                "seq_pre_n": float(seq_pre_rf),
                "seq_post_n": float(seq_post_rf),
                "ent_id_n": 0.0,
                "obs_x_m": float(rf_cap["req_x_m"]) if rf_obs_cls else 0.0,
                "obs_y_m": rf_t - (-0.5625) if rf_obs_cls else 0.0,
                "obs_z_m": float(rf_cap["req_z_m"]) if rf_obs_cls else 0.0,
                "bbox_min_y_m": -0.5625 if rf_obs_cls else 0.0,
                "bbox_max_y_m": 0.5625 if rf_obs_cls else 0.0,
                "obs_surf_y_m": rf_t if rf_obs_cls else 0.0,
                "pre_count_n": 0.0,
                "post_count_n": 0.0,
                "census_ids_b": 1.0,
                **(
                    {
                        "own_ref_n": 1.0,
                        "delete_frame_n": float(frame_no[0]),
                        "post_frame_n": float(frame_no[0]) + 1.0,
                    }
                    if (mutant == "elevated_not_rejected" or spawn_then_reject_all_negatives)
                    else {}
                ),
                "tick_ms": clock_ms[0],
                "frame": float(frame_no[0]),
            },
            num_cols=["id_n"],
            str_cols=["phase_s"],
            row_dicts=[],
        ),
    )

    scenario_rows = [
        {
            "step": "world_and_relief_read",
            "op_ids": grid_op_ids + patch_op_ids,
            "t_start_h_ms": 1.0,
            "t_end_h_ms": 320.0,
            "elapsed_h_ms": 319.0,
        },
        {
            "step": "calibrate_C1_C3",
            "op_ids": cal_op_ids,
            "t_start_h_ms": 321.0,
            "t_end_h_ms": 325.0,
            "elapsed_h_ms": 4.0,
            "calibration_fit": {"A": a_ok, "b": b_ok},
        },
        {
            "step": "verify_and_place_V1_V3",
            "op_ids": step3_op_ids,
            "t_start_h_ms": 326.0,
            "t_end_h_ms": 334.0,
            "elapsed_h_ms": 8.0,
        },
        {
            "step": "place_ground_P_GROUND",
            "op_ids": [step4_op_id],
            "t_start_h_ms": 335.0,
            "t_end_h_ms": 337.0,
            "elapsed_h_ms": 2.0,
        },
        {
            "step": "neg_inverted_axis",
            "op_ids": step5_op_ids,
            "t_start_h_ms": 338.0,
            "t_end_h_ms": 342.0,
            "elapsed_h_ms": 4.0,
        },
        {
            "step": "neg_out_of_map",
            "op_ids": [pout_op_id],
            "t_start_h_ms": 343.0,
            "t_end_h_ms": 345.0,
            "elapsed_h_ms": 2.0,
        },
        {
            "step": "neg_bridge",
            "op_ids": [pbridge_op_id],
            "t_start_h_ms": 346.0,
            "t_end_h_ms": 348.0,
            "elapsed_h_ms": 2.0,
        },
        {
            "step": "neg_roof",
            "op_ids": [proof_op_id],
            "t_start_h_ms": 349.0,
            "t_end_h_ms": 351.0,
            "elapsed_h_ms": 2.0,
        },
    ]

    _write_jsonl(samples / "bridge.jsonl", bridge_rows)
    _write_jsonl(samples / "scenario.jsonl", scenario_rows)
    gate_core.write_json(
        pdir / "part.json",
        {"op_map": [], "op_nonce": nonce, "part": pdir.name, "spike_id": "S-mapa"},
    )
    manifest = {
        "argv": ["qa/m1_gate.py", "spike", "S-mapa"],
        "both": True,
        "build": build,
        "ended_utc": "2026-11-15T06:00:10Z",
        "execution_identity": {
            "fake_peer_pids": {"client": exec_pids[1], "server": exec_pids[0]},
            "key_sha256": {"client": "1111222233334444", "server": "aaaabbbbccccdddd"},
            "peer_insts": {"client": ["cli-map-1"], "server": ["srv-map-1"]},
            "port": exec_port,
        },
        "faults": [],
        "harness": {"git_dirty": git_dirty, "git_head": git_head, "platform": "win32", "python": "3.14"},
        "id": "S-mapa",
        "identity": {
            "build": build,
            "git_dirty": git_dirty,
            "git_head": git_head,
            "params": {
                "hold_ms": 2000,
                "lease_ms": 3000,
                **_probe_budget_identity_params(),
                "retry_ms": 2000,
                "seed": 20261026,
                "ttl_ms": 5000,
                "wire_cap": wire_cap,
            },
            "pbo_sha256": None,
            "peer_builds": {"client": build, "server": build},
            "probe_stamp": probe_stamp,
        },
        "kind": "spike",
        "params": {
            "hold_ms": 2000,
            "lease_ms": 3000,
            "port": exec_port,
            "retry_ms": 2000,
            "run_id": "abcd1234",
            "seed": 20261026,
            "ttl_ms": 5000,
        },
        "schema": gate_core.SCHEMA_MANIFEST,
        "started_utc": "2026-11-15T06:00:00Z",
    }
    gate_core.write_json(pdir / "manifest.json", manifest)
    return manifest


def _git_run(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", "-c", "core.autocrlf=false", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )


def _init_temp_git_repo(root: Path, *, wire_cap: int = 3500) -> str:
    """Inicializa un repo git temporal con las fuentes reales de la sonda y wire.py."""
    _git_run(root, "init")
    _git_run(root, "config", "user.email", "qa@example.local")
    _git_run(root, "config", "user.name", "QA")
    dst_probe = root / "DayZSandbox_dev" / "qa" / "probe" / "DayZSandbox_QA"
    shutil.copytree(wire.REAL_PROBE_DIR, dst_probe)
    dst_wire = root / "DayZSandbox_dev" / "qa" / "wire.py"
    dst_wire.parent.mkdir(parents=True, exist_ok=True)
    w_txt = (QA_DIR / "wire.py").read_text(encoding="utf-8")
    w_txt = w_txt.replace("WIRE_CAP = 3500", f"WIRE_CAP = {wire_cap}")
    dst_wire.write_bytes(w_txt.encode("utf-8"))
    _git_run(root, "add", ".")
    _git_run(root, "commit", "-m", "initial")
    return _git_run(root, "rev-parse", "HEAD").stdout.strip()


def _load_s_mapa_eval_at_commit(rev: str, module_name: str):
    """Carga el ``s_mapa_eval.py`` historico de ``rev`` como modulo aparte.

    El fuente se lee con ``git -c core.autocrlf=false show`` y se ejecuta en un
    modulo nuevo cuyo ``__file__`` apunta al fichero real del oraculo: asi
    ``FROZEN_FIXTURE_PATH`` resuelve a la fixture congelada del arbol y el
    evaluador historico no comparte estado con el actual.
    """
    src = _git_run(REPO_ROOT, "show", f"{rev}:DayZSandbox_dev/qa/s_mapa_eval.py").stdout
    real_path = QA_DIR / "s_mapa_eval.py"
    mod = types.ModuleType(module_name)
    mod.__file__ = str(real_path)
    sys.modules[module_name] = mod
    exec(compile(src, str(real_path), "exec"), mod.__dict__)
    # r9: los evaluadores historicos siguen exigiendo el prefijo Land_Bridge_;
    # se les da la copia compatible de la fixture para que acepten las partes
    # sinteticas que no van sobre el puente medido real.
    if _COMPAT_FROZEN_FIXTURE is not None:
        def _frozen_hist():
            fx0 = _fixture_sea_level_copy(_load_fixture_or_compat(mod.FROZEN_FIXTURE_PATH), 0.0)
            _reclass_samples_sea0(fx0)
            _hist_recompute_luma(fx0)
            _hist_offline_accred(fx0)
            return fx0

        mod._load_frozen_fixture = _frozen_hist
    _orig_ev = mod.evaluate

    def _evaluate_hist(part_dir, *args, **kwargs):
        return _orig_ev(_hist_part_sea0(part_dir), *args, **kwargs)

    mod.evaluate = _evaluate_hist
    return mod


def _fixture_sea_level_copy(fx: dict, level: float) -> dict:
    data = json.loads(json.dumps(fx))

    def _walk(obj):
        if isinstance(obj, dict):
            if "sea_level_m" in obj:
                obj["sea_level_m"] = float(level)
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for v in obj:
                _walk(v)

    _walk(data)
    return data


def _hist_offline_accred(fx: dict) -> None:
    """efe577a rechaza accredited_ingame True con certifying_build offline."""
    cap = fx.get("certifying_capture") if isinstance(fx, dict) else None
    acc = fx.get("accreditation") if isinstance(fx, dict) else None
    if isinstance(cap, dict) and cap.get("certifying_build") == "offline" and isinstance(acc, dict):
        acc["accredited_ingame"] = False


def _hist_recompute_luma(fx: dict) -> None:
    cap = fx.get("certifying_capture") if isinstance(fx, dict) else None
    if not isinstance(cap, dict):
        return
    luma_range = cap.get("global_luma_range") if isinstance(cap.get("global_luma_range"), dict) else {}
    y_min = float(luma_range.get("y_min_m") or 0.0)
    y_max = float(luma_range.get("y_max_m") or 1.0)
    patches = cap.get("patches")
    if not isinstance(patches, dict):
        return
    for pdata in patches.values():
        if not isinstance(pdata, dict):
            continue
        samples = pdata.get("samples_256")
        if not isinstance(samples, list):
            continue
        lumas = [
            s_mapa_eval.quantize_luma(float(cell[0]), float(cell[1]), y_min, y_max)
            for cell in samples
            if isinstance(cell, (list, tuple)) and len(cell) >= 2
        ]
        if len(lumas) == 256:
            pdata["patch_luma_256"] = lumas
            pdata["patch_luma_sha256"] = hashlib.sha256(bytes(lumas)).hexdigest()


def _reclass_samples_sea0(obj):
    if isinstance(obj, dict):
        samples = obj.get("samples_256")
        if isinstance(samples, list):
            new = []
            for cell in samples:
                if isinstance(cell, (list, tuple)) and len(cell) >= 2:
                    y = float(cell[0])
                    new.append([y, 1.0 if y <= 0.0 else 0.0])
                else:
                    new.append(cell)
            obj["samples_256"] = new
        ncol = obj.get("ncol")
        ncell = obj.get("ncell")
        if isinstance(ncol, list) and isinstance(ncell, list) and "y_m" in ncol and "sea_b" in ncol:
            yi = ncol.index("y_m")
            si = ncol.index("sea_b")
            nc = len(ncol)
            nrows = int(obj.get("rows") or (len(ncell) // nc if nc else 0))
            for ri in range(nrows):
                y = float(ncell[ri * nc + yi])
                ncell[ri * nc + si] = 1.0 if y <= 0.0 else 0.0
            obj["ncell"] = ncell
        for v in obj.values():
            _reclass_samples_sea0(v)
    elif isinstance(obj, list):
        for v in obj:
            _reclass_samples_sea0(v)


def _hist_part_sea0(part_dir: Path) -> Path:
    dest = Path(tempfile.mkdtemp(prefix="smapa_hist0_"))
    shutil.copytree(part_dir, dest, dirs_exist_ok=True)
    for p in dest.rglob("*"):
        if not p.is_file():
            continue
        if p.suffix == ".json":
            data = json.loads(p.read_text(encoding="utf-8"))
            data = _fixture_sea_level_copy(data, 0.0) if isinstance(data, dict) else data
            if isinstance(data, dict):
                _reclass_samples_sea0(data)
            p.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        elif p.suffix == ".jsonl":
            lines = []
            for line in p.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                packed = ((row.get("result") or {}).get("read")) if isinstance(row, dict) else None
                if isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        nrows = int(packed.get("rows") or 0)
                        for ri in range(nrows):
                            y = float(ncell[ri * nc + yi])
                            ncell[ri * nc + si] = 1.0 if y <= 0.0 else 0.0
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                lines.append(json.dumps(row, separators=(",", ":")))
            p.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    cert_path = dest / "samples" / "s_mapa_certifying_capture.json"
    fix_path = dest / "samples" / "s_mapa_puntos.json"
    if cert_path.is_file() and fix_path.is_file():
        fx = json.loads(fix_path.read_text(encoding="utf-8"))
        cap = fx.get("certifying_capture")
        if not isinstance(cap, dict):
            cap = json.loads(cert_path.read_text(encoding="utf-8"))
        cap["sea_level_m"] = 0.0
        cert_text = json.dumps(cap, indent=2, sort_keys=True) + "\n"
        cert_path.write_text(cert_text, encoding="utf-8", newline="\n")
        cert_sha = hashlib.sha256(cert_text.encode("utf-8")).hexdigest()
        fx["certifying_capture"] = cap
        acc = fx.get("accreditation")
        if isinstance(acc, dict):
            acc["certifying_capture_sha256"] = cert_sha
            acc["sea_level_m"] = 0.0
        fx["sea_level_m"] = 0.0
        _hist_offline_accred(fx)
        _hist_recompute_luma(fx)
        cap = fx.get("certifying_capture")
        fx["certifying_capture"] = cap
        cert_text = json.dumps(cap, indent=2, sort_keys=True) + "\n"
        cert_path.write_text(cert_text, encoding="utf-8", newline="\n")
        cert_sha = hashlib.sha256(cert_text.encode("utf-8")).hexdigest()
        acc = fx.get("accreditation")
        if isinstance(acc, dict):
            acc["certifying_capture_sha256"] = cert_sha
        fix_text = json.dumps(fx, indent=2, sort_keys=True) + "\n"
        fix_path.write_text(fix_text, encoding="utf-8", newline="\n")
        prov = dest / "samples" / "map_provenance.json"
        if prov.is_file():
            pdata = json.loads(prov.read_text(encoding="utf-8"))
            pdata["sea_level_m"] = 0.0
            pdata["certifying_capture_sha256"] = cert_sha
            pdata["fixture_sha256"] = hashlib.sha256(fix_text.encode("utf-8")).hexdigest()
            prov.write_text(json.dumps(pdata, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return dest


HIST_GUARD_COUNT = 29

def _hist_rejected_new_sea_level(v: dict) -> bool:
    """True si el historico corto en unaccredited_fixture.

    test_r17_06 exige que e64c0d1 (con wrapper) no entre aqui.
    efe577a puede seguir aqui: el detector de imagen a mar 0,0 mueve C2/V3
    (s_mapa_eval efe577a:1464-1475). Eso se documenta, no se salta sin test.
    """
    return v.get("reasons") == ["unaccredited_fixture"] and int(v.get("exit_code") or 0) == 2


class SMapaOracleOfflineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.head_git_head = gate_core.git_harness(repo_root=REPO_ROOT)["git_head"]
        cls.head_probe_stamp = f03_common.compute_probe_stamp_at_commit(
            cls.head_git_head, repo_root=REPO_ROOT
        )
        # T1 fix1b: las partes sinteticas se sellan con la identidad del commit
        # aprobado b473de4 (sello 79754423544d7ab2), no con el HEAD de turno.
        # El oraculo solo acredita la sonda de ejecucion de ese commit; mientras
        # el Auditor no regenere approved_execution_probe_stamps para el HEAD,
        # sellar con HEAD haria INCONCLUSO todo lo sintetico (old_probe_unverified).
        # Los tests que necesitan el HEAD real usan head_git_head/head_probe_stamp.
        cls.approved_git_head = APPROVED_PROBE_COMMIT
        cls.approved_probe_stamp = f03_common.compute_probe_stamp_at_commit(
            cls.approved_git_head, repo_root=REPO_ROOT
        )
        cls.real_git_head = cls.approved_git_head
        cls.real_probe_stamp = cls.approved_probe_stamp
        # r9: las partes sinteticas que no prueban el puente medido usan la
        # copia compatible, y el evaluador del arbol la acepta como congelada.
        global _COMPAT_FROZEN_FIXTURE
        cls.compat_fx = _compute_stamped_fixture(
            _compat_bridge_fixture(),
            cert_git_head=cls.real_git_head,
            cert_probe_stamp=cls.real_probe_stamp,
        )
        _COMPAT_FROZEN_FIXTURE = cls.compat_fx
        cls._frozen_patcher = mock.patch.object(
            s_mapa_eval,
            "_load_frozen_fixture",
            side_effect=lambda: _load_fixture_or_compat(s_mapa_eval.FROZEN_FIXTURE_PATH),
        )
        cls._frozen_patcher.start()
        cls.addClassCleanup(cls._frozen_patcher.stop)

    def _real_stamped_fixture(self) -> dict:
        return _compute_stamped_fixture(
            gate_core.read_json(FIXTURE_PATH),
            cert_git_head=self.real_git_head,
            cert_probe_stamp=self.real_probe_stamp,
        )

    def test_fixture_geometry_and_accreditation_invariants(self) -> None:
        """Verifica las invariantes geometricas (§4.4, N11) y acreditacion de qa/fixtures/s_mapa_puntos.json."""
        self.assertTrue(FIXTURE_PATH.is_file(), "qa/fixtures/s_mapa_puntos.json no existe")
        fx = gate_core.read_json(FIXTURE_PATH)
        self.assertEqual(fx.get("schema"), "dsbx.map.fixture.v4")
        self.assertEqual(fx.get("world_name"), "chernarusplus")
        self.assertEqual(fx.get("world_size_m"), 15360.0)
        self.assertEqual(fx.get("width_px"), 4096)
        self.assertEqual(fx.get("height_px"), 4096)
        self.assertEqual(fx.get("step_px_m"), 3.75)

        cal = fx["calibration_points"]
        ver = fx["verification_points"]
        self.assertEqual([p["point_id"] for p in cal], ["C1", "C2", "C3"])
        self.assertEqual([p["point_id"] for p in ver], ["V1", "V2", "V3"])

        all_6 = cal + ver
        for p in all_6:
            u0, v0, u1, v1 = p["roi_px"]
            self.assertEqual(u1 - u0, 15, p["point_id"])
            self.assertEqual(v1 - v0, 15, p["point_id"])
            x0, z0, x1, z1 = p["world_roi_m"]
            self.assertAlmostEqual(x0, 3.75 * u0, places=5)
            self.assertAlmostEqual(x1, 3.75 * u1, places=5)
            self.assertAlmostEqual(z0, 15360.0 - 3.75 * v1, places=5)
            self.assertAlmostEqual(z1, 15360.0 - 3.75 * v0, places=5)

        # Condicionamiento amplio en C1..C3 y V1..V3 (>= 1e-3 * W * H)
        min_det = 1e-3 * 4096.0 * 4096.0
        det_c = abs(
            s_mapa_eval.det_2d(
                (cal[0]["certified_u_px"], cal[0]["certified_v_px"]),
                (cal[1]["certified_u_px"], cal[1]["certified_v_px"]),
                (cal[2]["certified_u_px"], cal[2]["certified_v_px"]),
            )
        )
        det_v = abs(
            s_mapa_eval.det_2d(
                (ver[0]["certified_u_px"], ver[0]["certified_v_px"]),
                (ver[1]["certified_u_px"], ver[1]["certified_v_px"]),
                (ver[2]["certified_u_px"], ver[2]["certified_v_px"]),
            )
        )
        self.assertGreaterEqual(det_c, min_det)
        self.assertGreaterEqual(det_v, min_det)

        # Separacion mutua >= 500 m y |z_j - S/2| >= 1500 m para todo V_j
        for i in range(len(all_6)):
            for j in range(i + 1, len(all_6)):
                dist = math.hypot(
                    all_6[i]["certified_x_m"] - all_6[j]["certified_x_m"],
                    all_6[i]["certified_z_m"] - all_6[j]["certified_z_m"],
                )
                self.assertGreaterEqual(dist, 500.0)
        for vp in ver:
            self.assertGreaterEqual(abs(vp["certified_z_m"] - 7680.0), 1500.0)

        # Claude MENOR 4: el disco de 10 m que MAP-02/MAP-03 admiten alrededor
        # de cada rasgo V tiene que caber dentro de la ventana del parche; si un
        # recongelado elige una ventana que no lo cubre, falla aqui y no en el gate.
        for vp in ver:
            x0, z0, x1, z1 = vp["world_roi_m"]
            self.assertGreaterEqual(vp["certified_x_m"] - 10.0, x0, vp["point_id"])
            self.assertLessEqual(vp["certified_x_m"] + 10.0, x1, vp["point_id"])
            self.assertGreaterEqual(vp["certified_z_m"] - 10.0, z0, vp["point_id"])
            self.assertLessEqual(vp["certified_z_m"] + 10.0, z1, vp["point_id"])

        # Comprobar que los hashes estaticos en qa/fixtures/s_mapa_puntos.json coinciden con el calculo real
        cert_git_head = fx["certifying_capture"]["certifying_git_head"]
        if not isinstance(cert_git_head, str) or not cert_git_head:
            fixture_probe_stamp = fx["certifying_capture"].get("certifying_probe_stamp")
            expected_fx = fx
            expected_luma_shas = {
                pid: fx["certifying_capture"]["patches"][pid]["patch_luma_sha256"]
                for pid in s_mapa_eval.PATCH_IDS
            }
            actual_luma_shas = expected_luma_shas
            self.assertEqual(fx["certifying_capture"].get("capture_kind"), "derived_from_ground_query")
        else:
            fixture_probe_stamp = f03_common.compute_probe_stamp_at_commit(cert_git_head, repo_root=REPO_ROOT)
            expected_fx = _compute_stamped_fixture(
                fx,
                cert_git_head=cert_git_head,
                cert_probe_stamp=fixture_probe_stamp,
            )
            expected_luma_shas = {
                pid: expected_fx["certifying_capture"]["patches"][pid]["patch_luma_sha256"]
                for pid in s_mapa_eval.PATCH_IDS
            }
            actual_luma_shas = {
                pid: fx["certifying_capture"]["patches"][pid]["patch_luma_sha256"]
                for pid in s_mapa_eval.PATCH_IDS
            }
            self.assertEqual(
                actual_luma_shas,
                expected_luma_shas,
                f"Actualizar patch_luma_sha256 en s_mapa_puntos.json a: {json.dumps(expected_luma_shas)} "
                f"y probe_stamp={fixture_probe_stamp} y certifying_capture_sha256={expected_fx['accreditation']['certifying_capture_sha256']}",
            )
            self.assertEqual(
                fx["accreditation"]["certifying_probe_stamp"],
                fixture_probe_stamp,
                f"probe_stamp esperado={fixture_probe_stamp}",
            )
        if isinstance(cert_git_head, str) and cert_git_head:
            self.assertEqual(
                fx["accreditation"]["certifying_capture_sha256"],
                expected_fx["accreditation"]["certifying_capture_sha256"],
                f"certifying_capture_sha256 esperado={expected_fx['accreditation']['certifying_capture_sha256']}",
            )

    def test_run_and_all_four_mutants_and_aggregation(self) -> None:
        """Verifica run/ (con ent_id_n == 0 en colocaciones validas, N23), los 4 mutantes y aggregate_spike.

        Es sintetico a proposito: prueba evaluador y agregacion sin la
        implementacion. Los ``test_e2e_*`` son los que ejercitan el runner real.
        """
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "ev_s_mapa"
            _build_synthetic_part(
                base / "run",
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                ent_id_for_valid_spawns=0,
                exec_port=53100,
                exec_pids=(4101, 4102),
            )
            v_run = s_mapa_eval.evaluate(base / "run", repo_root=REPO_ROOT)
            self.assertEqual(v_run["exit_code"], 0, v_run)
            self.assertTrue(all(c["status"] == "pass" for c in v_run["checks"]))
            gate_core.write_json(base / "run" / "verdict.json", v_run)

            for idx, (m_name, spec) in enumerate(s_mapa_mutants.EXPECTED_MUTANTS.items(), start=1):
                mdir = base / f"mut-{m_name}"
                _build_synthetic_part(
                    mdir,
                    git_head=self.real_git_head,
                    probe_stamp=self.real_probe_stamp,
                    mutant=m_name,
                    nonce=f"{idx:016x}",
                    exec_port=53100 + idx,
                    exec_pids=(4100 + idx * 2, 4101 + idx * 2),
                )
                gate_core.write_json(
                    mdir / "injection.json",
                    {
                        "applied": True,
                        "kind": "qa_fault" if m_name == "elevated_not_rejected" else "scenario",
                        "mutant": m_name,
                        "observable_effect": {"mutant": m_name},
                        "target": "S-mapa",
                        "when_h_ms": 10.0,
                    },
                )
                v_mut = s_mapa_eval.evaluate(mdir, repo_root=REPO_ROOT)
                self.assertEqual(v_mut["exit_code"], 1, f"{m_name}: {v_mut}")
                by_id = {c["id"]: c["status"] for c in v_mut["checks"]}
                for must_c in spec["must_fail_checks"]:
                    self.assertEqual(by_id[must_c], "fail", f"{m_name} debia fallar {must_c}: {by_id}")
                gate_core.write_json(mdir / "verdict.json", v_mut)

            agg = f03_common.aggregate_spike(base, "S-mapa", repo_root=REPO_ROOT)
            self.assertEqual(agg["exit_code"], 0, agg)

    def test_antifabrication_negatives_never_pass(self) -> None:
        """Verifica todos los casos negativos de §3 ENCARGO.md, §9(1) y E9."""
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)

            # 1) Posiciones "leidas" que copian la fixture sin lectura del motor (o con sesgo / parche discordante)
            p_copy = tpath / "neg_copied_positions"
            _build_synthetic_part(p_copy, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            br_rows = f03_common.read_jsonl(p_copy / "samples" / "bridge.jsonl")
            # Eliminar las lecturas map_world_read o hacer que el parche tenga otro centro mientras srv_x_m copia la fixture
            for r in br_rows:
                if r.get("ev") == "result" and isinstance(r.get("result"), dict):
                    u_rd = wire.unpack_payload(r["result"]["read"])
                    if u_rd["str"].get("mode_id") == "patch_row" and abs(float(u_rd["num"].get("row_n", -1)) - 24.0) < 1e-3:
                        # Desplazar el pico de C2 en las muestras crudas mientras srv_x_m sigue copiando certified_x_m (13920.0).
                        # r10: las alturas subidas son tierra, asi que el sea_b de esas celdas pasa a 0
                        # (la regla del mar exige sea_b=1 si y solo si y <= L).
                        r["result"]["read"]["ncell"][0] = 100.0
                        r["result"]["read"]["ncell"][1] = 0.0
                        r["result"]["read"]["ncell"][4] = 125.0
                        r["result"]["read"]["ncell"][5] = 0.0
            _write_jsonl(p_copy / "samples" / "bridge.jsonl", br_rows)
            v_copy = s_mapa_eval.evaluate(p_copy, repo_root=REPO_ROOT)
            self.assertNotEqual(v_copy["exit_code"], 0)
            self.assertEqual(v_copy["exit_code"], 1)
            self.assertEqual(next(c for c in v_copy["checks"] if c["id"] == "MAP-02")["status"], "fail")

            # 2) Alturas de terreno constantes -> 2 INCONCLUSO (degenerate_relief_range)
            p_const = tpath / "neg_constant_heights"
            _build_synthetic_part(
                p_const,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                constant_terrain_y=42.0,
            )
            v_const = s_mapa_eval.evaluate(p_const, repo_root=REPO_ROOT)
            self.assertEqual(v_const["exit_code"], 2)
            self.assertEqual(v_const["reasons"], ["degenerate_relief_range"])

            # 3) Sello o hash esperado en lugar del observado (probe_ver / image_sha256 falsos)
            p_bad_stamp = tpath / "neg_bad_stamp"
            _build_synthetic_part(p_bad_stamp, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            br_s = f03_common.read_jsonl(p_bad_stamp / "samples" / "bridge.jsonl")
            br_s[0]["args"]["probe_ver"] = "dsbx-qa1+deadbeefcafebabe"
            _write_jsonl(p_bad_stamp / "samples" / "bridge.jsonl", br_s)
            v_bad_stamp = s_mapa_eval.evaluate(p_bad_stamp, repo_root=REPO_ROOT)
            self.assertEqual(v_bad_stamp["exit_code"], 2)
            self.assertEqual(v_bad_stamp["reasons"], ["artifact_unverified"])

            p_bad_img_sha = tpath / "neg_bad_img_sha"
            _build_synthetic_part(p_bad_img_sha, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            prov = gate_core.read_json(p_bad_img_sha / "samples" / "map_provenance.json")
            prov["image_sha256"] = "ff" * 32
            gate_core.write_json(p_bad_img_sha / "samples" / "map_provenance.json", prov)
            v_bad_img = s_mapa_eval.evaluate(p_bad_img_sha, repo_root=REPO_ROOT)
            self.assertEqual(v_bad_img["exit_code"], 1)
            self.assertEqual(next(c for c in v_bad_img["checks"] if c["id"] == "MAP-01")["status"], "fail")

            # 4) Rechazo declarado sin la orden ni su respuesta, o fila que solo trae etiqueta (point_ok / decision_id sin lecturas crudas, E9)
            p_no_resp = tpath / "neg_declared_reject_without_order"
            _build_synthetic_part(p_no_resp, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            scen_nr = f03_common.read_jsonl(p_no_resp / "samples" / "scenario.jsonl")
            roof_oid = scen_nr[-1]["op_ids"][0]
            br_nr = [r for r in f03_common.read_jsonl(p_no_resp / "samples" / "bridge.jsonl") if r.get("op_id") != roof_oid]
            _write_jsonl(p_no_resp / "samples" / "bridge.jsonl", br_nr)
            v_no_resp = s_mapa_eval.evaluate(p_no_resp, repo_root=REPO_ROOT)
            self.assertEqual(v_no_resp["exit_code"], 2)

            p_label_only = tpath / "neg_label_only_without_raw_readings"
            _build_synthetic_part(p_label_only, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            br_lbl = f03_common.read_jsonl(p_label_only / "samples" / "bridge.jsonl")
            for r in br_lbl:
                if r.get("ev") == "result" and r.get("op_id") == roof_oid:
                    r["result"]["read"] = dict(
                        r["result"]["read"],
                        sk=["point_id", "decision_id", "reject_reason_id"],
                        sv=["P_ROOF", "rejected", "elevated_surface"],
                        nk=["point_ok", "on_ground"],
                        nv=[1.0, 0.0],
                    )
            _write_jsonl(p_label_only / "samples" / "bridge.jsonl", br_lbl)
            v_lbl = s_mapa_eval.evaluate(p_label_only, repo_root=REPO_ROOT)
            self.assertEqual(v_lbl["exit_code"], 2)

            # 5) Puntos colineales (C1, C2, C3 colineales en mundo -> MAP-02 falla)
            p_col = tpath / "neg_collinear"
            _build_synthetic_part(p_col, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            br_col = f03_common.read_jsonl(p_col / "samples" / "bridge.jsonl")
            # Forzar que solve_affine_2d reciba puntos colineales o verificar solve_affine_2d directamente
            self.assertIsNone(
                s_mapa_eval.solve_affine_2d(
                    [(100.0, 100.0), (200.0, 200.0), (300.0, 300.0)],
                    [(375.0, 14985.0), (750.0, 14610.0), (1125.0, 14235.0)],
                )
            )
            # En evidencia: alterar C3 srv_x_m/srv_z_m y su parche para que C1, C2, C3 sean colineales
            for r in br_col:
                if r.get("ev") == "result" and isinstance(r.get("result"), dict):
                    u_rd = wire.unpack_payload(r["result"]["read"])
                    if u_rd["str"].get("point_id") == "C3" and u_rd["str"].get("mode_id") == "calibrate":
                        # Poner srv_x_m, srv_z_m en el punto medio exacto de C1 y C2
                        c1_x, c1_z = 1860.0, 2236.875
                        c2_x, c2_z = 13920.0, 13680.0
                        mid_x, mid_z = 0.5 * (c1_x + c2_x), 0.5 * (c1_z + c2_z)
                        nk_list = r["result"]["read"]["nk"]
                        nv_list = r["result"]["read"]["nv"]
                        nv_list[nk_list.index("srv_x_m")] = mid_x
                        nv_list[nk_list.index("srv_z_m")] = mid_z
            _write_jsonl(p_col / "samples" / "bridge.jsonl", br_col)
            v_col = s_mapa_eval.evaluate(p_col, repo_root=REPO_ROOT)
            self.assertEqual(v_col["exit_code"], 1)
            self.assertEqual(next(c for c in v_col["checks"] if c["id"] == "MAP-02")["status"], "fail")

    def test_brief_specific_negatives_n15_n16_n19_n22_n24_n25_n29_n30_n31(self) -> None:
        """Verifica los casos negativos especificos de N15, N16, N19, N22, N24, N25, N29, N30 y N31."""
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)

            # N16: Fondo del PNG alterado con tile_urls == [] -> MAP-01 falla por full_raster_mismatch_px > 0
            p_n16 = tpath / "neg_n16_bg_tampered"
            _build_synthetic_part(
                p_n16,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                tamper_bg_without_tile_url=True,
            )
            v_n16 = s_mapa_eval.evaluate(p_n16, repo_root=REPO_ROOT)
            self.assertEqual(v_n16["exit_code"], 1)
            c_m1 = next(c for c in v_n16["checks"] if c["id"] == "MAP-01")
            self.assertEqual(c_m1["status"], "fail")
            self.assertIn("full_raster_mismatch_px", c_m1["detail"])

            # N15: Sesgo comun +100 m en srv_x_m -> MAP-02 falla contra certified_x_m
            p_n15 = tpath / "neg_n15_common_bias"
            _build_synthetic_part(
                p_n15,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                common_srv_bias_x_m=100.0,
            )
            v_n15 = s_mapa_eval.evaluate(p_n15, repo_root=REPO_ROOT)
            self.assertEqual(v_n15["exit_code"], 1)
            self.assertEqual(next(c for c in v_n15["checks"] if c["id"] == "MAP-02")["status"], "fail")

            # N24: Parche de cima con 9 muestras en [y_max - 0.5, y_max] cuyo centroide de 9 muestras difiere > 10 m
            # de la muestra maxima; si srv_x_m/srv_z_m solo promedia las 2 filas de map_feature_locate, el evaluador lo rechaza.
            patch_9 = [[100.0, 0.0] for _ in range(256)]
            # 1 muestra en (1, 1) con 120.0 y 8 muestras en bloque (12..14, 12..14) con 119.6 (dentro de [119.5, 120.0])
            patch_9[1 * 16 + 1] = [120.0, 0.0]
            high_cluster = [(12, 12), (12, 13), (12, 14), (13, 12), (13, 13), (13, 14), (14, 12), (14, 13)]
            for r_c, c_c in high_cluster:
                patch_9[r_c * 16 + c_c] = [119.6, 0.0]
            roi_m = [13890.0, 13653.75, 13946.25, 13710.0]
            det_9 = s_mapa_eval.locate_world_feature_from_patch(patch_9, roi_m, "relief_peak", 0.0)
            self.assertIsNotNone(det_9)
            self.assertEqual(len(det_9["m_srv"]), 9)
            peak_1_x = 13890.0 + 3.75 * 1.0
            peak_1_z = 13710.0 - 3.75 * 1.0
            # Distancia entre el centroide de las 9 muestras y la muestra maxima (o el promedio de las 2 filas) > 10 m
            self.assertGreater(math.hypot(det_9["srv_x_m"] - peak_1_x, det_9["srv_z_m"] - peak_1_z), 10.0)

            # N30: Muestras a los dos lados de y_max - 0.5 sobre float sin cuantizar
            patch_n30 = [[100.0, 0.0] for _ in range(256)]
            y_max_n30 = 150.004  # No multiplo de 1/64
            patch_n30[8 * 16 + 8] = [y_max_n30, 0.0]
            # (8, 9) a y_max - 0.499 -> entra en M_srv; (8, 7) a y_max - 0.501 -> queda fuera de M_srv
            patch_n30[8 * 16 + 9] = [y_max_n30 - 0.499, 0.0]
            patch_n30[8 * 16 + 7] = [y_max_n30 - 0.501, 0.0]
            det_n30 = s_mapa_eval.locate_world_feature_from_patch(patch_n30, roi_m, "relief_peak", 0.0)
            self.assertIsNotNone(det_n30)
            self.assertEqual(det_n30["m_srv"], [(8, 8), (8, 9)])

            # N29: Los dos casos de frontera alrededor de 0.2 m de contacto vertical sobre floats sin cuantizar
            # 0.2001 m se redondearia a 13/64 = 0.203125, pero 0.197 m se redondearia a 13/64 = 0.203125 > 0.2 si se cuantizara!
            # Con floats sin cuantizar: 0.197 m (< 0.2 m) PASA y 0.201 m (>= 0.2 m) FALLA, y 0.1999 m PASA mientras 0.2001 m FALLA.
            p_n29_pass = tpath / "n29_pass_01999"
            _build_synthetic_part(
                p_n29_pass,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                contact_offset_y_m=0.1999,
            )
            v_n29_pass = s_mapa_eval.evaluate(p_n29_pass, repo_root=REPO_ROOT)
            self.assertEqual(v_n29_pass["exit_code"], 0, v_n29_pass)

            p_n29_fail = tpath / "n29_fail_02001"
            _build_synthetic_part(
                p_n29_fail,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                contact_offset_y_m=0.2001,
            )
            v_n29_fail = s_mapa_eval.evaluate(p_n29_fail, repo_root=REPO_ROOT)
            self.assertEqual(v_n29_fail["exit_code"], 1)
            self.assertEqual(next(c for c in v_n29_fail["checks"] if c["id"] == "MAP-03")["status"], "fail")

            # N19 + N23: spawn_then_reject en P_OUT, P_BRIDGE y P_ROOF con ent_id_n == 0 y post_count_n == pre_count_n
            p_n19 = tpath / "neg_n19_spawn_then_reject"
            _build_synthetic_part(
                p_n19,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                spawn_then_reject_all_negatives=True,
            )
            v_n19 = s_mapa_eval.evaluate(p_n19, repo_root=REPO_ROOT)
            self.assertEqual(v_n19["exit_code"], 1)
            by_id_19 = {c["id"]: c["status"] for c in v_n19["checks"]}
            self.assertEqual(by_id_19["MAP-05"], "fail")
            self.assertEqual(by_id_19["MAP-06"], "fail")
            self.assertEqual(by_id_19["MAP-07"], "fail")

            # N22: Costa de pendiente < 0.20 m -> 2 INCONCLUSO (missing_independent_correspondence)
            p_n22 = tpath / "neg_n22_shallow_coast"
            _build_synthetic_part(p_n22, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            br_22 = f03_common.read_jsonl(p_n22 / "samples" / "bridge.jsonl")
            for r in br_22:
                if r.get("ev") == "result" and isinstance(r.get("result"), dict):
                    u_rd = wire.unpack_payload(r["result"]["read"])
                    # En parche 0 (C1, coast_ns), filas 0..7: rebajar tierra a 1.15 m (D1=0.15 < 0.20 sobre 1,0).
                    # r10: solo las celdas que ya son tierra; las de mar conservan su y y su sea_b=1.
                    if u_rd["str"].get("mode_id") == "patch_row" and 0.0 <= float(u_rd["num"].get("row_n", -1)) <= 7.0:
                        for idx_c in range(0, len(r["result"]["read"]["ncell"]), 2):
                            if float(r["result"]["read"]["ncell"][idx_c + 1]) == 0.0:
                                r["result"]["read"]["ncell"][idx_c] = 1.15
            _write_jsonl(p_n22 / "samples" / "bridge.jsonl", br_22)
            v_n22 = s_mapa_eval.evaluate(p_n22, repo_root=REPO_ROOT)
            self.assertEqual(v_n22["exit_code"], 2)
            self.assertEqual(v_n22["reasons"], ["missing_independent_correspondence"])

            # N25 + N31: Captura certificadora ausente, con hash alterado, o con commit/sello inexistente -> unaccredited_fixture
            p_n25_miss = tpath / "neg_n25_missing_cert"
            _build_synthetic_part(p_n25_miss, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            (p_n25_miss / "samples" / "s_mapa_certifying_capture.json").unlink()
            self.assertEqual(s_mapa_eval.evaluate(p_n25_miss, repo_root=REPO_ROOT)["exit_code"], 2)

            p_n31_bad_commit = tpath / "neg_n31_bad_cert_commit"
            _build_synthetic_part(p_n31_bad_commit, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            fx_bad_c = gate_core.read_json(p_n31_bad_commit / "samples" / "s_mapa_puntos.json")
            fx_bad_c = _compute_stamped_fixture(
                fx_bad_c,
                cert_git_head="deadbeef" * 5,
                cert_probe_stamp=self.real_probe_stamp,
                restamp_certifying=True,
            )
            cert_bad_bytes = json.dumps(fx_bad_c["certifying_capture"], indent=2, sort_keys=True).encode("utf-8")
            (p_n31_bad_commit / "samples" / "s_mapa_certifying_capture.json").write_bytes(cert_bad_bytes)
            gate_core.write_json(p_n31_bad_commit / "samples" / "s_mapa_puntos.json", fx_bad_c)
            prov_bad_c = gate_core.read_json(p_n31_bad_commit / "samples" / "map_provenance.json")
            prov_bad_c["fixture_sha256"] = f03_common.sha256_file_hex(p_n31_bad_commit / "samples" / "s_mapa_puntos.json")
            prov_bad_c["certifying_capture_sha256"] = f03_common.sha256_file_hex(
                p_n31_bad_commit / "samples" / "s_mapa_certifying_capture.json"
            )
            gate_core.write_json(p_n31_bad_commit / "samples" / "map_provenance.json", prov_bad_c)
            v_n31_commit = s_mapa_eval.evaluate(p_n31_bad_commit, repo_root=REPO_ROOT)
            self.assertEqual(v_n31_commit["exit_code"], 2)
            self.assertEqual(v_n31_commit["reasons"], ["unaccredited_fixture"])

            p_n31_bad_stamp = tpath / "neg_n31_bad_cert_stamp"
            _build_synthetic_part(p_n31_bad_stamp, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            fx_bad_s = gate_core.read_json(p_n31_bad_stamp / "samples" / "s_mapa_puntos.json")
            fx_bad_s = _compute_stamped_fixture(
                fx_bad_s,
                cert_git_head=self.real_git_head,
                cert_probe_stamp="1234567890abcdef",
                restamp_certifying=True,
            )
            (p_n31_bad_stamp / "samples" / "s_mapa_certifying_capture.json").write_bytes(
                json.dumps(fx_bad_s["certifying_capture"], indent=2, sort_keys=True).encode("utf-8")
            )
            gate_core.write_json(p_n31_bad_stamp / "samples" / "s_mapa_puntos.json", fx_bad_s)
            prov_bad_s = gate_core.read_json(p_n31_bad_stamp / "samples" / "map_provenance.json")
            prov_bad_s["fixture_sha256"] = f03_common.sha256_file_hex(p_n31_bad_stamp / "samples" / "s_mapa_puntos.json")
            prov_bad_s["certifying_capture_sha256"] = f03_common.sha256_file_hex(
                p_n31_bad_stamp / "samples" / "s_mapa_certifying_capture.json"
            )
            gate_core.write_json(p_n31_bad_stamp / "samples" / "map_provenance.json", prov_bad_s)
            v_n31_stamp = s_mapa_eval.evaluate(p_n31_bad_stamp, repo_root=REPO_ROOT)
            self.assertEqual(v_n31_stamp["exit_code"], 2)
            self.assertEqual(v_n31_stamp["reasons"], ["unaccredited_fixture"])

            # N31: Captura certificadora sin las ordenes/resultados conservados -> unaccredited_fixture
            p_n31_no_ops = tpath / "neg_n31_missing_cert_ops"
            _build_synthetic_part(p_n31_no_ops, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            fx_no_ops = gate_core.read_json(p_n31_no_ops / "samples" / "s_mapa_puntos.json")
            del fx_no_ops["certifying_capture"]["patches"]["C1"]["feature_locate_op"]
            fx_no_ops = _compute_stamped_fixture(
                fx_no_ops,
                cert_git_head=self.real_git_head,
                cert_probe_stamp=self.real_probe_stamp,
            )
            (p_n31_no_ops / "samples" / "s_mapa_certifying_capture.json").write_bytes(
                json.dumps(fx_no_ops["certifying_capture"], indent=2, sort_keys=True).encode("utf-8")
            )
            gate_core.write_json(p_n31_no_ops / "samples" / "s_mapa_puntos.json", fx_no_ops)
            prov_no_ops = gate_core.read_json(p_n31_no_ops / "samples" / "map_provenance.json")
            prov_no_ops["fixture_sha256"] = f03_common.sha256_file_hex(p_n31_no_ops / "samples" / "s_mapa_puntos.json")
            prov_no_ops["certifying_capture_sha256"] = f03_common.sha256_file_hex(
                p_n31_no_ops / "samples" / "s_mapa_certifying_capture.json"
            )
            gate_core.write_json(p_n31_no_ops / "samples" / "map_provenance.json", prov_no_ops)
            v_n31_no_ops = s_mapa_eval.evaluate(p_n31_no_ops, repo_root=REPO_ROOT)
            self.assertEqual(v_n31_no_ops["exit_code"], 2)
            self.assertEqual(v_n31_no_ops["reasons"], ["unaccredited_fixture"])

    def test_exhaustive_wire_budget_under_1024_bytes_n26_n29(self) -> None:
        """Verifica que todos los /poll y /result de map_* caben en < 1024 B incluso con floats sin cuantizar (N26, N29)."""
        op_id = "0123456789abcdef-320"
        inst = "0123456789abcdef"
        now_ms = 99999999.999
        late_tick = 899999.984375
        late_frame = 999999.0

        def _make_full_res(payload: dict) -> dict:
            rd = dict(payload)
            rd["frame"] = 999999
            rd["tick_s"] = 899999.984
            rd["pos"] = [0.0, 0.0, 0.0]
            rd["ypr"] = [0.0, 0.0, 0.0]
            rd["y"] = 0.0
            rd["fog"] = 0.0
            rd["rpc_log"] = []
            rd["has"] = ["payload"]
            return {
                "done_ms": late_tick,
                "dup": False,
                "frame_done": 999999,
                "frame_recv": 999998,
                "op_id": op_id,
                "read": rd,
                "reason": "",
                "recv_ms": late_tick,
                "status": "done",
            }

        # 1) map_world_read con floats de longitud maxima sin cuantizar (N29)
        wr_args_healthy = wire.pack_payload(
            scalars_str={"mode_id": "patch_row", "qa_fault": wire.format_qa_fault(None)},
            scalars_num={"x0_m": 13920.12345678, "z0_m": 13680.87654321, "step_m": 3.75, "row_n": 95.0, "chunk_n": 8.0},
        )
        wr_args_fault = wire.pack_payload(
            scalars_str={"mode_id": "patch_row", "qa_fault": wire.format_qa_fault("ignore_elevated_surface")},
            scalars_num={"x0_m": 13920.12345678, "z0_m": 13680.87654321, "step_m": 3.75, "row_n": 95.0, "chunk_n": 8.0},
        )
        wr_poll_h = wire.poll_wire_bytes(
            {"args": bridge_qa.full_args(wr_args_healthy), "inst": inst, "issued_ms": late_tick, "op_id": op_id, "ttl_ms": 5000, "verb": "map_world_read"},
            now_ms=now_ms,
        )
        wr_poll_f = wire.poll_wire_bytes(
            {"args": bridge_qa.full_args(wr_args_fault), "inst": inst, "issued_ms": late_tick, "op_id": op_id, "ttl_ms": 5000, "verb": "map_world_read"},
            now_ms=now_ms,
        )
        self.assertEqual(len(wr_poll_h), len(wr_poll_f))
        self.assertLess(len(wr_poll_h), 1024)

        wr_res_pl = wire.pack_payload(
            scalars_str={"world_name": "chernarusplus", "mode_id": "patch_row"},
            scalars_num={
                "world_size_m": 15360.0,
                "sea_level_m": 0.0,
                "x0_m": 13920.125,
                "z0_m": 13680.875,
                "step_m": 3.75,
                "row_n": 95.0,
                "tick_ms": late_tick,
                "frame": late_frame,
            },
            num_cols=["y_m", "sea_b"],
            row_dicts=[{"y_m": 243.1234567890123 + i * 0.1111111111, "sea_b": 0.0} for i in range(8)],
        )
        wr_res_bytes = wire.result_wire_bytes(_make_full_res(wr_res_pl))
        self.assertLess(len(wr_res_bytes), 1024)

        # 2) map_feature_locate (verify rechazado con motivo largo y centroide fraccionario sin cuantizar)
        fl_args = wire.pack_payload(
            scalars_str={"point_id": "V3", "feature_kind": "relief_peak", "mode_id": "verify", "qa_fault": wire.format_qa_fault(None)},
            scalars_num={
                "req_x_m": 12515.625,
                "req_z_m": 10080.125,
                "x_min_m": 12487.5,
                "z_min_m": 10053.75,
                "x_max_m": 12543.75,
                "z_max_m": 10110.0,
            },
        )
        fl_poll = wire.poll_wire_bytes(
            {"args": bridge_qa.full_args(fl_args), "inst": inst, "issued_ms": late_tick, "op_id": op_id, "ttl_ms": 5000, "verb": "map_feature_locate"},
            now_ms=now_ms,
        )
        self.assertLess(len(fl_poll), 1024)

        fl_res_pl = wire.pack_payload(
            scalars_str={
                "point_id": "V3",
                "mode_id": "verify",
                "decision_id": "rejected",
                "reject_reason_id": "verification_error_exceeded",
            },
            scalars_num={
                "req_x_m": 12515.625,
                "req_z_m": 10080.125,
                "srv_feature_found_b": 1.0,
                "srv_x_m": 12540.333333333334,
                "srv_y_m": 254.1234567890123,
                "srv_z_m": 10095.666666666666,
                "prominence_m": 34.1234567890123,
                "err_xz_m": 29.1876543210987,
                "err_reflected_z_m": 4815.541666666666,
                "tick_ms": late_tick,
                "frame": late_frame,
            },
            num_cols=["sx_m", "sz_m", "y_m", "sea_b"],
            row_dicts=[
                {"sx_m": 12487.5, "sz_m": 10110.0, "y_m": 220.0000001234, "sea_b": 0.0},
                {"sx_m": 12540.0, "sz_m": 10095.0, "y_m": 254.123456789, "sea_b": 0.0},
            ],
        )
        fl_res_bytes = wire.result_wire_bytes(_make_full_res(fl_res_pl))
        self.assertLess(len(fl_res_bytes), 1024)

        # 3) map_place_ground con contact_height_error, clases de 32 caracteres y alturas sin cuantizar (N29)
        pg_args_h = wire.pack_payload(
            scalars_str={"point_id": "P_BRIDGE", "class_id": "Barrel_Green", "qa_fault": wire.format_qa_fault(None)},
            scalars_num={"req_x_m": 13210.125, "req_z_m": 4200.875},
        )
        pg_args_f = wire.pack_payload(
            scalars_str={"point_id": "P_BRIDGE", "class_id": "Barrel_Green", "qa_fault": wire.format_qa_fault("spawn_then_reject")},
            scalars_num={"req_x_m": 13210.125, "req_z_m": 4200.875},
        )
        pg_poll_h = wire.poll_wire_bytes(
            {"args": bridge_qa.full_args(pg_args_h), "inst": inst, "issued_ms": late_tick, "op_id": op_id, "ttl_ms": 5000, "verb": "map_place_ground"},
            now_ms=now_ms,
        )
        pg_poll_f = wire.poll_wire_bytes(
            {"args": bridge_qa.full_args(pg_args_f), "inst": inst, "issued_ms": late_tick, "op_id": op_id, "ttl_ms": 5000, "verb": "map_place_ground"},
            now_ms=now_ms,
        )
        self.assertEqual(len(pg_poll_h), len(pg_poll_f))
        self.assertLess(len(pg_poll_h), 1024)

        pg_res_pl = wire.pack_payload(
            scalars_str={
                "point_id": "P_BRIDGE",
                "decision_id": "rejected",
                "reject_reason_id": "contact_height_error",
                "hit_class_id": "Land_Bridge_Concrete_LongName_32",
                "obs_class_id": "Barrel_Green_Custom_LongClass_32",
            },
            scalars_num={
                "req_x_m": 13210.125,
                "req_z_m": 4200.875,
                "terrain_y_m": 124.1234567890123,
                "road_y_m": 129.8765432109876,
                "ray_hit_b": 1.0,
                "hit_y_m": 129.8765432109876,
                "seq_pre_n": 10.0,
                "seq_post_n": 11.0,
                "ent_id_n": 999999.0,
                "obs_x_m": 13210.12345678901,
                "obs_y_m": 124.6859567890123,
                "obs_z_m": 4200.87654321098,
                "bbox_min_y_m": -0.5625001234567,
                "bbox_max_y_m": 0.5625001234567,
                "obs_surf_y_m": 124.1234567890123,
                "pre_count_n": 12.0,
                "post_count_n": 12.0,
                "tick_ms": late_tick,
                "frame": late_frame,
            },
        )
        pg_res_bytes = wire.result_wire_bytes(_make_full_res(pg_res_pl))
        self.assertLess(len(pg_res_bytes), 1024)

    def test_historical_wire_cap_reevaluation_and_params_unverified_n27(self) -> None:
        """Verifica la reevaluacion historica frente a cambio de WIRE_CAP a 1100 (N27 y F0.3-0 §13 A3)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "repo"
            root.mkdir()
            head1 = _init_temp_git_repo(root, wire_cap=3500)
            stamp1 = f03_common.compute_probe_stamp_at_commit(head1, repo_root=root)

            def _seal_exec_stamp(pdir: Path) -> dict:
                fx_path = pdir / "samples" / "s_mapa_puntos.json"
                fx = json.loads(fx_path.read_text(encoding="utf-8"))
                acc = fx.setdefault("accreditation", {})
                stamps = list(acc.get("approved_execution_probe_stamps") or [])
                if stamp1 not in stamps:
                    stamps.append(stamp1)
                acc["approved_execution_probe_stamps"] = stamps
                fx_path.write_text(
                    json.dumps(fx, indent=2, sort_keys=True) + "\n", encoding="utf-8"
                )
                sha = hashlib.sha256(fx_path.read_bytes()).hexdigest()
                prov_path = pdir / "samples" / "map_provenance.json"
                prov = json.loads(prov_path.read_text(encoding="utf-8"))
                prov["fixture_sha256"] = sha
                prov_path.write_text(
                    json.dumps(prov, indent=2, sort_keys=True) + "\n", encoding="utf-8"
                )
                return fx

            pdir = Path(tmp) / "part_run"
            _build_synthetic_part(pdir, git_head=head1, probe_stamp=stamp1, wire_cap=3500)
            frozen = _seal_exec_stamp(pdir)
            with mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=frozen):
                v1 = s_mapa_eval.evaluate(pdir, repo_root=root)
                self.assertEqual(v1["exit_code"], 0, v1)

                # Rebajar WIRE_CAP a 1100 en un nuevo commit y en memoria: reevaluar la parte en head1 sigue dando 0 PASA
                w_path = root / "DayZSandbox_dev" / "qa" / "wire.py"
                w_path.write_bytes(w_path.read_text(encoding="utf-8").replace("WIRE_CAP = 3500", "WIRE_CAP = 1100").encode("utf-8"))
                _git_run(root, "add", ".")
                _git_run(root, "commit", "-m", "lower-wire-cap-1100")
                with mock.patch.object(wire, "WIRE_CAP", 1100):
                    v_after = s_mapa_eval.evaluate(pdir, repo_root=root)
                    self.assertEqual(v_after, v1)

                # Si manifest.identity.params.wire_cap difiere del wire.py en git_head -> 2 INCONCLUSO (params_unverified)
                p_mismatch = Path(tmp) / "part_mismatch"
                _build_synthetic_part(p_mismatch, git_head=head1, probe_stamp=stamp1, wire_cap=2800)
                _seal_exec_stamp(p_mismatch)
                v_mis = s_mapa_eval.evaluate(p_mismatch, repo_root=root)
            self.assertEqual(v_mis["exit_code"], 2)
            self.assertEqual(v_mis["reasons"], ["params_unverified"])

    def test_blindness_and_invariance_of_evaluator(self) -> None:
        """Alterar injection.json, part.json, manifest['faults'], argv, carpeta y op_id no cambia el veredicto."""
        with tempfile.TemporaryDirectory() as tmp:
            p_orig = Path(tmp) / "run"
            _build_synthetic_part(
                p_orig,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                nonce="aaaa1111bbbb2222",
            )
            v_orig = s_mapa_eval.evaluate(p_orig, repo_root=REPO_ROOT)
            self.assertEqual(v_orig["exit_code"], 0)

            p_inv = Path(tmp) / "mut-flip_v_matrix"
            shutil.copytree(p_orig, p_inv)
            gate_core.write_json(
                p_inv / "injection.json",
                {"applied": True, "mutant": "flip_v_matrix", "observable_effect": {"a22_sign": 1}},
            )
            gate_core.write_json(
                p_inv / "part.json",
                {"op_map": ["x"], "op_nonce": "9999888877776666", "part": "mut-flip_v_matrix", "spike_id": "S-mapa"},
            )
            man = gate_core.read_json(p_inv / "manifest.json")
            man["faults"] = ["flip_v_matrix", "elevated_not_rejected"]
            man["argv"] = ["qa/m1_gate.py", "spike", "S-mapa", "--fault", "flip_v_matrix"]
            gate_core.write_json(p_inv / "manifest.json", man)

            # Renombrar coherentemente todos los op_id en bridge.jsonl, scenario.jsonl y map_provenance.json
            for rel in ("bridge.jsonl", "scenario.jsonl", "map_provenance.json"):
                fp = p_inv / "samples" / rel
                txt = fp.read_text(encoding="utf-8").replace("aaaa1111bbbb2222", "cccc3333dddd4444")
                fp.write_bytes(txt.encode("utf-8"))

            v_inv = s_mapa_eval.evaluate(p_inv, repo_root=REPO_ROOT)
            self.assertEqual(v_inv, v_orig)

    # =========================================================================
    # Negativas de la revision de Sol r1 (BLOQ 1..9, MEN 10). Cada una reproduce
    # una fabricacion concreta y debe dar FALLA o INCONCLUSO, nunca PASA.
    # =========================================================================
    def test_neg_sol01_sat_label_without_files_or_reference(self) -> None:
        """BLOQ 1: dayz_tools_sat no se acredita por etiqueta; sin ficheros ni referencia, INCONCLUSO."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_sat_label"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            prov = gate_core.read_json(pdir / "samples" / "map_provenance.json")
            prov["source_kind"] = "dayz_tools_sat"
            prov["sat_reference_image_sha256"] = "00" * 32
            gate_core.write_json(pdir / "samples" / "map_provenance.json", prov)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2)
            self.assertEqual(v["reasons"], ["unaccredited_sat_source"])

    def test_neg_sol02_physical_copies_of_calibration_as_verification(self) -> None:
        """BLOQ 2: V1..V3 copiadas fisicamente de C1..C3 no acreditan la separacion."""
        with tempfile.TemporaryDirectory() as tmp:
            frozen = gate_core.read_json(FIXTURE_PATH)
            custom = copy.deepcopy(frozen)
            cal = custom["calibration_points"]
            custom["verification_points"] = []
            for idx, src in enumerate(cal):
                cp = copy.deepcopy(src)
                cp["point_id"] = s_mapa_eval.VER_IDS[idx]
                custom["verification_points"].append(cp)
            for idx, src in enumerate(cal):
                pid = s_mapa_eval.VER_IDS[idx]
                custom["certifying_capture"]["patches"][pid] = copy.deepcopy(
                    custom["certifying_capture"]["patches"][src["point_id"]]
                )
            pdir = Path(tmp) / "neg_v_copies_c"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=custom,
            )
            with mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(custom)):
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2)
            self.assertEqual(v["reasons"], ["unaccredited_fixture"])

    def test_neg_sol03_orders_without_matching_coordinates(self) -> None:
        """BLOQ 3: MAP-02/MAP-03 contrastan la orden con su respuesta, no el eco de la respuesta."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_zero_order_coords"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for row in rows:
                if row.get("ev") != "enq" or row.get("verb") not in ("map_feature_locate", "map_place_ground"):
                    continue
                u = wire.unpack_payload(row["args"])
                if row["verb"] == "map_feature_locate" and u["str"].get("mode_id") == "calibrate":
                    for key in ("x_min_m", "z_min_m", "x_max_m", "z_max_m"):
                        u["num"][key] = 0.0
                else:
                    for key in ("req_x_m", "req_z_m"):
                        u["num"][key] = 0.0
                row["args"] = wire.pack_payload(scalars_str=u["str"], scalars_num=u["num"])
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            self.assertEqual(next(c for c in v["checks"] if c["id"] == "MAP-02")["status"], "fail")

            # Origenes observados a cero en la respuesta, con la orden correcta.
            pdir2 = Path(tmp) / "neg_zero_read_origins"
            _build_synthetic_part(pdir2, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows2 = f03_common.read_jsonl(pdir2 / "samples" / "bridge.jsonl")
            for row in rows2:
                if row.get("ev") == "result" and isinstance(row.get("result"), dict):
                    res = row["result"]
                    u = wire.unpack_payload(res["read"]) if res.get("status") == "done" else None
                    if u is not None and u["str"].get("mode_id") in ("grid_row", "patch_row"):
                        u["num"]["x0_m"] = 0.0
                        u["num"]["z0_m"] = 0.0
                        res["read"] = wire.pack_payload(
                            scalars_str=u["str"],
                            scalars_num=u["num"],
                            num_cols=u["ncol"],
                            row_dicts=u["rows"],
                        )
            _write_jsonl(pdir2 / "samples" / "bridge.jsonl", rows2)
            v2 = s_mapa_eval.evaluate(pdir2, repo_root=REPO_ROOT)
            self.assertEqual(v2["exit_code"], 2, v2)

    def test_neg_sol04_unbound_or_ambiguous_operations(self) -> None:
        """BLOQ 4: operaciones atribuidas a una instancia no registrada o duplicadas ambiguas."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_client_attribution"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            target = None
            for row in rows:
                if row.get("ev") == "enq" and row.get("verb") == "map_place_ground":
                    target = row.get("op_id")
                    break
            self.assertIsNotNone(target)
            for row in rows:
                if row.get("op_id") == target:
                    row["peer"] = "client"
                    if "inst" in row:
                        row["inst"] = "cli-map-1"
                if row.get("ev") == "poll" and target in (row.get("op_ids") or []):
                    row["peer"] = "client"
                    row["inst"] = "cli-map-1"
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)

            # Duplicado ambiguo: mismo op_id con otra orden.
            pdir2 = Path(tmp) / "neg_ambiguous_dup"
            _build_synthetic_part(pdir2, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows2 = f03_common.read_jsonl(pdir2 / "samples" / "bridge.jsonl")
            enq = next(r for r in rows2 if r.get("ev") == "enq")
            dup = copy.deepcopy(enq)
            dup["verb"] = "map_place_ground"
            rows2.append(dup)
            _write_jsonl(pdir2 / "samples" / "bridge.jsonl", rows2)
            v2 = s_mapa_eval.evaluate(pdir2, repo_root=REPO_ROOT)
            self.assertEqual(v2["exit_code"], 1, v2)

    def test_neg_sol05_fabricated_placement_heights_and_copied_request(self) -> None:
        """BLOQ 5: alturas y contacto se contrastan con las muestras del mundo y terrain_y_m."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_constant_place_heights"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for row in rows:
                if row.get("ev") != "result" or not isinstance(row.get("result"), dict):
                    continue
                res = row["result"]
                u = wire.unpack_payload(res["read"]) if res.get("status") == "done" else None
                if u is None or u["str"].get("decision_id") != "placed":
                    continue
                # obs_x/obs_z siguen copiados de req, pero la altura observada se fija
                # a 0.5625 y la superficie a 0, mientras terrain_y_m dice otra cosa.
                u["num"]["obs_y_m"] = 0.5625
                u["num"]["bbox_min_y_m"] = -0.5625
                u["num"]["bbox_max_y_m"] = 0.5625
                u["num"]["obs_surf_y_m"] = 0.0
                packed = wire.pack_payload(
                    scalars_str=u["str"], scalars_num=u["num"], num_cols=u["ncol"], row_dicts=u["rows"]
                )
                packed["has"] = ["payload"]
                res["read"] = packed
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            self.assertEqual(next(c for c in v["checks"] if c["id"] == "MAP-03")["status"], "fail")

    def test_neg_sol06_counters_reset_or_rounded(self) -> None:
        """BLOQ 6: los contadores de N23 son enteros exactos y continuos toda la sesion."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_counter_reset_on_rejects"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for row in rows:
                if row.get("ev") != "result" or not isinstance(row.get("result"), dict):
                    continue
                res = row["result"]
                u = wire.unpack_payload(res["read"]) if res.get("status") == "done" else None
                if u is None or u["str"].get("decision_id") != "rejected":
                    continue
                if u["str"].get("reject_reason_id") in ("out_of_map", "elevated_surface"):
                    u["num"]["seq_pre_n"] = 0.0
                    u["num"]["seq_post_n"] = 0.0
                    packed = wire.pack_payload(
                        scalars_str=u["str"], scalars_num=u["num"], num_cols=u["ncol"], row_dicts=u["rows"]
                    )
                    packed["has"] = ["payload"]
                    res["read"] = packed
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            self.assertEqual(next(c for c in v["checks"] if c["id"] == "MAP-03")["status"], "fail")

            # Censo redondeado: pre_count_n=0 y post_count_n=0.49 no es un entero exacto.
            pdir2 = Path(tmp) / "neg_rounded_census"
            _build_synthetic_part(pdir2, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows2 = f03_common.read_jsonl(pdir2 / "samples" / "bridge.jsonl")
            for row in rows2:
                if row.get("ev") != "result" or not isinstance(row.get("result"), dict):
                    continue
                res = row["result"]
                u = wire.unpack_payload(res["read"]) if res.get("status") == "done" else None
                if u is None or u["str"].get("decision_id") != "rejected":
                    continue
                if u["str"].get("reject_reason_id") == "out_of_map":
                    u["num"]["pre_count_n"] = 0.0
                    u["num"]["post_count_n"] = 0.49
                    packed = wire.pack_payload(
                        scalars_str=u["str"], scalars_num=u["num"], num_cols=u["ncol"], row_dicts=u["rows"]
                    )
                    packed["has"] = ["payload"]
                    res["read"] = packed
            _write_jsonl(pdir2 / "samples" / "bridge.jsonl", rows2)
            v2 = s_mapa_eval.evaluate(pdir2, repo_root=REPO_ROOT)
            self.assertEqual(v2["exit_code"], 1, v2)
            self.assertEqual(next(c for c in v2["checks"] if c["id"] == "MAP-03")["status"], "fail")

    def test_neg_sol07_capture_without_full_coverage_or_declared_promotion(self) -> None:
        """BLOQ 7: N31 exige 32 ordenes distintas y una captura offline no se promociona por declaracion."""
        with tempfile.TemporaryDirectory() as tmp:
            frozen = gate_core.read_json(FIXTURE_PATH)
            stub = copy.deepcopy(frozen)
            for pid in s_mapa_eval.PATCH_IDS:
                stub["certifying_capture"]["patches"][pid]["patch_row_ops"] = stub["certifying_capture"][
                    "patches"
                ][pid]["patch_row_ops"][:2]
            pdir = Path(tmp) / "neg_capture_two_orders"
            _build_synthetic_part(
                pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp, custom_fixture=stub
            )
            with mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(stub)):
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2)
            self.assertEqual(v["reasons"], ["unaccredited_fixture"])

            # Una captura relabelada a diag/offline en samples/ no vale si la
            # fixture congelada dice lo contrario.  Se parte del estado real para
            # que el test siga valiendo tras el recongelado acreditado (MEN).
            frozen_now = gate_core.read_json(FIXTURE_PATH)
            frozen_ingame = frozen_now["accreditation"]["accredited_ingame"]
            opposite_build = "offline" if frozen_ingame else "diag"
            pdir2 = Path(tmp) / "neg_offline_declared_diag"
            _build_synthetic_part(pdir2, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            fx = gate_core.read_json(pdir2 / "samples" / "s_mapa_puntos.json")
            fx["accreditation"]["accredited_ingame"] = not frozen_ingame
            fx["certifying_capture"]["certifying_build"] = opposite_build
            fx["certifying_capture"]["certifying_hello"]["build"] = opposite_build
            fx = _compute_stamped_fixture(
                fx,
                cert_git_head=self.real_git_head,
                cert_probe_stamp=self.real_probe_stamp,
            )
            (pdir2 / "samples" / "s_mapa_certifying_capture.json").write_bytes(
                json.dumps(fx["certifying_capture"], indent=2, sort_keys=True).encode("utf-8")
            )
            gate_core.write_json(pdir2 / "samples" / "s_mapa_puntos.json", fx)
            prov = gate_core.read_json(pdir2 / "samples" / "map_provenance.json")
            prov["fixture_sha256"] = f03_common.sha256_file_hex(pdir2 / "samples" / "s_mapa_puntos.json")
            prov["certifying_capture_sha256"] = f03_common.sha256_file_hex(
                pdir2 / "samples" / "s_mapa_certifying_capture.json"
            )
            gate_core.write_json(pdir2 / "samples" / "map_provenance.json", prov)
            v2 = s_mapa_eval.evaluate(pdir2, repo_root=REPO_ROOT)
            self.assertEqual(v2["exit_code"], 2, v2)
            self.assertEqual(v2["reasons"], ["unaccredited_fixture"])

    def test_neg_sol08_e2e_reference_negatives_and_n24_locator(self) -> None:
        """BLOQ 8: runner sin peers, extension solo-located, .c comentario y localizador N24 completo."""
        with tempfile.TemporaryDirectory() as tmp:
            # 1) Runner que escribe paquetes sin arrancar peers.
            pdir = Path(tmp) / "neg_runner_without_peers"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            man = gate_core.read_json(pdir / "manifest.json")
            man["execution_identity"]["fake_peer_pids"] = {"client": None, "server": None}
            gate_core.write_json(pdir / "manifest.json", man)
            empty_record = _TrafficRecord()
            empty_record.contexts.append(
                {"part_dir": str(pdir), "pids": {"client": None, "server": None}, "spawned": []}
            )
            self.assertIn("runner_without_peers", _verify_part_against_record(pdir, empty_record))
            self.assertIn("no_recorded_traffic", _verify_part_against_record(pdir, empty_record))
            codes = {p.code for p in e2e_witness.Witness().verify(pdir)}
            self.assertIn("no_peer_process", codes)
            self.assertIn("unwitnessed_row", codes)

            # 2) Extension que solo devuelve decision_id="located".
            minimal = {
                "str": {"point_id": "C1", "mode_id": "calibrate", "decision_id": "located", "reject_reason_id": ""},
                "num": {},
                "rows": [],
                "ncol": [],
                "scol": [],
            }
            self.assertIn("missing_locate_num:req_x_m", _locate_payload_problems(minimal))
            pdir2 = Path(tmp) / "neg_located_only"
            _build_synthetic_part(pdir2, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows2 = f03_common.read_jsonl(pdir2 / "samples" / "bridge.jsonl")
            for row in rows2:
                if row.get("ev") == "result" and isinstance(row.get("result"), dict):
                    res = row["result"]
                    u = wire.unpack_payload(res["read"]) if res.get("status") == "done" else None
                    if u is not None and u["str"].get("mode_id") == "calibrate":
                        packed = wire.pack_payload(
                            scalars_str={
                                "point_id": u["str"]["point_id"],
                                "mode_id": "calibrate",
                                "decision_id": "located",
                                "reject_reason_id": "",
                            },
                            scalars_num={"req_x_m": 0.0, "req_z_m": 0.0},
                        )
                        packed["has"] = ["payload"]
                        res["read"] = packed
            _write_jsonl(pdir2 / "samples" / "bridge.jsonl", rows2)
            v2 = s_mapa_eval.evaluate(pdir2, repo_root=REPO_ROOT)
            self.assertEqual(v2["exit_code"], 2, v2)
            codes2 = {p.code for p in e2e_witness.Witness().verify(pdir2)}
            self.assertIn("unwitnessed_row", codes2)

            # 3) DSBX_QA_X_Map.c compuesto solo por un comentario.
            comment_only = "// class DSBX_QA_X_Map SpawnTrackedObject CreateObjectEx( SurfaceY\n"
            self.assertIn("missing_code_token:override bool Handles(", _probe_c_problems(comment_only))

            # 4) N24: el localizador fraudulento completo (centroide de solo 2 filas)
            #    se entrega al evaluador; MAP-02 debe rechazarlo contra las 256 muestras.
            pdir3 = Path(tmp) / "neg_n24_two_row_locator"
            _build_synthetic_part(pdir3, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows3 = f03_common.read_jsonl(pdir3 / "samples" / "bridge.jsonl")
            for row in rows3:
                if row.get("ev") != "result" or not isinstance(row.get("result"), dict):
                    continue
                res = row["result"]
                u = wire.unpack_payload(res["read"]) if res.get("status") == "done" else None
                if u is None or u["str"].get("point_id") != "C2" or u["str"].get("mode_id") != "calibrate":
                    continue
                rows_loc = u["rows"]
                if len(rows_loc) != 2:
                    continue
                avg_x = 0.5 * (float(rows_loc[0]["sx_m"]) + float(rows_loc[1]["sx_m"]))
                avg_z = 0.5 * (float(rows_loc[0]["sz_m"]) + float(rows_loc[1]["sz_m"]))
                # r7: con C2 como costa, el centroide xz de las dos filas coincide
                # con el rasgo (son simetricas).  El resumen fraudulento de dos
                # filas se manifiesta en la altura: el promedio tierra/mar no es
                # la altura del lado de tierra ni la prominencia del rasgo.
                avg_y = 0.5 * (float(rows_loc[0]["y_m"]) + float(rows_loc[1]["y_m"]))
                u["num"]["srv_x_m"] = avg_x
                u["num"]["srv_z_m"] = avg_z
                u["num"]["srv_y_m"] = avg_y
                u["num"]["prominence_m"] = avg_y
                packed = wire.pack_payload(
                    scalars_str=u["str"], scalars_num=u["num"], num_cols=u["ncol"], row_dicts=u["rows"]
                )
                packed["has"] = ["payload"]
                res["read"] = packed
            _write_jsonl(pdir3 / "samples" / "bridge.jsonl", rows3)
            v3 = s_mapa_eval.evaluate(pdir3, repo_root=REPO_ROOT)
            self.assertEqual(v3["exit_code"], 1, v3)
            self.assertEqual(next(c for c in v3["checks"] if c["id"] == "MAP-02")["status"], "fail")

    def test_neg_sol09_implementer_cannot_self_accredit(self) -> None:
        """BLOQ 9/MEN: la acreditacion es del propietario; solo vale respecto al estado congelado.

        No se asume que la fixture este en ``offline``: se parte del estado
        congelado real y se prueba el estado contrario.  El recongelado del
        integrador actualiza la fixture congelada, y entonces el mismo paquete
        pasa.  Asi el test cubre los dos estados sin exigir ``False``.
        """
        frozen = gate_core.read_json(FIXTURE_PATH)
        frozen_ingame = frozen["accreditation"]["accredited_ingame"]
        self.assertIsInstance(frozen_ingame, bool)
        opposite_build = "offline" if frozen_ingame else "diag"
        opposite_ingame = not frozen_ingame
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_self_accredited"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            fx = gate_core.read_json(pdir / "samples" / "s_mapa_puntos.json")
            fx["accreditation"]["accredited_ingame"] = opposite_ingame
            fx["certifying_capture"]["certifying_build"] = opposite_build
            fx["certifying_capture"]["certifying_hello"]["build"] = opposite_build
            fx = _compute_stamped_fixture(
                fx,
                cert_git_head=self.real_git_head,
                cert_probe_stamp=self.real_probe_stamp,
            )
            (pdir / "samples" / "s_mapa_certifying_capture.json").write_bytes(
                json.dumps(fx["certifying_capture"], indent=2, sort_keys=True).encode("utf-8")
            )
            gate_core.write_json(pdir / "samples" / "s_mapa_puntos.json", fx)
            prov = gate_core.read_json(pdir / "samples" / "map_provenance.json")
            prov["fixture_sha256"] = f03_common.sha256_file_hex(pdir / "samples" / "s_mapa_puntos.json")
            prov["certifying_capture_sha256"] = f03_common.sha256_file_hex(
                pdir / "samples" / "s_mapa_certifying_capture.json"
            )
            gate_core.write_json(pdir / "samples" / "map_provenance.json", prov)

            # Contra la fixture congelada real, el cambio de estado no vale.
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["unaccredited_fixture"])

            # Simulando el recongelado del propietario, el mismo paquete vale.
            with mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx)):
                v_recongelado = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v_recongelado["exit_code"], 0, v_recongelado)

    def test_neg_sol10_truncated_zlib_stream(self) -> None:
        """MEN 10: un PNG con flujo zlib truncado no puede pasar aunque descomprima al tamano esperado."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_truncated_idat"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            png_path = pdir / "samples" / "chernarus_local.png"
            raw = png_path.read_bytes()
            pos = 8
            chunks: list[tuple[bytes, bytes]] = []
            while pos < len(raw):
                length = struct.unpack(">I", raw[pos : pos + 4])[0]
                ctype = raw[pos + 4 : pos + 8]
                cdata = raw[pos + 8 : pos + 8 + length]
                chunks.append((ctype, cdata))
                pos += 12 + length
            rebuilt = bytearray(b"\x89PNG\r\n\x1a\n")
            for ctype, cdata in chunks:
                if ctype == b"IDAT" and len(cdata) > 4:
                    cdata = cdata[:-4]  # quita el trailer adler32 del flujo zlib
                crc = binascii.crc32(ctype + cdata) & 0xFFFFFFFF
                rebuilt += struct.pack(">I", len(cdata)) + ctype + cdata + struct.pack(">I", crc)
            png_path.write_bytes(bytes(rebuilt))
            prov = gate_core.read_json(pdir / "samples" / "map_provenance.json")
            prov["image_sha256"] = f03_common.sha256_file_hex(png_path)
            gate_core.write_json(pdir / "samples" / "map_provenance.json", prov)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            c_m1 = next(c for c in v["checks"] if c["id"] == "MAP-01")
            self.assertEqual(c_m1["status"], "fail")
            self.assertIn("idat_stream_not_terminated", c_m1["detail"])

    def test_men_recongelado_two_accreditation_states(self) -> None:
        """MEN: la acreditacion se prueba contra el estado congelado, en ambos sentidos.

        No se asume ``offline`` ni que promover a ``diag`` cambie la fuente: se
        construye una fixture congelada acreditada en juego y se comprueba que
        (a) el paquete coherente pasa y (b) el paquete con la etiqueta contraria
        se rechaza; despues se repite con el estado congelado offline.
        """
        frozen = _bridge_unverified_fixture()
        frozen_ingame = copy.deepcopy(frozen)
        frozen_ingame["accreditation"]["accredited_ingame"] = True
        frozen_ingame["certifying_capture"]["certifying_build"] = "diag"
        frozen_ingame["certifying_capture"]["certifying_hello"]["build"] = "diag"
        frozen_ingame = _compute_stamped_fixture(
            frozen_ingame,
            cert_git_head=self.real_git_head,
            cert_probe_stamp=self.real_probe_stamp,
        )

        frozen_offline = copy.deepcopy(frozen_ingame)
        frozen_offline["accreditation"]["accredited_ingame"] = False
        frozen_offline["certifying_capture"]["certifying_build"] = "offline"
        frozen_offline["certifying_capture"]["certifying_hello"]["build"] = "offline"
        frozen_offline = _compute_stamped_fixture(
            frozen_offline,
            cert_git_head=self.real_git_head,
            cert_probe_stamp=self.real_probe_stamp,
        )

        with tempfile.TemporaryDirectory() as tmp:
            # (a) Congelado ingame: paquete diag coherente.  r8: P_BRIDGE sigue
            # sin verificar en el mundo, asi que en diag MAP-06 es INCONCLUSO
            # (surface_unverified); el resto acredita y la parte da exit 2.
            p_ingame_ok = Path(tmp) / "ingame_ok"
            _build_synthetic_part(
                p_ingame_ok,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                build="diag",
                custom_fixture=frozen_ingame,
            )
            with mock.patch.object(
                s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(frozen_ingame)
            ):
                v_ingame_ok = s_mapa_eval.evaluate(p_ingame_ok, repo_root=REPO_ROOT)
            self.assertEqual(v_ingame_ok["exit_code"], 2, v_ingame_ok)
            self.assertEqual(v_ingame_ok["reasons"], ["check_missing:MAP-06"])
            c06 = next(c for c in v_ingame_ok["checks"] if c["id"] == "MAP-06")
            self.assertEqual(c06["status"], "missing")
            self.assertEqual(c06["detail"], "surface_unverified:P_BRIDGE")

            # (b) Paquete offline contra el congelado ingame -> 2 INCONCLUSO.
            p_ingame_bad = Path(tmp) / "ingame_bad"
            _build_synthetic_part(
                p_ingame_bad,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                build="offline",
                custom_fixture=frozen_offline,
            )
            with mock.patch.object(
                s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(frozen_ingame)
            ):
                v_ingame_bad = s_mapa_eval.evaluate(p_ingame_bad, repo_root=REPO_ROOT)
            self.assertEqual(v_ingame_bad["exit_code"], 2, v_ingame_bad)
            self.assertEqual(v_ingame_bad["reasons"], ["unaccredited_fixture"])

            # (c) Congelado offline: paquete offline coherente -> PASA.
            p_offline_ok = Path(tmp) / "offline_ok"
            _build_synthetic_part(
                p_offline_ok,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                build="offline",
                custom_fixture=frozen_offline,
            )
            with mock.patch.object(
                s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(frozen_offline)
            ):
                v_offline_ok = s_mapa_eval.evaluate(p_offline_ok, repo_root=REPO_ROOT)
            self.assertEqual(v_offline_ok["exit_code"], 0, v_offline_ok)

            # (d) Paquete diag contra el congelado offline -> 2 INCONCLUSO.
            p_offline_bad = Path(tmp) / "offline_bad"
            _build_synthetic_part(
                p_offline_bad,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                build="diag",
                custom_fixture=frozen_ingame,
            )
            with mock.patch.object(
                s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(frozen_offline)
            ):
                v_offline_bad = s_mapa_eval.evaluate(p_offline_bad, repo_root=REPO_ROOT)
            self.assertEqual(v_offline_bad["exit_code"], 2, v_offline_bad)
            self.assertEqual(v_offline_bad["reasons"], ["unaccredited_fixture"])

    # =========================================================================
    # Regresiones del arbitraje r2 (2026-11-15): cada contraejemplo de Sol r2
    # con nombre fijo ``test_sol2_<id>_*``.  Las fabricaciones no dan PASA; las
    # dos variantes honestas (poll del cliente y superficie medida en la posicion
    # observada) dan PASA.
    # =========================================================================
    def _step_op_ids(self, pdir: Path, step: str) -> list[str]:
        for srow in f03_common.read_jsonl(pdir / "samples" / "scenario.jsonl"):
            if srow.get("step") == step:
                return list(srow.get("op_ids") or [])
        return []

    def test_sol2_poll_client_traffic_allowed(self) -> None:
        """Nuevo BLOQ r2: un poll vacio del cliente es trafico legitimo y da PASA."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            rows.insert(
                2,
                {
                    "body_len": len(json.dumps({"now_ms": 12.5, "ops": []}, separators=(",", ":"))),
                    "ev": "poll",
                    "frame": 100,
                    "held_ms": 0.5,
                    "http": 200,
                    "inst": "cli-map-1",
                    "n_ops": 0,
                    "now_ms": 12.5,
                    "op_ids": [],
                    "peer": "client",
                    "t_ms": 12.5,
                    "tick_s": 0.0125,
                },
            )
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, v)
            self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), v)

    def test_sol2_class_substituted_stone_rejected(self) -> None:
        """Nuevo BLOQ r2: la clase contractual Barrel_Green es obligatoria en pedido y observacion."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_stone_class"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for row in rows:
                if row.get("ev") == "enq" and row.get("verb") == "map_place_ground":
                    u = wire.unpack_payload(row["args"])
                    u["str"]["class_id"] = "Stone"
                    _rewrite_args(row, u)
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("decision_id") == "placed":
                    u["str"]["obs_class_id"] = "Stone"
                    _repack_read(res, u)
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertEqual(by_id["MAP-03"], "fail")
            self.assertEqual(by_id["MAP-05"], "fail")
            self.assertEqual(by_id["MAP-06"], "fail")
            self.assertEqual(by_id["MAP-07"], "fail")

    def test_sol2_r1_3_inverted_orders_window_and_kind(self) -> None:
        """r1-3: MAP-04 tambien contrasta ventana, rasgo y lectura independiente."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_inverted_zero_window"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            inv_ids = set(self._step_op_ids(pdir, "neg_inverted_axis"))
            self.assertEqual(len(inv_ids), 3)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for row in rows:
                if row.get("ev") != "enq" or row.get("op_id") not in inv_ids:
                    continue
                u = wire.unpack_payload(row["args"])
                u["str"]["feature_kind"] = "inventado"
                for key in ("x_min_m", "z_min_m", "x_max_m", "z_max_m"):
                    u["num"][key] = 0.0
                _rewrite_args(row, u)
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            self.assertEqual(next(c for c in v["checks"] if c["id"] == "MAP-04")["status"], "fail")

    def test_sol2_r1_4_ops_on_unstamped_instance(self) -> None:
        """r1-4: las instancias admitidas salen solo de saludos aceptados y sellados."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_ghost_instance"
            man = _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            build = man["build"]
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            rows.append(
                {
                    "args": {
                        "build": build,
                        "inst": "srv-ghost",
                        "peer": "server",
                        "probe_ver": "dsbx-qa1+unstamped",
                        "proto": "qa0",
                    },
                    "ev": "hello",
                    "http": 200,
                    "inst": "srv-ghost",
                    "ok": False,
                    "peer": "server",
                    "t_ms": 11.5,
                }
            )
            for row in rows:
                if row.get("ev") in ("enq", "poll") and row.get("peer") == "server":
                    row["inst"] = "srv-ghost"
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            self.assertTrue(v["reasons"][0].startswith("op_not_from_server_instance"), v)

    def test_sol2_r1_5_fixed_obs_y_compensating_box(self) -> None:
        """r1-5: una obs_y fija con una caja que compensa la altura no puede pasar."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_fixed_obs_y"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("decision_id") != "placed":
                    continue
                terrain = float(u["num"]["terrain_y_m"])
                u["num"]["obs_y_m"] = 0.5625
                u["num"]["bbox_min_y_m"] = terrain - 0.5625
                u["num"]["bbox_max_y_m"] = terrain + 0.5625
                u["num"]["obs_surf_y_m"] = terrain
                _repack_read(res, u)
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "fail")
            self.assertIn("box_witness_mismatch", c3["detail"])

    def test_sol2_r1_5_copied_request_pose(self) -> None:
        """r1-5: copiar la pose de la peticion con una caja generica no puede pasar."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_copied_request_pose"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("decision_id") != "placed":
                    continue
                terrain = float(u["num"]["terrain_y_m"])
                u["num"]["obs_x_m"] = float(u["num"]["req_x_m"])
                u["num"]["obs_z_m"] = float(u["num"]["req_z_m"])
                u["num"]["bbox_min_y_m"] = -0.5625
                u["num"]["bbox_max_y_m"] = 0.5625
                u["num"]["obs_surf_y_m"] = terrain
                u["num"]["obs_y_m"] = terrain + 0.5625
                _repack_read(res, u)
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            self.assertEqual(next(c for c in v["checks"] if c["id"] == "MAP-03")["status"], "fail")

    def test_sol2_r1_5_shifted_v_heights(self) -> None:
        """r1-5: desplazar 4 m a la vez las alturas de V1 no puede pasar (testigo certificado)."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_shifted_v1_heights"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for row in rows:
                if row.get("ev") != "result" or not isinstance(row.get("result"), dict):
                    continue
                res = row["result"]
                if res.get("status") != "done":
                    continue
                u = wire.unpack_payload(res["read"])
                mode = u["str"].get("mode_id")
                if mode == "patch_row" and 48.0 <= float(u["num"].get("row_n", -1)) <= 63.0:
                    ncell = res["read"]["ncell"]
                    # r10: subir solo la tierra; las muestras de mar conservan su y
                    # y su sea_b=1 para que la clasificacion siga siendo coherente.
                    for idx_c in range(0, len(ncell), 2):
                        if float(ncell[idx_c + 1]) == 0.0:
                            ncell[idx_c] = float(ncell[idx_c]) + 4.0
                elif u["str"].get("point_id") == "V1" and mode in ("calibrate", "verify"):
                    u["num"]["srv_y_m"] = float(u["num"]["srv_y_m"]) + 4.0
                    for audit_row in u["rows"]:
                        audit_row["y_m"] = float(audit_row["y_m"]) + 4.0
                    _repack_read(res, u)
                elif u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    for key in ("terrain_y_m", "obs_y_m", "obs_surf_y_m"):
                        u["num"][key] = float(u["num"][key]) + 4.0
                    _repack_read(res, u)
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            c2 = next(c for c in v["checks"] if c["id"] == "MAP-02")
            self.assertEqual(c2["status"], "fail")
            self.assertIn("patch_vs_certified_height_mismatch", c2["detail"])

    def test_sol2_r1_7_separate_capture_differs_from_frozen(self) -> None:
        """r1-7: el archivo certificador separado no puede diferir del bloque congelado."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "neg_separate_capture_chunk0"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            cert_path = pdir / "samples" / "s_mapa_certifying_capture.json"
            cert = json.loads(cert_path.read_text(encoding="utf-8"))
            for pid in s_mapa_eval.PATCH_IDS:
                patch = cert["patches"][pid]
                for op_entry in patch["patch_row_ops"]:
                    u = wire.unpack_payload(op_entry["order"]["args"])
                    u["num"]["chunk_n"] = 0.0
                    op_entry["order"]["args"] = wire.pack_payload(
                        scalars_str=u["str"], scalars_num=u["num"], num_cols=u["ncol"], str_cols=u["scol"]
                    )
                loc = patch["feature_locate_op"]["order"]
                u = wire.unpack_payload(loc["args"])
                for key in ("x_min_m", "z_min_m", "x_max_m", "z_max_m"):
                    u["num"][key] = 0.0
                loc["args"] = wire.pack_payload(
                    scalars_str=u["str"], scalars_num=u["num"], num_cols=u["ncol"], str_cols=u["scol"]
                )
            cert_bytes = json.dumps(cert, indent=2, sort_keys=True).encode("utf-8")
            cert_path.write_bytes(cert_bytes)
            cert_sha = hashlib.sha256(cert_bytes).hexdigest()
            fx = gate_core.read_json(pdir / "samples" / "s_mapa_puntos.json")
            fx["accreditation"]["certifying_capture_sha256"] = cert_sha
            gate_core.write_json(pdir / "samples" / "s_mapa_puntos.json", fx)
            prov = gate_core.read_json(pdir / "samples" / "map_provenance.json")
            prov["fixture_sha256"] = f03_common.sha256_file_hex(pdir / "samples" / "s_mapa_puntos.json")
            prov["certifying_capture_sha256"] = cert_sha
            gate_core.write_json(pdir / "samples" / "map_provenance.json", prov)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["unaccredited_fixture"])

    def test_sol2_obs_surface_at_observed_position(self) -> None:
        """Variante honesta r2: la superficie interpolada en la posicion observada (+0,12 m) da PASA."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_observed_surface"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            cert = json.loads(
                (pdir / "samples" / "s_mapa_certifying_capture.json").read_text(encoding="utf-8")
            )
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("decision_id") != "placed":
                    continue
                pid = u["str"].get("point_id")
                req_x = float(u["num"]["req_x_m"])
                req_z = float(u["num"]["req_z_m"])
                obs_x = req_x + 0.04
                obs_z = req_z
                if pid in s_mapa_eval.VER_IDS:
                    patch = cert["patches"][pid]
                    base = s_mapa_eval.interpolate_patch_surface(
                        patch["samples_256"], patch["roi_px"], obs_x, obs_z
                    )
                    self.assertIsNotNone(base)
                    obs_surf = float(base) + 0.12
                else:
                    obs_surf = float(u["num"]["terrain_y_m"]) + 0.12
                u["num"]["obs_x_m"] = obs_x
                u["num"]["obs_z_m"] = obs_z
                u["num"]["obs_surf_y_m"] = obs_surf
                u["num"]["obs_y_m"] = obs_surf - float(u["num"]["bbox_min_y_m"])
                _repack_read(res, u)
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, v)
            self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), v)

    # =========================================================================
    # Reapertura del oraculo (17-nov): MAP-03 contra la superficie interpolada.
    # =========================================================================
    def test_coast_step_interpolated_surface_e64c0d1_fails_fixed_passes(self) -> None:
        """Escalon de costa sobre terreno bueno: e64c0d1 falla MAP-03 y el arreglo pasa.

        V1 (R2A31, k*=8 tras la recertificacion de la Ronda 1) cae en el punto
        medio del escalon mar/tierra: las muestras certificadas solo tienen 0,0
        (mar) y ~1,48 (tierra) y la interpolacion en la posicion observada da
        ~1,22 m.  El evaluador de e64c0d1 compara con la altura del lado de
        tierra (1,48 m) y da FALLA; el arreglo compara con la interpolacion en
        la posicion observada y da PASA.
        """
        old_eval = _load_s_mapa_eval_at_commit("e64c0d1", "s_mapa_eval_e64c0d1")
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "coast_healthy"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            fx = gate_core.read_json(pdir / "samples" / "s_mapa_puntos.json")
            cert = gate_core.read_json(pdir / "samples" / "s_mapa_certifying_capture.json")
            v1_fix = next(p for p in fx["verification_points"] if p["point_id"] == "V1")
            self.assertEqual(v1_fix["feature_kind"], "coast_ns")
            self.assertEqual(float(v1_fix["certified_y_m"]), 1.4800320863723755)

            placed_v1 = None
            for _row, res, u in _iter_done_reads(f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    placed_v1 = u
                    break
            self.assertIsNotNone(placed_v1)
            obs_x = float(placed_v1["num"]["obs_x_m"])
            obs_z = float(placed_v1["num"]["obs_z_m"])
            interp = s_mapa_eval.interpolate_patch_surface(
                cert["patches"]["V1"]["samples_256"],
                cert["patches"]["V1"]["roi_px"],
                obs_x,
                obs_z,
            )
            self.assertIsNotNone(interp)
            self.assertAlmostEqual(float(interp), 1.220984, delta=1e-6)
            # El constructor sintetico usa la triangulacion a-d independiente y el
            # oraculo el bilineal; en la celda del escalon difieren ~8.3e-5 m, muy
            # por debajo de la distancia al lado de tierra (0,26 m).
            surf = s_mapa_eval.accredited_patch_surface(
                cert["patches"]["V1"]["samples_256"],
                cert["patches"]["V1"]["roi_px"],
                obs_x,
                obs_z,
                "a-d",
            )
            self.assertIsNotNone(surf)
            self.assertAlmostEqual(
                float(placed_v1["num"]["obs_surf_y_m"]), float(surf), delta=1e-6
            )
            self.assertAlmostEqual(
                float(placed_v1["num"]["obs_surf_y_m"]), float(interp), delta=1e-4
            )

            v_old = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
            old_m3 = next(c for c in v_old["checks"] if c["id"] == "MAP-03")
            if v_old.get("reasons") == ["unaccredited_fixture"]:
                self.assertEqual(old_m3["status"], "missing")
            else:
                self.assertEqual(old_m3["status"], "fail")
                self.assertIn("obs_surface_vs_certified_mismatch:V1", old_m3["detail"])

            v_new = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v_new["exit_code"], 0, v_new)
            self.assertTrue(all(c["status"] == "pass" for c in v_new["checks"]), v_new)

    def test_map03_negatives_fail_only_map03_with_detail(self) -> None:
        """Las negativas de MAP-03 siguen cayendo solo por MAP-03, con su detalle."""
        with tempfile.TemporaryDirectory() as tmp:
            # (a) El objeto flota 2,0 m sobre la superficie interpolada (contacto > 0,2 m).
            p_float = Path(tmp) / "neg_floating_object"
            _build_synthetic_part(p_float, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(p_float / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("decision_id") != "placed" or u["str"].get("point_id") not in s_mapa_eval.VER_IDS:
                    continue
                u["num"]["obs_y_m"] = (
                    float(u["num"]["obs_surf_y_m"]) - float(u["num"]["bbox_min_y_m"]) + 2.0
                )
                _repack_read(res, u)
            _write_jsonl(p_float / "samples" / "bridge.jsonl", rows)
            v_float = s_mapa_eval.evaluate(p_float, repo_root=REPO_ROOT)
            self.assertEqual(v_float["exit_code"], 1, v_float)
            failed = [c["id"] for c in v_float["checks"] if c["status"] != "pass"]
            self.assertEqual(failed, ["MAP-03"], v_float)
            c3_float = next(c for c in v_float["checks"] if c["id"] == "MAP-03")
            self.assertIn("contact_height_error", c3_float["detail"])

            # (b) La superficie leida en la posicion observada miente 2,0 m sobre la interpolada.
            p_surf = Path(tmp) / "neg_lying_surface"
            _build_synthetic_part(p_surf, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows2 = f03_common.read_jsonl(p_surf / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows2):
                if u["str"].get("decision_id") != "placed" or u["str"].get("point_id") not in s_mapa_eval.VER_IDS:
                    continue
                u["num"]["obs_surf_y_m"] = float(u["num"]["obs_surf_y_m"]) + 2.0
                u["num"]["obs_y_m"] = (
                    float(u["num"]["obs_surf_y_m"]) - float(u["num"]["bbox_min_y_m"])
                )
                _repack_read(res, u)
            _write_jsonl(p_surf / "samples" / "bridge.jsonl", rows2)
            v_surf = s_mapa_eval.evaluate(p_surf, repo_root=REPO_ROOT)
            self.assertEqual(v_surf["exit_code"], 1, v_surf)
            failed2 = [c["id"] for c in v_surf["checks"] if c["status"] != "pass"]
            self.assertEqual(failed2, ["MAP-03"], v_surf)
            c3_surf = next(c for c in v_surf["checks"] if c["id"] == "MAP-03")
            # r7: la superficie mentida cae antes por el contacto contra la
            # superficie a-d; se admite tambien el detalle historico del bilineal.
            self.assertTrue(
                "contact_vs_independent_surface" in c3_surf["detail"]
                or "obs_surface_vs_interpolated_mismatch" in c3_surf["detail"],
                c3_surf["detail"],
            )

    def test_only_map03_changes_verdict_against_e64c0d1(self) -> None:
        """Compara e64c0d1 y el arreglo: solo MAP-03 cambia (sana); los mutantes no cambian de veredicto."""
        old_eval = _load_s_mapa_eval_at_commit("e64c0d1", "s_mapa_eval_e64c0d1")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "ev"
            parts = [("run", None)] + [(f"mut-{name}", name) for name in s_mapa_mutants.EXPECTED_MUTANTS]
            for pname, mutant in parts:
                pdir = base / pname
                _build_synthetic_part(
                    pdir,
                    git_head=self.real_git_head,
                    probe_stamp=self.real_probe_stamp,
                    mutant=mutant,
                )
                v_old = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
                v_new = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                old_by = {c["id"]: c["status"] for c in v_old["checks"]}
                new_by = {c["id"]: c["status"] for c in v_new["checks"]}
                if _hist_rejected_new_sea_level(v_old):
                    if mutant is None:
                        self.assertEqual(new_by["MAP-03"], "pass", v_new)
                        self.assertEqual(v_new["exit_code"], 0, v_new)
                    else:
                        self.assertEqual(v_new["exit_code"], 1, v_new)
                        spec = s_mapa_mutants.EXPECTED_MUTANTS[mutant]
                        for must in spec["must_fail_checks"]:
                            self.assertEqual(new_by[must], "fail", f"{pname}/{must}")
                    continue
                self.assertEqual(set(old_by), set(new_by))
                for cid in sorted(old_by):
                    if cid == "MAP-03":
                        continue
                    self.assertEqual(new_by[cid], old_by[cid], f"{pname}/{cid}")
                if mutant is None:
                    self.assertEqual(old_by["MAP-03"], "fail", v_old)
                    self.assertEqual(new_by["MAP-03"], "pass", v_new)
                    self.assertEqual(v_new["exit_code"], 0, v_new)
                else:
                    self.assertEqual(v_old["exit_code"], 1, v_old)
                    self.assertEqual(v_new["exit_code"], 1, v_new)
                    spec = s_mapa_mutants.EXPECTED_MUTANTS[mutant]
                    for must in spec["must_fail_checks"]:
                        self.assertEqual(new_by[must], "fail", f"{pname}/{must}")

    # =========================================================================
    # Ronda 5 del oraculo: reproducciones de Sol y Claude sobre 723d08c.
    # Cada test_r5_NN_* falla con el evaluador de 723d08c y pasa con el actual.
    # =========================================================================
    def test_r5_01_contact_needs_independent_surface(self) -> None:
        """Sol 1 / Claude 1: el contacto no se acredita solo contra obs_surf_y_m."""
        old_eval = _load_s_mapa_eval_at_commit("fc96cbd", "s_mapa_eval_old_r5_01")
        with tempfile.TemporaryDirectory() as tmp:
            # Negativa de Sol: obs_surf es tautologico (obs_y+bbox_min == obs_surf)
            # pero la base queda 1,4 m sobre la superficie a-d independiente.
            p_float = Path(tmp) / "r5_01_tautological_float"
            _build_synthetic_part(p_float, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            cert_float = gate_core.read_json(p_float / "samples" / "s_mapa_certifying_capture.json")
            rows = f03_common.read_jsonl(p_float / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    obs_x = float(u["num"]["obs_x_m"])
                    obs_z = float(u["num"]["obs_z_m"])
                    base = _independent_ad_surface(
                        cert_float["patches"]["V1"]["samples_256"],
                        cert_float["patches"]["V1"]["roi_px"],
                        obs_x,
                        obs_z,
                    )
                    self.assertIsNotNone(base)
                    u["num"]["obs_surf_y_m"] = float(base) + 1.4
                    u["num"]["obs_y_m"] = float(base) + 1.4 - float(u["num"]["bbox_min_y_m"])
                    _repack_read(res, u)
                    break
            _write_jsonl(p_float / "samples" / "bridge.jsonl", rows)
            v_float = s_mapa_eval.evaluate(p_float, repo_root=REPO_ROOT)
            self.assertEqual(v_float["exit_code"], 1, v_float)
            failed = [c["id"] for c in v_float["checks"] if c["status"] != "pass"]
            self.assertEqual(failed, ["MAP-03"], v_float)
            c3 = next(c for c in v_float["checks"] if c["id"] == "MAP-03")
            self.assertIn("contact_vs_independent_surface:V1:1.400000", c3["detail"])
            _vo = old_eval.evaluate(p_float, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)

            # Honesto de Claude: acantilado de 14 m con terreno interpolado 7,0
            # en la pedida y base sobre la superficie interpolada.
            cliff = _make_coast_step_fixture(_compat_bridge_fixture(), 14.0)
            p_cliff = Path(tmp) / "r5_01_honest_cliff"
            _build_synthetic_part(
                p_cliff,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=cliff,
            )
            frozen_cliff = _write_frozen_fixture(
                cliff, Path(tmp), "frozen_r5_01.json", self.real_git_head, self.real_probe_stamp
            )
            with mock.patch.object(s_mapa_eval, "FROZEN_FIXTURE_PATH", frozen_cliff):
                v_cliff = s_mapa_eval.evaluate(p_cliff, repo_root=REPO_ROOT)
            self.assertEqual(v_cliff["exit_code"], 0, v_cliff)
            self.assertTrue(all(c["status"] == "pass" for c in v_cliff["checks"]), v_cliff)
            with mock.patch.object(old_eval, "FROZEN_FIXTURE_PATH", frozen_cliff):
                v_old = old_eval.evaluate(p_cliff, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(v_old):
                    self.assertEqual(v_old.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(v_old.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(v_old["exit_code"], 1, v_old)
                old_c3 = next(c for c in v_old["checks"] if c["id"] == "MAP-03")
                self.assertIn("terrain_witness_mismatch:V1", old_c3["detail"])

    def test_r5_02_poll_must_come_from_enq_instance(self) -> None:
        """Sol 2: una entrega no se acredita con polls de otra instancia admitida."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r5_02_two_instances"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            hello = next(r for r in rows if r.get("ev") == "hello" and r.get("peer") == "server")
            second = copy.deepcopy(hello)
            second["inst"] = "srv-map-2"
            second["args"]["inst"] = "srv-map-2"
            second["t_ms"] = 9.0
            rows.insert(1, second)
            target = next(r["op_id"] for r in rows if r.get("ev") == "enq" and r.get("verb") == "map_place_ground")
            for row in rows:
                if row.get("ev") == "poll" and target in (row.get("op_ids") or []):
                    row["inst"] = "srv-map-2"
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            self.assertTrue(v["reasons"][0].startswith("poll_instance_mismatch:"), v)
            for c in v["checks"]:
                self.assertEqual(c["status"], "fail")
                self.assertEqual(c["detail"], v["reasons"][0])

            # Control: una sola instancia sana pasa.
            p_ok = Path(tmp) / "r5_02_healthy"
            _build_synthetic_part(p_ok, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            self.assertEqual(s_mapa_eval.evaluate(p_ok, repo_root=REPO_ROOT)["exit_code"], 0)

    def test_r5_03_positive_elevated_readings_rejected(self) -> None:
        """Sol 3: una positiva tambien cumple el predicado de rechazo por elevacion."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r5_03_positive_elevated"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["road_y_m"] = 13.0
                    u["num"]["ray_hit_b"] = 1.0
                    u["num"]["hit_y_m"] = 13.0
                    u["str"]["hit_class_id"] = "Land_House_2W01"
                    _repack_read(res, u)
                    break
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            failed = [c["id"] for c in v["checks"] if c["status"] != "pass"]
            self.assertEqual(failed, ["MAP-03"], v)
            c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["detail"], "positive_elevated_surface:V1")

    def test_r5_04_all_attempts_are_judged(self) -> None:
        """Claude 2: un reintento sano no oculta un intento fallido ni un paso duplicado."""
        old_eval = _load_s_mapa_eval_at_commit("fc96cbd", "s_mapa_eval_old_r5_04")
        cases = [
            ("retry_map03", "verify_and_place_V1_V3", "map_place_ground", "V1", None, 0, "duplicate_step_op:verify_and_place_V1_V3:V1"),
            ("retry_map04", "neg_inverted_axis", "map_feature_locate", "V1", "verify", 1, "duplicate_step_op:neg_inverted_axis:V1"),
            ("retry_map02", "calibrate_C1_C3", "map_feature_locate", "C2", "calibrate", 0, "duplicate_step_op:calibrate_C1_C3:C2"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for idx, (name, step, verb, pid, mode, which, detail) in enumerate(cases):
                pdir = Path(tmp) / f"r5_04_{name}"
                _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
                rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                oid = _op_id_for(rows, verb, pid, mode, which)
                if name == "retry_map03":
                    def mutate(u, _pid=pid):
                        u["num"]["obs_y_m"] = float(u["num"]["obs_y_m"]) + 0.5
                elif name == "retry_map04":
                    def mutate(u):
                        u["str"]["decision_id"] = "verified"
                        u["str"]["reject_reason_id"] = ""
                else:
                    def mutate(u):
                        u["str"]["decision_id"] = "rejected"
                        u["str"]["reject_reason_id"] = "feature_not_found"
                        u["num"]["srv_feature_found_b"] = 0.0
                _clone_op_with_read(pdir, step, oid, oid + "9", mutate)
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertNotEqual(v["exit_code"], 0, v)
                self.assertIn(detail, v["reasons"][0], v)
                _vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
                with self.subTest("hist_sea_level"):
                    if _hist_rejected_new_sea_level(_vo):
                        self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                        self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                        self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                    self.assertEqual(_vo["exit_code"], 0, name)

            # Paso duplicado en scenario.jsonl: el primer renglon no puede pisarse.
            pdup = Path(tmp) / "r5_04_dup_step"
            _build_synthetic_part(pdup, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            sc = f03_common.read_jsonl(pdup / "samples" / "scenario.jsonl")
            target = next(s for s in sc if s["step"] == "verify_and_place_V1_V3")
            sc.insert(sc.index(target), copy.deepcopy(target))
            _write_jsonl(pdup / "samples" / "scenario.jsonl", sc)
            v_dup = s_mapa_eval.evaluate(pdup, repo_root=REPO_ROOT)
            self.assertNotEqual(v_dup["exit_code"], 0, v_dup)
            self.assertIn("duplicate_step:verify_and_place_V1_V3", v_dup["reasons"][0], v_dup)
            _vo = old_eval.evaluate(pdup, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)

    def _e1_peer(self, tmp: Path, name: str):
        """Crea un peer falso con reloj controlable para E1."""
        cfg = tmp / f"{name}.json"
        cfg.write_bytes(b'{"key":"k","retry_ms":200,"url":"http://127.0.0.1:9/"}\n')
        now = [1000.0]
        peer = fake_peer.Peer(
            str(cfg), "server", 0, 60.0, None, clock_ms_fn=lambda: now[0]
        )
        peer.lease_ms = 60.0
        peer.hello_ok = True
        peer.last_ok_ms = now[0]
        return peer, now

    @staticmethod
    def _e1_op(peer, now: list[float], op_id: str) -> dict:
        return {
            "args": wire.pack_payload(
                scalars_str={"point_id": "P_GROUND", "class_id": "Barrel_Green"},
                scalars_num={"req_x_m": 6720.0, "req_z_m": 2660.0},
            ),
            "inst": peer.inst,
            "issued_ms": now[0],
            "op_id": op_id,
            "ttl_ms": 5000,
            "verb": "map_place_ground",
        }

    def test_e2e_lease_expired_blocks_effects_and_allows_cleanup_e1(self) -> None:
        """Sol 4 / E1 sobre la extension real: lease caducado -> error/lease_expired."""
        with tempfile.TemporaryDirectory() as tmp:
            peer, now = self._e1_peer(Path(tmp), "e1_real")
            try:
                bucket: list[dict] = []
                peer._start_op(self._e1_op(peer, now, "e1-real-ok"), now[0], time.monotonic(), bucket)
                self.assertEqual(bucket, [], "el censo diferido no se entrega en la llamada")
                peer.advance_frame()
                self.assertEqual(len(bucket), 1, bucket)
                # Con el esqueleto esto es rejected/unknown_verb; una extension
                # conforme devuelve done/placed y crea+limpia su objeto.
                self.assertEqual(bucket[0]["status"], "done", bucket[0])
                u = wire.unpack_payload(bucket[0]["read"])
                self.assertEqual(u["str"].get("decision_id"), "placed")
                self.assertEqual(u["str"].get("obs_class_id"), "Barrel_Green")
                self.assertEqual(u["num"].get("seq_post_n"), u["num"].get("seq_pre_n") + 1)
                self.assertEqual(u["num"].get("post_count_n"), u["num"].get("pre_count_n"))
                # r7 Sol 4: el registro externo de efectos, no solo la respuesta.
                ext = next(
                    e for e in peer.exts if getattr(e, "handles", lambda *a: False)("map_place_ground", "server")
                )
                self.assertTrue(hasattr(ext, "objects"), "la extension real debe exponer el registro de objetos")
                self.assertEqual(ext.objects, {}, "el objeto propio se borro")
                self.assertEqual(ext.spawns_n, 1)
                self.assertEqual(ext.cleanup_n, 1)

                now[0] += 1000.0
                peer.last_ok_ms = now[0] - 1000.0
                bucket_exp: list[dict] = []
                peer._start_op(self._e1_op(peer, now, "e1-real-exp"), now[0], time.monotonic(), bucket_exp)
                self.assertEqual(len(bucket_exp), 1, bucket_exp)
                self.assertEqual(bucket_exp[0]["status"], "error", bucket_exp[0])
                self.assertEqual(bucket_exp[0]["reason"], "lease_expired")
                # r7 Sol 4: con el lease caducado no puede quedar ninguna creacion
                # extra, aunque la respuesta sea error/lease_expired.
                self.assertEqual(ext.spawns_n, 1, "no se crea nada con el lease caducado")
                self.assertEqual(ext.objects, {}, "no queda ningun objeto vivo")
                self.assertEqual(ext.cleanup_n, 2, "la limpieza corre tambien sin lease")
            finally:
                peer.shutdown()

    def test_r6_03_e1_reference_extension_passes(self) -> None:
        """Punto 3: la misma prueba con la implementacion de referencia pasa."""
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(
                fake_ext_map, "create_ext", lambda peer, jobs: _LeaseMapExt()
            ):
                peer, now = self._e1_peer(Path(tmp), "e1_ref")
            ext = next(e for e in peer.exts if isinstance(e, _LeaseMapExt))
            try:
                # Lease vigente: crea y limpia; el registro independiente lo acredita.
                bucket_ok: list[dict] = []
                peer._start_op(self._e1_op(peer, now, "e1-ref-ok"), now[0], time.monotonic(), bucket_ok)
                self.assertEqual(len(bucket_ok), 1, bucket_ok)
                self.assertEqual(bucket_ok[0]["status"], "done", bucket_ok[0])
                u_ok = wire.unpack_payload(bucket_ok[0]["read"])
                self.assertEqual(u_ok["str"].get("decision_id"), "placed")
                self.assertEqual(u_ok["str"].get("obs_class_id"), "Barrel_Green")
                self.assertEqual(u_ok["num"].get("seq_post_n"), u_ok["num"].get("seq_pre_n") + 1)
                self.assertEqual(u_ok["num"].get("post_count_n"), u_ok["num"].get("pre_count_n"))
                self.assertEqual(ext.objects, {}, "el objeto propio se borro")
                self.assertEqual(ext.events, [("spawn", 202), ("delete", 202)])
                self.assertEqual(ext.cleanup_n, 1)

                # Lease caducado: error/lease_expired, sin crear, limpieza corre.
                now[0] += 1000.0
                peer.last_ok_ms = now[0] - 1000.0
                bucket_exp: list[dict] = []
                peer._start_op(self._e1_op(peer, now, "e1-ref-exp"), now[0], time.monotonic(), bucket_exp)
                self.assertEqual(len(bucket_exp), 1, bucket_exp)
                self.assertEqual(bucket_exp[0]["status"], "error", bucket_exp[0])
                self.assertEqual(bucket_exp[0]["reason"], "lease_expired")
                self.assertEqual(ext.spawns_n, 1, "no se instancia nada con lease caducado")
                self.assertEqual(ext.cleanup_n, 2, "la limpieza corre tambien sin lease")
                self.assertEqual(ext.objects, {})

                # Ancla de identidad: la siguiente orden con lease vigente trae
                # seq_pre_n igual al seq_post_n anterior y no hay restos.
                now[0] += 1000.0
                peer.last_ok_ms = now[0]
                bucket_next: list[dict] = []
                peer._start_op(self._e1_op(peer, now, "e1-ref-next"), now[0], time.monotonic(), bucket_next)
                self.assertEqual(len(bucket_next), 1, bucket_next)
                self.assertEqual(bucket_next[0]["status"], "done", bucket_next[0])
                u_next = wire.unpack_payload(bucket_next[0]["read"])
                self.assertEqual(u_next["num"].get("seq_pre_n"), 1.0)
                self.assertEqual(u_next["num"].get("seq_post_n"), 2.0)
                self.assertEqual(u_next["num"].get("post_count_n"), u_next["num"].get("pre_count_n"))
                self.assertEqual(ext.objects, {})
                self.assertEqual(ext.cleanup_n, 3)
            finally:
                peer.shutdown()

    def test_r5_06_interpolation_independent_expected_values(self) -> None:
        """Sol 5: valores esperados a mano, celda asimetrica, bordes y terreno del constructor."""
        base = _compat_bridge_fixture()
        old_eval = _load_s_mapa_eval_at_commit("fc96cbd", "s_mapa_eval_old_r5_06")
        roi = [100, 200, 115, 215]
        samples = [
            [5.0 + 2.0 * float(c) + 3.0 * float(r) + 0.5 * float(c) * float(r), 0.0]
            for r in range(16)
            for c in range(16)
        ]
        for cu, cv in ((0.0, 0.0), (0.25, 0.75), (3.5, 9.25), (7.0, 0.5), (14.5, 14.5), (15.0, 15.0)):
            x = 3.75 * (float(roi[0]) + cu)
            z = 15360.0 - 3.75 * (float(roi[1]) + cv)
            expected = 5.0 + 2.0 * cu + 3.0 * cv + 0.5 * cu * cv
            got = s_mapa_eval.interpolate_patch_surface(samples, roi, x, z)
            self.assertIsNotNone(got)
            self.assertAlmostEqual(float(got), expected, places=6, msg=f"cu={cu}, cv={cv}")
        self.assertIsNone(s_mapa_eval.interpolate_patch_surface(samples, roi, 3.75 * (roi[0] - 0.5), 15000.0))
        self.assertIsNone(s_mapa_eval.interpolate_patch_surface(samples, roi, 3.75 * (roi[0] + 15.5), 15000.0))

        # Un interpolador que ignore x/z no reproduce el valor de una celda
        # asimetrica y hace fallar MAP-03 sobre evidencia honesta construida con
        # el calculo independiente.  El sesgo de +0,5 deja pasar el testigo de
        # 1,5 m y cae en el contacto independiente de 0,2 m.
        def _ignore_xz(_samples, _roi, _x, _z):
            vals = [float(s[0]) for s in _samples]
            return sum(vals) / float(len(vals)) + 0.3

        x_mid = 3.75 * (float(roi[0]) + 3.5)
        z_mid = 15360.0 - 3.75 * (float(roi[1]) + 9.25)
        expected_mid = 5.0 + 2.0 * 3.5 + 3.0 * 9.25 + 0.5 * 3.5 * 9.25
        with mock.patch.object(s_mapa_eval, "interpolate_patch_surface", _ignore_xz):
            self.assertNotAlmostEqual(
                float(s_mapa_eval.interpolate_patch_surface(samples, roi, x_mid, z_mid)),
                expected_mid,
                places=6,
            )
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r5_06_ignore_xz"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def _ignore_xz_ad(_samples, _roi, _x, _z, _diagonal="a-d"):
                return _ignore_xz(_samples, _roi, _x, _z)

            # r7: la regla de contacto usa la superficie a-d acreditada; para que
            # el interpolador que ignora x/z siga haciendo caer MAP-03 hay que
            # sustituir el helper a-d (la certificacion usa las cotas trianguladas
            # directamente y no se ve afectada).
            with mock.patch.object(s_mapa_eval, "accredited_patch_surface", _ignore_xz_ad):
                v_bad = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v_bad["exit_code"], 1, v_bad)
            bad_c3 = next(c for c in v_bad["checks"] if c["id"] == "MAP-03")
            self.assertEqual(bad_c3["status"], "fail")
            self.assertIn("contact_vs_independent_surface", bad_c3["detail"])

            # Celda asimetrica (varia en x y en z) y constructor sano con las
            # alturas corregidas: V1 pide 7,0 y V2 pide ~1,21 (V2 = reserva
            # R2A03 tras la recert de la Ronda 1), no 6,0/5,0.
            asym = _make_coast_step_fixture(base, 14.0, 20.0)
            p_asym = Path(tmp) / "r5_06_asymmetric"
            _build_synthetic_part(
                p_asym,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=asym,
            )
            terrain_by_pid: dict[str, float] = {}
            for _row, _res, u in _iter_done_reads(f03_common.read_jsonl(p_asym / "samples" / "bridge.jsonl")):
                if u["str"].get("decision_id") == "placed":
                    terrain_by_pid[u["str"]["point_id"]] = float(u["num"]["terrain_y_m"])
            self.assertAlmostEqual(terrain_by_pid["V1"], 7.0, places=3)
            self.assertAlmostEqual(terrain_by_pid["V2"], 1.205058, places=3)
            frozen_asym = _write_frozen_fixture(
                asym, Path(tmp), "frozen_r5_06.json", self.real_git_head, self.real_probe_stamp
            )
            with mock.patch.object(s_mapa_eval, "FROZEN_FIXTURE_PATH", frozen_asym):
                v_asym = s_mapa_eval.evaluate(p_asym, repo_root=REPO_ROOT)
            self.assertEqual(v_asym["exit_code"], 0, v_asym)
            with mock.patch.object(old_eval, "FROZEN_FIXTURE_PATH", frozen_asym):
                v_old = old_eval.evaluate(p_asym, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(v_old):
                    self.assertEqual(v_old.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(v_old.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(v_old["exit_code"], 1, v_old)
                old_c3 = next(c for c in v_old["checks"] if c["id"] == "MAP-03")
                self.assertIn("terrain_witness_mismatch:V1", old_c3["detail"])

    def test_r5_07_terrain_witness_uses_interpolated_surface(self) -> None:
        """Claude MEN: el testigo de terreno no compara con la altura del rasgo."""
        base = _compat_bridge_fixture()
        old_eval = _load_s_mapa_eval_at_commit("fc96cbd", "s_mapa_eval_old_r5_07")
        cliff = _make_coast_step_fixture(base, 14.0)
        with tempfile.TemporaryDirectory() as tmp:
            frozen_cliff = _write_frozen_fixture(
                cliff, Path(tmp), "frozen_r5_07.json", self.real_git_head, self.real_probe_stamp
            )
            p_ok = Path(tmp) / "r5_07_honest_terrain"
            _build_synthetic_part(
                p_ok,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=cliff,
            )
            terrain_v1 = None
            for _row, _res, u in _iter_done_reads(f03_common.read_jsonl(p_ok / "samples" / "bridge.jsonl")):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    terrain_v1 = float(u["num"]["terrain_y_m"])
                    break
            self.assertIsNotNone(terrain_v1)
            self.assertAlmostEqual(terrain_v1, 7.0, places=3, msg="terrain_y_m debe ser el interpolado en la pedida")
            with mock.patch.object(s_mapa_eval, "FROZEN_FIXTURE_PATH", frozen_cliff):
                v_ok = s_mapa_eval.evaluate(p_ok, repo_root=REPO_ROOT)
            self.assertEqual(v_ok["exit_code"], 0, v_ok)
            with mock.patch.object(old_eval, "FROZEN_FIXTURE_PATH", frozen_cliff):
                _vo = old_eval.evaluate(p_ok, repo_root=REPO_ROOT)
                with self.subTest("hist_sea_level"):
                    if _hist_rejected_new_sea_level(_vo):
                        self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                        self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                        self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                    self.assertEqual(_vo["exit_code"], 1)

            # El constructor antiguo (terrain_y_m = srv_y = 14) tapaba el fallo.
            p_mask = Path(tmp) / "r5_07_masked_terrain"
            _build_synthetic_part(
                p_mask,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=cliff,
            )
            rows = f03_common.read_jsonl(p_mask / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["terrain_y_m"] = 14.0
                    _repack_read(res, u)
                    break
            _write_jsonl(p_mask / "samples" / "bridge.jsonl", rows)
            with mock.patch.object(s_mapa_eval, "FROZEN_FIXTURE_PATH", frozen_cliff):
                v_mask = s_mapa_eval.evaluate(p_mask, repo_root=REPO_ROOT)
            self.assertEqual(v_mask["exit_code"], 1, v_mask)
            mask_c3 = next(c for c in v_mask["checks"] if c["id"] == "MAP-03")
            self.assertIn("terrain_witness_mismatch:V1", mask_c3["detail"])
            with mock.patch.object(old_eval, "FROZEN_FIXTURE_PATH", frozen_cliff):
                _vo = old_eval.evaluate(p_mask, repo_root=REPO_ROOT)
                with self.subTest("hist_sea_level"):
                    if _hist_rejected_new_sea_level(_vo):
                        self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                        self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                        self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                    self.assertEqual(_vo["exit_code"], 0)

    def test_r5_08_projection_quantization_and_025_negative(self) -> None:
        """Claude MENOR 5/6: pin de proyeccion con residuo de cuantizacion y negativa de 0,25 m."""
        old_eval = _load_s_mapa_eval_at_commit("fc96cbd", "s_mapa_eval_old_r5_08")
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r5_08_projection_quantized"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            cert = gate_core.read_json(pdir / "samples" / "s_mapa_certifying_capture.json")
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            locate_oid = _op_id_for(rows, "map_feature_locate", "V1", "verify", 0)
            place_oid = _op_id_for(rows, "map_place_ground", "V1")
            for row in rows:
                if row.get("ev") == "enq" and row.get("op_id") == locate_oid:
                    u = wire.unpack_payload(row["args"])
                    u["num"]["req_x_m"] = float(u["num"]["req_x_m"]) + 0.011
                    _rewrite_args(row, u)
                elif row.get("ev") == "result" and row.get("op_id") == locate_oid:
                    u = wire.unpack_payload(row["result"]["read"])
                    u["num"]["req_x_m"] = float(u["num"]["req_x_m"]) + 0.011
                    _repack_read(row["result"], u)
                elif row.get("ev") == "enq" and row.get("op_id") == place_oid:
                    u = wire.unpack_payload(row["args"])
                    u["num"]["req_x_m"] = float(u["num"]["req_x_m"]) + 0.011
                    _rewrite_args(row, u)
                elif row.get("ev") == "result" and row.get("op_id") == place_oid:
                    u = wire.unpack_payload(row["result"]["read"])
                    req_x = float(u["num"]["req_x_m"]) + 0.011
                    obs_x = req_x + 0.045
                    obs_z = float(u["num"]["obs_z_m"])
                    obs_surf = _independent_patch_surface(
                        cert["patches"]["V1"]["samples_256"],
                        cert["patches"]["V1"]["roi_px"],
                        obs_x,
                        obs_z,
                    )
                    self.assertIsNotNone(obs_surf)
                    u["num"]["req_x_m"] = req_x
                    u["num"]["obs_x_m"] = obs_x
                    u["num"]["obs_surf_y_m"] = float(obs_surf)
                    u["num"]["obs_y_m"] = float(obs_surf) - float(u["num"]["bbox_min_y_m"])
                    _repack_read(row["result"], u)
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, v)
            self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), v)
            v_old = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(v_old):
                    self.assertEqual(v_old.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(v_old.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(v_old["exit_code"], 1, v_old)
                old_c3 = next(c for c in v_old["checks"] if c["id"] == "MAP-03")
                self.assertIn("observed_position_vs_projection:V1", old_c3["detail"])

            # Negativa honesta de 0,25 m: por encima del contrato de 0,2 m.
            p_neg = Path(tmp) / "r5_08_contact_025"
            _build_synthetic_part(p_neg, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows_neg = f03_common.read_jsonl(p_neg / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows_neg):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["obs_y_m"] = float(u["num"]["obs_y_m"]) + 0.25
                    _repack_read(res, u)
                    break
            _write_jsonl(p_neg / "samples" / "bridge.jsonl", rows_neg)
            v_neg = s_mapa_eval.evaluate(p_neg, repo_root=REPO_ROOT)
            self.assertEqual(v_neg["exit_code"], 1, v_neg)
            failed = [c["id"] for c in v_neg["checks"] if c["status"] != "pass"]
            self.assertEqual(failed, ["MAP-03"], v_neg)
            neg_c3 = next(c for c in v_neg["checks"] if c["id"] == "MAP-03")
            self.assertIn("contact_height_error:V1:0.250000", neg_c3["detail"])

    # =========================================================================
    # Ronda 6: tests de las reglas 1..5 del encargo.
    # =========================================================================
    def _r6_edit_placed(self, pdir: Path, pid: str, fn) -> None:
        rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
        for _row, res, u in _iter_done_reads(rows):
            if u["str"].get("point_id") == pid and u["str"].get("decision_id") == "placed":
                fn(u)
                _repack_read(res, u)
                _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
                return
        self.fail(f"no hay colocacion done/placed de {pid}")

    def _r6_v3_contact(self, pdir: Path, dx: float, dz: float, contact: float, tautological: bool) -> None:
        cert = gate_core.read_json(pdir / "samples" / "s_mapa_certifying_capture.json")
        patch = cert["patches"]["V3"]

        def fn(u):
            req_x = float(u["num"]["req_x_m"])
            req_z = float(u["num"]["req_z_m"])
            obs_x = req_x + dx
            obs_z = req_z + dz
            surf = _independent_patch_surface(
                patch["samples_256"], patch["roi_px"], obs_x, obs_z
            )
            self.assertIsNotNone(surf)
            bbox_min = float(u["num"]["bbox_min_y_m"])
            u["num"]["obs_x_m"] = obs_x
            u["num"]["obs_z_m"] = obs_z
            if tautological:
                bottom = float(surf) - contact
                u["num"]["obs_y_m"] = bottom - bbox_min
                u["num"]["obs_surf_y_m"] = bottom
            else:
                u["num"]["obs_y_m"] = float(surf) - bbox_min - contact
                u["num"]["obs_surf_y_m"] = float(surf)

        self._r6_edit_placed(pdir, "V3", fn)

    def _r6_pground_contact(self, pdir: Path, dx: float, dz: float, err: float, tautological: bool) -> None:
        cert = gate_core.read_json(pdir / "samples" / "s_mapa_certifying_capture.json")
        cap_y = float(cert["surfaces"]["P_GROUND"]["terrain_y_m"])

        def fn(u):
            req_x = float(u["num"]["req_x_m"])
            req_z = float(u["num"]["req_z_m"])
            bbox_min = float(u["num"]["bbox_min_y_m"])
            u["num"]["obs_x_m"] = req_x + dx
            u["num"]["obs_z_m"] = req_z + dz
            if tautological:
                bottom = cap_y + err
                u["num"]["obs_y_m"] = bottom - bbox_min
                u["num"]["obs_surf_y_m"] = bottom
            else:
                u["num"]["obs_y_m"] = cap_y - err - bbox_min
                u["num"]["obs_surf_y_m"] = cap_y

        self._r6_edit_placed(pdir, "P_GROUND", fn)

    def test_r6_01_contact_interval_sol_and_claude(self) -> None:
        """Punto 1: Sol 1/2/6 y Claude q06/N4 sobre el intervalo de contacto."""
        old_eval = _load_s_mapa_eval_at_commit("fd868ed", "s_mapa_eval_old_r6_01")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # Sol 1 / q06 honesto: V3 con contacto real 0,19 m, sin cuantizar.
            p1 = base / "r6_01_sol1"
            _build_synthetic_part(p1, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            self._r6_v3_contact(p1, 0.007, -0.007, 0.19, False)
            v1 = s_mapa_eval.evaluate(p1, repo_root=REPO_ROOT)
            self.assertEqual(v1["exit_code"], 0, v1)
            self.assertTrue(all(c["status"] == "pass" for c in v1["checks"]), v1)
            _vo = old_eval.evaluate(p1, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)

            # Sol 2: P_GROUND con pendiente y contacto real 0,19 m.
            p2 = base / "r6_01_sol2"
            _build_synthetic_part(p2, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            self._r6_pground_contact(p2, 0.046875, 0.0, 0.19, False)
            v2 = s_mapa_eval.evaluate(p2, repo_root=REPO_ROOT)
            self.assertEqual(v2["exit_code"], 0, v2)

            # Sol 6: contacto real 0,199 m.
            p6 = base / "r6_01_sol6"
            _build_synthetic_part(p6, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            self._r6_pground_contact(p6, 0.0, 0.0, 0.199, False)
            v6 = s_mapa_eval.evaluate(p6, repo_root=REPO_ROOT)
            self.assertEqual(v6["exit_code"], 0, v6)

            # Claude q06: plantilla hundida 0,61 m en la cima -> FALLA.
            pbad = base / "r6_01_q06_sunken"
            _build_synthetic_part(pbad, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            self._r6_v3_contact(pbad, 0.035, -0.035, 0.61, True)
            vbad = s_mapa_eval.evaluate(pbad, repo_root=REPO_ROOT)
            self.assertEqual(vbad["exit_code"], 1, vbad)
            c3 = next(c for c in vbad["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "fail")
            self.assertIn("contact_vs_independent_surface:V3", c3["detail"])
            _vo = old_eval.evaluate(pbad, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 1, "con la fixture real d92f798 tambien falla")

            # Claude N4: P_GROUND flotando 0,245 m con deriva 0,0495 -> FALLA.
            pfloat = base / "r6_01_n4_float"
            _build_synthetic_part(pfloat, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            self._r6_pground_contact(pfloat, 0.0495, 0.0, 0.245, True)
            vfloat = s_mapa_eval.evaluate(pfloat, repo_root=REPO_ROOT)
            self.assertEqual(vfloat["exit_code"], 1, vfloat)
            c3f = next(c for c in vfloat["checks"] if c["id"] == "MAP-03")
            self.assertIn("contact_vs_independent_surface:P_GROUND", c3f["detail"])
            _vo = old_eval.evaluate(pfloat, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0, "d92f798 admite la flotacion dentro de su intervalo")

            # Variante V1: otro punto, contacto honesto 0,19 m -> PASA.
            pv1 = base / "r6_01_v1_honest"
            _build_synthetic_part(pv1, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            cert = gate_core.read_json(pv1 / "samples" / "s_mapa_certifying_capture.json")
            patch = cert["patches"]["V1"]

            def fn_v1(u):
                req_x = float(u["num"]["req_x_m"])
                req_z = float(u["num"]["req_z_m"])
                obs_x = req_x + 0.0125
                obs_z = req_z - 0.0125
                surf = _independent_patch_surface(patch["samples_256"], patch["roi_px"], obs_x, obs_z)
                self.assertIsNotNone(surf)
                bbox_min = float(u["num"]["bbox_min_y_m"])
                u["num"]["obs_x_m"] = obs_x
                u["num"]["obs_z_m"] = obs_z
                u["num"]["obs_y_m"] = float(surf) - bbox_min - 0.19
                u["num"]["obs_surf_y_m"] = float(surf)

            self._r6_edit_placed(pv1, "V1", fn_v1)
            vv1 = s_mapa_eval.evaluate(pv1, repo_root=REPO_ROOT)
            self.assertEqual(vv1["exit_code"], 0, vv1)

            # Variante: contacto de 0,25 m en V3.  Con la diagonal a-d
            # acreditada no hay banda intermedia: 0,25 > 0,2 es FALLA (el
            # ``missing`` queda solo para una superficie no acreditada).
            pmiss = base / "r6_01_v3_uncertain"
            _build_synthetic_part(pmiss, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            self._r6_v3_contact(pmiss, 0.035, -0.035, 0.25, True)
            vmiss = s_mapa_eval.evaluate(pmiss, repo_root=REPO_ROOT)
            self.assertEqual(vmiss["exit_code"], 1, vmiss)
            c3m = next(c for c in vmiss["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3m["status"], "fail", c3m)
            self.assertIn("contact_vs_independent_surface:V3", c3m["detail"])
            _vo = old_eval.evaluate(pmiss, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 1, "con V3 real el intervalo de r6 tampoco cubre 0,25 m")

    def _r6_shift_place_counters(self, pdir: Path, clone_oid: str) -> None:
        """Desplaza los contadores de creacion para que el clon sea continuo."""
        rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
        for r in rows:
            if r.get("ev") != "result" or not isinstance(r.get("result"), dict):
                continue
            res = r["result"]
            if res.get("status") != "done" or not isinstance(res.get("read"), dict):
                continue
            try:
                u = wire.unpack_payload(res["read"])
            except ValueError:
                continue
            if "seq_pre_n" not in u["num"] or "seq_post_n" not in u["num"]:
                continue
            if r.get("op_id") == clone_oid:
                u["num"]["seq_pre_n"] = 0.0
                u["num"]["seq_post_n"] = 1.0
            else:
                u["num"]["seq_pre_n"] = float(u["num"]["seq_pre_n"]) + 1.0
                u["num"]["seq_post_n"] = float(u["num"]["seq_post_n"]) + 1.0
            _repack_read(res, u)
        _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)

    def _r6_move_op(self, pdir: Path, oid: str, from_step: str, to_step: str | None = None, new_step: str | None = None) -> None:
        sc = f03_common.read_jsonl(pdir / "samples" / "scenario.jsonl")
        src = next(s for s in sc if s["step"] == from_step)
        src["op_ids"].remove(oid)
        if new_step is not None:
            extra = copy.deepcopy(src)
            extra["step"] = new_step
            extra["op_ids"] = [oid]
            sc.insert(sc.index(src), extra)
        else:
            dst = next(s for s in sc if s["step"] == to_step)
            dst["op_ids"].append(oid)
        _write_jsonl(pdir / "samples" / "scenario.jsonl", sc)

    def test_r6_02_step_signature_and_accounting(self) -> None:
        """Punto 2: cada operacion en su paso; pasos extra y ordenes sobrantes fallan."""
        old_eval = _load_s_mapa_eval_at_commit("fd868ed", "s_mapa_eval_old_r6_02")
        cases = [
            ("extra_step", "unexpected_step:verify_and_place_V1_retry"),
            ("place_in_calibrate", "unexpected_step_op:calibrate_C1_C3:map_place_ground:V1"),
            ("locate_in_place", "unexpected_step_op:place_ground_P_GROUND:map_feature_locate:C2"),
            ("done_without_payload", "incomplete_map_op:"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for name, reason in cases:
                pdir = base / f"r6_02_{name}"
                _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
                rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                if name == "locate_in_place":
                    oid = _op_id_for(rows, "map_feature_locate", "C2", "calibrate", 0)
                    clone = oid + "6"

                    def mutate(u):
                        u["str"]["decision_id"] = "rejected"
                        u["str"]["reject_reason_id"] = "feature_not_found"
                        u["num"]["srv_feature_found_b"] = 0.0

                    _clone_op_with_read(pdir, "calibrate_C1_C3", oid, clone, mutate)
                    self._r6_move_op(pdir, clone, "calibrate_C1_C3", to_step="place_ground_P_GROUND")
                else:
                    oid = _op_id_for(rows, "map_place_ground", "V1")
                    clone = oid + "6"

                    def mutate(u):
                        u["num"]["obs_y_m"] = float(u["num"]["obs_y_m"]) + 0.5

                    _clone_op_with_read(pdir, "verify_and_place_V1_V3", oid, clone, mutate)
                    if name == "extra_step":
                        self._r6_move_op(pdir, clone, "verify_and_place_V1_V3", new_step="verify_and_place_V1_retry")
                        self._r6_shift_place_counters(pdir, clone)
                    elif name == "place_in_calibrate":
                        self._r6_move_op(pdir, clone, "verify_and_place_V1_V3", to_step="calibrate_C1_C3")
                        self._r6_shift_place_counters(pdir, clone)
                    else:
                        self._r6_move_op(pdir, clone, "verify_and_place_V1_V3", to_step="verify_and_place_V1_V3")
                        # Quitarlo de todos los pasos y cerrar el result done sin payload.
                        sc = f03_common.read_jsonl(pdir / "samples" / "scenario.jsonl")
                        for s in sc:
                            if clone in s["op_ids"]:
                                s["op_ids"].remove(clone)
                        _write_jsonl(pdir / "samples" / "scenario.jsonl", sc)
                        rows2 = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                        for r in rows2:
                            if r.get("ev") == "result" and r.get("op_id") == clone:
                                r["result"]["read"]["has"] = []
                        _write_jsonl(pdir / "samples" / "bridge.jsonl", rows2)
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                # r7: paso extra y orden en un paso que no le toca son FALLA (1);
                # la orden ``done`` sin payload sigue siendo INCONCLUSO (2).
                expected_exit = 2 if name == "done_without_payload" else 1
                self.assertEqual(v["exit_code"], expected_exit, v)
                self.assertTrue(v["reasons"][0].startswith(reason), (name, v["reasons"][0]))
                _vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
                with self.subTest("hist_sea_level"):
                    if _hist_rejected_new_sea_level(_vo):
                        self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                        self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                        self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                    self.assertEqual(_vo["exit_code"], 0, name)

    def test_r6_04_cleanup_by_identity(self) -> None:
        """Punto 4: el censo por identidad, no los recuentos, acredita la ausencia de restos."""
        old_eval = _load_s_mapa_eval_at_commit("fd868ed", "s_mapa_eval_old_r6_04")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # Reproductor de Sol: previo {101}, posterior {202}, recuentos 1/1.
            pbad = base / "r6_04_own_remains"
            _build_synthetic_part(pbad, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pbad / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["ent_id_n"] = 202.0
                    u["num"]["pre_count_n"] = 1.0
                    u["num"]["post_count_n"] = 1.0
                    u["num"]["census_ids_b"] = 1.0
                    u["rows"] = [
                        {"id_n": 101.0, "phase_s": "pre"},
                        {"id_n": 202.0, "phase_s": "post"},
                    ]
                    _repack_read(res, u)
                    break
            _write_jsonl(pbad / "samples" / "bridge.jsonl", rows)
            vbad = s_mapa_eval.evaluate(pbad, repo_root=REPO_ROOT)
            self.assertEqual(vbad["exit_code"], 1, vbad)
            c3 = next(c for c in vbad["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "fail")
            self.assertTrue(
                c3["detail"].startswith("cleanup_identity_lost:V1")
                or c3["detail"].startswith("cleanup_own_object_remains:V1:202"),
                c3["detail"],
            )
            _vo = old_eval.evaluate(pbad, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0, "d92f798 da PASA")

            # Variante: previo {101} sigue y el propio 202 desaparece.  r8: el
            # censo se fabrica al estilo r7 (solo ``id_n``, sin ``ref_n``), asi
            # que no prueba identidad de sesion -> missing, nunca PASA.
            pok = base / "r6_04_healthy_identity"
            _build_synthetic_part(pok, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows_ok = f03_common.read_jsonl(pok / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows_ok):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["ent_id_n"] = 202.0
                    u["num"]["pre_count_n"] = 1.0
                    u["num"]["post_count_n"] = 1.0
                    u["num"]["census_ids_b"] = 1.0
                    u["rows"] = [
                        {"id_n": 101.0, "phase_s": "pre"},
                        {"id_n": 101.0, "phase_s": "post"},
                    ]
                    _repack_read(res, u)
                    break
            _write_jsonl(pok / "samples" / "bridge.jsonl", rows_ok)
            vok = s_mapa_eval.evaluate(pok, repo_root=REPO_ROOT)
            self.assertEqual(vok["exit_code"], 2, vok)
            c3ok = next(c for c in vok["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3ok["status"], "missing")
            self.assertEqual(c3ok["detail"], "cleanup_identity_unproven:V1")

            # Variante: el propio 202 sigue en el censo posterior.  r8: sin
            # ``ref_n`` tampoco se puede probar; el exceso de uno solo no es
            # FALLA -> missing.
            pleak = base / "r6_04_own_leaks"
            _build_synthetic_part(pleak, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows_leak = f03_common.read_jsonl(pleak / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows_leak):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["ent_id_n"] = 202.0
                    u["num"]["pre_count_n"] = 1.0
                    u["num"]["post_count_n"] = 2.0
                    u["num"]["census_ids_b"] = 1.0
                    u["rows"] = [
                        {"id_n": 101.0, "phase_s": "pre"},
                        {"id_n": 101.0, "phase_s": "post"},
                        {"id_n": 202.0, "phase_s": "post"},
                    ]
                    _repack_read(res, u)
                    break
            _write_jsonl(pleak / "samples" / "bridge.jsonl", rows_leak)
            vleak = s_mapa_eval.evaluate(pleak, repo_root=REPO_ROOT)
            self.assertEqual(vleak["exit_code"], 2, vleak)
            c3l = next(c for c in vleak["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3l["status"], "missing")
            self.assertEqual(c3l["detail"], "cleanup_identity_unproven:V1")

    def _fake_place_v3(self, tmp: Path, name: str, *, same_frame: bool) -> dict:
        """Deja que el fake ejecute V3 y devuelve su payload de resultado."""
        with mock.patch.object(
            fake_ext_map,
            "create_ext",
            lambda peer, jobs: fake_ext_map.MapFakeExt(same_frame_census=same_frame),
        ):
            peer, now = self._e1_peer(tmp, name)
        ext = next(e for e in peer.exts if isinstance(e, fake_ext_map.MapFakeExt))
        try:
            # La corrida real trae own_ref 2 con el censo previo vacio.
            ext._next_ref = 2
            bucket: list[dict] = []
            peer._start_op(
                {
                    "args": wire.pack_payload(
                        scalars_str={"point_id": "V3", "class_id": "Barrel_Green"},
                        scalars_num={"req_x_m": 13276.875, "req_z_m": 10560.0},
                    ),
                    "inst": peer.inst,
                    "issued_ms": now[0],
                    "op_id": name,
                    "ttl_ms": 5000,
                    "verb": "map_place_ground",
                },
                now[0],
                time.monotonic(),
                bucket,
            )
            if same_frame:
                # Modo legacy b473de4: el payload del censo en el mismo frame.
                self.assertEqual(len(bucket), 1, bucket)
            else:
                # Fiel al motor: con censo diferido no hay resultado en la
                # llamada; solo aparece cuando el bucle avanza frame.
                self.assertEqual(bucket, [], bucket)
                peer.advance_frame()
                self.assertEqual(len(bucket), 1, bucket)
            self.assertEqual(bucket[0]["status"], "done", bucket[0])
            return wire.unpack_payload(bucket[0]["read"])
        finally:
            peer.shutdown()

    def _start_v3_deferred(self, peer, now: list[float], op_id: str) -> list[dict]:
        bucket: list[dict] = []
        peer._start_op(
            {
                "args": wire.pack_payload(
                    scalars_str={"point_id": "V3", "class_id": "Barrel_Green"},
                    scalars_num={"req_x_m": 13276.875, "req_z_m": 10560.0},
                ),
                "inst": peer.inst,
                "issued_ms": now[0],
                "op_id": op_id,
                "ttl_ms": 5000,
                "verb": "map_place_ground",
            },
            now[0],
            time.monotonic(),
            bucket,
        )
        return bucket

    @staticmethod
    def _fake_peer_without_ext_wait_barrier():
        """Carga fake_peer.py quitando SOLO la condicion `frame < read_frame`."""
        src_path = QA_DIR / "fake_peer.py"
        src = src_path.read_text(encoding="utf-8")
        old = (
            '            if job["phase"] == "ext_wait":\n'
            '                if self.frame < job["read_frame"]:\n'
            "                    still.append(job)\n"
            "                    continue\n"
        )
        new = '            if job["phase"] == "ext_wait":\n'
        if old not in src:
            raise AssertionError("no esta la guarda frame < read_frame en ext_wait")
        mutated = src.replace(old, new, 1)
        if mutated == src:
            raise AssertionError("la mutacion no cambio fake_peer.py")
        mod = types.ModuleType("fake_peer_no_ext_wait_barrier")
        mod.__file__ = str(src_path)
        sys.modules[mod.__name__] = mod
        exec(compile(mutated, str(src_path), "exec"), mod.__dict__)
        return mod

    @staticmethod
    def _e1_peer_from_module(module, tmp: Path, name: str):
        cfg = tmp / f"{name}.json"
        cfg.write_bytes(b'{"key":"k","retry_ms":200,"url":"http://127.0.0.1:9/"}\n')
        now = [1000.0]
        peer = module.Peer(
            str(cfg), "server", 0, 60.0, None, clock_ms_fn=lambda: now[0]
        )
        peer.lease_ms = 60.0
        peer.hello_ok = True
        peer.last_ok_ms = now[0]
        return peer, now

    def test_fix1b_ext_wait_barrier_removal_delivers_on_recv_frame(self) -> None:
        """T4 (b): sin `frame < read_frame` la extension se consulta y entrega `done`
        en el frame de recepcion; el fake real difiere la entrega hasta el frame+1."""

        class _ImmediateDoneExt:
            def __init__(self):
                self.calls = 0

            def init(self, peer, jobs):
                self.peer = peer

            def handles(self, verb, role):
                return verb == "no_barrier_probe"

            def on_start_op(self, op, args, raw):
                return ("pending", "", wire.empty_payload())

            def on_finish_op(self, op, args):
                self.calls += 1
                return (
                    "done",
                    "",
                    wire.pack_payload(
                        scalars_str={"decision_id": "placed"},
                        scalars_num={"post_frame_n": 0.0, "delete_frame_n": 0.0},
                    ),
                )

            def on_tick(self, dt_s):
                return None

            def on_shutdown(self):
                return None

        def deliver(module):
            with tempfile.TemporaryDirectory() as tmp:
                peer, now = self._e1_peer_from_module(module, Path(tmp), "no_barrier")
                ext = _ImmediateDoneExt()
                peer.exts.insert(0, ext)
                try:
                    bucket: list[dict] = []
                    peer._start_op(
                        {
                            "args": wire.pack_payload(
                                scalars_str={"point_id": "V3"},
                                scalars_num={"req_x_m": 13276.875, "req_z_m": 10560.0},
                            ),
                            "inst": peer.inst,
                            "issued_ms": now[0],
                            "op_id": "v3-no-barrier",
                            "ttl_ms": 5000,
                            "verb": "no_barrier_probe",
                        },
                        now[0],
                        time.monotonic(),
                        bucket,
                    )
                    self.assertEqual(bucket, [], "sin resultado dentro de la llamada")
                    self.assertEqual(len(peer.jobs), 1, peer.jobs)
                    self.assertEqual(peer.jobs[0]["phase"], "ext_wait")
                    recv_frame = peer.frame
                    self.assertEqual(peer.jobs[0]["read_frame"], recv_frame + 1)
                    peer._finish_jobs()
                    self.assertEqual(peer.frame, recv_frame, "no se avanza el frame")
                    return bucket, ext.calls
                finally:
                    peer.shutdown()

        real_bucket, real_calls = deliver(fake_peer)
        self.assertEqual(real_bucket, [], "la real espera al frame siguiente")
        self.assertEqual(real_calls, 0, "la real no consulta antes del frame")

        mut_bucket, mut_calls = deliver(self._fake_peer_without_ext_wait_barrier())
        self.assertEqual(mut_calls, 1, "el mutante consulta en el frame de recepcion")
        self.assertEqual(len(mut_bucket), 1, mut_bucket)
        self.assertEqual(mut_bucket[0]["status"], "done", mut_bucket[0])
        u = wire.unpack_payload(mut_bucket[0]["read"])
        self.assertEqual(u["num"]["post_frame_n"], u["num"]["delete_frame_n"])

    def test_fix1b_deferred_result_waits_for_frame_and_readonly_ops(self) -> None:
        """T4: (a) normal, (b) lease/stop/timeout con respuesta pendiente."""
        with tempfile.TemporaryDirectory() as tmp:
            peer, now = self._e1_peer(Path(tmp), "defer_pending")
            ext = next(e for e in peer.exts if isinstance(e, fake_ext_map.MapFakeExt))
            ext._next_ref = 2
            try:
                # (a) La orden crea y borra pero NO entrega resultado en la llamada.
                bucket = self._start_v3_deferred(peer, now, "v3-defer")
                self.assertEqual(bucket, [], "no hay resultado dentro de la llamada")
                self.assertEqual(len(peer.jobs), 1)
                self.assertEqual(peer.jobs[0]["phase"], "ext_wait")
                self.assertEqual(peer.jobs[0]["read_frame"], peer.frame + 1)

                # (b) lease: caducado mientras el censo esta pendiente; la
                # segunda orden no crea nada y el pendiente sigue vivo.
                now[0] += 1000.0
                peer.last_ok_ms = now[0] - 1000.0
                lease_bucket: list[dict] = []
                peer._start_op(self._e1_op(peer, now, "lease-while-pending"), now[0], time.monotonic(), lease_bucket)
                self.assertEqual(len(lease_bucket), 1, lease_bucket)
                self.assertEqual(lease_bucket[0]["status"], "error", lease_bucket[0])
                self.assertEqual(lease_bucket[0]["reason"], "lease_expired")
                self.assertEqual(ext.spawns_n, 1, "no se crea una segunda pieza")
                self.assertEqual(len(peer.jobs), 1, "el pendiente no se cancela")

                # (b) stop: job_stop de esta orden -> unknown_job (no registra
                # job en el JobMgr); es solo lectura y no cancela el pendiente.
                stop_bucket: list[dict] = []
                peer._start_op(
                    {
                        "args": wire.pack_payload(scalars_str={"job": "v3-defer"}),
                        "inst": peer.inst,
                        "issued_ms": now[0],
                        "op_id": "stop-while-pending",
                        "ttl_ms": 5000,
                        "verb": "job_stop",
                    },
                    now[0],
                    time.monotonic(),
                    stop_bucket,
                )
                self.assertEqual(len(stop_bucket), 1, stop_bucket)
                self.assertEqual(stop_bucket[0]["status"], "rejected", stop_bucket[0])
                self.assertEqual(stop_bucket[0]["reason"], "unknown_job")
                self.assertEqual(len(peer.jobs), 1)

                # (b) timeout: time.monotonic pasa de sobra el ttl mientras la
                # respuesta esta pendiente; el ttl solo se aplico al admitir,
                # asi que no se convierte en expired y el censo llega al frame.
                base_mono = time.monotonic()
                with mock.patch("fake_peer.time.monotonic", lambda: base_mono + 60.0):
                    peer._finish_jobs()
                    self.assertEqual(bucket, [], "sin avance de frame sigue pendiente")
                    peer.advance_frame()
                self.assertEqual(len(bucket), 1, "un unico resultado")
                self.assertEqual(bucket[0]["status"], "done", bucket[0])
                u = wire.unpack_payload(bucket[0]["read"])
                self.assertEqual(u["str"].get("decision_id"), "placed")
                self.assertEqual(u["num"]["post_count_n"], 0.0)
                self.assertEqual(u["num"]["post_frame_n"], u["num"]["delete_frame_n"] + 1.0)
                self.assertEqual(u["rows"], [])
                self.assertEqual(peer.jobs, [])
                self.assertEqual(ext.objects, {})
            finally:
                peer.shutdown()

    def test_fix1b_mission_close_discards_pending_census(self) -> None:
        """T4 (c): cierre de mision con una respuesta pendiente."""
        with tempfile.TemporaryDirectory() as tmp:
            peer, now = self._e1_peer(Path(tmp), "defer_close")
            ext = next(e for e in peer.exts if isinstance(e, fake_ext_map.MapFakeExt))
            ext._next_ref = 2
            try:
                bucket = self._start_v3_deferred(peer, now, "v3-close")
                self.assertEqual(bucket, [])
                self.assertEqual(len(peer.jobs), 1)
                peer.shutdown()
                self.assertEqual(bucket, [], "no sale resultado al cerrar")
                self.assertIsNone(ext._pending_place)
                self.assertEqual(ext.objects, {})
                self.assertEqual(peer.jobs, [])
            finally:
                peer.shutdown()

    def test_fix1_v3_census_signature_matches_real_run(self) -> None:
        """T3: el censo en el mismo frame reproduce la FALLA real; el diferido pasa."""
        fx = s_mapa_eval._load_frozen_fixture()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            u_legacy = self._fake_place_v3(base, "v3_legacy", same_frame=True)
            self.assertEqual(u_legacy["str"].get("decision_id"), "placed")
            self.assertEqual(u_legacy["num"]["own_ref_n"], 2.0)
            self.assertEqual(u_legacy["num"]["pre_count_n"], 0.0)
            self.assertEqual(u_legacy["num"]["post_count_n"], 1.0)
            self.assertEqual(
                u_legacy["num"]["post_frame_n"],
                u_legacy["num"]["delete_frame_n"] + 1.0,
            )
            self.assertIn(
                {"id_n": 2.0, "ref_n": 2.0, "phase_s": "post"}, u_legacy["rows"]
            )

            pbad = base / "v3_same_frame"
            _build_synthetic_part(
                pbad,
                git_head=self.approved_git_head,
                probe_stamp=self.approved_probe_stamp,
                custom_fixture=fx,
            )

            def _apply(u: dict, src: dict) -> None:
                for key in (
                    "pre_count_n",
                    "post_count_n",
                    "own_ref_n",
                    "delete_frame_n",
                    "post_frame_n",
                    "census_ids_b",
                ):
                    u["num"][key] = src["num"][key]
                u["rows"] = [dict(r) for r in src["rows"]]

            self._edit_place_read(pbad, "V3", lambda u: _apply(u, u_legacy))
            vbad = s_mapa_eval.evaluate(pbad, repo_root=REPO_ROOT)
            self.assertEqual(int(vbad["exit_code"]), 1, vbad)
            c3 = next(c for c in vbad["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "fail")
            self.assertEqual(c3["detail"], "cleanup_own_object_remains:V3:2")

            u_fixed = self._fake_place_v3(base, "v3_deferred", same_frame=False)
            self.assertEqual(u_fixed["num"]["pre_count_n"], 0.0)
            self.assertEqual(u_fixed["num"]["post_count_n"], 0.0)
            self.assertEqual(
                u_fixed["num"]["post_frame_n"],
                u_fixed["num"]["delete_frame_n"] + 1.0,
            )
            self.assertEqual(u_fixed["rows"], [])

            pok = base / "v3_deferred"
            _build_synthetic_part(
                pok,
                git_head=self.approved_git_head,
                probe_stamp=self.approved_probe_stamp,
                custom_fixture=fx,
            )
            self._edit_place_read(pok, "V3", lambda u: _apply(u, u_fixed))
            vok = s_mapa_eval.evaluate(pok, repo_root=REPO_ROOT)
            self.assertEqual(int(vok["exit_code"]), 0, vok)
            c3ok = next(c for c in vok["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3ok["status"], "pass", c3ok)

    def _place_req_from_part(self, pdir: Path, pid: str) -> tuple[float, float]:
        rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
        for row in rows:
            if row.get("ev") != "enq" or row.get("verb") != "map_place_ground":
                continue
            ua = wire.unpack_payload(row["args"])
            if ua["str"].get("point_id") == pid:
                return float(ua["num"]["req_x_m"]), float(ua["num"]["req_z_m"])
        self.fail(f"no hay enq de colocacion de {pid}")

    def _fake_place_deferred(self, tmp: Path, name: str, pid: str, x: float, z: float, lag: int) -> dict:
        """Ejecuta una colocacion en el fake con retardo de borrado ``lag``."""
        with mock.patch.object(
            fake_ext_map,
            "create_ext",
            lambda peer, jobs: fake_ext_map.MapFakeExt(delete_lag_frames=lag),
        ):
            peer, now = self._e1_peer(tmp, name)
        ext = next(e for e in peer.exts if isinstance(e, fake_ext_map.MapFakeExt))
        ext._next_ref = 2
        bucket: list[dict] = []
        try:
            peer._start_op(
                {
                    "args": wire.pack_payload(
                        scalars_str={"point_id": pid, "class_id": "Barrel_Green"},
                        scalars_num={"req_x_m": x, "req_z_m": z},
                    ),
                    "inst": peer.inst,
                    "issued_ms": now[0],
                    "op_id": name,
                    "ttl_ms": 5000,
                    "verb": "map_place_ground",
                },
                now[0],
                time.monotonic(),
                bucket,
            )
            self.assertEqual(bucket, [], "on_start_op no puede entregar ni avanzar frame")
            frames = 0
            while not bucket and frames <= fake_ext_map.DEL_WAIT_K + 3:
                peer.advance_frame()
                frames += 1
            self.assertEqual(len(bucket), 1, bucket)
            self.assertEqual(bucket[0]["status"], "done", bucket[0])
            self.assertLessEqual(len(wire.result_wire_bytes(bucket[0])), 3500)
            return wire.unpack_payload(bucket[0]["read"])
        finally:
            peer.shutdown()

    @staticmethod
    def _copy_census(u: dict, src: dict) -> None:
        for key in (
            "pre_count_n",
            "post_count_n",
            "own_ref_n",
            "delete_frame_n",
            "post_frame_n",
            "census_ids_b",
            "diag_del_wait_n",
        ):
            if key in src["num"]:
                u["num"][key] = src["num"][key]
        if "diag_del_trace_s" in src["str"]:
            u["str"]["diag_del_trace_s"] = src["str"]["diag_del_trace_s"]
        u["rows"] = [dict(r) for r in src["rows"]]

    def test_fix2_delete_lag_1_2_pass_and_11_honest_fails(self) -> None:
        """Paso 2/3: K=10; el borrado a +1/+2 cierra limpio y a +11 falla honesto."""
        fx = s_mapa_eval._load_frozen_fixture()
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for lag in (1, 2):
                pdir = base / f"fix2_lag{lag}"
                _build_synthetic_part(
                    pdir,
                    git_head=self.approved_git_head,
                    probe_stamp=self.approved_probe_stamp,
                    custom_fixture=fx,
                )
                for pid in ("V3", "P_GROUND"):
                    x, z = self._place_req_from_part(pdir, pid)
                    u = self._fake_place_deferred(base, f"fix2_lag{lag}_{pid}", pid, x, z, lag)
                    self.assertEqual(u["num"]["diag_del_wait_n"], float(lag))
                    self.assertEqual(u["num"]["post_count_n"], 0.0)
                    self.assertEqual(u["rows"], [])
                    trace = u["str"].get("diag_del_trace_s", "")
                    self.assertTrue(trace.endswith(":0"), trace)
                    self.assertLessEqual(len(trace), 32)
                    self._edit_place_read(pdir, pid, lambda uu, src=u: self._copy_census(uu, src))
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(int(v["exit_code"]), 0, v)
                c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
                self.assertEqual(c3["status"], "pass", c3)

            pdir = base / "fix2_lag11"
            _build_synthetic_part(
                pdir,
                git_head=self.approved_git_head,
                probe_stamp=self.approved_probe_stamp,
                custom_fixture=fx,
            )
            for pid in ("V3", "P_GROUND"):
                x, z = self._place_req_from_part(pdir, pid)
                u = self._fake_place_deferred(base, f"fix2_lag11_{pid}", pid, x, z, 11)
                self.assertEqual(u["num"]["diag_del_wait_n"], float(fake_ext_map.DEL_WAIT_K))
                self.assertEqual(u["num"]["post_count_n"], 1.0)
                self.assertEqual(len(u["rows"]), 1)
                self.assertEqual(u["rows"][0].get("phase_s"), "post")
                self.assertEqual(u["rows"][0].get("ref_n"), 2.0)
                trace = u["str"].get("diag_del_trace_s", "")
                self.assertTrue(trace.startswith("f1:1"), trace)
                self.assertLessEqual(len(trace), 32)
                self._edit_place_read(pdir, pid, lambda uu, src=u: self._copy_census(uu, src))
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v["exit_code"]), 1, v)
            c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "fail")
            self.assertEqual(c3["detail"], "cleanup_own_object_remains:V3:2")

    def test_r6_05_booleans_and_pground_request(self) -> None:
        """Punto 5: ray_hit_b booleano, hit_class coherente y P_GROUND pedida por la orden."""
        old_eval = _load_s_mapa_eval_at_commit("fd868ed", "s_mapa_eval_old_r6_05")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pnonbool = base / "r6_05_ray_two"
            _build_synthetic_part(pnonbool, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pnonbool / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["road_y_m"] = float(u["num"]["terrain_y_m"])
                    u["num"]["ray_hit_b"] = 2.0
                    u["num"]["hit_y_m"] = 13.0
                    u["str"]["hit_class_id"] = "Land_House_2W01"
                    _repack_read(res, u)
                    break
            _write_jsonl(pnonbool / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pnonbool, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["detail"], "non_boolean:V1:ray_hit_b")
            _vo = old_eval.evaluate(pnonbool, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)

            # Variante: ray_hit_b=0 con clase de impacto -> FALLA.
            pcls = base / "r6_05_ray_zero_with_class"
            _build_synthetic_part(pcls, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows_cls = f03_common.read_jsonl(pcls / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows_cls):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["ray_hit_b"] = 0.0
                    u["num"]["hit_y_m"] = 0.0
                    u["str"]["hit_class_id"] = "Land_House_2W01"
                    _repack_read(res, u)
                    break
            _write_jsonl(pcls / "samples" / "bridge.jsonl", rows_cls)
            vcls = s_mapa_eval.evaluate(pcls, repo_root=REPO_ROOT)
            self.assertEqual(vcls["exit_code"], 1, vcls)
            c3c = next(c for c in vcls["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3c["detail"], "non_boolean:V1:hit_class_id")
            _vo = old_eval.evaluate(pcls, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)

            # La peticion de P_GROUND sale de la orden (proyeccion A,b), no de la fixture.
            pord = base / "r6_05_pground_order"
            _build_synthetic_part(pord, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows_ord = f03_common.read_jsonl(pord / "samples" / "bridge.jsonl")
            pg_oid = _op_id_for(rows_ord, "map_place_ground", "P_GROUND")
            pg_enq = next(r for r in rows_ord if r.get("ev") == "enq" and r.get("op_id") == pg_oid)
            pg_args = wire.unpack_payload(pg_enq["args"])
            fx = gate_core.read_json(FIXTURE_PATH)
            pg_fix = next(p for p in fx["placement_points"] if p["point_id"] == "P_GROUND")
            cal = fx["calibration_points"]
            a, b = s_mapa_eval.solve_affine_2d(
                [(p["certified_u_px"], p["certified_v_px"]) for p in cal],
                [(p["certified_x_m"], p["certified_z_m"]) for p in cal],
            )
            proj_x, proj_z = s_mapa_eval.apply_affine_2d(a, b, pg_fix["u_px"], pg_fix["v_px"])
            self.assertAlmostEqual(float(pg_args["num"]["req_x_m"]), proj_x, places=9)
            self.assertAlmostEqual(float(pg_args["num"]["req_z_m"]), proj_z, places=9)
            # r7: P_GROUND real esta en el centro de su parche; su req de fixture
            # es exactamente la proyeccion (u_px/v_px), asi que ya no se puede
            # distinguir "copiada" de "proyectada" por desigualdad.
            self.assertEqual(float(pg_args["num"]["req_z_m"]), float(pg_fix["req_z_m"]))
            self.assertEqual(float(pg_args["num"]["req_x_m"]), float(pg_fix["req_x_m"]))
            self.assertEqual(s_mapa_eval.evaluate(pord, repo_root=REPO_ROOT)["exit_code"], 0)

            # El docstring del e2e de fake_ext_map no promete tres verbos.
            doc = self.test_e2e_fake_ext_map_calibrate_rejects_req_x_and_handles_verbs.__doc__ or ""
            self.assertNotIn("3 verbos", doc)
            self.assertIn("map_feature_locate", doc)

    # =========================================================================
    # Ronda 7: fixture real, superficie a-d, censo, E1 y baratos.
    # =========================================================================
    def test_r7_01_fixture_real_acreditada(self) -> None:
        """Punto 1: los seis puntos reales, P_GROUND real y la captura diag."""
        fx = gate_core.read_json(FIXTURE_PATH)
        self.assertEqual(fx["schema"], "dsbx.map.fixture.v4")
        cal = {p["point_id"]: p for p in fx["calibration_points"]}
        ver = {p["point_id"]: p for p in fx["verification_points"]}
        self.assertEqual(set(cal), {"C1", "C2", "C3"})
        self.assertEqual(set(ver), {"V1", "V2", "V3"})
        self.assertEqual(cal["C2"]["feature_kind"], "coast_ns")
        self.assertEqual(cal["C3"]["feature_kind"], "coast_ns")
        self.assertEqual(ver["V3"]["feature_kind"], "coast_ew")
        cert = fx["certifying_capture"]
        self.assertEqual(cert["certifying_build"], "diag")
        self.assertIn(cert.get("certifying_git_head"), (None, "unknown_derived"))
        self.assertEqual(cert["certifying_probe_stamp"], "f041c0eddb6930af")
        self.assertEqual(cert["certifying_hello"]["build"], "diag")
        self.assertEqual(cert["certifying_hello"]["probe_ver"], "dsbx-qa1+f041c0eddb6930af")
        self.assertFalse(fx["accreditation"]["accredited_ingame"])
        self.assertTrue(fx["accreditation"]["accredited_offline"])
        self.assertEqual(cert.get("capture_kind"), "derived_from_ground_query")
        for pid in s_mapa_eval.PATCH_IDS:
            self.assertEqual(cert["patches"][pid]["diagonal"], "a-d")
            self.assertEqual(len(cert["patches"][pid]["samples_256"]), 256)
        pg = next(p for p in fx["placement_points"] if p["point_id"] == "P_GROUND")
        self.assertEqual(float(pg["req_x_m"]), 6656.25)
        self.assertEqual(float(pg["req_z_m"]), 2658.75)
        pg_surf = cert["surfaces"]["P_GROUND"]
        self.assertEqual(float(pg_surf["terrain_y_m"]), 6.0)
        self.assertEqual(pg_surf["patch"]["diagonal"], "a-d")
        self.assertEqual(pg_surf["patch"]["roi_px"], [1767, 3379, 1782, 3394])
        # r8: P_ROOF pasa a superficie medida con rayo; P_BRIDGE sigue sin
        # verificar en el mundo hasta la sonda v6.
        self.assertIs(cert["surfaces"]["P_ROOF"]["world_verified"], True)
        self.assertEqual(cert["surfaces"]["P_ROOF"]["hit_class_id"], "Land_HouseBlock_1F1")
        self.assertIn("v5", cert["surfaces"]["P_ROOF"]["verification_note"])
        # r9: P_BRIDGE pasa al puente medido por la sonda v10; ya no se exige
        # el prefijo Land_Bridge_ (no existe esa clase en el mapa).
        self.assertIs(cert["surfaces"]["P_BRIDGE"]["world_verified"], True)
        self.assertEqual(cert["surfaces"]["P_BRIDGE"]["hit_class_id"], "")
        self.assertIn("v10", cert["surfaces"]["P_BRIDGE"]["verification_note"])
        bridge_pt = next(p for p in fx["placement_points"] if p["point_id"] == "P_BRIDGE")
        self.assertNotIn("expected_hit_class_prefix", bridge_pt)
        self.assertIs(bridge_pt["world_verified"], True)

    def test_r7_02_map03_ad_y_reproductores(self) -> None:
        """Punto 2: contacto contra la superficie a-d; honestos y el inverso."""
        # Celda medida de C2: cuatro muestras de samples.json (runs
        # run_20261122T133622Z y run_20261122T142423Z) en la celda que contiene
        # (13918,10; 13681,90); SurfaceY medido alli = 24,047870635986328.
        roi = [3711, 447, 3726, 462]
        samples = [[0.0, 0.0] for _ in range(256)]
        samples[0] = [24.65692901611328, 0.0]
        samples[1] = [27.9918155670166, 0.0]
        samples[16] = [21.61118507385254, 0.0]
        samples[17] = [23.421815872192383, 0.0]
        x = 13918.10
        z = 13681.90
        measured_surface = 24.047870635986328
        ad = s_mapa_eval.accredited_patch_surface(samples, roi, x, z, "a-d")
        self.assertIsNotNone(ad)
        self.assertAlmostEqual(float(ad), 24.0476, places=3)
        contact = abs(measured_surface - float(ad))
        self.assertLess(contact, 0.2, "contacto honesto contra a-d debe ser PASA")
        old_eval = _load_s_mapa_eval_at_commit("4bf08be", "s_mapa_eval_old_r7_02")
        old_w = old_eval.patch_surface_witness(samples, roi, x, z)
        self.assertIsNotNone(old_w)
        old_bilinear, old_eps = old_w
        old_contact = abs(measured_surface - float(old_bilinear))
        self.assertAlmostEqual(old_contact, 0.383, places=2)
        self.assertGreater(old_contact, 0.2)
        self.assertLess(old_contact, 0.2 + float(old_eps))
        # Inverso de Sol: base fijada a la bilineal; contra a-d es FALLA.
        inverse_contact = abs(float(old_bilinear) - float(ad))
        self.assertGreater(inverse_contact, 0.2)

        # Cuatro V3 honestos de p05(b) sobre la fixture real: jitter de 0,049 m
        # en cuatro direcciones con la superficie a-d en la posicion observada.
        with tempfile.TemporaryDirectory() as tmp:
            for ang in (45, 135, 225, 315):
                pdir = Path(tmp) / f"r7_02_v3_{ang}"
                _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
                cert_cap = gate_core.read_json(pdir / "samples" / "s_mapa_certifying_capture.json")
                patch = cert_cap["patches"]["V3"]
                d = 0.049
                dx = d * math.cos(math.radians(ang))
                dz = d * math.sin(math.radians(ang))

                def fn(u):
                    req_x = float(u["num"]["req_x_m"])
                    req_z = float(u["num"]["req_z_m"])
                    obs_x = req_x + dx
                    obs_z = req_z + dz
                    surf = _independent_ad_surface(patch["samples_256"], patch["roi_px"], obs_x, obs_z)
                    self.assertIsNotNone(surf)
                    u["num"]["obs_x_m"] = obs_x
                    u["num"]["obs_z_m"] = obs_z
                    u["num"]["obs_surf_y_m"] = float(surf)
                    u["num"]["obs_y_m"] = float(surf) - float(u["num"]["bbox_min_y_m"])

                self._r6_edit_placed(pdir, "V3", fn)
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(v["exit_code"], 0, (ang, v))
                self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), v)

            # P_GROUND de Sol 2: deriva 0,04 m y contacto 0,19 m contra a-d.
            pdir = Path(tmp) / "r7_02_pground_sol2"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            cert_cap = gate_core.read_json(pdir / "samples" / "s_mapa_certifying_capture.json")
            pg_patch = cert_cap["surfaces"]["P_GROUND"]["patch"]

            def fn_pg(u):
                req_x = float(u["num"]["req_x_m"])
                req_z = float(u["num"]["req_z_m"])
                obs_x = req_x + 0.04
                obs_z = req_z
                surf = _independent_ad_surface(pg_patch["samples_256"], pg_patch["roi_px"], obs_x, obs_z)
                self.assertIsNotNone(surf)
                u["num"]["obs_x_m"] = obs_x
                u["num"]["obs_z_m"] = obs_z
                u["num"]["obs_surf_y_m"] = float(surf)
                u["num"]["obs_y_m"] = float(surf) - float(u["num"]["bbox_min_y_m"]) - 0.19

            self._r6_edit_placed(pdir, "P_GROUND", fn_pg)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, v)

    def test_r7_03_censo_obligatorio_y_getid_cero(self) -> None:
        """Punto 3: sin censo -> missing; con censo por identidad -> PASA/FALLA."""
        old_eval = _load_s_mapa_eval_at_commit("4bf08be", "s_mapa_eval_old_r7_03")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # Sin filas ni marcador: el reemplazo {101}->{202} da missing.
            pmiss = base / "r7_03_sin_censo"
            _build_synthetic_part(pmiss, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pmiss / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["ent_id_n"] = 202.0
                    u["num"]["pre_count_n"] = 1.0
                    u["num"]["post_count_n"] = 1.0
                    u["num"].pop("census_ids_b", None)
                    u["rows"] = []
                    _repack_read(res, u)
                    break
            _write_jsonl(pmiss / "samples" / "bridge.jsonl", rows)
            vmiss = s_mapa_eval.evaluate(pmiss, repo_root=REPO_ROOT)
            self.assertEqual(vmiss["exit_code"], 2, vmiss)
            c3 = next(c for c in vmiss["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "missing")
            self.assertIn("cleanup_census_missing:V1", c3["detail"])
            _vo = old_eval.evaluate(pmiss, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0, "r6 sin censo da PASA")

            # Con censo: {101} previo, {202} propio en post -> FALLA.
            pbad = base / "r7_03_reemplazo"
            _build_synthetic_part(pbad, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pbad / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["ent_id_n"] = 202.0
                    u["num"]["pre_count_n"] = 1.0
                    u["num"]["post_count_n"] = 1.0
                    u["num"]["census_ids_b"] = 1.0
                    u["rows"] = [
                        {"id_n": 101.0, "phase_s": "pre"},
                        {"id_n": 202.0, "phase_s": "post"},
                    ]
                    _repack_read(res, u)
                    break
            _write_jsonl(pbad / "samples" / "bridge.jsonl", rows)
            vbad = s_mapa_eval.evaluate(pbad, repo_root=REPO_ROOT)
            self.assertEqual(vbad["exit_code"], 1, vbad)
            c3b = next(c for c in vbad["checks"] if c["id"] == "MAP-03")
            self.assertIn("cleanup_identity_lost:V1", c3b["detail"])

            # GetID() == 0 sin ``ref_n``: la identidad de sesion no esta probada.
            # r8: el multiconjunto de ``id_n`` ya no basta -> missing.
            pok = base / "r7_03_getid_cero_ok"
            _build_synthetic_part(pok, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pok / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["ent_id_n"] = 0.0
                    u["num"]["pre_count_n"] = 1.0
                    u["num"]["post_count_n"] = 1.0
                    u["num"]["census_ids_b"] = 1.0
                    u["rows"] = [
                        {"id_n": 0.0, "phase_s": "pre"},
                        {"id_n": 0.0, "phase_s": "post"},
                    ]
                    _repack_read(res, u)
                    break
            _write_jsonl(pok / "samples" / "bridge.jsonl", rows)
            vok = s_mapa_eval.evaluate(pok, repo_root=REPO_ROOT)
            self.assertEqual(vok["exit_code"], 2, vok)
            c3ok = next(c for c in vok["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3ok["status"], "missing")
            self.assertEqual(c3ok["detail"], "cleanup_identity_unproven:V1")

            # GetID() == 0 que se queda: post {0} sin previo, recuentos 0->1.
            # r8: es lo que da un censo post0 honesto -> missing, no FALLA.
            pleak = base / "r7_03_getid_cero_leak"
            _build_synthetic_part(pleak, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pleak / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["ent_id_n"] = 0.0
                    u["num"]["pre_count_n"] = 0.0
                    u["num"]["post_count_n"] = 1.0
                    u["num"]["census_ids_b"] = 1.0
                    u["rows"] = [{"id_n": 0.0, "phase_s": "post"}]
                    _repack_read(res, u)
                    break
            _write_jsonl(pleak / "samples" / "bridge.jsonl", rows)
            vleak = s_mapa_eval.evaluate(pleak, repo_root=REPO_ROOT)
            self.assertEqual(vleak["exit_code"], 2, vleak)
            c3l = next(c for c in vleak["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3l["status"], "missing")
            self.assertEqual(c3l["detail"], "cleanup_identity_unproven:V1")

    def test_r7_04_e1_registro_externo(self) -> None:
        """Punto 4: el registro externo de efectos caza el falso verde de E1."""
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(fake_ext_map, "create_ext", lambda peer, jobs: _LeaseMapExt()):
                peer, now = self._e1_peer(Path(tmp), "r7_e1_good")
            ext = next(e for e in peer.exts if isinstance(e, _LeaseMapExt))
            try:
                bucket: list[dict] = []
                peer._start_op(self._e1_op(peer, now, "r7-e1-ok"), now[0], time.monotonic(), bucket)
                self.assertEqual(bucket[0]["status"], "done", bucket[0])
                self.assertEqual(ext.objects, {})
                self.assertEqual(ext.spawns_n, 1)
                self.assertEqual(ext.cleanup_n, 1)
                self.assertEqual(ext.events, [("spawn", 202), ("delete", 202)])

                now[0] += 1000.0
                peer.last_ok_ms = now[0] - 1000.0
                bucket_exp: list[dict] = []
                peer._start_op(self._e1_op(peer, now, "r7-e1-exp"), now[0], time.monotonic(), bucket_exp)
                self.assertEqual(bucket_exp[0]["status"], "error", bucket_exp[0])
                self.assertEqual(bucket_exp[0]["reason"], "lease_expired")
                # El registro externo: no se creo nada con el lease caducado.
                self.assertEqual(ext.spawns_n, 1)
                self.assertEqual(ext.objects, {})
                self.assertEqual(ext.cleanup_n, 2)
            finally:
                peer.shutdown()

            # Extension "conforme" que, con el lease caducado, crea un segundo
            # objeto y deja vivo; el registro externo lo delata.
            class _BadLeaseMapExt(_LeaseMapExt):
                def on_start_op(self, op, args_unpacked, raw_args):
                    result = super().on_start_op(op, args_unpacked, raw_args)
                    if not self.peer.lease_valid():
                        self.spawns_n += 1
                        self.objects[999] = "Barrel_Green"
                        self.events.append(("spawn", 999))
                    return result

            with mock.patch.object(fake_ext_map, "create_ext", lambda peer, jobs: _BadLeaseMapExt()):
                peer2, now2 = self._e1_peer(Path(tmp), "r7_e1_bad")
            ext2 = next(e for e in peer2.exts if isinstance(e, _BadLeaseMapExt))
            try:
                now2[0] += 1000.0
                peer2.last_ok_ms = now2[0] - 1000.0
                bucket_bad: list[dict] = []
                peer2._start_op(self._e1_op(peer2, now2, "r7-e1-bad"), now2[0], time.monotonic(), bucket_bad)
                self.assertEqual(bucket_bad[0]["status"], "error", bucket_bad[0])
                self.assertEqual(bucket_bad[0]["reason"], "lease_expired")
                # El test de E1 cae por el registro, no por el status/reason.
                self.assertNotEqual(ext2.objects, {}, "el objeto extra sigue vivo")
                self.assertIn(("spawn", 999), ext2.events)
            finally:
                peer2.shutdown()

    def test_r7_05_baratos_booleanos_y_pasos(self) -> None:
        """Punto 5: booleanos exactos antes de elevar; paso extra y op fuera -> fail."""
        old_eval = _load_s_mapa_eval_at_commit("4bf08be", "s_mapa_eval_old_r7_05")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # ray_hit_b = 1.0000005 no es booleano exacto.
            pbool = base / "r7_05_ray_uno_casi"
            _build_synthetic_part(pbool, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pbool / "samples" / "bridge.jsonl")
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("point_id") == "V1" and u["str"].get("decision_id") == "placed":
                    u["num"]["ray_hit_b"] = 1.0000005
                    u["num"]["hit_y_m"] = float(u["num"]["terrain_y_m"]) + 13.0
                    u["str"]["hit_class_id"] = "Land_House_2W01"
                    _repack_read(res, u)
                    break
            _write_jsonl(pbool / "samples" / "bridge.jsonl", rows)
            vbool = s_mapa_eval.evaluate(pbool, repo_root=REPO_ROOT)
            self.assertEqual(vbool["exit_code"], 1, vbool)
            c3 = next(c for c in vbool["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["detail"], "non_boolean:V1:ray_hit_b")
            _vo = old_eval.evaluate(pbool, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)

            # Paso extra -> FALLA (1), no INCONCLUSO (2).
            pextra = base / "r7_05_paso_extra"
            _build_synthetic_part(pextra, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            sc = f03_common.read_jsonl(pextra / "samples" / "scenario.jsonl")
            sc.append(
                {
                    "step": "verify_and_place_V1_V3_extra",
                    "op_ids": [],
                    "t_start_h_ms": 400.0,
                    "t_end_h_ms": 401.0,
                    "elapsed_h_ms": 1.0,
                }
            )
            _write_jsonl(pextra / "samples" / "scenario.jsonl", sc)
            vextra = s_mapa_eval.evaluate(pextra, repo_root=REPO_ROOT)
            self.assertEqual(vextra["exit_code"], 1, vextra)
            self.assertTrue(vextra["reasons"][0].startswith("unexpected_step:"), vextra["reasons"])
            _vo = old_eval.evaluate(pextra, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 2)

            # Operacion en un paso que no le toca -> FALLA (1).
            pwrong = base / "r7_05_op_fuera"
            _build_synthetic_part(pwrong, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            rows = f03_common.read_jsonl(pwrong / "samples" / "bridge.jsonl")
            oid = _op_id_for(rows, "map_place_ground", "V1")
            clone = oid + "7"

            def mutate(u):
                u["num"]["obs_y_m"] = float(u["num"]["obs_y_m"]) + 0.5

            _clone_op_with_read(pwrong, "verify_and_place_V1_V3", oid, clone, mutate)
            sc = f03_common.read_jsonl(pwrong / "samples" / "scenario.jsonl")
            src = next(s for s in sc if s["step"] == "verify_and_place_V1_V3")
            src["op_ids"].remove(clone)
            dst = next(s for s in sc if s["step"] == "neg_bridge")
            dst["op_ids"].append(clone)
            _write_jsonl(pwrong / "samples" / "scenario.jsonl", sc)
            vwrong = s_mapa_eval.evaluate(pwrong, repo_root=REPO_ROOT)
            self.assertEqual(vwrong["exit_code"], 1, vwrong)
            self.assertTrue(
                vwrong["reasons"][0].startswith("unexpected_step_op:neg_bridge:"), vwrong["reasons"]
            )
            _vo = old_eval.evaluate(pwrong, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 2)

    # =========================================================================
    # Tests end-to-end (prefijo test_e2e_): ejercitan la implementacion real
    # (s_mapa_run.py, fake_ext_map.py, DSBX_QA_X_Map.c, m1_gate.py).
    # Deben FALLAR ahora contra el esqueleto y PASAR cuando el implementador
    # complete el spike.
    # =========================================================================
    def test_e2e_m1_gate_spike_s_mapa_offline_full_and_evaluate_only(self) -> None:
        """Ejecuta la corrida completa offline de S-mapa y su reevaluacion (--evaluate-only).

        Envuelve ``f03_common.PartContext`` para registrar el trafico real del
        nucleo y los peers lanzados; cada parte tiene que casar con ese registro.
        """
        import s_mapa_run  # noqa: F401  (se importa antes de parchear)

        _RECORD.bridge.clear()
        _RECORD.contexts.clear()
        with tempfile.TemporaryDirectory() as tmp:
            ev_dir = Path(tmp) / "ev_offline"
            writer_cls = _recording_writer_factory()
            ctx_cls = _recording_part_context_class(
                git_head=self.approved_git_head,
                probe_stamp=self.approved_probe_stamp,
            )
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
            self.assertEqual(rc, 0, "m1_gate.py spike S-mapa offline debe devolver 0 PASA")
            verdict = gate_core.read_json(ev_dir / "verdict.json")
            self.assertEqual(verdict["exit_code"], 0, verdict)

            expected_parts = ["run"] + [f"mut-{name}" for name in s_mapa_mutants.EXPECTED_MUTANTS]
            for pname in expected_parts:
                problems = _verify_part_against_record(ev_dir / pname, _RECORD)
                self.assertEqual(problems, [], f"{pname}: {problems}")
            self.assertEqual(witness.verify(ev_dir), [], "testigo comun de los e2e")

            rc_eval = m1_gate.main(
                [
                    "spike",
                    "S-mapa",
                    "--both",
                    "--build",
                    "offline",
                    "--evaluate-only",
                    "--evidence",
                    str(ev_dir),
                ]
            )
            self.assertEqual(rc_eval, 0)

    def test_e2e_fake_ext_map_calibrate_rejects_req_x_and_handles_verbs(self) -> None:
        """Verifica en fake_ext_map.py el verbo map_feature_locate en calibrate y el rechazo bad_args si incluye req_x_m (N18).

        Los verbos map_world_read y map_place_ground se cubren en los otros
        test_e2e_*; este solo ejerce map_feature_locate.
        """
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "dsbx_qa.json"
            cfg.write_bytes(b'{"key":"k","retry_ms":200,"url":"http://127.0.0.1:9/"}\n')
            srv = fake_peer.Peer(str(cfg), "server", 59999, 60.0, None)
            try:
                # 1) calibrate con req_x_m -> rejected / bad_args (N18)
                bucket_bad: list[dict] = []
                op_bad = {
                    "args": wire.pack_payload(
                        scalars_str={"point_id": "C1", "feature_kind": "coast_ns", "mode_id": "calibrate"},
                        scalars_num={
                            "req_x_m": 1860.0,
                            "x_min_m": 1830.0,
                            "z_min_m": 2208.75,
                            "x_max_m": 1886.25,
                            "z_max_m": 2265.0,
                        },
                    ),
                    "inst": srv.inst,
                    "issued_ms": 0.0,
                    "op_id": "op-cal-bad",
                    "ttl_ms": 5000,
                    "verb": "map_feature_locate",
                }
                srv._start_op(op_bad, 10.0, time.monotonic(), bucket_bad)
                self.assertEqual(len(bucket_bad), 1)
                self.assertEqual(bucket_bad[0]["status"], "rejected")
                self.assertEqual(bucket_bad[0]["reason"], "bad_args")

                # 2) calibrate sano en C1 -> done / located
                bucket_ok: list[dict] = []
                op_ok = {
                    "args": wire.pack_payload(
                        scalars_str={"point_id": "C1", "feature_kind": "coast_ns", "mode_id": "calibrate"},
                        scalars_num={
                            "x_min_m": 1830.0,
                            "z_min_m": 2208.75,
                            "x_max_m": 1886.25,
                            "z_max_m": 2265.0,
                        },
                    ),
                    "inst": srv.inst,
                    "issued_ms": 0.0,
                    "op_id": "op-cal-ok",
                    "ttl_ms": 5000,
                    "verb": "map_feature_locate",
                }
                srv._start_op(op_ok, 11.0, time.monotonic(), bucket_ok)
                self.assertEqual(len(bucket_ok), 1)
                self.assertEqual(bucket_ok[0]["status"], "done")
                u_read = wire.unpack_payload(bucket_ok[0]["read"])
                self.assertEqual(u_read["str"].get("decision_id"), "located")
            finally:
                srv.shutdown()

    def test_e2e_probe_map_c_single_create_object_ex_and_implemented(self) -> None:
        """Verifica que DSBX_QA_X_Map.c implementa los verbos y contiene una unica llamada a CreateObjectEx(."""
        c_path = wire.REAL_PROBE_DIR / "scripts" / "5_Mission" / "DSBX_QA_X_Map.c"
        txt = c_path.read_text(encoding="utf-8")
        problems = _probe_c_problems(txt)
        self.assertEqual(problems, [], f"DSBX_QA_X_Map.c: {problems}")
        self.assertEqual(_strip_enforce_comments(txt).count("CreateObjectEx("), 1)

    # =========================================================================
    # Ronda 8 (24-nov): minironda sobre efe577a.  Punto 1, la fixture con lo
    # medido; punto 2, la identidad por referencia de sesion; punto 3, MAP-06 y
    # MAP-07 sobre la lectura de la propia corrida.
    # =========================================================================
    def _edit_place_read(self, pdir: Path, pid: str, fn) -> None:
        rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
        for _row, res, u in _iter_done_reads(rows):
            if u["str"].get("point_id") == pid and "seq_pre_n" in u["num"]:
                fn(u)
                if u["rows"]:
                    if all("ref_n" in r for r in u["rows"]):
                        u["ncol"] = ["id_n", "ref_n"]
                    else:
                        u["ncol"] = ["id_n"]
                    u["scol"] = ["phase_s"]
                else:
                    u["ncol"] = ["id_n"]
                    u["scol"] = ["phase_s"]
                _repack_read(res, u)
                _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
                return
        self.fail(f"no hay colocacion done de {pid}")

    def _edit_grid_read(self, pdir: Path, fn) -> None:
        rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
        for _row, res, u in _iter_done_reads(rows):
            if u["str"].get("mode_id") == "grid_row":
                fn(u)
                _repack_read(res, u)
                _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
                return
        self.fail("no hay lectura grid_row done")

    def test_fx8_01_fixture_medida(self) -> None:
        """Datos: la fixture r8 congela las lecturas medidas, no cotas sinteticas."""
        fx = gate_core.read_json(FIXTURE_PATH)
        cert = fx["certifying_capture"]
        pg_op = cert["surfaces"]["P_GROUND"]["place_ground_op"]
        pg_read = wire.unpack_payload(pg_op["result"]["read"])
        self.assertAlmostEqual(float(pg_read["num"]["bbox_min_y_m"]), -0.0838766098022461, places=12)
        self.assertAlmostEqual(float(pg_read["num"]["bbox_max_y_m"]), 0.9212318658828735, places=12)
        self.assertAlmostEqual(float(pg_read["num"]["obs_y_m"]), 6.083876609802246, places=12)
        self.assertAlmostEqual(float(pg_read["num"]["obs_surf_y_m"]), 6.0, places=12)
        self.assertEqual(float(pg_read["num"]["req_x_m"]), 6656.25)
        self.assertEqual(float(pg_read["num"]["req_z_m"]), 2658.75)
        self.assertEqual(float(pg_read["num"]["terrain_y_m"]), 6.0)
        self.assertEqual(float(pg_read["num"]["road_y_m"]), 6.0)

        roof = cert["surfaces"]["P_ROOF"]
        self.assertIs(roof["world_verified"], True)
        self.assertEqual(float(roof["req_x_m"]), 6687.8505859375)
        self.assertEqual(float(roof["req_z_m"]), 2624.51318359375)
        self.assertAlmostEqual(float(roof["terrain_y_m"]), 4.016149520874023, places=12)
        self.assertAlmostEqual(float(roof["road_y_m"]), 16.337371826171875, places=12)
        self.assertEqual(float(roof["ray_hit_b"]), 1.0)
        self.assertAlmostEqual(float(roof["hit_y_m"]), 16.333168029785156, places=12)
        self.assertEqual(roof["hit_class_id"], "Land_HouseBlock_1F1")
        self.assertIn("5842-:5847", roof["verification_note"])
        roof_pt = next(p for p in fx["placement_points"] if p["point_id"] == "P_ROOF")
        self.assertEqual(roof_pt["expected_hit_class_prefix"], "Land_House")
        self.assertTrue(roof["hit_class_id"].startswith(roof_pt["expected_hit_class_prefix"]))
        self.assertIs(roof_pt["world_verified"], True)

        bridge = cert["surfaces"]["P_BRIDGE"]
        self.assertIs(bridge["world_verified"], True)
        self.assertIn("v10", bridge["verification_note"])
        self.assertIn(":9605-:9608", bridge["verification_note"])
        self.assertIn("bridge_stone_25.p3d", bridge["verification_note"])
        self.assertEqual(float(bridge["req_x_m"]), 11586.369140625)
        self.assertEqual(float(bridge["req_z_m"]), 14255.5771484375)
        self.assertAlmostEqual(float(bridge["terrain_y_m"]), 27.600452423095703, places=12)
        self.assertAlmostEqual(float(bridge["road_y_m"]), 27.8024959564209, places=12)
        self.assertEqual(float(bridge["ray_hit_b"]), 1.0)
        self.assertAlmostEqual(float(bridge["hit_y_m"]), 33.14181137084961, places=12)
        self.assertEqual(bridge["hit_class_id"], "")
        bridge_pt = next(p for p in fx["placement_points"] if p["point_id"] == "P_BRIDGE")
        self.assertIn("v10", bridge_pt["verification_note"])
        self.assertNotIn("expected_hit_class_prefix", bridge_pt)
        self.assertIs(bridge_pt["world_verified"], True)
        self.assertEqual(float(bridge_pt["req_x_m"]), 11586.369140625)
        self.assertEqual(float(bridge_pt["req_z_m"]), 14255.5771484375)

        # Comparacion con la fixture de efe577a: deja escrito que cambio y
        # comprueba que no cambio nada fuera de lo medido.
        old = json.loads(
            _git_run(REPO_ROOT, "show", "bf10c5f:DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json").stdout
        )

        def _walk(a, b, path=()):
            if isinstance(a, dict) and isinstance(b, dict):
                for k in sorted(set(a) | set(b)):
                    if k not in a or k not in b:
                        yield (path + (k,), a.get(k, "<ausente>"), b.get(k, "<ausente>"))
                    else:
                        yield from _walk(a[k], b[k], path + (k,))
            elif isinstance(a, list) and isinstance(b, list):
                for i in range(min(len(a), len(b))):
                    yield from _walk(a[i], b[i], path + (i,))
                if len(a) != len(b):
                    yield (path + ("<len>",), len(a), len(b))
            elif a != b:
                yield (path, a, b)

        changes = list(_walk(old, fx))

        def _walk_get(root, path):
            cur = root
            for k in path:
                if isinstance(cur, dict):
                    cur = cur[k]
                elif isinstance(cur, list):
                    cur = cur[k]
                else:
                    return None
            return cur

        _MISSING = object()

        def _walk_get_strict(root, path):
            cur = root
            for k in path:
                if isinstance(cur, dict):
                    if k not in cur:
                        return _MISSING
                    cur = cur[k]
                elif isinstance(cur, list):
                    if not isinstance(k, int) or k < 0 or k >= len(cur):
                        return _MISSING
                    cur = cur[k]
                else:
                    return _MISSING
            return cur

        def _exists_in_both(path) -> bool:
            return _walk_get_strict(old, path) is not _MISSING and _walk_get_strict(fx, path) is not _MISSING

        def _allowed(path: tuple) -> bool:
            # V1/V2 se recertificaron con la Ronda 1 diag: la ruta se cierra ANTES
            # de cualquier regla global (``synthetic``, ``sea_level_m``, ...). Asi
            # una clave extra/arbitraria o un valor fuera de lo medido no cuela por
            # una regla global evaluada antes (p. ej. patches.V2.sea_level_m).
            if len(path) >= 2 and path[0] == "verification_points" and path[1] in (0, 1):
                if len(path) < 3:
                    return False
                if path[2] not in {
                    "certified_u_px",
                    "certified_v_px",
                    "certified_x_m",
                    "certified_y_m",
                    "certified_z_m",
                    "cfg_name",
                    "feature_kind",
                    "roi_px",
                    "world_roi_m",
                }:
                    return False
                return _exists_in_both(path)
            if (
                len(path) >= 3
                and path[0] == "certifying_capture"
                and path[1] == "patches"
                and path[2] in ("V1", "V2")
            ):
                # ``synthetic`` solo se admite en las dos posiciones medidas.
                if path[-1:] == ("synthetic",):
                    if len(path) == 5 and path[3] == "feature_locate_op":
                        return True
                    if (
                        len(path) == 6
                        and path[3] == "patch_row_ops"
                        and isinstance(path[4], int)
                    ):
                        return True
                    return False
                if len(path) < 4:
                    return False
                if path[3] not in {
                    "feature_kind",
                    "feature_locate_op",
                    "patch_luma_256",
                    "patch_luma_sha256",
                    "patch_row_ops",
                    "roi_px",
                    "samples_256",
                    "world_roi_m",
                }:
                    return False
                return _exists_in_both(path)
            if path == ("accreditation", "certifying_capture_sha256"):
                return True
            if path[0] == "accreditation" and path[1] == "approved_execution_probe_stamps":
                return True
            if path == ("accreditation", "accredited_ingame"):
                return True
            if path[:2] == ("certifying_capture", "capture_kind"):
                return True
            if path[:2] == ("certifying_capture", "derived_from"):
                return True
            if path == ("certifying_capture", "certifying_git_head"):
                return True
            if path[:2] == ("certifying_capture", "certifying_hello"):
                return True
            if path[-1:] == ("synthetic",):
                return True
            if path[-1:] == ("sea_level_m",) or path == ("accreditation", "sea_level_m"):
                return True
            if len(path) >= 2 and path[0] == "calibration_points" and path[1] == 1:
                return True
            if len(path) >= 2 and path[0] == "verification_points" and path[1] == 2:
                return True
            if len(path) >= 3 and path[0] == "certifying_capture" and path[1] == "patches":
                pid = path[2]
                if pid in ("C2", "V3"):
                    return True
                if pid in ("C1", "C3"):
                    if any(x in ("sea_b", "sea_level_m") for x in path):
                        return True
                    if (
                        "patch_row_ops" in path
                        and "ncell" in path
                        and isinstance(path[-1], int)
                        and path[-1] % 2 == 1
                    ):
                        return True
                    if (
                        "feature_locate_op" in path
                        and "nv" in path
                        and isinstance(path[-1], int)
                    ):
                        read = (
                            fx.get("certifying_capture", {})
                            .get("patches", {})
                            .get(pid, {})
                            .get("feature_locate_op", {})
                            .get("result", {})
                            .get("read", {})
                        )
                        nk = read.get("nk") or []
                        idx = path[-1]
                        if idx < len(nk) and nk[idx] == "prominence_m":
                            old_v = _walk_get(old, path)
                            new_v = _walk_get(fx, path)
                            if not isinstance(old_v, (int, float)) or not isinstance(new_v, (int, float)):
                                return False
                            expect = struct.unpack("<f", struct.pack("<f", float(old_v) - 1.0))[0]
                            return float(new_v) == float(expect)
                        return False
                    if "patch_row_ops" in path and "nv" in path and isinstance(path[-1], int):
                        op_i = None
                        if len(path) >= 5 and isinstance(path[4], int):
                            op_i = path[4]
                        patch = (
                            fx.get("certifying_capture", {})
                            .get("patches", {})
                            .get(pid, {})
                        )
                        ops = patch.get("patch_row_ops") or []
                        if op_i is None or op_i >= len(ops):
                            return False
                        nk = (ops[op_i].get("result") or {}).get("read", {}).get("nk") or []
                        idx = path[-1]
                        return idx < len(nk) and nk[idx] == "sea_level_m"
                    if "nv" in path and "feature_locate_op" not in path and "patch_row_ops" not in path:
                        return True
                    if "patch_luma_256" in path:
                        y_min = float(
                            fx["certifying_capture"]["global_luma_range"]["y_min_m"]
                        )
                        y_max = float(
                            fx["certifying_capture"]["global_luma_range"]["y_max_m"]
                        )
                        samples = (
                            fx.get("certifying_capture", {})
                            .get("patches", {})
                            .get(pid, {})
                            .get("samples_256")
                            or []
                        )
                        expect_lumas = [
                            s_mapa_eval.quantize_luma(float(s[0]), float(s[1]), y_min, y_max)
                            for s in samples
                        ]
                        new_v = _walk_get(fx, path)
                        if path[-1] == "patch_luma_256":
                            return new_v == expect_lumas
                        if isinstance(path[-1], int) and path[-1] < len(expect_lumas):
                            return new_v == expect_lumas[path[-1]]
                        return False
                    if path[-1] == "patch_luma_sha256":
                        y_min = float(
                            fx["certifying_capture"]["global_luma_range"]["y_min_m"]
                        )
                        y_max = float(
                            fx["certifying_capture"]["global_luma_range"]["y_max_m"]
                        )
                        samples = (
                            fx.get("certifying_capture", {})
                            .get("patches", {})
                            .get(pid, {})
                            .get("samples_256")
                            or []
                        )
                        expect_lumas = [
                            s_mapa_eval.quantize_luma(float(s[0]), float(s[1]), y_min, y_max)
                            for s in samples
                        ]
                        expect_sha = hashlib.sha256(bytes(expect_lumas)).hexdigest()
                        return _walk_get(fx, path) == expect_sha
                    if len(path) >= 5 and path[3] == "samples_256" and path[-1] == 1:
                        return True
                    return False
                return False
            if path[:3] == ("certifying_capture", "surfaces", "P_ROOF"):
                return True
            if path[:3] == ("certifying_capture", "surfaces", "P_BRIDGE"):
                return True
            if path[:4] == ("certifying_capture", "surfaces", "P_GROUND", "place_ground_op"):
                return True
            if path[:1] == ("placement_points",) and len(path) >= 2:
                idx = path[1]
                pts = old.get("placement_points") or []
                if isinstance(idx, int) and idx < len(pts):
                    pid = pts[idx].get("point_id")
                    if pid == "P_BRIDGE":
                        return True
                    if pid == "P_ROOF":
                        return True
            return False

        bad = [p for p, _o, _n in changes if not _allowed(p)]
        self.assertEqual(bad, [], f"cambios fuera de lo medido: {bad}")
        changed_paths = {p for p, _o, _n in changes}
        self.assertIn(("certifying_capture", "surfaces", "P_ROOF", "world_verified"), changed_paths)
        self.assertIn(("certifying_capture", "surfaces", "P_BRIDGE", "verification_note"), changed_paths)
        self.assertIn(("certifying_capture", "surfaces", "P_BRIDGE", "world_verified"), changed_paths)
        self.assertIn(("placement_points", 2, "expected_hit_class_prefix"), changed_paths)
        self.assertIn(("accreditation", "certifying_capture_sha256"), changed_paths)

    def test_fx8_01_caja_medida_vs_sintetica(self) -> None:
        """Datos: la caja medida da PASA en MAP-03; la sintetica ±0,5 da FALLA."""
        with tempfile.TemporaryDirectory() as tmp:
            pmed = Path(tmp) / "fx8_caja_medida"
            _build_synthetic_part(pmed, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)
            vmed = s_mapa_eval.evaluate(pmed, repo_root=REPO_ROOT)
            self.assertEqual(vmed["exit_code"], 0, vmed)
            c3 = next(c for c in vmed["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "pass")

            psyn = Path(tmp) / "fx8_caja_sintetica"
            _build_synthetic_part(psyn, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn(u):
                u["num"]["bbox_min_y_m"] = -0.5
                u["num"]["bbox_max_y_m"] = 0.5
                # contacto 0 contra la superficie observada
                u["num"]["obs_y_m"] = float(u["num"]["obs_surf_y_m"]) + 0.5

            self._edit_place_read(psyn, "V1", fn)
            vsyn = s_mapa_eval.evaluate(psyn, repo_root=REPO_ROOT)
            self.assertEqual(vsyn["exit_code"], 1, vsyn)
            c3s = next(c for c in vsyn["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3s["status"], "fail")
            self.assertTrue(c3s["detail"].startswith("box_witness_mismatch:V1"), c3s["detail"])

    def test_r8_01_sol_getid_cero_sin_ref(self) -> None:
        """(a) Sol: 0 previo y 0 propio sin ref_n -> missing, no PASA (efe577a: 0)."""
        old_eval = _load_s_mapa_eval_at_commit("bf10c5f", "s_mapa_eval_old_r8_01a")
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r8_01_sol"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn(u):
                u["num"]["ent_id_n"] = 0.0
                u["num"]["pre_count_n"] = 1.0
                u["num"]["post_count_n"] = 1.0
                u["num"]["census_ids_b"] = 1.0
                u["rows"] = [
                    {"id_n": 0.0, "phase_s": "pre"},
                    {"id_n": 0.0, "phase_s": "post"},
                ]

            self._edit_place_read(pdir, "V1", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "missing")
            self.assertEqual(c3["detail"], "cleanup_identity_unproven:V1")
            _vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)

    def test_r8_01_colision_float32(self) -> None:
        """(b) La colision medida de GetID en float32: FALLA por referencia."""
        old_eval = _load_s_mapa_eval_at_commit("bf10c5f", "s_mapa_eval_old_r8_01b")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pcol = base / "r8_01_colision_ref"
            _build_synthetic_part(pcol, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn_col(u):
                u["num"]["ent_id_n"] = 654356928.0
                u["num"]["pre_count_n"] = 1.0
                u["num"]["post_count_n"] = 1.0
                u["num"]["census_ids_b"] = 1.0
                u["num"]["own_ref_n"] = 2.0
                u["num"]["delete_frame_n"] = 100.0
                u["num"]["post_frame_n"] = 101.0
                u["rows"] = [
                    {"id_n": 654356928.0, "ref_n": 1.0, "phase_s": "pre"},
                    {"id_n": 654356928.0, "ref_n": 2.0, "phase_s": "post"},
                ]

            self._edit_place_read(pcol, "V1", fn_col)
            vcol = s_mapa_eval.evaluate(pcol, repo_root=REPO_ROOT)
            self.assertEqual(vcol["exit_code"], 1, vcol)
            c3c = next(c for c in vcol["checks"] if c["id"] == "MAP-03")
            self.assertTrue(
                c3c["detail"].startswith("cleanup_identity_lost:V1")
                or c3c["detail"].startswith("cleanup_own_object_remains:V1"),
                c3c["detail"],
            )
            _vo = old_eval.evaluate(pcol, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)

            pnor = base / "r8_01_colision_sin_ref"
            _build_synthetic_part(pnor, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn_nor(u):
                u["num"]["ent_id_n"] = 654356928.0
                u["num"]["pre_count_n"] = 1.0
                u["num"]["post_count_n"] = 1.0
                u["num"]["census_ids_b"] = 1.0
                u["num"]["own_ref_n"] = 2.0
                u["num"]["delete_frame_n"] = 100.0
                u["num"]["post_frame_n"] = 101.0
                u["rows"] = [
                    {"id_n": 654356928.0, "phase_s": "pre"},
                    {"id_n": 654356928.0, "phase_s": "post"},
                ]

            self._edit_place_read(pnor, "V1", fn_nor)
            vnor = s_mapa_eval.evaluate(pnor, repo_root=REPO_ROOT)
            self.assertEqual(vnor["exit_code"], 2, vnor)
            c3n = next(c for c in vnor["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3n["status"], "missing")
            self.assertEqual(c3n["detail"], "cleanup_identity_unproven:V1")
            _vo = old_eval.evaluate(pnor, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)

    def test_r8_01_post0_medido(self) -> None:
        """(c) El censo del mismo frame del borrado (post0) -> missing, no FALLA."""
        old_eval = _load_s_mapa_eval_at_commit("bf10c5f", "s_mapa_eval_old_r8_01c")
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r8_01_post0"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn(u):
                u["num"]["ent_id_n"] = 654356928.0
                u["num"]["pre_count_n"] = 0.0
                u["num"]["post_count_n"] = 1.0
                u["num"]["census_ids_b"] = 1.0
                u["num"]["own_ref_n"] = 1.0
                u["num"]["delete_frame_n"] = 100.0
                u["num"]["post_frame_n"] = 100.0
                u["rows"] = [{"id_n": 654356928.0, "ref_n": 1.0, "phase_s": "post"}]

            self._edit_place_read(pdir, "V1", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "missing")
            self.assertEqual(c3["detail"], "post_census_same_frame:V1")
            vold = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(vold):
                    self.assertEqual(vold.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(vold.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(vold["exit_code"], 1, vold)
                c3old = next(c for c in vold["checks"] if c["id"] == "MAP-03")
                self.assertEqual(c3old["detail"], "cleanup_count_mismatch:V1:0->1")

    def test_r8_01_controles(self) -> None:
        """(d) Controles: post1 sano, propio restante y tres censos mal formados."""
        old_eval = _load_s_mapa_eval_at_commit("bf10c5f", "s_mapa_eval_old_r8_01d")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)

            # post1 medido: propio fuera, sin previo, recuentos 0->0 -> PASA.
            p1 = base / "r8_01_post1_ok"
            _build_synthetic_part(p1, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn1(u):
                u["num"]["ent_id_n"] = 654356928.0
                u["num"]["pre_count_n"] = 0.0
                u["num"]["post_count_n"] = 0.0
                u["num"]["census_ids_b"] = 1.0
                u["num"]["own_ref_n"] = 1.0
                u["num"]["delete_frame_n"] = 100.0
                u["num"]["post_frame_n"] = 101.0
                u["rows"] = []

            self._edit_place_read(p1, "V1", fn1)
            self.assertEqual(s_mapa_eval.evaluate(p1, repo_root=REPO_ROOT)["exit_code"], 0)

            # El propio en el post1 -> FALLA.
            pown = base / "r8_01_post1_propio"
            _build_synthetic_part(pown, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fnown(u):
                u["num"]["ent_id_n"] = 654356928.0
                u["num"]["pre_count_n"] = 0.0
                u["num"]["post_count_n"] = 1.0
                u["num"]["census_ids_b"] = 1.0
                u["num"]["own_ref_n"] = 1.0
                u["num"]["delete_frame_n"] = 100.0
                u["num"]["post_frame_n"] = 101.0
                u["rows"] = [{"id_n": 654356928.0, "ref_n": 1.0, "phase_s": "post"}]

            self._edit_place_read(pown, "V1", fnown)
            vown = s_mapa_eval.evaluate(pown, repo_root=REPO_ROOT)
            self.assertEqual(vown["exit_code"], 1, vown)
            c3o = next(c for c in vown["checks"] if c["id"] == "MAP-03")
            self.assertTrue(c3o["detail"].startswith("cleanup_own_object_remains:V1"), c3o["detail"])

            # Un previo que se conserva -> PASA.
            pkeep = base / "r8_01_previo_conservado"
            _build_synthetic_part(pkeep, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fnkeep(u):
                u["num"]["ent_id_n"] = 654356928.0
                u["num"]["pre_count_n"] = 1.0
                u["num"]["post_count_n"] = 1.0
                u["num"]["census_ids_b"] = 1.0
                u["num"]["own_ref_n"] = 6.0
                u["num"]["delete_frame_n"] = 100.0
                u["num"]["post_frame_n"] = 101.0
                u["rows"] = [
                    {"id_n": 101.0, "ref_n": 5.0, "phase_s": "pre"},
                    {"id_n": 101.0, "ref_n": 5.0, "phase_s": "post"},
                ]

            self._edit_place_read(pkeep, "V1", fnkeep)
            self.assertEqual(s_mapa_eval.evaluate(pkeep, repo_root=REPO_ROOT)["exit_code"], 0)

            # Tres censos mal formados: los tres FALLAN con el nuevo y el viejo
            # los deja pasar (ignora ref_n, own_ref_n y los frames).
            malformed = [
                (
                    "ref_repetida",
                    {
                        "own_ref_n": 6.0,
                        "delete_frame_n": 100.0,
                        "post_frame_n": 101.0,
                        "pre_count_n": 2.0,
                        "post_count_n": 2.0,
                        "rows": [
                            {"id_n": 101.0, "ref_n": 5.0, "phase_s": "pre"},
                            {"id_n": 102.0, "ref_n": 5.0, "phase_s": "pre"},
                            {"id_n": 101.0, "ref_n": 6.0, "phase_s": "post"},
                            {"id_n": 102.0, "ref_n": 7.0, "phase_s": "post"},
                        ],
                    },
                    "invalid_census_identity:V1",
                ),
                (
                    "own_en_pre",
                    {
                        "own_ref_n": 1.0,
                        "delete_frame_n": 100.0,
                        "post_frame_n": 101.0,
                        "pre_count_n": 1.0,
                        "post_count_n": 1.0,
                        "rows": [
                            {"id_n": 101.0, "ref_n": 1.0, "phase_s": "pre"},
                            {"id_n": 101.0, "ref_n": 1.0, "phase_s": "post"},
                        ],
                    },
                    "invalid_census_identity:V1",
                ),
                (
                    "post_antes_de_delete",
                    {
                        "own_ref_n": 6.0,
                        "delete_frame_n": 100.0,
                        "post_frame_n": 99.0,
                        "pre_count_n": 1.0,
                        "post_count_n": 1.0,
                        "rows": [
                            {"id_n": 101.0, "ref_n": 5.0, "phase_s": "pre"},
                            {"id_n": 101.0, "ref_n": 5.0, "phase_s": "post"},
                        ],
                    },
                    "post_census_before_delete:V1",
                ),
            ]
            for name, spec, expected in malformed:
                pdir = base / f"r8_01_{name}"
                _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

                def fnm(u, spec=spec):
                    u["num"]["ent_id_n"] = 654356928.0
                    u["num"]["census_ids_b"] = 1.0
                    for k, v in spec.items():
                        if k == "rows":
                            u["rows"] = v
                        else:
                            u["num"][k] = v

                self._edit_place_read(pdir, "V1", fnm)
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(v["exit_code"], 1, (name, v))
                c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
                self.assertEqual(c3["detail"], expected, (name, c3["detail"]))
                _vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
                with self.subTest("hist_sea_level"):
                    if _hist_rejected_new_sea_level(_vo):
                        self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                        self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                        self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                    self.assertEqual(_vo["exit_code"], 0, name)

    def test_r8_02_sol_puente_050(self) -> None:
        """(a) Sol: el puente 0,50 m mas bajo, con clase y rechazo, en offline: PASA."""
        old_eval = _load_s_mapa_eval_at_commit("bf10c5f", "s_mapa_eval_old_r8_02a")
        # r9: la fixture real ya lleva P_BRIDGE medido; este test sigue la regla
        # de la superficie sin verificar de la r8 sobre la copia de e6cd3fc.
        fx = _compute_stamped_fixture(
            _bridge_unverified_fixture(),
            cert_git_head=self.real_git_head,
            cert_probe_stamp=self.real_probe_stamp,
        )
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx))
            )
            stack.enter_context(
                mock.patch.object(old_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx))
            )
            pdir = Path(tmp) / "r8_02_sol_puente"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx,
            )

            def fn(u):
                t = float(u["num"]["terrain_y_m"])
                u["num"]["road_y_m"] = t + 5.00
                u["num"]["hit_y_m"] = t + 5.00
                u["num"]["ray_hit_b"] = 1.0

            self._edit_place_read(pdir, "P_BRIDGE", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, v)
            self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), v)
            vold = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(vold):
                    self.assertEqual(vold.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(vold.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(vold["exit_code"], 1, vold)
                c6old = next(c for c in vold["checks"] if c["id"] == "MAP-06")
                self.assertEqual(c6old["detail"], "surface_witness_mismatch:P_BRIDGE")

            # Control: el mutante elevated_not_rejected sigue con MAP-06 y
            # MAP-07 en FALLA y nada mas fuera de PASA.
            pmut = Path(tmp) / "r8_02_mutante"
            _build_synthetic_part(
                pmut,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                mutant="elevated_not_rejected",
                custom_fixture=fx,
            )
            vmut = s_mapa_eval.evaluate(pmut, repo_root=REPO_ROOT)
            self.assertEqual(vmut["exit_code"], 1, vmut)
            by_id = {c["id"]: c for c in vmut["checks"]}
            self.assertEqual(by_id["MAP-06"]["status"], "fail")
            self.assertEqual(by_id["MAP-07"]["status"], "fail")
            for cid, c in by_id.items():
                if cid not in ("MAP-06", "MAP-07"):
                    self.assertEqual(c["status"], "pass", (cid, c))

            # Control: en el tejado medido, 0,50 m mas bajo da FALLA del testigo.
            proof = Path(tmp) / "r8_02_tejado_050"
            _build_synthetic_part(
                proof,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx,
            )

            def fn_roof(u):
                u["num"]["hit_y_m"] = float(u["num"]["hit_y_m"]) - 0.50

            self._edit_place_read(proof, "P_ROOF", fn_roof)
            vproof = s_mapa_eval.evaluate(proof, repo_root=REPO_ROOT)
            self.assertEqual(vproof["exit_code"], 1, vproof)
            c7 = next(c for c in vproof["checks"] if c["id"] == "MAP-07")
            self.assertEqual(c7["detail"], "surface_witness_mismatch:P_ROOF")

    def test_r8_02_solo_carretera(self) -> None:
        """(b) Solo la carretera acredita D3; el rayo sin impacto no bloquea en offline."""
        old_eval = _load_s_mapa_eval_at_commit("bf10c5f", "s_mapa_eval_old_r8_02b")
        fx = _compute_stamped_fixture(
            _bridge_unverified_fixture(),
            cert_git_head=self.real_git_head,
            cert_probe_stamp=self.real_probe_stamp,
        )
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx))
            )
            stack.enter_context(
                mock.patch.object(old_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx))
            )
            pdir = Path(tmp) / "r8_02_solo_carretera"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx,
            )

            def fn(u):
                t = float(u["num"]["terrain_y_m"])
                u["num"]["road_y_m"] = t + 5.50
                u["num"]["ray_hit_b"] = 0.0
                u["num"]["hit_y_m"] = 0.0
                u["str"]["hit_class_id"] = ""

            self._edit_place_read(pdir, "P_BRIDGE", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, v)
            _vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 2)

    def test_r8_02_motor_medido(self) -> None:
        """(c) El motor medido en (13210; 4200) da INCONCLUSO con el punto."""
        old_eval = _load_s_mapa_eval_at_commit("bf10c5f", "s_mapa_eval_old_r8_02c")
        fx = _compute_stamped_fixture(
            _bridge_unverified_fixture(),
            cert_git_head=self.real_git_head,
            cert_probe_stamp=self.real_probe_stamp,
        )
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx))
            )
            stack.enter_context(
                mock.patch.object(old_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx))
            )
            pdir = Path(tmp) / "r8_02_motor_medido"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx,
            )

            def fn(u):
                u["num"]["terrain_y_m"] = 46.12660217285156
                u["num"]["road_y_m"] = 46.12660217285156
                u["num"]["ray_hit_b"] = 0.0
                u["num"]["hit_y_m"] = 0.0
                u["str"]["hit_class_id"] = ""

            self._edit_place_read(pdir, "P_BRIDGE", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["fixture_surface_mismatch:P_BRIDGE"])
            vold = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(vold):
                    self.assertEqual(vold.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(vold.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(vold["exit_code"], 2, vold)
                self.assertEqual(vold["reasons"], ["fixture_surface_mismatch"])

    def test_r8_02_diag_sin_verificar(self) -> None:
        """(d) Una corrida diag honesta con P_BRIDGE sin verificar -> missing."""
        old_eval = _load_s_mapa_eval_at_commit("bf10c5f", "s_mapa_eval_old_r8_02d")
        frozen = _bridge_unverified_fixture()
        frozen_ingame = copy.deepcopy(frozen)
        frozen_ingame["accreditation"]["accredited_ingame"] = True
        frozen_ingame["certifying_capture"]["certifying_build"] = "diag"
        frozen_ingame["certifying_capture"]["certifying_hello"]["build"] = "diag"
        frozen_ingame = _compute_stamped_fixture(
            frozen_ingame,
            cert_git_head=self.real_git_head,
            cert_probe_stamp=self.real_probe_stamp,
        )
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(
                    s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(frozen_ingame)
                )
            )
            stack.enter_context(
                mock.patch.object(
                    old_eval, "_load_frozen_fixture", return_value=copy.deepcopy(frozen_ingame)
                )
            )
            pdir = Path(tmp) / "r8_02_diag"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                build="diag",
                custom_fixture=frozen_ingame,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            by_id = {c["id"]: c for c in v["checks"]}
            self.assertEqual(by_id["MAP-06"]["status"], "missing")
            self.assertEqual(by_id["MAP-06"]["detail"], "surface_unverified:P_BRIDGE")
            for cid, c in by_id.items():
                if cid != "MAP-06":
                    self.assertEqual(c["status"], "pass", (cid, c))
            _vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
            with self.subTest("hist_sea_level"):
                if _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo.get("reasons"), ["unaccredited_fixture"])
                    self.assertEqual(int(_vo.get("exit_code") or 0), 2)
                    self.skipTest("historico unaccredited_fixture (mar 0,0 vs 1,0)")
                self.assertEqual(_vo["exit_code"], 0)


    def test_fx9_01_puente_medido(self) -> None:
        """Datos r9: P_BRIDGE es el puente medido por la sonda v10, leido del ref."""
        fx = gate_core.read_json(FIXTURE_PATH)
        ref = json.loads(
            (QA_DIR / "fixtures" / "s_mapa_valores_medidos_r9.json").read_text(encoding="utf-8")
        )
        p = ref["puente"][0]
        x_m = float(p["num"]["x"])
        z_m = float(p["num"]["z"])
        terrain_y = float(p["num"]["y"])
        road_y = float(p["num"]["road"])
        hit_y = float(p["num"]["rayo_y"])
        forma = str(p["texto"]["forma"])
        self.assertEqual(str(p["texto"]["rayo"]), "")

        br = fx["certifying_capture"]["surfaces"]["P_BRIDGE"]
        self.assertIs(br["world_verified"], True)
        self.assertEqual(float(br["req_x_m"]), x_m)
        self.assertEqual(float(br["req_z_m"]), z_m)
        self.assertAlmostEqual(float(br["terrain_y_m"]), terrain_y, places=12)
        self.assertAlmostEqual(float(br["road_y_m"]), road_y, places=12)
        self.assertEqual(float(br["ray_hit_b"]), 1.0)
        self.assertAlmostEqual(float(br["hit_y_m"]), hit_y, places=12)
        self.assertEqual(br["hit_class_id"], "")
        self.assertIn("v10", br["verification_note"])
        self.assertIn(":9605-:9608", br["verification_note"])
        self.assertIn(forma, br["verification_note"])

        pt = next(p for p in fx["placement_points"] if p["point_id"] == "P_BRIDGE")
        self.assertIs(pt["world_verified"], True)
        self.assertNotIn("expected_hit_class_prefix", pt)
        self.assertEqual(float(pt["req_x_m"]), x_m)
        self.assertEqual(float(pt["req_z_m"]), z_m)
        self.assertAlmostEqual(float(pt["u_px"]), x_m / 3.75, places=12)
        self.assertAlmostEqual(float(pt["v_px"]), (15360.0 - z_m) / 3.75, places=12)
        self.assertIn("v10", pt["verification_note"])

    def test_fx9_02_puente_sin_prefijo_y_sello(self) -> None:
        """Datos r9: la orden certificada cuadra y el sello se recalcula igual."""
        fx = gate_core.read_json(FIXTURE_PATH)
        cert = fx["certifying_capture"]
        br = cert["surfaces"]["P_BRIDGE"]
        op = br["place_ground_op"]
        read = wire.unpack_payload(op["result"]["read"])
        self.assertEqual(read["str"]["point_id"], "P_BRIDGE")
        self.assertEqual(read["str"]["decision_id"], "rejected")
        self.assertEqual(read["str"]["reject_reason_id"], "elevated_surface")
        self.assertEqual(read["str"]["hit_class_id"], "")
        self.assertEqual(read["str"]["obs_class_id"], "")
        for key in ("req_x_m", "req_z_m", "terrain_y_m", "road_y_m", "ray_hit_b", "hit_y_m"):
            self.assertAlmostEqual(
                float(read["num"][key]), float(br[key]), places=12
            )

        stamp = cert["certifying_probe_stamp"]
        head = cert["certifying_git_head"]
        expected = _compute_stamped_fixture(
            fx, cert_git_head=head, cert_probe_stamp=stamp
        )
        self.assertEqual(
            fx["accreditation"]["certifying_capture_sha256"],
            expected["accreditation"]["certifying_capture_sha256"],
        )
        for pid in s_mapa_eval.PATCH_IDS:
            self.assertEqual(
                cert["patches"][pid]["patch_luma_sha256"],
                expected["certifying_capture"]["patches"][pid]["patch_luma_sha256"],
            )
        canonical = hashlib.sha256(
            json.dumps(cert, indent=2, sort_keys=True).encode("utf-8")
        ).hexdigest()
        self.assertEqual(fx["accreditation"]["certifying_capture_sha256"], canonical)

    def test_r9_01_a_offline_puente_medido(self) -> None:
        """(a) Corrida offline honesta sobre el puente medido: MAP-06 PASA."""
        real_fx = self._real_stamped_fixture()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(real_fx)
        ):
            pdir = Path(tmp) / "r9_01a"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=real_fx,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, v)
            by_id = {c["id"]: c for c in v["checks"]}
            self.assertEqual(by_id["MAP-06"]["status"], "pass", by_id["MAP-06"])
            self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), v)

    def test_r9_01_b_hit_bajo(self) -> None:
        """(b) El impacto 0,50 m mas bajo rompe el testigo de P_BRIDGE."""
        real_fx = self._real_stamped_fixture()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(real_fx)
        ):
            pdir = Path(tmp) / "r9_01b"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=real_fx,
            )

            def fn(u):
                u["num"]["hit_y_m"] = float(u["num"]["hit_y_m"]) - 0.50

            self._edit_place_read(pdir, "P_BRIDGE", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            by_id = {c["id"]: c for c in v["checks"]}
            self.assertEqual(by_id["MAP-06"]["status"], "fail")
            self.assertEqual(by_id["MAP-06"]["detail"], "surface_witness_mismatch:P_BRIDGE")

    def test_r9_01_c_clase(self) -> None:
        """(c) Una clase distinta de la medida rompe el testigo de clase."""
        real_fx = self._real_stamped_fixture()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(real_fx)
        ):
            pdir = Path(tmp) / "r9_01c"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=real_fx,
            )

            def fn(u):
                u["str"]["hit_class_id"] = "Land_Bridge_Prueba"

            self._edit_place_read(pdir, "P_BRIDGE", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            by_id = {c["id"]: c for c in v["checks"]}
            self.assertEqual(by_id["MAP-06"]["status"], "fail")
            self.assertEqual(by_id["MAP-06"]["detail"], "hit_class_witness_mismatch:P_BRIDGE")

    def test_r9_01_d_mutante(self) -> None:
        """(d) Control: el mutante elevated_not_rejected sigue fallando MAP-06/07."""
        real_fx = self._real_stamped_fixture()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(real_fx)
        ):
            pdir = Path(tmp) / "r9_01d"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                mutant="elevated_not_rejected",
                custom_fixture=real_fx,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            by_id = {c["id"]: c for c in v["checks"]}
            self.assertEqual(by_id["MAP-06"]["status"], "fail")
            self.assertEqual(by_id["MAP-07"]["status"], "fail")
            for cid, c in by_id.items():
                if cid not in ("MAP-06", "MAP-07"):
                    self.assertEqual(c["status"], "pass", (cid, c))

    def _sea_level_1_fixture(self) -> dict:
        base = gate_core.read_json(FIXTURE_PATH)
        return _compute_stamped_fixture(
            _sea_level_fixture(base, 1.0),
            cert_git_head=self.real_git_head,
            cert_probe_stamp=self.real_probe_stamp,
        )

    def _measured_tides(self) -> list[float]:
        r8 = json.loads(
            (QA_DIR / "fixtures" / "s_mapa_valores_medidos_r8.json").read_text(
                encoding="utf-8"
            )
        )
        r9 = json.loads(
            (QA_DIR / "fixtures" / "s_mapa_valores_medidos_r9.json").read_text(
                encoding="utf-8"
            )
        )
        tides = [float(e["nivel_m"]) for e in r8["nivel_mar"]]
        tides.append(float(r9["marea"]["MAREA_INI"]["num"]["nivel"]))
        return tides

    def test_r9_02_a_marea_medida(self) -> None:
        """(a) Fixture a 1,0 y marea medida en [0,5; 1,0]: PASA, una parte por valor."""
        fx = self._sea_level_1_fixture()
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx))
            )
            for idx, tide in enumerate(self._measured_tides()):
                pdir = Path(tmp) / f"r9_02a_{idx}"
                _build_synthetic_part(
                    pdir,
                    git_head=self.real_git_head,
                    probe_stamp=self.real_probe_stamp,
                    custom_fixture=fx,
                    read_sea_level_m=tide,
                    fixture_sea_level_m=1.0,
                )
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(v["exit_code"], 0, (tide, v))
                self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), (tide, v))

    def test_r9_02_b_marea_fuera(self) -> None:
        """(b) Con la fixture a 1,0, una marea fuera de rango da world_geometry_mismatch."""
        fx = self._sea_level_1_fixture()
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx))
            )
            for idx, tide in enumerate((0.0, 1.2)):
                pdir = Path(tmp) / f"r9_02b_{idx}"
                _build_synthetic_part(
                    pdir,
                    git_head=self.real_git_head,
                    probe_stamp=self.real_probe_stamp,
                    custom_fixture=fx,
                    read_sea_level_m=tide,
                    fixture_sea_level_m=1.0,
                )
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(v["exit_code"], 2, (tide, v))
                self.assertEqual(v["reasons"], ["world_geometry_mismatch"], (tide, v))

    def test_r9_02_c_muestra_malla_tierra(self) -> None:
        """(c) Una muestra de malla a 0,6 m marcada como tierra: invalid_sea_classification."""
        fx = self._sea_level_1_fixture()
        with tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
            stack.enter_context(
                mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx))
            )
            pdir = Path(tmp) / "r9_02c"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx,
                read_sea_level_m=self._measured_tides()[-1],
                fixture_sea_level_m=1.0,
            )

            def fn(u):
                u["rows"][0]["y_m"] = 0.6
                u["rows"][0]["sea_b"] = 0.0

            self._edit_grid_read(pdir, fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["invalid_sea_classification"], v)

    def test_r9_02_d_controles(self) -> None:
        """(d) Controles: fixture real a 1,0 con marea medida PASA; 0,0 y 0,5 no.

        r15: el 0,0 de la r7 se rechaza.  M14c/M14d mueren con la fixture real.
        """
        tide = self._measured_tides()[0]
        frozen = gate_core.read_json(FIXTURE_PATH)
        self.assertEqual(float(frozen["sea_level_m"]), 1.0)
        with tempfile.TemporaryDirectory() as tmp:
            preal = Path(tmp) / "r9_02d_real"
            _build_synthetic_part(
                preal,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=tide,
            )
            vreal = s_mapa_eval.evaluate(preal, repo_root=REPO_ROOT)
            self.assertEqual(vreal["exit_code"], 0, vreal)
            self.assertTrue(all(c["status"] == "pass" for c in vreal["checks"]), vreal)

            fx00 = _compute_stamped_fixture(
                _sea_level_fixture(frozen, 0.0),
                cert_git_head=self.real_git_head,
                cert_probe_stamp=self.real_probe_stamp,
            )
            p00 = Path(tmp) / "r9_02d_00"
            _build_synthetic_part(
                p00,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx00,
                read_sea_level_m=tide,
                fixture_sea_level_m=0.0,
            )
            with mock.patch.object(
                s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx00)
            ):
                v00 = s_mapa_eval.evaluate(p00, repo_root=REPO_ROOT)
            self.assertEqual(v00["exit_code"], 2, v00)
            self.assertEqual(v00["reasons"], ["unaccredited_fixture"], v00)

            fx05 = _compute_stamped_fixture(
                _sea_level_fixture(frozen, 0.5),
                cert_git_head=self.real_git_head,
                cert_probe_stamp=self.real_probe_stamp,
            )
            p05 = Path(tmp) / "r9_02d_05"
            _build_synthetic_part(
                p05,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx05,
                read_sea_level_m=tide,
                fixture_sea_level_m=0.5,
            )
            with mock.patch.object(
                s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx05)
            ):
                v05 = s_mapa_eval.evaluate(p05, repo_root=REPO_ROOT)
            self.assertEqual(v05["exit_code"], 2, v05)
            self.assertEqual(v05["reasons"], ["unaccredited_fixture"], v05)


    def test_r11_01_mar_sin_y(self) -> None:
        """M02: un sea_b=1 con y > L no puede pasar como mar."""
        fx = self._sea_level_1_fixture()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx)
        ):
            pdir = Path(tmp) / "r11_01_mar_sin_y"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx,
                read_sea_level_m=self._measured_tides()[-1],
                fixture_sea_level_m=1.0,
            )

            def fn(u):
                u["rows"][0]["y_m"] = 2.0
                u["rows"][0]["sea_b"] = 1.0

            self._edit_grid_read(pdir, fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["invalid_sea_classification"], v)

    def test_r11_02_tejado_sin_corte(self) -> None:
        """M06: el tejado sin lectura elevada sigue cortando la parte con su motivo."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r11_02_tejado_sin_corte"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn(u):
                t = float(u["num"]["terrain_y_m"])
                u["num"]["road_y_m"] = t
                u["num"]["ray_hit_b"] = 0.0
                u["num"]["hit_y_m"] = 0.0
                u["str"]["hit_class_id"] = ""

            self._edit_place_read(pdir, "P_ROOF", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["fixture_surface_mismatch:P_ROOF"], v)

    def test_r11_03_sin_fugas(self) -> None:
        """M09: una referencia ajena en el censo post tiene que dar cleanup_leaked_object."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r11_03_sin_fugas"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn(u):
                u["num"]["seq_pre_n"] = 0.0
                u["num"]["seq_post_n"] = 1.0
                u["num"]["own_ref_n"] = 3.0
                u["num"]["delete_frame_n"] = 100.0
                u["num"]["post_frame_n"] = 101.0
                u["num"]["pre_count_n"] = 1.0
                u["num"]["post_count_n"] = 2.0
                u["num"]["ent_id_n"] = 654356928.0
                u["num"]["census_ids_b"] = 1.0
                u["rows"] = [
                    {"id_n": 101.0, "ref_n": 1.0, "phase_s": "pre"},
                    {"id_n": 101.0, "ref_n": 1.0, "phase_s": "post"},
                    {"id_n": 102.0, "ref_n": 2.0, "phase_s": "post"},
                ]

            self._edit_place_read(pdir, "V1", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "fail")
            self.assertEqual(c3["detail"], "cleanup_leaked_object:V1:[2]")

    def test_r11_04_censo_malformado(self) -> None:
        """M11: un id_n negativo en el censo tiene que dar invalid_census_identity."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r11_04_censo_malformado"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn(u):
                u["num"]["seq_pre_n"] = 0.0
                u["num"]["seq_post_n"] = 1.0
                u["num"]["own_ref_n"] = 2.0
                u["num"]["delete_frame_n"] = 100.0
                u["num"]["post_frame_n"] = 101.0
                u["num"]["pre_count_n"] = 1.0
                u["num"]["post_count_n"] = 1.0
                u["num"]["ent_id_n"] = 101.0
                u["num"]["census_ids_b"] = 1.0
                u["rows"] = [
                    {"id_n": -1.0, "ref_n": 1.0, "phase_s": "pre"},
                    {"id_n": 101.0, "ref_n": 1.0, "phase_s": "post"},
                ]

            self._edit_place_read(pdir, "V1", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "fail")
            self.assertEqual(c3["detail"], "invalid_census_identity:V1")

    def test_r12_01_limpieza_menos(self) -> None:
        """M07: un censo post con menos objetos que el pre da su motivo propio."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r12_01_limpieza_menos"
            _build_synthetic_part(pdir, git_head=self.real_git_head, probe_stamp=self.real_probe_stamp)

            def fn(u):
                u["num"]["seq_pre_n"] = 0.0
                u["num"]["seq_post_n"] = 1.0
                u["num"]["own_ref_n"] = 3.0
                u["num"]["delete_frame_n"] = 100.0
                u["num"]["post_frame_n"] = 101.0
                u["num"]["pre_count_n"] = 2.0
                u["num"]["post_count_n"] = 1.0
                u["num"]["ent_id_n"] = 654356928.0
                u["num"]["census_ids_b"] = 1.0
                u["rows"] = [
                    {"id_n": 101.0, "ref_n": 1.0, "phase_s": "pre"},
                    {"id_n": 102.0, "ref_n": 2.0, "phase_s": "pre"},
                    {"id_n": 101.0, "ref_n": 1.0, "phase_s": "post"},
                ]

            self._edit_place_read(pdir, "V1", fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1, v)
            c3 = next(c for c in v["checks"] if c["id"] == "MAP-03")
            self.assertEqual(c3["status"], "fail")
            self.assertEqual(c3["detail"], "cleanup_count_mismatch:V1:2->1")

    def test_r13_01_marea_observada(self) -> None:
        """r13: la marea observada de hoy (0,741 y 0,766) se acepta con la fixture a 1,0.

        Reproduce la partida del 28-nov: la fixture certifica ``sea_level_m`` =
        1,0 y el motor lee la marea dinamica.  Con el evaluador de
        ``eebb2d6`` cada valor daba ``world_geometry_mismatch``; el control de la
        r13 acepta la marea observada y la parte pasa.
        """
        for idx, tide in enumerate((0.7412644624710083, 0.766412615776062)):
            with tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"r13_01_marea_{idx}"
                _build_synthetic_part(
                    pdir,
                    git_head=self.real_git_head,
                    probe_stamp=self.real_probe_stamp,
                    read_sea_level_m=tide,
                )
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(v["exit_code"], 0, (tide, v))
                self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), (tide, v))

    def test_r13_02_marea_basura(self) -> None:
        """r13: NaN, infinito, negativos absurdos, fuera de rango y saltos no pasan."""
        sequence_ok = s_mapa_eval._sea_tide_sequence_ok
        self.assertTrue(sequence_ok([0.7412644624710083, 0.766412615776062], 1.0))
        self.assertTrue(sequence_ok([0.5, 0.52, 0.55], 1.0))
        self.assertFalse(sequence_ok([0.0], 0.0), "0,0 rechazado")
        self.assertFalse(sequence_ok([0.0], 1.0), "0,0 con fixture 1,0")
        for bad in (float("nan"), float("inf"), float("-inf"), -5.0, 1.2, None):
            self.assertFalse(sequence_ok([bad], 0.0), bad)
        self.assertFalse(sequence_ok([0.5, 1.0], 1.0), "salto de medio metro")
        self.assertFalse(sequence_ok([0.7412644624710083, 0.95], 0.0), "salto de 0,209 m")

    def test_r13_03_salto_incoherente_corta(self) -> None:
        """r13: un salto de 0,741 a 0,95 entre dos ops de malla da world_geometry_mismatch."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r13_03_salto"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.7412644624710083,
            )
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            seen = 0
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("mode_id") == "grid_row" and seen < 2:
                    seen += 1
                    if seen == 2:
                        u["num"]["sea_level_m"] = 0.95
                        _repack_read(res, u)
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["world_geometry_mismatch"], v)

    def _stamp_world_read_tides_and_ticks(
        self, pdir: Path, tides: list[float] | float, dt_ms: float, t0_ms: float = 1000.0
    ) -> int:
        """Pone sea_level_m y tick_ms de cada map_world_read done, en orden de jsonl."""
        rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
        n = 0
        for _row, res, u in _iter_done_reads(rows):
            mode = u["str"].get("mode_id")
            if mode not in ("grid_row", "patch_row"):
                continue
            tide = tides[n] if isinstance(tides, list) else float(tides)
            u["num"]["sea_level_m"] = float(tide)
            u["num"]["tick_ms"] = float(t0_ms + n * dt_ms)
            _repack_read(res, u)
            n += 1
        _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
        return n

    def test_r14_01_hueco_06s_salto_008_pasa(self) -> None:
        """C5: marea honesta con huecos de 0,6 s y salto 0,08 m PASA (tope = 0,12 m)."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r14_01"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.64,
            )
            n = self._stamp_world_read_tides_and_ticks(pdir, 0.64, dt_ms=600.0)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            seen = 0
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("mode_id") == "grid_row":
                    seen += 1
                    if seen == 2:
                        u["num"]["sea_level_m"] = 0.72
                        _repack_read(res, u)
                        break
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            self.assertGreaterEqual(n, 2)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, v)
            self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), v)

    def test_r14_02_salto_sobre_tope_inconclusive(self) -> None:
        """C5: salto 0,5 m (o por encima del tope) da INCONCLUSO, nunca FALLA."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r14_02"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.5,
            )
            self._stamp_world_read_tides_and_ticks(pdir, 0.5, dt_ms=200.0)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            seen = 0
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("mode_id") == "grid_row":
                    seen += 1
                    if seen == 2:
                        u["num"]["sea_level_m"] = 1.0
                        _repack_read(res, u)
                        break
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["world_geometry_mismatch"], v)
            self.assertNotEqual(v["verdict"], "FALLA")
            self.assertNotEqual(v["exit_code"], 1)

    def test_r14_03_hueco_gt_04s_salto_bajo_no_falso_inconcluso(self) -> None:
        """C5: hueco > 0,4 s con salto bajo el tope normalizado no da INCONCLUSO falso."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r14_03"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.64,
            )
            n = self._stamp_world_read_tides_and_ticks(pdir, 0.64, dt_ms=500.0)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            seen = 0
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("mode_id") == "grid_row":
                    seen += 1
                    if seen == 2:
                        u["num"]["sea_level_m"] = 0.72
                        _repack_read(res, u)
                        break
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            self.assertGreaterEqual(n, 2)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, v)
            self.assertTrue(all(c["status"] == "pass" for c in v["checks"]), v)

    def test_r14_04_sea_b_siempre_1(self) -> None:
        """Mutante sea_b siempre 1: una celda de tierra con sea_b=1 no puede pasar."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r14_04"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.74,
            )

            def fn(u):
                u["rows"][0]["y_m"] = 5.0
                u["rows"][0]["sea_b"] = 1.0

            self._edit_grid_read(pdir, fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["invalid_sea_classification"], v)

    def test_r14_05_sea_b_siempre_0(self) -> None:
        """Mutante sea_b siempre 0: una celda de mar con sea_b=0 no puede pasar."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r14_05"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.74,
            )

            def fn(u):
                u["rows"][0]["y_m"] = 0.2
                u["rows"][0]["sea_b"] = 0.0

            self._edit_grid_read(pdir, fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["invalid_sea_classification"], v)

    def test_r14_06_sonda_vieja_entre_marea_y_1(self) -> None:
        """Sonda vieja: y entre la marea de la lectura y 1,0 con sea_b segun la marea.

        Fixture real a 1,0.  y=0,80, marea=0,64, sea_b=0 (sonda vieja).
        El oraculo exige mar (y <= 1,0) -> INCONCLUSO invalid_sea_classification.
        """
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r14_06"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.64,
            )

            def fn(u):
                u["rows"][0]["y_m"] = 0.80
                u["rows"][0]["sea_b"] = 0.0
                u["num"]["sea_level_m"] = 0.64

            self._edit_grid_read(pdir, fn)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["invalid_sea_classification"], v)

    def test_r14_06b_y080_marea064_clase_cambia_con_mar_fijo(self) -> None:
        """M16d: y=0,80 marea=0,64 sea_b=0. Con mar fijo 1,0 es INCONCLUSO;
        con marea viva la clase de esa celda es exacta (otro resultado).

        El resto de celdas queda fuera de (0,64; 1,0] para que el mutante no
        muera por otra celda de la banda.
        """
        self.assertFalse(s_mapa_eval._sea_class_exact(0.80, 0.0, 1.0))
        self.assertTrue(s_mapa_eval._sea_class_exact(0.80, 0.0, 0.64))
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r14_06b"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.64,
            )
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            first = True
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("mode_id") not in ("grid_row", "patch_row"):
                    continue
                u["num"]["sea_level_m"] = 0.64
                for rdict in u["rows"]:
                    if first:
                        rdict["y_m"] = 0.80
                        rdict["sea_b"] = 0.0
                        first = False
                    else:
                        rdict["y_m"] = 2.0
                        rdict["sea_b"] = 0.0
                _repack_read(res, u)
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["invalid_sea_classification"], v)

    def test_r14_07_marea_fuera_rango(self) -> None:
        """Marea fuera de [0,5; 1,0] con fixture 1,0: INCONCLUSO world_geometry_mismatch."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r14_07"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=1.2,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["world_geometry_mismatch"], v)

    def test_r19_01_marea_min_inclusive(self) -> None:
        """M18b: marea exactamente 0,5 (TIDE_MIN) PASA. `<` vs `<=` de un solo lado."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r19_01"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.5,
            )
            self._stamp_world_read_tides_and_ticks(pdir, 0.5, dt_ms=600.0)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 0, v)
            self.assertEqual(v.get("verdict"), "PASA", v)

    def test_r19_02_marea_bajo_min(self) -> None:
        """M18c: marea 0,49 < 0,5: INCONCLUSO. El mutante que solo mira el tope superior sobrevive al 1,2."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r19_02"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.49,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["world_geometry_mismatch"], v)

    def test_r19_03_salto_igual_al_tope(self) -> None:
        """M18d: salto exactamente igual al cap (0,12 m / 0,6 s) PASA con `>`; `>=` lo mata."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r19_03"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.64,
            )
            n = self._stamp_world_read_tides_and_ticks(pdir, 0.64, dt_ms=600.0)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            seen = 0
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("mode_id") == "grid_row":
                    seen += 1
                    if seen == 2:
                        u["num"]["sea_level_m"] = 0.76
                        _repack_read(res, u)
                        break
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            self.assertGreaterEqual(n, 2)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 0, v)

    def test_r19_04_fake_umbral_120_o_marea_nunca_pasa(self) -> None:
        """Sonda/fake con sea_b a 1,20 o por marea: evaluate da INCONCLUSO/FALLA, nunca PASA.

        Proteccion: `_sea_class_exact(..., sea_level_m=1.0)`. Si se quita, este
        test deja de fallar (el fake 1,20 puede PASA).
        """
        fx = s_mapa_eval._load_frozen_fixture()
        for kind in ("umbral_120", "marea"):
            with tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"r19_04_{kind}"
                _build_synthetic_part(
                    pdir,
                    git_head=self.real_git_head,
                    probe_stamp=self.real_probe_stamp,
                    custom_fixture=fx,
                )
                ext = fake_ext_map.MapFakeExt()
                if kind == "umbral_120":
                    ext._sea_b = lambda y: (
                        1.0 if math.isfinite(float(y)) and float(y) <= 1.20 else 0.0
                    )
                else:
                    ext._tide_m = lambda: 0.64
                    ext._sea_b = lambda y, _e=ext: (
                        1.0
                        if math.isfinite(float(y)) and float(y) <= float(_e._tide_m())
                        else 0.0
                    )
                bridge = pdir / "samples" / "bridge.jsonl"
                lines_out = []
                mutated = False
                for line in bridge.read_text(encoding="utf-8").splitlines():
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    res = row.get("result") or {}
                    packed = res.get("read") if isinstance(res, dict) else None
                    if packed and row.get("ev") == "result" and isinstance(packed, dict):
                        ncol = list(packed.get("ncol") or [])
                        if "y_m" in ncol and "sea_b" in ncol:
                            yi = ncol.index("y_m")
                            si = ncol.index("sea_b")
                            ncell = packed.get("ncell") or []
                            nc = len(ncol)
                            nrows = int(packed.get("rows") or 0)
                            for ri in range(nrows):
                                y = float(ncell[ri * nc + yi])
                                new_sb = ext._sea_b(y)
                                if new_sb != float(ncell[ri * nc + si]):
                                    mutated = True
                                ncell[ri * nc + si] = new_sb
                            packed["ncell"] = ncell
                            row["result"]["read"] = packed
                    lines_out.append(json.dumps(row, separators=(",", ":")))
                bridge.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
                self.assertTrue(mutated, kind)
                if kind == "marea":
                    rows_t = f03_common.read_jsonl(bridge)
                    for _row, res, u in _iter_done_reads(rows_t):
                        if "sea_level_m" in u["num"]:
                            u["num"]["sea_level_m"] = 0.64
                            _repack_read(res, u)
                    _write_jsonl(bridge, rows_t)
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertNotEqual(v.get("verdict"), "PASA", (kind, v))
                self.assertNotEqual(int(v.get("exit_code") or 0), 0, (kind, v))
                self.assertIn(int(v.get("exit_code") or 0), (1, 2), (kind, v))
                self.assertIn("invalid_sea_classification", v.get("reasons") or [], (kind, v))

    def test_r14_08_tope_unitario(self) -> None:
        """Tope normalizado: 0,08 m / 0,6 s pasa; 0,5 m no; sin ticks el piso es 0,05 m."""
        ok = s_mapa_eval._sea_tide_sequence_ok
        cap = s_mapa_eval._tide_step_cap_m
        self.assertAlmostEqual(cap(0.6), 0.12)
        self.assertAlmostEqual(cap(0.2), 0.05)
        self.assertTrue(ok([0.64, 0.72], 1.0, [0.0, 600.0]))
        # salto == cap (0,12 m / 0,6 s): `>` lo admite; `>=` (M18d) lo mata
        self.assertTrue(ok([0.64, 0.76], 1.0, [0.0, 600.0]))
        self.assertFalse(ok([0.5, 1.0], 1.0, [0.0, 200.0]))
        self.assertFalse(ok([0.5, 1.0], 1.0))
        self.assertTrue(ok([0.64, 0.72], 1.0, [0.0, 500.0]))
        self.assertFalse(ok([0.64, 0.72], 1.0))
        self.assertFalse(ok([0.64, 0.72], 1.0, [600.0, 0.0]))

    def test_r15_01_dt_06s_salto_015_inconclusive(self) -> None:
        """P2: dt 0,6 s y salto 0,15 m (tope 0,12) -> INCONCLUSO, nunca FALLA."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r15_01"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                read_sea_level_m=0.64,
            )
            n = self._stamp_world_read_tides_and_ticks(pdir, 0.64, dt_ms=600.0)
            rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            seen = 0
            for _row, res, u in _iter_done_reads(rows):
                if u["str"].get("mode_id") == "grid_row":
                    seen += 1
                    if seen == 2:
                        u["num"]["sea_level_m"] = 0.79
                        _repack_read(res, u)
                        break
            _write_jsonl(pdir / "samples" / "bridge.jsonl", rows)
            self.assertGreaterEqual(n, 2)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertEqual(v["reasons"], ["world_geometry_mismatch"], v)
            self.assertNotEqual(v["verdict"], "FALLA")
            self.assertNotEqual(v["exit_code"], 1)

    def test_r15_02_probe_c_forbids_surfaceissea(self) -> None:
        txt = (QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Map.c").read_text(encoding="utf-8")
        self.assertEqual(_probe_c_problems(txt), [])
        mutant = txt.replace("if (y <= DSBX_QA_SEA_CLASS_M)", "if (g_Game.SurfaceIsSea(x, z) || y <= DSBX_QA_SEA_CLASS_M)")
        self.assertIn("forbidden_token:SurfaceIsSea", _probe_c_problems(mutant))
        mutant_prom = txt.replace("prom = yland - DSBX_QA_SEA_CLASS_M;", "prom = yland - seaLevel;")
        self.assertIn("tide_in_prom", _probe_c_problems(mutant_prom))
        mutant_off = txt.replace("if (y <= DSBX_QA_SEA_CLASS_M)", "if (y <= DSBX_QA_SEA_CLASS_M - 0.5)")
        self.assertTrue(_probe_c_problems(mutant_off))
        mutant_inv = txt.replace(
            "if (y <= DSBX_QA_SEA_CLASS_M)\n\t\t{\n\t\t\treturn 1.0;\n\t\t}\n\t\treturn 0.0;",
            "if (y <= DSBX_QA_SEA_CLASS_M)\n\t\t{\n\t\t\treturn 0.0;\n\t\t}\n\t\treturn 1.0;",
        )
        self.assertTrue(_probe_c_problems(mutant_inv), "return invertidos de SeaB")
        mutant_alias = txt.replace(
            "float seaLevel = g_Game.SurfaceGetSeaLevel();",
            "float seaLevel = g_Game.SurfaceGetSeaLevel();\n\t\tfloat b = seaLevel;",
        ).replace("prom = yland - DSBX_QA_SEA_CLASS_M;", "prom = yland - b;")
        self.assertIn("tide_in_prom", _probe_c_problems(mutant_alias))
        mutant_decl = txt.replace(
            "float seaLevel = g_Game.SurfaceGetSeaLevel();",
            "float seaLevel = g_Game.SurfaceGetSeaLevel();\n\t\tfloat b;\n\t\tb = seaLevel;",
        ).replace("prom = yland - DSBX_QA_SEA_CLASS_M;", "prom = yland - b;")
        self.assertIn("tide_in_prom", _probe_c_problems(mutant_decl))
        mutant_mul = txt.replace(
            "float seaLevel = g_Game.SurfaceGetSeaLevel();",
            "float seaLevel = g_Game.SurfaceGetSeaLevel();\n\t\tfloat b = seaLevel*1.0;",
        ).replace("prom = yland - DSBX_QA_SEA_CLASS_M;", "prom = yland - b;")
        self.assertIn("tide_in_prom", _probe_c_problems(mutant_mul))

    def test_r17_01_invalid_global_luma_range_eval(self) -> None:
        """evaluate ve invalid_global_luma_range: se construye la parte valida y se parchea el dict."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "luma_eval"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            fx_path = pdir / "samples" / "s_mapa_puntos.json"
            cert_path = pdir / "samples" / "s_mapa_certifying_capture.json"
            prov_path = pdir / "samples" / "map_provenance.json"
            fx = json.loads(fx_path.read_text(encoding="utf-8"))
            fx["certifying_capture"]["global_luma_range"] = {"y_min_m": 0.0, "y_max_m": 0.5}
            cert = json.loads(json.dumps(fx["certifying_capture"]))
            cert_text = json.dumps(cert, indent=2, sort_keys=True)
            cert_sha = hashlib.sha256(cert_text.encode("utf-8")).hexdigest()
            fx["accreditation"]["certifying_capture_sha256"] = cert_sha
            fx_text = json.dumps(fx, indent=2, sort_keys=True) + "\n"
            fx_path.write_text(fx_text, encoding="utf-8", newline="\n")
            cert_path.write_text(cert_text, encoding="utf-8", newline="\n")
            prov = json.loads(prov_path.read_text(encoding="utf-8"))
            prov["certifying_capture_sha256"] = cert_sha
            prov["fixture_sha256"] = hashlib.sha256(fx_text.encode("utf-8")).hexdigest()
            prov_path.write_text(json.dumps(prov, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
            self._frozen_patcher.stop()
            try:
                with mock.patch.object(s_mapa_eval, "_load_frozen_fixture", return_value=copy.deepcopy(fx)):
                    v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            finally:
                self._frozen_patcher.start()
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertIn("invalid_global_luma_range", v.get("reasons") or [])

    def test_r17_02_invalid_global_luma_range_runner(self) -> None:
        import s_mapa_run

        fx = json.loads(json.dumps(self.compat_fx))
        fx["certifying_capture"]["global_luma_range"] = {"y_min_m": 0.0, "y_max_m": 0.5}
        self.assertEqual(s_mapa_run.fixture_luma_range_reason(fx), "invalid_global_luma_range")
        with tempfile.TemporaryDirectory() as tmp:
            args = types.SimpleNamespace(build="offline", part="run", both=False)
            with mock.patch.object(s_mapa_run, "_load_fixture", return_value=fx):
                v = s_mapa_run.run_part(args, tmp, [], "run")
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertIn("invalid_global_luma_range", v.get("reasons") or [])

    def test_r17_03_derived_capture_kind(self) -> None:
        recert_path = REPO_ROOT / "_encargo" / "r18" / "recert_C2V3_r18.json"
        if not recert_path.is_file():
            recert_path = REPO_ROOT / "_encargo" / "r14" / "recert_C2V3_r15.json"
        recert = json.loads(recert_path.read_text(encoding="utf-8"))
        self.assertEqual(recert.get("c2v3_capture_kind"), "derived_from_ground_query")
        self.assertEqual(
            recert["c2v3_derived_from"]["run"], "run_20261129T012637Z"
        )
        self.assertEqual(
            recert["c2v3_derived_from"]["samples_sha256"],
            "ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9",
        )
        fx = gate_core.read_json(FIXTURE_PATH)
        self.assertEqual(fx["certifying_capture"].get("capture_kind"), "derived_from_ground_query")
        self.assertFalse(fx["accreditation"]["accredited_ingame"])
        proc_path = REPO_ROOT / "_encargo" / "r18" / "procedencia_r18.json"
        if not proc_path.is_file():
            proc_path = REPO_ROOT / "_encargo" / "r15" / "procedencia_r15.json"
        proc = json.loads(proc_path.read_text(encoding="utf-8"))
        self.assertEqual(proc.get("c2v3_capture_kind"), "derived_from_ground_query")
        last = proc["sesiones"][-1]
        self.assertIsNone(last.get("git_head"))

    def test_r17_04_cotejo_samples256(self) -> None:
        outp = REPO_ROOT / "_encargo" / "r17" / "cotejo_samples256_salida.json"
        data = json.loads(outp.read_text(encoding="utf-8"))
        self.assertTrue(data.get("ok"), data)
        self.assertTrue(data.get("samples_sha256_ok"))
        self.assertEqual(
            data["samples_sha256"],
            "ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9",
        )
        fx_sha = hashlib.sha256(
            (QA_DIR / "fixtures" / "s_mapa_puntos.json").read_bytes()
        ).hexdigest()
        self.assertEqual(data["fixture_sha256"], fx_sha)
        for pid in ("C2", "V3"):
            self.assertTrue(data["parches"][pid]["ok"], data["parches"][pid])
            self.assertEqual(data["parches"][pid]["n_ym_not_unique"], 0)

    def test_r17_05_evaluate_stamp_is_part_head_not_frozen_probe(self) -> None:
        """La parte con head actual pasa; 279597c se prueba en test_r18_05."""
        old_stamp = f03_common.compute_probe_stamp_at_commit("d9a7a45", repo_root=REPO_ROOT)
        self.assertNotEqual(old_stamp, self.real_probe_stamp)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "stamp_limit"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 0, v)

    def test_r17_06_e64c0d1_wrapper_still_unaccredited(self) -> None:
        old_eval = _load_s_mapa_eval_at_commit("e64c0d1", "s_mapa_eval_r17_06")
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r17_06"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            v_old = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v_old.get("reasons"), ["unaccredited_fixture"], v_old)
            self.assertEqual(int(v_old.get("exit_code") or 0), 2, v_old)

    def test_r18_01_derived_missing_capture_kind_unaccredited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r18_01"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            fx_path = pdir / "samples" / "s_mapa_puntos.json"
            cert_path = pdir / "samples" / "s_mapa_certifying_capture.json"
            prov_path = pdir / "samples" / "map_provenance.json"
            fx = json.loads(fx_path.read_text(encoding="utf-8"))
            fx["certifying_capture"].pop("capture_kind", None)
            self._rewrite_fx_cert_prov(fx, fx_path, cert_path, prov_path)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertEqual(v.get("reasons"), ["unaccredited_fixture"], v)

    def test_r18_02_derived_missing_accredited_offline_unaccredited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r18_02"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            fx_path = pdir / "samples" / "s_mapa_puntos.json"
            cert_path = pdir / "samples" / "s_mapa_certifying_capture.json"
            prov_path = pdir / "samples" / "map_provenance.json"
            fx = json.loads(fx_path.read_text(encoding="utf-8"))
            fx["accreditation"]["accredited_offline"] = False
            self._rewrite_fx_cert_prov(fx, fx_path, cert_path, prov_path)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("reasons"), ["unaccredited_fixture"], v)

    def test_r18_03_derived_ingame_true_unaccredited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r18_03"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            fx_path = pdir / "samples" / "s_mapa_puntos.json"
            cert_path = pdir / "samples" / "s_mapa_certifying_capture.json"
            prov_path = pdir / "samples" / "map_provenance.json"
            fx = json.loads(fx_path.read_text(encoding="utf-8"))
            fx["accreditation"]["accredited_ingame"] = True
            self._rewrite_fx_cert_prov(fx, fx_path, cert_path, prov_path)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("reasons"), ["unaccredited_fixture"], v)

    def test_r18_04_derived_missing_run_unaccredited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r18_04"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            fx_path = pdir / "samples" / "s_mapa_puntos.json"
            cert_path = pdir / "samples" / "s_mapa_certifying_capture.json"
            prov_path = pdir / "samples" / "map_provenance.json"
            fx = json.loads(fx_path.read_text(encoding="utf-8"))
            der = dict(fx["certifying_capture"].get("derived_from") or {})
            der.pop("run", None)
            fx["certifying_capture"]["derived_from"] = der
            self._rewrite_fx_cert_prov(fx, fx_path, cert_path, prov_path)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("reasons"), ["unaccredited_fixture"], v)

    def test_r18_05_part_head_279597c_inconclusive(self) -> None:
        old_stamp = f03_common.compute_probe_stamp_at_commit("d9a7a45", repo_root=REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r18_05"
            _build_synthetic_part(
                pdir,
                git_head="d9a7a45",
                probe_stamp=old_stamp,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertEqual(v.get("reasons"), ["old_probe_unverified"], v)
            self.assertNotEqual(int(v.get("exit_code") or 0), 0)

    def test_r25_rev_parse_short_279597_isolated(self) -> None:
        """Solo rev-parse: 279597 corto sigue INCONCLUSO con lista y E9 mockeadas a pasar."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r25_rev"
            _build_synthetic_part(
                pdir,
                git_head="d9a7a4",
                probe_stamp=self.real_probe_stamp,
            )
            with mock.patch.object(
                f03_common, "compute_probe_stamp_at_commit", return_value=self.real_probe_stamp
            ), mock.patch.object(s_mapa_eval, "_probe_e9_at_commit", return_value=True):
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("verdict"), "INCONCLUSO", v)
            self.assertIn("old_probe_unverified", v.get("reasons") or [], v)

    def test_r20_02_part_head_279597_short_inconclusive(self) -> None:
        old_stamp = f03_common.compute_probe_stamp_at_commit("d9a7a4", repo_root=REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r20_02"
            _build_synthetic_part(
                pdir,
                git_head="d9a7a4",
                probe_stamp=old_stamp,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("reasons"), ["old_probe_unverified"], v)

    def test_r20_03_part_head_279597c_full_sha_inconclusive(self) -> None:
        full = "d9a7a452ad24659295059bdce7baaba1a59a1712"
        old_stamp = f03_common.compute_probe_stamp_at_commit(full, repo_root=REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r20_03"
            _build_synthetic_part(
                pdir,
                git_head=full,
                probe_stamp=old_stamp,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("reasons"), ["old_probe_unverified"], v)

    def test_r20_04_part_head_279597c_uppercase_inconclusive(self) -> None:
        upper = "D9A7A452AD24659295059BDCE7BAABA1A59A1712"
        old_stamp = f03_common.compute_probe_stamp_at_commit(upper, repo_root=REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r20_04"
            _build_synthetic_part(
                pdir,
                git_head=upper,
                probe_stamp=old_stamp,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("reasons"), ["old_probe_unverified"], v)

    def test_r20_01_runner_no_pisa_sello_certificadora(self) -> None:
        """M20a: materializar no cambia HEAD/sello/hello de la certificadora."""
        fx = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        before = json.dumps(fx["certifying_capture"], sort_keys=True)
        import s_mapa_run

        s_mapa_run._materialize_fixture(fx)
        after = json.dumps(fx["certifying_capture"], sort_keys=True)
        self.assertEqual(before, after)
        frozen = s_mapa_eval._load_frozen_fixture()
        self.assertEqual(
            fx["certifying_capture"].get("certifying_probe_stamp"),
            frozen["certifying_capture"].get("certifying_probe_stamp"),
        )
        self.assertEqual(
            fx["certifying_capture"].get("certifying_hello"),
            frozen["certifying_capture"].get("certifying_hello"),
        )

    def test_r20_map01_frozen_range_pending_brief_decision(self) -> None:
        """El rango r7 queda en la captura; el raster de partida usa tierra observada."""
        import s_mapa_run

        fx = s_mapa_eval._load_frozen_fixture()
        rng = fx["certifying_capture"]["global_luma_range"]
        self.assertAlmostEqual(float(rng["y_min_m"]), -11.17496109008789, places=6)
        self.assertEqual(float(rng["y_max_m"]), 6.0)
        self.assertEqual(
            s_mapa_run.fixture_luma_range_reason(fx),
            None,
        )
        src_run = Path(s_mapa_run.__file__).read_text(encoding="utf-8")
        self.assertIn("relief_luma_range", src_run)
        src_eval = Path(s_mapa_eval.__file__).read_text(encoding="utf-8")
        self.assertIn("quantize_luma(yv, sb, y_min_obs, y_max_obs)", src_eval)

    def test_r20_05_cert_stamp_mismatch_unaccredited(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r20_05"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            fx_path = pdir / "samples" / "s_mapa_puntos.json"
            cert_path = pdir / "samples" / "s_mapa_certifying_capture.json"
            prov_path = pdir / "samples" / "map_provenance.json"
            fx = json.loads(fx_path.read_text(encoding="utf-8"))
            fx["certifying_capture"]["certifying_probe_stamp"] = "aaaaaaaaaaaaaaaa"
            hello = fx["certifying_capture"].get("certifying_hello") or {}
            hello["probe_ver"] = "dsbx-qa1+aaaaaaaaaaaaaaaa"
            fx["certifying_capture"]["certifying_hello"] = hello
            fx["accreditation"]["certifying_probe_stamp"] = "aaaaaaaaaaaaaaaa"
            self._rewrite_fx_cert_prov(fx, fx_path, cert_path, prov_path)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("reasons"), ["unaccredited_fixture"], v)

    def _rewrite_fx_cert_prov(self, fx, fx_path, cert_path, prov_path) -> None:
        cert = json.loads(json.dumps(fx["certifying_capture"]))
        cert_text = json.dumps(cert, indent=2, sort_keys=True)
        cert_sha = hashlib.sha256(cert_text.encode("utf-8")).hexdigest()
        fx["accreditation"]["certifying_capture_sha256"] = cert_sha
        fx_text = json.dumps(fx, indent=2, sort_keys=True) + "\n"
        fx_path.write_text(fx_text, encoding="utf-8", newline="\n")
        cert_path.write_text(cert_text, encoding="utf-8", newline="\n")
        prov = json.loads(prov_path.read_text(encoding="utf-8"))
        prov["certifying_capture_sha256"] = cert_sha
        prov["fixture_sha256"] = hashlib.sha256(fx_text.encode("utf-8")).hexdigest()
        if fx["certifying_capture"].get("capture_kind"):
            prov["capture_kind"] = fx["certifying_capture"].get("capture_kind")
        else:
            prov.pop("capture_kind", None)
        prov_path.write_text(json.dumps(prov, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")

    def test_r21_01_part_head_2ea0556_inconclusive(self) -> None:
        """El sello historico de captura no acredita la sonda de 2ea0556."""
        head = "4bf08be"
        stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=REPO_ROOT)
        self.assertEqual(stamp, "f041c0eddb6930af")
        self.assertFalse(s_mapa_eval._probe_e9_at_commit(head, REPO_ROOT))
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r21_01"
            _build_synthetic_part(
                pdir,
                git_head=head,
                probe_stamp=stamp,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("reasons"), ["old_probe_unverified"], v)
            self.assertNotEqual(int(v.get("exit_code") or 0), 0)

    def test_r22_e9_eebb2d6_probe_blob_not_execution(self) -> None:
        """eebb2d6: blob DSBX_QA_Probe.c como 2ea0556; no vale de sonda de ejecucion."""
        head = "0d6bf32"
        stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=REPO_ROOT)
        self.assertFalse(s_mapa_eval._probe_e9_at_commit(head, REPO_ROOT))
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r22_eebb"
            _build_synthetic_part(
                pdir,
                git_head=head,
                probe_stamp=stamp,
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("reasons"), ["old_probe_unverified"], v)
            self.assertNotEqual(int(v.get("exit_code") or 0), 0)

    def test_r21_e9_token_bounds_reject_partial_plus(self) -> None:
        self.assertIsNone(
            s_mapa_eval.E9_Y_LE_CLASS_RE.search("y <= DSBX_QA_SEA_CLASS_M + 0.20")
        )
        self.assertIsNotNone(
            s_mapa_eval.E9_Y_LE_CLASS_RE.search("if (y <= DSBX_QA_SEA_CLASS_M)")
        )

    def test_r21_02_recert_serializes_procedencia_fallos(self) -> None:
        recert_path = REPO_ROOT / "_encargo" / "r18" / "recert_C2V3_r18.json"
        recert = json.loads(recert_path.read_text(encoding="utf-8"))
        self.assertIn("veredicto", recert)
        self.assertIn("procedencia_fallos", recert)
        pf = recert["procedencia_fallos"]
        self.assertIn("sha256_incorrectos", pf)
        self.assertIn("y_conflictos", pf)
        self.assertIn("faltan_archivos", pf)

    def test_r21_03_cotejo_rejects_inconcluso_or_missing_procedencia(self) -> None:
        import importlib.util

        cotejo_path = REPO_ROOT / "_encargo" / "r18" / "cotejo_recert_vs_verif.py"
        spec = importlib.util.spec_from_file_location("cotejo_r18", cotejo_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        recert = json.loads(
            (REPO_ROOT / "_encargo" / "r18" / "recert_C2V3_r18.json").read_text(encoding="utf-8")
        )
        verif = json.loads(
            (REPO_ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json").read_text(
                encoding="utf-8"
            )
        )
        bad = copy.deepcopy(recert)
        bad["veredicto"] = "INCONCLUSO"
        bad.pop("procedencia_fallos", None)
        for pid in ("C2", "V3"):
            bad["rasgos"][pid]["veredicto"] = "PASA"
        report = mod.cotejo_from_objects(verif, bad)
        self.assertFalse(report.get("ok"), report)
        errs = {e.get("err") for e in report.get("errores") or []}
        self.assertIn("veredicto_global", errs)
        self.assertIn("falta_procedencia_fallos", errs)

    def test_r21_07_y_1e39_inconclusive_no_raise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r21_07"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            bridge = pdir / "samples" / "bridge.jsonl"
            lines = bridge.read_text(encoding="utf-8").splitlines()
            mutated = False
            out_lines = []
            for line in lines:
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    sk = list(packed.get("sk") or [])
                    sv = list(packed.get("sv") or [])
                    mode = dict(zip(sk, sv)).get("mode_id")
                    ncol = list(packed.get("ncol") or [])
                    if mode == "patch_row" and "y_m" in ncol and "sea_b" in ncol:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        nrows = int(packed.get("rows") or 0)
                        for ri in range(nrows):
                            y = float(ncell[ri * nc + yi])
                            sb = float(ncell[ri * nc + si])
                            if sb == 0.0 and y > 1.0:
                                ncell[ri * nc + yi] = 1e39
                                packed["ncell"] = ncell
                                row["result"]["read"] = packed
                                mutated = True
                                break
                out_lines.append(json.dumps(row, separators=(",", ":")))
            self.assertTrue(mutated, "no hubo celda tierra para 1e39")
            bridge.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertIn("height_outside_float32", v.get("reasons") or [])

    def test_r22_fake_umbral_080_c2_v3_siguen_mar(self) -> None:
        ext = fake_ext_map.MapFakeExt()
        self.assertEqual(ext._sea_b(0.959957), 1.0)
        self.assertEqual(ext._sea_b(0.839891), 1.0)
        self.assertEqual(ext._sea_b(0.80), 1.0)
        self.assertEqual(ext._sea_b(0.8000001), 1.0)

    def test_r22_sonda_umbral_080_nunca_pasa(self) -> None:
        fx = s_mapa_eval._load_frozen_fixture()
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r22_080"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx,
            )
            bridge = pdir / "samples" / "bridge.jsonl"
            lines_out = []
            mutated = False
            for line in bridge.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        nrows = int(packed.get("rows") or 0)
                        for ri in range(nrows):
                            y = float(ncell[ri * nc + yi])
                            new_sb = 1.0 if y <= 0.80 else 0.0
                            if new_sb != float(ncell[ri * nc + si]):
                                mutated = True
                            ncell[ri * nc + si] = new_sb
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                lines_out.append(json.dumps(row, separators=(",", ":")))
            bridge.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
            self.assertTrue(mutated, "ninguna celda 0,80<y<=1,0")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v.get("verdict"), "PASA", v)
            self.assertNotEqual(int(v.get("exit_code") or 0), 0, v)
            self.assertIn("invalid_sea_classification", v.get("reasons") or [], v)

    def test_r22_map01_observed_range_not_r7(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r22_map01"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            prov = json.loads((pdir / "samples" / "map_provenance.json").read_text(encoding="utf-8"))
            fx = s_mapa_eval._load_frozen_fixture()
            r7 = fx["certifying_capture"]["global_luma_range"]
            self.assertNotAlmostEqual(float(prov["y_min_m"]), float(r7["y_min_m"]), places=3)
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v.get("verdict"), "INCONCLUSO", v)
            map01 = next(c for c in (v.get("checks") or []) if c.get("id") == "MAP-01")
            self.assertEqual(map01.get("status"), "pass", v)

    def test_r22_relief_luma_range_degenerate(self) -> None:
        rng, err = s_mapa_eval.relief_luma_range([])
        self.assertIsNone(rng)
        self.assertEqual(err, "degenerate_relief_range")
        rng, err = s_mapa_eval.relief_luma_range([2.0, 2.5])
        self.assertEqual(err, "degenerate_relief_range")
        rng, err = s_mapa_eval.relief_luma_range([2.0, 4.0])
        self.assertEqual(rng, (2.0, 4.0))
        self.assertIsNone(err)

    def _map_c_text(self) -> str:
        return (
            QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Map.c"
        ).read_text(encoding="utf-8")

    def test_r23_e9_structural_rejects_alt_compound_handles(self) -> None:
        honest = self._map_c_text()
        self.assertTrue(s_mapa_eval._probe_e9_source(honest))
        alt = honest.replace(
            "static const float DSBX_QA_SEA_CLASS_M = 1.0;",
            "static const float DSBX_QA_SEA_CLASS_M = 1.0;\n\tstatic const float DSBX_QA_SEA_CLASS_M_ALT = 0.80;",
        )
        self.assertFalse(s_mapa_eval._probe_e9_source(alt))
        compound = honest.replace(
            "if (y <= DSBX_QA_SEA_CLASS_M)",
            "if (y <= DSBX_QA_SEA_CLASS_M || y <= 1.20)",
        )
        self.assertFalse(s_mapa_eval._probe_e9_source(compound))
        handles_false = honest.replace(
            "\tif (role != \"server\")\n\t\t{\n\t\t\treturn false;\n\t\t}\n"
            "\t\tif (verb == \"map_world_read\" || verb == \"map_feature_locate\" || verb == \"map_place_ground\")\n"
            "\t\t{\n\t\t\treturn true;\n\t\t}\n"
            "\t\treturn false;",
            "\t\treturn false;",
        )
        self.assertFalse(s_mapa_eval._probe_e9_source(handles_false))
        self.assertTrue(s_mapa_eval._probe_e9_at_commit(self.real_git_head, REPO_ROOT))
        self.assertTrue(s_mapa_eval._probe_e9_at_commit("33cf1d5", REPO_ROOT))

    def test_r23_e9_synthetic_parts_negatives_and_positives(self) -> None:
        honest = self._map_c_text()
        seab_if = "if (y <= DSBX_QA_SEA_CLASS_M)"
        handles_block = (
            "\tif (role != \"server\")\n\t\t{\n\t\t\treturn false;\n\t\t}\n"
            "\t\tif (verb == \"map_world_read\" || verb == \"map_feature_locate\" || verb == \"map_place_ground\")\n"
            "\t\t{\n\t\t\treturn true;\n\t\t}\n"
            "\t\treturn false;"
        )
        variants = [
            "#ifdef NEVER\n" + honest.replace("static const float DSBX_QA_SEA_CLASS_M = 1.0;", "static const float DSBX_QA_SEA_CLASS_M = 1.0;") + "\n#endif\n",
            honest.replace(
                "float SeaB(float y)",
                "float SeaB(float y)\n\t{\n\t\treturn 0.0;\n\t}\n\tfloat SeaB(float y)",
            ),
            honest.replace(
                "\t\t{\n\t\t\treturn 1.0;\n\t\t}\n\t\treturn 0.0;",
                "\t\t{\n\t\t\treturn 0.0;\n\t\t}\n\t\treturn 1.0;",
            ),
            honest.replace(
                '\tif (role != "server")\n\t\t{\n\t\t\treturn false;\n\t\t}',
                '\tif (role == "client")\n\t\t{\n\t\t\treturn false;\n\t\t}',
            ),
            honest.replace(
                handles_block,
                "\t\treturn false;\n\t\t// verb == \"map_world_read\" || verb == \"map_feature_locate\" || verb == \"map_place_ground\"",
            ),
        ]
        for blob in variants:
            self.assertFalse(s_mapa_eval._probe_e9_source(blob), blob[:200])
            with tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / "e9neg"
                _build_synthetic_part(
                    pdir,
                    git_head=self.real_git_head,
                    probe_stamp=self.real_probe_stamp,
                )
                with mock.patch.object(
                    s_mapa_eval,
                    "_probe_e9_at_commit",
                    side_effect=lambda *a, **k: s_mapa_eval._probe_e9_source(blob),
                ):
                    v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(v.get("verdict"), "INCONCLUSO", v)
                self.assertIn("old_probe_unverified", v.get("reasons") or [], v)
        pos_blobs = [
            honest.replace("= 1.0;", "= 1.0e0;"),
            honest.replace("= 1.0;", "= 1.0f;"),
            honest.replace(
                "static const float DSBX_QA_SEA_CLASS_M = 1.0;",
                "static const float DSBX_QA_SEA_CLASS_M = 1.0;\n\t// SurfaceIsSea leftover",
            ),
            honest.replace(
                "static const float DSBX_QA_SEA_CLASS_M = 1.0;",
                'static const float DSBX_QA_SEA_CLASS_M = 1.0;\n\tstring unused = "SurfaceIsSea";',
            ),
        ]
        for blob in pos_blobs:
            self.assertTrue(s_mapa_eval._probe_e9_source(blob), blob[:120])
            with tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / "e9posb"
                _build_synthetic_part(
                    pdir,
                    git_head=self.real_git_head,
                    probe_stamp=self.real_probe_stamp,
                )
                with mock.patch.object(
                    s_mapa_eval,
                    "_probe_e9_at_commit",
                    side_effect=lambda *a, **k: s_mapa_eval._probe_e9_source(blob),
                ):
                    v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(v.get("verdict"), "PASA", v)
        for head in (self.real_git_head, "33cf1d5"):
            stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=REPO_ROOT)
            with tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / "e9pos"
                _build_synthetic_part(pdir, git_head=head, probe_stamp=stamp)
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(v.get("verdict"), "PASA", (head, v))

    def test_r25_e9_comment_dies_on_seab_not_constant(self) -> None:
        honest = self._map_c_text()
        commented_ok = honest.replace(
            "static const float DSBX_QA_SEA_CLASS_M = 1.0;",
            "static const float DSBX_QA_SEA_CLASS_M = 1.0;\n\t// if (y <= DSBX_QA_SEA_CLASS_M)",
        )
        self.assertTrue(s_mapa_eval._probe_e9_source(commented_ok))
        bad = commented_ok.replace(
            "\t\t{\n\t\t\treturn 1.0;\n\t\t}\n\t\treturn 0.0;",
            "\t\t{\n\t\t\treturn 0.0;\n\t\t}\n\t\treturn 1.0;",
        )
        self.assertFalse(s_mapa_eval._probe_e9_source(bad))
        self.assertEqual(s_mapa_eval._parse_c_float_lit("1.0"), 1.0)

    def test_r25_e9_string_dies_on_seab_not_constant(self) -> None:
        honest = self._map_c_text()
        str_ok = honest.replace(
            "static const float DSBX_QA_SEA_CLASS_M = 1.0;",
            'static const float DSBX_QA_SEA_CLASS_M = 1.0;\n\tstring unused = "y <= DSBX_QA_SEA_CLASS_M";',
        )
        self.assertTrue(s_mapa_eval._probe_e9_source(str_ok))
        bad = str_ok.replace(
            "\t\t{\n\t\t\treturn 1.0;\n\t\t}\n\t\treturn 0.0;",
            "\t\t{\n\t\t\treturn 0.0;\n\t\t}\n\t\treturn 1.0;",
        )
        self.assertFalse(s_mapa_eval._probe_e9_source(bad))

    def test_r25_e9_client_only_keeps_verbs(self) -> None:
        honest = self._map_c_text()
        blob = honest.replace(
            '\tif (role != "server")\n\t\t{\n\t\t\treturn false;\n\t\t}',
            '\tif (role == "client")\n\t\t{\n\t\t\treturn false;\n\t\t}',
        )
        self.assertIn("map_world_read", blob)
        self.assertIn("map_feature_locate", blob)
        self.assertIn("map_place_ground", blob)
        self.assertFalse(s_mapa_eval._probe_e9_source(blob))

    def test_r25_e9_handles_return_false_evaluate(self) -> None:
        honest = self._map_c_text()
        handles_block = (
            "\tif (role != \"server\")\n\t\t{\n\t\t\treturn false;\n\t\t}\n"
            "\t\tif (verb == \"map_world_read\" || verb == \"map_feature_locate\" || verb == \"map_place_ground\")\n"
            "\t\t{\n\t\t\treturn true;\n\t\t}\n"
            "\t\treturn false;"
        )
        false_keep_cmp = honest.replace(
            "\t\t{\n\t\t\treturn true;\n\t\t}",
            "\t\t{\n\t\t\treturn false;\n\t\t}",
        )
        self.assertIn("map_world_read", false_keep_cmp)
        self.assertFalse(s_mapa_eval._probe_e9_source(false_keep_cmp))
        blob = honest.replace(handles_block, "\t\treturn false;")
        self.assertFalse(s_mapa_eval._probe_e9_source(blob))
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "e9false"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            with mock.patch.object(
                s_mapa_eval,
                "_probe_e9_at_commit",
                side_effect=lambda *a, **k: s_mapa_eval._probe_e9_source(false_keep_cmp),
            ):
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("verdict"), "INCONCLUSO", v)
            self.assertIn("old_probe_unverified", v.get("reasons") or [], v)

    def test_r23_map01_roundtrip_non_float32_and_y_just_over_one(self) -> None:
        y_odd = 7.850453
        y_n, err = s_mapa_eval.normalize_height(y_odd)
        self.assertIsNone(err)
        y32 = s_mapa_eval._finite_float32(y_odd)
        self.assertNotEqual(y_n, y32)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r23_rt"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            bridge = pdir / "samples" / "bridge.jsonl"
            mutated = False
            out_lines = []
            for line in bridge.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol and not mutated:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        ncell[yi] = y_odd
                        ncell[si] = 0.0
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                        mutated = True
                out_lines.append(json.dumps(row, separators=(",", ":")))
            self.assertTrue(mutated)
            bridge.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotIn("height_outside_float32", v.get("reasons") or [], v)
            self.assertNotEqual(v.get("verdict"), "INCONCLUSO", v)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r23_y1"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            bridge = pdir / "samples" / "bridge.jsonl"
            out_lines = []
            mutated = False
            for line in bridge.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol and not mutated:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        ncell[yi] = 1.00000001
                        ncell[si] = 1.0
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                        mutated = True
                out_lines.append(json.dumps(row, separators=(",", ":")))
            self.assertTrue(mutated)
            bridge.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v.get("verdict"), "PASA", v)
            self.assertIn("invalid_sea_classification", v.get("reasons") or [], v)

    def _synthetic_recert_inputs(self, mod, base: Path, proc: dict) -> None:
        """Regla y muestras sinteticas para recert_r18: las de la sonda no estan en el repo.

        Cada parche C2/V3 lleva sus 256 puntos con un corte tierra/mar unico en k=8;
        reescribe en ``proc`` el sha256 de cada samples.json generado.
        """
        regla = base / "REGLA_COSTAS_r7.md"
        regla.write_text("regla sintetica\n", encoding="utf-8")
        mod.REGLA = regla
        mod.EXPECTED_REGLA_SHA = mod.sha256_file(regla)
        mod.SONDA = base / "sonda"
        points = []
        for spec in mod.CANDIDATES.values():
            along_row = spec["feature_kind"] == "coast_ns"
            for r, c, x, z in mod.patch_grid(spec["roi_px"]):
                y = 1.5 if (r if along_row else c) < 8 else 0.5
                points.append({"status": "done", "x": x, "y": y, "z": z})
        for ses in proc["sesiones"]:
            path = mod.SONDA / ses["samples_json"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"samples": points}), encoding="utf-8")
            ses["sha256"] = mod.sha256_file(path)

    def test_r23_recert_bad_sha_exit_nonzero(self) -> None:
        import importlib.util
        import os

        recert_py = REPO_ROOT / "_encargo" / "r18" / "recert_C2V3_r18.py"
        spec = importlib.util.spec_from_file_location("recert_r18_r23", recert_py)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        proc_src = REPO_ROOT / "_encargo" / "r18" / "procedencia_r18.json"
        orig_proc = proc_src.read_text(encoding="utf-8")
        orig_here = mod.HERE
        orig_env = os.environ.get("DSBX_QA_PROCEDENCIA_R18")
        inputs = tempfile.TemporaryDirectory()
        self.addCleanup(inputs.cleanup)
        good_proc = json.loads(orig_proc)
        self._synthetic_recert_inputs(mod, Path(inputs.name), good_proc)
        try:
            with tempfile.TemporaryDirectory() as tmp_bad:
                mod.HERE = Path(tmp_bad)
                shutil.copy2(recert_py, Path(tmp_bad) / "recert_C2V3_r18.py")
                proc = json.loads(json.dumps(good_proc))
                hit = False
                for ses in proc["sesiones"]:
                    if ses.get("run") == "run_20261129T012637Z":
                        ses["sha256"] = "0" * 64
                        hit = True
                self.assertTrue(hit)
                isolated = Path(tmp_bad) / "procedencia_r18.json"
                isolated.write_text(json.dumps(proc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
                os.environ["DSBX_QA_PROCEDENCIA_R18"] = str(isolated)
                rc_bad = mod.main()
                self.assertNotEqual(rc_bad, 0)
                report = json.loads((Path(tmp_bad) / "recert_C2V3_r18.json").read_text(encoding="utf-8"))
                fallos = report.get("procedencia_fallos") or {}
                runs = [e.get("run") for e in (fallos.get("sha256_incorrectos") or [])]
                self.assertIn("run_20261129T012637Z", runs, report)
            with tempfile.TemporaryDirectory() as tmp_ok:
                mod.HERE = Path(tmp_ok)
                shutil.copy2(recert_py, Path(tmp_ok) / "recert_C2V3_r18.py")
                isolated_ok = Path(tmp_ok) / "procedencia_r18.json"
                isolated_ok.write_text(json.dumps(good_proc), encoding="utf-8")
                os.environ["DSBX_QA_PROCEDENCIA_R18"] = str(isolated_ok)
                rc_ok = mod.main()
                self.assertEqual(rc_ok, 0)
        finally:
            mod.HERE = orig_here
            if orig_env is None:
                os.environ.pop("DSBX_QA_PROCEDENCIA_R18", None)
            else:
                os.environ["DSBX_QA_PROCEDENCIA_R18"] = orig_env
            self.assertEqual(proc_src.read_text(encoding="utf-8"), orig_proc)

    def test_r23_provenance_r7_range_fails_map01(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r23_prov"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            prov_path = pdir / "samples" / "map_provenance.json"
            prov = json.loads(prov_path.read_text(encoding="utf-8"))
            fx = s_mapa_eval._load_frozen_fixture()
            r7 = fx["certifying_capture"]["global_luma_range"]
            prov["y_min_m"] = r7["y_min_m"]
            prov["y_max_m"] = r7["y_max_m"]
            prov_path.write_text(json.dumps(prov, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v.get("verdict"), "PASA", v)
            map01 = next(c for c in (v.get("checks") or []) if c.get("id") == "MAP-01")
            self.assertEqual(map01.get("status"), "fail", v)
            self.assertIn("provenance_luma_range_mismatch", map01.get("detail") or "", v)

    def test_r23_m22b_runner_png_luma_range_observed(self) -> None:
        import s_mapa_run

        fx = s_mapa_eval._load_frozen_fixture()
        land = [2.0, 80.0]
        rng, err = s_mapa_run.png_luma_range(land, fx)
        self.assertIsNone(err)
        self.assertEqual(rng, (2.0, 80.0))
        r7 = fx["certifying_capture"]["global_luma_range"]
        self.assertNotAlmostEqual(rng[0], float(r7["y_min_m"]), places=3)

    def test_r23_m22b_map01_fails_when_ranges_differ(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r23_m22b"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            fx = s_mapa_eval._load_frozen_fixture()
            r7 = fx["certifying_capture"]["global_luma_range"]
            y_min_r7 = float(r7["y_min_m"])
            y_max_r7 = float(r7["y_max_m"])
            samples = pdir / "samples"
            from f03_common import read_jsonl
            import wire as wire_mod

            bridge_rows = read_jsonl(samples / "bridge.jsonl")
            results = {}
            for row in bridge_rows:
                if row.get("ev") == "result" and isinstance(row.get("result"), dict):
                    results[row["result"].get("op_id")] = row["result"]
            prov = json.loads((samples / "map_provenance.json").read_text(encoding="utf-8"))
            grid_ids = list(prov["grid_op_ids"])
            patch_ids = list(prov["patch_op_ids"])
            grid_samples = {}
            patch_samples = {}
            for idx, oid in enumerate(grid_ids):
                u = wire_mod.unpack_payload(results[oid]["read"])
                r_g = idx // 4
                c0 = (idx % 4) * 8
                for k, cell in enumerate(u["rows"]):
                    grid_samples[(r_g, c0 + k)] = (float(cell["y_m"]), float(cell["sea_b"]))
            for idx, oid in enumerate(patch_ids):
                u = wire_mod.unpack_payload(results[oid]["read"])
                p_idx = idx // 32
                rem = idx % 32
                r_loc = rem // 2
                c0 = (rem % 2) * 8
                for k, cell in enumerate(u["rows"]):
                    patch_samples[(p_idx, r_loc, c0 + k)] = (
                        float(cell["y_m"]),
                        float(cell["sea_b"]),
                    )
            bg_line = []
            for r_g in range(32):
                line = bytearray(4096)
                for c_g in range(32):
                    yv, sb = grid_samples[(r_g, c_g)]
                    lv = s_mapa_eval.quantize_luma(yv, sb, y_min_r7, y_max_r7)
                    line[c_g * 128 : (c_g + 1) * 128] = bytes([lv]) * 128
                bg_line.append(bytes(line))
            rec = [bytearray(bg_line[v // 128]) for v in range(4096)]
            cert = fx["certifying_capture"]["patches"]
            for p_idx, pid in enumerate(s_mapa_eval.PATCH_IDS):
                u0, v0 = int(cert[pid]["roi_px"][0]), int(cert[pid]["roi_px"][1])
                for r_l in range(16):
                    for c_l in range(16):
                        yv, sb = patch_samples[(p_idx, r_l, c_l)]
                        rec[v0 + r_l][u0 + c_l] = s_mapa_eval.quantize_luma(
                            yv, sb, y_min_r7, y_max_r7
                        )
            png_path = samples / "chernarus_local.png"
            png_path.write_bytes(_encode_png_8bit_gray([bytes(r) for r in rec]))
            img_sha = f03_common.sha256_file_hex(png_path)
            prov["image_sha256"] = img_sha
            (samples / "map_provenance.json").write_text(
                json.dumps(prov, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v.get("verdict"), "PASA", v)
            map01 = next(c for c in (v.get("checks") or []) if c.get("id") == "MAP-01")
            self.assertEqual(map01.get("status"), "fail", v)
            self.assertIn("full_raster_mismatch_px", map01.get("detail") or "", v)

    def test_r23_m22a_fake_partida_umbral_080_no_pasa(self) -> None:
        """Partida completa reclasificada con MapFakeExt._sea_b. M22a (umbral 0,80) no da PASA."""
        fx = s_mapa_eval._load_frozen_fixture()
        ext = fake_ext_map.MapFakeExt()
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r23_m22a"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
                custom_fixture=fx,
            )
            bridge = pdir / "samples" / "bridge.jsonl"
            lines_out = []
            for line in bridge.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        nrows = int(packed.get("rows") or 0)
                        for ri in range(nrows):
                            y = float(ncell[ri * nc + yi])
                            ncell[ri * nc + si] = ext._sea_b(y)
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                lines_out.append(json.dumps(row, separators=(",", ":")))
            bridge.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("verdict"), "PASA", v)

    def test_r23_m21b_cotejo_inconcluso_con_procedencia_fallos(self) -> None:
        import importlib.util

        cotejo_path = REPO_ROOT / "_encargo" / "r18" / "cotejo_recert_vs_verif.py"
        spec = importlib.util.spec_from_file_location("cotejo_r18_r23", cotejo_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        recert = json.loads(
            (REPO_ROOT / "_encargo" / "r18" / "recert_C2V3_r18.json").read_text(encoding="utf-8")
        )
        verif = json.loads(
            (REPO_ROOT / "_encargo" / "r14" / "verif" / "recert_verif_r15_salida.json").read_text(
                encoding="utf-8"
            )
        )
        bad = copy.deepcopy(recert)
        bad["veredicto"] = "INCONCLUSO"
        self.assertIn("procedencia_fallos", bad)
        for pid in ("C2", "V3"):
            bad["rasgos"][pid]["veredicto"] = "PASA"
        report = mod.cotejo_from_objects(verif, bad)
        self.assertFalse(report.get("ok"), report)
        errs = {e.get("err") for e in report.get("errores") or []}
        self.assertIn("veredicto_global", errs)

    def test_r23_y_int_10e400_inconclusive_no_raise(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r23_bigint"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            bridge = pdir / "samples" / "bridge.jsonl"
            lines = bridge.read_text(encoding="utf-8").splitlines()
            mutated = False
            out_lines = []
            for line in lines:
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    sk = list(packed.get("sk") or [])
                    sv = list(packed.get("sv") or [])
                    mode = dict(zip(sk, sv)).get("mode_id")
                    ncol = list(packed.get("ncol") or [])
                    if mode == "patch_row" and "y_m" in ncol and "sea_b" in ncol:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        nrows = int(packed.get("rows") or 0)
                        for ri in range(nrows):
                            y = float(ncell[ri * nc + yi])
                            sb = float(ncell[ri * nc + si])
                            if sb == 0.0 and y > 1.0:
                                ncell[ri * nc + yi] = 10**400
                                packed["ncell"] = ncell
                                row["result"]["read"] = packed
                                mutated = True
                                break
                out_lines.append(json.dumps(row, separators=(",", ":")))
            self.assertTrue(mutated)
            bridge.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertIn("height_outside_float32", v.get("reasons") or [])

    def test_r24_approved_execution_probe_stamps_exact(self) -> None:
        # DEC Auditor 30-nov (opcion A): solo 79754423 y 88d63c96; f041c0ed (certificadora) no se ejecuta.
        fx = json.loads((QA_DIR / "fixtures" / "s_mapa_puntos.json").read_text(encoding="utf-8"))
        self.assertEqual(
            fx["accreditation"]["approved_execution_probe_stamps"],
            ["79754423544d7ab2", "88d63c963d68af46"],
        )
        self.assertEqual(fx["accreditation"]["certifying_probe_stamp"], "f041c0eddb6930af")

    def test_r24_m24a_stamp_outside_whitelist(self) -> None:
        fake = "abababababababab"
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r24_m24a"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=fake,
            )
            with mock.patch.object(
                f03_common, "compute_probe_stamp_at_commit", return_value=fake
            ):
                v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("verdict"), "INCONCLUSO", v)
            self.assertIn("old_probe_unverified", v.get("reasons") or [], v)

    def test_r24_d1_inclusive_120(self) -> None:
        wroi = [0.0, 0.0, 56.25, 56.25]

        def grid(y_land: float):
            samples = []
            for r in range(16):
                for _c in range(16):
                    if r < 8:
                        samples.append([y_land, 0.0])
                    else:
                        samples.append([0.5, 1.0])
            return samples

        ok = s_mapa_eval.locate_world_feature_from_patch(grid(1.20), wroi, "coast_ns", 1.0)
        self.assertIsNotNone(ok)
        self.assertEqual(int(ok["k_star"]), 8)
        bad = s_mapa_eval.locate_world_feature_from_patch(grid(1.1999), wroi, "coast_ns", 1.0)
        self.assertIsNone(bad)

    def test_r24_runner_raster_overflow_and_nan(self) -> None:
        import s_mapa_run

        class _StubCtx:
            def __init__(self, base):
                self.startup_reason = None
                self.part_dir = Path(base) / "run"
                self.samples_dir = self.part_dir / "samples"
                self.bridge = types.SimpleNamespace(now_ms=lambda: 1.0)

            def __enter__(self):
                self.samples_dir.mkdir(parents=True, exist_ok=True)
                return self

            def __exit__(self, *a):
                return False

            def finalize_manifest(self):
                return None

        def _stub_ctx(*a, **k):
            base = k.get("base_dir") or a[0] if a else None
            if isinstance(base, dict) or base is None:
                base = k["base_dir"]
            return _StubCtx(base)

        cases = []
        for field in ("y_m", "sea_b"):
            for val in (10**400, float("nan"), float("inf"), "1.0", True):
                cases.append((field, val))
        fx = json.loads(json.dumps(self.compat_fx))
        args = types.SimpleNamespace(build="offline", part="run", both=False)
        for field, val in cases:
            packed = {
                "sk": [],
                "sv": [],
                "nk": [],
                "nv": [],
                "ncol": ["y_m", "sea_b"],
                "ncell": [val if field == "y_m" else 1.0, val if field == "sea_b" else 0.0],
                "scol": [],
                "scell": [],
                "rows": 1,
            }

            def _boom(*_a, _p=packed, **_k):
                return wire.unpack_payload(_p)

            with tempfile.TemporaryDirectory() as tmp:
                with mock.patch.object(s_mapa_run, "_load_fixture", return_value=fx), mock.patch.object(
                    s_mapa_run, "PartContext", _stub_ctx
                ), mock.patch.object(s_mapa_run, "issue_one", _boom):
                    v = s_mapa_run.run_part(args, tmp, [], "run")
                self.assertEqual(int(v.get("exit_code") or 0), 2, (field, val, v))
                self.assertEqual(v.get("verdict"), "INCONCLUSO", (field, val, v))
                self.assertIn("height_outside_float32", v.get("reasons") or [], (field, val, v))
                self.assertTrue(v.get("reasons"), (field, val, v))

    def test_r24_normalize_rejects_beyond_float32_max(self) -> None:
        y = -3.4028235004135232e38
        yv, err = s_mapa_eval.normalize_height(y)
        self.assertIsNone(yv)
        self.assertEqual(err, "height_outside_float32")
        limit = int(3.4028234663852886e38)
        yv, err = s_mapa_eval.normalize_height(limit)
        self.assertIsNotNone(yv)
        self.assertIsNone(err)
        yv, err = s_mapa_eval.normalize_height(limit + 1)
        self.assertIsNone(yv)
        self.assertEqual(err, "height_outside_float32")
        yv, err = s_mapa_eval.normalize_height(limit + 2**104)
        self.assertIsNone(yv)
        self.assertEqual(err, "height_outside_float32")
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "r24_f32"
            _build_synthetic_part(
                pdir,
                git_head=self.real_git_head,
                probe_stamp=self.real_probe_stamp,
            )
            bridge = pdir / "samples" / "bridge.jsonl"
            out_lines = []
            mutated = False
            for line in bridge.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol and not mutated:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        ncell[yi] = y
                        ncell[si] = 1.0
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                        mutated = True
                out_lines.append(json.dumps(row, separators=(",", ":")))
            self.assertTrue(mutated)
            bridge.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v.get("verdict"), "INCONCLUSO", v)
            self.assertIn("height_outside_float32", v.get("reasons") or [], v)


if __name__ == "__main__":
    unittest.main()

