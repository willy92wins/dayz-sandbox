# Contrato de evidencia de la partida F4 §7 (cámara del cliente)

Contrato entre el runner de partida F4 (escribe la evidencia en disco) y el oráculo [`qa/f4_eval.py`](f4_eval.py) (la juzga sin efectos secundarios). Cubre §7 y §10 de `plans/2026-11-28-m1-f4-camara-1-brief.md` (v0.1a, líneas 162-164 y 184-189; cambio de producto decidido por Guillermo el 2026-12-02, commit `d0b5277`, verificación de retorno de la vista del motor en ronda 3 y regla acotada de lag del primer frame en ronda 4):

> §7: «Compilar en DayZDiag. Después, en partida: `play` de `cam-02` muestreado por frame frente a la expectativa analítica de §4.2 (< 0,5 m y < 0,5°), fin entre 6,0 y 6,3 s, `cam-01` con la pose leída a < 0,05 m y < 0,5° con D1 aplicada, HUD y barra rápida ocultos de principio a fin, y `stop` que devuelve el control en < 1 s con el HUD de antes. Los negativos son `busy` y `bad_args` sin efecto.»
>
> §10 (ronda 2, 2026-12-02): al acabar un camino con duración (`cam-02`), `DSBX_CamClient.Tick` llama a `Stop()` (`DSBX_CamClient.c:289-295`): la cámara se suelta sola y devuelve control, HUD y barra rápida; la lectura pasa de `active=1, playing=1` a inactiva (`active=0, playing=0, cam_id="", t_ms=0, dur_ms=0`, pose cero). Una cámara de una sola clave (`cam-01`) sigue activa hasta `stop`. Con la cámara activa, `ReassertWhileActive()` repone corte de control y HUD oculto en cada `Tick` (`DSBX_CamClient.c:281-284,665-680`).

Convenciones generales:
- Todos los ficheros JSON y JSONL van en UTF-8, con finales de línea LF (`\n`), y en JSONL exactamente un objeto JSON por línea (sin líneas corruptas ni claves secretas `peer_key`, `human_key`, `ai_key`).
- Todos los instantes `t_ms`, `t_req_ms`, `t_done_ms`, `t_start_ms` de nivel superior usan el **mismo reloj monotónico del arnés en milisegundos** (`float`, mismo criterio que `qa/live/EVIDENCIA.md:23` y `qa/F3_EVIDENCIA.md:80`). El tiempo de reproducción de la cámara `read.cam.t_ms` y `read.cam.dur_ms` es el reloj interno `m_T`/`m_Dur` de `DSBX_CamClient` en ms enteros (`DSBX_CamClient.c:221-222`).
- Todos los campos documentados llevan su origen `path:line` en el repositorio. Todo dato que no dispone de emisor en el código del producto se marca explícitamente `[ASSUMPTION]` (aportado por el runner / sonda QA de cliente `qa/probe/DayZSandbox_QA_F4/scripts/5_Mission/DSBX_QA_F4_Probe.c`).
- **Regla de ausencia:** falta de fichero, campo obligatorio corrupto o muestreo insuficiente = `INCONCLUSO`, nunca `PASA`. Una violación ya observada (desvío `>= 0,5 m`, HUD visible con cámara activa, cámara que no se suelta tras `cam-02`, control devuelto tarde, etc.) produce `FALLA` aunque la cobertura posterior sea incompleta.

---

## 0. Nota sobre el muestreo por frame y emisores de la sonda QA `[ASSUMPTION]`

En el código del producto (commit `d0b5277`):
1. **No existe emisor por frame en `DSBX_CamClient.c`.** `DSBX_CamClient.Tick(float timeslice)` (`DayZSandbox/scripts/5_Mission/DSBX_CamClient.c:274-297`, llamado desde `MissionGameplay.OnUpdate` en `DayZSandbox/scripts/5_Mission/DSBX_Mission.c:66-74`) gestiona `m_PendingRelease`, llama a `ReassertWhileActive()`, avanza `m_T`, llama a `Stop()` cuando `m_T >= m_Dur` o a `ApplyAt(m_T)`, sin escribir log por frame. Por su parte, `camera.read` a través del bridge HTTP (`server.py:872-873`, `camera_live.py:175-190`, `bridge.py:548-604`, `DSBX_Peer.c:1272-1277`) solo admite una orden en vuelo a la vez (`camera_live.py:178-179`), de modo que su tasa efectiva está limitada por el ciclo poll/result (~5-20 Hz), no por el frame rate del cliente.
   - **Emisor QA `[ASSUMPTION]`:** la sonda QA de cliente (`qa/probe/DayZSandbox_QA_F4/scripts/5_Mission/DSBX_QA_F4_Probe.c:156-263`) invoca `DSBX_CamEngineRegistry.Get().ReadJson()` (`DSBX_CamEngine.c:13`, `DSBX_CamClient.c:200-272`) en `OnUpdate`: emite `kind=frame` cada frame mientras `active == 1` (`DSBX_QA_F4_Probe.c:227-243`) y `kind=hud` cada 10 frames sin cámara activa (`cam_active=0`, `DSBX_QA_F4_Probe.c:244-258`) con control, HUD y barra rápida reales. El campo `source` (`"client_frame_log"`, `"client_hud_log"` o `"camera_read"`) declara la procedencia real de cada muestra en `cam02_samples.jsonl`.
2. **No existe emisor de HUD ni barra rápida en `ReadJson()`.** `DSBX_CamClient` manipula `IngameHudVisibility` (`ReadHudFlagsMask`/`ApplyHudFlagsMask`, `DSBX_CamClient.c:486-574`) y los 7 widgets auxiliares (`ReadAuxVisMask`/`ApplyAuxVisMask`, `DSBX_CamClient.c:38-45,576-624`), pero no los expone en `ReadJson()`. La sonda QA aporta esas lecturas (tanto con cámara activa `kind=frame` como inactiva `kind=hud`, incluyendo antes de `cam-02`, tras la suelta de `cam-02` y tras `stop`) en `hud_samples.jsonl` (§5) y en `stop_restore.json` (§6) `[ASSUMPTION]`.
3. **No existe emisor del estado de control del jugador en `ReadJson()`.** `DSBX_CamClient.SetPlayerControlDisabled` (`DSBX_CamClient.c:437-452`) llama a `PlayerControlDisable(INPUT_EXCLUDE_ALL)` y `PlayerControlEnable(true)` sobre `MissionGameplay` (diferido vía `m_PendingRelease` si hay un menú abierto, `DSBX_CamClient.c:182-189,276-280`), sin telemetría propia. La sonda QA lee `MissionGameplay.IsControlDisabled()` (`DSBX_QA_F4_Probe.c:205-219`) tanto en `kind=frame` como en `kind=hud` y el runner lo deja en `hud_samples.jsonl` (§5, campo `control_disabled`) y en `stop_restore.json` (§6) `[ASSUMPTION]`.
4. **No existe emisor de `SurfaceY(x, z)` para D1.** `DSBX_CamClient.Play` aplica `g_Game.SurfaceY(xm, zm) + ym` (`DSBX_CamClient.c:125-129`), pero no devuelve `SurfaceY` en `ReadJson()`. La sonda QA consulta `g_Game.SurfaceY(x, z)` (`DSBX_QA_F4_Probe.c:83-105`) en las coordenadas de las claves de `cam-01` y `cam-02` y el runner las deja en `surface_y.json` (§2) `[ASSUMPTION]`.
5. **No existe emisor de vista del motor con cámara inactiva en `ReadJson()`.** Cuando `m_Active == false`, `DSBX_CamClient.ReadJson()` devuelve `ZERO_CAM` sin leer `g_Game.GetCurrentCameraPosition()` (`DSBX_CamClient.c:200-272`). En la partida real del 2026-12-02 17:42 (commit `d0b5277`), al soltar `cam-02` o parar `cam-01` volvían el control y el HUD, pero la vista del motor quedaba enganchada en la última pose de la cámara (~6858-6939 m del jugador sin menú abierto; `DSBX_CamClient.ReturnViewToPlayer` en `DSBX_CamClient.c:312-336`). La sonda QA (`DSBX_QA_F4_Probe.c:107-154`, `EmitState`) ya emite en cada frame `view=x,y,z` (`g_Game.GetCurrentCameraPosition()`), `vdir=x,y,z` (`g_Game.GetCurrentCameraDirection()`), `ppos=x,y,z` (`g_Game.GetPlayer().GetPosition()`) y `menu_open=0|1` en las líneas `kind=state`, que el runner vuelca en `view_samples.jsonl` (§6.1) `[ASSUMPTION]`.

