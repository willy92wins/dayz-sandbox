# Peek p11 vs p12 for S3-04/05/07/08/09 triage. Offline only.
from __future__ import annotations

import json
import pathlib
from collections import defaultdict

P12 = pathlib.Path(r"C:\tmp\dsbx-m1-noche\dia_res\s3_2bf7c32_p12_portatil")
P11 = pathlib.Path(
    r"C:\tmp\dsbx-m1-noche\dia_res\s3_e54e3be_p11_portatil"
    r"\s3_partida_e54e3be_20261129T104148Z"
)
OUT = pathlib.Path(r"C:\tmp\dsbx-sp-s3-impl24\_encargo\fix17\peek_p12_out.txt")


def load_jsonl(path):
    rows = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            o["_line"] = i
            rows.append(o)
    return rows


def n(o, k):
    v = o.get(k)
    if isinstance(v, (int, float)):
        return float(v)
    return None


def t(o, k):
    v = o.get(k)
    return v if isinstance(v, str) else None


def job_id(o):
    for k in ("job_id", "job", "start_op_id"):
        v = o.get(k)
        if isinstance(v, str) and v:
            return v
    args = o.get("args") if isinstance(o.get("args"), dict) else {}
    for k in ("job", "job_id"):
        v = args.get(k)
        if isinstance(v, str) and v:
            return v
    return None


def summarize(label, root):
    bridge = root / "evidence" / "run" / "samples" / "bridge.jsonl"
    scen = root / "evidence" / "run" / "samples" / "scenario.jsonl"
    verdict = root / "evidence" / "run" / "verdict.json"
    lines = [f"===== {label} {root} ====="]
    if verdict.exists():
        v = json.loads(verdict.read_text(encoding="utf-8"))
        lines.append("verdict=" + v.get("verdict", "?"))
        for c in v.get("checks") or []:
            if c.get("status") != "pass":
                lines.append("  %s %s %s" % (c["id"], c["status"], c["detail"]))
    rows = load_jsonl(bridge)
    lines.append("bridge_rows=%d" % len(rows))
    verbs = defaultdict(int)
    for r in rows:
        verbs[r.get("verb") or r.get("kind") or r.get("type") or "?"] += 1
    lines.append("top_kinds=" + ", ".join("%s=%d" % x for x in sorted(verbs.items(), key=lambda kv: -kv[1])[:20]))

    scen_rows = load_jsonl(scen) if scen.exists() else []
    lines.append("scenario_rows=%d" % len(scen_rows))
    for r in scen_rows:
        lines.append(
            "  scen check=%s kind=%s start=%s stop=%s emote=%s"
            % (r.get("check"), r.get("kind"), r.get("start_op_id"), r.get("stop_op_id"), r.get("emote_key"))
        )

    # Enqueue/result
    enq = [r for r in rows if r.get("verb") == "job_start" or r.get("kind") == "enq" or "job_start" in str(r.get("verb"))]
    # Classify by verb
    by_verb = defaultdict(list)
    for r in rows:
        by_verb[str(r.get("verb") or "")].append(r)

    lines.append("verbs_exact=" + ", ".join("%s=%d" % (k, len(v)) for k, v in sorted(by_verb.items(), key=lambda kv: -len(kv[1]))))

    # Job starts
    starts = [r for r in rows if r.get("verb") in ("job_start", "enq") or (r.get("type") == "enq" and "job" in str(r))]
    # Look at typical s3 bridge shape
    sample_keys = set()
    for r in rows[:50]:
        sample_keys |= set(r.keys())
    lines.append("sample_keys=" + ",".join(sorted(sample_keys)[:80]))

    # Find rows with emote_key / observed_end_cause
    emote_rows = [r for r in rows if r.get("emote_key") or r.get("observed_end_cause") or r.get("kind") == "sample"]
    lines.append("emote_or_cause_rows=%d" % len(emote_rows))

    # Group samples by job
    jobs = defaultdict(list)
    for r in rows:
        jid = r.get("job") or (r.get("args") or {}).get("job") if isinstance(r.get("args"), dict) else None
        if not jid:
            jid = r.get("start_id")
        if jid:
            jobs[jid].append(r)
    lines.append("job_groups=%d" % len(jobs))

    # Look at meta rows
    meta_states = defaultdict(int)
    for r in rows:
        st = None
        if isinstance(r.get("meta"), dict):
            st = (r["meta"].get("str") or {}).get("state")
        st = st or r.get("state")
        if st:
            meta_states[st] += 1
    lines.append("states=" + str(dict(meta_states)))

    # Print first 3 rows
    for r in rows[:3]:
        lines.append("FIRST " + json.dumps({k: r[k] for k in list(r)[:15]}, default=str)[:400])

    return lines, rows, scen_rows


