# RECIBO r14 — oraculo S-mapa (Grok)

Sobre `eebb2d6` + r13 sin commit. Sin commit, sin borrar, sin `python -c` ni heredoc.
No me declaro PASS: lo juzgan el verificador y el Auditor.

## Resultado de A — INCONCLUSO (los dos rasgos)

No se toco la fixture (`qa/fixtures/s_mapa_puntos.json` sigue en `sea_level_m` 0,0).

- `REGLA_COSTAS_r7.md` en `C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/REGLA_COSTAS_r7.md`, sha256 `2036b16d61e35c6bcb70e5bfb523908ac52ac033ea3c67fcb23996bd08725a9b` (cuadra).
- Script `_encargo/r14/recert_C2V3.py` sha256 `d7e26d77b7e0827111d2e624941965275c34d4a95bdd69b7accde06d4d1ba38a`.
- Procedencia `_encargo/r7/ref/procedencia.json` sha256 `f2991487cf040c4ad5f792b8d03265d3f7edbafafa260164cabe0a0dd072c4f5`: **13** sesiones citadas (una con 0 muestras), `n_done_r7` = 44135. El brief habla de 15 sesiones / 47 249 puntos; aqui se usaron solo las `run_*` que cita esa procedencia. Los sha256 de cada `samples.json` cuadran con los citados.
- C2 `nsR04C31` t40 `coast_ns` roi `[3960,545,3975,560]`: **16/256** (faltan 240), k*=8, tierra min 1,340 m (>=1,20), D1 0,340 m (>=0,20). Veredicto INCONCLUSO.
- V3 `ewR10C27` t84 `coast_ew` roi `[3533,1272,3548,1287]`: **16/256** (faltan 240), k*=8, tierra min 1,380 m (>=1,20), D1 0,380 m (>=0,20). Veredicto INCONCLUSO.
- Salidas: `_encargo/r14/recert_C2V3.json`, `_encargo/r14/recogida_C2V3.json` (480 puntos (x,z) en orden r,c de la malla 3,75 m).

La linea central (transecto) ya esta medida y el corte k*=8 es unico; faltan las 240 celdas del parche para certificar. Recogida r7: `ground_query` / sonda `dsbx-qa1+f041c0eddb6930af`, build `diag`, git `2ea0556`, `samples.json` por sesion bajo `C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/<run>/datos/`.

## B — no ejecutado

A no da OK en ambos. Fixture, acreditacion, captura y procedencia congeladas no se regeneraron.

## C — tope de salto normalizado por dt (`tick_ms`)

Campo de tiempo: `read.nk.tick_ms` = `g_Game.GetTime()` [ms], ya exigido en cada `map_world_read` (`s_mapa_eval.py:1983` / `:2072`). Es el tiempo de motor de la lectura, no el `t_ms` del puente HTTP.

- `DayZSandbox_dev/qa/s_mapa_eval.py:136` — `TIDE_RATE_M_S = 0.2`
- `:212-220` — `_tide_step_cap_m(dt_s) = max(0,05, 0,2 * dt_s)`
- `:223-261` — `_sea_tide_sequence_ok(..., ticks_ms=)`
- `:2007` / `:2078` — se recogen `tick_ms` junto a `sea_level_m`
- `:2114` — la secuencia usa ambos; salto sobre el tope → INCONCLUSO `world_geometry_mismatch` (nunca FALLA)

Tests C: `qa/tests/test_s_mapa_offline.py:5889` `test_r14_01`, `:5915` `test_r14_02`, `:5942` `test_r14_03`, `:6068` `test_r14_08`.

Verdes con r14: `Ran 9 tests in 21.774s OK` (`python _encargo/r14/run_r14_tests.py`).

Rojos con r13 (`_encargo/r13/_new_s_mapa_eval_backup.py` copiado temporalmente, restaurado despues; salida en `_encargo/r14/rojo_r13_C.txt`):
- `test_r14_01` FAIL: exit 2 `world_geometry_mismatch` (salto 0,08 > 0,05)
- `test_r14_02` OK (0,5 m ya era INCONCLUSO en r13)
- `test_r14_03` FAIL: mismo INCONCLUSO falso
- `test_r14_08` ERROR: no existe `_tide_step_cap_m`
- `Ran 4 tests in 6.692s FAILED (failures=2, errors=1)` rc=1

## D — mutantes

`_encargo/r14/mutar_r14.py`. Tests extra con **fixture sintetica a 1,0** (A incompleto): `:5968` `test_r14_04`, `:5993` `test_r14_05`, `:6018` `test_r14_06`, `:6049` `test_r14_07`, mas `test_r9_02_b`.

Todos mueren (`RESULTADO: PASS` del script de mutacion; el evaluador se restauro):

| mutante | n | efecto |
|---|---|---|
| M14a_sea_b_siempre_1 | 1 | MUERE (1 fail) |
| M14b_sea_b_siempre_0 | 1 | MUERE (2 fail) |
| M14c_nivel_fijo_0 | 1 | MUERE (4 fail) |
| M14d_sonda_vieja_clasifica_con_marea | 2 | MUERE (5 fail) |
| M14e_marea_fuera_rango | 1 | MUERE (2 fail) |
| M14f_sin_tope_salto | 1 | MUERE (2 fail) |

## E — reevaluacion 28-nov

- Oraculo r14 (`_encargo/r14/reeval_ref.py`): **INCONCLUSO** `invalid_sea_classification`, exit 2. No PASA. `_encargo/r14/verdict_r14_evidence_20261128.json`.
- `DIAGNOSTICO-BANDA-GRIS` (`_encargo/r14/reeval_ref_banda_gris.py`): pasa la clasificacion (2560/2560 celdas) y corta en `missing_independent_correspondence`, exit 2 **INCONCLUSO**. No cuenta como PASA. `_encargo/r14/verdict_banda_gris_20261128.json`.

## Discover

`python -m unittest discover -s qa/tests -t qa -p test_s_mapa_offline.py` desde `DayZSandbox_dev/`: `Ran 87 tests in 793.182s FAILED (failures=4)`. Las 4 son `test_e2e_*` del esqueleto (`unknown_verb` / `missing_code_token`). Ningun otro fallo.

`python -m py_compile` de lo tocado: exit 0.

## LO QUE NO PUDE VERIFICAR

- Las 2 sesiones extra (hasta 15 / 47 249) que el brief nombra y que no estan en `procedencia.json` de r7.
- Partida nueva / sonda `sea_b = y <= 1,0` (es de implementacion, no de esta ronda).
- `/workspace/audit-1108/queue/VAL-dsbx-smapa-oraculo-20261129.md` (no accesible); use la propuesta A de `C:/tmp/dsbx-m1-noche/PROPUESTA-ORACULO-SMAPA.md`.
- Que el verificador reproduzca `python _encargo/r14/recert_C2V3.py` byte a byte sobre las mismas `samples.json`.
- Independencia ciega de k*: k* se calcula con el detector de `s_mapa_eval.locate_world_feature_from_patch` (linea central, mar si y<=1,0), no reimplementando `costas_r7.py`.
