"""Permiso por sesión para la IA (product-spec I6): apagado por defecto y de quita y pon."""
import select
import socket
import time
import unittest

from app.backend.server import WebServer
from .test_f5_take import AK as TAKE_AK, TakeBase
from .test_server import AK, HK, Base, Sse, fog

GAME = ("/api/apply", "/api/reset", "/api/camera/play", "/api/camera/stop", "/api/camera/free",
        "/api/env/apply", "/api/take/prepare", "/api/take/go", "/api/take/stop", "/api/take/repeat")


class Rafaga(unittest.TestCase):
    def test_una_rafaga_de_conexiones_no_se_rechaza(self):
        # Nadie atiende todavía: solo cuenta la cola. Sin bloqueo, para que Windows no reintente por debajo.
        srv = WebServer(("127.0.0.1", 0), None)
        self.addCleanup(srv.server_close)
        socks = [socket.socket() for _ in range(40)]
        for s in socks:
            self.addCleanup(s.close)
            s.setblocking(False)
            s.connect_ex(srv.server_address)
        time.sleep(0.3)
        ready = select.select([], socks, [], 0)[1]
        self.assertEqual(len(ready), len(socks))


class Permiso(Base):
    def grant(self, on=True, key=HK):
        return self.env.req("POST", "/api/ai/grant", {"granted": on}, key=key)

    def apply(self, key=AK):
        snap = self.env.scene()
        return self.env.req("POST", "/api/apply",
                            {"doc_id": snap["doc_id"], "rev": snap["rev"], "hash": snap["hash"]}, key=key)

    def ai(self):
        return self.env.req("GET", "/api/ai", key=AK)[1]

    def test_apagado_al_arrancar_y_ninguna_orden_pasa(self):
        self.assertEqual(self.ai(), {"ok": True, "granted": False, "paused": False, "ops": []})
        self.assertIs(self.env.req("GET", "/api/coedit")[1]["ai_granted"], False)
        for path in GAME:
            st, r = self.env.req("POST", path, {}, key=AK)
            self.assertEqual((st, r["code"]), (403, "forbidden"), path)
        self.assertEqual(self.env.backend.ops, {})

    def test_la_ia_no_se_lo_da_ni_se_lo_quita(self):
        self.assertEqual(self.grant(key=AK)[0], 403)
        self.assertEqual(self.grant(key=None)[0], 401)
        self.assertFalse(self.env.backend.ai_granted)
        self.grant()
        self.assertEqual(self.grant(False, key=AK)[0], 403)
        self.assertTrue(self.env.backend.ai_granted)

    def test_con_permiso_aplica_y_al_cortarlo_deja_de_poder(self):
        self.assertEqual(self.grant(), (200, {"ok": True, "granted": True}))
        self.assertIs(self.ai()["granted"], True)
        self.assertEqual(self.apply()[0], 200)
        self.assertEqual([op["op_id"] for op in self.ai()["ops"]], list(self.env.backend.ops))
        self.assertEqual(len(self.env.backend.ops), 1)
        self.grant(False)
        st, r = self.apply()
        self.assertEqual((st, r["code"]), (403, "forbidden"))
        self.assertEqual(len(self.env.backend.ops), 1)

    def test_cortarlo_con_la_peticion_a_medias_no_deja_pasar_la_orden(self):
        self.grant()
        real, calls = self.env.backend.denied, []

        def cut_after_first(author, path):
            res = real(author, path)
            calls.append(res)
            self.env.backend.ai_granted = False
            return res

        self.env.backend.denied = cut_after_first
        st, r = self.apply()
        self.assertIsNone(calls[0])  # la primera comprobación sí la dejaba
        self.assertEqual((st, r["code"]), (403, "forbidden"))
        self.assertEqual(self.env.backend.ops, {})

    def test_la_pausa_manda_sobre_el_permiso(self):
        self.grant()
        self.env.req("POST", "/api/ai/pause", {"paused": True})
        st, r = self.apply()
        self.assertEqual((st, r["code"]), (409, "ai_paused"))
        self.assertEqual(self.env.backend.ops, {})
        self.assertEqual(self.apply(key=HK)[0], 200)  # a la persona no la frena

    def test_desconectar_lo_quita_y_no_se_puede_volver_a_dar(self):
        self.grant()
        self.env.req("POST", "/api/ai/disconnect", {})
        self.assertFalse(self.env.backend.ai_granted)
        st, r = self.grant()
        self.assertEqual((st, r["code"]), (409, "ai_disconnected"))
        self.assertFalse(self.env.backend.ai_granted)
        self.assertEqual(self.grant(False)[0], 200)

    def test_lo_que_sigue_siendo_solo_de_la_persona(self):
        self.grant()
        batch = self.env.ops([fog(0.25)], key=AK)[1]["batch"]
        for path, body in (("/api/ai/pause", {"paused": False}), ("/api/ai/disconnect", {}),
                           ("/api/session/ticket", {}), ("/api/profile", {}), ("/api/lease", {"target": "obj-01"}),
                           ("/api/scene/batches/%s/revert" % batch, {"doc_id": "x", "request_id": "y"})):
            st, r = self.env.req("POST", path, body, key=AK)
            self.assertEqual((st, r["code"]), (403, "forbidden"), path)

    def test_cuerpo_malo_y_evento(self):
        for body in ({}, {"granted": 1}, {"granted": "true"}, {"granted": None}):
            self.assertEqual(self.env.req("POST", "/api/ai/grant", body)[0], 400, body)
        self.assertFalse(self.env.backend.ai_granted)
        sse = Sse(self.env, last_id=self.env.backend.seq)
        self.grant()
        self.assertEqual(sse.take(1, "ai.state")[0]["data"], {"paused": False, "granted": True})
        sse.close()


class PermisoEnToma(TakeBase):
    def test_con_una_toma_viva_solo_la_rueda_o_la_para(self):
        tid = self.armed()
        self.assertEqual(self.post("/api/ai/grant", {"granted": True})[0], 200)
        for path in GAME:
            if path in ("/api/take/go", "/api/take/stop"):
                continue
            status, res = self.post(path, {}, key=TAKE_AK)
            self.assertEqual((status, res.get("code")), (409, "take_locked"), path)
        status, res = self.post("/api/take/go", {"take_id": tid}, key=TAKE_AK)
        self.assertEqual(status, 200, res)
        self.wait_take(lambda t: t["state"] in ("rodando", "terminada"), "rodar")

    def test_prepara_una_toma(self):
        self.post("/api/ai/grant", {"granted": True})
        status, res = self.prepare(key=TAKE_AK)
        self.assertEqual(status, 200, res)


if __name__ == "__main__":
    unittest.main()
