# Council S-toma: consolidado v0.1 (2026-12-02)

Pregunta: cómo dejar bien el GO sincronizado de la toma (B5, F5 parte 2) para grabar el tráiler de NexoBases con NPC. Issue #45.
Lanes ciegas: Claude (escrita antes de leer las demás), Grok grok-4.6, Muse muse-wonder-1.0, «argon» (en realidad Gemini 4 Neon high: agy 1.5.22 ya no sirve Argon), DeepSeek V4.1 Flash en el GX10. Salidas en `out/`.

## Hechos que comprobé en el código (ctx = `claude/m1-integracion`, sonda de #42)

| # | Hecho | Lo trae | Comprobado |
|---|---|---|---|
| H1 | La sonda `DSBX_QA_X_Take.c` tiene vacíos `OnTick`, `OnJobEnd`, `OnRpc`, `OnShutdown`, `TickArm`, `TickSrvWatch` y `TickCliWatch` | Neon | sí, `:549-552`, `:1036-1038` |
| H2 | En la sonda, el «despacho» de `actor_2` solo escribe la fila `dispatch`; no ordena nada al actor | Muse, Neon | sí, `:2228-2236` |
| H3 | `cli_safety_exit` lleva en `aux_n` la edad del lease en ms, y el evaluador lo usa como número de frame | Muse, DeepSeek | sí, `:1460-1466`; extracto del evaluador |
| H4 | El cliente falso solo mueve la mirada si hay un `stop_tick`, y en la rama de caída tras efectos nunca lo hay | Muse, Neon, DeepSeek | según las tres lanes (no lo he reproducido) |
| H5 | Ya hay una medida real del motor: sonda combinada v10, del 25-nov en el portátil. Con FTO 0 y precarga HALT→ONCE, la variación fue de [29, 93] ms en movimiento y de [33, 95] ms en gesto. Con FTO 2 no se cumple ni con hora común: [188, 285] ms | Muse, Neon | sí, `s-toma-brief.md:494-500` |
| H6 | `DSBX_ExpEngine.c` no toca el FTO, mide los gestos desde `m_CreatedMs` y arranca ONCE/LOOP en `actor.apply` | Neon, Muse | sí (FTO y `m_CreatedMs` en `:273-281`) |
| H7 | `DSBX_CamClient.Play` arranca en el acto, y `Tick` termina en `m_Dur` sin llamar a `Stop()`, así que el control no vuelve (D2) | Neon, Muse | sí, `:261-276` |

H1 y H2 tumban el plan de jugar la sonda tal cual, que proponían Claude (paso 2) y DeepSeek (Partida A). Esa sonda no recibe el GO en el cliente, no muestrea y no mueve al actor del gesto. Para usarla habría que escribir su núcleo, es decir, un segundo producto.

## Decisiones

