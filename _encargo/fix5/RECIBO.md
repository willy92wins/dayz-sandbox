# RECIBO fix5 (S-perf) — un solo cambio, verificado offline

Estado: cambios en worktree, **sin commit/push**. No se lanzo DayZ ni se uso red.
Verificacion mecanica: `perf and not TestE2E` verde (398 passed, 849 deselected, 110 subtests) y
`test_s_perf_fix5.py` 19/19. Las 11 mutaciones de reversión dejan el test correspondiente en ROJO.

## Resumen de la causa raiz (verificada, no solo hipotesis)

`perf_step_apply` creaba los actores del banco con `CreateObjectEx` (sin grupo ni registro en la
extension Actor). Despues `_ActorDriver.start()` llamaba `act_scene_apply`, que creaba **otro** juego
de actores registrado en `m_Actors`. Resultado:

- el censo independiente veia `actors_n` entidades ajenas al probe (`foreign=2/4/7` en `cp=0`);
- el probe medía sus propios actores (sin grupo/waypoints), por eso `roam_min_step_m=0` y
  `emote_cb_id_n=0`: los gestos y el ROAM iban a los actores de `act_scene_apply`, no a los medidos;
- `finish()` borraba con `act_reset` los actores registrados, pero los de `perf_step_apply` no estaban
  registrados: `ObjectDelete` directo sobre `eAIBase` sin `ReleaseActor` los dejaba vivos (fuga).

El arreglo es un unico camino: Perf crea/registra sus actores en la extension Actor, el driver ya no
crea un segundo juego y no borra en `finish` (el siguiente apply o el cleanup de N6 los borra por el
registro). Sobre ese unico juego se aplican wake, pin y clasificacion N6.

## Punto 1 — Wake (Dormant)

Evidencia: `_encargo/fix5/server_script_excerpt.txt:11-30` muestra `dormant ALTERNATE` (p.ej.
`eAI_SurvivorF_Eva:1112` linea 11) y HITCH de `92690.6ms` (linea 14) / `94514.8ms` (linea 30); tambien
varios `0x...` por clase, consistente con actores duplicados de varios pasos.

Cambios:
- `qa/probe/DayZSandbox_QA_Expansion/scripts/4_World/DSBX_QA_Exp_Backend.c:29` `DsbxWakeActor`:
  solo si `m_FSM.IsInState("Dormant")`, `Print` y `m_FSM.StartDefault()` (nunca reinicia FSM activa).
  Llamadas en `CreateActor` (:79), `AddWaypoint` (:165), `SetBehaviour` (:178), `SetEmote` (:226).
- `qa/probe/DayZSandbox_QA/scripts/4_World/DSBX_QA_W_Actor.c:66` virtual `WakeActor` (no-op en base).
- `qa/probe/DayZSandbox_QA_Expansion/.../DSBX_QA_Exp_Backend.c:231` override `WakeActor` -> `roam_tick`.
- `qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c:1916-1918`: en `TickBehaviour`, si
  `m_Mode == "ROAM"`, `backend.WakeActor(ent)` en cada tick (el waypoint ya esta en el grupo; el actor
  vuelve a Dormant ~550 ms sin jugadores/combate).

`DSBX_QA_W_Actor.c` no estaba en el write-set sugerido: se toca solo para añadir el virtual a la base
(evita un acoplamiento directo Perf->Expansion y compila en ambos modsets). Justificado en el diff.

## Punto 2 — Duplicacion de actores y fuga

Evidencia: `_encargo/fix5/verdict.json` reasons:
`step fixture cp=0: unexpected foreign entity in census (2.0)`, `inc1 ... (4.0)`, `inc2 ... (7.0)`;
`census_dynamic_n=37 vs roots/entities 35/45`; y `roam_min_step_m=0.0` / `emote callback 1101 inactive`.
`final_snap.json` conserva 2 roots/1 child/3 entities y `census_foreign_n=6` tras el cierre: la fuga
sobrevive al cleanup.

Cambios:
- `qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Actor.c:523` `BenchActorCreate` (backend
  `CreateActor`, alta en `m_Actors`, `NoteMutation`).
- `.../DSBX_QA_X_Actor.c:557` `BenchActorRelease`: `ReleaseActor` + `ObjectDelete` + baja de `m_Actors`.
- `.../DSBX_QA_X_Perf.c:1821` `perf_step_apply` crea actores con `BenchActorCreate` y `RegisterRoot`
  (:1782); ya no usa `SpawnRoot`/`FLAGS_AI` para kind 4.
