"""Instalador, diagnóstico y lanzador del estudio. Solo biblioteca estándar.

    python app/launcher/studio.py doctor     qué falta y cómo se arregla; no escribe nada
    python app/launcher/studio.py setup      prepara la carpeta de trabajo (se puede repetir)
    python app/launcher/studio.py start      arranca backend, servidor y cliente, y abre la web
    python app/launcher/studio.py connect-ai registra el estudio en Claude Code o Codex, si dices que sí

Solo escribe en su carpeta de trabajo (--home). No toca la instalación de DayZ ni la de DayZ
Server: copia la misión vanilla y usa su propio serverDZ.cfg y sus propios perfiles. Solo cierra
los procesos que ha arrancado, y a DayZ se lo pide como al cerrar la ventana, sin matarlo.
"""
import argparse
import contextlib
import io
import json
import locale
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from app.backend.server import load_config  # noqa: E402
from app.tools import peer_config  # noqa: E402
from app.version import VERSION  # noqa: E402

PRODUCT = "DayZ Sandbox"  # el único sitio del lanzador con el nombre del producto
MISSION = "dayzOffline.chernarusplus"
DEFAULT_WORLD = "chernarusplus"
WORLD_RE = re.compile(r"^[A-Za-z0-9_]{1,64}$")
MARKER = ".studio-copy.json"
# La misión de DayZ Server de un modder suele llevar cambios de otros mods. Se copian solo los
# ficheros vanilla, por nombre, y el init.c es nuestro: el suyo puede necesitar mods que aquí no hay.
MISSION_FILES = re.compile(r"areaflags\.map|cfg\w+\.(xml|json)|map(cluster|group)\w+\.xml"
                           r"|db/(economy|events|globals|messages|types)\.xml|env/\w+_territories\.xml")
MISSION_FORMAT = 1  # súbelo si cambia lo que se copia: las instalaciones rehacen la misión
INIT_C = """void main()
{
	Hive hive = CreateHive();
	if (hive)
		hive.InitOffline();

	GetGame().GetWorld().SetDate(2026, 6, 15, 10, 0);
}

Mission CreateCustomMission(string path)
{
	return new MissionServer();
}
"""
CORE, ADAPTER = "@DayZSandbox", "@DayZSandbox_Expansion"
# Orden de carga probado en partida (qa/live/run_f52_partida.ps1).
EXPANSION = (("1559212036", "CF"), ("2545327648", "Dabs Framework"), ("2291785308", "DayZ-Expansion-Core"),
             ("2793893086", "DayZ-Expansion-Animations"), ("2792982069", "DayZ-Expansion-AI"))
# 8765 es el puerto por defecto de dayz-mcp, y los dos tienen que poder estar abiertos a la vez.
WEB_PORT, BRIDGE_PORT = 8785, 8786
APP_CLIENT, APP_SERVER = "221100", "223350"
GAME_NAMES = ("DayZDiag_x64.exe", "DayZ_x64.exe", "DayZServer_x64.exe", "DayZ_BE.exe")
SERVER_WAIT_S = 300

