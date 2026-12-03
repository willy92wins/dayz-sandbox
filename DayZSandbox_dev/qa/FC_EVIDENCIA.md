# Contrato de evidencia de la partida de cámara libre (FC1-FC5 y `neg_busy`)

Contrato entre el runner interactivo de la partida de cámara libre (dicta los pasos a la persona y escribe la evidencia en disco) y el oráculo [`qa/fc_eval.py`](fc_eval.py) (la evalúa sin efectos secundarios). Cubre §6.1 de `plans/2026-12-01-m1-f4-camara-2-brief.md` (líneas 109-116):

> - **FC1 (B1).** Cámara libre, mover 50 m, «Marcar pose», mover 200 m, añadir la marca como cámara de una clave y reproducirla: pose leída a `< 0,05 m` y `< 0,5°` de la marca.
> - **FC2.** Con la cámara libre moviéndose 20 s con W, A, S, D, Q y E, el cuerpo del jugador no se mueve más de `0,1 m` (D1 funciona).
> - **FC3.** Mirar al suelo y pulsar W: la altura no cambia más de `0,05 m` (D2).
> - **FC4.** Velocidad: 10 pulsaciones de «más rápido» dejan el multiplicador en `2^6`, y 10 de «más lento» en `2^-3`.
> - **FC5.** HUD y barra rápida ocultos en modo libre salvo el aviso de marca; «Salir» devuelve el control en `< 1 s` con el HUD de antes.
> - **Negativos:** `free` con un camino sonando da `busy` sin efecto; con `INPUT_EXCLUDE_ALL` quitado a propósito (mutante de partida), FC2 falla.

Convenciones generales (reutilizadas de [`qa/F4_EVIDENCIA.md`](F4_EVIDENCIA.md)):
- Todos los ficheros JSON van en UTF-8 con finales de línea LF (`\n`), sin claves secretas (`peer_key`, `human_key`, `ai_key`).
- Todos los instantes (`t_inicio`, `t_fin`, `t_ms`, `t_req_ms`, `t_done_ms`, `t_exit_key_ms`) usan el **mismo reloj monotónico del arnés en milisegundos** (`float`, tolerancia de anclaje `CLOCK_JITTER_MS = 50.0` ms, igual que `qa/f4_eval.py:178`).
- Cada criterio se guarda en su propio fichero autosuficiente dentro de `<run_dir>` para que cualquier paso pueda repetirse y reevaluarse de forma aislada (`fc_eval.evaluate_criterion(run_dir, criterion_id)`).
- Todo dato que no tiene emisor directo en el código del producto (o que requiere una extensión de la sonda QA / del runner) se marca explícitamente `[ASSUMPTION]`.
- **Regla de paso realizado primero:** la persona puede no hacer lo que se le pide. Cada criterio comprueba primero que el paso ocurrió en los datos medidos; si no ocurrió, devuelve `INCONCLUSO` con un motivo que indica qué hay que repetir, nunca `PASA` ni `FALLA`. Una vez acreditado el paso (o una violación directa como HUD visible en modo libre o rechazo incorrecto de `neg_busy`), cualquier incumplimiento de cota devuelve `FALLA`.

---

## 0. Qué ya emite la sonda F4, qué falta `[ASSUMPTION]` e incertidumbre sin marcas de teclado

### 0.1 Emisores existentes en el producto y en `qa/probe/DayZSandbox_QA_F4/`

1. **Lectura de cámara (`read`, 10 claves):** `DSBX_CamClient.ReadJson()` (`DayZSandbox/scripts/5_Mission/DSBX_CamClient.c:237-319`, validado por `app/backend/camera_live.py:13-14,61-101` `valid_cam_read`) devuelve `{"cam": {active, playing, mode, cam_id, t_ms, dur_ms, pose, ground_mm, mark_seq, marks}}`. Nota: el brief §3:44 dice «nueve claves», pero `6 + 4 = 10` claves y tanto el mod como `camera_live.py` usan las 10.
   - `DSBX_QA_F4_Probe.c:253-270` (`kind=frame`) ya emite `read=<ReadJson()>` cada frame mientras `active == 1` (tanto en `mode == "path"` como en `mode == "free"`).
   - **Atención con `cam_id` en modo libre:** con `mode == "free"`, `cam_id` es `""` (`DSBX_CamClient.c:415`, `camera_live.py:88`). A diferencia de F4 parte 1 (`qa/f4_eval.py:745`), aquí `cam_active == 1` con `cam_id == ""` es el estado normal de modo libre.
2. **Posición del cuerpo del jugador (`player_pos_m`), vista (`view_pos_m`, `view_dir`) y menú (`menu_open`):** `DSBX_QA_F4_Probe.c:113-152` (`kind=state`) **ya emite por frame** `view` (`g_Game.GetCurrentCameraPosition()`, línea 144), `vdir` (`g_Game.GetCurrentCameraDirection()`, línea 145), `ppos` (`g_Game.GetPlayer().GetPosition()`, líneas 146-149) y `menu_open` (líneas 58-69, 139). El cuerpo del jugador **no falta** en la sonda F4; su empaquetado a JSON por el runner reutiliza los nombres exactos de `qa/F4_EVIDENCIA.md:436-440` `[ASSUMPTION emisor QA]`.
3. **HUD, barra rápida y control del jugador:** `DSBX_QA_F4_Probe.c:192-299` ya emite por frame (`kind=frame` con `active == 1`; `kind=hud` en el primer frame inactivo y después cada 10 frames o 100 ms con `active == 0`):
   - `hud_visible` (`hud_vis`, `DSBX_QA_F4_Probe.c:200-222`, `qa/F4_EVIDENCIA.md:334`);
   - `quickbar_visible` (`qb_vis`, `DSBX_QA_F4_Probe.c:205-227`, `qa/F4_EVIDENCIA.md:335`);
   - `hud_flags_mask` (`0..4095`, `DSBX_CamClient.c:835-897`, ocultación exige `(hud_flags_mask & 387) == 387`, `HUD_REQUIRED_HIDE_MASK = 1 | 2 | 128 | 256`, `DSBX_CamClient.c:4,1005-1009`, `qa/f4_eval.py:140-141`);
   - `aux_vis_mask` (`0..127`, `DSBX_CamClient.c:55-62,925-949`, ocultación exige `0`, `qa/f4_eval.py:142`);
   - `control_disabled` (`ctrl`, `MissionGameplay.IsControlDisabled()`, `DSBX_QA_F4_Probe.c:231-239`, `qa/F4_EVIDENCIA.md:338`).

