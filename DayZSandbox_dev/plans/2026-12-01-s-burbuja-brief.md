# S-burbuja: ¿se ve el mundo cuando la cámara está lejos del jugador? (brief v0.1)

2026-12-01. Sale del plan del trailer de NexoBases (hueco T3): los planos 02, 03 y 07 son aéreos a 1-5 km del cuerpo del jugador que maneja la cámara. Sonda corta, sin producto: decide si F4 parte 2 necesita mover la burbuja de red y con qué mecanismo. Corre en la próxima tanda de partida, agrupada con S-cam y el §7 de F4 parte 1 (regla de agrupar pruebas). No toca Willy ni el portátil hasta entonces.

## 1. La pregunta

El servidor solo replica al cliente las entidades que caen en la burbuja de red del jugador. El terreno y los edificios del mapa son estáticos y los dibuja el cliente solo, pero una base construida, una bandera, una caja o el mapeado que el servidor crea por script son entidades de red. Si la burbuja sigue al cuerpo y no a la cámara, en un aéreo lejano esas cosas no existen en el cliente y no salen en el plano. `[inferido]`: no lo hemos medido.

La sonda responde tres cosas:

1. **Q1.** Con la cámara scripted de F4 (`staticcamera`) a distancia `d` del cuerpo y sin hacer nada más, ¿existen en el cliente las entidades de red que hay junto a la cámara? ¿Desde qué `d` dejan de existir?
2. **Q2.** ¿Mueve la burbuja `GetGame().UpdateSpectatorPosition(pos)` llamada desde el cliente con el jugador vivo y sin `SelectSpectator`? Vanilla la documenta como «Updates spectator position on server = position of network bubble» (`3_game/global/game.c:382-385`, DayZ-Script-Diff 78be1c4) y la llama su cámara libre `DayZSpectator` cada 0,5 s (`4_world/entities/dayzspectator.c`). No sabemos si vale sin haber pasado a espectador.
3. **Q3.** Cuando la burbuja salta a otro sitio, ¿cuánto tardan en aparecer las entidades? Eso fija el preroll de un corte en el montaje.

## 2. Hipótesis y cómo se elige

| Id | Mecanismo | Se prueba si |
| --- | --- | --- |
| H0 | Nada: cámara lejos, cuerpo quieto | Siempre (línea base) |
| H1 | El cliente llama a `UpdateSpectatorPosition(posCámara)` cada 0,5 s mientras la cámara está activa | Siempre |
| H2 | El servidor sube los rangos de red en `serverDZ.cfg` (`networkRangeFar`, `networkRangeDistantEffect`) `[verify: nombres y valores por defecto en la build fijada]` | Si H1 falla |
| H3 | El servidor lleva el cuerpo del jugador bajo la cámara (invisible y sin daño) y lo devuelve al acabar | Solo si H1 y H2 fallan; es la más invasiva |

Gana la primera, en este orden, que cumpla los criterios de §4. `SelectSpectator` queda fuera: separa al jugador de su cuerpo y no lo queremos en un estudio con actor humano.

## 3. Montaje

- Servidor DayZDiag con el mod de la sonda (fuera del producto, en `qa/probe/`), Chernarus, sin Expansion. Cuerpo del jugador fijo en una marca `P0` en campo abierto.
- El servidor crea seis marcadores de red con `CreateObjectEx` en una línea desde `P0`, a `d` = 0,5, 1, 1,5, 2, 3 y 5 km: cada uno es un `Barrel_Red` y un `Fireplace` a 2 m. Guarda su id de red (`GetNetworkID`) y se lo manda al cliente por el bridge de la sonda.
- El cliente mueve la `staticcamera` a 30 m de altura sobre cada marcador, mirando hacia él, y se queda 20 s.
- Oráculo independiente del dibujo: en el cliente, `GetGame().GetObjectByNetworkId(lo, hi)` devuelve el objeto o `null`. Se muestrea cada 250 ms. Además, una captura al final de cada parada, solo para que la mire una persona.

## 4. Criterios (fijados antes de correr)

Para cada hipótesis y cada `d`:

- **Visible:** el marcador existe en el cliente en las 4 últimas muestras de la parada.
- **Latencia:** tiempo desde que la cámara llega hasta la primera muestra en que existe.

Resultados:

- **No hace falta nada (T3 desaparece):** con H0, los seis marcadores son visibles y la latencia p95 ≤ 2 s.
- **H1 vale:** con H0 algún marcador no es visible y con H1 los seis son visibles, con latencia p95 ≤ 3 s. Entonces F4 parte 2 llama a `UpdateSpectatorPosition` mientras la cámara está activa y lo devuelve al cuerpo al soltarla.
- **H2 o H3 valen:** igual que H1, cada uno en su turno.
- **Ninguna vale:** T3 queda abierto y los planos 02, 03 y 07 se ruedan a mano o con el cuerpo llevado a mano cerca de la cámara.

Negativos que tienen que salir como se espera, o la sonda no vale:

- **N1.** Un marcador borrado en el servidor antes de la parada no existe en el cliente con ninguna hipótesis (comprueba que el oráculo no da siempre «existe»).
- **N2.** Con la cámara quieta sobre el marcador de 5 km después de una parada de H1, se deja de llamar a `UpdateSpectatorPosition` sin soltar la cámara, y el marcador deja de existir en ≤ 30 s (comprueba que lo que movió la burbuja fue H1 y no la cámara). Solo se juzga si con H0 el marcador de 5 km no es visible; si lo es, H1 no hace falta y N2 no aplica.
- **N3.** Durante toda la sonda, el cuerpo no se mueve más de 0,5 m de `P0` con H0, H1 y H2.

Enmienda del 2026-12-03, antes de correr nada: N2 decía «al soltar la cámara y dejar de llamar», que mezclaba dos causas, y habría invalidado una victoria de H0. Con seis distancias por hipótesis, el p95 es el peor caso.

## 5. Salida

`evidence/s-burbuja/informe.json` con una fila por hipótesis y `d` (visible, latencia, muestras), las capturas solo en el PC (como S-track) y un párrafo de resultado en este brief, §6. Código de salida del evaluador: 0 si alguna hipótesis gana, 1 si ninguna, 2 si un negativo falla (sonda inválida).

## 6. Resultado

2026-12-03, Willy, resultado válido. Gana **H2**. Con H0 los marcadores se ven hasta 1 km del cuerpo y a 1,5 km no. H1 (`UpdateSpectatorPosition`) no lo cambia. Con `networkRangeFar = 6000` y `networkRangeDistantEffect = 6000` en `serverDZ.cfg` se ven los seis, hasta 5 km, con latencia < 0,1 s. Coste en CPU y FPS del servidor con esos rangos: sin medir. Consecuencia: F4 parte 2 D6 sin código; los planos aéreos (02, 03, 07) se ruedan con el servidor arrancado con esos dos rangos.
