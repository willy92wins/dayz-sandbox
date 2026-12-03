# Tanda en partida de las herramientas del tráiler (Willy, agrupada)

2026-12-02. Todo lo que necesita DayZ para las herramientas del tráiler de NexoBases, en una sola tanda en Willy (el portátil queda para el tren). Regla de agrupar: un arranque por bloque, y si un bloque falla se repite solo ese bloque.

Rama `claude/project-thread-8qcy1x`. Antes de la tanda: compilar el mod en DayZDiag (Workbench o arranque con `-mod`) y `qa/build_core_pbo.py`; la comparación del PBO con HEAD debe listar `data/inputs.xml`.

## Bloque 0. Compilar (Claude, por RC, sin manos)

- DayZDiag servidor y cliente cargan el mod sin errores de script (`script.log` limpio de `DSBX`).
- El PBO lleva `data/inputs.xml` y `scripts/3_Game/DSBX_Env.c`.

## Bloque 1. Ambiente (Claude, por RC, sin manos)

Brief `2026-12-02-m1-ambiente-brief.md` §7. Solo servidor y cliente en Chernarus, el cliente quieto.

- Tres documentos (día despejado sin nieve; amanecer nublado con viento 8 m/s y nieve 0,8; noche con lluvia 0,5): `apply` y lecturas a 0, 60 y 300 s. Hora ±1 min avanzando, cada valor ±0,01, viento ±0,1 m/s.
- Negativos: documento sin `nieve` después del de nieve 0,8 deja `snow_m` en 800; `bad_args` no cambia nada.
- Una captura del cliente por documento.

**Lo que necesita tus ojos:** mirar las tres capturas y decir si la nieve cae en la segunda y si la luz cuadra con la hora.

## Bloque 2. S-burbuja (Claude, por RC, sin manos)

Brief `2026-12-01-s-burbuja-brief.md`. H0 primero; H1 solo si H0 falla; N1-N3. El resultado decide D6 de F4 parte 2 (si gana H1 hay una ronda corta más de código antes del bloque 3).

## Bloque 3. Cámara: F4 parte 1 §7 y S-cam pendiente (Claude, por RC, sin manos)

`play` de `cam-02` muestreado por frame (< 0,5 m y < 0,5°), fin entre 6,0 y 6,3 s, `cam-01` a < 0,05 m y < 0,5°, HUD oculto de principio a fin, `stop` devuelve el control en < 1 s. Negativos `busy` y `bad_args`.

## Bloque 4. Cámara libre FC1-FC5 (necesita tus manos, unos 10 minutos)

Brief `2026-12-01-m1-f4-camara-2-brief.md` §6.1. Claude arranca servidor y cliente y deja la web abierta; tú juegas con teclado y ratón en el cliente:

1. En la web, «Cámara libre en el juego».
2. FC2: 20 s moviéndote con W, A, S, D, Q y E (Claude mide que el cuerpo no se mueve más de 0,1 m).
3. FC3: mira al suelo y pulsa W unos segundos (la altura no cambia más de 0,05 m).
4. FC4: 10 veces rueda arriba y 10 veces rueda abajo (Claude lee el multiplicador).
5. FC1: muévete unos 50 m, pulsa Espacio («Marcar pose»), muévete unos 200 m. En la web, «Añadir a la cámara seleccionada» sobre esa marca en una cámara nueva y «Reproducir» (Claude mide la pose: < 0,05 m y < 0,5°).
6. FC5: mira que el HUD y la barra rápida están ocultos salvo el aviso «Pose N marcada»; pulsa Retroceso y di si el control y el HUD vuelven en menos de un segundo.

Negativo (Claude): `free` con un camino sonando da `busy` sin efecto.

## Riesgos que la tanda debe mirar (revisión Neon del council, N6)

