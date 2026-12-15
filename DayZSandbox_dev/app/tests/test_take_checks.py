"""Comprobaciones de preparacion en GET /api/take (contrato-preparacion.md)."""
import time
import unittest

from app.tests.test_f2_live import HK
from app.tests.test_f5_take import TakeBase

CHECK_KEYS = ("scene", "marks", "director", "cam")


class T1InWorld(TakeBase):
    def test_in_world_sin_toma(self):
        status, body = self.env.http("GET", "/api/take", key=HK)
        self.assertEqual(status, 200, body)
        self.assertIs(body.get("in_world"), True, body)
        self.assertIsNone(body.get("take"), body)


class T2Pending(TakeBase):
    def test_toma_recien_preparada_todo_pending_y_sin_checks_at(self):
        self.fake.cut_polls("server", 60000)
        self.fake.cut_polls("client", 60000)
        self.addCleanup(self.fake.server.clear_poll_cut)
        self.addCleanup(self.fake.client.clear_poll_cut)
        time.sleep(0.4)
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        status, body = self.env.http("GET", "/api/take", key=HK)
        self.assertEqual(status, 200, body)
        t = body["take"]
        self.assertEqual(t["state"], "preparando", t)
        self.assertEqual(t["checks"], {k: "pending" for k in CHECK_KEYS}, t["checks"])
        self.assertIsNone(t["checks_at"], t)


class T3Ok(TakeBase):
    def test_preparacion_buena_ok_y_checks_at_reciente(self):
        before = int(time.time() * 1000)
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        t = self.wait_state("armada")
        after = int(time.time() * 1000)
        self.assertEqual(t["checks"], {"scene": "ok", "marks": "ok",
                                       "director": "ok", "cam": "ok"}, t["checks"])
        self.assertIsInstance(t["checks_at"], int, t)
        self.assertNotIsInstance(t["checks_at"], bool)
        self.assertGreaterEqual(t["checks_at"], before, (t["checks_at"], before))
        self.assertLessEqual(t["checks_at"], after, (t["checks_at"], after))


class T4BadMarks(TakeBase):
    def test_preparacion_con_bad_marks(self):
        self.fake.take.fail_checks = ["marks"]
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        t = self.wait_state("fallida")
        self.assertEqual(t["reason"], "checks", t)
        self.assertEqual(t["bad"], ["marks"], t)
        checks = t["checks"]
        self.assertEqual(set(checks), set(CHECK_KEYS), checks)
        self.assertEqual(checks["marks"], "bad", checks)
        self.assertEqual((checks["scene"], checks["director"]), ("ok", "ok"), checks)
        self.assertIsInstance(t["checks_at"], int, t)


class T5Terminada(TakeBase):
    def test_toma_terminada_tiene_las_cuatro_en_ok(self):
        tid = self.armed("cam-t")
        status, body = self.post("/api/take/go", {"take_id": tid})
        self.assertEqual(status, 200, body)
        t = self.wait_state("terminada")
        self.assertEqual(t["checks"], {k: "ok" for k in CHECK_KEYS}, t["checks"])
        self.assertIsInstance(t["checks_at"], int, t)


class T6CamNotReady(TakeBase):
    def test_cam_not_ready_deja_cam_bad(self):
        self.fake.cut_polls("client", 60000)
        self.addCleanup(self.fake.client.clear_poll_cut)
        time.sleep(0.4)
        status, body = self.prepare()
        self.assertEqual(status, 200, body)
        self.wait_take(lambda t: t.get("checks_at") is not None, "lectura de take.prepare")
        execute = self.fake.take.execute

        def wrong_ready(role, verb, args):
            res = execute(role, verb, args)
            if verb == "take.cam_load" and res[0] == "done":
                read = dict(res[2])
                read["ready"] = dict(read["ready"], cam_hash="0" * 16)
                return res[0], res[1], read
            return res

        self.fake.take.execute = wrong_ready
        self.fake.client.clear_poll_cut()
        t = self.wait_state("fallida", timeout=10.0)
        self.assertEqual(t["reason"], "cam_not_ready", t)
        checks = t["checks"]
        self.assertEqual(set(checks), set(CHECK_KEYS), checks)
        self.assertEqual(checks["cam"], "bad", checks)
        self.assertEqual((checks["scene"], checks["marks"], checks["director"]),
                         ("ok", "ok", "ok"), checks)
        self.assertIsInstance(t["checks_at"], int, t)


if __name__ == "__main__":
    unittest.main()
