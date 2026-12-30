# Grabar en más mapas que Chernarus — brief (2026-12-30)

Estado de partida: `main` 14d0c39 (tras #102). Objetivo: que el Studio arranque, valide,
pinte y grabe escenas en cualquier mundo de DayZ, no solo `chernarusplus`.

## 1. Inventario: qué está atado a Chernarus hoy

| # | Sitio | Atadura | Gravedad |
|---|-------|---------|----------|
| A1 | `app/launcher/studio.py:38` `MISSION = "dayzOffline.chernarusplus"` | misión fija: búsqueda de DayZ Server (`has_mission`), copia vanilla, `template=` del `serverDZ.cfg`, `-mission=` | **bloquea** |
| A2 | `app/launcher/studio.py:500` `worlds_chernarusplus_data.pbo` y `:553` `chernarus.png` | imagen del mapa solo de Chernarus | degrada (sale cuadrícula) |
| A3 | `app/backend/validate.py:168` `doc["map"] != "chernarusplus"` → «Mapa no soportado en M1» | rechaza toda escena de otro mapa | **bloquea** |
| A4 | `app/backend/validate.py:8,113` `MAP_SIZE = 15360` / `out_of_map` | límites de coordenadas fijos | **bloquea** en mapas mayores, deja pasar basura en menores |
| A5 | `schemas/scene.schema.json:32,57` `const: chernarusplus`, `maximum: 15360` | mismo contrato en el esquema | **bloquea** |
| A6 | `app/backend/server.py:579-580` `chernarus.json/png` | `/api/map` sirve un solo mapa | degrada |
| A7 | `app/web/src/panels/MapPanel.tsx:15` `DEFAULT_WORLD_M = 15360`, `:707` alt «Mapa satélite de Chernarus», `en.ts:250` | ya lee `world_size_m` de `/api/map`; solo el valor por defecto y el texto | menor |
| A8 | `tools/mapa_satelite.py` (`GRID_SIZE = 32`, `WORLD_SIZE_M = 15360`, PBO por defecto) y `tools/verificar_mapa.py` | rejilla de teselas y tamaño fijos; puntos certificados solo de Chernarus | degrada |
| A9 | Fixtures y pruebas (`fixtures/*.json`, `test_validate`, `test_store`, `test_map`, `fake_mod.py` con `"map": "chernarus"`) | todo da por hecho Chernarus | pruebas |

Lo que **ya** es independiente del mapa (verificado en código):

- El mod lee el mundo del juego: `DSBX_Peer.c:423-426` `GetWorldName` + `GetWorldSize`, y lo manda en el hello (`map`, `world_size`). En partida real el hello dice `"map": "chernarusplus"`, `world_size: 15360` (evidencias F2P/F1b).
- Mod y backend en vivo ya validan coordenadas con el `world_size` del hello (`DSBX_SceneOps.c EffectiveWorldSize`, `scene_plan.py`, `scene_live.py _world_size_locked`, `camera_live.py`).
- El catálogo de clases depende del modset, no del mapa.

Conclusión: el trabajo es de lanzador + backend + herramienta de imagen; el mod no cambia.

## 2. Diseño

Cambiar de mapa exige reiniciar el servidor (decisión de octubre, sigue siendo así), así que
**el mapa se elige al arrancar**, no en caliente.

- **D1 Lanzador** `--map <mundo>` (por defecto `chernarusplus`). La misión es `dayzOffline.<mundo>` del DayZ Server, o `--mission <carpeta>` para mapas de comunidad que traen su propia misión (más su mod en `--mods`). La copia de misión, el `serverDZ.cfg` y `-mission=` usan el mundo elegido. Cada mundo tiene su misión copiada (`mission/<misión>`); no se pisan entre sí.
- **D2 Backend** `map` de la escena: cadena `^[a-z0-9_]{1,64}$` (comparación en minúsculas). El validador estático deja de fijar el mapa y el tamaño (cota estática 99 999 m, la del wire). Con servidor conectado, aplicar una escena cuyo `map` no case con el `map` del hello falla con **`map_mismatch` (409)** y no manda nada al juego. `out_of_map` en vivo ya usa el `world_size` del hello.
- **D3 Imagen** `data/map/<mundo>.png|json`; `/api/map` sirve la del mundo del hello (o la de `--map` sin juego). Sin imagen → cuadrícula del tamaño correcto (ya existe). `mapa_satelite.py --world <mundo> --world-size <m>`: la rejilla de teselas se deduce de los nombres `layers/s_AAA_BBB_lco.paa` del PBO, no se fija a 32.
- **D4 Web** texto «Mapa satélite de {mundo}», tamaño por defecto el del hello; escena nueva toma el mapa del servidor.

## 3. Criterios verificables (R26) — pruebas congeladas antes de implementar

| Id | Prueba | Positivo | Negativo |
|----|--------|----------|----------|
| MM1 | `test_validate` | escena `map: "enoch"` con x=12000 valida sin servidor | `map: "Enoch!"` → `bad_value`; x=100000 → `out_of_map` |
| MM2 | `test_scene_live` (fake_mod hello `map: enoch, world_size: 12800`) | aplicar escena `enoch` → `done` | aplicar escena `chernarusplus` → 409 `map_mismatch`, 0 órdenes al mod; x=13000 → `out_of_map` |
| MM3 | `test_map` | con `enoch.png/json` y hello `enoch`, `/api/map` da `world_size_m: 12800` | hello `enoch` sin imagen → 404 `map_missing` aunque exista `chernarusplus.png` |
| MM4 | `test_launcher` (dry-run) | `--map enoch` → `-mission=…dayzOffline.enoch`, `template="dayzOffline.enoch"` | `--map nolohay` → FALLO legible, exit ≠ 0, nada copiado |
| MM5 | `test_mapa_satelite` | PBO sintético de rejilla 16×16 → PNG de 16·120 px, json con el `world_size` dado | PBO con teselas que faltan → exit ≠ 0 |
| MM6 | compatibilidad | todas las pruebas y fixtures de Chernarus siguen verdes sin tocarlas (salvo el nombre de fichero de la imagen, con migración `chernarus.png` → `chernarusplus.png`) | — |
| MM7 | web | `MapPanel` ya toma `world_size_m` de `/api/map` (verificado), así que no hace falta prueba nueva; solo el texto alternativo pasa a «Mapa satélite» sin nombre fijo | — |

Partida real (una sola tanda, al final): arrancar con `--map enoch` (o el mapa elegido), aplicar
una escena con un actor y una cámara, grabar una toma, y comprobar hello, lectura y PNG. Mapa
satélite certificado por mundo (como S-mapa) queda para después: sin certificar, la imagen se
marca «sin verificar».

## 3b. Pruebas congeladas (escritas 2026-12-30)

`app/tests/test_mas_mapas.py`, 31 pruebas: en `main` fallan 19 y pasan 12 (controles de
compatibilidad). Las implementaciones **no tocan ese fichero**. Los hello falsos de
`fake_mod.py`, `test_bridge.py` y `test_scene_live.py` pasan de `"chernarus"` a `"chernarusplus"`,
que es lo que manda el juego de verdad; con eso la suite de `main` sigue igual.

Fallos previos en `main` en Linux, ajenos a esto (bug-ledger): `test_catalog_actores` (import
`backend`), `test_launcher` Doctor.test_doctor_writes_nothing (`ctypes.WinDLL`) y dos de
StartEndToEnd. Se comparan contra `main`, no se arreglan aquí.

### Contrato que fijan las pruebas

- `validate(doc, catalog, world_size=None)`: `map` casa `^[A-Za-z0-9_]{1,64}$` (si no, `bad_value` en `/map`); cota de x/z = `world_size` si se pasa, si no 15360 para `chernarusplus` (en minúsculas) y 99999 para el resto. Esquema: `map` con `pattern` `^[A-Za-z0-9_]{1,64}$`, sin `const`.
- `SceneLive.prepare_apply_locked`: si el hello trae `map` y no casa (en minúsculas) con `doc["map"]`, devuelve `map_mismatch` 409, puntero `/map`, mensaje con los dos nombres, sin orden ni evento. `map_mismatch: 409` en `scene_plan.HTTP_STATUS` y en `server.STATUS`.
- `/api/map` y `/api/map/image`: mundo = `bridge.peers["server"]["map"]` si hay servidor vivo, si no `backend.map_world` (config `map`, por defecto `chernarusplus`). Ficheros `<mundo>.json|png` en `map_dir`; para `chernarusplus` vale también el antiguo `chernarus.*`. Nombre de mundo fuera del patrón → 404 `map_missing`. Si el json no trae `world_size_m`, se rellena con el `world_size` del hello y `m_per_px = world_size / px`.
- Lanzador: `--map` (patrón de arriba, si no argparse sale con 2; por defecto `chernarusplus`) y `--mission <carpeta>` opcional. `Paths` lee `getattr(args, "map", None) or "chernarusplus"`. Misión `dayzOffline.<mundo>` en `home/mission/`, una por mundo; `template=` y `-mission=` la usan; `backend.json` guarda `map`. El diagnóstico `server` falla si no hay misión para ese mundo y el mensaje nombra el mundo. `build_map` usa `worlds_<mundo>_data.pbo` y pasa `--world <mundo>`; la imagen se busca como `<mundo>.png`. `studio.MISSION` se queda como el valor de Chernarus.
- `mapa_satelite.py --world <mundo> [--world-size <m>]`: con `--world` distinto de `chernarusplus` la rejilla n×n se deduce de las teselas `layers/s_AAA_BBB_lco.paa` (n = índice mayor + 1; si falta alguna, error que la nombra y no se escribe nada). Escribe `<mundo>.png|json`; sin `--world-size` el json no lleva `world_size_m` ni `m_per_px`. Sin `--world` todo sigue como hoy.

## 4. Orden

1. Pruebas rojas MM1-MM7 (Claude).
2. Implementación contra las pruebas congeladas → **DeepSeek en el GB10** (perfil `ds-implementador`), dos lanes: (a) backend + validador + esquema, (b) lanzador + `mapa_satelite`. Web (D4) es pequeño, va con (a).
3. Mutantes sobre `map_mismatch` y `--map`; gate offline completo.
4. Tanda en partida en el portátil.

## 5. Abierto

- Mapas: Guillermo eligió «cualquiera, sin priorizar» (2026-12-30): soporte genérico, partida de prueba en Livonia (`enoch`).
- Mapa satélite de mapas de comunidad: su PBO de datos puede no seguir el patrón `layers/s_AAA_BBB_lco.paa`; si no, cuadrícula.
