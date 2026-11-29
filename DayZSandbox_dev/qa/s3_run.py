"""Runner de S3 (brief 2026-11-14-m1-f0.3-s3-brief.md §4, E1-E9).

Las ordenes van por el nucleo (``PartContext`` / ``issue_one``) y el ``bridge.jsonl`` lo escribe el nucleo. Este
runner solo decide el guion, registra en ``scenario.jsonl`` QUE op_ids son cada paso y escribe ``injection.json`` con
efectos tomados de lecturas reales. El evaluador (``s3_eval.py``) decide con las lecturas crudas, no con este fichero.
"""

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import f03_common
import gate_core
import s3_eval
import s3_mutants
import wire

SPIKE_ID = "S3"
PEER = "server"
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
EMOTE_KEYS = ("nod", "shake", "shrug", "clap", "move", "down", "come", "tauntthink")
ENV_BASE = {"hour_n": 10.0, "minute_n": 0.0, "fog": 0.1, "overcast": 0.2, "rain": 0.0}
ENV_MIXED = {"hour_n": 18.0, "minute_n": 45.0, "fog": 0.85, "overcast": 0.9, "rain": 0.5}
ALL_CHECK_TAGS = ("S3-08", "S3-09")


# ------------------------------------------------------------------ contexto de parte
def _resolve_exp_pbo(args):
    pbo = Path(args.pbo).resolve() if getattr(args, "pbo", None) else None
    env = os.environ.get("DSBX_QA_EXP_PBO", "").strip()
    if env:
        cand = Path(env)
    elif pbo is not None:
        if pbo.parent.name.lower() == "addons":
            cand = pbo.parent.parent.parent / "@DayZSandbox_QA_Expansion" / "Addons" / "DayZSandbox_QA_Expansion.pbo"
        else:
            cand = pbo.parent / "DayZSandbox_QA_Expansion.pbo"
    else:
        return None
    if not cand.is_file() or cand.suffix.lower() != ".pbo":
        return None
    if pbo is not None and cand.resolve() == pbo:
        return None
    return cand


