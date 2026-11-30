# Nota del Verificador Independiente (`verif_samples256_opus.py`)

## 1. Fuentes leídas y garantía de independencia
- **Únicas entradas consultadas:**
  1. `C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/run_20261129T012637Z/datos/samples.json` (cabecera, transición C2→V3 y cola).
  2. `C:/tmp/dsbx-sp-s-mapa-int/DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json` (cabecera, C1, C2, V3 y puntos top-level).
  3. `C:/tmp/dsbx-sp-s-mapa-int/DayZSandbox_dev/plans/2026-11-14-m1-f0.3-s-mapa-brief.md` (especificación normativa completa y adendas del 2026-11-23 al 2026-11-25).
  4. `C:/tmp/dsbx-f03b-work/spikes/s-mapa-sonda/REGLA_COSTAS_r7.md`.
- **Independencia:** no se ha leído ni importado ningún fichero del productor (`gen_fixture_r15.py`, `recert_C2V3_r15.py`, `verif_recert.py`, `cotejo_samples256.py`, `s_mapa_eval.py`). El script usa únicamente biblioteca estándar de Python 3 y no modifica ningún fichero de entrada.

## 2. Qué comprueba el script
1. **Integridad de entradas:**
   - Calcula el SHA-256 binario de `--samples` y `--fixture`, comprueba `--samples` contra el hash esperado (`ebfd0d1ce90a53181f7360150d6b761d42d1e0ec978a7716a8d97568dfcdb4b9`, parametrizable) y contra `certifying_capture.derived_from.samples_sha256` si está presente.
   - Comprueba `sea_level_m == 1.0` en la raíz de la fixture, en `accreditation` y en `certifying_capture`.
2. **Reconstrucción de rejilla y geometría (requisito a):**
   - Audita las 512 muestras crudas de `samples.json`: total exacto de 512 entradas, `op_id` únicos no vacíos, `status == "done"`, `label.kind == "patch"`, `id == "{point}:r{r:02d}c{c:02d}"`, `label.u0`/`v0` esperados (`C2: 3960, 545`; `V3: 3533, 1272`) y cobertura completa y sin duplicados de las 256 celdas `(r, c) ∈ {0..15}^2` por parche.
   - Verifica en cada una de las 512 muestras la igualdad exacta `x == (u0 + c) * 3.75` y `z == 15360.0 - (v0 + r) * 3.75`, así como la coherencia de `roi_px` y `world_roi_m` en la fixture.
3. **Comparación bit a bit de `y` en float32 (requisito b):**
   - Empaqueta ambos lados con `struct.pack("<f", ...)` y exige igualdad exacta de los 32 bits IEEE-754 en las 256 celdas de cada parche. Si hay cualquier diferencia, informa celda `(r, c)`, bits hexadecimales, diferencia en ULPs y diferencia absoluta. También contabiliza como dato informativo si hubiera diferencias solo en float64.
4. **Clasificación de mar `sea_b` (requisito c):**
   - Recalcula `sea_b = 1.0 if y_f32 <= 1.0 else 0.0` celda a celda con `y` en float32 y contrasta contra `samples_256[idx][1]`. Registra además las celdas a ≤ 5 cm de `1.0 m` para auditar sensibilidad de frontera.
