"""Suite offline de S-tiempo: oraculo, mutantes, invariancia, anti-fabricacion y e2e (§9.1, Arbitraje N21-N22)."""

from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import secrets
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock

import f03_common
import fake_ext_env
import fake_peer
import gate_core
import m1_gate
import s_tiempo_eval
import s_tiempo_mutants
import s_tiempo_run
from tests import e2e_witness
from tests import test_probe_static
import wire

# El PartContext real, fijado al importar: _install_recorder sustituye f03_common.PartContext por el wrapper.
_REAL_PART_CONTEXT = f03_common.PartContext
QA_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = QA_DIR.parent


class _IndependentBridgeRecorder:
    """Registro independiente del trafico del bridge y PIDs de peers.

    Envuelve el writer del bridge de PartContext para capturar cada evento
    que pasa por el nucleo, mas los PIDs de los peers lanzados.
    """

    def __init__(self, bridge_path: Path | None = None):
        self.events: list[dict] = []
        self.peer_pids: dict[str, int | None] = {"server": None, "client": None}
        self._lock = threading.Lock()
        self._original_writer: f03_common._JsonlWriter | None = None
        self._part_context: f03_common.PartContext | None = None
        self._bridge_path = bridge_path
        self.part_name: str | None = None
        self._file_handle = None
        if bridge_path is not None:
            bridge_path.parent.mkdir(parents=True, exist_ok=True)
            self._file_handle = bridge_path.open("a", encoding="utf-8", newline="\n")

    def attach(self, part_context: f03_common.PartContext) -> None:
        """Adjunta el registrador a un PartContext, interceptando su bridge writer."""
        self._part_context = part_context
        self._original_writer = part_context._bridge_writer
        part_context._bridge_writer = self

    def detach(self) -> None:
        """Restaura el writer original."""
        if self._part_context is not None and self._original_writer is not None:
            self._part_context._bridge_writer = self._original_writer

    def write(self, row: dict) -> None:
        """Intercepta la escritura del bridge y registra el evento."""
        with self._lock:
            self.events.append(dict(row))
        # Escribir a archivo si tenemos handle
        if self._file_handle is not None:
            self._file_handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
            self._file_handle.flush()
        if self._original_writer is not None:
            self._original_writer.write(row)

    def close(self) -> None:
        """Cierra el writer original y el archivo si existe."""
        if self._original_writer is not None:
            self._original_writer.close()
        if self._file_handle is not None:
            self._file_handle.close()
            self._file_handle = None

    def capture_peer_pids(self) -> None:
        """Captura los PIDs de los peers desde el PartContext."""
        if self._part_context is not None:
            with self._lock:
                self.peer_pids = dict(self._part_context.fake_peer_pids)

    def get_events(self) -> list[dict]:
        """Devuelve una copia de los eventos registrados."""
        with self._lock:
            return list(self.events)

    def get_peer_pids(self) -> dict[str, int | None]:
        """Devuelve una copia de los PIDs registrados."""
        with self._lock:
            return dict(self.peer_pids)

    def has_events(self) -> bool:
        """True si se registraron eventos."""
        with self._lock:
            return len(self.events) > 0

    def events_by_op_id(self) -> dict[str, list[dict]]:
        """Agrupa eventos por op_id."""
        with self._lock:
            events = list(self.events)
        by_op: dict[str, list[dict]] = {}
        for ev in events:
            oid = ev.get("op_id")
            if isinstance(oid, str):
                by_op.setdefault(oid, []).append(ev)
        return by_op

    def events_by_type(self, ev_type: str) -> list[dict]:
        """Filtra eventos por tipo (hello, enq, poll, deliver, result, etc.)."""
        with self._lock:
            events = list(self.events)
        return [ev for ev in events if ev.get("ev") == ev_type]


class _PartContextWithRecorder:
    """Wrapper de PartContext que incluye registro independiente automatico."""

    # Gancho opcional (lo fija _install_recorder): se ejecuta con peers ya registrados y antes de que el runner
    # mande su primera orden. Sirve para ensuciar el mundo antes de S0.
    pre_run_hook = None

    def __init__(self, *args, **kwargs):
        # Extraer base_dir y part_name para construir la ruta del bridge
        base_dir = kwargs.get("base_dir") or (args[0] if args else None)
        part_name = kwargs.get("part_name") or (args[1] if len(args) > 1 else None)
        bridge_path = None
        if base_dir is not None and part_name is not None:
            bridge_path = Path(base_dir) / part_name / "samples" / "bridge.jsonl"
        self.recorder = _IndependentBridgeRecorder(bridge_path)
        self.recorder.part_name = part_name
        self.ctx = _REAL_PART_CONTEXT(*args, **kwargs)
        # Guardar el open original
        self._original_open = self.ctx.open
        # Sobrescribir open para usar nuestro recorder como writer
        self.ctx.open = self._open_with_recorder

    def _open_with_recorder(self):
        """Versión de open que usa el recorder como bridge writer."""
        # Adjuntar recorder al contexto para capturar PIDs
        self.recorder.attach(self.ctx)

        # Llamar al open original pero interceptando la creacion del writer
        self.ctx.samples_dir.mkdir(parents=True, exist_ok=True)
        # NO crear _bridge_writer aqui - usar el recorder
        self.ctx._bridge_writer = self.recorder
        self.ctx._scenario_writer = f03_common._JsonlWriter(self.ctx.samples_dir / "scenario.jsonl")
        self.ctx._test_mode_writer = f03_common._JsonlWriter(self.ctx.part_dir / "test_mode.jsonl")
        self.ctx._write_part_json()

        if self.ctx.build in ("retail", "diag") and self.ctx.harness.get("git_dirty") is not False:
            self.ctx.startup_reason = "git_dirty"

        if self.ctx.startup_reason is None:
            try:
                self.ctx.expected_stamp = f03_common.compute_probe_stamp_at_commit(self.ctx.git_head or "", repo_root=self.ctx.repo_root)
            except f03_common.StampSourceUnavailableError:
                self.ctx.startup_reason = "stamp_source_unavailable"

        if self.ctx._owns_bridge:
            # Usar el recorder como sink del bridge
            self.ctx.bridge = f03_common.QABridge(
                hold_ms=self.ctx.hold_ms,
                lease_ms=self.ctx.lease_ms,
                sink=self.recorder.write,
                test_mode_sink=self.ctx._test_mode_writer.write,
            )
            self.ctx.keys = {
                "server": secrets.token_hex(16),
                "client": secrets.token_hex(16),
            }
            for role, key in self.ctx.keys.items():
                self.ctx.bridge.set_peer_key(role, key)
            self.ctx.bridge.start()

        self.ctx._prepare_profiles()
        for role in self.ctx.required_peers():
            self.ctx.write_config(role, callback_budget=self.ctx.initial_callback_budget)

        if self.ctx.build == "offline" and self.ctx.spawn_offline_peers:
            self.ctx._spawn_peers()

        if self.ctx.startup_reason is None:
            ok = self.ctx.wait_for_peers(self.ctx.peer_timeout_s)
            if not ok and self.ctx.startup_reason is None:
                self.ctx.startup_reason = "peer_timeout"
            if self.ctx.startup_reason is None:
                self.ctx.startup_reason = self.ctx._verify_hello_events()

        self.recorder.capture_peer_pids()
        hook = self.pre_run_hook
        if hook is not None and self.ctx.startup_reason is None:
            hook(self.ctx)
        self.ctx.finalize_manifest()

    def open(self):
        self._open_with_recorder()

    def close(self):
        try:
            self.recorder.capture_peer_pids()
        finally:
            self.recorder.detach()
            self.ctx.close()

    def __enter__(self):
        self.ctx.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self.recorder.capture_peer_pids()
        finally:
            self.recorder.detach()
            self.ctx.__exit__(exc_type, exc, tb)
        return False

    def __getattr__(self, name):
        return getattr(self.ctx, name)


def _fabricated_runner(args, evidence: Path, argv: list[str], *, real_context: bool = False) -> int:
    """Runner fabricador que escribe evidencias sinteticas SIN ejecutar PartContext ni peers.

    Este es el negativo del BLOQ 7: el e2e debe detectarlo porque el registro
    independiente queda vacio (no hay bridge real, no hay peers lanzados).
    """
    started = gate_core.utc_now()
    ev_dir = Path(evidence)
    ev_dir.mkdir(parents=True, exist_ok=True)

    identity, probe_ver = _repo_identity(build="offline")
    manifest = gate_core.make_manifest("spike", "S-tiempo", args, argv, started, gate_core.utc_now())
    manifest["identity"] = identity
    gate_core.write_json(ev_dir / "manifest.json", manifest)

    for part_name in ("run",
                      "mut-forecast_only_overcast",
                      "mut-forecast_only_fog",
                      "mut-forecast_only_rain",
                      "mut-time_drift",
                      "mut-time_blip",
                      "mut-bypass_range_gate"):
        part_dir = ev_dir / part_name
        part_dir.mkdir(parents=True, exist_ok=True)
        samples_dir = part_dir / "samples"
        samples_dir.mkdir(parents=True, exist_ok=True)

        if real_context:
            # Fabricador a medias: abre un PartContext real (peers y hello reales) y despues SOBRESCRIBE las trazas.
            with f03_common.PartContext(
                base_dir=ev_dir, part_name=part_name, spike_id="S-tiempo", args=args, argv=argv,
                spawn_offline_peers=True,
            ) as real_ctx:
                real_ctx.wait_for_peers(20.0)

        op_nonce = secrets.token_hex(8)
        fault = part_name.replace("mut-", "") if part_name.startswith("mut-") else None
        info = _build_synthetic_part(part_dir, fault=fault, op_nonce=op_nonce, include_scenario_summary=False)

        part_json = {
            "build": "offline",
            "fault": fault,
            "op_nonce": op_nonce,
            "part": part_name,
            "spike": "S-tiempo",
        }
        gate_core.write_json(part_dir / "part.json", part_json)
        if fault:
            inj_payload = {
                "applied": True,
                "fault": fault,
                "kind": "qa_fault" if fault in s_tiempo_mutants.QA_FAULT_MUTANTS else "scenario",
                "observable_effect": {"qa_fault": wire.format_qa_fault(fault)} if fault in s_tiempo_mutants.QA_FAULT_MUTANTS else {"enqueued_verb": "env_set", "peer_reason": "bad_args", "peer_status": "rejected"},
                "target": info["ops"].get("preset_a_set_op_id") or info["ops"].get("bypass_op_id") or "",
            }
            gate_core.write_json(part_dir / "injection.json", inj_payload)

    verdict = gate_core.make_verdict("S-tiempo", 0, reasons=[])
    gate_core.write_json(ev_dir / "verdict.json", verdict)
    return 0


_E2E_PARTS = (
    "run",
    "mut-forecast_only_overcast",
    "mut-forecast_only_fog",
    "mut-forecast_only_rain",
    "mut-time_drift",
    "mut-time_blip",
    "mut-bypass_range_gate",
)


class _RecorderRegistry:
    """Todos los PartContext (con su registro independiente) creados mientras el recorder esta instalado."""

    def __init__(self) -> None:
        self.wrappers: list[_PartContextWithRecorder] = []
        self._lock = threading.Lock()

    def add(self, wrapper: "_PartContextWithRecorder") -> None:
        with self._lock:
            self.wrappers.append(wrapper)

    def for_part(self, part_name: str) -> list["_PartContextWithRecorder"]:
        with self._lock:
            return [w for w in self.wrappers if w.recorder.part_name == part_name]


class _InstalledRecorder:
    """Context manager: sustituye PartContext por el wrapper con registro en TODO modulo que lo importe."""

    def __init__(self, registry: _RecorderRegistry, pre_run_hook=None) -> None:
        self.registry = registry
        self.pre_run_hook = pre_run_hook
        self._patches: list = []

    def __enter__(self) -> _RecorderRegistry:
        import sys

        orig = _REAL_PART_CONTEXT
        registry = self.registry
        hook = self.pre_run_hook

        class _Meta(type):
            def __getattr__(cls, name):  # classmethods del PartContext real
                return getattr(orig, name)

        class _Patched(_PartContextWithRecorder, metaclass=_Meta):
            pre_run_hook = staticmethod(hook) if hook is not None else None

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                registry.add(self)

        for mod in list(sys.modules.values()):
            try:
                if getattr(mod, "PartContext", None) is orig:
                    p = mock.patch.object(mod, "PartContext", _Patched)
                    p.start()
                    self._patches.append(p)
            except Exception:
                continue
        return registry

    def __exit__(self, exc_type, exc, tb) -> bool:
        for p in reversed(self._patches):
            p.stop()
        self._patches.clear()
        return False


def _install_recorder(registry: _RecorderRegistry, pre_run_hook=None) -> _InstalledRecorder:
    return _InstalledRecorder(registry, pre_run_hook)


def _norm_row(row: dict) -> dict:
    return json.loads(json.dumps(row, sort_keys=True, ensure_ascii=False))


def _verify_e2e_with_recorder(out_dir, recorder: _RecorderRegistry) -> list[str]:
    """Verificacion unica de los e2e contra el registro INDEPENDIENTE (BLOQ 7).

    Devuelve la lista de problemas (vacia si todo casa). Nada de lo que decide se toma de campos que escribe
    el runner: eventos y PIDs vienen del recorder (PartContext y QABridge reales del nucleo); el manifiesto solo
    se contrasta, nunca se fia.
    """
    out_dir = Path(out_dir)
    problems: list[str] = []

    if not recorder.wrappers:
        problems.append(
            "registro independiente vacio: ningun PartContext/bridge real del nucleo se abrio, sin peers lanzados"
        )

    for part in _E2E_PARTS:
        pdir = out_dir / part
        wrappers = recorder.for_part(part)
        if not wrappers:
            problems.append(f"{part}: registro independiente vacio: no hay PartContext real ni bridge ni peers")
            continue

        events: list[dict] = []
        for w in wrappers:
            events.extend(w.recorder.get_events())
        if not events:
            problems.append(f"{part}: registro independiente sin eventos de bridge")
            continue

        # (1) peers reales (PIDs del registro, no del manifiesto)
        pids_ok = False
        for w in wrappers:
            pids = w.recorder.get_peer_pids()
            s, c = pids.get("server"), pids.get("client")
            if (
                isinstance(s, int) and isinstance(c, int) and not isinstance(s, bool) and not isinstance(c, bool)
                and s > 0 and c > 0 and s != c
            ):
                pids_ok = True
        if not pids_ok:
            problems.append(f"{part}: falta de peers: el registro no tiene PIDs reales de server y client distintos")
        hello_peers = {e.get("peer") for e in events if e.get("ev") == "hello" and e.get("http") == 200}
        if not {"server", "client"} <= hello_peers:
            problems.append(f"{part}: falta de peers: hello 200 registrado solo de {sorted(p for p in hello_peers if p)}")

        # (2) el manifiesto no puede contradecir al registro
        try:
            man = gate_core.read_json(pdir / "manifest.json")
            man_pids = (man.get("execution_identity") or {}).get("fake_peer_pids")
        except Exception as exc:
            man_pids = None
            problems.append(f"{part}: manifest.json ilegible: {exc}")
        if isinstance(man_pids, dict):
            seen = [w.recorder.get_peer_pids() for w in wrappers]
            if man_pids not in [{"server": p.get("server"), "client": p.get("client")} for p in seen]:
                problems.append(f"{part}: fake_peer_pids del manifiesto {man_pids} no casan con el registro {seen}")

        # (3) bridge.jsonl en disco == registro, fila a fila (op_id, verbo, argumentos, resultados)
        bridge_path = pdir / "samples" / "bridge.jsonl"
        if not bridge_path.is_file():
            problems.append(f"{part}: falta samples/bridge.jsonl")
            continue
        disk = [_norm_row(r) for r in f03_common.read_jsonl(bridge_path)]
        reg = [_norm_row(r) for r in events]
        if disk != reg:
            first = next((i for i, (a, b) in enumerate(zip(disk, reg)) if a != b), min(len(disk), len(reg)))
            problems.append(
                f"{part}: bridge.jsonl no casa con el registro independiente "
                f"(disco {len(disk)} filas, registro {len(reg)}, primera diferencia en la fila {first})"
            )

        # (4) cada orden encolada: nonce de la parte, entrega con el mismo verbo/args y resolucion
        enqs = [e for e in events if e.get("ev") == "enq"]
        if not enqs:
            problems.append(f"{part}: el registro no contiene ninguna orden enq (el runner no mando nada por el bridge)")
        nonces = {str(w.ctx.op_nonce) for w in wrappers}
        try:
            part_nonce = gate_core.read_json(pdir / "part.json").get("op_nonce")
        except Exception:
            part_nonce = None
        if part_nonce not in nonces:
            problems.append(f"{part}: op_nonce de part.json {part_nonce!r} no es el del PartContext real {sorted(nonces)}")
        delivers = {e.get("op_id"): e for e in events if e.get("ev") == "deliver"}
        resolved = {
            e.get("op_id")
            for e in events
            if (e.get("ev") == "result" and e.get("http") == 200) or e.get("ev") in ("expire", "lost")
        }
        for e in enqs:
            oid = e.get("op_id")
            if not isinstance(oid, str) or not any(oid.startswith(n + "-") for n in nonces):
                problems.append(f"{part}: op_id {oid!r} sin el nonce de la parte")
            d = delivers.get(oid)
            if d is not None and (d.get("verb") != e.get("verb") or d.get("args") != e.get("args")):
                problems.append(f"{part}: {oid}: la entrega no casa con la orden encolada (verbo/args)")
            if d is None and oid not in resolved:
                problems.append(f"{part}: {oid}: orden encolada sin entrega ni expiracion")
            if d is not None and oid not in resolved:
                problems.append(f"{part}: {oid}: orden entregada sin resultado")
        if part == "run":
            verbs = {e.get("verb") for e in enqs}
            for need in ("env_set", "env_read", "env_watch_start", "job_read"):
                if need not in verbs:
                    problems.append(f"run: el registro no contiene ninguna orden {need}")

    # (5) reevaluacion: evaluate() sobre cada parte y el agregado deben reproducir los verdict.json escritos
    for part in _E2E_PARTS:
        pdir = out_dir / part
        vpath = pdir / "verdict.json"
        if not (pdir / "manifest.json").is_file():
            continue
        if not vpath.is_file():
            problems.append(f"{part}: falta verdict.json")
            continue
        try:
            fresh = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            written = gate_core.read_json(vpath)
            if fresh != written:
                problems.append(f"{part}: la reevaluacion con s_tiempo_eval.evaluate no reproduce verdict.json")
        except Exception as exc:
            problems.append(f"{part}: la reevaluacion lanza {type(exc).__name__}: {exc}")
    top = out_dir / "verdict.json"
    if top.is_file() and all((out_dir / p / "verdict.json").is_file() for p in _E2E_PARTS):
        before = top.read_bytes()
        try:
            agg = f03_common.aggregate_spike(out_dir, "S-tiempo")
            if gate_core.read_json(top) != agg or top.read_bytes() != before:
                problems.append("agregado: aggregate_spike no reproduce byte a byte el verdict.json escrito")
        except Exception as exc:
            problems.append(f"agregado: aggregate_spike lanza {type(exc).__name__}: {exc}")
    elif not top.is_file():
        problems.append("falta verdict.json agregado")
    return problems


def _snapshot_verdict_bytes(out_dir: Path) -> dict[str, bytes]:
    return {str(p.relative_to(out_dir)): p.read_bytes() for p in sorted(Path(out_dir).rglob("verdict.json"))}


def _dirty_world_before_s0(ctx) -> None:
    """Gancho: deja el mundo del peer en preset_a ANTES de que el runner haga S0 (el brief exige que S0 lo restablezca)."""
    cases = s_tiempo_eval.load_cases()
    out = f03_common.issue_one(
        ctx,
        "server",
        "env_set",
        wire.pack_payload(
            scalars_str={"qa_fault": wire.QA_FAULT_NONE},
            scalars_num={k: float(v) for k, v in cases["preset_a"].items()},
        ),
    )
    if out.status != "done":
        raise RuntimeError(f"no se pudo ensuciar el mundo antes de S0: {out.status}/{out.reason}")


def _pack(num=None, str_map=None, rows=None, ncol=None, scol=None):
    """Adaptador a la firma real de wire.pack_payload(scalars_str, scalars_num, num_cols, str_cols, row_dicts).
    Arreglo del integrador del 2026-11-15: los tests se escribieron con una firma inventada."""
    return wire.pack_payload(
        scalars_str=dict(str_map) if str_map else None,
        scalars_num=dict(num) if num else None,
        num_cols=list(ncol) if ncol else None,
        str_cols=list(scol) if scol else None,
        row_dicts=list(rows) if rows else None,
    )


def _add_minutes_to_date(base_date: dict, delta_minutes: float) -> dict[str, float]:
    dt = datetime(
        int(base_date["year_n"]),
        int(base_date["month_n"]),
        int(base_date["day_n"]),
        int(base_date["hour_n"]),
        int(base_date["minute_n"]),
        tzinfo=timezone.utc,
    ) + timedelta(minutes=float(delta_minutes))
    return {
        "day_n": float(dt.day),
        "hour_n": float(dt.hour),
        "minute_n": float(dt.minute),
        "month_n": float(dt.month),
        "year_n": float(dt.year),
    }


def _make_24_scalars(
    *,
    date_dict: dict,
    applied_time_mult: float = 1.0,
    overcast_actual: float = 0.10,
    fog_actual: float = 0.05,
    rain_actual: float = 0.0,
    overcast_forecast: float | None = None,
    fog_forecast: float | None = None,
    rain_forecast: float | None = None,
    weather_frozen_b: float = 1.0,
    mission_weather_b: float = 0.0,
    env_set_count_n: float = 1.0,
    tick_ms: float = 1000.0,
    dtsum_ms: float = 0.0,
    frame: float = 10.0,
    set_tick_ms: float = 1000.0,
    date_set_tick_ms: float = 1000.0,
    conv_b: float = 1.0,
    conv_tick_ms: float | None = None,
    conv_dtsum_ms: float | None = None,
    conv_frame: float | None = None,
) -> dict[str, float]:
    ov_fc = overcast_actual if overcast_forecast is None else overcast_forecast
    fg_fc = fog_actual if fog_forecast is None else fog_forecast
    rn_fc = rain_actual if rain_forecast is None else rain_forecast
    if conv_b == 1.0:
        c_tick = set_tick_ms if conv_tick_ms is None else conv_tick_ms
        c_dtsum = 0.0 if conv_dtsum_ms is None else conv_dtsum_ms
        c_frame = frame if conv_frame is None else conv_frame
    else:
        c_tick = -1.0 if conv_tick_ms is None else conv_tick_ms
        c_dtsum = -1.0 if conv_dtsum_ms is None else conv_dtsum_ms
        c_frame = -1.0 if conv_frame is None else conv_frame

    return {
        "applied_time_mult": float(applied_time_mult),
        "conv_b": float(conv_b),
        "conv_dtsum_ms": float(c_dtsum),
        "conv_frame": float(c_frame),
        "conv_tick_ms": float(c_tick),
        "date_set_tick_ms": float(date_set_tick_ms),
        "day_n": float(date_dict["day_n"]),
        "dtsum_ms": float(dtsum_ms),
        "env_set_count_n": float(env_set_count_n),
        "fog_actual": float(fog_actual),
        "fog_forecast": float(fg_fc),
        "frame": float(frame),
        "hour_n": float(date_dict["hour_n"]),
        "minute_n": float(date_dict["minute_n"]),
        "mission_weather_b": float(mission_weather_b),
        "month_n": float(date_dict["month_n"]),
        "overcast_actual": float(overcast_actual),
        "overcast_forecast": float(ov_fc),
        "rain_actual": float(rain_actual),
        "rain_forecast": float(rn_fc),
        "set_tick_ms": float(set_tick_ms),
        "tick_ms": float(tick_ms),
        "weather_frozen_b": float(weather_frozen_b),
        "year_n": float(date_dict["year_n"]),
    }


def _make_watch_row(
    *,
    seq_n: int,
    row_kind_n: float,
    frame: float,
    tick_ms: float,
    dtsum_ms: float,
    date_dict: dict,
    overcast_actual: float = 0.85,
    fog_actual: float = 0.25,
    rain_actual: float = 0.60,
    overcast_forecast: float = 0.85,
    fog_forecast: float = 0.25,
    rain_forecast: float = 0.60,
    weather_frozen_b: float = 1.0,
    mission_weather_b: float = 0.0,
    slice_frames_n: float = 150.0,
    slice_dur_dtsum_ms: float = 15000.0,
    slice_max_dt_ms: float = 100.0,
    ov_min: float | None = None,
    ov_max: float | None = None,
    fog_min: float | None = None,
    fog_max: float | None = None,
    rain_min: float | None = None,
    rain_max: float | None = None,
    frozen_min_b: float = 1.0,
    mission_max_b: float = 0.0,
    worst_date_tick_ms: float | None = None,
    worst_date_dict: dict | None = None,
) -> dict[str, float]:
    w_tick = tick_ms if worst_date_tick_ms is None else worst_date_tick_ms
    w_date = date_dict if worst_date_dict is None else worst_date_dict
    return {
        "day_n": float(date_dict["day_n"]),
        "dtsum_ms": float(dtsum_ms),
        "fog_actual": float(fog_actual),
        "fog_forecast": float(fog_forecast),
        "fog_max": float(fog_actual if fog_max is None else fog_max),
        "fog_min": float(fog_actual if fog_min is None else fog_min),
        "frame": float(frame),
        "frozen_min_b": float(frozen_min_b),
        "hour_n": float(date_dict["hour_n"]),
        "minute_n": float(date_dict["minute_n"]),
        "mission_max_b": float(mission_weather_b if mission_max_b is None else mission_max_b),
        "mission_weather_b": float(mission_weather_b),
        "month_n": float(date_dict["month_n"]),
        "ov_max": float(overcast_actual if ov_max is None else ov_max),
        "ov_min": float(overcast_actual if ov_min is None else ov_min),
        "overcast_actual": float(overcast_actual),
        "overcast_forecast": float(overcast_forecast),
        "rain_actual": float(rain_actual),
        "rain_forecast": float(rain_forecast),
        "rain_max": float(rain_actual if rain_max is None else rain_max),
        "rain_min": float(rain_actual if rain_min is None else rain_min),
        "row_kind_n": float(row_kind_n),
        "seq_n": float(seq_n),
        "slice_dur_dtsum_ms": float(slice_dur_dtsum_ms),
        "slice_frames_n": float(slice_frames_n),
        "slice_max_dt_ms": float(slice_max_dt_ms),
        "tick_ms": float(tick_ms),
        "weather_frozen_b": float(weather_frozen_b),
        "worst_date_tick_ms": float(w_tick),
        "worst_day_n": float(w_date["day_n"]),
        "worst_hour_n": float(w_date["hour_n"]),
        "worst_minute_n": float(w_date["minute_n"]),
        "worst_month_n": float(w_date["month_n"]),
        "worst_year_n": float(w_date["year_n"]),
        "year_n": float(date_dict["year_n"]),
    }


class _BridgeTraceBuilder:
    """Construye eventos sinteticos de bridge.jsonl y scenario.jsonl con empaquetado wire real."""

    def __init__(self, op_nonce: str = "a1b2c3d4e5f60718") -> None:
        self.op_nonce = op_nonce
        self.seq = 0
        self.bridge_rows: list[dict] = []
        self.scenario_rows: list[dict] = []

    def next_op_id(self) -> str:
        self.seq += 1
        return f"{self.op_nonce}-{self.seq}"

    def add_hellos(self, *, build: str, probe_ver: str) -> None:
        for idx, peer in enumerate(("server", "client")):
            args = {"build": build, "probe_ver": probe_ver, "proto": "qa0"}
            self.bridge_rows.append(
                {
                    "args": args,
                    "body_len": 120,
                    "ev": "hello",
                    "http": 200,
                    "ok": True,
                    "peer": peer,
                    "t_ms": float(10 + idx),
                }
            )

    def add_op(
        self,
        *,
        verb: str,
        enq_str: dict[str, str] | None = None,
        enq_num: dict[str, float] | None = None,
        res_str: dict[str, str] | None = None,
        res_num: dict[str, float] | None = None,
        res_rows: list[dict[str, float]] | None = None,
        ncol: list[str] | tuple[str, ...] | None = None,
        status: str = "done",
        reason: str = "ok",
        frame_done: int = 10,
        recv_ms: float = 100.0,
        done_ms: float = 100.0,
        t_ms: float = 100.0,
        peer: str = "server",
    ) -> str:
        oid = self.next_op_id()
        s_in = dict(enq_str or {})
        n_in = dict(enq_num or {})
        sk = list(s_in.keys())
        sv = [str(s_in[k]) for k in sk]
        nk = list(n_in.keys())
        nv = [float(n_in[k]) for k in nk]

        enq_ev = {
            "args": {
                "deadline_ms": 60000,
                "nk": nk,
                "nv": nv,
                "op_id": oid,
                "peer": peer,
                "sk": sk,
                "sv": sv,
                "verb": verb,
            },
            "ev": "enq",
            "op_id": oid,
            "peer": peer,
            "t_ms": float(t_ms),
            "verb": verb,
        }
        poll_body = json.dumps(
            {
                "lease_until_ms": int(t_ms) + 60000,
                "ops": [{"nk": nk, "nv": nv, "op_id": oid, "sk": sk, "sv": sv, "verb": verb}],
                "proto": "qa0",
            },
            separators=(",", ":"),
        ).encode("utf-8")
        poll_ev = {
            "body_len": len(poll_body),
            "ev": "poll",
            "http": 200,
            "op_ids": [oid],
            "peer": peer,
            "t_ms": float(t_ms) + 1.0,
        }
        deliver_ev = {
            "ev": "deliver",
            "op_id": oid,
            "peer": peer,
            "t_ms": float(t_ms) + 1.0,
        }

        if status == "done":
            packed_read = _pack(
                num=res_num or {},
                str_map=res_str or {},
                rows=res_rows or [],
                ncol=list(ncol) if ncol is not None else None,
                scol=[] if res_rows is not None else None,
            )
            packed_read["has"] = ["payload"]
        else:
            packed_read = {
                "has": [],
                "ncell": [],
                "ncol": [],
                "nk": [],
                "nv": [],
                "rows": 0,
                "scell": [],
                "scol": [],
                "sk": [],
                "sv": [],
            }

        res_obj = {
            "done_ms": float(done_ms),
            "dup": False,
            "frame_done": int(frame_done),
            "frame_recv": int(frame_done),
            "op_id": oid,
            "peer": peer,
            "proto": "qa0",
            "read": packed_read,
            "reason": str(reason),
            "recv_ms": float(recv_ms),
            "status": str(status),
        }
        res_bytes = json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        result_ev = {
            "body_len": len(res_bytes),
            "ev": "result",
            "http": 200,
            "ok": True,
            "op_id": oid,
            "peer": peer,
            "result": res_obj,
            "t_ms": float(t_ms) + 2.0,
        }
        self.bridge_rows.extend([enq_ev, poll_ev, deliver_ev, result_ev])
        return oid

    def add_gate_event(
        self,
        *,
        step: str,
        case_id: str,
        decision: str,
        reason: str,
        request: dict,
        h_ms: float,
        op_id: str | None = None,
    ) -> None:
        ev = {
            "case_id": case_id,
            "decision": decision,
            "ev": "backend_gate",
            "h_ms": float(h_ms),
            "reason": reason,
            "request": dict(request),
            "step": step,
        }
        if op_id is not None:
            ev["op_id"] = op_id
        self.scenario_rows.append(ev)


def _repo_identity(*, build: str = "offline") -> tuple[dict, str]:
    harness = gate_core.git_harness(repo_root=REPO_ROOT)
    git_head = str(harness["git_head"])
    git_dirty = bool(harness["git_dirty"])
    stamp = f03_common.compute_probe_stamp_at_commit(git_head, repo_root=REPO_ROOT)
    committed_cap = f03_common.read_wire_cap_at_commit(git_head, repo_root=REPO_ROOT)
    wire_cap = int(committed_cap if committed_cap is not None else wire.WIRE_CAP)
    identity = {
        "build": build,
        "git_dirty": git_dirty,
        "git_head": git_head,
        # D12 del núcleo final: la identidad trae los parámetros de probe-budget de git_head.
        "params": {
            "wire_cap": wire_cap,
            "probe_budget_log_poll_ms": f03_common.PROBE_BUDGET_LOG_POLL_MS,
            "probe_budget_retry_ms": f03_common.PROBE_BUDGET_RETRY_MS,
        },
        "pbo_sha256": None,
        "peer_builds": {"client": build, "server": build},
        "probe_stamp": stamp,
    }
    return identity, f"dsbx-qa1+{stamp}"


def _build_synthetic_part(
    part_dir: Path,
    *,
    fault: str | None = None,
    op_nonce: str = "1122334455667788",
    s0_delayed_conv_ms: float = 0.0,
    s0_read_conv_b: float = 1.0,
    s0_read_elapsed_ms: float = 100.0,
    s1_conv_delay_ms: float = 0.0,
    s1_include_event_row: bool = False,
    s1_subsample_every_n_frames: int = 1,
    s1_extra_end_read_keys: dict[str, float] | None = None,
    rain_restored_actual_deltas: dict[str, float] | None = None,
    b_read_http_delay_ms: float = 100.0,
    include_scenario_summary: bool = True,
    pre_s0_anchor_read: bool = False,
    s1_watch_start_lag_ms: float = 0.0,
) -> dict:
    """Construye una parte sintetica completa (run o mut-*) de S-tiempo en disco (§4-§6).

    Ronda 4: pre_s0_anchor_read anade una env_read antes de s0_set (el ancla del contador en partida, S4);
    s1_watch_start_lag_ms arranca env_watch_start ese tiempo despues de preset_a_set (C9: la primera rodaja cuenta desde
    CONV, tambien los frames anteriores al arranque). s1_end_read va despues de drenar las paginas (brief §4 S1, C5)."""
    part_dir = Path(part_dir)
    samples_dir = part_dir / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)

    cases = s_tiempo_eval.load_cases()
    baseline_init = cases["baseline_init"]
    preset_a = cases["preset_a"]
    preset_b = cases["preset_b"]
    partial_fog = cases["partial_fog"]
    invalid_cases = cases["invalid_cases"]

    identity, probe_ver = _repo_identity(build="offline")
    qa_fault_str = wire.format_qa_fault(fault) if fault else wire.QA_FAULT_NONE

    tb = _BridgeTraceBuilder(op_nonce=op_nonce)
    tb.add_hellos(build="offline", probe_ver=probe_ver)

    if pre_s0_anchor_read:
        # Lectura de ancla antes de S0: mundo sin env_set todavia en esta sonda (contador 0, marcas -1, factor 0.0)
        anchor_num = _make_24_scalars(
            date_dict={"year_n": 2026, "month_n": 1, "day_n": 1, "hour_n": 0, "minute_n": 0},
            applied_time_mult=0.0,
            overcast_actual=0.30,
            fog_actual=0.10,
            rain_actual=0.0,
            env_set_count_n=0.0,
            tick_ms=500.0,
            dtsum_ms=0.0,
            frame=5.0,
            set_tick_ms=-1.0,
            date_set_tick_ms=-1.0,
            conv_b=0.0,
        )
        tb.add_op(
            verb="env_read",
            enq_str={"qa_fault": wire.QA_FAULT_NONE},
            enq_num={},
            res_num=anchor_num,
            frame_done=5,
            recv_ms=500.0,
            done_ms=500.0,
            t_ms=500.0,
        )

    set_count = 0.0
    # --- S0: baseline_init ---
    set_count += 1.0
    s0_set_tick = 1000.0
    s0_set_frame = 10.0
    s0_same_frame_conv = 1.0 if s0_delayed_conv_ms == 0.0 else 0.0
    s0_set_num = _make_24_scalars(
        date_dict=baseline_init,
        applied_time_mult=1.0,
        overcast_actual=0.10 if s0_same_frame_conv else 0.30,
        fog_actual=0.05 if s0_same_frame_conv else 0.20,
        rain_actual=0.0,
        overcast_forecast=0.10,
        fog_forecast=0.05,
        rain_forecast=0.0,
        env_set_count_n=set_count,
        tick_ms=s0_set_tick,
        dtsum_ms=0.0,
        frame=s0_set_frame,
        set_tick_ms=s0_set_tick,
        date_set_tick_ms=s0_set_tick,
        conv_b=s0_same_frame_conv,
        conv_tick_ms=s0_set_tick if s0_same_frame_conv else -1.0,
        conv_dtsum_ms=0.0 if s0_same_frame_conv else -1.0,
        conv_frame=s0_set_frame if s0_same_frame_conv else -1.0,
    )
    s0_set_id = tb.add_op(
        verb="env_set",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={k: float(v) for k, v in baseline_init.items()},
        res_num=s0_set_num,
        frame_done=int(s0_set_frame),
        recv_ms=s0_set_tick,
        done_ms=s0_set_tick,
        t_ms=s0_set_tick,
    )
    tb.add_gate_event(
        step="S0",
        case_id="baseline_init",
        decision="accepted",
        reason="ok",
        request=baseline_init,
        h_ms=s0_set_tick,
        op_id=s0_set_id,
    )

    s0_read_tick = s0_set_tick + float(s0_read_elapsed_ms)
    s0_read_frame = s0_set_frame + max(1.0, round(s0_read_elapsed_ms / 100.0))
    s0_conv_tick = s0_set_tick + float(s0_delayed_conv_ms)
    s0_conv_frame = s0_set_frame + round(s0_delayed_conv_ms / 100.0)
    s0_read_num = _make_24_scalars(
        date_dict=_add_minutes_to_date(baseline_init, (s0_read_tick - s0_set_tick) / 60000.0),
        applied_time_mult=1.0,
        overcast_actual=0.10 if s0_read_conv_b == 1.0 else 0.30,
        fog_actual=0.05 if s0_read_conv_b == 1.0 else 0.20,
        rain_actual=0.0,
        overcast_forecast=0.10,
        fog_forecast=0.05,
        rain_forecast=0.0,
        env_set_count_n=set_count,
        tick_ms=s0_read_tick,
        dtsum_ms=s0_read_tick - s0_set_tick,
        frame=s0_read_frame,
        set_tick_ms=s0_set_tick,
        date_set_tick_ms=s0_set_tick,
        conv_b=s0_read_conv_b,
        conv_tick_ms=s0_conv_tick if s0_read_conv_b == 1.0 else -1.0,
        conv_dtsum_ms=float(s0_delayed_conv_ms) if s0_read_conv_b == 1.0 else -1.0,
        conv_frame=s0_conv_frame if s0_read_conv_b == 1.0 else -1.0,
    )
    s0_read_id = tb.add_op(
        verb="env_read",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={},
        res_num=s0_read_num,
        frame_done=int(s0_read_frame),
        recv_ms=s0_read_tick,
        done_ms=s0_read_tick,
        t_ms=s0_read_tick,
    )

    # --- S1: preset_a (con qa_fault en mutantes de S1) + env_watch_start + s1_end_read ---
    # Siempre despues de la lectura de S0 (aunque s0_read llegue tarde): el reloj del mundo no retrocede (R1.6).
    set_count += 1.0
    pa_set_tick = max(2000.0, s0_read_tick + 100.0)
    pa_set_frame = max(20.0, s0_read_frame + 1.0)
    pa_ov_act = 0.10 if fault == "forecast_only_overcast" else 0.85
    pa_fg_act = 0.05 if fault == "forecast_only_fog" else 0.25
    pa_rn_act = 0.00 if fault == "forecast_only_rain" else 0.60
    pa_conv_ok = fault not in ("forecast_only_overcast", "forecast_only_fog", "forecast_only_rain")
    pa_same_frame = pa_conv_ok and (s1_conv_delay_ms == 0.0)
    s1_fault_wire = qa_fault_str if fault in s_tiempo_mutants.QA_FAULT_MUTANTS else wire.QA_FAULT_NONE

    # Ronda 5: el resultado de preset_a_set y la fila seq 0 son la misma observacion (brief §3.2(6)). En los forecast_only
    # el fenomeno alterado sigue en su valor anterior y los otros dos ya estan en el objetivo, igual que en la fila INIT.
    pa_obs_from_fault = pa_same_frame or not pa_conv_ok
    pa_set_num = _make_24_scalars(
        date_dict=preset_a,
        applied_time_mult=1.0,
        overcast_actual=pa_ov_act if pa_obs_from_fault else 0.10,
        fog_actual=pa_fg_act if pa_obs_from_fault else 0.05,
        rain_actual=pa_rn_act if pa_obs_from_fault else 0.0,
        overcast_forecast=0.85,
        fog_forecast=0.25,
        rain_forecast=0.60,
        env_set_count_n=set_count,
        tick_ms=pa_set_tick,
        dtsum_ms=0.0,
        frame=pa_set_frame,
        set_tick_ms=pa_set_tick,
        date_set_tick_ms=pa_set_tick,
        conv_b=1.0 if pa_same_frame else 0.0,
        conv_tick_ms=pa_set_tick if pa_same_frame else -1.0,
        conv_dtsum_ms=0.0 if pa_same_frame else -1.0,
        conv_frame=pa_set_frame if pa_same_frame else -1.0,
    )
    pa_set_id = tb.add_op(
        verb="env_set",
        enq_str={"qa_fault": s1_fault_wire},
        enq_num={k: float(v) for k, v in preset_a.items()},
        res_num=pa_set_num,
        frame_done=int(pa_set_frame),
        recv_ms=pa_set_tick,
        done_ms=pa_set_tick,
        t_ms=pa_set_tick,
    )
    tb.add_gate_event(
        step="S1",
        case_id="preset_a",
        decision="accepted",
        reason="ok",
        request=preset_a,
        h_ms=pa_set_tick,
        op_id=pa_set_id,
    )

    # Ronda 9 (Sol 2): el trabajo es el que crea la orden, con su op_id (brief §3.2 watch(1), :90: StartJob(this,
    # op.op_id, ...); el nucleo lo publica en el resultado, DSBX_QA_Jobs.c:261-270). Hasta la r8 era un "-job1" aparte.
    job_id = f"{tb.op_nonce}-{tb.seq + 1}"
    watch_op_id = tb.add_op(
        verb="env_watch_start",
        enq_num={"converge_budget_ms": 1000.0, "duration_ms": 300000.0, "sample_step_ms": 15000.0, "sim_run_ms": 300000.0},
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        res_num={"converge_budget_ms": 1000.0, "duration_ms": 300000.0, "sample_step_ms": 15000.0},
        res_str={"job": job_id, "resource": "env", "state": "running"},
        frame_done=int(pa_set_frame + round(s1_watch_start_lag_ms / 100.0)),
        recv_ms=pa_set_tick + s1_watch_start_lag_ms,
        done_ms=pa_set_tick + s1_watch_start_lag_ms,
        t_ms=pa_set_tick + 5.0 + s1_watch_start_lag_ms,
    )
    if watch_op_id != job_id:
        raise AssertionError(f"el trabajo {job_id} no es el op_id de env_watch_start {watch_op_id}")

    # Construir las filas de env_watch_start
    watch_rows: list[dict[str, float]] = []
    seq_n = 0
    if not pa_conv_ok:
        # Mutantes forecast_only_*: fila INIT y fila CONV_TIMEOUT a +1000 ms, luego 20 filas PERIODIC/FINAL
        watch_rows.append(
            _make_watch_row(
                seq_n=seq_n,
                row_kind_n=s_tiempo_eval.ROW_KIND_INIT,
                frame=pa_set_frame,
                tick_ms=pa_set_tick,
                dtsum_ms=0.0,
                date_dict=preset_a,
                overcast_actual=pa_ov_act,
                fog_actual=pa_fg_act,
                rain_actual=pa_rn_act,
                slice_frames_n=1.0,
                slice_dur_dtsum_ms=0.0,
                slice_max_dt_ms=100.0,
            )
        )
        seq_n += 1
        watch_rows.append(
            _make_watch_row(
                seq_n=seq_n,
                row_kind_n=s_tiempo_eval.ROW_KIND_CONV_TIMEOUT,
                frame=pa_set_frame + 10.0,
                tick_ms=pa_set_tick + 1000.0,
                dtsum_ms=1000.0,
                date_dict=_add_minutes_to_date(preset_a, 1000.0 / 60000.0),
                overcast_actual=pa_ov_act,
                fog_actual=pa_fg_act,
                rain_actual=pa_rn_act,
                slice_frames_n=10.0,
                slice_dur_dtsum_ms=1000.0,
                slice_max_dt_ms=100.0,
            )
        )
        seq_n += 1
        conv_tick_ms = -1.0
        conv_dtsum_ms = -1.0
        conv_frame = -1.0
        base_tick = pa_set_tick + 1000.0
        base_dtsum = 1000.0
        base_frame = pa_set_frame + 10.0
    else:
        if s1_conv_delay_ms > 0.0:
            watch_rows.append(
                _make_watch_row(
                    seq_n=seq_n,
                    row_kind_n=s_tiempo_eval.ROW_KIND_INIT,
                    frame=pa_set_frame,
                    tick_ms=pa_set_tick,
                    dtsum_ms=0.0,
                    date_dict=preset_a,
                    overcast_actual=0.10,
                    fog_actual=0.05,
                    rain_actual=0.0,
                    slice_frames_n=1.0,
                    slice_dur_dtsum_ms=0.0,
                    slice_max_dt_ms=100.0,
                )
            )
            seq_n += 1
        conv_tick_ms = pa_set_tick + float(s1_conv_delay_ms)
        conv_dtsum_ms = float(s1_conv_delay_ms)
        conv_frame = pa_set_frame + round(s1_conv_delay_ms / 100.0)
        watch_rows.append(
            _make_watch_row(
                seq_n=seq_n,
                row_kind_n=s_tiempo_eval.ROW_KIND_CONV,
                frame=conv_frame,
                tick_ms=conv_tick_ms,
                dtsum_ms=conv_dtsum_ms,
                date_dict=_add_minutes_to_date(preset_a, (conv_tick_ms - pa_set_tick) / 60000.0),
                overcast_actual=0.85,
                fog_actual=0.25,
                rain_actual=0.60,
                slice_frames_n=max(1.0, conv_frame - pa_set_frame if s1_conv_delay_ms > 0 else 1.0),
                slice_dur_dtsum_ms=conv_dtsum_ms,
                slice_max_dt_ms=100.0,
            )
        )
        seq_n += 1
        base_tick = conv_tick_ms
        base_dtsum = conv_dtsum_ms
        base_frame = conv_frame

    # 20 cortes de 15000 ms (19 PERIODIC + 1 FINAL = 300000 ms desde CONV)
    s1_time_factor = 12.0 if fault == "time_drift" else 1.0
    for cut_i in range(1, 21):
        cut_dtsum = base_dtsum + cut_i * 15000.0
        cut_tick = base_tick + cut_i * 15000.0
        cut_frame = base_frame + cut_i * 150.0

        if s1_include_event_row and cut_i == 5:
            ev_tick = cut_tick - 20.0
            ev_dtsum = cut_dtsum - 20.0
            ev_frame = cut_frame - 1.0
            ev_date = _add_minutes_to_date(preset_a, ((ev_tick - pa_set_tick) / 60000.0) * s1_time_factor)
            watch_rows.append(
                _make_watch_row(
                    seq_n=seq_n,
                    row_kind_n=s_tiempo_eval.ROW_KIND_EVENT,
                    frame=ev_frame,
                    tick_ms=ev_tick,
                    dtsum_ms=ev_dtsum,
                    date_dict=ev_date,
                    overcast_actual=pa_ov_act,
                    fog_actual=pa_fg_act,
                    rain_actual=pa_rn_act,
                    slice_frames_n=1.0,
                    slice_dur_dtsum_ms=100.0,
                    slice_max_dt_ms=100.0,
                )
            )
            seq_n += 1

        elapsed_min = ((cut_tick - pa_set_tick) / 60000.0) * s1_time_factor
        cut_date = _add_minutes_to_date(preset_a, elapsed_min)
        worst_tick = cut_tick
        worst_date = cut_date
        if fault == "time_blip" and cut_i == 1:
            # Entre t=5s y t=10s desde preset_a, salto transitorio de +10 min y restauracion antes del corte de 15s
            worst_tick = pa_set_tick + 7000.0
            worst_date = _add_minutes_to_date(preset_a, (7000.0 / 60000.0) + 10.0)

        rk = s_tiempo_eval.ROW_KIND_FINAL if cut_i == 20 else s_tiempo_eval.ROW_KIND_PERIODIC
        reported_slice_frames = float(150 // max(1, s1_subsample_every_n_frames))
        # Ronda 6: un muestreador que integra 1 de cada n frames ve n * 100 ms entre muestras (su slice_max_dt_ms); asi la
        # negativa de N21 solo incumple la cobertura y no tambien la cota de duracion de la rodaja (R1.5).
        reported_slice_max_dt = 100.0 * max(1, s1_subsample_every_n_frames)
        watch_rows.append(
            _make_watch_row(
                seq_n=seq_n,
                row_kind_n=rk,
                frame=cut_frame,
                tick_ms=cut_tick,
                dtsum_ms=cut_dtsum,
                date_dict=cut_date,
                overcast_actual=pa_ov_act,
                fog_actual=pa_fg_act,
                rain_actual=pa_rn_act,
                slice_frames_n=reported_slice_frames,
                slice_dur_dtsum_ms=15000.0,
                slice_max_dt_ms=reported_slice_max_dt,
                worst_date_tick_ms=worst_tick,
                worst_date_dict=worst_date,
            )
        )
        seq_n += 1

    last_watch_row = watch_rows[-1]
    s1_end_tick = float(last_watch_row["tick_ms"])
    s1_end_dtsum = float(last_watch_row["dtsum_ms"])
    s1_end_frame = float(last_watch_row["frame"])
    s1_end_date = _add_minutes_to_date(preset_a, ((s1_end_tick - pa_set_tick) / 60000.0) * s1_time_factor)

    s1_end_num = _make_24_scalars(
        date_dict=s1_end_date,
        applied_time_mult=1.0,
        overcast_actual=pa_ov_act,
        fog_actual=pa_fg_act,
        rain_actual=pa_rn_act,
        overcast_forecast=0.85,
        fog_forecast=0.25,
        rain_forecast=0.60,
        env_set_count_n=set_count,
        tick_ms=s1_end_tick,
        dtsum_ms=s1_end_dtsum,
        frame=s1_end_frame,
        set_tick_ms=pa_set_tick,
        date_set_tick_ms=pa_set_tick,
        conv_b=1.0 if pa_conv_ok else 0.0,
        conv_tick_ms=conv_tick_ms,
        conv_dtsum_ms=conv_dtsum_ms,
        conv_frame=conv_frame,
    )
    if s1_extra_end_read_keys:
        s1_end_num.update(s1_extra_end_read_keys)

    # Drenaje paginado de job_read (page_size = 4), con el trabajo ya terminal
    page_size = 4
    rows_total_n = len(watch_rows)
    pages_n = math.ceil(rows_total_n / page_size)
    for pno in range(pages_n):
        chunk = watch_rows[pno * page_size : (pno + 1) * page_size]
        tb.add_op(
            verb="job_read",
            enq_str={"job": job_id},
            enq_num={"page_n": float(pno)},
            res_str={"job": job_id, "reason": "done", "state": "done"},
            res_num={
                "page_n": float(pno),
                "page_size_n": float(page_size),
                "pages_n": float(pages_n),
                "rows_total_n": float(rows_total_n),
                "truncated_b": 0.0,
            },
            res_rows=chunk,
            ncol=s_tiempo_eval.ENV_WATCH_COLS,
            frame_done=int(s1_end_frame),
            recv_ms=s1_end_tick + 10.0 + pno,
            done_ms=s1_end_tick + 10.0 + pno,
            t_ms=s1_end_tick + 10.0 + pno,
        )

    # Lectura de cierre de la ventana, despues de drenar las paginas (brief §4 S1; Ronda 4, C5)
    s1_end_read_id = tb.add_op(
        verb="env_read",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={},
        res_num=s1_end_num,
        frame_done=int(s1_end_frame),
        recv_ms=s1_end_tick,
        done_ms=s1_end_tick,
        t_ms=s1_end_tick + 20.0 + pages_n,
    )

    # Restauracion limpia de preset_a al cierre de S1 sin qa_fault (N17: limpia el estado para S2-S4)
    set_count += 1.0
    ac_set_tick = s1_end_tick + 100.0
    ac_set_frame = s1_end_frame + 1.0
    ac_set_num = _make_24_scalars(
        date_dict=preset_a,
        applied_time_mult=1.0,
        overcast_actual=0.85,
        fog_actual=0.25,
        rain_actual=0.60,
        overcast_forecast=0.85,
        fog_forecast=0.25,
        rain_forecast=0.60,
        env_set_count_n=set_count,
        tick_ms=ac_set_tick,
        dtsum_ms=0.0,
        frame=ac_set_frame,
        set_tick_ms=ac_set_tick,
        date_set_tick_ms=ac_set_tick,
        conv_b=1.0,
        conv_tick_ms=ac_set_tick,
        conv_dtsum_ms=0.0,
        conv_frame=ac_set_frame,
    )
    a_clean_set_id = tb.add_op(
        verb="env_set",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={k: float(v) for k, v in preset_a.items()},
        res_num=ac_set_num,
        frame_done=int(ac_set_frame),
        recv_ms=ac_set_tick,
        done_ms=ac_set_tick,
        t_ms=ac_set_tick,
    )
    tb.add_gate_event(
        step="S1",
        case_id="preset_a_clean",
        decision="accepted",
        reason="ok",
        request=preset_a,
        h_ms=ac_set_tick,
        op_id=a_clean_set_id,
    )

    ac_read_tick = ac_set_tick + 100.0
    ac_read_frame = ac_set_frame + 1.0
    ac_read_num = _make_24_scalars(
        date_dict=preset_a,
        applied_time_mult=1.0,
        overcast_actual=0.85,
        fog_actual=0.25,
        rain_actual=0.60,
        overcast_forecast=0.85,
        fog_forecast=0.25,
        rain_forecast=0.60,
        env_set_count_n=set_count,
        tick_ms=ac_read_tick,
        dtsum_ms=100.0,
        frame=ac_read_frame,
        set_tick_ms=ac_set_tick,
        date_set_tick_ms=ac_set_tick,
        conv_b=1.0,
        conv_tick_ms=ac_set_tick,
        conv_dtsum_ms=0.0,
        conv_frame=ac_set_frame,
    )
    a_clean_read_id = tb.add_op(
        verb="env_read",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={},
        res_num=ac_read_num,
        frame_done=int(ac_read_frame),
        recv_ms=ac_read_tick,
        done_ms=ac_read_tick,
        t_ms=ac_read_tick,
    )

    # --- S2: pre_op_id -> 10 invalid_cases -> post_op_id ---
    pre_tick = ac_read_tick + 100.0
    pre_frame = ac_read_frame + 1.0
    pre_num = dict(ac_read_num)
    pre_num["tick_ms"] = pre_tick
    pre_num["dtsum_ms"] = pre_tick - ac_set_tick
    pre_num["frame"] = pre_frame
    pre_op_id = tb.add_op(
        verb="env_read",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={},
        res_num=pre_num,
        frame_done=int(pre_frame),
        recv_ms=pre_tick,
        done_ms=pre_tick,
        t_ms=pre_tick,
    )

    cur_tick = pre_tick
    cur_frame = pre_frame
    bypass_op_id = None
    for idx_inv, inv_req in enumerate(invalid_cases):
        cur_tick += 20.0
        cur_frame += 1.0
        ok_req, exp_reason = s_tiempo_eval.validate_env_request(inv_req)
        assert not ok_req
        if fault == "bypass_range_gate" and math.isclose(float(inv_req.get("overcast", 0.0)), 1.20, abs_tol=1e-5):
            # En mut-bypass_range_gate (§4 S2, §6), el runner encola overcast=1.20 con bypass_gate=True
            # y el servidor lo rechaza con status="rejected", reason="bad_args"
            bypass_op_id = tb.add_op(
                verb="env_set",
                enq_str={"qa_fault": wire.QA_FAULT_NONE},
                enq_num={k: float(v) for k, v in inv_req.items()},
                status="rejected",
                reason="bad_args",
                frame_done=int(cur_frame),
                recv_ms=cur_tick,
                done_ms=cur_tick,
                t_ms=cur_tick,
            )
            tb.add_gate_event(
                step="S2",
                case_id=f"invalid_{idx_inv}",
                decision="accepted",
                reason="bypass_gate",
                request=inv_req,
                h_ms=cur_tick,
                op_id=bypass_op_id,
            )
        else:
            tb.add_gate_event(
                step="S2",
                case_id=f"invalid_{idx_inv}",
                decision="rejected",
                reason=exp_reason,
                request=inv_req,
                h_ms=cur_tick,
            )

    post_tick = cur_tick + 50.0
    post_frame = cur_frame + 1.0
    post_num = _make_24_scalars(
        date_dict=preset_a,
        applied_time_mult=1.0,
        overcast_actual=0.85,
        fog_actual=0.25,
        rain_actual=0.60,
        overcast_forecast=0.85,
        fog_forecast=0.25,
        rain_forecast=0.60,
        env_set_count_n=set_count,
        tick_ms=post_tick,
        dtsum_ms=post_tick - ac_set_tick,
        frame=post_frame,
        set_tick_ms=ac_set_tick,
        date_set_tick_ms=ac_set_tick,
        conv_b=1.0,
        conv_tick_ms=ac_set_tick,
        conv_dtsum_ms=0.0,
        conv_frame=ac_set_frame,
    )
    post_op_id = tb.add_op(
        verb="env_read",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={},
        res_num=post_num,
        frame_done=int(post_frame),
        recv_ms=post_tick,
        done_ms=post_tick,
        t_ms=post_tick,
    )

    # --- S3: preset_b -> +125000 ms -> partial_fog ---
    set_count += 1.0
    b_set_tick = post_tick + 100.0
    b_set_frame = post_frame + 1.0
    b_set_num = _make_24_scalars(
        date_dict=preset_b,
        applied_time_mult=1.0,
        overcast_actual=0.15,
        fog_actual=0.0,
        rain_actual=0.0,
        overcast_forecast=0.15,
        fog_forecast=0.0,
        rain_forecast=0.0,
        env_set_count_n=set_count,
        tick_ms=b_set_tick,
        dtsum_ms=0.0,
        frame=b_set_frame,
        set_tick_ms=b_set_tick,
        date_set_tick_ms=b_set_tick,
        conv_b=1.0,
        conv_tick_ms=b_set_tick,
        conv_dtsum_ms=0.0,
        conv_frame=b_set_frame,
    )
    b_set_id = tb.add_op(
        verb="env_set",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={k: float(v) for k, v in preset_b.items()},
        res_num=b_set_num,
        frame_done=int(b_set_frame),
        recv_ms=b_set_tick,
        done_ms=b_set_tick,
        t_ms=b_set_tick,
    )
    tb.add_gate_event(
        step="S3",
        case_id="preset_b",
        decision="accepted",
        reason="ok",
        request=preset_b,
        h_ms=b_set_tick,
        op_id=b_set_id,
    )

    b_read_tick = b_set_tick + float(b_read_http_delay_ms)
    b_read_frame = b_set_frame + max(1.0, round(b_read_http_delay_ms / 100.0))
    b_read_date = _add_minutes_to_date(preset_b, (b_read_tick - b_set_tick) / 60000.0)
    b_read_num = _make_24_scalars(
        date_dict=b_read_date,
        applied_time_mult=1.0,
        overcast_actual=0.15,
        fog_actual=0.0,
        rain_actual=0.0,
        overcast_forecast=0.15,
        fog_forecast=0.0,
        rain_forecast=0.0,
        env_set_count_n=set_count,
        tick_ms=b_read_tick,
        dtsum_ms=b_read_tick - b_set_tick,
        frame=b_read_frame,
        set_tick_ms=b_set_tick,
        date_set_tick_ms=b_set_tick,
        conv_b=1.0,
        # Ronda 6 (Sol 2): b_set convergio en su frame, asi que b_read repite sus sellos (los del primer frame convergido
        # no cambian hasta el siguiente env_set); antes publicaba otro tick y otra integracion en el mismo frame.
        conv_tick_ms=b_set_tick,
        conv_dtsum_ms=0.0,
        conv_frame=b_set_frame,
    )
    b_read_id = tb.add_op(
        verb="env_read",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={},
        res_num=b_read_num,
        frame_done=int(b_read_frame),
        recv_ms=b_read_tick,
        done_ms=b_read_tick,
        t_ms=b_read_tick,
    )

    # Avance de +125000 ms antes de partial_fog (N16)
    sim_tick = b_read_tick + 125000.0
    sim_frame = b_read_frame + 1250.0
    sim_date = _add_minutes_to_date(preset_b, (sim_tick - b_set_tick) / 60000.0)
    sim_read_num = _make_24_scalars(
        date_dict=sim_date,
        applied_time_mult=1.0,
        overcast_actual=0.15,
        fog_actual=0.0,
        rain_actual=0.0,
        overcast_forecast=0.15,
        fog_forecast=0.0,
        rain_forecast=0.0,
        env_set_count_n=set_count,
        tick_ms=sim_tick,
        dtsum_ms=sim_tick - b_set_tick,
        frame=sim_frame,
        set_tick_ms=b_set_tick,
        date_set_tick_ms=b_set_tick,
        conv_b=1.0,
        conv_tick_ms=b_set_tick,
        conv_dtsum_ms=0.0,
        conv_frame=b_set_frame,
    )
    tb.add_op(
        verb="env_read",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={"sim_dt_ms": 125000.0},
        res_num=sim_read_num,
        frame_done=int(sim_frame),
        recv_ms=sim_tick,
        done_ms=sim_tick,
        t_ms=sim_tick,
    )

    set_count += 1.0
    p_set_tick = sim_tick + 100.0
    p_set_frame = sim_frame + 1.0
    p_date = _add_minutes_to_date(preset_b, (p_set_tick - b_set_tick) / 60000.0)
    p_set_num = _make_24_scalars(
        date_dict=p_date,
        applied_time_mult=1.0,
        overcast_actual=0.15,
        fog_actual=0.40,
        rain_actual=0.0,
        overcast_forecast=0.15,
        fog_forecast=0.40,
        rain_forecast=0.0,
        env_set_count_n=set_count,
        tick_ms=p_set_tick,
        dtsum_ms=0.0,
        frame=p_set_frame,
        set_tick_ms=p_set_tick,
        date_set_tick_ms=b_set_tick,
        conv_b=1.0,
        conv_tick_ms=p_set_tick,
        conv_dtsum_ms=0.0,
        conv_frame=p_set_frame,
    )
    partial_set_id = tb.add_op(
        verb="env_set",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={"fog": 0.40},
        res_num=p_set_num,
        frame_done=int(p_set_frame),
        recv_ms=p_set_tick,
        done_ms=p_set_tick,
        t_ms=p_set_tick,
    )
    tb.add_gate_event(
        step="S3",
        case_id="partial_fog",
        decision="accepted",
        reason="ok",
        request=partial_fog,
        h_ms=p_set_tick,
        op_id=partial_set_id,
    )

    p_read_tick = p_set_tick + 100.0
    p_read_frame = p_set_frame + 1.0
    p_read_date = _add_minutes_to_date(preset_b, (p_read_tick - b_set_tick) / 60000.0)
    p_read_num = _make_24_scalars(
        date_dict=p_read_date,
        applied_time_mult=1.0,
        overcast_actual=0.15,
        fog_actual=0.40,
        rain_actual=0.0,
        overcast_forecast=0.15,
        fog_forecast=0.40,
        rain_forecast=0.0,
        env_set_count_n=set_count,
        tick_ms=p_read_tick,
        dtsum_ms=100.0,
        frame=p_read_frame,
        set_tick_ms=p_set_tick,
        date_set_tick_ms=b_set_tick,
        conv_b=1.0,
        conv_tick_ms=p_set_tick,
        conv_dtsum_ms=0.0,
        conv_frame=p_set_frame,
    )
    partial_read_id = tb.add_op(
        verb="env_read",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={},
        res_num=p_read_num,
        frame_done=int(p_read_frame),
        recv_ms=p_read_tick,
        done_ms=p_read_tick,
        t_ms=p_read_tick,
    )

    # --- S4: divergencia y restauracion aisladas para overcast, fog y rain ---
    s4_tick = p_read_tick
    s4_frame = p_read_frame

    def _emit_s4_pair(
        *,
        case_prefix: str,
        div_req: dict[str, float],
        rest_req: dict[str, float],
        div_ov_act: float,
        div_fg_act: float,
        div_rn_act: float,
        div_ov_fc: float,
        div_fg_fc: float,
        div_rn_fc: float,
        rest_ov_act: float,
        rest_fg_act: float,
        rest_rn_act: float,
        rest_ov_fc: float,
        rest_fg_fc: float,
        rest_rn_fc: float,
    ) -> tuple[str, str, str, str]:
        nonlocal set_count, s4_tick, s4_frame
        # Divergencia (interp_s=600.0)
        set_count += 1.0
        s4_tick += 100.0
        s4_frame += 1.0
        d_set_tick = s4_tick
        d_date = _add_minutes_to_date(preset_b, (d_set_tick - b_set_tick) / 60000.0)
        d_set_num = _make_24_scalars(
            date_dict=d_date,
            overcast_actual=div_ov_act,
            fog_actual=div_fg_act,
            rain_actual=div_rn_act,
            overcast_forecast=div_ov_fc,
            fog_forecast=div_fg_fc,
            rain_forecast=div_rn_fc,
            env_set_count_n=set_count,
            tick_ms=d_set_tick,
            dtsum_ms=0.0,
            frame=s4_frame,
            set_tick_ms=d_set_tick,
            date_set_tick_ms=b_set_tick,
            conv_b=0.0,
        )
        d_set_id = tb.add_op(
            verb="env_set",
            enq_str={"qa_fault": wire.QA_FAULT_NONE},
            enq_num=div_req,
            res_num=d_set_num,
            frame_done=int(s4_frame),
            recv_ms=d_set_tick,
            done_ms=d_set_tick,
            t_ms=d_set_tick,
        )
        tb.add_gate_event(
            step="S4",
            case_id=f"{case_prefix}_div",
            decision="accepted",
            reason="ok",
            request=div_req,
            h_ms=d_set_tick,
            op_id=d_set_id,
        )

        s4_tick += 50.0
        s4_frame += 1.0
        d_read_date = _add_minutes_to_date(preset_b, (s4_tick - b_set_tick) / 60000.0)
        d_read_num = _make_24_scalars(
            date_dict=d_read_date,
            overcast_actual=div_ov_act,
            fog_actual=div_fg_act,
            rain_actual=div_rn_act,
            overcast_forecast=div_ov_fc,
            fog_forecast=div_fg_fc,
            rain_forecast=div_rn_fc,
            env_set_count_n=set_count,
            tick_ms=s4_tick,
            dtsum_ms=50.0,
            frame=s4_frame,
            set_tick_ms=d_set_tick,
            date_set_tick_ms=b_set_tick,
            conv_b=0.0,
        )
        d_read_id = tb.add_op(
            verb="env_read",
            enq_str={"qa_fault": wire.QA_FAULT_NONE},
            enq_num={},
            res_num=d_read_num,
            frame_done=int(s4_frame),
            recv_ms=s4_tick,
            done_ms=s4_tick,
            t_ms=s4_tick,
        )

        # Restauracion (interp_s=0.0)
        set_count += 1.0
        s4_tick += 100.0
        s4_frame += 1.0
        r_set_tick = s4_tick
        r_set_frame = s4_frame
        r_date = _add_minutes_to_date(preset_b, (r_set_tick - b_set_tick) / 60000.0)
        r_set_num = _make_24_scalars(
            date_dict=r_date,
            overcast_actual=rest_ov_act,
            fog_actual=rest_fg_act,
            rain_actual=rest_rn_act,
            overcast_forecast=rest_ov_fc,
            fog_forecast=rest_fg_fc,
            rain_forecast=rest_rn_fc,
            env_set_count_n=set_count,
            tick_ms=r_set_tick,
            dtsum_ms=0.0,
            frame=r_set_frame,
            set_tick_ms=r_set_tick,
            date_set_tick_ms=b_set_tick,
            conv_b=1.0,
            conv_tick_ms=r_set_tick,
            conv_dtsum_ms=0.0,
            conv_frame=r_set_frame,
        )
        r_set_id = tb.add_op(
            verb="env_set",
            enq_str={"qa_fault": wire.QA_FAULT_NONE},
            enq_num=rest_req,
            res_num=r_set_num,
            frame_done=int(r_set_frame),
            recv_ms=r_set_tick,
            done_ms=r_set_tick,
            t_ms=r_set_tick,
        )
        tb.add_gate_event(
            step="S4",
            case_id=f"{case_prefix}_rest",
            decision="accepted",
            reason="ok",
            request=rest_req,
            h_ms=r_set_tick,
            op_id=r_set_id,
        )

        s4_tick += 50.0
        s4_frame += 1.0
        r_read_date = _add_minutes_to_date(preset_b, (s4_tick - b_set_tick) / 60000.0)
        r_read_num = _make_24_scalars(
            date_dict=r_read_date,
            overcast_actual=rest_ov_act,
            fog_actual=rest_fg_act,
            rain_actual=rest_rn_act,
            overcast_forecast=rest_ov_fc,
            fog_forecast=rest_fg_fc,
            rain_forecast=rest_rn_fc,
            env_set_count_n=set_count,
            tick_ms=s4_tick,
            dtsum_ms=50.0,
            frame=s4_frame,
            set_tick_ms=r_set_tick,
            date_set_tick_ms=b_set_tick,
            conv_b=1.0,
            conv_tick_ms=r_set_tick,
            conv_dtsum_ms=0.0,
            conv_frame=r_set_frame,
        )
        r_read_id = tb.add_op(
            verb="env_read",
            enq_str={"qa_fault": wire.QA_FAULT_NONE},
            enq_num={},
            res_num=r_read_num,
            frame_done=int(s4_frame),
            recv_ms=s4_tick,
            done_ms=s4_tick,
            t_ms=s4_tick,
        )
        return d_set_id, d_read_id, r_set_id, r_read_id

    ov_div_set_id, ov_div_read_id, ov_rest_set_id, ov_restored_read_id = _emit_s4_pair(
        case_prefix="ov",
        div_req={"interp_s": 600.0, "min_dur_s": 600.0, "overcast": 0.85},
        rest_req={"interp_s": 0.0, "min_dur_s": 0.0, "overcast": 0.85},
        div_ov_act=0.15,
        div_fg_act=0.40,
        div_rn_act=0.0,
        div_ov_fc=0.85,
        div_fg_fc=0.40,
        div_rn_fc=0.0,
        rest_ov_act=0.85,
        rest_fg_act=0.40,
        rest_rn_act=0.0,
        rest_ov_fc=0.85,
        rest_fg_fc=0.40,
        rest_rn_fc=0.0,
    )

    fog_div_set_id, fog_div_read_id, fog_rest_set_id, fog_restored_read_id = _emit_s4_pair(
        case_prefix="fog",
        div_req={"fog": 0.90, "interp_s": 600.0, "min_dur_s": 600.0},
        rest_req={"fog": 0.40, "interp_s": 0.0, "min_dur_s": 0.0},
        div_ov_act=0.85,
        div_fg_act=0.40,
        div_rn_act=0.0,
        div_ov_fc=0.85,
        div_fg_fc=0.90,
        div_rn_fc=0.0,
        rest_ov_act=0.85,
        rest_fg_act=0.40,
        rest_rn_act=0.0,
        rest_ov_fc=0.85,
        rest_fg_fc=0.40,
        rest_rn_fc=0.0,
    )

    rr_deltas = rain_restored_actual_deltas or {}
    rr_ov = 0.85 + float(rr_deltas.get("overcast", 0.0))
    rr_fg = 0.40 + float(rr_deltas.get("fog", 0.0))
    rr_rn = 0.0 + float(rr_deltas.get("rain", 0.0))

    rain_div_set_id, rain_div_read_id, rain_rest_set_id, rain_restored_read_id = _emit_s4_pair(
        case_prefix="rain",
        div_req={"interp_s": 600.0, "min_dur_s": 600.0, "rain": 0.75},
        rest_req={"interp_s": 0.0, "min_dur_s": 0.0, "rain": 0.0},
        div_ov_act=0.85,
        div_fg_act=0.40,
        div_rn_act=0.0,
        div_ov_fc=0.85,
        div_fg_fc=0.40,
        div_rn_fc=0.75,
        rest_ov_act=rr_ov,
        rest_fg_act=rr_fg,
        rest_rn_act=rr_rn,
        rest_ov_fc=0.85,
        rest_fg_fc=0.40,
        rest_rn_fc=0.0,
    )

    summary_ops = {
        "a_clean_read_op_id": a_clean_read_id,
        "a_clean_set_op_id": a_clean_set_id,
        "b_read_op_id": b_read_id,
        "b_set_op_id": b_set_id,
        "ev": "scenario_summary",
        "fog_div_read_op_id": fog_div_read_id,
        "fog_div_set_op_id": fog_div_set_id,
        "fog_rest_set_op_id": fog_rest_set_id,
        "fog_restored_read_op_id": fog_restored_read_id,
        "ov_div_read_op_id": ov_div_read_id,
        "ov_div_set_op_id": ov_div_set_id,
        "ov_rest_set_op_id": ov_rest_set_id,
        "ov_restored_read_op_id": ov_restored_read_id,
        "partial_read_op_id": partial_read_id,
        "partial_set_op_id": partial_set_id,
        "post_op_id": post_op_id,
        "pre_op_id": pre_op_id,
        "preset_a_set_op_id": pa_set_id,
        "rain_div_read_op_id": rain_div_read_id,
        "rain_div_set_op_id": rain_div_set_id,
        "rain_rest_set_op_id": rain_rest_set_id,
        "rain_restored_read_op_id": rain_restored_read_id,
        "s0_read_op_id": s0_read_id,
        "s0_set_op_id": s0_set_id,
        "s1_end_read_op_id": s1_end_read_id,
        "watch_op_id": watch_op_id,
    }
    if include_scenario_summary:
        tb.scenario_rows.append(summary_ops)

    manifest = {
        "argv": ["s_tiempo_run.py", "--part", part_dir.name],
        "both": True,
        "build": "offline",
        "execution_identity": {"mode": "offline", "part": part_dir.name},
        "faults": [fault] if fault else [],
        "id": "S-tiempo",
        "identity": identity,
        "kind": "spike",
        "params": dict(identity["params"]),
        "schema": gate_core.SCHEMA_MANIFEST,
        "started_utc": gate_core.utc_now(),
    }
    part_json = {
        "build": "offline",
        "fault": fault,
        "op_nonce": op_nonce,
        "part": part_dir.name,
        "spike": "S-tiempo",
    }
    gate_core.write_json(part_dir / "manifest.json", manifest)
    gate_core.write_json(part_dir / "part.json", part_json)
    if fault:
        if fault == "bypass_range_gate":
            inj_payload = {
                "applied": True,
                "fault": fault,
                "kind": "scenario",
                "observable_effect": {
                    "enqueued_verb": "env_set",
                    "peer_reason": "bad_args",
                    "peer_status": "rejected",
                },
                "target": bypass_op_id,
            }
        else:
            inj_payload = {
                "applied": True,
                "fault": fault,
                "kind": "qa_fault",
                "observable_effect": {"qa_fault": qa_fault_str},
                "target": pa_set_id,
            }
        gate_core.write_json(part_dir / "injection.json", inj_payload)

    bridge_text = "\n".join(json.dumps(r, sort_keys=True) for r in tb.bridge_rows) + "\n"
    (samples_dir / "bridge.jsonl").write_text(bridge_text, encoding="utf-8")
    scen_text = "\n".join(json.dumps(r, sort_keys=True) for r in tb.scenario_rows) + "\n"
    (samples_dir / "scenario.jsonl").write_text(scen_text, encoding="utf-8")

    return {
        "bridge_rows": tb.bridge_rows,
        "manifest": manifest,
        "ops": summary_ops,
        "scenario_rows": tb.scenario_rows,
    }


# --- Ayudas para alterar una parte sintetica ya escrita (ronda 3) ---


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")


def _repack_result(res_ev: dict, unp: dict) -> None:
    """Reempaqueta el read de un evento result tras tocar su payload y recalcula su body_len."""
    packed = _pack(num=unp["num"], str_map=unp["str"], rows=unp["rows"], ncol=unp["ncol"], scol=unp["scol"])
    packed["has"] = ["payload"]
    res_obj = dict(res_ev["result"])
    res_obj["read"] = packed
    res_ev["result"] = res_obj
    res_ev["body_len"] = len(json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))


def _result_num(pdir: Path, op_id: str) -> dict:
    for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl"):
        if r.get("ev") == "result" and r.get("op_id") == op_id:
            return dict(wire.unpack_payload(r["result"]["read"])["num"])
    raise AssertionError(f"sin resultado en bridge.jsonl para {op_id}")


def _rewrite_result_nums(pdir: Path, updates: dict[str, dict]) -> None:
    """Cambia escalares del payload de los resultados indicados ({op_id: {clave: valor}}) en bridge.jsonl."""
    bpath = pdir / "samples" / "bridge.jsonl"
    rows = f03_common.read_jsonl(bpath)
    touched = set()
    for r in rows:
        if r.get("ev") == "result" and r.get("op_id") in updates:
            unp = wire.unpack_payload(r["result"]["read"])
            unp["num"].update(updates[r["op_id"]])
            _repack_result(r, unp)
            touched.add(r["op_id"])
    if touched != set(updates):
        raise AssertionError(f"resultados no encontrados: {sorted(set(updates) - touched)}")
    _write_jsonl(bpath, rows)


def _drop_ops(pdir: Path, op_ids) -> None:
    """Quita de bridge.jsonl todos los eventos (enq, poll, deliver, result) de esas ordenes."""
    drop = set(op_ids)
    bpath = pdir / "samples" / "bridge.jsonl"
    rows = [
        r
        for r in f03_common.read_jsonl(bpath)
        if r.get("op_id") not in drop and not drop.intersection(r.get("op_ids") or [])
    ]
    _write_jsonl(bpath, rows)


def _rewrite_watch_rows(pdir: Path, fn) -> None:
    """Aplica fn(row) a cada fila de env_watch_start de las paginas job_read de bridge.jsonl y reempaqueta."""
    bpath = pdir / "samples" / "bridge.jsonl"
    rows = f03_common.read_jsonl(bpath)
    jr_ids = {r.get("op_id") for r in rows if r.get("ev") == "enq" and r.get("verb") == "job_read"}
    for r in rows:
        if r.get("ev") == "result" and r.get("op_id") in jr_ids:
            unp = wire.unpack_payload(r["result"]["read"])
            for row in unp["rows"]:
                fn(row)
            _repack_result(r, unp)
    _write_jsonl(bpath, rows)


def _bridge_times(pdir: Path, op_id: str) -> dict[str, float]:
    """t_ms del enq y del primer result HTTP 200 de una orden (el reloj del bridge, el mismo que h_ms)."""
    out: dict[str, float] = {}
    for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl"):
        if r.get("op_id") != op_id:
            continue
        if r.get("ev") == "enq" and "enq_t_ms" not in out:
            out["enq_t_ms"] = float(r["t_ms"])
        if r.get("ev") == "result" and r.get("http") == 200 and "res_t_ms" not in out:
            out["res_t_ms"] = float(r["t_ms"])
    return out


def _checks_by_id(verdict: dict) -> dict[str, tuple[str, str]]:
    return {c["id"]: (c["status"], c["detail"]) for c in verdict["checks"]}


# --- Ayudas de la ronda 4 ---


def _rewrite_enq_num(pdir: Path, op_id: str, new_num: dict) -> None:
    """Sustituye los argumentos numericos (nk/nv) del enq de una orden en bridge.jsonl; sk/sv se conservan."""
    bpath = pdir / "samples" / "bridge.jsonl"
    rows = f03_common.read_jsonl(bpath)
    hit = False
    for r in rows:
        if r.get("ev") == "enq" and r.get("op_id") == op_id:
            r["args"]["nk"] = list(new_num.keys())
            r["args"]["nv"] = [float(v) for v in new_num.values()]
            hit = True
    if not hit:
        raise AssertionError(f"sin enq para {op_id}")
    _write_jsonl(bpath, rows)


def _rewrite_gate_request(pdir: Path, case_id: str, new_req: dict) -> None:
    """Sustituye la solicitud de la fila backend_gate de ese case_id en scenario.jsonl."""
    spath = pdir / "samples" / "scenario.jsonl"
    rows = f03_common.read_jsonl(spath)
    hit = False
    for r in rows:
        if r.get("ev") == "backend_gate" and r.get("case_id") == case_id:
            r["request"] = dict(new_req)
            hit = True
    if not hit:
        raise AssertionError(f"sin backend_gate para {case_id}")
    _write_jsonl(spath, rows)


def _env_op_ids(pdir: Path) -> list[str]:
    """op_id de las ordenes env_set/env_read al server, en orden del bridge."""
    return [
        r["op_id"]
        for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
        if r.get("ev") == "enq" and r.get("peer") == "server" and r.get("verb") in ("env_set", "env_read")
    ]


def _to_build(pdir: Path, build: str) -> None:
    """Pasa una parte sintetica a otro build (manifiesto, identidad y hello), con git_dirty = False como en partida.

    Ronda 6: en partida quita sim_run_ms y sim_dt_ms de las ordenes, que son solo de offline (brief §3.1)."""
    man = gate_core.read_json(pdir / "manifest.json")
    man["build"] = build
    man["identity"]["build"] = build
    man["identity"]["git_dirty"] = False
    man["identity"]["peer_builds"] = {"client": build, "server": build}
    gate_core.write_json(pdir / "manifest.json", man)
    bpath = pdir / "samples" / "bridge.jsonl"
    rows = f03_common.read_jsonl(bpath)
    for r in rows:
        if r.get("ev") == "hello":
            r["args"]["build"] = build
        if build != "offline" and r.get("ev") == "enq" and isinstance(r.get("args"), dict):
            keep = [i for i, k in enumerate(r["args"].get("nk") or []) if not str(k).startswith("sim_")]
            r["args"]["nk"] = [r["args"]["nk"][i] for i in keep]
            r["args"]["nv"] = [r["args"]["nv"][i] for i in keep]
    _write_jsonl(bpath, rows)


def _shift_env_ticks_after(pdir: Path, op_id: str, delta_ms: float, since_tick: float) -> None:
    """Desplaza delta_ms los relojes y sellos de los resultados env_* posteriores a op_id que pasan de since_tick."""
    ids = _env_op_ids(pdir)
    upd = {}
    for oid in ids[ids.index(op_id) + 1 :]:
        n = _result_num(pdir, oid)
        upd[oid] = {
            k: n[k] + delta_ms for k in ("tick_ms", "set_tick_ms", "date_set_tick_ms", "conv_tick_ms") if n[k] > since_tick
        }
    _rewrite_result_nums(pdir, upd)


def _terminal_job_read_ids(brows: list[dict]) -> list[str]:
    """Ronda 6: op_id de los job_read cuya respuesta ve el trabajo en estado terminal, en orden del bridge (los de
    running, obligatorios en partida, no son paginas del trabajo terminado)."""
    jr_ids = [r["op_id"] for r in brows if r.get("ev") == "enq" and r.get("verb") == "job_read"]
    wanted = set(jr_ids)
    states: dict[str, str] = {}
    for r in brows:
        if r.get("ev") == "result" and r.get("op_id") in wanted and r["result"].get("status") == "done":
            states[r["op_id"]] = str(wire.unpack_payload(r["result"]["read"])["str"].get("state") or "")
    return [oid for oid in jr_ids if states.get(oid) in f03_common.TERMINAL_JOB_STATES]


def _replace_watch_rows(pdir: Path, all_rows: list[dict]) -> None:
    """Rehace las paginas job_read terminales del trabajo de env_watch_start con all_rows, en el hueco de las originales
    (Ronda 6: los job_read en running se quedan como estaban)."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    terminal_ids = set(_terminal_job_read_ids(brows))
    enq = [r for r in brows if r.get("ev") == "enq" and r.get("op_id") in terminal_ids]
    job_id = enq[0]["args"]["sv"][enq[0]["args"]["sk"].index("job")]
    first = brows.index(enq[0])
    jr_ids = {r["op_id"] for r in enq}
    rest = [r for r in brows if r.get("op_id") not in jr_ids and not jr_ids.intersection(r.get("op_ids") or [])]
    tb = _BridgeTraceBuilder(op_nonce=enq[0]["op_id"].rsplit("-", 1)[0])
    tb.seq = 700
    page_size = 4
    pages_n = math.ceil(len(all_rows) / page_size)
    t0 = float(enq[0]["t_ms"])
    # Ronda 8 (punto 5): el sobre de cada pagina terminal, en el frame de la ultima fila (FINAL) y no antes de su tick:
    # el trabajo solo se ve terminado desde el frame de FINAL (DSBX_QA_Jobs.c:379-397). Hasta la r7 llevaban frame 10.
    last_frame = int(float(all_rows[-1]["frame"]))
    done0 = max(t0, float(all_rows[-1]["tick_ms"]))
    for pno in range(pages_n):
        tb.add_op(
            verb="job_read",
            enq_str={"job": job_id},
            enq_num={"page_n": float(pno)},
            res_str={"job": job_id, "reason": "done", "state": "done"},
            res_num={
                "page_n": float(pno),
                "page_size_n": float(page_size),
                "pages_n": float(pages_n),
                "rows_total_n": float(len(all_rows)),
                "truncated_b": 0.0,
            },
            res_rows=all_rows[pno * page_size : (pno + 1) * page_size],
            ncol=s_tiempo_eval.ENV_WATCH_COLS,
            frame_done=last_frame,
            recv_ms=done0 + pno,
            done_ms=done0 + pno,
            t_ms=t0 + pno,
        )
    _write_jsonl(bpath, rest[:first] + tb.bridge_rows + rest[first:])


def _watch_rows(pdir: Path) -> list[dict]:
    """Filas del trabajo segun las paginas terminales (Ronda 6: las de los job_read en running no se cuentan)."""
    rows: list[dict] = []
    brows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
    jr_ids = set(_terminal_job_read_ids(brows))
    for r in brows:
        if r.get("ev") == "result" and r.get("op_id") in jr_ids:
            rows.extend(wire.unpack_payload(r["result"]["read"])["rows"])
    return rows


# --- Ayudas de la ronda 5 ---


def _insert_bridge_after(pdir: Path, after_op_id: str, new_rows: list[dict]) -> None:
    """Inserta eventos de bridge.jsonl justo despues del ultimo evento de la orden after_op_id."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    pos = max(i for i, r in enumerate(brows) if r.get("op_id") == after_op_id) + 1
    _write_jsonl(bpath, brows[:pos] + list(new_rows) + brows[pos:])


def _insert_env_read_after(pdir: Path, after_op_id: str, num: dict, seq: int) -> str:
    """Inserta una env_read al server (con su sobre en el mismo tick y frame que su payload) tras after_op_id."""
    tb = _BridgeTraceBuilder(op_nonce="1122334455667788")
    tb.seq = seq
    oid = tb.add_op(
        verb="env_read",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num={},
        res_num=num,
        frame_done=int(num["frame"]),
        recv_ms=float(num["tick_ms"]),
        done_ms=float(num["tick_ms"]),
        t_ms=float(num["tick_ms"]),
    )
    _insert_bridge_after(pdir, after_op_id, tb.bridge_rows)
    return oid


def _add_running_job_reads(pdir: Path, ops: dict, every_ms: float = 5000.0, until_ms: float | None = None, seq: int = 900) -> int:
    """Ronda 6: los job_read de la pagina 0 que el runner de partida hace mientras el trabajo esta en running (brief §4 S1,
    :110: cada 5000 ms). Uno cada every_ms desde preset_a_set (+100 ms de latencia) hasta la fila FINAL, o hasta until_ms
    desde preset_a_set. Su sobre lleva el frame del nucleo segun el contador independiente (el ritmo de preset_a_set a
    s1_end_read) y ven las filas ya emitidas: las de tick_ms <= el suyo, tal como esten en las paginas terminales."""
    rows = _watch_rows(pdir)
    pa = _result_num(pdir, ops["preset_a_set_op_id"])
    end = _result_num(pdir, ops["s1_end_read_op_id"])
    t0, f0 = float(pa["tick_ms"]), float(pa["frame"])
    frames_per_ms = (float(end["frame"]) - f0) / (float(end["tick_ms"]) - t0)
    final_tick = float(rows[-1]["tick_ms"])
    job_id = None
    for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl"):
        if r.get("ev") == "enq" and r.get("verb") == "job_read":
            job_id = r["args"]["sv"][r["args"]["sk"].index("job")]
            break
    tb = _BridgeTraceBuilder(op_nonce="1122334455667788")
    tb.seq = seq
    n = 0
    while True:
        tick = t0 + every_ms * (n + 1) + 100.0
        if tick >= final_tick or (until_ms is not None and tick - t0 > until_ms):
            break
        seen = sum(1 for r in rows if float(r["tick_ms"]) <= tick)
        tb.add_op(
            verb="job_read",
            enq_str={"job": job_id},
            enq_num={"page_n": 0.0},
            res_str={"job": job_id, "reason": "", "state": "running"},
            res_num={"page_n": 0.0, "pages_n": float(math.ceil(seen / 4)), "rows_total_n": float(seen)},
            res_rows=[dict(r) for r in rows[0 : min(4, seen)]],
            ncol=s_tiempo_eval.ENV_WATCH_COLS,
            frame_done=int(round(f0 + (tick - t0) * frames_per_ms)),
            recv_ms=tick,
            done_ms=tick,
            t_ms=tick,
        )
        n += 1
    _insert_bridge_after(pdir, ops["watch_op_id"], tb.bridge_rows)
    return n


def _set_result_envelope(pdir: Path, op_id: str, *, done_ms: float, frame_done: int) -> None:
    """Ronda 6: mueve el sobre del nucleo de una orden (recv/done y frame_recv/frame_done) junto con su payload."""
    bpath = pdir / "samples" / "bridge.jsonl"
    rows = f03_common.read_jsonl(bpath)
    hit = False
    for r in rows:
        if r.get("ev") == "result" and r.get("op_id") == op_id:
            res_obj = dict(r["result"])
            res_obj.update({"done_ms": float(done_ms), "recv_ms": float(done_ms)})
            res_obj.update({"frame_done": int(frame_done), "frame_recv": int(frame_done)})
            r["result"] = res_obj
            r["body_len"] = len(json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
            hit = True
    if not hit:
        raise AssertionError(f"sin resultado para {op_id}")
    _write_jsonl(bpath, rows)


def _partida_part(pdir: Path, build: str = "diag", **kw) -> dict:
    """Parte sintetica de partida con la env_read de ancla antes de S0 (brief §4 S0 y su enmienda del 2026-11-17), sin
    argumentos sim_* y con los job_read en running cada 5000 ms (Ronda 6, brief §4 S1)."""
    info = _build_synthetic_part(pdir, pre_s0_anchor_read=True, **kw)
    _to_build(pdir, build)
    _add_running_job_reads(pdir, info["ops"])
    return info


# --- Ayudas de la ronda 7 ---


def _r7_rebuild_s1(
    pdir: Path,
    ops: dict,
    dt_tick: list[float],
    dt_sum: list[float] | None = None,
    sample_step_ms: float = 15000.0,
    partida: bool = True,
) -> dict:
    """Ronda 7: rehace las filas de S1 desde CONV con un frame por elemento de dt_tick (lo que avanza tick_ms) y de
    dt_sum (lo que integra la sonda, timeslice * 1000; por defecto, lo mismo), cortadas como lo hace la sonda del brief
    (§3.2 watch(3), :96-:97): FINAL en el primer frame con dtsum y tick a 300000 ms o mas de CONV; antes, PERIODIC
    cuando dtsum - p_start >= sample_step_ms. Cada fila lleva su rodaja (frames, duracion integrada y el dt mayor), su
    fecha y su testigo en ese frame. s1_end_read pasa al frame, al tick y a la integracion de FINAL, con su sobre en
    partida. La parte tiene CONV en el frame de preset_a_set (s1_conv_delay_ms = 0). Devuelve los frames desde CONV
    ((frame, tick), el 0 es CONV), el indice de frame de cada corte y las filas."""
    preset_a = s_tiempo_eval.load_cases()["preset_a"]
    rows = _watch_rows(pdir)
    conv = rows[0]
    if float(conv["row_kind_n"]) != s_tiempo_eval.ROW_KIND_CONV:
        raise AssertionError("la parte tiene que converger en el frame de preset_a_set")
    pa_tick = float(_result_num(pdir, ops["preset_a_set_op_id"])["tick_ms"])
    f0, t0, d0 = float(conv["frame"]), float(conv["tick_ms"]), float(conv["dtsum_ms"])
    sums = list(dt_sum) if dt_sum is not None else list(dt_tick)
    frames = [(f0, t0)]
    cuts: list[int] = []
    new_rows = [dict(conv)]
    tick, dtsum = t0, d0
    p_start, k_prev, max_dt = d0, 0, 0.0
    for k in range(1, len(dt_tick) + 1):
        tick += float(dt_tick[k - 1])
        dtsum += float(sums[k - 1])
        max_dt = max(max_dt, float(sums[k - 1]))
        frames.append((f0 + k, tick))
        final = (dtsum - d0) >= 300000.0 and (tick - t0) >= 300000.0
        if not final and (dtsum - p_start) < sample_step_ms:
            continue
        date = _add_minutes_to_date(preset_a, (tick - pa_tick) / 60000.0)
        new_rows.append(
            _make_watch_row(
                seq_n=len(new_rows),
                row_kind_n=s_tiempo_eval.ROW_KIND_FINAL if final else s_tiempo_eval.ROW_KIND_PERIODIC,
                frame=f0 + k,
                tick_ms=tick,
                dtsum_ms=dtsum,
                date_dict=date,
                slice_frames_n=float(k - k_prev),
                slice_dur_dtsum_ms=dtsum - p_start,
                slice_max_dt_ms=max_dt,
                worst_date_tick_ms=tick,
                worst_date_dict=date,
            )
        )
        cuts.append(k)
        if final:
            break
        p_start, k_prev, max_dt = dtsum, k, 0.0
    else:
        raise AssertionError("los frames no llegan a FINAL")
    _replace_watch_rows(pdir, new_rows)
    last = new_rows[-1]
    end_upd = {"tick_ms": float(last["tick_ms"]), "dtsum_ms": float(last["dtsum_ms"]), "frame": float(last["frame"])}
    end_upd.update(_add_minutes_to_date(preset_a, (float(last["tick_ms"]) - pa_tick) / 60000.0))
    _rewrite_result_nums(pdir, {ops["s1_end_read_op_id"]: end_upd})
    if partida:
        end_id = ops["s1_end_read_op_id"]
        _set_result_envelope(pdir, end_id, done_ms=end_upd["tick_ms"], frame_done=int(end_upd["frame"]))
    return {"frames": frames, "cuts": cuts, "rows": new_rows}


def _r7_add_running_reads(
    pdir: Path,
    ops: dict,
    s1: dict,
    *,
    phase_ms: float,
    every_ms: float = 5000.0,
    until_ms: float | None = None,
    drop=None,
    foreign=None,
    seq: int = 900,
) -> list[tuple[float, float]]:
    """Ronda 7: los job_read de la pagina 0 que el runner encola por plazo fijo cada every_ms desde preset_a_set +
    phase_ms (brief §4 S1, :110), hasta until_ms desde preset_a_set si se da. El nucleo procesa cada uno en el primer
    frame de S1 con tick_ms >= su llegada: su sobre lleva ese frame y ese tick (done_ms) y ve las filas de frames <= el
    suyo. El que llega al frame de FINAL o despues ya ve el trabajo terminado (las paginas terminales de la parte).
    drop(frame, tick) quita consultas (un runner que se las salta) y foreign(frame, tick) las manda a otro trabajo.
    Devuelve (frame, done_ms) de las del trabajo de env_watch_start."""
    rows = s1["rows"]
    frames = s1["frames"]
    final_k = s1["cuts"][-1]
    t0 = float(_result_num(pdir, ops["preset_a_set_op_id"])["tick_ms"])
    job_id = next(
        r["args"]["sv"][r["args"]["sk"].index("job")]
        for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
        if r.get("ev") == "enq" and r.get("verb") == "job_read"
    )
    tb = _BridgeTraceBuilder(op_nonce="1122334455667788")
    tb.seq = seq
    marks: list[tuple[float, float]] = []
    j = 0
    k = 0
    while True:
        arrival = t0 + phase_ms + every_ms * j
        j += 1
        if until_ms is not None and arrival - t0 > until_ms:
            break
        while k < len(frames) and frames[k][1] < arrival:
            k += 1
        if k >= final_k:
            break
        frame, done = frames[k]
        if drop is not None and drop(frame, done):
            continue
        job = f"{job_id}-otro" if foreign is not None and foreign(frame, done) else job_id
        seen = sum(1 for r in rows if float(r["frame"]) <= frame)
        tb.add_op(
            verb="job_read",
            enq_str={"job": job},
            enq_num={"page_n": 0.0},
            res_str={"job": job, "reason": "", "state": "running"},
            res_num={
                "page_n": 0.0,
                "page_size_n": 4.0,
                "pages_n": float(math.ceil(seen / 4)),
                "rows_total_n": float(seen),
                "truncated_b": 0.0,
            },
            res_rows=[dict(r) for r in rows[0 : min(4, seen)]],
            ncol=s_tiempo_eval.ENV_WATCH_COLS,
            frame_done=int(frame),
            recv_ms=done,
            done_ms=done,
            t_ms=done,
        )
        if job == job_id:
            marks.append((frame, done))
    _insert_bridge_after(pdir, ops["watch_op_id"], tb.bridge_rows)
    return marks


def _r7_drop_result(pdir: Path, op_id: str) -> None:
    """Ronda 7: quita el resultado de una orden; quedan su enq, su poll y su deliver (result_timeout)."""
    bpath = pdir / "samples" / "bridge.jsonl"
    rows = f03_common.read_jsonl(bpath)
    kept = [r for r in rows if not (r.get("ev") == "result" and r.get("op_id") == op_id)]
    if len(kept) != len(rows) - 1:
        raise AssertionError(f"sin un resultado unico para {op_id}")
    _write_jsonl(bpath, kept)


def _r7_label_only_result(pdir: Path, op_id: str) -> None:
    """Ronda 7: el resultado de la orden trae solo una etiqueta de sonda, sin lecturas del motor (label_only)."""
    bpath = pdir / "samples" / "bridge.jsonl"
    rows = f03_common.read_jsonl(bpath)
    hit = False
    for r in rows:
        if r.get("ev") == "result" and r.get("op_id") == op_id:
            unp = wire.unpack_payload(r["result"]["read"])
            unp["num"] = {"time_set_ok": 1.0}
            _repack_result(r, unp)
            hit = True
    if not hit:
        raise AssertionError(f"sin resultado para {op_id}")
    _write_jsonl(bpath, rows)


# --- Ayudas de la ronda 8 ---


def _r8_watch_job_id(pdir: Path, ops: dict) -> str:
    """Ronda 8: el job que publica el resultado de env_watch_start."""
    for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl"):
        if r.get("ev") == "result" and r.get("op_id") == ops["watch_op_id"]:
            return str(wire.unpack_payload(r["result"]["read"])["str"]["job"])
    raise AssertionError("sin resultado de env_watch_start")


def _r8_partida_s1(pdir: Path, build: str, dt_tick, dt_sum=None) -> tuple[dict, dict]:
    """Ronda 8: parte de partida (ancla antes de S0, sin sim_*) con S1 rehecho frame a frame por la ayuda de la r7
    (cortes de la sonda del brief, :96-:97) y todavia sin job_read en running: los pone _r8_runner_reads.

    El constructor va a 10 fps; con frames mas cortos FINAL cae mas frames despues de CONV, y las ordenes de despues
    de s1_end_read (desde a_clean_set) se corren esos frames, payload y sobre, para que el frame no retroceda (R1.6)."""
    ops = _build_synthetic_part(pdir, pre_s0_anchor_read=True)["ops"]
    _to_build(pdir, build)
    s1 = _r7_rebuild_s1(pdir, ops, list(dt_tick), None if dt_sum is None else list(dt_sum))
    end_frame = float(_result_num(pdir, ops["s1_end_read_op_id"])["frame"])
    delta = end_frame + 1.0 - float(_result_num(pdir, ops["a_clean_set_op_id"])["frame"])
    if delta > 0.0:
        ids = _env_op_ids(pdir)
        later = ids[ids.index(ops["s1_end_read_op_id"]) + 1 :]
        upd = {}
        for oid in later:
            num = _result_num(pdir, oid)
            upd[oid] = {"frame": float(num["frame"]) + delta}
            if float(num["conv_frame"]) >= 0.0:
                upd[oid]["conv_frame"] = float(num["conv_frame"]) + delta
        _rewrite_result_nums(pdir, upd)
        bpath = pdir / "samples" / "bridge.jsonl"
        brows = f03_common.read_jsonl(bpath)
        for r in brows:
            if r.get("ev") == "result" and r.get("op_id") in upd:
                res_obj = dict(r["result"])
                res_obj["frame_done"] = int(res_obj["frame_done"]) + int(delta)
                res_obj["frame_recv"] = int(res_obj["frame_recv"]) + int(delta)
                r["result"] = res_obj
                r["body_len"] = len(json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
        _write_jsonl(bpath, brows)
    return ops, s1


def _r8_runner_reads(
    pdir: Path,
    ops: dict,
    s1: dict,
    *,
    first_deadline_ms: float,
    period_ms: float = 5000.0,
    tick_rate: float = 1.0,
    delay_frames=None,
    skip=None,
    response_job: dict | None = None,
) -> dict:
    """Ronda 8: el runner de partida que fija la r7 (plazo fijo), visto en sus dos relojes.

    Encola un job_read de la pagina 0 en cada plazo d_j = first_deadline_ms + period_ms * j de SU reloj, el del bridge
    (t_ms del enq; el constructor sintetico pone ese reloj igual al tick, con preset_a_set encolado en su tick). La
    orden llega al nucleo en el tick a_j = tick(preset_a_set) + (d_j - h(preset_a_set)) * tick_rate (tick_rate > 1: el
    tick corre mas deprisa que el reloj del runner) y se procesa en el primer frame de S1 con tick >= a_j, mas
    delay_frames(j) frames de retraso de proceso; ve las filas de frames <= el suyo. La primera que cae en el frame de
    FINAL o despues ve el trabajo terminado: es la consulta terminal, encolada en su plazo, que _r8_place_terminal_pages
    pone en las paginas terminales. skip(j) quita la consulta j (un runner que se la salta); response_job {j: job}
    cambia el job de su respuesta (None lo quita). Devuelve los (frame, tick) de las consultas en running anadidas, sus
    plazos y la terminal (plazo, frame y tick de FINAL)."""
    rows = s1["rows"]
    frames = s1["frames"]
    final_k = s1["cuts"][-1]
    job_id = _r8_watch_job_id(pdir, ops)
    pa_tick = float(_result_num(pdir, ops["preset_a_set_op_id"])["tick_ms"])
    pa_h = float(_bridge_times(pdir, ops["preset_a_set_op_id"])["enq_t_ms"])
    tb = _BridgeTraceBuilder(op_nonce="5566778899aabbcc")
    tb.seq = 940
    marks: list[tuple[float, float]] = []
    deadlines: list[float] = []
    j = 0
    while True:
        deadline = first_deadline_ms + period_ms * j
        arrival = pa_tick + (deadline - pa_h) * tick_rate
        k = next((i for i, (_f, t) in enumerate(frames) if t >= arrival), len(frames))
        k += int(delay_frames(j)) if delay_frames is not None else 0
        if k >= final_k:
            terminal = {"deadline_ms": deadline, "frame": float(frames[final_k][0]), "tick": float(frames[final_k][1])}
            break
        jj = j
        j += 1
        if skip is not None and skip(jj):
            continue
        frame, done = frames[k]
        seen = sum(1 for r in rows if float(r["frame"]) <= frame)
        res_str = {"job": job_id, "reason": "", "state": "running"}
        if response_job is not None and jj in response_job:
            if response_job[jj] is None:
                del res_str["job"]
            else:
                res_str["job"] = response_job[jj]
        oid = tb.add_op(
            verb="job_read",
            enq_str={"job": job_id},
            enq_num={"page_n": 0.0},
            res_str=res_str,
            res_num={
                "page_n": 0.0,
                "page_size_n": 4.0,
                "pages_n": float(math.ceil(seen / 4)),
                "rows_total_n": float(seen),
                "truncated_b": 0.0,
            },
            res_rows=[dict(r) for r in rows[0 : min(4, seen)]],
            ncol=s_tiempo_eval.ENV_WATCH_COLS,
            frame_done=int(frame),
            recv_ms=done,
            done_ms=done,
            t_ms=deadline,
        )
        # El resultado vuelve al bridge despues del frame que la procesa (reloj del runner).
        for ev in tb.bridge_rows:
            if ev.get("op_id") == oid and ev["ev"] == "result":
                ev["t_ms"] = deadline + max(0.0, done - arrival) / tick_rate + 2.0
        marks.append((float(frame), float(done)))
        deadlines.append(deadline)
    _insert_bridge_after(pdir, ops["watch_op_id"], tb.bridge_rows)
    return {"marks": marks, "deadlines": deadlines, "terminal": terminal}


def _r8_place_terminal_pages(
    pdir: Path, terminal: dict, response_job: dict | None = None, h_shift: float | None = None
) -> None:
    """Ronda 8: la consulta que ve el trabajo terminado es la del plazo que cae en FINAL o despues: se encola en ese
    plazo (reloj del runner) y las demas paginas detras, cada una con su sobre en el frame y el tick de FINAL (EndJob
    fija el estado terminal en el frame de FINAL, DSBX_QA_Jobs.c:379-397). response_job {pagina: job} cambia el job de
    la respuesta de esa pagina (None lo quita). Lo que el constructor pone detras de las paginas (s1_end_read y el resto
    de la parte) se corre h_shift ms en el reloj del bridge (t_ms y h_ms; el tick y los payloads no cambian): por
    defecto, lo justo para que ese reloj no retroceda tras las paginas; con un h_shift negativo, el reloj del runner
    sigue a su ritmo cuando el tick corre mas deprisa (ENV-01 admite hasta un 5 %)."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    term_ids = _terminal_job_read_ids(brows)
    last_page_pos = max(i for i, r in enumerate(brows) if r.get("op_id") in term_ids)
    after = brows[last_page_pos + 1 :]
    first_after_ms = min((float(r["t_ms"]) for r in after if r.get("ev") != "hello"), default=math.inf)
    pages_end_ms = float(terminal["deadline_ms"]) + 3.0 * len(term_ids) + 5.0
    shift = max(0.0, pages_end_ms - first_after_ms) if h_shift is None else float(h_shift)
    if first_after_ms + shift < pages_end_ms:
        raise AssertionError("el reloj del bridge retrocederia tras las paginas terminales")
    if shift != 0.0:
        for r in after:
            r["t_ms"] = float(r["t_ms"]) + shift
        spath = pdir / "samples" / "scenario.jsonl"
        srows = f03_common.read_jsonl(spath)
        for r in srows:
            if isinstance(r.get("h_ms"), (int, float)) and float(r["h_ms"]) >= first_after_ms:
                r["h_ms"] = float(r["h_ms"]) + shift
        _write_jsonl(spath, srows)
    for page, oid in enumerate(term_ids):
        base = float(terminal["deadline_ms"]) + 3.0 * page
        for r in brows:
            if r.get("op_id") != oid and oid not in (r.get("op_ids") or []):
                continue
            if r["ev"] == "enq":
                r["t_ms"] = base
            elif r["ev"] in ("poll", "deliver"):
                r["t_ms"] = base + 1.0
            elif r["ev"] == "result":
                r["t_ms"] = base + 2.0
                res_obj = dict(r["result"])
                res_obj.update({"frame_done": int(terminal["frame"]), "frame_recv": int(terminal["frame"])})
                res_obj.update({"done_ms": float(terminal["tick"]), "recv_ms": float(terminal["tick"])})
                r["result"] = res_obj
                if response_job is not None and page in response_job:
                    unp = wire.unpack_payload(res_obj["read"])
                    if response_job[page] is None:
                        unp["str"].pop("job", None)
                    else:
                        unp["str"]["job"] = response_job[page]
                    _repack_result(r, unp)
                else:
                    r["body_len"] = len(json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
    _write_jsonl(bpath, brows)


def _r8_final_slice(s1: dict, marks: list[tuple[float, float]]) -> dict:
    """Ronda 8: la rodaja que acaba en FINAL: su duracion en el tick, su slice_max_dt_ms, cuantas consultas en running
    caen dentro (por frame) y la ventana de la r7 (5000 ms y su slice_max_dt_ms)."""
    lo, hi = s1["rows"][-2], s1["rows"][-1]
    inside = [m for m in marks if float(lo["frame"]) <= m[0] < float(hi["frame"])]
    return {
        "length_ms": float(hi["tick_ms"]) - float(lo["tick_ms"]),
        "max_dt_ms": float(hi["slice_max_dt_ms"]),
        "inside": len(inside),
        "r7_window_ms": 5000.0 + float(hi["slice_max_dt_ms"]),
    }


def _r8_cut_at_lost(pdir: Path, op_id: str) -> None:
    """Ronda 8: corrida que acaba en la orden op_id entregada y sin resultado (el runner da la parte por terminada en el
    lost). Del bridge queda todo lo anterior a su encolado, su enq, su poll y su deliver, y el evento lost que emite el
    bridge al vencer su plazo (bridge_qa.py:416-428, F0.3-0 §5.4); nada posterior. De scenario.jsonl, solo lo que el
    runner escribio antes de encolarla."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    enq_pos = next(i for i, r in enumerate(brows) if r.get("ev") == "enq" and r.get("op_id") == op_id)
    enq = brows[enq_pos]
    own = [
        r
        for r in brows[enq_pos + 1 :]
        if r.get("ev") in ("poll", "deliver") and (r.get("op_id") == op_id or op_id in (r.get("op_ids") or []))
    ]
    last_t = max([float(enq["t_ms"])] + [float(r["t_ms"]) for r in own])
    lost = {
        "ev": "lost",
        "inst": "srv-1",
        "op_id": op_id,
        "peer": enq.get("peer", "server"),
        "reason": "result_lost",
        "t_ms": last_t + 4500.0,
        "verb": enq.get("verb"),
    }
    _write_jsonl(bpath, brows[: enq_pos + 1] + own + [lost])
    spath = pdir / "samples" / "scenario.jsonl"
    srows = f03_common.read_jsonl(spath)
    _write_jsonl(spath, [r for r in srows if not (isinstance(r.get("h_ms"), (int, float)) and r["h_ms"] > enq["t_ms"])])


def _r8_cut_after(pdir: Path, last_op_id: str | None) -> None:
    """Ronda 8: corrida que se corta (caida del servidor o del runner) justo despues del ultimo evento de last_op_id, sin
    orden entregada pendiente (no hay lost). Con None quedan solo los hello. Se descarta todo lo posterior en los dos
    ficheros: de scenario.jsonl, lo que el runner habria escrito despues de ese instante."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    if last_op_id is None:
        kept = [r for r in brows if r.get("ev") == "hello"]
    else:
        last = max(i for i, r in enumerate(brows) if r.get("op_id") == last_op_id)
        kept = brows[: last + 1]
    _write_jsonl(bpath, kept)
    cut_ms = max(float(r["t_ms"]) for r in kept)
    spath = pdir / "samples" / "scenario.jsonl"
    srows = f03_common.read_jsonl(spath)
    _write_jsonl(spath, [r for r in srows if not (isinstance(r.get("h_ms"), (int, float)) and r["h_ms"] > cut_ms)])


def _r8_rewrite_job_read_responses(pdir: Path, pick, job: str | None, rows_fn=None) -> int:
    """Ronda 8: cambia el read.str.job de las respuestas done de job_read que elige pick(n, state) (n: ordinal entre los
    job_read del bridge, desde 0); job None lo quita. rows_fn(row) cambia ademas sus filas. Devuelve cuantas cambio."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    order = [r["op_id"] for r in brows if r.get("ev") == "enq" and r.get("verb") == "job_read"]
    hits = 0
    for r in brows:
        if r.get("ev") != "result" or r.get("op_id") not in order or r["result"].get("status") != "done":
            continue
        unp = wire.unpack_payload(r["result"]["read"])
        if not pick(order.index(r["op_id"]), str(unp["str"].get("state") or "")):
            continue
        if job is None:
            unp["str"].pop("job", None)
        else:
            unp["str"]["job"] = job
        if rows_fn is not None:
            for row in unp["rows"]:
                rows_fn(row)
        _repack_result(r, unp)
        hits += 1
    _write_jsonl(bpath, brows)
    return hits


def _r8_extra_env_set_in_s2(pdir: Path, ops: dict) -> str:
    """Ronda 8 (ampliacion de Sol 5 en la pasada): un env_set valido de mas encolado durante S2, entre los rechazos 5 y 6,
    con su fila backend_gate aceptada de S2 y coherente con todo lo posterior: post publica su contador y sus marcas y
    cada resultado env_set/env_read posterior sube el contador en 1. La solicitud es el fog que ya hay (preset_a), asi
    que no cambia el clima. Devuelve su op_id."""
    pre = _result_num(pdir, ops["pre_op_id"])
    pre_times = _bridge_times(pdir, ops["pre_op_id"])
    tick = float(pre["tick_ms"]) + 110.0
    frame = float(pre["frame"]) + 5.0
    num = dict(pre)
    num.update(
        {
            "tick_ms": tick,
            "frame": frame,
            "dtsum_ms": 0.0,
            "env_set_count_n": float(pre["env_set_count_n"]) + 1.0,
            "set_tick_ms": tick,
            "conv_b": 1.0,
            "conv_tick_ms": tick,
            "conv_dtsum_ms": 0.0,
            "conv_frame": frame,
        }
    )
    tb = _BridgeTraceBuilder(op_nonce="99aabbccddeeff00")
    tb.seq = 990
    request = {"fog": 0.25}
    oid = tb.add_op(
        verb="env_set",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num=dict(request),
        res_num=num,
        frame_done=int(frame),
        recv_ms=tick,
        done_ms=tick,
        t_ms=float(pre_times["res_t_ms"]) + 108.0,
    )
    _insert_bridge_after(pdir, ops["pre_op_id"], tb.bridge_rows)
    ids = _env_op_ids(pdir)
    upd = {}
    for later in ids[ids.index(oid) + 1 :]:
        n = _result_num(pdir, later)
        upd[later] = {"env_set_count_n": float(n["env_set_count_n"]) + 1.0}
    post = _result_num(pdir, ops["post_op_id"])
    upd[ops["post_op_id"]].update(
        {
            "set_tick_ms": tick,
            "conv_tick_ms": tick,
            "conv_dtsum_ms": 0.0,
            "conv_frame": frame,
            "dtsum_ms": float(post["tick_ms"]) - tick,
        }
    )
    _rewrite_result_nums(pdir, upd)
    spath = pdir / "samples" / "scenario.jsonl"
    srows = f03_common.read_jsonl(spath)
    rejected = [i for i, r in enumerate(srows) if r.get("ev") == "backend_gate" and r.get("decision") == "rejected"]
    enq_ms = float(pre_times["res_t_ms"]) + 108.0
    row = {
        "case_id": "r8_extra_s2",
        "decision": "accepted",
        "ev": "backend_gate",
        "h_ms": enq_ms - 1.0,
        "op_id": oid,
        "reason": "ok",
        "request": dict(request),
        "step": "S2",
    }
    srows.insert(rejected[4] + 1, row)
    _write_jsonl(spath, srows)
    return oid


def _r8_cut_after_gate_row(pdir: Path, case_id: str) -> None:
    """Ronda 8: corrida que acaba entre la fila backend_gate aceptada de case_id y su encolado: submit_env_set registra
    la decision y luego llama a issue_one, que lanza RuntimeError("peer slot busy") si la orden anterior al server
    sigue sin resultado (F0.3-0 §5.3). Queda la fila; del bridge, solo lo anterior a ese encolado."""
    spath = pdir / "samples" / "scenario.jsonl"
    srows = f03_common.read_jsonl(spath)
    gate_pos = next(i for i, r in enumerate(srows) if r.get("ev") == "backend_gate" and r.get("case_id") == case_id)
    gate = srows[gate_pos]
    oid = gate["op_id"]
    _write_jsonl(spath, srows[: gate_pos + 1])
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    enq_pos = next(i for i, r in enumerate(brows) if r.get("ev") == "enq" and r.get("op_id") == oid)
    _write_jsonl(bpath, brows[:enq_pos])


# --- Ayudas de la ronda 9 ---


def _r9_cut_at_deliver(pdir: Path, op_id: str) -> None:
    """Ronda 9: corrida que acaba con la orden op_id entregada y sin resultado ni lost (cae el runner o el bridge
    mientras el peer la tiene): del bridge queda lo anterior a su encolado, su enq, su poll y su deliver; de
    scenario.jsonl, lo que el runner escribio antes de encolarla."""
    _r8_cut_at_lost(pdir, op_id)
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    if brows[-1].get("ev") != "lost" or brows[-1].get("op_id") != op_id:
        raise AssertionError(f"se esperaba el lost de {op_id} al final")
    _write_jsonl(bpath, brows[:-1])


def _r9_cut_before_enqueue(pdir: Path, op_id: str) -> None:
    """Ronda 9: corrida que se corta justo antes de encolar op_id: del bridge, todo lo anterior a su enq; de
    scenario.jsonl, lo que el runner registro antes de ese instante (las filas con h_ms anterior)."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    pos = next(i for i, r in enumerate(brows) if r.get("ev") == "enq" and r.get("op_id") == op_id)
    cut_ms = float(brows[pos]["t_ms"])
    _write_jsonl(bpath, brows[:pos])
    spath = pdir / "samples" / "scenario.jsonl"
    srows = f03_common.read_jsonl(spath)
    _write_jsonl(spath, [r for r in srows if not (isinstance(r.get("h_ms"), (int, float)) and r["h_ms"] >= cut_ms)])


def _r9_set_watch_job(pdir: Path, ops: dict, job: str | None) -> int:
    """Ronda 9 (Sol 2): el resultado de env_watch_start publica otro job (job None: ninguno). Con un job, todas las
    ordenes job_read del trabajo y sus respuestas pasan a ese job, coherentes entre si: lo que haria un runner que
    consulta el trabajo que le dio el arranque. Devuelve cuantas job_read cambio."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    old_job = _r8_watch_job_id(pdir, ops)
    jr_ids = set()
    if job is not None:
        for r in brows:
            if r.get("ev") == "enq" and r.get("verb") == "job_read":
                k = r["args"]["sk"].index("job")
                if r["args"]["sv"][k] == old_job:
                    r["args"]["sv"][k] = job
                    jr_ids.add(r["op_id"])
    for r in brows:
        if r.get("ev") != "result" or (r.get("op_id") != ops["watch_op_id"] and r.get("op_id") not in jr_ids):
            continue
        unp = wire.unpack_payload(r["result"]["read"])
        if job is None:
            unp["str"].pop("job", None)
        else:
            unp["str"]["job"] = job
        _repack_result(r, unp)
    _write_jsonl(bpath, brows)
    return len(jr_ids)


def _r9_late_watch_start(pdir: Path, ops: dict, *, res_h_ms: float, done_ms: float, frame_done: int) -> None:
    """Ronda 9 (Sol 4): el peer recoge env_watch_start tarde (poll y deliver 100 ms antes de procesarla), la procesa en
    frame_done con su sobre en done_ms y el resultado llega al bridge en res_h_ms. El encolado sigue junto a
    preset_a_set: es el arranque inmediato del brief (§4 S1, :110) con un transporte lento."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    watch = ops["watch_op_id"]
    for r in brows:
        if r.get("op_id") != watch and watch not in (r.get("op_ids") or []):
            continue
        if r["ev"] in ("poll", "deliver"):
            r["t_ms"] = done_ms - 100.0
        elif r["ev"] == "result":
            r["t_ms"] = res_h_ms
            res_obj = dict(r["result"])
            res_obj.update({"done_ms": done_ms, "recv_ms": done_ms - 100.0})
            res_obj.update({"frame_done": int(frame_done), "frame_recv": int(frame_done) - 1})
            r["result"] = res_obj
            r["body_len"] = len(json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
    _write_jsonl(bpath, brows)


def _r9_running_read_page(pdir: Path, n: int, *, request: bool, response: bool) -> str:
    """Ronda 9 (Sol 3): la consulta en running n (desde 0, en orden del bridge) pide la pagina 1 (request) y/o su
    respuesta publica la pagina 1 con las filas 4 a 7 que ya existian (response): una consulta del trabajo, en running y
    coherente, que no es un sondeo de la pagina 0. Devuelve su op_id."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    term = set(_terminal_job_read_ids(brows))
    running = [r for r in brows if r.get("ev") == "enq" and r.get("verb") == "job_read" and r["op_id"] not in term]
    enq = running[n]
    oid = enq["op_id"]
    if request:
        enq["args"]["nv"][enq["args"]["nk"].index("page_n")] = 1.0
    if response:
        rows = _watch_rows(pdir)
        for r in brows:
            if r.get("ev") == "result" and r.get("op_id") == oid:
                unp = wire.unpack_payload(r["result"]["read"])
                seen = int(unp["num"]["rows_total_n"])
                if seen <= 4:
                    raise AssertionError("la consulta no ve la pagina 1")
                unp["num"]["page_n"] = 1.0
                unp["rows"] = [dict(x) for x in rows[4 : min(8, seen)]]
                _repack_result(r, unp)
    _write_jsonl(bpath, brows)
    return oid


def _r9_env_set_in_s2_at(pdir: Path, ops: dict, after_pre_result_ms: float) -> str:
    """Ronda 9 (MEN 5 de Sol): un env_set valido (el fog que ya hay) encolado after_pre_result_ms despues del resultado de
    pre, con su fila backend_gate aceptada un ms antes y su resultado coherente (contador + 1, sus marcas y su
    convergencia en su frame). Se escribe donde cae por tiempo, entre los rechazos de S2 o despues. Devuelve su op_id."""
    pre = _result_num(pdir, ops["pre_op_id"])
    pre_res = _bridge_times(pdir, ops["pre_op_id"])["res_t_ms"]
    enq_ms = float(pre_res) + float(after_pre_result_ms)
    tick = float(pre["tick_ms"]) + float(after_pre_result_ms)
    frame = float(pre["frame"]) + 1.0
    num = dict(pre)
    num.update(
        {
            "tick_ms": tick,
            "frame": frame,
            "dtsum_ms": 0.0,
            "env_set_count_n": float(pre["env_set_count_n"]) + 1.0,
            "set_tick_ms": tick,
            "conv_b": 1.0,
            "conv_tick_ms": tick,
            "conv_dtsum_ms": 0.0,
            "conv_frame": frame,
        }
    )
    tb = _BridgeTraceBuilder(op_nonce="77aa77aa77aa77aa")
    tb.seq = 990
    request = {"fog": 0.25}
    oid = tb.add_op(
        verb="env_set",
        enq_str={"qa_fault": wire.QA_FAULT_NONE},
        enq_num=dict(request),
        res_num=num,
        frame_done=int(frame),
        recv_ms=tick,
        done_ms=tick,
        t_ms=enq_ms,
    )
    _insert_bridge_after(pdir, ops["pre_op_id"], tb.bridge_rows)
    spath = pdir / "samples" / "scenario.jsonl"
    srows = f03_common.read_jsonl(spath)
    row = {"case_id": "r9_env_set_in_s2", "decision": "accepted", "ev": "backend_gate", "h_ms": enq_ms - 1.0,
           "op_id": oid, "reason": "ok", "request": dict(request), "step": "S2"}
    at = next((i for i, r in enumerate(srows) if isinstance(r.get("h_ms"), (int, float)) and r["h_ms"] > enq_ms - 1.0),
              len(srows))
    srows.insert(at, row)
    _write_jsonl(spath, srows)
    return oid


def _r9_partial_set_early(pdir: Path, ops: dict, after_b_set_ms: float) -> None:
    """Ronda 9 (fuera del delta, atk33): el runner no espera y envia partial_set after_b_set_ms despues de b_set (su
    resultado con esa marca, sus sellos y la fecha 14:30); partial_read se queda donde estaba (unos 125 s despues de
    b_set), con la marca y los sellos de partial_set y el origen de fecha de b_set. Desaparece la lectura del avance."""
    ids = _env_op_ids(pdir)
    between = ids[ids.index(ops["b_read_op_id"]) + 1 : ids.index(ops["partial_set_op_id"])]
    _drop_ops(pdir, between)
    bs = _result_num(pdir, ops["b_set_op_id"])
    pr = _result_num(pdir, ops["partial_read_op_id"])
    tick = float(bs["tick_ms"]) + float(after_b_set_ms)
    frame = float(bs["frame"]) + max(1.0, round(float(after_b_set_ms) / 100.0))
    stamps = {"set_tick_ms": tick, "conv_tick_ms": tick, "conv_dtsum_ms": 0.0, "conv_frame": frame}
    _rewrite_result_nums(
        pdir,
        {
            ops["partial_set_op_id"]: dict(stamps, tick_ms=tick, frame=frame, dtsum_ms=0.0, minute_n=30.0),
            ops["partial_read_op_id"]: dict(stamps, dtsum_ms=float(pr["tick_ms"]) - tick),
        },
    )


def _r9_order_in_s2(pdir: Path, ops: dict, verb: str, num: dict, after_pre_result_ms: float) -> str:
    """Ronda 9 (fuera del delta, menores3/m4): una orden de otro verbo encolada al server after_pre_result_ms despues del
    resultado de pre (ambient_set con fog = 1.05, que el nucleo rechaza con bad_args). Devuelve su op_id."""
    pre = _result_num(pdir, ops["pre_op_id"])
    t = float(_bridge_times(pdir, ops["pre_op_id"])["res_t_ms"]) + float(after_pre_result_ms)
    tb = _BridgeTraceBuilder(op_nonce="66bb66bb66bb66bb")
    tb.seq = 990
    oid = tb.add_op(verb=verb, enq_str={}, enq_num=dict(num), status="rejected", reason="bad_args",
                    frame_done=int(float(pre["frame"])) + 1, recv_ms=t, done_ms=t, t_ms=t)
    _insert_bridge_after(pdir, ops["pre_op_id"], tb.bridge_rows)
    return oid


def _r9_set_terminal_pages(pdir: Path, end_tick_delta, envelope: dict | None = None) -> int:
    """Ronda 9 (MEN 6 de Sol): cada pagina terminal publica end_tick_ms = tick de FINAL + end_tick_delta(pagina) (None:
    no lo publica); envelope {pagina: (frames, ms)} mueve el sobre de esa pagina respecto de FINAL. Devuelve cuantas
    paginas toco."""
    bpath = pdir / "samples" / "bridge.jsonl"
    brows = f03_common.read_jsonl(bpath)
    final = _watch_rows(pdir)[-1]
    ids = _terminal_job_read_ids(brows)
    hits = 0
    for page, oid in enumerate(ids):
        for r in brows:
            if r.get("ev") != "result" or r.get("op_id") != oid:
                continue
            res_obj = dict(r["result"])
            if envelope and page in envelope:
                d_frames, d_ms = envelope[page]
                frame = int(float(final["frame"]) + d_frames)
                tick = float(final["tick_ms"]) + d_ms
                res_obj.update({"frame_done": frame, "frame_recv": frame, "done_ms": tick, "recv_ms": tick})
            r["result"] = res_obj
            unp = wire.unpack_payload(res_obj["read"])
            delta = end_tick_delta(page)
            if delta is not None:
                unp["num"]["end_tick_ms"] = float(final["tick_ms"]) + float(delta)
            _repack_result(r, unp)
            hits += 1
    _write_jsonl(bpath, brows)
    return hits


# --- Ayudas de la ronda 10 ---


def _r10_runner_reads(
    pdir: Path, ops: dict, s1: dict, *, first_deadline_ms: float, jitter_ms=None, period_ms: float = 5000.0
) -> dict:
    """Ronda 10 (hallazgo 1 de Sol sobre 7573d0d): el runner de plazo fijo de la r8 (_r8_runner_reads) con el encolado
    de la consulta j desplazado jitter_ms(j) ms de su plazo d_j = first_deadline_ms + period_ms * j: despierta antes o
    despues (Sol: +900 ms la primera y -500 ms la tercera), o cambia de fase. La traza se construye ya desplazada, asi
    que es causal: la orden llega al nucleo en su encolado (el constructor pone el reloj del bridge igual al tick) y se
    procesa en el primer frame de S1 con tick >= su llegada; su poll y su deliver van 1 ms despues del encolado, y su
    resultado, 2 ms despues del frame que la procesa. Una sola orden en vuelo, como el runner (F0.3-0, issue_one): cada
    consulta se encola despues del resultado de la anterior, y la primera, despues del de env_watch_start; si no,
    AssertionError. La primera que cae en el frame de FINAL o despues ve el trabajo terminado: es la terminal,
    encolada en su plazo desplazado, y _r8_place_terminal_pages la pone en las paginas terminales. Devuelve los
    encolados de las consultas en running y el de la terminal, relativos al resultado de env_watch_start (S), y la
    terminal."""
    rows = s1["rows"]
    frames = s1["frames"]
    final_k = s1["cuts"][-1]
    job_id = _r8_watch_job_id(pdir, ops)
    pa_tick = float(_result_num(pdir, ops["preset_a_set_op_id"])["tick_ms"])
    pa_h = float(_bridge_times(pdir, ops["preset_a_set_op_id"])["enq_t_ms"])
    start = float(_bridge_times(pdir, ops["watch_op_id"])["res_t_ms"])
    tb = _BridgeTraceBuilder(op_nonce="a10a10a10a10a10a")
    tb.seq = 940
    running_rel: list[float] = []
    in_flight_until = start
    j = 0
    while True:
        enq = first_deadline_ms + period_ms * j + (float(jitter_ms(j)) if jitter_ms is not None else 0.0)
        if enq <= in_flight_until:
            raise AssertionError(f"consulta {j} encolada en {enq} con otra orden en vuelo hasta {in_flight_until}")
        arrival = pa_tick + (enq - pa_h)
        k = next((i for i, (_f, t) in enumerate(frames) if t >= arrival), len(frames))
        if k >= final_k:
            terminal = {"deadline_ms": enq, "frame": float(frames[final_k][0]), "tick": float(frames[final_k][1])}
            break
        frame, done = frames[k]
        seen = sum(1 for r in rows if float(r["frame"]) <= frame)
        oid = tb.add_op(
            verb="job_read",
            enq_str={"job": job_id},
            enq_num={"page_n": 0.0},
            res_str={"job": job_id, "reason": "", "state": "running"},
            res_num={
                "page_n": 0.0,
                "page_size_n": 4.0,
                "pages_n": float(math.ceil(seen / 4)),
                "rows_total_n": float(seen),
                "truncated_b": 0.0,
            },
            res_rows=[dict(r) for r in rows[0 : min(4, seen)]],
            ncol=s_tiempo_eval.ENV_WATCH_COLS,
            frame_done=int(frame),
            recv_ms=done,
            done_ms=done,
            t_ms=enq,
        )
        in_flight_until = enq + (done - arrival) + 2.0
        for ev in tb.bridge_rows:
            if ev.get("op_id") == oid and ev["ev"] == "result":
                ev["t_ms"] = in_flight_until
        running_rel.append(enq - start)
        j += 1
    _insert_bridge_after(pdir, ops["watch_op_id"], tb.bridge_rows)
    return {"running": running_rel, "terminal_rel": terminal["deadline_ms"] - start, "terminal": terminal}


def _r10_partida(
    pdir: Path, build: str, *, first_after_ms: float, jitter_ms=None, period_ms: float = 5000.0
) -> tuple[dict, dict]:
    """Ronda 10: parte con S1 a 10 fps (_r8_partida_s1), las consultas de _r10_runner_reads desde el primer plazo S +
    first_after_ms y las paginas terminales con el end_tick_ms de FINAL, como lo publica la sonda (MEN 6 de la r9). En
    offline la parte conserva los sim_*, y ENV-02 no juzga la cadencia, que solo se mira en partida."""
    ops, s1 = _r8_partida_s1(pdir, build, [100.0] * 3000)
    start = _bridge_times(pdir, ops["watch_op_id"])["res_t_ms"]
    reads = _r10_runner_reads(
        pdir, ops, s1, first_deadline_ms=start + first_after_ms, jitter_ms=jitter_ms, period_ms=period_ms
    )
    _r8_place_terminal_pages(pdir, reads["terminal"])
    _r9_set_terminal_pages(pdir, lambda _page: 0.0)
    return ops, reads


def _r10_cadence(pdir: Path, ops: dict) -> dict:
    """Ronda 10: la cadencia que mide el evaluador (_watch_job_read_cadence) sobre el bridge de la parte."""
    rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
    return s_tiempo_eval._watch_job_read_cadence(s_tiempo_eval._index_bridge(rows), ops["watch_op_id"])


def _r10_sway_950(at: int | None = None, value: float = 0.0):
    """Ronda 10: desplazamientos de un vaiven de +-950 ms alrededor de cada plazo: +950, 0, -950, 0... (huecos de 4050 y
    5950 ms). Con at, la consulta at (desde 0; una de las que tocan 0) va desplazada value ms."""
    return lambda j: value if j == at else (950.0, 0.0, -950.0, 0.0)[j % 4]


def _r10_phase_change(at: int, size: float, steps: int = 1):
    """Ronda 10: desplazamientos de un cambio de fase de size ms desde la consulta at (desde 0), repartido en steps
    consultas iguales."""
    return lambda j: 0.0 if j < at else size * min(steps, j - at + 1) / steps


# --- Ayudas de la ronda 11 ---


def _r11_shift_bridge_clock(pdir: Path, shift_ms: float) -> None:
    """Ronda 11 (hallazgo 1 de Sol sobre 1b3c34c): corre shift_ms el reloj del bridge, con el redondeo al us con que
    sella el puente (round(..., 3), bridge_qa.py:329): los t_ms de bridge.jsonl y los h_ms de scenario.jsonl, que son el
    mismo reloj (PartContext.now_h_ms() es bridge.now_ms()). Su origen es libre. Con una fraccion de ms que no se
    representa en binario (0,002 ms), los sellos dejan de ser enteros, y dos limites que coinciden en us pueden no
    coincidir en float."""
    for name, key in (("bridge.jsonl", "t_ms"), ("scenario.jsonl", "h_ms")):
        path = pdir / "samples" / name
        rows = f03_common.read_jsonl(path)
        for r in rows:
            if isinstance(r.get(key), (int, float)) and not isinstance(r.get(key), bool):
                r[key] = round(float(r[key]) + shift_ms, 3)
        _write_jsonl(path, rows)


def _r11_partida(pdir: Path, build: str, offsets, shift_ms: float) -> tuple[dict, dict]:
    """Ronda 11: parte de _r10_partida (S1 a 10 fps, el runner de plazo fijo con una sola orden en vuelo y las paginas
    terminales con el end_tick_ms de FINAL) con la consulta j encolada en S + offsets(j) ms, S el resultado de
    env_watch_start, y despues el reloj corrido shift_ms (_r11_shift_bridge_clock). La primera consulta que cae en el
    frame de FINAL o despues es la terminal: en estas partes, la primera encolada despues de S + 299893 ms (S en 2007 y
    FINAL en el tick 302000, antes de correr el reloj)."""
    ops, reads = _r10_partida(pdir, build, first_after_ms=0.0, jitter_ms=lambda j: offsets(j) - 5000.0 * j)
    _r11_shift_bridge_clock(pdir, shift_ms)
    return ops, reads


def _r11_exact(t_ms: float, binary: bool = False):
    """Ronda 11: un sello como Fraction exacta: su valor decimal de tres cifras, el que sella el puente, o, con binary,
    el valor binario del float, el que comparaba 1b3c34c (Fraction(float))."""
    from fractions import Fraction

    return Fraction(float(t_ms)) if binary else Fraction(repr(float(t_ms)))


def _r11_sol_offsets(edge_us: int = 0):
    """Ronda 11: el caso de Sol (LAST_sol_s_tiempo_conf9.md, hallazgo 1): primer plazo en S + 4900, el vaiven de +-950
    ms de la r10 (_r10_sway_950) y la consulta 30 a +1050 ms, mas edge_us us. La 3 va en S + 13950 y la 30 en S +
    150950: phi <= S + 4950 por la 3 (borde inferior de su ventana) y phi >= S + 4950 por la 30 (borde superior)."""
    sway = _r10_sway_950()
    return lambda j: 4900.0 + 5000.0 * j + (1050.0 + edge_us / 1000.0 if j == 29 else sway(j))


def _r11_upper_edge_offsets(edge_us: int = 0):
    """Ronda 11: fase S + 6000 + 5000 k, la cota de phi (S + 5000 + tol). La primera consulta en S + 5500; la 30 en el
    borde superior de su ventana, S + 152000 (S + 6000 + 29 x 5000 + 1000), mas edge_us us: exige phi >= S + 6000, y
    solo vale phi = S + 6000 (con phi - 5000, el primer vencimiento no tendria consulta). La 29 y la 31 van a +500 ms,
    para que ningun hueco sea de 6000 ms justos."""
    extra = {0: -500.0, 28: 500.0, 29: 1000.0 + edge_us / 1000.0, 30: 500.0}
    return lambda j: 6000.0 + 5000.0 * j + extra.get(j, 0.0)


def _r11_lower_edge_offsets(first_ms: float, edge_k_us: int = 0, edge_end_us: int = 0):
    """Ronda 11: fase S + 5000 + 5000 k. La consulta 30 en el borde inferior de su ventana, S + 149000 (S + 5000 + 29 x
    5000 - 1000), mas edge_k_us us: exige phi <= S + 5000. La terminal en S + 301000 mas edge_end_us us, justo donde se
    cierra la ventana del vencimiento 59 (S + 300000 + tol): con phi < S + 5000 ese vencimiento se exigiria y no tiene
    consulta (la 59 va en S + 295500 y la terminal no cuenta). Solo vale phi = S + 5000. La primera consulta va en S +
    first_ms: con 5000 (phi = e_1) lo decide la serie de la r9 y con 5300, la busqueda de phi. La 31 va a -500 ms y la
    59 a +500 ms, para que ningun hueco sea de 6000 ms justos."""
    extra = {0: first_ms - 5000.0, 29: -1000.0 + edge_k_us / 1000.0, 30: -500.0, 58: 500.0,
             59: 1000.0 + edge_end_us / 1000.0}
    return lambda j: 5000.0 + 5000.0 * j + extra.get(j, 0.0)


def _r11_first_bound_offsets(edge_us: int = 0):
    """Ronda 11: la primera consulta en S + 6000 ms justos, mas edge_us us (la cota de la primera consulta, 5000 ms y la
    tolerancia, y el limite del hueco de la r8 desde S); despues, cada 5000 ms."""
    return lambda j: 6000.0 + 5000.0 * j + (edge_us / 1000.0 if j == 0 else 0.0)


def _r11_r8_gap_offsets(edge_us: int = 0):
    """Ronda 11: fase S + 5000 + 5000 k; la consulta 25 a -500 ms y la 26 a +500 ms, mas edge_us us: un hueco de 6000 ms
    justos entre dos consultas en running, el limite de la r8 (5000 ms y la tolerancia), con holgura para phi (S + 4500
    a S + 5500)."""
    extra = {24: -500.0, 25: 500.0 + edge_us / 1000.0}
    return lambda j: 5000.0 + 5000.0 * j + extra.get(j, 0.0)


# --- Ayudas de la ronda 12 ---


def _r12_slice_partida(pdir: Path, build: str, dts: list[float], terminal_edge_us: int) -> dict:
    """Ronda 12 (Sol, LAST_sol_s_tiempo_conf10.md, el BLOQ de fuera del delta; la traza de _encargo/r11/
    residuo_rodaja.py): una rodaja sin consulta en running dentro, con una consulta antes. S1 rehecho con los frames dts
    (_r8_partida_s1); el runner de plazo fijo de la r10 con la consulta j encolada en S + 3993 + 5000 j, S el resultado
    de env_watch_start, salvo la 60, la terminal, 1000 ms tarde (dentro de su tolerancia) mas terminal_edge_us us; las
    paginas terminales con el end_tick_ms de FINAL. Despues, el reloj del bridge corrido +226000,001 ms
    (_r11_shift_bridge_clock): un puente con unos nueve minutos de vida, que arranca antes de esperar a los peers (el
    brief corre con --peer-timeout 900). Con los frames de Sol de la r7, la ultima rodaja dura 1700 ms y no tiene
    consulta dentro; la ultima consulta en running queda en 522000,001 y la terminal en 528000,001 mas terminal_edge_us
    us, a los dos lados de 2^19 ms. Devuelve las ordenes de la parte."""
    ops, s1 = _r8_partida_s1(pdir, build, dts)
    start = _bridge_times(pdir, ops["watch_op_id"])["res_t_ms"]
    late = 1000.0 + terminal_edge_us / 1000.0
    reads = _r10_runner_reads(
        pdir, ops, s1, first_deadline_ms=start + 3993.0, jitter_ms=lambda j: late if j == 59 else 0.0
    )
    _r8_place_terminal_pages(pdir, reads["terminal"])
    _r9_set_terminal_pages(pdir, lambda _page: 0.0)
    _r11_shift_bridge_clock(pdir, 226000.001)
    return ops


def _r12_start_partida(pdir: Path, build: str, first_edge_us: int) -> dict:
    """Ronda 12 (Sol, LAST_sol_s_tiempo_conf10.md, la rama desde el arranque): la primera rodaja, sin consulta dentro ni
    antes. S1 a 10 fps (_r8_partida_s1) y el arranque lento de la r9 (_r9_late_watch_start: S, el resultado de
    env_watch_start, en h = 9600); el runner de plazo fijo de la r8 con la primera consulta en S + 6000 ms, el primer
    vencimiento y la tolerancia, mas first_edge_us us, y las demas cada 5000 ms. El nucleo procesa la primera 17 frames
    despues de su llegada, tras el primer corte (17000), y las demas 2 frames despues; las paginas terminales llevan el
    end_tick_ms de FINAL. Despues, el reloj del bridge corrido +900,005 ms: S queda en 10500,005 y la primera consulta
    en 16500,005 mas first_edge_us us, a los dos lados de 2^14 ms (los sellos de Sol). Devuelve las ordenes de la
    parte."""
    ops, s1 = _r8_partida_s1(pdir, build, [100.0] * 3000)
    _r9_late_watch_start(pdir, ops, res_h_ms=9600.0, done_ms=8200.0, frame_done=82)
    start = _bridge_times(pdir, ops["watch_op_id"])["res_t_ms"]
    reads = _r8_runner_reads(
        pdir,
        ops,
        s1,
        first_deadline_ms=start + 6000.0 + first_edge_us / 1000.0,
        delay_frames=lambda j: 17 if j == 0 else 2,
    )
    _r8_place_terminal_pages(pdir, reads["terminal"])
    _r9_set_terminal_pages(pdir, lambda _page: 0.0)
    _r11_shift_bridge_clock(pdir, 900.005)
    return ops


def _r12_harness_partida(pdir: Path, build: str, delta_h_edge_us: int) -> dict:
    """Ronda 12 (Sol, LAST_sol_s_tiempo_conf10b.md, «Otras comparaciones»): el 5 % de ENV-01 entre Delta h, del encolado
    de preset_a_set al resultado de s1_end_read (dos sellos del puente), y Delta tick, de CONV a FINAL. S1 a 10 fps
    (_r8_partida_s1, Delta tick = 300000 ms) y el runner de plazo fijo de la r10 con los sondeos en S + 5000 k, sin
    ningun empate en la cadencia. El drenaje terminal, mas largo: lo que va detras de las paginas terminales
    (s1_end_read y el resto de la parte) se corre en el reloj del bridge lo justo para que Delta h sea 315000 ms, el 5 %
    justo, mas delta_h_edge_us us (_r8_place_terminal_pages con h_shift); las paginas terminales llevan el end_tick_ms
    de FINAL. Despues, el reloj del bridge corrido +226000,001 ms: preset_a_set queda encolado en 228000,001 y
    s1_end_read resuelto en 543000,001 mas delta_h_edge_us us, a los dos lados de 2^18 y 2^19 ms (los sellos de Sol).
    Devuelve las ordenes de la parte."""
    ops, s1 = _r8_partida_s1(pdir, build, [100.0] * 3000)
    start = _bridge_times(pdir, ops["watch_op_id"])["res_t_ms"]
    reads = _r10_runner_reads(pdir, ops, s1, first_deadline_ms=start + 5000.0)
    delta_h = (
        _bridge_times(pdir, ops["s1_end_read_op_id"])["res_t_ms"]
        - _bridge_times(pdir, ops["preset_a_set_op_id"])["enq_t_ms"]
    )
    _r8_place_terminal_pages(pdir, reads["terminal"], h_shift=315000.0 + delta_h_edge_us / 1000.0 - delta_h)
    _r9_set_terminal_pages(pdir, lambda _page: 0.0)
    _r11_shift_bridge_clock(pdir, 226000.001)
    return ops


# --- Ayudas de la ronda 13 ---

# El retraso maximo que midio la sonda de motor run_20261123T220611Z entre el multiplo de 60000 ms de tick y el cambio
# de minuto de GetDate (enmienda del orquestador del 2026-11-24 en el brief).
_R13_LAG_MS = 2.008


def _r13_part(**kw) -> dict:
    """Ronda 13: la parte sana de _build_synthetic_part (offline) en memoria. Sus escrituras a disco (mkdir, write_text
    y gate_core.write_json) se anulan: la parte no pasa por disco y no deja nada que borrar. Devuelve lo mismo que
    _build_synthetic_part (bridge_rows, scenario_rows, ops y manifest)."""
    with (
        mock.patch.object(gate_core, "write_json"),
        mock.patch.object(Path, "mkdir"),
        mock.patch.object(Path, "write_text"),
    ):
        return _build_synthetic_part(Path("r13-en-memoria"), **kw)


def _r13_result_ev(info: dict, op_id: str) -> dict:
    """Ronda 13: el evento result de esa orden en las filas en memoria."""
    (ev,) = [r for r in info["bridge_rows"] if r.get("ev") == "result" and r.get("op_id") == op_id]
    return ev


def _r13_num(info: dict, op_id: str) -> dict:
    """Ronda 13: los escalares del resultado de esa orden."""
    return dict(wire.unpack_payload(_r13_result_ev(info, op_id)["result"]["read"])["num"])


def _r13_set_num(info: dict, op_id: str, updates: dict) -> None:
    """Ronda 13: _rewrite_result_nums en memoria, para una orden."""
    ev = _r13_result_ev(info, op_id)
    unp = wire.unpack_payload(ev["result"]["read"])
    unp["num"].update(updates)
    _repack_result(ev, unp)


def _r13_set_envelope(info: dict, op_id: str, tick_ms: float, frame: float) -> None:
    """Ronda 13: _set_result_envelope en memoria: el sobre del nucleo de esa orden en ese tick y ese frame."""
    ev = _r13_result_ev(info, op_id)
    res = dict(ev["result"])
    res.update({"done_ms": float(tick_ms), "recv_ms": float(tick_ms)})
    res.update({"frame_done": int(frame), "frame_recv": int(frame)})
    ev["result"] = res
    ev["body_len"] = len(json.dumps(res, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))


def _r13_set_row(info: dict, seq: int, updates) -> None:
    """Ronda 13: _rewrite_watch_rows en memoria, para la fila seq_n == seq: le aplica updates (un dict, o una funcion de
    la fila sin tocar que lo devuelve) y reempaqueta su pagina. La fila tiene que salir una vez (offline no hay job_read
    en running)."""
    jr_ids = {r["op_id"] for r in info["bridge_rows"] if r.get("ev") == "enq" and r.get("verb") == "job_read"}
    hits = 0
    for ev in info["bridge_rows"]:
        if ev.get("ev") == "result" and ev.get("op_id") in jr_ids:
            unp = wire.unpack_payload(ev["result"]["read"])
            rows = [row for row in unp["rows"] if int(float(row["seq_n"])) == seq]
            for row in rows:
                row.update(updates(dict(row)) if callable(updates) else updates)
            if rows:
                hits += len(rows)
                _repack_result(ev, unp)
    if hits != 1:
        raise AssertionError(f"la fila seq {seq} sale {hits} veces")


def _r13_row(info: dict, seq: int) -> dict:
    """Ronda 13: la fila seq_n == seq de las paginas job_read."""
    jr_ids = {r["op_id"] for r in info["bridge_rows"] if r.get("ev") == "enq" and r.get("verb") == "job_read"}
    (row,) = [
        row
        for ev in info["bridge_rows"]
        if ev.get("ev") == "result" and ev.get("op_id") in jr_ids
        for row in wire.unpack_payload(ev["result"]["read"])["rows"]
        if int(float(row["seq_n"])) == seq
    ]
    return row


def _r13_not_pass(info: dict, build: str = "offline") -> dict[str, tuple[str, str]]:
    """Ronda 13: los checks que no pasan, por id, (estado, detalle), de los seis de evaluate (c00 a c05) sobre las filas
    en memoria. Las filas pasan antes por JSON, como si se leyeran de disco; las puertas del principio de evaluate
    (identidad, build, sello) no se miran: la parte es la sana de offline y la r13 no las toca."""
    rows = [json.loads(json.dumps(r, sort_keys=True)) for r in info["bridge_rows"]]
    scen = [json.loads(json.dumps(r, sort_keys=True)) for r in info["scenario_rows"]]
    cases = s_tiempo_eval.load_cases()
    idx = s_tiempo_eval._index_bridge(rows)
    ops = s_tiempo_eval._locate_scenario_ops(idx, scen, cases)
    wire_cap = int(info["manifest"]["identity"]["params"]["wire_cap"])
    checks = [
        s_tiempo_eval._eval_env_00(idx, ops, cases),
        s_tiempo_eval._eval_env_01(idx, ops, cases, build),
        s_tiempo_eval._eval_env_02(idx, ops, cases, build)[0],
        s_tiempo_eval._eval_env_03(idx, ops, cases),
        s_tiempo_eval._eval_env_04(idx, ops, scen, cases, wire_cap, build),
        s_tiempo_eval._eval_env_05(idx, ops, cases),
    ]
    return {c["id"]: (c["status"], c["detail"]) for c in checks if c["status"] != "pass"}


def _r13_worst_date(date: dict) -> dict:
    """Ronda 13: una fecha como columnas worst_* del testigo."""
    return {f"worst_{k}": v for k, v in date.items()}


def _r13_s0_read_part(minute_off: float) -> dict:
    """Ronda 13, ENV-00: la parte sana con s0_read 60000 ms y 2,008 ms despues de s0_set (s0_read_elapsed_ms: lo que va
    detras se corre con ella), cuando el esperado acaba de pasar a 08:01, y su fecha en baseline_init + minute_off."""
    info = _r13_part(s0_read_elapsed_ms=60000.0 + _R13_LAG_MS)
    base = s_tiempo_eval.load_cases()["baseline_init"]
    _r13_set_num(info, info["ops"]["s0_read_op_id"], _add_minutes_to_date(base, minute_off))
    return info


def _r13_row_part(minute_off: float) -> dict:
    """Ronda 13, ENV-01, la fila: la parte sana con la fila seq 4 (PERIODIC en 62000, justo donde el esperado pasa a
    12:01) 2,008 ms mas tarde: tick_ms y dtsum_ms, su rodaja 2,008 ms mas larga, con un frame de 102,008 ms
    (slice_max_dt_ms), y la siguiente, 2,008 ms mas corta. Su fecha, preset_a + minute_off. Su testigo, el ultimo frame
    antes del minuto (61984, 12:00, a 0,99973 min del esperado): en regla con las dos cotas, para que solo la fila vea
    el retraso."""
    info = _r13_part()
    preset_a = s_tiempo_eval.load_cases()["preset_a"]

    def late(row):
        return {
            "tick_ms": row["tick_ms"] + _R13_LAG_MS,
            "dtsum_ms": row["dtsum_ms"] + _R13_LAG_MS,
            "slice_dur_dtsum_ms": row["slice_dur_dtsum_ms"] + _R13_LAG_MS,
            "slice_max_dt_ms": 100.0 + _R13_LAG_MS,
            **_add_minutes_to_date(preset_a, minute_off),
            "worst_date_tick_ms": row["tick_ms"] - 16.0,
            **_r13_worst_date(_add_minutes_to_date(preset_a, 0.0)),
        }

    _r13_set_row(info, 4, late)
    _r13_set_row(info, 5, lambda row: {"slice_dur_dtsum_ms": row["slice_dur_dtsum_ms"] - _R13_LAG_MS})
    return info


def _r13_witness_part(minute_off: float) -> dict:
    """Ronda 13, ENV-01, el testigo: la parte sana con el testigo de la fila seq 5 (la rodaja de 62000 a 77000) en
    62002,008, 2,008 ms despues de que el esperado pase a 12:01, y su fecha en preset_a + minute_off. La fila sigue en
    su tick (77000) y su fecha (12:01)."""
    info = _r13_part()
    preset_a = s_tiempo_eval.load_cases()["preset_a"]
    mark = _r13_num(info, info["ops"]["preset_a_set_op_id"])["set_tick_ms"]
    witness = {"worst_date_tick_ms": mark + 60000.0 + _R13_LAG_MS}
    _r13_set_row(info, 5, {**witness, **_r13_worst_date(_add_minutes_to_date(preset_a, minute_off))})
    return info


def _r13_end_read_part(minute_off: float) -> dict:
    """Ronda 13, ENV-01, s1_end_read: la parte sana con s1_end_read en el frame siguiente a FINAL (302000, justo donde
    el esperado pasa a 12:05), 2,008 ms despues (tick_ms, dtsum_ms, frame y su sobre), y su fecha en preset_a +
    minute_off. FINAL y su testigo, en 12:04: el mundo aun no ha cambiado de minuto justo en el multiplo (a 1,0 min
    justos del esperado, en regla con las dos cotas)."""
    info = _r13_part()
    ops = info["ops"]
    preset_a = s_tiempo_eval.load_cases()["preset_a"]
    previous = _add_minutes_to_date(preset_a, 4.0)
    _r13_set_row(info, 20, {**previous, **_r13_worst_date(previous)})
    end = _r13_num(info, ops["s1_end_read_op_id"])
    tick, frame = end["tick_ms"] + _R13_LAG_MS, end["frame"] + 1.0
    upd = {"tick_ms": tick, "dtsum_ms": end["dtsum_ms"] + _R13_LAG_MS, "frame": frame}
    _r13_set_num(info, ops["s1_end_read_op_id"], {**upd, **_add_minutes_to_date(preset_a, minute_off)})
    _r13_set_envelope(info, ops["s1_end_read_op_id"], tick, frame)
    return info


def _r13_b_read_part(minute_off: float) -> dict:
    """Ronda 13, ENV-03: la parte sana con b_read 60000 ms y 2,008 ms despues de b_set (b_read_http_delay_ms: lo que va
    detras se corre con ella), cuando el esperado acaba de pasar a 14:31, y su fecha en preset_b + minute_off."""
    info = _r13_part(b_read_http_delay_ms=60000.0 + _R13_LAG_MS)
    preset_b = s_tiempo_eval.load_cases()["preset_b"]
    _r13_set_num(info, info["ops"]["b_read_op_id"], _add_minutes_to_date(preset_b, minute_off))
    return info


def _r13_env_ready_outcomes(read_off_ms: float, minute_off: float) -> tuple[dict, dict]:
    """Ronda 13, check_env_ready: un env_set de preset_a con su marca, su fecha y su convergencia en 2000 ms (frame 20),
    y una env_read independiente read_off_ms despues, con los fenomenos en el objetivo, la misma marca y su fecha en
    preset_a + minute_off. Devuelve (env_set, env_read) como resultados sinteticos de _extract_outcome_parts."""
    preset_a = s_tiempo_eval.load_cases()["preset_a"]
    mark, frame = 2000.0, 20.0
    common = {"overcast_actual": 0.85, "fog_actual": 0.25, "rain_actual": 0.60, "env_set_count_n": 2.0}
    common.update({"set_tick_ms": mark, "date_set_tick_ms": mark, "conv_b": 1.0, "conv_tick_ms": mark})
    common.update({"conv_dtsum_ms": 0.0, "conv_frame": frame})
    set_num = _make_24_scalars(date_dict=preset_a, tick_ms=mark, dtsum_ms=0.0, frame=frame, **common)
    tick, r_frame = mark + read_off_ms, frame + 600.0
    read_date = _add_minutes_to_date(preset_a, minute_off)
    read_num = _make_24_scalars(date_dict=read_date, tick_ms=tick, dtsum_ms=read_off_ms, frame=r_frame, **common)
    env_set = {"status": "done", "frame_done": int(frame), "recv_ms": mark, "done_ms": mark, "verb": "env_set"}
    env_set.update({"op_id": "r13-env-set", "num": set_num})
    env_read = {"status": "done", "frame_done": int(r_frame), "recv_ms": tick, "done_ms": tick, "verb": "env_read"}
    env_read.update({"op_id": "r13-env-read", "num": read_num})
    return env_set, env_read


class TestSTiempoOfflineOracle(unittest.TestCase):
    """Pruebas unitarias y de oraculo offline (deben pasar todas ahora mismo)."""

    def test_fixture_s_tiempo_cases_contract(self) -> None:
        cases = s_tiempo_eval.load_cases()
        self.assertEqual(
            cases["baseline_init"],
            {
                "day_n": 15,
                "fog": 0.05,
                "hour_n": 8,
                "interp_s": 0.0,
                "min_dur_s": 0.0,
                "minute_n": 0,
                "month_n": 6,
                "overcast": 0.10,
                "rain": 0.00,
                "time_mult": 1.0,
                "year_n": 2026,
            },
        )
        self.assertEqual(
            cases["preset_a"],
            {
                "day_n": 15,
                "fog": 0.25,
                "ft_max_s": 120.0,
                "ft_min_s": 60.0,
                "hour_n": 12,
                "interp_s": 0.0,
                "min_dur_s": 0.0,
                "minute_n": 0,
                "month_n": 6,
                "overcast": 0.85,
                "rain": 0.60,
                "time_mult": 1.0,
                "year_n": 2026,
            },
        )
        self.assertEqual(
            cases["preset_b"],
            {
                "day_n": 15,
                "fog": 0.00,
                "hour_n": 14,
                "interp_s": 0.0,
                "min_dur_s": 0.0,
                "minute_n": 30,
                "month_n": 6,
                "overcast": 0.15,
                "rain": 0.00,
                "time_mult": 1.0,
                "year_n": 2026,
            },
        )
        self.assertEqual(cases["partial_fog"], {"fog": 0.40})

        # Invariantes de §7: cada fenomeno en baseline_init dista >= 0.20 de preset_a y la fecha dista 240 min
        for p in ("overcast", "fog", "rain"):
            self.assertGreaterEqual(abs(cases["preset_a"][p] - cases["baseline_init"][p]), 0.20)
        self.assertAlmostEqual(
            s_tiempo_eval.parse_date_minutes(cases["preset_a"]) - s_tiempo_eval.parse_date_minutes(cases["baseline_init"]),
            240.0,
            places=5,
        )

        for valid_key in ("baseline_init", "preset_a", "preset_b", "partial_fog"):
            self.assertEqual(s_tiempo_eval.validate_env_request(cases[valid_key]), (True, "ok"))

        invalids = cases["invalid_cases"]
        self.assertEqual(len(invalids), 10)
        reasons = [s_tiempo_eval.validate_env_request(req) for req in invalids]
        self.assertTrue(all(not ok for ok, _ in reasons))
        self.assertEqual([r for _, r in reasons[:6]], ["out_of_range"] * 6)
        self.assertEqual([r for _, r in reasons[6:]], ["bad_date"] * 4)

        # Ronda 3 (fixture, observacion de Sol sobre fe34542): el brief §7 solo prescribe el campo invalido de cada caso.
        # El resto de cada invalido es preset_b literal, el cambio entre tomas de S3; antes llevaba un overcast = 0.25 sin
        # respaldo en el brief. preset_b difiere del mundo en S2 (preset_a) en los tres fenomenos y en la fecha, asi que
        # una fuga parcial de cualquier invalido se ve en la comparacion pre/post de ENV-04 y en su contador.
        brief_invalid_fields = (
            ("overcast", -0.10),
            ("overcast", 1.20),
            ("fog", -0.01),
            ("fog", 1.05),
            ("rain", -0.50),
            ("rain", 1.50),
            ("month_n", 13),
            ("day_n", 31),
            ("hour_n", 24),
            ("minute_n", 60),
        )
        for case, (key, val) in zip(invalids, brief_invalid_fields):
            self.assertEqual(case, {**cases["preset_b"], key: val})
        for p in ("overcast", "fog", "rain"):
            self.assertNotEqual(cases["preset_b"][p], cases["preset_a"][p])
        self.assertNotEqual(cases["preset_b"]["hour_n"], cases["preset_a"]["hour_n"])

    def test_mutants_contract_and_qa_fault_wire_codes(self) -> None:
        exp = s_tiempo_mutants.EXPECTED_MUTANTS
        self.assertEqual(
            set(exp.keys()),
            {
                "bypass_range_gate",
                "forecast_only_fog",
                "forecast_only_overcast",
                "forecast_only_rain",
                "time_blip",
                "time_drift",
            },
        )
        self.assertEqual(s_tiempo_mutants.EXPECTED_HARNESS_TESTS, {})
        for mname in ("forecast_only_overcast", "forecast_only_fog", "forecast_only_rain"):
            self.assertEqual(exp[mname]["must_fail_checks"], ["ENV-02"])
            self.assertEqual(exp[mname]["allowed_non_pass"], {"ENV-01": ["missing"]})
        self.assertEqual(exp["time_drift"]["must_fail_checks"], ["ENV-01"])
        self.assertEqual(exp["time_drift"]["allowed_non_pass"], {"ENV-02": ["missing"]})
        self.assertEqual(exp["time_blip"]["must_fail_checks"], ["ENV-01"])
        self.assertEqual(exp["time_blip"]["allowed_non_pass"], {"ENV-02": ["missing"]})
        self.assertEqual(exp["bypass_range_gate"]["must_fail_checks"], ["ENV-04"])
        self.assertEqual(exp["bypass_range_gate"]["allowed_non_pass"], {})

        for mname in exp:
            code = wire.format_qa_fault(mname)
            self.assertEqual(len(code), 24)
            self.assertEqual(wire.parse_qa_fault(code), mname)
            self.assertEqual(code, s_tiempo_mutants.QA_FAULT_WIRE_CODES[mname])

    def test_static_blind_evaluator_check_12(self) -> None:
        self.assertEqual(test_probe_static.check_12_blind_evaluators(QA_DIR), [])

    def test_wire_budget_24_scalars_and_35_watch_columns(self) -> None:
        cases = s_tiempo_eval.load_cases()
        num24 = _make_24_scalars(date_dict=cases["preset_a"])
        self.assertEqual(len(num24), 24)
        self.assertEqual(set(num24.keys()), set(s_tiempo_eval.ENV_SCALAR_KEYS))
        packed24 = _pack(num=num24)
        res24 = {
            "done_ms": 2000.0,
            "dup": False,
            "frame_done": 20,
            "frame_recv": 20,
            "op_id": "1122334455667788-1",
            "peer": "server",
            "proto": "qa0",
            "read": packed24,
            "reason": "ok",
            "recv_ms": 2000.0,
            "status": "done",
        }
        raw24 = json.dumps(res24, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        self.assertLessEqual(len(raw24), wire.WIRE_CAP)

        rows4 = [
            _make_watch_row(
                seq_n=i,
                row_kind_n=s_tiempo_eval.ROW_KIND_PERIODIC,
                frame=20.0 + i * 150.0,
                tick_ms=2000.0 + i * 15000.0,
                dtsum_ms=i * 15000.0,
                date_dict=cases["preset_a"],
            )
            for i in range(4)
        ]
        self.assertEqual(len(s_tiempo_eval.ENV_WATCH_COLS), 35)
        packed_page = _pack(
            num={"page_n": 0.0, "page_size_n": 4.0, "pages_n": 6.0, "rows_total_n": 21.0, "truncated_b": 0.0},
            str_map={"job": "1122334455667788-2", "reason": "done", "state": "done"},
            rows=rows4,
            ncol=list(s_tiempo_eval.ENV_WATCH_COLS),
            scol=[],
        )
        res_page = {
            "done_ms": 302000.0,
            "dup": False,
            "frame_done": 3020,
            "frame_recv": 3020,
            "op_id": "1122334455667788-9",
            "peer": "server",
            "proto": "qa0",
            "read": packed_page,
            "reason": "ok",
            "recv_ms": 302000.0,
            "status": "done",
        }
        raw_page = json.dumps(res_page, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
        self.assertLessEqual(len(raw_page), wire.WIRE_CAP)

        # N18: s1_end_read con claves extra worst_* (30 claves en lugar de 24) debe fallar ENV-01 y ENV-02
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run"
            _build_synthetic_part(
                pdir,
                s1_extra_end_read_keys={
                    "worst_date_tick_ms": 2000.0,
                    "worst_day_n": 15.0,
                    "worst_hour_n": 12.0,
                    "worst_minute_n": 0.0,
                    "worst_month_n": 6.0,
                    "worst_year_n": 2026.0,
                },
            )
            verdict = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(verdict["exit_code"], 1)
            by_id = {c["id"]: c["status"] for c in verdict["checks"]}
            self.assertEqual(by_id["ENV-01"], "fail")
            self.assertEqual(by_id["ENV-02"], "fail")

    def test_parse_date_minutes_finite_exact_int_and_rejections(self) -> None:
        d_int = {"day_n": 15, "hour_n": 12, "minute_n": 0, "month_n": 6, "year_n": 2026}
        d_flt = {"day_n": 15.0, "hour_n": 12.0, "minute_n": 0.0, "month_n": 6.0, "year_n": 2026.0}
        self.assertEqual(s_tiempo_eval.parse_date_minutes(d_int), s_tiempo_eval.parse_date_minutes(d_flt))

        bad_inputs = [
            {**d_flt, "minute_n": 12.5},
            {**d_flt, "minute_n": float("nan")},
            {**d_flt, "hour_n": float("inf")},
            {**d_flt, "day_n": True},
            {**d_flt, "year_n": 1969.0},
            {**d_flt, "year_n": 2101.0},
            {**d_flt, "month_n": 13.0},
            {**d_flt, "day_n": 31.0},  # junio tiene 30 dias
            {**d_flt, "hour_n": 24.0},
            {**d_flt, "minute_n": 60.0},
        ]
        for bad in bad_inputs:
            with self.assertRaises(ValueError):
                s_tiempo_eval.parse_date_minutes(bad)

    def test_shift_from_actual_in_range_arbitraje_n22(self) -> None:
        for val in (0.0, 0.009, 0.15, 0.40, 0.85, 0.991, 1.0):
            shifted = s_tiempo_eval.shift_from_actual_in_range(val, 0.015)
            self.assertGreaterEqual(shifted, 0.0)
            self.assertLessEqual(shifted, 1.0)
            self.assertAlmostEqual(abs(shifted - val), 0.015, places=6)

    def test_check_env_ready_positive_and_negative_ordering(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run"
            _build_synthetic_part(pdir)
            bridge_rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            scen_rows = f03_common.read_jsonl(pdir / "samples" / "scenario.jsonl")
            cases = s_tiempo_eval.load_cases()
            idx = s_tiempo_eval._index_bridge(bridge_rows)
            ops = s_tiempo_eval._locate_scenario_ops(idx, scen_rows, cases)

            def _op(k: str) -> dict:
                res, err = s_tiempo_eval._resolve_op(idx, ops[k])
                self.assertEqual(err, "")
                assert res is not None
                return res

            a_clean_set = _op("a_clean_set_op_id")
            a_clean_read = _op("a_clean_read_op_id")
            b_set = _op("b_set_op_id")
            b_read = _op("b_read_op_id")
            partial_set = _op("partial_set_op_id")
            partial_read = _op("partial_read_op_id")
            ov_div_set = _op("ov_div_set_op_id")
            ov_div_read = _op("ov_div_read_op_id")
            rain_rest_set = _op("rain_rest_set_op_id")
            rain_rest_read = _op("rain_restored_read_op_id")

            preset_a = cases["preset_a"]
            preset_b = cases["preset_b"]
            partial_fog = cases["partial_fog"]
            merged_b_fog = {**preset_b, **partial_fog}
            merged_ov = {**merged_b_fog, "overcast": 0.85}

            # Positivas
            self.assertEqual(s_tiempo_eval.check_env_ready(preset_a, a_clean_read, a_clean_set, a_clean_set), (True, "ok"))
            self.assertEqual(s_tiempo_eval.check_env_ready(preset_b, b_read, b_set, b_set), (True, "ok"))
            self.assertEqual(
                s_tiempo_eval.check_env_ready(merged_b_fog, partial_read, partial_set, b_set),
                (True, "ok"),
            )

            # 1. invalid_target
            self.assertEqual(
                s_tiempo_eval.check_env_ready({**merged_ov, "overcast": 1.20}, rain_rest_read, rain_rest_set, b_set),
                (False, "invalid_target"),
            )
            # 2. read_failed (usar env_set como lectura o payload incompleto)
            self.assertEqual(
                s_tiempo_eval.check_env_ready(merged_ov, rain_rest_set, rain_rest_set, b_set),
                (False, "read_failed"),
            )
            # 3. stale_env_read (b_read frente a partial_set)
            self.assertEqual(
                s_tiempo_eval.check_env_ready(merged_b_fog, b_read, partial_set, b_set),
                (False, "stale_env_read"),
            )
            # 4. unfrozen_weather
            unfrozen = s_tiempo_eval._clone_outcome_with_num(rain_rest_read, {"weather_frozen_b": 0.0})
            self.assertEqual(
                s_tiempo_eval.check_env_ready(merged_ov, unfrozen, rain_rest_set, b_set),
                (False, "unfrozen_weather"),
            )
            # 5. date_mismatch (+2 min en objetivo respecto a b_set)
            self.assertEqual(
                s_tiempo_eval.check_env_ready(
                    {**merged_ov, "hour_n": 14, "minute_n": 32},
                    rain_rest_read,
                    rain_rest_set,
                    b_set,
                ),
                (False, "date_mismatch"),
            )
            # 6. actual_mismatch antes que not_converged (divergente con conv_b=0.0 y post-convergencia con conv_b=1.0)
            self.assertEqual(
                s_tiempo_eval.check_env_ready(merged_ov, ov_div_read, ov_div_set, b_set),
                (False, "actual_mismatch"),
            )
            for p, shifted_val in (("overcast", 0.835), ("fog", 0.385), ("rain", 0.015)):
                mod_read = s_tiempo_eval._clone_outcome_with_num(rain_rest_read, {f"{p}_actual": shifted_val})
                self.assertEqual(
                    s_tiempo_eval.check_env_ready(merged_ov, mod_read, rain_rest_set, b_set),
                    (False, "actual_mismatch"),
                )
            # 7. not_converged cuando *_actual ya coincide pero conv_b == 0.0
            unconv = s_tiempo_eval._clone_outcome_with_num(
                rain_rest_read,
                {"conv_b": 0.0, "conv_dtsum_ms": -1.0, "conv_frame": -1.0, "conv_tick_ms": -1.0},
            )
            self.assertEqual(
                s_tiempo_eval.check_env_ready(merged_ov, unconv, rain_rest_set, b_set),
                (False, "not_converged"),
            )

    def test_synthetic_healthy_run_passes_all_checks(self) -> None:
        for include_summary in (True, False):
            with tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / "run"
                _build_synthetic_part(pdir, include_scenario_summary=include_summary)
                verdict = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(verdict["exit_code"], 0)
                self.assertEqual(verdict["verdict"], "PASA")
                self.assertEqual(verdict["reasons"], [])
                for chk in verdict["checks"]:
                    self.assertEqual(chk["status"], "pass", f"Check {chk['id']} no paso: {chk}")
                metrics = verdict["metrics"]
                self.assertEqual(metrics["certified_weather_recipe"], s_tiempo_eval.CERTIFIED_WEATHER_RECIPE)
                self.assertEqual(metrics["same_frame_converged_b"], 1)

    def test_synthetic_six_mutants_fail_exact_checks_and_aggregate_spike_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spike_dir = Path(tmp)
            run_dir = spike_dir / "run"
            _build_synthetic_part(run_dir, op_nonce="0000000000000001")
            run_v = s_tiempo_eval.evaluate(run_dir, repo_root=REPO_ROOT)
            gate_core.write_json(run_dir / "verdict.json", run_v)
            self.assertEqual(run_v["exit_code"], 0)

            for idx_m, (mname, spec) in enumerate(s_tiempo_mutants.EXPECTED_MUTANTS.items(), start=2):
                mdir = spike_dir / f"mut-{mname}"
                _build_synthetic_part(mdir, fault=mname, op_nonce=f"{idx_m:016x}", include_scenario_summary=False)
                mv = s_tiempo_eval.evaluate(mdir, repo_root=REPO_ROOT)
                gate_core.write_json(mdir / "verdict.json", mv)
                self.assertEqual(mv["exit_code"], 1, f"Mutante {mname} no dio exit_code 1: {mv}")
                by_id = {c["id"]: c["status"] for c in mv["checks"]}
                for cid in s_tiempo_eval.CHECK_IDS:
                    if cid in spec["must_fail_checks"]:
                        expected_status = "fail"
                    elif cid in spec.get("allowed_non_pass", {}):
                        # allowed_non_pass: el check puede pasar o dar uno de los estados listados, nunca otro
                        allowed = ["pass"] + list(spec["allowed_non_pass"][cid])
                        self.assertIn(
                            by_id[cid],
                            allowed,
                            f"Mutante {mname}, check {cid}: debe ser uno de {allowed}, obtenido {by_id[cid]} ({mv})",
                        )
                        continue
                    else:
                        expected_status = "pass"
                    self.assertEqual(
                        by_id[cid],
                        expected_status,
                        f"Mutante {mname}, check {cid}: esperado {expected_status}, obtenido {by_id[cid]} ({mv})",
                    )

            agg = f03_common.aggregate_spike(spike_dir, "S-tiempo", repo_root=REPO_ROOT)
            self.assertEqual(agg["exit_code"], 0, f"aggregate_spike fallo: {agg}")
            self.assertEqual(agg["verdict"], "PASA")

            # Reevaluacion mediante m1_gate.main --evaluate-only produce identico veredicto 0 PASA
            rc_eval = m1_gate.main(
                ["spike", "S-tiempo", "--both", "--build", "offline", "--evidence", str(spike_dir), "--evaluate-only"]
            )
            self.assertEqual(rc_eval, 0)
            reeval_v = gate_core.read_json(spike_dir / "verdict.json")
            self.assertEqual(reeval_v["exit_code"], 0)

    def test_evaluator_invariance_to_metadata_op_ids_and_part_names(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dir_a = Path(tmp) / "run"
            dir_b = Path(tmp) / "mut-forecast_only_overcast"
            _build_synthetic_part(dir_a, op_nonce="aaaa1111bbbb2222")
            shutil.copytree(dir_a, dir_b)

            # Alterar injection.json, part.json, manifest["faults"] y manifest["argv"]
            gate_core.write_json(
                dir_b / "injection.json",
                {"applied": True, "fault": "forecast_only_overcast", "observable_effect": {"dummy": 1}},
            )
            gate_core.write_json(
                dir_b / "part.json",
                {"build": "offline", "fault": "forecast_only_overcast", "op_nonce": "cccc3333dddd4444", "part": dir_b.name},
            )
            man_b = gate_core.read_json(dir_b / "manifest.json")
            man_b["faults"] = ["forecast_only_overcast"]
            man_b["argv"] = ["--fault", "forecast_only_overcast", "--part", "mut-forecast_only_overcast"]
            gate_core.write_json(dir_b / "manifest.json", man_b)

            # Renombrar todos los op_id <nonce16>-<n> y el valor de 24 caracteres de qa_fault en bridge.jsonl y scenario.jsonl
            alt_fault = wire.format_qa_fault("forecast_only_overcast")
            for jpath in (dir_b / "samples" / "bridge.jsonl", dir_b / "samples" / "scenario.jsonl"):
                txt = jpath.read_text(encoding="utf-8")
                txt = txt.replace("aaaa1111bbbb2222-", "ffff9999eeee8888-")
                txt = txt.replace(wire.QA_FAULT_NONE, alt_fault)
                jpath.write_text(txt, encoding="utf-8")

            va = s_tiempo_eval.evaluate(dir_a, repo_root=REPO_ROOT)
            vb = s_tiempo_eval.evaluate(dir_b, repo_root=REPO_ROOT)
            self.assertEqual(gate_core.dump_text(va), gate_core.dump_text(vb))

    def test_s0_post_frame_convergence_positive_and_negative_n19(self) -> None:
        # Positiva: s0_set con conv_b=0.0 y s0_read a +500 ms con conv_b=1.0 -> ENV-00 pass
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_pos"
            _build_synthetic_part(pdir, s0_delayed_conv_ms=500.0, s0_read_conv_b=1.0, s0_read_elapsed_ms=500.0)
            v_pos = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v_pos["exit_code"], 0)
            by_id = {c["id"]: c["status"] for c in v_pos["checks"]}
            self.assertEqual(by_id["ENV-00"], "pass")

        # Inconclusa: s0_read con conv_b=0.0 a +400 ms (< 1000 ms) -> ENV-00 missing (exit_code 2)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_missing"
            _build_synthetic_part(pdir, s0_delayed_conv_ms=500.0, s0_read_conv_b=0.0, s0_read_elapsed_ms=400.0)
            v_mis = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v_mis["exit_code"], 2)
            by_id = {c["id"]: c["status"] for c in v_mis["checks"]}
            self.assertEqual(by_id["ENV-00"], "missing")

        # Negativa: s0_read con conv_b=0.0 a +1200 ms (>= 1000 ms) -> ENV-00 fail (exit_code 1)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_fail"
            _build_synthetic_part(pdir, s0_delayed_conv_ms=1200.0, s0_read_conv_b=0.0, s0_read_elapsed_ms=1200.0)
            v_fail = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v_fail["exit_code"], 1)
            by_id = {c["id"]: c["status"] for c in v_fail["checks"]}
            self.assertEqual(by_id["ENV-00"], "fail")

    def test_env02_post_frame_convergence_and_event_row_independence_n12_n15(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run"
            _build_synthetic_part(pdir, s1_conv_delay_ms=500.0, s1_include_event_row=True)
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0)
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertEqual(by_id["ENV-02"], "pass")
            self.assertEqual(v["metrics"]["same_frame_converged_b"], 0)
            self.assertAlmostEqual(v["metrics"]["converge_tick_ms"], 500.0, places=3)

    def test_env02_and_env03_local_convergence_clock_vs_http_latency_n14(self) -> None:
        # Convergencia local en el frame de b_set (Ronda 6: b_read repite sus sellos), pero env_read HTTP llega a +1200 ms
        # -> ENV-03 pass. La variante con b_set sin converger y convergencia local a +400 ms esta en
        # test_neg_r6_conv_stamps_constant_until_next_env_set (control honesto).
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_http_slow"
            _build_synthetic_part(pdir, b_read_http_delay_ms=1200.0)
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0)
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertEqual(by_id["ENV-03"], "pass")

        # conv_tick_ms - set_tick_ms = 2500 ms > 1000 ms en env_watch_start -> ENV-02 fail
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_conv_slow"
            _build_synthetic_part(pdir, s1_conv_delay_ms=2500.0)
            v_slow = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v_slow["exit_code"], 1)
            by_id = {c["id"]: c["status"] for c in v_slow["checks"]}
            self.assertEqual(by_id["ENV-02"], "fail")

    def test_env02_subsampled_watch_rejected_by_frame_coverage_arbitraje_n21(self) -> None:
        # Sonda defectuosa que integra p_* solo 1 de cada 10 frames (1 Hz: slice_frames_n=15 mientras frame avanza 150)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_subsampled"
            _build_synthetic_part(pdir, s1_subsample_every_n_frames=10)
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0)
            self.assertEqual(v["exit_code"], 2)
            by_id = {c["id"]: c for c in v["checks"]}
            self.assertEqual(by_id["ENV-02"]["status"], "missing")
            self.assertEqual(by_id["ENV-02"]["detail"], "incomplete_frame_coverage")

    def test_env05_monkeypatch_phenomenon_getter_to_forecast_fails_n20(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run"
            _build_synthetic_part(pdir)
            for p in ("overcast", "fog", "rain"):
                patched_map = dict(s_tiempo_eval.PHENOMENON_ACTUAL_GETTERS)
                patched_map[p] = f"{p}_forecast"
                with mock.patch.dict(s_tiempo_eval.PHENOMENON_ACTUAL_GETTERS, patched_map):
                    v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                    self.assertEqual(v["exit_code"], 1, f"Monkeypatch de {p} a forecast no fallo ENV-05")
                    by_id = {c["id"]: c["status"] for c in v["checks"]}
                    self.assertEqual(by_id["ENV-05"], "fail")

    def test_env05_boundary_tolerances_pass_and_shifted_targets_fail_arbitraje_n22(self) -> None:
        # Ambos extremos dentro de tolerancia (+0.009 y -0.009 cuando cabe en [0, 1]) deben pasar ENV-05
        boundary_cases = [
            {"fog": -0.009, "overcast": -0.009, "rain": 0.009},
            {"fog": 0.009, "overcast": 0.009, "rain": 0.009},
        ]
        for deltas in boundary_cases:
            with tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / "run_bound"
                _build_synthetic_part(pdir, rain_restored_actual_deltas=deltas)
                v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self.assertEqual(v["exit_code"], 0, f"Fallo en borde de tolerancia {deltas}: {v}")
                by_id = {c["id"]: c["status"] for c in v["checks"]}
                self.assertEqual(by_id["ENV-05"], "pass")

    # --- Tests negativos obligatorios de anti-fabricacion (ENCARGO §3.1, §3.4, E1, E9) ---

    def test_neg_anti_fabrication_label_only_without_raw_engine_reads(self) -> None:
        # 1) Fila/payload con solo etiqueta de la sonda (time_set_ok = 1) sin lecturas crudas -> INCONCLUSO (missing)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_label_only"
            info = _build_synthetic_part(pdir)
            s0_read_id = info["ops"]["s0_read_op_id"]
            bpath = pdir / "samples" / "bridge.jsonl"
            rows = f03_common.read_jsonl(bpath)
            for r in rows:
                if r.get("ev") == "result" and r.get("op_id") == s0_read_id:
                    packed_read = _pack(num={"time_set_ok": 1.0})
                    packed_read["has"] = ["payload"]
                    r["result"]["read"] = packed_read
            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0)
            self.assertEqual(v["exit_code"], 2)
            by_id = {c["id"]: c for c in v["checks"]}
            self.assertEqual(by_id["ENV-00"]["status"], "missing")
            self.assertEqual(by_id["ENV-00"]["detail"], "label_only_s0_read")

    def test_neg_anti_fabrication_echoed_target_date_without_clock_progression(self) -> None:
        # 2) Fecha leida que copia exactamente la fecha pedida (12:00) tras +300 s sin evolucion del reloj -> FALLA
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_echo_date"
            info = _build_synthetic_part(pdir)
            s1_end_id = info["ops"]["s1_end_read_op_id"]
            bpath = pdir / "samples" / "bridge.jsonl"
            rows = f03_common.read_jsonl(bpath)
            for r in rows:
                if r.get("ev") == "result" and r.get("op_id") == s1_end_id:
                    unp = wire.unpack_payload(r["result"]["read"])
                    unp["num"]["hour_n"] = 12.0
                    unp["num"]["minute_n"] = 0.0
                    packed_read = _pack(num=unp["num"])
                    packed_read["has"] = ["payload"]
                    r["result"]["read"] = packed_read
            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1)
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertEqual(by_id["ENV-01"], "fail")

    def test_neg_anti_fabrication_constant_readings_across_samples(self) -> None:
        # 3) Lecturas identicas/constantes entre muestras cuando el reloj debia avanzar -> FALLA
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_const_clock"
            info = _build_synthetic_part(pdir)
            pa_set_id = info["ops"]["preset_a_set_op_id"]
            s1_end_id = info["ops"]["s1_end_read_op_id"]
            bpath = pdir / "samples" / "bridge.jsonl"
            rows = f03_common.read_jsonl(bpath)
            pa_num = None
            for r in rows:
                if r.get("ev") == "result" and r.get("op_id") == pa_set_id:
                    pa_num = wire.unpack_payload(r["result"]["read"])["num"]
            assert pa_num is not None
            for r in rows:
                if r.get("ev") == "result" and r.get("op_id") == s1_end_id:
                    unp = wire.unpack_payload(r["result"]["read"])
                    unp["num"]["tick_ms"] = pa_num["tick_ms"]
                    unp["num"]["frame"] = pa_num["frame"]
                    unp["num"]["hour_n"] = 12.0
                    unp["num"]["minute_n"] = 0.0
                    packed_read = _pack(num=unp["num"])
                    packed_read["has"] = ["payload"]
                    r["result"]["read"] = packed_read
            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1)
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertEqual(by_id["ENV-01"], "fail")

    def test_neg_anti_fabrication_declared_time_advance_without_two_separated_reads(self) -> None:
        # 4) Avance temporal declarado con una sola lectura para b_read y partial_read -> nunca PASA
        # Eliminamos el partial_read de bridge.jsonl para que solo quede b_read
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_single_read"
            info = _build_synthetic_part(pdir)
            partial_read_id = info["ops"]["partial_read_op_id"]
            bpath = pdir / "samples" / "bridge.jsonl"
            rows = [
                r
                for r in f03_common.read_jsonl(bpath)
                if r.get("op_id") != partial_read_id and partial_read_id not in (r.get("op_ids") or [])
            ]
            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0)
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertIn(by_id["ENV-03"], ("fail", "missing"))

    def test_neg_anti_fabrication_env_set_without_subsequent_env_read(self) -> None:
        # 5) Cambio de clima (b_set) con solo env_set y sin env_read posterior -> INCONCLUSO (missing)
        # Eliminamos TODAS las lecturas entre b_set y partial_set de bridge.jsonl
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_no_read"
            info = _build_synthetic_part(pdir)
            b_set_id = info["ops"]["b_set_op_id"]
            partial_set_id = info["ops"]["partial_set_op_id"]
            bpath = pdir / "samples" / "bridge.jsonl"
            bridge_rows = f03_common.read_jsonl(bpath)
            
            # Usar el indice para encontrar bridge_pos de b_set y partial_set
            idx = s_tiempo_eval._index_bridge(bridge_rows)
            b_set_pos = idx["enq_by_op"].get(b_set_id, {}).get("_bridge_pos", -1)
            partial_set_pos = idx["enq_by_op"].get(partial_set_id, {}).get("_bridge_pos", -1)
            
            # Filtrar: eliminar todos los env_read (enq, poll, deliver, result) entre b_set y partial_set
            rows = []
            for r in bridge_rows:
                if r.get("ev") == "enq" and r.get("verb") == "env_read":
                    # Buscar el bridge_pos de este env_read en el indice
                    pos = idx["enq_by_op"].get(r.get("op_id"), {}).get("_bridge_pos", -1)
                    if b_set_pos >= 0 and partial_set_pos >= 0 and b_set_pos < pos < partial_set_pos:
                        continue  # saltar este env_read
                if r.get("ev") in ("poll", "deliver", "result"):
                    op_ids = r.get("op_ids") or [r.get("op_id")]
                    # Verificar si alguno de los op_ids corresponde a un env_read entre b_set y partial_set
                    skip = False
                    for oid in op_ids:
                        pos2 = idx["enq_by_op"].get(oid, {}).get("_bridge_pos", -1)
                        if b_set_pos >= 0 and partial_set_pos >= 0 and b_set_pos < pos2 < partial_set_pos:
                            skip = True
                            break
                    if skip:
                        continue
                rows.append(r)

            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0)
            self.assertEqual(v["exit_code"], 2)
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertEqual(by_id["ENV-03"], "missing")

    def test_neg_anti_fabrication_unverified_stamp_or_expired_lease(self) -> None:
        # 6a) Sonda unstamped -> exit_code 2 (artifact_unverified)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_unstamped"
            _build_synthetic_part(pdir)
            bpath = pdir / "samples" / "bridge.jsonl"
            rows = f03_common.read_jsonl(bpath)
            for r in rows:
                if r.get("ev") == "hello" and isinstance(r.get("args"), dict):
                    r["args"]["probe_ver"] = "dsbx-qa1+unstamped"
            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 2)
            self.assertIn("artifact_unverified", v["reasons"])

        # 6b) Orden env_set rechazada por lease_expired -> exit_code 1 (FALLA)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_lease_expired"
            info = _build_synthetic_part(pdir)
            b_set_id = info["ops"]["b_set_op_id"]
            bpath = pdir / "samples" / "bridge.jsonl"
            rows = f03_common.read_jsonl(bpath)
            for r in rows:
                if r.get("ev") == "result" and r.get("op_id") == b_set_id:
                    r["result"]["status"] = "failed"
                    r["result"]["reason"] = "lease_expired"
                    r["result"]["read"] = {
                        "has": [],
                        "ncell": [],
                        "ncol": [],
                        "nk": [],
                        "nv": [],
                        "rows": 0,
                        "scell": [],
                        "scol": [],
                        "sk": [],
                        "sv": [],
                    }
            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 1)
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertEqual(by_id["ENV-03"], "fail")


    # --- Tests negativos para los 7 BLOQ de Sol (deben dar FALLA o INCONCLUSO, nunca PASS) ---

    def test_neg_sol1_runner_hints_decide_ops(self) -> None:
        """BLOQ 1: Fabricacion eliminando a_clean_set/a_clean_read y usando lecturas S2 como sustitutos;
        reutilizando lluvia restaurada para acreditar nubes y niebla."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_sol1"
            info = _build_synthetic_part(pdir)
            
            # Eliminar a_clean_set y a_clean_read de bridge.jsonl
            a_clean_set_id = info["ops"]["a_clean_set_op_id"]
            a_clean_read_id = info["ops"]["a_clean_read_op_id"]
            bpath = pdir / "samples" / "bridge.jsonl"
            rows = [
                r for r in f03_common.read_jsonl(bpath)
                if r.get("op_id") not in (a_clean_set_id, a_clean_read_id)
                and a_clean_set_id not in (r.get("op_ids") or [])
                and a_clean_read_id not in (r.get("op_ids") or [])
            ]
            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")
            
            # Tambien eliminar de scenario.jsonl
            spath = pdir / "samples" / "scenario.jsonl"
            srows = f03_common.read_jsonl(spath)
            srows = [r for r in srows if not isinstance(r, dict) or r.get("ev") != "scenario_summary" or
                     (r.get("a_clean_set_op_id") != a_clean_set_id and r.get("a_clean_read_op_id") != a_clean_read_id)]
            spath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in srows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0, "BLOQ 1: fabricacion sin a_clean_set/read deberia fallar")
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            # ENV-03 debe fallar porque falta a_clean_read
            self.assertIn(by_id["ENV-03"], ("fail", "missing"))

    def test_neg_sol2_pre_post_not_enclosing_s2(self) -> None:
        """BLOQ 2: Fabricacion intercambiando pre/post y reutilizando lecturas antes de los rechazos."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_sol2"
            info = _build_synthetic_part(pdir)
            
            # Intercambiar el orden temporal de pre y post en bridge.jsonl
            # Hacer que post_read tenga tick_ms menor que pre_read
            pre_id = info["ops"]["pre_op_id"]
            post_id = info["ops"]["post_op_id"]
            bpath = pdir / "samples" / "bridge.jsonl"
            bridge_rows = f03_common.read_jsonl(bpath)
            
            # Encontrar los result events de pre y post y intercambiar sus tick_ms/dtsum_ms en el payload
            pre_result = None
            post_result = None
            for r in bridge_rows:
                if r.get("ev") == "result" and r.get("op_id") == pre_id:
                    pre_result = r
                elif r.get("ev") == "result" and r.get("op_id") == post_id:
                    post_result = r
            
            if pre_result and post_result:
                pre_res = pre_result.get("result", {})
                post_res = post_result.get("result", {})
                if pre_res.get("read", {}).get("has") == ["payload"] and post_res.get("read", {}).get("has") == ["payload"]:
                    try:
                        pre_unp = wire.unpack_payload(pre_res["read"])
                        post_unp = wire.unpack_payload(post_res["read"])
                        # Intercambiar tick_ms y dtsum_ms
                        pre_tick = pre_unp["num"]["tick_ms"]
                        pre_dtsum = pre_unp["num"]["dtsum_ms"]
                        post_tick = post_unp["num"]["tick_ms"]
                        post_dtsum = post_unp["num"]["dtsum_ms"]
                        pre_unp["num"]["tick_ms"] = post_tick
                        pre_unp["num"]["dtsum_ms"] = post_dtsum
                        post_unp["num"]["tick_ms"] = pre_tick
                        post_unp["num"]["dtsum_ms"] = pre_dtsum
                        # Re-empacar
                        pre_new_read = _pack(num=pre_unp["num"], str_map=pre_unp["str"], rows=pre_unp["rows"], ncol=pre_unp["ncol"], scol=pre_unp["scol"])
                        pre_new_read["has"] = ["payload"]
                        pre_res["read"] = pre_new_read
                        post_new_read = _pack(num=post_unp["num"], str_map=post_unp["str"], rows=post_unp["rows"], ncol=post_unp["ncol"], scol=post_unp["scol"])
                        post_new_read["has"] = ["payload"]
                        post_res["read"] = post_new_read
                        # Recalcular body_len
                        for res, res_ev in [(pre_res, pre_result), (post_res, post_result)]:
                            res_obj = dict(res)
                            res_bytes = json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
                            res_ev["body_len"] = len(res_bytes)
                            res_ev["result"] = res_obj
                    except ValueError:
                        pass
            
            # Tambien actualizar scenario.jsonl para que sea consistente (aunque el evaluador lo ignora)
            spath = pdir / "samples" / "scenario.jsonl"
            srows = f03_common.read_jsonl(spath)
            for r in srows:
                if isinstance(r, dict) and r.get("ev") == "scenario_summary":
                    pre_id = r.get("pre_op_id")
                    post_id = r.get("post_op_id")
                    if pre_id and post_id:
                        r["pre_op_id"] = post_id
                        r["post_op_id"] = pre_id
            spath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in srows) + "\n", encoding="utf-8")
            
            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in bridge_rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0, "BLOQ 2: pre/post intercambiados deberian fallar")
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertEqual(by_id["ENV-04"], "fail")

    @staticmethod
    def _rewrite_scenario(pdir: Path, fn) -> None:
        spath = pdir / "samples" / "scenario.jsonl"
        rows = f03_common.read_jsonl(spath)
        fn(rows)
        spath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n", encoding="utf-8")

    def test_neg_sol3_env04_not_accrediting_cases(self) -> None:
        """BLOQ 3: seis copias del mismo caso de overcast y cuatro de la misma fecha invalida, CON h_ms dentro de
        pre/post (antes el test fallaba por h_ms fuera de la ventana, no por las copias). ENV-04 debe fallar por la
        fixture."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_sol3"
            _build_synthetic_part(pdir)

            def dup(rows):
                rej = [r for r in rows if r.get("ev") == "backend_gate" and r.get("step") == "S2" and r.get("decision") == "rejected"]
                oor = [r for r in rej if r["reason"] == "out_of_range"]
                bad = [r for r in rej if r["reason"] == "bad_date"]
                self.assertEqual((len(oor), len(bad)), (6, 4))
                for grp in (oor, bad):
                    for r in grp:
                        r["request"] = dict(grp[0]["request"])

            self._rewrite_scenario(pdir, dup)
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0, "BLOQ 3: invalidos duplicados deberian fallar")
            env04 = next(c for c in v["checks"] if c["id"] == "ENV-04")
            self.assertEqual((env04["status"], env04["detail"]), ("fail", "rejected_requests_not_fixture_cases_each_once"))

    def test_neg_sol3_accepted_rows_not_linked_to_enqueued_requests(self) -> None:
        """BLOQ 3: todas las aceptaciones sustituidas por copias de una solicitud valida ajena (nunca encolada)."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_sol3b"
            _build_synthetic_part(pdir)
            foreign = {"overcast": 0.5, "fog": 0.5, "rain": 0.5, "time_mult": 1.0,
                       "year_n": 2026, "month_n": 1, "day_n": 1, "hour_n": 1, "minute_n": 1}

            def swap(rows):
                n = 0
                for r in rows:
                    if r.get("ev") == "backend_gate" and r.get("decision") == "accepted":
                        r["request"] = dict(foreign)
                        n += 1
                self.assertGreaterEqual(n, 11)

            self._rewrite_scenario(pdir, swap)
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0)
            env04 = next(c for c in v["checks"] if c["id"] == "ENV-04")
            self.assertEqual((env04["status"], env04["detail"]), ("fail", "accepted_row_without_enqueued_env_set"))

    def test_neg_sol3_honest_accepted_and_rejected_still_pass(self) -> None:
        """Control: la parte sintetica honesta sigue en PASA con las comprobaciones nuevas del BLOQ 3."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_sol3c"
            _build_synthetic_part(pdir)
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, {c["id"]: c["detail"] for c in v["checks"] if c["status"] != "pass"})

    def test_neg_sol4_worst_witnesses_recycled(self) -> None:
        """BLOQ 4: Fabricacion copiando la primera fila periodica a las posteriores, reciclando testigos worst_*."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_sol4"
            info = _build_synthetic_part(pdir)
            
            # En bridge.jsonl, reemplazar las filas watch_rows (job_read) para que todas tengan los mismos worst_*
            # de la primera fila PERIODIC, cambiando solo tick_ms, dtsum_ms, frame, date
            bpath = pdir / "samples" / "bridge.jsonl"
            bridge_rows = f03_common.read_jsonl(bpath)
            
            # Encontrar op_ids de job_read desde los eventos enq
            job_read_op_ids = set()
            for r in bridge_rows:
                if r.get("ev") == "enq" and r.get("verb") == "job_read":
                    job_read_op_ids.add(r.get("op_id"))
            
            # Encontrar la primera fila PERIODIC en las job_read results
            first_periodic_row = None
            for r in bridge_rows:
                if r.get("ev") == "result" and r.get("op_id") in job_read_op_ids:
                    res = r.get("result", {})
                    if res.get("read", {}).get("has") == ["payload"]:
                        try:
                            unp = wire.unpack_payload(res["read"])
                            for row in unp["rows"]:
                                if float(row.get("row_kind_n", -1)) == s_tiempo_eval.ROW_KIND_PERIODIC:
                                    first_periodic_row = dict(row)
                                    break
                        except ValueError:
                            pass
                    if first_periodic_row:
                        break
            
            if first_periodic_row:
                worst_keys = ["worst_date_tick_ms", "worst_year_n", "worst_month_n", 
                             "worst_day_n", "worst_hour_n", "worst_minute_n"]
                worst_values = {k: first_periodic_row[k] for k in worst_keys}
                
                # Modificar todas las job_read results para usar los mismos worst_*
                new_rows = []
                for r in bridge_rows:
                    if r.get("ev") == "result" and r.get("op_id") in job_read_op_ids:
                        res = r.get("result", {})
                        if res.get("read", {}).get("has") == ["payload"]:
                            try:
                                unp = wire.unpack_payload(res["read"])
                                for row in unp["rows"]:
                                    if float(row.get("row_kind_n", -1)) in (s_tiempo_eval.ROW_KIND_PERIODIC, s_tiempo_eval.ROW_KIND_FINAL):
                                        for k in worst_keys:
                                            row[k] = worst_values[k]
                                # Re-empacar usando el helper _pack
                                new_read = _pack(
                                    num={"page_n": unp["num"]["page_n"], "page_size_n": unp["num"]["page_size_n"],
                                         "pages_n": unp["num"]["pages_n"], "rows_total_n": unp["num"]["rows_total_n"],
                                         "truncated_b": unp["num"]["truncated_b"]},
                                    str_map=unp["str"],
                                    rows=unp["rows"],
                                    ncol=unp["ncol"],
                                    scol=unp["scol"],
                                )
                                new_read["has"] = ["payload"]
                                res["read"] = new_read
                                # Recalcular body_len
                                res_obj = dict(res)
                                res_bytes = json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
                                r["body_len"] = len(res_bytes)
                                r["result"] = res_obj
                            except ValueError:
                                pass
                    new_rows.append(r)
                bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in new_rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0, "BLOQ 4: testigos worst_* reciclados deberian fallar")
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            # ENV-01 deberia fallar por worst_witness_out_of_slice
            self.assertIn(by_id["ENV-01"], ("fail", "missing"))

    def test_neg_sol5_env02_impossible_temporal_coverage(self) -> None:
        """BLOQ 5: Fabricacion con slice_dur_dtsum_ms=15000, frames=150, max_dt=0.001 (imposible)."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_sol5"
            info = _build_synthetic_part(pdir)
            
            # En bridge.jsonl, modificar las job_read rows PERIODIC/FINAL para tener slice_dur_dtsum_ms=15000
            # pero slice_max_dt_ms=0.001 y slice_frames_n=150 (imposible: 150 * 0.001 = 0.15 << 15000)
            bpath = pdir / "samples" / "bridge.jsonl"
            bridge_rows = f03_common.read_jsonl(bpath)
            
            # Encontrar op_ids de job_read desde los eventos enq
            job_read_op_ids = set()
            for r in bridge_rows:
                if r.get("ev") == "enq" and r.get("verb") == "job_read":
                    job_read_op_ids.add(r.get("op_id"))
            
            new_rows = []
            for r in bridge_rows:
                if r.get("ev") == "result" and r.get("op_id") in job_read_op_ids:
                    res = r.get("result", {})
                    if res.get("read", {}).get("has") == ["payload"]:
                        try:
                            unp = wire.unpack_payload(res["read"])
                            for row in unp["rows"]:
                                if float(row.get("row_kind_n", -1)) in (s_tiempo_eval.ROW_KIND_PERIODIC, s_tiempo_eval.ROW_KIND_FINAL):
                                    row["slice_dur_dtsum_ms"] = 15000.0
                                    row["slice_max_dt_ms"] = 0.001
                                    row["slice_frames_n"] = 150.0
                            new_read = _pack(
                                num={"page_n": unp["num"]["page_n"], "page_size_n": unp["num"]["page_size_n"],
                                     "pages_n": unp["num"]["pages_n"], "rows_total_n": unp["num"]["rows_total_n"],
                                     "truncated_b": unp["num"]["truncated_b"]},
                                str_map=unp["str"],
                                rows=unp["rows"],
                                ncol=unp["ncol"],
                                scol=unp["scol"],
                            )
                            new_read["has"] = ["payload"]
                            res["read"] = new_read
                            res_obj = dict(res)
                            res_bytes = json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
                            r["body_len"] = len(res_bytes)
                            r["result"] = res_obj
                        except ValueError:
                            pass
                    new_rows.append(r)
                else:
                    new_rows.append(r)
            bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in new_rows) + "\n", encoding="utf-8")

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0, "BLOQ 5: cobertura temporal imposible deberia fallar")
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            self.assertEqual(by_id["ENV-02"], "fail")

    # --- Ronda 3: PASA falsos que reprodujo Sol sobre fe34542 (_encargo/sol_oraculo_final_fe34542.md). Cada prueba ---
    # --- falla con el evaluador de fe34542 (da PASA) y pasa con el actual. La negativa mixta del BLOQ 6 de la r1   ---
    # --- se separa en dos casos aislados, cada uno con su causa (r16a y r16b).                                       ---

    def _assert_only(self, verdict: dict, cid: str, status: str, detail: str) -> None:
        """Solo `cid` sale de pass, con ese estado y ese detalle exactos; los otros cinco checks pasan."""
        by_id = _checks_by_id(verdict)
        self.assertEqual(by_id[cid], (status, detail), by_id)
        for other in s_tiempo_eval.CHECK_IDS:
            if other != cid:
                self.assertEqual(by_id[other][0], "pass", f"{other} no aislado: {by_id}")
        self.assertEqual(verdict["exit_code"], 1 if status == "fail" else 2, by_id)

    def test_neg_r3_r11_single_restored_read_cannot_credit_three_restorations(self) -> None:
        """R1.1 (BLOQ): sin las lecturas restauradas de nubes y niebla, y con la marca set_tick_ms, el tick_ms y el
        contador de sus env_set de restauracion igualados a los de lluvia, la unica lectura restaurada de lluvia
        acreditaba las tres restauraciones y la parte daba PASA (la busqueda llegaba hasta el final de la traza).
        Ahora cada busqueda acaba en el cambio siguiente, asi que nubes se queda sin lectura propia (ENV-05 missing), y
        la marca y el contador de cada operacion se contrastan con las aplicadas antes (ENV-04 fail)."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_r11"
            ops = _build_synthetic_part(pdir)["ops"]
            rain_rest = _result_num(pdir, ops["rain_rest_set_op_id"])
            forged = {k: rain_rest[k] for k in ("set_tick_ms", "tick_ms", "env_set_count_n")}
            _rewrite_result_nums(pdir, {ops["ov_rest_set_op_id"]: forged, ops["fog_rest_set_op_id"]: forged})
            _drop_ops(pdir, (ops["ov_restored_read_op_id"], ops["fog_restored_read_op_id"]))

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            by_id = _checks_by_id(v)
            self.assertEqual(v["exit_code"], 1, by_id)
            self.assertEqual(by_id["ENV-05"], ("missing", "missing_ov_restored_read_op_id"))
            self.assertEqual(
                by_id["ENV-04"], ("fail", "env_set_count_increment_mismatch_at_ov_rest_set:expected_7_got_11")
            )

    def test_neg_r3_r12_rejections_between_pre_result_and_post_enqueue(self) -> None:
        """R1.2 (BLOQ): los diez rechazos se admitian en pre.enq < h_ms < post.res; Sol los puso en 302551.5, entre el
        encolado (302550) y el resultado (302552) de post, y daba PASA. h_ms y t_ms son el mismo reloj
        (PartContext.now_h_ms() devuelve bridge.now_ms(), f03_common.py:675), asi que ahora tienen que caer entre el
        resultado de pre y el encolado de post. Control: en los dos bordes exactos pasa."""
        variants = (
            ("after_post_enqueue", lambda pre, post, i: post["enq_t_ms"] + 1.5, ("fail", "rejected_gate_outside_pre_post_interval")),
            ("before_pre_result", lambda pre, post, i: pre["res_t_ms"] - 1.0, ("fail", "rejected_gate_outside_pre_post_interval")),
            ("at_both_bounds", lambda pre, post, i: pre["res_t_ms"] if i < 5 else post["enq_t_ms"], None),
        )
        for label, h_of, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r12_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                pre_t = _bridge_times(pdir, ops["pre_op_id"])
                post_t = _bridge_times(pdir, ops["post_op_id"])
                self.assertEqual((pre_t["enq_t_ms"], post_t["enq_t_ms"], post_t["res_t_ms"]), (302300.0, 302550.0, 302552.0))

                def move(rows, h_of=h_of, pre_t=pre_t, post_t=post_t):
                    rej = [r for r in rows if r.get("ev") == "backend_gate" and r.get("decision") == "rejected"]
                    self.assertEqual(len(rej), 10)
                    for i, r in enumerate(rej):
                        r["h_ms"] = h_of(pre_t, post_t, i)

                self._rewrite_scenario(pdir, move)
                v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                if expected is None:
                    self.assertEqual(v["exit_code"], 0, _checks_by_id(v))
                else:
                    self._assert_only(v, "ENV-04", *expected)

    def test_neg_r3_r13_accepted_rows_need_full_request_and_their_own_enqueue(self) -> None:
        """R1.3 (BLOQ): las aceptaciones se comparaban solo en las claves de la solicitud registrada (un subconjunto) y
        sin tiempo ni paso. Las dos reproducciones de Sol daban PASA: quitar fecha y controles conservando los
        fenomenos, y poner todas las aceptaciones en step="S999", h_ms=-1. Ahora exigen la solicitud numerica completa
        del env_set encolado, una decision entre la orden anterior al server y su propio encolado, y el paso del brief de
        su escenario. Cada variante aislada cae por su causa."""
        phenomena = ("overcast", "fog", "rain")

        def accepted(rows):
            return [r for r in rows if r.get("ev") == "backend_gate" and r.get("decision") == "accepted"]

        def only_phenomena(rows):
            for r in accepted(rows):
                r["request"] = {k: v for k, v in r["request"].items() if k in phenomena}

        def s999_and_negative_h(rows):
            for r in accepted(rows):
                r["step"] = "S999"
                r["h_ms"] = -1

        def negative_h_only(rows):
            for r in accepted(rows):
                r["h_ms"] = -1

        def s3_labeled_s4(rows):
            for r in accepted(rows):
                if r.get("step") == "S3":
                    r["step"] = "S4"

        variants = (
            ("only_phenomena", only_phenomena, "accepted_row_without_enqueued_env_set"),
            ("s999_and_negative_h", s999_and_negative_h, "accepted_row_bad_step"),
            ("negative_h_only", negative_h_only, "accepted_row_not_bound_to_its_enqueue_at_preset_a_set_op_id"),
            ("s3_labeled_s4", s3_labeled_s4, "accepted_row_step_mismatch_at_b_set_op_id"),
        )
        for label, fn, detail in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r13_{label}"
                _build_synthetic_part(pdir)
                self._rewrite_scenario(pdir, fn)
                v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self._assert_only(v, "ENV-04", "fail", detail)

    def test_neg_r3_r14_event_witness_must_be_its_own_frame(self) -> None:
        """R1.4 (MEN): en EVENT bastaba un testigo de la rodaja. Sol puso la fila EVENT de tick_ms=76980 con un testigo
        de 76880 y una fecha coherente con ese instante: PASA. Una fila EVENT es un unico frame (brief §3.2(3)), asi que
        ahora su testigo tiene que ser ese mismo frame."""
        cases = s_tiempo_eval.load_cases()
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_r14"
            _build_synthetic_part(pdir, s1_include_event_row=True)
            touched: list[tuple[float, float, int]] = []

            def witness_from_other_frame(row):
                if float(row["row_kind_n"]) != s_tiempo_eval.ROW_KIND_EVENT:
                    return
                w_tick = float(row["tick_ms"]) - 100.0
                row["worst_date_tick_ms"] = w_tick
                # pa_set_tick = 2000.0 en la parte por defecto: fecha coherente con el instante del testigo
                for k, val in _add_minutes_to_date(cases["preset_a"], (w_tick - 2000.0) / 60000.0).items():
                    row[f"worst_{k}"] = val
                touched.append((float(row["tick_ms"]), w_tick, int(float(row["seq_n"]))))

            _rewrite_watch_rows(pdir, witness_from_other_frame)
            self.assertEqual(touched, [(76980.0, 76880.0, 5)])
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self._assert_only(v, "ENV-01", "fail", "event_witness_not_own_frame_at_seq_5")

    def test_neg_r3_r15_slice_duration_bound_without_percentage_margin(self) -> None:
        """R1.5 (BLOQ): la duracion de rodaja se admitia hasta frames * max_dt * 1.05. Sol: 150 frames, maximo 96 ms y
        15000 ms declarados (maximo matematico 14400): PASA. Ahora la unica holgura es el redondeo de la acumulacion en
        float32 de la sonda: 150 * 99.999 (0.15 ms por encima de lo posible) cae; 150 * 99.99999 (0.0015 ms, dentro del
        redondeo de float32 de un acumulador de 15000 ms) pasa."""
        variants = (
            ("sol_96ms", 96.0, ("fail", "slice_dur_exceeds_frame_maxdt_at_frame_170")),
            ("sub_ms_excess", 99.999, ("fail", "slice_dur_exceeds_frame_maxdt_at_frame_170")),
            ("float32_rounding_only", 99.99999, None),
        )
        for label, max_dt, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r15_{label}"
                _build_synthetic_part(pdir)

                def set_max_dt(row, max_dt=max_dt):
                    if float(row["row_kind_n"]) in (s_tiempo_eval.ROW_KIND_PERIODIC, s_tiempo_eval.ROW_KIND_FINAL):
                        row["slice_max_dt_ms"] = max_dt

                _rewrite_watch_rows(pdir, set_max_dt)
                v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                if expected is None:
                    self.assertEqual(v["exit_code"], 0, _checks_by_id(v))
                else:
                    self._assert_only(v, "ENV-02", *expected)

    def test_neg_r3_r16a_s0_convergence_declared_after_its_own_read(self) -> None:
        """R1.6 (BLOQ), caso aislado 1: s0_read leido a 1100 ms declara convergencia a 1999 ms, con integracion
        convergida de 999 ms frente a 100 ms observados y un frame posterior: PASA en fe34542. La guarda de convergencia
        futura ahora esta tambien en S0 (y en check_env_ready)."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_r16a"
            ops = _build_synthetic_part(pdir, s0_delayed_conv_ms=999.0, s0_read_elapsed_ms=100.0)["ops"]
            s0_read = _result_num(pdir, ops["s0_read_op_id"])
            self.assertEqual(
                (s0_read["tick_ms"], s0_read["conv_tick_ms"], s0_read["dtsum_ms"], s0_read["conv_dtsum_ms"]),
                (1100.0, 1999.0, 100.0, 999.0),
            )
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self._assert_only(v, "ENV-00", "fail", "s0_read_conv_outside_observed_interval")

    def test_neg_r3_r16b_env_set_count_contrasted_on_every_read(self) -> None:
        """R1.6 (BLOQ), caso aislado 2: con solo los contadores de s0_set y s0_read a cero, el recuento global de la
        ultima lectura no lo veia: PASA en fe34542. Ahora cada env_set aplicado sube el contador en exactamente 1 y cada
        lectura publica el del ultimo aplicado. Con todos los contadores a cero cae por la misma causa."""
        for label in ("s0_only", "every_set_and_read"):
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r16b_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                if label == "s0_only":
                    targets = (ops["s0_set_op_id"], ops["s0_read_op_id"])
                else:
                    rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                    targets = tuple(
                        r["op_id"] for r in rows if r.get("ev") == "enq" and r.get("verb") in ("env_set", "env_read")
                    )
                _rewrite_result_nums(pdir, {oid: {"env_set_count_n": 0.0} for oid in targets})
                v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self._assert_only(v, "ENV-04", "fail", "env_set_count_increment_mismatch_at_s0_set:expected_1_got_0")

    def test_neg_r3_r16c_check_env_ready_rejects_future_convergence(self) -> None:
        """R1.6 (BLOQ): check_env_ready aceptaba una convergencia posterior a lo que la lectura ya observo (instante,
        frame o integracion). Ahora da not_converged, y ENV-03 cae si b_read declara converger 50 ms despues de leerse."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_r16c"
            ops = _build_synthetic_part(pdir)["ops"]
            bridge_rows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            idx = s_tiempo_eval._index_bridge(bridge_rows)
            b_set, _ = s_tiempo_eval._resolve_op(idx, ops["b_set_op_id"])
            b_read, _ = s_tiempo_eval._resolve_op(idx, ops["b_read_op_id"])
            preset_b = s_tiempo_eval.load_cases()["preset_b"]
            self.assertEqual(s_tiempo_eval.check_env_ready(preset_b, b_read, b_set, b_set), (True, "ok"))
            rn = b_read["payload"]["num"]
            for label, upd in (
                ("conv_tick_after_read", {"conv_tick_ms": float(rn["tick_ms"]) + 50.0}),
                ("conv_frame_after_read", {"conv_frame": float(rn["frame"]) + 1.0}),
                ("conv_dtsum_after_read", {"conv_dtsum_ms": float(rn["dtsum_ms"]) + 1.0}),
                ("conv_frame_before_set", {"conv_frame": float(b_set["payload"]["num"]["frame"]) - 1.0}),
            ):
                with self.subTest(label):
                    mod = s_tiempo_eval._clone_outcome_with_num(b_read, upd)
                    self.assertEqual(s_tiempo_eval.check_env_ready(preset_b, mod, b_set, b_set), (False, "not_converged"))

            # Ronda 6: para que la traza solo tenga este defecto, b_set no converge en su frame (si no, otra convergencia
            # en b_read cambiaria los sellos de la ventana, Sol 2) y b_read declara la suya en su propio frame; la lectura
            # del avance repite esos sellos.
            ids = _env_op_ids(pdir)
            stamps = {"conv_tick_ms": float(rn["tick_ms"]) + 50.0, "conv_dtsum_ms": 0.0, "conv_frame": float(rn["frame"])}
            upd = {
                ops["b_set_op_id"]: {
                    "conv_b": 0.0,
                    "conv_tick_ms": -1.0,
                    "conv_dtsum_ms": -1.0,
                    "conv_frame": -1.0,
                    "overcast_actual": 0.85,
                    "fog_actual": 0.25,
                    "rain_actual": 0.60,
                }
            }
            for oid in ids[ids.index(ops["b_read_op_id"]) : ids.index(ops["partial_set_op_id"])]:
                upd[oid] = dict(stamps)
            _rewrite_result_nums(pdir, upd)
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self._assert_only(v, "ENV-03", "fail", "b_read_check_env_ready_failed")

    def test_neg_r3_stage_isolated_negatives_and_mutants_keep_their_detail(self) -> None:
        """No aflojar (ronda 3): las negativas aisladas por etapa y los seis mutantes de la matriz de Sol sobre fe34542
        siguen cayendo solo por su check y con su detalle exacto (los mutantes, ademas, con su allowed_non_pass)."""

        def s0_actual(pdir, ops):
            _rewrite_result_nums(pdir, {ops["s0_read_op_id"]: {"overcast_actual": 0.50}})

        def s1_weather(pdir, ops):
            seen = []

            def bump(row):
                if float(row["row_kind_n"]) == s_tiempo_eval.ROW_KIND_PERIODIC and not seen:
                    row["ov_max"] = 0.87
                    seen.append(int(float(row["seq_n"])))

            _rewrite_watch_rows(pdir, bump)
            self.assertEqual(seen, [1])

        def s2_copy(pdir, ops):
            def dup(rows):
                rej = [r for r in rows if r.get("ev") == "backend_gate" and r.get("decision") == "rejected"]
                rej[1]["request"] = dict(rej[0]["request"])

            self._rewrite_scenario(pdir, dup)

        def s3_actual(pdir, ops):
            _rewrite_result_nums(pdir, {ops["b_read_op_id"]: {"overcast_actual": 0.17}})

        def s4_forecast(pdir, ops):
            _rewrite_result_nums(pdir, {ops["ov_div_read_op_id"]: {"overcast_forecast": 0.82}})

        stages = (
            ("S0", s0_actual, "ENV-00", "s0_read_actual_mismatch"),
            ("S1_weather", s1_weather, "ENV-02", "slice_extrema_violation_at_seq_1"),
            ("S2", s2_copy, "ENV-04", "rejected_requests_not_fixture_cases_each_once"),
            ("S3", s3_actual, "ENV-03", "b_read_mismatch"),
            ("S4", s4_forecast, "ENV-05", "overcast_div_forecast_mismatch_overcast"),
        )
        for label, alter, cid, detail in stages:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_stage_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                alter(pdir, ops)
                self._assert_only(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), cid, "fail", detail)

        mutant_details = {
            "forecast_only_overcast": "conv_timeout_row",
            "forecast_only_fog": "conv_timeout_row",
            "forecast_only_rain": "conv_timeout_row",
            "time_drift": "row_date_drift_at_seq_1",
            "time_blip": "worst_date_blip_at_seq_1",
            "bypass_range_gate": "invalid_env_set_enqueued_to_bridge",
        }
        self.assertEqual(set(mutant_details), set(s_tiempo_mutants.EXPECTED_MUTANTS))
        for mname, detail in mutant_details.items():
            spec = s_tiempo_mutants.EXPECTED_MUTANTS[mname]
            with self.subTest(mname), tempfile.TemporaryDirectory() as tmp:
                mdir = Path(tmp) / f"mut-{mname}"
                _build_synthetic_part(mdir, fault=mname, include_scenario_summary=False)
                v = s_tiempo_eval.evaluate(mdir, repo_root=REPO_ROOT)
                by_id = _checks_by_id(v)
                self.assertEqual(v["exit_code"], 1, by_id)
                (must_fail,) = spec["must_fail_checks"]
                self.assertEqual(by_id[must_fail], ("fail", detail), by_id)
                for cid in s_tiempo_eval.CHECK_IDS:
                    if cid != must_fail:
                        allowed = ["pass"] + list(spec["allowed_non_pass"].get(cid, []))
                        self.assertIn(by_id[cid][0], allowed, by_id)

    # --- Ronda 4: PASA falsos de la revision de Sol sobre 7a5a5be (_encargo/sol_oraculo_final_7a5a5be.md, S1-S4) y de ---
    # --- la pasada de Claude (_encargo/claude_pass_final.md, C1-C4 y los menores C5-C9). Cada regresion falla con el  ---
    # --- evaluador de 7a5a5be y pasa con el actual; los controles de borde, marcados, pasan con los dos.               ---

    def _assert_checks(self, verdict: dict, expected: dict[str, tuple[str, str]]) -> None:
        """Los checks de `expected` salen con ese estado y ese detalle; los demas, pass; y el exit casa con ellos."""
        by_id = _checks_by_id(verdict)
        for cid in s_tiempo_eval.CHECK_IDS:
            if cid in expected:
                self.assertEqual(by_id[cid], expected[cid], by_id)
            else:
                self.assertEqual(by_id[cid][0], "pass", f"{cid} no deberia caer: {by_id}")
        statuses = {st for st, _ in expected.values()}
        exit_code = 1 if "fail" in statuses else (2 if "missing" in statuses else 0)
        self.assertEqual(verdict["exit_code"], exit_code, by_id)

    def test_neg_r4_s1_c1_requests_and_recipe_checked_against_brief(self) -> None:
        """S1 y C1 (BLOQ): preset_a se reconocia por la hora y los fenomenos y la receta certificada era una constante. Con
        ft_min_s = ft_max_s = 3600 (Sol) o ademas min_dur_s = 3600 (C1 v1, v2) en las ordenes y en sus aceptaciones daba
        PASA certificando [60, 120]; partial_fog con time_mult = 2.0 (v3) o preset_b con 1.3 (v5) tambien. Ahora cada
        env_set de escenario lleva la solicitud del brief en forma efectiva (defectos de interp_s, min_dur_s, ft_min_s y
        ft_max_s; time_mult no tiene defecto, §3.1), y falla el check que acredita ese escenario; applied_time_mult == 1.0
        en todo resultado desde S0 (ENV-01). Controles: omitir interp_s y min_dur_s, que tienen defecto, sigue en PASA y
        publica la receta del brief."""
        cases = s_tiempo_eval.load_cases()

        def deviate(pdir, ops, set_key, case_id, base, extra, drop=()):
            req = {k: float(v) for k, v in base.items() if k not in drop}
            req.update({k: float(v) for k, v in extra.items()})
            _rewrite_enq_num(pdir, ops[set_key], req)
            _rewrite_gate_request(pdir, case_id, req)

        def applied_from(pdir, op_id, factor):
            ids = _env_op_ids(pdir)
            _rewrite_result_nums(pdir, {oid: {"applied_time_mult": factor} for oid in ids[ids.index(op_id) :]})

        bad_ft = {"ft_min_s": 3600.0, "ft_max_s": 3600.0}
        bad_recipe = {"min_dur_s": 3600.0, **bad_ft}

        def sol_ft(pdir, ops):
            deviate(pdir, ops, "preset_a_set_op_id", "preset_a", cases["preset_a"], bad_ft)
            deviate(pdir, ops, "a_clean_set_op_id", "preset_a_clean", cases["preset_a"], bad_ft)

        def c1_v1(pdir, ops):
            deviate(pdir, ops, "preset_a_set_op_id", "preset_a", cases["preset_a"], bad_recipe)
            deviate(pdir, ops, "a_clean_set_op_id", "preset_a_clean", cases["preset_a"], bad_recipe)

        def c1_v2(pdir, ops):
            deviate(pdir, ops, "preset_a_set_op_id", "preset_a", cases["preset_a"], bad_recipe)

        def c1_v3(pdir, ops):
            deviate(pdir, ops, "partial_set_op_id", "partial_fog", cases["partial_fog"], {"time_mult": 2.0})
            applied_from(pdir, ops["partial_set_op_id"], 2.0)

        def c1_v5(pdir, ops):
            deviate(pdir, ops, "b_set_op_id", "preset_b", cases["preset_b"], {"time_mult": 1.3})
            applied_from(pdir, ops["b_set_op_id"], 1.3)

        def s4_div_interp(pdir, ops):
            deviate(pdir, ops, "ov_div_set_op_id", "ov_div", {"overcast": 0.85, "min_dur_s": 600.0}, {"interp_s": 300.0})

        def time_mult_omitted(pdir, ops):
            deviate(pdir, ops, "preset_a_set_op_id", "preset_a", cases["preset_a"], {}, drop=("time_mult",))

        def defaults_omitted(pdir, ops):
            deviate(pdir, ops, "preset_a_set_op_id", "preset_a", cases["preset_a"], {}, drop=("interp_s", "min_dur_s"))
            deviate(pdir, ops, "a_clean_set_op_id", "preset_a_clean", cases["preset_a"], {}, drop=("interp_s", "min_dur_s"))

        both_presets_a = {
            "ENV-02": ("fail", "preset_a_set_request_not_brief"),
            "ENV-03": ("fail", "a_clean_set_request_not_brief"),
        }
        variants = (
            ("sol_ft_3600_preset_a_and_clean", sol_ft, both_presets_a),
            ("c1_v1_min_dur_and_ft_3600_both", c1_v1, both_presets_a),
            ("c1_v2_only_preset_a_set", c1_v2, {"ENV-02": ("fail", "preset_a_set_request_not_brief")}),
            (
                "c1_v3_partial_fog_time_mult_2",
                c1_v3,
                {
                    "ENV-01": ("fail", "applied_time_mult_not_1_at_partial_set"),
                    "ENV-03": ("fail", "partial_set_request_not_brief"),
                },
            ),
            (
                "c1_v5_preset_b_time_mult_1_3",
                c1_v5,
                {
                    "ENV-01": ("fail", "applied_time_mult_not_1_at_b_set"),
                    "ENV-03": ("fail", "b_set_request_not_brief"),
                },
            ),
            ("s4_divergence_interp_300", s4_div_interp, {"ENV-05": ("fail", "ov_div_set_request_not_brief")}),
            ("time_mult_has_no_default", time_mult_omitted, {"ENV-02": ("fail", "preset_a_set_request_not_brief")}),
            ("control_defaults_omitted", defaults_omitted, {}),
        )
        for label, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r4_s1_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                alter(pdir, ops)
                v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                self._assert_checks(v, expected)
                if "ENV-02" in expected:
                    self.assertNotIn("certified_weather_recipe", v["metrics"], "receta publicada sin acreditarla")
                else:
                    self.assertEqual(v["metrics"]["certified_weather_recipe"], s_tiempo_eval.CERTIFIED_WEATHER_RECIPE)

    def test_neg_r4_s2_watch_frames_bound_to_independent_reads(self) -> None:
        """S2 (BLOQ) y C7 (MEN): la cobertura por frames se acreditaba con diferencias entre los frames del propio trabajo.
        Sumar 1000000 al frame de todas las filas de S1 (Sol) daba PASA, y una fila CONV con frame anterior al de
        preset_a_set (C7) tambien. Ahora la fila CONV es el conv_frame que publica s1_end_read, la fila seq 0 es la del
        frame de preset_a_set y todas las filas quedan entre la aplicacion y la lectura de cierre."""

        def frames_plus_1e6(pdir, ops):
            _rewrite_watch_rows(pdir, lambda row: row.__setitem__("frame", float(row["frame"]) + 1000000.0))

        def conv_frame_before_set(pdir, ops, coherent_end_read=False):
            pa_frame = _result_num(pdir, ops["preset_a_set_op_id"])["frame"]

            def f(row):
                if float(row["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV:
                    row["frame"] = pa_frame - 5.0
                elif int(float(row["seq_n"])) == 1:
                    row["slice_frames_n"] = float(row["slice_frames_n"]) + 5.0

            _rewrite_watch_rows(pdir, f)
            if coherent_end_read:
                _rewrite_result_nums(pdir, {ops["s1_end_read_op_id"]: {"conv_frame": pa_frame - 5.0}})

        variants = (
            (
                "sol_frames_plus_1e6",
                frames_plus_1e6,
                {
                    "ENV-01": ("fail", "s1_end_read_before_final_row"),
                    "ENV-02": ("fail", "s1_end_read_conv_frame_mismatch"),
                },
            ),
            ("c7_conv_frame_before_set", conv_frame_before_set, {"ENV-02": ("fail", "s1_end_read_conv_frame_mismatch")}),
            (
                "c7_conv_frame_before_set_with_coherent_end_read",
                lambda p, o: conv_frame_before_set(p, o, coherent_end_read=True),
                # Ronda 6 (Sol 2): s1_end_read declara un primer frame convergido distinto del que declaro preset_a_set en
                # su frame; esa segunda contradiccion la caza ENV-04.
                {
                    "ENV-02": ("fail", "seq0_not_in_preset_a_set_frame"),
                    "ENV-04": ("fail", "env_conv_stamps_changed_at_s1_end_read"),
                },
            ),
        )
        for label, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r4_s2_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r4_s3_s2_reads_convergence_not_after_their_reading(self) -> None:
        """S3 (BLOQ): R1.6 no llegaba a las lecturas de S2. Con pre leida en 302300 y convergencia en 302350, y post
        leida en 302550 y convergencia en 302600 (Sol), daba PASA. Ahora una convergencia que declaren pre o post no
        puede caer despues de su propia lectura (instante, frame e integracion) ni antes de a_clean_set."""

        def sol_pre_and_post(pdir, ops):
            _rewrite_result_nums(
                pdir, {ops["pre_op_id"]: {"conv_tick_ms": 302350.0}, ops["post_op_id"]: {"conv_tick_ms": 302600.0}}
            )

        def post_only(pdir, ops):
            _rewrite_result_nums(pdir, {ops["post_op_id"]: {"conv_tick_ms": 302600.0}})

        def pre_conv_frame_after_read(pdir, ops):
            _rewrite_result_nums(pdir, {ops["pre_op_id"]: {"conv_frame": _result_num(pdir, ops["pre_op_id"])["frame"] + 1.0}})

        variants = (
            ("sol_pre_and_post", sol_pre_and_post, "s2_pre_conv_outside_observed_interval"),
            ("post_only", post_only, "s2_post_conv_outside_observed_interval"),
            ("pre_conv_frame_after_read", pre_conv_frame_after_read, "s2_pre_conv_outside_observed_interval"),
        )
        for label, alter, detail in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r4_s3_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                self.assertEqual(
                    (_result_num(pdir, ops["pre_op_id"])["tick_ms"], _result_num(pdir, ops["post_op_id"])["tick_ms"]),
                    (302300.0, 302550.0),
                )
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), {"ENV-04": ("fail", detail)})

    def test_neg_r4_s4_first_applied_env_set_must_count(self) -> None:
        """S4 (BLOQ): en partida el contador se anclaba en la primera observacion; restando 1 a todos los contadores de
        una parte diag, el primer env_set aplicado publicaba 0 y daba PASA (Sol). Ahora un env_set aplicado nunca
        publica 0 y, en partida, el incremento de s0_set solo se acredita con una observacion anterior a S0 (una env_read
        de ancla); sin ella ENV-04 sale missing. Controles: el contador heredado (+17) con ancla da PASA; con ancla y
        s0_set sin incrementar cae."""

        def offsets(pdir, first_offset, rest_offset):
            ids = _env_op_ids(pdir)
            upd = {}
            for pos, oid in enumerate(ids):
                n = _result_num(pdir, oid)
                upd[oid] = {"env_set_count_n": n["env_set_count_n"] + (first_offset if pos == 0 else rest_offset)}
            _rewrite_result_nums(pdir, upd)

        variants = (
            ("sol_diag_first_applied_zero", False, -1.0, -1.0, {"ENV-04": ("fail", "env_set_count_zero_after_applied_set_at_s0_set")}),
            ("diag_inherited_17_without_anchor", False, 17.0, 17.0, {"ENV-04": ("missing", "env_set_count_unanchored_before_s0")}),
            ("control_diag_inherited_17_with_anchor", True, 17.0, 17.0, {}),
            (
                "control_diag_anchor_but_s0_not_counted",
                True,
                17.0,
                16.0,
                {"ENV-04": ("fail", "env_set_count_increment_mismatch_at_s0_set:expected_18_got_17")},
            ),
        )
        for label, anchor, first_offset, rest_offset, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r4_s4_{label}"
                ops = _build_synthetic_part(pdir, pre_s0_anchor_read=anchor)["ops"]
                _to_build(pdir, "diag")
                # Ronda 6: en partida los job_read en running son obligatorios (brief §4 S1); la parte los lleva.
                _add_running_job_reads(pdir, ops)
                offsets(pdir, first_offset, rest_offset)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r4_c2_set_mark_not_after_own_tick(self) -> None:
        """C2 (BLOQ): la marca set_tick_ms de un env_set no se comparaba con el tick_ms de su propio resultado. Con la marca
        de preset_a_set 600 ms despues de su tick y la integracion contada desde ella, una convergencia real a 1500 ms
        del frame del env_set quedaba en 900 ms: PASA (y lo mismo en S0). Ninguna marca puede ser posterior a la
        lectura de reloj que la publica (E9)."""
        shift = 600.0

        def s1_variant(pdir, ops):
            pa = _result_num(pdir, ops["preset_a_set_op_id"])
            fake_mark = pa["tick_ms"] + shift
            _rewrite_result_nums(pdir, {ops["preset_a_set_op_id"]: {"set_tick_ms": fake_mark, "date_set_tick_ms": fake_mark}})

            def fix_row(row):
                kind = float(row["row_kind_n"])
                if kind == s_tiempo_eval.ROW_KIND_INIT:
                    row["tick_ms"] = fake_mark
                    row["worst_date_tick_ms"] = fake_mark
                row["dtsum_ms"] = max(0.0, float(row["dtsum_ms"]) - shift)
                if kind == s_tiempo_eval.ROW_KIND_CONV:
                    row["slice_dur_dtsum_ms"] = float(row["dtsum_ms"])

            _rewrite_watch_rows(pdir, fix_row)
            end = _result_num(pdir, ops["s1_end_read_op_id"])
            _rewrite_result_nums(
                pdir,
                {
                    ops["s1_end_read_op_id"]: {
                        "set_tick_ms": fake_mark,
                        "date_set_tick_ms": fake_mark,
                        "conv_dtsum_ms": end["conv_dtsum_ms"] - shift,
                        "dtsum_ms": end["dtsum_ms"] - shift,
                    }
                },
            )

        def s0_variant(pdir, ops):
            mark = _result_num(pdir, ops["s0_set_op_id"])["tick_ms"] + shift
            s0r = _result_num(pdir, ops["s0_read_op_id"])
            _rewrite_result_nums(
                pdir,
                {
                    ops["s0_set_op_id"]: {"set_tick_ms": mark, "date_set_tick_ms": mark},
                    ops["s0_read_op_id"]: {
                        "set_tick_ms": mark,
                        "date_set_tick_ms": mark,
                        "conv_tick_ms": mark + 900.0,
                        "dtsum_ms": s0r["dtsum_ms"] - shift,
                    },
                },
            )

        variants = (
            (
                "s1_preset_a_set",
                {"s1_conv_delay_ms": 1500.0},
                s1_variant,
                {
                    "ENV-01": ("fail", "preset_a_set_mark_after_own_tick"),
                    "ENV-02": ("fail", "preset_a_set_mark_after_own_tick"),
                    "ENV-04": ("fail", "env_set_mark_after_own_tick_at_preset_a_set"),
                },
            ),
            (
                "s0_set",
                {"s0_delayed_conv_ms": 900.0, "s0_read_elapsed_ms": 1500.0},
                s0_variant,
                {
                    "ENV-00": ("fail", "s0_set_mark_after_own_tick"),
                    "ENV-04": ("fail", "env_set_mark_after_own_tick_at_s0_set"),
                },
            ),
        )
        for label, kw, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r4_c2_{label}"
                ops = _build_synthetic_part(pdir, **kw)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r4_c3_retroactive_convergence_in_a_window(self) -> None:
        """C3 (BLOQ): b_read sale de poll_env_converged a +1200 ms sin converger y una lectura posterior, a +2000 ms,
        declara convergencia a +500 ms; el oraculo se quedaba con la posterior: PASA. Ahora b_read es la lectura de
        cierre (sin converger pasado el plazo: ENV-03 fail) y ninguna convergencia declarada puede ser anterior a una
        observacion de la misma ventana que aun no habia convergido (ENV-04).

        Ronda 5: b_set publica conv_b = 0 (sin converger en su frame), coherente con un b_read sin converger. Con b_set
        convergido la traza tiene otro defecto, que la regla de la r5 caza antes, en b_read: la convergencia no se deshace
        dentro de la ventana."""
        cases = s_tiempo_eval.load_cases()
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_r4_c3"
            ops = _build_synthetic_part(pdir)["ops"]
            bs = _result_num(pdir, ops["b_set_op_id"])
            br = _result_num(pdir, ops["b_read_op_id"])
            b_tick = bs["tick_ms"]
            _shift_env_ticks_after(pdir, ops["b_read_op_id"], (b_tick + 1200.0) - br["tick_ms"], br["tick_ms"])
            _rewrite_result_nums(
                pdir,
                {
                    ops["b_set_op_id"]: {
                        "conv_b": 0.0,
                        "conv_tick_ms": -1.0,
                        "conv_dtsum_ms": -1.0,
                        "conv_frame": -1.0,
                        "overcast_actual": 0.40,
                    },
                    ops["b_read_op_id"]: {
                        "conv_b": 0.0,
                        "conv_tick_ms": -1.0,
                        "conv_dtsum_ms": -1.0,
                        "conv_frame": -1.0,
                        "tick_ms": b_tick + 1200.0,
                        "dtsum_ms": 1200.0,
                        "frame": bs["frame"] + 12.0,
                        "overcast_actual": 0.40,
                    }
                },
            )
            num = dict(br)
            num.update(
                {
                    "tick_ms": b_tick + 2000.0,
                    "dtsum_ms": 2000.0,
                    "frame": bs["frame"] + 20.0,
                    "conv_b": 1.0,
                    "conv_tick_ms": b_tick + 500.0,
                    "conv_dtsum_ms": 500.0,
                    "conv_frame": bs["frame"] + 5.0,
                }
            )
            num.update(_add_minutes_to_date(cases["preset_b"], 2000.0 / 60000.0))
            tb = _BridgeTraceBuilder(op_nonce="1122334455667788")
            tb.seq = 950
            extra_id = tb.add_op(
                verb="env_read",
                enq_str={"qa_fault": wire.QA_FAULT_NONE},
                enq_num={},
                res_num=num,
                frame_done=int(bs["frame"] + 20.0),
                recv_ms=b_tick + 2000.0,
                done_ms=b_tick + 2000.0,
                t_ms=b_tick + 2000.0,
            )
            bpath = pdir / "samples" / "bridge.jsonl"
            brows = f03_common.read_jsonl(bpath)
            pos = max(i for i, r in enumerate(brows) if r.get("op_id") == ops["b_read_op_id"]) + 1
            _write_jsonl(bpath, brows[:pos] + tb.bridge_rows + brows[pos:])
            ordinal = _env_op_ids(pdir).index(extra_id) + 1

            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self._assert_checks(
                v,
                {
                    "ENV-03": ("fail", "b_read_mismatch"),
                    "ENV-04": ("fail", f"env_conv_before_unconverged_observation_at_env_read_{ordinal}"),
                },
            )

    def test_neg_r4_c4_unconverged_scenario_read_is_fail_not_missing(self) -> None:
        """C4 (MEN): una restauracion o una lectura de S1/S3 que no converge en plazo no se localizaba (el localizador
        exigia conv_b == 1 y el valor) y el check salia missing, o se llevaba otra lectura. Ahora se juzga la lectura de
        cierre de poll_env_converged y un env_set que no converge es fail en el check que acredita su escenario."""

        def make_unconverged(pdir, ops, set_key, read_key, extra, set_extra=None):
            if set_extra:
                _rewrite_result_nums(pdir, {ops[set_key]: set_extra})
            s = _result_num(pdir, ops[set_key])
            r = _result_num(pdir, ops[read_key])
            new_tick = s["tick_ms"] + 1200.0
            _shift_env_ticks_after(pdir, ops[read_key], new_tick - r["tick_ms"], r["tick_ms"])
            own = {"conv_b": 0.0, "conv_tick_ms": -1.0, "conv_dtsum_ms": -1.0, "conv_frame": -1.0, "tick_ms": new_tick,
                   "dtsum_ms": 1200.0}
            own.update(extra)
            _rewrite_result_nums(pdir, {ops[read_key]: own})

        unconv_set = {"conv_b": 0.0, "conv_tick_ms": -1.0, "conv_dtsum_ms": -1.0, "conv_frame": -1.0, "overcast_actual": 0.15}
        variants = (
            (
                "v1_ov_restored_read",
                lambda p, o: make_unconverged(p, o, "ov_rest_set_op_id", "ov_restored_read_op_id", {"overcast_actual": 0.30}, unconv_set),
                {"ENV-05": ("fail", "overcast_restored_not_converged")},
                True,
            ),
            (
                "v2_b_read",
                lambda p, o: make_unconverged(p, o, "b_set_op_id", "b_read_op_id", {"overcast_actual": 0.40}),
                {"ENV-03": ("fail", "b_read_mismatch")},
                False,
            ),
            (
                "v3_a_clean_read",
                lambda p, o: make_unconverged(p, o, "a_clean_set_op_id", "a_clean_read_op_id", {"overcast_actual": 0.40}),
                {"ENV-03": ("fail", "a_clean_read_not_converged")},
                False,
            ),
        )
        for label, alter, expected, isolated in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r4_c4_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                alter(pdir, ops)
                v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                if isolated:
                    self._assert_checks(v, expected)
                else:
                    # Las lecturas posteriores de la ventana conservan su convergencia anterior: ENV-04 la caza aparte (C3)
                    by_id = _checks_by_id(v)
                    self.assertEqual(v["exit_code"], 1, by_id)
                    for cid, want in expected.items():
                        self.assertEqual(by_id[cid], want, by_id)
                    self.assertTrue(by_id["ENV-04"][1].startswith("env_conv_before_unconverged_observation_at_"), by_id)

    def test_neg_r4_c5_s1_end_read_after_final_row_and_terminal_job_read(self) -> None:
        """C5 (MENOR): s1_end_read se admitia hasta 1000 ms antes de la fila FINAL, y encolada antes de drenar las paginas.
        El brief la toma con el trabajo ya terminal (§4 S1): ahora no puede ser anterior a la ultima fila (instante y
        frame) y se encola despues de un job_read que ve el trabajo terminal."""
        cases = s_tiempo_eval.load_cases()

        def before_final(pdir, ops):
            end = _result_num(pdir, ops["s1_end_read_op_id"])
            mark = _result_num(pdir, ops["preset_a_set_op_id"])["set_tick_ms"]
            new_tick = end["tick_ms"] - 900.0
            upd = {"tick_ms": new_tick, "dtsum_ms": end["dtsum_ms"] - 900.0, "frame": end["frame"] - 9.0}
            upd.update(_add_minutes_to_date(cases["preset_a"], (new_tick - mark) / 60000.0))
            _rewrite_result_nums(pdir, {ops["s1_end_read_op_id"]: upd})

        def enqueued_before_pages(pdir, ops):
            bpath = pdir / "samples" / "bridge.jsonl"
            brows = f03_common.read_jsonl(bpath)
            end_id = ops["s1_end_read_op_id"]
            end_rows = [r for r in brows if r.get("op_id") == end_id or end_id in (r.get("op_ids") or [])]
            rest = [r for r in brows if r not in end_rows]
            first_jr = next(i for i, r in enumerate(rest) if r.get("ev") == "enq" and r.get("verb") == "job_read")
            _write_jsonl(bpath, rest[:first_jr] + end_rows + rest[first_jr:])

        variants = (
            (
                "m1_900ms_before_final",
                before_final,
                {
                    "ENV-01": ("fail", "s1_end_read_before_final_row"),
                    "ENV-02": ("fail", "watch_row_outside_set_and_end_read_at_seq_20"),
                },
            ),
            ("enqueued_before_terminal_job_read", enqueued_before_pages, {"ENV-01": ("fail", "s1_end_read_before_terminal_job_read")}),
        )
        for label, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r4_c5_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r4_c6_event_row_before_conv_within_budget_passes(self) -> None:
        """C6 (MENOR), positiva: una fila EVENT antes de CONV, dentro del plazo, daba fail (non_init_row_before_conv) sin
        respaldo del brief (el disparo EVENT de §3.2(3) no se limita a la fase 2). Ahora se acepta y no cuenta para el
        sostenimiento, que empieza en CONV."""
        cases = s_tiempo_eval.load_cases()
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_r4_c6"
            _build_synthetic_part(pdir, s1_conv_delay_ms=500.0)
            rows = _watch_rows(pdir)
            self.assertEqual(float(rows[0]["row_kind_n"]), s_tiempo_eval.ROW_KIND_INIT)
            for row in rows[1:]:
                row["seq_n"] = float(row["seq_n"]) + 1.0
            init = rows[0]
            ev_row = _make_watch_row(
                seq_n=1,
                row_kind_n=s_tiempo_eval.ROW_KIND_EVENT,
                frame=float(init["frame"]) + 2.0,
                tick_ms=float(init["tick_ms"]) + 200.0,
                dtsum_ms=200.0,
                date_dict=cases["preset_a"],
                overcast_actual=0.40,
                fog_actual=0.15,
                rain_actual=0.30,
                slice_frames_n=1.0,
                slice_dur_dtsum_ms=100.0,
                slice_max_dt_ms=100.0,
            )
            _replace_watch_rows(pdir, [rows[0], ev_row] + rows[1:])
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, _checks_by_id(v))

    def test_r4_c9_watch_started_frames_after_conv_counts_from_conv(self) -> None:
        """C9 (MENOR, aviso para la implementacion), control que pasa con los dos evaluadores: env_watch_start arranca
        300 ms despues de preset_a_set, que convergio en su propio frame. La primera rodaja cuenta desde CONV, tambien
        los frames anteriores al arranque, que salen del bufer de seguimiento (N21 frente a la letra de §3.2 watch(2))."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_r4_c9"
            _build_synthetic_part(pdir, s1_watch_start_lag_ms=300.0)
            rows = _watch_rows(pdir)
            self.assertEqual(float(rows[0]["row_kind_n"]), s_tiempo_eval.ROW_KIND_CONV)
            self.assertEqual(float(rows[1]["slice_frames_n"]), float(rows[1]["frame"]) - float(rows[0]["frame"]))
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(v["exit_code"], 0, _checks_by_id(v))

    # --- Ronda 5: revisiones de 1fd7b89 (Sol S1; Claude C1-C5 y C8) ---

    def test_neg_r5_c1_watch_rows_cannot_converge_retroactively(self) -> None:
        """C1 (BLOQ): dentro de las filas de env_watch_start, una fila EVENT (v1) o INIT (v2) anterior a CONV en seq_n pero
        observada a +800 ms (frame +8), con CONV a +300 ms (frame +3), daba PASA: la regla de la r4 solo miraba
        resultados. Ahora las filas no retroceden en frame, tick_ms ni dtsum_ms, y toda convergencia declarada en la
        ventana de preset_a_set (fila CONV o resultado) cae en un frame posterior a toda observacion sin converger, se
        mire en filas o en resultados y tambien en el mismo frame. Controles: EVENT sin converger a +200 ms antes de CONV
        a +300 ms, y EVENT del frame de CONV con sus mismas lecturas, dan PASA."""
        cases = s_tiempo_eval.load_cases()

        def unconv_row(kind, frame, tick, dtsum):
            return _make_watch_row(
                seq_n=0,
                row_kind_n=kind,
                frame=frame,
                tick_ms=tick,
                dtsum_ms=dtsum,
                date_dict=cases["preset_a"],
                overcast_actual=0.50,
                fog_actual=0.15,
                rain_actual=0.30,
                slice_frames_n=1.0,
                slice_dur_dtsum_ms=100.0,
                slice_max_dt_ms=100.0,
            )

        def insert_before_conv(pdir, make_extra):
            rows = _watch_rows(pdir)
            conv_idx = next(i for i, r in enumerate(rows) if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV)
            extra = make_extra(rows[0], rows[conv_idx])
            new_rows = rows[:conv_idx] + [extra] + rows[conv_idx:]
            for i, r in enumerate(new_rows):
                r["seq_n"] = float(i)
            _replace_watch_rows(pdir, new_rows)

        def later_than_conv(kind):
            def alter(pdir, ops):
                insert_before_conv(
                    pdir,
                    lambda init, conv: unconv_row(kind, float(init["frame"]) + 8.0, float(init["tick_ms"]) + 800.0, 800.0),
                )

            return alter

        def event_same_frame_unconverged(pdir, ops):
            insert_before_conv(
                pdir,
                lambda init, conv: unconv_row(
                    s_tiempo_eval.ROW_KIND_EVENT, float(conv["frame"]), float(conv["tick_ms"]), float(conv["dtsum_ms"])
                ),
            )

        def read_unconverged_after_conv_frame(pdir, ops):
            conv = next(r for r in _watch_rows(pdir) if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV)
            num = _result_num(pdir, ops["preset_a_set_op_id"])
            tick = float(conv["tick_ms"]) + 200.0
            num.update(
                {
                    "tick_ms": tick,
                    "dtsum_ms": float(conv["dtsum_ms"]) + 200.0,
                    "frame": float(conv["frame"]) + 2.0,
                    "conv_b": 0.0,
                    "conv_tick_ms": -1.0,
                    "conv_dtsum_ms": -1.0,
                    "conv_frame": -1.0,
                }
            )
            _insert_env_read_after(pdir, ops["watch_op_id"], num, 960)

        def control_event_before_conv(pdir, ops):
            insert_before_conv(
                pdir,
                lambda init, conv: unconv_row(
                    s_tiempo_eval.ROW_KIND_EVENT, float(init["frame"]) + 2.0, float(init["tick_ms"]) + 200.0, 200.0
                ),
            )

        def control_event_same_frame_same_readings(pdir, ops):
            def twin(init, conv):
                ev_row = dict(conv)
                ev_row.update({"row_kind_n": s_tiempo_eval.ROW_KIND_EVENT, "slice_frames_n": 1.0})
                ev_row.update({"slice_dur_dtsum_ms": 100.0, "slice_max_dt_ms": 100.0})
                return ev_row

            insert_before_conv(pdir, twin)

        variants = (
            ("atk11_v1_event_after_conv", later_than_conv(s_tiempo_eval.ROW_KIND_EVENT),
             {"ENV-02": ("fail", "watch_rows_clock_regressed_at_seq_2")}),
            ("atk11_v2_init_after_conv", later_than_conv(s_tiempo_eval.ROW_KIND_INIT),
             {"ENV-02": ("fail", "watch_rows_clock_regressed_at_seq_2")}),
            ("event_same_frame_as_conv_unconverged", event_same_frame_unconverged,
             {"ENV-02": ("fail", "conv_before_unconverged_observation_in_s1_window")}),
            (
                "s1_window_read_unconverged_after_conv_frame",
                read_unconverged_after_conv_frame,
                {
                    "ENV-02": ("fail", "conv_before_unconverged_observation_in_s1_window"),
                    "ENV-04": ("fail", "env_conv_before_unconverged_observation_at_s1_end_read"),
                },
            ),
            ("control_event_before_conv", control_event_before_conv, {}),
            ("control_event_same_frame_same_readings", control_event_same_frame_same_readings, {}),
        )
        for label, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r5_c1_{label}"
                ops = _build_synthetic_part(pdir, s1_conv_delay_ms=300.0)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r5_c2_convergence_strictly_after_an_unconverged_frame(self) -> None:
        """C2 (BLOQ): la r4 admitia una convergencia declarada en el MISMO frame en que una observacion la vio sin converger
        (>=). El nucleo corre el OnTick de las extensiones antes que las ordenes del frame (DSBX_QA_Probe.c:1062,
        :1076-1081 y :1124), asi que el primer frame convergido es estrictamente posterior. ATK-15: sondeo sin converger
        a +990 ms (frame 20), convergencia real a +1100 ms y lectura de cierre que la declara en el frame 20: PASA. v4:
        s0_set sin converger en el frame 10 y s0_read que la declara en el frame 10: PASA. Y la convergencia no se
        deshace dentro de la ventana: pre y post sin converger tras un a_clean_read convergido daban PASA. Control: la
        convergencia declarada donde llego (+1100 ms) sigue cayendo por plazo en ENV-00."""

        def atk15(declared_frame_off, declared_tick_off):
            def alter(pdir, ops):
                s0s = _result_num(pdir, ops["s0_set_op_id"])
                s0r = _result_num(pdir, ops["s0_read_op_id"])
                t0 = s0s["tick_ms"]
                poll = dict(s0r)
                poll.update(
                    {
                        "tick_ms": t0 + 990.0,
                        "dtsum_ms": 990.0,
                        "frame": s0s["frame"] + 10.0,
                        "conv_b": 0.0,
                        "conv_tick_ms": -1.0,
                        "conv_dtsum_ms": -1.0,
                        "conv_frame": -1.0,
                        "overcast_actual": 0.30,
                        "fog_actual": 0.20,
                    }
                )
                _insert_env_read_after(pdir, ops["s0_set_op_id"], poll, 960)
                _rewrite_result_nums(
                    pdir,
                    {
                        ops["s0_read_op_id"]: {
                            "conv_tick_ms": t0 + declared_tick_off,
                            "conv_dtsum_ms": declared_tick_off,
                            "conv_frame": s0s["frame"] + declared_frame_off,
                        }
                    },
                )

            return alter

        def atk11_v4(pdir, ops):
            s0s = _result_num(pdir, ops["s0_set_op_id"])
            _rewrite_result_nums(
                pdir,
                {ops["s0_read_op_id"]: {"conv_tick_ms": s0s["tick_ms"], "conv_dtsum_ms": 0.0, "conv_frame": s0s["frame"]}},
            )

        def s2_reads_unconverged(pdir, ops):
            unconv = {"conv_b": 0.0, "conv_tick_ms": -1.0, "conv_dtsum_ms": -1.0, "conv_frame": -1.0}
            _rewrite_result_nums(pdir, {ops["pre_op_id"]: unconv, ops["post_op_id"]: unconv})

        variants = (
            ("atk15_v1_declared_in_unconverged_poll_frame", {"s0_delayed_conv_ms": 1100.0, "s0_read_elapsed_ms": 1200.0},
             atk15(10.0, 990.0), {"ENV-04": ("fail", "env_conv_before_unconverged_observation_at_s0_read")}),
            ("atk15_control_declared_where_it_arrived", {"s0_delayed_conv_ms": 1100.0, "s0_read_elapsed_ms": 1200.0},
             atk15(11.0, 1100.0), {"ENV-00": ("fail", "s0_read_conv_budget_exceeded")}),
            ("atk11_v4_s0_read_declares_s0_set_frame", {"s0_delayed_conv_ms": 500.0}, atk11_v4,
             {"ENV-04": ("fail", "env_conv_before_unconverged_observation_at_s0_read")}),
            ("s2_reads_unconverged_after_converged_window", {}, s2_reads_unconverged,
             {"ENV-04": ("fail", "env_conv_before_unconverged_observation_at_pre")}),
        )
        for label, kw, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r5_c2_{label}"
                ops = _build_synthetic_part(pdir, **kw)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r5_sol_s1_seq0_is_the_preset_a_set_observation(self) -> None:
        """S1 de Sol (BLOQ): con preset_a_set sin converger (conv_b = 0, sellos a -1, lecturas del ambiente anterior) y la
        primera fila del trabajo CONV en ese mismo frame con las lecturas de preset_a, daba PASA (tambien en la
        agregacion). La fila seq_n = 0 es la observacion de preset_a_set (brief §3.2(6) y watch(2)): INIT si no
        convergio, con su tick, dtsum_ms = 0 y sus mismas lecturas. Positiva honesta: INIT y CONV a +500 ms da PASA."""

        def sol_unconverged_set(pdir, ops):
            _rewrite_result_nums(
                pdir,
                {
                    ops["preset_a_set_op_id"]: {
                        "conv_b": 0.0,
                        "conv_tick_ms": -1.0,
                        "conv_dtsum_ms": -1.0,
                        "conv_frame": -1.0,
                        "overcast_actual": 0.10,
                        "fog_actual": 0.05,
                        "rain_actual": 0.0,
                    }
                },
            )

        def set_readings_differ(pdir, ops):
            _rewrite_result_nums(pdir, {ops["preset_a_set_op_id"]: {"overcast_actual": 0.845}})

        variants = (
            (
                "sol_conv_row_in_unconverged_set_frame",
                {},
                sol_unconverged_set,
                {
                    "ENV-02": ("fail", "seq0_kind_contradicts_preset_a_set"),
                    "ENV-04": ("fail", "env_conv_before_unconverged_observation_at_s1_end_read"),
                },
            ),
            ("seq0_readings_differ_from_set", {}, set_readings_differ, {"ENV-02": ("fail", "seq0_readings_not_preset_a_set")}),
            ("positive_init_then_conv_500ms", {"s1_conv_delay_ms": 500.0}, lambda p, o: None, {}),
        )
        for label, kw, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r5_sol_s1_{label}"
                ops = _build_synthetic_part(pdir, **kw)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r5_c3_watch_frame_rate_against_independent_counter(self) -> None:
        """C3 (BLOQ): N21 se comprobaba contra el frame de las propias filas. Filas PERIODIC/FINAL a 15 (v1) o 20 (v2)
        frames por rodaja, 1 y 1.33 fps, mientras preset_a_set y s1_end_read dicen 10 fps: PASA. El avance de frame de
        las filas entre CONV y FINAL va ahora al menos a la mitad del ritmo del contador independiente; si no, missing
        (como el resto de N21). Control: un servidor lento honesto, a 1 fps tambien en las lecturas, da PASA."""

        def compress(frames_per_slice, max_dt, move_end_read=False):
            def alter(pdir, ops):
                rows = _watch_rows(pdir)
                conv = next(r for r in rows if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV)
                k = 0
                for r in rows:
                    if float(r["row_kind_n"]) in (s_tiempo_eval.ROW_KIND_PERIODIC, s_tiempo_eval.ROW_KIND_FINAL):
                        k += 1
                        r["frame"] = float(conv["frame"]) + frames_per_slice * k
                        r["slice_frames_n"] = float(frames_per_slice)
                        r["slice_max_dt_ms"] = float(max_dt)
                _replace_watch_rows(pdir, rows)
                if move_end_read:
                    _rewrite_result_nums(pdir, {ops["s1_end_read_op_id"]: {"frame": float(rows[-1]["frame"])}})

            return alter

        variants = (
            ("atk12_v1_rows_1fps_reads_10fps", compress(15, 1000.0),
             {"ENV-02": ("missing", "watch_frame_rate_below_independent_counter")}),
            ("atk12_v2_rows_1_33fps_reads_10fps", compress(20, 750.0),
             {"ENV-02": ("missing", "watch_frame_rate_below_independent_counter")}),
            ("control_slow_server_1fps_everywhere", compress(15, 1000.0, move_end_read=True), {}),
        )
        for label, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r5_c3_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r5_c3_partida_rows_anchored_to_running_job_reads(self) -> None:
        """C3 (BLOQ), en partida: cada job_read del trabajo hecho en running ve las filas emitidas hasta su frame_done
        (m_Frame del nucleo, corre despues del OnTick del frame) y ninguna posterior, y esas filas no cambian despues.
        Unas filas con frames que el nucleo aun no habia alcanzado (v1) o reescritas tras leerlas (v2) daban PASA en
        diag. Control: dos job_read en running coherentes con las filas dan PASA. Todas llevan el ancla antes de S0."""

        def running_read(rows, job_id, frame_done, seen, page_n, seq, tamper=None):
            page = [dict(r) for r in rows[page_n * 4 : min(page_n * 4 + 4, seen)]]
            if tamper:
                tamper(page)
            tick = 2000.0 + (frame_done - 20.0) * 100.0
            tb = _BridgeTraceBuilder(op_nonce="1122334455667788")
            tb.seq = seq
            tb.add_op(
                verb="job_read",
                enq_str={"job": job_id},
                enq_num={"page_n": float(page_n)},
                res_str={"job": job_id, "reason": "", "state": "running"},
                res_num={
                    "page_n": float(page_n),
                    "page_size_n": 4.0,
                    "pages_n": float(math.ceil(seen / 4)),
                    "rows_total_n": float(seen),
                    "truncated_b": 0.0,
                },
                res_rows=page,
                ncol=s_tiempo_eval.ENV_WATCH_COLS,
                frame_done=int(frame_done),
                recv_ms=tick,
                done_ms=tick,
                t_ms=tick,
            )
            return tb.bridge_rows

        def add_running(pdir, ops, specs):
            rows = _watch_rows(pdir)
            job_id = None
            for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl"):
                if r.get("ev") == "enq" and r.get("verb") == "job_read":
                    job_id = r["args"]["sv"][r["args"]["sk"].index("job")]
                    break
            new_rows = []
            for k, (frame_done, seen, page_n, tamper) in enumerate(specs):
                new_rows += running_read(rows, job_id, frame_done, seen, page_n, 970 + k, tamper)
            _insert_bridge_after(pdir, ops["watch_op_id"], new_rows)

        def change_row2(page):
            page[2]["overcast_actual"] = 0.70

        variants = (
            ("control_running_reads_coherent", [(480.0, 4, 0, None), (1000.0, 7, 1, None)], {}),
            ("v1_rows_ahead_of_core_frame", [(200.0, 4, 0, None)],
             {"ENV-02": ("fail", "watch_rows_not_anchored_to_running_job_read")}),
            ("v2_rows_changed_after_running_read", [(480.0, 4, 0, change_row2)],
             {"ENV-02": ("fail", "watch_rows_changed_after_running_job_read")}),
        )
        for label, specs, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r5_c3p_{label}"
                ops = _partida_part(pdir)["ops"]
                rows = _watch_rows(pdir)
                self.assertEqual([float(r["frame"]) for r in rows[:5]], [20.0, 170.0, 320.0, 470.0, 620.0])
                add_running(pdir, ops, specs)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r5_c4_partida_envelope_on_every_env_result(self) -> None:
        """C4 (BLOQ): en partida, el tick de los resultados solo se contrastaba con el sobre del nucleo en preset_a_set y
        s1_end_read. Con s0_set (v1) o b_set (v2) publicando tick y marca 600 ms por delante de su done_ms, una
        convergencia real a 1500 ms quedaba a 900 ms de la marca: PASA en diag. Ahora todo resultado env_set/env_read
        cumple |tick_ms - done_ms| <= 50 ms y frame == frame_done (el nucleo los toma en el mismo frame,
        DSBX_QA_Probe.c:356-358 y :1758-1759). Control: la convergencia a 1500 ms sin desplazar cae por plazo en ENV-00;
        la parte honesta, PASA. Todas llevan el ancla antes de S0."""
        shift = 600.0

        def s0_shift(pdir, ops):
            s0s = _result_num(pdir, ops["s0_set_op_id"])
            s0r = _result_num(pdir, ops["s0_read_op_id"])
            mark = s0s["tick_ms"] + shift
            _rewrite_result_nums(
                pdir,
                {
                    ops["s0_set_op_id"]: {"tick_ms": mark, "set_tick_ms": mark, "date_set_tick_ms": mark},
                    ops["s0_read_op_id"]: {
                        "set_tick_ms": mark,
                        "date_set_tick_ms": mark,
                        "conv_dtsum_ms": s0r["conv_dtsum_ms"] - shift,
                        "dtsum_ms": s0r["dtsum_ms"] - shift,
                    },
                },
            )

        def b_shift(pdir, ops):
            bs = _result_num(pdir, ops["b_set_op_id"])
            br = _result_num(pdir, ops["b_read_op_id"])
            real_conv = bs["tick_ms"] + 1500.0
            mark = bs["tick_ms"] + shift
            upd = {
                ops["b_set_op_id"]: {
                    "tick_ms": mark,
                    "set_tick_ms": mark,
                    "date_set_tick_ms": mark,
                    "conv_b": 0.0,
                    "conv_tick_ms": -1.0,
                    "conv_dtsum_ms": -1.0,
                    "conv_frame": -1.0,
                    "overcast_actual": 0.85,
                    "fog_actual": 0.25,
                    "rain_actual": 0.60,
                },
                ops["b_read_op_id"]: {
                    "conv_tick_ms": real_conv,
                    "conv_dtsum_ms": real_conv - mark,
                    "dtsum_ms": br["tick_ms"] - mark,
                    "set_tick_ms": mark,
                    "date_set_tick_ms": mark,
                    "conv_frame": bs["frame"] + 15.0,
                },
            }
            ids = _env_op_ids(pdir)
            for oid in ids[ids.index(ops["b_read_op_id"]) + 1 :]:
                n = _result_num(pdir, oid)
                u = {}
                if n["set_tick_ms"] == bs["set_tick_ms"]:
                    u["set_tick_ms"] = mark
                    if n["conv_b"] == 1.0:
                        u.update({"conv_tick_ms": real_conv, "conv_dtsum_ms": real_conv - mark})
                        u["conv_frame"] = bs["frame"] + 15.0
                    u["dtsum_ms"] = n["dtsum_ms"] - shift
                if n["date_set_tick_ms"] == bs["set_tick_ms"]:
                    u["date_set_tick_ms"] = mark
                if u:
                    upd[oid] = u
            _rewrite_result_nums(pdir, upd)

        def s0_read_frame_ahead(pdir, ops):
            _rewrite_result_nums(pdir, {ops["s0_read_op_id"]: {"frame": _result_num(pdir, ops["s0_read_op_id"])["frame"] + 1.0}})

        s0_kw = {"s0_delayed_conv_ms": 1500.0, "s0_read_elapsed_ms": 1600.0}
        variants = (
            ("control_s0_conv_1500ms", s0_kw, lambda p, o: None, {"ENV-00": ("fail", "s0_read_conv_budget_exceeded")}),
            ("atk13_v1_s0_set_tick_ahead_of_envelope", s0_kw, s0_shift,
             {"ENV-01": ("fail", "tick_done_drift_exceeded_at_s0_set")}),
            ("atk13_v2_b_set_tick_ahead_of_envelope", {"b_read_http_delay_ms": 1600.0}, b_shift,
             {"ENV-01": ("fail", "tick_done_drift_exceeded_at_b_set")}),
            ("s0_read_frame_not_frame_done", {}, s0_read_frame_ahead, {"ENV-01": ("fail", "frame_not_frame_done_at_s0_read")}),
            ("positive_honest_diag", {}, lambda p, o: None, {}),
        )
        for label, kw, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r5_c4_{label}"
                ops = _build_synthetic_part(pdir, pre_s0_anchor_read=True, **kw)["ops"]
                alter(pdir, ops)
                _to_build(pdir, "diag")
                # Ronda 6: en partida los job_read en running son obligatorios (brief §4 S1); la parte los lleva.
                _add_running_job_reads(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r5_c5_divergence_read_declaring_convergence_is_fail(self) -> None:
        """C5 (MEN): la lectura de divergencia de S4 era la primera de su ventana con conv_b == 0; si la sonda declaraba
        convergencia con el fenomeno a mas de 0.10 de su prevision, no se localizaba y ENV-05 salia missing (INCONCLUSO).
        Ahora es la primera lectura de la ventana y, si declara convergencia, ENV-05 es fail.

        Ronda 6: aqui el env_set de divergencia tambien declara convergencia en su frame con el fenomeno alterado lejos de
        su prevision, asi que ademas cae ENV-04 por el predicado de §3.2(6) (env_conv_predicate_not_met)."""

        def conv_b1(prefixes):
            def alter(pdir, ops):
                upd = {}
                for p in prefixes:
                    s = _result_num(pdir, ops[f"{p}_div_set_op_id"])
                    stamps = {"conv_b": 1.0, "conv_tick_ms": s["tick_ms"], "conv_dtsum_ms": 0.0, "conv_frame": s["frame"]}
                    upd[ops[f"{p}_div_set_op_id"]] = stamps
                    upd[ops[f"{p}_div_read_op_id"]] = stamps
                _rewrite_result_nums(pdir, upd)

            return alter

        variants = (
            (
                "atk14_v1_overcast",
                conv_b1(("ov",)),
                {
                    "ENV-04": ("fail", "env_conv_predicate_not_met_at_ov_div_set"),
                    "ENV-05": ("fail", "overcast_div_read_declares_convergence"),
                },
            ),
            (
                "atk14_v2_all_three",
                conv_b1(("ov", "fog", "rain")),
                {
                    "ENV-04": ("fail", "env_conv_predicate_not_met_at_ov_div_set"),
                    "ENV-05": ("fail", "overcast_div_read_declares_convergence"),
                },
            ),
            (
                "fog_only",
                conv_b1(("fog",)),
                {
                    "ENV-04": ("fail", "env_conv_predicate_not_met_at_fog_div_set"),
                    "ENV-05": ("fail", "fog_div_read_declares_convergence"),
                },
            ),
        )
        for label, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r5_c5_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r5_c8_env_set_after_s0_needs_its_gate_row(self) -> None:
        """C8 (MENOR, M3 de la pasada anterior): un env_set valido fuera del escenario, sin fila backend_gate, entre
        a_clean_read y pre, con contador y marcas coherentes, daba PASA: ENV-04 emparejaba cada aceptacion con su enq pero
        no al reves. Desde s0_set todo env_set al server tiene su aceptacion (brief §4: todas pasan por submit_env_set).
        Control: un env_set sin compuerta antes de S0 (el gancho de ensuciado de los e2e) sigue en PASA."""
        cases = s_tiempo_eval.load_cases()

        def extra_set_before_pre(pdir, ops):
            ac = _result_num(pdir, ops["a_clean_read_op_id"])
            pre = _result_num(pdir, ops["pre_op_id"])
            mark = (ac["tick_ms"] + pre["tick_ms"]) / 2.0
            num = dict(ac)
            num.update(
                {
                    "tick_ms": mark,
                    "dtsum_ms": 0.0,
                    "set_tick_ms": mark,
                    "date_set_tick_ms": mark,
                    "conv_tick_ms": mark,
                    "conv_dtsum_ms": 0.0,
                    "conv_frame": ac["frame"],
                    "env_set_count_n": ac["env_set_count_n"] + 1.0,
                }
            )
            tb = _BridgeTraceBuilder(op_nonce="1122334455667788")
            tb.seq = 800
            extra_id = tb.add_op(
                verb="env_set",
                enq_str={"qa_fault": wire.QA_FAULT_NONE},
                enq_num={k: float(v) for k, v in cases["preset_a"].items()},
                res_num=num,
                frame_done=int(ac["frame"]),
                recv_ms=mark,
                done_ms=mark,
                t_ms=mark,
            )
            _insert_bridge_after(pdir, ops["a_clean_read_op_id"], tb.bridge_rows)
            ids = _env_op_ids(pdir)
            upd = {}
            for oid in ids[ids.index(ops["pre_op_id"]) :]:
                n = _result_num(pdir, oid)
                u = {"env_set_count_n": n["env_set_count_n"] + 1.0}
                if oid in (ops["pre_op_id"], ops["post_op_id"]):
                    # Ronda 6 (Sol 2): pre y post repiten los sellos de convergencia del env_set extra, el de su ventana
                    u.update({"set_tick_ms": mark, "date_set_tick_ms": mark, "conv_tick_ms": mark})
                    u.update({"conv_dtsum_ms": 0.0, "conv_frame": ac["frame"]})
                upd[oid] = u
            _rewrite_result_nums(pdir, upd)
            return ids.index(extra_id) + 1

        def dirty_set_before_s0(pdir, ops):
            num = _make_24_scalars(
                date_dict={"year_n": 2026, "month_n": 1, "day_n": 1, "hour_n": 0, "minute_n": 0},
                applied_time_mult=0.0,
                overcast_actual=0.50,
                fog_actual=0.0,
                rain_actual=0.0,
                env_set_count_n=1.0,
                tick_ms=700.0,
                dtsum_ms=0.0,
                frame=7.0,
                set_tick_ms=700.0,
                date_set_tick_ms=-1.0,
                conv_b=1.0,
            )
            tb = _BridgeTraceBuilder(op_nonce="1122334455667788")
            tb.seq = 810
            tb.add_op(
                verb="env_set",
                enq_str={"qa_fault": wire.QA_FAULT_NONE},
                enq_num={"overcast": 0.50},
                res_num=num,
                frame_done=7,
                recv_ms=700.0,
                done_ms=700.0,
                t_ms=700.0,
            )
            bpath = pdir / "samples" / "bridge.jsonl"
            brows = f03_common.read_jsonl(bpath)
            pos = min(i for i, r in enumerate(brows) if r.get("op_id") == ops["s0_set_op_id"])
            _write_jsonl(bpath, brows[:pos] + tb.bridge_rows + brows[pos:])
            ids = _env_op_ids(pdir)
            upd = {oid: {"env_set_count_n": _result_num(pdir, oid)["env_set_count_n"] + 1.0} for oid in ids[1:]}
            _rewrite_result_nums(pdir, upd)
            return None

        for label, alter in (("m3_extra_env_set_before_s2", extra_set_before_pre), ("control_dirty_set_before_s0", dirty_set_before_s0)):
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r5_c8_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                ordinal = alter(pdir, ops)
                expected = {} if ordinal is None else {"ENV-04": ("fail", f"env_set_without_gate_row_at_env_set_{ordinal}")}
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r5_env_set_declares_convergence_in_its_own_frame(self) -> None:
        """Ronda 5, regla general de C1/C2 sobre los propios env_set: si un env_set declara convergencia, la declara en su
        frame (brief §3.2(6): conv_frame == frame, conv_tick_ms == set_tick_ms, conv_dtsum_ms == 0.0). Con s0_set
        declarandola un frame antes de si mismo, o preset_a_set dos frames despues, daba PASA."""

        def s0_before_itself(pdir, ops):
            _rewrite_result_nums(pdir, {ops["s0_set_op_id"]: {"conv_frame": _result_num(pdir, ops["s0_set_op_id"])["frame"] - 1.0}})

        def pa_in_future(pdir, ops):
            pa = _result_num(pdir, ops["preset_a_set_op_id"])
            upd = {"conv_frame": pa["frame"] + 2.0, "conv_tick_ms": pa["tick_ms"] + 200.0, "conv_dtsum_ms": 200.0}
            _rewrite_result_nums(pdir, {ops["preset_a_set_op_id"]: upd})

        variants = (
            ("s0_set_conv_frame_before_itself", s0_before_itself, {"ENV-04": ("fail", "env_set_conv_not_in_own_frame_at_s0_set")}),
            ("preset_a_set_conv_in_future_frame", pa_in_future,
             {"ENV-04": ("fail", "env_set_conv_not_in_own_frame_at_preset_a_set")}),
        )
        for label, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r5_own_{label}"
                ops = _build_synthetic_part(pdir)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_r5_counter_anchor_amendment_in_partida(self) -> None:
        """Enmienda del orquestador (2026-11-17, brief §4 S0 y su seccion final), control que pasa con los dos
        evaluadores: en retail y diag, la parte honesta con la env_read de ancla antes de S0 da PASA, tambien con el
        contador heredado de partes anteriores (+17); sin ancla da INCONCLUSO solo por su regla, ENV-04 missing
        env_set_count_unanchored_before_s0, con los otros cinco checks en pass: nunca FALLA."""

        def inherit(pdir, offset):
            if offset:
                ids = _env_op_ids(pdir)
                _rewrite_result_nums(
                    pdir, {oid: {"env_set_count_n": _result_num(pdir, oid)["env_set_count_n"] + offset} for oid in ids}
                )

        for build in ("diag", "retail"):
            for offset in (0.0, 17.0):
                for anchor in (True, False):
                    label = f"{build}_inherited_{int(offset)}_{'with' if anchor else 'without'}_anchor"
                    with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                        pdir = Path(tmp) / f"run_r5_anchor_{label}"
                        ops = _build_synthetic_part(pdir, pre_s0_anchor_read=anchor)["ops"]
                        _to_build(pdir, build)
                        # Ronda 6: en partida los job_read en running son obligatorios (brief §4 S1).
                        _add_running_job_reads(pdir, ops)
                        inherit(pdir, offset)
                        expected = {} if anchor else {"ENV-04": ("missing", "env_set_count_unanchored_before_s0")}
                        self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    # --- Ronda 6: confirmacion acotada de cf1bffc (_encargo/sol_oraculo_final_cf1bffc.md y claude_pass_final3.md) ---

    def test_neg_r6_conv_declaration_meets_predicate_in_its_own_frame(self) -> None:
        """Sol 1 = Claude 2 (BLOQ): toda declaracion de convergencia cumple el predicado de §3.2(6) (brief:88) con las
        lecturas del frame que la declara: |actual - forecast| <= 0.01 por fenomeno, clima congelado y sin clima de
        mision. Vale para el env_set con conv_b = 1, la env_read con conv_frame == frame y la fila CONV. Daban PASA:
        s0_set y s0_read con overcast_forecast = 0.85 frente a overcast_actual = 0.10 (Sol); s0_set y b_set que declaran
        convergencia en su frame con las lecturas sin converger, y una convergencia real de 1100 ms acreditada como 0 ms
        (atk22); s0_set con weather_frozen_b = 0; ov_rest_set sin converger; una env_read y una fila CONV con la prevision
        apartada del actual."""

        def sol_s0_forecast_apart(pdir, ops):
            _rewrite_result_nums(
                pdir, {ops["s0_set_op_id"]: {"overcast_forecast": 0.85}, ops["s0_read_op_id"]: {"overcast_forecast": 0.85}}
            )

        def set_declares_own_frame(set_key, read_keys, readings):
            def alter(pdir, ops):
                s = _result_num(pdir, ops[set_key])
                stamps = {"conv_b": 1.0, "conv_tick_ms": s["tick_ms"], "conv_dtsum_ms": 0.0, "conv_frame": s["frame"]}
                upd = {ops[set_key]: {**readings, **stamps}}
                for rk in read_keys:
                    upd[ops[rk]] = dict(stamps)
                _rewrite_result_nums(pdir, upd)

            return alter

        def b_set_unconverged_readings(pdir, ops):
            ids = _env_op_ids(pdir)
            window = ids[ids.index(ops["b_set_op_id"]) + 1 : ids.index(ops["partial_set_op_id"])]
            s = _result_num(pdir, ops["b_set_op_id"])
            stamps = {"conv_b": 1.0, "conv_tick_ms": s["tick_ms"], "conv_dtsum_ms": 0.0, "conv_frame": s["frame"]}
            upd = {ops["b_set_op_id"]: {"overcast_actual": 0.85, "fog_actual": 0.25, "rain_actual": 0.60, **stamps}}
            for oid in window:
                upd[oid] = dict(stamps)
            _rewrite_result_nums(pdir, upd)

        def conv_row_forecast_apart(pdir, ops):
            rows = _watch_rows(pdir)
            for row in rows:
                if float(row["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV:
                    row["overcast_forecast"] = 0.70
            _replace_watch_rows(pdir, rows)

        variants = (
            ("sol_s0_forecast_apart_from_actual", {}, sol_s0_forecast_apart,
             {"ENV-04": ("fail", "env_conv_predicate_not_met_at_s0_set")}),
            (
                "atk22_s0_set_declares_with_readings_unconverged",
                {"s0_delayed_conv_ms": 1100.0, "s0_read_elapsed_ms": 1200.0},
                set_declares_own_frame("s0_set_op_id", ("s0_read_op_id",), {}),
                {"ENV-04": ("fail", "env_conv_predicate_not_met_at_s0_set")},
            ),
            ("atk22_s0_set_weather_not_frozen", {}, lambda p, o: _rewrite_result_nums(p, {o["s0_set_op_id"]: {"weather_frozen_b": 0.0}}),
             {"ENV-04": ("fail", "env_conv_predicate_not_met_at_s0_set")}),
            ("atk22_b_set_declares_with_readings_unconverged", {"b_read_http_delay_ms": 1200.0}, b_set_unconverged_readings,
             {"ENV-04": ("fail", "env_conv_predicate_not_met_at_b_set")}),
            ("atk22_ov_rest_set_unconverged", {}, lambda p, o: _rewrite_result_nums(p, {o["ov_rest_set_op_id"]: {"overcast_actual": 0.15}}),
             {"ENV-04": ("fail", "env_conv_predicate_not_met_at_ov_rest_set")}),
            (
                "s0_read_declares_its_own_frame_with_forecast_apart",
                {"s0_delayed_conv_ms": 500.0, "s0_read_elapsed_ms": 500.0},
                lambda p, o: _rewrite_result_nums(p, {o["s0_read_op_id"]: {"fog_forecast": 0.07}}),
                {"ENV-04": ("fail", "env_conv_predicate_not_met_at_s0_read")},
            ),
            ("conv_row_forecast_apart_from_actual", {"s1_conv_delay_ms": 300.0}, conv_row_forecast_apart,
             {"ENV-02": ("fail", "conv_row_predicate_not_met")}),
            ("positive_declared_where_the_readings_converge", {"s0_delayed_conv_ms": 500.0, "s0_read_elapsed_ms": 500.0},
             lambda p, o: None, {}),
        )
        for label, kw, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r6_pred_{label}"
                ops = _build_synthetic_part(pdir, **kw)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r6_conv_stamps_constant_until_next_env_set(self) -> None:
        """Sol 2 (BLOQ) y MENOR de Claude: conv_frame, conv_tick_ms y conv_dtsum_ms son los del primer frame convergido y no
        cambian hasta el siguiente env_set aplicado. Con s0_set convergido en el frame 10 y s0_read declarando el 11
        (+100 ms), daba PASA (Sol); y b_read con otro tick e integracion que b_set (atk23), o post con otros sellos que
        a_clean_read. La positiva sana, que los cambiaba en la ventana de b_set, ya los repite. Control honesto: b_set sin
        converger, convergencia local a +400 ms y lectura HTTP a +1200 ms, con los mismos sellos en toda la ventana."""

        def sol_s0_read(pdir, ops):
            s0s = _result_num(pdir, ops["s0_set_op_id"])
            upd = {"conv_frame": s0s["frame"] + 1.0, "conv_tick_ms": s0s["tick_ms"] + 100.0, "conv_dtsum_ms": 100.0}
            _rewrite_result_nums(pdir, {ops["s0_read_op_id"]: upd})

        def atk23_b_read(pdir, ops):
            bs = _result_num(pdir, ops["b_set_op_id"])
            upd = {"conv_tick_ms": bs["tick_ms"] + 900.0, "conv_dtsum_ms": 900.0, "conv_frame": bs["frame"]}
            _rewrite_result_nums(pdir, {ops["b_read_op_id"]: upd})

        def post_other_stamps(pdir, ops):
            ac = _result_num(pdir, ops["a_clean_set_op_id"])
            upd = {"conv_tick_ms": ac["tick_ms"] + 50.0, "conv_dtsum_ms": 50.0, "conv_frame": ac["frame"] + 1.0}
            _rewrite_result_nums(pdir, {ops["post_op_id"]: upd})

        def honest_b_set_unconverged(pdir, ops):
            bs = _result_num(pdir, ops["b_set_op_id"])
            ids = _env_op_ids(pdir)
            stamps = {"conv_b": 1.0, "conv_tick_ms": bs["tick_ms"] + 400.0, "conv_dtsum_ms": 400.0, "conv_frame": bs["frame"] + 4.0}
            upd = {
                ops["b_set_op_id"]: {
                    "conv_b": 0.0,
                    "conv_tick_ms": -1.0,
                    "conv_dtsum_ms": -1.0,
                    "conv_frame": -1.0,
                    "overcast_actual": 0.85,
                    "fog_actual": 0.25,
                    "rain_actual": 0.60,
                }
            }
            for oid in ids[ids.index(ops["b_read_op_id"]) : ids.index(ops["partial_set_op_id"])]:
                upd[oid] = dict(stamps)
            _rewrite_result_nums(pdir, upd)

        variants = (
            ("sol_s0_read_moves_the_first_convergence", {}, sol_s0_read,
             {"ENV-04": ("fail", "env_conv_stamps_changed_at_s0_read")}),
            ("atk23_b_read_other_tick_and_integration", {"b_read_http_delay_ms": 1200.0}, atk23_b_read,
             {"ENV-04": ("fail", "env_conv_stamps_changed_at_b_read")}),
            ("post_other_stamps_than_a_clean_read", {}, post_other_stamps,
             {"ENV-04": ("fail", "env_conv_stamps_changed_at_post")}),
            ("positive_healthy_part_repeats_stamps", {}, lambda p, o: None, {}),
            ("honest_b_set_unconverged_conv_400ms_read_1200ms", {"b_read_http_delay_ms": 1200.0}, honest_b_set_unconverged, {}),
        )
        for label, kw, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r6_stamps_{label}"
                ops = _build_synthetic_part(pdir, **kw)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r6_partida_running_job_reads_are_mandatory(self) -> None:
        """Claude 1 (BLOQ): en partida el ancla de las filas a los job_read en running era opcional. Sin ellos, filas
        numeradas por un muestreador a 5 o 6 fps frente a los 10 fps del contador daban PASA en diag (atk21 v1 y v2), y la
        honesta sin ellos tambien. El brief (§4 S1, :110) manda la pagina 0 cada 5000 ms mientras el trabajo corre: cada
        rodaja tiene al menos uno o ENV-02 sale missing. Con ellos, las filas a 5-6 fps caen (fail), y tambien las filas
        fabricadas al arrancar el trabajo (ctl4). Positiva: la honesta con un job_read cada 5 s, sin sim_*."""

        def compress(frames_per_slice, max_dt):
            def alter(pdir):
                rows = _watch_rows(pdir)
                conv = next(r for r in rows if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV)
                k = 0
                for r in rows:
                    if float(r["row_kind_n"]) in (s_tiempo_eval.ROW_KIND_PERIODIC, s_tiempo_eval.ROW_KIND_FINAL):
                        k += 1
                        r["frame"] = float(conv["frame"]) + frames_per_slice * k
                        r["slice_frames_n"] = float(frames_per_slice)
                        r["slice_max_dt_ms"] = float(max_dt)
                _replace_watch_rows(pdir, rows)

            return alter

        def one_read_sees_all_rows(pdir, ops):
            rows = _watch_rows(pdir)
            pa = _result_num(pdir, ops["preset_a_set_op_id"])
            job_id = next(
                r["args"]["sv"][r["args"]["sk"].index("job")]
                for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                if r.get("ev") == "enq" and r.get("verb") == "job_read"
            )
            tb = _BridgeTraceBuilder(op_nonce="1122334455667788")
            tb.seq = 880
            tick = float(pa["tick_ms"]) + 5100.0
            tb.add_op(
                verb="job_read",
                enq_str={"job": job_id},
                enq_num={"page_n": 0.0},
                res_str={"job": job_id, "reason": "", "state": "running"},
                res_num={"page_n": 0.0, "pages_n": float(math.ceil(len(rows) / 4)), "rows_total_n": float(len(rows))},
                res_rows=[dict(r) for r in rows[:4]],
                ncol=s_tiempo_eval.ENV_WATCH_COLS,
                frame_done=int(float(pa["frame"]) + 51.0),
                recv_ms=tick,
                done_ms=tick,
                t_ms=tick,
            )
            _insert_bridge_after(pdir, ops["watch_op_id"], tb.bridge_rows)

        missing = {"ENV-02": ("missing", "running_job_read_missing_before_seq_1")}
        anchored = {"ENV-02": ("fail", "watch_rows_not_anchored_to_running_job_read")}
        variants = (
            ("atk21_v1_rows_5fps_without_running_reads", compress(75.0, 200.0), "none", missing),
            ("atk21_v2_rows_6fps_without_running_reads", compress(90.0, 170.0), "none", missing),
            ("atk21_ctl1_honest_without_running_reads", None, "none", missing),
            ("honest_running_reads_only_first_minute", None, "first_minute",
             {"ENV-02": ("missing", "running_job_read_missing_before_seq_5")}),
            ("atk21_ctl3_rows_5fps_with_running_reads", compress(75.0, 200.0), "every_5s", anchored),
            ("rows_6fps_with_running_reads", compress(90.0, 170.0), "every_5s", anchored),
            ("atk21_ctl4_rows_fabricated_at_start", None, "sees_all", anchored),
            ("positive_running_reads_every_5s", None, "every_5s", {}),
        )
        for label, alter_rows, running, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r6_running_{label}"
                ops = _build_synthetic_part(pdir, pre_s0_anchor_read=True)["ops"]
                if alter_rows:
                    alter_rows(pdir)
                _to_build(pdir, "diag")
                if running == "every_5s":
                    self.assertEqual(_add_running_job_reads(pdir, ops), 59)
                elif running == "first_minute":
                    _add_running_job_reads(pdir, ops, until_ms=60000.0)
                elif running == "sees_all":
                    one_read_sees_all_rows(pdir, ops)
                sim_args = [
                    k
                    for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                    if r.get("ev") == "enq"
                    for k in (r.get("args") or {}).get("nk") or []
                    if str(k).startswith("sim_")
                ]
                self.assertEqual(sim_args, [])
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r6_conv_b_and_booleans_in_domain(self) -> None:
        """Claude 3 (BLOQ): conv_b fuera de {0, 1} apagaba C1 y C2. En S3, b_set y un sondeo con conv_b = -1 (v1), o el
        sondeo con 0.667 (v2), y la convergencia sellada en el frame del sondeo, daban PASA; en S0, un sondeo con 0.5
        (m3). Ahora conv_b, weather_frozen_b y mission_weather_b valen 0 o 1 en todo resultado, y los _b de las filas
        tambien; y todo conv_b distinto de 1 cuenta como observacion sin converger (tambien frente a las filas)."""

        def atk24(conv_b_set, conv_b_poll):
            def alter(pdir, ops):
                bs = _result_num(pdir, ops["b_set_op_id"])
                br = _result_num(pdir, ops["b_read_op_id"])
                t0, f0 = bs["tick_ms"], bs["frame"]
                upd = {
                    ops["b_set_op_id"]: {
                        "conv_b": conv_b_set,
                        "conv_tick_ms": -1.0,
                        "conv_dtsum_ms": -1.0,
                        "conv_frame": -1.0,
                        "overcast_actual": 0.85,
                        "fog_actual": 0.25,
                        "rain_actual": 0.60,
                    }
                }
                declared = {"conv_b": 1.0, "conv_tick_ms": t0 + 990.0, "conv_dtsum_ms": 990.0, "conv_frame": f0 + 10.0}
                ids = _env_op_ids(pdir)
                for oid in ids[ids.index(ops["b_read_op_id"]) : ids.index(ops["partial_set_op_id"])]:
                    upd[oid] = dict(declared)
                _rewrite_result_nums(pdir, upd)
                poll = dict(br)
                poll.update(
                    {
                        "tick_ms": t0 + 990.0,
                        "dtsum_ms": 990.0,
                        "frame": f0 + 10.0,
                        "conv_b": conv_b_poll,
                        "conv_tick_ms": -1.0,
                        "conv_dtsum_ms": -1.0,
                        "conv_frame": -1.0,
                        "overcast_actual": 0.50,
                        "fog_actual": 0.10,
                        "rain_actual": 0.30,
                    }
                )
                poll_id = _insert_env_read_after(pdir, ops["b_set_op_id"], poll, 960)
                return _env_op_ids(pdir).index(poll_id) + 1

            return alter

        def m3_s0_poll(pdir, ops):
            s0s = _result_num(pdir, ops["s0_set_op_id"])
            s0r = _result_num(pdir, ops["s0_read_op_id"])
            t0 = s0s["tick_ms"]
            poll = dict(s0r)
            poll.update(
                {
                    "tick_ms": t0 + 990.0,
                    "dtsum_ms": 990.0,
                    "frame": s0s["frame"] + 10.0,
                    "conv_b": 0.5,
                    "conv_tick_ms": -1.0,
                    "conv_dtsum_ms": -1.0,
                    "conv_frame": -1.0,
                    "overcast_actual": 0.30,
                    "fog_actual": 0.20,
                }
            )
            poll_id = _insert_env_read_after(pdir, ops["s0_set_op_id"], poll, 960)
            upd = {"conv_tick_ms": t0 + 990.0, "conv_dtsum_ms": 990.0, "conv_frame": s0s["frame"] + 10.0}
            _rewrite_result_nums(pdir, {ops["s0_read_op_id"]: upd})
            return _env_op_ids(pdir).index(poll_id) + 1

        def s1_poll_half_after_conv(pdir, ops):
            conv = next(r for r in _watch_rows(pdir) if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV)
            num = _result_num(pdir, ops["preset_a_set_op_id"])
            num.update(
                {
                    "tick_ms": float(conv["tick_ms"]) + 200.0,
                    "dtsum_ms": float(conv["dtsum_ms"]) + 200.0,
                    "frame": float(conv["frame"]) + 2.0,
                    "conv_b": 0.5,
                    "conv_tick_ms": -1.0,
                    "conv_dtsum_ms": -1.0,
                    "conv_frame": -1.0,
                }
            )
            poll_id = _insert_env_read_after(pdir, ops["watch_op_id"], num, 960)
            return _env_op_ids(pdir).index(poll_id) + 1

        def pre_conv_event_mission_half(pdir, ops):
            cases = s_tiempo_eval.load_cases()
            rows = _watch_rows(pdir)
            init = rows[0]
            ev_row = _make_watch_row(
                seq_n=1,
                row_kind_n=s_tiempo_eval.ROW_KIND_EVENT,
                frame=float(init["frame"]) + 1.0,
                tick_ms=float(init["tick_ms"]) + 100.0,
                dtsum_ms=100.0,
                date_dict=cases["preset_a"],
                overcast_actual=0.40,
                fog_actual=0.15,
                rain_actual=0.30,
                mission_weather_b=0.5,
                slice_frames_n=1.0,
                slice_dur_dtsum_ms=100.0,
                slice_max_dt_ms=100.0,
            )
            new_rows = [rows[0], ev_row] + rows[1:]
            for i, r in enumerate(new_rows):
                r["seq_n"] = float(i)
            _replace_watch_rows(pdir, new_rows)
            return None

        variants = (
            ("atk24_v1_conv_b_minus_one", {"b_read_http_delay_ms": 1200.0}, atk24(-1.0, -1.0),
             lambda n: {"ENV-04": ("fail", "env_boolean_out_of_domain_at_b_set")}),
            ("atk24_v2_poll_conv_b_0_667", {"b_read_http_delay_ms": 1200.0}, atk24(0.0, 0.667),
             lambda n: {"ENV-04": ("fail", f"env_boolean_out_of_domain_at_env_read_{n}")}),
            ("m3_s0_poll_conv_b_half", {"s0_delayed_conv_ms": 1100.0, "s0_read_elapsed_ms": 1200.0}, m3_s0_poll,
             lambda n: {"ENV-04": ("fail", f"env_boolean_out_of_domain_at_env_read_{n}")}),
            (
                "s1_poll_conv_b_half_after_conv_frame",
                {"s1_conv_delay_ms": 300.0},
                s1_poll_half_after_conv,
                lambda n: {
                    "ENV-02": ("fail", "conv_before_unconverged_observation_in_s1_window"),
                    "ENV-04": ("fail", f"env_boolean_out_of_domain_at_env_read_{n}"),
                },
            ),
            ("pre_conv_event_row_mission_weather_half", {"s1_conv_delay_ms": 300.0}, pre_conv_event_mission_half,
             lambda n: {"ENV-02": ("fail", "watch_row_boolean_out_of_domain_at_seq_1")}),
        )
        for label, kw, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r6_bool_{label}"
                ops = _build_synthetic_part(pdir, **kw)["ops"]
                ordinal = alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected(ordinal))

    def test_neg_r6_sol_s3_partial_advance_measured_from_b_set(self) -> None:
        """MEN 3 de Sol (FALLA falso): S3 exigia 120000 ms tambien desde b_read, y el brief (§4 S3, :117; §5 ENV-03(c))
        solo lo pide desde b_set. Un honesto con b_read a +6100 ms y partial_read a +125300 ms de b_set daba FALLA
        partial_fog_insufficient_tick_advance; ahora PASA, en offline y en diag. Control que no se afloja: partial_read a
        +110300 ms de b_set sigue cayendo por la misma regla."""

        def late_b_read(pdir, ops, partida):
            br = _result_num(pdir, ops["b_read_op_id"])
            upd = {"tick_ms": br["tick_ms"] + 6000.0, "dtsum_ms": br["dtsum_ms"] + 6000.0, "frame": br["frame"] + 60.0}
            _rewrite_result_nums(pdir, {ops["b_read_op_id"]: upd})
            if partida:
                _set_result_envelope(pdir, ops["b_read_op_id"], done_ms=upd["tick_ms"], frame_done=int(upd["frame"]))

        def partial_too_early(pdir, ops):
            br = _result_num(pdir, ops["b_read_op_id"])
            _shift_env_ticks_after(pdir, ops["b_read_op_id"], -15100.0, br["tick_ms"])

        variants = (
            ("sol_honest_b_read_at_6100ms_offline", "offline", lambda p, o: late_b_read(p, o, False), {}),
            ("sol_honest_b_read_at_6100ms_diag", "diag", lambda p, o: late_b_read(p, o, True), {}),
            ("control_partial_read_110300ms_after_b_set", "offline", partial_too_early,
             {"ENV-03": ("fail", "partial_fog_insufficient_tick_advance")}),
        )
        for label, build, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r6_s3_{label}"
                if build == "offline":
                    ops = _build_synthetic_part(pdir)["ops"]
                else:
                    ops = _partida_part(pdir, build=build)["ops"]
                alter(pdir, ops)
                bs = _result_num(pdir, ops["b_set_op_id"])
                br = _result_num(pdir, ops["b_read_op_id"])
                pr = _result_num(pdir, ops["partial_read_op_id"])
                if not expected:
                    self.assertEqual((br["tick_ms"] - bs["tick_ms"], pr["tick_ms"] - bs["tick_ms"]), (6100.0, 125300.0))
                    self.assertLess(pr["tick_ms"] - br["tick_ms"], 120000.0)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r6_coverage_missing_does_not_hide_a_later_fail(self) -> None:
        """MENOR de Claude: dentro de ENV-01 y ENV-02, un missing de cobertura tapaba un fail posterior y el veredicto salia
        INCONCLUSO. m1: filas a 4 fps frente a 10 con job_read en running cada 5 s (el ritmo daba missing antes del
        ancla). m2: diag con s0_read en un frame distinto de su sobre y el reloj del arnes corto (harness_clock_mismatch
        antes del sobre). Y una rodaja sin cobertura completa seguida de otra que no casa con su dtsum_ms. Ahora sale el
        fail (brief §5: missing solo si no hay violacion)."""

        def m1(pdir, ops):
            rows = _watch_rows(pdir)
            conv = next(r for r in rows if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV)
            k = 0
            for r in rows:
                if float(r["row_kind_n"]) in (s_tiempo_eval.ROW_KIND_PERIODIC, s_tiempo_eval.ROW_KIND_FINAL):
                    k += 1
                    r["frame"] = float(conv["frame"]) + 60.0 * k
                    r["slice_frames_n"] = 60.0
                    r["slice_max_dt_ms"] = 250.0
            _replace_watch_rows(pdir, rows)
            _to_build(pdir, "diag")
            _add_running_job_reads(pdir, ops)

        def m2(pdir, ops):
            _to_build(pdir, "diag")
            _add_running_job_reads(pdir, ops)
            s0r = _result_num(pdir, ops["s0_read_op_id"])
            _rewrite_result_nums(pdir, {ops["s0_read_op_id"]: {"frame": s0r["frame"] + 1.0}})
            pa_enq = _bridge_times(pdir, ops["preset_a_set_op_id"])["enq_t_ms"]
            bpath = pdir / "samples" / "bridge.jsonl"
            brows = f03_common.read_jsonl(bpath)
            for r in brows:
                if r.get("ev") == "result" and r.get("op_id") == ops["s1_end_read_op_id"]:
                    r["t_ms"] = pa_enq + 200000.0
            _write_jsonl(bpath, brows)

        def slice_coverage_then_dtsum(pdir, ops):
            def f(row):
                seq = int(float(row["seq_n"]))
                if seq == 3:
                    row["slice_frames_n"] = float(row["slice_frames_n"]) + 1.0
                elif seq == 5:
                    row["slice_dur_dtsum_ms"] = float(row["slice_dur_dtsum_ms"]) - 2.0
                elif seq == 6:
                    row["slice_dur_dtsum_ms"] = float(row["slice_dur_dtsum_ms"]) + 2.0

            _rewrite_watch_rows(pdir, f)

        variants = (
            ("m1_rows_4fps_with_running_reads", m1, {"ENV-02": ("fail", "watch_rows_not_anchored_to_running_job_read")}),
            ("m2_frame_not_frame_done_with_short_harness_clock", m2, {"ENV-01": ("fail", "frame_not_frame_done_at_s0_read")}),
            ("slice_coverage_missing_then_dtsum_mismatch", slice_coverage_then_dtsum,
             {"ENV-02": ("fail", "slice_dur_dtsum_mismatch_at_frame_770")}),
        )
        for label, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r6_cov_{label}"
                ops = _build_synthetic_part(pdir, pre_s0_anchor_read=True)["ops"]
                alter(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    # --- Ronda 7: _encargo/sol_oraculo_final_7b90449.md (BLOQ 1) y claude_pass_conf5.md (MEN atk31, MENOR atk32) ---

    @staticmethod
    def _r7_overshoot_dts(long_frames: list[float], slices_15000: int, final: list[float]) -> list[float]:
        """Frames de S1 (tick y dtsum iguales, sin deriva): una rodaja de 147 frames de 100 ms y uno largo por cada
        elemento de long_frames (el corte llega con el largo, con su exceso sobre 15000 ms), slices_15000 rodajas de 150
        frames de 100 ms y despues los frames de final, hasta FINAL (y unos de sobra que no se usan)."""
        dts: list[float] = []
        for big in long_frames:
            dts += [100.0] * 147 + [float(big)]
        for _ in range(slices_15000):
            dts += [100.0] * 150
        return dts + list(final) + [100.0] * 20

    def _r7_partida_s1(self, pdir: Path, build: str, dt_tick, dt_sum=None, sample_step_ms: float = 15000.0):
        ops = _build_synthetic_part(pdir, pre_s0_anchor_read=True)["ops"]
        _to_build(pdir, build)
        s1 = _r7_rebuild_s1(pdir, ops, dt_tick, dt_sum, sample_step_ms=sample_step_ms)
        return ops, s1

    def test_neg_r7_sol_bloq1_short_final_slice_from_frame_overshoot(self) -> None:
        """Sol BLOQ 1 (INCONCLUSO falso): la r6 pedia un job_read en running dentro de cada rodaja, tambien la que
        acaba en FINAL, que el brief no acota (PERIODIC solo mira dtsum, :97; FINAL, dtsum y tick, :96) y que puede
        durar menos que la cadencia de 5000 ms (:110). Con los frames de Sol, ([100] x 147 + [1000]) x 19 + [100] x 17,
        la ultima rodaja dura 1700 ms y ningun sondeo a 5000k + 100 cae dentro: daba missing
        running_job_read_missing_before_seq_20. Regla: una rodaja mas corta que 5000 ms y un frame (su slice_max_dt_ms)
        no necesita consulta dentro si la ultima en running del mismo trabajo cae a esa ventana de su inicio. Honestas
        que dan PASA: la de Sol en diag y retail; una rodaja final de 4900 ms con sondeos a 5000k; y una de 5500 ms cuyo
        frame de FINAL dura 1000 ms (el frame de la ventana es el de la rodaja, no el medio). Siguen en missing: una
        rodaja final de 6000 ms sin consulta (su gemela con la consulta da PASA), la de 1700 ms con la ultima consulta
        8200 ms antes y la de 1700 ms cuya consulta de cierre es de otro trabajo."""
        sol = self._r7_overshoot_dts([1000.0] * 19, 0, [100.0] * 17)
        final_4900 = self._r7_overshoot_dts([1000.0] * 13 + [800.0] * 2, 4, [100.0] * 49)
        hitch_5500 = self._r7_overshoot_dts([1000.0] * 13 + [700.0], 5, [100.0] * 45 + [1000.0])
        final_6000 = self._r7_overshoot_dts([1000.0] * 12 + [600.0] * 2, 5, [100.0] * 60)
        missing_20 = {"ENV-02": ("missing", "running_job_read_missing_before_seq_20")}

        def in_last_slice(s1):
            lo, hi = s1["rows"][-2]["frame"], s1["rows"][-1]["frame"]
            return lambda frame, _tick: lo <= frame < hi

        def after(ms):
            return lambda s1: (lambda _frame, tick: tick - float(s1["rows"][0]["tick_ms"]) > ms)

        variants = (
            # (etiqueta, build, frames, fase, quitar, otro trabajo, (duracion de la ultima rodaja, su inicio menos la
            # ultima consulta en running), esperado)
            ("sol_diag_final_1700ms_reads_at_5000k_plus_100", "diag", sol, 5100.0, None, None, (1700.0, 3200.0), {}),
            ("sol_retail_final_1700ms_reads_at_5000k_plus_100", "retail", sol, 5100.0, None, None, (1700.0, 3200.0),
             {}),
            ("r7_final_4900ms_reads_at_5000k", "diag", final_4900, 5000.0, None, None, (4900.0, 100.0), {}),
            ("r7_final_5500ms_with_1000ms_final_frame", "retail", hitch_5500, 4200.0, None, None, (5500.0, 300.0), {}),
            ("r7_final_6000ms_with_its_running_read", "diag", final_6000, 5000.0, None, None, None, {}),
            ("r7_final_6000ms_without_running_read", "diag", final_6000, 5000.0, in_last_slice, None, (6000.0, 4000.0),
             missing_20),
            ("r7_final_1700ms_last_running_read_8200ms_before", "diag", sol, 5100.0, after(291000.0), None,
             (1700.0, 8200.0), missing_20),
            ("r7_final_1700ms_closing_read_of_another_job", "retail", sol, 5100.0, None, after(291000.0),
             (1700.0, 8200.0), missing_20),
        )
        for label, build, dts, phase, drop, foreign, shape, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r7_sol_{label}"
                ops, s1 = self._r7_partida_s1(pdir, build, dts)
                marks = _r7_add_running_reads(
                    pdir,
                    ops,
                    s1,
                    phase_ms=phase,
                    drop=drop(s1) if drop else None,
                    foreign=foreign(s1) if foreign else None,
                )
                rows = s1["rows"]
                self.assertEqual(len(rows), 21)
                self.assertEqual(float(rows[-1]["tick_ms"]) - float(rows[0]["tick_ms"]), 300000.0)
                if label.startswith("sol_"):
                    # La reproduccion de Sol: 59 consultas en running, la ultima a +295100 ms.
                    self.assertEqual((len(marks), marks[-1][1] - float(rows[0]["tick_ms"])), (59, 295100.0))
                last_start, last_end = float(rows[-2]["frame"]), float(rows[-1]["frame"])
                if shape is not None:
                    self.assertFalse(any(last_start <= f < last_end for f, _t in marks))
                    before = max(t for f, t in marks if f < last_start)
                    start_tick = float(rows[-2]["tick_ms"])
                    self.assertEqual((float(rows[-1]["tick_ms"]) - start_tick, start_tick - before), shape)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r7_claude_atk31_short_final_slice_from_drift(self) -> None:
        """MEN de Claude (atk31) = Sol BLOQ 1 por la otra causa: si la integracion va por delante del tick, el corte
        20 sale PERIODIC con dtsum >= 300000 ms y tick < 300000 ms, y FINAL llega cuando el tick se pone al dia. A 10
        fps, +100 ms de tick y +100,8 ms de dtsum por frame (deriva del 0,8 %), la ultima rodaja dura 20 frames (2000
        ms); con los sondeos a 5000k + 100 daba missing running_job_read_missing_before_seq_21 y ahora PASA, tambien en
        retail con sondeos a 5000k + 2600. Control que no cambia: la fase de 4100 ms, con un sondeo dentro, ya pasaba.
        Siguen en missing: deriva del 2,05 % (rodajas de 147 frames y ultima de 6000 ms) sin la consulta que cae en ella
        (su gemela con la consulta da PASA); y una sonda que corta cada 4 s, sin consultas o con consultas solo el
        primer minuto. Una rodaja corta no queda exenta: la cadencia tiene que llegar hasta ella."""
        drift_08 = ([100.0] * 3100, [100.8] * 3100)
        drift_205 = ([100.0] * 3100, [102.05] * 3100)
        cut_4s = ([100.0] * 3100, None)

        def in_last_slice(s1):
            lo, hi = s1["rows"][-2]["frame"], s1["rows"][-1]["frame"]
            return lambda frame, _tick: lo <= frame < hi

        variants = (
            # (etiqueta, build, frames, corte, fase, hasta, quitar, filas, esperado)
            ("atk31_v1_drift_0p8_reads_at_5000k_plus_100", "diag", drift_08, 15000.0, 100.0, None, None, 22, {}),
            ("atk31_v2_drift_0p8_reads_at_5000k_plus_4100", "diag", drift_08, 15000.0, 4100.0, None, None, 22, {}),
            ("r7_drift_0p8_retail_reads_at_5000k_plus_2600", "retail", drift_08, 15000.0, 2600.0, None, None, 22, {}),
            ("r7_drift_2p05_final_6000ms_with_its_running_read", "diag", drift_205, 15000.0, 100.0, None, None, 22, {}),
            ("r7_drift_2p05_final_6000ms_without_running_read", "diag", drift_205, 15000.0, 100.0, None, in_last_slice,
             22, {"ENV-02": ("missing", "running_job_read_missing_before_seq_21")}),
            ("r7_cuts_every_4s_without_running_reads", "diag", cut_4s, 4000.0, 100.0, -1.0, None, 76,
             {"ENV-02": ("missing", "running_job_read_missing_before_seq_1")}),
            # Ronda 8: sigue en missing; el detalle pasa de seq_17 a seq_15. La cadencia se mide ahora en los encolados
            # (Sol 2): la rodaja [56000, 60000) no tiene consulta dentro y la siguiente a la de +55100 es la terminal,
            # 245 s despues. La r7 la daba por cubierta, y tambien la de [60000, 64000), donde caia el plazo de la
            # consulta que falta (+60100): mirando solo hacia atras, aceptaba una rodaja que debia tener consulta.
            ("r7_cuts_every_4s_running_reads_only_first_minute", "retail", cut_4s, 4000.0, 100.0, 60000.0, None, 76,
             {"ENV-02": ("missing", "running_job_read_missing_before_seq_15")}),
        )
        for label, build, (dt_tick, dt_sum), step, phase, until, drop, n_rows, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r7_atk31_{label}"
                ops, s1 = self._r7_partida_s1(pdir, build, dt_tick, dt_sum, sample_step_ms=step)
                marks = _r7_add_running_reads(
                    pdir, ops, s1, phase_ms=phase, until_ms=until, drop=drop(s1) if drop else None
                )
                rows = s1["rows"]
                self.assertEqual(len(rows), n_rows)
                if label.startswith("atk31_"):
                    # Las de atk31: 60 consultas en running, cada 5 s desde +100 ms o desde +4100 ms.
                    self.assertEqual(len(marks), 60)
                if step == 15000.0:
                    last_frames = float(rows[-1]["frame"]) - float(rows[-2]["frame"])
                    self.assertEqual(last_frames, 20.0 if dt_sum[0] == 100.8 else 60.0)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r7_env04_missing_does_not_hide_a_later_fail(self) -> None:
        """MENOR de Claude (atk32): las reglas de la r6 sobre los resultados (predicado, sellos y dominio de conv_b)
        viven en la secuencia de ENV-04, que solo se miraba despues de los missing tempranos de S2. Con post sin
        resultado, Sol 1, Sol 2 y m3 daban INCONCLUSO result_timeout. Regla (la de la r6, punto 6, en ENV-04): un
        missing no corta; se anota, se siguen mirando las reglas de fail que no dependen de lo que falta y gana el fail.
        Variantes: pre sin resultado, post solo con etiqueta, una sola lectura en S2 (en diag tambien), una orden de S4
        sin resultado frente a una regla de la compuerta, y el recuento de rechazos de S2, que no necesita pre ni post.
        Controles: la falta sola sigue en missing con su detalle."""

        def sol1(pdir, ops):
            upd = {"overcast_forecast": 0.85}
            _rewrite_result_nums(pdir, {ops["s0_set_op_id"]: dict(upd), ops["s0_read_op_id"]: dict(upd)})

        def sol2(pdir, ops):
            s0s = _result_num(pdir, ops["s0_set_op_id"])
            upd = {"conv_frame": s0s["frame"] + 1.0, "conv_tick_ms": s0s["tick_ms"] + 100.0, "conv_dtsum_ms": 100.0}
            _rewrite_result_nums(pdir, {ops["s0_read_op_id"]: upd})

        def m3(pdir, ops):
            s0s = _result_num(pdir, ops["s0_set_op_id"])
            poll = dict(_result_num(pdir, ops["s0_read_op_id"]))
            poll.update({"tick_ms": s0s["tick_ms"] + 50.0, "dtsum_ms": 50.0, "frame": s0s["frame"], "conv_b": 0.5})
            poll_id = _insert_env_read_after(pdir, ops["s0_set_op_id"], poll, 960)
            return _env_op_ids(pdir).index(poll_id) + 1

        def b_set_unconverged(pdir, ops):
            ids = _env_op_ids(pdir)
            s = _result_num(pdir, ops["b_set_op_id"])
            stamps = {"conv_b": 1.0, "conv_tick_ms": s["tick_ms"], "conv_dtsum_ms": 0.0, "conv_frame": s["frame"]}
            upd = {ops["b_set_op_id"]: {"overcast_actual": 0.85, "fog_actual": 0.25, "rain_actual": 0.60, **stamps}}
            for oid in ids[ids.index(ops["b_set_op_id"]) + 1 : ids.index(ops["partial_set_op_id"])]:
                upd[oid] = dict(stamps)
            _rewrite_result_nums(pdir, upd)

        def b_set_conv_b_minus_one(pdir, ops):
            bs = _result_num(pdir, ops["b_set_op_id"])
            upd = {"conv_b": -1.0, "conv_tick_ms": -1.0, "conv_dtsum_ms": -1.0, "conv_frame": -1.0}
            upd.update({"overcast_actual": 0.85, "fog_actual": 0.25, "rain_actual": 0.60})
            declared = {"conv_b": 1.0, "conv_tick_ms": bs["tick_ms"] + 990.0, "conv_dtsum_ms": 990.0}
            declared["conv_frame"] = bs["frame"] + 10.0
            ids = _env_op_ids(pdir)
            all_upd = {ops["b_set_op_id"]: upd}
            for oid in ids[ids.index(ops["b_read_op_id"]) : ids.index(ops["partial_set_op_id"])]:
                all_upd[oid] = dict(declared)
            _rewrite_result_nums(pdir, all_upd)

        def b_read_other_stamps(pdir, ops):
            bs = _result_num(pdir, ops["b_set_op_id"])
            upd = {"conv_tick_ms": bs["tick_ms"] + 900.0, "conv_dtsum_ms": 900.0, "conv_frame": bs["frame"]}
            _rewrite_result_nums(pdir, {ops["b_read_op_id"]: upd})

        def rejected_cases_duplicated(pdir, _ops):
            def dup(rows):
                rej = [r for r in rows if r.get("ev") == "backend_gate" and r.get("decision") == "rejected"]
                oor = [r for r in rej if r["reason"] == "out_of_range"]
                oor[1]["request"] = dict(oor[0]["request"])

            self._rewrite_scenario(pdir, dup)

        def one_s2_rejection_less(pdir, _ops):
            def drop(rows):
                first = next(
                    i
                    for i, r in enumerate(rows)
                    if r.get("ev") == "backend_gate" and r.get("step") == "S2" and r.get("decision") == "rejected"
                )
                del rows[first]

            self._rewrite_scenario(pdir, drop)

        def drop_post(pdir, ops):
            _r7_drop_result(pdir, ops["post_op_id"])

        def drop_pre(pdir, ops):
            _r7_drop_result(pdir, ops["pre_op_id"])

        def label_only_post(pdir, ops):
            _r7_label_only_result(pdir, ops["post_op_id"])

        def label_only_pre(pdir, ops):
            _r7_label_only_result(pdir, ops["pre_op_id"])

        def single_s2_read(pdir, ops):
            _drop_ops(pdir, (ops["pre_op_id"],))

        def drop_ov_rest_set(pdir, ops):
            _r7_drop_result(pdir, ops["ov_rest_set_op_id"])

        def fail04(detail):
            return lambda _n: {"ENV-04": ("fail", detail)}

        delay = {"b_read_http_delay_ms": 1200.0}
        variants = (
            # (etiqueta, build, kw, contradiccion, falta, esperado(ordinal))
            ("atk32_sol1_predicate_at_s0_set_post_without_result", "offline", {}, sol1, drop_post,
             fail04("env_conv_predicate_not_met_at_s0_set")),
            ("atk32_sol2_stamps_of_s0_read_post_without_result", "offline", {}, sol2, drop_post,
             fail04("env_conv_stamps_changed_at_s0_read")),
            ("atk32_m3_s0_poll_conv_b_half_post_without_result", "offline", {}, m3, drop_post,
             lambda n: {"ENV-04": ("fail", f"env_boolean_out_of_domain_at_env_read_{n}")}),
            ("r7_pre_without_result_b_set_declares_unconverged", "offline", delay, b_set_unconverged, drop_pre,
             fail04("env_conv_predicate_not_met_at_b_set")),
            ("r7_post_label_only_b_set_conv_b_minus_one", "offline", delay, b_set_conv_b_minus_one, label_only_post,
             fail04("env_boolean_out_of_domain_at_b_set")),
            ("r7_single_s2_read_b_read_other_stamps", "offline", delay, b_read_other_stamps, single_s2_read,
             fail04("env_conv_stamps_changed_at_b_read")),
            ("r7_diag_single_s2_read_sol2_stamps", "diag", {}, sol2, single_s2_read,
             fail04("env_conv_stamps_changed_at_s0_read")),
            ("r7_diag_pre_label_only_sol1_predicate", "diag", {}, sol1, label_only_pre,
             fail04("env_conv_predicate_not_met_at_s0_set")),
            ("r7_ov_rest_set_without_result_rejected_case_duplicated", "offline", {}, rejected_cases_duplicated,
             drop_ov_rest_set,
             lambda _n: {
                 "ENV-04": ("fail", "rejected_requests_not_fixture_cases_each_once"),
                 "ENV-05": ("missing", "result_timeout"),
             }),
            ("r7_post_without_result_nine_s2_rejections", "offline", {}, one_s2_rejection_less, drop_post,
             fail04("s2_rejected_count:9")),
            ("control_post_without_result", "offline", {}, lambda p, o: None, drop_post,
             lambda _n: {"ENV-04": ("missing", "result_timeout")}),
            ("control_diag_pre_label_only", "diag", {}, lambda p, o: None, label_only_pre,
             lambda _n: {"ENV-04": ("missing", "label_only_s2_read")}),
            ("control_single_s2_read", "offline", {}, lambda p, o: None, single_s2_read,
             lambda _n: {"ENV-04": ("missing", "missing_distinct_s2_reads")}),
        )
        for label, build, kw, contradiction, gap, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r7_env04_{label}"
                if build == "offline":
                    ops = _build_synthetic_part(pdir, **kw)["ops"]
                else:
                    ops = _partida_part(pdir, build=build, **kw)["ops"]
                ordinal = contradiction(pdir, ops)
                gap(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected(ordinal))

    # --- Ronda 8: _encargo/sol_oraculo_final_4b36f2f.md (Sol 1 a 6) y claude_pass_conf6.md (N1; Sol 4 y 5 ampliados) ---

    @staticmethod
    def _r8_frames_25fps(hitches: list[float], slice19: list[float], final: list[float]) -> list[float]:
        """Frames de S1 a 25 fps (40 ms de tick e integracion): 18 rodajas de 374 frames de 40 ms, cada una cerrada por su
        frame de enganche (hitches, que la llevan a 15000 ms o mas), la rodaja 19 y la final hasta FINAL, mas unos de
        sobra que no se usan."""
        dts: list[float] = []
        for big in hitches:
            dts += [40.0] * 374 + [float(big)]
        return dts + list(slice19) + list(final) + [40.0] * 30

    def _r8_eval_partida(self, label, build, dt_tick, dt_sum=None, h_shift=None, **reads_kw):
        """Parte de partida con S1 rehecho y el runner de plazo fijo de _r8_runner_reads; devuelve (veredicto, rodaja
        final, consultas)."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / f"run_r8_{label}"
            ops, s1 = _r8_partida_s1(pdir, build, dt_tick, dt_sum)
            reads = _r8_runner_reads(pdir, ops, s1, **reads_kw)
            _r8_place_terminal_pages(pdir, reads["terminal"], h_shift=h_shift)
            self.assertEqual(len(s1["rows"]), 21)
            self.assertEqual(float(s1["rows"][-1]["tick_ms"]) - float(s1["rows"][0]["tick_ms"]), 300000.0)
            return s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), _r8_final_slice(s1, reads["marks"]), reads

    def test_pos_r8_cadence_closing_frame_advances_more_tick_than_it_integrates(self) -> None:
        """Sol 1 (INCONCLUSO falso): la ventana de la r7 (5000 ms y el slice_max_dt_ms de la rodaja) se media en el tick,
        y el frame que cierra la rodaja final puede avanzar mas tick del que integra. Traza propia a 25 fps: el primer
        frame integra 8 ms de mas y el de FINAL avanza 8 ms de tick de mas (deriva total 0, ENV-01 en pass); el corte 19
        cae en un frame de 2 ms justo despues del de la ultima consulta en running (+294955), y la siguiente, con plazo
        +299954, llega despues del penultimo frame (+299952) y se procesa en FINAL, ya terminal. La rodaja final mide
        5043 ms frente a una ventana de 5040: daba missing running_job_read_missing_before_seq_20. Regla de la r8: la
        cadencia se mide en los encolados del bridge, donde la fija el runner; entre la ultima consulta en running y la
        terminal hay 5000 ms. PASA en diag y en retail. Control deshonesto: sin la ultima consulta en running, el hueco
        de encolados es de 10000 ms y sigue en missing."""
        tick, dsum = [40.0], [48.0]
        tick += [40.0] * 373 + [1000.0]
        for big in [1000.0] * 9 + [80.0] * 7 + [117.0]:
            tick += [40.0] * 374 + [big]
        tick += [40.0] * 374 + [38.0, 2.0]
        tick += [40.0] * 124 + [35.0]
        dsum += tick[1:]
        tick += [48.0] + [40.0] * 20
        dsum += [40.0] + [40.0] * 20
        first = 2000.0 + 4954.0
        variants = (
            ("closing_overshoot_diag", "diag", None, {}),
            ("closing_overshoot_retail", "retail", None, {}),
            ("control_without_last_running_read", "diag", lambda j: j == 58,
             {"ENV-02": ("missing", "running_job_read_missing_before_seq_20")}),
        )
        for label, build, skip, expected in variants:
            with self.subTest(label):
                verdict, fs, reads = self._r8_eval_partida(label, build, tick, dsum, first_deadline_ms=first, skip=skip)
                self.assertEqual((fs["length_ms"], fs["r7_window_ms"], fs["inside"]), (5043.0, 5040.0, 0))
                self.assertEqual(reads["terminal"]["deadline_ms"] - first, 295000.0)
                self._assert_checks(verdict, expected)
                if not expected:
                    self.assertEqual(verdict["exit_code"], 0)

    def test_pos_r8_cadence_process_delay_varies_two_frames(self) -> None:
        """N1 A (INCONCLUSO falso): el nucleo procesa cada consulta unos frames despues de su llegada (el bridge retiene
        el poll y la sonda tarda tres Tick en volver a pedir), y ese retraso no es fijo. Trazas propias a 25 fps, frames
        uniformes de 40 ms, corte 19 en +294960 y FINAL en +300000 (rodaja final de 5040 ms, igual a la ventana de la
        r7): retraso de 1 frame y el de la ultima de 3; o de 0 y el de la ultima de 2, en otra fase. La consulta de
        antes del corte se procesa en +294920 y la siguiente, que llega en un frame de la rodaja, cae en FINAL. Daban
        missing; en los encolados del bridge distan 5000 ms y PASA. Controles: con el retraso fijo cae una consulta
        dentro y pasa con los dos; sin la ultima consulta en running sigue en missing."""
        dts = self._r8_frames_25fps([1000.0] * 10 + [80.0] * 7 + [120.0], [40.0] * 375, [40.0] * 126)
        missing_20 = {"ENV-02": ("missing", "running_job_read_missing_before_seq_20")}
        variants = (
            ("delay_1_then_3_diag", "diag", 4880.0, lambda j: 3 if j == 59 else 1, None, (5040.0, 0), {}),
            ("delay_0_then_2_retail", "retail", 4920.0, lambda j: 2 if j == 59 else 0, None, (5040.0, 0), {}),
            ("control_fixed_delay_1", "diag", 4880.0, lambda j: 1, None, (5040.0, 1), {}),
            ("control_without_last_running_read", "diag", 4880.0, lambda j: 3 if j == 59 else 1, lambda j: j == 58,
             (5040.0, 0), missing_20),
        )
        for label, build, phase, delay, skip, shape, expected in variants:
            with self.subTest(label):
                verdict, fs, _reads = self._r8_eval_partida(
                    label, build, dts, first_deadline_ms=2000.0 + phase, delay_frames=delay, skip=skip
                )
                self.assertEqual((fs["length_ms"], fs["inside"]), shape)
                self.assertEqual(fs["r7_window_ms"], 5040.0)
                self._assert_checks(verdict, expected)

    def test_pos_r8_cadence_tick_runs_faster_than_runner_clock(self) -> None:
        """N1 B (INCONCLUSO falso): el runner encola cada 5000 ms de su reloj (el del bridge) y el tick del nucleo puede
        correr algo mas deprisa; ENV-01 admite hasta un 5 % entre h_ms y tick. Traza propia a 25 fps con el tick un 1 %
        por delante: en el tick, las llegadas distan 5050 ms; la de +294915 se procesa en +294920, antes del corte 19
        (+294960), y la siguiente, +299965, en FINAL. El reloj del bridge del resto de la parte sigue a su ritmo (Delta h
        unos 297000 ms, ENV-01 en pass). Daba missing; en los encolados distan 5000 ms y PASA, en diag y en retail.
        Control honesto: el tick un 1 % por detras, con la primera consulta antes de 5000 ms, pasa con los dos. Control
        deshonesto: sin la ultima consulta en running, missing."""
        dts = self._r8_frames_25fps([1000.0] * 10 + [80.0] * 7 + [120.0], [40.0] * 375, [40.0] * 126)
        fast_first = 2000.0 + 299965.0 / 1.01 - 295000.0
        slow_first = 2000.0 + 299965.0 / 0.99 - 300000.0
        fast_shift = -(300000.0 - 300000.0 / 1.01)
        variants = (
            ("tick_plus_1pct_diag", "diag", fast_first, 1.01, fast_shift, None, (5040.0, 0), {}),
            ("tick_plus_1pct_retail", "retail", fast_first, 1.01, fast_shift, None, (5040.0, 0), {}),
            ("control_tick_minus_1pct", "diag", slow_first, 0.99, None, None, (5040.0, 1), {}),
            ("control_plus_1pct_without_last_running_read", "diag", fast_first, 1.01, fast_shift, lambda j: j == 58,
             (5040.0, 0), {"ENV-02": ("missing", "running_job_read_missing_before_seq_20")}),
        )
        for label, build, first, rate, shift, skip, shape, expected in variants:
            with self.subTest(label):
                verdict, fs, _reads = self._r8_eval_partida(
                    label, build, dts, h_shift=shift, first_deadline_ms=first, tick_rate=rate, skip=skip
                )
                self.assertEqual((fs["length_ms"], fs["inside"]), shape)
                self._assert_checks(verdict, expected)

    def test_neg_r8_cadence_read_omitted_before_final_slice(self) -> None:
        """Sol 2 (PASA falso): la ventana de la r7 miraba la rodaja final y la consulta anterior por separado, asi que un
        runner que se salta la consulta que caia en la rodaja final daba PASA. Trazas propias a 25 fps, consultas en
        +5000k + 2000: una rodaja final de 4000 ms (corte 19 en +296000) sin la consulta de +297000, con la anterior en
        +292000; y una de 5800 ms cuyo frame de FINAL dura 1000 ms (ventana de la r7, 6000 ms), sin su consulta. En los
        encolados queda un hueco de 10000 ms hasta la terminal: missing, nunca pass. Controles con la consulta: PASA."""
        short_final = self._r8_frames_25fps([1000.0] * 11 + [80.0] * 6 + [240.0], [40.0] * 375, [40.0] * 100)
        long_frame_final = self._r8_frames_25fps(
            [1000.0] * 9 + [80.0] * 8 + [280.0], [40.0] * 375, [40.0] * 120 + [1000.0]
        )
        missing_20 = {"ENV-02": ("missing", "running_job_read_missing_before_seq_20")}
        variants = (
            ("final_4000ms_without_its_read", short_final, lambda j: j == 59, (4000.0, 5040.0, 0), missing_20),
            ("final_5800ms_1000ms_frame_without_its_read", long_frame_final, lambda j: j == 59, (5800.0, 6000.0, 0),
             missing_20),
            ("control_final_4000ms_with_its_read", short_final, None, (4000.0, 5040.0, 1), {}),
            ("control_final_5800ms_with_its_read", long_frame_final, None, (5800.0, 6000.0, 1), {}),
        )
        for label, dts, skip, shape, expected in variants:
            with self.subTest(label):
                verdict, fs, _reads = self._r8_eval_partida(label, "diag", dts, first_deadline_ms=4000.0, skip=skip)
                self.assertEqual((fs["length_ms"], fs["r7_window_ms"], fs["inside"]), shape)
                self._assert_checks(verdict, expected)

    def test_neg_r8_cadence_read_missing_mid_window_or_at_start(self) -> None:
        """Una consulta que falta da missing, nunca PASA (encargo r8, punto 1). Con la r6 y la r7 bastaba una consulta en
        cada rodaja de 15 s, asi que un runner que se salta la de +155000 (en una rodaja que tiene otras dos) o que
        empieza a consultar a los 8 s daba PASA. En los encolados queda un hueco de 10000 ms tras la consulta 30, o de
        unos 8000 ms desde el resultado de env_watch_start (el runner necesita su job para consultar): missing."""
        dts = self._r8_frames_25fps([1000.0] * 10 + [80.0] * 7 + [120.0], [40.0] * 375, [40.0] * 126)
        variants = (
            ("read_31_skipped", 2000.0 + 4880.0, lambda j: j == 30,
             {"ENV-02": ("missing", "running_job_read_cadence_gap_after_30")}),
            ("first_read_8000ms_after_start", 2000.0 + 8000.0, None,
             {"ENV-02": ("missing", "running_job_read_cadence_gap_after_0")}),
        )
        for label, first, skip, expected in variants:
            with self.subTest(label):
                verdict, _fs, _reads = self._r8_eval_partida(
                    label, "diag", dts, first_deadline_ms=first, delay_frames=lambda j: 1, skip=skip
                )
                self._assert_checks(verdict, expected)

    def test_neg_r8_identity_running_read_response_not_for_requested_job(self) -> None:
        """Sol 3 (ancla de identidad): una consulta en running se ataba al trabajo por el job de su encolado, sin mirar
        el read.str.job de la respuesta, que la sonda publica siempre (DSBX_QA_Probe.c:1571-1576). Con la respuesta sin
        job o con otro, daba PASA. Ahora no acredita: missing. Variantes en la parte de partida de la suite: la ultima
        consulta en running sin job, con otro job, una de en medio con otro job y todas con otro job. Lo que no se
        afloja: con otro job y las filas de otro trabajo, el ancla de la r5 sigue dando fail."""
        missing = {"ENV-02": ("missing", "job_read_response_not_for_watch_job")}

        def running(n_pick):
            return lambda n, state: state == "running" and n_pick(n)

        def other_rows(row):
            row["frame"] = float(row["frame"]) + 100000.0
            row["tick_ms"] = float(row["tick_ms"]) + 10000000.0

        variants = (
            ("last_running_without_job", "diag", running(lambda n: n == 58), None, None, missing),
            ("last_running_other_job", "retail", running(lambda n: n == 58), "otro-job", None, missing),
            ("middle_running_other_job", "diag", running(lambda n: n == 30), "otro-job", None, missing),
            ("all_running_other_job", "diag", running(lambda n: True), "otro-job", None, missing),
            ("control_other_job_and_other_rows", "diag", running(lambda n: n == 30), "otro-job", other_rows,
             {"ENV-02": ("fail", "watch_rows_changed_after_running_job_read")}),
        )
        for label, build, pick, job, rows_fn, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r8_id_{label}"
                _partida_part(pdir, build=build)
                self.assertGreaterEqual(_r8_rewrite_job_read_responses(pdir, pick, job, rows_fn), 1)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r8_identity_terminal_pages_not_for_requested_job(self) -> None:
        """Sol 6 (ancla de identidad, fuera del delta): las paginas terminales se ataban al trabajo por el job del
        encolado. Con las seis paginas terminales de otro trabajo daba PASA. Ahora una pagina sin el job pedido no
        acredita: ENV-01 y ENV-02 salen missing, nunca pass. Variantes: las seis con otro job (offline y diag), solo la
        pagina 3 con otro job y la pagina 0 sin job. Lo que no se afloja: las filas de esas paginas siguen pasando por
        las reglas de las filas, y una violacion de clima en ellas sigue siendo fail en ENV-02."""
        missing = {
            "ENV-01": ("missing", "job_read_response_not_for_watch_job"),
            "ENV-02": ("missing", "job_read_response_not_for_watch_job"),
        }

        def terminal(pages):
            def pick(n, state):
                return state in f03_common.TERMINAL_JOB_STATES and pages(n)

            return pick

        def overcast_off_at_seq_10(row):
            if int(float(row["seq_n"])) == 10:
                row["overcast_actual"] = 0.70

        violation = {
            "ENV-01": ("missing", "job_read_response_not_for_watch_job"),
            "ENV-02": ("fail", "point_weather_violation_at_seq_10"),
        }
        variants = (
            ("all_pages_other_job_offline", "offline", lambda n: True, "otro-job", None, missing),
            ("all_pages_other_job_diag", "diag", lambda n: True, "otro-job", None, missing),
            ("page_3_other_job", "diag", None, "otro-job", None, missing),
            ("page_0_without_job", "retail", None, None, None, missing),
            ("control_all_pages_other_job_with_a_weather_violation", "diag", lambda n: True, "otro-job",
             overcast_off_at_seq_10, violation),
        )
        for label, build, pages, job, rows_fn, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r8_term_{label}"
                if build == "offline":
                    _build_synthetic_part(pdir)
                else:
                    _partida_part(pdir, build=build)
                brows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                order = [r["op_id"] for r in brows if r.get("ev") == "enq" and r.get("verb") == "job_read"]
                term = [order.index(oid) for oid in _terminal_job_read_ids(brows)]
                if pages is None:
                    wanted = term[3] if label.startswith("page_3") else term[0]
                    pages = (lambda w: (lambda n: n == w))(wanted)
                self.assertGreaterEqual(_r8_rewrite_job_read_responses(pdir, terminal(pages), job, rows_fn), 1)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def _r8_assert_inconclusive(self, verdict: dict, env04_detail: str | None = None) -> None:
        bad = {c["id"]: (c["status"], c["detail"]) for c in verdict["checks"] if c["status"] == "fail"}
        self.assertEqual(bad, {}, verdict)
        self.assertEqual(verdict["exit_code"], 2, verdict)
        if env04_detail is not None:
            self.assertEqual(_checks_by_id(verdict)["ENV-04"], ("missing", env04_detail))

    def test_pos_r8_cut_inside_s2_is_inconclusive(self) -> None:
        """Sol 4 (FALLA falso): la r7 contaba los rechazos de S2 aunque la traza se cortara antes de que el runner los
        registrara. Un corte en el lost de pre daba FALLA s2_rejected_count:0 (con 7b90449, INCONCLUSO result_lost).
        Regla (E1 y el contrato de transporte): lo que no llego a ocurrir es missing; el recuento solo se exige completo
        si la traza paso de S2 (post encolado u otro env_set tras a_clean_set). Honestas, INCONCLUSO en offline y en
        diag: el corte en el lost de pre, en el de post y una caida del runner tras el sexto rechazo. Controles
        deshonestos que siguen en FALLA: un undecimo rechazo antes del corte (uno de mas es fail siempre) y nueve
        rechazos con post encolado."""

        def cut_pre(pdir, ops):
            _r8_cut_at_lost(pdir, ops["pre_op_id"])

        def cut_post(pdir, ops):
            _r8_cut_at_lost(pdir, ops["post_op_id"])

        def crash_after_sixth_rejection(pdir, ops):
            # El runner cae tras registrar el sexto rechazo: el bridge acaba en el resultado de pre y scenario.jsonl en
            # esa fila.
            spath = pdir / "samples" / "scenario.jsonl"
            srows = f03_common.read_jsonl(spath)
            rej = [i for i, r in enumerate(srows) if r.get("ev") == "backend_gate" and r.get("decision") == "rejected"]
            _r8_cut_after(pdir, ops["pre_op_id"])
            _write_jsonl(spath, srows[: rej[5] + 1])
            kept = [r for r in f03_common.read_jsonl(spath) if r.get("decision") == "rejected"]
            self.assertEqual(len(kept), 6)

        def eleventh_rejection(pdir, ops):
            cut_pre(pdir, ops)
            spath = pdir / "samples" / "scenario.jsonl"
            srows = f03_common.read_jsonl(spath)
            pre_enq = _bridge_times(pdir, ops["pre_op_id"])["enq_t_ms"]
            for k, case in enumerate(s_tiempo_eval.load_cases()["invalid_cases"] + [{"overcast": 1.5}]):
                srows.append(
                    {"case_id": f"r8_{k}", "decision": "rejected", "ev": "backend_gate", "h_ms": pre_enq + 10.0 + k,
                     "reason": s_tiempo_eval.validate_env_request(case)[1], "request": dict(case), "step": "S2"}
                )
            _write_jsonl(spath, srows)

        def nine_rejections(pdir, ops):
            spath = pdir / "samples" / "scenario.jsonl"
            srows = f03_common.read_jsonl(spath)
            first = next(i for i, r in enumerate(srows) if r.get("ev") == "backend_gate" and r.get("decision") == "rejected")
            del srows[first]
            _write_jsonl(spath, srows)

        variants = (
            ("cut_at_pre_lost", cut_pre, ("missing", "result_lost")),
            ("cut_at_post_lost", cut_post, ("missing", "result_lost")),
            ("runner_crash_after_sixth_rejection", crash_after_sixth_rejection, None),
            ("control_eleventh_rejection_before_cut", eleventh_rejection, ("fail", "s2_rejected_count:11")),
            ("control_nine_rejections_post_enqueued", nine_rejections, ("fail", "s2_rejected_count:9")),
        )
        for build in ("offline", "diag"):
            for label, alter, env04 in variants:
                with self.subTest(f"{build}_{label}"), tempfile.TemporaryDirectory() as tmp:
                    pdir = Path(tmp) / f"run_r8_s2cut_{label}"
                    if build == "offline":
                        ops = _build_synthetic_part(pdir)["ops"]
                    else:
                        ops = _partida_part(pdir, build=build)["ops"]
                    alter(pdir, ops)
                    verdict = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                    if env04 is not None and env04[0] == "fail":
                        self.assertEqual(_checks_by_id(verdict)["ENV-04"], env04, verdict)
                        self.assertEqual(verdict["exit_code"], 1)
                    else:
                        self._r8_assert_inconclusive(verdict, env04[1] if env04 else None)

    def test_pos_r8_cut_prefixes_through_s3_are_inconclusive(self) -> None:
        """La pasada conf6 amplia Sol 4: todo corte anterior al final de S3 daba FALLA en ENV-04 (s2_rejected_count:0
        hasta pre; accepted_gate_count:3 a 5 de post a partial_set), tambien un corte justo tras el hello y una caida
        durante los 5 min de S1. Con 7b90449 los 23 daban INCONCLUSO. Ahora tambien: cada corte, en offline y en diag,
        es INCONCLUSO sin ningun fail. Cortes: tras los hello (y el ancla en diag), y en el lost de s0_set, s0_read,
        preset_a_set, una consulta en running a mitad de S1 (diag), s1_end_read, a_clean_set, a_clean_read, b_set,
        b_read, partial_set, partial_read y ov_div_set."""
        lost_cuts = (
            "s0_set_op_id",
            "s0_read_op_id",
            "preset_a_set_op_id",
            "s1_end_read_op_id",
            "a_clean_set_op_id",
            "a_clean_read_op_id",
            "b_set_op_id",
            "b_read_op_id",
            "partial_set_op_id",
            "partial_read_op_id",
            "ov_div_set_op_id",
        )
        for build in ("offline", "diag"):
            cuts = [("after_hellos", None)] + [(f"lost_{k[: -len('_op_id')]}", k) for k in lost_cuts]
            if build == "diag":
                cuts.append(("lost_running_read_30", "running_30"))
            for label, key in cuts:
                with self.subTest(f"{build}_{label}"), tempfile.TemporaryDirectory() as tmp:
                    pdir = Path(tmp) / f"run_r8_prefix_{label}"
                    if build == "offline":
                        ops = _build_synthetic_part(pdir)["ops"]
                    else:
                        ops = _partida_part(pdir, build=build)["ops"]
                    if key is None:
                        anchor = None
                        if build == "diag":
                            brows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                            anchor = next(r["op_id"] for r in brows if r.get("ev") == "enq")
                        _r8_cut_after(pdir, anchor)
                    elif key == "running_30":
                        brows = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                        reads = [r["op_id"] for r in brows if r.get("ev") == "enq" and r.get("verb") == "job_read"]
                        _r8_cut_at_lost(pdir, reads[30])
                    else:
                        _r8_cut_at_lost(pdir, ops[key])
                    self._r8_assert_inconclusive(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT))

    def test_pos_r8_cut_between_gate_row_and_enqueue_is_inconclusive(self) -> None:
        """La pasada conf6 amplia Sol 4: submit_env_set registra la fila backend_gate aceptada y luego llama a issue_one,
        que lanza RuntimeError("peer slot busy") si la orden anterior al server sigue sin resultado (F0.3-0 §5.3). Un
        runner que no lo captura deja la aceptacion sin su encolado como lo ultimo de la corrida, y la r7 daba FALLA
        accepted_row_without_enqueued_env_set. Regla: es el corte si despues no hay mas filas de la compuerta ni mas
        encolados al server. Honestas, INCONCLUSO: el corte ante rain_rest_set (offline y diag), ante b_set, ante
        ov_rest_set, y ante rain_rest_set con la lectura anterior todavia sin resultado (el caso del peer slot busy).
        Controles deshonestos, FALLA: la aceptacion sin encolado seguida de un encolado al server, o de otra fila de la
        compuerta."""

        def cut(case_id, previous_unresolved=None):
            def alter(pdir, ops):
                _r8_cut_after_gate_row(pdir, case_id)
                if previous_unresolved:
                    _r7_drop_result(pdir, ops[previous_unresolved])

            return alter

        def then_enqueue(pdir, ops):
            # La corrida siguio: despues de la aceptacion sin encolado se encola otra orden al server (la lectura
            # siguiente, aqui sin resultado para no contradecir el contador).
            bpath = pdir / "samples" / "bridge.jsonl"
            oid = ops["rain_restored_read_op_id"]
            later = [
                r
                for r in f03_common.read_jsonl(bpath)
                if r.get("ev") != "result" and (r.get("op_id") == oid or oid in (r.get("op_ids") or []))
            ]
            _r8_cut_after_gate_row(pdir, "rain_rest")
            _write_jsonl(bpath, f03_common.read_jsonl(bpath) + later)

        def then_gate_row(pdir, ops):
            spath = pdir / "samples" / "scenario.jsonl"
            last = dict(next(r for r in f03_common.read_jsonl(spath) if r.get("case_id") == "rain_rest"))
            _r8_cut_after_gate_row(pdir, "rain_rest")
            extra = dict(last, case_id="r8_more", h_ms=float(last["h_ms"]) + 50.0)
            _write_jsonl(spath, f03_common.read_jsonl(spath) + [extra])

        fail = ("fail", "accepted_row_without_enqueued_env_set")
        variants = (
            ("offline_before_rain_rest_set", "offline", cut("rain_rest"), None),
            ("diag_before_rain_rest_set", "diag", cut("rain_rest"), None),
            ("offline_before_b_set", "offline", cut("preset_b"), None),
            ("diag_before_ov_rest_set", "diag", cut("ov_rest"), None),
            ("diag_peer_slot_busy_before_rain_rest_set", "diag", cut("rain_rest", "rain_div_read_op_id"), None),
            ("control_then_an_enqueue", "offline", then_enqueue, fail),
            ("control_then_a_gate_row", "diag", then_gate_row, fail),
        )
        for label, build, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r8_gatecut_{label}"
                if build == "offline":
                    ops = _build_synthetic_part(pdir)["ops"]
                else:
                    ops = _partida_part(pdir, build=build)["ops"]
                alter(pdir, ops)
                verdict = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                if expected is None:
                    self._r8_assert_inconclusive(verdict)
                else:
                    self.assertEqual(_checks_by_id(verdict)["ENV-04"], expected, verdict)

    def test_neg_r8_s2_rejection_outside_its_bounds_with_an_s2_read_unresolved(self) -> None:
        """Sol 5 (MEN): con post sin resultado, la r7 se saltaba todas las reglas del par pre/post, tambien el intervalo
        de los rechazos, que solo necesita el resultado de pre y el encolado de post. El primer rechazo sellado a
        pre.res_t_ms - 0,01 ms daba missing(result_timeout). Regla: cada limite con su propia evidencia; sin el
        resultado de pre, su encolado (anterior) acota por abajo. Variantes, todas FALLA
        rejected_gate_outside_pre_post_interval: post sin resultado, post perdida y post solo con etiqueta; el ultimo
        rechazo despues del encolado de post, con post sin resultado; y pre sin resultado con un rechazo anterior a su
        encolado. Controles: cada falta sola sigue en missing con su detalle."""

        def gate_rows(pdir):
            return f03_common.read_jsonl(pdir / "samples" / "scenario.jsonl")

        def stamp_rejection(pdir, which, h_ms):
            srows = gate_rows(pdir)
            rej = [r for r in srows if r.get("ev") == "backend_gate" and r.get("decision") == "rejected"]
            rej[which]["h_ms"] = h_ms
            _write_jsonl(pdir / "samples" / "scenario.jsonl", srows)

        def first_before_pre_result(pdir, ops):
            stamp_rejection(pdir, 0, _bridge_times(pdir, ops["pre_op_id"])["res_t_ms"] - 0.01)

        def last_after_post_enqueue(pdir, ops):
            stamp_rejection(pdir, 9, _bridge_times(pdir, ops["post_op_id"])["enq_t_ms"] + 0.01)

        def first_before_pre_enqueue(pdir, ops):
            stamp_rejection(pdir, 0, _bridge_times(pdir, ops["pre_op_id"])["enq_t_ms"] - 0.01)

        def post_lost(pdir, ops):
            bpath = pdir / "samples" / "bridge.jsonl"
            brows = f03_common.read_jsonl(bpath)
            res = next(r for r in brows if r.get("ev") == "result" and r.get("op_id") == ops["post_op_id"])
            lost = {"ev": "lost", "inst": "srv-1", "op_id": ops["post_op_id"], "peer": "server",
                    "reason": "result_lost", "t_ms": float(res["t_ms"]) + 4500.0, "verb": "env_read"}
            _write_jsonl(bpath, [lost if r is res else r for r in brows])

        def drop_post(pdir, ops):
            _r7_drop_result(pdir, ops["post_op_id"])

        def drop_pre(pdir, ops):
            _r7_drop_result(pdir, ops["pre_op_id"])

        def label_post(pdir, ops):
            _r7_label_only_result(pdir, ops["post_op_id"])

        fail = {"ENV-04": ("fail", "rejected_gate_outside_pre_post_interval")}
        variants = (
            ("first_before_pre_result_post_without_result", "offline", first_before_pre_result, drop_post, fail),
            ("first_before_pre_result_post_lost", "diag", first_before_pre_result, post_lost, fail),
            ("first_before_pre_result_post_label_only", "offline", first_before_pre_result, label_post, fail),
            ("last_after_post_enqueue_post_without_result", "offline", last_after_post_enqueue, drop_post, fail),
            ("first_before_pre_enqueue_pre_without_result", "retail", first_before_pre_enqueue, drop_pre, fail),
            ("control_post_without_result", "offline", None, drop_post, {"ENV-04": ("missing", "result_timeout")}),
            ("control_post_lost", "diag", None, post_lost, {"ENV-04": ("missing", "result_lost")}),
            ("control_pre_without_result", "retail", None, drop_pre, {"ENV-04": ("missing", "result_timeout")}),
        )
        for label, build, fault, gap, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r8_s2b_{label}"
                if build == "offline":
                    ops = _build_synthetic_part(pdir)["ops"]
                else:
                    ops = _partida_part(pdir, build=build)["ops"]
                if fault is not None:
                    fault(pdir, ops)
                gap(pdir, ops)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r8_s2_extra_env_set_with_an_s2_read_unresolved(self) -> None:
        """Sol 5 ampliado por la pasada (MEN): un env_set valido de mas durante S2, coherente con el contador y las marcas
        de todo lo posterior, se cazaba con post entera (su dtsum se reinicia en el env_set de mas) y daba
        missing(result_timeout) sin el resultado de post, aunque env_set_enq_during_s2 solo compara posiciones de
        encolado. Variantes, FALLA env_set_enq_during_s2: post sin resultado (offline y diag) y pre sin resultado.
        Control que no cambia: con las dos lecturas enteras sigue cayendo por pre_post_dtsum_order_violated."""
        variants = (
            ("post_without_result_offline", "offline", "post_op_id", ("fail", "env_set_enq_during_s2")),
            ("post_without_result_diag", "diag", "post_op_id", ("fail", "env_set_enq_during_s2")),
            ("pre_without_result_offline", "offline", "pre_op_id", ("fail", "env_set_enq_during_s2")),
            ("control_both_reads_intact", "offline", None, ("fail", "pre_post_dtsum_order_violated")),
        )
        for label, build, unresolved, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r8_s2x_{label}"
                if build == "offline":
                    ops = _build_synthetic_part(pdir)["ops"]
                else:
                    ops = _partida_part(pdir, build=build)["ops"]
                _r8_extra_env_set_in_s2(pdir, ops)
                if unresolved is not None:
                    _r7_drop_result(pdir, ops[unresolved])
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), {"ENV-04": expected})

    def test_neg_r8_terminal_job_read_before_final_row(self) -> None:
        """F1 de la pasada conf6 (fuera del delta; punto 5 del encargo): la primera consulta que ve el trabajo terminado
        no se contrastaba con la fila FINAL. La sonda emite FINAL y llama a EndJob en el mismo OnTick (brief:96), EndJob
        fija el estado terminal y end_tick_ms en ese frame (DSBX_QA_Jobs.c:379-397) y el job_read corre despues del OnTick
        de su frame: esa consulta se procesa en el frame de FINAL o despues, con done_ms no anterior al tick de FINAL, y
        su end_tick_ms tampoco lo es. Una sonda que cierra el trabajo antes y escribe en FINAL el frame o el tick que
        tocarian daba PASA. Variantes, FALLA: la consulta terminal diez frames y 1000 ms antes de FINAL (diag); en el
        frame de FINAL con done_ms 1000 ms antes de su tick (retail, la sonda que escribe origin + duration como tick);
        y con end_tick_ms 1000 ms antes del tick de FINAL. Controles que pasan: done_ms 40 ms antes (la holgura de 50 ms
        del sobre de ENV-01) y end_tick_ms igual al tick de FINAL."""

        def first_terminal(frame_delta, tick_delta, end_tick_delta=None):
            def alter(pdir):
                bpath = pdir / "samples" / "bridge.jsonl"
                brows = f03_common.read_jsonl(bpath)
                term = _terminal_job_read_ids(brows)[0]
                final = _watch_rows(pdir)[-1]
                frame = int(float(final["frame"]) + frame_delta)
                tick = float(final["tick_ms"]) + tick_delta
                for r in brows:
                    if r.get("ev") == "result" and r.get("op_id") == term:
                        res_obj = dict(r["result"])
                        res_obj.update({"frame_done": frame, "frame_recv": frame, "done_ms": tick, "recv_ms": tick})
                        r["result"] = res_obj
                        unp = wire.unpack_payload(res_obj["read"])
                        if end_tick_delta is not None:
                            unp["num"]["end_tick_ms"] = float(final["tick_ms"]) + end_tick_delta
                        _repack_result(r, unp)
                _write_jsonl(bpath, brows)

            return alter

        variants = (
            ("ten_frames_and_1000ms_before_final", "diag", first_terminal(-10.0, -1000.0),
             {"ENV-02": ("fail", "terminal_job_read_before_final_row")}),
            ("final_frame_done_ms_1000ms_before_final_tick", "retail", first_terminal(0.0, -1000.0),
             {"ENV-02": ("fail", "terminal_job_read_before_final_row")}),
            ("end_tick_1000ms_before_final_tick", "diag", first_terminal(0.0, 0.0, -1000.0),
             {"ENV-02": ("fail", "job_end_tick_before_final_row")}),
            ("control_done_ms_40ms_before_final_tick", "diag", first_terminal(0.0, -40.0), {}),
            ("control_end_tick_at_final_tick", "retail", first_terminal(0.0, 0.0, 0.0), {}),
        )
        for label, build, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r8_f1_{label}"
                _partida_part(pdir, build=build)
                alter(pdir)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    # --- Ronda 9: _encargo/sol_oraculo_final_02cde61.md (Sol 1 a 6 y lo de fuera del delta) ---

    def test_pos_r9_cut_inside_s1_is_inconclusive(self) -> None:
        """Sol 1 (FALLA falso, fuera del delta): un corte en S1 daba fail en ENV-01 y ENV-02. Con la traza hasta el lost
        de env_watch_start, fail(result_lost); con el deliver como ultimo evento, fail(result_timeout); tras recibir la
        pagina terminal 0, 1 o 4 de 6 y antes de encolar la siguiente, fail(incomplete_job_pages). Regla (E1 y el
        contrato de transporte, la de la r8 en S2-S4): lo que no llego a ocurrir por un corte es missing. Honestas,
        INCONCLUSO sin ningun fail, en offline y en diag. Controles que siguen en FALLA: una pagina saltada con la
        corrida seguida despues, el drenaje cortado con un job_free encolado detras (el escenario siguio) y un
        env_watch_start rechazado (un resultado observado, no una falta)."""

        def at_watch_lost(pdir, ops):
            _r8_cut_at_lost(pdir, ops["watch_op_id"])

        def at_watch_delivered(pdir, ops):
            _r9_cut_at_deliver(pdir, ops["watch_op_id"])

        def after_page(k):
            def alter(pdir, ops):
                pages = _terminal_job_read_ids(f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl"))
                self.assertEqual(len(pages), 6)
                _r8_cut_after(pdir, pages[k])

            return alter

        def page_3_skipped(pdir, ops):
            _drop_ops(pdir, [_terminal_job_read_ids(f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl"))[3]])

        def drain_cut_then_job_free(pdir, ops):
            after_page(1)(pdir, ops)
            bpath = pdir / "samples" / "bridge.jsonl"
            brows = f03_common.read_jsonl(bpath)
            job = _r8_watch_job_id(pdir, ops)
            t = float(brows[-1]["t_ms"]) + 10.0
            brows.append({"args": {"deadline_ms": 60000, "nk": [], "nv": [], "op_id": "9999aaaa9999aaaa-1", "peer":
                          "server", "sk": ["job"], "sv": [job], "verb": "job_free"}, "ev": "enq",
                          "op_id": "9999aaaa9999aaaa-1", "peer": "server", "t_ms": t, "verb": "job_free"})
            _write_jsonl(bpath, brows)

        def watch_rejected_busy(pdir, ops):
            bpath = pdir / "samples" / "bridge.jsonl"
            brows = f03_common.read_jsonl(bpath)
            for r in brows:
                if r.get("ev") == "result" and r.get("op_id") == ops["watch_op_id"]:
                    res_obj = dict(r["result"], status="rejected", reason="busy")
                    res_obj["read"] = {"has": [], "ncell": [], "ncol": [], "nk": [], "nv": [], "rows": 0, "scell": [],
                                       "scol": [], "sk": [], "sv": []}
                    r["result"] = res_obj
                    r["body_len"] = len(json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
            _write_jsonl(bpath, brows)

        variants = (
            ("watch_start_lost", at_watch_lost, ("missing", "result_lost")),
            ("watch_start_delivered_without_result", at_watch_delivered, ("missing", "result_timeout")),
            ("after_terminal_page_0_of_6", after_page(0), ("missing", "job_pages_cut_at_trace_end:1/6")),
            ("after_terminal_page_1_of_6", after_page(1), ("missing", "job_pages_cut_at_trace_end:2/6")),
            ("after_terminal_page_4_of_6", after_page(4), ("missing", "job_pages_cut_at_trace_end:5/6")),
            ("control_page_3_skipped_and_run_continued", page_3_skipped, ("fail", "incomplete_job_pages")),
            ("control_drain_cut_then_job_free", drain_cut_then_job_free, ("fail", "incomplete_job_pages")),
            ("control_watch_start_rejected_busy", watch_rejected_busy, ("fail", "watch_start_failed:rejected/busy")),
        )
        for build in ("offline", "diag"):
            for label, alter, expected in variants:
                with self.subTest(f"{build}_{label}"), tempfile.TemporaryDirectory() as tmp:
                    pdir = Path(tmp) / f"run_r9_s1cut_{label}"
                    if build == "offline":
                        ops = _build_synthetic_part(pdir)["ops"]
                    else:
                        ops = _partida_part(pdir, build=build)["ops"]
                    alter(pdir, ops)
                    verdict = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
                    by_id = _checks_by_id(verdict)
                    self.assertEqual((by_id["ENV-01"], by_id["ENV-02"]), (expected, expected), verdict)
                    if expected[0] == "missing":
                        self._r8_assert_inconclusive(verdict)
                    else:
                        self.assertEqual(verdict["exit_code"], 1, verdict)

    def test_pos_r9_first_slice_covered_from_the_watch_start(self) -> None:
        """Sol 4 (INCONCLUSO falso, en el delta y ya en la r7): con los eventos del puente en orden y el arranque del
        trabajo lento (env_watch_start encolado junto a preset_a_set, procesado a +6200 ms y con su resultado en h =
        9600), la primera consulta se encola en su plazo, 14600 (S + 5000), y el nucleo la procesa 27 frames despues, a
        tick 17300, tras el primer corte (17000); su resultado llega a 17302, antes del siguiente encolado (19600). La
        cadencia se cumple desde el arranque y ENV-02 daba missing(running_job_read_missing_before_seq_1) porque ninguna
        consulta se habia procesado antes de la primera rodaja. Regla: sin consulta procesada antes de una rodaja, su
        extremo inicial es el resultado acreditado de env_watch_start y la primera consulta tiene que caer en el primer
        vencimiento (S + 5000 ms y la tolerancia). PASA en diag y en retail. Controles: con la primera consulta dentro de
        la primera rodaja (14 frames de retraso) pasa con los dos; con la primera consulta 7000 ms despues del arranque
        sigue en missing."""
        missing_1 = {"ENV-02": ("missing", "running_job_read_missing_before_seq_1")}
        variants = (
            ("first_read_after_first_cut_diag", "diag", 5000.0, 27, True, {}),
            ("first_read_after_first_cut_retail", "retail", 5000.0, 27, True, {}),
            ("control_first_read_inside_first_slice", "diag", 5000.0, 14, False, {}),
            ("control_first_read_7000ms_after_start", "diag", 7000.0, 27, True, missing_1),
        )
        for label, build, first_after, delay, after_cut, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r9_first_{label}"
                ops, s1 = _r8_partida_s1(pdir, build, [100.0] * 3000)
                _r9_late_watch_start(pdir, ops, res_h_ms=9600.0, done_ms=8200.0, frame_done=82)
                start = _bridge_times(pdir, ops["watch_op_id"])["res_t_ms"]
                self.assertEqual(start, 9600.0)
                reads = _r8_runner_reads(
                    pdir, ops, s1, first_deadline_ms=start + first_after,
                    delay_frames=(lambda d: (lambda j: d if j == 0 else 2))(delay),
                )
                _r8_place_terminal_pages(pdir, reads["terminal"])
                first_cut = float(s1["rows"][1]["tick_ms"])
                self.assertEqual(first_cut, 17000.0)
                self.assertEqual(reads["marks"][0][1] > first_cut, after_cut)
                first_id = next(r["op_id"] for r in f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
                                if r.get("ev") == "enq" and r.get("verb") == "job_read")
                times = _bridge_times(pdir, first_id)
                self.assertEqual(times["enq_t_ms"], start + first_after)
                self.assertLess(times["res_t_ms"], reads["deadlines"][1])
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r9_identity_watch_job_is_its_op_id(self) -> None:
        """Sol 2 (ancla de identidad): con el op_id de env_watch_start intacto y el job de su resultado y el de todas las
        ordenes y respuestas job_read cambiados a otro id, coherentes entre si, daba seis pass: el ancla de la r8 solo
        ataba las respuestas al job que publico el arranque. El brief crea el trabajo con op.op_id (:90) y el nucleo
        lo publica en el resultado (DSBX_QA_Jobs.c:261-270): el trabajo esperado sale del op_id. Ahora ENV-01 y ENV-02
        salen missing(watch_job_not_its_op_id), en diag y en offline, y tambien con el resultado del arranque sin job.
        El constructor sintetico usa ya ese op_id (antes, un "-job1" aparte). Lo que no se afloja: con otro job y una
        violacion de clima en las filas, ENV-02 sigue en fail."""
        missing = {
            "ENV-01": ("missing", "watch_job_not_its_op_id"),
            "ENV-02": ("missing", "watch_job_not_its_op_id"),
        }

        def overcast_off_at_seq_10(row):
            if int(float(row["seq_n"])) == 10:
                row["overcast_actual"] = 0.70

        violation = {
            "ENV-01": ("missing", "watch_job_not_its_op_id"),
            "ENV-02": ("fail", "point_weather_violation_at_seq_10"),
        }
        variants = (
            ("start_and_reads_other_job_diag", "diag", "deaddeaddeaddead-5", None, missing),
            ("start_and_reads_other_job_offline", "offline", "deaddeaddeaddead-4", None, missing),
            ("start_without_job_reads_with_its_op_id_retail", "retail", None, None, missing),
            ("control_constructor_job_is_the_op_id", "diag", "", None, {}),
            ("control_other_job_with_a_weather_violation", "diag", "deaddeaddeaddead-5", overcast_off_at_seq_10,
             violation),
        )
        for label, build, job, rows_fn, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r9_id_{label}"
                if build == "offline":
                    ops = _build_synthetic_part(pdir)["ops"]
                else:
                    ops = _partida_part(pdir, build=build)["ops"]
                self.assertEqual(_r8_watch_job_id(pdir, ops), ops["watch_op_id"])
                if job != "":
                    changed = _r9_set_watch_job(pdir, ops, job)
                    self.assertGreaterEqual(changed, 6 if job is not None else 0)
                if rows_fn is not None:
                    _rewrite_watch_rows(pdir, rows_fn)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r9_cadence_each_deadline_has_its_page_0_read(self) -> None:
        """Sol 3 (PASA falso, en el delta): la r8 aplicaba la tolerancia de 1000 ms a cada hueco entre encolados, y se
        acumulaba: con un periodo de 5900 ms hay 50 sondeos en vez de 59 y daba PASA. Y una consulta de la pagina 1 del
        mismo trabajo en el lugar del sondeo 30 contaba como sondeo. Regla (brief :110: la pagina 0 cada 5000 ms): cada
        vencimiento, a 5000 k ms de la primera consulta (que llega en el primer vencimiento desde el arranque), tiene su
        consulta de la pagina 0 a 1000 ms o menos; la tolerancia va por vencimiento y no se acumula. Variantes, missing:
        periodos de 5900 y de 5700 ms, la consulta 30 de la pagina 1 (pedida y publicada) y la 30 pedida de la pagina 0
        con respuesta de la pagina 1. Controles que pasan con los dos: periodo de 5000 ms; la primera consulta 900 ms
        tarde y despues cada 5000 ms; y otra fase dentro del periodo (la primera a S + 2600)."""
        gap = lambda n: {"ENV-02": ("missing", f"running_job_read_cadence_gap_after_{n}")}  # noqa: E731
        variants = (
            # (etiqueta, build, primera tras S, periodo, consulta en running cambiada de pagina, esperado)
            ("period_5900_diag", "diag", 5000.0, 5900.0, None, gap(2)),
            ("period_5700_retail", "retail", 5000.0, 5700.0, None, gap(2)),
            ("read_30_of_page_1", "diag", 5000.0, 5000.0, (29, True, True), gap(29)),
            ("read_30_asked_page_0_answered_page_1", "diag", 5000.0, 5000.0, (29, False, True), gap(29)),
            ("control_period_5000", "diag", 5000.0, 5000.0, None, {}),
            ("control_first_900ms_late_then_period_5000", "retail", 5900.0, 5000.0, None, {}),
            ("control_phase_2600", "diag", 2600.0, 5000.0, None, {}),
        )
        for label, build, first_after, period, page, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r9_due_{label}"
                ops, s1 = _r8_partida_s1(pdir, build, [100.0] * 3000)
                start = _bridge_times(pdir, ops["watch_op_id"])["res_t_ms"]
                reads = _r8_runner_reads(pdir, ops, s1, first_deadline_ms=start + first_after, period_ms=period)
                _r8_place_terminal_pages(pdir, reads["terminal"])
                if period == 5900.0:
                    self.assertEqual(len(reads["marks"]), 50)
                if page is not None:
                    _r9_running_read_page(pdir, page[0], request=page[1], response=page[2])
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r9_s2_single_read_still_bounds_rejections_and_orders(self) -> None:
        """MEN 5 de Sol (en el delta): con los diez rechazos y la traza cortada justo antes de encolar post, el rechazo
        sellado a pre.res_t_ms - 0,01 y el env_set de mas entre los rechazos pasaban de FALLA a
        missing(missing_distinct_s2_reads). Regla: con una sola lectura de S2 encolada antes de los rechazos (pre, sin
        post), su resultado sigue acotando los rechazos por abajo, y un env_set encolado antes de un rechazo posterior
        (el testigo de que S2 seguia abierto) es una orden durante S2. Variantes, FALLA, en offline y en diag. Controles:
        el corte solo sigue en missing, y un env_set despues del ultimo rechazo (sin testigo) tambien."""

        def first_before_pre_result(pdir, ops):
            spath = pdir / "samples" / "scenario.jsonl"
            srows = f03_common.read_jsonl(spath)
            rej = [r for r in srows if r.get("ev") == "backend_gate" and r.get("decision") == "rejected"]
            rej[0]["h_ms"] = _bridge_times(pdir, ops["pre_op_id"])["res_t_ms"] - 0.01
            _write_jsonl(spath, srows)

        def env_set_between_rejections(pdir, ops):
            _r9_env_set_in_s2_at(pdir, ops, 108.0)

        def env_set_after_last_rejection(pdir, ops):
            _r9_env_set_in_s2_at(pdir, ops, 220.0)

        cut = {"ENV-03": ("missing", "missing_b_set_op_id"), "ENV-05": ("missing", "missing_b_set_op_id")}
        variants = (
            ("first_rejection_before_pre_result", first_before_pre_result,
             ("fail", "rejected_gate_outside_pre_post_interval")),
            ("env_set_between_rejections", env_set_between_rejections, ("fail", "env_set_enq_during_s2")),
            ("control_cut_before_post_alone", None, ("missing", "missing_distinct_s2_reads")),
            ("control_env_set_after_the_last_rejection", env_set_after_last_rejection,
             ("missing", "missing_distinct_s2_reads")),
        )
        for build in ("offline", "diag"):
            for label, fault, env04 in variants:
                with self.subTest(f"{build}_{label}"), tempfile.TemporaryDirectory() as tmp:
                    pdir = Path(tmp) / f"run_r9_s2one_{label}"
                    if build == "offline":
                        ops = _build_synthetic_part(pdir)["ops"]
                    else:
                        ops = _partida_part(pdir, build=build)["ops"]
                    if fault is not None:
                        fault(pdir, ops)
                    _r9_cut_before_enqueue(pdir, ops["post_op_id"])
                    rejected = [r for r in f03_common.read_jsonl(pdir / "samples" / "scenario.jsonl")
                                if r.get("ev") == "backend_gate" and r.get("decision") == "rejected"]
                    self.assertEqual(len(rejected), 10)
                    self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), dict(cut, **{"ENV-04": env04}))

    def test_neg_r9_terminal_pages_publish_the_same_end_tick_as_final(self) -> None:
        """MEN 6 de Sol (en el delta): con FINAL y la pagina 0 en 302000 ms y end_tick_ms de la pagina 1 en 301000 ms daba
        seis pass: la r8 solo contrastaba la primera consulta terminal. EndJob fija end_tick_ms una sola vez, en el
        OnTick de FINAL (DSBX_QA_Jobs.c:381 y :397; brief :96), y la sonda lo publica en cada pagina
        (DSBX_QA_Probe.c:1584 y :1592). Regla: cada pagina terminal que acredita se procesa en el frame de FINAL o despues
        y publica el mismo end_tick_ms, el de FINAL (50 ms de holgura). Variantes, FALLA: la pagina 1 1000 ms antes; la
        pagina 3 20 ms despues de las demas (dentro de la holgura, pero distinta); todas 200 ms despues de FINAL; y el
        sobre de la pagina 2 diez frames y 1000 ms antes de FINAL. Control: todas en el tick de FINAL, PASA."""
        variants = (
            ("page_1_end_tick_1000ms_before_final", lambda p: -1000.0 if p == 1 else 0.0, None,
             "job_end_tick_before_final_row"),
            ("page_3_end_tick_20ms_after_the_others", lambda p: 20.0 if p == 3 else 0.0, None,
             "job_end_tick_differs_between_pages"),
            ("all_pages_end_tick_200ms_after_final", lambda p: 200.0, None, "job_end_tick_after_final_row"),
            ("page_2_processed_ten_frames_before_final", lambda p: 0.0, {2: (-10.0, -1000.0)},
             "terminal_job_read_before_final_row"),
            ("control_all_pages_end_tick_at_final", lambda p: 0.0, None, None),
        )
        for label, delta, envelope, detail in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r9_end_{label}"
                _partida_part(pdir, build="diag")
                self.assertEqual(_r9_set_terminal_pages(pdir, delta, envelope), 6)
                expected = {"ENV-02": ("fail", detail)} if detail else {}
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    def test_neg_r9_out_of_delta_partial_set_mark_and_orders_during_s2(self) -> None:
        """Fuera del delta (Sol los mantiene de las pasadas): atk33 y menores3/m4 daban PASA. atk33: partial_set a +1,3 s
        de b_set y partial_read a +125,3 s cumplian ENV-03(c), que miraba el avance en partial_read; el brief lo pide
        «entre b_set y partial_set» (ENV-03(c), :144) y el runner espera >= 125000 ms antes de enviar partial_set
        (:117). Regla: tambien en la marca de partial_set, con el umbral de 120000 ms. m4: un ambient_set con fog = 1.05
        encolado al server entre pre y post; en S2 el runner solo registra los rechazos (:114) y ENV-04 cuenta solo los
        env_set. Regla: entre pre y post no se encola ninguna orden de otro verbo (salvo env_read). Variantes, FALLA:
        las dos, m4 tambien con post sin resultado y con la traza cortada antes de post. Control honesto: PASA."""
        ambient = {"fog": 1.05}

        def early_partial(pdir, ops):
            _r9_partial_set_early(pdir, ops, 1300.0)

        def ambient_in_s2(pdir, ops):
            _r9_order_in_s2(pdir, ops, "ambient_set", ambient, 30.0)

        def ambient_post_without_result(pdir, ops):
            ambient_in_s2(pdir, ops)
            _r7_drop_result(pdir, ops["post_op_id"])

        def ambient_post_cut(pdir, ops):
            ambient_in_s2(pdir, ops)
            _r9_cut_before_enqueue(pdir, ops["post_op_id"])

        m4 = ("fail", "order_during_s2:ambient_set")
        cut = {"ENV-03": ("missing", "missing_b_set_op_id"), "ENV-05": ("missing", "missing_b_set_op_id")}
        variants = (
            ("atk33_partial_set_1300ms_after_b_set", "offline", early_partial,
             {"ENV-03": ("fail", "partial_set_before_2min_from_b_set")}),
            ("m4_ambient_set_between_pre_and_post_offline", "offline", ambient_in_s2, {"ENV-04": m4}),
            ("m4_ambient_set_between_pre_and_post_diag", "diag", ambient_in_s2, {"ENV-04": m4}),
            ("m4_ambient_set_post_without_result", "offline", ambient_post_without_result, {"ENV-04": m4}),
            ("m4_ambient_set_post_cut", "diag", ambient_post_cut, dict(cut, **{"ENV-04": m4})),
            ("control_honest_offline", "offline", None, {}),
        )
        for label, build, alter, expected in variants:
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                pdir = Path(tmp) / f"run_r9_out_{label}"
                if build == "offline":
                    ops = _build_synthetic_part(pdir)["ops"]
                else:
                    ops = _partida_part(pdir, build=build)["ops"]
                if alter is not None:
                    alter(pdir, ops)
                if label.startswith("atk33"):
                    bs = _result_num(pdir, ops["b_set_op_id"])
                    ps = _result_num(pdir, ops["partial_set_op_id"])
                    pr = _result_num(pdir, ops["partial_read_op_id"])
                    self.assertEqual(ps["set_tick_ms"] - bs["set_tick_ms"], 1300.0)
                    self.assertGreaterEqual(pr["tick_ms"] - bs["set_tick_ms"], 125000.0)
                self._assert_checks(s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), expected)

    # --- Ronda 10: hallazgo 1 de Sol sobre 7573d0d (LAST_sol_s_tiempo_conf8.md), la fase de los vencimientos ---

    def _r10_eval(self, label: str, build: str, first_after_ms: float, jitter_ms=None, period_ms: float = 5000.0):
        """Ronda 10: evalua una parte de _r10_partida; devuelve (veredicto, cadencia, consultas)."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / f"run_r10_{label}"
            ops, reads = _r10_partida(
                pdir, build, first_after_ms=first_after_ms, jitter_ms=jitter_ms, period_ms=period_ms
            )
            return s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), _r10_cadence(pdir, ops), reads

    def test_pos_r10_cadence_sol_first_read_plus_900_third_minus_500(self) -> None:
        """Hallazgo 1 de Sol sobre 7573d0d (INCONCLUSO falso sobre evidencia valida, en el delta): con plazos S + 5000
        k, la primera consulta encolada +900 ms y la tercera -500 ms (S + 5900, 10000, 14500, 20000...), con los
        resultados en orden y una sola orden en vuelo. Cada vencimiento tiene su consulta a 1000 ms o menos, pero la r9
        anclaba la fase en la primera consulta, esperaba la tercera en S + 15900 y daba
        missing(running_job_read_cadence_gap_after_3). Regla de la r10: basta una fase comun phi en [S, S + 6000] con
        una consulta distinta a 1000 ms o menos de cada phi + 5000 k; aqui vale cualquier phi en [S + 4900, S + 5500].
        PASA en diag y en retail. En offline ENV-02 no juzga la cadencia y la parte ya pasaba con 7573d0d; la regla,
        mirada sola, tambien la acepta ahora."""
        sol = lambda j: {0: 900.0, 2: -500.0}.get(j, 0.0)  # noqa: E731
        for build in ("diag", "retail", "offline"):
            with self.subTest(build):
                verdict, cad, reads = self._r10_eval(f"sol_{build}", build, 5000.0, sol)
                self.assertEqual(reads["running"][:5], [5900.0, 10000.0, 14500.0, 20000.0, 25000.0])
                self.assertEqual((len(reads["running"]), reads["terminal_rel"]), (59, 300000.0))
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
                self._assert_checks(verdict, {})

    def test_pos_r10_cadence_common_phase_inside_the_first_period(self) -> None:
        """Encargo r10: la fase de la serie es libre dentro del primer periodo y la tolerancia va por vencimiento, sin
        anclar la fase en la primera consulta. PASA, en diag y en retail: una fase uniforme (S + 2500 + 5000 k, y S +
        6000 + 5000 k, la cota del primer periodo); un vaiven de +-950 ms alrededor de S + 5000 + 5000 k que empieza en
        +950 (huecos de 4050 y 5950 ms; phi en [S + 4950, S + 5050]); el mismo con la consulta 30 a +1050 ms, que solo
        admite phi = S + 5050 (un unico punto, que un barrido grueso perderia); y un cambio de fase de 1900 ms, por
        debajo de dos tolerancias, desde la consulta 31: adelante en dos pasos de 950 ms y atras de golpe (cabe una phi
        entre las dos fases). Con 7573d0d pasan las uniformes; las demas daban missing, porque la serie de la primera
        consulta pierde algun vencimiento."""
        variants = (
            # (etiqueta, build, primer plazo tras S, desplazamiento de cada encolado, primeros encolados tras S)
            ("uniform_phase_2500_diag", "diag", 2500.0, None, [2500.0, 7500.0, 12500.0]),
            ("uniform_phase_6000_bound_retail", "retail", 6000.0, None, [6000.0, 11000.0, 16000.0]),
            ("sway_950_diag", "diag", 5000.0, _r10_sway_950(), [5950.0, 10000.0, 14050.0]),
            ("sway_950_read_30_at_plus_1050_retail", "retail", 5000.0, _r10_sway_950(29, 1050.0),
             [5950.0, 10000.0, 14050.0]),
            ("phase_forward_1900_in_two_steps_diag", "diag", 2000.0, _r10_phase_change(30, 1900.0, 2),
             [2000.0, 7000.0, 12000.0]),
            ("phase_back_1900_retail", "retail", 4100.0, _r10_phase_change(30, -1900.0), [4100.0, 9100.0, 14100.0]),
        )
        for label, build, first_after, jitter, head in variants:
            with self.subTest(label):
                verdict, cad, reads = self._r10_eval(label, build, first_after, jitter)
                self.assertEqual(reads["running"][:3], head)
                if label.startswith("sway_950_read_30"):
                    self.assertEqual(reads["running"][28:31], [145950.0, 151050.0, 154050.0])
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
                self._assert_checks(verdict, {})

    def test_neg_r10_cadence_phase_jump_without_a_common_phase(self) -> None:
        """Encargo r10 (lo que no se afloja): un cambio de fase de 2100 ms a mitad de serie, desde la consulta 31, por
        encima de dos tolerancias, no admite fase comun: ninguna phi deja a 1000 ms o menos las consultas de antes y las
        de despues. De S + 2000 + 5000 k a S + 4100 + 5000 k de golpe (el hueco de 7100 ms tambien lo caza la regla del
        hueco de la r8, que da el detalle de ENV-02) o en tres pasos de 700 ms (huecos de 5700 ms: solo lo caza la fase
        comun); y el simetrico hacia atras, de S + 4100 + 5000 k a S + 2000 + 5000 k de golpe (un hueco de 2900 ms).
        missing, nunca pass, en ENV-02 y en la regla mirada sola. 7573d0d tambien los caza: la r10 solo acepta trazas
        que la r9 no aceptaba."""
        gap = lambda n: f"running_job_read_cadence_gap_after_{n}"  # noqa: E731
        variants = (
            # (etiqueta, build, primer plazo tras S, desplazamiento, detalle de ENV-02, de la regla, del hueco de la r8)
            ("forward_2100_at_once_diag", "diag", 2000.0, _r10_phase_change(30, 2100.0), gap(30), gap(30), gap(30)),
            ("forward_2100_in_three_steps_retail", "retail", 2000.0, _r10_phase_change(30, 2100.0, 3), gap(31),
             gap(31), ""),
            ("back_2100_at_once_diag", "diag", 4100.0, _r10_phase_change(30, -2100.0), gap(31), gap(31), ""),
        )
        for label, build, first_after, jitter, env02, rule, r8_gap in variants:
            with self.subTest(label):
                verdict, cad, _reads = self._r10_eval(label, build, first_after, jitter)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), r8_gap)
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), rule)
                self._assert_checks(verdict, {"ENV-02": ("missing", env02)})

    def test_neg_r10_cadence_window_without_its_read(self) -> None:
        """Encargo r10 (lo que no se afloja): un vencimiento sin consulta en su ventana, para toda phi admisible, es
        missing. Sin la consulta 31 de una serie uniforme (un hueco de 10000 ms, que tambien caza la regla del hueco de
        la r8); y, con el vaiven de +-950 ms, que deja phi en [S + 4950, S + 5050], la consulta 30 a +1100 ms en vez de
        0 (huecos de 5150 y 2950 ms: solo lo caza la fase comun; con +1050 ms pasa, en
        test_pos_r10_cadence_common_phase_inside_the_first_period). El detalle cuenta las consultas como la r9, desde la
        serie de la primera consulta. missing en ENV-02 y en la regla mirada sola."""
        gap = lambda n: f"running_job_read_cadence_gap_after_{n}"  # noqa: E731
        variants = (
            ("read_31_omitted_diag", "diag", 5000.0, lambda j: 0.0 if j < 30 else 5000.0, gap(30), gap(30), gap(30)),
            ("sway_950_read_30_at_plus_1100_retail", "retail", 5000.0, _r10_sway_950(29, 1100.0), gap(3), gap(3), ""),
        )
        for label, build, first_after, jitter, env02, rule, r8_gap in variants:
            with self.subTest(label):
                verdict, cad, reads = self._r10_eval(label, build, first_after, jitter)
                if label.startswith("sway"):
                    self.assertEqual(reads["running"][28:31], [145950.0, 151100.0, 154050.0])
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), r8_gap)
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), rule)
                self._assert_checks(verdict, {"ENV-02": ("missing", env02)})

    def test_neg_r10_cadence_two_windows_cannot_share_one_read(self) -> None:
        """Encargo r10 (lo que no se afloja): cada vencimiento tiene su propia consulta; una no sirve a dos. Las
        consultas 31 y 32 de una serie uniforme cambiadas por una sola a mitad de camino entre sus plazos (huecos de
        7500 ms, que tambien caza la regla del hueco de la r8); y siete vencimientos con seis consultas sin pasar el
        limite de la r8: desde la consulta 31, cinco huecos de 6000 ms, y la serie sigue en su fase un periodo despues.
        Una regla que mirara cada vencimiento por separado, con su propia fase, contaria una consulta para dos; con una
        fase comun las ventanas no se solapan y falta una. missing en ENV-02 y en la regla mirada sola."""
        gap = lambda n: f"running_job_read_cadence_gap_after_{n}"  # noqa: E731
        midway = lambda j: 0.0 if j < 30 else (2500.0 if j == 30 else 5000.0)  # noqa: E731
        six_for_seven = lambda j: 0.0 if j < 30 else (1000.0 * (j - 29) if j < 34 else 5000.0)  # noqa: E731
        variants = (
            ("reads_31_and_32_as_one_midway_diag", "diag", 5000.0, midway, gap(30), gap(30), gap(30)),
            ("six_reads_for_seven_deadlines_gaps_6000_retail", "retail", 5000.0, six_for_seven, gap(31), gap(31), ""),
        )
        for label, build, first_after, jitter, env02, rule, r8_gap in variants:
            with self.subTest(label):
                verdict, cad, reads = self._r10_eval(label, build, first_after, jitter)
                if label.startswith("six"):
                    self.assertEqual(reads["running"][29:36], [150000.0, 156000.0, 162000.0, 168000.0, 174000.0,
                                                               180000.0, 185000.0])
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), r8_gap)
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), rule)
                self._assert_checks(verdict, {"ENV-02": ("missing", env02)})

    def test_neg_r10_cadence_period_5900_still_missing(self) -> None:
        """Encargo r10 (lo que no se afloja): con la fase libre, la tolerancia sigue sin acumularse. Un periodo de 5900
        ms deja menos consultas que vencimientos, empiece donde empiece (S + 5000, como en la r9, o S + 1000); y uno de
        5050 ms llega a 2900 ms de deriva entre la primera y la ultima consulta, mas de dos tolerancias, asi que ninguna
        phi sirve a todos los vencimientos. missing con el detalle de la r9, en ENV-02 y en la regla mirada sola."""
        gap = lambda n: f"running_job_read_cadence_gap_after_{n}"  # noqa: E731
        variants = (
            ("period_5900_diag", "diag", 5000.0, 5900.0, 50, gap(2)),
            ("period_5900_first_at_1000_retail", "retail", 1000.0, 5900.0, 51, gap(2)),
            ("period_5050_diag", "diag", 4000.0, 5050.0, 59, gap(21)),
        )
        for label, build, first_after, period, n_reads, detail in variants:
            with self.subTest(label):
                verdict, cad, reads = self._r10_eval(label, build, first_after, period_ms=period)
                self.assertEqual(len(reads["running"]), n_reads)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), detail)
                self._assert_checks(verdict, {"ENV-02": ("missing", detail)})

    # --- Ronda 11: hallazgo 1 de Sol sobre 1b3c34c (LAST_sol_s_tiempo_conf9.md), la cadencia en us enteros ---
    # Cada borde de la cadencia, con sellos de fraccion no representable en binario: el empate exacto en us pasa (en
    # 1b3c34c, Fraction del float o la resta en float lo rompian), 1 us dentro pasa y 1 us fuera sigue en missing. El
    # reloj se corre una cantidad, con fraccion de ms, con la que el float de 1b3c34c rompia ese empate; su origen es
    # libre.

    def _r11_eval(self, label: str, build: str, offsets, shift_ms: float):
        """Ronda 11: evalua una parte de _r11_partida; devuelve (veredicto, cadencia, encolados en running)."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / f"run_r11_{label}"
            ops, _reads = _r11_partida(pdir, build, offsets, shift_ms)
            cad = _r10_cadence(pdir, ops)
            return s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), cad, [m[2] for m in cad["running"]]

    def test_pos_r11_cadence_sol_plus_0_002_ms_on_every_bridge_stamp(self) -> None:
        """Hallazgo 1 de Sol sobre 1b3c34c (INCONCLUSO falso sobre evidencia valida, en el delta): primer plazo en S +
        4900, el vaiven de +-950 ms y la consulta 30 a +1050 ms (59 sondeos, cada uno en su ventana), con el reloj del
        bridge corrido +0,002 ms. La 3 (S + 13950) y la 30 (S + 150950) fijan la misma phi, S + 4950, en el borde
        inferior y en el superior de sus ventanas: en us el empate es exacto (e_30 - e_3 = 137000 ms), pero en binario
        e_30 - e_3 pasa de 137000 y 1b3c34c daba missing(running_job_read_cadence_gap_after_3). Regla de la r11: la
        cadencia en us enteros. PASA en diag; en offline ENV-02 no juzga la cadencia, pero la regla, mirada sola,
        tambien lo acepta. Con la consulta 30 1 us antes (+1049,999 ms), phi tiene 1 us de holgura y pasa."""
        for label, build, edge_us in (("tie_diag", "diag", 0), ("tie_offline", "offline", 0),
                                      ("one_us_inside_retail", "retail", -1)):
            with self.subTest(label):
                verdict, cad, enqs = self._r11_eval(label, build, _r11_sol_offsets(edge_us), 0.002)
                start = cad["start_t_ms"]
                self.assertEqual(len(enqs), 59)
                self.assertEqual(_r11_exact(start), _r11_exact(2007.002))
                self.assertEqual(_r11_exact(enqs[2]) - _r11_exact(start), 13950)
                self.assertEqual((_r11_exact(enqs[29]) - _r11_exact(start)) * 1000, 150950000 + edge_us)
                if edge_us == 0:
                    self.assertGreater(_r11_exact(enqs[29], True) - _r11_exact(enqs[2], True), 137000)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
                self._assert_checks(verdict, {})

    def test_neg_r11_cadence_sol_read_30_one_us_past_its_window(self) -> None:
        """Encargo r11 (lo que no se afloja): el caso de Sol con la consulta 30 1 us despues del borde (+1050,001 ms):
        phi tendria que ser S + 4950 como mucho (la 3) y S + 4950,001 como poco (la 30), y no existe. missing
        (running_job_read_cadence_gap_after_3), en ENV-02 y en la regla mirada sola, en diag y en retail."""
        gap = "running_job_read_cadence_gap_after_3"
        for build in ("diag", "retail"):
            with self.subTest(build):
                verdict, cad, enqs = self._r11_eval(f"sol_out_{build}", build, _r11_sol_offsets(1), 0.002)
                self.assertEqual((_r11_exact(enqs[29]) - _r11_exact(enqs[2])) * 1000, 137000001)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), gap)
                self._assert_checks(verdict, {"ENV-02": ("missing", gap)})

    def test_pos_r11_cadence_tie_on_the_upper_edge_of_a_window(self) -> None:
        """Encargo r11: el empate en el borde superior de una ventana. Fase S + 6000 + 5000 k, la cota de phi; la
        consulta 30 en S + 152000, el borde superior de su ventana, exige phi >= S + 6000, y solo vale phi = S + 6000
        (_r11_upper_edge_offsets). Con el reloj corrido +0,002 ms, en us el empate es exacto, pero en binario e_30 - S
        pasa de 152000 y 1b3c34c daba missing(running_job_read_cadence_gap_after_29). PASA; con la 30 1 us antes, phi
        tiene 1 us de holgura y pasa."""
        for label, build, edge_us in (("tie_diag", "diag", 0), ("one_us_inside_retail", "retail", -1)):
            with self.subTest(label):
                verdict, cad, enqs = self._r11_eval(label, build, _r11_upper_edge_offsets(edge_us), 0.002)
                start = cad["start_t_ms"]
                self.assertEqual(len(enqs), 59)
                self.assertEqual(_r11_exact(enqs[0]) - _r11_exact(start), 5500)
                self.assertEqual((_r11_exact(enqs[29]) - _r11_exact(start)) * 1000, 152000000 + edge_us)
                self.assertEqual(_r11_exact(cad["terminal_enq_t_ms"]) - _r11_exact(start), 301000)
                if edge_us == 0:
                    self.assertGreater(_r11_exact(enqs[29], True) - _r11_exact(start, True), 152000)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
                self._assert_checks(verdict, {})

    def test_neg_r11_cadence_one_us_past_the_upper_edge_of_a_window(self) -> None:
        """Encargo r11 (lo que no se afloja): la consulta 30 de _r11_upper_edge_offsets 1 us despues del borde superior
        (S + 152000,001): exigiria phi > S + 6000, fuera del primer periodo. missing
        (running_job_read_cadence_gap_after_29), en ENV-02 y en la regla mirada sola."""
        gap = "running_job_read_cadence_gap_after_29"
        for build in ("diag", "retail"):
            with self.subTest(build):
                verdict, cad, enqs = self._r11_eval(f"upper_out_{build}", build, _r11_upper_edge_offsets(1), 0.002)
                self.assertEqual((_r11_exact(enqs[29]) - _r11_exact(cad["start_t_ms"])) * 1000, 152000001)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), gap)
                self._assert_checks(verdict, {"ENV-02": ("missing", gap)})

    def test_pos_r11_cadence_tie_on_the_lower_edge_of_a_window_and_on_the_end(self) -> None:
        """Encargo r11: el empate en el borde inferior de una ventana y en el criterio de fin. Fase S + 5000 + 5000 k;
        la consulta 30 en S + 149000, el borde inferior de su ventana, exige phi <= S + 5000, y la terminal en S +
        301000, justo donde se cierra la ventana del vencimiento 59, exige phi >= S + 5000 (_r11_lower_edge_offsets).
        Con el reloj corrido +3000,068 ms (S en 5007,068), en us los dos limites coinciden, pero en binario T - e_30
        pasa de 152000 y 1b3c34c daba missing. Dos variantes: la primera consulta en S + 5000 (phi = e_1; lo decide la
        serie de la r9, con su criterio de fin due + tol >= T) y en S + 5300 (lo decide la busqueda de phi). PASA; con
        la 30 1 us despues o la terminal 1 us antes, phi tiene 1 us de holgura y pasa."""
        variants = (
            # (etiqueta, build, primera consulta tras S, us de mas en la consulta 30, us de mas en la terminal)
            ("tie_r9_series_diag", "diag", 5000.0, 0, 0),
            ("tie_phi_search_retail", "retail", 5300.0, 0, 0),
            ("read_30_one_us_inside_r9_series_retail", "retail", 5000.0, 1, 0),
            ("terminal_one_us_inside_r9_series_diag", "diag", 5000.0, 0, -1),
            ("read_30_one_us_inside_phi_search_diag", "diag", 5300.0, 1, 0),
            ("terminal_one_us_inside_phi_search_retail", "retail", 5300.0, 0, -1),
        )
        for label, build, first, edge_k, edge_end in variants:
            with self.subTest(label):
                offsets = _r11_lower_edge_offsets(first, edge_k, edge_end)
                verdict, cad, enqs = self._r11_eval(label, build, offsets, 3000.068)
                start, term = cad["start_t_ms"], cad["terminal_enq_t_ms"]
                self.assertEqual(len(enqs), 59)
                self.assertEqual(_r11_exact(start), _r11_exact(5007.068))
                self.assertEqual(_r11_exact(enqs[0]) - _r11_exact(start), first)
                self.assertEqual((_r11_exact(enqs[29]) - _r11_exact(start)) * 1000, 149000000 + edge_k)
                self.assertEqual((_r11_exact(term) - _r11_exact(start)) * 1000, 301000000 + edge_end)
                if edge_k == edge_end == 0:
                    self.assertGreater(_r11_exact(term, True) - _r11_exact(enqs[29], True), 152000)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
                self._assert_checks(verdict, {})

    def test_neg_r11_cadence_one_us_before_the_lower_edge_or_past_the_end(self) -> None:
        """Encargo r11 (lo que no se afloja): en _r11_lower_edge_offsets, la consulta 30 1 us antes del borde inferior
        (phi <= S + 4999,999) o la terminal 1 us despues del cierre de la ventana 59 (phi >= S + 5000,001): no existe
        phi. missing, en ENV-02 y en la regla mirada sola, con las dos primeras consultas; el detalle cuenta como la r9,
        desde la serie de la primera consulta."""
        gap = lambda n: f"running_job_read_cadence_gap_after_{n}"  # noqa: E731
        variants = (
            # (etiqueta, build, primera consulta tras S, us de mas en la 30, us de mas en la terminal, detalle)
            ("read_30_one_us_out_r9_series_diag", "diag", 5000.0, -1, 0, gap(30)),
            ("terminal_one_us_out_r9_series_retail", "retail", 5000.0, 0, 1, gap(59)),
            ("read_30_one_us_out_phi_search_retail", "retail", 5300.0, -1, 0, gap(30)),
            ("terminal_one_us_out_phi_search_diag", "diag", 5300.0, 0, 1, gap(30)),
        )
        for label, build, first, edge_k, edge_end, detail in variants:
            with self.subTest(label):
                offsets = _r11_lower_edge_offsets(first, edge_k, edge_end)
                verdict, cad, enqs = self._r11_eval(label, build, offsets, 3000.068)
                start = cad["start_t_ms"]
                self.assertEqual((_r11_exact(enqs[29]) - _r11_exact(start)) * 1000, 149000000 + edge_k)
                self.assertEqual((_r11_exact(cad["terminal_enq_t_ms"]) - _r11_exact(start)) * 1000,
                                 301000000 + edge_end)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), detail)
                self._assert_checks(verdict, {"ENV-02": ("missing", detail)})

    def test_pos_r11_cadence_tie_on_the_first_period_bound(self) -> None:
        """Encargo r11: el empate en la cota del primer periodo. La primera consulta en S + 6000 ms justos, la cota de
        la primera consulta (5000 ms y la tolerancia) y el limite del hueco de la r8 desde S; despues, cada 5000 ms
        (_r11_first_bound_offsets). Con el reloj corrido +1000,004 ms (S en 3007,004), en us el empate es exacto, pero
        en float e_1 - S pasa de 6000 y 1b3c34c daba missing(running_job_read_cadence_gap_after_0) por las dos reglas.
        PASA; con la primera 1 us antes, tambien."""
        for label, build, edge_us in (("tie_diag", "diag", 0), ("one_us_inside_retail", "retail", -1)):
            with self.subTest(label):
                verdict, cad, enqs = self._r11_eval(label, build, _r11_first_bound_offsets(edge_us), 1000.004)
                start = cad["start_t_ms"]
                self.assertEqual(len(enqs), 59)
                self.assertEqual(_r11_exact(start), _r11_exact(3007.004))
                self.assertEqual((_r11_exact(enqs[0]) - _r11_exact(start)) * 1000, 6000000 + edge_us)
                if edge_us == 0:
                    self.assertGreater(enqs[0] - start, 6000.0)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
                self._assert_checks(verdict, {})

    def test_neg_r11_cadence_first_read_one_us_past_the_first_period_bound(self) -> None:
        """Encargo r11 (lo que no se afloja): la primera consulta de _r11_first_bound_offsets 1 us despues de la cota
        (S + 6000,001): falta la primera. missing(running_job_read_cadence_gap_after_0) por la regla del hueco de la r8,
        que da el detalle de ENV-02, y por la cota de la primera consulta, mirada sola."""
        gap = "running_job_read_cadence_gap_after_0"
        for build in ("diag", "retail"):
            with self.subTest(build):
                verdict, cad, enqs = self._r11_eval(f"first_out_{build}", build, _r11_first_bound_offsets(1), 1000.004)
                self.assertEqual((_r11_exact(enqs[0]) - _r11_exact(cad["start_t_ms"])) * 1000, 6000001)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), gap)
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), gap)
                self._assert_checks(verdict, {"ENV-02": ("missing", gap)})

    def test_pos_r11_cadence_tie_on_the_r8_gap_limit(self) -> None:
        """Encargo r11: el hueco de la r8 justo en el limite. Fase S + 5000 + 5000 k, la consulta 25 a -500 ms y la 26 a
        +500 ms: un hueco de 6000 ms justos entre dos consultas en running, con holgura para phi (_r11_r8_gap_offsets).
        Con el reloj corrido +0,002 ms, en us el hueco es de 6000 ms, pero en binario pasa de 6000 y 1b3c34c daba
        missing(running_job_read_cadence_gap_after_25) por la regla del hueco. PASA; con la 26 1 us antes, tambien."""
        for label, build, edge_us in (("tie_diag", "diag", 0), ("one_us_inside_retail", "retail", -1)):
            with self.subTest(label):
                verdict, cad, enqs = self._r11_eval(label, build, _r11_r8_gap_offsets(edge_us), 0.002)
                self.assertEqual(len(enqs), 59)
                self.assertEqual((_r11_exact(enqs[25]) - _r11_exact(enqs[24])) * 1000, 6000000 + edge_us)
                if edge_us == 0:
                    self.assertGreater(_r11_exact(enqs[25], True) - _r11_exact(enqs[24], True), 6000)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
                self._assert_checks(verdict, {})

    def test_neg_r11_cadence_r8_gap_one_us_over_the_limit(self) -> None:
        """Encargo r11 (lo que no se afloja): la consulta 26 de _r11_r8_gap_offsets 1 us mas tarde: un hueco de 6000,001
        ms. missing(running_job_read_cadence_gap_after_25) por la regla del hueco de la r8, que da el detalle de ENV-02;
        la fase comun, mirada sola, sigue pasando (phi tiene holgura)."""
        gap = "running_job_read_cadence_gap_after_25"
        for build in ("diag", "retail"):
            with self.subTest(build):
                verdict, cad, enqs = self._r11_eval(f"r8_gap_out_{build}", build, _r11_r8_gap_offsets(1), 0.002)
                self.assertEqual((_r11_exact(enqs[25]) - _r11_exact(enqs[24])) * 1000, 6000001)
                self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), gap)
                self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
                self._assert_checks(verdict, {"ENV-02": ("missing", gap)})

    # --- Ronda 12: los empates con sellos del puente que seguian en float (LAST_sol_s_tiempo_conf10.md y conf10b) ---
    # La cobertura de rodajas de ENV-02, en sus dos ramas, y el 5 % de ENV-01, en us enteros. El empate exacto en us, en
    # diag y con sellos de fraccion no representable en binario, pasa (en 6cdccdc la resta en float lo rompia hacia el
    # lado que rechaza); el mismo borde 1 us fuera sigue en missing, como en 6cdccdc.

    def _r12_eval(self, label: str, build_part) -> tuple[dict, dict]:
        """Ronda 12: construye una parte con build_part(pdir), que devuelve sus ordenes, y la evalua. Devuelve
        (veredicto, datos): la cadencia que mide el evaluador, el encolado de preset_a_set, el resultado de s1_end_read
        y las filas del trabajo."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / f"run_r12_{label}"
            ops = build_part(pdir)
            data = {
                "cad": _r10_cadence(pdir, ops),
                "pa_enq": _bridge_times(pdir, ops["preset_a_set_op_id"])["enq_t_ms"],
                "s1_end_res": _bridge_times(pdir, ops["s1_end_read_op_id"])["res_t_ms"],
                "rows": _watch_rows(pdir),
            }
            return s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT), data

    def test_pos_r12_slice_covered_by_reads_tied_at_the_6000_ms_limit(self) -> None:
        """Sol, conf10 (el BLOQ de fuera del delta de la r11, INCONCLUSO falso): una rodaja sin consulta en running
        dentro queda cubierta si la consulta anterior a la rodaja y la siguiente de la secuencia distan como mucho 5000
        ms y la tolerancia, y 6cdccdc lo comparaba en float. Traza (_r12_slice_partida): los frames de Sol de la r7,
        ([100] x 147 + [1000]) x 19 + [100] x 17, dejan una ultima rodaja de 1700 ms sin consulta dentro; la ultima
        consulta en running va en 522000,001 y la terminal en 528000,001, 6000 ms justos despues. En us el empate es
        exacto, pero en float la resta da 6000,000000000058 y 6cdccdc daba
        missing(running_job_read_missing_before_seq_20). El hueco de la r8 y la fase comun, ya en us, pasan. Regla de
        la r12: los dos encolados y la cota en us enteros (_cadence_us), con <=. PASA en diag."""
        dts = self._r7_overshoot_dts([1000.0] * 19, 0, [100.0] * 17)
        verdict, data = self._r12_eval("slice_tie_diag", lambda p: _r12_slice_partida(p, "diag", dts, 0))
        cad, rows = data["cad"], data["rows"]
        enqs = [m[2] for m in cad["running"]]
        last, term = enqs[-1], cad["terminal_enq_t_ms"]
        self.assertEqual(len(enqs), 59)
        self.assertEqual(float(rows[-1]["tick_ms"]) - float(rows[-2]["tick_ms"]), 1700.0)
        self.assertFalse(any(float(rows[-2]["frame"]) <= m[0] < float(rows[-1]["frame"]) for m in cad["running"]))
        self.assertEqual((_r11_exact(last), _r11_exact(term)), (_r11_exact(522000.001), _r11_exact(528000.001)))
        self.assertGreater(term - last, 6000.0)
        self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
        self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
        self._assert_checks(verdict, {})

    def test_neg_r12_slice_reads_one_us_over_the_6000_ms_limit(self) -> None:
        """Encargo r12 (lo que no se afloja): la traza de _r12_slice_partida con la terminal 1 us mas tarde, en
        528000,002. La ultima consulta en running y la terminal distan 6000,001 ms y la rodaja final de 1700 ms queda
        sin cubrir: missing(running_job_read_missing_before_seq_20), como en 6cdccdc. El hueco de la r8, mirado solo,
        tambien lo caza (running_job_read_cadence_gap_after_59); la fase comun, mirada sola, pasa (vale una phi mas
        tardia, con la que el vencimiento 59 no se exige)."""
        dts = self._r7_overshoot_dts([1000.0] * 19, 0, [100.0] * 17)
        verdict, data = self._r12_eval("slice_out_diag", lambda p: _r12_slice_partida(p, "diag", dts, 1))
        cad, rows = data["cad"], data["rows"]
        enqs = [m[2] for m in cad["running"]]
        self.assertEqual(len(enqs), 59)
        self.assertFalse(any(float(rows[-2]["frame"]) <= m[0] < float(rows[-1]["frame"]) for m in cad["running"]))
        self.assertEqual((_r11_exact(cad["terminal_enq_t_ms"]) - _r11_exact(enqs[-1])) * 1000, 6000001)
        self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "running_job_read_cadence_gap_after_59")
        self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
        self._assert_checks(verdict, {"ENV-02": ("missing", "running_job_read_missing_before_seq_20")})

    def test_pos_r12_first_slice_covered_from_the_start_tied_at_the_6000_ms_limit(self) -> None:
        """Sol, conf10 (la misma clase de empate, en la rama desde el arranque): sin consulta procesada antes de la
        rodaja, la cubre la primera consulta de la secuencia si se encolo como mucho 5000 ms y la tolerancia despues
        del resultado de env_watch_start, S (la regla de la r9, Sol 4), y 6cdccdc lo comparaba en float. Traza
        (_r12_start_partida): el arranque lento de la r9, la primera consulta en S + 6000 ms justos, procesada tras el
        primer corte, y el reloj corrido +900,005 ms: S en 10500,005 y la primera en 16500,005 (los sellos de Sol). En
        us el empate es exacto, pero en float la resta da 6000,000000000002 y 6cdccdc daba
        missing(running_job_read_missing_before_seq_1). El hueco de la r8 y la cota de la primera consulta, ya en us,
        pasan. Regla de la r12: los dos sellos y la cota en us enteros (_cadence_us), con <=. PASA en diag."""
        verdict, data = self._r12_eval("start_tie_diag", lambda p: _r12_start_partida(p, "diag", 0))
        cad, rows = data["cad"], data["rows"]
        start, first = cad["start_t_ms"], cad["running"][0]
        first_cut = next(r for r in rows if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_PERIODIC)
        self.assertGreaterEqual(first[0], float(first_cut["frame"]))
        self.assertEqual((_r11_exact(start), _r11_exact(first[2])), (_r11_exact(10500.005), _r11_exact(16500.005)))
        self.assertGreater(first[2] - start, 6000.0)
        self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), "")
        self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), "")
        self._assert_checks(verdict, {})

    def test_neg_r12_first_slice_first_read_one_us_over_the_6000_ms_limit(self) -> None:
        """Encargo r12 (lo que no se afloja): la traza de _r12_start_partida con la primera consulta 1 us mas tarde, en
        16500,006 (S + 6000,001), procesada tambien tras el primer corte: la primera rodaja queda sin cubrir.
        missing(running_job_read_missing_before_seq_1), como en 6cdccdc; el hueco de la r8 y la cota de la primera
        consulta, mirados solos, tambien lo cazan (running_job_read_cadence_gap_after_0)."""
        verdict, data = self._r12_eval("start_out_diag", lambda p: _r12_start_partida(p, "diag", 1))
        cad, rows = data["cad"], data["rows"]
        first = cad["running"][0]
        first_cut = next(r for r in rows if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_PERIODIC)
        self.assertGreaterEqual(first[0], float(first_cut["frame"]))
        self.assertEqual((_r11_exact(first[2]) - _r11_exact(cad["start_t_ms"])) * 1000, 6000001)
        gap = "running_job_read_cadence_gap_after_0"
        self.assertEqual(s_tiempo_eval._cadence_gap_detail(cad), gap)
        self.assertEqual(s_tiempo_eval._cadence_deadline_detail(cad), gap)
        self._assert_checks(verdict, {"ENV-02": ("missing", "running_job_read_missing_before_seq_1")})

    def test_pos_r12_harness_clock_tied_at_the_5_percent_bound(self) -> None:
        """Sol, conf10b («Otras comparaciones»): en partida, ENV-01 da missing(harness_clock_mismatch) si Delta h, del
        encolado de preset_a_set al resultado de s1_end_read, se aparta de Delta tick, de CONV a FINAL, mas de un 5 %, y
        6cdccdc lo calculaba en float, dividiendo. Traza (_r12_harness_partida): Delta tick = 300000 ms y el drenaje
        terminal alargado hasta Delta h = 315000 ms justos, el 5 %, con preset_a_set encolado en 228000,001 y
        s1_end_read resuelto en 543000,001 (los sellos de Sol). En us el empate es exacto, pero en float Delta h da
        315000,00000000006, el cociente 0,0500000000000002, y 6cdccdc daba missing(harness_clock_mismatch). Regla de la
        r12: Delta h en us enteros desde los dos sellos, Delta tick con el mismo ayudante (_cadence_us) y el 5 % en
        enteros, |Delta h - Delta tick| x 20 > Delta tick, sin division. El minimo de 295000 ms no cambia. PASA en
        diag."""
        verdict, data = self._r12_eval("harness_tie_diag", lambda p: _r12_harness_partida(p, "diag", 0))
        pa, end, rows = data["pa_enq"], data["s1_end_res"], data["rows"]
        conv = next(r for r in rows if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV)
        delta_tick = float(rows[-1]["tick_ms"]) - float(conv["tick_ms"])
        self.assertEqual(delta_tick, 300000.0)
        self.assertEqual((_r11_exact(pa), _r11_exact(end)), (_r11_exact(228000.001), _r11_exact(543000.001)))
        self.assertGreater(abs((end - pa) - delta_tick) / delta_tick, 0.05)
        self._assert_checks(verdict, {})

    def test_neg_r12_harness_clock_one_us_over_the_5_percent_bound(self) -> None:
        """Encargo r12 (lo que no se afloja): la traza de _r12_harness_partida con s1_end_read resuelto 1 us mas tarde,
        en 543000,002: Delta h = 315000,001 ms, 1 us por encima del 5 % de Delta tick (300000 ms). INCONCLUSO con
        ENV-01 missing(harness_clock_mismatch), como en 6cdccdc."""
        verdict, data = self._r12_eval("harness_out_diag", lambda p: _r12_harness_partida(p, "diag", 1))
        rows = data["rows"]
        conv = next(r for r in rows if float(r["row_kind_n"]) == s_tiempo_eval.ROW_KIND_CONV)
        self.assertEqual(float(rows[-1]["tick_ms"]) - float(conv["tick_ms"]), 300000.0)
        self.assertEqual((_r11_exact(data["s1_end_res"]) - _r11_exact(data["pa_enq"])) * 1000, 315000001)
        self._assert_checks(verdict, {"ENV-01": ("missing", "harness_clock_mismatch")})

    def test_mut_r12_cadence_us_diff_huge_and_non_finite_stamps_do_not_raise(self) -> None:
        """Pasada de mutacion del orquestador sobre la r12 (24-nov): el respaldo no finito de _cadence_us_diff. Un sello
        enorme (1e306 ms: en us no cabe en un float y _cadence_us lo da como entero sin cota) junto a uno no finito no
        lanza OverflowError: la resta sale en float y no finita, como en 6cdccdc. El mutante que resta los dos valores de
        _cadence_us (return a - b) lanza OverflowError al mezclar ese entero con un float y cae aqui. Con dos sellos
        finitos, la resta en us enteros."""
        diff = s_tiempo_eval._cadence_us_diff
        self.assertEqual(diff(1e306, math.inf), -math.inf)
        self.assertEqual(diff(math.inf, 1e306), math.inf)
        self.assertTrue(math.isnan(diff(1e306, math.nan)))
        self.assertEqual(diff(16500.005, 10500.005), 6000000)

    # --- Ronda 13: la hora de GetDate, en minutos enteros (enmienda del orquestador del 2026-11-24 en el brief) ---
    # La sonda de motor run_20261123T220611Z midio que GetDate cambia de minuto entre -6,969 y +2,008 ms del multiplo de
    # 60000 ms de tick. Una lectura correcta 2,008 ms despues del cambio de minuto del esperado, con el minuto anterior,
    # se aparta 1,000033 min del esperado fraccionario, y fd64aaa (cota de 1,0 min) la daba por FALLA. Regla de la r13,
    # en las seis comparaciones: el minuto leido frente al esperado truncado, +-1. Cada positiva lleva esa lectura y
    # pasa; cada negativa, la misma traza con la lectura dos minutos enteros por detras y por delante del esperado
    # truncado, y da el mismo FALLA con los dos evaluadores. Las partes se construyen y se evaluan en memoria.

    def _r13_lag_shape(self, tick_ms: float, date: dict, mark: float, base: dict, minute_k: int, minute_off: float):
        """Ronda 13: la lectura (tick_ms, date) esta 2,008 ms despues de que el esperado, base mas lo transcurrido desde
        la marca, pase a base + minute_k, y su fecha es base + minute_off. Devuelve |leido - esperado| en minutos, la
        cuenta de fd64aaa."""
        elapsed = float(tick_ms) - float(mark)
        self.assertAlmostEqual(elapsed - 60000.0 * minute_k, _R13_LAG_MS, places=6)
        self.assertEqual({k: float(date[k]) for k in s_tiempo_eval.DATE_KEYS}, _add_minutes_to_date(base, minute_off))
        expected = s_tiempo_eval.parse_date_minutes(base) + elapsed / 60000.0
        return abs(s_tiempo_eval.parse_date_minutes(date) - expected)

    def test_pos_r13_check_env_ready_previous_minute_2_008_ms_after_the_change(self) -> None:
        """Encargo r13, s_tiempo_eval.py:646 de fd64aaa (check_env_ready, date_mismatch), probado directamente: un
        env_set de preset_a con su marca en 2000 ms y una env_read 60002,008 ms despues, con el reloj correcto y GetDate
        aun en 12:00, el minuto anterior al del esperado (12:01 y 2,008 ms). Frente al esperado fraccionario se aparta
        1,000033 min y fd64aaa daba (False, "date_mismatch"). Con la regla de la r13, (True, "ok")."""
        preset_a = s_tiempo_eval.load_cases()["preset_a"]
        env_set, env_read = _r13_env_ready_outcomes(60000.0 + _R13_LAG_MS, 0.0)
        err = self._r13_lag_shape(env_read["num"]["tick_ms"], env_read["num"], 2000.0, preset_a, 1, 0.0)
        self.assertAlmostEqual(err, 1.0 + _R13_LAG_MS / 60000.0, places=6)
        self.assertEqual(s_tiempo_eval.check_env_ready(preset_a, env_read, env_set, env_set), (True, "ok"))

    def test_neg_r13_check_env_ready_two_whole_minutes_off(self) -> None:
        """Encargo r13 (lo que no se afloja), check_env_ready: la lectura de la positiva con la fecha dos minutos
        enteros por detras (11:59) y por delante (12:03) del esperado truncado (12:01) da (False, "date_mismatch"), como
        en fd64aaa. Y dos minutos por delante a mitad de minuto: la lectura a 96000 ms (esperado 12:01,6) en 12:03, que
        un redondeo del esperado (12:02) en vez de truncarlo dejaria a un minuto y daria por buena."""
        preset_a = s_tiempo_eval.load_cases()["preset_a"]
        for read_off_ms, minute_off in ((60000.0 + _R13_LAG_MS, -1.0), (60000.0 + _R13_LAG_MS, 3.0), (96000.0, 3.0)):
            with self.subTest(read_off_ms=read_off_ms, minute_off=minute_off):
                env_set, env_read = _r13_env_ready_outcomes(read_off_ms, minute_off)
                self.assertEqual(
                    s_tiempo_eval.check_env_ready(preset_a, env_read, env_set, env_set), (False, "date_mismatch")
                )

    def test_pos_r13_env00_s0_read_previous_minute_2_008_ms_after_the_change(self) -> None:
        """Encargo r13, s_tiempo_eval.py:1314 de fd64aaa (ENV-00, s0_read_date_mismatch): s0_read 60002,008 ms despues
        de s0_set (_r13_s0_read_part), con el reloj correcto y GetDate aun en 08:00, el minuto anterior al del esperado
        (08:01 y 2,008 ms). Frente al esperado fraccionario se aparta 1,000033 min y fd64aaa daba
        fail(s0_read_date_mismatch). Con la regla de la r13 pasa ENV-00, tambien su check_env_ready, y pasan los seis
        checks."""
        info = _r13_s0_read_part(0.0)
        ops = info["ops"]
        mark = _r13_num(info, ops["s0_set_op_id"])["set_tick_ms"]
        s0_read = _r13_num(info, ops["s0_read_op_id"])
        base = s_tiempo_eval.load_cases()["baseline_init"]
        err = self._r13_lag_shape(s0_read["tick_ms"], s0_read, mark, base, 1, 0.0)
        self.assertAlmostEqual(err, 1.0 + _R13_LAG_MS / 60000.0, places=6)
        self.assertEqual(_r13_not_pass(info), {})

    def test_neg_r13_env00_s0_read_two_whole_minutes_off(self) -> None:
        """Encargo r13 (lo que no se afloja), ENV-00: la traza de la positiva con s0_read dos minutos enteros por detras
        (07:59) y por delante (08:03) del esperado truncado (08:01): fail(s0_read_date_mismatch), como en fd64aaa."""
        base = s_tiempo_eval.load_cases()["baseline_init"]
        for minute_off in (-1.0, 3.0):
            with self.subTest(minute_off=minute_off):
                info = _r13_s0_read_part(minute_off)
                ops = info["ops"]
                s0_read = _r13_num(info, ops["s0_read_op_id"])
                mark = _r13_num(info, ops["s0_set_op_id"])["set_tick_ms"]
                self.assertGreater(self._r13_lag_shape(s0_read["tick_ms"], s0_read, mark, base, 1, minute_off), 1.0)
                self.assertEqual(_r13_not_pass(info), {"ENV-00": ("fail", "s0_read_date_mismatch")})

    def test_pos_r13_env01_row_previous_minute_2_008_ms_after_the_change(self) -> None:
        """Encargo r13, s_tiempo_eval.py:1429 de fd64aaa (ENV-01, la fila, row_date_drift_at_seq_N): la fila seq 4 en
        62002,008 (_r13_row_part), con el reloj correcto y GetDate aun en 12:00, el minuto anterior al del esperado
        (12:01 y 2,008 ms). Frente al esperado fraccionario se aparta 1,000033 min y fd64aaa daba
        fail(row_date_drift_at_seq_4). Su testigo, el ultimo frame antes del minuto, esta en regla con las dos cotas:
        solo la fila ve el retraso (el testigo, en test_pos_r13_env01_witness_*). Con la regla de la r13 pasan los seis
        checks."""
        info = _r13_row_part(0.0)
        preset_a = s_tiempo_eval.load_cases()["preset_a"]
        mark = _r13_num(info, info["ops"]["preset_a_set_op_id"])["set_tick_ms"]
        row = _r13_row(info, 4)
        self.assertEqual(row["row_kind_n"], s_tiempo_eval.ROW_KIND_PERIODIC)
        err = self._r13_lag_shape(row["tick_ms"], row, mark, preset_a, 1, 0.0)
        self.assertAlmostEqual(err, 1.0 + _R13_LAG_MS / 60000.0, places=6)
        witness = {k: row[f"worst_{k}"] for k in s_tiempo_eval.DATE_KEYS}
        expected_w = s_tiempo_eval.parse_date_minutes(preset_a) + (row["worst_date_tick_ms"] - mark) / 60000.0
        self.assertLess(abs(s_tiempo_eval.parse_date_minutes(witness) - expected_w), 1.0)
        self.assertEqual(_r13_not_pass(info), {})

    def test_neg_r13_env01_row_two_whole_minutes_off(self) -> None:
        """Encargo r13 (lo que no se afloja), ENV-01, la fila: la traza de la positiva con la fila seq 4 dos minutos
        enteros por detras (11:59) y por delante (12:03) del esperado truncado (12:01): fail(row_date_drift_at_seq_4),
        como en fd64aaa."""
        preset_a = s_tiempo_eval.load_cases()["preset_a"]
        for minute_off in (-1.0, 3.0):
            with self.subTest(minute_off=minute_off):
                info = _r13_row_part(minute_off)
                mark = _r13_num(info, info["ops"]["preset_a_set_op_id"])["set_tick_ms"]
                row = _r13_row(info, 4)
                self.assertGreater(self._r13_lag_shape(row["tick_ms"], row, mark, preset_a, 1, minute_off), 1.0)
                self.assertEqual(_r13_not_pass(info), {"ENV-01": ("fail", "row_date_drift_at_seq_4")})

    def test_pos_r13_env01_witness_previous_minute_2_008_ms_after_the_change(self) -> None:
        """Encargo r13, s_tiempo_eval.py:1431 de fd64aaa (ENV-01, el testigo, worst_date_blip_at_seq_N): el testigo de
        la fila seq 5 en 62002,008 (_r13_witness_part), el frame de mayor error de su rodaja: con el reloj correcto,
        GetDate aun en 12:00, el minuto anterior al del esperado (12:01 y 2,008 ms). Frente al esperado fraccionario se
        aparta 1,000033 min y fd64aaa daba fail(worst_date_blip_at_seq_5). La fila, en su tick y su fecha: solo el
        testigo ve el retraso. Con la regla de la r13 pasan los seis checks."""
        info = _r13_witness_part(0.0)
        preset_a = s_tiempo_eval.load_cases()["preset_a"]
        mark = _r13_num(info, info["ops"]["preset_a_set_op_id"])["set_tick_ms"]
        row = _r13_row(info, 5)
        witness = {k: row[f"worst_{k}"] for k in s_tiempo_eval.DATE_KEYS}
        err = self._r13_lag_shape(row["worst_date_tick_ms"], witness, mark, preset_a, 1, 0.0)
        self.assertAlmostEqual(err, 1.0 + _R13_LAG_MS / 60000.0, places=6)
        self.assertEqual((row["tick_ms"], row["minute_n"]), (77000.0, 1.0))
        self.assertEqual(_r13_not_pass(info), {})

    def test_neg_r13_env01_witness_two_whole_minutes_off(self) -> None:
        """Encargo r13 (lo que no se afloja), ENV-01, el testigo: la traza de la positiva con el testigo de la fila seq
        5 dos minutos enteros por detras (11:59) y por delante (12:03) del esperado truncado (12:01):
        fail(worst_date_blip_at_seq_5), como en fd64aaa."""
        preset_a = s_tiempo_eval.load_cases()["preset_a"]
        for minute_off in (-1.0, 3.0):
            with self.subTest(minute_off=minute_off):
                info = _r13_witness_part(minute_off)
                mark = _r13_num(info, info["ops"]["preset_a_set_op_id"])["set_tick_ms"]
                row = _r13_row(info, 5)
                witness = {k: row[f"worst_{k}"] for k in s_tiempo_eval.DATE_KEYS}
                err = self._r13_lag_shape(row["worst_date_tick_ms"], witness, mark, preset_a, 1, minute_off)
                self.assertGreater(err, 1.0)
                self.assertEqual(_r13_not_pass(info), {"ENV-01": ("fail", "worst_date_blip_at_seq_5")})

    def test_pos_r13_env01_s1_end_read_previous_minute_2_008_ms_after_the_change(self) -> None:
        """Encargo r13, s_tiempo_eval.py:1465 de fd64aaa (ENV-01, s1_end_read_date_drift): s1_end_read en el frame
        siguiente a FINAL, 302002,008 (_r13_end_read_part), con el reloj correcto y GetDate aun en 12:04, el minuto
        anterior al del esperado (12:05 y 2,008 ms), como FINAL en el multiplo justo. Frente al esperado fraccionario se
        aparta 1,000033 min y fd64aaa daba fail(s1_end_read_date_drift). Con la regla de la r13 pasan los seis
        checks."""
        info = _r13_end_read_part(4.0)
        ops = info["ops"]
        preset_a = s_tiempo_eval.load_cases()["preset_a"]
        mark = _r13_num(info, ops["preset_a_set_op_id"])["set_tick_ms"]
        end = _r13_num(info, ops["s1_end_read_op_id"])
        err = self._r13_lag_shape(end["tick_ms"], end, mark, preset_a, 5, 4.0)
        self.assertAlmostEqual(err, 1.0 + _R13_LAG_MS / 60000.0, places=6)
        final = _r13_row(info, 20)
        self.assertEqual((final["row_kind_n"], final["tick_ms"]), (s_tiempo_eval.ROW_KIND_FINAL, mark + 300000.0))
        self.assertEqual((final["minute_n"], final["worst_minute_n"], end["frame"]), (4.0, 4.0, final["frame"] + 1.0))
        self.assertEqual(_r13_not_pass(info), {})

    def test_neg_r13_env01_s1_end_read_two_whole_minutes_off(self) -> None:
        """Encargo r13 (lo que no se afloja), ENV-01, s1_end_read: la traza de la positiva con s1_end_read dos minutos
        enteros por detras (12:03) y por delante (12:07) del esperado truncado (12:05): fail(s1_end_read_date_drift),
        como en fd64aaa."""
        preset_a = s_tiempo_eval.load_cases()["preset_a"]
        for minute_off in (3.0, 7.0):
            with self.subTest(minute_off=minute_off):
                info = _r13_end_read_part(minute_off)
                ops = info["ops"]
                mark = _r13_num(info, ops["preset_a_set_op_id"])["set_tick_ms"]
                end = _r13_num(info, ops["s1_end_read_op_id"])
                self.assertGreater(self._r13_lag_shape(end["tick_ms"], end, mark, preset_a, 5, minute_off), 1.0)
                self.assertEqual(_r13_not_pass(info), {"ENV-01": ("fail", "s1_end_read_date_drift")})

    def test_pos_r13_env03_b_read_previous_minute_2_008_ms_after_the_change(self) -> None:
        """Encargo r13, s_tiempo_eval.py:2635 de fd64aaa (ENV-03, b_read_date_mismatch): b_read 60002,008 ms despues de
        b_set (_r13_b_read_part), con el reloj correcto y GetDate aun en 14:30, el minuto anterior al del esperado
        (14:31 y 2,008 ms). Frente al esperado fraccionario se aparta 1,000033 min y fd64aaa daba
        fail(b_read_date_mismatch). Con la regla de la r13 pasa ENV-03, tambien su check_env_ready, y pasan los seis
        checks."""
        info = _r13_b_read_part(0.0)
        ops = info["ops"]
        preset_b = s_tiempo_eval.load_cases()["preset_b"]
        mark = _r13_num(info, ops["b_set_op_id"])["set_tick_ms"]
        b_read = _r13_num(info, ops["b_read_op_id"])
        err = self._r13_lag_shape(b_read["tick_ms"], b_read, mark, preset_b, 1, 0.0)
        self.assertAlmostEqual(err, 1.0 + _R13_LAG_MS / 60000.0, places=6)
        self.assertEqual(_r13_not_pass(info), {})

    def test_neg_r13_env03_b_read_two_whole_minutes_off(self) -> None:
        """Encargo r13 (lo que no se afloja), ENV-03: la traza de la positiva con b_read dos minutos enteros por detras
        (14:29) y por delante (14:33) del esperado truncado (14:31): fail(b_read_date_mismatch), como en fd64aaa."""
        preset_b = s_tiempo_eval.load_cases()["preset_b"]
        for minute_off in (-1.0, 3.0):
            with self.subTest(minute_off=minute_off):
                info = _r13_b_read_part(minute_off)
                ops = info["ops"]
                mark = _r13_num(info, ops["b_set_op_id"])["set_tick_ms"]
                b_read = _r13_num(info, ops["b_read_op_id"])
                self.assertGreater(self._r13_lag_shape(b_read["tick_ms"], b_read, mark, preset_b, 1, minute_off), 1.0)
                self.assertEqual(_r13_not_pass(info), {"ENV-03": ("fail", "b_read_date_mismatch")})

    def test_r13_env03_b_read_non_finite_expected_minute_keeps_the_verdict_without_raising(self) -> None:
        """Encargo r13 (el ayudante nunca lanza): con sellos fuera de la escala del reloj, b_set con su marca en
        +-1,7e308 ms y b_read (emparejada por esa marca y convergida en ella) con tick_ms en -+1,7e308, lo transcurrido
        desborda y el esperado de b_read sale -inf o +inf, del que math.floor lanza. ENV-03 da
        fail(b_read_date_mismatch) con fd64aaa y con la r13, que con un esperado no finito vuelve a la comparacion de
        antes. Un ayudante sin esa guarda lanza OverflowError, y uno que ahi devuelva False deja pasar la fecha y da
        otro detalle (b_read_check_env_ready_failed)."""
        preset_b = s_tiempo_eval.load_cases()["preset_b"]
        for big in (1.7e308, -1.7e308):
            with self.subTest(b_set_mark=big):
                info = _r13_part()
                ops = info["ops"]
                _r13_set_num(info, ops["b_set_op_id"], {"set_tick_ms": big})
                upd = {"tick_ms": -big, "set_tick_ms": big, "date_set_tick_ms": big, "conv_tick_ms": big}
                _r13_set_num(info, ops["b_read_op_id"], upd)
                mark = _r13_num(info, ops["b_set_op_id"])["set_tick_ms"]
                b_read = _r13_num(info, ops["b_read_op_id"])
                self.assertEqual((b_read["set_tick_ms"], b_read["conv_tick_ms"]), (mark, mark))
                expected = s_tiempo_eval.parse_date_minutes(preset_b) + (b_read["tick_ms"] - mark) / 60000.0
                self.assertEqual(expected, -math.copysign(math.inf, big))
                self.assertEqual(_r13_not_pass(info).get("ENV-03"), ("fail", "b_read_date_mismatch"))

    def test_neg_sol7_e2e_fabricated_runner(self) -> None:
        """BLOQ 7: Runner fabricador que escribe trazas sinteticas sin ejecutar nada."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_sol7"
            # Crear una parte con bridge.jsonl y scenario.jsonl minimos que parezcan validos
            # pero sin operaciones reales ejecutadas
            pdir.mkdir(parents=True)
            samples_dir = pdir / "samples"
            samples_dir.mkdir()
            
            # bridge.jsonl minimo: hello + un env_set + env_read + env_watch_start + job_read
            cases = s_tiempo_eval.load_cases()
            baseline_init = cases["baseline_init"]
            preset_a = cases["preset_a"]
            
            op_nonce = "ffffffffffffffff"
            tb = _BridgeTraceBuilder(op_nonce=op_nonce)
            identity, probe_ver = _repo_identity(build="offline")
            tb.add_hellos(build="offline", probe_ver=probe_ver)
            
            # Solo S0 y S1 minimos, sin S2-S4
            tb.add_op(verb="env_set", enq_str={"qa_fault": wire.QA_FAULT_NONE},
                     enq_num={k: float(v) for k, v in baseline_init.items()},
                     res_num=_make_24_scalars(date_dict=baseline_init, conv_b=1.0, conv_tick_ms=1000.0, conv_dtsum_ms=0.0))
            tb.add_op(verb="env_read", enq_str={"qa_fault": wire.QA_FAULT_NONE}, enq_num={},
                     res_num=_make_24_scalars(date_dict=baseline_init, conv_b=1.0))
            
            # env_watch_start con solo 1 fila INIT y 1 FINAL
            job_id = f"{op_nonce}-job1"
            tb.add_op(verb="env_watch_start", enq_num={"duration_ms": 300000.0, "sample_step_ms": 15000.0, "converge_budget_ms": 1000.0, "sim_run_ms": 300000.0},
                     enq_str={"qa_fault": wire.QA_FAULT_NONE},
                     res_str={"job": job_id, "resource": "env", "state": "running"})
            
            # Fila INIT
            init_row = _make_watch_row(seq_n=0, row_kind_n=s_tiempo_eval.ROW_KIND_INIT,
                                       frame=10.0, tick_ms=2000.0, dtsum_ms=0.0, date_dict=preset_a)
            # Fila FINAL (sin PERIODIC intermedias - cobertura insuficiente)
            final_row = _make_watch_row(seq_n=1, row_kind_n=s_tiempo_eval.ROW_KIND_FINAL,
                                        frame=3020.0, tick_ms=302000.0, dtsum_ms=300000.0, date_dict=preset_a,
                                        slice_frames_n=3010.0, slice_dur_dtsum_ms=300000.0, slice_max_dt_ms=100.0)
            
            page_size = 4
            tb.add_op(verb="job_read", enq_str={"job": job_id}, enq_num={"page_n": 0.0},
                     res_str={"job": job_id, "reason": "done", "state": "done"},
                     res_num={"page_n": 0.0, "page_size_n": float(page_size), "pages_n": 1.0, "rows_total_n": 2.0, "truncated_b": 0.0},
                     res_rows=[init_row, final_row], ncol=s_tiempo_eval.ENV_WATCH_COLS)
            
            # s1_end_read
            tb.add_op(verb="env_read", enq_str={"qa_fault": wire.QA_FAULT_NONE}, enq_num={},
                     res_num=_make_24_scalars(date_dict=preset_a, conv_b=1.0, tick_ms=302000.0, dtsum_ms=300000.0, frame=3020.0))
            
            # scenario.jsonl minimo
            tb.scenario_rows.append({"ev": "scenario_summary"})
            
            bridge_text = "\n".join(json.dumps(r, sort_keys=True) for r in tb.bridge_rows) + "\n"
            (samples_dir / "bridge.jsonl").write_text(bridge_text, encoding="utf-8")
            scen_text = "\n".join(json.dumps(r, sort_keys=True) for r in tb.scenario_rows) + "\n"
            (samples_dir / "scenario.jsonl").write_text(scen_text, encoding="utf-8")
            
            manifest = {
                "argv": ["s_tiempo_run.py", "--part", "run_sol7"],
                "both": True, "build": "offline",
                "execution_identity": {"mode": "offline", "part": "run_sol7"},
                "faults": [], "id": "S-tiempo", "identity": identity,
                "kind": "spike", "params": dict(identity["params"]),
                "schema": gate_core.SCHEMA_MANIFEST, "started_utc": gate_core.utc_now(),
            }
            gate_core.write_json(pdir / "manifest.json", manifest)
            gate_core.write_json(pdir / "part.json", {"build": "offline", "fault": None, "op_nonce": op_nonce, "part": "run_sol7", "spike": "S-tiempo"})
            
            v = s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertNotEqual(v["exit_code"], 0, "BLOQ 7: runner fabricador deberia fallar")
            by_id = {c["id"]: c["status"] for c in v["checks"]}
            # Debe fallar por falta de S2, S3, S4, o por cobertura insuficiente
            self.assertTrue(any(c["status"] in ("fail", "missing") for c in v["checks"]))


class TestSTiempoEndToEndOffline(unittest.TestCase):
    """Pruebas end-to-end contra s_tiempo_run.py y fake_ext_env.py (prefijo test_e2e_) y negativas del BLOQ 7."""

    def test_registry_mechanism_independent(self) -> None:
        """Verifica que el registro independiente captura eventos del bridge y PIDs de peers.
        Este test usa PartContext directamente (no m1_gate) para probar el mecanismo.
        Como s_tiempo_run.py es esqueleto, no se envian operaciones (enq), solo hello."""
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp) / "s_tiempo_registry"
            base_dir.mkdir(parents=True)

            from argparse import Namespace
            args = Namespace(
                build="offline",
                both=True,
                ttl_ms=5000,
                retry_ms=2000,
                lease_ms=3000,
                hold_ms=2000,
                seed=20261026,
                peer_timeout=20.0,
                pbo=None,
                fault=None,
                server_profile=None,
                client_profile=None,
            )

            # Crear PartContext con recorder independiente
            with _PartContextWithRecorder(
                base_dir=base_dir,
                part_name="run",
                spike_id="S-tiempo",
                args=args,
                argv=["s_tiempo_run.py", "--part", "run"],
                spawn_offline_peers=True,
            ) as ctx:
                # Esperar a que peers esten listos (hello OK)
                self.assertTrue(ctx.wait_for_peers(20.0), "Peers no se registraron a tiempo")

                # Verificar PIDs directamente en PartContext
                ctx_pids = ctx.fake_peer_pids
                self.assertIsNotNone(ctx_pids.get("server"), f"PID server no en PartContext: {ctx_pids}")
                self.assertIsNotNone(ctx_pids.get("client"), f"PID client no en PartContext: {ctx_pids}")

                # Pequeña espera para asegurar que PIDs esten asignados
                time.sleep(0.5)

                # Capturar PIDs y eventos
                ctx.recorder.capture_peer_pids()
                peer_pids = ctx.recorder.get_peer_pids()
                events = ctx.recorder.get_events()

                # Verificar PIDs reales
                self.assertIsNotNone(peer_pids.get("server"), f"PID server no capturado: {peer_pids}")
                self.assertIsNotNone(peer_pids.get("client"), f"PID client no capturado: {peer_pids}")
                self.assertGreater(peer_pids["server"], 0)
                self.assertGreater(peer_pids["client"], 0)

                # Verificar eventos de bridge capturados (hello events)
                self.assertGreater(len(events), 0, "Registro independiente vacio")
                hello_events = [e for e in events if e.get("ev") == "hello" and e.get("http") == 200]
                self.assertGreaterEqual(len(hello_events), 2, "Menos de 2 eventos hello")
                peers_seen = set(e.get("peer") for e in hello_events)
                self.assertEqual(peers_seen, {"server", "client"})

                # Como s_tiempo_run es esqueleto, no hay operaciones enq/env_set/env_read
                # El test verifica que el mecanismo de registro FUNCIONA (captura hello + PIDs)
                # Cuando el runner implemente operaciones, apareceran eventos enq

                # Verificar que bridge.jsonl en disco coincide con lo registrado
                bridge_path = ctx.samples_dir / "bridge.jsonl"
                self.assertTrue(bridge_path.is_file())
                disk_bridge = f03_common.read_jsonl(bridge_path)
                self.assertEqual(len(disk_bridge), len(events), "bridge.jsonl en disco no coincide con registro")

    def test_e2e_gate_offline_full_and_reevaluate(self) -> None:
        """E2E completo via m1_gate con el recorder independiente instalado: exige rc == 0 y PASA, y que el registro
        del nucleo (no lo que escribe el runner) respalde cada parte. Ademas, el testigo comun (tests/e2e_witness.py)
        exige que cada fila de bridge.jsonl salga de ordenes encoladas de verdad, de HTTP servido por socket y de la
        traza de los procesos peer. Con el esqueleto falla en rc == 2."""
        registry = _RecorderRegistry()
        # El testigo entra ANTES que el recorder: parchea la clase PartContext real, que el recorder instancia dentro.
        with tempfile.TemporaryDirectory() as tmp, e2e_witness.Witness() as witness, _install_recorder(registry):
            out_dir = Path(tmp) / "s_tiempo_out"
            rc = m1_gate.main(["spike", "S-tiempo", "--both", "--build", "offline", "--evidence", str(out_dir)])
            self.assertEqual(rc, 0, "S-tiempo offline completo debe dar 0 PASA")

            verdict = gate_core.read_json(out_dir / "verdict.json")
            self.assertEqual(verdict["exit_code"], 0)
            self.assertEqual(verdict["verdict"], "PASA")
            self.assertEqual(_verify_e2e_with_recorder(out_dir, registry), [])
            self.assertEqual(witness.verify(out_dir), [], "testigo comun de los e2e")

            before = _snapshot_verdict_bytes(out_dir)
            rc_re = m1_gate.main(
                ["spike", "S-tiempo", "--both", "--build", "offline", "--evidence", str(out_dir), "--evaluate-only"]
            )
            self.assertEqual(rc_re, 0, "la reevaluacion offline debe dar 0 PASA")
            self.assertEqual(_snapshot_verdict_bytes(out_dir), before, "la reevaluacion no reproduce los verdict.json byte a byte")
            self.assertEqual(_verify_e2e_with_recorder(out_dir, registry), [])
            self.assertEqual(witness.verify(out_dir), [], "testigo comun de los e2e tras la reevaluacion")

    def test_e2e_isolated_parts_and_baseline_reset(self) -> None:
        """E2E de partes aisladas (peers nuevos por parte, mundo ensuciado en preset_a antes de S0): S0 debe
        restablecer baseline_init y el agregado dar 0 PASA, con el testigo comun conforme con toda la evidencia.
        Con el esqueleto falla (no escribe verdict de parte)."""
        registry = _RecorderRegistry()
        # El testigo entra ANTES que el recorder: parchea la clase PartContext real, que el recorder instancia dentro.
        with tempfile.TemporaryDirectory() as tmp, e2e_witness.Witness() as witness, _install_recorder(
            registry, pre_run_hook=_dirty_world_before_s0
        ):
            out_dir = Path(tmp) / "s_tiempo_parts"
            for part_name in _E2E_PARTS:
                m1_gate.main(
                    ["spike", "S-tiempo", "--both", "--build", "offline", "--evidence", str(out_dir), "--part", part_name]
                )
                vpath = out_dir / part_name / "verdict.json"
                self.assertTrue(vpath.is_file(), f"Parte {part_name}: el runner no escribio verdict.json de parte")
                pv = gate_core.read_json(vpath)
                expected = 0 if part_name == "run" else 1
                self.assertEqual(pv["exit_code"], expected, f"Parte {part_name}: exit_code {pv['exit_code']} != {expected}")

            rc_eval = m1_gate.main(
                ["spike", "S-tiempo", "--both", "--build", "offline", "--evidence", str(out_dir), "--evaluate-only"]
            )
            self.assertEqual(rc_eval, 0, "el agregado de las partes aisladas debe dar 0 PASA")
            self.assertEqual(_verify_e2e_with_recorder(out_dir, registry), [])
            self.assertEqual(witness.verify(out_dir), [], "testigo comun de los e2e")

            cases = s_tiempo_eval.load_cases()
            for part_name in _E2E_PARTS:
                events = [e for w in registry.for_part(part_name) for e in w.recorder.get_events()]
                enqs = [e for e in events if e.get("ev") == "enq"]
                set_enqs = [e for e in enqs if e.get("verb") == "env_set"]
                self.assertGreaterEqual(len(set_enqs), 2, f"{part_name}: faltan el env_set sucio y el de S0")
                dirty_n = wire.unpack_payload(set_enqs[0]["args"])["num"]
                self.assertEqual(dirty_n.get("hour_n"), 12.0, f"{part_name}: la primera orden debe ser la que ensucia")
                self.assertAlmostEqual(dirty_n.get("overcast"), 0.85, places=4)
                s0_enq = next(
                    (
                        e for e in set_enqs[1:]
                        if wire.unpack_payload(e["args"])["num"].get("hour_n") == float(cases["baseline_init"]["hour_n"])
                    ),
                    None,
                )
                self.assertIsNotNone(s0_enq, f"{part_name}: no hay env_set de S0 con baseline_init despues de ensuciar")
                after = enqs[enqs.index(s0_enq) + 1:]
                read_enq = next((e for e in after if e.get("verb") == "env_read"), None)
                self.assertIsNotNone(read_enq, f"{part_name}: no hay env_read tras S0")
                res = next((e for e in events if e.get("ev") == "result" and e.get("op_id") == read_enq["op_id"]), None)
                self.assertIsNotNone(res, f"{part_name}: el env_read de S0 no tiene resultado")
                num = wire.unpack_payload(res["result"]["read"])["num"]
                base = cases["baseline_init"]
                for ph in ("overcast", "fog", "rain"):
                    self.assertAlmostEqual(
                        num[f"{ph}_forecast"], float(base[ph]), delta=0.011,
                        msg=f"{part_name}: tras S0 {ph}_forecast no vuelve a baseline_init (queda en {num[f'{ph}_forecast']})",
                    )
                if part_name == "run":
                    self.assertEqual(num["hour_n"], float(base["hour_n"]), "run: la hora no vuelve a baseline_init")
                    for ph in ("overcast", "fog", "rain"):
                        self.assertAlmostEqual(num[f"{ph}_actual"], float(base[ph]), delta=0.011)

    def test_e2e_lease_expiry_e1_pending_orders_and_active_job_in_process(self) -> None:
        """E1 (R1.7, BLOQ de Sol sobre fe34542) con el peer falso en proceso, reloj virtual y sin HTTP, como el E1 congelado
        de S-persist (test_s_persist_offline.py:3102). Un peer conectado renueva el lease con cada poll valido antes de
        procesar lo recibido (fake_peer.py:1297), asi que una orden que llega tras reconectar no prueba nada: aqui el lease
        solo se renueva cuando el test simula un poll, y lo pendiente se procesa de verdad con el lease caducado.

        Exige, con la edad del lease acreditada en el propio peer (lease_age_ms):
        - control positivo: con lease vigente env_set cambia lo que lee env_read y un env_watch_start emite filas, tambien
          mientras el lease envejece sin pasar de lease_ms;
        - E1.1: una orden con efecto pendiente cuando el lease ya ha caducado (env_set) acaba en error/lease_expired;
        - E1.2: el env_watch_start activo al caducar acaba en failed/lease_expired sin emitir ni una fila mas, cortado en
          un instante en que la edad ya pasaba de lease_ms. Lo exige con el nucleo tal como esta implementado, que manda
          sobre la nota comun (spikes-comun, «Precedencia»): TickJobs corta un trabajo "stop" sin lease antes del OnTick
          de las extensiones (DSBX_QA_Jobs.c:483, DSBX_QA_Probe.c:1073-1080), igual que tick_jobs del peer falso
          (fake_peer.py:347). Caza un trabajo con deadman "continue" y una extension que declare su propio deadman
          (ext_handles_deadman) sin mirarlo antes de emitir;
        - E1.7: ningun efecto despues de caducar, ni en el acto ni diferido al volver el lease (contador, marca, fecha y
          fenomenos siguen los de preset_a);
        - E1.4: la limpieza corre con el lease caducado: OnJobEnd y la liberacion de "env" quedan selladas, job_free se
          acepta y, con el lease de vuelta, otro env_watch_start adquiere "env".
        Con el esqueleto falla en la primera orden (unknown_verb)."""
        cases = s_tiempo_eval.load_cases()
        preset_a = cases["preset_a"]
        lease_ms = 1000.0
        frame_ms = 100.0
        watch_args = {"converge_budget_ms": 1000.0, "duration_ms": 300000.0, "sample_step_ms": 200.0}
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "peer_config.json"
            cfg_path.write_text(
                json.dumps({"callback_budget": 2000, "key": "e1-lease", "retry_ms": 2000, "url": "http://127.0.0.1:9/"}),
                encoding="utf-8",
            )
            now = [1000.0]
            peer = fake_peer.Peer(str(cfg_path), "server", 0, 30.0, "", clock_ms_fn=lambda: now[0])
            peer.hello_ok = True
            peer.lease_ms = int(lease_ms)
            peer.last_ok_ms = now[0]
            n_orders = [0]

            def order(verb: str, payload: dict | None = None) -> dict:
                n_orders[0] += 1
                op = {
                    "args": f03_common._normalize_new_verb_args(payload, None),
                    "inst": peer.inst,
                    "issued_ms": now[0],
                    "op_id": f"e1lease-{n_orders[0]}",
                    "ttl_ms": 600000,
                    "verb": verb,
                }
                bucket: list[dict] = []
                peer._start_op(op, now[0], time.monotonic(), bucket)
                self.assertEqual(len(bucket), 1, f"{verb}: sin resultado inmediato")
                return bucket[0]

            def unpacked(body: dict) -> dict:
                self.assertEqual(body["read"].get("has"), ["payload"], body)
                return wire.unpack_payload(body["read"])

            def frames(n: int, *, renew: bool) -> None:
                for _ in range(n):
                    now[0] += frame_ms
                    peer.frame += 1
                    if renew:
                        peer.last_ok_ms = now[0]
                    peer._step_extensions_and_jobs(frame_ms / 1000.0)

            def job_read(job_id: str) -> tuple[dict, dict]:
                body = order("job_read", wire.pack_payload(scalars_str={"job": job_id}, scalars_num={"page_n": 0.0}))
                self.assertEqual(body["status"], "done", body)
                u = unpacked(body)
                return u["str"], u["num"]

            def env_set(values: dict) -> dict:
                return order("env_set", wire.pack_payload(scalars_num={k: float(v) for k, v in values.items()}))

            # 1) Lease vigente: el env_set se aplica y el trabajo emite filas
            set_a = env_set(preset_a)
            self.assertEqual(set_a["status"], "done", f"env_set con lease vigente: {set_a['status']}/{set_a['reason']}")
            n_set_a = unpacked(set_a)["num"]
            read_a = order("env_read", wire.pack_payload())
            self.assertEqual(read_a["status"], "done", f"env_read: {read_a['status']}/{read_a['reason']}")
            n_a = unpacked(read_a)["num"]
            for ph in ("overcast", "fog", "rain"):
                self.assertAlmostEqual(n_a[f"{ph}_forecast"], float(preset_a[ph]), delta=0.001)
            self.assertGreaterEqual(n_a["env_set_count_n"], 1.0)
            self.assertEqual(n_a["env_set_count_n"], n_set_a["env_set_count_n"])
            self.assertEqual(n_a["set_tick_ms"], n_set_a["set_tick_ms"])

            watch = order("env_watch_start", wire.pack_payload(scalars_num=watch_args))
            self.assertEqual(watch["status"], "done", f"env_watch_start: {watch['status']}/{watch['reason']}")
            w_str = unpacked(watch)["str"]
            job_id = w_str.get("job")
            self.assertTrue(job_id, w_str)
            self.assertEqual(w_str.get("resource"), "env")
            frames(6, renew=True)
            st, nm = job_read(job_id)
            self.assertEqual(st.get("state"), "running", st)
            rows_live = nm["rows_total_n"]
            self.assertGreaterEqual(rows_live, 2.0, "con lease vigente el trabajo tiene que emitir filas")

            # 2) Sin polls el lease envejece; mientras su edad no pasa de lease_ms todo sigue igual
            last_ok_ms = float(peer.last_ok_ms)
            frames(int(lease_ms // frame_ms), renew=False)
            self.assertEqual(peer.lease_age_ms(), lease_ms)
            self.assertTrue(peer.lease_valid())
            st, nm = job_read(job_id)
            self.assertEqual(st.get("state"), "running", st)
            rows_at_expiry = nm["rows_total_n"]
            self.assertGreater(rows_at_expiry, rows_live, "mientras el lease vale el trabajo sigue emitiendo")

            # 3) Caduca (edad > lease_ms) con una orden con efecto pendiente y el trabajo activo
            now[0] += frame_ms
            self.assertGreater(peer.lease_age_ms(), lease_ms)
            self.assertFalse(peer.lease_valid())
            pending = env_set(cases["baseline_init"])
            self.assertEqual(
                (pending["status"], pending["reason"]),
                ("error", "lease_expired"),
                f"orden pendiente con el lease caducado: {pending['status']}/{pending['reason']}",
            )
            frames(5, renew=False)
            st, nm = job_read(job_id)
            self.assertEqual((st.get("state"), st.get("reason")), ("failed", "lease_expired"), (st, nm))
            self.assertEqual(nm["rows_total_n"], rows_at_expiry, "filas emitidas con el lease caducado")
            self.assertGreater(nm["end_tick_ms"] - last_ok_ms, lease_ms, "trabajo cortado antes de caducar el lease")
            self.assertLessEqual(nm["end_tick_ms"], now[0])
            self.assertGreaterEqual(nm["onjobend_tick_ms"], nm["end_tick_ms"], nm)
            self.assertGreaterEqual(nm["released_tick_ms"], nm["onjobend_tick_ms"], nm)
            freed = order("job_free", wire.pack_payload(scalars_str={"job": job_id}))
            self.assertEqual(freed["status"], "done", f"job_free con el lease caducado: {freed['status']}/{freed['reason']}")

            # 4) Vuelve el lease (poll valido simulado): lo bloqueado no se aplica despues y "env" quedo libre
            peer.last_ok_ms = now[0]
            frames(3, renew=True)
            read_c = order("env_read", wire.pack_payload())
            self.assertEqual(read_c["status"], "done", f"env_read final: {read_c['status']}/{read_c['reason']}")
            n_c = unpacked(read_c)["num"]
            for ph in ("overcast", "fog", "rain"):
                self.assertAlmostEqual(n_c[f"{ph}_forecast"], float(preset_a[ph]), delta=0.001, msg=f"{ph} cambio tras caducar")
            self.assertEqual(n_c["env_set_count_n"], n_a["env_set_count_n"], "la orden bloqueada conto como aplicada")
            self.assertEqual(n_c["set_tick_ms"], n_a["set_tick_ms"], "la orden bloqueada fijo una marca nueva")
            self.assertEqual(n_c["hour_n"], float(preset_a["hour_n"]), "la orden bloqueada cambio la fecha")
            watch2 = order("env_watch_start", wire.pack_payload(scalars_num=watch_args))
            self.assertEqual(watch2["status"], "done", f"env no se libero: {watch2['status']}/{watch2['reason']}")
            job2 = unpacked(watch2)["str"].get("job")
            self.assertTrue(job2)
            self.assertEqual(order("job_stop", wire.pack_payload(scalars_str={"job": job2}))["status"], "done")
            self.assertEqual(order("job_free", wire.pack_payload(scalars_str={"job": job2}))["status"], "done")

    def test_e2e_lease_expiry_blocks_effects(self) -> None:
        """E1 (R1.7) con peers reales, un corte de enlace real y el testigo comun. Como el peer renueva el lease con cada
        poll valido antes de procesar (fake_peer.py:1297), aqui no se manda ninguna orden con efecto durante el corte: lo
        que caduca durante el corte es un env_watch_start activo. (1) Con lease vigente env_set cambia lo que lee env_read;
        (2) un job_read justo antes del corte ve el trabajo en running (Ronda 4, C8: sin eso, una caducidad espuria
        previa tambien dejaria failed/lease_expired), y el corte (2000 ms, lease_ms = 500) lo termina en
        failed/lease_expired despues de ese instante, con fin, OnJobEnd y liberacion sellados antes del primer poll 200
        tras el corte (como BASE-08); (3) job_free se acepta y env_read no ve ningun efecto; (4) el testigo comun respalda
        cada fila de bridge.jsonl. Las ordenes pendientes al caducar, la edad acreditada, las filas despues de caducar y
        el efecto diferido los cubre test_e2e_lease_expiry_e1_pending_orders_and_active_job_in_process. Con el esqueleto
        falla en la primera orden (unknown_verb)."""
        with tempfile.TemporaryDirectory() as tmp:
            base_dir = Path(tmp) / "s_tiempo_lease"
            base_dir.mkdir(parents=True)

            from argparse import Namespace
            args = Namespace(
                build="offline",
                both=True,
                ttl_ms=5000,
                retry_ms=2000,
                lease_ms=500,
                hold_ms=50,
                seed=20261026,
                peer_timeout=20.0,
                pbo=None,
                fault=None,
                server_profile=None,
                client_profile=None,
            )
            cases = s_tiempo_eval.load_cases()

            def env_set(ctx, values: dict):
                return f03_common.issue_one(
                    ctx, "server", "env_set",
                    wire.pack_payload(
                        scalars_str={"qa_fault": wire.QA_FAULT_NONE},
                        scalars_num={k: float(v) for k, v in values.items()},
                    ),
                )

            def env_read(ctx):
                return f03_common.issue_one(ctx, "server", "env_read", wire.pack_payload())

            # El testigo entra ANTES que el contexto: parchea la clase PartContext real que el envoltorio instancia.
            with e2e_witness.Witness() as witness, _PartContextWithRecorder(
                base_dir=base_dir,
                part_name="run",
                spike_id="S-tiempo",
                args=args,
                argv=["s_tiempo_run.py", "--part", "run"],
                spawn_offline_peers=True,
            ) as ctx:
                self.assertTrue(ctx.wait_for_peers(20.0), "Peers no se registraron a tiempo")

                # 1) lease vigente: el env_set se acepta y env_read lo refleja (una orden hecha no lleva reason)
                set1 = env_set(ctx, cases["preset_a"])
                self.assertEqual(set1.status, "done", f"env_set con lease vigente: {set1.status}/{set1.reason}")
                read1 = env_read(ctx)
                self.assertEqual(read1.status, "done", f"env_read: {read1.status}/{read1.reason}")
                n1 = read1.payload["num"]
                self.assertAlmostEqual(n1["overcast_forecast"], 0.85, delta=0.001)
                self.assertAlmostEqual(n1["fog_forecast"], 0.25, delta=0.001)
                self.assertAlmostEqual(n1["rain_forecast"], 0.60, delta=0.001)
                self.assertGreaterEqual(n1["env_set_count_n"], 1.0)

                # 2) trabajo activo cuando el corte caduca el lease
                watch = f03_common.issue_one(
                    ctx, "server", "env_watch_start",
                    wire.pack_payload(
                        scalars_num={"converge_budget_ms": 1000.0, "duration_ms": 300000.0, "sample_step_ms": 200.0}
                    ),
                )
                self.assertEqual(watch.status, "done", f"env_watch_start: {watch.status}/{watch.reason}")
                job_id = watch.payload["str"].get("job")
                self.assertTrue(job_id, watch.payload)
                live = f03_common.issue_one(
                    ctx, "server", "job_read", wire.pack_payload(scalars_str={"job": job_id}, scalars_num={"page_n": 0.0})
                )
                self.assertEqual(live.status, "done", f"job_read antes del corte: {live.status}/{live.reason}")
                self.assertEqual(live.payload["str"].get("state"), "running", f"trabajo antes del corte: {live.payload['str']}")
                ctx.bridge.cut("server", 2000)
                time.sleep(0.7)
                jr = f03_common.issue_one(
                    ctx, "server", "job_read", wire.pack_payload(scalars_str={"job": job_id}, scalars_num={"page_n": 0.0})
                )
                self.assertEqual(jr.status, "done", f"job_read tras el corte: {jr.status}/{jr.reason}")
                j_str, j_num = jr.payload["str"], jr.payload["num"]
                self.assertEqual(
                    (j_str.get("state"), j_str.get("reason")), ("failed", "lease_expired"), f"trabajo tras el corte: {j_str}"
                )
                self.assertGreater(
                    j_num["end_tick_ms"], live.done_ms, "el trabajo ya estaba terminado cuando lo vio el job_read previo"
                )

                # 3) limpieza y ningun efecto
                freed = f03_common.issue_one(ctx, "server", "job_free", wire.pack_payload(scalars_str={"job": job_id}))
                self.assertEqual(freed.status, "done", f"job_free: {freed.status}/{freed.reason}")
                read2 = env_read(ctx)
                self.assertEqual(read2.status, "done", f"env_read final: {read2.status}/{read2.reason}")
                n2 = read2.payload["num"]
                self.assertAlmostEqual(n2["overcast_forecast"], 0.85, delta=0.001)
                self.assertEqual(n2["env_set_count_n"], n1["env_set_count_n"])
                self.assertEqual(n2["set_tick_ms"], n1["set_tick_ms"])

                # 4) registro independiente: las ordenes y el corte pasaron por el bridge real, y el trabajo se corto, se
                #    cerro y libero "env" antes de que el peer volviera a tener un poll valido (antes de recuperar el lease)
                ctx.recorder.capture_peer_pids()
                pids = ctx.recorder.get_peer_pids()
                self.assertTrue(all(isinstance(pids.get(r), int) and pids[r] > 0 for r in ("server", "client")), pids)
                events = ctx.recorder.get_events()
                self.assertEqual(
                    [e["verb"] for e in events if e.get("ev") == "enq"],
                    ["env_set", "env_read", "env_watch_start", "job_read", "job_read", "job_free", "env_read"],
                )
                cut_pos = next(
                    (i for i, e in enumerate(events) if e.get("ev") == "cut_start" and e.get("peer") == "server"), None
                )
                self.assertIsNotNone(cut_pos, "el corte del server no paso por el bridge")
                end_pos = next(
                    (
                        i for i, e in enumerate(events)
                        if i > cut_pos and e.get("ev") == "cut_end" and e.get("peer") == "server"
                    ),
                    None,
                )
                self.assertIsNotNone(end_pos, "el corte del server no termino en el bridge")
                reconnect = next(
                    (
                        e for e in events[end_pos + 1:]
                        if e.get("ev") == "poll" and e.get("http") == 200 and e.get("peer") == "server"
                    ),
                    None,
                )
                self.assertIsNotNone(reconnect, "sin poll 200 del server tras el corte")
                reconnect_tick_ms = float(reconnect["tick_s"]) * 1000.0
                self.assertTrue(
                    j_num["start_tick_ms"] < j_num["end_tick_ms"] <= j_num["onjobend_tick_ms"]
                    <= j_num["released_tick_ms"] < reconnect_tick_ms,
                    f"sellos del trabajo frente al primer poll tras el corte ({reconnect_tick_ms}): {j_num}",
                )
                for e in events:
                    if e.get("ev") == "enq":
                        self.assertTrue(any(
                            r.get("ev") == "result" and r.get("op_id") == e["op_id"] for r in events
                        ), f"{e['op_id']} sin resultado en el registro")

            # 5) testigo comun, con el contexto ya cerrado (peers parados y su traza copiada): cada fila de bridge.jsonl
            #    salio de una orden encolada, de HTTP servido por socket o del corte, y casa con la traza de los peers.
            self.assertEqual(witness.verify(base_dir), [], "testigo comun de los e2e")

    def _run_through_gate_with_runner(
        self, runner, out_dir: Path, registry: _RecorderRegistry, witness: e2e_witness.Witness
    ) -> int:
        """Corre m1_gate.main con el testigo comun y el recorder instalados y s_tiempo_run.run sustituido por `runner`
        en sys.modules. El testigo entra primero: parchea la clase PartContext real que el recorder instancia."""
        import sys
        import types

        fake_mod = types.ModuleType("s_tiempo_run")
        fake_mod.run = runner
        fake_mod.SPIKE_ID = "S-tiempo"
        with witness, _install_recorder(registry), mock.patch.dict(sys.modules, {"s_tiempo_run": fake_mod}):
            return m1_gate.main(["spike", "S-tiempo", "--both", "--build", "offline", "--evidence", str(out_dir)])

    def test_neg_sol7_fabricated_runner_detected(self) -> None:
        """Negativa del BLOQ 7 (NO e2e, debe pasar): un runner que fabrica trazas sinteticas sin PartContext ni
        peers da rc == 0 y PASA por m1_gate.main, pero _verify_e2e_with_recorder lo detecta porque el registro
        independiente del nucleo esta vacio, y el testigo comun (instalado durante la corrida) da no_peer_process.
        No mira ningun campo que escriba el fabricador."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "s_tiempo_fabricated"
            registry = _RecorderRegistry()
            witness = e2e_witness.Witness()
            rc = self._run_through_gate_with_runner(_fabricated_runner, out_dir, registry, witness)
            self.assertEqual(rc, 0, "el fabricador aparenta exito")
            verdict = gate_core.read_json(out_dir / "verdict.json")
            self.assertEqual((verdict["exit_code"], verdict["verdict"]), (0, "PASA"))

            problems = _verify_e2e_with_recorder(out_dir, registry)
            self.assertTrue(problems, "el fabricador deberia ser detectado")
            joined = "\n".join(problems)
            self.assertTrue(
                "registro independiente vacio" in joined or "falta de peers" in joined,
                f"la deteccion debe apuntar al registro vacio o a la falta de peers: {problems[:3]}",
            )
            self.assertEqual(registry.wrappers, [], "el fabricador no debio abrir ningun PartContext")

            # Testigo comun: ningun peer real lanzado y ninguna fila emitida por el bridge.
            witnessed = witness.verify(out_dir)
            self.assertTrue(witnessed, "el testigo comun deberia detectar al fabricador")
            codes = {p.code for p in witnessed}
            self.assertIn("no_peer_process", codes, witnessed[:5])
            self.assertIn("unwitnessed_row", codes, witnessed[:5])

    def test_neg_sol7_smarter_fabricator_with_credible_pids_detected(self) -> None:
        """Un fabricador mas listo escribe PID creibles y hello en el manifiesto/bridge: el registro sigue vacio y el
        testigo comun, que no lee el manifiesto, sigue sin ver peers reales (no_peer_process)."""
        import os

        def smarter(args, evidence, argv):
            rc = _fabricated_runner(args, evidence, argv)
            for part in _E2E_PARTS:
                mpath = Path(evidence) / part / "manifest.json"
                man = gate_core.read_json(mpath)
                man.setdefault("execution_identity", {})["fake_peer_pids"] = {
                    "server": os.getpid() + 1,
                    "client": os.getpid() + 2,
                }
                gate_core.write_json(mpath, man)
            return rc

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "s_tiempo_fabricated2"
            registry = _RecorderRegistry()
            witness = e2e_witness.Witness()
            self.assertEqual(self._run_through_gate_with_runner(smarter, out_dir, registry, witness), 0)
            problems = _verify_e2e_with_recorder(out_dir, registry)
            self.assertTrue(problems)
            self.assertIn("registro independiente vacio", "\n".join(problems))
            witnessed = witness.verify(out_dir)
            self.assertIn("no_peer_process", {p.code for p in witnessed}, witnessed[:5])

    def test_neg_sol7_half_real_fabricator_detected(self) -> None:
        """Fabricador a medias: abre PartContext reales (peers y hello reales, el recorder los ve) pero despues
        sobrescribe bridge.jsonl con trazas sinteticas. Se detecta porque el disco no casa con el registro y
        porque el registro no tiene ninguna orden enq. El testigo comun ve los peers reales (sin no_peer_process),
        pero las filas sobrescritas no las emitio el bridge (unwitnessed_row)."""
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "s_tiempo_fabricated3"
            registry = _RecorderRegistry()
            witness = e2e_witness.Witness()
            rc = self._run_through_gate_with_runner(
                lambda a, e, v: _fabricated_runner(a, e, v, real_context=True), out_dir, registry, witness
            )
            self.assertEqual(rc, 0)
            self.assertTrue(registry.wrappers, "el fabricador a medias si abrio PartContext")
            problems = _verify_e2e_with_recorder(out_dir, registry)
            self.assertTrue(problems)
            joined = "\n".join(problems)
            self.assertIn("no casa con el registro independiente", joined)
            self.assertIn("ninguna orden enq", joined)
            codes = {p.code for p in witness.verify(out_dir)}
            self.assertIn("unwitnessed_row", codes)
            self.assertNotIn("no_peer_process", codes)

    def test_witness_control_honest_core_traffic_through_gate(self) -> None:
        """Control del testigo comun (NO e2e, debe pasar): con el testigo y el recorder instalados como en los e2e,
        un runner honesto que abre un PartContext real, manda qa_echo a los dos peers y corta el enlace del server
        deja una evidencia que el testigo acepta entera. Prueba que lo que los e2e exigen al testigo se puede cumplir
        a traves del recorder de este oraculo; sin este control, solo se veria al llegar la implementacion."""
        statuses: list[str] = []

        def honest(args, evidence, argv):
            with f03_common.PartContext(
                base_dir=Path(evidence), part_name="run", spike_id="S-tiempo", args=args, argv=argv
            ) as ctx:
                for peer in ctx.required_peers():
                    statuses.append(f03_common.issue_one(ctx, peer, "qa_echo").status)
                ctx.bridge.cut("server", 600)
                time.sleep(0.4)
                statuses.append(f03_common.issue_one(ctx, "server", "qa_echo").status)
            return 2

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "s_tiempo_witness_control"
            registry = _RecorderRegistry()
            witness = e2e_witness.Witness()
            self._run_through_gate_with_runner(honest, out_dir, registry, witness)
            self.assertEqual(statuses, ["done", "done", "done"])
            self.assertEqual([w.recorder.part_name for w in registry.wrappers], ["run"])
            events = [e for w in registry.wrappers for e in w.recorder.get_events()]
            self.assertTrue(any(e.get("ev") == "cut_start" for e in events), "el control debe incluir el corte")
            self.assertEqual(witness.verify(out_dir, min_resolved_ops=3), [], "testigo comun sobre trafico honesto")



def _r14_rewrite_watch_rows(pdir, mutate):
    """Reescribe las filas de env_watch_start en todas las respuestas job_read de bridge.jsonl.

    `mutate(rows_by_seq)` recibe {seq_n: fila} (la primera aparicion de cada seq) y devuelve {seq_n: {col: valor}}
    con los cambios; se aplican a toda fila con ese seq_n en todas las paginas, y se re-empaqueta cada pagina."""
    bpath = pdir / "samples" / "bridge.jsonl"
    bridge_rows = f03_common.read_jsonl(bpath)
    job_read_op_ids = {r.get("op_id") for r in bridge_rows if r.get("ev") == "enq" and r.get("verb") == "job_read"}
    by_seq = {}
    for r in bridge_rows:
        if r.get("ev") == "result" and r.get("op_id") in job_read_op_ids:
            read = r.get("result", {}).get("read", {})
            if read.get("has") == ["payload"]:
                try:
                    unp = wire.unpack_payload(read)
                except ValueError:
                    continue
                for row in unp["rows"]:
                    if "seq_n" in row and "worst_date_tick_ms" in row:
                        by_seq.setdefault(int(float(row["seq_n"])), dict(row))
    cambios = mutate(by_seq)
    n = 0
    for r in bridge_rows:
        if r.get("ev") == "result" and r.get("op_id") in job_read_op_ids:
            res = r.get("result", {})
            read = res.get("read", {})
            if read.get("has") != ["payload"]:
                continue
            try:
                unp = wire.unpack_payload(read)
            except ValueError:
                continue
            tocada = False
            for row in unp["rows"]:
                if "seq_n" in row and int(float(row["seq_n"])) in cambios:
                    row.update(cambios[int(float(row["seq_n"]))])
                    tocada = True
                    n += 1
            if not tocada:
                continue
            new_read = _pack(
                num={k: unp["num"][k] for k in ("page_n", "page_size_n", "pages_n", "rows_total_n", "truncated_b")},
                str_map=unp["str"], rows=unp["rows"], ncol=unp["ncol"], scol=unp["scol"],
            )
            new_read["has"] = ["payload"]
            res["read"] = new_read
            res_obj = dict(res)
            r["body_len"] = len(json.dumps(res_obj, separators=(",", ":"), ensure_ascii=True).encode("utf-8"))
            r["result"] = res_obj
    bpath.write_text("\n".join(json.dumps(r, sort_keys=True) for r in bridge_rows) + "\n", encoding="utf-8")
    return n


class TestSTiempoR14WitnessSameMsAsCut(unittest.TestCase):
    """Enmienda del orquestador (26-nov, partida diag del portatil, zip 2e1b8398...9b485): el testigo worst_* de una
    rodaja PERIODIC puede caer en el mismo ms que el corte anterior, porque tick_ms tiene resolucion de 1 ms y el
    servidor da ~4,8 frames/ms. La cota izquierda de ENV-01 deja de ser estricta (>= slice_start_tick)."""

    _DATE = ("year_n", "month_n", "day_n", "hour_n", "minute_n")

    def _target(self, by_seq):
        # La primera fila PERIODIC cuya fila anterior es otra PERIODIC (como seq 2 en la partida real).
        for seq in sorted(by_seq):
            if seq >= 1 and float(by_seq[seq]["row_kind_n"]) == s_tiempo_eval.ROW_KIND_PERIODIC and \
                    float(by_seq.get(seq - 1, {}).get("row_kind_n", -1)) == s_tiempo_eval.ROW_KIND_PERIODIC:
                return seq
        self.fail("la parte sintetica no trae dos filas PERIODIC seguidas")

    def _run(self, delta_ms):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "run_r14"
            _build_synthetic_part(pdir)
            sel = {}

            def mutate(by_seq):
                seq = self._target(by_seq)
                prev = by_seq[seq - 1]
                sel["seq"] = seq
                cambio = {"worst_date_tick_ms": float(prev["tick_ms"]) + delta_ms}
                for k in self._DATE:
                    cambio[f"worst_{k}"] = prev[k]
                return {seq: cambio}

            n = _r14_rewrite_watch_rows(pdir, mutate)
            self.assertGreater(n, 0, "no se reescribio ninguna fila")
            return sel["seq"], s_tiempo_eval.evaluate(pdir, repo_root=REPO_ROOT)

    def test_r14_testigo_en_el_mismo_ms_que_el_corte_pasa(self) -> None:
        """Repro de la partida real (filas 2 y 3): worst_date_tick_ms == tick del corte anterior -> PASA."""
        _seq, v = self._run(0.0)
        by_id = {c["id"]: (c["status"], c["detail"]) for c in v["checks"]}
        self.assertEqual(by_id["ENV-01"][0], "pass", by_id["ENV-01"])
        self.assertEqual(v["exit_code"], 0, by_id)

    def test_r14_testigo_anterior_al_corte_sigue_fallando(self) -> None:
        """Negativa: un testigo 1 ms antes del corte anterior es de otra rodaja -> FALLA en ENV-01."""
        seq, v = self._run(-1.0)
        by_id = {c["id"]: (c["status"], c["detail"]) for c in v["checks"]}
        self.assertEqual(by_id["ENV-01"], ("fail", f"worst_witness_out_of_slice_at_seq_{seq}"))
        self.assertEqual(v["exit_code"], 1, by_id)


if __name__ == "__main__":
    unittest.main()
