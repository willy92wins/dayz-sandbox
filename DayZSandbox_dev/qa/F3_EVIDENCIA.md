# Contrato de evidencia de la partida F3 (adaptador Expansion AI)

Contrato entre el runner de partida F3 (la escribe) y el oráculo [`qa/f3_eval.py`](f3_eval.py) (la juzga, sin efectos). Cubre exactamente lo que mide §9 de `plans/2026-11-27-m1-f3-adaptador-brief.md` (v0.2a): `hello`, `C1`, `C2`, `C3`, `C4` y `C5`.

Convenciones generales:
- Todos los ficheros JSON y JSONL van en UTF-8, con finales de línea LF (`\n`), y en JSONL exactamente un objeto JSON por línea (sin líneas corruptas).
- Ningún fichero de evidencia contiene claves secretas (`peer_key`, `human_key`, `ai_key`); el tap elimina `key` de `query` (`qa/live/f2p_tap.py:36-46`).
- Todos los campos documentados llevan su origen `path:line` en el repositorio. Todo campo que aún no sale de un emisor existente del código va marcado `[ASSUMPTION]`.
- Ausencia de fichero, campo obligatorio o cobertura mínima = `INCONCLUSO`, nunca `PASA`.

---

## 0. Estructura de carpetas

Una corrida F3 genera una carpeta `<run_dir>` nueva y vacía con dos subcarpetas de arranque (`with_adapter/` y `without_adapter/`) y un manifiesto común:

```text
<run_dir>/
  manifest.json                       # §1 Procedencia (git_head, SHA de PBO, -mod= de cada arranque)
  with_adapter/                       # Arranque 1: DayZServer con DayZSandbox + DayZSandbox_Expansion
    hello.jsonl                       # §2 Intercambio POST /hello del servidor (esperado actor_engine="expansion")
    c1_apply.jsonl                    # §3 Resultados de actor.apply para act-01 y act-02 (escena-basica-cine.json)
    c2_once_normal.jsonl              # §4.1 Muestreo actor.observe de ONCE normal + cabecera meta
    c2_once_impossible.jsonl          # §4.2 Muestreo actor.observe de la marca imposible + cabecera meta
    c3_gestures.jsonl                 # §5.1 Pruebas individuales de los 8 gestos del catálogo
    c3_reset.json                     # §5.2 Prueba de actor.reset en mitad de un gesto + ancla de identidad
    emote_cb.jsonl                    # §5.3 Eventos observados de EmoteCB (ancla actor_id, cb_inst_id)
    c4_hold.jsonl                     # §6.1 Muestreo actor.observe de HOLD (≥ 10 s) + cabecera meta
    c4_roam.jsonl                     # §6.2 Muestreo actor.observe de ROAM (≥ 10 min) + cabecera meta
  without_adapter/                    # Arranque 2 (C5): DayZServer SIN DayZSandbox_Expansion
    hello.jsonl                       # §7.1 Intercambio POST /hello del servidor (esperado actor_engine="none")
    c5_apply.json                     # §7.2 Respuesta de POST /api/apply con escena-basica-cine.json + entregas
```

---

## 1. `manifest.json`

Metadatos de procedencia de la corrida. Si falta, está corrupto, le falta un campo de procedencia o `git_dirty` es `true`, todos los criterios pasan a `INCONCLUSO` (`qa/live/EVIDENCIA.md:90`, `qa/live/f1bp_eval.py:46-58`).

