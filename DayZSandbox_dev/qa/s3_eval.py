"""Evaluador puro y ciego del spike S3 (brief 2026-11-14-m1-f0.3-s3-brief.md §5).

Decide solo con ``<parte>/samples/`` y con los campos permitidos del manifiesto
(``schema``, ``id``, ``kind``, ``build``, ``both``, ``params``, ``identity``).
No abre otros ficheros de la parte ni mira su nombre de carpeta.

ESQUEMA DE LAS EVIDENCIAS QUE ESTE EVALUADOR ACEPTA
===================================================

Todas las filas son observaciones crudas del motor. Los identificadores de
orden (``*_op_id``) son los opacos que el puente registra; el evaluador los usa
solo para resolver el payload de ``samples/bridge.jsonl`` y no interpreta su
texto. Una fila de ``samples/scenario.jsonl`` sin las columnas crudas que exige
su comprobacion deja esa comprobacion en ``missing`` (nunca en ``pass``).

``samples/scenario.jsonl`` (una fila JSON por linea)
----------------------------------------------------

Campos comunes: ``check`` (``S3-00``..``S3-12``) y ``kind``.

* S3-00: ``kind="handshake"``, ``phase`` (``S0_handshake``|``S9_restore``),
  ``observe_op_id``. Se exige al menos una fila; cada una debe acreditar el
  adaptador cargado y registrado en orden.
* S3-01: ``kind="positive"`` con ``apply1_op_id``, ``observe1_op_id``,
  ``reset_op_id``, ``apply2_op_id`` y ``observe2_op_id``; ``kind="reject"``
  con ``case`` (``unknown_class``|``incompatible_slot``),
  ``baseline_observe_op_id``, ``apply_op_id`` y ``observe_op_id``;
  ``kind="partial"`` con ``apply_op_id``.
* S3-02: ``kind="once_reachable"`` con ``actor_id``, ``start_op_id`` y
  ``page_op_ids`` (todas las paginas de ``job_read`` del trabajo, en orden).
* S3-03: ``kind="hold"`` o ``kind="loop"`` con ``actor_id``, ``start_op_id``
  y ``page_op_ids``.
* S3-04: una fila por gesto, ``kind="emote"`` con ``emote_key``, ``actor_id``,
  ``start_op_id`` y ``page_op_ids``.
* S3-05: ``kind="roam_urban"`` y ``kind="roam_open"`` con ``actor_id``,
  ``start_op_id`` y ``page_op_ids``.
* S3-06: ``kind="unreachable"`` y ``kind="require_threat"`` con ``actor_id``,
  ``start_op_id`` y ``page_op_ids``.
* S3-07: ``kind="require_combat"`` con ``actor_id``, ``start_op_id`` y
  ``page_op_ids``.
* S3-08: ``kind="unknown_emote"`` con ``op_id``; y
  ``kind="cancel_before_start"``, ``"cancel_after_start"``,
  ``"interrupt_between_samples"``, ``"never_starts"`` o
  ``"stale_callback_isolation"`` con ``actor_id``, ``start_op_id``,
  ``page_op_ids``, ``stop_op_id``, ``post_watch_start_op_id`` y
  ``post_watch_page_op_ids`` (estos dos ultimos pueden faltar solo en
  ``interrupt_between_samples`` y ``stale_callback_isolation``;
  ``never_starts`` no lleva ``stop_op_id``: cierra en ``done``).
* S3-09: repite ``kind="never_starts"``, ``"cancel_before_start"`` o
  ``"cancel_after_start"`` con los mismos op ids que S3-08 (la union se hace
  por ``req_seq_n``; las filas retenidas del trabajo detenido y las del
  trabajo de seguimiento posterior se concatenan y se ordenan por
  ``(tick_ms, req_seq_n, seq_n)``).
* S3-10: no necesita filas; se decide con las fixtures del oraculo.
* S3-11: ``kind="observe_no_expansion"`` con ``observe_op_id``; y
  ``kind="apply_props_only"`` con ``apply_op_id`` y ``observe_op_id``.
* S3-12: ``kind="capability_lost"`` y ``kind="no_expansion"`` con
  ``baseline_observe_op_id``, ``apply_op_id`` y ``post_observe_op_id``.

``samples/bridge.jsonl``
------------------------

Se usan los eventos ``enq`` (con ``op_id``, ``peer``, ``verb`` y ``args`` sin
la clave reservada del inyector), ``hello`` (200), ``result`` (200, con
``result.read`` que lleva ``has=["payload"]`` y el payload de 9 miembros) y
``lost``/``expire`` para separar fallos tecnicos de fallos de criterio.

Columnas crudas de ``act_behaviour_run`` (``job_read``; 27 numericas y 3 de
texto, ``page_size = 4``). Unidades y origen:
``seq_n``, ``frame``, ``tick_ms`` (``g_Game.GetTickTime()*1000.0``),
``dtsum_ms`` (``Σtimeslice`` del trabajo), ``x_m``/``y_m``/``z_m``
(posicion del actor), ``wp_x_m``/``wp_y_m``/``wp_z_m`` (marca vigente),
``dist_center_m``, ``max_dist_tick_m``, ``dist_mark_m``, ``settle_dtsum_ms``,
``settle_max_drift_m``, ``path_len_m``, ``dest_reached_n``,
``legs_completed_n``, ``buildings_near_n``, ``ticks_checked_n``,
``out_of_radius_ticks_n``, ``actor_fighting_b``, ``actor_raised_b``,
``actor_health``, ``inf_health``, ``inf_chase_disp_m``, ``combat_obs_tick_ms``;
texto: ``mark_state`` (``en_ruta``|``en_marca``|``no_alcanzada``|``agotado``),
``faction_class`` e ``infected_id``.

Columnas crudas de ``act_emote_run`` (``job_read``; 35 numericas y 6 de texto,
``page_size = 4``). Unidades y origen: ``seq_n``, ``periodic_seq_n``,
``frame``, ``tick_ms``, ``dtsum_ms``, ``req_seq_n``, ``cb_inst_id``
(instancia de ``EmoteCB``), ``max_cb_inst_at_req_n``, ``expected_emote_id``
(``ID_EMOTE_*`` de la fixture), ``observed_emote_id`` (el que llega en
``DsbxOnBound``), ``expected_cmd_id`` (``CMD_GESTUREMOD_*``), ``anim_cmd_id``,
``anim_state_n`` (``STATE_NONE``=0, ``STATE_LOOP_IN``=1, ``STATE_LOOP_LOOP``=2,
``STATE_NORMAL``=7), ``on_finish_called_b``, ``raw_p_canceled_b`` (literal de
``OnFinish(bool pCanceled)``; ``-1`` antes del callback),
``cancel_requested_b``, ``stance_idx``, ``hands_empty_b``,
``can_play_emote_b``, ``em_is_playing_b``, ``em_cb_present_b``,
``exp_pending_id`` (lectura directa del almacenamiento de ``eAIBase``),
``post_cleanup_cb_count_n``, ``foreign_cb_events_n``, ``req_tick_ms``,
``start_tick_ms``, ``cancel_req_tick_ms``, ``end_tick_ms``,
``cleanup_tick_ms``, ``actor_fighting_b``, ``actor_raised_b``,
``actor_health``, ``inf_health``, ``inf_chase_disp_m``,
``combat_obs_tick_ms``; texto: ``emote_key``, ``row_kind``
(``periodic``|``event``), ``emote_state`` (``pedido``|``en_curso``|
``terminado``|``cancelado``|``rechazado``|``agotado``),
``observed_end_cause`` (``cb_normal``|``cb_canceled``|``observer_missing``),
``infected_id`` y ``faction_class``.

Payloads instantaneos (``read`` de la orden)
--------------------------------------------

``act_observe``: ``sk`` = ``core_ver``, ``adapter_ver``, ``backend_class``,
``last_op_id``, ``last_op_status``, ``last_op_reason``; ``nk`` =
``core_loaded_b``, ``backend_available_b``, ``core_start_tick_ms``,
``adapter_reg_tick_ms``, ``weather_frozen_b``, ``world_props_n``,
``world_actors_n``, ``hour_n``, ``minute_n``, ``fog``, ``overcast``, ``rain``,
``last_op_validate_tick_ms``, ``last_op_cap_drop_tick_ms``,
``last_op_revalidate_tick_ms``, ``last_op_first_effect_tick_ms``,
``last_op_reject_tick_ms``, ``last_op_spawned_props_ever_n``,
``last_op_spawned_actors_ever_n``, ``last_op_deleted_objects_ever_n``,
``last_op_env_writes_ever_n``, ``total_mutations_seq_n``, ``tick_ms``,
``frame``; ``scol`` = ``actor_id``, ``real_class``, ``slot_name``,
``item_class``; ``ncol`` = ``x_m``, ``y_m``, ``z_m``, ``health_01`` (una fila
por prenda de cada actor vivo).

``act_scene_apply``: ``sk`` = ``apply_state``, ``failed_item``; ``nk`` =
``backend_available_b``, ``created_props_n``, ``created_actors_n``,
``pre_gear_seeded_n``, ``pre_sweep_total_n``, ``pre_gear_cleared_n``,
``tick_ms``, ``frame``.

``act_reset``: ``nk`` = ``deleted_actors_n``, ``deleted_props_n``,
``deleted_infected_n``, ``tick_ms``, ``frame``.

``act_combat_stage``: ``sk`` = ``infected_id``, ``faction_class``; ``nk`` =
``init_dist_m``, ``actor_health_init``, ``inf_health_init``, ``inf_x0_m``,
``inf_z0_m``, ``tick_ms``, ``frame``.

``act_env_freeze``: ``nk`` = ``weather_frozen_b``, ``hour_n``, ``minute_n``,
``fog``, ``overcast``, ``rain``, ``tick_ms``, ``frame``.

MANIFIESTO
----------

``identity.params`` debe traer ``wire_cap``, ``exp_probe_stamp`` (16 hex del
adaptador en ``git_head``) y ``exp_pbo_sha256`` (``None`` solo en ``offline``).
El sello del nucleo se recalcula desde ``git_head``; nunca se acepta el del
arbol de trabajo. Toda medida en ``[T - 1e-5, T + 1e-5]`` para
``T in {0.5, 1.5, 15.0}`` m se declara ``missing`` (incertidumbre de
serializacion de ``float``).

REGLAS DE ACREDITACION (r8, D5/D6)
----------------------------------

* ``P0``/``P_settle`` se acreditan de una lectura real: ``P0`` es la ultima
  ``act_observe`` ``done`` del mismo peer, instancia y actor anterior al
  arranque del trabajo (orden del fichero de bridge). Un ``act_reset``, una
  ``act_scene_apply`` ``done`` o un ``act_behaviour_run`` aceptado sobre el
  mismo actor entre la lectura y el trabajo la invalidan. El eco de lo
  pedido en ``act_scene_apply`` nunca es una lectura.
* D6: las marcas en llano de la fixture (ONCE, LOOP, HOLD y los centros de
  ROAM) estan a la altura de la ``y`` de su ``P0`` acreditado, asi que la
  llegada se mide en 3D contra ``(x_M, y_P0, z_M)``. La marca de amenaza
  de la fixture tambien esta en llano, a 20 m del origen y a ras de suelo,
  asi que usa la misma referencia; una marca elevada futura exigiria una
  ``y`` medida en la fixture. El radio de ROAM sigue siendo 3D desde
  ``P0``.
* La marca inalcanzable de la fixture ya no esta en llano: es un punto en
  mar abierto (aclaracion del 25-nov). No tiene altura de tierra que tomar
  de su ``P0``, que queda a 400 m, asi que en ``S3-06`` su distancia se
  mide en el plano (x, z), como la midio la sonda v10 en XZ. La Negativa 1
  se apoya solo en ``reach_timeout_ms``: sin ``en_marca`` dentro del plazo
  y lejos de la marca al cerrar, sin acreditar que el buscador de caminos
  declare el punto imposible.
* D5: el asentamiento tiene un unico origen acreditado por
  ``settle_dtsum_ms``: ``L`` (ultima muestra fuera) y ``F`` (primera
  dentro) son consecutivas con hueco ``<= sample_step_ms`` validado mas
  un frame, y todas las declaraciones tienen que implicar el mismo
  origen; si no, es ``missing``, nunca ``pass``. La posicion de
  ``P_settle`` no esta fijada por las muestras (r10-1): solo se declara
  ``fail`` si ninguna posicion compatible (a 1,5 m de la marca y
  alcanzable a la velocidad que admiten las muestras en el instante
  del origen) cumple la deriva, y ``pass`` solo si cumplen todas; en
  el resto, ``missing/settle_anchor_ambiguous``.
"""

import math
import subprocess
from pathlib import Path

import f03_common
import gate_core
import wire

SPIKE_ID = "S3"
CHECK_IDS = tuple(f"S3-{i:02d}" for i in range(0, 13))
EXP_PROBE_REL = "DayZSandbox_dev/qa/probe/DayZSandbox_QA_Expansion"
EXP_STAMP_REL = "scripts/5_Mission/DSBX_QA_Exp_Stamp.c"
BOUNDARY_M = (0.5, 1.5, 15.0)
BOUNDARY_EPS_M = 1e-5
DRAIN_MAX_MS = 1000.0
QUIET_MIN_MS = 3000.0
COMBAT_RECENT_MS = 1000.0
CHASE_ADVANCE_M = 0.25
APPROVED_EMOTES = {
    "nod": (58, 1109),
    "shake": (59, 1110),
    "shrug": (60, 1111),
    "clap": (39, 1101),
    "move": (52, 1103),
    "down": (53, 1104),
    "come": (54, 1105),
    "tauntthink": (51, 1108),
}
ALLOWED_MODES = frozenset({"HOLD", "ONCE", "LOOP", "ROAM"})
EXPANSION_MARKERS = ("eAI_", "eAIWaypointBehavior", "eAIWaypointBehavior.ROAMING", "ROAMING_LOCAL")


def _chk(cid: str, status: str, detail: str = "") -> dict:
    return {"detail": detail, "id": cid, "status": status}


def _pass(cid: str) -> dict:
    return _chk(cid, "pass", "ok")


def _miss(cid: str, detail: str) -> dict:
    return _chk(cid, "missing", detail)


def _fail(cid: str, detail: str) -> dict:
    return _chk(cid, "fail", detail)


def _num(obj, key):
    if not isinstance(obj, dict):
        return None
    val = obj.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return None
    val = float(val)
    if not math.isfinite(val):
        return None
    return val


def _text(obj, key):
    if not isinstance(obj, dict):
        return None
    val = obj.get(key)
    return val if isinstance(val, str) else None


def _boundary(value) -> bool:
    if value is None:
        return False
    return any(abs(value - t) <= BOUNDARY_EPS_M for t in BOUNDARY_M)


def _dist(x1, z1, x2, z2):
    return math.hypot(x2 - x1, z2 - z1)


def _dist3(x1, y1, z1, x2, y2, z2):
    # Brief:88: vector.Distance es 3D.
    return math.sqrt((x2 - x1) ** 2 + (y2 - y1) ** 2 + (z2 - z1) ** 2)


def _pos3(row):
    return _num(row, "x_m"), _num(row, "y_m"), _num(row, "z_m")


def _en_banda_cuantica_encima(valor, umbral):
    return valor is not None and umbral <= valor < umbral + QUANT_POS_TOL_M


def _en_banda_cuantica_debajo(valor, umbral):
    return valor is not None and umbral - QUANT_POS_TOL_M <= valor < umbral


def _mark3(row):
    return _num(row, "wp_x_m"), _num(row, "wp_y_m"), _num(row, "wp_z_m")


MAX_DIST_EPS_M = 0.05
QUANT_POS_TOL_M = 2e-3
RING_TOL_M = 1e-3
CENTER_TOL_M = 1.0
SETTLE_ORIGIN_TOL_MS = 1.0
FRAME_MS = 300.0
MARK_TOL_M = 1e-3
COMBAT_DIST_TOL_M = 0.25


def _xz_close(x1, z1, x2, z2, tol=MARK_TOL_M):
    return abs(x1 - x2) <= tol and abs(z1 - z2) <= tol


def _has_negative_dtsum(rows):
    """r10-7 (brief:166): dtsum_ms es la Σtimeslice de un trabajo y no
    puede ser negativa en ninguna fila."""
    for row in rows or []:
        val = _num(row, "dtsum_ms")
        if val is not None and val < 0.0:
            return True
    return False


# r18 (brief:153,156): pasos de operador de await_operator y checks que
# alimenta cada uno (S8 -> S3-11 y S3-12, brief:175-176; S9 -> el
# S9_restore de S3-00, brief:164). Una fila sin check ni kind solo se
# admite si ev, step y el conjunto exacto de claves son los que escribe
# await_operator (f03_common.py:1207,1209, mas t_ms de :705-709).
OPERATOR_STEP_CHECKS = {
    "S8_restart_no_expansion": ("S3-11", "S3-12"),
    "S9_restore_expansion": ("S3-00",),
}
OPERATOR_ROW_KEYS = frozenset({"action", "ev", "mode", "step", "t_ms"})


def _operator_step(row):
    if not isinstance(row, dict):
        return None
    if row.get("ev") not in ("operator_done", "operator_timeout"):
        return None
    step = row.get("step")
    if step not in OPERATOR_STEP_CHECKS:
        return None
    if not set(row) <= OPERATOR_ROW_KEYS:
        return None
    return step


# Pares (check, kind) que los checks consumen de verdad (r10-3): solo los
# start_op_id de estas filas eximen de job_unread; cualquier otra fila de
# escenario da missing/unknown_scenario_row.
KNOWN_SCENARIO_PAIRS = frozenset({
    ("S3-00", "handshake"),
    ("S3-01", "positive"), ("S3-01", "reject"), ("S3-01", "partial"),
    ("S3-02", "once_reachable"),
    ("S3-03", "hold"), ("S3-03", "loop"),
    ("S3-04", "emote"),
    ("S3-05", "roam_urban"), ("S3-05", "roam_open"),
    ("S3-06", "unreachable"), ("S3-06", "require_threat"),
    ("S3-07", "require_combat"),
    ("S3-08", "unknown_emote"), ("S3-08", "cancel_before_start"),
    ("S3-08", "cancel_after_start"), ("S3-08", "interrupt_between_samples"),
    ("S3-08", "never_starts"), ("S3-08", "stale_callback_isolation"),
    ("S3-09", "never_starts"), ("S3-09", "cancel_before_start"),
    ("S3-09", "cancel_after_start"),
    ("S3-11", "observe_no_expansion"), ("S3-11", "apply_props_only"),
    ("S3-12", "capability_lost"), ("S3-12", "no_expansion"),
})


def _cb_scan(requests_rows):
    """r11-5 (brief:69,71; E9): una sola historia del contador de EmoteCB.

    ``requests_rows`` son las filas de cada peticion, ya particionadas
    por (peer, inst) y en orden de enq. Devuelve ``(indice, clase)`` de
    la primera peticion que rompe la historia: el max es constante y
    >= 0 dentro de la peticion, no decrece entre peticiones y es >=
    que todo cb visto antes; los cb vinculados crecen estrictamente.
    Un max ausente es ``missing``, no se salta la peticion.

    r12-3 (brief:71): el contraste de cada peticion usa solo sus filas
    acreditadas, desde el tick en que se pide el gesto. Una muestra
    periodica anterior a la peticion (sin ``req_seq_n`` ni
    ``req_tick_ms``, o con su ``tick_ms`` antes de pedirla) no lleva el
    max de esa peticion y no puede romper su constancia; el control
    global entre peticiones se conserva sobre las acreditadas."""
    seen_cb = None
    prev_linked_max = None
    prev_max = None
    for pos, given in enumerate(requests_rows):
        rows = []
        for r in given:
            req_seq = _num(r, "req_seq_n")
            req_tick = _num(r, "req_tick_ms")
            tick = _num(r, "tick_ms")
            if req_seq is None or req_tick is None or tick is None:
                continue
            if req_seq > 0.0 and req_tick > 0.0 and tick >= req_tick:
                rows.append(r)
        if not rows:
            return pos, "missing"
        maxs = [_num(r, "max_cb_inst_at_req_n") for r in rows]
        if any(m is None for m in maxs):
            return pos, "missing"
        if len(set(maxs)) != 1 or maxs[0] < 0.0:
            return pos, "fail"
        req_max = maxs[0]
        if prev_max is not None and req_max < prev_max:
            return pos, "fail"
        if seen_cb is not None and req_max < seen_cb:
            return pos, "fail"
        cbs = [cb for cb in (_num(r, "cb_inst_id") for r in rows) if cb is not None]
        linked = sorted({cb for cb in cbs if cb > req_max})
        if linked:
            if prev_linked_max is not None and linked[0] <= prev_linked_max:
                return pos, "fail"
            prev_linked_max = linked[-1]
        prev_max = req_max
        if cbs:
            top = max(cbs)
            seen_cb = top if seen_cb is None else max(seen_cb, top)
    return None


def _cb_counter_violation(requests_rows):
    hit = _cb_scan(requests_rows)
    if hit is None:
        return None
    return hit[1], "callback_counter"


def _cb_requests(scen_rows, idx):
    """Todas las peticiones de gesto (S3-04, S3-07, S3-08 y S3-09, con
    sus ``post_*`` pegados a la peticion principal), una por trabajo,
    en orden de enq del bridge, con su peer e instancia."""
    by_start = {}
    for row in scen_rows:
        if row.get("check") not in ("S3-04", "S3-07", "S3-08", "S3-09"):
            continue
        start = row.get("start_op_id")
        if not isinstance(start, str):
            continue
        entry = by_start.setdefault(start, {"checks": set(), "page_ids": row.get("page_op_ids"),
                                            "post_id": None, "post_pages": None})
        entry["checks"].add(row.get("check"))
        if isinstance(row.get("post_watch_start_op_id"), str):
            entry["post_id"] = row.get("post_watch_start_op_id")
            entry["post_pages"] = row.get("post_watch_page_op_ids")
    reqs = []
    for start, entry in by_start.items():
        enq = idx["enq"].get(start)
        if enq is None or enq.get("verb") != "act_emote_run":
            continue
        job, _err = _job(idx, start, entry["page_ids"])
        if job is None:
            continue
        rows = list(job["rows"])
        if entry["post_id"]:
            post, _perr = _job(idx, entry["post_id"], entry["post_pages"])
            if post is not None:
                rows += list(post["rows"])
        seq = enq.get("_seq")
        reqs.append({"seq": seq if isinstance(seq, int) else 0, "rows": rows,
                     "peer": job.get("peer"), "inst": job.get("inst"),
                     "checks": entry["checks"], "start": start})
    reqs.sort(key=lambda r: r["seq"])
    return reqs


