"""Runner de S-toma (brief 2026-11-14-m1-f0.3-s-toma-brief.md §4, E1-E9, T1-T14).

Las ordenes van por el nucleo (``PartContext`` / ``issue_one`` / ``read_job_pages``) y el ``bridge.jsonl`` lo escribe
el nucleo. Este runner solo decide el guion de las etapas S0a..S3d, registra en ``scenario.jsonl`` las marcas del
arnes (``run_meta``, ``take_meta``, ``clock_pair``, ``stimulus``, ``cut_window`` y ``key_rejection``) y deja que el
evaluador (``s_toma_eval.py``) decida con las lecturas crudas del puente. No inventa etiquetas: los efectos que el
evaluador consume salen de las filas de los trabajos ``take_*`` y de las ordenes reales.
"""

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import f03_common
import gate_core
import s_toma_eval
import s_toma_mutants
import wire

SPIKE_ID = "S-toma"
FIXTURE_REL = "DayZSandbox_dev/qa/fixtures/s_toma_fixture.json"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
PEERS = ("server", "client")
TAKE_PREFIX_LEN = 8
LOOK_DX_PX = 40.0
LOOK_PULSES = 38
LOOK_PULSE_MS = 40.0
POST_WATCH_MS = 2200.0
WATCH_MS = 30000.0
WATCH_TO_MS = 5000.0
S3B_CASES = ("old_take_same_epoch", "other_epoch", "other_director_c1", "other_director_c2")
S3C_CASES = (
    "drop_first_req", "drop_first_ack", "simul_key_and_web", "held_go_after_key",
    "stale_notify_take_a", "stale_notify_take_b", "ack2", "new", "epoch_dup_1", "epoch_dup_2",
    "cut_nokey", "cut_before", "cut_after", "procdup_1", "procdup_2",
)
S3A_CASES = ("conn_drop_no_effects", "conn_drop_after_effects", "stop_before_go", "double_stop_at_go", "stop_at_600ms")

MUTANT_TARGETS = {
    "despachar_desfasado": {("S1", 2)},
    "jitter_gt_100ms": {("S1", 2), ("S1c", 2)},
    "fase_muestreo_desplazada": {("S1", 3)},
    "peer_reiniciado_en_toma": {("S1", 2)},
    "gesto_pendiente_no_cancelado": {("S2", 1), ("S2", 2), ("S2", 3)},
    "conflicto_tecla_ignorado": set(),
    "proteccion_retenida_al_salir": {("S1", 1)},
    "traza_cam_incompleta": {("S1", 2)},
    "cam_desviada_b6": {("S1", 2)},
}


# `qa_fault` ocupa 24 caracteres en el cable: con el nombre entero, `take_arm` ni se emitia.
WIRE_FAULTS = {
    "gesto_pendiente_no_cancelado": "gesto_pendiente",
    "proteccion_retenida_al_salir": "proteccion_retenida",
}


def _fault_for_take(ctx, stage, rep):
    fault = getattr(ctx, "fault", None)
    if not fault:
        return None
    if (stage, int(rep)) in MUTANT_TARGETS.get(fault, set()):
        return fault
    return None


# ------------------------------------------------------------------ contexto de parte
def _fixture_bytes():
    return (FIXTURES_DIR / "s_toma_fixture.json").read_bytes()


def _fixture():
    return json.loads(_fixture_bytes().decode("utf-8"))


def _sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


