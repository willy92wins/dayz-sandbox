"""Repros de la issue #55: CAM-03 juzga la velocidad, no el paso bruto.

Un frame recortado a 50 ms da un paso largo pero una velocidad normal (la
que fija dtsum_ms), y un salto que el tiempo no explica sigue dando FALLA.
Una fila sin avance de dtsum_ms sigue siendo FALLA dtsum_not_increasing,
este quieta o no la camara: el hold real se acredita como salto de frame
con hold_dtsums (test_s_cam_cam09_hold), y un dtsum repetido dejaria pasar
congelaciones y derivas sin reloj (revision de Sol en la #68).
"""

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

QA_DIR = Path(__file__).resolve().parents[1]
if str(QA_DIR) not in sys.path:
    sys.path.insert(0, str(QA_DIR))

import s_cam_eval
from tests import test_s_cam_offline as tso


def _rows_at_times(fixture_name, pos_mode, orientation, euler_mode, times_ms):
    """Filas del recorrido con los tiempos dados, como las del peer: la
    vista (eng_*) es la pose ordenada en la fila anterior y el nodo va en el
    punto de la referencia que corresponde a dtsum_ms."""
    fixtures = tso._load_json(tso.FIXTURES / "s_cam_paths.json")
    keys = tso._key_table(fixtures["paths"][fixture_name])
    staged = []
    for tms in times_ms:
        t = min(float(tms) / 1000.0, keys[-1]["t_s"])
        rel = tso._ref_pos_rel(keys, t, pos_mode)
        pos = [rel[0], tso.ANCHOR_Y + rel[1], rel[2]]
        if orientation == "slerp":
            m = tso.quat_to_matrix(tso._ref_quat(keys, t, False))
            yaw, pitch, roll = (
                tso._short_arc_euler(t) if euler_mode == "short_arc" else (0.0, 0.0, 0.0)
            )
        else:
            yaw, pitch, roll = tso._linear_hud_euler(t)
            m = tso.ypr_matrix(yaw, pitch, roll)
        staged.append((pos, m, yaw, pitch, roll))
    rows = []
    for i, tms in enumerate(times_ms):
        t = min(float(tms) / 1000.0, keys[-1]["t_s"])
        pos, m, yaw, pitch, roll = staged[i]
        if i:
            prev_pos, prev_m = staged[i - 1][0], staged[i - 1][1]
        else:
            prev_pos, prev_m = pos, m
        fd, fb = tso._ref_focus(keys, t)
        values = [
            float(i),
            float(tso.FRAME_BASE + i),
            float(tso.TICK_BASE + tms),
            float(tms),
            pos[0],
            pos[1],
            pos[2],
            yaw,
            pitch,
            roll,
            prev_pos[0],
            prev_pos[1],
            prev_pos[2],
            prev_m[2][0],
            prev_m[2][1],
            prev_m[2][2],
            tso._ref_fov(keys, t),
            fd,
            fd,
            fb,
            float(i),
            1.0,
            0.0,
            391.0,
            0.0,
            0.0,
            0.0,
        ]
        row = dict(zip(tso.PATH_KEYS, values))
        for r in range(3):
            for c in range(3):
                row[f"m{r}{c}"] = m[r][c]
        rows.append(row)
    return rows


def _times_60hz_un_tiron(tiron_ms=50.0, tick_tiron=100):
    """Cadencia de 60 Hz con un solo tick recortado a tiron_ms; la sonda
    emite hasta que dtsum_ms alcanza la duracion del recorrido."""
    paso = 1000.0 / 60.0
    times = [0.0]
    t = 0.0
    tick = 0
    while t < tso.PATH_DURATION_MS:
        tick += 1
        t += tiron_ms if tick == tick_tiron else paso
        times.append(t)
    return times


def _raw_step_ratio(rows):
    """Cociente de paso bruto (criterio viejo) de una lista de filas."""
    eng = [s_cam_eval._row_pos(row, "eng_") for row in rows]
    steps = [s_cam_eval._dist(eng[i], eng[i - 1]) for i in range(1, len(rows))]
    med = s_cam_eval._median(steps)
    return (max(steps) / med) if med > 0.0 else float("inf")