def _cb_check_for(scen_rows, idx, check_id):
    """Primera ruptura de la historia unica que pertenece a ``check_id``.

    La historia se particiona por (peer, inst) antes de contrastarla
    (r11-4): contadores independientes en instancias distintas no se
    mezclan. Devuelve ``(clase, detail)`` o None."""
    parts = {}
    for req in _cb_requests(scen_rows, idx):
        parts.setdefault((req["peer"], req["inst"]), []).append(req)
    for part in parts.values():
        hit = _cb_scan([r["rows"] for r in part])
        if hit is None:
            continue
        pos, kind = hit
        if check_id in part[pos]["checks"]:
            return kind, "callback_counter"
    return None


def _core_clock_status(job, last_dtsum, build):
    """Reloj del nucleo (r9-2): en diag|retail, la ultima fila no puede
    pasar de elapsed_dtsum_ms del job_read + 1 frame. Devuelve
    None si no aplica, 'missing' si no hay elapsed y 'fail' si se pasa."""
    if build not in ("diag", "retail"):
        return None
    elapsed = _num(job["meta"]["num"], "elapsed_dtsum_ms")
    if elapsed is None:
        return "missing"
    if last_dtsum is not None and last_dtsum > elapsed + FRAME_MS:
        return "fail"
    return None


def _index_bridge(bridge_rows):
    enq_by_op = {}
    results_by_op = {}
    terminal_err_by_op = {}
    hellos = []
    for seq, ev in enumerate(bridge_rows):
        if isinstance(ev, dict):
            ev["_seq"] = seq
        kind = ev.get("ev")
        oid = ev.get("op_id")
        if kind == "enq" and isinstance(oid, str) and oid not in enq_by_op:
            enq_by_op[oid] = ev
        elif kind == "result" and ev.get("http") == 200 and isinstance(oid, str):
            results_by_op.setdefault(oid, []).append(ev)
        elif kind == "lost" and isinstance(oid, str):
            terminal_err_by_op.setdefault(oid, "result_lost")
        elif kind == "expire" and isinstance(oid, str):
            terminal_err_by_op.setdefault(oid, "result_timeout")
        elif kind == "hello" and ev.get("http") == 200 and ev.get("ok") is not False:
            hellos.append(ev)
    return {"enq": enq_by_op, "results": results_by_op, "terminal": terminal_err_by_op,
            "hellos": hellos}


def _hello_insts(idx, peer):
    out = {}
    for ev in idx.get("hellos") or []:
        if ev.get("peer") != peer:
            continue
        inst = ev.get("inst")
        if isinstance(inst, str) and inst:
            t = ev.get("t_ms")
            out[inst] = t if isinstance(t, (int, float)) else None
    return out


def _resolve(idx, op_id):
    if not isinstance(op_id, str):
        return None, "bad_op_id"
    enq = idx["enq"].get(op_id)
    if enq is None:
        return None, "no_enq"
    lst = idx["results"].get(op_id) or []
    if lst:
        ev = lst[0]
        if ev.get("peer") != enq.get("peer"):
            return None, "peer_mismatch"
        return ev, ""
    err = idx["terminal"].get(op_id)
    if err:
        return None, err
    return None, "result_timeout"


def _unpack_read(body):
    read = body.get("read") if isinstance(body, dict) else None
    if not isinstance(read, dict) or read.get("has") != ["payload"]:
        return None
    try:
        return wire.unpack_payload(read)
    except ValueError:
        return None


def _result(idx, op_id):
    ev, tech = _resolve(idx, op_id)
    if ev is None:
        return None, None, tech
    return (ev.get("result") or {}), ev, ""


def _done_payload(idx, op_id):
    body, _ev, tech = _result(idx, op_id)
    if body is None:
        return None, tech
    if body.get("status") != "done":
        return None, "status:" + str(body.get("status"))
    payload = _unpack_read(body)
    if payload is None:
        return None, "no_payload"
    return payload, ""


def _is_rejected(idx, op_id, reason):
    body, _ev, tech = _result(idx, op_id)
    if body is None:
        return None, tech
    if body.get("status") != "rejected":
        return False, "status:" + str(body.get("status"))
    if body.get("reason") != reason:
        return False, "reason:" + str(body.get("reason"))
    return True, ""


def _arg_num(args, key):
    if not isinstance(args, dict):
        return None
    nk = args.get("nk") or []
    nv = args.get("nv") or []
    for pos, name in enumerate(nk):
        if name == key and pos < len(nv):
            return _num({"v": nv[pos]}, "v")
    return None


def _arg_str(args, key):
    if not isinstance(args, dict):
        return None
    sk = args.get("sk") or []
    sv = args.get("sv") or []
    for pos, name in enumerate(sk):
        if name == key and pos < len(sv):
            val = sv[pos]
            return val if isinstance(val, str) else None
    return None


def _arg_rows(args):
    if not isinstance(args, dict):
        return None
    rows = args.get("rows")
    if isinstance(rows, bool) or not isinstance(rows, int) or rows < 0:
        return None
    return rows


def _arg_int(args, key):
    val = _arg_num(args, key)
    if val is None:
        return None
    if val != math.floor(val):
        return None
    return int(val)


def _arg_col_values(args, col):
    if not isinstance(args, dict):
        return None
    if col in (args.get("scol") or []):
        scol = list(args["scol"])
        scell = args.get("scell") or []
        count = _arg_rows(args)
        if count is None:
            return None
        idx = scol.index(col)
        width = len(scol)
        return [scell[r * width + idx] for r in range(count)]
    if col in (args.get("ncol") or []):
        ncol = list(args["ncol"])
        ncell = args.get("ncell") or []
        count = _arg_rows(args)
        if count is None:
            return None
        idx = ncol.index(col)
        width = len(ncol)
        return [ncell[r * width + idx] for r in range(count)]
    return None


def _collect_pages(idx, page_ids, start_id, peer, inst):
    if not isinstance(page_ids, list) or not page_ids:
        return None, [], "no_pages"
    first = None
    rows = []
    pages_n = None
    for pos, pid in enumerate(page_ids):
        enq = idx["enq"].get(pid)
        if enq is None:
            return None, [], "page_no_enq"
        if enq.get("verb") != "job_read":
            return None, [], "page_verb"
        if enq.get("peer") != peer or enq.get("inst") != inst:
            return None, [], "page_peer_or_inst"
        page_args = enq.get("args") or {}
        if _arg_str(page_args, "job") != start_id:
            return None, [], "page_job"
        if _arg_int(page_args, "page_n") != pos:
            return None, [], "page_ordinal"
        payload, err = _done_payload(idx, pid)
        if payload is None:
            return None, [], err
        total = payload["num"].get("rows_total_n")
        if isinstance(total, bool) or not isinstance(total, (int, float)) or total < 0:
            return None, [], "rows_total_missing"
        total = int(total)
        pn = payload["num"].get("pages_n")
        if isinstance(pn, bool) or not isinstance(pn, (int, float)) or int(pn) != len(page_ids):
            return None, [], "pages_n_mismatch"
        if pos == 0:
            first = payload
            pages_n = total
        else:
            assert first is not None
            if payload["str"].get("state") != first["str"].get("state"):
                return None, [], "state_changed"
            if total != pages_n:
                return None, [], "rows_total_changed"
        rows.extend(payload["rows"])
    if len(rows) != pages_n:
        return None, [], "rows_incomplete"
    return first, rows, ""


def _job(idx, start_id, page_ids):
    if not isinstance(start_id, str):
        return None, "bad_start_op"
    start_enq = idx["enq"].get(start_id)
    if start_enq is None:
        return None, "start_no_enq"
    peer = start_enq.get("peer")
    inst = start_enq.get("inst")
    if not isinstance(inst, str) or not inst:
        return None, "start_no_inst"
    if inst not in _hello_insts(idx, peer):
        return None, "unknown_instance"
    start_payload, err = _done_payload(idx, start_id)
    if start_payload is None:
        return None, err
    meta, rows, perr = _collect_pages(idx, page_ids, start_id, peer, inst)
    if meta is None:
        return None, perr
    return {
        "args": start_enq.get("args") or {},
        "inst": inst,
        "meta": meta,
        "peer": peer,
        "resource": start_payload["str"].get("resource", ""),
        "rows": rows,
        "start": start_payload["str"],
        "start_id": start_id,
    }, ""


def _rows_strictly_increasing(rows, key):
    # r9 MEN12: la fila de cierre puede repetir el dtsum de la ultima
    # periodica, con seq_n mayor; el resto, estrictamente creciente.
    last = None
    last_seq = None
    for pos, row in enumerate(rows):
        val = _num(row, key)
        if val is None:
            return None
        seq = _num(row, "seq_n")
        if last is not None and val <= last:
            if not (pos == len(rows) - 1 and val == last
                    and seq is not None and last_seq is not None and seq > last_seq):
                return False
        last = val
        last_seq = seq
    return True


def _started_b(row):
    cb = _num(row, "cb_inst_id")
    mx = _num(row, "max_cb_inst_at_req_n")
    obs = _num(row, "observed_emote_id")
    exp = _num(row, "expected_emote_id")
    acmd = _num(row, "anim_cmd_id")
    ecmd = _num(row, "expected_cmd_id")
    start = _num(row, "start_tick_ms")
    req = _num(row, "req_tick_ms")
    anim = _num(row, "anim_state_n")
    ofc = _num(row, "on_finish_called_b")
    state = _text(row, "emote_state")
    if None in (cb, mx, obs, exp, acmd, ecmd, start, req, anim, ofc) or state is None:
        return None
    return (
        cb >= 1.0
        and mx >= 0.0
        and cb > mx
        and obs == exp
        and acmd == ecmd
        and ecmd != 0.0
        and start >= req
        and req > 0.0
        and (anim != 0.0 or state == "en_curso" or ofc == 1.0)
    )


def _active_combat_b(rows, k):
    row = rows[k]
    inf_id = _text(row, "infected_id")
    inf_h = _num(row, "inf_health")
    act_h = _num(row, "actor_health")
    faction = _text(row, "faction_class")
    tick = _num(row, "tick_ms")
    fight = _num(row, "actor_fighting_b")
    raised = _num(row, "actor_raised_b")
    disp = _num(row, "inf_chase_disp_m")
    if None in (inf_id, inf_h, act_h, faction, tick, fight, raised, disp):
        return None
    if inf_id == "" or inf_h <= 0.0 or act_h <= 0.0:
        return False
    if faction in ("", "eAIFactionPassive", "eAIFactionCivilian"):
        return False
    if fight == 1.0:
        return True
    if raised != 1.0:
        return False
    for j in range(k - 1, -1, -1):
        prev_tick = _num(rows[j], "tick_ms")
        prev_act = _num(rows[j], "actor_health")
        prev_inf = _num(rows[j], "inf_health")
        prev_disp = _num(rows[j], "inf_chase_disp_m")
        if None in (prev_tick, prev_act, prev_inf, prev_disp):
            continue
        dt = tick - prev_tick
        if dt <= 0.0:
            continue
        if dt > COMBAT_RECENT_MS:
            break
        if (prev_act - act_h) > 0.0 or (prev_inf - inf_h) > 0.0 or (disp - prev_disp) >= CHASE_ADVANCE_M:
            return True
    return False


def _wardrobe(payload):
    if payload is None:
        return None
    out = {}
    sin_prendas = set()
    con_prendas = set()
    for row in payload["rows"]:
        aid = _text(row, "actor_id")
        real = _text(row, "real_class")
        slot = _text(row, "slot_name")
        item = _text(row, "item_class")
        if None in (aid, real, slot, item):
            return None
        out.setdefault(aid, {"real_class": real, "items": []})
        if slot == "" and item == "":
            if aid in con_prendas:
                return None
            sin_prendas.add(aid)
            continue
        if aid in sin_prendas:
            return None
        con_prendas.add(aid)
        out[aid]["items"].append((slot, item))
    return out


def _wardrobe_multiset(wardrobe):
    """Multiconjunto (sin orden) por actor: clase y pares (ranura, prenda)."""
    if wardrobe is None:
        return None
    out = {}
    for aid, entry in wardrobe.items():
        items = entry.get("items")
        if not isinstance(items, list):
            return None
        out[aid] = (entry.get("real_class"), tuple(sorted(items)))
    return out


def _load_json(path: Path):
    try:
        return gate_core.read_json(path)
    except (OSError, ValueError):
        return None


def _load_fixtures(fixtures_dir: Path) -> dict:
    return {
        "actors": _load_json(fixtures_dir / "s3_actors_preset.json"),
        "marks": _load_json(fixtures_dir / "s3_marks.json"),
        "emotes": _load_json(fixtures_dir / "s3_emotes.json"),
        "combat": _load_json(fixtures_dir / "s3_combat_qa.json"),
    }


def _fixture_wardrobe(actors_fx):
    expected = {}
    for actor in actors_fx.get("actors") or []:
        aid = actor.get("actor_id")
        char = actor.get("character")
        wardrobe = actor.get("wardrobe") or []
        if not isinstance(aid, str) or not isinstance(char, str):
            return None
        items = []
        for item in wardrobe:
            slot = item.get("slot")
            cls = item.get("item")
            if not isinstance(slot, str) or not isinstance(cls, str):
                return None
            items.append((slot, cls))
        expected[aid] = {"real_class": "eAI_" + char, "items": items}
    return expected


def _eval_s3_00(scen_rows, idx, core_pv, exp_pv):
    rows = [r for r in scen_rows if r.get("check") == "S3-00" and r.get("kind") == "handshake"]
    if not rows:
        return _miss("S3-00", "no_scenario")
    # S9 solo se pide cuando la parte corre S8 (S3-11); una parte de un solo
    # paso (mut-*) corre S0 sin reinicio (brief:180).
    runs_s8 = any(r.get("check") == "S3-11" for r in scen_rows)
    phases = [r.get("phase") for r in rows]
    present = sorted(p for p in phases if isinstance(p, str))
    if runs_s8:
        if present != ["S0_handshake", "S9_restore"]:
            return _miss("S3-00", "missing_phases")
    elif "S0_handshake" not in present or not set(present) <= {"S0_handshake", "S9_restore"}:
        return _miss("S3-00", "missing_phases")
    server_insts = _hello_insts(idx, "server")
    seen = {}
    for row in rows:
        phase = row.get("phase")
        op_id = row.get("observe_op_id")
        enq = idx["enq"].get(op_id) if isinstance(op_id, str) else None
        if enq is None:
            return _miss("S3-00", "observe_no_enq")
        inst = enq.get("inst")
        if not isinstance(inst, str) or inst not in server_insts:
            return _miss("S3-00", "unknown_instance")
        if enq.get("peer") != "server":
            return _miss("S3-00", "observe_peer")
        payload, err = _done_payload(idx, op_id)
        if payload is None:
            return _miss("S3-00", err)
        sk = payload["str"]
        nk = payload["num"]
        if _num(nk, "core_loaded_b") != 1.0:
            return _fail("S3-00", "core_not_loaded")
        if _num(nk, "backend_available_b") != 1.0:
            return _fail("S3-00", "backend_unavailable")
        if sk.get("backend_class") != "DSBX_QA_ExpansionBackend":
            return _fail("S3-00", "backend_class")
        if sk.get("core_ver") != core_pv:
            return _miss("S3-00", "artifact_unverified")
        if sk.get("adapter_ver") != exp_pv:
            return _miss("S3-00", "artifact_unverified")
        core_start = _num(nk, "core_start_tick_ms")
        adapter_reg = _num(nk, "adapter_reg_tick_ms")
        tick = _num(nk, "tick_ms")
        if None in (core_start, adapter_reg, tick):
            return _miss("S3-00", "missing_columns")
        if not (0.0 < core_start <= adapter_reg <= tick):
            return _fail("S3-00", "registration_order")
        seen[phase] = inst
    s0 = seen.get("S0_handshake")
    s9 = seen.get("S9_restore")
    if s9 is None and not runs_s8:
        return _pass("S3-00") if s0 is not None else _miss("S3-00", "restart_not_accredited")
    if s0 is None or s9 is None or s0 == s9:
        return _miss("S3-00", "restart_not_accredited")
    t0 = server_insts.get(s0)
    t9 = server_insts.get(s9)
    if t0 is None or t9 is None or not (t0 < t9):
        return _miss("S3-00", "restart_order")
    return _pass("S3-00")


def _eval_s3_01(scen_rows, idx, fixtures):
    rows = [r for r in scen_rows if r.get("check") == "S3-01"]
    if not rows:
        return _miss("S3-01", "no_scenario")
    actors_fx = fixtures.get("actors") or {}
    expected_wardrobe = _fixture_wardrobe(actors_fx)
    if not expected_wardrobe:
        return _miss("S3-01", "fixture_unavailable")

    pos = [r for r in rows if r.get("kind") == "positive"]
    if len(pos) != 1:
        return _miss("S3-01", "no_positive")
    row = pos[0]
    for key in ("apply1_op_id", "observe1_op_id", "reset_op_id", "apply2_op_id", "observe2_op_id"):
        if not isinstance(row.get(key), str):
            return _miss("S3-01", "bad_op_id")

    apply1, err = _done_payload(idx, row["apply1_op_id"])
    if apply1 is None:
        return _fail("S3-01", "apply1:" + err)
    if apply1["str"].get("apply_state") != "observado" or apply1["str"].get("failed_item") != "":
        return _fail("S3-01", "apply1_state")
    seeded = _num(apply1["num"], "pre_gear_seeded_n")
    total = _num(apply1["num"], "pre_sweep_total_n")
    cleared = _num(apply1["num"], "pre_gear_cleared_n")
    if None in (seeded, total, cleared):
        return _miss("S3-01", "pre_gear_columns")
    if seeded != 2.0 or total < seeded or cleared != total:
        return _fail("S3-01", "pre_gear_sweep")
    if _num(apply1["num"], "created_props_n") != 2.0 or _num(apply1["num"], "created_actors_n") != 2.0:
        return _fail("S3-01", "apply1_counts")
    enq1 = idx["enq"].get(row["apply1_op_id"]) or {}
    if _arg_num(enq1.get("args") or {}, "seed_pre_gear_b") != 1.0:
        return _fail("S3-01", "seed_flag_missing")

    obs1, err = _done_payload(idx, row["observe1_op_id"])
    if obs1 is None:
        return _miss("S3-01", err)
    if _num(obs1["num"], "world_props_n") != 2.0 or _num(obs1["num"], "world_actors_n") != 2.0:
        return _fail("S3-01", "world_counts_before_reset")
    ward1 = _wardrobe(obs1)
    exp_wardrobe_ms = _wardrobe_multiset(expected_wardrobe)
    if ward1 is None or _wardrobe_multiset(ward1) != exp_wardrobe_ms:
        return _fail("S3-01", "wardrobe_before_reset")

    reset, err = _done_payload(idx, row["reset_op_id"])
    if reset is None:
        return _miss("S3-01", err)
    if _num(reset["num"], "deleted_actors_n") != 2.0 or _num(reset["num"], "deleted_props_n") != 2.0:
        return _fail("S3-01", "reset_counts")

    apply2, err = _done_payload(idx, row["apply2_op_id"])
    if apply2 is None:
        return _fail("S3-01", "apply2:" + err)
    seeded2 = _num(apply2["num"], "pre_gear_seeded_n")
    total2 = _num(apply2["num"], "pre_sweep_total_n")
    cleared2 = _num(apply2["num"], "pre_gear_cleared_n")
    if None in (seeded2, total2, cleared2) or seeded2 != 2.0 or total2 < seeded2 or cleared2 != total2:
        return _fail("S3-01", "pre_gear_sweep_after_reset")

    obs2, err = _done_payload(idx, row["observe2_op_id"])
    if obs2 is None:
        return _miss("S3-01", err)
    if _num(obs2["num"], "world_props_n") != 2.0 or _num(obs2["num"], "world_actors_n") != 2.0:
        return _fail("S3-01", "world_counts_after_reset")
    ward2 = _wardrobe(obs2)
    ward2_ms = _wardrobe_multiset(ward2)
    if ward2_ms is None or ward2_ms != exp_wardrobe_ms or ward2_ms != _wardrobe_multiset(ward1):
        return _fail("S3-01", "wardrobe_after_reset")

    reject_rows = [r for r in rows if r.get("kind") == "reject"]
    if len(reject_rows) != 2:
        return _miss("S3-01", "missing_rejects")
    if {r.get("case") for r in reject_rows} != {"unknown_class", "incompatible_slot"}:
        return _fail("S3-01", "reject_cases")
    for rrow in reject_rows:
        case = rrow.get("case")
        expected_reason = {"unknown_class": "unknown_class", "incompatible_slot": "incompatible_slot"}.get(case)
        if expected_reason is None:
            return _miss("S3-01", "bad_reject_case")
        app_enq = idx["enq"].get(rrow.get("apply_op_id")) or {}
        app_args = app_enq.get("args") or {}
        if case == "unknown_class":
            chars = _arg_col_values(app_args, "character")
            if chars is None or "SurvivorM_NoExiste" not in chars:
                return _fail("S3-01", "unknown_class:order_without_invalid_class")
        else:
            specs = _arg_col_values(app_args, "wardrobe_spec")
            found = False
            for spec in specs or []:
                if isinstance(spec, str) and "Headgear:HunterPants_Autumn" in [p.strip() for p in spec.split(";")]:
                    found = True
            if specs is None or not found:
                return _fail("S3-01", "incompatible_slot:order_without_invalid_slot")
        base, err = _done_payload(idx, rrow.get("baseline_observe_op_id"))
        if base is None:
            return _miss("S3-01", err)
        if _num(base["num"], "weather_frozen_b") != 1.0:
            return _miss("S3-01", "weather_not_frozen")
        ok, derr = _is_rejected(idx, rrow.get("apply_op_id"), expected_reason)
        if ok is None:
            return _miss("S3-01", derr)
        if not ok:
            return _fail("S3-01", f"{case}:{derr}")
        post, err = _done_payload(idx, rrow.get("observe_op_id"))
        if post is None:
            return _miss("S3-01", err)
        if _num(post["num"], "world_props_n") != 0.0 or _num(post["num"], "world_actors_n") != 0.0:
            return _fail("S3-01", f"{case}:effects_before_reject")
        for key in ("last_op_spawned_props_ever_n", "last_op_spawned_actors_ever_n",
                    "last_op_deleted_objects_ever_n", "last_op_env_writes_ever_n"):
            if _num(post["num"], key) != 0.0:
                return _fail("S3-01", f"{case}:counter_{key}")
        for key in ("hour_n", "minute_n", "fog", "overcast", "rain"):
            b = _num(base["num"], key)
            p = _num(post["num"], key)
            if b is None or p is None or abs(b - p) > 1e-4:
                return _fail("S3-01", f"{case}:ambient_changed_{key}")

    partial_rows = [r for r in rows if r.get("kind") == "partial"]
    if len(partial_rows) != 1:
        return _miss("S3-01", "no_partial")
    part, err = _done_payload(idx, partial_rows[0].get("apply_op_id"))
    if part is None:
        return _fail("S3-01", "partial:" + err)
    if part["str"].get("apply_state") != "parcial":
        return _fail("S3-01", "partial_state")
    if part["str"].get("failed_item") != "actor_1:Feet:AthleticShoes_Black":
        return _fail("S3-01", "partial_failed_item")
    return _pass("S3-01")


