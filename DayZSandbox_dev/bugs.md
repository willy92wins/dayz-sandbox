# Registro de fallos

Lo que aparece fuera del alcance de una tanda, o lo que un arbitraje aplaza, se apunta aquí y no se arregla en silencio (R20).

## 2026-10-27 · SOL-24 (MEN) · `stop()` puede lanzar con un timeout negativo, y S10 no limpia si lanza

- **Origen:** cuarta revisión R21 de Sol sobre `ef7a38a2` (F0.1). Sol la puso en MAY; el arbitraje la deja en MEN y aplaza el arreglo (`AI/10_Projects/DayzSandbox/f0/2026-10-27-f0.1-fix3-arbitraje-sol.md` en el vault).
- **Dónde:** `qa/bridge_qa.py:164-166` y `qa/s_puente_run.py:196-203`.
- **Qué falla:**
  - El bucle de `stop()` lee el reloj en la condición y otra vez al calcular `left`. Si el plazo cae entre las dos lecturas, `left` sale negativo y `self.cv.acquire(timeout=min(0.05, left))` lanza `ValueError`.
  - En S10, `bridge.stop()` no tiene `finally` propio, así que esa excepción se salta `_stop_peers`, el cierre de ficheros y el borrado de perfiles.
- **Medido el 2026-10-27, forzando el reloj:**
  - la corrida sale 2 con `error.type = ValueError` (regla 2), pero sin `manifest.json`;
  - los dos `fake_peer.py` siguen vivos a los 120 s;
  - la carpeta de perfiles, que lleva las claves, queda en disco.
  Sin forzarlo no apareció en 5000 llamadas reales, con y sin carga de CPU.
- **Arreglo mínimo:**
  - acotar ese timeout a 0 como mínimo, o salir del bucle si `left <= 0`;
  - que la limpieza de S10 corra aunque `bridge.stop()` lance.
  Cada parte lleva su prueba de regresión, que falle sobre `ef7a38a2` por la conducta.
- **Cuándo:** en la próxima tanda que toque `bridge_qa.py` o `s_puente_run.py`, con su revisión R21.

## 2026-11-14 · R1-N3 (BLOQ en F0.3-0) · Reutilización de resultados cacheados entre corridas/partes sobre una sonda viva

- **Origen:** primera revisión de ChatGPT Sol sobre el brief de F0.3-0 (`R1-N3`) y revisión de código de F0.2 (`#6`, `F02-H1` en §14 del brief v4.5 de F0.3-0).
- **Dónde:** `qa/bridge_qa.py:193-195`, `qa/s_puente_run.py:382`, `qa/s_puente_eval.py:236-246` y `qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_Probe.c:891-895` en `e3f530e` / `9998c05`.
- **Qué fallaba en F0.2:**
  - `QABridge.enqueue` numeraba las órdenes implícitas desde `op-1` en cada instancia del bridge, y `s_puente_run.py` fijaba `n5-<role>-c` y `seq0 = 1000` constantes.
  - La sonda mantiene `m_Cache` (1024 entradas) y `m_RpcLog` (512 entradas) durante toda la vida de la misión sin vaciarlos al rotar la clave o la URL (P5(c)).
  - En una segunda corrida contra la misma instancia viva de la sonda, los `op_id` colisionaban con entradas cacheadas (`dup = true`) y `_mix_ok` no comprobaba `dup == false`.
- **Estado:** anotado por mandato de R1-N3 (§9 de F0.3-0) y cerrado en F0.3-0 mediante ids opacos con nonce aleatorio por parte en `f03_common.py` (§5.3) y `run_id` por corrida, exigencia de `dup == false` en `_mix_ok` y frontera `boundary_ms`/`seq0` en `S-puente` (§14 `F02-H1`).

## 2026-11-15 · S-puente · `test_point7_fault_matrix` falla según la carga de la máquina

