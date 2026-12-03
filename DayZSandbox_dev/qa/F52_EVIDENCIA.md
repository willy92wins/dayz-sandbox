# Contrato de evidencia de la partida F5.2 (GO real de la toma y desfase medido)

Contrato entre el runner de partida F5.2 (escribe la evidencia en disco) y el oráculo [`qa/f52_eval.py`](f52_eval.py) (la juzga sin efectos secundarios). Cubre los criterios en partida **P1 a P6** de `plans/2026-12-02-m1-f5-tomas-2-brief.md` (§2–§5 y §8) y la secuencia de tomas de `plans/2026-12-02-tanda-willy-f52.md` (T1–T3 para P1/P5, T4 para P2, T5 + negativos para P3, T6 para P6, T7 para P4).

Convenciones generales:
- Todos los ficheros JSON y JSONL van en UTF-8 con finales de línea LF (`\n`). En JSONL, exactamente un objeto JSON por línea (sin líneas corruptas ni claves secretas `peer_key`, `human_key`, `ai_key`).
- Todos los instantes `t_ms`, `t_req_ms`, `t_done_ms`, `t_press_ms`, `t_stop_ms` están en el **reloj monotónico del arnés en milisegundos** (`float`, mismo patrón que `qa/F4_EVIDENCIA.md:11` y `qa/live/EVIDENCIA.md:23`). Los tiempos internos del mod (`read.take.t_ms`, `read.take.dur_ms`, `skew.cam_lo_ms`, `skew.cam_hi_ms`, `skew.actors[*].lo_ms/hi_ms`, `tick_ms`) están en milisegundos enteros del reloj del motor de su proceso (`g_Game.GetTickTime() * 1000.0`).
- **Incertidumbre entre relojes (`clock_uncertainty_ms`, `U >= 0`):** en toda cota temporal que cruce un disparo del arnés/web/teclado con el reloj anclado de la sonda de cliente (P2, P3 y P6), el oráculo suma `U` **en contra de aprobar**:
  - `hi_ms = (t_all_back - t_origin_lo) + U < 1000.0` → **`pasa`**;
  - `lo_ms = (t_prev_not_back - t_origin_hi) - U >= 1000.0` → **`falla`**;
  - `lo_ms < 1000.0 <= hi_ms` (el intervalo cruza `1000 ms` por incertidumbre de reloj o hueco de muestreo) → **`inconcluso`**.
- **Regla de verdad real:** cuando existen a la vez el estado real del juego (sonda de cliente/servidor, `server_script.log`, lecturas de cable `take.read`/`take.skew`/`actor.observe`) y el resumen del producto (`GET /api/take`), **cuenta lo real del juego**. Además se comprueba coherencia con `GET /api/take`; si el producto contradice lo real, el criterio **falla**.
- **Aislamiento por `take_id`:** cada una de las 7 tomas (T1–T7) tiene su propio `take_id` único y no vacío, ejecutadas en orden estricto `T1 < T2 < T3 < T4 < T5 < T6 < T7`, con reaplicación previa de la escena (`scene.apply` distinto en cada toma por SOL-12, `DayZSandbox/scripts/5_Mission/DSBX_TakeServer.c:117-127,193-196`). Cualquier mezcla de `take_id` dentro de una toma o sus sondas hace ese criterio **`inconcluso`**.
- **Regla de ausencia:** falta de fichero, JSON/JSONL truncado o corrupto, precondición no demostrada o muestreo insuficiente → **`inconcluso`**, nunca **`pasa`**. Una violación probada produce **`falla`** con prioridad sobre **`inconcluso`**.
- Todo campo o emisor que no sale del código del producto se marca explícitamente `[ASSUMPTION]`.

---

## 0. Qué expone el código del producto y qué exige sonda QA `[ASSUMPTION]`

Auditoría sobre el código real del mod (sin modificar producto):

1. **`eAIBase.s_eAI_FTO` antes y después de cada toma (P5):**
   - **El mod de producto NO expone `s_eAI_FTO` antes ni después de una toma.** `DSBX_ExpansionEngine.TakePrepare` (`DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c:714-720`) guarda `m_SavedFto = eAIBase.s_eAI_FTO`, lo baja a `0` y anota `rec.m_TakeFto` (el valor *durante* la precarga, devuelto en `TakeMarks` como `q4[*].fto`, `DSBX_ExpEngine.c:908`). `RestoreTakeFto()` (`DSBX_ExpEngine.c:629-636`, invocado desde `Stop()`, `:640`) restaura `eAIBase.s_eAI_FTO = m_SavedFto`, pero ni `DSBX_ExpEngine.c` ni `DSBX_TakeServer.c` emiten un `Print` ni un campo de cable con el valor previo ni posterior de `s_eAI_FTO`.
   - **Consecuencia en el contrato:** P5 **no inventa ni exige** un campo obligatorio de `s_eAI_FTO` pre/post toma. P5 evalúa `q4_ok` sobre los 2 actores de Expansion en T1–T3 (y verifica que `q4` no está vacío). Si una sonda QA de servidor opcional aporta `fto_probe: {"before": int, "after": int}` en `T1..T3.json`, el evaluador comprueba `after == before` (falla si difieren); si se omite, anota `"fto_restoration": "not_exposed_by_mod"` y no impide `pasa`.

