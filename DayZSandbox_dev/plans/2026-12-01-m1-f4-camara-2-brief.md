# F4 parte 2: cámara libre en el juego y claves desde la pose del juego (brief v0.1)

2026-12-01. Plan `2026-10-26-m1-cine-v2.md` §F4, decisión #17 y Q2 («mover, mirar, velocidad y guardar pose, sin cámara editorial completa»), criterio B1 del spec. Sale ahora porque es el hueco T1 del plan del trailer de NexoBases: sin ella, cada plano se encuadra escribiendo coordenadas en la web. Se apoya en F4 parte 1 y F4-web, que viajan en el PR #43 (`claude/project-thread-4kox2b`); se implementa encima de esa rama cuando #43 entre en main. Oráculo de Claude, implementación por lanes (E9). Depende de S-burbuja (`2026-12-01-s-burbuja-brief.md`) solo para D6.

## 1. Qué entra y qué no

Entra:

- Un verbo de cliente nuevo, `camera.free`: activa una cámara libre que el creador mueve con teclado y ratón dentro del juego.
- Una tecla dentro del juego, «Marcar pose», que guarda la pose actual en una lista del cliente (hasta 32). `camera.read` devuelve esa lista.
- La lectura de cámara gana el modo, la altura del suelo bajo la cámara y las marcas.
- En la web: «Cámara libre en el juego», «Añadir clave con la pose del juego», «Usar la pose del juego» en cada clave y la lista de poses marcadas.

