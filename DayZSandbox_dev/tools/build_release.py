#!/usr/bin/env python3
"""Empaqueta la release de DayZ Sandbox en un ZIP reproducible.

Uso:
    python tools/build_release.py --mods <mods> --out <carpeta>
        [--root <raiz del repo git>] [--python-embed <zip>]

La release publica lleva el Python embebido oficial, sin modificar:
    https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip
    sha256 52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964

Solo biblioteca estandar. Ante cualquier comprobacion fallida imprime el
motivo en stderr, no deja ZIP y sale con codigo 2.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

DEV_DIR = "DayZSandbox_dev"
ROOT_FILES = ("LICENSE", "README.md", "CHANGELOG.md")
APP_PY_DIRS = frozenset({"backend", "launcher", "mcp", "tools"})
FIXTURES = frozenset({
    "fixtures/catalog-m1.json",
    "fixtures/escena-basica-cine.json",
    "fixtures/escena-trailer.json",
    "fixtures/primera-escena.json",
})
# Sin estas piezas el ZIP no sirve: si falta una, no se empaqueta.
REQUIRED_SOURCES = frozenset(ROOT_FILES) | FIXTURES | {
    "app/version.py", "app/backend/server.py", "app/launcher/studio.py", "app/mcp/facade.py",
    "app/tools/peer_config.py", "schemas/scene.schema.json", "tools/mapa_satelite.py"}
# Mods obligatorios y PBO que cada uno debe aportar.
REQUIRED_MOD_PBOS = (
    ("@DayZSandbox", "DayZSandbox.pbo"),
    ("@DayZSandbox_Expansion", "DayZSandbox_Expansion.pbo"),
)
# Ficheros que viajan dentro de cada mod, segun su carpeta en el ZIP.
MOD_FILE_EXTS = {"addons": (".pbo", ".bisign"), "keys": (".bikey",)}

VERSION_RE = re.compile(r'^\s*VERSION\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)
# Carpeta de usuario de Windows (unidad, Users y un nombre), en bytes y con cualquier barra.
PERSONAL_RE = re.compile(rb"[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9._-]+", re.IGNORECASE)
# LICENSE / LICENCE / COPYING con cualquier extension y mayusculas.
LICENSE_RE = re.compile(r"^(license|licence|copying)(\..*)?$", re.IGNORECASE)


class ReleaseError(Exception):
    """Fallo previsto: se comunica por stderr con salida 2."""


# ---------------------------------------------------------------------------
# Utilidades

def git(root, *args):
    """Ejecuta git en la raiz y devuelve stdout en bytes."""
    try:
        r = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    except OSError as exc:
        raise ReleaseError(f"no se puede ejecutar git: {exc}") from exc
    if r.returncode != 0:
        detalle = r.stderr.decode("utf-8", "replace").strip()
        raise ReleaseError(f"git {' '.join(args)} fallo: {detalle}")
    return r.stdout


def read_bytes(path, nombre):
    """Lee un fichero y, si no puede, avisa nombrandolo."""
    try:
        return Path(path).read_bytes()
    except OSError as exc:
        raise ReleaseError(f"no se puede leer {nombre}: {exc}") from exc


def check_personal(rel, data):
    """Rechaza rutas personales dentro de los bytes de un fichero."""
    m = PERSONAL_RE.search(data)
    if m:
        muestra = m.group(0).decode("latin-1")
        raise ReleaseError(f"ruta personal en {rel}: {muestra}")


def child_ci(parent, nombre):
    """Hijo directo de parent cuyo nombre coincide sin distinguir mayusculas."""
    objetivo = nombre.casefold()
    try:
        hijos = list(parent.iterdir())
    except OSError:
        return None
    for h in hijos:
        if h.name.casefold() == objetivo:
            return h
    return None


# ---------------------------------------------------------------------------
# Lectura de entradas

def read_version(dev):
    """VERSION se saca con regex de app/version.py; no se importa nada."""
    path = dev / "app" / "version.py"
    if not path.is_file():
        raise ReleaseError(f"falta una pieza: {path}")
    texto = read_bytes(path, "app/version.py").decode("utf-8", "replace")
    m = VERSION_RE.search(texto)
    if not m:
        raise ReleaseError(f"no se encontro VERSION = \"...\" en {path}")
    return m.group(1)


def allowed_dev(rel):
    """Lista permitida de ficheros de codigo versionados (relativa a DayZSandbox_dev)."""
    parts = rel.split("/")
    if parts[0] == "app":
        if not rel.endswith(".py"):
            return False
        if len(parts) == 2:
            return True
        return len(parts) >= 3 and parts[1] in APP_PY_DIRS
    if rel in FIXTURES:
        return True
    if parts[0] == "schemas" and len(parts) == 2 and rel.endswith(".json"):
        return True
    return rel == "tools/mapa_satelite.py"


def collect_git_sources(root, dev):
    """Ficheros de codigo: solo los que git tiene en el indice y estan permitidos."""
    entries = {}
    for raw in git(root, "ls-files", "-z").split(b"\0"):
        if not raw:
            continue
        p = raw.decode("utf-8", "surrogateescape")
        if p in ROOT_FILES:
            entries[p] = read_bytes(root / p, p)
            continue
        prefijo = DEV_DIR + "/"
        if not p.startswith(prefijo):
            continue
        rel = p[len(prefijo):]
        if allowed_dev(rel):
            entries[rel] = read_bytes(dev / rel, rel)
    faltan = sorted(REQUIRED_SOURCES - set(entries))
    if faltan:
        raise ReleaseError("faltan piezas en el repo: " + ", ".join(faltan))
    return entries


def collect_dist(dev):
    """app/web/dist se lee del disco (git lo ignora)."""
    dist = dev / "app" / "web" / "dist"
    index = dist / "index.html"
    if not index.is_file():
        raise ReleaseError(f"falta una pieza: {index}")
    entries = {}
    for f in sorted(dist.rglob("*")):
        if f.is_file():
            rel = f.relative_to(dev).as_posix()
            entries[rel] = read_bytes(f, rel)
    return entries


def collect_mods(mods_root):
    """PBO, firmas y claves publicas de cada mod; las claves privadas prohibidas."""
    if not mods_root.is_dir():
        raise ReleaseError(f"no existe la carpeta de mods: {mods_root}")
    # Ninguna clave privada puede estar en ninguna parte de --mods.
    for p in sorted(mods_root.rglob("*")):
        if p.is_file() and "biprivatekey" in p.name.casefold():
            raise ReleaseError(f"clave privada no permitida en los mods (.biprivatekey): {p}")
    # Las piezas imprescindibles de cada mod deben existir.
    for modname, pbo in REQUIRED_MOD_PBOS:
        moddir = child_ci(mods_root, modname)
        if moddir is None or not moddir.is_dir():
            raise ReleaseError(f"falta la pieza del mod: {mods_root / modname / 'Addons' / pbo}")
        addons_dir = child_ci(moddir, "addons")
        pbo_file = child_ci(addons_dir, pbo) if addons_dir is not None else None
        if pbo_file is None or not pbo_file.is_file():
            raise ReleaseError(f"falta la pieza del mod: {moddir / 'Addons' / pbo}")
    entries = {}
    for modname, _pbo in REQUIRED_MOD_PBOS:  # solo los nuestros, aunque haya otros al lado
        moddir = child_ci(mods_root, modname)
        for sub in sorted((p for p in moddir.iterdir() if p.is_dir()),
                          key=lambda p: p.name.casefold()):
            bajo = sub.name.casefold()
            exts = MOD_FILE_EXTS.get(bajo)
            if not exts:
                continue
            for f in sorted((p for p in sub.iterdir() if p.is_file()), key=lambda p: p.name):
                if f.name.casefold().endswith(exts):
                    # En el ZIP las carpetas van en minuscula.
                    rel = f"mod/{modname}/{bajo}/{f.name}"
                    entries[rel] = read_bytes(f, rel)
    return entries


def unsafe_zip_name(name):
    """True si una entrada del ZIP embebido intentaria salir de python/."""
    if not name or name.startswith(("/", "\\")) or "\\" in name:
        return True
    if re.match(r"^[A-Za-z]:", name):
        return True
    return any(part in ("", ".", "..") for part in name.split("/"))


def collect_python_embed(embed_path):
    """Contenido del ZIP de Python embebido, siempre bajo python/."""
    embed = Path(embed_path)
    if not embed.is_file():
        raise ReleaseError(f"no existe el ZIP de Python embebido: {embed}")
    entries = {}
    try:
        with zipfile.ZipFile(embed) as z:
            for info in z.infolist():
                if info.is_dir():
                    continue  # las entradas de directorio acaban en "/" y no viajan
                name = info.filename
                if unsafe_zip_name(name):
                    raise ReleaseError(f"ruta no permitida en --python-embed: {name}")
                entries["python/" + name] = z.read(info)
    except zipfile.BadZipFile as exc:
        raise ReleaseError(f"ZIP de Python embebido invalido: {embed} ({exc})") from exc
    if "python/python.exe" not in {rel.casefold() for rel in entries}:
        raise ReleaseError(f"el ZIP de Python embebido no trae python.exe en la raiz: {embed}")
    return entries


# ---------------------------------------------------------------------------
# Ficheros generados

def build_notices(dev):
    """THIRD_PARTY_NOTICES.txt con las licencias de los paquetes distribuidos."""
    web = dev / "app" / "web"
    lock_path = web / "package-lock.json"
    if not lock_path.is_file():
        raise ReleaseError(f"falta una pieza: {lock_path}")
    try:
        lock = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ReleaseError(f"no se puede leer {lock_path}: {exc}") from exc
    packages = lock.get("packages") or {}
    lineas = [
        "THIRD_PARTY_NOTICES.txt",
        "",
        "Paquetes de terceros incluidos en esta release y sus textos de licencia.",
        "",
    ]
    for key in sorted(packages):
        if not key.startswith("node_modules/"):
            continue
        info = packages[key]
        if not isinstance(info, dict):
            continue
        # Solo paquetes que viajan en la release: fuera dev, devOptional
        # y opcionales que no estan instalados.
        if info.get("dev") or info.get("devOptional"):
            continue
        nombre = key.rsplit("node_modules/", 1)[-1]
        pkg_dir = web / key
        if info.get("optional") and not pkg_dir.is_dir():
            continue
        candidatos = []
        if pkg_dir.is_dir():
            candidatos = sorted(p for p in pkg_dir.iterdir()
                                if p.is_file() and LICENSE_RE.match(p.name))
        if not candidatos:
            raise ReleaseError(f"falta el texto de licencia del paquete {nombre} en {pkg_dir}")
        lic_file = candidatos[0]
        rel_lic = f"app/web/{key}/{lic_file.name}"
        raw = read_bytes(lic_file, rel_lic)
        check_personal(rel_lic, raw)
        texto = raw.decode("utf-8", "replace").rstrip()
        version = str(info.get("version") or "desconocida")
        lic = info.get("license")
        if isinstance(lic, dict):
            lic = lic.get("type")
        if not isinstance(lic, str) or not lic.strip():
            lic = "desconocida"
        lineas.extend([
            "-" * 78,
            f"{nombre} {version} ({lic})",
            "-" * 78,
            texto,
            "",
        ])
    return ("\n".join(lineas) + "\n").encode("utf-8")


def make_cmd(arg, siempre_pause):
    """Genera un .cmd ASCII con CRLF que lanza el lanzador con el Python disponible."""
    # studio.py y mapa_satelite.py usan Path.write_text(newline=...), que pide Python 3.10 o mas.
    lineas = [
        "@echo off",
        "setlocal",
        'set "HERE=%~dp0"',
        'if exist "%HERE%python\\python.exe" goto use_embedded',
        "where py >nul 2>nul",
        "if errorlevel 1 goto check_python",
        'call py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul',
        "if not errorlevel 1 goto use_py",
        ":check_python",
        "where python >nul 2>nul",
        "if errorlevel 1 goto no_python",
        'call python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul',
        "if not errorlevel 1 goto use_python",
        ":no_python",
        "echo Python 3.10 or later was not found. Install Python from python.org or use a release with embedded Python.",
        "echo No se encontro Python 3.10 o posterior. Instala Python desde python.org o usa una release con Python incluido.",
        "pause",
        "exit /b 9",
        ":use_embedded",
        'set PY="%HERE%python\\python.exe"',
        "goto run",
        ":use_py",
        'set "PY=py -3"',
        "goto run",
        ":use_python",
        'set "PY=python"',
        "goto run",
        ":run",
        # call: si PY es un shim .cmd/.bat (p. ej. python.cmd), sin el no se vuelve a RC ni al pause.
        f'call %PY% "%HERE%app\\launcher\\studio.py" {arg}',
        'set "RC=%ERRORLEVEL%"',
    ]
    if siempre_pause:
        lineas.append("pause")
    else:
        lineas.append('if not "%RC%"=="0" pause')
    lineas.append("exit /b %RC%")
    return ("\r\n".join(lineas) + "\r\n").encode("ascii")


# ---------------------------------------------------------------------------
# ZIP

def make_zip(entries, version, fecha):
    """ZIP determinista: orden fijo, fecha del commit, permisos fijos, DEFLATE."""
    top = f"DayZSandbox-{version}/"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", allowZip64=True) as zf:
        for rel in sorted(entries):
            info = zipfile.ZipInfo(top + rel, date_time=fecha)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3          # siempre Unix, en cualquier maquina
            info.create_version = 20
            info.extract_version = 20
            info.external_attr = 0o100644 << 16
            zf.writestr(info, entries[rel],
                        compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Construccion

def build(args):
    root = Path(args.root).resolve()
    dev = root / DEV_DIR
    mods = Path(args.mods)
    out = Path(args.out)

    version = read_version(dev)
    final = out / f"DayZSandbox-{version}.zip"
    if final.exists():
        raise ReleaseError(f"el ZIP ya existe y no se sobrescribe: {final}")

    # El repo debe estar limpio (ni cambios ni ficheros sin seguir).
    if git(root, "status", "--porcelain").strip():
        raise ReleaseError("el repositorio tiene cambios sin commitear o ficheros sin seguir "
                           "(git status --porcelain no esta vacio)")
    commit = git(root, "rev-parse", "HEAD").decode("ascii", "replace").strip()
    momento = int(git(root, "log", "-1", "--format=%ct", "HEAD").decode("ascii", "replace").strip())
    fecha = time.gmtime(momento)[:6]  # fecha del commit en UTC

    entries = {}
    entries.update(collect_git_sources(root, dev))
    entries.update(collect_dist(dev))
    entries.update(collect_mods(mods))
    if args.python_embed:
        entries.update(collect_python_embed(args.python_embed))

    # Rutas personales: en los bytes de todo lo empaquetado salvo python/.
    for rel in sorted(entries):
        if rel.startswith("python/"):
            continue
        check_personal(rel, entries[rel])

    entries["THIRD_PARTY_NOTICES.txt"] = build_notices(dev)
    entries["Start DayZ Sandbox.cmd"] = make_cmd("start", False)
    entries["Open trailer scene.cmd"] = make_cmd("start --example trailer", False)
    entries["Check setup.cmd"] = make_cmd("doctor", True)
    entries["Connect AI.cmd"] = make_cmd("connect-ai", True)

    # Manifiesto con el sha256 de todo menos el propio release.json.
    files = {rel: hashlib.sha256(data).hexdigest() for rel, data in entries.items()}
    manifiesto = {"version": version, "commit": commit, "files": files}
    entries["release.json"] = (json.dumps(manifiesto, indent=2, sort_keys=True,
                                          ensure_ascii=False) + "\n").encode("utf-8")

    zip_bytes = make_zip(entries, version, fecha)
    digest = hashlib.sha256(zip_bytes).hexdigest()

    # Escritura atómica: temporales en --out y renombrado al final.
    out.mkdir(parents=True, exist_ok=True)
    if final.exists():
        raise ReleaseError(f"el ZIP ya existe y no se sobrescribe: {final}")
    tmp_zip = None
    tmp_sha = None
    try:
        fd, tmp_zip = tempfile.mkstemp(prefix=f".{final.name}.", suffix=".tmp", dir=str(out))
        os.close(fd)
        Path(tmp_zip).write_bytes(zip_bytes)
        fd, tmp_sha = tempfile.mkstemp(prefix=f".{final.name}.sha256.", suffix=".tmp", dir=str(out))
        os.close(fd)
        Path(tmp_sha).write_bytes(f"{digest}  {final.name}\n".encode("ascii"))
        os.replace(tmp_zip, final)
        tmp_zip = None
        os.replace(tmp_sha, out / (final.name + ".sha256"))
        tmp_sha = None
    finally:
        for t in (tmp_zip, tmp_sha):
            if t:
                try:
                    Path(t).unlink()
                except OSError:
                    pass
    return final


def parse_args(argv):
    ap = argparse.ArgumentParser(description="Empaqueta la release de DayZ Sandbox en un ZIP reproducible.")
    ap.add_argument("--mods", required=True, help="carpeta con @DayZSandbox y @DayZSandbox_Expansion")
    ap.add_argument("--out", required=True, help="carpeta donde dejar el ZIP y su .sha256")
    ap.add_argument("--root", default=Path(__file__).resolve().parents[2],
                    help="raiz del repo git (por defecto, dos niveles por encima de este script)")
    ap.add_argument("--python-embed", dest="python_embed", default=None,
                    help="ZIP de Python embebido que se anade bajo python/")
    return ap.parse_args(argv)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    args = parse_args(argv)
    try:
        final = build(args)
    except ReleaseError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"ERROR: fallo de entrada/salida: {exc}", file=sys.stderr)
        return 2
    print(f"ZIP: {final}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
