# Contrato de evidencia de la sonda S-burbuja

Contrato entre la sonda/runner S-burbuja (escribe la evidencia en disco) y el oráculo [`qa/burb_eval.py`](burb_eval.py) (la juzga sin efectos secundarios). Fija el formato para la ronda H0/H1 de `plans/2026-12-01-s-burbuja-brief.md` (§2-§5); H2 y H3 quedan fuera de esta ronda.

Convenciones generales:
- Todos los ficheros JSON y JSONL van en UTF-8 con finales de línea LF (`\n`). En JSONL: exactamente un objeto JSON por línea, sin líneas corruptas.
- Todos los tiempos `t_ms`, `t0_ms`, `t_arrive_ms`, `t_end_ms`, `t_stop_spectator_ms`, `t_created_ms`, `t_deleted_ms` usan el **mismo reloj monotónico del arnés en milisegundos** (`float`, finitos).
- Todo campo sin emisor comprobado en el repositorio se marca `[ASSUMPTION]`.
- **Regla de invalidez:** falta de fichero o campo obligatorio, formato corrupto, muestreo con huecos, contaminación de `UpdateSpectatorPosition` o fallo/invalidez de cualquier negativo aplicable (N1, N2 si aplica, N3) → **`INVALIDO`** (`exit_code = 2`), nunca un resultado (`GANADOR` ni `NINGUNA`). Si N2 resulta `NO_APLICA`, no invalida la sonda.

---

## 1. Estructura de la carpeta `<run_dir>`

Una corrida S-burbuja deja una carpeta nueva con 6 ficheros:

```text
<run_dir>/
  manifest.json          # §2 Procedencia, build DayZDiag, SHA-256 PBO, -mod= y rangos serverDZ.cfg
  setup.json             # §3 P0, 6 marcadores (Barrel_Red + Fireplace, ids de red) y marcador borrado N1
  stops.json             # §4 Las 12 paradas (H0/H1 x 6 distancias) y la ventana N2 con cámara quieta
  client_samples.jsonl   # §5 Muestras del cliente cada 250 ms (GetObjectByNetworkId)
  spectator_calls.jsonl  # §6 Llamadas del cliente a UpdateSpectatorPosition(pos)
  server_body.jsonl      # §7 Posición del cuerpo del jugador leída en el servidor (N3)
```

---

## 2. `manifest.json`

```json
{
  "schema": "dsbx-burb-evidence/1",
  "git_head": "<40 hex>",
  "git_dirty": false,
  "build": "diag",
  "dayz_version": "1.30.164200",
  "pbo_sha256": {
    "probe": "<64 hex>"
  },
  "mods": {
    "server": "@DayZSandbox_QA_Burb",
    "client": "@DayZSandbox_QA_Burb"
  },
  "map": "chernarusplus",
  "network_ranges": {
    "networkRangeClose": null,
    "networkRangeNear": null,
    "networkRangeFar": null,
    "networkRangeDistantEffect": null
  },
  "started_utc": "2026-12-03T08:00:00Z",
  "t0_ms": 0.0
}
```

