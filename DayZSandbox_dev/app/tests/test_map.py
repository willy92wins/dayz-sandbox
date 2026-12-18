"""Pruebas de /api/map y /api/map/image en app/backend/server.py."""
import http.client
import json
import shutil
import tempfile
import unittest
from pathlib import Path
import hashlib

from app.backend.server import load_config
from tools.mapa_satelite import encode_png

from . import test_server as ts
from .test_server import AK, FIXTURES, HK
from .test_server_web import cookie_header, login, raw


def raw_bytes(env, method, path, headers=None):
    """Petición HTTP devolviendo (estado, cabeceras, bytes) sin decodificar UTF-8."""
    conn = http.client.HTTPConnection("127.0.0.1", env.port, timeout=10)
    conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    hdrs = list(headers.items()) if isinstance(headers, dict) else list(headers or ())
    if not any(name.lower() == "host" for name, _ in hdrs):
        hdrs.append(("Host", "127.0.0.1:%d" % env.port))
    for name, value in hdrs:
        conn.putheader(name, value)
    conn.endheaders(b"")
    resp = conn.getresponse()
    body = resp.read()
    out_headers = {name: value for name, value in resp.getheaders()}
    conn.close()
    return resp.status, out_headers, body


class TestMapApi(ts.Base):
    def make_map_dir(self, write_json=True, write_png=True):
        d = Path(tempfile.mkdtemp(prefix="dsbx-map-"))
        self.addCleanup(shutil.rmtree, d, True)
        png_bytes = encode_png(4, 4, bytes([30, 60, 90] * 16))
        meta = {
            "world_size_m": 15360,
            "px": 3840,
            "m_per_px": 4,
            "origin": "top-left",
            "source": "prueba",
            "pbo_sha256": "a" * 64,
            "png_sha256": "b" * 64,
        }
        if write_json:
            (d / "chernarus.json").write_text(json.dumps(meta), encoding="utf-8")
        if write_png:
            (d / "chernarus.png").write_bytes(png_bytes)
        self.env.backend.map_dir = str(d)
        return d, meta, png_bytes

    def test_sin_sesion_devuelve_401_y_host_malo_403(self):
        self.make_map_dir()
        for path in ("/api/map", "/api/map/image"):
            st, _hdrs, _text, parsed = raw(self.env, "GET", path)
            self.assertEqual(st, 401, path)
            self.assertEqual(parsed.get("code"), "unauthorized")

            st, _hdrs, _text, parsed = raw(
                self.env,
                "GET",
                path,
                headers={"Cookie": cookie_header(self.env, "inexistente")},
            )
            self.assertEqual(st, 401, path)
            self.assertEqual(parsed.get("code"), "unauthorized")

            st, _hdrs, _text, parsed = raw(
                self.env,
                "GET",
                path,
                headers={"Host": "evil.test", "Authorization": "Bearer " + HK},
            )
            self.assertEqual(st, 403, path)
            self.assertEqual(parsed.get("code"), "forbidden")

    def test_sin_ficheros_devuelve_404_map_missing(self):
        _, _, _, sid, _ = login(self.env)
        hdrs = {"Cookie": cookie_header(self.env, sid)}

        # Sin map_dir configurado
        for path in ("/api/map", "/api/map/image"):
            st, _h, _t, parsed = raw(self.env, "GET", path, headers=hdrs)
            self.assertEqual(st, 404, path)
            self.assertEqual(parsed.get("ok"), False)
            self.assertEqual(parsed.get("code"), "map_missing")
            self.assertIn("python tools/mapa_satelite.py", parsed.get("msg", ""))

        # Falta el PNG
        self.make_map_dir(write_json=True, write_png=False)
        for path in ("/api/map", "/api/map/image"):
            st, _h, _t, parsed = raw(self.env, "GET", path, headers=hdrs)
            self.assertEqual(st, 404, path)
            self.assertEqual(parsed.get("code"), "map_missing")

        # Falta el JSON
        self.make_map_dir(write_json=False, write_png=True)
        for path in ("/api/map", "/api/map/image"):
            st, _h, _t, parsed = raw(self.env, "GET", path, headers=hdrs)
            self.assertEqual(st, 404, path)
            self.assertEqual(parsed.get("code"), "map_missing")

    def test_con_ficheros_devuelve_200_y_bytes_identicos(self):
        _d, meta, png_bytes = self.make_map_dir()
        _, _, _, sid, _ = login(self.env)
        cookie_hdrs = {"Cookie": cookie_header(self.env, sid)}

        st, hdrs, _text, parsed = raw(self.env, "GET", "/api/map", headers=cookie_hdrs)
        self.assertEqual(st, 200)
        self.assertEqual(parsed, meta)
        self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")

        st, hdrs, body = raw_bytes(self.env, "GET", "/api/map/image", headers=cookie_hdrs)
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("Content-Type"), "image/png")
        self.assertEqual(hdrs.get("Cache-Control"), "private, no-cache")
        self.assertEqual(hdrs.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(body, png_bytes)

        # También funciona con Bearer
        st, _h, body_bearer = raw_bytes(
            self.env, "GET", "/api/map/image", headers={"Authorization": "Bearer " + AK}
        )
        self.assertEqual(st, 200)
        self.assertEqual(body_bearer, png_bytes)

    def test_png_versionado_por_etag_y_revalida_tras_regenerar(self):
        d, _meta, png_bytes = self.make_map_dir()
        _, _, _, sid, _ = login(self.env)
        hdrs = {"Cookie": cookie_header(self.env, sid)}

        st, rh, body = raw_bytes(self.env, "GET", "/api/map/image", headers=hdrs)
        self.assertEqual(st, 200)
        etag = rh.get("ETag")
        self.assertEqual(etag, '"' + hashlib.sha256(png_bytes).hexdigest() + '"')
        self.assertEqual(rh.get("Cache-Control"), "private, no-cache")
        self.assertEqual(body, png_bytes)

        # Con el ETag vigente, el navegador revalida y recibe 304 sin cuerpo
        st, rh2, body2 = raw_bytes(
            self.env, "GET", "/api/map/image", headers={**hdrs, "If-None-Match": etag}
        )
        self.assertEqual(st, 304)
        self.assertEqual(rh2.get("ETag"), etag)
        self.assertEqual(body2, b"")

        # Al regenerar el mapa cambia el ETag y la revalidación devuelve el PNG nuevo
        nuevo = encode_png(4, 4, bytes([10, 20, 30] * 16))
        (d / "chernarus.png").write_bytes(nuevo)
        st, rh3, body3 = raw_bytes(
            self.env, "GET", "/api/map/image", headers={**hdrs, "If-None-Match": etag}
        )
        self.assertEqual(st, 200)
        self.assertEqual(body3, nuevo)
        self.assertNotEqual(rh3.get("ETag"), etag)
        self.assertEqual(rh3.get("ETag"), '"' + hashlib.sha256(nuevo).hexdigest() + '"')

    def test_if_none_match_rfc9110_lista_debil_y_asterisco(self):
        d, _meta, png_bytes = self.make_map_dir()
        _, _, _, sid, _ = login(self.env)
        hdrs = {"Cookie": cookie_header(self.env, sid)}

        st, rh, _body = raw_bytes(self.env, "GET", "/api/map/image", headers=hdrs)
        self.assertEqual(st, 200)
        etag = rh["ETag"]

        # Lista separada por comas, comparación débil W/, coma dentro de otro ETag y asterisco -> 304
        for inm in (
            f'"otro", {etag}, "tercero"',
            f"W/{etag}",
            f'"uno,dos", W/{etag}',
            "*",
            " * ",
        ):
            st, rh_m, body_m = raw_bytes(
                self.env, "GET", "/api/map/image", headers={**hdrs, "If-None-Match": inm}
            )
            self.assertEqual(st, 304, f"If-None-Match={inm!r}")
            self.assertEqual(rh_m.get("ETag"), etag)
            self.assertEqual(rh_m.get("Cache-Control"), "private, no-cache")
            self.assertEqual(body_m, b"")

        # Múltiples cabeceras If-None-Match repetidas (RFC 9110 §5.3)
        st, rh_dup, body_dup = raw_bytes(
            self.env,
            "GET",
            "/api/map/image",
            headers=[
                ("Cookie", cookie_header(self.env, sid)),
                ("If-None-Match", '"ninguno"'),
                ("If-None-Match", f"W/{etag}"),
            ],
        )
        self.assertEqual(st, 304)
        self.assertEqual(body_dup, b"")
        self.assertEqual(rh_dup.get("ETag"), etag)

        # No coincidentes o prefijo débil malformado (w/ minúscula) -> 200 con cuerpo completo
        raw_hex = etag.strip('"')
        for inm in (
            '"otro", W/"otro2"',
            f'w/{etag}',
            f'W/ {etag}',
            f'"prefijo,{raw_hex}"',
            "",
            '"otro", *',
            '*, "otro"',
        ):
            st, _rh_n, body_n = raw_bytes(
                self.env, "GET", "/api/map/image", headers={**hdrs, "If-None-Match": inm}
            )
            self.assertEqual(st, 200, f"If-None-Match={inm!r}")
            self.assertEqual(body_n, png_bytes)

        # Si falta el PNG, If-None-Match: * sigue devolviendo 404
        (d / "chernarus.png").unlink()
        st, _h, _t, parsed = raw(
            self.env, "GET", "/api/map/image", headers={**hdrs, "If-None-Match": "*"}
        )
        self.assertEqual(st, 404)
        self.assertEqual(parsed.get("code"), "map_missing")

    def test_csp_de_raiz_no_cambia(self):
        self.make_map_dir()
        web = Path(tempfile.mkdtemp(prefix="dsbx-map-web-"))
        self.addCleanup(shutil.rmtree, web, True)
        (web / "index.html").write_text("<h1>estudio</h1>", encoding="utf-8")
        self.env.backend.web_root = str(web)

        st, hdrs, _text, _parsed = raw(self.env, "GET", "/")
        self.assertEqual(st, 200)
        self.assertEqual(
            hdrs.get("Content-Security-Policy"),
            "default-src 'self'; frame-ancestors 'none'",
        )

    def test_load_config_map_dir_por_defecto_sin_reescribir(self):
        d = Path(tempfile.mkdtemp(prefix="dsbx-cfg-map-"))
        self.addCleanup(shutil.rmtree, d, True)
        cfgp = d / "backend.json"
        original = json.dumps(
            {
                "scene": str(d / "scene.json"),
                "catalog": str(FIXTURES / "catalog-m1.json"),
                "human_key": HK,
                "ai_key": AK,
            }
        )
        cfgp.write_text(original, encoding="utf-8")
        cfg = load_config(str(cfgp))
        self.assertEqual(cfg.get("map_dir"), "data/mapa")
        self.assertEqual(cfgp.read_text(encoding="utf-8"), original)

        nuevo = d / "nuevo.json"
        cfg2 = load_config(str(nuevo))
        self.assertEqual(cfg2.get("map_dir"), "data/mapa")


if __name__ == "__main__":
    unittest.main()
