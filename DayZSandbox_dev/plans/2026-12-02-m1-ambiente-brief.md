# Ambiente al juego: hora, clima, viento y nieve (brief v0.1)

2026-12-02. Criterio B7 del spec, adelantado como verbo propio porque el trailer de NexoBases lo necesita y no depende de la toma (S-toma FALLA; consolidado del council `trailer-council/consolidado-v0.1.md`, K2 y K3). La receta del mod sale de la sonda S-tiempo, que pasó en partida (`qa/probe/DayZSandbox_QA/scripts/5_Mission/DSBX_QA_X_Env.c` en `claude/m1-integracion`, impl 162c1ee, oráculo 08d7c94): es código nuestro y se porta sin el aparato de fallos inyectados. Oráculo de Claude, implementación por lanes (E9). F5 parte 2 usará estos verbos para el chequeo `env` de la toma.

## 1. Qué entra y qué no

Entra:

- `ambiente.nieve`, opcional, número en [0, 1]. Si el documento no la trae, el Studio no toca la nevada del servidor (K3: no pelear con la estación de NexoBases).
- Dos verbos de servidor: `env.apply` (aplica fecha, hora, nubes, niebla, lluvia, viento y, si viene, nieve, con el clima congelado) y `env.read` (lee lo actual).
- Backend `env_live.py` con `POST /api/env/apply`, `POST /api/env/read` y `GET /api/env`, y un juez que compara lo leído con lo pedido (tolerancias de B7).
- Web: campo «Nieve» en el inspector de Ambiente y botón «Llevar el ambiente al juego» con su estado.

No entra: aplicar el ambiente al arrancar una toma (F5 parte 2), descongelar el clima o volver al clima del servidor, multiplicador de tiempo, tormentas y rayos, niebla volumétrica, y la fachada MCP (la IA no aplica, I4; sí puede editar `nieve` porque es documento).

## 2. Decisiones de este brief (reversibles)

- **D1. Clima congelado** al aplicar: `MissionWeather(false)`, `SetWeatherUpdateFreeze(true)`, límites [0, 1] y `Set(valor, 0, 0)` en cada fenómeno, como S-tiempo. Así el valor actual es el pedido al instante y se queda.
- **D2. Nieve** solo si viene: `GetSnowfall().SetLimits(0, 1)`, `SetSnowfallThresholds(0.0, 1.0, 30.0)` y `GetSnowfall().Set(nieve, 0, 0)`. Sin `nieve` en el documento, ni una llamada a `GetSnowfall()` ni a `SetSnowfallThresholds`. `[verify]`: que Chernarus deje nevar con el umbral abierto; lo mide la tanda de Willy (§7).
- **D3. Viento** en m/s: `SetWindMaximumSpeed(max(viento, 1))` y `SetWindSpeed(viento)`, leído con `GetWindSpeed()`. `[verify]` en partida; S-tiempo no lo certificó. Tolerancia 0,1 m/s.
- **D4. Fecha y hora** con `World.SetDate(año, mes, día, hora, minuto)`, leídas con `GetDate`.
- **D5. Aplicar es de la persona** (H1, I4): `apply` solo con la credencial humana; `read` y `GET` valen para las dos.
- **D6. Una orden de ambiente en vuelo** como mucho: la segunda da `409 env_busy`.

## 3. El cable

`env.apply`:

```json
{"f2": 1, "e_date": [2026, 12, 21, 7, 30],
 "e_over_m": 800, "e_fog_m": 150, "e_rain_m": 0, "e_wind_mmps": 6000, "e_snow_m": 700}
```

Todos enteros. Los fenómenos en milésimas (`round(v * 1000)`), el viento en mm/s (`round(viento * 1000)`), `e_snow_m = -1` si el documento no trae `nieve`. `env.read`: `{"f2": 1}`.

Lectura de las dos, si salen `done`:

```json
{"env": {"date": [2026, 12, 21, 7, 30], "over_m": 800, "fog_m": 150, "rain_m": 0,
         "wind_mmps": 6000, "snow_m": 700, "frozen": 1}}
```

`valid_env_read(read)` es cierto si y solo si: `read` tiene solo `env`; `env` tiene exactamente esas siete claves; `date` son 5 enteros (no `bool`) con mes 1-12, día 1-31, hora 0-23 y minuto 0-59; `over_m`, `fog_m`, `rain_m` y `snow_m` son enteros en [0, 1000]; `wind_mmps` es entero en [0, 100000]; `frozen` vale 0 o 1. `snow_m` se lee siempre, se haya pedido o no.

## 4. El mod

