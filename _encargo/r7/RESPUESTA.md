# RESPUESTA r7 — Oráculo S-mapa (DS4.1)

## Veredicto del oráculo

La r7 queda implementada y verificada en lo que depende del oráculo. La fixture es real, MAP-03
usa la superficie a-d acreditada, el censo de identidades es obligatorio, E1 observa el registro
externo de efectos y los baratos están cerrados. **No hay commit**: el árbol queda con los tres
ficheros permitidos modificados y `_encargo/` sin trackear.

## Qué está hecho y verificado

1. **Fixture real** (`qa/fixtures/s_mapa_puntos.json`): seis puntos C1..C3/V1..V3 desde
   `seleccion_final.json`; las coordenadas certificadas salen de mis detectores sobre las 256
   muestras y coinciden con las de la selección a <1e-6 px/m. `certifying_capture` diag sobre
   `2ea0556` con sello `f041c0eddb6930af`, `global_luma_range` de la selección, 256 muestras y
   32 órdenes por parche, `diagonal: "a-d"`. P_GROUND real en (6656,25; 2658,75) con su parche de
   16×16 medido; P_BRIDGE/P_ROOF con SurfaceY medido y `world_verified: false`.
2. **MAP-03** contra la superficie a-d, sin intervalo; `missing` de MAP-03 da `exit 2`. Tests
   `test_r7_02`: celda medida de C2 (contacto 0,00027 → PASA; bilineal 0,383 → `missing` en
   `2ea0556`; inverso → FALLA), cuatro V3 honestos con jitter 0,049 m → PASA, P_GROUND Sol 2 →
   PASA.
3. **Censo obligatorio** por multiconjunto, comprobable con `GetID() == 0`. Test `test_r7_03`:
   reemplazo `{101}→{202}` sin censo → `missing`; con censo → FALLA; `0` previo conservado y `0`
   propio desaparecido → PASA; `0` extra → FALLA.
4. **E1** con registro externo de efectos en el test de la extensión real y en
   `test_r7_04`; una variante que crea un segundo objeto con el lease caducado y devuelve
   `error/lease_expired` cae por el registro.
5. **Baratos**: `_b` exactamente en {0,1} antes de la elevación (`1.0000005` → FALLA); paso extra
   y operación fuera de paso → FALLA (1), no INCONCLUSO. Test `test_r7_05`.

## Verificación ejecutada (done-when)

- `py_compile` de los ficheros tocados: sin errores.
- `test_s_mapa_offline.py`: 51 tests, **4 fallos**, todos `test_e2e_*` contra el esqueleto
  (`m1_gate`, `fake_ext_map`, `probe_map_c` y `lease_expired/E1`). El encargo dice «3»; el cuarto
  es el test de E1 sobre la extensión real, que sigue siendo esqueleto (`fake_ext_map.py`,
  `handles` False) y es de los que Muse pone en verde. Los otros 47 pasan, incluidos `test_r7_*`,
  `test_r6_*`, `test_r5_*`, los cuatro mutantes por su check y los acantilados honestos.
- `test_e2e_witness.py`: 10/10 OK. `test_stdlib_only.py`: 1/1 OK.
- `git status`: solo los tres ficheros de `qa/` y `_encargo/`.

## Decisiones que cambian números (documentadas en el RECIBO)

- **P_BRIDGE/P_ROOF**: para que la superficie declarada sea coherente con el SurfaceY medido,
  `road_y_m`/`hit_y_m` se desplazan con el mismo delta que el terreno (elevación relativa
  conservada). Sin eso, `hit_y_m` quedaría por debajo del terreno y P_BRIDGE se rechazaría.
- **V3 real**: la separación a-d/bilineal es <1 mm en el punto certificado (borde de celda), así
  que la regresión de r6 se demuestra sobre la celda medida de C2, que sí tiene 0,383 m de
  separación. Los cuatro V3 honestos siguen pasando.
- **Tests anteriores**: se ajustaron expectativas por la fixture real (V1 y=3,0 y k*=7; V2
  0,414569 en la celda asimétrica; el caso «banda intermedia» de r6 pasa a FALLA; el N24 de C2
  se manifiesta en altura porque el centroide xz de una costa es simétrico). No se aflojó ninguna
  regla.

## Qué queda (no es del oráculo)

- Muse debe implementar `s_mapa_run.py`, `fake_ext_map.py` y `DSBX_QA_X_Map.c`; cuando lo haga,
  los cuatro e2e (incluido el de E1) deberían pasar. El e2e de E1 exige que la extensión real
  exponga el registro externo (`objects`, `spawns_n`, `cleanup_n`, `events`) que ya define la
  referencia `_LeaseMapExt`.
- La partida real con rayo para verificar P_BRIDGE/P_ROOF sigue siendo el límite informado de la
  primera sesión.
