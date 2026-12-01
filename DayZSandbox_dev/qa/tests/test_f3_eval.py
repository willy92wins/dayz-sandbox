"""Pruebas unitarias del oráculo F3 (`qa/f3_eval.py`).

Solo stdlib (`unittest`). Todas las fixtures sintéticas se construyen en
directorios temporales dentro de cada test, sin ficheros sueltos.
"""

from __future__ import annotations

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

import f3_eval  # noqa: E402

PARTISANO_ITEMS = list(f3_eval.C1_EXPECTED_ACTORS["act-01"]["items"])
CIVIL_ITEMS = list(f3_eval.C1_EXPECTED_ACTORS["act-02"]["items"])

EMOTE_IDS = {
    "EmoteNod": 58,
    "EmoteShake": 59,
    "EmoteShrug": 60,
    "EmoteClap": 39,
    "EmoteMove": 52,
    "EmoteDown": 53,
    "EmoteCome": 54,
    "EmoteTauntThink": 51,
}


def _mm(meters: float) -> int:
    return round(meters * 1000)


def _actor_row(
    lid: str,
    x_m: float,
    z_m: float,
    t_ms: int,
    *,
    cls: str = "SurvivorM_Mirek",
    items: list[str] | None = None,
    mark_i: int = -1,
    mark_st: str = "idle",
    y_m: float = 300.0,
    yaw_deg: float = 35.0,
) -> list[Any]:
    return [
        lid,
        cls,
        _mm(x_m),
        _mm(y_m),
        _mm(z_m),
        round(yaw_deg * 1000) % 360000,
        list(PARTISANO_ITEMS if items is None else items),
        mark_i,
        mark_st,
        t_ms,
    ]


def _dead_row(lid: str, t_ms: int) -> list[Any]:
    return [lid, None, None, None, None, None, [], -1, "idle", t_ms]


def _obs_line(t_ms: float, row: list[Any], gestures: list[list[Any]] | None = None) -> dict[str, Any]:
    return {
        "kind": "observe",
        "t_ms": t_ms,
        "verb": "actor.observe",
        "status": "done",
        "read": {"actors": [row], "gestures": list(gestures or [])},
    }


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    path.write_text(text, encoding="utf-8", newline="\n")


def _hello_pair(
    *,
    req_id: int = 0,
    inst: str = "1" * 32,
    epoch: str = "2" * 32,
    session: str = "3" * 16,
    build: str = "diag",
    actor_engine: str = "expansion",
    scene: int = 1,
    world_size: int = 15360,
    t_ms: float = 1000.0,
) -> list[dict[str, Any]]:
    return [
        {
            "req_id": req_id,
            "t_ms": t_ms,
            "dir": "req",
            "method": "POST",
            "path": "/hello",
            "query": {},
            "body": {
                "proto": "dsbx1",
                "peer": "server",
                "inst": inst,
                "epoch": epoch,
                "mod_ver": "0.1.0",
                "build": build,
                "map": "chernarusplus",
                "world_size": world_size,
                "modset": ["DayZSandbox", "DayZSandbox_Expansion"]
                if actor_engine == "expansion"
                else ["DayZSandbox"],
                "actor_engine": actor_engine,
                "scene": scene,
            },
        },
        {
            "req_id": req_id,
            "t_ms": t_ms + 5.0,
            "dir": "resp",
            "method": "POST",
            "path": "/hello",
            "http": 200,
            "upstream_status": 200,
            "query": {},
            "body": {
                "ok": True,
                "session": session,
                "conn": 1,
                "lease_ms": 3000,
                "hold_ms": 2000,
                "wire_cap": 3500,
            },
        },
    ]


def _roam_samples_10min(
    p0_x: float = 6176.0,
    p0_z: float = 7632.0,
    duration_s: int = 600,
) -> list[dict[str, Any]]:
    """Traza sintética de ROAM de 10 min dentro de 15 m, con recorrido y paradas > cotas."""
    lines: list[dict[str, Any]] = [
        {
            "kind": "meta",
            "lid": "act-01",
            "behaviour": "ROAM",
            "p0": {"x": p0_x, "z": p0_z},
            "radius_m": 15.0,
        }
    ]
    for sec in range(0, duration_s + 1):
        phase = sec % 20
        if phase in (0, 1):
            x, z, st = p0_x, p0_z, "idle"
        elif 2 <= phase <= 5:
            frac = (phase - 1) / 4.0
            x, z, st = p0_x + 8.0 * frac, p0_z, "moving"
        elif phase in (6, 7):
            x, z, st = p0_x + 8.0, p0_z, "idle"
        elif 8 <= phase <= 11:
            frac = (phase - 7) / 4.0
            x, z, st = p0_x + 8.0, p0_z + 8.0 * frac, "moving"
        elif phase in (12, 13):
            x, z, st = p0_x + 8.0, p0_z + 8.0, "idle"
        else:
            frac = (phase - 13) / 6.0
            x, z, st = p0_x + 8.0 * (1.0 - frac), p0_z + 8.0 * (1.0 - frac), "moving"
        t_ms = sec * 1000
        row = _actor_row("act-01", x, z, t_ms, mark_i=-1, mark_st=st)
        lines.append(_obs_line(float(100000 + t_ms), row))
    return lines


