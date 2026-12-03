"""Pruebas unitarias del oráculo F5.2 en partida (`qa/f52_eval.py`).

Solo biblioteca estándar (`unittest`). Para cada criterio P1–P6 hay un caso
que pasa y, por cada condición que niega, un caso que muta ÚNICAMENTE ese dato,
además de pruebas de manifiesto, aislamiento de `take_id`, ficheros ausentes o
truncados y códigos de salida CLI (0, 1, 2).
"""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

QA_DIR = Path(__file__).resolve().parents[1]
DEV_ROOT = QA_DIR.parent
for _p in (str(QA_DIR), str(DEV_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import f52_eval  # noqa: E402
from app.backend.take_skew import delta_of, q4_ok, variation  # noqa: E402

# ---------------------------------------------------------------------------
# Constructores de fixtures sintéticas
# ---------------------------------------------------------------------------

DOC_ID = "d-7c19e2a4"
REV = 1
CAM_ID = "cam-02"
CAM_DUR_MS = 6000
DIRECTOR_UID = "76561198000000001"
SCENE_HASH = "e" * 64

PLAYER_POS = [12968.0, 6.0, 8100.0]
PLAYER_VIEW = [12968.0, 7.7, 8100.0]  # 1,7 m <= 5,0 m
CAM_VIEW = [6154.0, 306.22, 7610.0]   # > 6800 m del jugador
UNIT_DIR = [0.0, 0.0, 1.0]

ZERO_CAM_READ: dict[str, Any] = {
    "cam": {
        "active": 0,
        "playing": 0,
        "cam_id": "",
        "t_ms": 0,
        "dur_ms": 0,
        "pose": [0, 0, 0, 0, 0, 0],
        "mode": "",
        "ground_mm": 0,
        "mark_seq": 0,
        "marks": [],
    }
}


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    path.write_text(text, encoding="utf-8", newline="\n")


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _probe_row(
    t_ms: float,
    take_id: str | None,
    frame: int,
    *,
    active: bool,
    cam_t_ms: int = 0,
    cam_dur_ms: int = CAM_DUR_MS,
    cam_playing: int | None = None,
    control_disabled: bool | None = None,
    hud_hidden: bool | None = None,
    view_pos_m: list[float] | None = None,
    menu_open: bool = False,
    menu_id: int = -1,
    chat_open: bool = False,
    probe_key_seen: bool | None = None,
) -> dict[str, Any]:
    if control_disabled is None:
        control_disabled = active
    if hud_hidden is None:
        hud_hidden = active
    if view_pos_m is None:
        view_pos_m = list(CAM_VIEW if active else PLAYER_VIEW)
    if cam_playing is None:
        cam_playing = 1 if active else 0
    row: dict[str, Any] = {
        "t_ms": float(t_ms),
        "take_id": take_id,
        "frame": frame,
        "tick_ms": int(t_ms) + 10000,
        "cam_active": 1 if active else 0,
        "cam_playing": cam_playing if active else 0,
        "cam_id": CAM_ID if active else "",
        "cam_t_ms": cam_t_ms if active else 0,
        "cam_dur_ms": cam_dur_ms if active else 0,
        "hud_visible": not hud_hidden,
        "quickbar_visible": not hud_hidden,
        "hud_flags_mask": 391 if hud_hidden else 0,
        "aux_vis_mask": 0 if hud_hidden else 127,
        "control_disabled": control_disabled,
        "view_pos_m": list(view_pos_m),
        "view_dir": list(UNIT_DIR),
        "player_pos_m": list(PLAYER_POS),
        "menu_open": menu_open,
        "menu_id": menu_id,
        "chat_open": chat_open,
    }
    if probe_key_seen is not None:
        row["probe_key_seen"] = probe_key_seen
    return row


def _make_take_header(idx: int, base_ms: float) -> dict[str, Any]:
    return {
        "take_id": f"tk-s1-{idx}",
        "doc_id": DOC_ID,
        "rev": REV,
        "cam_id": CAM_ID,
        "scene_apply": {
            "op_id": f"op-apply-{idx}",
            "t_req_ms": base_ms,
            "t_done_ms": base_ms + 200.0,
            "status": "observado",
            "doc_id": DOC_ID,
            "rev": REV,
            "hash": SCENE_HASH,
        },
        "prepare": {
            "t_req_ms": base_ms + 300.0,
            "t_done_ms": base_ms + 450.0,
            "http_status": 200,
        },
        "go": {
            "t_req_ms": base_ms + 600.0,
            "t_done_ms": base_ms + 630.0,
            "http_status": 200,
        },
    }


def _actor_observe_read(
    t_srv: int,
    *,
    a1_x_mm: int = 6155000,
    a1_z_mm: int = 7612000,
    a1_st: str = "idle",
    a2_x_mm: int = 6160000,
    a2_z_mm: int = 7615000,
    a2_st: str = "idle",
    gestures: list[list[Any]] | None = None,
) -> dict[str, Any]:
    if gestures is None:
        gestures = [
            ["act-02", 0, "requested", 41650, None],
            ["act-02", 0, "playing", 41700, None],
            ["act-02", 0, "canceled", 44700, "stop"],
        ]
    return {
        "actors": [
            ["act-01", "SurvivorM_Mirek", a1_x_mm, 305000, a1_z_mm, 90000, [], -1, a1_st, t_srv],
            ["act-02", "SurvivorF_Linda", a2_x_mm, 305000, a2_z_mm, 180000, [], -1, a2_st, t_srv],
        ],
        "gestures": gestures,
    }


def _build_valid_run(root: Path, *, allow_damage_before: bool = True) -> None:
    """Construye una carpeta de evidencia F5.2 válida donde P1–P6 pasan (exit 0)."""
    manifest = {
        "schema": "dsbx-f52-evidence/1",
        "git_head": "a" * 40,
        "git_dirty": False,
        "build": "diag",
        "dayz_version": "1.30.164200",
        "probe_version": "dsbx-qa-f52/1",
        "pbo_sha256": {
            "core": "1" * 64,
            "adapter": "2" * 64,
            "qa_probe_client": "3" * 64,
            "qa_probe_server": "4" * 64,
        },
        "mods": {
            "server": "@CF;@DayZSandbox;@DayZSandbox_Expansion;@DayZSandbox_QA_F52_Server",
            "client": "@CF;@DayZSandbox;@DayZSandbox_QA_F4",
        },
        "lease_ms": 3000,
        "clock_uncertainty_ms": 25.0,
        "started_utc": "2026-12-02T20:00:00Z",
        "t0_ms": 0.0,
        "t0_wall": "20:00:00.000",
        "scene": {
            "doc_id": DOC_ID,
            "rev": REV,
            "cam_id": CAM_ID,
            "cam_keys_n": 3,
            "cam_dur_ms": CAM_DUR_MS,
            "actors": [
                {"actor_id": "act-01", "kind": "move", "behaviour": "ONCE"},
                {"actor_id": "act-02", "kind": "gesture", "emote": "EmoteNod"},
            ],
        },
    }
    _write_json(root / "manifest.json", manifest)

    # T1–T3 (P1 y P5)
    t123_skews = [
        (18, 31, (88, 95), (42, 50)),
        (20, 30, (90, 96), (44, 52)),
        (19, 32, (86, 94), (40, 48)),
    ]
    deltas_hist: list[list[dict[str, Any]]] = []
    q4_hist: list[bool] = []
    for idx, (clo, chi, a1, a2) in enumerate(t123_skews, start=1):
        base = 1000.0 + (idx - 1) * 10000.0
        t_obj = _make_take_header(idx, base)
        tid = t_obj["take_id"]
        skew = {
            "take_id": tid,
            "cam_lo_ms": clo,
            "cam_hi_ms": chi,
            "actors": [
                {"actor_id": "act-01", "kind": "move", "lo_ms": a1[0], "hi_ms": a1[1]},
                {"actor_id": "act-02", "kind": "gesture", "lo_ms": a2[0], "hi_ms": a2[1]},
            ],
            "q4": [
                {"actor_id": "act-01", "awake": 1, "fto": 0, "halt": 1},
                {"actor_id": "act-02", "awake": 1, "fto": 0, "halt": 1},
            ],
        }
        d = delta_of(skew)
        ok_q = q4_ok(skew)
        deltas_hist.append(d)
        q4_hist.append(ok_q)
        var_obj = None
        if idx == 3:
            var_act = variation(deltas_hist)
            if not all(q4_hist):
                for item in var_act:
                    if item["veredicto"] == "pasa":
                        item["veredicto"] = "inconcluso"
            var_obj = {"tomas": 3, "actores": var_act}
        t_obj["final_take_read"] = {
            "take": {
                "take_id": tid,
                "state": "terminada",
                "origin": "",
                "t_ms": CAM_DUR_MS,
                "dur_ms": CAM_DUR_MS,
                "bad": [],
            }
        }
        t_obj["skew_read"] = {"skew": skew}
        t_obj["api_take"] = {
            "ok": True,
            "take": {
                "take_id": tid,
                "doc_id": DOC_ID,
                "rev": REV,
                "cam_id": CAM_ID,
                "state": "terminada",
                "origin": None,
                "reason": None,
                "bad": [],
                "t_ms": CAM_DUR_MS,
                "dur_ms": CAM_DUR_MS,
                "desfase": {"estado": "medido", "actores": d, "q4_ok": ok_q},
                "variacion": var_obj,
            },
        }
        _write_json(root / "takes" / f"T{idx}.json", t_obj)

    # T4 (P2: stop por la web a los 3 s)
    t4 = _make_take_header(4, 31000.0)
    t4_tid = t4["take_id"]
    t4_final = {
        "take": {"take_id": t4_tid, "state": "parada", "origin": "web", "t_ms": 3050, "dur_ms": CAM_DUR_MS, "bad": []}
    }
    t4_api = {
        "ok": True,
        "take": {
            "take_id": t4_tid, "doc_id": DOC_ID, "rev": REV, "cam_id": CAM_ID,
            "state": "parada", "origin": "web", "reason": None, "bad": [],
            "t_ms": 3050, "dur_ms": CAM_DUR_MS, "desfase": None, "variacion": None,
        },
    }
    t4["stop_op"] = {"t_req_ms": 34650.0, "t_done_ms": 34680.0, "http_status": 200, "response": {"ok": True}}
    t4["second_stop"] = {
        "t_req_ms": 34800.0,
        "t_done_ms": 34820.0,
        "http_status": 409,
        "response": {"ok": False, "code": "take_state", "pointer": "", "msg": "La toma no esta viva"},
        "after_take_read": copy.deepcopy(t4_final),
        "after_api_take": copy.deepcopy(t4_api),
    }
    t4["final_take_read"] = t4_final
    t4["api_take"] = t4_api
    t4["take_transitions"] = [
        {"t_ms": 31450.0, "take_id": t4_tid, "state": "armada", "origin": None},
        {"t_ms": 31630.0, "take_id": t4_tid, "state": "rodando", "origin": None},
        {"t_ms": 34720.0, "take_id": t4_tid, "state": "parada", "origin": "web"},
    ]
    t4["actor_samples"] = [
        {"t_ms": 34800.0 + i * 600.0, "read": _actor_observe_read(44800 + i * 600)}
        for i in range(5)
    ]
    _write_json(root / "takes" / "T4.json", t4)

    t4_probe: list[dict[str, Any]] = [
        _probe_row(31400.0, t4_tid, 1, active=False),
        _probe_row(31500.0, t4_tid, 2, active=False),
    ]
    frame = 3
    for step in range(0, 3200, 100):
        t4_probe.append(_probe_row(31650.0 + step, t4_tid, frame, active=True, cam_t_ms=step))
        frame += 1
    for dt in (34850.0, 34950.0, 35050.0):
        t4_probe.append(_probe_row(dt, t4_tid, frame, active=False))
        frame += 1
    _write_jsonl(root / "takes" / "T4_probe.jsonl", t4_probe)

    # T5 (P3: tecla Fin a los 3 s + negativos chat abierto y sin toma)
    t5 = _make_take_header(5, 51000.0)
    t5["go"] = {"t_req_ms": 52300.0, "t_done_ms": 52330.0, "http_status": 200}
    t5_tid = t5["take_id"]
    t5_final = {
        "take": {"take_id": t5_tid, "state": "parada", "origin": "juego", "t_ms": 3020, "dur_ms": CAM_DUR_MS, "bad": []}
    }
    t5["key_press"] = {
        "t_press_ms": 55350.0,
        "key": "kEnd",
        "method": "win32_sendinput",
        "target_window": "DayZ",
        "window_focused": True,
    }
    t5["final_take_read"] = t5_final
    t5["api_take"] = {
        "ok": True,
        "take": {
            "take_id": t5_tid, "doc_id": DOC_ID, "rev": REV, "cam_id": CAM_ID,
            "state": "parada", "origin": "juego", "reason": None, "bad": [],
            "t_ms": 3020, "dur_ms": CAM_DUR_MS, "desfase": None, "variacion": None,
        },
    }
    t5["neg_chat_open"] = {
        "take_id": t5_tid,
        "key_press": {
            "t_press_ms": 51550.0,
            "key": "kEnd",
            "method": "win32_sendinput",
            "target_window": "DayZ",
            "window_focused": True,
        },
        "before_take_read": {
            "take": {"take_id": t5_tid, "state": "armada", "origin": "", "t_ms": 0, "dur_ms": CAM_DUR_MS, "bad": []}
        },
        "after_take_read": {
            "take": {"take_id": t5_tid, "state": "armada", "origin": "", "t_ms": 0, "dur_ms": CAM_DUR_MS, "bad": []}
        },
        "before_cam_read": copy.deepcopy(ZERO_CAM_READ),
        "after_cam_read": copy.deepcopy(ZERO_CAM_READ),
        "t_after_ms": 52100.0,
    }
    t5["neg_no_take"] = {
        "key_press": {
            "t_press_ms": 57000.0,
            "key": "kEnd",
            "method": "win32_sendinput",
            "target_window": "DayZ",
            "window_focused": True,
        },
        "before_take_read": copy.deepcopy(t5_final),
        "after_take_read": copy.deepcopy(t5_final),
        "before_cam_read": copy.deepcopy(ZERO_CAM_READ),
        "after_cam_read": copy.deepcopy(ZERO_CAM_READ),
        "t_after_ms": 57600.0,
    }
    _write_json(root / "takes" / "T5.json", t5)

    t5_probe: list[dict[str, Any]] = [
        _probe_row(52200.0, t5_tid, 1, active=False),
        _probe_row(52250.0, t5_tid, 2, active=False),
    ]
    frame = 3
    for step in range(0, 3200, 100):
        t5_probe.append(_probe_row(52350.0 + step, t5_tid, frame, active=True, cam_t_ms=step))
        frame += 1
    for dt in (55550.0, 55650.0, 55750.0):
        t5_probe.append(_probe_row(dt, t5_tid, frame, active=False))
        frame += 1
    _write_jsonl(root / "takes" / "T5_probe.jsonl", t5_probe)

    _write_jsonl(
        root / "takes" / "T5_neg_chat_probe.jsonl",
        [
            _probe_row(51480.0, t5_tid, 1, active=False, menu_open=True, menu_id=2, chat_open=True),
            _probe_row(51550.0, t5_tid, 2, active=False, menu_open=True, menu_id=2, chat_open=True),
            _probe_row(51620.0, t5_tid, 3, active=False, menu_open=True, menu_id=2, chat_open=True),
            _probe_row(52100.0, t5_tid, 4, active=False, menu_open=False, menu_id=-1, chat_open=False),
        ],
    )
    _write_jsonl(
        root / "takes" / "T5_neg_notake_probe.jsonl",
        [
            _probe_row(56900.0, None, 1, active=False, menu_open=False, menu_id=-1, chat_open=False),
            _probe_row(57000.0, None, 2, active=False, menu_open=False, menu_id=-1, chat_open=False),
            _probe_row(57100.0, None, 3, active=False, menu_open=False, menu_id=-1, chat_open=False),
            _probe_row(57600.0, None, 4, active=False, menu_open=False, menu_id=-1, chat_open=False),
        ],
    )

    # T6 (P6: final natural)
    t6 = _make_take_header(6, 71000.0)
    t6_tid = t6["take_id"]
    t6["final_take_read"] = {
        "take": {
            "take_id": t6_tid, "state": "terminada", "origin": "",
            "t_ms": CAM_DUR_MS, "dur_ms": CAM_DUR_MS, "bad": [],
        }
    }
    t6["api_take"] = {
        "ok": True,
        "take": {
            "take_id": t6_tid, "doc_id": DOC_ID, "rev": REV, "cam_id": CAM_ID,
            "state": "terminada", "origin": None, "reason": None, "bad": [],
            "t_ms": CAM_DUR_MS, "dur_ms": CAM_DUR_MS, "desfase": None, "variacion": None,
        },
    }
    _write_json(root / "takes" / "T6.json", t6)

    t6_probe: list[dict[str, Any]] = [
        _probe_row(71400.0, t6_tid, 1, active=False),
        _probe_row(71500.0, t6_tid, 2, active=False),
    ]
    frame = 3
    for step in range(0, CAM_DUR_MS, 100):
        t6_probe.append(_probe_row(71650.0 + step, t6_tid, frame, active=True, cam_t_ms=step))
        frame += 1
    for dt in (77650.0, 77750.0, 77850.0):
        t6_probe.append(_probe_row(dt, t6_tid, frame, active=False))
        frame += 1
    _write_jsonl(root / "takes" / "T6_probe.jsonl", t6_probe)

    # T7 (P4: hombre muerto al parar el backend)
    t7 = _make_take_header(7, 91000.0)
    t7_tid = t7["take_id"]
    t7["director_uid"] = DIRECTOR_UID
    t7["backend_stop"] = {"t_stop_ms": 92650.0, "exit_confirmed": True}
    t7["log_anchor"] = {"t_ms": 91000.0, "wall": "20:01:31.000"}
    _write_json(root / "takes" / "T7.json", t7)

    t7_probe: list[dict[str, Any]] = [
        _probe_row(91400.0, t7_tid, 1, active=False),
        _probe_row(91500.0, t7_tid, 2, active=False),
    ]
    frame = 3
    for step in range(0, 4100, 100):
        t7_probe.append(_probe_row(91650.0 + step, t7_tid, frame, active=True, cam_t_ms=step))
        frame += 1
    for dt in (95750.0, 95850.0, 95950.0):
        t7_probe.append(_probe_row(dt, t7_tid, frame, active=False))
        frame += 1
    _write_jsonl(root / "takes" / "T7_probe.jsonl", t7_probe)

    dmg_bit = 1 if allow_damage_before else 0
    read_rodando = json.dumps(
        {"take": {"take_id": t7_tid, "state": "rodando", "origin": "", "t_ms": 0, "dur_ms": CAM_DUR_MS, "bad": []}},
        separators=(",", ":"),
    )
    read_deadman = json.dumps(
        {
            "take": {
                "take_id": t7_tid, "state": "parada", "origin": "hombre_muerto",
                "t_ms": 4020, "dur_ms": CAM_DUR_MS, "bad": [],
            }
        },
        separators=(",", ":"),
    )
    srv_log_lines = [
        f"20:01:31.350 SCRIPT    (I): [DSBX_QA_TAKE] kind=damage tick_ms=101350 uid={DIRECTOR_UID} allow_damage={dmg_bit} take_id={t7_tid} state=preparada",
        f"20:01:31.450 SCRIPT    (I): [DSBX_QA_TAKE] kind=damage tick_ms=101450 uid={DIRECTOR_UID} allow_damage=0 take_id={t7_tid} state=armada",
        f"20:01:31.650 SCRIPT    (I): [DSBX_QA_TAKE] kind=take tick_ms=101650 read={read_rodando}",
        f"20:01:31.700 SCRIPT    (I): [DSBX_QA_TAKE] kind=damage tick_ms=101700 uid={DIRECTOR_UID} allow_damage=0 take_id={t7_tid} state=rodando",
        "20:01:35.660 SCRIPT    (I): [DSBX] lease lost age_ms=3010 tick_ms=105660",
        f"20:01:35.670 SCRIPT    (I): [DSBX_QA_TAKE] kind=take tick_ms=105670 read={read_deadman}",
        f"20:01:35.680 SCRIPT    (I): [DSBX_QA_TAKE] kind=damage tick_ms=105680 uid={DIRECTOR_UID} allow_damage={dmg_bit} take_id={t7_tid} state=parada",
    ]
    log_dir = root / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "server_script.log").write_text("\n".join(srv_log_lines) + "\n", encoding="utf-8", newline="\n")
    (log_dir / "client_script.log").write_text("[DSBX_F4] kind=hello tick_ms=1000\n", encoding="utf-8", newline="\n")


def _recompute_t123_api_take(root: Path) -> None:
    """Recalcula api_take (desfase y variacion en T3) tras mutar skew_read de T1..T3."""
    deltas: list[list[dict[str, Any]]] = []
    q4s: list[bool] = []
    for idx in (1, 2, 3):
        p = root / "takes" / f"T{idx}.json"
        obj = _read_json(p)
        skew = obj["skew_read"]["skew"]
        d = delta_of(skew)
        ok_q = q4_ok(skew)
        deltas.append(d)
        q4s.append(ok_q)
        obj["api_take"]["take"]["desfase"] = {"estado": "medido", "actores": d, "q4_ok": ok_q}
        if idx == 3:
            v = variation(deltas)
            if not all(q4s):
                for item in v:
                    if item["veredicto"] == "pasa":
                        item["veredicto"] = "inconcluso"
            obj["api_take"]["take"]["variacion"] = {"tomas": 3, "actores": v}
        _write_json(p, obj)


# ---------------------------------------------------------------------------
# Pruebas unitarias
# ---------------------------------------------------------------------------


class TestF52EvalPassAndCli(unittest.TestCase):
    def test_valid_run_passes_all_criteria_and_exits_0(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            res = f52_eval.evaluate(root)
            self.assertEqual(res["schema"], f52_eval.SCHEMA_VERDICT)
            self.assertEqual(res["verdict"], "pasa")
            self.assertEqual(res["exit_code"], 0)
            for cid in f52_eval.CRITERIA_ORDER:
                self.assertEqual(res["criteria"][cid]["verdict"], "pasa", f"{cid}: {res['criteria'][cid]}")
            self.assertEqual(res["criteria"]["P5"]["metrics"]["fto_restoration"], "not_exposed_by_mod")

            out_file = root / "out" / "verdict.json"
            rc = f52_eval.main([str(root), "--out", str(out_file)])
            self.assertEqual(rc, 0)
            self.assertTrue(out_file.is_file())
            written = _read_json(out_file)
            self.assertEqual(written["verdict"], "pasa")

    def test_cli_exit_1_when_any_fails_even_if_another_inconclusive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            # P6 inconcluso (fichero ausente) y P5 falla (awake=0) -> exit 1
            (root / "takes" / "T6_probe.jsonl").unlink()
            t2 = _read_json(root / "takes" / "T2.json")
            t2["skew_read"]["skew"]["q4"][0]["awake"] = 0
            _write_json(root / "takes" / "T2.json", t2)
            _recompute_t123_api_take(root)

            rc = f52_eval.main([str(root), "--out", str(root / "v.json")])
            self.assertEqual(rc, 1)
            v = _read_json(root / "v.json")
            self.assertEqual(v["verdict"], "falla")
            self.assertEqual(v["criteria"]["P5"]["verdict"], "falla")
            self.assertEqual(v["criteria"]["P6"]["verdict"], "inconcluso")

    def test_cli_exit_2_when_none_fail_and_one_inconclusive(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "takes" / "T6_probe.jsonl").unlink()
            rc = f52_eval.main([str(root), "--out", str(root / "v.json")])
            self.assertEqual(rc, 2)
            v = _read_json(root / "v.json")
            self.assertEqual(v["verdict"], "inconcluso")


class TestManifestAndIsolation(unittest.TestCase):
    def _assert_all_inconcluso(self, root: Path, expected_reason_sub: str) -> None:
        res = f52_eval.evaluate(root)
        self.assertEqual(res["verdict"], "inconcluso")
        self.assertEqual(res["exit_code"], 2)
        for cid in f52_eval.CRITERIA_ORDER:
            self.assertEqual(res["criteria"][cid]["verdict"], "inconcluso")
            self.assertIn(expected_reason_sub, res["criteria"][cid]["reason"] or "")

    def test_manifest_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "manifest.json").unlink()
            self._assert_all_inconcluso(root, "manifest_ausente")

    def test_manifest_truncated(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "manifest.json").write_text('{"schema": "dsbx-f52', encoding="utf-8")
            self._assert_all_inconcluso(root, "manifest_corrupto")

    def test_manifest_git_dirty_true(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            m = _read_json(root / "manifest.json")
            m["git_dirty"] = True
            _write_json(root / "manifest.json", m)
            self._assert_all_inconcluso(root, "git_dirty")

    def test_manifest_bad_git_head(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            m = _read_json(root / "manifest.json")
            m["git_head"] = "not-a-sha"
            _write_json(root / "manifest.json", m)
            self._assert_all_inconcluso(root, "git_head")

    def test_manifest_fake_build_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            m = _read_json(root / "manifest.json")
            m["build"] = "fake"
            _write_json(root / "manifest.json", m)
            self._assert_all_inconcluso(root, "manifest_build_invalido")

    def test_manifest_missing_probe_version(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            m = _read_json(root / "manifest.json")
            m["probe_version"] = ""
            _write_json(root / "manifest.json", m)
            self._assert_all_inconcluso(root, "probe_version")

    def test_manifest_bad_pbo_sha(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            m = _read_json(root / "manifest.json")
            m["pbo_sha256"]["adapter"] = "short"
            _write_json(root / "manifest.json", m)
            self._assert_all_inconcluso(root, "pbo_sha256.adapter")

    def test_manifest_missing_adapter_mod(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            m = _read_json(root / "manifest.json")
            m["mods"]["server"] = "@CF;@DayZSandbox"
            _write_json(root / "manifest.json", m)
            self._assert_all_inconcluso(root, "manifest_mod_sin_adapter")

    def test_manifest_cam_fewer_than_two_keys(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            m = _read_json(root / "manifest.json")
            m["scene"]["cam_keys_n"] = 1
            _write_json(root / "manifest.json", m)
            self._assert_all_inconcluso(root, "manifest_escena_cam_menos_2_claves")

    def test_manifest_uncertified_emote(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            m = _read_json(root / "manifest.json")
            m["scene"]["actors"][1]["emote"] = "EmoteWaveFake"
            _write_json(root / "manifest.json", m)
            self._assert_all_inconcluso(root, "manifest_escena_gesto_no_certificado")

    def test_duplicate_take_id_invalidates_only_colliding_takes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t2 = _read_json(root / "takes" / "T2.json")
            t2["take_id"] = "tk-s1-1"
            _write_json(root / "takes" / "T2.json", t2)
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "inconcluso")
            self.assertIn("take_id_duplicado", res["criteria"]["P1"]["reason"])
            self.assertEqual(res["criteria"]["P5"]["verdict"], "inconcluso")
            self.assertEqual(res["criteria"]["P2"]["verdict"], "pasa")

    def test_mixed_take_id_inside_probe_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T4_probe.jsonl"
            rows = _read_jsonl(p)
            rows[5]["take_id"] = "tk-s1-3"
            _write_jsonl(p, rows)
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "inconcluso")
            self.assertIn("probe_take_id_mezclado", res["criteria"]["P2"]["reason"])

    def test_out_of_order_takes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t4 = _read_json(root / "takes" / "T4.json")
            t4["prepare"]["t_req_ms"] = 20000.0  # antes que T3 (21300)
            _write_json(root / "takes" / "T4.json", t4)
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "inconcluso")
            self.assertIn("orden_tomas_invalido", res["criteria"]["P2"]["reason"])

    def test_scene_not_reapplied_between_takes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t2 = _read_json(root / "takes" / "T2.json")
            t2["scene_apply"]["op_id"] = "op-apply-1"
            _write_json(root / "takes" / "T2.json", t2)
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "inconcluso")
            self.assertIn("escena_no_reaplicada", res["criteria"]["P1"]["reason"])


class TestP1AndP5(unittest.TestCase):
    def test_p1_fails_expansion_jitter_with_cause_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t2 = _read_json(root / "takes" / "T2.json")
            t2["skew_read"]["skew"]["actors"][0]["lo_ms"] = 250
            t2["skew_read"]["skew"]["actors"][0]["hi_ms"] = 260
            _write_json(root / "takes" / "T2.json", t2)
            _recompute_t123_api_take(root)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "falla")
            self.assertEqual(res["criteria"]["P1"]["metrics"]["cause_attribution"]["cause"], "expansion")
            self.assertEqual(res["criteria"]["P5"]["verdict"], "pasa")

    def test_p1_fails_delivery_jitter_with_cause_attribution(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t2 = _read_json(root / "takes" / "T2.json")
            t2["skew_read"]["skew"]["cam_lo_ms"] = 200
            t2["skew_read"]["skew"]["cam_hi_ms"] = 215
            _write_json(root / "takes" / "T2.json", t2)
            _recompute_t123_api_take(root)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "falla")
            self.assertEqual(res["criteria"]["P1"]["metrics"]["cause_attribution"]["cause"], "entrega")

    def test_p1_fails_when_take_did_not_finish_naturally(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t2 = _read_json(root / "takes" / "T2.json")
            t2["final_take_read"]["take"]["state"] = "parada"
            t2["final_take_read"]["take"]["origin"] = "web"
            t2["final_take_read"]["take"]["t_ms"] = 3000
            _write_json(root / "takes" / "T2.json", t2)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "falla")
            self.assertIn("toma_no_termino_sola", res["criteria"]["P1"]["reason"])

    def test_p1_fails_when_api_take_variacion_contradicts_skew(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t3 = _read_json(root / "takes" / "T3.json")
            t3["api_take"]["take"]["variacion"]["actores"][0]["hi_ms"] = 999
            _write_json(root / "takes" / "T3.json", t3)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "falla")
            self.assertIn("api_take_variacion_inconsistente", res["criteria"]["P1"]["reason"])

    def test_p1_inconclusive_when_actor_unmeasured_minus_one(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t3 = _read_json(root / "takes" / "T3.json")
            t3["skew_read"]["skew"]["actors"][1]["lo_ms"] = -1
            t3["skew_read"]["skew"]["actors"][1]["hi_ms"] = -1
            _write_json(root / "takes" / "T3.json", t3)
            _recompute_t123_api_take(root)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "inconcluso")

    def test_p1_inconclusive_when_t3_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "takes" / "T3.json").unlink()
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "inconcluso")
            self.assertEqual(res["criteria"]["P5"]["verdict"], "inconcluso")

    def test_p1_inconclusive_when_t2_truncated(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "takes" / "T2.json").write_text('{"take_id": "tk-s1-2"', encoding="utf-8")
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "inconcluso")
            self.assertEqual(res["criteria"]["P5"]["verdict"], "inconcluso")

    def test_p1_inconclusive_when_rev_changes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t2 = _read_json(root / "takes" / "T2.json")
            t2["rev"] = 2
            _write_json(root / "takes" / "T2.json", t2)
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P1"]["verdict"], "inconcluso")

    def test_p5_fails_awake_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t2 = _read_json(root / "takes" / "T2.json")
            t2["skew_read"]["skew"]["q4"][0]["awake"] = 0
            _write_json(root / "takes" / "T2.json", t2)
            _recompute_t123_api_take(root)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P5"]["verdict"], "falla")
            self.assertEqual(res["criteria"]["P1"]["verdict"], "inconcluso")

    def test_p5_fails_fto_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t3 = _read_json(root / "takes" / "T3.json")
            t3["skew_read"]["skew"]["q4"][1]["fto"] = 2
            _write_json(root / "takes" / "T3.json", t3)
            _recompute_t123_api_take(root)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P5"]["verdict"], "falla")

    def test_p5_fails_halt_zero(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t1 = _read_json(root / "takes" / "T1.json")
            t1["skew_read"]["skew"]["q4"][0]["halt"] = 0
            _write_json(root / "takes" / "T1.json", t1)
            _recompute_t123_api_take(root)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P5"]["verdict"], "falla")

    def test_p5_inconclusive_when_q4_empty(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t1 = _read_json(root / "takes" / "T1.json")
            t1["skew_read"]["skew"]["q4"] = []
            _write_json(root / "takes" / "T1.json", t1)
            _recompute_t123_api_take(root)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P5"]["verdict"], "inconcluso")
            self.assertIn("q4_sin_actores_escena", res["criteria"]["P5"]["reason"])
            self.assertEqual(res["criteria"]["P1"]["verdict"], "inconcluso")

    def test_p5_optional_fto_probe_pass_and_fail(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            for idx in (1, 2, 3):
                p = root / "takes" / f"T{idx}.json"
                obj = _read_json(p)
                obj["fto_probe"] = {"before": 2, "after": 2}
                _write_json(p, obj)
            res_ok = f52_eval.evaluate(root)
            self.assertEqual(res_ok["criteria"]["P5"]["verdict"], "pasa")
            self.assertEqual(res_ok["criteria"]["P5"]["metrics"]["fto_restoration"], "verified_by_optional_probe")

            t2 = _read_json(root / "takes" / "T2.json")
            t2["fto_probe"] = {"before": 2, "after": 0}
            _write_json(root / "takes" / "T2.json", t2)
            res_bad = f52_eval.evaluate(root)
            self.assertEqual(res_bad["criteria"]["P5"]["verdict"], "falla")
            self.assertIn("fto_no_restaurado", res_bad["criteria"]["P5"]["reason"])


class TestP2WebStop(unittest.TestCase):
    def test_p2_fails_wrong_origin(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t4 = _read_json(root / "takes" / "T4.json")
            t4["final_take_read"]["take"]["origin"] = "juego"
            _write_json(root / "takes" / "T4.json", t4)
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "falla")
            self.assertIn("estado_no_parada_web", res["criteria"]["P2"]["reason"])

    def test_p2_fails_restore_too_slow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T4_probe.jsonl"
            rows = _read_jsonl(p)
            # Mantener cámara activa hasta +1100 ms tras stop_req (34650) y soltar en +1200 ms.
            rows = [r for r in rows if r["t_ms"] <= 34750.0]
            fr = rows[-1]["frame"] + 1
            for step in range(3200, 4200, 100):
                rows.append(_probe_row(31650.0 + step, "tk-s1-4", fr, active=True, cam_t_ms=step))
                fr += 1
            rows.append(_probe_row(35850.0, "tk-s1-4", fr, active=False))
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "falla")
            self.assertIn("retorno_tardio", res["criteria"]["P2"]["reason"])

    def test_p2_inconclusive_when_clock_uncertainty_pushes_over_1000ms(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            # Retorno medido a +970 ms (35620 - 34650), U=50 -> hi=1020 >= 1000, lo=900 < 1000 -> inconcluso
            t4 = _read_json(root / "takes" / "T4.json")
            t4["clock_uncertainty_ms"] = 50.0
            _write_json(root / "takes" / "T4.json", t4)

            p = root / "takes" / "T4_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] <= 34750.0]
            fr = rows[-1]["frame"] + 1
            rows.append(_probe_row(35600.0, "tk-s1-4", fr, active=True, cam_t_ms=3950))
            rows.append(_probe_row(35620.0, "tk-s1-4", fr + 1, active=False))
            rows.append(_probe_row(35720.0, "tk-s1-4", fr + 2, active=False))
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "inconcluso")
            self.assertIn("incertidumbre_supera_plazo", res["criteria"]["P2"]["reason"])

    def test_p2_fails_view_never_returns_to_player(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T4_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] <= 34750.0]
            fr = rows[-1]["frame"] + 1
            for dt in (34850.0, 35300.0, 35800.0):
                rows.append(_probe_row(dt, "tk-s1-4", fr, active=False, view_pos_m=CAM_VIEW))
                fr += 1
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "falla")
            self.assertIn("vista_no_vuelve_al_jugador", res["criteria"]["P2"]["reason"])

    def test_p2_fails_hud_not_restored(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T4_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] <= 34750.0]
            fr = rows[-1]["frame"] + 1
            for dt in (34850.0, 35300.0, 35800.0):
                rows.append(_probe_row(dt, "tk-s1-4", fr, active=False, hud_hidden=True))
                fr += 1
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "falla")
            self.assertIn("hud_no_restaurado", res["criteria"]["P2"]["reason"])

    def test_p2_fails_control_not_restored(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T4_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] <= 34750.0]
            fr = rows[-1]["frame"] + 1
            for dt in (34850.0, 35300.0, 35800.0):
                rows.append(_probe_row(dt, "tk-s1-4", fr, active=False, control_disabled=True))
                fr += 1
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "falla")
            self.assertIn("control_no_devuelto", res["criteria"]["P2"]["reason"])

    def test_p2_fails_actor_still_moving(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t4 = _read_json(root / "takes" / "T4.json")
            t4["actor_samples"][2]["read"]["actors"][0][8] = "moving"
            _write_json(root / "takes" / "T4.json", t4)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "falla")
            self.assertIn("actor_sigue_moviendose", res["criteria"]["P2"]["reason"])

    def test_p2_fails_actor_drifts_after_stop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t4 = _read_json(root / "takes" / "T4.json")
            t4["actor_samples"][3]["read"]["actors"][0][2] += 1200  # +1,2 m > 0,5 m
            _write_json(root / "takes" / "T4.json", t4)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "falla")
            self.assertIn("actor_se_desplaza_tras_stop", res["criteria"]["P2"]["reason"])

    def test_p2_fails_new_gesture_after_stop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t4 = _read_json(root / "takes" / "T4.json")
            t4["actor_samples"][2]["read"]["gestures"].append(["act-02", 1, "playing", 45500, None])
            _write_json(root / "takes" / "T4.json", t4)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "falla")
            self.assertIn("gesto_sigue_activo_tras_stop", res["criteria"]["P2"]["reason"])

    def test_p2_fails_second_stop_causes_second_transition(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t4 = _read_json(root / "takes" / "T4.json")
            t4["take_transitions"].append({"t_ms": 34830.0, "take_id": "tk-s1-4", "state": "parada", "origin": "web"})
            _write_json(root / "takes" / "T4.json", t4)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "falla")
            self.assertIn("doble_transicion_en_stop", res["criteria"]["P2"]["reason"])

    def test_p2_inconclusive_stop_outside_3s_window(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t4 = _read_json(root / "takes" / "T4.json")
            t4["stop_op"]["t_req_ms"] = 33000.0  # 1350 ms < 2500 ms
            t4["stop_op"]["t_done_ms"] = 33030.0
            t4["second_stop"]["t_req_ms"] = 33150.0
            t4["second_stop"]["t_done_ms"] = 33170.0
            _write_json(root / "takes" / "T4.json", t4)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "inconcluso")
            self.assertIn("stop_fuera_de_ventana_3s", res["criteria"]["P2"]["reason"])

    def test_p2_inconclusive_inactive_camera(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T4_probe.jsonl"
            rows = [_probe_row(31400.0 + i * 100.0, "tk-s1-4", i, active=False) for i in range(40)]
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "inconcluso")
            self.assertIn("camara_inactiva_durante_toma", res["criteria"]["P2"]["reason"])

    def test_p2_inconclusive_probe_missing_or_truncated(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "takes" / "T4_probe.jsonl").unlink()
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P2"]["verdict"], "inconcluso")

            (root / "takes" / "T4_probe.jsonl").write_text('{"t_ms": 31400.0\n', encoding="utf-8")
            res2 = f52_eval.evaluate(root)
            self.assertEqual(res2["criteria"]["P2"]["verdict"], "inconcluso")


