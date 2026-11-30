# RECIBO r21 — Grok (cierre ronda 6 Sol/GPT)

No me declaro PASS. Trabajo en `C:/tmp/dsbx-sp-s-mapa-int`, sin commits.

## Tabla hallazgo → cambio → test

| Hallazgo | Cambio | Test / evidencia |
|---|---|---|
| 1 BLOQ sello captura vs ejecución | El sello `certifying_probe_stamp` (`f041c0eddb6930af`) queda en la captura certificadora (histórico). La sonda de **ejecución** no usa esa lista: exige E9 en el HEAD de la parte (`DSBX_QA_SEA_CLASS_M=1.0`, `y <= DSBX_QA_SEA_CLASS_M` con límites de token, sin SurfaceIsSea, `Handles` con los tres verbos map_*) **o** `accreditation.approved_execution_probe_stamps` (si existe), excluyendo `f041c0eddb6930af` y `f67e9a732c2d8367`. `2ea0556` → `INCONCLUSO / old_probe_unverified`. Atribución de fixture: hello/sello histórico, no «SurfaceIsSea \|\| marea». | `test_r21_01`, `test_r21_e9_token_bounds_reject_partial_plus`; **M21a** MUERE. |
| 2 ALTO recert/cotejo | Recert serializa siempre `veredicto` y `procedencia_fallos` (listas vacías si no hay fallos). Cotejo exige veredicto global `PASA`, campo `procedencia_fallos` presente y vacío, y ausencia de `motivo`. | `test_r21_02`, `test_r21_03`; **M21b** MUERE (ERROR al quitar el chequeo). |
| 3 ALTO banda lado mar | **No toqué.** Decisión del Auditor. | Recert `lado_mar` / `banda_simetrica_literal_cumple`. |
| 4 ALTO MAP-01 | **No toqué.** Rango congelado r7. | `test_r20_map01_frozen_range_pending_brief_decision`. |
| 6 MEDIO sesiones | **No toqué.** | Recert `discrepancia_sesiones`. |
| 7 BAJO 1e39 | `_finite_float32` en detector y lecturas grid/patch: altura finita fuera de float32 → `INCONCLUSO / height_outside_float32`, sin OverflowError. | `test_r21_07_y_1e39_inconclusive_no_raise`. |

## sha256 de lo tocado

| sha256 | path |
|---|---|
| f13ac6737f716345e0175a8ff513019f12fbfb9ff0427c7b6492e29a02dc23a9 | `DayZSandbox_dev/qa/s_mapa_eval.py` |
| 989a4dee5d72baaa944e315bb06e4ab2a91a00801450c9da2603f706c57d6fab | `DayZSandbox_dev/qa/s_mapa_run.py` (sin cambio de hash r20) |
| 09ea3bd357528bf7a92fa821c6a61f92061f19636f1fbb2bb063c5f8093de65e | `DayZSandbox_dev/qa/f03_common.py` (sin cambio) |
| f692254876a22755827306da8101214e0e2c6967c0bcbf4893077e255443d04d | `DayZSandbox_dev/qa/fake_ext_map.py` (sin cambio) |
| **2a802203614a5727b668b556caf787a34f6259c1a4aeece7d091dc858cd190e8** | `DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json` (cambió: atribución) |
| 5758ec0eab07b4b4d86dfcf6046f0369e5926322706afb44915dc122849beb60 | `DayZSandbox_dev/qa/tests/test_s_mapa_offline.py` |
| 4971005f1ddb2928efd0d40eb87426cd3dc03ee78c86d12cfc133db609ed884d | `DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py` (sin cambio) |
| 1ba00a6423e2b7960b97600d01ea34c346ef60c184b25597ff17bad4bf94eaa3 | `_encargo/r18/gen_fixture_r18.py` |
| db960c33812995defc3c8baff2838b29cda6757d3c6b624864d2e9ad2389984c | `_encargo/r18/procedencia_r18.json` |
| 635f947787c972ca2485cbd77e04a46e8c62740e31a6b1e3993ca56e03d35993 | `_encargo/r18/recert_C2V3_r18.py` |
| 2702b17b5ba60b37e64a02759fa82b3af72a7c93881f3b680ed7394d44d5cdc6 | `_encargo/r18/recert_C2V3_r18.json` |
| 85727af012c0d4e3b9856a06ac4280aae5b46f394d0947fad71c6bec2ebdc24e | `_encargo/r18/cotejo_recert_vs_verif.py` |
| 49be98e03bbaeeed12a378cb358dbfb034f26f09ef0b5f2456e521b24832be16 | `_encargo/r18/cotejo_recert_vs_verif_salida.json` |
| 3ad0a2833630252196c0cc844b7beabd1c8b34437c861bf8ba7b454d5c890135 | `_encargo/r18/mutar_r18.py` |
| ffd4ae7d79e09423a02e21084a10e7aa8b9602041e0ccb3534357fc190e2aeb6 | `_encargo/r14/verif/verif_recert.py` **sin tocar** |