def _ordered_marks(job):
    xs = _arg_col_values(job["args"], "wp_x_m")
    zs = _arg_col_values(job["args"], "wp_z_m")
    if xs is None or zs is None or len(xs) != len(zs) or not xs:
        return None
    out = []
    for x, z in zip(xs, zs):
        if isinstance(x, bool) or isinstance(z, bool) or not isinstance(x, (int, float)) or not isinstance(z, (int, float)):
            return None
        out.append((float(x), float(z)))
    return out


def _ordered_marks_xz(job):
    """Marca ordenada M en (x, z): la orden no lleva altura real (r7b).

    El wp_y_m de la orden y el de cada fila no se comparan ni deciden
    nada; las marcas se anclan a la orden y a la fixture solo en (x, z).
    """
    return _ordered_marks(job)


def _job_not_done(job):
    """MEN19: failed/expired (y stopped salvo stop pedido) no es evidencia."""
    state = job["meta"]["str"].get("state")
    return state != "done"


def _terminal_behaviour_job(idx, start_id, peer, inst):
    """Coleccion terminal de un trabajo, reconstruida desde sus job_read.

    r12-2 (F0.3-0 brief:161): el puente admite sondeos ``job_read``
    mientras el trabajo sigue en marcha y lecturas repetidas de una
    misma pagina. La coleccion que acredita es la terminal coherente:
    una sola respuesta por ordinal, todas con el mismo estado
    terminal, el mismo total de filas y un ``pages_n`` que cubre los
    ordinales presentes. Los sondeos con estado no terminal y las
    repeticiones quedan fuera; si ninguna combinacion cierra, no hay
    coleccion."""
    by_ordinal = {}
    for pid, penq in idx["enq"].items():
        if penq.get("verb") != "job_read":
            continue
        if penq.get("peer") != peer or penq.get("inst") != inst:
            continue
        if _arg_str(penq.get("args") or {}, "job") != start_id:
            continue
        page_n = _arg_int(penq.get("args") or {}, "page_n")
        if page_n is None or page_n < 0:
            continue
        payload, _perr = _done_payload(idx, pid)
        if payload is None:
            continue
        state = payload["str"].get("state")
        if state not in ("done", "stopped", "failed"):
            continue
        total = _num(payload["num"], "rows_total_n")
        count = _num(payload["num"], "pages_n")
        if total is None or count is None:
            continue
        if total != int(total) or count != int(count) or int(count) < 1:
            continue
        key = (state, int(total), int(count))
        seq = penq.get("_seq")
        by_ordinal.setdefault(page_n, []).append(
            (seq if isinstance(seq, int) else -1, pid, key, len(payload["rows"])))
    # Cada clave coherente candidata se prueba de la mas reciente a
    # la mas antigua: tiene que cubrir 0..pages_n-1 y sumar el total.
    keys = []
    for options in by_ordinal.values():
        for _seq, _pid, key, _n in options:
            if key not in keys:
                keys.append(key)
    keys.sort(key=lambda k: max(
        s for options in by_ordinal.values() for s, _p, kk, _n in options if kk == k),
        reverse=True)
    for key in keys:
        _state, total, count = key
        covered = sorted(o for o, opts in by_ordinal.items()
                         if any(kk == key for _s, _p, kk, _n in opts))
        if covered != list(range(count)):
            continue
        chosen = []
        summed = 0
        for ordinal in range(count):
            options = [o for o in by_ordinal[ordinal] if o[2] == key]
            if not options:
                chosen = []
                break
            options.sort()
            chosen.append(options[0])
            summed += options[0][3]
        if not chosen or summed != total:
            continue
        job, _err = _job(idx, start_id, [pid for _s, pid, _k, _n in chosen])
        if job is None:
            continue
        if job["meta"]["str"].get("state") not in ("done", "stopped", "failed"):
            continue
        job["_last_page_seq"] = chosen[-1][0] if chosen[-1][0] >= 0 else None
        return job
    return None


def _lectura_vigente(idx, peer, inst, actor_id, ancla):
    """Ultima lectura real del actor anterior al ancla (r11-2).

    Misma acreditacion que P0: mismo peer e instancia, anterior al
    ancla en orden de bridge y en relojes (``t_ms`` del enq y
    ``tick_ms`` leido, ambos obligatorios). Todo ``act_behaviour_run``
    aceptado sobre el actor entre la lectura y el ancla invalida la
    lectura, aunque ya haya terminado; tambien la invalidan un
    ``act_reset`` o un ``act_scene_apply`` aceptados en ese tramo.
    Una lectura posterior a un trabajo acredita la posicion si su
    ``tick_ms`` es mayor que el ``end_tick_ms`` del trabajo, sin
    exigir que sus paginas se hayan recogido antes en el bridge; la
    terminacion se acredita tambien con un ``job_stop`` aceptado.
    La fila final de la coleccion terminal de un trabajo del actor
    acredita su posicion, con su ``tick_ms`` y el mismo peer,
    instancia y actor. Sin posicion vigente no hay lectura: quien
    llama devuelve ``missing``, nunca compara contra una obsoleta.
    """
    if not isinstance(actor_id, str) or not actor_id:
        return None
    try:
        anchor_seq, anchor_t, anchor_tick = ancla
    except (TypeError, ValueError):
        return None
    if not isinstance(anchor_seq, int) or anchor_t is None or anchor_tick is None:
        return None
    prior_behaviour = []
    for b_id, b_enq in idx["enq"].items():
        if b_enq.get("verb") != "act_behaviour_run":
            continue
        if b_enq.get("peer") != peer or b_enq.get("inst") != inst:
            continue
        if _arg_str(b_enq.get("args") or {}, "actor_id") != actor_id:
            continue
        b_payload, _berr = _done_payload(idx, b_id)
        if b_payload is not None:
            prior_behaviour.append((b_id, b_enq))

    def _terminated_before(b_id, b_enq, reading_seq, reading_tick):
        b_seq = b_enq.get("_seq")
        for e_id, e_enq in idx["enq"].items():
            if e_enq.get("peer") != peer or e_enq.get("inst") != inst:
                continue
            if _arg_str(e_enq.get("args") or {}, "job") != b_id:
                continue
            if e_enq.get("verb") == "job_read":
                # r11-2: las paginas pueden recogerse despues de la
                # lectura; manda el end_tick_ms frente a su tick_ms.
                # r16: una pagina terminal recogida antes de la lectura
                # en el bridge tambien acredita la terminacion, aunque
                # su tick_ms coincida con el end_tick_ms del trabajo.
                p, _perr = _done_payload(idx, e_id)
                if p is None or p["str"].get("state") not in ("done", "stopped", "failed"):
                    continue
                e_seq = e_enq.get("_seq")
                if isinstance(e_seq, int) and isinstance(reading_seq, int) and e_seq < reading_seq:
                    return True
                end_tick = _num(p["num"], "end_tick_ms")
                if end_tick is not None and reading_tick is not None and end_tick < reading_tick:
                    return True
            elif e_enq.get("verb") == "job_stop":
                e_seq = e_enq.get("_seq")
                if not isinstance(e_seq, int) or e_seq >= reading_seq:
                    continue
                if not isinstance(b_seq, int) or e_seq <= b_seq:
                    continue
                body, _bev, _tech = _result(idx, e_id)
                if body is None or body.get("status") != "done":
                    continue
                ack = _unpack_read(body)
                if ack is not None and ack["str"].get("state") == "stopped":
                    return True
        return False

    invalidators = []
    candidates = []
    for op_id, enq in idx["enq"].items():
        seq = enq.get("_seq")
        if not isinstance(seq, int) or seq >= anchor_seq:
            continue
        if enq.get("peer") != peer or enq.get("inst") != inst:
            continue
        verb = enq.get("verb")
        if verb in ("act_reset", "act_scene_apply"):
            payload, _err = _done_payload(idx, op_id)
            if payload is not None:
                invalidators.append(seq)
        elif verb == "act_behaviour_run":
            if _arg_str(enq.get("args") or {}, "actor_id") != actor_id:
                continue
            payload, _err = _done_payload(idx, op_id)
            if payload is None:
                continue
            invalidators.append(seq)
            term = _terminal_behaviour_job(idx, op_id, peer, inst)
            if term is None or not term["rows"]:
                continue
            # La coleccion terminal tiene que haberse leido antes del
            # ancla en el orden del bridge para acreditar su fila final.
            if not isinstance(term.get("_last_page_seq"), int) or term["_last_page_seq"] >= anchor_seq:
                continue
            last = term["rows"][-1]
            x, y, z = _pos3(last)
            last_tick = _num(last, "tick_ms")
            if None in (x, y, z) or last_tick is None or last_tick > anchor_tick:
                continue
            candidates.append((seq, op_id, x, y, z, last_tick))
        elif verb == "act_observe":
            payload, _err = _done_payload(idx, op_id)
            if payload is None:
                continue
            # r10-2: sin t_ms del enq o sin tick_ms leido, no hay reloj
            # que acredite la anterioridad: la lectura no vale.
            read_t = _num(enq, "t_ms")
            read_tick = _num(payload["num"], "tick_ms")
            if read_t is None or read_tick is None:
                continue
            if read_t >= anchor_t or read_tick > anchor_tick:
                continue
            if any(isinstance(b_enq.get("_seq"), int) and b_enq["_seq"] < seq
                   and not _terminated_before(b_id, b_enq, seq, read_tick)
                   for b_id, b_enq in prior_behaviour):
                continue
            for row in payload["rows"]:
                if _text(row, "actor_id") != actor_id:
                    continue
                x, y, z = _num(row, "x_m"), _num(row, "y_m"), _num(row, "z_m")
                if None not in (x, y, z):
                    candidates.append((seq, op_id, x, y, z, read_tick))
    best = None
    for seq, op_id, x, y, z, tick in candidates:
        if any(seq < inv for inv in invalidators):
            # El propio trabajo no invalida a su fila final.
            own = [inv for inv in invalidators if inv == seq]
            later = [inv for inv in invalidators if inv > seq]
            if later or not own:
                continue
        if best is None or seq >= best[0]:
            best = (seq, x, y, z, tick)
    if best is None:
        return None
    return best


def _posicion_vigente(idx, peer, inst, actor_id, ancla):
    hallada = _posicion_vigente_con_ref(idx, peer, inst, actor_id, ancla)
    if hallada is None:
        return None
    return hallada[1], hallada[2], hallada[3]


def _posicion_vigente_con_ref(idx, peer, inst, actor_id, ancla):
    return _lectura_vigente(idx, peer, inst, actor_id, ancla)


def _accredited_pos(idx, job, actor_id):
    """(x, y, z) inicial acreditado de una lectura real (r8, punto 5)."""
    if not isinstance(actor_id, str) or not actor_id or job is None:
        return None
    start_enq = idx["enq"].get(job.get("start_id") or "")
    if start_enq is None:
        return None
    start_seq = start_enq.get("_seq")
    if not isinstance(start_seq, int):
        return None
    marca = (start_seq, _num(start_enq, "t_ms"),
             _num(job["meta"]["num"], "start_tick_ms"))
    return _posicion_vigente(idx, job.get("peer"), job.get("inst"), actor_id, marca)


def _accredited_xz(idx, job, actor_id):
    pos = _accredited_pos(idx, job, actor_id)
    return None if pos is None else (pos[0], pos[2])


def _eval_s3_02(scen_rows, idx, fixtures=None, build=None):
    rows = [r for r in scen_rows if r.get("check") == "S3-02" and r.get("kind") == "once_reachable"]
    if len(rows) != 1:
        return _miss("S3-02", "no_scenario")
    job, err = _job(idx, rows[0].get("start_op_id"), rows[0].get("page_op_ids"))
    if job is None:
        return _miss("S3-02", err)
    args = job["args"]
    if _arg_str(args, "mode") != "ONCE":
        return _fail("S3-02", "mode")
    if _arg_str(args, "threat_case") != "none":
        return _fail("S3-02", "threat_case")
    if _arg_num(args, "reach_timeout_ms") != 30000.0:
        return _fail("S3-02", "reach_timeout")
    if _arg_num(args, "settle_window_ms") != 10000.0:
        return _fail("S3-02", "settle_window")
    # brief:131-136: sample_step_ms contractual de ONCE = 500 (punto 12).
    if _arg_num(args, "sample_step_ms") != 500.0:
        return _fail("S3-02", "sample_step")
    if _job_not_done(job):
        return _miss("S3-02", "job_not_done")
    jrows = job["rows"]
    if len(jrows) < 2:
        return _fail("S3-02", "too_few_rows")
    if _has_negative_dtsum(jrows):
        return _fail("S3-02", "negative_dtsum")
    inc = _rows_strictly_increasing(jrows, "dtsum_ms")
    if inc is None:
        return _miss("S3-02", "missing_dtsum")
    marks = _ordered_marks_xz(job)
    if marks is None or len(marks) != 1:
        return _miss("S3-02", "ordered_mark_missing")
    wx, wz = marks[0]
    if fixtures is not None:
        points = (fixtures.get("marks") or {}).get("points") or {}
        point = points.get("once_reachable") or {}
        fx, fz = point.get("x_m"), point.get("z_m")
        if not isinstance(fx, (int, float)) or not isinstance(fz, (int, float)):
            return _miss("S3-02", "fixture_mark_missing")
        if not _xz_close(wx, wz, float(fx), float(fz)):
            return _fail("S3-02", "ordered_mark_mismatch")
    # brief:166: distancia inicial en el plano (x,z) desde la posicion
    # inicial acreditada, no desde la fila 0 (el actor puede ya andar).
    actor_id = _arg_str(args, "actor_id") or rows[0].get("actor_id")
    init_pos = _accredited_pos(idx, job, actor_id)
    if init_pos is None:
        return _miss("S3-02", "missing_initial_position")
    x0, y0, z0 = init_pos
    d0 = _dist(x0, z0, wx, wz)
    if not (19.9 <= d0 <= 20.1):
        return _fail("S3-02", f"initial_distance:{d0:.6f}")
    start_meta = _num(job["meta"]["num"], "start_tick_ms")
    # La marca ordenada se exige en (x, z) en TODAS las filas, tambien
    # tras la llegada; el wp_y_m de la fila no se compara (r7b).
    for row in jrows:
        mx, mz = _num(row, "wp_x_m"), _num(row, "wp_z_m")
        if None in (mx, mz):
            return _miss("S3-02", "missing_mark_position")
        if not _xz_close(mx, mz, wx, wz):
            return _fail("S3-02", "mark_not_ordered")
    # Punto 9: infracciones acumulativas en todas las filas.
    prev_settle_max = None
    for row in jrows:
        sm = _num(row, "settle_max_drift_m")
        if sm is None:
            continue
        if _boundary(sm):
            return _miss("S3-02", "quantization_boundary")
        if sm >= 0.5:
            if _en_banda_cuantica_encima(sm, 0.5):
                return _miss("S3-02", "quantization_boundary")
            return _fail("S3-02", "settle_max_drift")
        if prev_settle_max is not None and sm < prev_settle_max - 1e-9:
            return _fail("S3-02", "settle_counter_decreased")
        prev_settle_max = sm
    # D6: la llegada se mide en 3D contra (x_M, y_P0, z_M).
    reach = None
    cerca_min = None
    for pos, row in enumerate(jrows):
        x, y, z = _pos3(row)
        if None in (x, y, z):
            return _miss("S3-02", "missing_mark_position")
        dm = _dist3(x, y, z, wx, y0, wz)
        if cerca_min is None or dm < cerca_min:
            cerca_min = dm
        if _boundary(dm):
            return _miss("S3-02", "quantization_boundary")
        if dm < 1.5:
            if _text(row, "mark_state") != "en_marca":
                return _fail("S3-02", "not_en_marca")
            reach = pos
            break
    if reach is None:
        if _en_banda_cuantica_encima(cerca_min, 1.5):
            return _miss("S3-02", "quantization_boundary")
        return _fail("S3-02", "never_reached")
    tick = _num(jrows[reach], "tick_ms")
    if tick is None or start_meta is None:
        return _miss("S3-02", "missing_tick")
    if tick - start_meta > 30000.0:
        prev_tick = _num(jrows[reach - 1], "tick_ms") if reach > 0 else None
        if prev_tick is not None and prev_tick - start_meta <= 30000.0:
            return _miss("S3-02", "reach_bracket_straddles_timeout")
        return _fail("S3-02", "reach_too_late")
    # Ventana de asentamiento muestreada (r7b): L es la ultima muestra
    # fuera de 1.5 m antes de la llegada, F la primera dentro y Z la
    # ultima fila. P_settle cae en (L.dtsum_ms, F.dtsum_ms].
    if reach == 0:
        return _miss("S3-02", "missing_settle_bracket")
    prev = jrows[reach - 1]
    lx, ly, lz = _pos3(prev)
    l_dtsum = _num(prev, "dtsum_ms")
    if None in (lx, ly, lz, l_dtsum):
        return _miss("S3-02", "missing_settle_bracket")
    if _dist3(lx, ly, lz, wx, y0, wz) < 1.5:
        return _miss("S3-02", "missing_settle_bracket")
    f_dtsum = _num(jrows[reach], "dtsum_ms")
    if f_dtsum is None:
        return _miss("S3-02", "missing_settle_tick")
    # r9-1 D5: el hueco L->F es 500 ms mas un frame (<=50 ms), no 500+500.
    if f_dtsum - l_dtsum > 500.0 + FRAME_MS:
        return _miss("S3-02", "settle_gap_too_wide")
    # r9-1: entre filas consecutivas desde F hasta el cierre,
    # Δdtsum <= sample_step_ms validado + 1 frame; si no, missing.
    prev_dtsum = None
    for row in jrows[reach:]:
        t = _num(row, "dtsum_ms")
        if t is None:
            return _miss("S3-02", "missing_position")
        if prev_dtsum is not None and t - prev_dtsum > 500.0 + FRAME_MS:
            return _miss("S3-02", "settle_sample_gap")
        prev_dtsum = t
    if not inc:
        return _fail("S3-02", "dtsum_not_growing")
    px, py, pz = _pos3(jrows[reach])
    if px is None or py is None or pz is None:
        return _miss("S3-02", "missing_settle_position")

    win_pos = []
    for row in jrows[reach:]:
        x, y, z = _pos3(row)
        t = _num(row, "dtsum_ms")
        if None in (x, y, z, t):
            return _miss("S3-02", "missing_position")
        win_pos.append((x, y, z))

    probe_settle = _num(jrows[-1], "settle_dtsum_ms")
    if probe_settle is None:
        return _miss("S3-02", "missing_settle_dtsum")
    if probe_settle < 10000.0:
        return _fail("S3-02", "settle_window_short")
    z_dtsum = _num(jrows[-1], "dtsum_ms")
    if z_dtsum is None:
        return _miss("S3-02", "missing_settle_tick")
    # D5 r13 (enmienda 24-nov, punto 2): el origen t_s es el que
    # implica la fila de cierre. Tiene que caer despues de L y no mas
    # de 3000 ms de dtsum despues de F; si no, FALLA. Las filas
    # anteriores a t_s llevan a 0.0 las columnas de asentamiento: no
    # implican origen ni cuentan como ventana.
    p_settle = z_dtsum - probe_settle
    if p_settle <= l_dtsum + 1e-9:
        return _fail("S3-02", "settle_dtsum_mismatch")
    if p_settle > f_dtsum + 3000.0 + 1e-9:
        return _fail("S3-02", "settle_origin_too_late")
    win_rows = []
    for row in jrows:
        t = _num(row, "dtsum_ms")
        if t is None:
            return _miss("S3-02", "missing_settle_tick")
        if t >= p_settle - SETTLE_ORIGIN_TOL_MS:
            win_rows.append(row)
    if not win_rows:
        return _miss("S3-02", "missing_settle_window")
    for row in win_rows:
        declared = _num(row, "settle_dtsum_ms")
        t = _num(row, "dtsum_ms")
        if declared is None or t is None:
            continue
        if abs((t - declared) - p_settle) > SETTLE_ORIGIN_TOL_MS:
            return _miss("S3-02", "settle_origin_ambiguous")
    win_pos = []
    for row in win_rows:
        x, y, z = _pos3(row)
        if None in (x, y, z):
            return _miss("S3-02", "missing_position")
        win_pos.append((x, y, z))
    # Los umbrales duros (1,5 m y 0,5 m) solo llevan la tolerancia de
    # cuantizacion float32 (r11-1) y la banda de +-1e-5 m; el epsilon
    # MAX_DIST_EPS_M ya no coloca la posicion (nada de cruce continuo ni
    # de minimo sobre la bola) y solo queda, como en HOLD y ROAM, en el
    # contraste de un solo sentido declarada frente a filas muestreadas
    # (ruido de muestreo de +-2 cm, r8b-04).
    _qtol = 0.0006
    _mark = (wx, y0, wz)
    reported = _num(jrows[-1], "settle_max_drift_m")
    # P_settle acreditado: las columnas settle_x_m/settle_y_m/settle_z_m
    # desde t_s, o una fila emitida en el propio t_s.
    acreditado = None
    columnas = []
    for row in win_rows:
        sx = _num(row, "settle_x_m")
        sy = _num(row, "settle_y_m")
        sz = _num(row, "settle_z_m")
        if None in (sx, sy, sz):
            continue
        if sx == 0.0 and sy == 0.0 and sz == 0.0:
            continue
        columnas.append((sx, sy, sz))
    if columnas:
        primera = columnas[0]
        if any(_dist3(*c, *primera) > _qtol for c in columnas):
            return _miss("S3-02", "settle_anchor_ambiguous")
        acreditado = primera
    else:
        for row in jrows:
            t = _num(row, "dtsum_ms")
            if t is not None and abs(t - p_settle) <= SETTLE_ORIGIN_TOL_MS:
                acreditado = _pos3(row)
                break
    if acreditado is not None:
        # Regla 2: contra P_settle acreditado, en 3D contra la marca.
        d_mark = _dist3(*acreditado, *_mark)
        if _boundary(d_mark):
            return _miss("S3-02", "quantization_boundary")
        if d_mark >= 1.5:
            if _en_banda_cuantica_encima(d_mark, 1.5):
                return _miss("S3-02", "quantization_boundary")
            return _fail("S3-02", "settle_position_outside_mark")
        observed = 0.0
        for pos in win_pos:
            d = _dist3(*pos, *acreditado)
            if _boundary(d):
                return _miss("S3-02", "quantization_boundary")
            observed = max(observed, d)
        if observed >= 0.5:
            if _en_banda_cuantica_encima(observed, 0.5):
                return _miss("S3-02", "quantization_boundary")
            return _fail("S3-02", f"settle_drift:{observed:.6f}")
        if reported is None:
            return _miss("S3-02", "missing_settle_drift")
        if _boundary(reported):
            return _miss("S3-02", "quantization_boundary")
        if reported >= 0.5:
            if _en_banda_cuantica_encima(reported, 0.5):
                return _miss("S3-02", "quantization_boundary")
            return _fail("S3-02", "settle_max_drift")
        if reported + MAX_DIST_EPS_M < observed:
            return _fail("S3-02", "settle_max_drift_below_observed")
    else:
        # Regla 3: sin P_settle acreditado manda la deriva declarada.
        # Ningun FALLA sin una cota inferior demostrable, valida para
        # toda posicion compatible: la mitad del diametro de las filas
        # de la ventana, o la distancia de una fila a la bola de 1,5 m
        # de la marca. Las cuerdas, el cruce continuo y el minimo
        # numerico sobre la bola ya no pueden dar fail.
        if reported is None:
            return _miss("S3-02", "missing_settle_drift")
        if _boundary(reported):
            return _miss("S3-02", "quantization_boundary")
        if reported >= 0.5:
            if _en_banda_cuantica_encima(reported, 0.5):
                return _miss("S3-02", "quantization_boundary")
            return _fail("S3-02", "settle_max_drift")
        lower = 0.0
        for i in range(len(win_pos)):
            for j in range(i + 1, len(win_pos)):
                lower = max(lower, _dist3(*win_pos[i], *win_pos[j]) / 2.0)
        for pos in win_pos:
            lower = max(lower, _dist3(*pos, *_mark) - 1.5)
        if _boundary(lower):
            return _miss("S3-02", "quantization_boundary")
        if lower >= 0.5:
            if _en_banda_cuantica_encima(lower, 0.5):
                return _miss("S3-02", "quantization_boundary")
            return _fail("S3-02", f"settle_drift:{lower:.6f}")
        if reported + MAX_DIST_EPS_M < lower:
            return _fail("S3-02", "settle_max_drift_below_observed")
    _cc = _core_clock_status(job, z_dtsum, build)
    if _cc == "missing":
        return _miss("S3-02", "core_clock_missing")
    if _cc == "fail":
        return _fail("S3-02", "core_clock_exceeded")
    return _pass("S3-02")