def _insertar_en_hold(rows, idx, n=1, delta_pos=(0.0, 0.0, 0.0), deltas=None):
    """Inserta `n` filas tras rows[idx] con el mismo dtsum_ms (sin avance de
    reloj) y el nodo desplazado `delta_pos`.

    La primera fila insertada publica como vista el nodo anterior; las
    siguientes, el nodo de la anterior; la primera fila original posterior
    publica el nodo de la ultima insertada. seq_n, frame y tick_ms se
    rehacen para que sigan contiguos.
    """
    base = rows[idx]
    dt = tso.PATH_DURATION_MS / float(tso.PATH_COUNT - 1)
    ins = []
    prev_node = None
    for j in range(n):
        if deltas is not None:
            delta_pos = deltas[j]
        row = dict(base)
        row["dtsum_ms"] = float(base["dtsum_ms"])
        if prev_node is None:
            row["eng_x_m"], row["eng_y_m"], row["eng_z_m"] = (
                base["x_m"], base["y_m"], base["z_m"],
            )
        else:
            row["eng_x_m"], row["eng_y_m"], row["eng_z_m"] = prev_node
        row["x_m"] = base["x_m"] + delta_pos[0]
        row["y_m"] = base["y_m"] + delta_pos[1]
        row["z_m"] = base["z_m"] + delta_pos[2]
        prev_node = (row["x_m"], row["y_m"], row["z_m"])
        ins.append(row)
    out = list(rows[: idx + 1]) + ins + list(rows[idx + 1 :])
    if idx + 1 + n < len(out):
        after = out[idx + 1 + n]
        after["eng_x_m"], after["eng_y_m"], after["eng_z_m"] = prev_node
    for i, row in enumerate(out):
        row["seq_n"] = float(i)
        row["frame"] = float(tso.FRAME_BASE + i)
        row["tick_ms"] = float(tso.TICK_BASE + i * dt)
    return out


class _Cam03VelocidadBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._root = Path(tempfile.mkdtemp(prefix="s_cam03_velocidad_"))
        cls._healthy = tso.write_healthy(cls._root / "healthy")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls._root, ignore_errors=True)

    def _part(self, name):
        part = self._root / name
        shutil.copytree(self._healthy, part)
        return part

    def _rows(self, part, dump):
        return tso._read_path_dicts(tso._samples(part) / f"{dump}.jsonl")

    def _write_path(self, part, dump, rows):
        tso._write_path_jsonl(tso._samples(part) / f"{dump}.jsonl", rows)

    def _cam03(self, part):
        verdict = s_cam_eval.evaluate(part)
        return tso._checks_by_id(verdict)["CAM-03"], verdict