class S3PartContext(f03_common.PartContext):
    """PartContext que ademas identifica el segundo PBO (adaptador de Expansion)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.exp_stamp = None
        self.exp_pbo_sha256 = None
        self.exp_detail = ""
        self.prev_peer_logs = []  # trazas de los procesos del servidor anteriores a cada reinicio (S0, S8, S9)
        try:
            self.exp_stamp = s3_eval.compute_exp_stamp_at_commit(self.git_head or "", repo_root=self.repo_root)
        except f03_common.StampSourceUnavailableError:
            self.exp_stamp = None
        if self.build in ("diag", "retail"):
            pbo = _resolve_exp_pbo(self.args)
            if pbo is not None:
                self.exp_pbo_sha256 = f03_common.sha256_file_hex(pbo)
            else:
                # r6 (brief S0, :58 y :124): la ruta del segundo PBO se valida aqui, antes de abrir el contexto. Con
                # startup_reason ya puesto, PartContext.open no espera a los peers (120 s en diag); si el arbol esta sucio
                # open() lo pisa con git_dirty, pero exp_detail sigue marcado y run_part añade artifact_unverified.
                self.exp_detail = "missing_exp_pbo"
                self.startup_reason = "artifact_unverified"

    def open(self):
        super().open()
        if self.startup_reason is None and self.exp_stamp is None:
            self.startup_reason = "stamp_source_unavailable"
        self.finalize_manifest()

    def close(self):
        # _spawn_peers trunca el log del servidor en cada reinicio: se para el servidor actual y se antepone la traza
        # de los procesos anteriores, para que el testigo vea el log entero (el PID de cada uno tiene su wit_start).
        if self.prev_peer_logs:
            proc = self.procs.get(PEER)
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            path = self.peer_logs.get(PEER)
            try:
                # ronda 8: todo en bytes, sin pasar por texto. Cada tramo anterior va tal cual; si no acaba en \n se
                # pone un solo \n detras, fuera del tramo. El tramo en curso va el ultimo, tal cual.
                cur = path.read_bytes() if path is not None else b""
                log = b""
                lines = []
                for seg, chunk in enumerate(self.prev_peer_logs, start=1):
                    offset = len(log)
                    log += chunk
                    lines.append({"peer": PEER, "seg": seg, "offset": offset, "len": len(chunk), "sha256": None})
                    if not chunk.endswith(b"\n"):
                        log += b"\n"
                log += cur
                if path is not None:
                    with path.open("wb") as fh:
                        fh.write(log)
                    for row in lines:
                        row["sha256"] = hashlib.sha256(log[row["offset"]:row["offset"] + row["len"]]).hexdigest()
                    self._append_trace_segments(lines)
            except OSError:
                pass
            self.prev_peer_logs = []
        super().close()

    def _append_trace_segments(self, rows):
        """Anade lineas JSON a samples/peer_trace_segments.jsonl y cierra el fichero en el acto (LF, sin CR)."""
        self.samples_dir.mkdir(parents=True, exist_ok=True)
        data = b"".join((json.dumps(row, sort_keys=True) + "\n").encode("utf-8") for row in rows)
        with (self.samples_dir / "peer_trace_segments.jsonl").open("ab") as fh:
            fh.write(data)

    def finalize_manifest(self):
        manifest = super().finalize_manifest()
        extra = {"exp_pbo_sha256": self.exp_pbo_sha256, "exp_probe_stamp": self.exp_stamp}
        manifest["identity"]["params"].update(extra)
        manifest.setdefault("params", {}).update(extra)
        gate_core.write_json(self.part_dir / "manifest.json", manifest)
        return manifest


# ------------------------------------------------------------------ ayudas de orden
def _fixtures():
    return {
        "actors": gate_core.read_json(FIXTURES_DIR / "s3_actors_preset.json"),
        "marks": gate_core.read_json(FIXTURES_DIR / "s3_marks.json"),
        "emotes": gate_core.read_json(FIXTURES_DIR / "s3_emotes.json"),
        "combat": gate_core.read_json(FIXTURES_DIR / "s3_combat_qa.json"),
    }


def _call(ctx, verb, strs=None, nums=None, ncols=None, scols=None, rows=None, fault=None):
    payload = wire.pack_payload(strs, nums, ncols, scols, rows)
    return f03_common.issue_one(ctx, PEER, verb, payload, qa_fault=fault)


def _observe(ctx):
    return _call(ctx, "act_observe")


def _reset(ctx):
    return _call(ctx, "act_reset")


def _freeze(ctx, on, env=None):
    nums = {"freeze_b": 1.0 if on else 0.0}
    nums.update(env or {})
    return _call(ctx, "act_env_freeze", nums=nums)


def _spec(actor):
    return ";".join(f"{w['slot']}:{w['item']}" for w in actor["wardrobe"])


def _scene(ctx, fx, *, props=2, actors=2, seed=None, cap_mode="normal", fail_slot=None, env=None,
           bad_char=None, bad_spec=None, positions=None, fault=None):
    strs = {"cap_mode": cap_mode}
    nums = {"props_n": float(props)}
    if seed is not None:
        nums["seed_pre_gear_b"] = float(seed)
    if fail_slot:
        strs["fail_slot"] = fail_slot
    nums.update(env or {})
    rows = []
    for pos, actor in enumerate(fx["actors"]["actors"][:actors]):
        x, z = (positions or {}).get(actor["actor_id"], (actor["x_m"], actor["z_m"]))
        rows.append(
            {
                "actor_id": actor["actor_id"],
                "character": bad_char if (pos == 0 and bad_char) else actor["character"],
                "wardrobe_spec": bad_spec if (pos == 0 and bad_spec) else _spec(actor),
                "x_m": float(x),
                "z_m": float(z),
            }
        )
    if rows:
        return _call(ctx, "act_scene_apply", strs, nums, ["x_m", "z_m"],
                     ["actor_id", "character", "wardrobe_spec"], rows, fault=fault)
    return _call(ctx, "act_scene_apply", strs, nums, fault=fault)


def _job_read(ctx, jid, page):
    # cursor en vivo (brief s3 :122, N16): la pagina pedida viaja tambien como cursor_page_n
    return f03_common.issue_one(ctx, PEER, "job_read",
                                wire.pack_payload({"job": jid}, {"page_n": page, "cursor_page_n": page}))


def _wait_terminal(ctx, jid, timeout_s=90.0):
    """Espera el estado terminal leyendo por cursor (brief s3 :122): pagina 0 y, si hay mas, salta a la ultima."""
    deadline = time.monotonic() + timeout_s
    cursor = 0
    while time.monotonic() < deadline:
        out = _job_read(ctx, jid, cursor)
        if out.status == "done":
            pages_n = int(out.payload["num"].get("pages_n", 0))
            if pages_n > cursor + 1:
                cursor = pages_n - 1
                continue
            if out.payload["str"].get("state") in f03_common.TERMINAL_JOB_STATES:
                return out.payload["str"].get("state")
        time.sleep(0.05)
    raise RuntimeError(f"job {jid} did not finish in {timeout_s}s")


def _poll_rows(ctx, jid, pred, timeout_s):
    """Observa el trabajo en vivo con cursor de pagina (N16): avanza ``cursor_page_n`` hasta la ultima pagina."""
    deadline = time.monotonic() + timeout_s
    cursor = 0
    seen = {}
    while time.monotonic() < deadline:
        out = _job_read(ctx, jid, cursor)
        if out.status == "done":
            for row in out.payload["rows"]:
                seen[row["seq_n"]] = row
                if pred(row):
                    return row
            pages_n = int(out.payload["num"].get("pages_n", 0))
            if pages_n > cursor + 1:
                for page in range(cursor + 1, pages_n):
                    nxt = _job_read(ctx, jid, page)
                    if nxt.status == "done":
                        for row in nxt.payload["rows"]:
                            seen[row["seq_n"]] = row
                            if pred(row):
                                return row
                cursor = pages_n - 1
            if out.payload["str"].get("state") in f03_common.TERMINAL_JOB_STATES:
                return None
        time.sleep(0.03)
    return None


def _finish_job(ctx, out):
    """Lee todas las paginas de un trabajo terminal y lo libera. Devuelve (ids de pagina, filas)."""
    paged = f03_common.read_job_pages(ctx, PEER, out.op_id)
    page_ids = [o.op_id for o in paged["outcomes"]]
    _call_free = f03_common.issue_one(ctx, PEER, "job_free", wire.pack_payload({"job": out.op_id}))
    return page_ids, paged["rows"], _call_free


def _started(row):
    return (row["cb_inst_id"] > row["max_cb_inst_at_req_n"] and row["observed_emote_id"] == row["expected_emote_id"]
            and row["anim_cmd_id"] == row["expected_cmd_id"] != 0 and row["start_tick_ms"] >= row["req_tick_ms"] > 0
            and (row["anim_state_n"] != 0 or row["emote_state"] == "en_curso" or row["on_finish_called_b"] == 1))


def _playing(row):
    """Gesto ya ligado y aun en curso (sin OnFinish): el stop de cancel_after_start tiene que llegar aqui."""
    return (_started(row) and row.get("emote_state") == "en_curso"
            and float(row.get("end_tick_ms") or 0.0) == 0.0
            and float(row.get("on_finish_called_b") or 0.0) != 1.0)


def _rec(ctx, tags, row):
    for tag in tags:
        payload = dict(row)
        payload["check"] = tag
        ctx.record_scenario(payload)


def _need(out, what):
    if out.status != "done":
        raise RuntimeError(f"{what}: {out.status}/{out.reason}")
    return out


# ------------------------------------------------------------------ reinicios del servidor (S0, S8, S9)
def _restart_server(ctx, expansion):
    old = ctx.procs.get(PEER)
    if old is None:
        return None
    prof = ctx.profiles[PEER]
    flag = prof / "s3_restart.flag"
    flag.write_text("1", encoding="utf-8")
    try:
        old.wait(timeout=20)  # la extension cierra el peer sin dejar una peticion HTTP a medias
    except subprocess.TimeoutExpired:
        old.terminate()
        old.wait(timeout=5)
    flag.unlink(missing_ok=True)
    (prof / "s3_modset.json").write_text(json.dumps({"expansion": bool(expansion)}), encoding="utf-8")
    # r5: el peer nuevo lo arranca el contrato comun (PartContext._spawn_peers) para que su PID quede registrado
    # como el de un Popen del PartContext. _spawn_peers abre el log del peer en "w": se guarda antes la traza
    # del proceso anterior y S3PartContext.close() la vuelve a anteponer.
    # ronda 8: el tramo se lee en bytes, tal cual, y su sha256 se escribe ya, en su propia linea, antes de que
    # _spawn_peers trunque el log.
    log_path = ctx.peer_logs[PEER]
    segment = log_path.read_bytes()
    ctx.prev_peer_logs.append(segment)
    ctx._append_trace_segments([{"peer": PEER, "seg": len(ctx.prev_peer_logs), "pid": old.pid, "len": len(segment),
                                 "sha256": hashlib.sha256(segment).hexdigest()}])
    ctx.required_peers = lambda: (PEER,)  # solo el servidor: el cliente sigue vivo
    try:
        ctx._spawn_peers()
    finally:
        del ctx.required_peers
    return ctx.procs[PEER].pid


def _server_insts(ctx):
    with ctx.bridge.cv:
        return {ev.get("inst") for ev in ctx.bridge.events
                if ev.get("ev") == "hello" and ev.get("http") == 200 and ev.get("peer") == PEER}


def _restart_step(ctx, step, expansion, instructions):
    known = _server_insts(ctx)

    def pred(ev):
        return (ev.get("ev") == "hello" and ev.get("http") == 200 and ev.get("peer") == PEER
                and ev.get("inst") not in known)

    action = "restart_server_with_expansion" if expansion else "restart_server_without_expansion"
    res = f03_common.await_operator(ctx, step=step, action=action, instructions=instructions, predicate=pred,
                                    timeout_s=300, offline_sim=lambda c: _restart_server(c, expansion))
    if not res.get("ok"):
        raise RuntimeError("operator_timeout")
    # el nuevo inst ya esta registrado: espera a que el puente lo tome como inst vigente del servidor
    deadline = time.monotonic() + 30.0
    while time.monotonic() < deadline:
        if ctx.bridge.registered(PEER) not in known and ctx.bridge.registered(PEER) is not None:
            return
        time.sleep(0.05)
    raise RuntimeError("restart_not_registered")


# ------------------------------------------------------------------ pasos
def step_s0(ctx):
    obs = _need(_observe(ctx), "S0 observe")
    if obs.payload["num"].get("backend_available_b") != 1.0:
        _restart_step(ctx, "S0_ensure_expansion", True,
                      "Reinicia DayZServer cargando Expansion + @DayZSandbox_QA + @DayZSandbox_QA_Expansion")
        obs = _need(_observe(ctx), "S0 observe tras reinicio")
    _need(_reset(ctx), "S0 reset")
    obs = _need(_observe(ctx), "S0 observe inicial")
    _rec(ctx, ("S3-00",), {"kind": "handshake", "phase": "S0_handshake", "observe_op_id": obs.op_id})


def step_s9(ctx):
    _restart_step(ctx, "S9_restore_expansion", True,
                  "Reinicia DayZServer cargando de nuevo Expansion + @DayZSandbox_QA + @DayZSandbox_QA_Expansion")
    _need(_reset(ctx), "S9 reset")
    obs = _need(_observe(ctx), "S9 observe")
    _rec(ctx, ("S3-00",), {"kind": "handshake", "phase": "S9_restore", "observe_op_id": obs.op_id})


def step_s1(ctx, fx, fault=None):
    _need(_freeze(ctx, True, ENV_BASE), "S1 freeze")
    base = _need(_observe(ctx), "S1 baseline")
    rejects = []
    for case, kw, reason in (
        ("unknown_class", {"bad_char": "SurvivorM_NoExiste"}, "unknown_class"),
        ("incompatible_slot", {"bad_spec": "Headgear:HunterPants_Autumn"}, "incompatible_slot"),
    ):
        app = _scene(ctx, fx, props=2, actors=2, env=ENV_MIXED, **kw)
        if app.status != "rejected" or app.reason != reason:
            raise RuntimeError(f"S1 {case}: {app.status}/{app.reason}")
        post = _need(_observe(ctx), "S1 post reject")
        rejects.append((case, app, post))
    partial = _scene(ctx, fx, props=2, actors=2, fail_slot="Feet")
    _need(partial, "S1 partial")
    _need(_reset(ctx), "S1 reset parcial")
    apply1 = _need(_scene(ctx, fx, props=2, actors=2, seed=1, fault=fault), "S1 apply1")
    obs1 = _need(_observe(ctx), "S1 obs1")
    reset = _need(_reset(ctx), "S1 reset")
    apply2 = _need(_scene(ctx, fx, props=2, actors=2, seed=1), "S1 apply2")
    obs2 = _need(_observe(ctx), "S1 obs2")
    _need(_freeze(ctx, False), "S1 unfreeze")
    for case, app, post in rejects:
        _rec(ctx, ("S3-01",), {"kind": "reject", "case": case, "baseline_observe_op_id": base.op_id,
                               "apply_op_id": app.op_id, "observe_op_id": post.op_id})
    _rec(ctx, ("S3-01",), {"kind": "partial", "apply_op_id": partial.op_id})
    _rec(ctx, ("S3-01",), {"kind": "positive", "apply1_op_id": apply1.op_id, "observe1_op_id": obs1.op_id,
                           "reset_op_id": reset.op_id, "apply2_op_id": apply2.op_id,
                           "observe2_op_id": obs2.op_id})
    return {"apply1": apply1.payload["num"], "obs1_rows": obs1.payload["rows"]}


def _behaviour(ctx, actor, mode, *, strs=None, nums=None, wps=None, fault=None, timeout_s=90.0, wait=True):
    s = {"actor_id": actor, "mode": mode}
    s.update(strs or {})
    n = dict(nums or {})
    rows = [{"wp_x_m": float(x), "wp_y_m": 0.0, "wp_z_m": float(z)} for x, z in (wps or [])]
    if rows:
        out = _call(ctx, "act_behaviour_run", s, n, ["wp_x_m", "wp_y_m", "wp_z_m"], [], rows, fault=fault)
    else:
        out = _call(ctx, "act_behaviour_run", s, n, fault=fault)
    _need(out, f"behaviour {mode}")
    if wait:
        _wait_terminal(ctx, out.op_id, timeout_s)
    return out


def _pt(fx, name):
    p = fx["marks"]["points"][name]
    return float(p["x_m"]), float(p["z_m"])


def step_s2_positive(ctx, fx):
    out = _behaviour(ctx, "actor_1", "ONCE", strs={"threat_case": "none"}, wps=[_pt(fx, "once_reachable")],
                     nums={"reach_timeout_ms": 30000.0, "settle_window_ms": 10000.0, "sample_step_ms": 500.0})
    page_ids, _rows, _ = _finish_job(ctx, out)
    _rec(ctx, ("S3-02",), {"kind": "once_reachable", "actor_id": "actor_1", "start_op_id": out.op_id,
                           "page_op_ids": page_ids})


def _tick_of(out):
    return out.payload["num"].get("tick_ms")


def _rest_reads(ctx, min_gap_ms=520.0, timeout_s=15.0):
    """Dos lecturas del mismo actor para acreditar reposo (enmienda 24-nov, punto 3; aclaracion r13).

    La segunda se toma al menos 500 ms (tick) despues de la primera y sin ninguna orden de movimiento entre las
    dos; el evaluador exige ademas que queden a <= 0,25 m. Devuelve la ultima lectura (la ancla).
    """
    first = _need(_observe(ctx), "lectura en reposo 1")
    t1 = _tick_of(first)
    deadline = time.monotonic() + timeout_s
    while True:
        time.sleep(0.6)
        second = _need(_observe(ctx), "lectura en reposo 2")
        t2 = _tick_of(second)
        if t1 is not None and t2 is not None and t2 - t1 >= min_gap_ms:
            return second
        if time.monotonic() > deadline:
            raise RuntimeError("lectura en reposo: los ticks no avanzan 500 ms")


def _place(ctx, fx, **positions):
    """reset + escena con los actores en las posiciones pedidas (el resto, en su preset)."""
    _need(_reset(ctx), "reset previo a la escena")
    _need(_scene(ctx, fx, props=2, actors=2, positions=positions), "escena en posiciones")


def step_s2_negatives(ctx, fx, fault=None):
    # Negativa 1: la marca inalcanzable de la fixture esta en mar abierto (aclaracion del 25-nov); el actor sale de
    # su origen, acreditado con una lectura real posterior a la escena (D5/D6, r8).
    _place(ctx, fx, actor_2=_pt(fx, "once_unreachable_origin"))
    _need(_observe(ctx), "S2 P0 de la marca inalcanzable")
    un = _behaviour(ctx, "actor_2", "ONCE", strs={"threat_case": "none"}, wps=[_pt(fx, "once_unreachable")],
                    nums={"reach_timeout_ms": 15000.0, "sample_step_ms": 500.0}, fault=fault)
    un_pages, un_rows, _ = _finish_job(ctx, un)
    # Negativa 2: el actor vuelve al origen de la amenaza y su stage de combate necesita un ancla en reposo: dos
    # lecturas a >= 500 ms, sin ninguna orden de movimiento entre ellas (r13, r14).
    _place(ctx, fx, actor_2=_pt(fx, "threat_origin"))
    _rest_reads(ctx)
    cb = fx["combat"]
    stage = _need(_call(ctx, "act_combat_stage",
                        {"actor_id": "actor_2", "faction_key": cb["faction_key"],
                         "infected_class": cb["infected_class"]},
                        {"dist_m": float(cb["dist_s2_m"])}), "S2 combat_stage")
    th = _behaviour(ctx, "actor_2", "ONCE", strs={"threat_case": "require_threat"}, wps=[_pt(fx, "threat_mark")],
                    nums={"reach_timeout_ms": 15000.0, "sample_step_ms": 500.0})
    th_pages, _th_rows, _ = _finish_job(ctx, th)
    _need(_reset(ctx), "S2 reset")
    _need(_scene(ctx, fx, props=2, actors=2), "S2 re-apply")
    _rec(ctx, ("S3-06",), {"kind": "unreachable", "actor_id": "actor_2", "start_op_id": un.op_id,
                           "page_op_ids": un_pages})
    _rec(ctx, ("S3-06",), {"kind": "require_threat", "actor_id": "actor_2", "start_op_id": th.op_id,
                           "page_op_ids": th_pages, "stage_op_id": stage.op_id})
    last = un_rows[-1]
    return {"mark_state": last["mark_state"], "dist_mark_m": last["dist_mark_m"]}


def step_s3(ctx, fx):
    # P0 acreditado de HOLD: una lectura real posterior a la ultima escena (la reaplicacion invalida las previas).
    _need(_observe(ctx), "S3 P0 de HOLD")
    hold = _behaviour(ctx, "actor_1", "HOLD", nums={"duration_ms": 10000.0, "sample_step_ms": 500.0})
    hold_pages, _r, _ = _finish_job(ctx, hold)
    loop = _behaviour(ctx, "actor_1", "LOOP", nums={"duration_ms": 60000.0, "sample_step_ms": 500.0},
                      wps=[_pt(fx, "loop_m0"), _pt(fx, "loop_m1")])
    loop_pages, _r, _ = _finish_job(ctx, loop)
    _rec(ctx, ("S3-03",), {"kind": "hold", "actor_id": "actor_1", "start_op_id": hold.op_id,
                           "page_op_ids": hold_pages})
    _rec(ctx, ("S3-03",), {"kind": "loop", "actor_id": "actor_1", "start_op_id": loop.op_id,
                           "page_op_ids": loop_pages})


_EMOTE_NUMS = {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 250.0}


def _emote(ctx, key, case, nums=None, fault=None, actor="actor_1"):
    out = _call(ctx, "act_emote_run", {"actor_id": actor, "emote_key": key, "test_case": case},
                dict(nums if nums is not None else _EMOTE_NUMS), fault=fault)
    return out


def step_s4_positive(ctx, fx, fault=None):
    # r3: el rechazo de un gesto desconocido lo juzga S3-08 (fila ``unknown_emote`` de step_s4_negatives); aqui seria
    # un arranque act_emote_run que ninguna fila nombra y que nadie lee, asi que no se lanza.
    unknown = None
    info = {"clean": True}
    for key in EMOTE_KEYS:
        out = _need(_emote(ctx, key, "normal", fault=(fault if key == "nod" else None)), f"emote {key}")
        _wait_terminal(ctx, out.op_id, 60.0)
        pages, rows, _ = _finish_job(ctx, out)
        _rec(ctx, ("S3-04",), {"kind": "emote", "emote_key": key, "actor_id": "actor_1",
                               "start_op_id": out.op_id, "page_op_ids": pages})
        # p13: move termino en cancelado (o agotado) y dejo el comando sin ligar el siguiente
        # PlayEmote; down/come/tauntthink quedaron pedido->agotado y cancel_after_start sin stop.
        if (not rows or rows[-1].get("emote_state") != "terminado"
                or rows[-1].get("raw_p_canceled_b") != 0):
            info["clean"] = False
        if key == "nod" and rows:
            info["expected_emote_id"] = rows[-1]["expected_emote_id"]
            info["observed_emote_id"] = rows[-1]["observed_emote_id"]
    return unknown, info


def _step_s4(ctx, fx):
    """S4 positivo -> (si el actor quedo sucio) reset+escena -> S4 negativo.

    p13: move:never_finished dejo cmd_mod/callback vivos y S3-08/S3-09 heredaron
    pedido->agotado (stop_no_enq). No se fuerza un stop falso: se aisla el actor.
    """
    _unknown, info = step_s4_positive(ctx, fx)
    if not info.get("clean", True):
        _need(_reset(ctx), "S4 isolation reset")
        _need(_scene(ctx, fx, props=2, actors=2), "S4 isolation scene")
    step_s4_negatives(ctx, fx, ALL_CHECK_TAGS, {})


def _stop_and_read(ctx, out):
    stop = _need(f03_common.issue_one(ctx, PEER, "job_stop", wire.pack_payload({"job": out.op_id})), "job_stop")
    pages, rows, _ = _finish_job(ctx, out)
    return stop, pages, rows


def _post_watch(ctx, key, actor="actor_1"):
    out = _need(_emote(ctx, key, "post_stop_watch",
                       {"post_watch_ms": 3000.0, "sample_step_ms": 250.0}, actor=actor), "post_stop_watch")
    _wait_terminal(ctx, out.op_id, 30.0)
    pages, rows, _ = _finish_job(ctx, out)
    return out, pages, rows


def _try_post_watch(ctx, key, actor="actor_1"):
    """post_stop_watch; si el gesto ya cerro sin cancel, el oraculo juzga (missing/fail), no aborta el runner."""
    out = _emote(ctx, key, "post_stop_watch",
                 {"post_watch_ms": 3000.0, "sample_step_ms": 250.0}, actor=actor)
    if out.status != "done":
        return None
    _wait_terminal(ctx, out.op_id, 30.0)
    pages, rows, _ = _finish_job(ctx, out)
    return out, pages, rows


def _case_row(kind, actor, out, pages, stop=None, post=None):
    row = {"kind": kind, "actor_id": actor, "start_op_id": out.op_id, "page_op_ids": pages}
    if stop is not None:
        row["stop_op_id"] = stop.op_id
    if post is not None:
        row["post_watch_start_op_id"] = post[0].op_id
        row["post_watch_page_op_ids"] = post[1]
    return row


def _self_closed(ctx, out, timeout_s=40.0):
    """Trabajo que la sonda cierra sola en ``done`` (sin job_stop): espera el estado terminal y lo lee (r4).

    never_starts, interrupt_between_samples y stale_callback_isolation no reciben job_stop (brief §2.3 y §4 S4;
    s3_eval.py:2603-2631 exige ``state == "done"``): la sonda retira la peticion, vigila ``post_watch_ms`` desde la
    limpieza y cierra con EndJob(done), como TickEmote / SettleAfterCleanup en DSBX_QA_X_Actor.c.
    """
    _wait_terminal(ctx, out.op_id, timeout_s)
    pages, rows, _ = _finish_job(ctx, out)
    return pages, rows


def step_s4_negatives(ctx, fx, tags, faults, full=True):
    """Gestos negativos de ciclo de vida. ``tags``: checks que reciben las filas (S3-08, S3-09 o ambos)."""
    unknown = None
    if "S3-08" in tags:
        unknown = _emote(ctx, "unknown_test_emote", "normal")
        if unknown.status != "rejected" or unknown.reason != "unknown_emote":
            raise RuntimeError(f"unknown emote: {unknown.status}/{unknown.reason}")
    key = "nod"
    obs = {}
    cancel_after_key = "clap"

    # never_starts: el objeto pesado bloquea las manos; vence start_timeout_ms, la sonda retira la peticion, vigila
    # post_watch_ms desde la limpieza y cierra el trabajo sola en "done". Sin job_stop y sin post_stop_watch: la sonda
    # retira la peticion al cerrar, asi que un post_stop_watch posterior seria rechazado (StartPostStopWatch) y el
    # oraculo vigila con las filas del propio trabajo (s3_eval.py:2603-2617, :3190-3192).
    out = _need(_emote(ctx, key, "never_starts", fault=faults.get("never_starts")), "never_starts")
    pages, rows = _self_closed(ctx, out)
    _rec(ctx, tags, _case_row("never_starts", "actor_1", out, pages))
    obs["never_starts"] = rows[-1]

    # cancel_before_start: manos bloqueadas, el stop llega antes del inicio
    out = _need(_emote(ctx, key, "cancel_before_start", fault=faults.get("cancel_before_start")),
                "cancel_before_start")
    _poll_rows(ctx, out.op_id, lambda r: r["can_play_emote_b"] == 0 and not _started(r) and r["req_tick_ms"] > 0, 10.0)
    stop, pages, rows = _stop_and_read(ctx, out)
    post = _post_watch(ctx, key)
    _rec(ctx, tags, _case_row("cancel_before_start", "actor_1", out, pages, stop, post))

    # cancel_after_start: stop en cuanto hay fila en curso (no esperar a OnFinish ni a un plazo fijo).
    # Si el gesto one-shot ya termino, no se aborta con bad_args: se registra y el oraculo dice missing/fail.
    out = _need(_emote(ctx, cancel_after_key, "cancel_after_start", fault=faults.get("cancel_after_start")),
                "cancel_after_start")
    playing = _poll_rows(ctx, out.op_id, _playing, 10.0)
    if playing is None:
        peek = _job_read(ctx, out.op_id, 0)
        st = peek.payload["str"].get("state") if peek.status == "done" else ""
        if st in f03_common.TERMINAL_JOB_STATES:
            pages, rows, _ = _finish_job(ctx, out)
            _rec(ctx, tags, _case_row("cancel_after_start", "actor_1", out, pages))
            obs["cancel_after_start"] = rows[-1]
        else:
            stop, pages, rows = _stop_and_read(ctx, out)
            post = _try_post_watch(ctx, key)
            _rec(ctx, tags, _case_row("cancel_after_start", "actor_1", out, pages, stop, post))
            obs["cancel_after_start"] = (post[2][-1] if post else rows[-1])
    else:
        stop, pages, rows = _stop_and_read(ctx, out)
        post = _try_post_watch(ctx, key)
        if post is None:
            raise RuntimeError("post_stop_watch: rejected after in-course stop")
        _rec(ctx, tags, _case_row("cancel_after_start", "actor_1", out, pages, stop, post))
        obs["cancel_after_start"] = post[2][-1]

    if full and "S3-08" in tags:
        # interrupt_between_samples: la sonda arranca y cancela entre dos muestras periodicas y cierra sola en "done"
        # (sin job_stop: s3_eval.py:2618-2631); la lectura terminal ya trae la muestra P_2 posterior a la limpieza.
        out = _need(_emote(ctx, key, "interrupt_between_samples",
                           {"start_timeout_ms": 5000.0, "finish_timeout_ms": 15000.0, "sample_step_ms": 500.0},
                           fault=faults.get("interrupt_between_samples")), "interrupt_between_samples")
        pages, rows = _self_closed(ctx, out)
        _rec(ctx, ("S3-08",), _case_row("interrupt_between_samples", "actor_1", out, pages))

        # stale_callback_isolation: un callback previo termina durante la peticion y no se liga a ella; la sonda
        # retira la peticion y cierra sola en "done" (sin job_stop ni post_stop_watch, r3 y r4).
        out = _need(_emote(ctx, key, "stale_callback_isolation", fault=faults.get("stale_callback_isolation")),
                    "stale_callback_isolation")
        pages, rows = _self_closed(ctx, out)
        _rec(ctx, ("S3-08",), _case_row("stale_callback_isolation", "actor_1", out, pages))
        obs["stale"] = rows[-1]
    if unknown is not None:
        ctx.record_scenario({"check": "S3-08", "kind": "unknown_emote", "op_id": unknown.op_id})
    return obs


def step_s5(ctx, fx, fault=None):
    cb = fx["combat"]
    # Ancla en reposo del stage de combate: dos lecturas de actor_2 a >= 500 ms, sin orden de movimiento entre ellas.
    _rest_reads(ctx)
    stage = _need(_call(ctx, "act_combat_stage",
                        {"actor_id": "actor_2", "faction_key": cb["faction_key"],
                         "infected_class": cb["infected_class"]},
                        {"dist_m": float(cb["dist_s5_m"])}), "S5 combat_stage")
    out = _need(_emote(ctx, "nod", "require_combat",
                       {"combat_wait_ms": 5000.0, "start_timeout_ms": 5000.0, "sample_step_ms": 250.0},
                       fault=fault, actor="actor_2"), "require_combat")
    _wait_terminal(ctx, out.op_id, 30.0)
    pages, rows, _ = _finish_job(ctx, out)
    _rec(ctx, ("S3-07",), {"kind": "require_combat", "actor_id": "actor_2", "start_op_id": out.op_id,
                           "page_op_ids": pages, "stage_op_id": stage.op_id})
    # Estados que la sonda puede dejar al cerrar require_combat (s3_eval.py:2569 acepta rechazado/agotado/cancelado):
    # el runner solo describe lo observado; el veredicto es del evaluador, nunca un IndexError aqui.
    closing = [r for r in rows if r["emote_state"] in ("terminado", "rechazado", "agotado", "cancelado")]
    last = (closing or rows)[-1]
    return {"emote_state": last["emote_state"], "raw_p_canceled_b": last["raw_p_canceled_b"]}


ROAM_DURATION_MS = 600000.0
ROAM_WAIT_S = ROAM_DURATION_MS / 1000.0 + 120.0


def step_s6(ctx, fx, fault=None):
    urban, open_c = _pt(fx, "roam_urban_center"), _pt(fx, "roam_open_center")
    _need(_reset(ctx), "S6 reset")
    _need(_scene(ctx, fx, props=2, actors=2, positions={"actor_1": urban, "actor_2": open_c}), "S6 scene")
    # P0 de cada ROAM: lectura real posterior a la escena (D5/D6; el centro se contrasta con la fixture).
    _need(_observe(ctx), "S6 P0")
    nums = {"radius_m": 15.0, "duration_ms": ROAM_DURATION_MS, "sample_step_ms": 5000.0}
    a = _behaviour(ctx, "actor_1", "ROAM", nums=nums, fault=fault, wait=False)
    b = _behaviour(ctx, "actor_2", "ROAM", nums=nums, wait=False)
    # El ROAM dura 10 min reales (S3-05: dtsum_ms >= 600000): la espera cubre la duracion mas un margen (partida 3 del
    # 29-nov: 120 s cortaban el job vivo en S6).
    _wait_terminal(ctx, a.op_id, ROAM_WAIT_S)
    _wait_terminal(ctx, b.op_id, ROAM_WAIT_S)
    a_pages, a_rows, _ = _finish_job(ctx, a)
    b_pages, _b_rows, _ = _finish_job(ctx, b)
    _rec(ctx, ("S3-05",), {"kind": "roam_urban", "actor_id": "actor_1", "start_op_id": a.op_id,
                           "page_op_ids": a_pages})
    _rec(ctx, ("S3-05",), {"kind": "roam_open", "actor_id": "actor_2", "start_op_id": b.op_id,
                           "page_op_ids": b_pages})
    last = a_rows[-1]
    return {"max_dist_tick_m": max(r["dist_center_m"] for r in a_rows), "out_of_radius_ticks_n":
            last["out_of_radius_ticks_n"], "path_len_m": last["path_len_m"], "dest_reached_n":
            last["dest_reached_n"]}


def step_s7(ctx, fx, fault=None):
    _need(_reset(ctx), "S7 reset")
    _need(_freeze(ctx, True, ENV_BASE), "S7 freeze")
    _need(_observe(ctx), "S7 obs previa")
    time.sleep(0.5)
    base = _need(_observe(ctx), "S7 baseline")
    app = _scene(ctx, fx, props=2, actors=2, env=ENV_MIXED, cap_mode="drop_after_validate", fault=fault)
    if app.status != "rejected" or app.reason != "expansion_unavailable":
        raise RuntimeError(f"S7 apply: {app.status}/{app.reason}")
    post = _need(_observe(ctx), "S7 post")
    _need(_freeze(ctx, False), "S7 unfreeze")
    _rec(ctx, ("S3-12",), {"kind": "capability_lost", "baseline_observe_op_id": base.op_id,
                           "apply_op_id": app.op_id, "post_observe_op_id": post.op_id})
    n = post.payload["num"]
    return {"last_op_spawned_props_ever_n": n.get("last_op_spawned_props_ever_n"),
            "last_op_deleted_objects_ever_n": n.get("last_op_deleted_objects_ever_n"),
            "last_op_env_writes_ever_n": n.get("last_op_env_writes_ever_n")}


def step_s8(ctx, fx, with_s3_11=True):
    _restart_step(ctx, "S8_restart_no_expansion", False,
                  "Reinicia DayZServer cargando solo @DayZSandbox_QA (sin Expansion ni @DayZSandbox_QA_Expansion)")
    obs = _need(_observe(ctx), "S8 observe")
    props = _need(_scene(ctx, fx, props=2, actors=0), "S8 props")
    post_props = _need(_observe(ctx), "S8 observe tras props")
    _need(_reset(ctx), "S8 reset")
    _need(_freeze(ctx, True, ENV_BASE), "S8 freeze")
    base = _need(_observe(ctx), "S8 baseline")
    app = _scene(ctx, fx, props=2, actors=2, env=ENV_MIXED)
    if app.status != "rejected" or app.reason != "expansion_unavailable":
        raise RuntimeError(f"S8 apply: {app.status}/{app.reason}")
    post = _need(_observe(ctx), "S8 post")
    _need(_freeze(ctx, False), "S8 unfreeze")
    if with_s3_11:
        _rec(ctx, ("S3-11",), {"kind": "observe_no_expansion", "observe_op_id": obs.op_id})
        _rec(ctx, ("S3-11",), {"kind": "apply_props_only", "apply_op_id": props.op_id,
                               "observe_op_id": post_props.op_id})
    _rec(ctx, ("S3-12",), {"kind": "no_expansion", "baseline_observe_op_id": base.op_id,
                           "apply_op_id": app.op_id, "post_observe_op_id": post.op_id})


# ------------------------------------------------------------------ partes
def _fases_wanted():
    raw = os.environ.get("DSBX_QA_FASES", "").strip()
    if not raw:
        return None
    return [p.strip() for p in raw.split(",") if p.strip()]


def _run_main(ctx, fx):
    wanted = _fases_wanted()
    steps = (
        ("S0", lambda: step_s0(ctx)),
        ("S1", lambda: step_s1(ctx, fx)),
        ("S2", lambda: (step_s2_positive(ctx, fx), step_s2_negatives(ctx, fx))),
        ("S3", lambda: step_s3(ctx, fx)),
        ("S4", lambda: _step_s4(ctx, fx)),
        ("S5", lambda: step_s5(ctx, fx)),
        ("S6", lambda: step_s6(ctx, fx)),
        ("S7", lambda: step_s7(ctx, fx)),
        ("S8", lambda: step_s8(ctx, fx)),
        ("S9", lambda: step_s9(ctx)),
    )
    names = {name for name, _fn in steps}
    if wanted is not None:
        unknown = [name for name in wanted if name not in names]
        if unknown:
            raise ValueError("DSBX_QA_FASES desconocidas: " + ",".join(unknown))
    for name, fn in steps:
        if wanted is not None and name not in wanted:
            continue
        fn()


def _setup_scene(ctx, fx):
    _need(_scene(ctx, fx, props=2, actors=2), "setup scene")


def _run_mutant(ctx, fx, name):
    step_s0(ctx)
    effect = {}
    target = ""
    if name == "roam_out_of_radius" or name == "roam_stand_still":
        effect = step_s6(ctx, fx, fault="roam_ignore_radius" if name == "roam_out_of_radius" else "roam_stand_still")
        target = "S6:act_behaviour_run"
    elif name == "fsm_is_final_as_reached":
        _setup_scene(ctx, fx)
        effect = step_s2_negatives(ctx, fx, fault="fsm_is_final_as_reached")
        target = "S2:act_behaviour_run"
    elif name == "wrong_emote_cmd":
        _setup_scene(ctx, fx)
        _unk, effect = step_s4_positive(ctx, fx, fault="wrong_emote_played")
        target = "S4:act_emote_run"
    elif name == "stale_callback_contamination":
        _setup_scene(ctx, fx)
        obs = step_s4_negatives(ctx, fx, ("S3-08",), {"stale_callback_isolation": "accept_stale_cb"})
        effect = {k: obs["stale"][k] for k in ("cb_inst_id", "max_cb_inst_at_req_n", "emote_state")}
        target = "S4:act_emote_run"
    elif name == "canceled_emote_as_done":
        _setup_scene(ctx, fx)
        obs = step_s4_negatives(ctx, fx, ("S3-08",), {"cancel_after_start": "canceled_as_done"})
        effect = {k: obs["cancel_after_start"][k] for k in ("raw_p_canceled_b", "emote_state")}
        target = "S4:act_emote_run"
    elif name == "late_emote_after_timeout":
        _setup_scene(ctx, fx)
        obs = step_s4_negatives(ctx, fx, ("S3-09",), {"never_starts": "no_clear_on_timeout"}, full=False)
        effect = {k: obs["never_starts"][k] for k in ("exp_pending_id", "post_cleanup_cb_count_n")}
        target = "S4:act_emote_run"
    elif name == "no_clear_on_stop_after_start":
        _setup_scene(ctx, fx)
        obs = step_s4_negatives(ctx, fx, ("S3-09",), {"cancel_after_start": "no_clear_after_start"}, full=False)
        effect = {"exp_pending_id": obs["cancel_after_start"]["exp_pending_id"],
                  "cleanup_tick_ms_gt_0": 1 if obs["cancel_after_start"]["cleanup_tick_ms"] > 0 else 0}
        target = "S4:act_emote_run"
    elif name == "combat_emote_as_done":
        _setup_scene(ctx, fx)
        effect = step_s5(ctx, fx, fault="combat_emote_as_done")
        target = "S5:act_emote_run"
    elif name == "extra_default_gear":
        info = step_s1(ctx, fx, fault="extra_default_gear")
        extra = [f"{r['slot_name']}:{r['item_class']}" for r in info["obs1_rows"]
                 if r["slot_name"] == "Armband"]
        effect = {"pre_gear_seeded_n": info["apply1"]["pre_gear_seeded_n"],
                  "pre_gear_cleared_n": info["apply1"]["pre_gear_cleared_n"],
                  "extra_item": extra[0] if extra else ""}
        target = "S1:act_scene_apply"
    elif name == "props_before_actor_check":
        effect = step_s7(ctx, fx, fault="props_before_actor_check")
        step_s8(ctx, fx, with_s3_11=False)
        target = "S7:act_scene_apply"
    else:
        raise ValueError(name)
    _need(_freeze(ctx, False), "mutant unfreeze")
    _need(_reset(ctx), "mutant reset")
    step_s9(ctx)
    ctx.write_injection(mutant=name, kind="qa_fault", target=target, observable_effect=effect)


def _planned_parts(part_arg):
    all_parts = ["run"] + [f"mut-{n}" for n in s3_mutants.EXPECTED_MUTANTS]
    if part_arg == "all":
        return all_parts
    if part_arg not in all_parts:
        raise ValueError(f"unknown part {part_arg!r} for {SPIKE_ID}")
    return [part_arg]


def run_part(args, base_dir, argv, part_name):
    fx = _fixtures()
    with S3PartContext(base_dir=base_dir, part_name=part_name, spike_id=SPIKE_ID, args=args, argv=argv) as ctx:
        if ctx.startup_reason is None:
            if part_name == "run":
                _run_main(ctx, fx)
            else:
                _run_mutant(ctx, fx, part_name[len("mut-"):])
        reason, detail = ctx.startup_reason, ctx.exp_detail
        ctx.finalize_manifest()
    part_dir = Path(base_dir) / part_name
    if detail == "missing_exp_pbo":
        # artifact_unverified va siempre entre los motivos, tambien con el arbol sucio (git_dirty detras).
        reasons = ["artifact_unverified"]
        if reason not in (None, "artifact_unverified"):
            reasons.append(reason)
        verdict = gate_core.make_verdict(SPIKE_ID, 2, reasons=reasons)
        verdict["detail"] = detail
    else:
        verdict = s3_eval.evaluate(part_dir)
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
    if verdicts and all(v.get("detail") == "missing_exp_pbo" for v in verdicts):
        # r6: sin segundo PBO valido no hay nada que agregar (con --part, aggregate_spike daria missing_part de los
        # mutantes que no se corrieron y taparia el motivo): la raiz lleva el del runner, exit 2.
        root = gate_core.make_verdict(SPIKE_ID, 2, reasons=list(verdicts[0].get("reasons") or []))
        root["detail"] = "missing_exp_pbo"
        gate_core.write_json(base_dir / "verdict.json", root)
        return 2
    part_arg = getattr(args, "part", "all") or "all"
    if part_arg != "all":
        # --part run (o un mutante): no agregar las doce partes; aggregate_spike daria missing_part.
        root = verdicts[0]
        gate_core.write_json(base_dir / "verdict.json", root)
        return int(root.get("exit_code", 2))
    agg = f03_common.aggregate_spike(base_dir, SPIKE_ID)
    return int(agg["exit_code"])
