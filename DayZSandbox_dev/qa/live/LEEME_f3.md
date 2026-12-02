# Partida F3 en el portátil (DESKTOP-L49Q27C)

Runner de §9 del brief del adaptador (`hello`, C1–C5) contra un
servidor DayZDiag real. La evidencia la juzga `qa/f3_eval.py`; el
lanzador no escribe ningún JSON de evidencia.

## Qué hace falta

- DayZDiag 1.30 y Python (el de la Store vale).
- Los 5 mods de Expansion del Workshop instalados (ids de
  `qa/fixtures/s_perf_modset.json`: 1559212036, 2545327648, 2291785308,
  2793893086, 2792982069) en la carpeta de Workshop de Steam.
- `@DayZSandbox` y `@DayZSandbox_Expansion` construidos en una carpeta
  de mods (`-ModsRoot`), con `addons\DayZSandbox.pbo` y
  `addons\DayZSandbox_Expansion.pbo`.
- La misión b1 con Expansion (`-MissionB1`): se copia nueva en
  `trabajo\mission` en cada intento.
- El repo (o el paquete) con `DayZSandbox_dev\qa\live\f3_partida.py`,
  `run_f3_partida.ps1` y `f2p_server_ctl.ps1` juntos.

## Antes de lanzar

1. Cierra cualquier DayZ. Si vive cualquier proceso `DayZ*` o
   `CrashReporter*`, el lanzador sale con código **3** sin arrancar
   nada.
2. Deja el árbol git limpio y commiteado: el manifiesto de la corrida
   lleva `git_head`/`git_dirty` reales, y con `git_dirty: true` el
   oráculo da INCONCLUSO en todo.

## La corrida seca (sin DayZ, 1 minuto)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_f3_partida.ps1 -Dry -ResultsDir C:\dsbx-f3\resultados
```

Recorre todo el escenario contra un peer falso y deja
`resultados\dry-<fecha>\verdict.json`. Útil para comprobar que el
arnés y el oráculo casan antes de gastar una partida. Su manifiesto va
marcado `"dry": true` con procedencia sintética: no es evidencia de
partida.

## La partida (una sola orden)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\run_f3_partida.ps1 -Real `
  -DayZServerDir "<carpeta de DayZ con DayZDiag_x64.exe>" `
  -MissionB1 "<carpeta b1>" -ModsRoot "<carpeta con @DayZSandbox y @DayZSandbox_Expansion>" `
  -WorkshopRoot "<steamapps\workshop\content\221100>" `
  -WorkRoot C:\dsbx-f3\trabajo -ResultsDir C:\dsbx-f3\resultados
```

En orden: chequeo de caja (salida 3 si está ocupada), copia de la
misión, **arranque 1** con `@DayZSandbox_Expansion` (hello, C1, C2,
los 8 gestos y el reset de C3, HOLD y los 10 min de ROAM de C4),
parada por WM_CLOSE, **arranque 2** sin el adaptador (C5) y parada.
Los servidores los arranca y para el runner con
`f2p_server_ctl.ps1` (WMI, PID + hora de arranque; nunca se mata un
proceso). Sin cliente ni pasos de operador.

**Duración:** tope del runner 50 min con todo incluido; lo normal es
~15–25 min (el suelo son los 10 min de ROAM más los dos arranques).

## Salidas y códigos

| Código | Significado |
|---|---|
| 0 | `verdict.json` con `verdict: "PASA"` (los 6 criterios en PASA) |
| 1 | FALLA en algún criterio (ver `verdict.json`) |
| 2 | INCONCLUSO (falta evidencia o cobertura; ver `verdict.json`) |
| 3 | Solo el lanzador: caja ocupada, no se arrancó nada |

Devuelve la carpeta `resultados\f3-<fecha>\` entera: `manifest.json`,
`verdict.json`, `with_adapter\` y `without_adapter\`. Si algo falla,
devuelve también la consola tal cual y `trabajo\` (logs del backend).

Nota conocida: en real, C3 saldrá INCONCLUSO aunque todo vaya bien —
el mod no emite el ancla `actor_id` ni eventos `EmoteCB` a ningún log
(ver el recibo del runner). No es un fallo del lanzador.