TEXT = {
    "client_ok": ("DayZ found: {0}", "DayZ encontrado: {0}"),
    "client_bad": ("DayZ not found in any Steam library.", "No encuentro DayZ en ninguna biblioteca de Steam."),
    "client_fix": ("Install DayZ from Steam, or pass --dayz <folder>.",
                   "Instala DayZ desde Steam o indica --dayz <carpeta>."),
    "exe_bad": ("Missing game file: {0}", "Falta un fichero del juego: {0}"),
    "exe_fix": ("In Steam, verify the integrity of the game files.",
                "En Steam, comprueba la integridad de los archivos del juego."),
    "server_ok": ("DayZ Server found: {0}", "DayZ Server encontrado: {0}"),
    "server_bad": ("DayZ Server not found, or it has no mission for {0}.",
                   "No encuentro DayZ Server, o no trae la misión de {0}."),
    "server_fix": ("Install \"DayZ Server\" from Steam (Library > Tools; free), or pass --server <folder>.",
                   "Instala «DayZ Server» desde Steam (Biblioteca > Herramientas; gratis) o indica --server <carpeta>."),
    "mod_ok": ("Mod found: {0}", "Mod encontrado: {0}"),
    "mod_bad": ("The mod is missing: {0}", "Falta el mod: {0}"),
    "mod_fix": ("Use the release ZIP, or pass --mods <folder> with the built mod.",
                "Usa el ZIP de la release o indica --mods <carpeta> con el mod compilado."),
    "web_ok": ("Web UI ready.", "Web lista."),
    "web_bad": ("The web UI is not built.", "La web no está construida."),
    "web_fix": ("Use the release ZIP, or run: npm ci --ignore-scripts && npm run build in app/web.",
                "Usa el ZIP de la release o ejecuta npm ci --ignore-scripts y npm run build en app/web."),
    "exp_ok": ("Expansion AI found: NPC actors available.", "Expansion AI encontrado: hay actores NPC."),
    "exp_bad": ("NPC actors are off. Missing Workshop mods: {0}",
                "Sin actores NPC. Faltan estos mods del Workshop: {0}"),
    "exp_fix": ("Optional: subscribe to them in the Steam Workshop. Everything else works without them.",
                "Opcional: suscríbete a ellos en el Workshop de Steam. Lo demás funciona sin ellos."),
    "steam_ok": ("Steam is running.", "Steam está abierto."),
    "steam_bad": ("Steam is not running.", "Steam no está abierto."),
    "steam_fix": ("Open Steam and sign in.", "Abre Steam e inicia sesión."),
    "game_ok": ("No other DayZ is running.", "No hay otro DayZ abierto."),
    "game_bad": ("DayZ is already running: {0}", "Ya hay un DayZ abierto: {0}"),
    "game_fix": ("Close it first.", "Ciérralo antes."),
    "port_ok": ("Ports are free: {0}", "Puertos libres: {0}"),
    "port_bad": ("Ports in use: {0}", "Puertos ocupados: {0}"),
    "port_fix": ("Close the program using them, or change the ports in {0}",
                 "Cierra el programa que los usa o cambia los puertos en {0}"),
    "config_bad": ("Cannot read {0} ({1}). Fix it or delete it and try again.",
                   "No puedo leer {0} ({1}). Arréglalo o bórralo y vuelve a intentarlo."),
    "home_ok": ("Set up in {0}", "Preparado en {0}"),
    "home_bad": ("Not set up yet.", "Todavía sin preparar."),
    "home_fix": ("Nothing to do: it is prepared the first time you start the studio.",
                 "No hagas nada: se prepara solo la primera vez que arrancas el estudio."),
    "setup_mission": ("Copied the vanilla mission of {0}.", "Copiada la misión vanilla de {0}."),
    "setup_mission_kept": ("Mission already up to date.", "La misión ya está al día."),
    "setup_map": ("Map image built from your own game files.", "Imagen del mapa generada con tus ficheros del juego."),
    "setup_map_bad": ("Could not build the map image; the map will show a grid instead.",
                      "No se pudo generar la imagen del mapa; se verá una cuadrícula."),
    "setup_done": ("Ready. Working folder: {0}", "Listo. Carpeta de trabajo: {0}"),
    "blocked": ("Fix the items marked FAIL and try again.", "Arregla lo marcado con FALLO y vuelve a intentarlo."),
    "wait_server": ("Starting the DayZ server. This takes a minute or two.",
                    "Arrancando el servidor de DayZ. Tarda uno o dos minutos."),
    "server_up": ("Server connected. Starting the game.", "Servidor conectado. Arrancando el juego."),
    "server_down": ("The DayZ server closed or never connected. Logs: {0}",
                    "El servidor de DayZ se cerró o no llegó a conectar. Registros: {0}"),
    "backend_down": ("The studio backend did not start. Log: {0}", "El backend del estudio no arrancó. Registro: {0}"),
    "running": ("Studio at {0}. Press Ctrl+C here to stop everything.",
                "Estudio en {0}. Pulsa Ctrl+C aquí para cerrarlo todo."),
    "client_note": ("Close the game window yourself: BattlEye owns that process.",
                    "Cierra tú la ventana del juego: ese proceso es de BattlEye."),
    "still_open": ("{0} is still closing; I will not force it.", "{0} sigue cerrándose; no lo fuerzo."),
    "stopped": ("Stopped.", "Cerrado."),
    "ai_no_home": ("Start the studio once first; that creates the AI's own key.",
                   "Arranca antes el estudio una vez: así se crea la clave de la IA."),
    "ai_ask": ("Connect {0}? It adds \"{1}\" to its settings. [y/N] ",
               "¿Conectar {0}? Añade «{1}» a su configuración. [s/N] "),
    "ai_added": ("{0} connected. Restart it if it was open.", "{0} conectado. Reinícialo si estaba abierto."),
    "ai_failed": ("{0} could not be connected: {1}", "No se pudo conectar {0}: {1}"),
    "ai_missing": ("{0} not found.", "No encuentro {0}."),
    "ai_other": ("For any other MCP client, use this configuration:",
                 "Para cualquier otro cliente MCP, usa esta configuración:"),
    "ai_note": ("The AI can edit scenes. To let it act in the game, turn that on in the studio, AI tab.",
                "La IA puede editar escenas. Para que actúe en el juego, dale permiso en el estudio, pestaña IA."),
}
LANG = 0