No entra: seguir objetos (#4, M2), temblor de cámara en mano, generador de órbitas (T10 del trailer), atajos reasignables desde la web (D4 del spec, va con F6), el enfoque desde la cámara libre (se edita en la web) y roll.

## 2. Decisiones de este brief (reversibles)

- **D1. Controles propios del mod** en `DayZSandbox/data/inputs.xml`, enlazado desde `CfgMods` con `inputs`: `UADsbxFcForward`, `UADsbxFcBack`, `UADsbxFcLeft`, `UADsbxFcRight`, `UADsbxFcUp`, `UADsbxFcDown`, `UADsbxFcFaster`, `UADsbxFcSlower`, `UADsbxFcZoomIn`, `UADsbxFcZoomOut`, `UADsbxFcMark` y `UADsbxFcExit`. Por defecto: W, S, A, D, E, Q, rueda arriba, rueda abajo, `+`, `-`, Espacio y Retroceso. El ratón mira. El jugador sigue con `PlayerControlDisable(INPUT_EXCLUDE_ALL)` como en la parte 1. `[verify]`: que esas acciones propias se sigan leyendo con el jugador excluido; si no, la §6 lo detecta (FC2) y la salida es leer las teclas con `KeyState`.
- **D2. Movimiento en el plano horizontal**: adelante y los lados no cambian la altura aunque la cámara mire hacia abajo; Q y E suben y bajan. Así un aéreo no se hunde al mirar al suelo. Velocidad base 5 m/s, multiplicada por 2^n con n en [-3, 6] (de 0,6 a 320 m/s).
- **D3. FOV con zoom**: pasos de 2°, entre 10° y 120°.
- **D4. Dónde empieza**: si hay una cámara del estudio activa, en su pose; si no, en la de la cámara del jugador (`GetCurrentCameraPosition` y su dirección), con el FOV actual.
- **D5. Las marcas viven en el cliente** y no mandan nada por su cuenta: la web las ve al leer la cámara. Es el camino que ya existe (órdenes y resultados) y no abre un canal del cliente al backend. Hasta 32; la 33 tira la más vieja. `mark_seq` cuenta todas las marcas de la sesión para que la web sepa cuáles son nuevas.
- **D6. Burbuja de red** (según S-burbuja): si gana H1, la cámara libre y `camera.play` llaman a `GetGame().UpdateSpectatorPosition(posCámara)` cada 0,5 s mientras están activas y, al soltarla, una vez con la posición del jugador. Si gana H0, no se añade nada. Si gana H2 o H3, se reabre este punto. **Resuelto 2026-12-03: gana H2** (S-burbuja §6): no se añade código; la burbuja se amplía en el servidor con `networkRangeFar` y `networkRangeDistantEffect` a 6000 en `serverDZ.cfg`, y se ve todo hasta 5 km en < 0,1 s.
- **D7. `y` de una clave sigue siendo altura sobre el terreno** (D1 de la parte 1). Por eso la lectura trae `ground_mm` = `SurfaceY(x, z)` bajo la cámara, y la web guarda `y = (y_abs − ground) / 1000`.
- **D8. Rodar sigue siendo de la persona**: `camera.free` solo con la credencial humana, como `play` y `stop`.

Nada de esto copia código de `DayZSpectator` ni de otros mods (F1 del spec): esa clase es solo el referente de que el patrón existe.

## 3. El cable

- `camera.free`, args `{"f2": 1}`.
- La lectura de las tres órdenes de la parte 1 y de `camera.free` pasa a ser:

```json
{"cam": {"active": 1, "playing": 0, "mode": "free", "cam_id": "", "t_ms": 0, "dur_ms": 0,
         "pose": [6154000, 152300, 7610000, 28000, -35000, 50000],
         "ground_mm": 148100,
         "mark_seq": 3,
         "marks": [[1, 6154000, 152300, 7610000, 28000, -35000, 50000, 148100]]}}
```

- `mode` es `""`, `"path"` o `"free"`. Cada marca es `[seq, x_mm, y_mm, z_mm, yaw_mdeg, pitch_mdeg, fov_mdeg, ground_mm]`, con `y_mm` absoluta.
- `valid_cam_read` añade a las reglas de la parte 1:
  - `cam` tiene exactamente nueve claves: las seis de antes más `mode`, `ground_mm`, `mark_seq` y `marks`;
  - `mode == ""` si y solo si `active == 0`; `mode == "free"` exige `playing == 0` y `cam_id == ""`; `mode == "path"` exige `cam_id != ""`;
  - `ground_mm` y `mark_seq` son enteros (no `bool`); con `active == 0`, `ground_mm == 0`;
  - `marks` es una lista de como mucho 32 listas de 8 enteros; sus `seq` crecen estrictamente, el último es `<= mark_seq`, y cada pose cumple los rangos de una pose activa;
  - las marcas se conservan con `active == 0` (soltar la cámara no las borra).

## 4. El mod

### 4.1 3_Game

- `DSBX_CamEngine` gana `string Free()`, que en la base devuelve `"unknown_verb"`.
- La rama del cliente de `StartOrderExecution` despacha `camera.free` igual que `camera.play`.
- `DSBX_Const.CAM_MAX_MARKS = 32`, `CAM_FREE_SPEED = 5.0`, `CAM_FREE_POW_MIN = -3`, `CAM_FREE_POW_MAX = 6`, `CAM_FOV_STEP = 2.0`, `CAM_FOV_MIN = 10.0`, `CAM_FOV_MAX = 120.0`.

### 4.2 5_Mission

- `DSBX_CamClient.Free()`: con un camino sonando devuelve `"busy"`. Si no, crea o reutiliza la `staticcamera` en la pose de D4, guarda y oculta el HUD y corta el control como `Play` (si no lo estaban ya), y pasa a `mode = "free"`.
- `Tick(timeslice)` en modo libre lee los controles de D1 y aplica D2 y D3. El pitch se queda en [-89°, 89°]. La cámara nunca baja de 0,3 m sobre `SurfaceY`.
- «Marcar pose» (`LocalPress`) añade la pose actual a las marcas (D5) y enseña 1,5 s un texto pequeño «Pose N marcada»; es el único texto en pantalla, y no sale en la toma porque solo existe en modo libre.
- «Salir» equivale a `Stop()`.
- `Play()` desde modo libre vale: sustituye la cámara libre por el camino.
- `ReadJson()` construye la forma de §3.
- D6 según el resultado de S-burbuja.
- `config.cpp` enlaza `inputs.xml` con `inputs = "DayZSandbox/data/inputs.xml";` dentro de `class DayZSandbox` de `CfgMods`; cada acción va como `<input name="UADsbxFc…">` en `inputs.xml`. El árbol de M1 gana `data/inputs.xml` (y `DSBX_Env.c` por el brief de ambiente: M1 se pone verde cuando entran los dos). El PBO se empaqueta con `-packonly`, así que el `.xml` entra sin tocar `include.lst`; la comparación del PBO con HEAD lo confirma en Willy.

## 5. El backend y la web

### 5.1 Backend

- `POST /api/camera/free {}`, solo la persona: `200 {"ok": true, "op_id"}`, con los mismos errores que `stop` (`403`, `409 scene_unsupported`, `409 client_not_in_game`, `409 camera_busy`).
- `GET /api/camera` devuelve la lectura nueva tal cual.

### 5.2 Web (panel Cámaras y Propiedades de F4-web)

- `#cam-free`, «Cámara libre en el juego»: manda `POST /api/camera/free {}`. El estado del juego (`[data-cam-juego]`) gana un caso antes de «Quieta en…»: con `mode == "free"` dice «Cámara libre en el juego». La velocidad no viaja en la lectura y no se enseña.
- `[data-section="marcas"]`, «Poses marcadas en el juego»: una fila `[data-mark="seq"]` por marca, la más nueva arriba, con «x, z · altura h m · FOV f°» (metros enteros para x y z, altura con un decimal y coma, FOV entero: «6154, 7610 · altura 4,2 m · FOV 50°») y un botón `[data-mark-add="seq"]`, «Añadir a la cámara seleccionada» (desactivado sin cámara seleccionada). Añade la marca como clave nueva al final con `t` = último `t` + 1 y `focus` de la última clave. Las marcas con `seq` mayor que el mayor visto en la primera lectura de la página se resaltan con `data-mark-new="true"`.
- En Propiedades de una cámara:
  - `#cam-key-from-game`, «Añadir clave con la pose del juego»: manda `POST /api/camera/read {}`, espera una lectura con `age_ms` < 2 000 y `active == 1`, y añade la pose como en las marcas. Sin cámara del estudio activa, dice «Activa la cámara libre primero» y no cambia nada.
  - `[data-key-take="k"]`, «Usar la pose del juego»: igual, pero sustituye la pose de la clave `k` y conserva su `t` y su `focus`.
- Las claves nuevas se escriben con `camera.set {keys}` y la lease de `keys`, como en F4-web. La conversión de D7 se hace en la web.

## 6. Pruebas

Oráculo de Claude, congelado, en rojo antes de implementar por la razón correcta.

- `app/tests/fake_camera.py`: modo libre sin movimiento (la pose de D4 es la de la clave 0 de la última cámara o una pose fija de la fixture), `ground_mm` fijo por fixture y un gancho `mark()` que añade la pose actual a las marcas.
- `app/tests/test_f4_camera.py`:
  - **K16** `free`: orden `camera.free` al peer `client`; `GET` da `mode "free"`, `playing 0`, `cam_id ""`.
  - **K17** credenciales: la IA recibe 403 en `free` sin encolar.
  - **K18** `free` con un camino sonando: `rejected/busy` y el camino sigue.
  - **K19** `play` desde modo libre: `mode "path"`.
  - **K20** marcas: tres `mark()` dan `mark_seq 3` y tres marcas; 33 dan 32 y la más vieja fuera; `stop` las conserva.
  - **K21** `409 client_not_in_game` y `409 camera_busy` en `free`, sin encolar.
  - **V2** `valid_cam_read`: una lectura válida por modo y una inválida por cada regla nueva de §3.
- `app/web/e2e/camaras.e2e.cjs`:
  - **CM9** «Cámara libre en el juego» manda `free` y el estado dice «Cámara libre en el juego».
  - **CM10** una marca nueva aparece arriba y resaltada; «Añadir a la cámara seleccionada» manda un `camera.set` con la clave al final, `t` + 1 e `y` = (y_abs − ground) / 1000.
  - **CM11** «Añadir clave con la pose del juego» con lectura fresca añade la clave; con `active 0` enseña «Activa la cámara libre primero» y no manda nada.
  - **CM12** «Usar la pose del juego» en la clave 2 conserva su `t` y su `focus`.
  - **CM13** sin cámara seleccionada, los botones de marcas están desactivados.
- `app/tests/test_mod_static.py`, regla **M24** (renombrada de M22 al fusionar #43, que ya usa M22 y M23): `inputs.xml` existe, declara las doce acciones de D1 y `config.cpp` lo enlaza; `DSBX_CamClient` tiene `Free(`, `UADsbxFcMark`, `UADsbxFcExit`, `SurfaceY(` y las constantes de §4.1 por nombre; sigue sin `FreeDebugCamera` ni `InterpolateTo`. Su X: cada mutación tumba solo M24. La lectura de la parte 1 cambia de forma: `ZERO_CAM` y V1 de `test_f4_camera.py` se actualizan a las nueve claves y el falso (`fake_camera.py`) ya la produce.
- Mutaciones después de implementar (`plans/f4cam2-mutants.py`).

Gate: el offline entero de `reference-cloud-gate-m1`, en la nube.

### 6.1 Medida en partida (en la tanda agrupada con S-cam, §7 de la parte 1 y S-burbuja)

- **FC1 (B1).** Cámara libre, mover 50 m, «Marcar pose», mover 200 m, añadir la marca como cámara de una clave y reproducirla: pose leída a < 0,05 m y < 0,5° de la marca.
- **FC2.** Con la cámara libre moviéndose 20 s con W, A, S, D, Q y E, el cuerpo del jugador no se mueve más de 0,1 m (D1 funciona).
- **FC3.** Mirar al suelo y pulsar W: la altura no cambia más de 0,05 m (D2).
- **FC4.** Velocidad: 10 pulsaciones de «más rápido» dejan el multiplicador en 2^6, y 10 de «más lento» en 2^-3.
- **FC5.** HUD y barra rápida ocultos en modo libre salvo el aviso de marca; «Salir» devuelve el control en < 1 s con el HUD de antes.
- Negativos: `free` con un camino sonando da `busy` sin efecto; con `INPUT_EXCLUDE_ALL` quitado a propósito (mutante de partida), FC2 falla.

## 7. Lanes

- **Lane A, Enforce** (Grok si tiene saldo; si no, Claude): §4. Ficheros: `DayZSandbox/config.cpp`, `DayZSandbox/data/inputs.xml` (nuevo), `scripts/3_Game/DSBX_CamEngine.c`, `DSBX_Const.c`, `DSBX_Peer.c`, `scripts/5_Mission/DSBX_CamClient.c`.
- **Lane B, Python y web** (Grok o Gemini, en paralelo): §5. Ficheros: `app/backend/camera_live.py`, `app/backend/server.py`, `app/web/` (panel Cámaras y Propiedades).
- R25 y R20: nada fuera de esas listas; lo raro de alrededor va a `bugs.md`. Revisión: lo que se puede probar se prueba (gate, mutantes y §6.1); revisión adversarial solo de lo que no.

## 8. Resultado

2026-12-02: implementado por Grok (lanes A 1f34594 y B 388f0a5), D6 en H0 hasta S-burbuja. Arreglo del oráculo de Claude: M24 busca `inputs` dentro de `CfgMods`. Puerta en la nube verde; mutantes T11-T16 6/6 en `plans/trailer-tools-mutants.py`. Dudas de la lane A en `trailer-tools-dudas-a.md` (ratón 0,15°/px, aviso con TextWidget sin .layout, kAdd y kSubtract). Falta la tanda en partida (`2026-12-02-tanda-willy-trailer.md`, bloques 2-4).

2026-12-03: **FC1-FC5 y `neg_busy` pasan en partida**; los números, en el §Resultado de la tanda.
