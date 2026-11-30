# RECIBO r23 — Grok (cierre ronda 7)

No me declaro PASS. Trabajo en `C:/tmp/dsbx-sp-s-mapa-int`, sin commits.

## Tabla hallazgo → cambio → test

| Hallazgo | Cambio | Test / evidencia |
|---|---|---|
| 1 BLOQUEANTE E9 | `_probe_e9_source`: extrae `SeaB` y `Handles`; condicion EXACTA `y <= DSBX_QA_SEA_CLASS_M`; una sola definicion `= 1.0`; tokens que contienen el nombre (`_ALT`) rechazados; verbos map_* DENTRO de `Handles`; `return false` incondicional rechazado. | `test_r23_e9_structural_rejects_alt_compound_handles`, `test_r23_e9_synthetic_parts_negatives_and_positives` (HEAD y `a36ed57` PASA). **M23a** MUERE. |
| 2 ALTO float32 | `normalize_height` compartida (runner + evaluador + detector). Representacion: float64 finito que cabe en el *rango* binary32; **no** se sustituye por mantissa float32. Clase de mar: `y <= 1.0` sobre ese float64. | `test_r23_map01_roundtrip_non_float32_and_y_just_over_one` (`full_raster_mismatch_px == 0`; `1.00000001`+`sea_b=1` no PASA). **M23b** MUERE. |
| 3 ALTO recert rc | `recert_C2V3_r18.py` `return 0 if all_ok else 1`. | `test_r23_recert_bad_sha_exit_nonzero` (SHA citado de `012637Z` en memoria). |
| 4 MEDIO procedencia | MAP-01 exige `y_min_m`/`y_max_m` = rango observado (`provenance_luma_range_mismatch`). | `test_r23_provenance_r7_range_fails_map01`. **M23c** MUERE. |
| 5 MEDIO mutantes | Negativos funcionales M22b (`png_luma_range` observado), M22a (partida con `MapFakeExt._sea_b`), M21b (INCONCLUSO global con `procedencia_fallos` presente). `mutar_r18.py` cita esos tests. | **M21b/M22a/M22b** MUEREN por esos tests. |
| 6 BAJO overflow | `OverflowError`/`ValueError` en `normalize_height`, `_is_finite_num` y `wire._check_num_list`. | `test_r23_y_int_10e400_inconclusive_no_raise` (`INCONCLUSO` `height_outside_float32`). |

## Decision para el Auditor (hallazgo 2)

Runner y evaluador usan **la misma** `normalize_height`: float64, con guarda de rango float32. La clase de mar se valida sobre ese float64 (`y <= 1,0`). No se redondea a mantissa float32 (si se redondeara, `1.00000001` colapsaria a `1.0` y `sea_b=1` pasaria). El raster usa esas mismas alturas.

## sha256 de lo tocado

