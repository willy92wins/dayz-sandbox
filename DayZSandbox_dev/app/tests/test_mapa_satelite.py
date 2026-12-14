"""Pruebas sintéticas de tools/mapa_satelite.py (sin datos del juego)."""
import io
import shutil
import struct
import tempfile
import unittest
import zlib
from contextlib import redirect_stderr
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