def _build_valid_run(root: Path) -> Path:
    """Construye una carpeta de evidencia sintética mínima que PASA todos los criterios."""
    manifest = {
        "schema": f3_eval.SCHEMA_MANIFEST,
        "git_head": "d1db8c4" + "0" * 33,
        "git_dirty": False,
        "build": "diag",
        "pbo_sha256": {"core": "a" * 64, "adapter": "b" * 64},
        "boots": {
            "with_adapter": {
                "mod_arg": "@CF;@Dabs Framework;@DayZ-Expansion-Core;@DayZ-Expansion-AI;@DayZSandbox;@DayZSandbox_Expansion",
                "started_utc": "2026-12-01T20:00:00Z",
                "t0_ms": 0.0,
                "t0_wall": "21:00:00.000",
            },
            "without_adapter": {
                "mod_arg": "@CF;@Dabs Framework;@DayZ-Expansion-Core;@DayZ-Expansion-AI;@DayZSandbox",
                "started_utc": "2026-12-01T20:20:00Z",
                "t0_ms": 1200000.0,
                "t0_wall": "21:20:00.000",
            },
        },
        "director_uid": "76561198000000001",
    }
    _write_json(root / "manifest.json", manifest)

    # hello (arranque 1 con adaptador)
    _write_jsonl(root / "with_adapter" / "hello.jsonl", _hello_pair())

    # C1: actor.apply de act-01 y act-02
    row_act01 = _actor_row("act-01", 6176.0, 7632.0, 3400, cls="SurvivorM_Mirek", items=PARTISANO_ITEMS, mark_i=0, mark_st="moving")
    row_act02 = _actor_row("act-02", 6189.0, 7638.0, 3450, cls="SurvivorF_Linda", items=CIVIL_ITEMS, mark_i=-1, mark_st="idle", yaw_deg=250.0)
    _write_jsonl(
        root / "with_adapter" / "c1_apply.jsonl",
        [
            {
                "kind": "actor.apply",
                "t_ms": 3400.0,
                "op_id": "rd-1",
                "args": {
                    "f2": 1,
                    "doc_id": "d-7c19e2a4",
                    "rev": 1,
                    "hash": "c" * 64,
                    "a_lid": "act-01",
                    "a_cls": "SurvivorM_Mirek",
                    "a_x_mm": 6176000,
                    "a_z_mm": 7632000,
                    "a_yaw_mdeg": 35000,
                    "a_items": list(PARTISANO_ITEMS),
                    "a_behaviour": "ONCE",
                    "a_roam_mm": 15000,
                    "mk_x_mm": [6181000, 6185000],
                    "mk_z_mm": [7635000, 7639000],
                    "g_emote": ["EmoteShake"],
                    "g_at": [1],
                    "g_t_ms": [-1],
                },
                "status": "done",
                "reason": None,
                "read": {"actors": [row_act01], "gestures": []},
            },
            {
                "kind": "actor.apply",
                "t_ms": 3450.0,
                "op_id": "rd-2",
                "args": {
                    "f2": 1,
                    "doc_id": "d-7c19e2a4",
                    "rev": 1,
                    "hash": "c" * 64,
                    "a_lid": "act-02",
                    "a_cls": "SurvivorF_Linda",
                    "a_x_mm": 6189000,
                    "a_z_mm": 7638000,
                    "a_yaw_mdeg": 250000,
                    "a_items": list(CIVIL_ITEMS),
                    "a_behaviour": "HOLD",
                    "a_roam_mm": 15000,
                    "mk_x_mm": [],
                    "mk_z_mm": [],
                    "g_emote": ["EmoteNod"],
                    "g_at": [-1],
                    "g_t_ms": [1500],
                },
                "status": "done",
                "reason": None,
                "read": {"actors": [row_act02], "gestures": []},
            },
        ],
    )

    # C2a: ONCE normal (2 marcas: paso por marca 0 y quieto 10 s en marca 1)
    c2_normal: list[dict[str, Any]] = [
        {
            "kind": "meta",
            "lid": "act-01",
            "behaviour": "ONCE",
            "marks": [{"x": 6181.0, "z": 7635.0}, {"x": 6185.0, "z": 7639.0}],
        },
        _obs_line(5000.0, _actor_row("act-01", 6176.0, 7632.0, 0, mark_i=0, mark_st="moving")),
        _obs_line(6000.0, _actor_row("act-01", 6179.0, 7634.0, 1000, mark_i=0, mark_st="moving")),
        _obs_line(7000.0, _actor_row("act-01", 6181.0, 7635.0, 2000, mark_i=1, mark_st="moving")),
        _obs_line(8000.0, _actor_row("act-01", 6183.0, 7637.0, 3000, mark_i=1, mark_st="moving")),
    ]
    for step in range(11):
        t = 4000 + step * 1000
        c2_normal.append(
            _obs_line(
                float(5000 + t),
                _actor_row("act-01", 6185.0, 7639.0, t, mark_i=1, mark_st="arrived"),
            )
        )
    _write_jsonl(root / "with_adapter" / "c2_once_normal.jsonl", c2_normal)

    # C2b: marca imposible (atasco -> unreachable en mark_i=0, lejos de la marca)
    c2_imp: list[dict[str, Any]] = [
        {
            "kind": "meta",
            "lid": "act-01",
            "behaviour": "ONCE",
            "mark_i": 0,
            "mark": {"x": 6250.0, "z": 7700.0},
        }
    ]
    for step in range(8):
        t = step * 1000
        st = "unreachable" if t >= 5000 else "moving"
        c2_imp.append(
            _obs_line(
                float(25000 + t),
                _actor_row("act-01", 6176.0, 7632.0, t, mark_i=0, mark_st=st),
            )
        )
    _write_jsonl(root / "with_adapter" / "c2_once_impossible.jsonl", c2_imp)

    # C3a: los 8 gestos del catálogo
    trials = []
    cb_events = []
    for idx, emote in enumerate(f3_eval.CATALOG_EMOTES):
        base = 10000 + idx * 5000
        aid = f"10:{100 + idx}"
        trials.append(
            {
                "kind": "gesture_trial",
                "emote": emote,
                "lid": "act-01",
                "gi": 0,
                "actor_id": aid,
                "t_ms": float(base + 2100),
                "read": {
                    "actors": [_actor_row("act-01", 6176.0, 7632.0, base + 2000)],
                    "gestures": [
                        ["act-01", 0, "requested", base, None],
                        ["act-01", 0, "playing", base + 150, None],
                        ["act-01", 0, "finished", base + 1900, None],
                    ],
                },
            }
        )
        cb_events.append(
            {
                "t_ms": float(base + 100),
                "ev": "bound",
                "actor_id": aid,
                "cb_inst_id": idx + 1,
                "gesture_id": EMOTE_IDS[emote],
                "cmd_id": 1,
            }
        )
    _write_jsonl(root / "with_adapter" / "c3_gestures.jsonl", trials)

    # C3b: actor.reset en mitad de un gesto + ningún EmoteCB nuevo tras reset
    cb_events.append(
        {
            "t_ms": 59880.0,
            "ev": "bound",
            "actor_id": "10:999",
            "cb_inst_id": 9,
            "gesture_id": EMOTE_IDS["EmoteClap"],
            "cmd_id": 1,
        }
    )
    _write_jsonl(root / "with_adapter" / "emote_cb.jsonl", cb_events)
    _write_json(
        root / "with_adapter" / "c3_reset.json",
        {
            "lid": "act-01",
            "gi": 0,
            "emote": "EmoteClap",
            "actor_id": "10:999",
            "pre_reset_observe": {
                "t_ms": 60000.0,
                "status": "done",
                "read": {
                    "actors": [_actor_row("act-01", 6176.0, 7632.0, 60000)],
                    "gestures": [
                        ["act-01", 0, "requested", 59800, None],
                        ["act-01", 0, "playing", 59900, None],
                    ],
                },
            },
            "reset_op": {
                "t_ms": 60100.0,
                "verb": "actor.reset",
                "op_id": "rd-30",
                "status": "done",
                "reason": None,
                "read": {"actors": [], "gestures": []},
            },
            "observe_window": {"start_t_ms": 59700.0, "end_t_ms": 65500.0},
        },
    )

    # C4a: HOLD quieto 10 s
    c4_hold: list[dict[str, Any]] = [{"kind": "meta", "lid": "act-02", "behaviour": "HOLD"}]
    for step in range(11):
        t = step * 1000
        jitter = 0.05 if step % 2 else 0.0
        c4_hold.append(
            _obs_line(
                float(70000 + t),
                _actor_row(
                    "act-02",
                    6189.0 + jitter,
                    7638.0,
                    t,
                    cls="SurvivorF_Linda",
                    items=CIVIL_ITEMS,
                    mark_i=-1,
                    mark_st="idle",
                ),
            )
        )
    _write_jsonl(root / "with_adapter" / "c4_hold.jsonl", c4_hold)

    # C4b: ROAM 10 min dentro del radio de la escena (15 m)
    _write_jsonl(root / "with_adapter" / "c4_roam.jsonl", _roam_samples_10min())

    # C5: segundo arranque sin adaptador
    _write_jsonl(
        root / "without_adapter" / "hello.jsonl",
        _hello_pair(
            req_id=0,
            inst="4" * 32,
            epoch="5" * 32,
            session="6" * 16,
            actor_engine="none",
            t_ms=1201000.0,
        ),
    )
    _write_json(
        root / "without_adapter" / "c5_apply.json",
        {
            "t_ms": 1205000.0,
            "doc_id": "d-7c19e2a4",
            "actor_count": 2,
            "http_status": 422,
            "body": {
                "ok": False,
                "code": "expansion_unavailable",
                "http": 422,
                "pointer": "/entities/0",
                "msg": "La escena contiene actores y no hay motor de actores.",
                "errors": [
                    {"code": "expansion_unavailable", "pointer": "/entities/0", "msg": "act-01"},
                    {"code": "expansion_unavailable", "pointer": "/entities/1", "msg": "act-02"},
                ],
            },
            "delivered_orders": [],
        },
    )
    return root