---

## 1. Estructura de carpetas y `manifest.json`

Una corrida F4 deja una carpeta `<run_dir>` nueva y vacía con 10 ficheros:

```text
<run_dir>/
  manifest.json         # §1 Procedencia (git_head, git_dirty, build="diag", dayz_version, SHA de PBO, -mod= servidor y cliente)
  surface_y.json        # §2 SurfaceY(x, z) en el cliente para D1 (cam-01 y cam-02) [ASSUMPTION]
  cam02_play.json       # §3.1 Respuesta bridge/API de camera.play para cam-02 y t_start_ms
  cam02_samples.jsonl   # §3.2 Muestras por frame de cam-02 (active=1, playing=1) hasta la primera lectura inactiva (active=0) [ASSUMPTION]
  cam01_play.json       # §4 Respuesta bridge/API de camera.play y camera.read para cam-01
  hud_samples.jsonl     # §5 Estado real del HUD, barra rápida y control con cámara activa (cam_active=1) e inactiva (cam_active=0: pre-play y post-fin de cam-02) [ASSUMPTION]
  stop_restore.json     # §6 HUD pre-play, control desactivado, camera.stop, retorno de control y HUD post-stop [ASSUMPTION HUD/control]
  view_samples.jsonl    # §6.1 Vista real del motor (GetCurrentCameraPosition/Direction), posición del jugador y menu_open por frame [ASSUMPTION]
  neg_busy.json         # §7.1 Negativo busy con camino en curso (before_read, attempt_op, after_read)
  neg_bad_args.jsonl    # §7.2 Negativo(s) bad_args sin efecto (≥ 1 ensayo: before_read, attempt_op, after_read)
```

### `manifest.json`

Si falta, está corrupto, le falta un campo obligatorio, `git_dirty` es `true`, `build != "diag"` o falta `DayZSandbox` en `-mod=` de servidor o cliente, **todos los criterios pasan a `INCONCLUSO`**.