```json
{
  "schema": "dsbx-f3-evidence/1",
  "git_head": "<40 hex>",
  "git_dirty": false,
  "build": "diag",
  "pbo_sha256": {
    "core": "<64 hex>",
    "adapter": "<64 hex>"
  },
  "boots": {
    "with_adapter": {
      "mod_arg": "@CF;@Dabs Framework;@DayZ-Expansion-Core;@DayZ-Expansion-AI;@DayZSandbox;@DayZSandbox_Expansion",
      "started_utc": "2026-12-01T20:00:00Z",
      "t0_ms": 0.0,
      "t0_wall": "21:00:00.000"
    },
    "without_adapter": {
      "mod_arg": "@CF;@Dabs Framework;@DayZ-Expansion-Core;@DayZ-Expansion-AI;@DayZSandbox",
      "started_utc": "2026-12-01T20:20:00Z",
      "t0_ms": 1200000.0,
      "t0_wall": "21:20:00.000"
    }
  },
  "director_uid": null
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `schema` | `str`, valor exacto `"dsbx-f3-evidence/1"` | `[ASSUMPTION]` (patrón de `qa/gate_core.py:13` `SCHEMA_MANIFEST = "dsbx-qa-manifest/1"`). |
| `git_head` | `str`, 40 hex (`HEAD` del worktree) | `qa/gate_core.py:288,306,334`; `qa/live/EVIDENCIA.md:135`. |
| `git_dirty` | `bool` (`false` requerido para evaluar) | `qa/gate_core.py:287,315-335`; `qa/live/EVIDENCIA.md:90,136`. |
| `build` | `str`, `"diag"` \| `"retail"` | `app/backend/bridge.py:442`; `DayZSandbox/scripts/3_Game/DSBX_Wire.c:160`. |
| `pbo_sha256.core` | `str`, 64 hex (SHA-256 de `DayZSandbox.pbo`) | `[ASSUMPTION]` (extiende `product_pbo_sha256` de `qa/f2p_evidence_contract.md:37`; `qa/live/f2p_partida.py:265-266`). |
| `pbo_sha256.adapter` | `str`, 64 hex (SHA-256 de `DayZSandbox_Expansion.pbo`) | `[ASSUMPTION]` (mismo cálculo `sha256_file` de `qa/live/f2p_partida.py:265-266` sobre el PBO descrito en `DayZSandbox_Expansion/config.cpp:1-34`). |
| `boots.with_adapter.mod_arg` | `str`, argumento exacto `-mod=` del arranque 1 (debe incluir los segmentos de mod `DayZSandbox` y `DayZSandbox_Expansion`, sin distinguir mayúsculas ni prefijo `@`) | `[ASSUMPTION]` (identificador de mod `DayZSandbox_Expansion` en `DayZSandbox_Expansion/config.cpp:3,16`). |
| `boots.without_adapter.mod_arg` | `str`, argumento exacto `-mod=` del arranque 2 (debe incluir `DayZSandbox` y **no** incluir `DayZSandbox_Expansion`) | `[ASSUMPTION]` (C5, `plans/2026-11-27-m1-f3-adaptador-brief.md:284`). |
| `boots.<k>.started_utc` | `str` ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`) | `qa/gate_core.py:119-120,362`. |
| `boots.<k>.t0_ms` | `float`, reloj monotónico del arnés en ms | `qa/live/EVIDENCIA.md:20-23`; `qa/live/f1bp_live.py:73-74`. |
| `boots.<k>.t0_wall` | `str`, hora local de pared `"HH:MM:SS.mmm"` | `qa/live/EVIDENCIA.md:20-22`; `qa/live/f1bp_live.py:77-84`. |
| `director_uid` | `str` \| `null` (opcional; UID del jugador humano si se conecta director) | `qa/live/f2p_partida.py:624-666`. Si está presente, `f3_eval.py` comprueba que el ancla `actor_id` de C3 no coincide con `director_uid`. |

---

## 2. `with_adapter/hello.jsonl` (criterio `hello`)

Registros crudos del tap HTTP del producto (`qa/live/f2p_tap.py:211-227,310-317`, `qa/f2p_evidence_contract.md:263-265,330-332`) correspondientes al intercambio `POST /hello` entre `DayZServer` y el bridge del backend durante el arranque con adaptador.

Ejemplo (dos líneas emparejadas por `req_id`):

