# Contrato de evidencia de la partida de ambiente (B7)

Contrato entre el runner de partida (escribe la evidencia en disco) y el oráculo [`qa/amb_eval.py`](amb_eval.py) (la juzga sin efectos secundarios). Cubre §3, §5.1 y §7 de `plans/2026-12-02-m1-ambiente-brief.md` (v0.1):

> §7: «Servidor DayZDiag con el mod, Chernarus. Tres documentos: día despejado sin nieve; amanecer nublado con viento 8 m/s y nieve 0,8; noche con lluvia 0,5. Para cada uno, `apply` y lectura a 0 s, 60 s y 300 s: hora ±1 min (avanzando), cada valor ±0,01 y viento ±0,1 m/s en las tres lecturas; una captura del cliente por documento para que la mire una persona (nieve cayendo en el segundo). Negativos: documento sin `nieve` tras uno con nieve 0,8 deja `snow_m` en 800 (no la toca); `bad_args` sin cambios.»

Convenciones generales:
- UTF-8, LF (`\n`), sin claves secretas (`peer_key`, `human_key`, `ai_key`).
- Todos los `t_ms`, `t_req_ms` y `t_result_ms` usan el **mismo reloj monotónico del arnés en milisegundos** (`float`, mismo criterio que `qa/F4_EVIDENCIA.md:11`).
- Todo campo sin emisor comprobado en el código lleva `[ASSUMPTION]`.
- **Regla de ausencia:** falta de fichero, campo obligatorio corrupto o lectura fuera de ventana = `INCONCLUSO`, nunca `PASA`. Una violación probada (deriva, `frozen != 1`, reloj parado, nieve tocada, `bad_args` con efecto, `juez` mentiroso, captura repetida o de otro PID) produce `FALLA` aunque falten otros datos.
- **Valores esperados:** el evaluador los calcula desde `doc.ambiente`, nunca desde `api_env.asked`.

---

## 1. Carpeta y `manifest.json`

Una corrida deja una carpeta `<run_dir>` nueva con 8 ficheros JSON/JSONL y 3 imágenes:

```text
<run_dir>/
  manifest.json        # §1 Procedencia, build, PBO, -mod=, acelerador de tiempo, PID cliente
  doc_dia.json         # §2 Documento «día despejado sin nieve», apply y lecturas 0/60/300 s
  doc_nieve.json       # §2 Documento «amanecer nublado, viento 8 m/s, nieve 0,8», apply y 0/60/300 s
  doc_noche.json       # §2 Documento «noche con lluvia 0,5», apply y lecturas 0/60/300 s
  neg_sin_nieve.json   # §3 Negativo: doc sin nieve tras nieve 0,8 deja snow_m en 800
  neg_bad_args.jsonl   # §4 Negativo(s): env.apply con args inválidos rechazado sin cambios
  captures.json        # §5 Índice de las 3 capturas del cliente (ruta, PID, t_ms, sha256)
  captures/
    doc_dia.png        # §5 Imagen del cliente con doc_dia aplicado (PNG, JPEG o BMP)
    doc_nieve.png      # §5 Imagen del cliente con doc_nieve aplicado (revisión humana: nieve)
    doc_noche.png      # §5 Imagen del cliente con doc_noche aplicado
```

### `manifest.json`

Si falta, está corrupto, `git_dirty` es `true`, `build != "diag"`, `map != "chernarusplus"` o falta `DayZSandbox` en `mods.server` o `mods.client`, **los 8 criterios pasan a `INCONCLUSO`**.

```json
{
  "schema": "dsbx-amb-evidence/1",
  "git_head": "<40 hex>",
  "git_dirty": false,
  "build": "diag",
  "dayz_version": "1.30.164200",
  "map": "chernarusplus",
  "pbo_sha256": "<64 hex>",
  "mods": {
    "server": "@DayZSandbox",
    "client": "@DayZSandbox"
  },
  "server_time_acceleration": 1.0,
  "server_night_time_acceleration": 1.0,
  "client_pid": 12345,
  "started_utc": "2026-12-03T10:00:00Z",
  "t0_ms": 0.0
}
```

