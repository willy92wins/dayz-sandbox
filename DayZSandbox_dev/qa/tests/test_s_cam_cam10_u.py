"""Tests unitarios de CAM-10 para el tope de incertidumbre ``u`` del ``job_stop``.

Verifica con datos sinteticos (mismo esquema que ``tests/test_s_cam_offline.py``):
- ``u = 110 ms`` con recuperacion buena da ``pass``.
- ``u = 150.1 ms`` con la misma recuperacion da ``missing`` / ``u_over_150ms``.
- ``u = 110 ms`` con respuesta a A a 895 ms de ``t0`` da ``fail`` /
  ``recovery_over_1s`` (la suma 895 + 110 = 1005 >= 1000 ms), mientras que esa
  misma traza con ``u = 100 ms`` (895 + 100 = 995 < 1000 ms) da ``pass``.
"""

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import s_cam_eval

CLIENT_INST = "cd" * 16
ANCHOR_Y = 300.0
T0_MS = 1000.0
SEND_H_MS = 500.0
BURST_A_H_MS = 750.0
STEP_MS = 5.0


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


def _control_recovery_rows(
    *,
    response_a_ms: float,
    peak_a_ms: float,
    inversion_b_ms: float,
    end_ms: float,
) -> list:
    rows = []
    n_steps = int(round(end_ms / STEP_MS))
    for i in range(n_steps + 1):
        rel = i * STEP_MS
        tick = T0_MS + rel
        frame = 5000.0 + i
        if rel < response_a_ms:
            psi = 0.0
        elif rel < peak_a_ms:
            psi = 5.0
        elif rel < inversion_b_ms:
            psi = 8.0
        else:
            psi = -2.0
        dx = math.sin(math.radians(psi))
        dz = math.cos(math.radians(psi))
        rows.append(
            [
                float(i),
                frame,
                tick,
                rel,
                4500.0,
                ANCHOR_Y,
                9800.0,
                dx,
                0.0,
                dz,
                0.70,
                4500.0,
                ANCHOR_Y,
                9800.0,
                dx,
                0.0,
                dz,
                0.0,
            ]
        )
    return rows


def _write_cam10_part(
    part_dir: Path,
    *,
    u_ms: float,
    response_a_ms: float,
    peak_a_ms: float,
    inversion_b_ms: float,
    burst_b_h_ms: float,
    end_ms: float,
) -> Path:
    samples = part_dir / "samples"
    samples.mkdir(parents=True, exist_ok=True)
    ack_h_ms = SEND_H_MS + float(u_ms)

    scenario = [
        {
            "ev": "state",
            "phase": "SCAM-S5",
            "step": "hud_preset",
            "op_id": "op-hud-preset",
            "peer_inst": CLIENT_INST,
            "t_ms": 0.0,
            "h_ms": 0.0,
            "read_nk": {
                "flags_mask": 258.0,
                "saved_flags_mask": 258.0,
                "aux_vis_mask": 34.0,
                "saved_aux_vis_mask": 34.0,
            },
            "read_sk": {"cam_job_state": ""},
        },
        {
            "ev": "op",
            "phase": "SCAM-S5",
            "step": "sample_s5_start",
            "verb": "scam_sample_start",
            "role": "client",
            "op_id": "sample-job",
            "peer_inst": CLIENT_INST,
            "status": "done",
            "reason": "",
            "recv_ms": 0.0,
            "done_ms": 0.0,
            "read_nk": {},
            "read_sk": {"job": "sample-job"},
        },
        {
            "ev": "op",
            "phase": "SCAM-S5",
            "step": "path_s5_start",
            "verb": "scam_path_start",
            "role": "client",
            "op_id": "cam-job",
            "peer_inst": CLIENT_INST,
            "status": "done",
            "reason": "",
            "recv_ms": 0.0,
            "done_ms": 0.0,
            "read_nk": {},
            "read_sk": {"job": "cam-job"},
        },
        {
            "ev": "op",
            "phase": "SCAM-S5",
            "step": "stop_op",
            "verb": "job_stop",
            "role": "client",
            "op_id": "op-stop",
            "peer_inst": CLIENT_INST,
            "status": "done",
            "reason": "",
            "recv_ms": T0_MS,
            "done_ms": T0_MS + 1.0,
            "read_nk": {},
            "read_sk": {"job": "cam-job", "state": "stopped", "reason": ""},
        },
        {
            "ev": "stop",
            "phase": "SCAM-S5",
            "step": "stop",
            "job_id": "cam-job",
            "stop_send_h_ms": SEND_H_MS,
            "stop_ack_h_ms": ack_h_ms,
            "stop_recv_ms": T0_MS,
            "stop_done_ms": T0_MS + 1.0,
            "u_ms": float(u_ms),
        },
    ]
    for i in range(5):
        scenario.append(
            {
                "ev": "pulse",
                "phase": "SCAM-S5",
                "step": f"a{i}",
                "burst": "A",
                "seq_n": i,
                "dx_px": 40.0,
                "issued_h_ms": BURST_A_H_MS + 40.0 * i,
                "kind": "mouse_move",
            }
        )
    for i in range(5):
        scenario.append(
            {
                "ev": "pulse",
                "phase": "SCAM-S5",
                "step": f"b{i}",
                "burst": "B",
                "seq_n": 10 + i,
                "dx_px": -40.0,
                "issued_h_ms": burst_b_h_ms + 40.0 * i,
                "kind": "mouse_move",
            }
        )
    scenario.append(
        {
            "ev": "state",
            "phase": "SCAM-S5",
            "step": "post_stop_state",
            "op_id": "op-post-stop",
            "peer_inst": CLIENT_INST,
            "t_ms": 0.0,
            "h_ms": 0.0,
            "read_nk": {
                "flags_mask": 258.0,
                "saved_flags_mask": 258.0,
                "aux_vis_mask": 34.0,
                "saved_aux_vis_mask": 34.0,
                "input_ack_seq_n": 14.0,
            },
            "read_sk": {},
        }
    )

    bridge = [
        {
            "ev": "hello",
            "peer": "client",
            "http": 200,
            "ok": True,
            "args": {
                "build": "offline",
                "inst": CLIENT_INST,
                "peer": "client",
                "probe_ver": "fake-qa0",
                "proto": "qa0",
            },
        }
    ]
    for row in scenario:
        if row.get("ev") not in ("op", "state"):
            continue
        op_id = row["op_id"]
        verb = row.get("verb") or "scam_state_read"
        enq = {
            "ev": "enq",
            "op_id": op_id,
            "verb": verb,
            "peer": "client",
            "args": {},
        }
        result = {
            "ev": "result",
            "op_id": op_id,
            "peer": "client",
            "result": {
                "status": row.get("status", "done"),
                "reason": row.get("reason", ""),
                "read": {
                    "nk": row.get("read_nk") or {},
                    "sk": row.get("read_sk") or {},
                },
            },
        }
        if row.get("step") == "stop_op":
            enq["t_ms"] = SEND_H_MS
            result["t_ms"] = ack_h_ms
            result["result"]["recv_ms"] = T0_MS
            result["result"]["done_ms"] = T0_MS + 1.0
        bridge.append(enq)
        bridge.append(result)

    _write_jsonl(samples / "scenario.jsonl", scenario)
    _write_jsonl(samples / "bridge.jsonl", bridge)
    _write_jsonl(
        samples / "control_recovery.jsonl",
        _control_recovery_rows(
            response_a_ms=response_a_ms,
            peak_a_ms=peak_a_ms,
            inversion_b_ms=inversion_b_ms,
            end_ms=end_ms,
        ),
    )
    _write_json(
        part_dir / "manifest.json",
        {
            "build": "offline",
            "both": True,
            "id": "S-cam",
            "kind": "run",
            "schema": "dsbx-qa-manifest/1",
        },
    )
    return part_dir


