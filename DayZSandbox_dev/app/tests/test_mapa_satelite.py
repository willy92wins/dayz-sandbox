"""Pruebas sintéticas de tools/mapa_satelite.py (sin datos del juego)."""
import hashlib
import io
import json
import shutil
import struct
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tools.mapa_satelite import (
    PAA_DXT1,
    PBO_PRODUCT,
    TILE_MIP_PX,
    TILE_USEFUL_PX,
    decode_dxt1,
    main as cli_main,
    mosaic,
    paa_mip,
    read_pbo,
    stretch_levels,
    write_png,
)
from tools.verificar_mapa import (
    DEFAULT_FIXTURE,
    load_points,
    main as verifier_main,
    verify_map,
)


def _build_pbo(entries, props=None):
    """Construye un PBO mínimo sin compresión para pruebas."""
    header = bytearray()
    if props:
        header += b"\x00"
        header += struct.pack("<5I", PBO_PRODUCT, 0, 0, 0, 0)
        for k, v in props.items():
            header += k.encode("utf-8") + b"\x00" + v.encode("utf-8") + b"\x00"
        header += b"\x00"
    for name, payload in entries:
        header += name.encode("utf-8") + b"\x00"
        header += struct.pack("<5I", 0, len(payload), 0, 0, len(payload))
    header += b"\x00" + struct.pack("<5I", 0, 0, 0, 0, 0)
    body = b"".join(payload for _name, payload in entries)
    return bytes(header) + body


def _build_paa(mips, tags=None, paa_type=PAA_DXT1):
    """Construye un PAA DXT1 sintético.

    `mips` es una lista de (ancho, alto, payload, lzo_flag).
    """
    out = bytearray()
    out += struct.pack("<H", paa_type)
    for tag_name, tag_data in tags or ():
        out += b"GGAT" + tag_name + struct.pack("<I", len(tag_data)) + tag_data
    out += struct.pack("<H", 0)  # paleta vacía
    for w, h, payload, lzo in mips:
        raw_w = w | 0x8000 if lzo else w
        size = len(payload)
        out += struct.pack("<HH", raw_w, h)
        out += bytes((size & 0xFF, (size >> 8) & 0xFF, (size >> 16) & 0xFF))
        out += payload
    out += struct.pack("<HH", 0, 0)
    return bytes(out)


def _decode_png_rgb(png_bytes):
    """Decodifica un PNG RGB 8-bit sin filtro usando solo zlib y struct."""
    assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    pos = 8
    w = h = None
    idat = bytearray()
    while pos < len(png_bytes):
        length = struct.unpack_from(">I", png_bytes, pos)[0]
        ctype = png_bytes[pos + 4 : pos + 8]
        data = png_bytes[pos + 8 : pos + 8 + length]
        crc = struct.unpack_from(">I", png_bytes, pos + 8 + length)[0]
        calc_crc = zlib.crc32(data, zlib.crc32(ctype)) & 0xFFFFFFFF
        assert crc == calc_crc, f"CRC inválido en chunk {ctype!r}"
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, depth, coltype, comp, flt, inter = struct.unpack(">IIBBBBB", data)
            assert (depth, coltype, comp, flt, inter) == (8, 2, 0, 0, 0)
        elif ctype == b"IDAT":
            idat += data
        elif ctype == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    row_bytes = w * 3
    rgb = bytearray()
    stride = row_bytes + 1
    for y in range(h):
        assert raw[y * stride] == 0
        rgb += raw[y * stride + 1 : (y + 1) * stride]
    return w, h, rgb


def _make_tile_with_border(inner_rgb, border_rgb=(255, 0, 255)):
    """Crea una tesela RGB 128x128 con borde de 4 px distinto al interior 120x120."""
    buf = bytearray(TILE_MIP_PX * TILE_MIP_PX * 3)
    for y in range(TILE_MIP_PX):
        for x in range(TILE_MIP_PX):
            is_border = x < 4 or x >= TILE_MIP_PX - 4 or y < 4 or y >= TILE_MIP_PX - 4
            r, g, b = border_rgb if is_border else inner_rgb
            o = (y * TILE_MIP_PX + x) * 3
            buf[o] = r
            buf[o + 1] = g
            buf[o + 2] = b
    return buf


def _solid_cropped_tile(color):
    """Devuelve una tesela ya recortada de 120x120 de un color RGB uniforme."""
    return bytearray(bytes(color) * (TILE_USEFUL_PX * TILE_USEFUL_PX))