| Campo | Tipo y unidad | Regla / Origen |
|---|---|---|
| `schema` | `str`, exacto `"dsbx-burb-evidence/1"` | `[ASSUMPTION]` (patrón `qa/F4_EVIDENCIA.md:74`). |
| `git_head` | `str`, 40 hex (`HEAD`) | `qa/F4_EVIDENCIA.md:75`. |
| `git_dirty` | `bool` (`false` obligatorio) | `qa/F4_EVIDENCIA.md:76`. Si `true` → `INVALIDO`. |
| `build` | `str`, exacto `"diag"` | Brief §3 («Servidor DayZDiag»); `qa/F4_EVIDENCIA.md:77`. |
| `dayz_version` | `str` no vacío (build de DayZDiag) | `[ASSUMPTION]` (patrón `qa/F4_EVIDENCIA.md:78`). |
| `pbo_sha256` | `dict[str, str]`, no vacío; clave `"probe"` obligatoria (y cualquier otro PBO cargado, p. ej. `"core"`), cada valor 64 hex | `[ASSUMPTION]` (SHA-256 de los PBO cargados; patrón `qa/F4_EVIDENCIA.md:79-80`). |
| `mods.server`, `mods.client` | `str` no vacíos (`-mod=` de servidor y cliente); ninguno puede incluir Expansion (token que contenga `"expansion"`, sin distinguir mayúsculas) | Brief §3 («sin Expansion»); `[ASSUMPTION]` (patrón `qa/F4_EVIDENCIA.md:81-82`). |
| `map` | `str`, exacto `"chernarusplus"` | Brief §3 («Chernarus»); `[ASSUMPTION]`. |
| `network_ranges` | `dict` con al menos `networkRangeFar` y `networkRangeDistantEffect` (y opcionales `networkRangeClose`, `networkRangeNear`), cada valor `float`/`int` `> 0` en metros o `null` si el `serverDZ.cfg` usa el valor por defecto del motor | `[ASSUMPTION]` (Brief §2: `[verify: nombres y valores por defecto en la build fijada]`). |
| `started_utc` | `str` ISO-8601 UTC no vacío | `qa/gate_core.py:119-120`. |
| `t0_ms` | `float >= 0`, ms monotónicos del arnés | `[ASSUMPTION]` (`qa/F4_EVIDENCIA.md:84`). |

---

## 3. `setup.json`

Fija `P0`, los seis marcadores de red creados en el servidor con `CreateObjectEx` y el marcador borrado de N1 (`GetNetworkID(lo, hi)`).

```json
{
  "p0_m": [4500.0, 339.0, 10200.0],
  "markers": [
    {
      "marker_id": "m_500",
      "d_m": 500,
      "pos_m": [5000.0, 339.0, 10200.0],
      "barrel_net_id": [1001, 0],
      "fireplace_net_id": [1002, 0]
    }
  ],
  "deleted_marker": {
    "marker_id": "n1_deleted",
    "d_m": 500,
    "barrel_net_id": [9001, 0],
    "fireplace_net_id": [9002, 0],
    "t_created_ms": 1000.0,
    "t_deleted_ms": 2000.0
  }
}
```

| Campo | Tipo y unidad | Regla / Origen |
|---|---|---|
| `p0_m` | `list[float]` de 3 finitos `[x_m, y_m, z_m]`, metros | Posición fija de referencia del cuerpo en el servidor (Brief §3). `[ASSUMPTION]` esquema. |
| `markers` | `list[dict]` de longitud exacta 6, cubriendo exactamente `d_m` ∈ `{500, 1000, 1500, 2000, 3000, 5000}` sin repetidos | Brief §3 (`d` = 0,5, 1, 1,5, 2, 3 y 5 km). |
| `markers[].marker_id` | `str` no vacío y único | `[ASSUMPTION]`. |
| `markers[].d_m` | `int`, metros (`500`, `1000`, `1500`, `2000`, `3000`, `5000`) | Brief §3. |
| `markers[].pos_m` | `list[float]` de 3 finitos, metros | `[ASSUMPTION]` posición de referencia del marcador. |
| `markers[].barrel_net_id` | `list[int]` de 2 enteros con signo de 32 bits `[lo, hi]`, distinto de `[0, 0]` | `GetNetworkID(lo, hi)` del `Barrel_Red` (Brief §3). `[ASSUMPTION]` serialización JSON. |
| `markers[].fireplace_net_id` | `list[int]` de 2 enteros con signo de 32 bits `[lo, hi]`, distinto de `[0, 0]` | `GetNetworkID(lo, hi)` del `Fireplace` (Brief §3). `[ASSUMPTION]` serialización JSON. |
| `deleted_marker` | `dict` (marcador N1): `marker_id` único (distinto de los 6 marcadores), `d_m` (`int > 0`, metros), `barrel_net_id`, `fireplace_net_id`, `t_created_ms` (`float`, ms), `t_deleted_ms` (`float`, ms) | Brief §4 N1. Exige `t_created_ms <= t_deleted_ms <= min(stops[].t_arrive_ms)`. `[ASSUMPTION]` esquema. |

