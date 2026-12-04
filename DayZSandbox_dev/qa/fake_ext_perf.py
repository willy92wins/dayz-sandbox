"""Extension S-perf para fake_peer (prefijo perf_, RPC 26102860..26102869).

Simula la escena del spike S-perf: preflight con el modset canonico, carga de los
cuatro escalones, muestreador de ventana sobre el JobMgr comun, snapshots paginados,
censo independiente y guardas de presupuesto. No toca fake_peer.py ni el oraculo.
"""

import json
import math
import os
import re
from pathlib import Path

import wire
from fake_peer import FakeExt

PREFIX = "perf_"
RPC_BASE = 26102860

SERVER_VERBS = frozenset(
    {
        "perf_preflight",
        "perf_step_apply",
        "perf_window_start",
        "perf_snap",
        "perf_budget_check",
    }
)

WINDOW_NCOL = [
    "seq_n",
    "frame",
    "tick_ms",
    "dtsum_ms",
    "avg_fps",
    "alive_roots_n",
    "alive_wardrobe_n",
    "roam_disp_step_m",
    "roam_min_step_m",
    "emote_active_actors_n",
    "emote_cb_cmd1101_actors_n",
    "creatures_moved_step_n",
    "creatures_min_step_m",
]

SNAP_NCOL = [
    "entity_idx_n",
    "kind_code_n",
    "role_code_n",
    "alive_b",
    "wardrobe_n",
    "ai_agent_b",
    "pos_x_m",
    "pos_y_m",
    "pos_z_m",
    "cum_disp_m",
    "wp_legs_n",
    "emote_playing_b",
    "emote_pending_b",
    "emote_cb_id_n",
    "emote_cb_state_n",
    "emote_active_ticks_n",
    "emote_completions_n",
    "foreign_content_b",
]

SNAP_PAGE_SIZE = 15
# Sonda DSBX_QA_X_Perf.c StartJob(..., 8, 4096, ...) para perf_sampler.
# Paginar a 20 reventaria WIRE_CAP=3500 con flotantes largos.
JOB_PAGE_SIZE = 8
JOB_MAX_ROWS = 4096
JOB_MAX_MS = 900000.0
WARMUP_MS = 30000.0
DURATION_MS = 60000.0
SAMPLE_STEP_MS = 1000.0
EXPECTED_ROWS = 61

CENTER_X = 7500.0
CENTER_Z = 7500.0
DIRECTOR_Z = 7495.0
SURFACE_Y = 300.0
CLEAR_RADIUS_M = 65.0

SPAWN_FLAGS_OBJ = 12583972
SPAWN_FLAGS_AI = 12586020
EMOTE_CB_CMD_CLAP = 1101
CREATURE_MIN_STEP = 0.01

STEP_FPS = {"base": 58.0, "fixture": 51.0, "inc1": 44.0, "inc2": 38.5}
OVERLOAD_FPS = 28.0

STEP_SPEC = {
    "base": {
        "k": 0,
        "objects_n": 0,
        "infected_n": 0,
        "animals_n": 0,
        "actors_n": 0,
        "wardrobe_per_actor_n": 0,
        "roots_n": 0,
        "children_n": 0,
        "entities_n": 0,
    },
    "fixture": {
        "k": 1,
        "objects_n": 20,
        "infected_n": 10,
        "animals_n": 3,
        "actors_n": 2,
        "wardrobe_per_actor_n": 5,
        "roots_n": 35,
        "children_n": 10,
        "entities_n": 45,
    },
    "inc1": {
        "k": 2,
        "objects_n": 30,
        "infected_n": 15,
        "animals_n": 5,
        "actors_n": 3,
        "wardrobe_per_actor_n": 5,
        "roots_n": 53,
        "children_n": 15,
        "entities_n": 68,
    },
    "inc2": {
        "k": 3,
        "objects_n": 40,
        "infected_n": 20,
        "animals_n": 6,
        "actors_n": 4,
        "wardrobe_per_actor_n": 5,
        "roots_n": 70,
        "children_n": 20,
        "entities_n": 90,
    },
}

FOREIGN_CHEST_ID = 4101.0
FOREIGN_GARMENT_ID = 4102.0
N4_FOREIGN_ID = 88001.0

ENV_ORIGINALS = "DSBX_FAKE_PERF_DIRECTOR_ORIGINALS"
ENV_JOB_END = "DSBX_FAKE_PERF_JOB_END"
ENV_LEASE_EXPIRED = "DSBX_FAKE_PERF_LEASE_EXPIRED"

AREA_FAULTS = frozenset({"area_not_clear", "n4_foreign", "foreign_present"})

_DEFAULT_ADDONS = (
    "Animal_Canis_Familiaris_Dobermann_ColorBase,"
    "Animal_Canis_Familiaris_German_Shepherd_ColorBase,"
    "DayZExpansion_AI_Scripts,DayZExpansion_Core_Scripts,"
    "DayZSandbox_QA,DayZSandbox_QA_Expansion,access"
)
_DEFAULT_SIG = "world=chernarusplus;addons_n=52;patches_n=319"
_DEFAULT_CLASSES = frozenset(
    {
        "SeaChest",
        "ZmbM_CitizenASkinny_Blue",
        "Animal_CapraHircus_Brown",
        "eAI_SurvivorM_Mirek",
        "eAI_SurvivorF_Eva",
        "Jeans_Blue",
        "TShirt_Beige",
        "AthleticShoes_Blue",
        "BaseballCap_Blue",
        "WorkingGloves_Brown",
    }
)

