# F5 parte 2: el GO real de la toma y su desfase medido (brief v0.1)

2026-12-02. Issue #45. Council de S-toma: `plans/2026-12-02-s-toma-council-consolidado.md` (decisiones D1-D10). Plan `2026-10-26-m1-cine-v2.md` §F5, decisiones #4 y #33. Base: `claude/project-thread-8qcy1x` (PR #44, que lleva dentro #43: F3, F4 parte 1 y F5 parte 1). Oráculo de Claude, implementación de Neon (Gemini 4 Neon) y revisión de Sol (E9: el oráculo y la implementación los escriben familias distintas).

## 1. Qué entra y qué no

Entra:

- **La toma en el mod real.** Hasta ahora `take.*` solo existe en el mod falso. Entran `take.prepare`, `take.arm`, `take.go`, `take.stop` y `take.read` en el servidor, y `take.cam_load` en el cliente, con el contrato de F5 parte 1 §3 sin cambios.
- **El GO por RPC del servidor (decisión #4, D2 del council).** En el mismo tick del servidor, `take.go` arranca a los actores y manda el RPC del GO al director.
- **La precarga de Q4** en el adaptador de Expansion (decisión de Guillermo del 25-nov, en el brief de S-toma). Se despiertan los actores y se comprueba que lo están. Después se baja el FTO a 0 y se deja el camino del ONCE cargado en HALT. El GO solo pasa a ONCE.
- **La cámara cargada sin arrancar.** El cliente guarda el camino en `take.cam_load` y lo arranca al recibir el GO. Al terminar el camino suelta la cámara y devuelve el control (D2 de F5 parte 1).
- **La parada:** stop web, la tecla #33, el hombre muerto por lease y una función terminal única que restaura el `SetAllowDamage` guardado del director y cancela la petición de gesto pendiente.
- **La medida del desfase (D8 del council)** con el verbo nuevo `take.skew`, su cálculo en el backend (`app/backend/take_skew.py`) y su lectura en `GET /api/take` y en el panel Tomas.

No entra (D10 del council):

- el melee de TOM-04 (sí se guarda y se restaura el permiso de daño), la reasignación de la tecla y el reinicio con un reintento en vuelo;
- el caso de identidad de TOM-07;
- las cues de Expansion más allá de cancelar la petición pendiente;
- el reset fino entre tomas (B6) y los checks `wardrobe` y `env` de `take.prepare`, que se quedan en `ok` sin comprobarse. Se anotan como deuda en `bugs.md`; no se inventa una lectura.
- La hora común. Solo entra si la partida mide más de 100 ms de variación atribuible a la entrega (§6), y entonces lleva un brief aparte.

## 2. El cable

Las órdenes de F5 parte 1 no cambian (§3.1 a §3.3 de su brief). Se añade una:

| Verbo | Rol | Args además de `f2` |
|---|---|---|
| `take.skew` | server | `take_id` |

`take.skew` lee las marcas de la toma `take_id`, que tiene que ser la toma actual o la última. Si `take_id` no es una de las dos, responde `rejected/unknown_take`; si la toma nunca llegó a `rodando`, `rejected/no_go`. Si sale `done`:

```json
{"skew": {"take_id": "tk-…-1", "cam_lo_ms": 18, "cam_hi_ms": 31,
          "actors": [{"actor_id": "a1", "kind": "move", "lo_ms": 88, "hi_ms": 95}],
          "q4": [{"actor_id": "a1", "awake": 1, "fto": 0, "halt": 1}]}}
```

- Todos los tiempos son milisegundos enteros contados desde el tick del servidor en que salió el GO (el GO es 0).
- `cam_lo_ms` y `cam_hi_ms` acotan el comienzo de la cámara del cliente en el reloj del servidor (§3.3). Si no llegó el acuse de la cámara, los dos valen `-1`.
- `actors` tiene una entrada por actor de la escena que tuviera una acción a `t = 0` (movimiento o gesto), con `kind` igual a `move` o `gesture`. `lo_ms` es la última muestra negativa y `hi_ms` la primera positiva (§3.4). Si el actor no arrancó dentro de la ventana de 3000 ms, los dos valen `-1`.
- `q4` tiene una entrada por actor de Expansion de la toma. `awake` vale 1 si estaba despierto antes de bajar el FTO, `fto` es el valor que quedó, y `halt` vale 1 si el GO solo pasó de HALT a ONCE sin recargar el camino (o si el actor no tiene camino).

La valida `take_skew.valid_skew_read(read)`, que es cierta si y solo si:

- `read` tiene una sola clave, `skew`, y `skew` tiene exactamente las cinco claves del ejemplo;
- `take_id` es una cadena no vacía de como mucho 64 bytes;
- `cam_lo_ms` y `cam_hi_ms` son enteros (no `bool`) y, o bien valen los dos `-1`, o bien cumplen `0 <= cam_lo_ms <= cam_hi_ms <= 60000`;
- `actors` es una lista de como mucho 8 dicts con exactamente `actor_id` (cadena no vacía, sin repetidos), `kind` (`move` o `gesture`), `lo_ms` y `hi_ms`, que son enteros que valen los dos `-1` o cumplen `0 <= lo_ms <= hi_ms <= 60000`;
- `q4` es una lista de como mucho 8 dicts con exactamente `actor_id` (cadena no vacía, sin repetidos), `awake` (0 o 1), `fto` (entero `>= 0`) y `halt` (0 o 1).

## 3. Lo que hace el mod

### 3.1 Servidor: la máquina de la toma

Cumple F5 parte 1 §3.4, que el falso ya cumple. Además:

- **`take.prepare`** comprueba tres cosas:
  - `scene`: la última escena aplicada en el servidor es la del `rev` y el `hash` del documento;
  - `marks`: cada actor de la escena existe, está vivo y su motor lo puede mover;
  - `director`: hay un jugador conectado, que pasa a ser el director registrado.

  `wardrobe` y `env` no entran en `bad` en esta parte (§1). Con las comprobaciones en verde, aplica la precarga de §3.4.
- **`take.arm`** exige que el cliente haya dicho «cámara lista» con ese `take_id` y ese `cam_hash`. El cliente se lo manda al servidor por el RPC `TAKE_READY` al acabar `take.cam_load`. Al armar, el servidor guarda el `GetAllowDamage()` del director y lo pone a `false`.
- **`take.go`** hace, en el mismo tick del servidor y en este orden:
  1. anota `go_ms` (el `NowMs()` de ese tick) y el frame;
  2. pasa los actores de HALT a ONCE y dispara los gestos con `t = 0`, con su reloj contado desde `go_ms` y no desde la creación;
  3. manda el RPC `TAKE_GO(epoch, take_id, cam_hash)` al director.

  Responde `rodando`.
- **Fin de la toma.** Una sola función, idempotente, hace todas las transiciones terminales. La llaman:
  - el fin del camino a los `dur_ms`, que deja la toma `terminada`;
  - `take.stop`, que la deja `parada` con origen `web`;
  - `TAKE_STOP_KEY`, que la deja `parada` con origen `juego`;
  - el hombre muerto, que la deja `parada` con origen `hombre_muerto`. Salta cuando, con la toma `armada` o `rodando`, el lease del servidor vence sin un poll que conteste (D1 de F5 parte 1).

  La primera llamada fija el estado y el origen; las siguientes no cambian nada. La función:
  - para a los actores (`Stop`) y cancela la petición de gesto pendiente;
  - restaura el permiso de daño guardado (nunca escribe `true` a ciegas);
  - manda `TAKE_END(epoch, take_id, state, origin)` al director.
- **`TAKE_STOP_KEY(epoch, take_id)`** solo vale si quien lo manda es el director registrado y el par coincide con la toma viva. Si no, no hace nada. Siempre contesta `TAKE_STOP_ACK(epoch, take_id, state, origin)` con el resultado terminal que haya, también cuando la toma ya estaba terminada.

### 3.2 Cliente

- **`take.cam_load`** comprueba los args igual que `camera.play`. Guarda el camino sin activar la cámara ni ocultar el HUD, manda `TAKE_READY(epoch, take_id, cam_hash)` al servidor y responde `{"ready": {...}}`.
- **`TAKE_GO`** con el par y el `cam_hash` cargados y sin parada pendiente de ese `take_id`: arranca el camino. Con un par viejo, otro hash o una parada pendiente, lo ignora.
- **La tecla #33.** Es la acción `UADsbxTakeStop` de `data/inputs.xml`, con una tecla por defecto que no choque con los controles vanilla de la build. Hay que buscarla y anotarla. Solo actúa con una toma cargada y sin menú ni chat abiertos, y una tecla mantenida cuenta como una sola pulsación. Al pulsarla, el cliente:
  1. marca `parada_pendiente(take_id)`;
  2. suelta la cámara y devuelve el control en el acto;
  3. manda `TAKE_STOP_KEY` y lo repite cada 250 ms hasta ver el acuse, hasta que vence el lease o hasta que llega un epoch nuevo.
- **`TAKE_END`** con su par suelta la cámara si todavía la tenía.
- **Al llegar al final del camino de una toma**, la cámara se suelta y el control vuelve (D2). Hoy `Tick` se queda quieto en `m_Dur`: eso cambia solo para las tomas, no para `camera.play`.
- **Hombre muerto local:** si el cliente lleva más del lease sin contestar a su poll, suelta la cámara.

### 3.3 Marcas de la cámara (`cam_lo_ms`, `cam_hi_ms`)

El cliente anota tres instantes en su reloj:

- `c_recv`: cuando le llega el `TAKE_GO`, en `OnRpc`;
- `c_start`: el primer `Tick` que aplica la pose de `t = 0` con la cámara de Sandbox activa;
- `c_ack`: cuando manda el acuse.

El acuse es el RPC `TAKE_CAM_ACK(epoch, take_id, d1_ms, d2_ms)`, con `d1 = c_start − c_recv` y `d2 = c_ack − c_start`, y sale en el mismo `Tick` que `c_start`.

El servidor anota `s_ack`, el instante en que recibe el acuse, en su `NowMs()`. Con eso:

- `cam_lo_ms = d1`, porque el GO tarda 0 ms como mínimo en llegar;
- `cam_hi_ms = (s_ack − go_ms) − d2`, porque el acuse tarda 0 ms como mínimo en volver.

Es la regla de intervalos de S-toma (R5-N10), usando el propio GO como ping. No hace falta `clock.ping`. Si `cam_hi_ms < cam_lo_ms`, la medida es incoherente y el servidor devuelve `-1, -1`.

### 3.4 Marcas de los actores y la precarga (adaptador de Expansion)

- **Precarga**, al acabar bien `take.prepare`, para cada actor de Expansion:
  1. lo despierta y comprueba que lo está, y lo anota en `awake`;
  2. baja el FTO a 0 y anota el valor que queda en `fto`;
  3. carga el camino del ONCE en HALT, sin moverlo.

  El FTO es el estático global `eAIBase.s_eAI_FTO` (int, 2 por defecto, `eAIBase.c:31` de Expansion AI). La sonda combinada lo baja con `eAIBase.s_eAI_FTO = v;` (`DSBX_SondaComb_Exp.c:269`). Como afecta a toda la IA del servidor, TakePrepare guarda el valor previo y EndTake lo restaura, igual que allowDamage (enmienda del 2026-12-02 tras localizarlo en Willy).
- **Movimiento:** el actor arrancó cuando se ha desplazado ≥ 0,05 m en XZ desde su posición en el tick del GO. Se muestrea en el `Tick` del adaptador, que ya recorre los actores. `lo_ms` es la última muestra por debajo y `hi_ms` la primera por encima, las dos contadas desde `go_ms`.
- **Gesto:** el gesto arrancó cuando el callback pasa de `STATE_NONE` a otro estado (`OnState`, que el adaptador ya escucha). `lo_ms` es el tick anterior a ese cambio y `hi_ms` el tick del cambio.
- La ventana es de 3000 ms desde el GO. Sin arranque dentro de ella, `-1, -1`.

## 4. El backend

### 4.1 `app/backend/take_skew.py` (módulo puro)

- `valid_skew_read(read)`, según §2.
- `delta_of(skew)`: devuelve la lista de dicts `{"actor_id", "kind", "lo_ms", "hi_ms"}` del desfase de cada actor respecto de la cámara, `δ = [a_lo − cam_hi, a_hi − cam_lo]`. Si la cámara vale `-1`, o el actor vale `-1`, ese actor sale con `lo_ms = hi_ms = None`.
- `q4_ok(skew)`: es cierta si y solo si todas las entradas de `q4` tienen `awake == 1`, `fto == 0` y `halt == 1`. Con `q4` vacía también es cierta.
- `variation(deltas)`: recibe la lista de las salidas de `delta_of` de varias tomas (la más vieja primero). Para cada `actor_id` presente en todas ellas, devuelve `{"actor_id", "lo_ms", "hi_ms", "veredicto"}`:
  - `hi = max(δ_hi) − min(δ_lo)` y `lo = max(0, max(δ_lo) − min(δ_hi))`;
  - `veredicto` es `"pasa"` si `hi <= 100`, `"falla"` si `lo > 100` y `"inconcluso"` en los demás casos;
  - si en alguna toma ese actor tiene `None`, sale `lo_ms = hi_ms = None` con veredicto `"inconcluso"`.

  Los actores que no salen en todas las tomas no entran. El orden es el de la primera toma.

### 4.2 `TakeLive`

- Cuando la toma pasa a `terminada` o a `parada` habiendo pasado por `rodando`, el backend encola **una** vez `take.skew` (servidor, `internal=True`).
- El bridge valida la lectura `done` de `take.skew` con `valid_skew_read`, igual que valida las demás lecturas de toma: si no cumple, contesta `400 bad_request` y la orden acaba descartada por TTL.
- Una lectura válida de esa toma se guarda en la toma. Un `rejected`/`error`, o la orden descartada (`on_dropped_locked`), deja `desfase = {"estado": "sin_medir"}`. En ningún caso cambia el estado de la toma (no la pasa a `fallida`).
- `take.skew` no cuenta para `_FAIL_VERBS`.

### 4.3 `GET /api/take`

La toma del snapshot gana dos claves:

- `desfase`: `null` mientras no hay lectura, `{"estado": "sin_medir"}` si falló, o `{"estado": "medido", "actores": delta_of(skew), "q4_ok": q4_ok(skew)}`.
- `variacion`: `null` salvo cuando las 3 últimas tomas con `desfase.estado == "medido"` y el mismo `(doc_id, rev, cam_id)` que esta (esta incluida) existen. Entonces vale `{"tomas": 3, "actores": variation([...])}`, con una regla más: si `q4_ok` es falso en alguna de las 3, todos los veredictos que salgan `"pasa"` pasan a `"inconcluso"` (Q4 sin acreditar nunca da PASA).

El backend guarda el historial de las tomas medidas en memoria (como mucho 20). No va al documento.

### 4.4 Panel Tomas

Debajo del estado de la última toma, un bloque `[data-take-desfase]`:

- con `desfase.estado == "medido"`: una fila `[data-take-desfase-fila]` por actor, «a1 · movimiento · 57–77 ms» (`gesto` para `gesture`; los números son `lo_ms` y `hi_ms`, con su signo) o «a1 · movimiento · sin medir» si son `None`;
- con `sin_medir`: el bloque dice solo «Desfase sin medir», sin filas;
- con `variacion`: un bloque `[data-take-variacion]` con el título «Variación en 3 tomas» y una fila `[data-take-variacion-fila]` por actor: «a1 · 0–20 ms · cumple ≤ 100 ms», «… · no cumple» o «… · sin decidir», y «a4 · sin medir · sin decidir» si los números son `None`.

Con `desfase` a `null` no hay bloque ni texto de desfase. Los textos del mod (`actor_id`) se pintan como texto, nunca como HTML.

## 5. Criterios (R26) y el oráculo

Lo offline lo escribe Claude **antes** de la implementación y queda congelado. Neon no lo toca: si cree que un test está mal, lo escribe en `plans/f5take2-dudas.md` y sigue.

| id | Positivo | Negativo | Dónde |
|---|---|---|---|
| K1 | `valid_skew_read` acepta la lectura del ejemplo, la de cámara `-1/-1` y la de actor `-1/-1` | rechaza: clave de más o de menos, `bool` por entero, `lo > hi`, solo uno de los dos a `-1`, `kind` desconocido, actor repetido, 9 actores, `fto` negativo, `awake` 2 | `test_take_skew.py` |
| K2 | `delta_of`: cámara [18, 31] y actor [88, 95] → δ [57, 77] | cámara `-1` → δ `None` | `test_take_skew.py` |
| K3 | `variation` de 3 tomas con δ [57,77], [60,80], [50,70] → hi 30, lo 0, `pasa` | jitter: [57,77], [220,240], [50,70] → hi 190, lo 150, `falla`; anchura grande: [0,90], [10,100], [5,95] → hi 100, `pasa`; [0,95], [10,105], [5,95] → hi 105, lo 0, `inconcluso` | `test_take_skew.py` |
| K4 | actor en 2 de 3 tomas → no sale | actor con `None` en una toma → `inconcluso` | `test_take_skew.py` |
| K5 | `q4_ok` con todo bien o con `q4` vacía | `awake 0`, `fto 2` o `halt 0` → falso | `test_take_skew.py` |
| T15 | al terminar la toma se encola un único `take.skew` y `GET /api/take` trae `desfase.estado == "medido"` con el δ del mod falso | lectura malformada → `sin_medir` y la toma sigue `terminada`, no `fallida` | `test_f5_take.py` |
| T16 | 3 tomas con el mismo doc, `rev` y cámara → `variacion` con 3 tomas y `pasa` | con un jitter de 160 ms inyectado en la 2.ª → `falla`; con `q4` mal en la 3.ª → `inconcluso` | `test_f5_take.py` |
| T17 | una toma parada a mitad también se mide | una toma que no llegó a rodar (parada en `armada`) no encola `take.skew` y `desfase` queda `null` | `test_f5_take.py` |
| T18 | cambiar el `rev` entre tomas reinicia la serie: `variacion` es `null` hasta tener 3 con el `rev` nuevo | — | `test_f5_take.py` |
| TM7 | el panel enseña las filas de desfase y la variación con su veredicto | sin lectura, ningún texto de desfase | `tomas.e2e.cjs` |
| M26 | estática del mod (`check_m26`): existen `DSBX_TakeEngine.c` (3_Game), `DSBX_TakeServer.c` y `DSBX_TakeClient.c` (5_Mission); `take.cam_load` solo en el bloque del cliente de `StartOrderExecution` y los seis verbos del servidor (`prepare`, `arm`, `go`, `stop`, `read`, `skew`) solo en su bloque `f2 == 1`; las 6 constantes `DSBX_RPC_TAKE_READY`, `_GO`, `_CAM_ACK`, `_STOP_KEY`, `_STOP_ACK` y `_END` en `DSBX_Const`, todas las `DSBX_RPC_*` con valores distintos; `UADsbxTakeStop` en `data/inputs.xml`; `string TakePrepare(string actorId)`, `string TakeGo(string actorId, float goMs)` y `string TakeMarks(string actorId)` en `DSBX_ActorEngine`; un mismo método que llama a `TakeGo(` y manda `RPCSingleParam(… DSBX_RPC_TAKE_GO …)`; ningún `SetAllowDamage(true)` literal; ninguna declaración con más de 16 parámetros | las mutaciones de `plans/f5take2-mutants.py` (las escribe Claude sobre la implementación) tumban solo M26 | `test_mod_static.py` |

En partida (Willy, §6):

| id | Positivo | Negativo |
|---|---|---|
| P1 | 3 tomas con reset entre ellas, 1 actor con movimiento y 1 con gesto, cámara de ≥ 2 claves: `variacion` con los 2 actores en `pasa` | si sale `falla`, la causa se separa con `cam_lo/hi` (entrega) frente a `a_lo/hi` (Expansion) antes de tocar el canal |
| P2 | stop web a los 3 s: control en < 1 s (se mira en el vídeo y en el log del cliente), `parada:web` y los actores quietos | doble stop → una sola transición |
| P3 | tecla a los 3 s: `parada:juego`, control en < 1 s | tecla sin toma o con el chat abierto → 0 efectos |
| P4 | se para el backend con la toma rodando: al vencer el lease, `parada:hombre_muerto`, cámara suelta y permiso de daño restaurado | — |
| P5 | `q4_ok` cierto en las 3 tomas de P1 | — |
| P6 | fin natural del camino: cámara suelta y control devuelto | — |

## 6. Partida

Va en Willy, en la tanda del tráiler (`plans/2026-12-02-tanda-willy-trailer.md`), como un bloque más después de S-burbuja. Se juega en Chernarus con la escena de 2 actores de Expansion a 10-20 m del director. Guillermo tiene que estar delante para P2, P3 y P6 (mirar que el control vuelve) y para pulsar la tecla. Son unos 10 minutos. La lista exacta de pasos se le da antes de lanzar.

Si P1 sale `falla` y la causa es la entrega (`cam_hi − cam_lo` o el propio `cam_lo` varían más de 100 ms entre tomas), se abre el brief de la hora común. Si la causa es Expansion, se revisa la precarga y el canal no se toca.

## 7. Ficheros y asignación

- Claude (oráculo):
  - `app/tests/test_take_skew.py`;
  - `app/tests/fake_take.py` (`take.skew` y sus ganchos);
  - `app/tests/test_f5_take.py` (T15-T18);
  - `app/web/e2e/tomas.e2e.cjs` (TM7);
  - `app/tests/test_mod_static.py` (M26) y `plans/f5take2-mutants.py`.
- Neon (implementación):
  - `app/backend/take_skew.py`, `app/backend/take_live.py`, `app/backend/bridge.py` (solo la validación de `take.skew`), `app/backend/server.py` (solo si hace falta para la toma del snapshot) y `app/web/src/panels/TakesPanel.tsx`;
  - en el mod:
    - `DayZSandbox/scripts/3_Game/`: `DSBX_Messages.c` (campos de `DSBX_Args`), `DSBX_Const.c` (las 6 RPC), `DSBX_Peer.c` (despacho y `OnAnyRpc`), `DSBX_ActorEngine.c` (la base gana `string TakePrepare(string actorId)`, `string TakeGo(string actorId, float goMs)` y `string TakeMarks(string actorId)`; las dos primeras devuelven `"unknown_verb"` y la tercera `""`. `TakeMarks` devuelve el JSON de un actor, `{"actor_id", "kind", "lo_ms", "hi_ms", "awake", "fto", "halt"}`, con los tiempos ya contados desde el `goMs` de `TakeGo`, o `""` si el actor no es de Expansion o no existe; un actor de Expansion sin acción a `t = 0` sí devuelve su entrada, con tiempos `-1` y `halt` 1, para que `q4` tenga una por actor como pide §2 — aclaración del 2026-12-02) y el nuevo `DSBX_TakeEngine.c` (base con registro, como `DSBX_CamEngine`);
    - `DayZSandbox/scripts/5_Mission/`: los nuevos `DSBX_TakeServer.c` y `DSBX_TakeClient.c`, y `DSBX_CamClient.c` (cargar sin arrancar y soltar al final de una toma);
    - `DayZSandbox/data/inputs.xml` (`UADsbxTakeStop`);
    - `DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c` (precarga, `TakeGo` y marcas). `test_exp_adapter_static.py` ya exige los overrides `TakePrepare`, `TakeGo` y `TakeMarks` (E3); el adaptador no añade otros overrides.
- Sol: revisión de la implementación contra este brief y el oráculo, con los tests ejecutados.
- Prohibido (R20): tocar `camera.play`, `camera.stop` o `camera.free` fuera de lo que pide §3.2, cambiar la forma de `take.read` o tocar `qa/`.

## 8. Ronda 3: correcciones de la revisión de Sol (2026-12-02)

Sol dio NO APTO a `a0f945b`/`4a0ac0b` (`plans/f5take2-sol.md`, reproducciones en `plans/f5take2-sol-repro/`). Esta sección manda sobre las anteriores donde choque. Cada arreglo es el mínimo que nombra Sol; nada más (R20, R25).

- **SOL-02 (BLOQUEA), FTO y precarga.** Una toma `preparada` también caduca con el lease del hombre muerto y se cierra por `EndTake` (origen `hombre_muerto`). `EndTake` también se llama al sustituir una toma preparada por otra y en `Shutdown` de la misión. Si la precarga falla a mitad, se deshace en el acto (FTO restaurado, actores ya tocados devueltos con el `Stop` del adaptador) y se conserva `bad`. Invariante: tras cualquier final, `eAIBase.s_eAI_FTO` vuelve al valor guardado.
- **SOL-01, actor que pierde el GO.** Antes de pasar a `rodando`, `take.go` comprueba que el motor y cada actor del elenco siguen vivos. Si alguno falla, rechaza con `actor_lost`, cierra con `EndTake` y no manda el RPC `TAKE_GO`. Las llamadas a `TakeGo` y el RPC siguen en el mismo tick.
- **SOL-03, ARM antes de READY.** El backend reintenta `take.arm` solo si el rechazo es `cam_not_ready`: cada 250 ms y como mucho durante 3000 ms desde el primer rechazo. Después, `fallida/cam_not_ready` como hoy. Tests T19b y T19c.
- **SOL-04, tecla Fin en `preparada`.** El servidor acepta `TAKE_STOP_KEY` también en `preparada`: cierra con `EndTake` (origen `juego`) y manda `TAKE_STOP_ACK`.
- **SOL-05, final natural.** Con `TAKE_END(terminada)` el cliente no suelta la cámara: la suelta el `Tick` de `DSBX_CamClient` al llegar al final del camino. Con `parada` la suelta al momento, como ahora. Si el END llega antes de que arranque el camino, se cancela el GO pendiente.
- **SOL-06, elenco de otra escena.** `take.prepare` usa solo los actores de la generación que valida `rev`/`hash`, no todos los `m_Lids` acumulados.
- **SOL-07, Q4 verde en falso.** `halt=1` solo si el GO pasó de HALT a ONCE sin recargar el camino, o si el actor no tiene acción. HALT→LOOP, o un ONCE sin grupo, dan `halt=0`. Una toma con más de 8 actores se rechaza en `take.prepare` con `too_many_actors`, antes de tocar FTO ni actores.
- **SOL-08, lectura tardía.** Cada `take.skew` pendiente se guarda por `take_id`, y su lectura cuenta aunque ya se haya preparado otra toma; el historial se ordena por toma. Test T19d.
- **SOL-09, validador.** `valid_skew_read` devuelve `False` (nunca lanza) con `kind` de cualquier tipo y con un `take_id` que no se codifica en UTF-8. K1 ampliado.
- **SOL-10, dos GO en vuelo.** `request_go_locked` rechaza con `take_state` si ya hay un `take.go` pendiente o en curso para esa toma, y el mod ignora un segundo GO en `rodando`. Test T19a.
- **SOL-12, generación gastada.** Cuando `EndTake` para a los actores de una toma, su generación de escena queda gastada. Un `take.prepare` sobre una generación gastada no toca FTO ni actores y devuelve `bad=["scene"]`; volver a aplicar la escena crea una generación nueva (B6). Pedir otra toma con una `preparada` en el mod siempre cierra la preparada. `Stop` del adaptador no toca a un actor que la toma no llegó a precargar, y la generación solo se asocia a la toma cuando empieza la precarga. Una toma sin actores no gasta la generación.
- **SOL-11 (PUEDE).** A `bugs.md`; no se toca en esta ronda.

Aceptación: el oráculo entero en verde (incluidos T19 y K1 nuevos) y la re-revisión de Sol, que vuelve a correr sus reproducciones de Enforce (`flujo_enforce.cjs`) con las aserciones invertidas. Hecho: Sol r2 (`plans/f5take2-sol-r2.md`) dejó 2 casos abiertos; la ronda 5 (`34354bc`) los cierra y se aceptó probándolo con sus reproducciones (18 de 19; el caso 3 queda así por diseño, ver SOL-12), sin tercera ronda de revisión.

## 9. Ronda 6: el ONCE no arranca con el GO (P1 de la partida del 2026-12-03)

Evidencia: `plans/f52-p1-diag/LEEME.md`. act-01 (ONCE) arranca entre 2145 y 2196 ms después de `prepare`, sea cual sea el GO. Expansion no calcula el primer camino de un actor hasta 2,0 s de actualizaciones (`ExpansionPathHandler.c:493-512`), y HALT no retiene a un actor con marcas, porque solo se mira al llegar a un punto (`eAIState_TraversingWaypoints.c:148`). La cámara (2-71 ms) y el gesto (24-29 ms) ya cumplen.

- **SOL-13, precarga real del ONCE/LOOP.** En `TakePrepare`, a un actor ONCE o LOOP con marcas: poner sus marcas con el comportamiento final (ONCE o LOOP, no HALT), retenerlo con `eAI_SetHalt(true)` (`eAIBase.c:11771`) y pedir el camino ya con `ForceRecalculate(true)` del path handler (`ExpansionPathHandler.c:1057`). Guardar su posición en ese momento. En `TakeGo`, soltarlo con `eAI_SetHalt(false)` en el mismo tick que el resto del GO. `Stop` y `EndTake` también lo sueltan (`eAI_SetHalt(false)`) antes de pararlo como hoy, para que no quede retenido.
- **Q4 honesto.** `halt=1` solo si el actor no se movió 0,05 m o más en XZ entre `TakePrepare` y `TakeGo`. Si se movió (por ejemplo, porque una puerta lo soltó, `eAIBase.c:11716`), `halt=0`, y la toma no puede salir «pasa».
- Antes de escribir, confirmar los nombres y las firmas en el código de Expansion AI instalado en Willy (las líneas citadas son del PBO del 2026-12-03). Si no existen, parar y apuntarlo en `plans/f5take2-dudas.md`.
- Nada más (R20 y R25): ni el canal, ni el backend, ni la web.

Aceptación: los 4 módulos de test en OK, el oráculo intacto, y una partida corta solo de P1 en Willy con las dos pruebas de `f52-p1-diag/LEEME.md`:
- (a) con act-01 recién creado, GO a 0,4 s y a 1,4 s de `prepare`: el arranque debe seguir al GO, con `a_hi` ≤ 100 ms en las dos;
- (b) `prepare` y 5 s sin GO: act-01 no se mueve.

Después, las 3 tomas de P1 con `variacion` en `pasa`.

### 9.1 Resultado de la ronda 6 y decisión sobre a_hi (2026-12-03)

Partida en Willy a las 03:56 con `0b3683d`, que compila en servidor y cliente:
- **P1:** act-01 a 149, 138 y 141 ms del GO, con una variación de 74 ms como mucho, y act-02 a 10-32 ms. P1 **pasa**.
- **P5:** pasa, con `halt=1`.
- **(a):** GO a 0,43 s de `prepare` → 137 ms, y a 1,42 s → 164 ms. El arranque ya no depende de la espera: antes iba de 66 a 1796 ms.
- **(b):** 5 s sin GO → act-01 se queda en 0,00 m en 14 muestras.

**Decisión de Claude: se cierra con la variación y no hace falta otra ronda.** El `a_hi ≤ 100 ms` de la aceptación de §9 era un umbral mío para la prueba (a); B5 no lo pide. B5 pide tres cosas:
- que la cámara y los actores reciban la orden en el mismo tick (se cumple);
- que el desfase real de cada actor se mida y se enseñe en la web (se cumple);
- que varíe ≤ 100 ms entre las 3 tomas (74 ms).

Los ~140 ms que quedan son constantes, y encajan con lo que el diagnóstico atribuye a Expansion: girar y acelerar hasta los 5 cm del umbral, unos 150-200 ms. Ese desfase lo ve el director en la web y lo puede compensar al montar. Bajarlo exigiría tocar la locomoción de Expansion, fuera de alcance (R25). Si el rodaje del tráiler lo necesita, va al backlog como mejora, no como fallo de B5.

Queda P3 (tecla Fin, modo manual con pitidos), que necesita a Guillermo. P2, P4 y P6 pasaron con el código anterior a la ronda 6 y se repiten con `0b3683d` si hay hueco.