- El spec mide en retail: repetir el bloque 1 y FC1 con DayZServer y cliente retail si DayZDiag pasa.
- Mapa de invierno de NexoBases: Workshop 3303988563, «Early Winter or late Fall in Chernarus» (cynep, 17 PBO, 1,6 GB). Retirado del Workshop; en Willy está en `steamapps\workshop\content\221100\3303988563` (versión de Steam del 2026-12-01). El mundo sigue siendo `chernarusplus` (amplía la clase, sin `.wrp` nuevo). No trae misión; las misiones de DayZServer tienen `cfgweather.xml` con `enable="0"`.
- Ese mod controla el clima por script (`modded class ChernarusPlusData`, `WeatherOnBeforeChange`): lluvia y niebla a (0, 0), nubes a (0,07, 1) y nevada con umbrales propios. Hipótesis: con `MissionWeather(false)` y `SetWeatherUpdateFreeze(true)` el Studio manda. Prueba en el bloque 1 con el mod cargado: aplicar lluvia, niebla y nieve, releer a 60 y 300 s; si vuelven a 0, la hipótesis cae y hace falta un ajuste en `DSBX_Env.c`.
- #43: `Play` y `Free` dan `done` aunque falle crear la `staticcamera` (comprobado, en `bugs.md`); que una cámara fija de una clave no dé 422 al preparar la toma [por verificar].
- Fuera de la tanda, para el plan del rodaje: segunda cuenta de Steam (05, 06, 08-10), Studio solo en `127.0.0.1` (no apunta a un NexoBases remoto), mapa 2D vanilla y reset frente a banderas y sacos persistentes.

## Salida

Veredicto por bloque en este fichero, §Resultado. Si un bloque falla, se parte y se repite solo esa parte.

## Resultado

- Bloque 2 (S-burbuja), 2026-12-03: válido, gana H2 (rangos de red a 6000 en `serverDZ.cfg`, todo visible hasta 5 km en < 0,1 s; H1 no mueve la burbuja). D6 de F4 parte 2 sin código, así que no hay ronda extra antes del bloque 3. Pendiente: medir CPU y FPS del servidor con esos rangos (en el bloque 3 o en el ensayo de los aéreos).
- **Bloque 1 (ambiente), 2026-12-03 20:04, Willy, DayZDiag: pasan los 8 criterios en la misma partida** (`qa/live/amb_partida.py` en 22fa65a, árbol limpio, juzgada por `qa/amb_eval.py`, congelado antes del runner).
  - Los tres ambientes (día despejado, nieve a las 07:30 y lluvia a las 23:58) se leen igual que lo pedido a los 0, 60 y 300 s: fecha, nubes, niebla, lluvia, nieve y viento. El reloj avanza a ×1 y cruza la medianoche bien.
  - `/api/env` da la misma respuesta en las diez lecturas. Los dos negativos no cambian nada: sin nieve en el documento se conserva la que había, y `bad_args` deja el ambiente como estaba.
  - Las capturas las mira una persona: el evaluador no juzga lo que se ve.
  - Sin medir: retail y el mapa de invierno de NexoBases, que fija el clima por script.
- **Bloque 4 (cámara libre), 2026-12-03 20:22, Willy, DayZDiag: pasan FC1-FC5 y `neg_busy` en la misma partida, sin nadie delante** (`qa/live/fc_partida.py` en a8ec475, árbol limpio, juzgada por `qa/fc_eval.py`, congelado antes del runner).

  | Criterio | Medido |
  |---|---|
  | FC1 | Marca a 81 m del inicio, 257 m más de vuelo y `play`: la cámara vuelve a la marca al milímetro (el cable redondea a 1 mm) |
  | FC2 | 24,8 s moviéndose en las seis direcciones, unos 20,6 m en cada una; el cuerpo no se mueve (0,0 m) |
  | FC3 | Mirando 40° hacia abajo y avanzando 15,5 m, la altura no cambia (0,0 m) |
  | FC4 | Diez más rápido: ×64,07 (320,4 m/s; se esperan 320). Diez más lento: ×0,126 (0,630 m/s; se esperan 0,625) |
  | FC5 | HUD oculto salvo el aviso de marca; «Salir» devuelve control, HUD y vista en 103 ms |
  | `neg_busy` | `free` con un camino sonando da `busy` sin efecto |

  - Las teclas las pulsa la sonda con `SyncedOverride` (`#ifdef INPUT_OVERRIDE`), y solo llegan con la ventana delante de verdad en Windows: `HasGameFocus()` vale 1 hasta en la carga. Sin medir: la tecla y la rueda físicas, retail y el mutante sin `INPUT_EXCLUDE_ALL`.
  - La respuesta de `camera.play` trae la pose de un instante antes de mover la cámara; la pose buena es la del `camera.read` siguiente.
- Bloque 0: hecho; el mod compila y carga en servidor y cliente en estas partidas. Bloque 3: F4 §7 pasó el 2026-12-02 (679118f); S-cam se cierra en la #47.
