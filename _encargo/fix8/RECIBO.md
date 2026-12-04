# RECIBO fix8 — S3 (Grok)

Worktree: `C:/tmp/dsbx-sp-s3-impl24` rama `claude/s3-impl24`. Sin commit. Sin PASS.

Intercambio `roam_urban_center` <-> `roam_open_center` (solo x_m/z_m) para alinear nombres con el censo de la partida 6 `4c7cb29`: (4600,10300) `buildings_near_n=0`; (4400,9800) `buildings_near_n=10`. Umbrales `buildings_near_min`/`max`, radios y `s3_eval.py` intactos.

## Tabla por check

| Check | Causa raiz (evidencia) | Clase | Cambio | Test |
|---|---|---|---|---|
| S3-05 urban:not_enough_buildings | Partida 6 `4c7cb29` job `-1270`: 0 edificios en (4600,10300); job `-1271`: 10 en (4400,9800). Oracle: urban >=3, open <=2. Nombres invertidos vs censo. | (c) mundo/fixture | Swap coords urban/open. | `test_neg_sol1_12_environments_by_location_and_census` + S3CheckNegativeTests |

## CAMBIOS AL ORACULO PARA EL DUENO DEL ORACULO

Justificacion: censo real partida 6 `4c7cb29` (y misma cifra en partida 5 `da90e8c`). Riesgo: la asignacion nueva no se ha andado en juego; los ROAM en (4400,9800) y (4600,10300) si corrieron en las partidas 5 y 6.

| path:line | que |
|---|---|
| `DayZSandbox_dev/qa/fixtures/s3_marks.json:65-66` | `roam_urban_center` x/z 4400/9800 (antes 4600/10300) |
| `DayZSandbox_dev/qa/fixtures/s3_marks.json:72-76` | `roam_open_center` x/z 4600/10300; note actualizada al censo 0 vs 10 |
| `DayZSandbox_dev/qa/fake_ext_actor.py:111` | `URBAN_CENTER = (4400.0, 9800.0)` |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:640-648` | builder S3-05 observa y ROAM en centros nuevos |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:1422-1424` | fuera de radio urbano relativo a (4400,9800) |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:1755-1757` | sol1-12 dx/dz respecto a centros nuevos |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:2321` | dest_outside_ring ancla (4402,9800) |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:2707` | r8_09 centros urban/open |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:2752` | r8_12 pin en centro urbano nuevo |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:3006-3007` | r8b_02 centros |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:3028-3035` | r8b_03 anillo alrededor de (4400.3,9800) |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:3051-3052` | r8b_04 cx/cz por job |
| `DayZSandbox_dev/qa/tests/test_s3_offline.py:3115` | r8b_07 roam_ring (4402,9800) |

`s3_eval.py`: sin cambios (lee coords de la fixture; umbrales min/max intactos).
`test_s3_impl_safety.py`: sin coords de estos centros.

## Tests (salida)

`tests.test_s3_impl_safety` + `tests.test_s3_offline.S3CheckNegativeTests` cwd `DayZSandbox_dev/qa`, Python 3.14: **52 tests, rc=0, 12.963 s**. No se lanzo e2e largo. Linter no pedido (no se toco .c).

## Lo que no pude verificar

- Partida in-game con la asignacion nueva (offline).
- Censo GetObjectsAtPosition en Chernarus distinto de las partidas 5/6.