def analyze_jobs(label, rows, scen_rows):
    lines = [f"----- jobs {label} -----"]
    # Typical probe jsonl: type=enq/result/sample
    types = defaultdict(int)
    for r in rows:
        types[r.get("type") or r.get("ch") or "?"] += 1
    lines.append("types=" + str(dict(types)))

    enqs = [r for r in rows if r.get("verb") == "job_start" or (r.get("type") == "enq" and r.get("verb") in (None, "job_start", "job_stop", "job_read"))]
    # Broader
    enq2 = [r for r in rows if str(r.get("verb", "")).startswith("job_")]
    lines.append("job_verbs=%d" % len(enq2))
    for r in enq2[:40]:
        args = r.get("args") if isinstance(r.get("args"), dict) else {}
        lines.append(
            "  L%s verb=%s op=%s peer=%s kind=%s emote=%s case=%s mode=%s state=%s"
            % (
                r.get("_line"),
                r.get("verb"),
                r.get("op_id") or r.get("id"),
                r.get("peer"),
                args.get("kind") or r.get("kind"),
                args.get("emote_key"),
                args.get("test_case"),
                args.get("mode"),
                r.get("status") or r.get("state"),
            )
        )

    # Samples with emote_key
    by_ekey = defaultdict(list)
    by_cause = defaultdict(int)
    combat_term = []
    for r in rows:
        ek = r.get("emote_key")
        if ek:
            by_ekey[ek].append(r)
        c = r.get("observed_end_cause")
        if c:
            by_cause[c] += 1
        if r.get("emote_state") == "terminado":
            combat_term.append(r)
    lines.append("emote_keys=" + ", ".join("%s=%d" % (k, len(v)) for k, v in sorted(by_ekey.items())))
    lines.append("end_causes=" + str(dict(by_cause)))
    lines.append("terminado_n=%d" % len(combat_term))

    # Per emote: start/finish
    for ek, rs in sorted(by_ekey.items()):
        started = sum(1 for x in rs if x.get("started_b") in (1, 1.0, True) or x.get("em_is_playing_b") in (1, 1.0, True))
        ofc = sum(1 for x in rs if x.get("on_finish_called_b") in (1, 1.0, True))
        term = sum(1 for x in rs if x.get("emote_state") == "terminado")
        last = rs[-1]
        first = rs[0]
        lines.append(
            "  EMOTE %s n=%d started_rows=%d ofc_rows=%d term=%d first_tick=%s last_tick=%s last_state=%s last_cause=%s last_playing=%s last_cmd_mod=%s last_canplay=%s last_fighting=%s last_oor=%s"
            % (
                ek, len(rs), started, ofc, term,
                first.get("tick_ms"), last.get("tick_ms"),
                last.get("emote_state"), last.get("observed_end_cause"),
                last.get("em_is_playing_b"), last.get("cmd_mod_b") or last.get("cmd_action_b"),
                last.get("can_play_emote_b"), last.get("actor_fighting_b"),
                last.get("out_of_radius_ticks_n"),
            )
        )
        # first request
        for x in rs[:3]:
            lines.append(
                "    L%s tick=%s req=%s start=%s ofc=%s state=%s cause=%s playing=%s fighting=%s raised=%s oor=%s dist=%s cmd_mod=%s canplay=%s"
                % (
                    x.get("_line"), x.get("tick_ms"), x.get("req_tick_ms"),
                    x.get("start_tick_ms"), x.get("on_finish_called_b"),
                    x.get("emote_state"), x.get("observed_end_cause"),
                    x.get("em_is_playing_b"), x.get("actor_fighting_b"),
                    x.get("actor_raised_b"), x.get("out_of_radius_ticks_n"),
                    x.get("max_dist_tick_m"), x.get("cmd_mod_present_b") or x.get("cmd_mod_b"),
                    x.get("can_play_emote_b"),
                )
            )

    # roam
    roam = [r for r in rows if r.get("out_of_radius_ticks_n") is not None or r.get("mode") == "ROAM" or r.get("kind") in ("roam_urban", "roam_open")]
    lines.append("roamish=%d" % len(roam))
    max_oor = 0
    max_dist = 0
    for r in rows:
        o = n(r, "out_of_radius_ticks_n")
        m = n(r, "max_dist_tick_m")
        if o and o > max_oor:
            max_oor = o
        if m and m > max_dist:
            max_dist = m
    lines.append("max_oor=%s max_dist=%s" % (max_oor, max_dist))
    # first oor>0
    for r in rows:
        o = n(r, "out_of_radius_ticks_n")
        if o and o > 0:
            lines.append(
                "  FIRST_OOR L%s tick=%s oor=%s dist=%s job=%s emote=%s fighting=%s pos=(%s,%s,%s)"
                % (
                    r.get("_line"), r.get("tick_ms"), o, r.get("max_dist_tick_m"),
                    r.get("job") or r.get("job_id"), r.get("emote_key"),
                    r.get("actor_fighting_b"), r.get("x_m"), r.get("y_m"), r.get("z_m"),
                )
            )
            break

    # combat
    fight_on = [r for r in rows if n(r, "actor_fighting_b") == 1.0]
    lines.append("fighting_rows=%d" % len(fight_on))
    if fight_on:
        f0, f1 = fight_on[0], fight_on[-1]
        lines.append(
            "  fight first L%s tick=%s emote=%s state=%s ofc=%s last L%s tick=%s emote=%s state=%s ofc=%s"
            % (f0.get("_line"), f0.get("tick_ms"), f0.get("emote_key"), f0.get("emote_state"),
               f0.get("on_finish_called_b"), f1.get("_line"), f1.get("tick_ms"),
               f1.get("emote_key"), f1.get("emote_state"), f1.get("on_finish_called_b"))
        )

    # job_stop
    stops = [r for r in rows if r.get("verb") == "job_stop"]
    lines.append("job_stop_n=%d" % len(stops))
    for r in stops:
        args = r.get("args") if isinstance(r.get("args"), dict) else {}
        lines.append("  STOP L%s op=%s job=%s" % (r.get("_line"), r.get("op_id") or r.get("id"), args.get("job")))

    # scenario stop_op
    for r in scen_rows:
        if r.get("kind") in ("cancel_after_start", "never_starts", "cancel_before_start", "require_combat", "emote", "roam_urban"):
            lines.append(
                "  SCEN %s/%s start=%s stop=%s pages=%s"
                % (r.get("check"), r.get("kind"), r.get("start_op_id"), r.get("stop_op_id"), r.get("page_op_ids"))
            )

    return lines


