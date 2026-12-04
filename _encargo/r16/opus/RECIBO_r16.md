# RECIBO r16 — cierre hallazgos Opus ronda 2 (Grok)

Sin commit. Rutas desde la raiz del worktree. No me declaro PASS.

Estado: hecho y corrido (oraculo + sonda parse + fake + tests + mutantes + linter). Lo juzgan otra familia y el Auditor.

## Cambios (path:line)

### 1. Productor != verificador y procedencia (Opus 1)

- `_encargo/r14/recert_C2V3_r15.py:251-270` `procedencia` cita `_encargo/r15/procedencia_r15.json` (14 sesiones). `producido_por` = recert_C2V3_r15.py, productor Grok r14/r15 + RP. `verificado_por` = `_encargo/r14/verif/verif_recert.py` y salida `_encargo/r14/verif/recert_verif_r15_salida.json` con sha256.
- `_encargo/r14/recert_C2V3_r15.json` alineado (n_sesiones 14, mismos campos).
- `_encargo/r16/cotejo_independiente_C2V3.py`: no importa gen_fixture ni recert. Parte de `parches_r7.linea_central` del verificador, deriva k*, x/z medio k*-1/k*, u/v = x/3,75 y (15360-z)/3,75. C2: k*=8, x=14880, z=13288.125, u=3968, v=552.5. V3: k*=8, x=13276.875, z=10560, u=3540.5, v=1280.
- `_encargo/r15/gen_fixture_r15.py:380-394` compara C2/V3 contra ese cotejo y sale si difiere.
- Plan B: el detector de imagen (luma de SurfaceY) no es un satelite independiente; u/v del cotejo son la dual de la rejilla. Nota en `s_mapa_run.py` provenance `notes` (`s_mapa_run.py:305-309`) y aqui. Contrato `accredited_ingame` / schema no tocado (`gen_fixture_r15.py:465`).
- Captura sintetica: `patch_row_ops` de C2/V3 se reconstruyen de ground_query `run_20261129T012637Z` sha `ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9`, no de world_read in-game; stamp/head/hello se copian de HEAD. El Auditor decide si lo acepta.

### 2. Constante de la sonda (Opus 3)

- `_probe_c_problems` (`test_s_mapa_offline.py:194-247`): exige `DSBX_QA_SEA_CLASS_M = 1.0`; SeaB compara `y <= DSBX_QA_SEA_CLASS_M`; `y <= 1.0` solo cuenta en el cuerpo de SeaB; `SurfaceGetSeaLevelMin/Max` prohibidos; `SurfaceGetSeaLevel` solo en `float seaLevel = ...` y `PutNum(..., "sea_level_m", ...)`; `yland - t` / seaLevel en prom prohibido.
- Mutante constante a 0,0: M16h, muere `test_a_parse_seab_and_call_sites` (y b, c).

### 3. Tests de sonda no tautologicos (Opus 2 y 4)

- `test_s_mapa_impl_r3.py`: `test_b` llama `MapFakeExt._locate` real con marea inyectada 0,5 y 1,0; found y prominence_m iguales. Float32 siguiente/anterior a 1,0 (`_nextafter32`). NaN ya no se compara consigo mismo.
- `MapFakeExt(legacy_sea=True)` (`fake_ext_map.py:52,104-109`): `SurfaceIsSea || y <= marea` con SurfaceIsSea = y<=0. `test_c_e9_legacy_fake_fails_oracle`: evidencia sintetica reclasificada por el fake y `evaluate` real → INCONCLUSO `invalid_sea_classification`. Copia de sonda 279597c en `DayZSandbox_dev/qa/tests/fixtures/DSBX_QA_X_Map.c.279597c` sha `5ad73c6c33aecd987471b5559f6b83b8daf465c7f35eddcc16ef56ab460e5002`. El test no usa git ni `_encargo`.

### 4. MAP-01 global_luma_range (Opus 5)

- `s_mapa_eval.py:1379-1385` y `:1856-1862`: falta / no finito / no (y_min < y_max) → INCONCLUSO `invalid_global_luma_range` (no KeyError).
- `s_mapa_run.py:247-255`: `ValueError("invalid_global_luma_range")`, no cae al min/max vivo.
- Motivo real (cambio de contrato): conservar la geometria de imagen de r7 (`rango_global`), no «contraste». El Auditor debe confirmarlo.

### 5. Aserciones historicas (Opus 6)

- `_load_s_mapa_eval_at_commit` envuelve `evaluate` con `_hist_part_sea0` (`test_s_mapa_offline.py:1861-1911`): copia de la parte a sea_level_m=0,0 y sea_b reclasificado y<=0,0. Los evaluadores historicos ya no cortan en `unaccredited_fixture` por el 1,0. `test_only_map03_changes_verdict_against_e64c0d1` verde. No queda el atajo vacio como puerta.

### 6. Lista blanca fixture (Opus 7)

- `test_fx8_01_fixture_medida`: C2 y V3 libres; C1/C3/V1/V2 solo sea_b, sea_level_m, ncell impar (sea_b empaquetado), nv de sea_level, luma derivada de sea_b.

### 7. Mutantes (Opus 8)

- `_encargo/r16/mutar_r16.py` + `_encargo/r16/mutar_out.txt`. Todos mueren; ficheros restaurados.

### 8. test_s_mapa_impl_r2.py (Opus 9)