- `DayZSandbox/scripts/3_Game/DSBX_Env.c`, `class DSBX_Env : Managed`, con `string Apply(DSBX_Args args)` (devuelve `""` o el motivo del rechazo) y `string ReadJson()`.
- `Apply` valida antes de tocar nada y devuelve `"bad_args"` si: `e_date` no tiene 5 elementos o se sale de los rangos de §3, algún fenómeno fuera de [0, 1000], viento fuera de [0, 20000], o `e_snow_m` fuera de [-1, 1000]. Sin `GetGame().GetWeather()` devuelve `"weather_unavailable"`. Si todo está bien, D1-D4 en ese orden y `""`.
- `DSBX_Args` gana, una declaración por línea como el resto: `ref array<int> e_date;`, `int e_over_m;`, `int e_fog_m;`, `int e_rain_m;`, `int e_wind_mmps;`, `int e_snow_m;`.
- `DSBX_Peer`, en el bloque `f2 == 1` del servidor: `env.apply` termina `done` con `ReadJson()` si `Apply` da `""`, o `rejected` con el motivo y `"{}"`; `env.read` termina `done` con `ReadJson()`. En el cliente, `env.*` sigue `unknown_verb`.
- `ReadJson` es una sola llamada a texto por expresión (M17) y redondea con `Math.Round`.

## 5. Backend y web

### 5.1 `env_live.py`

Mismo patrón que `camera_live.py`, con el peer `server`:

- `POST /api/env/apply {doc_id}`, solo la persona. Errores en este orden: `403 forbidden`, `400 bad_request`, `409 scene_unsupported` (sin bridge), `409 doc_changed` (`/doc_id`), `409 server_not_ready` (sin hello del servidor), `409 env_busy`, `422 invalid` si el ambiente del documento no valida (pointer `/ambiente/<campo>`). Ningún error encola.
- `POST /api/env/read {}`, las dos credenciales; mismos 409.
- `GET /api/env`, siempre 200: `{"ok": true, "env": <última lectura válida o null>, "age_ms", "asked": <lo pedido en el último apply o null>, "match": <true, false o null>, "diffs": [<campos fuera de tolerancia>], "last": {"op_id", "verb", "status", "reason"} | null, "in_flight"}`.
- El juez, tras un `apply` con `done`: `match` es cierto si la fecha y la hora coinciden a ±1 min, `over_m`, `fog_m` y `rain_m` a ±10, `wind_mmps` a ±100, y `snow_m` a ±10 solo si se pidió nieve. `diffs` lista los campos que fallan con su nombre del documento (`hora`, `nubes`, `niebla`, `lluvia`, `viento`, `nieve`). Un `read` posterior recalcula `match` contra el último `asked` para nubes, niebla, lluvia, viento y nieve, pero la hora se juzga solo con la lectura que devuelve el propio `apply` y se conserva ese veredicto: el reloj del juego sigue andando (y el acelerador del servidor no llega al backend), así que al minuto y pico cualquier lectura daría `hora` (cambio del 2026-12-03).
- Una lectura `done` inválida da `400` en el bridge y no cambia nada; hello nuevo del servidor o TTL vencido: `dropped` como en la cámara.
- Códigos nuevos: `env_busy: 409`, `server_not_ready: 409`.

### 5.2 Esquema y validación

`scene.schema.json` y `validate.py`: `nieve` opcional en `ambiente`, número en [0, 1]; fuera de rango, `bad_value` en `/ambiente/nieve`. El almacén acepta `nieve` en `ambient.set`; `{"nieve": null}` quita el campo (solo `nieve` admite `null`; en otro campo la op falla). Deshacer y rehacer funcionan igual que con los demás campos. Documentos sin `nieve` siguen válidos y conservan su hash.

### 5.3 Web (inspector de Ambiente)

- `#f-amb-nieve-on`, casilla «Controlar la nieve»: apagada si el documento no trae `nieve`. Al encenderla manda `ambient.set {"nieve": 0}`; al apagarla, `ambient.set {"nieve": null}`, que quita el campo.
- `#f-amb-nieve`, número 0-1, activo solo con la casilla encendida.
- `#amb-apply`, «Llevar el ambiente al juego» (no empieza por «Aplicar»: los guiones S y C esperan un solo botón «Aplicar…», el de la escena): `POST /api/env/apply`. Estado en `[data-env-juego]`, leyendo `GET /api/env` al pulsar y cada 1 000 ms mientras se ve:
  1. error de la última pulsación: `409 server_not_ready` → «El servidor no está conectado»; `409 env_busy` → «Hay una orden de ambiente en curso»; otro → «No se pudo: <msg>»;
  2. `last.status` `rejected` o `error` → «El juego no lo aceptó (<reason>)»; `dropped` → «La orden no llegó al juego»;
  3. `match == true` → «Aplicado y comprobado»;
  4. `match == false` → «Aplicado, pero no coincide: <diffs separados por coma>»;
  5. sin lectura → «Sin aplicar».

## 6. Pruebas (oráculo de Claude, congelado)

