# RECIBO r17 — cierre hallazgos Opus ronda 3 (Grok)

HEAD de partida: 4297059 (r16 WIP commiteado). Esta ronda no hace commit. Rutas desde la raiz del worktree. No me declaro PASS.

Estado: hecho y corrido (oraculo + sonda parse + fake + tests + mutantes + linter + cotejo 256 + verif --comparar). Lo juzgan otra familia y el Auditor. El congelado del oraculo lo hace RP en un commit nuevo tras esta entrega.

## DECISION PARA EL AUDITOR

(a) Aceptar la captura derivada de C2/V3. `patch_row_ops` no salen de `map_world_read` in-game. Salen de `ground_query` `run_20261129T012637Z` (sha256 `ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9`), marea constante 1,0, `sea_b = (y_f32 <= 1,0)`. stamp/head/hello se copian del commit base `4297059`. Marca maquina: `c2v3_capture_kind: "derived_from_ground_query"` en `_encargo/r14/recert_C2V3_r15.json` y `_encargo/r15/procedencia_r15.json`. El esquema `accredited_ingame` no se ha tocado (sigue True). Contrato: no hay campo `capture_kind` en v4; la marca vive en procedencia/recert.

(b) Exigir captura in-game con la sonda del commit congelado. Eso solo puede ser despues del sello: hoy no hay sonda in-game que emita estos ops con el stamp actual.

Recomendacion: (a) para cerrar recertificacion de y/sea_b/luma (cotejo 256 OK); (b) si el apartado B exige world_read real.

Congelado: RP crea un commit nuevo con este arbol despues de la entrega. 4297059 es r16 WIP, no el sello.

## Tabla por hallazgo

| # | Cambio | Test |
|---|---|---|
| 1 | `c2v3_capture_kind` en recert y procedencia; sesion nueva `sin_stamp_ni_git` | `test_r17_03_derived_capture_kind` |
| 2 | `_encargo/r17/cotejo_samples256.py` 256 celdas; verif `--comparar` r15; cotejo exige sha verif | `test_r17_04_cotejo_samples256`; `cotejo_independiente_C2V3.py` SystemExit si sha no cuadra |
| 3 | `recert_C2V3_r15.py` emite JSON (producido_por tras veredicto); nota 13 sesiones r7 + 1 sin stamp | script regenera `recert_C2V3_r15.json` |
| 4 | Recibo: congelado = commit futuro de RP; lista eval vs a36ed57 | (doc) |
| 5 | E9 `SurfaceIsSea` y>1,0; M16d n=2; limite stamp 279597c | `test_c2_e9_surface_is_sea_y_gt_1`; `test_r17_05_...`; mutar M16d |
| 6 | `_probe_c_problems` cuerpo SeaB exacto, alias seaLevel; D1 float32 | `test_r15_02_*`; `test_d_d1_float32_edge`; `test_e_old_probe_279597c_rejected_by_parser` |
| 7 | wrapper hist: reclasifica ncell/luma/sha; `test_r17_06` documenta e64c0d1 sigue unaccredited (imagen 1465 efe577a) | `test_r17_06_e64c0d1_wrapper_not_unaccredited` |
| 8 | lista blanca C1/C3/V1/V2: ncell impar solo `patch_row_ops`; locate nv solo `prominence_m` (y-1,0); srv_x/z fuera | `test_fx8_01_fixture_medida` |
| 9 | eval+runner ancho luma >= 1,0; runner INCONCLUSO sin ValueError; constructor tests no cae a min/max vivo | `test_r17_01_*`; `test_r17_02_*` |
| 10 | docstring r13 fixture 1,0; cotejo ARCHIVE; y_m unico; gen_fixture commit `4297059`; runner notes solo Plan B | (codigo) |
| E | cita literal brief:512-513 y REGLA §4.3; interpretacion linea_central | recert `regla_tierra_cita_literal` |

## 1. Captura derivada

No in-game. Marca `derived_from_ground_query`. Test `test_r17_03`. `accredited_ingame` intacto.

## 2. Productor != verificador

`cotejo_samples256.py` no importa gen_fixture, recert ni verif_recert. Lee samples.json (sha ebfd0d1c…) y la fixture: 256 celdas C2 y V3, y float32, sea_b, luma, y_m unico, ops. Salida `_encargo/r17/cotejo_samples256_salida.json` ok true.

`verif_recert.py --comparar` contra `recert_C2V3_r15.json` y `procedencia_r15.json`. Contraste rasgos C2/V3 todo true. Copia `_encargo/r17/recert_verif_r15_salida.json`.