### 0.2 Qué NO emite ni el producto ni la sonda F4 `[ASSUMPTION]`

1. **Exponente de velocidad `m_FreePow` (`DSBX_CamClient.c:26`):** no viaja en `ReadJson()` (brief §5.2:78: «La velocidad no viaja en la lectura») ni lo lee `DSBX_QA_F4_Probe.c`. Por ello, FC4 se mide **cinemáticamente** desde `read.cam.pose` y `t_ms` (la persona mantiene solo W tras las 10 pulsaciones para medir `320,0 m/s` y `0,625 m/s`), sin exigir cambios en la sonda F4. Si una sonda extendida expone además `free_pow` (`int`, `camClient.m_FreePow`) `[ASSUMPTION]`, el oráculo lo valida también y exige consistencia con el movimiento.
2. **Visibilidad del aviso de marca `m_MarkHint` (`DSBX_CamClient.c:41,559-585`):** se crea sobre `WorkspaceWidget` fuera de `IngameHud`, de modo que `hud_visible`/`hud_flags_mask`/`aux_vis_mask` permanecen ocultos incluso mientras el aviso «Pose N marcada» está en pantalla (`1,5 s`). La sonda F4 no lee `m_MarkHint.IsVisible()`. Si una sonda extendida añade `mark_hint_visible` (`bool`) `[ASSUMPTION]`, el oráculo comprueba que no queda `true` tras salir de modo libre.
3. **Eventos y marcas temporales de teclado/ratón del SO (`t_exit_key_ms`, `pulses_recorded`):** la sonda de cliente no registra pulsaciones crudas del teclado/ratón del SO. Son campos opcionales `[ASSUMPTION]` que el runner puede añadir si observa eventos de entrada del SO.

### 0.3 Qué se puede medir y con qué incertidumbre sin marca temporal de pulsación

| Paso / Tecla | Qué se mide SIN marca temporal de pulsación | Incertidumbre y límite | Qué añade la marca opcional del runner `[ASSUMPTION]` |
|---|---|---|---|
| **FC1** Espacio (`UADsbxFcMark`, `inputs.xml:50-52`) | Aparición de `marked_seq` en `read.cam.marks` y `mark_seq` entre dos frames consecutivos `[t_antes, t_en_marca]`. | Incertidumbre temporal `= t_en_marca - t_antes` (1 frame, ~16-50 ms). La precisión de pose (`< 0,05 m`, `< 0,5°`) es exacta a cuantización de cable (`±1 mm`, `±0,001°`). | No necesaria para el veredicto. |
| **FC2** W/A/S/D/Q/E (`inputs.xml:20-37`) | Desplazamiento real de `read.cam.pose` proyectado en las 6 direcciones locales de cámara (`±fwd`, `±right`, `±up`) y desplazamiento máximo del cuerpo `player_pos_m`. | Incertidumbre de frontera de 1 frame (~16-50 ms). **Límite:** si `INPUT_EXCLUDE_ALL` bloqueara `UADsbxFc*` (el `[verify]` de D1:18), la cámara no se movería y sin registro de teclado el oráculo devuelve `INCONCLUSO` (no puede distinguirlo de «la persona no pulsó»). | — |
| **FC3** W mirando al suelo (`UADsbxFcForward`) | Ventana contigua con `pitch <= -25°` y avance frontal `>= 5,0 m`, midiendo `max(y) - min(y)` en esa ventana. | Incertidumbre de inicio/fin de pulsación = 1 frame en cada extremo. **Límite:** si la persona roza Q/E durante W, `y` cambia y da `FALLA`; si la cámara roza el suelo en pendiente (`SurfaceY + 0,3 m`, `DSBX_CamClient.c:503`), `ground_mm` permite distinguirlo como `INCONCLUSO`. | — |
| **FC4** 10× rueda arriba / abajo (`UADsbxFcFaster`/`Slower`, `inputs.xml:38-43`) | Velocidad horizontal sostenida `v_avg = ΣΔh / ΣΔt` tras recortar primer y último frame de rampa, y multiplicador `v_avg / 5,0`. | Incertidumbre por cuantización milimétrica: `±0,002 / ΣΔt` m/s (p. ej. `±0,004 m/s` en 0,5 s, `< 0,7 %` en `0,625 m/s` y `< 0,002 %` en `320 m/s`), más jitter de reloj de la sonda. **Límite:** sin `pulses_recorded`, si la persona pulsa menos de 10 veces el resultado se ve como velocidad distinta (`FALLA`). | `pulses_recorded: int` (`>= 10` para acreditar que se pulsó 10 veces) y/o `free_pow: int` (`m_FreePow`). |
| **FC5** Retroceso (`UADsbxFcExit`, `inputs.xml:53-55`) | Latencia desde la transición `active: 1 -> 0` (`[t_prev, t_end]`) hasta el retorno estable de control (`control_disabled == false`), HUD (`== pre_free_hud`) y vista (`<= 5,0 m`). | Intervalo `[t_ok - t_end, t_ok - t_prev]`, incertidumbre `= t_end - t_prev` (1 frame, ~16-50 ms). **Excluye** la latencia OS→`TickFree` anterior a la desactivación. **Límite:** si la cámara nunca pasa a `active == 0`, sin `t_exit_key_ms` no puede probarse si Retroceso está roto o no se pulsó (`INCONCLUSO`). | `t_exit_key_ms: float`: mide latencia completa `t_ok - t_exit_key_ms` y permite emitir `FALLA` si tras `>= 1 s` sigue activa. |

---

## 1. Estructura de carpetas y `manifest.json`

