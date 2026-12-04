# RECIBO fix16 — Grok (offline)

No me declaro PASS. Lo verifica la partida 12 en el portatil.

## Causa raiz

Clap (`EmoteConstants.ID_EMOTE_CLAP = 39`, `P:/scripts/3_game/constants.c:387`) es additive ONETIME: `EmoteClap` solo define `CMD_GESTUREMOD_CLAP` (`P:/scripts/4_world/classes/emoteclasses/emoteclasses.c:268-276`; debug `TYPE_MOD_GESTURE_ONETIME` en `plugindayzplayerdebug.c:1303`). `CreateEmoteCallback` lo monta con `AddCommandModifier_Action` (`emotemanager.c:703-706`). `CMD_ACTIONINT_FINISH` es un ending secundario que **no todas** las acciones tienen (`P:/scripts/3_game/dayzplayer.c:725-727`); el cierre vanilla de un gesto es `EndCallbackCommand` → `CMD_ACTIONINT_END` (`emotemanager.c:848-860`) o `InterruptCallbackCommand` → `CMD_ACTIONINT_INTERRUPT` (`emotemanager.c:840-846`). `sticky_finish` reenviaba FINISH (`DsbxEndAdditive`) y el clap no tenia esa transicion: `em_is_playing=1` y `GetCommandModifier_Action()` vivo. `Cancel()` de `HumanCommandActionCallback` (`human.c:338`) no basta: `EmoteCB.CancelCondition` devuelve false (`emotemanager.c:19-22`). La API de fuerza es `Human.DeleteCommandModifier_Action` (`human.c:1598-1600`).

`cmd_mod` se libero al final en p11 con `require_combat` (el combate sustituye el grafo de comando; `CanPlayEmote` falla si `IsFighting`, `emotemanager.c:1053`). Eso se reproduce en limpieza con INTERRUPT + `DeleteCommandModifier_Action`, no con FINISH.

S3-08/S3-09 `cancel_in_stopped_job` (`s3_eval.py:2713-2719`): consecuencia del clap colgado. El job `cancel_after_start` no arranca (`can_play_false cmd_mod=1`), `BeginCancel` por timeout escribe `cancel_req_tick_ms` en filas del job, luego el runner manda `job_stop` y el oraculo ve cancel en un job `stopped`. No hay defecto propio de orden de verbos del oraculo. Mitigacion: `OnJobEnd` no re-cancela si ya `cancelling`/`settled`/`done` (`job_stop_already_idle`).

**crate_cargo `cargo_n=0`:** el oraculo **no** exige cargo. `s3_eval.py` no menciona `crate_cargo` ni `cargo_n` (grep 0 hits). S3-10 solo pide clases `{"WoodenCrate","Barrel_Green"}` (`s3_eval.py:3366-3367`). `PrintCrateCargo` (`DSBX_QA_X_Actor.c:904-928`) es evidencia para el Auditor (VAL smapa4-s3); la caja se spawnea vacia (`SpawnProps`, cargo `[]` en fake). `cargo_n=0` es el valor esperado. No se cambia escena ni oraculo.

## Cambios

1. `ReleaseCommandModifier` (`DSBX_QA_X_Actor.c:2747-2766`): INTERRUPT, END, FINISH, `Cancel()`, `DeleteCommandModifier_Action`. `ForceClearSticky` (`:2791`): `InterruptCallbackCommand` + `EndCallbackCommand` + `Cancel` + `ReleaseCommandModifier`. `DsbxEndAdditive` (`DSBX_QA_W_Actor.c:290-296`): INTERRUPT antes de FINISH.
2. Tope de `TickCancelling`: `ForceClearSticky`; si `cmd_mod` sigue vivo, `m_EndCause="cmd_mod_stuck"` y Print `cmd_mod_stuck`; **sin** `cleanup_tick` mientras el modificador viva.
3. `OnJobEnd` / fake `on_job_end`: no `BeginCancel` de nuevo; Print `job_stop_already_idle`.
4. Arnes copiado a `_encargo/fix16/run_s3_partida_portatil.ps1` y `lib_reinicio_caja.ps1` (originales del paquete e54e3be / `LIB_REINICIO_SRC` sin tocar). Tras WM_CLOSE: espera 60 s servidor / 30 s cliente; `CloseMainWindow`; `Stop-Process -Id` solo si el PID sigue siendo `DayZDiag_x64` propio (hora de arranque). Log `cierre_forzado_pid=<pid> motivo=sin_respuesta_wm_close espera_s=<n>` y `evidence/cierre_forzado.json`. Parser PS: 0 errores. No se lanzo DayZ.

## Tests (cwd `DayZSandbox_dev`)

```
python -m pytest qa/tests/test_s3_impl_safety.py -q
63 passed in 1.98s

python -m pytest qa/tests/test_s3_offline.py -q -k S3CheckNegativeTests
13 passed, 259 deselected in 27.62s
```

Gate `_encargo/fix16/diag_fix16.py` (sys.path `C:/tmp/dsbx-sp-s3-impl24/DayZSandbox_dev/qa`, evidence `C:\tmp\dsbx-m1-noche\s3_partida\diag_fix16_evidence`). RC 0. `run/verdict.json` checks S3-00..S3-12 pass, `error` null. Mutante `no_clear_on_stop_after_start`: FALLA S3-09 `cancel_after_start:pending_request_not_cleared`.

## sha256

| fichero | sha256 |
|---|---|
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c` | `1454599B0384DC2AE4D4119D98C1E6D2377AC94F157647845EF60833C66031DD` |
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/4_World/DSBX_QA_W_Actor.c` | `53C83DAAB6FC2F7E034C029B836F4C9B1E5F0A1A6F061FB751815425E588BF7E` |
| `DayZSandbox_dev/qa/fake_ext_actor.py` | `8EBFF417C26CDEE73080FF8E331B18A49A9BDACF2417DB458760C70B146B8F59` |
| `DayZSandbox_dev/qa/tests/test_s3_impl_safety.py` | `2FF7211B7183A9CE9EAB4DFFEB6725FDBCDF950541EBBE182669599BBCF4CF91` |
| `_encargo/fix16/run_s3_partida_portatil.ps1` | `0ABC58FF63E0F41EC5C958132D68FABD679592DF1BDACD939254077893DE97B0` |
| `_encargo/fix16/lib_reinicio_caja.ps1` | `08D4B9AD6A917A624EE4739AA900D8DA5B8270F56B5D82DB623A7AC278B192E8` |

## LO QUE NO PUDE VERIFICAR

Que `DeleteCommandModifier_Action` suelte `GetCommandModifier_Action()` en el motor el mismo tick. Compilacion Enforce. Partida 11/12 in-game. Que el servidor de S9 en Willy cierre de verdad con Stop-Process (solo parser). No commits.
