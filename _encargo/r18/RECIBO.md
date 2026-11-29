# RECIBO r18 — Grok (cierre Opus ronda 4 + Auditor 3a/3b)

HEAD de partida: `d0df157`. Esta ronda no hace commit. No me declaro PASS.

Vigente: `_encargo/r18/gen_fixture_r18.py` y `_encargo/r18/recert_C2V3_r18.py`. No pisan r15.

## DECISIONES PARA EL AUDITOR

### Sesiones 14/15
- Brief adenda: 15 sesiones, 47 249 puntos.
- `_encargo/r7/ref/procedencia.json`: **13** runs citados, `done` sumado **44 135**.
- Más `run_20261129T012637Z` (512 done) = **14** citadas. `n_done` al cargar las 14 = 44 135+512 = **44 647** (incluye 512 ajenos a r7).
- En disco (`C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_*/datos/samples.json`): **16** runs. Extra no citados: `run_20261123T152404Z`, `run_20261123T221609Z`.
- Si el brief cuenta esos dos extra + 13 sin la del 29-nov, salen 15. No maquillo: **citadas 14; archivo 16**.

### Lado mar de la banda (hallazgo 3; evaluador/recert no tocados por esto)
REGLA_COSTAS_r7 §4.3: 16 muestras de la linea central fuera de (−0,20; 0,20) m. Con mar 1,0 eso seria tierra ≥ 1,20 y mar ≤ 0,80. Los datos **no** cumplen mar ≤ 0,80.

Linea central C2 (col 8, ns, k 0..15), y:

| k | y | clase (y≤1,0) |
|---|-----|------|
| 0-6 | 3,46 … 1,78 | tierra |
| 7 | 1,339996337890625 | tierra |
| 8 | **0,9599573016166687** | mar en (0,80; 1,0] |
| 9 | 0,5799572467803955 | mar |
| 10-15 | 0,28 … ~−1,3 | mar |

Linea central V3 (fila 8, ew):

| k | y | clase |
|---|-----|------|
| 0-6 | 3,26 … 1,60 | tierra |
| 7 | 1,3798913955688477 | tierra |
| 8 | **0,8398914337158203** | mar en (0,80; 1,0] |
| 9-15 | 0,30 … ~−3,04 | mar |

No hay 0,94 en la linea central de V3 (Opus: 0,94 y 0,84). En esta geometria solo 0,84. Tierra min linea: C2 1,34; V3 1,38 (≥ 1,20).

**Decision:** o la adenda sustituye la banda simetrica por «tierra ≥ 1,20 + mar fijo 1,0», o C2/V3 no certifican §4.3 literal. Yo no he cambiado el evaluador ni el recert por esto.

### MAP-01
Rango vivo (min/max de tierra de la parte) no se usa. Rango de la fixture = r7 `seleccion_final.rango_global`: `y_min_m=-11.17496109008789`, `y_max_m=6.0`. El constructor de tests ya no es el unico gate: `test_r17_01` parchea el dict y llama `evaluate`; `test_r17_02` llama `run_part`. El segundo chequeo de luma en `evaluate` (tras `_verify_certifying_capture`) se quito: era duplicado.

### Captura derivada / stamp (3a, 3b)
- `capture_kind: "derived_from_ground_query"` **dentro** de `certifying_capture` (cubre el sha).
- `accredited_ingame: false`, `accredited_offline: true`, `derived_from` con run, sha ebfd0d1c…, hello, started/done utc, expected_probe_ver.
- Sin eso: `unaccredited_fixture` (`test_r18_01`..`04`).
- Hello/stamp de `samples.json` meta (sonda r7 `dsbx-qa1+f041c0eddb6930af`, clasificaba `SurfaceIsSea || marea`). `certifying_git_head: null`. Ops de fixture marcados `synthetic: true`.
- Stamp de parte: `git_head` que empieza por `279597c` → INCONCLUSO `old_probe_unverified` (`test_r18_05`).