```text
<run_dir>/
  manifest.json   # §1 Procedencia (mismo patrón que F4_EVIDENCIA.md §1)
  fc1.json        # §2 FC1 (B1): free -> ~50 m -> marcar -> ~200 m -> añadir 1 clave -> play + read
  fc2.json        # §3 FC2: cámara libre moviéndose >= 20 s en las 6 direcciones + player_pos_m
  fc3.json        # §4 FC3: mirar al suelo (pitch <= -25°) + pulsar W -> deriva vertical <= 0,05 m
  fc4.json        # §5 FC4: 2 subpasos (fast: 10x más rápido + W; slow: 10x más lento + W)
  fc5.json        # §6 FC5: HUD/barra rápida ocultos en modo libre + Salir devuelve control/HUD en < 1 s
  neg_busy.json   # §7 Negativo: camera.free con un camino sonando da rejected/busy sin efecto
```

### `manifest.json`

Si falta, está corrupto, le falta un campo obligatorio, `git_dirty` es `true`, `build` no está en `{"diag", "retail"}` o falta `DayZSandbox` en `-mod=` de servidor o cliente, **todos los criterios pasan a `INCONCLUSO`**.

```json
{
  "schema": "dsbx-fc-evidence/1",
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
  "started_utc": "2026-12-03T12:00:00Z",
  "t0_ms": 0.0,
  "t0_wall": "12:00:00.000"
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `schema` | `str`, valor exacto `"dsbx-fc-evidence/1"` | `[ASSUMPTION]` (patrón `qa/f4_eval.py:33`, `qa/F4_EVIDENCIA.md:74`). |
| `git_head` | `str`, 40 hex | `qa/F4_EVIDENCIA.md:75`. |
| `git_dirty` | `bool` (`false` requerido) | `qa/F4_EVIDENCIA.md:76`. |
| `build` | `str`, `"diag"` \| `"retail"` | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:160`; `app/backend/bridge.py:483`; `plans/2026-12-02-tanda-willy-trailer.md:45`. |
| `dayz_version` | `str` no vacío | `qa/F4_EVIDENCIA.md:78` `[ASSUMPTION]`. |
| `pbo_sha256.core` | `str`, 64 hex | `qa/F4_EVIDENCIA.md:79` `[ASSUMPTION]`. |
| `pbo_sha256.qa_probe` | `str` (64 hex) \| `null` | `qa/F4_EVIDENCIA.md:80` `[ASSUMPTION]`. |
| `mods.server`, `mods.client` | `str` no vacío con token `dayzsandbox` | `qa/F4_EVIDENCIA.md:81-82` `[ASSUMPTION]`. |
| `started_utc`, `t0_ms`, `t0_wall` | ISO-8601 UTC, `float`, `"HH:MM:SS.mmm"` | `qa/F4_EVIDENCIA.md:83-85`. |

### Forma común de un paso humano (`paso`)

Todo paso ejecutado por la persona usa el mismo envoltorio:

```json
{
  "instruccion": "Texto exacto mostrado a la persona para este paso.",
  "t_inicio": 10000.0,
  "t_fin": 35000.0,
  "samples": [ ]
}
```

| Campo | Tipo y unidad | Origen / Regla |
|---|---|---|
| `instruccion` | `str` no vacío | `[ASSUMPTION]` (texto mostrado por el runner a la persona). |
| `t_inicio` | `float`, ms monotónicos del arnés | `[ASSUMPTION]` (inicio de la ventana del paso). |
| `t_fin` | `float`, ms monotónicos del arnés (`t_fin > t_inicio`) | `[ASSUMPTION]` (fin de la ventana del paso). |
| `samples` | `list[dict]` no vacía; cada muestra con `t_ms` monotónico no decreciente dentro de `[t_inicio - 50, t_fin + 50]` ms, `frame: int >= 0` (opcional), `source` en `{"client_frame_log", "client_hud_log", "camera_read"}` (opcional) | `qa/F4_EVIDENCIA.md:216-218`; `DSBX_QA_F4_Probe.c:128-151,256-299`. |

### Forma común de `read` (F4 parte 2 §3)

Toda lectura de cámara se valida con `app.backend.camera_live.valid_cam_read(read)` (`app/backend/camera_live.py:61-101`, emitida por `DSBX_CamClient.ReadJson()` en `DSBX_CamClient.c:237-319`):

