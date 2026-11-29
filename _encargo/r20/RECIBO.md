# RECIBO r20 — Grok (cierre ronda 5 Sol/GPT)

No me declaro PASS. Trabajo en `C:/tmp/dsbx-sp-s-mapa-int`, sin commits.

## Tabla hallazgo → cambio → test

| Hallazgo | Cambio | Test / evidencia |
|---|---|---|
| 1 BLOQ procedencia + sello certificadora | `gen_fixture_r18.py` registra por celda `run`+`sample_i`+`sha256` en ventanas vigentes C2 `[3960,545]` y V3 `[3533,1272]`; 256 del `run_20261129T012637Z` y **16** alturas iguales en r7 por parche. `_materialize_fixture` no pisa HEAD/sello/hello. `_FROZEN_MUTABLE_PATHS` vacío. | `test_r20_01`, `test_r20_05`; mutante **M20a** MUERE. `procedencia_r18.json` `fuente_ventana_vigente.n_celdas_tambien_en_r7_mismo_y` = 16/16. |
| 2 BLOQ sello | `resolve_git_head` (`f03_common.py`) con `git rev-parse --verify <ref>^{commit}` antes de filtrar. Rechazo por SHA completo `279597c4be224e7cea21113cdfc9c9920251b218` y sello `f67e9a732c2d8367`. Ancla: sello en la fixture congelada **o** sonda E9 (`y<=1,0`) en ese commit. | `test_r18_05`, `test_r20_02` (`279597`), `test_r20_03` (SHA completo), `test_r20_04` (mayúsculas). **M20b** MUERE. |
| 3 ALTO MAP-01 | **No alineé** el rango a min/max de las 2560 lecturas. Sigue el rango congelado r7 `[-11,174961; 6,0]`. Con `sea_b=(y<=1,0)` el min de tierra observado siempre es `>1,0`; el `y_min` congelado es negativo. | `test_r20_map01_frozen_range_pending_brief_decision`. Brief `DayZSandbox_dev/plans/2026-11-14-m1-f0.3-s-mapa-brief.md:78`. |
| 4 ALTO banda lado mar | **No toqué** el veredicto. Recert declara `lado_mar` informativo. | C2 mar central 0,959957 en `(0,80;1,00]` (1 muestra); V3 0,839891. `banda_simetrica_literal_cumple: false`. Veredicto recert sigue `PASA`. |
| 5 MEDIO guardas | Las 29 guardas asertan `unaccredited_fixture` + exit 2 **antes** de `skipTest`; el cuerpo histórico corre si no hay corte. | Suite: **111** métodos, **OK**, **skipped=36**. |
| 6 MEDIO mutantes/P2 | `test_r19_04` en marea publica `sea_level_m=0,64` al clasificar a 0,64. `mutar_r18.py` corre M18f/g **por variante**. | M18f/g/h y M20a/b MUEREN; log `smapa_r20_mutar.txt`. |
| 7 MEDIO lista blanca / recert / cotejo | Luma/hash de C1/C3/V1/V2 solo si coinciden con `quantize_luma` esperado. Recert: `sha256_ok` falso o `y_conflictos` → `INCONCLUSO`. Cotejo exige **54** comparables. | `test_fx8_01`; cotejo `ok: true`, `contraste_n_bool_comparables: 54`. |
| 8 MEDIO sesiones 14/16/15 y 47 249 | **No toqué** el recuento. | Recert `discrepancia_sesiones`: brief 15/47249; r7 citadas 13; +1 nueva = 14; disco 16. |
| 9 BAJO D1 float32 | Detector (eval + fake) promociona `y_land` a float32 antes de restar 1,0. Umbral **0,20** igual. | `test_d_d1_float32_edge`: 1,2 float64 y float32 localizan. |

## sha256 de lo tocado

La fixture **cambió de hash** (regenerada).

