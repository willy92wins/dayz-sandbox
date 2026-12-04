# RECIBO fix14 — Grok (offline)

No me declaro PASS. El sello de la sonda sigue en `"unstamped"`; RP recalcula y empaqueta.

## Causa raiz

`CanPlayEmote` (`P:/scripts/4_world/classes/emotemanager.c:1034`) es false si `!IsEmotePlaying()` y `GetCommandModifier_Action()` no es null. En p10 el shrug (finito) arrancó y no llamó OnFinish; `ForceClearSticky` (fix11) ponía `m_Callback=null` y no tocaba el modificador. Desde `wait_clear timeout` todos los jobs loguean `cmd_mod=1 proc=0`. Eso deja `can_play_emote_b=0` (S3-08 `stop_no_enq`, S3-09 `hands_still_blocked`). `IsProcessing`/wait_inv de fix12 no es la causa.

API vanilla usada: `Human.GetCommandModifier_Action()` (`P:/scripts/3_game/human.c:1603`), `HumanCommandActionCallback.InternalCommand` + `Cancel()` (`human.c:338-342`), `CMD_ACTIONINT_FINISH`/`END` (`dayzplayer.c:726-727`), `EmoteManager.EndCallbackCommand` (`emotemanager.c:848-860`).

## Cambios

1. `ReleaseCommandModifier` (`DSBX_QA_X_Actor.c:2717-2730`): FINISH, END y `Cancel()` sobre el modificador vivo. `ForceClearSticky` (`:2770`) y `TickCancelling` (`:3731`) y `SafetyCleanup` lo llaman además de `m_Callback=null`.
2. `CleanupConditions` (`:3379-3382`) y el tope de `TickCancelling` (`:3746-3750`): no hay `cleanup_tick` con `cmd_mod` vivo. `NeedsStickyWait`/`TickWaitClear` esperan también el modificador. Prints `wait_clear` y `cleanup` llevan `cmd_action`/`cmd_mod`.
3. Gestos no sticky: FINISH cada 500 ms desde 4000 ms (`DSBX_QA_ACT_FINITE_FINISH_MS`, `TickActive` `:3680-3691`, `Print("[DSBX_QA] finite_finish ...")`). Sticky sigue desde 1800 ms. Oráculo sin tocar.
4. Fake + tests de cmd_mod acotado y shrug sin OnFinish hasta ≥4 s. `wait_inv` se mantiene (no estorba). cleanup_tick veraz de fix13 se mantiene.

## Tests (cwd `DayZSandbox_dev`)

```
python -m pytest qa/tests/test_s3_impl_safety.py -q
..........................................................               [100%]
58 passed in 0.24s

python -m pytest qa/tests/test_s3_offline.py -q -k S3CheckNegativeTests
.............                                                            [100%]
13 passed, 259 deselected in 12.11s
```

Gate `_encargo/fix14/diag_fix14.py` (sys.path `C:/tmp/dsbx-sp-s3-impl24/DayZSandbox_dev/qa`, evidence `C:\tmp\dsbx-m1-noche\s3_partida\diag_fix14_evidence`). RC 0. `run/verdict.json` checks S3-00..S3-12 pass, `error` null. Mutante `no_clear_on_stop_after_start`: FALLA S3-09 `cancel_after_start:pending_request_not_cleared`.

## sha256

| fichero | sha256 |
|---|---|
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c` | `14327966BBF0A44A2A39A814C4955C72FCB2D27D75E91B9F825151307C34C20F` |
| `DayZSandbox_dev/qa/fake_ext_actor.py` | `42773A7346F6E028F031DA5281553F84A275116CAE1B8F16DEAAB1C16CAB5679` |
| `DayZSandbox_dev/qa/tests/test_s3_impl_safety.py` | `E6F11C29B0FD0EDD7526424136FF8332EA25B74D1A52D3A1C35B011ACEDBBE08` |

## LO QUE NO PUDE VERIFICAR

Que `Cancel()` del modificador libere `GetCommandModifier_Action()` en el motor en el mismo tick o en N ticks. Compilación Enforce. Partida 10/11 in-game. Que shrug reciba OnFinish real a ≥4 s. No commits.
