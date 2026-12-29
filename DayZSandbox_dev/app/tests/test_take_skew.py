"""F5 parte 2: desfase de la toma (brief `plans/2026-12-02-m1-f5-tomas-2-brief.md` §2 y §4.1, K1-K5).

Oráculo de Claude, congelado para la lane de implementación.
"""
import copy
import unittest

from app.backend import take_skew as ts

GOOD = {"skew": {"take_id": "tk-a-1", "cam_lo_ms": 18, "cam_hi_ms": 31,
                 "actors": [{"actor_id": "a1", "kind": "move", "lo_ms": 88, "hi_ms": 95},
                            {"actor_id": "a2", "kind": "gesture", "lo_ms": 40, "hi_ms": 41}],
                 "q4": [{"actor_id": "a1", "awake": 1, "fto": 0, "halt": 1},
                        {"actor_id": "a2", "awake": 1, "fto": 0, "halt": 1}],
                 "next": 0}}


def _mut(fn):
    r = copy.deepcopy(GOOD)
    fn(r["skew"])
    return r


def _d(lo, hi, aid="a1", kind="move"):
    return [{"actor_id": aid, "kind": kind, "lo_ms": lo, "hi_ms": hi}]


class K1Valid(unittest.TestCase):
    def test_k1_acepta(self):
        self.assertTrue(ts.valid_skew_read(GOOD))
        self.assertTrue(ts.valid_skew_read(_mut(lambda s: s.update(cam_lo_ms=-1, cam_hi_ms=-1))))
        self.assertTrue(ts.valid_skew_read(_mut(lambda s: s["actors"][0].update(lo_ms=-1, hi_ms=-1))))
        self.assertTrue(ts.valid_skew_read(_mut(lambda s: s.update(actors=[], q4=[]))))
        self.assertTrue(ts.valid_skew_read(_mut(lambda s: s.update(cam_lo_ms=0, cam_hi_ms=60000))))

    def test_k1_rechaza(self):
        bad = [
            None, {}, {"skew": GOOD["skew"], "x": 1},
            _mut(lambda s: s.update(extra=1)),
            _mut(lambda s: s.pop("q4")),
            _mut(lambda s: s.update(take_id="")),
            _mut(lambda s: s.update(take_id="x" * 65)),
            _mut(lambda s: s.update(take_id=5)),
            _mut(lambda s: s.update(cam_lo_ms=True)),
            _mut(lambda s: s.update(cam_lo_ms=1.0)),
            _mut(lambda s: s.update(cam_lo_ms=40, cam_hi_ms=31)),
            _mut(lambda s: s.update(cam_lo_ms=-1)),
            _mut(lambda s: s.update(cam_hi_ms=60001)),
            _mut(lambda s: s.update(cam_lo_ms=-2, cam_hi_ms=-2)),
            _mut(lambda s: s["actors"][0].update(lo_ms=96)),
            _mut(lambda s: s["actors"][0].update(hi_ms=-1)),
            _mut(lambda s: s["actors"][0].update(hi_ms=False)),
            _mut(lambda s: s["actors"][0].update(kind="run")),
            _mut(lambda s: s["actors"][0].update(kind=[])),
            _mut(lambda s: s["actors"][0].update(kind={})),
            _mut(lambda s: s["actors"][0].update(kind=None)),
            _mut(lambda s: s.update(take_id=chr(0xD800))),
            _mut(lambda s: s["actors"][0].update(extra=1)),
            _mut(lambda s: s["actors"][0].pop("kind")),
            _mut(lambda s: s["actors"][1].update(actor_id="a1")),
            _mut(lambda s: s["actors"][0].update(actor_id="")),
            _mut(lambda s: s.pop("next")),
            _mut(lambda s: s.update(next=-1)),
            _mut(lambda s: s.update(next=True)),
            _mut(lambda s: s.update(actors={})),
            _mut(lambda s: s["q4"][0].update(fto=-1)),
            _mut(lambda s: s["q4"][0].update(fto=True)),
            _mut(lambda s: s["q4"][0].update(awake=2)),
            _mut(lambda s: s["q4"][0].update(halt=True)),
            _mut(lambda s: s["q4"][1].update(actor_id="a1")),
            _mut(lambda s: s["q4"][0].pop("halt")),
        ]
        for i, read in enumerate(bad):
            with self.subTest(i=i):
                self.assertFalse(ts.valid_skew_read(read), read)