- `app/tests/fake_env.py`: el ambiente del servidor falso, con ganchos `drift` (un campo leído distinto del pedido) y `reject` (motivo).
- `app/tests/test_env_live.py`:
  - **E1** `apply`: args exactos de §3 desde la fixture, rol `server`; `GET` da `match true`.
  - **E2** sin `nieve` en el documento: `e_snow_m == -1` y el juez no mira la nieve aunque la lectura traiga otra.
  - **E3** credenciales: IA 403 en `apply` sin encolar; 200 en `read` y `GET`.
  - **E4** `409 server_not_ready`, `409 doc_changed`, `409 env_busy`, sin encolar.
  - **E5** `422 invalid` con `nieve` 1,5 forzada en el documento del almacén, pointer `/ambiente/nieve`.
  - **E6** `drift` en lluvia: `match false`, `diffs == ["lluvia"]`.
  - **E7** `drift` de 2 min en la hora del `apply`: `diffs == ["hora"]`; de 1 min, `match true`. Un `read` posterior con la hora 90 min por delante conserva `match true` y sigue juzgando el resto (lluvia desviada da `["lluvia"]`); un `apply` con la hora mal sigue en `["hora"]` aunque el `read` siguiente cuadre.
  - **E8** `reject`: `last` `rejected/<motivo>`, `env` no cambia.
  - **E9** hello nuevo del servidor: `dropped/conexion_perdida`; TTL: `dropped/sin_resultado`.
  - **E10** lectura `done` inválida: 400 y `GET` igual.
  - **V3** `valid_env_read`: una válida y una inválida por regla de §3.
- `test_validate.py`: `nieve` 0 y 1 válidas, -0,1 y 1,5 y `"0.5"` inválidas con su pointer; documento sin `nieve` válido con el mismo hash.
- `app/web/e2e/ambiente.e2e.cjs` (`DSBX_GUION=ambiente`), con `page.route` sobre `/api/env*`: **AM1** casilla apagada sin `nieve`, número inactivo, «Sin aplicar»; **AM2** encenderla manda una op `{"nieve": 0}` y apagarla `{"nieve": null}`, sin tocar `/api/env`; **AM3** «Aplicar» manda `{doc_id}`, no toca el documento, «Aplicado y comprobado» y relee cada segundo; **AM4** `match false` enseña los `diffs` y un `rejected` enseña el motivo; **AM5** `409 server_not_ready` y `409 env_busy`.
- `test_mod_static.py`, regla **M25** (renombrada de M23 al fusionar #43): `DSBX_Env.c` existe con `Apply(` y `ReadJson(`; tokens obligatorios `MissionWeather(false)`, `SetWeatherUpdateFreeze(true)`, `SetDate(`, `GetActual()`, `GetSnowfall()`, `SetSnowfallThresholds(`, `SetWindSpeed(`; prohibido `GetForecast()` (plan #19); `SetSnowfallThresholds(`, `MissionWeather(false)`, `SetWeatherUpdateFreeze(true)` y `class DSBX_Env : Managed` aparecen una sola vez; `GetSnowfall()` solo dentro de un bloque guardado por `e_snow_m >= 0` o en `ReadJson`; despacho `env.*` solo en la rama del servidor y bajo `f2 == 1`. Su X: cada mutación tumba solo M25.
- Mutaciones después de implementar (`plans/ambiente-mutants.py`).

Gate: el offline entero en la nube.

## 7. Medida en partida (tanda de Willy, agrupada)

Servidor DayZDiag con el mod, Chernarus. Tres documentos: día despejado sin nieve; amanecer nublado con viento 8 m/s y nieve 0,8; noche con lluvia 0,5. Para cada uno, `apply` y lectura a 0 s, 60 s y 300 s: hora ±1 min (avanzando), cada valor ±0,01 y viento ±0,1 m/s en las tres lecturas; una captura del cliente por documento para que la mire una persona (nieve cayendo en el segundo). Negativos: documento sin `nieve` tras uno con nieve 0,8 deja `snow_m` en 800 (no la toca); `bad_args` sin cambios.

## 8. Lanes

- **Lane A, Enforce:** §4. Ficheros: `DayZSandbox/scripts/3_Game/DSBX_Env.c` (nuevo), `DSBX_Messages.c`, `DSBX_Peer.c`.
- **Lane B, Python y web:** §5. Ficheros: `app/backend/env_live.py` (nuevo), `app/backend/server.py`, `app/backend/bridge.py` (solo el enganche de resultados como la cámara), `app/backend/validate.py`, `schemas/scene.schema.json`, `app/web/src/` (inspector de Ambiente y tipos).
- R25 y R20: nada fuera de esas listas; lo raro va a `bugs.md`.

## Resultado

2026-12-02: implementado por Grok (lanes A 1f34594 y B 388f0a5, 0,9 + 3,1 USD). Arreglos del oráculo de Claude: el botón pasa a «Llevar el ambiente al juego» (los guiones S y C esperan un solo «Aplicar…»), E9 TTL con el servidor vivo (con el servidor mudo gana la pérdida, `conexion_perdida`), y E6 cubre niebla y lluvia en el borde. Puerta en la nube verde (800 unitarias, build, P, S, C, AC, CM, TM, AM). Mutantes `plans/trailer-tools-mutants.py` T1-T10 10/10. Falta la tanda en partida (`2026-12-02-tanda-willy-trailer.md`, bloque 1).

2026-12-03: **pasan los 8 criterios en partida**; los números, en el §Resultado de la tanda.