| sha256 | path |
|---|---|
| 814750d644e46d1d64d95ffc38edb65275efc61368fd11cc49e6f71fc08d95ba | `DayZSandbox_dev/qa/s_mapa_eval.py` |
| 356a47b23ea0b9030be1942fd001a731c7564be02dac15c2268e80949af5306a | `DayZSandbox_dev/qa/s_mapa_run.py` |
| f56c0cb8c6b0c4ae661e267f5dd356ad50946d570c7d1d48210961ababc355d3 | `DayZSandbox_dev/qa/wire.py` |
| 09ea3bd357528bf7a92fa821c6a61f92061f19636f1fbb2bb063c5f8093de65e | `DayZSandbox_dev/qa/f03_common.py` (sin cambio) |
| 512a778852626ce648fd9d3f7067b6337d210576bb87e9cab835779f133eac82 | `DayZSandbox_dev/qa/fake_ext_map.py` (sin cambio) |
| 2a802203614a5727b668b556caf787a34f6259c1a4aeece7d091dc858cd190e8 | `DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json` (mismo hash r21/r22) |
| fa874383ad7c821e97f1aec294bbfe1c11a38665b7d4330e5406086c70983eb3 | `DayZSandbox_dev/qa/tests/test_s_mapa_offline.py` |
| 4971005f1ddb2928efd0d40eb87426cd3dc03ee78c86d12cfc133db609ed884d | `DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py` (sin cambio) |
| 9e2371ffeca5771536045297d4e80cce7467b9838fe484bb161c821d3d9d79e9 | `_encargo/r18/gen_fixture_r18.py` (sin cambio) |
| f8d5c5091de651ea546a693406a210bb19e162654737e0f326e1dffe3a944607 | `_encargo/r18/procedencia_r18.json` (sin cambio) |
| 4a1184a7c36c70935bfcd190d3f622f087a2251d1c5f2949a945601127d84846 | `_encargo/r18/recert_C2V3_r18.py` |
| b0cd7f0f82ceb6874daa04913cba9d685252e04b9825aaa25cc8c8d5d3f2b830 | `_encargo/r18/recert_C2V3_r18.json` |
| 85727af012c0d4e3b9856a06ac4280aae5b46f394d0947fad71c6bec2ebdc24e | `_encargo/r18/cotejo_recert_vs_verif.py` (sin cambio) |
| 7ccca5214a974235f23e42918efdd45706c145831c58908e4fa4367193240dae | `_encargo/r18/cotejo_recert_vs_verif_salida.json` |
| e28fd916e405d6ca0656c6568884b99c2e304e4370585b4d2fa9945589cb6ede | `_encargo/r18/mutar_r18.py` |

No toqué `_encargo/r14/verif/verif_recert.py` ni `_encargo/r18/verif_opus/` ni el brief.

## Comandos y salidas reales

```
python -B _encargo/r18/gen_fixture_r18.py
# escrito .../s_mapa_puntos.json
# cert_sha=d503b9215469350c5d109d587664208877c2deaa0fcf535c568150d32714ccbc
# n_sesiones=14
# segunda corrida: mismo cert_sha

python -B _encargo/r18/recert_C2V3_r18.py
# veredicto PASA
# C2 256 k* 8 tierra 1.339996337890625 d1 0.339996337890625 PASA
# V3 256 k* 8 tierra 1.3798913955688477 d1 0.37989139556884766 PASA
# exit 0 (all_ok)

python -B _encargo/r18/cotejo_recert_vs_verif.py
# {"ok": true, "n_err": 0, "contraste_all_true": true}

python -B _encargo/r17/cotejo_samples256.py
# {"ok": true, ... "parches": {"C2": true, "V3": true}}

python -B -m unittest qa.tests.test_s_mapa_offline -v
# cwd DayZSandbox_dev
# Ran 131 tests in 506.245s
# OK (skipped=36)
# log: _encargo/r23/smapa_r23_offline.txt

python -B -m unittest qa.tests.test_s_mapa_impl_r3 -v
# Ran 6 tests in 3.832s
# OK
# log: _encargo/r23/smapa_r23_impl.txt

python -B _encargo/r18/mutar_r18.py
# RESULTADO: TODOS_MUEREN
# M21b/M22a/M22b/M23a/M23b/M23c MUEREN
# log: _encargo/r23/smapa_r23_mutar.txt
```

## LO QUE NO PUDE VERIFICAR

- In-game, PBO, Enforce compilado, DayZDiag.
- Recuento 47 517 / 47 249 / 44 647 en disco.
- Que skip=36 sean exactamente las 29 guardas mas otros subtests.
- Idempotencia byte a byte de `gen_fixture_r18.py` (mismo `cert_sha`; no comparé el JSON entero).
- `verif_opus` / Neon tras el recert (no lo ejecuté; no toqué esos ficheros).
- Que una partida real Chernarus conserve `mean_abs_diff_flipped >= 15` con el rango observado.
- `test_r23_e9_synthetic_parts`: los negativos de evaluate() con HEAD+sello aprobado no ejercen E9 (el sello sigue en `approved_exec`); el rechazo estructural se verifica en `_probe_e9_source`. Los positivos HEAD/`a36ed57` sí pasan `evaluate`.
