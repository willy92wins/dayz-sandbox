"""Tests unitarios de CAM-10 por estado real del juego (enmienda 2026-12-03, tercera).

Cubre todos los casos del encargo de rediseño de CAM-10:
- pasa si el control vuelve a 400 ms, se sostiene hasta el final y el HUD vuelve;
- falla si vuelve a 1100 ms (recovery_over_1s);
- falla si la vista se queda lejos del jugador (> VIEW_PLAYER_MAX_DIST_M = 5.0 m);
- falla si el control sigue deshabilitado (control_disabled_b == 1.0);
- falla si la camara del estudio sigue activa (mcam_active_b == 1.0);
- falla si el HUD o los auxiliares no se restauran;
- falla si vuelve a 400 ms y se pierde antes del final del muestreo
  (control, vista o camara reactivada);
- missing si falta la columna nueva control_disabled_b (18 columnas o dict);
- missing si hay un hueco de muestreo (> 250 ms) en el tramo que decide;
- perfil de la partida real (_cam10_datos: tiron 139 ms, u = 252.2 ms, 19 cols
  pasa y 18 cols da missing);
- presupuesto de cable WIRE_CAP con 19 columnas y page_size = 5.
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
import wire

CLIENT_INST = "ab" * 16
ANCHOR_Y = 340.69
PLAYER_POS = (4500.02, ANCHOR_Y, 9796.06)
STUDIO_FAR_POS = (4502.71, ANCHOR_Y + 0.22, 9801.81)  # ~6.36 m de PLAYER_POS
T0_MS = 1000.0
SEND_H_MS = 500.0
STEP_MS = 16.0


def _write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _write_jsonl(path: Path, rows: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


def _make_row(
    seq: int,
    frame: float,
    tick_ms: float,
    dtsum_ms: float,
    *,
    eng_pos=PLAYER_POS,
    pl_pos=PLAYER_POS,
    mcam: float = 0.0,
    ctrl_disabled: float = 0.0,
) -> list:
    return [
        float(seq),
        float(frame),
        float(tick_ms),
        float(dtsum_ms),
        float(eng_pos[0]),
        float(eng_pos[1]),
        float(eng_pos[2]),
        0.0,
        0.0,
        1.0,
        0.70,
        float(pl_pos[0]),
        float(pl_pos[1]),
        float(pl_pos[2]),
        0.0,
        0.0,
        1.0,
        float(mcam),
        float(ctrl_disabled),
    ]


def _make_recovery_trace(
    *,
    start_rel_ms: float = -160.0,
    end_rel_ms: float = 1500.0,
    recover_rel_ms: float | None = 400.0,
    step_ms: float = STEP_MS,
    post_eng_pos=PLAYER_POS,
    post_mcam: float = 0.0,
    post_ctrl_disabled: float = 0.0,
    lose_at_rel_ms: float | None = None,
    lose_eng_pos=None,
    lose_mcam: float | None = None,
    lose_ctrl_disabled: float | None = None,
) -> list:
    rows = []
    rel = start_rel_ms
    seq = 0
    frame = 5000.0
    dtsum0 = start_rel_ms
    while rel <= end_rel_ms + 1e-6:
        tick = T0_MS + rel
        dtsum = rel - dtsum0
        recovered = recover_rel_ms is not None and rel >= recover_rel_ms
        if not recovered:
            eng = STUDIO_FAR_POS
            mcam = 1.0
            ctrl = 1.0
        else:
            eng = post_eng_pos
            mcam = post_mcam
            ctrl = post_ctrl_disabled
            if lose_at_rel_ms is not None and rel >= lose_at_rel_ms:
                if lose_eng_pos is not None:
                    eng = lose_eng_pos
                if lose_mcam is not None:
                    mcam = lose_mcam
                if lose_ctrl_disabled is not None:
                    ctrl = lose_ctrl_disabled
        rows.append(
            _make_row(
                seq,
                frame,
                tick,
                dtsum,
                eng_pos=eng,
                pl_pos=PLAYER_POS,
                mcam=mcam,
                ctrl_disabled=ctrl,
            )
        )
        seq += 1
        frame += 1.0
        rel += step_ms
    return rows


def _write_part(
    part_dir: Path,
    rows: list,
    *,
    t0_ms: float = T0_MS,
    u_ms: float = 50.0,
    post_flags: float = 258.0,
    post_saved_flags: float = 258.0,
    post_aux: float = 34.0,
    post_saved_aux: float = 34.0,
    preset_aux: float = 34.0,
    include_stop_summary: bool = True,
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
                "aux_vis_mask": preset_aux,
                "saved_aux_vis_mask": preset_aux,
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
            "recv_ms": t0_ms,
            "done_ms": t0_ms + 1.0,
            "read_nk": {},
            "read_sk": {"job": "cam-job", "state": "stopped", "reason": ""},
        },
    ]
    if include_stop_summary:
        scenario.append(
            {
                "ev": "stop",
                "phase": "SCAM-S5",
                "step": "stop",
                "job_id": "cam-job",
                "stop_send_h_ms": SEND_H_MS,
                "stop_ack_h_ms": ack_h_ms,
                "stop_recv_ms": t0_ms,
                "stop_done_ms": t0_ms + 1.0,
                "u_ms": float(u_ms),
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
                "flags_mask": post_flags,
                "saved_flags_mask": post_saved_flags,
                "aux_vis_mask": post_aux,
                "saved_aux_vis_mask": post_saved_aux,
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
            result["result"]["recv_ms"] = t0_ms
            result["result"]["done_ms"] = t0_ms + 1.0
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


def _cam10(part_dir: Path) -> dict:
    verdict = s_cam_eval.evaluate(part_dir)
    return {check["id"]: check for check in verdict["checks"]}["CAM-10"]


class SCamCam10StateTests(unittest.TestCase):
    def test_pass_recovery_at_400ms_sustained_and_hud_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = _make_recovery_trace(recover_rel_ms=400.0, end_rel_ms=1500.0)
            part = _write_part(Path(tmp) / "pass_400ms", rows, u_ms=50.0)
            chk = _cam10(part)
            self.assertEqual(chk["status"], "pass", chk)
            self.assertEqual(chk["detail"], "ok", chk)

    def test_pass_without_redundant_stop_summary_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = _make_recovery_trace(recover_rel_ms=400.0, end_rel_ms=1500.0)
            part = _write_part(
                Path(tmp) / "pass_no_summary",
                rows,
                u_ms=50.0,
                include_stop_summary=False,
            )
            chk = _cam10(part)
            self.assertEqual(chk["status"], "pass", chk)
            self.assertEqual(chk["detail"], "ok", chk)

    def test_fail_recovery_at_1100ms(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = _make_recovery_trace(recover_rel_ms=1100.0, end_rel_ms=1500.0)
            part = _write_part(Path(tmp) / "fail_1100ms", rows, u_ms=50.0)
            chk = _cam10(part)
            self.assertEqual(chk["status"], "fail", chk)
            self.assertEqual(chk["detail"], "recovery_over_1s", chk)

    def test_fail_view_stays_far_from_player_and_distance_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 6.36 m > VIEW_PLAYER_MAX_DIST_M (5.0 m) -> fail
            rows_far = _make_recovery_trace(
                recover_rel_ms=400.0,
                end_rel_ms=1500.0,
                post_eng_pos=STUDIO_FAR_POS,
                post_mcam=0.0,
                post_ctrl_disabled=0.0,
            )
            chk_far = _cam10(_write_part(Path(tmp) / "view_far", rows_far))
            self.assertEqual(chk_far["status"], "fail", chk_far)
            self.assertEqual(chk_far["detail"], "view_not_at_player", chk_far)

            # Frontera exacta: 5.0 m pasa; 5.01 m falla.
            at_5m = (PLAYER_POS[0] + 5.0, PLAYER_POS[1], PLAYER_POS[2])
            rows_5m = _make_recovery_trace(
                recover_rel_ms=400.0,
                end_rel_ms=1500.0,
                post_eng_pos=at_5m,
            )
            chk_5m = _cam10(_write_part(Path(tmp) / "view_5m", rows_5m))
            self.assertEqual(chk_5m["status"], "pass", chk_5m)

            over_5m = (PLAYER_POS[0] + 5.01, PLAYER_POS[1], PLAYER_POS[2])
            rows_over = _make_recovery_trace(
                recover_rel_ms=400.0,
                end_rel_ms=1500.0,
                post_eng_pos=over_5m,
            )
            chk_over = _cam10(_write_part(Path(tmp) / "view_5_01m", rows_over))
            self.assertEqual(chk_over["status"], "fail", chk_over)
            self.assertEqual(chk_over["detail"], "view_not_at_player", chk_over)

    def test_fail_control_remains_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = _make_recovery_trace(
                recover_rel_ms=400.0,
                end_rel_ms=1500.0,
                post_eng_pos=PLAYER_POS,
                post_mcam=0.0,
                post_ctrl_disabled=1.0,
            )
            chk = _cam10(_write_part(Path(tmp) / "ctrl_disabled", rows))
            self.assertEqual(chk["status"], "fail", chk)
            self.assertEqual(chk["detail"], "control_still_disabled", chk)

    def test_fail_studio_cam_remains_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = _make_recovery_trace(
                recover_rel_ms=400.0,
                end_rel_ms=1500.0,
                post_eng_pos=PLAYER_POS,
                post_mcam=1.0,
                post_ctrl_disabled=0.0,
            )
            chk = _cam10(_write_part(Path(tmp) / "cam_active", rows))
            self.assertEqual(chk["status"], "fail", chk)
            self.assertEqual(chk["detail"], "cam_still_active", chk)

    def test_fail_hud_flags_or_aux_not_restored(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows = _make_recovery_trace(recover_rel_ms=400.0, end_rel_ms=1500.0)
            chk_flags = _cam10(
                _write_part(Path(tmp) / "hud_flags_bad", rows, post_flags=0.0)
            )
            self.assertEqual(chk_flags["status"], "fail", chk_flags)
            self.assertEqual(chk_flags["detail"], "flags_not_restored", chk_flags)

            chk_aux = _cam10(
                _write_part(
                    Path(tmp) / "hud_aux_bad",
                    rows,
                    post_aux=0.0,
                    post_saved_aux=0.0,
                )
            )
            self.assertEqual(chk_aux["status"], "fail", chk_aux)
            self.assertEqual(chk_aux["detail"], "aux_not_restored", chk_aux)

    def test_fail_recovered_at_400ms_then_lost_before_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases = (
                (
                    "lost_control",
                    {"lose_ctrl_disabled": 1.0},
                    "recovery_lost:control_still_disabled",
                ),
                (
                    "lost_view",
                    {"lose_eng_pos": STUDIO_FAR_POS},
                    "recovery_lost:view_not_at_player",
                ),
                (
                    "lost_cam",
                    {"lose_mcam": 1.0},
                    "recovery_lost:cam_still_active",
                ),
            )
            for label, kwargs, expected_detail in cases:
                with self.subTest(case=label):
                    rows = _make_recovery_trace(
                        recover_rel_ms=400.0,
                        end_rel_ms=1500.0,
                        lose_at_rel_ms=900.0,
                        **kwargs,
                    )
                    chk = _cam10(_write_part(Path(tmp) / label, rows))
                    self.assertEqual(chk["status"], "fail", chk)
                    self.assertEqual(chk["detail"], expected_detail, chk)

    def test_missing_when_control_disabled_column_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows_19 = _make_recovery_trace(recover_rel_ms=400.0, end_rel_ms=1500.0)
            # Lista vieja de 18 floats (sin control_disabled_b) -> missing, nunca pass.
            rows_18 = [row[:18] for row in rows_19]
            chk_18 = _cam10(_write_part(Path(tmp) / "cols_18", rows_18))
            self.assertEqual(chk_18["status"], "missing", chk_18)
            self.assertEqual(chk_18["detail"], "missing_control_disabled_col", chk_18)

            # Dict sin control_disabled_b -> missing, nunca pass.
            rows_dict_18 = [
                {col: row[i] for i, col in enumerate(s_cam_eval.SAMPLE_COLS_18)}
                for row in rows_18
            ]
            chk_dict = _cam10(_write_part(Path(tmp) / "dict_18", rows_dict_18))
            self.assertEqual(chk_dict["status"], "missing", chk_dict)
            self.assertEqual(
                chk_dict["detail"], "missing_control_disabled_col", chk_dict
            )

    def test_missing_on_sampling_gap_in_deciding_segment(self):
        with tempfile.TemporaryDirectory() as tmp:
            # 1) Hueco de 300 ms cruzando el limite de 1000 ms (800 -> 1100 ms):
            #    con u=50, 800+50=850 < 1000 y 1100+50=1150 >= 1000 -> inconcluso.
            rows_cross = []
            ticks = [T0_MS + 16.0 * k for k in range(51)]  # 1000..1800
            ticks += [T0_MS + 1100.0 + 16.0 * k for k in range(25)]
            for seq, tick in enumerate(ticks):
                rel = tick - T0_MS
                recovered = rel >= 1100.0
                rows_cross.append(
                    _make_row(
                        seq,
                        5000.0 + seq,
                        tick,
                        rel,
                        eng_pos=PLAYER_POS if recovered else STUDIO_FAR_POS,
                        mcam=0.0 if recovered else 1.0,
                        ctrl_disabled=0.0 if recovered else 1.0,
                    )
                )
            chk_cross = _cam10(_write_part(Path(tmp) / "gap_cross", rows_cross, u_ms=50.0))
            self.assertEqual(chk_cross["status"], "missing", chk_cross)
            self.assertTrue(
                chk_cross["detail"].startswith("sampling_gap_ms="), chk_cross
            )

            # 2) Hueco de 300 ms durante el sostenimiento post-recuperacion (600 -> 900 ms).
            rows_hold = []
            ticks_hold = [T0_MS + 16.0 * k for k in range(38)]  # 1000..1592
            ticks_hold += [T0_MS + 892.0 + 16.0 * k for k in range(20)]
            for seq, tick in enumerate(ticks_hold):
                rel = tick - T0_MS
                recovered = rel >= 400.0
                rows_hold.append(
                    _make_row(
                        seq,
                        5000.0 + seq,
                        tick,
                        rel,
                        eng_pos=PLAYER_POS if recovered else STUDIO_FAR_POS,
                        mcam=0.0 if recovered else 1.0,
                        ctrl_disabled=0.0 if recovered else 1.0,
                    )
                )
            chk_hold = _cam10(_write_part(Path(tmp) / "gap_hold", rows_hold, u_ms=50.0))
            self.assertEqual(chk_hold["status"], "missing", chk_hold)
            self.assertTrue(
                chk_hold["detail"].startswith("sampling_gap_ms="), chk_hold
            )

            # 3) Hueco de 300 ms justo tras t0 (primera muestra post-parada en t0 + 300 ms).
            rows_after = [
                _make_row(
                    seq,
                    5000.0 + seq,
                    T0_MS + 300.0 + 16.0 * seq,
                    16.0 * seq,
                    eng_pos=PLAYER_POS,
                    mcam=0.0,
                    ctrl_disabled=0.0,
                )
                for seq in range(40)
            ]
            chk_after = _cam10(
                _write_part(Path(tmp) / "gap_after_stop", rows_after, u_ms=50.0)
            )
            self.assertEqual(chk_after["status"], "missing", chk_after)
            self.assertTrue(
                chk_after["detail"].startswith("sampling_gap_after_stop_ms="),
                chk_after,
            )

            # 4) Control: un hueco de 300 ms ANTES de t0 (fuera del tramo que decide)
            #    con recuperacion limpia tras t0 pasa.
            pre_ticks = [T0_MS - 500.0, T0_MS - 200.0, T0_MS - 184.0]
            post_ticks = [T0_MS + 16.0 * k for k in range(60)]
            all_ticks = pre_ticks + post_ticks
            t_start = all_ticks[0]
            rows_pre = []
            for seq, tick in enumerate(all_ticks):
                rel = tick - T0_MS
                recovered = rel >= 400.0
                rows_pre.append(
                    _make_row(
                        seq,
                        5000.0 + seq,
                        tick,
                        tick - t_start,
                        eng_pos=PLAYER_POS if recovered else STUDIO_FAR_POS,
                        mcam=0.0 if recovered else 1.0,
                        ctrl_disabled=0.0 if recovered else 1.0,
                    )
                )
            chk_pre = _cam10(_write_part(Path(tmp) / "gap_pre_only", rows_pre, u_ms=50.0))
            self.assertEqual(chk_pre["status"], "pass", chk_pre)

    def test_real_run_profile_hitch_139ms_u_252ms(self):
        # Tiempos y posiciones de la partida real en _cam10_datos:
        # frame 14232 (t0 = 278355.0): job_stop, mcam=1, dist=6.36 m
        # frame 14233 (t0 + 139.03125): tiron de SelectPlayer, mcam=0, vista 1 frame atras
        # frame 14234 (t0 + 150.0): vista en el jugador (dist=0.0), mcam=0, ctrl=0
        # u = 252.208 ms -> 150.0 + 252.208 = 402.208 < 1000 ms.
        t0 = 278355.0
        rows_19 = [
            _make_row(0, 14231, 278338.0, 2764.0, eng_pos=STUDIO_FAR_POS, mcam=1.0, ctrl_disabled=1.0),
            _make_row(1, 14232, 278355.0, 2781.0, eng_pos=STUDIO_FAR_POS, mcam=1.0, ctrl_disabled=1.0),
            _make_row(2, 14233, 278494.03125, 2798.0, eng_pos=STUDIO_FAR_POS, mcam=0.0, ctrl_disabled=0.0),
            _make_row(3, 14234, 278505.0, 2848.0, eng_pos=PLAYER_POS, mcam=0.0, ctrl_disabled=0.0),
        ]
        tick = 278505.0
        dtsum = 2848.0
        for seq in range(4, 40):
            tick += 16.0
            dtsum += 16.0
            rows_19.append(
                _make_row(seq, 14231 + seq, tick, dtsum, eng_pos=PLAYER_POS, mcam=0.0, ctrl_disabled=0.0)
            )
        with tempfile.TemporaryDirectory() as tmp:
            chk_19 = _cam10(
                _write_part(Path(tmp) / "real_19", rows_19, t0_ms=t0, u_ms=252.208)
            )
            self.assertEqual(chk_19["status"], "pass", chk_19)

            rows_18 = [row[:18] for row in rows_19]
            chk_18 = _cam10(
                _write_part(Path(tmp) / "real_18", rows_18, t0_ms=t0, u_ms=252.208)
            )
            self.assertEqual(chk_18["status"], "missing", chk_18)
            self.assertEqual(chk_18["detail"], "missing_control_disabled_col", chk_18)

    def test_wire_cap_19_cols_page_size_5(self):
        payload = wire.pack_payload(
            scalars_num={"page_n": 0},
            num_cols=list(s_cam_eval.SAMPLE_COLS_19),
            row_dicts=[
                {col: 4500.123456 for col in s_cam_eval.SAMPLE_COLS_19}
                for _ in range(5)
            ],
        )
        encoded = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(encoded), wire.WIRE_CAP)


if __name__ == "__main__":
    unittest.main()
