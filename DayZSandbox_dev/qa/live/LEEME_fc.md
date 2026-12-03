# Partida de camara libre FC1-FC5 sin persona

Una orden arranca servidor y cliente DayZDiag, la sonda de cliente
`@DayZSandbox_QA_FC` pulsa las teclas de la camara libre con
`SyncedOverride` (como lo haria una persona) y `qa/fc_eval.py` deja el
veredicto de FC1-FC5 y del negativo `busy`. Sin manos.

## Hace falta

- DayZDiag 1.30 y Python; los 5 mods de Expansion del Workshop
  (1559212036, 2545327648, 2291785308, 2793893086, 2792982069).
- `@DayZSandbox`, `@DayZSandbox_Expansion` y `@DayZSandbox_QA_FC`
  construidos en `-ModsRoot` (la sonda FC va solo en el cliente).
- La mision b1 (`-MissionB1`), que se copia nueva en cada intento; el
  runner fija la aparicion del jugador en campo abierto y alto.
- Arbol git limpio: con `git_dirty: true` el oraculo da INCONCLUSO.

## Corrida seca y partida

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_fc_partida.ps1 -Dry
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_fc_partida.ps1 -Real `
  -DayZServerDir "<carpeta con DayZDiag_x64.exe>" -MissionB1 "<carpeta b1>" `
  -ModsRoot "<carpeta con los @DayZSandbox*>" -WorkshopRoot "<workshop\221100>"
```

En real: caja ocupada = salida 3 sin arrancar nada (un
`DayZToolsLauncher` abierto no ocupa la caja), backend en proceso con
la credencial humana para `camera.free/play/read`, ventana del cliente
en primer plano (si un paso pierde el foco se repite y se anota
`focus_repeats`), y cierre por WM_CLOSE de los PID propios. FC3 no usa
raton: reproduce una camara fija a -40 grados y entra en libre desde
ella. Salidas: carpeta `fc-<fecha>` con `fc1.json`…`fc5.json`,
`neg_busy.json`, `manifest.json` y `verdict.json`; codigos 0 PASA,
1 FALLA, 2 INCONCLUSO, 3 caja ocupada (solo el lanzador).