def _eval_s3_03(scen_rows, idx, fixtures=None, build=None):
    rows = [r for r in scen_rows if r.get("check") == "S3-03"]
    hold_rows = [r for r in rows if r.get("kind") == "hold"]
    loop_rows = [r for r in rows if r.get("kind") == "loop"]
    if len(hold_rows) != 1 or len(loop_rows) != 1:
        return _miss("S3-03", "no_scenario")

    hold, err = _job(idx, hold_rows[0].get("start_op_id"), hold_rows[0].get("page_op_ids"))
    if hold is None:
        return _miss("S3-03", err)
    hargs = hold["args"]
    if _arg_str(hargs, "mode") != "HOLD":
        return _fail("S3-03", "hold_mode")
    if _arg_num(hargs, "duration_ms") != 10000.0:
        return _fail("S3-03", "hold_duration")
    if _arg_num(hargs, "sample_step_ms") != 500.0:
        return _fail("S3-03", "hold_sample_step")
    hrows = hold["rows"]
    if len(hrows) < 2:
        return _fail("S3-03", "hold_too_few_rows")
    if _has_negative_dtsum(hrows):
        return _fail("S3-03", "negative_dtsum")
    inc = _rows_strictly_increasing(hrows, "dtsum_ms")
    if inc is None:
        return _miss("S3-03", "missing_dtsum")
    if not inc:
        return _fail("S3-03", "hold_dtsum_not_growing")
    last_dtsum = _num(hrows[-1], "dtsum_ms")
    if last_dtsum is None or last_dtsum < 10000.0:
        return _fail("S3-03", "hold_window_short")
    # A3: P0 sale de la lectura acreditada, no de la primera fila.
    h_actor = _arg_str(hargs, "actor_id") or hold_rows[0].get("actor_id")
    h_p0 = _accredited_pos(idx, hold, h_actor)
    if h_p0 is None:
        return _miss("S3-03", "missing_initial_position")
    p0x, p0y, p0z = h_p0
    observed_max = 0.0
    prev_reported = None
    for row in hrows:
        x, y, z = _pos3(row)
        if None in (x, y, z):
            return _miss("S3-03", "missing_position")
        d = _dist3(p0x, p0y, p0z, x, y, z)
        if _boundary(d):
            return _miss("S3-03", "quantization_boundary")
        if d >= 0.5:
            if _en_banda_cuantica_encima(d, 0.5):
                return _miss("S3-03", "quantization_boundary")
            return _fail("S3-03", "hold_moved")
        observed_max = max(observed_max, d)
        # Punto 9: la infraccion acumulativa se mira en todas las filas.
        rep = _num(row, "max_dist_tick_m")
        if rep is not None:
            if _boundary(rep):
                return _miss("S3-03", "quantization_boundary")
            if rep >= 0.5:
                if _en_banda_cuantica_encima(rep, 0.5):
                    return _miss("S3-03", "quantization_boundary")
                return _fail("S3-03", "hold_max_dist")
            if prev_reported is not None and rep < prev_reported - 1e-9:
                return _fail("S3-03", "counter_decreased:max_dist_tick_m")
            prev_reported = rep
    reported_max = _num(hrows[-1], "max_dist_tick_m")
    if reported_max is None:
        return _miss("S3-03", "missing_max_dist")
    if _boundary(reported_max):
        return _miss("S3-03", "quantization_boundary")
    if reported_max >= 0.5:
        if _en_banda_cuantica_encima(reported_max, 0.5):
            return _miss("S3-03", "quantization_boundary")
        return _fail("S3-03", "hold_max_dist")
    # Un solo sentido, con epsilon: la sonda >= lo observado - eps.
    if reported_max + MAX_DIST_EPS_M < observed_max:
        return _fail("S3-03", "hold_max_dist_below_observed")

    loop, err = _job(idx, loop_rows[0].get("start_op_id"), loop_rows[0].get("page_op_ids"))
    if loop is None:
        return _miss("S3-03", err)
    largs = loop["args"]
    if _arg_str(largs, "mode") != "LOOP":
        return _fail("S3-03", "loop_mode")
    if _arg_num(largs, "duration_ms") != 60000.0:
        return _fail("S3-03", "loop_duration")
    if _arg_num(largs, "sample_step_ms") != 500.0:
        return _fail("S3-03", "loop_sample_step")
    lrows = loop["rows"]
    if len(lrows) < 2:
        return _fail("S3-03", "loop_too_few_rows")
    if _has_negative_dtsum(lrows):
        return _fail("S3-03", "negative_dtsum")
    inc = _rows_strictly_increasing(lrows, "dtsum_ms")
    if inc is None:
        return _miss("S3-03", "missing_dtsum")
    if not inc:
        return _fail("S3-03", "loop_dtsum_not_growing")
    last_dtsum = _num(lrows[-1], "dtsum_ms")
    if last_dtsum is None or last_dtsum < 60000.0:
        return _fail("S3-03", "loop_window_short")
    if _job_not_done(hold) or _job_not_done(loop):
        return _miss("S3-03", "job_not_done")
    marks = _ordered_marks_xz(loop)
    if marks is None or len(marks) != 2:
        return _miss("S3-03", "ordered_marks_missing")
    mark_by_xz = {(x, z): (x, z) for x, z in marks}
    if fixtures is not None:
        points = (fixtures.get("marks") or {}).get("points") or {}
        expected = []
        for name in ("loop_m0", "loop_m1"):
            p = points.get(name) or {}
            if not isinstance(p.get("x_m"), (int, float)) or not isinstance(p.get("z_m"), (int, float)):
                return _miss("S3-03", "fixture_mark_missing")
            expected.append((float(p["x_m"]), float(p["z_m"])))
        # MENOR23: el par ordenado se compara como conjunto {M0,M1}.
        if not (all(any(_xz_close(mx, mz, ex, ez) for mx, mz in marks) for ex, ez in expected)
                and all(any(_xz_close(mx, mz, ex, ez) for ex, ez in expected) for mx, mz in marks)):
            return _fail("S3-03", "ordered_marks_mismatch")
    mark_set = set(marks)
    # D6: altura de las marcas LOOP = y del P0 acreditado del actor.
    l_actor = _arg_str(largs, "actor_id") or loop_rows[0].get("actor_id")
    l_p0 = _accredited_pos(idx, loop, l_actor)
    if l_p0 is None:
        return _miss("S3-03", "missing_initial_position")
    loop_y = l_p0[1]
    prev_pos = None
    path_sum = 0.0
    arrivals = 0
    last_arrival_wp = None
    departed = False
    for row in lrows:
        x = _num(row, "x_m")
        y = _num(row, "y_m")
        z = _num(row, "z_m")
        mx, mz = _num(row, "wp_x_m"), _num(row, "wp_z_m")
        if None in (x, y, z, mx, mz):
            return _miss("S3-03", "missing_loop_columns")
        if not any(_xz_close(mx, mz, sx, sz) for sx, sz in mark_set):
            return _fail("S3-03", "mark_not_ordered")
        # Punto 13: tramos y recorrido solo dentro de la ventana.
        dtsum = _num(row, "dtsum_ms")
        if dtsum is None:
            return _miss("S3-03", "missing_loop_columns")
        if dtsum > 60000.0:
            continue
        if prev_pos is not None:
            path_sum += _dist3(prev_pos[0], prev_pos[1], prev_pos[2], x, y, z)
        # Salida acreditada: >=1.5 m (x, z) de la ultima marca de llegada.
        if last_arrival_wp is not None:
            lx, lz = mark_by_xz[last_arrival_wp]
            if _dist(x, z, lx, lz) >= 1.5:
                departed = True
        om = next((m for m in marks if _xz_close(mx, mz, m[0], m[1])), (mx, mz))
        dm = _dist3(x, y, z, om[0], loop_y, om[1])
        if _boundary(dm):
            return _miss("S3-03", "quantization_boundary")
        if dm < 1.5:
            wp_key = om
            if wp_key != last_arrival_wp:
                # Punto 13: la llegada inicial a la marca donde ya esta
                # el actor no cuenta como tramo (sin salida previa).
                if last_arrival_wp is not None and departed:
                    arrivals += 1
                last_arrival_wp = wp_key
                departed = False
        prev_pos = (x, y, z)
    reported_legs = _num(lrows[-1], "legs_completed_n")
    if reported_legs is not None and reported_legs < 3.0:
        return _fail("S3-03", f"legs_below_three:{int(reported_legs)}")
    if arrivals < 3:
        return _fail("S3-03", f"legs_below_three:{arrivals}")
    if path_sum < 30.0:
        return _fail("S3-03", f"path_below_thirty:{path_sum:.6f}")
    if path_sum <= 0.0:
        return _fail("S3-03", "path_constant")
    for _job_cc, _last_cc in ((hold, _num(hrows[-1], "dtsum_ms")), (loop, _num(lrows[-1], "dtsum_ms"))):
        _cc = _core_clock_status(_job_cc, _last_cc, build)
        if _cc == "missing":
            return _miss("S3-03", "core_clock_missing")
        if _cc == "fail":
            return _fail("S3-03", "core_clock_exceeded")
    return _pass("S3-03")


def _eval_s3_04(scen_rows, idx, fixtures):
    emotes_fx = fixtures.get("emotes") or {}
    catalog = {}
    for entry in emotes_fx.get("catalog") or []:
        key = entry.get("emote_key")
        eid = entry.get("emote_id")
        cid = entry.get("cmd_id")
        if isinstance(key, str) and isinstance(eid, int) and isinstance(cid, int):
            catalog[key] = (eid, cid)
    if not catalog:
        return _miss("S3-04", "fixture_unavailable")

    rows = [r for r in scen_rows if r.get("check") == "S3-04" and r.get("kind") == "emote"]
    if not rows:
        return _miss("S3-04", "no_scenario")
    by_key = {}
    for row in rows:
        key = row.get("emote_key")
        if not isinstance(key, str):
            return _miss("S3-04", "bad_emote_key")
        by_key.setdefault(key, []).append(row)

    for key in catalog:
        if key not in by_key:
            return _fail("S3-04", f"missing_emote:{key}")
    for key in by_key:
        if key not in catalog:
            return _fail("S3-04", f"unknown_emote:{key}")

    _cb_reqs_04 = []
    for key, (eid, cid) in catalog.items():
        if len(by_key[key]) != 1:
            return _fail("S3-04", f"duplicate_emote:{key}")
        job, err = _job(idx, by_key[key][0].get("start_op_id"), by_key[key][0].get("page_op_ids"))
        if job is None:
            return _miss("S3-04", err)
        if _job_not_done(job):
            return _miss("S3-04", f"{key}:job_not_done")
        args = job["args"]
        if _arg_str(args, "emote_key") != key:
            return _fail("S3-04", f"{key}:arg_key")
        if _arg_str(args, "test_case") != "normal":
            return _fail("S3-04", f"{key}:test_case")
        if _arg_num(args, "start_timeout_ms") != 5000.0:
            return _fail("S3-04", f"{key}:start_timeout")
        if _arg_num(args, "finish_timeout_ms") != 15000.0:
            return _fail("S3-04", f"{key}:finish_timeout")
        if _arg_num(args, "sample_step_ms") != 250.0:
            return _fail("S3-04", f"{key}:sample_step")

        jrows = job["rows"]
        _seq04 = (idx["enq"].get(job.get("start_id") or "") or {}).get("_seq")
        _cb_reqs_04.append((_seq04 if isinstance(_seq04, int) else 0, jrows))
        if _has_negative_dtsum(jrows):
            return _fail("S3-04", f"{key}:negative_dtsum")
        if not jrows:
            return _fail("S3-04", f"{key}:empty")
        for row in jrows:
            stance = _num(row, "stance_idx")
            hands = _num(row, "hands_empty_b")
            foreign = _num(row, "foreign_cb_events_n")
            if None in (stance, hands, foreign):
                return _miss("S3-04", f"{key}:missing_columns")
            if stance != 0.0 or hands != 1.0:
                return _miss("S3-04", f"{key}:precondition")
            if foreign != 0.0:
                return _fail("S3-04", f"{key}:foreign_callback")
            if _text(row, "observed_end_cause") == "observer_missing":
                return _miss("S3-04", f"{key}:observer_missing")

        scen_actor = by_key[key][0].get("actor_id")
        if _arg_str(args, "actor_id") != scen_actor:
            return _fail("S3-04", f"{key}:actor_arg")

        req_seqs = set()
        for row in jrows:
            rq = _num(row, "req_seq_n")
            if rq is None or rq <= 0.0:
                return _miss("S3-04", f"{key}:missing_req_seq")
            req_seqs.add(rq)
            if _text(row, "emote_key") not in (None, key):
                return _fail("S3-04", f"{key}:row_key")
            exp_e = _num(row, "expected_emote_id")
            exp_c = _num(row, "expected_cmd_id")
            obs_e = _num(row, "observed_emote_id")
            if None in (exp_e, exp_c, obs_e):
                return _miss("S3-04", f"{key}:missing_ids")
            if exp_e != float(eid) or exp_c != float(cid):
                return _fail("S3-04", f"{key}:expected_ids")
            if obs_e > 0.0 and obs_e != float(eid):
                return _fail("S3-04", f"{key}:observed_ids")
        if len(req_seqs) != 1:
            return _fail("S3-04", f"{key}:req_seq_mismatch")

        req_pos = None
        for pos, row in enumerate(jrows):
            rt = _num(row, "req_tick_ms")
            sb = _started_b(row)
            ofc = _num(row, "on_finish_called_b")
            if sb is None or ofc is None:
                return _miss("S3-04", f"{key}:missing_columns")
            if rt is not None and rt > 0.0 and sb is False and ofc == 0.0:
                req_pos = pos
                break
        if req_pos is None:
            return _miss("S3-04", f"{key}:no_request_row")
        req_row = jrows[req_pos]
        req_tick = _num(req_row, "req_tick_ms")

        start_pos = None
        for pos, row in enumerate(jrows):
            sb = _started_b(row)
            if sb is None:
                return _miss("S3-04", f"{key}:missing_columns")
            if sb:
                start_pos = pos
                break
        if start_pos is None:
            return _fail("S3-04", f"{key}:never_started")
        start_cb = _num(jrows[start_pos], "cb_inst_id")
        start_tick = _num(jrows[start_pos], "start_tick_ms")

        finish_pos = None
        for pos, row in enumerate(jrows):
            ofc = _num(row, "on_finish_called_b")
            raw = _num(row, "raw_p_canceled_b")
            pend = _num(row, "exp_pending_id")
            cause = _text(row, "observed_end_cause")
            if None in (ofc, raw, pend, cause):
                return _miss("S3-04", f"{key}:missing_columns")
            if ofc == 1.0 and raw == 0.0 and cause == "cb_normal" and pend == 0.0 and _text(row, "emote_state") == "terminado":
                finish_pos = pos
                break
        if finish_pos is None:
            return _fail("S3-04", f"{key}:never_finished")
        finish_cb = _num(jrows[finish_pos], "cb_inst_id")
        finish_max = _num(jrows[finish_pos], "max_cb_inst_at_req_n")
        if None in (start_cb, finish_cb, finish_max):
            return _miss("S3-04", f"{key}:missing_callback")
        if finish_cb != start_cb:
            return _fail("S3-04", f"{key}:callback_changed")
        if _num(jrows[finish_pos], "anim_cmd_id") != float(cid):
            return _fail("S3-04", f"{key}:anim_cmd_changed")
        if _num(jrows[finish_pos], "observed_emote_id") != float(eid):
            return _fail("S3-04", f"{key}:observed_changed")
        if _text(jrows[finish_pos], "emote_key") not in (None, key):
            return _fail("S3-04", f"{key}:gesture_changed")
        if finish_cb <= finish_max:
            return _fail("S3-04", f"{key}:stale_callback")
        end_tick = _num(jrows[finish_pos], "end_tick_ms")
        if None in (req_tick, start_tick, end_tick):
            return _miss("S3-04", f"{key}:missing_ticks")
        # CX-05: una cancelacion pedida antes (o en el mismo tick) del fin
        # normal no cuenta como terminado. Solo mira hasta la fila de fin.
        for row in jrows[:finish_pos + 1]:
            cancel_b = _num(row, "cancel_requested_b")
            cancel_tick = _num(row, "cancel_req_tick_ms")
            if None in (cancel_b, cancel_tick):
                return _miss("S3-04", f"{key}:missing_columns")
            if cancel_b != 0.0 or (cancel_tick > 0.0 and cancel_tick <= end_tick):
                return _fail("S3-04", f"{key}:finished_after_cancel")
        if not (req_tick <= start_tick < end_tick):
            return _fail("S3-04", f"{key}:order")
        if start_tick - req_tick > 5000.0:
            return _fail("S3-04", f"{key}:start_too_late")
        if end_tick - start_tick > 15000.0:
            return _fail("S3-04", f"{key}:finish_too_late")
        if any(_text(row, "emote_state") == "terminado" and _num(row, "raw_p_canceled_b") != 0.0 for row in jrows):
            return _fail("S3-04", f"{key}:terminated_but_canceled")
    # r11-4/5: historia unica del contador, particionada por (peer, inst).
    _viol = _cb_check_for(scen_rows, idx, "S3-04")
    if _viol:
        _kind, _detail = _viol
        return _miss("S3-04", _detail) if _kind == "missing" else _fail("S3-04", _detail)
    return _pass("S3-04")


def _roam_aggregate(job, center):
    rows = job["rows"]
    if len(rows) < 2:
        return None, "too_few_rows"
    inc = _rows_strictly_increasing(rows, "dtsum_ms")
    if inc is None:
        return None, "missing_dtsum"
    if not inc:
        return None, "dtsum_not_growing"
    last_dtsum = _num(rows[-1], "dtsum_ms")
    if last_dtsum is None or last_dtsum < 600000.0:
        return None, "window_short"
    cx, cy, cz = center
    prev_pos = None
    path_sum = 0.0
    arrivals = 0
    last_arrival_wp = None
    observed_max = 0.0
    dests = set()
    for row in rows:
        x = _num(row, "x_m")
        y = _num(row, "y_m")
        z = _num(row, "z_m")
        mx = _num(row, "wp_x_m")
        mz = _num(row, "wp_z_m")
        if None in (x, y, z, mx, mz):
            return None, "missing_position"
        # Punto 13: llegadas y recorrido solo dentro de la ventana.
        dtsum = _num(row, "dtsum_ms")
        if dtsum is None:
            return None, "missing_dtsum"
        if dtsum > 600000.0:
            continue
        # D1/brief:88: d_tick = vector.Distance(pos, P0), 3D con la altura
        # real acreditada de P0 (nunca y=0).
        dc = _dist3(cx, cy, cz, x, y, z)
        if _boundary(dc):
            return None, "quantization_boundary"
        if dc > 15.0:
            return None, "outside_radius"
        observed_max = max(observed_max, dc)
        # Punto 10/brief:88: destinos en el anillo [0.35r, 0.75r] de P0,
        # alrededor del P0 leido y con tolerancia de float32 en el mapa.
        dring = _dist(mx, mz, cx, cz)
        if dring < 5.25 - RING_TOL_M or dring > 11.25 + RING_TOL_M:
            return None, "dest_outside_ring"
        dests.add((mx, mz))
        if prev_pos is not None:
            path_sum += _dist3(prev_pos[0], prev_pos[1], prev_pos[2], x, y, z)
        # D6: llegada en 3D contra (wp_x, y_P0, wp_z); wp_y_m no decide.
        dm = _dist3(x, y, z, mx, cy, mz)
        if _boundary(dm):
            return None, "quantization_boundary"
        if dm < 1.5:
            wp_key = (mx, mz)
            if wp_key != last_arrival_wp:
                arrivals += 1
                last_arrival_wp = wp_key
        prev_pos = (x, y, z)
    if path_sum < 40.0:
        return None, f"path_below_forty:{path_sum:.6f}"
    if arrivals < 4:
        return None, f"dest_below_four:{arrivals}"
    if path_sum <= 0.0:
        return None, "path_constant"
    return {
        "max_dist_tick_m": observed_max,
        "path_len_m": path_sum,
        "dest_reached_n": float(arrivals),
        "buildings_near_n": _num(rows[-1], "buildings_near_n"),
    }, ""