```json
{
  "schema": "dsbx-f4-evidence/1",
  "git_head": "<40 hex>",
  "git_dirty": false,
  "build": "diag",
  "dayz_version": "1.30.164200",
  "pbo_sha256": {
    "core": "<64 hex>",
    "qa_probe": "<64 hex o null>"
  },
  "mods": {
    "server": "@DayZSandbox",
    "client": "@DayZSandbox;@DayZSandbox_QA"
  },
  "started_utc": "2026-12-02T00:00:00Z",
  "t0_ms": 0.0,
  "t0_wall": "00:00:00.000"
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `schema` | `str`, valor exacto `"dsbx-f4-evidence/1"` | `[ASSUMPTION]` (patrón `qa/f3_eval.py:44`, `qa/gate_core.py:13`). |
| `git_head` | `str`, 40 hex (`HEAD` del worktree) | `qa/live/EVIDENCIA.md:135`; `qa/F3_EVIDENCIA.md:72`. |
| `git_dirty` | `bool` (`false` requerido para evaluar) | `qa/live/EVIDENCIA.md:90,136`; `qa/F3_EVIDENCIA.md:73`. |
| `build` | `str`, valor exacto `"diag"` para F4 §7 | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:160`; `app/backend/bridge.py:463`; brief §7 (`plans/2026-11-28-m1-f4-camara-1-brief.md:164`: «Compilar en DayZDiag»). |
| `dayz_version` | `str` no vacío (versión/build concreta de DayZDiag, p. ej. del RPT o ejecutable) | `[ASSUMPTION]` (patrón `qa/live/EVIDENCIA.md:18`). |
| `pbo_sha256.core` | `str`, 64 hex (SHA-256 de `DayZSandbox.pbo`) | `[ASSUMPTION]` (mismo patrón que `qa/F3_EVIDENCIA.md:75`). |
| `pbo_sha256.qa_probe` | `str` (64 hex) \| `null` (SHA-256 del PBO auxiliar QA si se carga en cliente) | `[ASSUMPTION]`. |
| `mods.server` | `str` no vacío, argumento `-mod=` del servidor (debe incluir `DayZSandbox`, sin distinguir mayúsculas ni prefijo `@`) | `[ASSUMPTION]` (patrón `qa/F3_EVIDENCIA.md:77`). |
| `mods.client` | `str` no vacío, argumento `-mod=` del cliente (debe incluir `DayZSandbox`, sin distinguir mayúsculas ni prefijo `@`) | `[ASSUMPTION]`. |
| `started_utc` | `str` ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`) | `qa/gate_core.py:119-120`. |
| `t0_ms` | `float`, origen monotónico del arnés en ms | `qa/live/EVIDENCIA.md:20-23`. |
| `t0_wall` | `str`, hora local de pared `"HH:MM:SS.mmm"` correspondiente a `t0_ms` | `qa/live/EVIDENCIA.md:20-22`. |

---

## 2. `surface_y.json` (terreno para D1) `[ASSUMPTION]`

Alturas de terreno `g_Game.SurfaceY(x, z)` leídas en el cliente para cada clave de `cam-01` y `cam-02` de `fixtures/escena-basica-cine.json:85-100`. Permite al oráculo calcular `y_abs = SurfaceY(x, z) + y` exactamente como hace `DSBX_CamClient.Play` (`DayZSandbox/scripts/5_Mission/DSBX_CamClient.c:121-125`; brief §2 D1, línea 19).

```json
{
  "map": "chernarusplus",
  "cam-01": [
    {"k": 0, "x_m": 6110.0, "z_m": 7580.0, "surface_y_m": 312.45}
  ],
  "cam-02": [
    {"k": 0, "x_m": 6154.0, "z_m": 7610.0, "surface_y_m": 304.12},
    {"k": 1, "x_m": 6168.0, "z_m": 7614.0, "surface_y_m": 305.80},
    {"k": 2, "x_m": 6182.0, "z_m": 7620.0, "surface_y_m": 307.05}
  ]
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `map` | `str`, `"chernarusplus"` | `fixtures/escena-basica-cine.json:5`; `DSBX_Wire.c:178`. |
| `cam-01` | `list` de longitud 1 (`k = 0`) | `fixtures/escena-basica-cine.json:85-91`. |
| `cam-02` | `list` de longitud 3 (`k = 0, 1, 2`) | `fixtures/escena-basica-cine.json:92-100`. |
| `k` | `int`, índice de clave (`0..N-1`) | `DSBX_CamClient.c:115-116`. |
| `x_m`, `z_m` | `float`, metros (deben coincidir con la clave `k` de la fixture a `<= 1e-3 m`) | `fixtures/escena-basica-cine.json:89,96-98`; `DSBX_CamClient.c:118,120`. |
| `surface_y_m` | `float` finito en `[-1000.0, 10000.0]`, metros (valor de `g_Game.SurfaceY(x_m, z_m)`) | `[ASSUMPTION]` (usado en `DSBX_CamClient.c:124`, sin emisor propio en el producto). |

---

## 3. Formato común de lectura de cámara (`read`) y criterios `cam02_path` / `cam02_end`

### 3.0 Forma canónica de `read` (§3.3 del brief)

Toda orden `camera.play`, `camera.stop` o `camera.read` terminada en `done` devuelve el objeto `read` serializado por `DSBX_CamClient.ReadJson()` (`DSBX_CamClient.c:187-259`, despachado en `DSBX_Peer.c:1244-1277`) y validado por `app/backend/camera_live.py:21-55` (`valid_cam_read`) antes de entrar en `bridge.py:686-689,721-727`:

```json
{
  "cam": {
    "active": 1,
    "playing": 1,
    "cam_id": "cam-02",
    "t_ms": 0,
    "dur_ms": 6000,
    "pose": [6154000, 306220, 7610000, 28000, -2000, 42000]
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `cam.active` | `int` (`0` \| `1`, nunca `bool`) | `DSBX_CamClient.c:189,200-202,247`; `camera_live.py:28-30`. |
| `cam.playing` | `int` (`0` \| `1`, exige `active == 1`) | `DSBX_CamClient.c:190,203-206,248`; `camera_live.py:28-32`. |
| `cam.cam_id` | `str` (`<= 40` bytes UTF-8; `""` si `active == 0`, no vacío si `active == 1`) | `DSBX_CamClient.c:191,207,246,249`; `camera_live.py:33-35,44-48`. |
| `cam.t_ms` | `int`, ms enteros `(int)Math.Round(m_T)` (`0 <= t_ms <= dur_ms`; `0` si `active == 0`) | `DSBX_CamClient.c:192,208,250`; `camera_live.py:36-38,45`. |
| `cam.dur_ms` | `int`, ms enteros `(int)Math.Round(m_Dur)` (`>= 0`; `0` si `active == 0`) | `DSBX_CamClient.c:193,209,251`; `camera_live.py:36-38,45`. |
| `cam.pose` | `list[int]` de 6 enteros: `[x_mm, y_mm, z_mm, yaw_mdeg, pitch_mdeg, fov_mdeg]` (todos `0` si `active == 0`) | `DSBX_CamClient.c:212-243,252-257`; `camera_live.py:39-55`; `scene_plan.py:90-92` (`MAX_XZ_MM`, `MAX_Y_MM`). |
| `pose[0..2]` (`x_mm, y_mm, z_mm`) | `int`, mm absolutos (`y_mm` incluye `SurfaceY`, D1), `Round(pos * 1000)` | `DSBX_CamClient.c:124,212,215-217`; `camera_live.py:52-54`. |
| `pose[3]` (`yaw_mdeg`) | `int`, milésimas de grado en `[0, 360000)`, `Atan2(dir[0], dir[2])` | `DSBX_CamClient.c:213,218-231`; `camera_live.py:49`. |
| `pose[4]` (`pitch_mdeg`) | `int`, milésimas de grado en `[-90000, 90000]`, `Asin(dir[1])` | `DSBX_CamClient.c:213,232-242`; `camera_live.py:50`. |
| `pose[5]` (`fov_mdeg`) | `int`, milésimas de grado en `(0, 180000)`, `Camera.GetCurrentFOV() * RAD2DEG * 1000` | `DSBX_CamClient.c:214,243`; `camera_live.py:51`. |

### 3.1 `cam02_play.json`

Resultado de la orden `camera.play` de `cam-02` enviada por `POST /api/camera/play` (`server.py:853-866`, `camera_live.py:192-229`, `bridge.py:231-263,638-727`, `DSBX_Peer.c:1244-1257`, `DSBX_Messages.c:63-71`).

```json
{
  "t_req_ms": 10000.0,
  "t_start_ms": 10020.0,
  "t_done_ms": 10045.0,
  "op_id": "rd-1",
  "verb": "camera.play",
  "doc_id": "d-7c19e2a4",
  "cam_id": "cam-02",
  "args": {
    "f2": 1,
    "cam_id": "cam-02",
    "c_t_ms": [0, 3000, 6000],
    "c_x_mm": [6154000, 6168000, 6182000],
    "c_y_mm": [2100, 2400, 1900],
    "c_z_mm": [7610000, 7614000, 7620000],
    "c_yaw_mdeg": [28000, 8000, 348000],
    "c_pitch_mdeg": [-2000, -3000, -1000],
    "c_fov_mdeg": [42000, 36000, 30000],
    "c_focus_mm": [24000, 16000, 12000]
  },
  "status": "done",
  "reason": null,
  "read": {
    "cam": {
      "active": 1,
      "playing": 1,
      "cam_id": "cam-02",
      "t_ms": 0,
      "dur_ms": 6000,
      "pose": [6154000, 306220, 7610000, 28000, -2000, 42000]
    }
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `t_req_ms` | `float`, ms monotónicos del arnés al enviar `POST /api/camera/play` | `[ASSUMPTION]` (patrón `qa/live/EVIDENCIA.md:156`). |
| `t_start_ms` | `float`, ms monotónicos del arnés cuando `cam-02` inicia reproducción (`t_ms == 0` en el cliente o recepción de `/result`; debe cumplir `t_req_ms - 50 <= t_start_ms <= t_done_ms + 50`) | `[ASSUMPTION]` (origen de tiempo para `cam02_end`). |
| `t_done_ms` | `float`, ms monotónicos del arnés al recibir el `/result` en el bridge | `[ASSUMPTION]` (`bridge.py:721-727`, `camera_live.py:153-166`). |
| `op_id` | `str`, `"rd-<N>"` | `bridge.py:234-236`; `DSBX_Wire.c:221,250`. |
| `verb` | `str`, `"camera.play"` | `camera_live.py:11,225`; `DSBX_Peer.c:1244`. |
| `doc_id` | `str`, `"d-7c19e2a4"` | `fixtures/escena-basica-cine.json:3`; `server.py:857`. |
| `cam_id` | `str`, `"cam-02"` | `fixtures/escena-basica-cine.json:93`; `camera_live.py:94`. |
| `args` | `dict` (opcional; si está presente, debe coincidir exactamente con los args de §3.1 del brief) | `camera_live.py:62-103`; `scene_plan.py:120-127`; `DSBX_Messages.c:63-71`. |
| `status` | `str`, `"done"` \| `"rejected"` \| `"error"` | `DSBX_Peer.c:1250,1254`; `DSBX_Wire.c:221,250`; `bridge.py:652,657`. |
| `reason` | `str` \| `null` | `DSBX_Peer.c:1250,1254`; `DSBX_Wire.c:231-239,250`; `bridge.py:653,659`. |
| `read` | `dict`, forma §3.0 (`valid_cam_read`) si `status == "done"`, `{}` si rechazo/error | `DSBX_CamClient.c:187-259`; `camera_live.py:21-55`. |

### 3.2 `cam02_samples.jsonl` `[ASSUMPTION emisor por frame]`

Secuencia temporal (orden no decreciente en `t_ms`) de lecturas de la cámara durante la reproducción de `cam-02` (`active == 1`, `playing == 1`) hasta al menos la primera lectura inactiva posterior (`active == 0`, `playing == 0`, `cam_id == ""`, `t_ms == 0`, `dur_ms == 0`, `pose == [0, 0, 0, 0, 0, 0]`) cuando `Tick` llama a `Stop()` al alcanzar `m_Dur` (`DSBX_CamClient.c:289-295`, brief §10:188), y antes de lanzar `cam-01`.

```json
{"t_ms": 10020.0, "source": "client_frame_log", "frame": 0, "read": {"cam": {"active": 1, "playing": 1, "cam_id": "cam-02", "t_ms": 0, "dur_ms": 6000, "pose": [6154000, 306220, 7610000, 28000, -2000, 42000]}}}
{"t_ms": 15970.0, "source": "client_frame_log", "frame": 59, "read": {"cam": {"active": 1, "playing": 1, "cam_id": "cam-02", "t_ms": 5900, "dur_ms": 6000, "pose": [6181519, 308935, 7619773, 348665, -1066, 30200]}}}
{"t_ms": 16070.0, "source": "client_hud_log", "frame": 60, "read": {"cam": {"active": 0, "playing": 0, "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0]}}}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `t_ms` | `float`, ms monotónicos del arnés (anclados desde reloj del cliente o timestamp de respuesta `camera.read`) | `[ASSUMPTION]` (patrón `qa/live/EVIDENCIA.md:23,57`). |
| `source` | `str`, `"client_frame_log"` \| `"client_hud_log"` \| `"camera_read"` | `[ASSUMPTION]`. `"client_frame_log"`: línea `kind=frame` (`DSBX_QA_F4_Probe.c:227-243`); `"client_hud_log"`: línea `kind=hud` con `cam_active=0` (`DSBX_QA_F4_Probe.c:244-258`) traducida a lectura inactiva `ZERO_CAM` (solo válida con `active == 0`); `"camera_read"`: respuesta del bridge. |
| `frame` | `int`, `>= 0` (opcional; contador de frame del cliente si proviene de la sonda) | `[ASSUMPTION]`. |
| `read` | `dict`, forma exacta §3.0 (`valid_cam_read`, salida de `DSBX_CamClient.ReadJson()`) | `DSBX_CamClient.c:200-272`; `camera_live.py:21-55`. |

**Reglas del oráculo para `cam02_path` y `cam02_end`:**
- **Expectativa analítica de §4.2** (calculada por `f4_eval.py` desde `fixtures/escena-basica-cine.json:92-100` y `surface_y.json`):
  - D1 aplicada a las 3 claves: `y_abs[k] = surface_y_m[k] + y_key[k]` (`DSBX_CamClient.c:125-129`).
  - Posición: Catmull-Rom uniforme con extremos duplicados (`P_{-1} = P_0`, `P_3 = P_2`, brief §4.2:84, `DSBX_CamClient.c:688-693,745-758`).
  - Orientación: `slerp` por arco corto (lineal si `d > 0.9995`) entre los cuaterniones de `YawPitchRollMatrix(yaw, pitch, 0)` (brief §4.2:80,85, `DSBX_CamClient.c:136-139,334-407,759-772`).
  - FOV: interpolación lineal en grados entre claves (brief §4.2:86, `DSBX_CamClient.c:775`).
- **`cam02_path`:**
  - **Solo juzga muestras con `read.cam.active == 1`** (las lecturas inactivas posteriores a la suelta se omiten en este criterio).
  - En cada muestra activa: `cam_id == "cam-02"`, `dur_ms == 6000`, `read.cam.t_ms` no retrocede, distancia euclídea 3D `< 0,5 m`, ángulo geodésico entre direcciones de cámara `< 0,5°`, y `|fov_obs - fov_exp| < 0,5°` (brief §7:164; aplicar `< 0,5°` también al FOV se anota `[ASSUMPTION]`). Cualquier violación → `FALLA`.
  - **Excepción acotada de lag de 1 frame al activar (`first_frame_view_lag`, R4, 2026-12-02):** porque el motor aplica la cámara activa en el frame siguiente a la activación y `GetCurrentCameraPosition()` puede devolver todavía la vista del jugador en el mismo frame del `play`, **únicamente la primera muestra activa** de `cam-02` se admite fuera de la trayectoria si se cumplen **todas** estas condiciones:
    1. es la primera muestra activa de la reproducción y su `read.cam.t_ms <= 100` ms (`CAM02_FIRST_FRAME_MAX_CAM_T_MS = 100`);
    2. la posición de su pose está a `< VIEW_PLAYER_MAX_DIST_M` (`5,0 m`) de `player_pos_m` en la lectura más cercana de `view_samples.jsonl` a `<= 250,0 ms` (`CAM02_FIRST_FRAME_VIEW_MATCH_MAX_MS = 250.0`); sin esa lectura válida no se admite;
    3. la segunda muestra activa existe y ya cumple las cotas (`< 0,5 m`, `< 0,5°` en dirección y `< 0,5°` en FOV).
    Si hay dos o más muestras iniciales desviadas, la desviada no es la primera, su posición no coincide con la del jugador, falta una lectura cercana de `view_samples.jsonl` o la segunda muestra incumple alguna cota, sigue siendo `FALLA`. Cuando se admite, las métricas de `cam02_path` informan de la muestra excluida en `first_frame_view_lag` (`sample_idx`, `t_ms`, `cam_t_ms`, `pos_err_m`, `ori_err_deg`, `fov_err_deg`, `dist_to_player_m`, `view_sample_t_ms`, `view_time_delta_ms`). Ninguna cota cambia.
  - Cobertura mínima sobre las muestras activas evaluadas —excluyendo la primera si fue admitida por `first_frame_view_lag`, de modo que `first_cam_t_ms <= 250` y `samples_n` se miden desde la primera muestra que cumple— (`INCONCLUSO` si no se cumple y no hubo `FALLA`): al menos `30` muestras activas (`CAM02_MIN_SAMPLES = 30`, media `>= 5 Hz` en 6 s), hueco máximo entre muestras activas consecutivas `<= 250 ms` tanto en `read.cam.t_ms` como en `t_ms` (`CAM02_MAX_GAP_MS = 250`), primera muestra activa que cumple con `read.cam.t_ms <= 250 ms`, última muestra activa a `<= 250 ms` del final (`6000 - last_cam_t_ms <= 250 ms`, simétrico al inicio porque al alcanzar `m_T >= 6000` la cámara llama a `Stop()` y ya no emite `t_ms == 6000` activo), y al menos una muestra estrictamente interior en `(0, 3000)` y otra en `(3000, 6000)` `[ASSUMPTION]`.
- **`cam02_end`:**
  - El fin de `cam-02` es el paso de la **última lectura `active == 1, playing == 1`** de `cam-02` a la **primera lectura inactiva posterior** (`active == 0, playing == 0, cam_id == "", t_ms == 0, dur_ms == 0, pose == [0, 0, 0, 0, 0, 0]`, brief §10:188, `DSBX_CamClient.c:289-295`).
  - Cualquier lectura con `active == 1, playing == 0` de `cam-02` → **`FALLA`** (`cam02_no_solto_camara`: la cámara no se soltó al terminar el recorrido). Cualquier reactivación (`active == 1`) posterior a la primera lectura inactiva → **`FALLA`** (`cam02_reactivada_tras_fin`).
  - Tiempo transcurrido `elapsed_ms = t_first_inactive_ms - cam02_play.t_start_ms` en `[6000.0, 6300.0]` ms (brief §7:164: «fin entre 6,0 y 6,3 s»), con el mismo tratamiento de la incertidumbre entre muestras:
    - `elapsed_ms < 6000.0` → `FALLA` (`fin_prematuro`);
    - `prev_playing_elapsed_ms > 6300.0` → `FALLA` (`fin_tardio`);
    - `elapsed_ms > 6300.0` con hueco `t_first_inactive_ms - t_last_playing_ms <= 250 ms` → `FALLA` (`fin_tardio`);
    - hueco `t_first_inactive_ms - t_last_playing_ms > 250 ms` (`CAM02_MAX_GAP_MS`) sin `FALLA` probado → `INCONCLUSO` (`hueco_en_transicion_fin`);
    - si no se observa lectura inactiva: `FALLA` (`cam02_no_termino_en_plazo`) si la última muestra supera `6300.0 ms`, o `INCONCLUSO` (`muestreo_cortado_antes_de_fin`) si el muestreo se cortó antes.

---

## 4. `cam01_play.json` (criterio `cam01_pose`)

Prueba de pose fija de `cam-01` (`fixtures/escena-basica-cine.json:85-91`: `x=6110.0, y=12.0, z=7580.0, yaw=48, pitch=-9, fov=52, focus=70`, una sola clave `t=0`). Registra tanto la orden `camera.play` (`server.py:853-866`, `camera_live.py:192-229`) como la orden `camera.read` posterior (`server.py:872-873`, `camera_live.py:189-190`) para acreditar que la pose leída en el juego tras activar la cámara cumple `< 0,05 m` y `< 0,5°` con D1 aplicada (brief §7:164).

```json
{
  "play_op": {
    "t_req_ms": 16200.0,
    "t_done_ms": 16240.0,
    "op_id": "rd-3",
    "verb": "camera.play",
    "doc_id": "d-7c19e2a4",
    "cam_id": "cam-01",
    "args": {
      "f2": 1,
      "cam_id": "cam-01",
      "c_t_ms": [0],
      "c_x_mm": [6110000],
      "c_y_mm": [12000],
      "c_z_mm": [7580000],
      "c_yaw_mdeg": [48000],
      "c_pitch_mdeg": [-9000],
      "c_fov_mdeg": [52000],
      "c_focus_mm": [70000]
    },
    "status": "done",
    "reason": null,
    "read": {
      "cam": {
        "active": 1,
        "playing": 0,
        "cam_id": "cam-01",
        "t_ms": 0,
        "dur_ms": 0,
        "pose": [6110000, 324450, 7580000, 48000, -9000, 52000]
      }
    }
  },
  "read_op": {
    "t_req_ms": 16300.0,
    "t_done_ms": 16335.0,
    "op_id": "rd-4",
    "verb": "camera.read",
    "status": "done",
    "reason": null,
    "read": {
      "cam": {
        "active": 1,
        "playing": 0,
        "cam_id": "cam-01",
        "t_ms": 0,
        "dur_ms": 0,
        "pose": [6110000, 324450, 7580000, 48000, -9000, 52000]
      }
    }
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `play_op` | `dict` (`verb == "camera.play"`, `status`, `reason`, `read` §3.0, `t_req_ms`, `t_done_ms`, `op_id`, `args` opcional) | `server.py:853-866`; `camera_live.py:192-229`; `bridge.py:638-727`; `DSBX_Peer.c:1244-1257`; `DSBX_CamClient.c:53-166`. |
| `read_op` | `dict` (`verb == "camera.read"`, `status`, `reason`, `read` §3.0, `t_req_ms >= play_op.t_req_ms`, `t_done_ms`, `op_id`) | `server.py:872-873`; `camera_live.py:189-190`; `bridge.py:638-727`; `DSBX_Peer.c:1272-1277`; `DSBX_CamClient.c:187-259`. |

**Regla del oráculo (`cam01_pose`):** `play_op` y `read_op` en `done` con lecturas válidas (`active == 1`, `playing == 0`, `cam_id == "cam-01"`, `t_ms == 0`, `dur_ms == 0`), y sobre `read_op.read.cam.pose` frente a `(6110.0, surface_y_m + 12.0, 7580.0, 48.0°, -9.0°, 52.0°)`: distancia 3D `< 0,05 m`, error angular de dirección `< 0,5°` y error de FOV `< 0,5°`.

---

## 5. `hud_samples.jsonl` (criterios `hud_hidden` y `cam02_release`) `[ASSUMPTION]`

Muestras del estado real del HUD, de la barra rápida y del control del jugador en el cliente emitidas por la sonda QA (`DSBX_QA_F4_Probe.c:227-258`) en orden no decreciente de `t_ms`:
- Con cámara inactiva antes de `cam-02` (`kind=hud`, `cam_active == 0`): línea base previa al `play` para `cam02_release`.
- Con cámara activa (`kind=frame`, `cam_active == 1`): reproducción completa de `cam-02` y pose fija de `cam-01` (para `hud_hidden` y comprobación antitautológica de `control_disabled` durante `cam-02`).
- Con cámara inactiva tras la suelta automática de `cam-02` y antes de lanzar `cam-01` (`kind=hud`, `cam_active == 0`): acredita `cam02_release` (retorno del control, HUD y barra rápida en `< 1 s`).

```json
{"t_ms": 9900.0, "cam_active": 0, "cam_id": "", "hud_visible": true, "quickbar_visible": true, "hud_flags_mask": 0, "aux_vis_mask": 127, "control_disabled": false}
{"t_ms": 10020.0, "cam_active": 1, "cam_id": "cam-02", "hud_visible": false, "quickbar_visible": false, "hud_flags_mask": 391, "aux_vis_mask": 0, "control_disabled": true}
{"t_ms": 16070.0, "cam_active": 0, "cam_id": "", "hud_visible": true, "quickbar_visible": true, "hud_flags_mask": 0, "aux_vis_mask": 127, "control_disabled": false}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `t_ms` | `float`, ms monotónicos del arnés (orden no decreciente) | `[ASSUMPTION]`. |
| `cam_active` | `int` (`0` \| `1`; `hud_hidden` solo juzga filas con `cam_active == 1`; `cam02_release` juzga las filas `cam_active == 0` posteriores al fin de `cam-02` y anteriores a `cam-01`) | `DSBX_CamClient.c:6,213-215`; `DSBX_QA_F4_Probe.c:165,255`. |
| `cam_id` | `str` (`"cam-02"`, `"cam-01"`, o `""` si `cam_active == 0`) | `DSBX_CamClient.c:10,220`; `DSBX_QA_F4_Probe.c:220,239,255`. |
| `hud_visible` | `bool`, visibilidad efectiva del panel HUD en el cliente (`false` requerido con `cam_active == 1`) | `[ASSUMPTION]` (`IngameHudVisibility.IsElementVisible(EHudElement.LHUD_PLAYER)` / máscara vanilla en `DSBX_QA_F4_Probe.c:174-204`). |
| `quickbar_visible` | `bool`, visibilidad efectiva de la barra rápida (`false` requerido con `cam_active == 1`) | `[ASSUMPTION]` (`IngameHudVisibility.IsElementVisible(EHudElement.QUICKBAR)` / máscara vanilla en `DSBX_QA_F4_Probe.c:179-204`; controlado por `QUICKBAR_DISABLE`/`QUICKBAR_HIDE` en `DSBX_CamClient.c:659-660`). |
| `hud_flags_mask` | `int` (`0..4095`), máscara de 12 bits idéntica a `DSBX_CamClient.ReadHudFlagsMask()` | `DSBX_CamClient.c:4,486-548` (bits: `0:HUD_DISABLE=1`, `1:HUD_HIDE=2`, `2:VEHICLE_DISABLE=4`, `7:QUICKBAR_DISABLE=128`, `8:QUICKBAR_HIDE=256`; ocultación exige `(mask & 387) == 387`, `DSBX_CamClient.c:656-660,672`). Emisor en `DSBX_QA_F4_Probe.c:171` `[ASSUMPTION]`. |
| `aux_vis_mask` | `int` (`0..127`), máscara de 7 bits idéntica a `DSBX_CamClient.ReadAuxVisMask()` (`0` requerido con `cam_active == 1`) | `DSBX_CamClient.c:38-45,576-600,641,676` (`CursorIcons`, `PermanentCrossHair`, `WalkieTalkie`, `ActionTargetsCursorWidget`, `StaminaBar`, `StaminaBackground`, `GameStatusIcons`). Emisor en `DSBX_QA_F4_Probe.c:172` `[ASSUMPTION]`. |
| `control_disabled` | `bool`, estado real del corte de control del jugador (`MissionGameplay.IsControlDisabled()`). **Nuevo en R2**: obligatorio en las muestras usadas por `cam02_release` (activas de `cam-02` e inactivas posteriores al fin de `cam-02`); opcional para `hud_hidden` (si está presente debe ser `bool`) | `[ASSUMPTION]` (`DSBX_CamClient.c:158,188,279,437-452,668-671`; emisor `ctrl` en `DSBX_QA_F4_Probe.c:205-219,236,252`). |

**Regla del oráculo (`hud_hidden`):**
- **Solo juzga filas con `cam_active == 1`** (las filas `cam_active == 0` se validan estructuralmente y se excluyen de las reglas de ocultación).
- En **toda** fila con `cam_active == 1`: `hud_visible is False`, `quickbar_visible is False`, `(hud_flags_mask & 387) == 387` y `aux_vis_mask == 0`. Cualquier violación → `FALLA`.
- Cobertura mínima (`INCONCLUSO` si no se cumple): al menos `30` muestras activas (`HUD_MIN_SAMPLES = 30`), presencia de muestras activas para `cam-02` y `cam-01`, ventana activa de `cam-02` de al menos `5500 ms` (`HUD_MIN_CAM02_SPAN_MS = 5500.0`), y hueco máximo `<= 250 ms` dentro de cada tramo activo contiguo de un mismo `cam_id` (`HUD_MAX_GAP_MS = 250.0`; los tramos se cortan al pasar a `cam_active == 0` o al cambiar de `cam_id`) `[ASSUMPTION]`.

**Regla del oráculo (`cam02_release`, nuevo en R2):**
- Toma la transición de fin de `cam-02` de `cam02_samples.jsonl`: `t_prev` = última lectura `active == 1, playing == 1` de `cam-02`, y `t_end` = primera lectura inactiva (`ZERO_CAM`) posterior. Si no existe esa transición → `INCONCLUSO` (`cam02_sin_transicion_inactiva`).
- Línea base previa al `play` (`pre_play_hud`): última fila de `hud_samples.jsonl` con `cam_active == 0` y `t_ms <= cam02_play.t_req_ms` (o, en su defecto, `stop_restore.json["pre_play_hud"]` si tiene `t_ms <= cam02_play.t_req_ms`). Si falta → `INCONCLUSO`.
- Antitautología: entre las filas activas de `cam-02` en `hud_samples.jsonl` (con `t_ms <= t_end`) que traigan `control_disabled` — o, en su defecto, `stop_restore.json["during_cam_control"]` dentro de `[cam02_play.t_req_ms, t_end]` — debe acreditarse `control_disabled is True`. Si todas traen `False` → `FALLA` (`control_no_cortado_durante_cam02`); si no hay dato → `INCONCLUSO`.
- Ventana post-fin (`post_rows`): filas `cam_active == 0` de `hud_samples.jsonl` posteriores a `t_prev` y anteriores al primer `cam_active == 1` posterior (y a `cam01_play.play_op.t_req_ms` y `stop_restore.stop_op.t_req_ms` si existen).
  - Si `post_rows` está vacía o alguna fila carece de `control_disabled` → `INCONCLUSO` (`sin_muestras_tras_fin_cam02` / `cam02_release_sin_control_disabled`).
  - Si nunca aparece `control_disabled is False`: `FALLA` (`control_no_devuelto_cam02`) si la ventana cubre `>= 1000,0 ms` tras `t_end`, o `INCONCLUSO` (`ventana_post_fin_insuficiente`) si se cortó antes.
  - Si la primera muestra con `control_disabled is False` ocurre a `t_ctrl - t_end >= 1000,0 ms` (`CAM02_RELEASE_MAX_MS = 1000.0`, brief §7:164 y §10:188) → `FALLA` (`control_devuelto_tarde_cam02`). Si después vuelve a `control_disabled is True` dentro de `post_rows` → `FALLA` (`control_vuelve_a_cortarse_tras_fin_cam02`).
  - Los 4 campos de HUD (`hud_visible`, `quickbar_visible`, `hud_flags_mask`, `aux_vis_mask`) deben volver a ser **exactamente iguales** a los de `pre_play_hud` en `< 1000,0 ms` tras `t_end` y mantenerse así durante toda la ventana `post_rows`. Si el control volvió pero el HUD/barra rápida no coincide → `FALLA` (`hud_no_restaurado_tras_cam02`); si coincide solo a `>= 1000,0 ms` → `FALLA` (`hud_restaurado_tarde_cam02`).
  - Tratamiento de incertidumbre del fin: si `t_both - t_end < 1000,0 ms` pero `t_both - t_prev >= 1000,0 ms` (el hueco `[t_prev, t_end]` cruza la cota de `1 s`) → `INCONCLUSO` (`incertidumbre_fin_supera_plazo_release`).

---

## 6. `stop_restore.json` (criterio `stop_restore`)

Acredita que `camera.stop` (sobre `cam-01`, cámara de una sola clave que permanece activa hasta `stop`, brief §10:188) desactiva la cámara, devuelve el control del jugador en `< 1 s` y deja el HUD exactamente en el estado que tenía antes del primer `play` (brief §4.2:88, §7:164; `DSBX_CamClient.c:173-198,276-280,437-452,626-642,682-686`).

```json
{
  "pre_play_hud": {
    "t_ms": 9900.0,
    "hud_visible": true,
    "quickbar_visible": true,
    "hud_flags_mask": 0,
    "aux_vis_mask": 127
  },
  "during_cam_control": {
    "t_ms": 11000.0,
    "control_disabled": true
  },
  "stop_op": {
    "t_req_ms": 17000.0,
    "t_done_ms": 17045.0,
    "op_id": "rd-5",
    "verb": "camera.stop",
    "status": "done",
    "reason": null,
    "read": {
      "cam": {
        "active": 0,
        "playing": 0,
        "cam_id": "",
        "t_ms": 0,
        "dur_ms": 0,
        "pose": [0, 0, 0, 0, 0, 0]
      }
    }
  },
  "control_restored": {
    "restored": true,
    "t_ms": 17060.0,
    "method": "uapi_enabled_check"
  },
  "post_stop_hud": {
    "t_ms": 17100.0,
    "hud_visible": true,
    "quickbar_visible": true,
    "hud_flags_mask": 0,
    "aux_vis_mask": 127
  }
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `pre_play_hud` | `{"t_ms": float, "hud_visible": bool, "quickbar_visible": bool, "hud_flags_mask": int, "aux_vis_mask": int}`, capturado antes del primer `play` | `[ASSUMPTION]` (equivale a `m_SavedHudFlagsMask` y `m_SavedAuxVisMask` de `DSBX_CamClient.c:598-599`). |
| `during_cam_control` | `{"t_ms": float, "control_disabled": bool}`, capturado con la cámara activa (`pre_play_hud.t_ms <= t_ms <= stop_op.t_req_ms`) | `[ASSUMPTION]` (comprueba efecto de `PlayerControlDisable(INPUT_EXCLUDE_ALL)` en `DSBX_CamClient.c:153,416`; antitautología). |
| `stop_op` | Resultado de `POST /api/camera/stop` (`verb == "camera.stop"`, `t_req_ms`, `t_done_ms`, `op_id`, `status`, `reason`, `read` §3.0) | `server.py:867-871`; `camera_live.py:186-187`; `bridge.py:638-727`; `DSBX_Peer.c:1258-1271`; `DSBX_CamClient.c:168-185`. |
| `control_restored.restored` | `bool` (`true` si el control del jugador volvió a responder / quedó habilitado) | `[ASSUMPTION]` (efecto de `PlayerControlEnable(true)` en `DSBX_CamClient.c:176,420`). |
| `control_restored.t_ms` | `float`, ms monotónicos del arnés al comprobarse el retorno del control | `[ASSUMPTION]`. |
| `control_restored.method` | `str` no vacío (opcional/informativo: método de comprobación, p. ej. `"uapi_enabled_check"` o `"input_probe"`) | `[ASSUMPTION]`. |
| `post_stop_hud` | Misma forma que `pre_play_hud`, capturado con `t_ms >= stop_op.t_req_ms` | `[ASSUMPTION]` (efecto de `RestoreHudSavedState()` en `DSBX_CamClient.c:175,618-622`). |

**Regla del oráculo (`stop_restore`):**
- `during_cam_control.control_disabled` debe ser `true` (si `false` → `FALLA`).
- `stop_op.status == "done"` y `stop_op.read.cam` igual al estado inactivo a ceros (`active=0, playing=0, cam_id="", t_ms=0, dur_ms=0, pose=[0,0,0,0,0,0]`).
- `control_restored.restored is True` y `0 <= control_restored.t_ms - stop_op.t_req_ms < 1000.0` ms (brief §7:164: «en < 1 s»). Latencia negativa → `INCONCLUSO`; `>= 1000.0` ms o `restored is False` → `FALLA`.
- Los 4 campos de `post_stop_hud` (`hud_visible`, `quickbar_visible`, `hud_flags_mask`, `aux_vis_mask`) deben ser **exactamente iguales** a los de `pre_play_hud` (si difieren → `FALLA`).

### 6.1 `view_samples.jsonl` (criterio `view_restore`, nuevo en R3) `[ASSUMPTION]`

Secuencia temporal (orden no decreciente en `t_ms`) de la vista real del motor y la posición del jugador local emitida por `DSBX_QA_F4_Probe.EmitState` (`DSBX_QA_F4_Probe.c:107-154`, líneas `kind=state`): antes del primer `play` (línea base), durante `cam-02` activa, tras la suelta automática de `cam-02` hasta `cam-01`, durante `cam-01` activa y tras `camera.stop`. Detecta el fallo real observado el 2026-12-02 17:42 (commit `d0b5277`), donde vuelven control y HUD pero la vista del motor se queda enganchada en la última pose de la cámara (`DSBX_CamClient.c:312-336`).

```json
{"t_ms": 9900.0, "view_pos_m": [12968.0, 7.7, 8100.0], "view_dir": [0.0, 0.0, 1.0], "player_pos_m": [12968.0, 6.0, 8100.0], "menu_open": false, "cam_active": 0, "cam_id": ""}
{"t_ms": 10020.0, "view_pos_m": [6154.0, 306.22, 7610.0], "view_dir": [0.469, -0.035, 0.882], "player_pos_m": [12968.0, 6.0, 8100.0], "menu_open": false, "cam_active": 1, "cam_id": "cam-02"}
{"t_ms": 16170.0, "view_pos_m": [12968.0, 7.7, 8100.0], "view_dir": [0.0, 0.0, 1.0], "player_pos_m": [12968.0, 6.0, 8100.0], "menu_open": false, "cam_active": 0, "cam_id": ""}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `t_ms` | `float`, ms monotónicos del arnés (orden no decreciente) | `[ASSUMPTION]` (`tick_ms` en `DSBX_QA_F4_Probe.c:129` anclado al reloj del runner). |
| `view_pos_m` | `list[float]` de 3 elementos finitos `[x_m, y_m, z_m]`, metros | `DSBX_QA_F4_Probe.c:138` (`g_Game.GetCurrentCameraPosition()`). |
| `view_dir` | `list[float]` de 3 elementos finitos `[dx, dy, dz]` con norma `> 1e-6` | `DSBX_QA_F4_Probe.c:139` (`g_Game.GetCurrentCameraDirection()`). |
| `player_pos_m` | `list[float]` de 3 elementos finitos `[x_m, y_m, z_m]`, metros | `DSBX_QA_F4_Probe.c:142` (`g_Game.GetPlayer().GetPosition()`, pies del jugador). |
| `menu_open` | `bool` (`true` si hay menú `UIScriptedMenu` abierto) | `DSBX_QA_F4_Probe.c:50-64,133` (`g_Game.GetUIManager().GetMenu() != null`). |
| `cam_active` | `int` (`0` \| `1`, opcional; si aparece debe estar presente en todas las filas) | `[ASSUMPTION]` (derivado del mismo frame de `DSBX_QA_F4_Probe.c:165,227-258`). Si se omite, el oráculo segmenta las ventanas usando las marcas temporales de `cam02_play.json`, `cam02_samples.jsonl`, `cam01_play.json` y `stop_restore.json`. |
| `cam_id` | `str` (opcional; `""` si `cam_active == 0`, no vacío si `cam_active == 1`) | `[ASSUMPTION]` (`DSBX_QA_F4_Probe.c:220,239,255`). |
| `frame` | `int`, `>= 0` (opcional; contador de frame de la sonda) | `DSBX_QA_F4_Probe.c:128`. |

**Cotas con nombre y justificación (`qa/f4_eval.py`) `[ASSUMPTION]`:**
- `VIEW_PLAYER_MAX_DIST_M = 5.0` m: distancia euclídea 3D máxima entre `view_pos_m` y `player_pos_m` (pies del jugador) para considerar que la vista pertenece al jugador. Vale tanto en **1.ª persona** (ojos a ~0,35 m tumbado hasta ~1,75 m de pie; ~1,7 m medidos en la partida real del 2026-12-02) como en **3.ª persona** (`DayZPlayerCamera3rdPerson*`, donde la cámara orbita por detrás del hombro a ~1,5–3,5 m de los pies, hasta ~4,0 m en carrera/salto o terreno inclinado, con margen hasta 5,0 m), sin dar margen a una cámara de escena desenganchada.
- `VIEW_ACTIVE_MIN_DIST_M = 10.0` m: distancia mínima entre `view_pos_m` y `player_pos_m` durante una cámara activa para garantizar antitautología (`2 × VIEW_PLAYER_MAX_DIST_M`; incluso si el jugador estuviese justo debajo de `cam-01` a `y = SurfaceY + 12,0 m`, la distancia es `>= 12,0 m > 10,0 m`).
- `VIEW_ACTIVE_CAM_POS_TOL_M = 1.0` m: tolerancia máxima entre `view_pos_m` y la pose de la cámara activa (`cam02_samples.jsonl` interpolada en `t_ms` o `cam01_play.json`) para acreditar que la vista se colocó realmente en la pose de la cámara y no en otro punto arbitrario (absorbe hasta ~100 ms de desfase temporal a ~5 m/s en `cam-02` más `CAM02_POS_TOL_M = 0,5 m`).
- `VIEW_RESTORE_MAX_MS = 1000.0` ms: mismo plazo `< 1 s` que `CAM02_RELEASE_MAX_MS` y `STOP_RESTORE_MAX_MS` (brief §7:164, §10:188).

**Regla del oráculo (`view_restore`):**
- **Línea base:** antes del primer `play` (`t_ms <= cam02_play.t_req_ms`, con `cam_active == 0` si existe y `menu_open is False`), debe existir al menos una muestra y toda la línea base debe tener `dist(view_pos_m, player_pos_m) <= VIEW_PLAYER_MAX_DIST_M` (`5,0 m`). Si falta, hay menú abierto o supera la cota → `INCONCLUSO` (`view_sin_linea_base` / `view_menu_abierto_en_linea_base` / `view_linea_base_lejos_del_jugador`).
- **Antitautología (para `cam-02` y para `cam-01`):** durante cada cámara activa debe observarse al menos una muestra (`menu_open is False`) con `dist(view_pos_m, player_pos_m) >= VIEW_ACTIVE_MIN_DIST_M` (`10,0 m`) **y** a `<= VIEW_ACTIVE_CAM_POS_TOL_M` (`1,0 m`) de la pose de la cámara. Si faltan muestras activas, la vista nunca se alejó o nunca estuvo en la pose de la cámara → `INCONCLUSO` (`view_sin_muestras_activas_*`, `view_cam02_no_se_alejo`, `view_cam01_no_se_alejo`, `view_cam02_no_en_pose_camara`, `view_cam01_no_en_pose_camara`).
- **Retorno y estabilidad tras la suelta de `cam-02` y tras `camera.stop`:**
  - En `< 1000,0 ms` tras `t_end` (suelta de `cam-02`) y tras `stop_op.t_req_ms` (`stop`), `dist(view_pos_m, player_pos_m)` debe volver a `<= VIEW_PLAYER_MAX_DIST_M` (`5,0 m`) con `menu_open is False` y mantenerse `<= VIEW_PLAYER_MAX_DIST_M` hasta el siguiente `play` (o final de la ventana post-`stop`).
  - Si no vuelve tras observar `>= 1000,0 ms` → **`FALLA`** `vista_no_vuelve_al_jugador`, incluyendo la distancia medida (`measured_dist_m`).
  - Si vuelve pero probado a `>= 1000,0 ms` (existía una muestra aún lejana a `>= 1000,0 ms`) → **`FALLA`** aparte `vista_vuelve_tarde`.
  - Si vuelve en plazo y luego vuelve a superar `VIEW_PLAYER_MAX_DIST_M` antes del siguiente `play` → **`FALLA`** `vista_se_vuelve_a_alejar`, con la distancia medida (`measured_dist_m`).
  - Si faltan muestras post-fin/post-stop, todas tienen `menu_open is True`, la ventana sin retorno es `< 1000,0 ms`, o existe un hueco que cruza el segundo (transición `[t_prev, t_end]` que cruza `1 s`, primera muestra tras `>= 1 s` ya cercana, hueco `[t_lejos, t_cerca]` que cruza `1 s`, o laguna `>= 1 s` en la ventana) → **`INCONCLUSO`** (`view_sin_muestras_tras_*`, `view_menu_abierto_tras_*`, `view_ventana_post_insuficiente_*`, `view_hueco_cruza_plazo_*`, `view_hueco_en_ventana_*`).
  - Regla de agregación entre ambas fases: `FALLA` en cualquiera de las dos fases gana sobre `INCONCLUSO` o `PASA`; `PASA` exige línea base válida y ambas fases en `PASA`.

---

## 7. Negativos: `neg_busy.json` y `neg_bad_args.jsonl`

### 7.1 `neg_busy.json` (criterio `neg_busy`)

Mientras un camino está sonando (`playing == 1`, p. ej. `cam-02` a mitad de recorrido, y sin otra orden en vuelo en el backend para que el segundo `camera.play` llegue al mod cliente), el runner envía un segundo `camera.play` y comprueba con `camera.read` antes y después que el mod rechaza con `rejected/busy` (`DSBX_CamClient.c:109-112`, `DSBX_Peer.c:1252-1255`, brief §2 D4, §6 K9, §7) sin alterar el camino en curso.

```json
{
  "before_read": {
    "t_ms": 11000.0,
    "verb": "camera.read",
    "status": "done",
    "read": {
      "cam": {"active": 1, "playing": 1, "cam_id": "cam-02", "t_ms": 1000, "dur_ms": 6000, "pose": [6158000, 306300, 7611000, 21000, -2300, 40000]}
    }
  },
  "attempt_op": {
    "t_req_ms": 11050.0,
    "t_done_ms": 11090.0,
    "op_id": "rd-2",
    "verb": "camera.play",
    "attempted_cam_id": "cam-01",
    "status": "rejected",
    "reason": "busy",
    "read": {}
  },
  "after_read": {
    "t_ms": 11150.0,
    "verb": "camera.read",
    "status": "done",
    "read": {
      "cam": {"active": 1, "playing": 1, "cam_id": "cam-02", "t_ms": 1150, "dur_ms": 6000, "pose": [6158600, 306310, 7611200, 20000, -2350, 39700]}
    }
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `before_read` | Lectura `camera.read` (`t_ms`, `verb`, `status`, `read` §3.0) con `active == 1` y `playing == 1` | `DSBX_Peer.c:1272-1277`; `DSBX_CamClient.c:187-259`; `camera_live.py:189-190`. |
| `attempt_op` | Resultado de `camera.play` (`t_req_ms`, `t_done_ms`, `op_id`, `verb == "camera.play"`, `attempted_cam_id`, `status == "rejected"`, `reason == "busy"`, `read == {}`) | `DSBX_CamClient.c:109-112`; `DSBX_Peer.c:1244-1256`; `bridge.py:652-662,721-727`; `camera_live.py:167-170`. |
| `after_read` | Lectura `camera.read` posterior (`t_ms >= attempt_op.t_done_ms`) | `DSBX_Peer.c:1272-1277`; `DSBX_CamClient.c:187-259`. |

**Regla del oráculo (`neg_busy`):** `before_read` debe acreditar un camino sonando (`active == 1, playing == 1`); si no → `INCONCLUSO`. `attempt_op` debe devolver `status == "rejected"`, `reason == "busy"` y `read == {}`. `after_read` debe seguir `done` con `active == 1`, mismo `cam_id`, mismo `dur_ms`, `t_ms >= before_read.t_ms` y `playing == 1` (si `playing == 0` con `t_ms < dur_ms` → `FALLA`; si `playing == 0` con `t_ms == dur_ms` porque el camino acabó durante la prueba → `INCONCLUSO`).

### 7.2 `neg_bad_args.jsonl` (criterio `neg_bad_args`)

Una o más líneas JSON, cada una un ensayo de `camera.play` con `args` que llevan `f2 == 1` y violan explícitamente la validación previa de `DSBX_CamClient.Play` (`DSBX_CamClient.c:55-108`: p. ej. `cam_id == ""`, arrays de distinta longitud, `N == 0`, `N > 32`, `c_t_ms[0] != 0`, tiempos no estrictamente crecientes, `yaw` fuera de `[0, 360000)`, `pitch` fuera de `[-90000, 90000]`, `fov` fuera de `(0, 180000)` o `focus <= 0`).

> **Nota sobre la inyección `[ASSUMPTION]`:** como la API HTTP `POST /api/camera/play` lee cámaras validadas por el esquema del almacén (`camera_live.py:192-229`), el runner encola los argumentos inválidos directamente por `bridge.enqueue_order("camera.play", bad_args, role="client")` (`app/backend/bridge.py:231-263`) para ejercitar la validación real en el mod cliente.

```json
{"before_read": {"t_ms": 18000.0, "verb": "camera.read", "status": "done", "read": {"cam": {"active": 0, "playing": 0, "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0]}}}, "attempt_op": {"t_req_ms": 18050.0, "t_done_ms": 18090.0, "op_id": "rd-7", "verb": "camera.play", "args": {"f2": 1, "cam_id": "cam-bad", "c_t_ms": [100], "c_x_mm": [6110000], "c_y_mm": [12000], "c_z_mm": [7580000], "c_yaw_mdeg": [48000], "c_pitch_mdeg": [-9000], "c_fov_mdeg": [52000], "c_focus_mm": [70000]}, "status": "rejected", "reason": "bad_args", "read": {}}, "after_read": {"t_ms": 18150.0, "verb": "camera.read", "status": "done", "read": {"cam": {"active": 0, "playing": 0, "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [0, 0, 0, 0, 0, 0]}}}}
```

| Campo (por línea) | Tipo y unidad | Origen en el código |
|---|---|---|
| `before_read` | Lectura `camera.read` previa (`t_ms`, `verb`, `status`, `read` §3.0) | `DSBX_Peer.c:1272-1277`; `DSBX_CamClient.c:187-259`. |
| `attempt_op` | Resultado de `camera.play` (`t_req_ms`, `t_done_ms`, `op_id`, `verb == "camera.play"`, `args` con `f2 == 1` e inválido según `DSBX_CamClient.c:55-108`, `status == "rejected"`, `reason == "bad_args"`, `read == {}`) | `DSBX_CamClient.c:55-108`; `DSBX_Peer.c:1244-1256`; `bridge.py:231-263,652-662,721-727`. |
| `after_read` | Lectura `camera.read` posterior (`t_ms >= attempt_op.t_done_ms`) | `DSBX_Peer.c:1272-1277`; `DSBX_CamClient.c:187-259`. |
| `before_hud`, `after_hud` | Opcionales (`dict` con los 4 campos de HUD de §6); si ambos están presentes, deben ser iguales | `[ASSUMPTION]`. |

**Regla del oráculo (`neg_bad_args`):** al menos un ensayo en el fichero; el oráculo verifica de forma independiente que `attempt_op.args` tiene `f2 == 1` y es realmente inválido (si fuera válido → `INCONCLUSO`, antitautología). Cada ensayo debe devolver `status == "rejected"`, `reason == "bad_args"`, `read == {}`, y dejar el estado de cámara sin efecto (si estaba inactiva, sigue idéntica a ceros; si estaba activa fija, mantiene `active=1, playing=0, cam_id, t_ms, dur_ms` y pose a `< 0,05 m` / `< 0,5°`; si estaba sonando, mantiene `active=1, cam_id, dur_ms` y `t_ms >= before.t_ms`).

---

## 8. Veredicto (`evaluate(run_dir)`)

`qa/f4_eval.py` expone `evaluate(run_dir) -> dict` sin efectos secundarios:

```json
{
  "schema": "dsbx-f4-verdict/1",
  "verdict": "PASA|FALLA|INCONCLUSO",
  "exit_code": 0,
  "criteria": {
    "cam02_path":    {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "cam02_end":     {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "cam02_release": {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "cam01_pose":    {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "hud_hidden":    {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "stop_restore":  {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "view_restore":  {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "neg_busy":      {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "neg_bad_args":  {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}}
  }
}
```

Agregación global (`qa/gate_core.py:79-88`, `qa/f3_eval.py:51,181-186`):
- `FALLA` (`exit_code = 1`) si al menos un criterio es `FALLA`;
- `INCONCLUSO` (`exit_code = 2`) si ningún criterio es `FALLA` y al menos uno es `INCONCLUSO`;
- `PASA` (`exit_code = 0`) **solo** si los nueve criterios son `PASA`.