class STomaPartContext(f03_common.PartContext):
    """PartContext que ademas publica los parametros de identidad que exige S-toma (A3, BLOQ 12)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.exp_stamp = None
        self.fixture_sha256 = None
        self.prev_peer_logs = []
        try:
            import s3_eval
            self.exp_stamp = s3_eval.compute_exp_stamp_at_commit(self.git_head or "", repo_root=self.repo_root)
        except Exception:
            self.exp_stamp = None
        try:
            self.fixture_sha256 = _sha256_bytes(_fixture_bytes())
        except OSError:
            self.fixture_sha256 = None

    def finalize_manifest(self):
        manifest = super().finalize_manifest()
        params = manifest["identity"]["params"]
        params["adapter_ver_expected"] = "dsbx-qa-exp1+" + str(self.exp_stamp) if self.exp_stamp else ""
        params["fixture_sha256"] = self.fixture_sha256 or ""
        # El prefijo de toma es aleatorio por parte: fuera de la identidad comun (`mixed_parts`); esta en `run_meta`.
        gate_core.write_json(self.part_dir / "manifest.json", manifest)
        return manifest

    def close(self):
        if self.prev_peer_logs:
            proc = self.procs.get("server")
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            path = self.peer_logs.get("server")
            try:
                cur = path.read_bytes() if path is not None else b""
                log = b""
                rows = []
                for seg, chunk in enumerate(self.prev_peer_logs, start=1):
                    offset = len(log)
                    log += chunk
                    rows.append({"peer": "server", "seg": seg, "offset": offset, "len": len(chunk),
                                 "sha256": None})
                    if not chunk.endswith(b"\n"):
                        log += b"\n"
                log += cur
                if path is not None:
                    with path.open("wb") as fh:
                        fh.write(log)
                    for row in rows:
                        row["sha256"] = hashlib.sha256(log[row["offset"]:row["offset"] + row["len"]]).hexdigest()
                    self._append_trace_segments(rows)
            except OSError:
                pass
            self.prev_peer_logs = []
        super().close()

    def _append_trace_segments(self, rows):
        self.samples_dir.mkdir(parents=True, exist_ok=True)
        data = b"".join((json.dumps(row, sort_keys=True) + "\n").encode("utf-8") for row in rows)
        with (self.samples_dir / "peer_trace_segments.jsonl").open("ab") as fh:
            fh.write(data)


# ------------------------------------------------------------------ ayudas de orden
def _call(ctx, peer, verb, strs=None, nums=None, ncols=None, scols=None, rows=None, fault=None):
    payload = wire.pack_payload(strs, nums, ncols, scols, rows)
    return f03_common.issue_one(ctx, peer, verb, payload, qa_fault=fault)


def _clear_bridge_failure(ctx):
    try:
        ctx.bridge.failure = None
    except Exception:
        pass


def _try_call(ctx, peer, verb, strs=None, nums=None, ncols=None, scols=None, rows=None, fault=None):
    try:
        return _call(ctx, peer, verb, strs, nums, ncols, scols, rows, fault)
    except Exception:
        # Un reinicio del proceso peer corta la conexion HTTP en vuelo; el puente guarda ese fallo y lo relanza en
        # cada espera posterior. Se descarta aqui: la integridad del evaluador sigue juzgando las filas crudas.
        _clear_bridge_failure(ctx)
        return None


def _ok(out):
    return out is not None and out.status in ("done", "ok")


def _job_id(out):
    if out is None:
        return ""
    return str(out.payload.get("str", {}).get("job") or out.op_id or "")


def _finish_job(ctx, peer, jid):
    """Para el trabajo si sigue vivo, lee todas sus paginas y lo libera. Devuelve las filas crudas."""
    if not jid:
        return []
    _try_call(ctx, peer, "job_stop", {"job": jid})
    rows = []
    try:
        paged = f03_common.read_job_pages(ctx, peer, jid)
        rows = list(paged["rows"])
    except Exception:
        _clear_bridge_failure(ctx)
        rows = []
    _try_call(ctx, peer, "job_free", {"job": jid})
    return rows


def _sleep_until(ctx, target_h_ms):
    while True:
        left = float(target_h_ms) - ctx.now_h_ms()
        if left <= 0.0:
            return
        time.sleep(min(left / 1000.0, 0.05))


def _scn(ctx, row):
    ctx.record_scenario(dict(row))


def _take_id(ctx, label):
    prefix = ctx.take_prefix
    return (prefix + label)[:24]


# ------------------------------------------------------------------ marcas de escenario
def _run_meta(ctx, fx):
    ctx.take_prefix = os.urandom(TAKE_PREFIX_LEN // 2).hex() + "-"
    _scn(ctx, {
        "kind": "run_meta",
        "take_id_prefix": ctx.take_prefix,
        "calib_step_deg": 5.0,
        "calib_sign": 1,
        "eps_look_deg": 0.5,
        "no_pulse_shift_deg": 0.0,
    })


def _take_meta(ctx, stage, rep, case_id, take_id, mode, allow_dmg_pre_b, go_delay_ms, h_start_ms,
               contemp_yaw_ref_deg=0.0):
    _scn(ctx, {
        "kind": "take_meta",
        "stage": stage,
        "rep": int(rep),
        "case_id": case_id,
        "take_id": take_id,
        "mode": mode,
        "contemp_yaw_ref_deg": float(contemp_yaw_ref_deg),
        "allow_dmg_pre_b": int(allow_dmg_pre_b),
        "go_delay_ms": float(go_delay_ms),
        "h_start_ms": float(h_start_ms),
        "srv_epoch": 1,
    })


def _stimulus(ctx, stim_type, stage, rep, case_id, take_id, h_ms, key="", hold_ms=0.0, dx_px=0.0, sign=1):
    _scn(ctx, {
        "kind": "stimulus",
        "stim_type": stim_type,
        "stage": stage,
        "rep": int(rep),
        "case_id": case_id,
        "take_id": take_id,
        "h_ms": float(h_ms),
        "key": key,
        "hold_ms": float(hold_ms),
        "dx_px": float(dx_px),
        "sign": int(sign),
    })


def _poll_marks(ctx, peer, before_h, after_h):
    last_t = None
    last_tick = None
    first_t = None
    first_tick = None
    with ctx.bridge.cv:
        events = list(ctx.bridge.events)
    for ev in events:
        if ev.get("peer") != peer or ev.get("http") != 200:
            continue
        if ev.get("ev") not in ("poll", "keepalive"):
            continue
        t_ms = ev.get("t_ms")
        tick_s = ev.get("tick_s")
        if not isinstance(t_ms, (int, float)) or not isinstance(tick_s, (int, float)):
            continue
        if t_ms <= before_h:
            last_t, last_tick = float(t_ms), float(tick_s) * 1000.0
        elif t_ms >= after_h and first_t is None:
            first_t, first_tick = float(t_ms), float(tick_s) * 1000.0
    return last_t, last_tick, first_t, first_tick


def _cut_window(ctx, stage, case_id, take_id, peer, cut_start_h, reconnect_h, lease_ms):
    last_t, last_tick, rec_t, rec_tick = _poll_marks(ctx, peer, cut_start_h, reconnect_h)
    _scn(ctx, {
        "kind": "cut_window",
        "stage": stage,
        "case_id": case_id,
        "take_id": take_id,
        "peer": peer,
        "last_ok_poll_h_ms": float(last_t if last_t is not None else cut_start_h),
        "last_ok_poll_tick_ms": float(last_tick if last_tick is not None else 0.0),
        "reconnect_poll_h_ms": float(rec_t if rec_t is not None else reconnect_h),
        "reconnect_poll_tick_ms": float(rec_tick if rec_tick is not None else 0.0),
        "lease_ms": float(lease_ms),
    })


# ------------------------------------------------------------------ relojes
def _clock_pings(ctx, peer, stage, rep, phase, count=4, gen=None):
    last_tick = None
    for seq in range(count):
        h_send = ctx.now_h_ms()
        out = _try_call(ctx, peer, "take_clock_ping", {"peer_role": peer}, {"ping_seq": float(seq)})
        h_recv = ctx.now_h_ms()
        if not _ok(out):
            continue
        n = out.payload.get("num", {})
        tick = n.get("peer_tick_ms", n.get("tick_ms", 0.0))
        frame = n.get("peer_frame", n.get("frame", 0.0))
        last_tick = float(tick)
        _scn(ctx, {
            "kind": "clock_pair",
            "peer": peer,
            "stage": stage,
            "rep": int(rep),
            "phase": phase,
            "h_send_ms": float(h_send),
            "h_recv_ms": float(h_recv),
            "peer_tick_ms": float(tick),
            "peer_frame": int(frame),
            "inst": out.payload.get("str", {}).get("inst", ""),
            "epoch": gen,
        })
    return last_tick


# ------------------------------------------------------------------ escena y camara
def _scene_apply(ctx, fx, take_id, allow_dmg_pre_b=1, fault=None):
    nums = {
        "director_allow_dmg_pre_b": float(allow_dmg_pre_b),
        "actor_capable_b": 1.0,
        "director_present_b": 1.0,
        "spawn_infected_b": 1.0,
        "emote_initial_id": 13.0,
        "emote_pending_id": 1.0,
        "emote_future_id": 44.0,
    }
    return _try_call(ctx, "server", "take_scene_prep",
                     {"op": "apply", "take_id": take_id,
                      "director_id": fx["director"]["director_id"],
                      "director_engine_uid": ""}, nums, fault=fault)


def _scene_reset(ctx, fx, take_id):
    nums = {
        "director_allow_dmg_pre_b": 1.0,
        "actor_capable_b": 1.0,
        "director_present_b": 1.0,
        "spawn_infected_b": 1.0,
    }
    return _try_call(ctx, "server", "take_scene_prep", {"op": "reset", "take_id": take_id}, nums)


def _scene_verify(ctx, take_id):
    return _try_call(ctx, "server", "take_scene_prep", {"op": "verify", "take_id": take_id}, {})


def _scene_perturb(ctx, take_id):
    return _try_call(ctx, "server", "take_scene_prep", {"op": "perturb_fixture", "take_id": take_id}, {})


def _scene_director(ctx, take_id, director_id, engine_uid):
    nums = {"director_allow_dmg_pre_b": 1.0, "actor_capable_b": 1.0,
            "director_present_b": 1.0, "spawn_infected_b": 1.0}
    return _try_call(ctx, "server", "take_scene_prep",
                     {"op": "set_director", "take_id": take_id, "director_id": director_id,
                      "director_engine_uid": engine_uid}, nums)


def _scene_restart_epoch(ctx, take_id):
    return _try_call(ctx, "server", "take_scene_prep", {"op": "restart_epoch", "take_id": take_id}, {})


def _cam_load(ctx, take_id, path_hash):
    return _try_call(ctx, "client", "take_cam_prep",
                     {"op": "load_path", "take_id": take_id, "path_hash": path_hash}, {})


def _cam_set(ctx, take_id, op, nums=None, strs=None):
    payload_strs = {"op": op, "take_id": take_id}
    payload_strs.update(strs or {})
    return _try_call(ctx, "client", "take_cam_prep", payload_strs, nums or {})


_S3_FALLBACK_ITEM = {"Body": "HikingJacket_Black", "Legs": "CargoPants_Black", "Headgear": "BaseballCap_Black",
                     "Feet": "AthleticShoes_Black", "Back": "AssaultBag_Black", "Armband": "Armband_Red"}


def _act_scene_populate(ctx, fx, fallback=False):
    """Siembra los actores de la fixture en el backend de actores de S3 para que `act_observe` tenga filas (B6).

    En partida el backend acepta las prendas de la fixture. El peer falso de S3 de esta base solo conoce un catalogo
    reducido: si rechaza la prenda, se reintenta con una equivalente por ranura para que `act_observe` devuelva filas.
    """
    rows = []
    for actor in fx["actors"]:
        spec = ";".join(
            f"{w['slot_name']}:{_S3_FALLBACK_ITEM.get(w['slot_name'], w['item_class']) if fallback else w['item_class']}"
            for w in actor["wardrobe"]
        )
        rows.append({
            "actor_id": actor["actor_id"],
            "character": actor["real_class"],
            "wardrobe_spec": spec,
            "x_m": float(actor["mark_pos_m"][0]),
            "z_m": float(actor["mark_pos_m"][2]),
        })
    out = _try_call(ctx, "server", "act_scene_apply", {"cap_mode": "normal"}, {"props_n": 2.0},
                    ["x_m", "z_m"], ["actor_id", "character", "wardrobe_spec"], rows)
    if not fallback and out is not None and out.status == "rejected":
        return _act_scene_populate(ctx, fx, fallback=True)
    return out


def _observe_actors(ctx, fx):
    return _try_call(ctx, "server", "act_observe", {},
                     {"center_x_m": 103.0, "center_z_m": 104.0, "radius_m": 20.0})


def _take_observe(ctx, take_id):
    return _try_call(ctx, "server", "take_scene_prep", {"op": "observe", "take_id": take_id}, {})


def _start_observers(ctx, take_id, watch_ms=WATCH_MS):
    srv = _try_call(ctx, "server", "take_srv_observe_start", {"take_id": take_id}, {"watch_ms": float(watch_ms)})
    cli = _try_call(ctx, "client", "take_cli_watch_start", {"take_id": take_id}, {"watch_ms": float(watch_ms)})
    return _job_id(srv), _job_id(cli)


def _arm(ctx, fx, take_id, mode, sched_srv=1.0, sched_cli=1.0, stop_inject="none", fault=None,
         post_stop_watch_ms=POST_WATCH_MS, arm_delay_ms=200.0, expect_err=""):
    strs = {"take_id": take_id, "path_hash": fx["camera_path"]["path_hash"], "mode": mode,
            "stop_inject": stop_inject}
    if expect_err:
        strs["expect_err"] = expect_err
    nums = {"arm_delay_ms": float(arm_delay_ms), "sched_srv_tick_ms": float(sched_srv),
            "sched_cli_tick_ms": float(sched_cli), "post_stop_watch_ms": float(post_stop_watch_ms)}
    return _try_call(ctx, "server", "take_arm", strs, nums, fault=WIRE_FAULTS.get(fault, fault))


def _arm_with_fallback(ctx, fx, take_id, mode, **kwargs):
    """El peer falso de esta base solo entiende `common_time`/`deadman`; si `rpc` se rechaza, se reintenta."""
    out = _arm(ctx, fx, take_id, mode, **kwargs)
    if _ok(out):
        return out, mode
    if mode == "rpc":
        out2 = _arm(ctx, fx, take_id, "common_time", **kwargs)
        return out2, "common_time"
    return out, mode


def _stop(ctx, take_id, origin, fault=None):
    return _try_call(ctx, "server", "take_stop", {"take_id": take_id, "origin": origin}, {}, fault=fault)


def _key_op(ctx, fx, op, target_key="", fault=None):
    strs = {"op": op, "action_name": fx["action_name"],
            "candidates": ",".join(fx["candidate_keys"]), "target_key": target_key}
    return _try_call(ctx, "client", "take_key_op", strs, {}, fault=fault)


def _look_pulses(ctx, stage, rep, case_id, take_id, t0_h, count=LOOK_PULSES):
    for i in range(count):
        _stimulus(ctx, "look_pulse", stage, rep, case_id, take_id, t0_h + LOOK_PULSE_MS * (i + 1),
                  dx_px=LOOK_DX_PX, sign=1)


# ------------------------------------------------------------------ toma generica
def _run_take(ctx, fx, stage, rep, case_id, label, mode="rpc", allow_dmg_pre_b=1, go_delay_ms=0.0,
              stop_origin="web", stop_ms=3000.0, key_at_ms=None, key_hold_ms=0.0, reset_first=False,
              perturb=False, ui_blocker="", expect_err="", cut_after_ms=None, cut_ms=0.0,
              restart_epoch=False, watch_ms=WATCH_MS, sched_ahead_ms=800.0, post_stop_watch_ms=POST_WATCH_MS,
              fault=None):
    """Una toma con su observador de servidor y cliente, sus estimulos y su parada. Devuelve sus trabajos."""
    if fault is None:
        fault = _fault_for_take(ctx, stage, rep)
    if fault == "peer_reiniciado_en_toma":
        stop_ms = 1200.0
    take_id = _take_id(ctx, label)
    h_start = ctx.now_h_ms()
    if restart_epoch:
        _scene_restart_epoch(ctx, take_id)
    if perturb:
        _scene_perturb(ctx, take_id)
    if reset_first:
        _scene_reset(ctx, fx, take_id)
    _scene_apply(ctx, fx, take_id, allow_dmg_pre_b=allow_dmg_pre_b)
    _scene_verify(ctx, take_id)
    _act_scene_populate(ctx, fx)
    _observe_actors(ctx, fx)
    _take_observe(ctx, take_id)
    _take_meta(ctx, stage, rep, case_id, take_id, mode, allow_dmg_pre_b, go_delay_ms, h_start)
    if go_delay_ms:
        _cam_set(ctx, take_id, "set_go_delay", {"go_delay_ms": float(go_delay_ms)})
    if ui_blocker:
        _cam_set(ctx, take_id, "set_ui_blocker", strs={"ui_blocker": ui_blocker})
    _cam_load(ctx, take_id, fx["camera_path"]["path_hash"])
    srv_pre_tick = _clock_pings(ctx, "server", stage, rep, "pre", gen=None)
    cli_pre_tick = _clock_pings(ctx, "client", stage, rep, "pre", gen=None)
    srv_jid, cli_jid = _start_observers(ctx, take_id, watch_ms)
    _sleep_until(ctx, ctx.now_h_ms() + 80.0)
    if mode == "common_time":
        sched_srv = (srv_pre_tick if srv_pre_tick is not None else ctx.now_h_ms()) + float(sched_ahead_ms)
        sched_cli = (cli_pre_tick if cli_pre_tick is not None else ctx.now_h_ms()) + float(sched_ahead_ms)
    else:
        sched_srv = 1.0
        sched_cli = 1.0
    arm, actual_mode = _arm_with_fallback(ctx, fx, take_id, mode, sched_srv=sched_srv, sched_cli=sched_cli,
                                          expect_err=expect_err, post_stop_watch_ms=post_stop_watch_ms,
                                          fault=fault)
    if actual_mode != mode:
        # La toma se ejecuto en el modo que el peer acepto; el escenario declara el real.
        _take_meta(ctx, stage, rep, case_id, take_id, actual_mode, allow_dmg_pre_b, go_delay_ms, h_start)
    arm_jid = _job_id(arm)
    go_h = ctx.now_h_ms()
    cut_start_h = None
    cut_end_h = None
    _ahead = float(sched_ahead_ms) if (actual_mode == "common_time" and mode == "common_time") else 0.0
    stop_at = go_h
    if cut_after_ms is not None and cut_ms:
        _sleep_until(ctx, go_h + float(cut_after_ms))
        cut_start_h = ctx.now_h_ms()
        for peer in PEERS:
            ctx.bridge.cut(peer, cut_ms)
        cut_end_h = cut_start_h + float(cut_ms)
        ctx.bridge.wait_event(lambda ev: ev.get("ev") == "cut_end" and ev.get("peer") == "client",
                              int(cut_ms) + 8000)
        # Pulso de mirada tras el vencimiento (safety exit) y antes del cut_end:
        # TOM-06 conn_drop_after_effects exige respuesta de yaw posterior al pulso.
        _sleep_until(ctx, cut_end_h)
        _look_pulses(ctx, stage, rep, case_id, take_id, ctx.now_h_ms())
    if stop_ms is not None:
        if float(stop_ms) < float(sched_ahead_ms):
            _ahead = 0.0
        stop_at = go_h + _ahead + float(stop_ms)
        if key_at_ms is not None:
            key_h = go_h + _ahead + float(key_at_ms)
            _sleep_until(ctx, key_h)
            stim = "key_hold" if key_hold_ms else "key_press"
            _stimulus(ctx, stim, stage, rep, case_id, take_id, key_h, key=fx["expected_default_key"],
                      hold_ms=key_hold_ms, sign=1)
            _look_pulses(ctx, stage, rep, case_id, take_id, key_h)
        if fault == "peer_reiniciado_en_toma":
            _sleep_until(ctx, go_h + 1200.0)
            _scene_restart_epoch(ctx, take_id)
        _sleep_until(ctx, stop_at)
        if stop_origin:
            _stop(ctx, take_id, stop_origin)
            _stimulus(ctx, "web_stop" if stop_origin == "web" else "key_press", stage, rep, case_id, take_id,
                      stop_at, key=fx["expected_default_key"] if stop_origin != "web" else "", sign=1)
            _look_pulses(ctx, stage, rep, case_id, take_id, stop_at)
    if stop_ms is not None:
        watch_end = max(go_h + _ahead + WATCH_TO_MS, stop_at + float(post_stop_watch_ms))
    elif cut_end_h is not None:
        # Observadores vivos tras el terminal (lease ~3000 ms dentro del corte)
        # hasta despues del cut_end: el oraculo exige act_sample y frame_sample
        # con tick/h_ms estrictamente posteriores al terminal y sin huecos.
        watch_end = cut_end_h + float(post_stop_watch_ms)
    else:
        watch_end = ctx.now_h_ms()
    _sleep_until(ctx, watch_end)
    if cut_start_h is not None:
        for peer in PEERS:
            _cut_window(ctx, stage, case_id, take_id, peer, cut_start_h, cut_end_h or ctx.now_h_ms(),
                        ctx.lease_ms)
    srv_rows = _finish_job(ctx, "server", srv_jid)
    cli_rows = _finish_job(ctx, "client", cli_jid)
    arm_rows = _finish_job(ctx, "server", arm_jid)
    _clock_pings(ctx, "server", stage, rep, "post", gen=None)
    _clock_pings(ctx, "client", stage, rep, "post", gen=None)
    out = {"take_id": take_id, "arm": arm, "actual_mode": actual_mode, "arm_jid": arm_jid,
           "srv_jid": srv_jid, "cli_jid": cli_jid, "srv_rows": srv_rows, "cli_rows": cli_rows,
           "arm_rows": arm_rows, "h_start": h_start}
    if getattr(ctx, "mutant_takes", None) is not None:
        ctx.mutant_takes.append({"stage": stage, "rep": rep, "take_id": take_id, "arm": arm})
    return out


# ------------------------------------------------------------------ etapas
def _step_s0a(ctx, fx):
    _scene_reset(ctx, fx, _take_id(ctx, "s0a-reset"))
    _act_scene_populate(ctx, fx)
    _observe_actors(ctx, fx)
    audit = _key_op(ctx, fx, "audit_candidates",
                    fault=(ctx.fault if getattr(ctx, "fault", None) == "conflicto_tecla_ignorado" else None))
    _key_op(ctx, fx, "bind_key", target_key=fx["expected_default_key"])
    _cam_set(ctx, _take_id(ctx, "s0a-cam"), "status")
    take = _run_take(ctx, fx, "S0a", 1, "keydef", "keydef", mode="rpc", stop_origin="juego",
                     stop_ms=3000.0, key_at_ms=3000.0, reset_first=True)
    _key_op(ctx, fx, "bind_key", target_key=fx["candidate_keys"][1])
    _key_op(ctx, fx, "restore_bindings")
    return {"audit": audit, "take": take}


def _step_s0b(ctx, fx):
    # Recarga del cliente simulada en offline: el contrato comun la representa con await_operator.
    def sim(c):
        return {"reloaded": True}

    try:
        f03_common.await_operator(ctx, step="S0b_client_reload", action="reload_client",
                                  instructions="Recarga el cliente DayZ y confirma.",
                                  predicate=lambda ev: True, timeout_s=30.0, offline_sim=sim)
    except Exception:
        pass
    take = _run_take(ctx, fx, "S0b", 1, "keyreb", "keyreb", mode="rpc", stop_origin="juego",
                     stop_ms=4200.0, key_at_ms=1200.0, reset_first=True)
    return {"take": take}


def _step_s1(ctx, fx):
    reps = []
    for rep in (1, 2, 3):
        allow = 0 if rep == 2 else 1
        take = _run_take(ctx, fx, "S1", rep, f"s1_r{rep}", f"s1-r{rep}", mode="rpc",
                         allow_dmg_pre_b=allow, stop_origin="web", stop_ms=3000.0,
                         reset_first=True, perturb=(rep == 2), go_delay_ms=0.0,
                         watch_ms=WATCH_MS, post_stop_watch_ms=POST_WATCH_MS)
        reps.append(take)
    return {"reps": reps}


def _step_s1sel(ctx, fx):
    sel = []
    for rep, delay in ((1, 0.0), (2, 160.0), (3, 0.0)):
        take = _run_take(ctx, fx, "S1sel", rep, f"s1sel_r{rep}", f"sel-r{rep}", mode="rpc",
                         allow_dmg_pre_b=1, stop_origin="web", stop_ms=3000.0,
                         reset_first=True, go_delay_ms=delay)
        sel.append(take)
    ct = []
    for rep in (1, 2, 3):
        allow = 0 if rep == 2 else 1
        take = _run_take(ctx, fx, "S1c", rep, f"s1c_r{rep}", f"ct-r{rep}", mode="common_time",
                         allow_dmg_pre_b=allow, stop_origin="web", stop_ms=3000.0,
                         reset_first=True, sched_ahead_ms=800.0)
        ct.append(take)
    return {"sel": sel, "common_time": ct}


def _step_s2(ctx, fx):
    reps = []
    for rep in (1, 2, 3):
        hold = 600.0 if rep == 2 else 0.0
        take = _run_take(ctx, fx, "S2", rep, f"s2_r{rep}", f"s2-r{rep}", mode="rpc",
                         allow_dmg_pre_b=1, stop_origin="juego", stop_ms=3000.0,
                         key_at_ms=3000.0, key_hold_ms=hold, reset_first=True)
        reps.append(take)
    return {"reps": reps}


def _step_s2c(ctx, fx):
    reps = []
    for rep in (1, 2, 3):
        allow = 0 if rep == 2 else 1
        take = _run_take(ctx, fx, "S2c", rep, f"s2c_r{rep}", f"s2c-r{rep}", mode="common_time",
                         allow_dmg_pre_b=allow, stop_origin="juego", stop_ms=3000.0,
                         key_at_ms=3000.0, reset_first=True, sched_ahead_ms=800.0)
        reps.append(take)
    return {"reps": reps}


def _step_s3a(ctx, fx):
    out = {}
    # Rechazos sincronos de armado: un observador de segmento (sin take_meta) cubre los tres intentos.
    seg_tid = _take_id(ctx, "s3aobs")
    srv_seg, cli_seg = _start_observers(ctx, seg_tid)
    _sleep_until(ctx, ctx.now_h_ms() + 80.0)
    for err in ("cam_not_ready", "actor_incapable", "no_director"):
        tid = _take_id(ctx, err.replace("_", "-")[:12])
        arm = _arm(ctx, fx, tid, "rpc", expect_err=err)
        out[err] = {"arm": arm, "take_id": tid}
    _sleep_until(ctx, ctx.now_h_ms() + 2200.0)
    _finish_job(ctx, "server", srv_seg)
    _finish_job(ctx, "client", cli_seg)
    # Corte sin efectos: GO debido mas alla de la ventana, lease ya vencido en el corte.
    out["conn_drop_no_effects"] = _run_take(
        ctx, fx, "S3a", 1, "conn_drop_no_effects", "drop-nf", mode="common_time",
        stop_origin=None, stop_ms=None, reset_first=True, cut_after_ms=0.0, cut_ms=3600.0,
        sched_ahead_ms=10000.0)
    # Corte tras efectos: GO a los 1500 ms del ultimo poll, corte sostenido hasta los 3400 ms.
    out["conn_drop_after_effects"] = _run_take(
        ctx, fx, "S3a", 2, "conn_drop_after_effects", "drop-ef", mode="common_time",
        stop_origin=None, stop_ms=None, reset_first=True, cut_after_ms=1500.0, cut_ms=1900.0,
        sched_ahead_ms=1.0)
    # Stop antes del GO: se para antes de la hora programada.
    out["stop_before_go"] = _run_take(
        ctx, fx, "S3a", 3, "stop_before_go", "stop-bg", mode="common_time",
        stop_origin="web", stop_ms=300.0, reset_first=True, sched_ahead_ms=2000.0)
    # Doble stop en el frame del GO.
    out["double_stop_at_go"] = _run_take(
        ctx, fx, "S3a", 4, "double_stop_at_go", "dbl-go", mode="rpc",
        stop_origin="web", stop_ms=0.0, reset_first=True)
    out["double_stop_at_go"]["second"] = _stop(ctx, out["double_stop_at_go"]["take_id"], "web")
    # Stop a los 600 ms.
    out["stop_at_600ms"] = _run_take(
        ctx, fx, "S3a", 5, "stop_at_600ms", "stop-600", mode="rpc",
        stop_origin="web", stop_ms=600.0, reset_first=True)
    return out


def _step_s3b(ctx, fx):
    out = {}
    # Negativas de UI sin toma: sin toma, menu y chat.
    for case_id, blocker in (("no_take_keys", ""), ("menu", "menu"), ("chat", "chat")):
        tid = _take_id(ctx, case_id.replace("_", "-")[:12])
        h = ctx.now_h_ms()
        _take_meta(ctx, "S3b", 0, case_id, tid, "rpc", 1, 0.0, h)
        if blocker:
            _cam_set(ctx, tid, "set_ui_blocker", strs={"ui_blocker": blocker})
        cli_jid = _job_id(_try_call(ctx, "client", "take_cli_watch_start", {"take_id": tid},
                                    {"watch_ms": WATCH_MS}))
        _sleep_until(ctx, h + 100.0)
        _stimulus(ctx, "key_press", "S3b", 0, case_id, tid, ctx.now_h_ms(),
                  key=fx["expected_default_key"], sign=1)
        _sleep_until(ctx, h + 300.0)
        _finish_job(ctx, "client", cli_jid)
        out[case_id] = {"take_id": tid, "cli_jid": cli_jid}
    # Toma guardiana previa (terminal del mismo epoch).
    prior = _run_take(ctx, fx, "S3b", 0, "prior_terminal_same_epoch", "prior", mode="rpc",
                      stop_origin="web", stop_ms=3000.0, reset_first=True)
    out["prior_terminal_same_epoch"] = prior
    # Cuatro rechazos con su guardiana unica por caso (T10).
    dir_main = fx["director"]["director_id"]
    dir_other = fx["director"]["other_id"]
    other_uid = fx["director"]["other_engine_uid"]
    specs = (
        ("old_take_same_epoch", "g-old", dir_main, "qa-uid-dir-main", dir_main),
        ("other_epoch", "g-epo", dir_main, "qa-uid-dir-main", dir_main),
        ("other_director_c1", "g-c1", dir_other, other_uid, dir_main),
        ("other_director_c2", "g-c2", dir_other, other_uid, dir_other),
    )
    for case_id, label, reg_dir, reg_uid, payload_sender in specs:
        if case_id in ("other_director_c1", "other_director_c2"):
            tid0 = _take_id(ctx, label + "-d")
            _scene_director(ctx, tid0, reg_dir, reg_uid)
        guard = _run_take(ctx, fx, "S3b", 1, case_id, label, mode="rpc", stop_origin="juego",
                          stop_ms=3600.0, key_at_ms=3000.0, reset_first=True)
        h = ctx.now_h_ms()
        _scn(ctx, {
            "kind": "key_rejection",
            "stage": "S3b",
            "case_id": case_id,
            "take_id": guard["take_id"],
            "guard_take_id": guard["take_id"],
            "reg_engine_uid": reg_uid,
            "sender_engine_uid": "qa-uid-dir-main",
            "payload_sender_id": payload_sender,
            "h_ms": float(h),
            "srv_tick_ms": float(h),
            "cli_tick_ms": float(h),
        })
        _cam_set(ctx, guard["take_id"], "reactivate_cam")
        out[case_id] = guard
    return out


def _step_s3c(ctx, fx):
    out = {}
    out["drop_first_req"] = _run_take(
        ctx, fx, "S3c", 1, "drop_first_req", "drp-req", mode="rpc", stop_origin="juego",
        stop_ms=3600.0, key_at_ms=3000.0, reset_first=True)
    out["drop_first_req"]["arm"] = _arm(ctx, fx, out["drop_first_req"]["take_id"], "rpc",
                                       stop_inject="drop_first_req")
    out["drop_first_ack"] = _run_take(
        ctx, fx, "S3c", 2, "drop_first_ack", "drp-ack", mode="rpc", stop_origin="juego",
        stop_ms=3600.0, key_at_ms=3000.0, reset_first=True)
    out["simul_key_and_web"] = _run_take(
        ctx, fx, "S3c", 3, "simul_key_and_web", "simul", mode="rpc", stop_origin="web",
        stop_ms=3000.0, key_at_ms=3000.0, reset_first=True)
    out["held_go_after_key"] = _run_take(
        ctx, fx, "S3c", 4, "held_go_after_key", "held-go", mode="rpc", stop_origin="juego",
        stop_ms=3600.0, key_at_ms=3000.0, reset_first=True)
    a = _run_take(ctx, fx, "S3c", 5, "stale_notify_take_a", "stale-a", mode="rpc", stop_origin="web",
                  stop_ms=3000.0, reset_first=True)
    b = _run_take(ctx, fx, "S3c", 6, "stale_notify_take_b", "stale-b", mode="rpc", stop_origin="web",
                  stop_ms=3000.0, reset_first=True)
    _cam_set(ctx, b["take_id"], "deliver_stale_msg", strs={"cached_take_id": a["take_id"]})
    out["stale_notify_take_a"] = a
    out["stale_notify_take_b"] = b
    out["ack2"] = _run_take(ctx, fx, "S3c", 7, "ack2", "ack2", mode="rpc", stop_origin="web",
                            stop_ms=3000.0, reset_first=True, post_stop_watch_ms=0.0)
    out["new"] = _run_take(ctx, fx, "S3c", 8, "new", "new", mode="rpc", stop_origin="web",
                           stop_ms=3000.0, reset_first=True)
    _scene_restart_epoch(ctx, _take_id(ctx, "epo"))
    out["epoch_dup_1"] = _run_take(ctx, fx, "S3c", 9, "epoch_dup_1", "epo-1", mode="rpc",
                                   stop_origin="web", stop_ms=3000.0, reset_first=True)
    out["epoch_dup_2"] = _run_take(ctx, fx, "S3c", 10, "epoch_dup_2", "epo-2", mode="rpc",
                                   stop_origin="web", stop_ms=3000.0, reset_first=True)
    out["cut_nokey"] = _run_take(ctx, fx, "S3c", 11, "cut_nokey", "cut-nk", mode="rpc",
                                 stop_origin=None, stop_ms=None, reset_first=True,
                                 cut_after_ms=3000.0, cut_ms=400.0)
    out["cut_before"] = _run_take(ctx, fx, "S3c", 12, "cut_before", "cut-bf", mode="rpc",
                                  stop_origin="juego", stop_ms=3600.0, key_at_ms=1500.0,
                                  reset_first=True, cut_after_ms=1500.0, cut_ms=1900.0)
    out["cut_after"] = _run_take(ctx, fx, "S3c", 13, "cut_after", "cut-af", mode="rpc",
                                 stop_origin="juego", stop_ms=3600.0, key_at_ms=3400.0,
                                 reset_first=True, cut_after_ms=0.0, cut_ms=1900.0)
    return out


def _restart_server(ctx):
    old = ctx.procs.get("server")
    if old is None:
        return None
    log_path = ctx.peer_logs.get("server")
    segment = log_path.read_bytes() if log_path is not None else b""
    ctx.prev_peer_logs.append(segment)
    ctx._append_trace_segments([{"peer": "server", "seg": len(ctx.prev_peer_logs), "pid": old.pid,
                                 "len": len(segment), "sha256": hashlib.sha256(segment).hexdigest()}])
    old.terminate()
    try:
        old.wait(timeout=5)
    except subprocess.TimeoutExpired:
        old.kill()
        old.wait(timeout=5)
    ctx.required_peers = lambda: ("server",)
    try:
        ctx._spawn_peers()
    finally:
        del ctx.required_peers
    return ctx.procs["server"].pid


def _step_s3d(ctx, fx):
    def sim(c):
        return {"pid": _restart_server(c)}

    known = {ev.get("inst") for ev in ctx.bridge.events
             if ev.get("ev") == "hello" and ev.get("http") == 200 and ev.get("peer") == "server"}

    def pred(ev):
        return (ev.get("ev") == "hello" and ev.get("http") == 200 and ev.get("peer") == "server"
                and ev.get("inst") not in known)

    try:
        f03_common.await_operator(ctx, step="S3d_restart_server", action="restart_server",
                                  instructions="Reinicia el proceso servidor DayZ y confirma.",
                                  predicate=pred, timeout_s=300.0, offline_sim=sim)
    except Exception:
        _clear_bridge_failure(ctx)
    _clear_bridge_failure(ctx)
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        if ctx.bridge.registered("server") not in known and ctx.bridge.registered("server") is not None:
            break
        time.sleep(0.05)
    out = {}
    out["procdup_1"] = _run_take(ctx, fx, "S3d", 1, "procdup_1", "proc-1", mode="rpc",
                                 stop_origin="juego", stop_ms=3600.0, key_at_ms=3000.0, reset_first=True)
    out["procdup_2"] = _run_take(ctx, fx, "S3d", 2, "procdup_2", "proc-2", mode="rpc",
                                 stop_origin="web", stop_ms=3000.0, reset_first=True)
    return out


def _run_main(ctx, fx, fault=None):
    ctx.fault = fault
    ctx.mutant_takes = []
    _run_meta(ctx, fx)
    steps = (
        ("S0a", _step_s0a),
        ("S0b", _step_s0b),
        ("S1", _step_s1),
        ("S1sel", _step_s1sel),
        ("S2", _step_s2),
        ("S2c", _step_s2c),
        ("S3a", _step_s3a),
        ("S3b", _step_s3b),
        ("S3c", _step_s3c),
        ("S3d", _step_s3d),
    )
    raw = os.environ.get("DSBX_QA_FASES", "").strip()
    wanted = {p.strip() for p in raw.split(",") if p.strip()} if raw else None
    for name, fn in steps:
        if wanted is not None and name not in wanted:
            continue
        fn(ctx, fx)


def _run_mutant(ctx, fx, name):
    _run_main(ctx, fx, fault=name)
    target = MUTANT_TARGETS.get(name) or set()
    take_id = ""
    arm_status = ""
    for take in getattr(ctx, "mutant_takes", []):
        if (take.get("stage"), int(take.get("rep", 0))) in target:
            take_id = take.get("take_id", "")
            arm_status = take.get("arm").status if take.get("arm") else ""
            break
    ctx.write_injection(mutant=name, kind="qa_fault", target="take_arm",
                        observable_effect={"take_id": take_id, "arm_status": arm_status,
                                           "fault": name})


def _planned_parts(part_arg):
    all_parts = ["run"] + [f"mut-{n}" for n in s_toma_mutants.EXPECTED_MUTANTS]
    if part_arg == "all":
        return all_parts
    if part_arg not in all_parts:
        raise ValueError(f"unknown part {part_arg!r} for {SPIKE_ID}")
    return [part_arg]


FRAME_CLOCK_ENV = "DSBX_FAKE_PEER_FRAME_CLOCK"


def run_part(args, base_dir, argv, part_name):
    if getattr(args, "build", "") == "offline":
        import fake_peer
        fake_peer.favor_timing()
    prev = os.environ.get(FRAME_CLOCK_ENV)
    os.environ[FRAME_CLOCK_ENV] = "1"  # lo heredan los peers falsos (fake_peer.py); en partida no lo lee nadie
    try:
        return _run_part(args, base_dir, argv, part_name)
    finally:
        if prev is None:
            os.environ.pop(FRAME_CLOCK_ENV, None)
        else:
            os.environ[FRAME_CLOCK_ENV] = prev


def _run_part(args, base_dir, argv, part_name):
    fx = _fixture()
    with STomaPartContext(base_dir=base_dir, part_name=part_name, spike_id=SPIKE_ID, args=args,
                          argv=argv) as ctx:
        if ctx.startup_reason is None:
            if part_name == "run":
                _run_main(ctx, fx)
            else:
                _run_mutant(ctx, fx, part_name[len("mut-"):])
        ctx.finalize_manifest()
    part_dir = Path(base_dir) / part_name
    verdict = s_toma_eval.evaluate(part_dir)
    gate_core.write_json(part_dir / "verdict.json", verdict)
    return verdict


def run(args, evidence, argv):
    base_dir = Path(evidence)
    parts = _planned_parts(getattr(args, "part", "all") or "all")
    started = gate_core.utc_now()
    verdicts = [run_part(args, base_dir, argv, part_name) for part_name in parts]
    if not (base_dir / "manifest.json").is_file():
        gate_core.write_json(
            base_dir / "manifest.json",
            gate_core.make_manifest("spike", SPIKE_ID, args, argv, started, gate_core.utc_now()),
        )
    agg = f03_common.aggregate_spike(base_dir, SPIKE_ID)
    return int(agg["exit_code"])
