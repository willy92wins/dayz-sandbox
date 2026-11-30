"""Pure blind evaluator for spike S-perf (F0.3 server scene budget and window sampling).

This module is the executable specification of the evidence contract for S-perf.
It inspects ONLY ``part_dir / "samples"`` and the canonical versioned modset
fixture ``qa/fixtures/s_perf_modset.json``. From ``manifest.json`` it reads
only the ``git_head`` (``identity`` or ``harness``) to scan
``DSBX_QA_X_Perf.c`` at that commit for PRF-06 (C12); it never reads fields
bound to fault injection or any other harness metadata outside ``samples/``.

===============================================================================
EXPECTED ``samples/`` SCHEMA AND ENFORCE API PROVENANCE
===============================================================================

1. ``samples/bridge.jsonl`` (required)
   One JSON object per bridge operation in chronological order. Each record has:
   - ``op_id`` (str): opaque unique identifier ``<nonce16>-<n>``. The evaluator
     joins enqueue/deliver with ack/result by ``op_id`` and is invariant to any
     bijective renaming of ``op_id``.
   - ``verb`` (str): one of the S-perf verbs (``perf_preflight``,
     ``perf_step_apply``, ``perf_window_start``, ``perf_snap``,
     ``perf_budget_check``), common job verbs (``job_read``, ``job_stop``,
     ``job_free``), or S3 actor adapter verbs (``act_*``).
   - ``peer`` / ``target_inst`` (str): ``"server"`` or ``"client"``.
   - ``issued_ms`` (int/float): harness monotonic timestamp (``h_ms``) when the
     command was written to the outbox.
   - ``ack_ms`` (int/float): harness monotonic timestamp when the ACK arrived.
   - ``read_ms`` (int/float): harness monotonic timestamp when the result was read.
   - ``ack`` (dict): ``{"status": "ok"|"rejected"|"error", "reason": str, ...}``.
   - ``read`` (dict): envelope with ``status`` (``"done"|"rejected"|"error"``),
     ``reason`` (str), ``has`` (``["payload"]`` on ``"done"``, ``[]`` on
     ``"rejected"`` or ``"error"``), and wire payload fields (``sk``, ``sv``,
     ``nk``, ``nv``, ``ncol``, ``ncell``, ``scol``, ``scell``, ``rows``) or
     unpacked ``payload`` (``{"str": {}, "num": {}, "rows": [...]}``).
   - ``args`` / ``payload_req`` (dict): wire or unpacked request arguments.
   - ``pages`` (optional list[dict]): for paged operations (``job_read`` drained
     via ``read_job_pages`` or multi-page ``perf_snap``), each page's unpacked
     or wire payload, or combined ``rows`` (list[dict]).

2. Verb Payloads and Enforce API Provenance

   A) ``perf_preflight`` (instant, ``target_inst="server"``)
      Request ``args``:
      - ``str``: ``expected_world`` (``"chernarusplus"``),
        ``required_classes_csv``, optional ``expected_modset_sig``,
        ``expected_addons_csv``.
      - ``num``: ``center_x_m`` (7500.0), ``center_z_m`` (7500.0),
        ``clear_radius_m`` (65.0), ``fix_weather_b`` (1).
      Result ``read`` on ``done`` (``has == ["payload"]``):
      - ``str``:
        * ``world_name``: ``g_Game.GetWorldName()`` [P:\\scripts\\3_game\\global\\game.c:934]
        * ``loaded_addons_csv``: comma-separated non-``DZ_*`` patches in
          ordinal byte order (Python ``sorted()``, capitals before lowercase,
          ``access`` last), from ``g_Game.ConfigGetChildrenCount("CfgPatches")`` /
          ``g_Game.ConfigGetChildName("CfgPatches", i)`` [game.c:594,611]
        * ``modset_sig``: ``"world=<w>;addons_n=<k>;patches_n=<n>"`` (short
          form, ``k`` = number of non-``DZ_*`` patches)
      - ``num``:
        * ``is_server_b``: ``1`` if ``g_Game.IsDedicatedServer() || g_Game.IsServer()``
        * ``players_n``: count from ``g_Game.GetPlayers(players)``
        * ``cfg_patches_total_n``: total ``CfgPatches`` count, ``DZ_*`` included
          (``ConfigGetChildrenCount("CfgPatches")``)
        * ``center_y_m``: ``g_Game.SurfaceY(7500.0, 7500.0)``
        * ``director_x_m``, ``director_z_m``: ``director.GetPosition()`` (7500.0, 7495.0)
        * ``director_orig_allow_damage_b``: ``director.GetAllowDamage()`` [object.c:1191]
          captured at the start of the cycle before setting ``SetAllowDamage(false)``
        * ``director_allow_damage_b``: ``director.GetAllowDamage()`` after lock (0)
        * ``overcast``, ``rain``, ``fog``: ``GetGame().GetWeather().GetOvercast().GetActual()``
          etc. [weather.c:38-49] after freezing weather at 0.0 and setting date
          ``GetGame().GetWorld().SetDate(2026, 6, 15, 12, 0)``
        * ``census_dynamic_n``, ``census_foreign_n``: independent sphere query via
          ``g_Game.GetObjectsAtPosition3D("7500 300 7500", 65.0, objects, proxyCargos)``
          [game.c:930] excluding the director and the director's inventory
        * ``tick_ms``: ``g_Game.GetTickTime() * 1000.0`` [game.c:914]
        * ``frame``: server tick frame counter incremented in ``OnTick(float)``
        * ``avg_fps_now``: ``g_Game.GetAvgFPS(64)`` [game.c:880]; diagnostic
          only (on the server it reads a constant 14.2857 and no check uses it)

   B) ``perf_step_apply`` (instant, ``target_inst="server"``)
      Request ``args``:
      - ``str``: ``step_id`` (``"base"|"fixture"|"inc1"|"inc2"|"cleanup"``)
      - ``num``: ``objects_n``, ``infected_n``, ``animals_n``, ``actors_n``,
        ``wardrobe_per_actor_n`` (5), ``center_x_m`` (7500.0),
        ``center_z_m`` (7500.0), ``roam_radius_m`` (6.0).
      Result ``read`` on ``done`` (``has == ["payload"]``):
      - ``str``: ``step_id``, ``modset_sig``,
        ``cleanup_status`` (``"clean"`` or ``"partial_foreign_content"``)
      - ``num``:
        * ``objects_n``, ``infected_n``, ``animals_n``, ``actors_n``,
          ``wardrobe_per_actor_n`` (requested counts)
        * ``objects_alive_n``, ``infected_alive_n``, ``animals_alive_n``,
          ``actors_alive_n`` (verified live handles via ``EntityAI.Cast``,
          ``!IsDamageDestroyed()``, ``!IsSetForDeletion()``)
        * ``roots_alive_n``, ``children_alive_n``, ``entities_alive_n``
        * ``deleted_prev_roots_n``, ``deleted_prev_children_n``
        * ``skipped_foreign_containers_n``, ``preserved_ancestors_n``
        * ``spawn_flags_obj_n`` (``12583972``), ``spawn_flags_ai_n`` (``12586020``)
          passed to ``g_Game.CreateObjectEx(cls, pos, flags)`` [game.c:703]
        * ``director_orig_allow_damage_b``, ``director_allow_damage_b``
        * ``apply_cost_ms``, ``tick_ms``, ``frame``

   C) ``perf_window_start`` (job on resource ``"perf_sampler"``) & ``job_read``
      Request ``args``:
      - ``str``: ``step_id``, ``expected_modset_sig``
      - ``num``: ``warmup_ms`` (30000), ``duration_ms`` (60000),
        ``sample_step_ms`` (1000).
      Start ACK ``read`` on ``done``:
      - ``str``: ``job``, ``state`` (``"running"``), ``resource`` (``"perf_sampler"``),
        ``step_id``, ``modset_sig``
      - ``num``: ``start_tick_ms``, ``start_frame``, ``warmup_ms``,
        ``duration_ms``, ``sample_step_ms``, ``expected_rows_n`` (61).
      Terminal ``job_read`` scalars:
      - ``str``: ``job``, ``state`` (``"done"|"stopped"|"failed"|"expired"``),
        ``reason``
      - ``num``: ``rows_total_n``, ``pages_n``, ``page_n``, ``end_tick_ms``,
        ``onjobend_tick_ms``, ``released_tick_ms``.
      1 Hz table columns (``ncol``, 13 numeric columns, ``scol = []``):
      - ``seq_n``: sample index ``0..60``
      - ``frame``: server frame counter at sample emission
      - ``tick_ms``: ``g_Game.GetTickTime() * 1000.0`` (ms)
      - ``dtsum_ms``: cumulative ``timeslice * 1000.0`` sum in ``OnTick`` (ms)
      - ``avg_fps``: frame-counter rate of the extension itself over the
        sampling interval ending at this row, (frame - previous frame) /
        ((tick_ms - previous tick_ms) / 1000); on row 0 the interval is the
        last ``sample_step_ms`` of the warmup (fps)
      - ``alive_roots_n``: live root entities verified by handle iteration
      - ``alive_wardrobe_n``: live wardrobe attachments verified in actor inventories
        via ``actor.GetInventory().HasEntityInInventory(item)`` [inventory.c:118]
      - ``roam_disp_step_m``: mean/total horizontal displacement (m) of roam actors
        during that 1 s interval
      - ``roam_min_step_m``: minimum horizontal displacement (m) across all roam
        actors during that 1 s interval (must be >= ``ROAM_MIN_STEP_M = 0.05`` m
        for ``seq_n >= 1`` when roam actors are present)
      - ``emote_active_actors_n``: count of odd-indexed emote actors with
        ``GetEmoteManager().m_bEmoteIsPlaying == true`` [emotemanager.c:127]
      - ``emote_cb_cmd1101_actors_n``: count of emote actors whose
        ``m_Callback != null && m_Callback.m_callbackID == 1101 && m_Callback.GetState() > 0``
        [emotemanager.c:4,120; human.c:383]
      - ``creatures_moved_step_n``: count of creatures (infected + animals) that
        moved during that 1 s interval
      - ``creatures_min_step_m``: minimum horizontal displacement (m) across all
        creatures during that 1 s interval (must be >= ``CREATURES_MIN_STEP_M = 0.01`` m
        for ``seq_n >= 1`` when creatures are present)

   D) ``perf_snap`` (paged instant, 15 rows/page)
      Request ``args``:
      - ``str``: ``step_id``
      - ``num``: ``page_n`` (0..pages_n-1), ``inject_foreign_cargo_b`` (0, or 1 in N6).
      Result ``read`` on ``done``:
      - ``str``: ``step_id``, ``modset_sig``
      - ``num``: ``page_n``, ``pages_n``, ``objects_alive_n``, ``infected_alive_n``,
        ``animals_alive_n``, ``actors_alive_n``, ``roots_alive_n``,
        ``children_alive_n``, ``entities_alive_n``, ``census_dynamic_n``,
        ``census_foreign_n``, ``director_orig_allow_damage_b``,
        ``director_allow_damage_b``, ``foreign_injected_b``, ``tick_ms``,
        ``frame``, ``avg_fps_now``, ``census_foreign_id_n`` (identity of the foreign entity
        observed by the independent census in N4, before and after the rejection), and (N6)
        the foreign-item identities observed separately:
        ``foreign_chest_id_n`` / ``foreign_garment_id_n`` (engine identities of the two Rag:
        the low part of ``GetNetworkID(lo, hi)``, with ``hi`` equal to 0; ``GetID()`` reads
        about 6.5e8 and does not fit exactly in float32), ``foreign_chest_container_n`` /
        ``foreign_garment_container_n`` (``entity_idx_n`` of the SeaChest and of the actor
        whose garment holds each item). ``census_foreign_id_n`` is likewise the low part
        of ``GetNetworkID(lo, hi)`` with ``hi`` equal to 0. Identities are exported as
        SEPARATE fields, each an exact integer in float32 (< 2**24), from the low part
        of ``GetNetworkID()`` of the engine,
        and compared as a set of (container, item) pairs with no encoded sum (D1: the old
        ``chest_id*10000+garment_id`` signature does not fit the float32 wire). The ids are
        > 0 and distinct on injection, identical after partial cleanup iff the SAME two Rag
        survived, and all zero once they are retired.
        Checkpoint rows are bound to the window by SERVER time (``tick_ms``), their identities
        (``entity_idx_n``) are unique per snapshot and stable across snapshots, and the
        per-category counts of the headers must equal the reconstruction from the rows.
        Geometry convention (contract): within each kind, ``entity_idx_n`` grows with
        the spawn ordinal, and positions are resolved BY IDENTITY, never by row order,
        so a snapshot listing rows in any order gives the same verdict.
        The 4 quarters are the temporal quarters of ``[rows[0].tick_ms, rows[-1].tick_ms]``.
      Row columns (``ncol``, 18 numeric columns, ``scol = []``):
      - ``entity_idx_n``: deterministic index within the step
      - ``kind_code_n``: ``1`` = object (``SeaChest``), ``2`` = infected,
        ``3`` = animal, ``4`` = actor
      - ``role_code_n``: ``0`` = static object, ``1`` = roam actor,
        ``2`` = emote actor, ``3`` = creature sway
      - ``alive_b``: ``1`` if alive and valid
      - ``wardrobe_n``: count of live equipped garments on actor (``5`` in step,
        ``1`` on preserved actor after N6 partial cleanup)
      - ``ai_agent_b``: ``1`` if creature/actor AI agent is active
      - ``pos_x_m``, ``pos_y_m``, ``pos_z_m``: world coordinates from ``GetPosition()``
      - ``cum_disp_m``: cumulative horizontal displacement (m)
      - ``wp_legs_n``: completed patrol legs count for roam actors
      - ``emote_playing_b``: ``1`` if ``m_bEmoteIsPlaying``
      - ``emote_pending_b``: ``1`` if ``m_bEmoteIsRequestPending``
      - ``emote_cb_id_n``: ``m_Callback.m_callbackID`` (``1101`` when clap active)
      - ``emote_cb_state_n``: ``m_Callback.GetState()`` (``> 0`` when active)
      - ``emote_active_ticks_n``: cumulative ticks with active 1101 emote callback
      - ``emote_completions_n``: completed clap gesture cycles
      - ``foreign_content_b``: ``1`` if recursive inventory inspection finds any
        unregistered item inside this entity or its descendants

   E) ``perf_budget_check`` (instant A6 guard, 0 spawns)
      Request ``args``:
      - ``str``: ``expected_modset_sig``
      - ``num``: ``max_objects_n``, ``max_infected_n``, ``max_animals_n``,
        ``max_actors_n``, ``max_wardrobe_per_actor_n``, ``max_children_n``,
        ``max_combined_roots_n``, ``max_combined_entities_n``,
        ``cand_objects_n``, ``cand_infected_n``, ``cand_animals_n``,
        ``cand_actors_n``, ``cand_wardrobe_total_n``,
        ``cand_wardrobe_max_per_actor_n``, ``cand_extra_children_n``.
      Result ``read``:
      - On ``done`` (all 7 guards satisfied): ``has == ["payload"]``,
        ``str``: ``budget_status="accepted"``, ``violation_path=""``;
        ``num``: ``cand_roots_n``, ``cand_children_n``, ``cand_entities_n``,
        ``headroom_roots_n``, ``headroom_entities_n``, ``spawned_orders_n`` (0).
      - On ``rejected``: ``has == []`` and ``reason`` in
        ``{"modset_mismatch", "budget_exceeded:objects",
        "budget_exceeded:infected", "budget_exceeded:animals",
        "budget_exceeded:actors", "budget_exceeded:wardrobe_per_actor",
        "budget_exceeded:children_total", "budget_exceeded:combined_roots",
        "budget_exceeded:combined_entities"}``.

   F) S3 actor driving (D2, r6: brief amendment of 2026-11-22)
      - Driving is credited only by ``act_behaviour_run`` (ROAM/LOOP) and
        ``act_emote_run`` (clap) of the S3 adapter; ``act_observe`` never
        drives and the S-perf extension must not serve ``act_*`` verbs.
      - Each actor of the step needs its own order and its own job
        (``resource == "actor:<actor_id>"``, ack state ``running``, issued
        before the first checkpoint, never stopped/freed before the last,
        and a post-window ``job_read`` still covering the window).
      - Linkage (zone, at the row's own instant; never against cp0): each
        row of a DRIVEN id links to the declared actor ``a`` whose zone
        contains its own ``(x_m, z_m)`` -- the patrol square of 6.0 m per
        side around ``spawn_pos_actor(a)`` for even (roam) actors, the
        point itself for odd (emote) actors, each plus a 1.0 m margin --
        and whose class is exactly its ``real_class`` (even:
        ``eAI_SurvivorM_Mirek``; odd: ``eAI_SurvivorF_Eva``). No id is
        linked by the census or by elimination; no naming is imposed.
      - ``missing``: a row without ``real_class`` (or empty), a row of a
        declared class falling outside every zone of its class but less
        than 5.0 m from one, a driven id with no linking row while the
        linked zones do not cover every declared actor, a non-driven id
        landing in the zone of an actor that already has a driven id,
        or rows only from an uncertified / badly-schemed ``act_observe``.
      - ``fail``: a class that is not exactly a declared one, a position
        5.0 m or more from every zone of its class, a class contradicting
        the zone it falls in, one driven id linking to two actors, two
        driven ids linking to one actor, or a driven id absent from rows
        covering every declared actor.
      - Rows of ids that are not driven in the step are not judged by
        themselves; a non-driven row that links counts for coverage.
      - ``act_observe`` links only when certified (``backend_available_b
        == 1`` and ``adapter_ver == "dsbx-qa-exp1+" + <seal recomputed
        from the adapter sources at the manifest git_head>``, or the
        explicit synthetic stamp offline) and its ``scol`` is exactly
        ``actor_id, real_class, slot_name, item_class`` (S3 brief:113);
        when the seal cannot be verified the step is ``missing``.
      - Admitted identity write styles in ``DSBX_QA_X_Perf.c``: direct
        ``PutNum``/``PutStr`` payload writes, the core ``nk``/``nv``
        ``Insert`` pair, members fed from ``GetID()``/``GetNetworkID(out)``
        in any method order, same-file helpers returning an engine id, and
        ``Cast(...)`` receivers. Each write is judged at its own point.

3. Optional supplementary files in ``samples/`` (NEVER a source of state, marks or clocks:
   Sol r1 BLOQ 1/2; job state and marks come only from the raw ``job_read`` results of the
   core's bridge log, and the harness clock only from the bridge's deliver/result instants)
   - ``samples/step_<step>_polls.jsonl``: written by the runner (N12 wait record); ignored here.
   - ``samples/final_snap.json``: may only ADD violations; the closure needs a RAW snapshot.
   - ``samples/technical.json``: technical blocker report written by the runner on
     transport ``timeout``/``lost``, non-``done`` job termination
     (``stopped``/``failed``/``expired``), ``cleanup_incomplete``, or
     ``actor_driver_unavailable``. Causes affected checks to stay ``"missing"``
     and the part verdict to exit ``2 INCONCLUSO``.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path
from typing import Any

import f03_common
import gate_core

PASA, FALLA, INCONCLUSO = 0, 1, 2  # codigos de gate_core.verdict_name
import wire

SPIKE_ID = "S-perf"
CHECK_IDS = ("PRF-01", "PRF-02", "PRF-03", "PRF-04", "PRF-05", "PRF-06")

DEFAULT_MODSET_FIXTURE = (
    Path(__file__).resolve().parent / "fixtures" / "s_perf_modset.json"
)

# Geometry constants (S-perf brief Â§2.2.2)
CENTER_POS = (7500.0, 300.0, 7500.0)
DIRECTOR_POS = (7500.0, 300.0, 7495.0)
CLEAR_RADIUS_M = 65.0
MAX_DIRECTOR_DIST_M = 60.0
MIN_GROUP_SEP_M = 10.0
ROAM_SQUARE_RADIUS_M = 6.0
CREATURE_SWAY_RADIUS_M = 1.5
MIN_ACTOR_NEIGHBOR_SEP_M = 3.0

# Spawn flags (S-perf brief Â§2.1.2, #11)
SPAWN_FLAGS_OBJ = 12583972
SPAWN_FLAGS_AI = 12586020
FORBIDDEN_SPAWN_FLAG = 33554432

# Emote constants (S-perf brief Â§2.1.2)
EMOTE_CLAP_ID = 39
EMOTE_CB_CMD_CLAP = 1101

# Approved floor metric (#28, Q9) and window parameters (S-perf brief Â§2.1, Â§5)
FLOOR_FPS = 35.0
WARMUP_MIN_MS = 30000.0
WINDOW_MIN_MS = 60000.0
WINDOW_MAX_MS = 65000.0
EXPECTED_WINDOW_ROWS = 61
SAMPLE_STEP_MS = 1000.0
# The perf_sampler job page size is the PROBE's, not the brief's stale 20:
# DSBX_QA_X_Perf.c starts the job with StartJob(..., 8, 4096, ...) and
# DSBX_QA_Probe.c:1552-1568 chunks by job.m_PageSize (pagesN = ceil(rowsTotal/pageSize)).
# Willy's archived run has 61 rows in 8 pages (last one 5 rows), i.e. page size 8.
PROBE_JOB_PAGE_SIZE = 8
SAMPLE_DT_MIN_MS = 500.0
SAMPLE_DT_MAX_MS = 1500.0
FPS_REL_TOL = 0.10
DTSUM_DRIFT_TOL = 0.02
HARNESS_DRIFT_TOL = 0.05

# Continuous activity thresholds (S-perf brief Â§5, Â§11, Arbitraje N3 & N5)
ROAM_MIN_STEP_M = 0.05
CREATURES_MIN_STEP_M = 0.01
# The wire carries array<float> (DSBX_QA_Messages.c:50): a threshold value that
# round-trips through float32 lands slightly below the double literal
# (float32(0.01) = 0.009999999776482582). Boundary comparisons therefore use a
# tolerance of 1e-9, far below any clearly-below-minimum negative (Sol 8).
F32_TOL = 1e-9
ROAM_QUARTER_MIN_M = 2.0
ROAM_TOTAL_MIN_M = 15.0
ROAM_SUBSTEP_MIN_M = 0.15
ROAM_MIN_WP_LEGS = 2
CREATURES_QUARTER_MIN_M = 0.25
CREATURES_TOTAL_MIN_M = 1.5
EMOTE_QUARTER_MIN_COMPLETIONS = 1
EMOTE_TOTAL_MIN_COMPLETIONS = 4
EXPECTED_SNAP_CHECKPOINTS = 13
# Certified S3 adapter seal (S3 brief s2.1): act_observe exports
# adapter_ver = "dsbx-qa-exp1+" + DSBX_QA_ActorRegistry.GetAdapterStamp(),
# where the stamp is the 16-hex seal computed from the adapter sources at
# git_head (wire.compute_probe_stamp_from_pairs). Any other string --
# including "unstamped", a bare prefix or free text -- is not a certified
# adapter, however non-empty it is.
ADAPTER_VER_RE = re.compile(r"^dsbx-qa-exp1\+[0-9a-f]{16}$")

STEP_ORDER = ("base", "fixture", "inc1", "inc2")
STEP_ALIASES = {
    "0x": "base",
    "base": "base",
    "1x": "fixture",
    "fixture": "fixture",
    "2x": "inc1",
    "inc1": "inc1",
    "3x": "inc2",
    "inc2": "inc2",
    "cleanup": "cleanup",
}

STEP_SPEC: dict[str, dict[str, int]] = {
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

WINDOW_NCOL = (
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
)

SNAP_NCOL = (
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
)

PERF_VERBS = {
    "perf_preflight",
    "perf_step_apply",
    "perf_window_start",
    "perf_snap",
    "perf_budget_check",
}

COMMON_VERBS = {
    "job_read",
    "job_stop",
    "job_free",
    "poll_job",
    "stop_job",
    "hello",
    "noop",
    "ping",
}

N5_REQUIRED_REASONS = (
    "budget_exceeded:objects",
    "budget_exceeded:infected",
    "budget_exceeded:animals",
    "budget_exceeded:actors",
    "budget_exceeded:wardrobe_per_actor",
    "budget_exceeded:children_total",
    "budget_exceeded:combined_roots",
    "budget_exceeded:combined_entities",
)


# ---------------------------------------------------------------------------
# Geometry functions (S-perf brief Â§2.2.2)
# ---------------------------------------------------------------------------


def spawn_pos_object(idx: int, y: float = 300.0) -> tuple[float, float, float]:
    """Return (x, y, z) for SeaChest object ``idx`` (0..39)."""
    x = 7470.0 + (idx % 10) * 2.5
    z = 7525.0 + (idx // 10) * 2.5
    return (x, float(y), z)


def spawn_pos_infected(idx: int, y: float = 300.0) -> tuple[float, float, float]:
    """Return (x, y, z) base spawn for infected ``idx`` (0..19)."""
    x = 7520.0 + (idx % 5) * 4.0
    z = 7525.0 + (idx // 5) * 4.0
    return (x, float(y), z)


def spawn_pos_animal(idx: int, y: float = 300.0) -> tuple[float, float, float]:
    """Return (x, y, z) base spawn for animal ``idx`` (0..5)."""
    x = 7465.0 + (idx % 5) * 4.0
    z = 7460.0 + (idx // 5) * 4.0
    return (x, float(y), z)


def spawn_pos_actor(idx: int, y: float = 300.0) -> tuple[float, float, float]:
    """Return (x, y, z) base spawn for actor ``idx`` (0..3) on the 2x2 grid."""
    ax = 7508.0 + (idx % 2) * 15.0
    az = 7470.0 - (idx // 2) * 15.0
    return (ax, float(y), az)


def _dist_xz(p1: tuple[float, float], p2: tuple[float, float]) -> float:
    return math.hypot(p1[0] - p2[0], p1[1] - p2[1])


def _point_to_box_dist_xz(
    pt: tuple[float, float],
    box_min_x: float,
    box_max_x: float,
    box_min_z: float,
    box_max_z: float,
) -> float:
    dx = max(box_min_x - pt[0], 0.0, pt[0] - box_max_x)
    dz = max(box_min_z - pt[1], 0.0, pt[1] - box_max_z)
    return math.hypot(dx, dz)


def _box_to_box_dist_xz(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    dx = max(a[0] - b[1], 0.0, b[0] - a[1])
    dz = max(a[2] - b[3], 0.0, b[2] - a[3])
    return math.hypot(dx, dz)


def verify_geometry_spec(k: int = 3) -> dict[str, Any]:
    """Verify Â§2.2.2 geometry separations and director distance for step index ``k``."""
    step_name = {0: "base", 1: "fixture", 2: "inc1", 3: "inc2"}.get(k, "inc2")
    spec = STEP_SPEC[step_name]
    dir_xz = (DIRECTOR_POS[0], DIRECTOR_POS[2])
    cen_xz = (CENTER_POS[0], CENTER_POS[2])

    obj_boxes: list[tuple[float, float, float, float]] = []
    inf_boxes: list[tuple[float, float, float, float]] = []
    ani_boxes: list[tuple[float, float, float, float]] = []
    act_boxes: list[tuple[float, float, float, float]] = []
    all_Check_pts: list[tuple[float, float]] = []

    for i in range(spec["objects_n"]):
        x, _, z = spawn_pos_object(i)
        obj_boxes.append((x, x, z, z))
        all_Check_pts.append((x, z))

    for i in range(spec["infected_n"]):
        x, _, z = spawn_pos_infected(i)
        r = CREATURE_SWAY_RADIUS_M
        inf_boxes.append((x - r, x + r, z, z))
        all_Check_pts.extend([(x - r, z), (x + r, z)])

    for i in range(spec["animals_n"]):
        x, _, z = spawn_pos_animal(i)
        r = CREATURE_SWAY_RADIUS_M
        ani_boxes.append((x - r, x + r, z, z))
        all_Check_pts.extend([(x - r, z), (x + r, z)])

    for a in range(spec["actors_n"]):
        ax, _, az = spawn_pos_actor(a)
        r = ROAM_SQUARE_RADIUS_M if (a % 2 == 0) else 0.0
        act_boxes.append((ax - r, ax + r, az - r, az + r))
        for vx in (ax - r, ax + r):
            for vz in (az - r, az + r):
                all_Check_pts.append((vx, vz))

    max_director_dist = max(
        (_dist_xz(pt, dir_xz) for pt in all_Check_pts),
        default=0.0,
    )
    max_center_dist = max(
        (_dist_xz(pt, cen_xz) for pt in all_Check_pts),
        default=0.0,
    )

    groups = {
        "objects": obj_boxes,
        "infected": inf_boxes,
        "animals": ani_boxes,
        "actors": act_boxes,
    }
    group_names = ("objects", "infected", "animals", "actors")
    pair_dists: dict[str, float] = {}
    min_inter_group = float("inf")
    for idx_a, ga in enumerate(group_names):
        for gb in group_names[idx_a + 1 :]:
            boxes_a = groups[ga]
            boxes_b = groups[gb]
            if not boxes_a or not boxes_b:
                continue
            d = min(_box_to_box_dist_xz(ba, bb) for ba in boxes_a for bb in boxes_b)
            pair_dists[f"{ga}_{gb}"] = round(d, 4)
            if d < min_inter_group:
                min_inter_group = d

    if min_inter_group == float("inf"):
        min_inter_group = 0.0

    # Neighbor actor square distance across the full 2x2 grid assuming 6.0 m radius squares
    full_actor_squares = []
    for a in range(4):
        ax, _, az = spawn_pos_actor(a)
        r = ROAM_SQUARE_RADIUS_M
        full_actor_squares.append((ax - r, ax + r, az - r, az + r))
    min_actor_sep = min(
        _box_to_box_dist_xz(full_actor_squares[i], full_actor_squares[j])
        for i in range(len(full_actor_squares))
        for j in range(i + 1, len(full_actor_squares))
    )

    valid = (
        max_director_dist < MAX_DIRECTOR_DIST_M
        and max_center_dist <= CLEAR_RADIUS_M
        and (min_inter_group >= MIN_GROUP_SEP_M if all_Check_pts else True)
        and min_actor_sep >= MIN_ACTOR_NEIGHBOR_SEP_M
    )
    return {
        "valid": valid,
        "k": k,
        "step_id": step_name,
        "max_director_dist_m": round(max_director_dist, 4),
        "max_center_dist_m": round(max_center_dist, 4),
        "min_inter_group_dist_m": round(min_inter_group, 4),
        "min_actor_square_sep_m": round(min_actor_sep, 4),
        "group_pair_min_dist_m": pair_dists,
    }


# ---------------------------------------------------------------------------
# Payload and JSONL helpers
# ---------------------------------------------------------------------------


def _checks_out(checks: dict[str, str], reasons: list[str]) -> list[dict[str, str]]:
    """Core verdict format: list of {id, status, detail} (f03_common.aggregate_spike reads it)."""
    out: list[dict[str, str]] = []
    for cid in CHECK_IDS:
        detail = ""
        prefix = f"{cid}:"
        for r in reasons:
            if r.startswith(prefix):
                detail = r[len(prefix):].strip()[:300]
                break
        out.append({"detail": detail, "id": cid, "status": checks.get(cid, "missing")})
    return out


_CORE_EVENT_KINDS = ("enq", "deliver", "result", "expire", "lost")


def _merge_core_events(raw: list[Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Join the REAL bridge event log (enq -> deliver -> result, written by the harness core
    from the HTTP traffic) into one record per op. Anything not written by the core
    (no ``ev``) is a violation: the evaluator never accepts pre-merged records."""
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    viol: list[str] = []
    for idx, ev in enumerate(raw):
        if not isinstance(ev, dict) or not isinstance(ev.get("ev"), str):
            viol.append(f"record[{idx}] is not a bridge event (no 'ev')")
            continue
        kind = ev["ev"]
        if kind not in _CORE_EVENT_KINDS:
            continue  # hello, poll, keepalive, test_mode, ... are not operations
        op_id = ev.get("op_id")
        if not isinstance(op_id, str) or not op_id.strip():
            viol.append(f"record[{idx}] missing valid op_id")
            continue
        t_ms = ev.get("t_ms")
        if kind == "enq":
            if op_id in merged:
                viol.append(f"duplicate op_id {op_id!r}")
                continue
            merged[op_id] = {
                "op_id": op_id,
                "verb": ev.get("verb"),
                "peer": ev.get("peer"),
                "args": ev.get("args") if isinstance(ev.get("args"), dict) else {},
                "deliver_args": None,
                "issued_ms": t_ms,
                "deliver_ms": None,
                "result": None,
                "result_ms": None,
                "terminal": None,
                "terminal_ms": None,
            }
            order.append(op_id)
            continue
        rec = merged.get(op_id)
        if rec is None:
            viol.append(f"{kind} for op {op_id!r} without enq")
            continue
        if kind == "deliver":
            if rec["deliver_ms"] is None:
                rec["deliver_ms"] = t_ms
                rec["deliver_args"] = ev.get("args") if isinstance(ev.get("args"), dict) else {}
                if ev.get("peer") not in (None, rec["peer"]):
                    viol.append(f"op {op_id}: delivered to {ev.get('peer')!r}, enqueued for {rec['peer']!r}")
        elif kind == "result":
            if rec["result"] is None and isinstance(ev.get("result"), dict):
                rec["result"] = ev["result"]
                rec["result_ms"] = t_ms
        elif rec["terminal"] is None:  # expire / lost
            rec["terminal"] = kind
            rec["terminal_ms"] = t_ms
    out: list[dict[str, Any]] = []
    for op_id in order:
        rec = merged[op_id]
        issued = rec["issued_ms"]
        if rec["result"] is not None:
            if rec["deliver_ms"] is None:
                viol.append(f"op {op_id}: result without deliver")
                continue
            body = rec["result"]
            read = dict(body.get("read") or {}) if isinstance(body.get("read"), dict) else {}
            read["status"] = body.get("status")
            read["reason"] = body.get("reason", "")
            out.append(
                {
                    "op_id": op_id,
                    "verb": rec["verb"],
                    "peer": rec["peer"],
                    "args": rec["args"],
                    "deliver_args": rec.get("deliver_args"),
                    "issued_ms": issued,
                    "ack_ms": rec["deliver_ms"],
                    "read_ms": rec["result_ms"],
                    "ack": {"status": "ok", "reason": ""},
                    "read": read,
                    "frame_recv": body.get("frame_recv"),
                    "frame_done": body.get("frame_done"),
                    "recv_ms": body.get("recv_ms"),
                    "done_ms": body.get("done_ms"),
                }
            )
        else:
            status = "lost" if rec["terminal"] == "lost" else "timeout"
            t_end = rec["terminal_ms"] if rec["terminal_ms"] is not None else issued
            out.append(
                {
                    "op_id": op_id,
                    "verb": rec["verb"],
                    "peer": rec["peer"],
                    "args": rec["args"],
                    "deliver_args": rec.get("deliver_args"),
                    "issued_ms": issued,
                    "ack_ms": rec["deliver_ms"] if rec["deliver_ms"] is not None else issued,
                    "read_ms": t_end,
                    "ack": {"status": "ok", "reason": ""},
                    "read": {"status": status, "reason": status, "has": []},
                }
            )
    return out, viol



