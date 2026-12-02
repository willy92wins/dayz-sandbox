# Partida F4 §7 en el portátil

Runner de §7 del brief de cámara (`play` de cam-02 por frame, cam-01,
HUD oculto, `stop` con retorno de control, negativos `busy`/`bad_args`)
contra un servidor y un cliente DayZDiag reales. La evidencia la juzga
`qa/f4_eval.py`; el lanzador no escribe ningún JSON de evidencia.

## Qué hace falta

- DayZDiag 1.30 y Python.
- Los 5 mods de Expansion del Workshop instalados (ids de
  `qa/fixtures/s_perf_modset.json`: 1559212036, 2545327648, 2291785308,
  2793893086, 2792982069) en la carpeta de Workshop de Steam.
- `@DayZSandbox`, `@DayZSandbox_Expansion` y `@DayZSandbox_QA_F4`
  construidos en una carpeta de mods (`-ModsRoot`), con
  `addons\DayZSandbox.pbo`, `addons\DayZSandbox_Expansion.pbo` y
  `addons\DayZSandbox_QA_F4.pbo`. La sonda QA (`qa/probe/DayZSandbox_QA_F4`)
  va **solo en el cliente**: emite las líneas `[DSBX_F4]` por frame que
  el producto no emite (contrato `qa/F4_EVIDENCIA.md` §0).
- La misión b1 (`-MissionB1`): se copia nueva en `trabajo\mission` en
  cada intento.
- El repo con `DayZSandbox_dev\qa\live\f4_partida.py`,
  `run_f4_partida.ps1` y `f2p_server_ctl.ps1` juntos.

## Antes de lanzar

1. Cierra cualquier DayZ. Si vive cualquier proceso `DayZ*` o
   `CrashReporter*`, el lanzador sale con código **3** sin arrancar
   nada.
2. Deja el árbol git limpio y commiteado: el manifiesto lleva
   `git_head`/`git_dirty` reales, y con `git_dirty: true` el oráculo
   da INCONCLUSO en todo.

## La corrida seca (sin DayZ, segundos)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_f4_partida.ps1 -Dry -ResultsDir C:\dsbx-f4\resultados
```

Recorre todo el escenario contra un peer falso que interpola el camino
de verdad y deja `resultados\dry-<fecha>\verdict.json`. Su manifiesto
va marcado `"dry": true` con procedencia sintética: no es evidencia de
partida.

## La partida (una sola orden)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_f4_partida.ps1 -Real `
  -DayZServerDir "<carpeta de DayZ con DayZDiag_x64.exe>" `
  -MissionB1 "<carpeta b1>" -ModsRoot "<carpeta con los @DayZSandbox*>" `
  -WorkshopRoot "<steamapps\workshop\content\221100>" `
  -WorkRoot C:\dsbx-f4\trabajo -ResultsDir C:\dsbx-f4\resultados
```

En orden: chequeo de caja (salida 3 si está ocupada), copia de la
misión, backend en proceso con el tap, `dsbx_peer.json` en los dos
perfiles, y arranque de servidor y cliente DayZDiag por WMI con
`f2p_server_ctl.ps1` (cliente con `-connect=127.0.0.1`, ventana
1280x720 y la sonda solo en su `-mod=`). Sin pasos de operador: el
runner pide `play`/`stop` con la credencial humana por
`/api/camera/*`, encola el `bad_args` directo en el bridge, recoge las
líneas `[DSBX_F4]` del script log del cliente y cierra servidor y
cliente por WM_CLOSE con PID y hora de arranque propios.

## Salidas y códigos

| Código | Significado |
|---|---|
| 0 | `verdict.json` con `verdict: "PASA"` (los 7 criterios en PASA) |
| 1 | FALLA en algún criterio (ver `verdict.json`) |
| 2 | INCONCLUSO (falta evidencia o cobertura; ver `verdict.json`) |
| 3 | Solo el lanzador: caja ocupada, no se arrancó nada |

Devuelve la carpeta `resultados\f4-<fecha>\` entera: los 9 ficheros
del contrato `qa/F4_EVIDENCIA.md` más `verdict.json`. Si algo falla,
devuelve también la consola tal cual y `trabajo\` (logs del backend y
`f4_pids_final.json`).

Notas conocidas (R2): el estado de control lo lee la sonda del juego
(`MissionGameplay.IsControlDisabled()`/`GetControlDisabledMode()`/
`IsInputExcludeActive("menu")`, vanilla `missiongameplay.c:1119-1150`),
nunca de la cámara activa; la visibilidad de HUD/barra rápida es la
real del widget (`IsElementVisible`, vanilla
`ingamehudvisibility.c:110-117`; respaldo por máscara con cualquiera
de los flags vanilla). Antes de cualquier `play`, el runner espera la
línea `kind=state` con jugador vivo y sin pantalla de carga más 10 s
sin huecos > 100 ms entre frames (tope 180 s); si no llega, deja
`in_world_wait.json` y termina INCONCLUSO sin emitir play. El ancla
tick→reloj del arnés es la mediana de llegada−tick de las líneas de la
sonda. La compilación de la sonda en DayZDiag no está verificada por
el runner seco.