def grep_logs(label, root):
    lines = [f"----- logs {label} -----"]
    for name in sorted(root.glob("server-script_*.log")) + sorted(root.glob("client-script_*.log")):
        hits = []
        keys = (
            "cmd_mod_stuck", "job_stop_already_idle", "finite_finish", "sticky_finish",
            "ReleaseCommand", "can_play_false", "wait_clear", "cleanup_tick",
            "cmd_mod=", "urban", "out_of_radius", "BeginCancel", "SafetyCleanup",
            "ForceClear", "DeleteCommand", "INTERRUPT", "move", "clap",
            "never_starts", "cancel_after", "require_combat", "job_failed",
            "end_cause", "cmd_mod_stuck", "cleanup ",
        )
        with name.open("r", encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, 1):
                if "[DSBX_QA]" not in line and "DSBX" not in line:
                    continue
                if any(k.lower() in line.lower() for k in keys):
                    hits.append((i, line.rstrip()[:240]))
        lines.append("%s dsbx_hits=%d" % (name.name, len(hits)))
        # sample first/last and unique patterns
        for i, ln in hits[:25]:
            lines.append("  L%s %s" % (i, ln))
        if len(hits) > 25:
            lines.append("  ... %d more, last 10:" % (len(hits) - 25))
            for i, ln in hits[-10:]:
                lines.append("  L%s %s" % (i, ln))
    return lines


def main():
    out = []
    l12, r12, s12 = summarize("P12", P12)
    out += l12
    out += analyze_jobs("P12", r12, s12)
    out += grep_logs("P12", P12)
    l11, r11, s11 = summarize("P11", P11)
    out += l11
    out += analyze_jobs("P11", r11, s11)
    out += grep_logs("P11", P11)
    text = "\n".join(out) + "\n"
    OUT.write_text(text, encoding="utf-8")
    print("wrote", OUT, "chars", len(text))


if __name__ == "__main__":
    main()