- `.../DSBX_QA_X_Perf.c:1095` `DeleteActorEntity` y `:850` usado en el borrado kind 4 de `ClearScene`.
- `qa/s_perf_run.py:444` `_ActorDriver.start`: solo `act_observe` + jobs; sin `act_reset`/`act_scene_apply`.
- `qa/s_perf_run.py:513-538` `finish`: para los jobs ROAM, deja vivos los actores. Necesario para N6:
  con `act_reset` el snapshot de inyeccion no tenia actor donde poner el Rag de la prenda
  (`preserved_ancestors_n=1`). El halt de movimiento lo hace `OnJobEnd` -> `StopActorMotion`
  (`DSBX_QA_X_Actor.c:3158-3168`), asi que quedan quietos para N1-N5.
- Fakes: `qa/fake_ext_perf.py:573,856` registra los actores del banco en el sibling Actor;
  `qa/fake_ext_actor.py:695` `bench_register`. Si se revierte el runner, `act_scene_apply` choca con
  los ids ya registrados (`busy`) y el test lo detecta. Se elimino el helper muerto `_actor_rows`
  y las constantes `ACTOR_CLASS_*` de `s_perf_run.py` (solo servian al `act_scene_apply` retirado).

## Punto 3 — SeaChest fuera de su posicion de spawn

Evidencia: `_encargo/fix5/verdict.json` reasons `geometry object 4.0 is not at its spawn position
(7477.5, 7525.0)` en fixture, y los analogos de inc1 (objeto 49) e inc2 (objeto 117). El evaluador
resuelve el ordinal por identidad dentro del checkpoint, no por orden de fila:
`qa/s_perf_eval.py:1712-1738`; el objeto 4 es el 4.o kind 1 y su base contractual es (7477.5, 7525.0).
No es un desfase de ordinal: con el juego duplicado eliminado el ordinal ya es el del fixture, y el
chest sigue derivando por `ECE_PLACE_ON_SURFACE`.

Cambio: `qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Perf.c:1144` `PinObjects` reafirma
`(m_BaseX,m_BaseY,m_BaseZ)` de cada kind 1; se llama en `DriveScene` (:1159) y justo antes de leer en
`DoSnap` (:2046). No se quitan flags del brief.

## Punto 4 — alive_roots off-by-one

Evidencia: `verdict.json` reasons `step inc1: row[20] alive_roots_n=52.0 != 53` y
`step inc2: row[3] alive_roots_n=69.0 != 70`: un root muere a mitad de ventana. La evidencia entregada
no incluye las columnas por fila de la ventana, asi que **no puedo identificar la entidad concreta**
(no hay `alive_b` por root en `scenario.jsonl`/`step_fixture_polls.jsonl`). El brief no mide combate y
exige conteos vivos constantes, pero solo documenta la proteccion del director (N11).

Cambio: `.../DSBX_QA_X_Perf.c:1106-1116` `RegisterRoot` fija `SetAllowDamage(false)` en todos los roots
(kind 1-4) tras posicionar; proteccion uniforme, sin tocar flags. Si el Auditor considera que el brief
solo permite proteger al director, este es el punto a revisar: la alternativa (separar grupos) no se
aplico para no alterar la geometria contractual.

## Punto 5 — N6 y paginacion

Evidencia: `verdict.json` N6: `got skipped_foreign_containers_n=3`, `preserved_ancestors_n=0`,
`census_foreign_n=3` (esperado 2), y el `final_snap` con 2 roots/1 child/3 entities. La clasificacion
recursiva contaba al actor como contenedor (3) y no como ancestro (0).

Cambios:
- `.../DSBX_QA_X_Perf.c:693` `ForeignDirectN` (hijos directos ajenos); `ClearScene` (:739-870)
  clasifica primero directos -> `skipped_foreign_containers_n` (chest + prenda) y ancestros ->
  `preserved_ancestors_n` (actor); el borrado kind 4 usa `DeleteActorEntity` (:850).
- `.../DSBX_QA_X_Perf.c:2051` el Rag se crea dentro de una prenda del actor (kind 5, `m_Owner`);
  fallback al inventario del actor solo si ninguna prenda lo acepta.
- `.../DSBX_QA_X_Perf.c:973` `CountCensus` ahora cuenta raices dinamicas para `dynamic_n` y, aparte,
  las identidades ajenas inyectadas (`m_N4ForeignRef`, `m_ForeignChest`, `m_ForeignGarment`) para
  `foreign_n`, sin enumerar inventarios ajenos (las prendas por defecto del actor no son carga de la
  sonda y no deben dar `foreign>0` en snapshots limpios). Sin esto, con los Rag dentro de contenedores
  propios el snapshot N6 no podia dar a la vez `census_foreign_n=2` y `dynamic_n in (roots, entities)`
  (`qa/s_perf_eval.py:_snap_coherence`). Es la lectura del §3.2 del
  brief: censo del mundo = registrados; ajenos aparte. `perf_preflight` rechaza si
  `dynN > 0 || forN > 0` (`:1532`) para no perder carga ajena dentro de un contenedor estatico.