# Vanilla CfgVehicles scope. Base=0 no se instancia (Willy PRF-02).
# eAI_* no van aqui: ConfigGetInt(scope) no es fiable para Expansion.
VANILLA_SCOPE = {
    "SeaChest": 2,
    "ZmbM_CitizenASkinny_Base": 0,
    "ZmbM_CitizenASkinny_Blue": 2,
    "Animal_CapraHircus_Brown": 2,
    "Jeans_Blue": 2,
    "TShirt_Beige": 2,
    "AthleticShoes_Blue": 2,
    "BaseballCap_Blue": 2,
    "WorkingGloves_Brown": 2,
}
SCOPE0_INFECTED = "ZmbM_CitizenASkinny_Base"
SPAWNABLE_INFECTED = "ZmbM_CitizenASkinny_Blue"


def _is_eai_class(cls):
    return str(cls).startswith("eAI_")


def _config_exists(cls, known):
    return str(cls) in known or str(cls) == SCOPE0_INFECTED


def _vanilla_scope(cls):
    return VANILLA_SCOPE.get(str(cls))


def _load_fixture():
    path = Path(__file__).resolve().parent / "fixtures" / "s_perf_modset.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _surface_y(_x, _z):
    return SURFACE_Y


def _dist_xz(x1, z1, x2, z2):
    return math.hypot(float(x1) - float(x2), float(z1) - float(z2))


