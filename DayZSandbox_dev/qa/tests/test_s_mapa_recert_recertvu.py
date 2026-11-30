"""Tests de la recertificacion V1/V2 (recertvu, Ronda 1) y de la fixture r18.

Cubren:
  (a) el recert lee las sesiones diag y da k*=8 (V1) y k*=5 (V2);
  (b) una matriz 16x16 distinta en una sesion hace fallar el recert;
  (c) una colocacion ``elevated`` hace fallar el recert;
  (d) una sola sesion hace fallar el recert (se exigen >= 2);
  (e) la fixture regenerada trae V1/V2 con 256 muestras, el punto certificado
      dentro de la ventana con disco de 10 m y, en V1, a +-1 celda del centro
      pedido;
  (f) ninguna colocacion guardada de V1/V2 esta elevada.

Los tests (b)(c)(d) trabajan sobre copias temporales de ``diag_sessions`` y
recalculan el sha declarado en ``procedencia.json`` para aislar la causa.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = QA_DIR.parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import s_mapa_eval  # noqa: E402

RECERT_PATH = REPO_ROOT / "_encargo" / "recertvu" / "recert_V1V2.py"
RECERT_JSON = REPO_ROOT / "_encargo" / "recertvu" / "recert_V1V2.json"
SESSIONS_DIR = REPO_ROOT / "_encargo" / "recertvu" / "diag_sessions"
FIXTURE_PATH = QA_DIR / "fixtures" / "s_mapa_puntos.json"
SEL_PATH = REPO_ROOT / "_encargo" / "r7" / "ref" / "seleccion_final.json"
STEP_M = 3.75
SESSION_NAMES = ("r2a", "r3a", "r3b")


def _load_recert_module():
    spec = importlib.util.spec_from_file_location("recert_v1v2_under_test", RECERT_PATH)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def _rewrite_diag(session_dir: Path, lines: list[dict]) -> None:
    """Reescribe diag_r1.jsonl y actualiza el sha declarado en procedencia.json."""
    p = session_dir / "diag_r1.jsonl"
    text = "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n"
    p.write_text(text, encoding="utf-8", newline="\n")
    proc = json.loads((session_dir / "procedencia.json").read_text(encoding="utf-8"))
    proc["sha256_ficheros"]["diag_r1.jsonl"] = hashlib.sha256(p.read_bytes()).hexdigest()
    (session_dir / "procedencia.json").write_text(
        json.dumps(proc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )


def _copy_sessions(dst_root: Path, names=SESSION_NAMES) -> Path:
    for name in names:
        shutil.copytree(SESSIONS_DIR / name, dst_root / name)
    return dst_root


def _matrix_key(rows) -> tuple:
    return tuple(
        (struct.pack("<d", float(rows[r][c][0])), float(rows[r][c][1]))
        for r in range(16)
        for c in range(16)
    )


class RecertV1V2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _load_recert_module()

    def _certify(self, sessions_root: Path):
        return self.mod.certify(sessions_root=sessions_root, ref_sel=SEL_PATH)

    # (a)
    def test_recert_lee_sesiones_y_k8_k5(self) -> None:
        out = self._certify(SESSIONS_DIR)
        self.assertEqual(out["veredicto"], "PASA")
        v1 = out["puntos"]["V1"]
        v2 = out["puntos"]["V2"]
        self.assertEqual(v1["k_star"], 8)
        self.assertEqual(v2["k_star"], 5)
        self.assertEqual(v1["candidate"], "R2A31")
        self.assertEqual(v2["candidate"], "R2A03")
        self.assertEqual(set(v1["sesiones"]), set(SESSION_NAMES))
        self.assertEqual(set(v2["sesiones"]), set(SESSION_NAMES))
        # lo leido es lo que hay en disco (mismo sha256 del diag_r1.jsonl)
        for pt in (v1, v2):
            for entrada in pt["entradas"]:
                f = SESSIONS_DIR / entrada["sesion"] / "diag_r1.jsonl"
                self.assertEqual(entrada["diag_sha256"], hashlib.sha256(f.read_bytes()).hexdigest())
        for v, esperado in ((v1, 12480.0), (v2, 2400.0)):
            self.assertAlmostEqual(v["certified_x_m"], esperado, places=6)
        # las 256 celdas son identicas byte a byte entre las 3 sesiones
        for cand in ("R2A31", "R2A03"):
            per = {}
            for name in SESSION_NAMES:
                lines = _read_jsonl(SESSIONS_DIR / name / "diag_r1.jsonl")
                pt = next(x for x in lines if x.get("kind") == "patch" and x.get("candidate") == cand)
                per[name] = _matrix_key(pt["rows"])
            self.assertEqual(len({k for k in per.values()}), 1)

    # (b)
    def test_matriz_distinta_en_una_sesion_falla(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_sessions(Path(tmp) / "ses")
            lines = _read_jsonl(root / "r3a" / "diag_r1.jsonl")
            pt = next(x for x in lines if x.get("kind") == "patch" and x.get("candidate") == "R2A31")
            pt["rows"][3][4][0] = float(pt["rows"][3][4][0]) + 0.5  # cambia una y de tierra
            _rewrite_diag(root / "r3a", lines)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("identica", str(ctx.exception))

    # (c)
    def test_colocacion_elevada_falla(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_sessions(Path(tmp) / "ses")
            lines = _read_jsonl(root / "r3a" / "diag_r1.jsonl")
            place = next(
                x
                for x in lines
                if x.get("kind") == "place" and x.get("candidate") == "R2A31" and x.get("offset_cells") == 0
            )
            place["elevated"] = True
            _rewrite_diag(root / "r3a", lines)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("elevated", str(ctx.exception))

    # (d)
    def test_una_sola_sesion_falla(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _copy_sessions(Path(tmp) / "ses", names=("r2a",))
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("sesion", str(ctx.exception))

    # (e)
    def test_fixture_regenerada_v1v2_256_y_centro(self) -> None:
        fixture_path = Path(os.environ.get("DAYZ_RECERT_FIXTURE", str(FIXTURE_PATH)))
        fx = json.loads(fixture_path.read_text(encoding="utf-8"))
        cert = fx["certifying_capture"]
        recert = self._certify(SESSIONS_DIR)
        for label, cfg_name in (("V1", "Coast_V1"), ("V2", "Coast_V2")):
            point = next(p for p in fx["verification_points"] if p["point_id"] == label)
            patch = cert["patches"][label]
            self.assertEqual(len(patch["samples_256"]), 256)
            self.assertEqual(point["cfg_name"], cfg_name)
            rp = recert["puntos"][label]
            # Invariante dura §4.4: el disco de 10 m alrededor del punto
            # certificado cabe en la ventana del parche y |z - S/2| >= 1500 m.
            x0, z0, x1, z1 = point["world_roi_m"]
            self.assertGreaterEqual(point["certified_x_m"] - 10.0, x0, label)
            self.assertLessEqual(point["certified_x_m"] + 10.0, x1, label)
            self.assertGreaterEqual(point["certified_z_m"] - 10.0, z0, label)
            self.assertLessEqual(point["certified_z_m"] + 10.0, z1, label)
            self.assertGreaterEqual(abs(point["certified_z_m"] - 7680.0), 1500.0, label)
            if label == "V1":
                # R2A31 (elegido) certifica a <=1 celda del centro pedido.
                cx, cz = rp["center_pedido"]
                self.assertLessEqual(abs(point["certified_x_m"] - cx), STEP_M + 1e-9)
                self.assertLessEqual(abs(point["certified_z_m"] - cz), STEP_M + 1e-9)
            else:
                # R2A03 es la reserva: su barrido grueso daba k*=8 pero el fino
                # k*=5, asi que el punto medio certificado queda 3,5 celdas al
                # norte del centro pedido. Se valida contra el parche (arriba),
                # no contra el centro grueso.
                self.assertEqual(rp["candidate"], "R2A03")
            # el k* medido con el oraculo sobre las muestras de la fixture coincide
            det = s_mapa_eval.locate_world_feature_from_patch(
                patch["samples_256"], patch["world_roi_m"], patch["feature_kind"], 1.0
            )
            self.assertIsNotNone(det)
            self.assertEqual(int(det["k_star"]), rp["k_star"])
            self.assertEqual(int(det["k_star"]), 8 if label == "V1" else 5)
            self.assertAlmostEqual(float(det["srv_x_m"]), float(rp["certified_x_m"]), places=9)
            self.assertAlmostEqual(float(det["srv_z_m"]), float(rp["certified_z_m"]), places=9)

    # (f)
    def test_ningun_v1v2_elevado_en_colocaciones_guardadas(self) -> None:
        recert_path = Path(os.environ.get("DAYZ_RECERT_JSON", str(RECERT_JSON)))
        recert = json.loads(recert_path.read_text(encoding="utf-8"))
        for label in ("V1", "V2"):
            colocaciones = recert["puntos"][label]["colocaciones"]
            self.assertEqual(len(colocaciones), 5)
            self.assertEqual(sorted(c["offset_cells"] for c in colocaciones), [-2, -1, 0, 1, 2])
            for c in colocaciones:
                self.assertIs(c["elevated"], False, c)
                self.assertEqual(c["result"], "placed", c)


if __name__ == "__main__":
    unittest.main()