def _eval_s3_05(scen_rows, idx, fixtures, build=None):
    rows = [r for r in scen_rows if r.get("check") == "S3-05"]
    urban_rows = [r for r in rows if r.get("kind") == "roam_urban"]
    open_rows = [r for r in rows if r.get("kind") == "roam_open"]
    if len(urban_rows) != 1 or len(open_rows) != 1:
        return _miss("S3-05", "no_scenario")
    marks = (fixtures.get("marks") or {}).get("points") or {}
    centers = {
        "urban": marks.get("roam_urban_center") or {},
        "open": marks.get("roam_open_center") or {},
    }
    for name, point in centers.items():
        if not isinstance(point.get("x_m"), (int, float)) or not isinstance(point.get("z_m"), (int, float)):
            return _miss("S3-05", f"{name}:fixture_center")

    aggs = {}
    for name, srow in (("urban", urban_rows[0]), ("open", open_rows[0])):
        job, err = _job(idx, srow.get("start_op_id"), srow.get("page_op_ids"))
        if job is None:
            return _miss("S3-05", err)
        args = job["args"]
        if _arg_str(args, "mode") != "ROAM":
            return _fail("S3-05", f"{name}:mode")
        if _arg_num(args, "radius_m") != 15.0:
            return _fail("S3-05", f"{name}:radius")
        duration = _arg_num(args, "duration_ms")
        if duration != 600000.0:
            return _fail("S3-05", f"{name}:duration")
        if _arg_num(args, "sample_step_ms") != 5000.0:
            return _fail("S3-05", f"{name}:sample_step")
        if _job_not_done(job):
            return _miss("S3-05", f"{name}:job_not_done")
        if _has_negative_dtsum(job["rows"]):
            return _fail("S3-05", f"{name}:negative_dtsum")
        # Punto 9: una infraccion en cualquier fila no se olvida, y los
        # contadores acumulativos son no decrecientes entre filas.
        mono_cols = ("out_of_radius_ticks_n", "max_dist_tick_m", "path_len_m",
                     "dest_reached_n", "ticks_checked_n")
        prev_mono = {}
        for row in job["rows"]:
            o = _num(row, "out_of_radius_ticks_n")
            m = _num(row, "max_dist_tick_m")
            if o is not None and o > 0.0:
                return _fail("S3-05", f"{name}:out_of_radius_ticks")
            if m is not None and m > 15.0 and not _boundary(m):
                return _fail("S3-05", f"{name}:max_dist_tick")
            for col in mono_cols:
                v = _num(row, col)
                if v is None:
                    continue
                if col in prev_mono and v < prev_mono[col] - 1e-9:
                    return _fail("S3-05", f"{name}:counter_decreased:{col}")
                prev_mono[col] = v
        # Punto 6/D6: P0 completo de una lectura anterior al movimiento;
        # su X/Z se contrasta con el centro de la fixture.
        r_actor = _arg_str(args, "actor_id") or srow.get("actor_id")
        center_pos = _accredited_pos(idx, job, r_actor)
        if center_pos is None:
            return _miss("S3-05", f"{name}:missing_initial_position")
        fx, fz = float(centers[name]["x_m"]), float(centers[name]["z_m"])
        if _dist(center_pos[0], center_pos[2], fx, fz) > CENTER_TOL_M:
            return _miss("S3-05", f"{name}:center_mismatch")
        center = center_pos
        agg, aerr = _roam_aggregate(job, center)
        if agg is None:
            if aerr == "quantization_boundary":
                return _miss("S3-05", f"{name}:quantization_boundary")
            return _fail("S3-05", f"{name}:{aerr}")
        last_row = job["rows"][-1]
        ticks_checked = _num(last_row, "ticks_checked_n")
        out_ticks = _num(last_row, "out_of_radius_ticks_n")
        max_tick = _num(last_row, "max_dist_tick_m")
        if ticks_checked is None or out_ticks is None or max_tick is None:
            return _miss("S3-05", f"{name}:missing_tick_columns")
        if ticks_checked <= 0.0:
            return _miss("S3-05", f"{name}:ticks_not_checked")
        # MENOR21: ticks_checked cubre las muestras y max_dist no va por
        # debajo del maximo observado por el evaluador.
        if ticks_checked < len(job["rows"]):
            return _miss("S3-05", f"{name}:ticks_not_checked")
        if max_tick + MAX_DIST_EPS_M < agg["max_dist_tick_m"]:
            return _fail("S3-05", f"{name}:max_dist_below_observed")
        if _boundary(max_tick):
            return _miss("S3-05", f"{name}:quantization_boundary")
        if out_ticks > 0.0:
            return _fail("S3-05", f"{name}:out_of_radius_ticks")
        if max_tick > 15.0:
            return _fail("S3-05", f"{name}:max_dist_tick")
        buildings = agg.get("buildings_near_n")
        # D2: buildings_near_min=3 urbano se queda. Derivacion: brief:169
        # fija campo abierto como <3 edificios; brief:149 pide una "zona
        # con edificios", cuyo complemento es >=3 (fila 13 de la tabla del
        # brief: localizaciones globales con <3 son campo abierto). Si se
        # mide <3 en urbano, sigue siendo missing (precondicion no
        # acreditada); la fixture se acreditara en una diag real.
        point = centers[name]
        lo = point.get("buildings_near_min")
        hi = point.get("buildings_near_max")
        if buildings is None:
            return _miss("S3-05", f"{name}:missing_buildings")
        if name == "open":
            if buildings >= 3.0:
                return _miss("S3-05", "open:too_many_buildings")
        else:
            if isinstance(lo, (int, float)) and buildings < float(lo):
                return _miss("S3-05", "urban:not_enough_buildings")
            if isinstance(hi, (int, float)) and buildings > float(hi):
                return _miss("S3-05", "urban:too_many_buildings")
        _cc = _core_clock_status(job, _num(job["rows"][-1], "dtsum_ms"), build)
        if _cc == "missing":
            return _miss("S3-05", f"{name}:core_clock_missing")
        if _cc == "fail":
            return _fail("S3-05", f"{name}:core_clock_exceeded")
        aggs[name] = agg
    return _pass("S3-05")


def _reposo_acreditado(idx, peer, inst, actor_id, anchor_seq, anchor_pos,
                       anchor_ref=None):
    """Reposo acreditado (enmienda 24-nov, punto 3): otra lectura del
    mismo actor, al menos 500 ms de tick anterior a la lectura ancla y
    a <= 0,25 m de ella, sin ninguna orden de movimiento
    (act_behaviour_run) entre las dos. Las filas de un trabajo son
    lecturas de ese trabajo: su orden es anterior a ambas filas, no
    esta entre ellas. La lectura ancla se reconoce por identidad
    (misma fila del mismo trabajo u observacion: mismo seq y tick),
    nunca por coordenadas iguales a secas, y todas las lecturas
    intermedias del mismo actor, con tick estrictamente entre el de
    la lectura anterior del par y el del ancla, quedan a <= 0,25 m
    del ancla (aclaracion 24-nov, (i) y (ii))."""
    if not isinstance(anchor_seq, int) or anchor_pos is None:
        return False
    lecturas = []
    ordenes = []
    for op_id, enq in idx["enq"].items():
        seq = enq.get("_seq")
        if not isinstance(seq, int) or seq >= anchor_seq:
            continue
        if enq.get("peer") != peer or enq.get("inst") != inst:
            continue
        verb = enq.get("verb")
        if verb == "act_behaviour_run":
            if _arg_str(enq.get("args") or {}, "actor_id") != actor_id:
                continue
            ordenes.append(seq)
            term = _terminal_behaviour_job(idx, op_id, peer, inst)
            if term is None or not term["rows"]:
                continue
            if not isinstance(term.get("_last_page_seq"), int) or term["_last_page_seq"] >= anchor_seq:
                continue
            for row in term["rows"]:
                tick = _num(row, "tick_ms")
                pos = _pos3(row)
                if tick is not None and None not in pos:
                    lecturas.append((seq, tick, pos, True))
        elif verb == "act_observe":
            payload, _err = _done_payload(idx, op_id)
            if payload is None:
                continue
            tick = _num(payload["num"], "tick_ms")
            if tick is None:
                continue
            for row in payload["rows"]:
                if _text(row, "actor_id") != actor_id:
                    continue
                pos = (_num(row, "x_m"), _num(row, "y_m"), _num(row, "z_m"))
                if None not in pos:
                    lecturas.append((seq, tick, pos, False))
    for seq2, tick2, pos2, es_job2 in lecturas:
        if _dist3(*pos2, *anchor_pos) > 1e-6:
            continue
        if anchor_ref is not None and (seq2, tick2) != anchor_ref:
            continue
        for seq1, tick1, pos1, _es_job1 in lecturas:
            if tick2 - tick1 < 500.0:
                continue
            if _dist3(*pos1, *pos2) > COMBAT_DIST_TOL_M:
                continue
            entre = False
            for orden in ordenes:
                if orden == seq1:
                    continue
                if seq1 < orden < seq2 or (orden == seq2 and es_job2 and seq1 < orden):
                    entre = True
                    break
            if entre:
                continue
            alejada = False
            for _seq_m, tick_m, pos_m, _es_m in lecturas:
                if tick1 < tick_m < tick2 and _dist3(*pos_m, *anchor_pos) > COMBAT_DIST_TOL_M:
                    alejada = True
                    break
            if not alejada:
                return True
    return False


def _combat_stage_check(idx, job, fixtures, expected_dist, inf_point=None):
    """MEN11/brief:133,147: act_combat_stage done, mismo actor/instancia,
    args de la fixture, y filas atadas a su read (infected_id/faction)."""
    combat = (fixtures or {}).get("combat") or {}
    actor = _arg_str(job["args"], "actor_id")
    job_enq = idx["enq"].get(job.get("start_id") or "")
    job_seq = job_enq.get("_seq") if job_enq else None
    found = None
    found_enq = None
    for op_id, enq in idx["enq"].items():
        if enq.get("verb") != "act_combat_stage":
            continue
        if enq.get("inst") != job.get("inst"):
            continue
        if enq.get("peer") != job.get("peer"):
            continue
        # El escenario de combate es anterior al trabajo que lo usa.
        if isinstance(job_seq, int) and isinstance(enq.get("_seq"), int) and enq["_seq"] >= job_seq:
            continue
        a = enq.get("args") or {}
        if _arg_str(a, "actor_id") != actor:
            continue
        if _arg_str(a, "faction_key") != combat.get("faction_key"):
            continue
        if _arg_str(a, "infected_class") != combat.get("infected_class"):
            continue
        if expected_dist is not None and _arg_num(a, "dist_m") != float(expected_dist):
            continue
        payload, _err = _done_payload(idx, op_id)
        if payload is None:
            continue
        found = payload
        found_enq = enq
        break
    if found is None:
        return None, "no_combat_stage"
    # El read del escenario tiene que confirmar la distancia pedida y,
    # si la fixture fija el punto del infectado, su interposicion.
    init_dist = _num(found["num"], "init_dist_m")
    # r9-9 (Claude 10): distancia medida, no eco exacto.
    if expected_dist is not None:
        if init_dist is None:
            return None, "combat_stage_read"
        if abs(init_dist - float(expected_dist)) > COMBAT_DIST_TOL_M:
            if abs(init_dist - float(expected_dist)) < COMBAT_DIST_TOL_M + QUANT_POS_TOL_M:
                return None, "quantization_boundary"
            return False, "combat_stage_mismatch"
        # r10-8 (brief:133; r9 punto 9): coherencia obligatoria con la
        # ultima lectura valida del actor anterior al act_combat_stage,
        # con las mismas invalidaciones que P0. Sin ella, missing.
        _ix, _iz = _num(found["num"], "inf_x0_m"), _num(found["num"], "inf_z0_m")
        if _ix is None or _iz is None:
            return None, "combat_stage_read"
        _stage_seq = found_enq.get("_seq") if found_enq else None
        _vig = _posicion_vigente_con_ref(
            idx, job.get("peer"), job.get("inst"), actor,
            (_stage_seq, _num(found_enq, "t_ms") if found_enq else None,
             _num(job["meta"]["num"], "start_tick_ms")))
        if _vig is None:
            return None, "combat_stage_unanchored"
        _p0 = (_vig[1], _vig[2], _vig[3])
        _ref = (_vig[0], _vig[4])
        if not _reposo_acreditado(idx, job.get("peer"), job.get("inst"), actor, _stage_seq, _p0, _ref):
            return None, "combat_stage_unsettled"
        if abs(_dist(_p0[0], _p0[2], _ix, _iz) - init_dist) > COMBAT_DIST_TOL_M:
            if abs(_dist(_p0[0], _p0[2], _ix, _iz) - init_dist) < COMBAT_DIST_TOL_M + QUANT_POS_TOL_M:
                return None, "quantization_boundary"
            return False, "combat_stage_mismatch"
    if inf_point is not None:
        ix, iz = _num(found["num"], "inf_x0_m"), _num(found["num"], "inf_z0_m")
        if ix is None or iz is None:
            return None, "combat_stage_read"
        if _dist(ix, iz, float(inf_point[0]), float(inf_point[1])) > CENTER_TOL_M:
            return False, "combat_stage_mismatch"
    inf_id = found["str"].get("infected_id")
    faction = found["str"].get("faction_class")
    if not inf_id or not faction:
        return None, "combat_stage_read"
    for row in job["rows"]:
        rid = _text(row, "infected_id")
        rfc = _text(row, "faction_class")
        if rid not in (None, "") and rid != inf_id:
            return False, "combat_stage_mismatch"
        if rfc not in (None, "") and rfc != faction:
            return False, "combat_stage_mismatch"
    return True, ""


def _eval_s3_06(scen_rows, idx, fixtures=None):
    rows = [r for r in scen_rows if r.get("check") == "S3-06"]
    un_rows = [r for r in rows if r.get("kind") == "unreachable"]
    th_rows = [r for r in rows if r.get("kind") == "require_threat"]
    if len(un_rows) != 1 or len(th_rows) != 1:
        return _miss("S3-06", "no_scenario")

    for name, srow, threat in (("unreachable", un_rows[0], False), ("require_threat", th_rows[0], True)):
        job, err = _job(idx, srow.get("start_op_id"), srow.get("page_op_ids"))
        if job is None:
            return _miss("S3-06", err)
        args = job["args"]
        if _arg_str(args, "mode") != "ONCE":
            return _fail("S3-06", f"{name}:mode")
        if _arg_str(args, "threat_case") != ("require_threat" if threat else "none"):
            return _fail("S3-06", f"{name}:threat_case")
        if _arg_num(args, "reach_timeout_ms") != 15000.0:
            return _fail("S3-06", f"{name}:reach_timeout")
        jrows = job["rows"]
        if not jrows:
            return _fail("S3-06", f"{name}:empty")
        if _has_negative_dtsum(jrows):
            return _fail("S3-06", f"{name}:negative_dtsum")
        inc = _rows_strictly_increasing(jrows, "dtsum_ms")
        if inc is None:
            return _miss("S3-06", "missing_dtsum")
        if not inc:
            return _fail("S3-06", f"{name}:dtsum_not_growing")
        # brief:131-136/punto 12: paso contractual ONCE = 500; la
        # tolerancia del timeout sale solo de ese paso validado.
        if _arg_num(args, "sample_step_ms") != 500.0:
            return _fail("S3-06", f"{name}:sample_step")
        if _job_not_done(job):
            return _miss("S3-06", f"{name}:job_not_done")
        if threat:
            _pts = ((fixtures or {}).get("marks") or {}).get("points") or {}
            _inf = _pts.get("threat_infected") or {}
            _inf_pt = (_inf.get("x_m"), _inf.get("z_m")) if isinstance(_inf.get("x_m"), (int, float)) and isinstance(_inf.get("z_m"), (int, float)) else None
            sok, serr = _combat_stage_check(idx, job, fixtures, ((fixtures or {}).get("combat") or {}).get("dist_s2_m", 4.0), _inf_pt)
            if sok is None:
                return _miss("S3-06", f"require_threat:{serr}")
            if not sok:
                return _fail("S3-06", f"require_threat:{serr}")
        for row in jrows:
            if _text(row, "mark_state") == "en_marca":
                return _fail("S3-06", f"{name}:en_marca")
        marks = _ordered_marks_xz(job)
        if marks is None or len(marks) != 1:
            return _miss("S3-06", f"{name}:ordered_mark_missing")
        mx_order, mz_order = marks[0]
        # D6: la marca de amenaza esta en llano y su referencia de
        # altura es la y del P0 acreditado del actor del trabajo. La
        # inalcanzable es un punto en mar abierto (aclaracion del
        # 25-nov): sin altura de tierra, su distancia va en el plano.
        s_actor = _arg_str(args, "actor_id") or srow.get("actor_id")
        s_p0 = _accredited_pos(idx, job, s_actor)
        if s_p0 is None:
            return _miss("S3-06", f"{name}:missing_initial_position")
        mark_y = s_p0[1]
        # Punto 14: distancia cruda contra la marca en TODAS las filas;
        # <1.5 m en cualquiera es fail aunque la sonda no diga en_marca.
        # En llano va en 3D contra (x_M, y_P0, z_M); en mar, en el plano.
        for row in jrows:
            mx_r, mz_r = _num(row, "wp_x_m"), _num(row, "wp_z_m")
            if None in (mx_r, mz_r):
                return _miss("S3-06", f"{name}:missing_mark_position")
            if not _xz_close(mx_r, mz_r, mx_order, mz_order):
                return _fail("S3-06", f"{name}:mark_not_ordered")
            x, y, z = _pos3(row)
            if None in (x, y, z):
                return _miss("S3-06", f"{name}:missing_position")
            if threat:
                dm = _dist3(x, y, z, mx_order, mark_y, mz_order)
            else:
                dm = _dist(x, z, mx_order, mz_order)
            if _boundary(dm):
                return _miss("S3-06", f"{name}:quantization_boundary")
            if dm < 1.5:
                if _en_banda_cuantica_debajo(dm, 1.5):
                    return _miss("S3-06", f"{name}:quantization_boundary")
                return _fail("S3-06", f"{name}:en_marca")
        if fixtures is not None:
            points = (fixtures.get("marks") or {}).get("points") or {}
            pname = "threat_mark" if threat else "once_unreachable"
            point = points.get(pname) or {}
            if not isinstance(point.get("x_m"), (int, float)) or not isinstance(point.get("z_m"), (int, float)):
                return _miss("S3-06", f"{name}:fixture_mark_missing")
            if not _xz_close(mx_order, mz_order, float(point["x_m"]), float(point["z_m"])):
                return _fail("S3-06", f"{name}:ordered_mark_mismatch")
        last = jrows[-1]
        final_state = _text(last, "mark_state")
        if final_state not in ("no_alcanzada", "agotado"):
            return _fail("S3-06", f"{name}:final_state:{final_state}")
        lx, ly, lz = _pos3(last)
        if lx is None or ly is None or lz is None:
            return _miss("S3-06", f"{name}:missing_position")
        if threat:
            final_dist = _dist3(lx, ly, lz, mx_order, mark_y, mz_order)
        else:
            final_dist = _dist(lx, lz, mx_order, mz_order)
        if _boundary(final_dist):
            return _miss("S3-06", f"{name}:quantization_boundary")
        if final_dist < 1.5:
            if _en_banda_cuantica_debajo(final_dist, 1.5):
                return _miss("S3-06", f"{name}:quantization_boundary")
            return _fail("S3-06", f"{name}:en_marca")
        start_meta = _num(job["meta"]["num"], "start_tick_ms")
        last_tick = _num(last, "tick_ms")
        if start_meta is None or last_tick is None:
            return _miss("S3-06", f"{name}:missing_ticks")
        step_ms = 500.0  # paso ya validado arriba
        if last_tick - start_meta > 15000.0 + step_ms:
            return _fail("S3-06", f"{name}:timeout_exceeded")
        if threat:
            seen = False
            for pos, row in enumerate(jrows):
                x, y, z = _pos3(row)
                tick = _num(row, "tick_ms")
                if x is None or y is None or z is None or tick is None:
                    return _miss("S3-06", "missing_columns")
                dm = _dist3(x, y, z, mx_order, mark_y, mz_order)
                if dm < 1.5:
                    continue
                if _boundary(dm):
                    return _miss("S3-06", "quantization_boundary")
                active = _active_combat_b(jrows, pos)
                if active is None:
                    return _miss("S3-06", "missing_combat_columns")
                if active:
                    seen = True
                    break
            if not seen:
                return _miss("S3-06", "require_threat:no_active_combat")
    return _pass("S3-06")


