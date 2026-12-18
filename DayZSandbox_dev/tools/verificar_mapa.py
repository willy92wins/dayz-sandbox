"""Verificador de georreferencia del mapa satélite 2D de Chernarus.

Comprueba que un PNG generado por `tools/mapa_satelite.py` está alineado con
las coordenadas del juego usando los puntos certificados de Chernarus de
`qa/fixtures/s_mapa_puntos.json` (C1..C3 y V1..V3).

Convención declarada (S-mapa, raster de 3840 px a 4 m/px):
    u = x / 4
    v = (15360 - z) / 4
El píxel (0, 0) es la esquina NO (x = 0, z = 15360): las columnas crecen hacia
el este y las filas hacia el sur.

Para cada punto certificado se comprueba:
  a) lado correcto: en `coast_ns`, la banda de 10..25 px al norte del punto es
     tierra (mediana de B-R < 0) y la de 10..25 px al sur es mar (mediana de
     B-R > +10); en `coast_ew`, tierra al oeste y mar al este.
  b) la transición mar-tierra en la columna (coast_ns) o fila (coast_ew) del
     punto cae a ±15 px (60 m a 4 m/px) del punto proyectado.

Las bandas y tolerancias se definen en píxeles a 4 m/px y se escalan con la
resolución del PNG. Solo biblioteca estándar, determinista y sin red.

Uso, desde DayZSandbox_dev/:
    python tools/verificar_mapa.py --png data/mapa/chernarus.png
    python tools/verificar_mapa.py --png RUTA --fixture qa/fixtures/s_mapa_puntos.json --json

Devuelve 0 si los 6 puntos pasan y distinto de 0 si alguno falla.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import statistics
import struct
import sys
import zlib
from pathlib import Path

DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / "qa" / "fixtures" / "s_mapa_puntos.json"
WORLD_SIZE_M = 15360.0
REF_M_PER_PX = 4.0  # resolución de referencia de la convención (PNG 3840 px)

BAND_NEAR_REF_PX = 10
BAND_FAR_REF_PX = 25
TRANSITION_TOL_REF_PX = 15
TRANSVERSE_HALF_REF_PX = 8
PROFILE_HALF_REF_PX = 5
SEARCH_REF_PX = 60
LAND_THRESHOLD = 0.0  # tierra: mediana de B-R < 0
SEA_THRESHOLD = 10.0  # mar: mediana de B-R > +10

REQUIRED_POINT_IDS = ("C1", "C2", "C3", "V1", "V2", "V3")
POINT_FIELDS = ("certified_x_m", "certified_z_m", "feature_kind", "cfg_name")
ALLOWED_FEATURE_KINDS = ("coast_ns", "coast_ew")
MIN_SITE_SEP_REF_M = 2.0 * BAND_FAR_REF_PX * REF_M_PER_PX  # 200 m a escala Chernarus


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png_bytes(data: bytes, label: str = "<bytes>") -> tuple[int, int, bytearray]:
    """Decodifica bytes de un PNG 8 bits RGB o RGBA (sin entrelazar) a RGB.

    Soporta los cinco filtros de fila de PNG (0..4); los PNG que escribe
    `mapa_satelite.encode_png` usan el filtro 0 (camino rápido).
    """
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"No es un PNG: {label}")
    pos = 8
    width = height = None
    bit_depth = color_type = interlace = None
    idat = bytearray()
    end = len(data)
    while pos + 8 <= end:
        length = struct.unpack_from(">I", data, pos)[0]
        ctype = data[pos + 4 : pos + 8]
        chunk_start = pos + 8
        chunk_end = chunk_start + length
        if chunk_end + 4 > end:
            raise ValueError("Chunk PNG truncado")
        chunk = data[chunk_start:chunk_end]
        pos = chunk_end + 4
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(
                ">IIBBBBB", chunk
            )
            if bit_depth != 8 or color_type not in (2, 6) or comp != 0 or flt != 0 or interlace != 0:
                raise ValueError(
                    f"PNG no soportado: {width}x{height}, {bit_depth} bits, "
                    f"tipo {color_type}, entrelazado {interlace}"
                )
        elif ctype == b"IDAT":
            idat += chunk
        elif ctype == b"IEND":
            break
    if width is None or height is None:
        raise ValueError("PNG sin cabecera IHDR")
    if width <= 0 or height <= 0:
        raise ValueError(f"Dimensiones PNG inválidas: {width}x{height}")

    raw = zlib.decompress(bytes(idat))
    bpp = 3 if color_type == 2 else 4
    stride = width * bpp
    expected = height * (stride + 1)
    if len(raw) != expected:
        raise ValueError(f"Datos PNG con tamaño inesperado: {len(raw)} != {expected}")

    rgb = bytearray(width * height * 3)
    prev = bytearray(stride)
    p = 0
    for y in range(height):
        ft = raw[p]
        p += 1
        line = bytearray(raw[p : p + stride])
        p += stride
        if ft == 0:
            pass
        elif ft == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                up = prev[i]
                up_left = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(left, up, up_left)) & 0xFF
        else:
            raise ValueError(f"Filtro PNG desconocido: {ft}")
        row_dst = y * width * 3
        if bpp == 3:
            rgb[row_dst : row_dst + width * 3] = line
        else:
            for x in range(width):
                src = x * 4
                dst = row_dst + x * 3
                rgb[dst] = line[src]
                rgb[dst + 1] = line[src + 1]
                rgb[dst + 2] = line[src + 2]
        prev = line
    return width, height, rgb


def decode_png(path: str | Path) -> tuple[int, int, bytearray]:
    """Decodifica un PNG desde disco (lee el fichero una vez)."""
    return decode_png_bytes(Path(path).read_bytes(), str(path))


def load_points(fixture_path: str | Path = DEFAULT_FIXTURE) -> tuple[list[dict], float]:
    """Carga los 6 puntos certificados (calibration_points + verification_points).

    Exige los seis (C1..C3 y V1..V3) completos, sitios distintos (sin
    coordenadas repetidas ni bandas solapadas) y, si el fixture incluye
    `certifying_capture.patches`, coherencia con los datos de referencia por ID.
    """
    fixture = json.loads(Path(fixture_path).read_text(encoding="utf-8"))
    world_size_m = float(fixture.get("world_size_m", WORLD_SIZE_M))
    if not math.isfinite(world_size_m) or world_size_m <= 0:
        raise ValueError(f"world_size_m inválido en {fixture_path}: {world_size_m}")
    min_sep_m = MIN_SITE_SEP_REF_M * (world_size_m / WORLD_SIZE_M)
    points: list[dict] = []
    seen: set[str] = set()
    seen_sites: list[tuple[str, float, float]] = []
    seen_kinds: set[str] = set()
    for group in ("calibration_points", "verification_points"):
        for idx, point in enumerate(fixture.get(group, [])):
            if not isinstance(point, dict):
                raise ValueError(
                    f"Registro incompleto en {group}[{idx}] de {fixture_path}: no es un objeto"
                )
            pid = point.get("point_id")
            if not isinstance(pid, str) or not pid:
                raise ValueError(
                    f"Registro sin point_id en {group}[{idx}] de {fixture_path}"
                )
            if pid in seen:
                raise ValueError(f"Punto duplicado en {fixture_path}: {pid}")
            missing = [f for f in POINT_FIELDS if point.get(f) in (None, "")]
            if missing:
                raise ValueError(
                    f"Punto incompleto en {fixture_path}: {pid} (falta {', '.join(missing)})"
                )
            kind = point["feature_kind"]
            if kind not in ALLOWED_FEATURE_KINDS:
                raise ValueError(
                    f"feature_kind no soportado en {fixture_path} para {pid}: {kind}"
                )
            try:
                x_m = float(point["certified_x_m"])
                z_m = float(point["certified_z_m"])
            except (TypeError, ValueError):
                raise ValueError(
                    f"Punto incompleto en {fixture_path}: {pid} (coordenadas no numéricas)"
                ) from None
            if not (math.isfinite(x_m) and math.isfinite(z_m)):
                raise ValueError(
                    f"Coordenadas no finitas en {fixture_path} para {pid}: ({x_m}, {z_m})"
                )
            if not (0.0 <= x_m <= world_size_m and 0.0 <= z_m <= world_size_m):
                raise ValueError(
                    f"Coordenadas fuera del mundo en {fixture_path} para {pid}: ({x_m}, {z_m})"
                )
            for other_pid, ox, oz in seen_sites:
                if x_m == ox and z_m == oz:
                    raise ValueError(
                        f"Coordenadas repetidas en {fixture_path}: {pid} repite el sitio de "
                        f"{other_pid} ({x_m}, {z_m})"
                    )
                dist = math.hypot(x_m - ox, z_m - oz)
                if dist < min_sep_m:
                    raise ValueError(
                        f"Sitios demasiado próximos en {fixture_path}: {pid} y {other_pid} "
                        f"están a {dist:.1f} m (mínimo {min_sep_m:.1f} m)"
                    )
            seen.add(pid)
            seen_sites.append((pid, x_m, z_m))
            seen_kinds.add(kind)
            points.append(point)
    missing_ids = [pid for pid in REQUIRED_POINT_IDS if pid not in seen]
    if missing_ids:
        raise ValueError(
            f"El fixture no tiene los 6 puntos certificados: faltan {', '.join(missing_ids)} "
            f"({fixture_path})"
        )
    missing_kinds = [k for k in ALLOWED_FEATURE_KINDS if k not in seen_kinds]
    if missing_kinds:
        raise ValueError(
            f"El fixture debe cubrir ambas orientaciones de costa: faltan "
            f"{', '.join(missing_kinds)} ({fixture_path})"
        )
    capture = fixture.get("certifying_capture")
    patches = capture.get("patches") if isinstance(capture, dict) else None
    if isinstance(patches, dict):
        for point in points:
            pid = point["point_id"]
            patch = patches.get(pid)
            if not isinstance(patch, dict):
                continue
            ref_kind = patch.get("feature_kind")
            if ref_kind is not None and point["feature_kind"] != ref_kind:
                raise ValueError(
                    f"El punto {pid} en {fixture_path} tiene feature_kind={point['feature_kind']!r} "
                    f"pero su referencia en certifying_capture.patches es {ref_kind!r}"
                )
            read = (
                patch.get("feature_locate_op", {}).get("result", {}).get("read", {})
                if isinstance(patch.get("feature_locate_op"), dict)
                else {}
            )
            nk = read.get("nk") if isinstance(read, dict) else None
            nv = read.get("nv") if isinstance(read, dict) else None
            if isinstance(nk, list) and isinstance(nv, list) and len(nk) == len(nv):
                kv = dict(zip(nk, nv))
                if "srv_x_m" in kv and "srv_z_m" in kv:
                    ref_x = float(kv["srv_x_m"])
                    ref_z = float(kv["srv_z_m"])
                    px = float(point["certified_x_m"])
                    pz = float(point["certified_z_m"])
                    # Misma tolerancia que QA al certificar (0,02 m, qa/s_mapa_eval.py).
                    if abs(px - ref_x) > 0.02 or abs(pz - ref_z) > 0.02:
                        raise ValueError(
                            f"El punto {pid} en {fixture_path} ({px}, {pz}) no coincide con "
                            f"su referencia en certifying_capture.patches ({ref_x}, {ref_z})"
                        )
    return points, world_size_m


def _br_at(rgb: bytearray, width: int, x: int, y: int) -> int:
    o = (y * width + x) * 3
    return rgb[o + 2] - rgb[o]


def _block_median(
    rgb: bytearray, width: int, height: int, c0: int, c1: int, r0: int, r1: int
) -> float | None:
    c0 = max(0, c0)
    c1 = min(width, c1)
    r0 = max(0, r0)
    r1 = min(height, r1)
    if c1 <= c0 or r1 <= r0:
        return None
    vals = [_br_at(rgb, width, x, y) for y in range(r0, r1) for x in range(c0, c1)]
    return float(statistics.median(vals))


def verify_point(
    rgb: bytearray,
    width: int,
    height: int,
    point: dict,
    world_size_m: float = WORLD_SIZE_M,
) -> dict:
    """Verifica un punto certificado sobre un raster RGB ya decodificado."""
    if width != height:
        raise ValueError(f"Se esperaba un PNG cuadrado, no {width}x{height}")
    m_per_px = world_size_m / width
    factor = REF_M_PER_PX / m_per_px  # px reales por px de referencia (1 a 4 m/px)
    x_m = float(point["certified_x_m"])
    z_m = float(point["certified_z_m"])
    u = x_m / m_per_px
    v = (world_size_m - z_m) / m_per_px
    kind = point["feature_kind"]

    band_lo = max(1, round(BAND_NEAR_REF_PX * factor))
    band_hi = max(band_lo + 1, round(BAND_FAR_REF_PX * factor))
    half_t = max(1, round(TRANSVERSE_HALF_REF_PX * factor))
    half_p = max(1, round(PROFILE_HALF_REF_PX * factor))
    tol = max(1, round(TRANSITION_TOL_REF_PX * factor))
    search = max(tol * 2, round(SEARCH_REF_PX * factor))
    ui = int(round(u))
    vi = int(round(v))

    reasons: list[str] = []
    if kind == "coast_ns":
        land = _block_median(
            rgb, width, height, ui - half_t, ui + half_t + 1, vi - band_hi, vi - band_lo + 1
        )
        sea = _block_median(
            rgb, width, height, ui - half_t, ui + half_t + 1, vi + band_lo, vi + band_hi + 1
        )
        lo = max(0, vi - search)
        hi = min(height - 1, vi + search)
        profile = [
            float(
                statistics.median(
                    [
                        _br_at(rgb, width, x, y)
                        for x in range(max(0, ui - half_p), min(width, ui + half_p + 1))
                    ]
                )
            )
            for y in range(lo, hi + 1)
        ]
        axis0 = lo
        expected = v
        transition_axis = "row"
    elif kind == "coast_ew":
        land = _block_median(
            rgb, width, height, ui - band_hi, ui - band_lo + 1, vi - half_t, vi + half_t + 1
        )
        sea = _block_median(
            rgb, width, height, ui + band_lo, ui + band_hi + 1, vi - half_t, vi + half_t + 1
        )
        lo = max(0, ui - search)
        hi = min(width - 1, ui + search)
        profile = [
            float(
                statistics.median(
                    [
                        _br_at(rgb, width, x, y)
                        for y in range(max(0, vi - half_p), min(height, vi + half_p + 1))
                    ]
                )
            )
            for x in range(lo, hi + 1)
        ]
        axis0 = lo
        expected = u
        transition_axis = "col"
    else:
        raise ValueError(f"feature_kind no soportado para {point.get('point_id')}: {kind}")

    side_ok = land is not None and sea is not None and land < LAND_THRESHOLD and sea > SEA_THRESHOLD
    if not side_ok:
        reasons.append(
            f"lado incorrecto: tierra={land} (se esperaba < {LAND_THRESHOLD}), "
            f"mar={sea} (se esperaba > +{SEA_THRESHOLD})"
        )

    # Perfil suavizado con mediana de 3 (robusto a píxeles sueltos).
    n = len(profile)
    smoothed = [
        float(statistics.median(profile[max(0, i - 1) : min(n, i + 2)])) for i in range(n)
    ]
    sea_run = max(2, round(4 * factor))
    lookback = max(4, round(20 * factor))
    candidates: list[float] = []
    for i in range(1, n - sea_run + 1):
        if smoothed[i] <= SEA_THRESHOLD:
            continue
        if smoothed[i - 1] > SEA_THRESHOLD:
            continue  # solo el inicio de una racha de mar
        if not all(smoothed[j] > SEA_THRESHOLD for j in range(i, min(n, i + sea_run))):
            continue
        prev_lo = max(0, i - lookback)
        if not any(smoothed[j] < LAND_THRESHOLD for j in range(prev_lo, i)):
            continue
        transition = axis0 + i - 0.5
        if abs(transition - expected) <= search:
            candidates.append(transition)

    transition_px = min(candidates, key=lambda t: abs(t - expected)) if candidates else None
    deviation = None if transition_px is None else transition_px - expected
    if transition_px is None:
        transition_ok = False
        reasons.append("no se encontró transición mar-tierra en la ventana de búsqueda")
    else:
        transition_ok = abs(transition_px - expected) <= tol
        if not transition_ok:
            reasons.append(
                f"transición a {deviation:+.2f} px del punto (tolerancia ±{tol} px)"
            )

    passed = bool(side_ok and transition_ok)
    return {
        "point_id": point.get("point_id"),
        "cfg_name": point.get("cfg_name"),
        "feature_kind": kind,
        "certified_x_m": x_m,
        "certified_z_m": z_m,
        "expected_u_px": round(u, 4),
        "expected_v_px": round(v, 4),
        "land_median_b_minus_r": None if land is None else round(land, 2),
        "sea_median_b_minus_r": None if sea is None else round(sea, 2),
        "transition_axis": transition_axis,
        "transition_px": None if transition_px is None else round(transition_px, 2),
        "transition_deviation_px": None if deviation is None else round(deviation, 2),
        "tolerance_px": tol,
        "side_ok": bool(side_ok),
        "transition_ok": bool(transition_ok),
        "passed": passed,
        "reasons": reasons,
    }


def verify_map(
    png_path: str | Path, fixture_path: str | Path = DEFAULT_FIXTURE
) -> dict:
    """Verifica un PNG del mapa contra todos los puntos certificados del fixture."""
    png_path = Path(png_path)
    points, world_size_m = load_points(fixture_path)
    png_bytes = png_path.read_bytes()
    width, height, rgb = decode_png_bytes(png_bytes, str(png_path))
    png_sha256 = hashlib.sha256(png_bytes).hexdigest()
    results = [
        verify_point(rgb, width, height, point, world_size_m=world_size_m) for point in points
    ]
    passed = sum(1 for r in results if r["passed"])
    return {
        "png_path": str(png_path),
        "png_sha256": png_sha256,
        "png_px": [width, height],
        "world_size_m": world_size_m,
        "m_per_px": world_size_m / width,
        "fixture": str(fixture_path),
        "projection": {"u": "x/4", "v": "(15360-z)/4", "reference_m_per_px": REF_M_PER_PX},
        "thresholds": {
            "band_px": [BAND_NEAR_REF_PX, BAND_FAR_REF_PX],
            "transition_tolerance_px": TRANSITION_TOL_REF_PX,
            "land_median_b_minus_r_max": LAND_THRESHOLD,
            "sea_median_b_minus_r_min": SEA_THRESHOLD,
        },
        "passed": passed,
        "total": len(results),
        "ok": passed == len(results),
        "points": results,
    }


def _format_report(result: dict) -> str:
    lines = [
        f"verificar_mapa: {result['png_path']} ({result['png_px'][0]}x{result['png_px'][1]}, "
        f"{result['m_per_px']:g} m/px) png_sha256={result['png_sha256']}"
    ]
    for r in result["points"]:
        status = "PASS" if r["passed"] else "FAIL"
        lines.append(
            f"  {status} {r['point_id']} {r['cfg_name']} ({r['feature_kind']}) "
            f"uv=({r['expected_u_px']:.2f},{r['expected_v_px']:.2f}) "
            f"tierra={r['land_median_b_minus_r']} mar={r['sea_median_b_minus_r']} "
            f"transicion={r['transition_px']} desvio={r['transition_deviation_px']} "
            f"tol=±{r['tolerance_px']}"
        )
        for reason in r["reasons"]:
            lines.append(f"       {reason}")
    lines.append(f"verificar_mapa: {result['passed']}/{result['total']} puntos OK")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Verifica la georreferencia del mapa satélite de Chernarus."
    )
    ap.add_argument("--png", required=True, help="PNG generado (chernarus.png)")
    ap.add_argument(
        "--fixture",
        default=str(DEFAULT_FIXTURE),
        help="Fixture de puntos certificados (por defecto qa/fixtures/s_mapa_puntos.json)",
    )
    ap.add_argument("--json", action="store_true", help="Salida JSON en lugar de texto")
    args = ap.parse_args(argv)
    try:
        result = verify_map(args.png, args.fixture)
    except (FileNotFoundError, ValueError, OSError) as exc:
        print(f"verificar_mapa: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(_format_report(result))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
