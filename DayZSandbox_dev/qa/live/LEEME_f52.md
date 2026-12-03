# Partida F5.2 en el portátil

Runner de las siete tomas del contrato `qa/F52_EVIDENCIA.md` (GO real
de la toma, desfase medido, stop web, tecla Fin, final natural y hombre
muerto) contra un servidor y un cliente DayZDiag reales. La evidencia
la juzga `qa/f52_eval.py`; el lanzador no escribe ningún JSON de
evidencia.

## Qué hace falta

- DayZDiag 1.30 y Python.
- Los 5 mods de Expansion del Workshop instalados (ids de
  `qa/fixtures/s_perf_modset.json`: 1559212036, 2545327648, 2291785308,
  2793893086, 2792982069) en la carpeta de Workshop de Steam.
- `@DayZSandbox`, `@DayZSandbox_Expansion` y `@DayZSandbox_QA_F52`
  construidos en una carpeta de mods (`-ModsRoot`), con
  `addons\DayZSandbox.pbo`, `addons\DayZSandbox_Expansion.pbo` y
  `addons\DayZSandbox_QA_F52.pbo`. La sonda QA
  (`qa/probe/DayZSandbox_QA_F52`) se carga en **servidor y cliente** y
  emite las líneas `[DSBX_F52]` por frame en el cliente y
  `[DSBX_QA_TAKE]` en el servidor que el producto no emite (contrato
  `qa/F52_EVIDENCIA.md` §0). La sonda F4 **no** se carga a la vez.
- La misión b1 (`-MissionB1`): se copia nueva en `trabajo\mission` en
  cada intento; el runner fija la aparición del jugador junto a la
  escena en la copia.
- El repo con `DayZSandbox_dev\qa\live\f52_partida.py`,
  `run_f52_partida.ps1` y `f2p_server_ctl.ps1` juntos.

## Antes de lanzar

1. Cierra cualquier DayZ. Si vive cualquier proceso `DayZ*` o
   `CrashReporter*`, el lanzador sale con código **3** sin arrancar
   nada.
2. Deja el árbol git limpio y commiteado: el manifiesto lleva
   `git_head`/`git_dirty` reales, y con `git_dirty: true` el oráculo
   da INCONCLUSO en todo.
3. Para T5 la ventana del cliente tiene que estar en primer plano: la
   tecla Fin y la tecla de chat son pulsaciones reales (SendInput con
   scancode de tecla extendida para Fin) a la ventana del cliente
   propio, buscada por PID y comprobada en primer plano justo antes de
   mandarlas; si no está delante, no se manda nada y el caso queda sin
   medir (INCONCLUSO, nunca maquillado).

## La corrida seca (sin DayZ, segundos)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_f52_partida.ps1 -Dry -ResultsDir C:\dsbx-f52\resultados
```

Recorre las siete tomas contra un peer falso y deja
`resultados\dry-<fecha>\verdict.json` con los seis criterios en
`pasa`. Su manifiesto va marcado `"dry": true` con procedencia
sintética: no es evidencia de partida.

## La partida (una sola orden)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_f52_partida.ps1 -Real `
  -DayZServerDir "<carpeta de DayZ con DayZDiag_x64.exe>" `
  -MissionB1 "<carpeta b1>" -ModsRoot "<carpeta con los @DayZSandbox*>" `
  -WorkshopRoot "<steamapps\workshop\content\221100>" `
  -WorkRoot C:\dsbx-f52\trabajo -ResultsDir C:\dsbx-f52\resultados
```

Con `-Tomas T1,T4` repite solo esas tomas; el veredicto de lo no
jugado es inconcluso.

En orden: chequeo de caja (salida 3 si está ocupada), copia de la
misión, backend en proceso con el tap, `dsbx_peer.json` en los dos
perfiles, y arranque de servidor y cliente DayZDiag por WMI con
`f2p_server_ctl.ps1` (cliente con `-connect=127.0.0.1`, ventana
1280x720 y la sonda F52 en servidor y cliente). Sin pasos de operador:
el runner espera al jugador en el mundo (10 s sin huecos), aplica la
escena de 2 actores de Expansion a 10-20 m del jugador con cámara de
3 claves y 10 s antes de cada toma, y por la API web real pide
`/api/take/prepare`, `/go`, `/stop` y lee `GET /api/take`. En T4 para
por la web a los 3 s y repite el stop; en T5 abre el chat con la tecla
real, comprueba en la sonda que está abierto y pulsa Fin a los 3 s (y
Fin sin toma tras la parada); en T7 cierra su propio backend en
caliente con la toma rodando y sigue leyendo los logs del juego hasta
ver el `parada:hombre_muerto` o agotar el tope. Si puede, guarda una
captura BMP solo de la ventana del cliente antes, durante y 1 s
después de cada parada en `fotos\` (no es evidencia del veredicto; si
la ventana está tapada no guarda nada). Al final cierra servidor y
cliente por WM_CLOSE con PID y hora de arranque propios.

El script log de una partida anterior no se lee nunca: el runner marca
los `script_*.log` que ya están en los perfiles al arrancar y solo lee
los que nacen después.

## Salidas y códigos

| Código | Significado |
|---|---|
| 0 | `verdict.json` con `verdict: "pasa"` (P1 a P6 en `pasa`) |
| 1 | `falla` en algún criterio (ver `verdict.json`) |
| 2 | `inconcluso` (falta evidencia o cobertura; ver `verdict.json`) |
| 3 | Solo el lanzador: caja ocupada, no se arrancó nada |

Devuelve la carpeta `resultados\f52-<fecha>\` entera: los ficheros del
contrato `qa/F52_EVIDENCIA.md` (`manifest.json`, `takes\T1..T7*.json*`,
`logs\server_script.log`, `logs\client_script.log`) más `verdict.json`
y, si pudo, `fotos\*.bmp`. Si algo falla, devuelve también la consola
tal cual y `trabajo\` (logs del backend y `f52_pids_final.json`).
