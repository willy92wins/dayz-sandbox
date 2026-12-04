r"""Evaluador puro de S-toma (brief S-toma §5 y enmiendas vinculantes T1-T13 / E1-E9).

Esquema exacto de `samples/` consumido por `evaluate(part_dir)`
===============================================================

El evaluador es puro sobre una sola carpeta de evidencia (`part_dir`). Lee únicamente:
- `part_dir / "manifest.json"` (campos de identidad permitidos: `both`, `build`, `id`,
  `identity`, `kind`, `params`, `schema`).
- `part_dir / "samples" / "bridge.jsonl"` (traza cruda de eventos HTTP de `QABridge` entre el
  arnés y los dos peers `server` y `client`).
- `part_dir / "samples" / "scenario.jsonl"` (marcas temporales del arnés `h_ms`, pares de
  reloj, estímulos de parada/mirada y ventanas de corte de conexión).
- `qa/fixtures/s_toma_fixture.json` (fixture canónica de escena, actores, vestuario, cues,
  infectado y camino de cámara Catmull-Rom B6).

1. `samples/bridge.jsonl`
-------------------------
Secuencia JSONL producida por `bridge_qa.QABridge`:
- `ev == "hello"` (`http == 200`, `ok == True`): `peer` (`"server"` | `"client"`), `inst`,
  `args` con `proto` (`"qa0"`), `build` (`"offline"` | `"diag"` | `"retail"`), `probe_ver`
  (`"dsbx-qa1+<16hex>"` o `"dsbx-qa1+unstamped"`, 25 caracteres).
- `ev == "enq"` / `ev == "deliver"`: `op_id` opaco, `peer`, `inst`, `verb`, `args` (con el
  campo de inyección ya filtrado por el puente antes de volcar el registro).
- `ev == "poll"` (`http == 200`): `peer`, `inst`, `frame`, `tick_s`, `held_ms`, `n_ops`,
  `op_ids`, `now_ms`, `body_len`.
- `ev == "result"` (`http == 200`): `peer`, `op_id`, `body_len`, `result` con `op_id`,
  `status` (`"done"` | `"ok"` | `"error"` | `"rejected"`), `reason`, `dup` (`false` en la
  primera entrega consumida), `recv_ms`, `done_ms`, `frame_recv`, `frame_done` y `read`
  (payload empaquetado con `wire.pack_payload`).
- `ev == "keepalive"`, `ev == "cut_start"`, `ev == "cut_end"`, `ev == "wire_cap_exceeded"`,
  `ev == "lost"`, `ev == "expire"`.

2. Verbos y tablas en `samples/bridge.jsonl`
--------------------------------------------
- `take_clock_ping` (`server` o `client`, instantáneo):
  - `args.nk`: `ping_seq` (entero 0..7).
  - `read.nk`: `peer_frame` (int, contador `m_Frame`), `peer_tick_ms` (float, ms de
    `GetGame().GetTickTime() * 1000.0`), `dtsum_ms` (float, ms de suma de `timeslice`),
    `lease_ms` (float), `last_ok_poll_ms` (float).
  - `read.sk`: `peer_role` (`"server"` | `"client"`), `observer_stamp` (25 chars).

- `take_key_op` (`client`, instantáneo):
  - `args.sk`: `op` (`"audit_candidates"` | `"bind_key"` | `"restore_bindings"`),
    `action_name` (`"UADsbxQaTakeStop"`), `candidates`, `target_key`.
  - La tabla de vinculaciones identifica cada tecla por su código canónico (`kF9`, `kF10`, ...), nunca por el
    nombre localizado que ve el jugador: `GetButtonName()` devuelve un nombre localizado
    (`uainput.c:38`, `:215`, `:220`), así que un nombre localizado no enumera ni acredita ninguna candidata.
  - `read.nk`: `input_id` (int, `UAInputAPI.GetInputByName` / `RegisterInput` en
    `P:\scripts\3_game\inputapi\uainput.c:218,231`), `candidates_checked_n` (int),
    `free_candidates_n` (int), `conflict_count_def` (int), `conflict_count_alt` (int),
    `export_called_b` (0/1, `GetUApi().Export()` en `uainput.c:262`).
  - `read.sk`: `selected_def_key`, `selected_alt_key`, `bound_keys_csv`,
    `conflicting_actions_csv`, `build_version` (`GetGame().GetVersion` en
    `P:\scripts\3_game\global\game.c:942`).

- `take_scene_prep` (`server`, instantáneo):
  - `args.sk`: `op` (`"apply"` | `"reset"` | `"verify"` | `"set_director"` |
    `"restart_epoch"` | `"release_held_ack"` | `"perturb_fixture"` | `"status"`),
    `take_id`, `director_id`, `director_engine_uid`.
  - `args.nk`: `director_allow_dmg_pre_b` (0/1, `Object.SetAllowDamage` en
    `P:\scripts\3_game\entities\object.c:1196`), `actor_capable_b` (0/1),
    `director_present_b` (0/1), `spawn_infected_b` (0/1), `emote_initial_id` (13),
    `emote_pending_id` (1), `emote_future_id` (44).
  - `read.nk`: `scene_ok_b`, `observer_ok_b`, `actors_count_n`, `extra_entities_n`,
    `actor1_mark_err_m`, `actor2_mark_err_m`, `wardrobe_match_b`, `persona_match_b`,
    `director_allow_dmg_b` (`Object.GetAllowDamage()` en `object.c:1191`),
    `director_health` (`Object.GetHealth01("", "")`), `director_alive_b`
    (`Object.IsAlive()`), `director_in_block_b` (`DayZPlayerImplement` / `SetBlock(false)`
    en `P:\scripts\4_world\entities\manbase\playerbase.c:3809`), `pending_cues_n`,
    `exp_emote_req_id_n` (`eAIBase.DsbxGetPendingEmoteID()`), `future_cues_fired_n`,
    `srv_key_rpc_recv_n`, `srv_key_rpc_rejected_n`, `transitions_n`, `restorations_n`,
    `ack_sent_n`, `held_acks_n`, `srv_epoch`, `last_ok_poll_ms`, `lease_ms`,
    `term_frame`, `term_tick_ms`, `term_lease_age_ms`, `restore_frame`,
    `cleanup_end_frame`.
  - `read.sk`: `active_take_id`, `take_state`, `take_origin`, `director_id`,
    `director_engine_uid`, `reg_engine_uid`, `sender_engine_uid`
    (`Man.GetIdentity().GetId()` en `P:\scripts\3_game\gameplay.c:368`),
    `payload_sender_id`, `observer_stamp` (25 chars), `adapter_ver` (29 chars
    `"dsbx-qa-exp1+<16hex>"` o `"dsbx-qa-exp1+unstamped"` desde
    `DSBX_QA_ActorRegistry.GetAdapterStamp()`, o `""` si `observer_ok_b == 0`).

- `take_cam_prep` (`client`, instantáneo):
  - `args.sk`: `op` (`"load_path"` | `"clear_path"` | `"set_cache"` | `"set_ui_blocker"` |
    `"hold_next_go"` | `"release_held_go"` | `"deliver_stale_msg"` | `"reactivate_cam"` |
    `"set_sender_id"` | `"set_go_delay"` | `"status"`), `take_id`, `path_hash`,
    `path_spec`, `cached_take_id`, `spoof_sender_id`, `ui_blocker`
    (`"none"` | `"menu"` | `"chat"`).
  - `args.nk`: `cached_epoch`, `hold_go_b`, `go_delay_ms`.
  - `read.nk`: `cam_ready_b`, `sandbox_cam_active_b`, `hud_hidden_b`, `quickbar_hidden_b`,
    `menu_open_b` (`UIManager.IsMenuOpen(MENU_INGAME)` en
    `P:\scripts\3_game\tools\uimanager.c:154-157`), `chat_open_b`
    (`UIManager.IsMenuOpen(MENU_CHAT_INPUT)`), `pending_stop_b`, `late_go_ignored_n`,
    `stale_msg_ignored_n`, `cli_cached_epoch`, `last_ok_poll_ms`, `lease_ms`,
    `cam_yaw_deg`, `cam_pitch_deg`, `go_delay_ms`, `safety_exit_frame`,
    `safety_lease_age_ms`, `cli_state_seq` (T5/T6), `cli_state_recv_tick_ms` (T5).
  - `read.sk`: `loaded_path_hash`, `cli_cached_take_id`, `cli_cached_state`,
    `pending_stop_take_id`, `cli_cached_origin` (T5), `cli_cached_director_id` (T5).

- `take_arm` (`server`, trabajo `resource = "take"`, `page_size = 4`, `deadman = "stop"`):
  - `ncol` (15): `["srv_frame", "srv_tick_ms", "dtsum_ms", "take_dtsum_ms", "v1", "v2",
    "v3", "v4", "v5", "v6", "v7", "v8", "v9", "v10", "v11"]`.
  - `scol` (3): `["row_kind", "subject_id", "state_or_origin"]`.
  - Filas de control (`row_kind`):
    - `"arm_ready"`: `v1=allow_dmg_pre_b`, `v2=director_health`, `v3=pending_cues_n`,
      `v4=exp_emote_req_id_n`, `v5=sched_srv_tick_ms`, `v6=sched_cli_tick_ms`,
      `v7=future_cues_fired_n`.
    - `"go_sent"`: `v1=go_send_srv_frame`, `v2=go_send_tick_ms`, `v3=pending_cues_n`,
      `v4=exp_emote_req_id_n`, `v5=sched_srv_tick_ms`, `v6=sched_cli_tick_ms`,
      `v7=future_cues_fired_n`.
    - `"dispatch"`: `subject_id` en `{"actor_1", "actor_2"}`, `v1=dispatch_srv_frame`,
      `v2=order_tick_ms`.
    - `"stop_obs"` y `"post_stop_end"`: `v1=stop_srv_frame`, `v2=allow_dmg_during_b` (en
      `stop_obs`) o `allow_dmg_pre_b` (en `post_stop_end`), `v3=allow_dmg_post_b`,
      `v4=pending_cues_n`, `v5=exp_emote_req_id_n`, `v6=director_health`,
      `v7=director_alive_b`, `v8=transitions_n`, `v9=restorations_n`,
      `v10=future_cues_fired_n`, `v11=ack_sent_n`;
      `state_or_origin = "<take_state>:<take_origin>"`.

- `take_srv_observe_start` (`server`, trabajo `resource = "take_srv_watch"`,
  `page_size = 4`, `deadman = "continue"`):
  - Mismo `ncol` (15) y `scol` (3) que `take_arm`.
  - Filas crudas (`row_kind`):
    - `"act_sample"`: `subject_id` en `{"actor_1", "actor_2"}`, `v1..v3 = pos_x_m,
      pos_y_m, pos_z_m` (`Object.GetPosition()`), `v4 = move_speed`
      (`Human.GetCurrentMovementSpeed()` en `P:\scripts\3_game\human.c:468`),
      `v5 = cb_state_n` (`HumanCommandActionCallback.GetState()` en `human.c:383`,
      `STATE_NONE = 0`), `v6 = cb_cmd_id_n` (`CMD_GESTUREFB_CAMPFIRE = 1051`,
      `CMD_GESTUREMOD_GREETING = 1000`, `CMD_GESTUREFB_SALUTE = 1050` o `0`),
      `v7 = cb_emote_id_n` (`13`, `1`, `44` o `0` vía `DsbxGetCurrentGestureID()`),
      `v8 = cb_inst_n` (`m_DsbxCbInstId`), `v9 = exp_emote_req_id_n`
      (`DsbxGetPendingEmoteID()`), `v10 = pending_cues_n`, `v11 = future_cues_fired_n`.
    - `"director_sample"`: `subject_id = "director"`, `v1 = director_health`,
      `v2 = director_alive_b`, `v3 = allow_dmg_b` (`GetAllowDamage()`),
      `v4 = director_in_block_b`, `state_or_origin = take_state`.
    - `"melee_hit"`: `ZombieBase.FightLogic` (`P:\scripts\4_world\entities\creatures\infected\zombiebase.c:613`),
      `v1 = was_hit_b`, `v2 = target_is_director_b`, `v3 = alignable_b`,
      `v4 = zmb_dist_m`, `v5 = zmb_reach_m`, `v6 = allow_dmg_b`,
      `v7 = director_health`, `v8 = director_alive_b`, `v9 = director_in_block_b`,
      `v10 = dmg_ammo_b` (1 solo si `m_AmmoType` no es `""` ni `"Dummy_Light"` y sin
      bloqueo), `v11 = is_heavy_b`; `state_or_origin = m_AmmoType`.
    - `"take_terminal"` (R5-N5): `subject_id = take_id`, `state_or_origin =
      "<take_state>:<take_origin>"`, `v1 = term_frame`, `v2 = term_tick_ms`,
      `v3 = term_dtsum_ms`, `v4 = lease_age_ms`, `v5 = restore_frame`,
      `v6 = transitions_n`, `v7 = restorations_n`, `v8 = allow_dmg_post_b`,
      `v9 = pending_cues_n`, `v10 = exp_emote_req_id_n`, `v11 = future_cues_fired_n`.
    - `"cleanup_done"` (R5-N5): `subject_id = take_id`, `state_or_origin =
      "<take_state>:<take_origin>"`, `v1 = cleanup_end_frame`,
      `v2 = cleanup_end_tick_ms`, `v3 = allow_dmg_post_b`, `v4 = director_alive_b`.
    - `"actor_state"` (Q4 con FTO 0 y precarga, decision de Guillermo del
      25-nov): `subject_id` en `{"actor_1", "actor_2"}`, `v1 = dormido_b`
      (1 = dormido, 0 = despierto), `v2 = fto` vigente, `v3 = comportamiento
      de waypoints` (0 = HALT, 3 = ONCE), `v4 = n de waypoints`. Contrato
      exacto en `_encargo/r7/CONTRATO_q4.md`.

- `take_cli_watch_start` (`client`, trabajo `resource = "take_cli_watch"`,
  `page_size = 4`, `deadman = "continue"`):
  - `ncol` (17): `["cli_frame", "cli_tick_ms", "dtsum_ms", "take_dtsum_ms",
    "sandbox_cam_active_b", "hud_hidden_b", "quickbar_hide_flag_b",
    "quickbar_widget_visible_b", "cam_x_m", "cam_y_m", "cam_z_m", "cam_yaw_deg",
    "cam_pitch_deg", "cam_fov_deg", "ack_req_epoch_n", "ack_cur_epoch_n", "aux_n"]`.
  - `scol` (9): `["row_kind", "detail", "ack_req_take_id", "ack_req_state",
    "ack_req_origin", "ack_resp_class", "ack_cur_take_id", "ack_cur_state",
    "ack_cur_origin"]`.
  - Filas (`row_kind`):
    - `"go_recv"`: llegada cruda en `OnRpc`, `aux_n = dispatch_srv_frame`,
      `ack_cur_epoch_n = state_seq` (o en `detail`).
    - `"go_deliver"`: entrega a la aplicación tras `go_delay_ms`, `aux_n =
      dispatch_srv_frame`.
    - `"frame_sample"`: cámara activa (`GetCurrentCameraPosition/Direction` en
      `P:\scripts\3_game\global\game.c:731-732`), HUD y barra (`QUICKBAR_HIDE = 256` en
      `P:\scripts\5_mission\gui\ingamehudvisibility.c:25` y `m_QuickbarWidget.IsVisible()`
      en `P:\scripts\1_core\proto\enwidgets.c:138`), `aux_n = press_edge_b + 2*hold_b +
      4*pending_stop_b`.
    - `"key_edge"`: `aux_n = key_act_count_n`, `detail` en `{"press_accepted",
      "ignored_no_take", "ignored_menu", "ignored_chat"}` (`LocalPress` / `LocalHold` en
      `P:\scripts\3_game\inputapi\uainput.c:60-62`).
    - `"rpc_stop_sent"`: `aux_n = retry_seq` (brief:140; T4, brief:353). El brief no
      define `detail` en esta fila: la atribucion a un par es por `retry_seq` contra el
      `key_rpc` crudo de ese par y por el contexto de su watch, nunca por `detail`.
    - `"cli_safety_exit"` (R5-N5): `aux_n = safety_exit_frame`, `take_dtsum_ms =
      safety_lease_age_ms`, `detail` en `{"lease_expired", "take_terminal",
      "key_press"}`.
    - `"ack_recv"` (R5-N4, T6): `ack_req_epoch_n`, `ack_req_take_id`, `ack_req_state`,
      `ack_req_origin`, `ack_resp_class` (`"first_terminal"` | `"repeat_terminal"`),
      `ack_cur_epoch_n`, `ack_cur_take_id`, `ack_cur_state`, `ack_cur_origin`,
      `aux_n = cur_seq`.
    - `"take_state_recv"` (T5): `ack_cur_epoch_n = epoch`, `ack_cur_take_id = take_id`,
      `ack_cur_state = state`, `ack_cur_origin = origin`, `detail = director_id`,
      `aux_n = state_seq`.

- `take_stop` (`server`, instantáneo):
  - `args.sk`: `take_id`, `origin` (`"web"` | `"abort_test"`).
  - `read.nk`: `srv_frame`, `srv_tick_ms`, `dtsum_ms`, `take_dtsum_ms`, `transitions_n`,
    `restorations_n`, `allow_dmg_post_b`, `pending_cues_n`, `exp_emote_req_id_n`,
    `future_cues_fired_n`.
  - `read.sk`: `take_state`, `take_origin`.

- `act_observe` (`server`, de S3 `DSBX_QA_X_Actor`; contrato de S3:113, BLOQ 14): `args.nk` con `center_x_m`,
  `center_z_m` y `radius_m` (S-toma no inventa ningun `op`).
  - `read.sk`: `core_ver` (25 chars), `adapter_ver` (29 chars), `backend_class`.
  - `read.nk`: `backend_available_b` (1).
  - Tabla de filas de observación de actores y vestuario: `actor_id`, `real_class`,
    `slot_name`, `item_class`, `x_m`, `y_m`, `z_m` (y opcionalmente `net_id_low`,
    `net_id_high`, `alive_b`).

- Contratos de lectura cruda que este evaluador EXIGE y que el brief no tabula (BLOQ 3, 5, 9; el runner y la extension
  los producen, el evaluador los recalcula, nunca confia en una etiqueta):
  - `take_key_op(op="audit_candidates")` y `bind_key`/`restore_bindings` devuelven la tabla `scol = ["action_name",
    "key_name"]`, `ncol = ["alt_idx"]`: una fila por vinculacion observada de acciones de la build sobre las teclas
    candidatas y de la propia accion; el evaluador recalcula los conflictos y las candidatas libres en Python.
  - `take_srv_observe_start` emite ademas `key_rpc` (una por `TAKE_STOP_KEY` recibido; `subject_id` = `take_id` del par,
    `state_or_origin` = decision `accepted` | `rejected` | `repeat_terminal`, `v1` = epoch pedido, `v2` = `retry_seq`,
    `v3` = epoch actual) y `rpc_emit` (una por RPC servidor -> cliente que intenta emitir; `subject_id` = RPC,
    `state_or_origin` = `sent` | `blocked_lease`, `v1` = `lease_age_ms` crudo, `v2` = emitido 0/1).
  - La identidad de toma es `(gen, take_id)`: `gen` es la generacion del servidor observada en el puente (un
    `take_scene_prep(op="restart_epoch")` o un `hello` de servidor con otra instancia); el mismo `take_id` completo en una
    generacion nueva es otra toma.
  - Las calibraciones salen de ordenes reales `take_clock_ping` del puente: el intervalo es [deliver, result] en `t_ms` del
    arnes; cada `clock_pair` del escenario solo aporta su pertenencia (etapa, repeticion, fase) y se enlaza con la
    respuesta cruda por `(peer, peer_tick_ms, peer_frame)`.
  - Los cortes salen de `cut_start`/`cut_end` y de los polls/keepalives 200 del puente (`tick_s` del propio peer); el lease
    es `identity.params.lease_ms`.

3. `samples/scenario.jsonl`
---------------------------
Registros JSONL emitidos por el runner con marcas `h_ms` del reloj monótono del arnés:
- `kind == "run_meta"`: `take_id_prefix` (`"<8hex>-"`), `calib_step_deg`, `calib_sign`
  (`1` o `-1`), `eps_look_deg`, `no_pulse_shift_deg`.
- `kind == "clock_pair"`: `peer` (`"server"` | `"client"`), `stage`, `rep`, `phase`
  (`"pre"` | `"post"`), `h_send_ms`, `h_recv_ms`, `peer_tick_ms`, `peer_frame`, `inst`,
  `epoch`.
- `kind == "take_meta"`: `stage` (`"S0a"` | `"S0b"` | `"S1"` | `"S1sel"` | `"S1c"` |
  `"S2"` | `"S3a"` | `"S3b"` | `"S3c"` | `"S3d"`), `rep` (int), `case_id` (str),
  `take_id` (str), `mode` (`"rpc"` | `"common_time"`), `contemp_yaw_ref_deg` (float),
  `allow_dmg_pre_b` (0/1), `go_delay_ms` (float), `h_start_ms` (float).
- `kind == "stimulus"`: `stim_type` (`"web_stop"` | `"key_press"` | `"key_hold"` |
  `"look_pulse"`), `stage`, `rep`, `case_id`, `take_id`, `h_ms`, `key`, `hold_ms`,
  `dx_px`, `sign`.
- `kind == "cut_window"`: `stage`, `case_id`, `take_id`, `peer`, `last_ok_poll_h_ms`,
  `last_ok_poll_tick_ms`, `reconnect_poll_h_ms`, `reconnect_poll_tick_ms`, `lease_ms`.
- `kind == "key_rejection"`: `stage`, `case_id`, `take_id`, `guard_take_id`,
  `reg_engine_uid`, `sender_engine_uid`, `payload_sender_id`, `h_ms`,
  `srv_tick_ms`, `cli_tick_ms`.
"""

import bisect
import hashlib
import importlib
import json
import math
from pathlib import Path
import statistics
import subprocess
import xml.etree.ElementTree as ET

import f03_common
import gate_core
import wire

SPIKE_ID = "S-toma"
CHECK_IDS = (
    "TOM-01",
    "TOM-02",
    "TOM-03",
    "TOM-04",
    "TOM-05",
    "TOM-06",
    "TOM-07",
)

FIXTURE_REL_CANDIDATES = (
    "DayZSandbox_dev/qa/fixtures/s_toma_fixture.json",
    "qa/fixtures/s_toma_fixture.json",
)


def _chk(cid: str, status: str, reason: str = "", observed: dict | None = None) -> dict:
    det = str(reason or ("ok" if status == "pass" else ""))
    out = {
        "detail": det,
        "id": cid,
        "reason": str(reason or ""),
        "status": status,
    }
    if observed is not None:
        out["observed"] = observed
    return out


def _all_missing_checks(reason: str = ""):
    return [_chk(cid, "missing", reason=reason) for cid in CHECK_IDS]


def _make_inconcluso(reasons, checks=None):
    dedup = list(dict.fromkeys(str(r) for r in reasons if r))
    first_reason = dedup[0] if dedup else "inconclusive"
    if checks is None:
        # N20: al agregador solo van los seis checks decisorios; TOM-07 es
        # diagnostico y viaja en `metrics`, tambien en el INCONCLUSO temprano.
        checks = [_chk(cid, "missing", reason=first_reason) for cid in CHECK_IDS if cid != "TOM-07"]
        return gate_core.make_verdict(
            SPIKE_ID,
            2,
            checks=checks,
            metrics={"tom07": {"detail": first_reason, "id": "TOM-07", "reason": first_reason, "status": "missing"}},
            reasons=dedup or [first_reason],
        )
    return gate_core.make_verdict(
        SPIKE_ID,
        2,
        checks=checks,
        reasons=dedup or [first_reason],
    )


def _load_json_safe(path):
    try:
        return gate_core.read_json(Path(path))
    except Exception:
        return None


def _find_fixture_path(repo_root: Path) -> Path | None:
    for rel in FIXTURE_REL_CANDIDATES:
        cand = repo_root / rel
        if cand.is_file():
            return cand
    local_cand = Path(__file__).resolve().parent / "fixtures" / "s_toma_fixture.json"
    if local_cand.is_file():
        return local_cand
    return None


