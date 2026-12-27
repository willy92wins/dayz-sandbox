"""Pruebas del tique de entrada y de /api/status (contrato del encargo, BRIEF.md).

Solo biblioteca estandar. Se arranca el Backend real en un puerto libre (patron de
app/tests/test_server.py: Env con Store temporal, Backend(port=0) y serve_forever en
un hilo) y se le habla por HTTP. Las pruebas de estado con mod usan FakeMod de
app/tests/fake_mod.py contra el Bridge real (patron de app/tests/test_fake_mod.py).
"""
import http.client
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from app.backend.server import Backend, TICKET_TTL_S
from app.backend.store import Store
from app.tests.fake_mod import FakeMod
from app.version import VERSION

ROOT = Path(__file__).resolve().parents[2]  # DayZSandbox_dev/
FIXTURES = ROOT / "fixtures"
HK = "clave-persona-tiquete-1234567890"
AK = "clave-ia-tiquete-0987654321"
PK = "clave-peer-tiquete-abcdef1234567890"
FIELDS_STATUS = {"ok", "version", "server", "client"}


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def advance(self, seconds):
        self.t += float(seconds)


class Env:
    """Backend real en 127.0.0.1 con puerto 0, sobre una escena temporal."""

    def __init__(self, bridge=False, clock=None, **bridge_kwargs):
        self.dir = tempfile.mkdtemp(prefix="dsbx-ticket-")
        try:
            with open(FIXTURES / "catalog-m1.json", encoding="utf-8") as f:
                catalog = json.load(f)
            self.store = Store(os.path.join(self.dir, "scene.json"), catalog)
            self.log = io.StringIO()
            self.has_peer_key = bool(bridge)
            if bridge:
                kw = {"lease_ms": 600, "hold_ms": 150, "retry_ms": 200, "ttl_ms": 4000,
                      "read_retry_ms": (50, 100, 200), "sweep_ms": 50, "enable_sweeper": True}
                kw.update(bridge_kwargs)
                self.backend = Backend(self.store, HK, AK, port=0, log=self.log,
                                       clock=clock if clock is not None else time.monotonic,
                                       bridge_port=0, peer_key=PK, bridge_kwargs=kw)
            else:
                self.backend = Backend(self.store, HK, AK, port=0, log=self.log,
                                       clock=clock if clock is not None else time.monotonic)
        except Exception:
            shutil.rmtree(self.dir, ignore_errors=True)
            raise
        self.port = self.backend.port
        self.thread = threading.Thread(target=self.backend.serve_forever, daemon=True)
        self.thread.start()
        self.responses = []  # (estado, cabeceras, texto) de cada respuesta recibida
        self._closed = False

    def close(self):
        if self._closed:
            return
        self._closed = True
        self.backend.shutdown()
        self.thread.join(timeout=5)
        shutil.rmtree(self.dir, ignore_errors=True)


def raw(env, method, path, body=None, headers=None, raw_body=None):
    """Peticion HTTP sin credencial por defecto. Devuelve (estado, cabeceras, texto, json|None)."""
    conn = http.client.HTTPConnection("127.0.0.1", env.port, timeout=10)
    try:
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        hdrs = dict(headers or {})
        if "Host" not in hdrs:
            hdrs["Host"] = "127.0.0.1:%d" % env.port
        for name, value in hdrs.items():
            conn.putheader(name, value)
        if raw_body is not None:
            data = raw_body
        elif body is not None:
            data = json.dumps(body).encode("utf-8")
        else:
            data = b""
        if method == "POST":
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(len(data)))
        conn.endheaders(data)
        resp = conn.getresponse()
        status = resp.status
        text = resp.read().decode("utf-8")
        out_headers = {}
        for name, value in resp.getheaders():
            out_headers[name] = value
    finally:
        conn.close()
    env.responses.append((status, out_headers, text))
    try:
        parsed = json.loads(text)
    except ValueError:
        parsed = None
    return status, out_headers, text, parsed


def wait_until(fn, timeout=8.0, step=0.02):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        last = fn()
        if last:
            return last
        time.sleep(step)
    return last


