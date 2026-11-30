"""Tests de la recertificacion V1/V2 (recertvu, Ronda 1) y de la fixture r18.

Cubren:
  (a) el recert lee las sesiones diag recentradas y da k*=8 (V1) y k*=5 (V2),
      con certified_*/muestras/roi/world iguales a la recertificacion commiteada;
  (b) una matriz 16x16 distinta en una sesion hace fallar el recert;
  (c) una colocacion ``elevated`` hace fallar el recert;
  (d) una sola sesion hace fallar el recert (se exigen >= 2);
  (e) la fixture regenerada trae V1/V2 con 256 muestras, el punto certificado
      dentro de la ventana con disco de 10 m y el mismo punto que el recert;
  (f) ninguna colocacion guardada de V1/V2 esta elevada;
  (g) una colocacion desplazada del punto certificado hace fallar el recert.

Los tests (a)(b)(c)(d)(g) trabajan sobre copias temporales de ``diag_sessions``
recentradas de forma SINTETICA (``_recentre_places``): la copia reescribe SOLO
``req_x_m``/``req_z_m`` y reutiliza las lecturas originales (terreno, rayo, etc.),
asi que prueba la LOGICA del recert (que exige el punto certificado +-2 celdas) y
NO es evidencia de colocacion. La evidencia de colocacion solo la dan los tests
``_pendiente_M1`` que leen los datos reales; mientras el recert falla sobre esos
datos reales se refleja en dos tests ``xfail(strict=True)`` marcados
``_pendiente_M1``; cuando llegue M1 y pasen, la suite se pondra roja y habra que
quitar la marca.

``_rewrite_diag`` actualiza el sha declarado en ``procedencia.json`` para aislar
la causa de cada fallo inyectado.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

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


# Modulo a nivel de modulo para poder usar ``raises=_RECERT_MOD.RecertError`` en
# los decoradores (``setUpClass`` reutiliza ESTE objeto para que la clase sea la
# misma que la que lanza ``certify``).
_RECERT_MOD = _load_recert_module()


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


def _centre(kind: str, offset: int, cx: float, cz: float) -> tuple[float, float]:
    if kind == "coast_ns":
        return cx, cz + offset * STEP_M
    return cx + offset * STEP_M, cz


def _recentre_places(root: Path) -> Path:
    """SINTETICO: no es evidencia; aisla la LOGICA del recert hasta que llegue la medicion M1.

    Reescribe SOLO ``req_x_m``/``req_z_m`` (``certificado +- offset*3.75`` por la
    normal, centro = punto certificado) y reutiliza las lecturas originales
    (terreno, rayo, etc.) de la copia. Por eso prueba que el recert exige el punto
    certificado, no que la colocacion real este ahi: la evidencia de colocacion
    solo la dan los tests ``_pendiente_M1`` con los datos reales.
    """
    recert = json.loads(RECERT_JSON.read_text(encoding="utf-8"))
    by_candidate = {}
    for label in ("V1", "V2"):
        p = recert["puntos"][label]
        by_candidate[p["candidate"]] = (
            p["feature_kind"],
            float(p["certified_x_m"]),
            float(p["certified_z_m"]),
        )
    for ses in sorted(d for d in root.iterdir() if d.is_dir()):
        lines = _read_jsonl(ses / "diag_r1.jsonl")
        for ln in lines:
            if ln.get("kind") != "place":
                continue
            info = by_candidate.get(ln.get("candidate"))
            if info is None:
                continue
            kind, cx, cz = info
            ex, ez = _centre(kind, ln["offset_cells"], cx, cz)
            ln["req_x_m"] = ex
            ln["req_z_m"] = ez
        _rewrite_diag(ses, lines)
    return root


def _edit_place_field(root: Path, names, candidate: str, field: str, fn, only_offset=None) -> None:
    """Aplica ``fn(valor, linea)`` al campo indicado de las colocaciones elegidas."""
    for name in names:
        lines = _read_jsonl(root / name / "diag_r1.jsonl")
        hit = 0
        for ln in lines:
            if ln.get("kind") != "place" or ln.get("candidate") != candidate:
                continue
            if only_offset is not None and ln.get("offset_cells") != only_offset:
                continue
            ln[field] = fn(float(ln[field]), ln)
            hit += 1
        assert hit > 0, (name, candidate, field)
        _rewrite_diag(root / name, lines)


def _matrix_key(rows) -> tuple:
    return tuple(
        (struct.pack("<d", float(rows[r][c][0])), float(rows[r][c][1]))
        for r in range(16)
        for c in range(16)
    )


class RecertV1V2Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = _RECERT_MOD

    def _certify(self, sessions_root: Path):
        return self.mod.certify(sessions_root=sessions_root, ref_sel=SEL_PATH)

    # (a)
    def test_recert_lee_sesiones_y_k8_k5(self) -> None:
        recert = json.loads(RECERT_JSON.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            out = self._certify(root)
            self.assertEqual(out["veredicto"], "PASA")
            v1 = out["puntos"]["V1"]
            v2 = out["puntos"]["V2"]
            self.assertEqual(v1["k_star"], 8)
            self.assertEqual(v2["k_star"], 5)
            self.assertEqual(v1["candidate"], "R2A31")
            self.assertEqual(v2["candidate"], "R2A03")
            self.assertEqual(set(v1["sesiones"]), set(SESSION_NAMES))
            self.assertEqual(set(v2["sesiones"]), set(SESSION_NAMES))
            # lo leido es lo que hay en disco (mismo sha256 del diag_r1.jsonl de la copia)
            for pt in (v1, v2):
                for entrada in pt["entradas"]:
                    f = root / entrada["sesion"] / "diag_r1.jsonl"
                    self.assertEqual(entrada["diag_sha256"], hashlib.sha256(f.read_bytes()).hexdigest())
            # certified_*/muestras/roi/world iguales a la recertificacion commiteada
            for label, pt in (("V1", v1), ("V2", v2)):
                ref = recert["puntos"][label]
                for key in ("certified_x_m", "certified_y_m", "certified_z_m", "roi_px", "world_roi_m"):
                    self.assertEqual(pt[key], ref[key], (label, key))
                self.assertEqual(pt["samples_256"], ref["samples_256"], label)
                # cada colocacion pide el certificado +- offset*3.75 por la normal
                cx = float(ref["certified_x_m"])
                cz = float(ref["certified_z_m"])
                kind = ref["feature_kind"]
                for c in pt["colocaciones"]:
                    ex, ez = _centre(kind, c["offset_cells"], cx, cz)
                    self.assertAlmostEqual(c["req_x_m"], ex, delta=1e-6, msg=(label, c["offset_cells"]))
                    self.assertAlmostEqual(c["req_z_m"], ez, delta=1e-6, msg=(label, c["offset_cells"]))
            # las 256 celdas son identicas byte a byte entre las 3 sesiones
            for cand in ("R2A31", "R2A03"):
                per = {}
                for name in SESSION_NAMES:
                    lines = _read_jsonl(root / name / "diag_r1.jsonl")
                    pt = next(x for x in lines if x.get("kind") == "patch" and x.get("candidate") == cand)
                    per[name] = _matrix_key(pt["rows"])
                self.assertEqual(len({k for k in per.values()}), 1)

    @pytest.mark.xfail(
        strict=True,
        raises=_RECERT_MOD.RecertError,
        reason="pendiente M1: las colocaciones reales no estan centradas en el punto certificado +-2 celdas",
    )
    def test_recert_real_pendiente_M1(self) -> None:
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

    @pytest.mark.xfail(
        strict=True,
        reason="pendiente M1: las colocaciones reales no estan centradas en el punto certificado +-2 celdas",
    )
    def test_colocaciones_reales_cubren_certificado_pendiente_M1(self) -> None:
        recert = json.loads(RECERT_JSON.read_text(encoding="utf-8"))
        by_candidate = {}
        for label in ("V1", "V2"):
            p = recert["puntos"][label]
            by_candidate[p["candidate"]] = (
                label,
                p["feature_kind"],
                float(p["certified_x_m"]),
                float(p["certified_z_m"]),
            )
        # Cada candidato y cada sesion del recert: EXACTAMENTE un ``place`` por
        # offset {-2,-1,0,1,2} (ni falta ni sobra), centrado en el certificado.
        offsets_esperados = [-2, -1, 0, 1, 2]
        for name in SESSION_NAMES:
            lines = _read_jsonl(SESSIONS_DIR / name / "diag_r1.jsonl")
            for cand, (label, kind, cx, cz) in by_candidate.items():
                places = [
                    ln
                    for ln in lines
                    if ln.get("kind") == "place" and ln.get("candidate") == cand
                ]
                offsets = sorted(ln.get("offset_cells") for ln in places)
                self.assertEqual(offsets, offsets_esperados, (name, label))
                for ln in places:
                    ex, ez = _centre(kind, ln["offset_cells"], cx, cz)
                    self.assertAlmostEqual(
                        float(ln["req_x_m"]), ex, delta=1e-6, msg=(name, label, ln["offset_cells"])
                    )
                    self.assertAlmostEqual(
                        float(ln["req_z_m"]), ez, delta=1e-6, msg=(name, label, ln["offset_cells"])
                    )
        # JSON guardado: cada colocacion TIENE que traer req_x_m/req_z_m (ausente
        # = fallo) y cuadrar con el certificado +- offset*3.75.
        for label in ("V1", "V2"):
            p = recert["puntos"][label]
            cx = float(p["certified_x_m"])
            cz = float(p["certified_z_m"])
            for c in p.get("colocaciones", []):
                self.assertIn("req_x_m", c, (label, c.get("offset_cells")))
                self.assertIn("req_z_m", c, (label, c.get("offset_cells")))
                ex, ez = _centre(p["feature_kind"], c["offset_cells"], cx, cz)
                self.assertAlmostEqual(float(c["req_x_m"]), ex, delta=1e-6, msg=(label, c["offset_cells"]))
                self.assertAlmostEqual(float(c["req_z_m"]), ez, delta=1e-6, msg=(label, c["offset_cells"]))

    def test_recert_json_req_coherente(self) -> None:
        """Si el JSON del recert trae ``req_*``, TODAS las colocaciones tienen los dos y cuadran.

        No esta marcado como xfail: en el JSON actual no hay ``req_*`` (pasa), pero
        una alteracion del ``req`` en un JSON regenerado se ve aunque el test M1
        siga pendiente.
        """
        recert_path = Path(os.environ.get("DAYZ_RECERT_JSON", str(RECERT_JSON)))
        recert = json.loads(recert_path.read_text(encoding="utf-8"))
        any_req = any(
            ("req_x_m" in c or "req_z_m" in c)
            for label in ("V1", "V2")
            for c in recert["puntos"][label].get("colocaciones", [])
        )
        if not any_req:
            return
        for label in ("V1", "V2"):
            p = recert["puntos"][label]
            cx = float(p["certified_x_m"])
            cz = float(p["certified_z_m"])
            kind = p["feature_kind"]
            for c in p.get("colocaciones", []):
                self.assertIn("req_x_m", c, (label, c.get("offset_cells")))
                self.assertIn("req_z_m", c, (label, c.get("offset_cells")))
                rx = float(c["req_x_m"])
                rz = float(c["req_z_m"])
                self.assertTrue(math.isfinite(rx) and math.isfinite(rz), (label, c.get("offset_cells")))
                ex, ez = _centre(kind, c["offset_cells"], cx, cz)
                self.assertLessEqual(abs(rx - ex), 1e-6, (label, c.get("offset_cells"), rx, ex))
                self.assertLessEqual(abs(rz - ez), 1e-6, (label, c.get("offset_cells"), rz, ez))

    # (b)
    def test_matriz_distinta_en_una_sesion_falla(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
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
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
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
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses", names=("r2a",)))
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("sesion", str(ctx.exception))

    # (e)
    def test_fixture_regenerada_v1v2_256_y_centro(self) -> None:
        fixture_path = Path(os.environ.get("DAYZ_RECERT_FIXTURE", str(FIXTURE_PATH)))
        fx = json.loads(fixture_path.read_text(encoding="utf-8"))
        cert = fx["certifying_capture"]
        recert_path = Path(os.environ.get("DAYZ_RECERT_JSON", str(RECERT_JSON)))
        recert = json.loads(recert_path.read_text(encoding="utf-8"))
        for label, cfg_name, expected_k in (("V1", "Coast_V1", 8), ("V2", "Coast_V2", 5)):
            point = next(p for p in fx["verification_points"] if p["point_id"] == label)
            patch = cert["patches"][label]
            rp = recert["puntos"][label]
            self.assertEqual(len(patch["samples_256"]), 256, label)
            self.assertEqual(point["cfg_name"], cfg_name, label)
            # Invariante dura §4.4: el disco de 10 m alrededor del punto
            # certificado cabe en la ventana del parche y |z - S/2| >= 1500 m.
            x0, z0, x1, z1 = point["world_roi_m"]
            self.assertGreaterEqual(point["certified_x_m"] - 10.0, x0, label)
            self.assertLessEqual(point["certified_x_m"] + 10.0, x1, label)
            self.assertGreaterEqual(point["certified_z_m"] - 10.0, z0, label)
            self.assertLessEqual(point["certified_z_m"] + 10.0, z1, label)
            self.assertGreaterEqual(abs(point["certified_z_m"] - 7680.0), 1500.0, label)
            # fixture vs recert IDENTICOS (==, sin tolerancia)
            for key in (
                "certified_x_m",
                "certified_y_m",
                "certified_z_m",
                "certified_u_px",
                "certified_v_px",
                "roi_px",
                "world_roi_m",
                "feature_kind",
            ):
                self.assertEqual(point[key], rp[key], (label, key))
            for key in ("samples_256", "roi_px", "world_roi_m", "feature_kind"):
                self.assertEqual(patch[key], rp[key], (label, key))
            # oraculo sobre las muestras de la fixture y sobre las del recert
            for source, obj in (("fixture", patch), ("recert", rp)):
                det = s_mapa_eval.locate_world_feature_from_patch(
                    obj["samples_256"], obj["world_roi_m"], obj["feature_kind"], 1.0
                )
                self.assertIsNotNone(det, (label, source))
                self.assertEqual(int(det["k_star"]), rp["k_star"], (label, source))
                self.assertEqual(int(det["k_star"]), expected_k, (label, source))
                self.assertAlmostEqual(float(det["srv_x_m"]), float(rp["certified_x_m"]), places=9)
                self.assertAlmostEqual(float(det["srv_z_m"]), float(rp["certified_z_m"]), places=9)
                self.assertAlmostEqual(float(det["srv_x_m"]), float(point["certified_x_m"]), places=9)
                self.assertAlmostEqual(float(det["srv_z_m"]), float(point["certified_z_m"]), places=9)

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

    # (g)
    def test_colocacion_desplazada_falla(self) -> None:
        # (i) req_z_m de V2 +100 m en las 3 sesiones
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            _edit_place_field(root, SESSION_NAMES, "R2A03", "req_z_m", lambda v, ln: v + 100.0)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("req_", str(ctx.exception))

        # (ii) req_x_m de V1 +100 m en una sola sesion
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            _edit_place_field(root, ("r2a",), "R2A31", "req_x_m", lambda v, ln: v + 100.0)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("req_", str(ctx.exception))

        # (iii) un solo offset (+2) de V2 desplazado medio paso (1.875 m) en una sesion
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            _edit_place_field(root, ("r3a",), "R2A03", "req_z_m", lambda v, ln: v + 1.875, only_offset=2)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("req_", str(ctx.exception))

        # (iv) la serie entera de V2 desplazada a lo que se midio de verdad (req_z = 1560..1575)
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            _edit_place_field(
                root,
                SESSION_NAMES,
                "R2A03",
                "req_z_m",
                lambda v, ln: 1567.5 + ln["offset_cells"] * STEP_M,
            )
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("req_", str(ctx.exception))

        # (v) fila DUPLICADA del offset 0 de V2 en r2a (req_z = certificado + 100),
        #     insertada ANTES de la original -> RecertError (duplicado)
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            recert = json.loads(RECERT_JSON.read_text(encoding="utf-8"))
            cz = float(recert["puntos"]["V2"]["certified_z_m"])
            lines = _read_jsonl(root / "r2a" / "diag_r1.jsonl")
            i0 = next(
                i
                for i, x in enumerate(lines)
                if x.get("kind") == "place"
                and x.get("candidate") == "R2A03"
                and x.get("offset_cells") == 0
            )
            dup = dict(lines[i0])
            dup["req_z_m"] = cz + 100.0
            lines.insert(i0, dup)
            _rewrite_diag(root / "r2a", lines)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("duplicad", str(ctx.exception))

        # (vi) fila extra de V2 con offset_cells=3 -> RecertError (offset fuera)
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            lines = _read_jsonl(root / "r2a" / "diag_r1.jsonl")
            base = next(
                x
                for x in lines
                if x.get("kind") == "place"
                and x.get("candidate") == "R2A03"
                and x.get("offset_cells") == 0
            )
            extra = dict(base)
            extra["offset_cells"] = 3
            lines.append(extra)
            _rewrite_diag(root / "r2a", lines)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("offset fuera", str(ctx.exception))

        # (vii) quitar SOLO el patch de R2A03 en r2a y sumar 100 m a sus req_z_m
        #       -> RecertError (colocaciones huerfanas)
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            lines = _read_jsonl(root / "r2a" / "diag_r1.jsonl")
            kept = []
            for x in lines:
                if x.get("kind") == "patch" and x.get("candidate") == "R2A03":
                    continue
                if x.get("kind") == "place" and x.get("candidate") == "R2A03":
                    x = dict(x)
                    x["req_z_m"] = float(x["req_z_m"]) + 100.0
                kept.append(x)
            _rewrite_diag(root / "r2a", kept)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("huerfan", str(ctx.exception))

        # (viii) req_z_m = NaN en las 3 sesiones para V2 -> RecertError (no finito)
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            for name in SESSION_NAMES:
                lines = _read_jsonl(root / name / "diag_r1.jsonl")
                hit = 0
                for x in lines:
                    if x.get("kind") == "place" and x.get("candidate") == "R2A03":
                        x["req_z_m"] = float("nan")
                        hit += 1
                assert hit > 0, name
                _rewrite_diag(root / name, lines)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("req_x_m/req_z_m", str(ctx.exception))

        # (ix) req_x_m ausente en una fila -> RecertError (req_x_m/req_z_m)
        with tempfile.TemporaryDirectory() as tmp:
            root = _recentre_places(_copy_sessions(Path(tmp) / "ses"))
            lines = _read_jsonl(root / "r2a" / "diag_r1.jsonl")
            row = next(
                x
                for x in lines
                if x.get("kind") == "place"
                and x.get("candidate") == "R2A03"
                and x.get("offset_cells") == 0
            )
            del row["req_x_m"]
            _rewrite_diag(root / "r2a", lines)
            with self.assertRaises(self.mod.RecertError) as ctx:
                self._certify(root)
            self.assertIn("req_x_m/req_z_m", str(ctx.exception))

    def test_sessions_root_relativo_y_determinista(self) -> None:
        with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
            root1 = _recentre_places(_copy_sessions(Path(t1) / "ses"))
            root2 = _recentre_places(_copy_sessions(Path(t2) / "ses"))
            s1 = json.dumps(self._certify(root1), sort_keys=True)
            s2 = json.dumps(self._certify(root2), sort_keys=True)
            self.assertEqual(s1, s2)
            out = json.loads(s1)
            self.assertEqual(out["sessions_root"], "<fuera_del_repo>/ses")
            self.assertFalse(Path(out["sessions_root"]).is_absolute())
            self.assertNotIn(str(t1), s1)
            self.assertNotIn(str(t2), s1)
        # regla de A3 con el directorio real (dentro del repo)
        self.assertEqual(
            self.mod._sessions_root_label(SESSIONS_DIR), "_encargo/recertvu/diag_sessions"
        )


if __name__ == "__main__":
    unittest.main()
