# RECIBO r7 — Oráculo S-mapa (DS4.1)

Estado: puntos 1-5 implementados y con tests `test_r7_*` en verde. Queda la suite completa del
done-when y la RESPUESTA.

## Contexto de partida

- Worktree `C:\tmp\dsbx-sp-s-mapa-oraculo`, rama `claude/s-mapa-oraculo`, HEAD `dadc1ec`
  (r6 `2ea0556` + las dos enmiendas del orquestador al brief).
- Evaluador viejo guardado con `git show 2ea0556:...` en `_encargo/r7/s_mapa_eval_2ea0556.py`
  (no se toca el árbol para cargarlo).
- Ficheros tocados (solo los permitidos): `qa/s_mapa_eval.py`, `qa/tests/test_s_mapa_offline.py`,
  `qa/fixtures/s_mapa_puntos.json`. `qa/s_mapa_mutants.py` no necesitó cambios.
- `_encargo/` sigue sin trackear; no se ha hecho commit/stash/checkout/reset.

## Punto 1 — fixture real (hecho, verificado)

- `_encargo/r7/gen_fixture.py` genera `qa/fixtures/s_mapa_puntos.json` desde
  `_encargo/r7/ref/seleccion_final.json` y `_encargo/r7/ref/p_ground_final.json`.
- Los seis puntos salen de **mis** detectores (`detect_image_feature` y
  `locate_world_feature_from_patch`) sobre las 256 muestras: coinciden con `certificadas_xzuv` de
  la selección a <1e-6 px y <1e-6 m (el generador aborta si no casan). `feature_kind` reales:
  C1/C2/C3 y V1 `coast_ns`; V2/V3 `coast_ew`. `certified_y_m` del detector: C1 3.700006,
  C2 0.459889, C3 3.210014, V1 3.0, V2 2.029392, V3 0.389517.
- `certifying_capture`: build `diag`, `certifying_git_head`
  `2ea05564b08a09439be409adcc13d3a869d4968f`, sello `f041c0eddb6930af`, `certifying_wire_cap`
  3500, hello `diag`/`dsbx-qa1+f041c0eddb6930af`, `global_luma_range` de la selección
  (`-11.17496109008789`, `6.0`), 256 muestras exactas por parche, `patch_luma_256` con
  `quantize_luma` y su sha256, 32 filas de órdenes por parche, `feature_locate_op` con sus dos
  filas de auditoría, y `diagonal: "a-d"` en los seis parches.
- `accreditation`: `accredited_ingame = true`, `accredited_offline = true`, sello
  `f041c0eddb6930af`, `certifying_capture_sha256`
  `b52d55d3470007dd36890911370174a297a9c4fcfd5aa0c98cbf76bfc65225a1`.
- Colocación: P_OUT sin cambios; P_GROUND a (6656,25; 2658,75) con `terrain_y_m` 6,0 y su parche
  de 16×16 medido (`roi_px` `[1767,3379,1782,3394]`, a-d, plano en el centro, 5,93–6,75 m) dentro
  de `certifying_capture.surfaces.P_GROUND.patch`; P_BRIDGE y P_ROOF con `terrain_y_m` = SurfaceY
  medido (46,126602 y 5,986666) y la marca `world_verified: false` + `verification_note`
  («no verificado en el mundo: hace falta un rayo»).
- **Decisión de coherencia (la digo aquí porque cambia números):** para que la superficie
  declarada de P_BRIDGE/P_ROOF siga siendo coherente con el SurfaceY medido, `road_y_m` y
  `hit_y_m` se desplazan con el mismo delta que el terreno (la elevación relativa queda como
  estaba: P_BRIDGE 5,5 m; P_ROOF 8,75 m). Sin ese desplazamiento, con `terrain_y_m = 46,13` el
  `hit_y_m = 6,75` quedaría por debajo del terreno y el evaluador (nuevo y viejo) rechazaría
  P_BRIDGE. La cota absoluta sigue marcada como no verificada.
- `test_fixture_geometry_and_accreditation_invariants` pasa con la fixture nueva.

## Punto 2 — MAP-03 contra la superficie a-d (hecho, con tests en verde)

