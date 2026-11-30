# RECIBO r22 — Grok (decisiones del Auditor)

No me declaro PASS. Trabajo en `C:/tmp/dsbx-sp-s-mapa-int`, sin commits.

## Tabla decision → cambio → test

| Decision | Cambio | Test / evidencia |
|---|---|---|
| 1 LADO MAR (lectura a) | Procedencia anota `sea_side_band_decision`: adenda :501/:508/:515 sustituye ±0,20; tierra >= 1,20 en linea central. Muestras mar C2 0,9599573016166687 y V3 0,8398914337158203; margenes 0,0400426983833313 / 0,1601085662841797; `banda_simetrica_literal_cumple: false`. Mutante **M22a** (`sea_b` y<=0,80 en fake). Fake de malla: tierra fuera de parche a 80 m para que MAP-01 conserve `mean_abs_diff_flipped` >= 15 con el rango observado. | `test_r22_fake_umbral_080_c2_v3_siguen_mar`, `test_r22_sonda_umbral_080_nunca_pasa` (INCONCLUSO `invalid_sea_classification`); **M22a** MUERE. Recert `lado_mar`. |
| 2 MAP-01 | Una sola `relief_luma_range` en `s_mapa_eval.py`, importada por runner y evaluador: min/max de tierra (`sea_b==0`) de las 2560 muestras de la partida. Degenerado → INCONCLUSO `degenerate_relief_range`. `global_luma_range` r7 solo en captura certificadora / `patch_luma_256`. Mutantes **M22b** (runner r7, eval observado) y **M22c** (viceversa). | `test_r22_map01_observed_range_not_r7`, `test_r20_map01_frozen_range_pending_brief_decision`, `test_r22_relief_luma_range_degenerate`; **M22b**/**M22c** MUEREN. |
| 3 SESIONES | Etiquetas en procedencia: pool 15 ficheros / 47 517 done / 47 249 XZ distintos; citadas 14 / 44 647; recert C2/V3 = `run_20261123T140807Z` + `run_20261129T012637Z`. Recert cita «XZ distintos», no «47 249 puntos». | Recert regenerado; cotejo ok. |
| 4 r21 confirmada | Sin reabrir el ancla. Test negativo **eebb2d6** (mismo resultado que 2ea0556: `old_probe_unverified`). Handles de 2ea0556 leido linea a linea (abajo). Fixture cert_sha idempotente `d503b921…`. | `test_r22_e9_eebb2d6_probe_blob_not_execution`, `test_r21_01`; **M21a**/**M21b** siguen muriendo. |
| 5 Regenerar / suites | Scripts + cotejo + mutar + offline + impl. | Logs `_encargo/r22/smapa_r22_*.txt`. |

## Handles en `2ea0556` (git show, linea a linea)

`git show 2ea0556:DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c`:

```
class DSBX_QA_X_Map : DSBX_QA_Ext
{
	override bool Handles(string verb, string role)
	{
		return false;
	}
}
```

`Handles` devuelve `false`. No es sonda de ejecucion E9.

## sha256 de lo tocado

| sha256 | path |
|---|---|
| 3d053f631ed77bb145f32f90b3e197028a92c0cf03b5c0b491a5c450f1579f0b | `DayZSandbox_dev/qa/s_mapa_eval.py` |
| f4c548e478c5c1516a4082d52db4abd435dc93c8f74be26f70bcf6cb564bc5a3 | `DayZSandbox_dev/qa/s_mapa_run.py` |
| 09ea3bd357528bf7a92fa821c6a61f92061f19636f1fbb2bb063c5f8093de65e | `DayZSandbox_dev/qa/f03_common.py` (sin cambio) |
| 512a778852626ce648fd9d3f7067b6337d210576bb87e9cab835779f133eac82 | `DayZSandbox_dev/qa/fake_ext_map.py` |
| 2a802203614a5727b668b556caf787a34f6259c1a4aeece7d091dc858cd190e8 | `DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json` (mismo hash r21) |
| 8d6a507420f771aedb8ce85bd5e86cf2ee64fa1f97f25de54615373613dd64d2 | `DayZSandbox_dev/qa/tests/test_s_mapa_offline.py` |
| 4971005f1ddb2928efd0d40eb87426cd3dc03ee78c86d12cfc133db609ed884d | `DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py` (sin cambio) |
| 9e2371ffeca5771536045297d4e80cce7467b9838fe484bb161c821d3d9d79e9 | `_encargo/r18/gen_fixture_r18.py` |
| f8d5c5091de651ea546a693406a210bb19e162654737e0f326e1dffe3a944607 | `_encargo/r18/procedencia_r18.json` |
| c5b944c9a33bbb44b3aa97ca703f085932dae030c46d270481ac73c80888368b | `_encargo/r18/recert_C2V3_r18.py` |
| 8d67f32c5cad36199d947f6402dd8201cb29b3c3c1c9deb0c061b39f4b0e40a8 | `_encargo/r18/recert_C2V3_r18.json` |
| 85727af012c0d4e3b9856a06ac4280aae5b46f394d0947fad71c6bec2ebdc24e | `_encargo/r18/cotejo_recert_vs_verif.py` (sin cambio) |
| 1b6270ad72e96246c5dd718654d8de36c34b87b14808e2c0f4a5e236911903b8 | `_encargo/r18/cotejo_recert_vs_verif_salida.json` |
| ad054b885411c916944f48176e90403f494f0fb33b470d01b69d841e9c25e818 | `_encargo/r18/mutar_r18.py` |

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

python -B _encargo/r18/cotejo_recert_vs_verif.py
# {"ok": true, "n_err": 0, "contraste_all_true": true}

python -B _encargo/r17/cotejo_samples256.py
# {"ok": true, ... "parches": {"C2": true, "V3": true}}

python -B -m unittest qa.tests.test_s_mapa_offline -v
# cwd DayZSandbox_dev
# Ran 121 tests in 459.384s
# OK (skipped=36)
# log: _encargo/r22/smapa_r22_offline.txt

python -B -m unittest qa.tests.test_s_mapa_impl_r3 -v
# Ran 6 tests in 3.490s
# OK
# log: _encargo/r22/smapa_r22_impl.txt

python -B _encargo/r18/mutar_r18.py
# RESULTADO: TODOS_MUEREN
# M21a MUERE; M21b MUERE; M22a MUERE; M22b MUERE; M22c MUERE (n=2)
# log: _encargo/r22/smapa_r22_mutar.txt
```

## LO QUE NO PUDE VERIFICAR

- In-game, PBO, Enforce compilado, DayZDiag.
- Recuento 47 517 / 47 249 / 44 647 en disco (etiquetas del Auditor, no recontadas).
- Que skip=36 sean exactamente las 29 guardas mas otros subtests.
- Idempotencia byte a byte de `gen_fixture_r18.py` (segunda corrida: mismo `cert_sha`; no comparé el JSON entero).
- `verif_opus` / Neon tras el recert (no lo ejecuté; no toqué esos ficheros).
- El blob `DSBX_QA_Probe.c` de `eebb2d6` linea a linea (el test usa sello/E9/`evaluate`; no reabri el fichero C).
- Que una partida real Chernarus (no el fake) conserve `mean_abs_diff_flipped >= 15` con el rango observado.
