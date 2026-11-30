# RECIBO r25 — Grok (cierre ronda 9)

No me declaro PASS. Trabajo en `C:/tmp/dsbx-sp-s-mapa-int`, HEAD `d77da87df972e43a728e601d1ea13488c5bd8fef`, sin commits.

## Tabla hallazgo → cambio → test

| Hallazgo | Cambio | Test / evidencia |
|---|---|---|
| 1 ALTO raster | `run_part` captura `OverflowError`/`ValueError`/`TypeError` en `issue_one` (fase raster) y en celdas (`raster_cell_or_reason` / `unpack_raster_payload`). Parte INCONCLUSO con `height_outside_float32` (reasons no vacio). | `test_r24_runner_raster_overflow_and_nan` pasa por `run_part()` (contexto sintetico) y afirma veredicto de la parte + motivo para `10**400`, NaN, inf, cadena y booleano en `y_m` y `sea_b`. |
| 2 ALTO SHA | Recert admite `DSBX_QA_PROCEDENCIA_R18` (default igual). El test copia el JSON a tmp y no escribe `_encargo/r18/procedencia_r18.json`. | `test_r23_recert_bad_sha_exit_nonzero`: rc≠0 con SHA malo e informe con `run_20261129T012637Z`; rc=0 con el correcto. |
| 3 MEDIO E9 Handles | Cuerpo de `Handles` exige `return true` tras `map_world_read`. `SurfaceIsSea` y tokens de constante se buscan en codigo activo sin literales. | `test_r25_e9_handles_return_false_evaluate` (`evaluate` INCONCLUSO `old_probe_unverified`). `test_r25_e9_comment_dies_on_seab_not_constant`, `test_r25_e9_string_dies_on_seab_not_constant`, `test_r25_e9_client_only_keeps_verbs`. |
| 4 MEDIO binary32 int | `normalize_height` compara enteros contra `FLOAT32_MAX_INT = 2^128-2^104` antes de `float()`. | `test_r24_normalize_rejects_beyond_float32_max`: `int(3.4028234663852886e38)` pasa; `+1` y `+2**104` INCONCLUSO. |
| 5 MEDIO mutador | Cada mutante declara un test FAIL concreto. M20b partido: rev-parse / lista blanca / E9. Impl no lanza la suite completa. | `mutar_r18.py` `RESULTADO: TODOS_MUEREN`. M20b_quita_rev_parse → `test_r25_rev_parse_short_279597_isolated`. |
| 6 BAJO | (a) `7.850453` entra en una celda de parte sintetica y `evaluate()`. (b) SHA del generador abajo. (c) `ls-tree -z` en `compute_probe_stamp_at_commit`; sello `79754423544d7ab2` intacto en 70bba559 y a36ed578. | `test_r23_map01_roundtrip_non_float32_and_y_just_over_one`. Fixture `8290783a...` sin cambio. |

## Decisiones para el Auditor

1. **Raster.** El desbordamiento se cierra en el runner de S-mapa, no en `wire.py` (sigue el blob de `22e406f`).
2. **Procedencia.** La recertificacion por defecto lee el JSON versionado; el entorno solo aísla pruebas.
3. **E9.** `return false` en el ramal de `map_*` no basta aunque las comparaciones de verbo sigan en el cuerpo.
4. **Enteros JSON.** El limite es el entero exacto de binary32, no el redondeo de `float(int)`.
5. **M20b.** Tres mutantes: resolucion de commit, lista blanca, E9. Cada uno muere por su test.
6. **Sello.** `ls-tree -z` no cambia `79754423544d7ab2` en las refs fijas.

## Regeneracion y corridas (salidas)

`gen_fixture_r18.py` (2 veces, refs fijas 70bba559 / a36ed578): `cert_sha=d503b9215469350c5d109d587664208877c2deaa0fcf535c568150d32714ccbc`. Idempotente.

`cotejo_recert_vs_verif.py`: `{"ok": true, "n_err": 0, "contraste_all_true": true}`

`cotejo_samples256.py`: `{"ok": true, "parches": {"C2": true, "V3": true}}`

`mutar_r18.py`: `RESULTADO: TODOS_MUEREN` (tras las suites no; mutador primero).

Suites (tras mutador, no en paralelo):

```
tests.test_s_mapa_offline: Ran 140 tests in 555.542s  OK (skipped=36)
qa.tests.test_s_mapa_impl_r3: Ran 6 tests in 4.135s  OK
```

## sha256

| sha256 | path |
|---|---|
| 9299e34e39119a6d044e20b99b8e7e4e5501a722effaf9d282dd3e5eb7a95fa1 | `DayZSandbox_dev/qa/s_mapa_eval.py` |
| 0efb2ffb9adb79d1ee69dc867ddff6ace564ed3b007d85e2fda3047a76247788 | `DayZSandbox_dev/qa/s_mapa_run.py` |
| 1677ed009233056b26bedc8308b2e0785e60eb181feee3ed5b08a850d004e050 | `DayZSandbox_dev/qa/wire.py` (blob `22e406f`, git `3d9df38e975ba413295f1273f7827410fa0253c2`) |
| 8290783a7b3b021100b6fb452bcbdc749d266db5019dcf935d8f3c6113fd8a02 | `DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json` |
| 7fc507851392a9ce9b4d43ef53cdb972bfe6977251736ed396b7e561643a9598 | `DayZSandbox_dev/qa/tests/test_s_mapa_offline.py` |
| 5e6ada76c07e021a75e1e218949e8506290aebe6e0559eea82406e1ea7db8c9e | `DayZSandbox_dev/qa/f03_common.py` |
| 013b213797235333c4e4f6b122171fd57760c27fd704142f14b8b2c625525243 | `_encargo/r18/gen_fixture_r18.py` |
| 8f01e440420608a806eb539b7aa08e3c4abd88d5993346883616ea7aaabf68d5 | `_encargo/r18/mutar_r18.py` |
| ee03008ad5029ae5bfe4b674d1a8e6c782c1e8737423428a8e41355bd989066c | `_encargo/r18/procedencia_r18.json` |
| 8ce813382223c902c2c43d19412fc12c9da0db2f95fb54386b7cc5c789814d99 | `_encargo/r18/recert_C2V3_r18.py` |

Sello aprobado de ejecucion: `79754423544d7ab2` ← `70bba559e7ed75b1b115253faead5df15ef65f63` y `a36ed578ad5fe8e5510a5b16178979b5a199f5f3` (y HEAD `d77da87`, misma sonda). SHA del generador (este HEAD): `013b21379723…`.

## LO QUE NO PUDE VERIFICAR

- VAL original, compilacion Enforce de variantes, PBO desplegado, partida nueva in-game.
- Que el Auditor selle de nuevo la lista; el sello recalculado coincide con el congelado.
- Suites distintas de `test_s_mapa_offline` y `test_s_mapa_impl_r3`.
- Un sello futuro distinto de `79754423544d7ab2` sin volver a correr `gen_fixture_r18.py`.
- Que `ls-tree -z` cambie el sello si algun arbol futuro tiene rutas entrecomilladas; en 70bba559/a36ed578/d77da87 no cambia.