def _read_git_blob_bytes(repo_root: Path, git_head: str, rel_paths: tuple[str, ...]) -> bytes | None:
    if not isinstance(git_head, str) or not git_head.strip():
        return None
    toplevel = f03_common._git_toplevel(repo_root)
    if toplevel is None:
        return None
    for rel in rel_paths:
        try:
            proc = subprocess.run(
                ["git", "show", f"{git_head.strip()}:{rel}"],
                cwd=toplevel,
                capture_output=True,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout
        except OSError:
            continue
    return None


def _unpack_payload_safe(obj):
    if not isinstance(obj, dict):
        return {}, {}, []
    if all(k in obj for k in wire.PAYLOAD_KEYS):
        try:
            unp = wire.unpack_payload(obj)
            return unp["str"], unp["num"], unp["rows"]
        except Exception:
            pass
    sk = obj.get("sk") or []
    sv = obj.get("sv") or []
    nk = obj.get("nk") or []
    nv = obj.get("nv") or []
    s_map = dict(zip(sk, sv)) if len(sk) == len(sv) else {}
    n_map = dict(zip(nk, nv)) if len(nk) == len(nv) else {}
    rows_out = []
    rows_n = int(obj.get("rows", 0) or 0)
    ncol = list(obj.get("ncol") or [])
    ncell = list(obj.get("ncell") or [])
    scol = list(obj.get("scol") or [])
    scell = list(obj.get("scell") or [])
    if rows_n > 0 and (ncol or scol):
        n_nc = len(ncol)
        n_sc = len(scol)
        if len(ncell) == rows_n * n_nc and len(scell) == rows_n * n_sc:
            for r_idx in range(rows_n):
                row = {}
                for c_idx, col in enumerate(ncol):
                    row[col] = ncell[r_idx * n_nc + c_idx]
                for c_idx, col in enumerate(scol):
                    row[col] = scell[r_idx * n_sc + c_idx]
                rows_out.append(row)
    return s_map, n_map, rows_out


def _catmull_rom_scalar(p0, p1, p2, p3, u):
    u2 = u * u
    u3 = u2 * u
    return 0.5 * (
        (2.0 * p1)
        + (-p0 + p2) * u
        + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u2
        + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u3
    )


def eval_catmull_rom_path(keyframes, t_ms):
    """Evalúa la curva analítica Catmull-Rom de los keyframes de la fixture en `t_ms`."""
    if not keyframes:
        return [0.0, 0.0, 0.0], 0.0, 0.0, 0.0
    kfs = sorted(keyframes, key=lambda k: float(k["t_ms"]))
    if t_ms <= float(kfs[0]["t_ms"]):
        kf = kfs[0]
        return list(kf["pos_m"]), float(kf["yaw_deg"]), float(kf["pitch_deg"]), float(kf["fov_deg"])
    if t_ms >= float(kfs[-1]["t_ms"]):
        kf = kfs[-1]
        return list(kf["pos_m"]), float(kf["yaw_deg"]), float(kf["pitch_deg"]), float(kf["fov_deg"])

    seg_idx = 0
    for idx in range(len(kfs) - 1):
        t0 = float(kfs[idx]["t_ms"])
        t1 = float(kfs[idx + 1]["t_ms"])
        if t0 <= t_ms <= t1:
            seg_idx = idx
            break

    k1 = kfs[seg_idx]
    k2 = kfs[seg_idx + 1]
    k0 = kfs[seg_idx - 1] if seg_idx > 0 else k1
    k3 = kfs[seg_idx + 2] if (seg_idx + 2) < len(kfs) else k2

    dt = float(k2["t_ms"]) - float(k1["t_ms"])
    u = (t_ms - float(k1["t_ms"])) / dt if dt > 0.0 else 0.0

    pos = [
        _catmull_rom_scalar(float(k0["pos_m"][c]), float(k1["pos_m"][c]), float(k2["pos_m"][c]), float(k3["pos_m"][c]), u)
        for c in range(3)
    ]
    yaw = _catmull_rom_scalar(float(k0["yaw_deg"]), float(k1["yaw_deg"]), float(k2["yaw_deg"]), float(k3["yaw_deg"]), u)
    pitch = _catmull_rom_scalar(float(k0["pitch_deg"]), float(k1["pitch_deg"]), float(k2["pitch_deg"]), float(k3["pitch_deg"]), u)
    fov = _catmull_rom_scalar(float(k0["fov_deg"]), float(k1["fov_deg"]), float(k2["fov_deg"]), float(k3["fov_deg"]), u)
    return pos, yaw, pitch, fov


def _dist3(a, b):
    return math.sqrt(
        (float(a[0]) - float(b[0])) ** 2
        + (float(a[1]) - float(b[1])) ** 2
        + (float(a[2]) - float(b[2])) ** 2
    )


def _reconstruct_ops_and_jobs(bridge_records):
    """Reconstruye las operaciones entregadas, sus primeros resultados y las paginas de cada job (BLOQ 2, 13)."""
    order_meta_by_op = {}
    enq_t = {}
    deliver_t = {}
    polls_by_op = {}
    first_results = {}
    op_order = []
    hellos = []
    poll_events = []
    hello_boundaries = []
    last_srv_inst = None

    for idx, rec in enumerate(bridge_records):
        ev = rec.get("ev") or rec.get("event")
        if ev == "hello":
            if rec.get("http", 200) == 200 and rec.get("ok") is not False:
                hellos.append(rec)
                if rec.get("peer") == "server":
                    inst = rec.get("inst")
                    if last_srv_inst is not None and inst != last_srv_inst:
                        hello_boundaries.append(idx)
                    last_srv_inst = inst
        elif ev in ("enq", "deliver"):
            oid = rec.get("op_id")
            if isinstance(oid, str):
                order_meta_by_op[oid] = (idx, rec)
                if ev == "enq":
                    enq_t.setdefault(oid, rec.get("t_ms"))
                else:
                    deliver_t.setdefault(oid, rec.get("t_ms"))
                if oid not in op_order:
                    op_order.append(oid)
        elif ev == "poll":
            poll_events.append(rec)
            for pid in rec.get("op_ids") or []:
                if isinstance(pid, str) and pid not in polls_by_op:
                    polls_by_op[pid] = (idx, rec)
                    if pid not in op_order:
                        op_order.append(pid)
            if isinstance(rec.get("op"), dict):
                op_obj = rec["op"]
                oid = op_obj.get("op_id")
                if isinstance(oid, str):
                    order_meta_by_op.setdefault(oid, (idx, op_obj))
                    polls_by_op.setdefault(oid, (idx, rec))
                    if oid not in op_order:
                        op_order.append(oid)
        elif ev == "result" and rec.get("http", 200) == 200:
            res_body = rec.get("result") if isinstance(rec.get("result"), dict) else rec.get("res")
            if isinstance(res_body, dict):
                oid = rec.get("op_id") or res_body.get("op_id")
                if isinstance(oid, str) and oid not in first_results:
                    first_results[oid] = (idx, rec, res_body)

    ops = []
    for op_id in op_order:
        if op_id not in first_results:
            continue
        r_idx, r_rec, res = first_results[op_id]
        p_idx, p_rec = polls_by_op.get(op_id, order_meta_by_op.get(op_id, (r_idx, r_rec)))
        _, m_rec = order_meta_by_op.get(op_id, (p_idx, p_rec))

        verb = m_rec.get("verb") or (p_rec.get("op", {}) if isinstance(p_rec.get("op"), dict) else {}).get("verb", "")
        peer = m_rec.get("peer") or p_rec.get("peer") or r_rec.get("peer") or ""
        inst = m_rec.get("inst") or p_rec.get("inst") or r_rec.get("inst") or ""
        raw_args = m_rec.get("args")
        if raw_args is None and isinstance(p_rec.get("op"), dict):
            raw_args = p_rec["op"].get("args")

        args_s, args_n, args_rows = _unpack_payload_safe(raw_args)
        read_s, read_n, read_rows = _unpack_payload_safe(res.get("read"))
        raw_status = str(res.get("status") or "")
        norm_status = "ok" if raw_status in ("done", "ok") else raw_status

        ops.append(
            {
                "op_id": op_id,
                "verb": verb,
                "peer": peer,
                "inst": inst,
                "poll_idx": p_idx,
                "res_idx": r_idx,
                "poll_rec": p_rec,
                "res_rec": r_rec,
                "t_enq": enq_t.get(op_id),
                "t_deliver": deliver_t.get(op_id),
                "t_result": r_rec.get("t_ms"),
                "status": norm_status,
                "raw_status": raw_status,
                "reason": str(res.get("reason") or ""),
                "dup": bool(res.get("dup", False)),
                "dup_raw": res.get("dup"),
                "recv_ms": float(res.get("recv_ms", 0.0) or 0.0),
                "done_ms": float(res.get("done_ms", 0.0) or 0.0),
                "frame_recv": int(res.get("frame_recv", 0) or 0),
                "frame_done": int(res.get("frame_done", 0) or 0),
                "args_s": args_s,
                "args_n": args_n,
                "args_rows": args_rows,
                "read_s": read_s,
                "read_n": read_n,
                "read_rows": read_rows,
            }
        )

    boundaries = list(hello_boundaries)
    for op in ops:
        if op["verb"] == "take_scene_prep" and op["args_s"].get("op") == "restart_epoch" and op["status"] == "ok":
            boundaries.append(op["res_idx"])
    boundaries.sort()
    for op in ops:
        op["gen"] = 1 + bisect.bisect_right(boundaries, op["res_idx"])

    jobs = {}
    for op in ops:
        verb = op["verb"]
        is_b6_own_obs = bool(op["read_rows"]) and all("actor_id" in r and "real_class" in r for r in op["read_rows"])
        if verb in ("take_arm", "take_cli_watch_start", "take_srv_observe_start") and op["status"] == "ok" and not is_b6_own_obs:
            job_id = op["read_s"].get("job") or op["op_id"]
            jobs[(op["inst"], job_id)] = {
                "job_id": job_id,
                "inst": op["inst"],
                "start_op": op,
                "verb": verb,
                "peer": op["peer"],
                "gen": op["gen"],
                "take_id": op["args_s"].get("take_id", ""),
                "mode": op["args_s"].get("mode", "rpc"),
                "stop_inject": op["args_s"].get("stop_inject", "none"),
                "args_s": op["args_s"],
                "args_n": op["args_n"],
                "state": op["read_s"].get("state", "running"),
                "reason": op["reason"] or str(op["read_s"].get("reason") or ""),
                "end_tick_ms": float(op["read_n"].get("end_tick_ms", 0.0) or 0.0),
                "onjobend_tick_ms": float(op["read_n"].get("onjobend_tick_ms", 0.0) or 0.0),
                "released_tick_ms": float(op["read_n"].get("released_tick_ms", 0.0) or 0.0),
                "pages": [],
                "rows": list(op["read_rows"]),
            }
        elif verb == "job_read" and op["status"] == "ok":
            job_id = op["args_s"].get("job") or op["read_s"].get("job") or ""
            j = jobs.get((op["inst"], job_id))
            if j is not None:
                j["pages"].append(op)
                j["rows"].extend(op["read_rows"])
                if op["read_s"].get("state"):
                    j["state"] = op["read_s"]["state"]
                if op["read_s"].get("reason"):
                    j["reason"] = op["read_s"]["reason"]
                for tk in ("end_tick_ms", "onjobend_tick_ms", "released_tick_ms"):
                    if tk in op["read_n"] and float(op["read_n"][tk]) > 0.0:
                        j[tk] = float(op["read_n"][tk])

    return ops, jobs, hellos, poll_events


def _b6_observation_ops(ops):
    """Observaciones crudas de B6 (R5-N9): `act_observe` de S3 o filas equivalentes del observador propio de S-toma.

    Las dos fuentes llevan la misma informacion por actor (clase real, ranura, prenda y posicion) y se someten a la
    misma correlacion con la fixture y a la misma frescura tras el reset."""
    out = []
    for op in ops:
        if op["status"] != "ok" or not op["read_rows"]:
            continue
        if op["verb"] == "act_observe":
            out.append(op)
        elif all("actor_id" in r and "real_class" in r and "slot_name" in r for r in op["read_rows"]):
            out.append(op)
    return out


def _verify_s_toma_integrity(part_dir, manifest, bridge_records, scenario_records, ops, jobs, hellos, repo_root=None, sources=None):
    """Integridad de la parte y propia de S-toma (§5, A3, R4-N13, R4-N14, T2, T12, BLOQ 12-14).

    Devuelve `(ok, reasons, ctx)`; `ctx` lleva la fixture consumida (exactamente los bytes cuyo hash se verifico)."""
    root = f03_common._resolve_repo_root(repo_root)
    src = sources if sources is not None else _GitSources(root)

    if not isinstance(manifest, dict):
        return False, ["params_unverified"], None

    build = manifest.get("build")
    both = bool(manifest.get("both", True))
    req_peers = ("server", "client") if both else ("server",)

    identity = manifest.get("identity")
    if not isinstance(identity, dict):
        return False, ["params_unverified"], None

    if build in ("retail", "diag") and identity.get("git_dirty") is not False:
        return False, ["git_dirty"], None

    peer_builds = identity.get("peer_builds")
    if not isinstance(peer_builds, dict) or any(peer_builds.get(r) != build for r in req_peers):
        return False, ["build_mismatch"], None

    for role in req_peers:
        if not any(h.get("peer") == role for h in hellos):
            return False, ["build_mismatch"], None

    for h in hellos:
        proto, h_build, _pv = f03_common._hello_proto_and_build(h)
        if proto != "qa0" or h_build != build:
            return False, ["build_mismatch"], None

    git_head = identity.get("git_head") or manifest.get("git_head") or ""
    try:
        expected_stamp = f03_common.compute_probe_stamp_at_commit(git_head, repo_root=root)
    except f03_common.StampSourceUnavailableError:
        return False, ["stamp_source_unavailable"], None

    expected_pv = f"dsbx-qa1+{expected_stamp}"
    if identity.get("probe_stamp") != expected_stamp:
        return False, ["artifact_unverified"], None

    for h in hellos:
        _proto, _h_build, pv = f03_common._hello_proto_and_build(h)
        if not isinstance(pv, str) or pv == "dsbx-qa1+unstamped" or pv != expected_pv:
            return False, ["artifact_unverified"], None

    ok_params, param_reason = f03_common.verify_eval_params_at_commit(manifest, repo_root=root)
    if not ok_params:
        return False, [param_reason], None

    params = identity.get("params")
    if not isinstance(params, dict):
        return False, ["params_unverified"], None

    wire_cap = params.get("wire_cap")
    if not isinstance(wire_cap, int) or isinstance(wire_cap, bool) or wire_cap <= 0:
        return False, ["params_unverified"], None

    lease_ms = params.get("lease_ms")
    if isinstance(lease_ms, bool) or not isinstance(lease_ms, (int, float)) or lease_ms <= 0:
        return False, ["params_unverified"], None

    # BLOQ 12: el sello esperado del adaptador se RECALCULA desde las fuentes del git_head; lo guardado en la
    # identidad solo se contrasta con ese recalculo, nunca se toma como verdad.
    try:
        exp_stamp = src.exp_stamp(git_head)
    except f03_common.StampSourceUnavailableError:
        return False, ["stamp_source_unavailable"], None
    expected_adapter = "dsbx-qa-exp1+" + str(exp_stamp)
    if len(expected_adapter) != 29 or params.get("adapter_ver_expected") != expected_adapter:
        return False, ["params_unverified"], None

    fixture_sha = params.get("fixture_sha256")
    if not isinstance(fixture_sha, str) or len(fixture_sha) != 64:
        return False, ["params_unverified"], None

    # BLOQ 12: se consumen EXACTAMENTE los bytes cuyo hash se verifica (blob del commit; si git no lo da, el fichero).
    fix_bytes = src.fixture_bytes(git_head)
    if fix_bytes is None:
        fixture_path = _find_fixture_path(root)
        if fixture_path is None:
            return False, ["params_unverified"], None
        fix_bytes = fixture_path.read_bytes()
    if hashlib.sha256(fix_bytes).hexdigest() != fixture_sha:
        return False, ["params_unverified"], None
    try:
        fixture = json.loads(fix_bytes.decode("utf-8"))
    except Exception:
        return False, ["params_unverified"], None
    if not isinstance(fixture, dict):
        return False, ["params_unverified"], None

    for ev in bridge_records:
        kind = ev.get("ev") or ev.get("event")
        if kind == "wire_cap_exceeded":
            return False, ["wire_cap_exceeded"], None
        if kind in ("poll", "result", "keepalive") and int(ev.get("body_len", 0) or 0) > wire_cap:
            return False, ["wire_cap_exceeded"], None
        if kind == "lost":
            return False, ["result_lost"], None
        if kind == "expire":
            return False, ["result_timeout"], None

    for srec in scenario_records:
        if srec.get("ev") == "operator_timeout":
            return False, ["operator_timeout"], None

    # BLOQ 13: la primera entrega de toda orden cuyo resultado se consume debe ser EXPLICITAMENTE no duplicada.
    for op in ops:
        if op.get("dup_raw") is not False:
            return False, ["dup_first_delivery"], None

    # T2 y BLOQ 13: la capacidad del observador, tambien con el estado real del nucleo (`failed/rows_cap`).
    cap_reasons = ("observer_capacity", "rows_cap")
    for j in jobs.values():
        if j.get("reason") in cap_reasons or any(p["reason"] in cap_reasons or p["read_s"].get("reason") in cap_reasons for p in j["pages"]):
            return False, ["observer_capacity"], None
        for r in j.get("rows", []):
            if r.get("row_kind") in cap_reasons or r.get("detail") in cap_reasons:
                return False, ["observer_capacity"], None
    for op in ops:
        if op.get("reason") in cap_reasons or op["read_s"].get("reason") in cap_reasons:
            return False, ["observer_capacity"], None

    # El observador de S3 (T12): `take_scene_prep(op="verify")` y `act_observe` con el contrato de S3 (BLOQ 14: sin `op`).
    verify_ops = [
        op for op in ops
        if op["verb"] == "take_scene_prep" and op["args_s"].get("op") == "verify" and op["status"] == "ok"
    ]
    act_obs_ops = [op for op in ops if op["verb"] == "act_observe" and op["status"] == "ok"]
    if not verify_ops or not _b6_observation_ops(ops):
        return False, ["artifact_unverified"], None
    for vop in verify_ops:
        if int(vop["read_n"].get("observer_ok_b", 0)) != 1:
            return False, ["artifact_unverified"], None
        if vop["read_s"].get("adapter_ver") != expected_adapter:
            return False, ["artifact_unverified"], None
        if vop["read_s"].get("observer_stamp") != expected_pv:
            return False, ["artifact_unverified"], None
    for aop in act_obs_ops:
        if int(aop["read_n"].get("backend_available_b", 0)) != 1:
            return False, ["artifact_unverified"], None
        if aop["read_s"].get("adapter_ver") != expected_adapter:
            return False, ["artifact_unverified"], None
        if aop["read_s"].get("core_ver") != expected_pv:
            return False, ["artifact_unverified"], None

    # Antes de consumir un trabajo: estado terminal, paginas unicas y completas, metadatos estables y total de
    # filas, como el consumidor comun (`f03_common.py:1140`).
    for j in jobs.values():
        pages = j.get("pages") or []
        if not pages:
            continue
        states = {p["read_s"].get("state") for p in pages}
        if not states <= {"done", "stopped", "failed", "expired"}:
            return False, ["job_pages_not_terminal"], None
        if len(states) != 1:
            return False, ["job_pages_inconsistent_terminal_state"], None
        _meta_keys = ("state", "reason")
        for mk_ in _meta_keys:
            if len({p["read_s"].get(mk_) for p in pages}) > 1:
                return False, ["job_pages_inconsistent_terminal_state"], None
        for nk_ in ("end_tick_ms", "onjobend_tick_ms", "released_tick_ms"):
            vals_ = {p["read_n"].get(nk_) for p in pages if nk_ in p["read_n"]}
            if len(vals_) > 1:
                return False, ["job_pages_inconsistent_terminal_state"], None
        page_ns = [int(p["read_n"].get("page_n", -1)) for p in pages]
        pages_n_vals = {int(p["read_n"].get("pages_n", -1)) for p in pages}
        totals = {int(p["read_n"].get("rows_total_n", -1)) for p in pages}
        n_rows = sum(len(p["read_rows"]) for p in pages)
        if len(pages_n_vals) != 1 or sorted(page_ns) != list(range(next(iter(pages_n_vals)))):
            return False, ["job_pages_incomplete"], None
        if len(totals) != 1 or next(iter(totals)) != n_rows:
            return False, ["job_pages_incomplete"], None

    _hold = params.get("hold_ms", 2000.0)
    return True, [], {
        "fixture": fixture,
        "hold_ms": float(_hold) if isinstance(_hold, (int, float)) and not isinstance(_hold, bool) else 2000.0,
        "lease_ms": float(lease_ms),
        "git_head": git_head,
        "sources": src,
        "expected_adapter": expected_adapter,
    }


def _calibrate_peer_clock(bundle, peer, stage, rep, extent=None, gen=None):
    """Calibracion por intervalos [theta_lo, theta_hi] enlazada con respuestas CRUDAS de `take_clock_ping` (BLOQ 4).

    Cada `clock_pair` del escenario tiene que corresponder a una orden real del puente (mismo tick y frame crudos del
    peer, misma instancia) cuyo intervalo [deliver, result] en `t_ms` del arnes contiene lo declarado; el intervalo se
    calcula del puente, no de lo declarado. Los pings deben rodear las filas de la toma (frames y ticks del peer)."""
    pairs = [
        p for p in bundle["clock_pairs"]
        if p.get("peer") == peer and p.get("stage") == stage and int(p.get("rep", 0)) == int(rep)
    ]
    if len(pairs) < 2:
        return None, "insufficient_clock_pings"

    linked = []
    seen_ops = set()
    for pr in pairs:
        try:
            key = (peer, float(pr["peer_tick_ms"]), int(pr["peer_frame"]))
            h_send = float(pr["h_send_ms"])
            h_recv = float(pr["h_recv_ms"])
        except Exception:
            return None, "invalid_clock_ping_fields"
        cands = [v for v in bundle["pings"].values()
                 if v["peer"] == peer and v["peer_tick_ms"] == key[1] and v["peer_frame"] == key[2]]
        if not cands:
            return None, "clock_pair_without_raw_ping"
        def _rank(v):
            return (0 if (not pr.get("inst") or v["inst"] == pr.get("inst")) else 1,
                    0 if (pr.get("epoch") is None or v["gen"] == int(pr["epoch"])) else 1)
        cands.sort(key=_rank)
        pg = cands[0]
        if pr.get("inst") and pr.get("inst") != pg["inst"]:
            return None, "clock_pair_inst_differs_from_raw_ping"
        if h_recv < h_send:
            return None, "negative_clock_ping_rtt"
        if h_send > pg["t_lo"] + 1.0 or pg["t_hi"] > h_recv + 1.0:
            return None, "clock_pair_outside_raw_ping_interval"
        if pg["op_id"] in seen_ops:
            return None, "clock_ping_duplicated"
        seen_ops.add(pg["op_id"])
        use = bundle["ping_use"].setdefault(pg["op_id"], (stage, int(rep), peer))
        if use != (stage, int(rep), peer):
            return None, "clock_ping_reused_across_calibrations"
        linked.append((pr, pg))

    insts = {pg["inst"] for _pr, pg in linked}
    gens = {pg["gen"] for _pr, pg in linked}
    epochs = {int(pr.get("epoch", 0)) for pr, _pg in linked if pr.get("epoch") is not None}
    if len(insts) > 1 or len(gens) > 1 or len(epochs) > 1:
        return None, "peer_epoch_or_inst_changed_in_calibration"
    if gen is not None and gens != {gen}:
        return None, "peer_epoch_or_inst_changed_in_calibration"

    if extent is not None:
        f_lo, f_hi, t_lo, t_hi = extent
        before = [pg for _pr, pg in linked if pg["peer_frame"] < f_lo and pg["peer_tick_ms"] < t_lo]
        after = [pg for _pr, pg in linked if pg["peer_frame"] > f_hi and pg["peer_tick_ms"] > t_hi]
        if len(before) + len(after) != len(linked):
            return None, "clock_ping_inside_or_misordered_vs_take_rows"
        if not before or not after:
            return None, "clock_pings_not_bracketing_take_rows"

    theta_lo = -math.inf
    theta_hi = math.inf
    for _pr, pg in linked:
        lo_i = pg["t_lo"] - pg["peer_tick_ms"]
        hi_i = pg["t_hi"] - pg["peer_tick_ms"]
        if lo_i > theta_lo:
            theta_lo = lo_i
        if hi_i < theta_hi:
            theta_hi = hi_i

    if theta_lo > theta_hi:
        return None, "empty_clock_calibration_intersection"
    width = theta_hi - theta_lo
    if width > 40.0:
        return None, "clock_calibration_width_gt_40ms"

    return {
        "theta_lo": theta_lo,
        "theta_hi": theta_hi,
        "width": width,
        "inst": next(iter(insts), ""),
        "epoch": next(iter(epochs), 0),
        "gen": next(iter(gens), 1),
    }, None


def _project_interval(tick_lo, tick_hi, cal):
    return tick_lo + cal["theta_lo"], tick_hi + cal["theta_hi"]


def _collect_take_bundles(ops, jobs, scenario_records, timeline):
    """Agrupa operaciones, filas crudas, estimulos y metadatos por toma, identificada por `(gen, take_id)` (BLOQ 2).

    `gen` es la generacion del servidor observada en el puente (reinicio de epoch logico o nueva instancia de proceso);
    el mismo `take_id` completo en una generacion nueva es otra toma. Los registros del escenario se asignan por orden
    de fichero: un estimulo pertenece a la ultima `take_meta` anterior con su `take_id`."""
    run_meta = {}
    clock_pairs = []
    metas_list = []
    latest = {}
    stim_by_idx = {}
    orphan_stim = []
    cut_raw = []
    rej_raw = []

    for rec in scenario_records:
        k = rec.get("kind")
        if k == "run_meta":
            run_meta = dict(rec)
        elif k == "clock_pair":
            clock_pairs.append(rec)
        elif k == "take_meta":
            tid = rec.get("take_id", "")
            if tid:
                latest[tid] = len(metas_list)
                metas_list.append(dict(rec))
        elif k == "stimulus":
            tid = rec.get("take_id", "")
            if tid in latest:
                stim_by_idx.setdefault(latest[tid], []).append(rec)
            else:
                orphan_stim.append(rec)
        elif k == "cut_window":
            cut_raw.append((dict(rec), latest.get(rec.get("take_id", ""))))
        elif k == "key_rejection":
            rej_raw.append((dict(rec), latest.get(rec.get("take_id", ""))))

    first_meta_idx = {}
    for idx, m in enumerate(metas_list):
        first_meta_idx.setdefault(m.get("take_id", ""), idx)
    for rec in orphan_stim:
        idx = first_meta_idx.get(rec.get("take_id", ""))
        if idx is not None:
            stim_by_idx.setdefault(idx, []).append(rec)

    gens_by_tid = {}
    for j in jobs.values():
        if j["verb"] in ("take_arm", "take_srv_observe_start", "take_cli_watch_start") and j.get("take_id"):
            gens_by_tid.setdefault(j["take_id"], set()).add(j["gen"])

    take_metas = {}
    take_order = []
    stimuli_by_take = {}
    keys_by_idx = {}
    collisions = []
    seen_count = {}
    prev_gen = 1
    for idx, meta in enumerate(metas_list):
        tid = meta.get("take_id", "")
        gens = sorted(gens_by_tid.get(tid, ()))
        n_prev = seen_count.get(tid, 0)
        seen_count[tid] = n_prev + 1
        if n_prev < len(gens):
            gen = gens[n_prev]
        elif gens:
            gen = gens[-1]
        else:
            gen = prev_gen
        prev_gen = gen
        key = (gen, tid)
        keys_by_idx[idx] = key
        if key in take_metas:
            collisions.append(key)
            continue
        take_metas[key] = meta
        take_order.append(key)
        stimuli_by_take[key] = list(stim_by_idx.get(idx, []))

    cut_windows = []
    for rec, idx in cut_raw:
        rec["_key"] = keys_by_idx.get(idx)
        cut_windows.append(rec)
    key_rejections = []
    for rec, idx in rej_raw:
        rec["_key"] = keys_by_idx.get(idx)
        key_rejections.append(rec)

    arm_jobs_by_take = {}
    srv_obs_rows = []
    cli_watch_rows = []
    srv_obs_jobs = []
    cli_watch_jobs = []
    for j in jobs.values():
        v = j["verb"]
        if v == "take_arm":
            arm_jobs_by_take.setdefault((j["gen"], j.get("take_id", "")), []).append(j)
        elif v == "take_srv_observe_start":
            srv_obs_jobs.append(j)
            for r in j["rows"]:
                r_copy = dict(r)
                r_copy["_watch_take_id"] = j.get("take_id", "")
                r_copy["_watch_job_id"] = j["job_id"]
                r_copy["_gen"] = j["gen"]
                srv_obs_rows.append(r_copy)
        elif v == "take_cli_watch_start":
            cli_watch_jobs.append(j)
            for r in j["rows"]:
                r_copy = dict(r)
                r_copy["_watch_take_id"] = j.get("take_id", "")
                r_copy["_watch_job_id"] = j["job_id"]
                r_copy["_gen"] = j["gen"]
                cli_watch_rows.append(r_copy)

    return {
        "run_meta": run_meta,
        "clock_pairs": clock_pairs,
        "take_metas": take_metas,
        "take_order": take_order,
        "identity_collisions": collisions,
        "stimuli_by_take": stimuli_by_take,
        "cut_windows": cut_windows,
        "key_rejections": key_rejections,
        "arm_jobs_by_take": arm_jobs_by_take,
        "srv_obs_rows": srv_obs_rows,
        "cli_watch_rows": cli_watch_rows,
        "srv_obs_jobs": srv_obs_jobs,
        "cli_watch_jobs": cli_watch_jobs,
        "ops": ops,
        "timeline": timeline,
        "pings": _collect_pings(ops),
        "ping_use": {},
    }


def _get_take_slice(key, bundle, ops=None):
    """Extrae las filas de `take_arm`, `take_srv_observe_start` y `take_cli_watch_start` de una toma (gen, take_id)."""
    cache = bundle.setdefault("_slice_cache", {})
    if key in cache:
        return cache[key]
    gen, take_id = key
    meta = bundle["take_metas"].get(key, {})
    arm_list = bundle["arm_jobs_by_take"].get(key, [])
    arm_job = arm_list[0] if arm_list else None
    arm_rows = arm_job["rows"] if arm_job else []

    s_lo = meta.get("srv_frame_lo")
    s_hi = meta.get("srv_frame_hi")
    c_lo = meta.get("cli_frame_lo")
    c_hi = meta.get("cli_frame_hi")

    # Un observador compartido por varias tomas (p. ej. `ack2`/`new`) no es reutilizacion de muestras: cuando la
    # toma declara su ventana de frames, las filas se atribuyen por ventana y por par, no por dueno del watch.
    if s_lo is not None and s_hi is not None:
        srv_rows = [
            r for r in bundle["srv_obs_rows"]
            if r["_gen"] == gen
            and (
                s_lo <= int(r.get("srv_frame", 0)) <= s_hi
                or (r.get("subject_id") == take_id and r.get("row_kind") in ("take_terminal", "cleanup_done"))
            )
        ]
    else:
        srv_rows = [
            r for r in bundle["srv_obs_rows"]
            if r["_gen"] == gen
            and (
                r.get("_watch_take_id") == take_id
                or (r.get("subject_id") == take_id and r.get("row_kind") in ("take_terminal", "cleanup_done"))
            )
        ]
    if c_lo is not None and c_hi is not None:
        cli_rows = [
            r for r in bundle["cli_watch_rows"]
            if r["_gen"] == gen
            and (
                c_lo <= int(r.get("cli_frame", 0)) <= c_hi
                or r.get("ack_req_take_id") == take_id
                or r.get("detail") == take_id
            )
        ]
    else:
        cli_rows = [
            r for r in bundle["cli_watch_rows"]
            if r["_gen"] == gen
            and (
                r.get("_watch_take_id") == take_id
                or r.get("ack_req_take_id") == take_id
            )
        ]
    out = {
        "key": key,
        "gen": gen,
        "take_id": take_id,
        "meta": meta,
        "arm_job": arm_job,
        "arm_rows": arm_rows,
        "srv_rows": srv_rows,
        "cli_rows": cli_rows,
        "stimuli": bundle["stimuli_by_take"].get(key, []),
    }
    cache[key] = out
    return out


def _compute_rep_start_intervals(tslice, srv_cal, cli_cal, fixture):
    """Calcula los intervalos de comienzo C(r), A(actor_1, r) y A(actor_2, r) en h_ms (§5 TOM-01, R5-N10)."""
    arm_rows = tslice["arm_rows"]
    srv_rows = tslice["srv_rows"]
    cli_rows = tslice["cli_rows"]
    meta = tslice["meta"]
    mode = meta.get("mode") or (tslice["arm_job"]["mode"] if tslice["arm_job"] else "rpc")

    go_sent_rows = [r for r in arm_rows if r.get("row_kind") == "go_sent"]
    dispatch_rows = [r for r in arm_rows if r.get("row_kind") == "dispatch"]
    if not go_sent_rows:
        return None, "missing", "missing_go_sent"
    go_sent = go_sent_rows[0]
    go_send_frame = int(go_sent.get("v1", go_sent.get("srv_frame", 0)))
    go_send_tick = float(go_sent.get("v2", go_sent.get("srv_tick_ms", 0.0)))
    sched_srv_tick = float(go_sent.get("v5", 0.0))
    sched_cli_tick = float(go_sent.get("v6", 0.0))

    if go_send_frame <= 0 or go_send_tick <= 0.0:
        return None, "fail", "fabricated_take_without_raw_ticks"

    disp_by_actor = {r.get("subject_id"): r for r in dispatch_rows}
    if "actor_1" not in disp_by_actor or "actor_2" not in disp_by_actor:
        return None, "fail", "missing_actor_dispatch_rows"

    d1_frame = int(disp_by_actor["actor_1"].get("v1", disp_by_actor["actor_1"].get("srv_frame", 0)))
    d2_frame = int(disp_by_actor["actor_2"].get("v1", disp_by_actor["actor_2"].get("srv_frame", 0)))
    d1_tick = float(disp_by_actor["actor_1"].get("srv_tick_ms", 0.0))
    d2_tick = float(disp_by_actor["actor_2"].get("srv_tick_ms", 0.0))

    if mode == "rpc":
        if d1_frame != go_send_frame or d2_frame != go_send_frame:
            return None, "fail", "dispatch_frame_mismatch_in_rpc_mode"
    elif mode == "common_time":
        if d1_frame != d2_frame:
            return None, "fail", "dispatch_actors_not_same_frame_in_common_time"
        if d1_tick < sched_srv_tick:
            return None, "fail", "common_time_dispatch_before_scheduled_tick"
        if abs(float(disp_by_actor["actor_1"].get("take_dtsum_ms", 0.0))) > 1e-3:
            return None, "fail", "common_time_zero_not_at_dispatch"
        # R4-N3: comprobar que el frame anterior del servidor estaba por debajo de sched_srv_tick_ms
        prior_srv = [
            r for r in (arm_rows + srv_rows)
            if int(r.get("srv_frame", 0)) < d1_frame and float(r.get("srv_tick_ms", 0.0)) > 0.0
        ]
        if not prior_srv:
            return None, "missing", "common_time_missing_pre_dispatch_srv_sample"
        max_prior_tick = max(float(r.get("srv_tick_ms", 0.0)) for r in prior_srv)
        if max_prior_tick >= sched_srv_tick:
            return None, "fail", "common_time_not_first_frame_reaching_sched_tick"
    else:
        return None, "fail", "unknown_take_arm_mode"

    go_recv_rows = [r for r in cli_rows if r.get("row_kind") == "go_recv"]
    go_deliver_rows = [r for r in cli_rows if r.get("row_kind") == "go_deliver"]
    if not go_recv_rows or not go_deliver_rows:
        return None, "missing", "missing_go_recv_or_deliver"
    go_recv = go_recv_rows[0]
    go_deliver = go_deliver_rows[0]
    go_recv_tick = float(go_recv.get("cli_tick_ms", 0.0))
    go_deliver_tick = float(go_deliver.get("cli_tick_ms", 0.0))
    if go_recv_tick <= 0.0 or go_deliver_tick < go_recv_tick:
        return None, "fail", "invalid_go_recv_or_deliver_tick"

    if mode == "common_time":
        if go_deliver_tick > sched_cli_tick:
            return None, "fail", "common_time_go_delivered_after_scheduled_tick"
        if (sched_cli_tick - go_recv_tick) < 750.0:
            return None, "fail", "common_time_go_not_sent_ahead_of_schedule"

    # C(r): intervalo entre última frame_sample con sandbox_cam_active_b == 0 y primera con == 1
    # sin exigir que siga a go_recv (§5 TOM-01).
    frame_samples = sorted(
        [r for r in cli_rows if r.get("row_kind") == "frame_sample"],
        key=lambda r: int(r.get("cli_frame", 0)),
    )
    pos_cam_idx = None
    for idx, r in enumerate(frame_samples):
        if int(r.get("sandbox_cam_active_b", 0)) == 1:
            pos_cam_idx = idx
            break
    if pos_cam_idx is None:
        return None, "missing", "missing_cam_positive_sample"
    if pos_cam_idx == 0 or int(frame_samples[pos_cam_idx - 1].get("sandbox_cam_active_b", 1)) != 0:
        return None, "missing", "missing_cam_pre_start_negative_sample"

    cam_neg = frame_samples[pos_cam_idx - 1]
    cam_pos = frame_samples[pos_cam_idx]
    if mode == "common_time" and float(cam_pos.get("cli_tick_ms", 0.0)) < sched_cli_tick:
        return None, "fail", "common_time_cam_activated_before_scheduled_tick"

    c_lo_h, c_hi_h = _project_interval(
        float(cam_neg["cli_tick_ms"]),
        float(cam_pos["cli_tick_ms"]),
        cli_cal,
    )

    # A(actor_1, r): desde la ultima muestra en reposo anterior al despacho (C14), no desde la marca.
    act1_samples = sorted(
        [r for r in srv_rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1"],
        key=lambda r: int(r.get("srv_frame", 0)),
    )
    rest_ref = None
    for r in act1_samples:
        if int(r.get("srv_frame", 0)) < d1_frame and float(r.get("v4", 0.0)) <= 0.01:
            rest_ref = [float(r.get("v1", 0.0)), float(r.get("v2", 0.0)), float(r.get("v3", 0.0))]
    if rest_ref is None and act1_samples:
        r0 = act1_samples[0]
        rest_ref = [float(r0.get("v1", 0.0)), float(r0.get("v2", 0.0)), float(r0.get("v3", 0.0))]
    pos_a1_idx = None
    for idx, r in enumerate(act1_samples):
        pos_r = [float(r.get("v1", 0.0)), float(r.get("v2", 0.0)), float(r.get("v3", 0.0))]
        disp_m = _dist3(pos_r, rest_ref) if rest_ref else 0.0
        speed = float(r.get("v4", 0.0))
        if speed > 0.01 or disp_m >= 0.05:
            pos_a1_idx = idx
            break
    if pos_a1_idx is None:
        return None, "missing", "missing_actor1_positive_sample"
    if pos_a1_idx == 0:
        return None, "missing", "missing_actor1_pre_start_negative_sample"
    a1_neg = act1_samples[pos_a1_idx - 1]
    a1_pos = act1_samples[pos_a1_idx]
    a1_lo_h, a1_hi_h = _project_interval(
        float(a1_neg["srv_tick_ms"]),
        float(a1_pos["srv_tick_ms"]),
        srv_cal,
    )

    # A(actor_2, r): instancia nueva respecto de referencia pre-GO, cb_emote_id_n == 13,
    # cb_cmd_id_n == 1051 y cb_state_n != STATE_NONE (0) (R4-N5).
    act2_samples = sorted(
        [r for r in srv_rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_2"],
        key=lambda r: int(r.get("srv_frame", 0)),
    )
    pre_go_a2 = [r for r in act2_samples if int(r.get("srv_frame", 0)) < d2_frame]
    if not pre_go_a2:
        return None, "missing", "missing_actor2_pre_go_reference_sample"
    ref_inst_n = int(pre_go_a2[-1].get("v8", 0))

    pos_a2_idx = None
    for idx, r in enumerate(act2_samples):
        cb_state = int(r.get("v5", 0))
        cb_cmd = int(r.get("v6", 0))
        cb_emote = int(r.get("v7", 0))
        cb_inst = int(r.get("v8", 0))
        if cb_inst > ref_inst_n and cb_emote == 13 and cb_cmd == 1051 and cb_state != 0:
            pos_a2_idx = idx
            break
    if pos_a2_idx is None:
        return None, "missing", "missing_actor2_positive_sample"
    if pos_a2_idx == 0:
        return None, "missing", "missing_actor2_pre_start_negative_sample"
    a2_neg = act2_samples[pos_a2_idx - 1]
    a2_pos = act2_samples[pos_a2_idx]
    a2_lo_h, a2_hi_h = _project_interval(
        float(a2_neg["srv_tick_ms"]),
        float(a2_pos["srv_tick_ms"]),
        srv_cal,
    )

    # Desfase Δ_i(r) = A(actor_i, r) - C(r) en h_ms:
    # [delta_lo, delta_hi] = [a_lo_h - c_hi_h, a_hi_h - c_lo_h]
    d1_lo = a1_lo_h - c_hi_h
    d1_hi = a1_hi_h - c_lo_h
    d2_lo = a2_lo_h - c_hi_h
    d2_hi = a2_hi_h - c_lo_h

    # Entrega de la atribución causal: de la emisión del GO en servidor a go_deliver en cliente (R5-N6)
    go_send_lo_h, go_send_hi_h = _project_interval(go_send_tick, go_send_tick, srv_cal)
    go_deliv_lo_h, go_deliv_hi_h = _project_interval(go_deliver_tick, go_deliver_tick, cli_cal)
    deliv_lo = go_deliv_lo_h - go_send_hi_h
    deliv_hi = go_deliv_hi_h - go_send_lo_h
    deliv_mid = 0.5 * (deliv_lo + deliv_hi)

    # Desfase residual sin entrega: (A(actor_i, r) - go_send) - (C(r) - go_deliver)
    res1_lo = (float(a1_neg["srv_tick_ms"]) - go_send_tick) - (float(cam_pos["cli_tick_ms"]) - go_deliver_tick)
    res1_hi = (float(a1_pos["srv_tick_ms"]) - go_send_tick) - (float(cam_neg["cli_tick_ms"]) - go_deliver_tick)
    res2_lo = (float(a2_neg["srv_tick_ms"]) - go_send_tick) - (float(cam_pos["cli_tick_ms"]) - go_deliver_tick)
    res2_hi = (float(a2_pos["srv_tick_ms"]) - go_send_tick) - (float(cam_neg["cli_tick_ms"]) - go_deliver_tick)

    # Desfase en tres partes (diagnostico, sin efecto en el veredicto; Q4
    # sigue juzgando el total): entrega (envio del RPC en el servidor frente
    # a recepcion en el cliente), aplicacion en el cliente (recepcion frente
    # al frame en que la camara aplica) y reaccion de cada actor (orden en
    # el servidor frente a su primer movimiento o gesto). Cada parte es un
    # intervalo en h_ms y su cota de error es su anchura.
    _gr_lo_h, _gr_hi_h = _project_interval(go_recv_tick, go_recv_tick, cli_cal)
    _dp1_lo_h, _dp1_hi_h = _project_interval(d1_tick, d1_tick, srv_cal)
    _dp2_lo_h, _dp2_hi_h = _project_interval(d2_tick, d2_tick, srv_cal)

    return {
        "c_interval_h": (c_lo_h, c_hi_h),
        "a1_interval_h": (a1_lo_h, a1_hi_h),
        "a2_interval_h": (a2_lo_h, a2_hi_h),
        "d1_interval_ms": (d1_lo, d1_hi),
        "d2_interval_ms": (d2_lo, d2_hi),
        "entrega_interval_ms": (_gr_lo_h - go_send_hi_h, _gr_hi_h - go_send_lo_h),
        "aplicacion_interval_ms": (c_lo_h - _gr_hi_h, c_hi_h - _gr_lo_h),
        "reaccion1_interval_ms": (a1_lo_h - _dp1_hi_h, a1_hi_h - _dp1_lo_h),
        "reaccion2_interval_ms": (a2_lo_h - _dp2_hi_h, a2_hi_h - _dp2_lo_h),
        "res1_interval_ms": (res1_lo, res1_hi),
        "res2_interval_ms": (res2_lo, res2_hi),
        "deliv_mid_ms": deliv_mid,
        "go_recv_tick_ms": go_recv_tick,
        "go_deliver_tick_ms": go_deliver_tick,
        "cam_neg": cam_neg,
        "cam_pos": cam_pos,
        "a1_neg": a1_neg,
        "a1_pos": a1_pos,
        "a2_neg": a2_neg,
        "a2_pos": a2_pos,
    }, "ok", None


def _series_variation_bounds(rep_metrics, key):
    """Calcula las cotas [var_lo, var_hi] de la variación entre las repeticiones de una serie."""
    intervals = [m[key] for m in rep_metrics]
    var_hi = 0.0
    var_lo = 0.0
    for i in range(len(intervals)):
        for j in range(len(intervals)):
            if i == j:
                continue
            hi_diff = intervals[i][1] - intervals[j][0]
            lo_diff = max(0.0, intervals[i][0] - intervals[j][1])
            if hi_diff > var_hi:
                var_hi = hi_diff
            if lo_diff > var_lo:
                var_lo = lo_diff
    return var_lo, var_hi


def _evaluate_series_tom01(stage_name, reps_expected, bundle, ops, fixture):
    """Evalúa una tanda de 3 repeticiones (`S1`, `S1sel` o `S1c`) para TOM-01."""
    keys = _stage_keys(bundle, stage_name)
    if len(keys) < reps_expected:
        return None, "missing", f"{stage_name}_missing_repetitions"

    rep_metrics = []
    for idx, key in enumerate(keys[:reps_expected], start=1):
        tslice = _get_take_slice(key, bundle, ops)
        rep_no = int(tslice["meta"].get("rep", idx))
        t_state, _t_row = _take_terminal(tslice, bundle)
        if t_state == "duplicate":
            return None, "fail", f"{stage_name}_r{rep_no}_duplicate_take_terminal"
        srv_cal, cli_cal, err = _calibrate_take(bundle, tslice, stage_name, rep_no)
        if err is not None:
            return None, "missing", f"{stage_name}_r{rep_no}_{err}"
        if t_state == "missing":
            return None, "missing", f"{stage_name}_r{rep_no}_missing_take_terminal"

        _fs = sorted([r for r in tslice["cli_rows"] if r.get("row_kind") == "frame_sample"],
                     key=lambda r: int(r.get("cli_frame", 0)))
        if any(float(b["cli_tick_ms"]) <= float(a["cli_tick_ms"]) for a, b in zip(_fs, _fs[1:])):
            return None, "fail", f"{stage_name}_r{rep_no}_non_monotonic_frame_ticks"
        m, st, reason = _compute_rep_start_intervals(tslice, srv_cal, cli_cal, fixture)
        if st != "ok":
            return None, st, f"{stage_name}_r{rep_no}_{reason}"
        _t_state, t_row = _take_terminal(tslice, bundle)
        if t_row is not None and (int(t_row.get("v6", 0)) != 1 or int(t_row.get("v7", 0)) != 1):
            return None, "fail", f"{stage_name}_r{rep_no}_terminal_transitions_or_restorations_not_single"
        rep_metrics.append(m)

    v1_lo, v1_hi = _series_variation_bounds(rep_metrics, "d1_interval_ms")
    v2_lo, v2_hi = _series_variation_bounds(rep_metrics, "d2_interval_ms")
    r1_lo, r1_hi = _series_variation_bounds(rep_metrics, "res1_interval_ms")
    r2_lo, r2_hi = _series_variation_bounds(rep_metrics, "res2_interval_ms")

    return {
        "reps": rep_metrics,
        "var_lo": max(v1_lo, v2_lo),
        "var_hi": max(v1_hi, v2_hi),
        "res_lo": max(r1_lo, r2_lo),
        "res_hi": max(r1_hi, r2_hi),
    }, "ok", None


def _q4_precarga_gap(tslice):
    """Hueco de acreditacion del mecanismo Q4 con FTO 0 y precarga en una toma.

    Evidencia (ver `_encargo/r7/CONTRATO_q4.md`): filas `actor_state` del
    observador del servidor, con `v1 = dormido_b` (0 = despierto),
    `v2 = fto`, `v3 = comportamiento de waypoints` (0 = HALT, 3 = ONCE) y
    `v4 = n de waypoints`. Devuelve el motivo de `missing` o None si la
    toma acredita: cada actor despierto antes de bajar el FTO, el FTO en 0
    desde la bajada, el camino en HALT antes del GO y un GO que solo pasa
    a ONCE con el mismo numero de waypoints."""
    states = sorted(
        [r for r in tslice["srv_rows"] if r.get("row_kind") == "actor_state"],
        key=lambda r: (int(r.get("srv_frame", 0)), float(r.get("srv_tick_ms", 0.0))),
    )
    if not states:
        return "q4_precarga_sin_evidencia"
    go_rows = [r for r in tslice["arm_rows"] if r.get("row_kind") == "go_sent"]
    if not go_rows:
        return "q4_precarga_sin_evidencia"
    go_tick = float(go_rows[0].get("v2", go_rows[0].get("srv_tick_ms", 0.0)))
    drops = [float(r.get("srv_tick_ms", 0.0)) for r in states if float(r.get("v2", -1.0)) == 0.0]
    if not drops:
        return "q4_fto_no_quedo_en_0"
    drop_tick = min(drops)
    for actor in ("actor_1", "actor_2"):
        pre = [r for r in states if r.get("subject_id") == actor and float(r.get("srv_tick_ms", 0.0)) < drop_tick]
        if not pre or int(pre[-1].get("v1", 1)) != 0:
            return "q4_actor_no_despierto_antes_de_fto0"
    if any(float(r.get("v2", -1.0)) != 0.0 for r in states if float(r.get("srv_tick_ms", 0.0)) >= drop_tick):
        return "q4_fto_no_quedo_en_0"
    halts = [
        r for r in states
        if drop_tick <= float(r.get("srv_tick_ms", 0.0)) < go_tick
        and int(r.get("v3", -1)) == 0 and float(r.get("v4", 0.0)) >= 1.0
    ]
    if not halts:
        return "q4_sin_precarga_en_halt"
    halt_wp = float(halts[-1].get("v4", 0.0))
    onces = [r for r in states if int(r.get("v3", -1)) == 3]
    if not onces:
        return "q4_go_no_acredita_once"
    if float(onces[0].get("srv_tick_ms", 0.0)) < go_tick:
        return "q4_go_no_solo_paso_a_once"
    if float(onces[0].get("v4", 0.0)) != halt_wp:
        return "q4_go_cargo_waypoints"
    return None


def _desfase_entries(stage_name, series_res):
    """Partes del desfase por repeticion para `metrics` (diagnostico)."""
    out = []
    for idx, m in enumerate(series_res["reps"], start=1):
        entry = {"stage": stage_name, "rep": idx}
        for key, name in (
            ("entrega_interval_ms", "entrega"),
            ("aplicacion_interval_ms", "aplicacion"),
            ("reaccion1_interval_ms", "reaccion_actor_1"),
            ("reaccion2_interval_ms", "reaccion_actor_2"),
        ):
            lo, hi = m[key]
            entry[name] = [round(float(lo), 2), round(float(hi), 2)]
            entry[name + "_error_ms"] = round(float(hi) - float(lo), 2)
        out.append(entry)
    return out


def _eval_tom_01(bundle, ops, fixture):
    """TOM-01 — disparo conjunto, desfase por intervalos y seleccion del canal (§5 TOM-01, R4-N3..N5, R5-N6, R5-N10, T7, T9).

    Devuelve `(check, canal)`: el canal ("rpc" | "common_time") solo se fija si el check pasa, una sola vez, y es el que
    consumen TOM-02, TOM-04 y TOM-05 (BLOQ 6). Las dos series se ejecutan siempre (T9, `brief:380`); la reserva solo
    decide el canal cuando `rpc` no cumple."""
    # T9: las dos series se ejecutan siempre; solo la seleccionada alimenta TOM-02, TOM-04 y TOM-05.
    # Ejecucion completa de cada etapa obligatoria (Sol 4) y de la replica common_time (T9): toma a toma.
    _prev_arm_idx = -1
    for fallback_stage in ("S1sel", "S1c", "S2c"):
        fb_keys = _stage_keys(bundle, fallback_stage)
        if len(fb_keys) < 3:
            return _chk("TOM-01", "missing", reason=f"{fallback_stage}_fallback_series_not_executed"), None
        for _k in fb_keys[:3]:
            _ts = _get_take_slice(_k, bundle, ops)
            _rep = int(_ts["meta"].get("rep", 0))
            _pfx = f"{fallback_stage}_r{_rep}"
            if _ts["arm_job"] is None or not any(r.get("row_kind") == "go_sent" for r in _ts["arm_rows"]):
                return _chk("TOM-01", "missing", reason=f"{_pfx}_fallback_series_not_executed"), None
            if not any(r.get("row_kind") == "dispatch" and r.get("subject_id") == "actor_2" for r in _ts["arm_rows"]) \
                    or not any(r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_2" for r in _ts["srv_rows"]) \
                    or not any(r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1" for r in _ts["srv_rows"]) \
                    or not any(r.get("row_kind") == "director_sample" for r in _ts["srv_rows"]) \
                    or not any(r.get("row_kind") == "frame_sample" and int(r.get("sandbox_cam_active_b", 0)) == 1 for r in _ts["cli_rows"]):
                return _chk("TOM-01", "missing", reason=f"{_pfx}_actor2_execution_not_observed"), None
            _tst_c, _trow_c = _take_terminal(_ts, bundle)
            if _tst_c != "ok":
                return _chk("TOM-01", "missing", reason=f"{_pfx}_fallback_take_without_terminal"), None
            if fallback_stage == "S1sel":
                # El reset de cada toma se busca tras el armado de la toma anterior de la serie
                # de reserva, tambien para la primera de S1c: no vale cualquier reset anterior.
                _prev_arm_idx = _ts["arm_job"]["start_op"]["res_idx"]
            if fallback_stage in ("S1c", "S2c"):
                if not any(r.get("row_kind") == "melee_hit" for r in _ts["srv_rows"]):
                    return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_missing_melee"), None
                _prior = _raw_prior_allow(_ts)
                if _prior is None:
                    return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_missing_raw_prior"), None
                # Los previos de la replica son `true/false/true` por repeticion (T9, brief:380),
                # no basta con que exista una lectura previa.
                if int(_prior[0]) != (1 if _rep in (1, 3) else 0):
                    return _chk("TOM-01", "fail", reason=f"{_pfx}_common_time_replica_prior_not_true_false_true"), None
                # La vigilancia hasta >= 4800 ms se mide en el tick crudo desde el despacho, no
                # con el `take_dtsum_ms` declarado por la sonda.
                _disp_ts = [r for r in _ts["arm_rows"] if r.get("row_kind") == "dispatch"]
                _watch_end = max([float(r.get("srv_tick_ms", 0.0)) for r in _ts["srv_rows"]
                                  if r.get("row_kind") in ("act_sample", "director_sample")] or [0.0])
                if not _disp_ts or _watch_end - float(_disp_ts[0].get("srv_tick_ms", 0.0)) < 4800.0:
                    return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_watch_lt_4800ms"), None
                # Ejecucion completa de la replica (T9, brief:380), no presencia de tipos:
                # camara continua desde C(r) hasta la parada, comienzo y movimiento continuo
                # de `actor_1` como en el canal, y vigilancia continua hasta >= 4800 ms.
                _disp_tick_r = float(_disp_ts[0].get("srv_tick_ms", 0.0))
                _srv_watch = sorted(float(r.get("srv_tick_ms", 0.0)) for r in _ts["srv_rows"]
                                    if r.get("row_kind") in ("act_sample", "director_sample")
                                    and float(r.get("srv_tick_ms", 0.0)) >= _disp_tick_r - 100.0)
                if _coverage_insufficient(_srv_watch, _disp_tick_r, _disp_tick_r + 4800.0):
                    return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_watch_not_continuous_to_4800ms"), None
                _act_r = sorted([r for r in _ts["srv_rows"] if r.get("row_kind") == "act_sample"
                                 and r.get("subject_id") == "actor_1"],
                                key=lambda r: float(r.get("take_dtsum_ms", 0.0)))
                if len(_act_r) < 3:
                    return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_actor1_execution_not_observed"), None
                if _actor1_stalled(_act_r, fixture["actors"][0].get("dest_pos_m", fixture["actors"][0]["mark_pos_m"])):
                    return _chk("TOM-01", "fail", reason=f"{_pfx}_common_time_replica_actor1_stalled"), None
                _moved_r = max(_dist3([r.get("v1", 0.0), r.get("v2", 0.0), r.get("v3", 0.0)],
                                      [_act_r[0].get("v1", 0.0), _act_r[0].get("v2", 0.0), _act_r[0].get("v3", 0.0)])
                               for r in _act_r)
                if _moved_r <= 0.05:
                    return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_actor1_execution_not_observed"), None
                _frames_r = sorted([r for r in _ts["cli_rows"] if r.get("row_kind") == "frame_sample"
                                    and int(r.get("sandbox_cam_active_b", 0)) == 1],
                                   key=lambda r: float(r.get("cli_tick_ms", 0.0)))
                _fticks_r = [float(r.get("cli_tick_ms", 0.0)) for r in _frames_r]
                if len(_frames_r) < 10 or not _fticks_r or _fticks_r[-1] - _fticks_r[0] < 2000.0 \
                        or _coverage_insufficient(_fticks_r, _fticks_r[0], _fticks_r[-1]):
                    return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_camera_not_continuous"), None
                _arm_idx = _ts["arm_job"]["start_op"]["res_idx"]
                _resets = [op for op in ops if op["verb"] == "take_scene_prep"
                           and op["args_s"].get("op") == "reset" and op["status"] == "ok"
                           and _prev_arm_idx < op["res_idx"] < _arm_idx]
                _obs = _b6_observation_ops(ops)
                if not _resets or not any(_resets[-1]["res_idx"] < o["res_idx"] < _arm_idx for o in _obs):
                    return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_missing_reset_or_fresh_observation"), None
                if fallback_stage == "S1c":
                    if not any(op["verb"] == "take_stop" and op["status"] == "ok"
                               and op["args_s"].get("take_id") == _k[1] for op in ops):
                        return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_missing_web_stop_order"), None
                elif not any(r.get("row_kind") == "ack_recv" and r.get("ack_req_take_id") == _k[1]
                             and r.get("ack_req_state") == "parada" and r.get("ack_req_origin") == "juego"
                             and int(r.get("ack_req_epoch_n", 0)) == int(_ts["meta"].get("srv_epoch", 0) or 0)
                             for r in _ts["cli_rows"]):
                    return _chk("TOM-01", "missing", reason=f"{_pfx}_common_time_replica_missing_key_ack"), None
                _prev_arm_idx = _arm_idx

    s1_res, s1_st, s1_reason = _evaluate_series_tom01("S1", 3, bundle, ops, fixture)
    if s1_st != "ok":
        return _chk("TOM-01", s1_st, reason=s1_reason), None
    bundle["_tom01_diag"] = {"desfase": _desfase_entries("S1", s1_res), "q4_precarga": []}
    # Q4 con FTO 0 y precarga (decision de Guillermo, brief:478-501): por
    # toma, si la evidencia no acredita el mecanismo, la toma no vale para
    # Q4 (`missing`, nunca PASA). El umbral de 100 ms no se toca.
    for _qk in _stage_keys(bundle, "S1")[:3]:
        _qts = _get_take_slice(_qk, bundle, ops)
        _qrep = int(_qts["meta"].get("rep", 0))
        _gap = _q4_precarga_gap(_qts)
        bundle["_tom01_diag"]["q4_precarga"].append(
            {"stage": "S1", "rep": _qrep, "acreditada": _gap is None, "motivo": _gap or ""})
        if _gap is not None:
            return _chk("TOM-01", "missing", reason=f"S1_r{_qrep}_{_gap}"), None

    if s1_res["var_hi"] <= 100.0:
        return _chk(
            "TOM-01",
            "pass",
            observed={"active_mode": "rpc", "rpc_var_hi_ms": round(s1_res["var_hi"], 2)},
        ), "rpc"

    if s1_res["res_lo"] > 100.0:
        return _chk(
            "TOM-01",
            "fail",
            observed={"var_lo_ms": round(s1_res["var_lo"], 2), "res_lo_ms": round(s1_res["res_lo"], 2)},
            reason="rpc_local_variation_gt_100ms",
        ), None

    delivs_s1 = [m["deliv_mid_ms"] for m in s1_res["reps"]]
    deliv_spread_s1 = max(delivs_s1) - min(delivs_s1) if delivs_s1 else 0.0

    if s1_res["var_lo"] > 100.0 and s1_res["res_hi"] <= 100.0 and deliv_spread_s1 > 50.0:
        # T9 / R4-N4: la reserva solo vale si S1sel acredito la condicion causal y la serie common_time cumple.
        s1sel_res, s1sel_st, s1sel_reason = _evaluate_series_tom01("S1sel", 3, bundle, ops, fixture)
        if s1sel_st != "ok":
            return _chk("TOM-01", s1sel_st, reason=f"s1sel_{s1sel_reason}"), None
        sel_delays = [m["go_deliver_tick_ms"] - m["go_recv_tick_ms"] for m in s1sel_res["reps"]]
        if not (sel_delays[0] <= 20.0 and sel_delays[1] >= 120.0 and sel_delays[2] <= 20.0):
            return _chk("TOM-01", "fail", reason="s1sel_go_deliver_delay_pattern_invalid"), None
        if not (s1sel_res["var_lo"] > 100.0 and s1sel_res["res_hi"] <= 100.0):
            return _chk("TOM-01", "fail", reason="s1sel_causal_condition_not_accredited"), None

        s1c_res, s1c_st, s1c_reason = _evaluate_series_tom01("S1c", 3, bundle, ops, fixture)
        if s1c_st != "ok":
            return _chk("TOM-01", s1c_st, reason=f"s1c_{s1c_reason}"), None
        if s1c_res["res_lo"] > 100.0 or s1c_res["var_lo"] > 100.0:
            return _chk(
                "TOM-01",
                "fail",
                observed={"s1c_var_lo_ms": round(s1c_res["var_lo"], 2), "s1c_res_lo_ms": round(s1c_res["res_lo"], 2)},
                reason="common_time_variation_gt_100ms",
            ), None
        for _qk in _stage_keys(bundle, "S1c")[:3]:
            _qts = _get_take_slice(_qk, bundle, ops)
            _qrep = int(_qts["meta"].get("rep", 0))
            _gap = _q4_precarga_gap(_qts)
            bundle["_tom01_diag"]["q4_precarga"].append(
                {"stage": "S1c", "rep": _qrep, "acreditada": _gap is None, "motivo": _gap or ""})
            if _gap is not None:
                return _chk("TOM-01", "missing", reason=f"S1c_r{_qrep}_{_gap}"), None
        bundle["_tom01_diag"]["desfase"] += _desfase_entries("S1c", s1c_res)
        if s1c_res["var_hi"] <= 100.0:
            return _chk(
                "TOM-01",
                "pass",
                observed={
                    "active_mode": "common_time",
                    "rpc_var_lo_ms": round(s1_res["var_lo"], 2),
                    "common_time_var_hi_ms": round(s1c_res["var_hi"], 2),
                },
            ), "common_time"
        return _chk("TOM-01", "missing", reason="common_time_fallback_uncertain"), None

    if s1_res["var_lo"] > 100.0:
        return _chk("TOM-01", "fail", reason="variation_lower_bound_gt_100ms"), None

    return _chk(
        "TOM-01",
        "missing",
        observed={"var_lo_ms": round(s1_res["var_lo"], 2), "var_hi_ms": round(s1_res["var_hi"], 2)},
        reason="threshold_inside_uncertainty_interval",
    ), None


def _median_gap(ticks):
    """Intervalo mediano entre marcas ordenadas; 0 si no hay pares."""
    ds = sorted(float(b) - float(a) for a, b in zip(ticks, ticks[1:]) if float(b) > float(a))
    if not ds:
        return 0.0
    return ds[len(ds) // 2] if len(ds) % 2 else 0.5 * (ds[len(ds) // 2 - 1] + ds[len(ds) // 2])


def _actor1_stalled(samples, dest_pos):
    """Tramo inmovil de `actor_1` tras su primera muestra positiva y antes de llegar a su destino.

    `samples` van ordenadas por `take_dtsum_ms`. Un tramo es inmovil si, en una ventana de
    tres intervalos medianos de muestreo, el avance es <= 0,05 m y aun no esta en el destino
    de la fixture (llegar y quedarse no es un tramo inmovil). Sin duracion fijada por el
    brief para un tramo tolerable fuera de esa incertidumbre de muestreo, el tramo se
    juzga con esa incertidumbre, no con un umbral de tiempo inventado."""
    if len(samples) < 3:
        return False
    ticks = [float(r.get("take_dtsum_ms", 0.0)) for r in samples]
    med = _median_gap(ticks)
    if med <= 0.0:
        return False
    pos0 = [float(samples[0].get(k, 0.0)) for k in ("v1", "v2", "v3")]
    start = None
    for i, r in enumerate(samples):
        pos = [float(r.get(k, 0.0)) for k in ("v1", "v2", "v3")]
        if _dist3(pos, pos0) > 0.05 or float(r.get("v4", 0.0)) > 0.05:
            start = i
            break
    if start is None:
        return False
    span = 3.0 * med
    for i in range(start, len(samples)):
        j = next((k for k in range(i + 1, len(samples)) if ticks[k] - ticks[i] >= span), None)
        if j is None:
            break
        pi = [float(samples[i].get(k, 0.0)) for k in ("v1", "v2", "v3")]
        pj = [float(samples[j].get(k, 0.0)) for k in ("v1", "v2", "v3")]
        if _dist3(pj, pi) <= 0.05 and _dist3(pj, dest_pos) > 0.5:
            # Avance consistente no es inmovilidad: cada intervalo de la ventana
            # avanza por encima de la resolucion de posicion (2 mm) en la misma
            # direccion del avance total, a la cadencia observada. Un tramo
            # inmovil de verdad tiene intervalos nulos o sin direccion comun.
            _steps = []
            for _a, _b in zip(samples[i:j], samples[i + 1:j + 1]):
                _pa = [float(_a.get(k, 0.0)) for k in ("v1", "v2", "v3")]
                _pb = [float(_b.get(k, 0.0)) for k in ("v1", "v2", "v3")]
                _steps.append([_pb[q] - _pa[q] for q in range(3)])
            _tot = [pj[q] - pi[q] for q in range(3)]
            _adv = _dist3(pj, pi)
            # La resolucion acreditable es por intervalo a la cadencia observada
            # (2 mm), no un total fijo de ventana: a 80 fps un avance de
            # 0,20 m/s suma unos 7,5 mm en tres intervalos y a 0,06 m/s con
            # pasos de 50 ms suma 9 mm; ambos quedan bajo 1 cm y aun asi cada
            # intervalo avanza por encima de la resolucion en la direccion
            # comun. La velocidad cruda (`v4`) corrobora el avance cuando el
            # paso por intervalo cae bajo la resolucion: el desplazamiento de
            # la ventana cubre al menos la mitad del esperado a esa velocidad.
            _spd = sorted(float(samples[k].get("v4", 0.0)) for k in range(i, j + 1))
            _min_spd = _spd[0] if _spd else 0.0
            _expect = _min_spd * (ticks[j] - ticks[i]) / 1000.0
            if _steps and all(
                    _dist3(s, [0.0, 0.0, 0.0]) >= 0.002
                    and sum(s[q] * _tot[q] for q in range(3)) > 0.0 for s in _steps):
                continue
            if _min_spd > 0.05 and _expect > 0.0 and _adv >= 0.5 * _expect and _adv > 0.002:
                continue
            return True
    return False


def _coverage_insufficient(ticks, start, end):
    """Cobertura sin huecos mayores que el doble del intervalo mediano, de `start` a `end`."""
    if not ticks:
        return True
    med = _median_gap(ticks)
    if med <= 0.0:
        return len(ticks) < 3
    if ticks[0] > start + 2.0 * med or ticks[-1] < end - 2.0 * med:
        return True
    return any(float(b) - float(a) > 2.0 * med for a, b in zip(ticks, ticks[1:]))


def _coverage_insufficient_frames(pairs, start, end):
    """Como `_coverage_insufficient`, pero `pairs` trae (instante, contador de frame).

    Un hueco temporal entre dos frames de contador consecutivo no es una
    observacion perdida: es un frame largo, y todos los frames renderizados
    estan observados. Un hueco con salto de contador si puede ocultar
    observaciones que cambien el resultado."""
    if not pairs:
        return True
    pairs = sorted(pairs)
    ticks = [p[0] for p in pairs]
    med = _median_gap(ticks)
    if med <= 0.0:
        return len(ticks) < 3
    if ticks[0] > start + 2.0 * med or ticks[-1] < end - 2.0 * med:
        return True
    for (ta, fa), (tb, fb) in zip(pairs, pairs[1:]):
        if float(tb) - float(ta) > 2.0 * med and int(fb) - int(fa) != 1:
            return True
    return False


def _evaluate_stop_repetition(stage_name, rep_idx, tslice, bundle, expected_origin, fixture):
    """Evalúa una repetición de parada a los 3 s (web o tecla) para TOM-02."""
    run_meta = bundle["run_meta"]
    eps_look_deg = float(run_meta.get("eps_look_deg", 0.5))
    calib_step_deg = float(run_meta.get("calib_step_deg", 0.0))
    if calib_step_deg < 2.0 * eps_look_deg or eps_look_deg <= 0.0:
        return "missing", "look_stimulus_uncalibrated"

    arm_rows = tslice["arm_rows"]
    srv_rows = tslice["srv_rows"]
    cli_rows = tslice["cli_rows"]
    take_id = tslice["take_id"]
    pref = f"{stage_name}_r{rep_idx}"

    # La interrupcion inequivoca se decide ANTES de la calibracion: una calibracion perdida no la oculta (BLOQ 7).
    t_state, term_row = _take_terminal(tslice, bundle)
    if t_state == "duplicate":
        return "fail", f"{pref}_duplicate_take_terminal"
    if t_state == "missing":
        return "fail", f"{pref}_missing_terminal_or_interrupted"
    expected_so = f"parada:{expected_origin}"
    if expected_origin == "juego" and term_row.get("state_or_origin") != expected_so:
        # Tecla muerta con la camara de Sandbox activa (brief:470): la pulsacion
        # se emitio (estimulo en t0) y el watch muestra la camara activa, pero
        # no hay borde, ni envio, ni acuse, y la toma acaba por fin natural.
        # Se reconoce desde t0 y el watch antes de exigir `parada:juego`.
        _key_stims = [s for s in tslice["stimuli"] if s.get("stim_type") in ("key_press", "key_hold")]
        _cli = tslice["cli_rows"]
        _dead = False
        if (
            term_row.get("state_or_origin") == "terminada:fin"
            and float(term_row.get("v3", 0.0)) >= 4000.0
            and bool(_key_stims)
            and not any(r.get("row_kind") == "key_edge" and r.get("detail") == "press_accepted" for r in _cli)
            and not any(r.get("row_kind") == "rpc_stop_sent" for r in _cli)
            and not any(r.get("row_kind") == "ack_recv" for r in _cli)
        ):
            # La excepcion se acredita en la ventana exigida, no con cualquier
            # frame anterior: `t0` se proyecta al reloj del cliente y en esa
            # ventana la camara de Sandbox, el HUD y la barra han de estar
            # como manda la ventana C(r)..t0, y el bit crudo de pulsacion de
            # los `frame_sample` (`aux_n`: borde + mantenida) ha de estar a
            # cero desde `t0`: si el bit registra la pulsacion, la tecla llego
            # al cliente y que el manejador no emita borde es un FALLA, no
            # una tecla muerta.
            _srv_c0, _cli_c0, _cal_err0 = _calibrate_take(bundle, tslice, stage_name, rep_idx)
            if _cal_err0 is None and _cli_c0 is not None:
                _t0_h = float(_key_stims[0]["h_ms"])
                _lo0 = _t0_h - _cli_c0["theta_hi"]
                _hi0 = _t0_h - _cli_c0["theta_lo"]
                _fr0 = sorted(
                    [r for r in _cli if r.get("row_kind") == "frame_sample"],
                    key=lambda r: int(r.get("cli_frame", 0)),
                )
                # La ventana proyectada es mas estrecha que la cadencia de
                # frames: el estado en `t0` lo acreditan los dos frames que
                # lo abrazan (el ultimo hasta la ventana y el primero desde
                # ella); si la camara salio entre ambos, uno trae la del
                # jugador y la excepcion no aplica.
                _bef0 = [r for r in _fr0 if float(r.get("cli_tick_ms", 0.0)) <= _hi0]
                _aft0 = [r for r in _fr0 if float(r.get("cli_tick_ms", 0.0)) >= _lo0]
                _win0 = ([_bef0[-1]] if _bef0 else []) + ([_aft0[0]] if _aft0 else [])
                _cols0 = ("sandbox_cam_active_b", "hud_hidden_b", "quickbar_hide_flag_b", "quickbar_widget_visible_b")
                _dead = (
                    bool(_bef0) and bool(_aft0)
                    and all(all(c in r for c in _cols0) for r in _win0)
                    and all(
                        int(r["sandbox_cam_active_b"]) == 1
                        and int(r["hud_hidden_b"]) == 1
                        and int(r["quickbar_hide_flag_b"]) == 1
                        and int(r["quickbar_widget_visible_b"]) == 0
                        for r in _win0
                    )
                    and not any(
                        float(r.get("cli_tick_ms", 0.0)) >= _lo0 and (int(r.get("aux_n", 0)) & 3) != 0
                        for r in _fr0
                    )
                )
        if _dead:
            return "missing", f"{pref}_key_dead_with_sandbox_cam"
        return "fail", f"{pref}_unexpected_terminal_{term_row.get('state_or_origin')}"
    if term_row.get("state_or_origin") != expected_so:
        return "fail", f"{pref}_unexpected_terminal_{term_row.get('state_or_origin')}"
    if int(term_row.get("v6", 0)) != 1 or int(term_row.get("v7", 0)) != 1:
        return "fail", f"{pref}_terminal_transitions_or_restorations_not_single"
    if float(term_row.get("v3", 0.0)) < 2800.0:
        return "fail", f"{pref}_interrupted_before_3s"

    stop_obs_rows = [r for r in arm_rows if r.get("row_kind") == "stop_obs"]
    if not stop_obs_rows:
        return "fail", f"{pref}_missing_stop_obs"
    _web_t0 = None
    if expected_origin == "web":
        _web_ops = [op for op in bundle["ops"] if op["verb"] == "take_stop" and op["status"] == "ok"
                    and op["args_s"].get("take_id") == take_id and op["args_s"].get("origin") == "web"]
        if not _web_ops:
            return "fail", f"{pref}_missing_raw_web_take_stop_order"
        _term_tmp = term_row
        if any(int(op["read_n"].get("srv_frame", -1)) != int(_term_tmp.get("v1", -2)) for op in _web_ops):
            return "fail", f"{pref}_web_take_stop_order_not_linked_to_terminal_frame"
        # El t0 web es la entrada cruda de su orden: el `t_enq` del puente, en el mismo reloj que `h_ms`;
        # en esa orden, frame_recv <= take_terminal.v1 <= frame_done.
        for _wop in _web_ops:
            if _wop.get("t_enq") is None:
                return "missing", f"{pref}_web_take_stop_order_without_raw_entry"
            if not (int(_wop.get("frame_recv", -1)) <= int(_term_tmp.get("v1", -2)) <= int(_wop.get("frame_done", -1))):
                return "fail", f"{pref}_web_take_stop_order_frame_outside_terminal"
        _web_t0 = float(_web_ops[0]["t_enq"])
    stop_obs = stop_obs_rows[0]
    if stop_obs.get("state_or_origin") != expected_so:
        return "fail", f"{pref}_stop_obs_mismatch"

    srv_cal, cli_cal, cal_err = _calibrate_take(bundle, tslice, stage_name, rep_idx)
    if cal_err is not None:
        return "missing", f"{pref}_{cal_err}"
    if expected_origin == "web":
        # La entrega del puente se contrasta: `frame_recv`/`frame_done` son autoinforme de la
        # sonda; la entrega real es el `t_deliver` del puente frente al terminal proyectado.
        _term_h = _project_interval(float(term_row.get("v2", 0.0)), float(term_row.get("v2", 0.0)), srv_cal)
        for _wop in [op for op in bundle["ops"] if op["verb"] == "take_stop" and op["status"] == "ok"
                     and op["args_s"].get("take_id") == take_id and op["args_s"].get("origin") == "web"]:
            if _wop.get("t_deliver") is not None and float(_wop["t_deliver"]) > _term_h[1]:
                return "fail", f"{pref}_web_order_delivered_after_terminal"
    # Reloj de toma (brief :117, :171; F0.3-0:84): `take_dtsum_ms = dtsum_ms - origen` con
    # `dtsum_ms` = Σtimeslice; el tick es el reloj de pared, distinto. `take_dtsum` se contrasta
    # con `dtsum` (su propio reloj); entre `dtsum` y el tick solo vale la cota fisica: Σtimeslice
    # no adelanta a la pared mas de un frame. Nunca se igualan Σtimeslice y pared.
    _srv_sorted = sorted(srv_rows, key=lambda r: int(r.get("srv_frame", 0)))
    _disp_r = [r for r in arm_rows if r.get("row_kind") == "dispatch"]
    if _disp_r:
        _d_tick0 = float(_disp_r[0].get("srv_tick_ms", 0.0))
        _d_dtsum0 = None
        for _r in _srv_sorted:
            if float(_r.get("srv_tick_ms", 0.0)) >= _d_tick0:
                _d_dtsum0 = float(_r.get("dtsum_ms", 0.0)) - (float(_r.get("srv_tick_ms", 0.0)) - _d_tick0)
                break
        for _r in _srv_sorted:
            _tk = float(_r.get("srv_tick_ms", 0.0))
            if _tk < _d_tick0:
                continue
            if _d_dtsum0 is not None and abs(float(_r.get("take_dtsum_ms", 0.0)) - (float(_r.get("dtsum_ms", 0.0)) - _d_dtsum0)) > 10.0:
                return "fail", f"{pref}_take_dtsum_differs_from_raw_dtsum_or_tick"
            if _d_dtsum0 is not None and (float(_r.get("dtsum_ms", 0.0)) - _d_dtsum0) - (_tk - _d_tick0) > 50.0:
                return "fail", f"{pref}_take_dtsum_differs_from_raw_dtsum_or_tick"

    stim_kind = "web_stop" if expected_origin == "web" else ("key_press", "key_hold")
    stims = [
        s for s in tslice["stimuli"]
        if (s.get("stim_type") == stim_kind if isinstance(stim_kind, str) else s.get("stim_type") in stim_kind)
    ]
    if not stims:
        return "missing", f"{pref}_missing_stop_stimulus"
    t0_h = float(stims[0]["h_ms"])
    if _web_t0 is not None:
        # El `t0` declarado se contrasta con la entrada cruda; la latencia del servidor se mide desde la orden.
        if abs(_web_t0 - t0_h) > 150.0:
            return "fail", f"{pref}_web_stop_t0_differs_from_raw_order_entry"
        t0_h = _web_t0

    frame_samples = sorted(
        [r for r in cli_rows if r.get("row_kind") == "frame_sample"],
        key=lambda r: int(r.get("cli_frame", 0)),
    )
    if len(frame_samples) < 5:
        return "missing", f"{pref}_insufficient_frame_samples"

    # E9 anti-fabricacion: la serie de dt de frame ni es constante ni retrocede.
    tick_deltas = [
        round(float(frame_samples[i + 1]["cli_tick_ms"]) - float(frame_samples[i]["cli_tick_ms"]), 4)
        for i in range(len(frame_samples) - 1)
    ]
    if any(d <= 0.0 for d in tick_deltas):
        return "fail", f"{pref}_non_monotonic_frame_ticks"
    if len(tick_deltas) >= 10 and len(set(tick_deltas)) == 1:
        return "fail", f"{pref}_fabricated_constant_frame_dt"
    # ... ni los dt de Σtimeslice (que mide el motor) son constantes (E9, BLOQ 17).
    dt_deltas = [
        round(float(frame_samples[i + 1]["take_dtsum_ms"]) - float(frame_samples[i]["take_dtsum_ms"]), 4)
        for i in range(len(frame_samples) - 1)
        if int(frame_samples[i]["sandbox_cam_active_b"]) == 1 and int(frame_samples[i + 1]["sandbox_cam_active_b"]) == 1
    ]
    if len(dt_deltas) >= 10 and len(set(dt_deltas)) == 1:
        return "fail", f"{pref}_fabricated_constant_take_dtsum_step"
    # La camara tambien se contrasta (Sol 3): `take_dtsum` contra el `dtsum` crudo del cliente
    # (su propio reloj, brief :117), anclado en el primer frame activo; frente al tick de pared
    # solo vale la cota fisica de un frame, nunca la igualdad (brief :171, F0.3-0:84).
    if frame_samples:
        _act0 = next((r for r in frame_samples if int(r.get("sandbox_cam_active_b", 0)) == 1), frame_samples[0])
        _ct0 = float(_act0["cli_tick_ms"]); _cd0 = float(_act0["take_dtsum_ms"]); _cs0 = float(_act0.get("dtsum_ms", 0.0))
        for _r in frame_samples:
            if int(_r.get("sandbox_cam_active_b", 0)) != 1:
                continue
            if abs((float(_r["take_dtsum_ms"]) - _cd0) - (float(_r.get("dtsum_ms", 0.0)) - _cs0)) > 10.0:
                return "fail", f"{pref}_take_dtsum_differs_from_raw_dtsum_or_tick"
            if (float(_r.get("dtsum_ms", 0.0)) - _cs0) - (float(_r["cli_tick_ms"]) - _ct0) > 100.0:
                return "fail", f"{pref}_take_dtsum_differs_from_raw_dtsum_or_tick"

    pos_cam_idx = None
    for idx, r in enumerate(frame_samples):
        if int(r.get("sandbox_cam_active_b", 0)) == 1:
            pos_cam_idx = idx
            break
    if pos_cam_idx is None or pos_cam_idx == 0:
        return "missing", f"{pref}_missing_cam_start"

    go_deliv_rows = [r for r in cli_rows if r.get("row_kind") == "go_deliver"]
    if not go_deliv_rows:
        return "missing", f"{pref}_missing_go_deliver"
    go_deliv_frame = int(go_deliv_rows[0]["cli_frame"])
    pre_go_frames = [r for r in frame_samples if int(r["cli_frame"]) < go_deliv_frame]
    if not pre_go_frames:
        return "missing", f"{pref}_missing_pre_go_frames"
    for r in pre_go_frames[:pos_cam_idx]:
        if int(r.get("sandbox_cam_active_b", 0)) != 0:
            return "fail", f"{pref}_sandbox_cam_active_before_c_r"

    cli_tick_at_t0_lo = t0_h - cli_cal["theta_hi"]
    cli_tick_at_t0_hi = t0_h - cli_cal["theta_lo"]
    # El estimulo es t0: la emision de la orden anotada en h_ms (brief S1). Se mide exactamente ese instante,
    # proyectado por intervalos a take_dtsum interpolando entre los frames que lo rodean; el frame vecino
    # mas cercano no es el estimulo (a 2860 ms el frame anterior cae a 2840 y rechazaba a un honesto).
    def _dtsum_at(_tick):
        if _tick < float(frame_samples[0]["cli_tick_ms"]) or _tick > float(frame_samples[-1]["cli_tick_ms"]):
            return None
        for _a, _b in zip(frame_samples, frame_samples[1:]):
            _ta, _tb = float(_a["cli_tick_ms"]), float(_b["cli_tick_ms"])
            if _ta <= _tick <= _tb:
                if _tb == _ta:
                    return float(_a["take_dtsum_ms"])
                _w = (_tick - _ta) / (_tb - _ta)
                return float(_a["take_dtsum_ms"]) + _w * (float(_b["take_dtsum_ms"]) - float(_a["take_dtsum_ms"]))
        return float(frame_samples[-1]["take_dtsum_ms"])

    dtsum_lo = _dtsum_at(cli_tick_at_t0_lo)
    dtsum_hi = _dtsum_at(cli_tick_at_t0_hi)
    if dtsum_lo is None or dtsum_hi is None:
        return "fail", f"{pref}_stimulus_outside_take_trace"
    if dtsum_hi < 2850.0 or dtsum_lo > 3150.0:
        return "fail", f"{pref}_stimulus_not_at_3000_pm_150ms"

    if expected_origin == "juego":
        win_samples = [
            r for r in frame_samples[pos_cam_idx:]
            if float(r["cli_tick_ms"]) <= cli_tick_at_t0_lo
        ]
        if not win_samples:
            return "missing", f"{pref}_empty_c_r_to_t0_window"
        for r in win_samples:
            for req_col in ("sandbox_cam_active_b", "hud_hidden_b", "quickbar_hide_flag_b", "quickbar_widget_visible_b"):
                if req_col not in r:
                    return "missing", f"{pref}_missing_col_{req_col}"
            if (
                int(r["sandbox_cam_active_b"]) != 1
                or int(r["hud_hidden_b"]) != 1
                or int(r["quickbar_hide_flag_b"]) != 1
                or int(r["quickbar_widget_visible_b"]) != 0
            ):
                return "fail", f"{pref}_hud_or_quickbar_not_hidden_in_window"
        st_ack, why_ack = _check_key_stop_ack(tslice, bundle, stage_name, rep_idx, stop_obs)
        if st_ack != "pass":
            return st_ack, why_ack

    stop_srv_frame = int(stop_obs.get("v1", stop_obs.get("srv_frame", 0)))
    stop_srv_tick = float(stop_obs.get("srv_tick_ms", 0.0))
    prior_srv_ticks = [
        float(r["srv_tick_ms"]) for r in (arm_rows + srv_rows)
        if int(r.get("srv_frame", 0)) < stop_srv_frame and float(r.get("srv_tick_ms", 0.0)) > 0.0
    ]
    srv_stop_prev_tick = max(prior_srv_ticks) if prior_srv_ticks else stop_srv_tick
    srv_stop_lo_h, srv_stop_hi_h = _project_interval(srv_stop_prev_tick, stop_srv_tick, srv_cal)
    st_lat, why_lat = _latency_verdict(f"{pref}_srv_stop_latency", srv_stop_lo_h - t0_h, srv_stop_hi_h - t0_h)
    if st_lat != "pass":
        return st_lat, why_lat

    rec, why_rec = _control_recovery_interval(tslice, cli_cal, run_meta, t0_h, frame_samples, pos_cam_idx)
    if why_rec is not None:
        return rec, f"{pref}_{why_rec}"
    st_lat, why_lat = _latency_verdict(f"{pref}_cli_control_recovery", rec[0], rec[1])
    if st_lat != "pass":
        return st_lat, why_lat

    # E9: movimiento continuo y parada real de actor_1
    mark_1 = fixture["actors"][0]["mark_pos_m"]
    act1_samples = sorted(
        [r for r in srv_rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1"],
        key=lambda r: int(r.get("srv_frame", 0)),
    )
    pre_stop_a1 = [r for r in act1_samples if int(r.get("srv_frame", 0)) <= stop_srv_frame]
    post_stop_a1 = [r for r in act1_samples if int(r.get("srv_frame", 0)) > stop_srv_frame]
    if not pre_stop_a1 or not post_stop_a1:
        return "fail", f"{pref}_missing_actor1_samples"
    max_disp_a1 = max(_dist3([r.get("v1", 0.0), r.get("v2", 0.0), r.get("v3", 0.0)], mark_1) for r in pre_stop_a1)
    if max_disp_a1 < 0.3:
        return "fail", f"{pref}_actor1_did_not_advance_before_stop"
    # Continuidad de `actor_1` por frame, como `actor_2`: cada frame del servidor entre el primero y
    # el ultimo anterior a la parada tiene su muestra, sin umbrales sin cita.
    _a1_frames = sorted({int(r.get("srv_frame", 0)) for r in pre_stop_a1})
    if _a1_frames and any(b - a != 1 for a, b in zip(_a1_frames, _a1_frames[1:])):
        return "fail", f"{pref}_actor1_coverage_gap_in_1000_2800ms_window"
    # Fronteras del intervalo exigido y movimiento observado en el: no basta con que haya
    # muestras; `actor_1` tiene que estar observado hasta la parada y moverse entre 1000 y
    # 2800 ms de toma.
    if _a1_frames:
        _disp_f1 = min(int(r.get("srv_frame", 0)) for r in arm_rows if r.get("row_kind") == "dispatch") if any(r.get("row_kind") == "dispatch" for r in arm_rows) else _a1_frames[0]
        if _a1_frames[0] > _disp_f1 + 1 or _a1_frames[-1] < stop_srv_frame - 1:
            return "fail", f"{pref}_actor1_coverage_gap_in_1000_2800ms_window"
    _win_a1 = [r for r in pre_stop_a1 if 1500.0 < float(r.get("take_dtsum_ms", 0.0)) <= 2800.0]
    if len(_win_a1) < 2:
        return "missing", f"{pref}_actor1_movement_not_observed_in_1000_2800ms_window"
    _moved = max(_dist3([r.get("v1", 0.0), r.get("v2", 0.0), r.get("v3", 0.0)],
                        [_win_a1[0].get("v1", 0.0), _win_a1[0].get("v2", 0.0), _win_a1[0].get("v3", 0.0)]) for r in _win_a1)
    if _moved <= 0.05:
        return "fail", f"{pref}_actor1_no_movement_in_1000_2800ms_window"
    # Movimiento continuo en todo el intervalo exigido, no un solo frame: desde la primera
    # muestra positiva hasta la parada, sin un tramo inmovil (fuera de la incertidumbre de
    # muestreo) antes de llegar al destino de la fixture. Esto cubre tambien 1000-1500 ms,
    # que la ventana anterior no miraba.
    _pre_by_dt = sorted(pre_stop_a1, key=lambda r: float(r.get("take_dtsum_ms", 0.0)))
    _dest1 = fixture["actors"][0].get("dest_pos_m", mark_1)
    if _actor1_stalled(_pre_by_dt, _dest1):
        return "fail", f"{pref}_actor1_stalled_before_stop_in_1000_2800ms_window"
    stop_pos_a1 = [post_stop_a1[0].get("v1", 0.0), post_stop_a1[0].get("v2", 0.0), post_stop_a1[0].get("v3", 0.0)]
    for r in post_stop_a1[1:]:
        if float(r.get("v4", 0.0)) > 0.05 or _dist3([r.get("v1", 0.0), r.get("v2", 0.0), r.get("v3", 0.0)], stop_pos_a1) > 0.1:
            return "fail", f"{pref}_actor1_continued_moving_after_stop"

    # Precondicion de gesto pendiente y vigilancia posterior hasta take_dtsum_ms >= 4800 (R4-N10, R5-N3, T10)
    act2_samples = sorted(
        [r for r in srv_rows if r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_2"],
        key=lambda r: int(r.get("srv_frame", 0)),
    )
    pre_stop_a2 = [r for r in act2_samples if int(r.get("srv_frame", 0)) < stop_srv_frame]
    pending_observed = any(
        int(r.get("v9", 0)) == 1 and int(r.get("v7", 0)) == 13 and int(r.get("v10", 0)) >= 1
        for r in pre_stop_a2
    )
    if not pending_observed:
        return "missing", f"{pref}_pending_gesture_precondition_unobserved"

    post_stop_a2 = [r for r in act2_samples if int(r.get("srv_frame", 0)) > stop_srv_frame]
    if not post_stop_a2:
        return "missing", f"{pref}_missing_post_stop_actor2_samples"

    # El final de la vigilancia es la primera muestra con tick - tick_despacho >= 4800 (reloj crudo).
    _disp_rows = [r for r in arm_rows if r.get("row_kind") == "dispatch"]
    _disp_tick = float(_disp_rows[0].get("srv_tick_ms", 0.0)) if _disp_rows else 0.0
    final_4800_idx = None
    for idx, r in enumerate(post_stop_a2):
        if float(r.get("srv_tick_ms", 0.0)) - _disp_tick >= 4800.0:
            final_4800_idx = idx
            break
    if final_4800_idx is None:
        return "missing", f"{pref}_post_stop_coverage_lt_4800ms"

    watch_slice = post_stop_a2[: final_4800_idx + 1]
    for i in range(len(watch_slice) - 1):
        df = int(watch_slice[i + 1]["srv_frame"]) - int(watch_slice[i]["srv_frame"])
        if df != 1:
            return "fail", f"{pref}_post_stop_srv_frame_gap"
        dt_step = float(watch_slice[i + 1]["srv_tick_ms"]) - float(watch_slice[i]["srv_tick_ms"])
        if dt_step > 100.0:
            return "missing", f"{pref}_post_stop_low_freq_gap"

    for r in watch_slice:
        cb_cmd = int(r.get("v6", 0))
        cb_emote = int(r.get("v7", 0))
        exp_req = int(r.get("v9", 0))
        pend_cues = int(r.get("v10", 0))
        fut_fired = int(r.get("v11", 0))
        if exp_req != 0 or pend_cues != 0 or fut_fired != 0:
            return "fail", f"{pref}_pending_or_future_cues_not_cancelled"
        if cb_emote in (1, 44) or cb_cmd in (1000, 1050):
            return "fail", f"{pref}_cancelled_gesture_executed_after_stop"

    return "pass", None


def _eval_tom_02(bundle, ops, fixture, channel="rpc"):
    """TOM-02 — paradas a los 3 s (3 web, 3 tecla) del canal seleccionado, control en < 1 s y cues (§5 TOM-02, T9)."""
    # S9: una toma interrumpida (abort_test) exige un reinicio causal: posterior a su armado y coincidente
    # con su terminal crudo. Los reinicios de epoch de S3d, sin terminal en la toma vieja, no entran aqui.
    _restarts = [op for op in ops if op["verb"] == "take_scene_prep" and op["args_s"].get("op") == "restart_epoch" and op["status"] == "ok"]
    for _k in bundle["take_order"]:
        _tsr = _get_take_slice(_k, bundle, ops)
        _tst, _trow = _take_terminal(_tsr, bundle)
        if _tst != "ok" or _trow.get("state_or_origin") != "parada:abort_test":
            continue
        # MEN: la regla solo cubre terminales abort_test sin orden take_stop(origin="abort_test") cruda de
        # esa toma; con ella, la parada es la orden de prueba legal del brief (:110). Un solo reloj: el
        # del arnes (`h_ms`); el terminal crudo del servidor se proyecta a el con su calibracion.
        if any(op["verb"] == "take_stop" and op["status"] == "ok" and op["args_s"].get("take_id") == _k[1]
               and op["args_s"].get("origin") == "abort_test" for op in ops):
            continue
        _stk_r = [float(r.get("srv_tick_ms", 0.0)) for r in _tsr["srv_rows"]] or [float(_trow.get("v2", 0.0))]
        _scal_r = _fallback_peer_cal(bundle, "server", min(_stk_r), max(_stk_r), gen=_tsr["gen"])
        _term_h_r = _project_interval(float(_trow.get("v2", 0.0)), float(_trow.get("v2", 0.0)), _scal_r)[0] \
            if _scal_r is not None else float(_trow.get("v2", 0.0))
        if _tsr["arm_job"] is None or not any(
                _rop["res_idx"] > _tsr["arm_job"]["start_op"]["res_idx"]
                and _rop.get("t_result") is not None
                and abs(float(_rop["t_result"]) - _term_h_r) <= 150.0
                for _rop in _restarts):
            return _chk("TOM-02", "fail", reason="restart_epoch_without_causal_interrupted_take")
    # La parada web contratada en S1 y S1c (brief S1 y S1sel) existe como orden take_stop cruda enlazada a su
    # terminal en AMBAS series, no solo en la que el canal seleccionado consume en TOM-02 (C12 completo).
    for _ws in ("S1", "S1c"):
        for _wk in _stage_keys(bundle, _ws):
            _wts = _get_take_slice(_wk, bundle, ops)
            _wrep = int(_wts["meta"].get("rep", 0))
            _wops = [op for op in ops if op["verb"] == "take_stop" and op["status"] == "ok"
                     and op["args_s"].get("take_id") == _wk[1] and op["args_s"].get("origin") == "web"]
            if not _wops:
                return _chk("TOM-02", "fail", reason=f"{_ws}_r{_wrep}_missing_raw_web_take_stop_order")
            _wst, _wterm = _take_terminal(_wts, bundle)
            if _wst == "missing":
                # Sin canal certificado por TOM-01, ninguna serie puede sustituir a la otra: la parada web
                # contratada debe existir y ser enlazable en las dos.
                if channel is None:
                    return _chk("TOM-02", "fail", reason=f"{_ws}_r{_wrep}_web_stop_terminal_missing_no_certified_channel")
            elif _wst == "ok" and any(int(op["read_n"].get("srv_frame", -1)) != int(_wterm.get("v1", -2)) for op in _wops):
                return _chk("TOM-02", "fail", reason=f"{_ws}_r{_wrep}_web_take_stop_order_not_linked_to_terminal_frame")
            elif _wst == "ok" and any(not (int(op.get("frame_recv", -1)) <= int(_wterm.get("v1", -2)) <= int(op.get("frame_done", -1))) for op in _wops):
                return _chk("TOM-02", "fail", reason=f"{_ws}_r{_wrep}_web_take_stop_order_frame_outside_terminal")
    if channel == "common_time":
        plan = (("S1c", "web"), ("S2c", "juego"))
    else:
        plan = (("S1", "web"), ("S2", "juego"))
    for stage_name, expected_origin in plan:
        keys = _stage_keys(bundle, stage_name)
        if len(keys) < 3:
            restart_ops = [
                op for op in ops
                if op["verb"] == "take_scene_prep" and op["args_s"].get("op") == "restart_epoch"
            ]
            for key in keys:
                ts = _get_take_slice(key, bundle, ops)
                t_state, t_row = _take_terminal(ts, bundle)
                if t_state != "ok" or float(t_row.get("v3", 0.0)) < 2800.0:
                    return _chk("TOM-02", "fail", reason=f"{stage_name}_interrupted_before_3s")
            if restart_ops and stage_name == "S1":
                return _chk("TOM-02", "fail", reason="peer_restarted_during_take")
            return _chk("TOM-02", "missing", reason=f"{stage_name}_missing_3_repetitions")

        for idx, key in enumerate(keys[:3], start=1):
            tslice = _get_take_slice(key, bundle, ops)
            rep_no = int(tslice["meta"].get("rep", idx))
            st, reason = _evaluate_stop_repetition(stage_name, rep_no, tslice, bundle, expected_origin, fixture)
            if st != "pass":
                return _chk("TOM-02", st, reason=reason)

    return _chk("TOM-02", "pass")


def _eval_tom_03(bundle, ops, hellos, fixture, ctx):
    """TOM-03 — auditoria de la tecla por defecto (brief:467, :474: fuera la reasignacion y la pulsacion mantenida).

    Los conflictos se recalculan en Python de las vinculaciones crudas exportadas; la tecla por defecto se contrasta con
    el `inputs.xml` del commit sellado."""
    expected_def = fixture.get("expected_default_key", "kF9")
    candidates = list(fixture.get("candidate_keys", ["kF9", "kF10", "kBackslash", "kRBracket"]))
    action_name = fixture.get("action_name", "UADsbxQaTakeStop")

    key_ops = [op for op in ops if op["verb"] == "take_key_op" and op["status"] == "ok"]
    audits = [op for op in key_ops if op["args_s"].get("op") == "audit_candidates"]
    binds = [op for op in key_ops if op["args_s"].get("op") == "bind_key"]
    restores = [op for op in key_ops if op["args_s"].get("op") == "restore_bindings"]

    if not audits:
        return _chk("TOM-03", "missing", reason="missing_key_op_sequence")

    audit = audits[0]
    if audit["args_s"].get("action_name") != action_name:
        return _chk("TOM-03", "fail", reason="wrong_action_name")
    if int(audit["read_n"].get("input_id", 0)) <= 0:
        return _chk("TOM-03", "fail", reason="input_id_not_registered")
    if not audit["read_s"].get("build_version"):
        return _chk("TOM-03", "fail", reason="missing_build_version")
    if int(audit["read_n"].get("candidates_checked_n", 0)) != len(candidates):
        return _chk("TOM-03", "missing", reason="audit_did_not_cover_all_candidates")
    # La auditoria se acredita con las vinculaciones reales y las filas crudas del contrato
    # (`candidates_checked_n` ya contrastado arriba y la tabla action/key): el CSV de teclas
    # «libres» no esta en el brief (:104) y no se exige. Sin filas, o sin la vinculacion canonica
    # de la propia accion, no hay enumeracion que valga; las candidatas sin fila son las no
    # vinculadas, derivadas de esas mismas filas.
    _audit_bindings = _binding_rows(audit)
    enumerated_keys = {key for _act, key in _audit_bindings}
    # La auditoria enumera todas las candidatas: una fila por alternativa, con `key_name` vacio
    # si no hay vinculacion. Cada candidata tiene que aparecer; sin su fila no hay enumeracion.
    if not audit["read_rows"] or (action_name, expected_def) not in _audit_bindings \
            or any(k not in enumerated_keys for k in candidates):
        return _chk("TOM-03", "missing", reason="audit_candidates_not_enumerated")

    # Conflictos recalculados de las vinculaciones observadas (no de contadores ni CSV de la sonda).
    conflicts = {}
    for act, key in _binding_rows(audit):
        if act and act != action_name and key in candidates:
            conflicts.setdefault(key, set()).add(act)
    free = [k for k in candidates if k not in conflicts]
    if expected_def in conflicts:
        return _chk("TOM-03", "fail", reason="default_key_conflict")
    if len(free) < 2:
        return _chk("TOM-03", "fail", reason="insufficient_free_candidate_keys")
    k_def, k_alt = free[0], free[1]
    if k_def != expected_def:
        return _chk("TOM-03", "fail", reason="default_key_conflict")
    if audit["read_s"].get("selected_def_key") != k_def or audit["read_s"].get("selected_alt_key") != k_alt:
        return _chk("TOM-03", "fail", reason="selected_keys_differ_from_observed_free_candidates")

    # La tecla por defecto de `inputs.xml` en el commit sellado es la de la fixture (R5-N13).
    src = ctx["sources"]
    xml_bytes = src.inputs_xml(ctx["git_head"])
    if xml_bytes is None:
        return _chk("TOM-03", "missing", reason="inputs_xml_unavailable_at_sealed_commit")
    xml_keys = _default_keys_from_inputs_xml(xml_bytes, action_name)
    if not xml_keys:
        return _chk("TOM-03", "fail", reason="inputs_xml_has_no_default_binding_for_action")
    if xml_keys[0] != expected_def:
        return _chk("TOM-03", "fail", reason="inputs_xml_default_key_differs_from_fixture")

    # La toma `keydef` de S0a, con la tecla por defecto, si forma parte de esta
    # auditoria: armada y con filas de cliente y terminal observados.
    s0a_keys = _stage_keys(bundle, "S0a")
    if not s0a_keys:
        return _chk("TOM-03", "missing", reason="missing_s0a_or_s0b_take")
    if not s0a_keys[0][1].endswith("keydef"):
        return _chk("TOM-03", "fail", reason="short_take_label_mismatch_s0")
    _s0a_ts = _get_take_slice(s0a_keys[0], bundle, ops)
    if _s0a_ts["arm_job"] is None or not any(r.get("row_kind") == "go_sent" for r in _s0a_ts["arm_rows"]):
        return _chk("TOM-03", "missing", reason="s0a_keydef_arm_not_executed")
    _kd_state, _kd_term = _take_terminal(_s0a_ts, bundle)
    if not _s0a_ts["cli_rows"] or _kd_state != "ok":
        return _chk("TOM-03", "missing", reason="s0a_keydef_client_rows_or_terminal_missing")

    return _chk("TOM-03", "pass")


def _raw_prior_allow(tslice):
    """Permiso previo crudo: ultima `director_sample` anterior al armado (frame de `arm_ready` o entrega de `take_arm`).

    Entre el armado y el despacho se admite el permiso a 0 (proteccion al armar); `arm_ready.v1` y
    `take_meta.allow_dmg_pre_b` solo se contrastan con esta lectura, nunca deciden."""
    arm_rows = tslice["arm_rows"]
    srv_rows = tslice["srv_rows"]
    arm_ready = [r for r in arm_rows if r.get("row_kind") == "arm_ready"]
    if arm_ready:
        anchor = float(arm_ready[0].get("srv_tick_ms", 0.0))
    elif tslice["arm_job"] is not None:
        anchor = float(tslice["arm_job"]["start_op"].get("recv_ms", 0.0) or 0.0)
    else:
        return None
    pre = sorted([r for r in srv_rows if r.get("row_kind") == "director_sample"
                  and float(r.get("srv_tick_ms", 0.0)) < anchor], key=lambda r: float(r.get("srv_tick_ms", 0.0)))
    if not pre:
        return None
    return int(pre[-1].get("v3", -1)), float(pre[-1].get("v1", 1.0))


def _eval_tom_04(bundle, ops, channel="rpc", fixture=None):
    """TOM-04 — proteccion del director y restauracion exacta en la frontera terminal (§5 TOM-04, H20, R4-N11, R5-N1, T9-T11).

    El golpe protector se acredita SOLO dentro de la ventana protegida [comienzo efectivo, frontera) (BLOQ 10); el
    registro terminal es unico; el `director_sample` tiene continuidad por frame hasta la frontera; la restauracion se
    contrasta con lecturas posteriores."""
    fixture = fixture or {"infected": {"expected_ammo_type": "MeleeZombie", "dist_to_director_m": 1.1}}
    stage = "S1c" if channel == "common_time" else "S1"
    keys = _stage_keys(bundle, stage)
    if len(keys) < 3:
        return _chk("TOM-04", "missing", reason="s1_missing_3_repetitions")

    expected_pre_by_rep = {1: 1, 2: 0, 3: 1}
    any_valid_melee = False

    for idx, key in enumerate(keys[:3], start=1):
        tslice = _get_take_slice(key, bundle, ops)
        rep_no = int(tslice["meta"].get("rep", idx))
        arm_rows = tslice["arm_rows"]
        srv_rows = tslice["srv_rows"]

        arm_ready_rows = [r for r in arm_rows if r.get("row_kind") == "arm_ready"]
        go_sent_rows = [r for r in arm_rows if r.get("row_kind") == "go_sent"]
        dispatch_rows = [r for r in arm_rows if r.get("row_kind") == "dispatch"]
        stop_obs_rows = [r for r in arm_rows if r.get("row_kind") == "stop_obs"]
        post_end_rows = [r for r in arm_rows if r.get("row_kind") == "post_stop_end"]
        t_state, term_row = _take_terminal(tslice, bundle)
        if t_state == "duplicate":
            return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_duplicate_take_terminal")

        if not arm_ready_rows or not go_sent_rows or t_state != "ok":
            return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_missing_control_or_terminal_rows")
        if int(term_row.get("v6", 0)) != 1 or int(term_row.get("v7", 0)) != 1:
            return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_terminal_transitions_or_restorations_not_single")

        arm_ready = arm_ready_rows[0]
        go_sent = go_sent_rows[0]
        _prior = _raw_prior_allow(tslice)
        if _prior is None:
            return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_missing_raw_director_reading_before_start")
        pre_dmg_b, health_pre = _prior
        if int(arm_ready.get("v1", -1)) != pre_dmg_b or abs(float(arm_ready.get("v2", 1.0)) - health_pre) > 1e-5:
            return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_arm_ready_differs_from_raw_prior_director_reading")
        if pre_dmg_b != expected_pre_by_rep.get(rep_no, pre_dmg_b):
            return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_unexpected_allow_dmg_pre")

        if dispatch_rows:
            eff_start_frame = min(int(r.get("v1", r.get("srv_frame", 0))) for r in dispatch_rows)
        else:
            eff_start_frame = int(go_sent.get("v1", go_sent.get("srv_frame", 0)))
        term_frame = int(term_row.get("v1", term_row.get("srv_frame", 0)))
        restore_frame = int(term_row.get("v5", term_frame))
        frontier_frame = max(term_frame, restore_frame)

        dir_samples = sorted(
            [
                r for r in srv_rows
                if r.get("row_kind") == "director_sample" and int(r.get("srv_frame", 0)) >= eff_start_frame
            ],
            key=lambda r: int(r.get("srv_frame", 0)),
        )
        melee_hits = sorted(
            [
                r for r in srv_rows
                if r.get("row_kind") == "melee_hit" and int(r.get("srv_frame", 0)) >= eff_start_frame
            ],
            key=lambda r: int(r.get("srv_frame", 0)),
        )
        if not dir_samples or not melee_hits:
            return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_missing_dir_or_melee_samples")

        pre_samples = [ds for ds in dir_samples if int(ds.get("srv_frame", 0)) < frontier_frame]
        post_samples = [ds for ds in dir_samples if int(ds.get("srv_frame", 0)) > frontier_frame]
        if (
            not pre_samples
            or int(pre_samples[0]["srv_frame"]) > eff_start_frame + 1
            or int(pre_samples[-1]["srv_frame"]) < frontier_frame - 1
            or any(int(b["srv_frame"]) - int(a["srv_frame"]) != 1 for a, b in zip(pre_samples, pre_samples[1:]))
        ):
            return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_director_samples_not_continuous_to_frontier")
        if not post_samples:
            return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_no_director_sample_after_frontier")

        rep_valid_hit = False
        for mh in melee_hits:
            mf = int(mh.get("srv_frame", 0))
            if mf >= frontier_frame:
                continue  # un golpe posterior a la frontera no acredita el melee protector
            if int(mh.get("v6", 1)) != 0:
                return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_allow_dmg_true_on_melee_hit")
            if int(mh.get("v8", 0)) != 1:
                return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_gk07_director_died")
            if float(mh.get("v7", 0.0)) + 1e-5 < health_pre:
                return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_gk07_health_dropped_with_allow_dmg_0")
            if (
                int(mh.get("v1", 0)) == 1
                and int(mh.get("v2", 0)) == 1
                and int(mh.get("v3", 0)) == 1
                and float(mh.get("v4", 99.0)) <= float(mh.get("v5", 0.0))
                and int(mh.get("v9", 1)) == 0
                and int(mh.get("v10", 0)) == 1
                and mh.get("state_or_origin", "") == str(fixture.get("infected", {}).get("expected_ammo_type", "MeleeZombie"))
            ):
                rep_valid_hit = True
                any_valid_melee = True

        if not rep_valid_hit:
            return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_melee_only_blocked_or_dummy_light")

        for ds in pre_samples:
            if int(ds.get("v3", 1)) != 0:
                return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_allow_dmg_true_before_frontier")
            if int(ds.get("v2", 0)) != 1:
                return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_gk07_director_not_alive")
            if float(ds.get("v1", 0.0)) + 1e-5 < health_pre:
                return _chk("TOM-04", "missing", reason=f"s1_r{rep_no}_gk07_director_health_decreased")
        for ds in post_samples:
            if int(ds.get("v3", -1)) != pre_dmg_b:
                return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_allow_dmg_not_restored_after_frontier")

        if stop_obs_rows:
            so = stop_obs_rows[0]
            if int(so.get("v2", 1)) != 0:
                return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_stop_obs_allow_dmg_during_not_0")
            if int(so.get("v3", -1)) != pre_dmg_b:
                return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_stop_obs_allow_dmg_post_mismatch")

        if post_end_rows:
            pe = post_end_rows[0]
            if int(pe.get("v3", -1)) != pre_dmg_b:
                return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_post_stop_end_allow_dmg_mismatch")

        if int(term_row.get("v8", -1)) != pre_dmg_b:
            return _chk("TOM-04", "fail", reason=f"s1_r{rep_no}_terminal_allow_dmg_post_mismatch")

    if not any_valid_melee:
        return _chk("TOM-04", "missing", reason="no_accredited_harmful_melee_hit")

    return _chk("TOM-04", "pass")


# Mapeo explicito personaje (fixture) -> clase fisica que `GetType()` publica en S3
# con Expansion (brief S3:165): la fixture guarda el nombre vanilla del personaje.
_B6_PHYSICAL_CLASS = {
    "SurvivorM_Mirek": "eAI_SurvivorM_Mirek",
    "SurvivorF_Eva": "eAI_SurvivorF_Eva",
}


def _b6_accepted_classes(exp_cls):
    return {exp_cls, _B6_PHYSICAL_CLASS.get(exp_cls, exp_cls)}


def _correlate_and_verify_b6_reset_obs(obs_rows, fixture):
    """Compara en Python la observación cruda tras cada reset contra la fixture (§3.2, §5 TOM-05, R5-N9, E9)."""
    if not obs_rows:
        return "missing", "missing_b6_reset_observation_rows"

    by_actor = {}
    for r in obs_rows:
        aid = r.get("actor_id", "")
        by_actor.setdefault(aid, []).append(r)

    expected_actors = fixture.get("actors", [])
    matched_keys = set()

    for exp_a in expected_actors:
        exp_id = exp_a["actor_id"]
        exp_cls = exp_a["real_class"]
        exp_mark = exp_a["mark_pos_m"]
        exp_wardrobe = {w["slot_name"]: w["item_class"] for w in exp_a.get("wardrobe", [])}

        chosen_key = None
        if exp_id in by_actor:
            chosen_key = exp_id
        else:
            candidates = []
            for k, rows_k in by_actor.items():
                if not rows_k or rows_k[0].get("real_class") not in _b6_accepted_classes(exp_cls):
                    continue
                pos_k = [
                    float(rows_k[0].get("x_m", 0.0)),
                    float(rows_k[0].get("y_m", 0.0)),
                    float(rows_k[0].get("z_m", 0.0)),
                ]
                candidates.append((_dist3(pos_k, exp_mark), k))
            candidates.sort(key=lambda x: x[0])
            if candidates and candidates[0][0] < 1.5 and candidates[0][1] not in matched_keys:
                chosen_key = candidates[0][1]

        if chosen_key is None:
            return "fail", f"b6_reset_actor_not_found_{exp_id}"
        matched_keys.add(chosen_key)

        rows_a = by_actor[chosen_key]
        if rows_a[0].get("real_class") not in _b6_accepted_classes(exp_cls):
            return "fail", f"b6_reset_persona_mismatch_{exp_id}"
        pos_a = [
            float(rows_a[0].get("x_m", 0.0)),
            float(rows_a[0].get("y_m", 0.0)),
            float(rows_a[0].get("z_m", 0.0)),
        ]
        if _dist3(pos_a, exp_mark) >= 1.5:
            return "fail", f"b6_reset_mark_distance_ge_1_5m_{exp_id}"

        # Identidad fisica del actor (R5-N9, brief:142; S3:113): el ancla `net_id` es
        # opcional, como declara el contrato de este evaluador; S3 no la publica. Si viene
        # en las filas del actor, todas tienen que coincidir y ninguna vale cero; si no
        # viene, decide la correlacion de R5-N9 (`actor_id`, o clase y marca a < 1,5 m),
        # nunca un `missing` por su ausencia.
        _net_ids = {(int(r.get("net_id_low", 0)), int(r.get("net_id_high", 0)))
                    for r in rows_a if "net_id_low" in r or "net_id_high" in r}
        if (0, 0) in _net_ids:
            return "fail", f"b6_reset_zero_entity_net_id_{exp_id}"
        if len(_net_ids) > 1:
            return "fail", f"b6_reset_actor_net_id_mismatch_{exp_id}"

        obs_wardrobe = {
            r.get("slot_name", ""): r.get("item_class", "")
            for r in rows_a
            if r.get("slot_name")
        }
        if obs_wardrobe != exp_wardrobe:
            return "fail", f"b6_reset_wardrobe_mismatch_{exp_id}"

    if len(by_actor) != len(expected_actors):
        return "fail", "b6_reset_actor_count_mismatch"

    return "pass", None


def _interp_pos_at_t(samples, t_ms):
    if not samples:
        return [0.0, 0.0, 0.0]
    if t_ms <= float(samples[0]["take_dtsum_ms"]):
        s = samples[0]
        return [float(s["cam_x_m"]), float(s["cam_y_m"]), float(s["cam_z_m"])]
    if t_ms >= float(samples[-1]["take_dtsum_ms"]):
        s = samples[-1]
        return [float(s["cam_x_m"]), float(s["cam_y_m"]), float(s["cam_z_m"])]
    for i in range(len(samples) - 1):
        t0 = float(samples[i]["take_dtsum_ms"])
        t1 = float(samples[i + 1]["take_dtsum_ms"])
        if t0 <= t_ms <= t1:
            u = (t_ms - t0) / (t1 - t0) if t1 > t0 else 0.0
            return [
                float(samples[i]["cam_x_m"]) + u * (float(samples[i + 1]["cam_x_m"]) - float(samples[i]["cam_x_m"])),
                float(samples[i]["cam_y_m"]) + u * (float(samples[i + 1]["cam_y_m"]) - float(samples[i]["cam_y_m"])),
                float(samples[i]["cam_z_m"]) + u * (float(samples[i + 1]["cam_z_m"]) - float(samples[i]["cam_z_m"])),
            ]
    s = samples[-1]
    return [float(s["cam_x_m"]), float(s["cam_y_m"]), float(s["cam_z_m"])]


def _eval_tom_05(bundle, ops, fixture, channel="rpc"):
    """TOM-05 — tres tomas con reset crudo en Python y camino B6 (§5 TOM-05, R5-N9, T1, T8, T9, BLOQ 11).

    Cada toma exige su `take_scene_prep(op="reset")` y una observacion fresca (`act_observe`) posterior al reset y
    anterior al armado. La camara se evalua desde su primer frame activo hasta su SALIDA observada (primer frame con la
    camara del jugador): las tres tomas se comparan en su prefijo comun, con continuidad exigida hasta esa frontera."""
    stage = "S1c" if channel == "common_time" else "S1"
    keys = _stage_keys(bundle, stage)
    if len(keys) < 3:
        return _chk("TOM-05", "missing", reason="s1_missing_3_repetitions")

    resets = [op for op in ops if op["verb"] == "take_scene_prep" and op["args_s"].get("op") == "reset" and op["status"] == "ok"]
    observes = _b6_observation_ops(ops)
    perturbs = [
        op for op in ops
        if op["verb"] == "take_scene_prep" and op["args_s"].get("op") == "perturb_fixture" and op["status"] == "ok"
    ]

    keyframes = fixture["camera_path"]["keyframes"]
    path_dur = float(fixture["camera_path"]["duration_ms"])
    if path_dur < 4000.0:
        return _chk("TOM-05", "fail", reason="camera_path_duration_lt_4000ms")

    used_obs = set()
    prev_arm_idx = -1
    slices = []
    for idx, key in enumerate(keys[:3], start=1):
        tslice = _get_take_slice(key, bundle, ops)
        slices.append(tslice)
        if tslice["arm_job"] is None:
            return _chk("TOM-05", "missing", reason=f"s1_r{idx}_missing_arm_job")
        arm_idx = tslice["arm_job"]["start_op"]["res_idx"]
        pre_resets = [op for op in resets if prev_arm_idx < op["res_idx"] < arm_idx]
        if not pre_resets:
            return _chk("TOM-05", "missing", reason=f"s1_r{idx}_missing_reset_before_take")
        reset_op = pre_resets[-1]
        fresh = [op for op in observes if reset_op["res_idx"] < op["res_idx"] < arm_idx and op["op_id"] not in used_obs]
        if not fresh or fresh[-1]["frame_recv"] < reset_op["frame_done"]:
            return _chk("TOM-05", "missing", reason=f"s1_r{idx}_missing_fresh_observation_after_reset")
        obs = fresh[-1]
        used_obs.add(obs["op_id"])
        if idx > 1:
            _base_obs = slices and None
            _wp = obs["read_n"].get("world_props_n"); _wa = obs["read_n"].get("world_actors_n")
            if _wp is None or _wa is None:
                return _chk("TOM-05", "missing", reason=f"s1_r{idx}_b6_world_counts_missing")
            # baseline from r1 fresh obs stored on bundle
            _bl = bundle.setdefault("_b6_baseline", {})
            if "wp" in _bl and (int(_wp) != _bl["wp"] or int(_wa) != _bl["wa"]):
                return _chk("TOM-05", "fail", reason=f"s1_r{idx}_b6_extra_entity_survives_reset")
        else:
            if obs["read_n"].get("world_props_n") is None or obs["read_n"].get("world_actors_n") is None:
                return _chk("TOM-05", "missing", reason="s1_r1_b6_world_counts_missing")
            bundle.setdefault("_b6_baseline", {}).update(
                wp=int(obs["read_n"]["world_props_n"]), wa=int(obs["read_n"]["world_actors_n"]))
        st, reason = _correlate_and_verify_b6_reset_obs(obs["read_rows"], fixture)
        if st != "pass":
            return _chk("TOM-05", st, reason=f"s1_r{idx}_{reason}")
        if idx == 2:
            if not any(prev_arm_idx < p["res_idx"] < reset_op["res_idx"] for p in perturbs):
                return _chk("TOM-05", "fail", reason="missing_perturb_fixture_before_r2_reset")
        prev_arm_idx = arm_idx

    traces_by_rep = []
    all_sampled_t = set()

    for idx, tslice in enumerate(slices, start=1):
        frames = sorted(
            [r for r in tslice["cli_rows"] if r.get("row_kind") == "frame_sample"],
            key=lambda r: int(r.get("cli_frame", 0)),
        )
        first_active = next((i for i, r in enumerate(frames) if int(r.get("sandbox_cam_active_b", 0)) == 1), None)
        if first_active is None:
            return _chk("TOM-05", "missing", reason=f"s1_r{idx}_empty_active_cam_trace")
        exit_idx = next(
            (i for i in range(first_active, len(frames)) if int(frames[i].get("sandbox_cam_active_b", 0)) == 0), None
        )
        if exit_idx is None:
            return _chk("TOM-05", "missing", reason=f"s1_r{idx}_camera_exit_not_observed")
        active_samples = frames[first_active:exit_idx]
        if not active_samples:
            return _chk("TOM-05", "missing", reason=f"s1_r{idx}_empty_active_cam_trace")

        dts = []
        for i in range(len(active_samples) - 1):
            df = int(active_samples[i + 1]["cli_frame"]) - int(active_samples[i]["cli_frame"])
            if df != 1:
                return _chk("TOM-05", "fail", reason=f"s1_r{idx}_missing_rendered_frame_in_trace")
            dts.append(float(active_samples[i + 1]["take_dtsum_ms"]) - float(active_samples[i]["take_dtsum_ms"]))
        if int(frames[exit_idx]["cli_frame"]) - int(active_samples[-1]["cli_frame"]) != 1:
            return _chk("TOM-05", "fail", reason=f"s1_r{idx}_missing_rendered_frame_before_camera_exit")

        max_t = float(active_samples[-1]["take_dtsum_ms"])
        min_t = float(active_samples[0]["take_dtsum_ms"])
        if max_t < 2800.0:
            return _chk("TOM-05", "missing", reason=f"s1_r{idx}_trace_truncated_before_2800ms")

        if len(active_samples) < 30 or not dts or max(dts) > 100.0:
            return _chk("TOM-05", "missing", reason="insufficient_frame_rate")
        med_dt = statistics.median(dts)
        if min_t > 2.0 * med_dt or dts[0] > 2.0 * med_dt or dts[-1] > 2.0 * med_dt:
            return _chk("TOM-05", "missing", reason="insufficient_frame_rate")

        for s in active_samples:
            t_s = float(s["take_dtsum_ms"])
            all_sampled_t.add(t_s)
            ana_pos, _, _, _ = eval_catmull_rom_path(keyframes, t_s)
            obs_pos = [float(s["cam_x_m"]), float(s["cam_y_m"]), float(s["cam_z_m"])]
            if _dist3(obs_pos, ana_pos) >= 0.5:
                return _chk(
                    "TOM-05",
                    "fail",
                    observed={"rep": idx, "t_ms": round(t_s, 2), "err_m": round(_dist3(obs_pos, ana_pos), 3)},
                    reason=f"s1_r{idx}_cam_deviation_vs_analytic_ge_0_5m",
                )

        traces_by_rep.append(active_samples)

    t_common_max = min(float(tr[-1]["take_dtsum_ms"]) for tr in traces_by_rep)
    grid_100 = [float(k * 100) for k in range(int(t_common_max // 100.0) + 1)]
    eval_instants = sorted(t for t in all_sampled_t.union(grid_100) if 0.0 <= t <= t_common_max)

    for t_ms in eval_instants:
        pos_r = [_interp_pos_at_t(tr, t_ms) for tr in traces_by_rep]
        ana_pos, _, _, _ = eval_catmull_rom_path(keyframes, t_ms)
        for r_idx in range(3):
            if _dist3(pos_r[r_idx], ana_pos) >= 0.5:
                return _chk("TOM-05", "fail", reason="b6_grid_deviation_vs_analytic_ge_0_5m")
        for i in range(3):
            for j in range(i + 1, 3):
                if _dist3(pos_r[i], pos_r[j]) >= 0.5:
                    return _chk("TOM-05", "fail", reason="b6_inter_take_deviation_ge_0_5m")

    return _chk("TOM-05", "pass")


def _post_terminal_coverage_insufficient(tslice, bundle, term_row):
    """Cobertura de los dos peers hasta despues del terminal, sin huecos > 2 intervalos medianos.

    En el servidor se miran las `act_sample` en su tick; en el cliente, las `frame_sample`
    proyectadas a `h_ms` con su calibracion y el terminal proyectado con la del servidor.
    Una sola muestra por peer, o muestras solo anteriores al terminal, no cubren."""
    term_tick = float(term_row.get("v2", 0.0))
    act_ticks = sorted(float(r.get("srv_tick_ms", 0.0)) for r in tslice["srv_rows"]
                       if r.get("row_kind") == "act_sample")
    if not act_ticks or not any(t > term_tick for t in act_ticks):
        return True
    if _coverage_insufficient(act_ticks, act_ticks[0], term_tick):
        return True
    if not tslice["srv_rows"] or not tslice["cli_rows"]:
        return True
    srv_ticks = [float(r.get("srv_tick_ms", 0.0)) for r in tslice["srv_rows"]]
    cli_ticks_all = [float(r.get("cli_tick_ms", 0.0)) for r in tslice["cli_rows"]]
    srv_cal = _fallback_peer_cal(bundle, "server", min(srv_ticks), max(srv_ticks), gen=tslice.get("gen"))
    cli_cal = _fallback_peer_cal(bundle, "client", min(cli_ticks_all), max(cli_ticks_all), gen=tslice.get("gen"))
    if srv_cal is None or cli_cal is None:
        return True
    term_h = _project_interval(term_tick, term_tick, srv_cal)[0]
    frame_h = sorted(_project_interval(float(r.get("cli_tick_ms", 0.0)), float(r.get("cli_tick_ms", 0.0)), cli_cal)[0]
                     for r in tslice["cli_rows"] if r.get("row_kind") == "frame_sample")
    if not frame_h or not any(t > term_h for t in frame_h):
        return True
    return _coverage_insufficient(frame_h, frame_h[0], term_h)


def _eval_tom_06(bundle, ops, ctx):
    """TOM-06 — negativas de preparacion, conexion (`take-conn-drop` 2 ramas) y stops (§5 TOM-06, R4-N17, R5-N5, T13)."""
    lease_ms = ctx["lease_ms"]
    broken_prep_ops = [
        op for op in ops
        if op["verb"] == "take_arm"
        and (
            op["args_s"].get("expect_err") in ("cam_not_ready", "actor_incapable", "no_director")
            or any(tag in op["args_s"].get("take_id", "") for tag in ("cam_not_ready", "actor_incapable", "no_director"))
        )
    ]
    if broken_prep_ops and any(op["status"] == "ok" for op in broken_prep_ops):
        return _chk("TOM-06", "fail", reason="take_arm_accepted_broken_prep")

    arm_errors = {
        op["reason"] or op["read_s"].get("err", "")
        for op in ops
        if op["verb"] == "take_arm" and op["status"] in ("error", "rejected")
    }
    for req_err in ("cam_not_ready", "actor_incapable", "no_director"):
        if req_err not in arm_errors:
            return _chk("TOM-06", "missing", reason=f"missing_sync_arm_error_{req_err}")

    s3a = _case_keys(bundle, ("S3a",))
    for c_id in ("conn_drop_no_effects", "conn_drop_after_effects", "stop_before_go", "double_stop_at_go", "stop_at_600ms"):
        if c_id not in s3a:
            return _chk("TOM-06", "missing", reason=f"s3a_missing_case_{c_id}")

    cut_pairs = _pair_cuts(bundle)

    # Un armado rechazado exige observacion cruda que cubra el intento y un plazo despues, atribuida
    # por intervalos observados y no por take_id (un observador de segmento vale, tambien si ya
    # estaba activo antes del intento); sin cobertura suficiente de los dos peers, missing.
    for _op in broken_prep_ops:
        if _op["status"] == "ok":
            continue
        _f0 = int(_op.get("frame_recv", 0))
        _meta_tids_s = {k[1] for k in bundle["take_metas"]}
        _seg_jobs = {j["job_id"] for j in bundle["srv_obs_jobs"] if j.get("take_id") not in _meta_tids_s}
        _cand_srv = [r for r in bundle["srv_obs_rows"]
                     if r.get("_watch_job_id") in _seg_jobs
                     and _f0 <= int(r.get("srv_frame", 0)) <= _f0 + 30]
        # El observador de segmento acompaña al de servidor: sus frames caen en la ventana del
        # intento proyectada a `h_ms`, haya arrancado antes o despues del intento.
        _t_op = float(_op.get("t_result") or 0.0)
        # El watch de cliente que vale es el que acompana al observador de servidor que cubre el
        # intento (arranquen antes o despues el uno del otro): sus inicios estan proximos.
        _meta_tids = {k[1] for k in bundle["take_metas"]}
        _by_watch = {}
        for _r in bundle["cli_watch_rows"]:
            _by_watch.setdefault(_r.get("_watch_job_id"), []).append(_r)
        _cand_cli = []
        for _job_w in bundle["cli_watch_jobs"]:
            if _job_w.get("take_id") in _meta_tids:
                continue  # el observador de segmento no es una toma: no tiene `take_meta`
            _rows_w = _by_watch.get(_job_w["job_id"], [])
            _tkc = [float(r.get("cli_tick_ms", 0.0)) for r in _rows_w]
            _ccal_w = _fallback_peer_cal(bundle, "client", min(_tkc), max(_tkc)) if _tkc else None
            def _in_win(_r, _cal=_ccal_w):
                _p = _project_interval(float(_r.get("cli_tick_ms", 0.0)), float(_r.get("cli_tick_ms", 0.0)), _cal)[0] \
                    if _cal is not None else float(_r.get("cli_tick_ms", 0.0))
                return _t_op - 100.0 <= _p <= _t_op + 1700.0
            _in = [r for r in _rows_w if _in_win(r)]
            # Cobertura suficiente del plazo completo [t-100, t+1700], sin huecos mayores
            # que el doble del intervalo mediano: dos frames al principio no cubren el plazo.
            _proj = sorted((_project_interval(float(r.get("cli_tick_ms", 0.0)), float(r.get("cli_tick_ms", 0.0)),
                                              _ccal_w)[0] if _ccal_w is not None else float(r.get("cli_tick_ms", 0.0)),
                            int(r.get("cli_frame", 0)))
                           for r in _rows_w if r.get("row_kind") == "frame_sample")
            if len(_in) >= 2 and not _coverage_insufficient_frames(_proj, _t_op - 100.0, _t_op + 1700.0):
                _cand_cli = _in
                break
        if not _cand_cli:
            return _chk("TOM-06", "missing", reason="rejected_arm_without_raw_observation")
        if not _cand_srv or max(int(r.get("srv_frame", 0)) for r in _cand_srv) - min(int(r.get("srv_frame", 0)) for r in _cand_srv) < 20:
            return _chk("TOM-06", "missing", reason="rejected_arm_without_raw_observation")
        if any(r.get("row_kind") == "act_sample" and (float(r.get("v4", 0.0)) > 0.05 or int(r.get("v5", 0)) != 0) for r in _cand_srv) \
                or any(r.get("row_kind") == "frame_sample" and int(r.get("sandbox_cam_active_b", 0)) == 1 for r in _cand_cli):
            return _chk("TOM-06", "fail", reason="rejected_arm_rolled_in_raw_rows")
    # C5/D: un armado rechazado no rueda: observacion cruda con su take_id no puede mostrar efectos.
    for _op in broken_prep_ops:
        _etid = _op["args_s"].get("take_id", "")
        _erows = [r for r in bundle["srv_obs_rows"] if r.get("_watch_take_id") == _etid]
        _ecli = [r for r in bundle["cli_watch_rows"] if r.get("_watch_take_id") == _etid]
        if any(r.get("row_kind") == "act_sample" and (float(r.get("v4", 0.0)) > 0.05 or int(r.get("v5", 0)) != 0) for r in _erows) \
                or any(r.get("row_kind") == "frame_sample" and int(r.get("sandbox_cam_active_b", 0)) == 1 for r in _ecli):
            return _chk("TOM-06", "fail", reason="rejected_arm_rolled_in_raw_rows")
    key_no = s3a["conn_drop_no_effects"]
    ts_no = _get_take_slice(key_no, bundle, ops)
    if not any(r.get("row_kind") == "act_sample" for r in ts_no["srv_rows"]) \
            or not any(r.get("row_kind") == "frame_sample" for r in ts_no["cli_rows"]):
        return _chk("TOM-06", "missing", reason="conn_drop_no_effects_without_raw_observation")
    if any(r.get("row_kind") in ("go_sent", "dispatch") for r in ts_no["arm_rows"]):
        return _chk("TOM-06", "fail", reason="conn_drop_no_effects_emitted_go_or_dispatch")
    if any(r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_1" and float(r.get("v4", 0.0)) > 0.05 for r in ts_no["srv_rows"]) \
            or any(r.get("row_kind") == "act_sample" and r.get("subject_id") == "actor_2" and int(r.get("v5", 0)) != 0 for r in ts_no["srv_rows"]):
        return _chk("TOM-06", "fail", reason="conn_drop_no_effects_actors_started_in_raw_rows")
    if any(r.get("row_kind") == "frame_sample" and int(r.get("sandbox_cam_active_b", 0)) == 1 for r in ts_no["cli_rows"]):
        return _chk("TOM-06", "fail", reason="conn_drop_no_effects_activated_camera")
    t_state, t_no = _take_terminal(ts_no, bundle)
    if t_state == "duplicate":
        return _chk("TOM-06", "fail", reason="conn_drop_no_effects_duplicate_take_terminal")
    if t_state != "ok" or "terminada" in t_no.get("state_or_origin", ""):
        return _chk("TOM-06", "fail", reason="conn_drop_no_effects_invalid_terminal")
    if _post_terminal_coverage_insufficient(ts_no, bundle, t_no):
        return _chk("TOM-06", "missing", reason="conn_drop_no_effects_without_post_terminal_coverage")
    cuts_no = [p for p in cut_pairs if p[0].get("_key") == key_no]
    if not cuts_no:
        return _chk("TOM-06", "missing", reason="conn_drop_no_effects_missing_cut_window")
    for cw, bc in cuts_no:
        st_l, why_l = _verify_lease_discipline(cw, bc, ts_no, lease_ms, ctx.get("hold_ms",2000.0), bundle=bundle)
        if st_l != "pass":
            return _chk("TOM-06", st_l, reason=why_l)

    key_af = s3a["conn_drop_after_effects"]
    ts_af = _get_take_slice(key_af, bundle, ops)
    arm_job_after = ts_af["arm_job"]
    if not arm_job_after:
        return _chk("TOM-06", "missing", reason="conn_drop_after_effects_missing_arm_job")
    if not any(r.get("row_kind") == "go_sent" for r in ts_af["arm_rows"]):
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_missing_go_sent")
    if not any(r.get("row_kind") == "dispatch" for r in ts_af["arm_rows"]):
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_missing_dispatch")
    if not any(r.get("row_kind") == "frame_sample" and int(r.get("sandbox_cam_active_b", 0)) == 1 for r in ts_af["cli_rows"]):
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_no_active_cam_frames")
    if any(r.get("row_kind") in ("take_terminal", "cleanup_done") for r in ts_af["arm_rows"]):
        return _chk("TOM-06", "fail", reason="terminal_row_illegally_appended_to_stopped_take_arm")

    t_state, tr = _take_terminal(ts_af, bundle)
    if t_state == "duplicate":
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_duplicate_take_terminal")
    cleanup_after = [r for r in ts_af["srv_rows"] if r.get("row_kind") == "cleanup_done" and r.get("subject_id") == ts_af["take_id"]]
    cli_exit_after = [r for r in ts_af["cli_rows"] if r.get("row_kind") == "cli_safety_exit"]
    if t_state != "ok" or not cleanup_after or not cli_exit_after:
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_missing_r5_n5_terminal_evidence")
    if tr.get("state_or_origin") != "parada:hombre_muerto":
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_wrong_terminal_state_or_origin")
    if int(tr.get("v6", 0)) != 1 or int(tr.get("v7", 0)) != 1:
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_transitions_or_restorations_not_1")
    if int(tr.get("v9", 1)) != 0 or int(tr.get("v10", 1)) != 0 or int(tr.get("v11", 1)) != 0:
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_cues_or_pending_not_cancelled")
    _term_tick_af = float(tr.get("v2", 0.0))
    if any(r.get("row_kind") == "act_sample" and float(r.get("srv_tick_ms", 0.0)) > _term_tick_af
           and (int(r.get("v9", 0)) != 0 or int(r.get("v10", 0)) != 0 or int(r.get("v11", 0)) != 0
                or int(r.get("v7", 0)) in (1, 44) or int(r.get("v6", 0)) in (1000, 1050))
           for r in ts_af["srv_rows"]):
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_cues_executed_after_terminal_in_raw_rows")
    # C5: control recuperado tras efectos = respuesta de mirada posterior al pulso, como TOM-02.
    _ref_af = _raw_look_reference(ts_af["cli_rows"])
    if not _verify_look_response_after_local_exit(
            ts_af["cli_rows"], ts_af["stimuli"], 10.0 if _ref_af is None else _ref_af,
            float(bundle["run_meta"].get("eps_look_deg", 0.5)),
            1.0 if float(bundle["run_meta"].get("calib_sign", 1.0)) >= 0 else -1.0,
            int(cli_exit_after[0].get("aux_n", 0)) if cli_exit_after else 0, bundle=bundle):
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_no_look_response_after_pulse")
    _prior_af = _raw_prior_allow(ts_af)
    if _prior_af is None:
        return _chk("TOM-06", "missing", reason="conn_drop_after_effects_missing_raw_prior_director_reading")
    expected_pre_dmg = _prior_af[0]
    _arm_ready_af = [r for r in ts_af["arm_rows"] if r.get("row_kind") == "arm_ready"]
    if _arm_ready_af and int(_arm_ready_af[0].get("v1", -1)) != expected_pre_dmg:
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_arm_ready_differs_from_raw_prior")
    if int(tr.get("v8", -1)) != expected_pre_dmg:
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_allow_dmg_not_restored")
    post_dir = [
        r for r in ts_af["srv_rows"]
        if r.get("row_kind") == "director_sample" and int(r.get("srv_frame", 0)) > int(tr.get("v5", 0))
    ]
    if not post_dir:
        return _chk("TOM-06", "missing", reason="conn_drop_after_effects_no_raw_director_reading_after_restoration")
    if any(int(r.get("v3", -1)) != expected_pre_dmg for r in post_dir):
        return _chk("TOM-06", "fail", reason="conn_drop_after_effects_allow_dmg_not_restored_in_later_readings")

    cuts_after = [p for p in cut_pairs if p[0].get("_key") == key_af]
    if not cuts_after:
        return _chk("TOM-06", "missing", reason="conn_drop_after_effects_missing_cut_window")
    for cw, bc in cuts_after:
        st_l, why_l = _verify_lease_discipline(cw, bc, ts_af, lease_ms, ctx.get("hold_ms",2000.0), bundle=bundle)
        if st_l != "pass":
            return _chk("TOM-06", st_l, reason=why_l)
        if bc["peer"] == "server":
            reconn_tick = float(bc["reconnect_tick"])
            if float(tr.get("v4", 0.0)) <= lease_ms:
                return _chk("TOM-06", "fail", reason="conn_drop_srv_lease_age_not_gt_lease_ms")
            if arm_job_after["onjobend_tick_ms"] <= 0.0 or arm_job_after["onjobend_tick_ms"] >= reconn_tick:
                return _chk("TOM-06", "fail", reason="conn_drop_onjobend_not_before_reconnection")
            if arm_job_after["released_tick_ms"] <= 0.0 or arm_job_after["released_tick_ms"] >= reconn_tick:
                return _chk("TOM-06", "fail", reason="conn_drop_released_not_before_reconnection")

    for stop_case in ("stop_before_go", "double_stop_at_go", "stop_at_600ms"):
        ts_st = _get_take_slice(s3a[stop_case], bundle, ops)
        if not any(r.get("row_kind") == "act_sample" for r in ts_st["srv_rows"]) \
                or not any(r.get("row_kind") == "frame_sample" for r in ts_st["cli_rows"]):
            return _chk("TOM-06", "missing", reason=f"{stop_case}_without_raw_observation")
        t_state, t_row = _take_terminal(ts_st, bundle)
        if t_state == "duplicate":
            return _chk("TOM-06", "fail", reason=f"{stop_case}_duplicate_take_terminal")
        if t_state != "ok":
            return _chk("TOM-06", "fail", reason=f"{stop_case}_missing_take_terminal")
        if not t_row.get("state_or_origin", "").startswith("parada:") or "terminad" in t_row.get("state_or_origin", ""):
            return _chk("TOM-06", "fail", reason=f"{stop_case}_invalid_terminal_state")
        if int(t_row.get("v6", 0)) != 1 or int(t_row.get("v7", 0)) != 1:
            return _chk("TOM-06", "fail", reason=f"{stop_case}_multiple_transitions_or_restorations")
        if _post_terminal_coverage_insufficient(ts_st, bundle, t_row):
            return _chk("TOM-06", "missing", reason=f"{stop_case}_without_post_terminal_coverage")
        _tt = float(t_row.get("v2", 0.0))
        if any(r.get("row_kind") == "act_sample" and float(r.get("srv_tick_ms", 0.0)) > _tt
               and (float(r.get("v4", 0.0)) > 0.05 or (r.get("subject_id") == "actor_2" and int(r.get("v5", 0)) != 0))
               for r in ts_st["srv_rows"]):
            return _chk("TOM-06", "fail", reason=f"{stop_case}_rolled_after_stop_in_raw_rows")
        stop_ops = [
            op for op in ops
            if op["verb"] == "take_stop" and op["status"] == "ok" and op["args_s"].get("take_id") == ts_st["take_id"]
        ]
        need = 2 if stop_case == "double_stop_at_go" else 1
        if len(stop_ops) < need:
            return _chk("TOM-06", "missing", reason=f"{stop_case}_missing_raw_take_stop_orders")
        if any(int(op["read_n"].get("transitions_n", 0)) != 1 or int(op["read_n"].get("restorations_n", 0)) != 1 for op in stop_ops):
            return _chk("TOM-06", "fail", reason=f"{stop_case}_take_stop_repeated_effects")

    return _chk("TOM-06", "pass")


def _fallback_peer_cal(bundle, peer, tick_lo, tick_hi, gen=None):
    """Calibracion por intervalos desde los `take_clock_ping` crudos del mismo peer/instancia/generacion.

    Se usa solo cuando la toma no tiene pares de calibracion propios de etapa (cortes de S3a/S3c): los pings
    deben rodear el intervalo de ticks pedido y su interseccion debe ser estrecha."""
    if bundle is None:
        return None
    cands = [v for v in bundle.get("pings", {}).values() if v["peer"] == peer]
    if not cands:
        return None
    insts = {}
    for v in cands:
        insts.setdefault(v["inst"], []).append(v)
    best = None
    best_key = None
    for inst, vs in insts.items():
        lo = max(v["t_lo"] - v["peer_tick_ms"] for v in vs)
        hi = min(v["t_hi"] - v["peer_tick_ms"] for v in vs)
        if lo > hi or hi - lo > 40.0:
            continue
        bracketing = any(v["peer_tick_ms"] < tick_lo for v in vs) and any(v["peer_tick_ms"] > tick_hi for v in vs)
        gen_match = gen is not None and any(v["gen"] == gen for v in vs)
        dist = min(abs(v["peer_tick_ms"] - tick_lo) for v in vs)
        key = (0 if bracketing else 1, 0 if gen_match else 1, dist)
        if best is None or key < best_key:
            best = {"theta_lo": lo, "theta_hi": hi, "width": hi - lo, "inst": inst, "epoch": 0, "gen": gen or 1}
            best_key = key
    return best


def _raw_look_reference(cli_rows):
    """Referencia de mirada cruda: guiñada del ultimo frame de camara de jugador anterior al GO de la toma.

    Es la `frame_sample` posterior a la sustitucion sin pulso y anterior al GO (brief :174); nunca la
    declaracion `take_meta.contemp_yaw_ref_deg`, que solo se contrasta con ella."""
    frames = sorted([r for r in cli_rows if r.get("row_kind") == "frame_sample"], key=lambda r: int(r.get("cli_frame", 0)))
    go_frames = [int(r["cli_frame"]) for r in cli_rows if r.get("row_kind") in ("go_recv", "go_deliver")]
    go_f = min(go_frames) if go_frames else None
    pre = [r for r in frames if int(r.get("sandbox_cam_active_b", 1)) == 0 and (go_f is None or int(r["cli_frame"]) < go_f)]
    if pre:
        return float(pre[-1].get("cam_yaw_deg", 0.0))
    pre_all = [r for r in frames if int(r.get("sandbox_cam_active_b", 1)) == 0]
    return float(pre_all[0].get("cam_yaw_deg", 0.0)) if pre_all else None


def _verify_look_response_after_local_exit(cli_rows, stimuli, contemp_yaw_ref, eps_look_deg, calib_sign, after_exit_frame,
                                           cli_cal=None, bundle=None):
    """C7/T4: la respuesta es un frame posterior a un pulso, en su sentido; un desplazamiento previo al pulso no vale.

    Toda comparacion entre el tick del cliente y el `h_ms` del arnes pasa por la calibracion por intervalos:
    un frame es anterior al pulso solo si la cota superior de su proyeccion a `h_ms` es anterior."""
    pulses = sorted([s for s in stimuli if s.get("stim_type") == "look_pulse"], key=lambda s: float(s.get("h_ms", 0.0)))
    if not pulses:
        return False
    first_pulse = float(pulses[0].get("h_ms", 0.0))
    frames = sorted([r for r in cli_rows if r.get("row_kind") == "frame_sample"
                     and int(r.get("sandbox_cam_active_b", 1)) == 0 and int(r.get("cli_frame", 0)) > after_exit_frame],
                    key=lambda r: int(r.get("cli_frame", 0)))
    if cli_cal is None and bundle is not None and frames:
        ticks = [float(r.get("cli_tick_ms", 0.0)) for r in frames]
        cli_cal = _fallback_peer_cal(bundle, "client", min(ticks), max(ticks))
    pre_yaw = None
    for r in frames:
        dyaw = _norm_yaw_deg(float(r.get("cam_yaw_deg", 0.0)) - float(contemp_yaw_ref)) * calib_sign
        tick = float(r.get("cli_tick_ms", 0.0))
        if cli_cal is not None:
            lo_h, hi_h = _project_interval(tick, tick, cli_cal)
        else:
            lo_h, hi_h = tick, tick
        if hi_h < first_pulse:
            if dyaw >= eps_look_deg:
                return False
            pre_yaw = float(r.get("cam_yaw_deg", 0.0))
            continue
        if lo_h < first_pulse:
            continue
        if dyaw >= eps_look_deg and (pre_yaw is None or abs(_norm_yaw_deg(float(r.get("cam_yaw_deg", 0.0)) - pre_yaw)) >= eps_look_deg):
            return True
    return False


def _eval_tom_07(bundle, ops, ctx, hellos=None):
    """TOM-07 — negativas de tecla (S3b), reintentos/carreras/hombre muerto (S3c) y reinicio de proceso (S3d)."""
    if bundle["identity_collisions"]:
        return _chk("TOM-07", "missing", reason="take_identity_collision_same_epoch_and_take_id")

    res = _tom07_ui_negatives(bundle, ops)
    if res is not None:
        return _chk("TOM-07", res[0], reason=res[1])

    s3b = _case_keys(bundle, ("S3b",))
    if "prior_terminal_same_epoch" not in s3b:
        return _chk("TOM-07", "missing", reason="s3b_missing_prior_terminal_take")
    prior_key = s3b["prior_terminal_same_epoch"]
    ts_prior = _get_take_slice(prior_key, bundle, ops)
    p_state, _p = _take_terminal(ts_prior, bundle)
    if ts_prior["arm_job"] is None or p_state != "ok":
        return _chk("TOM-07", "fail", reason="t3_prior_take_not_really_armed_and_terminated")

    # S4 (cadena de guardianas de S3b): la secuencia por epoch de sus TAKE_STATE se reconstruye antes
    # de juzgar cada caso, para que una secuencia rota de una guardiana no la tape el detalle de otra.
    _gseq_rows = []
    for _k in bundle["take_order"]:
        if bundle["take_metas"].get(_k, {}).get("stage") != "S3b":
            continue
        for _r in _get_take_slice(_k, bundle, ops)["cli_rows"]:
            if _r.get("row_kind") == "take_state_recv":
                _gseq_rows.append(_r)
    _gseq_rows.sort(key=lambda r: float(r.get("cli_tick_ms", 0.0)))
    _glast = {}
    for _r in _gseq_rows:
        _ep = int(_r.get("ack_cur_epoch_n", 0)); _sq = int(_r.get("aux_n", 0))
        _snap = (_r.get("ack_cur_take_id"), _r.get("ack_cur_state"), _r.get("ack_cur_origin"), _r.get("detail"))
        if _ep in _glast:
            _lsq, _lsnap = _glast[_ep]
            if _sq < _lsq or (_sq == _lsq and _snap != _lsnap):
                return _chk("TOM-07", "fail", reason="state_seq_not_positive_and_monotonic_in_epoch")
        _glast[_ep] = (_sq, _snap)

    rej_by_case = {}
    for r in bundle["key_rejections"]:
        rej_by_case.setdefault(r.get("case_id"), []).append(r)
    for req_rej in S3B_CASES:
        if req_rej not in rej_by_case:
            return _chk("TOM-07", "missing", reason=f"s3b_missing_rejection_{req_rej}")
        if len(rej_by_case[req_rej]) != 1:
            return _chk("TOM-07", "fail", reason=f"s3b_{req_rej}_not_exactly_one_rejection")
    guardians = [rej_by_case[c][0].get("_key") for c in S3B_CASES]
    if len(set(guardians)) != 4 or any(g is None for g in guardians):
        return _chk("TOM-07", "fail", reason="t10_guardian_not_unique_per_case")
    for case_id in S3B_CASES:
        res = _tom07_rejection_case(bundle, ops, rej_by_case[case_id][0], case_id, prior_key)
        if res is not None:
            return _chk("TOM-07", res[0], reason=res[1])

    c3 = _case_keys(bundle, ("S3c", "S3d"))
    required_s3c = (
        "drop_first_req", "drop_first_ack", "simul_key_and_web", "held_go_after_key",
        "stale_notify_take_a", "stale_notify_take_b", "ack2", "new", "epoch_dup_1", "epoch_dup_2",
        "cut_nokey", "cut_before", "cut_after", "procdup_1", "procdup_2",
    )
    for cname in required_s3c:
        if cname not in c3:
            return _chk("TOM-07", "missing", reason=f"s3c_missing_case_{cname}")

    res = _tom07_drop_first_req(bundle, ops, c3["drop_first_req"])
    if res is not None:
        return _chk("TOM-07", res[0], reason=res[1])
    res = _tom07_drop_first_ack(bundle, ops, c3["drop_first_ack"])
    if res is not None:
        return _chk("TOM-07", res[0], reason=res[1])

    ts_sim = _get_take_slice(c3["simul_key_and_web"], bundle, ops)
    t_state, term_sim = _take_terminal(ts_sim, bundle)
    if t_state != "ok" or int(term_sim.get("v6", 0)) != 1 or int(term_sim.get("v7", 0)) != 1:
        return _chk("TOM-07", "fail", reason="simultaneous_key_and_web_produced_multiple_stops")
    # La carrera se ejerce de verdad: las dos entradas (tecla y web) con sus filas crudas y su orden web.
    sim_stim_types = {s.get("stim_type") for s in ts_sim["stimuli"]}
    if not ({"key_press", "key_hold"} & sim_stim_types) or "web_stop" not in sim_stim_types:
        return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_missing_race_stimuli")
    if not any(r.get("row_kind") in ("key_edge", "rpc_stop_sent") for r in ts_sim["cli_rows"]):
        return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_missing_key_rows")
    if not any(r.get("row_kind") == "key_rpc" for r in ts_sim["srv_rows"]):
        return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_missing_server_key_rpc")
    if not any(op["verb"] == "take_stop" and op["args_s"].get("take_id") == ts_sim["take_id"] for op in ops):
        return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_missing_web_stop_order")
    # «A la vez» sin inventar los 250 ms: las dos entradas crudas en vuelo antes de la transicion, la
    # segunda procesada despues de ese terminal sin efectos y una sola transicion. Sin carrera, missing.
    _web_sim = [op for op in ops if op["verb"] == "take_stop" and op["status"] == "ok"
                and op["args_s"].get("take_id") == ts_sim["take_id"]]
    _sent_sim = sorted([r for r in ts_sim["cli_rows"] if r.get("row_kind") == "rpc_stop_sent"],
                       key=lambda r: float(r.get("cli_tick_ms", 0.0)))
    _edge_sim = sorted([r for r in ts_sim["cli_rows"] if r.get("row_kind") == "key_edge"],
                       key=lambda r: float(r.get("cli_tick_ms", 0.0)))
    if not _web_sim or _web_sim[0].get("t_enq") is None or (not _sent_sim and not _edge_sim):
        return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_race_not_observed")
    _srv_ticks = [float(r.get("srv_tick_ms", 0.0)) for r in ts_sim["srv_rows"]] or [float(term_sim.get("v2", 0.0))]
    _cli_ticks = [float(r.get("cli_tick_ms", 0.0)) for r in ts_sim["cli_rows"]] or [0.0]
    _scal = _fallback_peer_cal(bundle, "server", min(_srv_ticks), max(_srv_ticks), gen=ts_sim["gen"])
    _ccal = _fallback_peer_cal(bundle, "client", min(_cli_ticks), max(_cli_ticks), gen=ts_sim["gen"])
    if _scal is None or _ccal is None:
        return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_race_not_observed")
    _term_lo, _term_hi = _project_interval(float(term_sim.get("v2", 0.0)), float(term_sim.get("v2", 0.0)), _scal)
    _key_tick = float((_sent_sim or _edge_sim)[0].get("cli_tick_ms", 0.0))
    _key_lo, _key_hi = _project_interval(_key_tick, _key_tick, _ccal)
    _web_enq = float(_web_sim[0]["t_enq"])
    if not (_web_enq <= _term_hi and _key_lo <= _term_hi):
        return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_not_temporally_correlated")
    _origin_sim = str(term_sim.get("state_or_origin", ""))
    if _origin_sim.endswith(":juego"):
        if int(_web_sim[0].get("frame_recv", -1)) < int(term_sim.get("v1", -2)):
            return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_race_not_observed")
    elif _origin_sim.endswith(":web"):
        _krpc_sim = sorted([r for r in ts_sim["srv_rows"] if r.get("row_kind") == "key_rpc"],
                           key=lambda r: float(r.get("srv_tick_ms", 0.0)))
        if not _krpc_sim or _project_interval(float(_krpc_sim[0].get("srv_tick_ms", 0.0)),
                                              float(_krpc_sim[0].get("srv_tick_ms", 0.0)), _scal)[0] < _term_lo:
            return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_race_not_observed")
    else:
        return _chk("TOM-07", "missing", reason="simultaneous_key_and_web_race_not_observed")

    ts_hgo = _get_take_slice(c3["held_go_after_key"], bundle, ops)
    key_edges_hgo = [r for r in ts_hgo["cli_rows"] if r.get("row_kind") == "key_edge"]
    if not key_edges_hgo:
        return _chk("TOM-07", "missing", reason="held_go_missing_key_edge")
    key_frame_hgo = int(key_edges_hgo[0]["cli_frame"])
    go_deliver = [r for r in ts_hgo["cli_rows"] if r.get("row_kind") == "go_deliver"]
    after_frames = [
        r for r in ts_hgo["cli_rows"]
        if r.get("row_kind") == "frame_sample" and int(r.get("cli_frame", 0)) > key_frame_hgo
    ]
    if not go_deliver or not after_frames:
        return _chk("TOM-07", "missing", reason="held_go_not_observed_after_key_press")
    cam_prep_ops = [op for op in ops if op["verb"] == "take_cam_prep" and op["status"] == "ok"]
    release_go_ops = [op for op in cam_prep_ops if op["args_s"].get("op") == "release_held_go"]
    if (
        any(int(r.get("sandbox_cam_active_b", 0)) == 1 for r in after_frames)
        or not release_go_ops
        or int(release_go_ops[-1]["read_n"].get("late_go_ignored_n", 0)) < 1
    ):
        return _chk("TOM-07", "fail", reason="late_go_reactivated_camera_after_key_press")

    res = _tom07_stale_notify(bundle, ops, c3["stale_notify_take_a"], c3["stale_notify_take_b"])
    if res is not None:
        return _chk("TOM-07", res[0], reason=res[1])

    if not c3["ack2"][1].endswith("ack2") or not c3["new"][1].endswith("new"):
        return _chk("TOM-07", "fail", reason="ack2_or_new_short_label_invalid")
    res = _tom07_late_ack_and_cache(bundle, ops, c3["ack2"], c3["new"])
    if res is not None:
        return _chk("TOM-07", res[0], reason=res[1])

    _path_dur = float((ctx.get("fixture") or {}).get("camera_path", {}).get("duration_ms", 4500.0))
    res = _tom07_epoch_cases(bundle, ops, c3["epoch_dup_1"], c3["epoch_dup_2"], "epoch_dup", False,
                             path_duration_ms=_path_dur)
    if res is not None:
        return _chk("TOM-07", res[0], reason=res[1])

    res = _tom07_cut_cases(bundle, ops, ctx, c3)
    if res is not None:
        return _chk("TOM-07", res[0], reason=res[1])

    srv_hellos = [h for h in (hellos or []) if h.get("peer") == "server"]
    if len(srv_hellos) >= 2:
        new_t = float(srv_hellos[-1].get("t_ms", 0.0))
        if _client_lease_exceeded_in_restart(bundle, new_t, ctx["lease_ms"]):
            return _chk("TOM-07", "missing", reason="s3d_server_restart_exceeded_client_lease")
    res = _tom07_epoch_cases(bundle, ops, c3["procdup_1"], c3["procdup_2"], "procdup", True,
                             path_duration_ms=_path_dur)
    if res is not None:
        return _chk("TOM-07", res[0], reason=res[1])

    # T6 (brief:365, :17, :70, :360, :370-371): `state_seq` sube en 1 en cada transicion de
    # toma (armada, rodando y terminal) del epoch. Se reconstruyen las transiciones del
    # servidor por epoch con sus filas crudas (`arm_ready`, `go_sent`, `take_terminal`),
    # ordenadas por su tick crudo, y cada instantanea observada tiene que llevar la base
    # del epoch mas las transiciones hasta ella. Solo se admiten huecos de transiciones
    # no publicables: un terminal `hombre_muerto` con el lease vencido (su fila terminal
    # tiene `lease_age > lease_ms`), que consume numero sin recepcion que lo muestre.
    # Recibir no es aplicar (brief:370): una recepcion vieja que el cliente no aplica es
    # correcta; un `status` que la aplica, o que retrocede en el epoch, es FALLA.
    _trans = []
    _kind_ord = {"armada": 0, "rodando": 1, "parada": 2, "terminada": 2}
    for _k in bundle["take_order"]:
        _tsq = _get_take_slice(_k, bundle, ops)
        _epq = int(_tsq["meta"].get("srv_epoch", 0) or 0)
        if _epq <= 0:
            _eps = [int(r.get("ack_cur_epoch_n", 0)) for r in _tsq["cli_rows"]
                    if r.get("row_kind") in ("take_state_recv", "ack_recv")]
            _epq = _eps[0] if _eps else int(_k[0])
        for _r in _tsq["arm_rows"]:
            if _r.get("row_kind") == "arm_ready":
                _trans.append((_epq, float(_r.get("srv_tick_ms", 0.0)), 0, _k[1], "armada", ""))
            elif _r.get("row_kind") == "go_sent":
                _trans.append((_epq, float(_r.get("srv_tick_ms", 0.0)), 1, _k[1], "rodando", ""))
        for _r in _tsq["srv_rows"]:
            if _r.get("row_kind") == "take_terminal":
                _stt, _sep, _org = str(_r.get("state_or_origin", "")).partition(":")
                _trans.append((_epq, float(_r.get("v2", _r.get("srv_tick_ms", 0.0))), 2, _k[1], _stt,
                               _org if (_org == "hombre_muerto" and float(_r.get("v4", 0.0)) > float(ctx.get("lease_ms", 3000.0))) else ""))
    _trans = sorted(set(_trans), key=lambda x: (x[0], x[1], x[2], x[3]))
    _rank = {}
    _hm_between = {}
    _counters = {}
    _prev_key = None
    _hm_run = 0
    for _tr in _trans:
        _epq, _tickq, _ordq, _tidq, _stateq, _hmq = _tr
        _counters[_epq] = _counters.get(_epq, 0) + 1
        _rank.setdefault((_epq, _tidq, _stateq), _counters[_epq])
        _keyq = (_epq, _tidq, _stateq)
        if _prev_key is not None and _prev_key[0] == _epq:
            _hm_between[(_prev_key, _keyq)] = _hm_run
        if _stateq == "parada" and _hmq == "hombre_muerto":
            _hm_run += 1
        else:
            _hm_run = 0 if _prev_key is None or _prev_key[0] != _epq else _hm_run
        _prev_key = _keyq
    _seq_rows = []
    for _r in bundle["cli_watch_rows"]:
        if _r.get("row_kind") in ("take_state_recv", "ack_recv"):
            _seq_rows.append((float(_r.get("cli_tick_ms", 0.0)), int(_r.get("ack_cur_epoch_n", 0)), int(_r.get("aux_n", 0)),
                              (_r.get("ack_cur_take_id"), _r.get("ack_cur_state"), _r.get("ack_cur_origin"))))
    _seq_rows.sort(key=lambda x: x[0])
    # Un `status` del cliente con un (epoch, seq) menor que otro ya aplicado en ese epoch
    # es una aplicacion retrocedida: FALLA (brief:370).
    _applied_max = {}
    for _op in sorted(ops, key=lambda o: o.get("res_idx", 0)):
        if _op["verb"] != "take_cam_prep" or _op["args_s"].get("op") != "status":
            continue
        _sq_s = int(_op["read_n"].get("cli_state_seq", 0) or 0)
        _ep_s = int(_op["read_n"].get("cli_cached_epoch", 0) or 0)
        if _sq_s <= 0 or _ep_s <= 0:
            continue
        if _ep_s in _applied_max and _sq_s < _applied_max[_ep_s]:
            return _chk("TOM-07", "fail", reason="state_seq_not_plus_one_per_transition_in_epoch")
        _applied_max[_ep_s] = max(_sq_s, _applied_max.get(_ep_s, 0))
    _by_seq = {}
    _term_seq = {}
    _last_snap = {}
    for _tick_s, _ep, _sq, _snap in _seq_rows:
        if _sq <= 0:
            return _chk("TOM-07", "fail", reason="state_seq_not_plus_one_per_transition_in_epoch")
        _kseq = (_ep, _snap[0], _sq)
        if _kseq in _by_seq and _by_seq[_kseq] != _snap:
            return _chk("TOM-07", "fail", reason="state_seq_not_plus_one_per_transition_in_epoch")
        _by_seq[_kseq] = _snap
        _kt = (_ep, _snap[0])
        if _snap[1] == "parada":
            _term_seq[_kt] = max(_sq, _term_seq.get(_kt, 0))
        if _kt in _term_seq and _snap[1] == "rodando" and _sq < _term_seq[_kt]:
            for _op in ops:
                if _op["verb"] == "take_cam_prep" and _op["args_s"].get("op") == "status" \
                        and _op["read_s"].get("cli_cached_take_id") == _snap[0] \
                        and _op["read_s"].get("cli_cached_state") == "rodando" \
                        and int(_op["read_n"].get("cli_state_seq", -1)) == _sq:
                    return _chk("TOM-07", "fail", reason="state_seq_stale_snapshot_applied_by_client")
            continue
        # Reconstruccion T6: solo las instantaneas distintas y en orden de transicion
        # deciden; una recepcion repetida de la misma instantanea lleva el mismo `seq`.
        _snap_key = (_ep, _snap[0], _snap[1])
        _rk = _rank.get(_snap_key)
        if _rk is None:
            continue  # recepcion sin transicion cruda que la reconstruya: no es aplicacion
        if _ep in _last_snap:
            _prk, _psq, _pkey = _last_snap[_ep]
            if (_snap[0], _snap[1]) == (_pkey[1], _pkey[2]):
                if _sq != _psq:
                    return _chk("TOM-07", "fail", reason="state_seq_not_plus_one_per_transition_in_epoch")
            elif _rk > _prk or (_rk == _prk and _snap[0] != _pkey[1]):
                _gap = _sq - _psq - (_rk - _prk)
                _hm_allow = 0
                # Huecos admitidos: terminales `hombre_muerto` no publicables entre las
                # dos transiciones (en el orden reconstruido del epoch).
                _hm_allow = sum(1 for _tr in _trans
                                if _tr[0] == _ep and _prk < _rank.get((_tr[0], _tr[3], _tr[4]), 0) <= _rk
                                and _tr[4] == "parada" and _tr[5] == "hombre_muerto")
                if _gap < 0 or _gap > _hm_allow:
                    return _chk("TOM-07", "fail", reason="state_seq_not_plus_one_per_transition_in_epoch")
            elif _rk < _prk and _sq >= _psq:
                return _chk("TOM-07", "fail", reason="state_seq_not_plus_one_per_transition_in_epoch")
            elif _rk < _prk:
                continue  # recepcion vieja no aplicada: no mueve la ultima aplicada
        _last_snap[_ep] = (_rk, _sq, _snap_key)

    return _chk("TOM-07", "pass")


def evaluate(part_dir, *, repo_root=None, sources=None):
    """Evalúa una carpeta de parte de S-toma usando únicamente `samples/` y `manifest.json`.

    `sources` es la costura de lectura del commit sellado (fixture, sello de la expansion, `inputs.xml`); por defecto lee
    git. Los tests la sustituyen para entregar fuentes sinteticas, nunca para saltarse una comprobacion."""
    pdir = Path(part_dir)
    root = f03_common._resolve_repo_root(repo_root)

    raw_manifest = _load_json_safe(pdir / "manifest.json")
    if not isinstance(raw_manifest, dict):
        return _make_inconcluso(["params_unverified"])

    manifest = {
        "both": bool(raw_manifest.get("both", True)),
        "build": raw_manifest.get("build"),
        "id": raw_manifest.get("id", SPIKE_ID),
        "identity": raw_manifest.get("identity"),
        "kind": raw_manifest.get("kind", "spike"),
        "params": raw_manifest.get("params") if isinstance(raw_manifest.get("params"), dict) else {},
        "schema": raw_manifest.get("schema"),
    }

    bridge_path = pdir / "samples" / "bridge.jsonl"
    scenario_path = pdir / "samples" / "scenario.jsonl"
    if not bridge_path.is_file() or not scenario_path.is_file():
        return _make_inconcluso(["artifact_unverified"])

    try:
        bridge_records = f03_common.read_jsonl(bridge_path)
        scenario_records = f03_common.read_jsonl(scenario_path)
    except Exception:
        return _make_inconcluso(["artifact_unverified"])

    ops, jobs, hellos, _ = _reconstruct_ops_and_jobs(bridge_records)
    ok_s_toma, st_reasons, ctx = _verify_s_toma_integrity(
        pdir, manifest, bridge_records, scenario_records, ops, jobs, hellos, repo_root=root, sources=sources
    )
    if not ok_s_toma:
        return _make_inconcluso(st_reasons)
    fixture = ctx["fixture"]

    timeline = _bridge_timeline(bridge_records)
    bundle = _collect_take_bundles(ops, jobs, scenario_records, timeline)
    reused = _frame_ranges_overlap(bundle)
    if reused is not None:
        return _make_inconcluso(["raw_rows_reused_across_takes"])

    tom01, channel = _eval_tom_01(bundle, ops, fixture)
    ch = channel or "rpc"
    checks = [
        tom01,
        _eval_tom_02(bundle, ops, fixture, channel=channel),
        _eval_tom_03(bundle, ops, hellos, fixture, ctx),
        _eval_tom_04(bundle, ops, channel=ch, fixture=fixture),
        _eval_tom_05(bundle, ops, fixture, channel=ch),
        _eval_tom_06(bundle, ops, ctx),
        _eval_tom_07(bundle, ops, ctx, hellos=hellos),
    ]

    # N20 (brief:467, :474): TOM-07 es diagnostico. Se calcula y se publica
    # en `metrics`, pero no entra ni en el exit, ni en los motivos, ni en los
    # checks que recibe el agregador: solo van los seis decisorios.
    _tom07 = next(c for c in checks if c["id"] == "TOM-07")
    _deciding = [c for c in checks if c["id"] != "TOM-07"]
    statuses = [c["status"] for c in _deciding]
    reasons = [c["reason"] for c in _deciding if c["status"] != "pass" and c.get("reason")]

    if "fail" in statuses:
        exit_code = 1
    elif "missing" in statuses:
        exit_code = 2
    else:
        exit_code = 0

    _diag = bundle.get("_tom01_diag") or {"desfase": [], "q4_precarga": []}
    wire_cap = int(manifest["identity"]["params"]["wire_cap"])
    return gate_core.make_verdict(
        SPIKE_ID,
        exit_code,
        checks=_deciding,
        metrics={
            "wire_cap": wire_cap,
            "channel": channel or "none",
            "tom07": {
                "detail": _tom07.get("detail", ""),
                "id": "TOM-07",
                "reason": _tom07.get("reason", ""),
                "status": _tom07["status"],
            },
            "desfase": _diag.get("desfase", []),
            "q4_precarga": _diag.get("q4_precarga", []),
        },
        reasons=list(dict.fromkeys(reasons)),
    )



class _GitSources:
    """Lectura de ficheros y de árboles de un commit del repositorio (A3/A5). Los tests pueden sustituirla."""

    def __init__(self, repo_root):
        self.root = Path(repo_root)
        self._top = None

    def _toplevel(self):
        if self._top is None:
            self._top = f03_common._git_toplevel(self.root)
        return self._top

    def show(self, git_head, rel_path):
        top = self._toplevel()
        if top is None or not isinstance(git_head, str) or not git_head.strip():
            return None
        try:
            proc = subprocess.run(
                ["git", "show", f"{git_head.strip()}:{rel_path}"],
                cwd=top,
                capture_output=True,
                check=False,
            )
        except OSError:
            return None
        return proc.stdout if proc.returncode == 0 else None

    def ls(self, git_head, prefix):
        top = self._toplevel()
        if top is None or not isinstance(git_head, str) or not git_head.strip():
            return []
        try:
            proc = subprocess.run(
                ["git", "ls-tree", "-r", "--name-only", git_head.strip(), "--", prefix],
                cwd=top,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
        except OSError:
            return []
        if proc.returncode != 0:
            return []
        return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]

    def fixture_bytes(self, git_head):
        for rel in FIXTURE_REL_CANDIDATES:
            blob = self.show(git_head, rel)
            if blob:
                return blob
        return None

    def exp_stamp(self, git_head):
        """Sello de la expansion recalculado desde las fuentes del commit (BLOQ 12). Usa la funcion de S3 si existe."""
        try:
            s3 = importlib.import_module("s3_eval")
        except Exception:
            s3 = None
        fn = getattr(s3, "compute_exp_stamp_at_commit", None)
        if callable(fn):
            try:
                return str(fn(git_head, repo_root=self.root))
            except f03_common.StampSourceUnavailableError:
                raise
            except Exception as exc:
                raise f03_common.StampSourceUnavailableError("stamp_source_unavailable") from exc
        for prefix in EXP_PROBE_PREFIXES:
            paths = self.ls(git_head, prefix)
            if not paths:
                continue
            pairs = []
            for path in sorted(paths):
                rel = path[len(prefix) + 1:] if path.startswith(prefix + "/") else path
                if rel == wire.STAMP_REL_PATH:
                    continue
                blob = self.show(git_head, path)
                if blob is None:
                    raise f03_common.StampSourceUnavailableError("stamp_source_unavailable")
                pairs.append((rel, blob))
            if pairs:
                return wire.compute_probe_stamp_from_pairs(pairs)
        raise f03_common.StampSourceUnavailableError("stamp_source_unavailable")

    def inputs_xml(self, git_head):
        for prefix in INPUTS_XML_PREFIXES:
            for path in sorted(self.ls(git_head, prefix)):
                if path.endswith("/inputs.xml"):
                    blob = self.show(git_head, path)
                    if blob:
                        return blob
        return None


def _default_keys_from_inputs_xml(xml_bytes, action_name):
    """Teclas por defecto (en orden de documento) que `inputs.xml` vincula a `action_name`; None si no se puede leer."""
    try:
        root = ET.fromstring(xml_bytes)
    except Exception:
        return None
    keys = []
    for el in root.iter():
        if el.tag != "input" or el.attrib.get("name") != action_name:
            continue
        for sub in el.iter():
            if sub.tag == "btn" and sub.attrib.get("name"):
                keys.append(sub.attrib["name"])
    return keys


def _bridge_timeline(bridge_records):
    """Polls 200 y cortes del puente por peer, con su `t_ms` (reloj del arnes) y el tick crudo del peer (BLOQ 9)."""
    polls = {"server": [], "client": []}
    cuts = []
    open_cuts = {}
    for idx, rec in enumerate(bridge_records):
        ev = rec.get("ev") or rec.get("event")
        peer = rec.get("peer")
        if ev in ("poll", "keepalive") and rec.get("http", 200) == 200 and peer in polls:
            t_ms = rec.get("t_ms")
            tick_s = rec.get("tick_s")
            if isinstance(t_ms, (int, float)) and isinstance(tick_s, (int, float)):
                held = rec.get("held_ms")
                held_f = float(held) if isinstance(held, (int, float)) and not isinstance(held, bool) else 0.0
                polls[peer].append((float(t_ms), float(tick_s) * 1000.0, idx, held_f))
        elif ev == "cut_start" and peer in polls:
            open_cuts[peer] = (rec.get("t_ms"), idx)
        elif ev == "cut_end" and peer in open_cuts:
            st_t, st_idx = open_cuts.pop(peer)
            cuts.append({"peer": peer, "start_t": st_t, "end_t": rec.get("t_ms"), "start_idx": st_idx, "end_idx": idx})
    for c in cuts:
        before = [p for p in polls[c["peer"]] if p[2] < c["start_idx"]]
        after = [p for p in polls[c["peer"]] if p[2] > c["end_idx"]]
        c["last_ok_t"] = before[-1][0] if before else None
        c["last_ok_tick"] = before[-1][1] if before else None
        c["last_ok_held_ms"] = before[-1][3] if before else 0.0
        c["reconnect_t"] = after[0][0] if after else None
        c["reconnect_tick"] = after[0][1] if after else None
    return {"polls": polls, "cuts": cuts}


def _frame_extent(rows, frame_key, tick_key):
    frames = [int(r[frame_key]) for r in rows if frame_key in r]
    ticks = [float(r[tick_key]) for r in rows if tick_key in r]
    if not frames or not ticks:
        return None
    return min(frames), max(frames), min(ticks), max(ticks)


def _collect_pings(ops):
    pings = {}
    for op in ops:
        if op["verb"] != "take_clock_ping" or op["status"] != "ok":
            continue
        n = op["read_n"]
        if "peer_tick_ms" not in n or "peer_frame" not in n:
            continue
        t_lo = op.get("t_deliver") if isinstance(op.get("t_deliver"), (int, float)) else op.get("t_enq")
        t_hi = op.get("t_result")
        if not isinstance(t_lo, (int, float)) or not isinstance(t_hi, (int, float)):
            continue
        key = (op["peer"], op["inst"], op["gen"], float(n["peer_tick_ms"]), int(n["peer_frame"]))
        pings[key] = {
            "op_id": op["op_id"],
            "peer": op["peer"],
            "inst": op["inst"],
            "gen": op["gen"],
            "peer_tick_ms": float(n["peer_tick_ms"]),
            "peer_frame": int(n["peer_frame"]),
            "t_lo": float(t_lo),
            "t_hi": float(t_hi),
        }
    return pings


def _stage_keys(bundle, stage):
    keys = [k for k in bundle["take_order"] if bundle["take_metas"].get(k, {}).get("stage") == stage]
    return sorted(keys, key=lambda k: int(bundle["take_metas"][k].get("rep", 0) or 0))


def _case_keys(bundle, stages):
    out = {}
    for k in bundle["take_order"]:
        m = bundle["take_metas"].get(k, {})
        if m.get("stage") in stages:
            out[m.get("case_id", k[1])] = k
    return out


def _slice_srv_extent(tslice):
    return _frame_extent(tslice["arm_rows"] + tslice["srv_rows"], "srv_frame", "srv_tick_ms")


def _slice_cli_extent(tslice):
    # Un acuse o un envio registrado en el watch de esta toma (de su par o de otro) no alarga
    # su ventana ni su calibracion: la extension sale de sus frames y sus recepciones propias.
    tid = tslice.get("take_id", "")
    rows = [r for r in tslice["cli_rows"]
            if r.get("row_kind") in ("frame_sample", "go_recv", "go_deliver", "key_edge", "cli_safety_exit")
            or (r.get("row_kind") == "take_state_recv" and r.get("ack_cur_take_id") == tid)]
    return _frame_extent(rows, "cli_frame", "cli_tick_ms")


def _calibrate_take(bundle, tslice, stage, rep):
    """Calibra los dos peers para una toma: (srv_cal, cli_cal, error).

    La calibracion queda ligada a la instancia y la generacion de los observadores de la toma: unos pings de otra
    instancia no calibran sus muestras, aunque el escenario los declare suyos."""
    srv_cal, err = _calibrate_peer_clock(bundle, "server", stage, rep, extent=_slice_srv_extent(tslice), gen=tslice["gen"])
    if srv_cal is None:
        return None, None, f"srv_{err}"
    cli_cal, err = _calibrate_peer_clock(bundle, "client", stage, rep, extent=_slice_cli_extent(tslice), gen=tslice["gen"])
    if cli_cal is None:
        return None, None, f"cli_{err}"
    if tslice["arm_job"] is not None and srv_cal.get("inst") != tslice["arm_job"]["start_op"].get("inst"):
        return None, None, "srv_calibration_inst_differs_from_observed_take"
    cli_watch_ids = {r.get("_watch_job_id") for r in tslice["cli_rows"]}
    cli_insts = {
        j["start_op"].get("inst") for j in bundle["cli_watch_jobs"] if j["job_id"] in cli_watch_ids
    }
    if cli_insts and cli_cal.get("inst") not in cli_insts:
        return None, None, "cli_calibration_inst_differs_from_observed_take"
    return srv_cal, cli_cal, None


def _take_terminal(tslice, bundle):
    """Registro terminal UNICO de la toma (BLOQ 10): ("ok", fila) | ("missing", None) | ("duplicate", None)."""
    gen, tid = tslice["key"]
    rows = [
        r for r in bundle["srv_obs_rows"]
        if r["_gen"] == gen and r.get("row_kind") == "take_terminal" and r.get("subject_id") == tid
    ]
    if not rows:
        return "missing", None
    if len(rows) > 1:
        return "duplicate", None
    return "ok", rows[0]


def _frame_ranges_overlap(bundle):
    """Anti-reutilizacion (BLOQ 4): los frames crudos de un mismo peer e instancia no se solapan entre tomas.

    Compartir un observador no es reutilizar muestras: dos tomas cubiertas por el mismo watch (mismo trabajo) no se
    comparan entre si; la reutilizacion se detecta entre trabajos distintos con frames solapados."""
    by_peer = {"server": [], "client": []}
    for key in bundle["take_order"]:
        ts = _get_take_slice(key, bundle)
        ext_s = _slice_srv_extent(ts)
        ext_c = _slice_cli_extent(ts)
        if ext_s is not None and ts["arm_job"] is not None:
            watch_s = {r.get("_watch_job_id") for r in ts["srv_rows"]}
            by_peer["server"].append((key, ts["gen"], ext_s[0], ext_s[1], watch_s))
        if ext_c is not None and any(r.get("row_kind") == "frame_sample" for r in ts["cli_rows"]):
            frames = [int(r["cli_frame"]) for r in ts["cli_rows"] if r.get("row_kind") == "frame_sample"]
            watch_c = {r.get("_watch_job_id") for r in ts["cli_rows"]}
            by_peer["client"].append((key, ts["gen"], min(frames), max(frames), watch_c))
    for peer, ranges in by_peer.items():
        for i in range(len(ranges)):
            for j in range(i + 1, len(ranges)):
                a = ranges[i]
                b = ranges[j]
                if a[1] != b[1] and peer == "server":
                    continue
                if a[4] & b[4]:
                    continue
                if a[2] <= b[3] and b[2] <= a[3]:
                    return peer, a[0], b[0]
    return None


def _latency_verdict(prefix, lo, hi):
    """Criterio del brief sobre la COTA SUPERIOR (BLOQ 15): una cota inferior que incluye cero no es fabricacion."""
    if hi < 0.0:
        return "fail", f"{prefix}_response_precedes_stimulus"
    if lo >= 1000.0:
        return "fail", f"{prefix}_ge_1000ms"
    if hi >= 1000.0:
        return "missing", f"{prefix}_uncertain"
    return "pass", None


def _control_recovery_interval(tslice, cli_cal, run_meta, t0_h, frame_samples, pos_cam_idx):
    """`t1`: primer frame desde `f_rel` con camara del jugador cuya guinada difiere de la referencia contemporanea en
    >= eps en el sentido del pulso y con un pulso ya emitido desde `t0` (R4-N6). Devuelve (lo, hi) o (status, motivo)."""
    eps_look_deg = float(run_meta.get("eps_look_deg", 0.5))
    calib_sign = 1.0 if float(run_meta.get("calib_sign", 1.0)) >= 0.0 else -1.0
    # Control sin estimulo de S0a (brief :159, :174): un desplazamiento sin pulso mayor que eps invalida la medida.
    if float(run_meta.get("no_pulse_shift_deg", 0.0)) >= eps_look_deg:
        return "missing", "no_pulse_shift_ge_eps_look"
    # Referencia cruda (brief :174): ultimo frame de camara de jugador anterior al primer frame activo de la toma;
    # la declaracion `contemp_yaw_ref_deg` nunca decide.
    if pos_cam_idx <= 0:
        return "missing", "missing_raw_look_reference"
    contemp_yaw_ref = float(frame_samples[pos_cam_idx - 1].get("cam_yaw_deg", 0.0))

    f_rel_idx = None
    for idx in range(pos_cam_idx, len(frame_samples)):
        if int(frame_samples[idx].get("sandbox_cam_active_b", 1)) == 0:
            f_rel_idx = idx
            break
    if f_rel_idx is None:
        return "fail", "camera_never_released"

    look_pulses = sorted(
        [s for s in tslice["stimuli"] if s.get("stim_type") == "look_pulse" and float(s.get("h_ms", 0.0)) >= t0_h],
        key=lambda s: float(s["h_ms"]),
    )
    if not look_pulses:
        return "missing", "missing_look_pulses_after_t0"
    first_pulse_h = float(look_pulses[0]["h_ms"])

    t1_idx = None
    for idx in range(f_rel_idx, len(frame_samples)):
        r = frame_samples[idx]
        if int(r.get("sandbox_cam_active_b", 1)) != 0:
            continue
        r_lo_h, r_hi_h = _project_interval(float(r["cli_tick_ms"]), float(r["cli_tick_ms"]), cli_cal)
        dyaw = _norm_yaw_deg(float(r.get("cam_yaw_deg", 0.0)) - contemp_yaw_ref) * calib_sign
        if r_hi_h < first_pulse_h:
            if dyaw >= eps_look_deg:
                return "fail", "yaw_shifted_before_look_pulse"
            continue
        if r_lo_h < first_pulse_h:
            continue
        if dyaw >= eps_look_deg:
            t1_idx = idx
            break
    if t1_idx is None:
        return "fail", "no_attributed_look_response"

    t1_pos = frame_samples[t1_idx]
    t1_neg = frame_samples[t1_idx - 1] if t1_idx > 0 else t1_pos
    t1_lo_h, t1_hi_h = _project_interval(float(t1_neg["cli_tick_ms"]), float(t1_pos["cli_tick_ms"]), cli_cal)
    return (t1_lo_h - t0_h, t1_hi_h - t0_h), None


def _check_key_stop_ack(tslice, bundle, stage_name, rep_idx, stop_obs):
    """TOM-02 (tecla): `ack_recv` con los DOS pares completos, la instantanea actual y la recepcion cruda del servidor (BLOQ 3)."""
    take_id = tslice["take_id"]
    cli_rows = tslice["cli_rows"]
    pref = f"{stage_name}_r{rep_idx}"

    key_edges = [r for r in cli_rows if r.get("row_kind") == "key_edge" and r.get("detail") == "press_accepted"]
    if not key_edges:
        return "missing", f"{pref}_key_dead_with_sandbox_cam"
    # Atribucion por contexto de la toma y `retry_seq` (brief:140, T4): `detail` no es un
    # campo del brief para esta fila, asi que un `detail` vacio dentro del watch de la
    # toma vale igual que el de la toma; un `detail` de otra toma, no.
    rpc_stops = [r for r in cli_rows if r.get("row_kind") == "rpc_stop_sent"]
    ack_recvs = [r for r in cli_rows if r.get("row_kind") == "ack_recv" and r.get("ack_req_take_id") == take_id]
    if not rpc_stops or not ack_recvs:
        return "fail", f"{pref}_missing_correlated_ack_recv"
    ack = ack_recvs[0]
    epoch = int(ack.get("ack_req_epoch_n", 0))
    if (
        epoch <= 0
        or int(ack.get("ack_cur_epoch_n", 0)) != epoch
        or ack.get("ack_req_take_id") != take_id
        or ack.get("ack_req_state") != "parada"
        or ack.get("ack_req_origin") != "juego"
        or ack.get("ack_resp_class") not in ("first_terminal", "repeat_terminal")
        or ack.get("ack_cur_take_id") != take_id
        or ack.get("ack_cur_state") != "parada"
        or ack.get("ack_cur_origin") != "juego"
    ):
        return "fail", f"{pref}_ack_recv_columns_mismatch"
    if float(ack.get("cli_tick_ms", 0.0)) < float(rpc_stops[0].get("cli_tick_ms", 0.0)):
        return "fail", f"{pref}_ack_before_rpc_stop_sent"

    # El epoch y la secuencia de la instantanea se contrastan con los TAKE_STATE crudos que el cliente recibio (T5/T6).
    state_recvs = [r for r in cli_rows if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_take_id") == take_id]
    if not state_recvs:
        return "missing", f"{pref}_no_take_state_recv_to_cross_check_ack_snapshot"
    if any(int(r.get("ack_cur_epoch_n", 0)) != epoch for r in state_recvs):
        return "fail", f"{pref}_ack_epoch_differs_from_take_state_epoch"
    term_states = [r for r in state_recvs if r.get("ack_cur_state") == "parada"]
    if not term_states or int(ack.get("aux_n", 0)) != int(term_states[-1].get("aux_n", -1)) or int(ack.get("aux_n", 0)) <= 0:
        return "fail", f"{pref}_ack_cur_seq_differs_from_terminal_take_state_seq"

    gen, _tid = tslice["key"]
    key_rpcs = [
        r for r in bundle["srv_obs_rows"]
        if r["_gen"] == gen and r.get("row_kind") == "key_rpc" and r.get("subject_id") == take_id
    ]
    if not key_rpcs:
        return "missing", f"{pref}_no_raw_server_key_rpc_record"
    sent_seqs = {int(r.get("aux_n", 0)) for r in rpc_stops}
    if any(int(r.get("v2", -1)) not in sent_seqs for r in key_rpcs):
        return "fail", f"{pref}_server_received_key_rpc_never_sent_by_client"
    if not any(r.get("state_or_origin") == "accepted" and int(r.get("v1", 0)) == epoch for r in key_rpcs):
        return "fail", f"{pref}_server_did_not_accept_key_rpc_of_this_pair"
    if int(stop_obs.get("v11", 0)) < 1:
        return "fail", f"{pref}_server_did_not_record_ack_sent"
    return "pass", None


def _binding_rows(op):
    """Vinculaciones crudas exportadas por `take_key_op` (tabla `action_name`, `key_name`; BLOQ 5)."""
    return [
        (str(r.get("action_name", "")), str(r.get("key_name", "")))
        for r in op["read_rows"]
        if "action_name" in r and "key_name" in r
    ]


def _frame_bits(row):
    aux = int(row.get("aux_n", 0))
    return aux & 1, (aux >> 1) & 1, (aux >> 2) & 1


def _pair_cuts(bundle):
    """Cada `cut_window` del escenario con SU corte real del puente (k-esimo del mismo peer), BLOQ 9."""
    by_peer = {"server": [], "client": []}
    for c in bundle["timeline"]["cuts"]:
        by_peer.setdefault(c["peer"], []).append(c)
    used = {}
    pairs = []
    for cw in bundle["cut_windows"]:
        peer = cw.get("peer")
        i = used.get(peer, 0)
        used[peer] = i + 1
        lst = by_peer.get(peer, [])
        pairs.append((cw, lst[i] if i < len(lst) else None))
    return pairs


def _norm_yaw_deg(d):
    d = float(d) % 360.0
    return d - 360.0 if d > 180.0 else d


def _verify_lease_discipline(cw, bc, tslice, lease_ms, hold_ms=2000.0, bundle=None):
    """T13/E1.7: con el lease vencido no sale GO, orden de actor, RPC ni movimiento de camara, y la limpieza corre una vez.

    El ultimo poll/keepalive 200 y la reconexion salen del PUENTE (reloj `tick_s` del propio peer); el lease es el de la
    identidad (no el declarado por el runner); la emision de cada peer se mide en SU reloj: las recepciones del otro
    peer no prueban una emision (BLOQ 9). Devuelve (status, motivo)."""
    if bc is None or bc.get("last_ok_tick") is None or bc.get("reconnect_tick") is None:
        return "missing", "cut_window_without_raw_bridge_cut"
    try:
        if abs(float(cw.get("lease_ms", -1.0)) - float(lease_ms)) > 1e-6:
            return "missing", "cut_window_lease_ms_differs_from_identity"
        # D1: sin cota de transporte inventada. La renovacion se acredita con la lectura cruda del peer
        # (ultimo poll/keepalive 200 del puente, bc); la declaracion del escenario solo se contrasta
        # dentro de la espera real del poll (hold_ms, 2000 por defecto). El escenario no desplaza el vencimiento.
        hold = float(hold_ms) if hold_ms else 2000.0
        d_h = float(cw.get("last_ok_poll_h_ms", -1e12)) - float(bc["last_ok_t"])
        d_tick = float(cw.get("last_ok_poll_tick_ms", -1e12)) - float(bc["last_ok_tick"])
        if not (-2.0 <= d_h <= hold and -2.0 <= d_tick <= hold):
            return "missing", "cut_window_declaration_differs_from_raw_bridge"
    except (TypeError, ValueError):
        return "missing", "cut_window_invalid_fields"
    # Vencimiento como intervalo (D1): [tick_s + lease, tick_s + held_ms + lease + entrega]. La incertidumbre
    # es la espera real del poll (`held_ms` del puente); la entrega se estima del propio registro del poll.
    _held = float(bc.get("last_ok_held_ms", 0.0) or 0.0)
    # El vencimiento se calcula en el reloj del peer (F0.3-0:84, V4 :631): `last_ok_t` es `h_ms`
    # del arnes y nunca se resta de un tick del peer. La cota superior solo suma, en el reloj del
    # peer, la espera del poll y el ancho de su calibracion (incertidumbre de proyeccion).
    _cal_peer = None
    if bundle is not None:
        _cal_peer = _fallback_peer_cal(bundle, bc["peer"], float(bc["last_ok_tick"]), float(bc["last_ok_tick"]))
    _deliv = float(_cal_peer["width"]) if _cal_peer is not None else 0.0
    # Transito de la respuesta del poll (F0.1 P4 :136 y P5(b) :139): el peer fija
    # `last_ok_poll` al procesar el 200, un frame despues de la entrega del puente. Ese
    # frame se mide en crudo del propio peer: tick por numero de frame en sus filas.
    _transit = 0.0
    _peer_rows = tslice["srv_rows"] if bc["peer"] == "server" else tslice["cli_rows"]
    _fkey = "srv_frame" if bc["peer"] == "server" else "cli_frame"
    _tkey = "srv_tick_ms" if bc["peer"] == "server" else "cli_tick_ms"
    _fr = sorted((int(r.get(_fkey, 0)), float(r.get(_tkey, 0.0))) for r in _peer_rows if int(r.get(_fkey, 0)) > 0)
    _rates = [(tb - ta) / (fb - fa) for (fa, ta), (fb, tb) in zip(_fr, _fr[1:]) if fb > fa and tb > ta]
    if _rates:
        _rates.sort()
        _transit = _rates[len(_rates) // 2]
    # El vencimiento se ancla al callback de ese 200 (`OnSuccess`,
    # DSBX_QA_Probe.c:979, que fija `m_LastOkPollMs = now`), no al envio del
    # poll (`SendPoll`, DSBX_QA_Probe.c:872, cuyo tick viaja en el puente
    # como `last_ok_tick`). El callback cae en un frame posterior del mismo
    # peer: se estima un frame tras el envio y el transito lo acota el
    # intervalo de frames que rodea ese callback estimado; sin frame que lo
    # rodee, vale el mayor intervalo observado de ese peer.
    _last_ok = float(bc["last_ok_tick"])

    def _bracket_around(_tick):
        _best = None
        for (fa, ta), (fb, tb) in zip(_fr, _fr[1:]):
            if fb - fa == 1 and tb > ta and ta <= _tick <= tb:
                _best = tb - ta
                break
        return _best

    _bracket = _bracket_around(_last_ok + _transit)
    if _bracket is not None:
        _transit = max(_transit, _bracket)
    expire = float(bc["last_ok_tick"]) + float(lease_ms)
    expire_hi = float(bc["last_ok_tick"]) + _held + float(lease_ms) + _deliv + _transit
    reconn = float(bc["reconnect_tick"])
    peer = bc["peer"]
    gen_rows_srv = tslice["srv_rows"]
    # C6: una recepcion en el cliente se compara con el corte del cliente, en su reloj: solo prueba emision
    # tras el vencimiento si llega vencida la ventana del cliente y todavia dentro de su corte crudo.
    if peer == "client":
        _term_rows = [r for r in tslice["srv_rows"] if r.get("row_kind") == "take_terminal"]
        _cal_rc = None
        if bundle is not None and tslice["cli_rows"]:
            _tk = [float(r.get("cli_tick_ms", 0.0)) for r in tslice["cli_rows"]]
            _cal_rc = _fallback_peer_cal(bundle, "client", min(_tk), max(_tk))
        for _rc in tslice["cli_rows"]:
            if _rc.get("row_kind") not in ("take_state_recv", "ack_recv"):
                continue
            _rt = float(_rc.get("cli_tick_ms", 0.0))
            _rh = _project_interval(_rt, _rt, _cal_rc)[1] if _cal_rc is not None else _rt
            if _rc.get("ack_cur_state") == "parada" and _rc.get("ack_cur_origin") == "hombre_muerto" \
                    and expire < _rt < reconn and _rh < float(bc.get("end_t") or 0.0) \
                    and any("hombre_muerto" in str(_tr.get("state_or_origin", "")) for _tr in _term_rows):
                return "fail", "rpc_emitted_after_lease_expiry_proven_by_reception"
    if peer == "server":
        if not any(r.get("row_kind") == "rpc_emit" for r in tslice["srv_rows"]):
            # Sin `rpc_emit` crudo no hay emision del servidor que contrastar: la recepcion del
            # cliente se compara con el corte del cliente (rama de arriba, proyectada a `h_ms`),
            # nunca con el vencimiento del servidor en el tick del cliente. Falta evidencia.
            return "missing", "missing_rpc_emit_evidence_in_cut_window"
        for r in tslice["arm_rows"]:
            if r.get("row_kind") in ("go_sent", "dispatch") and expire_hi < float(r.get("srv_tick_ms", 0.0)) < reconn:
                return "fail", "server_emitted_go_or_dispatch_with_expired_lease"
        for r in gen_rows_srv:
            if r.get("row_kind") == "rpc_emit" and int(r.get("v2", 0)) == 1:
                # La contradiccion se decide tambien con el `lease_age` crudo (`v1`) de la
                # emision: si declara un lease vencido, es FALLA; si el tick cae dentro de
                # la incertidumbre (vencimiento + un frame de transito), INCONCLUSO.
                if float(r.get("v1", 0.0)) > float(lease_ms):
                    return "fail", "server_emitted_rpc_with_expired_lease"
                if expire_hi < float(r.get("srv_tick_ms", 0.0)) < reconn:
                    # El 200 se correlaciona con su `OnSuccess` en el mismo
                    # peer (DSBX_QA_Probe.c:979): la edad cruda implica el
                    # instante del callback (`emision - lease_age`), que solo
                    # se acredita a ese 200 si cae dentro de los dos primeros
                    # intervalos de frames consecutivos tras el envio + held_ms.
                    # Sin frames consecutivos que acrediten un frame largo, o
                    # con un callback mas tardio, una emision tras `expire_hi`
                    # es FALLA (`server_emitted_rpc_with_expired_lease`).
                    _emit_e = float(r.get("srv_tick_ms", 0.0))
                    _cb_e = _emit_e - float(r.get("v1", 0.0))
                    _win_base = _last_ok + _held
                    _consec = [
                        (fa, ta, fb, tb)
                        for (fa, ta), (fb, tb) in zip(_fr, _fr[1:])
                        if fb - fa == 1 and tb > ta
                    ]
                    _plausible = []
                    for _idx_c, _pair_c in enumerate(_consec):
                        _fa, _ta, _fb, _tb = _pair_c
                        if _tb > _win_base and _ta <= _win_base + _deliv + _transit:
                            _plausible.append(_pair_c)
                            if _idx_c + 1 < len(_consec) and _consec[_idx_c + 1][0] == _fb:
                                _plausible.append(_consec[_idx_c + 1])
                            break
                    _cb_match = next(
                        (p for p in _plausible if p[1] - 1e-6 <= _cb_e <= p[3] + 1e-6),
                        None,
                    )
                    if _cb_match is None or _cb_e + 1e-6 < _last_ok:
                        return "fail", "server_emitted_rpc_with_expired_lease"
                    if _emit_e > _cb_e + float(lease_ms) + 1e-6:
                        return "fail", "server_emitted_rpc_with_expired_lease"
        cleanups = [r for r in gen_rows_srv if r.get("row_kind") == "cleanup_done" and r.get("subject_id") == tslice["take_id"]]
        if len(cleanups) != 1:
            return "fail", "server_safety_cleanup_not_run_exactly_once"
        if not any(
            r.get("row_kind") in ("act_sample", "director_sample") and expire < float(r.get("srv_tick_ms", 0.0)) < reconn
            for r in gen_rows_srv
        ):
            return "missing", "server_observer_did_not_continue_during_cut"
    else:
        for r in tslice["cli_rows"]:
            rtick = float(r.get("cli_tick_ms", 0.0))
            if r.get("row_kind") == "rpc_stop_sent" and expire_hi < rtick < reconn:
                return "fail", "client_emitted_stop_rpc_with_expired_lease"
            if r.get("row_kind") == "frame_sample" and (expire_hi + 50.0) < rtick < reconn and int(r.get("sandbox_cam_active_b", 0)) == 1:
                return "fail", "client_kept_sandbox_cam_active_with_expired_lease"
        exits = [r for r in tslice["cli_rows"] if r.get("row_kind") == "cli_safety_exit"]
        if len(exits) != 1:
            return "fail", "client_safety_exit_not_run_exactly_once"
        if not any(
            r.get("row_kind") == "frame_sample" and expire < float(r.get("cli_tick_ms", 0.0)) < reconn
            for r in tslice["cli_rows"]
        ):
            return "missing", "client_observer_did_not_continue_during_cut"
    return "pass", None


def _status_ops(ops, verb, t_min=None, **fields):
    out = []
    for op in ops:
        if op["verb"] != verb or op["args_s"].get("op") != "status" or op["status"] != "ok":
            continue
        if t_min is not None and (op.get("t_result") is None or float(op["t_result"]) < t_min):
            continue
        if all(op["read_s"].get(k) == v for k, v in fields.items()):
            out.append(op)
    return sorted(out, key=lambda o: o["res_idx"])


def _tom07_ui_negatives(bundle, ops):
    cam_prep_ops = [op for op in ops if op["verb"] == "take_cam_prep" and op["status"] == "ok"]
    blocker_ops = [op for op in cam_prep_ops if op["args_s"].get("op") == "set_ui_blocker"]
    ignored_details = {r.get("detail") for r in bundle["cli_watch_rows"] if r.get("row_kind") == "key_edge"}
    for req_ign in ("ignored_no_take", "ignored_menu", "ignored_chat"):
        if req_ign not in ignored_details:
            return "missing", f"s3b_missing_{req_ign}"
    for r in bundle["cli_watch_rows"]:
        if r.get("row_kind") == "key_edge" and str(r.get("detail", "")).startswith("ignored_") and int(r.get("aux_n", 0)) != 0:
            return "fail", "s3b_ignored_key_counted_as_activation"
    no_take = _case_keys(bundle, ("S3b",)).get("no_take_keys")
    if no_take is not None:
        ts_nt = _get_take_slice(no_take, bundle, ops)
        if any(r.get("row_kind") == "key_edge" and r.get("detail") == "press_accepted" for r in ts_nt["cli_rows"]):
            return "fail", "s3b_key_accepted_without_active_take"
        if any(r.get("row_kind") == "rpc_stop_sent" for r in ts_nt["cli_rows"]):
            return "fail", "s3b_key_without_take_sent_stop_rpc"
    if not any(op["args_s"].get("ui_blocker") == "menu" and int(op["read_n"].get("menu_open_b", 0)) == 1 for op in blocker_ops):
        return "fail", "s3b_menu_blocker_not_observed_open"
    if not any(op["args_s"].get("ui_blocker") == "chat" and int(op["read_n"].get("chat_open_b", 0)) == 1 for op in blocker_ops):
        return "fail", "s3b_chat_blocker_not_observed_open"
    # Cada pulsacion se correlaciona con el bloqueador abierto en ese momento (la ultima orden
    # `set_ui_blocker` entregada antes de la tecla, en `h_ms`), no con cualquier orden de la
    # corrida, y con una toma realmente activa (armada y rodando, no un bit de frame).
    _nk_key = _case_keys(bundle, ("S3b",)).get("no_take_keys")
    if _nk_key is not None:
        _ts_nk = _get_take_slice(_nk_key, bundle, ops)
        _active = _ts_nk["arm_job"] is not None and any(r.get("row_kind") == "go_sent" for r in _ts_nk["arm_rows"])
        if not _active:
            return "fail", "s3b_ui_negative_without_active_take"
        _nk_cal = _fallback_peer_cal(bundle, "client",
                                     min([float(r.get("cli_tick_ms", 0.0)) for r in _ts_nk["cli_rows"]] or [0.0]),
                                     max([float(r.get("cli_tick_ms", 0.0)) for r in _ts_nk["cli_rows"]] or [0.0]))
        if _nk_cal is None:
            return "missing", "s3b_ui_negative_without_clock_calibration"
        for _det, _want in (("ignored_menu", "menu"), ("ignored_chat", "chat")):
            _edges_nk = [r for r in _ts_nk["cli_rows"] if r.get("row_kind") == "key_edge" and r.get("detail") == _det]
            if not _edges_nk:
                return "missing", f"s3b_missing_{_det}"
            _et_nk = float(_edges_nk[0].get("cli_tick_ms", 0.0))
            _eh_nk = _project_interval(_et_nk, _et_nk, _nk_cal)[1] if _nk_cal is not None else _et_nk
            _before_ops = sorted([op for op in blocker_ops if op.get("t_result") is not None and float(op["t_result"]) <= _eh_nk],
                                 key=lambda o: float(o["t_result"]))
            if not _before_ops or _before_ops[-1]["args_s"].get("ui_blocker") != _want:
                return "fail", f"s3b_ui_negative_blocker_not_open_at_key_{_want}"
    # C13: menu/chat se acreditan con snapshots crudos antes/despues y una toma activa, no con la etiqueta.
    _nk_rows = [r for r in bundle["cli_watch_rows"] if r.get("_watch_take_id", "").endswith("nokeys")]
    _nk_frames = sorted([r for r in _nk_rows if r.get("row_kind") == "frame_sample"], key=lambda r: int(r.get("cli_frame", 0)))
    for _det in ("ignored_menu", "ignored_chat"):
        _edges = [r for r in _nk_rows if r.get("row_kind") == "key_edge" and r.get("detail") == _det]
        if not _edges:
            return "missing", f"s3b_missing_{_det}"
        _et = float(_edges[0].get("cli_tick_ms", 0.0))
        _before = [r for r in _nk_frames if float(r.get("cli_tick_ms", 0.0)) < _et]
        _after = [r for r in _nk_frames if float(r.get("cli_tick_ms", 0.0)) > _et]
        if not _before or not _after:
            return "missing", "s3b_ui_negative_without_raw_snapshots"
        if int(_before[-1].get("sandbox_cam_active_b", 0)) != 1 or int(_after[0].get("sandbox_cam_active_b", 0)) != 1:
            return "fail", "s3b_ui_negative_without_active_take"
        if _frame_bits(_before[-1]) != _frame_bits(_after[0]) or _frame_bits(_after[0])[2]:
            return "fail", "s3b_ui_negative_raw_snapshots_differ"
        # Ventana de la tecla (brief:36, :179: «0 efectos y nada que restaurar»): desde la
        # tecla hasta el terminal de la toma o el siguiente estimulo, y como minimo hasta
        # un intervalo mediano tras el cierre observado de su bloqueador. No es una ventana
        # fija tras la tecla: los frames posteriores al terminal no son efecto de la tecla
        # (soltar la camara al terminar es lo debido), salvo que abran el pendiente; y un
        # efecto que el cliente ejecuta al cerrar el bloqueador, ya dentro de la toma,
        # si cuenta. Si la toma termina antes de cubrir el plazo del cierre, `missing`.
        _term_cli = None
        _cal_ui = _nk_cal if _nk_key is not None else None
        if _nk_key is not None:
            _ts_term = _get_take_slice(_nk_key, bundle, ops)
            _tst_nk, _trow_nk = _take_terminal(_ts_term, bundle)
            if _tst_nk == "ok" and _ts_term["srv_rows"]:
                _st_nk = [float(r.get("srv_tick_ms", 0.0)) for r in _ts_term["srv_rows"]]
                _scal_nk = _fallback_peer_cal(bundle, "server", min(_st_nk), max(_st_nk))
                if _scal_nk is not None and _cal_ui is not None:
                    _term_h = _project_interval(float(_trow_nk.get("v2", 0.0)), float(_trow_nk.get("v2", 0.0)), _scal_nk)[0]
                    _term_cli = _term_h - _cal_ui["theta_hi"]
        _fticks_nk = [float(r.get("cli_tick_ms", 0.0)) for r in _nk_frames]
        _med_nk = _median_gap(_fticks_nk) or 88.0
        _key_h = _project_interval(_et, _et, _cal_ui)[1] if _cal_ui is not None else _et
        _close_h = None
        for _bop in sorted(blocker_ops, key=lambda o: float(o.get("t_result") or 0.0)):
            if float(_bop.get("t_result") or 0.0) > _key_h and _bop["args_s"].get("ui_blocker") != _want:
                _close_h = float(_bop["t_result"])
                break
        _close_cli = (_close_h - _cal_ui["theta_lo"]) if (_close_h is not None and _cal_ui is not None) else None
        _end_needed = _close_cli + _med_nk if _close_cli is not None else None
        if _term_cli is not None and _end_needed is not None and _term_cli < _end_needed \
                and not any(float(r.get("cli_tick_ms", 0.0)) > _term_cli for r in _nk_frames):
            return "missing", "s3b_ui_negative_take_ended_before_blocker_close_window"
        _win_end = _term_cli if _term_cli is not None else (_end_needed if _end_needed is not None else _et + _med_nk)
        if _close_cli is not None:
            _win_end = max(_win_end, min(_close_cli + _med_nk, _term_cli) if _term_cli is not None and _term_cli > _close_cli else _win_end) \
                if _term_cli is None else _win_end
        # Con terminal, el efecto al cerrar el bloqueador solo cuenta si el cierre (y su
        # plazo) cae antes del terminal; sin terminal, la ventana llega al cierre + plazo.
        if _term_cli is None and _close_cli is not None:
            _win_end = _close_cli + _med_nk
        elif _term_cli is not None and _close_cli is not None and _close_cli < _term_cli:
            _win_end = _term_cli
        _win = [r for r in _nk_frames if _et <= float(r.get("cli_tick_ms", 0.0)) <= _win_end]
        for _r in _win:
            if int(_r.get("sandbox_cam_active_b", 0)) != 1 or int(_r.get("hud_hidden_b", 0)) != 1 \
                    or int(_r.get("quickbar_hide_flag_b", 0)) != 1 or int(_r.get("quickbar_widget_visible_b", 1)) != 0 \
                    or _frame_bits(_r) != _frame_bits(_before[-1]):
                return "fail", "s3b_ui_negative_effect_after_key_in_raw_frames"
        # Frames tras el terminal: no son efecto por soltar la camara, pero abrir el
        # pendiente de la tecla tras el terminal si es un efecto atribuible a ella.
        if _term_cli is not None:
            for _r in _nk_frames:
                if float(r.get("cli_tick_ms", 0.0)) > _term_cli and _et <= float(r.get("cli_tick_ms", 0.0)) \
                        and _frame_bits(_r)[2] and not _frame_bits(_before[-1])[2]:
                    return "fail", "s3b_ui_negative_effect_after_key_in_raw_frames"
        # Cobertura de la ventana por los frames del watch (brief:140, cada frame).
        _win_ticks = [float(r.get("cli_tick_ms", 0.0)) for r in _nk_frames
                      if _et - _med_nk <= float(r.get("cli_tick_ms", 0.0)) <= _win_end]
        if _coverage_insufficient(_win_ticks, _et, _win_end):
            return "missing", "s3b_ui_negative_window_not_covered_by_raw_frames"
    if any(r.get("row_kind") == "cli_safety_exit" for r in _nk_rows):
        return "fail", "s3b_ui_negative_triggered_safety_exit"
    none_blockers = [op for op in blocker_ops if op["args_s"].get("ui_blocker") == "none"]
    if not none_blockers or any(
        int(op["read_n"].get("menu_open_b", 1)) != 0 or int(op["read_n"].get("chat_open_b", 1)) != 0 for op in none_blockers
    ):
        return "fail", "s3b_menu_or_chat_not_closed_with_close_menu"
    return None


S3B_CASES = ("old_take_same_epoch", "other_epoch", "other_director_c1", "other_director_c2")


def _tom07_rejection_case(bundle, ops, rej, case_id, prior_key):
    """Un caso de S3b con SU guardiana (T10): rechazo por RPC crudo, instantanea, cache y reconciliacion (T3-T6, BLOQ 3)."""
    run_meta = bundle["run_meta"]
    eps_look_deg = float(run_meta.get("eps_look_deg", 0.5))
    calib_sign = 1.0 if float(run_meta.get("calib_sign", 1.0)) >= 0.0 else -1.0
    gkey = rej.get("_key")
    if gkey is None or gkey not in bundle["take_metas"]:
        return "missing", f"s3b_{case_id}_rejection_without_guardian_take"
    ts = _get_take_slice(gkey, bundle, ops)
    gen, gtid = gkey
    pref = f"s3b_{case_id}"

    t_state, term = _take_terminal(ts, bundle)
    if t_state == "duplicate":
        return "fail", f"{pref}_duplicate_guardian_terminal"
    if t_state != "ok":
        return "missing", f"{pref}_guardian_without_terminal"
    if term.get("state_or_origin") != "parada:web":
        return "fail", f"{pref}_guardian_not_closed_by_web"
    if int(term.get("v6", 0)) != 1 or int(term.get("v7", 0)) != 1:
        return "fail", f"{pref}_guardian_effects_not_single"

    srv_cal, cli_cal, cal_err = _calibrate_take(bundle, ts, "S3b", int(ts["meta"].get("rep", 0)))
    if cal_err is not None:
        return "missing", f"{pref}_{cal_err}"

    # Cuenta y vigilancia POR PAR en toda la corrida (arbitraje #33/T4): el par sale solo de los campos
    # que el brief da al RPC y al acuse (`take_id` en subject/detail y epoch en v1/ack_req_epoch_n).
    srv_state_rows = [r for r in ts["srv_rows"] if r.get("row_kind") == "key_rpc"]
    pair_tid = prior_key[1] if case_id == "old_take_same_epoch" else gtid
    slice_pair_rows = [r for r in srv_state_rows if r.get("subject_id") == pair_tid]
    _all_pair_rows = [r for r in bundle["srv_obs_rows"]
                      if r["_gen"] == gen and r.get("row_kind") == "key_rpc" and r.get("subject_id") == pair_tid]
    # El par es (epoch, take_id): el epoch del caso es el de su primer key_rpc en la guardiana; los
    # `rpc_stop_sent` (sin epoch en su fila) se atribuyen por el `retry_seq` que el servidor registro.
    _case_epoch = int(slice_pair_rows[0].get("v1", 0)) if slice_pair_rows else (
        int(_all_pair_rows[0].get("v1", 0)) if _all_pair_rows else 0)
    pair_rows = [r for r in _all_pair_rows if int(r.get("v1", 0)) == _case_epoch]
    _seq_epochs = {}
    for _kr in _all_pair_rows:
        _seq_epochs.setdefault(int(_kr.get("v2", -1)), set()).add(int(_kr.get("v1", 0)))
    # Atribucion del par sin `detail` (brief:140; T4 brief:353; T14 brief:439): por
    # `retry_seq` contra los `key_rpc` crudos del par, y por el contexto del watch (la
    # guardiana del caso o el propio par). Un `retry_seq` que tambien nombre a otro par
    # del mismo epoch fuera de ese contexto es ambiguo: no se atribuye a este par.
    _pair_seqs = {int(r.get("v2", -1)) for r in _all_pair_rows}
    _other_seqs = {int(r.get("v2", -1)) for r in bundle["srv_obs_rows"]
                   if r["_gen"] == gen and r.get("row_kind") == "key_rpc" and r.get("subject_id") != pair_tid}

    _known_tids = {k[1] for k in bundle["take_metas"]}

    def _is_pair_sent(r):
        # `detail` nunca es necesario (el brief no lo define para esta fila): si nombra a
        # otro par conocido, la fila es de ese par; si trae este par, es atribucion
        # suficiente; en cualquier otro caso (vacio o no definido), mandan el
        # `retry_seq` contra el `key_rpc` del par y el contexto del watch.
        if r.get("detail") in _known_tids:
            return r.get("detail") == pair_tid
        seq_r = int(r.get("aux_n", -1))
        if seq_r not in _pair_seqs:
            return False
        if r.get("_watch_take_id") in (pair_tid, gtid):
            return True
        return seq_r not in _other_seqs

    sent = [r for r in ts["cli_rows"] if r.get("row_kind") == "rpc_stop_sent" and _is_pair_sent(r)]
    sent_all = sorted([r for r in bundle["cli_watch_rows"]
                       if r["_gen"] == gen and r.get("row_kind") == "rpc_stop_sent" and _is_pair_sent(r)
                       and _case_epoch in _seq_epochs.get(int(r.get("aux_n", -1)), {_case_epoch})],
                      key=lambda r: float(r.get("cli_tick_ms", 0.0)))
    if not pair_rows or not sent_all:
        return "fail", f"{pref}_missing_raw_rpc_records"
    sent_seqs = {int(r.get("aux_n", 0)) for r in sent_all}
    if any(int(r.get("v2", -1)) not in sent_seqs for r in pair_rows):
        return "fail", f"{pref}_server_rpc_not_matching_client_retry_seq"
    # Los key_rpc de un par ajeno se atribuyen a su par: se exigen 0 efectos (ningun aceptado).
    for _orow in [r for r in srv_state_rows if r.get("subject_id") != pair_tid]:
        if _orow.get("state_or_origin") == "accepted":
            return "fail", f"{pref}_unexpected_key_rpc_for_other_pair"

    state_recvs = sorted(
        [r for r in ts["cli_rows"] if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_take_id") == gtid],
        key=lambda r: int(r.get("cli_frame", 0)),
    )
    if not state_recvs:
        return "fail", f"{pref}_no_take_state_recv"
    epoch = int(state_recvs[0].get("ack_cur_epoch_n", 0))
    if epoch <= 0 or any(int(r.get("ack_cur_epoch_n", 0)) != epoch for r in state_recvs):
        return "fail", f"{pref}_inconsistent_take_state_epoch"
    state_seqs = [int(r.get("aux_n", 0)) for r in state_recvs]
    if any(s <= 0 for s in state_seqs) or state_seqs != sorted(state_seqs):
        return "fail", f"{pref}_state_seq_not_positive_and_monotonic_in_epoch"

    acks = [r for r in ts["cli_rows"] if r.get("row_kind") == "ack_recv" and r.get("ack_req_take_id") == pair_tid]
    if case_id == "old_take_same_epoch":
        if any(r.get("state_or_origin") != "repeat_terminal" for r in pair_rows):
            return "fail", f"{pref}_server_did_not_answer_repeat_terminal"
        prior_ts = _get_take_slice(prior_key, bundle, ops)
        p_state, p_term = _take_terminal(prior_ts, bundle)
        if p_state != "ok":
            return "fail", f"{pref}_prior_take_not_terminal"
        p_st, _, p_or = str(p_term.get("state_or_origin", "")).partition(":")
        if not acks:
            return "fail", f"{pref}_missing_repeat_terminal_ack"
        ack = acks[0]
        if (
            int(ack.get("ack_req_epoch_n", 0)) != epoch
            or int(ack.get("ack_cur_epoch_n", 0)) != epoch
            or ack.get("ack_resp_class") != "repeat_terminal"
            or ack.get("ack_req_state") != p_st
            or ack.get("ack_req_origin") != p_or
            or ack.get("ack_cur_take_id") != gtid
            or ack.get("ack_cur_state") != "rodando"
            or int(ack.get("aux_n", 0)) != int(state_recvs[0].get("aux_n", -1))
        ):
            return "fail", f"{pref}_ack_pair_or_snapshot_mismatch"
    else:
        req_epochs = {int(r.get("v1", 0)) for r in pair_rows}
        if len(req_epochs) != 1:
            return "fail", f"{pref}_pair_epoch_not_single"
        req_epoch = next(iter(req_epochs))
        _acks_all = [r for r in bundle["cli_watch_rows"]
                     if r["_gen"] == gen and r.get("row_kind") == "ack_recv"
                     and r.get("ack_req_take_id") == pair_tid and int(r.get("ack_req_epoch_n", 0)) == req_epoch]
        # El acuse `repeat_terminal` del par, posterior al terminal de su guardiana (al restaurar
        # `dir_main`), es la primera causa de cierre de #33 (brief:357, :434): cierra el pendiente
        # en ese instante y no es un acuse indebido. Su fila de servidor tiene que existir y ser
        # tambien posterior al terminal; cualquier otro acuse del par si es violacion.
        _term_tick = float(term.get("v2", 0.0))
        _ack_closure = None
        for _ack in sorted(_acks_all, key=lambda r: float(r.get("cli_tick_ms", 0.0))):
            _srv_ack = [r for r in pair_rows if r.get("state_or_origin") == "repeat_terminal"
                        and int(r.get("v2", -1)) == int(_ack.get("aux_n", -2)) or
                        (r.get("state_or_origin") == "repeat_terminal" and float(r.get("srv_tick_ms", 0.0)) > _term_tick)]
            if _ack.get("ack_resp_class") == "repeat_terminal" and _srv_ack:
                _ack_closure = float(_ack.get("cli_tick_ms", 0.0))
                break
            return "fail", f"{pref}_rejected_pair_received_an_ack"
        if any(r.get("state_or_origin") not in ("rejected", "repeat_terminal") for r in pair_rows):
            return "fail", f"{pref}_server_accepted_or_answered_a_rejected_pair"
        if case_id == "other_epoch" and epoch in req_epochs:
            return "fail", f"{pref}_pair_epoch_equals_current_epoch"
        if case_id != "other_epoch" and req_epochs != {epoch}:
            return "fail", f"{pref}_pair_epoch_differs_from_current_epoch"

    if case_id != "old_take_same_epoch":
        req_epoch = next(iter({int(r.get("v1", 0)) for r in pair_rows}))
        _sent_sorted = sent_all
        # Causas de cierre del pendiente de este par (#33): su acuse (ya exigido: no hay), el vencimiento
        # de la ventana de S-puente (sin corte que la venza en esta ventana) o ver un epoch mas nuevo
        # que el del par. Un TAKE_STATE del mismo epoch nunca lo cierra (T4); si trae uno mas nuevo,
        # lo que cierra es la causa de #33, no el TAKE_STATE.
        _first_sent_t = float(_sent_sorted[0].get("cli_tick_ms", 0.0)) if _sent_sorted else 0.0
        _newer = sorted(float(r.get("cli_tick_ms", 0.0)) for r in bundle["cli_watch_rows"]
                        if r["_gen"] == gen and r.get("row_kind") == "take_state_recv"
                        and int(r.get("ack_cur_epoch_n", 0)) > req_epoch
                        and float(r.get("cli_tick_ms", 0.0)) >= _first_sent_t)
        # Causas de cierre del par (brief:432-439, :452): su acuse o ver un epoch mas nuevo. Lo
        # decide el reloj del emisor: un envio anterior a ver la causa iba en vuelo y no viola;
        # uno posterior al cierre si (sin tolerancia inventada).
        _closures = [t for t in (_newer[0] if _newer else None, _ack_closure) if t is not None]
        _closure_t = min(_closures) if _closures else None
        _live = [r for r in _sent_sorted if _closure_t is None or float(r.get("cli_tick_ms", 0.0)) <= _closure_t]
        if _closure_t is not None and len(_live) != len(_sent_sorted):
            return "fail", f"{pref}_rejected_pair_retries_after_new_epoch"
        # La cadencia se exige dentro de cada segmento observado; entre guardianas hay huecos sin
        # observador y un salto grande no es un reintento perdido, es evidencia que no existe.
        _segs = [[_live[0]]] if _live else []
        for _sr in _live[1:]:
            if float(_sr.get("cli_tick_ms", 0.0)) - float(_segs[-1][-1].get("cli_tick_ms", 0.0)) > 1000.0:
                _segs.append([_sr])
            else:
                _segs[-1].append(_sr)
        _bad_gap = any(not (150.0 <= float(b.get("cli_tick_ms", 0.0)) - float(a.get("cli_tick_ms", 0.0)) <= 350.0)
                       for _seg in _segs for a, b in zip(_seg, _seg[1:]))
        if (not _live) or (_closure_t is None and not any(len(_seg) >= 3 for _seg in _segs)) or _bad_gap:
            return "fail", f"{pref}_rejected_pair_retries_not_every_250ms"
        _edges = [r for r in ts["cli_rows"] if r.get("row_kind") == "key_edge" and r.get("detail") == "press_accepted"]
        if not _edges:
            return "missing", f"{pref}_rejected_pair_missing_key_edge"
        _frames_r = sorted([r for r in ts["cli_rows"] if r.get("row_kind") == "frame_sample"],
                           key=lambda r: float(r.get("cli_tick_ms", 0.0)))
        _press_t = float(_edges[0].get("cli_tick_ms", 0.0))
        _pend_end = _closure_t if _closure_t is not None else (
            max(float(r.get("cli_tick_ms", 0.0)) for r in _frames_r) if _frames_r else _press_t)
        _frames_win = [r for r in _frames_r if _press_t <= float(r.get("cli_tick_ms", 0.0)) <= _pend_end]
        # Pendientes solapados (T14, brief:439): el bit `pending_stop_b` es unico para todos los
        # pares. Si otro par tiene su pendiente vivo en esta ventana y el bit ya estaba a 1 antes
        # de la pulsacion de este caso (sin transicion de apertura que lo atribuya a este par),
        # los campos no separan los pendientes: `missing`, nunca `pass` ni `fail`.
        _other_live = any(
            r.get("row_kind") == "rpc_stop_sent" and r.get("detail") in _known_tids and r.get("detail") != pair_tid
            and _press_t <= float(r.get("cli_tick_ms", 0.0)) <= _pend_end
            for r in bundle["cli_watch_rows"] if r["_gen"] == gen) or any(
            r.get("row_kind") == "rpc_stop_sent" and r.get("detail") not in _known_tids
            and int(r.get("aux_n", -1)) in _other_seqs and int(r.get("aux_n", -1)) not in _pair_seqs
            and _press_t <= float(r.get("cli_tick_ms", 0.0)) <= _pend_end
            for r in bundle["cli_watch_rows"] if r["_gen"] == gen)
        _pre_frames = [r for r in _frames_r if float(r.get("cli_tick_ms", 0.0)) < _press_t]
        if _other_live and _pre_frames and _frame_bits(_pre_frames[-1])[2] \
                and not any(not _frame_bits(r)[2] for r in _frames_win[:1]):
            return "missing", f"{pref}_rejected_pair_pending_of_other_pair_not_separable"
        if not any(_frame_bits(r)[2] for r in _frames_win):
            return "fail", f"{pref}_rejected_pair_pending_not_open"
        if any(not _frame_bits(r)[2] for r in _frames_win):
            return "fail", f"{pref}_rejected_pair_pending_closed_without_ack_or_window"
        if _closure_t is None and _frames_r and _live:
            _last_frame_t = max(float(r.get("cli_tick_ms", 0.0)) for r in _frames_r)
            if _last_frame_t - float(_live[-1].get("cli_tick_ms", 0.0)) > 350.0 and not any(
                    float(r.get("cli_tick_ms", 0.0)) > _last_frame_t for r in _sent_sorted):
                return "fail", f"{pref}_rejected_pair_retries_not_sustained_until_window_or_ack"
    # Marca cruda del rechazo en el servidor, proyectada a h_ms por intervalos (T5).
    rej_tick = min(float(r.get("srv_tick_ms", 0.0)) for r in pair_rows)
    rej_lo_h, _rej_hi_h = _project_interval(rej_tick, rej_tick, srv_cal)

    st_srv = [
        op for op in _status_ops(ops, "take_scene_prep", t_min=rej_lo_h, active_take_id=gtid)
        if op["gen"] == gen
    ]
    if not st_srv:
        return "missing", f"{pref}_no_server_snapshot_after_rejection"
    snap = st_srv[0]
    if int(snap["read_n"].get("transitions_n", 0)) != 0 or snap["read_s"].get("take_state") != "rodando":
        return "fail", f"{pref}_guardian_not_intact_in_server_snapshot"
    if case_id != "old_take_same_epoch":
        # El contador del `status` es el de cuando se lee (brief:353; T10 :385-388; T2 :344):
        # filas `key_rpc` del par recibidas antes de la lectura, con el `recv_ms` del `status`
        # en el reloj del servidor. Los reintentos posteriores no cuentan.
        _read_tick = float(snap.get("recv_ms", 0.0) or 0.0)
        rejected_rows = sum(1 for r in pair_rows if r.get("state_or_origin") == "rejected"
                            and float(r.get("srv_tick_ms", 0.0)) <= _read_tick)
        if int(snap["read_n"].get("srv_key_rpc_rejected_n", 0)) != rejected_rows:
            return "fail", f"{pref}_server_rejected_counter_differs_from_raw_record_count"
    if case_id in ("other_director_c1", "other_director_c2"):
        want_payload = "dir_main" if case_id == "other_director_c1" else "dir_other"
        rs = snap["read_s"]
        if (
            rs.get("reg_engine_uid") != "qa-uid-dir-other"
            or not rs.get("sender_engine_uid")
            or rs.get("sender_engine_uid") == "qa-uid-dir-other"
            or rs.get("payload_sender_id") != want_payload
        ):
            return "fail", f"{pref}_engine_uid_or_payload_precondition_invalid"
        _read_tick2 = float(snap.get("recv_ms", 0.0) or 0.0)
        rejected_rows = sum(1 for r in pair_rows if r.get("state_or_origin") == "rejected"
                            and float(r.get("srv_tick_ms", 0.0)) <= _read_tick2)
        if int(snap["read_n"].get("srv_key_rpc_rejected_n", 0)) != rejected_rows:
            return "fail", f"{pref}_server_rejected_counter_differs_from_raw_record_count"

    # Reconciliacion de la cache del cliente con la instantanea del servidor: 5 campos y plazo <= 1000 ms (T5).
    want = (
        int(snap["read_n"].get("srv_epoch", 0)),
        snap["read_s"].get("active_take_id"),
        snap["read_s"].get("take_state"),
        snap["read_s"].get("take_origin"),
        snap["read_s"].get("director_id"),
    )
    reconciled = None
    for sr in state_recvs:
        app_lo_h, app_hi_h = _project_interval(float(sr["cli_tick_ms"]), float(sr["cli_tick_ms"]), cli_cal)
        if app_hi_h < rej_lo_h:
            continue
        got = (
            int(sr.get("ack_cur_epoch_n", 0)),
            sr.get("ack_cur_take_id"),
            sr.get("ack_cur_state"),
            sr.get("ack_cur_origin"),
            sr.get("detail"),
        )
        if got == want:
            reconciled = (sr, app_hi_h - rej_lo_h)
            break
    if reconciled is None:
        return "fail", f"{pref}_t5_cache_not_reconciled_with_server_snapshot"
    if reconciled[1] > 1000.0:
        return "fail", f"{pref}_t5_reconcile_after_1000ms"
    sr_row = reconciled[0]
    cache = _status_ops(ops, "take_cam_prep", t_min=rej_lo_h, cli_cached_take_id=gtid)
    if not cache:
        return "missing", f"{pref}_no_client_cache_status"
    c = cache[0]
    got_cache = (
        int(c["read_n"].get("cli_cached_epoch", 0)),
        c["read_s"].get("cli_cached_take_id"),
        c["read_s"].get("cli_cached_state"),
        c["read_s"].get("cli_cached_origin"),
        c["read_s"].get("cli_cached_director_id"),
    )
    if got_cache != want or int(c["read_n"].get("cli_state_seq", -1)) != int(sr_row.get("aux_n", -2)):
        return "fail", f"{pref}_t5_client_cache_status_differs_from_server_snapshot"

    # Control recuperado con respuesta de mirada atribuible al pulso (R4-N6): tras la salida local de camara.
    frames = sorted([r for r in ts["cli_rows"] if r.get("row_kind") == "frame_sample"], key=lambda r: int(r["cli_frame"]))
    first_active = next((i for i, r in enumerate(frames) if int(r.get("sandbox_cam_active_b", 0)) == 1), None)
    exit_frame = None
    if first_active is not None:
        for r in frames[first_active:]:
            if int(r.get("sandbox_cam_active_b", 1)) == 0:
                exit_frame = int(r["cli_frame"])
                break
    if exit_frame is None:
        return "fail", f"{pref}_t4_camera_not_released_locally"
    _ref_rj = _raw_look_reference(ts["cli_rows"])
    if _ref_rj is None:
        return "missing", f"{pref}_missing_raw_look_reference"
    if not _verify_look_response_after_local_exit(ts["cli_rows"], ts["stimuli"], _ref_rj, eps_look_deg, calib_sign, exit_frame,
                                                  cli_cal=cli_cal, bundle=bundle):
        return "fail", f"{pref}_t4_missing_look_response_after_rejection"
    return None


def _key_rpc_rows(bundle, key):
    gen, tid = key
    return [
        r for r in bundle["srv_obs_rows"]
        if r["_gen"] == gen and r.get("row_kind") == "key_rpc" and r.get("subject_id") == tid
    ]


def _sent_rows(ts):
    # Por `retry_seq` y contexto del watch de la toma (brief:140, T4 brief:353), no por
    # `detail`, que el brief no define para `rpc_stop_sent`.
    return sorted(
        [r for r in ts["cli_rows"] if r.get("row_kind") == "rpc_stop_sent"],
        key=lambda r: (int(r.get("aux_n", 0)), int(r.get("cli_frame", 0))),
    )


def _tom07_drop_first_req(bundle, ops, key):
    ts = _get_take_slice(key, bundle, ops)
    if ts["arm_job"] is None:
        return "missing", "drop_first_req_missing_arm_job"
    if ts["arm_job"]["stop_inject"] != "drop_first_req":
        return "fail", "drop_first_req_inject_not_in_raw_arm_order"
    seqs = [int(r.get("aux_n", 0)) for r in _sent_rows(ts)]
    krpc = _key_rpc_rows(bundle, key)
    if 0 not in seqs or 1 not in seqs:
        return "fail", "drop_first_req_not_stopped_by_retry"
    if {int(r.get("v2", -1)) for r in krpc} != {1} or any(r.get("state_or_origin") != "accepted" for r in krpc):
        return "fail", "drop_first_req_first_request_not_dropped_or_retry_not_accepted"
    t_state, term = _take_terminal(ts, bundle)
    if t_state == "duplicate":
        return "fail", "drop_first_req_duplicate_take_terminal"
    if t_state != "ok" or term.get("state_or_origin") != "parada:juego":
        return "fail", "drop_first_req_not_stopped_by_retry"
    if int(term.get("v6", 0)) != 1 or int(term.get("v7", 0)) != 1:
        return "fail", "drop_first_req_multiple_transitions_or_restorations"
    # R4-N9: cota superior < 1000 ms desde SU propio t0, de lecturas crudas calibradas (BLOQ 1), no de resumenes.
    srv_cal, cli_cal, err = _calibrate_take(bundle, ts, "S3c", int(ts["meta"].get("rep", 0)))
    if err is not None:
        return "missing", f"drop_first_req_{err}"
    stims = [s for s in ts["stimuli"] if s.get("stim_type") in ("key_press", "key_hold")]
    if not stims:
        return "missing", "drop_first_req_missing_key_stimulus"
    t0_h = float(stims[0]["h_ms"])
    term_frame = int(term.get("v1", 0))
    term_tick = float(term.get("v2", 0.0))
    prior = [
        float(r["srv_tick_ms"]) for r in (ts["arm_rows"] + ts["srv_rows"])
        if int(r.get("srv_frame", 0)) < term_frame and float(r.get("srv_tick_ms", 0.0)) > 0.0
    ]
    lo_h, hi_h = _project_interval(max(prior) if prior else term_tick, term_tick, srv_cal)
    st_l, why = _latency_verdict("drop_first_req_retry_srv_stop_latency", lo_h - t0_h, hi_h - t0_h)
    if st_l != "pass":
        return st_l, why
    frames = sorted([r for r in ts["cli_rows"] if r.get("row_kind") == "frame_sample"], key=lambda r: int(r["cli_frame"]))
    pos_cam_idx = next((i for i, r in enumerate(frames) if int(r.get("sandbox_cam_active_b", 0)) == 1), None)
    if pos_cam_idx is None:
        return "missing", "drop_first_req_missing_cam_start"
    rec, why_rec = _control_recovery_interval(ts, cli_cal, bundle["run_meta"], t0_h, frames, pos_cam_idx)
    if why_rec is not None:
        return rec, f"drop_first_req_{why_rec}"
    st_l, why = _latency_verdict("drop_first_req_retry_cli_control_recovery", rec[0], rec[1])
    if st_l != "pass":
        return st_l, why
    return None


def _tom07_drop_first_ack(bundle, ops, key):
    ts = _get_take_slice(key, bundle, ops)
    if ts["arm_job"] is None:
        return "missing", "drop_first_ack_missing_arm_job"
    if ts["arm_job"]["stop_inject"] != "drop_first_ack":
        return "fail", "drop_first_ack_inject_not_in_raw_arm_order"
    t_state, term = _take_terminal(ts, bundle)
    if t_state != "ok" or int(term.get("v6", 0)) != 1 or int(term.get("v7", 0)) != 1:
        return "fail", "drop_first_ack_failed_idempotent_retry_ack"
    sent = _sent_rows(ts)
    seqs = [int(r.get("aux_n", 0)) for r in sent]
    krpc = sorted(_key_rpc_rows(bundle, key), key=lambda r: int(r.get("v2", 0)))
    decisions = [(int(r.get("v2", -1)), r.get("state_or_origin")) for r in krpc]
    if 0 not in seqs or 1 not in seqs or decisions[:2] != [(0, "accepted"), (1, "repeat_terminal")]:
        return "fail", "drop_first_ack_failed_idempotent_retry_ack"
    acks = [r for r in ts["cli_rows"] if r.get("row_kind") == "ack_recv" and r.get("ack_req_take_id") == ts["take_id"]]
    if len(acks) != 1:
        return "fail", "drop_first_ack_failed_idempotent_retry_ack"
    ack = acks[0]
    epoch = int(ack.get("ack_req_epoch_n", 0))
    if (
        epoch <= 0
        or int(ack.get("ack_cur_epoch_n", 0)) != epoch
        or ack.get("ack_resp_class") != "repeat_terminal"
        or ack.get("ack_req_state") != "parada"
        or ack.get("ack_req_origin") != "juego"
        or ack.get("ack_cur_take_id") != ts["take_id"]
        or ack.get("ack_cur_state") != "parada"
        or ack.get("ack_cur_origin") != "juego"
        or float(ack.get("cli_tick_ms", 0.0)) < float(sent[-1].get("cli_tick_ms", 0.0))
    ):
        return "fail", "drop_first_ack_failed_idempotent_retry_ack"
    # El NOTIFY no cerro el pendiente: bit `pending_stop_b` de los frames crudos hasta el acuse del reintento, y ya no despues.
    frames = [r for r in ts["cli_rows"] if r.get("row_kind") == "frame_sample"]
    ack_tick = float(ack.get("cli_tick_ms", 0.0))
    if not any(_frame_bits(r)[2] for r in frames if float(r["cli_tick_ms"]) < ack_tick):
        return "fail", "drop_first_ack_pending_not_open_before_retry_ack"
    if any(_frame_bits(r)[2] for r in frames if float(r["cli_tick_ms"]) > ack_tick):
        return "fail", "drop_first_ack_pending_not_closed_by_retry_ack"
    return None


def _tom07_late_ack_and_cache(bundle, ops, ack2_key, new_key):
    ts_new = _get_take_slice(new_key, bundle, ops)
    ts_ack2 = _get_take_slice(ack2_key, bundle, ops)
    if ts_ack2["arm_job"] is None or ts_ack2["arm_job"]["stop_inject"] != "hold_all_ack":
        return "fail", "ack2_not_armed_with_hold_all_ack"
    if int(ts_ack2["arm_job"]["args_n"].get("post_stop_watch_ms", -1)) != 0:
        return "fail", "ack2_post_stop_watch_not_0"
    if ts_new["arm_job"] is None:
        return "fail", "new_take_not_armed_without_busy"
    rel = [
        op for op in ops
        if op["verb"] == "take_scene_prep" and op["args_s"].get("op") == "release_held_ack"
        and op["args_s"].get("take_id") == ack2_key[1] and op["status"] == "ok"
    ]
    if not rel:
        return "fail", "missing_release_held_ack_order"
    acks = [r for r in ts_new["cli_rows"] if r.get("row_kind") == "ack_recv" and r.get("ack_req_take_id") == ack2_key[1]]
    if not acks:
        return "fail", "missing_late_ack_of_ack2_while_new_running"
    ack = acks[0]
    state_recvs = sorted(
        [
            r for r in ts_new["cli_rows"]
            if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_take_id") == new_key[1]
            and r.get("ack_cur_state") == "rodando"
        ],
        key=lambda r: int(r.get("cli_frame", 0)),
    )
    if not state_recvs:
        return "fail", "new_take_without_take_state_recv"
    epoch = int(state_recvs[0].get("ack_cur_epoch_n", 0))
    last_seq = int(state_recvs[-1].get("aux_n", 0))
    if (
        epoch <= 0
        or last_seq <= 0
        or int(ack.get("ack_req_epoch_n", 0)) != epoch
        or int(ack.get("ack_cur_epoch_n", 0)) != epoch
        or ack.get("ack_req_state") != "parada"
        or ack.get("ack_req_origin") != "juego"
        or ack.get("ack_resp_class") not in ("first_terminal", "repeat_terminal")
        or ack.get("ack_cur_take_id") != new_key[1]
        or ack.get("ack_cur_state") != "rodando"
        or ack.get("ack_cur_origin") != state_recvs[-1].get("ack_cur_origin")
        or int(ack.get("aux_n", 0)) != last_seq
    ):
        return "fail", "ack2_late_ack_pair_or_current_snapshot_invalid"
    # El pendiente de `ack2` estuvo abierto mientras su acuse estaba retenido (evolucion del bit crudo).
    ack2_frames = [r for r in ts_ack2["cli_rows"] if r.get("row_kind") == "frame_sample"]
    if not any(_frame_bits(r)[2] for r in ack2_frames):
        return "fail", "ack2_pending_stop_not_open_while_ack_held"
    if any(_frame_bits(r)[2] for r in ts_new["cli_rows"] if r.get("row_kind") == "frame_sample"
           and float(r.get("cli_tick_ms", 0.0)) > float(ack.get("cli_tick_ms", 0.0))):
        return "fail", "ack2_pending_stop_still_open_after_late_ack"
    status_after = _status_ops(ops, "take_cam_prep", cli_cached_take_id=new_key[1])
    if not status_after:
        return "fail", "t6_old_ack_overwrote_newer_client_cache"
    st = status_after[-1]
    if (
        st["read_s"].get("cli_cached_state") != "rodando"
        or int(st["read_n"].get("cli_cached_epoch", 0)) != epoch
        or int(st["read_n"].get("cli_state_seq", -1)) != last_seq
    ):
        return "fail", "t6_old_ack_overwrote_newer_client_cache"
    return None


def _tom07_stale_notify(bundle, ops, key_a, key_b):
    ts_b = _get_take_slice(key_b, bundle, ops)
    stale_ops = [
        op for op in ops
        if op["verb"] == "take_cam_prep" and op["args_s"].get("op") == "deliver_stale_msg" and op["status"] == "ok"
    ]
    if not stale_ops or int(stale_ops[-1]["read_n"].get("stale_msg_ignored_n", 0)) < 4:
        return "fail", "stale_notify_not_delivered_or_not_ignored"
    if int(stale_ops[-1]["read_n"].get("sandbox_cam_active_b", 0)) != 1:
        return "fail", "stale_notify_released_active_camera_of_take_b"
    if any(r.get("row_kind") == "cli_safety_exit" for r in ts_b["cli_rows"]):
        return "fail", "stale_notify_triggered_safety_exit_on_take_b"
    _bf = sorted([r for r in ts_b["cli_rows"] if r.get("row_kind") == "frame_sample"], key=lambda r: int(r.get("cli_frame", 0)))
    # En B: todas las frame_sample desde que la toma rueda hasta su terminal (recepcion `parada` en
    # el reloj del cliente), con camara activa, HUD y barra ocultos y sin pendiente; una suelta sin
    # reactivar tambien es efecto del NOTIFY viejo.
    _first_act = next((int(r.get("cli_frame", 0)) for r in _bf if int(r.get("sandbox_cam_active_b", 0)) == 1), None)
    # El terminal de B en el cliente es el suyo: su terminal crudo proyectado, o una recepcion
    # con `ack_cur_take_id == B` y su epoch. Nunca la recepcion `parada` de otro par.
    _b_epoch = int(ts_b["meta"].get("srv_epoch", 0) or 0)
    _stop_recvs = [float(r.get("cli_tick_ms", 0.0)) for r in ts_b["cli_rows"]
                   if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_state") == "parada"
                   and r.get("ack_cur_take_id") == key_b[1]
                   and (not _b_epoch or int(r.get("ack_cur_epoch_n", 0)) == _b_epoch)]
    if _stop_recvs:
        _term_cli = min(_stop_recvs)
    else:
        _tst_b, _trow_b = _take_terminal(ts_b, bundle)
        _srv_cal_b = _fallback_peer_cal(bundle, "server", float(_trow_b.get("v2", 0.0)), float(_trow_b.get("v2", 0.0)), gen=key_b[0]) if _tst_b == "ok" else None
        _cli_cal_b = _fallback_peer_cal(bundle, "client", min([float(r.get("cli_tick_ms", 0.0)) for r in _bf] or [0.0]),
                                        max([float(r.get("cli_tick_ms", 0.0)) for r in _bf] or [0.0])) if _bf else None
        if _srv_cal_b is None or _cli_cal_b is None:
            return "missing", "stale_take_b_terminal_without_identity_anchor"
        _h_lo, _h_hi = _project_interval(float(_trow_b.get("v2", 0.0)), float(_trow_b.get("v2", 0.0)), _srv_cal_b)
        _term_cli = _h_hi - float(_cli_cal_b["theta_lo"])
    for _r in _bf:
        if _first_act is None or int(_r.get("cli_frame", 0)) < _first_act \
                or float(_r.get("cli_tick_ms", 0.0)) > _term_cli:
            continue
        if int(_r.get("sandbox_cam_active_b", 0)) != 1 or int(_r.get("hud_hidden_b", 0)) != 1 \
                or int(_r.get("quickbar_hide_flag_b", 0)) != 1 or int(_r.get("quickbar_widget_visible_b", 1)) != 0 \
                or _frame_bits(_r)[2]:
            return "fail", "stale_notify_released_camera_of_take_b_in_raw_frames"
    state_recvs = sorted(
        [
            r for r in ts_b["cli_rows"]
            if r.get("row_kind") == "take_state_recv" and r.get("ack_cur_take_id") == key_b[1]
            and r.get("ack_cur_state") == "rodando"
        ],
        key=lambda r: int(r.get("cli_frame", 0)),
    )
    if not state_recvs:
        return "fail", "stale_take_b_without_take_state_recv"
    st = _status_ops(ops, "take_cam_prep", t_min=stale_ops[-1].get("t_result"), cli_cached_take_id=key_b[1])
    if not st:
        return "fail", "stale_notify_overwrote_cache_of_take_b"
    s = st[0]
    if (
        s["read_s"].get("cli_cached_state") != "rodando"
        or int(s["read_n"].get("cli_state_seq", -1)) != int(state_recvs[-1].get("aux_n", -2))
        or int(s["read_n"].get("sandbox_cam_active_b", 1)) != 1
    ):
        return "fail", "stale_notify_overwrote_cache_or_state_of_take_b"
    return None


def _tom07_epoch_cases(bundle, ops, k1, k2, label, restarted_by_process, path_duration_ms=4500.0):
    t1 = _get_take_slice(k1, bundle, ops)
    t2 = _get_take_slice(k2, bundle, ops)
    if k1[1] != k2[1] or k1[0] == k2[0]:
        return "missing", f"{label}_same_full_take_id_in_new_epoch_not_observed"
    if t1["arm_job"] is None or t2["arm_job"] is None:
        return "missing", f"{label}_missing_arm_job_in_one_epoch"
    if not _sent_rows(t1):
        return "missing", f"{label}_no_retry_in_flight_in_old_epoch"
    # Cobertura cruda de la toma nueva y de la vieja: sin filas observadas no hay toma que acreditar, solo etiquetas.
    if not t1["srv_rows"] or not t2["srv_rows"] or not t2["cli_rows"]:
        return "missing", f"{label}_take_without_raw_observed_rows"
    if not any(r.get("row_kind") in ("act_sample", "director_sample") for r in t2["srv_rows"]):
        return "missing", f"{label}_new_epoch_take_without_raw_server_coverage"
    if not any(r.get("row_kind") in ("frame_sample", "take_state_recv") for r in t2["cli_rows"]):
        return "missing", f"{label}_new_epoch_take_without_raw_client_coverage"
    t1_state, _t1_row = _take_terminal(t1, bundle)
    if t1_state == "ok" and "hombre_muerto" not in str(_t1_row.get("state_or_origin", "")):
        return "fail", f"{label}_old_epoch_take_terminal_before_restart"
    # T1: un `take_arm` en done exige su terminal (transicion unica del brief :326-334).
    for _tt, _lbl in ((t1, "old"), (t2, "new")):
        if _tt["arm_job"] is not None and _tt["arm_job"].get("state") == "done":
            _stt, _srow = _take_terminal(_tt, bundle)
            if _stt == "missing" and _lbl == "new":
                return "fail", f"{label}_new_epoch_take_arm_done_without_terminal"
    # «Intacta» = ningun efecto atribuible a los reintentos viejos: ni key_rpc aceptado del par nuevo,
    # ni acuse, ni terminal `juego` causado por ellos. No la tocan un terminal por fin de camino ni una
    # parada posterior del runner con su orden cruda.
    t_state, _row = _take_terminal(t2, bundle)
    if t_state == "duplicate":
        return "fail", f"{label}_new_epoch_take_duplicate_terminal"
    if t_state != "missing":
        _so = str(_row.get("state_or_origin", ""))
        if _so.startswith("terminada"):
            # Fin natural (brief:209; fixture `camera_path.duration_ms`): solo tras acreditar
            # su duracion en el tick crudo del terminal frente al despacho y su ejecucion.
            # El `v3` declarado por la sonda solo acompana: si contradice al tick crudo o al
            # `take_dtsum_ms` de su propia fila, es FALLA; nunca decide el.
            _disp_n = [float(r.get("srv_tick_ms", 0.0)) for r in t2["arm_rows"] if r.get("row_kind") == "dispatch"]
            _raw_dur = float(_row.get("v2", 0.0)) - min(_disp_n) if _disp_n else 0.0
            if not _disp_n or _raw_dur < float(path_duration_ms) \
                    or abs(float(_row.get("v3", 0.0)) - _raw_dur) > 50.0 \
                    or not any(r.get("row_kind") in ("act_sample", "director_sample") for r in t2["srv_rows"]):
                return "fail", f"{label}_new_epoch_take_natural_end_not_accredited"
        elif _so.startswith("parada:"):
            # La parada necesita su orden como causa: misma generacion, mismo origen que el
            # terminal y su frame dentro del sobre de la orden, como en S1. Ademas, la entrega
            # del puente (`t_deliver`, no el autoinforme `frame_recv`/`frame_done` de la
            # sonda) tiene que ser anterior al terminal proyectado, como en S1/S1c.
            _origin = _so.split(":", 1)[1]
            _linked_ops = [
                op for op in ops
                if op["verb"] == "take_stop" and op["status"] == "ok" and op["gen"] == k2[0]
                and op["args_s"].get("take_id") == k2[1] and op["args_s"].get("origin") == _origin
                and int(op.get("frame_recv", -1)) <= int(_row.get("v1", -2)) <= int(op.get("frame_done", -1))]
            _linked = bool(_linked_ops)
            if _linked and t2["srv_rows"]:
                _st2 = [float(r.get("srv_tick_ms", 0.0)) for r in t2["srv_rows"]]
                _scal2 = _fallback_peer_cal(bundle, "server", min(_st2), max(_st2), gen=k2[0])
                if _scal2 is not None:
                    _term_h2 = _project_interval(float(_row.get("v2", 0.0)), float(_row.get("v2", 0.0)), _scal2)
                    if any(op.get("t_deliver") is not None and float(op["t_deliver"]) > _term_h2[1]
                           for op in _linked_ops):
                        return "fail", f"{label}_new_epoch_take_stopped_by_old_retry"
                # Contraste sin calibracion entre procesos: el frame del poll que entrega
                # la orden es el contador crudo del servidor en la entrega; si es posterior
                # al frame del terminal, la orden llego despues de la parada.
                if any(int((op.get("poll_rec") or {}).get("frame", -1)) > int(_row.get("v1", -2))
                       for op in _linked_ops if isinstance((op.get("poll_rec") or {}).get("frame"), (int, float))):
                    return "fail", f"{label}_new_epoch_take_stopped_by_old_retry"
                # Proyeccion del terminal con los polls del puente de ese peer y proceso:
                # cada poll 200 trae (`t_ms` del arnes, `tick_s` del peer), que es un par
                # de calibracion crudo cercano al terminal, tambien tras un reinicio de
                # proceso sin pings nuevos. Si la entrega es posterior a esa proyeccion,
                # la orden no causo la parada.
                _polls_s = [(float(p[0]), float(p[1])) for p in bundle["timeline"]["polls"]["server"]
                            if abs(float(p[1]) - float(_row.get("v2", 0.0))) <= 10000.0]
                if _polls_s:
                    _thetas = sorted(t_h - t_tick for t_h, t_tick in _polls_s)
                    _term_hp = float(_row.get("v2", 0.0)) + _thetas[len(_thetas) // 2]
                    if any(op.get("t_deliver") is not None and float(op["t_deliver"]) > _term_hp + 100.0
                           for op in _linked_ops):
                        return "fail", f"{label}_new_epoch_take_stopped_by_old_retry"
            if not _linked:
                return "fail", f"{label}_new_epoch_take_stopped_by_old_retry"
        else:
            return "fail", f"{label}_new_epoch_take_stopped_by_old_retry"
    # Reintentos viejos (brief:432-439, :452): cada `rpc_stop_sent` se atribuye a su par por
    # `retry_seq` y el `key_rpc.v1` del servidor. Hay contaminacion solo si un reintento del par
    # viejo es posterior a la primera recepcion del epoch nuevo en el cliente, o hay un efecto
    # del par nuevo. Si no se puede atribuir, `missing`.
    _new_epoch = None
    _recvs_new = [float(r.get("cli_tick_ms", 0.0)) for r in t2["cli_rows"]
                  if r.get("row_kind") == "take_state_recv" and int(r.get("ack_cur_epoch_n", 0)) > 0]
    if _recvs_new:
        _new_epoch = min(_recvs_new)
    _srv_seqs = {}
    for _kr in bundle["srv_obs_rows"]:
        if _kr["_gen"] == k2[0] and _kr.get("row_kind") == "key_rpc" and _kr.get("subject_id") == k2[1]:
            _srv_seqs[int(_kr.get("v2", -1))] = int(_kr.get("v1", 0))
    _old_epoch = int(_srv_seqs[min(_srv_seqs)]) if _srv_seqs else None
    for _sr in [r for r in t2["cli_rows"] if r.get("row_kind") == "rpc_stop_sent"]:
        _sent_t = float(_sr.get("cli_tick_ms", 0.0))
        _seq_r = int(_sr.get("aux_n", -1))
        if _new_epoch is not None and _sent_t > _new_epoch:
            return "fail", f"{label}_new_epoch_take_contaminated_by_old_retry"
        if _seq_r not in _srv_seqs:
            if _new_epoch is None or _sent_t <= _new_epoch:
                return "missing", f"{label}_old_retry_not_attributable_to_a_pair"
            return "fail", f"{label}_new_epoch_take_contaminated_by_old_retry"
    if any(r.get("row_kind") == "ack_recv" for r in t2["cli_rows"]):
        return "fail", f"{label}_new_epoch_take_contaminated_by_old_retry"
    if any(r["_gen"] == k2[0] and r.get("row_kind") == "key_rpc" and r.get("subject_id") == k2[1] and r.get("state_or_origin") == "accepted"
           for r in bundle["srv_obs_rows"]):
        return "fail", f"{label}_new_epoch_take_contaminated_by_old_retry"
    snaps = [op for op in _status_ops(ops, "take_scene_prep", active_take_id=k2[1]) if op["gen"] == k2[0]]
    if not snaps:
        return "missing", f"{label}_no_server_status_of_new_epoch_take"
    s = snaps[-1]
    if s["read_s"].get("take_state") not in ("armada", "rodando") or int(s["read_n"].get("transitions_n", 0)) != 0:
        return "fail", f"{label}_new_epoch_take_not_intact_in_server_status"
    return None


def _client_lease_exceeded_in_restart(bundle, hellos_srv_new_t, lease_ms):
    polls = bundle["timeline"]["polls"]["client"]
    last_srv = [p[0] for p in bundle["timeline"]["polls"]["server"] if p[0] < hellos_srv_new_t]
    window_lo = last_srv[-1] if last_srv else hellos_srv_new_t
    ts = [p[0] for p in polls]
    for a, b in zip(ts, ts[1:]):
        if b - a > lease_ms and a < hellos_srv_new_t and b > window_lo:
            return True
    return False


def _tom07_cut_cases(bundle, ops, ctx, c3):
    lease_ms = ctx["lease_ms"]
    pairs = _pair_cuts(bundle)
    run_meta = bundle["run_meta"]
    eps_look_deg = float(run_meta.get("eps_look_deg", 0.5))
    calib_sign = 1.0 if float(run_meta.get("calib_sign", 1.0)) >= 0.0 else -1.0
    for case in ("cut_nokey", "cut_before", "cut_after"):
        key = c3[case]
        ts = _get_take_slice(key, bundle, ops)
        t_state, term = _take_terminal(ts, bundle)
        if t_state == "duplicate":
            return "fail", f"{case}_duplicate_take_terminal"
        mine = [p for p in pairs if p[0].get("_key") == key]
        if len(mine) < 2 or {p[0].get("peer") for p in mine} != {"server", "client"}:
            return "missing", f"{case}_missing_cut_windows_for_both_peers"
        for cw, bc in mine:
            st_l, why_l = _verify_lease_discipline(cw, bc, ts, lease_ms, ctx.get("hold_ms",2000.0), bundle=bundle)
            if st_l != "pass":
                return st_l, f"{case}_{why_l}" if not why_l.startswith("client_") and not why_l.startswith("server_") else why_l
        srv_bc = next(bc for cw, bc in mine if cw.get("peer") == "server")
        cli_bc = next(bc for cw, bc in mine if cw.get("peer") == "client")
        key_stims = [s for s in ts["stimuli"] if s.get("stim_type") in ("key_press", "key_hold")]
        if case == "cut_nokey":
            if t_state != "ok" or term.get("state_or_origin") != "parada:hombre_muerto":
                return "fail", "cut_nokey_did_not_transition_to_hombre_muerto"
            if float(term.get("v4", 0.0)) <= lease_ms:
                return "fail", "cut_nokey_lease_age_not_gt_lease_ms"
            if key_stims:
                return "fail", "cut_nokey_has_a_key_press"
            if int(term.get("v6", 0)) != 1 or int(term.get("v7", 0)) != 1 or int(term.get("v9", 1)) != 0 \
                    or int(term.get("v10", 1)) != 0 or int(term.get("v11", 1)) != 0:
                return "fail", "cut_nokey_deadman_effects_not_single_or_cues_not_cancelled"
        elif case == "cut_before":
            if not key_stims:
                return "missing", "cut_before_missing_key_stimulus"
            dt = float(key_stims[0]["h_ms"]) - float(cli_bc["last_ok_t"])
            if not (1350.0 <= dt <= 1650.0):
                return "missing", "cut_before_key_not_at_1500ms_from_last_poll"
            if (
                t_state != "ok"
                or term.get("state_or_origin") != "parada:juego"
                or int(term.get("v6", 0)) != 1
                or int(term.get("v7", 0)) != 1
            ):
                return "fail", "t8_cut_before_did_not_stop_with_juego_and_single_transition"
            if not any(r.get("row_kind") == "key_rpc" and r.get("state_or_origin") == "accepted" for r in _key_rpc_rows(bundle, key)):
                return "fail", "t8_cut_before_server_did_not_accept_the_key_rpc"
        else:
            if (
                t_state != "ok"
                or term.get("state_or_origin") != "parada:hombre_muerto"
                or int(term.get("v6", 0)) != 1
                or int(term.get("v7", 0)) != 1
                or int(term.get("v9", 1)) != 0
                or int(term.get("v10", 1)) != 0
                or int(term.get("v11", 1)) != 0
            ):
                return "fail", "t8_cut_after_invalid_terminal_or_new_effects"
            if float(term.get("v4", 0.0)) <= lease_ms:
                return "fail", "cut_after_lease_age_not_gt_lease_ms"
            if not key_stims:
                return "missing", "cut_after_missing_late_key_stimulus"
            dt = float(key_stims[0]["h_ms"]) - float(cli_bc["last_ok_t"])
            if not (3250.0 <= dt <= 3550.0):
                return "missing", "cut_after_late_key_not_at_3400ms_from_last_poll"
            late_acc = [
                r for r in _key_rpc_rows(bundle, key)
                if r.get("state_or_origin") == "accepted"
            ]
            if late_acc or int(term.get("v6", 0)) != 1:
                return "fail", "cut_after_late_key_had_effects_in_server"
            # Un `key_rpc` es posterior al vencimiento en el reloj del servidor, con el vencimiento del
            # servidor (intervalo del lease de ese peer); la tecla tardia va en `h_ms` y se proyecta.
            _held_s = float(srv_bc.get("last_ok_held_ms", 0.0) or 0.0)
            _exp_srv_hi = float(srv_bc["last_ok_tick"]) + _held_s + lease_ms
            if any(float(r.get("srv_tick_ms", 0.0)) > _exp_srv_hi for r in _key_rpc_rows(bundle, key)):
                return "fail", "cut_after_late_key_rpc_received_after_lease_expiry"
            _key_t = float(key_stims[0]["h_ms"]) if key_stims else 0.0
            _srv_cal_cut = _fallback_peer_cal(bundle, "server",
                                              min([float(r.get("srv_tick_ms", 0.0)) for r in ts["srv_rows"]] or [0.0]),
                                              max([float(r.get("srv_tick_ms", 0.0)) for r in ts["srv_rows"]] or [0.0]),
                                              gen=key[0])
            def _after_key(_tick):
                if _srv_cal_cut is None:
                    return float(_tick) > _key_t
                return _project_interval(float(_tick), float(_tick), _srv_cal_cut)[0] > _key_t
            if any(r.get("row_kind") == "act_sample" and _after_key(r.get("srv_tick_ms", 0.0))
                   and (int(r.get("v7", 0)) in (1, 44) or int(r.get("v6", 0)) in (1000, 1050))
                   and int(r.get("v5", 0)) != 0 for r in ts["srv_rows"]):
                return "fail", "cut_after_new_effects_after_late_key_in_raw_rows"
        if case != "cut_before":
            _prior_cut = _raw_prior_allow(ts)
            if _prior_cut is None:
                return "missing", f"{case}_missing_raw_prior_director_reading"
            _pre_saved = _prior_cut[0]
            _arm_rc = [r for r in ts["arm_rows"] if r.get("row_kind") == "arm_ready"]
            if _arm_rc and int(_arm_rc[0].get("v1", -1)) != _pre_saved:
                return "fail", f"{case}_arm_ready_differs_from_raw_prior_director_reading"
            if t_state == "ok" and int(term.get("v8", -1)) != _pre_saved:
                return "fail", f"{case}_deadman_allow_dmg_not_restored"
            _post_dir = [r for r in ts["srv_rows"] if r.get("row_kind") == "director_sample"
                         and int(r.get("srv_frame", 0)) > int(term.get("v5", 0))] if t_state == "ok" else []
            if t_state == "ok" and (not _post_dir or any(int(r.get("v3", -1)) != _pre_saved for r in _post_dir)):
                return "fail", f"{case}_deadman_allow_dmg_not_restored_in_raw_readings"
            frames = [r for r in ts["cli_rows"] if r.get("row_kind") == "frame_sample"]
            exits = [r for r in ts["cli_rows"] if r.get("row_kind") == "cli_safety_exit"]
            if not exits:
                return "fail", f"{case}_missing_client_safety_exit"
            _ref_cut = _raw_look_reference(ts["cli_rows"])
            if _ref_cut is None:
                return "missing", f"{case}_missing_raw_look_reference"
            if not _verify_look_response_after_local_exit(ts["cli_rows"], ts["stimuli"], _ref_cut, eps_look_deg, calib_sign, int(exits[0].get("aux_n", 0)), bundle=bundle):
                return "fail", f"{case}_missing_look_response_after_lease"
            if not frames:
                return "missing", f"{case}_no_client_frames"
            # El cliente se pone al dia tras reconectar leyendo el estado crudo (D4).
            rec_t = float(srv_bc["reconnect_t"])
            st_srv = _status_ops(ops, "take_scene_prep", t_min=rec_t, active_take_id=key[1])
            if not st_srv:
                return "missing", f"{case}_no_status_after_reconnect"
            s = st_srv[0]
            if (
                s["read_s"].get("take_state") != "parada"
                or s["read_s"].get("take_origin") != "hombre_muerto"
                or int(s["read_n"].get("term_frame", -1)) != int(term.get("v1", -2))
                or abs(float(s["read_n"].get("term_lease_age_ms", -1.0)) - float(term.get("v4", -2.0))) > 1e-6
            ):
                return "fail", f"{case}_status_after_reconnect_differs_from_raw_terminal"
            cache = _status_ops(ops, "take_cam_prep", t_min=rec_t, cli_cached_take_id=key[1])
            if not cache or cache[0]["read_s"].get("cli_cached_state") != "parada":
                return "missing", f"{case}_client_cache_not_updated_after_reconnect"
    return None


EXP_PROBE_PREFIXES = (
    "DayZSandbox_dev/qa/probe/DayZSandbox_QA_Expansion",
    "qa/probe/DayZSandbox_QA_Expansion",
)


INPUTS_XML_PREFIXES = (
    "DayZSandbox_dev/qa/probe",
    "qa/probe",
)