# Sonda S-burbuja en el portátil

Runner de la ronda H0/H1 del brief `plans/2026-12-01-s-burbuja-brief.md`:
doce paradas (H0 y H1 × 0,5/1/1,5/2/3/5 km) y la ventana N2, sin manos.
La evidencia la juzga `qa/burb_eval.py` según `qa/BURB_EVIDENCIA.md`;
el lanzador no escribe ningún JSON de evidencia.

## Qué hace falta

- DayZDiag 1.30 y Python.
- `@DayZSandbox_QA_Burb` construido en `-ModsRoot`
  (`addons\DayZSandbox_QA_Burb.pbo`), en servidor y cliente. Sin
  Expansion y sin el producto: la sonda no depende de ellos.
- La misión b1 (`-MissionB1`): se copia nueva en `trabajo\mission` en
  cada intento. Ojo: su `init.c` puede crear cosas cerca de P0; la sonda
  usa P0=(2800, `SurfaceY`, 9900) con rumbo este hasta x=7800.
- El repo con `qa\live\burb_partida.py`, `run_burb_partida.ps1` y
  `f2p_server_ctl.ps1` juntos.

## La corrida seca (sin DayZ, segundos)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_burb_partida.ps1 -Dry -ResultsDir C:\dsbx-burb\resultados
```

Deja `resultados\dry-<fecha>\informe.json` contra un mundo falso. Su
manifiesto va marcado `"dry": true`: no es evidencia de partida.

## La partida (una sola orden)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_burb_partida.ps1 -Real `
  -DayZServerDir "<carpeta de DayZ con DayZDiag_x64.exe>" `
  -MissionB1 "<carpeta b1>" -ModsRoot "<carpeta con @DayZSandbox_QA_Burb>" `
  -WorkRoot C:\dsbx-burb\trabajo -ResultsDir C:\dsbx-burb\resultados
```

En orden: chequeo de caja (salida 3 si está ocupada), copia de la
misión, arranque de servidor y cliente por WMI con `f2p_server_ctl.ps1`
y espera a que la sonda cliente emita `kind=done` (tope 900 s). La sonda
servidor crea los marcadores, manda los 14 ids de red por RPC
26102900/26102902 hasta el acuse 26102901, y avisa con
`kind=server_missing` si un marcador muere en el servidor (el runner
fuerza INVALIDO con `server_marker_missing`). Los relojes de cliente y
servidor se anclan al del runner por mediana de llegada − tick; el
residuo máximo queda en `manifest.clock_anchor_ms`.

## Salidas y códigos

| Código | Significado |
|---|---|
| 0 | Gana H0 o H1 (`informe.json`: `GANADOR`) |
| 1 | Ninguna gana (`NINGUNA`) |
| 2 | Sonda inválida (`INVALIDO`: negativo roto o evidencia mala) |
| 3 | Solo el lanzador: caja ocupada, no se arrancó nada |

Devuelve la carpeta `resultados\burb-<fecha>\` entera: los 6 ficheros
del contrato más `informe.json`. Las capturas de parada del brief no
forman parte del contrato y no se emiten.
