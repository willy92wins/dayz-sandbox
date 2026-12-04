# Encargo: ORÁCULO de S-mapa, ronda 13 (enmienda de la marea, decisión de Guillermo 28-nov), sobre `eebb2d6` (tu r12 congelada)

Eres el autor del oráculo de S-mapa (familia DeepSeek). Responde en español. Reglas de siempre: rutas desde la raíz del worktree y nada fuera de él; **en bash NUNCA escribas `../`** (para `_encargo` usa read/write con ruta absoluta `C:/tmp/dsbx-sp-s-mapa-oraculo/_encargo/...`); sin commit; sin borrar ni mover; sin `python -c` ni heredoc; biblioteca estándar y LF; `git -c core.autocrlf=false`.

## Qué pasó (partida real del 28-nov, portátil, implementación 279597c)
La parte run salió INCONCLUSO `world_geometry_mismatch` (evidencia: `_encargo/r13/ref/verdict_partida_20261128.json`, `_encargo/r13/ref/evidence_smapa_20261128/`, y el bridge en `_encargo/r13/ref/bridge_partida_20261128.jsonl`). Sale del control de la marea: `DayZSandbox_dev/qa/s_mapa_eval.py:1946-1947` y `:1998-1999`, con `_sea_tide_read_ok` (`:178-188`): el nivel `sea_level_m` de la fixture congelada (`qa/fixtures/s_mapa_puntos.json`, `0.0`, la certificación de la r7; leído en `:1292-1295`) obliga a que la marea leída sea 0,0 ±0,001, y el motor real la lee dinámica: `sea_level_m` = 0,741 y 0,766 en las ops `-1` y `-2` del bridge. `world_size_m` = 15360 está bien.

## Qué decide Guillermo
«Que acepte la marea»: el control tiene que aceptar la marea observada en vez de exigir el `sea_level_m` fijo de la fixture.

## Qué haces (solo esto)
1. Cambia el control de la marea para que acepte la marea observada: un rango físico plausible (justifícalo, con lo medido hoy y lo que diga el brief) y que la lectura sea coherente entre ops de la misma parte (no un valor que salte sin sentido entre lecturas: fija un tope de variación entre lecturas consecutivas y justifícalo). Que NO acepte basura: NaN/inf, negativos absurdos, ni saltos incoherentes. Revisa dónde más usa el evaluador `sea_level_m` (clasificación de mar en `:437`, `:491`, `locate_world_feature_from_patch` en `:1510`…) y decide, con justificación, si esos usos deben seguir con el nivel de la fixture o con la marea observada; si cambias algo ahí, dilo con path:line.
2. Repro como test (`test_r13_*` en `qa/tests/test_s_mapa_offline.py`), con los valores reales de hoy (0,741 y 0,766): rojo con el evaluador de `eebb2d6`, verde con el nuevo. Y tests negativos: NaN, negativo absurdo, salto incoherente → no pasa.
3. Añade a `_encargo/r13/mutar_r13.py` (copia de `_encargo/r12/mutar_r12.py`, misma forma) mutantes del cambio nuevo (por ejemplo: aceptar cualquier valor; quitar el tope de salto; volver al 0,0 fijo).
4. Si el evaluador permite reevaluar evidencia ya capturada (`--evaluate-only` de m1_gate o equivalente), reevalúa la de hoy (`_encargo/r13/ref/evidence_smapa_20261128/`) con el oráculo nuevo y apunta el veredicto.

## Done-when (lo corres tú)
Desde `DayZSandbox_dev/`, con `C:\Python314\python.exe`: `-m py_compile` de lo tocado; tus `test_r13_*` verdes y la repro roja con el viejo (salida pegada); una vez, al final, `-m unittest discover -s qa/tests -t qa -p test_s_mapa_offline.py` (solo pueden fallar las 4 `test_e2e_*` del esqueleto). Guarda cada salida en `_encargo/r13/<n>.txt`.

## Recibo `_encargo/r13/RECIBO.md`
El cambio con path:line y su justificación (rango y tope de salto), los usos de `sea_level_m` revisados, los tests y sus salidas, la reevaluación de la evidencia de hoy si se pudo, y `LO QUE NO PUDE VERIFICAR`. Escríbelo desde el principio y ponlo al día.