Los 14 pares `[lo, hi]` (6 marcadores × 2 entidades + N1 × 2 entidades) deben ser todos distintos entre sí.

---

## 4. `stops.json`

Describe las 12 paradas (H0 y H1 × las 6 distancias) y la ventana N2 tras H1 (cámara quieta sobre 5 km sin soltarla, dejando de llamar a `UpdateSpectatorPosition`).

```json
{
  "stops": [
    {
      "stop_id": "H0_500",
      "hypothesis": "H0",
      "d_m": 500,
      "marker_id": "m_500",
      "cam_pos_m": [5000.0, 369.0, 10200.0],
      "t_arrive_ms": 10000.0,
      "t_end_ms": 30000.0
    }
  ],
  "n2_hold": {
    "marker_id": "m_5000",
    "cam_pos_m": [9500.0, 369.0, 10200.0],
    "t_stop_spectator_ms": 306000.0,
    "t_end_ms": 337000.0
  }
}
```

| Campo | Tipo y unidad | Regla / Origen |
|---|---|---|
| `stops` | `list[dict]` de longitud exacta 12: producto exacto `{"H0", "H1"} × {500, 1000, 1500, 2000, 3000, 5000}` | Brief §2-§3; encargo ronda H0/H1. |
| `stops[].stop_id` | `str` no vacío, único y distinto de `"n2_hold"` | `[ASSUMPTION]`. |
| `stops[].hypothesis` | `str`, `"H0"` \| `"H1"` | Brief §2. |
| `stops[].d_m` | `int`, metros (`500..5000`) | Brief §3. |
| `stops[].marker_id` | `str`, debe coincidir con el `marker_id` de `setup.json` para ese `d_m` | `[ASSUMPTION]`. |
| `stops[].cam_pos_m` | `list[float]` de 3 finitos `[x_m, y_m, z_m]`, metros (30 m sobre el marcador) | Brief §3. `[ASSUMPTION]` campo. |
| `stops[].t_arrive_ms` | `float`, ms monotónicos en que la `staticcamera` llega a la parada | Brief §4 («tiempo desde que la cámara llega»). `[ASSUMPTION]` emisor. |
| `stops[].t_end_ms` | `float`, ms monotónicos en que termina la parada; exige `t_end_ms - t_arrive_ms >= 19500.0` ms (`STOP_MIN_DURATION_MS`, 20 s nominales con margen de 0,5 s `[ASSUMPTION]`) | Brief §3 («se queda 20 s»). |
| `n2_hold` | `dict \| null`. Obligatorio (no `null`) si con H0 el marcador de 5 km no es visible; puede ser `null` solo si con H0 el marcador de 5 km es visible (N2 `NO_APLICA`) | Brief §4 N2 enmendado (2026-12-03). `[ASSUMPTION]` representación `null`. |
| `n2_hold.marker_id` | `str`, debe coincidir con el marcador de `d_m == 5000` en `setup.json` | Brief §4 N2. |
| `n2_hold.cam_pos_m` | `list[float]` de 3 finitos `[x_m, y_m, z_m]`, metros. Debe permanecer quieta sobre el marcador de 5 km (`dist3(n2_hold.cam_pos_m, H1_5000.cam_pos_m) <= 0.5` m, `N2_CAM_POS_TOL_M`) sin soltar la cámara | Brief §4 N2 enmendado («cámara quieta sobre el marcador de 5 km [...] sin soltar la cámara»). `[ASSUMPTION]` tolerancia `0.5` m. |
| `n2_hold.t_stop_spectator_ms` | `float`, ms monotónicos en que se deja de llamar a `UpdateSpectatorPosition` manteniendo la cámara quieta tras la parada H1 de 5 km (`>= t_end_ms` de la parada H1 de 5 km) | Brief §4 N2 enmendado. `[ASSUMPTION]` emisor. |
| `n2_hold.t_end_ms` | `float`, ms monotónicos de fin de muestreo de N2 (`> t_stop_spectator_ms`). Si el marcador de 5 km sigue presente (y N2 aplica), debe cubrir al menos `30000.0` ms (`31000.0` ms recomendado para confirmar 4 muestras ausentes si desaparece justo a los 30 s) | Brief §4 N2 (`≤ 30 s`). `[ASSUMPTION]` recomendación 31 s. |

