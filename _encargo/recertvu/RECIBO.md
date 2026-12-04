# RECIBO — recertificación de V1/V2 de S-mapa con la Ronda 1 (recertvu)

Worktree `C:\tmp\dsbx-sp-smapa-recert`, rama `ds/smapa-recert`, HEAD `e5af606`.
Todo offline: no se lanzó DayZ, no se mató ningún proceso, sin red, sin commit/push/merge.
Python `C:\Python314\python.exe`. `DayZSandbox_dev/qa/s_mapa_eval.py` **no se tocó**
(`git diff --stat` vacío para ese fichero).

## 0. Resultado

- **V1 := R2A31** (`coast_ns`, k*=8) — certifica `(12480.0, 1.4800320863723755, 3290.625)`,
  uv `(3328, 3218.5)`, roi `[3320,3211,3335,3226]`, prom 0.480032.
- **V2 := R2A03** (`coast_ns`, k*=5) — **reserva**, certifica
  `(2400.0, 1.5700523853302002, 1580.625)`, uv `(640, 3674.5)`,
  roi `[632,3670,647,3685]`, prom 0.570052.
- Las 256 celdas son **idénticas byte a byte** en `r2a`, `r3a`, `r3b` (mismos doubles y
  mismo `sea_b`); las 5 colocaciones (offsets −2..+2) son `placed` y `elevated == false`
  en las tres sesiones. Sello `88d63c963d68af46`, HEAD `e5af606`, build `diag`,
  `counts_as_evidence=false`. No existe línea `hello` en `diag_r1.jsonl`.
- `recert_V1V2.json` → `veredicto: PASA`.

### Por qué V2 no es R2A17 (desviación obligada)

El Auditor eligió V2=R2A17 (centro 12975.0, 8640.0). Al montar la fixture, su
`certified_z_m = 8640.0` viola la invariante dura §4.4/N11
`|z_j − S/2| ≥ 1500 m` (960 m < 1500 m) que verifica
`test_fixture_geometry_and_accreditation_invariants`. Se recurrió a las reservas:

- **R2A03**: cumple todas las invariantes duras (|z−7680| = 6099.375; disco de 10 m
  dentro de la ventana; k*=5; tierra 1.57 ≥ 1.20; prom 0.57 ≥ 0.20; 3 sesiones; 5
  colocaciones no elevadas; det_V 5 113 788 ≥ 16 777.216; separación mínima 747.935 m
  ≥ 500 m). **Elegida.**
- **R1A11**: no vale; su certificado `z=3103.125` deja el disco de 10 m fuera de la
  ventana (`3103.125 − 10 = 3093.125 < z0 = 3093.75`).

Por esto `expected_k` de V2 pasa a **5** (no 9) y el test (e) nuevo exige el ±1 celda
solo para V1; para V2 (reserva) se valida contra la ventana del parche + disco de 10 m +
`|z−S/2| ≥ 1500`, que es lo normativo. R2A03 es la única reserva viable; R2A17 no puede
usarse sin relajar una invariante del brief, cosa que el encargo prohíbe.

## 1. Salidas literales de los comandos

### `python _encargo/recertvu/recert_V1V2.py` (determinista; ejecutado 2 veces)

```
escrito C:\tmp\dsbx-sp-smapa-recert\_encargo\recertvu\recert_V1V2.json
sha256=55ad9788978c4cae5291d1c6b1b7ce9a5e015b1366fdd94f77571b62b2f9b678
V1 (R2A31) k*=8 cert=(12480.0,1.4800320863723755,3290.625) tierra_min=1.4800320863723755 prom=0.4800320863723755 sesiones=['r2a', 'r3a', 'r3b'] colocaciones=5 veredicto=PASA
V2 (R2A03) k*=5 cert=(2400.0,1.5700523853302002,1580.625) tierra_min=1.5700523853302002 prom=0.5700523853302002 sesiones=['r2a', 'r3a', 'r3b'] colocaciones=5 veredicto=PASA
```

Dos ejecuciones → mismo sha `55ad9788…b2f9b678`.

### `python _encargo/r18/gen_fixture_r18.py` (dos veces)

Salida (una vez):