- **Origen:** las suites completas que se lanzaron en paralelo, en varios worktrees, al orquestar los oráculos de los spikes de F0.3 (sesión de los spikes; la del núcleo está archivada).
- **Dónde:** `qa/tests/test_e2e_s_puente.py:220` (`test_point7_fault_matrix`), que corre `qa/s_puente_run.py`.
- **Qué falló el 15-nov, cuatro veces:**
  - **09:58, base `0c730f0`:** `fault='ignores_ttl'` da ERROR por `PermissionError [WinError 5]` en `Path.replace` de `dsbx_qa.json.tmp` a `dsbx_qa.json`, dentro de `_write_cfg` (`qa/s_puente_run.py:561`); y `fault='none'` da 1 en vez de 0. Había 3 suites a la vez.
  - **12:4x, base `0c730f0`:** `fault='wrong_build'` da 1 en vez de 2.
  - **13:1x, `main` en `7754ac0`:** `fault='wrong_build'` da 1 en vez de 2.
  - **13:2x, `fc24197` (sin F2), con el test aislado pero a la vez que otro en `7754ac0`:** `none` da 1 en vez de 0, y `wrong_build`, 1 en vez de 2. En `7754ac0` pasó en esa misma ejecución. No lo causa F2.
- **Estado:** el 2026-11-15 (rama `claude/s-puente-point7-estable`, PR #18) se **retiró la subida de prioridad** y se arregló N6 de raíz en el evaluador. Quedan como mitigaciones el reintento acotado de `_write_cfg` y la creación protegida de burners. M2 (`p95` con carga extrema) queda como residual del entorno.
- **Causa medida:** inanición de CPU. Bridge (hilos del proceso de la prueba) y peers falsos corrían a prioridad normal, compitiendo con cualquier otro proceso; con la máquina cargada, las latencias que mide la propia matriz se pasan de su umbral.
  - Reproducido sin tocar nada del resto: 24-32 procesos de Python girando en bucle (16 núcleos) mientras corre `s_puente_run.run`. Sin mitigación, `none` dio 1 en 3 de 3 corridas (M2 `p95 >= 1000`; N5.client `d not done`; N4.server y N6 `missing`) y `wrong_build` dio 1 en vez de 2 en 2 de 3 (M2 `fail` además de C0 `missing`; la tercera dio 2). Cada corrida tardaba 90-210 s en vez de 27 s. Con la subida de prioridad (ya retirada) y la misma carga: `none` 0, `wrong_build` 2, 29-34 s. Es una medición histórica; las mitigaciones que quedan no se han vuelto a medir con esa carga.
  - Los umbrales fallidos son contrato (M2: p95 < 1000 ms), no plazos de espera de la matriz; por eso no se tocan.
- **Subida de prioridad retirada (5 BLOQ de Sol r2, `_encargo/sol_r2.md`):**
  1. **Protección después de elevar:** la subida ocurría antes del `try` y la primera escritura; inyectando `PermissionError` en esa escritura, el runner quedaba en HIGH sin restauración.
  2. **Lectura fallida que ocultaba una subida efectiva:** `SetPriorityClass` podía tener éxito y `GetPriorityClass` devolver 0; `applied` quedaba falso y la restauración no restauraba.
  3. **Vigía fuera de plazo y bajadas abandonadas:** esperaba 2 s pero la consulta admitía 15; la revocación se marcaba antes de confirmar las bajadas y terminaba aunque fallaran.
  4. **Peer que nacía en HIGH tras la revocación:** los flags se calculaban fuera de la sección que registraba el proceso; la compensación lo bajaba después, incumpliendo la prohibición de lanzarlo elevado.
  5. **Integración real contaminante:** la prueba elevaba sin consultar el lease ni `finally`; con lease ocupado subía igualmente y, si fallaba la aserción, dejaba la suite en HIGH.
  Se quitaron `_HIGH_PRIORITY_CLASS`, `_gpu_lease_busy`, `_priority_decision`, `_PriorityBoost` (apply/lower/restore), `_lower_process_priority`, `_read_priority`/`_set_priority`/`_process_handle`/`_observed_priority`/`_priority_api`, el vigía del lease, `priority_boost.json`, los `creationflags` de prioridad de los peers y las restauraciones, junto con sus ocho pruebas. No queda ningún gancho ni flag de prioridad.
- **Causa real de N6:** desajuste entre F02-H3 y el oráculo. F02-H3 obliga al peer a comprobar el lease antes de cada efecto (`plans/2026-11-14-m1-f0.3-0-brief.md:669-673`) y el peer descarta la pose diferida si el lease caducó en el frame en que la aplica (`qa/fake_peer.py:1106-1110`). El evaluador exigía siempre la «última pose aceptada» (`qa/s_puente_eval.py:482`), así que una aceptación a 566 ms y una aplicación a 601 ms (lease 600) daban `pose is not last accepted` sin carga real. No era un fallo del peer: era el oráculo exigiendo una pose que F02-H3 manda descartar.
- **Arreglo de N6** (`_n6_pose_check` en `qa/s_puente_eval.py`): el descarte lo acredita el registro del propio peer, nunca una inferencia por tiempos.
  - **El peer falso anota el resultado al aplicar** (`qa/fake_peer.py`, `_apply`): en la entrada del `rpc_log` de cada aceptada, `apply_ms`, `apply_lease_age_ms` y `applied_b`.
    - Decide y anota con **la misma muestra** de la edad del lease.
    - La decisión P7 no cambia.
    - Las lecturas del `rpc_log` devuelven **copias** de las entradas, así que una lectura ya devuelta, o su duplicado cacheado, no cambia después.
  - **Cada registro presente se valida siempre,** aunque falten otros:
    - un registro a medias o mal formado es FALLA `malformed apply record`;
    - uno que no case con F02-H3 (aplicada si y solo si `apply_lease_age_ms <= lease_ms`) es FALLA `pose apply contradicts lease`.
  - **Con registro en todas las aceptadas:**
    - la pose leída tiene que ser la de la última aplicada; si no, FALLA `pose is not last applied`;
    - si no se aplicó ninguna, la pose de antes de la ráfaga no está en la evidencia: INCONCLUSO.
  - **Sin registro completo** (la sonda real todavía no lo da):
    - con la pose de la última aceptada, `pass`, salvo que su propio registro diga que se descartó (FALLA `pose contradicts apply record`);
    - cualquier otra pose es INCONCLUSO, nunca `pass` ni FALLA. Sin identidad de frame ni de aplicación no se acredita qué pose debía quedar: dos `recv_ms` distintos no prueban dos frames.
  - **Historia de la ronda.** Sol tumbó tres criterios intermedios:
    - el primero, de DS4.1 («el lease caducó antes de leer»), dejaba pasar a un peer que no aplicaba ninguna pose, porque en la ráfaga todas las aceptadas comparten caducidad;
    - el segundo, un margen fijo de 250 ms de aplazamiento, seguía con falsos PASS y daba FALLA a un peer lento correcto;
    - el tercero (registro solo si estaba completo, y la inferencia por dos `recv_ms`) ocultaba contradicciones con un registro parcial y daba FALLA con dos RPC del mismo frame;
    - están en `spikes/s-puente-point7/LAST_sol_delta.md` y `LAST_sol_confirm.md`.
  - No se relaja ningún otro predicado de N6: ventana de aceptados y rechazados, orden y métricas.
  - **Pendiente, fuera de este PR:** que la sonda real (`DSBX_QA_Probe.c`, `ApplyPendingPose`) anote el mismo registro. Hasta entonces, en partida un desajuste ambiguo de N6 sale INCONCLUSO, no FALLA ni PASA.
- **Pruebas de N6 y del `rpc_log` con reloj controlado** (`clock_ms_fn`, `qa/fake_peer.py:431`), en `qa/tests/test_e2e_s_puente.py`, 22:
  - **566/599:** `pass`;
  - **566/601, única aceptada:** INCONCLUSO. No se exige como última aceptada y no es FALLA, pero la pose previa no está en la evidencia;
  - **con una aplicada antes:** `pass` `pose discarded after lease expiry`;
  - **peer a 2 Hz** (frame siguiente a 800, lease 600): `pass`, sin cota de frame;
  - **FALLA:**
    - pose descartada con el lease vigente, aunque se lea después de caducar;
    - el peer que conserva la primera pose (100/400/560);
    - un descarte anotado con el lease vigente;
    - una aplicación anotada con el lease caducado;
    - la pose de una RPC rechazada;
    - una pose anterior a la última aplicada;
    - ninguna pose de la ráfaga;
  - **sin registro:** pose de una aceptada anterior o ajena, INCONCLUSO (también dos RPC del mismo frame descartadas a 800); la última aceptada, `pass`;
  - **registro parcial:** una contradicción presente es FALLA; la última anotada como descartada pero con su pose leída, FALLA; un registro a medias, FALLA;
  - **el registro que anota el peer:** valores exactos, una sola muestra de reloj en la frontera del lease (reloj que avanza en cada lectura) y lecturas que no cambian después.
- **Mitigaciones que se mantienen:** `_write_cfg` reintenta hasta 40 veces con 50 ms si `Path.replace` da `PermissionError` (`test_write_cfg_retries_a_busy_file`, `test_write_cfg_retry_is_bounded`); los burners de la prueba de carga se crean dentro del bloque protegido (`test_cpu_load_kills_partially_created_burners`).
- **Residual (M2):** con carga extrema (2 x núcleos de procesos girando, a veces con otras suites a la vez) puede fallar M2 (`p95 >= 1000 ms`) y arrastrar N5/N4/N6. Es un residual del entorno, no del código: los plazos son contrato y no se tocan. La prueba de carga corre solo con `DSBX_STRESS=1`, fuera del gate determinista; su docstring lo deja dicho.

## 2026-11-26 · F3-offline-2 · `test_apply_33_censo_checkpoint_y_deriva` lee `sent_results` sin esperar

- **Qué pasa:** la prueba (test_f2_live, F2A2Apply) lee `fake.server.sent_results` en cuanto el op llega a `observado`, pero el mod falso añade el resultado a esa lista al volver el POST (`fake_mod.py:618`), en su hilo; el mismo aviso está en `test_fake_mod.py:115`, que ya espera con `wait_until`. Con la máquina cargada (dos suites a la vez) falló 2 de 10; sola, 0 de 12 con y sin los cambios de F3-offline-2, y 0 de 30 en `39c972e`.
- **Por qué no se arregla aquí:** R20; la prueba es de F2 y no la toca esta tarea.
- **Arreglo propuesto:** esperar con un plazo a que `sent_results` tenga la entrada antes de leerla.
- **Arreglado 2026-11-28** (F3-foto, PR #33): la prueba espera con `wait_until`.

## 2026-11-28 · F3-foto · S8 de `e2e_studio.py` falló una vez con 409 en el primer `POST /api/apply` con Mayús+F8

- **Qué pasa:** en el gate de F3-foto (`aa1d92d`), S8(-) dio «primer POST /api/apply con Shift+F8 no dio 200: 409» y S9-S12 no corrieron; repetidas solas, S8-S12 pasan. En el gate de F3-web (`78e05ad`) pasó. No hay actores en esa escena, así que el cambio de F3-foto (solo con actores) no entra en ese camino.
- **Por qué no se arregla aquí:** R20; no se ha reproducido y la causa no está identificada (sospecha: un `stale_apply` como el de S7 en #31, la web aplica una rev que el backend ya movió).
- **Arreglo propuesto:** registrar el cuerpo del 409 en el guion para ver su `code` la próxima vez que salga.
- **2026-11-28:** el guion ya guarda el cuerpo del 409 en el mensaje de S8. S8 sola, 3 de 3 OK; sin reproducir.
- **2026-12-25:** salió otra vez con el PC al 100 % de CPU, y el cuerpo confirma la sospecha: `stale_apply`, «revision distinta». Repetida, S8 pasa. La web no aplica nada en ese caso; falta decidir si reintenta sola.

- 2026-11-28 F4 parte 1 (MAY, sin reproducir en partida): `DSBX_CamClient.Play` devuelve `""` (done) aunque `EnsureActiveCam` no consiga crear la `staticcamera`; la lectura diría `active 1` sin cámara. Comprobarlo en la medida de §7 del brief de F4 parte 1 antes de darle código propio.
- 2026-11-28 F4 parte 1: ninguna regla estática caza una variable local declarada dos veces en la misma función (Enforce no compila). Se coló en `StartOrderExecution` (`string verb`), arreglado a mano. Candidata a regla M21. **Hecho 2026-11-28:** regla M21 en `test_mod_static.py` (caza la versión 8c0bba5 de `DSBX_Peer.c`), con su X4.

## 2026-11-28 · F3-adaptador · la foto de actores no cabe en el cable con muchos gestos (Sol 6.2, N12)

- **Qué pasa:** un actor con 64 gestos temporizados pasa la validación del documento y del actor (su orden mide 2 354 B), pero una foto válida con 192 eventos de éxito mide 7 211 B sin la envolvente, frente a `WIRE_CAP` = 3 500 B; tres actores así dan 576 eventos y superan el tope de 512 de `actor_wire.py:114`. El adaptador guarda los eventos desde la creación (`DSBX_ExpEngine.c`, `Gestures`).
- **Por qué no se arregla aquí:** cambia la admisión de F3 (presupuesto de la foto además del de la orden, `scene_plan.py:403`); Guillermo lo dejó para otra PR (27-nov, «retoma» sobre la propuesta).
- **Arreglo propuesto:** un negativo offline del tamaño agregado con la envolvente real y que la admisión de F3 mida también la foto peor (actores × eventos por gesto).
- **Arreglado 2026-11-28** (F3-foto, PR #33): `_actor_errors` mide la foto peor de `actor.observe` con la envolvente del mod y rechaza con `actor_invalid` si pasa de `WIRE_CAP`.

## 2026-12-01 · `test_fake_mod.BR22ConfirmacionTardia.test_done_tardio_aplicado_observado_y_repetido_nada` falla a ratos

- **Qué pasa:** el `wait_until(... sent_results ... >= 2, 15)` de `test_fake_mod.py:611` no llega a 2 resultados. En la nube, sola: 2 de 6 en `main` (`26456fd`) y 1 de 6 en la rama que junta #33, #35 y #32. Es anterior a esa rama.
- **Por qué no se arregla aquí:** R20; la prueba es de F1b y la rama no toca el mod falso de ese camino.
- **Arreglo propuesto:** averiguar por qué el segundo `done` tardío a veces no se reenvía (registrar `sent_results` al fallar).

## 2026-12-01 · F3-adaptador · `DSBX_ExpansionEngine` se queda sin liberar al cerrar (P3)

- **Qué pasa:** al cerrar DayZDiag 1.30.164.423 con la head de #43 sale «Leaked 'DSBX_ExpansionEngine' script instance (1x)». La referencia estática `s_Engine` de `DSBX_ActorEngineRegistry` no se suelta.
- **Por qué no se arregla aquí:** R20; no afecta a la partida y solo se ve al cerrar.
- **Arreglo propuesto:** soltar `s_Engine` en el cierre de la misión.

## 2026-12-02 · Ambiente · `asked` cambia aunque el `apply` se rechace (P3)

- **Qué pasa:** `EnvLive._enqueue_locked` guarda `asked` al encolar. Si el mod rechaza el `apply` (`weather_unavailable`, `bad_args`) o se descarta, `GET /api/env` juzga la lectura vieja contra lo pedido que nunca se aplicó y puede decir «no coincide». La web enseña antes el rechazo, así que hoy no se ve.
- **Por qué no se arregla aquí:** R20; el brief no fija cuándo cambia `asked` y E8 solo mira `env`.
- **Arreglo propuesto:** guardar `asked` solo cuando el `apply` termina `done`, con una prueba que lo fije.

## 2026-12-02 · F4 · `Play` y `Free` dan `done` aunque no se cree la cámara (P2)

- **Qué pasa:** `DSBX_CamClient.EnsureActiveCam` devuelve `false` si `CreateObject("staticcamera")` falla, pero sus cuatro llamadas (líneas ~390, 487, 960 y 970) ignoran el valor, así que `Play` y `Free` devuelven `""` y la orden termina `done` sin cámara. Lo señaló la revisión Neon del council (N6) y está comprobado en el código.
- **Por qué no se arregla aquí:** R20; el brief de F4 no fija el motivo del rechazo y no se ha visto fallar en partida.
- **Arreglo propuesto:** si `EnsureActiveCam` falla en `Play` o `Free`, devolver `"camera_unavailable"`, con regla estática y prueba en el falso.

## 2026-12-02 · F5.2 · `take.prepare` no comprueba el vestuario ni el ambiente (P3)

- **Qué pasa:** el brief de F5 parte 2 (§3) solo comprueba en `take.prepare` la escena, las marcas y el director. Si el vestuario de un actor o el ambiente pedido no se aplicaron, la toma arranca igual.
- **Por qué no se arregla aquí:** R20 y R25; el brief lo deja fuera para no frenar el GO, y B5 no lo necesita.
- **Arreglo propuesto:** comprobar en `take.prepare` que el vestuario y `env.read` coinciden con la escena, y rechazar con un motivo propio, con prueba en el falso.

## 2026-12-02 · F5.2 · CAM_ACK aunque falle la creación de la cámara (SOL-11, P3)

- **Qué pasa:** si `EnsureActiveCam` devuelve `false`, `ApplyAt(0)` descarta el fallo, el arranque se da por activo y el cliente manda `TAKE_CAM_ACK` sin cámara. Lo señaló Sol en la revisión de F5 parte 2; no se reprodujo.
- **Por qué no se arregla aquí:** R20; va con el fallo hermano de `Play` y `Free` (entrada de F4 de arriba).
- **Arreglo propuesto:** acusar solo con la cámara activa y la primera pose aplicada.

## 2026-12-06 · Escena · un edificio alto, ya apoyado, no pasa el predicado del apply (P3)

- **Qué pasa:** con el apoyo en el suelo (`DSBX_Scene.GroundLift`), un edificio se crea con el origen a `GetBoundingCenter()[1]` sobre `gy`. En objetos, `check_apply_predicate` acepta `|y - gy|` hasta `SUPPORT_TOL_OBJETO - EPS_Q` = 1998 mm (`app/backend/scene_plan.py:49` y `:1199`), así que un `Land_*` más alto acabaría en `fallido · lectura_no_cumple` y sin actores. Por la cabecera ODOL de los p3d del juego 1.30, son 307 de los 823 `Land_*` con `scope >= 1` y p3d medidos (`|apoyo|` > 1,998 m). De los 823, 49 tienen el apoyo negativo: su origen queda bajo `gy`. Antes del apoyo pasaban, enterrados.
- **Por qué no se arregla aquí:** R20. La biblioteca de la web (`fixtures/catalog-m1.json`) solo ofrece seis `Land_*`, y el que más sube (`Land_Wreck_V3S`) se queda en 1,603 m. Pero el catálogo del mundo admite `scope >= 1` (T3-01), así que un documento escrito a mano sí puede traer uno alto. El oráculo F2P aplica 2,0 m (`qa/f2p_eval.py:95`), solo a las clases de su escena.
- **Arreglo propuesto (lo decide Guillermo):** que la fila del checkpoint lleve el apoyo y el predicado juzgue `|y - (gy + apoyo)|`, que cambia el cable; o una tolerancia por clase en el backend; o subir `SUPPORT_TOL_OBJETO`, que afloja la detección de objetos mal apoyados.
