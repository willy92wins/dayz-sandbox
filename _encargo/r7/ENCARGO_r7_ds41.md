# Encargo: ORÁCULO de S-mapa, ronda 7, la última del tope (fixture real y la confirmación de Sol sobre `2ea0556`)

Eres el worker del oráculo del spike S-mapa de F0.3. **No implementas el spike:** lo implementa Muse, que no puede tocar este oráculo. Es la última ronda: después se congela o vuelve a Guillermo.

**Escribe pronto.**
- Haz un cambio por edit, de 300 líneas como mucho.
- Corre tus tests después de cada edit.
- No razones más de unos minutos seguidos sin escribir.
- Escribe `_encargo/r7/RECIBO.md` pronto y amplíalo tras cada punto. Antes de terminar, escribe `_encargo/r7/RESPUESTA.md`. A los 85 minutos terminas, aunque falte algo, y dices qué queda.

## Dónde y cómo
- **Worktree:** este directorio, `C:\tmp\dsbx-sp-s-mapa-oraculo`, rama `claude/s-mapa-oraculo`, con `HEAD` en `dadc1ec` (tu r6, `2ea0556`, más las dos enmiendas del orquestador al brief: la de los seis puntos reales y la del P_GROUND real).
- **Rutas:** siempre desde la raíz del worktree. **Nunca uses `../`.** Lo de fuera está en `_encargo/r7/ref/`.
- **Puedes tocar:** `DayZSandbox_dev/qa/s_mapa_eval.py`, `DayZSandbox_dev/qa/s_mapa_mutants.py`, `DayZSandbox_dev/qa/tests/test_s_mapa_offline.py` y `DayZSandbox_dev/qa/fixtures/s_mapa_*.json`.
- **Prohibido:** lanzar DayZ; commit, stash, checkout, restore o reset; tocar el brief. Usa saltos de línea LF. Un código con barras invertidas va a un `.py` en `_encargo/r7/`; nunca `python -c` ni heredoc.
- **Tests sueltos:** dentro de un `unittest.TestSuite`, porque la suite usa `setUpClass`.

## Qué leer
- **Las dos enmiendas del orquestador** al final del brief (`DayZSandbox_dev/plans/2026-11-14-m1-f0.3-s-mapa-brief.md`): «los seis puntos reales (r7)», con los seis puntos, su procedencia, las restricciones de `:153`, la triangulación a-d y el rango global; y «P_GROUND real (r7)».
- `_encargo/r7/ref/p_ground_final.json`: el P_GROUND nuevo, con su parche de 16×16 medido (`samples_256`) y su `roi_px`.
- `_encargo/r7/ref/seleccion_final.json`: los seis parches elegidos, con `samples_256` exactos, tipo, `roi_px`, coordenadas certificadas, rango global y clasificación de celdas.
- `_encargo/r7/ref/p_sesionA.json`: `SurfaceY` de los cuatro puntos de colocación y los parches de 16×16 de P_GROUND, P_BRIDGE y P_ROOF (todos a-d).
- `_encargo/r7/ref/LAST_sol_s_mapa_conf6.md`: la confirmación de Sol sobre `2ea0556` (RED). Su «Clasificación para la última ronda» dice qué bloquea.

## Qué haces

### 1. La fixture real (`qa/fixtures/s_mapa_puntos.json`)
- **Los seis puntos** C1..C3 y V1..V3, tal como los da `seleccion_final.json`: `feature_kind` (C2 y C3 pasan a `coast_ns`, y V3 a `coast_ew`), `roi_px`, `world_roi_m` y las coordenadas certificadas. Las certificadas salen de **tus** detectores sobre esas muestras (`:151`: imagen a 1e-4 px y mundo a 0,02 m), no de copiar números; si no casan con las de la selección, dilo en el recibo.
- **`certifying_capture`:** `certifying_build = "diag"`, `certifying_git_head` el hash completo de `2ea0556` (la fuente de la sonda), `certifying_probe_stamp = "f041c0eddb6930af"`, su `certifying_hello` (`build "diag"`, `probe_ver "dsbx-qa1+f041c0eddb6930af"`), `global_luma_range` de la selección, y por parche `samples_256` exactos, `patch_luma_256` con `quantize_luma` y su sha256. Regenera con el mismo generador las filas de órdenes que ya lleva cada parche.
- **`accreditation`:** `accredited_ingame = true`, el sello `f041c0eddb6930af` y `certifying_capture_sha256` recalculado.
- **Colocación:**
  - P_OUT, sin cambios.
  - P_BRIDGE y P_ROOF: `terrain_y_m` con el `SurfaceY` medido (`p_sesionA.json`) y la marca «no verificado en el mundo: hace falta un rayo» (decisión de la principal, 22-nov). Lo demás de su superficie se queda como estaba: lo comprueba la primera partida con un rayo.
  - P_GROUND: su posición pedida pasa a (6656,25; 2658,75) (`req_x_m`, `req_z_m` del punto y de su superficie), con `terrain_y_m` = el `SurfaceY` medido en ese punto (`p_ground_final.json`, `y_centro_m`). Su parche de 16×16 (`roi_px` `[1767, 3379, 1782, 3394]`, `samples_256`, triangulación a-d) es la superficie certificada alrededor de P_GROUND para MAP-03. Cómo guardar el parche en la fixture lo decides tú, dentro del oráculo, y lo dices en el recibo.