class _RunTestCase(unittest.TestCase):
    def make_run(self) -> Path:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        return _build_valid_run(Path(td.name))


# ---------------------------------------------------------------------------
# Global y manifiesto
# ---------------------------------------------------------------------------


class TestGlobalAndManifest(_RunTestCase):
    def test_valid_run_passes_all(self):
        root = self.make_run()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["verdict"], "PASA")
        self.assertEqual(out["exit_code"], 0)
        for cid in f3_eval.CRITERIA_ORDER:
            self.assertEqual(out["criteria"][cid]["verdict"], "PASA", cid)
            self.assertIsNone(out["criteria"][cid]["reason"], cid)

    def test_missing_manifest_inconcluso(self):
        root = self.make_run()
        (root / "manifest.json").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["verdict"], "INCONCLUSO")
        self.assertEqual(out["exit_code"], 2)
        for cid in f3_eval.CRITERIA_ORDER:
            self.assertEqual(out["criteria"][cid]["verdict"], "INCONCLUSO")
            self.assertEqual(out["criteria"][cid]["reason"], "manifest_ausente")

    def test_corrupt_manifest_inconcluso(self):
        root = self.make_run()
        (root / "manifest.json").write_text("{malformed", encoding="utf-8")
        out = f3_eval.evaluate(root)
        self.assertEqual(out["verdict"], "INCONCLUSO")
        self.assertEqual(out["criteria"]["hello"]["reason"], "manifest_corrupto")

    def test_git_dirty_inconcluso(self):
        root = self.make_run()
        m = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        m["git_dirty"] = True
        _write_json(root / "manifest.json", m)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["verdict"], "INCONCLUSO")
        for cid in f3_eval.CRITERIA_ORDER:
            self.assertEqual(out["criteria"][cid]["verdict"], "INCONCLUSO")
            self.assertEqual(out["criteria"][cid]["reason"], "git_dirty")

    def test_invalid_pbo_sha_inconcluso(self):
        root = self.make_run()
        m = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        m["pbo_sha256"]["adapter"] = "not-a-sha"
        _write_json(root / "manifest.json", m)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["verdict"], "INCONCLUSO")
        self.assertEqual(out["criteria"]["C1"]["reason"], "manifest_incompleto:pbo_sha256")

    def test_global_falla_beats_inconcluso(self):
        root = self.make_run()
        (root / "with_adapter" / "c4_hold.jsonl").unlink()  # C4 -> INCONCLUSO
        _write_jsonl(root / "with_adapter" / "hello.jsonl", _hello_pair(actor_engine="none"))  # hello -> FALLA
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C4"]["verdict"], "INCONCLUSO")
        self.assertEqual(out["criteria"]["hello"]["verdict"], "FALLA")
        self.assertEqual(out["verdict"], "FALLA")
        self.assertEqual(out["exit_code"], 1)


