# Unpack p12/p11 jobs via s3_eval (same as oracle).
from __future__ import annotations

import json
import pathlib
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, r"C:\tmp\dsbx-sp-s3-impl24\DayZSandbox_dev\qa")
import s3_eval  # noqa: E402

P12 = pathlib.Path(r"C:\tmp\dsbx-m1-noche\dia_res\s3_2bf7c32_p12_portatil")
P11 = pathlib.Path(
    r"C:\tmp\dsbx-m1-noche\dia_res\s3_e54e3be_p11_portatil"
    r"\s3_partida_e54e3be_20261129T104148Z"
)
OUT = pathlib.Path(r"C:\tmp\dsbx-sp-s3-impl24\_encargo\fix17\peek_p12_out.txt")


def load_jsonl(path):
    rows = []
    with path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return rows


def n(row, k):
    v = row.get(k)
    if isinstance(v, (int, float)):
        return float(v)
    return None


def dump_job(label, job, extra_keys=None):
    lines = []
    args = job.get("args") or {}
    meta = job.get("meta") or {}
    mstr = meta.get("str") or {}
    mnum = meta.get("num") or {}
    rows = job.get("rows") or []
    lines.append(
        "JOB %s start=%s state=%s reason=%s n=%d emote=%s case=%s mode=%s"
        % (
            label,
            job.get("start_id"),
            mstr.get("state"),
            mstr.get("reason"),
            len(rows),
            args.get("emote_key") or (args.get("sk") and args),
            args.get("test_case"),
            args.get("mode"),
        )
    )
    # unpack packed args
    sk = args.get("sk") or []
    sv = args.get("sv") or []
    nk = args.get("nk") or []
    nv = args.get("nv") or []
    packed = {}
    if isinstance(sk, list) and isinstance(sv, list):
        packed.update(zip(sk, sv))
    if isinstance(nk, list) and isinstance(nv, list):
        packed.update(zip(nk, nv))
    if packed:
        lines.append("  packed_args=" + json.dumps(packed, default=str)[:400])
    lines.append("  meta_num=" + json.dumps({k: mnum.get(k) for k in list(mnum)[:20]}, default=str)[:400])
    keys = extra_keys or [
        "tick_ms", "emote_key", "emote_state", "observed_end_cause",
        "on_finish_called_b", "raw_p_canceled_b", "started_b",
        "em_is_playing_b", "em_cb_present_b", "can_play_emote_b",
        "req_tick_ms", "start_tick_ms", "end_tick_ms", "cleanup_tick_ms",
        "cancel_req_tick_ms", "cb_inst_id", "actor_fighting_b",
        "out_of_radius_ticks_n", "max_dist_tick_m", "exp_pending_id",
        "cmd_mod_present_b", "hands_empty_b",
    ]
    # first 3, last 3, and any interesting
    idxs = list(range(min(4, len(rows))))
    if len(rows) > 8:
        idxs += list(range(len(rows) - 3, len(rows)))
    seen = set()
    for i in idxs:
        if i in seen:
            continue
        seen.add(i)
        r = rows[i]
        bits = ["i=%d" % i]
        for k in keys:
            if k in r and r[k] not in (None, "", 0, 0.0):
                bits.append("%s=%s" % (k, r[k]))
        # always show zeros for key flags
        for k in ("on_finish_called_b", "emote_state", "observed_end_cause", "can_play_emote_b",
                  "out_of_radius_ticks_n", "actor_fighting_b", "cleanup_tick_ms"):
            if k in r:
                bits.append("%s=%s" % (k, r[k]))
        lines.append("    " + " ".join(bits)[:500])
    # stats
    ofc = sum(1 for r in rows if n(r, "on_finish_called_b") == 1)
    term = sum(1 for r in rows if r.get("emote_state") == "terminado")
    oor = max((n(r, "out_of_radius_ticks_n") or 0) for r in rows) if rows else 0
    md = max((n(r, "max_dist_tick_m") or 0) for r in rows) if rows else 0
    fight = sum(1 for r in rows if n(r, "actor_fighting_b") == 1)
    causes = {}
    for r in rows:
        c = r.get("observed_end_cause")
        if c:
            causes[c] = causes.get(c, 0) + 1
    lines.append("  ofc=%d term=%d oor_max=%s dist_max=%s fight_rows=%d causes=%s" % (ofc, term, oor, md, fight, causes))
    # finish-like rows
    for i, r in enumerate(rows):
        if n(r, "on_finish_called_b") == 1 or r.get("emote_state") == "terminado" or n(r, "out_of_radius_ticks_n",) and n(r, "out_of_radius_ticks_n") > 0:
            lines.append(
                "  HIT i=%d tick=%s state=%s cause=%s ofc=%s rawc=%s pend=%s fight=%s oor=%s dist=%s playing=%s cleanup=%s"
                % (
                    i, r.get("tick_ms"), r.get("emote_state"), r.get("observed_end_cause"),
                    r.get("on_finish_called_b"), r.get("raw_p_canceled_b"), r.get("exp_pending_id"),
                    r.get("actor_fighting_b"), r.get("out_of_radius_ticks_n"), r.get("max_dist_tick_m"),
                    r.get("em_is_playing_b"), r.get("cleanup_tick_ms"),
                )
            )
            if i > 12:
                break
    return lines


def analyze(label, root):
    lines = ["===== UNPACK %s =====" % label]
    bridge = load_jsonl(root / "evidence/run/samples/bridge.jsonl")
    scen = load_jsonl(root / "evidence/run/samples/scenario.jsonl")
    idx = s3_eval._index_bridge(bridge)
    wanted = []
    for r in scen:
        if r.get("check") in ("S3-04", "S3-05", "S3-07", "S3-08", "S3-09"):
            wanted.append(r)
    for r in wanted:
        job, err = s3_eval._job(idx, r.get("start_op_id"), r.get("page_op_ids"))
        tag = "%s/%s/%s stop=%s" % (r.get("check"), r.get("kind"), r.get("emote_key"), r.get("stop_op_id"))
        if job is None:
            lines.append("FAIL_JOB %s err=%s" % (tag, err))
            continue
        lines += dump_job(tag, job)
        if r.get("kind") == "cancel_after_start":
            stop = r.get("stop_op_id")
            lines.append("  stop_op_id=%s enq=%s" % (stop, stop in idx["enq"] if isinstance(stop, str) else None))
            if isinstance(stop, str) and stop in idx["enq"]:
                lines.append("  stop_enq_verb=%s" % idx["enq"][stop].get("verb"))
    return lines


def main():
    prev = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
    extra = []
    extra += analyze("P12", P12)
    extra += analyze("P11", P11)
    text = prev + "\n" + "\n".join(extra) + "\n"
    OUT.write_text(text, encoding="utf-8")
    print("appended unpack, total chars", len(text))


if __name__ == "__main__":
    main()
