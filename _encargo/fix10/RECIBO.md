# RECIBO fix10 — Grok (offline)

No me declaro PASS. Cambio el sello de la sonda: `DSBX_QA_Stamp.c` sigue en `"unstamped"` (RP recalcula con `sellos.py` y empaqueta).

## Causa raiz (A y B, misma)

El bloque de fix7 en `DoEmoteRun`, **antes** de `StartJob`, hacia:

`EndStickyEmote` + `m_Callback.Cancel()` + `EmoteManager.ServerRequestEmoteCancel()` si `em.m_Callback || em.m_bEmoteIsPlaying`.

`ServerRequestEmoteCancel` (`P:/scripts/4_world/classes/emotemanager.c:1275-1280`) solo escribe `CALLBACK_CMD_GESTURE_INTERRUPT` (-3) en un `SJ_GESTURE_REQUEST`. `OnSyncJuncture` (`emotemanager.c:560-623`) deja `m_DeferredEmoteExecution = gestureID`. En `Update`, si ya hay `m_Callback` (`emotemanager.c:445-447`), corre `InterruptCallbackCommand` (`InternalCommand(CMD_ACTIONINT_INTERRUPT)`).

Ese juncture **no es sincrono**. Tras un gesto ya terminado (shrug/tauntthink) las banderas pueden seguir vivas un tick; el interrupt queda en cola y se aplica al **callback del clap nuevo**. Entonces:

- S3-04: clap arranca (`start_tick` vivo, `em_is_playing=1`, `em_cb_present=1`) y el FINISH a 1800 ms (`DSBX_QA_X_Actor.c` TickActive + `DsbxEndAdditive` con `CMD_ACTIONINT_FINISH`) no produce `OnFinish`.
- S3-08/09: las filas del job siguiente leen `em.m_bEmoteIsPlaying` vivo (`BuildEmoRow`); `never_starts` ve `em_is_playing=1` desde la primera fila, `CreateInHands` no deja el pesado (`hands_empty_b=1`), `start_tick=0`; al timeout `BeginCancel` no deja `cleanup_tick` si el callback zombie no cumple `CleanupConditions`. El runner no emite `job_stop` si no hay fila `en_curso` (`s3_run.py:592-615`) → `stop_no_enq`.

`ServerRequestEmoteCancel` **no** pone `m_bEmoteIsPlaying`; lo deja el callback. `OnEmoteEnd` (`emotemanager.c:491-502`) lo baja a false cuando ya no hay callback.

## Cambio

Un solo arreglo: **no** encolar interrupt al arrancar el job. Solo leftover con `m_Callback` (o `m_bEmoteIsPlaying` residual): `EndStickyEmote` (FINISH) y fase `wait_clear` un tick o mas, **antes** de hold / `IssueRequest`. El interrupt sigue en `BeginCancel` y `TickCancelling` (cancel real del caso).

- `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c:2551-2556` `wait_clear`
- `:2584-2646` `NeedsStickyWait` / `ClearStickyLeftover` / `ProceedAfterClear` / `TickWaitClear`
- `:3132-3136` tick de `wait_clear`
- `fake_ext_actor.py:1137-1166` leftover = FINISH, `wait_clear`, sin analogo de interrupt
- `test_s3_impl_safety.py:657-` negativos de la ruta quitada + secuencia shrug→clap→move→never_starts→cancel_after_start

## Tests (cwd DayZSandbox_dev)

```
python -m pytest qa/tests/test_s3_impl_safety.py -q
..............................................                           [100%]
46 passed in 0.19s

python -m pytest qa/tests/test_s3_offline.py -q -k S3CheckNegativeTests
.............                                                            [100%]
13 passed, 259 deselected in 11.78s
```

## sha256

| fichero | sha256 |
|---|---|
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c` | `5B6622E687D672F8AD5022A5971EF473B815D57D87BFF692BD84BC92E41A7B06` |
| `DayZSandbox_dev/qa/fake_ext_actor.py` | `D771CA407E208CBC296A487B14BF4343536673E124BB370A3E5B2A241D874088` |
| `DayZSandbox_dev/qa/tests/test_s3_impl_safety.py` | `7DB5DB17B739EDE4AAEDDD33A808AF7C093C36BAB5656869CECCDE684AB30B5B` |

## LO QUE NO PUDE VERIFICAR

Comportamiento in-game (clap tras shrug, never_starts con WoodenLog, cancel_after_start con fila en curso, sello empaquetado). Los e2e los corre RP en checkout limpio. No jugué la partida 7; cause raiz sobre codigo vanilla + descripcion del encargo.
