# RECIBO r15 — integracion oraculo + implementacion (Grok)

Sin commit. Rutas desde la raiz del worktree. No me declaro PASS.

Estado: hecho y corrido (oraculo + sonda + fake + fixture 1,0 + e2e + mutantes + reeval). Lo juzgan otra familia y el Auditor.

## Cambios (path:line)

### 1. Sonda y fake
- `DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c:7` `DSBX_QA_SEA_CLASS_M = 1.0`.
- `DSBX_QA_X_Map.c:138-145` `SeaB(y)` clasifica `y <= DSBX_QA_SEA_CLASS_M`. Tres usos: world_read, SampleCell, locate.
- `DSBX_QA_X_Map.c:572` `prom = yland - DSBX_QA_SEA_CLASS_M` (D1 / prominence). `SurfaceGetSeaLevel` solo publica `sea_level_m` (`:288`).
- `DayZSandbox_dev/qa/fake_ext_map.py:18` `SEA_CLASS_M = 1.0`; `:104-105` `_sea_b`; `:305` `prom = yland - SEA_CLASS_M`.

### 2. Oraculo
- `DayZSandbox_dev/qa/s_mapa_eval.py:126-136` marea observada `[0,5; 1,0]`; tope `max(0,05, 0,2*dt)`.
- `s_mapa_eval.py:219-266` `_sea_tide_sequence_ok`: ordena por `tick_ms`; reloj no monotono → False (INCONCLUSO); dt negativo no cae al suelo 0,05.
- `s_mapa_eval.py:269-275` `_sea_class_exact` con nivel de fixture 1,0.
- `s_mapa_eval.py:1370-1372` `sea_level_m` distinto de 1,0 → `unaccredited_fixture` (0,0 rechazado).
- `s_mapa_eval.py:1855-1857` y `:2350` MAP-01 reconstruye luma con `certifying_capture.global_luma_range` (no el min vivo de tierra, que con mar a 1,0 encoge el contraste).
- `DayZSandbox_dev/qa/s_mapa_run.py:247-249` el PNG Plan B usa el mismo rango acreditado.
- `_probe_c_problems` vive en `DayZSandbox_dev/qa/tests/test_s_mapa_offline.py:179-216`: exige `y <= DSBX_QA_SEA_CLASS_M|1.0`; prohibe `SurfaceIsSea` y marea en `prom`/`SeaB`.
- Fixture: `_encargo/r15/gen_fixture_r15.py`; `DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json` `sea_level_m=1.0`; C2/V3 de `run_20261129T012637Z`; C1/C3/V1/V2 k* 8/8/7/8; superficies P_GROUND/P_BRIDGE copiadas de HEAD (r8/r9 medidos); P_GROUND `samples_256` reclasificado a `y<=1.0`.
- `certifying_capture_sha256` = `7a6bd451202c1eb271ce77ded656c9170c29c5f3230ac674a26199da85543d9e`.
- Procedencia: `_encargo/r15/procedencia_r15.json` (14 sesiones, incluida `run_20261129T012637Z` sha `ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9`).

### 3. Tests implementacion
- `DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py`: parsea `SeaB` real; paridad fake/sonda (y=1,0, 1,0+eps, 0,85, NaN, neg, yland en (1,0; 1,2) con marea 0,5 y 1,0); copia 279597c no pasa el oraculo con la fixture real.

### 4. Tests oraculo / e2e
- `test_s_mapa_offline.py:1826` `_hist_rejected_new_sea_level`: evaluadores historicos (e64c0d1, 723d08c, d92f798, 2ea0556, efe577a) dan `unaccredited_fixture` con mar 1,0; no se finge PASA.
- `test_r15_01` (`:6173`) dt 0,6 s y salto 0,15 m → INCONCLUSO `world_geometry_mismatch`.
- `test_r15_02` (`:6201`) mutante SurfaceIsSea / marea en prom.
- MAP-01 / raster: PNG sintetico y e2e cuantizan con `global_luma_range` acreditado (`test_s_mapa_offline.py` builder ~1045; `s_mapa_run.py:247`).