- Retirado. Nadie lo importaba. Recuento: 3 tests en `test_s_mapa_impl*.py` (r3).

### 9. Restos (Opus 11)

- Docstrings `_tide_step_cap_m` / `_sea_tide_sequence_ok`: NaN si dt invalido; rango [0,5;1,0]; sin «0,0 heredado». Test r13 docstring fixture a 1,0.
- `s_mapa_run.py`: CRLF→LF (`restore_run_nl.py`) para que el diff muestre el cambio de luma_range.
- Parche C2: 11 celdas de tierra en (1,0; 1,2) minimo 1,0099 (V3: 7 celdas, 1,0200) fuera de la linea central. La regla tierra>=1,20 y D1>=0,20 se aplica a la linea central. El Auditor debe confirmarlo.

## Hashes sha256 (CPython 3.14)

```
fc3a0e66b786c81aba198c1c67feb733e4c110338bff5b17e82e608154808bb8  DayZSandbox_dev/qa/s_mapa_eval.py
ace97791bd9ab7365d7ba5cdc17b6c157dd81728ab5705bc9ce9d5d5e919ce7a  DayZSandbox_dev/qa/s_mapa_run.py
30786778db1d6c45ea221dd12817857bd82eb0b6ad0b188ea4d1af2c22576fcf  DayZSandbox_dev/qa/fake_ext_map.py
0f43e1cfe52b53b4d10a5d616dab82190336d97cc9684f45c13e9270f7992628  DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c
47dd62dd4f1e139af13ed4cc1c5e4235e790a1d8024cef7e8cacf039ab8674fb  DayZSandbox_dev/qa/tests/test_s_mapa_offline.py
be15cc14f4dae86e6763fc28ae5712eac9a8779c8e1948c2ee0b9abad3c849aa  DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py
5ad73c6c33aecd987471b5559f6b83b8daf465c7f35eddcc16ef56ab460e5002  DayZSandbox_dev/qa/tests/fixtures/DSBX_QA_X_Map.c.279597c
f82e563f5a11898fe2fac9c8f88512b94e57f4ebbf8024dcbca7cd90333daab0  _encargo/r14/recert_C2V3_r15.py
3b892aeb2cbafaec7f79bb9f5f20ab9e0474d0c765f0dc28afe0d752b4a36afd  _encargo/r14/recert_C2V3_r15.json
e26ec5fd3bfca0a700a6f813a87348f97ad5b310f5d1d5f75f77ae801fa19a35  _encargo/r15/procedencia_r15.json
1b705dd7d0aa5030177ed162bda1d63b177350265a5cdd6e18e519adb91156f1  _encargo/r15/gen_fixture_r15.py
b74517b5aa3f587684acb6a35f3014c27a2a36c5d10a1ca62fbfc552335346b2  _encargo/r16/cotejo_independiente_C2V3.py
```

verif: script `_encargo/r14/verif/verif_recert.py`; salida sha `6323f6e7b97e55bd6e1a222cefa2d957bffe7c3402117d8065eafd3c4981b08a`.

## Tests y salidas

py_compile de eval/run/fake/offline/impl_r3/cotejo/recert/gen_fixture/mutar: exit 0.

```
Ran 89 tests in 515.957s
OK
```
(`python -m unittest discover -s qa/tests -t qa -p test_s_mapa_offline.py` desde `DayZSandbox_dev/`, C:\Python314\python.exe). Pegado `_encargo/r16/discover_out.txt`.

```
Ran 3 tests in 2.632s
OK
```
(`-p test_s_mapa_impl*.py`).

Linter Knowledge-Pack: `"errors": []`, `"status": "WARN"` (ES-EMPTY-IFDEF en `DSBX_QA_Probe.c:397`, preexistente). Proceso exit 2 por WARN; se gatea por `errors`. Pegado `_encargo/r16/linter_out.txt`.

## Mutantes

Todos mueren; restaurado True. Pegado `_encargo/r16/mutar_out.txt`.

- M16a sea_b siempre 1 — `test_r14_04_sea_b_siempre_1`
- M16b sea_b siempre 0 — `test_r14_05_sea_b_siempre_0`, `test_r14_06_sonda_vieja_entre_marea_y_1`
- M16c nivel fijo 0,0 — `test_r9_02_d_controles`
- M16d clasifica con marea — `test_r14_06_sonda_vieja_entre_marea_y_1`
- M16e marea fuera de rango — `test_r14_07_marea_fuera_rango`
- M16f salto sin tope — `test_r15_01_dt_06s_salto_015_inconclusive`
- M16g tope fijo 0,05 — `test_r14_08_tope_unitario`
- M16h constante sonda 0,0 — `test_a_parse_seab_and_call_sites` (tambien b y c)
- M16i prom con marea en locate del fake — `test_b_parity_edges`

## LO QUE NO PUDE VERIFICAR

- In-game / DayZDiag / MCP: no corrido.
- Oraculo congelado en commit antes de la evidencia: este worktree sigue sin commit (a36ed57 es r15). No lo maquillo.
- Cotejo: deriva de `linea_central` del verificador; no reabre los samples.json crudos en esta ronda (el verificador ya los recorrio).
- Detector de imagen no es independiente por diseño Plan B.
- `accredited_ingame: True` sigue en la fixture con patch_row_ops reconstruidos; el Auditor decide.
- Extra `notes` en `map_provenance.json` del runner: el schema v4 no las exigia; evaluate las ignora.
- No hay commit.
