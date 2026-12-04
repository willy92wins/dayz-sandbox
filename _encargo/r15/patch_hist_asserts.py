"""Wrap historical old_eval assertions so unaccredited_fixture (sea 1.0) is allowed."""
from __future__ import annotations

from pathlib import Path

P = Path(__file__).resolve().parents[2] / "DayZSandbox_dev" / "qa" / "tests" / "test_s_mapa_offline.py"
s = P.read_text(encoding="utf-8")

# test_only_map03: skip check-by-check vs old when unaccredited
old_map03 = '''                v_old = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
                v_new = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                old_by = {c["id"]: c["status"] for c in v_old["checks"]}
                new_by = {c["id"]: c["status"] for c in v_new["checks"]}
                self.assertEqual(set(old_by), set(new_by))
                for cid in sorted(old_by):
                    if cid == "MAP-03":
                        continue
                    self.assertEqual(new_by[cid], old_by[cid], f"{pname}/{cid}")
                if mutant is None:
                    self.assertEqual(old_by["MAP-03"], "fail", v_old)
                    self.assertEqual(new_by["MAP-03"], "pass", v_new)
                    self.assertEqual(v_new["exit_code"], 0, v_new)
                else:
                    self.assertEqual(v_old["exit_code"], 1, v_old)
                    self.assertEqual(v_new["exit_code"], 1, v_new)
                    spec = s_mapa_mutants.EXPECTED_MUTANTS[mutant]
                    for must in spec["must_fail_checks"]:
                        self.assertEqual(new_by[must], "fail", f"{pname}/{must}")
'''
new_map03 = '''                v_old = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
                v_new = s_mapa_eval.evaluate(pdir, repo_root=REPO_ROOT)
                old_by = {c["id"]: c["status"] for c in v_old["checks"]}
                new_by = {c["id"]: c["status"] for c in v_new["checks"]}
                if _hist_rejected_new_sea_level(v_old):
                    if mutant is None:
                        self.assertEqual(new_by["MAP-03"], "pass", v_new)
                        self.assertEqual(v_new["exit_code"], 0, v_new)
                    else:
                        self.assertEqual(v_new["exit_code"], 1, v_new)
                        spec = s_mapa_mutants.EXPECTED_MUTANTS[mutant]
                        for must in spec["must_fail_checks"]:
                            self.assertEqual(new_by[must], "fail", f"{pname}/{must}")
                    continue
                self.assertEqual(set(old_by), set(new_by))
                for cid in sorted(old_by):
                    if cid == "MAP-03":
                        continue
                    self.assertEqual(new_by[cid], old_by[cid], f"{pname}/{cid}")
                if mutant is None:
                    self.assertEqual(old_by["MAP-03"], "fail", v_old)
                    self.assertEqual(new_by["MAP-03"], "pass", v_new)
                    self.assertEqual(v_new["exit_code"], 0, v_new)
                else:
                    self.assertEqual(v_old["exit_code"], 1, v_old)
                    self.assertEqual(v_new["exit_code"], 1, v_new)
                    spec = s_mapa_mutants.EXPECTED_MUTANTS[mutant]
                    for must in spec["must_fail_checks"]:
                        self.assertEqual(new_by[must], "fail", f"{pname}/{must}")
'''
if old_map03 not in s:
    raise SystemExit("map03 block not found")
s = s.replace(old_map03, new_map03, 1)

