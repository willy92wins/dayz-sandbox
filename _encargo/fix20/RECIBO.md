# RECIBO fix20 (S3) — wake por tick para impedir la re-dormancia

Worktree `C:\tmp\dsbx-sp-s3-fix19r`, rama `ds/s3-fix19-rebased`, HEAD `aa2ee55` (fix19e).
Sin commit/push, sin lanzar DayZ, sin red. Python `C:\Python314\python.exe`; cwd `DayZSandbox_dev`.

## Cambios (fichero:linea)

- `qa/probe/DayZSandbox_QA_Expansion/scripts/4_World/DSBX_QA_Exp_Backend.c:204`
  `ai.DsbxWakeActor("tick");` dentro de `override vector CurrentWaypoint(PlayerBase actor)`,
  antes de `return ai.GetGroup().GetCurrentWaypoint();`. Es la bomba de wake por tick; no toca la
  ruta de cancelacion ni el cierre END/sticky (el override solo se usa como getter sin efectos).
- `qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c:3843`
  helper `KeepEmoteActorAwake(DSBX_QA_EmoReq req)`: sale si no hay req/actor o fase `done`/`settled`;
  si no pide `DSBX_QA_ActorRegistry.Get().CurrentWaypoint(req.m_Actor)`.
- `qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c:3879`
  llamada `KeepEmoteActorAwake(req);` en `OnTick`, antes de `TickEmote(req, timeslice)`, solo para
  reqs no-`done` (mismo bucle de jobs activos que ya existia).
- `qa/fake_ext_actor.py:106` `DORMANT_FREEZE_KEYS = {"nod","shrug","move","come"}` (evidencia mini:
  son los que superan el letargo y quedan congelados).
- `qa/fake_ext_actor.py:244-284` `_probe_wakeup_info`: detecta `"tick"` leyendo
  `DsbxWakeActor("tick")` en el cuerpo `CurrentWaypoint` del `.c` (ok sigue exigiendo definicion +
  setemote; create/setemote se mantienen).
- `qa/fake_ext_actor.py:606` `Req.frozen(now)`: gesto ligado (`cb_present`/`playing`) y no cancelado,
  de una clave congelable, con `is_dormant`.
- `qa/fake_ext_actor.py:846-916` `Req.tick`: calcula `frozen`; marca `dormant_retired`; bloquea los
  cierres naturales (`sticky_due`, `stuck_move_timeout_due`, `finite_due`, `finish_due`) mientras
  `frozen`; a `start_tick + finish_timeout` cancela como `TickActive` real (`X_Actor.c:3753`).
- `qa/fake_ext_actor.py:1029` `self.tick_wake`; `:1070` `is_dormant` = sin waypoints y
  `(now - last_wake) >= DSBX_QA_DORMANT_MS` (ya no hay atajo `wakeup_ok`); `:1087` `note_wake`;
  `:1092` `_req_keeps_awake`; `:1379` `last_wake` al crear actores; `:1618` wake por tick para reqs
  con job/post_job vivo; `:545,749,791` `note_wake` en SetEmote/req_tick diferido; `:910` cancelacion
  por `finish_timeout` solo si congelado.
- `qa/tests/test_s3_fix19_e2e.py:72` (a) `test_e2e_mini_without_tick_wake_reproduces_nod_never_finished`
  y `:63-68` `_no_tick_wake_source` (elimina solo lineas con `DsbxWakeActor("tick")`); `:92` (b)
  `test_e2e_mini_with_wakeup_passes_and_cancel_after_start_enqueues_stop`.
- `qa/tests/test_s3_impl_safety.py:1765` clase `TestS3Fix20DormantTickWake`: `:1792` estatico
  (pump en `CurrentWaypoint`, llamada en `OnTick` antes de `TickEmote`), `:1804` sonda real declara
  `tick`, `:1810` mutante sin tick congela nod hasta `finish_timeout`, `:1835` positivo acaba
  `cb_normal`/`terminado`.

## (a) ROJO literal — `.c` SIN wake por tick

`test_e2e_mini_without_tick_wake_reproduces_nod_never_finished` (mini S0,S1,S4,S5, `DSBX_QA_DORMANT_MS=550`):

```
mutant_lines_without_tick=True
mutant_keeps_setemote=True
== (a) SIN wake por tick ==
rc=1 verdict=FALLA
S3-04 {"detail": "nod:never_finished", "id": "S3-04", "status": "fail"}
S3-07 {"detail": "ok", "id": "S3-07", "status": "pass"}
S3-08 {"detail": "ok", "id": "S3-08", "status": "pass"}
S3-09 {"detail": "ok", "id": "S3-09", "status": "pass"}
```

Reproduce la real: arranca (setemote wake) pero vuelve a Dormant y nunca hay OnFinish normal; el
stop de cancel_after_start si se encola (S3-08/09 pass, `stop_op_id` presente).

## (b) VERDE literal — `.c` CON wake por tick

`test_e2e_mini_with_wakeup_passes_and_cancel_after_start_enqueues_stop`:

```
== (b) CON wake por tick ==
rc=2 verdict=INCONCLUSO
S3-04 {"detail": "ok", "id": "S3-04", "status": "pass"}
S3-07 {"detail": "ok", "id": "S3-07", "status": "pass"}
S3-08 {"detail": "ok", "id": "S3-08", "status": "pass"}
S3-09 {"detail": "ok", "id": "S3-09", "status": "pass"}
```

`INCONCLUSO`/rc=2 es por las fases omitidas a proposito (`DSBX_QA_FASES=S0,S1,S4,S5`, lo espera el
test); los checks pedidos (8 gestos de S3-04 + S3-07/08/09) pasan.

## (c) Mutacion ejecutada — quitar el wake por tick pone ROJO safety

Copia del `.c` real sin la linea `ai.DsbxWakeActor("tick");` en
`%TEMP%\opencode\DSBX_QA_Exp_Backend_no_tick_wake.c` y `DSBX_QA_EXP_BACKEND` apuntando a ella:

```
$ pytest "qa/tests/test_s3_impl_safety.py::TestS3Fix20DormantTickWake::test_with_tick_wake_nod_finishes_normally"
F                                                                        [100%]
qa\tests\test_s3_impl_safety.py:1837: in test_with_tick_wake_nod_finishes_normally
    self.assertTrue(ext.tick_wake, ext.wakeup)
E   AssertionError: False is not true : {'ok': True, 'reason': '', 'definition': True,
    'setemote': True, 'create': True, 'tick': False}
1 failed in 0.16s
```

Falla por la razon correcta (AssertionError, `tick: False`), no por SyntaxError del mutante.

## Aceptacion ejecutada

```
$ pytest qa/tests/test_s3_fix19_e2e.py qa/tests/test_s3_impl_safety.py qa/tests/test_s3_04_finished_after_cancel.py -q
105 passed, 6 subtests passed in 167.83s (0:02:47)

$ python ..\_encargo\fix20\check_oracle.py
ok True problems []
```

## No verificado / caveats

- No se ejecuto DayZ (prohibido por el encargo): el wake por tick solo esta validado offline (fake +
  E2E) y por lectura de `eaistate_dormant.c`/`X_Actor.c`; falta la confirmacion in-game.
- `test_s3_offline.py` no forma parte de la aceptacion y no se toco. Sus E2E `r20_e`/`r20_f` exigen
  arbol git limpio y con este trabajo sin commit dan `git_dirty` (INCONCLUSO); el resto de la suite
  offline ejecutado (`S3E2ETests`, incluidos r7_16/reg_honest/runner_without_peers) pasa.
