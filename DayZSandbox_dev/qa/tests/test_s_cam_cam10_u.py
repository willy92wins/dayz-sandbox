"""Tests unitarios de CAM-10 para la incertidumbre ``u`` del ``job_stop``.

Tras la enmienda del 2026-12-03 (tercera), CAM-10 juzga la recuperacion por el
estado real del juego (19 columnas en ``control_recovery.jsonl``, incluida
``control_disabled_b``) sin rafagas de raton ni tope propio de 150 ms sobre
``u``: ``u`` entra directamente en la cota ``(tick_ms - t0) + u < 1000.0``.

Verifica con datos sinteticos:
- ``u = 110 ms`` con recuperacion a 200 ms (310 < 1000) da ``pass``.
- ``u = 252.2 ms`` (tirón real medido en ``_cam10_datos``) con tiron de 139 ms
  y recuperacion a 150 ms (402.2 < 1000) da ``pass``.
- ``u = 110 ms`` con recuperacion a 895 ms de ``t0`` da ``fail`` /
  ``recovery_over_1s`` (895 + 110 = 1005 >= 1000 ms), mientras que esa misma
  traza con ``u = 100 ms`` (895 + 100 = 995 < 1000 ms) da ``pass``.
- ``u < 0`` (reloj de pared incoherente) da ``missing`` / ``bad_stop_u``.
"""

import json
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
    recover_ms: float,
    end_ms: float,
    step_ms: float = STEP_MS,
) -> list:
    rows = []
    n_steps = int(round(end_ms / step_ms))
    for i in range(n_steps + 1):
        rel = i * step_ms
        tick = T0_MS + rel
        frame = 5000.0 + i
        recovered = rel >= recover_ms
        if recovered:
            eng = [4500.0, ANCHOR_Y, 9796.0]
            mcam = 0.0
            ctrl_disabled = 0.0
        else:
            # Camara del estudio a ~6.36 m del jugador y control deshabilitado.
            eng = [4502.7, ANCHOR_Y + 0.2, 9801.75]
            mcam = 1.0
            ctrl_disabled = 1.0
        rows.append(
            [
                float(i),
                frame,
                tick,
                rel,
                eng[0],
                eng[1],
                eng[2],
                0.0,
                0.0,
                1.0,
                0.70,
                4500.0,
                ANCHOR_Y,
                9796.0,
                0.0,
                0.0,
                1.0,
                mcam,
                ctrl_disabled,
            ]
        )
    return rows


def _write_cam10_part(
    part_dir: Path,
    *,
    u_ms: float,
    rows: list,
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
            },
            "read_sk": {},
        },
    ]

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
    _write_jsonl(samples / "control_recovery.jsonl", rows)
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
            rows = _control_recovery_rows(recover_ms=200.0, end_ms=700.0)
            part = _write_cam10_part(Path(tmp) / "u_110_pass", u_ms=110.0, rows=rows)
            chk = _cam10_check(part)
            self.assertEqual(chk["status"], "pass", chk)
            self.assertEqual(chk["detail"], "ok", chk)

    def test_u_252ms_real_hitch_passes_without_150ms_cap(self):
        # Reproduce el tiron medido en _cam10_datos: u = 252.2 ms, un frame de
        # 139 ms al hacer SelectPlayer y devolucion de vista a 150 ms de t0
        # (150.0 + 252.2 = 402.2 < 1000.0 ms).
        with tempfile.TemporaryDirectory() as tmp:
            rows = [
                # Frame de job_stop (t0): camara aun activa, a 6.36 m.
                [0.0, 5000.0, T0_MS, 0.0, 4502.7, ANCHOR_Y + 0.2, 9801.75, 0.0, 0.0, 1.0, 0.70, 4500.0, ANCHOR_Y, 9796.0, 0.0, 0.0, 1.0, 1.0, 1.0],
                # Frame siguiente tras SelectPlayer: dtick=139 ms, camara ya inactiva,
                # vista aun 1 frame atras (hecho 2).
                [1.0, 5001.0, T0_MS + 139.0, 17.0, 4502.7, ANCHOR_Y + 0.2, 9801.75, 0.0, 0.0, 1.0, 0.70, 4500.0, ANCHOR_Y, 9796.0, 0.0, 0.0, 1.0, 0.0, 0.0],
                # Frame siguiente: vista ya en el jugador (t0 + 150 ms).
                [2.0, 5002.0, T0_MS + 150.0, 67.0, 4500.0, ANCHOR_Y, 9796.0, 0.0, 0.0, 1.0, 0.70, 4500.0, ANCHOR_Y, 9796.0, 0.0, 0.0, 1.0, 0.0, 0.0],
            ]
            tick = T0_MS + 150.0
            dtsum = 67.0
            for k in range(3, 40):
                tick += 16.0
                dtsum += 16.0
                rows.append(
                    [float(k), 5000.0 + k, tick, dtsum, 4500.0, ANCHOR_Y, 9796.0, 0.0, 0.0, 1.0, 0.70, 4500.0, ANCHOR_Y, 9796.0, 0.0, 0.0, 1.0, 0.0, 0.0]
                )
            part = _write_cam10_part(Path(tmp) / "u_252_pass", u_ms=252.2, rows=rows)
            chk = _cam10_check(part)
            self.assertEqual(chk["status"], "pass", chk)
            self.assertEqual(chk["detail"], "ok", chk)

    def test_u_110ms_with_895ms_recovery_fails_recovery_over_1s(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = _control_recovery_rows(recover_ms=895.0, end_ms=1200.0)
            # Control: misma traza con u = 100 ms (895 + 100 = 995 < 1000) pasa,
            # asegurando que el fallo depende solo de superar los 1000 ms al sumar u.
            ctrl = _write_cam10_part(Path(tmp) / "u_100_resp_895_ctrl", u_ms=100.0, rows=rows)
            ctrl_chk = _cam10_check(ctrl)
            self.assertEqual(ctrl_chk["status"], "pass", ctrl_chk)

            part = _write_cam10_part(Path(tmp) / "u_110_resp_895_fail", u_ms=110.0, rows=rows)
            chk = _cam10_check(part)
            self.assertEqual(chk["status"], "fail", chk)
            self.assertEqual(chk["detail"], "recovery_over_1s", chk)

    def test_negative_u_is_missing_bad_stop_u(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = _control_recovery_rows(recover_ms=200.0, end_ms=700.0)
            part = _write_cam10_part(Path(tmp) / "u_neg_missing", u_ms=-5.0, rows=rows)
            chk = _cam10_check(part)
            self.assertEqual(chk["status"], "missing", chk)
            self.assertEqual(chk["detail"], "bad_stop_u", chk)


if __name__ == "__main__":
    unittest.main()
