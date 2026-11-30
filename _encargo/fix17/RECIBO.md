# RECIBO fix17 — Grok (offline)

No me declaro PASS. Lo verifica la partida 13 en el portatil.

## Causa raiz

Regresion de fix16 en `DsbxEndAdditive`: INTERRUPT incondicional. En p12 el clap cierra `cb_normal` (S3-04 clap pasa). El mismo INTERRUPT en `move` (job `151d02b530666728-773`, 69 filas) produce `OnFinish(true)` / `cb_canceled` ×6 (`peek_p12_out.txt` HIT i=63 tick=337255). El oraculo exige `on_finish=1 raw_p_canceled=0 cause=cb_normal` (`s3_eval.py:1942-1946`) → `move:never_finished`.

Ese INTERRUPT deja el comando del actor_1 en un estado que no liga el siguiente `PlayEmote` aunque `can_play_emote_b=1`: down/come/tauntthink se quedan en `pedido` 5 s y `agotado` (jobs `-876`, `-910`, `-945`). `cancel_after_start` (clap, `-1054`) igual: 34 filas `pedido`→`agotado`, `stop_op_id=None` porque `_poll_rows(_playing)` ve el trabajo ya `done` (`s3_run.py:596-603`) → S3-08 `stop_no_enq`.

S3-07: `TickWaitCombat` hacia `IssueRequest(..., sendToActor=true)` si `CanPlayEmote` (vanilla `IsFighting()`). Con FSM Expansion `FightingNow=1` y `CanPlayEmote=1`, el nod de actor_2 arranca a tick 414812 y termina `cb_normal` (`-1211` i=26) → `terminated_under_combat` (`s3_eval.py:2527-2534`). En p11 el clap colgado bloqueaba `CanPlayEmote` y S3-07 pasaba.

S3-05 urban actor_1: a 10 s `max_dist=41.6` / `oor=9220` (p11 max 12.8). Locomocion residual tras el INTERRUPT de move; ROAM no recupera el radio.

S3-09 never_starts: `cleanup_tick=368432`, last_tick=371431, delta **2999** < `QUIET_MIN_MS=3000` (`s3_eval.py:195,3316-3317`). `EndJob` al cumplir `post_watch` exacto sin fila de cierre.

Oraculo y fixtures sin tocar.

## Cambios

1. `DsbxEndAdditive` (`DSBX_QA_W_Actor.c:290-305`): INTERRUPT solo si `m_CurrentGestureID == ID_EMOTE_CLAP`; el resto END+FINISH. `ReleaseCommandModifier` sigue con INTERRUPT+Delete (limpieza, no sticky_finish).
2. `TickWaitCombat` (`DSBX_QA_X_Actor.c:3616-3626`): `IssueRequest(..., false)` y `BeginCancel(..., "rechazado")` con combate acreditado. No se manda PlayEmote.
3. Cierre settled (`:3516-3530`): `EmitEmoRow` antes de `EndJob` (last_tick >= cleanup+3000). `StopActorMotion` al cerrar, en `SafetyCleanup` y en `OnJobEnd` de gestos (`:3528`, `:3881`, `:3908`).
4. Fake: `additive_interrupt_nonclap` reproduce p12 (move `cb_canceled` + `graph_poisoned`); default off. Halt en `on_job_end` limpia poison/drift.

## Tests (cwd `DayZSandbox_dev`)

```
python -m pytest qa/tests/test_s3_impl_safety.py -q
69 passed in 1.24s

python -m pytest qa/tests/test_s3_offline.py -q -k S3CheckNegativeTests
13 passed, 259 deselected in 17.36s
```

Gate `_encargo/fix17/diag_fix17.py` (sys.path `C:/tmp/dsbx-sp-s3-impl24/DayZSandbox_dev/qa`, evidence `C:\tmp\dsbx-m1-noche\s3_partida\diag_fix17_evidence`). RC 0. `run/verdict.json` S3-00..S3-12 pass, `error` null. Mutante `no_clear_on_stop_after_start`: FALLA S3-09 `cancel_after_start:pending_request_not_cleared`. Mutante `combat_emote_as_done`: FALLA S3-07 `terminated_under_combat`.

Peek: `_encargo/fix17/peek_p12.py` + `peek_p12_jobs.py` → `peek_p12_out.txt`.

## sha256

| fichero | sha256 |
|---|---|
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c` | `407F65F501BA630244982379BBE29FE176DF66A1A1DC6D84FA3EE787213064E3` |
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/4_World/DSBX_QA_W_Actor.c` | `9706001D47D9BA05A41A586CC750B89008A8579417759789AB96F380512E6D0D` |
| `DayZSandbox_dev/qa/fake_ext_actor.py` | `2A8203F161EB9BAE7B38D5EE9FC25E7563F47F0253DEFF074EE7ED8A11644EE5` |
| `DayZSandbox_dev/qa/tests/test_s3_impl_safety.py` | `65F60666D37FDB7541948A62F52FD849DED461E8D024643FBFCE4C9FA80F376B` |
| `_encargo/fix17/peek_p12.py` | `D584B29B8C859EFD1FD67E2EDA99EA5C9B76A36F48F84C453CB345593B94795C` |
| `_encargo/fix17/diag_fix17.py` | `C9885687EA88535380603AA1FFC145604154874C69292D0602CA32728EF953F8` |

## LO QUE NO PUDE VERIFICAR

Que END+FINISH cierren `move` con `OnFinish(false)` in-game (p11 tampoco lo cerraba; el fake si). Compilacion Enforce. Partida 13. Que `StopActorMotion` suelte locomocion residual del gesto move en eAI. No commits.