def _eval_s3_07(scen_rows, idx, fixtures=None):
    rows = [r for r in scen_rows if r.get("check") == "S3-07" and r.get("kind") == "require_combat"]
    if len(rows) != 1:
        return _miss("S3-07", "no_scenario")
    job, err = _job(idx, rows[0].get("start_op_id"), rows[0].get("page_op_ids"))
    if job is None:
        return _miss("S3-07", err)
    args = job["args"]
    if _arg_str(args, "test_case") != "require_combat":
        return _fail("S3-07", "test_case")
    _ekey7 = _arg_str(args, "emote_key")
    # r9-6: emote_key es obligatorio (brief:117).
    if _ekey7 is None:
        return _fail("S3-07", "emote_key_missing")
    if _ekey7 not in APPROVED_EMOTES:
        return _fail("S3-07", "unknown_emote_key")
    if _arg_num(args, "combat_wait_ms") != 5000.0:
        return _fail("S3-07", "combat_wait")
    if _arg_num(args, "start_timeout_ms") != 5000.0:
        return _fail("S3-07", "start_timeout")
    # brief:139-143/punto 12: paso de gestos = 250, validado.
    if _arg_num(args, "sample_step_ms") != 250.0:
        return _fail("S3-07", "sample_step")
    step = 250.0
    if _job_not_done(job):
        return _miss("S3-07", "job_not_done")
    sok, serr = _combat_stage_check(idx, job, fixtures, ((fixtures or {}).get("combat") or {}).get("dist_s5_m", 2.5))
    if sok is None:
        return _miss("S3-07", serr)
    if not sok:
        return _fail("S3-07", serr)
    jrows = job["rows"]
    if not jrows:
        return _fail("S3-07", "empty")
    if _has_negative_dtsum(jrows):
        return _fail("S3-07", "negative_dtsum")
    req_pos = None
    for pos, row in enumerate(jrows):
        req_tick = _num(row, "req_tick_ms")
        tick = _num(row, "tick_ms")
        obs_tick = _num(row, "combat_obs_tick_ms")
        if None in (req_tick, tick, obs_tick):
            return _miss("S3-07", "missing_columns")
        if req_tick > 0.0 and obs_tick == tick and 0.0 <= req_tick - tick <= step:
            req_pos = pos
            break
    if req_pos is None:
        return _miss("S3-07", "no_request_row")
    active = _active_combat_b(jrows, req_pos)
    if active is None:
        return _miss("S3-07", "missing_combat_columns")
    if not active:
        return _miss("S3-07", "combat_not_active_at_request")
    if any(_text(row, "emote_state") == "terminado" for row in jrows):
        return _fail("S3-07", "terminated_under_combat")
    # Punto 11: "terminado" se decide por el OnFinish crudo, no la etiqueta.
    for row in jrows:
        if _num(row, "on_finish_called_b") == 1.0 and (
                _num(row, "raw_p_canceled_b") == 0.0
                or _text(row, "observed_end_cause") == "cb_normal"):
            return _fail("S3-07", "terminated_under_combat")
    # r11-6 (brief:171; r10-5): todo callback iniciado necesita su
    # OnFinish(true) en su ULTIMA fila con started_b=1 o despues; un
    # callback que termina y vuelve a estar en curso no queda cerrado
    # por el primer fin. En la rama con inicio, la ultima fila tampoco
    # puede tener un callback activo.
    last_started = {}
    for pos, row in enumerate(jrows):
        sb = _started_b(row)
        if sb is None:
            return _miss("S3-07", "missing_columns")
        if sb:
            last_started[_num(row, "cb_inst_id")] = pos
    started = [(pos, cb) for cb, pos in last_started.items()]
    if started:
        _playing = _num(jrows[-1], "em_is_playing_b")
        _present = _num(jrows[-1], "em_cb_present_b")
        if _playing is None or _present is None:
            return _miss("S3-07", "missing_columns")
        if _playing != 0.0 or _present != 0.0:
            return _miss("S3-07", "started_without_finish")
        for spos, scb in started:
            finished = False
            for row in jrows[spos:]:
                if (_num(row, "on_finish_called_b") == 1.0
                        and _num(row, "raw_p_canceled_b") == 1.0
                        and _text(row, "observed_end_cause") == "cb_canceled"
                        and (scb is None or _num(row, "cb_inst_id") == scb)):
                    finished = True
                    break
            if not finished:
                return _miss("S3-07", "started_without_finish")
    else:
        if _num(jrows[-1], "em_is_playing_b") != 0.0 or _num(jrows[-1], "em_cb_present_b") != 0.0:
            return _miss("S3-07", "no_start_but_playing")
    accepted = [row for row in jrows if _text(row, "emote_state") in ("rechazado", "agotado", "cancelado")]
    if not accepted:
        return _fail("S3-07", "no_rejected_or_exhausted_state")
    if _num(accepted[-1], "raw_p_canceled_b") == 0.0:
        return _fail("S3-07", "raw_p_canceled_zero")
    # r11-5: S3-07 tambien entra en la historia unica del contador.
    _viol = _cb_check_for(scen_rows, idx, "S3-07")
    if _viol:
        _kind, _detail = _viol
        return _miss("S3-07", _detail) if _kind == "missing" else _fail("S3-07", _detail)
    return _pass("S3-07")


def _merge_case(idx, srow):
    job, err = _job(idx, srow.get("start_op_id"), srow.get("page_op_ids"))
    if job is None:
        return None, err
    post = None
    if srow.get("post_watch_page_op_ids"):
        post, perr = _job(idx, srow.get("post_watch_start_op_id"), srow.get("post_watch_page_op_ids"))
        if post is None:
            return None, perr
    all_rows = list(job["rows"]) + (list(post["rows"]) if post else [])
    reqs = set()
    for row in all_rows:
        rq = _num(row, "req_seq_n")
        if rq is None:
            return None, "missing_req_seq"
        if rq > 0.0:
            reqs.add(rq)
    if len(reqs) != 1:
        return None, "req_seq_mismatch"
    req = next(iter(reqs))
    # Punto 12: las filas con otro req_seq_n (incluido 0) no se descartan
    # en silencio; quedan como filas ajenas para quien las juzgue.
    foreign = [row for row in all_rows if _num(row, "req_seq_n") != req]
    rows = [row for row in all_rows if _num(row, "req_seq_n") == req]
    rows.sort(key=lambda r: (_num(r, "tick_ms") or 0.0, _num(r, "seq_n") or 0.0))
    all_rows.sort(key=lambda r: (_num(r, "tick_ms") or 0.0, _num(r, "seq_n") or 0.0))
    return {"job": job, "post": post, "req": req, "rows": rows,
            "all_rows": all_rows, "foreign_rows": foreign}, ""


def _first_pos(rows, key, positive=True):
    for pos, row in enumerate(rows):
        val = _num(row, key)
        if val is None:
            return None
        if (val > 0.0) if positive else (val < 0.0):
            return pos
    return None


def _cancel_positions(rows):
    cancel_pos = None
    cleanup_pos = None
    for pos, row in enumerate(rows):
        cr = _num(row, "cancel_req_tick_ms")
        cl = _num(row, "cleanup_tick_ms")
        if cr is None or cl is None:
            return None, None, "missing_cancel_columns"
        if cancel_pos is None and cr > 0.0:
            cancel_pos = pos
        if cleanup_pos is None and cl > 0.0:
            cleanup_pos = pos
    return cancel_pos, cleanup_pos, ""


def _stop_check(idx, srow, job, kind=None):
    if kind == "never_starts":
        # Brief §2.3/§4: never_starts no recibe job_stop; el trabajo sigue en
        # "running", vigila post_watch_ms y cierra en "done".
        state = job["meta"]["str"].get("state")
        if state in ("failed", "expired"):
            return None, "job_failed_or_expired"
        if state != "done":
            return False, "job_not_done"
        end_tick = _num(job["meta"]["num"], "end_tick_ms")
        if end_tick is not None:
            for row in job["rows"]:
                tick = _num(row, "tick_ms")
                if tick is not None and tick > end_tick:
                    return False, "rows_changed_after_stop"
        return True, ""
    if kind in ("interrupt_between_samples", "stale_callback_isolation"):
        # Brief §4 S4: estos casos no reciben job_stop; cierran en "done".
        state = job["meta"]["str"].get("state")
        if state in ("failed", "expired"):
            return None, "job_failed_or_expired"
        if state != "done":
            return False, "job_not_done"
        end_tick = _num(job["meta"]["num"], "end_tick_ms")
        if end_tick is not None:
            for row in job["rows"]:
                tick = _num(row, "tick_ms")
                if tick is not None and tick > end_tick:
                    return False, "rows_changed_after_stop"
        return True, ""
    op_id = srow.get("stop_op_id")
    enq = idx["enq"].get(op_id) if isinstance(op_id, str) else None
    if enq is None:
        return None, "stop_no_enq"
    if enq.get("verb") != "job_stop":
        return False, "stop_verb"
    if enq.get("peer") != job.get("peer") or enq.get("inst") != job.get("inst"):
        return False, "stop_peer_or_inst"
    if _arg_str(enq.get("args") or {}, "job") != job.get("start_id"):
        return False, "stop_job"
    body, _ev, tech = _result(idx, op_id)
    if body is None:
        return None, tech
    if body.get("status") != "done":
        return False, "stop_status:" + str(body.get("status"))
    if body.get("reason") not in ("", None):
        return False, "stop_reason:" + str(body.get("reason"))
    # Punto 7: el acuse (DSBX_QA_Probe.c:1656) es obligatorio, con sus
    # tres campos: job, estado y rows_total_n coincidentes.
    ack = _unpack_read(body)
    if ack is None:
        return False, "stop_ack_missing"
    if ack["str"].get("job") != job.get("start_id"):
        return False, "stop_ack_mismatch:job"
    if ack["str"].get("state") != "stopped":
        return False, "stop_ack_mismatch:state"
    ack_total = ack["num"].get("rows_total_n")
    if ack_total is None or float(ack_total) != float(len(job["rows"])):
        return False, "stop_ack_mismatch:rows_total"
    state = job["meta"]["str"].get("state")
    if state in ("failed", "expired"):
        return None, "job_failed_or_expired"
    if state != "stopped":
        return None, "job_not_stopped"
    # Correspondencia del nucleo: recv_ms del resultado del job_stop,
    # end_tick_ms y onjobend_tick_ms del job_read (mismo reloj del peer).
    recv_ms = _num(body, "recv_ms")
    if recv_ms is None:
        payload = _unpack_read(body)
        recv_ms = _num(payload["num"], "recv_ms") if payload is not None else None
    if recv_ms is None:
        return None, "stop_recv_missing"
    end_tick = _num(job["meta"]["num"], "end_tick_ms")
    onjobend = _num(job["meta"]["num"], "onjobend_tick_ms")
    if end_tick is None or onjobend is None:
        return None, "stop_ticks_missing"
    for row in job["rows"]:
        tick = _num(row, "tick_ms")
        if tick is not None and tick > end_tick:
            return False, "rows_changed_after_stop"
        cr = _num(row, "cancel_req_tick_ms")
        if cr is not None and cr > 0.0:
            return False, "cancel_in_stopped_job"
    return True, ""


def _stop_chain(idx, srow, job, merged_rows):
    """Cadena recv<=end<=cancel_req<=onjobend y post_stop_watch posterior."""
    body, _ev, tech = _result(idx, srow.get("stop_op_id"))
    if body is None:
        return None, tech
    recv_ms = _num(body, "recv_ms")
    if recv_ms is None:
        payload = _unpack_read(body)
        recv_ms = _num(payload["num"], "recv_ms") if payload is not None else None
    end_tick = _num(job["meta"]["num"], "end_tick_ms")
    onjobend = _num(job["meta"]["num"], "onjobend_tick_ms")
    if recv_ms is None or end_tick is None or onjobend is None:
        return None, "stop_ticks_missing"
    cancel_tick = None
    for row in merged_rows:
        cr = _num(row, "cancel_req_tick_ms")
        if cr is not None and cr > 0.0:
            cancel_tick = cr
            break
    if cancel_tick is None:
        return False, "no_cancel_row"
    if not (recv_ms <= end_tick <= cancel_tick <= onjobend):
        return False, "stop_chain"
    return True, ""


def _actor_substituted(idx, job, case, arg_actor):
    """r11-7: sustitucion del actor en toda la ventana de identidad.

    La ventana va del arranque del trabajo al fin de su
    ``post_stop_watch`` (el ultimo ``tick_ms`` de su coleccion
    terminal); en ``never_starts`` la vigilancia es el propio trabajo
    o su ``post_stop_watch`` posterior del mismo actor. Un
    ``act_reset`` aceptado, o un ``act_scene_apply`` que recrea al
    actor, entre el arranque y el arranque de la vigilancia (orden
    del bridge) o ejecutado dentro de la ventana, invalida la
    quietud del actor original.

    r12-4 (brief:151): la ejecucion se mide con el ``tick_ms`` que la
    propia orden devuelve, que va en el reloj del servidor. Una
    ejecucion acreditada despues del cierre de la vigilancia veta a
    la orden, aunque su encolado en el puente cayera dentro de la
    ventana en el otro reloj; una ejecucion dentro de la ventana
    acredita la sustitucion aunque el encolado cayera fuera. La
    ventana se cierra en el ultimo ``tick_ms`` de la coleccion
    terminal de la vigilancia, leida al cierre."""
    job_seq = (idx["enq"].get(job.get("start_id") or "") or {}).get("_seq")
    if not isinstance(job_seq, int):
        return False
    watch = case.get("post")
    if watch is None:
        best_seq = None
        for oid, enq in idx["enq"].items():
            seq = enq.get("_seq")
            if not isinstance(seq, int) or seq <= job_seq:
                continue
            if enq.get("verb") != "act_emote_run":
                continue
            if enq.get("peer") != job.get("peer") or enq.get("inst") != job.get("inst"):
                continue
            if _arg_str(enq.get("args") or {}, "test_case") != "post_stop_watch":
                continue
            if _arg_str(enq.get("args") or {}, "actor_id") != arg_actor:
                continue
            payload, _err = _done_payload(idx, oid)
            if payload is None:
                continue
            cand = _terminal_behaviour_job(idx, oid, job.get("peer"), job.get("inst"))
            if cand is not None and (best_seq is None or seq < best_seq):
                best_seq = seq
                watch = cand
    watch_rows = list(watch["rows"]) if watch is not None else list(job["rows"])
    ticks = [t for t in (_num(r, "tick_ms") for r in watch_rows) if t is not None]
    last_tick = max(ticks) if ticks else None
    start_tick = _num(job["meta"]["num"], "start_tick_ms")
    watch_seq = None
    if watch is not None:
        watch_seq = (idx["enq"].get(watch.get("start_id") or "") or {}).get("_seq")
    # La busqueda queda acotada por el cierre acreditado por la
    # lectura terminal de la vigilancia: su ultimo tick_ms, en el
    # reloj del servidor, es el fin de la ventana de ejecucion.
    for oid, enq in idx["enq"].items():
        seq = enq.get("_seq")
        if not isinstance(seq, int) or seq <= job_seq:
            continue
        if enq.get("peer") != job.get("peer") or enq.get("inst") != job.get("inst"):
            continue
        verb = enq.get("verb")
        if verb not in ("act_reset", "act_scene_apply"):
            continue
        payload, _err = _done_payload(idx, oid)
        if payload is None:
            continue
        if verb == "act_scene_apply":
            actors = _arg_col_values(enq.get("args") or {}, "actor_id")
            if not actors or arg_actor not in actors:
                continue
        between = isinstance(watch_seq, int) and job_seq < seq < watch_seq
        exec_tick = _num(payload["num"], "tick_ms")
        # Una ejecucion acreditada despues del cierre veta a la
        # orden: ni su encolado dentro de la ventana la sustituye.
        if exec_tick is not None and last_tick is not None and exec_tick > last_tick:
            continue
        during = (exec_tick is not None and start_tick is not None and last_tick is not None
                  and start_tick <= exec_tick <= last_tick)
        enq_t = _num(enq, "t_ms")
        enqueued = (enq_t is not None and start_tick is not None and last_tick is not None
                    and start_tick <= enq_t <= last_tick)
        if between or during or enqueued:
            return True
    return False


def _case_link_check(idx, srow, case, kind):
    """test_case del trabajo, post_stop_watch posterior y mismo actor."""
    job = case["job"]
    if _arg_str(job["args"], "test_case") != kind:
        return False, "test_case_mismatch"
    scen_actor = srow.get("actor_id")
    arg_actor = _arg_str(job["args"], "actor_id")
    if scen_actor is not None and arg_actor is not None and scen_actor != arg_actor:
        return False, "actor_arg_mismatch"
    if kind in ("cancel_before_start", "cancel_after_start", "never_starts"):
        if _actor_substituted(idx, job, case, arg_actor):
            return None, "actor_substituted"
    if kind in ("cancel_before_start", "cancel_after_start"):
        post = case.get("post")
        if post is None:
            return None, "no_post_stop_watch"
        if _arg_str(post["args"], "test_case") != "post_stop_watch":
            return False, "post_test_case_mismatch"
        # MEN14: post_stop_watch en la misma instancia/peer que el detenido.
        if post.get("inst") != job.get("inst") or post.get("peer") != job.get("peer"):
            return False, "post_not_same_instance"
        if arg_actor is not None and _arg_str(post["args"], "actor_id") != arg_actor:
            return False, "post_actor_mismatch"
        end_tick = _num(job["meta"]["num"], "end_tick_ms")
        post_start = _num(post["meta"]["num"], "start_tick_ms")
        if end_tick is None or post_start is None:
            return None, "post_ticks_missing"
        if post_start <= end_tick:
            return False, "post_not_after_stop"
        # r10-9: si entre el trabajo detenido y su post_stop_watch un
        # act_reset o un act_scene_apply aceptados vuelven a crear al
        # actor, la evidencia no acredita la quietud del original.
        _job_seq = (idx["enq"].get(job.get("start_id") or "") or {}).get("_seq")
        _post_seq = (idx["enq"].get(post.get("start_id") or "") or {}).get("_seq")
        if isinstance(_job_seq, int) and isinstance(_post_seq, int):
            for _oid, _enq in idx["enq"].items():
                _s = _enq.get("_seq")
                if not isinstance(_s, int) or not (_job_seq < _s < _post_seq):
                    continue
                if _enq.get("peer") != job.get("peer") or _enq.get("inst") != job.get("inst"):
                    continue
                _verb = _enq.get("verb")
                if _verb not in ("act_reset", "act_scene_apply"):
                    continue
                _pl, _e = _done_payload(idx, _oid)
                if _pl is None:
                    continue
                if _verb == "act_reset":
                    return None, "actor_substituted"
                _actors = _arg_col_values(_enq.get("args") or {}, "actor_id")
                if _actors and arg_actor in _actors:
                    return None, "actor_substituted"
        chain_ok, cerr = _stop_chain(idx, srow, job, case["rows"])
        if chain_ok is not True:
            return chain_ok, cerr
    return True, ""


def _identity_check(rows, kind, expected=None):
    """Identidad del callback anclada al enq y al catalogo (punto 6).

    expected=(emote_id, cmd_id) del emote_key ordenado. Las filas de
    OnFinish, limpieza y seguimiento del callback iniciado llevan
    cb_inst_id>0 igual al iniciado y observed/anim iguales a los
    esperados; un 0 o ausente nunca certifica un fin.
    """
    started = None
    for row in rows:
        cb = _num(row, "cb_inst_id")
        mx = _num(row, "max_cb_inst_at_req_n")
        obs = _num(row, "observed_emote_id")
        exp = _num(row, "expected_emote_id")
        acmd = _num(row, "anim_cmd_id")
        ecmd = _num(row, "expected_cmd_id")
        ofc = _num(row, "on_finish_called_b")
        if expected is not None:
            eid, cid = expected
            if exp is not None and exp not in (0.0,) and exp != float(eid):
                return False, "gesture_changed"
            if ecmd is not None and ecmd not in (0.0,) and ecmd != float(cid):
                return False, "gesture_changed"
        if started is None:
            if cb is not None and mx is not None and cb > mx and cb >= 1.0 and mx >= 0.0:
                # El gesto iniciado tiene que ser el del catalogo.
                if expected is not None:
                    if exp != float(expected[0]) or ecmd != float(expected[1]):
                        return False, "gesture_changed"
                    if obs is not None and obs != float(expected[0]):
                        return False, "observed_changed"
                    if acmd is not None and acmd != float(expected[1]):
                        return False, "anim_cmd_changed"
                started = (cb, exp, ecmd)
                continue
            if ofc == 1.0 and cb is not None and mx is not None and 0.0 < cb <= mx:
                return False, "stale_callback_finish"
            # Punto 10: un fin con cb_inst_id=0 o max=-1 no es de nadie;
            # tampoco puede atribuirse a la peticion vigente.
            if ofc == 1.0 and (cb == 0.0 or (mx is not None and mx < 0.0)):
                return False, "stale_callback_finish"
            continue
        # Ya iniciado: filas de fin/limpieza/seguimiento exigen identidad.
        state = _text(row, "emote_state")
        cleanup = _num(row, "cleanup_tick_ms")
        # Un "terminado" espurio lo juzga la rama del caso (detail
        # terminated); aqui se exige identidad en fin/cancel/limpieza/post.
        is_finish_row = (state != "terminado"
                         and (ofc == 1.0 or (cleanup is not None and cleanup > 0.0)
                              or state == "cancelado"))
        if is_finish_row:
            if not cb or cb != started[0]:
                return False, "callback_identity_missing"
            eid = float(expected[0]) if expected is not None else started[1]
            cid = float(expected[1]) if expected is not None else started[2]
            if obs is None or obs == 0.0 or obs != eid:
                return False, "callback_identity_missing"
            if acmd is None or acmd == 0.0 or acmd != cid:
                return False, "callback_identity_missing"
        else:
            if cb is not None and cb > 0.0 and cb != started[0]:
                return False, "callback_changed"
            if obs is not None and obs > 0.0 and started[1] is not None and obs != started[1]:
                return False, "observed_changed"
            if acmd is not None and acmd != 0.0 and started[2] is not None and acmd != started[2]:
                return False, "anim_cmd_changed"
    return True, ""


