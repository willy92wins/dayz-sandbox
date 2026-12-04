"""fix3: spawn scope>=2, fake page_size=8, literales sonda/fixture."""

from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path
import fake_ext_perf
import s_perf_run
import wire
from fake_peer import JobMgr

QA_DIR = Path(__file__).resolve().parents[1]
FIXTURE_PATH = QA_DIR / "fixtures" / "s_perf_modset.json"
PERF_C = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Perf.c"
SCOPE0 = "ZmbM_CitizenASkinny_Base"
BLUE = "ZmbM_CitizenASkinny_Blue"


class _Peer:
    def __init__(self):
        self.frame = 1
        self._ms = 1000.0
        self.lease_valid = lambda: True

    def local_ms(self):
        return self._ms


def _ext():
    peer = _Peer()
    jobs = JobMgr(peer)
    ext = fake_ext_perf.PerfFakeExt()
    ext.init(peer, jobs)
    return ext, peer, jobs


def _op(op_id="op1"):
    return {"op_id": op_id, "verb": "perf_step_apply", "qa_fault": ""}


class Fix3FakeSpawnTests(unittest.TestCase):
    def test_fake_rejects_scope0_infected_spawn(self):
        ext, _peer, _jobs = _ext()
        ext.preflight_done = True
        ext.infected_spawn_class = SCOPE0
        st, reason, _pl = ext._op_step_apply(
            _op(),
            {"step_id": "fixture"},
            {
                "objects_n": 20,
                "infected_n": 10,
                "animals_n": 3,
                "actors_n": 2,
                "wardrobe_per_actor_n": 5,
            },
            "",
        )
        self.assertEqual(st, "rejected")
        self.assertEqual(reason, "spawn_failed:infected:0")

    def test_fake_spawns_blue(self):
        ext, _peer, _jobs = _ext()
        ext.preflight_done = True
        self.assertEqual(ext.infected_spawn_class, BLUE)
        st, reason, _pl = ext._op_step_apply(
            _op(),
            {"step_id": "fixture"},
            {
                "objects_n": 20,
                "infected_n": 10,
                "animals_n": 3,
                "actors_n": 2,
                "wardrobe_per_actor_n": 5,
            },
            "",
        )
        self.assertEqual((st, reason), ("done", ""))
        self.assertEqual(ext._scene_counts()["infected_alive_n"], 10)


class Fix3PreflightScopeTests(unittest.TestCase):
    def test_preflight_missing_class_scope0(self):
        ext, _peer, _jobs = _ext()
        st, reason, _pl = ext._op_preflight(
            {"op_id": "pf", "verb": "perf_preflight", "qa_fault": ""},
            {
                "expected_world": ext.world,
                "expected_modset_sig": ext.modset_sig,
                "required_classes_csv": SCOPE0,
            },
            {"center_x_m": 7500.0, "center_z_m": 7500.0, "clear_radius_m": 65.0},
            "",
        )
        self.assertEqual(st, "rejected")
        self.assertEqual(reason, "missing_class:" + SCOPE0)

    def test_preflight_eai_skips_scope(self):
        ext, _peer, _jobs = _ext()
        st, reason, _pl = ext._op_preflight(
            {"op_id": "pf", "verb": "perf_preflight", "qa_fault": ""},
            {
                "expected_world": ext.world,
                "expected_modset_sig": ext.modset_sig,
                "required_classes_csv": "eAI_SurvivorM_Mirek,eAI_SurvivorF_Eva",
            },
            {"center_x_m": 7500.0, "center_z_m": 7500.0, "clear_radius_m": 65.0},
            "",
        )
        self.assertEqual((st, reason), ("done", ""))

    def test_preflight_blue_ok(self):
        ext, _peer, _jobs = _ext()
        csv = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))["required_classes_csv"]
        st, reason, _pl = ext._op_preflight(
            {"op_id": "pf", "verb": "perf_preflight", "qa_fault": ""},
            {
                "expected_world": ext.world,
                "expected_modset_sig": ext.modset_sig,
                "required_classes_csv": csv,
            },
            {"center_x_m": 7500.0, "center_z_m": 7500.0, "clear_radius_m": 65.0},
            "",
        )
        self.assertEqual((st, reason), ("done", ""))