# ---------------------------------------------------------------------------
# hello
# ---------------------------------------------------------------------------


class TestHello(_RunTestCase):
    def test_missing_hello_inconcluso(self):
        root = self.make_run()
        (root / "with_adapter" / "hello.jsonl").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["hello"]["verdict"], "INCONCLUSO")
        self.assertEqual(out["verdict"], "INCONCLUSO")

    def test_hello_none_falla(self):
        root = self.make_run()
        _write_jsonl(root / "with_adapter" / "hello.jsonl", _hello_pair(actor_engine="none"))
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["hello"]["verdict"], "FALLA")
        self.assertIn("actor_engine", out["criteria"]["hello"]["reason"])

    def test_hello_bad_scene_cap_falla(self):
        root = self.make_run()
        _write_jsonl(root / "with_adapter" / "hello.jsonl", _hello_pair(scene=0))
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["hello"]["verdict"], "FALLA")
        self.assertIn("scene_cap", out["criteria"]["hello"]["reason"])

    def test_hello_build_mismatch_inconcluso(self):
        root = self.make_run()
        _write_jsonl(root / "with_adapter" / "hello.jsonl", _hello_pair(build="retail"))
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["hello"]["verdict"], "INCONCLUSO")
        self.assertEqual(out["criteria"]["hello"]["reason"], "build_mismatch")

    def test_hello_mod_arg_missing_adapter_inconcluso(self):
        root = self.make_run()
        m = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        m["boots"]["with_adapter"]["mod_arg"] = "@CF;@DayZSandbox"
        _write_json(root / "manifest.json", m)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["hello"]["verdict"], "INCONCLUSO")


