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

Pendiente.
