"""Tests offline de qa/alcance_compara.py (datos sinteticos, sin tocar la evidencia real).

Cubre:
- metricas calculadas a mano sobre ventanas sinteticas (FPS mediana/p5/min, ms por frame
  medio y p95 por intervalo);
- cada motivo de no_comparable (paso ausente, ventana con menos de 55 filas, git_head
  distinto, firma de mods distinta, ventana no terminada);
- alineacion de la CPU del servidor con la ventana del paso en hora del host;
- que invertir A y B cambia el signo de la diferencia;
- codigos de salida 0 / 2 / 3.

Los ficheros sinteticos se construyen aqui segun el formato documentado en
s_perf_eval.py (apartado C del docstring y reconstruccion de ventanas) y se escriben
en directorios temporales. No se copia ningun dato de _datos/.

Ejecutar desde DayZSandbox_dev:
    python -m unittest qa.tests.test_alcance_compara
"""

import contextlib
import csv
import datetime
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import alcance_compara as AC  # noqa: E402


def call_main(argv):
    """main() capturando stdout/stderr para no ensuciar la salida de unittest."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return AC.main(argv)


SIG = "world=chernarusplus;addons_n=52;patches_n=319"
PAGE = 8


def _payload(strs, nums, rows=None):
    return {"str": dict(strs), "num": dict(nums), "ncol": [], "scol": [], "rows": rows or []}


def _event(ev, op_id, t_ms, **kw):
    row = {"ev": ev, "op_id": op_id, "peer": "server", "t_ms": t_ms}
    row.update(kw)
    return row


def _op(events, op_id, verb, t_enq, args, result):
    events.append(_event("enq", op_id, t_enq, verb=verb, args=args))
    events.append(_event("deliver", op_id, t_enq + 1.0, args=args))
    events.append(_event("result", op_id, t_enq + 2.0, result=result))


def _window(step, rows, start_ms, end_ms, *, job, terminal="done"):
    """Eventos enq/deliver/result de un perf_window_start y sus job_read paginados."""
    events = []
    _op(
        events,
        "w-" + job,
        "perf_window_start",
        start_ms - 2.0,
        {
            "sk": ["step_id", "expected_modset_sig"],
            "sv": [step, SIG],
            "nk": ["warmup_ms", "duration_ms", "sample_step_ms"],
            "nv": [30000.0, 60000.0, 1000.0],
            "rows": 0,
            "seq0": 0,
            "ncol": [],
            "scol": [],
            "ncell": [],
            "scell": [],
            "pos": [0, 0, 0],
            "ypr": [0, 0, 0],
            "x": 0.0,
            "y": 0.0,
            "z": 0.0,
            "fog": 0.0,
            "interval_ms": 0,
            "count": 0,
            "client_inst": "",
        },
        {
            "status": "done",
            "reason": "",
            "done_ms": 0.0,
            "frame_done": 1,
            "frame_recv": 1,
            "read": _payload(
                {"job": job, "state": "running", "resource": "perf_sampler", "step_id": step, "modset_sig": SIG},
                {
                    "start_tick_ms": 1000.0,
                    "start_frame": 100000.0,
                    "warmup_ms": 30000.0,
                    "duration_ms": 60000.0,
                    "sample_step_ms": 1000.0,
                    "expected_rows_n": 61.0,
                },
            ),
        },
    )
    pages = [rows[i:i + PAGE] for i in range(0, len(rows), PAGE)]
    if not pages:
        pages = [[]]
    span = end_ms - start_ms
    for p_idx, page in enumerate(pages):
        t = start_ms + (span * (p_idx + 1)) / len(pages)
        state = terminal if p_idx == len(pages) - 1 else "running"
        _op(
            events,
            "r-%s-%d" % (job, p_idx),
            "job_read",
            t - 1.0,
            {
                "sk": ["job"],
                "sv": [job],
                "nk": ["page_n"],
                "nv": [float(p_idx)],
                "rows": 0,
                "seq0": 0,
                "ncol": [],
                "scol": [],
                "ncell": [],
                "scell": [],
                "pos": [0, 0, 0],
                "ypr": [0, 0, 0],
                "x": 0.0,
                "y": 0.0,
                "z": 0.0,
                "fog": 0.0,
                "interval_ms": 0,
                "count": 0,
                "client_inst": "",
            },
            {
                "status": "done",
                "reason": "",
                "done_ms": 0.0,
                "frame_done": 1,
                "frame_recv": 1,
                "read": _payload(
                    {"job": job, "state": state, "reason": "", "resource": "perf_sampler"},
                    {
                        "page_n": float(p_idx),
                        "pages_n": float(len(pages)),
                        "rows_total_n": float(len(rows)),
                        "start_tick_ms": 1000.0,
                        "end_tick_ms": 2000.0,
                    },
                    page,
                ),
            },
        )
    return events


def rows_from_deltas(dframes, dtick=1000.0, dtsums=None, *, frame0=100000.0, tick0=200000.0, dtsum0=0.0):
    """Filas de la tabla a 1 Hz a partir de los incrementos entre filas consecutivas."""
    if dtsums is None:
        dtsums = [float(df) for df in dframes]
    rows = [{"seq_n": 0.0, "frame": frame0, "tick_ms": tick0, "dtsum_ms": dtsum0, "avg_fps": 1000.0}]
    frame, tick, dtsum = frame0, tick0, dtsum0
    for i, (df, dd) in enumerate(zip(dframes, dtsums), start=1):
        frame += df
        tick += dtick
        dtsum += dd
        rows.append({"seq_n": float(i), "frame": frame, "tick_ms": tick, "dtsum_ms": dtsum, "avg_fps": 1000.0})
    return rows


DELTAS_A = [500.0, 500.0, 500.0] + [1000.0] * 52
DELTAS_B = [400.0, 400.0, 400.0] + [800.0] * 52


def manifest(git_head="head-1", pbo="pbo-aaa", started_utc="2026-12-03T05:27:14Z", *, with_started=True):
    body = {
        "schema": "dsbx-qa-manifest/1",
        "id": "S-perf",
        "harness": {"git_head": git_head, "git_dirty": False},
        "identity": {
            "git_head": git_head,
            "build": "diag",
            "pbo_sha256": pbo,
            "probe_stamp": "stamp-1",
            "peer_builds": {"server": "diag", "client": "diag"},
        },
        "ended_utc": "2026-12-03T05:41:57Z",
    }
    if with_started:
        body["started_utc"] = started_utc
    return body


def write_run(root, steps, *, man=None, bridge_extra=None):
    """Crea <root>/manifest.json y <root>/samples/bridge.jsonl con un run sintetico."""
    root = Path(root)
    (root / "samples").mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(json.dumps(man or manifest()), encoding="utf-8")
    events = []
    t = 10000.0
    for step, spec in steps.items():
        rows = spec["rows"]
        start = spec.get("start_ms", t)
        end = spec.get("end_ms", start + 60000.0)
        events.extend(_window(step, rows, start, end, job="job-" + step, terminal=spec.get("terminal", "done")))
        t = end + 5000.0
    if bridge_extra:
        events.extend(bridge_extra)
    with (root / "samples" / "bridge.jsonl").open("w", encoding="utf-8", newline="\n") as fh:
        for ev in events:
            fh.write(json.dumps(ev, sort_keys=True) + "\n")
    return root


def base_steps(variant="a"):
    if variant == "a":
        rows = rows_from_deltas(DELTAS_A, dtsums=[d * 0.5 for d in DELTAS_A])
    else:
        rows = rows_from_deltas(DELTAS_B, dtsums=[d * 1.0 for d in DELTAS_B])
    return {
        "base": {"rows": rows},
        "fixture": {"rows": rows},
        "inc1": {"rows": rows},
        "inc2": {"rows": rows},
    }


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_cmp(self, a_steps, b_steps, *, man_a=None, man_b=None, cpu_a=None, cpu_b=None):
        run_a = write_run(self.root / "run_a", a_steps, man=man_a)
        run_b = write_run(self.root / "run_b", b_steps, man=man_b)
        out = self.root / "out"
        argv = ["--a", str(run_a), "--b", str(run_b), "--out", str(out)]
        if cpu_a is not None:
            argv += ["--cpu-a", str(cpu_a)]
        if cpu_b is not None:
            argv += ["--cpu-b", str(cpu_b)]
        code = call_main(argv)
        data = None
        if (out / "alcance.json").is_file():
            data = json.loads((out / "alcance.json").read_text(encoding="utf-8"))
        return code, data, out


class NumerosTests(_Base):
    def test_metricas_calculadas_a_mano(self):
        code, data, _ = self.run_cmp(base_steps(), base_steps())
        self.assertEqual(code, 0)
        base = data["a"]["pasos"]["base"]
        self.assertEqual(base["filas"], 56)
        self.assertEqual(base["filas_validas"], 55)
        self.assertAlmostEqual(base["fps"]["mediana"], 1000.0, places=6)
        # 3 intervalos a 500 fps y 52 a 1000 fps: p5 = 500 + 0,7 * (1000 - 500) = 850.
        self.assertAlmostEqual(base["fps"]["p5"], 850.0, places=6)
        self.assertAlmostEqual(base["fps"]["min"], 500.0, places=6)
        # dtsum crece 0,5 ms por frame en todos los intervalos.
        self.assertAlmostEqual(base["ms_frame"]["medio"], 0.5, places=6)
        self.assertAlmostEqual(base["ms_frame"]["p95"], 0.5, places=6)
        self.assertTrue(base["cpu"]["disponible"] is False)
        self.assertTrue(base["cpu"]["motivo"])

    def test_diferencia_b_menos_a(self):
        code, data, _ = self.run_cmp(base_steps("a"), base_steps("b"))
        self.assertEqual(code, 0)
        comp = data["comparacion"]["inc2"]
        self.assertEqual(comp["estado"], "comparable")
        # A: 3 intervalos a 500 fps + 52 a 1000 fps y 0,5 ms/frame; B: 400/800 fps y 1,0 ms/frame.
        self.assertAlmostEqual(comp["diferencia"]["fps_mediana"]["abs"], -200.0, places=6)
        self.assertAlmostEqual(comp["diferencia"]["fps_mediana"]["pct"], -20.0, places=6)
        self.assertAlmostEqual(comp["diferencia"]["fps_p5"]["abs"], -170.0, places=6)
        self.assertAlmostEqual(comp["diferencia"]["fps_min"]["abs"], -100.0, places=6)
        self.assertAlmostEqual(comp["diferencia"]["ms_frame_medio"]["abs"], 0.5, places=6)
        self.assertAlmostEqual(comp["diferencia"]["ms_frame_medio"]["pct"], 100.0, places=6)
        self.assertAlmostEqual(comp["diferencia"]["ms_frame_p95"]["abs"], 0.5, places=6)

    def test_invertir_a_y_b_cambia_el_signo(self):
        run_a = write_run(self.root / "run_a", base_steps("a"))
        run_b = write_run(self.root / "run_b", base_steps("b"))
        out_ab = self.root / "out_ab"
        self.assertEqual(call_main(["--a", str(run_a), "--b", str(run_b), "--out", str(out_ab)]), 0)
        data_ab = json.loads((out_ab / "alcance.json").read_text(encoding="utf-8"))
        out_ba = self.root / "out_ba"
        self.assertEqual(call_main(["--a", str(run_b), "--b", str(run_a), "--out", str(out_ba)]), 0)
        data_ba = json.loads((out_ba / "alcance.json").read_text(encoding="utf-8"))
        for step in ("base", "fixture", "inc1", "inc2"):
            ab = data_ab["comparacion"][step]["diferencia"]
            ba = data_ba["comparacion"][step]["diferencia"]
            for metric in ("fps_mediana", "fps_p5", "fps_min", "ms_frame_medio", "ms_frame_p95"):
                self.assertAlmostEqual(ba[metric]["abs"], -ab[metric]["abs"], places=6)
                # El porcentaje es relativo a una base distinta al invertir: lo que
                # tiene que cambiar es el signo, no el modulo.
                self.assertLess(ba[metric]["pct"] * ab[metric]["pct"], 0.0)

    def test_misma_partida_dos_veces_da_cero(self):
        code, data, _ = self.run_cmp(base_steps(), base_steps())
        self.assertEqual(code, 0)
        for step, comp in data["comparacion"].items():
            self.assertEqual(comp["estado"], "comparable")
            for metric in ("fps_mediana", "fps_p5", "fps_min", "ms_frame_medio", "ms_frame_p95"):
                self.assertEqual(comp["diferencia"][metric]["abs"], 0.0)
                self.assertEqual(comp["diferencia"][metric]["pct"], 0.0)


class NoComparableTests(_Base):
    def test_paso_ausente(self):
        steps_b = base_steps()
        del steps_b["inc2"]
        code, data, _ = self.run_cmp(base_steps(), steps_b)
        self.assertEqual(code, 2)
        comp = data["comparacion"]["inc2"]
        self.assertEqual(comp["estado"], "no_comparable")
        self.assertIn("falta el paso", comp["motivo"])
        self.assertEqual(data["comparacion"]["base"]["estado"], "comparable")

    def test_ventana_menos_de_55_filas(self):
        rows_corta = rows_from_deltas([1000.0] * 53)
        steps_a = base_steps()
        steps_a["inc1"] = {"rows": rows_corta}
        code, data, _ = self.run_cmp(steps_a, base_steps())
        self.assertEqual(code, 2)
        comp = data["comparacion"]["inc1"]
        self.assertEqual(comp["estado"], "no_comparable")
        self.assertIn("54", comp["motivo"])
        self.assertIn("55", comp["motivo"])

    def test_git_head_distinto(self):
        code, data, _ = self.run_cmp(base_steps(), base_steps(), man_b=manifest(git_head="head-2"))
        self.assertEqual(code, 2)
        for comp in data["comparacion"].values():
            self.assertEqual(comp["estado"], "no_comparable")
            self.assertIn("git_head", comp["motivo"])

    def test_firma_de_mods_distinta(self):
        code, data, _ = self.run_cmp(base_steps(), base_steps(), man_b=manifest(pbo="pbo-bbb"))
        self.assertEqual(code, 2)
        for comp in data["comparacion"].values():
            self.assertEqual(comp["estado"], "no_comparable")
            self.assertIn("firma de mods", comp["motivo"])

    def test_ventana_no_terminada(self):
        steps_a = base_steps()
        steps_a["fixture"] = {"rows": steps_a["fixture"]["rows"], "terminal": "stopped"}
        code, data, _ = self.run_cmp(steps_a, base_steps())
        self.assertEqual(code, 2)
        comp = data["comparacion"]["fixture"]
        self.assertEqual(comp["estado"], "no_comparable")
        self.assertIn("stopped", comp["motivo"])

    def test_json_sin_nan_ni_infinito(self):
        code, _, out = self.run_cmp(base_steps(), base_steps())
        self.assertEqual(code, 0)
        text = (out / "alcance.json").read_text(encoding="utf-8")
        for bad in ("NaN", "Infinity", "-Infinity"):
            self.assertNotIn(bad, text)


class CpuTests(_Base):
    H0 = "2026-12-03T05:27:14Z"
    START_MS = 10000.0
    END_MS = 70000.0

    def _h0_epoch_ms(self):
        dt = datetime.datetime.fromisoformat(self.H0.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1000)

    def _csv(self, name="cpu.csv", *, rows=None):
        path = self.root / name
        h0 = self._h0_epoch_ms()
        if rows is None:
            rows = []
            for i in range(20):
                epoch = h0 + 5000 * i
                rows.append({
                    "utc_iso": datetime.datetime.fromtimestamp(epoch / 1000, datetime.timezone.utc)
                    .strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (epoch % 1000),
                    "epoch_ms": epoch,
                    "cpu_s": 1.0 + i,
                    "cpu_pct": 10.0 * i,
                    "mem_mb": 100.0 + i,
                })
        with path.open("w", encoding="utf-8", newline="\n") as fh:
            writer = csv.DictWriter(fh, fieldnames=["utc_iso", "epoch_ms", "cpu_s", "cpu_pct", "mem_mb"])
            writer.writeheader()
            for row in rows:
                writer.writerow(row)
        return path

    def _steps(self):
        rows = rows_from_deltas(DELTAS_A, dtsums=[d * 0.5 for d in DELTAS_A])
        pasos = {
            "base": {"rows": rows, "start_ms": self.START_MS, "end_ms": self.END_MS},
            "fixture": {"rows": rows},
            "inc1": {"rows": rows},
            "inc2": {"rows": rows},
        }
        return pasos

    def test_cpu_solo_muestras_dentro_de_la_ventana(self):
        csv_a = self._csv()
        code, data, _ = self.run_cmp(self._steps(), self._steps(), cpu_a=csv_a, cpu_b=csv_a)
        self.assertEqual(code, 0)
        cpu = data["a"]["pasos"]["base"]["cpu"]
        self.assertTrue(cpu["disponible"])
        # Ventana [10000, 70000] ms del host con 1200 ms de margen de ancla:
        # entran las muestras de 15000 a 70000 ms, o sea 12 muestras con 30..140 %.
        self.assertEqual(cpu["muestras"], 12)
        self.assertAlmostEqual(cpu["media"], 85.0, places=6)
        self.assertAlmostEqual(cpu["p95"], 134.5, places=6)
        # La muestra en 10000 ms (20 %) queda fuera por el margen y no contamina.
        self.assertGreater(cpu["media"], 80.0)

    def test_cpu_sin_ancla_en_el_manifest(self):
        man = manifest(with_started=False)
        code, data, _ = self.run_cmp(self._steps(), self._steps(), man_a=man, cpu_a=self._csv())
        self.assertEqual(code, 0)
        cpu = data["a"]["pasos"]["base"]["cpu"]
        self.assertFalse(cpu["disponible"])
        self.assertIsNone(cpu["media"])
        self.assertIn("started_utc", cpu["motivo"])

    def test_cpu_sin_muestras_dentro_de_la_ventana(self):
        h0 = self._h0_epoch_ms()
        fuera = [{
            "utc_iso": "2026-12-03T06:00:00.000Z",
            "epoch_ms": h0 + 3600 * 1000,
            "cpu_s": 1.0,
            "cpu_pct": 99.0,
            "mem_mb": 1.0,
        }]
        code, data, _ = self.run_cmp(self._steps(), self._steps(), cpu_a=self._csv(rows=fuera))
        self.assertEqual(code, 0)
        cpu = data["a"]["pasos"]["base"]["cpu"]
        self.assertFalse(cpu["disponible"])
        self.assertIsNone(cpu["media"])
        self.assertIn("sin muestras", cpu["motivo"])


class UsoTests(_Base):
    def test_sin_argumentos_es_error_de_uso(self):
        self.assertEqual(call_main([]), 3)

    def test_run_inexistente_es_error_de_ficheros(self):
        out = self.root / "out"
        code = call_main(["--a", str(self.root / "no_existe"), "--b", str(self.root / "no_existe"), "--out", str(out)])
        self.assertEqual(code, 3)

    def test_manifest_ilegible_es_error_de_ficheros(self):
        run_a = write_run(self.root / "run_a", base_steps())
        run_b = write_run(self.root / "run_b", base_steps())
        (run_b / "manifest.json").write_text("{ no es json", encoding="utf-8")
        out = self.root / "out"
        self.assertEqual(call_main(["--a", str(run_a), "--b", str(run_b), "--out", str(out)]), 3)


if __name__ == "__main__":
    unittest.main()