### Historicos
`test_r17_06_e64c0d1_wrapper_still_unaccredited` (antes el nombre mentia). 29 guardas `if not _hist_rejected_new_sea_level` → `subTest` + `skipTest`. En discover offline: **36 skipped** (29 hist + otros ss del archivo).

## Tabla por hallazgo

| # | Cambio | Test |
|---|---|---|
| 1 | `verif_recert.py` bytes de `4297059`. Cotejo nuevo `_encargo/r18/cotejo_recert_vs_verif.py` | verif `--comparar` rc 0; contraste **no** todo true (PASA≠OK, n_muestras, recogida). No adapte el verificador. |
| 2 | `cotejo_samples256.py`: sha sin el campo; luma desde r7 `rango_global`. `cotejo_independiente_C2V3.py`: `all()` de booleanos de `contraste` | `test_r17_04`; cotejo independiente sale 1 porque contraste tiene falsos |
| 3 | Documentado arriba; sin cambio de eval/recert | (recibo) |
| 4 | `gen_fixture_r18.py` / `recert_C2V3_r18.py`; eval via derivada | `test_r17_03`, `test_r18_01`–`04` |
| 5 | `REJECTED_PART_HEAD_PREFIXES` | `test_r18_05` |
| 6 | Lista blanca: `prominence_m` == viejo−1,0 float32; `nv` de `patch_row_ops` solo `sea_level_m` | `test_fx8_01_fixture_medida` |
| 7 | rename r17_06; skipTest hist | `test_r17_06_e64c0d1_wrapper_still_unaccredited` |
| 8 | evaluate parcheando dict; `run_part` luma early | `test_r17_01`, `test_r17_02` |
| 9 | `mutar_r18.py` registra el test que mata; SyntaxError no cuenta. M16d **no** lo mata `test_r14_06` (y=0,80, marea=0,64, sea_b=0 sigue exacto si se clasifica con la marea). Lo matan `test_r9_02_d_controles`, `test_r14_07`, `test_r15_01`. M18b/c/d **sobreviven** con los tests actuales. M18f/g (umbral 1,20 / marea en sonda) mueren por parser impl. | mutar_r18 |
| 10 | Alias `float b; b=seaLevel` y `float b=seaLevel*1.0`. D1 fake+parser. Recert Uso r18; `load_procedencia` borrado | `test_r15_02`, `test_d_d1_float32_edge` |

## sha256 de ficheros tocados

```
ffd4ae7d79e09423a02e21084a10e7aa8b9602041e0ccb3534357fc190e2aeb6 _encargo/r14/verif/verif_recert.py
3e5b3e8feffbde2e9c3c2a8d1b3701759eab54124a31b9ec1ce8a5e728532077 _encargo/r18/cotejo_recert_vs_verif.py
2f11ed98a349286024a709ed00190c99019cf32a554e38220972b1684189f4f5 _encargo/r18/gen_fixture_r18.py
f824579ebc0a66c9286b703516628a790b0cc9c20ee018a715ab5db73a09b1e9 _encargo/r18/recert_C2V3_r18.py
a546e4926fdbf96aa1c675d874e417aa7fb8923f51fa55fe778ca18b46311508 _encargo/r18/mutar_r18.py
4032b0d615573f8b879046813f7a6b09ea940c6610f8bebf736f40eeebb0fe7f _encargo/r17/cotejo_samples256.py
4b9c48d0bcfa8b27b455aa5979305ba2d45a83875aa5f38a3771cd7bb62a7780 _encargo/r17/opus/cotejo_independiente_C2V3.py
4734031429c286481f00fe585fec9421bb2234ea8a360e06d8d0f930ef170e46 DayZSandbox_dev/qa/s_mapa_eval.py
ef39a977652cffa47f8598e088294aa5b297f826501df2f66e17c967d44c3d4a DayZSandbox_dev/qa/s_mapa_run.py
7da6e1695007c831e9025006353ed99c96cd765dd989c41063856ccbb3b6ce60 DayZSandbox_dev/qa/tests/test_s_mapa_offline.py
26d04526066bdfa58ce9e207dbd41a136d529c6d84e0a179d51ae3c68a245c84 DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json
c4407b5acc8f4c64d5e0f3a8cab4aa715dda1df21a9766f66caee4f08374fdbb _encargo/r18/procedencia_r18.json
98c909d024b267230489bf5bca9b697c1cf851de4d85b59a291bbd64cfcbef08 _encargo/r18/recert_C2V3_r18.json
b31e1bc6cc51302890b04bebdd02aecd82dec0410bfdaac286e869a8c763e7ad _encargo/r14/verif/recert_verif_r15_salida.json
46f4b0e510d871a866d1d4484cbc45a66d484b939d633b69fffbfc7ee372ca20 _encargo/r17/cotejo_samples256_salida.json
```