5. **Luminancia y `patch_luma_sha256` (requisito d):**
   - **Hallazgo crítico sobre la fórmula de luminancia:** la hipótesis tentativa del enunciado (`round(255 * (clamp(y, y_min, y_max) - y_min) / (y_max - y_min))`) **NO coincide** con la especificación normativa del brief ni con la fixture. El brief §4.1(2) (línea 78) y §4.4(3) (línea 146) fijan explícitamente:
     - `L(y, sea_b) = 0` si `sea_b == 1.0`;
     - `L(y, sea_b) = min(255, max(1, floor(1.0 + 254.0 * (y - y_min) / (y_max - y_min) + 0.5)))` si `sea_b == 0.0`.
   - En la inspección manual sobre C2, la hipótesis tentativa falla en todas las celdas de mar (daría valores > 0 en vez de 0) y en celdas de tierra concretas (por ejemplo `C2:r00c08`, `y = 3.1300185`, donde la hipótesis da `212` frente a `213` en la fixture y en la fórmula del brief).
   - El script verifica cada celda contra la fórmula normativa del brief §4.1(2) sin ajustarla; ante cualquier discrepancia registra la celda, el valor de la fixture, el valor del brief y tres alternativas (redondeo banker's `round()`, evaluación en float64 y la hipótesis del enunciado). Además, ejecuta la hipótesis del enunciado en modo diagnóstico y reporta cuántos desacuerdos produce en mar y tierra.
   - **Serialización de `patch_luma_sha256` determinada en el brief:** §4.4(3) línea 146 y §4.4(4) línea 151 especifican literalmente `sha256(bytes(patch_luma_256))` (los 256 bytes `uint8` en orden fila-mayor). El script comprueba que coincide tanto el hash de `bytes(fixture_luma_256)` como el de `bytes(recomputed_luma_256)`.
6. **Regla de la línea central (requisito e):**
   - Según brief §4.2(1) (líneas 91 y 94) y `REGLA_COSTAS_r7.md` §4.3:
     - En `coast_ns` (C2), la línea central son las 16 muestras de la **columna `c = 8`**, con `r = 0..15` (de norte a sur).
     - En `coast_ew` (V3), la línea central son las 16 muestras de la **fila `r = 8`**, con `c = 0..15` (de oeste a este).
     (No son las filas `r = 7` y `r = 8`.)
   - Sobre esas 16 muestras crudas en float32, el script comprueba sin asumir valores previos: existencia de un único corte `k* ∈ {3..13}` con tierra (`sea_b == 0.0`) en `0..k*-1` y mar (`sea_b == 1.0`) en `k*..15`; coincidencia con el detector de imagen sobre luminancia (`s_k >= 1` en tierra, `s_k == 0` en mar); escalón `D1 = y_{k*-1} - 1.0 >= 0.20 m`; y tierra mínima en la línea central `min(y_0..y_{k*-1}) >= 1.20 m`.
   - También reporta como diagnóstico `max_sea_y` y cuántas muestras de mar de la línea central caen en `(0.80, 1.00]` para documentar explícitamente la diferencia entre la opción **(a)** (`mar <= 1.0`, `tierra >= 1.20`, adenda 2026-11-24 línea 515) y la opción **(b)** (banda excluida `(0.80, 1.20)`, línea 516).
7. **Coherencia interna auxiliar de la fixture (cuando los campos existen):**
   - Si están presentes en la fixture, coteja también `patch_row_ops` (las 32 tiras de 8 celdas contra los crudos float32), `feature_locate_op` (`srv_x_m`, `srv_y_m`, `srv_z_m`, `prominence_m` y las 2 filas de transición en `ncell`) y las entradas de `calibration_points` (C2) y `verification_points` (V3).
8. **Salidas y códigos de retorno (requisito f):**
   - Imprime tabla resumen por parche en stdout, escribe informe JSON completo en `--out` (protegido contra sobrescribir `--samples` o `--fixture`) y retorna `0` solo si todo coincide, `1` ante cualquier discrepancia y `2` si faltan datos.

## 3. Supuestos
- El criterio de mar vigente para esta recertificación es la **opción (a)** de la adenda del 2026-11-24 (`sea_b = (y <= 1.0)`, tierra en línea central `>= 1.20 m`, sin excluir muestras de mar en `(0.80, 1.00]`). Esto es consistente con las ventanas elegidas (`C2 [3960, 545]` con `y[k*=8] ≈ 0.960 m` y `V3 [3533, 1272]` con `y[k*=8] ≈ 0.840 m`).
- El paso `3.75 m` y el tamaño de mundo `15360.0 m` son racionales diádicos exactos en IEEE-754, por lo que las coordenadas `(x, z)` se comprueban con igualdad exacta sin tolerancia.
- `global_luma_range` (`y_min_m`, `y_max_m`) se toma de `certifying_capture.global_luma_range` de la fixture como entrada dada para reconstruir `patch_luma_256`.

## 4. Qué NO comprueba este script
- **Resto de parches de la fixture (`C1`, `C3`, `V1`, `V2`) ni superficies (`P_GROUND`, `P_OUT`, `P_BRIDGE`, `P_ROOF`):** el `samples.json` de entrada solo contiene las 512 muestras de `C2` y `V3`.
- **Recálculo de `global_luma_range`:** al depender de la malla global $32 \times 32$ y de los seis parches, no puede recalcularse solo con `C2` y `V3`; se toma tal cual de la fixture.
- **Restricciones globales de `:153` entre los 6 puntos** (separación mutua ≥ 500 m, `|det_2d|`, `|z - 7680| >= 1500 m`) ni la triangulación `a-d` del motor.
- **Hash agregado `accreditation.certifying_capture_sha256`:** no se impone como fallo porque depende del formato exacto de serialización (por ejemplo, presencia o ausencia de salto de línea final).
- **Veracidad física in-game de `samples.json`:** se verifica que la fixture transcribe fielmente los crudos de `samples.json`, pero no se reejecuta la sonda contra `DayZDiag`/`DayZServer`.
