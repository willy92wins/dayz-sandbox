"""Runner de S-tiempo (brief F0.3 S-tiempo §4, S0-S4).

Toda orden va por f03_common.issue_one(ctx, "server", ...) y todo env_set de
la corrida pasa por submit_env_set, que registra backend_gate en
samples/scenario.jsonl antes de encolar (brief §4).
"""

import time
from pathlib import Path

import f03_common
import gate_core
import s_tiempo_eval
import s_tiempo_mutants
import wire

SPIKE_ID = "S-tiempo"
REPO_ROOT = Path(__file__).resolve().parents[2]
PHENOMENA = ("overcast", "fog", "rain")


def _planned_parts(part_arg):
    all_parts = ["run"] + [f"mut-{name}" for name in s_tiempo_mutants.EXPECTED_MUTANTS]
    if part_arg == "all":
        return all_parts
    if part_arg not in all_parts:
        raise ValueError(f"unknown part {part_arg!r} for {SPIKE_ID}")
    return [part_arg]


def _num(outcome):
    if outcome is None or outcome.status != "done":
        return {}
    return outcome.payload.get("num") or {}


def submit_env_set(ctx, step, case_id, request_dict, qa_fault=None, bypass_gate=False):
    """Compuerta del backend (brief §4): valida, registra backend_gate y solo encola si es valida."""
    request = {str(k): float(v) for k, v in request_dict.items()}
    ok, reason = s_tiempo_eval.validate_env_request(request)
    if ok or bypass_gate:
        ctx.record_scenario(
            {
                "ev": "backend_gate",
                "step": step,
                "case_id": case_id,
                "decision": "accepted",
                "reason": "ok" if ok else "bypass_gate",
                "request": request,
                "h_ms": ctx.now_h_ms(),
                "op_id": ctx.peek_next_op_id(),
            }
        )
        return f03_common.issue_one(
            ctx, "server", "env_set", wire.pack_payload(scalars_num=request), qa_fault=qa_fault
        )
    ctx.record_scenario(
        {
            "ev": "backend_gate",
            "step": step,
            "case_id": case_id,
            "decision": "rejected",
            "reason": reason,
            "request": request,
            "h_ms": ctx.now_h_ms(),
        }
    )
    return None


def _env_read(ctx, sim_dt_ms=0.0):
    nums = {}
    if sim_dt_ms and ctx.build == "offline":
        nums = {"sim_dt_ms": float(sim_dt_ms)}
    return f03_common.issue_one(ctx, "server", "env_read", wire.pack_payload(scalars_num=nums))


def poll_env_converged(ctx, set_outcome, sim_dt_ms=0.0):
    """Lectura de cierre tras un env_set (brief §4): hasta conv_b==1.0 o tick-set>=1000 ms."""
    set_num = _num(set_outcome)
    set_tick = float(set_num.get("set_tick_ms", 0.0))
    last = None
    for attempt in range(200):
        last = _env_read(ctx, sim_dt_ms=sim_dt_ms if attempt == 0 else 0.0)
        num = _num(last)
        if not num:
            break
        if float(num.get("conv_b", 0.0)) == 1.0 or float(num.get("tick_ms", 0.0)) - set_tick >= 1000.0:
            return last
        if ctx.build != "offline":
            time.sleep(0.1)
        else:
            time.sleep(0.01)
    return last


def _record_check(ctx, step, case_id, target, read_outcome, last_set, last_date_set=None):
    ready, reason = s_tiempo_eval.check_env_ready(target, read_outcome, last_set, last_date_set)
    ctx.record_scenario(
        {
            "ev": "check_env_ready",
            "step": step,
            "case_id": case_id,
            "ready": bool(ready),
            "reason": reason,
            "read_op_id": getattr(read_outcome, "op_id", None),
            "set_op_id": getattr(last_set, "op_id", None),
        }
    )
    return ready, reason


def _clone_with_num(base, updates):
    num = dict(_num(base))
    num.update(updates)
    return f03_common.OpOutcome(
        op_id=base.op_id, peer=base.peer, verb=base.verb, status=base.status,
        reason=base.reason, dup=base.dup, issued_ms=base.issued_ms,
        recv_ms=base.recv_ms, done_ms=base.done_ms, frame_recv=base.frame_recv,
        frame_done=base.frame_done, read=base.read,
        payload={"num": num, "str": {}, "rows": []},
    )