```json
{"req_id": 0, "t_ms": 1200.5, "dir": "req", "method": "POST", "path": "/hello", "query": {}, "body": {"proto": "dsbx1", "peer": "server", "inst": "<32hex>", "epoch": "<32hex>", "mod_ver": "0.1.0", "build": "diag", "map": "chernarusplus", "world_size": 15360, "modset": ["DayZSandbox", "DayZSandbox_Expansion"], "actor_engine": "expansion", "scene": 1}}
{"req_id": 0, "t_ms": 1204.2, "dir": "resp", "method": "POST", "path": "/hello", "http": 200, "upstream_status": 200, "query": {}, "body": {"ok": true, "session": "<16hex>", "conn": 1, "lease_ms": 3000, "hold_ms": 2000, "wire_cap": 3500}}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `req_id` | `int`, único por pareja `req`/`resp` | `qa/live/f2p_tap.py:101-105,212,311`. |
| `t_ms` | `float`, ms monotónicos del arnés | `qa/live/f2p_tap.py:88-92,213,311`. |
| `dir` | `str`, `"req"` \| `"resp"` | `qa/live/f2p_tap.py:214,311`. |
| `method` | `str`, `"POST"` | `qa/live/f2p_tap.py:215,312`. |
| `path` | `str`, `"/hello"` | `qa/live/f2p_tap.py:216,312`. |
| `http`, `upstream_status` (en `resp`) | `int`, `200` en aceptación | `qa/live/f2p_tap.py:312-313`; `app/backend/bridge.py:482`. |
| `body.proto` (en `req`) | `str`, `"dsbx1"` | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:161`; `app/backend/bridge.py:429-433`. |
| `body.peer` (en `req`) | `str`, `"server"` | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:161-162`; `app/backend/bridge.py:434-436`. |
| `body.inst` (en `req`) | `str`, 32 hex (UUID de instancia del peer) | `DayZSandbox/scripts/3_Game/DSBX_Peer.c:202`; `DSBX_Wire.c:161`; `bridge.py:437-439`. |
| `body.epoch` (en `req`) | `str`, 32 hex (UUID de arranque del mundo servidor) | `DayZSandbox/scripts/3_Game/DSBX_Peer.c:291`; `DSBX_Wire.c:161`; `bridge.py:437-439`. |
| `body.mod_ver` (en `req`) | `str`, versión del mod (`"0.1.0"`) | `DayZSandbox/scripts/3_Game/DSBX_Const.c:48`; `DSBX_Wire.c:159,161`. |
| `body.build` (en `req`) | `str`, `"diag"` \| `"retail"` | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:160-161`; `bridge.py:442`. |
| `body.map` (en `req`) | `str`, nombre del mapa (p. ej. `"chernarusplus"`) | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:178`; `bridge.py:445`. |
| `body.world_size` (en `req`) | `int`, tamaño del mapa en metros (`>= 0`) | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:179`; `bridge.py:447`. |
| `body.modset` (en `req`) | `list[str]`, lista ordenada de mods cargados | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:180`; `bridge.py:449-451`. |
| `body.actor_engine` (en `req`) | `str`, `"expansion"` \| `"none"` | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:181` (`DSBX_ActorEngineRegistry.EngineName()`); `DSBX_ActorEngine.c:22-28`; `DSBX_ExpEngine.c:83-91`; `DSBX_ExpMission.c:6-11`; `bridge.py:452,464`. |
| `body.scene` (en `req`) | `int`, exactamente `1` | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:182`; `app/backend/scene_live.py:152-154`. |
| `body.ok` (en `resp`) | `bool`, `true` | `app/backend/bridge.py:482`. |
| `body.session` (en `resp`) | `str`, 16 hex | `app/backend/bridge.py:112,482`. |
| `body.conn` (en `resp`) | `int`, `>= 1` | `app/backend/bridge.py:456,482`. |

**Regla del oráculo (`hello`):** al menos un `/hello` de servidor aceptado (`http == 200`, `resp.body.ok is True`, `session` 16 hex, `inst`/`epoch` 32 hex, `build == manifest.build`), todos los aceptados con `actor_engine == "expansion"` y `scene == 1`. Si algún aceptado trae `actor_engine != "expansion"` o `scene != 1` → `FALLA`.

---

## 3. Formato común de lectura de actores (`read`)

Todas las órdenes `actor.apply`, `actor.observe` y `actor.reset` devuelven en `read` la foto `{"actors": [...], "gestures": [...]}` validada por `app/backend/actor_wire.py:106-136` y serializada por `DayZSandbox/scripts/3_Game/DSBX_ActorOps.c:114-145`.

### 3.1 Fila de actor (10 columnas)

`[lid, cls, x_mm, y_mm, z_mm, yaw_mdeg, items, mark_i, mark_st, t_ms]`

- Viva (`DSBX_ExpEngine.c:518-566`, `app/backend/actor_wire.py:48-85`):
  - `0: lid` (`str`, `^act-(0[1-9]|[1-9]\d+)$`) — `actor_wire.py:16,53`; `DSBX_ExpEngine.c:513,562`.
  - `1: cls` (`str`, nombre vanilla sin prefijo `eAI_`, ASCII 1..64) — `DSBX_ExpEngine.c:343,554,562`; `actor_wire.py:35-39,79`.
  - `2: x_mm` (`int`, mm en `[0, world_size*1000]`) — `DSBX_ExpEngine.c:524,555,563`; `DSBX_SceneWire.c:148-162`; `actor_wire.py:80`.
  - `3: y_mm` (`int`, mm en `[-9999999, 9999999]`) — `DSBX_ExpEngine.c:525,556,563`; `DSBX_Scene.c:15`; `actor_wire.py:81`.
  - `4: z_mm` (`int`, mm en `[0, world_size*1000]`) — `DSBX_ExpEngine.c:526,557,563`; `DSBX_SceneWire.c:148-162`; `actor_wire.py:82`.
  - `5: yaw_mdeg` (`int`, milésimas de grado en `[0, 360000)`) — `DSBX_ExpEngine.c:527,558,564`; `DSBX_SceneWire.c:165-190`; `actor_wire.py:83`.
  - `6: items` (`list[str]`, `GetType()` de cada attachment, longitud `<= 32`) — `DSBX_ExpEngine.c:532-553,564`; `actor_wire.py:42-45,84`.
  - `7: mark_i` (`int`, `-1` o índice de marca `0..63`) — `DSBX_ExpEngine.c:416,423,441,559,565`; `actor_wire.py:57,76`.
  - `8: mark_st` (`str`, `"idle"` \| `"moving"` \| `"arrived"` \| `"unreachable"`; con `mark_i == -1` solo `"idle"` o `"moving"`) — `DSBX_ExpEngine.c:417,442,560,632,655,662,676`; `actor_wire.py:18,59,76`.
  - `9: t_ms` (`int`, `>= 0`, `tick_ms = (int)(g_Game.GetTickTime() * 1000.0)`) — `DSBX_ExpEngine.c:93-101,511-512,565`; `actor_wire.py:55`.
- Muerta (`DSBX_ExpEngine.c:514-517`, `actor_wire.py:62-73`):
  `[lid, null, null, null, null, null, [], -1, "idle", t_ms]`.

### 3.2 Evento de gesto (5 columnas)

`[lid, gi, st, t_ms, cause]` (`DSBX_ExpEngine.c:472-502`, `app/backend/actor_wire.py:88-103`):
- `0: lid` (`str`, `^act-(0[1-9]|[1-9]\d+)$`) — `DSBX_ExpEngine.c:484,493`; `actor_wire.py:93`.
- `1: gi` (`int`, índice del gesto `0..63`) — `DSBX_ExpEngine.c:461,486,493`; `actor_wire.py:95`.
- `2: st` (`str`, `"requested"` \| `"playing"` \| `"finished"` \| `"canceled"` \| `"rejected"` \| `"expired"`) — `DSBX_ExpEngine.c:281,707,714,827,845,849`; `actor_wire.py:19-21,97`.
- `3: t_ms` (`int`, `>= 0`, `tick_ms` del motor) — `DSBX_ExpEngine.c:194,487,493`; `actor_wire.py:99`.
- `4: cause` (`null` para `requested|playing|finished`; `str` `^[a-z_]{1,24}$` en `{"interrupted","timeout","stop",...}` para `canceled|rejected|expired`) — `DSBX_ExpEngine.c:488-492`; `actor_wire.py:17,22,101-103`.

---

## 4. `with_adapter/c1_apply.jsonl` (criterio `C1`)

Un registro JSON por cada orden `actor.apply` de `fixtures/escena-basica-cine.json` (`act-01` y `act-02`), capturado del `/result` del bridge (`DSBX_Peer.c:1259-1266`, `DSBX_ActorOps.c:48-94`, `DSBX_Wire.c:221-251`, `app/backend/scene_live.py:775-820`).

```json
{
  "kind": "actor.apply",
  "t_ms": 3400.0,
  "op_id": "rd-2",
  "args": {
    "f2": 1, "doc_id": "d-7c19e2a4", "rev": 1, "hash": "<64hex>",
    "a_lid": "act-01", "a_cls": "SurvivorM_Mirek",
    "a_x_mm": 6176000, "a_z_mm": 7632000, "a_yaw_mdeg": 35000,
    "a_items": ["GorkaEJacket_Flat", "GorkaPants_Flat", "MilitaryBoots_Black", "TacticalGloves_Black", "BalaclavaMask_Black"],
    "a_behaviour": "ONCE", "a_roam_mm": 15000,
    "mk_x_mm": [6181000, 6185000], "mk_z_mm": [7635000, 7639000],
    "g_emote": ["EmoteShake"], "g_at": [1], "g_t_ms": [-1]
  },
  "status": "done",
  "reason": null,
  "read": {
    "actors": [["act-01", "SurvivorM_Mirek", 6176000, 300000, 7632000, 35000, ["GorkaEJacket_Flat", "GorkaPants_Flat", "MilitaryBoots_Black", "TacticalGloves_Black", "BalaclavaMask_Black"], 0, "moving", 3400]],
    "gestures": []
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `kind` | `str`, `"actor.apply"` | Verbo en `DSBX_Peer.c:1259`, `DSBX_ActorOps.c:29`, `scene_live.py:108,776`; envoltura `kind` `[ASSUMPTION]`. |
| `t_ms` | `float`, ms monotónicos del arnés | `[ASSUMPTION]` (reloj común de `qa/live/EVIDENCIA.md:23`, `qa/live/f2p_tap.py:88-92`). |
| `op_id` | `str`, `"rd-<N>"` | `app/backend/bridge.py:234-236`; `DSBX_Wire.c:221,250`. |
| `args` | `dict`, argumentos exactos de `build_actor_orders` (opcional, validado si está presente) | `app/backend/scene_plan.py:281-309`; `DayZSandbox/scripts/3_Game/DSBX_Messages.c:34-63`. |
| `status` | `str`, `"done"` \| `"rejected"` \| `"error"` | `DSBX_ActorOps.c:52,57,65,80,88,93`; `DSBX_Wire.c:221,250`; `bridge.py:616`. |
| `reason` | `str` \| `null` | `DSBX_ActorOps.c:65,80,88`; `DSBX_Wire.c:231-239,250`; `bridge.py:618`. |
| `read` | `dict`, foto §3 (`{"actors":[row], "gestures":[...]}`) | `DSBX_ActorOps.c:92,114-145`; `app/backend/scene_live.py:791-798`. |

**Referencia normativa de C1 (`fixtures/escena-basica-cine.json:15-49`, `fixtures/catalog-m1.json:66-80`):**
- `act-01`: `cls = "SurvivorM_Mirek"`, `items` de `"partisano"` = `["GorkaEJacket_Flat", "GorkaPants_Flat", "MilitaryBoots_Black", "TacticalGloves_Black", "BalaclavaMask_Black"]`.
- `act-02`: `cls = "SurvivorF_Linda"`, `items` de `"civil"` = `["Hoodie_Grey", "Jeans_Blue", "AthleticShoes_Grey", "BaseballCap_Blue", "TaloonBag_Blue"]`.

**Regla del oráculo (`C1`):** ambas filas (`act-01` y `act-02`) con `status == "done"`, foto válida con exactamente su fila y `judge_identity(expected, row)["verdict"] == "PASA"` (`app/backend/actor_judge.py:84-95`). Cualquier prenda de más o de menos (equipo extra de Expansion sin barrer) o clase distinta → `FALLA`.

---

## 5. `with_adapter/c2_once_normal.jsonl` y `with_adapter/c2_once_impossible.jsonl` (criterio `C2`)

Cada fichero JSONL consta de **exactamente una línea de cabecera** `kind: "meta"` y una secuencia de líneas de muestreo `kind: "observe"` provenientes de `actor.observe` (`DSBX_ActorOps.c:39-43,114-145`; `app/backend/server.py:342-354,642-643,784-790`; `app/backend/scene_live.py:491-518`).

### 5.1 `with_adapter/c2_once_normal.jsonl`

- Cabecera (`kind: "meta"`):
  ```json
  {"kind": "meta", "lid": "act-01", "behaviour": "ONCE", "marks": [{"x": 6181.0, "z": 7635.0}, {"x": 6185.0, "z": 7639.0}]}
  ```
- Muestras (`kind: "observe"`), recomendadas a 2–5 Hz (máximo hueco admisible `SAMPLE_MAX_GAP_MS = 1000` ms, `app/backend/actor_judge.py:105`):
  ```json
  {"kind": "observe", "t_ms": 5000.0, "verb": "actor.observe", "status": "done", "read": {"actors": [[...]], "gestures": [...]}}
  ```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `kind` | `str`, `"meta"` \| `"observe"` | `[ASSUMPTION]`. |
| `lid` (en `meta`) | `str`, `^act-(0[1-9]|[1-9]\d+)$` | `fixtures/escena-basica-cine.json:16`; `actor_wire.py:16`. |
| `behaviour` (en `meta`) | `str`, `"ONCE"` | `fixtures/escena-basica-cine.json:24`; `scene_plan.py:79`; `DSBX_ExpEngine.c:383`. |
| `marks` (en `meta`) | `list[{"x": float, "z": float}]`, metros (no vacía) | `fixtures/escena-basica-cine.json:26-29`; `app/backend/actor_judge.py:111`. |
| `t_ms` (en `observe`) | `float`, ms monotónicos del arnés | `[ASSUMPTION]` (reloj común). El reloj de muestreo de los jueces es `row[9]` (`tick_ms` del servidor, `actor_judge.py:38,128`, `DSBX_ExpEngine.c:511`). |
| `verb` (en `observe`) | `str`, `"actor.observe"` | `DSBX_Peer.c:1259`; `DSBX_ActorOps.c:39`; `scene_live.py:108,504`. |
| `status` (en `observe`) | `str`, `"done"` | `DSBX_ActorOps.c:42`; `bridge.py:616`. |
| `read` (en `observe`) | `dict`, foto §3 con la fila de `lid` | `DSBX_ActorOps.c:41,114-145`; `scene_live.py:512-518,668`. |

### 5.2 `with_adapter/c2_once_impossible.jsonl`

- Cabecera (`kind: "meta"`):
  ```json
  {"kind": "meta", "lid": "act-01", "behaviour": "ONCE", "mark_i": 0, "mark": {"x": 6250.0, "z": 7700.0}}
  ```
- Muestras (`kind: "observe"`): mismo formato que §5.1.

| Campo (en `meta`) | Tipo y unidad | Origen en el código |
|---|---|---|
| `lid` | `str`, `^act-(0[1-9]|[1-9]\d+)$` | `actor_wire.py:16`. |
| `behaviour` | `str`, `"ONCE"` | `scene_plan.py:79`; `DSBX_ExpEngine.c:383`. |
| `mark_i` | `int`, índice de marca `0..63` (p. ej. `0`) | `DSBX_ExpEngine.c:441,624`; `actor_judge.py:99,113`. |
| `mark` | `{"x": float, "z": float}`, metros (marca inalcanzable) | `app/backend/actor_judge.py:101,111`; `plans/2026-11-27-m1-f3-adaptador-brief.md:281`. |

**Regla del oráculo (`C2`):**
- ONCE normal: **ninguna** muestra puede llevar `mark_st == "unreachable"` (en ningún `mark_i`); pasa por las marcas intermedias (`< 1.5 m`, `settle_ms=0`) en orden y en la marca final pasa `judge_mark(..., reach_m=1.5, settle_m=0.5, settle_ms=10000, max_gap_ms=1000)` (`actor_judge.py:98-149`).
- Marca imposible: `judge_mark` nunca da `PASA`, ninguna muestra queda a `< 1.5 m` de `mark`, y aparece al menos una muestra con `mark_i == meta.mark_i` y `mark_st == "unreachable"` (`DSBX_ExpEngine.c:660-663`). Si se observa continuamente durante `>= 5000 ms` (`DSBX_ExpConst.STUCK_MS`, `DSBX_ExpEngine.c:6`) sin emitir `unreachable` → `FALLA`; con ventana menor o huecos `> 1000 ms` sin `unreachable` → `INCONCLUSO`.

---

## 6. `with_adapter/c3_gestures.jsonl`, `with_adapter/c3_reset.json` y `with_adapter/emote_cb.jsonl` (criterio `C3`)

### 6.1 `with_adapter/c3_gestures.jsonl` (los 8 gestos del catálogo, uno a uno)

Una línea por cada uno de los 8 gestos de `fixtures/catalog-m1.json:96-105` y `DSBX_ExpEngine.c:130-141`:
`EmoteNod`, `EmoteShake`, `EmoteShrug`, `EmoteClap`, `EmoteMove`, `EmoteDown`, `EmoteCome`, `EmoteTauntThink`.

```json
{
  "kind": "gesture_trial",
  "emote": "EmoteNod",
  "lid": "act-01",
  "gi": 0,
  "actor_id": "12:345",
  "t_ms": 12000.0,
  "read": {
    "actors": [["act-01", "SurvivorM_Mirek", 6176000, 300000, 7632000, 35000, ["GorkaEJacket_Flat", "GorkaPants_Flat", "MilitaryBoots_Black", "TacticalGloves_Black", "BalaclavaMask_Black"], -1, "idle", 12000]],
    "gestures": [
      ["act-01", 0, "requested", 10000, null],
      ["act-01", 0, "playing", 10150, null],
      ["act-01", 0, "finished", 11900, null]
    ]
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `kind` | `str`, `"gesture_trial"` | `[ASSUMPTION]`. |
| `emote` | `str`, uno de los 8 nombres exactos del catálogo | `fixtures/catalog-m1.json:96-105`; `DSBX_ExpEngine.c:132-139`. |
| `lid` | `str`, `^act-(0[1-9]|[1-9]\d+)$` | `actor_wire.py:16`. |
| `gi` | `int`, `0..63` | `DSBX_ActorOps.c:83-85`; `DSBX_ExpEngine.c:448,461`; `actor_wire.py:28,95`. |
| `actor_id` | `str` (opcional en los 8 ensayos; id estable del actor en el mundo, p. ej. `net_id`) | `[ASSUMPTION]` (identidad de entidad por `GetNetworkID`, patrón `qa/f2p_evidence_contract.md:116,123`). |
| `t_ms` | `float`, ms monotónicos del arnés al cerrar la lectura del ensayo | `[ASSUMPTION]`. |
| `read` | `dict`, foto §3 del `actor.observe` final del ensayo | `DSBX_ActorOps.c:114-145`; `DSBX_ExpEngine.c:472-502`. |

### 6.2 `with_adapter/c3_reset.json` (`actor.reset` en mitad de un gesto)

```json
{
  "lid": "act-01",
  "gi": 0,
  "emote": "EmoteClap",
  "actor_id": "12:345",
  "pre_reset_observe": {
    "t_ms": 20000.0,
    "status": "done",
    "read": {
      "actors": [["act-01", "SurvivorM_Mirek", 6176000, 300000, 7632000, 35000, ["GorkaEJacket_Flat", "GorkaPants_Flat", "MilitaryBoots_Black", "TacticalGloves_Black", "BalaclavaMask_Black"], -1, "idle", 20000]],
      "gestures": [["act-01", 0, "requested", 19800, null], ["act-01", 0, "playing", 19920, null]]
    }
  },
  "reset_op": {
    "t_ms": 20100.0,
    "verb": "actor.reset",
    "op_id": "rd-25",
    "status": "done",
    "reason": null,
    "read": {"actors": [], "gestures": []}
  },
  "observe_window": {
    "start_t_ms": 19700.0,
    "end_t_ms": 25500.0
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `lid`, `gi`, `emote` | `str`, `int`, `str` (del catálogo) | `DSBX_ActorOps.c:83-85`; `fixtures/catalog-m1.json:96-105`. |
| `actor_id` | `str` no vacío, distinto de `"0:0"` y distinto de `manifest.director_uid` (**ancla de identidad estable del actor**, p. ej. `net_id` `"<high>:<low>"` de `GetNetworkID`, nunca el UID del jugador) | `[ASSUMPTION]` (necesario porque `eAIBase` no tiene `PlayerIdentity`/UID de jugador; patrón `net_id` de `qa/f2p_evidence_contract.md:123` y `qa/f2p_eval.py:123,187-188`). |
| `pre_reset_observe` | `{"t_ms": float, "status": "done", "read": <foto §3>}` tomada con `t_ms <= reset_op.t_ms` y con el gesto `(lid, gi)` en curso (`requested` visto y sin estado terminal aún) | `DSBX_ActorOps.c:39-43,114-145`; `app/backend/actor_judge.py:7`. Envoltura `pre_reset_observe` `[ASSUMPTION]`. |
| `reset_op.t_ms` | `float`, ms monotónicos del arnés al completarse `actor.reset` | `[ASSUMPTION]`. |
| `reset_op.verb` | `str`, `"actor.reset"` | `DSBX_Peer.c:1259`; `DSBX_ActorOps.c:34,96-110`; `scene_live.py:108,836`. |
| `reset_op.op_id` | `str`, `"rd-<N>"` | `app/backend/bridge.py:234-236`. |
| `reset_op.status`, `reason` | `str` (`"done"`\|`"rejected"`\|`"error"`), `str`\|`null` | `DSBX_ActorOps.c:109`; `DSBX_Wire.c:221-251`; `scene_live.py:853-863`. |
| `reset_op.read` | `dict`, foto §3 vacía por contrato (`{"actors":[],"gestures":[]}`) | `DSBX_ActorOps.c:108,144`; `scene_live.py:860`; `plans/2026-11-27-m1-f3-adaptador-brief.md:282,305`. |
| `observe_window.start_t_ms`, `end_t_ms` | `float`, ms monotónicos del arnés cubriendo `start_t_ms <= reset_op.t_ms` y `end_t_ms - reset_op.t_ms >= 5000` ms | `[ASSUMPTION]` (cota `5000` ms = `DSBX_ExpConst.START_TIMEOUT_MS` en `DSBX_ExpEngine.c:9`). |

### 6.3 `with_adapter/emote_cb.jsonl` (observador de `EmoteCB` para probar ausencia tras el reset)

Un registro por cada vinculación `EmoteCB.DsbxOnBound` (`DSBX_ExpEngine.c:854-877,900-910`) observada en el servidor durante C3 (tanto en los ensayos previos como durante la ventana posterior al `actor.reset`).

```json
{"t_ms": 19900.0, "ev": "bound", "actor_id": "12:345", "cb_inst_id": 9, "gesture_id": 39, "cmd_id": 1}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `t_ms` | `float`, ms monotónicos del arnés | `[ASSUMPTION]` (traducido desde hora de pared del log o sonda, como `qa/live/EVIDENCIA.md:57` y `qa/live/f2p_partida.py:98-131`). |
| `ev` | `str`, `"bound"` | `[ASSUMPTION]` (corresponde a `EmoteCB.DsbxOnBound` en `DSBX_ExpEngine.c:864-877` llamado por `EmoteManager.CreateEmoteCallback` en `:902-909`). |
| `actor_id` | `str` no vacío, `!= "0:0"` (misma ancla estable de entidad que en `c3_reset.json`, nunca el UID del jugador) | `[ASSUMPTION]` (`DSBX_ExpEngine.c:864` recibe `PlayerBase player`; el observador de partida emite su id estable de entidad, p. ej. `GetNetworkID`). |
| `cb_inst_id` | `int`, `>= 1` (contador monotónico `EmoteCB.m_DsbxCbInstId`) | `DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c:856-857,866-870`. |
| `gesture_id` | `int` (`m_CurrentGestureID`, constante vanilla `EmoteConstants.ID_EMOTE_*`) | `DSBX_ExpEngine.c:132-139,864,907`. |
| `cmd_id` | `int` (opcional; argumento `id` de `CreateEmoteCallback`) | `DSBX_ExpEngine.c:864,902,907`. |

**Regla del oráculo (`C3`):**
1. Los 8 gestos del catálogo aparecen cada uno exactamente una vez en `c3_gestures.jsonl` y todos pasan `judge_gesture(read["gestures"], lid, gi)` (`requested → playing → finished` con `t_req <= t_play < t_fin`, `app/backend/actor_judge.py:152-194`).
2. `c3_reset.json` acredita un `actor.reset` `done` con foto vacía `{"actors":[],"gestures":[]}`, ejecutado mientras el gesto estaba en vuelo (`requested` sin terminal previo), con ancla `actor_id` válida y distinta de `director_uid`.
3. `emote_cb.jsonl` demuestra que el observador estaba activo (al menos un `bound` válido con `t_ms <= reset_op.t_ms`), cubre al menos `5000 ms` tras `reset_op.t_ms`, y **ningún** evento `bound` posterior al reset (`t_ms > reset_op.t_ms`) lleva el `actor_id` del actor reseteado. Eventos de otro `actor_id` (p. ej. el jugador humano) no causan falso positivo.

---

## 7. `with_adapter/c4_hold.jsonl` y `with_adapter/c4_roam.jsonl` (criterio `C4`)

Mismo patrón `meta` + `observe` que §5 (recomendado 2–5 Hz, hueco máximo `SAMPLE_MAX_GAP_MS = 1000` ms, `app/backend/actor_judge.py:197,226`).

### 7.1 `with_adapter/c4_hold.jsonl`

- Cabecera (`kind: "meta"`):
  ```json
  {"kind": "meta", "lid": "act-02", "behaviour": "HOLD"}
  ```
- Muestras (`kind: "observe"`): fotos §3 de `actor.observe` durante al menos `10 000 ms` (`10 s`, `plans/2026-11-27-m1-f3-adaptador-brief.md:283`).

| Campo (en `meta`) | Tipo y unidad | Origen en el código |
|---|---|---|
| `lid` | `str`, `^act-(0[1-9]|[1-9]\d+)$` (en la fixture básica, `"act-02"`) | `fixtures/escena-basica-cine.json:35`; `actor_wire.py:16`. |
| `behaviour` | `str`, `"HOLD"` | `fixtures/escena-basica-cine.json:43`; `scene_plan.py:79`; `DSBX_ExpEngine.c:383,413`. |

**Definición de «quieto» (`HOLD`):** `judge_hold(samples, window_ms=10000, settle_m=0.5, max_gap_ms=1000)` (`app/backend/actor_judge.py:197-214`): deriva horizontal XZ respecto a la primera muestra estrictamente `< 0.5 m` en toda la ventana `[t0, t0 + 10000]` cubierta sin huecos `> 1000 ms`.

### 7.2 `with_adapter/c4_roam.jsonl`

- Cabecera (`kind: "meta"`):
  ```json
  {"kind": "meta", "lid": "act-01", "behaviour": "ROAM", "p0": {"x": 6176.0, "z": 7632.0}, "radius_m": 15.0}
  ```
- Muestras (`kind: "observe"`): fotos §3 de `actor.observe` durante al menos `600 000 ms` (`10 min`, `plans/2026-11-27-m1-f3-adaptador-brief.md:283`).

| Campo (en `meta`) | Tipo y unidad | Origen en el código |
|---|---|---|
| `lid` | `str`, `^act-(0[1-9]|[1-9]\d+)$` | `actor_wire.py:16`. |
| `behaviour` | `str`, `"ROAM"` | `scene_plan.py:79`; `DSBX_ExpEngine.c:383,420`. |
| `p0` | `{"x": float, "z": float}`, posición inicial de creación en metros | `DSBX_ExpEngine.c:344` (`rec.m_P0 = ai.GetPosition()`); `app/backend/actor_judge.py:219,234`. |
| `radius_m` | `float`, metros (debe coincidir con el radio de la escena `15.0` m) | `fixtures/escena-basica-cine.json:25,44` (`"roam": 15`); `DSBX_ExpEngine.c:406`; `actor_judge.py:220`. |

**Regla del oráculo (`C4` ROAM):** `judge_roam(samples, p0, radius_m=15.0, window_ms=600000, min_path_m=40.0, min_stops_n=4, stop_ms=1000, stop_speed_mps=0.2, max_gap_ms=1000)` (`app/backend/actor_judge.py:217-270`). Salir de `15.0 m` en cualquier muestra → `FALLA` (`fuera_radio`); cobertura incompleta (`< 10 min` o hueco `> 1000 ms`) → `INCONCLUSO` (`sin_cobertura`); recorrido `< 40.0 m` o `< 4` paradas de `>= 1 s` (`[ASSUMPTION]` desde `app/tests/test_actor_judge.py:314`) → `FALLA` (`quieto`).

---

## 8. `without_adapter/hello.jsonl` y `without_adapter/c5_apply.json` (criterio `C5`)

Segundo arranque independiente de `DayZServer`, **sin** `DayZSandbox_Expansion` en `-mod=` (`manifest.boots.without_adapter.mod_arg`).

### 8.1 `without_adapter/hello.jsonl`

Mismo formato que §2 (`qa/live/f2p_tap.py:211-227,310-317`). Debe pertenecer a un arranque distinto del arranque 1 (`inst` y `epoch` distintos de `with_adapter/hello.jsonl`, `DSBX_Peer.c:202,291`) y reportar `body.actor_engine == "none"` (`DSBX_ActorEngine.c:3-4,22-28`; `DSBX_Wire.c:181`; `bridge.py:452`).

### 8.2 `without_adapter/c5_apply.json`

Resultado de `POST /api/apply` sobre `fixtures/escena-basica-cine.json` (2 actores) en el arranque sin adaptador, junto con las órdenes entregadas al servidor en el tap durante esa petición (`app/backend/server.py:286-307,760-766`; `app/backend/scene_plan.py:59,675-687`).

```json
{
  "t_ms": 1205000.0,
  "doc_id": "d-7c19e2a4",
  "actor_count": 2,
  "http_status": 422,
  "body": {
    "ok": false,
    "code": "expansion_unavailable",
    "http": 422,
    "pointer": "/entities/0",
    "msg": "La escena contiene actores (act-01) y F2 no dispone de motor de actores.",
    "errors": [
      {"code": "expansion_unavailable", "pointer": "/entities/0", "msg": "..."},
      {"code": "expansion_unavailable", "pointer": "/entities/1", "msg": "..."}
    ]
  },
  "delivered_orders": []
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `t_ms` | `float`, ms monotónicos del arnés | `[ASSUMPTION]`. |
| `doc_id` | `str`, `^d-[0-9a-f]{8}$` | `fixtures/escena-basica-cine.json:3`; `app/backend/scene_plan.py:81,165-167`. |
| `actor_count` | `int`, `>= 1` (número de actores en el documento enviado; `2` en `escena-basica-cine.json`) | `fixtures/escena-basica-cine.json:15-49`; campo resumen `[ASSUMPTION]`. |
| `http_status` | `int`, `422` | `app/backend/scene_plan.py:59`; `app/backend/server.py:46,444,766`. |
| `body.ok` | `bool`, `false` | `app/backend/scene_plan.py:635`. |
| `body.code` | `str`, `"expansion_unavailable"` | `app/backend/scene_plan.py:636,682,687`. |
| `body.errors` | `list[{"code": "expansion_unavailable", "pointer": str, "msg": str}]`, longitud `>= actor_count` | `app/backend/scene_plan.py:640,676-687`. |
| `delivered_orders` | `list[{"op_id": str, "verb": str, ...}]`, órdenes entregadas por `/poll` en el tap del arranque 2 (no puede contener `scene.apply` ni `actor.apply`) | `app/backend/bridge.py:537-560`; `qa/live/f2p_tap.py:310-315`; proyección en `c5_apply.json` `[ASSUMPTION]`. |

**Regla del oráculo (`C5`):** arranque 2 sin `DayZSandbox_Expansion` en `-mod=`, `/hello` de servidor aceptado de un arranque nuevo (`inst` y `epoch` distintos de arranque 1) con `actor_engine == "none"`, `POST /api/apply` rechazado con HTTP `422`, `body.ok is False`, `body.code == "expansion_unavailable"`, todos los `body.errors` con `code == "expansion_unavailable"` (al menos `actor_count`), y cero órdenes `scene.apply` o `actor.apply` en `delivered_orders`.

---

## 9. Veredicto (`evaluate(run_dir)`)

`qa/f3_eval.py` expone `evaluate(run_dir) -> dict` sin efectos secundarios:

```json
{
  "schema": "dsbx-f3-verdict/1",
  "verdict": "PASA|FALLA|INCONCLUSO",
  "exit_code": 0,
  "criteria": {
    "hello": {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "C1":    {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "C2":    {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "C3":    {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "C4":    {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "C5":    {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}}
  }
}
```

Agregación global (`qa/gate_core.py:79-88`):
- `FALLA` (`exit_code = 1`) si al menos un criterio es `FALLA`;
- `INCONCLUSO` (`exit_code = 2`) si ningún criterio es `FALLA` y al menos uno es `INCONCLUSO`;
- `PASA` (`exit_code = 0`) **solo** si los seis criterios (`hello`, `C1`, `C2`, `C3`, `C4`, `C5`) son `PASA`.
