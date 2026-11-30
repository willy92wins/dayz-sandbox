# RECIBO r19 — Grok (cierre r18)

HEAD de partida: `d0df157` + trabajo r18 sin commit. Esta ronda no hace commit. No me declaro PASS.

No toqué `_encargo/r18/verif_opus/`. `verif_recert.py` intacto.

## DECISIONES PARA EL AUDITOR

(Consolidadas de r18, sin perder ninguna, más r19.)

### Sesiones 14/15 y 47 249
- Brief adenda: 15 sesiones, 47 249 puntos.
- `_encargo/r7/ref/procedencia.json`: **13** runs citados, `done` sumado **44 135**.
- Más `run_20261129T012637Z` (512 done) = **14** citadas. Suma done = **44 647**.
- En disco (`C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_*/datos/samples.json`): **16** runs. Extra no citados: `run_20261123T152404Z` (3352 done, sha `bc29d81b…`), `run_20261123T221609Z` (30 done, sha `b0141f28…`). Suma 16 = **48 029**.
- Combinaciones de las 16 `n_done` (subconjuntos, 2^16): **ninguna suma 47 249**. Más cercana: 47 189 (dist 60) con 13 runs (r7 sin `195836Z`/`204606Z` + los dos extra, sin la del 29-nov). 13 r7 + extra 3352 = 47 487. 14 citadas = 44 647. **La cifra 47 249 no se reproduce con los `done` de las 16 sesiones en disco.**

Tabla 14 citadas (run, n_done scan=meta, sha samples.json):

| run | n_done | sha256 |
|---|---|---|
| run_20261122T133622Z | 3612 | 6f3bf69e9da1e587346529dea5cb0b14c34cfc578ed85fef7546151d01952953 |
| run_20261122T142423Z | 7351 | 6c4f74997a6a32c395bc79687946c625bf4c2459f7467670e9a6d07f478b0390 |
| run_20261122T151203Z | 3582 | 4cb3257e0bc7f96b41924796284f0c72b10101a7db58c86b722733909defb11e |
| run_20261122T195836Z | 328 | 677bd1f6aaebc6e7c60b7dcf2b5d57d2a13501942338deabc01e47a5e8ff27db |
| run_20261122T204606Z | 0 | 1aa81538da555a9710584806d7fbb1f9eed10926071e183b86d0fab6c9107289 |
| run_20261122T204844Z | 30 | 7263cb1905f7ae6088be285ad361e0355faefda0ca9268136bc1ab32fbb67606 |
| run_20261122T205758Z | 30 | d7b4664a8d5dc9de8bbcde6ac23955e0d70584111def9a58b9abf43cad8b9373 |
| run_20261122T211226Z | 5494 | 4a6e0462fa08d0cb33ba610d04089a0892a5ef8bc06a66b61b40685c8d804b25 |
| run_20261122T213158Z | 5494 | 623a8b5128ad465ab9cebee9a80200aff84838644c536bafce719d78659dc444 |
| run_20261122T215925Z | 5773 | 8ed6162e0de25b096ad722199620f187e93b49e4bf1b690e3e166336529d904e |
| run_20261123T134845Z | 5131 | 6a212d476a9e4bf83653c9255f2fa0a4da4727b9ab07e82f6e2ae5f126b469fe |
| run_20261123T140807Z | 4720 | 31fefb5bf55d42e80a7d6ff31449577bae06b392c16b63fb39ef40414d659905 |
| run_20261123T142622Z | 2590 | 222b65d0732dde2374dfadfbf366f759a2edf330b802142107e8718d1d33fd6b |
| run_20261129T012637Z | 512 | ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9 |

### Lado mar de la banda (r18 hallazgo 3; evaluador/recert no tocados por esto)
REGLA_COSTAS_r7 §4.3: 16 muestras de la linea central fuera de (−0,20; 0,20) m. Con mar 1,0 eso seria tierra ≥ 1,20 y mar ≤ 0,80. Los datos **no** cumplen mar ≤ 0,80.

Linea central C2 (col 8): k8 y=0,959957… mar en (0,80; 1,0]. Tierra min linea C2 1,34. V3 k8 y=0,839891… Tierra min V3 1,38.

**Decision:** o la adenda sustituye la banda simetrica por «tierra ≥ 1,20 + mar fijo 1,0», o C2/V3 no certifican §4.3 literal.

