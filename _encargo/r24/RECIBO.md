# RECIBO r24 — Grok (cierre ronda 8)

No me declaro PASS. Trabajo en `C:/tmp/dsbx-sp-s-mapa-int`, HEAD `70bba559e7ed75b1b115253faead5df15ef65f63`, sin commits.

## Tabla hallazgo → cambio → test

| Hallazgo | Cambio | Test / evidencia |
|---|---|---|
| 1 BLOQ E9/sello | Ancla de ejecucion: `accreditation.approved_execution_probe_stamps` (lista blanca). Sello fuera de lista → `INCONCLUSO old_probe_unverified`. E9 segunda barrera sobre codigo activo (sin comentarios, sin cadenas para el cuerpo de SeaB, rechazo `#if/#ifdef/#ifndef/#else/#elif/#define`, una `SeaB` y una `Handles`, cuerpo `y <= DSBX_QA_SEA_CLASS_M` o `if`+`return 1.0`/`0.0`, literal de clase parseado a 1.0, Handles con map_* en codigo activo y no solo `client`). Regenerado por `gen_fixture_r18.py`. fx8 admite la clave nueva. | `test_r23_e9_synthetic_parts_negatives_and_positives` afirma `evaluate()` INCONCLUSO; positivos 1.0e0/1.0f y comentario `SurfaceIsSea`. `test_r24_m24a_stamp_outside_whitelist`. **M24a** MUERE por FAIL. |
| 2 ALTO wire | `wire.py` restaurado al blob de `22e406f` (`git hash-object` = `3d9df38e975ba413295f1273f7827410fa0253c2`). Overflow/NaN/cadena/bool en raster: `s_mapa_run.raster_cell_or_reason` / `unpack_raster_payload` → INCONCLUSO; evaluador: unpack `ValueError`/`OverflowError` → `height_outside_float32`. | `test_r24_runner_raster_overflow_and_nan`, `test_r23_y_int_10e400_inconclusive_no_raise`. |
| 3 MEDIO D1 | Detector y recert: `y_land >= sea_level_m + 0.20` (inclusivo), sin restar y comparar con 0.20. | `test_r24_d1_inclusive_120` (1.20 PASA, 1.1999 no). |
| 4 MEDIO Neon binary32 | No tocado (`_encargo/r18/verif_opus/`, `_encargo/r14/verif/verif_recert.py`). | Limitacion declarada abajo. |
| 5 MEDIO tests/mutador | Negativa E9 afirma veredicto de `evaluate()`. Recert: `main()` real, rc≠0 SHA malo y rc=0 SHA bueno (salidas en tmp). `mutar_r18.py` solo cuenta `FAIL:` (no ERROR). | `test_r23_e9_synthetic_parts_negatives_and_positives`, `test_r23_recert_bad_sha_exit_nonzero`. Mutador: `RESULTADO: TODOS_MUEREN`. |
| 6 BAJO float32 max | `normalize_height` compara `abs(y) > 3.4028234663852886e38` sin `struct.pack`. | `test_r24_normalize_rejects_beyond_float32_max`. |

## Decisiones para el Auditor

1. **Sello de ejecucion aprobado.** Unico sello en la lista: `79754423544d7ab2`, de `compute_probe_stamp_at_commit` sobre HEAD `70bba559e7ed75b1b115253faead5df15ef65f63`. `a36ed57` produce el mismo sello (misma sonda); no se duplica. Fuera de lista: `f041c0eddb6930af`, `f67e9a732c2d8367`.
2. **E9 no sustituye la lista.** La lista sella; E9 es barrera sobre el blob C activo de ese commit.
3. **`wire.py` es modulo compartido.** Queda el blob de `22e406f`. El desbordamiento de S-mapa se cierra en runner/evaluador.
4. **Neon / binary32.** El verificador de Neon clasifica clase/luma/transecto en binary32. No se ha cambiado. Las 512 alturas reales de C2/V3 son representables en binary32 y coinciden en ambos criterios (cotejo `ok: true`). Un ULP de binary64 en una altura sintetica puede discrepar; no aplica a las 512 medidas.
5. **D1 inclusivo.** Cota `y >= sea_level + 0.20` (1.20 m con mar 1.0). `1.2 - 1.0` en binary64 no se usa.

## Regeneracion y corridas (salidas)

`gen_fixture_r18.py` (2 veces): `cert_sha=d503b9215469350c5d109d587664208877c2deaa0fcf535c568150d32714ccbc`, nota de lista blanca. Idempotente en cert_sha.

`cotejo_recert_vs_verif.py`: `{"ok": true, "n_err": 0, "contraste_all_true": true}`

`cotejo_samples256.py`: `{"ok": true, "parches": {"C2": true, "V3": true}}`

`mutar_r18.py`: `RESULTADO: TODOS_MUEREN` (M16a–M24a; muertes por `FAIL:`, no ERROR). M24a: `test_r24_m24a_stamp_outside_whitelist`.

Suites (tras mutador, no en paralelo):

```
tests.test_s_mapa_offline: Ran 135 tests in 551.925s  OK (skipped=36)
qa.tests.test_s_mapa_impl_r3: Ran 6 tests in 8.046s  OK
```

## sha256

| sha256 | path |
|---|---|
| 806e0519f5285e7b79df17221ac08cc8cdfb19e7bb311fea699ae0d00f24dcec | `DayZSandbox_dev/qa/s_mapa_eval.py` |
| 367f399ffcd5bfb40bfd87ba70e917307dc99f3eeddf5974308bf66150554ea1 | `DayZSandbox_dev/qa/s_mapa_run.py` |
| 1677ed009233056b26bedc8308b2e0785e60eb181feee3ed5b08a850d004e050 | `DayZSandbox_dev/qa/wire.py` (blob `22e406f`, git `3d9df38e975ba413295f1273f7827410fa0253c2`) |
| 8290783a7b3b021100b6fb452bcbdc749d266db5019dcf935d8f3c6113fd8a02 | `DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json` |
| 37ebdb3d2546abdfd34ab8b29edb7d620b0676665841ac64f6330a52da6df902 | `DayZSandbox_dev/qa/tests/test_s_mapa_offline.py` |
| 7248d1c462a32913250adf13f2c2963af62af4dd655ea201900c7aed8043ac8e | `_encargo/r18/gen_fixture_r18.py` |
| 5e4241731bc51c3c84be4600ebf1fa8169d53b647c973f3c1c92ae1aaad71b3e | `_encargo/r18/mutar_r18.py` |
| ee03008ad5029ae5bfe4b674d1a8e6c782c1e8737423428a8e41355bd989066c | `_encargo/r18/procedencia_r18.json` |
| 64864bff766fc004e6e2badddbf3c24a120ef077b2406496be3156bc46ace82b | `_encargo/r18/recert_C2V3_r18.py` |

Sello aprobado de ejecucion: `79754423544d7ab2` ← commit `70bba559e7ed75b1b115253faead5df15ef65f63` (y `a36ed57` mismo sello).

## LO QUE NO PUDE VERIFICAR

- VAL original, compilacion Enforce de variantes, PBO desplegado, partida nueva in-game.
- Que el Auditor selle la lista; yo la regeneré desde HEAD/`a36ed57`.
- Suites distintas de `test_s_mapa_offline` y `test_s_mapa_impl_r3`.
- Que un sello futuro distinto de `79754423544d7ab2` (sonda C cambiada) entre en la lista sin volver a correr `gen_fixture_r18.py`.