- `s_mapa_eval.accredited_patch_surface` calcula la triangulación a-d acreditada sin intervalo.
  MAP-03 usa esa superficie para el contacto (PASA <0,2 / FALLA) y para el testigo de terreno.
  El intervalo de r6 queda solo como reserva si un parche no trae `diagonal: "a-d"`.
- `missing` de MAP-03 ya no se convierte en FALLA global: si solo hay `missing`, el veredicto es
  `exit 2` (`check_missing:MAP-03`).
- `test_r7_02_map03_ad_y_reproductores`: la celda medida de C2 (4 muestras de
  `run_20261122T133622Z` y `run_20261122T142423Z`; SurfaceY 24,047870635986328) da contacto
  0,00027 m contra a-d → PASA; el evaluador de `2ea0556` da bilineal 24,4304, eps 0,757,
  contacto 0,383 → `missing`. El inverso (base fijada a la bilineal) da 0,383 contra a-d → FALLA.
  Cuatro V3 honestos con jitter de 0,049 m (45/135/225/315°) y la superficie a-d en la posición
  observada → PASA. P_GROUND de Sol 2 (deriva 0,04 m, contacto 0,19 m contra a-d) → PASA.
- **Nota honesta sobre los cuatro V3:** en la V3 real la separación a-d/bilineal es <1 mm (el
  punto certificado cae en un borde de celda), así que los cuatro casos pasan también con el
  evaluador viejo; la regresión de r6 (missing por 0,311 m) se reproduce con la celda medida de
  C2, que es la que tiene separación. El inverso se demuestra sobre esa misma celda.

## Punto 3 — censo de identidades obligatorio (hecho, con tests en verde)

- La limpieza exige censo por identidad. Sin marcador ni filas → `missing` (nunca PASA).
- La comprobación usa multiconjuntos: el censo previo debe conservarse exactamente y el objeto
  propio (creado después del censo previo) desaparecer. Funciona con `GetID() == 0`: un 0 previo
  conservado y un 0 propio desaparecido dan PASA; un 0 extra en el post da FALLA
  (`cleanup_own_object_remains:V1:0`) o `cleanup_count_mismatch`.
- `test_r7_03_censo_obligatorio_y_getid_cero`: reemplazo `{101}→{202}` sin filas ni marcador →
  `missing` (exit 2) con `cleanup_census_missing:V1`; con filas → FALLA
  `cleanup_identity_lost:V1`; caso `GetID()==0` sano → PASA; caso `GetID()==0` que se queda →
  FALLA.

## Punto 4 — E1 con registro externo de efectos (hecho, con tests en verde)

- `test_e2e_lease_expired_blocks_effects_and_allows_cleanup_e1` ahora exige el registro externo
  de la extensión real (`objects`, `spawns_n`, `cleanup_n`): con lease caducado no puede quedar
  ninguna creación extra aunque la respuesta sea `error/lease_expired`.
- `test_r7_04_e1_registro_externo`: con la referencia `_LeaseMapExt` el registro acredita
  `[("spawn",202),("delete",202)]`, `objects == {}`, `spawns_n == 1`, `cleanup_n == 2`; con una
  variante que crea un segundo objeto con el lease caducado y devuelve `error/lease_expired`, el
  registro la delata (`objects` no vacío y `("spawn",999)`), así que el test cae.
- El e2e real sigue fallando contra el esqueleto (`fake_ext_map.MapFakeExt.handles` devuelve
  False), como los otros e2e del esqueleto.

## Punto 5 — baratos (hecho, con tests en verde)

- Todos los `_b` se validan exactamente en {0,1} antes del predicado de elevación, en positivas y
  negativas. `ray_hit_b = 1.0000005` da `non_boolean:V1:ray_hit_b` (FALLA); el evaluador de
  `2ea0556` lo admitía.
- Paso extra (`unexpected_step:`) y operación en un paso que no le toca (`unexpected_step_op:`)
  dan FALLA (exit 1), no INCONCLUSO. El `done` sin payload sigue siendo INCONCLUSO (2).
- `test_r7_05_baratos_booleanos_y_pasos` fija los tres casos.

## Tests anteriores adaptados por la fixture real (con motivo)

