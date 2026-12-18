"""Runner de S-perf (F0.3, brief §4.2): secuencia S0, escalones, S4 y cierre del banco.

Tanda 1: sin S3 no se conducen actores con ``act_*``; los escalones con actores
quedan INCONCLUSO por ``actor_driver_unavailable`` en el evaluador, como manda el
encargo. Toda la evidencia sale del bridge comun (``PartContext``/``issue_one``).
"""

import json
import math
import os
import time
from pathlib import Path

import f03_common
import gate_core
import s_perf_eval
import s_perf_mutants
import wire

SPIKE_ID = "S-perf"
STEP_ORDER = ("base", "fixture", "inc1", "inc2")

WARMUP_MS = 30000.0
DURATION_MS = 60000.0
SAMPLE_STEP_MS = 1000.0
EXPECTED_ROWS = 61
SNAP_EVERY_MS = 5000.0
CP_COUNT = 13
POLL_EVERY_MS = 1000.0
# N12: warmup 30000 + duration 60000 + 30000 margen + 15000 harness = 135000.
WINDOW_DEADLINE_MS = 135000.0
# Trabajos de gesto sin archivar a partir de los cuales el archivo vuelve a ir antes que las paginas: la sonda solo
# conserva 16 terminados.
ARCHIVE_BACKLOG_MAX = 10
SNAP_MIN_GAP_S = 4.05
# Esperar a un gesto antes de la pagina 0 no puede llevar la foto mas alla de este hueco desde la anterior: con la op del
# gesto y la pagina (0,2 s cada una) queda bajo los 6000 ms del oraculo. El gesto se pide entonces tras la pagina 0.
SNAP_MAX_WAIT_GAP_S = 5.5
FINAL_CP_LEAD_S = 1.2
FINAL_CP_LATE_S = 2.4  # el oraculo acepta la ultima foto hasta 2,5 s despues del fin de la ventana
SNAP_PAGE_SIZE = 15

CENTER_X = 7500.0
CENTER_Z = 7500.0
CLEAR_RADIUS_M = 65.0
OBS_AREA_MAX_ACTORS = 2
OBS_ACTOR_RADIUS_M = 4.0
ROAM_RADIUS_M = 6.0
DIRECTOR_X = 7500.0
DIRECTOR_Z = 7495.0

TERMINAL_STATES = ("done", "stopped", "failed", "expired")

# S3 actor driving (tanda 2, brief S3 :97-118; enmienda S-perf :351).
# Los actores de cada escalon se conducen con los verbos act_* de S3: un
# act_observe certificado por actor, act_behaviour_run(ROAM) para los pares y
# una cadena de act_emote_run(clap, normal) para los impares. El trabajo de
# ROAM usa un reloj virtual enorme para seguir en marcha durante toda la
# ventana real (el evaluador exige una lectura posterior aun en running).
# duration_ms del fake S3 es tiempo VIRTUAL (SPEED=400). 50e6 ms virtuales
# cubren >90 s reales. sample_step grande: 50e6/20000 = 2500 filas < 4096.
ACTOR_ROAM_VIRTUAL_MS = 50000000.0
ACTOR_ROAM_SAMPLE_MS = 20000.0
ACTOR_ROAM_RADIUS_M = 6.0
ACTOR_EMOTE_POLL_S = 0.10
# El clap dura ~3 s: no se sondea el job antes de EMOTE_FIRST_POLL_S (libera el slot del peer) y despues cada 0,15 s.
EMOTE_FIRST_POLL_S = 2.0
# Cadena por TIEMPO (partida real f3924d8, 2026-12-03, sin carga): el clap acaba SOLO a los
# EMOTE_NATURAL_S de arrancar en el motor (terminal cb_normal). Medido en 85 gestos con el reloj del
# servidor: el trabajo queda suelto como mucho 3,29 s despues de RECIBIR la orden. El siguiente gesto se
# pide UNA vez, a los EMOTE_NATURAL_S + EMOTE_TIMED_MARGIN_S de la RESPUESTA del anterior (siempre
# posterior a la recepcion), asi que la sonda nunca contesta busy: el oraculo sellado da PRF-02 por
# fallido con un solo act_* rechazado. El trabajo viejo se lee entero, se archiva (emote_cycle) y se
# libera una sola vez despues, sin prisa (_archive).
EMOTE_NATURAL_S = 3.0
EMOTE_TIMED_MARGIN_S = 0.38
# Guarda frente al siguiente checkpoint, solo de los arranques por tiempo: basta con que venzan antes de el.
# El arranque retrasa la primera pagina en su propia latencia (0,2 s), que la cadencia de 4-6 s absorbe; dejarlo
# para despues de la pagina costaba 1,1 s de hueco (partida real 263f0ae).
EMOTE_TIMED_OP_GUARD_S = 0.0
# Las ops sin prisa (leer, archivar y liberar trabajos viejos; 0,2 s cada una) no empiezan si un gesto vence antes
# de que acaben: en la partida real 263f0ae un job_free emitido 77 ms antes del vencimiento dejo 1,16 s de hueco.
EMOTE_QUIET_OP_S = 0.22
# Entre paginas de snapshot las oportunidades de mantenimiento distan pagina+sondeo (~0,7 s): si a un
# vencimiento le falta menos que esto, se ESPERA a que llegue en vez de dejarlo para el siguiente pase.
EMOTE_TIMED_EARLY_S = 0.5
# Reinicio del gesto en la via clasica (terminal visto por sondeo): no antes de
# EMOTE_RESTART_DELAY_S tras ver el terminal (el reinicio inmediato dejo 6 s con el gesto
# activo sin callback 1101, partida real 04:19) y escalonado entre actores de gesto para que no venzan a la vez.
EMOTE_RESTART_DELAY_S = 0.2
# Si el job termino SIN limpieza completada (clap aun vivo: cleanup_tick_ms == 0), no se reinicia enseguida: un clap nuevo no
# se crea mientras el viejo vive (job 'sin start' de 5 s). Se espera este margen y el siguiente job lleva su propio cancel.
EMOTE_UNCLEAN_WAIT_S = 1.5
EMOTE_STAGGER_S = 1.4  # historico (sin uso)
EMOTE_PHASE_FRACTION = 0.5  # historico (sin uso): ya no desfasa el finish_timeout (ver _first_emote_finish_ms)
# Los sondeos de la ventana (cadena 2000+500 ms de PRF-03) tienen prioridad: sin mantenimiento de gestos si toca sondeo.
WINDOW_POLL_GUARD_S = 0.70
# Limite PRF-03 entre emisiones de sondeo de ventana: 2000+500 ms del oraculo
# (qa/s_perf_eval.py:2998 y :3131; qa/s_perf_eval_b.py:3329 y :3462). Ronda 8:
# la guarda por op respeta este LIMITE (no la programacion next_poll): un pase
# puede seguir tras next_poll, pero ninguna op puede empujar el siguiente
# sondeo por encima de el. Ver _maintenance_deadline.
WINDOW_POLL_MAX_GAP_S = 2.5
# Tick del bucle principal (time.sleep(0.03)): margen que _maintenance_deadline
# resta al limite de sondeo para que la emision caiga dentro de PRF-03.
LOOP_TICK_S = 0.03
# Reserva por pagina de snapshot que corre inevitablemente entre el fin de un
# pase de mantenimiento y el siguiente sondeo de ventana (ronda 9, Neon7 §2).
# Derivada de la medicion, no elegida para pasar: maximo de "cualquier op de
# la ventana (incl. sondeo de ventana y perf_snap)" en Willy = 507 ms (tabla
# de NOTES_s_perf_guard.md §1, fila "cualquier op de la ventana", columna
# Willy p50/p90/p99/max = 196/201/214/507). Una pagina perf_snap es esa clase
# de op, asi que se reserva su maximo medido por cada pagina inevitable.
SNAP_PAGE_RESERVE_S = 0.507
# Guarda ADAPTATIVA POR OPERACION (PRF-02, S-perf guard-prf02; ronda 3: contra el siguiente checkpoint;
# ronda 8: tambien contra el limite PRF-03 del sondeo, ver WINDOW_POLL_MAX_GAP_S).
# Cada op de puente del mantenimiento de gestos
# (job_read, page-read de _record_emote_cycle, act_emote_run, job_free) exige que falten al menos MAINT_OP_GUARD_S
# hasta el siguiente checkpoint; si no cabe, la op (y las siguientes del pase) quedan para el
# siguiente pase. El sondeo de ventana se sigue protegiendo al inicio del pase, con
# WINDOW_POLL_GUARD_S (_maintain_ok / _maintain_ok_main), sin cambio de valor.
# Derivacion: 507 ms (op de puente mas lenta medida en la ventana, Willy job_read) + 30 ms (tick
# del bucle) + 63 ms de margen (~12 %) = 600 ms. La op mas lenta de mantenimiento es 263 ms: el margen real sobre
# la op que se guarda es 2,3x. Una guarda fija por pase >= 1,6 s alargaba la zona y empeoraba PRF-02; esta acota
# una sola op, asi que ningun pase puede solapar un checkpoint sea cual sea el numero de actores que cierran a la vez.
MAINT_OP_GUARD_S = 0.6
# Alias historico: ya NO es una guarda de pase de 1,3 s. Se conserva para no romper lectores del simbolo.
SNAP_PRE_GUARD_S = MAINT_OP_GUARD_S
EMOTE_SETTLE_S = 1.5
ACTOR_EMOTE_NUMS = {
    "start_timeout_ms": 5000.0,
    "cancel_retry_ms": 400.0,  # la sonda reintenta Cancel() cada 400 ms hasta limpiar (<=3,5 s mas): el motor ignora a veces el cancel
    "finish_timeout_ms": 5000.0,  # solo red de seguridad de la sonda si el motor no cierra solo: el clap natural (3,0 s, f3924d8) llega antes y cierra cb_normal; el oraculo sellado exige >=1 completion por cuarto de 15 s
    "sample_step_ms": 250.0,
}

DEFAULT_STEPS = {
    "base": {"k": 0, "objects_n": 0, "infected_n": 0, "animals_n": 0, "actors_n": 0,
             "wardrobe_per_actor_n": 0, "roots_n": 0, "children_n": 0, "entities_n": 0},
    "fixture": {"k": 1, "objects_n": 20, "infected_n": 10, "animals_n": 3, "actors_n": 2,
                "wardrobe_per_actor_n": 5, "roots_n": 35, "children_n": 10, "entities_n": 45},
    "inc1": {"k": 2, "objects_n": 30, "infected_n": 15, "animals_n": 5, "actors_n": 3,
             "wardrobe_per_actor_n": 5, "roots_n": 53, "children_n": 15, "entities_n": 68},
    "inc2": {"k": 3, "objects_n": 40, "infected_n": 20, "animals_n": 6, "actors_n": 4,
             "wardrobe_per_actor_n": 5, "roots_n": 70, "children_n": 20, "entities_n": 90},
}

DEFAULT_ADDONS_CSV = (
    "Animal_Canis_Familiaris_Dobermann_ColorBase,"
    "Animal_Canis_Familiaris_German_Shepherd_ColorBase,"
    "DayZExpansion_AI_Scripts,DayZExpansion_Core_Scripts,"
    "DayZSandbox_QA,DayZSandbox_QA_Expansion,access"
)
DEFAULT_CLASSES_CSV = (
    "SeaChest,ZmbM_CitizenASkinny_Blue,Animal_CapraHircus_Brown,"
    "eAI_SurvivorM_Mirek,eAI_SurvivorF_Eva,Jeans_Blue,TShirt_Beige,"
    "AthleticShoes_Blue,BaseballCap_Blue,WorkingGloves_Brown"
)
DEFAULT_SIG = "world=chernarusplus;addons_n=52;patches_n=319"