# ---------------------------------------------------------------------------
# C1: identidad y vestuario
# ---------------------------------------------------------------------------


class TestC1(_RunTestCase):
    def test_missing_c1_file_inconcluso(self):
        root = self.make_run()
        (root / "with_adapter" / "c1_apply.jsonl").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C1"]["verdict"], "INCONCLUSO")

    def test_missing_second_actor_inconcluso(self):
        root = self.make_run()
        lines = [
            json.loads(ln)
            for ln in (root / "with_adapter" / "c1_apply.jsonl").read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        _write_jsonl(root / "with_adapter" / "c1_apply.jsonl", [lines[0]])
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C1"]["verdict"], "INCONCLUSO")
        self.assertIn("act-02", out["criteria"]["C1"]["reason"])

    def test_extra_expansion_item_falla(self):
        root = self.make_run()
        lines = [
            json.loads(ln)
            for ln in (root / "with_adapter" / "c1_apply.jsonl").read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        lines[0]["read"]["actors"][0][6].append("BandageDressing")
        _write_jsonl(root / "with_adapter" / "c1_apply.jsonl", lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C1"]["verdict"], "FALLA")
        self.assertIn("vestuario", out["criteria"]["C1"]["reason"])

    def test_missing_wardrobe_item_falla(self):
        root = self.make_run()
        lines = [
            json.loads(ln)
            for ln in (root / "with_adapter" / "c1_apply.jsonl").read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        lines[1]["read"]["actors"][0][6].pop()
        _write_jsonl(root / "with_adapter" / "c1_apply.jsonl", lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C1"]["verdict"], "FALLA")
        self.assertIn("vestuario", out["criteria"]["C1"]["reason"])

    def test_wrong_survivor_class_falla(self):
        root = self.make_run()
        lines = [
            json.loads(ln)
            for ln in (root / "with_adapter" / "c1_apply.jsonl").read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        lines[0]["read"]["actors"][0][1] = "SurvivorM_Boris"
        _write_jsonl(root / "with_adapter" / "c1_apply.jsonl", lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C1"]["verdict"], "FALLA")
        self.assertIn("clase", out["criteria"]["C1"]["reason"])

    def test_actor_apply_error_falla(self):
        root = self.make_run()
        lines = [
            json.loads(ln)
            for ln in (root / "with_adapter" / "c1_apply.jsonl").read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        lines[0]["status"] = "error"
        lines[0]["reason"] = "wardrobe_failed"
        lines[0]["read"] = {}
        _write_jsonl(root / "with_adapter" / "c1_apply.jsonl", lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C1"]["verdict"], "FALLA")
        self.assertIn("wardrobe_failed", out["criteria"]["C1"]["reason"])

    def test_dead_actor_row_inconcluso(self):
        root = self.make_run()
        lines = [
            json.loads(ln)
            for ln in (root / "with_adapter" / "c1_apply.jsonl").read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        lines[0]["read"]["actors"][0] = _dead_row("act-01", 3400)
        _write_jsonl(root / "with_adapter" / "c1_apply.jsonl", lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C1"]["verdict"], "INCONCLUSO")
        self.assertIn("muerto", out["criteria"]["C1"]["reason"])


# ---------------------------------------------------------------------------
# C2: ONCE normal + marca imposible
# ---------------------------------------------------------------------------


class TestC2(_RunTestCase):
    def test_missing_once_normal_inconcluso(self):
        root = self.make_run()
        (root / "with_adapter" / "c2_once_normal.jsonl").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C2"]["verdict"], "INCONCLUSO")

    def test_missing_once_impossible_inconcluso(self):
        root = self.make_run()
        (root / "with_adapter" / "c2_once_impossible.jsonl").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C2"]["verdict"], "INCONCLUSO")

    def test_unreachable_in_once_normal_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c2_once_normal.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Unreachable en marca 0 de un ONCE normal: debe ser FALLA aunque luego llegue a marca 1.
        lines[2]["read"]["actors"][0][8] = "unreachable"
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C2"]["verdict"], "FALLA")
        self.assertIn("unreachable_en_once_normal", out["criteria"]["C2"]["reason"])

    def test_once_normal_never_arrives_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c2_once_normal.jsonl"
        lines = [
            {"kind": "meta", "lid": "act-01", "behaviour": "ONCE", "marks": [{"x": 6181.0, "z": 7635.0}]}
        ]
        for step in range(12):
            lines.append(
                _obs_line(
                    float(5000 + step * 1000),
                    _actor_row("act-01", 6176.0, 7632.0, step * 1000, mark_i=0, mark_st="moving"),
                )
            )
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C2"]["verdict"], "FALLA")
        self.assertIn("no_llega", out["criteria"]["C2"]["reason"])

    def test_once_normal_drifts_after_reaching_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c2_once_normal.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Al llegar a marca 1 se desplaza 0.8 m (> 0.5 m) a mitad de los 10 s de settle.
        lines[10]["read"]["actors"][0][2] = _mm(6185.8)
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C2"]["verdict"], "FALLA")
        self.assertIn("no_quieto", out["criteria"]["C2"]["reason"])

    def test_once_normal_gap_inconcluso(self):
        root = self.make_run()
        p = root / "with_adapter" / "c2_once_normal.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Eliminar muestra intermedia genera un hueco de 2000 ms (> 1000 ms) en el settle.
        del lines[9]
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C2"]["verdict"], "INCONCLUSO")
        self.assertIn("sin_cobertura", out["criteria"]["C2"]["reason"])

    def test_impossible_mark_never_unreachable_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c2_once_impossible.jsonl"
        lines = [
            {"kind": "meta", "lid": "act-01", "behaviour": "ONCE", "mark_i": 0, "mark": {"x": 6250.0, "z": 7700.0}}
        ]
        for step in range(8):
            lines.append(
                _obs_line(
                    float(25000 + step * 1000),
                    _actor_row("act-01", 6176.0, 7632.0, step * 1000, mark_i=0, mark_st="moving"),
                )
            )
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C2"]["verdict"], "FALLA")
        self.assertIn("marca_imposible_sin_unreachable", out["criteria"]["C2"]["reason"])

    def test_impossible_mark_short_window_inconcluso(self):
        root = self.make_run()
        p = root / "with_adapter" / "c2_once_impossible.jsonl"
        lines = [
            {"kind": "meta", "lid": "act-01", "behaviour": "ONCE", "mark_i": 0, "mark": {"x": 6250.0, "z": 7700.0}}
        ]
        for step in range(4):  # solo 3000 ms < IMPOSSIBLE_STUCK_MS (5000 ms)
            lines.append(
                _obs_line(
                    float(25000 + step * 1000),
                    _actor_row("act-01", 6176.0, 7632.0, step * 1000, mark_i=0, mark_st="moving"),
                )
            )
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C2"]["verdict"], "INCONCLUSO")
        self.assertIn("ventana_insuficiente", out["criteria"]["C2"]["reason"])

    def test_impossible_mark_gives_pasa_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c2_once_impossible.jsonl"
        lines = [
            {"kind": "meta", "lid": "act-01", "behaviour": "ONCE", "mark_i": 0, "mark": {"x": 6250.0, "z": 7700.0}}
        ]
        for step in range(12):
            lines.append(
                _obs_line(
                    float(25000 + step * 1000),
                    _actor_row("act-01", 6250.0, 7700.0, step * 1000, mark_i=0, mark_st="arrived"),
                )
            )
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C2"]["verdict"], "FALLA")
        self.assertIn("marca_imposible_dio_pasa", out["criteria"]["C2"]["reason"])


# ---------------------------------------------------------------------------
# C3: 8 gestos del catálogo + actor.reset en mitad de un gesto
# ---------------------------------------------------------------------------


class TestC3(_RunTestCase):
    def test_missing_catalog_gesture_inconcluso(self):
        root = self.make_run()
        p = root / "with_adapter" / "c3_gestures.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Quitar el octavo gesto (EmoteTauntThink)
        _write_jsonl(p, lines[:-1])
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "INCONCLUSO")
        self.assertIn("EmoteTauntThink", out["criteria"]["C3"]["reason"])

    def test_broken_state_order_fin_sin_empezar_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c3_gestures.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Quitar "playing" del primer gesto (requested -> finished)
        lines[0]["read"]["gestures"] = [
            lines[0]["read"]["gestures"][0],
            lines[0]["read"]["gestures"][2],
        ]
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "FALLA")
        self.assertIn("fin_sin_empezar", out["criteria"]["C3"]["reason"])

    def test_broken_state_order_sin_pedido_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c3_gestures.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Empezar en playing sin requested
        lines[1]["read"]["gestures"] = lines[1]["read"]["gestures"][1:]
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "FALLA")
        self.assertIn("sin_pedido", out["criteria"]["C3"]["reason"])

    def test_gesture_expired_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c3_gestures.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        lines[2]["read"]["gestures"] = [
            ["act-01", 0, "requested", 20000, None],
            ["act-01", 0, "expired", 25000, "timeout"],
        ]
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "FALLA")
        self.assertIn("agotado", out["criteria"]["C3"]["reason"])

    def test_gesture_without_finished_inconcluso(self):
        root = self.make_run()
        p = root / "with_adapter" / "c3_gestures.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        lines[0]["read"]["gestures"] = lines[0]["read"]["gestures"][:2]
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "INCONCLUSO")
        self.assertIn("sin_fin", out["criteria"]["C3"]["reason"])

    def test_emote_cb_after_reset_same_actor_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "emote_cb.jsonl"
        events = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # EmoteCB nuevo del mismo actor_id ("10:999") 400 ms después del actor.reset (60100.0)
        events.append(
            {
                "t_ms": 60500.0,
                "ev": "bound",
                "actor_id": "10:999",
                "cb_inst_id": 10,
                "gesture_id": EMOTE_IDS["EmoteClap"],
                "cmd_id": 1,
            }
        )
        _write_jsonl(p, events)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "FALLA")
        self.assertIn("emote_cb_nuevo_tras_reset", out["criteria"]["C3"]["reason"])

    def test_emote_cb_after_reset_other_entity_still_passes(self):
        root = self.make_run()
        p = root / "with_adapter" / "emote_cb.jsonl"
        events = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Un EmoteCB posterior de OTRA entidad (p. ej. el director humano) no debe romper C3.
        events.append(
            {
                "t_ms": 61000.0,
                "ev": "bound",
                "actor_id": "99:1",
                "cb_inst_id": 10,
                "gesture_id": EMOTE_IDS["EmoteNod"],
                "cmd_id": 1,
            }
        )
        _write_jsonl(p, events)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "PASA")

    def test_reset_non_empty_photo_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c3_reset.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["reset_op"]["read"] = {
            "actors": [_actor_row("act-01", 6176.0, 7632.0, 60100)],
            "gestures": [],
        }
        _write_json(p, data)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "FALLA")
        self.assertIn("foto_reset_no_vacia", out["criteria"]["C3"]["reason"])

    def test_reset_anchor_equals_director_uid_inconcluso(self):
        root = self.make_run()
        p = root / "with_adapter" / "c3_reset.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        # Usar el UID del jugador humano como ancla de identidad del actor no es válido.
        data["actor_id"] = "76561198000000001"
        _write_json(p, data)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "INCONCLUSO")
        self.assertIn("ancla_identidad_actor_invalida", out["criteria"]["C3"]["reason"])

    def test_reset_empty_emote_cb_observer_inconcluso(self):
        root = self.make_run()
        _write_jsonl(root / "with_adapter" / "emote_cb.jsonl", [])
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "INCONCLUSO")
        self.assertIn("observador_emote_cb_sin_actividad", out["criteria"]["C3"]["reason"])

    def test_reset_short_post_window_inconcluso(self):
        root = self.make_run()
        p = root / "with_adapter" / "c3_reset.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["observe_window"]["end_t_ms"] = 62000.0  # solo 1900 ms < 5000 ms
        _write_json(p, data)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "INCONCLUSO")
        self.assertIn("ventana_post_reset_insuficiente", out["criteria"]["C3"]["reason"])

    def test_reset_after_gesture_already_finished_inconcluso(self):
        root = self.make_run()
        p = root / "with_adapter" / "c3_reset.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["pre_reset_observe"]["read"]["gestures"].append(["act-01", 0, "finished", 59990, None])
        _write_json(p, data)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "INCONCLUSO")
        self.assertIn("reset_no_en_mitad_de_gesto", out["criteria"]["C3"]["reason"])

    def test_missing_c3_reset_inconcluso(self):
        root = self.make_run()
        (root / "with_adapter" / "c3_reset.json").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C3"]["verdict"], "INCONCLUSO")