- **Invariantes de `:153`:** siguen cumpliéndose (la selección las comprobó; que tus tests lo hagan con la fixture nueva).

### 2. MAP-03 contra la superficie del motor (Sol 1 y 2; FALLA o INCONCLUSO falsos que bloquean)
**Regla.** Con la triangulación a-d acreditada en todos los parches (§5 de `REGLA_SELECCION_r7.md`, en la enmienda), la superficie independiente en el punto observado es la interpolación **a-d** de las muestras certificadas del parche que lo contiene: es la del motor, sin intervalo.
- Con esa superficie, el contacto es un valor: PASA si cumple `< 0,2 m`, FALLA si no.
- Solo donde no haya superficie acreditada queda un intervalo: aprobar si todo él cumple, fallar si ningún valor cumple y `missing` si no.
- Un único `missing` de MAP-03 da `exit 2`, nunca FALLA global (Sol 1).

**Reproductores:** los cuatro V3 de `p05(b)`, la celda medida de C2 (`(13918,10; 13681,90)`, `SurfaceY` 24,047871) y el P_GROUND de Sol 2. Todos honestos: dan PASA, o `missing` donde la regla lo diga, nunca FALLA. Y el de sentido inverso de Sol 1 (base fijada a la bilineal en V3 `main` 315°): FALLA.

### 3. El censo de identidades, obligatorio (Sol 3)
**Regla.** La limpieza solo da PASA con evidencia de que los objetos previos se conservan y el propio desapareció, por identidad. Sin censo, `missing`, nunca PASA. La identidad tiene que seguir siendo comprobable cuando `GetID()` devuelve 0 (`brief:113`).
**Reproductor:** el reemplazo `{101} → {202}` sin filas ni marcador: hoy PASA; tiene que dar `missing` (o FALLA si hay evidencia del reemplazo).

### 4. E1 con registro externo de efectos (Sol 4)
**Regla.** El test de la extensión real observa el registro externo de creaciones y borrados, con comprobaciones de efectos y de limpieza por identidad (`spikes-comun.md:44`).
**Reproductor:** la extensión conforme de `q01` modificada para crear un segundo objeto con el lease caducado y devolver `error/lease_expired`: el test tiene que caer.

### 5. Baratos
- Todo `_b`, exactamente en {0, 1} antes de aplicar el predicado de elevación (Sol MENOR 5: `ray_hit_b = 1.0000005` hoy pasa).
- Un paso extra, o una operación en un paso que no le toca, da `fail` (no `2`), como pedía el encargo r6.

## Lo que no se puede aflojar
- Los `test_r6_*`, los `test_r5_*` y los anteriores; los mutantes, cada uno por su check; los acantilados honestos de 10 y 14 m, en PASA.
- Si un test anterior cambia de expectativa por la fixture real, dilo en el recibo con el motivo.

## El recibo
`_encargo/r7/RECIBO.md`: una tabla por punto, con el reproductor y al menos dos variantes tuyas, su resultado con el evaluador de `2ea0556` y con el tuyo, y el test que lo fija (`test_r7_NN_*`). Carga el evaluador viejo con `git -c core.autocrlf=false show 2ea0556:DayZSandbox_dev/qa/s_mapa_eval.py`, guárdalo en `_encargo/r7/` y no toques el árbol.

## Done-when
Desde `DayZSandbox_dev/`, con `C:\Python314\python.exe`:
1. `-m py_compile` de los ficheros tocados, sin errores.
2. `-m unittest discover -s qa/tests -t qa -p test_s_mapa_offline.py`: solo pueden fallar los 3 `test_e2e_*` del esqueleto. Tarda unos 10 minutos: córrela al final.
3. `-p test_e2e_witness.py` y `-p test_stdlib_only.py`, en verde.
4. `git status`: solo tus ficheros, más `_encargo/`.
5. `_encargo/r7/RECIBO.md` y `_encargo/r7/RESPUESTA.md`, escritos.