class TicketBase(unittest.TestCase):
    with_bridge = False

    def setUp(self):
        self.env = Env(bridge=self.with_bridge)
        self.addCleanup(self.env.close)

    def tearDown(self):
        textos = [text for _st, _h, text in self.env.responses] + [self.env.log.getvalue()]
        secretos = [HK, AK] + ([PK] if self.env.has_peer_key else [])
        for text in textos:
            for secret in secretos:
                self.assertNotIn(secret, text)

    # -- utilidades ---------------------------------------------------------
    def new_ticket(self):
        st, hdrs, text, parsed = raw(self.env, "POST", "/api/session/ticket", {},
                                     headers={"Authorization": "Bearer " + HK})
        self.assertEqual(st, 200, text)
        self.assertTrue(isinstance(parsed, dict) and parsed.get("ok") is True, text)
        ticket = parsed.get("ticket")
        self.assertIsInstance(ticket, str)
        self.assertGreaterEqual(len(ticket), 20)
        return ticket

    def redeem(self, body, headers=None):
        return raw(self.env, "POST", "/api/session", body, headers=headers)

    def sessions_count(self):
        with self.env.backend._sessions_lock:
            return len(self.env.backend.sessions)

    def tickets_count(self):
        with self.env.backend._sessions_lock:
            return len(self.env.backend._tickets)


class CrearTique(TicketBase):
    """Contrato 1: solo la persona (human_key) crea tiques."""

    def test_persona_crea_tique_200(self):
        st, hdrs, text, parsed = raw(self.env, "POST", "/api/session/ticket", {},
                                     headers={"Authorization": "Bearer " + HK})
        self.assertEqual(st, 200, text)
        self.assertEqual(set(parsed.keys()), {"ok", "ticket"})
        self.assertIs(parsed.get("ok"), True)
        ticket = parsed.get("ticket")
        self.assertIsInstance(ticket, str)
        self.assertGreaterEqual(len(ticket), 20)
        self.assertNotIn(ticket, (HK, AK))
        self.assertNotIn("Set-Cookie", hdrs)
        self.assertEqual(self.tickets_count(), 1)
        self.assertEqual(self.sessions_count(), 0)

    def test_ia_403_y_sin_clave_o_clave_mala_401(self):
        before_tickets, before_sessions = self.tickets_count(), self.sessions_count()
        st, hdrs, text, parsed = raw(self.env, "POST", "/api/session/ticket", {},
                                     headers={"Authorization": "Bearer " + AK})
        self.assertEqual(st, 403, text)
        self.assertTrue(isinstance(parsed, dict) and parsed.get("code") == "forbidden", text)
        self.assertNotIn("ticket", parsed)
        self.assertNotIn("Set-Cookie", hdrs)
        sin_clave = [
            None,
            {"Authorization": "Bearer clave-mala"},
            {"Authorization": "Bearer "},
            {"Authorization": "Bearer " + "x" * 64},
        ]
        for headers in sin_clave:
            st, hdrs, text, parsed = raw(self.env, "POST", "/api/session/ticket", {}, headers=headers)
            self.assertEqual(st, 401, "headers=%r -> %s" % (headers, text))
            self.assertTrue(isinstance(parsed, dict) and parsed.get("code") == "unauthorized", text)
            self.assertNotIn("ticket", parsed)
            self.assertNotIn("Set-Cookie", hdrs)
        self.assertEqual(self.tickets_count(), before_tickets)
        self.assertEqual(self.sessions_count(), before_sessions)


