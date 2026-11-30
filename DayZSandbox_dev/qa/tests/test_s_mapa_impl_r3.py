"""Pruebas de implementacion S-mapa ronda 3: clasificacion a 1,0 y paridad fake/sonda."""

from __future__ import annotations

import json
import math
import re
import struct
import tempfile
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = QA_DIR.parents[1]
import sys

if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import fake_ext_map
import s_mapa_eval
import wire

MAP_C = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Map.c"
PROBE_C = QA_DIR / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_Probe.c"
OLD_PROBE = QA_DIR / "tests" / "fixtures" / "DSBX_QA_X_Map.c.279597c"
SEA_CLASS_M = 1.0


def _strip_c_comments(txt: str) -> str:
    txt = re.sub(r"/\*.*?\*/", "", txt, flags=re.S)
    out = []
    for line in txt.splitlines(True):
        if "//" in line:
            line = line[: line.index("//")] + ("\n" if line.endswith("\n") else "")
        out.append(line)
    return "".join(out)


def _method_body(code: str, name: str) -> str:
    m = re.search(r"\bvoid\s+" + re.escape(name) + r"\s*\([^)]*\)\s*\{", code)
    if not m:
        return ""
    i = m.end()
    depth = 1
    while i < len(code) and depth:
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
        i += 1
    return code[m.end() : i - 1]


def _typed_method_body(code: str, name: str) -> str:
    m = re.search(
        r"\b(?:void|bool|int|float|string)\s+" + re.escape(name) + r"\s*\([^)]*\)\s*\{",
        code,
    )
    if not m:
        return ""
    return _brace_block(code, m.end() - 1)


def _brace_block(code: str, open_idx: int) -> str:
    i = open_idx + 1
    depth = 1
    while i < len(code) and depth:
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
        i += 1
    return code[open_idx + 1 : i - 1]


def _ext_terminal_problems(probe_code: str) -> list[str]:
    """Cierre terminal de la continuacion: FinishJob unico y aborto consume indice."""
    p = _strip_c_comments(probe_code)
    problems: list[str] = []
    finish = _typed_method_body(p, "FinishExtJob")
    if not finish or finish.count("FinishJob(") != 1:
        problems.append("finish_ext_job_calls_finishjob_once")
    abort = _typed_method_body(p, "AbortExtJob")
    if re.search(
        r"if\s*\(\s*!m_JobActive\s*\|\|\s*!m_JobExtOwned\s*\)\s*\{\s*return\s*;\s*\}",
        abort,
    ) is None:
        problems.append("abort_ext_guard_missing")
    branch_m = re.search(r"if\s*\(\s*!op\s*\)\s*\{", abort)
    if branch_m is None:
        problems.append("abort_noop_branch_missing")
    else:
        branch = _brace_block(abort, branch_m.end() - 1)
        if re.search(r"m_OpIndex\s*=\s*m_OpIndex\s*\+\s*1", branch) is None:
            problems.append("abort_noop_consumes_index")
    return sorted(problems)