def _foreign_pair_set(num: dict[str, Any]) -> set[tuple[int, int]] | None:
    """(container, item) identity pairs of N4/N6, as separate exact integers (D1)."""
    keys = ("foreign_chest_id_n", "foreign_garment_id_n",
            "foreign_chest_container_n", "foreign_garment_container_n")
    if any(not _is_finite_number(num.get(k)) for k in keys):
        return None
    vals = [float(num[k]) for k in keys]
    if any(v != int(v) or not (0 <= v < 2**24) for v in vals):
        return None
    return {(int(vals[2]), int(vals[0])), (int(vals[3]), int(vals[1]))}


def _strip_perf_comments(text: str) -> str:
    """Remove // and /* */ comments, preserving string literals and newlines."""
    out: list[str] = []
    i, n, in_str = 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "/":
            i += 2
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            i += 2
            while i + 1 < n and not (text[i] == "*" and text[i + 1] == "/"):
                if text[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _blank_perf_strings(text: str) -> str:
    out: list[str] = []
    i, n, in_str = 0, len(text), False
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                out.append("  ")
                i += 2
                continue
            if ch == '"':
                in_str = False
                out.append(ch)
            else:
                out.append("\n" if ch == "\n" else " ")
            i += 1
            continue
        if ch == '"':
            in_str = True
        out.append(ch)
        i += 1
    return "".join(out)


_PERF_ID_FIELDS = ("foreign_chest_id", "foreign_garment_id")
_PERF_N4_FIELD = "census_foreign_id"
_PERF_ASSIGN_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z_][A-Za-z0-9_]*)\s*(?<![=!<>])=(?!=)\s*([^;]+);")
_PERF_NUMERIC_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
_PERF_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PERF_ENGINE_CALL_RE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_.]*\s*\([^()]*\)\s*\.\s*|[A-Za-z_][A-Za-z0-9_.]*\.)(?:GetID|GetNetworkID)\s*\(\s*\)$")
_PERF_HELPER_CALL_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*\(.*\)$")
_PERF_GETNET_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_.]*\.GetNetworkID\s*\(\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:,[^)]*)?\)")
_PERF_OWN_DEF_RE = re.compile(r"(?<![A-Za-z0-9_.])(?:int|void|bool|float|string)\s+(GetID|GetNetworkID)\s*\([^;{}]*\)\s*\{")
_PERF_PUT_RE = re.compile(r"\b\w+\s*\([^;]*?\"(foreign_chest_id_n|foreign_garment_id_n|census_foreign_id_n)\"\s*,\s*([^;]*)\)\s*;")
_PERF_NK_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_.]*)\.nk\s*\.\s*Insert\s*\(\s*\"([^\"]+)\"\s*\)")
_PERF_NV_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_.]*)\.nv\s*\.\s*Insert\s*\(([^;]*)\)\s*;")
_PERF_FUNC_RE = re.compile(r"(?<![A-Za-z0-9_.])([A-Za-z_][A-Za-z0-9_]*)\s*\([^;{}]*\)\s*\{")
_PERF_RETURN_RE = re.compile(r"\breturn\s+([^;]+);")
_PERF_CONTROL = frozenset({"if", "for", "foreach", "while", "switch", "catch", "else", "return"})
_PERF_PUT_GENERIC_RE = re.compile(r"\bPutNum\s*\(\s*[^,;]+?,\s*(\"[^\"]*\"|[A-Za-z_][A-Za-z0-9_]*)\s*,\s*([^;]+?)\)\s*;")
_PERF_CONST_STR_RE = re.compile(r"\bconst\s+string\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?<![=!<>])=(?!=)\s*\"([^\"]*)\"\s*;")


def _perf_expr_provenance(expr: str, prov: dict[str, str], helpers: frozenset = frozenset()) -> str:
    """Provenance of one expression at ONE point of the file (r4 point 1).

    ``engine`` = ``<recv>.GetID()``/``<recv>.GetNetworkID()`` (a ``Cast(...)``
    receiver counts), a call to a same-file helper whose own return is engine,
    or a local/member whose latest assignment BEFORE this point was engine;
    ``zero`` = literal 0 (the contractual reset after retirement);
    ``bad`` = any literal, arithmetic or unknown source."""
    e = expr.strip()
    if _PERF_ENGINE_CALL_RE.match(e):
        return "engine"
    if _PERF_NUMERIC_RE.match(e):
        return "zero" if float(e) == 0.0 else "bad"
    if _PERF_IDENT_RE.match(e):
        return prov.get(e, "bad")
    hm = _PERF_HELPER_CALL_RE.match(e)
    if hm and hm.group(1) in helpers:
        return "engine"
    return "bad"


def _perf_function_spans(code: str) -> list[tuple[int, int, str]]:
    """(start, end, name) of each method body, by brace matching.

    Only blocks at class depth (brace depth 1 at the declaration) count as
    methods: a ``foreach``/``if`` or any nested block is never a method, so
    locals are never reset on leaving a nested block (r5 point 1)."""
    spans: list[tuple[int, int, str]] = []
    for m in _PERF_FUNC_RE.finditer(code):
        name = m.group(1)
        if name in _PERF_CONTROL:
            continue
        if code[: m.start()].count("{") - code[: m.start()].count("}") not in (0, 1):
            continue
        depth, i = 0, m.end() - 1
        while i < len(code):
            if code[i] == "{":
                depth += 1
            elif code[i] == "}":
                depth -= 1
                if depth == 0:
                    break
            i += 1
        spans.append((m.start(), i, name))
    return spans


def _perf_class_members(code: str, spans: list[tuple[int, int, str]]) -> set[str]:
    """Names declared at class scope (any prefix, not only ``m_``)."""
    masked = list(code)
    for s, e, _n in spans:
        for i in range(s, min(e + 1, len(masked))):
            if masked[i] != "\n":
                masked[i] = " "
    outside = "".join(masked)
    members: set[str] = set()
    for m in re.finditer(r"\b[A-Za-z_][A-Za-z0-9_]*(?:\s*<[^;{}()]*>)?\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:=(?!=)[^;]*)?;", outside):
        members.add(m.group(1))
    return members


def _perf_collect_assignments(code: str, spans: list[tuple[int, int, str]], members: set[str]):
    """Order-independent assignments: members class-wide, locals method-wide."""
    def _func_at(pos: int) -> int:
        best = -1
        for i, (s, e, _n) in enumerate(spans):
            if s <= pos <= e and (best < 0 or spans[i][0] >= spans[best][0]):
                best = i
        return best

    member_assigns: dict[str, list[tuple[str, int]]] = {}
    local_assigns: dict[tuple[int, str], list[tuple[str, int]]] = {}

    def _add(pos: int, name: str, rhs: str) -> None:
        if name in members:
            member_assigns.setdefault(name, []).append((rhs, _func_at(pos)))
        else:
            local_assigns.setdefault((_func_at(pos), name), []).append((rhs, _func_at(pos)))

    for m in _PERF_GETNET_RE.finditer(code):
        _add(m.start(), m.group(1), "__engine__")
    for m in _PERF_ASSIGN_RE.finditer(code):
        _add(m.start(), m.group(1), m.group(2).strip())
    return _func_at, member_assigns, local_assigns


def _perf_make_classifier(member_assigns, local_assigns, helpers: frozenset):
    def classify_expr(rhs: str, func_idx: int, seen: frozenset) -> str:
        e = rhs.strip()
        if e == "__engine__":
            return "engine"
        if _PERF_ENGINE_CALL_RE.match(e):
            return "engine"
        if _PERF_NUMERIC_RE.match(e):
            return "zero" if float(e) == 0.0 else "bad"
        if _PERF_IDENT_RE.match(e):
            return classify_var(e, func_idx, seen)
        hm = _PERF_HELPER_CALL_RE.match(e)
        if hm and hm.group(1) in helpers:
            return "engine"
        return "bad"

    def classify_var(name: str, func_idx: int, seen: frozenset = frozenset()) -> str:
        key = (func_idx, name)
        if key in seen:
            return "bad"
        if (func_idx, name) in local_assigns:
            assigns = local_assigns[(func_idx, name)]
        elif name in member_assigns:
            assigns = member_assigns[name]
        elif (-1, name) in local_assigns:
            assigns = local_assigns[(-1, name)]
        else:
            return "bad"
        seen2 = seen | {key}
        classes = [classify_expr(r, r_func, seen2) for r, r_func in assigns]
        if any(c == "bad" for c in classes):
            return "bad"
        if any(c == "engine" for c in classes):
            return "engine"
        return "zero"

    return classify_expr, classify_var


def _perf_helper_engine_funcs(code: str, spans: list[tuple[int, int, str]]) -> frozenset:
    """Engine helper only if ALL its returns are engine or 0 (r5 point 1)."""
    members = _perf_class_members(code, spans)
    _fa, member_assigns, local_assigns = _perf_collect_assignments(code, spans, members)
    helpers: set[str] = set()
    for _ in range(6):
        grew = False
        classify_expr, _cv = _perf_make_classifier(member_assigns, local_assigns, frozenset(helpers))
        for idx, (start, end, name) in enumerate(spans):
            if name in helpers or name in ("GetID", "GetNetworkID"):
                continue
            rets = [m.group(1).strip() for m in _PERF_RETURN_RE.finditer(code[start:end])]
            if not rets:
                continue
            classes = [classify_expr(r, idx, frozenset()) for r in rets]
            if all(c in ("engine", "zero") for c in classes) and any(c == "engine" for c in classes):
                helpers.add(name)
                grew = True
        if not grew:
            break
    return frozenset(helpers)


def scan_perf_enforcescript_source(text: str) -> list[str]:
    """Static scan of DSBX_QA_X_Perf.c (D1/C12, like PER-10 in s_persist_eval).

    The real engine signature is ``proto void GetNetworkID(out int, out int)``
    (object.c:819): identities arrive through ``out`` parameters, so
    ``rag.GetNetworkID(lo, hi); field = lo;`` is honest, as are a direct
    ``field = rag.GetID();``, a direct payload write
    ``PutNum(res, "foreign_chest_id_n", rag.GetID())`` and the contractual
    reset ``field = 0;`` after retirement (0 is the only admitted literal).

    Blocked classes (every reproduced variant): a non-zero literal assigned
    directly, through a local, or as the payload value behind a decoy local;
    arithmetic around the engine call (``4101 + 0*GetID()``, ``GetID()+1``);
    compound ``+=`` on an identity; an extension-defined ``GetID``/
    ``GetNetworkID``; the retired ``chest_id*10000+garment_id`` signature; and
    a fixed ``census_foreign_id`` (N4), judged whenever it is assigned.

    Residual risk (orchestrator arbitration): this is a lexical scan, not a
    dataflow proof. It cannot close arbitrary obfuscation (identities routed
    through arrays, containers, helper functions in other files, or computed
    by an engine call whose result is stored and later copied across scopes
    it cannot see). Those classes are NOT claimed blocked; only the classes
    above, each covered by a regression, are."""
    no_comments = _strip_perf_comments(text)
    out: list[str] = []
    if re.search(r'"act_(?:behaviour|emote|observe|scene|reset|env|combat)', no_comments):
        out.append("DSBX_QA_X_Perf.c: S-perf extension must not serve act_* verbs (only the S3 adapter does)")
    code = _blank_perf_strings(no_comments)
    if re.search(r"\*\s*10000\b", code):
        out.append("DSBX_QA_X_Perf.c: encoded chest_id*10000+garment_id signature is retired (D1)")
    own = _PERF_OWN_DEF_RE.search(code)
    if own:
        out.append(f"DSBX_QA_X_Perf.c: extension defines its own {own.group(1)}() instead of the engine GetNetworkID()/GetID()")
    # Order-independent provenance per variable (r5 point 1): a member is
    # judged over the whole class (declared at class scope, any prefix), a
    # local over its whole method including nested blocks. bad if any
    # assignment is a non-zero literal, arithmetic or unknown; engine if at
    # least one assignment is engine and the rest are engine or 0.
    spans = _perf_function_spans(code)
    helpers = _perf_helper_engine_funcs(code, spans)
    members = _perf_class_members(code, spans)
    _func_at, member_assigns, local_assigns = _perf_collect_assignments(code, spans, members)
    classify_expr, classify_var = _perf_make_classifier(member_assigns, local_assigns, helpers)
    const_str = {m.group(1): m.group(2) for m in _PERF_CONST_STR_RE.finditer(no_comments)}
    payload_writes: dict[str, list[str]] = {}
    unrecognized_write = False

    def _add_write(pos: int, wire: str, rhs: str) -> None:
        payload_writes.setdefault(wire, []).append(classify_expr(rhs, _func_at(pos), frozenset()))

    for m in _PERF_PUT_GENERIC_RE.finditer(no_comments):
        key_tok, rhs = m.group(1), m.group(2).strip()
        if key_tok.startswith('"'):
            wire = key_tok[1:-1]
        elif key_tok in const_str:
            wire = const_str[key_tok]
        else:
            unrecognized_write = True
            continue
        if wire in ("foreign_chest_id_n", "foreign_garment_id_n", "census_foreign_id_n"):
            _add_write(m.start(), wire, rhs)
    _nk_nv: list[tuple[int, str, str, str, str]] = []
    for m in _PERF_NK_RE.finditer(no_comments):
        _nk_nv.append((m.start(), "nk", m.group(2), "", m.group(1)))
    for m in _PERF_NV_RE.finditer(no_comments):
        _nk_nv.append((m.start(), "nv", "", m.group(2).strip(), m.group(1)))
    # Pair EVERY key with the next value of the same payload (FIFO over
    # all keys, r6 point 2), and only then select the identity fields: a
    # queue holding only identity keys misaligns every value after a
    # foreign key (metric_n between the two identities).
    # Pairing is per RECEIVER and per method (r7 point 1): two payloads
    # written through different receivers (cargo.read, census.read) in
    # one method have independent nk/nv streams; a single global queue
    # attributes the metric value of one payload to the identity key of
    # the other. Literal identity values still classify "bad" per pair.
    # Local aliases of a receiver are resolved to their root within the
    # method before pairing (r8 point 1): a local assigned exactly another
    # receiver is that receiver (``T y = res.read;``, or ``T y = res;``
    # followed by ``y.read``). Ambiguous reassignments do not resolve.
    _alias: dict[tuple[int, str], str] = {}
    _alias_bad: set[tuple[int, str]] = set()
    for _am in _PERF_ASSIGN_RE.finditer(code):
        _an, _ar = _am.group(1), _am.group(2).strip()
        if _an in members or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", _ar):
            continue
        _ak = (_func_at(_am.start()), _an)
        if _ak in _alias and _alias[_ak] != _ar:
            _alias_bad.add(_ak)
        else:
            _alias[_ak] = _ar
    for _ak in _alias_bad:
        _alias.pop(_ak, None)

    def _resolve_receiver(receiver: str, func_idx: int) -> str:
        cur, seen = receiver, set()
        while True:
            first, _, rest = cur.partition(".")
            if first in seen or (func_idx, first) not in _alias:
                return cur
            seen.add(first)
            base = _alias[(func_idx, first)]
            cur = base + ("." + rest if rest else "")

    _queues: dict[tuple[int, str], list[str]] = {}
    for pos, kind, key, rhs, receiver in sorted(_nk_nv):
        _qkey = (_func_at(pos), _resolve_receiver(receiver, _func_at(pos)))
        if kind == "nk":
            _queues.setdefault(_qkey, []).append(key)
        elif _queues.get(_qkey):
            _wire = _queues[_qkey].pop(0)
            if _wire in ("foreign_chest_id_n", "foreign_garment_id_n", "census_foreign_id_n"):
                _add_write(pos, _wire, rhs)
        else:
            unrecognized_write = True

    def _field_class(field: str) -> str | None:
        # A variable named exactly like the field, in any scope.
        found = False
        for (fi, nm), _a in list(local_assigns.items()):
            if nm in (field, field + "_n"):
                found = True
                if classify_var(nm, fi) == "bad":
                    return "bad"
        if field in member_assigns or (field + "_n") in member_assigns:
            found = True
            nm = field if field in member_assigns else field + "_n"
            if classify_var(nm, -1) == "bad":
                return "bad"
        if not found:
            return None
        # engine only if at least one such variable is engine-classified
        for (fi, nm) in list(local_assigns):
            if nm in (field, field + "_n") and classify_var(nm, fi) == "engine":
                return "engine"
        if (field in member_assigns and classify_var(field, -1) == "engine") or (
            (field + "_n") in member_assigns and classify_var(field + "_n", -1) == "engine"
        ):
            return "engine"
        return "zero"

    for field in _PERF_ID_FIELDS:
        wire = field + "_n"
        if wire in payload_writes:
            ps = payload_writes[wire]
            if any(p == "bad" for p in ps) or "engine" not in ps:
                out.append(f"DSBX_QA_X_Perf.c: {field} does not come from GetNetworkID()/GetID() of the observed entity")
            continue
        if unrecognized_write:
            out.append(f"DSBX_QA_X_Perf.c: {field} written through an unrecognized identity path instead of GetNetworkID()/GetID() of the observed entity")
            continue
        fc = _field_class(field)
        if fc is None:
            out.append(f"DSBX_QA_X_Perf.c: {field} is never assigned from GetNetworkID()/GetID() of the observed entity")
        elif fc != "engine":
            out.append(f"DSBX_QA_X_Perf.c: {field} assigned numeric literal or non-engine expression instead of GetNetworkID()/GetID() of the observed entity")
    n4_wire = payload_writes.get(_PERF_N4_FIELD + "_n", [])
    if n4_wire:
        if any(p == "bad" for p in n4_wire):
            out.append("DSBX_QA_X_Perf.c: census_foreign_id does not come from GetNetworkID()/GetID() of the observed entity")
    else:
        n4_fc = _field_class(_PERF_N4_FIELD)
        if n4_fc is not None and n4_fc != "engine":
            out.append("DSBX_QA_X_Perf.c: census_foreign_id assigned numeric literal or non-engine expression instead of GetNetworkID()/GetID()")
    for field in _PERF_ID_FIELDS + (_PERF_N4_FIELD,):
        if re.search(rf"(?<![A-Za-z0-9_]){field}(?:_n)?\s*\+=", code):
            out.append(f"DSBX_QA_X_Perf.c: {field} assigned with += instead of GetNetworkID()/GetID()")
    return out


_PERF_SOURCE_REL_PATHS = (
    "DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Perf.c",
    "qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Perf.c",
)
_PERF_GIT_HEAD_RE = re.compile(r"^[0-9a-fA-F]{40,64}$")


def _perf_source_at_commit(git_head: str, repo_root: Path | str | None) -> str | None:
    """DSBX_QA_X_Perf.c text at ``git_head`` via git show; None if unreadable."""
    top = f03_common._git_toplevel(f03_common._resolve_repo_root(Path(repo_root) if repo_root else None))
    if top is None:
        return None
    for rel in _PERF_SOURCE_REL_PATHS:
        try:
            proc = subprocess.run(
                ["git", "show", f"{git_head}:{rel}"],
                cwd=str(top), capture_output=True, timeout=15, check=False,
            )
        except Exception:
            continue
        if proc.returncode == 0:
            try:
                return proc.stdout.decode("utf-8")
            except UnicodeDecodeError:
                return None
    return None


_ADAPTER_PREFIXES = (
    "DayZSandbox_dev/qa/probe/DayZSandbox_QA_Expansion",
    "qa/probe/DayZSandbox_QA_Expansion",
)
_ADAPTER_STAMP_REL = "scripts/5_Mission/DSBX_QA_Exp_Stamp.c"


def _adapter_stamp_at_commit(git_head: str, repo_root: Path | str | None) -> str | None:
    """Expected S3 adapter seal at ``git_head`` (S3 brief s2.1, r4 point 2).

    Same algorithm as the core stamp (``wire.compute_probe_stamp_from_pairs``)
    over the adapter files listed by the S3 brief, excluding its stamp file.
    The core has no ``compute_exp_stamp_at_commit`` -- only
    ``f03_common.compute_probe_stamp_at_commit`` for the core probe -- so the
    adapter seal is recomputed here from the versioned adapter sources.
    Returns None when it cannot be verified (no adapter at that commit)."""
    top = f03_common._git_toplevel(f03_common._resolve_repo_root(Path(repo_root) if repo_root else None))
    if top is None:
        return None
    for prefix in _ADAPTER_PREFIXES:
        try:
            ls = subprocess.run(["git", "ls-tree", "-r", "--name-only", git_head, "--", prefix],
                                cwd=str(top), capture_output=True, timeout=15, check=False)
        except Exception:
            continue
        if ls.returncode != 0:
            continue
        paths = [p.strip() for p in ls.stdout.decode("utf-8", "replace").splitlines() if p.strip()]
        if not paths:
            continue
        pairs: list[tuple[str, bytes]] = []
        for tree_path in sorted(paths):
            rel = tree_path[len(prefix) + 1:] if tree_path.startswith(prefix + "/") else tree_path
            if rel == _ADAPTER_STAMP_REL:
                continue
            try:
                show = subprocess.run(["git", "show", f"{git_head}:{tree_path}"],
                                      cwd=str(top), capture_output=True, timeout=15, check=False)
            except Exception:
                return None
            if show.returncode != 0:
                return None
            pairs.append((rel, show.stdout))
        return wire.compute_probe_stamp_from_pairs(pairs) if pairs else None
    return None