```json
{
  "cam": {
    "active": 1,
    "playing": 0,
    "mode": "free",
    "cam_id": "",
    "t_ms": 0,
    "dur_ms": 0,
    "pose": [6154000, 152300, 7610000, 28000, -35000, 50000],
    "ground_mm": 148100,
    "mark_seq": 1,
    "marks": [[1, 6154000, 152300, 7610000, 28000, -35000, 50000, 148100]]
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `cam.active`, `cam.playing` | `int` (`0` \| `1`, no `bool`) | `DSBX_CamClient.c:239-258,303-304`; `camera_live.py:68-72`. |
| `cam.mode` | `str`, `""` \| `"path"` \| `"free"` (`""` ssi `active == 0`; `"free"` exige `playing == 0` y `cam_id == ""`) | `DSBX_CamClient.c:25,204,231,262,305,418`; `camera_live.py:80,84-91`. |
| `cam.cam_id`, `cam.t_ms`, `cam.dur_ms` | `str <= 40 B`, `int >= 0` (`t_ms <= dur_ms`) | `DSBX_CamClient.c:259-261,306-308`; `camera_live.py:73-78`. |
| `cam.pose` | 6 `int`: `[x_mm, y_mm, z_mm, yaw_mdeg, pitch_mdeg, fov_mdeg]` (`y_mm` absoluta) | `DSBX_CamClient.c:265-298,309-314`; `camera_live.py:23-36,95-98`. |
| `cam.ground_mm` | `int`, `Round(SurfaceY(x, z) * 1000)` (`0` si `active == 0`) | `DSBX_CamClient.c:271,315`; `camera_live.py:81-83,96`. |
| `cam.mark_seq` | `int`, contador acumulativo de marcas de la sesión | `DSBX_CamClient.c:31,316,536`; `camera_live.py:81-83`. |
| `cam.marks` | `list` de `<= 32` listas de 8 `int`: `[seq, x_mm, y_mm, z_mm, yaw_mdeg, pitch_mdeg, fov_mdeg, ground_mm]` (`seq` estrictamente creciente, último `<= mark_seq`, se conservan con `active == 0`) | `DSBX_CamClient.c:519-556,587-609,317`; `DSBX_Const.c:53`; `camera_live.py:11,39-58`. |

---

## 2. `fc1.json` (criterio `fc1` — B1, brief §6.1:111)

Acredita el ciclo completo de cámara libre → mover ~50 m → «Marcar pose» (`UADsbxFcMark`, Espacio) → mover ~200 m → convertir la marca a clave con D7 (`y = (y_abs - ground) / 1000`, brief §2 D7:24, §5.2:79) y reproducirla como cámara de una clave → releer la pose y comprobar `< 0,05 m` y `< 0,5°`.

```json
{
  "free_op": {
    "t_req_ms": 10000.0,
    "t_done_ms": 10040.0,
    "op_id": "rd-1",
    "verb": "camera.free",
    "status": "done",
    "reason": null,
    "read": {"cam": {"active": 1, "playing": 0, "mode": "free", "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [6100000, 150000, 7600000, 0, 0, 70000], "ground_mm": 148000, "mark_seq": 0, "marks": []}}
  },
  "paso": {
    "instruccion": "En cámara libre, muévete unos 50 m, pulsa Espacio (Marcar pose) y después muévete unos 200 m.",
    "t_inicio": 10050.0,
    "t_fin": 45000.0,
    "samples": [
      {"t_ms": 10100.0, "frame": 100, "source": "client_frame_log", "read": {"cam": {"active": 1, "playing": 0, "mode": "free", "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [6100000, 150000, 7600000, 0, 0, 70000], "ground_mm": 148000, "mark_seq": 0, "marks": []}}}
    ]
  },
  "marked_seq": 1,
  "play_op": {
    "t_req_ms": 46000.0,
    "t_done_ms": 46045.0,
    "op_id": "rd-2",
    "verb": "camera.play",
    "cam_id": "cam-fc1",
    "args": {
      "f2": 1, "cam_id": "cam-fc1", "c_t_ms": [0],
      "c_x_mm": [6150000], "c_y_mm": [4200], "c_z_mm": [7600000],
      "c_yaw_mdeg": [28000], "c_pitch_mdeg": [-15000], "c_fov_mdeg": [50000], "c_focus_mm": [10000]
    },
    "status": "done",
    "reason": null,
    "read": {"cam": {"active": 1, "playing": 0, "mode": "path", "cam_id": "cam-fc1", "t_ms": 0, "dur_ms": 0, "pose": [6150000, 152300, 7600000, 28000, -15000, 50000], "ground_mm": 148100, "mark_seq": 1, "marks": [[1, 6150000, 152300, 7600000, 28000, -15000, 50000, 148100]]}}
  },
  "read_op": {
    "t_req_ms": 46100.0,
    "t_done_ms": 46135.0,
    "op_id": "rd-3",
    "verb": "camera.read",
    "status": "done",
    "reason": null,
    "read": {"cam": {"active": 1, "playing": 0, "mode": "path", "cam_id": "cam-fc1", "t_ms": 0, "dur_ms": 0, "pose": [6150000, 152300, 7600000, 28000, -15000, 50000], "ground_mm": 148100, "mark_seq": 1, "marks": [[1, 6150000, 152300, 7600000, 28000, -15000, 50000, 148100]]}}
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `free_op` | Resultado de `POST /api/camera/free {}` (`verb == "camera.free"`, `t_req_ms`, `t_done_ms`, `op_id`, `status`, `reason`, `read`) | `app/backend/server.py:386-390,906-910`; `app/backend/camera_live.py:238-239`; `DSBX_Peer.c:1278-1291`; `DSBX_CamClient.c:351-420`. |
| `paso` | Paso humano (`instruccion`, `t_inicio`, `t_fin`, `samples`); cada muestra lleva `read` (`valid_cam_read`) | `DSBX_QA_F4_Probe.c:253-270`; `DSBX_CamClient.c:438-441,519-557`. |
| `marked_seq` | `int`, `seq` de la marca creada durante `paso` (`> free_op.read.cam.mark_seq`) | `DSBX_CamClient.c:536-537`; `app/backend/camera_live.py:49-57`. |
| `play_op` | Resultado de `POST /api/camera/play` de la cámara de una clave creada desde `marked_seq` (`args` opcional: si aparece, debe coincidir con D7 a `±2 mm` / `±2 mdeg`) | `server.py:885-898`; `camera_live.py:108-149,241-278`; `DSBX_Peer.c:1244-1257`; `DSBX_CamClient.c:91-206`. |
| `read_op` | Resultado de `POST /api/camera/read` posterior a `play_op` (`read_op.t_req_ms >= play_op.t_req_ms`) | `server.py:904-905`; `camera_live.py:235-236`; `DSBX_Peer.c:1272-1277`. |

**Reglas del oráculo (`fc1`):**
1. `free_op` debe terminar `done` con `active == 1, playing == 0, mode == "free", cam_id == ""` (si `rejected`/`error` o estado inválido → `FALLA`).
2. **Paso realizado (`INCONCLUSO` si falta, indicando qué repetir):**
   - `marked_seq` debe aparecer en `read.cam.marks` dentro de `paso.samples` (con `marked_seq > free_op.read.cam.mark_seq`).
   - Distancia euclídea 3D desde la primera pose libre de `paso.samples` hasta la marca `>= FC1_MIN_MOVE_BEFORE_MARK_M` (`25,0 m`, `[ASSUMPTION]`, `50 %` de los «50 m» a ojo del brief §6.1:111).
   - Distancia euclídea 3D desde la marca hasta la última pose libre de `paso.samples` (antes de `play_op`) `>= FC1_MIN_MOVE_AFTER_MARK_M` (`100,0 m`, `[ASSUMPTION]`, `50 %` de los «200 m» a ojo del brief §6.1:111, antitautología de que `play` realmente traslada la cámara de vuelta).
   - Si `play_op.args` viene presente, debe ser de una clave (`c_t_ms == [0]`) y coincidir con la conversión D7 de la marca (`y_mm - ground_mm`, tolerancia `±2 mm`/`±2 mdeg`, `app/backend/scene_plan.py:45`).
3. **Veredicto sobre `play_op` y `read_op`:** ambos `done`, `active == 1, playing == 0, mode == "path", cam_id != "", t_ms == 0, dur_ms == 0`, marca conservada si `read_op.mark_seq - marked_seq < 32`, y sobre `read_op.read.cam.pose` frente a `mark[1:7]`: distancia 3D `< 0,05 m` (`FC1_POS_TOL_M`), ángulo geodésico de dirección `< 0,5°` (`FC1_ANG_TOL_DEG`) y `|Δfov| < 0,5°` (`FC1_ANG_TOL_DEG`, `[ASSUMPTION]` igual que `qa/f4_eval.py:130`).

---

## 3. `fc2.json` (criterio `fc2` — brief §6.1:112,116)

Acredita que, mientras la cámara libre se mueve al menos `20 s` en las 6 direcciones (W, A, S, D, Q y E), el cuerpo del jugador no se desplaza más de `0,1 m`.

```json
{
  "paso": {
    "instruccion": "Durante al menos 20 s, mueve la cámara libre en las seis direcciones usando W, S, A, D, E y Q.",
    "t_inicio": 50000.0,
    "t_fin": 72000.0,
    "samples": [
      {
        "t_ms": 50050.0,
        "frame": 2500,
        "source": "client_frame_log",
        "read": {"cam": {"active": 1, "playing": 0, "mode": "free", "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [6150000, 155000, 7600000, 0, 0, 70000], "ground_mm": 148000, "mark_seq": 1, "marks": []}},
        "player_pos_m": [6100.0, 148.0, 7600.0],
        "menu_open": false,
        "control_disabled": true
      }
    ]
  }
}
```

| Campo por muestra | Tipo y unidad | Origen en el código |
|---|---|---|
| `read` | `dict` (`valid_cam_read`), `active == 1, mode == "free"` | `DSBX_CamClient.c:237-319,492-508`; `DSBX_QA_F4_Probe.c:253-270`. |
| `player_pos_m` | `list[float]` de 3 finitos `[x_m, y_m, z_m]`, metros | `DSBX_QA_F4_Probe.c:146-149` (`ppos = g_Game.GetPlayer().GetPosition()`); `qa/F4_EVIDENCIA.md:439` `[ASSUMPTION emisor QA]`. |
| `menu_open` | `bool` (opcional) | `DSBX_QA_F4_Probe.c:56-70,139`; `qa/F4_EVIDENCIA.md:440`. |
| `control_disabled` | `bool` (opcional, informativo en métricas) | `DSBX_QA_F4_Probe.c:231-239,263`; `qa/F4_EVIDENCIA.md:338`. |

**Reglas del oráculo (`fc2`):**
1. **Paso realizado primero (`INCONCLUSO` si falta, indicando qué repetir):**
   - Proyección de cada incremento `(Δx, Δy, Δz)` en el sistema local de la cámara con el yaw medio entre muestras consecutivas (`DSBX_CamClient.c:496-501`), filtrando ruido de cuantización (`|Δeje| >= 0,003 m` y `|Δeje|/Δt >= 0,25 m/s` `[ASSUMPTION]`): debe acumularse al menos `FC2_MIN_DIR_TRAVEL_M = 1,0 m` `[ASSUMPTION]` en **cada una de las seis direcciones** (`forward`, `back`, `left`, `right`, `up`, `down`). Si falta alguna, `INCONCLUSO` listando las direcciones que faltan.
   - Ventana activa en modo libre `>= FC2_MIN_DURATION_MS` (`20000,0 ms`, brief §6.1:112), tiempo real en movimiento `>= FC2_MIN_MOVING_MS` (`15000,0 ms`, `[ASSUMPTION]`, deja margen para cambios entre las 6 teclas sin aceptar una cámara quieta) y hueco máximo entre muestras `<= FC_MAX_GAP_MS` (`250,0 ms`, `[ASSUMPTION]` igual que `qa/f4_eval.py:124`).
2. **Desplazamiento del jugador:** `max_player_disp_m = max_i dist3(player_pos_m[0], player_pos_m[i])`. Si `max_player_disp_m > FC2_MAX_PLAYER_DISP_M` (`0,1 m`, brief §6.1:112) → **`FALLA`** (`fc2_jugador_se_movio`); si `<= 0,1 m` → **`PASA`**.
3. **Mutante de partida (`INPUT_EXCLUDE_ALL` quitado, brief §6.1:116):** se corre exactamente este mismo paso sobre el build mutado (`DSBX_CamClient.c:765,1019` sin `INPUT_EXCLUDE_ALL`); la cámara sigue moviéndose en las 6 direcciones pero el cuerpo del jugador se mueve `> 0,1 m` y `fc2` debe dar `FALLA`.

---

## 4. `fc3.json` (criterio `fc3` — brief §6.1:113)

Acredita que, mirando hacia el suelo y pulsando W, la cámara avanza en el plano horizontal (D2, `DSBX_CamClient.c:496-501`) sin variar su altura más de `0,05 m`.

```json
{
  "paso": {
    "instruccion": "Sube al menos 5 m sobre el suelo, mira hacia abajo (pitch <= -25°) y mantén solo W (sin Q ni E) unos 2-3 s.",
    "t_inicio": 75000.0,
    "t_fin": 82000.0,
    "samples": [
      {
        "t_ms": 75050.0,
        "frame": 3800,
        "source": "client_frame_log",
        "read": {"cam": {"active": 1, "playing": 0, "mode": "free", "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [6150000, 160000, 7600000, 0, -45000, 70000], "ground_mm": 148000, "mark_seq": 1, "marks": []}}
      }
    ]
  }
}
```

| Campo por muestra | Tipo y unidad | Origen en el código |
|---|---|---|
| `read` | `dict` (`valid_cam_read`), `active == 1, mode == "free"` (aporta `pose[0..4]` y `ground_mm`) | `DSBX_CamClient.c:265-298,496-506`; `DSBX_QA_F4_Probe.c:253-270`. |

**Reglas del oráculo (`fc3`):**
1. **Paso realizado primero (`INCONCLUSO` si falta):**
   - Debe existir al menos un tramo contiguo con `pitch_deg <= FC3_MIN_LOOK_DOWN_PITCH_DEG` (`-25,0°`, `[ASSUMPTION]`: a `-25°`, avanzar `5 m` en 3D hundiría la cámara `2,11 m`, >40× la cota de `0,05 m`).
   - Dentro del mejor tramo mirando abajo, el avance horizontal frontal acumulado (`d_fwd >= 0,003 m`, `d_fwd / dt >= 0,25 m/s`) debe ser `>= FC3_MIN_FORWARD_DIST_M` (`5,0 m`, `[ASSUMPTION]`).
2. **Deriva vertical en la ventana de avance:** sobre el subintervalo desde el primer paso de avance hasta el último dentro de ese tramo mirando abajo:
   - `height_drift_m = max(y_m) - min(y_m)`.
   - Si `height_drift_m > FC3_MAX_HEIGHT_DRIFT_M` (`0,05 m`, brief §6.1:113):
     - **Excepción por roce de terreno en subida (`DSBX_CamClient.c:502-506`):** si la altura **no bajó** más de `0,05 m` respecto a `y_start`, `ground_mm` subió `> 0,05 m` y en el máximo la holgura `y_m - ground_m <= 0,35 m` (`FC3_GROUND_CLEARANCE_M = 0,3 m` + `0,05 m`), el cambio se debe al tope `SurfaceY + 0,3 m` → **`INCONCLUSO`** (`fc3_roce_terreno_repetir`: repetir a mayor altura).
     - En cualquier otro caso (en particular si la cámara se hunde al mirar abajo) → **`FALLA`** (`fc3_altura_cambio`).
   - Si `height_drift_m <= 0,05 m` y `max_gap_ms <= 250,0 ms` → **`PASA`** (si hay hueco `> 250,0 ms` → `INCONCLUSO`).

---

## 5. `fc4.json` (criterio `fc4` — brief §6.1:114)

Acredita que 10 pulsaciones de «más rápido» (`UADsbxFcFaster`) fijan el multiplicador en `2^6 = 64` (`320,0 m/s`) y 10 pulsaciones de «más lento» (`UADsbxFcSlower`) lo fijan en `2^-3 = 0,125` (`0,625 m/s`), con velocidad base `CAM_FREE_SPEED = 5.0` m/s (`DSBX_Const.c:54-56`, `DSBX_CamClient.c:442-455,495`).

```json
{
  "fast": {
    "instruccion": "Pulsa 10 veces «más rápido» (rueda arriba) y después mantén solo W ~1 s.",
    "t_inicio": 85000.0,
    "t_fin": 92000.0,
    "pulses_recorded": 10,
    "samples": [
      {"t_ms": 88000.0, "frame": 4400, "source": "client_frame_log", "read": {"cam": {"active": 1, "playing": 0, "mode": "free", "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [6150000, 160000, 7600000, 0, 0, 70000], "ground_mm": 148000, "mark_seq": 1, "marks": []}}}
    ]
  },
  "slow": {
    "instruccion": "Pulsa 10 veces «más lento» (rueda abajo) y después mantén solo W ~2 s.",
    "t_inicio": 93000.0,
    "t_fin": 102000.0,
    "pulses_recorded": 10,
    "samples": [
      {"t_ms": 96000.0, "frame": 4800, "source": "client_frame_log", "read": {"cam": {"active": 1, "playing": 0, "mode": "free", "cam_id": "", "t_ms": 0, "dur_ms": 0, "pose": [6470000, 160000, 7600000, 0, 0, 70000], "ground_mm": 148000, "mark_seq": 1, "marks": []}}}
    ]
  }
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `fast`, `slow` | Dos subpasos humanos (`instruccion`, `t_inicio`, `t_fin`, `samples`) | `brief §6.1:114`; `DSBX_Const.c:54-56`; `DSBX_CamClient.c:442-455,495`. |
| `pulses_recorded` | `int >= 0` (opcional) | `[ASSUMPTION]` conteo de eventos de rueda del SO por el runner; si está presente, exige `>= 10`. |
| `samples[].read` | `dict` (`valid_cam_read`), `active == 1, mode == "free"` | `DSBX_QA_F4_Probe.c:253-270`; `DSBX_CamClient.c:237-319`. |
| `samples[].free_pow` | `int` (opcional) | `[ASSUMPTION]` `camClient.m_FreePow` (`DSBX_CamClient.c:26`), si una sonda extendida lo emite. |

**Reglas del oráculo (`fc4`):**
Cada subpaso (`fast`: `pow = 6`, `v = 320,0 m/s`; `slow`: `pow = -3`, `v = 0,625 m/s`) se evalúa independientemente y se agregan (`FALLA > INCONCLUSO > PASA`):
1. **Paso realizado (`INCONCLUSO` si falta):**
   - Si `pulses_recorded` está presente y es `< 10` → `INCONCLUSO` (`fc4_*_pulsaciones_insuficientes_repetir`).
   - Ventana cinemática: desde el primer cambio en `(x_mm, z_mm)` hasta el último, exige `>= FC4_MIN_MOVING_SAMPLES` (`4` muestras, `[ASSUMPTION]`) y duración `>= FC4_MIN_STEADY_MS` (`300,0 ms`, `[ASSUMPTION]`). Sin movimiento suficiente y sin `free_pow` → `INCONCLUSO` (`fc4_*_sin_movimiento_repetir`). Si hay `free_pow` sin movimiento ni `pulses_recorded` y `free_pow` nunca varió desde su valor inicial (ni llegó al esperado) → `INCONCLUSO` (`fc4_*_sin_cambio_ni_pulsaciones_repetir`).
2. **Evaluación:**
   - Si `free_pow` está presente: su valor final debe ser exactamente `6` (`fast`) / `-3` (`slow`); si no → **`FALLA`** (`fc4_*_free_pow_incorrecto`).
   - Si hay ventana cinemática: se descartan el primer y último paso (rampa de pulsación/suelta) si el interior cubre `>= 100 ms` y se calcula `v_avg_mps = ΣΔh / ΣΔt` y `mult = v_avg_mps / 5.0`. Debe caer en `±FC4_SPEED_REL_TOL` (`±15 %`, `[ASSUMPTION]`: `fast` en `[272,0, 368,0] m/s`, `slow` en `[0,53125, 0,71875] m/s`, separando con amplio margen las potencias vecinas `2^5`/`2^7` y `2^-2`/`2^-4`). Fuera de banda → **`FALLA`** (`fc4_*_velocidad_fuera_de_cota`). Si `max_gap_ms > 250,0 ms` dentro de la ventana y no hubo `FALLA` → `INCONCLUSO`.

---

## 6. `fc5.json` (criterio `fc5` — brief §6.1:115)

Acredita que HUD y barra rápida permanecen ocultos en modo libre (salvo el aviso de marca «Pose N marcada», que vive en `WorkspaceWidget`), y que «Salir» (`UADsbxFcExit`, Retroceso) devuelve el control y el HUD previo en `< 1 s` (y la vista al jugador si `view_pos_m`/`player_pos_m` están presentes).

```json
{
  "pre_free_hud": {
    "t_ms": 9900.0,
    "hud_visible": true,
    "quickbar_visible": true,
    "hud_flags_mask": 0,
    "aux_vis_mask": 127
  },
  "paso_libre": {
    "instruccion": "Con la cámara libre activa, comprueba HUD/barra rápida ocultos y pulsa Espacio una vez para el aviso de marca.",
    "t_inicio": 103000.0,
    "t_fin": 106000.0,
    "samples": [
      {
        "t_ms": 103100.0, "frame": 5100, "source": "client_frame_log",
        "cam_active": 1, "mode": "free",
        "hud_visible": false, "quickbar_visible": false,
        "hud_flags_mask": 391, "aux_vis_mask": 0,
        "control_disabled": true, "menu_open": false,
        "mark_hint_visible": false
      }
    ]
  },
  "paso_salir": {
    "instruccion": "Pulsa Retroceso (Salir) para soltar la cámara libre y recuperar control y HUD.",
    "t_inicio": 106000.0,
    "t_fin": 108500.0,
    "t_exit_key_ms": null,
    "samples": [
      {
        "t_ms": 106100.0, "frame": 5250, "source": "client_frame_log",
        "cam_active": 1, "mode": "free",
        "hud_visible": false, "quickbar_visible": false,
        "hud_flags_mask": 391, "aux_vis_mask": 0,
        "control_disabled": true, "menu_open": false,
        "view_pos_m": [6150.0, 160.0, 7600.0], "player_pos_m": [6100.0, 148.0, 7600.0]
      },
      {
        "t_ms": 106150.0, "frame": 5251, "source": "client_hud_log",
        "cam_active": 0, "mode": "",
        "hud_visible": true, "quickbar_visible": true,
        "hud_flags_mask": 0, "aux_vis_mask": 127,
        "control_disabled": false, "menu_open": false,
        "view_pos_m": [6100.0, 149.7, 7600.0], "player_pos_m": [6100.0, 148.0, 7600.0]
      }
    ]
  }
}
```

| Campo | Tipo y unidad | Origen en el código / Notas |
|---|---|---|
| `pre_free_hud` | `{"t_ms", "hud_visible", "quickbar_visible", "hud_flags_mask", "aux_vis_mask"}` (capturado antes de `camera.free`) | Reutiliza `stop_restore.json["pre_play_hud"]` (`qa/F4_EVIDENCIA.md:364-370,410`) `[ASSUMPTION]`. |
| `paso_libre`, `paso_salir` | Pasos humanos (`instruccion`, `t_inicio`, `t_fin`, `samples`) | `DSBX_QA_F4_Probe.c:192-299`; `DSBX_CamClient.c:208-235,433-437,835-1035`. |
| `paso_salir.t_exit_key_ms` | `float \| null` (opcional) | `[ASSUMPTION]` instante monotónico de la pulsación física de Retroceso si el runner la captura. |
| `cam_active`, `hud_visible`, `quickbar_visible`, `hud_flags_mask`, `aux_vis_mask`, `control_disabled` | Reutilizan exactamente `qa/F4_EVIDENCIA.md:332-338` y máscaras `387`, `4095`, `127` (`qa/f4_eval.py:140-142`) | `DSBX_CamClient.c:4,55-62,835-1035`; `DSBX_QA_F4_Probe.c:192-299`. |
| `mode` | `"" \| "free" \| "path"` (opcional; si viene `read`, debe coincidir) | `DSBX_CamClient.c:25,262`; `camera_live.py:84-91`. |
| `mark_hint_visible` | `bool` (opcional) | `[ASSUMPTION]` `m_MarkHint && m_MarkHint.IsVisible()` (`DSBX_CamClient.c:41,570-585`). |
| `view_pos_m`, `player_pos_m` | `list[float]` de 3 finitos (opcionales en pareja) | `DSBX_QA_F4_Probe.c:144,148`; `qa/F4_EVIDENCIA.md:437,439`; cota `VIEW_PLAYER_MAX_DIST_M = 5,0 m` (`qa/f4_eval.py:169`). |

**Reglas del oráculo (`fc5`):**
- **Subcriterio `libre` (`paso_libre`):**
  - En **toda** fila activa (`cam_active == 1`): `hud_visible is False`, `quickbar_visible is False`, `(hud_flags_mask & 387) == 387`, `aux_vis_mask == 0`. Cualquier violación → **`FALLA`**.
  - Antitautología: al menos una fila activa debe acreditar `control_disabled is True`; si todas son `False` → **`FALLA`** (`fc5_control_no_cortado_en_modo_libre`).
  - Cobertura (`INCONCLUSO` si no hubo `FALLA`): `>= 10` muestras activas (`FC5_MIN_FREE_SAMPLES`), ventana `>= 1000,0 ms` (`FC5_MIN_FREE_SPAN_MS`) y hueco máximo `<= 250,0 ms` `[ASSUMPTION]`.
- **Subcriterio `salir` (`paso_salir`):**
  - Transición `cam_active: 1 -> 0`: si no hay muestra inactiva, es `FALLA` (`fc5_salir_no_desactivo_camara`) solo si `t_exit_key_ms` existe y transcurrió `>= 1000,0 ms`; sin `t_exit_key_ms` es `INCONCLUSO` (`fc5_sin_salida_detectada_repetir`). Si todas las filas post-salida tienen `menu_open is True` → `INCONCLUSO` (`fc5_menu_abierto_en_salida_repetir`).
  - Cualquier reactivación (`cam_active == 1`) posterior a la primera inactiva → **`FALLA`** (`fc5_camara_reactivada_tras_salir`). Si `mark_hint_visible is True` tras salir → **`FALLA`** (`fc5_aviso_marca_sigue_visible_tras_salir`).
  - Plazo `< 1000,0 ms` (`FC5_RESTORE_MAX_MS`, brief §6.1:115): medido desde `t_exit_key_ms` (si existe) o desde la transición `[t_prev, t_end]` (sin marca de tecla, mismo tratamiento de incertidumbre que `cam02_release` en `qa/f4_eval.py:1309-1368`). Control (`control_disabled is False`), HUD exacto (`== pre_free_hud`) y vista (si viene `view_pos_m`/`player_pos_m`, `dist3 <= 5,0 m`) deben restaurarse en `< 1000,0 ms` y mantenerse estables hasta el final de `paso_salir`. Si el hueco `[t_prev, t_end]` cruza el segundo → `INCONCLUSO` (`fc5_incertidumbre_supera_plazo`).

---

## 7. `neg_busy.json` (criterio `neg_busy` — brief §6.1:116)

Mientras un camino está sonando (`active == 1, playing == 1, mode == "path"`, sin otra orden en vuelo en el backend), el runner envía `camera.free` y comprueba con `camera.read` antes y después que el mod rechaza con `rejected/busy` (`DSBX_CamClient.c:353-356`, `DSBX_Peer.c:1278-1291`) sin alterar el camino en curso.

```json
{
  "before_read": {
    "t_ms": 110000.0,
    "verb": "camera.read",
    "status": "done",
    "read": {"cam": {"active": 1, "playing": 1, "mode": "path", "cam_id": "cam-02", "t_ms": 1200, "dur_ms": 6000, "pose": [6158000, 306300, 7611000, 21000, -2300, 40000], "ground_mm": 304200, "mark_seq": 1, "marks": [[1, 6150000, 152300, 7600000, 28000, -15000, 50000, 148100]]}}
  },
  "attempt_op": {
    "t_req_ms": 110050.0,
    "t_done_ms": 110090.0,
    "op_id": "rd-10",
    "verb": "camera.free",
    "args": {"f2": 1},
    "status": "rejected",
    "reason": "busy",
    "read": {}
  },
  "after_read": {
    "t_ms": 110150.0,
    "verb": "camera.read",
    "status": "done",
    "read": {"cam": {"active": 1, "playing": 1, "mode": "path", "cam_id": "cam-02", "t_ms": 1350, "dur_ms": 6000, "pose": [6158600, 306310, 7611200, 20000, -2350, 39700], "ground_mm": 304210, "mark_seq": 1, "marks": [[1, 6150000, 152300, 7600000, 28000, -15000, 50000, 148100]]}}
  }
}
```

| Campo | Tipo y unidad | Origen en el código |
|---|---|---|
| `before_read` | `camera.read` (`t_ms`, `verb`, `status`, `read` `valid_cam_read`) con `active == 1, playing == 1, mode == "path"` | `DSBX_Peer.c:1272-1277`; `DSBX_CamClient.c:237-319`; `qa/F4_EVIDENCIA.md:503`. |
| `attempt_op` | Resultado de `POST /api/camera/free {}` (`verb == "camera.free"`, `t_req_ms`, `t_done_ms`, `op_id`, `status == "rejected"`, `reason == "busy"`, `read == {}`, `args` opcional `{"f2": 1}`) | `server.py:906-910`; `camera_live.py:238-239`; `DSBX_Peer.c:1278-1291`; `DSBX_CamClient.c:351-356`. |
| `after_read` | `camera.read` posterior (`t_ms >= attempt_op.t_done_ms`) | `DSBX_Peer.c:1272-1277`; `DSBX_CamClient.c:237-319`. |

**Reglas del oráculo (`neg_busy`):** `before_read` debe acreditar camino sonando (`active == 1, playing == 1, mode == "path"`; si no → `INCONCLUSO` `precondicion_no_playing`). `attempt_op` debe devolver `status == "rejected"`, `reason == "busy"` y `read == {}`. `after_read` debe seguir `done` con `active == 1, mode == "path"`, mismo `cam_id`, mismo `dur_ms`, `t_ms >= before_read.t_ms`, mismo `mark_seq` y mismas `marks`, y `playing == 1` (si `playing == 0` con `t_ms < dur_ms` → `FALLA`; si `playing == 0` con `t_ms == dur_ms` porque el camino terminó durante la prueba → `INCONCLUSO`).

---

## 8. Veredicto (`evaluate(run_dir)`)

`qa/fc_eval.py` expone `evaluate(run_dir) -> dict` y `evaluate_criterion(run_dir, criterion_id) -> dict` sin efectos secundarios:

```json
{
  "schema": "dsbx-fc-verdict/1",
  "verdict": "PASA|FALLA|INCONCLUSO",
  "exit_code": 0,
  "criteria": {
    "fc1":      {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "fc2":      {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "fc3":      {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "fc4":      {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "fc5":      {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "neg_busy": {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}}
  }
}
```

Agregación global (`qa/f4_eval.py:50,495-500`):
- `FALLA` (`exit_code = 1`) si al menos un criterio es `FALLA`;
- `INCONCLUSO` (`exit_code = 2`) si ningún criterio es `FALLA` y al menos uno es `INCONCLUSO`;
- `PASA` (`exit_code = 0`) **solo** si los seis criterios son `PASA`.