def pick_language(flag=None):
    if flag:
        return 1 if flag == "es" else 0
    return 1 if (locale.getlocale()[0] or "").lower().startswith(("es", "spanish")) else 0


def t(key, *args):
    return TEXT[key][LANG].format(*args)


class StudioError(Exception):
    pass


# --- dónde está cada cosa ----------------------------------------------------
def steam_root():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            return Path(winreg.QueryValueEx(k, "SteamPath")[0])
    except (ImportError, OSError):
        return None


def steam_libraries(root):
    """Bibliotecas de Steam: la principal y las de libraryfolders.vdf, sin repetir."""
    if root is None:
        return []
    out = [Path(root)]
    try:
        text = (Path(root) / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        text = ""
    out += [Path(m.replace("\\\\", "\\")) for m in re.findall(r'"path"\s+"([^"]+)"', text)]
    seen, uniq = set(), []
    for p in out:
        key = os.path.normcase(os.path.normpath(str(p)))
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    return uniq


def first(paths, check):
    return next((p for p in paths if check(p)), None)


class Paths:
    """Todo lo que se ha encontrado; None es que no está."""

    def __init__(self, args):
        # Absolutas: DayZ y el servidor arrancan con cwd en su propia carpeta, y -mod= es relativo a ella.
        libs = steam_libraries(Path(args.steam).resolve() if args.steam else steam_root())
        self.world = getattr(args, "map", None) or DEFAULT_WORLD
        mission_name = "dayzOffline." + self.world
        own_mission = Path(args.mission).resolve() if getattr(args, "mission", None) else None
        self.mission_source = own_mission
        self.build = args.build
        # La escena del tráiler va en su propia carpeta: abrirla no toca la escena de nadie.
        self.example = args.example
        home = default_home()
        self.home = Path(args.home).resolve() if args.home else (
            home.with_name(home.name + "-" + args.example) if args.example else home)
        self.client = Path(args.dayz).resolve() if args.dayz else first(
            [lib / "steamapps/common/DayZ" for lib in libs], lambda p: (p / "DayZ_x64.exe").is_file())

        def has_mission(p):  # noqa: E306
            if own_mission is not None:
                return p.is_dir() and (own_mission / "init.c").is_file()
            return (p / "mpmissions" / mission_name / "init.c").is_file()
        self.server = Path(args.server).resolve() if args.server else first(
            [lib / "steamapps/common/DayZServer" for lib in libs], has_mission)
        if self.server is not None and not has_mission(self.server):
            self.server = None
        self.mods = Path(args.mods).resolve() if args.mods else ROOT / "mod"
        self.expansion = {}
        for wid, _name in EXPANSION:
            d = first([lib / "steamapps/workshop/content" / APP_CLIENT / wid for lib in libs],
                      lambda p: (p / "addons").is_dir())
            if d is not None:
                self.expansion[wid] = d
        self.server_manifest = first(
            [lib / "steamapps" / ("appmanifest_%s.acf" % APP_SERVER) for lib in libs], lambda p: p.is_file())
        self.web = ROOT / "app" / "web" / "dist"
        self.config = self.home / "backend.json"
        self.mission = self.home / "mission" / mission_name
        self.server_cfg = self.home / "server" / "serverDZ.cfg"
        self.profile_server = self.home / "profile-server"
        self.profile_client = self.home / "profile-client"
        self.map_dir = self.home / "data" / "map"
        self.backend_log = self.home / "backend.log"

    def pbo(self, mod):
        return self.mods / mod / "addons" / (mod[1:] + ".pbo")

    @property
    def missing_expansion(self):
        return [name for wid, name in EXPANSION if wid not in self.expansion]

    @property
    def actors(self):
        return not self.missing_expansion and self.pbo(ADAPTER).is_file()

    @property
    def server_exe(self):
        if self.build == "diag":
            return self.client / "DayZDiag_x64.exe" if self.client else None
        return self.server / "DayZServer_x64.exe" if self.server else None

    @property
    def client_exe(self):
        if self.client is None:
            return None
        return self.client / ("DayZDiag_x64.exe" if self.build == "diag" else "DayZ_BE.exe")

    def mod_list(self):
        mods = [str(self.expansion[wid]) for wid, _n in EXPANSION] if self.actors else []
        mods.append(str(self.mods / CORE))
        if self.actors:
            mods.append(str(self.mods / ADAPTER))
        return ";".join(mods)


def default_home():
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) if base else Path.home()) / "DayZSandbox"