class K1Paginas(unittest.TestCase):
    def _page(self, ids, nxt, **kw):
        return dict({"take_id": "tk", "cam_lo_ms": 1, "cam_hi_ms": 2, "next": nxt,
                     "actors": [{"actor_id": a, "kind": "move", "lo_ms": 1, "hi_ms": 2} for a in ids],
                     "q4": [{"actor_id": a, "awake": 1, "fto": 0, "halt": 1} for a in ids]}, **kw)

    def test_junta_en_orden(self):
        whole = ts.join_pages(ts.join_pages(None, self._page(["a1"], 2)), self._page(["a2"], 0))
        self.assertEqual([a["actor_id"] for a in whole["actors"]], ["a1", "a2"])
        self.assertEqual([q["actor_id"] for q in whole["q4"]], ["a1", "a2"])
        self.assertEqual(whole["next"], 0)

    def test_no_junta_lecturas_distintas_ni_actores_repetidos(self):
        first = self._page(["a1"], 2)
        self.assertIsNone(ts.join_pages(first, self._page(["a2"], 0, take_id="otra")))
        self.assertIsNone(ts.join_pages(first, self._page(["a2"], 0, cam_lo_ms=0)))
        self.assertIsNone(ts.join_pages(first, self._page(["a1"], 0)))


class K2Delta(unittest.TestCase):
    def test_k2_delta(self):
        out = ts.delta_of(GOOD["skew"])
        self.assertEqual(out, [{"actor_id": "a1", "kind": "move", "lo_ms": 57, "hi_ms": 77},
                               {"actor_id": "a2", "kind": "gesture", "lo_ms": 9, "hi_ms": 23}])

    def test_k2_sin_camara_o_sin_actor(self):
        s = _mut(lambda s: s.update(cam_lo_ms=-1, cam_hi_ms=-1))["skew"]
        self.assertEqual([(d["lo_ms"], d["hi_ms"]) for d in ts.delta_of(s)], [(None, None)] * 2)
        s = _mut(lambda s: s["actors"][1].update(lo_ms=-1, hi_ms=-1))["skew"]
        self.assertEqual([(d["lo_ms"], d["hi_ms"]) for d in ts.delta_of(s)], [(57, 77), (None, None)])


class K3Variacion(unittest.TestCase):
    def check(self, series, lo, hi, ver):
        out = ts.variation([_d(a, b) for a, b in series])
        self.assertEqual(out, [{"actor_id": "a1", "lo_ms": lo, "hi_ms": hi, "veredicto": ver}])

    def test_k3_pasa(self):
        self.check([(57, 77), (60, 80), (50, 70)], 0, 30, "pasa")

    def test_k3_jitter_falla(self):
        self.check([(57, 77), (220, 240), (50, 70)], 150, 190, "falla")

    def test_k3_borde_100_pasa(self):
        self.check([(0, 90), (10, 100), (5, 95)], 0, 100, "pasa")

    def test_k3_umbral_dentro_de_la_incertidumbre(self):
        self.check([(0, 95), (10, 105), (5, 95)], 0, 105, "inconcluso")

    def test_k3_borde_falla_estricto(self):
        self.check([(0, 10), (110, 120), (0, 10)], 100, 120, "inconcluso")
        self.check([(0, 10), (111, 120), (0, 10)], 101, 120, "falla")


class K4Actores(unittest.TestCase):
    def test_k4_actor_que_falta_en_una_toma_no_sale(self):
        t1 = _d(10, 20) + _d(5, 6, "a2", "gesture")
        t2 = _d(12, 22)
        t3 = _d(11, 21) + _d(5, 6, "a2", "gesture")
        self.assertEqual([v["actor_id"] for v in ts.variation([t1, t2, t3])], ["a1"])

    def test_k4_orden_de_la_primera_toma(self):
        t1 = _d(5, 6, "a2", "gesture") + _d(10, 20)
        t2 = _d(10, 20) + _d(5, 6, "a2", "gesture")
        self.assertEqual([v["actor_id"] for v in ts.variation([t1, t2, t2])], ["a2", "a1"])

    def test_k4_none_es_inconcluso(self):
        out = ts.variation([_d(10, 20), _d(None, None), _d(11, 21)])
        self.assertEqual(out, [{"actor_id": "a1", "lo_ms": None, "hi_ms": None,
                                "veredicto": "inconcluso"}])


class K5Q4(unittest.TestCase):
    def test_k5(self):
        self.assertTrue(ts.q4_ok(GOOD["skew"]))
        self.assertTrue(ts.q4_ok(_mut(lambda s: s.update(q4=[]))["skew"]))
        for field, val in (("awake", 0), ("fto", 2), ("halt", 0)):
            with self.subTest(field=field):
                self.assertFalse(ts.q4_ok(_mut(lambda s: s["q4"][1].update({field: val}))["skew"]))


if __name__ == "__main__":
    unittest.main()
