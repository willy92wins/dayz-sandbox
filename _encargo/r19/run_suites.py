from __future__ import annotations

import unittest
import sys
from collections import Counter
from pathlib import Path

QA = Path(__file__).resolve().parents[2] / "DayZSandbox_dev"
sys.path.insert(0, str(QA / "qa"))
sys.path.insert(0, str(QA))


class SkipResult(unittest.TextTestResult):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.skip_reasons = []

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.skip_reasons.append((str(test), reason))


def run_pat(pat: str) -> None:
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=str(QA / "qa" / "tests"), pattern=pat, top_level_dir=str(QA / "qa"))
    runner = unittest.TextTestRunner(verbosity=1, resultclass=SkipResult)
    print("===", pat, "===", flush=True)
    res = runner.run(suite)
    print("RAN", res.testsRun, "FAIL", len(res.failures), "ERR", len(res.errors), "SKIP", len(res.skipped), flush=True)
    c = Counter(r for _, r in res.skip_reasons)
    print("SKIP_REASONS", dict(c), flush=True)
    hist = sum(1 for _, r in res.skip_reasons if "historico" in r)
    print("SKIP_HIST", hist, "SKIP_OTROS", len(res.skip_reasons) - hist, flush=True)
    for t, r in res.skip_reasons:
        if "historico" not in r:
            print("SKIP_OTRO", t, "|", r, flush=True)
    if res.failures or res.errors:
        for x in res.failures + res.errors:
            print("FAIL", x[0], flush=True)
            print(x[1][:2000], flush=True)
        raise SystemExit(1)


run_pat("test_s_mapa_offline.py")
run_pat("test_s_mapa_impl*.py")
print("SUITES_OK")