# --- diagnóstico ---------------------------------------------------------------
def running_images():
    """Nombres de imagen en marcha, en minúsculas. No usa tasklist: con WMI atascado se cuelga."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                    ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                    ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                    ("exe", wintypes.WCHAR * 260)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    for fn in (k32.Process32FirstW, k32.Process32NextW):
        fn.argtypes = (wintypes.HANDLE, ctypes.POINTER(Entry))
    k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    snap = k32.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if snap == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    out, entry = set(), Entry(size=ctypes.sizeof(Entry))
    try:
        more = k32.Process32FirstW(snap, ctypes.byref(entry))
        while more:
            out.add(entry.exe.lower())
            more = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return out


def udp_ports_in_use():
    """Puertos UDP locales abiertos, leídos de la tabla de Windows."""
    import ctypes
    from ctypes import wintypes
    table = ctypes.WinDLL("iphlpapi").GetUdpTable
    table.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG), wintypes.BOOL)
    table.restype = wintypes.DWORD
    size = wintypes.ULONG(0)
    buf, rc = None, 122
    while rc == 122:  # ERROR_INSUFFICIENT_BUFFER: la tabla puede crecer entre dos llamadas
        buf = ctypes.create_string_buffer(size.value) if size.value else None
        rc = table(buf, ctypes.byref(size), False)
    if rc != 0:
        raise ctypes.WinError(rc)
    # MIB_UDPTABLE: el número de filas y, en cada una, dirección y puerto (este en orden de red).
    rows = int.from_bytes(buf.raw[:4], "little")
    return {int.from_bytes(buf.raw[8 + 8 * i:10 + 8 * i], "big") for i in range(rows)}


def port_free(port, udp=False):
    if udp and sys.platform == "win32":
        # Sin abrir el puerto: hacerlo en todas las redes saca el aviso del firewall para nuestro Python.
        return port not in udp_ports_in_use()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            s.bind(("0.0.0.0" if udp else "127.0.0.1", port))
            return True
        except OSError:
            return False


def read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def read_config(path):
    """Como read_json, pero un fichero que existe y no se puede leer es un error, no un {}.

    Se usa antes de reescribir un fichero: un JSON roto o ilegible no debe acabar pisado.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise StudioError(t("config_bad", path, e)) from e
    try:
        data = json.loads(text)
    except ValueError as e:
        raise StudioError(t("config_bad", path, e)) from e
    if not isinstance(data, dict):
        raise StudioError(t("config_bad", path, type(data).__name__))
    return data


def ports(p, args):
    cfg = read_json(p.config)
    return cfg.get("port", WEB_PORT), cfg.get("bridge_port", BRIDGE_PORT), args.port


def check(p, args, images=None):
    """[(id, "ok"|"warn"|"fail", mensaje, arreglo)], en el orden en que hay que resolverlo."""
    images = running_images() if images is None else images
    out = []

    def add(cid, ok, good, bad, fix, soft=False):
        out.append((cid, "ok", good, "") if ok else (cid, "warn" if soft else "fail", bad, fix))

    add("dayz", p.client is not None, t("client_ok", p.client), t("client_bad"), t("client_fix"))
    add("server", p.server is not None, t("server_ok", p.server), t("server_bad", p.world), t("server_fix"))
    for exe in {str(e): e for e in (p.server_exe, p.client_exe) if e is not None}.values():
        if not exe.is_file():
            out.append(("exe", "fail", t("exe_bad", exe), t("exe_fix")))
    add("mod", p.pbo(CORE).is_file(), t("mod_ok", p.pbo(CORE)), t("mod_bad", p.pbo(CORE)), t("mod_fix"))
    add("web", (p.web / "index.html").is_file(), t("web_ok"), t("web_bad"), t("web_fix"))
    missing = p.missing_expansion or ([] if p.actors else [ADAPTER])
    add("actors", p.actors, t("exp_ok"), t("exp_bad", ", ".join(missing)), t("exp_fix"), soft=True)
    add("steam", "steam.exe" in images, t("steam_ok"), t("steam_bad"), t("steam_fix"))
    games = [n for n in GAME_NAMES if n.lower() in images]
    add("game", not games, t("game_ok"), t("game_bad", ", ".join(games)), t("game_fix"))
    web, bridge, game = ports(p, args)
    # DayZ usa el puerto de juego y los siguientes (consulta de Steam y BattlEye).
    busy = [str(n) for n in (web, bridge) if not port_free(n)]
    busy += ["%d/UDP" % n for n in (game, game + 2) if not port_free(n, udp=True)]
    add("ports", not busy, t("port_ok", "%d, %d, %d/UDP" % (web, bridge, game)),
        t("port_bad", ", ".join(busy)), t("port_fix", p.config))
    ready = p.config.is_file() and p.server_cfg.is_file() and (p.mission / "init.c").is_file()
    add("home", ready, t("home_ok", p.home), t("home_bad"), t("home_fix"), soft=True)
    return out