def _continuation_problems(map_code: str, probe_code: str) -> list[str]:
    """Invariantes de la continuacion con propietario (fix1b T2/T3/T4)."""
    m = _strip_c_comments(map_code)
    p = _strip_c_comments(probe_code)
    problems: list[str] = []

    place = _method_body(m, "DoPlaceGround")
    if "m_PostPending = true;" not in place:
        problems.append("defer_missing")
    if "m_PostOp = op;" not in place:
        problems.append("defer_op_not_stored")
    if "m_Probe.BeginExtJob(op, args, res.recv_ms, res.frame_recv);" not in place:
        problems.append("defer_without_owner")
    if "m_Probe.m_JobActive = true;" in place:
        problems.append("defer_sets_bare_flag")

    on_tick = _method_body(m, "OnTick")
    if "m_Probe.FinishExtJob(res);" not in on_tick:
        problems.append("finish_missing")
    if "m_Probe.AbortExtJob(" not in on_tick:
        problems.append("terminal_missing")
    if "if (!m_PostOp || !m_PostRes)" not in on_tick:
        problems.append("pending_state_guard_missing")
    if "m_Probe.KeepExtJob();" not in on_tick:
        problems.append("defer_wait_missing")
    if "while (pi < postObjs.Count())" not in on_tick or "postObjs.Get(pi) == m_PostOwnObj" not in on_tick:
        problems.append("own_pointer_probe_missing")
    if "DSBX_QA_DEL_WAIT_K" not in on_tick:
        problems.append("bounded_wait_missing")
    if 'PutNum(res.read, "diag_del_wait_n"' not in on_tick:
        problems.append("diag_wait_missing")
    if 'PutStr(res.read, "diag_del_trace_s"' not in on_tick:
        problems.append("diag_trace_missing")
    if "res.done_ms = m_Probe.NowMs();" not in on_tick:
        problems.append("done_ms_clock")
    if "g_Game.GetTime()" in on_tick:
        problems.append("done_ms_gettime")

    if "ext.OnStartOp(op, args, resExt);" not in p:
        problems.append("ext_dispatch_missing")
    else:
        at = p.index("ext.OnStartOp(op, args, resExt);")
        after = p[at : at + 260]
        if "if (m_JobActive)" not in after or "return;" not in after:
            problems.append("parent_dispatcher_restored")

    begin = _method_body(p, "BeginExtJob")
    if "m_JobOp = op;" not in begin:
        problems.append("owner_not_stored")
    if "FinishExtJob(" not in p or "AbortExtJob(" not in p:
        problems.append("ext_finish_missing")
    if "void KeepExtJob()" not in p or "m_JobExtWait = true;" not in _method_body(p, "KeepExtJob"):
        problems.append("ext_keep_missing")
    tick_body = _method_body(p, "Tick")
    if "if (m_JobExtOwned)" not in tick_body:
        problems.append("ext_owned_not_separated")
    if "if (m_JobExtWait)" not in tick_body:
        problems.append("ext_wait_ignored")
    return sorted(set(problems))


def _extract_seab_body(code: str) -> str:
    m = re.search(r"float\s+SeaB\s*\(\s*float\s+y\s*\)\s*\{", code)
    if not m:
        raise AssertionError("no esta SeaB")
    i = m.end()
    depth = 1
    while i < len(code) and depth:
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
        i += 1
    return code[m.end() : i - 1]


def _seab_from_probe(y: float) -> float:
    body = _extract_seab_body(_strip_c_comments(MAP_C.read_text(encoding="utf-8")))
    if re.search(r"y\s*<=\s*DSBX_QA_SEA_CLASS_M", body) is None:
        raise AssertionError("SeaB no clasifica con la constante")
    if "SurfaceIsSea" in body or "SurfaceGetSeaLevel" in body or "seaLevel" in body:
        raise AssertionError("SeaB usa marea o SurfaceIsSea")
    const_m = re.search(
        r"static\s+const\s+float\s+DSBX_QA_SEA_CLASS_M\s*=\s*([0-9.]+)\s*;",
        _strip_c_comments(MAP_C.read_text(encoding="utf-8")),
    )
    if const_m is None or const_m.group(1) != "1.0":
        raise AssertionError("DSBX_QA_SEA_CLASS_M no es 1.0")
    return 1.0 if float(y) <= SEA_CLASS_M else 0.0


def _nextafter32(x: float, toward: float) -> float:
    packed = struct.pack("<f", float(x))
    bits = struct.unpack("<I", packed)[0]
    if toward > x:
        bits += 1
    else:
        bits -= 1
    return float(struct.unpack("<f", struct.pack("<I", bits))[0])


