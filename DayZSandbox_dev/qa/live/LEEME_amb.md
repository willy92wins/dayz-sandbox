# Partida de ambiente B7 (§7)

Runner de los tres ambientes de la web (día despejado, amanecer con
nieve 0,8 y viento 8 m/s, noche con lluvia 0,5) contra servidor y
cliente DayZDiag. La evidencia la juzga `qa/amb_eval.py`; el lanzador
no escribe ningún JSON de evidencia.

## Qué hace falta

- DayZDiag 1.30 y Python.
- `@DayZSandbox` construido en `-ModsRoot` (`addons\DayZSandbox.pbo`).
  Sin Expansion y sin sonda QA: basta el mod en servidor y cliente.
- La misión b1 (`-MissionB1`): se copia nueva en `trabajo\mission` en
  cada intento; el runner quita de la copia las líneas de `init.c`
  que toquen clima u hora y lo anota en el manifiesto.
- `serverDZ.cfg` de la copia con `serverTimeAcceleration = 1`,
  `serverNightTimeAcceleration = 1` y `serverTimePersistent = 0`
  (lo fija el lanzador tras copiar la misión).

## Antes de lanzar

1. Cierra cualquier DayZ: si vive un proceso `DayZ*` o
   `CrashReporter*`, el lanzador sale con **3** sin arrancar nada.
2. Deja el árbol git limpio: con `git_dirty: true` el oráculo da
   INCONCLUSO en los 8 criterios.

## La corrida seca (sin DayZ, segundos)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_amb_partida.ps1 -Dry -ResultsDir C:\dsbx-amb\resultados
```

## La partida (una sola orden, ~17 min por las tres esperas de 300 s)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_amb_partida.ps1 -Real `
  -DayZServerDir "<carpeta de DayZ con DayZDiag_x64.exe>" `
  -MissionB1 "<carpeta b1>" -ModsRoot "<carpeta con @DayZSandbox>" `
  -WorkRoot C:\dsbx-amb\trabajo -ResultsDir C:\dsbx-amb\resultados
```

En orden: chequeo de caja, copia de misión y cfg a 1x, backend en
proceso con el tap, `dsbx_peer.json` en los dos perfiles, arranque
DayZDiag por WMI con `f2p_server_ctl.ps1`. Sin pasos de operador:
día, nieve y negativo sin nieve justo detrás, noche y `bad_args` al
final; lectura a 0, 60 y 300 s de cada ambiente sin intercalar otro
`apply`, captura del cliente a los 20 s del `apply` (nieve: tres
capturas a 5 s, se deja la de mayor luz) y cierre por WM_CLOSE.

## Salidas y códigos

| Código | Significado |
|---|---|
| 0 | `verdict.json` con `verdict: "PASA"` (los 8 criterios en PASA) |
| 1 | FALLA en algún criterio |
| 2 | INCONCLUSO (falta evidencia) |
| 3 | Solo el lanzador: caja ocupada, no se arrancó nada |

Devuelve `resultados\amb-<fecha>\` con los ficheros del contrato
`qa/AMB_EVIDENCIA.md` más `verdict.json`. El contenido visual de las
capturas lo revisa una persona (el oráculo no lo juzga). Sin sonda en
el cliente no se garantiza que el jugador esté al aire libre mirando
al horizonte: el manifiesto lleva `player_view_guaranteed: false`.