| Campo | Tipo y unidad | Origen (`path:line`) / Notas |
|---|---|---|
| `schema` | `str`, `"dsbx-amb-evidence/1"` | `[ASSUMPTION]` (patrón `qa/f4_eval.py:33`). |
| `git_head` | `str`, 40 hex (`HEAD` del worktree) | `qa/live/EVIDENCIA.md:135`; `qa/F4_EVIDENCIA.md:75`. |
| `git_dirty` | `bool` (`false` requerido) | `qa/live/EVIDENCIA.md:90,136`; `qa/F4_EVIDENCIA.md:76`. |
| `build` | `str`, `"diag"` requerido por §7 | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:160`; `app/backend/bridge.py:483`; `plans/2026-12-02-m1-ambiente-brief.md:105`. |
| `dayz_version` | `str` no vacío (build de DayZDiag) | `[ASSUMPTION]` (patrón `qa/F4_EVIDENCIA.md:78`). |
| `map` | `str`, `"chernarusplus"` requerido por §7 | `DayZSandbox/scripts/3_Game/DSBX_Wire.c:178`; `app/backend/bridge.py:486`; `app/backend/validate.py:168`. |
| `pbo_sha256` | `str`, 64 hex (SHA-256 de `DayZSandbox.pbo`) | `[ASSUMPTION]` (patrón `qa/F4_EVIDENCIA.md:79`). |
| `mods.server`, `mods.client` | `str` no vacío (`-mod=` de servidor y cliente; deben incluir `DayZSandbox` sin distinguir `@` ni mayúsculas) | `[ASSUMPTION]` (patrón `qa/F4_EVIDENCIA.md:81-82`). |
| `server_time_acceleration` | `float` en `[0.1, 24.0]`, tasa efectiva diurna del reloj del servidor (en `serverDZ.cfg`, `0` o `1` equivalen a `1.0`) | `[ASSUMPTION]` (leído de `serverDZ.cfg` por el runner; recomendado `1.0`). |
| `server_night_time_acceleration` | `float` en `[0.1, 64.0]` (opcional, defecto `1.0`), multiplicador nocturno sobre el diurno en `serverDZ.cfg` | `[ASSUMPTION]` (recomendado `1.0` para evitar cambio de ritmo al amanecer). |
| `client_pid` | `int` (`> 0`), PID del proceso cliente DayZDiag | `[ASSUMPTION]` (ancla para validar `captures.json`). |
| `started_utc` | `str` no vacío ISO-8601 UTC | `qa/gate_core.py:119-120`. |
| `t0_ms` | `float` finito, origen monotónico del arnés (ms) | `qa/live/EVIDENCIA.md:20-23`. |

---

## 2. Documentos de ambiente: `doc_dia.json`, `doc_nieve.json`, `doc_noche.json`

### 2.0 Forma común de lectura (`read`) y respuesta `GET /api/env` (`api_env`)

Toda orden `env.apply` o `env.read` terminada en `done` devuelve el objeto `read` de `DSBX_Env.ReadJson()` (`DayZSandbox/scripts/3_Game/DSBX_Env.c:117-179`, despachado en `DSBX_Peer.c:1325-1346`), validado por `app/backend/env_live.py:20-41` (`valid_env_read`) en `app/backend/bridge.py:712-715`:

| Campo en `read.env` | Tipo y unidad | Origen (`path:line`) |
|---|---|---|
| `date` | `list[int]` de 5 enteros `[año, mes, día, hora, minuto]` (`mes 1..12`, `día 1..31`, `hora 0..23`, `minuto 0..59`) | `DSBX_Env.c:135,167-171`; `env_live.py:27-32`. |
| `over_m`, `fog_m`, `rain_m`, `snow_m` | `int` en `[0, 1000]`, milésimas (`Math.Round(actual * 1000)`) | `DSBX_Env.c:140-160,172-176`; `env_live.py:33-36`. |
| `wind_mmps` | `int` en `[0, 100000]`, mm/s (`Math.Round(GetWindSpeed() * 1000)`) | `DSBX_Env.c:155,175`; `env_live.py:37-39`. |
| `frozen` | `int` (`0` \| `1`, nunca `bool`), `GetWeatherUpdateFrozen()` | `DSBX_Env.c:161-164,177`; `env_live.py:40-41`. |

Tras cada lectura (`"0"`, `"60"`, `"300"`), el runner consulta `GET /api/env` (`app/backend/server.py:734-735`, `env_live.py:132-152`) y guarda el cuerpo exacto en `api_env`: `{ok, env, age_ms, asked, match, diffs, last, in_flight}`.

### 2.1 Estructura de `doc_<nombre>.json`

```json
{
  "doc": {
    "schema": "dsbx.scene/1",
    "doc_id": "d-amb-nieve",
    "name": "Amanecer con nieve",
    "map": "chernarusplus",
    "ambiente": {
      "fecha": "2026-12-21",
      "hora": "07:30",
      "nubes": 0.8,
      "niebla": 0.15,
      "lluvia": 0.0,
      "viento": 8.0,
      "nieve": 0.8
    }
  },
  "apply_op": {
    "t_req_ms": 10000.0,
    "t_result_ms": 10080.0,
    "op_id": "rd-1",
    "verb": "env.apply",
    "status": "done",
    "reason": null,
    "read": {
      "env": {"date": [2026, 12, 21, 7, 30], "over_m": 800, "fog_m": 150, "rain_m": 0, "wind_mmps": 8000, "snow_m": 800, "frozen": 1}
    }
  },
  "readings": {
    "0": {
      "t_req_ms": 10000.0,
      "t_result_ms": 10080.0,
      "op_id": "rd-1",
      "verb": "env.apply",
      "status": "done",
      "reason": null,
      "read": {"env": {"date": [2026, 12, 21, 7, 30], "over_m": 800, "fog_m": 150, "rain_m": 0, "wind_mmps": 8000, "snow_m": 800, "frozen": 1}},
      "api_env": {
        "ok": true,
        "env": {"date": [2026, 12, 21, 7, 30], "over_m": 800, "fog_m": 150, "rain_m": 0, "wind_mmps": 8000, "snow_m": 800, "frozen": 1},
        "age_ms": 12,
        "asked": {"f2": 1, "e_date": [2026, 12, 21, 7, 30], "e_over_m": 800, "e_fog_m": 150, "e_rain_m": 0, "e_wind_mmps": 8000, "e_snow_m": 800},
        "match": true,
        "diffs": [],
        "last": {"op_id": "rd-1", "verb": "env.apply", "status": "done", "reason": null},
        "in_flight": null
      }
    },
    "60": { "...": "lectura env.read a 60 s con su api_env" },
    "300": { "...": "lectura env.read a 300 s con su api_env" }
  }
}
```

| Campo | Tipo y unidad | Origen (`path:line`) / Notas |
|---|---|---|
| `doc` | `dict` con `doc_id`, `map == "chernarusplus"` y `ambiente` válido | `schemas/scene.schema.json:59-105`; `app/backend/validate.py:171-235`; `server.py:701-702`. |
| `apply_op.t_req_ms`, `t_result_ms` | `float`, ms monotónicos del arnés al enviar `POST /api/env/apply` y al recibir su `/result` en el bridge | `[ASSUMPTION]` (`server.py:911-917`; `bridge.py:658-760`). |
| `apply_op.op_id`, `verb`, `status`, `reason`, `read` | Resultado del cable (`verb == "env.apply"`, `status` en `done\|rejected\|error\|dropped`) | `bridge.py:234-236,669-675`; `DSBX_Wire.c:221-251`; `DSBX_Peer.c:1325-1339`; `env_live.py:154-183`. |
| `readings["0"\|"60"\|"300"]` | Tres hitos obligatorios: `"0"` acepta `env.apply` (reutilizando `apply_op`) o `env.read` inmediato; `"60"` y `"300"` son `env.read` (`server.py:918-919`, `DSBX_Peer.c:1340-1346`). Cada uno trae `t_req_ms`, `t_result_ms`, `op_id`, `verb`, `status`, `reason`, `read` y `api_env` | `server.py:734-735,918-919`; `env_live.py:132-152,206-207`; `DSBX_Peer.c:1340-1346`. Tiempos `[ASSUMPTION]`. |

### 2.2 Perfil de los tres documentos (antitautología §7) y ventanas de tiempo

Si `doc.ambiente` no cumple el perfil de su fichero, ese criterio pasa a `INCONCLUSO`:
- `doc_dia`: hora en `09:00..17:00`, `nubes <= 0,2`, `niebla <= 0,1`, `lluvia == 0`, sin `nieve` o `nieve == 0`.
- `doc_nieve`: hora en `05:00..08:59`, `nubes >= 0,5`, `viento == 8,0`, `nieve == 0,8`.
- `doc_noche`: hora en `21:00..03:59`, `lluvia == 0,5`.

Instantes medidos con `elapsed_s = (reading.t_result_ms - apply_op.t_result_ms) / 1000.0` `[ASSUMPTION]`:
- `"0"`: `[0,0, 5,0]` s (cubre el `apply` directo o un `env.read` inmediato con un reintento `retry_ms = 2 s`, `bridge.py:88`).
- `"60"`: `[55,0, 65,0]` s (`±5 s`, superior a `hold_ms + retry_ms = 4 s` de `bridge.py:87-88`).
- `"300"`: `[295,0, 310,0]` s (`-5 s / +10 s`; margen superior = `ttl_ms = 10 s` de `bridge.py:88`).

**Tolerancias (`doc_dia`, `doc_nieve`, `doc_noche`):** en las 3 lecturas, `frozen == 1`, `over_m/fog_m/rain_m` a `±10` (±0,01), `wind_mmps` a `±100` (±0,1 m/s), `snow_m` a `±10` solo si `nieve` está en `doc.ambiente`, y `date` a `±1 min` de `doc_date + elapsed_s * accel` (teniendo en cuenta el truncado a minutos enteros de `World.GetDate`, `DSBX_Env.c:135`).

**Reglas de `reloj` y `juez`:**
- `reloj`: en los 3 documentos, `date` es monótono no decreciente, avanza estrictamente (`D_300 > D_60` y `D_300 > D_0`, y `D_60 > D_0` si el avance esperado a 60 s es `>= 2 min`) y encaja con `server_time_acceleration` (y `server_night_time_acceleration` de noche) a `±1 min`.
- `juez`: en las 9 lecturas de los 3 documentos y en `neg_sin_nieve.api_env`, `api_env.last.op_id` coincide con la lectura, `api_env.env == read.env`, `api_env.asked` coincide con lo calculado desde `doc.ambiente`, y `(api_env.match, api_env.diffs)` coincide con el cálculo independiente de §5.1 (`env_live.py:53-89,172-174`): la hora se juzga una sola vez con la lectura devuelta por `apply_op` (`±1 min` contra `e_date`), y las lecturas posteriores juzgan nubes, niebla, lluvia, viento y nieve conservando ese veredicto de la hora. En una partida sana se espera `match: true` y `diffs: []` en las tres lecturas (`"0"`, `"60"`, `"300"`); si `apply_op` salió con la hora mal, `"hora"` debe seguir en `diffs` en las tres. Un backend con la regla antigua (`diffs: ["hora"]` a los 300 s por el avance natural del reloj) da `FALLA`.

---

## 3. `neg_sin_nieve.json` (criterio `neg_sin_nieve`)

Acredita que aplicar un documento **sin** clave `nieve` tras uno con `nieve == 0,8` deja `snow_m` en `800 ± 10` (`DSBX_Env.c:101-110`, `env_live.py:97-98`, brief §7).

```json
{
  "prereq_read": { "t_req_ms": 310000.0, "t_result_ms": 310040.0, "op_id": "rd-6", "verb": "env.read", "status": "done", "reason": null, "read": {"env": {"date": [2026, 12, 21, 7, 35], "over_m": 800, "fog_m": 150, "rain_m": 0, "wind_mmps": 8000, "snow_m": 800, "frozen": 1}} },
  "doc": { "schema": "dsbx.scene/1", "doc_id": "d-amb-sinnieve", "name": "Sin nieve", "map": "chernarusplus", "ambiente": {"fecha": "2026-06-15", "hora": "14:00", "nubes": 0.1, "niebla": 0.0, "lluvia": 0.0, "viento": 2.0} },
  "apply_op": { "t_req_ms": 311000.0, "t_result_ms": 311060.0, "op_id": "rd-7", "verb": "env.apply", "status": "done", "reason": null, "read": {"env": {"date": [2026, 6, 15, 14, 0], "over_m": 100, "fog_m": 0, "rain_m": 0, "wind_mmps": 2000, "snow_m": 800, "frozen": 1}} },
  "after_read": { "t_req_ms": 312000.0, "t_result_ms": 312040.0, "op_id": "rd-8", "verb": "env.read", "status": "done", "reason": null, "read": {"env": {"date": [2026, 6, 15, 14, 0], "over_m": 100, "fog_m": 0, "rain_m": 0, "wind_mmps": 2000, "snow_m": 800, "frozen": 1}} },
  "api_env": { "ok": true, "env": {"date": [2026, 6, 15, 14, 0], "over_m": 100, "fog_m": 0, "rain_m": 0, "wind_mmps": 2000, "snow_m": 800, "frozen": 1}, "age_ms": 15, "asked": {"f2": 1, "e_date": [2026, 6, 15, 14, 0], "e_over_m": 100, "e_fog_m": 0, "e_rain_m": 0, "e_wind_mmps": 2000, "e_snow_m": -1}, "match": true, "diffs": [], "last": {"op_id": "rd-8", "verb": "env.read", "status": "done", "reason": null}, "in_flight": null }
}
```

- **Antitautología (`INCONCLUSO`):** `doc.ambiente` no debe traer `"nieve"`; `prereq_read` debe estar en `done` con `snow_m` en `800 ± 10`; tiempos en orden monótono.
- **Regla (`FALLA`):** `apply_op` y `after_read` en `done` con `snow_m` a `±10` de `prereq_read.snow_m` y de `800`, y el resto de campos (`over_m`, `fog_m`, `rain_m`, `wind_mmps`, `date`, `frozen == 1`) coincidiendo con `doc.ambiente`.

---

## 4. `neg_bad_args.jsonl` (criterio `neg_bad_args`)

Una o más líneas JSON; cada línea prueba un `env.apply` con `f2 == 1` y argumentos que violan `DSBX_Env.Apply` (`DSBX_Env.c:5-57`: p. ej. `mes` fuera de `1..12`, `e_rain_m > 1000`, `e_wind_mmps > 20000`, `e_snow_m < -1` o `len(e_date) != 5`).

> **Inyección `[ASSUMPTION]`:** como `POST /api/env/apply` rechaza documentos inválidos con `422 invalid` (`env_live.py:217-221`), el runner encola los args inválidos por `bridge.enqueue_order("env.apply", bad_args, role="server")` (`bridge.py:231-263`).

```json
{"before_read": {"t_req_ms": 320000.0, "t_result_ms": 320040.0, "op_id": "rd-9", "verb": "env.read", "status": "done", "reason": null, "read": {"env": {"date": [2026, 6, 15, 14, 1], "over_m": 100, "fog_m": 0, "rain_m": 0, "wind_mmps": 2000, "snow_m": 800, "frozen": 1}}}, "attempt_op": {"t_req_ms": 320100.0, "t_result_ms": 320140.0, "op_id": "rd-10", "verb": "env.apply", "args": {"f2": 1, "e_date": [2026, 13, 15, 14, 0], "e_over_m": 900, "e_fog_m": 900, "e_rain_m": 900, "e_wind_mmps": 15000, "e_snow_m": 0}, "status": "rejected", "reason": "bad_args", "read": {}}, "after_read": {"t_req_ms": 320200.0, "t_result_ms": 320240.0, "op_id": "rd-11", "verb": "env.read", "status": "done", "reason": null, "read": {"env": {"date": [2026, 6, 15, 14, 1], "over_m": 100, "fog_m": 0, "rain_m": 0, "wind_mmps": 2000, "snow_m": 800, "frozen": 1}}}}
```

- **Antitautología (`INCONCLUSO`):** `attempt_op.args` lleva `f2 == 1` y falla la validación de `DSBX_Env.c:5-57`.
- **Regla (`FALLA`):** `attempt_op` devuelve `status == "rejected"`, `reason == "bad_args"`, `read == {}`, y `after_read` mantiene sin cambio `frozen` (exacto), `over_m/fog_m/rain_m/snow_m` (`±10`), `wind_mmps` (`±100`) y `date` (sin retroceso ni salto fuera de `±1 min` del avance natural).

---

## 5. `captures.json` y `captures/` (criterio `capturas`) `[ASSUMPTION]`

El mod no tiene emisor de capturas; el runner captura la ventana del cliente DayZDiag identificada por PID (`GetWindowThreadProcessId` en Windows) durante cada documento (`apply_op.t_result_ms <= t_ms <= readings["300"].t_result_ms`) y escribe `captures.json`:

```json
{
  "doc_dia":   {"doc_id": "d-amb-dia",   "path": "captures/doc_dia.png",   "t_ms": 15000.0,  "window_pid": 12345, "window_title": "DayZ", "sha256": "<64 hex>"},
  "doc_nieve": {"doc_id": "d-amb-nieve", "path": "captures/doc_nieve.png", "t_ms": 330000.0, "window_pid": 12345, "window_title": "DayZ", "sha256": "<64 hex>"},
  "doc_noche": {"doc_id": "d-amb-noche", "path": "captures/doc_noche.png", "t_ms": 650000.0, "window_pid": 12345, "window_title": "DayZ", "sha256": "<64 hex>"}
}
```

- **Comprobaciones automáticas:** 3 entradas (`doc_dia`, `doc_nieve`, `doc_noche`); fichero existente dentro de `<run_dir>`, no vacío y con cabecera PNG/JPEG/BMP válida (`INCONCLUSO` si falta o está corrupto); `sha256` igual al fichero en disco, `window_pid == manifest.client_pid`, `doc_id` coincidente, `t_ms` dentro de `[apply_op.t_result_ms, readings["300"].t_result_ms]` sin otro `apply` superpuesto, y las 3 imágenes distintas en ruta y `sha256` (`FALLA` si alguna falla).
- **Revisión humana obligatoria:** `amb_eval.py` **no juzga el contenido visual** de las capturas y lo declara explícitamente en `criteria.capturas.metrics` y en `human_review` del veredicto. Una persona debe abrir las tres imágenes y comprobar la luz y que la nieve cae en `doc_nieve`.

---

## 6. Salida de `evaluate(run_dir)`

```json
{
  "schema": "dsbx-amb-verdict/1",
  "verdict": "PASA|FALLA|INCONCLUSO",
  "exit_code": 0,
  "human_review": {"required": true, "note": "...", "captures": {}},
  "criteria": {
    "doc_dia":       {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "doc_nieve":     {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "doc_noche":     {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "reloj":         {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "juez":          {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "neg_sin_nieve": {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "neg_bad_args":  {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}},
    "capturas":      {"verdict": "PASA|FALLA|INCONCLUSO", "reason": null, "metrics": {}}
  }
}
```

Agregación (`qa/gate_core.py:79-88`): `FALLA` (`1`) si falla algún criterio; `INCONCLUSO` (`2`) si no falla ninguno y alguno es `INCONCLUSO`; `PASA` (`0`) solo si los 8 son `PASA`.
