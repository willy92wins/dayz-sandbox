# F5.2, P1: por qué act-01 (ONCE) no arranca con el GO

2026-12-03. Solo lectura sobre las dos partidas de esta noche en Willy. No se lanzó DayZ.

| Partida | Hora | `git_head` jugado | Veredicto de P1 |
|---|---|---|---|
| r1 | 02:36-02:40 | `99a0577` | inconcluso (`T1:actor_ausente_en_skew:act-02`: el gesto no estaba en t=0) |
| r2 | 03:06-03:10 | `3b3edf1` | falla (`variacion_supera_100ms`, act-01 698-824 ms, act-02 0-68 ms) |

Las dos son anteriores a `e115338`.

## Resultado

**El arranque de act-01 no depende del GO. En las seis tomas medidas (T1-T3 de las dos partidas) llega entre 2145 y 2196 ms después de `prepare`.**
Lo que cambia entre tomas es el hueco prepare→GO, y la variación medida es el reflejo de ese hueco.

Tiempos en ms del reloj del servidor. `a_lo`/`a_hi` son ms desde el GO.

| Toma | t_prepare | t_arm | t_go | prepare→GO | a_lo | a_hi | a_hi desde prepare | a_hi desde spawn | awake / fto / halt |
|---|---|---|---|---|---|---|---|---|---|
| r1 T1 act-01 | 103951 | 104150 | 104549 | 598 | 1559 | 1561 | **2159** | 2674 | 1 / 0 / 1 |
| r1 T2 act-01 | 118340 | 118943 | 120468 | 2128 | 66 | 67 | **2195** | 2584 | 1 / 0 / 1 |
| r1 T3 act-01 | 133187 | 133387 | 133586 | 399 | 1796 | 1797 | **2196** | 2587 | 1 / 0 / 1 |
| r2 T1 act-01 | 114935 | 115332 | 115731 | 796 | 1352 | 1354 | **2150** | 2576 | 1 / 0 / 1 |
| r2 T2 act-01 | 130327 | 130538 | 131733 | 1406 | 738 | 739 | **2145** | 2743 | 1 / 0 / 1 |
| r2 T3 act-01 | 144185 | 144386 | 144886 | 701 | 1494 | 1495 | **2196** | 2588 | 1 / 0 / 1 |
| r1 T1-T3 act-02 | igual | igual | igual | igual | sin marca | sin marca | | | 1 / 0 / 1 |
| r2 T1 act-02 | 114935 | 115332 | 115731 | 796 | 25 | 26 | 822 | | 1 / 0 / 1 |
| r2 T2 act-02 | 130327 | 130538 | 131733 | 1406 | 28 | 29 | 1435 | | 1 / 0 / 1 |
| r2 T3 act-02 | 144185 | 144386 | 144886 | 701 | 24 | 25 | 726 | | 1 / 0 / 1 |

El gesto sí sigue al GO (24-29 ms con huecos de 701 a 1406 ms).

Cómo salen los tiempos: `t_prepare` y `t_arm` son el primer `kind=take` de la sonda con `preparada` y `armada`
(la sonda escribe al cambiar el estado: error de un tick, unos 33 ms). `t_go` = `tick_ms - t_ms` del primer `rodando`.

### Las demás tomas (T4-T6), sin `skew_read`

Solo tienen el `desfase` de la web, relativo a la cámara (`hi` = a_hi − cam_lo; cam_lo fue 2-4 ms en las seis tomas medidas).

| Toma | prepare→GO | desfase act-01 | Desde prepare (aprox.) |
|---|---|---|---|
| r1 T4 | 500 | 1673..1693 | 2196 |
| r1 T6 | 703 | 1407..1482 | 2188 |
| r2 T6 | 914 | 1198..1244 | 2161 |
| r1 T5 | 5216 | 145..168 | ya había pasado el plazo |
| r2 T5 | 7269 | 92..172 | ya había pasado el plazo |
| r2 T4 | 1470 | -29..20 | no encaja con 2,15 s: ver abajo |

**r2 T4 se salió antes del GO.** Es la única toma con `prepare` tardío (1696 ms tras el spawn; en las demás, 389-598).
A los 3532 ms del GO (parada) act-01 estaba en (6150.328, 7639.440), al final de un camino de 14,1 m, y en r2 T2 a los
2879 ms de arrancar llevaba 10,2 m. Así que el plazo no cuenta exactamente desde `prepare`: lo más probable es que
empiece en el spawn y que el tiempo anterior a `prepare` se acumule solo en parte. T7 (hombre muerto) no tiene desfase.