class TestCam03Velocidad(_Cam03VelocidadBase):
    # ---------------------------------------------------------- repros done-when 1a/1b
    def test_1a_frame_recortado_50ms_catmull_pasa(self):
        """1a: catmull a 60 Hz con un solo frame recortado a 50 ms. El paso
        bruto supera 3x la mediana (3,23), pero la velocidad es normal:
        con el criterio de velocidad CAM-03 PASA."""
        part = self._part("hitch_catmull")
        rows = _rows_at_times(
            "short_arc_6s",
            "catmull_rom",
            "slerp",
            "short_arc",
            _times_60hz_un_tiron(50.0, 100),
        )
        # El repro es el de la issue: con pasos brutos el cociente pasa de 3x.
        ratio = _raw_step_ratio(rows)
        self.assertGreater(ratio, 3.0)
        self.assertLess(ratio, 4.0)
        self._write_path(part, "path_catmull_scripted", rows)
        cam03, verdict = self._cam03(part)
        self.assertEqual(cam03["status"], "pass", cam03)
        self.assertEqual(cam03["detail"], "ok", cam03)

    def test_1b_frame_recortado_50ms_linear_pasa(self):
        """1b: linear a 60 Hz con un solo frame recortado a 50 ms. El paso
        bruto es 3,000 exactos y la mediana del dt baja de 16,667 ms: con
        el criterio de velocidad CAM-03 PASA."""
        part = self._part("hitch_linear")
        rows = _rows_at_times(
            "linear_hud_6s",
            "linear",
            "ypr",
            "linear_hud",
            _times_60hz_un_tiron(50.0, 100),
        )
        ratio = _raw_step_ratio(rows)
        self.assertGreaterEqual(ratio, 2.99)
        self.assertLess(ratio, 3.01)
        self._write_path(part, "path_linear_hud", rows)
        cam03, verdict = self._cam03(part)
        self.assertEqual(cam03["status"], "pass", cam03)
        self.assertEqual(cam03["detail"], "ok", cam03)

    # ---------------------------------------------------------- repros done-when 1c
    def test_1c_salto_real_de_2m_sin_tiron_falla(self):
        """1c: una fila con la posicion desplazada 2 m sin tiron de dt es un
        salto real: FALLA antes y despues (la vista cae por ref_err)."""
        part = self._part("salto_2m")
        rows = self._rows(part, "path_catmull_scripted")
        for row in rows:
            if float(row["dtsum_ms"]) >= 3000.0:
                row["x_m"] += 2.0
                row["eng_x_m"] += 2.0
                break
        self._write_path(part, "path_catmull_scripted", rows)
        cam03, verdict = self._cam03(part)
        self.assertEqual(cam03["status"], "fail", cam03)
        self.assertTrue(
            cam03["detail"].startswith("path_catmull_scripted_ref_err_m="), cam03
        )

    def test_salto_de_velocidad_entre_3x_y_4x_falla(self):
        """Un salto de 3,5x la mediana de velocidad (sin tiron de dt) FALLA
        con speed_over_median; la cota de 3x no se puede subir a 4x."""
        part = self._part("salto_3_5x")
        rows = self._rows(part, "path_catmull_scripted")
        k = 120
        eng = [s_cam_eval._row_pos(row, "eng_") for row in rows]
        # Mismos pasos que juzga CAM-03: vista i+1 frente a vista i para
        # cada fila i con avance de dtsum (aqui todas uniformes).
        steps = [
            s_cam_eval._dist(eng[i + 1], eng[i]) for i in range(1, len(rows) - 1)
        ]
        med = s_cam_eval._median(steps)
        node_k = s_cam_eval._row_pos(rows[k])
        node_prev = s_cam_eval._row_pos(rows[k - 1])
        vec = [node_k[a] - node_prev[a] for a in range(3)]
        norm = s_cam_eval._dist(node_k, node_prev)
        unit = [v / norm for v in vec]
        delta = 2.4 * med
        for a, key in enumerate(("x_m", "y_m", "z_m")):
            rows[k][key] = node_k[a] + delta * unit[a]
        for a, key in enumerate(("eng_x_m", "eng_y_m", "eng_z_m")):
            rows[k + 1][key] = node_k[a] + delta * unit[a]
        self._write_path(part, "path_catmull_scripted", rows)
        cam03, verdict = self._cam03(part)
        self.assertEqual(cam03["status"], "fail", cam03)
        prefix = "path_catmull_scripted_speed_over_median="
        self.assertTrue(cam03["detail"].startswith(prefix), cam03)
        ratio = float(cam03["detail"][len(prefix):])
        self.assertGreater(ratio, 3.0, cam03)
        self.assertLess(ratio, 4.0, cam03)

    # ---------------------------------------------------------- repros done-when 1d/1e
    def test_1d_salto_sin_avance_de_dtsum_falla(self):
        """1d: una fila con el dtsum igual al de la anterior y la camara
        movida 0,05 m: FALLA dtsum_not_increasing."""
        part = self._part("salto_sin_dtsum")
        rows = _insertar_en_hold(
            self._rows(part, "path_catmull_scripted"), 120, 1, (0.05, 0.0, 0.0)
        )
        self._write_path(part, "path_catmull_scripted", rows)
        cam03, verdict = self._cam03(part)
        self.assertEqual(cam03["status"], "fail", cam03)
        self.assertEqual(
            cam03["detail"], "path_catmull_scripted_dtsum_not_increasing", cam03
        )

    def test_sol_p1a_congelacion_sin_reloj_falla(self):
        """P1 de Sol (#68): 100 filas con el dtsum congelado y la camara
        quieta (2 s de congelacion sin hold acreditado): FALLA."""
        part = self._part("congelacion")
        rows = _insertar_en_hold(self._rows(part, "path_catmull_scripted"), 100, 100)
        self._write_path(part, "path_catmull_scripted", rows)
        cam03, verdict = self._cam03(part)
        self.assertEqual(cam03["status"], "fail", cam03)
        self.assertEqual(
            cam03["detail"], "path_catmull_scripted_dtsum_not_increasing", cam03
        )

    def test_sol_p1b_deriva_en_pasos_pequenos_sin_reloj_falla(self):
        """P1 de Sol (#68): con el dtsum congelado, la camara deriva en pasos
        de < 0,01 m hasta 0,45 m y vuelve: FALLA."""
        part = self._part("deriva")
        n = 100
        deltas = [(0.0, 0.009 * min(j, n - j), 0.0) for j in range(n)]
        rows = _insertar_en_hold(
            self._rows(part, "path_catmull_scripted"), 100, n, deltas=deltas
        )
        self._write_path(part, "path_catmull_scripted", rows)
        cam03, verdict = self._cam03(part)
        self.assertEqual(cam03["status"], "fail", cam03)
        self.assertEqual(
            cam03["detail"], "path_catmull_scripted_dtsum_not_increasing", cam03
        )


if __name__ == "__main__":
    unittest.main()