class TestP3KeyAndNegatives(unittest.TestCase):
    def test_p3_fails_wrong_origin(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t5 = _read_json(root / "takes" / "T5.json")
            t5["final_take_read"]["take"]["origin"] = "web"
            _write_json(root / "takes" / "T5.json", t5)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P3"]["verdict"], "falla")
            self.assertIn("estado_no_parada_juego", res["criteria"]["P3"]["reason"])

    def test_p3_fails_positive_restore_too_slow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T5_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] <= 55450.0]
            fr = rows[-1]["frame"] + 1
            for step in range(3200, 4200, 100):
                rows.append(_probe_row(52350.0 + step, "tk-s1-5", fr, active=True, cam_t_ms=step))
                fr += 1
            rows.append(_probe_row(56550.0, "tk-s1-5", fr, active=False))
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P3"]["verdict"], "falla")
            self.assertIn("retorno_tardio", res["criteria"]["P3"]["reason"])

    def test_p3_fails_neg_chat_stops_take(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t5 = _read_json(root / "takes" / "T5.json")
            t5["neg_chat_open"]["after_take_read"]["take"]["state"] = "parada"
            t5["neg_chat_open"]["after_take_read"]["take"]["origin"] = "juego"
            _write_json(root / "takes" / "T5.json", t5)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P3"]["verdict"], "falla")
            self.assertIn("tecla_paro_toma_con_chat_abierto", res["criteria"]["P3"]["reason"])

    def test_p3_fails_neg_chat_changes_camera(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t5 = _read_json(root / "takes" / "T5.json")
            t5["neg_chat_open"]["after_cam_read"] = {
                "cam": {
                    "active": 1, "playing": 0, "cam_id": CAM_ID, "t_ms": 0, "dur_ms": 0,
                    "pose": [6154000, 306220, 7610000, 28000, 0, 42000],
                    "mode": "path", "ground_mm": 304000, "mark_seq": 0, "marks": [],
                }
            }
            _write_json(root / "takes" / "T5.json", t5)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P3"]["verdict"], "falla")
            self.assertIn("camara_cambiada_con_chat_abierto", res["criteria"]["P3"]["reason"])

    def test_p3_inconclusive_neg_chat_not_open_in_probe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T5_neg_chat_probe.jsonl"
            rows = _read_jsonl(p)
            rows[1]["chat_open"] = False
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P3"]["verdict"], "inconcluso")
            self.assertIn("chat_no_acreditado_abierto", res["criteria"]["P3"]["reason"])

    def test_p3_inconclusive_neg_chat_key_delivery_not_proven(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t5 = _read_json(root / "takes" / "T5.json")
            t5["neg_chat_open"]["key_press"]["method"] = "otra_via_no_probada"
            _write_json(root / "takes" / "T5.json", t5)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P3"]["verdict"], "inconcluso")
            self.assertIn("tecla_no_demostrada_en_juego", res["criteria"]["P3"]["reason"])

    def test_p3_fails_neg_no_take_changes_take_state(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t5 = _read_json(root / "takes" / "T5.json")
            t5["neg_no_take"]["after_take_read"]["take"]["origin"] = "web"
            _write_json(root / "takes" / "T5.json", t5)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P3"]["verdict"], "falla")
            self.assertIn("estado_toma_cambiado_sin_toma", res["criteria"]["P3"]["reason"])

    def test_p3_inconclusive_neg_no_take_window_unfocused(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            t5 = _read_json(root / "takes" / "T5.json")
            t5["neg_no_take"]["key_press"]["window_focused"] = False
            _write_json(root / "takes" / "T5.json", t5)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P3"]["verdict"], "inconcluso")
            self.assertIn("tecla_no_demostrada_en_juego", res["criteria"]["P3"]["reason"])

    def test_p3_inconclusive_neg_probe_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "takes" / "T5_neg_chat_probe.jsonl").unlink()
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P3"]["verdict"], "inconcluso")


class TestP6NaturalEnd(unittest.TestCase):
    def test_p6_fails_camera_stuck_active_at_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T6_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["cam_active"] == 1 or r["t_ms"] < 71600.0]
            fr = rows[-1]["frame"] + 1
            rows.append(_probe_row(77650.0, "tk-s1-6", fr, active=True, cam_t_ms=CAM_DUR_MS, cam_playing=0))
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P6"]["verdict"], "falla")
            self.assertIn("camara_no_se_solto_al_acabar", res["criteria"]["P6"]["reason"])

    def test_p6_fails_view_stuck_far_after_natural_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T6_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] < 77650.0]
            fr = rows[-1]["frame"] + 1
            for dt in (77650.0, 78200.0, 78800.0):
                rows.append(_probe_row(dt, "tk-s1-6", fr, active=False, view_pos_m=CAM_VIEW))
                fr += 1
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P6"]["verdict"], "falla")
            self.assertIn("vista_no_vuelve_al_jugador", res["criteria"]["P6"]["reason"])

    def test_p6_fails_control_returns_late(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T6_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] < 77650.0]
            fr = rows[-1]["frame"] + 1
            rows.append(_probe_row(77650.0, "tk-s1-6", fr, active=False, control_disabled=True))
            rows.append(_probe_row(78750.0, "tk-s1-6", fr + 1, active=False, control_disabled=True))
            rows.append(_probe_row(78850.0, "tk-s1-6", fr + 2, active=False, control_disabled=False))
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P6"]["verdict"], "falla")
            self.assertIn("retorno_tardio", res["criteria"]["P6"]["reason"])

    def test_p6_fails_hud_not_restored(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T6_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] < 77650.0]
            fr = rows[-1]["frame"] + 1
            for dt in (77650.0, 78200.0, 78800.0):
                rows.append(_probe_row(dt, "tk-s1-6", fr, active=False, hud_hidden=True))
                fr += 1
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P6"]["verdict"], "falla")
            self.assertIn("hud_no_restaurado", res["criteria"]["P6"]["reason"])

    def test_p6_inconclusive_transition_gap_straddles_1000ms(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T6_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] < 77650.0]
            fr = rows[-1]["frame"] + 1
            # Hueco de 1100 ms entre último activo (77550) y primer inactivo (78650).
            rows.append(_probe_row(78650.0, "tk-s1-6", fr, active=False))
            rows.append(_probe_row(78750.0, "tk-s1-6", fr + 1, active=False))
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P6"]["verdict"], "inconcluso")
            self.assertIn("incertidumbre_supera_plazo", res["criteria"]["P6"]["reason"])

    def test_p6_inconclusive_inactive_camera(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T6_probe.jsonl"
            rows = [_probe_row(71400.0 + i * 100.0, "tk-s1-6", i, active=False) for i in range(10)]
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P6"]["verdict"], "inconcluso")
            self.assertIn("camara_inactiva_durante_toma", res["criteria"]["P6"]["reason"])

    def test_p6_inconclusive_probe_truncated(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "takes" / "T6_probe.jsonl").write_text('{"t_ms": 71400.0, "take_id":\n', encoding="utf-8")
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P6"]["verdict"], "inconcluso")


class TestP4DeadMan(unittest.TestCase):
    def test_p4_passes_when_allow_damage_was_false_and_stays_false(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root, allow_damage_before=False)
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "pasa")
            dmg = res["criteria"]["P4"]["metrics"]["damage_restore"]["metrics"]
            self.assertIs(dmg["allow_damage_before"], False)
            self.assertIs(dmg["allow_damage_after"], False)

    def test_p4_fails_wrong_origin_in_server_log(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            lp = root / "logs" / "server_script.log"
            lp.write_text(lp.read_text(encoding="utf-8").replace('"hombre_muerto"', '"web"'), encoding="utf-8")

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "falla")
            self.assertIn("origen_parada_no_hombre_muerto", res["criteria"]["P4"]["reason"])

    def test_p4_fails_server_stays_rolling_after_lease_lost(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            lp = root / "logs" / "server_script.log"
            lines = [ln for ln in lp.read_text(encoding="utf-8").splitlines() if '"hombre_muerto"' not in ln]
            stuck = json.dumps(
                {"take": {"take_id": "tk-s1-7", "state": "rodando", "origin": "", "t_ms": 5100, "dur_ms": CAM_DUR_MS, "bad": []}},
                separators=(",", ":"),
            )
            lines.append(f"20:01:36.800 SCRIPT    (I): [DSBX_QA_TAKE] kind=take tick_ms=106800 read={stuck}")
            lp.write_text("\n".join(lines) + "\n", encoding="utf-8")

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "falla")
            self.assertIn("hombre_muerto_no_paro_toma", res["criteria"]["P4"]["reason"])

    def test_p4_fails_client_camera_never_releases(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T7_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["cam_active"] == 1 or r["t_ms"] < 91600.0]
            fr = rows[-1]["frame"] + 1
            for step in range(4100, 6200, 100):
                rows.append(_probe_row(91650.0 + step, "tk-s1-7", fr, active=True, cam_t_ms=min(step, CAM_DUR_MS)))
                fr += 1
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "falla")
            self.assertIn("camara_no_suelta", res["criteria"]["P4"]["reason"])

    def test_p4_fails_client_view_stays_far(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            p = root / "takes" / "T7_probe.jsonl"
            rows = [r for r in _read_jsonl(p) if r["t_ms"] < 95750.0]
            fr = rows[-1]["frame"] + 1
            for dt in (95750.0, 96500.0, 97800.0):
                rows.append(_probe_row(dt, "tk-s1-7", fr, active=False, view_pos_m=CAM_VIEW))
                fr += 1
            _write_jsonl(p, rows)

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "falla")
            self.assertIn("vista_no_vuelve_al_jugador", res["criteria"]["P4"]["reason"])

    def test_p4_fails_damage_not_disabled_on_arm(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            lp = root / "logs" / "server_script.log"
            text = lp.read_text(encoding="utf-8").replace(
                "allow_damage=0 take_id=tk-s1-7 state=armada",
                "allow_damage=1 take_id=tk-s1-7 state=armada",
            )
            lp.write_text(text, encoding="utf-8")

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "falla")
            self.assertIn("dano_no_desactivado_en_arm", res["criteria"]["P4"]["reason"])

    def test_p4_fails_damage_not_restored_after_deadman(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root, allow_damage_before=True)
            lp = root / "logs" / "server_script.log"
            text = lp.read_text(encoding="utf-8").replace(
                "allow_damage=1 take_id=tk-s1-7 state=parada",
                "allow_damage=0 take_id=tk-s1-7 state=parada",
            )
            lp.write_text(text, encoding="utf-8")

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "falla")
            self.assertIn("permiso_dano_no_restaurado", res["criteria"]["P4"]["reason"])

    def test_p4_fails_blind_set_allow_damage_true_when_before_was_false(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root, allow_damage_before=False)
            lp = root / "logs" / "server_script.log"
            text = lp.read_text(encoding="utf-8").replace(
                "allow_damage=0 take_id=tk-s1-7 state=parada",
                "allow_damage=1 take_id=tk-s1-7 state=parada",
            )
            lp.write_text(text, encoding="utf-8")

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "falla")
            self.assertIn("permiso_dano_no_restaurado", res["criteria"]["P4"]["reason"])

    def test_p4_inconclusive_server_log_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "logs" / "server_script.log").unlink()

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "inconcluso")
            self.assertIn("archivo_ausente", res["criteria"]["P4"]["reason"])

    def test_p4_inconclusive_server_log_truncated_qa_line(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            lp = root / "logs" / "server_script.log"
            lp.write_text(
                '20:01:35.670 SCRIPT    (I): [DSBX_QA_TAKE] kind=take tick_ms=105670 read={"take":{"take_id":"tk-s1-7"\n',
                encoding="utf-8",
            )
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "inconcluso")
            self.assertIn("server_log_linea_corrupta", res["criteria"]["P4"]["reason"])

    def test_p4_inconclusive_missing_lease_lost(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            lp = root / "logs" / "server_script.log"
            lines = [
                ln for ln in lp.read_text(encoding="utf-8").splitlines()
                if "lease lost" not in ln and '"hombre_muerto"' not in ln
            ]
            lp.write_text("\n".join(lines) + "\n", encoding="utf-8")

            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "inconcluso")
            self.assertIn("sin_lease_lost_en_server_log", res["criteria"]["P4"]["reason"])

    def test_p4_inconclusive_client_probe_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _build_valid_run(root)
            (root / "takes" / "T7_probe.jsonl").unlink()
            res = f52_eval.evaluate(root)
            self.assertEqual(res["criteria"]["P4"]["verdict"], "inconcluso")


if __name__ == "__main__":
    unittest.main()
