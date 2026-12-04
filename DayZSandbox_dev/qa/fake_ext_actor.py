"""Extension DSBX_QA_X_Actor para fake_peer (prefijo act_, RPC 26102810..26102819).

Homologo Python de la extension de S3 (brief 2026-11-14-m1-f0.3-s3-brief.md §2-§3). Simula un mundo pequeno
(actores, decorado, ambiente, un infectado de combate) y produce lecturas CRUDAS a partir de ese mundo simulado:
posiciones integradas paso a paso, eventos nativos de gesto (callback ligado, OnFinish con su ``pCanceled``,
estado de animacion) y contadores. Ninguna columna se copia de lo pedido ni se calcula como etiqueta.

Relojes: los trabajos de comportamiento (ONCE/HOLD/LOOP/ROAM) integran un reloj virtual (``dtsum_ms``) mas rapido
que el real para que 10 min de ROAM quepan en la prueba offline; el tick de cada fila es ``start_tick + dtsum``.
Los gestos corren en tiempo real del peer (``local_ms``).

Modset: si junto a la configuracion del peer hay ``s3_modset.json`` con ``{"expansion": false}``, el peer arranca
"sin Expansion" (el runner lo escribe antes de relanzar el servidor, como un reinicio con otro modset).
"""

import json
import math
import os
import re
import threading
from pathlib import Path

import wire
from fake_peer import FakeExt

PREFIX = "act_"
RPC_BASE = 26102810

FIX_DIR = Path(__file__).resolve().parent / "fixtures"
PROBE_ACTOR_SRC = (
    Path(__file__).resolve().parent
    / "probe"
    / "DayZSandbox_QA"
    / "scripts"
    / "5_Mission"
    / "DSBX_QA_X_Actor.c"
)

_PROBE_BARE_READS = {
    "threat_case": ("GetStr", "threat"),
    "settle_window_ms": ("GetNum", "settleF"),
    "radius_m": ("GetNum", "radiusF"),
    "combat_wait_ms": ("GetNum", "combatWaitF"),
}


def probe_resets_optional(key: str) -> bool:
    """True when the real probe reads ``key`` with a bare GetStr/GetNum.

    Those helpers zero the out-param on entry, so a bare read replaces the
    documented default by ""/0.0. The fake mirrors that exact behaviour so an
    offline run rejects the same payloads as the probe at this source state.
    """
    spec = _PROBE_BARE_READS.get(key)
    if spec is None:
        return False
    try:
        text = PROBE_ACTOR_SRC.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    call, var = spec
    return f'{call}(args, "{key}", {var});' in text


VERBS = frozenset(
    {
        "act_env_freeze",
        "act_scene_apply",
        "act_reset",
        "act_observe",
        "act_combat_stage",
        "act_behaviour_run",
        "act_emote_run",
    }
)

B_NCOLS = (
    "seq_n", "frame", "tick_ms", "dtsum_ms", "x_m", "y_m", "z_m",
    "wp_x_m", "wp_y_m", "wp_z_m", "dist_center_m", "max_dist_tick_m",
    "dist_mark_m", "settle_dtsum_ms", "settle_max_drift_m", "path_len_m",
    "dest_reached_n", "legs_completed_n", "buildings_near_n", "ticks_checked_n",
    "out_of_radius_ticks_n", "actor_fighting_b", "actor_raised_b",
    "actor_health", "inf_health", "inf_chase_disp_m", "combat_obs_tick_ms",
)
B_SCOLS = ("mark_state", "faction_class", "infected_id")

E_NCOLS = (
    "seq_n", "periodic_seq_n", "frame", "tick_ms", "dtsum_ms", "req_seq_n",
    "cb_inst_id", "max_cb_inst_at_req_n", "expected_emote_id", "observed_emote_id",
    "expected_cmd_id", "anim_cmd_id", "anim_state_n", "on_finish_called_b",
    "raw_p_canceled_b", "cancel_requested_b", "stance_idx", "hands_empty_b",
    "can_play_emote_b", "em_is_playing_b", "em_cb_present_b", "exp_pending_id",
    "post_cleanup_cb_count_n", "foreign_cb_events_n", "req_tick_ms", "start_tick_ms",
    "cancel_req_tick_ms", "end_tick_ms", "cleanup_tick_ms", "actor_fighting_b",
    "actor_raised_b", "actor_health", "inf_health", "inf_chase_disp_m",
    "combat_obs_tick_ms",
)
E_SCOLS = ("emote_key", "row_kind", "emote_state", "observed_end_cause", "infected_id", "faction_class")

O_NCOLS = ("x_m", "y_m", "z_m", "health_01")
O_SCOLS = ("actor_id", "real_class", "slot_name", "item_class")

SPEED = 400.0  # ms virtuales por ms real en los trabajos de comportamiento
VSTEP_MS = 50.0
# r4: 4.8 m/s y no 5.0. A 5.0 m/s el actor pasaba por dm = 15.0 m exacto en la fila de t = 1000 ms (20 m de recorrido,
# 2.5 m por fila de 500 ms): el evaluador lo declara quantization_boundary (s3_eval.py:192,1395). Con 4.8 m/s las filas
# caen en 17.6, 15.2, 12.8 ... 3.2 y 1.28 m: ninguna a menos de 2e-3 m de 0.5, 1.5 o 15.0.
ONCE_SPEED_MPS = 4.8
WALK_SPEED_MPS = 4.0
STOP_RADIUS_M = 1.3
SETTLE_DELAY_MS = 3000.0  # t_s = t_in + 3000 ms de dtsum (brief, enmienda del 24-nov, punto 2)

EMOTE_START_DELAY_MS = 300.0
EMOTE_START_DELAY_SPERF_MS = 130.0  # S-perf (cancel_retry_ms > 0): mediana medida en la partida real f3924d8
EMOTE_PLAY_MS = 900.0
# S-perf (cancel_retry_ms > 0, como la sonda con m_CancelRetryMs > 0: sin cierre anticipado
# sticky) el clap del motor acaba SOLO a los 3,0 s de arrancar (partida real f3924d8, cb_normal).
EMOTE_NATURAL_FINISH_MS = 3000.0
EMOTE_DRAIN_MS = 200.0
EMOTE_DRAIN_INTERRUPT_MS = 40.0
EMOTE_CLEANUP_MS = 50.0
EMOTE_LATE_START_MS = 300.0
DORMANT_SLEEP_MS = 550.0  # eAIState_Dormant.Guard(): sin waypoints ni jugadores, la FSM se duerme ~550 ms
RETAIN_CAP = 256
# r4: casos que no reciben job_stop: la sonda los cierra sola en "done" tras post_watch_ms de quietud
# (brief §2.3 y §4 S4; s3_eval.py:2603-2631). Igual que TickEmote / SettleAfterCleanup en DSBX_QA_X_Actor.c.
SELF_CLOSE_CASES = frozenset({"never_starts", "interrupt_between_samples", "stale_callback_isolation"})
HOLD_CASES = frozenset({"never_starts", "cancel_before_start", "interrupt_between_samples"})
HANDS_CLEAR_DELAY_TICKS = 2
HOLD_CLEAR_MS = 1000.0
WAIT_CLEAR_MS = 2500.0
STICKY_FINISH_MS = 1800.0
STICKY_RETRY_MS = 500.0
STICKY_UNTIL_MS = 8000.0
INV_WAIT_MS = 2000.0
INV_BUSY_MS = 400.0
CANPLAY_DIAG_MS = 1000.0
STICKY_KEYS = frozenset({"clap", "move", "down", "come", "tauntthink"})
FINITE_KEYS = frozenset({"nod", "shake", "shrug"})
FINITE_FINISH_MS = 4000.0
# Mini-sonda S3 (29-nov): con la FSM dormida a mitad el gesto queda congelado y no llega a su
# OnFinish normal. nod/shrug/move/come duran mas que el letargo; shake/clap/down/tauntthink
# terminan antes de que el Guard() de Dormant vuelva a dar SUCCESS (mini_server_diag.txt).
DORMANT_FREEZE_KEYS = frozenset({"nod", "shrug", "move", "come"})


def _dormant_sleep_ms():
    raw = os.environ.get("DSBX_QA_DORMANT_MS", "").strip()
    if not raw:
        return DORMANT_SLEEP_MS
    try:
        return max(0.0, float(raw))
    except ValueError:
        return DORMANT_SLEEP_MS


CHARACTERS = frozenset(
    ["SurvivorM_" + n for n in (
        "Mirek", "Boris", "Denis", "Elias", "Francis", "Guo", "Hassan", "Indar", "Jose",
        "Kaito", "Lewis", "Manua", "Niki", "Oliver", "Peter", "Quinn", "Rolf", "Seth", "Taiki")]
    + ["SurvivorF_" + n for n in (
        "Eva", "Frida", "Gabi", "Helga", "Irena", "Judy", "Keiko", "Linda", "Maria", "Naomi")]
)
ITEM_SLOT = {
    "RadarCap_Black": "Headgear",
    "BaseballCap_Black": "Headgear",
    "HikingJacket_Black": "Body",
    "CargoPants_Black": "Legs",
    "HunterPants_Autumn": "Legs",
    "AthleticShoes_Black": "Feet",
    "AssaultBag_Black": "Back",
    "Armband_Red": "Armband",
}
DEFAULT_GEAR = (("Shoulder", "DefaultShoulderStrap"),)  # equipo con el que "nace" un actor (se barre)
OBSTACLE = (4510.0, 4530.0, 10335.0, 10350.0)  # hangar: x0, x1, z0, z1 (inalcanzable desde el llano)
URBAN_CENTER = (4400.0, 9800.0)
FACTIONS = {"qa_hostile": "eAIFactionRaiders"}


def _r6(v):
    return round(float(v), 6)


def _r3(v):
    return round(float(v), 3)


def _dist(x1, z1, x2, z2):
    return math.hypot(x2 - x1, z2 - z1)