### MAP-01 / captura derivada / stamp / historicos (r18)
- Rango vivo no se usa. Fixture = r7 `rango_global`. `test_r17_01` parchea dict; `test_r17_02` `run_part`.
- `capture_kind: derived_from_ground_query` dentro de `certifying_capture`. `accredited_ingame: false`, `accredited_offline: true`.
- Hello/stamp de samples r7 (`dsbx-qa1+f041c0eddb6930af`, clasificaba `SurfaceIsSea || marea`). `certifying_git_head: null`.
- Stamp de parte `git_head` 279597c → INCONCLUSO `old_probe_unverified` (`test_r18_05`).
- Historicos: `test_r17_06_e64c0d1_wrapper_still_unaccredited`. En r19 discover: **36 skipped**, todos con motivo `historico unaccredited_fixture (mar 0,0 vs 1,0)`. No hay 7 skips de otro motivo en esta pasada (r18 contó 29 llamadas `skipTest` en fuente; hay 36 tests que saltan con el mismo texto).

### Contraste verif vs recert (r19)
`verif_recert.py` = blob `4297059:_encargo/r14/verif/verif_recert.py`, sha256 `ffd4ae7d79e09423a02e21084a10e7aa8b9602041e0ccb3534357fc190e2aeb6` (live == `git show` byte a byte).

Clasificación de las 3/4 diferencias r18:

| campo | clase | cifras |
|---|---|---|
| `veredicto` recert rasgo vs verif propio | (a) vocabulario | recert r18 emitía `OK`; verif `PASA`. Arreglado: recert r18 emite `PASA`. Lado a lado ahora PASA/PASA. |
| `contraste.rasgos.*.veredicto` | (b) semántica | contraste compara contra `_encargo/r14/recert_C2V3.json` (`INCONCLUSO`, 16/256), no contra r18. verif propio: PASA. |
| `n_muestras_parche` / `n_faltan` | (b) | r14 productor: 16 / 240. verif propio y recert r18: **256 / 0**. r14 no carga `run_20261129T012637Z` (512). |
| `recogida_exacta_y_en_orden` | (b) | contraste usa `_encargo/r14/recogida_C2V3.json` (`n_faltan=240`). verif cuenta faltantes sobre las 16 sesiones en disco (0 faltan). |

Campos excluidos del `contraste_all_true` (explícitos en `cotejo_recert_vs_verif.py` `CONTRASTE_EXCLUIDOS`): los cuatro de (b). Comparables: 54 bools, todos true. Igualdad exacta r18 vs números propios del verif: ok.

## Tabla hallazgo → cambio → test

| # | Cambio | Test |
|---|---|---|
| 1a | recert r18 `veredicto` de rasgo/global `PASA` (antes `OK`) | cotejo ok; regenerado `recert_C2V3_r18.py` |
| 1b | cotejo: lista `CONTRASTE_EXCLUIDOS` + all() solo comparables | `python _encargo/r18/cotejo_recert_vs_verif.py` ok true |
| 1c | verif_recert no tocado | sha = blob 4297059 |
| 2 M18b | `test_r19_01_marea_min_inclusive` (marea=0,5 PASA; `<` mata) | mutar M18b MUERE |
| 2 M18c | `test_r19_02_marea_bajo_min` (0,49 INCONCLUSO) | mutar M18c MUERE |
| 2 M18d | `test_r14_08` salto==cap + `test_r19_03_salto_igual_al_tope` | mutar M18d MUERE |
| 2 M18e | cadena de mutante = las dos `if` de luma en eval | mutar M18e MUERE `test_r17_01` |
| 2 M16d | `test_r14_06b_y080_marea064_clase_cambia_con_mar_fijo` | mutar M16d MUERE por ese nombre |
| 3 | `test_r19_04_fake_umbral_120_o_marea_nunca_pasa` (fake 1,20 o marea → nunca PASA; exige `invalid_sea_classification`) | M18f/g siguen muriendo por parser impl; M18h (quita proteccion) MUERE r19_04 |
| 4 | suites 105 offline + 6 impl | ver comandos |
| 5 | tabla sesiones / 47249 | este recibo |

## sha256 de ficheros tocados