def report(rows, out=None):
    out = out or sys.stdout
    words = {"ok": ("OK", "OK"), "warn": ("NOTE", "AVISO"), "fail": ("FAIL", "FALLO")}
    for _cid, level, msg, fix in rows:
        print("[%-5s] %s" % (words[level][LANG], msg), file=out)
        if fix:
            print("        -> %s" % fix, file=out)


# --- preparación -----------------------------------------------------------------
def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def server_cfg_text(password, build, mission=MISSION):
    lines = [
        'hostname = "%s (local)";' % PRODUCT,
        'password = "%s";' % password,
        'passwordAdmin = "%s";' % secrets.token_hex(16),
        "maxPlayers = 4;",
        "verifySignatures = 0;",  # servidor local con contraseña: así se probó en Diag y en retail
        "forceSameBuild = 1;",
        "disableVoN = 1;",
        "disable3rdPerson = 0;",
        "disableCrosshair = 0;",
        'serverTime = "SystemTime";',
        "serverTimeAcceleration = 1;",
        "serverTimePersistent = 0;",
        "guaranteedUpdates = 1;",
        "loginQueueConcurrentPlayers = 5;",
        "loginQueueMaxPlayers = 500;",
        "instanceId = 1;",
        "storageAutoFix = 1;",
    ]
    if build == "retail":
        lines.append("BattlEye = 1;")  # DayZServer lo carga igualmente; tiene que ir antes de Missions
    lines += ["class Missions", "{", "\tclass DayZ", "\t{", '\t\ttemplate = "%s";' % mission, "\t};", "};"]
    return "\n".join(lines) + "\n"


def server_build_id(p):
    try:
        m = re.search(r'"buildid"\s+"(\d+)"', p.server_manifest.read_text(encoding="utf-8", errors="replace"))
        return m.group(1) if m else ""
    except (AttributeError, OSError):
        return ""


def copy_mission(p):
    """Copia los ficheros vanilla de la misión, con init.c propio. True si la ha copiado.

    Al cambiar la versión del servidor solo se sustituyen esos ficheros. Lo demás (la partida guardada
    en storage_1, los ajustes de Expansion, carpetas de otros mods) es del usuario y no se toca.
    """
    build = "%s/%s" % (server_build_id(p), MISSION_FORMAT)
    marker = p.mission / MARKER
    if p.mission.exists():
        if not marker.is_file():
            raise StudioError("%s: %s" % (p.mission, MARKER))  # no la creamos nosotros: no se toca
        if read_json(marker).get("server_build") == build and (p.mission / "init.c").is_file():
            return False
    tmp = p.mission.with_name(p.mission.name + ".new")
    if tmp.exists():
        shutil.rmtree(tmp)
    source = p.mission_source or (p.server / "mpmissions" / p.mission.name)
    for src in [f for d in (source, source / "db", source / "env") if d.is_dir() for f in d.iterdir()]:
        rel = src.relative_to(source).as_posix()
        if src.is_file() and MISSION_FILES.fullmatch(rel):
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, tmp / rel)
    core = tmp / "cfgeconomycore.xml"
    if core.is_file():  # <ce folder="..."> son economías de otros mods, y sus carpetas no se copian
        text = core.read_bytes().decode("utf-8", "surrogateescape")
        core.write_bytes(re.sub(r"<ce\b[^>]*?(/>|>.*?</ce>)", "", text, flags=re.S).encode("utf-8", "surrogateescape"))
    write_text(tmp / "init.c", INIT_C)
    (tmp / MARKER).write_text(json.dumps({"server_build": build}), encoding="utf-8")
    if not p.mission.exists():
        os.replace(tmp, p.mission)
        return True
    new = {f.relative_to(tmp).as_posix() for f in tmp.rglob("*") if f.is_file()}
    for old in [f for d in (p.mission, p.mission / "db", p.mission / "env") if d.is_dir() for f in d.iterdir()]:
        rel = old.relative_to(p.mission).as_posix()
        if old.is_file() and MISSION_FILES.fullmatch(rel) and rel not in new:
            old.unlink()
    # La marca va la última: si esto se corta, la próxima vez se repite entero.
    for rel in sorted(new - {MARKER}) + [MARKER]:
        (p.mission / rel).parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp / rel, p.mission / rel)
    shutil.rmtree(tmp)
    return True


def quiet_expansion(p):
    """Sin patrullas de Expansion: por defecto llena el mapa de NPC que se cuelan en el rodaje.

    Si el fichero ya existe no se toca: quien quiera patrullas pone Enabled a 1.
    """
    path = p.mission / "expansion" / "settings" / "AIPatrolSettings.json"
    if p.actors and not path.exists():
        write_text(path, json.dumps({"m_Version": 32, "Enabled": 0}, indent=4) + "\n")


