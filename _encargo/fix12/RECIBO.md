# RECIBO fix12 — Grok (offline)

No me declaro PASS. El sello de la sonda sigue en `"unstamped"`; RP recalcula y empaqueta.

## Causa raiz

### S3-04 `down:never_finished`

`StickyAdditiveKey` (`DSBX_QA_X_Actor.c:2281`) solo tenía clap y move. En p9 nod/shake/shrug/clap/move cierran `cb_normal` (clap tras 3 `sticky_finish` cada 500 ms). El job `down` (op -785) se queda `em_is_playing=1` `on_finish=0` 16 s y no hay `sticky_finish` para down.

Evidencia vanilla: `EmoteGetDown` (`P:/scripts/4_world/classes/emoteclasses/emoteclasses.c:399-408`), `EmoteCome` (`:413-421`) y `EmoteTauntThink` (`:371-380`) usan `CMD_GESTUREMOD_DOWN/COME/TAUNTTHINK` igual que clap/move. En `P:/scripts/3_game/dayzplayer.c:992-1004` esos CMD_GESTUREMOD_* están en el bloque onetime additive; nod/shake/shrug también (`:1002-1004`) **pero en p9 sí llaman OnFinish**. Conjunto sticky: clap, move, down, come, tauntthink. Finitos (sin FINISH forzado): nod, shake, shrug.

`wait_clear timeout key=come` en p9 es leftover additive de come, no un one-shot.

### S3-08 `cancel_after_start:stop_no_enq`

Job clap `cancel_after_start` (op -1067): 5 s en `pedido`, `hands_empty_b=1`, `can_play_emote_b=0`, `em_is_playing_b=0`, `em_cb_present_b=0`, `start_tick=0`, luego `agotado` y el runner no emite `job_stop`.

`CanPlayEmote` (`P:/scripts/4_world/classes/emotemanager.c:1026-1096`) con manos vacías y sin gesto sigue en false si `GetDayZPlayerInventory().IsProcessing()` (`:1078-1080`) u otras ramas (cmd action, throwing, weapon/action manager, raised, fighting, falling, surrender, mapa/condición). Tras `ClearHands` (`X_Actor.c` ObjectDelete + LocalDestroyEntityInHands) el inventario del eAI puede quedar procesando.

El `post_stop_watch` nod no reproduce un gesto nuevo: vigila la petición anterior (`StartPostStopWatch`). Un nod que sí arranca en esa vigilancia no prueba que `CanPlayEmote` ya sea true para el clap siguiente.

### S3-09 `never_starts:no_cancel_or_cleanup`

El oráculo (`s3_eval.py:3230-3234`) exige en las filas del job una posición con `cancel_req_tick_ms>0` y otra con `cleanup_tick_ms>0`. Si falta cualquiera: `never_starts:no_cancel_or_cleanup`.

`BeginCancel` pone `m_CancelReqTick`. `TickCancelling` solo pone `m_CleanupTick` si `CleanupConditions` (antes exigía `CanPlayEmote`). Tras `DropHeavy` del pesado, `IsProcessing()` deja `CanPlayEmote` en false y el tope `1000+post_watch` asentaba **sin** `cleanup_tick`.

## Cambios

1. `StickyAdditiveKey`: clap, move, down, come, tauntthink. FINISH cada 500 ms 1800–8000 se mantiene.
2. `PrintCanPlayFalse` + log `[DSBX_QA] can_play_false ...` con cmd_action, cmd_mod, throw, wpn_run, act_run, raised, fight, fall, proc, surrender, map, cond. Cada 1 s en `TickActive` mientras no arranca.
3. `InventoryBusy` (`IsProcessing`), fase `wait_inv` (tope 2000 ms) antes de `IssueRequest` si el inventario sigue ocupado, espera en `TickWaitHands` tras vaciar manos, `DropHeavy` abre plazo de inventario.
4. `CleanupConditions`: espera `IsProcessing` acotado; si no hubo callback (`m_CbInst==0`) limpia sin exigir `CanPlayEmote`. Al vencer el tope de `TickCancelling` se emite fila con `cleanup_tick`.
5. Fake: `STICKY_KEYS`, `wait_inv` + `inv_busy_until` tras cancel de hold, logs `can_play_false`.

No toqué `s3_eval.py`, umbrales ni fixtures.

## Tests (cwd `DayZSandbox_dev`)

```
python -m pytest qa/tests/test_s3_impl_safety.py -q
......................................................                   [100%]
54 passed in 0.21s

python -m pytest qa/tests/test_s3_offline.py -q -k S3CheckNegativeTests
.............                                                            [100%]
13 passed, 259 deselected in 11.64s
```

## sha256

| fichero | sha256 |
|---|---|
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c` | `BD683B7DAA666DC4C063BB616EB4F478F64B7F3C657730CD0BAAFDFEB973809F` |
| `DayZSandbox_dev/qa/fake_ext_actor.py` | `5017C172DC8D0967FDA57966402E0D94BA3946353C468B2CAF1CD195A9761E5C` |
| `DayZSandbox_dev/qa/tests/test_s3_impl_safety.py` | `90A41EA8D08228409E5ABC88FC77D172D04D4624741938C0EE3F0516105A6F44` |

## LO QUE NO PUDE VERIFICAR

Comportamiento in-game (down/come/tauntthink con FINISH, `IsProcessing` real del eAI tras ObjectDelete, que `can_play_false` muestre `proc=1`, e2e S3-04/08/09). Compilación Enforce de `GetThrowing`/`GetInputController`/`DayZPlayerInventory` en el Print. No jugué p9; las filas de -785/-1067/-979 salen del encargo, no las reabrí del jsonl. RP corre e2e. El fake no ejecuta `IsProcessing` del motor: reproduce espera + columnas.