Los intervalos declarados (`12` paradas + `n2_hold` si no es `null`) no pueden solaparse en tiempo.

---

## 5. `client_samples.jsonl` `[ASSUMPTION emisor sonda]`

Muestras del cliente cada **250 ms** (Brief §3: `GetGame().GetObjectByNetworkId(lo, hi) != null`), en orden no decreciente de `t_ms`.

```json
{"t_ms": 10000.0, "phase": "H0_500", "markers": {"m_500": {"barrel_net_id": [1001, 0], "barrel_exists": true, "fireplace_net_id": [1002, 0], "fireplace_exists": true}, "n1_deleted": {"barrel_net_id": [9001, 0], "barrel_exists": false, "fireplace_net_id": [9002, 0], "fireplace_exists": false}}}
```

| Campo | Tipo y unidad | Regla / Origen |
|---|---|---|
| `t_ms` | `float`, ms monotónicos del arnés (orden no decreciente) | `[ASSUMPTION]`. |
| `phase` | `str`, un `stop_id` de `stops.json` o `"n2_hold"` (si `n2_hold` no es `null`) | `[ASSUMPTION]`. Debe cumplir `t_start <= t_ms <= t_end` del intervalo correspondiente. |
| `markers` | `dict[str, dict]` indexado por `marker_id` | En cada muestra de una parada son obligatorios el marcador de la parada y `deleted_marker.marker_id` (puede incluir los demás marcadores). En cada muestra de `"n2_hold"` es obligatorio el marcador de `d_m == 5000`. |
| `markers[id].barrel_net_id`, `fireplace_net_id` | `list[int]` `[lo, hi]`, deben coincidir exactamente con `setup.json` | Brief §3 (`GetNetworkID`). |
| `markers[id].barrel_exists`, `fireplace_exists` | `bool` (`GetObjectByNetworkId(lo, hi) != null`) | Brief §3. Un marcador **existe** en una muestra solo si **ambos** (`barrel_exists` y `fireplace_exists`) son `true`. |

**Continuidad de muestreo (`[ASSUMPTION]`):**
- Periodo nominal: `250.0` ms (`SAMPLE_PERIOD_MS`).
- Hueco máximo admisible: `MAX_SAMPLE_GAP_MS = 600.0` ms (2,4 periodos) al inicio del intervalo (`first.t_ms - t_start`), entre muestras consecutivas (`s[i+1].t_ms - s[i].t_ms`) y al final (`t_end - last.t_ms`).
- Mínimo de muestras por parada de 20 s: `MIN_STOP_SAMPLES = 40` (≥ 2 Hz). En `n2_hold` (cuando N2 aplica): al menos `4` muestras (`N2_CONFIRM_ABSENT_SAMPLES = 4`).
- Cualquier hueco `> 600.0` ms o falta de muestras → `INVALIDO` (`exit_code = 2`).

---

## 6. `spectator_calls.jsonl` `[ASSUMPTION emisor sonda]`

Registro de cada llamada del cliente a `GetGame().UpdateSpectatorPosition(pos)` durante la corrida, en orden no decreciente de `t_ms`. Puede estar vacío solo si no hubiera ninguna llamada (lo que invalidaría H1).

```json
{"t_ms": 150000.0, "phase": "H1_500", "pos_m": [5000.0, 369.0, 10200.0]}
```