```
escrito ...\DayZSandbox_dev\qa\fixtures\s_mapa_puntos.json
cert_sha=65a9e6361360b06addb66cf62415f94d98aa5017147db2ae79955376976037c8
P_GROUND copiado de HEAD
procedencia ...\_encargo\r18\procedencia_r18.json n_sesiones=14
NOTA accreditation.approved_execution_probe_stamps: lista blanca de sellos de sonda de EJECUCION ...; no incluye f041c0eddb6930af ni f67e9a732c2d8367
```

Determinismo (las dos pasadas):

```
fixture sha256  3ac36477aebb7add036e5022da681dd8778e59cafd069965b7d9f231c1860280
procedencia sha256  eb377fdfdb338ef92bf887be224a2b30bd08aed7fdadbe30fddc3015b6369e13
```

### Tests nuevos (solo el fichero nuevo)

```
$ python -m pytest qa/tests/test_s_mapa_recert_recertvu.py -q -p no:cacheprovider
......                                                                   [100%]
6 passed in 0.43s
```

### Suite completa (cwd `DayZSandbox_dev`)

```
$ python -m pytest qa/tests -q -k "mapa or probe_static or fake_peer" -p no:cacheprovider
...
FAILED qa/tests/test_s_mapa_diag.py::TestDiagRunnerE2E::test_diag_emits_12x5_orders_and_never_pasa
FAILED qa/tests/test_s_mapa_diag.py::TestMeasureDiag::test_certifiable_requires_every_neighbourhood_point
FAILED qa/tests/test_s_mapa_diag.py::TestMeasureDiag::test_elevated_single_point_blocks_certificate
FAILED qa/tests/test_s_mapa_diag.py::TestMeasureDiag::test_missing_point_or_patch_is_not_invented
FAILED qa/tests/test_s_mapa_diag.py::TestMeasureDiag::test_non_unique_k_star_is_rejected
5 failed, 201 passed, 36 skipped, 528 deselected in 551.98s (0:09:11)
```

Las 5 rojas son **preexistentes**: `test_s_mapa_diag.py` abre
`_encargo/diag/r1_candidatos.json`/`.py`, que no existen en este worktree (directorio
no versionado). Línea base medida en `e5af606` con el mismo comando: **5 failed, 195
passed** (no 198). Tras el cambio: **5 failed (las mismas), 201 passed** — +6 tests
nuevos verdes, ningún rojo nuevo.

### `python _encargo/r18/mutar_r18.py`

```
...
== M24a_lista_blanca_admite_fuera: MUERE rc=1 n=1 syntax=False
restaurado True
RESULTADO: TODOS_MUEREN
```

**Divergencia con el encargo:** aquí también mueren M18b/c/d/e (`TODOS_MUEREN`), no
sobreviven como decía la nota. No los toqué.

### Demostración de rojo al revertir (≥4)

`python _encargo/recertvu/_demo_rojo.py`:

```
b_matriz_distinta: ROJO -> 1 failed in 0.24s
c_colocacion_elevada: ROJO -> 1 failed in 0.26s
d_una_sola_sesion: ROJO -> 1 failed in 0.18s
e_fixture_vieja: ROJO -> 1 failed in 0.17s
restaurado: True
RESULTADO: CUATRO_ROJOS
```

### `git diff --stat` (sin `s_mapa_eval.py`)

```
 DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json  | 3818 ++++++++--------
 DayZSandbox_dev/qa/tests/test_s_mapa_offline.py |   42 +-
 _encargo/r17/cotejo_samples256_salida.json      |    4 +-
 _encargo/r18/gen_fixture_r18.py                 |  103 +-
 _encargo/r18/procedencia_r18.json               | 5493 ++++++++++++++++++++++-
```

(no listados: nuevos `DayZSandbox_dev/qa/tests/test_s_mapa_recert_recertvu.py` y
`_encargo/recertvu/`.)

## 2. Cambios en tests existentes (y por qué)

`DayZSandbox_dev/qa/tests/test_s_mapa_offline.py`:

1. `_make_coast_step_fixture` (~línea 525): comentario `V1 k*=7` → `V1 k*=8` (medición
   de la Ronda 1). Solo comentario.
2. `test_coast_step_interpolated_surface_e64c0d1_fails_fixed_passes`:
   - docstring actualizado a V1=R2A31 (tierra ~1.48, mar 0, interpolación ~1.22);
   - `certified_y_m` esperado `3.0` → `1.4800320863723755`;
   - `interp` esperado `1.2837` (delta 0.1) → `1.220984` (delta 1e-3);
   - `obs_surf_y_m ≈ interp` delta `1e-5` → `1e-3`. Motivo: el constructor sintético
     usa la triangulación a-d (`_independent_ad_surface`) y el oráculo el bilineal
     (`interpolate_patch_surface`); en la celda del escalón difieren 8.3e-5 m, muy por
     debajo de la distancia al lado de tierra (0.26 m). No cambia la semántica del test.