def _fixture():
    path = Path(__file__).resolve().parent / "fixtures" / "s_perf_modset.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _steps(fixture):
    steps = fixture.get("steps")
    if isinstance(steps, dict) and all(isinstance(steps.get(s), dict) for s in STEP_ORDER):
        return steps
    return DEFAULT_STEPS


def _canon(fixture):
    world = str(fixture.get("world") or "chernarusplus")
    addons_csv = str(fixture.get("loaded_addons_csv") or DEFAULT_ADDONS_CSV)
    sig = str(fixture.get("modset_sig") or DEFAULT_SIG)
    classes_csv = str(fixture.get("required_classes_csv") or DEFAULT_CLASSES_CSV)
    patches_n = int(fixture.get("patches_n") or 319)
    return world, addons_csv, sig, classes_csv, patches_n


def _preflight_args(fixture):
    world, _addons_csv, sig, classes_csv, _patches_n = _canon(fixture)
    # E8: expected_addons_csv is the only list over 1000 chars in this order
    # (1489); it is optional and the evaluator compares the peer's observed
    # loaded_addons_csv against the fixture, so it is not sent here.
    return {
        "str": {
            "expected_world": world,
            "required_classes_csv": classes_csv,
            "expected_modset_sig": sig,
        },
        "num": {
            "center_x_m": CENTER_X,
            "center_z_m": CENTER_Z,
            "clear_radius_m": CLEAR_RADIUS_M,
            "fix_weather_b": 1,
        },
    }


def _apply_args(fixture, step_id, *, cleanup=False):
    if cleanup:
        return {
            "str": {"step_id": "cleanup"},
            "num": {
                "objects_n": 0,
                "infected_n": 0,
                "animals_n": 0,
                "actors_n": 0,
                "wardrobe_per_actor_n": 0,
                "center_x_m": CENTER_X,
                "center_z_m": CENTER_Z,
                "roam_radius_m": ROAM_RADIUS_M,
            },
        }
    spec = _steps(fixture)[step_id]
    return {
        "str": {"step_id": step_id},
        "num": {
            "objects_n": int(spec["objects_n"]),
            "infected_n": int(spec["infected_n"]),
            "animals_n": int(spec["animals_n"]),
            "actors_n": int(spec["actors_n"]),
            "wardrobe_per_actor_n": int(spec["wardrobe_per_actor_n"]),
            "center_x_m": CENTER_X,
            "center_z_m": CENTER_Z,
            "roam_radius_m": ROAM_RADIUS_M,
        },
    }


def _window_args(fixture, step_id, *, expected_sig=None, warmup_ms=WARMUP_MS,
                 duration_ms=DURATION_MS, sample_step_ms=SAMPLE_STEP_MS):
    _world, _addons, sig, _classes, _patches = _canon(fixture)
    return {
        "str": {
            "step_id": step_id,
            "expected_modset_sig": sig if expected_sig is None else str(expected_sig),
        },
        "num": {
            "warmup_ms": float(warmup_ms),
            "duration_ms": float(duration_ms),
            "sample_step_ms": float(sample_step_ms),
        },
    }


def _snap_args(step_id, page_n=0, inject_foreign_cargo_b=0):
    return {
        "str": {"step_id": str(step_id)},
        "num": {
            "page_n": int(page_n),
            "inject_foreign_cargo_b": int(inject_foreign_cargo_b),
        },
    }


def _budget_args(fixture, maxes, cand, *, expected_sig=None):
    _world, _addons, sig, _classes, _patches = _canon(fixture)
    num = {
        "max_objects_n": int(maxes["max_objects_n"]),
        "max_infected_n": int(maxes["max_infected_n"]),
        "max_animals_n": int(maxes["max_animals_n"]),
        "max_actors_n": int(maxes["max_actors_n"]),
        "max_wardrobe_per_actor_n": int(maxes["max_wardrobe_per_actor_n"]),
        "max_children_n": int(maxes["max_children_n"]),
        "max_combined_roots_n": int(maxes["max_combined_roots_n"]),
        "max_combined_entities_n": int(maxes["max_combined_entities_n"]),
    }
    num.update({k: int(v) for k, v in cand.items()})
    return {
        "str": {"expected_modset_sig": sig if expected_sig is None else str(expected_sig)},
        "num": num,
    }