# ---------------------------------------------------------------------------
# C4: HOLD quieto 10 s + ROAM 10 min dentro del radio
# ---------------------------------------------------------------------------


class TestC4(_RunTestCase):
    def test_missing_hold_inconcluso(self):
        root = self.make_run()
        (root / "with_adapter" / "c4_hold.jsonl").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C4"]["verdict"], "INCONCLUSO")

    def test_missing_roam_inconcluso(self):
        root = self.make_run()
        (root / "with_adapter" / "c4_roam.jsonl").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C4"]["verdict"], "INCONCLUSO")

    def test_hold_drift_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c4_hold.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Deriva de 0.6 m (>= HOLD_QUIET_TOL_M = 0.5 m) a los 5 s
        lines[6]["read"]["actors"][0][2] = _mm(6189.6)
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C4"]["verdict"], "FALLA")
        self.assertIn("se_mueve", out["criteria"]["C4"]["reason"])

    def test_hold_short_window_inconcluso(self):
        root = self.make_run()
        p = root / "with_adapter" / "c4_hold.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # Solo 7 s (< 10 s)
        _write_jsonl(p, lines[:8])
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C4"]["verdict"], "INCONCLUSO")
        self.assertIn("sin_cobertura", out["criteria"]["C4"]["reason"])

    def test_roam_outside_radius_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c4_roam.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        # En el segundo 120 sale a 15.2 m (> 15.0 m) de p0=(6176.0, 7632.0)
        lines[121]["read"]["actors"][0][2] = _mm(6176.0 + 15.2)
        lines[121]["read"]["actors"][0][4] = _mm(7632.0)
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C4"]["verdict"], "FALLA")
        self.assertIn("fuera_radio", out["criteria"]["C4"]["reason"])

    def test_roam_frozen_actor_falla(self):
        root = self.make_run()
        p = root / "with_adapter" / "c4_roam.jsonl"
        lines: list[dict[str, Any]] = [
            {
                "kind": "meta",
                "lid": "act-01",
                "behaviour": "ROAM",
                "p0": {"x": 6176.0, "z": 7632.0},
                "radius_m": 15.0,
            }
        ]
        for sec in range(0, 601):
            t_ms = sec * 1000
            lines.append(_obs_line(float(100000 + t_ms), _actor_row("act-01", 6176.0, 7632.0, t_ms)))
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C4"]["verdict"], "FALLA")
        self.assertIn("quieto", out["criteria"]["C4"]["reason"])

    def test_roam_short_duration_inconcluso(self):
        root = self.make_run()
        _write_jsonl(root / "with_adapter" / "c4_roam.jsonl", _roam_samples_10min(duration_s=120))
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C4"]["verdict"], "INCONCLUSO")
        self.assertIn("sin_cobertura", out["criteria"]["C4"]["reason"])

    def test_roam_inflated_radius_inconcluso(self):
        root = self.make_run()
        p = root / "with_adapter" / "c4_roam.jsonl"
        lines = [json.loads(ln) for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
        lines[0]["radius_m"] = 50.0
        _write_jsonl(p, lines)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C4"]["verdict"], "INCONCLUSO")
        self.assertIn("radio_roam_distinto_escena", out["criteria"]["C4"]["reason"])


# ---------------------------------------------------------------------------
# C5: segundo arranque sin adaptador
# ---------------------------------------------------------------------------


class TestC5(_RunTestCase):
    def test_missing_c5_hello_inconcluso(self):
        root = self.make_run()
        (root / "without_adapter" / "hello.jsonl").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C5"]["verdict"], "INCONCLUSO")

    def test_missing_c5_apply_inconcluso(self):
        root = self.make_run()
        (root / "without_adapter" / "c5_apply.json").unlink()
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C5"]["verdict"], "INCONCLUSO")

    def test_c5_hello_expansion_falla(self):
        root = self.make_run()
        _write_jsonl(
            root / "without_adapter" / "hello.jsonl",
            _hello_pair(
                req_id=0,
                inst="4" * 32,
                epoch="5" * 32,
                session="6" * 16,
                actor_engine="expansion",
                t_ms=1201000.0,
            ),
        )
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C5"]["verdict"], "FALLA")
        self.assertIn("c5_actor_engine_distinto_de_none", out["criteria"]["C5"]["reason"])

    def test_c5_apply_accepted_200_falla(self):
        root = self.make_run()
        p = root / "without_adapter" / "c5_apply.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["http_status"] = 200
        data["body"] = {"ok": True, "op_id": "op-1"}
        _write_json(p, data)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C5"]["verdict"], "FALLA")
        self.assertIn("c5_rechazo_invalido", out["criteria"]["C5"]["reason"])

    def test_c5_order_delivered_despite_rejection_falla(self):
        root = self.make_run()
        p = root / "without_adapter" / "c5_apply.json"
        data = json.loads(p.read_text(encoding="utf-8"))
        data["delivered_orders"] = [{"op_id": "op-1", "verb": "scene.apply"}]
        _write_json(p, data)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C5"]["verdict"], "FALLA")
        self.assertIn("c5_orden_entregada_sin_adaptador", out["criteria"]["C5"]["reason"])

    def test_c5_adapter_still_in_mod_arg_inconcluso(self):
        root = self.make_run()
        m = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        m["boots"]["without_adapter"]["mod_arg"] = "@CF;@DayZSandbox;@DayZSandbox_Expansion"
        _write_json(root / "manifest.json", m)
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C5"]["verdict"], "INCONCLUSO")
        self.assertIn("adaptador_presente_en_mod_c5", out["criteria"]["C5"]["reason"])

    def test_c5_same_boot_epoch_as_boot1_inconcluso(self):
        root = self.make_run()
        _write_jsonl(
            root / "without_adapter" / "hello.jsonl",
            _hello_pair(
                req_id=0,
                inst="4" * 32,
                epoch="2" * 32,  # mismo epoch que boot 1
                session="6" * 16,
                actor_engine="none",
                t_ms=1201000.0,
            ),
        )
        out = f3_eval.evaluate(root)
        self.assertEqual(out["criteria"]["C5"]["verdict"], "INCONCLUSO")
        self.assertIn("c5_mismo_arranque", out["criteria"]["C5"]["reason"])


if __name__ == "__main__":
    unittest.main()