`verif_recert.py` restaurado de `4297059` (no el relajado de r17).

## Comandos y salidas

```
python _encargo/r18/gen_fixture_r18.py
# escrito .../s_mapa_puntos.json cert_sha=57c149e6faf3b5539af35f66ebf02f99501fefe43d618cd201198ab0bd9d9ea4
# n_sesiones=14

python _encargo/r18/recert_C2V3_r18.py
# veredicto OK
# C2 256 k* 8 tierra 1.339996337890625 d1 0.339996337890625 OK
# V3 256 k* 8 tierra 1.3798913955688477 d1 0.37989139556884766 OK

python _encargo/r14/verif/verif_recert.py --comparar
# rc 0. contraste.rasgos.C2/V3: n_muestras_parche false, n_faltan false,
# veredicto false (PASA vs OK), recogida_exacta_y_en_orden false.
# sesiones_adicionales: 152404Z, 221609Z, 012637Z.
# JSON entero: _encargo/r14/verif/recert_verif_r15_salida.json (29628 bytes)
# y copia _encargo/r18/recert_verif_r15_salida.json

python _encargo/r17/cotejo_samples256.py
# {"ok": true, "salida_sha256": "5264992d94a44373cb17b3950479947bd2de991f819e237135ea33817e2c4661", ...}

python _encargo/r17/opus/cotejo_independiente_C2V3.py
# contraste no todo true: rasgos.C2/V3 n_muestras, n_faltan, veredicto, recogida

python _encargo/r18/cotejo_recert_vs_verif.py
# {"ok": false, "n_err": 3, "contraste_all_true": false}

python -m unittest discover -s qa/tests -t qa -p test_s_mapa_offline.py
# (cwd DayZSandbox_dev) segunda pasada: Ran 100, FAILED (failures=1 r17_04 sha fixture viejo)
# tras re-cotejo: test_r17_04 OK. No re-corri los 100 enteros.
# skipped=36 en esa pasada.

python -m unittest discover -s qa/tests -t qa -p test_s_mapa_impl*.py
# Ran 6 tests in 4.379s  OK

python _encargo/r18/mutar_r18.py
# M16a-i, M17a-b, M18a, M18f, M18g MUEREN con test nombrado.
# M16d muere sin test_r14_06 (ver tabla).
# M18b/c/d SOBREVIVEN. M18e cadena ausente (mutante luma).
# RESULTADO: ALGUNO_SOBREVIVE
```

No toque `_encargo/r18/verif_opus/`.

## LO QUE NO PUDE VERIFICAR

- Re-discover completo de los 100 offline tras el re-cotejo (solo `test_r17_04` re-corrido).
- Byte-a-byte `verif_recert.py` vs `git show 4297059:...` con checksum de ese blob (restauration por `git checkout 4297059 --`; sha arriba).
- Mutantes M18b/c/d y M18e: no mueren / cadena ausente.
- `test_r14_06` no mata M16d; no anadi un caso nuevo que lo mate por ese nombre.
- D1 float32 en `evaluate` (el test de borde sigue en el fake: `test_d_d1_float32_edge`).
- Linter Enforce de la sonda.
- In-game S-mapa (prohibido).
- Cotejo 256 vs verificador Opus `verif_samples256_opus.py` (RP lo ejecuta; no lo toque).