def _found_prom_via_locate(yland: float, tide: float) -> tuple[float, float]:
    ext = fake_ext_map.MapFakeExt()
    ext._tide_m = lambda: float(tide)
    xmin, zmin, xmax, zmax = 0.0, 0.0, 56.25, 56.25
    samples = []
    for r in range(16):
        for c in range(16):
            if c == 8:
                if r < 8:
                    samples.append([yland, 0.0])
                else:
                    samples.append([0.2, 1.0])
            else:
                samples.append([yland if r < 8 else 0.2, 0.0 if r < 8 else 1.0])
    ext._patches = [((xmin, zmin, xmax, zmax), samples)]
    args = wire.pack_payload(
        scalars_str={"point_id": "C1", "feature_kind": "coast_ns", "mode_id": "calibrate"},
        scalars_num={"x_min_m": xmin, "z_min_m": zmin, "x_max_m": xmax, "z_max_m": zmax},
    )
    status, _reason, payload = ext._locate(wire.unpack_payload(args))
    u = wire.unpack_payload(payload)
    return float(u["num"].get("srv_feature_found_b") or 0.0), float(u["num"].get("prominence_m") or 0.0)


class SMapaImplR3Tests(unittest.TestCase):
    def test_a_parse_seab_and_call_sites(self) -> None:
        code = _strip_c_comments(MAP_C.read_text(encoding="utf-8"))
        body = _extract_seab_body(code)
        self.assertRegex(body, r"y\s*<=\s*DSBX_QA_SEA_CLASS_M")
        const_m = re.search(r"static\s+const\s+float\s+DSBX_QA_SEA_CLASS_M\s*=\s*([0-9.]+)\s*;", code)
        self.assertIsNotNone(const_m)
        self.assertEqual(const_m.group(1), "1.0")
        self.assertNotIn("SurfaceIsSea", body)
        self.assertNotIn("SurfaceGetSeaLevel", body)
        self.assertEqual(code.count("SeaB("), 3)
        self.assertIn("float sb = SeaB(y);", code)
        self.assertIn("sb = SeaB(y);", code)
        self.assertNotIn("return y <= seaLevel;", code)
        self.assertNotIn("SurfaceIsSea", code)
        self.assertNotRegex(code, r"prom\s*=\s*[^\n]*seaLevel")
        self.assertIn("prom = yland - DSBX_QA_SEA_CLASS_M;", code)
        self.assertIn("PutNum(res.read, \"sea_level_m\", seaLevel)", code)
        self.assertIn("g_Game.SurfaceGetSeaLevel()", code)
        from tests.test_s_mapa_offline import _probe_c_problems

        self.assertEqual(_probe_c_problems(MAP_C.read_text(encoding="utf-8")), [])

    def test_b_parity_edges(self) -> None:
        above = _nextafter32(1.0, 2.0)
        below = _nextafter32(1.0, 0.0)
        cases = [
            1.0,
            above,
            below,
            0.85,
            -2.0,
            1.05,
            1.15,
        ]
        for y in cases:
            fake = fake_ext_map.MapFakeExt()._sea_b(y)
            self.assertEqual(_seab_from_probe(y), fake, y)
        nan_fake = fake_ext_map.MapFakeExt()._sea_b(float("nan"))
        self.assertEqual(nan_fake, 0.0)
        yland = 1.05
        f05, p05 = _found_prom_via_locate(yland, 0.5)
        f10, p10 = _found_prom_via_locate(yland, 1.0)
        self.assertEqual(f05, f10)
        self.assertAlmostEqual(p05, p10)
        self.assertAlmostEqual(p05, yland - 1.0)
        self.assertEqual(f05, 0.0)
        yland2 = 1.25
        f05b, p05b = _found_prom_via_locate(yland2, 0.5)
        f10b, p10b = _found_prom_via_locate(yland2, 1.0)
        self.assertEqual(f05b, f10b)
        self.assertEqual(f05b, 1.0)
        self.assertAlmostEqual(p05b, p10b)
        self.assertAlmostEqual(p05b, 0.25)

    def test_c_e9_legacy_fake_fails_oracle(self) -> None:
        self.assertTrue(OLD_PROBE.is_file())
        old = OLD_PROBE.read_text(encoding="utf-8")
        new = MAP_C.read_text(encoding="utf-8")
        self.assertIn("SurfaceIsSea", old)
        self.assertNotIn("SurfaceIsSea", _strip_c_comments(new))
        from tests.test_s_mapa_offline import _probe_c_problems

        self.assertIn("forbidden_token:SurfaceIsSea", _probe_c_problems(old))
        self.assertEqual(_probe_c_problems(new), [])
        fx = s_mapa_eval._load_frozen_fixture()
        self.assertEqual(float(fx["sea_level_m"]), 1.0)

        import f03_common
        from tests.test_s_mapa_offline import APPROVED_PROBE_COMMIT, _build_synthetic_part

        head = APPROVED_PROBE_COMMIT
        stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "e9"
            _build_synthetic_part(
                pdir,
                git_head=head,
                probe_stamp=stamp,
                custom_fixture=fx,
            )
            ext = fake_ext_map.MapFakeExt(legacy_sea=True)
            ext._tide_m = lambda: 0.5
            bridge = pdir / "samples" / "bridge.jsonl"
            lines_out = []
            mutated = False
            for line in bridge.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        nrows = int(packed.get("rows") or 0)
                        for ri in range(nrows):
                            y = float(ncell[ri * nc + yi])
                            new_sb = ext._sea_b(y)
                            old_sb = float(ncell[ri * nc + si])
                            if new_sb != old_sb:
                                mutated = True
                            ncell[ri * nc + si] = new_sb
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                lines_out.append(json.dumps(row, separators=(",", ":")))
            bridge.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
            self.assertTrue(mutated, "legacy_sea no cambio ningun sea_b")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertIn("invalid_sea_classification", v.get("reasons") or [])

    def test_c2_e9_surface_is_sea_y_gt_1(self) -> None:
        fx = s_mapa_eval._load_frozen_fixture()
        import f03_common
        from tests.test_s_mapa_offline import APPROVED_PROBE_COMMIT, _build_synthetic_part

        head = APPROVED_PROBE_COMMIT
        stamp = f03_common.compute_probe_stamp_at_commit(head, repo_root=REPO_ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            pdir = Path(tmp) / "e9sis"
            _build_synthetic_part(
                pdir,
                git_head=head,
                probe_stamp=stamp,
                custom_fixture=fx,
            )
            ext = fake_ext_map.MapFakeExt(legacy_sea=True)
            ext._surface_is_sea = lambda y: True
            bridge = pdir / "samples" / "bridge.jsonl"
            lines_out = []
            mutated = False
            for line in bridge.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                res = row.get("result") or {}
                packed = res.get("read") if isinstance(res, dict) else None
                if packed and row.get("ev") == "result" and isinstance(packed, dict):
                    ncol = list(packed.get("ncol") or [])
                    if "y_m" in ncol and "sea_b" in ncol:
                        yi = ncol.index("y_m")
                        si = ncol.index("sea_b")
                        ncell = packed.get("ncell") or []
                        nc = len(ncol)
                        nrows = int(packed.get("rows") or 0)
                        for ri in range(nrows):
                            y = float(ncell[ri * nc + yi])
                            if y > 1.0:
                                ncell[ri * nc + si] = ext._sea_b(y)
                                mutated = True
                        packed["ncell"] = ncell
                        row["result"]["read"] = packed
                lines_out.append(json.dumps(row, separators=(",", ":")))
            bridge.write_text("\n".join(lines_out) + "\n", encoding="utf-8")
            self.assertTrue(mutated, "no hubo celda con y>1.0")
            v = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
            self.assertEqual(int(v.get("exit_code") or 0), 2, v)
            self.assertIn("invalid_sea_classification", v.get("reasons") or [])

    def test_f_post_census_is_deferred_to_next_frame(self) -> None:
        """El censo posterior ocurre en OnTick, con la op/res guardadas."""
        code = _strip_c_comments(MAP_C.read_text(encoding="utf-8"))
        self.assertNotIn("m_Probe.m_Frame + 1", code)
        on_tick = _method_body(code, "OnTick")
        self.assertIn("m_PostPending", on_tick)
        self.assertIn("GetObjectsAtPosition", on_tick)
        self.assertIn("m_Probe.FinishExtJob(res);", on_tick)
        self.assertIn("m_Probe.AbortExtJob(", on_tick)
        self.assertIn("res.done_ms = m_Probe.NowMs();", on_tick)
        self.assertNotIn("g_Game.GetTime()", on_tick)
        self.assertIn("m_Probe.KeepExtJob();", on_tick)
        self.assertIn("m_PostOwnObj", on_tick)
        self.assertIn("DSBX_QA_DEL_WAIT_K", on_tick)
        self.assertIn('PutNum(res.read, "diag_del_wait_n", m_PostWaitN);', on_tick)
        self.assertIn('PutStr(res.read, "diag_del_trace_s", m_PostTrace);', on_tick)
        place = _method_body(code, "DoPlaceGround")
        self.assertIn("m_PostCensusPos = censusPos;", place)
        self.assertIn("m_PostOp = op;", place)
        self.assertIn("m_PostOwnObj = ownDeleted;", place)
        self.assertIn("m_Probe.BeginExtJob(op, args, res.recv_ms, res.frame_recv);", place)
        guard_at = place.index("if (delFrame > 0)")
        post_at = place.index("GetObjectsAtPosition(censusPos, 2.0, postObjs")
        self.assertLess(guard_at, post_at)
        self.assertIn("m_PostPending = true;", place[guard_at:post_at])
        self.assertIn("return;", place[guard_at:post_at])

    def test_f1_continuation_owner_and_clock_mutations_go_red(self) -> None:
        """T4: quitar FinishJob / restaurar el dispatcher / usar GetTime = ROJO."""
        map_src = MAP_C.read_text(encoding="utf-8")
        probe_src = PROBE_C.read_text(encoding="utf-8")
        self.assertEqual(_continuation_problems(map_src, probe_src), [])

        no_finish = map_src.replace("m_Probe.FinishExtJob(res);", "")
        self.assertIn("finish_missing", _continuation_problems(no_finish, probe_src))

        no_owner = map_src.replace(
            "m_Probe.BeginExtJob(op, args, res.recv_ms, res.frame_recv);",
            "m_Probe.m_JobActive = true;",
        )
        self.assertIn("defer_without_owner", _continuation_problems(no_owner, probe_src))

        get_time = map_src.replace(
            "res.done_ms = m_Probe.NowMs();", "res.done_ms = g_Game.GetTime();"
        )
        probs = _continuation_problems(get_time, probe_src)
        self.assertIn("done_ms_clock", probs)
        self.assertIn("done_ms_gettime", probs)

        no_keep = map_src.replace("m_Probe.KeepExtJob();", "")
        self.assertIn("defer_wait_missing", _continuation_problems(no_keep, probe_src))

        no_diag = map_src.replace(
            'PutNum(res.read, "diag_del_wait_n", m_PostWaitN);', ""
        ).replace('PutStr(res.read, "diag_del_trace_s", m_PostTrace);', "")
        diag_probs = _continuation_problems(no_diag, probe_src)
        self.assertIn("diag_wait_missing", diag_probs)
        self.assertIn("diag_trace_missing", diag_probs)

        no_ptr = map_src.replace("postObjs.Get(pi) == m_PostOwnObj", "false")
        self.assertIn("own_pointer_probe_missing", _continuation_problems(no_ptr, probe_src))

        no_bound = map_src.replace("DSBX_QA_DEL_WAIT_K", "999999")
        self.assertIn("bounded_wait_missing", _continuation_problems(no_bound, probe_src))

        # El OnTick del mapa sin censo (mutante que lo deja vacio) = ROJO.
        gutted_tick = re.sub(
            r"(override void OnTick\(float timeslice\)\s*\{).*?\n\t\}",
            r"\1\n\t\treturn;\n\t}",
            map_src,
            count=1,
            flags=re.S,
        )
        self.assertIn("finish_missing", _continuation_problems(gutted_tick, probe_src))

        # Probe sin la rama de espera del diferido (aborta siempre) = ROJO.
        no_wait = probe_src.replace(
            "if (m_JobExtWait)\n\t\t\t\t{\n\t\t\t\t\tm_JobExtWait = false;\n\t\t\t\t}\n\t\t\t\telse\n\t\t\t\t{\n\t\t\t\t\tAbortExtJob(\"pending_result_lost\");\n\t\t\t\t}",
            "AbortExtJob(\"pending_result_lost\");",
        )
        self.assertNotEqual(no_wait, probe_src)
        self.assertIn("ext_wait_ignored", _continuation_problems(map_src, no_wait))

        parent = re.compile(
            r"(ext\.OnStartOp\(op, args, resExt\);\s*)"
            r"if \(m_JobActive\)\s*\{\s*return;\s*\}"
        )
        self.assertEqual(len(parent.findall(probe_src)), 1)
        restored, n = parent.subn(r"\1", probe_src, count=1)
        self.assertEqual(n, 1)
        self.assertIn(
            "parent_dispatcher_restored", _continuation_problems(map_src, restored)
        )

    def test_f2_probe_abort_consumes_index_and_finish_once(self) -> None:
        """P2: FinishExtJob cierra una sola vez y el aborto sin op consume el indice."""
        probe_src = PROBE_C.read_text(encoding="utf-8")
        self.assertEqual(_ext_terminal_problems(probe_src), [])

        twice = probe_src.replace(
            "FinishJob(res);\n\t\treturn true;",
            "FinishJob(res);\n\t\tFinishJob(res);\n\t\treturn true;",
            1,
        )
        self.assertNotEqual(twice, probe_src)
        self.assertIn(
            "finish_ext_job_calls_finishjob_once", _ext_terminal_problems(twice)
        )

        no_index = probe_src.replace(
            "if (m_Ops && m_OpIndex < m_Ops.Count())\n"
            "\t\t\t{\n"
            "\t\t\t\tm_OpIndex = m_OpIndex + 1;\n"
            "\t\t\t}\n",
            "",
            1,
        )
        self.assertNotEqual(no_index, probe_src)
        self.assertIn("abort_noop_consumes_index", _ext_terminal_problems(no_index))

        no_guard = probe_src.replace(
            "\tvoid AbortExtJob(string reason)\n\t{\n"
            "\t\tif (!m_JobActive || !m_JobExtOwned)\n\t\t{\n\t\t\treturn;\n\t\t}\n",
            "\tvoid AbortExtJob(string reason)\n\t{\n",
            1,
        )
        self.assertNotEqual(no_guard, probe_src)
        self.assertIn("abort_ext_guard_missing", _ext_terminal_problems(no_guard))

    def test_d_d1_float32_edge(self) -> None:
        y32 = struct.unpack("<f", struct.pack("<f", 1.2))[0]
        d32 = y32 - 1.0
        self.assertGreaterEqual(d32, 0.20)
        f32, p32 = _found_prom_via_locate(y32, 0.5)
        self.assertEqual(f32, 1.0, (d32, p32))
        y64 = 1.2
        d64 = float(y64) - 1.0
        self.assertLess(d64, 0.20)
        f64, p64 = _found_prom_via_locate(y64, 0.5)
        self.assertEqual(f64, 1.0, (d64, p64))

    def test_e_old_probe_279597c_rejected_by_parser(self) -> None:
        old = OLD_PROBE.read_text(encoding="utf-8")
        from tests.test_s_mapa_offline import _probe_c_problems

        problems = _probe_c_problems(old)
        self.assertTrue(problems)
        self.assertIn("forbidden_token:SurfaceIsSea", problems)


if __name__ == "__main__":
    unittest.main()