def _watch_violation(ctx, rows, pa_num):
    """Condicion de parada anticipada de mutantes en partida (brief §4 S1)."""
    preset_a = s_tiempo_eval.load_cases()["preset_a"]
    set_tick = float(pa_num.get("set_tick_ms", 0.0))
    for row in rows or []:
        if float(row.get("row_kind_n", -1.0)) == 2.0:
            return True
        for p in PHENOMENA:
            if abs(float(row.get(f"{p}_actual", 0.0)) - float(preset_a[p])) > 0.01:
                return True
        try:
            row_min = s_tiempo_eval.parse_date_minutes(row)
            worst_min = s_tiempo_eval.parse_date_minutes(row, prefix="worst_")
        except ValueError:
            return True
        target_min = s_tiempo_eval.parse_date_minutes(preset_a)
        for actual_min, t_ms in ((row_min, float(row.get("tick_ms", set_tick))),
                                 (worst_min, float(row.get("worst_date_tick_ms", set_tick)))):
            expected = target_min + ((t_ms - set_tick) / 60000.0) * 1.0
            if s_tiempo_eval._date_minute_mismatch(actual_min, expected):
                return True
    return False


def _run_watch(ctx, part_name, pa_set):
    watch_nums = {"converge_budget_ms": 1000.0, "duration_ms": 300000.0, "sample_step_ms": 15000.0}
    if ctx.build == "offline":
        watch_nums["sim_run_ms"] = 300000.0
    watch = f03_common.issue_one(ctx, "server", "env_watch_start", wire.pack_payload(scalars_num=watch_nums))
    job_id = watch.payload["str"].get("job")
    ctx.record_scenario({"ev": "watch_started", "step": "S1", "watch_op_id": watch.op_id, "job": job_id})
    if ctx.build != "offline" and job_id:
        pa_num = _num(pa_set)
        deadline_start = time.monotonic()
        next_deadline = deadline_start + 5.0
        is_mutant = part_name.startswith("mut-")
        while time.monotonic() - deadline_start < 400.0:
            wait = next_deadline - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            next_deadline += 5.0
            jr = f03_common.issue_one(
                ctx, "server", "job_read",
                wire.pack_payload(scalars_str={"job": job_id}, scalars_num={"page_n": 0.0}),
            )
            state = jr.payload["str"].get("state", "")
            if state in f03_common.TERMINAL_JOB_STATES:
                break
            if is_mutant and float(jr.payload["num"].get("elapsed_dtsum_ms", 0.0)) >= 15000.0:
                if _watch_violation(ctx, jr.payload["rows"], pa_num):
                    f03_common.issue_one(
                        ctx, "server", "job_stop", wire.pack_payload(scalars_str={"job": job_id})
                    )
                    break
    paged = f03_common.read_job_pages(ctx, "server", job_id)
    f03_common.issue_one(ctx, "server", "job_free", wire.pack_payload(scalars_str={"job": job_id}))
    end_read = _env_read(ctx)
    ctx.record_scenario(
        {"ev": "s1_end_read", "step": "S1", "s1_end_read_op_id": end_read.op_id, "watch_op_id": watch.op_id}
    )
    return watch, paged, end_read


def _write_fault_injection(ctx, mutant, target_op_id, pa_set, paged, end_read):
    end_num = _num(end_read)
    pa_num = _num(pa_set)
    if mutant.startswith("forecast_only_"):
        p = mutant[len("forecast_only_"):]
        effect = {f"{p}_forecast": float(end_num.get(f"{p}_forecast", 0.0)),
                  f"{p}_actual": float(end_num.get(f"{p}_actual", 0.0))}
    elif mutant == "time_drift":
        try:
            actual_min = s_tiempo_eval.parse_date_minutes(end_num)
            target_min = s_tiempo_eval.parse_date_minutes(s_tiempo_eval.load_cases()["preset_a"])
            expected = target_min + ((float(end_num["tick_ms"]) - float(pa_num["set_tick_ms"])) / 60000.0)
            err = abs(actual_min - expected)
        except (ValueError, KeyError):
            err = 0.0
        effect = {"date_err_min": float(err),
                  "tick_delta_ms": float(end_num.get("tick_ms", 0.0)) - float(pa_num.get("set_tick_ms", 0.0))}
    elif mutant == "time_blip":
        preset_a = s_tiempo_eval.load_cases()["preset_a"]
        target_min = s_tiempo_eval.parse_date_minutes(preset_a)
        set_tick = float(pa_num.get("set_tick_ms", 0.0))
        worst_minute = float(end_num.get("minute_n", 0.0))
        worst_err = -1.0
        for row in paged["rows"]:
            try:
                err = abs(
                    s_tiempo_eval.parse_date_minutes(row)
                    - (target_min + ((float(row["tick_ms"]) - set_tick) / 60000.0))
                )
            except (ValueError, KeyError):
                continue
            if err > worst_err:
                worst_err = err
                worst_minute = float(row.get("minute_n", worst_minute))
        effect = {"blip_end_dtsum_ms": 10000.0, "blip_start_dtsum_ms": 5000.0,
                  "worst_minute_n": float(worst_minute)}
    else:
        effect = {"qa_fault": mutant}
    ctx.write_injection(mutant=mutant, kind="qa_fault", target=target_op_id, observable_effect=effect)