### 5. Reeval
- `_encargo/r13/ref/evidence_smapa_20261128/` con oraculo r15 → INCONCLUSO `unaccredited_fixture` (exit 2). Pegado en `_encargo/r15/verdict_r15_evidence_20261128.json`.
- `reeval_ref_banda_gris.py` no tocado.

## Hashes sha256 (CPython 3.14, fichero en disco)

```
9477707d8bfd542e152052835dab0cb7762350ceb24d64493110a0aad198aff3  DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json
3a3e14201f00bf979395d58e5ee67f7de8ebe5920e8410f6a3529415799300db  DayZSandbox_dev/qa/s_mapa_eval.py
fdcd625652412a8bb82d3105a90eefad406ebd70a866891ad276cc10ed398112  DayZSandbox_dev/qa/s_mapa_run.py
3fd8eb0e769868b2c4c8ec88bd80d0e1745d431540292479e945553b9f594646  DayZSandbox_dev/qa/fake_ext_map.py
0f43e1cfe52b53b4d10a5d616dab82190336d97cc9684f45c13e9270f7992628  DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c
8d32815d7d488aed6bb1fa5b32519634cea1a17cafb28a5a6af2f95cda9971ae  DayZSandbox_dev/qa/tests/test_s_mapa_offline.py
8cca0f2252b24d819cd50542b94516e6aa67e3e710e4a4d16a21209316074e5d  DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py
```

## Tests y salidas

py_compile de eval/run/fake/offline/impl_r3: exit 0.

```
Ran 89 tests in 514.738s
OK
```
(`python -m unittest discover -s qa/tests -t qa -p test_s_mapa_offline.py` desde `DayZSandbox_dev/`, C:\Python314\python.exe). Pegado `_encargo/r15/discover_out.txt`.

```
Ran 4 tests in 0.200s
OK
```
(`-p test_s_mapa_impl*.py`). Pegado `_encargo/r15/impl_out.txt`.

e2e `test_e2e_m1_gate_spike_s_mapa_offline_full_and_evaluate_only`: rc 0 PASA (dump `_encargo/r15/debug_e2e.py`, evidencia temporal `E:\dsbx-tmp\temp-grok-smapa15\e2e_r15_c54ontn3\ev_offline`).

Linter Knowledge-Pack `tools/dayz-script-validator/scripts/script_validator.py qa/probe/DayZSandbox_QA --vanilla-root P:/scripts`: `"errors": []`, `"status": "WARN"` (ES-EMPTY-IFDEF en `DSBX_QA_Probe.c:397`, preexistente). Proceso exit 2 por WARN; se gatea por `errors`. Pegado `_encargo/r15/linter_out.txt`.

## Mutantes (`_encargo/r15/mutar_r15.py`, salida `_encargo/r15/mutar_out.txt`)

Todos mueren (rc tests != 0); `s_mapa_eval.py` restaurado (checksum coincidente):

- M15a sea_b siempre 1 — MUERE
- M15b sea_b siempre 0 — MUERE
- M15c nivel fijo 0,0 — MUERE
- M15d sonda vieja clasifica con marea — MUERE
- M15e marea fuera de [0,5; 1,0] — MUERE
- M15f salto de marea sin tope — MUERE

## LO QUE NO PUDE VERIFICAR

- In-game / DayZDiag / MCP: no corrido. Solo offline + fake.
- Correspondencia satelite independiente de C2/V3: no regenerada; se copio la geometria de imagen de HEAD salvo parches C2/V3 y reclasificacion P_GROUND.
- `_probe_c_problems` no esta en `s_mapa_eval.py`; esta en el modulo de tests (`test_s_mapa_offline.py:179`). El oraculo no re-parsea la sonda en `evaluate`.
- Reeval 20261128: INCONCLUSO por `unaccredited_fixture` (fixture historica a 0,0), no por un cheque MAP-* de clasificacion con marea sobre una fixture 1,0.
- `test_s_mapa_impl_r2.py` sigue en el arbol; la puerta que corrí es `test_s_mapa_impl*.py` (4 tests, r3).
- No verifique byte-a-byte el PNG 4096 contra un oro externo; MAP-01 del e2e y de discover comparan PNG vs reconstruccion con el rango acreditado.
- No hay commit.