def _append_jsonl(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")


def _poll_record(outcome, step_id):
    return {
        "ev": "poll",
        "h_ms": float(outcome.issued_ms),
        "reason": outcome.reason,
        "rows_n": len(outcome.payload.get("rows") or []),
        "rows_total_n": outcome.payload.get("num", {}).get("rows_total_n"),
        "state": outcome.payload.get("str", {}).get("state", ""),
        "status": outcome.status,
        "step_id": step_id,
    }


def _write_technical(ctx, reason, step_id="", detail=None):
    path = ctx.samples_dir / "technical.json"
    data = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    if not isinstance(data, dict):
        data = {}
    data.setdefault("reason", str(reason))
    events = data.setdefault("events", [])
    events.append({"detail": detail or "", "reason": str(reason), "step_id": str(step_id),
                   "t_ms": ctx.now_h_ms()})
    data["step_id"] = str(step_id)
    gate_core.write_json(path, data)


def _preflight(ctx, fixture, *, fault=None, classes_csv=None):
    args = _preflight_args(fixture)
    if classes_csv is not None:
        # Solo el mutante empty_req_classes: el runner manda la lista de clases vacia (el evaluador la compara con la fixture).
        args["str"]["required_classes_csv"] = classes_csv
    out = f03_common.issue_one(ctx, "server", "perf_preflight", args, qa_fault=fault)
    ctx.record_scenario({
        "check": "S0",
        "op_id": out.op_id,
        "reason": out.reason,
        "status": out.status,
    })
    return out


DIRECTOR_WAIT_S = 180.0
DIRECTOR_RETRY_S = 5.0


def _preflight_wait_director(ctx, fixture, *, wait_s=None, retry_s=None, sleep=None):
    """S0 con espera al jugador director. Partida Willy 29-nov 13:13: el cliente aun cargaba el personaje cuando
    salio el preflight y la sonda lo rechazo con no_director_player (INCONCLUSO technical). Un rechazo
    no_director_player no abre ningun ciclo (no es un done: ni PRF-06 ni PRF-01 lo cuentan), asi que se
    reintenta cada retry_s hasta wait_s; cualquier otro resultado se devuelve tal cual."""
    wait = DIRECTOR_WAIT_S if wait_s is None else wait_s
    retry = DIRECTOR_RETRY_S if retry_s is None else retry_s
    nap = time.sleep if sleep is None else sleep
    waited = 0.0
    out = _preflight(ctx, fixture)
    while out.status == "rejected" and out.reason == "no_director_player" and waited < wait:
        nap(retry)
        waited += retry
        out = _preflight(ctx, fixture)
    return out

def _apply(ctx, fixture, step_id, *, fault=None, cleanup=False):
    out = f03_common.issue_one(
        ctx,
        "server",
        "perf_step_apply",
        _apply_args(fixture, step_id, cleanup=cleanup),
        qa_fault=fault,
    )
    ctx.record_scenario({
        "check": "S_clean" if cleanup else "S_step",
        "op_id": out.op_id,
        "reason": out.reason,
        "status": out.status,
        "step_id": "cleanup" if cleanup else step_id,
    })
    return out


def _poll_job(ctx, job, step_id, poll_path):
    out = f03_common.issue_one(ctx, "server", "job_read", wire.pack_payload({"job": job}, {"page_n": 0}))
    _append_jsonl(poll_path, _poll_record(out, step_id))
    return out


def _snap_page(ctx, step_id, page_n, inject=0, *, fault=None):
    return f03_common.issue_one(
        ctx,
        "server",
        "perf_snap",
        _snap_args(step_id, page_n, inject),
        qa_fault=fault,
    )


def _pages_n(payload):
    """Paginas totales declaradas por la sonda (``payload["num"]["pages_n"]``), normalizadas.

    Devuelve SIEMPRE un entero >= 1 y nunca lanza: el valor gobierna cuantas paginas se
    piden (``_snap_all``) y cuantas lecturas se reservan/pagan (mantenimiento), asi que un
    ``pages_n`` malo no puede tumbar la ventana. Ausente, None, 0, negativo, no numerico,
    no finito (NaN/inf), booleano o fraccionario valen 1 pagina, como ya valian ausente,
    None, 0 y negativos; un entero expresado como float (4.0) vale 4.
    """
    try:
        num = payload.get("num") if isinstance(payload, dict) else None
        if not isinstance(num, dict):
            return 1
        value = num.get("pages_n", 1)
    except Exception:  # noqa: BLE001 - un payload raro nunca rompe al lector
        return 1
    if value is None or isinstance(value, bool):
        return 1
    try:
        number = float(value)
        if not math.isfinite(number) or not number.is_integer():
            return 1
        pages = int(number)
    except Exception:  # noqa: BLE001 - un valor raro nunca rompe al lector
        return 1
    return pages if pages >= 1 else 1


def _snap_all(ctx, step_id, *, inject=0, fault=None, poll_cb=None):
    outcomes = []
    rows = []
    first = _snap_page(ctx, step_id, 0, inject, fault=fault)
    outcomes.append(first)
    if first.status != "done":
        return {"outcomes": outcomes, "rows": rows, "last": first, "pages_n": 0}
    rows.extend(first.payload.get("rows") or [])
    pages_n = _pages_n(first.payload)
    if poll_cb is not None:
        # pages_n solo se conoce tras emitir p0 (viene en su payload): desde
        # aqui las paginas restantes son conocidas y poll_cb las recibe para
        # reservarlas en _maintenance_deadline (ronda 9). Antes de p0 no hay
        # pase de mantenimiento via poll_cb, asi que no hay que estimarlas.
        poll_cb(pages_n - 1)
    for page_idx in range(1, pages_n):
        # La inyección N6 se pide solo en la primera página del snapshot: repetirla en las
        # siguientes hace que cada página declare foreign_injected_b=1 (el oráculo exige 0).
        page = _snap_page(ctx, step_id, page_idx, 0, fault=fault)
        outcomes.append(page)
        if page.status != "done":
            break
        rows.extend(page.payload.get("rows") or [])
        if poll_cb is not None:
            poll_cb(pages_n - 1 - page_idx)
    return {"outcomes": outcomes, "rows": rows, "last": outcomes[-1], "pages_n": pages_n}


def _final_cp_lead(cp_times):
    """El ultimo checkpoint cae justo en el fin de la ventana: el job_read intercalado entre sus paginas
    (poll_cb) vio el terminal y la ultima pagina quedo fuera de la ventana (partida real 02:48: cp=12 paginas
    [0, 1] de 3). Se adelanta FINAL_CP_LEAD_S y su snapshot no intercala lecturas del job."""
    out = list(cp_times)
    if len(out) > 1:
        # El adelanto se reparte entre todos los checkpoints: mover solo el ultimo dejaba un hueco nominal de
        # 3,8 s < 4 s (cadencia de criaturas [4000, 6000] ms, e2e offline) y en real solo pasaba por la latencia.
        first = out[0]
        step = (out[-1] - FINAL_CP_LEAD_S - first) / (len(out) - 1)
        out = [first + step * i for i in range(len(out))]
    return out


def _free_job(ctx, job):
    out = f03_common.issue_one(ctx, "server", "job_free", wire.pack_payload({"job": job}))
    ctx.record_scenario({"check": "job_free", "job": job, "op_id": out.op_id,
                         "reason": out.reason, "status": out.status})
    return out


def _stop_job(ctx, job):
    out = f03_common.issue_one(ctx, "server", "job_stop", wire.pack_payload({"job": job}))
    ctx.record_scenario({"check": "job_stop", "job": job, "op_id": out.op_id,
                         "reason": out.reason, "status": out.status})
    return out


def _drain_job(ctx, job, step_id, poll_path):
    try:
        paged = f03_common.read_job_pages(ctx, "server", job)
    except Exception as exc:  # noqa: BLE001 - se registra como tecnico, nunca se silencia
        _write_technical(ctx, "job_drain_failed", step_id, f"{type(exc).__name__}: {exc}")
        return {"outcomes": [], "rows": [], "num": {}, "str": {}}
    for outcome in paged["outcomes"]:
        _append_jsonl(poll_path, _poll_record(outcome, step_id))
    return paged


def _actor_call(ctx, verb, *, strs=None, nums=None, ncols=None, scols=None, rows=None, fault=None):
    return f03_common.issue_one(
        ctx,
        "server",
        verb,
        wire.pack_payload(strs or {}, nums or {}, ncols or [], scols or [], rows or []),
        qa_fault=fault,
    )


def _actor_id(a):
    return f"a{int(a)}"


def _read_job(ctx, job):
    return f03_common.issue_one(ctx, "server", "job_read", wire.pack_payload({"job": job}, {"page_n": 0}))


def _record_emote_cycle(ctx, job, out, actor_id):
    """Marcas del ciclo de gesto (cancel_req_tick_ms, cleanup_tick_ms, end_tick_ms) publicadas como evidencia.

    El trabajo de gesto guarda sus filas en paginas de 4; las marcas del ciclo estan en las ultimas. Se lee SOLO la
    ultima pagina (una lectura) antes de liberar el trabajo, y se escribe en scenario.jsonl una fila
    ``emote_cycle`` con las marcas tal como las dio la sonda (sin inferir nada). Si la lectura falla, la fila lo dice."""
    row = {"check": "emote_cycle", "actor_id": actor_id, "job": job}
    try:
        payload = out.payload if out is not None and out.status == "done" else {}
        nums = payload.get("num", {}) or {}
        pages = _pages_n(payload)
        rows = payload.get("rows") or []
        last_status = "page0"
        if pages > 1:
            last = f03_common.issue_one(
                ctx, "server", "job_read", wire.pack_payload({"job": job}, {"page_n": pages - 1}))
            last_status = last.status
            if last.status == "done":
                rows = last.payload.get("rows") or []
        pick = {}
        for rw in rows:
            if float(rw.get("cancel_req_tick_ms") or 0.0) > 0.0 or not pick:
                pick = rw
        cr = float(pick.get("cancel_req_tick_ms") or 0.0)
        cl = float(pick.get("cleanup_tick_ms") or 0.0)
        en = float(pick.get("end_tick_ms") or 0.0)
        job_end = float(nums.get("end_tick_ms") or 0.0)
        term = en if en > 0.0 else job_end
        row.update({
            # Cronometria del cancel (peticion -> terminal real, en ms): evidencia para el Auditor si un cuarto queda sin terminal.
            "cancel_clean_b": 1 if (cr > 0.0 and cl > 0.0) else 0,
            "cancel_to_cleanup_ms": (cl - cr) if (cr > 0.0 and cl > 0.0) else None,
            "cancel_to_end_ms": (term - cr) if (cr > 0.0 and term > 0.0) else None,
            "state": str(payload.get("str", {}).get("state", "")),
            "pages_n": pages,
            "rows_total_n": nums.get("rows_total_n"),
            "last_page_status": last_status,
            "job_start_tick_ms": nums.get("start_tick_ms"),
            "job_end_tick_ms": nums.get("end_tick_ms"),
            "job_released_tick_ms": nums.get("released_tick_ms"),
            "req_tick_ms": pick.get("req_tick_ms"),
            "start_tick_ms": pick.get("start_tick_ms"),
            "cancel_req_tick_ms": pick.get("cancel_req_tick_ms"),
            "cleanup_tick_ms": pick.get("cleanup_tick_ms"),
            "end_tick_ms": pick.get("end_tick_ms"),
            "seq_n": pick.get("seq_n"),
        })
    except Exception as exc:  # la evidencia nunca debe romper el ciclo
        row["error"] = f"{type(exc).__name__}:{exc}"
    try:
        ctx.record_scenario(row)
    except Exception:  # idem: un fallo al escribir la fila no impide job_free (Sol H4)
        pass
    return row


def _job_state(out):
    if out is None or out.status != "done":
        return ""
    return str(out.payload.get("str", {}).get("state", ""))


def _start_roam(ctx, aid):
    return _actor_call(
        ctx,
        "act_behaviour_run",
        strs={"actor_id": aid, "mode": "ROAM"},
        nums={
            "duration_ms": float(ACTOR_ROAM_VIRTUAL_MS),
            "sample_step_ms": float(ACTOR_ROAM_SAMPLE_MS),
            "radius_m": float(ACTOR_ROAM_RADIUS_M),
        },
    )


def _start_emote(ctx, aid, finish_timeout_ms=None):
    nums = dict(ACTOR_EMOTE_NUMS)
    if finish_timeout_ms is not None:
        nums["finish_timeout_ms"] = float(finish_timeout_ms)
    return _actor_call(
        ctx,
        "act_emote_run",
        strs={"actor_id": aid, "emote_key": "clap", "test_case": "normal"},
        nums=nums,
    )


def _first_emote_finish_ms(index, n_emotes):
    """Sin desfase por finish_timeout: ese timeout ya no cierra el gesto (el clap acaba solo a
    los 3,0 s, f3924d8), asi que acortarlo solo cancelaria el primer gesto antes de su fin
    natural. La fase entre actores sale de las emisiones sucesivas de start (cada op de puente
    desplaza la siguiente) y de sus vencimientos por tiempo. Se conserva la firma por los
    lectores existentes; todos los actores comparten el mismo timeout de seguridad."""
    return float(ACTOR_EMOTE_NUMS["finish_timeout_ms"])


class _ActorDriver:
    """Conduce y observa los actores de un escalon con los verbos de S3.

    ``start`` corre antes de abrir la ventana (el evaluador exige las ordenes
    antes del primer checkpoint y un act_observe certificado por actor).
    ``maintain`` mantiene la cadena de gestos finitos de los actores impares
    mientras la ventana esta abierta. ``finish`` hace la lectura posterior a
    la ventana de cada trabajo de ROAM (aun en running) y para sus jobs; deja
    vivos los actores para que N6 pueda inyectar en una prenda (el siguiente
    apply o el cleanup los borra por el registro de la sonda).
    """

    def __init__(self, ctx, step_id, actors_n):
        self.ctx = ctx
        self.step_id = step_id
        self.actors_n = int(actors_n)
        self.n_emotes = self.actors_n // 2
        self.roams = []
        self.emotes = []
        self.setup_ok = False
        self.failed = []
        # Cola de job_free diferidos: si el free no cabe en el presupuesto por operacion, queda aqui y se
        # emite en un pase posterior (finish la vacia). Cada job entra una sola vez y se saca al emitirlo.
        self._frees = []
        # Trabajos viejos ya sustituidos por el siguiente gesto (cadena por tiempo): se leen
        # enteros, se archivan (emote_cycle) y se liberan una sola vez en un momento sin prisa.
        # Cada entrada sale de la cola ANTES de sus ops (nunca doble lectura ni doble free).
        self._archive = []
        # Regla #12 por actor: el free del job viejo de un actor limpio se retiene en st["pending_free"]
        # hasta despues del act_emote_run del siguiente de ESE actor (ver maintain). _rr rota el actor
        # inicial de cada pase para que un actor no robe siempre el presupuesto a los demas.
        self._rr = 0

    def _observe_all(self):
        """Un act_observe de area (hasta OBS_AREA_MAX_ACTORS actores) o uno por actor.

        La partida real de 46bd27a/79a6f57 dio payload_overflow: un actor lleva 5 prendas y la sonda
        corta a 14 filas por lectura (cap de 3500 B), asi que 3-4 actores no caben en una sola.
        Cada actor se lee en un circulo de OBS_ACTOR_RADIUS_M alrededor de su punto de aparicion (rejilla de
        15 m: no entra ningun otro); el primer resultado no 'done' se devuelve para registrar el fallo.
        """
        if self.actors_n <= OBS_AREA_MAX_ACTORS:
            return _actor_call(
                self.ctx,
                "act_observe",
                nums={"center_x_m": CENTER_X, "center_z_m": CENTER_Z, "radius_m": CLEAR_RADIUS_M},
            )
        first = None
        for a in range(self.actors_n):
            ax, _ay, az = s_perf_eval.spawn_pos_actor(a)
            out = _actor_call(
                self.ctx,
                "act_observe",
                nums={"center_x_m": ax, "center_z_m": az, "radius_m": OBS_ACTOR_RADIUS_M},
            )
            if first is None:
                first = out
            if out.status != "done":
                return out
        return first

    def start(self):
        if self.actors_n <= 0:
            return
        # El banco ya creó y registró sus actores en perf_step_apply (m_Actor de la sonda).
        # act_scene_apply crearía un segundo juego con los mismos ids (foreign=actors_n) y
        # act_reset los borraría: aquí solo se certifica lo que ya existe.
        observe = self._observe_all()
        self.ctx.record_scenario({
            "check": "actor_setup",
            "observe_op_id": observe.op_id,
            "reset_op_id": "",
            "scene_op_id": "",
            "step_id": self.step_id,
            "scene_status": "bench",
            "observe_status": observe.status,
        })
        if observe.status != "done":
            self.failed.append(f"setup:{observe.status}/{observe.reason}")
            return
        self.setup_ok = True
        for a in range(self.actors_n):
            aid = _actor_id(a)
            if a % 2 == 0:
                out = _start_roam(self.ctx, aid)
                job = str(out.payload.get("str", {}).get("job") or "") if out.status == "done" else ""
                if not job:
                    self.failed.append(f"roam:{aid}:{out.status}/{out.reason}")
                self.roams.append({"actor_id": aid, "job": job})
            else:
                issued = time.monotonic()
                out = _start_emote(self.ctx, aid, _first_emote_finish_ms(len(self.emotes), self.n_emotes))
                job = str(out.payload.get("str", {}).get("job") or "") if out.status == "done" else ""
                if not job:
                    self.failed.append(f"emote:{aid}:{out.status}/{out.reason}")
                self.emotes.append({
                    "actor_id": aid,
                    "job": job,
                    "next_poll": time.monotonic() + EMOTE_FIRST_POLL_S,
                    "next_start": time.monotonic(),
                    "pending_free": "",
                    "pending_out": None,
                    "pending_seen": 0.0,
                    "started_at": issued if job else 0.0,
                    "due_at": (time.monotonic() + EMOTE_NATURAL_S + EMOTE_TIMED_MARGIN_S) if job else 0.0,
                    "timed_fallback": False,
                })
        if self.emotes:
            # La orden de gesto tarda en reflejarse en el EmoteManager del actor recien creado:
            # sin este asentamiento las primeras filas de la ventana salian sin callback 1101
            # (partida real 03:16: inc1 seq 0-1).
            time.sleep(EMOTE_SETTLE_S)

    def backlog(self):
        """Trabajos de gesto acabados que aun no se han liberado."""
        return len(self._archive) + len(self._frees)

    @staticmethod
    def _fits(deadline):
        """True si una op de puente cabe completa antes del siguiente checkpoint."""
        # Tolerancia 1e-9: el reloj es de coma flotante y un presupuesto exacto (p.ej. 0,6 tras leer)
        # no debe bloquear una op por un ulp.
        return deadline is None or (deadline - time.monotonic()) >= MAINT_OP_GUARD_S - 1e-9

    def _queue_free(self, job):
        # Dedup: un job ya en la cola o retenido como pending_free de un actor no entra dos veces.
        if not job or job in self._frees:
            return
        if any((st.get("pending_free") or "") == job for st in self.emotes):
            return
        self._frees.append(job)

    def _flush_frees(self, deadline=None):
        """Emite los job_free diferidos que quepan. Saca el job de la cola ANTES de emitirlo (exactamente
        una vez, tambien si _free_job lanza). Un fallo en un free no pierde los siguientes: se sigue
        vaciando la cola y se relanza la primera excepcion al final."""
        first_exc = None
        while self._frees and self._fits(deadline):
            job = self._frees.pop(0)
            try:
                _free_job(self.ctx, job)
            except Exception as exc:  # noqa: BLE001 - se relanza la primera tras vaciar
                if first_exc is None:
                    first_exc = exc
        if first_exc is not None:
            raise first_exc

    def _release_pending_free(self, st):
        """Tras el act_emote_run del siguiente de este actor, su free retenido pasa a la cola."""
        job = st.get("pending_free") or ""
        if job:
            st["pending_free"] = ""
            self._queue_free(job)

    def _timed_start(self, st, due, deadline, cp_deadline=None):
        """Pide el siguiente gesto por tiempo, una sola vez y sin leer el trabajo viejo.

        Espera a ``due`` si aun falta (como mucho EMOTE_TIMED_EARLY_S). ``deadline`` es el limite PRF-03 del
        sondeo (guarda dura de _fits) y ``cp_deadline`` el siguiente checkpoint (guarda blanda
        EMOTE_TIMED_OP_GUARD_S; None = sin checkpoint a la vista). Devuelve "started" (el viejo pasa a
        _archive), "fallback" (rechazado: el llamador sigue con la via clasica de sondeo, sin insistir) o
        "nofit" (sin presupuesto para la espera y la op).
        """
        wait = max(0.0, due - time.monotonic())
        if not self._fits(None if deadline is None else deadline - wait):
            return "nofit"
        if cp_deadline is not None and cp_deadline - time.monotonic() - wait < EMOTE_TIMED_OP_GUARD_S - 1e-9:
            return "nofit"
        if wait:
            time.sleep(wait)
        old = st["job"]
        issued = time.monotonic()
        out = _start_emote(self.ctx, st["actor_id"])
        job = str(out.payload.get("str", {}).get("job") or "") if out.status == "done" else ""
        if not job:
            st["timed_fallback"] = True
            st["next_poll"] = time.monotonic()
            return "fallback"
        if old and old != job:
            self._archive.append({"actor_id": st["actor_id"], "job": old,
                                  "out": st.get("pending_out"), "next_try": 0.0})
        st["pending_out"] = None
        st["pending_seen"] = 0.0
        st["job"] = job
        st["started_at"] = issued
        st["due_at"] = time.monotonic() + EMOTE_NATURAL_S + EMOTE_TIMED_MARGIN_S
        st["timed_fallback"] = False
        st["next_poll"] = time.monotonic() + EMOTE_FIRST_POLL_S
        # #12: tras pedir el siguiente de ESTE actor, su free retenido es emitible.
        self._release_pending_free(st)
        return "started"

    def _quiet_deadline(self, allow_new, deadline):
        """Deadline de las ops sin prisa: ceden el turno al siguiente gesto por tiempo."""
        dues = [st["due_at"] for st in self.emotes
                if allow_new and st.get("job") and st.get("started_at") and not st.get("timed_fallback")]
        if not dues:
            return deadline
        cede = min(dues) - EMOTE_QUIET_OP_S + MAINT_OP_GUARD_S
        return cede if deadline is None else min(deadline, cede)

    def _timed_phase(self, allow_new, deadline, cp_deadline=None):
        """Fase A de maintain: arranques por tiempo vencidos, por due_at.

        Devuelve (ids en modo por tiempo que la via clasica no debe sondear en
        este pase, stop_pass si un arranque no cupo en el presupuesto)."""
        timed_ids = set()
        stop_pass = False
        if allow_new:
            timed = sorted(
                (st for st in self.emotes
                 if st.get("job") and (st.get("started_at") or 0.0)
                 and not st.get("timed_fallback")),
                key=lambda st: st.get("due_at") or 0.0)
            for st in timed:
                due = st["due_at"]
                if time.monotonic() < due - EMOTE_TIMED_EARLY_S:
                    timed_ids.add(id(st))
                    continue
                res = self._timed_start(st, due, deadline, cp_deadline)
                if res == "nofit":
                    stop_pass = True
                    break
                if res != "fallback":
                    timed_ids.add(id(st))
        return timed_ids, stop_pass

    def maintain_timed(self, allow_new, deadline=None, cp_deadline=None):
        """Solo arranques por tiempo (sin leer ni archivar trabajos viejos).

        Lo usa el bucle de ventana justo antes de un snapshot: un vencimiento
        que cae en la zona de guarda previa al checkpoint no puede esperar a
        que corra la primera pagina (0,5 s) para pedir el siguiente gesto."""
        self._timed_phase(allow_new, deadline, cp_deadline)

    def timed_due(self):
        """True si a algun gesto de la cadena por tiempo le toca arrancar ya (a menos de EMOTE_TIMED_EARLY_S)."""
        now = time.monotonic()
        return any(st.get("job") and st.get("started_at") and not st.get("timed_fallback")
                   and now >= st["due_at"] - EMOTE_TIMED_EARLY_S for st in self.emotes)

    def _archive_pending(self, deadline):
        """Lee, archiva (emote_cycle) y libera los trabajos ya sustituidos, sin prisa.

        Cada entrada se procesa una vez por pase y solo sale de la cola cuando su
        destino quedo decidido (terminal archivado + free encolado, o timeout/lost
        + free encolado); si aun corre, se reintenta en un pase posterior. Ningun
        trabajo se libera sin haber sido leido, ni se libera dos veces.
        """
        for entry in list(self._archive):
            if time.monotonic() < (entry.get("next_try") or 0.0):
                continue
            if not self._fits(deadline):
                break
            job = entry["job"]
            out = entry.get("out")
            if out is None:
                out = _read_job(self.ctx, job)
            if out is not None and out.status in ("timeout", "lost"):
                self._archive.remove(entry)
                self._queue_free(job)
                continue
            state = _job_state(out)
            if state in TERMINAL_STATES:
                pages = 1
                if out.status == "done":
                    pages = _pages_n(out.payload)
                if pages > 1 and not self._fits(deadline):
                    # El record leera la ultima pagina: si no cabe, el trabajo
                    # entero espera al siguiente pase (no se pierde ni se libera).
                    entry["out"] = out
                    continue
                self._archive.remove(entry)
                _record_emote_cycle(self.ctx, job, out, entry["actor_id"])
                self._queue_free(job)
            else:
                entry["out"] = None
                entry["next_try"] = time.monotonic() + ACTOR_EMOTE_POLL_S

    def _close_terminal(self, st, out, now, allow_new, seen_at=None):
        """Record de un terminal ya leido (p0 en ``out``) y destino de su job_free.

        Regla #12: en un terminal limpio con siguiente (allow_new) el free se retiene por actor en
        ``st["pending_free"]`` hasta despues del act_emote_run del siguiente de ESE actor; ninguna otra
        iteracion ni _flush_frees puede emitirlo antes. En las rutas sin siguiente (unclean wait,
        timeout/lost lo gestiona el llamador, allow_new False, finish) el free va directo a la cola.
        ``seen_at`` es el instante en que se vio el terminal (conservado en ``pending_seen`` al
        guardar ``pending_out``): el reinicio limpio cuenta desde ahi, no desde la reanudacion;
        el sucio cuenta EMOTE_UNCLEAN_WAIT_S completo desde ahora (reloj fresco tras las ops).
        """
        if seen_at is None:
            seen_at = now
        old = st["job"]
        cyc = _record_emote_cycle(self.ctx, old, out, st["actor_id"]) or {}
        st["pending_out"] = None
        st["pending_seen"] = 0.0
        st["job"] = ""
        st["started_at"] = 0.0
        st["due_at"] = 0.0
        st["timed_fallback"] = False
        if cyc.get("cancel_req_tick_ms") and not cyc.get("cancel_clean_b"):
            # terminal sin limpieza: el clap viejo puede seguir vivo; no se pide otro encima (job sin
            # start de 5 s) y el free no espera a un siguiente que aun no se va a pedir.
            st["next_start"] = time.monotonic() + EMOTE_UNCLEAN_WAIT_S
            self._queue_free(old)
        else:
            st["next_start"] = seen_at + EMOTE_RESTART_DELAY_S
            if allow_new:
                st["pending_free"] = old
            else:
                self._queue_free(old)
        return cyc

    def maintain(self, allow_new, deadline=None, archive_deadline=None):
        """Un pase de mantenimiento de gestos con presupuesto POR OPERACION.

        ``deadline`` es el instante del siguiente checkpoint (None = sin guarda, p.ej. en pruebas; el
        sondeo de ventana lo protege WINDOW_POLL_GUARD_S al inicio del pase, no esta guarda). Antes de
        cada op de puente se comprueba que quepa; si no, se corta el pase entero y lo que falte queda
        para el siguiente pase. El estado por actor no se pierde: un read p0 cuyo record no cabe se
        guarda en ``st["pending_out"]`` y se reanuda en el record sin re-leer p0, y el free retenido
        por regla #12 vive en ``st["pending_free"]``. Los frees de la cola se emiten solo al final del
        pase (_flush_frees fuera del bucle por actor), para no robar presupuesto a read/record/start
        de otro actor.

        ``archive_deadline`` es un limite mas corto solo para archivar y liberar trabajos viejos (None = el mismo).
        Tras un cierre limpio, si al acabar de registrarlo aun falta poco para EMOTE_RESTART_DELAY_S, el pase
        espera ese resto y pide el gesto siguiente en el mismo pase (issue 52), si la espera y la op caben.
        """
        # Fase A (por tiempo): los gestos vencidos a EMOTE_NATURAL_S+margen desde su
        # emision se piden ANTES de leer/archivar ningun trabajo viejo y antes de la
        # via clasica; el orden es por due_at. Un actor en modo por tiempo no se
        # sondea en este pase (libera el hueco del peer para el arranque siguiente).
        timed_ids, stop_pass = self._timed_phase(allow_new, deadline)
        deadline = self._quiet_deadline(allow_new, deadline)
        lazy = deadline if archive_deadline is None else (
            archive_deadline if deadline is None else min(deadline, archive_deadline))
        # Fase B (sin prisa): archivar los trabajos ya sustituidos en la fase A o en
        # pases anteriores. Va tras los arranques por tiempo, nunca delante.
        if not stop_pass:
            self._archive_pending(lazy)
        ordered = [st for st in self.emotes if id(st) not in timed_ids]
        if stop_pass:
            ordered = []
        if ordered:
            now0 = time.monotonic()
            # R7 (Neon6 §2): antes de la rotacion _rr, (a) starts pendientes (record ya
            # hecho, next_start vencido) por next_start y (b) pending_out por pending_seen.
            starts = sorted((st for st in ordered
                             if not st.get("job") and allow_new
                             and now0 >= (st.get("next_start") or 0.0)),
                            key=lambda st: st.get("next_start") or 0.0)
            start_ids = {id(st) for st in starts}
            pending = sorted((st for st in ordered if id(st) not in start_ids
                              and st.get("pending_out") is not None),
                             key=lambda st: st.get("pending_seen") or 0.0)
            start_idx = self._rr % len(ordered)
            self._rr = start_idx + 1
            rotated = ordered[start_idx:] + ordered[:start_idx]
            done_ids = start_ids | {id(st) for st in pending}
            ordered = starts + pending + [st for st in rotated if id(st) not in done_ids]
        for st in ordered:
            if not self._fits(deadline):
                break
            if st.get("pending_free") and not allow_new:
                # Ruta sin siguiente: el free retenido ya no espera a un start.
                self._release_pending_free(st)
            now = time.monotonic()
            if st.get("pending_out") is not None:
                # Reanudar en el record sin re-leer p0 (el read ya se pago en un pase anterior).
                out = st["pending_out"]
                pages = 1
                if out.status == "done":
                    pages = _pages_n(out.payload)
                if pages > 1 and not self._fits(deadline):
                    break
                seen_at = st.get("pending_seen") or now
                self._close_terminal(st, out, now, allow_new, seen_at=seen_at)
            elif st["job"]:
                if now >= st["next_poll"]:
                    if not self._fits(deadline):
                        break
                    out = _read_job(self.ctx, st["job"])
                    st["next_poll"] = time.monotonic() + ACTOR_EMOTE_POLL_S
                    state = _job_state(out)
                    if out.status in ("timeout", "lost"):
                        self._queue_free(st["job"])
                        st["job"] = ""
                        st["pending_out"] = None
                        st["pending_seen"] = 0.0
                        st["started_at"] = 0.0
                        st["due_at"] = 0.0
                        st["timed_fallback"] = False
                        st["next_start"] = now + 0.1
                    elif state in TERMINAL_STATES:
                        # _record_emote_cycle solo emite op de puente si hay mas de una pagina (lee la ultima).
                        pages = 1
                        if out.status == "done":
                            pages = _pages_n(out.payload)
                        if pages > 1 and not self._fits(deadline):
                            # No tirar el read p0: se reanuda en el record en el siguiente pase.
                            # Se conserva tambien el instante en que se vio el terminal.
                            st["pending_out"] = out
                            st["pending_seen"] = now
                            break
                        self._close_terminal(st, out, now, allow_new)
            arrancar = bool(not st["job"] and allow_new)
            if arrancar:
                # Tras un cierre rapido, leer y registrar el terminal pueden tardar menos que
                # EMOTE_RESTART_DELAY_S; antes el arranque se quedaba para otro pase, hasta 2 s
                # despues. Si la espera y la op caben, se espera aqui y el gesto se pide en este
                # mismo pase (issue 52); si no caben, el pase sigue con el actor siguiente.
                espera = st["next_start"] - time.monotonic()
                if espera > EMOTE_RESTART_DELAY_S:
                    arrancar = False
                elif espera > 0.0:
                    if not self._fits(None if deadline is None else deadline - espera):
                        arrancar = False
                    else:
                        time.sleep(espera)
                elif not self._fits(deadline):
                    break
            if arrancar:
                issued = time.monotonic()
                out = _start_emote(self.ctx, st["actor_id"])
                job = str(out.payload.get("str", {}).get("job") or "") if out.status == "done" else ""
                if job:
                    st["job"] = job
                    st["started_at"] = issued
                    st["due_at"] = time.monotonic() + EMOTE_NATURAL_S + EMOTE_TIMED_MARGIN_S
                    st["timed_fallback"] = False
                    st["next_poll"] = time.monotonic() + EMOTE_FIRST_POLL_S
                    # #12: solo ahora, tras pedir el siguiente de ESTE actor, su free viejo es emitible.
                    self._release_pending_free(st)
                else:
                    st["next_start"] = time.monotonic() + 0.1
        self._flush_frees(lazy)

    def finish(self):
        """Cierre robusto: un fallo en una op no deja sin liberar los demas jobs.

        Cada id se limpia de su estado ANTES de su _free_job (nunca doble free, tambien
        si _free_job lanza), se intenta el free de cada job aunque su read/stop falle,
        se sigue con el resto y se relanza la primera excepcion al final.
        """
        errors = []

        def _try(fn, *args):
            try:
                return fn(*args)
            except Exception as exc:  # noqa: BLE001 - se relanza la primera al final
                errors.append(exc)
                return None

        # Trabajos ya sustituidos (cadena por tiempo) aun sin archivar: se lee cada
        # uno (si no traia su p0 en pending_out), se registra su terminal y se libera
        # una sola vez. La cola se vacia ANTES de las ops (nunca doble free).
        archive, self._archive = self._archive, []
        for entry in archive:
            ajob = entry.get("job") or ""
            if not ajob:
                continue
            aout = entry.get("out")
            if aout is None:
                aout = _try(_read_job, self.ctx, ajob)
            if aout is not None and _job_state(aout) in TERMINAL_STATES:
                _try(_record_emote_cycle, self.ctx, ajob, aout, entry["actor_id"])
            _try(_free_job, self.ctx, ajob)
        for r in self.roams:
            job = r.get("job") or ""
            if job:
                # lectura posterior a la ventana (aun running): es la que
                # acredita la cobertura del trabajo ROAM; despues se para y
                # se libera, ya terminal, para que job_free sea aceptado.
                r["job"] = ""
                _try(_read_job, self.ctx, job)
                _try(_stop_job, self.ctx, job)
                _try(_free_job, self.ctx, job)
        for st in self.emotes:
            job = st.get("job") or ""
            if job and st.get("pending_out") is not None:
                # Record pendiente ya leido (p0): se registra sin re-leer y se libera (ruta finish,
                # sin siguiente: el free directo es la excepcion de regla #12).
                out = st["pending_out"]
                st["pending_out"] = None
                st["pending_seen"] = 0.0
                st["job"] = ""
                _try(_record_emote_cycle, self.ctx, job, out, st["actor_id"])
                _try(_free_job, self.ctx, job)
                job = ""
            if job:
                st["job"] = ""
                out = None
                try:
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline:
                        out = _read_job(self.ctx, job)
                        if _job_state(out) in TERMINAL_STATES or out.status in ("timeout", "lost"):
                            break
                        time.sleep(0.1)
                    if _job_state(out) not in TERMINAL_STATES and out.status not in ("timeout", "lost"):
                        # Ventana ya cerrada y el gesto aun vivo (le quedan hasta 15 s): se para como el ROAM, para que
                        # job_free sea aceptado y el trabajo cuente como liberado observado (partida #7: job_free busy
                        # dejaba sin cubrir el ultimo checkpoint del escalon).
                        _stop_job(self.ctx, job)
                        deadline = time.monotonic() + 5.0
                        while time.monotonic() < deadline:
                            out = _read_job(self.ctx, job)
                            if _job_state(out) in TERMINAL_STATES or out.status in ("timeout", "lost"):
                                break
                            time.sleep(0.1)
                    if _job_state(out) in TERMINAL_STATES:
                        _record_emote_cycle(self.ctx, job, out, st["actor_id"])
                except Exception as exc:  # noqa: BLE001 - el free se intenta igualmente abajo
                    errors.append(exc)
                _try(_free_job, self.ctx, job)
        # Los frees retenidos por regla #12 pasan a la cola (finish es ruta sin siguiente) y los
        # frees diferidos de la cola se vacian antes de terminar (ni fuga ni doble free).
        for st in self.emotes:
            try:
                self._release_pending_free(st)
            except Exception as exc:  # noqa: BLE001
                errors.append(exc)
            st["pending_out"] = None
            st["pending_seen"] = 0.0
        try:
            self._flush_frees(None)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        if errors:
            raise errors[0]
        # Los actores del banco NO se borran aqui: el apply del siguiente escalon (o el cleanup
        # de N6) los elimina por el registro de la sonda. Si se borraran, N6 se quedaria sin
        # actor donde inyectar el Rag de la prenda (preserved_ancestors_n=1).


def _run_window(ctx, fixture, step_id, *, fault=None, expected_sig=None,
                warmup_ms=WARMUP_MS, duration_ms=DURATION_MS, sample_step_ms=SAMPLE_STEP_MS,
                snapshots=True, single=False):
    steps = _steps(fixture)
    actors_n = int(steps[step_id]["actors_n"]) if step_id in steps else 0
    driver = _ActorDriver(ctx, step_id, actors_n)
    try:
        driver.start()
        # R11 (Neon9 §2b): el servidor fija su inicio de ventana dentro de
        # perf_window_start, antes de que vuelva la llamada; capturando la
        # emision se obtiene una cota inferior del fin de ventana del
        # servidor sin adivinar la latencia de arranque.
        t_window_start_issue = time.monotonic()
        start = f03_common.issue_one(
            ctx,
            "server",
            "perf_window_start",
            _window_args(fixture, step_id, expected_sig=expected_sig, warmup_ms=warmup_ms,
                         duration_ms=duration_ms, sample_step_ms=sample_step_ms),
            qa_fault=fault,
        )
        ctx.record_scenario({"check": "window_start", "op_id": start.op_id, "reason": start.reason,
                             "status": start.status, "step_id": step_id})
        if start.status != "done":
            if not single:
                _write_technical(ctx, f"window_start_{start.status}_{start.reason}", step_id)
            return {"start": start, "job": "", "rows": [], "terminal": None, "fatal": not single}

        job = str(start.payload.get("str", {}).get("job") or "")
        # Fin de ventana del servidor >= esta cota (arranco no antes de la
        # emision y dura warmup_ms + duration_ms; ver Neon9 §2b).
        window_end_min = t_window_start_issue + (float(warmup_ms) + float(duration_ms)) / 1000.0
        poll_path = ctx.samples_dir / f"step_{step_id}_polls.jsonl"
        t0 = time.monotonic()
        deadline = t0 + WINDOW_DEADLINE_MS / 1000.0
        poll_period_s = POLL_EVERY_MS / 1000.0
        next_poll = t0
        cp_times = []
        if snapshots:
            cp_times = [t0 + float(warmup_ms) / 1000.0 + cp * SNAP_EVERY_MS / 1000.0 for cp in range(CP_COUNT)]
            cp_times = _final_cp_lead(cp_times)
        cp_idx = 0
        last_snap_start = None
        terminal = None
        fatal = False
        deadline_stop = False

        last_poll_issue = t0

        def _poll_if_due(force=False):
            nonlocal next_poll, terminal, fatal, last_poll_issue
            now = time.monotonic()
            if not force and now < next_poll:
                return None
            if (cp_times and terminal is None and len(cp_times) - 2 <= cp_idx < len(cp_times)
                    and window_end_min - MAINT_OP_GUARD_S <= now
                    < window_end_min + FINAL_CP_LATE_S):
                # Falta terminar el ultimo checkpoint y la ventana ya puede haber acabado: leer el terminal dejaria
                # fuera las paginas que faltan (el oraculo las cuenta solo hasta esa lectura). Se sondea tras la foto,
                # salvo que el checkpoint ya llegue demasiado tarde para contar. La franja empieza MAINT_OP_GUARD_S
                # antes para reservar tambien la latencia del propio sondeo: emitido justo antes del fin, llega con
                # la ventana ya acabada y esa lectura la cierra.
                return None
            last_poll_issue = now
            probe = _poll_job(ctx, job, step_id, poll_path)
            next_poll = time.monotonic() + poll_period_s
            if probe.status in ("timeout", "lost", "error"):
                _write_technical(ctx, f"job_read_{probe.status}_{probe.reason}", step_id)
                fatal = True
                return probe
            if probe.status == "done" and probe.payload.get("str", {}).get("state") in TERMINAL_STATES:
                terminal = probe
            return probe

        def _maintain_ok():
            return (next_poll - time.monotonic()) > WINDOW_POLL_GUARD_S

        def _maintain_ok_main():
            # bucle principal (no dentro de un snapshot): ademas del guard del poll, exige que al menos una op
            # de puente quepa antes del siguiente checkpoint.
            if not _maintain_ok():
                return False
            if cp_idx < len(cp_times) and (cp_times[cp_idx] - time.monotonic()) < MAINT_OP_GUARD_S:
                return False
            return True

        def _maintenance_deadline(snap_pages_reserved=0):
            """Minimo entre el siguiente checkpoint y el limite PRF-03 del sondeo.

            Se saltan los checkpoints ya vencidos (p.ej. el en curso dentro de un snapshot o el
            de la rama SNAP_MIN_GAP_S). Ronda 8: el sondeo entra como LIMITE
            (last_poll_issue + WINDOW_POLL_MAX_GAP_S - LOOP_TICK_S), no como su
            programacion next_poll: un pase puede seguir tras next_poll, pero
            ninguna op puede empujar la siguiente emision por encima de PRF-03.
            Sin checkpoint futuro, manda solo el limite del sondeo.
            Ronda 9 (Neon7 §2): se descuentan ademas las paginas de snapshot
            que inevitablemente corren antes del siguiente sondeo
            (snap_pages_reserved * SNAP_PAGE_RESERVE_S): en poll_cb de un
            checkpoint no final, una pagina (si quedan); en _maintain_only
            del checkpoint final, todas las que queden (no sondea entre
            paginas). Sin paginas inevitables, reserva 0 (bucle principal).
            """
            now = time.monotonic()
            poll_deadline = (last_poll_issue + WINDOW_POLL_MAX_GAP_S - LOOP_TICK_S
                             - snap_pages_reserved * SNAP_PAGE_RESERVE_S)
            for cp in cp_times[cp_idx:]:
                if cp > now:
                    return min(cp, poll_deadline)
            return poll_deadline

        def _timed_deadline(snap_pages_reserved=0):
            """Deadline de los arranques por tiempo DENTRO de un snapshot en curso.

            El siguiente checkpoint no puede empezar hasta que este snapshot acabe
            (runner de un solo hilo), asi que la hora absoluta del checkpoint no es
            el limite de una op entre paginas: manda el limite PRF-03 del sondeo,
            con la reserva de las paginas que corren antes del siguiente sondeo.
            Fuera de snapshot (bucle principal y pre-snapshot) se usa
            _maintenance_deadline, que si incluye el checkpoint."""
            return (last_poll_issue + WINDOW_POLL_MAX_GAP_S - LOOP_TICK_S
                    - snap_pages_reserved * SNAP_PAGE_RESERVE_S)

        def _next_cp():
            now = time.monotonic()
            for cp in cp_times[cp_idx:]:
                if cp > now:
                    return cp
            return None

        def _photo_limit():
            # Hasta cuando puede esperar un gesto antes de la pagina 0: el siguiente checkpoint y el hueco maximo.
            limits = [t for t in (_next_cp(), None if last_snap_start is None
                                  else last_snap_start + SNAP_MAX_WAIT_GAP_S) if t is not None]
            return min(limits) if limits else None

        def _actionable_cp():
            # Checkpoint que el bucle principal aun debe atender (aunque ya venza):
            # con el vencido, ningun arranque por tiempo retrasa su primera pagina.
            # El que aun espera el hueco minimo no se puede atender antes: hasta entonces caben gestos.
            if cp_idx >= len(cp_times):
                return None
            return cp_times[cp_idx] if last_snap_start is None else max(cp_times[cp_idx],
                                                                        last_snap_start + SNAP_MIN_GAP_S)

        def _allow_new():
            return terminal is None or str(terminal.payload.get("str", {}).get("state") or "") == "done"

        def _maintain_only(snap_pages_remaining=0):
            # El snapshot final no lee el job de la ventana (cerraria la ventana), pero la cadena de gestos
            # sigue: los snapshots duraban ~1-2 s sin mantenimiento y dejaban filas sin callback 1101.
            # Ronda 9: sin sondeo entre paginas, todas las paginas restantes
            # corren antes del siguiente sondeo: se reservan enteras.
            # Ronda 11 (Neon9 §3): sin sondeo de emergencia entre paginas
            # (podia ver el terminal tras t_end y descartar las paginas
            # siguientes en el oraculo, PRF-02 fail de Sol r6); la frescura
            # del sondeo la garantiza el pre-sondeo del checkpoint final.
            # Si ya hay fatal, se sale sin mantener (P2 de Sol r6).
            if fatal:
                return
            # Arranques por tiempo tambien sin la guarda de pase: entre paginas del
            # snapshot final no hay sondeo que los recupere si la guarda los difiere.
            driver.maintain_timed(allow_new=_allow_new(),
                                  deadline=_timed_deadline(snap_pages_remaining),
                                  cp_deadline=None)
            if _maintain_ok():
                driver.maintain(allow_new=_allow_new(),
                                deadline=_maintenance_deadline(snap_pages_remaining))
                # El mantenimiento pudo acercar un vencimiento: se atiende antes de la pagina siguiente.
                driver.maintain_timed(allow_new=_allow_new(),
                                      deadline=_timed_deadline(snap_pages_remaining),
                                      cp_deadline=None)

        def _mark_photo(inner):
            # El oraculo mide 4000..6000 ms entre fotos, y la sonda hace la foto al responder la pagina 0, hasta una
            # latencia despues de emitirla. SNAP_MIN_GAP_S cuenta por eso desde que llega la pagina 0 (primera llamada
            # de poll_cb): contando desde la emision, un checkpoint lento seguido de uno rapido quedo a 3,9 s en la
            # partida real del 4-dic (PRF-02 missing).
            first = True

            def _cb(snap_pages_remaining=0):
                nonlocal first, last_snap_start
                if first:
                    first = False
                    last_snap_start = time.monotonic()
                return inner(snap_pages_remaining)

            return _cb

        def _poll_and_maintain(snap_pages_remaining=0):
            _poll_if_due(force=not _maintain_ok())
            if fatal:
                return
            # Arranques por tiempo entre paginas: limite del sondeo como deadline
            # duro; el checkpoint absoluto no manda dentro de un snapshot en curso
            # (el siguiente snapshot no puede empezar hasta que este acabe y el
            # bucle principal lo re-evalua, tambien tras la ultima pagina).
            driver.maintain_timed(allow_new=_allow_new(),
                                  deadline=_timed_deadline(
                                      1 if snap_pages_remaining > 0 else 0),
                                  cp_deadline=None)
            if _maintain_ok():
                # Ronda 9: si quedan paginas, una pagina corre antes del
                # siguiente poll_cb (y su sondeo): se reserva una; si no
                # quedan, el siguiente sondeo es el del bucle principal.
                # El trabajo sin prisa deja sitio a las paginas que faltan antes del siguiente checkpoint: intercalado
                # entre ellas, la foto duraba mas que el checkpoint y cada una empujaba a la siguiente.
                _archive_limit = None
                if cp_idx + 1 < len(cp_times) and driver.backlog() < ARCHIVE_BACKLOG_MAX:
                    _archive_limit = cp_times[cp_idx + 1] - snap_pages_remaining * SNAP_PAGE_RESERVE_S
                driver.maintain(allow_new=_allow_new(),
                                deadline=_maintenance_deadline(1 if snap_pages_remaining > 0 else 0),
                                archive_deadline=_archive_limit)
                driver.maintain_timed(allow_new=_allow_new(),
                                      deadline=_timed_deadline(
                                          1 if snap_pages_remaining > 0 else 0),
                                      cp_deadline=None)
            if snap_pages_remaining > 0 and _allow_new() and driver.timed_due():
                # El gesto que vence no cupo por el limite del sondeo: se sondea ahora y arranca antes de la pagina. Al
                # reves esperaba la pagina y el sondeo, y el hueco entre gestos pasaba de 1 s.
                _poll_if_due(force=True)
                if fatal:
                    return
                driver.maintain_timed(allow_new=_allow_new(), deadline=_timed_deadline(1), cp_deadline=None)

        try:
            while True:
                now = time.monotonic()
                _poll_if_due()
                now = time.monotonic()
                if fatal:
                    break
                # Arranques por tiempo en cada tick, sin la guarda de pase del
                # sondeo: su proteccion es la guarda por op contra el deadline.
                driver.maintain_timed(allow_new=_allow_new(), deadline=_timed_deadline(0),
                                      cp_deadline=_actionable_cp())
                if terminal is not None:
                    tstate = str(terminal.payload.get("str", {}).get("state") or "")
                    if tstate != "done" or cp_idx >= len(cp_times) or not snapshots:
                        break
                if now > deadline:
                    _stop_job(ctx, job)
                    stop_deadline = now + 6.0
                    while time.monotonic() < stop_deadline:
                        probe = _poll_job(ctx, job, step_id, poll_path)
                        if probe.status == "done" and probe.payload.get("str", {}).get("state") in TERMINAL_STATES:
                            terminal = probe
                            break
                        time.sleep(0.05)
                    _write_technical(ctx, "wall_deadline_stop", step_id)
                    fatal = True
                    deadline_stop = True
                    break

                if cp_idx < len(cp_times) and now >= cp_times[cp_idx]:
                    if last_snap_start is not None and now < last_snap_start + SNAP_MIN_GAP_S:
                        # Checkpoint ya vencido que solo espera el hueco minimo: el trabajo sin prisa acaba antes de ese
                        # instante. Con el siguiente checkpoint como limite se metia 1 s de lecturas aqui y el retraso
                        # no se recuperaba nunca (partida real del 4-dic 02:42: el ultimo checkpoint, fuera de ventana).
                        if _maintain_ok():
                            driver.maintain(allow_new=_allow_new(),
                                            deadline=min(_maintenance_deadline(), last_snap_start + SNAP_MIN_GAP_S))
                        time.sleep(0.03)
                        continue
                    if cp_idx == len(cp_times) - 1:
                        # Ronda 12 (Sol r7): pre-sondeo justo antes del
                        # _snap_all final SIEMPRE que cabe entero antes
                        # de window_end_min (ningun sondeo puede alcanzar
                        # el fin de ventana: entre paginas no se sondea,
                        # asi PRF-02 queda seguro). Sin clausula de
                        # frescura: con 490 ms de edad (< SNAP_PAGE_RESERVE_S)
                        # y 910 ms a next_poll la de ronda 11 lo omitia y
                        # el hueco salia 2551 ms > 2500 ms (Sol r7).
                        # Ronda 13 (Neon10 camino A): si ya hay un sondeo
                        # emitido en o despues de cp_times[-1] - LOOP_TICK_S,
                        # ese sondeo ya ES el pre-sondeo (misma cota
                        # L_pre + paginas) y emitir otro empuja el tick
                        # de p0 del cp final > 6000 ms tras cp11
                        # (PRF-02 missing); se omite solo en ese caso.
                        now = time.monotonic()
                        if (last_poll_issue < cp_times[cp_idx] - LOOP_TICK_S
                                and now + MAINT_OP_GUARD_S < window_end_min):
                            _poll_if_due(force=True)
                            if fatal:
                                break
                            now = time.monotonic()
                        _snap_cb = _maintain_only
                    else:
                        _snap_cb = _poll_and_maintain
                    # Arranques por tiempo vencidos ANTES de la primera pagina
                    # (un intento por actor): la guarda del bucle principal los
                    # difiere en la zona previa al checkpoint y la siguiente
                    # oportunidad entre paginas puede tardar pagina+sondeo. En
                    # el checkpoint final, ademas, la reserva de paginas
                    # bloquea los intentos de dentro.
                    driver.maintain_timed(allow_new=_allow_new(),
                                          deadline=_timed_deadline(0),
                                          cp_deadline=_photo_limit())
                    now = time.monotonic()  # el arranque por tiempo pudo esperar: el espaciado cuenta desde la pagina
                    last_snap_start = now
                    _snap_cb = _mark_photo(_snap_cb)
                    _snap_all(ctx, step_id, poll_cb=_snap_cb)
                    if fatal:
                        break
                    cp_idx += 1
                    continue

                if _maintain_ok_main():
                    driver.maintain(allow_new=_allow_new(), deadline=_maintenance_deadline())
                time.sleep(0.03)
        finally:
            # Se liberan los jobs de gesto (y se vacia la cola de frees diferidos) pase lo que pase: fatal,
            # wall_deadline_stop, ventana cerrada o una excepcion de puente dentro del bucle. Sin este finally
            # una excepcion saltaba el finish de despues del bucle y dejaba jobs de gesto/ROAM sin liberar.
            driver.finish()
        rows = []
        rows_total = 0
        paged = {}
        if terminal is not None:
            state = terminal.payload.get("str", {}).get("state", "")
            paged = _drain_job(ctx, job, step_id, poll_path)
            rows = paged.get("rows") or []
            rows_total = int(paged.get("num", {}).get("rows_total_n", len(rows)) or len(rows))
            if state != "done":
                _write_technical(ctx, f"job_{state}_{terminal.reason}", step_id)
                fatal = True
            elif rows_total < EXPECTED_ROWS or len(rows) < EXPECTED_ROWS:
                _write_technical(ctx, "insufficient_samples", step_id,
                                 f"rows_total_n={rows_total}, rows={len(rows)}")
                fatal = True
        else:
            if not fatal:
                _write_technical(ctx, "job_no_terminal", step_id)
                fatal = True

        if job:
            _free_job(ctx, job)
        return {
            "start": start,
            "job": job,
            "rows": rows,
            "terminal": terminal,
            "fatal": fatal and not single,
            "deadline_stop": deadline_stop,
        }
    finally:
        driver.finish()


def _cleanup(ctx, fixture, *, fault=None):
    out = _apply(ctx, fixture, "cleanup", fault=fault, cleanup=True)
    if out.status != "done":
        _write_technical(ctx, f"cleanup_{out.status}_{out.reason}", "cleanup")
    return out


def _final_snap(ctx, fixture, *, fault=None):
    snap = _snap_all(ctx, "cleanup", fault=fault)
    last = snap.get("last")
    if last is not None and last.status == "done":
        payload = {
            "num": dict(last.payload.get("num") or {}),
            "rows": list(last.payload.get("rows") or []),
            "str": dict(last.payload.get("str") or {}),
        }
        gate_core.write_json(ctx.samples_dir / "final_snap.json", payload)
    return snap


def _budget_cap(fixture):
    steps = _steps(fixture)
    cap = steps.get("inc2") or DEFAULT_STEPS["inc2"]
    return {
        "objects_n": int(cap["objects_n"]),
        "infected_n": int(cap["infected_n"]),
        "animals_n": int(cap["animals_n"]),
        "actors_n": int(cap["actors_n"]),
        "wardrobe_per_actor_n": int(cap["wardrobe_per_actor_n"]),
        "children_n": int(cap["children_n"]),
        "roots_n": int(cap["roots_n"]),
        "entities_n": int(cap["entities_n"]),
    }


def _cap_maxes(cap):
    return {
        "max_objects_n": cap["objects_n"],
        "max_infected_n": cap["infected_n"],
        "max_animals_n": cap["animals_n"],
        "max_actors_n": cap["actors_n"],
        "max_wardrobe_per_actor_n": cap["wardrobe_per_actor_n"],
        "max_children_n": cap["children_n"],
        "max_combined_roots_n": cap["roots_n"],
        "max_combined_entities_n": cap["entities_n"],
    }


def _n5_stimuli(cap):
    maxes = _cap_maxes(cap)
    zero = {
        "cand_objects_n": 0,
        "cand_infected_n": 0,
        "cand_animals_n": 0,
        "cand_actors_n": 0,
        "cand_wardrobe_total_n": 0,
        "cand_wardrobe_max_per_actor_n": 0,
        "cand_extra_children_n": 0,
    }
    full = {
        "cand_objects_n": cap["objects_n"],
        "cand_infected_n": cap["infected_n"],
        "cand_animals_n": cap["animals_n"],
        "cand_actors_n": cap["actors_n"],
        "cand_wardrobe_total_n": cap["children_n"],
        "cand_wardrobe_max_per_actor_n": cap["wardrobe_per_actor_n"],
        "cand_extra_children_n": 0,
    }
    out = []

    def _add(reason, cand, overrides=None):
        m = dict(maxes)
        if overrides:
            m.update(overrides)
        out.append((reason, m, dict(cand)))

    cand = dict(zero)
    cand["cand_objects_n"] = cap["objects_n"] + 1
    _add("budget_exceeded:objects", cand)
    cand = dict(zero)
    cand["cand_infected_n"] = cap["infected_n"] + 1
    _add("budget_exceeded:infected", cand)
    cand = dict(zero)
    cand["cand_animals_n"] = cap["animals_n"] + 1
    _add("budget_exceeded:animals", cand)
    cand = dict(zero)
    cand["cand_actors_n"] = cap["actors_n"] + 1
    _add("budget_exceeded:actors", cand)
    cand = dict(zero)
    cand["cand_actors_n"] = 1
    cand["cand_wardrobe_total_n"] = cap["wardrobe_per_actor_n"] + 1
    cand["cand_wardrobe_max_per_actor_n"] = cap["wardrobe_per_actor_n"] + 1
    _add("budget_exceeded:wardrobe_per_actor", cand)
    cand = dict(zero)
    cand["cand_extra_children_n"] = cap["children_n"] + 1
    _add("budget_exceeded:children_total", cand)
    _add("budget_exceeded:combined_roots", full,
         {"max_combined_roots_n": cap["roots_n"] - 1})
    _add("budget_exceeded:combined_entities", full,
         {"max_combined_entities_n": cap["entities_n"] - 1})
    return out


def _budget_at_cap(ctx, fixture, *, fault=None):
    cap = _budget_cap(fixture)
    maxes = _cap_maxes(cap)
    cand = {
        "cand_objects_n": cap["objects_n"],
        "cand_infected_n": cap["infected_n"],
        "cand_animals_n": cap["animals_n"],
        "cand_actors_n": cap["actors_n"],
        "cand_wardrobe_total_n": cap["children_n"],
        "cand_wardrobe_max_per_actor_n": cap["wardrobe_per_actor_n"],
        "cand_extra_children_n": 0,
    }
    out = f03_common.issue_one(
        ctx, "server", "perf_budget_check", _budget_args(fixture, maxes, cand), qa_fault=fault)
    ctx.record_scenario({"check": "budget_at_cap", "op_id": out.op_id,
                         "reason": out.reason, "status": out.status})
    return out


def _n5_battery(ctx, fixture, *, fault=None):
    outs = []
    for reason, maxes, cand in _n5_stimuli(_budget_cap(fixture)):
        out = f03_common.issue_one(
            ctx, "server", "perf_budget_check", _budget_args(fixture, maxes, cand), qa_fault=fault)
        outs.append((reason, out))
        ctx.record_scenario({"check": "N5", "expected": reason, "op_id": out.op_id,
                             "reason": out.reason, "status": out.status})
    return outs


def _n1a_probe(ctx, fixture):
    start = f03_common.issue_one(
        ctx, "server", "perf_window_start",
        _window_args(fixture, "fixture", warmup_ms=0.0, duration_ms=1000.0, sample_step_ms=1000.0),
        qa_fault="single_sample")
    ctx.record_scenario({"check": "N1a", "op_id": start.op_id, "reason": start.reason,
                         "status": start.status})
    job = str(start.payload.get("str", {}).get("job") or "")
    if start.status != "done" or not job:
        return start
    poll_path = ctx.samples_dir / "step_fixture_polls.jsonl"
    deadline = time.monotonic() + 15.0
    terminal = None
    while time.monotonic() < deadline:
        probe = _poll_job(ctx, job, "fixture", poll_path)
        if probe.status == "done" and probe.payload.get("str", {}).get("state") in TERMINAL_STATES:
            terminal = probe
            break
        time.sleep(0.1)
    if terminal is not None:
        _drain_job(ctx, job, "fixture", poll_path)
    _free_job(ctx, job)
    return start


def _n1b_probe(ctx, fixture):
    wrong_sig = "world=chernarusplus;addons_n=51;patches_n=319"
    pre = f03_common.issue_one(
        ctx, "server", "perf_preflight",
        _preflight_args(fixture) | {"str": dict(_preflight_args(fixture)["str"], expected_modset_sig=wrong_sig)})
    ctx.record_scenario({"check": "N1b_preflight", "op_id": pre.op_id, "reason": pre.reason,
                         "status": pre.status})
    win = f03_common.issue_one(
        ctx, "server", "perf_window_start",
        _window_args(fixture, "fixture", expected_sig=wrong_sig))
    ctx.record_scenario({"check": "N1b_window", "op_id": win.op_id, "reason": win.reason,
                         "status": win.status})
    return pre, win


def _n2_client(ctx, fixture):
    out = f03_common.issue_one(
        ctx, "client", "perf_snap", _snap_args("inc2", 0, 0))
    ctx.record_scenario({"check": "N2", "op_id": out.op_id, "reason": out.reason,
                         "status": out.status})
    return out


def _n4_area(ctx, fixture):
    pre_snap = _snap_all(ctx, "inc2", fault="foreign_present")
    rej = f03_common.issue_one(
        ctx, "server", "perf_preflight", _preflight_args(fixture), qa_fault="area_not_clear")
    post_snap = _snap_all(ctx, "inc2", fault="foreign_present")
    clean_snap = _snap_all(ctx, "inc2")
    ctx.record_scenario({"check": "N4", "op_id": rej.op_id, "reason": rej.reason,
                         "status": rej.status,
                         "pre_snap": pre_snap["last"].op_id if pre_snap.get("last") else "",
                         "post_snap": post_snap["last"].op_id if post_snap.get("last") else "",
                         "clean_snap": clean_snap["last"].op_id if clean_snap.get("last") else ""})
    return rej


def _n6_cleanup_is_clean(cleanup):
    """True when the closing cleanup is done and reports an effective (clean) teardown."""
    payload = getattr(cleanup, "payload", None) or {}
    status = str((payload.get("str") or {}).get("cleanup_status") or "")
    return getattr(cleanup, "status", "") == "done" and status == "clean"


def _n6_final_has_no_own_entities(final):
    """True when the final raw snapshot shows 0 own roots/entities and no rows."""
    last = (final or {}).get("last")
    if last is None or getattr(last, "status", "") != "done":
        return False
    if (final or {}).get("rows"):
        return False
    num = (getattr(last, "payload", None) or {}).get("num") or {}
    for key in ("roots_alive_n", "entities_alive_n"):
        try:
            if float(num.get(key, -1)) != 0.0:
                return False
        except (TypeError, ValueError):
            return False
    return True


def _n6_closure_allows_skip(confirmation, cleanup, final):
    """Brief 2026-11-14-m1-f0.3-s-perf-brief.md:151: skip cycle 2 preflight only on a
    confirmed retirement, an effective cleanup and a final snapshot with 0 own entities."""
    return (
        bool((confirmation or {}).get("ok"))
        and _n6_cleanup_is_clean(cleanup)
        and _n6_final_has_no_own_entities(final)
    )


def _n6_foreign(ctx, fixture):
    before = _snap_all(ctx, "inc2")
    inj = _snap_all(ctx, "inc2", inject=1)
    c1 = _cleanup(ctx, fixture)
    after_partial = _snap_all(ctx, "inc2")
    op = f03_common.await_operator(
        ctx,
        step="bench_reset_foreign",
        action="bench_reset_foreign",
        instructions="Retira el contenido ajeno de los dos Rag preservados y confirma.",
        predicate=None,
        timeout_s=300.0,
    )
    ctx.record_scenario({"check": "bench_reset_foreign", "ok": bool(op.get("ok")),
                         "reason": str(op.get("reason") or "")})
    retirement = _snap_all(ctx, "inc2")
    c1_status = str(c1.payload.get("str", {}).get("cleanup_status") or "")
    if c1_status == "clean":
        c2 = c1
    else:
        c2 = _cleanup(ctx, fixture)
    final = _final_snap(ctx, fixture)
    ctx.record_scenario({"check": "N6", "before": before["last"].op_id if before.get("last") else "",
                         "inj": inj["last"].op_id if inj.get("last") else "",
                         "c1": c1.op_id, "after_partial": after_partial["last"].op_id if after_partial.get("last") else "",
                         "retirement": retirement["last"].op_id if retirement.get("last") else "",
                         "c2": c2.op_id, "final": final["last"].op_id if final.get("last") else ""})
    return _n6_closure_allows_skip(op, c2, final)


def _run_negative_battery(ctx, fixture):
    _snap_all(ctx, "inc2")
    _n1a_probe(ctx, fixture)
    _n1b_probe(ctx, fixture)
    _n2_client(ctx, fixture)
    _budget_at_cap(ctx, fixture)
    _n5_battery(ctx, fixture)
    _n4_area(ctx, fixture)
    _snap_all(ctx, "inc2")
    return _n6_foreign(ctx, fixture)


def _run_run_part(ctx):
    fixture = _fixture()
    fases = _fases()
    fatal = False
    run_battery = False
    if _fase_on(fases, "S0"):
        pf = _preflight_wait_director(ctx, fixture)
        if pf.status != "done":
            _write_technical(ctx, f"preflight_{pf.status}_{pf.reason}", "S0")
            fatal = True
            if pf.reason == "lease_expired":
                # E1: a load order must be present to show the effect was blocked.
                _apply(ctx, fixture, "base")
                run_battery = True
    else:
        pf = None
    if not fatal:
        for step_id in STEP_ORDER:
            tag = {"base": "S1", "fixture": "S2", "inc1": "S3", "inc2": "S4"}.get(step_id, step_id)
            if not _fase_on(fases, tag) and not _fase_on(fases, step_id):
                continue
            if pf is not None and pf.status != "done":
                break
            apply = _apply(ctx, fixture, step_id)
            if apply.status != "done":
                _write_technical(ctx, f"apply_{apply.status}_{apply.reason}", step_id)
                fatal = True
                break
            window = _run_window(ctx, fixture, step_id)
            if window.get("fatal"):
                fatal = True
                break
        run_battery = not fatal and fases is None
    bench_ok = None
    if run_battery:
        bench_ok = _run_negative_battery(ctx, fixture)
    if not fatal:
        if fases is None and bench_ok is not False:
            pf2 = _preflight(ctx, fixture)
            if pf2.status != "done":
                _write_technical(ctx, f"preflight_cycle2_{pf2.status}_{pf2.reason}", "S0")
        _final_snap(ctx, fixture)
    else:
        _final_snap(ctx, fixture)


def _mutant_fault(name):
    return s_perf_mutants.MUTANT_QA_FAULTS.get(name)


def _run_mutant_part(ctx, mutant_id):
    fixture = _fixture()
    fault = _mutant_fault(mutant_id)
    target = ""
    effect = {"mutant": mutant_id, "qa_fault": fault or ""}
    if mutant_id == "empty_req_classes":
        pf = _preflight(ctx, fixture, classes_csv="")
    else:
        pf = _preflight_wait_director(ctx, fixture)
    if pf.status != "done":
        _write_technical(ctx, f"preflight_{pf.status}_{pf.reason}", "S0")
    if mutant_id == "empty_req_classes":
        target = pf.op_id
        effect.update({"preflight_status": pf.status, "preflight_reason": pf.reason, "classes_csv": ""})
    elif mutant_id == "obs_class_mismatch":
        apply = _apply(ctx, fixture, "fixture")
        target = apply.op_id
        seen = 0
        for a in range(int(_steps(fixture)["fixture"].get("actors_n") or 0) or 1):
            ax, _ay, az = s_perf_eval.spawn_pos_actor(a)
            out = _actor_call(
                ctx, "act_observe", nums={"center_x_m": ax, "center_z_m": az, "radius_m": OBS_ACTOR_RADIUS_M},
                fault=fault)
            seen += 1 if out.status == "done" else 0
        effect.update({"observe_done_n": seen, "apply_status": apply.status})
    elif mutant_id == "client_fps":
        apply = _apply(ctx, fixture, "base")
        target = apply.op_id
        out = f03_common.issue_one(
            ctx, "client", "perf_snap", _snap_args("base", 0, 0), qa_fault="allow_client_perf")
        effect.update({"client_status": out.status, "client_reason": out.reason})
    elif mutant_id == "overload_floor":
        apply = _apply(ctx, fixture, "base")
        _run_window(ctx, fixture, "base")
        apply_f = _apply(ctx, fixture, "fixture")
        target = apply_f.op_id if apply_f.status == "done" else apply.op_id
        w = _run_window(ctx, fixture, "fixture", fault=fault)
        effect.update({"fixture_fatal": bool(w.get("fatal")), "fixture_apply": apply_f.status})
    elif mutant_id == "accept_budget_exceeded":
        apply = _apply(ctx, fixture, "fixture")
        target = apply.op_id
        cap = _budget_cap(fixture)
        maxes = _cap_maxes(cap)
        cand = {
            "cand_objects_n": cap["objects_n"] + 1,
            "cand_infected_n": 0,
            "cand_animals_n": 0,
            "cand_actors_n": 0,
            "cand_wardrobe_total_n": 0,
            "cand_wardrobe_max_per_actor_n": 0,
            "cand_extra_children_n": 0,
        }
        out = f03_common.issue_one(
            ctx, "server", "perf_budget_check", _budget_args(fixture, maxes, cand), qa_fault=fault)
        target = out.op_id
        effect.update({"budget_status": out.status, "budget_reason": out.reason})
    else:
        apply = _apply(ctx, fixture, "fixture")
        target = apply.op_id
        warmup, duration = WARMUP_MS, DURATION_MS
        if mutant_id == "short_window":
            warmup, duration = 5000.0, 15000.0
        w = _run_window(ctx, fixture, "fixture", fault=fault, warmup_ms=warmup, duration_ms=duration)
        effect.update({"window_fatal": bool(w.get("fatal")), "rows": len(w.get("rows") or [])})
    ctx.write_injection(
        mutant=mutant_id,
        kind="qa_fault",
        target=target or pf.op_id,
        observable_effect=effect,
    )


def _fases():
    """Relanzar por fases con DSBX_QA_FASES (p.ej. ``S0,S2``). Vacio = secuencia completa."""
    raw = os.environ.get("DSBX_QA_FASES", "").strip()
    if not raw:
        return None
    wanted = {p.strip() for p in raw.split(",") if p.strip()}
    return wanted or None


def _fase_on(wanted, name):
    return wanted is None or name in wanted


def _planned_parts(part_arg):
    all_parts = ["run"] + [f"mut-{name}" for name in s_perf_mutants.EXPECTED_MUTANTS]
    if part_arg == "all":
        return all_parts
    if part_arg not in all_parts:
        raise ValueError(f"unknown part {part_arg!r} for {SPIKE_ID}")
    return [part_arg]


def run_part(args, base_dir, argv, part_name, *, mutant_id=None):
    base_dir = Path(base_dir)
    verdict = None
    with f03_common.PartContext(
        base_dir=base_dir,
        part_name=part_name,
        spike_id=SPIKE_ID,
        args=args,
        argv=argv,
    ) as ctx:
        try:
            if ctx.startup_reason is None:
                if part_name == "run":
                    _run_run_part(ctx)
                else:
                    _run_mutant_part(ctx, mutant_id or part_name[4:])
        finally:
            if ctx.startup_reason is None:
                try:
                    _cleanup(ctx, _fixture())
                except Exception:  # noqa: BLE001 - el cierre no puede enmascarar el fallo original
                    pass
                try:
                    _final_snap(ctx, _fixture())
                except Exception:  # noqa: BLE001
                    pass
        ctx.finalize_manifest()

    verdict = s_perf_eval.evaluate(base_dir / part_name)
    gate_core.write_json(base_dir / part_name / "verdict.json", verdict)
    return verdict


def run(args, evidence, argv):
    base_dir = Path(evidence)
    part_arg = getattr(args, "part", "all") or "all"
    parts = _planned_parts(part_arg)
    started_utc = gate_core.utc_now()
    last_verdict = None
    for part_name in parts:
        last_verdict = run_part(args, base_dir, argv, part_name)
    if not (base_dir / "manifest.json").is_file():
        gate_core.write_json(
            base_dir / "manifest.json",
            gate_core.make_manifest("spike", SPIKE_ID, args, argv, started_utc, gate_core.utc_now()),
        )
    if part_arg != "all":
        return int(last_verdict.get("exit_code", 2)) if last_verdict else 2
    agg = f03_common.aggregate_spike(base_dir, SPIKE_ID)
    return int(agg["exit_code"])