- N4: el runner pide snapshots con `qa_fault=foreign_present` antes/despues del rechazo, pero la
  sonda real lo ignoraba (solo el fake lo simulaba): sin fugas previas, el rechazo `area_not_clear`
  se quedaba sin estimulo observado. `EnsureN4Foreign`/`ClearN4Foreign` (`:926`, llamados desde
  `DoSnap` y `ClearScene`) crean un unico Rag ajeno en un contenedor propio y lo retiran en el
  snapshot limpio; entre pre y post el id es estable.
- `qa/s_perf_run.py:327` las paginas > 0 del snapshot piden `inject=0`; solo la pagina 0 inyecta
  (evita `foreign_injected_b=1` en paginas siguientes).

## Tests ejecutados

```
cd DayZSandbox_dev
C:\Python314\python.exe -m pytest qa/tests -q -k "perf and not TestE2E"
# 398 passed, 849 deselected, 110 subtests passed

C:\Python314\python.exe -m pytest qa/tests/test_s_perf_fix5.py -q
# 19 passed
```

`qa/tests/test_s3_impl_safety.py` no existe en esta rama (`git ls-files` vacio): no se pudo ejecutar
ese criterio de aceptacion.

Mutaciones comprobadas (fichero, reversion aplicada, test que queda ROJO):

| # | Reversion | Test |
|---|-----------|------|
| 1 | `DeleteActorEntity(rec.m_Ref)` -> `g_Game.ObjectDelete` | `test_clear_scene_libera_actores_por_bench_release` |
| 2 | insertar `_actor_call(ctx,"act_scene_apply")` en `start` | `test_start_no_crea_ni_resetea_el_banco` |
| 3 | insertar `_actor_call(ctx,"act_reset")` en `finish` | `test_finish_deja_vivos_los_actores_para_n6` |
| 4 | `_snap_page(...,page_idx,0,...)` -> `inject` | `test_snap_injecta_solo_la_primera_pagina` |
| 5 | quitar `_register_bench_actors(act_n)` | `test_apply_registra_los_actores_del_banco` |
| 6 | quitar `PinObjects()` de `DriveScene` | `test_pin_objects_en_drive_y_snap` |
| 7 | quitar `backend.WakeActor(ent)` en ROAM | `test_roam_despierta_cada_tick` |
| 8 | Rag en inventario del actor en vez de la prenda | `test_inyeccion_coloca_rag_en_prenda_del_actor` |
| 9 | quitar el guard `if (ent && ent.GetHierarchyParent())` del censo | `test_censo_separa_raices_de_carga_ajena` |
| 10 | `if (dynN > 0 \|\| forN > 0)` -> `if (dynN > 0)` en preflight | `test_censo_separa_raices_de_carga_ajena` |
| 11 | desactivar `if (snapFault == "foreign_present" \|\| snapFault == "n4_foreign")` | `test_n4_crea_y_retira_el_estimulo_ajeno` |

## No verificado / pendiente

- No se compilo Enforce ni se ejecuto DayZ: la validacion C es estatica (tests) + revision de firmas.
- N6 con operador (`bench_reset_foreign`) no se puede validar offline; sin operador se espera
  `partial_foreign_content` y cierre no vacio (fallo esperado de PRF-06).
- N4: el estimulo `foreign_present` ya existe en la sonda real (un Rag ajeno en un contenedor propio)
  y en el fake; no se pudo observar en una partida real dentro de este encargo.
- PRF-05 `missing` era consecuencia de PRF-02 invalido (`qa/s_perf_eval.py:3979-3980`); no encontre un
  defecto propio de PRF-05. Deberia calcularse cuando PRF-01..04 sean validos.
- No se identifico la entidad concreta que moria (punto 4); se protegio a todos los roots.
- La suite completa `qa/tests -k "not TestE2E"` supero 15 min y se corto por timeout; el subconjunto de
  aceptacion y los tests nuevos quedaron verdes.
- Validacion barata en real (cuando toque): `DSBX_QA_FASES=S0,S2` (~2 min) para preflight + fixture y
  comprobar `foreign=0`, `roam_min_step>0`, `emote_cb=1101` y geometria del objeto 4.