class UnSoloUso(TicketBase):
    """Contratos 2 y 3: un tique abre sesion una vez, tambien en carrera."""

    def test_tique_abre_sesion_una_sola_vez(self):
        ticket = self.new_ticket()
        before = self.sessions_count()
        st, hdrs, text, parsed = self.redeem({"ticket": ticket})
        self.assertEqual(st, 200, text)
        self.assertEqual(set(parsed.keys()), {"ok", "csrf"})
        self.assertIs(parsed.get("ok"), True)
        csrf = parsed.get("csrf")
        self.assertTrue(isinstance(csrf, str) and len(csrf) >= 20, text)
        cookie = hdrs.get("Set-Cookie", "")
        self.assertTrue(cookie.startswith("dsbx_session_%d=" % self.env.port), cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertEqual(self.sessions_count(), before + 1)
        sid_cookie = cookie.split(";")[0]
        # La cookie sirve en una ruta autenticada como persona (solo la persona lee /api/coedit).
        st, hdrs2, text2, parsed2 = raw(self.env, "GET", "/api/coedit",
                                        headers={"Cookie": sid_cookie})
        self.assertEqual(st, 200, text2)
        self.assertIs(parsed2.get("ok"), True)
        st, _, text3, parsed3 = raw(self.env, "GET", "/api/scene", headers={"Cookie": sid_cookie})
        self.assertEqual(st, 200, text3)
        self.assertIn("doc", parsed3)
        # La segunda vez: 401, sin cookie y sin sesion nueva.
        st, hdrs3, text4, parsed4 = self.redeem({"ticket": ticket})
        self.assertEqual(st, 401, text4)
        self.assertTrue(isinstance(parsed4, dict) and parsed4.get("code") == "unauthorized", text4)
        self.assertNotIn("Set-Cookie", hdrs3)
        self.assertEqual(self.sessions_count(), before + 1)

    def test_dos_canjes_simultaneos_exactamente_uno_gana(self):
        n = 4
        for ronda in range(12):
            ticket = self.new_ticket()
            before = self.sessions_count()
            barrier = threading.Barrier(n)
            out = [None] * n

            def worker(i, ticket=ticket, barrier=barrier, out=out):
                try:
                    barrier.wait(timeout=10)
                    out[i] = self.redeem({"ticket": ticket})
                except Exception as exc:  # se reporta como fallo de la ronda
                    out[i] = ("error", {}, repr(exc), None)

            hilos = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
            for h in hilos:
                h.start()
            for h in hilos:
                h.join(timeout=15)
            self.assertTrue(all(o is not None and o[0] != "error" for o in out),
                            "ronda %d: %r" % (ronda, out))
            estados = [o[0] for o in out]
            self.assertEqual(estados.count(200), 1, "ronda %d: %r" % (ronda, estados))
            self.assertEqual(estados.count(401), n - 1, "ronda %d: %r" % (ronda, estados))
            for st, hdrs, text, _parsed in out:
                if st == 200:
                    self.assertIn("Set-Cookie", hdrs, "ronda %d" % ronda)
                else:
                    self.assertNotIn("Set-Cookie", hdrs, "ronda %d: %s" % (ronda, text))
            self.assertEqual(self.sessions_count(), before + 1, "ronda %d" % ronda)


class Caducidad(TicketBase):
    """Contrato 4: caduca pasado TICKET_TTL_S; justo antes vale. Reloj simulado, sin dormir."""

    def setUp(self):
        super().setUp()
        self.clock = FakeClock(1000.0)
        patcher = mock.patch.object(self.env.backend, "clock", self.clock)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_justo_antes_vale_y_pasado_ttl_da_401(self):
        t1 = self.new_ticket()
        self.clock.advance(TICKET_TTL_S - 0.001)
        st, hdrs, text, parsed = self.redeem({"ticket": t1})
        self.assertEqual(st, 200, "justo antes de TICKET_TTL_S deberia valer: %s" % text)
        self.assertIn("Set-Cookie", hdrs)

        t2 = self.new_ticket()
        before = self.sessions_count()
        self.clock.advance(TICKET_TTL_S + 0.001)
        st, hdrs, text, parsed = self.redeem({"ticket": t2})
        self.assertEqual(st, 401, "pasado TICKET_TTL_S deberia dar 401: %s" % text)
        self.assertTrue(isinstance(parsed, dict) and parsed.get("code") == "unauthorized", text)
        self.assertNotIn("Set-Cookie", hdrs)
        self.assertEqual(self.sessions_count(), before)


class TiquesBasura(TicketBase):
    """Contrato 5: tique malo, vacio, de otro tipo, larguisimo o no ASCII da 4xx, nunca 500 ni sesion."""

    def test_tiques_invalidos_dan_4xx_nunca_500_ni_sesion(self):
        before_sessions, before_tickets = self.sessions_count(), self.tickets_count()
        casos = [
            ("tique-que-no-existe", "malo"),
            ("", "vacio"),
            ("   ", "espacios"),
            (0, "numero"),
            (123, "numero"),
            (-1, "numero negativo"),
            (1.5, "decimal"),
            (True, "booleano"),
            (False, "booleano"),
            (None, "null"),
            ([], "lista vacia"),
            (["tique"], "lista"),
            ({}, "objeto vacio"),
            ({"ticket": "anidado"}, "objeto"),
            ("x" * 300000, "larguisimo"),
            ("tiqu\u00e9-\u00f1-\u20ac-\U0001f600-\u2028", "no ASCII"),
            ("\ud800", "sustituto aislado"),
            ("\udfff", "sustituto aislado"),
            ("a" * 5000 + "\n\r\t ", "basura larga"),
        ]
        for ticket, nombre in casos:
            st, hdrs, text, parsed = self.redeem({"ticket": ticket})
            muestra = ticket[:30] if isinstance(ticket, str) else ticket
            self.assertTrue(400 <= st < 500, "%s (%r): estado %s %s" % (nombre, muestra, st, text))
            self.assertNotEqual(st, 500)
            self.assertTrue(isinstance(parsed, dict) and parsed.get("ok") is False, text)
            self.assertNotIn("Set-Cookie", hdrs, nombre)
        # UTF-8 crudo en el cable (sin escapar) y cuerpos que no son un objeto JSON.
        crudos = [
            json.dumps({"ticket": "tiqu\u00e9-\u00f1-\u20ac-\U0001f600"}, ensure_ascii=False).encode("utf-8"),
            b"null",
            b"[1, 2]",
            b'"solo texto"',
            b"123",
            b"true",
            b"{no es json",
            b"\xff\xfe\x00",
            b"",
        ]
        for raw_body in crudos:
            st, hdrs, text, parsed = raw(self.env, "POST", "/api/session", raw_body=raw_body)
            self.assertTrue(400 <= st < 500, "cuerpo %r: estado %s %s" % (raw_body[:30], st, text))
            self.assertNotIn("Set-Cookie", hdrs)
        # Tambien sin campo ticket o con solo otras claves.
        for body in ({}, {"otra": "cosa"}, {"ticket": ""}):
            st, hdrs, text, parsed = self.redeem(body)
            self.assertTrue(400 <= st < 500, "%r: estado %s %s" % (body, st, text))
            self.assertNotIn("Set-Cookie", hdrs)
        self.assertEqual(self.sessions_count(), before_sessions)
        self.assertEqual(self.tickets_count(), before_tickets)


class SeparacionCredenciales(TicketBase):
    """Contratos 6, 7 y 8. Con bridge configurado para que peer_key sea una clave real del sistema."""

    with_bridge = True

    def test_tique_no_sirve_como_clave_bearer(self):
        ticket = self.new_ticket()
        for path in ("/api/scene", "/api/status", "/api/coedit"):
            st, hdrs, text, parsed = raw(self.env, "GET", path,
                                         headers={"Authorization": "Bearer " + ticket})
            self.assertEqual(st, 401, "%s -> %s" % (path, text))
            self.assertTrue(isinstance(parsed, dict) and parsed.get("code") == "unauthorized", text)
        snap = self.env.store.snapshot()
        st, hdrs, text, parsed = raw(self.env, "POST", "/api/apply",
                                     {"doc_id": snap["doc_id"], "rev": snap["rev"], "hash": snap["hash"]},
                                     headers={"Authorization": "Bearer " + ticket})
        self.assertEqual(st, 401, text)
        self.assertEqual(self.env.backend.ops, {})

    def test_claves_no_sirven_como_tique(self):
        before = self.sessions_count()
        for nombre, clave in (("human_key", HK), ("ai_key", AK), ("peer_key", PK)):
            st, hdrs, text, parsed = self.redeem({"ticket": clave})
            self.assertEqual(st, 401, "%s como tique -> %s" % (nombre, text))
            self.assertTrue(isinstance(parsed, dict) and parsed.get("code") == "unauthorized", text)
            self.assertNotIn("Set-Cookie", hdrs, nombre)
        self.assertEqual(self.sessions_count(), before)

    def test_key_y_ticket_a_la_vez_con_uno_invalido_no_abre_sesion(self):
        casos = [
            ({"key": HK, "ticket": "tique-que-no-existe"}, "key buena, ticket invalido"),
            ({"key": "clave-mala", "ticket": self.new_ticket()}, "key invalida, ticket valido"),
            ({"key": AK, "ticket": self.new_ticket()}, "ai_key, ticket valido"),
            ({"key": PK, "ticket": self.new_ticket()}, "peer_key, ticket valido"),
            ({"key": "clave-mala", "ticket": "tique-malo"}, "los dos invalidos"),
        ]
        for body, nombre in casos:
            with self.subTest(nombre):
                before = self.sessions_count()
                st, hdrs, text, parsed = self.redeem(body)
                self.assertTrue(400 <= st < 500, "%s: estado %s %s" % (nombre, st, text))
                self.assertNotIn("Set-Cookie", hdrs, nombre)
                self.assertEqual(self.sessions_count(), before, nombre)

    def test_entrar_con_key_sigue_igual_que_antes_del_tique(self):
        # {"key": human_key} sigue abriendo sesion.
        before = self.sessions_count()
        st, hdrs, text, parsed = self.redeem({"key": HK})
        self.assertEqual(st, 200, text)
        self.assertEqual(set(parsed.keys()), {"ok", "csrf"})
        cookie = hdrs.get("Set-Cookie", "")
        self.assertTrue(cookie.startswith("dsbx_session_%d=" % self.env.port), cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertIn("Path=/", cookie)
        self.assertEqual(self.sessions_count(), before + 1)
        sid_cookie = cookie.split(";")[0]
        st, _, text2, parsed2 = raw(self.env, "GET", "/api/session", headers={"Cookie": sid_cookie})
        self.assertEqual(st, 200, text2)
        self.assertEqual(parsed2, {"ok": True})
        # Con ai_key y peer_key, igual que en los tests vecinos: 401 sin cookie ni sesion.
        for nombre, clave in (("ai_key", AK), ("peer_key", PK)):
            st, hdrs, text, parsed = self.redeem({"key": clave})
            self.assertEqual(st, 401, "%s -> %s" % (nombre, text))
            self.assertTrue(isinstance(parsed, dict) and parsed.get("code") == "unauthorized", text)
            self.assertNotIn("Set-Cookie", hdrs, nombre)
        self.assertEqual(self.sessions_count(), before + 1)


class Estado(TicketBase):
    """Contrato 9: /api/status."""

    with_bridge = True

    def status(self, headers=None):
        return raw(self.env, "GET", "/api/status", headers=headers)

    def assert_forma(self, parsed, text):
        self.assertTrue(isinstance(parsed, dict), text)
        self.assertEqual(set(parsed.keys()), FIELDS_STATUS, text)
        self.assertIs(parsed.get("ok"), True, text)
        self.assertEqual(parsed.get("version"), VERSION, text)
        self.assertIsInstance(parsed.get("server"), bool, text)
        self.assertIsInstance(parsed.get("client"), bool, text)

    def test_status_sin_autenticar_401(self):
        st, hdrs, text, parsed = self.status()
        self.assertEqual(st, 401, text)
        self.assertTrue(isinstance(parsed, dict) and parsed.get("code") == "unauthorized", text)
        self.assertNotIn("version", parsed)
        for headers in ({"Authorization": "Bearer clave-mala"}, {"Cookie": "dsbx_session_%d=no-existe" % self.env.port}):
            st, hdrs, text, parsed = self.status(headers)
            self.assertEqual(st, 401, "%r -> %s" % (headers, text))
        self.assertEqual(self.env.responses[-1][1].get("Set-Cookie"), None)

    def test_status_autenticado_exacto_sin_mod(self):
        st, hdrs, text, parsed = self.status({"Authorization": "Bearer " + HK})
        self.assertEqual(st, 200, text)
        self.assert_forma(parsed, text)
        self.assertIs(parsed.get("server"), False, text)
        self.assertIs(parsed.get("client"), False, text)
        # Tambien con cookie de persona.
        ticket = self.new_ticket()
        st, hdrs, text, parsed = self.redeem({"ticket": ticket})
        self.assertEqual(st, 200, text)
        sid_cookie = hdrs.get("Set-Cookie", "").split(";")[0]
        st, hdrs, text, parsed = self.status({"Cookie": sid_cookie})
        self.assertEqual(st, 200, text)
        self.assert_forma(parsed, text)
        self.assertIs(parsed.get("server"), False, text)
        self.assertIs(parsed.get("client"), False, text)

    def test_status_con_fakemod_conectado_y_al_perderlo(self):
        bridge = self.env.backend.bridge
        self.assertIsNotNone(bridge)
        fake = FakeMod("http://127.0.0.1:%d" % bridge.port, PK,
                       maintenance_ms=20, result_retry_ms=(30, 60, 90))
        self.addCleanup(fake.close)
        self.assertTrue(fake.wait_ready(timeout=15), "el mod falso no reconcilio")
        self.assertTrue(wait_until(lambda: bridge.reconciled, timeout=5), "el bridge no reconcilio")

        st, hdrs, text, parsed = self.status({"Authorization": "Bearer " + HK})
        self.assertEqual(st, 200, text)
        self.assert_forma(parsed, text)
        self.assertIs(parsed.get("server"), True, text)
        self.assertIs(parsed.get("client"), True, text)

        # El cliente se cierra sin avisar y el servidor sigue: solo se apaga el cliente.
        with bridge.lock:
            cli = bridge.peers["client"]
            antes = (cli["last_poll_mono"], cli["inflight"])
            cli["last_poll_mono"] -= bridge.lease_ms / 1000.0 + 1
            cli["inflight"] = 0
            st_ = self.env.backend.status()
            cli["last_poll_mono"], cli["inflight"] = antes
        self.assertEqual((st_["server"], st_["client"]), (True, False))

        fake.close()

        def perdido():
            st, _h, text, parsed = self.status({"Authorization": "Bearer " + HK})
            return st == 200 and parsed.get("server") is False and parsed.get("client") is False

        self.assertTrue(wait_until(perdido, timeout=10.0),
                        "status no vuelve a False al perder el mod: %r" % (self.status(
                            {"Authorization": "Bearer " + HK})[3],))


class Secretos(TicketBase):
    """Contrato 10: ni el tique ni las claves salen en respuestas de error ni en la salida del servidor."""

    with_bridge = True

    def test_ni_tique_ni_claves_en_errores_ni_en_log(self):
        tique = self.new_ticket()
        tique_sin_usar = self.new_ticket()
        # Errores variados con el tique y con las claves de por medio.
        raw(self.env, "GET", "/api/scene", headers={"Authorization": "Bearer " + tique})
        raw(self.env, "GET", "/api/status", headers={"Authorization": "Bearer " + tique})
        raw(self.env, "POST", "/api/apply", {"doc_id": "x", "rev": 0, "hash": "0" * 64},
            headers={"Authorization": "Bearer " + tique})
        self.redeem({"ticket": tique_sin_usar + "x"})
        self.redeem({"ticket": HK})
        self.redeem({"ticket": AK})
        self.redeem({"ticket": PK})
        self.redeem({"ticket": 12345})
        raw(self.env, "POST", "/api/session/ticket", {},
            headers={"Authorization": "Bearer " + AK})
        raw(self.env, "POST", "/api/session/ticket", {}, headers={"Authorization": "Bearer " + tique})
        raw(self.env, "POST", "/api/session", raw_body=b"{no es json " + tique.encode("utf-8"))
        # Y un canje bueno, para que el tique pase por el servidor de punta a punta.
        st, hdrs, text, parsed = self.redeem({"ticket": tique})
        self.assertEqual(st, 200, text)
        # Un canje del tique ya gastado y otro bueno fallido no deben filtrar nada.
        self.redeem({"ticket": tique})

        errores = [(st, text) for st, _h, text in self.env.responses if st >= 400]
        self.assertGreater(len(errores), 5, "hacen falta respuestas de error de verdad")
        log = self.env.log.getvalue()
        self.assertTrue(log, "el servidor no escribio log")
        for st, text in errores:
            for secreto in (tique, tique_sin_usar, HK, AK, PK):
                self.assertNotIn(secreto, text, "secreto en respuesta %s: %s" % (st, text))
        for secreto in (tique, tique_sin_usar, HK, AK, PK):
            self.assertNotIn(secreto, log, "secreto en la salida del servidor")


if __name__ == "__main__":
    unittest.main()