def spawn_pos_object(idx, y=SURFACE_Y):
    x = 7470.0 + (int(idx) % 10) * 2.5
    z = 7525.0 + (int(idx) // 10) * 2.5
    return (x, float(y), z)


def spawn_pos_infected(idx, y=SURFACE_Y):
    x = 7520.0 + (int(idx) % 5) * 4.0
    z = 7525.0 + (int(idx) // 5) * 4.0
    return (x, float(y), z)


def spawn_pos_animal(idx, y=SURFACE_Y):
    x = 7465.0 + (int(idx) % 5) * 4.0
    z = 7460.0 + (int(idx) // 5) * 4.0
    return (x, float(y), z)


def spawn_pos_actor(idx, y=SURFACE_Y):
    ax = 7508.0 + (int(idx) % 2) * 15.0
    az = 7470.0 - (int(idx) // 2) * 15.0
    return (ax, float(y), az)


def _is_int_num(val):
    if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val):
        return False
    return float(val).is_integer()


def _int_arg(nums, key, default=None):
    if key not in nums:
        return default
    val = nums[key]
    if not _is_int_num(val):
        return None
    return int(val)


def _budget_violation(req_num):
    max_obj = int(req_num.get("max_objects_n", 0))
    max_inf = int(req_num.get("max_infected_n", 0))
    max_ani = int(req_num.get("max_animals_n", 0))
    max_act = int(req_num.get("max_actors_n", 0))
    max_w_per_act = int(req_num.get("max_wardrobe_per_actor_n", 5))
    max_children = int(req_num.get("max_children_n", 0))
    max_roots = int(req_num.get("max_combined_roots_n", 0))
    max_entities = int(req_num.get("max_combined_entities_n", 0))

    cand_obj = int(req_num.get("cand_objects_n", 0))
    cand_inf = int(req_num.get("cand_infected_n", 0))
    cand_ani = int(req_num.get("cand_animals_n", 0))
    cand_act = int(req_num.get("cand_actors_n", 0))
    cand_w_tot = int(req_num.get("cand_wardrobe_total_n", 0))
    cand_w_max = int(req_num.get("cand_wardrobe_max_per_actor_n", 0))
    cand_extra_ch = int(req_num.get("cand_extra_children_n", 0))

    cand_roots = cand_obj + cand_inf + cand_ani + cand_act
    cand_children = cand_w_tot + cand_extra_ch
    cand_entities = cand_roots + cand_children

    if cand_obj > max_obj:
        return "budget_exceeded:objects"
    if cand_inf > max_inf:
        return "budget_exceeded:infected"
    if cand_ani > max_ani:
        return "budget_exceeded:animals"
    if cand_act > max_act:
        return "budget_exceeded:actors"
    if cand_w_max > max_w_per_act:
        return "budget_exceeded:wardrobe_per_actor"
    if cand_children > max_children:
        return "budget_exceeded:children_total"
    if cand_roots > max_roots:
        return "budget_exceeded:combined_roots"
    if cand_entities > max_entities:
        return "budget_exceeded:combined_entities"
    return None


class PerfFakeExt(FakeExt):
    def __init__(self):
        super().__init__()
        self.peer = None
        self.jobs = None
        self.fixture = _load_fixture()
        fixture = self.fixture or {}
        self.world = str(fixture.get("world") or "chernarusplus")
        self.addons_csv = str(fixture.get("loaded_addons_csv") or _DEFAULT_ADDONS)
        self.patches_n = int(fixture.get("patches_n") or 319)
        self.modset_sig = str(fixture.get("modset_sig") or _DEFAULT_SIG)
        classes = fixture.get("required_classes")
        if isinstance(classes, dict):
            known = set()
            for value in classes.values():
                if isinstance(value, str):
                    known.add(value)
                elif isinstance(value, list):
                    known.update(str(v) for v in value)
            self.required_classes = frozenset(known) or _DEFAULT_CLASSES
        else:
            self.required_classes = _DEFAULT_CLASSES
        inf = None
        if isinstance(classes, dict):
            inf = classes.get("infected")
        self.infected_spawn_class = str(inf or SPAWNABLE_INFECTED)
        self.entities = []
        self.children = []
        self.step_id = ""
        self.scene_fault = ""
        self.window = None
        self.cycle_orig = None
        self.cycle_allow = 1
        self.originals = []
        self.cycle_idx = 0
        self.foreign_state = "none"
        self.foreign = None
        self.partial_snaps = 0
        self.env_job_end = ""
        self.env_lease_expired = False
        self.positive_windows = 0
        self.sim_frame = 0
        self.fps_now = 60.0
        self.director_allow = 1
        self.preflight_done = False
        self.current_step = ""
        self.scene_t0_ms = 0.0
        self.foreign_chest_id = 0.0
        self.foreign_garment_id = 0.0
        self.foreign_chest_container = -1
        self.foreign_garment_container = -1
        self.partial_snaps_after = 0
        self.n4_foreign_id = 88001.0

    def init(self, peer, jobs):
        self.peer = peer
        self.jobs = jobs
        self.sim_frame = float(getattr(peer, "frame", 0))
        raw = os.environ.get(ENV_ORIGINALS, "")
        vals = []
        for token in str(raw).split(","):
            token = token.strip()
            if token in ("0", "1"):
                vals.append(int(token))
        self.originals = vals
        self.env_job_end = os.environ.get(ENV_JOB_END, "").strip()
        self.env_lease_expired = os.environ.get(ENV_LEASE_EXPIRED, "").strip() in ("1", "true", "yes")
        if self.env_lease_expired:
            peer.lease_valid = lambda: False

    def handles(self, verb, role):
        return role in ("server", "client") and verb in SERVER_VERBS

    def _lease_ok(self):
        try:
            return bool(self.peer.lease_valid())
        except Exception:
            return True

    def _next_original(self):
        if not self.originals:
            return 1
        idx = min(self.cycle_idx, len(self.originals) - 1)
        return self.originals[idx]

    def _active_orig(self):
        if self.cycle_orig is None:
            return 1
        return int(self.cycle_orig)

    def _director_fields(self):
        if self.cycle_orig is None:
            return (1, 1)
        return (int(self.cycle_orig), int(self.cycle_allow))

    def on_start_op(self, op, args_unpacked, raw_args):
        verb = op["verb"]
        fault = op.get("qa_fault", "")
        role = self.peer.role
        if role != "server" and fault != "allow_client_perf":
            return ("rejected", "wrong_role:client", wire.empty_payload())
        strs = args_unpacked.get("str") or {}
        nums = args_unpacked.get("num") or {}
        step = str(strs.get("step_id", ""))
        inject = 0
        if "inject_foreign_cargo_b" in nums and _is_int_num(nums["inject_foreign_cargo_b"]):
            inject = int(nums["inject_foreign_cargo_b"])
        is_effect = (
            verb in ("perf_preflight", "perf_window_start")
            or (verb == "perf_step_apply" and step != "cleanup")
            or (verb == "perf_snap" and inject == 1)
        )
        if is_effect and not self._lease_ok():
            return ("error", "lease_expired", wire.empty_payload())
        if verb == "perf_preflight":
            return self._op_preflight(op, strs, nums, fault)
        if verb == "perf_step_apply":
            return self._op_step_apply(op, strs, nums, fault)
        if verb == "perf_window_start":
            return self._op_window_start(op, strs, nums, fault)
        if verb == "perf_snap":
            return self._op_snap(op, strs, nums, fault)
        if verb == "perf_budget_check":
            return self._op_budget(op, strs, nums, fault)
        return ("rejected", "unknown_verb", wire.empty_payload())

    def _op_preflight(self, op, strs, nums, fault):
        if fault in AREA_FAULTS:
            return ("rejected", "area_not_clear", wire.empty_payload())
        expected_world = str(strs.get("expected_world", ""))
        expected_sig = str(strs.get("expected_modset_sig", ""))
        expected_addons = str(strs.get("expected_addons_csv", ""))
        classes_csv = str(strs.get("required_classes_csv", ""))
        center_x = float(nums.get("center_x_m", CENTER_X))
        center_z = float(nums.get("center_z_m", CENTER_Z))
        clear_r = float(nums.get("clear_radius_m", CLEAR_RADIUS_M))
        if not math.isfinite(center_x) or not math.isfinite(center_z) or not math.isfinite(clear_r) or clear_r <= 0.0:
            return ("rejected", "bad_args", wire.empty_payload())
        if expected_world and expected_world != self.world:
            return ("rejected", "world_mismatch", wire.empty_payload())
        if expected_sig and expected_sig != self.modset_sig:
            return ("rejected", "modset_mismatch", wire.empty_payload())
        if expected_addons and expected_addons != self.addons_csv:
            return ("rejected", "modset_mismatch", wire.empty_payload())
        known = set(self.required_classes) | {SCOPE0_INFECTED}
        for cls in [c.strip() for c in classes_csv.split(",") if c.strip()]:
            if not _config_exists(cls, known):
                return ("rejected", "missing_class:" + cls, wire.empty_payload())
            if _is_eai_class(cls):
                continue
            sc = _vanilla_scope(cls)
            if sc is None:
                sc = 2 if cls in self.required_classes else 0
            if sc < 2:
                return ("rejected", "missing_class:" + cls, wire.empty_payload())
        counts = self._scene_counts()
        if counts["roots_alive_n"] + counts["children_alive_n"] > 0:
            return ("rejected", "area_not_clear", wire.empty_payload())
        orig = int(self._next_original())
        self.cycle_orig = orig
        self.director_allow = 0
        self.preflight_done = True
        self.current_step = ""
        self.scene_t0_ms = float(self.peer.local_ms())
        payload = wire.pack_payload(
            scalars_str={
                "world_name": self.world,
                "loaded_addons_csv": self.addons_csv,
                "modset_sig": self.modset_sig,
            },
            scalars_num={
                "is_server_b": 1,
                "players_n": 1,
                "cfg_patches_total_n": self.patches_n,
                "center_y_m": SURFACE_Y,
                "director_x_m": CENTER_X,
                "director_z_m": DIRECTOR_Z,
                "director_orig_allow_damage_b": orig,
                "director_allow_damage_b": 0,
                "overcast": 0.0,
                "rain": 0.0,
                "fog": 0.0,
                "census_dynamic_n": 0,
                "census_foreign_n": 0,
                "tick_ms": float(self.peer.local_ms()),
                "frame": float(self.peer.frame),
                "avg_fps_now": float(self.fps_now),
            },
        )
        return ("done", "", payload)

    def _op_step_apply(self, op, strs, nums, fault):
        step = str(strs.get("step_id", ""))
        if step == "cleanup":
            dr, dc, sk, pa, status = self._cleanup_scene()
            orig = self._restore_director()
            if status == "clean":
                self.cycle_orig = None
                self.cycle_idx += 1
            self.current_step = "cleanup"
            self.preflight_done = False
            counts = self._scene_counts()
            payload = wire.pack_payload(
                scalars_str={
                    "step_id": "cleanup",
                    "modset_sig": self.modset_sig,
                    "cleanup_status": status,
                },
                scalars_num={
                    "objects_n": 0,
                    "infected_n": 0,
                    "animals_n": 0,
                    "actors_n": 0,
                    "wardrobe_per_actor_n": 0,
                    "objects_alive_n": counts["objects_alive_n"],
                    "infected_alive_n": counts["infected_alive_n"],
                    "animals_alive_n": counts["animals_alive_n"],
                    "actors_alive_n": counts["actors_alive_n"],
                    "roots_alive_n": counts["roots_alive_n"],
                    "children_alive_n": counts["children_alive_n"],
                    "entities_alive_n": counts["entities_alive_n"],
                    "deleted_prev_roots_n": dr,
                    "deleted_prev_children_n": dc,
                    "skipped_foreign_containers_n": sk,
                    "preserved_ancestors_n": pa,
                    "spawn_flags_obj_n": SPAWN_FLAGS_OBJ,
                    "spawn_flags_ai_n": SPAWN_FLAGS_AI,
                    "director_orig_allow_damage_b": orig,
                    "director_allow_damage_b": orig,
                    "apply_cost_ms": 0.0,
                    "tick_ms": float(self.peer.local_ms()),
                    "frame": float(self.peer.frame),
                },
            )
            return ("done", "", payload)
        if step not in STEP_SPEC:
            return ("rejected", "bad_args:step_id", wire.empty_payload())
        if not self.preflight_done:
            return ("rejected", "preflight_not_done", wire.empty_payload())
        if self.window is not None:
            return ("rejected", "busy", wire.empty_payload())
        obj_n = _int_arg(nums, "objects_n", 0)
        inf_n = _int_arg(nums, "infected_n", 0)
        ani_n = _int_arg(nums, "animals_n", 0)
        act_n = _int_arg(nums, "actors_n", 0)
        ward_n = _int_arg(nums, "wardrobe_per_actor_n", 0)
        for val in (obj_n, inf_n, ani_n, act_n, ward_n):
            if val is None or val < 0:
                return ("rejected", "bad_args", wire.empty_payload())
        if obj_n > 40 or inf_n > 20 or ani_n > 6 or act_n > 4 or ward_n > 5:
            return ("rejected", "limit_exceeded", wire.empty_payload())
        roots_total = obj_n + inf_n + ani_n + act_n
        if roots_total > 70 or roots_total + act_n * ward_n > 90:
            return ("rejected", "limit_exceeded", wire.empty_payload())
        if act_n > 0 and (
            "eAI_SurvivorM_Mirek" not in self.required_classes
            or "eAI_SurvivorF_Eva" not in self.required_classes
        ):
            return ("rejected", "expansion_unavailable", wire.empty_payload())
        self.entities = []
        self.children = []
        self.foreign_state = "none"
        self.foreign_chest_id = 0.0
        self.foreign_garment_id = 0.0
        self.foreign_chest_container = -1
        self.foreign_garment_container = -1
        self.partial_snaps_after = 0
        if inf_n > 0:
            inf_cls = self.infected_spawn_class
            sc = _vanilla_scope(inf_cls)
            if sc is not None and sc < 2:
                return ("rejected", "spawn_failed:infected:0", wire.empty_payload())
            if inf_cls == SCOPE0_INFECTED:
                return ("rejected", "spawn_failed:infected:0", wire.empty_payload())
        counts = {"objects_n": obj_n, "infected_n": inf_n, "animals_n": ani_n, "actors_n": act_n}
        self._spawn_scene(counts, ward_n)
        self._register_bench_actors(act_n)
        self.scene_t0_ms = float(self.peer.local_ms())
        self.current_step = step
        alive = self._scene_counts()
        orig = self.director_allow if self.cycle_orig is None else int(self.cycle_orig)
        payload = wire.pack_payload(
            scalars_str={
                "step_id": step,
                "modset_sig": self.modset_sig,
                "cleanup_status": "clean",
            },
            scalars_num={
                "objects_n": obj_n,
                "infected_n": inf_n,
                "animals_n": ani_n,
                "actors_n": act_n,
                "wardrobe_per_actor_n": ward_n,
                "objects_alive_n": alive["objects_alive_n"],
                "infected_alive_n": alive["infected_alive_n"],
                "animals_alive_n": alive["animals_alive_n"],
                "actors_alive_n": alive["actors_alive_n"],
                "roots_alive_n": alive["roots_alive_n"],
                "children_alive_n": alive["children_alive_n"],
                "entities_alive_n": alive["entities_alive_n"],
                "deleted_prev_roots_n": 0,
                "deleted_prev_children_n": 0,
                "skipped_foreign_containers_n": 0,
                "preserved_ancestors_n": 0,
                "spawn_flags_obj_n": SPAWN_FLAGS_OBJ,
                "spawn_flags_ai_n": SPAWN_FLAGS_AI,
                "director_orig_allow_damage_b": orig,
                "director_allow_damage_b": self.director_allow,
                "apply_cost_ms": 0.0,
                "tick_ms": float(self.peer.local_ms()),
                "frame": float(self.peer.frame),
            },
        )
        return ("done", "", payload)

    def _op_window_start(self, op, strs, nums, fault):
        step = str(strs.get("step_id", ""))
        if step not in STEP_SPEC:
            return ("rejected", "bad_args:step_id", wire.empty_payload())
        expected_sig = str(strs.get("expected_modset_sig", ""))
        if expected_sig and expected_sig != self.modset_sig:
            return ("rejected", "modset_mismatch", wire.empty_payload())
        if not self.preflight_done:
            return ("rejected", "preflight_not_done", wire.empty_payload())
        warmup = float(nums.get("warmup_ms", WARMUP_MS))
        duration = float(nums.get("duration_ms", DURATION_MS))
        sample = float(nums.get("sample_step_ms", SAMPLE_STEP_MS))
        if not math.isfinite(warmup) or not math.isfinite(duration) or not math.isfinite(sample):
            return ("rejected", "bad_args", wire.empty_payload())
        if warmup < 0.0 or duration <= 0.0 or sample <= 0.0:
            return ("rejected", "bad_args", wire.empty_payload())
        if self.window is not None:
            return ("rejected", "busy", wire.empty_payload())
        job = str(op["op_id"])
        env_mode = self.env_job_end if self.positive_windows == 0 else ""
        self.positive_windows += 1
        if fault == "single_sample":
            expected_rows = 1
        elif env_mode == "done_1row":
            expected_rows = 1
        else:
            expected_rows = int(duration / sample) + 1
        err = self.jobs.start_job(
            self,
            job,
            "perf_sampler",
            list(WINDOW_NCOL),
            [],
            JOB_PAGE_SIZE,
            JOB_MAX_ROWS,
            JOB_MAX_MS,
            "stop",
        )
        if err != "":
            return ("rejected", err, wire.empty_payload())
        self.jobs.configure_job_faults(job, ext_handles_deadman=True)
        fps = OVERLOAD_FPS if fault == "overload_floor" else float(STEP_FPS[step])
        start_ms = float(self.peer.local_ms())
        self.window = {
            "job": job,
            "step": step,
            "fault": fault,
            "fps": fps,
            "warmup_ms": warmup,
            "duration_ms": duration,
            "step_ms": sample,
            "expected_rows": expected_rows,
            "rows": 0,
            "started": False,
            "start_ms": start_ms,
            "next_sample_ms": 0.0,
            "dtsum_ms": 0.0,
            "env_mode": env_mode,
            "expired_done": False,
        }
        self.fps_now = fps
        payload = wire.pack_payload(
            scalars_str={
                "job": job,
                "state": "running",
                "resource": "perf_sampler",
                "step_id": step,
                "modset_sig": self.modset_sig,
            },
            scalars_num={
                "start_tick_ms": start_ms,
                "start_frame": float(self.peer.frame),
                "warmup_ms": warmup,
                "duration_ms": duration,
                "sample_step_ms": sample,
                "expected_rows_n": expected_rows,
            },
        )
        return ("done", "", payload)

    def _op_snap(self, op, strs, nums, fault):
        page_n = _int_arg(nums, "page_n", 0)
        inject = _int_arg(nums, "inject_foreign_cargo_b", 0)
        if page_n is None or page_n < 0:
            return ("rejected", "bad_args", wire.empty_payload())
        if inject is None or inject not in (0, 1):
            return ("rejected", "bad_args", wire.empty_payload())
        if inject == 1:
            self._inject_foreign()
        if self.foreign_state == "partial":
            self.partial_snaps_after += 1
            if self.partial_snaps_after >= 2:
                self.foreign_state = "retired"
                self.foreign_chest_id = 0.0
                self.foreign_garment_id = 0.0
                self.foreign_chest_container = -1
                self.foreign_garment_container = -1
        rows = self._snap_rows()
        counts = self._scene_counts()
        roots = len(rows)
        pages_n = 1 if roots == 0 else (roots + SNAP_PAGE_SIZE - 1) // SNAP_PAGE_SIZE
        if page_n >= pages_n:
            return ("rejected", "bad_args", wire.empty_payload())
        start = page_n * SNAP_PAGE_SIZE
        end = min(start + SNAP_PAGE_SIZE, roots)
        page_rows = rows[start:end]
        if fault in ("foreign_present", "n4_foreign"):
            foreign_n = 1
            census_id = self.n4_foreign_id
            chest_id = 0.0
            garment_id = 0.0
            chest_container = 0
            garment_container = 0
        elif self.foreign_state in ("injected", "partial"):
            foreign_n = 2
            census_id = self.foreign_chest_id
            chest_id = self.foreign_chest_id
            garment_id = self.foreign_garment_id
            chest_container = self.foreign_chest_container
            garment_container = self.foreign_garment_container
        else:
            foreign_n = 0
            census_id = 0.0
            chest_id = 0.0
            garment_id = 0.0
            chest_container = 0
            garment_container = 0
        injected_b = 1 if inject == 1 and self.foreign_state in ("injected", "partial") else 0
        orig = self.director_allow if self.cycle_orig is None else int(self.cycle_orig)
        payload = wire.pack_payload(
            scalars_str={"step_id": str(strs.get("step_id", "")), "modset_sig": self.modset_sig},
            scalars_num={
                "page_n": page_n,
                "pages_n": pages_n,
                "objects_alive_n": counts["objects_alive_n"],
                "infected_alive_n": counts["infected_alive_n"],
                "animals_alive_n": counts["animals_alive_n"],
                "actors_alive_n": counts["actors_alive_n"],
                "roots_alive_n": counts["roots_alive_n"],
                "children_alive_n": counts["children_alive_n"],
                "entities_alive_n": counts["entities_alive_n"],
                "census_dynamic_n": counts["roots_alive_n"],
                "census_foreign_n": foreign_n,
                "census_foreign_id_n": census_id,
                "foreign_chest_id_n": chest_id,
                "foreign_garment_id_n": garment_id,
                "foreign_chest_container_n": chest_container,
                "foreign_garment_container_n": garment_container,
                "foreign_injected_b": injected_b,
                "director_orig_allow_damage_b": orig,
                "director_allow_damage_b": self.director_allow,
                "tick_ms": float(self.peer.local_ms()),
                "frame": float(self.peer.frame),
                "avg_fps_now": float(self.fps_now),
            },
            num_cols=list(SNAP_NCOL),
            str_cols=[],
            row_dicts=page_rows,
        )
        return ("done", "", payload)

    def _op_budget(self, op, strs, nums, fault):
        expected_sig = str(strs.get("expected_modset_sig", ""))
        if expected_sig and expected_sig != self.modset_sig:
            return ("rejected", "modset_mismatch", wire.empty_payload())
        violation = None if fault == "accept_budget_exceeded" else _budget_violation(nums)
        cand_obj = int(nums.get("cand_objects_n", 0))
        cand_inf = int(nums.get("cand_infected_n", 0))
        cand_ani = int(nums.get("cand_animals_n", 0))
        cand_act = int(nums.get("cand_actors_n", 0))
        cand_w_tot = int(nums.get("cand_wardrobe_total_n", 0))
        cand_extra = int(nums.get("cand_extra_children_n", 0))
        cand_roots = cand_obj + cand_inf + cand_ani + cand_act
        cand_children = cand_w_tot + cand_extra
        cand_entities = cand_roots + cand_children
        if violation is not None:
            return ("rejected", violation, wire.empty_payload())
        max_roots = int(nums.get("max_combined_roots_n", 0))
        max_entities = int(nums.get("max_combined_entities_n", 0))
        payload = wire.pack_payload(
            scalars_str={"budget_status": "accepted", "violation_path": ""},
            scalars_num={
                "cand_roots_n": cand_roots,
                "cand_children_n": cand_children,
                "cand_entities_n": cand_entities,
                "headroom_roots_n": max(0, max_roots - cand_roots),
                "headroom_entities_n": max(0, max_entities - cand_entities),
                "spawned_orders_n": 0,
            },
        )
        return ("done", "", payload)

    def _spawn_scene(self, counts, wardrobe_n):
        self.entities = []
        self.children = []
        idx = 0
        for i in range(int(counts["objects_n"])):
            x, y, z = spawn_pos_object(i)
            self.entities.append(
                {"idx": idx, "kind": 1, "role": 0, "x": x, "y": y, "z": z, "ord": i,
                 "bx": x, "by": y, "bz": z, "ai": 0, "alive": True, "phase": 0.0,
                 "last_x": x, "last_z": z, "cum": 0.0, "step": 0.0, "wp_legs": 0,
                 "emote_ticks": 0, "emote_compl": 0, "emote_was": False,
                 "playing": 0, "pending": 0, "cb_id": 0, "cb_state": 0}
            )
            idx += 1
        for i in range(int(counts["infected_n"])):
            x, y, z = spawn_pos_infected(i)
            self.entities.append(
                {"idx": idx, "kind": 2, "role": 3, "x": x, "y": y, "z": z, "ord": i,
                 "bx": x, "by": y, "bz": z, "ai": 1, "alive": True,
                 "phase": (i * 0.73) % (2 * math.pi),
                 "last_x": x, "last_z": z, "cum": 0.0, "step": 0.0, "wp_legs": 0,
                 "emote_ticks": 0, "emote_compl": 0, "emote_was": False,
                 "playing": 0, "pending": 0, "cb_id": 0, "cb_state": 0}
            )
            idx += 1
        for i in range(int(counts["animals_n"])):
            x, y, z = spawn_pos_animal(i)
            self.entities.append(
                {"idx": idx, "kind": 3, "role": 3, "x": x, "y": y, "z": z, "ord": i,
                 "bx": x, "by": y, "bz": z, "ai": 1, "alive": True,
                 "phase": (i * 1.19) % (2 * math.pi),
                 "last_x": x, "last_z": z, "cum": 0.0, "step": 0.0, "wp_legs": 0,
                 "emote_ticks": 0, "emote_compl": 0, "emote_was": False,
                 "playing": 0, "pending": 0, "cb_id": 0, "cb_state": 0}
            )
            idx += 1
        for a in range(int(counts["actors_n"])):
            ax, y, az = spawn_pos_actor(a)
            role = 1 if a % 2 == 0 else 2
            self.entities.append(
                {"idx": idx, "kind": 4, "role": role, "x": ax, "y": y, "z": az, "ord": a,
                 "bx": ax, "by": y, "bz": az, "ai": 1, "alive": True, "phase": 0.0,
                 "last_x": ax, "last_z": az, "cum": 0.0, "step": 0.0, "wp_legs": 0,
                 "emote_ticks": 0, "emote_compl": 0, "emote_was": False,
                 "playing": 0, "pending": 0, "cb_id": 0, "cb_state": 0}
            )
            for slot in range(int(wardrobe_n)):
                self.children.append(
                    {"idx": idx, "parent": idx, "alive": True, "slot": slot}
                )
            idx += 1

    def _register_bench_actors(self, actors_n):
        if not actors_n:
            return
        for ext in getattr(self.peer, "exts", None) or []:
            register = getattr(ext, "bench_register", None)
            if register is not None:
                register(int(actors_n))
                return

    def _alive_children(self, parent_idx):
        return sum(1 for c in self.children if c["alive"] and c["parent"] == parent_idx)

    def _scene_counts(self):
        roots = sum(1 for e in self.entities if e["alive"])
        children = sum(1 for c in self.children if c["alive"])
        cats = {1: 0, 2: 0, 3: 0, 4: 0}
        for e in self.entities:
            if e["alive"]:
                cats[e["kind"]] = cats.get(e["kind"], 0) + 1
        return {
            "objects_alive_n": cats.get(1, 0),
            "infected_alive_n": cats.get(2, 0),
            "animals_alive_n": cats.get(3, 0),
            "actors_alive_n": cats.get(4, 0),
            "roots_alive_n": roots,
            "children_alive_n": children,
            "entities_alive_n": roots + children,
        }

    def _drive_scene(self, now_ms, fault):
        elapsed = max(0.0, (float(now_ms) - self.scene_t0_ms) / 1000.0)
        move = True
        if fault in ("early_burst_idle", "burst_per_quarter") and elapsed > 5.0:
            move = False
        idle = fault == "idle_actor"
        for e in self.entities:
            if not e["alive"]:
                continue
            if e["kind"] in (2, 3):
                if move:
                    ang = (elapsed / 7.0) * 2.0 * math.pi + e["phase"]
                    nx = e["bx"] + 1.2 * math.cos(ang)
                    nz = e["bz"] + 1.2 * math.sin(ang)
                    d = _dist_xz(nx, nz, e["last_x"], e["last_z"])
                    e["step"] += d
                    e["cum"] += d
                    e["last_x"] = nx
                    e["last_z"] = nz
                    e["x"] = nx
                    e["z"] = nz
            elif e["kind"] == 4 and e["role"] == 1:
                if move and not idle:
                    ang = (elapsed / 20.0) * 2.0 * math.pi + e["phase"]
                    nx = e["bx"] + 5.0 * math.cos(ang)
                    nz = e["bz"] + 5.0 * math.sin(ang)
                    d = _dist_xz(nx, nz, e["last_x"], e["last_z"])
                    e["step"] += d
                    e["cum"] += d
                    e["last_x"] = nx
                    e["last_z"] = nz
                    e["x"] = nx
                    e["z"] = nz
                    e["wp_legs"] = int(elapsed / 10.0)
            elif e["kind"] == 4 and e["role"] == 2:
                e["x"] = e["bx"]
                e["z"] = e["bz"]
                active = (elapsed % 3.0) < 2.7
                pending = False
                if fault == "pending_emote":
                    active = False
                    pending = True
                e["playing"] = 1 if active else 0
                e["pending"] = 1 if pending else 0
                e["cb_id"] = EMOTE_CB_CMD_CLAP if active else 0
                e["cb_state"] = 1 if active else 0
                if active:
                    e["emote_ticks"] += 1
                    e["emote_was"] = True
                elif e["emote_was"]:
                    e["emote_compl"] += 1
                    e["emote_was"] = False

    def _is_foreign_container(self, rec):
        if self.foreign_state not in ("injected", "partial"):
            return False
        return rec["idx"] in (self.foreign_chest_container, self.foreign_garment_container)

    def _inject_foreign(self):
        if self.foreign_state in ("injected", "partial"):
            return True
        chest = next((e for e in self.entities if e["alive"] and e["kind"] == 1), None)
        actor = next((e for e in self.entities if e["alive"] and e["kind"] == 4 and e["role"] == 2), None)
        if actor is None:
            actor = next((e for e in self.entities if e["alive"] and e["kind"] == 4), None)
        if chest is None or actor is None:
            return False
        self.foreign_chest_container = chest["idx"]
        self.foreign_garment_container = actor["idx"]
        self.foreign_chest_id = 70001.0
        self.foreign_garment_id = 70002.0
        self.foreign_state = "injected"
        self.partial_snaps_after = 0
        return True

    def _cleanup_scene(self):
        dr = 0
        dc = 0
        sk = 0
        pa = 0
        status = "clean"
        if self.foreign_state == "injected":
            keep_roots = {self.foreign_chest_container, self.foreign_garment_container}
            keep_child = self.foreign_garment_container
            for e in self.entities:
                if e["alive"] and e["idx"] not in keep_roots:
                    dr += 1
            for c in self.children:
                if c["alive"] and not (c["parent"] == keep_child and c["slot"] == 0):
                    dc += 1
            self.entities = [e for e in self.entities if e["idx"] in keep_roots]
            self.children = [c for c in self.children if c["parent"] == keep_child and c["slot"] == 0]
            self.foreign_state = "partial"
            self.partial_snaps_after = 0
            sk = 2
            pa = 1
            status = "partial_foreign_content"
        else:
            for e in self.entities:
                if e["alive"]:
                    dr += 1
            for c in self.children:
                if c["alive"]:
                    dc += 1
            self.entities = []
            self.children = []
            self.foreign_state = "none"
            self.foreign_chest_id = 0.0
            self.foreign_garment_id = 0.0
            self.foreign_chest_container = -1
            self.foreign_garment_container = -1
            self.partial_snaps_after = 0
        return dr, dc, sk, pa, status

    def _restore_director(self):
        orig = self.director_allow if self.cycle_orig is None else int(self.cycle_orig)
        self.director_allow = orig
        return orig

    def _snap_rows(self):
        rows = []
        for e in sorted(self.entities, key=lambda r: r["idx"]):
            if not e["alive"]:
                continue
            rows.append({
                "entity_idx_n": float(e["idx"]),
                "kind_code_n": float(e["kind"]),
                "role_code_n": float(e["role"]),
                "alive_b": 1.0,
                "wardrobe_n": float(self._alive_children(e["idx"])),
                "ai_agent_b": float(e["ai"]),
                "pos_x_m": float(e["x"]),
                "pos_y_m": float(e["y"]),
                "pos_z_m": float(e["z"]),
                "cum_disp_m": float(e["cum"]),
                "wp_legs_n": float(e["wp_legs"]),
                "emote_playing_b": float(e["playing"]),
                "emote_pending_b": float(e["pending"]),
                "emote_cb_id_n": float(e["cb_id"]),
                "emote_cb_state_n": float(e["cb_state"]),
                "emote_active_ticks_n": float(e["emote_ticks"]),
                "emote_completions_n": float(e["emote_compl"]),
                "foreign_content_b": 1.0 if self._is_foreign_container(e) else 0.0,
            })
        return rows

    def _window_row(self):
        counts = self._scene_counts()
        roam_n = 0
        roam_sum = 0.0
        roam_min = 0.0
        creature_n = 0
        creature_moved = 0
        creature_min = 0.0
        emote_active = 0
        emote_cb = 0
        for e in self.entities:
            if not e["alive"]:
                continue
            if e["kind"] == 4 and e["role"] == 1:
                roam_n += 1
                roam_sum += e["step"]
                if roam_n == 1 or e["step"] < roam_min:
                    roam_min = e["step"]
            if e["kind"] in (2, 3):
                creature_n += 1
                if e["step"] >= CREATURE_MIN_STEP:
                    creature_moved += 1
                if creature_n == 1 or e["step"] < creature_min:
                    creature_min = e["step"]
            if e["kind"] == 4 and e["role"] == 2:
                if e["playing"] == 1:
                    emote_active += 1
                if e["cb_id"] == EMOTE_CB_CMD_CLAP and e["cb_state"] > 0:
                    emote_cb += 1
        roam_disp = roam_sum / float(roam_n) if roam_n > 0 else 0.0
        return [
            counts["roots_alive_n"],
            counts["children_alive_n"],
            roam_disp,
            roam_min,
            emote_active,
            emote_cb,
            creature_moved,
            creature_min,
        ]

    def _emit_window_row(self):
        w = self.window
        if w is None:
            return
        if w["rows"] >= w["expected_rows"] and w.get("env_mode") == "stuck":
            w["next_sample_ms"] = float(self.peer.local_ms()) + 1.0e12
            return
        job = w["job"]
        tick_ms = round(float(self.peer.local_ms()), 3)
        frame = int(self.peer.frame)
        if w["fault"] == "desync_fps":
            avg = float(w["fps"]) * 1.3
        else:
            avg = float(w["fps"])
        activity = self._window_row()
        nvals = [
            float(w["rows"]),
            float(frame),
            tick_ms,
            round(float(w["dtsum_ms"]), 3),
            avg,
        ] + [float(v) for v in activity]
        if not self.jobs.append_row(job, nvals, []):
            return
        w["rows"] += 1
        for e in self.entities:
            e["step"] = 0.0
        if w["rows"] >= w["expected_rows"]:
            if w.get("env_mode") != "stuck":
                self.jobs.end_job(job, "done", "")
            return
        step_ms = w["step_ms"]
        if w["fault"] == "clustered_samples":
            # 61 filas en 60 s reales; huecos 100 / 1900 (oraculo :2609-2617).
            step_ms = 100.0 if (int(w["rows"]) % 2 == 1) else 1900.0
        elif w["fault"] == "spaced_polls":
            # mutante: muestreo cada 2 s (fuera de [500, 1500] ms de PRF-03).
            step_ms = 2000.0
        w["next_sample_ms"] = tick_ms + step_ms

    def on_tick(self, timeslice_s):
        self._tick_sampler(float(timeslice_s))

    def _tick_sampler(self, timeslice_s):
        dt_s = float(timeslice_s)
        if self.window is not None:
            self.fps_now = float(self.window["fps"])
        elif self.current_step in STEP_FPS:
            self.fps_now = float(STEP_FPS[self.current_step])
        else:
            self.fps_now = 60.0
        # Solo con banco de S-perf activo: el fake de S-perf lleva su propio reloj de frames. Sin banco, no pisa
        # peer.frame (advance_frame de los tests de S-mapa/S-toma lo incrementa y el sampler lo devolvia a 0).
        if self.window is not None or self.current_step in STEP_FPS:
            self.sim_frame += dt_s * self.fps_now
            try:
                self.peer.frame = int(self.sim_frame)
            except Exception:
                pass
        w = self.window
        if w is not None and w.get("env_mode") == "expired" and not w.get("expired_done"):
            w["expired_done"] = True
            self.jobs.end_job(w["job"], "expired", "")
            self.window = None
            w = None
        fault = "" if w is None else w["fault"]
        if w is not None and self.jobs.get_state(w["job"]) != "running":
            self.window = None
            w = None
            fault = ""
        if w is not None and self.jobs.is_deadman_tripped(w["job"]):
            self.jobs.end_job(w["job"], "failed", "lease_expired")
            self.window = None
            w = None
            fault = ""
        now_ms = float(self.peer.local_ms())
        self._drive_scene(now_ms, fault)
        if w is None:
            return
        w["dtsum_ms"] += dt_s * 1000.0
        if not w["started"]:
            if now_ms < w["start_ms"] + w["warmup_ms"]:
                return
            w["started"] = True
            w["next_sample_ms"] = now_ms
        if now_ms >= w["next_sample_ms"]:
            self._emit_window_row()

    def on_job_end(self, job_id, state, reason):
        if self.window is not None and self.window.get("job") == job_id:
            self.window = None
            self.fps_now = 60.0

    def on_shutdown(self):
        self.window = None


def create_ext(peer, jobs):
    return PerfFakeExt()
