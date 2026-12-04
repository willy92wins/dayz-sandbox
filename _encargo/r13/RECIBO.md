# RECIBO r13 (DS4.1) — la marea observada se acepta

Sobre `eebb2d6` (r12 congelada). Sin commit, sin borrar ni mover, sin `python -c`
ni heredoc, rutas desde la raiz del worktree.

## 1. El cambio

### Control de la marea

- `DayZSandbox_dev/qa/s_mapa_eval.py:126-133` — constantes nuevas:
  - `TIDE_MIN_M = 0.5` y `TIDE_MAX_M = 1.0`: rango fisico de
    `SurfaceGetSeaLevel()`, con `SurfaceGetSeaLevelMin()` = 0,5 y `Max()` = 1,0
    medidos en la ronda 8 (`plans/2026-11-14-m1-f0.3-s-mapa-brief.md:481`) y
    fijado para la lectura en la adenda del 24-nov
    (`…s-mapa-brief.md:504`);
  - `TIDE_MAX_STEP_M = 0.05`: tope de variacion entre lecturas consecutivas.
- `:189-206` — `_sea_tide_read_ok(val, fixture_level)` ya **no** exige el nivel
  fijo de la fixture: acepta `TIDE_MIN_M <= tide <= TIDE_MAX_M`. Rechaza NaN,
  `inf`, `-inf`, negativos y cualquier valor fuera de rango. Mantiene admitido
  el `0,0` exacto **solo** cuando la fixture es la certificacion de la r7
  (`fixture_level == 0,0`), como pide la adenda (`…s-mapa-brief.md:506`); con la
  fixture a 1,0 el `0,0` no pasa (lo ejercita `test_r9_02_b`).
- `:209-225` — `_sea_tide_sequence_ok(readings, fixture_level)`: cada lectura
  debe ser plausible y `abs(tide - prev) <= TIDE_MAX_STEP_M`. Se juzga la
  secuencia completa de la parte (grid + patch) en el mismo orden que ya usa la
  geometria (`grid_op_ids + patch_op_ids`).
- `:1968`, `:1988`, `:2039`, `:2075` — las dos comprobaciones inline de
  `:1946-1947` y `:1998-1999` de `eebb2d6` se sustituyen por la recogida de las
  lecturas y una unica validacion de secuencia; el motivo sigue siendo
  `world_geometry_mismatch`.

### Justificacion del rango y del tope

- Rango [0,5; 1,0]: es el que el brief mide en `SurfaceGetSeaLevelMin/Max`
  (`…s-mapa-brief.md:481`) y manda exigir a la lectura (`:504`). Hoy cae dentro:
  las 320 lecturas de `map_world_read` de la partida del 28-nov van de
  `0,5000038146972656` a `0,9999976754188538`.
- Tope 0,05 m: en esa misma partida el salto maximo entre lecturas consecutivas
  es `0,025150597095489502` m (ops separadas ~0,2 s; trayectoria compatible con
  una sinusoide de amplitud 0,25 m y periodo ~12,5 s). 0,05 m es casi el doble
  del maximo real y una decima parte del rango total; un salto de 0,5 a 1,0
  (0,5 m) o de 0,741 a 0,95 (0,209 m) no es la misma marea y se rechaza.
- Valores de hoy citados por el encargo: `0,7412644624710083` y
  `0,766412615776062` (ops `-1` y `-2` del bridge).

### Usos de `sea_level_m` revisados (decision: siguen en el nivel de la fixture)

- `s_mapa_eval.py:1813` (`sea_level_m = float(fixture["sea_level_m"])`) alimenta:
  - `_sea_class_exact` en las lecturas vivas (`:2015` grid, `:2069` patch);
  - `locate_world_feature_from_patch` (`:440`) en la acreditacion de la captura
    congelada (`:1547`) y en la reconstruccion viva del rasgo (`:2098-2100`),
    que usa `y_f <= sea_level_m` (`:474`) y el escalon `y_land - sea_level_m`
    (`:528`).
- **Se quedan con el nivel de la fixture**, no con la marea observada: esas
  funciones validan y reconstruyen la certificacion congelada (r7), cuyos
  `sea_b` y coordenadas se fijaron con el nivel de la fixture. Meter la marea
  viva ahi mezclaria la captura congelada con un nivel distinto y romperia la
  comparacion contra lo certificado. La marea observada se valida aparte, solo
  como dato de la lectura.
- Consecuencia honesta (no es la marea, es la recertificacion pendiente de C2 y
  V3): al reevaluar la evidencia de hoy se pasa ya `world_geometry_mismatch`
  pero se corta en `invalid_sea_classification`, porque el motor clasifica
  `sea_b` con la marea dinamica y la fixture de la r7 congela el nivel 0,0.
  Primer caso: op `a234e771ae5dc9b3-162`, `x0_m` = 14400,0, `z0_m` = 13248,75,
  celda 5, `y_m` = 0,1751524806022644, `sea_b` = 1,0, marea = 0,6393756866455078,
  nivel de fixture = 0,0. El brief ya anticipa este efecto
  (`…s-mapa-brief.md:483` y `:486`) y deja C2/V3 a la recertificacion con el mar
  a 1,0 (`:510`).

## 2. Tests