def _run_scenario(ctx, part_name):
    cases = s_tiempo_eval.load_cases()
    baseline_init = cases["baseline_init"]
    preset_a = cases["preset_a"]
    preset_b = cases["preset_b"]
    partial_fog = cases["partial_fog"]
    mutant = part_name[len("mut-"):] if part_name.startswith("mut-") else None
    qa_fault = mutant if mutant in s_tiempo_mutants.QA_FAULT_MUTANTS else None

    # S0: ancla del contador en partida y baseline_init (brief §4 S0).
    if ctx.build != "offline":
        anchor = _env_read(ctx)
        ctx.record_scenario({"ev": "counter_anchor", "step": "S0", "anchor_op_id": anchor.op_id})
    s0_set = submit_env_set(ctx, "S0", "baseline_init", baseline_init)
    s0_read = poll_env_converged(ctx, s0_set)
    _record_check(ctx, "S0", "baseline_init", baseline_init, s0_read, s0_set, s0_set)

    # S1: preset_a, ventana de 300 s y restauracion limpia en todas las partes.
    pa_set = submit_env_set(ctx, "S1", "preset_a", preset_a, qa_fault=qa_fault)
    _watch_out, paged, s1_end_read = _run_watch(ctx, part_name, pa_set)
    if qa_fault is not None:
        _write_fault_injection(ctx, qa_fault, pa_set.op_id, pa_set, paged, s1_end_read)
    a_clean_set = submit_env_set(ctx, "S1", "preset_a_clean", preset_a)
    a_clean_read = poll_env_converged(ctx, a_clean_set)
    _record_check(ctx, "S1", "preset_a_clean", preset_a, a_clean_read, a_clean_set, a_clean_set)

    # S2: negativas del backend entre pre y post, sin ordenes al juego.
    pre = _env_read(ctx)
    ctx.record_scenario({"ev": "s2_pre", "step": "S2", "pre_op_id": pre.op_id})
    for idx_inv, inv_req in enumerate(cases["invalid_cases"]):
        is_bypass_case = (
            mutant == "bypass_range_gate" and float(inv_req.get("overcast", 0.0)) == 1.2
        )
        out = submit_env_set(
            ctx, "S2", f"invalid_{idx_inv}", inv_req, bypass_gate=is_bypass_case
        )
        if is_bypass_case and out is not None:
            ctx.write_injection(
                mutant="bypass_range_gate", kind="scenario", target=out.op_id,
                observable_effect={
                    "enqueued_verb": "env_set", "peer_reason": out.reason, "peer_status": out.status,
                },
            )
    post = _env_read(ctx)
    ctx.record_scenario({"ev": "s2_post", "step": "S2", "post_op_id": post.op_id})

    # S3: preset_b, avance >=125 s y partial_fog conservando el origen de fecha.
    b_set = submit_env_set(ctx, "S3", "preset_b", preset_b)
    b_read = poll_env_converged(ctx, b_set)
    _record_check(ctx, "S3", "preset_b", preset_b, b_read, b_set, b_set)
    if ctx.build == "offline":
        _env_read(ctx, sim_dt_ms=125000.0)
    else:
        b_num = _num(b_set)
        for _ in range(400):
            adv = _env_read(ctx)
            adv_num = _num(adv)
            if float(adv_num.get("tick_ms", 0.0)) - float(b_num.get("set_tick_ms", 0.0)) >= 125000.0:
                break
            time.sleep(1.0)
    partial_set = submit_env_set(ctx, "S3", "partial_fog", partial_fog)
    partial_read = poll_env_converged(ctx, partial_set)
    merged_b_fog = {**preset_b, **partial_fog}
    _record_check(ctx, "S3", "partial_fog", merged_b_fog, partial_read, partial_set, b_set)

    # S4: divergencia y restauracion aisladas por fenomeno (brief §4 S4a-S4c).
    merged_ov = {**merged_b_fog, "overcast": 0.85}
    s4_specs = (
        ("overcast", {"overcast": 0.85, "interp_s": 600.0, "min_dur_s": 600.0},
         {"overcast": 0.85, "interp_s": 0.0}, merged_ov),
        ("fog", {"fog": 0.90, "interp_s": 600.0, "min_dur_s": 600.0},
         {"fog": 0.40, "interp_s": 0.0}, {**merged_ov, "fog": 0.90}),
        ("rain", {"rain": 0.75, "interp_s": 600.0, "min_dur_s": 600.0},
         {"rain": 0.0, "interp_s": 0.0}, {**merged_ov, "rain": 0.75}),
    )
    restored = {}
    for p, div_req, rest_req, div_target in s4_specs:
        div_set = submit_env_set(ctx, "S4", f"{p}_div", div_req)
        div_read = _env_read(ctx)
        _record_check(ctx, "S4", f"{p}_div", div_target, div_read, div_set, b_set)
        rest_set = submit_env_set(ctx, "S4", f"{p}_rest", rest_req)
        rest_read = poll_env_converged(ctx, rest_set)
        _record_check(ctx, "S4", f"{p}_rest", merged_ov, rest_read, rest_set, b_set)
        restored[p] = (rest_set, rest_read)

    # Negativas post-convergencia de S4 (brief §4 S4, N20/N22): el oraculo las recalcula.
    rain_rest_set, rain_restored_read = restored["rain"]
    rr_num = _num(rain_restored_read)
    for p in PHENOMENA:
        shifted = s_tiempo_eval.shift_from_actual_in_range(float(rr_num.get(f"{p}_actual", 0.0)), 0.015)
        clone = _clone_with_num(rain_restored_read, {f"{p}_actual": shifted})
        _record_check(ctx, "S4", f"post_conv_actual_{p}", merged_ov, clone, rain_rest_set, b_set)
        shifted_target = {**merged_ov, p: shifted}
        _record_check(ctx, "S4", f"post_conv_target_{p}", shifted_target, rain_restored_read, rain_rest_set, b_set)
    unconv = _clone_with_num(
        rain_restored_read,
        {"conv_b": 0.0, "conv_dtsum_ms": -1.0, "conv_frame": -1.0, "conv_tick_ms": -1.0},
    )
    _record_check(ctx, "S4", "post_conv_unconverged", merged_ov, unconv, rain_rest_set, b_set)
    _record_check(ctx, "S4", "stale_b_read", merged_b_fog, b_read, partial_set, b_set)
    bad_date_target = {**merged_ov, "hour_n": 14, "minute_n": 33}
    _record_check(ctx, "S4", "date_shifted", bad_date_target, rain_restored_read, rain_rest_set, b_set)
    _record_check(ctx, "S4", "invalid_target", {**merged_ov, "overcast": 1.20},
                  rain_restored_read, rain_rest_set, b_set)


def run_part(args, base_dir, argv, part_name):
    with f03_common.PartContext(
        base_dir=Path(base_dir), part_name=part_name, spike_id=SPIKE_ID, args=args, argv=argv
    ) as ctx:
        if ctx.startup_reason is None:
            try:
                _run_scenario(ctx, part_name)
            except Exception as exc:  # la evidencia queda evaluable; el oraculo decide
                ctx.record_scenario(
                    {"ev": "runner_error", "error": f"{type(exc).__name__}: {exc}", "part": part_name}
                )
        ctx.collect_probe_budget_logs()
        ctx.finalize_manifest()
    part_dir = Path(base_dir) / part_name
    verdict = s_tiempo_eval.evaluate(part_dir, repo_root=REPO_ROOT)
    gate_core.write_json(part_dir / "verdict.json", verdict)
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
    all_parts = _planned_parts("all")
    if part_arg != "all" and not all((base_dir / p / "verdict.json").is_file() for p in all_parts):
        return int(last_verdict.get("exit_code", 2)) if last_verdict else 2
    agg = f03_common.aggregate_spike(base_dir, SPIKE_ID, repo_root=REPO_ROOT)
    return int(agg["exit_code"])