| sha256 | path |
|---|---|
| e20763c43e06c7413fc427706136939b7697ca3a6a2bf9d8624c6e5be21bd298 | `DayZSandbox_dev/qa/s_mapa_eval.py` |
| 989a4dee5d72baaa944e315bb06e4ab2a91a00801450c9da2603f706c57d6fab | `DayZSandbox_dev/qa/s_mapa_run.py` |
| 09ea3bd357528bf7a92fa821c6a61f92061f19636f1fbb2bb063c5f8093de65e | `DayZSandbox_dev/qa/f03_common.py` |
| f692254876a22755827306da8101214e0e2c6967c0bcbf4893077e255443d04d | `DayZSandbox_dev/qa/fake_ext_map.py` |
| **26d04526066bdfa58ce9e207dbd41a136d529c6d84e0a179d51ae3c68a245c84** | `DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json` (cambió) |
| 8acd35360c5e10764ac299a38f3696e860f229a9c74e85dc6e6eb8e482dc9dd3 | `DayZSandbox_dev/qa/tests/test_s_mapa_offline.py` |
| 4971005f1ddb2928efd0d40eb87426cd3dc03ee78c86d12cfc133db609ed884d | `DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py` |
| 9d70d6fe2f7afd9b5d74911fec2e14fdf9e76f10c7a89e55abf12aecec385c4f | `_encargo/r18/gen_fixture_r18.py` |
| 19bf1081a67be33e22160eb5b4913a7007e0e00bbaa0e7ff137f57bb935dd2d4 | `_encargo/r18/procedencia_r18.json` |
| fa94c5881691b963db4657866e5c3f4e09ad9e6f63b3685618718d7029538641 | `_encargo/r18/recert_C2V3_r18.py` |
| d5f6f8c8b25d3066dc2f6dfa534dbbdd579d3edc006779d9b158cc8398979f35 | `_encargo/r18/recert_C2V3_r18.json` |
| 6c188ad6a44e282e8f772eeef8c9dd43feb2c8d5714f1aae6765332f7302d399 | `_encargo/r18/cotejo_recert_vs_verif.py` |
| 684eed875835bfd089b56b74dbc8c48024663dec6c44be420194f0529f4927ae | `_encargo/r18/cotejo_recert_vs_verif_salida.json` |
| a36117b62cf49bd59687fc3eddb5b4a2d8fea46fe137fe56289179469f253508 | `_encargo/r18/mutar_r18.py` |
| ffd4ae7d79e09423a02e21084a10e7aa8b9602041e0ccb3534357fc190e2aeb6 | `_encargo/r14/verif/verif_recert.py` **sin tocar** (4297059 / blob) |

No toqué `_encargo/r18/verif_opus/`.

## Comandos y salidas reales

```
python -B _encargo/r18/gen_fixture_r18.py
# escrito .../s_mapa_puntos.json
# cert_sha=57c149e6faf3b5539af35f66ebf02f99501fefe43d618cd201198ab0bd9d9ea4
# procedencia ... n_sesiones=14

python -B _encargo/r18/recert_C2V3_r18.py
# veredicto PASA
# C2 256 k* 8 tierra 1.339996337890625 d1 0.339996337890625 PASA
# V3 256 k* 8 tierra 1.3798913955688477 d1 0.37989139556884766 PASA

python -B _encargo/r18/cotejo_recert_vs_verif.py
# {"ok": true, "n_err": 0, "contraste_all_true": true}

python -B -m unittest qa.tests.test_s_mapa_offline -v
# Ran 111 tests in 382.283s
# OK (skipped=36)
# log: _encargo/r20/smapa_r20_offline.txt

python -B -m unittest qa.tests.test_s_mapa_impl_r3 -v
# Ran 6 tests in 3.501s
# OK
# log: _encargo/r20/smapa_r20_impl.txt

python -B _encargo/r18/mutar_r18.py
# RESULTADO: TODOS_MUEREN
# M18f/g: variante test_a / test_b / test_c cada una rc=1
# M20a MUERE test_r20_01; M20b MUERE test_r20_02
# log: _encargo/r20/smapa_r20_mutar.txt
```

## DECISIONES PARA EL AUDITOR

1. **MAP-01 / brief :78.** Receta literal (min/max de tierra de las 2560 lecturas de la parte) vs rango congelado r7. Con mar 1,0 el mínimo de tierra de la parte siempre supera 1,0; el congelado incluye `y_min=-11,174961`. Dejé el congelado y un test con nombre de decisión pendiente.
2. **Lado mar (hallazgo 4).** Una muestra de mar por línea central en `(0,80;1,00]` (C2 0,96; V3 0,84). La banda simétrica literal a 1,0 m (mar ≤ 0,80) no se cumple. Recert lo declara en `lado_mar` sin cambiar `PASA`.
3. **Sesiones (hallazgo 8).** Brief adenda 15 sesiones / 47 249 puntos. Citadas 14 (13 r7 + 1 del 29-nov). En disco 16. Ningún subconjunto que yo haya recontado aquí suma 47 249 (no reabrí el inventario de r19).

## Forma del ancla de sello (hallazgo 2)

Tras `rev-parse` al SHA completo: rechazo si el commit es `279597c4be…` o el sello calculado es `f67e9a732c2d8367`. Si no, el sello tiene que estar en `certifying_probe_stamp` de la fixture congelada **o** el `DSBX_QA_X_Map.c` de ese commit cumple E9 (`DSBX_QA_SEA_CLASS_M=1.0`, `y <= DSBX_QA_SEA_CLASS_M`, sin `SurfaceIsSea`). El HEAD de la **parte** no basta para autoacreditar una sonda vieja.

## LO QUE NO PUDE VERIFICAR

- In-game, PBO, Enforce compilado, DayZDiag.
- Idempotencia byte a byte de `gen_fixture_r18.py` en una segunda corrida (una sola regeneración).
- Que `verif_opus` siga coincidiendo con Neon tras el recert nuevo (no lo ejecuté; no toqué esos ficheros).
- Recuento exhaustivo de puntos en disco (47 249); dejé el campo del recert.
- Que el skip=36 sean exactamente las 29 guardas más otros subtests; el log de unittest solo da el total.
