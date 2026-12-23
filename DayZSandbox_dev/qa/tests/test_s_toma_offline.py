"""Tests offline del oráculo de S-toma (brief S-toma §5, §6, §9 y T1-T13 / E1-E9; BLOQ 1-17 de Sol, ronda 1).

La evidencia sintética sana es la que produciría una implementación honesta según el brief: reloj del arnés `h_ms` igual
al `t_ms` del puente, ticks de cada peer en su propio reloj con un theta distinto por peer y por proceso (servidor
+3000 ms, cliente +7000 ms; tras la recarga de S0b el cliente cuenta desde su proceso nuevo, +15000 ms, y tras el
reinicio de S3d el servidor desde el suyo, +12000 ms), frames crudos monótonos por peer, `take_clock_ping` reales, filas por frame, registro terminal
único por toma, `key_rpc`/`rpc_emit` del servidor y keepalives del puente. Cada negativa `test_neg_solNN_*` reproduce la
fabricación o el defecto que Sol demostró con «siete verdes»."""

import copy
import hashlib
import json
import re
from pathlib import Path
import sys
import tempfile
import unittest

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import f03_common
import gate_core
import m1_gate
import s_toma_eval
import s_toma_mutants
import wire
from tests import e2e_witness
from tests import test_probe_static

SRV_NCOL = [
    "srv_frame", "srv_tick_ms", "dtsum_ms", "take_dtsum_ms",
    "v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8", "v9", "v10", "v11",
]
SRV_SCOL = ["row_kind", "subject_id", "state_or_origin"]

CLI_NCOL = [
    "cli_frame", "cli_tick_ms", "dtsum_ms", "take_dtsum_ms",
    "sandbox_cam_active_b", "hud_hidden_b", "quickbar_hide_flag_b", "quickbar_widget_visible_b",
    "cam_x_m", "cam_y_m", "cam_z_m", "cam_yaw_deg", "cam_pitch_deg", "cam_fov_deg",
    "ack_req_epoch_n", "ack_cur_epoch_n", "aux_n",
]
CLI_SCOL = [
    "row_kind", "detail", "ack_req_take_id", "ack_req_state", "ack_req_origin",
    "ack_resp_class", "ack_cur_take_id", "ack_cur_state", "ack_cur_origin",
]

ACT_OBS_NCOL = ["x_m", "y_m", "z_m", "net_id_low", "net_id_high", "alive_b"]
ACT_OBS_SCOL = ["actor_id", "real_class", "slot_name", "item_class"]
BIND_NCOL = ["alt_idx"]
BIND_SCOL = ["action_name", "key_name"]

EXP_STAMP = "0123456789abcdef"
ADAPTER_VER = "dsbx-qa-exp1+" + EXP_STAMP
ACTION = "UADsbxQaTakeStop"
INPUTS_XML = (
    b'<?xml version="1.0" encoding="UTF-8"?>\n<modded_inputs><inputs><actions>'
    b'<input name="UADsbxQaTakeStop" loc="Sandbox stop"/></actions>'
    b'<preset><input name="UADsbxQaTakeStop"><btn name="kF9"/></input></preset></inputs></modded_inputs>\n'
)


class _TestSources(s_toma_eval._GitSources):
    """Costura de lectura del commit sellado: el sello de la expansion y `inputs.xml` sintéticos; el resto, git real."""

    def __init__(self, repo_root, *, exp_stamp=EXP_STAMP, inputs_xml=INPUTS_XML, fixture_bytes=None):
        super().__init__(repo_root)
        self._exp = exp_stamp
        self._inputs = inputs_xml
        self._fix = fixture_bytes

    def exp_stamp(self, git_head):
        return self._exp

    def inputs_xml(self, git_head):
        return self._inputs

    _FIX_CACHE: dict = {}

    def fixture_bytes(self, git_head):
        if self._fix is not None:
            return self._fix
        if git_head not in _TestSources._FIX_CACHE:
            _TestSources._FIX_CACHE[git_head] = super().fixture_bytes(git_head)
        return _TestSources._FIX_CACHE[git_head]


def _evaluate(pdir, **kw):
    kw.setdefault("sources", _TestSources(f03_common.REPO_ROOT))
    return s_toma_eval.evaluate(pdir, **kw)


def _make_srv_row(srv_frame, srv_tick_ms, dtsum_ms, take_dtsum_ms, row_kind, subject_id="", state_or_origin="",
                  v1=0.0, v2=0.0, v3=0.0, v4=0.0, v5=0.0, v6=0.0, v7=0.0, v8=0.0, v9=0.0, v10=0.0, v11=0.0):
    return {
        "srv_frame": int(srv_frame), "srv_tick_ms": float(srv_tick_ms), "dtsum_ms": float(dtsum_ms),
        "take_dtsum_ms": float(take_dtsum_ms),
        "v1": float(v1), "v2": float(v2), "v3": float(v3), "v4": float(v4), "v5": float(v5), "v6": float(v6),
        "v7": float(v7), "v8": float(v8), "v9": float(v9), "v10": float(v10), "v11": float(v11),
        "row_kind": str(row_kind), "subject_id": str(subject_id), "state_or_origin": str(state_or_origin),
    }


def _make_cli_row(cli_frame, cli_tick_ms, dtsum_ms, take_dtsum_ms, row_kind, detail="",
                  sandbox_cam_active_b=0, hud_hidden_b=0, quickbar_hide_flag_b=0, quickbar_widget_visible_b=1,
                  cam_x_m=7500.0, cam_y_m=17.4, cam_z_m=7500.0, cam_yaw_deg=0.0, cam_pitch_deg=-6.0, cam_fov_deg=0.75,
                  ack_req_epoch_n=0, ack_cur_epoch_n=0, aux_n=0, ack_req_take_id="", ack_req_state="",
                  ack_req_origin="", ack_resp_class="", ack_cur_take_id="", ack_cur_state="", ack_cur_origin=""):
    return {
        "cli_frame": int(cli_frame), "cli_tick_ms": float(cli_tick_ms), "dtsum_ms": float(dtsum_ms),
        "take_dtsum_ms": float(take_dtsum_ms),
        "sandbox_cam_active_b": int(sandbox_cam_active_b), "hud_hidden_b": int(hud_hidden_b),
        "quickbar_hide_flag_b": int(quickbar_hide_flag_b), "quickbar_widget_visible_b": int(quickbar_widget_visible_b),
        "cam_x_m": round(float(cam_x_m), 4), "cam_y_m": round(float(cam_y_m), 4), "cam_z_m": round(float(cam_z_m), 4),
        "cam_yaw_deg": round(float(cam_yaw_deg), 4), "cam_pitch_deg": round(float(cam_pitch_deg), 4),
        "cam_fov_deg": round(float(cam_fov_deg), 4),
        "ack_req_epoch_n": int(ack_req_epoch_n), "ack_cur_epoch_n": int(ack_cur_epoch_n), "aux_n": int(aux_n),
        "row_kind": str(row_kind), "detail": str(detail),
        "ack_req_take_id": str(ack_req_take_id), "ack_req_state": str(ack_req_state),
        "ack_req_origin": str(ack_req_origin), "ack_resp_class": str(ack_resp_class),
        "ack_cur_take_id": str(ack_cur_take_id), "ack_cur_state": str(ack_cur_state),
        "ack_cur_origin": str(ack_cur_origin),
    }


def _sf(tick):
    """Frame del servidor a 50 ms por frame (sus filas crudas llevan el contador del propio peer)."""
    return int(float(tick) // 50.0)


def _cf(tick):
    """Frame del cliente (~88 ms por frame)."""
    return int(float(tick) // 88.0)


_SEQ = {"n": 0}


def _next_seq():
    """`state_seq` por epoch (T6, brief:365): +1 en cada transicion de toma (armada, rodando y
    terminal), tambien en el terminal `hombre_muerto`, que no se puede publicar con el lease
    vencido (brief:17, :70) y por eso consume numero sin recepcion que lo muestre."""
    _SEQ["n"] += 1
    return _SEQ["n"]
class _SyntheticTraceBuilder:
    """Construye una carpeta de parte sintética completa y válida para S-toma (puente, escenario y manifiesto)."""

    def __init__(self, fixture: dict, git_head: str, probe_stamp: str, op_nonce: str = "a1b2c3d4e5f60718"):
        self.fixture = fixture
        self.git_head = git_head
        self.probe_stamp = probe_stamp
        self.probe_ver = f"dsbx-qa1+{probe_stamp}"
        self.op_nonce = op_nonce
        self._op_seq = 0
        self.bridge_rows: list[dict] = []
        self.scenario_rows: list[dict] = []
        self.op_map: list[dict] = []
        self.srv_inst = "srv-inst-1"
        self.cli_inst = "cli-inst-1"
        self.t_ms = 100.0
        self.epoch = 1
        self.cuts: list[tuple[str, float, float]] = []
        self.cut_rows: list[dict] = []

    # --- reloj del arnes (= t_ms del puente) ---
    def clock(self, h_ms: float):
        self.t_ms = max(self.t_ms, float(h_ms))

    def next_op_id(self) -> str:
        self._op_seq += 1
        return f"{self.op_nonce}-{self._op_seq}"

    def emit_hello(self, peer: str, inst: str, build: str = "offline", probe_ver: str | None = None):
        pv = self.probe_ver if probe_ver is None else probe_ver
        if peer == "server":
            self.srv_inst = inst
        else:
            self.cli_inst = inst
        self.t_ms += 5.0
        self.bridge_rows.append(
            {
                "args": {"build": build, "inst": inst, "peer": peer, "probe_ver": pv, "proto": "qa0"},
                "ev": "hello", "http": 200, "inst": inst, "ok": True, "peer": peer, "t_ms": round(self.t_ms, 3),
            }
        )

    def emit_keepalive(self, peer: str, t_ms: float):
        self.bridge_rows.append(
            {
                "body_len": 30, "ev": "keepalive", "frame": _sf(t_ms) if peer == "server" else _cf(t_ms), "http": 200,
                "inst": self.srv_inst if peer == "server" else self.cli_inst, "n_ops": 0, "now_ms": round(t_ms, 3),
                "peer": peer, "t_ms": round(t_ms, 3), "tick_s": round(t_ms / 1000.0, 4),
            }
        )

    def emit_cut(self, peer: str, kind: str, t_ms: float):
        self.bridge_rows.append({"ev": kind, "peer": peer, "t_ms": round(float(t_ms), 3)})

    def emit_op(
        self,
        peer: str,
        verb: str,
        args_str: dict | None = None,
        args_num: dict | None = None,
        read_str: dict | None = None,
        read_num: dict | None = None,
        ncol: list[str] | None = None,
        scol: list[str] | None = None,
        rows: list[dict] | None = None,
        status: str = "done",
        reason: str = "",
        qa_fault: str | None = None,
        frame: int | None = None,
        tick_s: float | None = None,
        deliver_at: float | None = None,
        rtt_ms: float = 1.0,
    ) -> str:
        op_id = self.next_op_id()
        inst = self.srv_inst if peer == "server" else self.cli_inst

        packed_args_clean = wire.pack_payload(scalars_str=args_str, scalars_num=args_num)
        astr_wire = dict(args_str or {})
        astr_wire["qa_fault"] = wire.format_qa_fault(qa_fault)
        packed_args_wire = wire.pack_payload(scalars_str=astr_wire, scalars_num=args_num)

        if deliver_at is not None:
            self.t_ms = max(self.t_ms + 1.0, float(deliver_at) - 1.0)
            issued_ms = round(self.t_ms, 3)
            self.t_ms += 1.0
        else:
            self.t_ms += 2.0
            issued_ms = round(self.t_ms, 3)
            self.t_ms += 1.0
        t_deliver = round(self.t_ms, 3)
        wire_order = {
            "args": packed_args_wire, "inst": inst, "issued_ms": issued_ms, "op_id": op_id, "ttl_ms": 5000, "verb": verb,
        }
        poll_bytes = wire.poll_wire_bytes(wire_order, now_ms=t_deliver)

        packed_read = wire.pack_payload(
            scalars_str=read_str, scalars_num=read_num, num_cols=ncol, str_cols=scol, row_dicts=rows,
        )
        read_with_has = dict(packed_read)
        read_with_has["has"] = ["payload"]

        tick = float(tick_s) if tick_s is not None else (t_deliver + rtt_ms / 2.0) / 1000.0
        if frame is None:
            frame = _sf(tick * 1000.0) if peer == "server" else _cf(tick * 1000.0)
        res_body = {
            "done_ms": round(tick * 1000.0 + 1.0, 3), "dup": False, "frame_done": int(frame + 1),
            "frame_recv": int(frame), "op_id": op_id, "read": read_with_has, "reason": reason,
            "recv_ms": round(tick * 1000.0, 3), "status": status,
        }
        res_bytes = wire.result_wire_bytes(res_body)

        self.bridge_rows.append(
            {"args": packed_args_clean, "ev": "enq", "inst": inst, "op_id": op_id, "peer": peer, "t_ms": issued_ms, "verb": verb}
        )
        self.bridge_rows.append(
            {
                "body_len": len(poll_bytes), "ev": "poll", "frame": int(frame), "held_ms": 1.0, "http": 200,
                "inst": inst, "n_ops": 1, "now_ms": t_deliver, "op_ids": [op_id], "peer": peer, "t_ms": t_deliver,
                "tick_s": round(tick, 4),
            }
        )
        self.bridge_rows.append(
            {"args": packed_args_clean, "ev": "deliver", "inst": inst, "op_id": op_id, "peer": peer, "t_ms": t_deliver, "verb": verb}
        )
        self.t_ms = round(t_deliver + rtt_ms, 3)
        self.bridge_rows.append(
            {
                "body_len": len(res_bytes), "ev": "result", "http": 200, "op_id": op_id, "peer": peer,
                "result": res_body, "t_ms": round(self.t_ms, 3),
            }
        )
        self.op_map.append({"n": len(self.op_map) + 1, "op_id": op_id, "peer": peer, "verb": verb})
        return op_id

    def emit_job_with_pages(
        self,
        peer: str,
        verb: str,
        take_id: str,
        ncol: list[str],
        scol: list[str],
        all_rows: list[dict],
        *,
        mode: str = "rpc",
        state: str = "done",
        reason: str = "",
        end_tick_ms: float = 5000.0,
        onjobend_tick_ms: float = 5005.0,
        released_tick_ms: float = 5008.0,
        page_size: int = 4,
        args_extra_s: dict | None = None,
        args_extra_n: dict | None = None,
    ) -> str:
        job_id = f"job-{verb}-{take_id}-{self._op_seq + 1}"
        a_s = {"mode": mode, "take_id": take_id}
        a_s.update(args_extra_s or {})
        self.emit_op(
            peer, verb, args_str=a_s, args_num=args_extra_n,
            read_str={"job": job_id, "state": "running"}, read_num={"page_size": page_size},
        )
        pages = [all_rows[i: i + page_size] for i in range(0, len(all_rows), page_size)] or [[]]
        for p_idx, page_rows in enumerate(pages):
            self.emit_op(
                peer, "job_read", args_str={"job": job_id}, args_num={"page_n": p_idx},
                read_str={"job": job_id, "reason": reason, "state": state},
                read_num={
                    "end_tick_ms": end_tick_ms, "onjobend_tick_ms": onjobend_tick_ms, "page_n": p_idx,
                    "pages_n": len(pages), "released_tick_ms": released_tick_ms, "rows_total_n": len(all_rows),
                },
                ncol=ncol, scol=scol, rows=page_rows,
            )
        return job_id

    def emit_take_jobs(self, tid: str, arm_rows, srv_rows, cli_rows, *, mode="rpc", arm_extra_s=None, arm_extra_n=None,
                       arm_state="done", arm_reason="", arm_ticks=(5000.0, 5005.0, 5008.0), skip_arm=False,
                       skip_srv=False, skip_cli=False):
        if not skip_arm:
            self.emit_job_with_pages(
                "server", "take_arm", tid, SRV_NCOL, SRV_SCOL, arm_rows, mode=mode, state=arm_state, reason=arm_reason,
                end_tick_ms=arm_ticks[0], onjobend_tick_ms=arm_ticks[1], released_tick_ms=arm_ticks[2],
                args_extra_s=arm_extra_s, args_extra_n=arm_extra_n,
            )
        if not skip_srv:
            self.emit_job_with_pages("server", "take_srv_observe_start", tid, SRV_NCOL, SRV_SCOL, srv_rows, mode=mode)
        if not skip_cli:
            self.emit_job_with_pages("client", "take_cli_watch_start", tid, CLI_NCOL, CLI_SCOL, cli_rows, mode=mode)

    def emit_pings(self, stage: str, rep: int, base_h: float, *, srv_ticks=None, width_ms: float = 2.0,
                   peers=("server", "client"), phases=("pre", "post"), epoch: int | None = None):
        """2 pings por peer antes y despues de la toma: ordenes reales `take_clock_ping` y sus pares en el escenario."""
        ep = self.epoch if epoch is None else epoch
        seq = 0
        for phase in phases:
            n = 0
            for k in range(2):
                for peer in peers:
                    h = (base_h - 500.0 if phase == "pre" else base_h + 7000.0) + 10.0 * n
                    n += 1
                    self.clock(h - 6.0)
                    tick = h + width_ms / 2.0 + 1.0
                    frame = _sf(tick) if peer == "server" else _cf(tick)
                    inst = self.srv_inst if peer == "server" else self.cli_inst
                    self.emit_op(
                        peer, "take_clock_ping", args_num={"ping_seq": seq},
                        read_num={
                            "peer_frame": frame, "peer_tick_ms": round(tick, 3), "dtsum_ms": round(tick, 3),
                            "lease_ms": 3000.0, "last_ok_poll_ms": round(tick - 10.0, 3),
                        },
                        read_str={"peer_role": peer, "observer_stamp": self.probe_ver},
                        deliver_at=h, rtt_ms=width_ms + 2.0, frame=frame, tick_s=tick / 1000.0,
                    )
                    seq += 1
                    send_rec = self.bridge_rows[-4]
                    res_rec = self.bridge_rows[-1]
                    self.scenario_rows.append(
                        {
                            "epoch": ep, "h_recv_ms": round(res_rec["t_ms"] + 0.5, 3),
                            "h_send_ms": round(send_rec["t_ms"] - 0.5, 3), "inst": inst, "kind": "clock_pair",
                            "peer": peer, "peer_frame": frame, "peer_tick_ms": round(tick, 3), "phase": phase,
                            "rep": rep, "stage": stage,
                        }
                    )

    def finalize_bridge(self, cuts):
        """Keepalives de 1 s por peer entre su primer y ultimo evento, salvo dentro de los cortes del puente."""
        by_peer = {"server": [], "client": []}
        for r in self.bridge_rows:
            if r.get("peer") in by_peer and "t_ms" in r:
                by_peer[r["peer"]].append(r["t_ms"])
        extra = []
        for peer, ts in by_peer.items():
            if not ts:
                continue
            windows = [(s, e) for (p, s, e) in cuts if p == peer]
            t = (int(min(ts) // 1000.0) + 1) * 1000.0
            while t < max(ts):
                if not any(s <= t <= e for s, e in windows):
                    extra.append(
                        {
                            "body_len": 30, "ev": "keepalive", "frame": _sf(t) if peer == "server" else _cf(t),
                            "http": 200, "inst": self.srv_inst if peer == "server" else self.cli_inst, "n_ops": 0,
                            "now_ms": float(t), "peer": peer, "t_ms": float(t), "tick_s": round(t / 1000.0, 4),
                        }
                    )
                t += 1000.0
        order = {id(r): i for i, r in enumerate(self.bridge_rows)}
        merged = sorted(self.bridge_rows + extra, key=lambda r: (r["t_ms"], order.get(id(r), -1)))
        self.bridge_rows[:] = merged
def _ref_camera_position(keyframes, t_ms):
    """Curva de referencia INDEPENDIENTE del evaluador (BLOQ 17): forma de Hermite con tangentes de diferencia centrada.

    Catmull-Rom uniforme en el parametro de segmento: m_i = (p_{i+1} - p_{i-1}) / 2, con el extremo duplicado en los
    bordes. No comparte codigo ni formulacion polinomica con `s_toma_eval.eval_catmull_rom_path`."""
    kfs = sorted(keyframes, key=lambda k: k["t_ms"])
    pts = [k["pos_m"] for k in kfs]
    ts = [k["t_ms"] for k in kfs]
    if t_ms <= ts[0]:
        return list(pts[0])
    if t_ms >= ts[-1]:
        return list(pts[-1])
    i = max(j for j in range(len(ts) - 1) if ts[j] <= t_ms)
    u = (t_ms - ts[i]) / (ts[i + 1] - ts[i])
    p_prev = pts[i - 1] if i > 0 else pts[i]
    p_next2 = pts[i + 2] if i + 2 < len(pts) else pts[i + 1]
    h00 = 2 * u ** 3 - 3 * u ** 2 + 1
    h10 = u ** 3 - 2 * u ** 2 + u
    h01 = -2 * u ** 3 + 3 * u ** 2
    h11 = u ** 3 - u ** 2
    out = []
    for c in range(3):
        m0 = 0.5 * (pts[i + 1][c] - p_prev[c])
        m1 = 0.5 * (p_next2[c] - pts[i][c])
        out.append(h00 * pts[i][c] + h10 * m0 + h01 * pts[i + 1][c] + h11 * m1)
    return out


def _make_b6_obs_rows(fixture: dict, *, skip_reset: bool = False) -> list[dict]:
    rows = []
    for idx, act in enumerate(fixture["actors"], start=1):
        pos = list(act["mark_pos_m"])
        if skip_reset and idx == 1:
            pos[0] += 4.0
        for w in act["wardrobe"]:
            rows.append(
                {
                    "actor_id": act["actor_id"], "alive_b": 1,
                    "item_class": "TShirt_Red" if (skip_reset and idx == 1 and w["slot_name"] == "Body") else w["item_class"],
                    "net_id_high": 0, "net_id_low": 100 + idx, "real_class": act["real_class"],
                    "slot_name": w["slot_name"], "x_m": float(pos[0]), "y_m": float(pos[1]), "z_m": float(pos[2]),
                }
            )
    return rows


def _apply_frame_bits(frames, press_tick=None, hold_ms=0.0, pending=None):
    """`aux_n = press_edge_b + 2*hold_b + 4*pending_stop_b` de los frames crudos del cliente."""
    edge_done = False
    for r in frames:
        bits = 0
        t = r["cli_tick_ms"]
        if press_tick is not None and not edge_done and t >= press_tick:
            bits |= 1
            edge_done = True
        if press_tick is not None and hold_ms > 0 and press_tick <= t < press_tick + hold_ms:
            bits |= 2
        if pending is not None and pending[0] <= t < pending[1]:
            bits |= 4
        r["aux_n"] = bits


def _build_positive_take_rows(
    fixture: dict,
    take_id: str,
    stage: str,
    rep: int,
    base: float,
    *,
    mode: str = "rpc",
    origin: str = "web",
    allow_dmg_pre_b: int = 1,
    go_delay_ms: float = 0.0,
    actor1_lag_ms: float = 0.0,
    actor2_lag_ms: float = 0.0,
    actor2_dispatch_lag_ms: float = 0.0,
    cam_dev: tuple | None = None,
    cam_advance_ms: float = 0.0,
    pending_not_cancelled: bool = False,
    no_restore: bool = False,
    hold_ms: float = 0.0,
    key_delay_ms: float = 0.0,
    epoch: int = 1,
    interrupt_at_ms: float | None = None,
    drop_cam_window: tuple | None = None,
    stim_offset: float = 3000.0,
    key_flow: tuple = ((0,), (0,), (0,)),
    post_steps: int = 38,
    dup_terminal: bool = False,
    hold_pending: bool = False,
):
    """Filas de una toma completa (arm, observador del servidor, watch del cliente, estimulos y metadatos)."""
    keyframes = fixture["camera_path"]["keyframes"]
    mark1 = fixture["actors"][0]["mark_pos_m"]
    mark2 = fixture["actors"][1]["mark_pos_m"]
    target1 = fixture["actors"][0]["dest_pos_m"]
    key_stop = origin == "juego"

    go_send_tick = base + 100.0
    if mode == "common_time":
        sched = base + 1000.0
        disp_tick = sched + 5.0
    else:
        sched = 0.0
        disp_tick = go_send_tick
    go_f = _sf(go_send_tick)
    disp_f = _sf(disp_tick)
    sent_seqs, srv_seqs, ack_seqs = key_flow
    first_srv = srv_seqs[0] if srv_seqs else 0
    stop_dt = float(interrupt_at_ms) if interrupt_at_ms else stim_offset + 20.0 + key_delay_ms + (250.0 * first_srv if key_stop else 0.0)
    stop_tick = disp_tick + stop_dt
    stim_h_ = disp_tick + stim_offset
    stop_f = _sf(stop_tick)
    term_origin = "abort_test" if interrupt_at_ms else origin
    so_term = f"parada:{term_origin}"
    allow_during = 0
    allow_post = 0 if no_restore else allow_dmg_pre_b
    _next_seq()  # transicion armada (T6): consume numero aunque no se observe su recepcion
    seq_rod = _next_seq()
    seq_par = _next_seq()

    def S(tick, kind, subj="", so="", frame=None, **v):
        f = _sf(tick) if frame is None else frame
        return _make_srv_row(f, tick, tick - base + 50.0, tick - disp_tick, kind, subj, so, **v)

    a2_disp_tick = disp_tick + actor2_dispatch_lag_ms
    arm_rows = [
        S(go_send_tick - 32.0, "arm_ready", take_id, "armada", frame=go_f - 1, v1=allow_dmg_pre_b, v2=1.0, v3=2, v4=0,
          v5=sched, v6=sched, v7=0),
        S(go_send_tick, "go_sent", take_id, "rodando", frame=go_f, v1=go_f, v2=go_send_tick, v3=2, v4=0, v5=sched,
          v6=sched, v7=0),
        S(disp_tick, "dispatch", "actor_1", mode, v1=disp_f, v2=disp_tick),
        S(a2_disp_tick, "dispatch", "actor_2", mode, v1=_sf(a2_disp_tick), v2=a2_disp_tick),
        S(stop_tick, "stop_obs", take_id, so_term, frame=stop_f, v1=stop_f, v2=allow_during, v3=allow_post, v4=0, v5=0,
          v6=1.0, v7=1, v8=1, v9=1, v10=0, v11=len(srv_seqs) if key_stop else 0),
        S(stop_tick + 1850.0, "post_stop_end", take_id, so_term, frame=_sf(stop_tick + 1850.0), v1=stop_f,
          v2=allow_dmg_pre_b, v3=allow_post, v4=0, v5=0, v6=1.0, v7=1, v8=1, v9=1, v10=0, v11=1 if key_stop else 0),
    ]

    srv = []
    if mode == "common_time":
        for i in range(5):
            srv.append(S(sched - 20.0 + 4.0 * i, "act_sample", "actor_1", "pre_go", frame=disp_f - 1, v1=mark1[0],
                         v2=mark1[1], v3=mark1[2], v4=0.0))
    pre_tick = sched - 1.0 if mode == "common_time" else disp_tick - 4.0
    srv.append(S(pre_tick, "act_sample", "actor_1", "pre_go", frame=disp_f - 1, v1=mark1[0], v2=mark1[1], v3=mark1[2], v4=0.0))
    srv.append(S(pre_tick, "act_sample", "actor_2", "pre_go", frame=disp_f - 1, v1=mark2[0], v2=mark2[1], v3=mark2[2],
                 v5=0, v6=0, v7=0, v8=10, v9=0, v10=2, v11=0))
    # Mecanismo Q4 con FTO 0 y precarga (CONTRATO_q4): despierto con FTO 2,
    # bajada a FTO 0, camino en HALT y GO que solo pasa a ONCE.
    for _actor in ("actor_1", "actor_2"):
        srv.append(S(go_send_tick - 45.0, "actor_state", _actor, "precarga", v1=0, v2=2, v3=0, v4=0))
        srv.append(S(go_send_tick - 35.0, "actor_state", _actor, "precarga", v1=0, v2=0, v3=0, v4=0))
        srv.append(S(go_send_tick - 25.0, "actor_state", _actor, "precarga", v1=0, v2=0, v3=0, v4=2))
        srv.append(S(disp_tick + 6.0, "actor_state", _actor, "precarga", v1=0, v2=0, v3=3, v4=2))
    a1_start = disp_tick + 4.0 + actor1_lag_ms
    if actor1_lag_ms > 0:
        srv.append(S(a1_start - 8.0, "act_sample", "actor_1", "pre_go", frame=_sf(a1_start - 8.0), v1=mark1[0], v2=mark1[1],
                     v3=mark1[2], v4=0.0))
    srv.append(S(a1_start, "act_sample", "actor_1", "rodando", frame=_sf(a1_start) if actor1_lag_ms else disp_f,
                 v1=mark1[0] + 0.25, v2=mark1[1], v3=mark1[2], v4=1.5))
    for dt_, dx_, sp_ in ((1500.0, -1.0, 1.5), (2000.0, -0.5, 1.5), (2500.0, 0.0, 1.0), (2750.0, 0.2, 0.5)):
        srv.append(S(disp_tick + dt_, "act_sample", "actor_1", "rodando", v1=target1[0] + dx_, v2=target1[1], v3=target1[2], v4=sp_))
    srv.append(S(stop_tick - 16.0, "act_sample", "actor_1", "rodando", frame=stop_f, v1=target1[0] + 0.5, v2=target1[1],
                 v3=target1[2], v4=0.1))
    # `actor_1` por frame: una muestra por frame del servidor desde el despacho hasta la parada.
    _move_start = disp_tick + actor1_lag_ms
    for _f1 in range(disp_f, stop_f + 1):
        _t1 = _f1 * 50.0 + 20.0
        if _t1 <= _move_start:
            _pos1, _sp1 = list(mark1), 0.0
        else:
            _u1 = min(1.0, (_t1 - _move_start) / 2500.0)
            _pos1 = [mark1[i] + (target1[i] - mark1[i]) * _u1 for i in range(3)]
            _sp1 = 1.5 if _u1 < 1.0 else 0.0
        srv.append(S(_t1, "act_sample", "actor_1", "rodando", frame=_f1, v1=_pos1[0], v2=_pos1[1], v3=_pos1[2], v4=_sp1))
    for k_, off_ in ((1, 60.0), (2, 110.0)):
        srv.append(S(stop_tick + off_, "act_sample", "actor_1", so_term, frame=stop_f + k_, v1=mark1[0] + 3.0, v2=mark1[1],
                     v3=mark1[2], v4=0.0))

    a2_start = disp_tick + 4.0 + actor2_lag_ms
    if actor2_lag_ms > 0:
        srv.append(S(a2_start - 8.0, "act_sample", "actor_2", "pre_go", frame=_sf(a2_start - 8.0), v1=mark2[0], v2=mark2[1],
                     v3=mark2[2], v5=0, v6=0, v7=0, v8=10, v9=0, v10=2, v11=0))
    for k_ in range(8):
        t_ = a2_start + 50.0 * k_
        srv.append(S(t_, "act_sample", "actor_2", "rodando", frame=(_sf(t_) if actor2_lag_ms else disp_f + k_), v1=mark2[0],
                     v2=mark2[1], v3=mark2[2], v5=1, v6=1051, v7=13, v8=11, v9=0, v10=2, v11=0))
    for dt_ in (2600.0, 2800.0):
        srv.append(S(disp_tick + dt_, "act_sample", "actor_2", "rodando", v1=mark2[0], v2=mark2[1], v3=mark2[2], v5=1,
                     v6=1051, v7=13, v8=11, v9=1, v10=1, v11=0))
    for step in range(post_steps):
        td_step = stop_dt + step * 50.0
        pend = pending_not_cancelled and td_step < 3200.0 + (0 if not key_delay_ms else key_delay_ms)
        late_gesture = pending_not_cancelled and not pend
        srv.append(S(stop_tick + step * 50.0, "act_sample", "actor_2", so_term, frame=stop_f + step, v1=mark2[0],
                     v2=mark2[1], v3=mark2[2], v5=1, v6=1000 if late_gesture else 1051, v7=1 if late_gesture else 13,
                     v8=11, v9=1 if pend else 0, v10=1 if pend else 0, v11=0))

    srv.append(S(go_send_tick - 50.0, "director_sample", "director", "pre_go", frame=_sf(go_send_tick - 50.0),
                 v1=1.0, v2=1, v3=allow_dmg_pre_b, v4=0))
    srv.append(S(disp_tick - 50.0, "director_sample", "director", "pre_go", frame=disp_f - 1, v1=1.0, v2=1,
                 v3=allow_dmg_pre_b, v4=0))
    for f_ in range(disp_f, stop_f + 10):
        in_window = f_ < stop_f
        srv.append(S(f_ * 50.0 + 20.0, "director_sample", "director", f"rodando" if in_window else so_term, frame=f_,
                     v1=1.0, v2=1, v3=allow_during if in_window else allow_post, v4=0))
    srv.append(S(disp_tick + 1000.0, "melee_hit", "infected_1", "MeleeZombie", v1=1, v2=1, v3=1, v4=1.1, v5=1.8,
                 v6=allow_during, v7=1.0, v8=1, v9=0, v10=1, v11=0))
    srv.append(S(stop_tick, "take_terminal", take_id, so_term, frame=stop_f, v1=stop_f, v2=stop_tick, v3=stop_dt, v4=120.0,
                 v5=stop_f, v6=1, v7=1, v8=allow_post, v9=0, v10=0, v11=0))
    srv.append(S(stop_tick + 16.0, "cleanup_done", take_id, so_term, frame=stop_f, v1=stop_f, v2=stop_tick + 16.0,
                 v3=allow_post, v4=1))
    srv.append(S(go_send_tick + 8.0, "rpc_emit", "TAKE_STATE", "sent", v1=40.0, v2=1))
    srv.append(S(stop_tick + 4.0, "rpc_emit", "TAKE_STATE", "sent", v1=120.0, v2=1))
    if key_stop:
        for n_, sq_ in enumerate(srv_seqs):
            t_rx = stim_h_ + 5.0 + key_delay_ms + 250.0 * sq_ + 10.0
            srv.append(S(t_rx, "key_rpc", take_id, "accepted" if n_ == 0 else "repeat_terminal", frame=_sf(t_rx),
                         v1=epoch, v2=sq_, v3=epoch))
            srv.append(S(t_rx + 20.0 if n_ == 0 else t_rx + 6.0, "rpc_emit", "ACK", "sent", v1=120.0, v2=1))

    go_recv_tick = go_send_tick + 5.0
    go_deliv_tick = sched if mode == "common_time" else go_recv_tick + go_delay_ms
    cli_base = _cf(go_recv_tick)
    f_pre_cam = cli_base + 1 + int((go_deliv_tick - 4.0 - go_recv_tick) // 88.0)

    def C(tick, kind, detail="", frame=None, take_dt=None, **kw):
        return _make_cli_row(f_pre_cam if frame is None else frame, tick, tick - base, (tick - disp_tick) if take_dt is None else take_dt,
                             kind, detail, **kw)

    cli = [
        C(go_recv_tick - 300.0, "frame_sample", "pre_go", frame=cli_base - 2, cam_yaw_deg=10.0),
        C(go_recv_tick, "go_recv", "rpc_go", frame=cli_base - 1, aux_n=disp_f),
        C(go_deliv_tick - 4.0 - cam_advance_ms, "frame_sample", "pre_cam", cam_yaw_deg=10.0),
        C(go_deliv_tick, "go_deliver", "delivered", aux_n=disp_f),
        C(go_deliv_tick + 10.0, "take_state_recv", "dir_main", ack_cur_epoch_n=epoch, ack_cur_take_id=take_id,
          ack_cur_state="rodando", ack_cur_origin=mode, aux_n=seq_rod),
    ]

    frames_active = []
    t_cur = 0.0
    k = 0
    while t_cur <= stop_dt:
        pos_c = _ref_camera_position(keyframes, t_cur)
        dev_x = cam_dev[0] if (cam_dev and t_cur >= cam_dev[1]) else 0.0
        drop = bool(drop_cam_window and drop_cam_window[0] <= t_cur < drop_cam_window[1])
        if not drop:
            frames_active.append(
                C(go_deliv_tick + 4.0 + t_cur - cam_advance_ms, "frame_sample", "active", frame=f_pre_cam + 1 + k,
                  take_dt=t_cur, sandbox_cam_active_b=1, hud_hidden_b=1, quickbar_hide_flag_b=1, quickbar_widget_visible_b=0,
                  cam_x_m=pos_c[0] + dev_x, cam_y_m=pos_c[1], cam_z_m=pos_c[2], cam_yaw_deg=10.0, cam_pitch_deg=-6.0,
                  cam_fov_deg=0.75)
            )
        t_cur += 88.0 if (k % 2 == 0) else 89.5
        k += 1
    f_last = f_pre_cam + k

    stim_h = stim_h_
    press_tick = stim_h + 5.0 + key_delay_ms
    ack_ticks = [press_tick + 250.0 * sq_ + 25.0 for sq_ in ack_seqs] or [press_tick]
    _last_active_tick = go_deliv_tick + 4.0 + t_cur - 88.0 - cam_advance_ms if frames_active else go_deliv_tick
    rel_start = max((stop_tick + 20.0) if key_stop or interrupt_at_ms else stim_h + 40.0, _last_active_tick + 80.0)
    rel_end = rel_start + (700.0 if hold_ms > 0 else 200.0)
    released = []
    t_ = rel_start
    fr = f_last
    while t_ <= rel_end:
        fr += 1
        yaw = 14.5 if t_ >= stim_h + 70.0 else 10.0
        released.append(C(t_, "frame_sample", "released", frame=fr, take_dt=t_ - disp_tick, cam_yaw_deg=yaw))
        t_ += 80.0

    frames_all = frames_active + released
    if key_stop:
        _apply_frame_bits(
            frames_all, press_tick=press_tick, hold_ms=hold_ms,
            pending=(press_tick + 1.0, press_tick + 9000.0) if hold_pending
            else ((press_tick + 1.0, max(ack_ticks)) if len(sent_seqs) > 1 else None),
        )

    cli.extend(frames_active)
    if key_stop:
        cli.append(C(press_tick, "key_edge", "press_accepted", frame=f_last, take_dt=stim_offset + 5.0 + key_delay_ms, aux_n=1))
        for sq_ in sent_seqs:
            cli.append(C(press_tick + 1.0 + 250.0 * sq_, "rpc_stop_sent", take_id, frame=f_last, aux_n=sq_))
        for n_, sq_ in enumerate(ack_seqs):
            first_ = (n_ == 0 and sq_ == first_srv)
            cli.append(
                C(press_tick + 250.0 * sq_ + 25.0, "ack_recv", "stop_ack", frame=f_last + 1, ack_req_epoch_n=epoch,
                  ack_req_take_id=take_id, ack_req_state="parada", ack_req_origin="juego",
                  ack_resp_class="first_terminal" if first_ else "repeat_terminal", ack_cur_epoch_n=epoch,
                  ack_cur_take_id=take_id, ack_cur_state="parada", ack_cur_origin="juego", aux_n=seq_par)
            )
    cli.append(
        C(stop_tick + 30.0, "take_state_recv", "dir_main", frame=f_last + 1, ack_cur_epoch_n=epoch,
          ack_cur_take_id=take_id, ack_cur_state="parada", ack_cur_origin=term_origin, aux_n=seq_par)
    )
    cli.extend(released)

    stimuli = [
        {
            "case_id": take_id, "h_ms": stim_h, "hold_ms": hold_ms, "key": "kF9" if key_stop else "", "kind": "stimulus",
            "rep": rep, "stage": stage,
            "stim_type": "web_stop" if origin == "web" else ("key_hold" if hold_ms > 0 else "key_press"), "take_id": take_id,
        }
    ]
    for off in (70.0, 110.0, 150.0):
        stimuli.append(
            {"case_id": take_id, "dx_px": 40, "h_ms": stim_h + off, "kind": "stimulus", "rep": rep, "sign": 1,
             "stage": stage, "stim_type": "look_pulse", "take_id": take_id}
        )
    meta = {
        "allow_dmg_pre_b": allow_dmg_pre_b, "case_id": f"{stage}_r{rep}", "contemp_yaw_ref_deg": 10.0,
        "go_delay_ms": go_delay_ms, "h_start_ms": base, "kind": "take_meta", "mode": mode, "rep": rep,
        "seq_rod": seq_rod, "srv_epoch": epoch, "stage": stage, "take_id": take_id,
    }
    return arm_rows, srv, cli, stimuli, meta
class _Mk:
    """Fabrica de filas de una toma pequeña (S3): frames del servidor por tick y frames del cliente crecientes."""

    def __init__(self, base: float, take_id: str):
        self.base = float(base)
        self.tid = take_id
        self.lastf = _cf(base)
        self._seq_cache: dict = {}

    def seq_for(self, state, origin, epoch=1, tid=None):
        key = (state, origin, self.tid if tid is None else tid, epoch)
        if key not in self._seq_cache:
            self._seq_cache[key] = _next_seq()
        return self._seq_cache[key]

    def S(self, tick, kind, subj=None, so="", **v):
        return _make_srv_row(_sf(tick), tick, tick - self.base, tick - self.base, kind,
                             self.tid if subj is None else subj, so, **v)

    def fs(self, tick, active=0, yaw=10.0, bits=0, take_dt=None):
        self.lastf = max(self.lastf + 1, _cf(tick))
        return _make_cli_row(
            self.lastf, tick, tick - self.base, tick - self.base if take_dt is None else take_dt, "frame_sample", "",
            sandbox_cam_active_b=active, hud_hidden_b=active, quickbar_hide_flag_b=active,
            quickbar_widget_visible_b=0 if active else 1, cam_yaw_deg=yaw, aux_n=bits,
        )

    def C(self, tick, kind, detail="", take_dt=None, **kw):
        return _make_cli_row(self.lastf, tick, tick - self.base, tick - self.base if take_dt is None else take_dt,
                             kind, detail, **kw)

    def arm(self, go_tick, allow_pre=1):
        _next_seq()  # transicion armada (T6)
        return [
            self.S(go_tick - 50.0, "arm_ready", so="armada", v1=allow_pre, v2=1.0, v3=2),
            self.S(go_tick, "go_sent", so="rodando", v1=_sf(go_tick), v2=go_tick, v3=2),
            self.S(go_tick, "dispatch", "actor_1", "rpc", v1=_sf(go_tick), v2=go_tick),
            self.S(go_tick, "dispatch", "actor_2", "rpc", v1=_sf(go_tick), v2=go_tick),
        ]

    def terminal(self, tick, so, lease_age=130.0, allow_post=1, dtsum=None):
        if "hombre_muerto" in so:
            _next_seq()  # terminal no publicable con el lease vencido (T6 + brief:17, :70)
        f = _sf(tick)
        return [
            self.S(tick, "take_terminal", so=so, v1=f, v2=tick, v3=(tick - self.base) if dtsum is None else dtsum,
                   v4=lease_age, v5=f, v6=1, v7=1, v8=allow_post, v9=0, v10=0, v11=0),
            self.S(tick + 10.0, "cleanup_done", so=so, v1=_sf(tick + 10.0), v2=tick + 10.0, v3=allow_post, v4=1),
        ]

    def directors(self, t0, t1, step=500.0, allow=0, so="rodando"):
        out = []
        t = t0
        while t <= t1:
            out.append(self.S(t, "director_sample", "director", so, v1=1.0, v2=1, v3=allow, v4=0))
            t += step
        return out

    def state_recv(self, tick, state, origin, seq=None, epoch=1, director="dir_main", tid=None):
        if seq is None:
            seq = self.seq_for(state, origin, epoch=epoch, tid=tid)
        return self.C(tick, "take_state_recv", director, ack_cur_epoch_n=epoch,
                      ack_cur_take_id=self.tid if tid is None else tid, ack_cur_state=state, ack_cur_origin=origin,
                      aux_n=seq)


def _srv_status_op(b, tid, *, state="rodando", origin="rpc", epoch=1, transitions=0, rejected=0, reg="", sender="",
                   payload="", term_frame=0, term_lease=0.0, director="dir_main"):
    b.emit_op(
        "server", "take_scene_prep", args_str={"op": "status", "take_id": tid},
        read_str={
            "active_take_id": tid, "take_state": state, "take_origin": origin, "director_id": director,
            "director_engine_uid": "qa-uid-dir-main", "reg_engine_uid": reg, "sender_engine_uid": sender,
            "payload_sender_id": payload, "observer_stamp": b.probe_ver, "adapter_ver": ADAPTER_VER,
        },
        read_num={
            "srv_epoch": epoch, "transitions_n": transitions, "restorations_n": transitions,
            "srv_key_rpc_recv_n": rejected, "srv_key_rpc_rejected_n": rejected, "term_frame": term_frame,
            "term_lease_age_ms": term_lease, "term_tick_ms": 0.0, "restore_frame": term_frame, "cleanup_end_frame": term_frame,
            "last_ok_poll_ms": 0.0, "lease_ms": 3000.0, "scene_ok_b": 1, "observer_ok_b": 1,
        },
    )


def _cli_status_op(b, tid, *, state="rodando", origin="rpc", epoch=1, seq=2, director="dir_main", cam_active=1):
    b.emit_op(
        "client", "take_cam_prep", args_str={"op": "status", "take_id": tid},
        read_str={
            "cli_cached_take_id": tid, "cli_cached_state": state, "cli_cached_origin": origin,
            "cli_cached_director_id": director, "loaded_path_hash": "b6_cam_v1_8f3a1c", "pending_stop_take_id": "",
        },
        read_num={
            "cli_cached_epoch": epoch, "cli_state_seq": seq, "cli_state_recv_tick_ms": 0.0,
            "sandbox_cam_active_b": cam_active, "cam_ready_b": 1, "lease_ms": 3000.0, "last_ok_poll_ms": 0.0,
        },
    )


def _binding_op(b, op, rows_keys, *, conflict_rows=(), target_key=None, build="1.30.164200"):
    rows = [{"alt_idx": 0, "action_name": ACTION, "key_name": k} for k in rows_keys]
    rows += [{"alt_idx": 0, "action_name": a, "key_name": k} for a, k in conflict_rows]
    if op == "audit_candidates":
        # La auditoria enumera cada candidata: una fila por alternativa, con `key_name` vacio
        # en la accion si no hay vinculacion.
        rows += [{"alt_idx": 0, "action_name": "", "key_name": k}
                 for k in ("kF9", "kF10", "kBackslash", "kRBracket") if k not in rows_keys]
    args = {"action_name": ACTION, "op": op}
    if target_key:
        args["target_key"] = target_key
    read_s = {
        "bound_keys_csv": ",".join(rows_keys), "build_version": build, "conflicting_actions_csv": "",
        "selected_alt_key": "kF10", "selected_def_key": "kF9",
    }
    if op == "audit_candidates":
        read_s["candidate_keys_csv"] = "kF9,kF10,kBackslash,kRBracket"
        read_s["unbound_keys_csv"] = "kF10,kBackslash,kRBracket"
    b.emit_op(
        "client", "take_key_op", args_str=args, read_str=read_s,
        read_num={
            "candidates_checked_n": 4, "conflict_count_alt": 0, "conflict_count_def": 0, "export_called_b": 1,
            "free_candidates_n": 3, "input_id": 77,
        },
        ncol=BIND_NCOL, scol=BIND_SCOL, rows=rows,
    )


def _emit_take_meta(b, tid, stage, case, rep, **extra):
    row = {"case_id": case, "kind": "take_meta", "rep": rep, "stage": stage, "take_id": tid}
    row.update(extra)
    b.scenario_rows.append(row)


def _emit_stim(b, tid, stage, case, stim_type, h_ms, **extra):
    row = {"case_id": case, "h_ms": float(h_ms), "kind": "stimulus", "stage": stage, "stim_type": stim_type, "take_id": tid}
    row.update(extra)
    b.scenario_rows.append(row)


def _emit_s0(b, ctx):
    prefix = ctx["prefix"]
    b.emit_hello("server", "srv-inst-1")
    b.emit_hello("client", "cli-inst-1")
    b.scenario_rows.append(
        {"calib_sign": 1, "calib_step_deg": 4.5, "eps_look_deg": 0.5, "kind": "run_meta", "no_pulse_shift_deg": 0.05,
         "take_id_prefix": prefix}
    )
    b.emit_op(
        "server", "take_scene_prep", args_str={"op": "verify"},
        read_str={"adapter_ver": ADAPTER_VER, "observer_stamp": b.probe_ver}, read_num={"observer_ok_b": 1, "scene_ok_b": 1},
    )
    conflict = [("UAGear", "kF9")] if ctx["mutant"] == "conflicto_tecla_ignorado" else []
    _binding_op(b, "audit_candidates", ["kF9"], conflict_rows=[("UAGear", "kG")] + conflict)
    _emit_take_meta(b, prefix + "keydef", "S0a", "keydef", 1)
    _kd_mk = _Mk(400.0, prefix + "keydef")
    _kd_srv = _kd_mk.directors(550.0, 800.0, step=250.0) + _kd_mk.terminal(900.0, "parada:juego", dtsum=500.0)
    _kd_cli = [_kd_mk.fs(350.0), _kd_mk.fs(450.0), _kd_mk.C(600.0, "key_edge", "press_accepted", aux_n=1)]
    _next_seq(); _next_seq()  # rodando y terminal no observados de keydef (T6)
    b.emit_take_jobs(prefix + "keydef", _kd_mk.arm(500.0), _kd_srv, _kd_cli)
    _binding_op(b, "bind_key", ["kF10"], target_key="kF10")

    b.clock(900.0)
    b.emit_hello("client", "cli-inst-2")
    tid = prefix + "keyreb"
    base = 2000.0
    b.emit_pings("S0b", 1, base, phases=("pre",))
    _emit_take_meta(b, tid, "S0b", "keyreb", 1, h_start_ms=base)
    _emit_stim(b, tid, "S0b", "keyreb", "key_press", base + 600.0, key="kF9")
    _emit_stim(b, tid, "S0b", "keyreb", "key_press", base + 1300.0, key="kF10")
    mk = _Mk(base, tid)
    arm = mk.arm(base + 100.0)
    srv = mk.directors(base + 150.0, base + 1300.0, step=150.0) + mk.terminal(base + 1330.0, "parada:juego")
    cli = []
    t = base - 300.0
    press_new = base + 1305.0
    edge_done = False
    while t <= base + 1700.0:
        bits = 0
        if not edge_done and t >= press_new:
            bits = 1
            edge_done = True
        cli.append(mk.fs(t, bits=bits))
        t += 90.0
    cli.append(mk.C(press_new, "key_edge", "press_accepted", aux_n=1, take_dt=1205.0))
    _next_seq(); _next_seq()  # rodando y terminal no observados de keyreb (T6)
    b.emit_take_jobs(tid, arm, srv, cli)
    b.emit_pings("S0b", 1, base, phases=("post",))
    _binding_op(b, "bind_key", ["kF9"], target_key="kF9")
    _binding_op(b, "restore_bindings", ["kF9"])


def _emit_main_series(b, ctx):
    """S1, S1sel, S1c, S2 y S2c con sus resets observados, perturbacion y 4 pings por repeticion."""
    fixture = ctx["fixture"]
    prefix = ctx["prefix"]
    mut = ctx["mutant"]
    s1_delays = ctx["s1_delays"]

    def series(stage, label, bases, mode, origin, *, reset=False, delays=(0.0, 0.0, 0.0), extra=None):
        for rep in (1, 2, 3):
            tid = f"{prefix}{label}-r{rep}"
            base = bases[rep - 1]
            kw = dict(extra(rep)) if extra else {}
            if reset:
                b.clock(base - 2500.0)
                if rep == 2:
                    b.emit_op("server", "take_scene_prep", args_str={"op": "perturb_fixture"}, read_num={"scene_ok_b": 1})
                b.clock(base - 1500.0)
                b.emit_op("server", "take_scene_prep", args_str={"op": "reset"}, read_num={"scene_ok_b": 1}, frame=_sf(base - 1500.0))
                b.clock(base - 1400.0)
                b.emit_op(
                    "server", "act_observe",
                    args_num={"center_x_m": 103.0, "center_z_m": 101.0, "radius_m": 30.0},
                    read_str={"adapter_ver": ADAPTER_VER, "backend_class": "DSBX_QA_ActorAdapterExp", "core_ver": b.probe_ver},
                    read_num={"backend_available_b": 1, "world_props_n": 4, "world_actors_n": 2,
                              "extra_entities_n": 0}, ncol=ACT_OBS_NCOL, scol=ACT_OBS_SCOL,
                    rows=_make_b6_obs_rows(fixture, skip_reset=(ctx["no_reset_b6"] and rep == 2 and stage == "S1")),
                    frame=_sf(base - 1400.0) + 3,
                )
            b.emit_pings(stage, rep, base, phases=("pre",))
            arm_r, srv_r, cli_r, stim_r, meta_r = _build_positive_take_rows(
                fixture, tid, stage, rep, base, mode=mode, origin=origin, epoch=b.epoch,
                allow_dmg_pre_b=1 if rep in (1, 3) else 0, go_delay_ms=delays[rep - 1],
                hold_ms=650.0 if (origin == "juego" and rep == 2) else 0.0, **kw,
            )
            b.scenario_rows.append(meta_r)
            b.scenario_rows.extend(stim_r)
            _restart_after = mut == "peer_reiniciado_en_toma" and stage == "S1" and rep == 2
            b.emit_take_jobs(tid, arm_r, srv_r, cli_r, mode=mode, arm_extra_s={"stop_inject": "none"})
            if _restart_after:
                # S9: armado y observacion primero; el reinicio (entregado al tiempo del terminal) la interrumpe.
                b.emit_op("server", "take_scene_prep", args_str={"op": "restart_epoch"},
                          read_num={"srv_epoch": b.epoch + 1}, deliver_at=base + 1300.0)
                b.epoch += 1
            if origin == "web" and stage in ("S1", "S1c"):
                _term = [r for r in srv_r if r["row_kind"] == "take_terminal"][0]
                # La orden web entra en su t0 (20 ms antes del terminal) y su sobre cubre el frame terminal.
                b.emit_op("server", "take_stop", args_str={"take_id": tid, "origin": "web"},
                          read_str={"take_state": "parada", "take_origin": "web"},
                          read_num={"srv_frame": int(_term["v1"]), "srv_tick_ms": float(_term["v2"]),
                                    "transitions_n": 1, "restorations_n": 1},
                          deliver_at=float(_term["v2"]) - 20.0, frame=int(_term["v1"]))
            b.emit_pings(stage, rep, base, phases=("post",))

    def s1_extra(rep):
        kw = {}
        if mut == "despachar_desfasado" and rep == 2:
            kw.update(actor2_dispatch_lag_ms=160.0, actor2_lag_ms=160.0)
        if mut == "jitter_gt_100ms" and rep == 2:
            kw.update(actor1_lag_ms=160.0)
        if mut == "fase_muestreo_desplazada" and rep == 3:
            kw.update(cam_advance_ms=150.0)
        if mut == "peer_reiniciado_en_toma" and rep == 2:
            kw.update(interrupt_at_ms=1200.0)
        if mut == "proteccion_retenida_al_salir" and rep == 1:
            kw.update(no_restore=True)
        if mut == "traza_cam_incompleta" and rep == 2:
            kw.update(drop_cam_window=(1000.0, 2000.0))
        if mut == "cam_desviada_b6" and rep == 2:
            kw.update(cam_dev=(0.85, 1050.0))
        return kw

    series("S1", "s1", [10000.0, 20000.0, 30000.0], "rpc", "web", reset=True, delays=s1_delays, extra=s1_extra)
    series("S1sel", "s1sel", [60000.0, 70000.0, 80000.0], "rpc", "web", delays=(0.0, 160.0, 0.0))
    series("S1c", "s1c", [100000.0, 110000.0, 120000.0], "common_time", "web", reset=True,
           extra=lambda rep: {"actor1_lag_ms": 160.0} if (mut == "jitter_gt_100ms" and rep == 2) else {})

    def s2_extra(rep):
        kw = {}
        if mut == "retraso_lectura_tecla_gt_1s":
            kw["key_delay_ms"] = 1250.0
        if mut == "gesto_pendiente_no_cancelado":
            kw["pending_not_cancelled"] = True
        return kw

    series("S2", "s2", [140000.0, 150000.0, 160000.0], "rpc", "juego", extra=s2_extra)
    series("S2c", "s2c", [170000.0, 180000.0, 190000.0], "common_time", "juego", reset=True)
def _cut_begin(b, L):
    """Ultimo keepalive 200 de cada peer exactamente en L y corte real del puente de los dos peers."""
    b.clock(L)
    for peer in ("server", "client"):
        b.emit_keepalive(peer, L)
    b.emit_cut("server", "cut_start", L + 1.0)
    b.emit_cut("client", "cut_start", L + 1.5)
    b.clock(L + 2.0)


def _cut_end(b, L, end):
    b.clock(end)
    b.emit_cut("server", "cut_end", end)
    b.emit_cut("client", "cut_end", end + 0.5)
    b.cuts.extend([("server", L + 1.0, end), ("client", L + 1.5, end + 0.5)])


def _cut_windows(b, tid, stage, case, L):
    for peer in ("server", "client"):
        row = {
            "case_id": case, "kind": "cut_window", "last_ok_poll_h_ms": float(L), "last_ok_poll_tick_ms": float(L),
            "lease_ms": 3000.0, "peer": peer, "reconnect_poll_h_ms": None, "reconnect_poll_tick_ms": None,
            "stage": stage, "take_id": tid,
        }
        b.scenario_rows.append(row)
        b.cut_rows.append(row)


def _emit_s3a(b, ctx):
    prefix = ctx["prefix"]
    # Los armados rechazados van en su tiempo de escenario (195 s); el reloj del puente trae la
    # deriva del conteo de ordenes de las series, que no es tiempo de escenario.
    b.t_ms = 195000.0
    for err in ("cam_not_ready", "actor_incapable", "no_director"):
        b.emit_op("server", "take_arm", args_str={"mode": "rpc", "take_id": f"{prefix}err-{err}"}, status="error",
                  reason=err, read_str={"err": err})
    # Observador de segmento de los armados rechazados: filas crudas quietas que cubren el intento y su plazo.
    _obs_base = float(_sf(b.t_ms) * 50)
    _obs_srv, _obs_cli = [], []
    _t_obs = _obs_base
    while _t_obs <= _obs_base + 1900.0:
        _obs_srv.append(_make_srv_row(_sf(_t_obs), _t_obs, _t_obs - _obs_base, _t_obs - _obs_base, "act_sample", "actor_1", "rodando",
                                      v1=102.0, v2=10.0, v3=104.0, v4=0.0))
        _obs_srv.append(_make_srv_row(_sf(_t_obs), _t_obs, _t_obs - _obs_base, _t_obs - _obs_base, "act_sample", "actor_2", "rodando",
                                      v1=104.0, v2=10.0, v3=104.0, v5=0, v6=0, v7=0, v8=10, v9=0, v10=2, v11=0))
        _t_obs += 50.0
    _t_obs = _obs_base + 10.0
    _f_obs = _cf(_t_obs)
    while _t_obs <= _obs_base + 1900.0:
        _obs_cli.append(_make_cli_row(_f_obs, _t_obs, _t_obs - _obs_base, _t_obs - _obs_base, "frame_sample", "",
                                      sandbox_cam_active_b=0, hud_hidden_b=0, quickbar_hide_flag_b=0,
                                      quickbar_widget_visible_b=1, cam_yaw_deg=10.0))
        _f_obs += 1
        _t_obs += 88.0
    b.emit_job_with_pages("server", "take_srv_observe_start", prefix + "s3aobs", SRV_NCOL, SRV_SCOL, _obs_srv)
    b.emit_job_with_pages("client", "take_cli_watch_start", prefix + "s3aobs", CLI_NCOL, CLI_SCOL, _obs_cli)

    # Rama 1 de conn_drop (sin efectos): GO debido a los 3400 ms del ultimo poll 200; el lease ya vencio.
    L = 210000.0
    tid = prefix + "cdrop1"
    mk = _Mk(L - 1000.0, tid)
    _emit_take_meta(b, tid, "S3a", "conn_drop_no_effects", 1, allow_dmg_pre_b=1)
    _cut_windows(b, tid, "S3a", "conn_drop_no_effects", L)
    _cut_begin(b, L)
    _next_seq()  # transicion armada de cdrop1, sin `arm()` que la consuma (T6)
    arm = [mk.S(L - 100.0, "arm_ready", so="armada", v1=1, v2=1.0, v3=2)]
    srv = mk.directors(L + 500.0, L + 2500.0, step=1000.0, allow=0)
    srv += [mk.S(L + 600.0, "act_sample", "actor_1", "rodando", v1=102.0, v2=10.0, v3=104.0, v4=0.0),
            mk.S(L + 1600.0, "act_sample", "actor_1", "rodando", v1=102.0, v2=10.0, v3=104.0, v4=0.0)]
    srv += mk.terminal(L + 3010.0, "parada:hombre_muerto", lease_age=3010.0, dtsum=0.0)
    srv.append(mk.S(L + 3100.0, "rpc_emit", "TAKE_STATE", "blocked_lease", v1=3100.0, v2=0))
    srv.append(mk.S(L + 3100.0, "act_sample", "actor_1", "parada:hombre_muerto", v1=102.0, v2=10.0, v3=104.0, v4=0.0))
    srv += mk.directors(L + 3100.0, L + 3300.0, step=200.0, allow=1, so="parada:hombre_muerto")
    cli = [mk.fs(L + 500.0), mk.fs(L + 1500.0), mk.fs(L + 2500.0)]
    cli.append(mk.C(L + 3030.0, "cli_safety_exit", "lease_expired", aux_n=mk.lastf + 1, take_dt=3030.0))
    cli += [mk.fs(L + 3100.0), mk.fs(L + 3300.0)]
    _cut_end(b, L, L + 3500.0)
    b.emit_take_jobs(tid, arm, srv, cli, mode="common_time", arm_state="stopped", arm_reason="lease_expired",
                     arm_ticks=(L + 3005.0, L + 3010.0, L + 3012.0))

    # Rama 2 (interrupcion tras efectos): GO a los 1500 ms del ultimo poll 200, con efectos reales.
    L = 220000.0
    tid = prefix + "cdrop2"
    mk = _Mk(L - 1000.0, tid)
    _emit_take_meta(b, tid, "S3a", "conn_drop_after_effects", 2, allow_dmg_pre_b=1)
    _cut_windows(b, tid, "S3a", "conn_drop_after_effects", L)
    _cut_begin(b, L)
    arm = mk.arm(L + 1500.0)
    srv = [mk.S(L + 1400.0, "director_sample", "director", "pre_go", v1=1.0, v2=1, v3=1, v4=0)]
    srv += mk.directors(L + 1500.0, L + 3000.0, step=500.0, allow=0)
    srv += mk.terminal(L + 3010.0, "parada:hombre_muerto", lease_age=3010.0, allow_post=1, dtsum=1510.0)
    _next_seq()  # rodando no observado de cdrop2 (T6)
    srv.append(mk.S(L + 3100.0, "rpc_emit", "TAKE_STATE", "blocked_lease", v1=3100.0, v2=0))
    srv += mk.directors(L + 3100.0, L + 3300.0, step=200.0, allow=1, so="parada:hombre_muerto")
    cli = [mk.C(L + 1505.0, "go_recv", "rpc_go", aux_n=_sf(L + 1500.0)), mk.C(L + 1506.0, "go_deliver", "delivered", aux_n=_sf(L + 1500.0))]
    t = L + 1510.0
    while t <= L + 3020.0:
        cli.append(mk.fs(t, active=1, take_dt=t - L - 1500.0))
        t += 90.0
    cli.append(mk.C(L + 3030.0, "cli_safety_exit", "lease_expired", aux_n=mk.lastf + 1, take_dt=3030.0))
    cli += [mk.fs(L + 3100.0), mk.fs(L + 3190.0), mk.fs(L + 3300.0, yaw=14.5)]
    _emit_stim(b, tid, "S3a", "conn_drop_after_effects", "look_pulse", L + 3200.0, dx_px=40, sign=1)
    _cut_end(b, L, L + 3500.0)
    b.emit_take_jobs(tid, arm, srv, cli, arm_state="stopped", arm_reason="lease_expired",
                     arm_ticks=(L + 3005.0, L + 3010.0, L + 3012.0))

    for i, (case, label) in enumerate((("stop_before_go", "s3a1"), ("double_stop_at_go", "s3a2"), ("stop_at_600ms", "s3a3"))):
        base = 230000.0 + 3000.0 * i
        tid = prefix + label
        mk = _Mk(base, tid)
        _emit_take_meta(b, tid, "S3a", case, 3 + i)
        arm = [mk.S(base + 50.0, "arm_ready", so="armada", v1=1, v2=1.0, v3=2)] if case == "stop_before_go" else mk.arm(base + 100.0)
        # Transiciones sin instantanea de este stop (T6): las que haya (armada y
        # terminal, y rodando si llego al GO) consumen numero aunque ninguna
        # recepcion las muestre. `stop_before_go` no pasa por rodando.
        _next_seq(); _next_seq()
        # Cada stop tiene su observacion: muestras de actor en el servidor y frames en el cliente.
        srv = mk.directors(base + 150.0, base + 400.0, step=250.0)
        srv += [mk.S(base + 200.0, "act_sample", "actor_1", "rodando", v1=102.0, v2=10.0, v3=104.0, v4=0.0),
                mk.S(base + 400.0, "act_sample", "actor_1", "rodando", v1=102.0, v2=10.0, v3=104.0, v4=0.0)]
        srv += mk.terminal(base + 600.0, "parada:web", dtsum=600.0)
        srv.append(mk.S(base + 700.0, "act_sample", "actor_1", "parada:web", v1=102.0, v2=10.0, v3=104.0, v4=0.0))
        cli_st = [mk.fs(base + 150.0), mk.fs(base + 300.0), mk.fs(base + 450.0), mk.fs(base + 700.0)]
        b.clock(base + 10.0)
        b.emit_take_jobs(tid, arm, srv, cli_st)
        for _n in range(2 if case == "double_stop_at_go" else 1):
            b.emit_op(
                "server", "take_stop", args_str={"take_id": tid, "origin": "web"},
                read_str={"take_state": "parada", "take_origin": "web"},
                read_num={"srv_frame": _sf(base + 600.0), "srv_tick_ms": base + 600.0, "dtsum_ms": 600.0, "take_dtsum_ms": 600.0,
                          "transitions_n": 1, "restorations_n": 1, "allow_dmg_post_b": 1, "pending_cues_n": 0,
                          "exp_emote_req_id_n": 0, "future_cues_fired_n": 0},
            )


GUARDS = (
    ("guard_a", "old_take_same_epoch", "guarda"),
    ("guard_b", "other_epoch", "guardb"),
    ("guard_c1", "other_director_c1", "guardc1"),
    ("guard_c2", "other_director_c2", "guardc2"),
)


def _emit_s3b(b, ctx):
    prefix = ctx["prefix"]
    b.clock(240000.0)
    tid = prefix + "nokeys"
    mk = _Mk(241000.0, tid)
    _emit_take_meta(b, tid, "S3b", "no_take_keys", 0)
    # `nokeys` tiene una toma de verdad (armada y rodando), y el menu y el chat siguen abiertos
    # mientras se pulsan las teclas: cada bloqueador se abre antes de su pulsacion y el cierre
    # (`none`) llega despues de las tres.
    b.emit_op("client", "take_cam_prep", args_str={"op": "set_ui_blocker", "ui_blocker": "menu"},
              read_num={"chat_open_b": 0, "menu_open_b": 1}, deliver_at=241150.0)
    b.emit_op("client", "take_cam_prep", args_str={"op": "set_ui_blocker", "ui_blocker": "chat"},
              read_num={"chat_open_b": 1, "menu_open_b": 0}, deliver_at=241250.0)
    b.emit_op("client", "take_cam_prep", args_str={"op": "set_ui_blocker", "ui_blocker": "none"},
              read_num={"chat_open_b": 0, "menu_open_b": 0}, deliver_at=241450.0)
    srv_nk = mk.directors(241100.0, 241500.0, step=200.0) + mk.terminal(241600.0, "parada:web", dtsum=600.0)
    cli = [mk.fs(241050.0, active=1), mk.fs(241150.0, active=1), mk.fs(241250.0, active=1), mk.fs(241350.0, active=1),
           mk.fs(241450.0, active=1), mk.fs(241540.0, active=1)]
    cli += [mk.C(241100.0 + 100.0 * i, "key_edge", d, aux_n=0) for i, d in enumerate(("ignored_no_take", "ignored_menu", "ignored_chat"))]
    _next_seq(); _next_seq()  # rodando y terminal no observados de nokeys (T6)
    b.emit_take_jobs(tid, mk.arm(241020.0), srv_nk, cli)

    prior = prefix + "prior"
    base = 245000.0
    mk = _Mk(base, prior)
    _emit_take_meta(b, prior, "S3b", "prior_terminal_same_epoch", 5)
    srv = mk.directors(base + 150.0, base + 400.0, step=250.0) + mk.terminal(base + 600.0, "parada:web", dtsum=600.0)
    _next_seq(); _next_seq()  # rodando y terminal no observados de prior (T6)
    b.emit_take_jobs(prior, mk.arm(base + 100.0), srv, [], skip_cli=True)

    for i, (case, rej_case, label) in enumerate(GUARDS):
        rep = i + 1
        base = 250000.0 + 10000.0 * i
        tid = prefix + label
        mk = _Mk(base, tid)
        Rk = base + 1500.0
        pair_tid = prior if case == "guard_a" else tid
        attempts = [Rk] if case in ("guard_a", "guard_b") else [Rk + 250.0 * n for n in range(7)]
        decision = "repeat_terminal" if case == "guard_a" else "rejected"
        # El caso (b) del contrato es un epoch VIEJO en cache: el epoch nuevo del TAKE_STATE lo cancela (#33).
        req_epoch = (b.epoch - 1) if case == "guard_b" else b.epoch

        b.emit_pings("S3b", rep, base, phases=("pre",))
        arm = mk.arm(base + 100.0)
        # La armada consume su numero antes que rodando y parada (T6, en ese orden).
        _gseq_r = _next_seq(); _gseq_p = _next_seq()
        srv = mk.directors(base + 150.0, base + 3000.0, step=500.0, allow=0)
        srv += [mk.S(t, "rpc_emit", "TAKE_STATE", "sent", v1=40.0, v2=1) for t in (base + 108.0, base + 608.0, base + 1108.0, base + 1608.0, base + 2108.0)]
        for n, t in enumerate(attempts):
            srv.append(mk.S(t + 10.0, "key_rpc", pair_tid, decision, v1=req_epoch, v2=n, v3=b.epoch))
        srv += mk.terminal(base + 3020.0, "parada:web")

        cli = [mk.fs(base - 300.0), mk.C(base + 105.0, "go_recv", "rpc_go", aux_n=_sf(base + 100.0)),
               mk.C(base + 110.0, "go_deliver", "delivered", aux_n=_sf(base + 100.0))]
        press = Rk - 10.0
        edge_done = False
        t = base + 120.0
        while t <= Rk + 40.0:
            bits = 0
            if not edge_done and t >= press:
                bits, edge_done = 1, True
            cli.append(mk.fs(t, active=1, bits=bits))
            t += 90.0
        cli.append(mk.C(press, "key_edge", "press_accepted", aux_n=1))
        for n, t_att in enumerate(attempts):
            cli.append(mk.C(t_att - 5.0, "rpc_stop_sent", pair_tid, aux_n=n))
        if case == "guard_a":
            cli.append(mk.C(Rk + 30.0, "ack_recv", "repeat_ack", ack_req_epoch_n=b.epoch, ack_req_take_id=prior,
                            ack_req_state="parada", ack_req_origin="web", ack_resp_class="repeat_terminal",
                            ack_cur_epoch_n=b.epoch, ack_cur_take_id=tid, ack_cur_state="rodando", ack_cur_origin="rpc", aux_n=_gseq_r))
        t = base + 120.0
        cli.append(mk.state_recv(t, "rodando", "rpc", _gseq_r, epoch=b.epoch))
        for k in range(1, 6):
            cli.append(mk.state_recv(base + 120.0 + 500.0 * k, "rodando", "rpc", _gseq_r, epoch=b.epoch))
        t = Rk + 60.0
        while t <= base + 3200.0:
            cli.append(mk.fs(t, active=0, yaw=14.5 if t >= Rk + 120.0 else 10.0))
            t += 90.0
        cli.append(mk.state_recv(base + 3050.0, "parada", "web", _gseq_p, epoch=b.epoch))

        if case != "guard_a":
            # En (b) el pendiente se cierra al ver el epoch nuevo (#33): primer TAKE_STATE tras la pulsacion.
            _pend_hi = (base + 1620.0) if case == "guard_b" else float("inf")
            for _r in cli:
                if _r["row_kind"] == "frame_sample" and press <= float(_r["cli_tick_ms"]) < _pend_hi:
                    _r["aux_n"] = int(_r["aux_n"]) | 4
        _emit_take_meta(b, tid, "S3b", case, rep, contemp_yaw_ref_deg=10.0, allow_dmg_pre_b=1, h_start_ms=base)
        _emit_stim(b, tid, "S3b", case, "key_press", press, key="kF9")
        for off in (120.0, 160.0):
            _emit_stim(b, tid, "S3b", case, "look_pulse", Rk + off, dx_px=40, sign=1)
        _emit_stim(b, tid, "S3b", case, "web_stop", base + 3000.0)
        b.scenario_rows.append(
            {"case_id": rej_case, "cli_tick_ms": Rk, "guard_take_id": tid, "h_ms": Rk, "kind": "key_rejection",
             "payload_sender_id": "", "reg_engine_uid": "", "sender_engine_uid": "", "srv_tick_ms": Rk + 10.0,
             "stage": "S3b", "take_id": tid}
        )
        b.emit_take_jobs(tid, arm, srv, cli, arm_extra_s={"stop_inject": "none"})
        b.clock(Rk + 300.0)
        reg, snd, pay = "", "", ""
        if case in ("guard_c1", "guard_c2"):
            reg, snd, pay = "qa-uid-dir-other", "qa-uid-real-0001", "dir_main" if case == "guard_c1" else "dir_other"
        # El `status` se lee en Rk+300: declara los rechazos recibidos hasta esa lectura
        # (Rk+10 y Rk+260 en c1/c2), no los que llegan despues (brief:353, T10).
        _srv_status_op(b, tid, epoch=b.epoch,
                       rejected=0 if case == "guard_a" else (2 if case in ("guard_c1", "guard_c2") else len(attempts)),
                       reg=reg, sender=snd, payload=pay)
        _cli_status_op(b, tid, epoch=b.epoch, seq=_gseq_r)
        b.emit_pings("S3b", rep, base, phases=("post",))
def _key_take(b, ctx, label, case, rep, base, *, flow, inject, arm_n=None, stim_offset=1500.0, origin="juego", ping=False):
    """Toma de S3c con parada por tecla (un `_build_positive_take_rows` corto) y sus ordenes crudas."""
    prefix = ctx["prefix"]
    tid = prefix + label
    if ping:
        b.emit_pings("S3c", rep, base, phases=("pre",))
    arm_r, srv_r, cli_r, stim_r, meta_r = _build_positive_take_rows(
        ctx["fixture"], tid, "S3c", rep, base, mode="rpc", origin=origin, epoch=b.epoch, stim_offset=stim_offset,
        key_flow=flow, post_steps=4, hold_pending=(inject == "hold_all_ack"),
    )
    meta_r["case_id"] = case
    for s in stim_r:
        s["case_id"] = case
    b.scenario_rows.append(meta_r)
    b.scenario_rows.extend(stim_r)
    b.emit_take_jobs(tid, arm_r, srv_r, cli_r, arm_extra_s={"stop_inject": inject}, arm_extra_n=arm_n)
    if ping:
        b.emit_pings("S3c", rep, base, phases=("post",))
    return tid, srv_r, cli_r


def _emit_cut_case(b, ctx, case, label, rep, L, kind):
    prefix = ctx["prefix"]
    tid = prefix + label
    mk = _Mk(L - 1000.0, tid)
    _emit_take_meta(b, tid, "S3c", case, rep, contemp_yaw_ref_deg=10.0, allow_dmg_pre_b=1, lease_ms=3000.0, h_start_ms=L - 1000.0)
    _cut_windows(b, tid, "S3c", case, L)
    _cut_begin(b, L)
    arm = mk.arm(L - 900.0)
    srv = [mk.S(L - 975.0, "director_sample", "director", "pre_go", v1=1.0, v2=1, v3=1, v4=0)]
    srv += mk.directors(L - 800.0, L + (1500.0 if kind == "before" else 2800.0), step=500.0, allow=0)
    cli = [mk.fs(L - 950.0), mk.C(L - 895.0, "go_recv", "rpc_go", aux_n=_sf(L - 900.0)),
           mk.C(L - 890.0, "go_deliver", "delivered", aux_n=_sf(L - 900.0)),
           mk.state_recv(L - 880.0, "rodando", "rpc", epoch=b.epoch)]
    t = L - 880.0
    last_active = L + (1500.0 if kind == "before" else 3020.0)
    press = L + 1500.0
    edge_done = False
    while t <= last_active:
        bits = 0
        if kind == "before" and not edge_done and t >= press + 5.0:
            bits, edge_done = 1, True
        cli.append(mk.fs(t, active=1, bits=bits))
        t += 90.0
    if kind == "before":
        srv.append(mk.S(L + 1515.0, "key_rpc", tid, "accepted", v1=b.epoch, v2=0, v3=b.epoch))
        srv.append(mk.S(L + 1535.0, "rpc_emit", "ACK", "sent", v1=1535.0, v2=1))
        srv += mk.terminal(L + 1525.0, "parada:juego", lease_age=1525.0, dtsum=2525.0)
        srv += mk.directors(L + 1600.0, L + 3300.0, step=500.0, allow=1, so="parada:juego")
        srv += mk.directors(L + 3100.0, L + 3300.0, step=200.0, allow=1, so="parada:juego")
        cli.append(mk.C(press + 5.0, "key_edge", "press_accepted", aux_n=1))
        cli.append(mk.C(press + 6.0, "rpc_stop_sent", tid, aux_n=0))
        cli.append(mk.C(press + 20.0, "cli_safety_exit", "key_press", aux_n=mk.lastf + 1, take_dt=2520.0))
        cli.append(mk.C(press + 45.0, "ack_recv", "stop_ack", ack_req_epoch_n=b.epoch, ack_req_take_id=tid,
                        ack_req_state="parada", ack_req_origin="juego", ack_resp_class="first_terminal",
                        ack_cur_epoch_n=b.epoch, ack_cur_take_id=tid, ack_cur_state="parada", ack_cur_origin="juego",
                        aux_n=mk.seq_for("parada", "juego", epoch=b.epoch)))
        t = press + 40.0
        while t <= L + 3450.0:
            cli.append(mk.fs(t, active=0))
            t += 90.0
        _emit_stim(b, tid, "S3c", case, "key_press", press, key="kF9")
    else:
        srv += mk.terminal(L + 3010.0, "parada:hombre_muerto", lease_age=3010.0, dtsum=4010.0)
        srv.append(mk.S(L + 3100.0, "rpc_emit", "TAKE_STATE", "blocked_lease", v1=3100.0, v2=0))
        srv += mk.directors(L + 3100.0, L + 3300.0, step=200.0, allow=1, so="parada:hombre_muerto")
        cli.append(mk.C(L + 3030.0, "cli_safety_exit", "lease_expired", aux_n=mk.lastf + 1, take_dt=4030.0))
        t = L + 3040.0
        while t <= L + 3450.0:
            cli.append(mk.fs(t, active=0, yaw=14.5 if t >= L + 3200.0 else 10.0))
            t += 90.0
        _emit_stim(b, tid, "S3c", case, "look_pulse", L + 3200.0, dx_px=40, sign=1)
        if kind == "after":
            cli.append(mk.C(L + 3400.0, "key_edge", "ignored_no_take", aux_n=0))
            _emit_stim(b, tid, "S3c", case, "key_press", L + 3400.0, key="kF9")
    _cut_end(b, L, L + 3500.0)
    ticks = (L + 1530.0, L + 1535.0, L + 1537.0) if kind == "before" else (L + 3005.0, L + 3010.0, L + 3012.0)
    b.emit_take_jobs(tid, arm, srv, cli, arm_state="stopped", arm_reason="lease_expired" if kind != "before" else "",
                     arm_ticks=ticks)
    if kind != "before":
        b.clock(L + 3600.0)
        _srv_status_op(b, tid, state="parada", origin="hombre_muerto", epoch=b.epoch, transitions=1,
                       term_frame=_sf(L + 3010.0), term_lease=3010.0)
        _cli_status_op(b, tid, state="parada", origin="hombre_muerto", epoch=b.epoch,
                       seq=mk.seq_for("rodando", "rpc", epoch=b.epoch), cam_active=0)


def _plain_take(b, ctx, label, case, rep, base, *, retry_sent=(), state_epoch=None, gen_status=False, ack_for=None):
    """Toma de epoch armada y rodando al cerrar su ventana de observacion: armado, observadores y
    reintentos en vuelo si procede. Su `take_arm` no esta en done (T1: done exige la transicion
    terminal); el trabajo se cierra como `stopped` al agotar la observacion, sin terminal de toma."""
    prefix = ctx["prefix"]
    tid = prefix + label
    mk = _Mk(base, tid)
    ep = b.epoch if state_epoch is None else state_epoch
    _emit_take_meta(b, tid, "S3c", case, rep, contemp_yaw_ref_deg=10.0, allow_dmg_pre_b=1, h_start_ms=base)
    arm = mk.arm(base + 100.0)
    srv = mk.directors(base + 150.0, base + 2000.0, step=500.0, allow=0)
    cli = [mk.state_recv(base + 120.0, "rodando", "rpc", epoch=ep)]
    for n, off in enumerate(retry_sent):
        cli.append(mk.C(base + off, "rpc_stop_sent", tid, aux_n=n))
    b.emit_take_jobs(tid, arm, srv, cli, arm_extra_s={"stop_inject": "none"}, arm_state="stopped")
    return tid, mk


def _emit_s3c(b, ctx):
    prefix = ctx["prefix"]
    mut = ctx["mutant"]
    b.clock(399000.0)
    _key_take(b, ctx, "dreq", "drop_first_req", 1, 400000.0, flow=((0, 1), (1,), (1,)), inject="drop_first_req", ping=True)
    _key_take(b, ctx, "dack", "drop_first_ack", 2, 410000.0, flow=((0, 1), (0, 1), (1,)), inject="drop_first_ack")
    _tid_sim, _s_sim, _c_sim = _key_take(b, ctx, "sim", "simul_key_and_web", 3, 420000.0, flow=((0,), (0,), (0,)), inject="none")
    _emit_stim(b, _tid_sim, "S3c", "simul_key_and_web", "web_stop", 420000.0 + 1520.0)
    _term_sim = [r for r in _s_sim if r["row_kind"] == "take_terminal"][0]
    # Carrera cruda: la orden entra antes de la transicion y se procesa despues de ella, sin efectos.
    b.emit_op("server", "take_stop", args_str={"take_id": prefix + "sim", "origin": "web"},
              read_str={"take_state": "parada", "take_origin": "juego"},
              read_num={"transitions_n": 1, "restorations_n": 1, "allow_dmg_post_b": 1, "pending_cues_n": 0,
                        "exp_emote_req_id_n": 0, "future_cues_fired_n": 0},
              deliver_at=420000.0 + 1520.0, frame=int(_term_sim["v1"]))

    # GO retenido liberado tras pulsar la tecla
    base = 425000.0
    tid = prefix + "hgo"
    mk = _Mk(base, tid)
    _emit_take_meta(b, tid, "S3c", "held_go_after_key", 4, contemp_yaw_ref_deg=10.0)
    cli = [mk.fs(base + 100.0 + 90.0 * i) for i in range(4)]
    cli.append(mk.C(base + 450.0, "key_edge", "press_accepted", aux_n=1))
    cli.append(mk.C(base + 500.0, "go_recv", "rpc_go", aux_n=_sf(base + 100.0)))
    for i in range(4):
        cli.append(mk.fs(base + 500.0 + 90.0 * i))
    cli.append(mk.C(base + 900.0, "go_deliver", "delivered", aux_n=_sf(base + 100.0)))
    for i in range(5):
        cli.append(mk.fs(base + 910.0 + 90.0 * i, active=1 if mut == "go_tardio_reactiva_cam" else 0))
    _next_seq()  # rodando no observado de hgo, sin terminal (T6)
    b.emit_take_jobs(tid, mk.arm(base + 100.0), [], cli, skip_srv=True)
    b.clock(base + 1500.0)
    b.emit_op("client", "take_cam_prep", args_str={"op": "release_held_go"}, read_num={"late_go_ignored_n": 1})

    # NOTIFY viejo de A entregado con B rodando
    base = 430000.0
    tid_a = prefix + "sta"
    mk = _Mk(base, tid_a)
    _emit_take_meta(b, tid_a, "S3c", "stale_notify_take_a", 5)
    _next_seq(); _next_seq()  # rodando y terminal no observados de sta (T6)
    b.emit_take_jobs(tid_a, mk.arm(base + 100.0), mk.terminal(base + 600.0, "parada:web", dtsum=600.0), [], skip_cli=True)
    base_b = 435000.0
    arm_r, srv_r, cli_r, stim_r, meta_r = _build_positive_take_rows(
        ctx["fixture"], prefix + "stb", "S3c", 6, base_b, mode="rpc", origin="web", epoch=b.epoch, stim_offset=2500.0, post_steps=4)
    meta_r["case_id"] = "stale_notify_take_b"
    b.scenario_rows.append(meta_r)
    b.emit_take_jobs(prefix + "stb", arm_r, srv_r, cli_r)
    b.emit_op("client", "take_cam_prep", args_str={"op": "deliver_stale_msg", "take_id": tid_a},
              read_num={"sandbox_cam_active_b": 1, "stale_msg_ignored_n": 4}, deliver_at=base_b + 900.0)
    _cli_status_op(b, prefix + "stb", epoch=b.epoch, seq=meta_r["seq_rod"])

    # ack2 (acuse retenido) y new
    base_a2 = 440000.0
    tid_a2, _s, _c = _key_take(b, ctx, "ack2", "ack2", 7, base_a2, flow=((0,), (0,), ()), inject="hold_all_ack",
                               arm_n={"post_stop_watch_ms": 0}, stim_offset=1500.0)
    base_new = 445000.0
    arm_r, srv_r, cli_r, stim_r, meta_r = _build_positive_take_rows(
        ctx["fixture"], prefix + "new", "S3c", 8, base_new, mode="rpc", origin="web", epoch=b.epoch, stim_offset=2500.0, post_steps=4)
    meta_r["case_id"] = "new"
    cli_r.append(_make_cli_row(_cf(base_new + 800.0), base_new + 800.0, 800.0, 700.0, "ack_recv", "late_ack_from_ack2",
                               ack_req_epoch_n=b.epoch, ack_req_take_id=prefix + "ack2", ack_req_state="parada",
                               ack_req_origin="juego", ack_resp_class="first_terminal", ack_cur_epoch_n=b.epoch,
                               ack_cur_take_id=prefix + "new", ack_cur_state="rodando", ack_cur_origin="rpc", aux_n=meta_r["seq_rod"]))
    b.scenario_rows.append(meta_r)
    b.emit_take_jobs(prefix + "new", arm_r, srv_r, cli_r)
    b.clock(base_new + 900.0)
    b.emit_op("server", "take_scene_prep", args_str={"op": "release_held_ack", "take_id": prefix + "ack2"},
              read_num={"held_acks_n": 0, "ack_sent_n": 1})
    _cli_status_op(b, prefix + "new", epoch=b.epoch, seq=meta_r["seq_rod"])

    # reinicio de epoch logico con reintento en vuelo y el MISMO take_id completo en el epoch nuevo
    base = 450000.0
    tid_e, _mk1 = _plain_take(b, ctx, "edup", "epoch_dup_1", 9, base, retry_sent=(1005.0, 1255.0))
    b.clock(base + 2200.0)
    b.emit_op("server", "take_scene_prep", args_str={"op": "restart_epoch"}, read_num={"srv_epoch": b.epoch + 1})
    b.epoch += 1
    base2 = 455000.0
    _plain_take(b, ctx, "edup", "epoch_dup_2", 10, base2)
    b.clock(base2 + 1000.0)
    _srv_status_op(b, tid_e, epoch=b.epoch, transitions=0)

    # hombre muerto, tecla antes y tecla despues de vencer el lease
    _emit_cut_case(b, ctx, "cut_nokey", "cutnk", 11, 460000.0, "nokey")
    _emit_cut_case(b, ctx, "cut_before", "cutbf", 12, 470000.0, "before")
    _emit_cut_case(b, ctx, "cut_after", "cutaf", 13, 480000.0, "after")

    # S3d: reinicio real del proceso servidor, mismo take_id completo en el epoch nuevo
    base = 490000.0
    tid_p, _mk2 = _plain_take(b, ctx, "pdup", "procdup_1", 14, base, retry_sent=(1005.0, 1255.0))
    b.clock(base + 2200.0)
    b.emit_hello("server", "srv-inst-2")
    b.epoch += 1
    base2 = 495000.0
    _plain_take(b, ctx, "pdup", "procdup_2", 15, base2)
    b.clock(base2 + 1000.0)
    _srv_status_op(b, tid_p, epoch=b.epoch, transitions=0)
_CORE_CACHE: dict = {}


def _scan_reconnect(bridge_rows, peer, after_t):
    for r in bridge_rows:
        if r.get("peer") == peer and r.get("ev") in ("poll", "keepalive") and r.get("http", 200) == 200 and r["t_ms"] > after_t:
            return r["t_ms"], r["tick_s"] * 1000.0
    return None, None


_SANA_THETA = {("server", "srv-inst-1"): 3000.0, ("server", "srv-inst-2"): 12000.0,
               ("client", "cli-inst-1"): 7000.0, ("client", "cli-inst-2"): 15000.0}


def _apply_sana_thetas(bridge, scen):
    """Theta distinto por peer y por proceso en la sana: desplaza coherentemente cada reloj de
    tick (pings, filas, resultados y escenario) sin tocar `h_ms`/`t_ms` del arnes."""
    ops = {}
    for ev in bridge:
        if ev.get("ev") == "enq":
            ops[ev["op_id"]] = (ev.get("verb"), wire.unpack_payload(ev["args"])["str"], ev.get("peer"), ev.get("inst"))
    # Segmento de proceso por posicion tras cada `hello` de proceso nuevo (recarga de S0b y
    # reinicio de S3d), no por la cadena `inst`, que una perturbacion puede renombrar.
    _hello_idx = {}
    _hello_t = {}
    for _i, ev in enumerate(bridge):
        if ev.get("ev") == "hello" and ev.get("inst") in ("cli-inst-2", "srv-inst-2") and ev.get("peer") not in _hello_idx:
            _hello_idx[ev["peer"]] = _i
            _hello_t[ev["peer"]] = float(ev.get("t_ms", 0.0))

    def theta(peer, inst, idx=None, h=None):
        if idx is not None and peer in _hello_idx:
            seg = ("cli-inst-2" if peer == "client" else "srv-inst-2") if idx >= _hello_idx[peer] \
                else ("cli-inst-1" if peer == "client" else "srv-inst-1")
            return _SANA_THETA.get((peer, seg), 0.0)
        if h is not None and peer in _hello_t:
            seg = ("cli-inst-2" if peer == "client" else "srv-inst-2") if h >= _hello_t[peer] \
                else ("cli-inst-1" if peer == "client" else "srv-inst-1")
            return _SANA_THETA.get((peer, seg), 0.0)
        return _SANA_THETA.get((peer, inst), 0.0)

    for _idx, ev in enumerate(bridge):
        kind, peer = ev.get("ev"), ev.get("peer")
        if kind in ("poll", "keepalive") and isinstance(ev.get("tick_s"), (int, float)) and peer in ("server", "client"):
            ev["tick_s"] = round(float(ev["tick_s"]) + theta(peer, ev.get("inst"), idx=_idx) / 1000.0, 6)
        if kind != "result" or peer not in ("server", "client"):
            continue
        _verb, _args, _p, inst = ops.get(ev.get("op_id"), (None, {}, peer, ev.get("inst")))
        d = theta(peer, inst, idx=_idx)
        res = ev.get("result") or {}
        for k in ("recv_ms", "done_ms"):
            if isinstance(res.get(k), (int, float)):
                res[k] = round(float(res[k]) + d, 3)
        unp = _read_unp(ev)
        if unp is None:
            continue
        verb, args = _verb, _args
        num, job = unp["num"], unp["str"].get("job", "")
        jverb = None
        if verb == "job_read":
            for v in ("take_arm", "take_srv_observe_start", "take_cli_watch_start"):
                if job.startswith(f"job-{v}-"):
                    jverb = v
        if verb == "take_clock_ping":
            for k in ("peer_tick_ms", "dtsum_ms", "last_ok_poll_ms"):
                if k in num:
                    num[k] = float(num[k]) + d
        elif verb == "take_stop":
            for k in ("srv_tick_ms", "dtsum_ms"):
                if k in num:
                    num[k] = float(num[k]) + d
        elif verb in ("take_scene_prep", "take_cam_prep") and args.get("op") == "status":
            for k in ("last_ok_poll_ms", "term_tick_ms", "cli_state_recv_tick_ms"):
                if k in num and float(num[k]) != 0.0:
                    num[k] = float(num[k]) + d
        elif jverb is not None:
            dj = d
            for k in ("end_tick_ms", "onjobend_tick_ms", "released_tick_ms"):
                if k in num and float(num[k]) > 0.0:
                    num[k] = float(num[k]) + dj
            for r in unp["rows"]:
                if jverb in ("take_arm", "take_srv_observe_start"):
                    ds = d
                    r["srv_tick_ms"] = float(r["srv_tick_ms"]) + ds
                    r["dtsum_ms"] = float(r["dtsum_ms"]) + ds
                    rk = r.get("row_kind")
                    if rk in ("arm_ready", "go_sent"):
                        if rk == "go_sent":
                            r["v2"] = float(r["v2"]) + ds
                        if float(r.get("v5", 0.0)) != 0.0:
                            r["v5"] = float(r["v5"]) + ds
                        if float(r.get("v6", 0.0)) != 0.0:
                            # `v6` es un tick del cliente anotado por el servidor: lleva el
                            # theta del proceso cliente vigente (tras S0b, `cli-inst-2`).
                            r["v6"] = float(r["v6"]) + theta("client", "cli-inst-2")
                    elif rk == "dispatch":
                        r["v2"] = float(r["v2"]) + ds
                    elif rk in ("take_terminal", "cleanup_done"):
                        r["v2"] = float(r["v2"]) + ds
                else:
                    dc = d
                    r["cli_tick_ms"] = float(r["cli_tick_ms"]) + dc
                    r["dtsum_ms"] = float(r["dtsum_ms"]) + dc
        else:
            continue
        _repack(ev, unp)
    for r in scen:
        k = r.get("kind")
        if k == "clock_pair":
            r["peer_tick_ms"] = float(r["peer_tick_ms"]) + theta(r.get("peer"), r.get("inst"), h=float(r.get("h_send_ms", 0.0)))
        elif k == "cut_window":
            d = theta(r.get("peer"), "cli-inst-2" if r.get("peer") == "client" else "srv-inst-1")
            for f in ("last_ok_poll_tick_ms", "reconnect_poll_tick_ms"):
                if r.get(f) is not None:
                    r[f] = float(r[f]) + d
        elif k == "key_rejection":
            r["srv_tick_ms"] = float(r["srv_tick_ms"]) + theta("server", "srv-inst-1")
            r["cli_tick_ms"] = float(r["cli_tick_ms"]) + theta("client", "cli-inst-2")


def _build_core(mutant, op_nonce, s1_delays, no_reset_b6):
    key = (mutant, op_nonce, tuple(s1_delays), bool(no_reset_b6))
    if key in _CORE_CACHE:
        return _CORE_CACHE[key]
    root = f03_common.REPO_ROOT
    harness = gate_core.git_harness(repo_root=root)
    git_head = harness["git_head"]
    probe_stamp = f03_common.compute_probe_stamp_at_commit(git_head, repo_root=root)
    fixture_path = QA_DIR / "fixtures" / "s_toma_fixture.json"
    fixture = gate_core.read_json(fixture_path)
    fixture_sha = hashlib.sha256(fixture_path.read_bytes()).hexdigest()

    _SEQ["n"] = 0
    b = _SyntheticTraceBuilder(fixture, git_head, probe_stamp, op_nonce=op_nonce)
    ctx = {"fixture": fixture, "prefix": "1a2b3c4d-", "mutant": mutant, "s1_delays": tuple(s1_delays),
           "no_reset_b6": bool(no_reset_b6)}
    _emit_s0(b, ctx)
    _emit_main_series(b, ctx)
    _emit_s3a(b, ctx)
    _emit_s3b(b, ctx)
    _emit_s3c(b, ctx)
    b.finalize_bridge(b.cuts)
    for row, (peer, _s, end) in zip(b.cut_rows, b.cuts):
        h, tick = _scan_reconnect(b.bridge_rows, peer, end)
        row["reconnect_poll_h_ms"] = h
        row["reconnect_poll_tick_ms"] = tick

    manifest = {
        "argv": ["m1_gate.py", "spike", "S-toma", "--both", "--build", "offline"],
        "both": True, "build": "offline", "ended_utc": "2026-11-15T08:00:10Z", "faults": [mutant] if mutant else [],
        "harness": harness, "id": "S-toma",
        "identity": {
            "build": "offline", "git_dirty": harness.get("git_dirty"), "git_head": git_head,
            "params": {
                "adapter_ver_expected": ADAPTER_VER, "fixture_sha256": fixture_sha,
                "hold_ms": gate_core.DEFAULT_HOLD_MS, "lease_ms": gate_core.DEFAULT_LEASE_MS,
                "probe_budget_log_poll_ms": f03_common.PROBE_BUDGET_LOG_POLL_MS,
                "probe_budget_retry_ms": f03_common.PROBE_BUDGET_RETRY_MS,
                "retry_ms": gate_core.DEFAULT_RETRY_MS, "seed": gate_core.DEFAULT_SEED, "ttl_ms": gate_core.DEFAULT_TTL_MS,
                "wire_cap": int(wire.WIRE_CAP),
            },
            "pbo_sha256": None, "peer_builds": {"client": "offline", "server": "offline"}, "probe_stamp": probe_stamp,
        },
        "kind": "spike",
        "params": {
            "hold_ms": gate_core.DEFAULT_HOLD_MS, "lease_ms": gate_core.DEFAULT_LEASE_MS, "port": 51234,
            "retry_ms": gate_core.DEFAULT_RETRY_MS, "run_id": "1a2b3c4d", "seed": gate_core.DEFAULT_SEED,
            "ttl_ms": gate_core.DEFAULT_TTL_MS,
        },
        "schema": gate_core.SCHEMA_MANIFEST, "started_utc": "2026-11-15T08:00:00Z",
    }
    core = {"manifest": manifest, "bridge": b.bridge_rows, "scenario": b.scenario_rows, "op_map": b.op_map}
    _CORE_CACHE[key] = core
    return core


def build_healthy_part(
    part_dir: Path,
    *,
    mutant: str | None = None,
    post_mutate=None,
    op_nonce: str = "a1b2c3d4e5f60718",
    s1_delays=(0.0, 0.0, 0.0),
    no_reset_b6: bool = False,
) -> Path:
    """Escribe una carpeta de parte sintetica sana (o con la inyeccion de uno de los 11 mutantes)."""
    pdir = Path(part_dir)
    samples_dir = pdir / "samples"
    samples_dir.mkdir(parents=True, exist_ok=True)
    core = copy.deepcopy(_build_core(mutant, op_nonce, s1_delays, no_reset_b6))
    manifest, bridge_rows, scenario_rows = core["manifest"], core["bridge"], core["scenario"]
    if callable(post_mutate):
        post_mutate(manifest, bridge_rows, scenario_rows)
    # Theta distinto por peer y por proceso, aplicado sobre la evidencia ya perturbada para
    # que filas constructoras y filas de test compartan el mismo desplazamiento coherente.
    _apply_sana_thetas(bridge_rows, scenario_rows)

    gate_core.write_json(pdir / "manifest.json", manifest)
    gate_core.write_json(pdir / "part.json", {"op_map": core["op_map"], "op_nonce": op_nonce, "part": pdir.name, "spike_id": "S-toma"})
    if mutant:
        gate_core.write_json(
            pdir / "injection.json",
            {"applied": True, "kind": "synthetic_fault", "mutant": mutant, "observable_effect": {"fault_injected": mutant},
             "target": "both", "when_h_ms": 100.0},
        )
    with (samples_dir / "bridge.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for r in bridge_rows:
            fh.write(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n")
    with (samples_dir / "scenario.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for r in scenario_rows:
            fh.write(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n")
    return pdir


# --- utilidades para perturbar la evidencia (siempre sobre copias en memoria) ---
def _read_unp(ev):
    read = (ev.get("result") or {}).get("read") or {}
    if not all(k in read for k in wire.PAYLOAD_KEYS):
        return None
    return wire.unpack_payload(read)


def _repack(ev, unp):
    rep = wire.pack_payload(unp["str"], unp["num"], unp["ncol"], unp["scol"], unp["rows"])
    rep["has"] = ["payload"]
    ev["result"]["read"] = rep


def edit_job_rows(bridge_rows, job_prefix, fn):
    """Aplica `fn(rows) -> rows|None` a las filas de cada pagina `job_read` de los trabajos cuyo id empieza por `job_prefix`."""
    n = 0
    for ev in bridge_rows:
        if ev.get("ev") != "result":
            continue
        unp = _read_unp(ev)
        if unp is None or not unp["str"].get("job", "").startswith(job_prefix) or "reason" not in unp["str"]:
            continue
        out = fn(unp["rows"])
        if out is not None:
            unp["rows"] = out
        _repack(ev, unp)
        n += 1
    return n


def edit_ops(bridge_rows, verb, args_pred, fn):
    """Aplica `fn(unp)` al `read` de cada orden de `verb` cuyo `args` cumple `args_pred(args_str_dict)`."""
    args_by_op = {}
    for ev in bridge_rows:
        if ev.get("ev") == "enq" and ev.get("verb") == verb:
            a = wire.unpack_payload(ev["args"])
            args_by_op[ev["op_id"]] = a["str"]
    n = 0
    for ev in bridge_rows:
        if ev.get("ev") != "result" or ev.get("op_id") not in args_by_op:
            continue
        if not args_pred(args_by_op[ev["op_id"]]):
            continue
        unp = _read_unp(ev)
        if unp is None:
            continue
        fn(unp)
        _repack(ev, unp)
        n += 1
    return n


def _row_of(rows, **match):
    return [r for r in rows if all(r.get(k) == v for k, v in match.items())]


def _verdict_checks(verdict):
    # N20: TOM-07 ya no viaja en `checks` (solo los seis decisorios); el
    # helper lo expone desde el diagnostico de `metrics` para las aserciones.
    out = {c["id"]: c for c in verdict["checks"]}
    _t7 = (verdict.get("metrics") or {}).get("tom07")
    if isinstance(_t7, dict) and "TOM-07" not in out:
        out["TOM-07"] = _t7
    return out


def _assert_not_pass(case, verdict, check_id=None, reason_part=None):
    case.assertIn(verdict["exit_code"], (1, 2), verdict)
    case.assertNotEqual(verdict["verdict"], "PASA")
    if check_id is not None:
        chk = _verdict_checks(verdict).get(check_id)
        case.assertIsNotNone(chk, verdict)
        case.assertNotEqual(chk["status"], "pass", verdict)
        if reason_part is not None:
            case.assertIn(reason_part, chk["reason"], verdict)
    elif reason_part is not None:
        case.assertTrue(any(reason_part in r for r in verdict["reasons"]), verdict)


def _job_pages(bridge_rows, job_prefix):
    out = []
    for ev in bridge_rows:
        if ev.get("ev") != "result":
            continue
        unp = _read_unp(ev)
        if unp is None or "reason" not in unp["str"] or not unp["str"].get("job", "").startswith(job_prefix):
            continue
        out.append((ev, unp))
    return out


def edit_job(bridge_rows, job_prefix, fn):
    """`fn(todas_las_filas) -> filas nuevas` sobre todas las filas del trabajo, reparticion en las paginas existentes."""
    pages = _job_pages(bridge_rows, job_prefix)
    assert pages, f"sin trabajo {job_prefix}"
    allrows = [r for _ev, unp in pages for r in unp["rows"]]
    new = fn(allrows)
    for i, (ev, unp) in enumerate(pages):
        unp["rows"] = new[4 * i: 4 * i + 4] if i < len(pages) - 1 else new[4 * i:]
        unp["num"]["rows_total_n"] = len(new)
        unp["num"]["pages_n"] = len(pages)
        _repack(ev, unp)


def job_id_of(bridge_rows, verb, take_id, nth=0):
    """Id del n-esimo trabajo `verb` cuyo `take_id` es `take_id` (de la orden cruda de arranque)."""
    found = []
    args_by_op = {}
    for ev in bridge_rows:
        if ev.get("ev") == "enq" and ev.get("verb") == verb:
            args_by_op[ev["op_id"]] = wire.unpack_payload(ev["args"])["str"]
    for ev in bridge_rows:
        if ev.get("ev") == "result" and ev.get("op_id") in args_by_op:
            if args_by_op[ev["op_id"]].get("take_id") == take_id:
                unp = _read_unp(ev)
                found.append(unp["str"]["job"])
    return found[nth]


def drop_ops(bridge_rows, pred):
    """Quita del puente todas las filas de las ordenes cuyo (verb, args_str) cumple `pred`."""
    meta = {}
    for ev in bridge_rows:
        if ev.get("ev") == "enq":
            meta[ev["op_id"]] = (ev["verb"], wire.unpack_payload(ev["args"])["str"])
    kill = {oid for oid, (v, a) in meta.items() if pred(v, a)}
    bridge_rows[:] = [r for r in bridge_rows if r.get("op_id") not in kill]
    return len(kill)


def _tid(label):
    return "1a2b3c4d-" + label


def _healthy_verdict(**kw):
    with tempfile.TemporaryDirectory() as tmp:
        pdir = build_healthy_part(Path(tmp) / "run", **kw)
        return _evaluate(pdir)


def _eval_with(post_mutate, *, sources=None, **kw):
    with tempfile.TemporaryDirectory() as tmp:
        pdir = build_healthy_part(Path(tmp) / "run", post_mutate=post_mutate, **kw)
        return _evaluate(pdir, **({"sources": sources} if sources is not None else {}))


class TestSTomaOracleOffline(unittest.TestCase):
    """Suite de pruebas offline del oráculo de S-toma."""

    def assertNonPass(self, verdict, check_id=None, reason_part=None):
        _assert_not_pass(self, verdict, check_id, reason_part)

    def assertInformativeNonPass(self, verdict, check_id, reason_part=None):
        """N10 (brief:467, :474): el check se sigue calculando y queda no-pass,
        pero ya no decide el veredicto ni aparece en sus motivos."""
        chk = _verdict_checks(verdict).get(check_id)
        self.assertIsNotNone(chk, verdict)
        self.assertNotEqual(chk["status"], "pass", verdict)
        if reason_part is not None:
            self.assertIn(reason_part, chk["reason"], verdict)
            self.assertFalse(any(reason_part in r for r in verdict["reasons"]), verdict)

    def test_check_12_blind_evaluators_on_s_toma_eval(self):
        self.assertEqual(test_probe_static.check_12_blind_evaluators(QA_DIR), [])

    def test_healthy_part_passes_all_7_checks(self):
        # N20: pasan los seis checks decisorios y el diagnostico TOM-07.
        verdict = _healthy_verdict()
        self.assertEqual(verdict["exit_code"], 0, verdict)
        self.assertEqual(verdict["verdict"], "PASA")
        self.assertEqual(len(verdict["checks"]), 6, verdict)
        self.assertNotIn("TOM-07", {c["id"] for c in verdict["checks"]}, verdict)
        checks_by_id = _verdict_checks(verdict)
        for cid in s_toma_eval.CHECK_IDS:
            self.assertEqual(checks_by_id.get(cid, {}).get("status"), "pass", f"{cid} no dio pass: {verdict}")
        self.assertEqual(verdict["metrics"]["channel"], "rpc")

    def test_healthy_evidence_contains_the_raw_observations_sol_found_missing(self):
        """La sana trae lo que produciria una implementacion honesta (BLOQ 1, 4, 5, 6, 11): no solo etiquetas."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = build_healthy_part(Path(tmp) / "run")
            br = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            ops, jobs, _h, _p = s_toma_eval._reconstruct_ops_and_jobs(br)
            verbs = [(o["verb"], o["args_s"].get("op")) for o in ops]
            self.assertGreaterEqual(sum(1 for v, _o in verbs if v == "take_clock_ping"), 100)
            self.assertGreaterEqual(sum(1 for v, o in verbs if (v, o) == ("take_scene_prep", "reset")), 6)
            self.assertIn(("take_scene_prep", "restart_epoch"), verbs)
            self.assertTrue(any(j["take_id"] == _tid("edup") and j["gen"] == 2 for j in jobs.values()))
            self.assertTrue(any(j["take_id"] == _tid("pdup") and j["gen"] > 2 for j in jobs.values()))
            self.assertTrue(all(o["dup_raw"] is False for o in ops))
            keep = [r for r in br if r.get("ev") == "keepalive"]
            self.assertTrue(keep)
            tl = s_toma_eval._bridge_timeline(br)
            self.assertGreaterEqual(len(tl["cuts"]), 10)

    def test_tom_01_fallback_to_common_time_when_rpc_delivery_jitter_gt_100ms(self):
        """T9/BLOQ 6: el retraso de entrega se representa con la cola de entrega del cliente (relojes crudos intactos)."""
        verdict = _healthy_verdict(s1_delays=(0.0, 130.0, 0.0))
        self.assertEqual(verdict["exit_code"], 0, verdict)
        tom01 = _verdict_checks(verdict)["TOM-01"]
        self.assertEqual(tom01["observed"]["active_mode"], "common_time")
        self.assertEqual(verdict["metrics"]["channel"], "common_time")

    def test_t9_selected_channel_is_the_only_one_consumed_by_tom_02_04_05(self):
        def break_rpc_series(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r3')}",
                     lambda rows: [dict(r, v3=1.0) if (r["row_kind"] == "director_sample" and r["state_or_origin"] == "rodando") else r
                                   for r in rows])
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s2-r2')}",
                     lambda rows: [r for r in rows if r["row_kind"] != "take_terminal"])

                # canal rpc seleccionado: romper la serie common_time no afecta a TOM-02/04/05, romper rpc si.
        def break_ct_series(_m, bridge, _s):
            for label in ("s1c-r1", "s2c-r1"):
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(label)}",
                         lambda rows: [r for r in rows if r["row_kind"] != "take_terminal"])

        v_ct_broken = _eval_with(break_ct_series)
        # La ejecucion de la replica se acredita en TOM-01 (Sol 4/T9): sin terminal no hay PASA,
        # pero TOM-02/04/05 siguen consumiendo solo el canal seleccionado (rpc).
        _st_ct = {c["id"]: c["status"] for c in v_ct_broken["checks"]}
        self.assertNotEqual(_st_ct["TOM-01"], "pass", v_ct_broken)
        for _cid in ("TOM-04", "TOM-05"):
            self.assertEqual(_st_ct[_cid], "pass", (_cid, v_ct_broken))
        # TOM-02 no consume la replica: cae solo porque sin canal certificado no hay serie que la sustituya.
        self.assertIn("no_certified_channel", _verdict_checks(v_ct_broken)["TOM-02"]["detail"], v_ct_broken)
        v_rpc_broken = _eval_with(break_rpc_series)
        self.assertNonPass(v_rpc_broken)
        st = {c["id"]: c["status"] for c in v_rpc_broken["checks"]}
        self.assertNotEqual(st["TOM-02"], "pass", v_rpc_broken)
        # canal common_time seleccionado: romper la serie rpc (S1/S2) no afecta; romper S1c/S2c si.
        v2 = _eval_with(break_rpc_series, s1_delays=(0.0, 130.0, 0.0))
        self.assertEqual(v2["metrics"]["channel"], "common_time", v2)
        st2 = {c["id"]: c["status"] for c in v2["checks"]}
        for cid in ("TOM-02", "TOM-04", "TOM-05"):
            self.assertEqual(st2[cid], "pass", (cid, v2))
        v3 = _eval_with(break_ct_series, s1_delays=(0.0, 130.0, 0.0))
        st3 = {c["id"]: c["status"] for c in v3["checks"]}
        self.assertNotEqual(st3["TOM-02"], "pass", v3)

    def test_invariance_under_coherent_op_id_renaming_without_part_or_injection_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = build_healthy_part(Path(tmp) / "run")
            v_orig = _evaluate(pdir)
            (pdir / "part.json").unlink(missing_ok=True)
            (pdir / "injection.json").unlink(missing_ok=True)
            b_path = pdir / "samples" / "bridge.jsonl"
            rows = f03_common.read_jsonl(b_path)
            rename_map = {}
            for ev in rows:
                oid = ev.get("op_id")
                if isinstance(oid, str) and oid not in rename_map:
                    rename_map[oid] = f"renamed-opaque-{len(rename_map) + 1:05d}"
            for ev in rows:
                if isinstance(ev.get("op_id"), str):
                    ev["op_id"] = rename_map[ev["op_id"]]
                if isinstance(ev.get("op_ids"), list):
                    ev["op_ids"] = [rename_map.get(x, x) for x in ev["op_ids"]]
                if isinstance(ev.get("result"), dict) and isinstance(ev["result"].get("op_id"), str):
                    ev["result"]["op_id"] = rename_map[ev["result"]["op_id"]]
            with b_path.open("w", encoding="utf-8", newline="\n") as fh:
                for r in rows:
                    fh.write(json.dumps(r, sort_keys=True, ensure_ascii=False) + "\n")
            v_renamed = _evaluate(pdir)
            self.assertEqual(v_orig["exit_code"], v_renamed["exit_code"])
            self.assertEqual(v_orig["checks"], v_renamed["checks"])

    def test_invariance_under_24_char_qa_fault_in_poll_body_len(self):
        order_healthy = {
            "args": wire.pack_payload(scalars_str={"op": "verify", "qa_fault": wire.format_qa_fault(None)}),
            "inst": "srv-1", "issued_ms": 100.0, "op_id": "op-1", "ttl_ms": 5000, "verb": "take_scene_prep",
        }
        order_mutant = {
            "args": wire.pack_payload(scalars_str={"op": "verify", "qa_fault": wire.format_qa_fault("take_director_mortal")}),
            "inst": "srv-1", "issued_ms": 100.0, "op_id": "op-1", "ttl_ms": 5000, "verb": "take_scene_prep",
        }
        self.assertEqual(len(wire.poll_wire_bytes(order_healthy)), len(wire.poll_wire_bytes(order_mutant)))

    def test_invariance_when_wire_cap_changed_in_memory_uses_manifest_identity_params(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = build_healthy_part(Path(tmp) / "run")
            orig_cap = wire.WIRE_CAP
            try:
                wire.WIRE_CAP = 500
                verdict = _evaluate(pdir)
                self.assertEqual(verdict["exit_code"], 0, verdict)
                self.assertEqual(verdict["metrics"]["wire_cap"], orig_cap)
            finally:
                wire.WIRE_CAP = orig_cap

    def test_worst_case_job_read_page_wire_bytes_under_wire_cap(self):
        worst_rows = [
            _make_cli_row(
                999999, 999999.999, 999999.999, 999999.999, "ack_recv", "repeat_terminal_detail_str",
                sandbox_cam_active_b=1, hud_hidden_b=1, quickbar_hide_flag_b=1, quickbar_widget_visible_b=0,
                cam_x_m=15360.1234, cam_y_m=512.5678, cam_z_m=15360.9876, cam_yaw_deg=-179.9876, cam_pitch_deg=-89.1234,
                cam_fov_deg=1.2345, ack_req_epoch_n=99, ack_cur_epoch_n=99, aux_n=99999,
                ack_req_take_id="1a2b3c4d-worst-case-01", ack_req_state="parada", ack_req_origin="hombre_muerto",
                ack_resp_class="repeat_terminal", ack_cur_take_id="1a2b3c4d-worst-case-02", ack_cur_state="rodando",
                ack_cur_origin="common_time",
            )
            for _ in range(4)
        ]
        packed = wire.pack_payload(
            scalars_str={"adapter_ver": ADAPTER_VER, "job": "job-take_cli_watch-9999", "reason": "", "state": "done"},
            scalars_num={"end_tick_ms": 999999.999, "onjobend_tick_ms": 999999.999, "page_n": 99, "pages_n": 100,
                         "released_tick_ms": 999999.999, "rows_total_n": 400},
            num_cols=CLI_NCOL, str_cols=CLI_SCOL, row_dicts=worst_rows,
        )
        packed["has"] = ["payload"]
        res_obj = {
            "done_ms": 999999.999, "dup": False, "frame_done": 999999, "frame_recv": 999998,
            "op_id": "a1b2c3d4e5f60718-9999", "read": packed, "reason": "", "recv_ms": 999999.0, "status": "done",
        }
        self.assertLess(len(wire.result_wire_bytes(res_obj)), wire.WIRE_CAP)

    def test_reference_camera_curve_is_independent_of_the_evaluator_function(self):
        """BLOQ 17: la curva de la sintetica sale de una formulacion distinta y coincide con la del evaluador."""
        fixture = gate_core.read_json(QA_DIR / "fixtures" / "s_toma_fixture.json")
        kfs = fixture["camera_path"]["keyframes"]
        for t in [0.0, 1.0, 250.0, 999.0, 1000.0, 1050.0, 1500.0, 2000.0, 2999.0, 3000.0, 3017.5, 3900.0, 4500.0, 5000.0]:
            ref = _ref_camera_position(kfs, t)
            ev = s_toma_eval.eval_catmull_rom_path(kfs, t)[0]
            for c in range(3):
                self.assertAlmostEqual(ref[c], ev[c], places=9, msg=f"t={t}")
        import inspect
        self.assertNotIn("eval_catmull_rom_path", inspect.getsource(_build_positive_take_rows))

    def test_neg_sol15_latency_decided_by_upper_bound_not_lower_bound(self):
        v = s_toma_eval._latency_verdict
        self.assertEqual(v("x", -11.0, 22.0)[0], "pass")
        self.assertEqual(v("x", 0.0, 500.0)[0], "pass")
        self.assertEqual(v("x", -5.0, 1500.0)[0], "missing")
        self.assertEqual(v("x", 1000.0, 1200.0)[0], "fail")
        self.assertEqual(v("x", -30.0, -10.0)[0], "fail")
        # la sana contiene intervalos honestos con cota inferior <= 0 y pasa
        with tempfile.TemporaryDirectory() as tmp:
            pdir = build_healthy_part(Path(tmp) / "run")
            br = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            sc = f03_common.read_jsonl(pdir / "samples" / "scenario.jsonl")
            ops, jobs, _h, _p = s_toma_eval._reconstruct_ops_and_jobs(br)
            bundle = s_toma_eval._collect_take_bundles(ops, jobs, sc, s_toma_eval._bridge_timeline(br))
            key = s_toma_eval._stage_keys(bundle, "S1")[0]
            ts = s_toma_eval._get_take_slice(key, bundle)
            srv_cal, cli_cal, err = s_toma_eval._calibrate_take(bundle, ts, "S1", 1)
            self.assertIsNone(err)
            stop = [r for r in ts["arm_rows"] if r["row_kind"] == "stop_obs"][0]
            prior = max(r["srv_tick_ms"] for r in ts["arm_rows"] + ts["srv_rows"]
                        if r["srv_frame"] < stop["srv_frame"] and r["srv_tick_ms"] > 0)
            t0 = [s for s in ts["stimuli"] if s["stim_type"] == "web_stop"][0]["h_ms"]
            lo, hi = s_toma_eval._project_interval(prior, stop["srv_tick_ms"], srv_cal)
            self.assertLessEqual(lo - t0, 0.0)
            self.assertLess(hi - t0, 1000.0)
        verdict = _healthy_verdict()
        self.assertEqual(_verdict_checks(verdict)["TOM-02"]["status"], "pass")

    def test_neg_sol14_act_observe_uses_s3_contract_without_invented_snapshot_op(self):
        """BLOQ 14: act_observe lleva los argumentos numericos de S3; `op="snapshot"` ni se exige ni se inventa."""
        with tempfile.TemporaryDirectory() as tmp:
            pdir = build_healthy_part(Path(tmp) / "run")
            br = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            acts = [e for e in br if e.get("ev") == "enq" and e.get("verb") == "act_observe"]
            self.assertTrue(acts)
            for e in acts:
                a = wire.unpack_payload(e["args"])
                self.assertEqual(sorted(a["num"]), ["center_x_m", "center_z_m", "radius_m"])
                self.assertNotIn("op", a["str"])
        self.assertEqual(_healthy_verdict()["exit_code"], 0)

        def with_stray_op(_m, bridge, _s):
            for ev in bridge:
                if ev.get("ev") in ("enq", "deliver") and ev.get("verb") == "act_observe":
                    ev["args"] = wire.pack_payload(scalars_str={"op": "other"}, scalars_num=wire.unpack_payload(ev["args"])["num"])

        self.assertEqual(_eval_with(with_stray_op)["exit_code"], 0)

    # ---------------------------------------------------------------- BLOQ 1, 2
    def test_neg_sol01_retry_latency_comes_from_raw_correlated_readings(self):
        """BLOQ 1: retrasar 2500 ms el terminal del reintento ya no da siete verdes."""
        def delay_terminal(_m, bridge, _s):
            def fn(rows):
                out = []
                for r in rows:
                    if r["row_kind"] in ("take_terminal", "cleanup_done"):
                        r = dict(r, srv_tick_ms=r["srv_tick_ms"] + 2500.0, srv_frame=r["srv_frame"] + 50, v1=r["v1"] + 50,
                                 v2=r["v2"] + 2500.0)
                        if r["row_kind"] == "take_terminal":
                            r["v5"] = r["v1"]
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('dreq')}", fn)

        verdict = _eval_with(delay_terminal)
        self.assertInformativeNonPass(verdict, "TOM-07", "drop_first_req_retry_srv_stop_latency")

    def test_neg_sol01_labels_without_raw_jobs_or_rows_do_not_certify_epoch_dup_nor_procdup(self):
        for label in ("edup", "pdup"):
            def drop(_m, bridge, _s, _l=label):
                drop_ops(bridge, lambda v, a: v in ("take_arm", "take_srv_observe_start", "take_cli_watch_start")
                         and a.get("take_id") == _tid(_l))

            verdict = _eval_with(drop)
            self.assertInformativeNonPass(verdict, "TOM-07")

    def test_neg_sol01_contamination_and_restart_are_computed_from_raw_rows_not_labels(self):
        def contaminate(_m, bridge, scen):
            jid = job_id_of(bridge, "take_cli_watch_start", _tid("edup"), nth=1)
            edit_job(bridge, jid, lambda rows: rows + [_make_cli_row(9999, 456000.0, 0.0, 0.0, "rpc_stop_sent", _tid("edup"), aux_n=2)])
            for r in scen:  # la etiqueta del runner dice que no hubo contaminacion: no cuenta
                if r.get("kind") == "take_meta" and r.get("case_id") == "epoch_dup_2":
                    r["contaminated_by_old_retry_b"] = 0

        self.assertInformativeNonPass(_eval_with(contaminate), "TOM-07", "contaminated_by_old_retry")

        def new_take_stopped(_m, bridge, _s):
            jid = job_id_of(bridge, "take_srv_observe_start", _tid("edup"), nth=1)
            edit_job(bridge, jid, lambda rows: rows + [_make_srv_row(9133, 456600.0, 0.0, 0.0, "take_terminal", _tid("edup"),
                                                                   "parada:juego", v1=9133, v2=456600.0, v6=1, v7=1)])

        self.assertInformativeNonPass(_eval_with(new_take_stopped), "TOM-07", "new_epoch_take_stopped_by_old_retry")

    def test_neg_sol02_identity_is_epoch_and_take_id_and_the_full_id_is_reused_in_the_new_epoch(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = build_healthy_part(Path(tmp) / "run")
            br = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            sc = f03_common.read_jsonl(pdir / "samples" / "scenario.jsonl")
            ops, jobs, _h, _p = s_toma_eval._reconstruct_ops_and_jobs(br)
            bundle = s_toma_eval._collect_take_bundles(ops, jobs, sc, s_toma_eval._bridge_timeline(br))
            for label in ("edup", "pdup"):
                ks = [k for k in bundle["take_order"] if k[1] == _tid(label)]
                self.assertEqual(len(ks), 2, ks)
                self.assertNotEqual(ks[0][0], ks[1][0])
                t1 = s_toma_eval._get_take_slice(ks[0], bundle)
                t2 = s_toma_eval._get_take_slice(ks[1], bundle)
                self.assertTrue(any(r["row_kind"] == "rpc_stop_sent" for r in t1["cli_rows"]))
                self.assertFalse(any(r["row_kind"] == "rpc_stop_sent" for r in t2["cli_rows"]))
                self.assertNotEqual(t1["arm_job"]["job_id"], t2["arm_job"]["job_id"])
            self.assertEqual(bundle["identity_collisions"], [])
        self.assertEqual(_healthy_verdict()["exit_code"], 0)

        def no_restart(_m, bridge, _s):
            drop_ops(bridge, lambda v, a: v == "take_scene_prep" and a.get("op") == "restart_epoch")

        self.assertInformativeNonPass(_eval_with(no_restart), "TOM-07", "identity_collision")

    # ---------------------------------------------------------------- BLOQ 3
    def test_neg_sol03_ack_of_s2_with_wrong_current_pair_is_rejected(self):
        def wrong_pair(field, value):
            def mut(_m, bridge, _s):
                def fn(rows):
                    return [dict(r, **{field: value}) if r["row_kind"] == "ack_recv" else r for r in rows]
                edit_job(bridge, f"job-take_cli_watch_start-{_tid('s2-r1')}", fn)
            return mut

        for field, value in (("ack_cur_take_id", _tid("other")), ("ack_cur_epoch_n", 999), ("ack_cur_state", "rodando"),
                             ("ack_cur_origin", "web"), ("ack_req_epoch_n", 7), ("aux_n", 99)):
            with self.subTest(field=field):
                self.assertNonPass(_eval_with(wrong_pair(field, value)), "TOM-02")

    def test_neg_sol03_late_ack_of_ack2_requires_both_pairs_and_the_current_snapshot(self):
        for field, value in (("ack_cur_epoch_n", 0), ("ack_req_epoch_n", 0), ("ack_cur_take_id", ""), ("ack_cur_state", ""),
                             ("ack_req_state", "")):
            def mut(_m, bridge, _s, _f=field, _v=value):
                def fn(rows):
                    return [dict(r, **{_f: _v}) if (r["row_kind"] == "ack_recv" and r["ack_req_take_id"] == _tid("ack2")) else r
                            for r in rows]
                edit_job(bridge, f"job-take_cli_watch_start-{_tid('new')}", fn)

            with self.subTest(field=field):
                self.assertInformativeNonPass(_eval_with(mut), "TOM-07")

    def test_neg_sol03_take_state_reconciliation_compares_epoch_origin_director_and_seq(self):
        for field, value in (("ack_cur_epoch_n", 999), ("ack_cur_origin", "web"), ("detail", "dir_other"),
                             ("ack_cur_state", "parada"), ("ack_cur_take_id", _tid("guarda"))):
            def mut(_m, bridge, _s, _f=field, _v=value):
                def fn(rows):
                    return [dict(r, **{_f: _v}, aux_n=1) if r["row_kind"] == "take_state_recv" else r for r in rows]
                edit_job(bridge, f"job-take_cli_watch_start-{_tid('guardb')}", fn)

            with self.subTest(field=field):
                self.assertInformativeNonPass(_eval_with(mut), "TOM-07")

    def test_neg_sol03_each_server_reception_is_credited_with_its_retry_seq(self):
        def drop_rpc(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('guardb')}",
                     lambda rows: [r for r in rows if r["row_kind"] != "key_rpc"])

        self.assertInformativeNonPass(_eval_with(drop_rpc), "TOM-07", "missing_raw_rpc_records")

        def wrong_seq(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('guardc1')}",
                     lambda rows: [dict(r, v2=9.0) if r["row_kind"] == "key_rpc" else r for r in rows])

        self.assertInformativeNonPass(_eval_with(wrong_seq), "TOM-07", "retry_seq")

        def rejected_pair_gets_ack(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('guardc1')}",
                     lambda rows: rows + [_make_cli_row(_cf(270300.0) + 5, 270300.0, 0, 0, "ack_recv", "x", ack_req_epoch_n=1,
                                                       ack_req_take_id=_tid("guardc1"), ack_req_state="parada",
                                                       ack_req_origin="juego", ack_resp_class="first_terminal",
                                                       ack_cur_epoch_n=1, ack_cur_take_id=_tid("guardc1"),
                                                       ack_cur_state="rodando", ack_cur_origin="rpc", aux_n=2)])

        self.assertInformativeNonPass(_eval_with(rejected_pair_gets_ack), "TOM-07", "received_an_ack")

    def test_neg_sol03_one_guardian_per_case_not_one_shared_guardian(self):
        def share(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "key_rejection" and r.get("case_id") == "other_director_c2":
                    r["take_id"] = _tid("guardc1")
                    r["guard_take_id"] = _tid("guardc1")

        self.assertInformativeNonPass(_eval_with(share), "TOM-07", "guardian_not_unique")

    def test_neg_sol03_server_snapshot_and_client_cache_are_compared_field_by_field(self):
        def stale_cache(_m, bridge, _s):
            edit_ops(bridge, "take_cam_prep", lambda a: a.get("op") == "status" and a.get("take_id") == _tid("guardb"),
                     lambda unp: unp["str"].update({"cli_cached_state": "parada"}))

        self.assertInformativeNonPass(_eval_with(stale_cache), "TOM-07", "client_cache_status_differs")

        def wrong_server_origin(_m, bridge, _s):
            edit_ops(bridge, "take_scene_prep", lambda a: a.get("op") == "status" and a.get("take_id") == _tid("guardb"),
                     lambda unp: unp["str"].update({"take_origin": "juego"}))

        self.assertInformativeNonPass(_eval_with(wrong_server_origin), "TOM-07")

    # ---------------------------------------------------------------- BLOQ 4
    def test_neg_sol04_reusing_raw_rows_of_r1_as_r3_is_rejected_even_if_declarations_are_adjusted(self):
        def reuse(_m, bridge, scen):
            for verb in ("take_arm", "take_srv_observe_start", "take_cli_watch_start"):
                src = [r for _e, u in _job_pages(bridge, f"job-{verb}-{_tid('s1-r1')}") for r in u["rows"]]
                edit_job(bridge, f"job-{verb}-{_tid('s1-r3')}", lambda rows, _s=src: copy.deepcopy(_s))
            r1 = [r for r in scen if r.get("kind") == "clock_pair" and r.get("stage") == "S1" and r.get("rep") == 1]
            for r in scen:  # declaraciones temporales ajustadas por el runner
                if r.get("kind") == "clock_pair" and r.get("stage") == "S1" and r.get("rep") == 3:
                    r["h_send_ms"] -= 20000.0
                    r["h_recv_ms"] -= 20000.0
            self.assertTrue(r1)

        self.assertNonPass(_eval_with(reuse))

    def test_neg_sol04_calibration_pairs_must_link_to_raw_take_clock_ping_responses(self):
        def no_pairs(stage, rep):
            def mut(_m, _b, scen):
                scen[:] = [r for r in scen if not (r.get("kind") == "clock_pair" and r["stage"] == stage and r["rep"] == rep
                                                   and r["peer"] == "server")]
            return mut

        self.assertNonPass(_eval_with(no_pairs("S1", 1)), "TOM-01", "insufficient_clock_pings")

        def no_raw_pings(_m, bridge, _s):
            drop_ops(bridge, lambda v, a: v == "take_clock_ping")

        v = _eval_with(no_raw_pings)
        self.assertEqual(v["exit_code"], 2, v)

        def tighter_window(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "clock_pair" and r["stage"] == "S1" and r["rep"] == 1 and r["peer"] == "server":
                    r["h_send_ms"] += 6.0

        self.assertNonPass(_eval_with(tighter_window), "TOM-01", "outside_raw_ping_interval")

        def other_instance(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "clock_pair" and r["stage"] == "S1" and r["rep"] == 1 and r["peer"] == "client":
                    r["inst"] = "cli-inst-999"

        self.assertNonPass(_eval_with(other_instance), "TOM-01", "inst")

        def invented_tick(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "clock_pair" and r["stage"] == "S1" and r["rep"] == 2 and r["phase"] == "pre":
                    r["peer_tick_ms"] += 0.5

        self.assertNonPass(_eval_with(invented_tick), "TOM-01", "without_raw_ping")

    def test_neg_sol04_pings_must_bracket_the_take_and_cannot_be_shared_between_repetitions(self):
        def shared(_m, _b, scen):
            r1 = [dict(r) for r in scen if r.get("kind") == "clock_pair" and r["stage"] == "S1" and r["rep"] == 1]
            scen[:] = [r for r in scen if not (r.get("kind") == "clock_pair" and r["stage"] == "S1" and r["rep"] == 2)]
            for r in r1:
                r["rep"] = 2
            scen.extend(r1)

        self.assertNonPass(_eval_with(shared), "TOM-01")

    # ---------------------------------------------------------------- BLOQ 5
    def test_neg_sol05_activation_comes_from_raw_edge_and_hold_bits_not_from_labels(self):
        def zero_bits(prefix):
            def mut(_m, bridge, _s):
                edit_job(bridge, prefix,
                         lambda rows: [dict(r, aux_n=0) if r["row_kind"] == "frame_sample" else r for r in rows])
            return mut

        # N10: reasignacion (keyreb) y pulsacion mantenida (s2-r2) fuera de TOM-03.
        self.assertEqual(_verdict_checks(_eval_with(zero_bits(f"job-take_cli_watch_start-{_tid('keyreb')}")))["TOM-03"]["status"], "pass")
        self.assertEqual(_verdict_checks(_eval_with(zero_bits(f"job-take_cli_watch_start-{_tid('s2-r2')}")))["TOM-03"]["status"], "pass")

        def old_key_edge(_m, bridge, _s):
            def fn(rows):
                out = []
                done = False
                for r in rows:
                    if r["row_kind"] == "frame_sample" and not done and r["cli_tick_ms"] > 2000.0 + 600.0:
                        r = dict(r, aux_n=1)
                        done = True
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('keyreb')}", fn)

        # N10: la tecla antigua en S0b es reasignacion, fuera de TOM-03.
        self.assertEqual(_verdict_checks(_eval_with(old_key_edge))["TOM-03"]["status"], "pass")

    def test_neg_sol05_default_key_is_contrasted_with_inputs_xml_of_the_sealed_commit(self):
        root = f03_common.REPO_ROOT
        v_missing = _eval_with(None, sources=_TestSources(root, inputs_xml=None))
        self.assertNonPass(v_missing, "TOM-03", "inputs_xml_unavailable")
        other = INPUTS_XML.replace(b'name="kF9"', b'name="kF10"')
        self.assertNonPass(_eval_with(None, sources=_TestSources(root, inputs_xml=other)), "TOM-03", "differs_from_fixture")
        no_action = INPUTS_XML.replace(b"UADsbxQaTakeStop", b"UAOther")
        self.assertNonPass(_eval_with(None, sources=_TestSources(root, inputs_xml=no_action)), "TOM-03", "no_default_binding")
        self.assertNonPass(_eval_with(None, sources=_TestSources(root, inputs_xml=b"<not-xml")), "TOM-03")

    def test_neg_sol05_conflicts_are_recomputed_in_python_from_observed_bindings(self):
        def conflict(key):
            def mut(_m, bridge, _s):
                edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates",
                         lambda unp: unp["rows"].append({"alt_idx": 0, "action_name": "UAGear", "key_name": key}))
            return mut

        # todas las etiquetas y contadores de la sonda dicen «sin conflicto»; las vinculaciones crudas dicen otra cosa
        self.assertNonPass(_eval_with(conflict("kF9")), "TOM-03", "default_key_conflict")
        self.assertNonPass(_eval_with(conflict("kF10")), "TOM-03", "selected_keys_differ")

        def one_free(_m, bridge, _s):
            edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates",
                     lambda unp: unp["rows"].extend({"alt_idx": 0, "action_name": "UAGear", "key_name": k}
                                                    for k in ("kF10", "kBackslash", "kRBracket")))

        self.assertNonPass(_eval_with(one_free), "TOM-03", "insufficient_free_candidate_keys")

    # ---------------------------------------------------------------- BLOQ 7, 8 (mutantes literales) y T7
    def test_neg_sol07_08_mutants_represent_their_injection_literally(self):
        nonce = "a1b2c3d4e5f60718"
        base_br = _build_core(None, nonce, (0.0, 0.0, 0.0), False)["bridge"]

        def mut_br(m):
            return _build_core(m, nonce, (0.0, 0.0, 0.0), False)["bridge"]

        def rows(br, verb, label, nth=0):
            jid = job_id_of(br, verb, _tid(label), nth)
            return [r for _e, u in _job_pages(br, jid) for r in u["rows"]]

        def first_active(rs):
            return next(r for r in rs if r["row_kind"] == "frame_sample" and r["sandbox_cam_active_b"] == 1)

        # §6 despachar_desfasado: la orden de actor_2 se despacha 160 ms despues del frame del GO en r = 2
        br = mut_br("despachar_desfasado")
        for rep, want in ((1, 0), (2, 3), (3, 0)):
            arm = rows(br, "take_arm", f"s1-r{rep}")
            go = [r for r in arm if r["row_kind"] == "go_sent"][0]["srv_frame"]
            d2 = [r for r in arm if r["row_kind"] == "dispatch" and r["subject_id"] == "actor_2"][0]
            d1 = [r for r in arm if r["row_kind"] == "dispatch" and r["subject_id"] == "actor_1"][0]
            self.assertEqual(d2["srv_frame"] - go, want, rep)
            self.assertEqual(d1["srv_frame"] - go, 0)
        # jitter_gt_100ms: el movimiento de actor_1 arranca 160 ms tarde en r = 2, tambien en common_time
        br = mut_br("jitter_gt_100ms")
        for label, delay in (("s1-r1", 0.0), ("s1-r2", 160.0), ("s1-r3", 0.0), ("s1c-r1", 0.0), ("s1c-r2", 160.0)):
            srv = rows(br, "take_srv_observe_start", label)
            arm = rows(br, "take_arm", label)
            disp = [r for r in arm if r["row_kind"] == "dispatch" and r["subject_id"] == "actor_1"][0]["srv_tick_ms"]
            pos = min(r["srv_tick_ms"] for r in srv if r["row_kind"] == "act_sample" and r["subject_id"] == "actor_1" and r["v4"] > 0)
            self.assertAlmostEqual(pos - disp, 4.0 + delay, places=6, msg=label)
        # fase_muestreo_desplazada: la camara se activa 150 ms antes en r = 3 sin tocar go_recv
        br = mut_br("fase_muestreo_desplazada")
        for rep, want in ((1, 4.0), (2, 4.0), (3, -146.0)):
            cli = rows(br, "take_cli_watch_start", f"s1-r{rep}")
            gd = [r for r in cli if r["row_kind"] == "go_deliver"][0]["cli_tick_ms"]
            gr = [r for r in cli if r["row_kind"] == "go_recv"][0]["cli_tick_ms"]
            arm = rows(br, "take_arm", f"s1-r{rep}")
            gs = [r for r in arm if r["row_kind"] == "go_sent"][0]["srv_tick_ms"]
            self.assertAlmostEqual(first_active(cli)["cli_tick_ms"] - gd, want, places=6, msg=rep)
            self.assertAlmostEqual(gr - gs, 5.0, places=6)
        # peer_reiniciado_en_toma: reinicio del epoch del servidor e interrupcion a los 1200 ms de r = 2
        br = mut_br("peer_reiniciado_en_toma")
        ops, _j, _h, _p = s_toma_eval._reconstruct_ops_and_jobs(br)
        n_restarts = sum(1 for o in ops if o["args_s"].get("op") == "restart_epoch")
        t2 = [r for r in rows(br, "take_srv_observe_start", "s1-r2") if r["row_kind"] == "take_terminal"][0]
        self.assertAlmostEqual(t2["v3"], 1200.0)
        base_ops = s_toma_eval._reconstruct_ops_and_jobs(base_br)[0]
        self.assertEqual(n_restarts, sum(1 for o in base_ops if o["args_s"].get("op") == "restart_epoch") + 1)
        # retraso_lectura_tecla_gt_1s: la accion se lee con key_delay_ms = 1250 en S2
        br = mut_br("retraso_lectura_tecla_gt_1s")
        for rep in (1, 2, 3):
            term = [r for r in rows(br, "take_srv_observe_start", f"s2-r{rep}") if r["row_kind"] == "take_terminal"][0]
            self.assertAlmostEqual(term["v3"], 3020.0 + 1250.0)
        for rep in (1, 2, 3):  # S1 intacta
            term = [r for r in rows(br, "take_srv_observe_start", f"s1-r{rep}") if r["row_kind"] == "take_terminal"][0]
            self.assertAlmostEqual(term["v3"], 3020.0)
        # gesto_pendiente_no_cancelado: la peticion sigue abierta tras parar y el gesto 1 arranca a los 3200 ms
        br = mut_br("gesto_pendiente_no_cancelado")
        post = [r for r in rows(br, "take_srv_observe_start", "s2-r1") if r["row_kind"] == "act_sample"
                and r["subject_id"] == "actor_2" and r["state_or_origin"].startswith("parada")]
        self.assertTrue(all(r["v9"] == 1 for r in post if r["take_dtsum_ms"] < 3200.0))
        self.assertTrue(any(r["v7"] == 1 and r["v6"] == 1000 for r in post if r["take_dtsum_ms"] >= 3200.0))
        # conflicto_tecla_ignorado: una candidata con conflicto vanilla en S0a, solo en la auditoria
        br = mut_br("conflicto_tecla_ignorado")
        ops, _j, _h, _p = s_toma_eval._reconstruct_ops_and_jobs(br)
        audits = [o for o in ops if o["args_s"].get("op") == "audit_candidates"]
        self.assertIn(("UAGear", "kF9"), s_toma_eval._binding_rows(audits[0]))
        self.assertEqual([o for o in ops if o["args_s"].get("op") in ("bind_key", "restore_bindings") and
                          ("UAGear", "kF9") in s_toma_eval._binding_rows(o)], [])
        # proteccion_retenida_al_salir: no restaura el permiso previo true al salir de r = 1 (solo r = 1)
        br = mut_br("proteccion_retenida_al_salir")
        for rep, want in ((1, 0.0), (2, 0.0), (3, 1.0)):
            term = [r for r in rows(br, "take_srv_observe_start", f"s1-r{rep}") if r["row_kind"] == "take_terminal"][0]
            self.assertEqual(term["v8"], want, rep)
        # traza_cam_incompleta: sin frame_sample solo en [1000, 2000) ms de r = 2
        br = mut_br("traza_cam_incompleta")
        for rep, gap in ((1, False), (2, True), (3, False)):
            act = [r for r in rows(br, "take_cli_watch_start", f"s1-r{rep}") if r["row_kind"] == "frame_sample" and r["sandbox_cam_active_b"] == 1]
            inside = [r for r in act if 1000.0 <= r["take_dtsum_ms"] < 2000.0]
            self.assertEqual(not inside, gap, rep)
            self.assertTrue(any(r["take_dtsum_ms"] < 1000.0 for r in act) and any(r["take_dtsum_ms"] >= 2000.0 for r in act))
        # cam_desviada_b6: +0,85 m a partir de los 1050 ms en r = 2
        br = mut_br("cam_desviada_b6")
        ref = rows(base_br, "take_cli_watch_start", "s1-r2")
        got = rows(br, "take_cli_watch_start", "s1-r2")
        for a, b_ in zip(ref, got):
            if a["row_kind"] == "frame_sample" and a["sandbox_cam_active_b"] == 1:
                want = 0.85 if a["take_dtsum_ms"] >= 1050.0 else 0.0
                self.assertAlmostEqual(b_["cam_x_m"] - a["cam_x_m"], want, places=3)
        self.assertEqual(rows(base_br, "take_cli_watch_start", "s1-r1"), rows(br, "take_cli_watch_start", "s1-r1"))
        # go_tardio_reactiva_cam: el GO retenido reactiva la camara tras la pulsacion
        br = mut_br("go_tardio_reactiva_cam")
        hgo = rows(br, "take_cli_watch_start", "hgo")
        gd = [r for r in hgo if r["row_kind"] == "go_deliver"][0]["cli_tick_ms"]
        self.assertTrue(any(r["row_kind"] == "frame_sample" and r["cli_tick_ms"] > gd and r["sandbox_cam_active_b"] == 1 for r in hgo))

    def test_neg_sol07_t7_telemetria_retrasada_is_a_test_of_inconcluso_with_origin_marks_intact(self):
        def delayed(_m, bridge, _s):
            def fn(rows):
                pos = [r for r in rows if r["row_kind"] == "act_sample" and r["subject_id"] == "actor_2" and r["v7"] == 13
                       and r["v5"] == 1 and r["v8"] == 11 and r["take_dtsum_ms"] < 1000.0]
                t0 = min(r["srv_tick_ms"] for r in pos)
                return [r for r in rows if not (r in pos and r["srv_tick_ms"] <= t0 + 180.0)]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r2')}", fn)

        verdict = _eval_with(delayed)
        self.assertEqual(verdict["exit_code"], 2, verdict)
        self.assertEqual(_verdict_checks(verdict)["TOM-01"]["status"], "missing")
        self.assertIn("threshold_inside_uncertainty", _verdict_checks(verdict)["TOM-01"]["reason"])

    # ---------------------------------------------------------------- BLOQ 9 (T13 sobre la evidencia)
    def test_neg_sol09_lease_discipline_uses_manifest_lease_raw_last_poll_and_own_clock(self):
        L1, L2, L3 = 210000.0, 220000.0, 480000.0

        def srv_rpc_after_expiry(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop1')}",
                     lambda rows: rows + [_make_srv_row(_sf(L1 + 3300.0), L1 + 3300.0, 0, 0, "rpc_emit", "TAKE_STATE", "sent", v1=3300.0, v2=1)])

        self.assertNonPass(_eval_with(srv_rpc_after_expiry), "TOM-06", "server_emitted_rpc_with_expired_lease")

        def srv_go_after_expiry(_m, bridge, _s):
            edit_job(bridge, f"job-take_arm-{_tid('cdrop2')}",
                     lambda rows: rows + [_make_srv_row(_sf(L2 + 3400.0), L2 + 3400.0, 0, 0, "go_sent", _tid("cdrop2"), "rodando",
                                                      v1=_sf(L2 + 3400.0), v2=L2 + 3400.0)])

        self.assertNonPass(_eval_with(srv_go_after_expiry), "TOM-06", "go_or_dispatch_with_expired_lease")

        def cli_stop_after_expiry(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('cutaf')}",
                     lambda rows: rows + [_make_cli_row(_cf(L3 + 3300.0), L3 + 3300.0, 0, 0, "rpc_stop_sent", _tid("cutaf"), aux_n=0)])

        self.assertInformativeNonPass(_eval_with(cli_stop_after_expiry), "TOM-07", "client_emitted_stop_rpc_with_expired_lease")

        def cli_cam_active_after_expiry(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('cdrop2')}",
                     lambda rows: rows + [_make_cli_row(_cf(L2 + 3400.0) + 50, L2 + 3400.0, 0, 0, "frame_sample", "", sandbox_cam_active_b=1)])

        self.assertNonPass(_eval_with(cli_cam_active_after_expiry), "TOM-06", "client_kept_sandbox_cam_active")

    def test_neg_sol09_window_lease_and_last_poll_are_not_taken_from_runner_declarations(self):
        def lease_2000(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "cut_window":
                    r["lease_ms"] = 2000.0

        v = _eval_with(lease_2000)
        self.assertNonPass(v, "TOM-06", "lease_ms_differs_from_identity")

        def last_poll(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "cut_window" and r.get("case_id") == "conn_drop_no_effects":
                    r["last_ok_poll_h_ms"] += 2500.0

        self.assertNonPass(_eval_with(last_poll), "TOM-06", "declaration_differs_from_raw_bridge")

        def no_raw_cut(_m, bridge, _s):
            bridge[:] = [r for r in bridge if r.get("ev") not in ("cut_start", "cut_end")]

        self.assertNonPass(_eval_with(no_raw_cut), "TOM-06", "without_raw_bridge_cut")

        def identity_lease(m, _b, _s):
            m["identity"]["params"]["lease_ms"] = 2000

        self.assertNonPass(_eval_with(identity_lease))

    def test_neg_sol09_a_reception_at_the_other_peer_is_not_proof_of_emission(self):
        """C6: un ACK cuyo contenido (parada:hombre_muerto) no existia antes del vencimiento prueba emision tras el."""
        L2 = 220000.0

        def late_reception(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('cdrop2')}",
                     lambda rows: rows + [
                         _make_cli_row(_cf(L2 + 3200.0) + 5, L2 + 3200.0, 0, 0, "take_state_recv", "dir_main", ack_cur_epoch_n=1,
                                       ack_cur_take_id=_tid("cdrop2"), ack_cur_state="rodando", ack_cur_origin="rpc", aux_n=2),
                         _make_cli_row(_cf(L2 + 3250.0) + 5, L2 + 3250.0, 0, 0, "ack_recv", "late", ack_req_epoch_n=1,
                                       ack_req_take_id=_tid("cdrop2"), ack_req_state="parada", ack_req_origin="hombre_muerto",
                                       ack_resp_class="first_terminal", ack_cur_epoch_n=1, ack_cur_take_id=_tid("cdrop2"),
                                       ack_cur_state="parada", ack_cur_origin="hombre_muerto", aux_n=3)])

        verdict = _eval_with(late_reception)
        self.assertNonPass(verdict, "TOM-06", "proven_by_reception")

    def test_neg_sol09_safety_cleanup_runs_once_and_observers_keep_observing(self):
        L2 = 220000.0

        def twice(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop2')}",
                     lambda rows: rows + [r for r in rows if r["row_kind"] == "cleanup_done"])

        self.assertNonPass(_eval_with(twice), "TOM-06", "cleanup_not_run_exactly_once")

        def stop_observing(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop2')}",
                     lambda rows: [r for r in rows if not (r["row_kind"] in ("director_sample", "act_sample") and r["srv_tick_ms"] > L2 + 3000.0)])

        self.assertNonPass(_eval_with(stop_observing), "TOM-06")

        def cli_twice(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('cdrop2')}",
                     lambda rows: rows + [r for r in rows if r["row_kind"] == "cli_safety_exit"])

        self.assertNonPass(_eval_with(cli_twice), "TOM-06", "safety_exit_not_run_exactly_once")

    # ---------------------------------------------------------------- BLOQ 10, 11
    def test_neg_sol10_protective_melee_counts_only_inside_the_protected_window(self):
        def after_terminal(_m, bridge, _s):
            def fn(rows):
                return [dict(r, srv_tick_ms=r["srv_tick_ms"] + 3500.0, srv_frame=r["srv_frame"] + 70) if r["row_kind"] == "melee_hit" else r
                        for r in rows]
            for rep in (1, 2, 3):
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(f's1-r{rep}')}", fn)

        self.assertNonPass(_eval_with(after_terminal), "TOM-04", "melee_only_blocked_or_dummy_light")

    def test_neg_sol10_terminal_record_is_unique_per_take(self):
        def second_terminal(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}",
                     lambda rows: rows + [dict(r, v6=2.0, v7=2.0) for r in rows if r["row_kind"] == "take_terminal"])

        verdict = _eval_with(second_terminal)
        self.assertNonPass(verdict, "TOM-04", "duplicate_take_terminal")
        self.assertNonPass(verdict, "TOM-02", "duplicate_take_terminal")
        self.assertNonPass(verdict, "TOM-01", "duplicate_take_terminal")

        def second_s3a(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s3a2')}",
                     lambda rows: rows + [dict(r, v6=2.0, v7=2.0) for r in rows if r["row_kind"] == "take_terminal"])

        self.assertNonPass(_eval_with(second_s3a), "TOM-06", "duplicate_take_terminal")

    def test_neg_sol10_director_health_coverage_is_per_frame_until_the_frontier(self):
        def gap(_m, bridge, _s):
            def fn(rows):
                ds = [r for r in rows if r["row_kind"] == "director_sample"]
                drop = ds[len(ds) // 3]
                return [r for r in rows if r is not drop and r != drop]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}", fn)

        self.assertNonPass(_eval_with(gap), "TOM-04", "not_continuous_to_frontier")

        def unprotected(_m, bridge, _s):
            def fn(rows):
                ds = [r for r in rows if r["row_kind"] == "director_sample"]
                bad = ds[5]
                return [dict(r, v3=1.0) if r == bad else r for r in rows]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r2')}", fn)

        self.assertNonPass(_eval_with(unprotected), "TOM-04", "allow_dmg_true_before_frontier")

        def late_restore(_m, bridge, _s):
            def fn(rows):
                return [dict(r, v3=0.0) if (r["row_kind"] == "director_sample" and r["state_or_origin"].startswith("parada")) else r
                        for r in rows]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r3')}", fn)

        self.assertNonPass(_eval_with(late_restore), "TOM-04", "not_restored_after_frontier")

    def test_neg_sol11_camera_is_evaluated_until_the_observed_exit_not_until_3000ms(self):
        def spike_after_3000(_m, bridge, _s):
            def fn(rows):
                act = [r for r in rows if r["row_kind"] == "frame_sample" and r["sandbox_cam_active_b"] == 1]
                last = max(act, key=lambda r: r["take_dtsum_ms"])
                self.assertGreater(last["take_dtsum_ms"], 3000.0)
                self.assertLess(last["take_dtsum_ms"], 3040.0)
                return [dict(r, cam_x_m=r["cam_x_m"] + 9.0) if r == last else r for r in rows]
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s1-r2')}", fn)

        self.assertNonPass(_eval_with(spike_after_3000), "TOM-05", "cam_deviation_vs_analytic")

    def test_neg_sol11_each_reset_needs_its_order_and_a_fresh_observation_before_the_take(self):
        self.assertNonPass(_eval_with(lambda _m, b, _s: drop_ops(b, lambda v, a: v == "take_scene_prep" and a.get("op") == "reset")),
                           "TOM-05", "missing_reset_before_take")
        self.assertNonPass(_eval_with(lambda _m, b, _s: drop_ops(b, lambda v, a: v == "act_observe")), "TOM-05")

        def drop_second_observation(_m, bridge, _s):
            ids = [e["op_id"] for e in bridge if e.get("ev") == "enq" and e.get("verb") == "act_observe"]
            bridge[:] = [r for r in bridge if r.get("op_id") != ids[1]]

        self.assertNonPass(_eval_with(drop_second_observation), "TOM-05", "missing_fresh_observation_after_reset")
        self.assertNonPass(_eval_with(lambda _m, b, _s: drop_ops(b, lambda v, a: v == "take_scene_prep" and a.get("op") == "perturb_fixture")),
                           "TOM-05", "missing_perturb_fixture")
        self.assertNonPass(_eval_with(None, no_reset_b6=True), "TOM-05", "b6_reset")

    # ---------------------------------------------------------------- BLOQ 12, 13
    def test_neg_sol12_adapter_stamp_is_recomputed_from_the_sources_of_git_head(self):
        fake = "dsbx-qa-exp1+ffffffffffffffff"

        def swap_both(m, bridge, _s):
            m["identity"]["params"]["adapter_ver_expected"] = fake
            for verb in ("take_scene_prep", "act_observe"):
                edit_ops(bridge, verb, lambda a: a.get("op", "verify") == "verify",
                         lambda unp: unp["str"].update({"adapter_ver": fake}) if "adapter_ver" in unp["str"] else None)

        verdict = _eval_with(swap_both)
        self.assertEqual(verdict["exit_code"], 2, verdict)
        self.assertIn("params_unverified", verdict["reasons"])
        with tempfile.TemporaryDirectory() as tmp:
            pdir = build_healthy_part(Path(tmp) / "run")
            # con las fuentes reales de la expansion (S3 integrado), el sello sintetico de la fixture no casa
            v_default = s_toma_eval.evaluate(pdir)
            self.assertEqual(v_default["exit_code"], 2, v_default)
            self.assertEqual(v_default["reasons"], ["params_unverified"], v_default)
            # sin fuentes de la expansion en el commit: INCONCLUSO, nunca PASA
            import s3_eval
            from unittest import mock

            with mock.patch.object(s3_eval, "EXP_PROBE_REL", "DayZSandbox_dev/sin_expansion"):
                v_missing = s_toma_eval.evaluate(pdir)
            self.assertEqual(v_missing["exit_code"], 2, v_missing)
            self.assertEqual(v_missing["reasons"], ["stamp_source_unavailable"], v_missing)

    def test_neg_sol12_the_fixture_consumed_is_the_one_whose_hash_was_verified(self):
        fixture_path = QA_DIR / "fixtures" / "s_toma_fixture.json"
        fixture = gate_core.read_json(fixture_path)
        fixture["camera_path"]["keyframes"][2]["pos_m"][0] += 3.0
        altered = (json.dumps(fixture, indent=2, sort_keys=True) + "\n").encode("utf-8")
        root = f03_common.REPO_ROOT

        def new_hash(m, _b, _s):
            m["identity"]["params"]["fixture_sha256"] = hashlib.sha256(altered).hexdigest()

        verdict = _eval_with(new_hash, sources=_TestSources(root, fixture_bytes=altered))
        self.assertNonPass(verdict, "TOM-05")  # el evaluador consume los bytes verificados, no el fichero del arbol actual
        self.assertEqual(_verdict_checks(verdict)["TOM-05"]["status"], "fail", verdict)
        # bytes distintos de los que firma la identidad -> INCONCLUSO
        verdict = _eval_with(None, sources=_TestSources(root, fixture_bytes=altered))
        self.assertEqual(verdict["exit_code"], 2, verdict)
        self.assertIn("params_unverified", verdict["reasons"])

    def test_neg_sol13_duplicated_first_delivery_and_core_row_cap_are_inconcluso(self):
        def dup_true(_m, bridge, _s):
            n = 0
            for ev in bridge:
                if ev.get("ev") == "result":
                    ev["result"]["dup"] = True
                    n += 1
                    if n == 3:
                        break

        v = _eval_with(dup_true)
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("dup_first_delivery", v["reasons"])

        def dup_missing(_m, bridge, _s):
            for ev in bridge:
                if ev.get("ev") == "result":
                    del ev["result"]["dup"]
                    break

        self.assertEqual(_eval_with(dup_missing)["exit_code"], 2)

        def rows_cap(_m, bridge, _s):
            pages = _job_pages(bridge, f"job-take_srv_observe_start-{_tid('s1-r2')}")
            ev, unp = pages[-1]
            unp["str"]["state"] = "failed"
            unp["str"]["reason"] = "rows_cap"
            _repack(ev, unp)

        v = _eval_with(rows_cap)
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("observer_capacity", v["reasons"])
        for check in v["checks"]:
            self.assertEqual(check["status"], "missing")

    # ---------------------------------------------------------------- BLOQ 17 y E9
    def test_neg_sol17_constant_dt_fabrication_fails_by_duration_not_by_nonmonotonic_ticks(self):
        def constant(_m, bridge, _s):
            def fn(rows):
                out = []
                t = None
                for r in rows:
                    if r["row_kind"] == "frame_sample":
                        t = r["cli_tick_ms"] if t is None else t
                        r = dict(r, cli_tick_ms=t)
                        t += 50.0
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s1-r1')}", fn)

        v = _eval_with(constant)
        self.assertEqual(v["exit_code"], 1, v)
        chk = _verdict_checks(v)["TOM-02"]
        self.assertEqual(chk["status"], "fail")
        self.assertIn("fabricated_constant_frame_dt", chk["reason"])
        self.assertNotIn("non_monotonic", chk["reason"])

        def constant_take_dtsum(_m, bridge, _s):
            def fn(rows):
                out = []
                for r in rows:
                    if r["row_kind"] == "frame_sample" and r["sandbox_cam_active_b"] == 1:
                        r = dict(r, take_dtsum_ms=r["cli_frame"] * 80.0 - 1000000.0)
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s1-r1')}", fn)

        self.assertNonPass(_eval_with(constant_take_dtsum))

    def test_neg_sol17_labels_without_readings_and_states_copied_from_orders_are_not_evidence(self):
        # 1. la caja de la guardiana: sin las lecturas crudas de TAKE_STATE no hay reconciliacion, aunque el estado se copie
        def drop_state_recv(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('guardc2')}",
                     lambda rows: [r for r in rows if r["row_kind"] != "take_state_recv"])

        self.assertInformativeNonPass(_eval_with(drop_state_recv), "TOM-07")

        # 2. estado «copiado de la orden»: el status del servidor repite lo pedido, pero las lecturas del cliente dicen otra cosa
        def copied(_m, bridge, _s):
            edit_ops(bridge, "take_cam_prep", lambda a: a.get("op") == "status" and a.get("take_id") == _tid("guardc1"),
                     lambda unp: unp["num"].update({"cli_state_seq": 77}))

        self.assertInformativeNonPass(_eval_with(copied), "TOM-07")

        # 3. etiquetas del runner sin lecturas: ningun estado de toma se acepta solo por `take_meta`
        def labels_only(_m, bridge, scen):
            drop_ops(bridge, lambda v, a: v in ("take_arm", "take_srv_observe_start", "take_cli_watch_start")
                     and a.get("take_id", "").startswith(_tid("s1-")))

        self.assertNonPass(_eval_with(labels_only))

    def test_neg_director_not_protected_resource_does_not_protect_the_object(self):
        def mortal(_m, bridge, _s):
            def fn(rows):
                return [dict(r, v3=1.0) if (r["row_kind"] in ("director_sample", "melee_hit", "stop_obs") and r["state_or_origin"] in ("rodando", "MeleeZombie")) else r
                        for r in rows]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}", fn)

        self.assertNonPass(_eval_with(mortal), "TOM-04")

    def test_t6_late_ack_of_ack2_recorded_without_overwriting_new_take_cache(self):
        def overwrite_cache_with_old_ack(_m, bridge, _s):
            edit_ops(bridge, "take_cam_prep", lambda a: a.get("op") == "status" and a.get("take_id") == _tid("new"),
                     lambda unp: unp["str"].update({"cli_cached_take_id": _tid("ack2"), "cli_cached_state": "parada"}))

        verdict = _eval_with(overwrite_cache_with_old_ack)
        self.assertEqual(verdict["exit_code"], 0, verdict)  # N10: TOM-07 ya no decide
        self.assertEqual(_verdict_checks(verdict)["TOM-07"]["status"], "fail")
        self.assertIn("t6_old_ack_overwrote_newer_client_cache", _verdict_checks(verdict)["TOM-07"]["reason"])

        def lower_seq(_m, bridge, _s):
            edit_ops(bridge, "take_cam_prep", lambda a: a.get("op") == "status" and a.get("take_id") == _tid("new"),
                     lambda unp: unp["num"].update({"cli_state_seq": 1}))

        self.assertInformativeNonPass(_eval_with(lower_seq), "TOM-07", "t6_old_ack_overwrote")

        def stale_state_a(_m, bridge, _s):  # TAKE_STATE(A) viejo aplicado con B rodando
            edit_ops(bridge, "take_cam_prep", lambda a: a.get("op") == "status" and a.get("take_id") == _tid("stb"),
                     lambda unp: unp["str"].update({"cli_cached_state": "parada"}))

        self.assertInformativeNonPass(_eval_with(stale_state_a), "TOM-07", "stale_notify")

    # ---------------------------------------------------------------- Sol r2 (arbitraje: test_sol2_NN_*)
    def test_sol2_01_shared_observer_single_watch_for_ack2_new_passes(self):
        """Honesta: un unico watch por peer cubre `ack2`/`new` con sus ventanas; compartir observador no es reutilizar."""
        def share(_m, bridge, scen):
            windows = {}
            for verb, frame_key in (("take_srv_observe_start", "srv_frame"), ("take_cli_watch_start", "cli_frame")):
                merged = {}
                for label in ("ack2", "new"):
                    jid = job_id_of(bridge, verb, _tid(label))
                    rows = [r for _e, u in _job_pages(bridge, jid) for r in u["rows"]]
                    merged[label] = rows
                    fs = [int(r[frame_key]) for r in rows if frame_key in r]
                    windows[(label, frame_key)] = (min(fs), max(fs))
                all_rows = merged["ack2"] + merged["new"]
                edit_job(bridge, job_id_of(bridge, verb, _tid("ack2")), lambda rows, _a=all_rows: list(_a))
                edit_job(bridge, job_id_of(bridge, verb, _tid("new")), lambda rows: [])
            for r in scen:
                if r.get("kind") == "take_meta" and r.get("take_id") in (_tid("ack2"), _tid("new")):
                    label = "ack2" if r["take_id"].endswith("ack2") else "new"
                    r["srv_frame_lo"], r["srv_frame_hi"] = windows[(label, "srv_frame")]
                    r["cli_frame_lo"], r["cli_frame_hi"] = windows[(label, "cli_frame")]

        verdict = _eval_with(share)
        self.assertEqual(verdict["exit_code"], 0, verdict)

    def test_sol2_02_own_observer_rows_instead_of_act_observe_passes(self):
        """Honesta (R5-N9): filas crudas equivalentes del observador propio en lugar de `act_observe` dan PASA."""
        def own(_m, bridge, _s):
            for ev in bridge:
                if ev.get("verb") == "act_observe":
                    ev["verb"] = "take_srv_observe_start"

        verdict = _eval_with(own)
        self.assertEqual(verdict["exit_code"], 0, verdict)

    def test_sol2_03_unrelated_instance_does_not_calibrate_the_client(self):
        def unrelated(_m, bridge, scen):
            ids = {ev["op_id"] for ev in bridge
                   if ev.get("ev") == "enq" and ev.get("verb") == "take_clock_ping" and ev.get("peer") == "client"}
            for ev in bridge:
                if ev.get("op_id") in ids:
                    ev["inst"] = "cli-UNRELATED"
            for r in scen:
                if r.get("kind") == "clock_pair" and r.get("peer") == "client":
                    r["inst"] = "cli-UNRELATED"

        verdict = _eval_with(unrelated)
        self.assertNonPass(verdict, "TOM-01", "calibration_inst_differs_from_observed_take")

    def test_sol2_04a_state_seq_zero_with_zeroed_caches_is_rejected(self):
        """Aislada: solo `state_seq` (y su cache) a cero en guardb/c1/c2."""
        def zero_seq(_m, bridge, _s):
            for lab in ("guardb", "guardc1", "guardc2"):
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}",
                         lambda rows: [dict(r, aux_n=0) if r["row_kind"] == "take_state_recv" else r for r in rows])
                edit_ops(bridge, "take_cam_prep",
                         lambda a, _l=lab: a.get("op") == "status" and a.get("take_id") == _tid(_l),
                         lambda unp: unp["num"].update({"cli_state_seq": 0}))

        self.assertInformativeNonPass(_eval_with(zero_seq), "TOM-07", "state_seq_not_positive_and_monotonic_in_epoch")

    def test_sol2_04b_late_ack_with_hombre_muerto_current_origin_is_rejected(self):
        """Aislada: solo `ack_cur_origin` del ACK tardio de `ack2`."""
        def wrong_origin(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('new')}",
                     lambda rows: [dict(r, ack_cur_origin="hombre_muerto")
                                   if (r["row_kind"] == "ack_recv" and r["ack_req_take_id"] == _tid("ack2")) else r
                                   for r in rows])

        self.assertInformativeNonPass(_eval_with(wrong_origin), "TOM-07", "ack2_late_ack_pair_or_current_snapshot_invalid")

    def test_sol2_04c_no_pending_bit_open_in_ack2_is_rejected(self):
        """Aislada: ningun bit de pendiente abierto en `ack2` mientras su acuse esta retenido."""
        def no_pending(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('ack2')}",
                     lambda rows: [dict(r, aux_n=int(r["aux_n"]) & ~4) if r["row_kind"] == "frame_sample" else r
                                   for r in rows])

        self.assertInformativeNonPass(_eval_with(no_pending), "TOM-07", "ack2_pending_stop_not_open_while_ack_held")

    def test_sol2_04d_rejected_counter_999_for_one_reception_is_rejected(self):
        """Aislada: solo el contador de rechazos de una recepcion."""
        def counter(_m, bridge, _s):
            edit_ops(bridge, "take_scene_prep",
                     lambda a: a.get("op") == "status" and a.get("take_id") == _tid("guardc1"),
                     lambda unp: unp["num"].update({"srv_key_rpc_rejected_n": 999}))

        self.assertInformativeNonPass(_eval_with(counter), "TOM-07", "server_rejected_counter_differs_from_raw_record_count")

    def test_sol2_05a_epoch_takes_without_raw_observed_rows_do_not_certify(self):
        def empty(_m, bridge, _s):
            for lab in ("edup", "pdup"):
                for verb in ("take_srv_observe_start", "take_cli_watch_start"):
                    for nth in (0, 1):
                        jid = job_id_of(bridge, verb, _tid(lab), nth)
                        keep_sent = verb == "take_cli_watch_start" and nth == 0
                        edit_job(bridge, jid,
                                 lambda rows, _k=keep_sent: [r for r in rows if r["row_kind"] == "rpc_stop_sent"] if _k else [])

        self.assertInformativeNonPass(_eval_with(empty), "TOM-07")

    def test_sol2_05b_simultaneous_without_race_entries_does_not_certify(self):
        def empty_sim(_m, bridge, scen):
            scen[:] = [r for r in scen if not (r.get("kind") == "stimulus" and r.get("take_id") == _tid("sim"))]
            drop_ops(bridge, lambda v, a: v == "take_stop" and a.get("take_id") == _tid("sim"))
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('sim')}",
                     lambda rows: [r for r in rows if r["row_kind"] not in ("key_edge", "rpc_stop_sent")])
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('sim')}",
                     lambda rows: [r for r in rows if r["row_kind"] != "key_rpc"])

        self.assertInformativeNonPass(_eval_with(empty_sim), "TOM-07", "simultaneous")

    def test_sol2_06_omitting_the_fallback_series_does_not_pass(self):
        """Sustituye a `test_valid_rpc_series_passes_without_the_fallback_series` (contra `brief:380`)."""
        def drop_fallback(_m, _b, scen):
            scen[:] = [r for r in scen if not (r.get("kind") == "take_meta" and r.get("stage") in ("S1sel", "S1c", "S2c"))]

        self.assertNonPass(_eval_with(drop_fallback), "TOM-01", "fallback_series_not_executed")

    def test_sol2_07_empty_audit_is_not_no_conflicts(self):
        def empty_audit(_m, bridge, _s):
            edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates",
                     lambda unp: unp.update({"rows": []}))

        self.assertNonPass(_eval_with(empty_audit), "TOM-03", "audit_candidates_not_enumerated")

    def test_sol2_08_single_terminal_with_two_transitions_does_not_pass(self):
        def two_effects(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}",
                     lambda rows: [dict(r, v6=2.0, v7=2.0) if r["row_kind"] == "take_terminal" else r for r in rows])

        self.assertNonPass(_eval_with(two_effects), "TOM-04", "terminal_transitions_or_restorations_not_single")

    def test_sol2_09_actor1_coverage_gap_in_the_middle_window_fails(self):
        def gap(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}",
                     lambda rows: [r for r in rows if not (r["row_kind"] == "act_sample" and r["subject_id"] == "actor_1"
                                                           and 1000.0 < r["take_dtsum_ms"] < 2800.0)])

        self.assertNonPass(_eval_with(gap), "TOM-02", "actor1_coverage_gap")

    def test_sol2_10_running_job_pages_are_not_consumed(self):
        def running(_m, bridge, _s):
            for ev, unp in _job_pages(bridge, "job-"):
                unp["str"]["state"] = "running"
                _repack(ev, unp)

        verdict = _eval_with(running)
        self.assertEqual(verdict["exit_code"], 2, verdict)
        self.assertIn("job_pages_not_terminal", verdict["reasons"])

    def test_sol2_11_lease_anchored_to_renewal_with_200ms_flight_passes(self):
        """Honesta: 200 ms de vuelo y la marca de renovacion que lee el peer dan PASA."""
        def renewal(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "cut_window":
                    r["last_ok_poll_tick_ms"] += 200.0
                    r["last_ok_poll_h_ms"] += 200.0

        verdict = _eval_with(renewal)
        self.assertEqual(verdict["exit_code"], 0, verdict)

    def test_sol2_12_t13_e2e_uses_core_terminal_stops_watches_and_provokes_the_go(self):
        """El e2e T13 ya no exige `stopped`, pagina watches vivos ni programa el GO a 1e9 (su fallo es el esqueleto)."""
        import inspect
        src = inspect.getsource(self.test_e2e_t13_expired_lease_on_fake_peers_blocks_every_take_effect)
        self.assertNotIn("1.0e9", src)
        self.assertIn("job_stop", src)
        self.assertIn('"failed"', src)
        self.assertIn("lease_expired", src)
        self.assertIn("rows_arm", src)

    def test_sol2_13_seed_changed_in_one_part_is_mixed_parts_not_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "ev"
            build_healthy_part(base / "run", op_nonce="0000000000000001")
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                build_healthy_part(base / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
            forged = base / "mut-jitter_gt_100ms" / "manifest.json"
            man = gate_core.read_json(forged)
            man["identity"]["params"]["seed"] = 999999
            gate_core.write_json(forged, man)
            with self.assertRaises(AssertionError) as cm:
                self._reevaluate_gate_evidence(base, _evaluate)
            self.assertIn("mixed_parts", str(cm.exception))

    def test_sol2_14_restart_epoch_mutant_interrupts_the_take_at_1200ms(self):
        br = _build_core("peer_reiniciado_en_toma", "a1b2c3d4e5f60718", (0.0, 0.0, 0.0), False)["bridge"]
        ops, _j, _h, _p = s_toma_eval._reconstruct_ops_and_jobs(br)
        restarts = [o for o in ops if o["args_s"].get("op") == "restart_epoch" and o["t_result"] < 100000.0]
        self.assertEqual(len(restarts), 1, restarts)
        jid = job_id_of(br, "take_srv_observe_start", _tid("s1-r2"))
        term = [r for _e, u in _job_pages(br, jid) for r in u["rows"] if r["row_kind"] == "take_terminal"][0]
        self.assertAlmostEqual(term["v3"], 1200.0)
        self.assertLessEqual(abs(restarts[0]["t_result"] - term["v2"]), 150.0,
                             f"reinicio a {restarts[0]['t_result']} ms, terminal a {term['v2']} ms")

    def test_sol2_men_localized_key_name_does_not_enumerate_a_candidate(self):
        """MEN: `GetButtonName()` es localizado; la vinculacion se identifica por el codigo canonico."""
        def localized(_m, bridge, _s):
            def fn(unp):
                for r in unp["rows"]:
                    if r.get("action_name") == ACTION and str(r.get("key_name", "")).startswith("k"):
                        r["key_name"] = r["key_name"][1:]
            edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates", fn)

        self.assertNonPass(_eval_with(localized), "TOM-03", "audit_candidates_not_enumerated")

    # ---------------------------------------------------------------- ronda final2 (f2)
    def test_f2_01_s1_honest_poll_wait_1000ms_passes(self):
        def wait1000(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "cut_window":
                    r["last_ok_poll_h_ms"] += 1000.0
                    r["last_ok_poll_tick_ms"] += 1000.0
        self.assertEqual(_eval_with(wait1000)["exit_code"], 0)

    def test_f2_02_s1_scenario_advancing_renewal_does_not_shift_expiry(self):
        L = 210000.0
        def fab(_m, bridge, scen):
            for r in scen:
                if r.get("kind") == "cut_window" and r.get("case_id") == "conn_drop_no_effects":
                    r["last_ok_poll_h_ms"] += 200.0
                    r["last_ok_poll_tick_ms"] += 200.0
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('cdrop1')}",
                     lambda rows: rows + [_make_cli_row(_cf(L + 3100.0), L + 3100.0, 0, 0, "rpc_stop_sent", _tid("cdrop1"), aux_n=0)])
        self.assertNonPass(_eval_with(fab), "TOM-06", "client_emitted_stop_rpc_with_expired_lease")

    def test_f2_03_s6_free_keys_explicitly_unbound_pass(self):
        def honest(_m, bridge, _s):
            edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates",
                     lambda unp: unp.update({"rows": [r for r in unp["rows"] if r.get("key_name") == "kF9" or r.get("action_name") != ACTION]}))
        self.assertEqual(_eval_with(honest)["exit_code"], 0)

    def test_f2_04_s8_t13_arm_go_before_expiry_is_legitimate(self):
        import inspect
        src = inspect.getsource(self.test_e2e_t13_expired_lease_on_fake_peers_blocks_every_take_effect)
        self.assertIn("_expire_srv", src)
        self.assertNotIn('self.assertFalse([r for r in rows_arm if r["row_kind"] in ("go_sent", "dispatch")], rows_arm)', src)
        self.assertEqual(_healthy_verdict()["exit_code"], 0)
        L = 480000.0
        def fab(_m, bridge, scen):
            for r in scen:
                if r.get("kind") == "cut_window" and r.get("case_id") == "cut_after":
                    r["last_ok_poll_h_ms"] += 200.0
                    r["last_ok_poll_tick_ms"] += 200.0
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cutaf')}",
                     lambda rows: rows + [_make_srv_row(_sf(L + 3100.0), L + 3100.0, 4100.0, 4100.0, "key_rpc",
                                                        _tid("cutaf"), "repeat_terminal", v1=1, v2=0, v3=1)])
        self.assertInformativeNonPass(_eval_with(fab), "TOM-07", "cut_after_late_key_rpc_received_after_lease_expiry")

    def test_f2_05_s11_ping_index_includes_instance_and_generation(self):
        def collide(_m, bridge, scen):
            pair = [r for r in scen if r.get("kind") == "clock_pair" and r.get("peer") == "client" and r.get("stage") == "S0b"][0]
            fix = gate_core.read_json(QA_DIR / "fixtures" / "s_toma_fixture.json")
            b2 = _SyntheticTraceBuilder(fix, "x", "y", op_nonce="feedfacecafe0011")
            b2.srv_inst, b2.cli_inst = "srv-inst-1", "cli-inst-9"
            b2.t_ms = float(pair["h_send_ms"])
            b2.emit_op("client", "take_clock_ping", args_num={"ping_seq": 99},
                       read_num={"peer_frame": int(pair["peer_frame"]), "peer_tick_ms": float(pair["peer_tick_ms"]),
                                 "dtsum_ms": float(pair["peer_tick_ms"]), "lease_ms": 3000.0, "last_ok_poll_ms": 0.0},
                       read_str={"peer_role": "client", "observer_stamp": b2.probe_ver},
                       deliver_at=float(pair["h_send_ms"]) + 0.5, rtt_ms=4.0,
                       frame=int(pair["peer_frame"]), tick_s=float(pair["peer_tick_ms"]) / 1000.0)
            order = {id(r): i for i, r in enumerate(bridge)}
            order.update({id(r): len(bridge) + i for i, r in enumerate(b2.bridge_rows)})
            bridge[:] = sorted(bridge + b2.bridge_rows, key=lambda r: (r["t_ms"], order[id(r)]))
        self.assertEqual(_eval_with(collide)["exit_code"], 0)

    def test_f2_06_c2_actor2_sample_in_transition_frame_is_pre(self):
        def pre(_m, bridge, _s):
            for lab in ("s1-r1", "s1-r2", "s1-r3"):
                def fn(rows):
                    f = int([r for r in rows if r["row_kind"] == "take_terminal"][0]["v1"])
                    for r in rows:
                        if int(r["srv_frame"]) == f and r["row_kind"] == "act_sample" and r["subject_id"] == "actor_2":
                            r["v9"], r["v10"], r["state_or_origin"] = 1.0, 1.0, "rodando"
                    return rows
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", fn)
        self.assertEqual(_eval_with(pre)["exit_code"], 0)

    def test_f2_07_c2_director_sample_in_transition_frame_is_pre(self):
        def pre(_m, bridge, _s):
            for lab in ("s1-r1", "s1-r2", "s1-r3"):
                def fn(rows):
                    f = int([r for r in rows if r["row_kind"] == "take_terminal"][0]["v1"])
                    for r in rows:
                        if int(r["srv_frame"]) == f and r["row_kind"] == "director_sample":
                            r["v3"], r["state_or_origin"] = 0.0, "rodando"
                    return rows
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", fn)
        self.assertEqual(_eval_with(pre)["exit_code"], 0)

    def test_f2_08_c14_actor1_rest_6cm_from_mark_passes(self):
        def off(_m, bridge, _s):
            def obs(rows):
                for r in rows:
                    if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1":
                        r["v3"] = round(float(r["v3"]) + 0.06, 4)
                return rows
            assert edit_job_rows(bridge, "job-take_srv_observe_start-", obs) > 0
            assert edit_ops(bridge, "act_observe", lambda a: True,
                            lambda unp: [r.update({"z_m": round(float(r["z_m"]) + 0.06, 4)}) for r in unp["rows"] if r.get("actor_id") == "actor_1"]) > 0
        self.assertEqual(_eval_with(off)["exit_code"], 0)

    def test_f2_09_c15_yaw_response_crossing_180_passes(self):
        def around(_m, bridge, scen):
            for r in scen:
                if r.get("kind") == "take_meta" and r.get("stage") == "S1":
                    r["contemp_yaw_ref_deg"] = 178.0
            for lab in ("s1-r1", "s1-r2", "s1-r3"):
                def fn(rows):
                    for r in rows:
                        if r["row_kind"] == "frame_sample" and int(r["sandbox_cam_active_b"]) == 0:
                            r["cam_yaw_deg"] = -177.5 if float(r["cam_yaw_deg"]) > 12.0 else 178.0
                    return rows
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}", fn)
        v = _eval_with(around)
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "pass", v)

    def test_f2_10_s2_fallback_execution_cannot_be_emptied(self):
        def empty(_m, bridge, _s):
            for lab in ("s1sel-r1", "s1c-r1", "s2c-r1"):
                edit_job(bridge, f"job-take_arm-{_tid(lab)}", lambda rows: [])
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", lambda rows: [])
        self.assertNonPass(_eval_with(empty), "TOM-01", "fallback_series_not_executed")

    def test_f2_11_s2_s0a_keydef_arm_execution_required(self):
        def drop(_m, bridge, _s):
            drop_ops(bridge, lambda v, a: v == "take_arm" and a.get("take_id") == _tid("keydef"))
        self.assertNonPass(_eval_with(drop), "TOM-03", "s0a_keydef_arm_not_executed")

    def test_f2_12_s3_actor1_two_samples_do_not_prove_continuity(self):
        def two(_m, bridge, _s):
            def fn(rows):
                keep = {1500.0, 2000.0}
                return [r for r in rows if not (r["row_kind"] == "act_sample" and r["subject_id"] == "actor_1"
                        and 1000.0 < float(r["take_dtsum_ms"]) < 2800.0 and float(r["take_dtsum_ms"]) not in keep)]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}", fn)
        self.assertNonPass(_eval_with(two), "TOM-02", "actor1_coverage_gap_in_1000_2800ms_window")

    def test_f2_13_s4_state_seq_all_ones_across_guardians_fails(self):
        def ones(_m, bridge, _s):
            for lab in ("guardb", "guardc1", "guardc2"):
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}",
                         lambda rows: [dict(r, aux_n=1) if r["row_kind"] == "take_state_recv" else r for r in rows])
            edit_ops(bridge, "take_cam_prep", lambda a: a.get("op") == "status",
                     lambda unp: unp["num"].update({"cli_state_seq": 1}))
        self.assertInformativeNonPass(_eval_with(ones), "TOM-07", "state_seq_not_positive_and_monotonic_in_epoch")

    def test_f2_14_s5_simultaneous_entries_must_be_temporally_correlated(self):
        def shift(_m, bridge, scen):
            for r in scen:
                if r.get("kind") == "stimulus" and r.get("take_id") == _tid("sim") and r.get("stim_type") in ("key_press", "key_hold"):
                    r["h_ms"] += 1000.0
            def fn(rows):
                for r in rows:
                    if r["row_kind"] in ("key_edge", "rpc_stop_sent"):
                        r["cli_tick_ms"] = float(r["cli_tick_ms"]) + 1000.0
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('sim')}", fn)
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('sim')}",
                     lambda rows: [dict(r, srv_tick_ms=float(r["srv_tick_ms"]) + 1000.0) if r["row_kind"] == "key_rpc" else r for r in rows])
        self.assertInformativeNonPass(_eval_with(shift), "TOM-07", "simultaneous_key_and_web_not_temporally_correlated")

    def test_f2_15_s7_inconsistent_terminal_pages_fail_integrity(self):
        def bad(_m, bridge, _s):
            # flip state of first job_read page of s1-r1 by editing its packed read payload
            done = {"n": 0}
            def fn2(unp):
                if done["n"] == 0:
                    unp["str"]["state"] = "failed"
                    done["n"] += 1
                return unp
            edit_ops(bridge, "job_read", lambda a: "take_srv_observe_start" in a.get("job", "") and "s1-r1" in a.get("job", ""), fn2)
        v = _eval_with(bad)
        self.assertEqual(v["exit_code"], 2, v)
        self.assertIn("job_pages_inconsistent_terminal_state", str(v.get("reasons") or v))

    def test_f2_16_s9_restart_is_causal_after_arm_and_observation(self):
        br = _build_core("peer_reiniciado_en_toma", "a1b2c3d4e5f60718", (0.0, 0.0, 0.0), False)["bridge"]
        ops, _j, _h, _p = s_toma_eval._reconstruct_ops_and_jobs(br)
        restarts = [o for o in ops if o["args_s"].get("op") == "restart_epoch"]
        arm = [o for o in ops if o["verb"] == "take_arm" and o["args_s"].get("take_id") == _tid("s1-r2")][0]
        self.assertGreater(restarts[0]["res_idx"], arm["res_idx"])
        def shifted(_m, bridge, _s):
            meta = {}
            for ev in bridge:
                if ev.get("ev") == "enq":
                    meta[ev["op_id"]] = wire.unpack_payload(ev["args"])["str"]
            for ev in bridge:
                if ev.get("ev") == "result" and meta.get(ev.get("op_id"), {}).get("op") == "restart_epoch":
                    ev["t_ms"] = float(ev["t_ms"]) + 2000.0
        self.assertNonPass(_eval_with(shifted, mutant="peer_reiniciado_en_toma"), "TOM-02",
                           "restart_epoch_without_causal_interrupted_take")

    def test_f2_17_s10_reevaluation_rejects_mixed_pbo_and_bad_nonce(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "ev"
            build_healthy_part(base / "run", op_nonce="0000000000000001")
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                build_healthy_part(base / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
            man_p = base / "mut-jitter_gt_100ms" / "manifest.json"
            man = gate_core.read_json(man_p)
            man["identity"]["pbo_sha256"] = "f" * 64
            gate_core.write_json(man_p, man)
            with self.assertRaises(AssertionError) as cm:
                self._reevaluate_gate_evidence(base, _evaluate)
            self.assertIn("mixed_parts", str(cm.exception))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "ev"
            build_healthy_part(base / "run", op_nonce="0000000000000001")
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                build_healthy_part(base / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
            pj = base / "mut-jitter_gt_100ms" / "part.json"
            info = gate_core.read_json(pj)
            info["op_nonce"] = "BAD"
            gate_core.write_json(pj, info)
            with self.assertRaises(AssertionError) as cm:
                self._reevaluate_gate_evidence(base, _evaluate)
            self.assertIn("missing_part", str(cm.exception))
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "ev"
            build_healthy_part(base / "run", op_nonce="0000000000000001")
            def flip(_m, bridge, _s):
                done = {"n": 0}
                def fn2(unp):
                    if done["n"] == 0:
                        unp["str"]["state"] = "failed"
                        done["n"] += 1
                edit_ops(bridge, "job_read",
                         lambda a: "take_srv_observe_start" in a.get("job", "") and "s1-r1" in a.get("job", ""), fn2)
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                if mname == "jitter_gt_100ms":
                    build_healthy_part(base / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}", post_mutate=flip)
                else:
                    build_healthy_part(base / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
            with self.assertRaises(AssertionError):
                self._reevaluate_gate_evidence(base, _evaluate)
        # Pin dependiente del evaluador: la parte con paginas inconsistentes es INCONCLUSO por esa regla.
        with tempfile.TemporaryDirectory() as tmp:
            pdir = build_healthy_part(Path(tmp) / "run", post_mutate=flip)
            v = _evaluate(pdir)
            self.assertEqual(v["exit_code"], 2, v)
            self.assertIn("job_pages_inconsistent_terminal_state", str(v.get("reasons") or v))

    def test_f2_18_c1_take_clock_scaled_fails_raw_contrast(self):
        def scale(_m, bridge, _s):
            for lab in ("s1-r1", "s1-r2", "s1-r3"):
                def arm(rows):
                    for r in rows:
                        r["take_dtsum_ms"] = round(float(r["take_dtsum_ms"]) * 1.15, 3)
                        r["dtsum_ms"] = round(float(r["dtsum_ms"]) * 1.15, 3)
                    return rows
                def srv(rows):
                    term = [r for r in rows if r["row_kind"] == "take_terminal"][0]
                    disp_tick = float(term["v2"]) - float(term["v3"])
                    for r in rows:
                        r["take_dtsum_ms"] = round(float(r["take_dtsum_ms"]) * 1.15, 3)
                        r["dtsum_ms"] = round(float(r["dtsum_ms"]) * 1.15, 3)
                        if r["row_kind"] == "take_terminal":
                            r["v3"] = round(float(r["v3"]) * 1.15, 3)
                        if r["row_kind"] == "act_sample" and r["subject_id"] == "actor_2" and float(r["srv_tick_ms"]) - disp_tick >= 4300.0:
                            r["v6"], r["v7"], r["v8"], r["v11"] = 1050.0, 44.0, 12.0, 1.0
                    return rows
                edit_job(bridge, f"job-take_arm-{_tid(lab)}", arm)
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", srv)
        self.assertNonPass(_eval_with(scale), "TOM-02", "take_dtsum_differs_from_raw_dtsum_or_tick")

    def test_f2_19_c3_gk07_prior_from_raw_not_arm_ready(self):
        def lie(_m, bridge, _s):
            # GK-07 real (salud cruda cae con allow=0) oculto tras un arm_ready que declara salud previa 0.
            edit_job(bridge, f"job-take_arm-{_tid('s1-r1')}",
                     lambda rows: [dict(r, v2=0.0) if r["row_kind"] == "arm_ready" else r for r in rows])
            def fn(rows):
                disp = min(int(r["srv_frame"]) for r in rows if r["row_kind"] == "act_sample")
                return [dict(r, v1=0.7) if (r["row_kind"] == "director_sample" and int(r["srv_frame"]) >= disp) else r for r in rows]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}", fn)
        # raw health dropped during protection: GK-07 must fire from raw readings, arm_ready lie cannot hide it
        v = _eval_with(lie)
        self.assertNotEqual(_verdict_checks(v)["TOM-04"]["status"], "pass", v)

    def test_f2_20_c4_deadman_without_restore_or_cues_cancelled_fails(self):
        def keep(_m, bridge, _s):
            for lab in ("cutnk", "cutaf"):
                def fn(rows):
                    tf = None
                    for r in rows:
                        if r["row_kind"] == "take_terminal":
                            r["v8"] = 0.0
                            tf = int(r["v1"])
                        if r["row_kind"] == "cleanup_done":
                            r["v3"] = 0.0
                    for r in rows:
                        if r["row_kind"] == "director_sample" and tf is not None and int(r["srv_frame"]) >= tf:
                            r["v3"] = 0.0
                    return rows
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", fn)
        self.assertInformativeNonPass(_eval_with(keep), "TOM-07", "deadman_allow_dmg_not_restored")

    def test_f2_21_c5_tom06_raw_effects_fail(self):
        base = 230000.0
        def roll(_m, bridge, _s):
            def obs(rows):
                for dx, sp in ((0.25, 1.5), (0.5, 1.5)):
                    rows.append(_make_srv_row(_sf(base + 810.0), base + 810.0, 810.0, 810.0, "act_sample", "actor_1",
                                              "parada:web", v1=102.0 + dx, v2=10.0, v3=104.0, v4=sp))
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s3a1')}", obs)
        self.assertNonPass(_eval_with(roll), "TOM-06", "rolled_after_stop_in_raw_rows")

    def test_f2_22_c6_reception_proves_emission_after_expiry(self):
        L = 210000.0
        def emit(_m, bridge, _s):
            def srv(rows):
                return [r for r in rows if r["row_kind"] != "rpc_emit"]
            def cli(rows):
                lf = max(int(r["cli_frame"]) for r in rows)
                for i, tt in enumerate((L + 3100.0, L + 3600.0)):
                    rows.append(_make_cli_row(lf + 1 + i, tt, tt - (L - 1000.0), tt - (L - 1000.0), "take_state_recv", "dir_main",
                                              ack_cur_epoch_n=1, ack_cur_take_id=_tid("cdrop1"), ack_cur_state="parada",
                                              ack_cur_origin="hombre_muerto", aux_n=3 + i))
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop1')}", srv)
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('cdrop1')}", cli)
        # Sin `rpc_emit` crudo no hay emision del servidor que contrastar: `missing`, nunca
        # `fail` por una recepcion comparada con el corte de otro peer (regla de relojes, r4).
        self.assertNonPass(_eval_with(emit), "TOM-06", "missing_rpc_emit_evidence_in_cut_window")

    def test_f2_23_c7_frozen_yaw_after_exit_is_not_look_response(self):
        def frozen(_m, bridge, _s):
            for lab in ("guarda", "guardb", "guardc1", "guardc2", "cutnk", "cutaf"):
                def fn(rows):
                    frames = sorted([r for r in rows if r["row_kind"] == "frame_sample"], key=lambda r: int(r["cli_frame"]))
                    fa = next((i for i, r in enumerate(frames) if int(r["sandbox_cam_active_b"]) == 1), 0)
                    for r in frames[fa:]:
                        if int(r["sandbox_cam_active_b"]) == 0:
                            r["cam_yaw_deg"] = 14.5
                    return rows
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}", fn)
        self.assertInformativeNonPass(_eval_with(frozen), "TOM-07", "look_response")

    def test_f2_24_c8_rejected_pending_and_retries_watched(self):
        def never(_m, bridge, _s):
            for lab in ("guardb", "guardc1", "guardc2"):
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}",
                         lambda rows: [dict(r, aux_n=int(r["aux_n"]) & ~4) if r["row_kind"] == "frame_sample" else r for r in rows])
        self.assertInformativeNonPass(_eval_with(never), "TOM-07", "rejected_pair_pending_not_open")

    def test_f2_25_c9_stale_notify_releasing_b_camera_fails_raw(self):
        def rel(_m, bridge, _s):
            stale = [ev for ev in bridge if ev.get("ev") == "enq" and ev.get("verb") == "take_cam_prep"
                     and wire.unpack_payload(ev["args"])["str"].get("op") == "deliver_stale_msg"]
            t_inj = float(stale[0]["t_ms"])
            def fn(rows):
                # release in the middle of B's running frames, then reactivate
                act = [r for r in rows if r["row_kind"] == "frame_sample" and int(r["sandbox_cam_active_b"]) == 1]
                for r in act[3:6]:
                    r.update(sandbox_cam_active_b=0, hud_hidden_b=0, quickbar_hide_flag_b=0, quickbar_widget_visible_b=1)
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('stb')}", fn)
        self.assertInformativeNonPass(_eval_with(rel), "TOM-07", "stale_notify_released_camera_of_take_b_in_raw_frames")

    def test_f2_26_c10_reload_not_anchored_between_export_and_s0b_fails(self):
        def norel(_m, bridge, scen):
            h2 = [i for i, r in enumerate(bridge) if r.get("ev") == "hello" and r.get("peer") == "client" and r.get("inst") == "cli-inst-2"]
            proto = dict(bridge[h2[0]])
            del bridge[h2[0]]
            for r in bridge:
                if r.get("inst") == "cli-inst-2":
                    r["inst"] = "cli-inst-1"
                if isinstance(r.get("args"), dict) and r["args"].get("inst") == "cli-inst-2":
                    r["args"]["inst"] = "cli-inst-1"
            for r in scen:
                if r.get("inst") == "cli-inst-2":
                    r["inst"] = "cli-inst-1"
            proto["t_ms"] = round(max(float(r["t_ms"]) for r in bridge) + 5.0, 3)
            bridge.append(proto)
        # N10: la recarga entre S0a y S0b es reasignacion, fuera de TOM-03.
        self.assertEqual(_verdict_checks(_eval_with(norel))["TOM-03"]["status"], "pass")

    def test_f2_27_c11_b6_extra_entity_survives_reset(self):
        def extra(_m, bridge, _s):
            seen = {"n": 0}
            def fn(unp):
                i = seen["n"]
                seen["n"] += 1
                if i in (1, 2):
                    unp["num"]["world_props_n"] = 5
            assert edit_ops(bridge, "act_observe", lambda a: True, fn) == 9
        self.assertNonPass(_eval_with(extra), "TOM-05", "b6_extra_entity_survives_reset")

    def test_f2_28_c12_web_stop_without_raw_order_fails(self):
        def drop(_m, bridge, _s):
            drop_ops(bridge, lambda v, a: v == "take_stop" and a.get("take_id", "").endswith("-r1") and "s1-" in a.get("take_id", ""))
        self.assertNonPass(_eval_with(drop), "TOM-02", "missing_raw_web_take_stop_order")

    def test_f2_29_c13_ui_negative_by_label_only_fails(self):
        def bad(_m, bridge, _s):
            def fn(rows):
                for r in rows:
                    if r["row_kind"] == "frame_sample":
                        r["aux_n"] = int(r["aux_n"]) | 4
                rows.append(_make_cli_row(99999, 241400.0, 400.0, 400.0, "cli_safety_exit", "x", aux_n=99999))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('nokeys')}", fn)
        self.assertInformativeNonPass(_eval_with(bad), "TOM-07", "s3b_ui_negative")

    def test_f2_30_c16_stage_negatives_fall_by_their_own_rule(self):
        # S1sel pattern
        def s1sel(_m, bridge, _s):
            def fn(rows):
                rec = [r for r in rows if r["row_kind"] == "go_recv"][0]
                for r in rows:
                    if r["row_kind"] == "go_deliver":
                        r["cli_tick_ms"] = rec["cli_tick_ms"]
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s1sel-r2')}", fn)
        self.assertNonPass(_eval_with(s1sel, s1_delays=(0.0, 130.0, 0.0)), "TOM-01", "s1sel_go_deliver_delay_pattern_invalid")
        # S2 HUD window
        def hud(_m, bridge, _s):
            def fn(rows):
                act = [r for r in rows if r["row_kind"] == "frame_sample" and r["sandbox_cam_active_b"] == 1]
                act[5]["hud_hidden_b"] = 0
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s2-r1')}", fn)
        self.assertNonPass(_eval_with(hud), "TOM-02", "S2_r1_hud_or_quickbar_not_hidden_in_window")
        # S3a broken prep accepted
        def broken(_m, bridge, _s):
            for ev in bridge:
                if ev.get("ev") == "result" and (ev.get("result") or {}).get("reason") == "actor_incapable":
                    ev["result"]["status"] = "done"
                    ev["result"]["reason"] = ""
        self.assertNonPass(_eval_with(broken), "TOM-06", "take_arm_accepted_broken_prep")
        # S3b UI counted
        def ui(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('nokeys')}",
                     lambda rows: [dict(r, aux_n=1) if r.get("detail") == "ignored_menu" else r for r in rows])
        self.assertInformativeNonPass(_eval_with(ui), "TOM-07", "s3b_ignored_key_counted_as_activation")
        # C17 en TOM-01: tick de cliente que retrocede dentro de la serie S1sel
        def backtick(_m, bridge, _s):
            def fn(rows):
                fs = sorted([r for r in rows if r["row_kind"] == "frame_sample"], key=lambda r: int(r["cli_frame"]))
                if len(fs) > 10:
                    fs[-1]["cli_tick_ms"] = float(fs[-2]["cli_tick_ms"]) - 5.0
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s1sel-r2')}", fn)
        self.assertNonPass(_eval_with(backtick, s1_delays=(0.0, 130.0, 0.0)), "TOM-01",
                           "S1sel_r2_non_monotonic_frame_ticks")
        # S3d procdup contaminated
        def pdup(_m, bridge, _s):
            jid = job_id_of(bridge, "take_cli_watch_start", _tid("pdup"), nth=1)
            edit_job(bridge, jid, lambda rows: rows + [_make_cli_row(_cf(496000.0), 496000.0, 0.0, 0.0, "rpc_stop_sent", _tid("pdup"), aux_n=2)])
        self.assertInformativeNonPass(_eval_with(pdup), "TOM-07", "procdup_new_epoch_take_contaminated_by_old_retry")

    def test_f2_31_c17_client_ticks_do_not_go_backwards_in_healthy(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdir = build_healthy_part(Path(tmp) / "run", s1_delays=(0.0, 130.0, 0.0))
            recs = f03_common.read_jsonl(pdir / "samples" / "bridge.jsonl")
            ops, jobs, _h, _p = s_toma_eval._reconstruct_ops_and_jobs(recs)
            for (inst, jid), j in jobs.items():
                if j["verb"] != "take_cli_watch_start":
                    continue
                fs = sorted([r for r in j["rows"] if r.get("row_kind") == "frame_sample"], key=lambda r: int(r["cli_frame"]))
                bad = [(a["cli_tick_ms"], b["cli_tick_ms"]) for a, b in zip(fs, fs[1:]) if float(b["cli_tick_ms"]) <= float(a["cli_tick_ms"])]
                self.assertEqual(bad, [], f"{jid}: {bad[:3]}")
        def backtick(_m, bridge, _s):
            def fn(rows):
                fs = sorted([r for r in rows if r["row_kind"] == "frame_sample"], key=lambda r: int(r["cli_frame"]))
                if len(fs) > 10:
                    fs[-1]["cli_tick_ms"] = float(fs[-2]["cli_tick_ms"]) - 5.0
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s1-r2')}", fn)
        self.assertNonPass(_eval_with(backtick), "TOM-01", "S1_r2_non_monotonic_frame_ticks")

    def test_f2_32_c18_ammo_type_must_be_fixture_melee_zombie(self):
        def ammo(_m, bridge, _s):
            for lab in ("s1-r1", "s1-r2", "s1-r3"):
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}",
                         lambda rows: [dict(r, state_or_origin="ZombieTest_NoExiste") if r["row_kind"] == "melee_hit" else r for r in rows])
        self.assertNonPass(_eval_with(ammo), "TOM-04", "melee_only_blocked_or_dummy_light")

    def test_f2b_01_c12_web_stop_order_required_in_s1c_too(self):
        # Sin orden take_stop cruda en S1c (serie no consumida por TOM-02 con canal rpc): nunca PASA.
        def drop(_m, bridge, _s):
            drop_ops(bridge, lambda v, a: v == "take_stop" and "-s1c-" in a.get("take_id", ""))
        self.assertNonPass(_eval_with(drop), "TOM-02", "S1c_r1_missing_raw_web_take_stop_order")

    def test_f2b_02_c8_rejected_pending_and_retries_sustained(self):
        # Conducta de la sana vieja: el pendiente se cerraba a los ~750 ms sin acuse ni ventana vencida.
        def close_early(_m, bridge, _s):
            for lab in ("guardb", "guardc1", "guardc2"):
                def fn(rows):
                    press = min(float(r["cli_tick_ms"]) for r in rows
                                if r["row_kind"] == "key_edge" and r["detail"] == "press_accepted")
                    return [dict(r, aux_n=int(r["aux_n"]) & ~4)
                            if r["row_kind"] == "frame_sample" and float(r["cli_tick_ms"]) > press + 760.0 else r
                            for r in rows]
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}", fn)
        self.assertInformativeNonPass(_eval_with(close_early), "TOM-07", "rejected_pair_pending_closed_without_ack_or_window")

    def test_f2b_03_honest_web_stop_at_2860ms_passes(self):
        # Parada web de S1 r1 a 2860 ms (3000 +/- 150 del brief): evidencia coherente, debe dar PASA.
        orig = _build_positive_take_rows

        def patched(fixture, take_id, stage, rep, base, **kw):
            if take_id.endswith("s1-r1"):
                kw["stim_offset"] = 2860.0
                kw["post_steps"] = 42
            return orig(fixture, take_id, stage, rep, base, **kw)

        globals()["_build_positive_take_rows"] = patched
        _CORE_CACHE.clear()
        try:
            verdict = _healthy_verdict()
        finally:
            globals()["_build_positive_take_rows"] = orig
            _CORE_CACHE.clear()
        self.assertEqual(verdict["exit_code"], 0, verdict)
        checks_by_id = {c["id"]: c["status"] for c in verdict["checks"]}
        self.assertEqual(checks_by_id.get("TOM-02"), "pass", verdict)

    # ---------------------------------------------------------------- ronda final3 (f3)
    @staticmethod
    def _f3_shift_clocks(d_srv, d_cli):
        """Desplaza coherentemente el reloj de tick de cada peer (script 20): pings, filas y escenario."""
        def d_of(peer):
            return d_srv if peer == "server" else d_cli

        def mutate(m, bridge, scen):
            ops = {}
            for ev in bridge:
                if ev.get("ev") == "enq":
                    ops[ev["op_id"]] = (ev.get("verb"), wire.unpack_payload(ev["args"])["str"])
            for ev in bridge:
                kind, peer = ev.get("ev"), ev.get("peer")
                if kind in ("poll", "keepalive") and isinstance(ev.get("tick_s"), (int, float)) and peer in ("server", "client"):
                    ev["tick_s"] = round(float(ev["tick_s"]) + d_of(peer) / 1000.0, 6)
                if kind != "result" or peer not in ("server", "client"):
                    continue
                res = ev.get("result") or {}
                for k in ("recv_ms", "done_ms"):
                    if isinstance(res.get(k), (int, float)):
                        res[k] = round(float(res[k]) + d_of(peer), 3)
                unp = _read_unp(ev)
                if unp is None:
                    continue
                verb, args = ops.get(ev.get("op_id"), (None, {}))
                num, job = unp["num"], unp["str"].get("job", "")
                jverb = None
                if verb == "job_read":
                    for v in ("take_arm", "take_srv_observe_start", "take_cli_watch_start"):
                        if job.startswith(f"job-{v}-"):
                            jverb = v
                if verb == "take_clock_ping":
                    for k in ("peer_tick_ms", "dtsum_ms", "last_ok_poll_ms"):
                        if k in num:
                            num[k] = float(num[k]) + d_of(peer)
                elif verb == "take_stop":
                    for k in ("srv_tick_ms", "dtsum_ms"):
                        if k in num:
                            num[k] = float(num[k]) + d_srv
                elif verb in ("take_scene_prep", "take_cam_prep") and args.get("op") == "status":
                    for k in ("last_ok_poll_ms", "term_tick_ms", "cli_state_recv_tick_ms"):
                        if k in num and float(num[k]) != 0.0:
                            num[k] = float(num[k]) + d_of(peer)
                elif jverb is not None:
                    dj = d_srv if jverb in ("take_arm", "take_srv_observe_start") else d_cli
                    for k in ("end_tick_ms", "onjobend_tick_ms", "released_tick_ms"):
                        if k in num and float(num[k]) > 0.0:
                            num[k] = float(num[k]) + dj
                    for r in unp["rows"]:
                        if jverb in ("take_arm", "take_srv_observe_start"):
                            r["srv_tick_ms"] = float(r["srv_tick_ms"]) + d_srv
                            r["dtsum_ms"] = float(r["dtsum_ms"]) + d_srv
                            rk = r.get("row_kind")
                            if rk in ("arm_ready", "go_sent"):
                                if rk == "go_sent":
                                    r["v2"] = float(r["v2"]) + d_srv
                                if float(r.get("v5", 0.0)) != 0.0:
                                    r["v5"] = float(r["v5"]) + d_srv
                                if float(r.get("v6", 0.0)) != 0.0:
                                    r["v6"] = float(r["v6"]) + d_cli
                            elif rk == "dispatch":
                                r["v2"] = float(r["v2"]) + d_srv
                            elif rk in ("take_terminal", "cleanup_done"):
                                r["v2"] = float(r["v2"]) + d_srv
                        else:
                            r["cli_tick_ms"] = float(r["cli_tick_ms"]) + d_cli
                            r["dtsum_ms"] = float(r["dtsum_ms"]) + d_cli
                else:
                    continue
                _repack(ev, unp)
            for r in scen:
                k = r.get("kind")
                if k == "clock_pair":
                    r["peer_tick_ms"] = float(r["peer_tick_ms"]) + d_of(r.get("peer"))
                elif k == "cut_window":
                    for f in ("last_ok_poll_tick_ms", "reconnect_poll_tick_ms"):
                        if r.get(f) is not None:
                            r[f] = float(r[f]) + d_of(r.get("peer"))
                elif k == "key_rejection":
                    r["srv_tick_ms"] = float(r["srv_tick_ms"]) + d_srv
                    r["cli_tick_ms"] = float(r["cli_tick_ms"]) + d_cli
        return mutate

    @staticmethod
    def _f3_compose(*fns):
        def mutate(m, bridge, scen):
            for f in fns:
                if f is not None:
                    f(m, bridge, scen)
        return mutate

    def test_f3_20_clock_shift_invariance_passes(self):
        for ds, dc in ((250000.0, 7777.0), (-300.0, -1500.0), (0.0, -1500.0), (500000.0, 1000000.0)):
            with self.subTest(d_srv=ds, d_cli=dc):
                self.assertEqual(_eval_with(self._f3_shift_clocks(ds, dc))["exit_code"], 0)

    def test_f3_21_frozen_look_with_advanced_client_clock_fails(self):
        def frozen(_m, bridge, _s):
            for lab in ("guarda", "guardb", "guardc1", "guardc2", "cutnk", "cutaf", "cdrop2"):
                def fn(rows):
                    frames = sorted([r for r in rows if r["row_kind"] == "frame_sample"], key=lambda r: int(r["cli_frame"]))
                    fa = next((i for i, r in enumerate(frames) if int(r["sandbox_cam_active_b"]) == 1), 0)
                    for r in frames[fa:]:
                        if int(r["sandbox_cam_active_b"]) == 0:
                            r["cam_yaw_deg"] = 14.5
                    return rows
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}", fn)
        self.assertInformativeNonPass(_eval_with(self._f3_compose(self._f3_shift_clocks(250000.0, 7777.0), frozen)), "TOM-07",
                           "missing_look_response_after_lease")

    def test_f3_22a_honest_state_after_reconnect_with_shifted_server_passes(self):
        L = 220000.0

        def honest(_m, bridge, _s):
            cut_end = [r["t_ms"] for r in bridge if r.get("ev") == "cut_end" and r.get("peer") == "server"
                       and L < r["t_ms"] < L + 5000.0][0]
            recon = min(r["t_ms"] for r in bridge if r.get("peer") == "server" and r.get("ev") in ("poll", "keepalive")
                        and r["t_ms"] > cut_end)
            t_cli = recon + 50.0
            # `aux_n` coherente con T6: el seq de este terminal es el de la siguiente
            # instantanea reconstruible (`guarda` rodando) menos las transiciones crudas
            # del epoch (`arm_ready`/`go_sent`/`take_terminal`) entre los dos.
            _trans = set()
            for _ev, _unp in _job_pages(bridge, "job-take_arm-") + _job_pages(bridge, "job-take_srv_observe_start-"):
                for _r in _unp["rows"]:
                    if _r.get("row_kind") in ("arm_ready", "go_sent"):
                        _trans.add((_r.get("subject_id"), _r.get("row_kind"), float(_r.get("srv_tick_ms", 0.0))))
                    elif _r.get("row_kind") == "take_terminal":
                        _trans.add((_r.get("subject_id"), _r.get("row_kind"), float(_r.get("v2", 0.0))))
            _term_tick = [t for (_t, _k, t) in _trans if _t == _tid("cdrop2") and _k == "take_terminal"][0]
            _guarda_go = [t for (_t, _k, t) in _trans if _t == _tid("guarda") and _k == "go_sent"][0]
            _guarda_seq = [int(_r["aux_n"]) for _ev, _unp in _job_pages(bridge, "job-take_cli_watch_start-")
                           for _r in _unp["rows"] if _r.get("row_kind") == "take_state_recv"
                           and _r.get("ack_cur_take_id") == _tid("guarda") and _r.get("ack_cur_state") == "rodando"][0]
            _seq_term = _guarda_seq - sum(1 for (_t, _k, t) in _trans if _term_tick < t <= _guarda_go)

            def fn(rows):
                rows.append(_make_cli_row(_cf(recon + 50.0), t_cli, t_cli - L, 0.0, "take_state_recv", "dir_main",
                                          ack_cur_epoch_n=1, ack_cur_take_id=_tid("cdrop2"), ack_cur_state="parada",
                                          ack_cur_origin="hombre_muerto", aux_n=_seq_term))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('cdrop2')}", fn)
        v = _eval_with(self._f3_compose(self._f3_shift_clocks(400.0, 0.0), honest))
        # Vector completo de checks, no solo TOM-06: el estimulo (aux_n=3) es coherente con la
        # secuencia T6 de la sana y ningun otro check puede caer por el.
        self.assertEqual(v["exit_code"], 0, v)
        for _cid in s_toma_eval.CHECK_IDS:
            self.assertEqual(_verdict_checks(v)[_cid]["status"], "pass", (_cid, v))

    def test_f3_22b_gesture_after_late_key_with_shifted_server_fails(self):
        L = 480000.0

        def gesture(_m, bridge, _s):
            t = L + 3500.0 - 1000.0

            def fn(rows):
                rows.append(_make_srv_row(_sf(L + 3500.0), t, t, 4500.0, "act_sample", "actor_2", "parada:hombre_muerto",
                                          v1=104.0, v2=10.0, v3=104.0, v5=1, v6=1050, v7=44, v8=12, v9=0, v10=0, v11=0))
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cutaf')}", fn)
        self.assertInformativeNonPass(_eval_with(self._f3_compose(self._f3_shift_clocks(-1000.0, 0.0), gesture)), "TOM-07",
                           "cut_after_new_effects_after_late_key_in_raw_rows")

    def test_f3_23_held_poll_1000ms_passes(self):
        def held(_m, bridge, _s):
            cut_idx = [i for i, r in enumerate(bridge) if r.get("ev") == "cut_start"]
            drop = set()
            for ci in cut_idx:
                peer = bridge[ci]["peer"]
                prev = [i for i in range(ci) if bridge[i].get("peer") == peer and bridge[i].get("ev") in ("poll", "keepalive")]
                last = prev[-1]
                Lv = float(bridge[last]["t_ms"])
                for i in prev[:-1]:
                    if float(bridge[i]["t_ms"]) > Lv - 1000.0:
                        drop.add(i)
                r = bridge[last]
                r["ev"] = "poll"
                r["held_ms"] = 1000.0
                r["tick_s"] = round((Lv - 1000.0) / 1000.0, 4)
                r.setdefault("op_ids", [])
            bridge[:] = [r for i, r in enumerate(bridge) if i not in drop]
        self.assertEqual(_eval_with(held)["exit_code"], 0)

    def test_f3_24_protection_at_arm_passes(self):
        def protect(_m, bridge, _s):
            for rep, pre in ((1, 1), (2, 0), (3, 1)):
                lab = f"s1-r{rep}"
                disp = {}

                def fix_arm(rows):
                    d = [r for r in rows if r["row_kind"] == "dispatch"][0]
                    disp["tick"], disp["frame"] = float(d["srv_tick_ms"]), int(d["v1"])
                    for r in rows:
                        if r["row_kind"] == "arm_ready":
                            r["srv_tick_ms"] = disp["tick"] - 200.0
                            r["srv_frame"] = disp["frame"] - 4
                            r["dtsum_ms"] = -50.0
                            r["take_dtsum_ms"] = -200.0
                    return rows
                edit_job(bridge, f"job-take_arm-{_tid(lab)}", fix_arm)

                def fix_obs(rows, disp=disp, pre=pre):
                    out = [r for r in rows if not (r["row_kind"] == "director_sample" and int(r["srv_frame"]) < disp["frame"])]
                    base = disp["tick"]
                    out.append(_make_srv_row(disp["frame"] - 5, base - 230.0, -80.0, -230.0, "director_sample", "director",
                                             "pre_go", v1=1.0, v2=1, v3=pre, v4=0))
                    for k in (4, 3, 2, 1):
                        t = -50.0 * k + 20.0
                        out.append(_make_srv_row(disp["frame"] - k, base + t, t + 150.0, t, "director_sample", "director",
                                                 "armada", v1=1.0, v2=1, v3=0, v4=0))
                    return out
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", fix_obs)
        v = _eval_with(protect)
        self.assertEqual(_verdict_checks(v)["TOM-04"]["status"], "pass", v)

    @staticmethod
    def _f3_move_web_order(tid_label, offset_ms):
        def mutate(_m, bridge, _s):
            ops = {}
            for ev in bridge:
                if ev.get("ev") == "enq" and ev.get("verb") == "take_stop":
                    ops[ev["op_id"]] = wire.unpack_payload(ev["args"])["str"].get("take_id", "")
            tid = _tid(tid_label)
            oid = [o for o, t in ops.items() if t == tid][0]
            res = [ev for ev in bridge if ev.get("ev") == "result" and ev.get("op_id") == oid][0]
            _num = _read_unp(res)["num"]
            if "srv_tick_ms" in _num:
                term_tick = float(_num["srv_tick_ms"])
            else:
                term_tick = float([r for _e, u in _job_pages(bridge, f"job-take_srv_observe_start-{tid}")
                                   for r in u["rows"] if r["row_kind"] == "take_terminal"][0]["v2"])
            t = term_tick + offset_ms
            for ev in bridge:
                if ev.get("op_id") == oid or (ev.get("ev") == "poll" and oid in (ev.get("op_ids") or [])):
                    k = ev.get("ev")
                    ev["t_ms"] = round(t + {"enq": -2.0, "poll": 0.0, "deliver": 0.0, "result": 1.0}[k], 3)
                    if k == "poll":
                        ev["tick_s"] = round(t / 1000.0, 4)
                        ev["frame"] = _sf(t)
                        ev["now_ms"] = ev["t_ms"]
                    if k == "result":
                        ev["result"]["recv_ms"] = round(t, 3)
                        ev["result"]["done_ms"] = round(t + 1.0, 3)
                        ev["result"]["frame_recv"] = _sf(t)
                        ev["result"]["frame_done"] = _sf(t) + 1
            bridge.sort(key=lambda r: r["t_ms"])
        return mutate

    def test_f3_25_web_order_1100ms_before_terminal_fails(self):
        mut = self._f3_compose(*[self._f3_move_web_order(lab, -1100.0) for lab in ("s1-r1", "s1-r2", "s1-r3")])
        self.assertNonPass(_eval_with(mut), "TOM-02")

    def test_f3_26_web_order_after_terminal_is_not_a_race(self):
        self.assertInformativeNonPass(_eval_with(self._f3_move_web_order("sim", 2000.0)), "TOM-07",
                           "simultaneous_key_and_web_not_temporally_correlated")

    def test_f3_27_stale_notify_releases_b_camera_without_reactivation_fails(self):
        def rel(_m, bridge, _s):
            def fn(rows):
                for r in rows:
                    if r["row_kind"] == "frame_sample" and float(r["cli_tick_ms"]) > 435960.0 \
                            and int(r["sandbox_cam_active_b"]) == 1:
                        r.update(sandbox_cam_active_b=0, hud_hidden_b=0, quickbar_hide_flag_b=0,
                                 quickbar_widget_visible_b=1, cam_yaw_deg=10.0)
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('stb')}", fn)
        self.assertInformativeNonPass(_eval_with(rel), "TOM-07", "stale_notify_released_camera_of_take_b_in_raw_frames")

    def test_f3_28_ui_negative_late_effect_frames_fail(self):
        def late(_m, bridge, _s):
            def fn(rows):
                frames = [r for r in rows if r["row_kind"] == "frame_sample"]
                last = max(frames, key=lambda r: int(r["cli_frame"]))
                f0, t0 = int(last["cli_frame"]), float(last["cli_tick_ms"])
                for k in (1, 2, 3):
                    rows.append(_make_cli_row(f0 + k, t0 + 100.0 * k, t0 + 100.0 * k - 241000.0,
                                              t0 + 100.0 * k - 241000.0, "frame_sample", "", sandbox_cam_active_b=0,
                                              hud_hidden_b=0, quickbar_hide_flag_b=0, quickbar_widget_visible_b=1,
                                              cam_yaw_deg=10.0, aux_n=4))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('nokeys')}", fn)
        self.assertInformativeNonPass(_eval_with(late), "TOM-07", "s3b_ui_negative_effect_after_key_in_raw_frames")

    def test_f3_29_rejected_arm_rolling_under_segment_observer_fails(self):
        def rolled(_m, bridge, _s):
            fix = gate_core.read_json(QA_DIR / "fixtures" / "s_toma_fixture.json")
            b2 = _SyntheticTraceBuilder(fix, "x", "y", op_nonce="feedfacecafe2901")
            b2.srv_inst, b2.cli_inst = "srv-inst-1", "cli-inst-2"
            b2.t_ms = 195000.0 + 1500.0
            tid = _tid("s3aobs")
            srv, cli = [], []
            t = 195000.0 + 20.0
            while t <= 195000.0 + 1600.0:
                srv.append(_make_srv_row(_sf(t), t, t - 195000.0, t - 195000.0, "act_sample", "actor_1", "rodando",
                                         v1=102.0 + 0.0015 * (t - 195000.0), v2=10.0, v3=104.0, v4=1.5))
                srv.append(_make_srv_row(_sf(t), t, t - 195000.0, t - 195000.0, "act_sample", "actor_2", "rodando",
                                         v1=104.0, v2=10.0, v3=104.0, v5=1, v6=1051, v7=13, v8=30, v9=0, v10=2, v11=0))
                t += 50.0
            t = 195000.0 + 30.0
            f = _cf(t)
            while t <= 195000.0 + 1600.0:
                cli.append(_make_cli_row(f, t, t - 195000.0, t - 195000.0, "frame_sample", "", sandbox_cam_active_b=1,
                                         hud_hidden_b=1, quickbar_hide_flag_b=1, quickbar_widget_visible_b=0, cam_yaw_deg=35.0))
                f += 1
                t += 88.0
            b2.emit_job_with_pages("server", "take_srv_observe_start", tid, SRV_NCOL, SRV_SCOL, srv)
            b2.emit_job_with_pages("client", "take_cli_watch_start", tid, CLI_NCOL, CLI_SCOL, cli)
            order = {id(r): i for i, r in enumerate(bridge)}
            order.update({id(r): len(bridge) + i for i, r in enumerate(b2.bridge_rows)})
            bridge[:] = sorted(bridge + b2.bridge_rows, key=lambda r: (r["t_ms"], order[id(r)]))
        self.assertNonPass(_eval_with(rolled), "TOM-06", "rejected_arm_rolled_in_raw_rows")

    def test_f3_30_take_clock_drift_14pct_fails(self):
        def drift_all(_m, bridge, _s):
            for lab in ("s1-r1", "s1-r2", "s1-r3"):
                arm_rows = [r for _e, u in _job_pages(bridge, f"job-take_arm-{_tid(lab)}") for r in u["rows"]]
                disp = float([r for r in arm_rows if r["row_kind"] == "dispatch"][0]["srv_tick_ms"])

                def drift(r, disp=disp):
                    t = float(r["srv_tick_ms"]) - disp
                    if t > 0:
                        r["take_dtsum_ms"] = round(t * 1.14, 3)
                        r["dtsum_ms"] = round(float(r["dtsum_ms"]) + 0.14 * t, 3)
                    if r["row_kind"] == "take_terminal":
                        r["v3"] = round((float(r["v2"]) - disp) * 1.14, 3)
                    return r
                edit_job(bridge, f"job-take_arm-{_tid(lab)}", lambda rows: [drift(r) for r in rows])
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", lambda rows: [drift(r) for r in rows])
        self.assertNonPass(_eval_with(drift_all), "TOM-02", "take_dtsum_differs_from_raw_dtsum_or_tick")

    def test_f3_31_old_epoch_cancelled_by_newer_epoch_passes(self):
        BASE, RK = 260000.0, 261500.0
        PRESS, FIRST = RK - 10.0, 260000.0 + 1620.0
        tid = _tid("guardb")

        def mut(_m, bridge, _s):
            def srv(rows):
                out = []
                for r in rows:
                    if r["row_kind"] == "key_rpc":
                        if int(r["v2"]) != 0:
                            continue
                        r["v1"] = 0.0
                    out.append(r)
                return out

            def cli(rows):
                out = []
                for r in rows:
                    if r["row_kind"] == "rpc_stop_sent" and int(r["aux_n"]) != 0:
                        continue
                    if r["row_kind"] == "frame_sample":
                        t = float(r["cli_tick_ms"])
                        bits = int(r["aux_n"]) & ~4
                        if PRESS <= t < FIRST:
                            bits |= 4
                        r["aux_n"] = bits
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{tid}", srv)
            edit_job(bridge, f"job-take_cli_watch_start-{tid}", cli)

            def st(unp):
                unp["num"]["srv_key_rpc_rejected_n"] = 1
                unp["num"]["srv_key_rpc_recv_n"] = 1
            edit_ops(bridge, "take_scene_prep", lambda a: a.get("op") == "status" and a.get("take_id") == tid, st)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f3_32_new_take_natural_end_passes(self):
        BASE2, tid = 495000.0, _tid("pdup")

        def mut(_m, bridge, _s):
            pages = _job_pages(bridge, f"job-take_srv_observe_start-{tid}")
            job_new = sorted({u["str"]["job"] for _e, u in pages})[-1]
            mk = _Mk(BASE2, tid)
            end = BASE2 + 4600.0

            def fn(rows):
                rows += mk.directors(BASE2 + 2500.0, BASE2 + 4500.0, step=500.0, allow=0)
                rows += mk.terminal(end, "terminada:fin", lease_age=120.0, allow_post=1, dtsum=4500.0)
                rows += mk.directors(end + 100.0, end + 300.0, step=100.0, allow=1, so="terminada:fin")
                return rows
            edit_job(bridge, job_new, fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f3_33_abort_test_order_stops_pass(self):
        def mut(_m, bridge, _s):
            for lab in ("s3a1", "s3a2", "s3a3"):
                tid = _tid(lab)

                def fn(rows):
                    for r in rows:
                        if r["row_kind"] in ("take_terminal", "cleanup_done") and r["state_or_origin"] == "parada:web":
                            r["state_or_origin"] = "parada:abort_test"
                    return rows
                edit_job(bridge, f"job-take_srv_observe_start-{tid}", fn)
                for ev in bridge:
                    if ev.get("ev") in ("enq", "deliver") and ev.get("verb") == "take_stop":
                        a = wire.unpack_payload(ev["args"])
                        if a["str"].get("take_id") == tid:
                            a["str"]["origin"] = "abort_test"
                            ev["args"] = wire.pack_payload(scalars_str=a["str"], scalars_num=a["num"])

                def rd(unp):
                    unp["str"]["take_origin"] = "abort_test"
                edit_ops(bridge, "take_stop", lambda a, tid=tid: a.get("take_id") == tid, rd)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "pass", v)
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)

    def test_f3_34_c1_retries_continue_into_c2_passes(self):
        RK_C1, BASE_C2 = 271500.0, 280000.0
        C1, C2 = _tid("guardc1"), _tid("guardc2")

        def mut(_m, bridge, _s):
            ns = [n for n in range(7, 80) if BASE_C2 + 100.0 <= RK_C1 + 250.0 * n <= BASE_C2 + 3000.0]
            mk = _Mk(BASE_C2, C2)

            def srv(rows):
                for n in ns:
                    rows.append(mk.S(RK_C1 + 250.0 * n + 10.0, "key_rpc", C1, "rejected", v1=1, v2=n, v3=1))
                return rows

            def cli(rows):
                for n in ns:
                    rows.append(mk.C(RK_C1 + 250.0 * n - 5.0, "rpc_stop_sent", C1, aux_n=n))
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{C2}", srv)
            edit_job(bridge, f"job-take_cli_watch_start-{C2}", cli)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f3_35_rejected_pending_never_open_fails(self):
        def mut(_m, bridge, _s):
            for lab in ("guardb", "guardc1", "guardc2"):
                def fn(rows):
                    out = []
                    for r in rows:
                        if r["row_kind"] == "rpc_stop_sent" and int(r["aux_n"]) >= 2:
                            continue
                        if r["row_kind"] == "frame_sample":
                            r["aux_n"] = int(r["aux_n"]) & ~4
                        out.append(r)
                    return out
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}", fn)
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}",
                         lambda rows: [r for r in rows if not (r["row_kind"] == "key_rpc" and int(r["v2"]) >= 2)])

                def st(unp):
                    unp["num"]["srv_key_rpc_rejected_n"] = 2
                    unp["num"]["srv_key_rpc_recv_n"] = 2
                edit_ops(bridge, "take_scene_prep",
                         lambda a, lab=lab: a.get("op") == "status" and a.get("take_id") == _tid(lab), st)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "rejected_pair_pending_not_open")

    def test_f3_37_state_seq_reset_per_take_fails(self):
        def mut(_m, bridge, _s):
            def fn(rows):
                return [dict(r, aux_n=1) if r["row_kind"] == "take_state_recv" else r for r in rows]
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('sim')}", fn)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "state_seq")

    def test_f3_38_gutted_common_time_replica_missing(self):
        def gut(_m, bridge, _s):
            for lab in [f"{s}-r{r}" for s in ("s1c", "s2c") for r in (1, 2, 3)]:
                edit_job(bridge, f"job-take_arm-{_tid(lab)}",
                         lambda rows: [r for r in rows if r["row_kind"] in ("arm_ready", "go_sent", "dispatch")])

                def srv(rows):
                    ds = [r for r in rows if r["row_kind"] == "director_sample"][:1]
                    return ds + [r for r in rows if r["row_kind"] in ("take_terminal", "cleanup_done")]
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", srv)
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}",
                         lambda rows: [r for r in rows if r["row_kind"] == "frame_sample"][:1])
        v = _eval_with(gut)
        self.assertIn(_verdict_checks(v)["TOM-01"]["status"], ("fail", "missing"), v)

    def test_f3_38_s1c_isolated_negative(self):
        def mut(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1c-r1')}",
                     lambda rows: [r for r in rows if r["row_kind"] != "take_terminal"])
        v = _eval_with(mut, s1_delays=(0.0, 130.0, 0.0))
        chk = _verdict_checks(v)["TOM-01"]
        self.assertEqual(chk["status"], "missing", v)
        self.assertEqual(chk["detail"], "S1c_r1_fallback_take_without_terminal", v)

    def test_f3_38_s2c_isolated_negative(self):
        def mut(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s2c-r1')}",
                     lambda rows: [r for r in rows if r["row_kind"] != "take_terminal"])
        v = _eval_with(mut, s1_delays=(0.0, 130.0, 0.0))
        chk = _verdict_checks(v)["TOM-01"]
        self.assertEqual(chk["status"], "missing", v)
        self.assertEqual(chk["detail"], "S2c_r1_fallback_take_without_terminal", v)

    def test_f3_04_sol4_actor2_execution_removed_fails(self):
        def mut(_m, bridge, _s):
            for lab in [f"{s}-r{r}" for s in ("s1sel", "s1c", "s2c") for r in (1, 2, 3)]:
                edit_job(bridge, f"job-take_arm-{_tid(lab)}",
                         lambda rows: [r for r in rows if not (r["row_kind"] == "dispatch" and r["subject_id"] == "actor_2")])
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}",
                         lambda rows: [r for r in rows if not (r["row_kind"] == "act_sample" and r["subject_id"] == "actor_2")])
        v = _eval_with(mut)
        self.assertIn(_verdict_checks(v)["TOM-01"]["status"], ("fail", "missing"), v)

    def test_f3_39_deadman_retained_with_declared_prior_zero_fails(self):
        def mut(_m, bridge, scen):
            for lab, case, L in (("cutnk", "cut_nokey", 460000.0), ("cutaf", "cut_after", 480000.0)):
                mk = _Mk(L - 1000.0, _tid(lab))

                def fn(rows, mk=mk, L=L):
                    rows.append(mk.S(L - 950.0, "director_sample", "director", "pre_go", v1=1.0, v2=1, v3=1, v4=0))
                    for r in rows:
                        if r["row_kind"] == "take_terminal":
                            r["v8"] = 0.0
                        if r["row_kind"] == "cleanup_done":
                            r["v3"] = 0.0
                        if r["row_kind"] == "director_sample" and r["state_or_origin"].startswith("parada"):
                            r["v3"] = 0.0
                    return rows
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", fn)
                for r in scen:
                    if r.get("kind") == "take_meta" and r.get("case_id") == case:
                        r["allow_dmg_pre_b"] = 0
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "deadman_allow_dmg_not_restored")

    def test_f3_40_melee_hit_at_1_5m_passes(self):
        def mut(_m, bridge, _s):
            for lab in ("s1-r1", "s1-r2", "s1-r3"):
                def fn(rows):
                    for r in rows:
                        if r["row_kind"] == "melee_hit":
                            r["v4"] = 1.5
                    return rows
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-04"]["status"], "pass", v)

    def test_f3_42_declared_look_reference_does_not_decide(self):
        def mut(_m, bridge, scen):
            for lab in ("s1-r1", "s1-r2", "s1-r3"):
                def fn(rows):
                    for r in rows:
                        if r["row_kind"] == "frame_sample" and int(r["sandbox_cam_active_b"]) == 0:
                            r["cam_yaw_deg"] = 10.0
                    return rows
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}", fn)
            for r in scen:
                if r.get("kind") == "take_meta" and r.get("take_id", "")[9:] in ("s1-r1", "s1-r2", "s1-r3"):
                    r["contemp_yaw_ref_deg"] = 5.5
        self.assertNonPass(_eval_with(mut), "TOM-02")

    def test_f3_43_audit_without_invented_csv_passes(self):
        def mut(_m, bridge, _s):
            def fn(unp):
                unp["str"].pop("unbound_keys_csv", None)
                unp["str"].pop("free_keys_csv", None)
            edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates", fn)
        self.assertEqual(_eval_with(mut)["exit_code"], 0)

    def test_f3_15_retail_without_pbo_hash_matches_aggregator(self):
        with tempfile.TemporaryDirectory() as tmp:
            # El helper equivale al agregador sobre un arbol completo: sana PASA y cada mutante su vector.
            ok = Path(tmp) / "ok"
            build_healthy_part(ok / "run", op_nonce="0000000000000001")
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                build_healthy_part(ok / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
            self._reevaluate_gate_evidence(ok, _evaluate)
            base = Path(tmp) / "ev"
            build_healthy_part(base / "run", op_nonce="0000000000000001")
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                build_healthy_part(base / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
            for part in [base / "run"] + [base / f"mut-{m}" for m in s_toma_mutants.EXPECTED_MUTANTS]:
                man_p = part / "manifest.json"
                man = gate_core.read_json(man_p)
                man["build"] = "retail"
                man["identity"]["build"] = "retail"
                man["identity"]["git_dirty"] = False
                man["identity"]["pbo_sha256"] = None
                gate_core.write_json(man_p, man)
                gate_core.write_json(part / "verdict.json", _evaluate(part))
            agg = f03_common.aggregate_spike(base, "S-toma")
            self.assertEqual(agg["exit_code"], 2, agg)
            self.assertIn("mixed_parts", agg["reasons"], agg)
            with self.assertRaises(AssertionError) as cm:
                self._reevaluate_gate_evidence(base, _evaluate)
            self.assertIn("mixed_parts", str(cm.exception))

    def test_f3_16_no_pulse_shift_ge_eps_is_missing(self):
        def mut(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "run_meta":
                    r["no_pulse_shift_deg"] = 1.0
        v = _eval_with(mut)
        chk = _verdict_checks(v)["TOM-02"]
        self.assertEqual(chk["status"], "missing", v)
        self.assertIn("no_pulse_shift", chk["detail"], v)

    # ---------------------------------------------------------------- 11 mutantes y agregado
    def _check_vector(self, mname, verdict, spec, tom07="pass"):
        """`tom07`: estado de TOM-07 en la parte sana. Es diagnostico y no decide (N20); el mutante no lo cambia."""
        self.assertEqual(verdict["exit_code"], 1, f"{mname}: {verdict}")
        self.assertEqual(verdict["verdict"], "FALLA")
        checks_by_id = {cid: c["status"] for cid, c in _verdict_checks(verdict).items()}
        must_fail = set(spec["must_fail_checks"])
        allowed_non_pass = spec.get("allowed_non_pass") or {}
        for cid in s_toma_eval.CHECK_IDS:
            st = checks_by_id[cid]
            if cid in must_fail:
                self.assertEqual(st, "fail", f"{mname} debia fallar {cid} (nunca missing): {verdict}")
            elif cid in allowed_non_pass:
                self.assertIn(st, ["pass"] + list(allowed_non_pass[cid]), f"{mname} {cid}: {verdict}")
            else:
                self.assertEqual(st, tom07 if cid == "TOM-07" else "pass", f"{mname} contamino {cid}={st}: {verdict}")

    def test_all_9_mutants_and_aggregate_spike(self):
        # N10 (brief:467): salen `retraso_lectura_tecla_gt_1s` y `go_tardio_reactiva_cam`.
        self.assertEqual(len(s_toma_mutants.EXPECTED_MUTANTS), 9)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            p_run = build_healthy_part(base / "run", op_nonce="0000000000000001")
            gate_core.write_json(p_run / "verdict.json", _evaluate(p_run))
            for idx, (mname, spec) in enumerate(s_toma_mutants.EXPECTED_MUTANTS.items(), start=2):
                with self.subTest(mutant=mname):
                    p_mut = build_healthy_part(base / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
                    verdict = _evaluate(p_mut)
                    self._check_vector(mname, verdict, spec)
                    gate_core.write_json(p_mut / "verdict.json", verdict)
            agg = f03_common.aggregate_spike(base, "S-toma")
            self.assertEqual(agg["exit_code"], 0, agg)
            self.assertEqual(agg["verdict"], "PASA")

    def test_mutants_table_declares_each_vector_without_overlap(self):
        for mname, spec in s_toma_mutants.EXPECTED_MUTANTS.items():
            self.assertEqual(spec["expected_exit_code"], 1)
            self.assertTrue(spec["must_fail_checks"])
            self.assertTrue(set(spec["must_fail_checks"]).isdisjoint(spec["allowed_non_pass"]), mname)
            for states in spec["allowed_non_pass"].values():
                self.assertTrue(set(states) <= {"fail", "missing"})

    # ---------------------------------------------------------------- INCONCLUSO (no son mutantes)
    def test_inconcluso_cases(self):
        def wide_clock(_m, bridge, scen):
            pairs = [r for r in scen if r.get("kind") == "clock_pair" and r["stage"] == "S1" and r["rep"] == 1 and r["peer"] == "server"]
            keys = {(p["peer_tick_ms"], p["peer_frame"]) for p in pairs}
            for ev in bridge:
                if ev.get("ev") != "result":
                    continue
                unp = _read_unp(ev)
                if unp and (unp["num"].get("peer_tick_ms"), unp["num"].get("peer_frame")) in keys:
                    ev["t_ms"] += 65.0
            for p in pairs:
                p["h_recv_ms"] += 65.0

        def no_pre_neg_a1(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}",
                     lambda rows: [r for r in rows if not (r["row_kind"] == "act_sample" and r["subject_id"] == "actor_1" and r["take_dtsum_ms"] < 0.0)])

        def dead_key(_m, bridge, _s):
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s2-r1')}", lambda rows: [r for r in rows if r["row_kind"] != "key_edge"])

        def uncalibrated_look(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "run_meta":
                    r["calib_step_deg"] = 0.5
                    r["eps_look_deg"] = 0.5

        def unobserved_pending_gesture(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}",
                     lambda rows: [dict(r, v9=0.0) if (r["row_kind"] == "act_sample" and r["subject_id"] == "actor_2") else r for r in rows])

        def gk07(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}",
                     lambda rows: [dict(r, v6=0.0, v7=0.5) if r["row_kind"] == "melee_hit" else r for r in rows])

        def melee_dummy_light(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}",
                     lambda rows: [dict(r, state_or_origin="Dummy_Light", v10=0.0) if r["row_kind"] == "melee_hit" else r for r in rows])

        def low_fps(_m, bridge, _s):
            def fn(rows):
                out = [r for r in rows if not (r["row_kind"] == "frame_sample" and r["sandbox_cam_active_b"] == 1
                                               and 1000.0 <= r["take_dtsum_ms"] < 1400.0)]
                frames = sorted([r for r in out if r["row_kind"] == "frame_sample" and r["cli_frame"] >= 0], key=lambda r: r["cli_frame"])
                prev = None
                for r in frames:
                    if prev is not None and r["cli_frame"] > prev + 1 and r["sandbox_cam_active_b"] == 1:
                        shift = r["cli_frame"] - prev - 1
                    else:
                        shift = 0
                    if shift:
                        for q in frames:
                            if q["cli_frame"] >= r["cli_frame"]:
                                q["cli_frame"] -= shift
                    prev = r["cli_frame"]
                return out
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s1-r1')}", fn)

        def short_post_stop_watch(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}",
                     lambda rows: [r for r in rows if not (r["row_kind"] == "act_sample" and r["subject_id"] == "actor_2" and r["take_dtsum_ms"] >= 4500.0)])

        def observer_capacity(_m, bridge, _s):
            for ev in bridge:
                if ev.get("ev") == "result":
                    ev["result"]["reason"] = "observer_capacity"
                    break

        def hello_build_mismatch(_m, bridge, _s):
            for ev in bridge:
                if ev.get("ev") == "hello":
                    ev["args"]["build"] = "retail"
                    break

        cases = [
            ("wide_clock", wide_clock, "TOM-01"),
            ("no_pre_neg_a1", no_pre_neg_a1, "TOM-01"),
            ("dead_key", dead_key, "TOM-02"),
            ("uncalibrated_look", uncalibrated_look, "TOM-02"),
            ("unobserved_pending_gesture", unobserved_pending_gesture, "TOM-02"),
            ("gk07_damage_with_allow_dmg_0", gk07, "TOM-04"),
            ("melee_dummy_light", melee_dummy_light, "TOM-04"),
            ("low_fps_cam_trace", low_fps, "TOM-05"),
            ("short_post_stop_watch", short_post_stop_watch, "TOM-02"),
            ("observer_capacity", observer_capacity, "TOM-01"),
            ("hello_build_mismatch", hello_build_mismatch, "TOM-01"),
        ]
        for name, mut_fn, expected_missing_cid in cases:
            with self.subTest(case=name):
                verdict = _eval_with(mut_fn)
                self.assertEqual(verdict["exit_code"], 2, f"{name}: {verdict}")
                self.assertEqual(verdict["verdict"], "INCONCLUSO")
                self.assertEqual(_verdict_checks(verdict)[expected_missing_cid]["status"], "missing", f"{name}: {verdict}")

    def test_anti_fabrication_zero_net_ids_and_copied_ids(self):
        def zero_net_id(_m, bridge, _s):
            edit_ops(bridge, "act_observe", lambda a: True,
                     lambda unp: [r.update({"net_id_low": 0, "net_id_high": 0}) for r in unp["rows"]])

        verdict = _eval_with(zero_net_id)
        self.assertEqual(verdict["exit_code"], 1, verdict)
        self.assertEqual(_verdict_checks(verdict)["TOM-05"]["status"], "fail")

        def copied_requested_ids(_m, bridge, _s):
            # el actor_id pedido se copia como observado pero con otra clase real: la correlacion con la fixture lo delata
            edit_ops(bridge, "act_observe", lambda a: True,
                     lambda unp: [r.update({"real_class": "SurvivorM_Other"}) for r in unp["rows"]])

        self.assertNonPass(_eval_with(copied_requested_ids), "TOM-05")

    # ---------------------------------------------------------------- BLOQ 16 (e2e que reevalua las evidencias)
    def _reevaluate_gate_evidence(self, ev_dir, evaluate_fn):
        """Reevalua lo que dejo el runner: la parte sana y cada mutante contra su vector; el `verdict.json` no cuenta.

        Los veredictos agregados se recalculan aqui: identidad comun de las partes y nonces unicos, como el
        agregador real (`mixed_parts`), sin mirar el veredicto final escrito por el runner."""
        ev = Path(ev_dir)
        run = ev / "run"
        parts = [run] + [ev / f"mut-{m}" for m in s_toma_mutants.EXPECTED_MUTANTS]
        for part in parts:
            self.assertTrue((part / "samples" / "bridge.jsonl").is_file(), f"{part}: sin samples/bridge.jsonl")
            self.assertTrue((part / "samples" / "scenario.jsonl").is_file(), f"{part}: sin samples/scenario.jsonl")
            self.assertGreater(len(f03_common.read_jsonl(part / "samples" / "bridge.jsonl")), 100, part)
        sigs, nonces = set(), set()
        for part in parts:
            man = gate_core.read_json(part / "manifest.json")
            ident = man.get("identity") or {}
            self.assertEqual(ident.get("build"), man.get("build"), f"mixed_parts: build de identidad != manifiesto en {part}")
            # Condiciones completas del consumidor comun (f03_common regla 2): identidad presente con
            # `git_head`, y en retail/diag arbol limpio y hash de PBO (y de producto si aplica).
            self.assertIsInstance(man.get("identity"), dict, f"mixed_parts: sin identidad en {part}")
            self.assertTrue(isinstance(ident.get("git_head"), str) and ident["git_head"].strip(),
                            f"mixed_parts: sin git_head en {part}")
            if ident.get("build") in ("retail", "diag"):
                self.assertIs(ident.get("git_dirty"), False, f"git_dirty: arbol sucio en {part}")
                self.assertTrue(ident.get("pbo_sha256"), f"mixed_parts: sin hash de PBO en {part}")
                if "S-toma" in getattr(gate_core, "PRODUCT_PBO_SPIKES", ()):
                    self.assertTrue(ident.get("product_pbo_sha256"), f"mixed_parts: sin hash de producto en {part}")
            sigs.add((
                ident.get("git_head"), ident.get("git_dirty"), ident.get("build"),
                json.dumps(ident.get("params"), sort_keys=True), ident.get("probe_stamp"),
                json.dumps(ident.get("peer_builds"), sort_keys=True),
                ident.get("pbo_sha256"), ident.get("product_pbo_sha256"), ident.get("oracle_commit"),
            ))
            pinfo = gate_core.read_json(part / "part.json") if (part / "part.json").is_file() else {}
            nonce = pinfo.get("op_nonce")
            self.assertTrue(isinstance(nonce, str) and re.fullmatch(r"[0-9a-f]{16}", nonce),
                            f"missing_part:{part.name}: op_nonce ausente o con formato invalido: {nonce!r}")
            self.assertNotIn(nonce, nonces, f"missing_part:{part.name}: nonce repetido")
            nonces.add(nonce)
        self.assertEqual(len(sigs), 1, f"mixed_parts: identidades distintas entre partes: {sigs}")
        v_run = evaluate_fn(run)
        self.assertEqual(v_run["exit_code"], 0, v_run)
        verdicts = {}
        for mname, spec in s_toma_mutants.EXPECTED_MUTANTS.items():
            v = evaluate_fn(ev / f"mut-{mname}")
            self._check_vector(mname, v, spec, tom07=_verdict_checks(v_run)["TOM-07"]["status"])
            verdicts[mname] = v
        return v_run, verdicts

    def test_neg_sol16_reevaluation_accepts_a_complete_tree_and_rejects_a_verdict_only_runner(self):
        with tempfile.TemporaryDirectory() as tmp:
            ok = Path(tmp) / "ok"
            build_healthy_part(ok / "run", op_nonce="0000000000000001")
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                build_healthy_part(ok / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
            self._reevaluate_gate_evidence(ok, _evaluate)

            forged = Path(tmp) / "forged"
            for part in ["run"] + [f"mut-{m}" for m in s_toma_mutants.EXPECTED_MUTANTS]:
                gate_core.write_json(forged / part / "verdict.json", {"verdict": "PASA", "exit_code": 0})
            with self.assertRaises(AssertionError):
                self._reevaluate_gate_evidence(forged, _evaluate)

            # samples presentes pero un verdict.json mentiroso: lo que cuenta es la reevaluacion
            liar = Path(tmp) / "liar"
            build_healthy_part(liar / "run", op_nonce="0000000000000001")
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                p = build_healthy_part(liar / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
                gate_core.write_json(p / "verdict.json", {"verdict": "FALLA", "exit_code": 1})
            gate_core.write_json(liar / "run" / "verdict.json", {"verdict": "PASA", "exit_code": 0})
            self._reevaluate_gate_evidence(liar, _evaluate)  # pasa porque la evidencia es buena, no por sus verdict.json

            # un mutante cuya evidencia es la sana: la reevaluacion lo detecta (no era FALLA)
            lazy = Path(tmp) / "lazy"
            build_healthy_part(lazy / "run", op_nonce="0000000000000001")
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                build_healthy_part(lazy / f"mut-{mname}", op_nonce=f"{idx:016x}")
            with self.assertRaises(AssertionError):
                self._reevaluate_gate_evidence(lazy, _evaluate)

    @staticmethod
    def _tee_bridge_registry(registry):
        """Registro INDEPENDIENTE del trafico del nucleo: copia cada evento que `QABridge` entrega a su sumidero."""
        real = f03_common.QABridge

        class _Tee(real):
            def __init__(self, *a, sink=None, **kw):
                def tee(row):
                    registry.append(json.loads(json.dumps(row)))
                    if sink is not None:
                        sink(row)
                super().__init__(*a, sink=tee, **kw)

        return _Tee

    def _assert_bridge_jsonl_equals_core_traffic(self, part_dir, registry):
        written = f03_common.read_jsonl(Path(part_dir) / "samples" / "bridge.jsonl")
        self.assertEqual([json.loads(json.dumps(r)) for r in written], registry,
                         "samples/bridge.jsonl no es el trafico que el nucleo vio: evidencia fabricada")

    def test_neg_sol16_fabricating_runner_is_detected_by_the_independent_core_traffic_registry(self):
        """Un runner que envuelve `PartContext` pero escribe un `bridge.jsonl` ajeno al trafico real es detectado.

        El testigo comun (`tests/e2e_witness.py`, instalado antes que el registro Tee, como en el e2e) respalda entera la
        traza honesta; tras la sustitucion ve los peers reales (sin `no_peer_process`) y filas que el bridge nunca emitio
        (`unwitnessed_row`)."""
        import argparse
        from unittest import mock

        registry: list = []
        args = argparse.Namespace(build="offline", both=True, ttl_ms=gate_core.DEFAULT_TTL_MS, retry_ms=gate_core.DEFAULT_RETRY_MS,
                                  lease_ms=gate_core.DEFAULT_LEASE_MS, hold_ms=gate_core.DEFAULT_HOLD_MS, seed=gate_core.DEFAULT_SEED,
                                  peer_timeout=20.0, pbo=None, fault=None)
        tee = self._tee_bridge_registry(registry)
        with tempfile.TemporaryDirectory() as tmp, e2e_witness.Witness() as witness, mock.patch.object(f03_common, "QABridge", tee):
            base = Path(tmp) / "ev"
            with f03_common.PartContext(base_dir=base, part_name="run", spike_id="S-toma", args=args, argv=[]) as ctx:
                self.assertIsNone(ctx.startup_reason)
            honest = base / "run"
            self._assert_bridge_jsonl_equals_core_traffic(honest, registry)  # el trafico real de un runner honesto coincide
            honest_problems = witness.verify(base, min_resolved_ops=0)  # sin ordenes: solo hello y polls de los peers
            self.assertEqual(honest_problems, [], f"testigo comun sobre la traza honesta: {honest_problems[:5]!r}")
            # el runner fabricador sustituye la traza por la sintetica y deja un verdict.json optimista
            fab = build_healthy_part(Path(tmp) / "fab" / "run")
            shutil_copy = (fab / "samples" / "bridge.jsonl").read_bytes()
            (honest / "samples" / "bridge.jsonl").write_bytes(shutil_copy)
            with self.assertRaises(AssertionError):
                self._assert_bridge_jsonl_equals_core_traffic(honest, registry)
            fab_problems = witness.verify(base)
            fab_codes = {p.code for p in fab_problems}
            self.assertIn("unwitnessed_row", fab_codes, fab_problems[:5])
            self.assertNotIn("no_peer_process", fab_codes, fab_problems[:5])
            gate_core.write_json(honest / "verdict.json", {"verdict": "PASA", "exit_code": 0})
            with self.assertRaises(AssertionError):  # y su `verdict.json` tampoco sobrevive a la reevaluacion
                self._reevaluate_gate_evidence(base, _evaluate)

    def test_e2e_m1_gate_spike_s_toma_offline(self):
        """Punta a punta contra `m1_gate.py spike S-toma --both --build offline --evidence`; reevalua lo que deja el runner.

        Ademas, el testigo comun (`tests/e2e_witness.py`, instalado durante toda la corrida) exige que cada fila de
        `bridge.jsonl` de cada parte salga de ordenes encoladas de verdad, de HTTP servido por socket y de la traza de los
        procesos peer. Con el esqueleto falla antes, en rc == 2.

        Las partes son independientes y van en tiempo real (~8 min cada una): cada una corre en su proceso, con su
        testigo y su registro (`_e2e_gate_part`), `DSBX_E2E_JOBS` a la vez (5 por defecto). Aqui se juntan y se
        agregan con el mismo `aggregate_spike` del gate. `DSBX_E2E_KEEP=<carpeta nueva>` conserva la evidencia."""
        import contextlib
        import os
        import shutil
        import subprocess
        from concurrent.futures import ThreadPoolExecutor

        parts = ["run"] + [f"mut-{m}" for m in s_toma_mutants.EXPECTED_MUTANTS]
        jobs = max(1, int(os.environ.get("DSBX_E2E_JOBS", "5")))
        keep = os.environ.get("DSBX_E2E_KEEP", "")
        with contextlib.nullcontext(keep) if keep else tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "s_toma_e2e"
            out_dir.mkdir(parents=True)

            def launch(part):
                res = Path(tmp) / f"{part}.json"
                proc = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--e2e-part", part, str(Path(tmp) / f"w-{part}"), str(res)],
                                      cwd=QA_DIR.parent, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
                return part, res, proc

            with ThreadPoolExecutor(jobs) as pool:
                done = list(pool.map(launch, parts))
            for part, res, proc in done:
                self.assertTrue(res.is_file(), f"{part}: la parte no termino (rc {proc.returncode}): {proc.stderr[-1500:]}")
                out = gate_core.read_json(res)
                # las trazas son el trafico que el nucleo vio, no un fichero escrito aparte
                self.assertGreater(out["registry_n"], 1000, part)
                self.assertEqual(out["unseen_rows_n"], 0, f"{part}: filas de bridge.jsonl que el nucleo nunca vio")
                # testigo comun: las filas salen de ordenes encoladas, HTTP por socket y trazas de los peers
                self.assertEqual(out["problems"], [], f"{part}: testigo comun de los e2e")
                shutil.move(str(Path(tmp) / f"w-{part}" / part), str(out_dir / part))
            rc = f03_common.aggregate_spike(out_dir, "S-toma")["exit_code"]
            verdict = gate_core.read_json(out_dir / "verdict.json")
            self.assertEqual(rc, 0, f"m1_gate spike S-toma offline debe terminar en PASA (exit 0): {verdict['reasons']}")
            self.assertEqual(verdict["verdict"], "PASA")
            self.assertEqual(verdict["exit_code"], 0)
            # lo que dice el runner no cuenta: se reevaluan las evidencias de la sana y de cada mutante
            self._reevaluate_gate_evidence(out_dir, s_toma_eval.evaluate)

    # ---------------------------------------------------------------- testigo comun por m1_gate (NO e2e: deben pasar)
    def _gate_with_stand_in_runner(self, runner, out_dir, registry):
        """`m1_gate.main` envuelto como el e2e (testigo comun y registro Tee) con `s_toma_run` sustituido en `sys.modules`
        por `runner`. Solo se toca esa clave, que se restaura al salir. Devuelve (rc, testigo)."""
        import types
        from unittest import mock

        stand_in = types.ModuleType("s_toma_run")
        stand_in.SPIKE_ID = "S-toma"
        stand_in.run = runner
        tee = self._tee_bridge_registry(registry)
        prev = sys.modules.get("s_toma_run")
        sys.modules["s_toma_run"] = stand_in
        try:
            with e2e_witness.Witness() as witness, mock.patch.object(f03_common, "QABridge", tee):
                rc = m1_gate.main(["spike", "S-toma", "--both", "--build", "offline", "--evidence", str(out_dir)])
        finally:
            if prev is None:
                sys.modules.pop("s_toma_run", None)
            else:
                sys.modules["s_toma_run"] = prev
        return rc, witness

    def test_neg_witness_fabricating_runner_without_peers_is_caught_through_m1_gate(self):
        """Fabricante sin peers: `s_toma_run` sustituido en `sys.modules` por un runner que escribe a mano la evidencia
        sana (la parte sana y los 11 mutantes, con `verdict.json` PASA) sin `PartContext` ni peers. Por `m1_gate.main`
        aparenta exito y su arbol supera la reevaluacion del oraculo (fuentes sinteticas), pero el testigo comun, instalado
        durante la corrida como en el e2e, no ve ningun peer real (`no_peer_process`) ni fila emitida por el bridge
        (`unwitnessed_row`)."""

        def fabricated(args, evidence, argv):
            ev = Path(evidence)
            build_healthy_part(ev / "run", op_nonce="0000000000000001")
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                build_healthy_part(ev / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
            gate_core.write_json(ev / "verdict.json", {"verdict": "PASA", "exit_code": 0})
            return 0

        registry: list = []
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "s_toma_fabricated"
            rc, witness = self._gate_with_stand_in_runner(fabricated, out_dir, registry)
            self.assertEqual(rc, 0, "el fabricador aparenta exito")
            self.assertEqual(gate_core.read_json(out_dir / "verdict.json")["verdict"], "PASA")
            self._reevaluate_gate_evidence(out_dir, _evaluate)  # la evidencia es sana: la reevaluacion no lo para
            self.assertEqual(registry, [], "el fabricador no abre ningun bridge")
            problems = witness.verify(out_dir)
            self.assertTrue(problems, "el testigo comun deberia detectar al fabricador")
            codes = {p.code for p in problems}
            self.assertIn("no_peer_process", codes, problems[:5])
            self.assertIn("unwitnessed_row", codes, problems[:5])

    def test_witness_control_honest_stand_in_runner_passes_the_e2e_wrapping(self):
        """Control del testigo comun: con el testigo y el registro Tee instalados como en el e2e, un runner de prueba
        honesto que abre un `PartContext` real, manda `qa_echo` a los dos peers y corta el enlace del server deja una
        evidencia que el testigo acepta entera. Prueba que lo que el e2e exige al testigo se puede cumplir a traves de este
        envoltorio; con el esqueleto, el e2e falla antes de llegar al testigo."""
        seen: dict = {"startup": "sin_contexto", "cut_end": False, "statuses": []}

        def honest(args, evidence, argv):
            with f03_common.PartContext(base_dir=Path(evidence), part_name="run", spike_id="S-toma", args=args, argv=argv) as ctx:
                seen["startup"] = ctx.startup_reason
                for peer in ctx.required_peers():
                    seen["statuses"].append(f03_common.issue_one(ctx, peer, "qa_echo").status)
                ctx.bridge.cut("server", 600)
                ev = ctx.bridge.wait_event(lambda e: e.get("ev") == "cut_end" and e.get("peer") == "server", 8000)
                seen["cut_end"] = ev is not None
                seen["statuses"].append(f03_common.issue_one(ctx, "server", "qa_echo").status)
            return 2

        registry: list = []
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "s_toma_witness_control"
            _rc, witness = self._gate_with_stand_in_runner(honest, out_dir, registry)
            self.assertIsNone(seen["startup"], seen)
            self.assertTrue(seen["cut_end"], seen)
            self.assertEqual(seen["statuses"], ["done", "done", "done"], seen)
            self._assert_bridge_jsonl_equals_core_traffic(out_dir / "run", registry)
            problems = witness.verify(out_dir, min_resolved_ops=3)
            self.assertEqual(problems, [], f"testigo comun sobre trafico honesto: {problems[:5]!r}")

    def test_random_take_prefix_stays_out_of_the_common_identity(self):
        """Con el prefijo aleatorio en `params`, dos partes sanas daban siempre `mixed_parts`."""
        from unittest import mock

        import s_toma_run

        seen = []
        for prefix in ("aaaaaaaa-", "bbbbbbbb-"):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
                    f03_common.PartContext, "finalize_manifest", lambda _self: {"identity": {"params": {"seed": 1}}}):
                ctx = object.__new__(s_toma_run.STomaPartContext)
                ctx.exp_stamp, ctx.fixture_sha256, ctx.take_prefix, ctx.part_dir = EXP_STAMP, "f" * 64, prefix, Path(tmp)
                seen.append(ctx.finalize_manifest()["identity"]["params"])
        self.assertEqual(seen[0], seen[1])

    # ---------------------------------------------------------------- T13 contra el peer falso (BLOQ 9)
    def test_e2e_t13_expired_lease_on_fake_peers_blocks_every_take_effect(self):
        """E1.7/T13 con los DOS peers falsos reales, lease propio de 3000 ms y la emision medida en SU reloj.

        Con el lease vencido quedan bloqueados el GO, las ordenes de actor, las cues, los RPC de S-toma y el movimiento
        de la camara; la limpieza de seguridad corre una vez y los dos observadores `continue` siguen observando sin
        emitir. Con el contexto cerrado, el testigo comun (`tests/e2e_witness.py`) respalda cada fila de `bridge.jsonl`.
        Falla mientras `fake_ext_take.py` sea un esqueleto (no entiende los verbos `take_*`)."""
        import argparse

        args = argparse.Namespace(build="offline", both=True, ttl_ms=gate_core.DEFAULT_TTL_MS, retry_ms=gate_core.DEFAULT_RETRY_MS,
                                  lease_ms=gate_core.DEFAULT_LEASE_MS, hold_ms=gate_core.DEFAULT_HOLD_MS, seed=gate_core.DEFAULT_SEED,
                                  peer_timeout=20.0, pbo=None, fault=None)
        self.assertEqual(gate_core.DEFAULT_LEASE_MS, 3000)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "ev"
            # El testigo entra ANTES que el contexto: parchea la clase PartContext real que se instancia dentro.
            with e2e_witness.Witness() as witness, f03_common.PartContext(base_dir=base, part_name="run", spike_id="S-toma", args=args, argv=[]) as ctx:
                self.assertIsNone(ctx.startup_reason)

                def call(peer, verb, s=None, n=None):
                    out = f03_common.issue_one(ctx, peer, verb, wire.pack_payload(scalars_str=s, scalars_num=n))
                    self.assertEqual(out.status, "done", f"{peer} {verb}: {out.status}/{out.reason}")
                    return out

                tid = "1a2b3c4d-t13"
                call("server", "take_scene_prep", {"op": "apply", "take_id": tid}, {"director_allow_dmg_pre_b": 1, "actor_capable_b": 1,
                                                                                  "director_present_b": 1, "spawn_infected_b": 1})
                call("client", "take_cam_prep", {"op": "load_path", "take_id": tid, "path_hash": "b6_cam_v1_8f3a1c"})
                obs_s = call("server", "take_srv_observe_start", {"take_id": tid}, {"watch_ms": 30000})
                obs_c = call("client", "take_cli_watch_start", {"take_id": tid}, {"watch_ms": 30000})
                # El GO queda debido de verdad (no a 1e9): solo el lease vencido puede bloquear sus efectos.
                arm = call("server", "take_arm", {"take_id": tid, "mode": "common_time"}, {"sched_srv_tick_ms": 1.0, "sched_cli_tick_ms": 1.0})
                for peer in ("server", "client"):
                    ctx.bridge.cut(peer, 3600)
                ev = ctx.bridge.wait_event(lambda e: e.get("ev") == "cut_end" and e.get("peer") == "client", 8000)
                self.assertIsNotNone(ev)
                # Los watches se paran antes de paginarlos y el terminal del nucleo puede ser `failed/lease_expired`.
                for peer, obs in (("server", obs_s), ("client", obs_c)):
                    f03_common.issue_one(ctx, peer, "job_stop", wire.pack_payload({"job": obs.payload["str"]["job"]}))
                st = f03_common.read_job_pages(ctx, "server", arm.payload["str"]["job"])
                self.assertIn(st["state"], ("stopped", "failed"), st)
                if st["state"] == "failed":
                    self.assertEqual(st["reason"], "lease_expired", st)
                rows_arm = st["rows"]
                # S8: common_time envia el GO al armar (brief:117), con el lease aun vigente: esa emision
                # anterior al vencimiento es legitima. Lo prohibido es todo efecto con tick posterior al
                # vencimiento acreditado por el poll crudo de cada peer.
                _polls0 = {p: [e for e in ctx.bridge.events if e.get("peer") == p and e.get("ev") in ("poll", "keepalive") and e.get("http") == 200]
                           for p in ("server", "client")}
                _cuts0 = {e["peer"]: e["t_ms"] for e in ctx.bridge.events if e.get("ev") == "cut_start"}
                _expire_srv = [e for e in _polls0["server"] if e["t_ms"] <= _cuts0["server"]][-1]["tick_s"] * 1000.0 + 3000.0
                self.assertFalse(
                    [r for r in rows_arm if r["row_kind"] in ("go_sent", "dispatch") and float(r.get("srv_tick_ms", r.get("v2", 0.0))) > _expire_srv],
                    rows_arm)
                rows_s = f03_common.read_job_pages(ctx, "server", obs_s.payload["str"]["job"])["rows"]
                rows_c = f03_common.read_job_pages(ctx, "client", obs_c.payload["str"]["job"])["rows"]
                polls = {p: [e for e in ctx.bridge.events if e.get("peer") == p and e.get("ev") in ("poll", "keepalive") and e.get("http") == 200]
                         for p in ("server", "client")}
                cuts = {e["peer"]: e["t_ms"] for e in ctx.bridge.events if e.get("ev") == "cut_start"}
                for peer, rows, tick_key in (("server", rows_s, "srv_tick_ms"), ("client", rows_c, "cli_tick_ms")):
                    last_ok = [e for e in polls[peer] if e["t_ms"] <= cuts[peer]][-1]["tick_s"] * 1000.0
                    # `tick_s` es el envio del poll; el lease se renueva al recibir la respuesta, que el peer sella
                    # en `recv_ms` de la orden entregada (~35 ms despues en reposo, mas de 50 con carga).
                    last_ok = max([last_ok] + [float((e.get("result") or {}).get("recv_ms") or 0.0) for e in ctx.bridge.events
                                               if e.get("peer") == peer and e.get("ev") == "result" and e["t_ms"] <= cuts[peer]])
                    expire = last_ok + 3000.0
                    after = [r for r in rows if r[tick_key] > expire]
                    self.assertTrue(after, f"el observador `continue` del {peer} dejo de observar al vencer el lease")
                    self.assertFalse([r for r in after if r["row_kind"] in ("go_sent", "dispatch", "rpc_stop_sent")], peer)
                    self.assertFalse([r for r in after if r["row_kind"] == "rpc_emit" and r["v2"] == 1], peer)
                    self.assertFalse([r for r in after if r["row_kind"] == "frame_sample" and r["sandbox_cam_active_b"] == 1 and r[tick_key] > expire + 50.0], peer)
                self.assertEqual(sum(1 for r in rows_s if r["row_kind"] == "cleanup_done"), 1)
                self.assertEqual(sum(1 for r in rows_c if r["row_kind"] == "cli_safety_exit"), 1)
            # Testigo comun, con el contexto ya cerrado (peers parados y su traza copiada): cada fila de bridge.jsonl salio
            # de una orden encolada, de HTTP servido por socket o del corte, y casa con la traza de los peers.
            problems = witness.verify(base)
            self.assertEqual(problems, [], f"testigo comun de los e2e ({len(problems)}): {problems[:5]!r}")

    # ---------------------------------------------------------------- ronda final4 (f4)
    @staticmethod
    def _f4_cam_kept(label, L):
        def mut(_m, bridge, _s):
            def fn(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") == "cli_safety_exit":
                        r = dict(r, cli_tick_ms=L + 3460.0, take_dtsum_ms=3460.0)
                        out.append(r)
                        continue
                    if r.get("row_kind") == "frame_sample" and L + 3030.0 < float(r["cli_tick_ms"]) <= L + 3450.0:
                        r = dict(r, sandbox_cam_active_b=1, hud_hidden_b=1, quickbar_hide_flag_b=1,
                                 quickbar_widget_visible_b=0)
                    out.append(r)
                last = max(int(r["cli_frame"]) for r in out if r.get("row_kind") == "frame_sample")
                for k, t in enumerate((L + 3470.0, L + 3560.0, L + 3650.0)):
                    out.append(_make_cli_row(last + 1 + k, t, t - (L - 1000.0), t - (L - 1000.0), "frame_sample", "",
                                             sandbox_cam_active_b=0, hud_hidden_b=0, quickbar_hide_flag_b=0,
                                             quickbar_widget_visible_b=1, cam_yaw_deg=14.5, aux_n=0))
                ex = [r for r in out if r.get("row_kind") == "cli_safety_exit"][0]
                ex["aux_n"] = last + 1
                ex["cli_frame"] = last
                out.sort(key=lambda r: (int(r["cli_frame"]), float(r["cli_tick_ms"])))
                return out
            edit_job(bridge, f"job-take_cli_watch_start-{_tid(label)}", fn)
        return mut

    def test_f4_01a_lease_violation_with_client_clock_shifted_fails(self):
        # Reproductor 44 B: violacion del lease del cliente con su reloj -5000 ms (F0.3-0:631).
        mut = self._f3_compose(self._f4_cam_kept("cutnk", 460000.0), self._f3_shift_clocks(0.0, -5000.0))
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "client_kept_sandbox_cam_active_with_expired_lease")

    def test_f4_01b_lease_violation_with_server_clock_shifted_fails(self):
        # Variante 44 D en otra etapa (cutaf): TAKE_STATE emitido tras vencer el lease del servidor.
        def emit_after(_m, bridge, _s):
            def fn(rows):
                t = 480000.0 + 3400.0
                rows.append(_make_srv_row(_sf(t), t, t - 479000.0, t - 479000.0, "rpc_emit", "TAKE_STATE", "sent",
                                          v1=2900.0, v2=1))
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cutaf')}", fn)
        mut = self._f3_compose(emit_after, self._f3_shift_clocks(-5000.0, 0.0))
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "server_emitted_rpc_with_expired_lease")

    def test_f4_01c_lease_violation_in_cutaf_with_client_shifted_fails(self):
        mut = self._f3_compose(self._f4_cam_kept("cutaf", 480000.0), self._f3_shift_clocks(0.0, -9000.0))
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "client_kept_sandbox_cam_active_with_expired_lease")

    def test_f4_01d_shifted_healthy_clocks_pass(self):
        # Control honesto del 44: la sana desplazada sigue en PASA (invariancia V4).
        v = _eval_with(self._f3_shift_clocks(0.0, -5000.0))
        self.assertEqual(v["exit_code"], 0, v)

    def test_f4_01e_take_clock_40ms_behind_wall_passes(self):
        # Reproductor 56 (honesto): Σtimeslice 40 ms por detras de la pared desde 1500 ms.
        def clamp(_m, bridge, _s):
            arm = [r for _e, u in _job_pages(bridge, f"job-take_arm-{_tid('s1-r1')}") for r in u["rows"]]
            disp = [float(r["srv_tick_ms"]) for r in arm if r.get("row_kind") == "dispatch"][0]

            def fn(rows):
                for r in rows:
                    if float(r["srv_tick_ms"]) >= disp + 1500.0:
                        r["dtsum_ms"] = float(r["dtsum_ms"]) - 40.0
                        r["take_dtsum_ms"] = float(r["take_dtsum_ms"]) - 40.0
                return rows
            for v in ("take_arm", "take_srv_observe_start"):
                edit_job(bridge, f"job-{v}-{_tid('s1-r1')}", fn)
        v = _eval_with(clamp)
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "pass", v)

    def test_f4_01f_take_clock_20ms_behind_wall_after_stop_passes(self):
        # Variante de Sol N2: -20 ms acumulados tras el stop, propagados coherentemente.
        def clamp(_m, bridge, _s):
            arm = [r for _e, u in _job_pages(bridge, f"job-take_arm-{_tid('s1-r2')}") for r in u["rows"]]
            disp = [float(r["srv_tick_ms"]) for r in arm if r.get("row_kind") == "dispatch"][0]

            def fn(rows):
                for r in rows:
                    if float(r["srv_tick_ms"]) >= disp + 1500.0:
                        r["dtsum_ms"] = float(r["dtsum_ms"]) - 20.0
                        r["take_dtsum_ms"] = float(r["take_dtsum_ms"]) - 20.0
                return rows
            for v in ("take_arm", "take_srv_observe_start"):
                edit_job(bridge, f"job-{v}-{_tid('s1-r2')}", fn)
        v = _eval_with(clamp)
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "pass", v)

    def test_f4_01g_without_rpc_emit_reception_is_missing_not_fail(self):
        # Reproductor 46: sin rpc_emit, el resultado es missing. La recepcion se coloca con el
        # tick que, tras el theta de la sana, cae dentro de la ventana del corte del servidor:
        # el evaluador viejo la daba por emision probada (fail) y el nuevo da missing.
        def mut(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop2')}",
                     lambda rows: [r for r in rows if r.get("row_kind") != "rpc_emit"])
            t_cli = 211400.0

            def fn(rows):
                rows.append(_make_cli_row(_cf(t_cli), t_cli, t_cli - 220000.0, 0.0, "take_state_recv", "dir_main",
                                          ack_cur_epoch_n=1, ack_cur_take_id=_tid("cdrop2"), ack_cur_state="parada",
                                          ack_cur_origin="hombre_muerto", aux_n=3))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('cdrop2')}", fn)
        v = _eval_with(self._f3_compose(mut, self._f3_shift_clocks(0.0, -300.0)))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "missing", v)

    def test_f4_01h_without_rpc_emit_in_cdrop1_is_missing(self):
        # Variante del 46 en la otra rama de conn_drop (cdrop1, L=210000), con su recepcion
        # honesta colocada en la ventana que el evaluador viejo comparaba contra el servidor.
        def mut(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop1')}",
                     lambda rows: [r for r in rows if r.get("row_kind") != "rpc_emit"])

            def fn(rows):
                rows.append(_make_cli_row(_cf(201400.0), 201400.0, 1300.0, 0.0, "take_state_recv", "dir_main",
                                          ack_cur_epoch_n=1, ack_cur_take_id=_tid("cdrop1"), ack_cur_state="parada",
                                          ack_cur_origin="hombre_muerto", aux_n=3))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('cdrop1')}", fn)
        v = _eval_with(self._f3_compose(mut, self._f3_shift_clocks(0.0, -300.0)))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "missing", v)

    def test_f4_02a_t6_deadman_unpublished_gaps_pass(self):
        # Reproductor 45 A: +1 tras cada terminal hombre_muerto no publicado (epoch 2).
        def mut(_m, bridge, _s):
            def fn(rows):
                for r in rows:
                    if r.get("row_kind") in ("take_state_recv", "ack_recv") and int(r.get("ack_cur_epoch_n", 0)) == 2:
                        t = float(r["cli_tick_ms"])
                        r["aux_n"] = int(r["aux_n"]) + (1 if t > 463010.0 else 0) + (1 if t > 483010.0 else 0)
                return rows
            edit_job_rows(bridge, "job-take_cli_watch_start-", fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f4_02b_t6_stale_state_reception_ignored_passes(self):
        # Reproductor 45 C: recepcion registrada del TAKE_STATE(A) viejo, ignorada por el cliente.
        def mut(_m, bridge, _s):
            def fn(rows):
                base = [r for r in rows if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_state") == "rodando"]
                if not base:
                    return rows
                t = 435905.0
                rows.append(_make_cli_row(_cf(t), t, t - 435000.0, t - 435000.0, "take_state_recv", "dir_main",
                                          ack_cur_epoch_n=1, ack_cur_take_id=_tid("sta"), ack_cur_state="parada",
                                          ack_cur_origin="web", aux_n=int(base[0]["aux_n"]) - 1))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('stb')}", fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f4_02c_stale_reception_of_prior_epoch_ignored_passes(self):
        # Variante del 45 C con epoch anterior (la recepcion vieja sola, B intacta).
        def mut(_m, bridge, _s):
            def fn(rows):
                t = 435905.0
                rows.append(_make_cli_row(_cf(t), t, t - 435000.0, t - 435000.0, "take_state_recv", "dir_main",
                                          ack_cur_epoch_n=0, ack_cur_take_id=_tid("sta"), ack_cur_state="parada",
                                          ack_cur_origin="web", aux_n=7))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('stb')}", fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f4_02d_client_applying_stale_snapshot_fails(self):
        # Negativa: el cliente aplica la instantanea vieja (su cache queda en rodando con el seq viejo).
        def mut(_m, bridge, _s):
            def fn(rows):
                rod = [r for r in rows if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_state") == "rodando"]
                par = [r for r in rows if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_state") == "parada"]
                if not rod or not par:
                    return rows
                t = float(par[0]["cli_tick_ms"]) + 100.0
                rows.append(_make_cli_row(int(par[0]["cli_frame"]) + 5, t, t - 435000.0, t - 435000.0,
                                          "take_state_recv", "dir_main", ack_cur_epoch_n=1,
                                          ack_cur_take_id=_tid("stb"), ack_cur_state="rodando",
                                          ack_cur_origin="rpc", aux_n=int(rod[0]["aux_n"])))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('stb')}", fn)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "state_seq_stale_snapshot_applied_by_client")

    @staticmethod
    def _f4_close_repeat_terminal(watch_label, base, pairs):
        def mut(_m, bridge, _s):
            watch_tid = _tid(watch_label)
            mk = _Mk(base, watch_tid)
            seq = {}

            def cli(rows):
                sp = [r for r in rows if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_state") == "parada"]
                seq["v"] = int(sp[0]["aux_n"])
                for pair_label, t_sent, n in pairs:
                    pair = _tid(pair_label)
                    rows.append(mk.C(t_sent, "rpc_stop_sent", pair, aux_n=n))
                    rows.append(mk.C(t_sent + 25.0, "ack_recv", "stop_ack", ack_req_epoch_n=1, ack_req_take_id=pair,
                                     ack_req_state="parada", ack_req_origin="web", ack_resp_class="repeat_terminal",
                                     ack_cur_epoch_n=1, ack_cur_take_id=watch_tid, ack_cur_state="parada",
                                     ack_cur_origin="web", aux_n=seq["v"]))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows

            def srv(rows):
                for pair_label, t_sent, n in pairs:
                    rows.append(mk.S(t_sent + 10.0, "key_rpc", _tid(pair_label), "repeat_terminal", v1=1, v2=n, v3=1))
                    rows.append(mk.S(t_sent + 15.0, "rpc_emit", "ACK", "sent", v1=40.0))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{watch_tid}", cli)
            edit_job(bridge, f"job-take_srv_observe_start-{watch_tid}", srv)
        return mut

    def test_f4_03a_retry_after_seeing_new_epoch_fails(self):
        # Sol N3 guardb: envio 80 ms despues de ver el epoch nuevo y su rechazo: FALLA.
        def mut(_m, bridge, _s):
            mk = _Mk(260000.0, _tid("guardb"))

            def cli(rows):
                rows.append(mk.C(261700.0, "rpc_stop_sent", _tid("guardb"), aux_n=1))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows

            def srv(rows):
                rows.append(mk.S(261710.0, "key_rpc", _tid("guardb"), "rejected", v1=0, v2=1, v3=1))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('guardb')}", cli)
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('guardb')}", srv)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "rejected_pair_retries_after_new_epoch")

    def test_f4_03b_repeat_terminal_after_dir_main_restore_c1_passes(self):
        # Reproductor 49 A (honesto): repeat_terminal de c1 al restaurar dir_main.
        v = _eval_with(self._f4_close_repeat_terminal("guardc1", 270000.0, (("guardc1", 273255.0, 7),)))
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f4_03c_repeat_terminal_in_other_watch_passes(self):
        # Reproductor 49 B: el acuse de c1 registrado en el watch de c2 no alarga su ventana.
        v = _eval_with(self._f4_close_repeat_terminal("guardc2", 280000.0,
                                                      (("guardc1", 283255.0, 7), ("guardc2", 283260.0, 7))))
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f4_03d_repeat_terminal_closing_c2_passes(self):
        # Variante del 49: solo cierra c2, tras su guardiana, en su propio watch.
        v = _eval_with(self._f4_close_repeat_terminal("guardc2", 280000.0, (("guardc2", 283255.0, 7),)))
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f4_03e_retry_after_ack_closure_fails(self):
        # Variante negativa: un reintento mas despues del acuse que cierra el par de c1.
        def extra(_m, bridge, _s):
            mk = _Mk(270000.0, _tid("guardc1"))

            def cli(rows):
                rows.append(mk.C(273600.0, "rpc_stop_sent", _tid("guardc1"), aux_n=8))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows

            def srv(rows):
                rows.append(mk.S(273610.0, "key_rpc", _tid("guardc1"), "rejected", v1=1, v2=8, v3=1))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('guardc1')}", cli)
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('guardc1')}", srv)
        mut = self._f3_compose(self._f4_close_repeat_terminal("guardc1", 270000.0, (("guardc1", 273255.0, 7),)), extra)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "rejected_pair_retries_after_new_epoch")

    def test_f4_03f_overlapping_pending_of_other_pair_is_missing(self):
        # Reproductor 58: c1 vivo durante c2 y el bit a 1 desde el inicio de c2: missing (T14).
        def mut(_m, bridge, _s):
            rk_c1, base_c2 = 271500.0, 280000.0
            ns = [n for n in range(7, 80) if base_c2 - 300.0 <= rk_c1 + 250.0 * n <= base_c2 + 3200.0]
            mk = _Mk(base_c2, _tid("guardc2"))

            def srv(rows):
                for n in ns:
                    rows.append(mk.S(rk_c1 + 250.0 * n + 10.0, "key_rpc", _tid("guardc1"), "rejected", v1=1, v2=n, v3=1))
                return rows

            def cli(rows):
                for n in ns:
                    rows.append(mk.C(rk_c1 + 250.0 * n - 5.0, "rpc_stop_sent", _tid("guardc1"), aux_n=n))
                for r in rows:
                    if r["row_kind"] == "frame_sample":
                        r["aux_n"] = int(r["aux_n"]) | 4
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('guardc2')}", srv)
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('guardc2')}", cli)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "missing", v)
        self.assertIn("pending_of_other_pair_not_separable", _verdict_checks(v)["TOM-07"]["reason"], v)

    def test_f4_04a_honest_rejection_counter_at_read_time_passes(self):
        # Reproductor 48 (honesto): contador = rechazos recibidos antes de la lectura del status.
        def mut(_m, bridge, _s):
            krpc = {}
            for lab in ("guardc1", "guardc2"):
                rows = [r for _ev, unp in _job_pages(bridge, f"job-take_srv_observe_start-{_tid(lab)}") for r in unp["rows"]]
                krpc[_tid(lab)] = sorted(float(r["srv_tick_ms"]) for r in rows
                                         if r.get("row_kind") == "key_rpc" and r.get("subject_id") == _tid(lab)
                                         and r.get("state_or_origin") == "rejected")
            args = {}
            for ev in bridge:
                if ev.get("ev") == "enq" and ev.get("verb") == "take_scene_prep":
                    args[ev["op_id"]] = wire.unpack_payload(ev["args"])["str"]
            for ev in bridge:
                if ev.get("ev") != "result" or ev.get("op_id") not in args:
                    continue
                a = args[ev["op_id"]]
                if a.get("op") != "status" or a.get("take_id") not in krpc:
                    continue
                recv = float(ev["result"]["recv_ms"])
                n = sum(1 for t in krpc[a["take_id"]] if t < recv)
                unp = _read_unp(ev)
                unp["num"]["srv_key_rpc_rejected_n"] = n
                unp["num"]["srv_key_rpc_recv_n"] = n
                _repack(ev, unp)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f4_04b_total_window_counter_fails(self):
        # Negativa: c1 y c2 declaran el total de la ventana (7) en una lectura temprana (Rk+300).
        # El evaluador viejo igualaba con el total y lo aceptaba; el nuevo exige el de la lectura.
        def mut(_m, bridge, _s):
            def st(unp):
                unp["num"]["srv_key_rpc_rejected_n"] = 7
            edit_ops(bridge, "take_scene_prep",
                     lambda a: a.get("op") == "status" and a.get("take_id") in (_tid("guardc1"), _tid("guardc2")), st)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "server_rejected_counter_differs_from_raw_record_count")

    def test_f4_04c_counter_at_read_with_later_retries_passes(self):
        # Variante honesta del 48 en c1: un reintento mas despues de la lectura del status no
        # cambia su contador (2 a la lectura); el total de la ventana pasa a ser 8.
        def mut(_m, bridge, _s):
            mk = _Mk(270000.0, _tid("guardc1"))

            def cli(rows):
                rows.append(mk.C(273250.0, "rpc_stop_sent", _tid("guardc1"), aux_n=7))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows

            def srv(rows):
                rows.append(mk.S(273260.0, "key_rpc", _tid("guardc1"), "rejected", v1=1, v2=7, v3=1))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('guardc1')}", cli)
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('guardc1')}", srv)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f4_05a_stale_notify_with_old_reception_releases_b_fails(self):
        # Reproductor 47 A: B soltada y la recepcion parada de A tomada por su terminal.
        def released(_m, bridge, _s):
            def fn(rows):
                for r in rows:
                    if r["row_kind"] == "frame_sample" and float(r["cli_tick_ms"]) > 435960.0 \
                            and int(r["sandbox_cam_active_b"]) == 1:
                        r["sandbox_cam_active_b"] = 0
                        r["hud_hidden_b"] = 0
                        r["quickbar_hide_flag_b"] = 0
                        r["quickbar_widget_visible_b"] = 1
                        r["cam_yaw_deg"] = 10.0
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('stb')}", fn)

        def stale(_m, bridge, _s):
            def fn(rows):
                t = 435905.0
                rows.append(_make_cli_row(_cf(t), t, t - 435000.0, t - 435000.0, "take_state_recv", "dir_main",
                                          ack_cur_epoch_n=0, ack_cur_take_id=_tid("sta"), ack_cur_state="parada",
                                          ack_cur_origin="web", aux_n=7))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('stb')}", fn)
        self.assertInformativeNonPass(_eval_with(self._f3_compose(released, stale)), "TOM-07",
                           "stale_notify_released_camera_of_take_b_in_raw_frames")

    def test_f4_05b_stale_notify_same_epoch_reception_releases_b_fails(self):
        # Variante del 47 con la recepcion vieja del mismo epoch (seq menor que la de B rodando).
        def mut(_m, bridge, _s):
            def fn(rows):
                rod = [r for r in rows if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_state") == "rodando"]
                for r in rows:
                    if r["row_kind"] == "frame_sample" and float(r["cli_tick_ms"]) > 435960.0 \
                            and int(r["sandbox_cam_active_b"]) == 1:
                        r["sandbox_cam_active_b"] = 0
                        r["hud_hidden_b"] = 0
                        r["quickbar_hide_flag_b"] = 0
                        r["quickbar_widget_visible_b"] = 1
                t = 435905.0
                rows.append(_make_cli_row(_cf(t), t, t - 435000.0, t - 435000.0, "take_state_recv", "dir_main",
                                          ack_cur_epoch_n=1, ack_cur_take_id=_tid("sta"), ack_cur_state="parada",
                                          ack_cur_origin="web", aux_n=int(rod[0]["aux_n"]) - 1 if rod else 1))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('stb')}", fn)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "stale_notify_released_camera_of_take_b_in_raw_frames")

    def test_f4_05c_actor_net_id_mixed_across_rows_fails(self):
        # Sol N9: net_id_low=991 en la fila Legs de actor_1, con la identidad original en Body.
        def mut(_m, bridge, _s):
            def fn(unp):
                for r in unp["rows"]:
                    if r.get("actor_id") == "actor_1" and r.get("slot_name") == "Legs":
                        r["net_id_low"] = 991
            edit_ops(bridge, "act_observe", lambda a: True, fn)
        self.assertNonPass(_eval_with(mut), "TOM-05", "net_id_mismatch")

    def test_f4_05d_actor_net_id_second_row_mismatch_fails(self):
        # Variante de Sol N9 en actor_2: la segunda fila lleva otra identidad fisica (991);
        # el evaluador viejo solo miraba la primera fila y lo aceptaba.
        def mut(_m, bridge, _s):
            def fn(unp):
                rows_a2 = [r for r in unp["rows"] if r.get("actor_id") == "actor_2"]
                if len(rows_a2) > 1:
                    rows_a2[1]["net_id_low"] = 991
            edit_ops(bridge, "act_observe", lambda a: True, fn)
        self.assertNonPass(_eval_with(mut), "TOM-05", "net_id_mismatch")

    def test_f4_05e_replica_ack_of_other_pair_is_missing(self):
        # Reproductor 52 A: el acuse de S2c/r1 es de otro par (s2c-r2).
        def mut(_m, bridge, _s):
            def fn(rows):
                for r in rows:
                    if r.get("row_kind") == "ack_recv":
                        r["ack_req_take_id"] = _tid("s2c-r2")
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s2c-r1')}", fn)
        self.assertNonPass(_eval_with(mut), "TOM-01", "common_time_replica_missing_key_ack")

    def test_f4_06a_rejected_arms_without_client_watch_is_missing(self):
        # Reproductor 51 A / Sol N5: sin filas de cliente de s3aobs nunca PASA.
        def mut(_m, bridge, _s):
            meta = {}
            for ev in bridge:
                if ev.get("ev") == "enq":
                    meta[ev["op_id"]] = (ev["verb"], wire.unpack_payload(ev["args"])["str"])
            job = None
            for ev in bridge:
                if ev.get("ev") == "result" and meta.get(ev.get("op_id"), (None, {}))[0] == "take_cli_watch_start" \
                        and meta[ev["op_id"]][1].get("take_id") == _tid("s3aobs"):
                    job = _read_unp(ev)["str"]["job"]
            kill = {oid for oid, (v, a) in meta.items()
                    if (v == "take_cli_watch_start" and a.get("take_id") == _tid("s3aobs")) or (v == "job_read" and a.get("job") == job)}
            bridge[:] = [r for r in bridge if r.get("op_id") not in kill]
        v = _eval_with(mut)
        self.assertIn(_verdict_checks(v)["TOM-06"]["status"], ("missing", "fail"), v)

    def test_f4_06b_s3a_stops_without_observation_is_missing(self):
        # Variante del 51 B sobre la sana corregida: stops sin act_sample ni frames de cliente.
        def mut(_m, bridge, _s):
            for lab in ("s3a1", "s3a2", "s3a3"):
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}",
                         lambda rows: [r for r in rows if r.get("row_kind") != "act_sample"])
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}", lambda rows: [])
        v = _eval_with(mut)
        self.assertIn(_verdict_checks(v)["TOM-06"]["status"], ("missing", "fail"), v)
        self.assertIn("without_raw_observation", _verdict_checks(v)["TOM-06"]["reason"], v)

    def test_f4_06c_conn_drop_without_actor_samples_is_missing(self):
        # Variante: conn_drop_no_effects sin muestras de actor en el servidor.
        def mut(_m, bridge, _s):
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop1')}",
                     lambda rows: [r for r in rows if r.get("row_kind") != "act_sample"])
        v = _eval_with(mut)
        self.assertIn(_verdict_checks(v)["TOM-06"]["status"], ("missing", "fail"), v)

    def test_f4_06d_pre_started_segment_observers_pass(self):
        # Sol N5 honesto: los observadores de segmento arrancan ANTES de los intentos
        # rechazados (sus ordenes se mueven por delante en el puente) y aun asi dan PASA.
        # El evaluador viejo exigia un arranque posterior al intento y daba INCONCLUSO.
        def mut(_m, bridge, _s):
            meta = {}
            for ev in bridge:
                if ev.get("ev") == "enq":
                    meta[ev["op_id"]] = (ev["verb"], wire.unpack_payload(ev["args"])["str"])
            jobs = set()
            for ev in bridge:
                if ev.get("ev") == "result" and meta.get(ev.get("op_id"), (None, {}))[0] in ("take_srv_observe_start", "take_cli_watch_start") \
                        and meta[ev["op_id"]][1].get("take_id") == _tid("s3aobs"):
                    jobs.add(_read_unp(ev)["str"]["job"])
            obs_ops = {oid for oid, (v, a) in meta.items()
                       if (v in ("take_srv_observe_start", "take_cli_watch_start") and a.get("take_id") == _tid("s3aobs"))
                       or (v == "job_read" and a.get("job") in jobs)}
            broken_first = min(i for i, ev in enumerate(bridge)
                               if ev.get("ev") == "enq" and ev.get("verb") == "take_arm"
                               and meta.get(ev.get("op_id"), (None, {}))[1].get("take_id", "").find("err-") >= 0)
            moved = [ev for ev in bridge if ev.get("op_id") in obs_ops
                     or (ev.get("ev") == "poll" and obs_ops.intersection(ev.get("op_ids") or []))]
            rest = [ev for ev in bridge if ev not in moved]
            at = min(i for i, ev in enumerate(rest)
                     if ev.get("ev") == "enq" and ev.get("verb") == "take_arm"
                     and meta.get(ev.get("op_id"), (None, {}))[1].get("take_id", "").find("err-") >= 0)
            bridge[:] = rest[:at] + moved + rest[at:]
            _ = broken_first
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)

    def test_f4_07a_actor1_tail_hole_before_stop_fails(self):
        # Reproductor 50 A: sin muestras de actor_1 desde 1500 ms hasta la parada (S1/r1).
        def mut(_m, bridge, _s):
            arm = [r for _e, u in _job_pages(bridge, f"job-take_arm-{_tid('s1-r1')}") for r in u["rows"]]
            disp = [float(r["srv_tick_ms"]) for r in arm if r.get("row_kind") == "dispatch"][0]
            stop_f = [int(r["v1"]) for r in arm if r.get("row_kind") == "stop_obs"][0]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}",
                     lambda rows: [r for r in rows if not (r.get("row_kind") == "act_sample"
                                                           and r.get("subject_id") == "actor_1"
                                                           and float(r["srv_tick_ms"]) > disp + 1500.0
                                                           and int(r["srv_frame"]) <= stop_f)])
        self.assertNonPass(_eval_with(mut), "TOM-02")

    def test_f4_07b_actor1_frozen_before_stop_fails(self):
        # Reproductor 50 B / Sol N6: actor_1 congelado (posicion y velocidad 0) de 1500 a 2750 ms.
        def mut(_m, bridge, _s):
            arm = [r for _e, u in _job_pages(bridge, f"job-take_arm-{_tid('s1-r1')}") for r in u["rows"]]
            disp = [float(r["srv_tick_ms"]) for r in arm if r.get("row_kind") == "dispatch"][0]

            def fn(rows):
                a1 = sorted([r for r in rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1"
                             and float(r["srv_tick_ms"]) <= disp + 1500.0], key=lambda r: float(r["srv_tick_ms"]))
                p = (a1[-1]["v1"], a1[-1]["v2"], a1[-1]["v3"])
                for r in rows:
                    if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1" \
                            and float(r["srv_tick_ms"]) > disp + 1500.0:
                        r["v1"], r["v2"], r["v3"], r["v4"] = p[0], p[1], p[2], 0.0
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}", fn)
        self.assertNonPass(_eval_with(mut), "TOM-02", "actor1_no_movement_in_1000_2800ms_window")

    def test_f4_07c_actor1_frozen_in_s1_r2_fails(self):
        # Variante de Sol N6 en otra repeticion (S1/r2).
        def mut(_m, bridge, _s):
            arm = [r for _e, u in _job_pages(bridge, f"job-take_arm-{_tid('s1-r2')}") for r in u["rows"]]
            disp = [float(r["srv_tick_ms"]) for r in arm if r.get("row_kind") == "dispatch"][0]

            def fn(rows):
                a1 = sorted([r for r in rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1"
                             and float(r["srv_tick_ms"]) <= disp + 1500.0], key=lambda r: float(r["srv_tick_ms"]))
                p = (a1[-1]["v1"], a1[-1]["v2"], a1[-1]["v3"])
                for r in rows:
                    if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1" \
                            and float(r["srv_tick_ms"]) > disp + 1500.0:
                        r["v1"], r["v2"], r["v3"], r["v4"] = p[0], p[1], p[2], 0.0
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r2')}", fn)
        self.assertNonPass(_eval_with(mut), "TOM-02", "actor1_no_movement")

    def test_f4_07d_actor1_tail_hole_in_s2_fails(self):
        # Variante del 50 A en la serie de tecla (S2/r1).
        def mut(_m, bridge, _s):
            arm = [r for _e, u in _job_pages(bridge, f"job-take_arm-{_tid('s2-r1')}") for r in u["rows"]]
            disp = [float(r["srv_tick_ms"]) for r in arm if r.get("row_kind") == "dispatch"][0]
            stop_f = [int(r["v1"]) for r in arm if r.get("row_kind") == "stop_obs"][0]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s2-r1')}",
                     lambda rows: [r for r in rows if not (r.get("row_kind") == "act_sample"
                                                           and r.get("subject_id") == "actor_1"
                                                           and float(r["srv_tick_ms"]) > disp + 1500.0
                                                           and int(r["srv_frame"]) <= stop_f)])
        self.assertNonPass(_eval_with(mut), "TOM-02")

    def test_f4_08a_replica_priors_all_true_fails(self):
        # Reproductor 52 B: previos de la replica todos true en lugar de true/false/true.
        def mut(_m, bridge, _s):
            for lab in ("s1c-r2", "s2c-r2"):
                def arm(rows):
                    for r in rows:
                        if r.get("row_kind") == "arm_ready":
                            r["v1"] = 1
                        if r.get("row_kind") in ("stop_obs", "post_stop_end"):
                            r["v3"] = 1
                        if r.get("row_kind") == "post_stop_end":
                            r["v2"] = 1
                    return rows
                edit_job(bridge, f"job-take_arm-{_tid(lab)}", arm)

                def srv(rows):
                    for r in rows:
                        if r.get("row_kind") == "director_sample" and r.get("state_or_origin") in ("pre_go", "armada"):
                            r["v3"] = 1
                        if r.get("row_kind") == "director_sample" and str(r.get("state_or_origin", "")).startswith("parada"):
                            r["v3"] = 1
                        if r.get("row_kind") == "take_terminal":
                            r["v8"] = 1
                        if r.get("row_kind") == "cleanup_done":
                            r["v3"] = 1
                    return rows
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", srv)
        self.assertNonPass(_eval_with(mut), "TOM-01", "common_time_replica_prior_not_true_false_true")

    def test_f4_08b_replica_camera_without_rolling_frame_fails(self):
        # Reproductor 52 C: camara de cada toma de la replica sin un frame rodando.
        def mut(_m, bridge, _s):
            for s in ("s1c", "s2c"):
                for rep in (1, 2, 3):
                    def fn(rows):
                        fs = [r for r in rows if r.get("row_kind") == "frame_sample"]
                        keep = [r for r in fs if int(r.get("sandbox_cam_active_b", 0)) == 0][:1]
                        return [r for r in rows if r.get("row_kind") != "frame_sample"] + keep
                    edit_job(bridge, f"job-take_cli_watch_start-{_tid(s + '-r' + str(rep))}", fn)
        self.assertNonPass(_eval_with(mut), "TOM-01")

    def test_f4_08c_replica_watch_truncated_by_tick_fails(self):
        # Reproductor 52 D: vigilancia real de 3500 ms con take_dtsum declarado de 4800.
        def mut(_m, bridge, _s):
            arm = [r for _e, u in _job_pages(bridge, f"job-take_arm-{_tid('s1c-r1')}") for r in u["rows"]]
            disp = [float(r["srv_tick_ms"]) for r in arm if r.get("row_kind") == "dispatch"][0]

            def fn(rows):
                out = [r for r in rows if not (r.get("row_kind") in ("act_sample", "director_sample")
                                               and float(r["srv_tick_ms"]) > disp + 3500.0)]
                last = max((r for r in out if r.get("row_kind") == "act_sample"), key=lambda r: float(r["srv_tick_ms"]))
                last["take_dtsum_ms"] = 4800.0
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1c-r1')}", fn)
        self.assertNonPass(_eval_with(mut), "TOM-01", "common_time_replica_watch_lt_4800ms")

    def test_f4_08d_first_replica_take_without_reset_is_missing(self):
        # Reproductor 52 E: S1c/r1 sin su reset ni su observacion fresca.
        def mut(_m, bridge, _s):
            meta = {}
            for ev in bridge:
                if ev.get("ev") == "enq":
                    meta[ev["op_id"]] = (ev["verb"], wire.unpack_payload(ev["args"])["str"], ev["t_ms"])
            kill = {oid for oid, (v, a, t) in meta.items()
                    if 96000.0 <= t <= 99500.0 and ((v == "take_scene_prep" and a.get("op") == "reset") or v == "act_observe")}
            bridge[:] = [r for r in bridge if r.get("op_id") not in kill]
        self.assertNonPass(_eval_with(mut), "TOM-01", "common_time_replica_missing_reset_or_fresh_observation")

    def test_f4_08e_gutted_replica_take_is_missing(self):
        # Sol N7: replica reducida a presencia de tipos (una lectura previa, una muestra final
        # de actor_2, melee, terminal/limpieza y un solo frame_sample), sin camino ni actor_1.
        # El evaluador viejo aceptaba esa presencia; el nuevo exige la ejecucion completa.
        def mut(_m, bridge, _s):
            for lab in ("s1c-r1", "s2c-r1"):
                def srv(rows):
                    keep = []
                    ds = [r for r in rows if r.get("row_kind") == "director_sample"][:1]
                    a2 = [r for r in rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_2"]
                    keep += ds
                    if a2:
                        keep.append(max(a2, key=lambda r: float(r.get("take_dtsum_ms", 0.0))))
                    keep += [r for r in rows if r.get("row_kind") in ("melee_hit", "take_terminal", "cleanup_done")]
                    return keep
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", srv)
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}",
                         lambda rows: [r for r in rows if r["row_kind"] != "frame_sample"]
                         + [r for r in rows if r["row_kind"] == "frame_sample"][:1])
        self.assertNonPass(_eval_with(mut), "TOM-01")

    def test_f4_09a_premature_natural_end_in_procdup_fails(self):
        # Sol N8: terminada:fin a los 1000 ms de un camino de 4500 ms en procdup_2.
        def mut(_m, bridge, _s):
            pages = _job_pages(bridge, f"job-take_srv_observe_start-{_tid('pdup')}")
            job_new = sorted({u["str"]["job"] for _e, u in pages}, key=lambda j: int(j.rsplit("-", 1)[1]))[-1]
            mk = _Mk(495000.0, _tid("pdup"))

            def fn(rows):
                rows += mk.terminal(496100.0, "terminada:fin", lease_age=120.0, allow_post=1, dtsum=1000.0)
                return rows
            edit_job(bridge, job_new, fn)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "natural_end_not_accredited")

    def test_f4_09b_premature_natural_end_in_edup_fails(self):
        # Variante de Sol N8 en epoch_dup_2 (misma funcion, otro caso).
        def mut(_m, bridge, _s):
            pages = _job_pages(bridge, f"job-take_srv_observe_start-{_tid('edup')}")
            job_new = sorted({u["str"]["job"] for _e, u in pages}, key=lambda j: int(j.rsplit("-", 1)[1]))[-1]
            mk = _Mk(455000.0, _tid("edup"))

            def fn(rows):
                rows += mk.terminal(456100.0, "terminada:fin", lease_age=120.0, allow_post=1, dtsum=1000.0)
                return rows
            edit_job(bridge, job_new, fn)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "natural_end_not_accredited")

    def test_f4_09c_new_take_stopped_by_old_retry_with_later_web_order_fails(self):
        # Reproductor 60: parada:juego causada por el reintento viejo; take_stop web posterior.
        def mut(_m, bridge, _s):
            pages = _job_pages(bridge, f"job-take_srv_observe_start-{_tid('pdup')}")
            job_new = sorted({u["str"]["job"] for _e, u in pages}, key=lambda j: int(j.rsplit("-", 1)[1]))[-1]
            mk = _Mk(495000.0, _tid("pdup"))
            t_term = 496900.0

            def fn(rows):
                rows.append(mk.S(t_term - 10.0, "key_rpc", _tid("pdup"), "rejected", v1=2, v2=17, v3=3))
                rows += mk.terminal(t_term, "parada:juego", lease_age=120.0, allow_post=1, dtsum=1800.0)
                return rows
            edit_job(bridge, job_new, fn)
            # Orden web posterior del runner, ya con la toma parada (no es la causa).
            b_op = [ev for ev in bridge if ev.get("ev") == "enq" and ev.get("verb") == "take_stop"]
            _ = b_op
            bridge.append({"args": wire.pack_payload(scalars_str={"take_id": _tid("pdup"), "origin": "web"}),
                           "ev": "enq", "inst": "srv-inst-2", "op_id": "f4-web-late-1", "peer": "server",
                           "t_ms": t_term + 49.0, "verb": "take_stop"})
            res = {"done_ms": t_term + 51.0, "dup": False, "frame_done": _sf(t_term) + 1, "frame_recv": _sf(t_term),
                   "op_id": "f4-web-late-1",
                   "read": dict(wire.pack_payload(scalars_str={"take_state": "parada", "take_origin": "juego"},
                                                  scalars_num={"transitions_n": 1, "restorations_n": 1,
                                                               "srv_frame": _sf(t_term)})),
                   "reason": "", "recv_ms": t_term + 50.0, "status": "done"}
            res["read"]["has"] = ["payload"]
            bridge.append({"body_len": 10, "ev": "poll", "frame": _sf(t_term + 50.0), "held_ms": 1.0, "http": 200,
                           "inst": "srv-inst-2", "n_ops": 1, "now_ms": t_term + 50.0, "op_ids": ["f4-web-late-1"],
                           "peer": "server", "t_ms": t_term + 50.0, "tick_s": round((t_term + 50.0) / 1000.0, 4)})
            bridge.append({"args": wire.pack_payload(scalars_str={"take_id": _tid("pdup"), "origin": "web"}),
                           "ev": "deliver", "inst": "srv-inst-2", "op_id": "f4-web-late-1", "peer": "server",
                           "t_ms": t_term + 50.0, "verb": "take_stop"})
            bridge.append({"body_len": 10, "ev": "result", "http": 200, "op_id": "f4-web-late-1", "peer": "server",
                           "result": res, "t_ms": t_term + 51.0})
            bridge.sort(key=lambda r: r["t_ms"])
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "stopped_by_old_retry")

    def test_f4_09d_old_retry_before_new_epoch_reception_passes(self):
        # Reproductor 59 (honesto): reintento viejo 45 ms antes del primer TAKE_STATE nuevo.
        def mut(_m, bridge, _s):
            pages_s = _job_pages(bridge, f"job-take_srv_observe_start-{_tid('pdup')}")
            job_s = sorted({u["str"]["job"] for _e, u in pages_s}, key=lambda j: int(j.rsplit("-", 1)[1]))[-1]
            pages_c = _job_pages(bridge, f"job-take_cli_watch_start-{_tid('pdup')}")
            job_c = sorted({u["str"]["job"] for _e, u in pages_c}, key=lambda j: int(j.rsplit("-", 1)[1]))[-1]
            mk = _Mk(495000.0, _tid("pdup"))
            t = 495005.0

            def cli(rows):
                rows.append(mk.C(t, "rpc_stop_sent", _tid("pdup"), aux_n=16))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows

            def srv(rows):
                rows.append(mk.S(t + 10.0, "key_rpc", _tid("pdup"), "rejected", v1=2, v2=16, v3=3))
                return rows
            edit_job(bridge, job_c, cli)
            edit_job(bridge, job_s, srv)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f4_09e_unattributable_old_retry_is_missing(self):
        # Variante del 59: reintento sin key_rpc que lo atribuya a un par: missing, nunca fail.
        def mut(_m, bridge, _s):
            pages_c = _job_pages(bridge, f"job-take_cli_watch_start-{_tid('pdup')}")
            job_c = sorted({u["str"]["job"] for _e, u in pages_c}, key=lambda j: int(j.rsplit("-", 1)[1]))[-1]
            mk = _Mk(495000.0, _tid("pdup"))

            def cli(rows):
                rows.append(mk.C(495005.0, "rpc_stop_sent", _tid("pdup"), aux_n=31))
                rows.sort(key=lambda r: (float(r["cli_tick_ms"]), int(r["cli_frame"])))
                return rows
            edit_job(bridge, job_c, cli)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "missing", v)

    @staticmethod
    def _f4_late_web_delivery(label, offset_ms):
        def mut(_m, bridge, _s):
            ops = {}
            for ev in bridge:
                if ev.get("ev") == "enq" and ev.get("verb") == "take_stop":
                    ops[ev["op_id"]] = wire.unpack_payload(ev["args"])["str"].get("take_id", "")
            oid = [o for o, t in ops.items() if t == _tid(label)][0]
            res = [ev for ev in bridge if ev.get("ev") == "result" and ev.get("op_id") == oid][0]
            term_tick = float(_read_unp(res)["num"]["srv_tick_ms"])
            t = term_tick + offset_ms
            for ev in bridge:
                if ev.get("op_id") == oid or (ev.get("ev") == "poll" and oid in (ev.get("op_ids") or [])):
                    k = ev.get("ev")
                    if k == "enq":
                        continue
                    ev["t_ms"] = round(t + {"poll": 0.0, "deliver": 0.0, "result": 1.0}[k], 3)
                    if k == "poll":
                        ev["now_ms"] = ev["t_ms"]
            bridge.sort(key=lambda r: r["t_ms"])
        return mut

    def test_f4_10a_web_order_delivered_after_terminal_fails(self):
        # Reproductor 54: orden web entregada 1500 ms despues del terminal en S1 r1-r3.
        mut = self._f3_compose(*[self._f4_late_web_delivery(f"s1-r{i}", 1500.0) for i in (1, 2, 3)])
        self.assertNonPass(_eval_with(mut), "TOM-02", "web_order_delivered_after_terminal")

    def test_f4_10b_web_order_delivered_800ms_after_terminal_in_r2_fails(self):
        # Variante del 54 en una sola repeticion y con otro retraso (800 ms).
        mut = self._f4_late_web_delivery("s1-r2", 800.0)
        self.assertNonPass(_eval_with(mut), "TOM-02", "web_order_delivered_after_terminal")

    def test_f4_11a_ui_negative_without_blocker_or_active_take_fails(self):
        # Reproductor 55 A: bloqueadores cerrados antes de las teclas y nokeys sin toma activa.
        def mut(_m, bridge, _s):
            edit_job(bridge, f"job-take_arm-{_tid('nokeys')}",
                     lambda rows: [r for r in rows if r.get("row_kind") != "go_sent"])
            for ev in bridge:
                if ev.get("op_id") and ev.get("ev") in ("enq", "poll", "deliver", "result"):
                    pass
            # La orden `none` pasa a entregarse antes de la primera tecla (241050).
            ops = {}
            for ev in bridge:
                if ev.get("ev") == "enq" and ev.get("verb") == "take_cam_prep":
                    ops[ev["op_id"]] = wire.unpack_payload(ev["args"])["str"]
            none_oid = [o for o, a in ops.items() if a.get("op") == "set_ui_blocker" and a.get("ui_blocker") == "none"]
            for ev in bridge:
                if ev.get("op_id") in none_oid:
                    ev["t_ms"] = 241040.0 if ev.get("ev") != "result" else 241041.0
            bridge.sort(key=lambda r: r["t_ms"])
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "s3b_ui_negative")

    def test_f4_11b_ui_negative_late_effect_at_600ms_fails(self):
        # Reproductor 55 B: efecto de la tecla 600 ms despues (dentro del plazo de control < 1 s).
        def mut(_m, bridge, _s):
            def fn(rows):
                edge = [r for r in rows if r["row_kind"] == "key_edge" and r["detail"] == "ignored_chat"][0]
                t0 = float(edge["cli_tick_ms"])
                last = max(int(r["cli_frame"]) for r in rows)
                for k, dt in enumerate((600.0, 690.0)):
                    t = t0 + dt
                    rows.append(_make_cli_row(last + 1 + k, t, 0.0, 0.0, "frame_sample", "",
                                              sandbox_cam_active_b=0, hud_hidden_b=0, quickbar_hide_flag_b=0,
                                              quickbar_widget_visible_b=1, cam_yaw_deg=10.0, aux_n=4))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('nokeys')}", fn)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "s3b_ui_negative")

    def test_f4_11c_ui_negative_late_effect_at_900ms_after_menu_fails(self):
        # Variante del 55 B tras la tecla de menu, a 900 ms.
        def mut(_m, bridge, _s):
            def fn(rows):
                edge = [r for r in rows if r["row_kind"] == "key_edge" and r["detail"] == "ignored_menu"][0]
                t0 = float(edge["cli_tick_ms"])
                last = max(int(r["cli_frame"]) for r in rows)
                rows.append(_make_cli_row(last + 1, t0 + 900.0, 0.0, 0.0, "frame_sample", "",
                                          sandbox_cam_active_b=0, hud_hidden_b=0, quickbar_hide_flag_b=0,
                                          quickbar_widget_visible_b=1, cam_yaw_deg=10.0, aux_n=4))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('nokeys')}", fn)
        self.assertInformativeNonPass(_eval_with(mut), "TOM-07", "s3b_ui_negative")

    def test_f4_12a_audit_with_only_canonical_binding_is_missing(self):
        # Reproductor 53: auditoria con solo (UADsbxQaTakeStop, kF9) y candidates_checked_n=4.
        def mut(_m, bridge, _s):
            def fn(unp):
                unp["rows"] = [r for r in unp["rows"] if r.get("action_name") == "UADsbxQaTakeStop"]
                for k in ("unbound_keys_csv", "free_keys_csv"):
                    unp["str"].pop(k, None)
            edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates", fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-03"]["status"], "missing", v)
        self.assertIn("audit_candidates_not_enumerated", _verdict_checks(v)["TOM-03"]["reason"], v)

    def test_f4_12b_audit_missing_one_candidate_is_missing(self):
        # Variante del 53: falta solo la fila de kRBracket.
        def mut(_m, bridge, _s):
            def fn(unp):
                unp["rows"] = [r for r in unp["rows"] if r.get("key_name") != "kRBracket"]
            edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates", fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-03"]["status"], "missing", v)

    def test_f4_12c_audit_missing_alt_candidate_is_missing(self):
        # Variante del 53: falta solo la fila de kF10 (la alternativa elegida).
        def mut(_m, bridge, _s):
            def fn(unp):
                unp["rows"] = [r for r in unp["rows"] if not (r.get("key_name") == "kF10" and r.get("action_name") == "")]
            edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates", fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-03"]["status"], "missing", v)

    def test_f4_13a_common_time_s1c_go_not_first_frame_at_sched_fails(self):
        # Control honesto con common_time elegido: la sana pasa el vector completo (el
        # evaluador viejo la rechaza por la secuencia T6 de la sana nueva).
        v0 = _healthy_verdict(s1_delays=(0.0, 130.0, 0.0))
        self.assertEqual(v0["exit_code"], 0, v0)
        # Negativa de la tabla de Sol con common_time elegido: un frame previo ya alcanza sched.
        def mut(_m, bridge, _s):
            arm = [r for _e, u in _job_pages(bridge, f"job-take_arm-{_tid('s1c-r1')}") for r in u["rows"]]
            sched = [float(r["v5"]) for r in arm if r.get("row_kind") == "arm_ready"][0]
            disp_f = [int(r["v1"]) for r in arm if r.get("row_kind") == "dispatch"][0]

            def fn(rows):
                for r in rows:
                    if r.get("row_kind") == "act_sample" and int(r.get("srv_frame", 0)) < disp_f \
                            and float(r.get("srv_tick_ms", 0.0)) > 0.0:
                        r["srv_tick_ms"] = max(float(r["srv_tick_ms"]), sched)
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1c-r1')}", fn)
        self.assertNonPass(_eval_with(mut, s1_delays=(0.0, 130.0, 0.0)), "TOM-01",
                           "common_time_not_first_frame_reaching_sched_tick")

    def test_f4_13b_common_time_s2c_hud_not_hidden_fails(self):
        # Control honesto con common_time elegido: la sana pasa el vector completo (el
        # evaluador viejo la rechaza por la secuencia T6 de la sana nueva).
        v0 = _healthy_verdict(s1_delays=(0.0, 130.0, 0.0))
        self.assertEqual(v0["exit_code"], 0, v0)
        # Negativa de la tabla de Sol con common_time elegido: HUD visible rodando en S2c/r1.
        def mut(_m, bridge, _s):
            def fn(rows):
                act = [r for r in rows if r["row_kind"] == "frame_sample" and r["sandbox_cam_active_b"] == 1]
                if act:
                    act[5]["hud_hidden_b"] = 0
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s2c-r1')}", fn)
        self.assertNonPass(_eval_with(mut, s1_delays=(0.0, 130.0, 0.0)), "TOM-02", "hud_or_quickbar_not_hidden")


    # ------------------------------------------------------------------ ronda 5 (test_f5_*)
    def test_f5_01a_b6_without_net_id_passes(self):
        # N1 honesto: `act_observe` sin `net_id`, como publica S3:113, da PASA.
        def mut(_m, bridge, _s):
            def fn(unp):
                for r in unp["rows"]:
                    r.pop("net_id_low", None); r.pop("net_id_high", None)
                unp["ncol"] = [c for c in unp["ncol"] if c not in ("net_id_low", "net_id_high")]
            edit_ops(bridge, "act_observe", lambda a: True, fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-05"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f5_01b_b6_with_exact_s3_113_columns_passes(self):
        # N1 honesto, variante: columnas exactas de S3:113 en `scol`/`ncol`.
        def mut(_m, bridge, _s):
            def fn(unp):
                unp["rows"] = [{"actor_id": r["actor_id"], "real_class": r["real_class"], "slot_name": r["slot_name"],
                                "item_class": r["item_class"], "x_m": r["x_m"], "y_m": r["y_m"], "z_m": r["z_m"],
                                "health_01": 1.0} for r in unp["rows"]]
                unp["ncol"] = ["x_m", "y_m", "z_m", "health_01"]
                unp["scol"] = ["actor_id", "real_class", "slot_name", "item_class"]
            edit_ops(bridge, "act_observe", lambda a: True, fn)
        v = _eval_with(mut)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f5_01c_b6_mixed_net_id_on_body_slot_fails(self):
        # N1 control deshonesto: con ancla presente pero mezclada en otra ranura, FALLA.
        def mut(_m, bridge, _s):
            def fn(unp):
                for r in unp["rows"]:
                    if r.get("actor_id") == "actor_2" and r.get("slot_name") == "Body":
                        r["net_id_low"] = 777
            edit_ops(bridge, "act_observe", lambda a: True, fn)
        self.assertNonPass(_eval_with(mut), "TOM-05", "net_id_mismatch")

    @staticmethod
    def _f5_remap_seq(bridge, mode, only_outside_s3b):
        s3b = ("guarda", "guardb", "guardc1", "guardc2", "nokeys", "prior")
        def outside(tid):
            return not only_outside_s3b or not any(str(tid or "").endswith(x) for x in s3b)
        pages = _job_pages(bridge, "job-take_cli_watch_start-")
        rows = [r for _e, u in pages for r in u["rows"]
                if r.get("row_kind") in ("take_state_recv", "ack_recv") and int(r.get("aux_n", 0)) > 0
                and outside(r.get("ack_cur_take_id"))]
        if mode == "restart":
            mins = {}
            for r in rows:
                k = (int(r.get("ack_cur_epoch_n", 0)), r.get("ack_cur_take_id"))
                mins[k] = min(mins.get(k, 10 ** 9), int(r["aux_n"]))
            for r in rows:
                k = (int(r.get("ack_cur_epoch_n", 0)), r.get("ack_cur_take_id"))
                r["aux_n"] = int(r["aux_n"]) - mins[k] + 1
            def st_fn(unp):
                tid_s = unp["str"].get("cli_cached_take_id")
                sq = int(unp["num"].get("cli_state_seq", 0))
                k = (int(unp["num"].get("cli_cached_epoch", 0)), tid_s)
                if sq > 0 and outside(tid_s) and k in mins:
                    unp["num"]["cli_state_seq"] = sq - mins[k] + 1
            edit_ops(bridge, "take_cam_prep", lambda a: a.get("op") == "status", st_fn)
        elif mode == "times3":
            for r in rows:
                r["aux_n"] = 3 * int(r["aux_n"])
            def st_fn(unp):
                sq = int(unp["num"].get("cli_state_seq", 0))
                if sq > 0 and outside(unp["str"].get("cli_cached_take_id")):
                    unp["num"]["cli_state_seq"] = 3 * sq
            edit_ops(bridge, "take_cam_prep", lambda a: a.get("op") == "status", st_fn)
        elif mode == "per_emission":
            rows_sorted = sorted(rows, key=lambda r: float(r["cli_tick_ms"]))
            last = {}
            for r in rows_sorted:
                k = (int(r.get("ack_cur_epoch_n", 0)), r.get("ack_cur_take_id"), r.get("ack_cur_state"), r.get("ack_cur_origin"))
                if k in last:
                    r["aux_n"] = last[k] + 1
                last[k] = int(r["aux_n"])
        for ev, unp in pages:
            _repack(ev, unp)

    def test_f5_02a_state_seq_restarted_per_take_outside_s3b_fails(self):
        # N2: seq reiniciado por toma fuera de S3b retrocede dentro del epoch.
        v = _eval_with(lambda _m, b, _s: self._f5_remap_seq(b, "restart", True))
        self.assertInformativeNonPass(v, "TOM-07", "state_seq")

    def test_f5_02b_state_seq_times3_outside_s3b_fails(self):
        # N2, variante: saltos de 3 en 3 fuera de S3b.
        v = _eval_with(lambda _m, b, _s: self._f5_remap_seq(b, "times3", True))
        self.assertInformativeNonPass(v, "TOM-07", "state_seq")

    def test_f5_02c_state_seq_times3_in_all_takes_fails(self):
        # N2, variante en toda la parte, S3b incluida.
        v = _eval_with(lambda _m, b, _s: self._f5_remap_seq(b, "times3", False))
        self.assertInformativeNonPass(v, "TOM-07", "state_seq")

    def test_f5_02d_state_seq_per_emission_fails(self):
        # N2, control: un seq por emision aunque la instantanea no cambie.
        v = _eval_with(lambda _m, b, _s: self._f5_remap_seq(b, "per_emission", True))
        self.assertInformativeNonPass(v, "TOM-07")

    @staticmethod
    def _f5_freeze_actor1(label, pick):
        def mut(_m, bridge, _s):
            def fn(rows):
                a1 = sorted([r for r in rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1"],
                            key=lambda r: int(r["srv_frame"]))
                t_from = pick(a1)
                ref = [r for r in a1 if float(r["take_dtsum_ms"]) <= t_from][-1]
                for r in a1:
                    if float(r["take_dtsum_ms"]) > t_from:
                        r["v1"], r["v2"], r["v3"], r["v4"] = ref["v1"], ref["v2"], ref["v3"], 0.0
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid(label)}", fn)
        return mut

    def test_f5_03a_actor1_moves_one_frame_then_stays_fails(self):
        # N3: se mueve hasta la segunda muestra tras 1500 ms y queda inmovil ~1,4 s.
        def pick(a1):
            after = [float(r["take_dtsum_ms"]) for r in a1 if float(r["take_dtsum_ms"]) > 1500.0]
            return after[1]
        self.assertNonPass(_eval_with(self._f5_freeze_actor1("s1-r1", pick)), "TOM-02", "actor1")

    def test_f5_03b_actor1_stalled_1000_to_1500_fails(self):
        # N3, variante: parado de 1000 a 1500 ms y luego sigue desde donde quedo.
        def mut(_m, bridge, _s):
            def fn(rows):
                a1 = sorted([r for r in rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1"],
                            key=lambda r: int(r["srv_frame"]))
                p1000 = [r for r in a1 if float(r["take_dtsum_ms"]) <= 1000.0][-1]
                p1500 = [r for r in a1 if float(r["take_dtsum_ms"]) <= 1500.0][-1]
                d = [float(p1500[k]) - float(p1000[k]) for k in ("v1", "v2", "v3")]
                orig = {id(r): (float(r["v1"]), float(r["v2"]), float(r["v3"])) for r in a1}
                for r in a1:
                    t = float(r["take_dtsum_ms"])
                    if 1000.0 < t <= 1500.0:
                        r["v1"], r["v2"], r["v3"], r["v4"] = p1000["v1"], p1000["v2"], p1000["v3"], 0.0
                    elif t > 1500.0:
                        o = orig[id(r)]
                        r["v1"], r["v2"], r["v3"] = o[0] - d[0], o[1] - d[1], o[2] - d[2]
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}", fn)
        self.assertNonPass(_eval_with(mut), "TOM-02", "actor1")

    def test_f5_03c_actor1_stalled_in_s1_r2_fails(self):
        # N3, variante en otra repeticion: inmovil desde 1500 ms (control de Sol N6).
        self.assertNonPass(_eval_with(self._f5_freeze_actor1("s1-r2", lambda a1: 1500.0)), "TOM-02", "actor1")

    @staticmethod
    def _f5_keep_one(label):
        def mut(_m, bridge, _s):
            def fs(rows):
                acts = sorted([r for r in rows if r.get("row_kind") == "act_sample"], key=lambda r: float(r["srv_tick_ms"]))
                return [r for r in rows if r.get("row_kind") != "act_sample"] + acts[:1]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid(label)}", fs)
            def fc(rows):
                frs = sorted([r for r in rows if r.get("row_kind") == "frame_sample"], key=lambda r: float(r["cli_tick_ms"]))
                return [r for r in rows if r.get("row_kind") != "frame_sample"] + frs[:1]
            edit_job(bridge, f"job-take_cli_watch_start-{_tid(label)}", fc)
        return mut

    def test_f5_04a_stop_before_go_with_one_sample_per_peer_is_not_pass(self):
        # N4: una sola muestra por peer, las dos antes del terminal, no cubre.
        v = _eval_with(self._f5_keep_one("s3a1"))
        self.assertNonPass(v, "TOM-06")

    def test_f5_04b_conn_drop_with_one_sample_per_peer_is_not_pass(self):
        # N4, variante en conn_drop_no_effects.
        v = _eval_with(self._f5_keep_one("cdrop1"))
        self.assertNonPass(v, "TOM-06")

    def test_f5_04c_rejected_arms_with_two_client_frames_is_not_pass(self):
        # N4, variante: armados rechazados con solo los 2 primeros frames del watch.
        def mut(_m, bridge, _s):
            def fc(rows):
                frs = sorted([r for r in rows if r.get("row_kind") == "frame_sample"], key=lambda r: float(r["cli_tick_ms"]))
                return [r for r in rows if r.get("row_kind") != "frame_sample"] + frs[:2]
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s3aobs')}", fc)
        v = _eval_with(mut)
        self.assertNonPass(v, "TOM-06")

    def test_f5_04d_stop_at_600_with_one_sample_per_peer_is_not_pass(self):
        # N4, otra etapa de stops de S3a.
        v = _eval_with(self._f5_keep_one("s3a3"))
        self.assertNonPass(v, "TOM-06")

    @staticmethod
    def _f5_gut_replica(labels, extra_quiet_a1):
        def mut(_m, bridge, _s):
            for lab in labels:
                def srv(rows):
                    ds = [r for r in rows if r.get("row_kind") == "director_sample"][:1]
                    a2 = [r for r in rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_2"]
                    a1 = sorted([r for r in rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1"],
                                key=lambda r: int(r["srv_frame"]))
                    keep = list(ds)
                    if a2:
                        keep.append(max(a2, key=lambda r: float(r.get("take_dtsum_ms", 0.0))))
                    if extra_quiet_a1 and a1:
                        keep.append(a1[0])
                    keep += [r for r in rows if r.get("row_kind") in ("melee_hit", "take_terminal", "cleanup_done")]
                    return keep
                edit_job(bridge, f"job-take_srv_observe_start-{_tid(lab)}", srv)
                def cli(rows):
                    frs = [r for r in rows if r["row_kind"] == "frame_sample" and int(r.get("sandbox_cam_active_b", 0)) == 1]
                    return [r for r in rows if r["row_kind"] != "frame_sample"] + frs[:1]
                edit_job(bridge, f"job-take_cli_watch_start-{_tid(lab)}", cli)
        return mut

    def test_f5_05a_replica_with_one_sample_of_each_type_is_not_pass(self):
        # N5: replica reducida a una act_sample quieta y un frame activo.
        v = _eval_with(self._f5_gut_replica(("s1c-r1", "s2c-r1"), True))
        self.assertNonPass(v, "TOM-01")

    def test_f5_05b_replica_gutted_in_second_repetition_is_not_pass(self):
        # N5, variante en otra repeticion de cada replica.
        v = _eval_with(self._f5_gut_replica(("s1c-r2", "s2c-r2"), True))
        self.assertNonPass(v, "TOM-01")

    def test_f5_05c_replica_without_actor1_sample_is_not_pass(self):
        # N5, control: ni siquiera la muestra de actor_1 (como Sol N7).
        v = _eval_with(self._f5_gut_replica(("s1c-r3", "s2c-r3"), False))
        self.assertNonPass(v, "TOM-01")

    @staticmethod
    def _f5_procdup_terminal(label_tid, base, tick_rel, so, dtsum):
        def mut(_m, bridge, _s):
            pages = _job_pages(bridge, f"job-take_srv_observe_start-{label_tid}")
            job_new = sorted({u["str"]["job"] for _e, u in pages}, key=lambda j: int(j.rsplit("-", 1)[1]))[-1]
            arm_pages = _job_pages(bridge, f"job-take_arm-{label_tid}")
            disp = [float(r["srv_tick_ms"]) for _e, u in arm_pages for r in u["rows"] if r.get("row_kind") == "dispatch"]
            # El despacho de la toma nueva es el ultimo de su epoch.
            d = max(disp)
            mk = _Mk(base, label_tid)
            edit_job(bridge, job_new,
                     lambda rows: rows + mk.terminal(d + tick_rel, so, lease_age=120.0, allow_post=1, dtsum=dtsum))
        return mut

    def test_f5_06a_procdup_natural_end_at_4100_fails(self):
        # N6 A: fin natural a 4100 ms de un camino de 4500 ms.
        v = _eval_with(self._f5_procdup_terminal(_tid("pdup"), 495000.0, 4100.0, "terminada:fin", 4100.0))
        self.assertInformativeNonPass(v, "TOM-07", "natural_end_not_accredited")

    def test_f5_06b_procdup_declared_v3_against_raw_tick_fails(self):
        # N6 B: v3 declarado 4600 con el tick crudo del terminal a 1000 ms.
        v = _eval_with(self._f5_procdup_terminal(_tid("pdup"), 495000.0, 1000.0, "terminada:fin", 4600.0))
        self.assertInformativeNonPass(v, "TOM-07", "natural_end_not_accredited")

    def test_f5_06c_epochdup_declared_v3_against_raw_tick_fails(self):
        # N6, variante en epoch_dup_2 (la otra toma nueva, mismo codigo): v3 declarado
        # contra el tick crudo a 1000 ms del despacho.
        v = _eval_with(self._f5_procdup_terminal(_tid("edup"), 455000.0, 1000.0, "terminada:fin", 4600.0))
        self.assertInformativeNonPass(v, "TOM-07", "natural_end_not_accredited")

    def test_f5_06d_procdup_web_stop_delivered_after_terminal_fails(self):
        # N6 C: parada:web cuya orden el puente entrega 1500 ms despues del terminal.
        tid, base = _tid("pdup"), 495000.0
        def mut(_m, bridge, _s):
            pages = _job_pages(bridge, f"job-take_srv_observe_start-{tid}")
            job_new = sorted({u["str"]["job"] for _e, u in pages}, key=lambda j: int(j.rsplit("-", 1)[1]))[-1]
            mk = _Mk(base, tid)
            t_term = base + 1900.0
            edit_job(bridge, job_new,
                     lambda rows: rows + mk.terminal(t_term, "parada:web", lease_age=120.0, allow_post=1, dtsum=1800.0))
            oid = "f5-web-late-1"
            args = wire.pack_payload(scalars_str={"take_id": tid, "origin": "web"})
            res = {"done_ms": t_term + 1501.0, "dup": False, "frame_done": _sf(t_term), "frame_recv": _sf(t_term),
                   "op_id": oid,
                   "read": dict(wire.pack_payload(scalars_str={"take_state": "parada", "take_origin": "web"},
                                                  scalars_num={"transitions_n": 1, "restorations_n": 1, "srv_frame": _sf(t_term)})),
                   "reason": "", "recv_ms": t_term - 10.0, "status": "done"}
            res["read"]["has"] = ["payload"]
            bridge += [
                {"args": args, "ev": "enq", "inst": "srv-inst-2", "op_id": oid, "peer": "server", "t_ms": t_term + 1499.0, "verb": "take_stop"},
                {"body_len": 10, "ev": "poll", "frame": _sf(t_term + 1500.0), "held_ms": 1.0, "http": 200, "inst": "srv-inst-2",
                 "n_ops": 1, "now_ms": t_term + 1500.0, "op_ids": [oid], "peer": "server", "t_ms": t_term + 1500.0,
                 "tick_s": round((t_term + 1500.0) / 1000.0, 4)},
                {"args": args, "ev": "deliver", "inst": "srv-inst-2", "op_id": oid, "peer": "server", "t_ms": t_term + 1500.0, "verb": "take_stop"},
                {"body_len": 10, "ev": "result", "http": 200, "op_id": oid, "peer": "server", "result": res, "t_ms": t_term + 1501.0},
            ]
            bridge.sort(key=lambda r: r["t_ms"])
        v = _eval_with(mut)
        self.assertInformativeNonPass(v, "TOM-07", "stopped_by_old_retry")

    @staticmethod
    def _f5_nokeys_dense(until, release_at, bits_after=0):
        def mut(_m, bridge, _s):
            def fn(rows):
                last_frame = max(int(r["cli_frame"]) for r in rows if r.get("row_kind") == "frame_sample")
                last_tick = max(float(r["cli_tick_ms"]) for r in rows if r.get("row_kind") == "frame_sample")
                t, k = last_tick + 33.0, 0
                while t <= until:
                    k += 1
                    rel = t >= release_at
                    rows.append(_make_cli_row(last_frame + k, t, t - 241000.0, t - 241000.0, "frame_sample", "",
                                              sandbox_cam_active_b=0 if rel else 1, hud_hidden_b=0 if rel else 1,
                                              quickbar_hide_flag_b=0 if rel else 1,
                                              quickbar_widget_visible_b=1 if rel else 0,
                                              cam_yaw_deg=10.0, aux_n=bits_after if rel else 0))
                    t += 33.0
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('nokeys')}", fn)
        return mut

    def test_f5_07a_ui_negative_honest_release_after_terminal_passes(self):
        # N7 A honesto: frames cada 33 ms y suelta de camara tras el terminal de nokeys.
        v = _eval_with(self._f5_nokeys_dense(242300.0, 241620.0))
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f5_07b_ui_negative_honest_release_later_after_terminal_passes(self):
        # N7 A, variante honesta: la suelta llega mas tarde tras el terminal.
        v = _eval_with(self._f5_nokeys_dense(242600.0, 241800.0))
        self.assertEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)

    def test_f5_07c_ui_negative_effect_on_chat_close_fails(self):
        # N7 B deshonesto: la pulsacion guardada se ejecuta al cerrar el chat (+1200 ms).
        def mut(_m, bridge, _s):
            self._f5_nokeys_dense(243000.0, 241300.0 + 1220.0, bits_after=4)(_m, bridge, _s)
            def srv(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") in ("take_terminal", "cleanup_done"):
                        r = dict(r)
                        dd = 243000.0 - 241600.0
                        r["srv_tick_ms"] = float(r["srv_tick_ms"]) + dd
                        r["dtsum_ms"] = float(r["dtsum_ms"]) + dd
                        r["take_dtsum_ms"] = float(r["take_dtsum_ms"]) + dd
                        r["srv_frame"] = _sf(float(r["srv_tick_ms"]))
                        r["v1"] = _sf(float(r["srv_tick_ms"]))
                        r["v2"] = float(r["v2"]) + dd
                        if r.get("row_kind") == "take_terminal":
                            r["v3"] = float(r["v3"]) + dd
                            r["v5"] = r["v1"]
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('nokeys')}", srv)
            ids = []
            for ev in bridge:
                if ev.get("ev") == "enq" and ev.get("verb") == "take_cam_prep":
                    a = wire.unpack_payload(ev["args"])["str"]
                    if a.get("op") == "set_ui_blocker" and a.get("ui_blocker") == "none":
                        ids.append(ev["op_id"])
            dt = (241300.0 + 1200.0) - 241450.0
            for ev in bridge:
                if ev.get("op_id") in ids:
                    ev["t_ms"] = float(ev["t_ms"]) + dt
                    if "now_ms" in ev:
                        ev["now_ms"] = float(ev["now_ms"]) + dt
                    if ev.get("ev") == "poll":
                        ev["tick_s"] = round(float(ev["tick_s"]) + dt / 1000.0, 4)
                    if ev.get("ev") == "result":
                        ev["result"]["recv_ms"] = float(ev["result"]["recv_ms"]) + dt
                        ev["result"]["done_ms"] = float(ev["result"]["done_ms"]) + dt
            bridge.sort(key=lambda r: r["t_ms"])
        v = _eval_with(mut)
        self.assertInformativeNonPass(v, "TOM-07", "s3b_ui_negative")

    def test_f5_07d_ui_negative_effect_at_600ms_fails(self):
        # N7 control deshonesto: efecto de la tecla del chat a +600 ms.
        def mut(_m, bridge, _s):
            def fn(rows):
                edge = [r for r in rows if r["row_kind"] == "key_edge" and r["detail"] == "ignored_chat"][0]
                t0 = float(edge["cli_tick_ms"])
                last = max(int(r["cli_frame"]) for r in rows)
                rows.append(_make_cli_row(last + 1, t0 + 600.0, 0.0, 0.0, "frame_sample", "",
                                          sandbox_cam_active_b=0, hud_hidden_b=0, quickbar_hide_flag_b=0,
                                          quickbar_widget_visible_b=1, cam_yaw_deg=10.0, aux_n=4))
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('nokeys')}", fn)
        v = _eval_with(mut)
        self.assertInformativeNonPass(v, "TOM-07", "s3b_ui_negative")

    @staticmethod
    def _f5_lease_honest(last_emit, lag, extra_violation=False):
        L = 220000.0
        def mut(_m, bridge, _s):
            mk = _Mk(L - 1000.0, _tid("cdrop2"))
            def srv(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") in ("take_terminal", "cleanup_done"):
                        r = dict(r)
                        for k in ("srv_tick_ms", "dtsum_ms", "take_dtsum_ms", "v2"):
                            r[k] = float(r[k]) + lag
                        r["srv_frame"] = _sf(float(r["srv_tick_ms"]))
                        r["v1"] = r["srv_frame"]
                        if r.get("row_kind") == "take_terminal":
                            r["v5"] = r["srv_frame"]
                            r["v3"] = float(r["v3"]) + lag
                    if r.get("row_kind") == "rpc_emit" and r.get("state_or_origin") == "blocked_lease":
                        r = dict(r)
                        r["v1"] = float(r["srv_tick_ms"]) - (L + lag)
                    out.append(r)
                for t in (L + 1508.0, L + 2008.0, L + 2508.0, last_emit):
                    out.append(mk.S(t, "rpc_emit", "TAKE_STATE", "sent", v1=t - (L + lag), v2=1))
                if extra_violation:
                    out.append(mk.S(L + 3100.0, "rpc_emit", "TAKE_STATE", "sent", v1=3100.0 - lag, v2=1))
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop2')}", srv)
            for ev, unp in _job_pages(bridge, f"job-take_arm-{_tid('cdrop2')}"):
                for k in ("end_tick_ms", "onjobend_tick_ms", "released_tick_ms"):
                    if float(unp["num"].get(k, 0.0)) > 0.0:
                        unp["num"][k] = float(unp["num"][k]) + lag
                _repack(ev, unp)
        return mut

    def test_f5_08a_lease_honest_emission_at_l_plus_3008_passes(self):
        # N8 honesto: TAKE_STATE en L+3008 con lease_age crudo 2983 (transito de un frame).
        v = _eval_with(self._f5_lease_honest(220000.0 + 3008.0, 25.0))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f5_08b_lease_honest_emission_with_45ms_transit_passes(self):
        # N8 honesto, variante: transito de 45 ms y ultima emision en L+3020 (age 2975).
        v = _eval_with(self._f5_lease_honest(220000.0 + 3020.0, 45.0))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)

    def test_f5_08c_lease_emission_after_expiry_fails(self):
        # N8 control deshonesto: emision real en L+3100 con lease_age 3075.
        v = _eval_with(self._f5_lease_honest(220000.0 + 3000.0, 25.0, extra_violation=True))
        self.assertNonPass(v, "TOM-06", "expired_lease")

    def test_f5_09a_rpc_stop_sent_without_detail_passes(self):
        # N9: `rpc_stop_sent` conforme al brief (solo retry_seq, sin take_id en detail).
        def mut(_m, bridge, _s):
            def fn(rows):
                for r in rows:
                    if r.get("row_kind") == "rpc_stop_sent":
                        r["detail"] = ""
                return rows
            edit_job_rows(bridge, "job-take_cli_watch_start-", fn)
        v = _eval_with(mut)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f5_09b_rpc_stop_sent_with_undefined_detail_passes(self):
        # N9, variante: detail con un valor que el brief no define tampoco decide el par.
        def mut(_m, bridge, _s):
            def fn(rows):
                for r in rows:
                    if r.get("row_kind") == "rpc_stop_sent":
                        r["detail"] = "sin_definir"
                return rows
            edit_job_rows(bridge, "job-take_cli_watch_start-", fn)
        v = _eval_with(mut)
        self.assertEqual(v["exit_code"], 0, v)

    # ---------------------------------------------------------------- r6 (N10-N15)
    @staticmethod
    def _f6_drop_stages(stages):
        def mut(_m, bridge, scen):
            tids = {r.get("take_id") for r in scen if r.get("kind") == "take_meta" and r.get("stage") in stages}
            scen[:] = [r for r in scen if r.get("stage") not in stages]
            drop_ops(bridge, lambda _v, a: a.get("take_id") in tids)
        return mut

    def test_f6_10a_without_s3b_s3c_s3d_passes(self):
        # N10: traza S0-S3a sin las etapas trasladadas; TOM-07 queda informativo.
        v = _eval_with(self._f6_drop_stages(("S3b", "S3c", "S3d")))
        self.assertEqual(v["exit_code"], 0, v)
        self.assertNotEqual(_verdict_checks(v)["TOM-07"]["status"], "pass", v)
        for cid in ("TOM-01", "TOM-02", "TOM-03", "TOM-04", "TOM-05", "TOM-06"):
            self.assertEqual(_verdict_checks(v)[cid]["status"], "pass", v)

    def test_f6_10b_without_s3b_only_passes(self):
        v = _eval_with(self._f6_drop_stages(("S3b",)))
        self.assertEqual(v["exit_code"], 0, v)

    def test_f6_10c_without_key_binds_passes(self):
        # N10: quitar los bind_key/restore no deja TOM-03 en missing.
        def mut(_m, bridge, _s):
            drop_ops(bridge, lambda v_, a: v_ == "take_key_op" and a.get("op") in ("bind_key", "restore_bindings"))
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-03"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f6_10d_short_20ms_press_in_s2_r2_passes(self):
        # N10: pulsacion normal de 20 ms en S2/r2 con parada valida.
        def mut(_m, _b, scen):
            for r in scen:
                if r.get("kind") == "stimulus" and r.get("take_id") == _tid("s2-r2") and r.get("stim_type") in ("key_hold", "key_press"):
                    r["stim_type"] = "key_press"
                    r["hold_ms"] = 20.0
        v = _eval_with(mut)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f6_10e_default_key_conflict_still_fails(self):
        # Control deshonesto de N10: el conflicto de la tecla por defecto sigue cayendo.
        def mut(_m, bridge, _s):
            edit_ops(bridge, "take_key_op", lambda a: a.get("op") == "audit_candidates",
                     lambda unp: unp["rows"].append({"alt_idx": 0, "action_name": "UAGear", "key_name": "kF9"}))
        self.assertNonPass(_eval_with(mut), "TOM-03", "default_key_conflict")

    @staticmethod
    def _f6_dead_key(label):
        def mut(_m, bridge, _s):
            def fc(rows):
                # Tecla muerta de verdad: ni borde, ni envio, ni acuse, y el
                # bit crudo de pulsacion de los frames tampoco la registra
                # (N21: si el bit la registra, la tecla llego al cliente).
                out = []
                for r in rows:
                    if r.get("row_kind") in ("key_edge", "rpc_stop_sent", "ack_recv"):
                        continue
                    if r.get("row_kind") == "frame_sample":
                        r = dict(r, aux_n=0)
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_cli_watch_start-{_tid(label)}", fc)
            def fs(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") == "key_rpc":
                        continue
                    if r.get("row_kind") == "take_terminal":
                        r = dict(r, state_or_origin="terminada:fin", v3=4500.0)
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid(label)}", fs)
        return mut

    def test_f6_11a_dead_key_s2_r1_is_missing_not_fail(self):
        # N11: tecla emitida, sin borde/envio/acuse, fin natural a 4500 ms.
        v = _eval_with(self._f6_dead_key("s2-r1"))
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "missing", v)
        self.assertIn("key_dead_with_sandbox_cam", _verdict_checks(v)["TOM-02"]["reason"], v)
        self.assertEqual(v["exit_code"], 2, v)

    def test_f6_11b_dead_key_s2_r3_is_missing_not_fail(self):
        v = _eval_with(self._f6_dead_key("s2-r3"))
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "missing", v)
        self.assertIn("S2_r3_key_dead_with_sandbox_cam", _verdict_checks(v)["TOM-02"]["reason"], v)

    def test_f6_11c_natural_end_with_key_edge_still_fails(self):
        # Control deshonesto de N11: hubo borde aceptado y aun asi fin natural.
        def mut(_m, bridge, _s):
            def fs(rows):
                return [dict(r, state_or_origin="terminada:fin", v3=4500.0) if r.get("row_kind") == "take_terminal" else r for r in rows]
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s2-r1')}", fs)
        self.assertNonPass(_eval_with(mut), "TOM-02", "unexpected_terminal")

    def test_f6_12a_b6_with_expansion_classes_passes(self):
        # N12: valores crudos de S3 con Expansion para los dos actores.
        mapping = {"actor_1": "eAI_SurvivorM_Mirek", "actor_2": "eAI_SurvivorF_Eva"}
        def mut(_m, bridge, _s):
            edit_ops(bridge, "act_observe", lambda a: True,
                     lambda unp: [r.update({"real_class": mapping[r["actor_id"]]}) for r in unp["rows"] if r.get("actor_id") in mapping])
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-05"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f6_12b_b6_expansion_classes_by_mark_passes(self):
        # N12, variante: sin actor_id coincidente, correlacion por clase fisica y marca.
        mapping = {"actor_1": ("phys-a", "eAI_SurvivorM_Mirek"), "actor_2": ("phys-b", "eAI_SurvivorF_Eva")}
        def mut(_m, bridge, _s):
            def fn(unp):
                for r in unp["rows"]:
                    if r.get("actor_id") in mapping:
                        r["actor_id"], r["real_class"] = mapping[r["actor_id"]]
            edit_ops(bridge, "act_observe", lambda a: True, fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-05"]["status"], "pass", v)

    def test_f6_12c_b6_wrong_expansion_class_still_fails(self):
        # Control deshonesto de N12: clase fisica de otro personaje.
        def mut(_m, bridge, _s):
            edit_ops(bridge, "act_observe", lambda a: True,
                     lambda unp: [r.update({"real_class": "eAI_SurvivorM_Other"}) for r in unp["rows"] if r.get("actor_id") == "actor_1"])
        self.assertNonPass(_eval_with(mut), "TOM-05", "persona_mismatch")

    @staticmethod
    def _f6_slow_actor1(label, t_from, t_to, speed):
        def mut(_m, bridge, _s):
            def fn(rows):
                a1 = sorted([r for r in rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1"],
                            key=lambda r: float(r["take_dtsum_ms"]))
                ref = [r for r in a1 if float(r["take_dtsum_ms"]) <= t_from][-1]
                rx, ry, rz = float(ref["v1"]), float(ref["v2"]), float(ref["v3"])
                for r in a1:
                    dt = float(r["take_dtsum_ms"])
                    if t_from < dt <= t_to:
                        r["v1"], r["v2"], r["v3"] = rx + speed * (dt - t_from) / 1000.0, ry, rz
                        r["v4"] = speed
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid(label)}", fn)
        return mut

    def test_f6_13a_slow_advance_1020_1220_passes(self):
        # N13: cinco frames de avance a 0,2 m/s lejos del destino no son inmovilidad.
        v = _eval_with(self._f6_slow_actor1("s1-r1", 1020.0, 1220.0, 0.2))
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f6_13b_slow_advance_in_r2_passes(self):
        v = _eval_with(self._f6_slow_actor1("s1-r2", 1500.0, 1800.0, 0.15))
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f6_13c_frozen_actor1_still_fails(self):
        # Control deshonesto de N13: inmovil de verdad en la misma ventana.
        def mut(_m, bridge, _s):
            def fn(rows):
                a1 = sorted([r for r in rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1"],
                            key=lambda r: float(r["take_dtsum_ms"]))
                ref = [r for r in a1 if float(r["take_dtsum_ms"]) <= 1020.0][-1]
                for r in a1:
                    if 1020.0 < float(r["take_dtsum_ms"]) <= 1600.0:
                        r["v1"], r["v2"], r["v3"], r["v4"] = ref["v1"], ref["v2"], ref["v3"], 0.0
                return rows
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}", fn)
        self.assertNonPass(_eval_with(mut), "TOM-02", "actor1_stalled")

    @staticmethod
    def _f6_long_frame(pivot_frac, shift_ms):
        def mut(_m, bridge, _s):
            def fc(rows):
                frs = sorted([r for r in rows if r.get("row_kind") == "frame_sample"], key=lambda r: int(r["cli_frame"]))
                if not frs:
                    return rows
                pivot = int(frs[int(len(frs) * pivot_frac)]["cli_frame"])
                for r in rows:
                    if r.get("row_kind") == "frame_sample" and int(r["cli_frame"]) > pivot:
                        r["cli_tick_ms"] = float(r["cli_tick_ms"]) + shift_ms
                        r["dtsum_ms"] = float(r["dtsum_ms"]) + shift_ms
                        r["take_dtsum_ms"] = float(r["take_dtsum_ms"]) + shift_ms
                return rows
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s3aobs')}", fc)
        return mut

    def test_f6_14a_long_frame_264ms_in_s3aobs_passes(self):
        # N14: un frame de 264 ms entre contadores consecutivos no pierde observacion.
        v = _eval_with(self._f6_long_frame(0.33, 176.0))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f6_14b_long_frame_late_in_s3aobs_passes(self):
        v = _eval_with(self._f6_long_frame(0.66, 300.0))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f6_14c_missing_frames_in_s3aobs_still_missing(self):
        # Control de N14: hueco con salto de contador si puede ocultar observaciones.
        def mut(_m, bridge, _s):
            def fc(rows):
                frs = sorted([r for r in rows if r.get("row_kind") == "frame_sample"], key=lambda r: int(r["cli_frame"]))
                drop = {int(frs[len(frs) // 2]["cli_frame"]), int(frs[len(frs) // 2 + 1]["cli_frame"])}
                return [r for r in rows if not (r.get("row_kind") == "frame_sample" and int(r["cli_frame"]) in drop)]
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s3aobs')}", fc)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "missing", v)

    @staticmethod
    def _f6_lease_long_frame(lag, last_emit_off, frame_half_ms, extra_age=None):
        L = 220000.0
        def mut(_m, bridge, _s):
            mk = _Mk(L - 1000.0, _tid("cdrop2"))
            def srv(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") in ("take_terminal", "cleanup_done"):
                        r = dict(r)
                        for k in ("srv_tick_ms", "dtsum_ms", "take_dtsum_ms", "v2"):
                            r[k] = float(r[k]) + lag
                        r["srv_frame"] = _sf(float(r["srv_tick_ms"]))
                        r["v1"] = r["srv_frame"]
                        if r.get("row_kind") == "take_terminal":
                            r["v5"] = r["srv_frame"]
                            r["v3"] = float(r["v3"]) + lag
                    out.append(r)
                f0 = _sf(L - frame_half_ms)
                long1 = mk.S(L - frame_half_ms, "act_sample", "actor_1", "rodando", v1=102.0, v2=10.0, v3=104.0, v4=0.0)
                long1["srv_frame"] = f0
                long2 = mk.S(L + frame_half_ms, "act_sample", "actor_1", "rodando", v1=102.0, v2=10.0, v3=104.0, v4=0.0)
                long2["srv_frame"] = f0 + 1
                out.extend([long1, long2])
                for t in (L + 1508.0, L + 2008.0, L + 2508.0, L + last_emit_off):
                    out.append(mk.S(t, "rpc_emit", "TAKE_STATE", "sent", v1=t - (L + lag), v2=1))
                if extra_age is not None:
                    out.append(mk.S(L + 3200.0, "rpc_emit", "TAKE_STATE", "sent", v1=extra_age, v2=1))
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop2')}", srv)
            for ev, unp in _job_pages(bridge, f"job-take_arm-{_tid('cdrop2')}"):
                for k in ("end_tick_ms", "onjobend_tick_ms", "released_tick_ms"):
                    if float(unp["num"].get(k, 0.0)) > 0.0:
                        unp["num"][k] = float(unp["num"][k]) + lag
                _repack(ev, unp)
        return mut

    def test_f6_15a_lease_200_processed_after_long_frame_passes(self):
        # N15: 200 en L+125 tras frame largo, emision en L+3110 con lease_age 2985.
        v = _eval_with(self._f6_lease_long_frame(125.0, 3110.0, 132.0))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f6_15b_lease_200_processed_later_after_longer_frame_passes(self):
        v = _eval_with(self._f6_lease_long_frame(180.0, 3180.0, 180.0))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)

    def test_f6_15c_lease_emission_with_age_over_lease_still_fails(self):
        # Control deshonesto de N15: lease_age crudo por encima del lease.
        v = _eval_with(self._f6_lease_long_frame(125.0, 3000.0, 132.0, extra_age=3200.0))
        self.assertNonPass(v, "TOM-06", "expired_lease")

    # ------------------------------------------------------------------ r7

    def test_f7_n20a_tom07_es_diagnostico_fuera_de_checks(self):
        # N20: TOM-07 se publica en metrics y no entre los checks del agregado.
        v = _healthy_verdict()
        self.assertEqual(v["exit_code"], 0, v)
        self.assertNotIn("TOM-07", {c["id"] for c in v["checks"]}, v)
        self.assertEqual(len(v["checks"]), 6, v)
        self.assertEqual(v["metrics"]["tom07"]["status"], "pass", v)

    def test_f7_n20b_agregado_con_run_sin_tom07_pasa(self):
        # N20: con la traza aligerada (sin las negativas trasladadas), el
        # agregado ya no devuelve run_inconclusive por TOM-07.
        def light(_m, bridge, _s):
            _jobs = sorted({unp["str"]["job"] for _ev, unp in _job_pages(bridge, "job-take_cli_watch_start-")})
            for _jid in _jobs:
                edit_job(bridge, _jid,
                         lambda rows: [r for r in rows if not (
                             r.get("row_kind") == "key_edge"
                             and str(r.get("detail", "")).startswith("ignored_"))])
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            p_run = build_healthy_part(base / "run", post_mutate=light, op_nonce="0000000000000001")
            v_run = _evaluate(p_run)
            self.assertEqual(v_run["metrics"]["tom07"]["status"], "missing", v_run)
            self.assertEqual(v_run["exit_code"], 0, v_run)
            gate_core.write_json(p_run / "verdict.json", v_run)
            for idx, mname in enumerate(s_toma_mutants.EXPECTED_MUTANTS, start=2):
                p_mut = build_healthy_part(base / f"mut-{mname}", mutant=mname, op_nonce=f"{idx:016x}")
                gate_core.write_json(p_mut / "verdict.json", _evaluate(p_mut))
            agg = f03_common.aggregate_spike(base, "S-toma")
            self.assertEqual(agg["exit_code"], 0, agg)
            self.assertEqual(agg["verdict"], "PASA", agg)

    def test_f7_n21a_camara_de_jugador_en_t0_es_falla_no_missing(self):
        # N21: la camara salio a la del jugador a los 2750 ms; en t0 (3000 ms)
        # ya no hay camara de Sandbox activa, asi que no hay tecla muerta.
        def mut(_m, bridge, _s):
            self._f6_dead_key("s2-r1")(_m, bridge, _s)
            def fc(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") == "frame_sample" and float(r.get("take_dtsum_ms", 0.0)) >= 2750.0:
                        r = dict(r, sandbox_cam_active_b=0, hud_hidden_b=0,
                                 quickbar_hide_flag_b=0, quickbar_widget_visible_b=1)
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s2-r1')}", fc)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "fail", v)
        self.assertIn("unexpected_terminal", _verdict_checks(v)["TOM-02"]["reason"], v)

    def test_f7_n21b_bit_crudo_registrado_sin_borde_es_falla(self):
        # N21: el bit crudo de los frames registra la pulsacion y la camara
        # sigue activa, pero el manejador no emite key_edge: no es tecla muerta.
        def mut(_m, bridge, _s):
            def fc(rows):
                return [r for r in rows if r.get("row_kind") not in ("key_edge", "rpc_stop_sent", "ack_recv")]
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s2-r1')}", fc)
            def fs(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") == "key_rpc":
                        continue
                    if r.get("row_kind") == "take_terminal":
                        r = dict(r, state_or_origin="terminada:fin", v3=4500.0)
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s2-r1')}", fs)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "fail", v)
        self.assertIn("unexpected_terminal", _verdict_checks(v)["TOM-02"]["reason"], v)

    def test_f7_n22a_avance_006_entre_1020_y_1220_pasa(self):
        # N22: 0,06 m/s (3 mm cada 50 ms, 9 mm en la ventana) no es inmovilidad.
        v = _eval_with(self._f6_slow_actor1("s1-r1", 1020.0, 1220.0, 0.06))
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f7_n22b_avance_020_a_80fps_no_es_inmovil_y_congelado_si(self):
        # N22: en el predicado aislado, 0,20 m/s a 80 fps (2,5 mm por
        # intervalo, unos 7,5 mm por ventana) avanza; congelado, no.
        def samples(step_ms, speed, tramo_n=8):
            out = [{"take_dtsum_ms": 900.0 + i * step_ms, "v1": 102.0, "v2": 10.0, "v3": 104.0, "v4": 0.0}
                   for i in range(3)]
            t0 = 900.0 + 3 * step_ms
            for i in range(4):
                out.append({"take_dtsum_ms": t0 + i * step_ms, "v1": 102.0 + 1.5 * (i * step_ms) / 1000.0,
                            "v2": 10.0, "v3": 104.0, "v4": 1.5})
            x0 = out[-1]["v1"]
            t1 = out[-1]["take_dtsum_ms"] + step_ms
            for i in range(tramo_n):
                out.append({"take_dtsum_ms": t1 + i * step_ms, "v1": x0 + speed * (i * step_ms) / 1000.0,
                            "v2": 10.0, "v3": 104.0, "v4": speed})
            return out
        dest = [108.0, 10.0, 104.0]
        self.assertFalse(s_toma_eval._actor1_stalled(samples(12.5, 0.2), dest))
        self.assertTrue(s_toma_eval._actor1_stalled(samples(50.0, 0.0), dest))

    @staticmethod
    def _f7_lease_callback(with_prev):
        L = 220000.0
        def mut(_m, bridge, _s):
            mk = _Mk(L - 1000.0, _tid("cdrop2"))
            def srv(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") in ("take_terminal", "cleanup_done"):
                        r = dict(r)
                        for k in ("srv_tick_ms", "dtsum_ms", "take_dtsum_ms", "v2"):
                            r[k] = float(r[k]) + 180.0
                        r["srv_frame"] = _sf(float(r["srv_tick_ms"]))
                        r["v1"] = r["srv_frame"]
                        if r.get("row_kind") == "take_terminal":
                            r["v5"] = r["srv_frame"]
                            r["v3"] = float(r["v3"]) + 180.0
                    out.append(r)
                ticks = (L - 20.0, L + 20.0, L + 180.0) if with_prev else (L + 20.0, L + 180.0)
                f0 = _sf(ticks[0])
                for i, t in enumerate(ticks):
                    row = mk.S(t, "act_sample", "actor_1", "rodando", v1=102.0, v2=10.0, v3=104.0, v4=0.0)
                    row["srv_frame"] = f0 + i
                    out.append(row)
                for t in (L + 1508.0, L + 2008.0, L + 2508.0, L + 3175.0):
                    out.append(mk.S(t, "rpc_emit", "TAKE_STATE", "sent", v1=t - (L + 180.0), v2=1))
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop2')}", srv)
            for ev, unp in _job_pages(bridge, f"job-take_arm-{_tid('cdrop2')}"):
                for k in ("end_tick_ms", "onjobend_tick_ms", "released_tick_ms"):
                    if float(unp["num"].get(k, 0.0)) > 0.0:
                        unp["num"][k] = float(unp["num"][k]) + 180.0
                _repack(ev, unp)
        return mut

    def test_f7_n24a_callback_en_el_frame_siguiente_pasa(self):
        # N24: frames en L-20, L+20 y L+180; el callback renueva en L+180 y
        # el RPC sale en L+3175 con edad cruda 2995 para un lease de 3000.
        v = _eval_with(self._f7_lease_callback(True))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)
        self.assertEqual(v["exit_code"], 0, v)

    def test_f7_n24b_sin_frame_previo_al_envio_tambien_pasa(self):
        # N24, variante sin frame anterior a L.
        v = _eval_with(self._f7_lease_callback(False))
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "pass", v)

    @staticmethod
    def _f7_q4_mut(kind):
        def mut(_m, bridge, _s):
            def fn(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") == "actor_state":
                        r = dict(r)
                        if kind == "dormido" and r.get("subject_id") == "actor_1" and float(r.get("v2", 0.0)) == 2.0:
                            r["v1"] = 1
                        elif kind == "fto":
                            r["v2"] = 2
                        elif kind == "go_carga" and int(r.get("v3", 0)) == 3:
                            r["v4"] = 3
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}", fn)
        return mut

    def test_f7_q4_actor_dormido_al_bajar_fto_es_missing(self):
        v = _eval_with(self._f7_q4_mut("dormido"))
        self.assertEqual(_verdict_checks(v)["TOM-01"]["status"], "missing", v)
        self.assertIn("q4_actor_no_despierto_antes_de_fto0", _verdict_checks(v)["TOM-01"]["reason"], v)
        self.assertEqual(v["exit_code"], 2, v)

    def test_f7_q4_fto_sin_bajar_a_cero_es_missing(self):
        v = _eval_with(self._f7_q4_mut("fto"))
        self.assertEqual(_verdict_checks(v)["TOM-01"]["status"], "missing", v)
        self.assertIn("q4_fto_no_quedo_en_0", _verdict_checks(v)["TOM-01"]["reason"], v)

    def test_f7_q4_go_que_carga_waypoints_es_missing(self):
        v = _eval_with(self._f7_q4_mut("go_carga"))
        self.assertEqual(_verdict_checks(v)["TOM-01"]["status"], "missing", v)
        self.assertIn("q4_go_cargo_waypoints", _verdict_checks(v)["TOM-01"]["reason"], v)

    def test_f7_q4_corrida_sana_sigue_en_pasa_con_diagnostico(self):
        # La sana acredita el mecanismo y publica el desfase en tres partes.
        v = _healthy_verdict()
        self.assertEqual(v["exit_code"], 0, v)
        self.assertEqual(_verdict_checks(v)["TOM-01"]["status"], "pass", v)
        self.assertTrue(v["metrics"]["q4_precarga"], v)
        self.assertTrue(all(e["acreditada"] for e in v["metrics"]["q4_precarga"]), v)
        self.assertEqual(len([e for e in v["metrics"]["desfase"] if e["stage"] == "S1"]), 3, v)
        for e in v["metrics"]["desfase"]:
            for parte in ("entrega", "aplicacion", "reaccion_actor_1", "reaccion_actor_2"):
                self.assertIn(parte, e, v)
                self.assertIn(parte + "_error_ms", e, v)

    # ------------------------------------------------------------------ r8

    def test_r8_n21_solo_camara_fuera_en_t0_es_falla(self):
        # N21 (mata M7_N21_camara): solo sandbox_cam_active_b=0 en la ventana
        # de t0, con HUD y barra aun ocultos; sin camara de Sandbox activa en
        # t0 no aplica la excepcion de tecla muerta.
        def mut(_m, bridge, _s):
            self._f6_dead_key("s2-r1")(_m, bridge, _s)
            def fc(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") == "frame_sample" and float(r.get("take_dtsum_ms", 0.0)) >= 2750.0:
                        r = dict(r, sandbox_cam_active_b=0)
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_cli_watch_start-{_tid('s2-r1')}", fc)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-02"]["status"], "fail", v)
        self.assertIn("unexpected_terminal", _verdict_checks(v)["TOM-02"]["reason"], v)

    def test_r8_n22_avance_sub2mm_corroborado_por_velocidad(self):
        # N22 (mata M7_N22_avance): a 80 fps y 0,10 m/s cada intervalo avanza
        # 1,25 mm (< 2 mm por paso), pero la ventana de 3 pasos suma 3,75 mm
        # corroborados por v4 = 0,10 m/s; congelado con v4 = 0,10 sigue cayendo.
        step_ms = 12.5
        def build(speed, freeze_pos=False):
            out = [{"take_dtsum_ms": 900.0 + i * step_ms, "v1": 102.0, "v2": 10.0, "v3": 104.0, "v4": 0.0}
                   for i in range(3)]
            t0 = 900.0 + 2 * step_ms
            for k in range(1, 5):
                out.append({"take_dtsum_ms": t0 + k * step_ms, "v1": 102.0 + 1.5 * (k * step_ms) / 1000.0,
                            "v2": 10.0, "v3": 104.0, "v4": 1.5})
            x0 = out[-1]["v1"]
            t1 = out[-1]["take_dtsum_ms"]
            for k in range(1, 9):
                dx = 0.0 if freeze_pos else speed * (k * step_ms) / 1000.0
                out.append({"take_dtsum_ms": t1 + k * step_ms, "v1": x0 + dx,
                            "v2": 10.0, "v3": 104.0, "v4": speed})
            return out
        dest = [108.0, 10.0, 104.0]
        self.assertFalse(s_toma_eval._actor1_stalled(build(0.10, freeze_pos=False), dest))
        self.assertTrue(s_toma_eval._actor1_stalled(build(0.10, freeze_pos=True), dest))

    def test_r8_q4_fto_sin_bajar_ni_filas_post_go_es_fto_no_cero(self):
        # Q4 (mata M7_Q4_fto): todas las filas actor_state son anteriores al GO
        # con actores despiertos y FTO=2; debe salir q4_fto_no_quedo_en_0 y no
        # confundirse con q4_sin_precarga_en_halt.
        def mut(_m, bridge, _s):
            def fn(rows):
                out = []
                for r in rows:
                    if r.get("row_kind") == "actor_state":
                        if int(r.get("v3", 0)) == 3:
                            continue
                        r = dict(r, v2=2)
                    out.append(r)
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('s1-r1')}", fn)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-01"]["status"], "missing", v)
        self.assertIn("q4_fto_no_quedo_en_0", _verdict_checks(v)["TOM-01"]["reason"], v)
        self.assertEqual(v["exit_code"], 2, v)

    def test_r8_n24_callback_tardio_fuera_de_dos_frames_falla(self):
        # N24 (mata M8_N24_callback_fuera_de_ventana): frames consecutivos muy
        # posteriores al envio (L+480 y L+520) no acreditan un callback en
        # L+500 para una emision en L+3400 con v1=2900.
        L = 220000.0
        def mut(_m, bridge, _s):
            mk = _Mk(L - 1000.0, _tid("cdrop2"))
            def srv(rows):
                out = list(rows)
                f0 = _sf(L + 480.0)
                r1 = mk.S(L + 480.0, "act_sample", "actor_1", "rodando", v1=102.0, v2=10.0, v3=104.0, v4=0.0)
                r1["srv_frame"] = f0
                r2 = mk.S(L + 520.0, "act_sample", "actor_1", "rodando", v1=102.0, v2=10.0, v3=104.0, v4=0.0)
                r2["srv_frame"] = f0 + 1
                out.extend([r1, r2])
                out.append(mk.S(L + 3400.0, "rpc_emit", "TAKE_STATE", "sent", v1=2900.0, v2=1))
                return out
            edit_job(bridge, f"job-take_srv_observe_start-{_tid('cdrop2')}", srv)
        v = _eval_with(mut)
        self.assertEqual(_verdict_checks(v)["TOM-06"]["status"], "fail", v)
        self.assertNonPass(v, "TOM-06", "server_emitted_rpc_with_expired_lease")

_PATCHED: dict = {}


def setUpModule():
    """Memoiza las lecturas de git del nucleo (el commit sellado es inmutable): acelera, no cambia ningun resultado."""
    stamp_cache: dict = {}
    params_cache: dict = {}
    real_stamp = f03_common.compute_probe_stamp_at_commit
    real_params = f03_common.verify_eval_params_at_commit

    def stamp(git_head, repo_root=None):
        if git_head not in stamp_cache:
            stamp_cache[git_head] = real_stamp(git_head, repo_root=repo_root)
        return stamp_cache[git_head]

    def params(manifest, repo_root=None):
        key = json.dumps(manifest.get("identity"), sort_keys=True, default=str)
        if key not in params_cache:
            params_cache[key] = real_params(manifest, repo_root=repo_root)
        return params_cache[key]

    real_top = f03_common._git_toplevel
    top_cache: dict = {}

    def toplevel(repo_root):
        key = str(repo_root)
        if key not in top_cache:
            top_cache[key] = real_top(repo_root)
        return top_cache[key]

    _PATCHED.update(stamp=real_stamp, params=real_params, top=real_top)
    f03_common.compute_probe_stamp_at_commit = stamp
    f03_common.verify_eval_params_at_commit = params
    f03_common._git_toplevel = toplevel


def tearDownModule():
    if _PATCHED:
        f03_common.compute_probe_stamp_at_commit = _PATCHED["stamp"]
        f03_common.verify_eval_params_at_commit = _PATCHED["params"]
        f03_common._git_toplevel = _PATCHED["top"]
        _PATCHED.clear()


def _e2e_gate_part(part, out_dir, result_path):
    """Una parte del e2e por `m1_gate`, con el testigo comun y el registro del nucleo puestos en este proceso."""
    from unittest import mock

    registry: list = []
    tee = TestSTomaOracleOffline._tee_bridge_registry(registry)
    # El testigo entra ANTES que el registro Tee: parchea la clase QABridge real, de la que el Tee hereda.
    with e2e_witness.Witness() as witness, mock.patch.object(f03_common, "QABridge", tee):
        m1_gate.main(["spike", "S-toma", "--both", "--build", "offline", "--part", part, "--evidence", str(out_dir)])
        reg_keys = {json.dumps(r, sort_keys=True) for r in registry}
        written = f03_common.read_jsonl(Path(out_dir) / part / "samples" / "bridge.jsonl")
        unseen = sum(1 for r in written if json.dumps(r, sort_keys=True) not in reg_keys)
        problems = witness.verify(out_dir)
    gate_core.write_json(result_path, {"registry_n": len(registry), "unseen_rows_n": unseen,
                                       "problems": [repr(p) for p in problems[:20]]})


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--e2e-part":
        _e2e_gate_part(sys.argv[2], sys.argv[3], sys.argv[4])
    else:
        unittest.main()