## Dormant, ALTERNATE, HALT, HITCH

- **act-01: ninguna línea** de `-> dormant`, `-> wake up`, ALTERNATE ni HITCH entre `prepare` y el arranque, en ninguna toma.
  Sus `-> dormant HALT` / `-> wake up HALT` (64 en r1, 54 en r2) salen cada 250 ms, siempre después de terminar o parar la toma.
- **act-02: entra y sale de Dormant en cada tick** (33 ms) desde `prepare`, incluido el GO: 62-65 pares por toma hasta el
  arranque de act-01. Es un HOLD sin marcas. Aun así el gesto sale a 24-29 ms.
- **ALTERNATE: cero** en los dos logs. El grupo de act-01 no imprime su comportamiento, porque solo lo hace Dormant.
- **HITCH de `ExpansionPathHandler`: 12 en r1 y 12 en r2, todos falsos.** Salen al borrar el actor de la toma anterior
  (`EXHitch` escribe en su destructor con el último `Start`), así que 2-14 s es el tiempo desde su última actualización.
  Los otros 3 de r2 son de `eAICommandMove::PreAnimUpdate` (2,4-5,2 ms); solo uno cae en una ventana: act-02, r2 T2, 03:09:04.809.

## Distancia a la primera marca

act-01 nace en (6140, 7650). Marcas: (6145, 7645) y (6150, 7640). La primera está a **7,07 m**: ni es su posición ni está lejos,
y `REACH_M` es 1,5 m. En las muestras de r2 sigue en 6140.000, 7650.000 hasta que arranca, y entonces gira de 0° a unos 120-139°.

## Causa probable (lectura del PBO de Expansion AI instalado; hipótesis hasta probarla en partida)

1. `ExpansionPathHandler.c:493-512`: el camino se recalcula cuando `m_Time >= (pSimulationPrecision + 1.0) * 2.0`, es decir
   **2,0 s** (la precisión llega a 0 desde `eAIBase.c:7038-7046`). La salida rápida de la línea 514 exige `m_Count >= 1`,
   y un actor recién creado no tiene camino. `m_Time` nace en 0: el primer `FindPath` no puede salir antes de 2,0 s de actualizaciones.
   Los ~150-200 ms restantes serían girar, acelerar y recorrer los 5 cm del umbral.
2. `eAIState_TraversingWaypoints.c:148`: HALT solo se mira **al llegar** a un punto. Con las marcas puestas, HALT no retiene:
   act-01 echa a andar hacia la primera marca cuando tiene camino, haya GO o no. Casa con r2 T4 y explica por qué T5 (5-7 s de hueco)
   da 92-172 ms: ya estaría en la primera marca y solo sigue hacia la segunda. En T5 no hay posiciones en el GO que lo prueben.
3. `q4` no lo detecta: `halt=1` lo pone `TakeGo` si la marca venía de `TakePrepare` (`DSBX_ExpEngine.c`), sin mirar si el actor se movió.

Un hueco prepare→GO fijo no basta: por debajo de ~2,15 s arranca tarde y por encima se adelanta al GO.

**Pruebas que lo tumbarían:** con act-01 recién creado, (a) GO a 0,4 s y a 1,4 s de `prepare`: si el arranque no se mueve 1 s respecto al GO,
es falso; (b) `prepare` y 5 s sin GO, leyendo la posición: si no se va a (6145, 7645), el punto 2 es falso.

**Vía a probar:** en `TakePrepare`, pedir el camino ya (`ForceRecalculate(true)`, `ExpansionPathHandler.c:1057`, que pone
`m_Time` a 5 s; no hace nada si aún no hay destino) y retener con `eAI_SetHalt(true)` (`eAIBase.c:11771`; en `:7598` deja el límite de velocidad a 0; ojo: abrir una puerta lo suelta, `:11716`) en vez de con HALT; soltarlo en `TakeGo`.

## Ficheros

- `tabla.csv`: las 14 tomas, dos filas por toma.
- `extracto_r1.txt`, `extracto_r2.txt`: estados y líneas de Expansion por toma, con el número de línea del log original.
- `hitch_y_dormant_r1.txt`, `hitch_y_dormant_r2.txt`: todos los HITCH, y el primer y último Dormant de cada act-01.
- `verdict_r1.json`, `verdict_r2.json`: el veredicto del runner, con `director_uid` tapado.

Los RPT del servidor repiten las mismas líneas (mismos recuentos). En los logs y RPT del cliente no hay ninguna de HITCH ni Dormant.
