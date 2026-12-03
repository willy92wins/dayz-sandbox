NO APTO

F5 parte 2 · PR #46 · `435ea8e` · segunda ronda de SOL. La limpieza de SOL-02 afecta a actores que nunca se precargaron. SOL-12 todavía puede parar actores de otra generación.

| ID | Estado | Fichero:línea | Evidencia ejecutada |
| --- | --- | --- | --- |
| SOL-01 | ARREGLADO | `DSBX_TakeServer.c:354–399` | Actor muerto, motor no disponible y fallo de despacho dan `actor_lost`, cierran la toma y omiten `TAKE_GO`. El control sano despacha actor y RPC en ese orden, con el mismo tiempo y frame del servidor. [Node](f5take2-sol-r2-repro/flujo_enforce.cjs#L274) |
| SOL-02 | NO ARREGLADO | `DSBX_TakeServer.c:104–126,296–315,673–685` | Lease y `Shutdown` restauran el FTO previo. El fallo en el segundo actor revierte el primero y conserva `bad=["marks"]`. **Falla** al vencer el lease de una `preparada` con `bad=["marks"]` que nunca precargó. `EndTake` recorre todo el elenco, pasa al actor sano de `ONCE` a `HOLD` y gasta la generación. La limpieza debe limitarse a actores que la toma precargó. [Node, controles](f5take2-sol-r2-repro/flujo_enforce.cjs#L225) · [Node, fallo](f5take2-sol-r2-repro/flujo_enforce.cjs#L515) |
| SOL-03 | ARREGLADO | `take_live.py:271–283,345–355` | READY retenido hasta el primer rechazo. Dos ARM separados al menos 250 ms y ambos lados quedan `armada`. T19c sin READY termina `fallida/cam_not_ready`. [Python](f5take2-sol-r2-repro/ready_tardio.py#L12) |
| SOL-04 | ARREGLADO | `DSBX_TakeServer.c:626–650` | Fin en `preparada` da `parada:juego`, restaura el FTO y acusa. Repetir Fin vuelve a acusar sin duplicar `TAKE_END`. ARM posterior se rechaza. [Node](f5take2-sol-r2-repro/flujo_enforce.cjs#L342) |
| SOL-05 | ARREGLADO | `DSBX_TakeClient.c:146–170`, `DSBX_CamClient.c:376–382` | El END natural recibido a 1940/2000 ms deja la cámara activa y `Tick` la suelta al llegar a 2000 ms. END antes de arrancar cancela el GO y `parada` suelta la cámara en el acto. [Node](f5take2-sol-r2-repro/flujo_enforce.cjs#L357) |
| SOL-06 | ARREGLADO | `DSBX_ActorOps.c:52–82,143–145`, `DSBX_TakeServer.c:240–264` | Con un actor anterior aún registrado, solo el vigente entra en validación, precarga, GO, Q4 y Stop. [Node](f5take2-sol-r2-repro/flujo_enforce.cjs#L415) |
| SOL-07 | ARREGLADO | `DSBX_ExpEngine.c:718–738,787–853`, `DSBX_TakeServer.c:179–187` | LOOP y ONCE sin grupo dan `halt=0`. ONCE precargado sin recarga y HOLD sin camino dan `halt=1`. F3 admite 9 actores, la toma los rechaza antes de tocar FTO o actores y con 8 publica las 8 filas de Q4. [Python](f5take2-sol-r2-repro/tope_q4.py#L11) · [Node](f5take2-sol-r2-repro/flujo_enforce.cjs#L308) · [Node, tope](f5take2-sol-r2-repro/flujo_enforce.cjs#L400) |
| SOL-08 | ARREGLADO | `take_live.py:141–174,227–247` | Retuve el primer `take.skew` hasta preparar la segunda toma. Las tres muestras quedaron en secuencia y la tercera publicó `variacion.tomas=3`. [Python](f5take2-sol-r2-repro/skew_tardio.py#L12) |
| SOL-09 | ARREGLADO | `take_skew.py:30–37,51–53` | Siete valores inválidos de `kind` y el sustituto UTF-16 aislado en `take_id` dan `False`. La lectura válida da `True`. [Python](f5take2-sol-r2-repro/skew_tipo_invalido.py#L13) |
| SOL-10 | ARREGLADO | `take_live.py:433–441`, `DSBX_TakeServer.c:340–350` | Con el primer GO pendiente de acuse, el segundo POST da `409 take_state`, queda una orden y ambos lados siguen `rodando`. El GO repetido en el mod no vuelve a despachar. [Python](f5take2-sol-r2-repro/go_duplicado.py#L12) · [Node](f5take2-sol-r2-repro/flujo_enforce.cjs#L291) |
| SOL-12 | NO ARREGLADO | `DSBX_TakeServer.c:105–129,189–196,229–242`, `DSBX_SceneOps.c:1400`, `DSBX_ExpEngine.c:373–378,416,638–654` | Sustituir en la misma generación y repetir tras el fin dan `bad=["scene"]` sin precarga nueva. Reaplicar tras el fin con el mismo `rev/hash` vuelve a permitirla. **Fallan** dos variantes de sustitución detalladas abajo. [Node, casos base](f5take2-sol-r2-repro/flujo_enforce.cjs#L434) · [Node, fallos](f5take2-sol-r2-repro/flujo_enforce.cjs#L476) |

### SOL-12

- Una solicitud para A, ya gastada, devuelve `bad=["scene"]` pero antes cierra la toma preparada de B. El ensayo observa `Stop` del actor de B, `TAKE_END` de B, FTO `0 → 2` y B gastada. La comprobación de gasto debe preceder al cierre de otra toma. [Reproducción](f5take2-sol-r2-repro/flujo_enforce.cjs#L476)
- Reaplicar con la anterior aún preparada crea una generación fresca y repone al actor `ONCE` con el mismo `lid`. La siguiente preparación acepta la escena (`bad=[]`), pero el `Stop` de la toma antigua resuelve ese `lid` al actor nuevo y lo deja en `HOLD`. La limpieza debe comprobar a qué generación pertenece la instancia que para. [Reproducción](f5take2-sol-r2-repro/flujo_enforce.cjs#L497)

### ROAM

Conservar el cambio en SOL-07. El recorrido previo era parte del hallazgo. La reproducción ejecutó `HaltGroup`, `TickRoam` y `SendRoamDest`. Durante la precarga se manda `HALT` y un tick con la pausa vencida no envía destino. En el GO se carga la ruta nueva, se marca `move` y se publica `halt=0`, porque se cargó un camino al arrancar. [DSBX_ExpEngine.c:740](../../DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c#L740) · [Reproducción](f5take2-sol-r2-repro/flujo_enforce.cjs#L530)

### Resultado literal de los cuatro módulos

Desde `DayZSandbox_dev` ejecuté `python -m unittest app.tests.test_take_skew app.tests.test_f5_take app.tests.test_mod_static app.tests.test_exp_adapter_static`.

```text
...............................................................................................
----------------------------------------------------------------------
Ran 95 tests in 129.875s

OK
```

Las cinco reproducciones Python sumaron 7 pruebas, todas `OK`. El flujo en Node dio 16 casos conformes y 3 fallos (salida 1). La ejecución separada de ROAM dio `PASS` (salida 0).

### Pendiente de verificar

Node ejecutó cuerpos extraídos de Enforce con dobles, fuera de la VM de DayZ. Las integraciones Python usaron el backend real con un mod falso. Quedan la compilación con Expansion y, en partida, P1–P6, el movimiento efectivo de ROAM, las marcas reales de inicio, los RPC y la devolución de control. La prueba web TM7 queda fuera de esta ejecución.