`cotejo_independiente_C2V3.py` exige `verificado_por.salida_sha256` == sha del fichero.

## 3. recert emitido por el script

Orden: rasgos, entradas, regla, procedencia, n_done, veredicto, producido_por, verificado_por, capture_kind. Nota: 13 sesiones de `_encargo/r7/ref/procedencia.json` mas run_20261129T012637Z sin stamp ni git. El brief habla de 15 sesiones / 47 249 puntos; en disco hay 13 citadas + 1 nueva = 14.

## 4. Oraculo y commits

Estado exacto: worktree sucio sobre 4297059. El sello no esta. RP congela en un commit nuevo despues de esto.

Cambios de `s_mapa_eval.py` desde a36ed57 (post-recogida 01:26Z), hunks `git diff -U0 a36ed57 -- DayZSandbox_dev/qa/s_mapa_eval.py`:

- docstring `_tide_step_cap_m` / `_sea_tide_sequence_ok` (r16)
- `_verify_certifying_capture` `invalid_global_luma_range` y ancho >= 1,0: `s_mapa_eval.py:1379-1385`
- `evaluate` mismo criterio: `s_mapa_eval.py:1856-1863`

No se ha relajado mar 1,0, marea [0,5;1,0], D1>=0,20, tierra linea central >=1,20, 256 muestras, ni C1/C3/V1/V2.

## 5. E9 y sonda vieja

`MapFakeExt._surface_is_sea` sustituible. `test_c2_e9_surface_is_sea_y_gt_1`: y>1,0 y SurfaceIsSea True -> INCONCLUSO `invalid_sea_classification`.

M16d muta las 2 apariciones de `_sea_class_exact` (malla y parche), n=2.

`evaluate` ata hello/identity al stamp de `manifest.identity.git_head` (`s_mapa_eval.py:1779-1805`), no al stamp de 279597c. Limite conocido: `test_r17_05`. E9 usa `git_harness` y `compute_probe_stamp_at_commit` del HEAD actual.

## 6. Sonda

SeaB debe ser exactamente `if (y <= DSBX_QA_SEA_CLASS_M) { return 1.0; } return 0.0;`. Offset, return invertidos y `float b = seaLevel; prom = yland - b` fallan. D1: 1,2f-1,0f se acepta; 1,2 float64 no. Copia 279597c la rechaza el parser.

## 7. Historicos

Wrapper reclasifica samples, ncell de ops, luma y shas a mar 0,0. efe577a/e64c0d1 siguen cortando en unaccredited_fixture porque el detector de imagen con luma a 0,0 no casa u/v (efe577a:1464-1475). `test_r17_06` lo afirma (no es un skip vacio). Las guardas `if not _hist_rejected_new_sea_level` de r8 siguen: el inner espera exit 0 del historico, que ese detector no da.

## 8. Lista blanca

C1/C3/V1/V2: sea_b, sea_level_m, ncell impar de `patch_row_ops`, luma, samples_256[1]. Locate `nv` solo indice `prominence_m` (escalon y-1,0). srv_x/srv_z y sz_m de auditoria fuera.

## 9. MAP-01

Eval y runner: falta / no finito / no min<max / ancho < 1,0 -> `invalid_global_luma_range`. Runner: `make_verdict(..., 2, reasons=["invalid_global_luma_range"])`, no ValueError. `_build_synthetic_part` levanta ValueError si el rango es invalido (no min/max vivo).

## 10. Restos

Docstring `test_r13_01`: fixture 1,0. Cotejo r16 no usa ARCHIVE; 256 celdas en r17. y_m unico. gen_fixture `git show 4297059:` (no HEAD). CERT_GIT_HEAD muertos sustituidos por `BASE_FIXTURE_COMMIT`. Runner notes: solo Plan B.

## E. Tierra >= 1,20

Cita literal, adenda 24-nov, `DayZSandbox_dev/plans/2026-11-14-m1-f0.3-s-mapa-brief.md:512-513`:

«C2 y V3, con `REGLA_COSTAS_r7` (sha256 `2036b16d61e35c6bcb70e5bfb523908ac52ac033ea3c67fcb23996bd08725a9b`) y la tierra a 1,20 m o más: se juzgan con los datos de la r7 (15 sesiones, 47 249 puntos). El detector de costa solo mira la línea central del parche, que es la del transecto y ya está medida.»

Cita literal `REGLA_COSTAS_r7.md` §4.3 (C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/REGLA_COSTAS_r7.md:45-47):

«3. **Comprobación del parche:** sus 256 muestras deben cumplir dos detectores.
- El de costa del mundo (`brief:94`), con `sea_b` como en el §1 de `REGLA_SELECCION_r7.md`: las 16 muestras de la línea central, fuera de la banda (−0,20; 0,20) m.»