SYNTH_PX = 960
SYNTH_LAND = (100, 120, 40)  # B - R = -60 (tierra)
SYNTH_SEA = (20, 80, 140)  # B - R = +120 (mar)


def _make_synthetic_coast_rgb(px=SYNTH_PX):
    """Imagen sintética con la costa de los 6 puntos según la convención declarada.

    Por defecto todo es tierra; para cada punto se pinta mar en su banda de
    costa: al sur (filas mayores) en `coast_ns` y al este (columnas mayores) en
    `coast_ew`.
    """
    points, world = load_points()
    mpp = world / px
    buf = bytearray(bytes(SYNTH_LAND) * (px * px))
    sea = bytes(SYNTH_SEA)
    half_span = 10
    depth = 60

    def paint(x0, x1, y0, y1):
        x0 = max(0, x0)
        x1 = min(px, x1)
        y0 = max(0, y0)
        y1 = min(px, y1)
        if x1 <= x0 or y1 <= y0:
            return
        row = sea * (x1 - x0)
        for y in range(y0, y1):
            o = (y * px + x0) * 3
            buf[o : o + len(row)] = row

    for point in points:
        u = point["certified_x_m"] / mpp
        v = (world - point["certified_z_m"]) / mpp
        ui = int(round(u))
        vi = int(round(v))
        if point["feature_kind"] == "coast_ns":
            paint(ui - half_span, ui + half_span + 1, vi, vi + depth + 1)
        else:
            paint(ui, ui + depth + 1, vi - half_span, vi + half_span + 1)
    return px, buf


def _flip_vertical(px, rgb):
    row_len = px * 3
    out = bytearray(len(rgb))
    for y in range(px):
        src = (px - 1 - y) * row_len
        out[y * row_len : (y + 1) * row_len] = rgb[src : src + row_len]
    return out


def _flip_horizontal(px, rgb):
    row_len = px * 3
    out = bytearray(len(rgb))
    for y in range(px):
        row_start = y * row_len
        for x in range(px):
            src = row_start + (px - 1 - x) * 3
            dst = row_start + x * 3
            out[dst : dst + 3] = rgb[src : src + 3]
    return out