def _load_catalog():
    try:
        data = json.loads((FIX_DIR / "s3_emotes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    cat = {}
    for entry in data.get("catalog") or []:
        cat[entry["emote_key"]] = (int(entry["emote_id"]), int(entry["cmd_id"]))
    return cat


def _probe_read(env_key, rel_path):
    """Fuente real de la sonda: override por entorno o el fichero del worktree (None si ilegible)."""
    override = os.environ.get(env_key, "").strip()
    path = Path(override) if override else Path(__file__).resolve().parent / rel_path
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


_C_NOISE_RE = re.compile(
    r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"", re.DOTALL)


def _strip_c_comments_and_strings(src):
    """Sustituye comentarios y literales de C por espacios conservando saltos de linea.

    Una sola pasada: ``//...`` hasta fin de linea, ``/*...*/`` multilinea y literales
    ``"..."`` con escapes. El texto devuelto tiene las mismas lineas/columnas utiles para
    el analisis de delimitadores, pero sin ruido que pueda simular una llamada real.
    """
    def _blank(match):
        return "".join(ch if ch == "\n" else " " for ch in match.group(0))

    return _C_NOISE_RE.sub(_blank, src)


def _balanced_body(src, header_re):
    """Cuerpo ``{...}`` balanceado de la primera funcion cuyo encabezado casa header_re.

    ``src`` debe venir ya limpio de comentarios/literales. Devuelve None si no aparece el
    encabezado o si las llaves no quedan balanceadas.
    """
    match = header_re.search(src)
    if not match:
        return None
    open_brace = src.find("{", match.end())
    if open_brace < 0:
        return None
    depth = 0
    for i in range(open_brace, len(src)):
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[open_brace + 1:i]
    return None


def _probe_end_additive_mode():
    """Como cierra DsbxEndAdditive de verdad: 'end', 'finish' (p13) o 'invalid'.

    P1 (Sol): un fichero ilegible/faltante no puede tomar la rama cb_normal. Tampoco vale
    el texto crudo: comentar ``// EndCallbackCommand();`` o dejarlo solo en un literal no
    es una llamada real. Se limpia el ruido, se acota el cuerpo balanceado de
    ``void DsbxEndAdditive()`` y se exige ``EndCallbackCommand(...)`` antes de clasificar
    ``CMD_ACTIONINT_FINISH``. Sin llamada real el fake falla cerrado ('invalid': el gesto
    queda colgado hasta el timeout, nunca se aprueba).
    """
    src = _probe_read("DSBX_QA_W_ACTOR", Path("probe") / "DayZSandbox_QA" / "scripts"
                      / "4_World" / "DSBX_QA_W_Actor.c")
    if src is None:
        return "invalid"
    clean = _strip_c_comments_and_strings(src)
    body = _balanced_body(clean, re.compile(r"\bvoid\s+DsbxEndAdditive\s*\("))
    if body is None:
        return "invalid"
    if not re.search(r"\bEndCallbackCommand\s*\(", body):
        return "invalid"
    if re.search(r"\bCMD_ACTIONINT_FINISH\b", body):
        return "finish"
    return "end"


def _probe_end_additive_has_finish():
    """Compatibilidad: True si el cierre no es el END real (incluye ''invalido'')."""
    return _probe_end_additive_mode() != "end"


def _probe_wakeup_info():
    """Lee la sonda real para saber si DsbxWakeActor existe y quien lo llama.

    El fake no usa un flag por defecto. ``create``/``setemote`` despiertan una vez, pero sin
    jugadores la FSM vuelve a Dormant ~550 ms despues: si no hay un wake por tick (``tick``)
    el actor se duerme a mitad de gesto y OnFinish normal nunca llega. ``tick`` se lee del
    override de ``CurrentWaypoint``, que es la bomba que pide cada tick DSBX_QA_X_Actor.OnTick.
    """
    info = {"ok": False, "reason": "", "definition": False, "setemote": False, "create": False,
            "tick": False}
    sources = [
        _probe_read("DSBX_QA_EXP_BACKEND", Path("probe") / "DayZSandbox_QA_Expansion" / "scripts"
                    / "4_World" / "DSBX_QA_Exp_Backend.c"),
        _probe_read("DSBX_QA_X_ACTOR", Path("probe") / "DayZSandbox_QA" / "scripts"
                    / "5_Mission" / "DSBX_QA_X_Actor.c"),
    ]
    if sources[0] is None:
        info["reason"] = "unreadable"
        return info
    for src in sources:
        if src is None:
            continue
        define = src.find("void DsbxWakeActor(")
        if define >= 0 and "StartDefault()" in src[define:define + 1200]:
            info["definition"] = True
        start = src.find("override void SetEmote(")
        # S-perf anade `override bool WakeActor(` (wake roam_tick) entre SetEmote y PendingEmote: la region de
        # SetEmote termina en el primero de los dos, o quitar el wake de setemote pasaria desapercibido.
        ends = [e for e in (src.find("override bool WakeActor(", start),
                            src.find("override int PendingEmote(", start)) if e > start]
        end = min(ends) if ends else -1
        if start >= 0 and end > start and "DsbxWakeActor(" in src[start:end]:
            info["setemote"] = True
        start = src.find("override PlayerBase CreateActor(")
        end = src.find("override void ReleaseActor(", start)
        if start >= 0 and end > start and "DsbxWakeActor(" in src[start:end]:
            info["create"] = True
        start = src.find("override vector CurrentWaypoint(")
        end = src.find("override bool TargetPositionIsFinal(", start)
        if start >= 0 and end > start and 'DsbxWakeActor("tick")' in src[start:end]:
            info["tick"] = True
    info["ok"] = bool(info["definition"] and info["setemote"])
    if not info["ok"]:
        info["reason"] = "missing_wakeup" if info["definition"] or info["setemote"] else "no_wakeup"
    return info


def _inside_obstacle(x, z):
    return OBSTACLE[0] <= x <= OBSTACLE[1] and OBSTACLE[2] <= z <= OBSTACLE[3]


def _buildings_near(x, z):
    return 5.0 if _dist(x, z, URBAN_CENTER[0], URBAN_CENTER[1]) <= 60.0 else 0.0


def _roam_dest(k, p0, radius, seed, bad):
    """Destino k determinista en el anillo [0.35R, 0.75R] alrededor de P0 (o a 22 m si ``bad``)."""
    ang = (k * 2.399963 + seed * 0.7) % (2.0 * math.pi)
    if bad:
        r = 22.0
    else:
        frac = (k * 0.37 + 0.11 * seed) % 1.0
        r = radius * (0.35 + 0.40 * frac)
    return p0[0] + r * math.cos(ang), p0[1] + r * math.sin(ang)


class Beh:
    """Trabajo de comportamiento sobre un actor: integra el movimiento en tiempo virtual."""

    def __init__(self, ext, jid, actor_id, mode, threat, args, wps, fault):
        self.ext = ext
        self.jid = jid
        self.actor_id = actor_id
        self.mode = mode
        self.threat = threat
        self.fault = fault
        # Clave ausente: mismo contrato que GetNum/GetStr nuevos (conservan el default).
        self.step = float(args.get("sample_step_ms", 500.0))
        self.duration = float(args.get("duration_ms", 0.0))
        self.reach_timeout = float(args.get("reach_timeout_ms", 30000.0))
        self.settle_window = float(args.get("settle_window_ms", 10000.0))
        self.radius = float(args.get("radius_m", 15.0))
        self.seed = int(args.get("seed_n", 1.0))
        a = ext.actors[actor_id]
        self.p = [a["x"], a["z"]]
        self.p0 = (a["x"], a["z"])
        self.wps = list(wps)
        self.start_tick = ext.jobs.get_start_tick_ms(jid)
        self.vt = 0.0
        self.carry = 0.0
        self.seq = 0
        self.next_sample = 0.0
        self.last_emit_vt = None
        self.state = "en_ruta"
        self.done = False
        self.tidx = 0
        self.dwell_until = -1.0
        self.blocked_ms = 0.0
        self.path_len = 0.0
        self.max_dist = 0.0
        self.dest_reached = 0
        self.legs = 0
        self.ticks_checked = 0
        self.out_ticks = 0
        self.t_in = None  # primer tick con ||pos - M|| < 1.5 m (llegada)
        self.settle_start = None  # t_s = t_in + SETTLE_DELAY_MS (enmienda 24-nov, punto 2)
        self.settle_pos = None
        self.settle_drift = 0.0
        self.roam_k = 0
        # r6: un ONCE real dura >= 17 s; con el reloj comprimido (SPEED) el trabajo del fake acababa en ~45 ms y ya
        # estaba "done" cuando caducaba un lease corto. Con un lease corto (< 2 s) el trabajo no cierra antes de
        # 2 * lease + 800 ms de tiempo real, asi que sigue en marcha cuando caduca y el contrato comun lo falla por
        # lease_expired. Con el lease normal (3 s) no cambia nada.
        lease_ms = float(getattr(ext.peer, "lease_ms", 3000.0))
        self.min_real_ms = 2.0 * lease_ms + 800.0 if lease_ms < 2000.0 else 0.0
        self.real_ms = 0.0
        if mode in ("ONCE", "LOOP") and self.wps:
            self.target = self.wps[0]
        else:
            self.target = tuple(self.p0)
        if mode == "ROAM" and fault != "roam_stand_still":
            # r4: el primer destino ya vale en la primera fila (la sonda lo manda en el primer tick, SendRoamDest);
            # antes la marca era P0 mismo (anillo = 0 m) y el evaluador la veia fuera de [0.35 r, 0.75 r].
            self.target = _roam_dest(0, self.p0, self.radius, self.seed, False)
            self.roam_k = 1

    # ------------------------------------------------------------------ fisica
    def _walk(self, speed):
        tx, tz = self.target
        d = _dist(self.p[0], self.p[1], tx, tz)
        if d <= STOP_RADIUS_M:
            return True
        step = speed * VSTEP_MS / 1000.0
        nx = self.p[0] + (tx - self.p[0]) * min(1.0, step / d)
        nz = self.p[1] + (tz - self.p[1]) * min(1.0, step / d)
        if _inside_obstacle(nx, nz):
            self.blocked_ms += VSTEP_MS
            return False
        self.path_len += _dist(self.p[0], self.p[1], nx, nz)
        self.p[0], self.p[1] = nx, nz
        return _dist(nx, nz, tx, tz) <= STOP_RADIUS_M

    def _substep(self):
        """Avanza un paso virtual de VSTEP_MS."""
        self.vt += VSTEP_MS
        engaged = self.threat == "require_threat" and self.ext.combat is not None
        if self.mode == "ONCE":
            if not engaged and self.state in ("en_ruta", "en_marca"):
                self._walk(ONCE_SPEED_MPS)
            dm = _dist(self.p[0], self.p[1], self.target[0], self.target[1])
            if self.state == "en_ruta" and dm < 1.5:
                self.state = "en_marca"
                self.t_in = self.vt
            if self.state == "en_ruta":
                if self.blocked_ms >= 3000.0 and not engaged:
                    self.state = "no_alcanzada"
                    self.done = True
                elif self.vt >= self.reach_timeout - 500.0:
                    self.state = "agotado"
                    self.done = True
            if self.state == "en_marca":
                # P_settle es la posicion en t_s = t_in + 3000 ms de dtsum, no la del primer tick dentro.
                if self.settle_start is None and self.vt >= self.t_in + SETTLE_DELAY_MS:
                    self.settle_start = self.vt
                    self.settle_pos = (self.p[0], self.p[1])
                if self.settle_start is not None:
                    self.settle_drift = max(
                        self.settle_drift, _dist(self.p[0], self.p[1], self.settle_pos[0], self.settle_pos[1])
                    )
                    if self.vt - self.settle_start >= self.settle_window + self.step + 100.0:
                        self.done = True
        elif self.mode == "HOLD":
            if self.vt >= self.duration:
                self.done = True
        elif self.mode == "LOOP":
            if self.dwell_until >= 0.0:
                if self.vt >= self.dwell_until:
                    self.dwell_until = -1.0
                    self.tidx = (self.tidx + 1) % len(self.wps)
                    self.target = self.wps[self.tidx]
            elif self._walk(WALK_SPEED_MPS):
                self.dest_reached += 1
                self.legs += 1
                self.dwell_until = self.vt + 1000.0
            if self.vt >= self.duration:
                self.done = True
        elif self.mode == "ROAM":
            a = self.ext.actors.get(self.actor_id)
            drift = float(a.get("drift_m") or 0.0) if a else 0.0
            if drift > 0.0 and a is not None:
                # p12: locomocion residual tras INTERRUPT de move saca al actor del radio.
                self.p[0] = self.p0[0] + drift
                a["drift_m"] = 0.0
                a["x"], a["z"] = self.p[0], self.p[1]
            if self.fault != "roam_stand_still":
                if self.dwell_until >= 0.0:
                    if self.vt >= self.dwell_until:
                        self.dwell_until = -1.0
                        bad = self.fault == "roam_ignore_radius" and self.roam_k == 2
                        self.target = _roam_dest(self.roam_k, self.p0, self.radius, self.seed, bad)
                        self.roam_k += 1
                elif self._walk(WALK_SPEED_MPS):
                    self.dest_reached += 1
                    self.legs += 1
                    self.dwell_until = self.vt + 7000.0
            dc = _dist(self.p[0], self.p[1], self.p0[0], self.p0[1])
            if dc > self.radius:
                self.out_ticks += 1
            if self.vt >= self.duration:
                self.done = True
        dc = _dist(self.p[0], self.p[1], self.p0[0], self.p0[1])
        self.max_dist = max(self.max_dist, dc)
        self.ticks_checked += 1
        a = self.ext.actors.get(self.actor_id)
        if a is not None:
            a["x"], a["z"] = self.p[0], self.p[1]

    # ------------------------------------------------------------------ filas
    def row(self):
        self.seq += 1
        tx, tz = self.target
        dm = _dist(self.p[0], self.p[1], tx, tz)
        # El reloj virtual va SPEED veces mas rapido que el real: el tick de la fila es el instante real en
        # que la fila se produce (start_tick + vt / SPEED), asi una lectura posterior del actor (act_observe,
        # reloj local) nunca queda por detras de las filas de un trabajo ya terminado (r14 (ii), r16).
        tick = self.start_tick + self.vt / SPEED
        state = self.state
        if self.mode == "ONCE" and self.fault == "fsm_is_final_as_reached" and self.done and state != "en_marca":
            state = "en_marca"  # defecto inyectado: toma el fin de la FSM por llegada
        comb = self.ext.combat_cols(self.actor_id, self.vt / 1000.0, tick)
        settle_dtsum = 0.0 if self.settle_start is None else self.vt - self.settle_start
        nums = [
            self.seq, self.ext.peer.frame, _r3(tick), _r3(self.vt),
            _r6(self.p[0]), 0.0, _r6(self.p[1]),
            _r6(tx), 0.0, _r6(tz),
            _r6(_dist(self.p[0], self.p[1], self.p0[0], self.p0[1])), _r6(self.max_dist),
            _r6(dm), _r3(settle_dtsum), _r6(self.settle_drift), _r6(self.path_len),
            self.dest_reached, self.legs, _buildings_near(self.p0[0], self.p0[1]), self.ticks_checked,
            self.out_ticks, comb["fighting"], comb["raised"],
            comb["actor_health"], comb["inf_health"], comb["disp"], comb["obs_tick"],
        ]
        return nums, [state, comb["faction"], comb["infected_id"]]

    def advance(self, real_dt_ms):
        self.real_ms += real_dt_ms
        self.carry += real_dt_ms * SPEED
        while not self.done and self.carry >= VSTEP_MS:
            self.carry -= VSTEP_MS
            if self.vt >= self.next_sample:
                if self.last_emit_vt is None or self.vt > self.last_emit_vt:
                    n, s = self.row()
                    self.ext.jobs.append_row(self.jid, n, s)
                    self.last_emit_vt = self.vt
                self.next_sample += self.step
            self._substep()
        if self.done:
            if self.real_ms < self.min_real_ms:
                return False  # r6: el trabajo sigue en marcha hasta su tiempo real minimo (lease corto)
            n, s = self.row()
            self.ext.jobs.append_row(self.jid, n, s)
            self.last_emit_vt = self.vt
            return True
        return False


class Req:
    """Una peticion de gesto sobre un actor (un monitor por peticion, vive en el peer)."""

    def __init__(self, ext, seq, actor_id, key, case, fault, now, args):
        self.ext = ext
        self.seq = seq
        self.actor_id = actor_id
        self.key = key
        self.case = case
        self.fault = fault
        self.eid, self.cmd = ext.catalog[key]
        self.t_req = now
        self.step = float(args.get("sample_step_ms", 250.0))
        self.start_timeout = float(args.get("start_timeout_ms", 5000.0))
        self.finish_timeout = float(args.get("finish_timeout_ms", 15000.0))
        self.cancel_retry = float(args.get("cancel_retry_ms", 0.0) or 0.0)
        self.post_watch = float(args.get("post_watch_ms", 3000.0))
        self.row_seq = 0
        self.periodic_seq = 0
        self.next_periodic = now + self.step
        self.cb_max = ext.cb_counter
        self.cb = 0
        self.obs_id = 0
        self.anim_cmd = 0
        self.anim_state = 0
        self.on_finish = 0
        self.raw_p = -1
        self.cancel_requested = 0
        self.blocked = case in ("never_starts", "cancel_before_start", "stale_callback_isolation")
        self.playing = 0
        self.cb_present = 0
        self.pending = self.eid
        self.post_cb = 0
        self.foreign = 0
        # require_combat: como la sonda (TickWaitCombat) la peticion solo sale cuando el combate vigente esta acreditado
        # (FSM de combate activo); hasta entonces req_tick_ms = 0 (partida da90e8c: FSM ~0.8 s tras AddTarget).
        self.req_tick = 0.0 if case == "require_combat" else now
        if self.req_tick > 0.0 and ext.wakeup.get("setemote"):
            # IssueRequest -> SetEmote: el backend despierta la FSM una vez (DsbxWakeActor("setemote")).
            ext.note_wake(self.actor_id, now)
        self.start_tick = 0.0
        self.cancel_tick = 0.0
        self.end_tick = 0.0
        self.cleanup_tick = 0.0
        self.settle_tick = 0.0  # r4: inicio de la quietud cuando no hay limpieza (mutante accept_stale_cb)
        self.cause = ""
        self.state = "pedido"
        start_delay = EMOTE_START_DELAY_SPERF_MS if self.cancel_retry > 0.0 else EMOTE_START_DELAY_MS
        self.start_due = None if (self.blocked or case == "require_combat") else now + start_delay
        if case == "interrupt_between_samples":
            self.start_due = None
        self.finish_due = None
        self.sticky_due = None
        self.stuck_move_timeout_due = None
        self.drain_due = None
        self.cleanup_due = None
        self.late_due = None
        self.old_cb = 0
        self.old_due = None
        self.job = None
        self.post_job = None
        self.retained = []
        self.post_claimed = False
        self.done_at = None
        self.drain_ms = EMOTE_DRAIN_MS
        self.interrupt_phase = 0
        self.interrupt_due = None
        self.canceled_label = ""
        self.wait_hands = False
        self.wait_clear = False
        self.wait_inv = False
        self.hold_deadline = 0.0
        self.last_sticky_ms = 0.0
        self.last_finite_ms = 0.0
        self.last_canplay_diag = 0.0
        self.inv_deadline = 0.0
        self.finite_due = None
        self.cleanup_row_done = False
        self.dormant_retired = False

    # ------------------------------------------------------------------ lectura
    def can_play(self):
        if self.blocked:
            return 0
        if self.ext.hands_item(self.actor_id) is not None:
            return 0
        if self.ext.inv_busy(self.actor_id):
            return 0
        if self.ext.cmd_mod(self.actor_id):
            return 0
        return 1

    def _cleanup_ready(self):
        if self.ext.hands_item(self.actor_id) is not None:
            return False
        if self.ext.inv_busy(self.actor_id):
            return False
        if self.ext.cmd_mod(self.actor_id):
            return False
        return True

    def frozen(self, now):
        """Gesto ligado que la FSM dormida deja de simular: no avanza a su OnFinish normal.

        Solo nod/shrug/move/come duran mas que el letargo (~550 ms tras el wake); el resto
        termina antes (DORMANT_FREEZE_KEYS). Una cancelacion pedida no se congela: el stop del
        runner sigue cerrando por Cancel() (mini: nod move/shrug/come solo cerraron con el stop).
        """
        if self.key not in DORMANT_FREEZE_KEYS:
            return False
        if self.cancel_requested:
            return False
        if not (self.cb_present or self.playing):
            return False
        return self.ext.is_dormant(self.actor_id, now)

    def row(self, kind, now):
        self.row_seq += 1
        p_seq = 0
        if kind == "periodic":
            self.periodic_seq += 1
            p_seq = self.periodic_seq
        ext = self.ext
        elapsed = (now - ext.combat_t0) / 1000.0 if ext.combat else 0.0
        comb = ext.combat_cols(self.actor_id, elapsed, now)
        state, raw, cause = self.state, self.raw_p, self.cause
        if self.fault == "canceled_as_done" and self.on_finish and self.state == "cancelado":
            state, raw, cause = "terminado", 0, "cb_normal"  # defecto: falsea solo las filas exportadas
        nums = [
            self.row_seq, p_seq, ext.peer.frame, _r3(now), _r3(now - self.t_req), self.seq,
            self.cb, self.cb_max, self.eid, self.obs_id,
            self.cmd, self.anim_cmd, self.anim_state, self.on_finish,
            raw, self.cancel_requested, 0, 0 if self.ext.hands_item(self.actor_id) is not None else 1,
            self.can_play(), self.playing, self.cb_present, self.pending,
            self.post_cb, self.foreign, _r3(self.req_tick), _r3(self.start_tick),
            _r3(self.cancel_tick), _r3(self.end_tick), _r3(self.cleanup_tick), comb["fighting"],
            comb["raised"], comb["actor_health"], comb["inf_health"], comb["disp"],
            comb["obs_tick"],
        ]
        svals = [self.key, kind, state, cause, comb["infected_id"], comb["faction"]]
        return nums, svals

    def emit(self, kind, now):
        nums, svals = self.row(kind, now)
        for jid in (self.job, self.post_job):
            if jid is not None and self.ext.jobs.get_state(jid) == "running":
                self.ext.jobs.append_row(jid, nums, svals)
                return
        self.retained.append((nums, svals))
        while len(self.retained) > RETAIN_CAP:
            self.retained.pop(0)

    def quiet_since(self):
        """Instante desde el que corre post_watch_ms en los casos que se cierran solos (None si aun no hay)."""
        if self.cleanup_tick > 0.0:
            return self.cleanup_tick
        if self.settle_tick > 0.0:
            return self.settle_tick
        return None

    # ------------------------------------------------------------------ transiciones nativas
    def bind_callback(self, now):
        """DsbxOnBound + OnStateChange(STATE_NONE -> STATE_NORMAL)."""
        self.ext.cb_counter += 1
        late = self.cancel_requested == 1
        if late:
            self.post_cb += 1
        else:
            self.cb = self.ext.cb_counter
        wrong = self.fault == "wrong_emote_played" and not late
        self.obs_id = 59 if wrong else self.eid
        self.anim_cmd = 1110 if wrong else self.cmd
        self.anim_state = 7
        self.start_tick = now
        self.playing = 1
        self.cb_present = 1
        if not late:
            self.state = "en_curso"
        self.emit("event", now)

    def finish_normal(self, now):
        self.on_finish = 1
        self.raw_p = 0
        self.cause = "cb_normal"
        self.end_tick = now
        self.pending = 0
        self.playing = 0
        self.cb_present = 0
        self.state = "terminado"
        self.emit("event", now)

    def cancel(self, now, cause):
        if self.cancel_requested:
            return
        self.cancel_requested = 1
        self.cancel_tick = now
        no_clear = (self.fault == "no_clear_on_timeout" and cause == "timeout") or (
            self.fault == "no_clear_after_start" and self.cb_present
        )
        if not no_clear:
            self.pending = 0
        if self.blocked:
            self.blocked = False
        if self.ext.hands_item(self.actor_id) is not None:
            self.ext.clear_hands(self.actor_id, processing=True)
        self.canceled_label = "agotado" if cause == "timeout" else "cancelado"
        if self.cb_present:
            self.drain_due = now + self.drain_ms
            self.state = "en_curso"
        else:
            self.state = self.canceled_label
            if self.pending != 0:
                self.late_due = now + EMOTE_LATE_START_MS
            if self._cleanup_ready():
                self.cleanup_tick = now
                self.cleanup_row_done = True
        self.emit("event", now)

    def on_finish_canceled(self, now):
        self.on_finish = 1
        self.raw_p = 1
        self.cause = "cb_canceled"
        self.end_tick = now
        self.state = self.canceled_label
        self.emit("event", now)
        self.cleanup_due = now + EMOTE_CLEANUP_MS

    def cleanup(self, now):
        self.playing = 0
        self.cb_present = 0
        if not self._cleanup_ready():
            return
        self.cleanup_tick = now
        self.cleanup_row_done = True
        self.emit("event", now)

    # ------------------------------------------------------------------ avance
    def tick(self, now):
        ext = self.ext
        if self.case == "require_combat" and self.req_tick == 0.0 and self.state == "pedido":
            elapsed = (now - ext.combat_t0) / 1000.0 if ext.combat else 0.0
            if ext.combat_cols(self.actor_id, elapsed, now)["fighting"] == 1.0:
                self.req_tick = now
                if ext.wakeup.get("setemote"):
                    ext.note_wake(self.actor_id, now)
                self.emit("event", now)
        if self.wait_clear:
            stuck = ext.leftover_never_clears and (now - self.t_req) < WAIT_CLEAR_MS
            if stuck:
                return
            cmd_m = 1 if ext.cmd_mod(self.actor_id) else 0
            if ext.leftover_never_clears:
                ext.wait_clear_logs.append(
                    "wait_clear timeout key=%s cb=1 playing=1 cmd_action=0 cmd_mod=%s"
                    % (self.key, cmd_m))
            ext.release_cmd_mod(self.actor_id, force=True)
            self.playing = 0
            self.cb_present = 0
            self.wait_clear = False
            if self.case in HOLD_CASES:
                self.wait_hands = True
                self.hold_deadline = now + HOLD_CLEAR_MS
                return
            self.emit("event", now)
            return
        if self.wait_hands:
            held = ext.hands_item(self.actor_id)
            if held is not None:
                if now >= self.hold_deadline and self.job is not None:
                    self.wait_hands = False
                    ext.jobs.end_job(self.job, "failed", "spawn_failed:hands_busy")
                return
            if ext.create_in_hands(self.actor_id) is None:
                self.wait_hands = False
                if self.job is not None:
                    ext.jobs.end_job(self.job, "failed", "spawn_failed:create_null")
                return
            self.wait_hands = False
            self.emit("event", now)
        if self.wait_inv:
            if ext.inv_busy(self.actor_id) and now < self.inv_deadline:
                return
            self.wait_inv = False
            if self.case != "require_combat":
                self.req_tick = now
                if ext.wakeup.get("setemote"):
                    ext.note_wake(self.actor_id, now)
                self.start_due = now + EMOTE_START_DELAY_MS
                self.emit("event", now)
            return
        if self.old_due is not None and now >= self.old_due:
            self.old_due = None
            self.foreign += 1
            if self.fault == "accept_stale_cb":
                # defecto: atribuye el OnFinish del callback anterior a la peticion nueva
                self.cb = self.old_cb
                self.obs_id = self.eid
                self.anim_cmd = self.cmd
                self.anim_state = 7
                self.start_tick = now
                self.on_finish = 1
                self.raw_p = 0
                self.cause = "cb_normal"
                self.end_tick = now
                self.state = "terminado"
                self.settle_tick = now
            self.emit("event", now)
        if (self.case == "stale_callback_isolation" and self.foreign >= 1 and not self.cancel_requested
                and self.fault != "accept_stale_cb"):
            # como TickActive en DSBX_QA_X_Actor.c: el callback ajeno ya llego y la peticion no arranca nunca;
            # la sonda la retira (cancelacion por plazo, estado "agotado") y deja correr la quietud.
            self.cancel(now, "timeout")
        if self.start_due is not None and now >= self.start_due and not self.cancel_requested:
            self.start_due = None
            if ext.is_dormant(self.actor_id, now):
                # fix19: FSM dormida -> Expansion_SetEmote deja exp_pending_id sin consumidor.
                # El gesto no liga callback; la sonda lo retira en TickActive (start_timeout).
                self.dormant_retired = True
                ext.dormant_logs.append(
                    "dormant key=%s case=%s cb=0 pending=%s" % (self.key, self.case, self.pending))
            else:
                if self.actor_id in ext.graph_poisoned:
                    # p12: tras INTERRUPT de move, CanPlayEmote=1 pero PlayEmote no liga callback.
                    pass
                else:
                    self.bind_callback(now)
                # Igual que el motor: un gesto one-shot (p.ej. nod) termina solo; cancel_after_start
                # tambien puede acabar antes del job_stop del runner.
                if self.case in ("normal", "cancel_after_start"):
                    if self.key in STICKY_KEYS:
                        # Con cancel_retry (S-perf) la sonda no corta el sticky a 1,8 s:
                        # el clap acaba solo a los 3,0 s del arranque, como el motor.
                        self.sticky_due = now + (
                            EMOTE_NATURAL_FINISH_MS
                            if self.key == "clap" and self.cancel_retry > 0.0
                            else STICKY_FINISH_MS)
                    elif ext.finite_never_finishes and self.key in FINITE_KEYS:
                        self.finite_due = now + FINITE_FINISH_MS
                    else:
                        self.finish_due = now + EMOTE_PLAY_MS
        if self.late_due is not None and now >= self.late_due:
            self.late_due = None
            self.bind_callback(now)
            self.finish_due = now + EMOTE_PLAY_MS
        # Mini-sonda: sin wake por tick la FSM vuelve a Dormant a mitad del gesto y no avanza a su
        # OnFinish normal; la sonda lo retira en finish_timeout y lo cierra en la quietud (dormant_retired).
        frozen = self.frozen(now)
        if frozen:
            self.dormant_retired = True
        if (self.sticky_due is not None and now >= self.sticky_due and self.on_finish == 0
                and not frozen):
            age = now - self.start_tick
            if age <= STICKY_UNTIL_MS:
                ext.sticky_logs.append(
                    "sticky_finish key=%s rel=%s playing=%s fight=0" % (self.key, age, self.playing))
                self.last_sticky_ms = now
                self.sticky_due = now + STICKY_RETRY_MS
                if not self.cancel_requested:
                    # P1: si la sonda no manda el END real (bloque ausente/ilegible o sin
                    # EndCallbackCommand), no se aprueba: el cierre queda colgado hasta el
                    # finish_timeout, como p13. 'finish' solo afecta a move; 'invalid' a todo
                    # gesto sticky no-clap.
                    broken = ext.p13_move_end_finish_stuck and (
                        self.key == "move" or (ext.end_additive_invalid and self.key != "clap"))
                    if broken:
                        # p13: END+FINISH no cierra move; sigue en_curso hasta finish_timeout
                        # y alli cae en cb_canceled (fila agotado -> cancelado).
                        if self.stuck_move_timeout_due is None:
                            self.stuck_move_timeout_due = self.start_tick + self.finish_timeout
                    # p12: INTERRUPT en move da OnFinish(true). clap INTERRUPT da cb_normal.
                    elif ext.additive_interrupt_nonclap and self.key != "clap":
                        self.on_finish_canceled(now)
                        ext.graph_poisoned.add(self.actor_id)
                        a = ext.actors.get(self.actor_id)
                        if a is not None:
                            a["drift_m"] = 40.0
                    else:
                        self.finish_normal(now)
                        self.done_at = now + 100.0
            else:
                self.sticky_due = None
        if (self.stuck_move_timeout_due is not None and self.on_finish == 0 and not frozen
                and not self.cancel_requested and now >= self.stuck_move_timeout_due):
            self.stuck_move_timeout_due = None
            self.state = "agotado"
            self.emit("event", now)
            self.canceled_label = "cancelado"
            self.on_finish_canceled(now)
            self.done_at = now + 100.0
        if self.finite_due is not None and now >= self.finite_due and self.on_finish == 0 and not frozen:
            age = now - self.start_tick
            if age >= FINITE_FINISH_MS and age <= STICKY_UNTIL_MS:
                ext.finite_logs.append(
                    "finite_finish key=%s rel=%s playing=%s" % (self.key, age, self.playing))
                self.last_finite_ms = now
                self.finite_due = now + STICKY_RETRY_MS
                if not self.cancel_requested:
                    self.finish_normal(now)
                    self.done_at = now + 100.0
            else:
                self.finite_due = None
        if self.finish_due is not None and now >= self.finish_due and not frozen:
            self.finish_due = None
            if self.cancel_requested:
                self.playing = 0
                self.cb_present = 0
                self.emit("event", now)
            else:
                self.finish_normal(now)
                self.done_at = now + 100.0
        if (frozen and self.start_tick > 0.0 and self.on_finish == 0
                and not self.cancel_requested
                and now - self.start_tick >= self.finish_timeout):
            # TickActive (DSBX_QA_X_Actor.c): sin OnFinish en finish_timeout la sonda pide cancelacion
            # (agotado); en la partida real el stop de los 15 s cierra con pCanceled=1.
            self.state = "agotado"
            self.emit("event", now)
            self.cancel(now, "timeout")
        if self.start_tick <= 0.0 and self.req_tick > 0.0 and not self.cancel_requested and self.can_play() == 0:
            if self.last_canplay_diag <= 0.0 or now - self.last_canplay_diag >= CANPLAY_DIAG_MS:
                proc = 1 if ext.inv_busy(self.actor_id) else 0
                cmd_m = 1 if ext.cmd_mod(self.actor_id) else 0
                ext.canplay_logs.append(
                    "can_play_false key=%s case=%s proc=%s cmd_mod=%s"
                    % (self.key, self.case, proc, cmd_m))
                self.last_canplay_diag = now
        if (self.start_tick <= 0.0 and not self.cancel_requested
                and self.case not in ("require_combat", "post_stop_watch")
                and self.start_due is None and self.req_tick > 0.0
                and now - self.req_tick >= self.start_timeout):
            # TickActive: si el gesto no ligo callback en start_timeout (manos ocupadas o FSM
            # dormida) la sonda lo retira con BeginCancel(agotado, timeout).
            self.cancel(now, "timeout")
        if self.interrupt_due is not None and now >= self.interrupt_due:
            self.interrupt_due = None
            if self.cb_present and not self.cancel_requested:
                self.cancel(now, "interrupt")
        if self.drain_due is not None and now >= self.drain_due:
            self.drain_due = None
            self.on_finish_canceled(now)
        if self.cleanup_due is not None and now >= self.cleanup_due:
            self.cleanup_due = None
            self.cleanup(now)
        if self.cancel_requested and not self.cleanup_row_done:
            ext.release_cmd_mod(self.actor_id, force=True)
            if not self.cb_present and self._cleanup_ready():
                self.cleanup_tick = self.cancel_tick
                self.cleanup_row_done = True
                self.emit("event", now)
            elif now - self.cancel_tick >= 1000.0 + self.post_watch:
                cmd_m = 1 if ext.cmd_mod(self.actor_id) else 0
                ext.cleanup_logs.append(
                    "cleanup key=%s cmd_action=0 cmd_mod=%s"
                    % (self.key, cmd_m))
                if cmd_m:
                    self.cause = "cmd_mod_stuck"
                    ext.cleanup_logs.append("cmd_mod_stuck key=%s cmd_mod=1" % self.key)
                if self._cleanup_ready():
                    self.cleanup_tick = now
                self.cleanup_row_done = True
                self.emit("event", now)
        if self.case == "require_combat" and self.state == "pedido" and self.req_tick > 0.0 and now >= self.req_tick + 300.0:
            self.state = "rechazado"
            self.emit("event", now)
            self.done_at = now + 1000.0
            if self.fault == "combat_emote_as_done":
                # defecto: ignora el combate y marca el gesto como terminado
                self.on_finish = 1
                self.raw_p = 0
                self.cause = "cb_normal"
                self.end_tick = now
                self.state = "terminado"
                self.emit("event", now)
        running = any(j is not None and ext.jobs.get_state(j) == "running" for j in (self.job, self.post_job))
        while running and now >= self.next_periodic:
            self.next_periodic += self.step
            self.emit("periodic", now)
            if self.case == "interrupt_between_samples" and self.periodic_seq == 1 and self.interrupt_phase == 0:
                # la peticion arranca justo despues de la muestra P_1 y se cancela mucho antes de P_2
                self.interrupt_phase = 1
                self.drain_ms = EMOTE_DRAIN_INTERRUPT_MS
                self.start_due = now + 30.0
                self.interrupt_due = now + 100.0


class ActorFakeExt(FakeExt):
    def __init__(self):
        self.peer = None
        self.jobs = None
        self.expansion = True
        self.catalog = {}
        self.core_start = 0.0
        self.reg_tick = 0.0
        self.force_unavailable = False
        self.props_n = 0
        self.tracked_props = []
        self.foreign_objects = []
        self.actors = {}
        self.env = {"frozen": 0.0, "hour": 12.0, "minute": 0.0, "fog": 0.0, "overcast": 0.0, "rain": 0.0}
        self.last = {}
        self._clear_last("")
        self.mutations = 0
        self.combat = None
        self.combat_t0 = 0.0
        self.behs = {}
        self.reqs = {}
        self.actor_reqs = {}
        self.job_reqs = {}
        self.cb_counter = 0
        self.req_counter = 0
        self._exp_cache = None
        self._flag_path = None
        self._ticks_n = 0
        self.leftover_never_clears = False
        self.leftover_cmd_mod_never_clears = False
        self.leftover_cmd_mod_delete_fails = False
        self.finite_never_finishes = False
        self.sticky_logs = []
        self.finite_logs = []
        self.wait_clear_logs = []
        self.canplay_logs = []
        self.cleanup_logs = []
        self.job_stop_idle_logs = []
        self.additive_interrupt_nonclap = False
        self.end_additive_mode = _probe_end_additive_mode()
        self.end_additive_invalid = self.end_additive_mode == "invalid"
        self.p13_move_end_finish_stuck = self.end_additive_mode != "end"
        self.wakeup = _probe_wakeup_info()
        self.wakeup_ok = bool(self.wakeup["ok"])
        self.tick_wake = bool(self.wakeup.get("tick"))
        self.dormant_logs = []
        self.graph_poisoned = set()

    def _clear_last(self, op_id):
        self.last = {
            "id": op_id, "status": "", "reason": "", "validate": 0.0, "cap_drop": 0.0, "revalidate": 0.0,
            "first_effect": -1.0, "reject": 0.0, "props": 0.0, "actors": 0.0, "deleted": 0.0, "env": 0.0,
        }

    # ------------------------------------------------------------------ ciclo de vida
    def init(self, peer, jobs):
        self.peer = peer
        self.jobs = jobs
        self.catalog = _load_catalog()
        self.core_start = max(0.001, peer.local_ms())
        try:
            # el peer real trae `config`; el _StubPeer del oraculo no (sin config: expansion por defecto, sin flag)
            cfg_attr = getattr(peer, "config", None)
            if cfg_attr is None:
                raise TypeError("peer sin config")
            cfg = Path(str(cfg_attr))
            self._flag_path = cfg.parent / "s3_restart.flag"
            modset = json.loads((cfg.parent / "s3_modset.json").read_text(encoding="utf-8"))
            self.expansion = bool(modset.get("expansion", True))
        except (OSError, ValueError, TypeError):
            self.expansion = True

    def handles(self, verb, role):
        return role == "server" and verb in VERBS

    def _available(self):
        return self.expansion and not self.force_unavailable

    def _ensure_reg(self):
        if self.expansion and self.reg_tick == 0.0:
            self.reg_tick = max(self.core_start, self.peer.local_ms())

    def _now(self):
        return self.peer.local_ms()

    # S-perf crea sus actores en perf_step_apply y los registra aqui: el runner ya no llama
    # act_scene_apply para el banco (crearia un segundo juego con los mismos ids).
    def bench_register(self, actors_n):
        for a in range(int(actors_n)):
            x = 7508.0 + (a % 2) * 15.0
            z = 7470.0 - (a // 2) * 15.0
            char = "SurvivorM_Mirek" if a % 2 == 0 else "SurvivorF_Eva"
            self.actors[f"a{a}"] = {
                "x": float(x),
                "z": float(z),
                "real_class": "eAI_" + char,
                "items": [],
            }
        if actors_n:
            self._ensure_reg()

    def is_dormant(self, aid, now):
        """FSM dormida: sin waypoints y sin wake reciente.

        eAIState_Dormant.Guard() solo deja dormir al actor quieto y sin waypoints
        (eaistate_dormant.c:27-86); OnEntry hace DisableSimulation(true) (:8). Cada wake
        (create/setemote/tick) reinicia el reloj: sin jugadores vuelve a dormir a los
        ``DSBX_QA_DORMANT_MS`` (550 ms). El wake por tick de la sonda, si existe, lo mantiene
        despierto mientras el gesto sigue vivo; sin el, el gesto se congela a mitad.
        """
        a = self.actors.get(aid)
        if a is None:
            return False
        if a.get("waypoints"):
            return False
        last = a.get("last_wake", a.get("born", now))
        return (now - last) >= _dormant_sleep_ms()

    def note_wake(self, aid, now):
        a = self.actors.get(aid)
        if a is not None:
            a["last_wake"] = now

    def _req_keeps_awake(self, req):
        """Peticion con gesto pendiente/en curso: el tick wake la mantiene despierta."""
        if req.on_finish == 1 or req.cancel_requested:
            return False
        for jid in (req.job, req.post_job):
            if jid is not None and self.jobs.get_state(jid) == "running":
                return True
        return False

    def hands_item(self, aid):
        a = self.actors.get(aid)
        if a is None:
            return None
        return a.get("hands")

    def inv_busy(self, aid):
        a = self.actors.get(aid)
        if a is None:
            return False
        until = a.get("inv_busy_until", 0.0)
        return until > 0.0 and self._now() < until

    def cmd_mod(self, aid):
        a = self.actors.get(aid)
        if a is None:
            return False
        return bool(a.get("cmd_mod"))

    def release_cmd_mod(self, aid, force=False):
        # leftover_cmd_mod_never_clears: FINISH/END/Cancel no sueltan (clap ONETIME).
        # force=True = DeleteCommandModifier_Action.
        if self.leftover_cmd_mod_delete_fails:
            return
        if self.leftover_cmd_mod_never_clears and not force:
            return
        a = self.actors.get(aid)
        if a is None:
            return
        a["cmd_mod"] = 0

    def clear_hands(self, aid, processing=False):
        """El borrado no es inmediato: el slot sigue ocupado HANDS_CLEAR_DELAY_TICKS ticks."""
        a = self.actors.get(aid)
        if a is None:
            return
        if a.get("hands"):
            a["hands_clear_left"] = HANDS_CLEAR_DELAY_TICKS
        if processing:
            a["inv_busy_until"] = self._now() + INV_BUSY_MS

    def _advance_hands_clear(self):
        for a in self.actors.values():
            left = a.get("hands_clear_left")
            if not left:
                continue
            a["hands_clear_left"] = left - 1
            if a["hands_clear_left"] <= 0:
                a["hands"] = None
                a.pop("hands_clear_left", None)

    def put_foreign(self, cls, *, inside_crate=False):
        """Objeto ajeno al registro de la sonda: al lado o en cargo de WoodenCrate."""
        rec = {"cls": cls, "alive": True, "loc": "world"}
        if inside_crate:
            crate = next((p for p in self.tracked_props if p["cls"] == "WoodenCrate"), None)
            if crate is None:
                raise AssertionError("no WoodenCrate tracked")
            rec["loc"] = "cargo"
            crate["cargo"].append(rec)
        self.foreign_objects.append(rec)
        return rec

    def attach_ex(self, actor, slot, item):
        """CreateAttachmentEx: en eAI Headgear y Armband fallan (RPT/apply parcial b7da90b)."""
        if slot in ("Headgear", "Armband"):
            return False
        actor["items"].append((slot, item))
        return True

    def attach_world(self, actor, slot, item):
        """CreateObjectEx + LocalTakeEntityToTargetAttachmentEx."""
        actor["items"].append((slot, item))
        return True

    def create_in_hands(self, aid):
        """Replica CreateInHands: null si el slot sigue ocupado (C viejo sin espera)."""
        a = self.actors.get(aid)
        if a is None or a.get("hands"):
            return None
        a["hands"] = "WoodenLog"
        return a["hands"]

    # ------------------------------------------------------------------ combate (lecturas)
    def combat_cols(self, actor_id, elapsed_s, tick):
        c = self.combat
        if c is None or c["actor_id"] != actor_id:
            return {"fighting": 0.0, "raised": 0.0, "actor_health": 100.0 if actor_id in self.actors else 0.0,
                    "inf_health": 0.0, "disp": 0.0, "obs_tick": 0.0, "faction": "", "infected_id": ""}
        # Partida da90e8c: AddTarget inmediato, SetIsFightingFSM ~0.8 s despues; IsFighting() vanilla sigue 0.
        fsm = 1.0 if elapsed_s >= 0.8 else 0.0
        return {
            "fighting": fsm,
            "raised": fsm,
            "actor_health": _r3(max(1.0, 100.0 - 0.5 * elapsed_s)),
            "inf_health": _r3(max(1.0, 100.0 - 0.8 * elapsed_s)),
            "disp": _r3(0.3 * elapsed_s),
            "obs_tick": _r3(tick),
            "faction": c["faction_class"],
            "infected_id": c["infected_id"],
        }

    # ------------------------------------------------------------------ ordenes
    def on_start_op(self, op, args_unpacked, raw_args):
        verb = op["verb"]
        self._ensure_reg()
        if verb == "act_observe":
            return self._observe(op.get("qa_fault", ""))
        if verb == "act_reset":
            # la limpieza de lo propio corre siempre, tambien con el lease caducado (comun:45; E1)
            return self._reset()
        if not self.peer.lease_valid():
            return ("error", "lease_expired", wire.empty_payload())
        if verb == "act_env_freeze":
            return self._env_freeze(args_unpacked)
        if verb == "act_scene_apply":
            return self._scene_apply(op, args_unpacked)
        if verb == "act_combat_stage":
            return self._combat_stage(args_unpacked)
        if verb == "act_behaviour_run":
            return self._behaviour_run(op, args_unpacked)
        if verb == "act_emote_run":
            return self._emote_run(op, args_unpacked)
        return ("rejected", "unknown_verb", wire.empty_payload())

    def _bad(self, suffix=""):
        reason = "bad_args:" + suffix if suffix else "bad_args"
        return ("rejected", reason, wire.empty_payload())

    def _env_freeze(self, au):
        nums = au["num"]
        if "freeze_b" not in nums or float(nums["freeze_b"]) not in (0.0, 1.0):
            return self._bad()
        frozen = float(nums["freeze_b"])
        for key, env_key in (("hour_n", "hour"), ("minute_n", "minute"), ("fog", "fog"),
                             ("overcast", "overcast"), ("rain", "rain")):
            if key in nums:
                self.env[env_key] = float(nums[key])
                self.mutations += 1
        if self.env["frozen"] != frozen:
            self.mutations += 1
        self.env["frozen"] = frozen
        payload = wire.pack_payload(
            scalars_num={
                "weather_frozen_b": self.env["frozen"], "hour_n": self.env["hour"], "minute_n": self.env["minute"],
                "fog": self.env["fog"], "overcast": self.env["overcast"], "rain": self.env["rain"],
                "tick_ms": _r3(self._now()), "frame": self.peer.frame,
            }
        )
        return ("done", "", payload)

    def _exp_stamp(self):
        if self._exp_cache is None:
            import s3_eval

            self._exp_cache = s3_eval.compute_exp_stamp_at_commit(self.peer.git_head)
        return self._exp_cache

    def _observe(self, fault=""):
        now = self._now()
        rows = []
        for aid, a in sorted(self.actors.items()):
            items = a["items"]
            if fault == "obs_class_mismatch":
                # mutante S-perf obs_class_mismatch: cada actor muestra una prenda fuera de required_classes
                items = [(slot, "GhillieSuit_Tan") for slot, _item in items] or [("Body", "GhillieSuit_Tan")]
            for slot, item in items:
                rows.append({"x_m": _r6(a["x"]), "y_m": 0.0, "z_m": _r6(a["z"]), "health_01": 1.0,
                             "actor_id": aid, "real_class": a["real_class"], "slot_name": slot, "item_class": item})
            if not items:
                # r7: un actor vivo sin prendas (escena con wardrobe_spec vacio) tambien da su lectura de posicion: una fila
                # con slot_name e item_class vacios. Sin ella act_observe no devolvia al actor y el e2e del lease caducado
                # no encontraba a actor_1 en el mundo (test_s3_offline.py:6353-6354). Igual que DoObserve en DSBX_QA_X_Actor.c.
                rows.append({"x_m": _r6(a["x"]), "y_m": 0.0, "z_m": _r6(a["z"]), "health_01": 1.0,
                             "actor_id": aid, "real_class": a["real_class"], "slot_name": "", "item_class": ""})
        avail = self._available()
        strs = {
            "core_ver": self.peer.resolve_probe_ver(),
            "adapter_ver": ("dsbx-qa-exp1+" + self._exp_stamp()) if avail else "",
            "backend_class": "DSBX_QA_ExpansionBackend" if avail else "",
            "last_op_id": self.last["id"], "last_op_status": self.last["status"],
            "last_op_reason": self.last["reason"],
        }
        nums = {
            "core_loaded_b": 1.0, "backend_available_b": 1.0 if avail else 0.0,
            "core_start_tick_ms": _r3(self.core_start), "adapter_reg_tick_ms": _r3(self.reg_tick),
            "weather_frozen_b": self.env["frozen"], "world_props_n": float(self.props_n),
            "world_actors_n": float(len(self.actors)), "hour_n": self.env["hour"], "minute_n": self.env["minute"],
            "fog": self.env["fog"], "overcast": self.env["overcast"], "rain": self.env["rain"],
            "last_op_validate_tick_ms": self.last["validate"], "last_op_cap_drop_tick_ms": self.last["cap_drop"],
            "last_op_revalidate_tick_ms": self.last["revalidate"],
            "last_op_first_effect_tick_ms": self.last["first_effect"],
            "last_op_reject_tick_ms": self.last["reject"],
            "last_op_spawned_props_ever_n": self.last["props"], "last_op_spawned_actors_ever_n": self.last["actors"],
            "last_op_deleted_objects_ever_n": self.last["deleted"], "last_op_env_writes_ever_n": self.last["env"],
            "total_mutations_seq_n": float(self.mutations), "tick_ms": _r3(now), "frame": self.peer.frame,
        }
        return ("done", "", wire.pack_payload(strs, nums, O_NCOLS, O_SCOLS, rows))

    # ------------------------------------------------------------------ escena
    def _first_effect(self):
        if self.last["first_effect"] < 0.0:
            self.last["first_effect"] = _r3(self._now())

    def _reject(self, reason):
        self.last["reject"] = _r3(self._now())
        self.last["status"], self.last["reason"] = "rejected", reason
        return ("rejected", reason, wire.empty_payload())

    def _scene_apply(self, op, au):
        strs, nums, rows = au["str"], au["num"], au["rows"]
        mode = strs.get("cap_mode")
        if mode not in ("normal", "no_expansion", "drop_after_validate") or "props_n" not in nums:
            return self._bad()
        props_n = int(nums["props_n"])
        if props_n < 0 or float(nums["props_n"]) != props_n:
            return self._bad()
        fault = op.get("qa_fault", "")
        self._clear_last(op["op_id"])
        # etapa 1: validar (clases, ranuras, capacidad), sin tocar el mundo
        self.last["validate"] = _r3(self._now())
        parsed = []
        for row in rows:
            aid, char = row.get("actor_id"), row.get("character")
            if not isinstance(aid, str) or aid == "" or not isinstance(char, str):
                return self._bad()
            if char not in CHARACTERS:
                return self._reject("unknown_class")
            items = []
            for pair in [p for p in (row.get("wardrobe_spec") or "").split(";") if p]:
                if ":" not in pair:
                    return self._bad()
                slot, item = pair.split(":", 1)
                if item not in ITEM_SLOT:
                    return self._reject("unknown_class")
                if ITEM_SLOT[item] != slot:
                    return self._reject("incompatible_slot")
                items.append((slot, item))
            parsed.append((aid, char, row, items))
        if parsed and (mode == "no_expansion" or not self._available()):
            return self._reject("expansion_unavailable")
        for aid, _c, _r, _i in parsed:
            if aid in self.actors:
                return self._reject("busy")
        # etapa 2: puerta previa a los efectos (la capacidad puede caer entre validar y aplicar)
        if mode == "drop_after_validate" and parsed:
            self.last["cap_drop"] = _r3(self._now())
            self.force_unavailable = True
            self.last["revalidate"] = _r3(self._now())
            if fault == "props_before_actor_check":
                # defecto: crea el decorado y escribe ambiente antes de mirar la capacidad, y luego compensa
                self._first_effect()
                self.last["props"] += props_n
                self.last["deleted"] += props_n
                self.mutations += 2 * props_n
                if "fog" in nums:
                    self.last["env"] += 1
                    self.mutations += 2
            return self._reject("expansion_unavailable")
        # etapa 3: efectos
        self._first_effect()
        for i in range(props_n):
            # Homologo de PropClass(i) en DSBX_QA_X_Actor.c: index 0 = WoodenCrate, resto Barrel_Green.
            # El decorado nace vacio (cargo []); la sonda no mete cargo al crear.
            self.tracked_props.append({"cls": "WoodenCrate" if i == 0 else "Barrel_Green", "cargo": []})
        self.props_n = len(self.tracked_props)
        self.last["props"] += props_n
        self.mutations += props_n
        for key, env_key in (("hour_n", "hour"), ("minute_n", "minute"), ("fog", "fog"),
                             ("overcast", "overcast"), ("rain", "rain")):
            if key in nums:
                self.env[env_key] = float(nums[key])
                self.last["env"] += 1
                self.mutations += 1
        seeded = total = cleared = 0
        state, failed = "observado", ""
        fail_slot = strs.get("fail_slot", "")
        seed = float(nums.get("seed_pre_gear_b", 0.0)) == 1.0
        for aid, char, row, items in parsed:
            born = self._now()
            a = {"x": float(row.get("x_m", 0.0)), "z": float(row.get("z_m", 0.0)), "real_class": "eAI_" + char,
                 "items": list(DEFAULT_GEAR), "hands": None, "cmd_mod": 0,
                 "born": born, "last_wake": born, "waypoints": 0}
            if seed:
                if self.attach_ex(a, "Armband", "Armband_Red") or self.attach_world(a, "Armband", "Armband_Red"):
                    seeded += 1
            total += len(a["items"])
            if fault != "extra_default_gear":  # el defecto omite el barrido y deja el equipo previo
                cleared += len(a["items"])
                a["items"] = []
            for slot, item in items:
                if fail_slot and slot == fail_slot and state == "observado":
                    state, failed = "parcial", f"{aid}:{slot}:{item}"
                    continue
                if not self.attach_ex(a, slot, item) and not self.attach_world(a, slot, item):
                    if state == "observado":
                        state, failed = "parcial", f"{aid}:{slot}:{item}"
                    continue
            self.actors[aid] = a
            self.last["actors"] += 1
            self.mutations += 1
        payload = wire.pack_payload(
            scalars_str={"apply_state": state, "failed_item": failed[:1000]},
            scalars_num={
                "backend_available_b": 1.0 if self._available() else 0.0,
                "created_props_n": float(props_n), "created_actors_n": float(len(parsed)),
                "pre_gear_seeded_n": float(seeded), "pre_sweep_total_n": float(total),
                "pre_gear_cleared_n": float(cleared), "tick_ms": _r3(self._now()), "frame": self.peer.frame,
            },
        )
        self.last["status"] = "done"
        return ("done", "", payload)

    def _reset(self):
        self._clear_last("")
        for jid in list(self.behs):
            if self.jobs.get_state(jid) == "running":
                self.jobs.end_job(jid, "stopped", "reset")
        deleted_actors, deleted_props = len(self.actors), len(self.tracked_props)
        infected = 1 if self.combat is not None else 0
        self.actors.clear()
        # p13: act_reset recrea el mundo; el grafo envenenado del actor anterior no sobrevive al reset.
        self.graph_poisoned.clear()
        # Solo las entidades registradas (m_Props). No recorre cargo ni borra self.foreign_objects.
        self.tracked_props.clear()
        self.props_n = 0
        self.combat = None
        self.force_unavailable = False
        self.mutations += deleted_actors + deleted_props + infected
        payload = wire.pack_payload(
            scalars_num={
                "deleted_actors_n": float(deleted_actors), "deleted_props_n": float(deleted_props),
                "deleted_infected_n": float(infected), "tick_ms": _r3(self._now()), "frame": self.peer.frame,
            }
        )
        return ("done", "", payload)

    def _combat_stage(self, au):
        strs, nums = au["str"], au["num"]
        aid = strs.get("actor_id")
        fkey, cls = strs.get("faction_key"), strs.get("infected_class")
        if not aid or not fkey or not cls or "dist_m" not in nums:
            return self._bad()
        if aid not in self.actors:
            return ("rejected", "unknown_actor", wire.empty_payload())
        if not self._available():
            return ("rejected", "expansion_unavailable", wire.empty_payload())
        if fkey not in FACTIONS:
            return self._bad()
        a = self.actors[aid]
        dist = float(nums["dist_m"])
        self.combat = {"actor_id": aid, "faction_class": FACTIONS[fkey], "infected_id": "infected_1"}
        self.combat_t0 = self._now()
        self.mutations += 1
        payload = wire.pack_payload(
            scalars_str={"infected_id": "infected_1", "faction_class": FACTIONS[fkey]},
            scalars_num={
                "init_dist_m": _r6(dist), "actor_health_init": 100.0, "inf_health_init": 100.0,
                "inf_x0_m": _r6(a["x"] + dist), "inf_z0_m": _r6(a["z"]),
                "tick_ms": _r3(self._now()), "frame": self.peer.frame,
            },
        )
        return ("done", "", payload)

    # ------------------------------------------------------------------ comportamiento
    def _behaviour_run(self, op, au):
        strs, nums, rows = au["str"], au["num"], au["rows"]
        aid, mode = strs.get("actor_id"), strs.get("mode")
        if not aid or not mode or "sample_step_ms" not in nums:
            return self._bad("core")
        step = float(nums["sample_step_ms"])
        if step <= 0.0:
            return self._bad("step")
        # S-perf (fix4b): los opcionales omitidos se rechazan como una sonda desnuda; el motivo va sin sufijo.
        if probe_resets_optional("threat_case") and "threat_case" not in strs:
            return self._bad()
        if probe_resets_optional("settle_window_ms") and "settle_window_ms" not in nums:
            return self._bad()
        # La sonda exige radiusF > 0 (X_Actor.c:1642): con la lectura desnuda de :1634, omitir radius_m deja radiusF a cero.
        if probe_resets_optional("radius_m") and "radius_m" not in nums:
            return self._bad()
        if "radius_m" in nums and float(nums["radius_m"]) <= 0.0:
            return self._bad()
        threat = strs.get("threat_case", "none")
        if threat not in ("none", "require_threat"):
            return self._bad("threat")
        if mode not in ("ONCE", "HOLD", "LOOP", "ROAM"):
            return ("rejected", "unknown_mode", wire.empty_payload())
        if aid not in self.actors:
            return ("rejected", "unknown_actor", wire.empty_payload())
        if not self._available():
            return ("rejected", "expansion_unavailable", wire.empty_payload())
        # Clave ausente: default (GetNum nuevo no machaca; el C viejo ponía 0).
        duration_f = float(nums.get("duration_ms", 0.0))
        reach_f = float(nums.get("reach_timeout_ms", 30000.0))
        settle_f = float(nums.get("settle_window_ms", 10000.0))
        radius_f = float(nums.get("radius_m", 15.0))
        seed_f = float(nums.get("seed_n", 1.0))
        if radius_f <= 0.0 or settle_f <= 0.0 or seed_f < 0.0:
            return self._bad("nums")
        wps = [(float(r["wp_x_m"]), float(r["wp_z_m"])) for r in rows if "wp_x_m" in r and "wp_z_m" in r]
        # Entrada vieja de la partida: ONCE con rows=0 / sin wp_* se rechaza (el C lo hacia con rows != 1).
        if mode == "ONCE" and (reach_f <= 0.0 or len(wps) < 1):
            return self._bad("once_shape")
        if mode == "LOOP" and (duration_f <= 0.0 or len(wps) < 2):
            return self._bad("loop_shape")
        if mode in ("HOLD", "ROAM") and duration_f <= 0.0:
            return self._bad("hold_duration")
        ncol = list(au.get("ncol") or [])
        if rows and ("wp_x_m" not in ncol or "wp_z_m" not in ncol):
            return self._bad("wp_cols")
        jid = op["op_id"]
        err = self.jobs.start_job(self, jid, "actor:" + aid, list(B_NCOLS), list(B_SCOLS), 4, 4096,
                                  900000.0, "stop")
        if err:
            if err == "bad_args":
                return ("rejected", "bad_args:job", wire.empty_payload())
            return ("rejected", err, wire.empty_payload())
        if wps:
            self.actors[aid]["waypoints"] = 1
        self.behs[jid] = Beh(self, jid, aid, mode, threat, nums, wps, op.get("qa_fault", ""))
        return ("done", "", self.jobs.fill_start_read(jid, "actor:" + aid))

    # ------------------------------------------------------------------ gestos
    def _emote_run(self, op, au):
        strs, nums = au["str"], au["num"]
        aid, key, case = strs.get("actor_id"), strs.get("emote_key"), strs.get("test_case")
        cases = ("normal", "require_combat", "cancel_before_start", "cancel_after_start", "post_stop_watch",
                 "interrupt_between_samples", "never_starts", "stale_callback_isolation")
        if not aid or not key or case not in cases:
            return self._bad()
        if probe_resets_optional("combat_wait_ms") and "combat_wait_ms" not in nums:
            return self._bad()
        # X_Actor.c:2235 rechaza combatWaitF <= 0.0; el 0 explicito tambien es bad_args.
        if "combat_wait_ms" in nums and float(nums["combat_wait_ms"]) <= 0.0:
            return self._bad()
        if aid not in self.actors:
            return ("rejected", "unknown_actor", wire.empty_payload())
        if key not in self.catalog:
            return ("rejected", "unknown_emote", wire.empty_payload())
        if not self._available():
            return ("rejected", "expansion_unavailable", wire.empty_payload())
        now = self._now()
        jid = op["op_id"]
        resource = "actor:" + aid
        if case == "post_stop_watch":
            prev = self.actor_reqs.get(aid)
            if prev is None:
                return self._bad("no_req")
            if not prev.cancel_requested:
                return self._bad("no_cancel")
            if prev.job is not None and self.jobs.get_state(prev.job) == "running":
                return self._bad("job_attached")
            if prev.post_claimed:
                return self._bad("no_req")
            err = self.jobs.start_job(self, jid, resource, list(E_NCOLS), list(E_SCOLS), 4, 4096, 900000.0, "stop")
            if err:
                return ("rejected", err, wire.empty_payload())
            prev.post_claimed = True
            prev.post_job = jid
            # r6: el fallo por lease lo hace on_tick (retira el gesto y cierra la fila antes de acabar el trabajo)
            self.jobs.configure_job_faults(jid, ext_handles_deadman=True)
            prev.post_watch = float(nums.get("post_watch_ms", 3000.0))
            prev.step = float(nums.get("sample_step_ms", prev.step))
            prev.next_periodic = now + prev.step
            self.job_reqs[jid] = prev
            for n, s in prev.retained:
                self.jobs.append_row(jid, n, s)
            prev.retained = []
            return ("done", "", self.jobs.fill_start_read(jid, resource))
        if case == "require_combat" and (self.combat is None or self.combat["actor_id"] != aid):
            return ("rejected", "bad_args", wire.empty_payload())
        # Como DoEmoteRun en la sonda: si StartJob rechaza (busy), el gesto anterior no se toca.
        err = self.jobs.start_job(self, jid, resource, list(E_NCOLS), list(E_SCOLS), 4, 4096, 900000.0, "stop")
        if err:
            return ("rejected", err, wire.empty_payload())
        prev_req = self.actor_reqs.get(aid)
        leftover_cb = (
            (prev_req is not None and prev_req.playing and prev_req.on_finish == 0)
            or self.cmd_mod(aid)
        )
        if leftover_cb and self.leftover_never_clears:
            a = self.actors.get(aid)
            if a is not None:
                a["cmd_mod"] = 1
        if leftover_cb and not self.leftover_never_clears:
            # EndStickyEmote only (FINISH). No ServerRequestEmoteCancel: that juncture
            # would interrupt the next clap after it binds.
            prev_req.finish_normal(now)
        if case != "require_combat" and self.combat and self.combat.get("actor_id") == aid:
            self.combat = None
        if case in HOLD_CASES:
            # C arreglo r13: ClearHands no vacía el mismo tick; espera ticks (tope HOLD_CLEAR_MS).
            # C viejo (fd1ba79): ClearHands + GetItemInHands + CreateInHands en el mismo frame -> spawn_failed.
            self.clear_hands(aid)
        self.req_counter += 1
        req = Req(self, self.req_counter, aid, key, case, op.get("qa_fault", ""), now, nums)
        req.job = jid
        self.jobs.configure_job_faults(jid, ext_handles_deadman=True)  # r6: ver on_tick (lease_expired)
        if case == "stale_callback_isolation":
            self.cb_counter += 1
            req.old_cb = self.cb_counter
            req.cb_max = self.cb_counter
            req.old_due = now + 500.0
        if leftover_cb:
            req.wait_clear = True
        if case not in HOLD_CASES and case != "require_combat" and case != "post_stop_watch" and self.inv_busy(aid):
            req.wait_inv = True
            req.inv_deadline = now + INV_WAIT_MS
            req.start_due = None
        if case in HOLD_CASES and not leftover_cb:
            req.wait_hands = True
            req.hold_deadline = now + HOLD_CLEAR_MS
        self.reqs[req.seq] = req
        self.actor_reqs[aid] = req
        self.job_reqs[jid] = req
        if not req.wait_hands and not req.wait_clear:
            req.emit("event", now)
        return ("done", "", self.jobs.fill_start_read(jid, resource))

    # ------------------------------------------------------------------ ticks
    def _graceful_exit(self):
        """Reinicio del servidor pedido por el runner: cierra sin dejar una peticion HTTP a medias."""
        self.peer.alive = False
        for thr in threading.enumerate():
            if "_http_loop" in thr.name:
                thr.join(10.0)
        os._exit(0)

    def on_tick(self, timeslice_s):
        self._ensure_reg()
        self._ticks_n += 1
        if self._flag_path is not None and self._ticks_n % 6 == 0 and self._flag_path.exists():
            self._graceful_exit()
        now = self._now()
        dt_ms = float(timeslice_s) * 1000.0
        self._advance_hands_clear()
        if self.tick_wake:
            # Bomba de despertar por tick: el actor de cada gesto vivo no vuelve a Dormant.
            for wk in self.reqs.values():
                if self._req_keeps_awake(wk):
                    self.note_wake(wk.actor_id, now)
        for jid in list(self.behs):
            beh = self.behs[jid]
            if self.jobs.get_state(jid) != "running":
                self.behs.pop(jid, None)
                continue
            if self.jobs.is_deadman_tripped(jid):
                self.jobs.end_job(jid, "failed", "lease_expired")
                continue
            if beh.advance(dt_ms):
                self.jobs.end_job(jid, "done", "")
        for req in list(self.reqs.values()):
            for j in (req.job, req.post_job):
                if j is not None and self.jobs.get_state(j) == "running" and self.jobs.is_deadman_tripped(j):
                    # r6: la limpieza de lo propio corre antes de fallar el trabajo: el gesto pendiente se retira y la
                    # fila de cierre (exp_pending_id = 0) entra en el trabajo mientras sigue en marcha.
                    if not req.cancel_requested:
                        req.cancel(now, "stop")
                    self.jobs.end_job(j, "failed", "lease_expired")
            req.tick(now)
            if req.job is not None and self.jobs.get_state(req.job) == "running":
                quiet = (req.quiet_since()
                         if req.case in SELF_CLOSE_CASES or req.dormant_retired else None)
                if req.done_at is not None and now >= req.done_at:
                    self.jobs.end_job(req.job, "done", "")
                elif quiet is not None and now - quiet >= req.post_watch:
                    # r4: vigilancia de quietud cumplida: ultima muestra y cierre en "done" sin job_stop.
                    # last_tick debe ser >= cleanup + QUIET_MIN_MS (p12: 2999 < 3000).
                    req.emit("periodic", now)
                    self.jobs.end_job(req.job, "done", "")
                elif now - req.t_req >= 60000.0:
                    self.jobs.end_job(req.job, "done", "")
            if req.post_job is not None and self.jobs.get_state(req.post_job) == "running":
                if (req.cleanup_tick > 0.0 and now - req.cleanup_tick >= req.post_watch) or (
                    req.cancel_requested and now - req.cancel_tick >= 1000.0 + req.post_watch
                ):
                    req.emit("periodic", now)
                    self.jobs.end_job(req.post_job, "done", "")
            if now - req.t_req > 180000.0:
                self.reqs.pop(req.seq, None)

    def on_job_end(self, job_id, state, reason):
        self.behs.pop(job_id, None)
        req = self.job_reqs.get(job_id)
        if req is not None:
            self.graph_poisoned.discard(req.actor_id)
            a = self.actors.get(req.actor_id)
            if a is not None:
                a["drift_m"] = 0.0
        if req is None or job_id != req.job:
            return
        # parada o fallo: no re-cancela un job ya parado/limpiado (S3-08 cancel_in_stopped_job).
        if state in ("stopped", "failed", "expired"):
            if req.cancel_requested or req.cleanup_row_done or req.cleanup_tick > 0.0:
                self.job_stop_idle_logs.append(
                    "job_stop_already_idle key=%s case=%s" % (req.key, req.case))
                return
            req.cancel(self._now(), "stop")

    def on_rpc(self, rpc_type, payload):
        pass

    def on_shutdown(self):
        self.behs.clear()
        self.reqs.clear()


def create_ext(peer, jobs):
    return ActorFakeExt()