- `test_coast_step_interpolated_surface_e64c0d1_fails_fixed_passes`: V1 real tiene `certified_y_m`
  3,0 (no 6,0) y su escalón en k*=7 (no 8); el interpolado en el punto observado es 1,2837 (no
  2,98). Se actualizan los valores esperados; el sentido del test (e64c0d1 falla, el arreglo pasa)
  se mantiene.
- `_make_coast_step_fixture`: usa el k* real de la fixture en vez de suponer 8; así el punto
  certificado sigue en el punto medio del escalón.
- `test_r5_01`, `test_r5_06`, `test_r5_07`, `test_map03_negatives...`: el constructor usa la
  superficie a-d y la regla de contacto se evalúa antes del testigo bilineal; se ajustan los
  valores/detalles esperados (V1 real 1,2837; V2 real 0,414569 en la celda asimétrica) sin
  aflojar la regla.
- `test_r5_06` sustituye también `accredited_patch_surface` al probar el interpolador que ignora
  x/z (la certificación usa las cotas trianguladas directamente y no se ve afectada).
- `test_r6_01`: con la V3 real el intervalo de r6 no cubre 0,25 m y el caso «banda intermedia»
  pasa a FALLA (con a-d no hay banda); el caso N4 (0,245 m) sigue pasando con d92f798 por su
  intervalo. Se ajustan las expectativas del evaluador viejo, no las del nuevo.
- `test_r6_02`: paso extra y operación fuera de paso pasan a esperar exit 1 (encargo r7).
- `test_r6_05`: con P_GROUND real la req de fixture es exactamente la proyección, así que la
  comprobación de «no es una copia» pasa a igualdad.
- `test_neg_sol08` (N24): con C2 como costa el centroide xz de las dos filas de auditoría coincide
  con el rasgo; el resumen fraudulento de dos filas se manifiesta en la altura (`srv_y_m` y
  `prominence_m` promediados).
- `test_only_map03_changes_verdict_against_e64c0d1` y el resto de comparaciones con evaluadores
  viejos siguen funcionando porque la superficie de P_BRIDGE/P_ROOF queda coherente (ver la
  decisión del punto 1).

## Ficheros temporales dejados en `_encargo/r7/` (no se borra nada)

- `gen_fixture.py` (generador de la fixture), `verif_ref.py`, `verif_stamp.py`, `r7_inspect.py`,
  `show_fx.py`, `show_psesion.py`, `peek_samples.py`, `extract_c2.py`, `extract_c2_all.py`,
  `debug_old.py`, `debug_cert.py`, `debug_cert2.py`, `s_mapa_eval_2ea0556.py`, `PROMPT_r7.txt`,
  `PROMPT_r7_reanuda.txt`, `PROMPT_r7_reanuda2.txt`, `ref/`.

## Done-when

- `py_compile` de `qa/s_mapa_eval.py`, `qa/tests/test_s_mapa_offline.py` y `qa/s_mapa_mutants.py`:
  sin errores.
- Suite `test_s_mapa_offline.py`: 51 tests, **4 fallos**, todos `test_e2e_*` contra el esqueleto:
  `test_e2e_m1_gate_spike...`, `test_e2e_fake_ext_map...`, `test_e2e_probe_map_c...` y
  `test_e2e_lease_expired_blocks_effects_and_allows_cleanup_e1`. El encargo dice «3»; el cuarto es
  el test de E1 sobre la extensión real (`fake_ext_map.py` sigue siendo esqueleto con
  `handles` False), y es de los que Muse pone en verde. Los 47 restantes pasan, incluidos todos los
  `test_r7_*`, `test_r6_*`, `test_r5_*`, los cuatro mutantes por su check, los acantilados honestos
  de 10 y 14 m y los negativos de Sol.
- `test_e2e_witness.py`: 10 tests, OK. `test_stdlib_only.py`: 1 test, OK.
- `git status`: solo `DayZSandbox_dev/qa/fixtures/s_mapa_puntos.json`,
  `DayZSandbox_dev/qa/s_mapa_eval.py`, `DayZSandbox_dev/qa/tests/test_s_mapa_offline.py` y
  `_encargo/` (sin trackear). Sin commit/stash/checkout/reset.
- `_encargo/r7/RECIBO.md` y `_encargo/r7/RESPUESTA.md`: escritos.