def _cam10_check(part_dir: Path) -> dict:
    verdict = s_cam_eval.evaluate(part_dir)
    by_id = {check["id"]: check for check in verdict["checks"]}
    return by_id["CAM-10"]


class SCamCam10UncertaintyTests(unittest.TestCase):
    def test_u_110ms_good_recovery_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            part = _write_cam10_part(
                Path(tmp) / "u_110_pass",
                u_ms=110.0,
                response_a_ms=200.0,
                peak_a_ms=300.0,
                inversion_b_ms=550.0,
                burst_b_h_ms=1000.0,
                end_ms=700.0,
            )
            chk = _cam10_check(part)
            self.assertEqual(chk["status"], "pass", chk)
            self.assertEqual(chk["detail"], "ok", chk)

    def test_u_150_1ms_is_missing_u_over_150ms(self):
        with tempfile.TemporaryDirectory() as tmp:
            part = _write_cam10_part(
                Path(tmp) / "u_150_1_missing",
                u_ms=150.1,
                response_a_ms=200.0,
                peak_a_ms=300.0,
                inversion_b_ms=550.0,
                burst_b_h_ms=1000.0,
                end_ms=700.0,
            )
            chk = _cam10_check(part)
            self.assertEqual(chk["status"], "missing", chk)
            self.assertEqual(chk["detail"], "u_over_150ms", chk)

    def test_u_110ms_with_895ms_response_fails_recovery_over_1s(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Control: misma traza con u = 100 ms (895 + 100 = 995 < 1000) pasa,
            # asegurando que el fallo depende solo de superar los 1000 ms al sumar u.
            ctrl = _write_cam10_part(
                Path(tmp) / "u_100_resp_895_ctrl",
                u_ms=100.0,
                response_a_ms=895.0,
                peak_a_ms=950.0,
                inversion_b_ms=1050.0,
                burst_b_h_ms=1500.0,
                end_ms=1200.0,
            )
            ctrl_chk = _cam10_check(ctrl)
            self.assertEqual(ctrl_chk["status"], "pass", ctrl_chk)

            part = _write_cam10_part(
                Path(tmp) / "u_110_resp_895_fail",
                u_ms=110.0,
                response_a_ms=895.0,
                peak_a_ms=950.0,
                inversion_b_ms=1050.0,
                burst_b_h_ms=1500.0,
                end_ms=1200.0,
            )
            chk = _cam10_check(part)
            self.assertEqual(chk["status"], "fail", chk)
            self.assertEqual(chk["detail"], "recovery_over_1s", chk)


if __name__ == "__main__":
    unittest.main()