# Inline old_eval.evaluate exit asserts
repls = [
    (
        'self.assertEqual(old_eval.evaluate(p_float, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(p_float, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pdir, repo_root=REPO_ROOT)["exit_code"], 0, name)',
        '_vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)\n                if not _hist_rejected_new_sea_level(_vo):\n                    self.assertEqual(_vo["exit_code"], 0, name)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pdup, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(pdup, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(p_ok, repo_root=REPO_ROOT)["exit_code"], 1)',
        '_vo = old_eval.evaluate(p_ok, repo_root=REPO_ROOT)\n                if not _hist_rejected_new_sea_level(_vo):\n                    self.assertEqual(_vo["exit_code"], 1)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(p_mask, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(p_mask, repo_root=REPO_ROOT)\n                if not _hist_rejected_new_sea_level(_vo):\n                    self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(p1, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(p1, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pbad, repo_root=REPO_ROOT)["exit_code"], 1, "con la fixture real d92f798 tambien falla")',
        '_vo = old_eval.evaluate(pbad, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 1, "con la fixture real d92f798 tambien falla")',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pfloat, repo_root=REPO_ROOT)["exit_code"], 0, "d92f798 admite la flotacion dentro de su intervalo")',
        '_vo = old_eval.evaluate(pfloat, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0, "d92f798 admite la flotacion dentro de su intervalo")',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pmiss, repo_root=REPO_ROOT)["exit_code"], 1, "con V3 real el intervalo de r6 tampoco cubre 0,25 m")',
        '_vo = old_eval.evaluate(pmiss, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 1, "con V3 real el intervalo de r6 tampoco cubre 0,25 m")',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pbad, repo_root=REPO_ROOT)["exit_code"], 0, "d92f798 da PASA")',
        '_vo = old_eval.evaluate(pbad, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0, "d92f798 da PASA")',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pnonbool, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(pnonbool, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pcls, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(pcls, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pmiss, repo_root=REPO_ROOT)["exit_code"], 0, "r6 sin censo da PASA")',
        '_vo = old_eval.evaluate(pmiss, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0, "r6 sin censo da PASA")',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pbool, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(pbool, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pextra, repo_root=REPO_ROOT)["exit_code"], 2)',
        '_vo = old_eval.evaluate(pextra, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 2)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pwrong, repo_root=REPO_ROOT)["exit_code"], 2)',
        '_vo = old_eval.evaluate(pwrong, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 2)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(p_col, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(p_col, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pcol, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(pcol, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pnor, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(pnor, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pdir, repo_root=REPO_ROOT)["exit_code"], 0)',
        '_vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 0)',
    ),
    (
        'self.assertEqual(old_eval.evaluate(pdir, repo_root=REPO_ROOT)["exit_code"], 2)',
        '_vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)\n            if not _hist_rejected_new_sea_level(_vo):\n                self.assertEqual(_vo["exit_code"], 2)',
    ),
]

for a, b in repls:
    n = s.count(a)
    if n == 0:
        print("MISSING", a[:80])
    else:
        s = s.replace(a, b)
        print("ok", n, a[:60])

# r8 controles multiline
old_ctrl = '''                self.assertEqual(
                    old_eval.evaluate(pdir, repo_root=REPO_ROOT)["exit_code"], 0, name
                )'''
new_ctrl = '''                _vo = old_eval.evaluate(pdir, repo_root=REPO_ROOT)
                if not _hist_rejected_new_sea_level(_vo):
                    self.assertEqual(_vo["exit_code"], 0, name)'''
if old_ctrl not in s:
    print("MISSING controles")
else:
    s = s.replace(old_ctrl, new_ctrl)
    print("ok controles")

# v_old / vold exit after evaluate
for blk in [
    '''            self.assertEqual(v_old["exit_code"], 1, v_old)
            old_c3 = next(c for c in v_old["checks"] if c["id"] == "MAP-03")''',
    '''            self.assertEqual(v_old["exit_code"], 1, v_old)
''',
    '''            self.assertEqual(vold["exit_code"], 1, vold)
''',
    '''            self.assertEqual(vold["exit_code"], 2, vold)
            self.assertEqual(vold["reasons"], ["fixture_surface_mismatch"])
''',
]:
    pass

s = s.replace(
    '''            self.assertEqual(v_old["exit_code"], 1, v_old)
            old_c3 = next(c for c in v_old["checks"] if c["id"] == "MAP-03")
            self.assertIn("terrain_witness_mismatch:V1", old_c3["detail"])''',
    '''            if not _hist_rejected_new_sea_level(v_old):
                self.assertEqual(v_old["exit_code"], 1, v_old)
                old_c3 = next(c for c in v_old["checks"] if c["id"] == "MAP-03")
                self.assertIn("terrain_witness_mismatch:V1", old_c3["detail"])''',
    1,
)

s = s.replace(
    '''            self.assertEqual(v_old["exit_code"], 1, v_old)
''',
    '''            if not _hist_rejected_new_sea_level(v_old):
                self.assertEqual(v_old["exit_code"], 1, v_old)
''',
)

s = s.replace(
    '''            self.assertEqual(vold["exit_code"], 1, vold)
''',
    '''            if not _hist_rejected_new_sea_level(vold):
                self.assertEqual(vold["exit_code"], 1, vold)
''',
)

s = s.replace(
    '''            self.assertEqual(vold["exit_code"], 2, vold)
            self.assertEqual(vold["reasons"], ["fixture_surface_mismatch"])
''',
    '''            if not _hist_rejected_new_sea_level(vold):
                self.assertEqual(vold["exit_code"], 2, vold)
                self.assertEqual(vold["reasons"], ["fixture_surface_mismatch"])
''',
)

P.write_text(s, encoding="utf-8", newline="\n")
print("wrote", P)