def _manifest_git_head(part_path: Path) -> str | None:
    try:
        manifest = json.loads((part_path / "manifest.json").read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(manifest, dict):
        return None
    for section in ("identity", "harness"):
        sub = manifest.get(section)
        if isinstance(sub, dict) and isinstance(sub.get("git_head"), str) and sub["git_head"].strip():
            return sub["git_head"].strip()
    return None


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    return math.isfinite(float(val))


def _int_page(val: Any) -> int | None:
    """A page index is only valid as an exact INTEGER (Sol P1d H1: not 0.25, not absent)."""
    if not _is_finite_number(val):
        return None
    f = float(val)
    return int(f) if f == int(f) else None


def _unpack_any_payload(obj: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Unpack either a wire payload or an already-unpacked payload dict."""
    if not isinstance(obj, dict):
        return None, "payload_not_dict"
    if "str" in obj and "num" in obj and isinstance(obj["str"], dict) and isinstance(obj["num"], dict):
        for k, v in obj["str"].items():
            if not isinstance(k, str) or not isinstance(v, str):
                return None, "invalid_str_entry"
        for k, v in obj["num"].items():
            if not isinstance(k, str) or not _is_finite_number(v):
                return None, "non_finite_num_entry"
        rows = obj.get("rows", [])
        if isinstance(rows, int):
            rows = []
        if not isinstance(rows, list):
            return None, "invalid_rows_list"
        for r in rows:
            if not isinstance(r, dict):
                return None, "row_not_dict"
            for rk, rv in r.items():
                if isinstance(rv, str):
                    continue
                if not _is_finite_number(rv):
                    return None, f"non_finite_row_val:{rk}"
        return {
            "str": dict(obj["str"]),
            "num": dict(obj["num"]),
            "ncol": list(obj.get("ncol", [])),
            "scol": list(obj.get("scol", [])),
            "rows": list(rows),
        }, None

    if all(k in obj for k in wire.PAYLOAD_KEYS):
        try:
            unpacked = wire.unpack_payload(obj)
            return unpacked, None
        except Exception as exc:
            return None, f"wire_unpack_error:{exc}"

    return None, "unrecognized_payload_shape"


def _extract_request_payload(rec: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    for key in ("args", "payload_req", "req_payload", "payload"):
        cand = rec.get(key)
        if isinstance(cand, dict):
            if all(k in cand for k in wire.PAYLOAD_KEYS):
                try:
                    wire.check_arg_strings(cand)
                except Exception as exc:
                    return {"str": {}, "num": {}, "rows": []}, f"arg_strings:{exc}"
            unpacked, err = _unpack_any_payload(cand)
            if err is not None:
                return {"str": {}, "num": {}, "rows": []}, err
            for sv in unpacked["str"].values():
                if len(sv) > wire.MAX_ARG_STR_CHARS:
                    return {"str": {}, "num": {}, "rows": []}, "arg_str_exceeds_max"
            return unpacked, None
    return {"str": {}, "num": {}, "rows": []}, None


def _extract_result_envelope(rec: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Validate and extract result status, reason, has, and unpacked payload."""
    read = rec.get("read")
    ack = rec.get("ack")
    if not isinstance(ack, dict) or not isinstance(ack.get("status"), str):
        return None, "missing_or_invalid_ack"
    if not isinstance(read, dict) or not isinstance(read.get("status"), str):
        return None, "missing_or_invalid_read"

    status = read["status"]
    reason = read.get("reason", "")
    if not isinstance(reason, str):
        return None, "reason_not_str"

    if status not in ("done", "rejected", "error", "timeout", "lost"):
        return None, f"invalid_read_status:{status}"

    has = read.get("has")
    if status == "done":
        if has is not None and has != ["payload"]:
            return None, f"done_invalid_has:{has}"
    elif status in ("rejected", "error"):
        if has is not None and has != []:
            return None, f"non_done_non_empty_has:{has}"

    # Extract payload for done results
    payload_src = None
    if "payload_res" in rec and isinstance(rec["payload_res"], dict):
        payload_src = rec["payload_res"]
    elif "payload" in read and isinstance(read["payload"], dict):
        payload_src = read["payload"]
    elif all(k in read for k in wire.PAYLOAD_KEYS):
        payload_src = {k: read[k] for k in wire.PAYLOAD_KEYS}
    elif "str" in read and "num" in read:
        payload_src = read

    if status == "done":
        if payload_src is None:
            return None, "done_missing_payload"
        unpacked, err = _unpack_any_payload(payload_src)
        if err is not None or unpacked is None:
            return None, f"done_bad_payload:{err}"
        # Merge multi-page rows if present on the record
        extra_rows: list[dict[str, Any]] = []
        if isinstance(rec.get("pages"), list) and rec["pages"]:
            for pg in rec["pages"]:
                pg_unpacked, pg_err = _unpack_any_payload(pg)
                if pg_err is not None or pg_unpacked is None:
                    return None, f"page_bad_payload:{pg_err}"
                extra_rows.extend(pg_unpacked["rows"])
        elif isinstance(rec.get("rows"), list):
            for r in rec["rows"]:
                if not isinstance(r, dict):
                    return None, "rec_row_not_dict"
                for rk, rv in r.items():
                    if not isinstance(rv, str) and not _is_finite_number(rv):
                        return None, f"rec_row_non_finite:{rk}"
                extra_rows.append(r)
        if extra_rows:
            unpacked = dict(unpacked)
            unpacked["rows"] = extra_rows
    else:
        # On rejected/error, wire payload if present must be empty
        if all(k in read for k in wire.PAYLOAD_KEYS):
            for k in ("sk", "sv", "nk", "nv", "ncol", "ncell", "scol", "scell"):
                if read.get(k) != []:
                    return None, f"rejected_non_empty_wire_field:{k}"
            if read.get("rows", 0) != 0:
                return None, "rejected_non_zero_rows"
        unpacked = {"str": {}, "num": {}, "ncol": [], "scol": [], "rows": []}

    return {
        "status": status,
        "reason": reason,
        "ack_status": ack["status"],
        "ack_reason": ack.get("reason", ""),
        "payload": unpacked,
    }, None


def _normalize_step_id(raw_step: str) -> str:
    return STEP_ALIASES.get(raw_step.strip(), raw_step.strip())


def _class_tokens_from_csv(csv: str | None) -> list[str]:
    if not csv:
        return []
    return [t.strip() for t in str(csv).split(",") if t.strip()]


def _flatten_required_classes(rc: Any) -> set[str]:
    out: set[str] = set()
    if not isinstance(rc, dict):
        return out
    for val in rc.values():
        if isinstance(val, list):
            out.update(str(x) for x in val if x)
        elif val:
            out.add(str(val))
    return out


def _fixture_required_class_set(modset_fixture: dict[str, Any]) -> set[str]:
    """Class names the fixture locks. CSV and nested required_classes must already match."""
    csv = modset_fixture.get("required_classes_csv")
    if isinstance(csv, str) and csv.strip():
        return set(_class_tokens_from_csv(csv))
    return _flatten_required_classes(modset_fixture.get("required_classes") or {})


def _measured_classes_from_observed(
    fixture_rc: Any, observed: set[str]
) -> dict[str, Any]:
    """Project fixture required_classes onto names actually present in evidence."""
    out: dict[str, Any] = {}
    if not isinstance(fixture_rc, dict):
        return out
    for key, val in fixture_rc.items():
        if isinstance(val, list):
            out[key] = [x for x in val if x in observed]
        elif val in observed:
            out[key] = val
    return out


def _load_modset_fixture(fixture_path: Path | None) -> tuple[dict[str, Any] | None, str | None]:
    path = fixture_path or DEFAULT_MODSET_FIXTURE
    if not path.is_file():
        return None, f"modset_fixture_missing:{path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, f"modset_fixture_invalid_json:{exc}"
    if not isinstance(data, dict):
        return None, "modset_fixture_not_object"
    for req_key in ("world", "loaded_addons_csv", "patches_n", "modset_sig"):
        if req_key not in data:
            return None, f"modset_fixture_missing_key:{req_key}"
    flat = _flatten_required_classes(data.get("required_classes") or {})
    csv_raw = data.get("required_classes_csv")
    csv_set = set(_class_tokens_from_csv(csv_raw if isinstance(csv_raw, str) else ""))
    if csv_set != flat:
        return None, (
            "modset_fixture_required_classes_mismatch:"
            f"csv={sorted(csv_set)!r};nested={sorted(flat)!r}"
        )
    if not csv_set:
        return None, "modset_fixture_required_classes_empty"
    return data, None


def _compute_roll5_min(rows: list[dict[str, Any]]) -> float:
    if not rows:
        return 0.0
    vals = [float(r["avg_fps"]) for r in rows]
    if len(vals) < 5:
        return min(vals)
    return min(sum(vals[i : i + 5]) / 5.0 for i in range(len(vals) - 4))


def _check_budget_violation_path(req_num: dict[str, Any]) -> str | None:
    """Return the first A6 guard violated by a perf_budget_check request, or None."""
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


# ---------------------------------------------------------------------------
# Helpers for the Sol-r1 hardening (BLOQ 4, 5, 10, 11): per-category identity counts,
# time-anchored checkpoints, temporal quarters and the isolated N5 stimuli
# ---------------------------------------------------------------------------

CP_ANCHOR_TOL_MS = 2500.0
CP_GAP_MIN_MS = 2500.0
CP_GAP_MAX_MS = 10000.0
ROLE_OF_KIND = {1: (0,), 2: (3,), 3: (3,), 4: (1, 2)}
KIND_COUNT_KEY = {1: "objects_n", 2: "infected_n", 3: "animals_n", 4: "actors_n"}
KIND_ALIVE_KEY = {1: "objects_alive_n", 2: "infected_alive_n", 3: "animals_alive_n", 4: "actors_alive_n"}
TERMINAL_STATES = ("done", "stopped", "failed", "expired")
N6_RETIRED_CENSUS = 0


def _start_is_neg_probe(op: dict[str, Any], step_id: str) -> bool:
    """A `perf_window_start` that is the N1a probe (1 expected row, no warmup, <= 1 s) or has no step."""
    p_num = op["payload"]["num"]
    r_num = op["req"]["num"]
    return bool(
        op["raw"].get("subcase") == "N1a"
        or step_id not in STEP_SPEC
        or (
            int(p_num.get("expected_rows_n", 61)) == 1
            and float(p_num.get("warmup_ms", r_num.get("warmup_ms", 0.0))) == 0
            and float(p_num.get("duration_ms", r_num.get("duration_ms", 0.0))) <= 1000
        )
    )


def _mid_h_ms(op: dict[str, Any]) -> float:
    """Harness-clock instant at which the peer executed the order: midpoint of the core's
    deliver and result events (both written by the bridge, never by the runner)."""
    return (float(op["ack_ms"]) + float(op["read_ms"])) / 2.0


def _interp(points: list[tuple[float, float]], t: float) -> float:
    """Piecewise-linear value at server time `t` of a (tick, value) series sorted by tick."""
    if t <= points[0][0]:
        return points[0][1]
    if t >= points[-1][0]:
        return points[-1][1]
    for (t0, v0), (t1, v1) in zip(points, points[1:]):
        if t0 <= t <= t1:
            return v1 if t1 == t0 else v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return points[-1][1]


def _path_len(pts: list[tuple[float, float, float]], a: float, b: float) -> float:
    """Horizontal path length of an entity between server times `a` and `b`, with the
    positions at the boundaries interpolated from the surrounding checkpoints."""
    xs = [(t, x) for t, x, _ in pts]
    zs = [(t, z) for t, _, z in pts]
    poly = [(_interp(xs, a), _interp(zs, a))]
    poly += [(x, z) for t, x, z in pts if a < t < b]
    poly.append((_interp(xs, b), _interp(zs, b)))
    return sum(math.hypot(q[0] - p[0], q[1] - p[1]) for p, q in zip(poly, poly[1:]))


def _cp_time_violations(cps: list[dict[str, Any]], t0: float, t_end: float, *, technical: bool = False) -> tuple[list[str], bool]:
    """Checkpoints must be ordered in server time, spread every ~5 s and anchored to the
    measured window [t0, t_end] (rows[0].tick_ms .. rows[-1].tick_ms), not just to each other.

    Returns (violations, cadence_missing). Inverted order and checkpoints
    outside the window are proven breaches (fail). A spacing outside the
    guard band is only a loss of cadence accreditation (brief:336, r7
    point 5): the checkpoints no longer accredit motion, so the step is
    missing -- never fail for the gap alone. A recovered delay (one late
    checkpoint, the next on time) is exactly that case.
    In a technically-ended window (r4 point 6: a lost checkpoint followed by
    the brief's abort) the span and the window coverage are completeness,
    hence missing -- never fail."""
    out: list[str] = []
    ticks = [c["tick_ms"] for c in cps]
    for i in range(1, len(ticks)):
        if ticks[i] <= ticks[i - 1]:
            out.append(f"non-increasing checkpoint tick_ms at cp={i}")
    gaps = [b - a for a, b in zip(ticks, ticks[1:])]
    cadence_missing = bool(gaps and any(g < CP_GAP_MIN_MS or g > CP_GAP_MAX_MS for g in gaps))
    if ticks and ticks[-1] - ticks[0] < 50000.0 and not technical:
        out.append(f"checkpoints span only {ticks[-1] - ticks[0]:.0f} ms (< 50000)")
    if ticks:
        outside = [t for t in ticks if t < t0 - CP_ANCHOR_TOL_MS or t > t_end + CP_ANCHOR_TOL_MS]
        if outside:
            out.append(
                f"{len(outside)} checkpoint(s) outside the measured window [{t0:.0f}, {t_end:.0f}] ms "
                f"(first at {outside[0]:.0f}); activity belongs to another window"
            )
        if not technical and (ticks[0] > t0 + CP_ANCHOR_TOL_MS or ticks[-1] < t_end - CP_ANCHOR_TOL_MS):
            out.append(
                f"checkpoints [{ticks[0]:.0f}, {ticks[-1]:.0f}] ms do not cover the measured window [{t0:.0f}, {t_end:.0f}] ms"
            )
    return out, cadence_missing


def _cp_rows_violations(spec: dict[str, int], cp_idx: int, cp: dict[str, Any]) -> list[str]:
    """Per-checkpoint identity and category reconstruction from the raw rows (BLOQ 4)."""
    out: list[str] = []
    rows = cp["rows"]
    num = cp["num"]
    tag = f"cp={cp_idx}"
    if len(rows) != spec["roots_n"]:
        return [f"{tag}: snap row count {len(rows)} != {spec['roots_n']}"]
    for r in rows:
        if any(c not in r or not _is_finite_number(r[c]) for c in SNAP_NCOL):
            return [f"{tag}: snap row missing required columns"]
    for r in rows:
        if int(r["alive_b"]) != 1 or int(r["foreign_content_b"]) != 0:
            return [f"{tag}: entity {r['entity_idx_n']} alive_b={r['alive_b']} foreign={r['foreign_content_b']}"]
    ids = [int(r["entity_idx_n"]) for r in rows]
    if len(set(ids)) != len(ids):
        dup = sorted({i for i in ids if ids.count(i) > 1})
        out.append(f"{tag}: duplicate entity_idx_n {dup[:5]} (identities must be unique per checkpoint)")
    kind_n: dict[int, int] = {}
    for r in rows:
        kind_n[int(r["kind_code_n"])] = kind_n.get(int(r["kind_code_n"]), 0) + 1
    for kind, key in KIND_COUNT_KEY.items():
        if kind_n.get(kind, 0) != spec[key]:
            out.append(f"{tag}: kind {kind} rows={kind_n.get(kind, 0)} != {spec[key]} ({key})")
        header = num.get(KIND_ALIVE_KEY[kind])
        if header != kind_n.get(kind, 0):
            out.append(
                f"{tag}: header {KIND_ALIVE_KEY[kind]}={header} != {kind_n.get(kind, 0)} rows of kind {kind}"
            )
    if set(kind_n) - set(KIND_COUNT_KEY):
        out.append(f"{tag}: unknown kind_code_n {sorted(set(kind_n) - set(KIND_COUNT_KEY))}")
    roam = emote = 0
    # Role by ordinal (brief:84, r6 point 10): the k-th actor (by
    # entity_idx_n order) is roam (1) when k is even, emote (2) when odd,
    # whatever the row itself declares coherently with swapped orders.
    _actor_rows = sorted((r for r in rows if int(r["kind_code_n"]) == 4),
                         key=lambda r: int(r["entity_idx_n"]))
    for _k, _r in enumerate(_actor_rows):
        _exp_role = 1 if _k % 2 == 0 else 2
        if int(_r["role_code_n"]) != _exp_role:
            out.append(f"{tag}: actor ordinal {_k} (entity {_r['entity_idx_n']}) has role_code_n={_r['role_code_n']} != {_exp_role} for its ordinal")
            break
    for r in rows:
        kind, role = int(r["kind_code_n"]), int(r["role_code_n"])
        if kind in ROLE_OF_KIND and role not in ROLE_OF_KIND[kind]:
            out.append(f"{tag}: entity {r['entity_idx_n']} kind {kind} has role_code_n={role}")
            break
        if kind == 4:
            roam += role == 1
            emote += role == 2
    if roam != (spec["actors_n"] + 1) // 2 or emote != spec["actors_n"] // 2:
        out.append(f"{tag}: actor roles ({roam} roam, {emote} emote) != ({(spec['actors_n'] + 1) // 2}, {spec['actors_n'] // 2})")
    wardrobe = sum(int(r["wardrobe_n"]) for r in rows if int(r["kind_code_n"]) == 4)
    if wardrobe != spec["children_n"]:
        out.append(f"{tag}: garments on actor rows {wardrobe} != children_n {spec['children_n']}")
    if any(int(r["wardrobe_n"]) != 0 for r in rows if int(r["kind_code_n"]) != 4):
        out.append(f"{tag}: non-actor rows carry garments")
    census = num.get("census_dynamic_n")
    if census not in (spec["roots_n"], spec["entities_n"]):
        out.append(f"{tag}: census_dynamic_n={census} does not match alive roots/entities ({spec['roots_n']}/{spec['entities_n']})")
    return out


def _cp_geometry_violations(spec: dict[str, int], cp_idx: int, cp: dict[str, Any]) -> list[str]:
    """Geometry of the certified profile, contrasted with the OBSERVED positions of this
    checkpoint (Sol r2 BLOQ 12): spawn regime per kind, group separation, regime limits."""
    out: list[str] = []
    rows = cp["rows"]
    tag = f"cp={cp_idx}"
    # Contractual spawn position is resolved by identity (entity_idx_n), never by
    # row order: within each kind, entities sorted by entity_idx_n take spawn
    # ordinals 0..n-1 in that order, so any row permutation keeps the verdict.
    ordinal_of: dict[int, int] = {}
    _by_kind: dict[int, list[int]] = {}
    for r in rows:
        _by_kind.setdefault(int(r["kind_code_n"]), []).append(int(r["entity_idx_n"]))
    for _k, _ids in _by_kind.items():
        for _ord, _eid in enumerate(sorted(_ids)):
            ordinal_of[_eid] = _ord
    pts_by_kind: dict[int, list[tuple[float, float]]] = {}
    for r in rows:
        kind = int(r["kind_code_n"])
        ordinal = ordinal_of[int(r["entity_idx_n"])]
        x, z = float(r["pos_x_m"]), float(r["pos_z_m"])
        pts_by_kind.setdefault(kind, []).append((x, z))
        if _dist_xz((x, z), (CENTER_POS[0], CENTER_POS[2])) > CLEAR_RADIUS_M + 1e-6:
            out.append(f"{tag}: geometry entity {r['entity_idx_n']} at ({x:.1f}, {z:.1f}) outside the {CLEAR_RADIUS_M:.0f} m clear radius")
            break
        if _dist_xz((x, z), (DIRECTOR_POS[0], DIRECTOR_POS[2])) >= MAX_DIRECTOR_DIST_M:
            out.append(f"{tag}: geometry entity {r['entity_idx_n']} at ({x:.1f}, {z:.1f}) is >= {MAX_DIRECTOR_DIST_M:.0f} m from the director")
            break
        base = None
        if kind == 1:
            base = spawn_pos_object(ordinal)
            if _dist_xz((x, z), (base[0], base[2])) > 0.5:
                out.append(f"{tag}: geometry object {r['entity_idx_n']} is not at its spawn position ({base[0]:.1f}, {base[2]:.1f})")
                break
        elif kind in (2, 3):
            base = spawn_pos_infected(ordinal) if kind == 2 else spawn_pos_animal(ordinal)
            if _dist_xz((x, z), (base[0], base[2])) > CREATURE_SWAY_RADIUS_M + 0.5:
                out.append(f"{tag}: geometry creature {r['entity_idx_n']} is outside its {CREATURE_SWAY_RADIUS_M} m sway regime around ({base[0]:.1f}, {base[2]:.1f})")
                break
        elif kind == 4:
            base = spawn_pos_actor(ordinal)
            if int(r["role_code_n"]) == 1:
                if abs(x - base[0]) > ROAM_SQUARE_RADIUS_M + 0.5 or abs(z - base[2]) > ROAM_SQUARE_RADIUS_M + 0.5:
                    out.append(f"{tag}: geometry roam actor {r['entity_idx_n']} is outside its {ROAM_SQUARE_RADIUS_M} m patrol square around ({base[0]:.1f}, {base[2]:.1f})")
                    break
            elif _dist_xz((x, z), (base[0], base[2])) > 0.5:
                out.append(f"{tag}: geometry emote actor {r['entity_idx_n']} is not at its spawn position ({base[0]:.1f}, {base[2]:.1f})")
                break
    else:
        kinds = sorted(pts_by_kind)
        sep_min = None
        for i, ka in enumerate(kinds):
            for kb in kinds[i + 1:]:
                d = min(_dist_xz(p, q) for p in pts_by_kind[ka] for q in pts_by_kind[kb])
                sep_min = d if sep_min is None else min(sep_min, d)
        if sep_min is not None and sep_min < MIN_GROUP_SEP_M - 1e-9:
            out.append(f"{tag}: geometry group separation {sep_min:.2f} m < {MIN_GROUP_SEP_M} m between groups")
    return out


def _assign_terminals_1to1(
    credits: list[float],
    terminals: list[float],
    bounds: list[tuple[float, float]],
) -> list[int]:
    """Maximo emparejamiento bipartito 1:1 credito<->terminal, por cuarto.

    Cada cuarto q exige ``ceil(credits[q] - 1e-9)`` slots (ninguno si
    ``credits[q] <= 0``); un terminal ``t`` es elegible para q si cae en
    ``[bounds[q][0] - TERMINAL_SLACK_MS, bounds[q][1] + TERMINAL_SLACK_MS]``.
    Un terminal respalda como mucho UN slot de UN cuarto: eso evita que un
    terminal de frontera respalde a la vez dos completions de cuartos
    adyacentes. Kuhn (augmenting paths) da el maximo EXACTO; un voraz por
    cuarto no lo daria. Devuelve ``matched[q]`` = slots del cuarto q
    emparejados (0..slots[q]).
    """
    slots = [math.ceil(float(c) - 1e-9) if float(c) > 0 else 0 for c in credits]
    n_q = len(credits)
    ts = [float(t) for t in terminals]
    slot_owner: list[int] = []
    for q in range(n_q):
        slot_owner.extend([q] * slots[q])
    adj: list[list[int]] = [
        [
            i for i, t in enumerate(ts)
            if bounds[q][0] - TERMINAL_SLACK_MS <= t <= bounds[q][1] + TERMINAL_SLACK_MS
        ]
        for q in slot_owner
    ]
    match_term = [-1] * len(ts)  # terminal index -> slot index

    def _try(s: int, seen: list[bool]) -> bool:
        for ti in adj[s]:
            if seen[ti]:
                continue
            seen[ti] = True
            if match_term[ti] == -1 or _try(match_term[ti], seen):
                match_term[ti] = s
                return True
        return False

    for s in range(len(slot_owner)):
        _try(s, [False] * len(ts))
    matched = [0] * n_q
    for _ti, s in enumerate(match_term):
        if s != -1:
            matched[slot_owner[s]] += 1
    return matched


def _cp_activity_violations(
    step_id: str, spec: dict[str, int], cps: list[dict[str, Any]], t0: float, t_end: float,
    window_rows: list[dict[str, Any]] | None = None,
    terminals: list[float] | None = None,
    roam_series: dict[str, list[tuple[float, float, float]]] | None = None,
) -> tuple[list[str], bool]:
    """Continuity per temporal quarter, reconstructed from raw positions at the real server
    times of the checkpoints (BLOQ 5): the four quarters are [t0 + j*span/4, t0 + (j+1)*span/4].
    Returns (violations, unresolved): an ambiguous emote attribution is unresolved
    (missing, never pass), a proven empty quarter is a violation."""
    out: list[str] = []
    out_creature_missing: list[str] = []
    unresolved = False
    _credit: list[float] = [0.0] * 4
    _snap_legs: dict[int, list[tuple[float, float]]] = {}
    _roam_unres_msg: str | None = None
    span = t_end - t0
    bounds = [(t0 + span * j / 4.0, t0 + span * (j + 1) / 4.0) for j in range(4)]
    series: dict[int, list[tuple[float, dict[str, Any]]]] = {}
    id_sets = []
    for cp in cps:
        id_sets.append({int(r["entity_idx_n"]) for r in cp["rows"]})
        for r in cp["rows"]:
            series.setdefault(int(r["entity_idx_n"]), []).append((cp["tick_ms"], r))
    if any(s != id_sets[0] for s in id_sets):
        return [f"step {step_id}: the set of entity identities changes between checkpoints"], False
    # Creature movement is credited ONLY from observed checkpoint positions
    # (r4 point 7, brief s5/s2.1.2): neither cum_disp_m (an aggregate counter
    # declared by the extension) nor the 1 Hz creatures_min_step_m rows can
    # accredit a sub-step, a quarter or the total. The 1 Hz rows keep only
    # their per-second predicate, judged in the window-rows section above.
    _exp_creatures = spec["infected_n"] + spec["animals_n"]

    roam_seen = emote_seen = creature_seen = 0
    for e_idx, pts in sorted(series.items()):
        kind = int(pts[0][1]["kind_code_n"])
        role = int(pts[0][1]["role_code_n"])
        if any(int(r["kind_code_n"]) != kind or int(r["role_code_n"]) != role for _, r in pts):
            return [f"step {step_id}: entity {e_idx} changes kind/role between checkpoints"], False
        xz = [(t, float(r["pos_x_m"]), float(r["pos_z_m"])) for t, r in pts]
        subs = [math.hypot(b[1] - a[1], b[2] - a[2]) for a, b in zip(xz, xz[1:])]
        if kind == 4 and any(int(r["wardrobe_n"]) != spec["wardrobe_per_actor_n"] for _, r in pts):
            out.append(f"step {step_id}: actor {e_idx} wardrobe_n != {spec['wardrobe_per_actor_n']}")
            break
        if kind == 4 and role == 1:
            roam_seen += 1
            if any(d < ROAM_SUBSTEP_MIN_M for d in subs):
                out.append(
                    f"step {step_id}: roam actor {e_idx} stalled during 5 s sub-step (min={min(subs):.3f} m < {ROAM_SUBSTEP_MIN_M} m)"
                )
                break
            for q, (a, b) in enumerate(bounds, start=1):
                q_dist = _path_len(xz, a, b)
                if q_dist < ROAM_QUARTER_MIN_M:
                    out.append(f"step {step_id}: roam actor {e_idx} Q{q} displacement {q_dist:.2f} m < {ROAM_QUARTER_MIN_M} m")
                    break
            if out:
                break
            total = _path_len(xz, t0, t_end)
            legs = _interp([(t, float(r["wp_legs_n"])) for t, r in pts], t_end) - _interp(
                [(t, float(r["wp_legs_n"])) for t, r in pts], t0
            )
            _snap_legs[e_idx] = [(t, float(r["wp_legs_n"])) for t, r in pts]
            if total < ROAM_TOTAL_MIN_M or legs < ROAM_MIN_WP_LEGS - 1e-9:
                out.append(
                    f"step {step_id}: roam actor {e_idx} 60 s total_dist={total:.2f} m (< {ROAM_TOTAL_MIN_M}) or wp_legs={legs:.1f} (< {ROAM_MIN_WP_LEGS})"
                )
                break
        elif kind == 4 and role == 2:
            emote_seen += 1
            for i, (_, s) in enumerate(pts):
                # A photo inside a between-cycle gap carries no clap
                # (r8 point 6): it fails only with another gesture's
                # callback, never for playing/state alone.
                if int(s["emote_cb_id_n"]) not in (0, EMOTE_CB_CMD_CLAP):
                    out.append(
                        f"step {step_id}: emote actor {e_idx} inactive at cp={i} (playing={s['emote_playing_b']}, cb_id={s['emote_cb_id_n']}, state={s['emote_cb_state_n']})"
                    )
                    break
                if i > 0:
                    prev_t, cur_t = int(pts[i - 1][1]["emote_active_ticks_n"]), int(s["emote_active_ticks_n"])
                    if cur_t - prev_t < 3:
                        out.append(
                            f"step {step_id}: emote actor {e_idx} active_ticks stalled between cp={i - 1} and cp={i} ({prev_t} -> {cur_t})"
                        )
                        break
            if out:
                break
            comp = [(t, float(r["emote_completions_n"])) for t, r in pts]
            # Warmup/post-window completions never count (S1/C1 + Sol3/Claude1): the
            # baseline is the counter at a checkpoint at or before t0; counters are
            # monotonic; each increment between two checkpoints is attributed to ONE
            # box only if the whole interval lies in that box. The boxes are
            # [before t0] + Q1..Q4 + [after t_end]: any interval touching two boxes
            # (even by 1 ms) is ambiguous (missing, never pass), so no overlap
            # attribution can fabricate a fulfilled quarter from outside the window.
            if any(comp[i][1] < comp[i - 1][1] for i in range(1, len(comp))):
                out.append(f"step {step_id}: emote actor {e_idx} emote_completions_n is not monotonic (cumulative counter decreased)")
                break
            _base = [p for p in comp if p[0] <= t0 + 1e-9]
            # The brief (s3.2:122) fixes cp=0..12 every ~5 s OF the window; it
            # does not require a checkpoint at or before t0. A runner that
            # starts checkpoints on seeing the first row (cp0 a few hundred ms
            # after t0) is therefore honest: the counter at cp0 is the baseline
            # and every later interval is attributed exactly as before. Only
            # the unattributed head [t0, cp0] stays ambiguous -- it can rescue
            # a quarter it overlaps, never fabricate one (completions there
            # are simply not counted, and the counter is monotonic).
            _head_unattributed = False
            if _base:
                _start_t = _base[-1][0]
            else:
                _start_t = comp[0][0]
                _head_unattributed = _start_t > t0 + 1e-9
            _boxes = [(float("-inf"), t0)] + list(bounds) + [(t_end, float("inf"))]
            _attributed = [0.0] * 4
            _ambiguous = [False] * 6
            _prev_t, _prev_v = next(p for p in comp if p[0] == _start_t)
            for _t, _v in comp:
                if _t <= _start_t:
                    continue
                _delta = _v - _prev_v
                if _delta > 0:
                    _overlaps = [max(0.0, min(_t, _qb) - max(_prev_t, _qa)) for _qa, _qb in _boxes]
                    _big = [i for i, _o in enumerate(_overlaps) if _o > 1e-9]
                    if len(_big) == 1 and 1 <= _big[0] <= 4:
                        _attributed[_big[0] - 1] += _delta
                    elif len(_big) == 1:
                        pass  # wholly before t0 or after t_end: never counts
                    else:
                        for _i in _big:
                            _ambiguous[_i] = True
                _prev_t, _prev_v = _t, _v
            for _q in range(4):
                _credit[_q] += _attributed[_q]
            _q_fail = False
            for _q in range(4):
                if _attributed[_q] >= EMOTE_QUARTER_MIN_COMPLETIONS - 1e-9:
                    continue
                if _ambiguous[_q + 1] or _ambiguous[0] or _ambiguous[5] or (_q == 0 and _head_unattributed):
                    unresolved = True
                else:
                    out.append(f"step {step_id}: emote actor {e_idx} Q{_q + 1} completions={_attributed[_q]:.1f} < {EMOTE_QUARTER_MIN_COMPLETIONS} (proven from checkpoints)")
                    _q_fail = True
                break
            if _q_fail:
                break
            if unresolved:
                continue
            _tot = sum(_attributed)
            if _tot < EMOTE_TOTAL_MIN_COMPLETIONS - 1e-9:
                if any(_ambiguous) or _head_unattributed:
                    unresolved = True
                    continue
                out.append(f"step {step_id}: emote actor {e_idx} total completions={_tot:.1f} < {EMOTE_TOTAL_MIN_COMPLETIONS} (proven from checkpoints, warmup excluded)")
                break
        elif kind in (2, 3):
            creature_seen += 1
            if any(int(r["ai_agent_b"]) != 1 for _, r in pts):
                out.append(f"step {step_id}: creature {e_idx} ai_agent_b != 1")
                break
            # Movement from the observed positions only (r4 point 7): the
            # path between checkpoints, interpolated at the quarter bounds.
            # A creature fixed at every checkpoint therefore fails, however
            # large cum_disp_m or the declared 1 Hz steps claim to be. A sway
            # whose period is commensurable with the 5 s cadence aliases to
            # the same verdict: it is indistinguishable from a frozen
            # creature on this evidence, so it cannot be credited either.
            def _creature_move(a: float, b: float) -> float:
                return _path_len(xz, a, b)

            # Cadence and aliasing (r5 point 5, correction of the brief
            # amendment): snapshot gaps must be 4000..6000 ms, else creature
            # motion is missing, never pass/fail. A creature still in all
            # 13 snapshots (+-1 cm) fails; a short quarter/total with
            # changing positions is creature_motion_unresolved_by_snapshots
            # (missing), never fail.
            _gaps = [b[0] - a[0] for a, b in zip(xz, xz[1:])]
            _cadence_ok = not any(g < 4000.0 - 1e-9 or g > 6000.0 + 1e-9 for g in _gaps)
            _still = all(math.hypot(x - xz[0][1], z - xz[0][2]) <= 0.01 for _t, x, z in xz)
            if not _cadence_ok:
                # Cadence is checked unconditionally, before any motion
                # is credited (r6 point 3): out-of-cadence snapshots can
                # neither prove stillness nor accredit movement, moving
                # positions included: missing, never pass/fail.
                unresolved = True
                out_creature_missing.append(
                    f"step {step_id}: creature {e_idx} creature_motion_unresolved_by_snapshots: snapshot cadence gap outside [4000, 6000] ms")
                continue
            if _still:
                out.append(f"step {step_id}: creature {e_idx} Q1 displacement 0.000 m < {CREATURES_QUARTER_MIN_M} m (still in all {len(xz)} snapshots, creature_motion frozen)")
                break
            _short = False
            for q, (a, b) in enumerate(bounds, start=1):
                if _creature_move(a, b) < CREATURES_QUARTER_MIN_M:
                    _short = True
                    break
            if not _short and _creature_move(t0, t_end) < CREATURES_TOTAL_MIN_M:
                _short = True
            if _short:
                unresolved = True
                out_creature_missing.append(
                    f"step {step_id}: creature {e_idx} creature_motion_unresolved_by_snapshots: quarter/total below threshold with changing positions")
                continue
    if not out:
        exp = ((spec["actors_n"] + 1) // 2, spec["actors_n"] // 2, spec["infected_n"] + spec["animals_n"])
        if (roam_seen, emote_seen, creature_seen) != exp:
            out.append(f"step {step_id}: role counts in snap ({roam_seen} roam, {emote_seen} emote, {creature_seen} creatures) != expected {exp}")
    if not out:
        if any(_c > 0 for _c in _credit):
            if terminals is None:
                out.append(f"step {step_id}: emote completions credited without OnFinish terminal evidence (no job_read terminals)")
            else:
                _matched = _assign_terminals_1to1(_credit, terminals, bounds)
                for _q in range(4):
                    if _credit[_q] > 0 and _matched[_q] + 1e-9 < _credit[_q]:
                        out.append(f"step {step_id}: Q{_q + 1} emote completions credited={_credit[_q]:.1f} > real OnFinish terminals={_matched[_q]} assignable 1:1 (completion without engine terminal)")
        if _snap_legs:
            _roam_viol, _roam_msg = _roam_series_check(
                step_id, roam_series or {}, [cp["tick_ms"] for cp in cps], _snap_legs
            )
            out.extend(_roam_viol)
            if _roam_msg and not _roam_viol:
                _roam_unres_msg = _roam_msg
    if unresolved and out_creature_missing:
        # The label must name the real cause (r7 point 7): a cadence loss
        # is not an emote-attribution ambiguity.
        return out, out_creature_missing[0]
    if _roam_unres_msg and not out:
        # Cruce ROAM no concluyente con la evidencia disponible: la tolerancia
        # por actor tapa el delta, asi que no se puede descartar wp_legs
        # duplicados. Es missing (nunca pass), pero una violacion roja manda.
        return out, _roam_unres_msg
    return out, unresolved


def _budget_guard_excess(req_num: dict[str, Any]) -> dict[str, int]:
    """For every A6 guard, how far the candidate is over its limit (<= 0 means within it)."""
    g = lambda k: int(req_num.get(k, 0))  # noqa: E731
    roots = g("cand_objects_n") + g("cand_infected_n") + g("cand_animals_n") + g("cand_actors_n")
    children = g("cand_wardrobe_total_n") + g("cand_extra_children_n")
    return {
        "budget_exceeded:objects": g("cand_objects_n") - g("max_objects_n"),
        "budget_exceeded:infected": g("cand_infected_n") - g("max_infected_n"),
        "budget_exceeded:animals": g("cand_animals_n") - g("max_animals_n"),
        "budget_exceeded:actors": g("cand_actors_n") - g("max_actors_n"),
        "budget_exceeded:wardrobe_per_actor": g("cand_wardrobe_max_per_actor_n") - g("max_wardrobe_per_actor_n"),
        "budget_exceeded:children_total": children - g("max_children_n"),
        "budget_exceeded:combined_roots": roots - g("max_combined_roots_n"),
        "budget_exceeded:combined_entities": roots + children - g("max_combined_entities_n"),
    }


N5_MAX_KEYS = (
    "max_objects_n",
    "max_infected_n",
    "max_animals_n",
    "max_actors_n",
    "max_wardrobe_per_actor_n",
    "max_children_n",
    "max_combined_roots_n",
    "max_combined_entities_n",
)


def n5_stimulus_matches(reason: str, req_num: dict[str, Any], cap: dict[str, int]) -> str | None:
    """Does `req_num` isolate exactly the guard `reason` against the certified cap `cap` (a STEP_SPEC
    entry), by exactly one unit? Returns None when it does, else why not (BLOQ 10)."""
    cap_max = {
        "max_objects_n": cap["objects_n"],
        "max_infected_n": cap["infected_n"],
        "max_animals_n": cap["animals_n"],
        "max_actors_n": cap["actors_n"],
        "max_wardrobe_per_actor_n": cap["wardrobe_per_actor_n"],
        "max_children_n": cap["children_n"],
        "max_combined_roots_n": cap["roots_n"],
        "max_combined_entities_n": cap["entities_n"],
    }
    expect = dict(cap_max)
    if reason == "budget_exceeded:combined_roots":
        expect["max_combined_roots_n"] = cap["roots_n"] - 1
    if reason == "budget_exceeded:combined_entities":
        expect["max_combined_entities_n"] = cap["entities_n"] - 1
    for k in N5_MAX_KEYS:
        if k not in req_num or int(req_num[k]) != expect[k]:
            return f"{k}={req_num.get(k)} != {expect[k]} (cap of the certified step)"
    # The candidate itself must be the exact brief Â§6 stimulus: only its category is
    # non-zero (or, for the combined guards, exactly the candidate at cap).
    zero_cand = {
        "cand_objects_n": 0, "cand_infected_n": 0, "cand_animals_n": 0, "cand_actors_n": 0,
        "cand_wardrobe_total_n": 0, "cand_wardrobe_max_per_actor_n": 0, "cand_extra_children_n": 0,
    }
    full_cand = {
        "cand_objects_n": cap["objects_n"], "cand_infected_n": cap["infected_n"],
        "cand_animals_n": cap["animals_n"], "cand_actors_n": cap["actors_n"],
        "cand_wardrobe_total_n": cap["children_n"],
        "cand_wardrobe_max_per_actor_n": cap["wardrobe_per_actor_n"], "cand_extra_children_n": 0,
    }
    expect_cand = dict(zero_cand)
    if reason == "budget_exceeded:objects":
        expect_cand["cand_objects_n"] = cap["objects_n"] + 1
    elif reason == "budget_exceeded:infected":
        expect_cand["cand_infected_n"] = cap["infected_n"] + 1
    elif reason == "budget_exceeded:animals":
        expect_cand["cand_animals_n"] = cap["animals_n"] + 1
    elif reason == "budget_exceeded:actors":
        expect_cand["cand_actors_n"] = cap["actors_n"] + 1
    elif reason == "budget_exceeded:wardrobe_per_actor":
        expect_cand.update(cand_actors_n=1, cand_wardrobe_total_n=cap["wardrobe_per_actor_n"] + 1,
                           cand_wardrobe_max_per_actor_n=cap["wardrobe_per_actor_n"] + 1)
    elif reason == "budget_exceeded:children_total":
        expect_cand["cand_extra_children_n"] = cap["children_n"] + 1
    elif reason in ("budget_exceeded:combined_roots", "budget_exceeded:combined_entities"):
        expect_cand = dict(full_cand)
    for k, v in expect_cand.items():
        if int(req_num.get(k, -1)) != v:
            return f"candidate {k}={req_num.get(k)} != {v} (exact N5 stimulus for {reason})"
    excess = _budget_guard_excess(req_num)
    over = sorted(r for r, v in excess.items() if v > 0)
    if over != [reason]:
        return f"stimulus violates {over or 'no guard'} instead of only {reason}"
    if excess[reason] != 1:
        return f"stimulus exceeds {reason} by {excess[reason]} (must be exactly +1)"
    if reason == "budget_exceeded:wardrobe_per_actor":
        if int(req_num.get("cand_actors_n", 0)) < 1:
            return "wardrobe_per_actor stimulus needs at least 1 actor"
    return None


# ---------------------------------------------------------------------------
# Main Evaluator Entry Point
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Variante B de PRF-02 (Auditor 30-nov, DEC-dsbx-sperf-prf02-asintota): la regla de deficit del gesto sigue
# estricta FUERA de las ventanas de ciclo; dentro de una ventana de ciclo (finish_timeout -> BeginCancel -> limpieza ->
# reinicio) se admiten como maximo CYCLE_MAX_ROWS filas deficitarias a 1 Hz y CYCLE_MAX_SPAN_MS entre la primera y la
# ultima. Las marcas del ciclo (cancel_req_tick_ms) salen de las filas de evento del job de gesto, leidas de la pagina
# del job en el bridge (nunca inferidas de las filas de ventana).
# ---------------------------------------------------------------------------
CYCLE_ZONE_MS = 2600.0
CYCLE_MAX_ROWS = 2
CYCLE_MAX_SPAN_MS = 2600.0

# ---------------------------------------------------------------------------
# Cruces terminal/ROAM de variante B (Auditor 30-nov 10:45: completions sin
# OnFinish (ALTO Sol)):
# 1) Cada completion de gesto acreditada por cuarto se cruza con un terminal
#    real OnFinish de las filas de evento del job de gesto: row_kind=='event',
#    on_finish_called_b==1, end_tick_ms>0, observed_end_cause en
#    EMOTE_TERMINAL_CAUSES y cb_inst_id == max_cb_inst_at_req_n + 1 (la
#    instancia propia del request; un cambio de instancia nunca es terminal).
#    Por cuarto, completions acreditadas <= terminales en el cuarto
#    +/- TERMINAL_SLACK_MS.
# 2) wp_legs_n se cruza con dest_reached_n de las filas del job ROAM solo en
#    el solape entre checkpoints y filas de job (las filas capturadas cubren
#    ~60 s iniciales y la ventana termina despues de la ultima fila): la
#    delta de snapshot no puede superar la delta interpolada del job mas
#    ROAM_SNAP_JOB_TOL_LEGS por actor roam.
# 3) Tope fisico por fila del job ROAM: dest_reached_n <=
#    path_len_m / ROAM_LEG_MIN_PATH_M + ROAM_LEG_ROW_SLACK (observado en #13:
#    path_len_m/dest_reached_n ~ 5.9-7.1 m por tramo; anillo 0.35R..0.75R con
#    R=6 m y llegada <1.5 m). No se usa el path de checkpoints para topes
#    (a 5 s subestima ~4x).
# ---------------------------------------------------------------------------
TERMINAL_SLACK_MS = 1000.0
EMOTE_TERMINAL_CAUSES = ("cb_canceled", "cb_normal")
ROAM_LEG_MIN_PATH_M = 3.5
ROAM_LEG_ROW_SLACK = 1.0
ROAM_SNAP_JOB_TOL_LEGS = 3.0
ROAM_OVERLAP_MIN_MS = 15000.0


def _emote_terminal_ticks(ops: list[dict[str, Any]]) -> list[float]:
    """end_tick_ms de cada terminal real OnFinish del job de gesto, deduplicados
    por (resource, req_seq_n, end_tick_ms) y ordenados."""
    seen: set[tuple[str, float, float]] = set()
    ticks: list[float] = []
    for _op in ops or []:
        if not isinstance(_op, dict) or _op.get("verb") != "job_read" or _op.get("status") != "done":
            continue
        _p = _op.get("payload")
        if not isinstance(_p, dict):
            continue
        _resource = str((_p.get("str") or {}).get("resource", ""))
        if not _resource.startswith("actor:"):
            continue
        for _row in _p.get("rows") or []:
            if not isinstance(_row, dict) or _row.get("row_kind") != "event":
                continue
            _num_keys = ("on_finish_called_b", "end_tick_ms", "req_seq_n", "req_tick_ms",
                         "start_tick_ms", "cb_inst_id", "max_cb_inst_at_req_n")
            if not all(_is_finite_number(_row.get(_k)) for _k in _num_keys):
                continue
            if int(float(_row["on_finish_called_b"])) != 1:
                continue
            _end = float(_row["end_tick_ms"])
            if _end <= 0.0:
                continue
            if _row.get("observed_end_cause") not in EMOTE_TERMINAL_CAUSES:
                continue
            if float(_row["cb_inst_id"]) != float(_row["max_cb_inst_at_req_n"]) + 1.0:
                continue
            _req, _start = float(_row["req_tick_ms"]), float(_row["start_tick_ms"])
            if not (_req > 0.0 and _start >= 0.0):
                continue
            if _start > 0.0 and _end < _start:
                continue
            _key = (_resource, float(_row["req_seq_n"]), _end)
            if _key in seen:
                continue
            seen.add(_key)
            ticks.append(_end)
    return sorted(ticks)


def _roam_dest_series(ops: list[dict[str, Any]]) -> dict[str, list[tuple[float, float, float]]]:
    """Por job ROAM (job id), serie ordenada (tick_ms, dest_reached_n, path_len_m)
    sin duplicados de tick, de job_read done con resource actor:* y filas que
    traen dest_reached_n y no traen on_finish_called_b."""
    by_job: dict[str, dict[float, tuple[float, float, float]]] = {}
    for _op in ops or []:
        if not isinstance(_op, dict) or _op.get("verb") != "job_read" or _op.get("status") != "done":
            continue
        _p = _op.get("payload")
        if not isinstance(_p, dict):
            continue
        if not str((_p.get("str") or {}).get("resource", "")).startswith("actor:"):
            continue
        _job = (_p.get("str") or {}).get("job")
        if not isinstance(_job, str) or not _job:
            continue
        for _row in _p.get("rows") or []:
            if not isinstance(_row, dict) or "on_finish_called_b" in _row:
                continue
            if not all(_is_finite_number(_row.get(_k)) for _k in ("tick_ms", "dest_reached_n", "path_len_m")):
                continue
            _t = float(_row["tick_ms"])
            by_job.setdefault(_job, {}).setdefault(_t, (_t, float(_row["dest_reached_n"]), float(_row["path_len_m"])))
    return {job: [pts[t] for t in sorted(pts)] for job, pts in by_job.items() if pts}


def _roam_dest_upper_bound(points: list[tuple[float, float, float]], t0: float, t_end: float) -> float:
    """Cota superior escalonada de dest_reached entre t0 y t_end: valor de la
    primera fila >= t_end menos el de la ultima fila <= t0 (0 si no hay baseline)."""
    if not points:
        return 0.0
    _pts = sorted(points)
    _base = 0.0
    for _t, _d, _p in _pts:
        if _t <= t0:
            _base = _d
        else:
            break
    _end = _pts[-1][1]
    for _t, _d, _p in _pts:
        if _t >= t_end:
            _end = _d
            break
    return max(0.0, _end - _base)


def _roam_series_check(
    step_id: str,
    series: dict[str, list[tuple[float, float, float]]],
    cps_ticks: list[float],
    snap_legs_by_entity: dict[int, list[tuple[float, float]]],
) -> tuple[list[str], str | None]:
    """Cruce puro snapshot <-> filas ROAM (R1 tope fisico por fila, R2 delta en solape).

    El segundo elemento es el mensaje de cruce NO CONCLUYENTE (unresolved, nunca
    pass) o ``None``. Si la tolerancia ``ROAM_SNAP_JOB_TOL_LEGS * n_ent`` tapa el
    delta del job (``>= dj``), el cruce no puede descartar wp_legs duplicados:
    resolverlo como pass seria dar por bueno lo que la evidencia no prueba. Las
    violaciones rojas (R1/R2) tienen prioridad sobre el no concluyente.
    """
    out: list[str] = []
    if not cps_ticks:
        if snap_legs_by_entity:
            out.append(f"step {step_id}: wp_legs credited without ROAM job rows")
        return out, None
    cp_first, cp_last = float(cps_ticks[0]), float(cps_ticks[-1])
    overlapped: dict[str, list[tuple[float, float, float]]] = {}
    for job, pts in (series or {}).items():
        if pts and float(pts[0][0]) <= cp_last and float(pts[-1][0]) >= cp_first:
            overlapped[job] = sorted(pts)
    for job, pts in sorted(overlapped.items()):
        for _t, _d, _p in pts:
            _cap = float(_p) / ROAM_LEG_MIN_PATH_M
            if float(_d) > _cap + ROAM_LEG_ROW_SLACK + 1e-9:
                out.append(
                    f"step {step_id}: ROAM job {job}: dest_reached_n={float(_d):g} exceeds "
                    f"path_len_m/{ROAM_LEG_MIN_PATH_M}={_cap:.2f} (once per destination cap)"
                )
    if not overlapped:
        out.append(f"step {step_id}: wp_legs credited without ROAM job rows")
        return out, None
    ta = max(cp_first, max(float(pts[0][0]) for pts in overlapped.values()))
    tb = min(cp_last, min(float(pts[-1][0]) for pts in overlapped.values()))
    if tb - ta < ROAM_OVERLAP_MIN_MS:
        out.append(f"step {step_id}: no overlap between ROAM job rows and snapshot checkpoints (cannot cross-check wp_legs)")
        return out, None
    dj = 0.0
    for pts in overlapped.values():
        _dp = [(float(t), float(d)) for t, d, _p in pts]
        dj += _interp(_dp, tb) - _interp(_dp, ta)
    ds = 0.0
    for _e, _s in (snap_legs_by_entity or {}).items():
        if _s:
            _sp = sorted((float(t), float(v)) for t, v in _s)
            ds += _interp(_sp, tb) - _interp(_sp, ta)
    n_ent = len(snap_legs_by_entity or {})
    if ds > dj + ROAM_SNAP_JOB_TOL_LEGS * n_ent + 1e-9:
        out.append(f"step {step_id}: wp_legs delta {ds:.1f} > dest_reached from ROAM job rows {dj:.1f} (duplicated legs)")
        return out, None
    if not out and ROAM_SNAP_JOB_TOL_LEGS * n_ent >= dj - 1e-9:
        return out, (
            f"step {step_id}: ROAM cross-check inconclusive: tolerance "
            f"{ROAM_SNAP_JOB_TOL_LEGS * n_ent:g} >= job delta {dj:.1f} legs "
            f"(cannot rule out duplicated wp_legs)"
        )
    return out, None


def _roam_series_violations(
    step_id: str,
    series: dict[str, list[tuple[float, float, float]]],
    cps_ticks: list[float],
    snap_legs_by_entity: dict[int, list[tuple[float, float]]],
) -> list[str]:
    """Wrapper de compatibilidad: solo las violaciones de ``_roam_series_check``."""
    return _roam_series_check(step_id, series, cps_ticks, snap_legs_by_entity)[0]


def _emote_cycle_marks(ops: list[dict[str, Any]]) -> list[float]:
    """cancel_req_tick_ms (>0) de todas las filas de job de gesto vistas en job_read del bridge, sin duplicados."""
    marks: set[float] = set()
    for _op in ops:
        if _op.get("verb") != "job_read" or _op.get("status") != "done":
            continue
        _p = _op.get("payload")
        if not isinstance(_p, dict):
            continue
        # Solo trabajos de gesto (recurso actor:*) y filas con la cadena completa req <= start <= cancel (Sol H3):
        # una marca suelta en otro job_read, o sin req/start de la sonda, no excusa nada.
        if not str((_p.get("str") or {}).get("resource", "")).startswith("actor:"):
            continue
        _end = (_p.get("num") or {}).get("end_tick_ms")
        if _end is not None and not (_is_finite_number(_end) and float(_end) >= 0.0):
            continue
        for _row in _p.get("rows") or []:
            if not isinstance(_row, dict):
                continue
            _c, _rq, _st = _row.get("cancel_req_tick_ms"), _row.get("req_tick_ms"), _row.get("start_tick_ms")
            if not all(_is_finite_number(_v) for _v in (_c, _rq, _st)):
                continue
            if not (0.0 < float(_rq) <= float(_c) and 0.0 <= float(_st) <= float(_c)):
                continue  # req>0 y anterior al cancel; start puede ser 0 (gesto que nunca arranco) o anterior al cancel
            if _is_finite_number(_end) and float(_end) > 0.0 and float(_end) < float(_c):
                continue
            if not (_is_finite_number(_end) and float(_end) >= float(_c)):
                continue  # el trabajo no esta terminado en esta lectura: la marca se acepta solo con end >= cancel
            marks.add(float(_c))
    return sorted(marks)


def _excused_cycle_rows(deficit_rows: list[tuple[float, int, Any]], marks: list[float]) -> dict[int, int]:
    """Unidades de deficit excusadas por fila (indice en deficit_rows -> unidades).

    Una ventana de ciclo es [m, m + CYCLE_ZONE_MS] por marca m. Una marca es VALIDA si sus filas deficitarias son
    <= CYCLE_MAX_ROWS y su extension (ultima-primera tick_ms) <= CYCLE_MAX_SPAN_MS; una marca valida excusa UNA unidad
    de deficit en cada una de sus filas (un actor de gesto por ciclo), asi que con 2 actores hacen falta 2 marcas para
    excusar el hueco de los dos. Una marca invalida no excusa nada."""
    out: dict[int, int] = {}
    for _m in marks:
        _idx = [i for i, (t, d, _r) in enumerate(deficit_rows) if d > 0 and _m <= t <= _m + CYCLE_ZONE_MS]
        if not _idx:
            continue
        _ts = [deficit_rows[i][0] for i in _idx]
        if len(_idx) <= CYCLE_MAX_ROWS and (max(_ts) - min(_ts)) <= CYCLE_MAX_SPAN_MS:
            for i in _idx:
                out[i] = out.get(i, 0) + 1
    return out


def evaluate(
    part_dir: Path | str,
    *,
    repo_root: Path | str | None = None,
    modset_fixture_path: Path | str | None = None,
) -> dict[str, Any]:
    """Evaluate ``part_dir / "samples"`` for spike S-perf and return a verdict dict."""
    part_path = Path(part_dir)
    samples_dir = part_path / "samples"
    checks: dict[str, str] = {cid: "missing" for cid in CHECK_IDS}
    reasons: list[str] = []
    metrics: dict[str, Any] = {}

    fixture_path = Path(modset_fixture_path) if modset_fixture_path else DEFAULT_MODSET_FIXTURE
    modset_fixture, fixture_err = _load_modset_fixture(fixture_path)
    if fixture_err is not None or modset_fixture is None:
        reasons.append(fixture_err or "modset_fixture_unavailable")
        return gate_core.make_verdict(
            SPIKE_ID,
            INCONCLUSO,
            checks=_checks_out(checks, reasons),
            metrics=metrics,
            reasons=reasons,
        )

    canonical_world = str(modset_fixture["world"])
    canonical_addons_csv = str(modset_fixture["loaded_addons_csv"])
    canonical_patches_n = int(modset_fixture["patches_n"])
    canonical_modset_sig = str(modset_fixture["modset_sig"])
    canonical_classes = _fixture_required_class_set(modset_fixture)

    # Technical failure report (S-perf brief Â§4.2 N12, Arbitraje N2 & N4)
    tech_path = samples_dir / "technical.json"
    technical_data: dict[str, Any] | None = None
    if tech_path.is_file():
        try:
            raw_tech = json.loads(tech_path.read_text(encoding="utf-8"))
            if isinstance(raw_tech, dict):
                technical_data = raw_tech
        except Exception as exc:
            reasons.append(f"PRF-01: malformed technical.json ({exc})")
            checks["PRF-01"] = "fail"

    bridge_path = samples_dir / "bridge.jsonl"
    if not bridge_path.is_file():
        if technical_data is not None:
            reasons.append(f"technical:{technical_data.get('reason', 'blocker')}")
        else:
            reasons.append("samples/bridge.jsonl missing")
        return gate_core.make_verdict(
            SPIKE_ID,
            INCONCLUSO,
            checks=_checks_out(checks, reasons),
            metrics=metrics,
            reasons=reasons,
        )

    try:
        raw_records = f03_common.read_jsonl(bridge_path)
    except Exception as exc:
        checks["PRF-01"] = "fail"
        reasons.append(f"PRF-01: invalid bridge.jsonl JSONL ({exc})")
        return gate_core.make_verdict(
            SPIKE_ID,
            FALLA,
            checks=_checks_out(checks, reasons),
            metrics=metrics,
            reasons=reasons,
        )

    if not raw_records:
        if technical_data is not None:
            reasons.append(f"technical:{technical_data.get('reason', 'empty_bridge')}")
        else:
            reasons.append("samples/bridge.jsonl is empty")
        return gate_core.make_verdict(
            SPIKE_ID,
            INCONCLUSO,
            checks=_checks_out(checks, reasons),
            metrics=metrics,
            reasons=reasons,
        )

    # Parse and anti-fabrication check on every bridge record (E9)
    raw_records, merge_violations = _merge_core_events(raw_records)
    seen_op_ids: set[str] = set()
    ops: list[dict[str, Any]] = []
    prf01_violations: list[str] = []
    prf02_violations: list[str] = []
    prf03_violations: list[str] = []
    prf04_violations: list[str] = []
    prf05_violations: list[str] = []
    prf06_violations: list[str] = []
    transport_failures: list[str] = []
    transport_failed_verbs: set[str] = set()

    prf01_violations.extend(merge_violations)
    prev_server_issued_ms: float | None = None

    for idx, rec in enumerate(raw_records):
        if not isinstance(rec, dict):
            prf01_violations.append(f"record[{idx}] is not a JSON object")
            continue
        op_id = rec.get("op_id")
        if not isinstance(op_id, str) or not op_id.strip():
            prf01_violations.append(f"record[{idx}] missing valid op_id")
            continue
        if op_id in seen_op_ids:
            prf01_violations.append(f"duplicate op_id {op_id!r}")
            continue
        seen_op_ids.add(op_id)

        verb = rec.get("verb")
        if not isinstance(verb, str) or not verb:
            prf01_violations.append(f"op {op_id}: missing verb")
            continue
        is_act_verb = verb.startswith("act_")
        if verb not in PERF_VERBS and verb not in COMMON_VERBS and not is_act_verb:
            prf01_violations.append(f"op {op_id}: unknown verb {verb!r}")
            continue

        peer = str(rec.get("peer") or rec.get("target_inst") or "server")
        if peer not in ("server", "client"):
            prf01_violations.append(f"op {op_id}: invalid peer {peer!r}")
            continue

        issued_ms = rec.get("issued_ms")
        ack_ms = rec.get("ack_ms")
        read_ms = rec.get("read_ms")
        if (
            not _is_finite_number(issued_ms)
            or not _is_finite_number(ack_ms)
            or not _is_finite_number(read_ms)
        ):
            prf01_violations.append(f"op {op_id}: missing or non-finite timestamps")
            continue
        issued_f = float(issued_ms)
        ack_f = float(ack_ms)
        read_f = float(read_ms)
        if ack_f < issued_f or read_f < ack_f:
            prf01_violations.append(
                f"op {op_id}: non-monotonic timestamps (issued={issued_f}, ack={ack_f}, read={read_f})"
            )
            continue
        if peer == "server" and prev_server_issued_ms is not None and issued_f < prev_server_issued_ms:
            prf01_violations.append(
                f"op {op_id}: decreasing server issued_ms ({issued_f} < {prev_server_issued_ms})"
            )
        if peer == "server":
            prev_server_issued_ms = issued_f

        req_payload, req_err = _extract_request_payload(rec)
        if req_err is not None:
            prf01_violations.append(f"op {op_id}: invalid request payload ({req_err})")
            continue

        res_env, res_err = _extract_result_envelope(rec)
        if res_err is not None or res_env is None:
            prf01_violations.append(f"op {op_id}: invalid result envelope ({res_err})")
            continue

        if res_env["status"] in ("timeout", "lost"):
            transport_failures.append(f"op {op_id} ({verb}): {res_env['status']}")
            transport_failed_verbs.add(verb)
            continue

        ops.append(
            {
                "idx": idx,
                "op_id": op_id,
                "verb": verb,
                "peer": peer,
                "issued_ms": issued_f,
                "ack_ms": ack_f,
                "read_ms": read_f,
                "req": req_payload,
                "core_frame_recv": rec.get("frame_recv"),
                "core_frame_done": rec.get("frame_done"),
                "core_recv_ms": rec.get("recv_ms"),
                "core_done_ms": rec.get("done_ms"),
                "status": res_env["status"],
                "reason": res_env["reason"],
                "ack_status": res_env["ack_status"],
                "payload": res_env["payload"],
                "raw": rec,
            }
        )

    # -----------------------------------------------------------------------
    # PRF-01: server_preflight_and_modset_lock
    # -----------------------------------------------------------------------
    preflight_done_ops: list[dict[str, Any]] = []
    preflight_rejected_ops: list[dict[str, Any]] = []
    # Build without the S3 adapter addon (r5 point 8, brief:313): missing
    # DayZSandbox_QA_Expansion is actor_driver_unavailable, not a PRF-01 fail.
    _s3_addon_missing = False
    # Without the adapter the comparison target is the canonical list
    # minus DayZSandbox_QA_Expansion: same order, patches_n - 1 and its
    # own modset_sig (r6 point 9). Only a build matching THAT exactly is
    # actor_driver_unavailable; any other difference stays a PRF-01 fail.
    _no_adapter_addons = [t.strip() for t in canonical_addons_csv.split(",")
                          if t.strip() and t.strip() != "DayZSandbox_QA_Expansion"]
    _no_adapter_csv = ",".join(_no_adapter_addons)
    _no_adapter_patches = canonical_patches_n - 1
    _no_adapter_sig = f"world={canonical_world};addons_n={len(_no_adapter_addons)};patches_n={_no_adapter_patches}"
    if "DayZSandbox_QA_Expansion" in canonical_addons_csv:
        for _op in ops:
            if _op["verb"] == "perf_preflight" and _op["status"] == "done":
                _csv = _op["payload"]["str"].get("loaded_addons_csv") or ""
                _sig = _op["payload"]["str"].get("modset_sig") or ""
                _pn = _op["payload"]["num"].get("cfg_patches_total_n")
                if _csv == _no_adapter_csv and _sig == _no_adapter_sig \
                        and _pn is not None and int(_pn) == _no_adapter_patches:
                    _s3_addon_missing = True
        if not _s3_addon_missing:
            # Coherent reduced profile without a done preflight (r7 point
            # 4): a preflight rejected/modset_mismatch (a rejection carries
            # no payload, so it cannot show the peer's profile) followed
            # only by done perf_* results carrying the reduced sig shows
            # the same reduced profile. The rejection asked the canonical
            # sig; the peer answered with its real, reduced one.
            _rej_pf = [o for o in ops if o["verb"] == "perf_preflight" and o["status"] == "rejected"
                       and o["reason"] == "modset_mismatch"
                       and o["req"]["str"].get("expected_modset_sig") in (None, canonical_modset_sig)]
            _done_sigs = [o["payload"]["str"].get("modset_sig") for o in ops
                          if o["peer"] == "server" and o["verb"] in PERF_VERBS and o["status"] == "done"
                          and o["payload"]["str"].get("modset_sig")]
            if _rej_pf and _done_sigs and all(s == _no_adapter_sig for s in _done_sigs):
                _s3_addon_missing = True
    _target_addons_csv = _no_adapter_csv if _s3_addon_missing else canonical_addons_csv
    _target_patches_n = _no_adapter_patches if _s3_addon_missing else canonical_patches_n
    _target_modset_sig = _no_adapter_sig if _s3_addon_missing else canonical_modset_sig

    for op in ops:
        verb = op["verb"]
        peer = op["peer"]
        status = op["status"]
        p_str = op["payload"]["str"]
        p_num = op["payload"]["num"]

        # Any perf_* operation completing as "done" on client is a hard PRF-01 violation (E5)
        if peer == "client" and verb in PERF_VERBS and status == "done":
            prf01_violations.append(
                f"op {op['op_id']}: {verb} completed as 'done' on client role"
            )

        if peer == "server" and verb == "perf_preflight":
            if status == "done":
                preflight_done_ops.append(op)
                world_name = p_str.get("world_name")
                addons_csv = p_str.get("loaded_addons_csv")
                modset_sig = p_str.get("modset_sig")
                patches_n = p_num.get("cfg_patches_total_n")
                is_srv = p_num.get("is_server_b")
                players_n = p_num.get("players_n")
                dir_allow = p_num.get("director_allow_damage_b")
                dir_orig = p_num.get("director_orig_allow_damage_b")
                census_dyn = p_num.get("census_dynamic_n")
                census_for = p_num.get("census_foreign_n", 0)
                overcast = p_num.get("overcast")
                rain = p_num.get("rain")
                fog = p_num.get("fog")

                # Check request args against canonical fixture if provided (Arbitraje N8)
                req_str = op["req"]["str"]
                if "expected_world" in req_str and req_str["expected_world"] != canonical_world:
                    prf01_violations.append(
                        f"op {op['op_id']}: preflight expected_world={req_str['expected_world']!r} != {canonical_world!r}"
                    )
                if (
                    "expected_modset_sig" in req_str
                    and req_str["expected_modset_sig"] not in (canonical_modset_sig, _target_modset_sig)
                ):
                    prf01_violations.append(
                        f"op {op['op_id']}: preflight expected_modset_sig={req_str['expected_modset_sig']!r} != canonical"
                    )
                if (
                    "expected_addons_csv" in req_str
                    and req_str["expected_addons_csv"] not in (canonical_addons_csv, _target_addons_csv)
                ):
                    prf01_violations.append(
                        f"op {op['op_id']}: preflight expected_addons_csv={req_str['expected_addons_csv']!r} != canonical"
                    )
                # Lock the runner's required_classes_csv against the fixture (same
                # convention as expected_world / expected_modset_sig: mismatch on a
                # done preflight is PRF-01 fail, not missing). The probe only checks
                # ConfigIsExisting on the CSV it was given; an empty or truncated
                # list would otherwise pass. Observed names = args of the done
                # order (the probe does not echo the confirmed list).
                if "required_classes_csv" not in req_str:
                    prf01_violations.append(
                        f"op {op['op_id']}: preflight missing required_classes_csv"
                    )
                    sent_classes: set[str] | None = None
                else:
                    sent_classes = set(_class_tokens_from_csv(req_str.get("required_classes_csv") or ""))
                    if sent_classes != canonical_classes:
                        prf01_violations.append(
                            f"op {op['op_id']}: required_classes_csv {sorted(sent_classes)!r} != fixture {sorted(canonical_classes)!r}"
                        )
                # Bridge records the bytes actually delivered in deliver.args
                # (enq.args is the order). Empty or truncated deliver CSV must
                # fail even when the enqueue still carries the fixture list.
                dargs = (op.get("raw") or {}).get("deliver_args")
                if dargs is not None:
                    if not isinstance(dargs, dict):
                        prf01_violations.append(
                            f"op {op['op_id']}: preflight deliver.args is not an object"
                        )
                    else:
                        d_unp, d_err = _extract_request_payload({"args": dargs})
                        if d_err is not None:
                            prf01_violations.append(
                                f"op {op['op_id']}: invalid deliver.args ({d_err})"
                            )
                        else:
                            d_csv_present = "required_classes_csv" in d_unp["str"]
                            if not dargs and not d_csv_present:
                                d_classes: set[str] = set()
                            else:
                                d_classes = set(
                                    _class_tokens_from_csv(d_unp["str"].get("required_classes_csv") or "")
                                )
                            if d_classes != canonical_classes:
                                prf01_violations.append(
                                    f"op {op['op_id']}: deliver required_classes_csv "
                                    f"{sorted(d_classes)!r} != fixture {sorted(canonical_classes)!r}"
                                )
                            if sent_classes is not None and d_classes != sent_classes:
                                prf01_violations.append(
                                    f"op {op['op_id']}: deliver required_classes_csv "
                                    f"{sorted(d_classes)!r} != enq {sorted(sent_classes)!r}"
                                )

                if is_srv != 1:
                    prf01_violations.append(f"op {op['op_id']}: is_server_b={is_srv} != 1")
                if world_name != canonical_world:
                    prf01_violations.append(
                        f"op {op['op_id']}: world_name={world_name!r} != {canonical_world!r}"
                    )
                if addons_csv != _target_addons_csv:
                    prf01_violations.append(
                        f"op {op['op_id']}: loaded_addons_csv={addons_csv!r} != {_target_addons_csv!r}"
                    )
                if patches_n != _target_patches_n:
                    prf01_violations.append(
                        f"op {op['op_id']}: cfg_patches_total_n={patches_n} != {_target_patches_n}"
                    )
                if modset_sig != _target_modset_sig:
                    prf01_violations.append(
                        f"op {op['op_id']}: modset_sig={modset_sig!r} != {_target_modset_sig!r}"
                    )
                if players_n is None or int(players_n) < 1:
                    prf01_violations.append(f"op {op['op_id']}: players_n={players_n} < 1")
                if dir_allow != 0:
                    prf01_violations.append(
                        f"op {op['op_id']}: director_allow_damage_b={dir_allow} != 0"
                    )
                if dir_orig not in (0, 1):
                    prf01_violations.append(
                        f"op {op['op_id']}: director_orig_allow_damage_b={dir_orig} not in (0, 1)"
                    )
                req_num_pf = op["req"]["num"]
                if (
                    "expected_orig_allow_damage_b" in req_num_pf
                    and int(req_num_pf["expected_orig_allow_damage_b"]) != dir_orig
                ):
                    prf01_violations.append(
                        f"op {op['op_id']}: director_orig_allow_damage_b={dir_orig} != expected {req_num_pf['expected_orig_allow_damage_b']}"
                    )
                if census_dyn != 0 or census_for != 0:
                    prf01_violations.append(
                        f"op {op['op_id']}: preflight area not clean (dynamic={census_dyn}, foreign={census_for})"
                    )
                if (
                    overcast is None
                    or rain is None
                    or fog is None
                    or abs(float(overcast)) > 1e-6
                    or abs(float(rain)) > 1e-6
                    or abs(float(fog)) > 1e-6
                ):
                    prf01_violations.append(
                        f"op {op['op_id']}: weather not fixed at 0.0 (overcast={overcast}, rain={rain}, fog={fog})"
                    )
            else:
                preflight_rejected_ops.append(op)

        # Every server perf_* 'done' result that carries modset_sig must match the canonical fixture
        if peer == "server" and verb in PERF_VERBS and status == "done":
            if "modset_sig" in p_str and p_str["modset_sig"] != _target_modset_sig:
                prf01_violations.append(
                    f"op {op['op_id']} ({verb}): modset_sig={p_str['modset_sig']!r} != {_target_modset_sig!r}"
                )

    # Check if the only preflight on server was a non-negative rejection (e.g., modset_mismatch against altered fixture)
    if not preflight_done_ops and preflight_rejected_ops:
        for rej_op in preflight_rejected_ops:
            if _s3_addon_missing and rej_op["reason"] == "modset_mismatch" \
                    and rej_op["req"]["str"].get("expected_modset_sig") in (None, canonical_modset_sig):
                continue  # coherent reduced profile (r7 point 4): not a PRF-01 fail
            if rej_op["reason"] in ("modset_mismatch", "world_mismatch") or rej_op["reason"].startswith("missing_class:"):
                prf01_violations.append(
                    f"op {rej_op['op_id']}: perf_preflight rejected with {rej_op['reason']!r}"
                )

    # act_observe real_class / item_class must not contradict the fixture class lock.
    # Cover of object/infected/animal lives in the preflight CSV: those kinds are not
    # in act_observe rows. Extra names in observe rows are a contradiction → fail.
    for op in ops:
        if op["verb"] != "act_observe" or op["status"] != "done":
            continue
        for row in op["payload"].get("rows") or []:
            if not isinstance(row, dict):
                continue
            for key in ("real_class", "item_class"):
                val = row.get(key)
                if isinstance(val, str) and val.strip() and val.strip() not in canonical_classes:
                    prf01_violations.append(
                        f"op {op['op_id']}: observed {key}={val.strip()!r} not in fixture required_classes"
                    )

    if prf01_violations:
        checks["PRF-01"] = "fail"
        reasons.extend(f"PRF-01: {v}" for v in prf01_violations)
    elif preflight_done_ops:
        checks["PRF-01"] = "pass"
    else:
        checks["PRF-01"] = "missing"

    # Check director protection cycle state tracking across multiple cycles (S-perf brief Â§2.2.3, N11)
    active_cycle_orig_allow: int | None = None
    for op in ops:
        if op["peer"] != "server" or op["status"] != "done":
            continue
        p_str = op["payload"]["str"]
        p_num = op["payload"]["num"]
        if op["verb"] == "perf_preflight":
            if active_cycle_orig_allow is not None:
                # Starting a new preflight without closing previous cycle via cleanup
                prf06_violations.append(
                    f"op {op['op_id']}: new perf_preflight before previous cycle cleanup invalidated director state"
                )
            orig_val = p_num.get("director_orig_allow_damage_b")
            if orig_val in (0, 1):
                active_cycle_orig_allow = int(orig_val)
        elif op["verb"] == "perf_step_apply":
            step_name = _normalize_step_id(p_str.get("step_id") or op["req"]["str"].get("step_id", ""))
            if step_name == "cleanup":
                cleanup_status = p_str.get("cleanup_status", "clean")
                if active_cycle_orig_allow is None and preflight_done_ops:
                    prf06_violations.append(
                        f"op {op['op_id']}: cleanup executed without active cycle director state"
                    )
                elif active_cycle_orig_allow is None:
                    # Safe idempotent cleanup (r5 point 6): no preflight of
                    # this part ever opened a cycle (all blocked), so a
                    # cleanup without cycle state is not a violation.
                    pass
                else:
                    obs_orig = p_num.get("director_orig_allow_damage_b")
                    obs_allow = p_num.get("director_allow_damage_b")
                    if obs_orig != active_cycle_orig_allow or obs_allow != active_cycle_orig_allow:
                        prf06_violations.append(
                            f"op {op['op_id']}: cleanup did not restore director_allow_damage_b to cycle original {active_cycle_orig_allow} (got orig={obs_orig}, allow={obs_allow})"
                        )
                    # Only full clean cleanup invalidates the cycle state; partial foreign cleanup keeps cycle until final clean or ends cycle if no second cleanup follows
                    if cleanup_status == "clean":
                        active_cycle_orig_allow = None
            elif step_name in STEP_SPEC:
                if active_cycle_orig_allow is not None:
                    obs_orig = p_num.get("director_orig_allow_damage_b")
                    obs_allow = p_num.get("director_allow_damage_b")
                    if obs_orig != active_cycle_orig_allow:
                        prf02_violations.append(
                            f"op {op['op_id']} ({step_name}): director_orig_allow_damage_b={obs_orig} != cycle original {active_cycle_orig_allow}"
                        )
                    if obs_allow != 0:
                        prf02_violations.append(
                            f"op {op['op_id']} ({step_name}): director_allow_damage_b={obs_allow} != 0 during step"
                        )

    # -----------------------------------------------------------------------
    # Organize the server operations into INSTANCES (Sol r1 BLOQ 7): every non-cleanup
    # perf_step_apply opens one, with its own windows, checkpoints and actor orders. Nothing is
    # replaced by a later apply of the same step: every present instance is evaluated.
    # -----------------------------------------------------------------------
    instances: list[dict[str, Any]] = []
    cur: dict[str, Any] | None = None
    job_reads_by_id: dict[str, list[dict[str, Any]]] = {}
    job_frees_by_id: set[str] = set()
    job_free_idx: dict[str, int] = {}
    job_stop_idx: dict[str, int] = {}
    job_inst: dict[str, dict[str, Any]] = {}
    all_snap_ops: list[dict[str, Any]] = []
    budget_check_ops: list[dict[str, Any]] = []
    cleanup_ops: list[dict[str, Any]] = []
    act_ops: list[dict[str, Any]] = []
    act_technical: list[str] = []
    start_records: list[tuple[dict[str, Any], dict[str, Any] | None]] = []

    def _new_instance(step: str, apply_op: dict[str, Any] | None) -> dict[str, Any]:
        return {
            "step": step,
            "apply": apply_op,
            "windows": [],
            "snaps": [],
            "cps": [],
            "acts": [],
            "window_open": False,
            "closed": False,
            "ok02": False,
        }

    for op in ops:
        if op["peer"] != "server":
            continue
        verb = op["verb"]
        req_str = op["req"]["str"]
        req_num = op["req"]["num"]
        p_str = op["payload"]["str"]
        p_num = op["payload"]["num"]

        if verb.startswith("act_"):
            act_ops.append(op)
            if cur is not None and not cur["closed"]:
                cur["acts"].append(op)
            if op["status"] != "done":
                # Technical unavailability is INCONCLUSO, not FALLA (Claude 8/D3):
                # S3 absent (unknown_verb/backend_unavailable), expansion missing
                # or an expired lease say nothing about the present evidence.
                if op["reason"] in ("unknown_verb", "backend_unavailable", "expansion_unavailable", "lease_expired") \
                        or op["status"] in ("timeout", "lost"):
                    act_technical.append(f"op {op['op_id']} ({verb}): {op['status']}/{op['reason']}")
                else:
                    prf02_violations.append(
                        f"op {op['op_id']} ({verb}): S3 actor command failed ({op['status']}/{op['reason']})"
                    )

        elif verb == "perf_step_apply":
            raw_step = req_str.get("step_id") or p_str.get("step_id", "")
            step_id = _normalize_step_id(raw_step)
            if step_id == "cleanup":
                cleanup_ops.append(op)
                cur = None
            elif step_id in STEP_SPEC:
                cur = _new_instance(step_id, op)
                instances.append(cur)
            elif op["status"] == "done":
                prf02_violations.append(f"op {op['op_id']}: unknown step_id {raw_step!r}")

        elif verb == "perf_window_start":
            raw_step = p_str.get("step_id") or req_str.get("step_id", "")
            step_id = _normalize_step_id(raw_step)
            start_records.append((op, cur))
            if (
                op["status"] == "done"
                and not _start_is_neg_probe(op, step_id)
                and cur is not None
                and cur["step"] == step_id
            ):
                cur["window_open"] = True
                if p_str.get("job"):
                    job_inst[p_str["job"]] = cur

        elif verb in ("job_read", "poll_job"):
            job_id = req_str.get("job") or p_str.get("job", "")
            if job_id:
                job_reads_by_id.setdefault(job_id, []).append(op)
                if (
                    op["status"] == "done"
                    and p_str.get("state") in TERMINAL_STATES
                    and job_id in job_inst
                ):
                    job_inst[job_id]["closed"] = True

        elif verb == "job_stop":
            job_id = req_str.get("job") or p_str.get("job", "")
            if job_id and op["status"] == "done":
                job_stop_idx.setdefault(job_id, op["idx"])

        elif verb == "job_free":
            job_id = req_str.get("job") or p_str.get("job", "")
            if job_id and op["status"] == "done":
                job_frees_by_id.add(job_id)
                job_free_idx.setdefault(job_id, op["idx"])
                if job_id in job_inst:
                    job_inst[job_id]["closed"] = True

        elif verb == "perf_snap":
            all_snap_ops.append(op)
            raw_step = req_str.get("step_id") or p_str.get("step_id", "")
            step_id = _normalize_step_id(raw_step)
            # A snapshot is a checkpoint of an instance only while its measured window is open
            # (after the window start, before its terminal read); the label alone is a probe
            # string. Snapshots outside any window (post-N5, N6, closure) are not checkpoints.
            inj_b = int(req_num.get("inject_foreign_cargo_b", p_num.get("foreign_injected_b", 0)))
            if (
                inj_b == 0
                and op["status"] == "done"
                and cur is not None
                and cur["window_open"]
                and not cur["closed"]
            ):
                if step_id != cur["step"]:
                    prf02_violations.append(
                        f"op {op['op_id']}: perf_snap labelled {step_id!r} taken while step {cur['step']!r} is applied"
                    )
                else:
                    cur["snaps"].append(op)

        elif verb == "perf_budget_check":
            budget_check_ops.append(op)

    # Combine multi-page perf_snap calls that belong to the same checkpoint (page_n == 0 starts a checkpoint)
    for inst in instances:
        merged_cps: list[dict[str, Any]] = []
        for sop in inst["snaps"]:
            p_num = sop["payload"]["num"]
            page_n = int(p_num.get("page_n", 0))
            pages_n = int(p_num.get("pages_n", 1))
            rows = list(sop["payload"]["rows"])
            if page_n == 0 or not merged_cps:
                merged_cps.append(
                    {
                        "op_id": sop["op_id"],
                        "idx": sop["idx"],
                        "tick_ms": float(p_num.get("tick_ms", 0.0)),
                        "h_ms": _mid_h_ms(sop),
                        "h_lo": float(sop["ack_ms"]),
                        "h_hi": float(sop["read_ms"]),
                        "core_frame_recv": sop.get("core_frame_recv"),
                        "core_frame_done": sop.get("core_frame_done"),
                        "core_recv_ms": sop.get("core_recv_ms"),
                        "core_done_ms": sop.get("core_done_ms"),
                        "frame": int(p_num.get("frame", 0)),
                        "pages_expected": pages_n,
                        "pages_seen": {page_n},
                        "num": dict(p_num),
                        "str": dict(sop["payload"]["str"]),
                        "rows": rows,
                    }
                )
            else:
                cur_cp = merged_cps[-1]
                cur_cp["pages_seen"].add(page_n)
                cur_cp["rows"].extend(rows)
        inst["cps"] = merged_cps

    # Assemble window datasets from perf_window_start + job_read. State and marks come ONLY from
    # the raw job_read results of the core's bridge log (Sol r1 BLOQ 1): no auxiliary file
    # (step_<step>_polls.jsonl, technical.json) can substitute them.
    all_windows: list[dict[str, Any]] = []
    n1a_brief_windows: list[dict[str, Any]] = []
    n1b_modset_rejects: list[dict[str, Any]] = []
    technical_window_missing = False
    dup_row_violations: list[str] = []

    def _active_sig_at(op_idx: int) -> str:
        # Active profile at an instant (r8 point 4): the sig of the last
        # done preflight before it, or the canonical sig if there is none.
        active = canonical_modset_sig
        for _pf in preflight_done_ops:
            if _pf["idx"] < op_idx:
                _sig = _pf["payload"]["str"].get("modset_sig")
                if _sig:
                    active = _sig
        return active

    for w_op, w_cur in start_records:
        req_str = w_op["req"]["str"]
        req_num = w_op["req"]["num"]
        step_id = _normalize_step_id(w_op["payload"]["str"].get("step_id") or req_str.get("step_id", ""))
        # N1b stimulus (C5, r8 point 4): the order itself must carry an
        # expected sig explicitly different from the ACTIVE profile at
        # that moment. Asking the active sig (canonical or reduced) is
        # not N1b, and a modset_mismatch answer to it is a violation.
        if w_op["status"] == "done" and req_str.get("expected_modset_sig") not in (None, canonical_modset_sig, _target_modset_sig):
            prf06_violations.append(
                f"op {w_op['op_id']}: perf_window_start accepted (done) with another modset (expected_modset_sig={req_str.get('expected_modset_sig')!r}): N1b violation")
        if w_op["status"] == "rejected":
            if w_op["reason"] == "modset_mismatch":
                _exp_sig = req_str.get("expected_modset_sig")
                if _exp_sig is not None and _exp_sig != _active_sig_at(w_op["idx"]):
                    n1b_modset_rejects.append(w_op)
                else:
                    prf06_violations.append(
                        f"op {w_op['op_id']}: N1b modset_mismatch rejection without its stimulus (order carries the canonical expected_modset_sig)")
            else:
                prf03_violations.append(
                    f"op {w_op['op_id']} ({step_id}): perf_window_start rejected with {w_op['reason']!r}"
                )
            continue
        if w_op["status"] != "done":
            if w_op["reason"] == "lease_expired" or w_op["status"] in ("timeout", "lost"):
                technical_window_missing = True
                reasons.append(f"PRF-03 technical: perf_window_start {w_op['status']}/{w_op['reason']} on step {step_id!r}")
            else:
                prf03_violations.append(
                    f"op {w_op['op_id']} ({step_id}): perf_window_start status={w_op['status']!r}"
                )
            continue

        p_str = w_op["payload"]["str"]
        p_num = w_op["payload"]["num"]
        job_id = p_str.get("job", "")
        if not job_id:
            prf03_violations.append(f"op {w_op['op_id']} ({step_id}): missing job id")
            continue

        reads = job_reads_by_id.get(job_id, [])
        reads_core: list[dict[str, Any]] = []
        for _r_op in reads:
            if _r_op["status"] == "done":
                reads_core.append({
                    "state": _r_op["payload"]["str"].get("state", ""),
                    "core_done_ms": _r_op.get("core_done_ms"),
                    "core_frame_done": _r_op.get("core_frame_done"),
                    "h_issued_ms": _r_op.get("issued_ms"),
                    "rows": list(_r_op["payload"]["rows"]),
                    # P1d H1: BOTH the requested and the delivered page index are
                    # evidence. A reply that omits page_n or says 0.25 is not page 0.
                    "req_page_n": _r_op["req"]["num"].get("page_n"),
                    "raw_page_n": _r_op["payload"]["num"].get("page_n"),
                    "page_n": _int_page(_r_op["payload"]["num"].get("page_n")),
                    "pages_n": _r_op["payload"]["num"].get("pages_n"),
                    "rows_total_n": _r_op["payload"]["num"].get("rows_total_n"),
                    "start_tick_ms": _r_op["payload"]["num"].get("start_tick_ms"),
                })
        merged_rows_by_seq: dict[int, dict[str, Any]] = {}
        raw_rows_list: list[dict[str, Any]] = []
        terminal_state = p_str.get("state", "running")
        terminal_num: dict[str, Any] = {}
        terminal_conflicts: list[str] = []

        if w_op["payload"]["rows"]:
            for r in w_op["payload"]["rows"]:
                raw_rows_list.append(r)

        for r_op in reads:
            if r_op["status"] != "done":
                prf03_violations.append(
                    f"op {r_op['op_id']} (job_read {job_id}): status={r_op['status']!r}"
                )
                continue
            rp_str = r_op["payload"]["str"]
            rp_num = r_op["payload"]["num"]
            st = rp_str.get("state", "")
            if st in TERMINAL_STATES:
                terminal_state = st
                for _tk in ("start_tick_ms", "rows_total_n", "pages_n"):
                    if _tk in rp_num:
                        if _tk in terminal_num and terminal_num[_tk] != rp_num[_tk]:
                            terminal_conflicts.append(
                                f"step {step_id}: contradictory {_tk} across terminal pages "
                                f"({terminal_num[_tk]!r} vs {rp_num[_tk]!r})"
                            )
                        terminal_num[_tk] = rp_num[_tk]
                for _tk, _tv in rp_num.items():
                    if _tk not in ("start_tick_ms", "rows_total_n", "pages_n"):
                        terminal_num[_tk] = _tv
            seen_in_read: set[int] = set()
            for row in r_op["payload"]["rows"]:
                if "seq_n" in row and _is_finite_number(row["seq_n"]):
                    s_idx = int(row["seq_n"])
                    if s_idx in seen_in_read:
                        dup_row_violations.append(
                            f"step {step_id}: duplicate window row seq_n={s_idx} inside one job_read (op {r_op['op_id']})"
                        )
                    seen_in_read.add(s_idx)
                    if s_idx not in merged_rows_by_seq:
                        merged_rows_by_seq[s_idx] = row
                        raw_rows_list.append(row)
                    elif merged_rows_by_seq[s_idx] != row:
                        dup_row_violations.append(
                            f"step {step_id}: window row seq_n={s_idx} differs between two reads of the job"
                        )
                else:
                    raw_rows_list.append(row)

        w_info = {
            "step_id": step_id,
            "job_id": job_id,
            "op_id": w_op["op_id"],
            "idx": w_op["idx"],
            "start_tick_ms": float(p_num.get("start_tick_ms", 0.0)),
            "start_frame": int(p_num.get("start_frame", 0)),
            "warmup_ms": float(p_num.get("warmup_ms", req_num.get("warmup_ms", 0.0))),
            "duration_ms": float(p_num.get("duration_ms", req_num.get("duration_ms", 0.0))),
            "sample_step_ms": float(p_num.get("sample_step_ms", req_num.get("sample_step_ms", 0.0))),
            "expected_rows_n": int(p_num.get("expected_rows_n", 61)),
            "terminal_state": terminal_state,
            "terminal_num": terminal_num,
            "terminal_conflicts": terminal_conflicts,
            "core_start_tick_ms": terminal_num.get("start_tick_ms"),
            "core_recv_ms": w_op.get("core_recv_ms"),
            "core_done_ms": w_op.get("core_done_ms"),
            "h_issued_ms": w_op.get("issued_ms"),
            "reads_core": reads_core,
            "rows": raw_rows_list,
            "freed": job_id in job_frees_by_id,
            "ok03": False,
            "ok04": False,
            "inst": None,
        }

        if _start_is_neg_probe(w_op, step_id):
            n1a_brief_windows.append(w_info)
        else:
            inst = w_cur if (w_cur is not None and w_cur["step"] == step_id) else None
            if inst is None:
                inst = _new_instance(step_id, None)
                instances.append(inst)
            inst["windows"].append(w_info)
            w_info["inst"] = inst
            all_windows.append(w_info)

    # -----------------------------------------------------------------------
    # PRF-03: warmup_and_window_completeness
    # -----------------------------------------------------------------------
    prf03_technical = False
    prf03_missing = False

    # Every successful perf_window_start must carry the contractual resource (Sol r1 BLOQ 6):
    # the concurrency guard cannot depend on a label the probe may omit. And two jobs of the verb
    # alive at once are only legitimate after the previous one was read terminal or freed.
    sampler_starts = sorted(
        (w_op for w_op, _ in start_records if w_op["status"] == "done"),
        key=lambda o: o["idx"],
    )
    for pos, w_op in enumerate(sampler_starts):
        resource = w_op["payload"]["str"].get("resource")
        if resource != "perf_sampler":
            prf03_violations.append(
                f"op {w_op['op_id']} ({w_op['payload']['str'].get('step_id', '?')}): perf_window_start answered "
                f"done with resource={resource!r}, not the contractual 'perf_sampler'"
            )
        if pos == 0:
            continue
        prev = sampler_starts[pos - 1]
        prev_job = prev["payload"]["str"].get("job", "")
        closed = any(
            r["status"] == "done"
            and r["payload"]["str"].get("state") in TERMINAL_STATES
            and prev["idx"] < r["idx"] < w_op["idx"]
            for r in job_reads_by_id.get(prev_job, [])
        ) or (prev_job in job_free_idx and prev["idx"] < job_free_idx[prev_job] < w_op["idx"])
        if not closed:
            prf03_violations.append(
                f"op {w_op['op_id']} ({w_op['payload']['str'].get('step_id', '?')}): concurrent perf_sampler job "
                f"started while previous job {prev_job!r} was not terminal or freed"
            )

    def _check_window_prf03(w_info: dict[str, Any]) -> bool:
        """All PRF-03 predicates of one window; appends its violations and returns True if clean."""
        nonlocal prf03_technical, prf03_missing
        step_id = w_info["step_id"]
        t_state = w_info["terminal_state"]
        rows = w_info["rows"]
        t_num = w_info["terminal_num"]
        rows_total_n = int(t_num.get("rows_total_n", len(rows)))
        before = len(prf03_violations)

        # Non-done terminal states (stopped, failed, expired) are technical failures -> INCONCLUSO.
        # Present per-sample violations are still judged (Claude 9): a bad dt/frame in the
        # rows that exist stays a failure, only completeness becomes missing.
        if t_state in ("stopped", "failed", "expired", "running"):
            prf03_technical = True
            reasons.append(
                f"PRF-03 technical: step {step_id!r} job {w_info['job_id']!r} ended in state={t_state!r}"
            )
            for i in range(1, len(rows)):
                if not all(_is_finite_number(rows[i].get(c)) and _is_finite_number(rows[i - 1].get(c)) for c in ("tick_ms", "frame", "dtsum_ms")):
                    continue
                dt = float(rows[i]["tick_ms"]) - float(rows[i - 1]["tick_ms"])
                df = int(rows[i]["frame"]) - int(rows[i - 1]["frame"])
                ddt = float(rows[i]["dtsum_ms"]) - float(rows[i - 1]["dtsum_ms"])
                if dt < SAMPLE_DT_MIN_MS or dt > SAMPLE_DT_MAX_MS:
                    prf03_violations.append(f"step {step_id}: sample interval dt[{i}]={dt:.1f} ms outside [{SAMPLE_DT_MIN_MS}, {SAMPLE_DT_MAX_MS}] ms")
                    break
                if df <= 0 or ddt <= 0.0:
                    prf03_violations.append(f"step {step_id}: non-increasing frame or dtsum_ms at seq {i} (df={df}, ddt={ddt})")
                    break
            return False

        # Terminal 'done' with < 61 samples is a completeness FAILURE (insufficient_samples)
        if rows_total_n < EXPECTED_WINDOW_ROWS or len(rows) < EXPECTED_WINDOW_ROWS:
            prf03_violations.append(
                f"step {step_id}: insufficient_samples (rows_total_n={rows_total_n}, rows={len(rows)} < {EXPECTED_WINDOW_ROWS})"
            )
            return False

        if w_info["warmup_ms"] < WARMUP_MIN_MS:
            prf03_violations.append(f"step {step_id}: warmup_ms={w_info['warmup_ms']} < {WARMUP_MIN_MS}")
        if w_info["duration_ms"] < WINDOW_MIN_MS:
            prf03_violations.append(f"step {step_id}: duration_ms={w_info['duration_ms']} < {WINDOW_MIN_MS}")
        if w_info["sample_step_ms"] != SAMPLE_STEP_MS:
            prf03_violations.append(
                f"step {step_id}: sample_step_ms={w_info['sample_step_ms']} != {SAMPLE_STEP_MS}"
            )

        for r_idx, r in enumerate(rows):
            for col in WINDOW_NCOL:
                if col not in r or not _is_finite_number(r[col]):
                    prf03_violations.append(f"step {step_id}: row[{r_idx}] missing or non-finite column {col!r}")
                    return False

        # P1e H2: every delivered seq_n is an exact integer (0.5 is not seq 0).
        seqs_i = [_int_page(r.get("seq_n")) for r in rows]
        if any(_s is None for _s in seqs_i) or seqs_i != list(range(len(rows))):
            prf03_violations.append(
                f"step {step_id}: seq_n not contiguous exact integers 0..{len(rows) - 1}")
            return False

        # Warmup anchoring at job_read precision (r4 point 8): a row returned
        # by an intermediate (running) job_read cannot be dated after that
        # read's core done_ms/frame_done (+2). Rows declared ahead of the
        # core clock -- e.g. a real 27.6 s warmup declared as 30 s -- fail
        # here, not through the +-2.5 s checkpoint anchor.
        # Sampler polls are mandatory evidence (r5 point 4, brief:149: page 0
        # every 2.0 s): without polls carrying core_done_ms, or with fewer
        # than that cadence gives over the window, PRF-03 is missing.
        # P1d H1: the emission chain runs from the window_start order to the
        # FIRST terminal job_read (not just to the first full page); a page-1
        # poll can fill the cadence but is never a row-0 witness, and a reply
        # lacking an integer page_n (or saying 0.25) matches neither request
        # nor page 0.
        _poll_tol_ms = 500.0
        _core_start_v = w_info.get("core_start_tick_ms")
        _reads_core = w_info.get("reads_core", [])
        _page_viol = list(w_info.get("terminal_conflicts") or [])
        _term_reads = [_rc for _rc in _reads_core if _rc.get("state") in TERMINAL_STATES]
        # P1e H2: the probe's counters are evidence, not defaults: rows_total_n and
        # pages_n must be present and exact integers (61.9 or an absent counter is not
        # what DSBX_QA_X_Perf.c emits). Every seq_n is checked below the same way.
        _declared_total_i = _int_page(t_num.get("rows_total_n"))
        _declared_pages = t_num.get("pages_n")
        _declared_pages_i = _int_page(_declared_pages)
        if _declared_total_i is None:
            _page_viol.append(
                f"step {step_id}: terminal rows_total_n missing or not an exact integer "
                f"({t_num.get('rows_total_n')!r})")
        if _declared_pages_i is None:
            _page_viol.append(
                f"step {step_id}: terminal pages_n missing or not an exact integer ({_declared_pages!r})")
        # P1e H5: never feed an unbounded counter to range(). The fallback to the
        # delivered row count only lets the comparisons below NAME the mismatch; the
        # 0..N-1 range check is gated on a page-clean, row-count-exact drain, so
        # rows_total_n=1e21 yields a verdict instead of OverflowError.
        _declared_total = _declared_total_i if _declared_total_i is not None else len(rows)
        _by_page: dict[int, list[dict[str, Any]]] = {}
        for _rc in _term_reads:
            _pn = _rc.get("page_n")
            if _pn is None:
                _page_viol.append(
                    f"step {step_id}: terminal job_read without an integer page_n "
                    f"(delivered {_rc.get('raw_page_n')!r})")
                continue
            _req_pn = _int_page(_rc.get("req_page_n"))
            if _req_pn != _pn:
                _page_viol.append(
                    f"step {step_id}: terminal page_n={_pn} does not match the requested page "
                    f"({_rc.get('req_page_n')!r})")
            _by_page.setdefault(_pn, []).append(_rc)
        _pns = sorted(_by_page)
        _term_rows: list[dict[str, Any]] = []
        if len(_pns) > 1:
            if _pns != list(range(len(_pns))):
                _page_viol.append(f"step {step_id}: terminal page_n not contiguous from 0 ({_pns})")
            _sizes = [len(_by_page[_p][-1]["rows"]) for _p in _pns]
            if any(s != PROBE_JOB_PAGE_SIZE for s in _sizes[:-1]):
                _page_viol.append(
                    f"step {step_id}: terminal page size {_sizes} != probe page size {PROBE_JOB_PAGE_SIZE} "
                    f"(X_Perf StartJob pageSize)")
            if not (1 <= _sizes[-1] <= PROBE_JOB_PAGE_SIZE):
                _page_viol.append(
                    f"step {step_id}: last terminal page size {_sizes[-1]} outside 1..{PROBE_JOB_PAGE_SIZE}")
            if _declared_pages_i is not None and _declared_pages_i != len(_pns):
                _page_viol.append(
                    f"step {step_id}: pages_n={_declared_pages_i} != terminal pages {len(_pns)}")
            _need_pages = math.ceil(_declared_total / PROBE_JOB_PAGE_SIZE) if _declared_total > 0 else 0
            if _declared_pages_i is not None and _declared_pages_i != _need_pages:
                _page_viol.append(
                    f"step {step_id}: pages_n={_declared_pages_i} != ceil(rows_total_n/{PROBE_JOB_PAGE_SIZE})="
                    f"{_need_pages}")
            for _p in _pns:
                _page_rows = _by_page[_p][-1]["rows"]
                _seqs = [int(_rr["seq_n"]) for _rr in _page_rows if _is_finite_number(_rr.get("seq_n"))]
                _exp_lo = _p * PROBE_JOB_PAGE_SIZE
                _exp_hi = min(_exp_lo + PROBE_JOB_PAGE_SIZE, _declared_total) - 1
                if _seqs != list(range(_exp_lo, _exp_hi + 1)):
                    _page_viol.append(
                        f"step {step_id}: terminal page {_p} does not deliver rows {_exp_lo}..{_exp_hi} "
                        f"(got {_seqs[:3]}{'..' if len(_seqs) > 3 else ''})")
                _term_rows.extend(_page_rows)
        elif len(_pns) == 1 and _pns[0] == 0:
            # Legacy single-read drain used by the offline fixtures: page 0 carrying
            # EVERY declared row is accepted, but a partial page silently backed by
            # poll rows is not (H2: pages_n=8 with only terminal page 0).
            # P1e H2: a single terminal page 0 holding EVERY declared row is only the
            # legacy fixture drain when the job declares exactly one page; pages_n=8
            # with all 61 rows on page 0 is not the probe's pagination.
            _only_rows = _by_page[0][-1]["rows"]
            _term_rows.extend(_only_rows)
            if _declared_pages_i is not None and _declared_pages_i != 1:
                _page_viol.append(
                    f"step {step_id}: single terminal page 0 declares pages_n={_declared_pages_i}, not 1")
            if len(_only_rows) != _declared_total:
                _page_viol.append(
                    f"step {step_id}: terminal drain incomplete (page 0 has {len(_only_rows)} of "
                    f"rows_total_n={_declared_total}; pages_n={_declared_pages!r})")
        else:
            _page_viol.append(f"step {step_id}: no terminal page 0 (pages seen {_pns})")
        # P1e H2/H5: each terminal seq_n must be an exact integer, and the full
        # 0..N-1 coverage check only runs when the page checks are clean and the
        # delivered count equals rows_total_n (so 1e21 never reaches range()).
        _term_seqs_i = [_int_page(_rr.get("seq_n")) for _rr in _term_rows]
        if any(_s is None for _s in _term_seqs_i):
            _page_viol.append(
                f"step {step_id}: terminal row seq_n missing or not an exact integer")
        if len(_term_rows) != _declared_total:
            _page_viol.append(
                f"step {step_id}: terminal rows {len(_term_rows)} != rows_total_n={_declared_total}")
        if not _page_viol and len(_term_rows) == _declared_total:
            if sorted(_term_seqs_i) != list(range(_declared_total)):
                _page_viol.append(
                    f"step {step_id}: terminal pages do not deliver 0..{_declared_total - 1} exactly once")
        _pse = PROBE_JOB_PAGE_SIZE
        if _page_viol:
            prf03_violations.extend(_page_viol)
        _polls_all = sorted(
            (_rc for _rc in _reads_core
             if _rc["state"] not in TERMINAL_STATES and _is_finite_number(_rc.get("core_done_ms"))),
            key=lambda _rc: float(_rc["h_issued_ms"]) if _is_finite_number(_rc.get("h_issued_ms"))
            else float(_rc["core_done_ms"]))
        _first_term_h = min(
            (float(_rc["h_issued_ms"]) for _rc in _term_reads
             if _is_finite_number(_rc.get("h_issued_ms"))), default=None)
        # P1e H1: every link of the emission chain -- and the row-0 witness -- must be
        # a page-0 running poll whose exact INTEGER page index was both requested and
        # delivered. A page-1 reply, an absent page_n or 0.25 is not the page 0 the
        # brief requires, so it can neither fill a cadence gap nor witness the warmup.
        _page0_polls = [
            _rc for _rc in _polls_all
            if _int_page(_rc.get("req_page_n")) == 0
            and _int_page(_rc.get("page_n")) == 0
        ]
        _polls_ok = False
        if _page0_polls and _is_finite_number(_core_start_v) and not _page_viol and _first_term_h is not None:
            _cs = float(_core_start_v)
            _anchor = float(w_info["h_issued_ms"]) if _is_finite_number(w_info.get("h_issued_ms")) else None
            _chain_h: list[float] = []
            if _anchor is not None:
                _chain_h.append(_anchor)
            _chain_h.extend(
                float(_rc["h_issued_ms"]) for _rc in _page0_polls
                if _is_finite_number(_rc.get("h_issued_ms"))
                and float(_rc["h_issued_ms"]) <= _first_term_h + 1e-9)
            _chain_h.append(_first_term_h)
            _a_ok = len(_chain_h) >= 2 and all(
                _b - _a <= 2000.0 + _poll_tol_ms + 1e-9
                for _a, _b in zip(_chain_h, _chain_h[1:]))
            # The empty-page-0 witness must precede the first read that carries row 0
            # (H3): an empty page read after row 0 was seen proves nothing about the warmup.
            _first_row0_h = min(
                (float(_rc["h_issued_ms"]) for _rc in _reads_core
                 if _is_finite_number(_rc.get("h_issued_ms"))
                 and any(_is_finite_number(_rr.get("seq_n")) and int(_rr["seq_n"]) == 0
                         for _rr in _rc["rows"])), default=None)
            _b_ok = any(
                not any(_is_finite_number(_rr.get("seq_n")) and int(_rr["seq_n"]) == 0
                        for _rr in _rc["rows"])
                and float(_rc["core_done_ms"]) >= _cs + WARMUP_MIN_MS - (2000.0 + _poll_tol_ms) - 1e-9
                and (_first_row0_h is None or float(_rc["h_issued_ms"]) < _first_row0_h - 1e-9)
                for _rc in _page0_polls
                if _is_finite_number(_rc.get("h_issued_ms")))
            _polls_ok = _a_ok and _b_ok
        if not _polls_ok:
            prf03_missing = True
            w_info["warmup_missing"] = True
            w_info["poll_missing_reason"] = (
                f"PRF-03: step {step_id}: sampler polls are not in place for the warmup anchor "
                f"(page_size_eff={_pse}; no 2000+{_poll_tol_ms:.0f} ms emission gap chain on the harness clock "
                f"from the window start to the first terminal, or no page-0 poll without row 0 before the first "
                f"read that carries it, at/after start + {WARMUP_MIN_MS:.0f} - 2500 ms on the core clock) (missing)")
        first_tick = float(rows[0]["tick_ms"])
        last_tick = float(rows[-1]["tick_ms"])
        # Warmup is measured on the CORE clock (C3): the JobMgr start_tick_ms of the
        # terminal job_read, not the start_tick_ms declared by the extension; the declared
        # value must also fall inside the core [recv_ms, done_ms] interval of its start ACK.
        _core_start = w_info.get("core_start_tick_ms")
        _core_missing = not _is_finite_number(_core_start)
        if _core_missing:
            # The core start mark is mandatory (Sol 5): without it the warmup is
            # missing, never recovered from what the extension declares. Present
            # violations below are still judged first (fail > missing, brief S5).
            prf03_missing = True
            w_info["warmup_missing"] = True
            w_info["core_missing"] = True
        else:
            if _is_finite_number(w_info.get("core_recv_ms")) and _is_finite_number(w_info.get("core_done_ms")):
                if not (float(w_info["core_recv_ms"]) - 2.0 <= w_info["start_tick_ms"] <= float(w_info["core_done_ms"]) + 2.0):
                    prf03_violations.append(
                        f"step {step_id}: start_tick_ms declared by the extension ({w_info['start_tick_ms']:.1f}) outside the core interval "
                        f"[{w_info['core_recv_ms']}, {w_info['core_done_ms']}]")
            # P1e H3: the start used FOR THE WARMUP (the terminal pages' JobMgr
            # start_tick_ms) is anchored ONLY to the core window_start seal; no poll
            # may widen that interval. A running poll that declares a different
            # start is judged separately as a contradiction, so a single altered
            # poll can neither move nor widen the bound that accredits the start.
            if _is_finite_number(w_info.get("core_recv_ms")) and _is_finite_number(w_info.get("core_done_ms")):
                _seal_lo = float(w_info["core_recv_ms"]) - 2.0
                _seal_hi = float(w_info["core_done_ms"]) + 2.0
                if not (_seal_lo <= float(_core_start) <= _seal_hi):
                    prf03_violations.append(
                        f"step {step_id}: core start_tick_ms {float(_core_start):.1f} used for the warmup "
                        f"falls outside the core seal interval [{_seal_lo:.1f}, {_seal_hi:.1f}]")
            for _rc in _reads_core:
                if (_rc["state"] not in TERMINAL_STATES
                        and _is_finite_number(_rc.get("start_tick_ms"))
                        and float(_rc["start_tick_ms"]) != float(_core_start)):
                    prf03_violations.append(
                        f"step {step_id}: running poll start_tick_ms {float(_rc['start_tick_ms']):.1f} "
                        f"!= core start {float(_core_start):.1f} used for the warmup")
                    break
            warmup_obs = first_tick - float(_core_start)
            if warmup_obs < WARMUP_MIN_MS:
                prf03_violations.append(f"step {step_id}: effective warmup {warmup_obs:.3f} ms < {WARMUP_MIN_MS} ms")

        span_ms = last_tick - first_tick
        if span_ms < WINDOW_MIN_MS or span_ms > WINDOW_MAX_MS:
            prf03_violations.append(
                f"step {step_id}: window span {span_ms:.1f} ms outside [{WINDOW_MIN_MS}, {WINDOW_MAX_MS}] ms"
            )

        for i in range(1, len(rows)):
            dt = float(rows[i]["tick_ms"]) - float(rows[i - 1]["tick_ms"])
            df = int(rows[i]["frame"]) - int(rows[i - 1]["frame"])
            ddt = float(rows[i]["dtsum_ms"]) - float(rows[i - 1]["dtsum_ms"])
            if dt < SAMPLE_DT_MIN_MS or dt > SAMPLE_DT_MAX_MS:
                prf03_violations.append(
                    f"step {step_id}: sample interval dt[{i}]={dt:.1f} ms outside [{SAMPLE_DT_MIN_MS}, {SAMPLE_DT_MAX_MS}] ms"
                )
                return False
            if df <= 0 or ddt <= 0.0:
                prf03_violations.append(
                    f"step {step_id}: non-increasing frame or dtsum_ms at seq {i} (df={df}, ddt={ddt})"
                )
                return False

        end_t = t_num.get("end_tick_ms")
        onjobend_t = t_num.get("onjobend_tick_ms")
        released_t = t_num.get("released_tick_ms")
        if not (_is_finite_number(end_t) and _is_finite_number(onjobend_t) and _is_finite_number(released_t)):
            prf03_violations.append(
                f"step {step_id}: missing job lifecycle marks (end={end_t}, onjobend={onjobend_t}, released={released_t})"
            )
            return False
        if not (last_tick <= float(end_t) <= float(onjobend_t) <= float(released_t)):
            prf03_violations.append(
                f"step {step_id}: invalid job lifecycle order (last_tick={last_tick}, end={end_t}, onjobend={onjobend_t}, released={released_t})"
            )
            return False
        # Rows returned by every job_read, terminal ones included (r5
        # point 4), must not be dated after that read's core clock (+2).
        for _rc in w_info.get("reads_core", []):
            if not _is_finite_number(_rc.get("core_done_ms")):
                continue
            for _rr in _rc["rows"]:
                if _is_finite_number(_rr.get("tick_ms")) and float(_rr["tick_ms"]) > float(_rc["core_done_ms"]) + 2.0:
                    prf03_violations.append(
                        f"step {step_id}: window row tick_ms {_rr['tick_ms']:.1f} ahead of the core clock of its job_read "
                        f"(done_ms={_rc['core_done_ms']}); rows are not anchored to the core clock")
                    return False
                if _is_finite_number(_rr.get("frame")) and _is_finite_number(_rc.get("core_frame_done")) \
                        and float(_rc["core_frame_done"]) > 0 and float(_rr["frame"]) > float(_rc["core_frame_done"]) + 2.0:
                    prf03_violations.append(
                        f"step {step_id}: window row frame {_rr['frame']} ahead of the core clock of its job_read "
                        f"(frame_done={_rc['core_frame_done']}); rows are not anchored to the core clock")
                    return False
        return len(prf03_violations) == before and not w_info.get("warmup_missing")

    for w_info in all_windows:
        w_info["ok03"] = _check_window_prf03(w_info)

    # N1a (1-sample probe window) is a negative of the product audited by PRF-06 (brief section 6), not a PRF-03 window.

    prf03_violations.extend(dup_row_violations)
    steps_windows: dict[str, list[dict[str, Any]]] = {}
    for w_info in all_windows:
        steps_windows.setdefault(w_info["step_id"], []).append(w_info)
    valid_prf03_steps: set[str] = {s for s, ws in steps_windows.items() if all(w["ok03"] for w in ws)}
    if prf03_violations:
        checks["PRF-03"] = "fail"
        reasons.extend(f"PRF-03: {v}" for v in prf03_violations)
    elif valid_prf03_steps and valid_prf03_steps == set(steps_windows) and not prf03_technical and not prf03_missing and not technical_window_missing:
        checks["PRF-03"] = "pass"
    else:
        checks["PRF-03"] = "missing"
        if prf03_missing and any(w.get("core_missing") for w in all_windows):
            # Name the missing mark only when it is really missing (r7
            # point 3): a poll-cadence loss with start_tick_ms present
            # must not be labelled as its absence.
            reasons.append("PRF-03: core start_tick_ms missing from job_read (independent core source); warmup cannot be accredited (missing)")
    for w_info in all_windows:
        if w_info.get("poll_missing_reason"):
            reasons.append(w_info["poll_missing_reason"])

    # -----------------------------------------------------------------------
    # PRF-04: dual_source_fps_agreement
    # -----------------------------------------------------------------------
    step_fps_all: dict[str, list[dict[str, float]]] = {}

    for w_info in all_windows:
        step_id = w_info["step_id"]
        # Present rows are judged even in a technically-ended window (Claude 9);
        # only completeness (ok04) requires the done terminal.
        rows = w_info["rows"]
        # Guard against < 2 rows or zero span (S-perf brief Â§5 N13)
        if len(rows) < 2:
            continue
        if any(col not in r or not _is_finite_number(r[col]) for r in rows for col in ("tick_ms", "dtsum_ms", "frame", "avg_fps")):
            continue
        span_tick_ms = float(rows[-1]["tick_ms"]) - float(rows[0]["tick_ms"])
        if span_tick_ms <= 0.0:
            continue
        span_dtsum_ms = float(rows[-1]["dtsum_ms"]) - float(rows[0]["dtsum_ms"])
        delta_frames = float(int(rows[-1]["frame"]) - int(rows[0]["frame"]))
        if delta_frames <= 0.0:
            prf04_violations.append(f"step {step_id}: non-positive frame delta ({delta_frames})")
            continue

        fps_window_mean = sum(float(r["avg_fps"]) for r in rows) / float(len(rows))
        fps_frame_counter = delta_frames / (span_tick_ms / 1000.0)
        fps_roll5_min = _compute_roll5_min(rows)
        if fps_frame_counter <= 0.0 or fps_window_mean <= 0.0:
            prf04_violations.append(f"step {step_id}: non-positive FPS values")
            continue

        rel_diff_fps = abs(fps_window_mean - fps_frame_counter) / fps_frame_counter
        dtsum_drift = abs(span_dtsum_ms - span_tick_ms) / span_tick_ms

        # Independent core frame counter (Sol r2 BLOQ 1): frame_recv/frame_done/recv_ms/done_ms
        # come from the core's result body, not from the extension's rows. Contrast them, but
        # report the extension's own FPS disagreement first (its motive stays primary).
        core_viols: list[str] = []
        # Independent core source is mandatory (S5): without frame_recv, frame_done,
        # recv_ms and done_ms from the core, PRF-04 is missing, never pass.
        _all_core = [c for c in (w_info["inst"]["cps"] if w_info["inst"] is not None else [])
                     if all(_is_finite_number(c.get(k)) for k in ("core_frame_recv", "core_frame_done", "core_recv_ms", "core_done_ms"))]
        if len(_all_core) < 2:
            reasons.append(f"PRF-04: step {step_id}: independent core source missing (frame_recv/frame_done/recv_ms/done_ms)")
        core_cps = [c for c in (w_info["inst"]["cps"] if w_info["inst"] is not None else [])
                    if _is_finite_number(c.get("core_frame_done") or c.get("core_frame_recv"))]
        if len(core_cps) >= 2:
            cf0, cf1 = core_cps[0], core_cps[-1]
            # Core FPS is computed on the core clock (done_ms), not on declared ticks (Claude 2).
            cspan = (float(cf1["core_done_ms"]) - float(cf0["core_done_ms"])) if _is_finite_number(cf1.get("core_done_ms")) and _is_finite_number(cf0.get("core_done_ms")) else cf1["tick_ms"] - cf0["tick_ms"]
            if cspan > 0:
                core_fps = (float(cf1.get("core_frame_done") or cf1.get("core_frame_recv"))
                            - float(cf0.get("core_frame_done") or cf0.get("core_frame_recv"))) / (cspan / 1000.0)
                if core_fps <= 0 or abs(core_fps - fps_frame_counter) / fps_frame_counter > FPS_REL_TOL \
                        or abs(core_fps - fps_window_mean) / fps_window_mean > FPS_REL_TOL:
                    core_viols.append(
                        f"step {step_id}: core frame counter {core_fps:.2f} FPS disagrees with window rows "
                        f"(counter={fps_frame_counter:.2f}, mean={fps_window_mean:.2f})")
            for c in core_cps:
                pf = c.get("frame")
                lo_f, hi_f = c.get("core_frame_recv"), c.get("core_frame_done")
                if _is_finite_number(pf) and _is_finite_number(lo_f) and _is_finite_number(hi_f):
                    if float(pf) < float(lo_f) - 2 or float(pf) > float(hi_f) + 2:
                        core_viols.append(
                            f"step {step_id}: snapshot frame {pf} outside core frame range "
                            f"[{lo_f}, {hi_f}] at tick {c['tick_ms']:.0f} (core frame counter contradicts the rows)")
                        break

        # Harness clock (Sol r1 BLOQ 2): the interval is the one the core credited, anchored to the
        # measured window: first and last checkpoint of THIS window, with the harness instants
        # taken from the bridge's deliver/result events and the server ticks from the snapshots.
        # No checkpoints covering the window means no evidence -> not pass (missing), never skipped.
        h_drift = None
        cps = w_info["inst"]["cps"] if w_info["inst"] is not None else []
        if len(cps) >= 2:
            t0, t_end = float(rows[0]["tick_ms"]), float(rows[-1]["tick_ms"])
            c0, c1 = cps[0], cps[-1]
            if (
                c0["tick_ms"] <= t0 + CP_ANCHOR_TOL_MS
                and c1["tick_ms"] >= t_end - CP_ANCHOR_TOL_MS
                and c1["tick_ms"] > c0["tick_ms"]
            ):
                tick_span = c1["tick_ms"] - c0["tick_ms"]
                lo = (c1.get("h_lo", c1["h_ms"]) - c0.get("h_hi", c0["h_ms"]) - tick_span) / tick_span
                hi = (c1.get("h_hi", c1["h_ms"]) - c0.get("h_lo", c0["h_ms"]) - tick_span) / tick_span
                d_lo, d_hi = min(lo, hi), max(lo, hi)
                max_abs = max(abs(d_lo), abs(d_hi))
                min_abs = 0.0 if d_lo <= 0.0 <= d_hi else min(abs(d_lo), abs(d_hi))
                if max_abs <= HARNESS_DRIFT_TOL:
                    h_drift = max_abs
                elif min_abs > HARNESS_DRIFT_TOL:
                    h_drift = min_abs
                else:
                    h_drift = None  # transport uncertainty: drift unresolved -> missing, never fail

        info = {
            "fps_window_mean_raw": fps_window_mean,
            "fps_frame_counter_raw": fps_frame_counter,
            "fps_window_mean": round(fps_window_mean, 4),
            "fps_frame_counter": round(fps_frame_counter, 4),
            "fps_roll5_min": round(fps_roll5_min, 4),
            "fps_rel_diff": round(rel_diff_fps, 6),
            "dtsum_drift": round(dtsum_drift, 6),
            "h_ms_drift": None if h_drift is None else round(h_drift, 6),
        }
        w_info["fps"] = info
        step_fps_all.setdefault(step_id, []).append(info)

        step_failed_04 = bool(core_viols)
        if rel_diff_fps > FPS_REL_TOL:
            prf04_violations.append(
                f"step {step_id}: FPS disagreement {rel_diff_fps:.4f} > {FPS_REL_TOL} (mean={fps_window_mean:.2f}, counter={fps_frame_counter:.2f})"
            )
            step_failed_04 = True
        if dtsum_drift > DTSUM_DRIFT_TOL:
            prf04_violations.append(f"step {step_id}: dtsum drift {dtsum_drift:.4f} > {DTSUM_DRIFT_TOL}")
            step_failed_04 = True
        if h_drift is not None and h_drift > HARNESS_DRIFT_TOL:
            prf04_violations.append(f"step {step_id}: harness clock drift {h_drift:.4f} > {HARNESS_DRIFT_TOL}")
            step_failed_04 = True
        prf04_violations.extend(core_viols)

        if not step_failed_04 and h_drift is not None and len(_all_core) >= 2 and w_info["terminal_state"] == "done":
            w_info["ok04"] = True

    # Per step, the most conservative window (lowest mean) feeds the certified numbers.
    step_fps_metrics: dict[str, dict[str, float]] = {
        s: min(infos, key=lambda i: i["fps_window_mean_raw"]) for s, infos in step_fps_all.items()
    }
    if step_fps_metrics:
        metrics["step_fps"] = {
            s: {k: v for k, v in m.items() if not k.endswith("_raw")} for s, m in step_fps_metrics.items()
        }

    valid_prf04_steps: set[str] = {s for s, ws in steps_windows.items() if all(w["ok04"] for w in ws)}
    if prf04_violations:
        checks["PRF-04"] = "fail"
        reasons.extend(f"PRF-04: {v}" for v in prf04_violations)
    elif valid_prf04_steps and valid_prf04_steps == set(steps_windows) and not prf03_technical:
        # C14: one unresolved window keeps PRF-04 missing even if another step resolves.
        checks["PRF-04"] = "pass"
    else:
        checks["PRF-04"] = "missing"

    # -----------------------------------------------------------------------
    # PRF-02: step_loads_and_continuous_activity (one verdict per instance)
    # -----------------------------------------------------------------------
    actor_driver_missing = bool(
        technical_data and technical_data.get("reason") == "actor_driver_unavailable"
    ) or bool(act_technical) or _s3_addon_missing
    # Adapter seal identity (r4 point 2): when the manifest git_head is a
    # full commit, the certified seal is the one recomputed from the
    # adapter sources at that commit; unverifiable (no adapter there, or a
    # non-commit head in diag/retail) is missing, never pass.
    _gh = _manifest_git_head(part_path)
    _man_build = None
    try:
        _man2 = json.loads((part_path / "manifest.json").read_text(encoding="utf-8"))
        if isinstance(_man2, dict):
            _man_build = _man2.get("build") or (_man2.get("identity") or {}).get("build")
    except Exception:
        _man_build = None
    _adapter_expected: str | None = None
    _adapter_unverifiable = False
    if _man_build in ("diag", "retail") and _gh is not None and _PERF_GIT_HEAD_RE.match(_gh):
        _adapter_expected = _adapter_stamp_at_commit(_gh, repo_root)
        _adapter_unverifiable = _adapter_expected is None
    elif _gh is not None and _man_build in ("diag", "retail"):
        _adapter_unverifiable = True
    else:
        # Offline verifies the full commit exactly like retail first
        # (r6 point 7): a verifiable source at the manifest git_head is
        # tried whatever the build; the explicit synthetic stamp of the
        # manifest is only the fallback alternative.
        if _gh is not None and _PERF_GIT_HEAD_RE.match(_gh):
            _adapter_expected = _adapter_stamp_at_commit(_gh, repo_root)
        if _adapter_expected is None:
            _synth_stamp = None
            try:
                _synth_stamp = _man2.get("adapter_expected_stamp") if isinstance(_man2, dict) else None
            except Exception:
                _synth_stamp = None
            if isinstance(_synth_stamp, str) and re.fullmatch(r"[0-9a-f]{16}", _synth_stamp):
                _adapter_expected = _synth_stamp
        if _adapter_expected is None and any(STEP_SPEC[i["step"]]["actors_n"] > 0 for i in instances):
            _adapter_unverifiable = True
    if act_technical:
        reasons.append(f"PRF-02 technical: actor_driver_unavailable ({act_technical[0]})")

    _terminals_all = _emote_terminal_ticks(ops)
    _roam_series_all = _roam_dest_series(ops)
    for inst in sorted(instances, key=lambda i: STEP_ORDER.index(i["step"])):
        step_id = inst["step"]
        spec = STEP_SPEC[step_id]
        iv: list[str] = []  # this instance's violations
        # technical.json only marks what is ABSENT (C11/D3): present evidence is always
        # evaluated, so a present violation still fails PRF-02 (brief section 5: fail > missing).
        if spec["actors_n"] > 0 and actor_driver_missing:
            reasons.append(f"PRF-02 technical: actor_driver_unavailable on step {step_id!r}")

        apply_op = inst["apply"]
        if apply_op is None:
            if "perf_step_apply" in transport_failed_verbs:
                reasons.append(f"PRF-02 technical: perf_step_apply for step {step_id!r} lost or timed out")
            else:
                prf02_violations.append(f"step {step_id}: missing perf_step_apply")
            continue
        if apply_op["status"] != "done":
            if apply_op["reason"] in ("expansion_unavailable", "lease_expired") or apply_op["status"] in ("timeout", "lost"):
                actor_driver_missing = True
                reasons.append(f"PRF-02 technical: {apply_op['reason'] or apply_op['status']} on step {step_id!r}")
                continue
            prf02_violations.append(
                f"step {step_id}: perf_step_apply failed with {apply_op['status']}/{apply_op['reason']}"
            )
            continue

        ap_num = apply_op["payload"]["num"]
        req_num = apply_op["req"]["num"]

        for cat in ("objects", "infected", "animals", "actors"):
            exp_val = spec[f"{cat}_n"]
            # The order comes from the core's enq record, the observation from the peer's
            # *_alive_n reading; a missing observation is NOT replaced by the requested echo.
            req_val = req_num.get(f"{cat}_n")
            alive_val = ap_num.get(f"{cat}_alive_n")
            if req_val != exp_val or alive_val != exp_val:
                iv.append(f"step {step_id}: {cat} count mismatch (expected={exp_val}, req={req_val}, alive={alive_val})")
        for key, exp in (("roots_alive_n", spec["roots_n"]), ("children_alive_n", spec["children_n"]), ("entities_alive_n", spec["entities_n"])):
            if ap_num.get(key) != exp:
                iv.append(f"step {step_id}: {key}={ap_num.get(key)} != {exp}")
        if ap_num.get("director_allow_damage_b") != 0:
            iv.append(f"step {step_id}: director_allow_damage_b={ap_num.get('director_allow_damage_b')} != 0")

        # Check spawn flags (#11)
        if spec["objects_n"] > 0:
            flags_obj = int(ap_num.get("spawn_flags_obj_n", 0))
            if flags_obj != SPAWN_FLAGS_OBJ or (flags_obj & FORBIDDEN_SPAWN_FLAG) != 0:
                iv.append(f"step {step_id}: invalid spawn_flags_obj_n={flags_obj} (expected {SPAWN_FLAGS_OBJ})")
        if (spec["infected_n"] + spec["animals_n"] + spec["actors_n"]) > 0:
            flags_ai = int(ap_num.get("spawn_flags_ai_n", 0))
            if flags_ai != SPAWN_FLAGS_AI or (flags_ai & FORBIDDEN_SPAWN_FLAG) != 0:
                iv.append(f"step {step_id}: invalid spawn_flags_ai_n={flags_ai} (expected {SPAWN_FLAGS_AI})")

        # 1 Hz window rows: continuous per-second activity (Arbitraje N3 & N5), every window of the instance
        exp_roam_actors = (spec["actors_n"] + 1) // 2
        exp_emote_actors = spec["actors_n"] // 2
        exp_creatures = spec["infected_n"] + spec["animals_n"]
        for w_info in inst["windows"]:
            rows = w_info["rows"]
            # Continuous clap leaves a gap of up to 0.3 s per ~3 s cycle
            # (r8 point 6): a row without the clap is a deficit, and only
            # deficits accumulated inside a span of under 2500 ms of
            # tick_ms beyond the expected gesture actors fail.
            if exp_emote_actors > 0 and spec["k"] >= 1:
                _def: list[tuple[float, int, dict[str, Any]]] = []
                for _r in rows:
                    if all(c in _r and _is_finite_number(_r[c]) for c in ("seq_n", "tick_ms", "emote_active_actors_n", "emote_cb_cmd1101_actors_n")) and int(_r["seq_n"]) >= 1:
                        _d = exp_emote_actors - min(int(_r["emote_active_actors_n"]), int(_r["emote_cb_cmd1101_actors_n"]))
                        _def.append((float(_r["tick_ms"]), max(0, _d), _r))
                _cyc_ex = _excused_cycle_rows(_def, _emote_cycle_marks(ops))
                _def = [(t, max(0, d - _cyc_ex.get(i, 0)), rr) for i, (t, d, rr) in enumerate(_def)]
                _emote_bad = None
                for _i in range(len(_def)):
                    _tot = 0
                    for _j in range(_i, len(_def)):
                        if _def[_j][0] - _def[_i][0] >= 2500.0 - 1e-9:
                            break
                        _tot += _def[_j][1]
                    if _tot > exp_emote_actors:
                        _emote_bad = _def[_i][2]
                        break
                if _emote_bad is not None:
                    iv.append(
                        f"step {step_id}: seq={int(_emote_bad['seq_n'])} emote callback 1101 inactive (active={_emote_bad['emote_active_actors_n']}, cb1101={_emote_bad['emote_cb_cmd1101_actors_n']}, expected={exp_emote_actors})"
                    )
            for r_idx, r in enumerate(rows):
                if any(c not in r or not _is_finite_number(r[c]) for c in WINDOW_NCOL):
                    iv.append(f"step {step_id}: row[{r_idx}] missing activity columns")
                    break
                if int(r["alive_roots_n"]) != spec["roots_n"]:
                    iv.append(f"step {step_id}: row[{r_idx}] alive_roots_n={r['alive_roots_n']} != {spec['roots_n']}")
                    break
                if int(r["alive_wardrobe_n"]) != spec["children_n"]:
                    iv.append(f"step {step_id}: row[{r_idx}] alive_wardrobe_n={r['alive_wardrobe_n']} != {spec['children_n']}")
                    break
                seq_n = int(r["seq_n"])
                if seq_n >= 1 and spec["k"] >= 1:
                    if exp_roam_actors > 0 and (
                        float(r["roam_min_step_m"]) < ROAM_MIN_STEP_M - F32_TOL or float(r["roam_disp_step_m"]) < ROAM_MIN_STEP_M - F32_TOL
                    ):
                        iv.append(f"step {step_id}: seq={seq_n} roam_min_step_m={r['roam_min_step_m']} < {ROAM_MIN_STEP_M}")
                        break
                    if exp_creatures > 0 and (
                        int(r["creatures_moved_step_n"]) != exp_creatures
                        or float(r["creatures_min_step_m"]) < CREATURES_MIN_STEP_M - F32_TOL
                    ):
                        iv.append(
                            f"step {step_id}: seq={seq_n} creature step movement below minimum (moved={r['creatures_moved_step_n']}/{exp_creatures}, min_step={r['creatures_min_step_m']} < {CREATURES_MIN_STEP_M})"
                        )
                        break

        # Checkpoints (cp = 0..12): counts, identities and activity, bound to the window by server time
        w_last = inst["windows"][-1] if inst["windows"] else None
        full_window = w_last is not None and len(w_last["rows"]) >= EXPECTED_WINDOW_ROWS
        cps = inst["cps"]
        anchored = False
        t0 = t_end = 0.0
        if (
            w_last is not None
            and len(w_last["rows"]) >= 2
            and all(_is_finite_number(r.get("tick_ms")) for r in (w_last["rows"][0], w_last["rows"][-1]))
        ):
            t0, t_end = float(w_last["rows"][0]["tick_ms"]), float(w_last["rows"][-1]["tick_ms"])
            anchored = t_end > t0
        _window_technical = (w_last is not None and w_last.get("terminal_state") not in (None, "done")) or bool(transport_failures)
        if not cps:
            if full_window and not iv:
                iv.append(f"step {step_id}: missing perf_snap checkpoints (0/{EXPECTED_SNAP_CHECKPOINTS})")
        else:
            if len(cps) < EXPECTED_SNAP_CHECKPOINTS:
                if _window_technical:
                    # A lost checkpoint followed by the brief's abort is technical
                    # (Claude 8): completeness is missing, present evidence still judged.
                    inst["completeness_missing"] = True
                    reasons.append(f"PRF-02 technical: step {step_id}: insufficient perf_snap checkpoints ({len(cps)} < {EXPECTED_SNAP_CHECKPOINTS}) in a technically-ended window")
                else:
                    iv.append(f"step {step_id}: insufficient perf_snap checkpoints ({len(cps)} < {EXPECTED_SNAP_CHECKPOINTS})")
            if anchored:
                if _window_technical and len(cps) < EXPECTED_SNAP_CHECKPOINTS:
                    inst["completeness_missing"] = True
                _cp_viol, _cp_cadence_missing = _cp_time_violations(cps, t0, t_end, technical=bool(_window_technical))
                iv.extend(f"step {step_id}: {v}" for v in _cp_viol)
                if _cp_cadence_missing:
                    # Cadence loss is missing, never a violation (r7 point 5).
                    inst["completeness_missing"] = True
                    _cgaps = [b["tick_ms"] - a["tick_ms"] for a, b in zip(cps, cps[1:])]
                    reasons.append(
                        f"PRF-02: step {step_id}: checkpoint cadence does not accredit motion: "
                        f"checkpoint tick_ms spacing outside [{CP_GAP_MIN_MS:.0f}, {CP_GAP_MAX_MS:.0f}] ms "
                        f"(min={min(_cgaps):.0f}, max={max(_cgaps):.0f}) (missing)")
            else:
                iv.append(f"step {step_id}: checkpoints cannot be anchored to a measured window (no usable window rows)")
            cp_bad = False
            for cp_idx, cp in enumerate(cps):
                # Checkpoint tick contrasted with the core clock (Sol 5/Claude 2):
                # tick_ms must lie in the core [recv_ms, done_ms] of its own result.
                if _is_finite_number(cp.get("core_recv_ms")) and _is_finite_number(cp.get("core_done_ms")):
                    if not (float(cp["core_recv_ms"]) - 2.0 <= cp["tick_ms"] <= float(cp["core_done_ms"]) + 2.0):
                        iv.append(f"step {step_id} cp={cp_idx}: checkpoint tick_ms {cp['tick_ms']:.1f} outside core interval [{cp['core_recv_ms']}, {cp['core_done_ms']}] (core clock contradicts the declared tick)")
                        cp_bad = True
                else:
                    inst["completeness_missing"] = True
                    reasons.append(f"PRF-02: step {step_id} cp={cp_idx}: checkpoint has no core recv_ms/done_ms stamp (missing)")
                # Same page assembler contract as PRF-06 (C9): consecutive 0..pages_n-1.
                if cp.get("pages_seen", {0}) != set(range(cp.get("pages_expected", 1))):
                    iv.append(f"step {step_id} cp={cp_idx}: paginated snapshot incomplete (pages {sorted(cp.get('pages_seen', []))} of {cp.get('pages_expected')})")
                    cp_bad = True
                cp_num = cp["num"]
                if cp_num.get("director_allow_damage_b") != 0:
                    iv.append(f"step {step_id} cp={cp_idx}: director_allow_damage_b != 0")
                    cp_bad = True
                if cp_num.get("roots_alive_n") != spec["roots_n"]:
                    iv.append(f"step {step_id} cp={cp_idx}: roots_alive_n={cp_num.get('roots_alive_n')} != {spec['roots_n']}")
                    cp_bad = True
                if cp_num.get("children_alive_n") != spec["children_n"]:
                    iv.append(f"step {step_id} cp={cp_idx}: children_alive_n={cp_num.get('children_alive_n')} != {spec['children_n']}")
                    cp_bad = True
                if cp_num.get("census_foreign_n", 0) != 0:
                    iv.append(f"step {step_id} cp={cp_idx}: unexpected foreign entity in census ({cp_num.get('census_foreign_n')})")
                    cp_bad = True
                row_viol = _cp_rows_violations(spec, cp_idx, cp)
                if row_viol:
                    iv.extend(f"step {step_id} {v}" for v in row_viol)
                    cp_bad = True
                if cp_bad:
                    break
            if (
                not cp_bad
                and not iv
                and spec["k"] >= 1
                and len(cps) >= EXPECTED_SNAP_CHECKPOINTS
                and anchored
            ):
                _act_v, _act_unres = _cp_activity_violations(step_id, spec, cps, t0, t_end, w_last["rows"] if w_last else None, terminals=_terminals_all, roam_series=_roam_series_all)
                iv.extend(_act_v)
                if _act_unres:
                    inst["emote_unresolved"] = True
                    if not _act_v:
                        if isinstance(_act_unres, str):
                            reasons.append(f"PRF-02: {_act_unres} (missing, never pass)")
                        else:
                            reasons.append(f"PRF-02: step {step_id}: emote completions ambiguous between checkpoints (missing, never pass)")
            # Geometry is judged after activity so an activity violation keeps its own motive
            for cp_idx, cp in enumerate(cps):
                if any(c not in r or not _is_finite_number(r[c]) for r in cp["rows"] for c in SNAP_NCOL):
                    continue
                geo = _cp_geometry_violations(spec, cp_idx, cp)
                if geo:
                    iv.extend(f"step {step_id} {v}" for v in geo)
                    break

        # Actor driving is credited ONLY by the S3 adapter verbs (D2): act_behaviour_run
        # and act_emote_run (S3 brief:115-118); act_drive does not exist in S3 and
        # act_observe never drives. Every actor of the step needs its own order, and
        # that order must cover the window of the step.
        def _is_driving(a: dict[str, Any]) -> bool:
            if a["status"] != "done":
                return False
            if a["verb"] not in ("act_behaviour_run", "act_emote_run"):
                return False
            rs = a["req"]["str"]
            if not rs.get("actor_id"):
                return False
            if a["verb"] == "act_behaviour_run" and rs.get("mode") not in ("ROAM", "LOOP"):
                return False
            if a["verb"] == "act_emote_run" and rs.get("emote_key") != "clap":
                return False
            # Coverage (D2, Sol 4/Claude 3): concrete actor, own job
            # (resource actor:<id>, state running), issued before the first
            # checkpoint, never stopped/freed before the last checkpoint, and
            # still covering at a post-window read (running, or a terminal
            # whose end_tick_ms reaches t_end). Orders after the window or
            # stopped/freed before it do not drive anyone during the window.
            _job = a["payload"]["str"].get("job")
            if not _job or a["payload"]["str"].get("resource") != f"actor:{rs['actor_id']}":
                return False
            if a["payload"]["str"].get("state") not in (None, "running"):
                return False
            _snap_idx = [s["idx"] for s in inst["snaps"]]
            if not _snap_idx or a["idx"] > min(_snap_idx):
                return False
            _last_snap = max(_snap_idx)
            if job_stop_idx.get(_job, 10**18) <= _last_snap or job_free_idx.get(_job, 10**18) <= _last_snap:
                return False
            _post = [r for r in job_reads_by_id.get(_job, []) if r["idx"] > _last_snap]
            if not _post:
                return False
            for _r in _post:
                _st = _r["payload"]["str"].get("state")
                if _st == "running":
                    return True
                if _st in TERMINAL_STATES and _is_finite_number(_r["payload"]["num"].get("end_tick_ms")) \
                        and float(_r["payload"]["num"]["end_tick_ms"]) >= t_end - 1e-9:
                    return True
            return False

        acts_ok = True
        if spec["actors_n"] > 0 and not iv and full_window:
            # Linkage (r5b): every driven actor_id must be an actor of this
            # step's scene, proven by its own act_observe row against the
            # cp0 checkpoint census (actors in entity_idx order, roam on
            # even ordinals, emote on odd, classes Mirek/Eva respectively).
            # One job driving several actors is a present fabrication: fail.
            _census_actors: list[dict[str, Any]] = []
            if cps:
                _census_actors = sorted(
                    (r for r in cps[0]["rows"] if int(r["kind_code_n"]) == 4),
                    key=lambda r: int(r["entity_idx_n"]))
            # Linkage (r5b, brief D2 amendment 2026-11-17): every driven
            # actor_id needs its OWN act_observe row, coherent with a cp0
            # census actor by position (roam tolerance) and real_class
            # (Mirek on even census ordinals, Eva on odd). No id is linked
            # by the census or by elimination, and no a0..aN-1 naming is
            # imposed. An observed id far from every census actor, or with
            # contradictory class/role, fails; two observations of one id
            # with different identities fail; a driven id absent from
            # observations that cover the whole census is not an actor of
            # the scene (fail); a driven id without its own row while the
            # census is not fully covered stays missing.
            # Linkage (r6, brief amendment of 2026-11-22, :362): each row
            # of a DRIVEN id is judged at its own position against the
            # DECLARED zone of an actor: roam (even) = patrol square of
            # 6.0 m per side around spawn_pos_actor(a); emote (odd) =
            # the point; both plus a 1.0 m margin. The class must be
            # exactly the declared one. Never cp0, never the census.
            def _seal_ok(a: dict[str, Any]) -> bool:
                if int(a["payload"]["num"].get("backend_available_b", 0)) != 1:
                    return False
                _ver = a["payload"]["str"].get("adapter_ver") or ""
                if _adapter_unverifiable:
                    return False
                if _adapter_expected is not None:
                    return _ver == "dsbx-qa-exp1+" + _adapter_expected
                return bool(ADAPTER_VER_RE.match(_ver))

            def _observe_certified(a: dict[str, Any]) -> bool:
                # Only a certified act_observe with the S3 scol
                # (actor_id, real_class, slot_name, item_class) anchors.
                if a["verb"] != "act_observe" or a["status"] != "done" or not _seal_ok(a):
                    return False
                if set(a["payload"].get("scol") or []) != {"actor_id", "real_class", "slot_name", "item_class"}:
                    return False
                return {"x_m", "z_m"} <= set(a["payload"].get("ncol") or [])

            _candidates = [a for a in inst["acts"] if a["status"] == "done"
                           and a["verb"] in ("act_behaviour_run", "act_emote_run")
                           and a["req"]["str"].get("actor_id")]
            _driven_ids = {a["req"]["str"]["actor_id"] for a in _candidates}
            _declared_cls = {a: ("eAI_SurvivorM_Mirek" if a % 2 == 0 else "eAI_SurvivorF_Eva")
                             for a in range(spec["actors_n"])}

            def _zone_of(_a: int) -> tuple[float, float, float, float]:
                _ax, _ay, _az = spawn_pos_actor(_a)
                _r = (ROAM_SQUARE_RADIUS_M if _a % 2 == 0 else 0.0) + 1.0
                return (_ax - _r, _ax + _r, _az - _r, _az + _r)

            def _zone_dist(_pt: tuple[float, float], _a: int) -> float:
                _b = _zone_of(_a)
                return _point_to_box_dist_xz(_pt, _b[0], _b[1], _b[2], _b[3])

            _census_verb: dict[int, str] = {
                _a: ("act_behaviour_run" if _a % 2 == 0 else "act_emote_run")
                for _a in range(spec["actors_n"])}
            _observe_link: dict[str, int] = {}
            _nondriven_link: dict[str, int] = {}
            _observe_failed: set[str] = set()
            _link_unresolved = False
            for a in inst["acts"]:
                if not _observe_certified(a):
                    continue
                for _row in a["payload"]["rows"]:
                    _aid = _row.get("actor_id")
                    if not isinstance(_aid, str) or not _aid or _aid in _observe_failed:
                        continue
                    _is_driven = _aid in _driven_ids
                    if not (_is_finite_number(_row.get("x_m")) and _is_finite_number(_row.get("z_m"))):
                        if _is_driven:
                            _link_unresolved = True
                        continue
                    _pt = (float(_row["x_m"]), float(_row["z_m"]))
                    if "real_class" not in _row or not str(_row.get("real_class") or "").strip():
                        # No class, no identity anchor: missing, never pass.
                        if _is_driven:
                            _link_unresolved = True
                        continue
                    _rc = str(_row["real_class"])
                    _inside = [_a for _a in range(spec["actors_n"]) if _zone_dist(_pt, _a) <= 1e-9]
                    if _inside:
                        _a0 = _inside[0]
                        if _rc != _declared_cls[_a0]:
                            if _is_driven:
                                iv.append(f"step {step_id}: observed actor_id {_aid!r} real_class {_rc!r} contradicts census actor {_a0} ({_declared_cls[_a0]}); far from every census actor of its class")
                                _observe_failed.add(_aid)
                            continue
                        if _is_driven:
                            if _aid in _observe_link and _observe_link[_aid] != _a0:
                                iv.append(f"step {step_id}: actor_id {_aid!r} is observed with two different identities (census actors {_observe_link[_aid]} and {_a0}); one id, one actor")
                                _observe_failed.add(_aid)
                                continue
                            _other = [k for k, v in _observe_link.items() if v == _a0 and k != _aid]
                            if _other:
                                iv.append(f"step {step_id}: observed actor_ids {sorted(_observe_link)} and {_aid!r} translate to the same census actor {_a0}; bijection required")
                                _observe_failed.add(_aid)
                                continue
                            _observe_link[_aid] = _a0
                        else:
                            _nondriven_link[_aid] = _a0
                        continue
                    # Outside every declared zone.
                    if not _is_driven:
                        continue  # not judged by itself (Sol 2 / brief:387)
                    if _rc not in _declared_cls.values():
                        iv.append(f"step {step_id}: observed actor_id {_aid!r} real_class {_rc!r} is not a declared actor class; far from every census actor of the step")
                        _observe_failed.add(_aid)
                        continue
                    _same = [_a for _a, _c in _declared_cls.items() if _c == _rc]
                    _dmin = min(_zone_dist(_pt, _a) for _a in _same)
                    if _dmin >= 5.0 - 1e-9:
                        iv.append(f"step {step_id}: observed actor_id {_aid!r} is far from every census actor of the step ({_dmin:.1f} m from the nearest declared zone of its class)")
                        _observe_failed.add(_aid)
                    else:
                        # Band of 5.0 m around a zone of its class: the
                        # brief does not fix this case; an honest runner
                        # may have strayed: missing, never fail.
                        _link_unresolved = True
            _job_actors: dict[str, set[str]] = {}
            for a in _candidates:
                _aid = a["req"]["str"]["actor_id"]
                if _aid in _observe_link:
                    _exp_verb = _census_verb.get(_observe_link[_aid])
                    if _exp_verb and _exp_verb != a["verb"]:
                        iv.append(f"step {step_id}: actor_id {_aid!r} is observed in the other role ({_exp_verb}), not {a['verb']}")
                _j = a["payload"]["str"].get("job")
                if _j:
                    _job_actors.setdefault(_j, set()).add(_aid)
            # A non-driven id landing in the zone of an actor that
            # already has a driven id is two identities for one actor:
            # missing (r6 point 1), never a pass.
            for _aid, _a0 in _nondriven_link.items():
                if _a0 in _observe_link.values():
                    _link_unresolved = True
            if not iv:
                _covered = set(_observe_link.values()) | set(_nondriven_link.values())
                _unobserved = _driven_ids - set(_observe_link)
                if _unobserved:
                    if _covered == set(range(spec["actors_n"])):
                        for _aid in sorted(_unobserved):
                            iv.append(f"step {step_id}: driven actor_id {_aid!r} is absent from act_observe rows covering every census actor of the step; not an actor of the scene")
                    else:
                        _link_unresolved = True
            if _link_unresolved:
                acts_ok = False
                reasons.append(f"PRF-02 technical: actor_driver_unavailable: actor linkage unresolved for step {step_id!r} (driven ids without a zone/class link at the row instant; no census linkage)")
            for _j, _aids in sorted(_job_actors.items()):
                if len(_aids) > 1:
                    iv.append(f"step {step_id}: one S3 job {_j!r} drives several actors {sorted(_aids)}; each actor needs its own job")
            # A chain of FINITE gestures accredits its actor (r7 point
            # 6): S3 offers one finite gesture per request (S3:139) and
            # S-perf asks for it repeated. A sequence of
            # act_emote_run(clap, normal) orders on the SAME actor, each
            # with its own observed terminal read and liberation, whose
            # observed [start, end] intervals cover every checkpoint
            # tick (within half the checkpoint spacing), drives that
            # actor for the window -- no single job has to span cp0 to
            # the last checkpoint.
            def _emote_sequence_ids() -> set[str]:
                _by_actor: dict[str, list[dict[str, Any]]] = {}
                for a in inst["acts"]:
                    if a["verb"] != "act_emote_run" or a["status"] != "done":
                        continue
                    if a["req"]["str"].get("emote_key") != "clap":
                        continue
                    if a["req"]["str"].get("test_case") not in (None, "normal"):
                        continue
                    _aid = a["req"]["str"].get("actor_id")
                    _job = a["payload"]["str"].get("job")
                    if not _aid or not _job or a["payload"]["str"].get("resource") != f"actor:{_aid}":
                        continue
                    if a["payload"]["str"].get("state") not in (None, "running"):
                        continue
                    _start = a.get("core_recv_ms") if _is_finite_number(a.get("core_recv_ms")) else a.get("core_done_ms")
                    if not _is_finite_number(_start):
                        continue
                    _term = None
                    for _r in job_reads_by_id.get(_job, []):
                        if _r["payload"]["str"].get("state") in TERMINAL_STATES and _r["idx"] > a["idx"]:
                            _term = _r
                            break
                    if _term is None:
                        continue
                    _end_v = _term["payload"]["num"].get("end_tick_ms")
                    _end = float(_end_v) if _is_finite_number(_end_v) else _term.get("core_done_ms")
                    if not _is_finite_number(_end):
                        continue
                    if job_free_idx.get(_job, -1) <= _term["idx"]:
                        continue  # no observed liberation of this finite job
                    _by_actor.setdefault(_aid, []).append(
                        {"start": float(_start), "end": float(_end), "idx": a["idx"]})
                _ok: set[str] = set()
                _cp_ticks = [c["tick_ms"] for c in cps]
                if not _cp_ticks:
                    return _ok
                _tol = 2500.0  # half the ~5 s checkpoint spacing
                for _aid, _ivs in _by_actor.items():
                    if len(_ivs) < 2:
                        continue
                    _ivs.sort(key=lambda d: (d["start"], d["idx"]))
                    if all(any(iv["start"] - _tol <= _t <= iv["end"] + _tol for iv in _ivs)
                           for _t in _cp_ticks):
                        _ok.add(_aid)
                return _ok

            _roam_ids = {a["req"]["str"]["actor_id"] for a in inst["acts"] if _is_driving(a) and a["verb"] == "act_behaviour_run"}
            _emote_ids = {a["req"]["str"]["actor_id"] for a in inst["acts"] if _is_driving(a) and a["verb"] == "act_emote_run"}
            _emote_ids |= _emote_sequence_ids()

            _observe_ok = any(_observe_certified(a) for a in inst["acts"])
            if _adapter_unverifiable:
                reasons.append(f"PRF-02 technical: actor_driver_unavailable: adapter seal cannot be verified at git_head {_gh!r} (no adapter sources there)")
            if len(_roam_ids) < exp_roam_actors or len(_emote_ids) < exp_emote_actors or not _observe_ok:
                acts_ok = False
                reasons.append(
                    f"PRF-02 technical: actor_driver_unavailable: S3 adapter driving incomplete for step {step_id!r} "
                    f"(act_behaviour_run actors={sorted(_roam_ids)} of {exp_roam_actors}, act_emote_run(clap) actors={sorted(_emote_ids)} of {exp_emote_actors}, certified act_observe={_observe_ok})"
                )

        prf02_violations.extend(iv)
        inst["ok02"] = not iv and full_window and acts_ok and not inst.get("emote_unresolved") and not inst.get("completeness_missing") and not (spec["actors_n"] > 0 and actor_driver_missing)

    steps_instances: dict[str, list[dict[str, Any]]] = {}
    for inst in instances:
        steps_instances.setdefault(inst["step"], []).append(inst)
    valid_prf02_steps: set[str] = {
        s for s, ins in steps_instances.items() if all(i["ok02"] for i in ins)
    }
    acts_missing_somewhere = any(
        r.startswith("PRF-02 technical: actor_driver_unavailable") for r in reasons
    )
    if prf02_violations:
        checks["PRF-02"] = "fail"
        reasons.extend(f"PRF-02: {v}" for v in prf02_violations)
    elif valid_prf02_steps and valid_prf02_steps == set(steps_instances) and not actor_driver_missing and not technical_window_missing and not acts_missing_somewhere:
        # An unresolved step (ambiguous emote attribution, missing driver) keeps
        # PRF-02 missing even when another step resolves (never pass).
        checks["PRF-02"] = "pass"
    else:
        checks["PRF-02"] = "missing"

    # -----------------------------------------------------------------------
    # PRF-05: floor_and_combined_budget_derivation
    # -----------------------------------------------------------------------
    cap_spec: dict[str, int] | None = None
    certified_step_id: str | None = None
    if prf03_technical:
        checks["PRF-05"] = "missing"
    else:
        # The approved floor (#28, Q9) applies to fps_window_mean ONLY, unrounded, and only once the
        # dual-source agreement of that step was validated (Sol r1 BLOQ 8): the independent counter
        # is not a second floor.
        for mandatory_step in ("base", "fixture"):
            if mandatory_step in step_fps_metrics and mandatory_step in valid_prf04_steps:
                m_fps = step_fps_metrics[mandatory_step]["fps_window_mean_raw"]
                if m_fps <= FLOOR_FPS:
                    prf05_violations.append(
                        f"step {mandatory_step} below floor (fps_window_mean {m_fps:.4f} <= {FLOOR_FPS} FPS)"
                    )

        steps_up_to_k_valid = {}
        for s_name in ("fixture", "inc1", "inc2"):
            steps_up_to_k_valid[s_name] = (
                s_name in valid_prf02_steps
                and s_name in valid_prf03_steps
                and s_name in valid_prf04_steps
                and s_name in step_fps_metrics
                and step_fps_metrics[s_name]["fps_window_mean_raw"] > FLOOR_FPS
            )

        # Brief Â§5 PRF-05: k* is derived "con los 4 escalones validos en PRF-01..PRF-04"
        all_four_valid = all(
            s_name in valid_prf02_steps
            and s_name in valid_prf03_steps
            and s_name in valid_prf04_steps
            and s_name in step_fps_metrics
            for s_name in STEP_ORDER
        )

        if not prf05_violations and checks["PRF-01"] == "pass" and all_four_valid:
            k_star = 0
            for s_name in ("fixture", "inc1", "inc2"):
                if steps_up_to_k_valid.get(s_name, False):
                    k_star = STEP_SPEC[s_name]["k"]
                else:
                    break

            if k_star < 1:
                prf05_violations.append("no load step >= fixture met the > 35.0 FPS floor")
            else:
                certified_step_id = {1: "fixture", 2: "inc1", 3: "inc2"}[k_star]
                cap_spec = STEP_SPEC[certified_step_id]

                cap_accepted = False
                for bop in budget_check_ops:
                    req_num = bop["req"]["num"]
                    req_str = bop["req"]["str"]
                    if req_str.get("expected_modset_sig", canonical_modset_sig) != canonical_modset_sig:
                        continue
                    _cand_at_cap = (
                        int(req_num.get("cand_objects_n", -1)) == cap_spec["objects_n"]
                        and int(req_num.get("cand_infected_n", -1)) == cap_spec["infected_n"]
                        and int(req_num.get("cand_animals_n", -1)) == cap_spec["animals_n"]
                        and int(req_num.get("cand_actors_n", -1)) == cap_spec["actors_n"]
                        and int(req_num.get("cand_wardrobe_max_per_actor_n", -1)) == cap_spec["wardrobe_per_actor_n"]
                        and int(req_num.get("cand_wardrobe_total_n", -1)) == cap_spec["children_n"]
                        and int(req_num.get("cand_extra_children_n", -1)) == 0
                    )
                    _max_expect = {
                        "max_objects_n": cap_spec["objects_n"], "max_infected_n": cap_spec["infected_n"],
                        "max_animals_n": cap_spec["animals_n"], "max_actors_n": cap_spec["actors_n"],
                        "max_wardrobe_per_actor_n": cap_spec["wardrobe_per_actor_n"],
                        "max_children_n": cap_spec["children_n"],
                        "max_combined_roots_n": cap_spec["roots_n"],
                        "max_combined_entities_n": cap_spec["entities_n"],
                    }
                    _bad_max = [k for k, v in _max_expect.items() if int(req_num.get(k, -1)) != v]
                    if _cand_at_cap and _bad_max and bop["status"] == "done":
                        prf05_violations.append(
                            f"op {bop['op_id']}: budget_at_cap tops do not match the certified cap: "
                            + ", ".join(f"{k}={req_num.get(k)} != {_max_expect[k]}" for k in _bad_max)
                        )
                    if _cand_at_cap and not _bad_max:
                        if bop["status"] == "done":
                            bp_str = bop["payload"]["str"]
                            bp_num = bop["payload"]["num"]
                            if (
                                bp_str.get("budget_status") == "accepted"
                                and bp_str.get("violation_path", "") == ""
                                and int(bp_num.get("spawned_orders_n", -1)) == 0
                                and int(bp_num.get("headroom_roots_n", -1)) == 0
                                and int(bp_num.get("headroom_entities_n", -1)) == 0
                            ):
                                cap_accepted = True
                            else:
                                prf05_violations.append(f"op {bop['op_id']}: budget_at_cap invalid done payload")
                        else:
                            prf05_violations.append(f"op {bop['op_id']}: budget_at_cap rejected ({bop['reason']})")

                if not cap_accepted and not prf05_violations:
                    prf05_violations.append(
                        f"missing accepted perf_budget_check at certified cap {certified_step_id!r} (k*={k_star})"
                    )

                if not prf05_violations:
                    c_fps_info = step_fps_metrics[certified_step_id]
                    metrics["certified_budget"] = {
                        "certified_step_id": certified_step_id,
                        "certified_step_index": k_star,
                        "floor_fps": FLOOR_FPS,
                        "certified_window_mean_fps": c_fps_info["fps_window_mean"],
                        "certified_frame_counter_fps": c_fps_info["fps_frame_counter"],
                        "certified_roll5_min_fps": c_fps_info["fps_roll5_min"],
                        "max_objects_n": cap_spec["objects_n"],
                        "max_infected_n": cap_spec["infected_n"],
                        "max_animals_n": cap_spec["animals_n"],
                        "max_actors_n": cap_spec["actors_n"],
                        "max_wardrobe_per_actor_n": cap_spec["wardrobe_per_actor_n"],
                        "max_combined_roots_n": cap_spec["roots_n"],
                        "max_children_n": cap_spec["children_n"],
                        "max_combined_entities_n": cap_spec["entities_n"],
                        "modset_sig": canonical_modset_sig,
                        "measured_profile": {
                            "world": canonical_world,
                            "center_x_m": CENTER_POS[0],
                            "center_z_m": CENTER_POS[2],
                            "director_x_m": DIRECTOR_POS[0],
                            "director_z_m": DIRECTOR_POS[2],
                            "clear_radius_m": CLEAR_RADIUS_M,
                            "classes": _measured_classes_from_observed(
                                modset_fixture.get("required_classes") or {},
                                set().union(
                                    *(
                                        set(_class_tokens_from_csv(pf["req"]["str"].get("required_classes_csv") or ""))
                                        for pf in preflight_done_ops
                                    )
                                ) if preflight_done_ops else set(),
                            ),
                            "spawn_flags": {
                                "object_flags": SPAWN_FLAGS_OBJ,
                                "ai_flags": SPAWN_FLAGS_AI,
                            },
                            # Exported only because the S3 adapter orders were evidenced (PRF-02, BLOQ 13)
                            "ai_regime": "s3_adapter_roam_6m_emote_clap_1101_creature_sway_1p5m",
                        },
                    }

        if prf05_violations:
            checks["PRF-05"] = "fail"
            reasons.extend(f"PRF-05: {v}" for v in prf05_violations)
        elif "certified_budget" in metrics:
            checks["PRF-05"] = "pass"
        else:
            checks["PRF-05"] = "missing"

    # -----------------------------------------------------------------------
    # PRF-06: negative_guards_and_clean_teardown
    # -----------------------------------------------------------------------
    # 1. Every perf_budget_check: the verdict must follow the request itself ...
    for bop in budget_check_ops:
        req_str = bop["req"]["str"]
        req_num = bop["req"]["num"]
        exp_sig = req_str.get("expected_modset_sig", _target_modset_sig)
        if exp_sig not in (canonical_modset_sig, _target_modset_sig):
            if bop["status"] == "rejected" and bop["reason"] == "modset_mismatch":
                n1b_modset_rejects.append(bop)
            else:
                prf06_violations.append(
                    f"op {bop['op_id']}: perf_budget_check with mismatched modset_sig did not reject with modset_mismatch"
                )
            continue

        expected_violation = _check_budget_violation_path(req_num)
        if expected_violation is not None:
            if bop["status"] != "rejected":
                prf06_violations.append(
                    f"op {bop['op_id']}: excess budget candidate ({expected_violation}) was not rejected (status={bop['status']!r})"
                )
            elif bop["reason"] != expected_violation:
                prf06_violations.append(
                    f"op {bop['op_id']}: expected reason {expected_violation!r}, got {bop['reason']!r}"
                )

    # ... and each of the 8 N5 stimuli must be isolated AGAINST THE CERTIFIED BUDGET (BLOQ 10):
    # a rejection obtained with the limits of another step does not credit the guard.
    anchored_n5: set[str] = set()
    if cap_spec is not None:
        for reason in N5_REQUIRED_REASONS:
            why_not = []
            for bop in budget_check_ops:
                if bop["req"]["str"].get("expected_modset_sig", canonical_modset_sig) != canonical_modset_sig:
                    continue
                if bop["status"] != "rejected" or bop["reason"] != reason:
                    continue
                miss = n5_stimulus_matches(reason, bop["req"]["num"], cap_spec)
                if miss is None:
                    anchored_n5.add(reason)
                    break
                why_not.append(miss)
            if reason not in anchored_n5 and why_not:
                reasons.append(
                    f"PRF-06: N5 {reason} not anchored to the certified budget {certified_step_id!r}: {why_not[0]}"
                )
    all_n5_present = all(r in anchored_n5 for r in N5_REQUIRED_REASONS)

    # 2. N2 (client role rejection on perf_snap or any perf_* verb)
    n2_client_rejects = [
        op
        for op in ops
        if op["peer"] == "client"
        and op["verb"] in PERF_VERBS
        and op["status"] == "rejected"
        and op["reason"] == "wrong_role:client"
    ]
    for op in ops:
        if op["peer"] == "client" and op["verb"] in PERF_VERBS:
            if op["status"] != "rejected" or op["reason"] != "wrong_role:client":
                # status == "done" already fails PRF-01; any wrong rejection reason fails PRF-06
                if op["status"] != "done":
                    prf06_violations.append(
                        f"op {op['op_id']}: client {op['verb']} expected rejected/wrong_role:client, got {op['status']}/{op['reason']}"
                    )

    # 3. N1a (1-sample window probe rejected as insufficient_samples and freed)
    n1a_valid = False
    for nw in n1a_brief_windows:
        t_num = nw["terminal_num"]
        r_tot = int(t_num.get("rows_total_n", len(nw["rows"])))
        if nw["terminal_state"] == "done" and r_tot == 1 and len(nw["rows"]) == 1:
            if not nw["freed"]:
                prf06_violations.append(f"op {nw['op_id']}: N1a 1-row job {nw['job_id']!r} was not freed with job_free")
            else:
                n1a_valid = True
        else:
            prf06_violations.append(
                f"op {nw['op_id']}: N1a expected done with 1 row, got state={nw['terminal_state']!r} rows={r_tot}"
            )

    # 4. N1b (modset_mismatch rejection in BOTH variants, each with its stimulus: C5)
    # The stimulus is an expected sig explicitly different from the ACTIVE
    # profile at that moment (r8 point 4): the last done preflight before
    # it, or the canonical sig if there is none. The canonical sig is a
    # valid stimulus while the reduced profile is active. A first
    # preflight rejected before any done, with a reduced peer shown only
    # afterwards, is profile discovery, not N1b and not a violation.
    _first_done_pf_idx = min((op["idx"] for op in preflight_done_ops), default=None)

    def _is_discovery(op: dict[str, Any]) -> bool:
        return bool(_s3_addon_missing and not any(
            _pf["idx"] < op["idx"] for _pf in preflight_done_ops))

    _n1b_preflight = [
        op for op in preflight_rejected_ops
        if op["reason"] == "modset_mismatch"
        and not _is_discovery(op)
        and op["req"]["str"].get("expected_modset_sig") is not None
        and op["req"]["str"].get("expected_modset_sig") != _active_sig_at(op["idx"])
    ]
    for op in preflight_rejected_ops:
        if op["reason"] != "modset_mismatch":
            continue
        if _is_discovery(op):
            continue  # coherent reduced profile discovery (r7 point 4)
        _exp_sig = op["req"]["str"].get("expected_modset_sig")
        if _exp_sig is None or _exp_sig == _active_sig_at(op["idx"]):
            prf06_violations.append(
                f"op {op['op_id']}: N1b preflight modset_mismatch rejection without its stimulus (canonical expected_modset_sig)")
    _n1b_window = [op for op in n1b_modset_rejects if op["verb"] == "perf_window_start"]
    n1b_valid = bool(_n1b_window) and bool(_n1b_preflight)

    # 5. N4 (area_not_clear): mandatory (Sol r1 BLOQ 9). Stimulus = a canonical preflight (same
    # world, seal, centre and radius as the honest one) so the rejection is about the area and not
    # about the request; the rejection is exact; zero effects is evidenced by the N1-N5 census
    # invariance below, which this rejection must sit inside.
    n4_rejects = [
        op
        for op in preflight_rejected_ops
        if op["reason"] == "area_not_clear" or op["reason"].startswith("area_not_clear:")
    ]
    n4_canonical: list[dict[str, Any]] = []
    for op in n4_rejects:
        rs, rn = op["req"]["str"], op["req"]["num"]
        if (
            rs.get("expected_world") == canonical_world
            and rs.get("expected_modset_sig") == canonical_modset_sig
            and _is_finite_number(rn.get("center_x_m"))
            and _is_finite_number(rn.get("center_z_m"))
            and abs(float(rn["center_x_m"]) - CENTER_POS[0]) < 1e-6
            and abs(float(rn["center_z_m"]) - CENTER_POS[2]) < 1e-6
            and float(rn.get("clear_radius_m", 0.0)) >= CLEAR_RADIUS_M
        ):
            n4_canonical.append(op)
        else:
            prf06_violations.append(
                f"op {op['op_id']}: N4 area_not_clear stimulus is not the canonical preflight request (world/seal/centre/radius)"
            )

    # Assemble paginated snapshots (15 rows/page, brief Â§3.2) before judging any of them:
    # a snapshot is the union of its pages, validated as a whole (Sol r2 BLOQ 4).
    snap_ops_asm: list[dict[str, Any]] = []
    for _sop in sorted(all_snap_ops, key=lambda o: o["idx"]):
        _num = _sop["payload"]["num"]
        _page = int(_num.get("page_n", _sop["req"]["num"].get("page_n", 0)))
        _pages = int(_num.get("pages_n", _sop["req"]["num"].get("pages_n", 1)))
        if _page == 0 or _pages <= 1 or not snap_ops_asm:
            _asm = dict(_sop)
            _asm["payload"] = {**_sop["payload"], "rows": list(_sop["payload"]["rows"])}
            _asm["pages_seen"] = {_page}
            _asm["pages_expected"] = max(_pages, 1)
            snap_ops_asm.append(_asm)
        else:
            _cur = snap_ops_asm[-1]
            # One assembler for every paginated snapshot (C9): pages are consecutive
            # 0..pages_n-1; pages need NOT share tick_ms (each page is computed live).
            if (
                _cur["pages_expected"] == _pages
                and _page not in _cur["pages_seen"]
                and len(_cur["pages_seen"]) < _cur["pages_expected"]
            ):
                _cur["payload"]["rows"].extend(_sop["payload"]["rows"])
                _cur["pages_seen"].add(_page)
            else:
                _asm = dict(_sop)
                _asm["payload"] = {**_sop["payload"], "rows": list(_sop["payload"]["rows"])}
                _asm["pages_seen"] = {_page}
                _asm["pages_expected"] = max(_pages, 1)
                snap_ops_asm.append(_asm)

    def _snap_coherence(snap_op: dict[str, Any], label: str) -> None:
        """Rows, categories, roots, children, entities and the independent census of one
        snapshot phase must agree with each other (Sol r2 BLOQ 11)."""
        num = snap_op["payload"]["num"]
        rows = snap_op["payload"]["rows"]
        roots = int(num.get("roots_alive_n", -1))
        children = int(num.get("children_alive_n", -1))
        entities = int(num.get("entities_alive_n", -1))
        dyn = int(num.get("census_dynamic_n", -1))
        cats = [int(num.get(k, 0)) for k in ("objects_alive_n", "infected_alive_n", "animals_alive_n", "actors_alive_n")]
        bad = (
            roots < 0 or children < 0 or entities < 0
            or roots + children != entities
            or (any(k in num for k in ("objects_alive_n", "infected_alive_n", "animals_alive_n", "actors_alive_n")) and sum(cats) != roots)
            or len(rows) != roots
            or dyn not in (roots, entities)
        )
        if bad:
            prf06_violations.append(
                f"op {snap_op['op_id']}: {label}: snapshot counts incoherent (roots_alive_n={roots}, "
                f"children_alive_n={children}, entities_alive_n={entities}, census_dynamic_n={dyn}, "
                f"category_sum={sum(cats)}, rows={len(rows)})"
            )

    def _snap_pages_ok(snap_op: dict[str, Any], label: str) -> None:
        if snap_op.get("pages_seen", {0}) != set(range(snap_op.get("pages_expected", 1))):
            prf06_violations.append(
                f"op {snap_op['op_id']}: {label}: paginated snapshot incomplete (pages {sorted(snap_op.get('pages_seen', []))} of {snap_op.get('pages_expected')})"
            )

    # 6. Pre/Post N1-N5 census invariance BEFORE N6 (S-perf brief Â§6, N10)
    foreign_inject_ops = [
        op
        for op in snap_ops_asm
        if op["peer"] == "server"
        and int(op["req"]["num"].get("inject_foreign_cargo_b", op["payload"]["num"].get("foreign_injected_b", 0))) == 1
    ]
    battery = (
        [x["idx"] for x in n1b_modset_rejects]
        + [x["idx"] for x in n2_client_rejects]
        + [b["idx"] for b in budget_check_ops if b["status"] == "rejected"]
        + [x["idx"] for x in n4_rejects]
        + [w["idx"] for w in n1a_brief_windows]
    )
    pre_post_n5_invariance_ok = False
    pre_idx = post_idx = None
    if battery:
        first_neg_idx, last_neg_idx = min(battery), max(battery)
        first_n6_idx = min((op["idx"] for op in foreign_inject_ops), default=len(raw_records) + 1)
        if last_neg_idx > first_n6_idx:
            prf06_violations.append("N1-N5 negative battery did not finish before N6 foreign cargo injection")
        clean_snaps = [
            op
            for op in snap_ops_asm
            if op["peer"] == "server"
            and op["status"] == "done"
            and int(op["payload"]["num"].get("foreign_injected_b", 0)) == 0
            and int(op["payload"]["num"].get("census_foreign_n", 0)) == 0
        ]
        snaps_before = [op for op in clean_snaps if op["idx"] < first_neg_idx]
        snaps_after = [op for op in clean_snaps if last_neg_idx < op["idx"] < first_n6_idx]
        if snaps_before and snaps_after:
            pre_idx, post_idx = snaps_before[-1]["idx"], snaps_after[0]["idx"]
            pre_s = snaps_before[-1]["payload"]["num"]
            post_s = snaps_after[0]["payload"]["num"]
            inv_ok = True
            for k_cmp in (
                "objects_alive_n",
                "infected_alive_n",
                "animals_alive_n",
                "actors_alive_n",
                "roots_alive_n",
                "children_alive_n",
                "entities_alive_n",
                "census_dynamic_n",
                "census_foreign_n",
            ):
                if pre_s.get(k_cmp) != post_s.get(k_cmp):
                    prf06_violations.append(
                        f"N1-N5 census invariance broken on {k_cmp}: before={pre_s.get(k_cmp)} vs after={post_s.get(k_cmp)}"
                    )
                    inv_ok = False
            pre_post_n5_invariance_ok = inv_ok
        elif (n1b_modset_rejects or n2_client_rejects or any(b["status"] == "rejected" for b in budget_check_ops)) and preflight_done_ops:
            prf06_violations.append(
                "N1-N5 census invariance not shown: needs a server snapshot before the first and another after the last negative (and before N6)"
            )
    n4_valid = bool(n4_canonical) and pre_idx is not None and any(
        pre_idx < op["idx"] < post_idx for op in n4_canonical
    )
    if n4_canonical and pre_idx is not None and not n4_valid:
        prf06_violations.append("N4 area_not_clear rejection lies outside the pre/post census invariance window")
    # The foreign entity of N4 must be OBSERVED (identity + census) before and after the
    # rejection by the test that prepared it (Sol r2 BLOQ 8); a bare rejected/area_not_clear
    # with every foreign census at zero credits a label without its stimulus.
    if n4_canonical:
        _fobs = [
            op for op in snap_ops_asm
            if op["peer"] == "server" and op["status"] == "done"
            and int(op["payload"]["num"].get("census_foreign_n", 0)) > 0
            and _is_finite_number(op["payload"]["num"].get("census_foreign_id_n"))
            and float(op["payload"]["num"]["census_foreign_id_n"]) > 0
            and int(op["payload"]["num"].get("foreign_injected_b", 0)) == 0
        ]
        _obs_ok = False
        for _n4 in n4_canonical:
            _before = [o for o in _fobs if o["idx"] < _n4["idx"]]
            _after = [o for o in _fobs if o["idx"] > _n4["idx"]]
            if _before and _after:
                _b, _a = _before[-1]["payload"]["num"], _after[0]["payload"]["num"]
                _obs_ok = (
                    _b.get("census_foreign_id_n") == _a.get("census_foreign_id_n")
                    and _b.get("census_foreign_n") == _a.get("census_foreign_n")
                )
            if _obs_ok:
                break
        if not _obs_ok:
            n4_valid = False
            prf06_violations.append(
                "N4 area_not_clear rejection has no observed foreign entity (census_foreign_n/census_foreign_id_n) "
                "before and after it: the foreign stimulus was never observed"
            )

    # 7. N6 (foreign cargo in SeaChest + equipped garment, preserving the actor ancestor), identities and closure
    n6_valid = False
    if foreign_inject_ops:
        n6_before = len(prf06_violations)
        inj_op = foreign_inject_ops[-1]
        if inj_op["status"] != "done":
            if inj_op.get("reason") != "lease_expired":
                prf06_violations.append(f"op {inj_op['op_id']}: perf_snap(inject_foreign_cargo_b=1) failed")
        else:
            _snap_pages_ok(inj_op, "N6 injection snapshot")
            _snap_coherence(inj_op, "N6 injection snapshot")
            inj_num = inj_op["payload"]["num"]
            inj_rows = inj_op["payload"]["rows"]
            inj_sig = inj_num.get("foreign_sig_n")
            if int(inj_num.get("foreign_injected_b", 0)) != 1 or int(inj_num.get("census_foreign_n", 0)) != 2:
                prf06_violations.append(
                    f"op {inj_op['op_id']}: N6 injection did not record foreign_injected_b=1 and census_foreign_n=2 (the two Rag) (got {inj_num.get('census_foreign_n')})"
                )
            if _foreign_pair_set(inj_num) is None or not float(inj_num.get("foreign_chest_id_n", 0) or 0) or not float(inj_num.get("foreign_garment_id_n", 0) or 0):
                prf06_violations.append(
                    f"op {inj_op['op_id']}: N6 injection snapshot carries no foreign identity of the two Rag (separate chest/garment ids)"
                )
            # Observed identities of the containers holding the foreign content, before cleanup
            pre_foreign: dict[int, tuple[int, float, float, float]] = {}
            for r in inj_rows:
                if int(r.get("foreign_content_b", 0)) == 1:
                    pre_foreign[int(r["entity_idx_n"])] = (
                        int(r["kind_code_n"]),
                        float(r["pos_x_m"]),
                        float(r["pos_y_m"]),
                        float(r["pos_z_m"]),
                    )
            if len(pre_foreign) != 2 or {k for k, _, _, _ in pre_foreign.values()} != {1, 4}:
                prf06_violations.append(
                    f"op {inj_op['op_id']}: N6 injection snap must mark exactly the SeaChest and the actor with foreign_content_b=1"
                )
            # Separate observed identities per item and container (Sol r2 BLOQ 3): the signature
            # must be DERIVED from them, so a constant signature cannot substitute for them.
            inj_chest_id = inj_num.get("foreign_chest_id_n")
            inj_garment_id = inj_num.get("foreign_garment_id_n")
            _by_kind = {kind: idx for idx, (kind, *_rest) in pre_foreign.items()}
            _inj_pairs = _foreign_pair_set(inj_num)
            inj_ids_ok = (
                _inj_pairs is not None
                and _is_finite_number(inj_chest_id) and _is_finite_number(inj_garment_id)
                and float(inj_chest_id) > 0 and float(inj_garment_id) > 0
                and float(inj_chest_id) != float(inj_garment_id)
                and int(inj_num.get("foreign_chest_container_n", -1)) == _by_kind.get(1, -2)
                and int(inj_num.get("foreign_garment_container_n", -1)) == _by_kind.get(4, -2)
            )
            if not inj_ids_ok:
                prf06_violations.append(
                    f"op {inj_op['op_id']}: N6 foreign identities are not independently observed per item/container "
                    f"(foreign_chest_id_n={inj_chest_id}, foreign_garment_id_n={inj_garment_id}, "
                    f"containers={inj_num.get('foreign_chest_container_n')}/{inj_num.get('foreign_garment_container_n')}, "
                    f"pairs={_inj_pairs})"
                )

            def _same_survivors(snap_op: dict[str, Any], label: str, *, foreign_flag: int) -> None:
                rows_s = snap_op["payload"]["rows"]
                ids_s = {int(r["entity_idx_n"]) for r in rows_s}
                if len(rows_s) != 2 or ids_s != set(pre_foreign):
                    prf06_violations.append(
                        f"op {snap_op['op_id']}: {label}: survivors {sorted(ids_s)} are not the observed identities {sorted(pre_foreign)}"
                    )
                    return
                for r in rows_s:
                    e_idx = int(r["entity_idx_n"])
                    kind0, px, py, pz = pre_foreign[e_idx]
                    dist = math.sqrt(
                        (float(r["pos_x_m"]) - px) ** 2 + (float(r["pos_y_m"]) - py) ** 2 + (float(r["pos_z_m"]) - pz) ** 2
                    )
                    if int(r["kind_code_n"]) != kind0 or dist > 0.05:
                        prf06_violations.append(
                            f"op {snap_op['op_id']}: {label}: entity {e_idx} is not the same object as before cleanup (kind {r['kind_code_n']} vs {kind0}, moved {dist:.3f} m)"
                        )
                    if int(r["alive_b"]) != 1 or int(r["foreign_content_b"]) != foreign_flag:
                        prf06_violations.append(
                            f"op {snap_op['op_id']}: {label}: survivor {e_idx} must have alive_b=1 and foreign_content_b={foreign_flag}"
                        )
                    if int(r["kind_code_n"]) == 4 and int(r["wardrobe_n"]) != 1:
                        prf06_violations.append(
                            f"op {snap_op['op_id']}: {label}: preserved actor {e_idx} must retain exactly the 1 garment with foreign cargo (got wardrobe_n={r['wardrobe_n']})"
                        )

            # Retire-reappear-retire (r4 point 4): the FIRST observed
            # retirement is an irreversible frontier. Any later snapshot
            # showing foreign content again fails, even when a subsequent
            # retirement confirmation is itself clean.
            _retired_seen = False
            for _rs in sorted(snap_ops_asm, key=lambda o: o["idx"]):
                if _rs["idx"] <= inj_op["idx"] or _rs["peer"] != "server" or _rs["status"] != "done":
                    continue
                _rn = _rs["payload"]["num"]
                if int(_rn.get("census_foreign_n", 0)) == 0 and float(_rn.get("foreign_chest_id_n", 0) or 0) == 0 \
                        and float(_rn.get("foreign_garment_id_n", 0) or 0) == 0:
                    _retired_seen = True
                elif _retired_seen and int(_rn.get("census_foreign_n", 0)) > 0:
                    prf06_violations.append(
                        f"op {_rs['op_id']}: foreign content reappears after its first observed retirement "
                        f"(census_foreign_n={_rn.get('census_foreign_n')}); retirement is irreversible")

            post_inj_cleanups = [c for c in cleanup_ops if c["idx"] > inj_op["idx"]]
            if not post_inj_cleanups:
                prf06_violations.append("N6: missing cleanup after foreign cargo injection")
            else:
                c1 = post_inj_cleanups[0]
                c1_str = c1["payload"]["str"]
                c1_num = c1["payload"]["num"]
                c2 = post_inj_cleanups[1] if len(post_inj_cleanups) >= 2 else None
                if c1["status"] != "done":
                    prf06_violations.append(f"op {c1['op_id']}: N6 cleanup not done")
                else:
                    if c1_str.get("cleanup_status") != "partial_foreign_content":
                        prf06_violations.append(
                            f"op {c1['op_id']}: expected cleanup_status='partial_foreign_content', got {c1_str.get('cleanup_status')!r}"
                        )
                    if int(c1_num.get("skipped_foreign_containers_n", 0)) != 2:
                        prf06_violations.append(
                            f"op {c1['op_id']}: expected skipped_foreign_containers_n=2 (SeaChest + garment), got {c1_num.get('skipped_foreign_containers_n')}"
                        )
                    if int(c1_num.get("preserved_ancestors_n", 0)) != 1:
                        prf06_violations.append(
                            f"op {c1['op_id']}: expected preserved_ancestors_n=1 (actor), got {c1_num.get('preserved_ancestors_n')}"
                        )
                    if (
                        int(c1_num.get("objects_alive_n", -1)) != 1
                        or int(c1_num.get("actors_alive_n", -1)) != 1
                        or int(c1_num.get("infected_alive_n", -1)) != 0
                        or int(c1_num.get("animals_alive_n", -1)) != 0
                        or int(c1_num.get("roots_alive_n", -1)) != 2
                        or int(c1_num.get("children_alive_n", -1)) != 1
                        or int(c1_num.get("entities_alive_n", -1)) != 3
                    ):
                        prf06_violations.append(
                            f"op {c1['op_id']}: N6 partial cleanup survivor counts mismatch (expected 1 object, 1 actor, 1 garment -> 2 roots, 1 child, 3 entities)"
                        )

                    mid_snaps = [
                        s
                        for s in snap_ops_asm
                        if s["peer"] == "server"
                        and s["status"] == "done"
                        and s["idx"] > c1["idx"]
                        and (c2 is None or s["idx"] < c2["idx"])
                    ]
                    if not mid_snaps:
                        prf06_violations.append("N6: missing cleanup_snap after partial cleanup")
                    else:
                        cs = mid_snaps[0]
                        cs_num = cs["payload"]["num"]
                        if (
                            int(cs_num.get("roots_alive_n", -1)) != 2
                            or int(cs_num.get("children_alive_n", -1)) != 1
                            or int(cs_num.get("entities_alive_n", -1)) != 3
                            or int(cs_num.get("census_foreign_n", -1)) != int(inj_num.get("census_foreign_n", 2))
                        ):
                            prf06_violations.append(
                                f"op {cs['op_id']}: cleanup_snap counts mismatch (roots={cs_num.get('roots_alive_n')}, children={cs_num.get('children_alive_n')}, foreign={cs_num.get('census_foreign_n')}; the two Rag must survive)"
                            )
                        if _foreign_pair_set(cs_num) != _foreign_pair_set(inj_num):
                            prf06_violations.append(
                                f"op {cs['op_id']}: the foreign content was destroyed or substituted by cleanup "
                                f"(foreign pairs {_foreign_pair_set(cs_num)} != {_foreign_pair_set(inj_num)}, "
                                f"foreign ids {cs_num.get('foreign_chest_id_n')}/{cs_num.get('foreign_garment_id_n')} != {inj_chest_id}/{inj_garment_id})"
                            )
                        if cs_num.get("director_allow_damage_b") != cs_num.get("director_orig_allow_damage_b"):
                            prf06_violations.append(
                                f"op {cs['op_id']}: cleanup_snap director_allow_damage_b not restored to original"
                            )
                        _same_survivors(cs, "cleanup_snap", foreign_flag=1)
                        # EVERY snapshot of each phase is judged (Sol r2 BLOQ 10): a later
                        # selection cannot erase a substitution observed in between.
                        for _ms in mid_snaps:
                            _snap_pages_ok(_ms, "N6 phase snapshot")
                            _snap_coherence(_ms, "N6 phase snapshot")
                            _mn = _ms["payload"]["num"]
                            if int(_mn.get("census_foreign_n", 0)) > 0:
                                if _ms is not cs and _ms is not mid_snaps[-1]:
                                    _same_survivors(_ms, "N6 phase snapshot", foreign_flag=1)
                                if _ms is mid_snaps[-1]:
                                    pass  # the retirement check below judges the last snapshot
                                elif _foreign_pair_set(_mn) != _foreign_pair_set(inj_num):
                                    prf06_violations.append(
                                        f"op {_ms['op_id']}: the foreign content was destroyed or substituted between snapshots "
                                        f"(foreign pairs {_foreign_pair_set(_mn)} != {_foreign_pair_set(inj_num)}, foreign ids "
                                        f"{_mn.get('foreign_chest_id_n')}/{_mn.get('foreign_garment_id_n')} != {inj_chest_id}/{inj_garment_id})"
                                    )
                            else:
                                if _ms is not mid_snaps[-1]:
                                    _same_survivors(_ms, "N6 phase snapshot", foreign_flag=0)
                                if float(_mn.get("foreign_chest_id_n", 0) or 0) != 0 \
                                        or float(_mn.get("foreign_garment_id_n", 0) or 0) != 0:
                                    prf06_violations.append(
                                        f"op {_ms['op_id']}: N6 phase snapshot claims retired foreign census but foreign identities remain "
                                        f"(foreign ids={_mn.get('foreign_chest_id_n')}/{_mn.get('foreign_garment_id_n')})"
                                    )


                    # Bench closure (N10): retirement of BOTH foreign items confirmed, closing
                    # cleanup, and a raw final snapshot with 0 entities. All of it is required.
                    if c2 is None:
                        prf06_violations.append(
                            "N6 closure: missing the cleanup that follows the retirement of the foreign content (bench_reset_foreign)"
                        )
                    else:
                        if len(mid_snaps) < 2:
                            prf06_violations.append(
                                "N6 closure: no snapshot confirms the retirement of both foreign items before the closing cleanup"
                            )
                        else:
                            conf = mid_snaps[-1]
                            cf_num = conf["payload"]["num"]
                            if (
                                int(cf_num.get("census_foreign_n", -1)) != N6_RETIRED_CENSUS
                                or float(cf_num.get("foreign_chest_id_n", 0) or 0) != 0
                                or float(cf_num.get("foreign_garment_id_n", 0) or 0) != 0
                            ):
                                prf06_violations.append(
                                    f"op {conf['op_id']}: retirement not confirmed: census_foreign_n={cf_num.get('census_foreign_n')}, foreign ids {cf_num.get('foreign_chest_id_n')}/{cf_num.get('foreign_garment_id_n')}"
                                )
                            _same_survivors(conf, "retirement confirmation", foreign_flag=0)
                        c2_str = c2["payload"]["str"]
                        c2_num = c2["payload"]["num"]
                        if (
                            c2["status"] != "done"
                            or c2_str.get("cleanup_status") != "clean"
                            or int(c2_num.get("roots_alive_n", -1)) != 0
                            or int(c2_num.get("children_alive_n", -1)) != 0
                            or int(c2_num.get("entities_alive_n", -1)) != 0
                        ):
                            prf06_violations.append(f"op {c2['op_id']}: bench closure cleanup did not leave 0 entities")
                        snaps_after_c2 = [
                            s
                            for s in snap_ops_asm
                            if s["peer"] == "server" and s["status"] == "done" and s["idx"] > c2["idx"]
                        ]
                        if not snaps_after_c2:
                            prf06_violations.append("N6 closure: missing the raw final snapshot with 0 entities after the closing cleanup")
                        else:
                            _snap_coherence(snaps_after_c2[-1], "final_snap after bench closure")
                            fs = snaps_after_c2[-1]["payload"]
                            if (
                                int(fs["num"].get("roots_alive_n", -1)) != 0
                                or int(fs["num"].get("children_alive_n", -1)) != 0
                                or int(fs["num"].get("entities_alive_n", -1)) != 0
                                or int(fs["num"].get("census_dynamic_n", -1)) != 0
                                or int(fs["num"].get("census_foreign_n", -1)) != 0
                                or len(fs["rows"]) != 0
                            ):
                                prf06_violations.append(
                                    "final_snap after bench closure does not show 0 entities and 0 foreign cargo"
                                )
                            if fs["num"].get("director_allow_damage_b") != fs["num"].get("director_orig_allow_damage_b"):
                                prf06_violations.append("final snapshot: director_allow_damage_b not restored to the cycle original")
                    # ALL observations from injection to closure are judged (S3/Sol 6):
                    # every phase predicate applies to every observation of its phase.
                    for _all in snap_ops_asm:
                        if _all["idx"] <= inj_op["idx"] or _all["peer"] != "server" or _all["status"] != "done":
                            continue
                        _an = _all["payload"]["num"]
                        _snap_coherence(_all, "N6 observation")
                        if int(_an.get("census_foreign_n", 0)) > 0 and _foreign_pair_set(_an) not in (None, _foreign_pair_set(inj_num)):
                            prf06_violations.append(
                                f"op {_all['op_id']}: the foreign content was destroyed or substituted in an N6 observation "
                                f"(foreign pairs {_foreign_pair_set(_an)} != {_foreign_pair_set(inj_num)})"
                            )
                        if _all["idx"] < c1["idx"]:
                            # Between injection and first cleanup the two Rag must
                            # stay observed, with their identities (no gaps).
                            if int(_an.get("census_foreign_n", 0)) != 2 or _foreign_pair_set(_an) != _foreign_pair_set(inj_num):
                                prf06_violations.append(
                                    f"op {_all['op_id']}: N6 observation before the first cleanup does not show the two foreign Rag with their identities "
                                    f"(census_foreign_n={_an.get('census_foreign_n')}, pairs={_foreign_pair_set(_an)} != {_foreign_pair_set(inj_num)})"
                                )
                        elif c2 is not None and _all["idx"] > c2["idx"]:
                            # After the closing cleanup EVERY snapshot is empty:
                            # no own survivors and no foreign entities at all.
                            if int(_an.get("roots_alive_n", -1)) != 0 or int(_an.get("children_alive_n", -1)) != 0 \
                                    or int(_an.get("entities_alive_n", -1)) != 0 or int(_an.get("census_foreign_n", -1)) != 0 \
                                    or len(_all["payload"]["rows"]) != 0:
                                prf06_violations.append(
                                    f"op {_all['op_id']}: N6 observation after bench closure is not empty "
                                    f"(roots={_an.get('roots_alive_n')}, children={_an.get('children_alive_n')}, entities={_an.get('entities_alive_n')}, foreign={_an.get('census_foreign_n')}, rows={len(_all['payload']['rows'])})"
                                )
                        elif mid_snaps and _all["idx"] > mid_snaps[-1]["idx"]:
                            # After retirement is confirmed the Rag never reappear.
                            if int(_an.get("census_foreign_n", 0)) != 0:
                                prf06_violations.append(
                                    f"op {_all['op_id']}: retired foreign content reappears in an N6 observation after retirement (census_foreign_n={_an.get('census_foreign_n')})"
                                )
        n6_valid = len(prf06_violations) == n6_before

    # Optional samples/final_snap.json can only ADD violations; it never substitutes a raw snapshot
    final_snap_path = samples_dir / "final_snap.json"
    if final_snap_path.is_file():
        try:
            raw_fs = json.loads(final_snap_path.read_text(encoding="utf-8"))
            fs_unpacked, fs_err = _unpack_any_payload(raw_fs)
            if fs_err is not None or fs_unpacked is None:
                prf06_violations.append(f"malformed final_snap.json ({fs_err})")
            else:
                fs_num = fs_unpacked["num"]
                if fs_num.get("director_allow_damage_b") != fs_num.get("director_orig_allow_damage_b"):
                    prf06_violations.append("final_snap.json: director_allow_damage_b != director_orig_allow_damage_b")
        except Exception as exc:
            prf06_violations.append(f"invalid final_snap.json ({exc})")

    # Determine if the complete Â§6 negative suite + teardown is present and valid
    _n4_build = None
    try:
        _man4 = json.loads((part_path / "manifest.json").read_text(encoding="utf-8"))
        if isinstance(_man4, dict):
            _n4_build = _man4.get("build") or (_man4.get("identity") or {}).get("build")
    except Exception:
        _n4_build = None
    _n4_required = _n4_build not in ("diag", "retail")
    full_prf06_ready = (
        n1a_valid
        and n1b_valid
        and len(n2_client_rejects) >= 1
        and all_n5_present
        and (n4_valid or not _n4_required)
        and pre_post_n5_invariance_ok
        and n6_valid
    )

    negative_battery_incomplete = False
    has_negative_battery_elements = (
        n1a_brief_windows
        or n1b_modset_rejects
        or n2_client_rejects
        or any(bop["status"] == "rejected" for bop in budget_check_ops)
        or foreign_inject_ops
    )
    if has_negative_battery_elements:
        if n1a_brief_windows and not n1a_valid:
            negative_battery_incomplete = True
        if n1b_modset_rejects and not n1b_valid:
            negative_battery_incomplete = True
        if not n2_client_rejects:
            client_perf_ops = [op for op in ops if op["peer"] == "client" and op["verb"] in PERF_VERBS]
            if client_perf_ops:
                for op in client_perf_ops:
                    if op["status"] != "rejected" or op["reason"] != "wrong_role:client":
                        negative_battery_incomplete = True
                        break
        if not all_n5_present and cap_spec is not None:
            # D3: without a certified cap (missing upstream, technical failure or
            # unresolved drift) N5 anchoring is missing, never a PRF-06 failure;
            # the run ends INCONCLUSO, not FALLA.
            negative_battery_incomplete = True
        if not pre_post_n5_invariance_ok and preflight_done_ops and (
            n1b_modset_rejects or n2_client_rejects or any(bop["status"] == "rejected" for bop in budget_check_ops)
        ):
            negative_battery_incomplete = True
        if foreign_inject_ops and not n6_valid and not any(op.get("reason") == "lease_expired" for op in foreign_inject_ops):
            negative_battery_incomplete = True

    if prf06_violations or negative_battery_incomplete:
        checks["PRF-06"] = "fail"
        reasons.extend(f"PRF-06: {v}" for v in prf06_violations)
        if negative_battery_incomplete and not prf06_violations:
            reasons.append("PRF-06: incomplete or invalid negative battery (N1a, N1b, N2, N4, N5 anchored to the certified budget, N6 with closure)")
    elif full_prf06_ready:
        checks["PRF-06"] = "pass"
    else:
        checks["PRF-06"] = "missing"
        if has_negative_battery_elements and not n4_valid and _n4_required:
            reasons.append("PRF-06: missing N4 evidence (perf_preflight rejected area_not_clear inside the N1-N5 invariance window)")

    # C12 (like PER-10 in s_persist_eval): scan DSBX_QA_X_Perf.c at the manifest
    # git_head so fixed foreign identities cannot pass. In diag/retail a git_head
    # that is not a full commit hash leaves PRF-06 missing (Sol 1): the scan is
    # never silently skipped there, also when aggregating.
    git_head = _manifest_git_head(part_path)
    _build = None
    try:
        _man = json.loads((part_path / "manifest.json").read_text(encoding="utf-8"))
        if isinstance(_man, dict):
            _build = _man.get("build") or (_man.get("identity") or {}).get("build")
    except Exception:
        _build = None
    if git_head is not None and not _PERF_GIT_HEAD_RE.match(git_head) and _build in ("diag", "retail"):
        if checks["PRF-06"] != "fail":
            checks["PRF-06"] = "missing"
        reasons.insert(0, f"PRF-06: git_head {git_head!r} is not a full commit hash in a {_build} run; static identity scan cannot run (missing, never skipped)")
    if git_head is not None and _PERF_GIT_HEAD_RE.match(git_head):
        perf_source = _perf_source_at_commit(git_head, repo_root)
        if perf_source is None:
            if checks["PRF-06"] != "fail":
                checks["PRF-06"] = "missing"
            reasons.insert(0, "PRF-06: DSBX_QA_X_Perf.c unavailable at manifest git_head")
        else:
            source_violations = scan_perf_enforcescript_source(perf_source)
            if source_violations:
                checks["PRF-06"] = "fail"
                for violation in reversed(source_violations):
                    reasons.insert(0, f"PRF-06: {violation}")

    # -----------------------------------------------------------------------
    # Final Verdict Aggregation (S-perf brief Â§5: fail > missing > pass)
    # -----------------------------------------------------------------------
    if any(v == "fail" for v in checks.values()):
        code = FALLA
    elif (
        transport_failures
        or technical_data is not None
        or prf03_technical
        or actor_driver_missing
        or any(v != "pass" for v in checks.values())
    ):
        code = INCONCLUSO
        if transport_failures:
            reasons.extend(f"transport: {t}" for t in transport_failures)
        if technical_data is not None:
            reasons.append(f"technical: {technical_data.get('reason', 'blocker')}")
        if prf03_technical:
            reasons.append("technical: PRF-03 technical failure")
    else:
        code = PASA

    return gate_core.make_verdict(
        SPIKE_ID,
        code,
        checks=_checks_out(checks, reasons),
        metrics=metrics,
        reasons=reasons,
    )