2. **T7 (P4 — hombre muerto cuando el backend ya está parado): origen de cada una de las tres comprobaciones sin backend:**
   Cuando el runner detiene el proceso del backend con T7 rodando, el bridge HTTP (`app/backend/bridge.py`) y `GET /api/take` (`app/backend/server.py:736-737`) dejan de existir. Las tres pruebas salen exclusivamente del cliente y del servidor del juego:
   - **(a) `parada:hombre_muerto` en el log del servidor del juego:**
     - El mod de producto ejecuta `DSBX_TakeServer.Tick` → `peer.IsLeaseExpired(now)` (`DayZSandbox/scripts/5_Mission/DSBX_TakeServer.c:670-677`, `DayZSandbox/scripts/3_Game/DSBX_Peer.c:389-396`) → `EndTake("parada", "hombre_muerto")` (`DSBX_TakeServer.c:74-140`), pero **`DSBX_TakeServer.c` no contiene ninguna llamada a `Print(...)`**. El producto sí escribe en `server_script.log` la expiración del lease de `DSBX_Peer.CheckLeaseTimeout`: `[DSBX] lease lost age_ms=<n> tick_ms=<m>` (`DSBX_Peer.c:915-916`).
     - **Emisor QA de servidor `[ASSUMPTION]`:** una sonda QA de solo lectura en `MissionServer.OnUpdate` (análogo servidor de `DSBX_QA_F4_Probe.c`) llama al método público ya existente `DSBX_TakeEngineRegistry.GetServer().ReadJson()` (`DSBX_TakeEngine.c:18`, `DSBX_TakeServer.c:411-449`) en cada transición de estado y periódicamente, escribiendo en `logs/server_script.log`:
       ```text
       [DSBX_QA_TAKE] kind=take tick_ms=<int> read=<JSON de ReadJson()>
       ```
       El oráculo lee directamente `logs/server_script.log` y exige tanto `[DSBX] lease lost` (producto) como `[DSBX_QA_TAKE] kind=take` con `take_id == T7.take_id` transitando de `rodando` a `state="parada", origin="hombre_muerto"`.
   - **(b) La cámara se suelta en el cliente:**
     - En el producto, la cámara se suelta por doble vía: recepción de `DSBX_RPC_TAKE_END(epoch, take_id, "parada", "hombre_muerto")` desde el servidor (`DSBX_TakeServer.c:135-139` → `DSBX_TakeClient.OnRpc`, `DSBX_TakeClient.c:146-171` → `ReleaseTakeCamera()` → `DSBX_CamClient.Stop()`, `DSBX_CamClient.c:236-265`) y hombre muerto local del peer cliente (`DSBX_TakeClient.c:243-248`).
     - **Origen sin backend:** la sonda QA de cliente (`qa/probe/DayZSandbox_QA_F4/scripts/5_Mission/DSBX_QA_F4_Probe.c:113-152,181-305`) escribe cada frame en `client_script.log` (`[DSBX_F4] kind=state`, `kind=frame`, `kind=hud`) sin depender del backend. El runner extrae las líneas de T7 a `takes/T7_probe.jsonl`, donde se verifica el paso real de cámara activa + vista alejada + control cortado + HUD oculto a cámara inactiva + control/HUD/vista de vuelta en el jugador.
   - **(c) El permiso de daño vuelve a su valor previo:**
     - En el producto, `DSBX_TakeServer.Arm` (`DSBX_TakeServer.c:327-332`) guarda `m_SavedAllowDamage = m_Director.GetAllowDamage()` y llama a `m_Director.SetAllowDamage(false)`, y `DSBX_TakeServer.EndTake` (`DSBX_TakeServer.c:130-134`) ejecuta `m_Director.SetAllowDamage(m_SavedAllowDamage)`. **El producto no registra `GetAllowDamage()` en ningún log ni en `take.read`.**
     - **Emisor QA de servidor `[ASSUMPTION]`:** la misma sonda QA de solo lectura en `MissionServer.OnUpdate` consulta `pb.GetAllowDamage()` sobre el jugador director (`pb.GetIdentity().GetId() == director_uid`) y escribe en `logs/server_script.log`:
       ```text
       [DSBX_QA_TAKE] kind=damage tick_ms=<int> uid=<director_uid> allow_damage=<0|1> take_id=<take_id> state=<state>
       ```
       Se requieren muestras con `take_id == T7.take_id` en tres fases: `state=preparada` (valor previo real, antes de `Arm`), `state=armada` o `rodando` (debe ser `allow_damage=0`, antitautología) y `state=parada` tras `parada:hombre_muerto` (debe coincidir exactamente con el valor previo).

3. **Sonda de cliente para control, HUD, vista, menú y chat (P2, P3, P6, P4):**
   - `DSBX_QA_F4_Probe.c` ya emite por frame `view`, `vdir`, `ppos`, `menu_open`, `menu_id` (`kind=state`, `:134-151`) y `read`, `hud_mask`, `aux_mask`, `hud_vis`, `qb_vis`, `ctrl`, `cam_id` (`kind=frame` en activo `:256-268`, y `kind=hud` en el primer frame inactivo y cada `<= 100 ms` / 10 frames `:274-299`).
   - **Nota sobre «cabeza del jugador» y `VIEW_PLAYER_MAX_DIST_M`:** `DSBX_QA_F4_Probe.c:148` emite `g_Game.GetPlayer().GetPosition()` (pies del jugador). Se reutiliza la constante exacta `VIEW_PLAYER_MAX_DIST_M = 5.0` m de `qa/f4_eval.py:169` (que ya cubre 1.ª persona a ~1,7 m sobre los pies y 3.ª persona hasta ~4 m con margen; `qa/F4_EVIDENCIA.md:446`).
   - **Chat abierto (P3 negativo `neg_chat_open`) `[ASSUMPTION]`:** `DSBX_TakeClient.IsMenuOrChatOpen()` (`DSBX_TakeClient.c:56-76`) comprueba `ui.GetMenu() != null` y `ui.IsMenuOpen(MENU_CHAT_INPUT)`. `DSBX_QA_F4_Probe.c:56-70` emite `menu_open` y `menu_id`, pero no emite `chat_open` explícito; la sonda de cliente para F5.2 añade `chat_open=0|1` desde `ui.IsMenuOpen(MENU_CHAT_INPUT)` (y el runner lo vuelca como `chat_open: bool` en `T5_neg_chat_probe.jsonl`). Además, dado que durante `rodando` el control del jugador está bloqueado con `INPUT_EXCLUDE_ALL` (`DSBX_CamClient.c:528,961`), el negativo con chat abierto puede ejecutarse con una toma en `preparada` o `armada` (donde `m_HasLoaded` ya es `true` en `DSBX_TakeClient.c:94,249` y el servidor acepta `TAKE_STOP_KEY` por SOL-04, `DSBX_TakeServer.c:638`) o en `rodando` si el chat se abre; en todos los casos exige una toma viva (`preparada|armada|rodando`).

---

## 1. Estructura de carpetas y `manifest.json`

Una corrida F5.2 deja una carpeta `<run_dir>` nueva y vacía con esta estructura:

```text
<run_dir>/
  manifest.json                  # §1 Procedencia, escena, relojes, lease_ms, probe_version y SHA-256 de PBOs
  takes/
    T1.json                      # §2 Toma 1 (P1 + P5): final natural, take.skew y GET /api/take
    T2.json                      # §2 Toma 2 (P1 + P5): final natural, take.skew y GET /api/take
    T3.json                      # §2 Toma 3 (P1 + P5): final natural, take.skew y GET /api/take (variacion 3 tomas)
    T4.json                      # §3 Toma 4 (P2): stop web a los 3 s, actores quietos y segundo stop inmediato
    T4_probe.jsonl               # §2.1 Sonda real de cliente durante T4 (pre-GO, activa y post-stop) [ASSUMPTION]
    T5.json                      # §4 Toma 5 (P3): tecla Fin a los 3 s + negativos (neg_chat_open y neg_no_take)
    T5_probe.jsonl               # §2.1 Sonda real de cliente durante T5 positiva [ASSUMPTION]
    T5_neg_chat_probe.jsonl      # §2.1 Sonda real de cliente durante el negativo con chat abierto [ASSUMPTION]
    T5_neg_notake_probe.jsonl    # §2.1 Sonda real de cliente durante el negativo sin toma [ASSUMPTION]
    T6.json                      # §5 Toma 6 (P6): final natural del camino
    T6_probe.jsonl               # §2.1 Sonda real de cliente durante T6 (pre-GO, activa y post-fin) [ASSUMPTION]
    T7.json                      # §6 Toma 7 (P4): parada del backend con toma rodando
    T7_probe.jsonl               # §2.1 Sonda real de cliente durante T7 (pre-GO, activa y tras hombre muerto) [ASSUMPTION]
  logs/
    server_script.log            # §6.1 Log real de script del servidor DayZ (leído directamente por P4)
    client_script.log            # Copia íntegra del script.log del cliente DayZ (respaldo auditable)
```