| Fila | Decisión | Votos | Base |
|---|---|---|---|
| D1 | Diagnóstico: el GO **nunca se ha medido**; la FALLA es del arnés offline y del oráculo en la rama de caída tras efectos (TOM-06), no del canal | 5/5 | H1-H4 |
| D2 | Canal: **RPC del servidor** en el mismo tick que las órdenes de los actores. La hora común solo entra si la partida mide más de 100 ms de variación atribuible a la entrega | 5/5 | #4, B5 y H5: la variación la pone Expansion (FTO), no la entrega |
| D3 | No se arregla ni se completa el arnés de S-toma (16 000 líneas) ni la sonda. **S-toma deja de ser la puerta de B5**: B5 se mide sobre el código de producto de F5 parte 2, con un observador ligero | 4/5 (Claude, Grok, Muse, Neon). DeepSeek, en contra: arreglar el arnés y jugar S-toma r9 | H1 y H2 dan la razón a la mayoría. Pide decisión de Guillermo, porque cambia la puerta del plan v2 (S-toma antes de F5); no cambia el texto de B5 |
| D4 | La exigencia de mirada tras el pulso en la caída de TOM-06 se queda en S-toma archivado. En producto, la caída tras efectos se prueba con `parada:hombre_muerto`, una transición, permiso restaurado y cámara suelta, y la recuperación de control se mide con la tecla y el stop web (cliente conectado) | 3/5 (Grok, Muse, Neon); DeepSeek la mantendría; Claude la movía a F5 | El oráculo no se debilita: deja de aplicarse a la sonda archivada |
| D5 | Q4 entra en producto: en `prepare/arm`, despertar al actor, FTO 0 y waypoints en HALT; el GO solo pasa a ONCE y fija el reloj de los gestos (`m_TakeStartMs`) | Muse, Neon, Grok, DeepSeek | H5, H6 |
| D6 | Cámara: `Load` sin activar, arranque al recibir el GO, descarte del GO viejo, tardío o con otro hash, y `Stop()` al terminar el camino durante una toma (D2) | Muse, Neon, DeepSeek | H7 |
| D7 | Parada: stop web, tecla #33 (borde único, ignorada con menú o chat, reintento cada 250 ms hasta el acuse), hombre muerto por lease y una función terminal única e idempotente que restaura el `SetAllowDamage` guardado y cancela la petición de gesto pendiente | 5/5 | B5 |
| D8 | Medida: el servidor anota el tick del GO y, por actor, el intervalo del comienzo (movimiento ≥ 0,05 m; gesto `OnState` 0→≠0). El cliente anota `go_recv` y el intervalo de activación de la cámara. Se hacen 4 `clock.ping` antes y después (anchura ≤ 40 ms o INCONCLUSO). `take_skew.py` calcula δ por intervalos y la variación entre tomas (PASA ≤ 100, FALLA si la cota inferior supera 100, INCONCLUSO entre medias), y la web muestra δ ± ε por actor | Claude, Grok, Muse, Neon | Reutiliza el diseño de S-toma (R5-N10), no su código |
| D9 | Se descarta el campo reservado `sched_cli_ms = 0` en `TAKE_GO` (Neon, DeepSeek): añadirlo cuando haga falta es barato | descartado por R25 | — |
| D10 | Fuera de este arreglo: melee de TOM-04 (sí se guarda y restaura el permiso de daño), reasignación de la tecla (S0b), reinicio con reintento en vuelo (S3d), el caso de identidad de TOM-07, cues de Expansion más allá de cancelar la petición pendiente y el reset B6 fino | 4/5 | R25; no salen en el tráiler |

## Plan

1. **Brief y oráculo de F5 parte 2** (Claude, familia distinta de la del implementador). Incluye el falso del producto con cola RPC de un tick, los tests de `take_skew.py` (positivo, jitter de 160 ms, Δθ de 120 ms, sin muestra negativa), los mutantes y el guion de partida. Nada se implementa sin esto (R26).
2. **Implementa Neon** (agy gemini-4-neon-high), contra el oráculo congelado. Neon fue lane de este council y escribió la r8 del oráculo de S-toma, pero no escribe el oráculo de F5-2, así que no choca con E9.
3. **Revisa Sol** (Codex), y además se prueba: gate offline en la nube (unittest, build, e2e), mutantes y compilación del PBO en DayZDiag.
4. **Partida en Willy**, agrupada con la tanda del tráiler (S-burbuja, F4-2 y ambiente): 3 tomas con reset, 1 actor en movimiento y 1 con gesto, stop web, stop con tecla y una caída tras efectos. Si la variación supera 100 ms por la entrega, se hacen en la misma sesión 3 tomas con hora común (para eso haría falta el código de reserva, así que esa sería una segunda partida). Estimación: 1 partida, 2 si sale la hora común o si DayZDiag falla.

## Riesgos (de las lanes; se miden en la primera partida)

- Dormant y FTO > 0: se registra `dormant_b` y `fto` en arm y en el GO; alarma si el movimiento llega más de 150 ms después del GO.
- Burbuja de red: sigue al cuerpo del director, no a la `staticcamera` [inferido]. Se registra la distancia entre el director y cada actor, y se cruza con S-burbuja.
- FSM de gestos: `requested→playing` por actor; si es lo que concentra la variación, el arreglo es la precarga, no el canal.
- Frames del cliente y tirón al crear la `staticcamera`: entran en la cota.
- `PlayerControlDisable(INPUT_EXCLUDE_ALL)` puede tragarse la tecla: se prueba en los 5 primeros minutos.
- Un keepalive (`deliver=0`) puede inflar Δθ [Neon, `DSBX_Peer.c:1598-1614`].
- **Tráiler:** los planos de construcción, inventario y saco de dormir (05, 06, 08, 09 y 10) piden más gestos que los 8 del catálogo de Expansion. Se ruedan con un jugador humano o con una coreografía más simple (Neon). Lo tiene que ver Guillermo con el storyboard.

## Disenso fuerte (literal)

DeepSeek: «No debilitar el oráculo para que pase. La respuesta de mirada es una prueba válida; se arregla la evidencia, no el predicado.» Respuesta: el predicado no se debilita, porque la sonda a la que se aplica se archiva (H1). La recuperación de control se sigue midiendo en partida con la tecla y el stop web.
