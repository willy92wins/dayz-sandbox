"""Generador local del mapa satélite 2D de Chernarus (solo biblioteca estándar).

Uso, desde DayZSandbox_dev/:
    python tools/mapa_satelite.py [--pbo RUTA] [--out DIR] [--world MUNDO] [--world-size M]

Lee las teselas satélite (`layers/S_AAA_BBB_lco.paa`) del PBO local de DayZ,
decodifica el mipmap 128x128 DXT1 sin comprimir, recorta 4 px de solape por lado
(120x120 útil -> mosaico 3840x3840 a 4 m/px), estira niveles por canal (percentiles
1 y 99) y escribe `chernarus.png` y `chernarus.json`. Con `--world <mundo>` escribe
`<mundo>.png|json` y, si el mundo no es chernarusplus, deduce la rejilla del PBO.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import sys
import zlib
from collections import Counter
from pathlib import Path

DEFAULT_PBO = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\DayZ\Addons\worlds_chernarusplus_data.pbo"
)
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "mapa"

PBO_PRODUCT = 0x56657273  # "Vers"
PAA_DXT1 = 0xFF01
WORLD_SIZE_M = 15360
GRID_SIZE = 32
TILE_MIP_PX = 128
TILE_CROP_PX = 4
TILE_USEFUL_PX = TILE_MIP_PX - 2 * TILE_CROP_PX  # 120
MOSAIC_PX = GRID_SIZE * TILE_USEFUL_PX  # 3840
M_PER_PX = WORLD_SIZE_M // MOSAIC_PX  # 4
WORLD_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
TILE_RE = re.compile(r"^layers/s_(\d{3})_(\d{3})_lco\.paa$")

_R5_LUT = tuple((i << 3) | (i >> 2) for i in range(32))
_G6_LUT = tuple((i << 2) | (i >> 4) for i in range(64))


def read_pbo(data: bytes) -> dict[str, bytes]:
    """Lee los bytes de un PBO sin compresión y devuelve {ruta_con_/: bytes}."""
    raw = bytes(data)
    i = 0
    entries: list[tuple[str, int]] = []

    def cstr(pos: int) -> tuple[str, int]:
        end = raw.find(b"\x00", pos)
        if end < 0:
            raise ValueError("Cabeceras del PBO sin terminar")
        return raw[pos:end].decode("utf-8"), end + 1

    try:
        while True:
            name, i = cstr(i)
            method, _orig, _res, _ts, size = struct.unpack_from("<5I", raw, i)
            i += 20
            if name == "" and method == PBO_PRODUCT:
                while True:
                    k, i = cstr(i)
                    if not k:
                        break
                    _v, i = cstr(i)
                continue
            if name == "":
                break
            if method != 0:
                raise ValueError(f"Entrada comprimida o desconocida en el PBO: {name}")
            entries.append((name, size))
    except (struct.error, UnicodeDecodeError) as exc:
        raise ValueError(f"Cabeceras del PBO rotas: {exc}") from exc

    files: dict[str, bytes] = {}
    offset = i
    total = len(raw)
    for name, size in entries:
        if offset + size > total:
            raise ValueError(f"PBO truncado en {name}")
        key = name.replace("\\", "/")
        if key in files:
            raise ValueError(f"Entrada duplicada en el PBO: {key}")
        files[key] = raw[offset : offset + size]
        offset += size
    return files


def paa_mip(data: bytes, width: int) -> bytes:
    """Devuelve los datos DXT1 sin comprimir del mipmap del ancho pedido."""
    raw = bytes(data)
    n = len(raw)
    if n < 4:
        raise ValueError("Fichero PAA demasiado corto")
    paa_type = struct.unpack_from("<H", raw, 0)[0]
    if paa_type != PAA_DXT1:
        raise ValueError(
            f"Tipo PAA no soportado: 0x{paa_type:04X} (se esperaba DXT1 0x{PAA_DXT1:04X})"
        )

    pos = 2
    while pos + 4 <= n and raw[pos : pos + 4] == b"GGAT":
        if pos + 12 > n:
            raise ValueError("Cabecera de tag PAA truncada")
        tag_size = struct.unpack_from("<I", raw, pos + 8)[0]
        pos += 12 + tag_size
        if pos > n:
            raise ValueError("Datos de tag PAA truncados")

    if pos + 2 > n:
        raise ValueError("Falta la longitud de paleta en el PAA")
    palette_count = struct.unpack_from("<H", raw, pos)[0]
    pos += 2 + palette_count * 3
    if pos > n:
        raise ValueError("Paleta PAA truncada")

    while pos + 4 <= n:
        raw_w, h = struct.unpack_from("<HH", raw, pos)
        pos += 4
        if raw_w == 0 and h == 0:
            break
        if raw_w == 0:
            break
        if pos + 3 > n:
            raise ValueError("Cabecera de mipmap PAA truncada")
        size = raw[pos] | (raw[pos + 1] << 8) | (raw[pos + 2] << 16)
        pos += 3
        if size == 0:
            break
        if pos + size > n:
            raise ValueError("Datos de mipmap PAA truncados")
        mip_data = raw[pos : pos + size]
        pos += size

        lzo = bool(raw_w & 0x8000)
        real_w = raw_w & 0x7FFF
        if real_w == width:
            if lzo:
                raise ValueError(
                    f"El mipmap de ancho {width} está comprimido con LZO (no soportado)"
                )
            expected = max(1, (real_w + 3) // 4) * max(1, (h + 3) // 4) * 8
            if len(mip_data) != expected:
                raise ValueError(
                    f"El mipmap {real_w}x{h} tiene {len(mip_data)} bytes; "
                    f"se esperaban {expected} bytes DXT1"
                )
            return mip_data

    raise ValueError(f"No se encontró el mipmap de ancho {width} en el PAA")


def decode_dxt1(data: bytes, w: int, h: int) -> bytearray:
    """Decodifica datos DXT1 (BC1) a un bytearray RGB de tamaño w*h*3."""
    if w <= 0 or h <= 0:
        raise ValueError(f"Dimensiones inválidas para DXT1: {w}x{h}")
    bw = (w + 3) // 4
    bh = (h + 3) // 4
    need = bw * bh * 8
    if len(data) < need:
        raise ValueError(
            f"Datos DXT1 insuficientes para {w}x{h}: {len(data)} < {need} bytes"
        )

    out = bytearray(w * h * 3)
    row_stride = w * 3
    r5_lut = _R5_LUT
    g6_lut = _G6_LUT
    full_blocks = (w % 4 == 0) and (h % 4 == 0)
    unpack_iter = struct.iter_unpack("<HHI", memoryview(data)[:need])

    if full_blocks:
        for by in range(bh):
            base_row_off = by * 4 * row_stride
            for bx in range(bw):
                c0, c1, bits = next(unpack_iter)
                r0 = r5_lut[(c0 >> 11) & 0x1F]
                g0 = g6_lut[(c0 >> 5) & 0x3F]
                b0 = r5_lut[c0 & 0x1F]
                r1 = r5_lut[(c1 >> 11) & 0x1F]
                g1 = g6_lut[(c1 >> 5) & 0x3F]
                b1 = r5_lut[c1 & 0x1F]
                if c0 > c1:
                    pal = (
                        bytes((r0, g0, b0)),
                        bytes((r1, g1, b1)),
                        bytes(((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3)),
                        bytes(((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3)),
                    )
                else:
                    pal = (
                        bytes((r0, g0, b0)),
                        bytes((r1, g1, b1)),
                        bytes(((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2)),
                        b"\x00\x00\x00",
                    )

                o = base_row_off + bx * 12
                out[o : o + 12] = (
                    pal[bits & 3]
                    + pal[(bits >> 2) & 3]
                    + pal[(bits >> 4) & 3]
                    + pal[(bits >> 6) & 3]
                )
                o += row_stride
                out[o : o + 12] = (
                    pal[(bits >> 8) & 3]
                    + pal[(bits >> 10) & 3]
                    + pal[(bits >> 12) & 3]
                    + pal[(bits >> 14) & 3]
                )
                o += row_stride
                out[o : o + 12] = (
                    pal[(bits >> 16) & 3]
                    + pal[(bits >> 18) & 3]
                    + pal[(bits >> 20) & 3]
                    + pal[(bits >> 22) & 3]
                )
                o += row_stride
                out[o : o + 12] = (
                    pal[(bits >> 24) & 3]
                    + pal[(bits >> 26) & 3]
                    + pal[(bits >> 28) & 3]
                    + pal[(bits >> 30) & 3]
                )
        return out

    for by in range(bh):
        for bx in range(bw):
            c0, c1, bits = next(unpack_iter)
            r0 = r5_lut[(c0 >> 11) & 0x1F]
            g0 = g6_lut[(c0 >> 5) & 0x3F]
            b0 = r5_lut[c0 & 0x1F]
            r1 = r5_lut[(c1 >> 11) & 0x1F]
            g1 = g6_lut[(c1 >> 5) & 0x3F]
            b1 = r5_lut[c1 & 0x1F]
            if c0 > c1:
                pal = (
                    bytes((r0, g0, b0)),
                    bytes((r1, g1, b1)),
                    bytes(((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3)),
                    bytes(((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3)),
                )
            else:
                pal = (
                    bytes((r0, g0, b0)),
                    bytes((r1, g1, b1)),
                    bytes(((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2)),
                    b"\x00\x00\x00",
                )
            for py in range(4):
                yy = by * 4 + py
                if yy >= h:
                    break
                row_bits = bits >> (py * 8)
                for px in range(4):
                    xx = bx * 4 + px
                    if xx >= w:
                        break
                    dst = yy * row_stride + xx * 3
                    out[dst : dst + 3] = pal[(row_bits >> (px * 2)) & 3]
    return out


def mosaic(tiles: dict[tuple[int, int], bytes | bytearray]) -> bytearray:
    """Monta el mosaico RGB colocando cada tesela (a, b) en columna a y fila b.

    Acepta teselas RGB de 128x128 (recorta 4 px por cada lado -> 120x120 útil)
    o ya recortadas de 120x120.
    """
    if not tiles:
        raise ValueError("No hay teselas para montar el mosaico")

    cols = max(a for a, _b in tiles) + 1
    rows = max(b for _a, b in tiles) + 1
    if any(a < 0 or b < 0 for a, b in tiles):
        raise ValueError("Coordenadas de tesela negativas")

    out_w = cols * TILE_USEFUL_PX
    out_h = rows * TILE_USEFUL_PX
    out = bytearray(out_w * out_h * 3)
    raw_len = TILE_MIP_PX * TILE_MIP_PX * 3
    cropped_len = TILE_USEFUL_PX * TILE_USEFUL_PX * 3
    row_copy_bytes = TILE_USEFUL_PX * 3
    out_stride = out_w * 3

    for (a, b), tile in tiles.items():
        tlen = len(tile)
        mv = memoryview(tile)
        if tlen == raw_len:
            src_stride = TILE_MIP_PX * 3
            src_x_off = TILE_CROP_PX * 3
            for ry in range(TILE_USEFUL_PX):
                src_off = (ry + TILE_CROP_PX) * src_stride + src_x_off
                dst_off = (b * TILE_USEFUL_PX + ry) * out_stride + a * row_copy_bytes
                out[dst_off : dst_off + row_copy_bytes] = mv[src_off : src_off + row_copy_bytes]
        elif tlen == cropped_len:
            for ry in range(TILE_USEFUL_PX):
                src_off = ry * row_copy_bytes
                dst_off = (b * TILE_USEFUL_PX + ry) * out_stride + a * row_copy_bytes
                out[dst_off : dst_off + row_copy_bytes] = mv[src_off : src_off + row_copy_bytes]
        else:
            raise ValueError(
                f"Tamaño de tesela ({a}, {b}) inválido: {tlen} bytes "
                f"(se esperaba {raw_len} para 128x128 o {cropped_len} para 120x120)"
            )
    return out


def _stretch_channel(ch: bytes) -> bytes:
    n = len(ch)
    if n == 0:
        return b""
    counts = Counter(ch)
    lo_idx = int((n - 1) * 0.01)
    hi_idx = int((n - 1) * 0.99)
    acc = 0
    lo = 0
    hi = 255
    lo_found = False
    for v in range(256):
        c = counts.get(v, 0)
        if c:
            acc += c
            if not lo_found and acc > lo_idx:
                lo = v
                lo_found = True
            if acc > hi_idx:
                hi = v
                break
    if hi <= lo:
        return ch
    span = hi - lo
    lut = bytes(
        0 if v <= lo else (255 if v >= hi else round((v - lo) * 255 / span))
        for v in range(256)
    )
    return ch.translate(lut)


def stretch_levels(rgb: bytearray | bytes) -> bytearray:
    """Estira niveles por canal RGB usando los percentiles 1 y 99 del mosaico."""
    if len(rgb) % 3 != 0:
        raise ValueError("El búfer RGB debe tener longitud múltiplo de 3")
    if not rgb:
        return bytearray()
    out = bytearray(len(rgb))
    out[0::3] = _stretch_channel(bytes(rgb[0::3]))
    out[1::3] = _stretch_channel(bytes(rgb[1::3]))
    out[2::3] = _stretch_channel(bytes(rgb[2::3]))
    return out


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(data, zlib.crc32(chunk_type)) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_png(w: int, h: int, rgb: bytes | bytearray) -> bytes:
    """Codifica un búfer RGB de 8 bits en bytes PNG (solo zlib + struct)."""
    if w <= 0 or h <= 0:
        raise ValueError(f"Dimensiones PNG inválidas: {w}x{h}")
    row_bytes = w * 3
    if len(rgb) != h * row_bytes:
        raise ValueError(
            f"El búfer RGB tiene {len(rgb)} bytes; se esperaban {h * row_bytes} para {w}x{h}"
        )
    stride = row_bytes + 1
    raw = bytearray(h * stride)
    mv = memoryview(rgb)
    for y in range(h):
        dst = y * stride
        raw[dst] = 0
        raw[dst + 1 : dst + stride] = mv[y * row_bytes : (y + 1) * row_bytes]
    ihdr = _png_chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
    idat = _png_chunk(b"IDAT", zlib.compress(raw, level=6))
    iend = _png_chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + ihdr + idat + iend


def write_png(path: str | Path, w: int, h: int, rgb: bytes | bytearray) -> bytes:
    """Escribe un PNG RGB de 8 bits en `path` y devuelve sus bytes."""
    png_bytes = encode_png(w, h, rgb)
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(png_bytes)
    return png_bytes


def deduced_grid(lower_entries: dict[str, bytes]) -> int:
    """Deduce la rejilla n x n de las teselas `layers/s_AAA_BBB_lco.paa` del PBO."""
    coords: list[tuple[int, int]] = []
    for key in lower_entries:
        m = TILE_RE.match(key)
        if m:
            coords.append((int(m.group(1)), int(m.group(2))))
    if not coords:
        raise ValueError("No hay teselas layers/s_AAA_BBB_lco.paa en el PBO")
    n = max(max(a, b) for a, b in coords) + 1
    missing = [
        f"layers/s_{a:03d}_{b:03d}_lco.paa"
        for a in range(n)
        for b in range(n)
        if f"layers/s_{a:03d}_{b:03d}_lco.paa" not in lower_entries
    ]
    if missing:
        shown = ", ".join(missing[:3])
        raise ValueError(
            f"Faltan {len(missing)} teselas en el PBO (primeras 3: {shown})"
        )
    return n


def build_map(
    pbo_path: str | Path,
    out_dir: str | Path,
    world: str | None = None,
    world_size: float | None = None,
) -> dict:
    """Genera `<mundo>.png|json` a partir del PBO local (sin `world`, como Chernarus)."""
    if world is not None and not WORLD_RE.fullmatch(world):
        raise ValueError(f"Nombre de mundo inválido: {world!r}")
    if world_size is not None:
        world_size = float(world_size)
        if not world_size > 0:
            raise ValueError(f"Tamaño de mundo inválido: {world_size}")
        if world_size.is_integer():
            world_size = int(world_size)

    pbo_file = Path(pbo_path)
    if not pbo_file.is_file():
        raise FileNotFoundError(f"No se encontró el PBO: {pbo_file}")

    pbo_bytes = pbo_file.read_bytes()
    pbo_sha256 = hashlib.sha256(pbo_bytes).hexdigest()
    entries = read_pbo(pbo_bytes)
    lower_entries = {k.lstrip("/").lower(): v for k, v in entries.items()}

    if world is None or world == "chernarusplus":
        grid = GRID_SIZE
    else:
        grid = deduced_grid(lower_entries)

    missing: list[str] = []
    expected_keys: list[tuple[int, int, str]] = []
    for a in range(grid):
        for b in range(grid):
            name = f"layers/s_{a:03d}_{b:03d}_lco.paa"
            if name not in lower_entries:
                missing.append(name)
            else:
                expected_keys.append((a, b, name))

    if missing:
        shown = ", ".join(missing[:3])
        raise ValueError(
            f"Faltan {len(missing)} teselas en el PBO (primeras 3: {shown})"
        )

    tiles: dict[tuple[int, int], bytearray] = {}
    for a, b, name in expected_keys:
        try:
            dxt1 = paa_mip(lower_entries[name], TILE_MIP_PX)
            tiles[(a, b)] = decode_dxt1(dxt1, TILE_MIP_PX, TILE_MIP_PX)
        except ValueError as exc:
            raise ValueError(f"Error en tesela {name}: {exc}") from exc

    rgb = mosaic(tiles)
    rgb = stretch_levels(rgb)

    px = grid * TILE_USEFUL_PX
    out_name = world or "chernarus"
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    png_path = out_path / f"{out_name}.png"
    png_bytes = write_png(png_path, px, px, rgb)
    png_sha256 = hashlib.sha256(png_bytes).hexdigest()

    meta: dict = {}
    if world_size is not None:
        meta["world_size_m"] = world_size
        meta["m_per_px"] = world_size / px
    elif world is None:
        meta["world_size_m"] = WORLD_SIZE_M
        meta["m_per_px"] = M_PER_PX
    meta.update({
        "px": px,
        "origin": "top-left",
        "source": ("satélite del juego (worlds_chernarusplus_data.pbo), generado en local"
                   if world is None else f"satélite del juego ({pbo_file.name}), generado en local"),
        "pbo_sha256": pbo_sha256,
        "png_sha256": png_sha256,
    })
    json_path = out_path / f"{out_name}.json"
    json_path.write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return meta


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Genera el mapa satélite 2D de Chernarus desde el PBO local del juego."
    )
    ap.add_argument("--pbo", default=str(DEFAULT_PBO), help="Ruta a worlds_chernarusplus_data.pbo")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="Carpeta de salida (por defecto data/mapa)")
    ap.add_argument("--world", default=None, help="mundo del PBO (p. ej. chernarusplus, enoch)")
    ap.add_argument("--world-size", type=float, default=None, help="tamaño del mundo en metros")
    args = ap.parse_args(argv)
    try:
        meta = build_map(args.pbo, args.out, world=args.world, world_size=args.world_size)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"mapa_satelite: {exc}", file=sys.stderr)
        return 1
    rate = f" ({meta['m_per_px']} m/px)" if "m_per_px" in meta else ""
    print(f"mapa_satelite: generado {meta['px']}x{meta['px']}{rate} en {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