### `manifest.json`

Si falta, está corrupto, falta cualquier campo obligatorio, `git_dirty` es `true`, el build no es real (`diag`/`retail`), falta algún SHA-256 de PBO requerido, falta `probe_version`, faltan los mods requeridos o la escena no cumple 2 actores (`ONCE` + gesto certificado) y cámara de `>= 2` claves, **todos los criterios P1–P6 son `inconcluso`**.

```json
{
  "schema": "dsbx-f52-evidence/1",
  "git_head": "<40 hex>",
  "git_dirty": false,
  "build": "diag",
  "dayz_version": "1.30.164200",
  "probe_version": "dsbx-qa-f52/1",
  "pbo_sha256": {
    "core": "<64 hex>",
    "adapter": "<64 hex>",
    "qa_probe_client": "<64 hex>",
    "qa_probe_server": "<64 hex>"
  },
  "mods": {
    "server": "@CF;@Dabs Framework;@DayZ-Expansion-Core;@DayZ-Expansion-AI;@DayZSandbox;@DayZSandbox_Expansion;@DayZSandbox_QA_F52_Server",
    "client": "@CF;@Dabs Framework;@DayZ-Expansion-Core;@DayZ-Expansion-AI;@DayZSandbox;@DayZSandbox_QA_F4"
  },
  "lease_ms": 3000,
  "clock_uncertainty_ms": 25.0,
  "started_utc": "2026-12-02T20:00:00Z",
  "t0_ms": 0.0,
  "t0_wall": "20:00:00.000",
  "scene": {
    "doc_id": "d-7c19e2a4",
    "rev": 1,
    "cam_id": "cam-02",
    "cam_keys_n": 3,
    "cam_dur_ms": 6000,
    "actors": [
      {"actor_id": "act-01", "kind": "move", "behaviour": "ONCE"},
      {"actor_id": "act-02", "kind": "gesture", "emote": "EmoteNod"}
    ]
  }
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `schema` | `str`, exacto `"dsbx-f52-evidence/1"` | `[ASSUMPTION]` (patrón `qa/f4_eval.py:33`). |
| `git_head` | `str`, 40 hex (`HEAD` del worktree) | `qa/F4_EVIDENCIA.md:75`; `qa/live/EVIDENCIA.md:135`. |
| `git_dirty` | `bool` (`false` obligatorio) | `qa/F4_EVIDENCIA.md:76`; `qa/live/EVIDENCIA.md:90,136`. |
| `build` | `str`, `"diag"` \| `"retail"` (nunca `"fake"`) | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:160`; `app/backend/bridge.py:463`; `qa/f3_eval.py:54`. |
| `dayz_version` | `str` no vacío (build exacta de DayZ) | `qa/F4_EVIDENCIA.md:78`. |
| `probe_version` | `str` no vacío (versión/identificador de la sonda QA) | `[ASSUMPTION]` (exigido por procedencia de la sonda). |
| `pbo_sha256.core` | `str`, 64 hex (SHA-256 de `DayZSandbox.pbo`) | `qa/F4_EVIDENCIA.md:79`; `qa/F3_EVIDENCIA.md:75`. |
| `pbo_sha256.adapter` | `str`, 64 hex (SHA-256 de `DayZSandbox_Expansion.pbo`) | `qa/F3_EVIDENCIA.md:76`. |
| `pbo_sha256.qa_probe_client` | `str`, 64 hex (SHA-256 del PBO de sonda de cliente) | `[ASSUMPTION]` (`qa/probe/DayZSandbox_QA_F4/config.cpp:1-29`). |
| `pbo_sha256.qa_probe_server` | `str` (64 hex) \| `null` (SHA-256 del PBO de sonda de servidor, si se carga) | `[ASSUMPTION]`. Toda entrada adicional no nula en `pbo_sha256` debe ser 64 hex. |
| `mods.server` | `str` no vacío (`-mod=` del servidor; debe contener `dayzsandbox` y `dayzsandbox_expansion`) | `qa/F3_EVIDENCIA.md:77`; `qa/f4_eval.py:557-567`. |
| `mods.client` | `str` no vacío (`-mod=` del cliente; debe contener `dayzsandbox`) | `qa/F4_EVIDENCIA.md:82`; `qa/f4_eval.py:557-567`. |
| `lease_ms` | `int`, ms en `[1000, 60000]` (por defecto `3000`) | `DayZSandbox/scripts/3_Game/DSBX_Const.c:29`; `app/backend/bridge.py:87`. |
| `clock_uncertainty_ms` | `float >= 0.0`, cota superior de error entre relojes en ms (anclaje log↔arnés) | `[ASSUMPTION]`. Se suma en contra en P2, P3 y P6. |
| `started_utc` | `str` ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`) | `qa/gate_core.py:119-120`. |
| `t0_ms` | `float`, origen monotónico del arnés en ms | `qa/F4_EVIDENCIA.md:84`; `qa/live/EVIDENCIA.md:20-23`. |
| `t0_wall` | `str`, `"HH:MM:SS.mmm"` correspondiente a `t0_ms` | `qa/F4_EVIDENCIA.md:85`; `qa/live/EVIDENCIA.md:20-22`. |
| `scene.doc_id` | `str` no vacío, ID del documento de escena | `app/backend/take_live.py:366-368,420`. |
| `scene.rev` | `int >= 0`, revisión del documento | `app/backend/take_live.py:406,420`. |
| `scene.cam_id` | `str` no vacío, cámara de la toma | `app/backend/take_live.py:373-378,421`. |
| `scene.cam_keys_n` | `int >= 2` (cámara de 2 claves o más) | `app/backend/take_live.py:390-393`; brief §5 P1. |
| `scene.cam_dur_ms` | `int > 0`, duración total del camino de cámara en ms | `app/backend/take_live.py:401`; `DSBX_CamClient.c:493`. |
| `scene.actors` | `list` de exactamente 2 dicts con `actor_id` distinto: uno `{"actor_id", "kind": "move", "behaviour": "ONCE"}` y uno `{"actor_id", "kind": "gesture", "emote": <uno de los 8 certificados>}` | `DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c:172-183` (`EmoteNod`, `EmoteShake`, `EmoteShrug`, `EmoteClap`, `EmoteMove`, `EmoteDown`, `EmoteCome`, `EmoteTauntThink`). Nota: `app/backend/actor_wire.py:16` exige formato `^act-(0[1-9]|[1-9]\d+)$` en `actor.observe` (p. ej. `"act-01"`, `"act-02"`). |

---

## 2. Bloques comunes de toma y sonda de cliente

### 2.0 Bloques comunes dentro de `takes/T<k>.json`

Todas las tomas `T1..T7` comparten esta cabecera:

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `take_id` | `str` no vacío (`<= 64` bytes UTF-8), **único** en toda la corrida | `app/backend/take_live.py:41-43,403`; `DSBX_TakeServer.c:148,210`. |
| `doc_id` | `str`, debe coincidir con `manifest.scene.doc_id` | `app/backend/take_live.py:420`. |
| `rev` | `int`, debe coincidir con `manifest.scene.rev` | `app/backend/take_live.py:420`. |
| `cam_id` | `str`, debe coincidir con `manifest.scene.cam_id` | `app/backend/take_live.py:421`. |
| `scene_apply` | `{"op_id": str, "t_req_ms": float, "t_done_ms": float, "status": "observado"\|"done", "doc_id": str, "rev": int, "hash": str}` (`op_id` único por toma, `t_done_ms <= prepare.t_req_ms`) | `app/backend/server.py:854-860`; `app/backend/take_live.py:383-389`; `DSBX_TakeServer.c:117-127,193-196` (SOL-12: la generación se gasta al cerrar una toma y exige reaplicar antes de la siguiente). |
| `prepare` | `{"t_req_ms": float, "t_done_ms": float, "http_status": int}` (`POST /api/take/prepare`) | `app/backend/server.py:920-930`; `app/backend/take_live.py:365-431`. |
| `go` | `{"t_req_ms": float, "t_done_ms": float, "http_status": int}` (`POST /api/take/go`, con `t_req_ms >= prepare.t_done_ms`) | `app/backend/server.py:931-941`; `app/backend/take_live.py:433-444`. |
| `clock_uncertainty_ms` | `float >= 0.0` (opcional; si se especifica, el evaluador usa `max(manifest.clock_uncertainty_ms, take.clock_uncertainty_ms)`) | `[ASSUMPTION]`. |

### 2.1 Formato común de `takes/T<k>_probe.jsonl` `[ASSUMPTION]`

Cada línea une, por número de `frame`, la línea `kind=state` (`DSBX_QA_F4_Probe.c:134-151`) con la línea `kind=frame` (cámara activa, `:256-268`) o `kind=hud` (primer frame inactivo tras activa y cada `<= 100 ms` / 10 frames, `:274-299`), en orden no decreciente de `t_ms`:

```json
{
  "t_ms": 40020.0,
  "take_id": "tk-s1-4",
  "frame": 120,
  "tick_ms": 45120,
  "cam_active": 1,
  "cam_playing": 1,
  "cam_id": "cam-02",
  "cam_t_ms": 120,
  "cam_dur_ms": 6000,
  "hud_visible": false,
  "quickbar_visible": false,
  "hud_flags_mask": 391,
  "aux_vis_mask": 0,
  "control_disabled": true,
  "view_pos_m": [6154.0, 306.22, 7610.0],
  "view_dir": [0.469, -0.035, 0.882],
  "player_pos_m": [12968.0, 6.0, 8100.0],
  "menu_open": false,
  "menu_id": -1,
  "chat_open": false
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `t_ms` | `float`, ms monotónicos del arnés (orden no decreciente) | `[ASSUMPTION]` (`tick_ms` anclado al arnés; `qa/F4_EVIDENCIA.md:216,436`). |
| `take_id` | `str` \| `null` (debe coincidir con `T<k>.take_id` en tomas; `null` en `T5_neg_notake_probe.jsonl`) | `[ASSUMPTION]` (aislamiento de toma). |
| `frame` | `int >= 0`, contador de frame de la sonda | `DSBX_QA_F4_Probe.c:134,256,288`. |
| `tick_ms` | `int >= 0`, reloj del cliente `GetTickTime()*1000` (opcional si no se conserva; si existe debe ser int `>= 0`) | `DSBX_QA_F4_Probe.c:47-54,135,257,289`. |
| `cam_active` | `int` (`0` \| `1`) | `DSBX_CamClient.c:269,284`; `DSBX_QA_F4_Probe.c:191,258,297`. |
| `cam_playing` | `int` (`0` \| `1`, `0` si `cam_active == 0`) | `DSBX_CamClient.c:270,285-288`; `DSBX_QA_F4_Probe.c:258`. |
| `cam_id` | `str` (`""` si `cam_active == 0`, no vacío si `cam_active == 1`) | `DSBX_CamClient.c:271,289`; `DSBX_QA_F4_Probe.c:246,266,297`. |
| `cam_t_ms`, `cam_dur_ms` | `int >= 0`, ms internos de la cámara (`0` si `cam_active == 0`, `cam_t_ms <= cam_dur_ms`) | `DSBX_CamClient.c:272-273,290-291`; `DSBX_QA_F4_Probe.c:258`. |
| `hud_visible` | `bool` (`IsElementVisible(LHUD_PLAYER)` / máscara) | `DSBX_QA_F4_Probe.c:200-230,261,292`; `qa/F4_EVIDENCIA.md:334`. |
| `quickbar_visible` | `bool` (`IsElementVisible(QUICKBAR)` / máscara) | `DSBX_QA_F4_Probe.c:205-230,262,293`; `qa/F4_EVIDENCIA.md:335`. |
| `hud_flags_mask` | `int` en `0..4095` (`ReadHudFlagsMask()`, ocultación exige `(mask & 387) == 387`) | `DSBX_CamClient.c:4,1001-1063,1171-1175`; `DSBX_QA_F4_Probe.c:197,259,290`. |
| `aux_vis_mask` | `int` en `0..127` (`ReadAuxVisMask()`, ocultación exige `0`) | `DSBX_CamClient.c:69-76,1091-1115,1156`; `DSBX_QA_F4_Probe.c:198,260,291`. |
| `control_disabled` | `bool` (`MissionGameplay.IsControlDisabled()`) | `DSBX_CamClient.c:952-967`; `DSBX_QA_F4_Probe.c:236-239,263,294`. |
| `view_pos_m` | `[float, float, float]`, metros (`GetCurrentCameraPosition()`) | `DSBX_QA_F4_Probe.c:144`; `qa/F4_EVIDENCIA.md:437`. |
| `view_dir` | `[float, float, float]`, norma `> 1e-6` (`GetCurrentCameraDirection()`) | `DSBX_QA_F4_Probe.c:145`; `qa/F4_EVIDENCIA.md:438`. |
| `player_pos_m` | `[float, float, float]`, metros (`GetPlayer().GetPosition()`) | `DSBX_QA_F4_Probe.c:148`; `qa/F4_EVIDENCIA.md:439`. |
| `menu_open` | `bool` (`GetUIManager().GetMenu() != null`) | `DSBX_QA_F4_Probe.c:56-70,139,267,298`. |
| `menu_id` | `int` (`menu.GetID()` o `-1` sin menú) | `DSBX_QA_F4_Probe.c:59,66,69`. |
| `chat_open` | `bool` (opcional salvo en `T5_neg_chat_probe.jsonl` y `T5_neg_notake_probe.jsonl`, donde es obligatorio; `ui.IsMenuOpen(MENU_CHAT_INPUT)`) | `[ASSUMPTION]` (`DSBX_TakeClient.c:71`). |
| `probe_key_seen` | `bool` (opcional; `true` si la sonda observó `LocalPress("UADsbxTakeStop")` en ese frame) | `[ASSUMPTION]` (`DSBX_TakeClient.c:254`). |

---

## 3. `takes/T1.json`, `takes/T2.json`, `takes/T3.json` (criterios P1 y P5)

Tres tomas consecutivas que terminan solas con la misma escena `(doc_id, rev, cam_id)` reaplicada antes de cada una.

```json
{
  "take_id": "tk-s1-1",
  "doc_id": "d-7c19e2a4",
  "rev": 1,
  "cam_id": "cam-02",
  "scene_apply": {
    "op_id": "op-apply-1",
    "t_req_ms": 1000.0,
    "t_done_ms": 1200.0,
    "status": "observado",
    "doc_id": "d-7c19e2a4",
    "rev": 1,
    "hash": "<64 hex>"
  },
  "prepare": {"t_req_ms": 1300.0, "t_done_ms": 1450.0, "http_status": 200},
  "go": {"t_req_ms": 1600.0, "t_done_ms": 1630.0, "http_status": 200},
  "final_take_read": {
    "take": {
      "take_id": "tk-s1-1",
      "state": "terminada",
      "origin": "",
      "t_ms": 6000,
      "dur_ms": 6000,
      "bad": []
    }
  },
  "skew_read": {
    "skew": {
      "take_id": "tk-s1-1",
      "cam_lo_ms": 18,
      "cam_hi_ms": 31,
      "actors": [
        {"actor_id": "act-01", "kind": "move", "lo_ms": 88, "hi_ms": 95},
        {"actor_id": "act-02", "kind": "gesture", "lo_ms": 42, "hi_ms": 50}
      ],
      "q4": [
        {"actor_id": "act-01", "awake": 1, "fto": 0, "halt": 1},
        {"actor_id": "act-02", "awake": 1, "fto": 0, "halt": 1}
      ]
    }
  },
  "api_take": {
    "ok": true,
    "take": {
      "take_id": "tk-s1-1",
      "doc_id": "d-7c19e2a4",
      "rev": 1,
      "cam_id": "cam-02",
      "state": "terminada",
      "origin": null,
      "reason": null,
      "bad": [],
      "t_ms": 6000,
      "dur_ms": 6000,
      "desfase": {
        "estado": "medido",
        "actores": [
          {"actor_id": "act-01", "kind": "move", "lo_ms": 57, "hi_ms": 77},
          {"actor_id": "act-02", "kind": "gesture", "lo_ms": 11, "hi_ms": 32}
        ],
        "q4_ok": true
      },
      "variacion": null
    }
  }
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `final_take_read` | `dict`, lectura `take.read` del mod servidor (`valid_take_read`) | `DSBX_TakeServer.c:411-449`; `DSBX_Peer.c:1408-1411`; `app/backend/take_live.py:34-70`; `bridge.py:711`. |
| `skew_read` | `dict`, lectura cruda `take.skew` del mod servidor (`valid_skew_read`, tiempos en ms enteros desde `go_ms`) | `DSBX_TakeServer.c:451-567`; `DSBX_ExpEngine.c:890-911`; `DSBX_Peer.c:1412-1415`; `app/backend/take_skew.py:23-74`; `bridge.py:708-709`. |
| `api_take` | `dict`, respuesta de `GET /api/take` tras medirse `desfase` (y `variacion` en T3) | `app/backend/server.py:420-424,736-737`; `app/backend/take_live.py:108-121,149-175`. |
| `fto_probe` | Opcional `[ASSUMPTION]`: `{"before": int, "after": int}` (no requerido porque el producto no expone `s_eAI_FTO` pre/post) | `DSBX_ExpEngine.c:629-636,714-720` (sin emisor en el producto). |

**Reglas del oráculo:**
- **P1:**
  - T1, T2 y T3 distintas (`take_id` únicos, `scene_apply.op_id` únicos, ordenadas), con el mismo `(doc_id, rev, cam_id)` igual a `manifest.scene`.
  - Las tres terminan solas (`final_take_read.take.state == "terminada"`, `origin == ""`, `t_ms == dur_ms == scene.cam_dur_ms`). Si alguna no termina sola → `falla`.
  - El oráculo recalcula `delta_of(skew)`, `q4_ok(skew)` y `variation([d1, d2, d3])` desde los `skew_read` crudos (con la regla §4.3: si algún `q4_ok` es falso o incompleto, ningún actor da `pasa`).
  - Verifica coherencia exacta con `api_take.take.desfase` en T1–T3 y con `api_take.take.variacion` (`tomas == 3`) en T3; si el backend contradice el cálculo sobre `skew_read` → `falla`.
  - Sobre los 2 actores de la escena (`move` y `gesture`): si alguno sale `falla` (`lo > 100 ms`) → **`falla`**, anotando en `metrics.cause_attribution` la separación entre entrega (`cam_lo_ms`/`cam_hi_ms`) y Expansion (`a_lo_ms`/`a_hi_ms`) conforme a brief §5/§6; si alguno sale `inconcluso` → **`inconcluso`**; si los 2 salen `pasa` → **`pasa`**.
- **P5:**
  - En T1, T2 y T3, `skew_read.skew.q4` cubre ambos actores de Expansion de la escena (un `q4` vacío no aprueba: `inconcluso`) y cumple `awake == 1, fto == 0, halt == 1` (`q4_ok` cierto). Cualquier entrada incumplida → **`falla`**.
  - Coherencia con `api_take.take.desfase.q4_ok`.
  - Si el campo opcional `fto_probe` está presente y `after != before` → **`falla`**; si está ausente, no bloquea `pasa` y se registra `"fto_restoration": "not_exposed_by_mod"`.

---

## 4. `takes/T4.json` + `takes/T4_probe.jsonl` (criterio P2: stop por la web a los 3 s)

```json
{
  "take_id": "tk-s1-4",
  "doc_id": "d-7c19e2a4",
  "rev": 1,
  "cam_id": "cam-02",
  "scene_apply": { "...": "..." },
  "prepare": {"t_req_ms": 30000.0, "t_done_ms": 30150.0, "http_status": 200},
  "go": {"t_req_ms": 30300.0, "t_done_ms": 30330.0, "http_status": 200},
  "stop_op": {
    "t_req_ms": 33350.0,
    "t_done_ms": 33380.0,
    "http_status": 200,
    "response": {"ok": true}
  },
  "second_stop": {
    "t_req_ms": 33500.0,
    "t_done_ms": 33520.0,
    "http_status": 409,
    "response": {"ok": false, "code": "take_state", "pointer": "", "msg": "La toma no esta viva"},
    "after_take_read": {
      "take": {"take_id": "tk-s1-4", "state": "parada", "origin": "web", "t_ms": 3050, "dur_ms": 6000, "bad": []}
    },
    "after_api_take": { "...": "..." }
  },
  "final_take_read": {
    "take": {"take_id": "tk-s1-4", "state": "parada", "origin": "web", "t_ms": 3050, "dur_ms": 6000, "bad": []}
  },
  "api_take": { "...": "..." },
  "take_transitions": [
    {"t_ms": 30150.0, "take_id": "tk-s1-4", "state": "armada", "origin": null},
    {"t_ms": 30330.0, "take_id": "tk-s1-4", "state": "rodando", "origin": null},
    {"t_ms": 33420.0, "take_id": "tk-s1-4", "state": "parada", "origin": "web"}
  ],
  "actor_samples": [
    {
      "t_ms": 33700.0,
      "read": {
        "actors": [
          ["act-01", "SurvivorM_Mirek", 6155000, 305000, 7612000, 90000, [], -1, "idle", 48000],
          ["act-02", "SurvivorF_Linda", 6160000, 305000, 7615000, 180000, [], -1, "idle", 48000]
        ],
        "gestures": [["act-02", 0, "canceled", 47600, "stop"]]
      }
    }
  ]
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `stop_op` | `{"t_req_ms": float, "t_done_ms": float, "http_status": int, "response": dict}` (`POST /api/take/stop` enviado desde el cliente de la web) | `app/backend/server.py:942-952`; `app/backend/take_live.py:446-457`; `DSBX_TakeServer.c:401-409`. `t_req_ms` es el origen de la cota `< 1000 ms`. |
| `second_stop` | Segundo `POST /api/take/stop` inmediato (`0 <= t_req_ms - stop_op.t_req_ms <= 2000 ms`), con `http_status` (`200` si seguía viva o `409`/`take_state` si ya terminal), `response`, `after_take_read` (`valid_take_read`) y `after_api_take` | `app/backend/take_live.py:446-457`; `DSBX_TakeServer.c:74-79,401-409`. |
| `final_take_read`, `api_take` | Lectura real `take.read` y snapshot `GET /api/take` tras el primer stop | `DSBX_TakeServer.c:411-449`; `app/backend/take_live.py:108-121`. |
| `take_transitions` | Lista ordenada de transiciones de estado observadas para `T4.take_id` (`t_ms`, `take_id`, `state`, `origin`) | `[ASSUMPTION]` (del flujo SSE `/api/events` o muestreo `take.read`; acredita exactamente una transición terminal). |
| `actor_samples` | `list` de muestras `actor.observe` (`t_ms >= stop_op.t_done_ms`, `read` validado por `app/backend/actor_wire.py:106` `valid_actor_read`) durante `>= 2000 ms` tras el stop (hueco máximo `<= 1000 ms`) | `DSBX_ExpEngine.c:532-627,638-659`; `app/backend/server.py:878-884`; `app/backend/actor_wire.py:48-136`. |

**Reglas del oráculo (P2):**
1. **Ventana del stop:** `stop_op.t_req_ms - t_rolling_start_ms` en `[2500.0, 3500.0]` ms (si fuera → `inconcluso`).
2. **Estado `parada:web`:** `final_take_read.take` (y `api_take.take`) con `take_id == T4.take_id`, `state == "parada"`, `origin == "web"`, `t_ms < dur_ms`.
3. **Sonda real de cliente (`T4_probe.jsonl`):**
   - Línea base pre-GO (`cam_active == 0`, `menu_open == false`, `control_disabled == false`, vista a `<= VIEW_PLAYER_MAX_DIST_M = 5,0 m` del jugador).
   - Antitautología antes del stop: cámara activa (`cam_active == 1`), `control_disabled == true`, HUD y barra rápida ocultos (`hud_visible == false`, `quickbar_visible == false`, `(hud_flags_mask & 387) == 387`, `aux_vis_mask == 0`), y vista alejada (`> 5,0 m` del jugador). Una cámara inactiva no prueba nada (`inconcluso`).
   - Retorno de cámara inactiva, control (`false`), HUD idéntico a la línea base y vista a `<= 5,0 m` del jugador en `< 1000 ms` desde `stop_op.t_req_ms` con `U` sumada en contra (`hi_ms = (t_all_back - stop_op.t_req_ms) + U < 1000.0`), sin revertir después.
4. **Actores quietos (`actor_samples`):** al menos 2 muestras tras el stop abarcando `>= 2000 ms` (hueco `<= 1000 ms`); en ambos actores de escena, `mark_st == "idle"`, desplazamiento XZ desde la primera muestra post-stop `<= 0,5 m` (`ONCE_SETTLE_M`, `qa/f3_eval.py:91`) y ningún evento de gesto nuevo en `"requested"`/`"playing"` tras el stop.
5. **Segundo stop inmediato sin nueva transición:** `second_stop.after_take_read.take == final_take_read.take`, `http_status` en `{200, 409}` (con `code == "take_state"` si `409`), y en `take_transitions` exactamente una entrada en `parada` y ninguna transición posterior.

---

## 5. `takes/T5.json` + sondas (criterio P3: tecla Fin a los 3 s + negativos)

Contiene la toma positiva T5 (`T5_probe.jsonl`) y los dos negativos obligatorios: `neg_chat_open` (`T5_neg_chat_probe.jsonl`) y `neg_no_take` (`T5_neg_notake_probe.jsonl`).

```json
{
  "take_id": "tk-s1-5",
  "doc_id": "d-7c19e2a4",
  "rev": 1,
  "cam_id": "cam-02",
  "scene_apply": { "...": "..." },
  "prepare": {"t_req_ms": 50000.0, "t_done_ms": 50150.0, "http_status": 200},
  "go": {"t_req_ms": 50300.0, "t_done_ms": 50330.0, "http_status": 200},
  "key_press": {
    "t_press_ms": 53350.0,
    "key": "kEnd",
    "method": "win32_sendinput",
    "target_window": "DayZ",
    "window_focused": true
  },
  "final_take_read": {
    "take": {"take_id": "tk-s1-5", "state": "parada", "origin": "juego", "t_ms": 3040, "dur_ms": 6000, "bad": []}
  },
  "api_take": { "...": "..." },
  "neg_chat_open": {
    "take_id": "tk-s1-5",
    "key_press": {
      "t_press_ms": 50220.0,
      "key": "kEnd",
      "method": "win32_sendinput",
      "target_window": "DayZ",
      "window_focused": true
    },
    "before_take_read": {
      "take": {"take_id": "tk-s1-5", "state": "armada", "origin": "", "t_ms": 0, "dur_ms": 6000, "bad": []}
    },
    "after_take_read": {
      "take": {"take_id": "tk-s1-5", "state": "armada", "origin": "", "t_ms": 0, "dur_ms": 6000, "bad": []}
    },
    "before_cam_read": {
      "cam": {"active": 0, "playing": 0, "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0], "mode": "", "ground_mm": 0, "mark_seq": 0, "marks": []}
    },
    "after_cam_read": {
      "cam": {"active": 0, "playing": 0, "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0], "mode": "", "ground_mm": 0, "mark_seq": 0, "marks": []}
    },
    "t_after_ms": 50750.0
  },
  "neg_no_take": {
    "key_press": {
      "t_press_ms": 55500.0,
      "key": "kEnd",
      "method": "win32_sendinput",
      "target_window": "DayZ",
      "window_focused": true
    },
    "before_take_read": {
      "take": {"take_id": "tk-s1-5", "state": "parada", "origin": "juego", "t_ms": 3040, "dur_ms": 6000, "bad": []}
    },
    "after_take_read": {
      "take": {"take_id": "tk-s1-5", "state": "parada", "origin": "juego", "t_ms": 3040, "dur_ms": 6000, "bad": []}
    },
    "before_cam_read": {
      "cam": {"active": 0, "playing": 0, "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0], "mode": "", "ground_mm": 0, "mark_seq": 0, "marks": []}
    },
    "after_cam_read": {
      "cam": {"active": 0, "playing": 0, "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0], "mode": "", "ground_mm": 0, "mark_seq": 0, "marks": []}
    },
    "t_after_ms": 56100.0
  }
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `key_press` | `{"t_press_ms": float, "key": str, "method": str, "target_window": str, "window_focused": bool}` | `DayZSandbox/data/inputs.xml:41-43` (`UADsbxTakeStop` → `kEnd`); `DSBX_TakeClient.c:249-269`; `DSBX_TakeServer.c:623-650`. `t_press_ms` es el origen de `< 1000 ms`. |
| `neg_chat_open` | Negativo Fin con chat abierto sobre toma viva (`preparada\|armada\|rodando`), con `before/after_take_read` (`valid_take_read`), `before/after_cam_read` (`valid_cam_read`, `app/backend/camera_live.py:61-101`), `t_after_ms >= t_press_ms + 500.0` y sonda `takes/T5_neg_chat_probe.jsonl` | `DSBX_TakeClient.c:56-76,251`; `DSBX_TakeServer.c:638` (SOL-04 permite probarlo en `preparada`/`armada`, antes del GO de T5, sin chocar con `INPUT_EXCLUDE_ALL`). |
| `neg_no_take` | Negativo Fin sin toma viva (`state in ("ninguna", "terminada", "parada")`), con `before/after_take_read`, `before/after_cam_read`, `t_after_ms >= t_press_ms + 500.0` y sonda `takes/T5_neg_notake_probe.jsonl` | `DSBX_TakeClient.c:249` (`m_HasLoaded` falso). |

**Reglas del oráculo (P3):**
1. **Positiva (T5):** Fin pulsada en `[2500.0, 3500.0]` ms de toma rodando; `parada:juego` en `final_take_read` y `api_take`; en `T5_probe.jsonl`, línea base + antitautología activa + retorno de cámara inactiva, control, HUD y vista (`<= 5,0 m`) en `< 1000 ms` desde `key_press.t_press_ms` con `U` sumada en contra.
2. **Demostración de entrega de tecla en negativos:** cada negativo exige demostrar que la tecla llegó al juego: o bien la positiva T5 produjo `parada:juego` y el negativo usa exactamente la misma `key`, `method` y `target_window` con `window_focused == true`, o bien la sonda del negativo registra `probe_key_seen == true` en `±(250 + U)` ms de `t_press_ms`. Si no → **`inconcluso`** (`tecla_no_demostrada_en_juego`).
3. **`neg_chat_open`:** toma viva antes de la pulsación; muestras de `T5_neg_chat_probe.jsonl` que envuelven `t_press_ms` acreditan `chat_open == true`, `menu_open == true` y `menu_id >= 0` (si no → **`inconcluso`** `chat_no_acreditado_abierto`); tras `>= 500 ms`, ni el estado de la toma ni la cámara cambian (si pasa a `parada` o cambia la cámara → **`falla`**).
4. **`neg_no_take`:** sin toma viva antes de la pulsación; muestras de `T5_neg_notake_probe.jsonl` en torno a `t_press_ms` con `menu_open == false` y `chat_open == false`; tras `>= 500 ms`, `after_take_read.take == before_take_read.take`, `after_cam_read.cam == before_cam_read.cam` y `cam_active` intacto en la sonda (cualquier cambio → **`falla`**).

---

## 6. `takes/T6.json` + `takes/T6_probe.jsonl` (criterio P6: final natural)

Misma cabecera común (§2.0) más `final_take_read` (`valid_take_read`) y `api_take`.

**Reglas del oráculo (P6):**
1. `final_take_read.take` (y `api_take.take`) con `take_id == T6.take_id`, `state == "terminada"`, `origin == ""`, `t_ms == dur_ms == manifest.scene.cam_dur_ms` (si no → `falla`).
2. En `T6_probe.jsonl`:
   - Línea base pre-GO válida (`cam_active == 0`, `control_disabled == false`, vista a `<= 5,0 m`).
   - Antitautología activa: `cam_active == 1`, `control_disabled == true`, HUD oculto, vista alejada (`> 5,0 m`), ninguna muestra activa con `cam_playing == 0` (si la hay → `falla` `camara_no_se_solto_al_acabar`), y el último frame activo llega a `<= 500 ms` del final del camino (`cam_dur_ms - last_cam_t_ms <= 500`, `DSBX_CamClient.c:377-382`, SOL-05 en `DSBX_TakeClient.c:155-162`).
   - Transición `[t_last_active, t_first_inactive]` de `cam_active == 1` a `cam_active == 0` sin reactivación posterior.
   - Control (`false`), HUD (`== pre_hud`) y vista (`<= 5,0 m`) de vuelta y estables en `< 1000 ms` desde el final del camino, con incertidumbre del intervalo y de reloj sumada en contra: `hi_ms = (t_all_back - t_last_active) + U < 1000.0` → **`pasa`**; `lo_ms = (t_prev_not_back - t_first_inactive) - U >= 1000.0` → **`falla`**; intermedio → **`inconcluso`**.

---

## 7. `takes/T7.json` + `takes/T7_probe.jsonl` + `logs/server_script.log` (criterio P4: hombre muerto)

```json
{
  "take_id": "tk-s1-7",
  "doc_id": "d-7c19e2a4",
  "rev": 1,
  "cam_id": "cam-02",
  "director_uid": "76561198000000001",
  "scene_apply": { "...": "..." },
  "prepare": {"t_req_ms": 90000.0, "t_done_ms": 90150.0, "http_status": 200},
  "go": {"t_req_ms": 90300.0, "t_done_ms": 90330.0, "http_status": 200},
  "backend_stop": {
    "t_stop_ms": 91300.0,
    "exit_confirmed": true
  },
  "log_anchor": {
    "t_ms": 90000.0,
    "wall": "20:01:30.000"
  }
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `director_uid` | `str` no vacío (`PlayerIdentity.GetId()` del director) | `DSBX_TakeServer.c:281,594,630`. |
| `backend_stop` | `{"t_stop_ms": float, "exit_confirmed": bool}` (instante en que el runner detiene el backend con T7 rodando) | `[ASSUMPTION]`. Debe ser `t_stop_ms > t_rolling_start_ms` y `exit_confirmed == true`. |
| `log_anchor` | Opcional `{"t_ms": float, "wall": "HH:MM:SS.mmm"}` para situar marcas de pared de `server_script.log` (respaldo: `manifest.t0_ms` / `t0_wall`) | `qa/live/EVIDENCIA.md:29,57-58`. |

### 7.1 Líneas leídas directamente de `logs/server_script.log`

El oráculo lee `logs/server_script.log` en crudo (UTF-8, `errors="replace"`), aceptando prefijo opcional de hora de pared DayZ `HH:MM:SS.mmm`:

1. **Expiración de lease del producto** (`DayZSandbox/scripts/3_Game/DSBX_Peer.c:915`):
   ```text
   [DSBX] lease lost age_ms=<int> tick_ms=<int>
   ```
2. **Estado real de la toma en el servidor** (`[ASSUMPTION]`, sonda QA de servidor llamando a `DSBX_TakeServer.ReadJson()`, `DSBX_TakeServer.c:411-449`):
   ```text
   [DSBX_QA_TAKE] kind=take tick_ms=<int> read={"take":{"take_id":"tk-s1-7","state":"parada","origin":"hombre_muerto","t_ms":3950,"dur_ms":6000,"bad":[]}}
   ```
   (`read` se valida con `app/backend/take_live.py:34` `valid_take_read` y se filtra estrictamente por `take_id == T7.take_id`).
3. **Permiso de daño real del director en el servidor** (`[ASSUMPTION]`, sonda QA de servidor llamando a `PlayerBase.GetAllowDamage()`, `DSBX_TakeServer.c:130-134,327-332`):
   ```text
   [DSBX_QA_TAKE] kind=damage tick_ms=<int> uid=<director_uid> allow_damage=<0|1> take_id=tk-s1-7 state=<preparada|armada|rodando|parada>
   ```

**Reglas del oráculo (P4):**
1. **`server_deadman` (de `logs/server_script.log`):** muestra `kind=take` con `take_id == T7.take_id` en `rodando`; después `[DSBX] lease lost` con `age_ms >= manifest.lease_ms` (y, si lleva hora de pared, `>= backend_stop.t_stop_ms - U`); después `kind=take` para `T7.take_id` con `state == "parada"`, `origin == "hombre_muerto"` y `t_ms < dur_ms`. Si termina en `terminada`, si el origen no es `hombre_muerto` o si sigue `rodando` `>= 1000 ms` tras `lease lost` → **`falla`**; si faltan líneas o el log está ausente → **`inconcluso`**.
2. **`client_release` (de `takes/T7_probe.jsonl`):** línea base válida; antitautología activa antes de `backend_stop.t_stop_ms` (`cam_active == 1`, `control_disabled == true`, HUD oculto, vista `> 5,0 m`); tras `backend_stop.t_stop_ms`, la cámara se suelta (`cam_active == 0`) y control, HUD y vista (`<= 5,0 m`) vuelven y se mantienen dentro de `lease_ms + 2000 ms + U` (y antes del final natural `cam_dur_ms - 250 ms` para no confundirlo con fin natural). Si no suelta o revierte → **`falla`**; si faltan datos → **`inconcluso`**.
3. **`damage_restore` (de `logs/server_script.log`):** para `uid == T7.director_uid` y `take_id == T7.take_id`: muestra `before` (`state == "preparada"`), muestra `during` (`state in ("armada", "rodando")`, debe tener `allow_damage == 0`; si es `1` → **`falla`** `dano_no_desactivado_en_arm`) y muestra `after` (`state == "parada"` tras `parada:hombre_muerto`, debe cumplir `allow_damage == before`; si difiere → **`falla`** `permiso_dano_no_restaurado`, detectando también un `SetAllowDamage(true)` ciego si `before` era `0`).

---

## 8. Veredicto de `evaluate(run_dir)` y códigos de salida

`qa/f52_eval.py` expone `evaluate(run_dir) -> dict` sin efectos secundarios y CLI (`python qa/f52_eval.py <run_dir> [--out verdict.json]`):

```json
{
  "schema": "dsbx-f52-verdict/1",
  "verdict": "pasa|falla|inconcluso",
  "exit_code": 0,
  "criteria": {
    "P1": {"verdict": "pasa|falla|inconcluso", "reason": null, "metrics": {}},
    "P2": {"verdict": "pasa|falla|inconcluso", "reason": null, "metrics": {}},
    "P3": {"verdict": "pasa|falla|inconcluso", "reason": null, "metrics": {}},
    "P4": {"verdict": "pasa|falla|inconcluso", "reason": null, "metrics": {}},
    "P5": {"verdict": "pasa|falla|inconcluso", "reason": null, "metrics": {}},
    "P6": {"verdict": "pasa|falla|inconcluso", "reason": null, "metrics": {}}
  }
}
```

Agregación y salida del proceso:
- **`exit_code = 0`** (`verdict = "pasa"`): **solo** si `P1` a `P6` son todos `"pasa"`.
- **`exit_code = 1`** (`verdict = "falla"`): si al menos uno de `P1` a `P6` es `"falla"`.
- **`exit_code = 2`** (`verdict = "inconcluso"`): si ninguno es `"falla"` y al menos uno es `"inconcluso"`.
