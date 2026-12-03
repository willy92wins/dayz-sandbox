#!/usr/bin/env python3
"""Runner de la sonda S-burbuja (H0/H1, brief 2026-12-01).

Sin backend ni producto: la sonda (`qa/probe/DayZSandbox_QA_Burb`) lleva
el guion sola por tiempo. Este runner arranca servidor y cliente
DayZDiag (modo `--real`, via `f2p_server_ctl.ps1`), espera a que la
sonda termine, lee las lineas `[DSBX_BURB_C]` del script log del cliente
y `[DSBX_BURB_S]` del servidor, ancla cada reloj (tick del proceso) al
monotonico del arnes por la hora de llegada de cada linea (mediana de
llegada - tick; la incertidumbre es el residuo maximo tras la mediana),
monta la evidencia del contrato `qa/BURB_EVIDENCIA.md` y llama a
`burb_eval.evaluate` -> `informe.json`. En `--dry` un mundo falso en
proceso genera las mismas lecturas con reloj virtual.

Si el servidor avisa `kind=server_missing` (un marcador dejo de existir
en el servidor), la sonda no vale: el runner deja la evidencia, fuerza
`informe.json` a INVALIDO con `server_marker_missing` y sale con 2.

Solo biblioteca estandar en los imports estaticos (gate
`qa/tests/test_stdlib_only.py`); `burb_eval` se carga por ruta.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

QA_DIR = Path(__file__).resolve().parent.parent
DEV_ROOT = QA_DIR.parent
REPO_ROOT = DEV_ROOT.parent
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _load_file_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_BURB_EVAL = None


def burb_eval():
    global _BURB_EVAL
    if _BURB_EVAL is None:
        _BURB_EVAL = _load_file_module("burb_eval_runner", QA_DIR / "burb_eval.py")
    return _BURB_EVAL


# ---------------------------------------------------------------------------
# Geometria y guion (espejo de la sonda Enforce; unica fuente en seco)
# ---------------------------------------------------------------------------

DISTANCES_M = (500, 1000, 1500, 2000, 3000, 5000)
P0_X = 2800.0
P0_Z = 9900.0
FAKE_SURFACE_Y = 315.0
STOP_DUR_MS = 20000.0
STOP_STRIDE_MS = 22000.0
FIRST_ARRIVE_MS = 10000.0
N2_GAP_MS = 1000.0
N2_DUR_MS = 31000.0
SAMPLE_MS = 250.0


def marker_id(d_m: int) -> str:
    return "m_%d" % d_m


def marker_pos(d_m: int, surface_y: float = FAKE_SURFACE_Y) -> list:
    return [P0_X + float(d_m), surface_y, P0_Z]


def cam_pos(d_m: int, surface_y: float = FAKE_SURFACE_Y) -> list:
    pos = marker_pos(d_m, surface_y)
    return [pos[0], pos[1] + 30.0, pos[2]]


def stop_id(hyp: str, d_m: int) -> str:
    return "%s_%d" % (hyp, d_m)


def _utc_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(
        (json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8"))


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    Path(path).write_bytes(text.encode("utf-8"))


def git_provenance(repo_root: Path):
    def _git(*args):
        return subprocess.run(
            ["git", "-c", "safe.directory=%s" % Path(repo_root).as_posix(),
             "-C", str(repo_root), *args],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30)
    try:
        head = _git("rev-parse", "HEAD")
        if head.returncode != 0:
            return None, True
        dirty = _git("status", "--porcelain")
        return head.stdout.strip(), bool(dirty.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return None, True


# ---------------------------------------------------------------------------
# Mundo falso (modo --dry)
# ---------------------------------------------------------------------------

class FakeWorld:
    """Mundo falso: latencias por hipotesis/distancia y fallos de negativos.

    `h0_lat`/`h1_lat`: d_m -> latencia ms o None (nunca existe).
    Fallos: `n1_exists` (el borrado se ve), `n2_never` (5 km no
    desaparece), `n3_drift_m` (deriva del cuerpo en una muestra).
    """

    def __init__(self, *, h0_lat, h1_lat, n2_disappear_ms=5000.0,
                 n1_exists=False, n2_never=False, n3_drift_m=0.0):
        self.h0_lat = dict(h0_lat)
        self.h1_lat = dict(h1_lat)
        self.n2_disappear_ms = n2_disappear_ms
        self.n1_exists = bool(n1_exists)
        self.n2_never = bool(n2_never)
        self.n3_drift_m = float(n3_drift_m)

    def scenario(self) -> dict:
        markers = []
        for i, d in enumerate(DISTANCES_M):
            markers.append({
                "marker_id": marker_id(d), "d_m": d, "pos_m": marker_pos(d),
                "barrel_net_id": [10000 + d, 1],
                "fireplace_net_id": [20000 + d, 1]})
        setup = {
            "p0_m": [P0_X, FAKE_SURFACE_Y, P0_Z],
            "markers": markers,
            "deleted_marker": {
                "marker_id": "n1_deleted", "d_m": 500,
                "barrel_net_id": [9001, 2], "fireplace_net_id": [9002, 2],
                "t_created_ms": 1000.0, "t_deleted_ms": 2000.0}}
        stops = []
        samples = []
        spec_calls = []
        k = 0
        for hyp, lat_map in (("H0", self.h0_lat), ("H1", self.h1_lat)):
            for d in DISTANCES_M:
                t_arr = FIRST_ARRIVE_MS + k * STOP_STRIDE_MS
                t_end = t_arr + STOP_DUR_MS
                sid = stop_id(hyp, d)
                stops.append({
                    "stop_id": sid, "hypothesis": hyp, "d_m": d,
                    "marker_id": marker_id(d), "cam_pos_m": cam_pos(d),
                    "t_arrive_ms": t_arr, "t_end_ms": t_end})
                lat = lat_map[d]
                n_steps = int(STOP_DUR_MS / SAMPLE_MS)
                for i in range(n_steps + 1):
                    dt = i * SAMPLE_MS
                    exists = lat is not None and dt >= lat
                    samples.append({
                        "t_ms": t_arr + dt, "phase": sid,
                        "markers": {
                            marker_id(d): {
                                "barrel_net_id": [10000 + d, 1],
                                "barrel_exists": exists,
                                "fireplace_net_id": [20000 + d, 1],
                                "fireplace_exists": exists},
                            "n1_deleted": {
                                "barrel_net_id": [9001, 2],
                                "barrel_exists": self.n1_exists,
                                "fireplace_net_id": [9002, 2],
                                "fireplace_exists": False}}})
                if hyp == "H1":
                    j = 0
                    while j * 500.0 <= STOP_DUR_MS:
                        spec_calls.append({
                            "t_ms": t_arr + j * 500.0, "phase": sid,
                            "pos_m": cam_pos(d)})
                        j += 1
                k += 1
        h0_5k_visible = self.h0_lat[5000] is not None
        n2_hold = None
        if not h0_5k_visible:
            t_off = FIRST_ARRIVE_MS + 12 * STOP_STRIDE_MS - (
                STOP_STRIDE_MS - STOP_DUR_MS) + N2_GAP_MS
            # t_off = fin de H1_5000 + N2_GAP_MS
            t_h1_5k_end = FIRST_ARRIVE_MS + 11 * STOP_STRIDE_MS + STOP_DUR_MS
            t_off = t_h1_5k_end + N2_GAP_MS
            t_n2_end = t_off + N2_DUR_MS
            n2_hold = {"marker_id": "m_5000", "cam_pos_m": cam_pos(5000),
                       "t_stop_spectator_ms": t_off, "t_end_ms": t_n2_end}
            n_steps = int(N2_DUR_MS / SAMPLE_MS)
            for i in range(n_steps + 1):
                dt = i * SAMPLE_MS
                if self.n2_never:
                    exists = True
                else:
                    exists = dt < float(self.n2_disappear_ms)
                samples.append({
                    "t_ms": t_off + dt, "phase": "n2_hold",
                    "markers": {"m_5000": {
                        "barrel_net_id": [15000, 1], "barrel_exists": exists,
                        "fireplace_net_id": [25000, 1],
                        "fireplace_exists": exists}}})
        t_end_all = stops[-1]["t_end_ms"]
        if n2_hold is not None:
            t_end_all = n2_hold["t_end_ms"]
        body = []
        t = FIRST_ARRIVE_MS - 1000.0
        idx = 0
        while t <= t_end_all + 1000.0:
            pos = [P0_X, FAKE_SURFACE_Y, P0_Z]
            if self.n3_drift_m and idx == 100:
                pos = [P0_X + self.n3_drift_m, FAKE_SURFACE_Y, P0_Z]
            body.append({"t_ms": float(t), "pos_m": pos})
            t += 1000.0
            idx += 1
        return {"setup": setup, "stops": {"stops": stops, "n2_hold": n2_hold},
                "client_samples": samples, "spectator_calls": spec_calls,
                "server_body": body, "server_missing": []}


def world_h0_wins() -> FakeWorld:
    lat = {500: 0.0, 1000: 250.0, 1500: 500.0, 2000: 750.0,
           3000: 1250.0, 5000: 2000.0}
    return FakeWorld(h0_lat=lat, h1_lat=dict(lat))


def world_h1_wins() -> FakeWorld:
    h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None,
          3000: None, 5000: None}
    h1 = {500: 0.0, 1000: 500.0, 1500: 1000.0, 2000: 1500.0,
          3000: 2250.0, 5000: 3000.0}
    return FakeWorld(h0_lat=h0, h1_lat=h1, n2_disappear_ms=12500.0)


def world_none() -> FakeWorld:
    h0 = {500: 0.0, 1000: 250.0, 1500: None, 2000: None,
          3000: None, 5000: None}
    return FakeWorld(h0_lat=h0, h1_lat=dict(h0), n2_disappear_ms=0.0)


# ---------------------------------------------------------------------------
# Montaje de evidencia + evaluacion (comun a seco y real)
# ---------------------------------------------------------------------------

def build_manifest(*, git_head, git_dirty, probe_sha, dayz_version,
                   mod_server, mod_client, network_ranges, dry,
                   clock_anchor=None) -> dict:
    manifest = {
        "schema": "dsbx-burb-evidence/1",
        "git_head": git_head,
        "git_dirty": bool(git_dirty),
        "build": "diag",
        "dayz_version": dayz_version,
        "pbo_sha256": {"probe": probe_sha},
        "mods": {"server": mod_server, "client": mod_client},
        "map": "chernarusplus",
        "network_ranges": network_ranges,
        "started_utc": _utc_iso(),
        "t0_ms": 0.0}
    if dry:
        manifest["dry"] = True
    if clock_anchor is not None:
        manifest["clock_anchor_ms"] = clock_anchor
    return manifest


def emit_and_evaluate(out_dir: Path, scenario: dict, manifest: dict) -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(out_dir / "manifest.json", manifest)
    write_json(out_dir / "setup.json", scenario["setup"])
    write_json(out_dir / "stops.json", scenario["stops"])
    write_jsonl(out_dir / "client_samples.jsonl", scenario["client_samples"])
    write_jsonl(out_dir / "spectator_calls.jsonl", scenario["spectator_calls"])
    write_jsonl(out_dir / "server_body.jsonl", scenario["server_body"])
    report = burb_eval().evaluate(out_dir)
    missing = scenario.get("server_missing") or []
    blind = not scenario.get("control_seen", True)
    if missing or blind:
        report = dict(report)
        report["status"] = "INVALIDO"
        report["winner"] = None
        report["result_text"] = "sonda invalida"
        report["exit_code"] = 2
        reasons = list(report.get("invalid_reasons") or [])
        for mid in missing:
            reasons.append("server_marker_missing:%s" % mid)
        if blind:
            reasons.append("control_positivo_no_visto")
        report["invalid_reasons"] = reasons
    write_json(out_dir / "informe.json", report)
    return report


def run_dry(out_dir: Path, *, world: FakeWorld | None = None) -> dict:
    world = world if world is not None else world_h1_wins()
    head, _dirty = git_provenance(REPO_ROOT)
    probe_src = QA_DIR / "probe" / "DayZSandbox_QA_Burb" / "config.cpp"
    manifest = build_manifest(
        git_head=head or "0" * 40, git_dirty=False,
        probe_sha=sha256_file(probe_src) if probe_src.is_file() else "0" * 64,
        dayz_version="dry-sin-dayz",
        mod_server="@DayZSandbox_QA_Burb", mod_client="@DayZSandbox_QA_Burb",
        network_ranges={"networkRangeFar": None,
                        "networkRangeDistantEffect": None},
        dry=True,
        clock_anchor={"client_offset_ms": 0.0, "server_offset_ms": 0.0,
                      "client_residual_ms": 0.0, "server_residual_ms": 0.0})
    return emit_and_evaluate(Path(out_dir), world.scenario(), manifest)


# ---------------------------------------------------------------------------
# Modo real: logs de la sonda -> escenario
# ---------------------------------------------------------------------------

_RE_SETUP = re.compile(
    r"\[DSBX_BURB_S\] kind=setup tick_ms=(?P<tick>\d+) p0=(?P<p0>[-\d.,]+) "
    r"t_created_ms=(?P<tc>\d+) t_deleted_ms=(?P<td>\d+)(?P<rest>.*)")
_RE_BODY = re.compile(
    r"\[DSBX_BURB_S\] kind=body tick_ms=(?P<tick>\d+) pos=(?P<pos>[-\d.,]+)")
_RE_MISSING = re.compile(
    r"\[DSBX_BURB_S\] kind=server_missing tick_ms=(?P<tick>\d+) marker=(?P<mid>\S+)")
_RE_ARRIVE = re.compile(
    r"\[DSBX_BURB_C\] kind=arrive tick_ms=(?P<tick>\d+) stop=(?P<stop>\S+) "
    r"marker=(?P<mid>\S+) cam=(?P<cam>[-\d.,]+) mpos=(?P<mpos>[-\d.,]+)")
_RE_SAMPLE = re.compile(
    r"\[DSBX_BURB_C\] kind=sample tick_ms=(?P<tick>\d+) phase=(?P<phase>\S+) "
    r"marker=(?P<mid>\S+) b=(?P<b>\d) f=(?P<f>\d) db=(?P<db>\d) df=(?P<df>\d) "
    r"bid=(?P<bid>[-\d,]+) fid=(?P<fid>[-\d,]+) "
    r"dbid=(?P<dbid>[-\d,]+) dfid=(?P<dfid>[-\d,]+)")
_RE_SPEC = re.compile(
    r"\[DSBX_BURB_C\] kind=spectator tick_ms=(?P<tick>\d+) "
    r"phase=(?P<phase>\S+) pos=(?P<pos>[-\d.,]+)")
_RE_STOP_END = re.compile(
    r"\[DSBX_BURB_C\] kind=stop_end tick_ms=(?P<tick>\d+) stop=(?P<stop>\S+)")
_RE_N2_START = re.compile(
    r"\[DSBX_BURB_C\] kind=n2_start tick_ms=(?P<tick>\d+) cam=(?P<cam>[-\d.,]+)")
_RE_N2_END = re.compile(r"\[DSBX_BURB_C\] kind=n2_end tick_ms=(?P<tick>\d+)")
_RE_DONE = re.compile(r"\[DSBX_BURB_C\] kind=done tick_ms=(?P<tick>\d+)")


def _vec(txt: str) -> list:
    return [float(v) for v in txt.split(",")]


def _pair(txt: str) -> list:
    parts = txt.split(",")
    return [int(parts[0]), int(parts[1])]


def _anchor(pairs) -> tuple:
    """(offset, residual) por mediana de llegada - tick."""
    if not pairs:
        return 0.0, 0.0
    diffs = [arr - tick for tick, arr in pairs]
    offset = float(statistics.median(diffs))
    residual = max(abs(d - offset) for d in diffs)
    return offset, float(residual)


class LogTail:
    """Lee lineas nuevas de los script_*.log de un perfil."""

    def __init__(self, profile: str):
        self.profile = Path(profile) if profile else None
        self.offsets: dict = {}
        self.stale = set()
        if self.profile and self.profile.is_dir():
            self.stale = {p.name for p in self.profile.glob("script_*.log")}

    def poll(self, now_ms: float) -> list:
        events = []
        if not self.profile or not self.profile.is_dir():
            return events
        for path in sorted(self.profile.glob("script_*.log")):
            if path.name in self.stale:
                continue
            try:
                data = path.read_bytes()
            except OSError:
                continue
            start = self.offsets.get(path.name, 0)
            if len(data) < start:
                start = 0
            # Solo lineas enteras: la ultima puede estar a medio escribir.
            end = data.rfind(b"\n") + 1
            if end <= start:
                continue
            chunk = data[start:end]
            self.offsets[path.name] = end
            text = chunk.decode("utf-8", errors="replace")
            for line in text.splitlines():
                if "(E): @" in line and "DayZSandbox_QA_Burb/" in line:
                    raise RuntimeError("la sonda no compila: " + line.strip())
                if "[DSBX_BURB_" in line:
                    events.append((line, now_ms))
        return events


def scenario_from_logs(client_events, server_events) -> tuple:
    """Eventos (linea, llegada_ms) -> (escenario, anclas)."""
    c_pairs = []
    s_pairs = []
    for line, arr in client_events:
        m = re.search(r"tick_ms=(\d+)", line)
        if m:
            c_pairs.append((float(m.group(1)), arr))
    for line, arr in server_events:
        m = re.search(r"tick_ms=(\d+)", line)
        if m:
            s_pairs.append((float(m.group(1)), arr))
    c_off, c_res = _anchor(c_pairs)
    s_off, s_res = _anchor(s_pairs)

    def ct(tick: float) -> float:
        return float(tick) + c_off

    def st(tick: float) -> float:
        return float(tick) + s_off

    setup = None
    body = []
    missing = []
    for line, _arr in server_events:
        m = _RE_SETUP.search(line)
        if m:
            ids = {}
            for tok in m.group("rest").split():
                if "=" in tok and "," in tok and not tok.startswith("pos="):
                    key, val = tok.split("=", 1)
                    parts = [int(v) for v in val.split(",")]
                    if len(parts) == 4:
                        ids[key] = parts
            markers = []
            for d in DISTANCES_M:
                mid = marker_id(d)
                vals = ids[mid]
                markers.append({
                    "marker_id": mid, "d_m": d, "pos_m": marker_pos(d, _vec(m.group("p0"))[1]),
                    "barrel_net_id": vals[0:2], "fireplace_net_id": vals[2:4]})
            dv = ids["n1_deleted"]
            setup = {
                "p0_m": _vec(m.group("p0")), "markers": markers,
                "deleted_marker": {
                    "marker_id": "n1_deleted", "d_m": 500,
                    "barrel_net_id": dv[0:2], "fireplace_net_id": dv[2:4],
                    "t_created_ms": st(float(m.group("tc"))),
                    "t_deleted_ms": st(float(m.group("td")))}}
            continue
        m = _RE_BODY.search(line)
        if m:
            body.append({"t_ms": st(float(m.group("tick"))),
                         "pos_m": _vec(m.group("pos"))})
            continue
        m = _RE_MISSING.search(line)
        if m and m.group("mid") not in missing:
            missing.append(m.group("mid"))

    stops = []
    stop_by_id = {}
    samples = []
    spec_calls = []
    n2 = None
    n2_start_tick = None
    for line, _arr in client_events:
        m = _RE_ARRIVE.search(line)
        if m:
            sid = m.group("stop")
            hyp = sid.split("_", 1)[0]
            d_m = int(sid.split("_", 1)[1])
            rec = {"stop_id": sid, "hypothesis": hyp, "d_m": d_m,
                   "marker_id": m.group("mid"), "cam_pos_m": _vec(m.group("cam")),
                   "t_arrive_ms": ct(float(m.group("tick"))), "t_end_ms": None}
            stops.append(rec)
            stop_by_id[sid] = rec
            continue
        m = _RE_STOP_END.search(line)
        if m and m.group("stop") in stop_by_id:
            stop_by_id[m.group("stop")]["t_end_ms"] = ct(float(m.group("tick")))
            continue
        m = _RE_SAMPLE.search(line)
        if m:
            mid = m.group("mid")
            markers = {mid: {
                "barrel_net_id": _pair(m.group("bid")),
                "barrel_exists": m.group("b") == "1",
                "fireplace_net_id": _pair(m.group("fid")),
                "fireplace_exists": m.group("f") == "1"}}
            if m.group("phase") != "n2_hold":
                markers["n1_deleted"] = {
                    "barrel_net_id": _pair(m.group("dbid")),
                    "barrel_exists": m.group("db") == "1",
                    "fireplace_net_id": _pair(m.group("dfid")),
                    "fireplace_exists": m.group("df") == "1"}
            samples.append({"t_ms": ct(float(m.group("tick"))),
                            "phase": m.group("phase"), "markers": markers})
            continue
        m = _RE_SPEC.search(line)
        if m:
            spec_calls.append({"t_ms": ct(float(m.group("tick"))),
                               "phase": m.group("phase"),
                               "pos_m": _vec(m.group("pos"))})
            continue
        m = _RE_N2_START.search(line)
        if m:
            n2_start_tick = float(m.group("tick"))
            n2 = {"marker_id": "m_5000", "cam_pos_m": _vec(m.group("cam")),
                  "t_stop_spectator_ms": ct(n2_start_tick), "t_end_ms": None}
            continue
        m = _RE_N2_END.search(line)
        if m and n2 is not None:
            n2["t_end_ms"] = ct(float(m.group("tick")))
            continue
    if setup is None:
        setup = {"p0_m": [P0_X, FAKE_SURFACE_Y, P0_Z], "markers": [],
                 "deleted_marker": {}}
    scenario = {"setup": setup,
                "stops": {"stops": stops, "n2_hold": n2},
                "client_samples": samples, "spectator_calls": spec_calls,
                "server_body": body, "server_missing": missing}
    # Control positivo: si el cliente no ve ni lo que tiene al lado, "no existe" no significa nada.
    scenario["control_seen"] = any(re.search(r"kind=control .*seen=1", line) for line, _arr in client_events)
    anchor = {"client_offset_ms": c_off, "server_offset_ms": s_off,
              "client_residual_ms": c_res, "server_residual_ms": s_res}
    return scenario, anchor


def parse_network_ranges(cfg_path) -> dict:
    ranges = {"networkRangeFar": None, "networkRangeDistantEffect": None}
    if not cfg_path:
        return ranges
    try:
        text = Path(cfg_path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ranges
    for key in ("networkRangeClose", "networkRangeNear",
                "networkRangeFar", "networkRangeDistantEffect"):
        m = re.search(key + r"\s*=\s*([0-9.]+)", text)
        if m:
            ranges[key] = float(m.group(1))
    return ranges


def _server_ctl(args: list, timeout_s: float = 300.0) -> list:
    cmd = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
           "-File", str(args[0])] + [str(a) for a in args[1:]]
    out = subprocess.run(cmd, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=timeout_s)
    if out.returncode != 0:
        raise RuntimeError("f2p_server_ctl rc=%s: %s"
                           % (out.returncode, (out.stderr or out.stdout)[:500]))
    found = []
    for line in (out.stdout or "").splitlines():
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and "pid" in data:
            found.append(data)
    return found


def place_spawn(work: Path) -> None:
    """El cuerpo aparece en P0, en la copia de la mision: sin esto salia en la costa, a 8 km de los marcadores."""
    call = 'CreatePlayer( identity, characterName, pos, 0, "NONE" )'
    inits = list((work / "mission" / "mpmissions").glob("*/init.c"))
    if len(inits) != 1:
        raise RuntimeError("se esperaba un init.c en la copia de la mision: %s" % inits)
    text = inits[0].read_bytes().decode("utf-8")
    if text.count(call) != 1:
        raise RuntimeError("init.c sin la llamada esperada a CreatePlayer")
    point = "Vector(%.1f, GetGame().SurfaceY(%.1f, %.1f), %.1f)" % (P0_X, P0_X, P0_Z, P0_Z)
    inits[0].write_bytes(text.replace(call, call.replace(" pos,", " %s," % point)).encode("utf-8"))


def run_real(args) -> dict:
    out_dir = Path(args.out)
    work = Path(args.work_root)
    work.mkdir(parents=True, exist_ok=True)
    ctl = Path(args.server_ctl)
    state = {"server": {"pid": 0, "start_time": ""},
             "client": {"pid": 0, "start_time": ""}}

    def _write_pids():
        (work / "burb_pids_final.json").write_text(
            json.dumps(state, ensure_ascii=False) + "\n",
            encoding="utf-8", newline="\n")

    def _ctl(action):
        found = _server_ctl([
            ctl, "-Action", action,
            "-ServerExe", args.server_exe, "-ServerArgs", args.server_args,
            "-WorkingDir", args.working_dir, "-ProfileDir", args.server_profile,
            "-ServerPid", str(state["server"]["pid"]),
            "-ServerStart", state["server"]["start_time"],
            "-ClientExe", args.client_exe, "-ClientArgs", args.client_args,
            "-ClientWorkingDir", args.working_dir,
            "-ClientPid", str(state["client"]["pid"]),
            "-ClientStart", state["client"]["start_time"],
            "-ClientProfileDir", args.client_profile,
            "-ClientMods", args.mod_client,
            "-Port", str(args.port)])
        if action == "start" and found:
            state["server"] = {"pid": int(found[0].get("pid") or 0),
                               "start_time": str(found[0].get("start_time") or "")}
            if len(found) > 1:
                state["client"] = {"pid": int(found[1].get("pid") or 0),
                                   "start_time": str(found[1].get("start_time") or "")}
        _write_pids()
        return found

    head = args.git_head
    dirty = bool(args.git_dirty)
    if not head:
        head, dirty = git_provenance(REPO_ROOT)
    manifest = build_manifest(
        git_head=head or "0" * 40, git_dirty=dirty,
        probe_sha=sha256_file(Path(args.probe_pbo)) if args.probe_pbo else "0" * 64,
        dayz_version=args.dayz_version or "DayZDiag",
        mod_server=args.mod_server, mod_client=args.mod_client,
        network_ranges=parse_network_ranges(args.server_cfg), dry=False)

    t0 = time.monotonic()

    def now_ms() -> float:
        return (time.monotonic() - t0) * 1000.0

    client_tail = LogTail(args.client_profile)
    server_tail = LogTail(args.server_profile)
    client_events: list = []
    server_events: list = []
    try:
        place_spawn(work)
        _ctl("start")
        deadline = time.monotonic() + 900.0
        done = False
        while time.monotonic() < deadline and not done:
            client_events.extend(client_tail.poll(now_ms()))
            server_events.extend(server_tail.poll(now_ms()))
            for line, _arr in client_events:
                if _RE_DONE.search(line):
                    done = True
            if not done:
                time.sleep(0.5)
        scenario, anchor = scenario_from_logs(client_events, server_events)
        manifest["clock_anchor_ms"] = anchor
        return emit_and_evaluate(out_dir, scenario, manifest)
    finally:
        try:
            _ctl("stop")
        except Exception:
            pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Runner de la sonda S-burbuja (H0/H1).")
    p.add_argument("--dry", action="store_true", help="mundo falso, sin DayZ")
    p.add_argument("--real", action="store_true", help="DayZDiag real")
    p.add_argument("--out", required=True, help="carpeta de evidencia (nueva)")
    p.add_argument("--work-root", default="", help="carpeta de trabajo (real)")
    p.add_argument("--server-ctl", default=str(QA_DIR / "live" / "f2p_server_ctl.ps1"))
    p.add_argument("--server-exe", default="")
    p.add_argument("--server-args", default="")
    p.add_argument("--client-exe", default="")
    p.add_argument("--client-args", default="")
    p.add_argument("--working-dir", default="")
    p.add_argument("--server-profile", default="")
    p.add_argument("--client-profile", default="")
    p.add_argument("--server-cfg", default="")
    p.add_argument("--probe-pbo", default="")
    p.add_argument("--mod-server", default="")
    p.add_argument("--mod-client", default="")
    p.add_argument("--port", type=int, default=2302)
    p.add_argument("--dayz-version", default="")
    p.add_argument("--git-head", default="")
    p.add_argument("--git-dirty", action="store_true")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.dry == args.real:
        print("elige exactamente uno: --dry o --real", file=sys.stderr)
        return 2
    if args.dry:
        report = run_dry(Path(args.out))
    else:
        if not args.work_root:
            args.work_root = str(Path(args.out).parent / "burb-work")
        report = run_real(args)
    print(json.dumps({"status": report["status"], "winner": report["winner"],
                      "exit_code": report["exit_code"]},
                     ensure_ascii=False, sort_keys=True))
    return int(report["exit_code"])


if __name__ == "__main__":
    raise SystemExit(main())