```
ffd4ae7d79e09423a02e21084a10e7aa8b9602041e0ccb3534357fc190e2aeb6 _encargo/r14/verif/verif_recert.py
a0d23a00915d09aaabe5acf54406fc4f24dcea8bbb0a63ec7611448178208f73 _encargo/r18/cotejo_recert_vs_verif.py
7387d4ccb213038ee89b77bd088c2e0919b523f4b27f920dcec21a5bab845cb8 _encargo/r18/recert_C2V3_r18.py
9bdcb6265fcc7a20866fef853db0fad5931641e456a4fdfe6415ad9485edd628 _encargo/r18/recert_C2V3_r18.json
2eadd19832a7749a00540bea3779bee1846885d57ba7a4d0a9684fc23e25c8d5 _encargo/r18/mutar_r18.py
2f11ed98a349286024a709ed00190c99019cf32a554e38220972b1684189f4f5 _encargo/r18/gen_fixture_r18.py
aaf49ef897a920298f435934c08739c88c34f4a94f40988d766dddc605887612 DayZSandbox_dev/qa/tests/test_s_mapa_offline.py
26d04526066bdfa58ce9e207dbd41a136d529c6d84e0a179d51ae3c68a245c84 DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json
7735cec3cb2483da0c4456758233bc83fd4878cefe9a0264b4de7a7e3536a442 _encargo/r18/cotejo_recert_vs_verif_salida.json
4734031429c286481f00fe585fec9421bb2234ea8a360e06d8d0f930ef170e46 DayZSandbox_dev/qa/s_mapa_eval.py
```

`s_mapa_eval.py` no se editó esta ronda (sha igual que r18). Fixture sha 26d04526… tras dos `gen_fixture_r18.py` seguidos. Recert JSON sha 9bdcb626… tras dos `recert_C2V3_r18.py` seguidos.

## Comandos y salidas

```
python _encargo/r19/hash_blob.py
# live ffd4ae7d79e09423a02e21084a10e7aa8b9602041e0ccb3534357fc190e2aeb6
# blob4297059 ffd4ae7d79e09423a02e21084a10e7aa8b9602041e0ccb3534357fc190e2aeb6
# equal True

python _encargo/r18/recert_C2V3_r18.py
# veredicto PASA
# C2 256 k* 8 tierra 1.339996337890625 d1 0.339996337890625 PASA
# V3 256 k* 8 tierra 1.3798913955688477 d1 0.37989139556884766 PASA

python _encargo/r18/cotejo_recert_vs_verif.py
# {"ok": true, "n_err": 0, "contraste_all_true": true}

python _encargo/r19/idem_fixture.py
# sha_fx_pass1 = sha_fx_pass2 = 26d04526066bdfa58ce9e207dbd41a136d529c6d84e0a179d51ae3c68a245c84
# sha_rec_pass1 = sha_rec_pass2 = 9bdcb6265fcc7a20866fef853db0fad5931641e456a4fdfe6415ad9485edd628
# fx_idempotent True rec_idempotent True

python _encargo/r18/mutar_r18.py
# M16a-i, M17a-b, M18a-h MUEREN con test nombrado (M18e cadena aplicada n=1).
# M16d muere entre otros por test_r14_06b_y080_marea064_clase_cambia_con_mar_fijo.
# M18b test_r19_01; M18c test_r19_02; M18d test_r14_08 + test_r19_03.
# M18f/g parser impl; M18h (quita _sea_class_exact) test_r19_04.
# restaurado True
# RESULTADO: TODOS_MUEREN  (rc 0)

python _encargo/r19/run_suites.py
=== test_s_mapa_offline.py ===
Ran 105 tests in 468.314s
OK (skipped=36)
RAN 105 FAIL 0 ERR 0 SKIP 36
SKIP_REASONS {'historico unaccredited_fixture (mar 0,0 vs 1,0)': 36}
SKIP_HIST 36 SKIP_OTROS 0

=== test_s_mapa_impl*.py ===
Ran 6 tests in 3.952s
OK
RAN 6 FAIL 0 ERR 0 SKIP 0
SUITES_OK
```

105 = 100 de r18 + 5 tests nuevos (r14_06b, r19_01..04). Los 36 skip son el mismo motivo historico; ninguno sin justificar.

## LO QUE NO PUDE VERIFICAR

- Cotejo 256 vs `_encargo/r18/verif_opus/` (prohibido tocarlo; no lo re-ejecuté).
- Linter Enforce de la sonda.
- In-game S-mapa (prohibido).
- Origen de la cifra 47 249 del brief (no sale de ninguna combinación de `n_done` de las 16).
- D1 float32 en `evaluate` (sigue el borde en fake: `test_d_d1_float32_edge`).
- Que `test_r14_06` original mate M16d él solo (sigue sin; el que mata por nombre es `test_r14_06b`).