def build_map(p):
    pbo = p.client / "Addons" / ("worlds_%s_data.pbo" % p.world)
    run = subprocess.run([sys.executable, str(ROOT / "tools" / "mapa_satelite.py"), "--pbo", str(pbo),
                          "--out", str(p.map_dir), "--world", p.world], capture_output=True, text=True,
                         errors="replace")
    return run.returncode == 0


def write_peer_config(p):
    for profile in (p.profile_server, p.profile_client):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = peer_config.main(["--config", str(p.config), "--profile", str(profile)])
        if rc != 0:
            raise StudioError(err.getvalue().strip())


def first_scene(actors):
    """La escena de la guía, en el idioma del lanzador. Sin Expansion, dos infectados hacen de actores."""
    doc = read_json(ROOT / "fixtures" / "primera-escena.json")
    doc["entities"] = [e for e in doc["entities"] if e["kind"] != ("infectado" if actors else "actor")]
    for thing in [doc] + doc["entities"] + doc["cameras"]:
        if isinstance(thing["name"], dict):
            thing["name"] = thing["name"][("en", "es")[LANG]]
    return doc


def example_scene(name, actors):
    """Una escena de muestra tal cual se rodó; sin Expansion, se queda sin actores."""
    doc = read_json(ROOT / "fixtures" / ("escena-%s.json" % name))
    doc["entities"] = [e for e in doc["entities"] if actors or e["kind"] != "actor"]
    return doc