No toqué `_encargo/r18/verif_opus/`. Regeneré `_encargo/r17/cotejo_samples256_salida.json` (el test fija el sha de la fixture).

## Comandos y salidas reales

```
python -B _encargo/r18/gen_fixture_r18.py
# escrito .../s_mapa_puntos.json
# cert_sha=d503b9215469350c5d109d587664208877c2deaa0fcf535c568150d32714ccbc
# procedencia ... n_sesiones=14
# segunda corrida: mismo cert_sha

python -B _encargo/r18/recert_C2V3_r18.py
# veredicto PASA
# C2 256 k* 8 tierra 1.339996337890625 d1 0.339996337890625 PASA
# V3 256 k* 8 tierra 1.3798913955688477 d1 0.37989139556884766 PASA

python -B _encargo/r18/cotejo_recert_vs_verif.py
# {"ok": true, "n_err": 0, "contraste_all_true": true}

python -B _encargo/r17/cotejo_samples256.py
# {"ok": true, ... "parches": {"C2": true, "V3": true}}

python -B -m unittest qa.tests.test_s_mapa_offline -v
# Ran 116 tests in 388.886s
# OK (skipped=36)
# log: _encargo/r21/smapa_r21_offline.txt

python -B -m unittest qa.tests.test_s_mapa_impl_r3 -v
# Ran 6 tests in 3.352s
# OK
# log: _encargo/r21/smapa_r21_impl.txt

python -B _encargo/r18/mutar_r18.py
# RESULTADO: TODOS_MUEREN
# M21a MUERE test_r21_01; M21b MUERE test_r21_03 (ERROR)
# log: _encargo/r21/smapa_r21_mutar.txt
```

## DECISIONES PARA EL AUDITOR

1. **Ancla de ejecución.** No metí `approved_execution_probe_stamps` en la fixture (el test fx8 trata claves nuevas de `accreditation` como cambio no medido). La lista, si alguien la añade, ignora `f041c0ed` y `f67e9a73`. Hoy el HEAD actual entra solo por E9.
2. **Hallazgos 3, 4 y 6.** Sin cambio (banda lado mar, MAP-01, sesiones).
3. **M21b** muere con `ERROR` (no `FAIL`) al vaciar el chequeo global: el test sigue viendo `ok: true` ausente/`veredicto_global` y el arnés cuenta ERROR como muerte.

## Forma del ancla de sello (ejecución)

Tras `rev-parse` al SHA completo: rechazo 279597c / sello `f67e9a732c2d8367`. El sello de **captura** no acredita la corrida. Ejecución: E9 en el `.c` de ese commit, o sello en `approved_execution_probe_stamps` (sin f041c0ed ni f67e9a73). `2ea0556` / `f041c0eddb6930af` queda fuera.

## LO QUE NO PUDE VERIFICAR

- In-game, PBO, Enforce compilado, DayZDiag.
- Que `Handles` en `2ea0556:DSBX_QA_X_Map.c:3` sea exactamente `false` (el E9 del evaluador ya da false; no reabrí el blob línea a línea en este recibo).
- `verif_opus` / Neon tras el recert nuevo (no lo ejecuté; no toqué esos ficheros).
- Recuento 47 249 en disco.
- Que skip=36 sean exactamente las 29 guardas más otros subtests.
- Idempotencia byte a byte de `gen_fixture_r18.py` (segunda corrida: mismo `cert_sha`; no comparé el JSON entero con checksum).