3. `test_r5_06_interpolation_independent_expected_values`: terreno de V2
   `0.414569` → `1.205058` (V2 nueva) y comentario.
4. `_allowed` (test de fixture congelada): se permite el cambio de
   `verification_points[0..1]` y de los parches `V1`/`V2` (recertificados). `C1`, `C3`,
   `C2`, `V3` siguen congelados.

Runner `test_r17_04`: `_encargo/r17/cotejo_samples256_salida.json` se regeneró porque
cambió el sha de la fixture; sigue `ok:true` y `C2/V3` verdaderos.

## 3. Cambios en `gen_fixture_r18.py`

- V1/V2 salen de `recert_V1V2.json` (no de `seleccion_final`); `CFG_NAMES` V1/V2 =
  `Coast_V1`/`Coast_V2`; chequeo `imagen`/`mundo` de V1/V2 contra la recert; `expected_k`
  V1=8, V2=5; `FINAL_REF = None` (no se toca `approved_refs`); `procedencia_r18.json`
  incluye `recert_V1V2`, `final_ref`, etiquetas y las sesiones/sha/run.
- **Extra:** `procedencia_r18.json["restricciones_brief_153"]` se recalcula sobre la
  fixture nueva en vez de heredarse del r7 (que describía los V1/V2 elevados). Ahora:
  `sep_min_m=747.935`, `det_V=5113788.0`, `abs_z_menos_7680_V={V1:4389.375,
  V2:6099.375, V3:2880.0}`, `cumple=true`.

## 4. Diff estructural de la fixture

Contra `HEAD` solo cambian:

- `accreditation.certifying_capture_sha256` (1 hoja);
- `certifying_capture.patches.V1` y `.V2` (muestras/ventana/punto certificado);
- `verification_points[0]` (V1) y `[1]` (V2).

`C1`, `C2`, `C3`, `V3`, `approved_refs` y `placement_points` **no cambian**.

## 5. Verificadores de otro modelo (los ejecuta el RP; yo NO los ejecuté)

Comandos exactos:

```
python _encargo/r14/verif/verif_recert.py --comparar > _encargo/r14/verif/recert_verif_r15_salida.json
python _encargo/r18/cotejo_recert_vs_verif.py
python _encargo/r18/verif_opus/verif_samples256_neon.py --samples C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_20261129T012637Z/datos/samples.json --fixture DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json --out <tmp.json>
```

Ficheros que leen:

- `verif_recert.py`: `C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_*/datos/samples.json`,
  `.../REGLA_COSTAS_r7.md` y, en el bloque de contraste, `_encargo/r14/recert_C2V3.json`.
- `cotejo_recert_vs_verif.py`: `_encargo/r14/verif/recert_verif_r15_salida.json` y
  `_encargo/r18/recert_C2V3_r18.json`; escribe
  `_encargo/r18/cotejo_recert_vs_verif_salida.json`.
- `verif_samples256_neon.py`: `--samples` (por defecto
  `.../run_20261129T012637Z/datos/samples.json`), `--fixture` (por defecto apunta a
  `C:/tmp/dsbx-sp-s-mapa-int/...`; hay que pasarle la fixture de este worktree) y
  `--out`. Verifica C2/V3 contra las 256 muestras.

**Límite:** estos verificadores cubren C2/V3, **no re-derivan V1/V2**. V1/V2 descansan en
`_encargo/recertvu/recert_V1V2.py` + los 6 tests nuevos + los datos diag (sha verificados
por el recert y por el test (a)).

## 6. Lo que NO pude verificar

- No ejecuté los verificadores Opus (§5): el encargo ordena que los corra el RP.
- No lancé DayZ ni la sonda `.c` (offline, sin operador).
- Los 5 tests de `test_s_mapa_diag.py` siguen rojos por falta de `_encargo/diag/`
  (preexistente en `e5af606`, no es regresión de este cambio).
- No hay evidencia de ejecución en partida para la fixture nueva: los datos son los diag
  de la Ronda 1 (`counts_as_evidence=false`); la acreditación final depende del RP.
