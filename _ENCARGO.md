# ENCARGO fix5 (S-perf) — primera partida real FALLO PRF-02/PRF-06: un solo cambio que lo arregle (sin gastar otra partida de 15 min)
Worktree `C:\tmp\dsbx-sp-sperf-fix4real`, rama `ds/sperf-fix4-rebased`, HEAD 62b00c8 (a0a9f6a + oraculo sellado bc5b31a). MODO NO INTERACTIVO, offline. NO commit/push, NO lances DayZ, NO mates procesos, NO red.
Material en `_encargo\fix5\`: `neon_consejo_sperf5.txt` (LEELO ENTERO: diagnostico y brief de Neon; son HIPOTESIS que debes VERIFICAR con la evidencia), evidencia real de la partida (verdict.json, scenario.jsonl, step_fixture_polls.jsonl, final_snap.json, manifest.json, server_script_excerpt.txt, run_log_tail.txt), `fix19_wake_backend.patch` y `Exp_Backend_fix19_version.c` (arreglo de S3 ya con APTO de Sol: DsbxWakeActor = m_FSM.StartDefault() si el estado es Dormant, llamado en CreateActor y SetEmote), `neon_s3_consejo.txt`.

## Resultado real (portatil 21:01-21:16, sin operador)
PRF-01/03/04 pass (el arreglo float32 del warmup funciona). PRF-02 FALLA: emote cb1101 inactive, roam_min_step_m=0, 'unexpected foreign entity in census (2.0)' en cp=0 de cada paso, census_dynamic_n=37 vs roots/entities 35/45, geometry object 4 fuera de (7477.5, 7525.0), alive_roots_n 52!=53. PRF-06 falla (parte N6 es esperada sin operador; mira 'N1-N5 census invariance not shown'). PRF-05 missing. Causa principal confirmada en el log del servidor: eAIBase pasa a 'dormant ALTERNATE' (Eva:1112, HITCH 92 s) -> FSM parado -> sin emotes ni roaming.

## Pasos (VERIFICA cada hipotesis de Neon con la evidencia antes de aplicar; si no se sostiene, dilo en el RECIBO)
1. Wake: porta el arreglo de S3 a `qa/probe/DayZSandbox_QA_Expansion/scripts/4_World/DSBX_QA_Exp_Backend.c` (DsbxWakeActor en CreateActor y SetEmote) y anade wake tambien para ROAM (al iniciar y al mantener waypoints), sin reiniciar una FSM ya activa. Reutiliza el codigo de `Exp_Backend_fix19_version.c`.
2. Duplicacion de actores: Neon sospecha que `perf_step_apply` crea los `actors_n` del banco y luego `_ActorDriver.start()` -> `act_scene_apply` crea OTRO juego (foreign = actors_n en cp=0). Compruebalo en `qa/s_perf_run.py` y la sonda `DSBX_QA_X_Perf.c`/`DSBX_QA_X_Actor.c`; elimina la duplicacion/fuga si es real.
3. SeaChest idx 4 en (7477.5, 7525.0): verifica en final_snap/step_fixture_polls la posicion real vs spawn y corrige la colocacion si es un desplazamiento de la sonda.
4. alive_roots off-by-one (52!=53): determina que entidad muere en la ventana (muerte cruzada zombi/animal) y protege (SetAllowDamage(false) o separacion) SOLO si la especificacion del brief (`DayZSandbox_dev/plans/2026-11-14-m1-f0.3-s-perf-brief.md`) lo permite; si no, documentalo para el Auditor.
5. PRF-06 / N6 en cleanup: `skipped_foreign_containers_n=2`, `preserved_ancestors_n=1`; `_snap_all` en `s_perf_run.py` solo inyecta (`inject=1`) en la pagina 0. Verifica y corrige.
6. Antes de dar por bueno: ejecuta el offline (abajo). Anota en el RECIBO como validar barato en real: `DSBX_QA_FASES=S0,S2` (~2 min).

## Write-set
`DSBX_QA_Exp_Backend.c`, `DSBX_QA_X_Actor.c`, `DSBX_QA_X_Perf.c` (si procede), `qa/s_perf_run.py`, `qa/fake_ext_perf.py`, `qa/fake_ext_actor.py` (solo si hace falta), y tests NUEVOS fuera de los ficheros del oraculo (p.ej. `qa/tests/test_s_perf_fix5.py`).
NO TOCAR (oraculo sellado bc5b31a; `check_oracle_files` lo comprueba): `qa/s_perf_eval.py`, `qa/tests/test_s_perf_offline.py`, `qa/s_perf_mutants.py`, `qa/fixtures/*` del oraculo S-perf. No toques `qa/s3_eval.py`. Ningun test existente debe debilitarse.

## Aceptacion
`cd DayZSandbox_dev; C:\Python314\python.exe -m pytest qa/tests -q -k "perf and not TestE2E"` verde (la base daba 360 passed) y `qa/tests/test_s3_impl_safety.py` verde; tests nuevos en rojo al revertir cada arreglo. Escribe `_encargo\fix5\RECIBO.md`: por cada punto 1-5 verificacion (dato de la evidencia), cambios fichero:linea, y lo que NO pudiste confirmar.