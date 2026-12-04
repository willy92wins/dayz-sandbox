"""#40: la poll del runner se casa con su job_read por el issued_ms registrado, no por una ventana de tiempo.

h_ms es el issued_ms que el runner toma ANTES de encolar (s_perf_run._poll_record, f03_common: bridge.now_ms());
el evento `enq` del registro lleva la hora del bridge al encolar, que con la máquina cargada llega más tarde.
Con la ventana [enq - 5 ms, result + 5 ms] el Auditor vio h_ms=19450.362 en rojo sin fallo real del runner.
"""
import json
import tempfile
import unittest
from pathlib import Path

from tests.test_s_perf_offline import _Register, _register_violations


def _caso(h_ms, issued_ms, enq_t, res_t):
    td = tempfile.TemporaryDirectory()
    ev = Path(td.name)
    samples = ev / "run" / "samples"
    samples.mkdir(parents=True)
    events = [
        {"ev": "enq", "t_ms": enq_t, "op_id": "n-1", "peer": "server", "verb": "job_read"},
        {"ev": "deliver", "t_ms": enq_t + 1.0, "op_id": "n-1"},
        {"ev": "result", "t_ms": res_t, "op_id": "n-1", "result": {"status": "done"}},
    ]
    (samples / "bridge.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    (samples / "step_base_polls.jsonl").write_text(json.dumps({"h_ms": h_ms, "state": "running"}) + "\n",
                                                   encoding="utf-8")
    reg = _Register()
    slot = reg.part("run")
    slot["events"] = events
    slot["orders"] = [{"verb": "job_read", "op_id": "n-1", "issued_ms": issued_ms}]
    return td, _register_violations(ev, reg)


class TestPollCasaPorIssuedMs(unittest.TestCase):
    def test_encolado_tardio_bajo_carga_no_es_violacion(self):
        td, viol = _caso(h_ms=19450.362, issued_ms=19450.362, enq_t=19470.0, res_t=19480.0)
        td.cleanup()
        self.assertEqual(viol, [])

    def test_poll_sin_job_read_real_sigue_en_rojo(self):
        td, viol = _caso(h_ms=19300.0, issued_ms=19450.362, enq_t=19451.0, res_t=19460.0)
        td.cleanup()
        self.assertEqual(len(viol), 1)
        self.assertIn("matches no real job_read", viol[0])

    def test_poll_dentro_de_la_ventana_pero_de_otro_issued_sigue_en_rojo(self):
        td, viol = _caso(h_ms=19455.0, issued_ms=19450.362, enq_t=19451.0, res_t=19460.0)
        td.cleanup()
        self.assertEqual(len(viol), 1)


if __name__ == "__main__":
    unittest.main()
