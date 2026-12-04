"""S-perf: el has de un resultado done debe ser exactamente ["payload"] (oraculo s_perf_eval._extract_result_envelope).
Partida Willy 12:43: perf_window_start devolvio has [payload, payload] porque DoWindowStart llamaba a EnsurePayloadHas
ANTES de FillStartRead (que inserta payload sin deduplicar). Test estatico de la sonda (no toca ficheros del oraculo)."""
import re
import unittest
from pathlib import Path

PERF_C = Path(__file__).resolve().parents[1] / "probe" / "DayZSandbox_QA" / "scripts" / "5_Mission" / "DSBX_QA_X_Perf.c"


def _func_body(src, name):
    m = re.search(r"\bvoid\s+" + re.escape(name) + r"\s*\(", src)
    assert m, name
    i = src.index("{", m.end())
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError(name)


class PerfHasPayloadOnceTests(unittest.TestCase):
    def test_no_has_payload_inserted_twice_in_any_handler(self):
        src = PERF_C.read_text(encoding="utf-8")
        for name in re.findall(r"\bvoid\s+(Do\w+)\s*\(", src):
            body = _func_body(src, name)
            ens = [m.start() for m in re.finditer(r"EnsurePayloadHas\(", body)]
            fill = [m.start() for m in re.finditer(r"FillStartRead\(", body)]
            direct = [m.start() for m in re.finditer(r'has\.Insert\("payload"\)', body)]
            if fill:
                # FillStartRead inserta payload sin deduplicar: nada puede insertarlo antes.
                first = min(fill)
                self.assertFalse([p for p in ens + direct if p < first], name)
                self.assertFalse(direct, name)
                self.assertEqual(len(fill), 1, name)

    def test_window_start_fills_before_ensure(self):
        body = _func_body(PERF_C.read_text(encoding="utf-8"), "DoWindowStart")
        self.assertLess(body.index("FillStartRead("), body.index("EnsurePayloadHas("))


if __name__ == "__main__":
    unittest.main()