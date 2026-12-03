# Tanda de Willy: bloque F5.2 (GO de la toma, B5)

2026-12-02. Bloque extra de la tanda del tráiler (`plans/2026-12-02-tanda-willy-trailer.md`), justo después de S-burbuja (bloque 2). Brief: `2026-12-02-m1-f5-tomas-2-brief.md` §5 (P1-P6), §6 y §8. Este bloque va en la rama `claude/project-thread-nxhepu` (PR #46), que ya incluye la del tráiler.

## Antes (Claude, por RC, sin manos)

- Clon con `core.autocrlf=false` (la regla M12 rechaza CRLF).
- Compilar núcleo y adaptador de Expansion en DayZDiag: `script.log` de servidor y cliente sin errores `DSBX`. Es la primera vez que compila el código de Neon (`DSBX_TakeServer.c`, `DSBX_TakeClient.c`, `DSBX_TakeEngine.c`, `DSBX_ExpEngine.c`); si no compila, se arregla antes de seguir y no se gasta tu tiempo.
- Chernarus, escena de 2 actores de Expansion a 10-20 m del director: `a1` con movimiento (camino ONCE) y `a2` con gesto de los 8 certificados; cámara de 2 claves o más.

## Lo que necesita tus manos y ojos (unos 10 minutos)

Claude arranca servidor y cliente, deja la web abierta en Estudio → Tomas y te avisa en cada paso. Entre toma y toma Claude vuelve a aplicar la escena (cada toma pide la escena recién aplicada).

1. **P1 y P5, tres tomas seguidas (no tocas nada).** Claude pulsa Preparar y Rodar tres veces. Al final la web enseña «Variación en 3 tomas» con `a1` y `a2`. Lo que se busca es «cumple ≤ 100 ms» en los dos.
2. **P2, parar desde la web.** En la cuarta toma Claude pulsa Parar a los 3 s. Tú miras la pantalla del juego y dices si recuperas el control (moverte con WASD) en menos de un segundo.
3. **P3, tecla Fin.** En la quinta toma, a los 3 s, pulsas **Fin** en el teclado del juego. Dices si recuperas el control en menos de un segundo. Después, con el chat abierto (tecla Intro), pulsas Fin otra vez: no debe pasar nada.
4. **P6, final natural.** En la sexta toma no tocas nada. Cuando la cámara acaba su camino, dices si vuelve el control y el HUD.
5. **P4 (no tocas nada).** Claude para el backend con una toma rodando y mira en los logs que la toma acaba `parada:hombre_muerto`, que la cámara se suelta y que el permiso de daño vuelve.

Si Fin ya hace algo en tu perfil de controles de DayZ, dilo antes del paso 3: en los presets vanilla está libre, pero no se ha mirado tu perfil ni otros mods.

## Lo que mide Claude

- P1: `variacion` en `pasa` para los 2 actores. Si sale `falla`, antes de tocar el canal se separa la causa: entrega (`cam_lo`/`cam_hi` varían más de 100 ms) o Expansion (`a_lo`/`a_hi`). Si es la entrega, se abre el brief de la hora común (decisión del 2026-10-26).
- P5: `q4_ok` cierto en las 3 tomas, y `eAIBase.s_eAI_FTO` vuelve a su valor (2) tras cada toma.
- Un vídeo corto de P1 para el expediente de B5.

## Resultado

**Pasa: P1-P6 en la misma partida, sin nadie delante.** Willy, 2026-12-03, 19:11, DayZDiag 1.30.164.423, las siete tomas de `qa/live/f52_partida.py --tecla-motor`, árbol limpio. Los números son de esa partida, juzgada por `qa/f52_eval.py`, que se congeló antes de escribir el runner.

| Criterio | Resultado | Medido |
|---|---|---|
| P1 | Pasa, justo | Variación entre las tres tomas: 98 ms en `act-01` (camino ONCE) y 81 ms en `act-02` (gesto); el tope es 100. En las otras partidas con el arreglo salió 63-75 y 68-71. Antes del arreglo, `act-01` variaba 256-325 ms. Diagnóstico en `plans/f52-p1-diag/` |
| P2 | Pasa | Stop a los 3,0 s: `parada:web`; control, HUD y vista de vuelta en 183-316 ms; el segundo stop da 409 y no cambia nada |
| P3 | Pasa | Fin a los 3,3 s: `parada:juego`, con todo de vuelta en 136 ms como mucho. Con el chat abierto y sin toma viva, no hace nada |
| P4 | Pasa | Backend cortado: `parada:hombre_muerto` al caducar el lease (3,0 s), cámara suelta a los 1,5-1,7 s de parar el backend y permiso de daño restaurado |
| P5 | Pasa | `q4_ok` en las tres tomas (`halt=1`) y `s_eAI_FTO` en 2 antes y después |
| P6 | Pasa | Final natural a los 10 s: control, HUD y vista de vuelta en menos de 216 ms |

**Cómo se pulsa Fin.** `SendInput` llega a `KeyState`, pero no dispara acciones UAInput. DayZDiag 1.30 trae `SyncedOverride` (`#ifdef INPUT_OVERRIDE`), que sí llega a `Input.LocalPress`, lo que lee `DSBX_TakeClient`, siempre que la ventana del juego esté delante. Lo hace la sonda del cliente. Lo que así no se prueba es la tecla física: el juego tiene Fin asignada a la acción, y `--tecla-manual` sirve para probarla a mano.

**Otras dos cosas que salieron:**
- Las teclas del mod no se cargaban: los botones iban dentro de `<actions>` y tienen que ir en un `<preset>` hermano de `<inputs>`. Además `kBack` y `kSubtract` no existen; son `kBackspace` y `kSubstract`. Afectaba también a la cámara libre.
- DayZ abre solo el menú de pausa cuando la ventana pierde el foco. Con un menú abierto el mod ignora Fin, como debe, y la medida se estropea: la sonda lo cierra.

**Sin medir:** retail, otros mods cargados, la tecla física y un vídeo de P1.