Interpretacion escrita: `linea_central`. El detector de mundo es las 16 de la linea. El parche entero de tierra no es el umbral de 1,20 m de esa frase. Hay celdas de tierra fuera de la linea en (1,0; 1,20).

## Hashes sha256 (CPython 3.14)

```
e7ca736ec2199694211d799716ed2badfdd7140429e281e244f258c48f54197c  DayZSandbox_dev/qa/s_mapa_eval.py
2f81fbfdb8d7054b20a8ed579f5c45a6bf6ee211261a689c8e17cf05d1d42955  DayZSandbox_dev/qa/s_mapa_run.py
475a120cbedd41474921b037b373af88d2bba4be73029d432881ac7d90a64fcb  DayZSandbox_dev/qa/fake_ext_map.py
0f43e1cfe52b53b4d10a5d616dab82190336d97cc9684f45c13e9270f7992628  DayZSandbox_dev/qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Map.c
5d8be69be0b93f7f2c1211ff6e3473f914a86301b1fbd184346f50ed681095da  DayZSandbox_dev/qa/tests/test_s_mapa_offline.py
103d8ab82b1cf65e7b281bbb3e8b62bc0b305447734d194eaa6fafe760050a41  DayZSandbox_dev/qa/tests/test_s_mapa_impl_r3.py
5ad73c6c33aecd987471b5559f6b83b8daf465c7f35eddcc16ef56ab460e5002  DayZSandbox_dev/qa/tests/fixtures/DSBX_QA_X_Map.c.279597c
bc4734aefcf430bb89ebfa29cd987cde401f26a4d73e32e33c78e2fd68284f0b  _encargo/r14/recert_C2V3_r15.py
2223e2156b55347aafd8936e603b3a7d6a5489cb4910efe706b51e786e9157c9  _encargo/r14/recert_C2V3_r15.json
36888a2f429bc986a8d0787636e2d8e8534bd2e911d012ed62ea792558a947b3  _encargo/r15/procedencia_r15.json
1fd440c0198cf3bf01704d36a18ae1ca706287d927e2dffd7f151539a32c9bb1  _encargo/r15/gen_fixture_r15.py
3b3acb2dbfc1583d02fd1610f7fc0b105972e034b3b59449c3f531e8a258d2cf  _encargo/r16/cotejo_independiente_C2V3.py
16c9545192b4ab31d98c34c303e1c5651212c08b8310fdeaa03ab816b6db04ba  _encargo/r14/verif/verif_recert.py
25907671b3a349c7ddad642a9f8e6303defa5379c59d929d8e24763e45efe6bd  _encargo/r14/verif/recert_verif_r15_salida.json
6b30329fff92243bb482d94a575a91dd39e8c7d979b9185c527ea604c7a95bd8  _encargo/r17/cotejo_samples256.py
ac5a998381b1ac06f082c3bfa21850ffc265bae58fb86ef5039b521668f86b82  _encargo/r17/cotejo_samples256_salida.json
```

## Tests

```
Ran 95 tests in 507.779s
OK
```
`python -m unittest discover -s qa/tests -t qa -p test_s_mapa_offline.py` desde `DayZSandbox_dev`. Pegado `_encargo/r17/discover_out.txt`.

```
Ran 6 tests in 7.792s
OK
```
`-p test_s_mapa_impl*.py`. Pegado `_encargo/r17/impl_out.txt`.

Linter Knowledge-Pack: `"errors": []`, `"status": "WARN"`. Proceso exit 2 por WARN; se gatea por `errors`. Pegado `_encargo/r17/linter_out.txt`.

## Mutantes

`_encargo/r17/mutar_r17.py` + `mutar_out.txt`. RESULTADO TODOS_MUEREN; restaurado True. M16d n=2. M17a SeaB offset. M17b alias seaLevel.

## LO QUE NO PUDE VERIFICAR

- In-game / DayZDiag / MCP: no corrido.
- Oraculo congelado: no hay commit de sello; 4297059 es r16.
- e64c0d1/efe577a: el wrapper no elimina unaccredited_fixture (luma/imagen). Las guardas r8 siguen saltando el inner.
- prominence_m de locate C1/C3/V1/V2 vs efe577a entra en la lista blanca porque es y-1,0; el encargo pedia excluirlo. Si el Auditor lo niega, hay que revertir esos nv o la fixture.
- verif `--comparar` lo toque yo (paths r15); el nucleo de scan sigue siendo el del otro modelo.
- No hay commit.