| Campo | Tipo y unidad | Regla / Origen |
|---|---|---|
| `t_ms` | `float`, ms monotónicos del arnés (orden no decreciente) | `[ASSUMPTION]`. |
| `phase` | `str` (`stop_id`, `"n2_hold"` o `"other"`) | `[ASSUMPTION]`. |
| `pos_m` | `list[float]` de 3 finitos `[x_m, y_m, z_m]`, metros | Vector pasado a `UpdateSpectatorPosition(pos)` (Brief §1-§2). |

**Reglas del oráculo sobre `spectator_calls.jsonl` (`[ASSUMPTION]`):**
- **H0:** 0 llamadas con `phase == stop_id` o `t_arrive_ms <= t_ms <= t_end_ms` (si aparece alguna → `INVALIDO`, H0 contaminado).
- **H1:** llamadas cada `500` ms nominales durante toda la parada (`MIN_H1_SPECTATOR_CALLS = 20`, hueco inicio/interior/fin `<= SPECTATOR_MAX_GAP_MS = 1200.0` ms), y cada `pos_m` a `<= SPECTATOR_POS_TOL_M = 5.0` m de `stop.cam_pos_m`.
- **N2 (cuando aplica):** 0 llamadas con `phase == "n2_hold"` o `t_stop_spectator_ms < t_ms <= n2_hold.t_end_ms` (Brief §4 N2: «se deja de llamar a `UpdateSpectatorPosition`»).

---

## 7. `server_body.jsonl` `[ASSUMPTION emisor sonda]`

Posición del cuerpo del jugador leída periódicamente en el servidor (`player.GetPosition()`) a lo largo de toda la sonda para N3, en orden no decreciente de `t_ms`.

```json
{"t_ms": 10000.0, "pos_m": [4500.0, 339.0, 10200.0]}
```

| Campo | Tipo y unidad | Regla / Origen |
|---|---|---|
| `t_ms` | `float`, ms monotónicos del arnés (orden no decreciente) | `[ASSUMPTION]`. |
| `pos_m` | `list[float]` de 3 finitos `[x_m, y_m, z_m]`, metros | Posición del cuerpo en el servidor (Brief §3, §4 N3). |

**Reglas del oráculo (N3):**
- En toda muestra: distancia euclídea 3D `dist3(pos_m, setup.p0_m) <= 0.5` m (`N3_MAX_BODY_DRIFT_M = 0.5`, Brief §4 N3). Si cualquier muestra supera `0,5` m → N3 `FALLA` (`exit_code = 2`).
- Cobertura continua desde `t_probe_start = min(stops.t_arrive_ms)` hasta `t_probe_end = max(max(stops.t_end_ms), n2_hold.t_end_ms)` (o `max(stops.t_end_ms)` si `n2_hold` es `null`): primer muestreo `<= t_probe_start + 2000.0` ms, último `>= t_probe_end - 2000.0` ms y ningún hueco interno `> 2000.0` ms (`SERVER_BODY_MAX_GAP_MS = 2000.0` `[ASSUMPTION]`, muestreo recomendado en servidor cada 500-1000 ms). Si falta cobertura → N3 `INVALIDO` (`exit_code = 2`).

---

## 8. Criterios de evaluación y salida (`informe.json`)