- `qa/tests/test_s_mapa_offline.py:5814` — `test_r13_01_marea_observada`:
  fixture real (0,0) y lecturas `0,7412644624710083` y `0,766412615776062`;
  exige PASA (exit 0) con el oraculo nuevo. Con `eebb2d6` da
  `world_geometry_mismatch` (rojo, ver `3.txt`).
- `:5835` — `test_r13_02_marea_basura`: la secuencia acepta 0,741/0,766 y
  [0,5; 0,52; 0,55]; rechaza NaN, `inf`, `-inf`, -5,0, 1,2, `None`, 0,0 con
  fixture 1,0 y los saltos 0,5→1,0 y 0,741→0,95.
- `:5848` — `test_r13_03_salto_incoherente_corta`: una parte con la segunda
  lectura de malla a 0,95 (salto 0,209 m) corta con
  `world_geometry_mismatch`.
- Ajuste obligado de un test viejo: `:5642` `test_r9_02_d_controles` afirmaba
  `world_geometry_mismatch` para fixture real (0,0) + marea medida, que es
  exactamente lo que r13 deroga; ahora exige PASA. La mitad de la fixture a 0,5
  (`unaccredited_fixture`) no cambia.

## 3. Mutantes

`_encargo/r13/mutar_r13.py` (copia con la misma forma que `mutar_r12.py`) y
`_encargo/r13/run_r13_tests.py` (r11 + r12 + r13). Los tres mutantes mueren:

- `M13a_acepta_cualquier_marea` (`if True:` en la comprobacion de rango);
- `M13b_sin_tope_salto` (`if False:` en el tope entre lecturas);
- `M13c_marea_fija_0` (vuelve a exigir `0,0`).

`4.txt`: `M13a … MUERE`, `M13b … MUERE`, `M13c … MUERE`,
`restaurado True`, `RESULTADO: PASS`.

## 4. Done-when (salidas en `_encargo/r13/`)

- `1.txt`: `py_compile` de `s_mapa_eval.py`, `test_s_mapa_offline.py`,
  `mutar_r13.py`, `run_r13_tests.py` y `reeval_ref.py` → rc=0 (sin salida).
- `2.txt`: los 3 `test_r13_*` → `Ran 3 tests … OK`, rc=0.
- `3.txt`: `test_r13_01` con el `s_mapa_eval.py` de `eebb2d6` →
  `AssertionError: 2 != 0`, `reasons: ["world_geometry_mismatch"]`,
  `FAILED (failures=1)`, rc=1. El evaluador nuevo queda restaurado
  (sha256 `525c7c2e…`).
- `4.txt`: `mutar_r13.py` → `RESULTADO: PASS`, rc=0.
- `5.txt`: `C:\Python314\python.exe -m unittest discover -s qa/tests -t qa -p test_s_mapa_offline.py`
  → `Ran 79 tests`, `FAILED (failures=4)`. Las 4 son las `test_e2e_*` del
  esqueleto: `test_e2e_fake_ext_map_calibrate_rejects_req_x_and_handles_verbs`,
  `test_e2e_lease_expired_blocks_effects_and_allows_cleanup_e1`,
  `test_e2e_m1_gate_spike_s_mapa_offline_full_and_evaluate_only`,
  `test_e2e_probe_map_c_single_create_object_ex_and_implemented`.
- `6.txt`: reevaluacion de la evidencia de hoy (punto 4).

## 5. Reevaluacion de la evidencia del 28-nov

- `_encargo/r13/reeval_ref.py` llama a `s_mapa_eval.evaluate` sobre
  `_encargo/r13/ref/evidence_smapa_20261128/run` (equivalente a
  `--evaluate-only` de `m1_gate`, sin pasar por `aggregate_spike`, que exige
  las partes `mut-*` que esta evidencia no tiene).
- Veredicto con el oraculo nuevo (`6.txt`, copia en
  `ref/evidence_smapa_20261128/verdict_r13_new_oracle.json`):
  `INCONCLUSO`, exit 2, `reasons: ["invalid_sea_classification"]`.
- Lo verificado: la marea de hoy (0,741…0,766, 320 lecturas) **ya no** produce
  `world_geometry_mismatch`; el corte es el siguiente control, la clasificacion
  del mar (recertificacion de C2/V3 pendiente).

## LO QUE NO PUDE VERIFICAR

- No he hecho una partida real: no he comprobado en el motor que, con este
  oraculo, la evidencia pase de `invalid_sea_classification`; eso exige la
  recertificacion de C2/V3 con el mar a 1,0 que el brief deja pendiente.
- No he cambiado el contrato de clasificacion (`sea_b` contra el nivel de la
  fixture). Si Guillermo quiere que las lecturas vivas se juzguen contra la
  marea observada de cada op, es otra enmienda: hoy el motor clasifica con la
  marea dinamica y el brief fija el producto en 1,0; no lo he decidido por mi
  cuenta.
- El tope de salto se juzga en el orden de `grid_op_ids + patch_op_ids`, no por
  `t_ms`; es el mismo orden que ya usa la geometria del paso 1. Con el calendario
  actual (ops ~0,2 s) coincide con el orden temporal.
- Los 4 fallos e2e son los del esqueleto; no los he investigado en esta ronda.
- No hice commit ni borre nada. Deje `_encargo/r13/_new_s_mapa_eval_backup.py`
  (copia identica del evaluador nuevo, usada para el intercambio con `eebb2d6`)
  y `_encargo/r13/ref/.../verdict_r13_new_oracle.json`; se pueden descartar.