class TestMapaSatelite(unittest.TestCase):
    def test_read_pbo_con_dos_teselas_paa(self):
        mip128_a = b"\x00\xf8\x1f\x00\x00\x00\x00\x00" * (32 * 32)
        mip128_b = b"\xe0\x07\x00\x00\x55\x55\x55\x55" * (32 * 32)
        paa_a = _build_paa(
            [(512, 512, b"lzo512", True), (256, 256, b"lzo256", True), (128, 128, mip128_a, False)],
            tags=[(b"SFFO", b"\x00" * 16)],
        )
        paa_b = _build_paa([(128, 128, mip128_b, False)])
        pbo = _build_pbo(
            [
                (r"Layers\S_000_000_lco.paa", paa_a),
                ("layers/S_001_000_lco.paa", paa_b),
            ],
            props={"prefix": r"dz\worlds\chernarusplus\data"},
        )
        entries = read_pbo(pbo)
        self.assertEqual(set(entries.keys()), {"Layers/S_000_000_lco.paa", "layers/S_001_000_lco.paa"})
        self.assertEqual(entries["Layers/S_000_000_lco.paa"], paa_a)
        self.assertEqual(entries["layers/S_001_000_lco.paa"], paa_b)
        self.assertEqual(paa_mip(entries["Layers/S_000_000_lco.paa"], 128), mip128_a)
        self.assertEqual(paa_mip(entries["layers/S_001_000_lco.paa"], 128), mip128_b)

    def test_paa_mip_encuentra_128_y_rechaza_lzo_o_ausente(self):
        mip128 = bytes(range(256)) * 32  # 8192 bytes
        paa_ok = _build_paa(
            [
                (512, 512, b"\xaa" * 64, True),
                (256, 256, b"\xbb" * 32, True),
                (128, 128, mip128, False),
                (64, 64, b"\xcc" * 2048, False),
            ],
            tags=[(b"CGVA", b"\x10\x20\x30\x40")],
        )
        self.assertEqual(paa_mip(paa_ok, 128), mip128)

        paa_lzo = _build_paa([(128, 128, b"\x01\x02\x03\x04", True)])
        with self.assertRaises(ValueError) as ctx_lzo:
            paa_mip(paa_lzo, 128)
        self.assertIn("LZO", str(ctx_lzo.exception))

        paa_sin_128 = _build_paa([(64, 64, b"\x00" * 2048, False)])
        with self.assertRaises(ValueError) as ctx_missing:
            paa_mip(paa_sin_128, 128)
        self.assertIn("128", str(ctx_missing.exception))

    def test_decode_dxt1_bloque_conocido_4_colores_y_3_colores(self):
        # Modo 4 colores (c0 > c1): c0 = rojo puro (0xF800), c1 = azul puro (0x001F)
        c0 = 0xF800  # (255, 0, 0)
        c1 = 0x001F  # (0, 0, 255)
        # Fila 0: [0, 1, 2, 3], fila 1: [3, 2, 1, 0], fila 2: [0, 0, 1, 1], fila 3: [2, 2, 3, 3]
        indices = [
            0, 1, 2, 3,
            3, 2, 1, 0,
            0, 0, 1, 1,
            2, 2, 3, 3,
        ]
        bits = 0
        for i, idx in enumerate(indices):
            bits |= idx << (2 * i)
        block = struct.pack("<HHI", c0, c1, bits)
        rgb = decode_dxt1(block, 4, 4)
        self.assertEqual(len(rgb), 4 * 4 * 3)
        expected_pal = [
            (255, 0, 0),
            (0, 0, 255),
            ((2 * 255 + 0) // 3, 0, (0 + 255) // 3),  # (170, 0, 85)
            ((255 + 2 * 0) // 3, 0, (0 + 2 * 255) // 3),  # (85, 0, 170)
        ]
        for i, idx in enumerate(indices):
            got = (rgb[i * 3], rgb[i * 3 + 1], rgb[i * 3 + 2])
            self.assertEqual(got, expected_pal[idx], f"pixel {i}")

        # Modo 3 colores + negro (c0 <= c1): c0 = azul (0x001F), c1 = rojo (0xF800)
        block_3c = struct.pack("<HHI", 0x001F, 0xF800, 0 | (1 << 2) | (2 << 4) | (3 << 6))
        rgb_3c = decode_dxt1(block_3c, 4, 4)
        self.assertEqual(tuple(rgb_3c[0:3]), (0, 0, 255))
        self.assertEqual(tuple(rgb_3c[3:6]), (255, 0, 0))
        self.assertEqual(tuple(rgb_3c[6:9]), (127, 0, 127))
        self.assertEqual(tuple(rgb_3c[9:12]), (0, 0, 0))

    def test_mosaic_coloca_en_columna_a_y_fila_b_con_recorte_4px(self):
        colors = {
            (0, 0): (200, 10, 10),
            (1, 0): (10, 200, 10),
            (0, 1): (10, 10, 200),
            (1, 1): (200, 200, 10),
        }
        tiles = {coord: _make_tile_with_border(col) for coord, col in colors.items()}
        out = mosaic(tiles)
        w = 2 * TILE_USEFUL_PX
        h = 2 * TILE_USEFUL_PX
        self.assertEqual(len(out), w * h * 3)

        # Ningún píxel del borde magenta (255, 0, 255) debe sobrevivir al recorte de 4 px
        for i in range(0, len(out), 3):
            self.assertNotEqual((out[i], out[i + 1], out[i + 2]), (255, 0, 255))

        def px_at(x, y):
            o = (y * w + x) * 3
            return (out[o], out[o + 1], out[o + 2])

        # Comprobar esquinas interiores de cada cuadrante (columna a, fila b)
        for (a, b), expected in colors.items():
            x0, y0 = a * TILE_USEFUL_PX, b * TILE_USEFUL_PX
            self.assertEqual(px_at(x0, y0), expected, f"esquina sup-izq de {(a, b)}")
            self.assertEqual(
                px_at(x0 + TILE_USEFUL_PX - 1, y0 + TILE_USEFUL_PX - 1),
                expected,
                f"esquina inf-der de {(a, b)}",
            )

    def test_stretch_levels_estira_oscuro_y_soporta_plano(self):
        # 100 píxeles oscuros con valores 20..119 en R, 10..109 en G, constante 40 en B
        rgb = bytearray()
        for i in range(100):
            rgb += bytes((20 + i, 10 + i, 40))
        stretched = stretch_levels(rgb)
        self.assertEqual(len(stretched), len(rgb))
        self.assertEqual(min(stretched[0::3]), 0)
        self.assertEqual(max(stretched[0::3]), 255)
        self.assertEqual(min(stretched[1::3]), 0)
        self.assertEqual(max(stretched[1::3]), 255)
        # Canal constante no revienta ni se altera
        self.assertEqual(set(stretched[2::3]), {40})

    def test_write_png_decodifica_a_los_mismos_bytes(self):
        d = Path(tempfile.mkdtemp(prefix="dsbx-png-"))
        self.addCleanup(shutil.rmtree, d, True)
        w, h = 7, 5
        rgb = bytearray((i * 37 + 13) % 256 for i in range(w * h * 3))
        out_path = d / "prueba.png"
        write_png(out_path, w, h, rgb)
        png_bytes = out_path.read_bytes()
        dw, dh, drgb = _decode_png_rgb(png_bytes)
        self.assertEqual((dw, dh), (w, h))
        self.assertEqual(drgb, rgb)

    def test_cli_errores_teselas_que_faltan_y_pbo_inexistente(self):
        d = Path(tempfile.mkdtemp(prefix="dsbx-cli-map-"))
        self.addCleanup(shutil.rmtree, d, True)

        # PBO inexistente -> salida != 0 y error en castellano
        err = io.StringIO()
        with redirect_stderr(err):
            rc = cli_main(["--pbo", str(d / "no_existe.pbo"), "--out", str(d / "out")])
        self.assertNotEqual(rc, 0)
        self.assertIn("No se encontró el PBO", err.getvalue())

        # PBO con solo 2 teselas -> salida != 0 y lista las 3 primeras que faltan
        mip128 = b"\x00" * 8192
        paa = _build_paa([(128, 128, mip128, False)])
        pbo_bytes = _build_pbo(
            [
                ("layers/S_000_000_lco.paa", paa),
                ("layers/S_000_001_lco.paa", paa),
            ]
        )
        pbo_path = d / "parcial.pbo"
        pbo_path.write_bytes(pbo_bytes)
        err2 = io.StringIO()
        with redirect_stderr(err2):
            rc2 = cli_main(["--pbo", str(pbo_path), "--out", str(d / "out")])
        self.assertNotEqual(rc2, 0)
        msg = err2.getvalue()
        self.assertIn("layers/s_000_002_lco.paa", msg)
        self.assertIn("layers/s_000_003_lco.paa", msg)
        self.assertIn("layers/s_000_004_lco.paa", msg)


class TestGeorreferenciaMapa(unittest.TestCase):
    """Anti-vacuidad: el verificador distingue orientaciones correctas e invertidas."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dsbx-georref-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_verificador_pasa_con_costa_sintetica_bien_orientada(self):
        px, rgb = _make_synthetic_coast_rgb()
        png = self.tmp / "ok.png"
        write_png(png, px, px, rgb)
        result = verify_map(png)
        self.assertTrue(result["ok"], result)
        self.assertEqual((result["passed"], result["total"]), (6, 6))
        self.assertEqual(
            [r["point_id"] for r in result["points"]],
            ["C1", "C2", "C3", "V1", "V2", "V3"],
        )
        out = io.StringIO()
        with redirect_stdout(out):
            rc = verifier_main(["--png", str(png)])
        self.assertEqual(rc, 0)
        self.assertIn("6/6 puntos OK", out.getvalue())

    def test_verificador_falla_si_la_imagen_se_invierte_verticalmente(self):
        px, rgb = _make_synthetic_coast_rgb()
        png = self.tmp / "vflip.png"
        write_png(png, px, px, _flip_vertical(px, rgb))
        result = verify_map(png)
        self.assertFalse(result["ok"])
        failed = {r["point_id"] for r in result["points"] if not r["passed"]}
        self.assertTrue({"C1", "C2", "C3", "V1", "V2"} <= failed, failed)
        out = io.StringIO()
        with redirect_stdout(out):
            rc = verifier_main(["--png", str(png)])
        self.assertNotEqual(rc, 0)
        self.assertIn("FAIL", out.getvalue())

    def test_verificador_falla_si_se_invierte_horizontalmente_coast_ew(self):
        px, rgb = _make_synthetic_coast_rgb()
        png = self.tmp / "hflip.png"
        write_png(png, px, px, _flip_horizontal(px, rgb))
        result = verify_map(png)
        self.assertFalse(result["ok"])
        v3 = next(r for r in result["points"] if r["point_id"] == "V3")
        self.assertFalse(v3["passed"])
        self.assertFalse(v3["side_ok"])
        self.assertFalse(v3["transition_ok"])
        out = io.StringIO()
        with redirect_stdout(out):
            rc = verifier_main(["--png", str(png)])
        self.assertNotEqual(rc, 0)

    def test_fixture_incompleto_es_error_y_no_da_1_de_1(self):
        base = json.loads(Path(DEFAULT_FIXTURE).read_text(encoding="utf-8"))
        px, rgb = _make_synthetic_coast_rgb()
        png = self.tmp / "ok.png"
        write_png(png, px, px, rgb)

        # Falta un punto certificado (V3): load_points y verify_map fallan
        faltante = self.tmp / "falta_v3.json"
        sin_v3 = dict(base)
        sin_v3["verification_points"] = [
            p for p in base["verification_points"] if p.get("point_id") != "V3"
        ]
        faltante.write_text(json.dumps(sin_v3), encoding="utf-8")
        with self.assertRaises(ValueError) as ctx:
            load_points(faltante)
        self.assertIn("V3", str(ctx.exception))
        err = io.StringIO()
        with redirect_stderr(err):
            rc = verifier_main(["--png", str(png), "--fixture", str(faltante)])
        self.assertNotEqual(rc, 0)
        self.assertIn("V3", err.getvalue())

        # Un solo punto suelto tampoco cuela
        uno = self.tmp / "uno.json"
        uno.write_text(
            json.dumps(
                {
                    "world_size_m": base.get("world_size_m", 15360.0),
                    "calibration_points": [base["calibration_points"][0]],
                    "verification_points": [],
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            load_points(uno)
        err2 = io.StringIO()
        with redirect_stderr(err2):
            rc2 = verifier_main(["--png", str(png), "--fixture", str(uno)])
        self.assertNotEqual(rc2, 0)
        self.assertNotIn("1/1 puntos OK", err2.getvalue())

        # Registro incompleto (sin certified_x_m) es error
        incompleto = self.tmp / "incompleto.json"
        roto = json.loads(json.dumps(base))
        del roto["calibration_points"][0]["certified_x_m"]
        incompleto.write_text(json.dumps(roto), encoding="utf-8")
        with self.assertRaises(ValueError) as ctx2:
            load_points(incompleto)
        self.assertIn("C1", str(ctx2.exception))
        err3 = io.StringIO()
        with redirect_stderr(err3):
            rc3 = verifier_main(["--png", str(png), "--fixture", str(incompleto)])
        self.assertNotEqual(rc3, 0)

    def test_fixture_rechaza_sitios_repetidos_y_desajuste_con_referencia(self):
        base = json.loads(Path(DEFAULT_FIXTURE).read_text(encoding="utf-8"))
        px, rgb = _make_synthetic_coast_rgb()
        png = self.tmp / "ok.png"
        write_png(png, px, px, rgb)

        # Caso 1 (Sol): copiar los datos de C1 bajo los 6 IDs (sin certifying_capture)
        c1 = dict(base["calibration_points"][0])
        repetido_min = {
            "world_size_m": base.get("world_size_m", 15360.0),
            "calibration_points": [
                {**c1, "point_id": pid} for pid in ("C1", "C2", "C3")
            ],
            "verification_points": [
                {**c1, "point_id": pid} for pid in ("V1", "V2", "V3")
            ],
        }
        p_rep = self.tmp / "repetido.json"
        p_rep.write_text(json.dumps(repetido_min), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_points(p_rep)
        err = io.StringIO()
        with redirect_stderr(err):
            rc = verifier_main(["--png", str(png), "--fixture", str(p_rep)])
        self.assertEqual(rc, 2)

        # Caso 2: mismos 6 sitios copiados de C1 con desplazamiento diminuto (1 m)
        cercanos = {
            "world_size_m": base.get("world_size_m", 15360.0),
            "calibration_points": [
                {**c1, "point_id": pid, "certified_x_m": c1["certified_x_m"] + i}
                for i, pid in enumerate(("C1", "C2", "C3"))
            ],
            "verification_points": [
                {
                    **c1,
                    "point_id": pid,
                    "certified_x_m": c1["certified_x_m"] + i + 3,
                    "feature_kind": "coast_ew" if pid == "V3" else "coast_ns",
                }
                for i, pid in enumerate(("V1", "V2", "V3"))
            ],
        }
        p_cerca = self.tmp / "cercanos.json"
        p_cerca.write_text(json.dumps(cercanos), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_points(p_cerca)

        # Caso 3: 6 sitios distintos pero uno no coincide con certifying_capture.patches
        desajuste = json.loads(json.dumps(base))
        desajuste["verification_points"][0]["certified_x_m"] = 5000.0
        p_des = self.tmp / "desajuste.json"
        p_des.write_text(json.dumps(desajuste), encoding="utf-8")
        with self.assertRaises(ValueError) as ctx_des:
            load_points(p_des)
        self.assertIn("V1", str(ctx_des.exception))
        err2 = io.StringIO()
        with redirect_stderr(err2):
            rc2 = verifier_main(["--png", str(png), "--fixture", str(p_des)])
        self.assertEqual(rc2, 2)

        # Caso 4 (Sol, r2): un redondeo de 5 mm frente a la captura está dentro de la
        # tolerancia de QA (0,02 m) y se acepta; 3 cm ya no.
        redondeo = json.loads(json.dumps(base))
        z0 = redondeo["calibration_points"][0]["certified_z_m"]
        redondeo["calibration_points"][0]["certified_z_m"] = round(z0 + 0.005, 3)
        p_red = self.tmp / "redondeo.json"
        p_red.write_text(json.dumps(redondeo), encoding="utf-8")
        load_points(p_red)
        redondeo["calibration_points"][0]["certified_z_m"] = z0 + 0.03
        p_red.write_text(json.dumps(redondeo), encoding="utf-8")
        with self.assertRaises(ValueError):
            load_points(p_red)

    def test_verify_map_lee_el_png_una_sola_vez(self):
        px, rgb = _make_synthetic_coast_rgb()
        png = self.tmp / "ok.png"
        write_png(png, px, px, rgb)
        raw = png.read_bytes()
        original = Path.read_bytes
        calls = []

        def counting_read_bytes(self_path):
            calls.append(str(self_path))
            return original(self_path)

        with mock.patch.object(Path, "read_bytes", counting_read_bytes):
            result = verify_map(png)
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(calls), 1, calls)
        self.assertEqual(result["png_sha256"], hashlib.sha256(raw).hexdigest())

    def test_mosaic_orientacion_norte_arriba_y_este_a_la_derecha(self):
        # Índice (a, b): a = columna oeste->este; b = fila norte->sur.
        # La fila 0 del PNG es el norte (z = world_size_m).
        no = (220, 30, 30)
        ne = (30, 220, 30)
        so = (30, 30, 220)
        se = (220, 220, 30)
        tiles = {
            (0, 0): _solid_cropped_tile(no),
            (31, 0): _solid_cropped_tile(ne),
            (0, 31): _solid_cropped_tile(so),
            (31, 31): _solid_cropped_tile(se),
        }
        out = mosaic(tiles)
        w = 32 * TILE_USEFUL_PX
        h = 32 * TILE_USEFUL_PX
        self.assertEqual(len(out), w * h * 3)

        def px_at(x, y):
            o = (y * w + x) * 3
            return tuple(out[o : o + 3])

        self.assertEqual(px_at(0, 0), no)  # (0,0) arriba a la izquierda = NO
        self.assertEqual(px_at(w - 1, 0), ne)  # (31,0) arriba a la derecha = NE
        self.assertEqual(px_at(0, h - 1), so)  # (0,31) abajo a la izquierda = SO
        self.assertEqual(px_at(w - 1, h - 1), se)  # (31,31) abajo a la derecha = SE
        self.assertEqual(px_at(TILE_USEFUL_PX // 2, 0), no)
        self.assertEqual(px_at(TILE_USEFUL_PX // 2, h - 1), so)
        self.assertEqual(px_at(0, TILE_USEFUL_PX // 2), no)
        self.assertEqual(px_at(w - 1, TILE_USEFUL_PX // 2), ne)

    def test_mosaic_no_invierte_las_filas_dentro_de_la_tesela(self):
        # Tesela asimétrica: fila superior roja, resto azul.
        tile = bytearray()
        for y in range(TILE_USEFUL_PX):
            color = (255, 0, 0) if y == 0 else (0, 0, 255)
            tile += bytes(color) * TILE_USEFUL_PX
        out = mosaic({(0, 0): tile})
        w = TILE_USEFUL_PX
        self.assertEqual(tuple(out[0:3]), (255, 0, 0))
        o = ((TILE_USEFUL_PX - 1) * w) * 3
        self.assertEqual(tuple(out[o : o + 3]), (0, 0, 255))


if __name__ == "__main__":
    unittest.main()