def setup(p, say=print):
    # Los dos JSON que se reescriben se leen antes de tocar nada: uno roto es un error, no un {}.
    cfg = {"port": WEB_PORT, "bridge_port": BRIDGE_PORT, **read_config(p.config)}
    state_path = p.home / "studio.json"
    state = read_config(state_path)  # si está roto, no se regenera server_password a escondidas
    p.home.mkdir(parents=True, exist_ok=True)
    # Una escena por mundo: aplicar la de otro mapa da map_mismatch. Chernarus conserva la de siempre.
    scene_name = "scene.json" if p.world == DEFAULT_WORLD else "scene-%s.json" % p.world
    cfg.update({"scene": str(p.home / "data" / scene_name), "web": str(p.web), "map_dir": str(p.map_dir),
                "catalog": str(ROOT / "fixtures" / "catalog-m1.json"), "map": p.world})
    write_text(p.config, json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
    load_config(str(p.config), persist_peer_key=True)  # genera las claves que falten
    write_peer_config(p)
    state.setdefault("server_password", secrets.token_hex(12))
    state["build"] = p.build
    write_text(state_path, json.dumps(state, indent=2) + "\n")
    write_text(p.server_cfg, server_cfg_text(state["server_password"], p.build, p.mission.name))
    scene = Path(cfg["scene"])
    if not scene.exists():
        doc = example_scene(p.example, p.actors) if p.example else first_scene(p.actors)
        if p.world != DEFAULT_WORLD:  # las escenas de muestra son de Chernarus: en otro mundo, vacía
            doc.update(map=p.world, entities=[], cameras=[])
        write_text(scene, json.dumps({"rev": 1, "doc": doc}, ensure_ascii=False) + "\n")
    say(t("setup_mission", p.world) if copy_mission(p) else t("setup_mission_kept"))
    quiet_expansion(p)
    if not (p.map_dir / (p.world + ".png")).is_file():
        say(t("setup_map") if build_map(p) else t("setup_map_bad"))
    say(t("setup_done", p.home))


# --- arranque ----------------------------------------------------------------------
def server_command(p, port):
    args = [str(p.server_exe)]
    if p.build == "diag":
        args.append("-server")
    return args + ["-config=%s" % p.server_cfg, "-profiles=%s" % p.profile_server, "-mission=%s" % p.mission,
                   "-mod=%s" % p.mod_list(), "-port=%d" % port, "-dologs", "-adminlog", "-freezecheck"]


def client_command(p, port, password):
    args = [str(p.client_exe)]
    if p.build == "retail":
        args += ["0", "1", "1", "-exe", "DayZ_x64.exe"]
    return args + ["-mod=%s" % p.mod_list(), "-connect=127.0.0.1", "-port=%d" % port, "-password=%s" % password,
                   "-profiles=%s" % p.profile_client, "-name=Director", "-window", "-x=1280", "-y=720", "-noPause"]


class Api:
    def __init__(self, cfg):
        self.base = "http://127.0.0.1:%d" % cfg["port"]
        self._key = cfg["human_key"]
        # Sin proxies: la clave nunca debe salir hacia un proxy del sistema o del entorno.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": "Bearer " + self._key, "Content-Type": "application/json"})
        with self._opener.open(req, timeout=5) as r:
            return json.loads(r.read().decode("utf-8"))

    def status(self):
        try:
            return self.call("GET", "/api/status")
        except (OSError, ValueError):  # URLError es OSError
            return None

    def login_url(self):
        # El tique va tras «#»: el navegador no lo manda en la petición, y la web lo borra al entrar.
        return "%s/#ticket=%s" % (self.base, self.call("POST", "/api/session/ticket", {})["ticket"])


def wait_for(cond, alive, seconds, step=0.5):
    """True si cond() llega a tiempo; False si se agota el plazo o deja de haber quien lo cumpla."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        if not alive():
            return False
        time.sleep(step)
    return False


def close_windows(pid):
    """WM_CLOSE a las ventanas de ese PID: lo mismo que pulsar la X."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = (proto, wintypes.LPARAM)
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(wintypes.HWND(hwnd)):
            user32.PostMessageW(hwnd, 0x0010, 0, 0)
        return True

    user32.EnumWindows(proto(each), 0)


def close_politely(proc, name, say, seconds=60):
    """Pide el cierre y espera, reenviando WM_CLOSE por si la ventana aparece tarde."""
    if proc is None or proc.poll() is not None:
        return
    end = time.monotonic() + seconds
    step = min(5.0, max(seconds / 2.0, 0.1))
    while True:
        close_windows(proc.pid)
        left = end - time.monotonic()
        if left <= 0:
            say(t("still_open", name))
            return
        try:
            proc.wait(timeout=min(step, left))
            return
        except subprocess.TimeoutExpired:
            continue


def finish_cleanup(step):
    """Ejecuta un paso de limpieza aunque llegue un segundo Ctrl+C mientras tanto."""
    while True:
        try:
            return step()
        except KeyboardInterrupt:
            continue


def close_within(proc, name, say, seconds=60):
    """Cierra con close_politely dentro de un solo plazo: un Ctrl+C durante la espera no lo reinicia."""
    deadline = time.monotonic() + seconds
    finish_cleanup(lambda: close_politely(proc, name, say, max(0.0, deadline - time.monotonic())))


def start(p, args, say=print):
    cfg = read_json(p.config)
    password = read_json(p.home / "studio.json").get("server_password", "")
    server_cmd = server_command(p, args.port)
    client_cmd = client_command(p, args.port, password)
    if args.dry_run:
        say(subprocess.list2cmdline(server_cmd))
        say(subprocess.list2cmdline(client_cmd).replace(password, "***") if password else
            subprocess.list2cmdline(client_cmd))
        return 0
    api = Api(cfg)
    server = client = None
    with open(p.backend_log, "w", encoding="utf-8") as log:
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        backend = subprocess.Popen([sys.executable, str(ROOT / "app" / "backend" / "server.py"),
                                    "--config", str(p.config)], cwd=ROOT, stdout=log, stderr=log, env=env)
        try:
            if not wait_for(lambda: api.status() is not None, lambda: backend.poll() is None, 20):
                say(t("backend_down", p.backend_log))
                return 1
            if not args.no_browser:
                webbrowser.open(api.login_url())
            say(t("running", api.base))
            if args.no_game:
                backend.wait()
                return 0
            say(t("wait_server"))
            server = subprocess.Popen(server_cmd, cwd=p.server_exe.parent)
            if not wait_for(lambda: (api.status() or {}).get("server"),
                            lambda: server.poll() is None and backend.poll() is None, SERVER_WAIT_S, step=1):
                say(t("server_down", p.profile_server) if backend.poll() is None else t("backend_down", p.backend_log))
                return 1
            say(t("server_up"))
            client = subprocess.Popen(client_cmd, cwd=p.client_exe.parent)
            while backend.poll() is None and server.poll() is None:
                time.sleep(1)
            say(t("server_down", p.profile_server) if server.poll() is not None else
                t("backend_down", p.backend_log))
            return 1
        except KeyboardInterrupt:
            return 0
        finally:
            if client is not None and p.build == "retail":
                finish_cleanup(lambda: say(t("client_note")))
            elif client is not None:
                close_within(client, "DayZ", say)
            close_within(server, "DayZ Server", say)
            if finish_cleanup(backend.poll) is None:
                finish_cleanup(backend.terminate)  # es nuestro, sin ventana, y guarda la escena en cada cambio
                finish_cleanup(lambda: backend.wait(timeout=10))
            finish_cleanup(lambda: say(t("stopped")))


# --- conectar una IA ----------------------------------------------------------------
AI_NAME = "dayz-sandbox"
AI_CLIENTS = {"claude": "Claude Code", "codex": "Codex"}


def facade_command(p):
    """Cómo arranca un cliente MCP la fachada. Lleva la ruta de la configuración, nunca una clave."""
    return [sys.executable, str(ROOT / "app" / "mcp" / "facade.py"), "--config", str(p.config)]


def register(client, exe, command):
    """None si queda registrado; si no, el motivo. Lo escribe el propio cliente, no nosotros."""
    scope = ["-s", "user"] if client == "claude" else []

    def run(*args):
        return subprocess.run([exe, "mcp", *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL, timeout=60)
    try:
        if client == "claude":  # no deja añadir dos veces; quita solo nuestra entrada, si existe
            run("remove", *scope, AI_NAME)
        r = run("add", *scope, AI_NAME, "--", *command)
    except (OSError, subprocess.TimeoutExpired) as e:
        return str(e)
    return None if r.returncode == 0 else (r.stderr or r.stdout).strip() or "exit %d" % r.returncode


def connect_ai(p, wanted=None, say=print, ask=input):
    if not read_config(p.config).get("ai_key"):
        raise StudioError(t("ai_no_home"))
    command, failed = facade_command(p), False
    for client, label in AI_CLIENTS.items():
        if wanted and client not in wanted:
            continue
        exe = shutil.which(client)
        if exe is None:
            say(t("ai_missing", label))
            failed = failed or bool(wanted)
            continue
        if not wanted:
            try:
                answer = ask(t("ai_ask", label, AI_NAME))
            except EOFError:
                answer = ""
            if answer.strip().lower() not in ("y", "yes", "s", "si", "sí"):
                continue
        problem = register(client, exe, command)
        say(t("ai_added", label) if problem is None else t("ai_failed", label, problem))
        failed = failed or problem is not None
    say(t("ai_other"))
    say(json.dumps({"mcpServers": {AI_NAME: {"command": command[0], "args": command[1:]}}},
                   ensure_ascii=False, indent=2))
    say(t("ai_note"))
    return 1 if failed else 0


def world_arg(value):
    if not WORLD_RE.fullmatch(value):
        raise argparse.ArgumentTypeError("nombre de mundo no válido: %r" % value)
    return value


def main(argv=None):
    global LANG
    ap = argparse.ArgumentParser(prog="studio", description="%s %s" % (PRODUCT, VERSION))
    ap.add_argument("command", choices=("doctor", "setup", "start", "connect-ai"))
    ap.add_argument("--home", help="working folder / carpeta de trabajo")
    ap.add_argument("--map", type=world_arg, default=DEFAULT_WORLD, help="world / mundo (p. ej. enoch)")
    ap.add_argument("--mission", help="carpeta de la misión propia (mapas de comunidad)")
    ap.add_argument("--example", choices=("trailer",), help="open a sample scene in its own folder")
    ap.add_argument("--build", choices=("diag", "retail"), default="diag")
    ap.add_argument("--dayz", help="DayZ folder")
    ap.add_argument("--server", help="DayZ Server folder")
    ap.add_argument("--steam", help="Steam folder")
    ap.add_argument("--mods", help="folder with " + CORE)
    ap.add_argument("--port", type=int, default=2302, help="game port")
    ap.add_argument("--lang", choices=("en", "es"))
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-game", action="store_true", help="only the web UI")
    ap.add_argument("--dry-run", action="store_true", help="print the game command lines and exit")
    ap.add_argument("--client", action="append", choices=tuple(AI_CLIENTS),
                    help="connect-ai: connect this one without asking")
    ap.add_argument("--version", action="version", version=VERSION)
    args = ap.parse_args(argv)
    LANG = pick_language(args.lang)
    p = Paths(args)
    try:
        if args.command == "connect-ai":
            return connect_ai(p, args.client)
        rows = check(p, args)
        if args.command == "doctor":
            report(rows)
            return 1 if any(r[1] == "fail" for r in rows) else 0
        # setup no necesita el juego, Steam ni la web en marcha; --no-game y --dry-run, tampoco.
        skip = {"steam", "game", "ports", "web"} if args.command == "setup" else set()
        if args.command == "start" and (args.no_game or args.dry_run):
            skip = {"steam", "game"} | ({"ports"} if args.dry_run else set())
        failed = [r for r in rows if r[1] == "fail" and r[0] not in skip]
        if failed:
            report(failed)
            print(t("blocked"))
            return 1
        if args.command == "setup":
            setup(p)
            return 0
        first_time = any(r[0] == "home" and r[1] != "ok" for r in rows)
        if not args.dry_run:  # tras actualizar el ZIP o el juego, las rutas cambian; --dry-run no escribe nada
            setup(p, say=print if first_time else lambda _m: None)
        return start(p, args)
    except StudioError as e:
        print("%s: %s" % (PRODUCT, e), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
