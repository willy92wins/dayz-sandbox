"""Test de comportamiento: el detector usa la mascara (no solo la constante USE_MASK).

Con la fixture fondo_cambiante, el anillo exterior es un cebo: solo la mascara
del disco interior lleva al centro real. Carga el evaluador desde STRACK_EVAL_PATH.
"""

import importlib.util
import json
import math
import os
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

STRACK_DIR = Path(__file__).resolve().parents[1]
DEFAULT_EVAL_PATH = STRACK_DIR / "s_track_eval.py"
FIXTURES_MOD_PATH = STRACK_DIR / "fixtures" / "make_fixtures.py"


def _load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load module from {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _eval_path():
    env_val = os.environ.get("STRACK_EVAL_PATH")
    return Path(env_val).resolve() if env_val else DEFAULT_EVAL_PATH.resolve()


class MascaraComportamientoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp_root = Path(cls._tmp.name)
        cls.fx = _load_module(FIXTURES_MOD_PATH, "strack_fx_mascara")
        cls.fondo_root = cls.fx.generate_fixture(cls.tmp_root / "fondo_cambiante", kind="fondo_cambiante")
        cls.fondo = cls.fondo_root / "fondo_cambiante"

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _load_eval(self):
        return _load_module(_eval_path(), "s_track_eval_mascara")

    def _load_fondo(self, mod):
        truth = json.loads((self.fondo / "truth.json").read_text(encoding="utf-8"))
        src = mod._load_gray(self.fondo / "source.bmp")
        tgt = mod._load_gray(self.fondo / "target.bmp")
        mask = np.asarray(Image.open(self.fondo / "mascara.png").convert("L")) > 0
        sx, sy = truth["source_center"]
        tx, ty = truth["target_center"]
        return src, tgt, mask, sx, sy, tx, ty

    def _detect(self, mod, src, tgt, mask, sx, sy, tx, ty):
        bank = mod.make_template_bank(src, sx, sy, mask=mask)
        return mod.detect_template_bank(tgt, bank, tx, ty, search_radius=40)

    def test_detector_respeta_mascara_en_fondo_cambiante(self):
        mod = self._load_eval()
        src, tgt, mask, sx, sy, tx, ty = self._load_fondo(mod)

        det_on = self._detect(mod, src, tgt, mask, sx, sy, tx, ty)
        self.assertIsNotNone(det_on)
        err_on = math.hypot(det_on[0] - tx, det_on[1] - ty)
        self.assertLessEqual(err_on, 1.0, f"con mascara del modulo err={err_on} det={det_on}")
        self.assertGreaterEqual(det_on[2], mod.CORR_MIN)

        setattr(mod, "USE_MASK", False)
        det_off = self._detect(mod, src, tgt, mask, sx, sy, tx, ty)
        off_fails = (
            det_off is None
            or det_off[2] < mod.CORR_MIN
            or math.hypot(det_off[0] - tx, det_off[1] - ty) > 5.0
        )
        self.assertTrue(off_fails, f"sin mascara efectiva det={det_off}")


if __name__ == "__main__":
    unittest.main()