Criterios fijados en Brief §4 (sin cambios):
- **Marcador existente en muestra:** `barrel_exists is True and fireplace_exists is True`.
- **Visible (por parada):** el marcador existe en las **4 últimas muestras** de la parada (`VISIBLE_TAIL_SAMPLES = 4`).
- **Latencia (por parada):** `t_first_exists_ms - t_arrive_ms` hasta la primera muestra en que el marcador existe (`null` si nunca existió).
- **Latencia p95 (por hipótesis):** percentil nearest-rank `ceil(0.95 * n) - 1` sobre las 6 paradas (para `n = 6`, equivale al máximo de las 6 latencias `[ASSUMPTION]`).
- **Negativos (si cualquiera es `FALLA` o `INVALIDO` → `INVALIDO`, `exit_code = 2`; `NO_APLICA` no invalida):**
  - **N1:** `deleted_marker` borrado antes de las paradas y con `barrel_exists is False` y `fireplace_exists is False` en todas las muestras de todas las paradas de H0 y H1.
  - **N2:** solo se juzga si con H0 el marcador de 5 km **no** es visible.
    - Si con H0 el marcador de 5 km **es visible**: N2 queda **`NO_APLICA`** (`reason: "h0_5km_visible"`) y no invalida la sonda (aunque el marcador de 5 km siga existiendo durante `n2_hold` o `n2_hold` sea `null`).
    - Si con H0 el marcador de 5 km **no** es visible: con la cámara quieta sobre el marcador de 5 km (`dist3(n2_hold.cam_pos_m, H1_5000.cam_pos_m) <= 0.5` m) y 0 llamadas a `UpdateSpectatorPosition` tras `t_stop_spectator_ms`, el marcador de 5 km deja de existir (`barrel_exists is False and fireplace_exists is False`) en `<= 30000.0` ms y permanece ausente en al menos las 4 últimas muestras de `n2_hold` (si ya no existía al acabar H1 y permanece ausente en `n2_hold`, la desaparición es `0.0` ms y N2 pasa para permitir el resultado `NINGUNA`).
  - **N3:** `dist3(pos_m, p0_m) <= 0.5` m durante toda la sonda con cobertura sin huecos.
- **Decisión (solo si la evidencia es válida y N1, N2, N3 son `PASA` o `NO_APLICA`):**
  1. **Gana H0** (`exit_code = 0`): en H0 los 6 marcadores son visibles y `p95_latency_ms <= 2000.0` (`result_text = "H0"`).
  2. **Gana H1** (`exit_code = 0`): en H0 algún marcador no es visible, y en H1 los 6 marcadores son visibles con `p95_latency_ms <= 3000.0` (`result_text = "H1"`).
  3. **Ninguna de H0 y H1** (`exit_code = 1`, `status = "NINGUNA"`, `winner = null`): en cualquier otro caso válido:
     - **Zona gris de §4** (en H0 los 6 marcadores son visibles pero con `2000.0 < p95_latency_ms <= 3000.0`): se mantiene `status = "NINGUNA"`, `winner = null`, `exit_code = 1`, y el informe la nombra explícitamente en `result_text = "ninguna de H0 y H1 (zona gris: H0 visible con p95 entre 2 y 3 s)"`.
     - Resto de casos válidos sin ganador: `result_text = "ninguna de H0 y H1"`.

Salida de `evaluate(run_dir)` / `informe.json`:
```json
{
  "schema": "dsbx-burb-report/1",
  "status": "GANADOR|NINGUNA|INVALIDO",
  "winner": "H0|H1|null",
  "result_text": "H0|H1|ninguna de H0 y H1|ninguna de H0 y H1 (zona gris: H0 visible con p95 entre 2 y 3 s)|sonda invalida",
  "exit_code": 0,
  "invalid_reasons": [],
  "hypotheses": {
    "H0": {"all_visible": true, "p95_latency_ms": 500.0, "p95_latency_s": 0.5, "p95_limit_ms": 2000.0, "meets_criteria": true},
    "H1": {"all_visible": true, "p95_latency_ms": 750.0, "p95_latency_s": 0.75, "p95_limit_ms": 3000.0, "meets_criteria": true}
  },
  "table": [
    {"hypothesis": "H0", "d_m": 500, "d_km": 0.5, "visible": true, "barrel_visible": true, "fireplace_visible": true, "latency_ms": 0.0, "latency_s": 0.0, "samples": 81}
  ],
  "negatives": {
    "N1": {"status": "PASA|FALLA|INVALIDO", "reason": null, "metrics": {}},
    "N2": {"status": "PASA|FALLA|INVALIDO|NO_APLICA", "reason": null, "metrics": {}},
    "N3": {"status": "PASA|FALLA|INVALIDO", "reason": null, "metrics": {}}
  }
}
```