class Fix3PageSizeTests(unittest.TestCase):
    def test_job_page_size_is_8(self):
        self.assertEqual(fake_ext_perf.JOB_PAGE_SIZE, 8)
        src = PERF_C.read_text(encoding="utf-8")
        m = re.search(
            r'StartJob\(this, op\.op_id, "perf_sampler", m_WindowNcol, m_NoScol, (\d+),',
            src,
        )
        self.assertIsNotNone(m)
        self.assertEqual(int(m.group(1)), 8)

    def test_window_start_records_page_size_8(self):
        ext, _peer, jobs = _ext()
        ext.preflight_done = True
        st, reason, _pl = ext._op_window_start(
            {"op_id": "win1", "verb": "perf_window_start", "qa_fault": ""},
            {"step_id": "base"},
            {"warmup_ms": 30000.0, "duration_ms": 60000.0, "sample_step_ms": 1000.0},
            "",
        )
        self.assertEqual((st, reason), ("done", ""))
        self.assertEqual(jobs.jobs_by_id["win1"]["page_size"], 8)

    def test_page_of_8_fits_wire_cap(self):
        ncol = list(fake_ext_perf.WINDOW_NCOL)
        rows = []
        for i in range(8):
            row = {k: float(i) + 0.123456789 for k in ncol}
            row["seq_n"] = float(i)
            rows.append(row)
        payload = wire.pack_payload(
            scalars_str={"job": "j", "state": "running", "reason": "", "resource": "perf_sampler"},
            scalars_num={
                "page_n": 0,
                "pages_n": 8,
                "rows_total_n": 61,
                "start_tick_ms": 1000.0,
                "end_tick_ms": 0.0,
                "onjobend_tick_ms": 0.0,
                "released_tick_ms": 0.0,
                "elapsed_dtsum_ms": 0.0,
            },
            num_cols=ncol,
            str_cols=[],
            row_dicts=rows,
        )
        result = {"op_id": "x", "status": "done", "reason": "", "read": payload}
        n = len(wire.result_wire_bytes(result))
        self.assertLessEqual(n, wire.WIRE_CAP, n)

    def test_page_of_20_long_floats_exceeds_or_tight(self):
        ncol = list(fake_ext_perf.WINDOW_NCOL)
        rows = []
        for i in range(20):
            row = {k: 12345.123456789 + i for k in ncol}
            row["seq_n"] = float(i)
            rows.append(row)
        payload = wire.pack_payload(
            scalars_str={"job": "j", "state": "running", "reason": "", "resource": "perf_sampler"},
            scalars_num={
                "page_n": 0,
                "pages_n": 4,
                "rows_total_n": 61,
                "start_tick_ms": 1000.0,
                "end_tick_ms": 0.0,
                "onjobend_tick_ms": 0.0,
                "released_tick_ms": 0.0,
                "elapsed_dtsum_ms": 0.0,
            },
            num_cols=ncol,
            str_cols=[],
            row_dicts=rows,
        )
        result = {"op_id": "x", "status": "done", "reason": "", "read": payload}
        n20 = len(wire.result_wire_bytes(result))
        self.assertGreater(n20, 2000)

    def test_runner_csv_matches_fixture(self):
        data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(s_perf_run.DEFAULT_CLASSES_CSV, data["required_classes_csv"])
        self.assertEqual(data["required_classes"]["infected"], BLUE)
        self.assertIn(BLUE, data["required_classes_csv"])
        self.assertNotIn(SCOPE0, data["required_classes_csv"])


class Fix3StaticLiteralTests(unittest.TestCase):
    def test_probe_spawn_matches_fixture_infected(self):
        data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        want = data["required_classes"]["infected"]
        src = PERF_C.read_text(encoding="utf-8")
        m = re.search(r'SpawnRoot\("([^"]+)"[^,]*,[^,]*,[^,]*,[^,]*, FLAGS_AI, 2, 3,', src)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), want)
        self.assertEqual(want, BLUE)
        self.assertIn('IsKindOf("ZmbM_CitizenASkinny_Base")', src)

    def test_do_preflight_checks_scope(self):
        src = PERF_C.read_text(encoding="utf-8")
        body_m = re.search(r"void\s+DoPreflight\s*\(", src)
        self.assertIsNotNone(body_m)
        nxt = src.find("void DoStepApply", body_m.start())
        body = src[body_m.start() : nxt]
        self.assertIn("ConfigGetInt", body)
        self.assertIn("missing_class:", body)
        self.assertIn("eAI_", body)


class Fix3VanillaScopeOnPDriveTests(unittest.TestCase):
    def test_fixture_vanilla_classes_scope_ge_2(self):
        dz = Path("P:/DZ")
        if not dz.is_dir():
            self.skipTest("P:\\DZ no montado")
        data = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        rc = data["required_classes"]
        want = [rc["object"], rc["infected"], rc["animal"]] + list(rc["wardrobe"])
        tok = re.compile(
            r"class\s+(\w+)\s*(?::\s*(\w+))?\s*\{|\{|\}|\bscope\s*=\s*(\d+)\s*;"
        )
        cls = {}
        for root, _dirs, fs in os.walk(str(dz)):
            if "config.cpp" not in fs:
                continue
            p = os.path.join(root, "config.cpp")
            try:
                text = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if "CfgVehicles" not in text:
                continue
            stack = []
            for m in tok.finditer(text):
                s = m.group(0)
                if m.group(1):
                    stack.append(m.group(1))
                    if len(stack) == 2 and stack[0] == "CfgVehicles":
                        cls.setdefault(m.group(1), {"parent": m.group(2), "scope": None})
                elif s == "{":
                    stack.append(None)
                elif s == "}":
                    if stack:
                        stack.pop()
                else:
                    if (
                        len(stack) == 2
                        and stack[0] == "CfgVehicles"
                        and stack[1] in cls
                        and cls[stack[1]]["scope"] is None
                    ):
                        cls[stack[1]]["scope"] = int(m.group(3))

        def sc(n, seen=0):
            c = cls.get(n)
            if not c:
                return None
            if c["scope"] is not None:
                return c["scope"]
            if c["parent"] and seen < 30:
                return sc(c["parent"], seen + 1)
            return None

        self.assertEqual(sc(SCOPE0), 0)
        for w in want:
            val = sc(w)
            self.assertIsNotNone(val, w)
            self.assertGreaterEqual(val, 2, w)


if __name__ == "__main__":
    unittest.main()