def _eval_s3_08(scen_rows, idx):
    rows = [r for r in scen_rows if r.get("check") == "S3-08"]
    if not rows:
        return _miss("S3-08", "no_scenario")

    unknown = [r for r in rows if r.get("kind") == "unknown_emote"]
    if len(unknown) != 1:
        return _miss("S3-08", "no_unknown_emote")
    # MEN13: el unknown_emote exige verbo act_emote_run y un emote_key
    # fuera del catalogo s3_emotes.json (brief:138).
    u_enq = idx["enq"].get(unknown[0].get("op_id") or "")
    if u_enq is None:
        return _miss("S3-08", "unknown_emote:no_enq")
    if u_enq.get("verb") != "act_emote_run":
        return _fail("S3-08", "unknown_emote:verb")
    u_key = _arg_str(u_enq.get("args") or {}, "emote_key")
    if not isinstance(u_key, str) or u_key in APPROVED_EMOTES:
        return _fail("S3-08", "unknown_emote:known_emote_key")
    ok, derr = _is_rejected(idx, unknown[0].get("op_id"), "unknown_emote")
    if ok is None:
        return _miss("S3-08", derr)
    if not ok:
        return _fail("S3-08", "unknown_emote:" + derr)

    kinds = ("cancel_before_start", "cancel_after_start", "interrupt_between_samples",
             "never_starts", "stale_callback_isolation")
    _cb_reqs_08 = []
    for kind in kinds:
        case_rows = [r for r in rows if r.get("kind") == kind]
        if len(case_rows) != 1:
            return _miss("S3-08", f"no_{kind}")
        case, err = _merge_case(idx, case_rows[0])
        if case is None:
            return _miss("S3-08", f"{kind}:{err}")
        _s08 = (idx["enq"].get(case["job"].get("start_id") or "") or {}).get("_seq")
        _cb_reqs_08.append((_s08 if isinstance(_s08, int) else 0, case["rows"]))
        if _has_negative_dtsum(case.get("all_rows") or case["rows"]):
            return _fail("S3-08", f"{kind}:negative_dtsum")
        stop_ok, serr = _stop_check(idx, case_rows[0], case["job"], kind)
        if stop_ok is None:
            return _miss("S3-08", f"{kind}:{serr}")
        if not stop_ok:
            return _fail("S3-08", f"{kind}:{serr}")
        link_ok, lerr = _case_link_check(idx, case_rows[0], case, kind)
        if link_ok is None:
            return _miss("S3-08", f"{kind}:{lerr}")
        if not link_ok:
            return _fail("S3-08", f"{kind}:{lerr}")
        # MEN15: el paso de muestreo de cada caso tambien se valida.
        _want_step = {"cancel_before_start": 250.0, "cancel_after_start": 250.0,
                      "interrupt_between_samples": 500.0, "never_starts": 250.0,
                      "stale_callback_isolation": 250.0}[kind]
        if _arg_num(case["job"]["args"], "sample_step_ms") != _want_step:
            return _fail("S3-08", f"{kind}:sample_step")
        _ekey = _arg_str(case["job"]["args"], "emote_key")
        _exp = APPROVED_EMOTES.get(_ekey) if isinstance(_ekey, str) else None
        id_ok, ierr = _identity_check(case["rows"], kind, _exp)
        if not id_ok:
            return _fail("S3-08", f"{kind}:{ierr}")
        jrows = case["rows"]
        if not jrows:
            return _fail("S3-08", f"{kind}:empty")
        cancel_pos, _cleanup_pos, cerr = _cancel_positions(jrows)
        if cerr:
            return _miss("S3-08", f"{kind}:{cerr}")
        # Punto 5/brief:145,172: stale_callback_isolation no pide fila de
        # cancelacion; un honesto que cierra done tras el evento ajeno pasa.
        if cancel_pos is None and kind != "stale_callback_isolation":
            return _miss("S3-08", f"{kind}:no_cancel_row")
        if kind in ("cancel_before_start", "never_starts") and cancel_pos == 0:
            return _miss("S3-08", f"{kind}:no_pre_cancel_rows")
        cancel_tick = _num(jrows[cancel_pos], "cancel_req_tick_ms") if cancel_pos is not None else None
        req_pos = _first_pos(jrows, "req_tick_ms")
        if kind == "stale_callback_isolation":
            req_tick = _num(jrows[req_pos], "req_tick_ms") if req_pos is not None else 0.0
        else:
            if req_pos is None:
                return _miss("S3-08", f"{kind}:no_request")
            req_tick = _num(jrows[req_pos], "req_tick_ms")
            if None in (cancel_tick, req_tick):
                return _miss("S3-08", f"{kind}:missing_ticks")

        if kind == "cancel_before_start":
            for row in jrows[:cancel_pos]:
                cp = _num(row, "can_play_emote_b")
                sb = _started_b(row)
                if cp is None or sb is None:
                    return _miss("S3-08", f"{kind}:missing_columns")
                if cp != 0.0:
                    return _miss("S3-08", f"{kind}:hands_not_blocked")
                if sb:
                    return _miss("S3-08", f"{kind}:started_before_cancel")
            if cancel_tick < req_tick:
                return _fail("S3-08", f"{kind}:cancel_before_request")
            if any(_num(row, "on_finish_called_b") == 1.0 for row in jrows):
                return _fail("S3-08", f"{kind}:on_finish_before_start")
            if any(_text(row, "emote_state") == "terminado" for row in jrows):
                return _fail("S3-08", f"{kind}:terminated")
            if not any(_text(row, "emote_state") == "cancelado" for row in jrows[cancel_pos:]):
                return _fail("S3-08", f"{kind}:not_canceled")

        elif kind == "cancel_after_start":
            pre = False
            for row in jrows[:cancel_pos]:
                sb = _started_b(row)
                st = _num(row, "start_tick_ms")
                if sb is None or st is None:
                    return _miss("S3-08", f"{kind}:missing_columns")
                if sb and st < cancel_tick:
                    pre = True
            if not pre:
                return _miss("S3-08", f"{kind}:not_started_before_cancel")
            end_ticks = [v for v in (_num(row, "end_tick_ms") for row in jrows) if v is not None and v > 0.0]
            if not end_ticks or max(end_ticks) <= cancel_tick:
                return _miss("S3-08", f"{kind}:no_end_after_cancel")
            good = False
            for row in jrows[cancel_pos:]:
                ofc = _num(row, "on_finish_called_b")
                raw = _num(row, "raw_p_canceled_b")
                cause = _text(row, "observed_end_cause")
                if None in (ofc, raw, cause):
                    return _miss("S3-08", f"{kind}:missing_columns")
                if ofc == 1.0 and raw == 1.0 and cause == "cb_canceled" and _text(row, "emote_state") == "cancelado":
                    good = True
                    break
            if not good:
                return _fail("S3-08", f"{kind}:callback_not_canceled")
            if any(_text(row, "emote_state") == "terminado" for row in jrows):
                return _fail("S3-08", f"{kind}:terminated")

        elif kind == "interrupt_between_samples":
            start_ticks = [v for v in (_num(row, "start_tick_ms") for row in jrows) if v is not None and v > 0.0]
            end_ticks = [v for v in (_num(row, "end_tick_ms") for row in jrows) if v is not None and v > 0.0]
            if not start_ticks or not end_ticks:
                return _miss("S3-08", f"{kind}:missing_ticks")
            start_tick = min(start_ticks)
            end_tick = max(end_ticks)
            periodic = []
            for row in jrows:
                if _text(row, "row_kind") != "periodic":
                    continue
                pseq = _num(row, "periodic_seq_n")
                tick = _num(row, "tick_ms")
                sb = _started_b(row)
                if pseq is None or tick is None or sb is None:
                    return _miss("S3-08", f"{kind}:missing_columns")
                periodic.append((pseq, tick, sb))
            found = False
            for i in range(len(periodic) - 1):
                p1, t1, s1 = periodic[i]
                p2, t2, s2 = periodic[i + 1]
                if p2 != p1 + 1.0:
                    continue
                if s1 is False and t1 < start_tick < cancel_tick <= end_tick < t2:
                    found = True
                    break
            if not found:
                return _miss("S3-08", f"{kind}:interruption_not_between_samples")
            good = False
            for row in jrows:
                ofc = _num(row, "on_finish_called_b")
                raw = _num(row, "raw_p_canceled_b")
                if None in (ofc, raw):
                    return _miss("S3-08", f"{kind}:missing_columns")
                if ofc == 1.0 and raw == 1.0 and _text(row, "emote_state") == "cancelado":
                    good = True
                    break
            if not good:
                return _fail("S3-08", f"{kind}:not_canceled")
            if any(_text(row, "emote_state") == "terminado" for row in jrows):
                return _fail("S3-08", f"{kind}:terminated")

        elif kind == "never_starts":
            for row in jrows[:cancel_pos]:
                cp = _num(row, "can_play_emote_b")
                sb = _started_b(row)
                if cp is None or sb is None:
                    return _miss("S3-08", f"{kind}:missing_columns")
                if cp != 0.0:
                    return _miss("S3-08", f"{kind}:hands_not_blocked")
                if sb:
                    return _miss("S3-08", f"{kind}:started")
            if cancel_tick - req_tick < 5000.0:
                return _fail("S3-08", f"{kind}:timeout_too_short")
            if not any(_text(row, "emote_state") == "agotado" for row in jrows[cancel_pos:]):
                return _fail("S3-08", f"{kind}:not_exhausted")
            if any(_text(row, "emote_state") == "terminado" for row in jrows):
                return _fail("S3-08", f"{kind}:terminated")

        else:  # stale_callback_isolation
            # Punto 10: ningun OnFinish crudo de la peticion nueva vale
            # como fin ajeno, lleve el cb_inst_id que lleve.
            for row in jrows:
                if _num(row, "on_finish_called_b") == 1.0:
                    return _fail("S3-08", f"{kind}:stale_callback_finish")
            if not any((_num(row, "foreign_cb_events_n") or 0.0) >= 1.0 for row in jrows):
                return _miss("S3-08", f"{kind}:no_foreign_callback")
            for row in jrows:
                sb = _started_b(row)
                if sb is None:
                    return _miss("S3-08", f"{kind}:missing_columns")
                if sb:
                    return _fail("S3-08", f"{kind}:stale_callback_attributed")
            if any(_text(row, "emote_state") == "terminado" for row in jrows):
                return _fail("S3-08", f"{kind}:terminated")
    _viol = _cb_check_for(scen_rows, idx, "S3-08")
    if _viol:
        _kind, _detail = _viol
        return _miss("S3-08", _detail) if _kind == "missing" else _fail("S3-08", _detail)
    return _pass("S3-08")


def _eval_s3_09(scen_rows, idx):
    rows = [r for r in scen_rows if r.get("check") == "S3-09"]
    if not rows:
        return _miss("S3-09", "no_scenario")
    kinds = ("never_starts", "cancel_before_start", "cancel_after_start")
    seen = set()
    for row in rows:
        kind = row.get("kind")
        if kind not in kinds:
            return _miss("S3-09", f"bad_kind:{kind}")
        seen.add(kind)
    if seen != set(kinds):
        return _miss("S3-09", "missing_case")

    _cb_reqs_09 = []
    for kind in kinds:
        case_rows = [r for r in rows if r.get("kind") == kind]
        if len(case_rows) != 1:
            return _miss("S3-09", f"duplicate_{kind}")
        case, err = _merge_case(idx, case_rows[0])
        if case is None:
            return _miss("S3-09", f"{kind}:{err}")
        _s09 = (idx["enq"].get(case["job"].get("start_id") or "") or {}).get("_seq")
        _cb_reqs_09.append((_s09 if isinstance(_s09, int) else 0, case["rows"]))
        if _has_negative_dtsum(case.get("all_rows") or case["rows"]):
            return _fail("S3-09", f"{kind}:negative_dtsum")
        stop_ok, serr = _stop_check(idx, case_rows[0], case["job"], kind)
        if stop_ok is None:
            return _miss("S3-09", f"{kind}:{serr}")
        if not stop_ok:
            return _fail("S3-09", f"{kind}:{serr}")
        link_ok, lerr = _case_link_check(idx, case_rows[0], case, kind)
        if link_ok is None:
            return _miss("S3-09", f"{kind}:{lerr}")
        if not link_ok:
            return _fail("S3-09", f"{kind}:{lerr}")
        _ekey = _arg_str(case["job"]["args"], "emote_key")
        _exp = APPROVED_EMOTES.get(_ekey) if isinstance(_ekey, str) else None
        id_ok, ierr = _identity_check(case["rows"], kind, _exp)
        if not id_ok:
            return _fail("S3-09", f"{kind}:{ierr}")
        # Punto 12: un gesto que vuelve a arrancar en filas ajenas
        # (req_seq_n distinto, incluido 0) tras la limpieza da fail.
        for row in case.get("foreign_rows") or []:
            if (_num(row, "em_is_playing_b") == 1.0
                    or _num(row, "em_cb_present_b") == 1.0
                    or (_num(row, "post_cleanup_cb_count_n") or 0.0) != 0.0
                    or (_num(row, "exp_pending_id") or 0.0) != 0.0):
                return _fail("S3-09", f"{kind}:gesture_restarted_after_cleanup")
        jrows = case["rows"]
        if kind == "never_starts":
            jrows = list(case["job"]["rows"])
            jrows.sort(key=lambda r: (_num(r, "tick_ms") or 0.0, _num(r, "seq_n") or 0.0))
        if not jrows:
            return _fail("S3-09", f"{kind}:empty")
        cancel_pos, cleanup_pos, cerr = _cancel_positions(jrows)
        if cerr:
            return _miss("S3-09", f"{kind}:{cerr}")
        if cancel_pos is None or cleanup_pos is None:
            return _miss("S3-09", f"{kind}:no_cancel_or_cleanup")
        if cleanup_pos < cancel_pos:
            return _fail("S3-09", f"{kind}:cleanup_before_cancel")
        cancel_tick = _num(jrows[cancel_pos], "cancel_req_tick_ms")
        cleanup_tick = _num(jrows[cleanup_pos], "cleanup_tick_ms")
        if None in (cancel_tick, cleanup_tick):
            return _miss("S3-09", f"{kind}:missing_ticks")
        if cleanup_tick < cancel_tick:
            return _fail("S3-09", f"{kind}:cleanup_before_cancel_tick")
        if cleanup_tick - cancel_tick > DRAIN_MAX_MS:
            return _fail("S3-09", f"{kind}:drain_too_long")
        # r9-5 (Sol 5): las filas con req_seq_n=0 (ajenas) tras la
        # limpieza tambien acreditan quietud completa.
        for row in case.get("foreign_rows") or []:
            ftick = _num(row, "tick_ms")
            if ftick is None or ftick < cleanup_tick:
                continue
            cp = _num(row, "can_play_emote_b")
            playing = _num(row, "em_is_playing_b")
            present = _num(row, "em_cb_present_b")
            pcc = _num(row, "post_cleanup_cb_count_n")
            pend = _num(row, "exp_pending_id")
            if None in (cp, playing, present, pcc, pend):
                return _miss("S3-09", f"{kind}:missing_columns")
            if cp != 1.0:
                return _miss("S3-09", f"{kind}:hands_still_blocked")
            if playing != 0.0:
                return _fail("S3-09", f"{kind}:emote_still_playing")
            if present != 0.0:
                return _fail("S3-09", f"{kind}:callback_still_present")
            if pcc != 0.0:
                return _fail("S3-09", f"{kind}:new_callback_in_quiet_window")
            if pend != 0.0:
                return _fail("S3-09", f"{kind}:pending_request_not_cleared")
        # r10-4 (brief:173,116-118,284): el paso de 250 ms + 1 frame se
        # exige en todas las filas que entran en la ventana, de
        # cleanup_tick a last_tick, sean de la peticion o ajenas, sobre
        # la misma coleccion que acredita la ventana. Una fila con
        # req_seq_n=0 no puede alargar la ventana: last_tick sale solo
        # de las filas de la peticion.
        _req_ticks = [t for t in (_num(r, "tick_ms") for r in jrows) if t is not None]
        _last_req_tick = max(_req_ticks) if _req_ticks else cleanup_tick
        _win_rows = sorted(
            (r for r in (case.get("all_rows") or jrows)
             if _num(r, "tick_ms") is not None
             and cleanup_tick <= _num(r, "tick_ms") <= _last_req_tick),
            key=lambda r: _num(r, "tick_ms"))
        _prev_tick = None
        for row in _win_rows:
            _tk = _num(row, "tick_ms")
            if _prev_tick is not None and _tk - _prev_tick > 250.0 + FRAME_MS:
                return _miss("S3-09", f"{kind}:quiet_sample_gap")
            _prev_tick = _tk
        for row in jrows[cancel_pos:]:
            pcc = _num(row, "post_cleanup_cb_count_n")
            if pcc is None:
                return _miss("S3-09", f"{kind}:missing_columns")
            if pcc != 0.0:
                return _fail("S3-09", f"{kind}:new_callback_after_cancel")
        for row in jrows[cleanup_pos:]:
            cp = _num(row, "can_play_emote_b")
            playing = _num(row, "em_is_playing_b")
            present = _num(row, "em_cb_present_b")
            pcc = _num(row, "post_cleanup_cb_count_n")
            pend = _num(row, "exp_pending_id")
            if None in (cp, playing, present, pcc, pend):
                return _miss("S3-09", f"{kind}:missing_columns")
            if cp != 1.0:
                return _miss("S3-09", f"{kind}:hands_still_blocked")
            if playing != 0.0:
                return _fail("S3-09", f"{kind}:emote_still_playing")
            if present != 0.0:
                return _fail("S3-09", f"{kind}:callback_still_present")
            if pcc != 0.0:
                return _fail("S3-09", f"{kind}:new_callback_in_quiet_window")
            if pend != 0.0:
                return _fail("S3-09", f"{kind}:pending_request_not_cleared")
        # r10-4: la ventana solo la alargan las filas de la peticion
        # (req_seq_n de la peticion); una fila con req_seq_n=0 no vale.
        last_tick = _last_req_tick if _req_ticks else None
        if last_tick is None:
            return _miss("S3-09", f"{kind}:missing_last_tick")
        if last_tick - cleanup_tick < QUIET_MIN_MS:
            return _fail("S3-09", f"{kind}:quiet_window_short")
    _viol = _cb_check_for(scen_rows, idx, "S3-09")
    if _viol:
        _kind, _detail = _viol
        return _miss("S3-09", _detail) if _kind == "missing" else _fail("S3-09", _detail)
    return _pass("S3-09")


def _fixture_text(fixtures_dir: Path, name: str):
    path = fixtures_dir / name
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return None


def _eval_s3_10(fixtures, fixtures_dir):
    actors = fixtures.get("actors")
    marks = fixtures.get("marks")
    emotes = fixtures.get("emotes")
    combat = fixtures.get("combat")
    if not all(isinstance(x, dict) for x in (actors, marks, emotes, combat)):
        return _miss("S3-10", "fixture_unavailable")

    for name in ("s3_actors_preset.json", "s3_marks.json", "s3_emotes.json"):
        text = _fixture_text(fixtures_dir, name)
        if text is None:
            return _miss("S3-10", f"missing_{name}")
        for marker in EXPANSION_MARKERS:
            if marker in text:
                return _fail("S3-10", f"{name}:expansion_marker:{marker}")

    catalog = emotes.get("catalog") or []
    got = {}
    for entry in catalog:
        key = entry.get("emote_key")
        eid = entry.get("emote_id")
        cid = entry.get("cmd_id")
        kind = entry.get("kind")
        if not isinstance(key, str) or not isinstance(eid, int) or not isinstance(cid, int) or kind != "onetime":
            return _fail("S3-10", "emote_entry_shape")
        got[key] = (eid, cid)
    if got != APPROVED_EMOTES:
        return _fail("S3-10", "emote_catalog_mismatch")

    props = actors.get("props") or []
    actor_list = actors.get("actors") or []
    if len(props) != 2 or len(actor_list) != 2:
        return _fail("S3-10", "actors_preset_counts")
    if {p.get("class") for p in props} != {"WoodenCrate", "Barrel_Green"}:
        return _fail("S3-10", "props_classes")
    chars = [a.get("character") for a in actor_list]
    if set(chars) != {"SurvivorM_Mirek", "SurvivorF_Eva"}:
        return _fail("S3-10", "actor_characters")
    expected_wardrobe = _fixture_wardrobe(actors)
    if expected_wardrobe is None:
        return _fail("S3-10", "actor_wardrobe_shape")
    for aid, entry in expected_wardrobe.items():
        slots = sorted(slot for slot, _item in entry["items"])
        if slots != sorted(["Headgear", "Body", "Legs", "Feet", "Back"]):
            return _fail("S3-10", f"actor_slots:{aid}")
        if len(entry["items"]) != 5:
            return _fail("S3-10", f"actor_item_count:{aid}")
    if expected_wardrobe.get("actor_1", {}).get("items") is not None:
        feet = [item for slot, item in expected_wardrobe["actor_1"]["items"] if slot == "Feet"]
        if feet != ["AthleticShoes_Black"]:
            return _fail("S3-10", "actor_1_feet")

    points = marks.get("points") or {}
    required = ("once_origin", "once_reachable", "once_unreachable_origin", "once_unreachable",
                "threat_origin", "threat_mark", "threat_infected", "loop_m0", "loop_m1",
                "roam_urban_center", "roam_open_center", "hold_origin")
    for name in required:
        if name not in points:
            return _fail("S3-10", f"mark_missing:{name}")
    for name, point in points.items():
        mode = point.get("mode")
        if mode not in ALLOWED_MODES:
            return _fail("S3-10", f"mark_mode:{name}")
        if not isinstance(point.get("x_m"), (int, float)) or not isinstance(point.get("z_m"), (int, float)):
            return _fail("S3-10", f"mark_coords:{name}")
    if marks["points"]["roam_open_center"].get("buildings_near_max", 2) >= 3:
        return _fail("S3-10", "roam_open_buildings")

    if combat.get("faction_key") != "qa_hostile":
        return _fail("S3-10", "combat_faction")
    if combat.get("infected_class") != "ZmbM_PatrolNormal_Autumn":
        return _fail("S3-10", "combat_infected")
    return _pass("S3-10")


def _eval_s3_11(scen_rows, idx):
    rows = [r for r in scen_rows if r.get("check") == "S3-11"]
    obs_rows = [r for r in rows if r.get("kind") == "observe_no_expansion"]
    apply_rows = [r for r in rows if r.get("kind") == "apply_props_only"]
    if len(obs_rows) != 1 or len(apply_rows) != 1:
        return _miss("S3-11", "no_scenario")
    obs_op = obs_rows[0].get("observe_op_id")
    obs_enq = idx["enq"].get(obs_op) if isinstance(obs_op, str) else None
    if obs_enq is None:
        return _miss("S3-11", "observe_no_enq")
    s8_inst = obs_enq.get("inst")
    server_insts = _hello_insts(idx, "server")
    if not isinstance(s8_inst, str) or s8_inst not in server_insts:
        return _miss("S3-11", "unknown_instance")
    restart_insts = set()
    for row in scen_rows:
        if row.get("check") != "S3-00" or row.get("kind") != "handshake":
            continue
        enq = idx["enq"].get(row.get("observe_op_id")) if isinstance(row.get("observe_op_id"), str) else None
        if enq is not None and isinstance(enq.get("inst"), str):
            restart_insts.add(enq["inst"])
    if s8_inst in restart_insts:
        return _miss("S3-11", "s8_not_new_instance")
    obs, err = _done_payload(idx, obs_op)
    if obs is None:
        return _miss("S3-11", err)
    if _num(obs["num"], "core_loaded_b") != 1.0:
        return _fail("S3-11", "core_not_loaded")
    if _num(obs["num"], "backend_available_b") != 0.0:
        return _fail("S3-11", "backend_still_available")
    if obs["str"].get("adapter_ver") != "":
        return _fail("S3-11", "adapter_ver_not_empty")

    for key in ("apply_op_id", "observe_op_id"):
        op_enq = idx["enq"].get(apply_rows[0].get(key)) if isinstance(apply_rows[0].get(key), str) else None
        if op_enq is None:
            return _miss("S3-11", f"{key}_no_enq")
        if op_enq.get("inst") != s8_inst:
            return _fail("S3-11", f"{key}_not_on_s8_instance")
    enq = idx["enq"].get(apply_rows[0].get("apply_op_id")) or {}
    args = enq.get("args") or {}
    if _arg_rows(args) != 0:
        return _fail("S3-11", "scene_has_actors")
    if _arg_num(args, "props_n") != 2.0:
        return _fail("S3-11", "props_arg")
    applied, err = _done_payload(idx, apply_rows[0].get("apply_op_id"))
    if applied is None:
        return _fail("S3-11", "apply:" + err)
    if _num(applied["num"], "created_props_n") != 2.0:
        return _fail("S3-11", "created_props")
    post, err = _done_payload(idx, apply_rows[0].get("observe_op_id"))
    if post is None:
        return _miss("S3-11", err)
    if _num(post["num"], "world_props_n") != 2.0:
        return _fail("S3-11", "world_props")
    return _pass("S3-11")


