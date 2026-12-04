# RECIBO fix11 — Grok (offline)

No me declaro PASS. El sello de la sonda sigue en `"unstamped"` (`DSBX_QA_Stamp.c` / `DSBX_QA_Exp_Stamp.c`); RP recalcula con `sellos.py` y empaqueta.

## Causa raiz

**INCONCLUSO (job -851 `move`)**: `TickWaitClear` (`DSBX_QA_X_Actor.c:2704`) devolvía mientras `m_Callback || m_bEmoteIsPlaying` (`:2716-2718` antes del tope). Tras un clap que no llama `OnFinish`, esas banderas no bajan; `ProceedAfterClear` no corre, no hay `IssueRequest` ni filas, el runner espera 60 s en `running` con `rows_total_n 0`.

**Clap que no termina (S3-04, job -750)**: el bucle additive (`CMD_GESTUREMOD_*`) no dispara `OnFinish` solo; el FINISH a 1800 ms (`TickActive`, ahora `:3418-3430`) se enviaba **una vez**. En partida 6 (`4c7cb29`) el mismo clap cerró a ~3105 ms con `cb_normal`. En p7/p8 el FINISH único no produce `OnFinish`. Hipótesis:

- **H1 FightingFSM (parcial, no el clap de S3-04)**: `EngageThreat` pone `ai.m_eAI_IsFightingFSM = true` (`DSBX_QA_Exp_Backend.c:233`) y no lo bajaba. `act_reset` borra entidades (`DoReset` `:1330`) y `act_scene_apply` crea otras: el puntero reutilizado de Mirek en el log **no** prueba que el FSM sobreviva un reset. El runner pone combate en S3-06/S3-07 (`s3_run.py` `act_combat_stage` sobre `actor_2`) **después** de los gestos S3-04. H1 **no** explica el clap de p8; sí deja Eva/Mirek en FSM de combate para jobs posteriores si no hay reset. Arreglo preventivo: `ClearFighting` (`Exp_Backend.c:285-298`: `m_eAI_IsFightingFSM=false`, facción pasiva, `ClearWaypoints`) en `DoEmoteRun` si el caso no es `require_combat` (`X_Actor.c:2557`), en `DoReset` (`:1344`) y al `OnJobEnd` de `require_combat` (`:3592`). No hay API verificada de “vaciar targets” en el grupo (AddTarget 120 s, `Exp_Backend.c:230`); no llamé un `ClearTargets` no citado.
- **H2 interrupt diferido de fix7**: descartada en el arranque de p8: `DoEmoteRun` no llama `ServerRequestEmoteCancel` (fix10). Shrug terminó `cb_normal`, no `BeginCancel`. El `Cancel`/`ServerRequestEmoteCancel` sigue solo en `TickCancelling` (`:3485-3487`).
- **H3 clase de callback**: `CreateEmoteCallback` + `DsbxOnBound` (`DSBX_QA_W_Actor.c:296-302`) es el mismo camino que p6. Sin log de clase en p8 no se discrimina; el `sticky_finish` ahora imprime `ClassName()` del callback.

## Diferencia p6 (`4c7cb29`) → p8 (`53bb478`)

`git diff 4c7cb29 53bb478 --stat` (probe/tests/encargo; fixtures/s3_eval no cuentan para el arreglo):

| área | qué cambia |
|---|---|
| `DSBX_QA_X_Actor.c` | `StickyAdditiveKey` clap+move; fase `wait_clear` sin tope; FINISH a 1800 también en `move` |
| `DSBX_QA_Exp_Backend.c` | `m_eAI_IsFightingFSM = true` tras `AddTarget` (no estaba en p6) |
| `fake_ext_actor.py` / `test_s3_impl_safety.py` | leftover FINISH + tests fix7/fix10 |
| `_encargo/fix8-10` | recibos; no runtime |

Lo que p6 no tenía y p8 sí: wait_clear infinito + FSM forzado. El clap sticky a 1800 ya existía en espíritu (solo clap en p6).

## Cambios (esta partida)

1. Tope `DSBX_QA_ACT_WAIT_CLEAR_MS = 2500` (`X_Actor.c:11`). Al vencer: `Print("[DSBX_QA] wait_clear timeout ...")`, `ForceClearSticky` (`:2613`: FINISH, `EndCallbackCommand`, `OnEmoteEnd`, `m_bEmoteIsPlaying=false`, `m_Callback=null`; sin `ServerRequestEmoteCancel`) y `ProceedAfterClear`.
2. FINISH cada 500 ms desde 1800 hasta 8000 o `OnFinish` (`:3418-3430`) + `Print("[DSBX_QA] sticky_finish ...")` con clave, tick relativo, callback, playing, gesture id, fighting (`:2645-2670`).
3. `ClearFighting` como arriba.
4. Fake: `WAIT_CLEAR_MS`, `leftover_never_clears` (el leftover no baja → timeout → filas), logs de timeout/sticky.

## Tests (cwd `DayZSandbox_dev`)

```
python -m pytest qa/tests/test_s3_impl_safety.py -q
..................................................                       [100%]
50 passed in 0.20s

python -m pytest qa/tests/test_s3_offline.py -q -k S3CheckNegativeTests
.............                                                            [100%]
13 passed, 259 deselected in 12.04s
```

## sha256

| fichero | sha256 |
|---|---|
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c` | `720CE5933FC7FAA274C312BA86CB8F23E553EABFB820C424AC3CE5A065DEA18E` |
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/4_World/DSBX_QA_W_Actor.c` | `90FFA88E66327341CFC765B51564171432A9429CD14231ED7DB8C65B92F2B0B6` |
| `DayZSandbox_dev/qa/probe/DayZSandbox_QA_Expansion/scripts/4_World/DSBX_QA_Exp_Backend.c` | `D23C48089EFC6BED5BFF31136BE26576ED89B0633E6D6C5462DFE235E302557A` |
| `DayZSandbox_dev/qa/fake_ext_actor.py` | `84B6881464165AD4DF0A269EA70DBC4F64AB23A18D4FC9DA6984476BE3E61D1D` |
| `DayZSandbox_dev/qa/tests/test_s3_impl_safety.py` | `EFDDC882C090F3CC232F4FCAF1C1FEBF366FDFD2698B3F4C548A07C438D1AA23` |

## LO QUE NO PUDE VERIFICAR

Comportamiento in-game (clap sticky, wait_clear timeout, `ClassName()` en Enforce, `OnEmoteEnd`/`m_Callback=null` desde `modded`/`5_Mission`, facción pasiva vs targets vivos del grupo, e2e S3). No jugué p6/p8; H1/H3 quedan para el script log de la siguiente partida (`sticky_finish` / `wait_clear timeout`). RP corre e2e en checkout limpio. `EndCallbackCommand` vanilla (`P:/scripts/4_World/Classes/emotemanager.c:848`) asume `m_Callback` no nulo; `ForceClearSticky` solo lo llama si hay callback.