def _eval_s3_12(scen_rows, idx):
    rows = [r for r in scen_rows if r.get("check") == "S3-12"]
    lost_rows = [r for r in rows if r.get("kind") == "capability_lost"]
    noexp_rows = [r for r in rows if r.get("kind") == "no_expansion"]
    only_s7 = len(lost_rows) == 1 and len(noexp_rows) == 0
    if not only_s7 and (len(lost_rows) != 1 or len(noexp_rows) != 1):
        return _miss("S3-12", "no_scenario")
    s8_inst = None
    for row in scen_rows:
        if row.get("check") == "S3-11" and row.get("kind") == "observe_no_expansion":
            op = row.get("observe_op_id")
            enq = idx["enq"].get(op) if isinstance(op, str) else None
            if enq is not None and isinstance(enq.get("inst"), str):
                s8_inst = enq["inst"]
    # MEN12: S7 (capability_lost) va en la instancia de S0, con Expansion.
    s0_inst = None
    for row in scen_rows:
        if row.get("check") == "S3-00" and row.get("kind") == "handshake" and row.get("phase") == "S0_handshake":
            op = row.get("observe_op_id")
            enq = idx["enq"].get(op) if isinstance(op, str) else None
            if enq is not None and isinstance(enq.get("inst"), str):
                s0_inst = enq["inst"]
    pairs = [("capability_lost", lost_rows[0])]
    if noexp_rows:
        pairs.append(("no_expansion", noexp_rows[0]))
    for kind, srow in pairs:
        if kind == "capability_lost":
            for key in ("baseline_observe_op_id", "apply_op_id", "post_observe_op_id"):
                op = srow.get(key)
                enq = idx["enq"].get(op) if isinstance(op, str) else None
                if enq is None:
                    return _miss("S3-12", "capability_lost:no_enq")
                if s0_inst is None or enq.get("inst") != s0_inst:
                    return _miss("S3-12", "capability_lost:not_on_s0_instance")
            cbase, _cerr = _done_payload(idx, srow.get("baseline_observe_op_id"))
            if cbase is not None and _num(cbase["num"], "backend_available_b") != 1.0:
                return _miss("S3-12", "capability_lost:no_expansion_on_s0")
        if kind == "no_expansion":
            for key in ("baseline_observe_op_id", "apply_op_id", "post_observe_op_id"):
                op = srow.get(key)
                enq = idx["enq"].get(op) if isinstance(op, str) else None
                if enq is None:
                    return _miss("S3-12", "no_expansion:no_enq")
                if s8_inst is None or enq.get("inst") != s8_inst:
                    return _miss("S3-12", "no_expansion:not_on_s8_instance")
        base, err = _done_payload(idx, srow.get("baseline_observe_op_id"))
        if base is None:
            return _miss("S3-12", err)
        if _num(base["num"], "weather_frozen_b") != 1.0:
            return _miss("S3-12", f"{kind}:weather_not_frozen")
        enq = idx["enq"].get(srow.get("apply_op_id")) or {}
        args = enq.get("args") or {}
        if _arg_rows(args) is None or _arg_rows(args) < 1:
            return _fail("S3-12", f"{kind}:scene_without_actors")
        if _arg_num(args, "props_n") != 2.0:
            return _fail("S3-12", f"{kind}:props_arg")
        if kind == "capability_lost" and _arg_str(args, "cap_mode") != "drop_after_validate":
            return _fail("S3-12", "capability_lost:cap_mode")
        ok, derr = _is_rejected(idx, srow.get("apply_op_id"), "expansion_unavailable")
        if ok is None:
            return _miss("S3-12", derr)
        if not ok:
            return _fail("S3-12", f"{kind}:{derr}")
        post, err = _done_payload(idx, srow.get("post_observe_op_id"))
        if post is None:
            return _miss("S3-12", err)
        if _num(post["num"], "world_props_n") != 0.0 or _num(post["num"], "world_actors_n") != 0.0:
            return _fail("S3-12", f"{kind}:effects_after_reject")
        for key in ("last_op_spawned_props_ever_n", "last_op_spawned_actors_ever_n",
                    "last_op_deleted_objects_ever_n", "last_op_env_writes_ever_n"):
            if _num(post["num"], key) != 0.0:
                return _fail("S3-12", f"{kind}:counter_{key}")
        first_effect = _num(post["num"], "last_op_first_effect_tick_ms")
        if first_effect is None:
            return _miss("S3-12", f"{kind}:missing_first_effect")
        if first_effect != -1.0:
            return _fail("S3-12", f"{kind}:first_effect_before_reject")
        base_mut = _num(base["num"], "total_mutations_seq_n")
        post_mut = _num(post["num"], "total_mutations_seq_n")
        if base_mut is None or post_mut is None:
            return _miss("S3-12", f"{kind}:missing_mutations")
        if post_mut > base_mut:
            return _fail("S3-12", f"{kind}:mutations_incremented")
        if post_mut < base_mut:
            return _fail("S3-12", f"{kind}:mutations_decreased")
        for key in ("hour_n", "minute_n", "fog", "overcast", "rain"):
            b = _num(base["num"], key)
            p = _num(post["num"], key)
            if b is None or p is None or abs(b - p) > 1e-4:
                return _fail("S3-12", f"{kind}:ambient_changed_{key}")
        if kind == "capability_lost":
            seq = [_num(post["num"], key) for key in ("last_op_validate_tick_ms", "last_op_cap_drop_tick_ms",
                                                      "last_op_revalidate_tick_ms", "last_op_reject_tick_ms")]
            if any(v is None for v in seq):
                return _miss("S3-12", "missing_stage_ticks")
            if not (0.0 < seq[0] <= seq[1] <= seq[2] <= seq[3]):
                return _fail("S3-12", "stage_order")
    if only_s7:
        return _miss("S3-12", "s8_not_run")
    return _pass("S3-12")


def _actor_resource_checks(scen_rows, idx):
    """Devuelve (hay_solape, motivo). El actor sale de args.actor_id del enq.

    Punto 8: actor y recurso se validan desde el inicio aceptado (el
    enq con resultado done y su payload de arranque), sin necesidad de
    paginas. Las lecturas de cursor (job_read en running o repetidas)
    se distinguen de la coleccion terminal: un trabajo sin coleccion
    terminal legible cuenta como intervalo abierto hasta el final de
    la evidencia, nunca como ausencia de conflicto.
    """
    # r11-3: el post_watch_start_op_id solo se exime en los kinds que
    # lo consumen (cancel_before_start, cancel_after_start y
    # never_starts de S3-08 y S3-09). En cualquier otra fila conocida,
    # un post_watch_* da missing/unknown_scenario_row.
    post_consumers = frozenset({
        ("S3-08", "cancel_before_start"), ("S3-08", "cancel_after_start"),
        ("S3-08", "never_starts"),
        ("S3-09", "cancel_before_start"), ("S3-09", "cancel_after_start"),
        ("S3-09", "never_starts"),
    })
    for row in scen_rows:
        if _operator_step(row) is not None:
            continue
        if isinstance(row, dict) and "ev" in row:
            return False, "unknown_scenario_row"
        pair = (row.get("check"), row.get("kind"))
        if pair not in KNOWN_SCENARIO_PAIRS:
            return False, "unknown_scenario_row"
        if pair not in post_consumers and (
                row.get("post_watch_start_op_id") is not None
                or row.get("post_watch_page_op_ids") is not None):
            return False, "unknown_scenario_row"
    intervals = []
    scen_actor_by_start = {}
    scen_pages_by_start = {}
    exempt_starts = set()
    for row in scen_rows:
        if _operator_step(row) is not None:
            continue
        pair = (row.get("check"), row.get("kind"))
        sid_keys = ("start_op_id", "post_watch_start_op_id") if pair in post_consumers else ("start_op_id",)
        for sid_key in sid_keys:
            sid = row.get(sid_key)
            if isinstance(sid, str) and isinstance(row.get("actor_id"), str):
                scen_actor_by_start[sid] = row["actor_id"]
            if isinstance(sid, str):
                exempt_starts.add(sid)
        sid = row.get("start_op_id")
        if isinstance(sid, str) and isinstance(row.get("page_op_ids"), list):
            scen_pages_by_start[sid] = list(row["page_op_ids"])
        psid = row.get("post_watch_start_op_id")
        if pair in post_consumers and isinstance(psid, str) and isinstance(row.get("post_watch_page_op_ids"), list):
            scen_pages_by_start[psid] = list(row["post_watch_page_op_ids"])
    for start_id, enq in idx["enq"].items():
        if enq.get("verb") not in ("act_behaviour_run", "act_emote_run"):
            continue
        start_payload, _serr = _done_payload(idx, start_id)
        if start_payload is None:
            continue  # inicio no aceptado: no es un trabajo vigente
        actor = _arg_str(enq.get("args") or {}, "actor_id")
        if not isinstance(actor, str) or not actor:
            return False, "actor_id_missing"
        scen_actor = scen_actor_by_start.get(start_id)
        if scen_actor and actor != scen_actor:
            return False, f"actor_arg_mismatch:{scen_actor}"
        resource = start_payload["str"].get("resource", "")
        if resource != f"actor:{actor}":
            return False, f"actor_resource_mismatch:{actor}"
        # Intervalo: de la coleccion terminal si se reconstruye; si no,
        # del payload de arranque, abierto hasta el fin de la evidencia.
        job = None
        page_ids = scen_pages_by_start.get(start_id)
        if page_ids:
            job, _jerr = _job(idx, start_id, page_ids)
        if job is None:
            pages = []
            seen_pages = set()
            for pid, penq in idx["enq"].items():
                if penq.get("verb") != "job_read":
                    continue
                pargs = penq.get("args") or {}
                if _arg_str(pargs, "job") == start_id:
                    pn = _arg_int(pargs, "page_n")
                    if pn is not None and pn not in seen_pages:
                        seen_pages.add(pn)
                        pages.append((pn, pid))
            if pages:
                pages.sort()
                job, _jerr = _job(idx, start_id, [pid for _pn, pid in pages])
        # r9-4: todo act_*_run con arranque done necesita su coleccion
        # terminal legible; un cursor en running no lo es. Los trabajos
        # del escenario sin coleccion los juzga su propio check.
        is_scenario_job = start_id in exempt_starts
        terminal = job is not None and job["meta"]["str"].get("state") in (
            "done", "stopped", "failed", "expired")
        if job is not None and not terminal and not is_scenario_job:
            return False, "job_unread"
        if job is None and not is_scenario_job:
            return False, "job_unread"
        if job is not None:
            start = _num(job["meta"]["num"], "start_tick_ms")
            end = _num(job["meta"]["num"], "end_tick_ms")
        else:
            start = _num(start_payload["num"], "start_tick_ms")
            end = _num(start_payload["num"], "end_tick_ms")
        if start is None:
            if job is not None:
                # Intervalo [-inf, +inf) sobre su recurso.
                intervals.append((f"actor:{actor}", float("-inf"), float("inf")))
            continue
        if end is None or end <= 0.0:
            end = float("inf")
        intervals.append((f"actor:{actor}", start, end))
    for i in range(len(intervals)):
        for j in range(i + 1, len(intervals)):
            r1, s1, e1 = intervals[i]
            r2, s2, e2 = intervals[j]
            if r1 == r2 and s1 < e2 and s2 < e1:
                return True, ""
    return False, ""


def compute_exp_stamp_at_commit(git_head: str, repo_root: Path | None = None) -> str:
    """Sello de 16 hex del adaptador leyendo sus fuentes en ``git_head`` (nunca del arbol)."""
    if not isinstance(git_head, str) or not git_head.strip():
        raise f03_common.StampSourceUnavailableError("stamp_source_unavailable")
    head = git_head.strip()
    root = Path(repo_root) if repo_root is not None else f03_common._resolve_repo_root(None)
    toplevel = f03_common._git_toplevel(root)
    if toplevel is None:
        raise f03_common.StampSourceUnavailableError("stamp_source_unavailable")
    verify = subprocess.run(
        ["git", "rev-parse", "--verify", f"{head}^{{commit}}"],
        cwd=toplevel,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if verify.returncode != 0:
        raise f03_common.StampSourceUnavailableError("stamp_source_unavailable")
    ls = subprocess.run(
        ["git", "ls-tree", "-r", "--name-only", head, "--", EXP_PROBE_REL],
        cwd=toplevel,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if ls.returncode != 0 or not ls.stdout.strip():
        raise f03_common.StampSourceUnavailableError("stamp_source_unavailable")
    prefix = EXP_PROBE_REL + "/"
    pairs = []
    for tree_path in sorted(line.strip() for line in ls.stdout.splitlines() if line.strip()):
        if not tree_path.startswith(prefix):
            continue
        rel = tree_path[len(prefix):]
        if rel == EXP_STAMP_REL:
            continue
        show = subprocess.run(
            ["git", "show", f"{head}:{tree_path}"],
            cwd=toplevel,
            capture_output=True,
            check=False,
        )
        if show.returncode != 0:
            raise f03_common.StampSourceUnavailableError("stamp_source_unavailable")
        pairs.append((rel, show.stdout))
    if not pairs:
        raise f03_common.StampSourceUnavailableError("stamp_source_unavailable")
    return wire.compute_probe_stamp_from_pairs(pairs)


def evaluate(part_dir, *, repo_root: Path | None = None, fixtures_dir: Path | None = None) -> dict:
    pdir = Path(part_dir)
    raw_manifest = gate_core.read_json(pdir / "manifest.json")
    manifest = {
        "both": bool(raw_manifest.get("both", True)),
        "build": raw_manifest.get("build"),
        "id": raw_manifest.get("id", SPIKE_ID),
        "identity": raw_manifest.get("identity"),
        "kind": raw_manifest.get("kind", "spike"),
        "params": raw_manifest.get("params") if isinstance(raw_manifest.get("params"), dict) else {},
        "schema": raw_manifest.get("schema"),
    }
    spike_id = str(manifest["id"] or SPIKE_ID)
    build = manifest["build"]
    req_peers = ("server", "client") if manifest["both"] else ("server",)
    samples_dir = pdir / "samples"
    bridge_rows = f03_common.read_jsonl(samples_dir / "bridge.jsonl")
    scen_rows = f03_common.read_jsonl(samples_dir / "scenario.jsonl")
    fixtures_path = Path(fixtures_dir) if fixtures_dir is not None else Path(__file__).resolve().parent / "fixtures"
    fixtures = _load_fixtures(fixtures_path)

    def _early(reason: str) -> dict:
        checks = [_chk(cid, "missing", reason) for cid in CHECK_IDS]
        verdict = gate_core.make_verdict(spike_id, 2, checks=checks, metrics={}, reasons=[reason])
        verdict.update({"c4_m1": "INCONCLUSO", "c4_m2": "pendiente", "c4_status": "m1=INCONCLUSO; m2=pendiente"})
        return verdict

    identity = manifest.get("identity")
    if not isinstance(identity, dict):
        return _early("params_unverified")
    if build in ("retail", "diag") and identity.get("git_dirty") is not False:
        return _early("git_dirty")

    peer_builds = identity.get("peer_builds")
    if not isinstance(peer_builds, dict) or any(peer_builds.get(role) != build for role in req_peers):
        return _early("build_mismatch")

    good_hellos = [
        ev for ev in bridge_rows
        if ev.get("ev") == "hello" and ev.get("http") == 200 and ev.get("ok") is not False
    ]
    for role in req_peers:
        if not any(ev.get("peer") == role for ev in good_hellos):
            return _early("build_mismatch")
    for ev in good_hellos:
        args = ev.get("args") if isinstance(ev.get("args"), dict) else {}
        proto = args.get("proto") if "proto" in args else ev.get("proto")
        h_build = args.get("build") if "build" in args else ev.get("build")
        if proto != "qa0" or h_build != build:
            return _early("build_mismatch")

    git_head = identity.get("git_head")
    try:
        core_stamp = f03_common.compute_probe_stamp_at_commit(git_head or "", repo_root=repo_root)
    except f03_common.StampSourceUnavailableError:
        return _early("stamp_source_unavailable")
    core_pv = f"dsbx-qa1+{core_stamp}"
    if identity.get("probe_stamp") != core_stamp:
        return _early("artifact_unverified")
    for ev in good_hellos:
        args = ev.get("args") if isinstance(ev.get("args"), dict) else {}
        pv = args.get("probe_ver") if "probe_ver" in args else ev.get("probe_ver")
        if not isinstance(pv, str) or pv == "dsbx-qa1+unstamped" or pv != core_pv:
            return _early("artifact_unverified")

    try:
        exp_stamp = compute_exp_stamp_at_commit(git_head or "", repo_root=repo_root)
    except f03_common.StampSourceUnavailableError:
        return _early("stamp_source_unavailable")
    exp_pv = f"dsbx-qa-exp1+{exp_stamp}"
    id_params = identity.get("params") if isinstance(identity.get("params"), dict) else {}
    if id_params.get("exp_probe_stamp") != exp_stamp:
        return _early("params_unverified")
    if build in ("retail", "diag") and not id_params.get("exp_pbo_sha256"):
        return _early("artifact_unverified")
    _pbo_sha = id_params.get("exp_pbo_sha256")
    if _pbo_sha is not None and not (
            isinstance(_pbo_sha, str) and len(_pbo_sha) == 64
            and all(c in "0123456789abcdefABCDEF" for c in _pbo_sha)):
        return _early("artifact_unverified")
    # r9 MENOR 17: exp_pbo_sha256 igual al pbo_sha256 del nucleo da missing.
    _core_pbo_sha = identity.get("pbo_sha256")
    if isinstance(_pbo_sha, str) and isinstance(_core_pbo_sha, str) and _pbo_sha.lower() == _core_pbo_sha.lower():
        return _early("artifact_unverified")

    ok_params, param_reason = f03_common.verify_eval_params_at_commit(manifest, repo_root=repo_root)
    if not ok_params:
        return _early(param_reason)

    if any(ev.get("ev") == "wire_cap_exceeded" for ev in bridge_rows):
        return _early("wire_cap_exceeded")

    idx = _index_bridge(bridge_rows)
    overlap, resource_reason = _actor_resource_checks(scen_rows, idx)
    if resource_reason:
        return _early(resource_reason)
    if overlap:
        return _early("actor_resource_overlap")

    checks = [
        _eval_s3_00(scen_rows, idx, core_pv, exp_pv),
        _eval_s3_01(scen_rows, idx, fixtures),
        _eval_s3_02(scen_rows, idx, fixtures, build),
        _eval_s3_03(scen_rows, idx, fixtures, build),
        _eval_s3_04(scen_rows, idx, fixtures),
        _eval_s3_05(scen_rows, idx, fixtures, build),
        _eval_s3_06(scen_rows, idx, fixtures),
        _eval_s3_07(scen_rows, idx, fixtures),
        _eval_s3_08(scen_rows, idx),
        _eval_s3_09(scen_rows, idx),
        _eval_s3_10(fixtures, fixtures_path),
        _eval_s3_11(scen_rows, idx),
        _eval_s3_12(scen_rows, idx),
    ]
    # r18 regla 3: un operator_timeout admitido deja en missing, nunca en
    # fail, solo los checks que dependen de su paso.
    for row in scen_rows:
        step = _operator_step(row)
        if step is None or row.get("ev") != "operator_timeout":
            continue
        detail = f"operator_timeout:{step}"
        for pos, chk in enumerate(checks):
            if chk["id"] in OPERATOR_STEP_CHECKS[step]:
                checks[pos] = _miss(chk["id"], detail)
    metrics = {"core_stamp": core_stamp, "exp_stamp": exp_stamp, "wire_cap": int(wire.WIRE_CAP)}

    c4_ids = [f"S3-{i:02d}" for i in range(1, 11)]
    c4_checks = [c for c in checks if c["id"] in c4_ids]
    if all(c["status"] == "pass" for c in c4_checks):
        c4_m1 = "PASA"
    elif any(c["status"] == "fail" for c in c4_checks):
        c4_m1 = "FALLA"
    else:
        c4_m1 = "INCONCLUSO"
    c4 = {"c4_m1": c4_m1, "c4_m2": "pendiente", "c4_status": f"m1={c4_m1}; m2=pendiente"}

    failed = [c["id"] for c in checks if c["status"] == "fail"]
    if failed:
        verdict = gate_core.make_verdict(spike_id, 1, checks=checks, metrics=metrics, reasons=failed)
        verdict.update(c4)
        return verdict

    tech_reasons = []
    for c in checks:
        if c["status"] != "pass" and c["detail"] in ("result_lost", "result_timeout", "operator_timeout"):
            if c["detail"] not in tech_reasons:
                tech_reasons.append(c["detail"])
    if tech_reasons:
        verdict = gate_core.make_verdict(spike_id, 2, checks=checks, metrics=metrics, reasons=tech_reasons)
        verdict.update(c4)
        return verdict

    if any(c["status"] != "pass" for c in checks):
        missing_ids = [c["id"] for c in checks if c["status"] != "pass"]
        verdict = gate_core.make_verdict(spike_id, 2, checks=checks, metrics=metrics, reasons=missing_ids)
        verdict.update(c4)
        return verdict

    verdict = gate_core.make_verdict(spike_id, 0, checks=checks, metrics=metrics, reasons=[])
    verdict.update(c4)
    return verdict
