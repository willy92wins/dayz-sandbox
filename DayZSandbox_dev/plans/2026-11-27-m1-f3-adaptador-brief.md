# F3: adaptador de Expansion AI (el motor de actores real, sin partida)

2026-11-27 · tarea **F3-adaptador**, rama `claude/project-thread-i1z9ir` (sobre `main` 1627463, con F3-offline 1 y 2 dentro) · spec de implementación (R25) del adaptador de Expansion del [plan de M1 v2](2026-10-26-m1-cine-v2.md) (§3 F3, decisiones #5 y #12-#15) · contrato: `product-spec.md` C1-C5 · base técnica: la implementación de S3 `e92fab7` (oráculo congelado `129c6d2`, gate offline en verde el 27-nov), que vive solo en el PC de Guillermo (rama local `claude/s3-impl24`) · v0.1.

**Por qué ahora.** F3-offline 1 y 2 dejaron el núcleo listo para hablar con un motor de actores (`DSBX_ActorEngine` y `DSBX_ActorOps`), pero el único motor disponible es el falso de las pruebas. Este brief escribe el motor real: un PBO aparte que se registra en el núcleo y traduce las órdenes de actor a Expansion AI. Lo que S3 ya reancló contra Expansion 1.9.84 (`DSBX_QA_Exp_Backend.c` de `e92fab7`) se reutiliza tal cual; lo que S3 todavía no ha medido en partida queda marcado `[verify partida]` y lo prueba el hilo de spikes.

**Proceso.** Enforce no compila en la nube. Lo que sí se prueba sin juego es la forma del adaptador: la comprobación estática nueva (§6, reglas E1-E9) con sus mutantes (§7), más el gate offline de M1 entero sin regresión. El comportamiento (que el actor llegue, que el gesto se observe) es de la partida. Por la regla del 26-nov no pasa por Sol: lo que se prueba, se prueba.

## 0. Qué es y qué no

Es:
- **dos cambios pequeños en el núcleo** (§2): `RequestGesture` recibe cuándo disparar el gesto (`g_at`, `g_t_ms`, que hoy `DSBX_ActorOps` recibe y no pasa) y el motor gana `Gestures(lid)`, para que la foto lleve los eventos de gesto (hoy `"gestures":[]` fijo);
- **el PBO del adaptador** `DayZSandbox_Expansion/` (§3-§5): `config.cpp`, el motor `DSBX_ExpansionEngine`, el observador de gestos y el registro en `MissionServer`;
- **la comprobación estática** `app/tests/test_exp_adapter_static.py` (§6) y sus mutantes (§7).

No es:
- la prueba en partida (hilo de spikes; §9 dice qué medir), el linter de Enforce (`dayz-script-validator`, DP-14, en el PC) ni el empaquetado del PBO;
- el muestreo a 10 Hz, la web de actores ni `m1_gate.py phase F3`;
- ningún cambio en el backend, el esquema, `qa/`, el contrato F2 v1.3.16 ni el formato de lectura de F3-offline-1 §2.

Trazabilidad (R20): §2 sale de C3 (gesto observado, plan #14) y de la nota `[verify S3]` de `DSBX_ActorOps.c:83`; §3 de #5; §4 de #11, #12 y #13; §5 de #14 y #15; §6 y §7 de R26. Lo que no trace a esto no entra.

## 1. Ficheros

**Se tocan solo**:
- `DayZSandbox/scripts/3_Game/DSBX_ActorEngine.c` y `DayZSandbox/scripts/3_Game/DSBX_ActorOps.c` (§2);
- nuevos: `DayZSandbox_Expansion/$PBOPREFIX$`, `DayZSandbox_Expansion/include.lst`, `DayZSandbox_Expansion/config.cpp`, `DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c`, `DayZSandbox_Expansion/scripts/5_Mission/DSBX_ExpMission.c`, `DayZSandbox_dev/app/tests/test_exp_adapter_static.py`.

No se toca nada más: ni `test_mod_static.py` (M18 y M19 tienen que seguir en verde sin editarlas), ni el backend, ni `fake_*`, ni el resto del núcleo. El núcleo sigue sin ninguna referencia a Expansion (M18).

## 2. Núcleo [EXACT]

### 2.1 `DSBX_ActorEngine.c`

Solo dos cambios en la clase base; el registro no cambia:

```c
	string RequestGesture(string lid, int gi, string emote, int atMark, int tMs) { return "expansion_unavailable"; }
	// Eventos de gesto §2.2 de F3-offline-1 de ese actor, serializados y separados por comas ("" si no hay).
	string Gestures(string lid) { return ""; }
```

`atMark` es `g_at[gi]` (índice de marca desde 0, o `-1`) y `tMs` es `g_t_ms[gi]` (milisegundos desde la creación del actor, o `-1`). Exactamente uno de los dos es `-1` (lo garantiza `scene_plan`, F3-offline-2 §2.1).

### 2.2 `DSBX_ActorOps.c`

- En `Apply`, la llamada pasa a `engine.RequestGesture(args.a_lid, gi, args.g_emote[gi], args.g_at[gi], args.g_t_ms[gi])`, y se borra el comentario `// [verify S3] el momento del gesto ...` de encima.
- En `ReadJson`, junto a cada fila incluida, `string ev = engine.Gestures(lid);` y, si no es `""`, se añade a una cadena `events` con comas igual que `rows`. El retorno pasa a `"{\"actors\":[" + rows + "],\"gestures\":[" + events + "]}"`. Con `only`, solo los eventos de ese `lid` (son los de su fila, así que `valid_actor_read` sigue pasando: cada `lid` de `gestures` tiene fila).
- Se actualiza el comentario de `ReadJson` (ya no es «gestures vacío»). Nada más.

## 3. El PBO del adaptador [EXACT]

`DayZSandbox_Expansion/$PBOPREFIX$` = `DayZSandbox_Expansion`; `include.lst` = `*.c`; `config.cpp`:

```cpp
class CfgPatches
{
	class DayZSandbox_Expansion
	{
		units[] = {};
		weapons[] = {};
		requiredVersion = 0.1;
		requiredAddons[] = {"DZ_Data", "DZ_Characters", "DayZSandbox", "DayZExpansion_Core_Scripts", "DayZExpansion_AI_Scripts"};
	};
};

class CfgMods
{
	class DayZSandbox_Expansion
	{
		dir = "DayZSandbox_Expansion";
		name = "DayZSandbox_Expansion";
		type = "mod";
		dependencies[] = {"World", "Mission"};
		class defs
		{
			class worldScriptModule
			{
				value = "";
				files[] = {"DayZSandbox_Expansion/scripts/4_World"};
			};
			class missionScriptModule
			{
				value = "";
				files[] = {"DayZSandbox_Expansion/scripts/5_Mission"};
			};
		};
	};
};
```

Es el `config.cpp` de la sonda de S3 (`qa/probe/DayZSandbox_QA_Expansion/config.cpp` de `e92fab7`) con `DayZSandbox_QA` → `DayZSandbox`. `requiredAddons` de Expansion: `[verify partida]` (S3 los reancló de los PBO instalados).

**Los dos `.c` van enteros dentro de `#ifdef EXPANSIONMODAI` ... `#endif`** (el primer código de cada fichero tras los comentarios y la última línea): sin Expansion el PBO no aporta nada y el núcleo sigue con su motor base (C5, «el núcleo carga sin el adaptador»).

**Registro** (`scripts/5_Mission/DSBX_ExpMission.c`):

```c
#ifdef EXPANSIONMODAI
modded class MissionServer
{
	protected ref DSBX_ExpansionEngine m_DsbxExpEngine;

	override void OnMissionStart()
	{
		super.OnMissionStart();
		m_DsbxExpEngine = new DSBX_ExpansionEngine();
		DSBX_ActorEngineRegistry.Register(m_DsbxExpEngine);
	}

	override void OnUpdate(float timeslice)
	{
		super.OnUpdate(timeslice);
		if (m_DsbxExpEngine)
		{
			m_DsbxExpEngine.Tick(timeslice);
		}
	}
}
#endif
```

Orden de carga: el `requiredAddons` pone el núcleo antes, así que `super.OnMissionStart()` crea el peer del núcleo y el registro ocurre en la misma llamada; el primer `hello` se arma en `DSBX_Peer.StepHello` desde `Tick` (`DSBX_Peer.c:1518`), ya después, y sale con `actor_engine = "expansion"`. `[verify partida]`.

## 4. El motor `DSBX_ExpansionEngine` [EXACT salvo lo marcado]

Fichero `scripts/4_World/DSBX_ExpEngine.c`. `class DSBX_ExpansionEngine : DSBX_ActorEngine` con `override` de `Name` (`return "expansion";`), `IsAvailable` (`return true;`), `Spawn`, `SetMarks`, `RequestGesture`, `State`, `Stop`, `Despawn` y `Gestures`, más `void Tick(float timeslice)`. Convención del núcleo: `""` es éxito; otra cadena es el código (`[a-z_]{1,24}`).

Guarda los actores en un `ref map<string, ref DSBX_ExpActor>` por `lid`. `DSBX_ExpActor : Managed` lleva: la entidad (`eAIBase`), la clase del documento (`cls`, el nombre vanilla), la posición de creación `p0`, el instante de creación, las marcas, el comportamiento, el radio, el índice de marca, `mark_st`, el estado de ROAM, los gestos y sus eventos. Los tiempos van en `tick_ms` = `g_Game.GetTickTime() * 1000.0` (como S3), y en la fila como entero.

Las constantes van en una `class DSBX_ExpConst` en el mismo fichero: `REACH_M = 1.5`, `STUCK_M = 0.25`, `STUCK_MS = 5000`, `ROAM_PAUSE_MS = 1500`, `ROAM_GIVEUP_MS = 60000`, `START_TIMEOUT_MS = 5000`, `PLAY_TIMEOUT_MS = 30000`. Todas `[verify partida]`.

### 4.1 `Spawn(lid, cls, pos, yaw, items)` (#11, #12, C1)

1. Si `lid` ya está en el mapa, `Despawn(lid)` primero (una reentrega no deja dos actores; F3-offline-2 §2.1).
2. `string engineCls = "eAI_" + cls;` y, si `!g_Game.ConfigIsExisting("CfgVehicles " + engineCls)`, devuelve `"unknown_class"`. Clase fija desde el nombre vanilla: nunca `GetQuasiRandom()` (#12).
3. Posición en el suelo: `p[1] = g_Game.SurfaceY(pos[0], pos[2])`. Creación con `g_Game.CreateObjectEx(engineCls, p, ECE_PLACE_ON_SURFACE | ECE_INITAI | ECE_NOLIFETIME | ECE_NOPERSISTENCY_WORLD)`, nunca `ECE_DYNAMIC_PERSISTENCY` (#11). `eAIBase.Cast` nulo → `"spawn_failed"`.
4. `ai.SetOrientation(Vector(yaw, 0, 0))`.
5. Un grupo por actor y facción pasiva, como S3: `eAIFaction passive = new eAIFactionPassive(); eAIGroup group = eAIGroup.CreateGroup(passive); ai.SetGroup(group);`.
6. Barrido del equipo con que nazca, como `SweepAttachments` de S3 (`DSBX_QA_X_Actor.c:1157-1185` de `e92fab7`): primero recoge en una lista todos los `GetAttachmentFromIndex(i)` de `AttachmentCount()`, después borra cada uno con `LocalDestroyEntity` o, si falla, `g_Game.ObjectDelete`.
7. Viste cada clase de `items` con `ai.GetInventory().CreateAttachment(itemClass)` (vanilla elige la ranura, `inventory.c:209` de la build 1.30.164289). Si alguna devuelve nulo: retira el actor (`Despawn`) y devuelve `"wardrobe_failed"`.
8. Lo guarda con `mark_i = -1`, `mark_st = "idle"` y sin marcas: el actor se queda donde está hasta `SetMarks`.

### 4.2 `SetMarks(lid, marks, behaviour, roam)` (#13, C2, C4)

`lid` desconocido → `"unknown_actor"`. Las marcas llegan con `y = 0`; cada una se pone en el suelo con `SurfaceY` antes de mandarla. Siempre empieza por `group.ClearWaypoints()`.

| `behaviour` | Qué manda | `mark_i` / `mark_st` |
|---|---|---|
| `HOLD` | nada más que `SetWaypointBehaviour(eAIWaypointBehavior.HALT)` | `-1` / `idle` |
| `ONCE` | `AddWaypoint` de cada marca en orden y `SetWaypointBehaviour(eAIWaypointBehavior.ONCE)` | `0` / `moving` |
| `LOOP` | igual con `eAIWaypointBehavior.LOOP` | `0` / `moving` |
| `ROAM` | deambular propio (§4.3); nunca `ROAMING` ni `ROAMING_LOCAL` (CX-02) | `-1` / `moving` |
| otro | — | devuelve `"bad_behaviour"` |

`ONCE` o `LOOP` sin marcas → `"bad_marks"` (`scene_plan` ya lo rechaza; esto solo protege el motor).

### 4.3 `Tick(timeslice)`: marcas, ROAM y gestos

Para cada actor vivo, con `pos = ai.GetPosition()` y distancias en xz:

- **ONCE y LOOP** (índice propio de Sandbox, #12: «en marca» lo decide Sandbox midiendo; el juez nunca se fía de `mark_st` para un PASA):
  - si `dist(pos, marks[mark_i]) < REACH_M`: la marca cuenta como alcanzada (para los gestos por marca, §5); en `ONCE`, si no es la última, `mark_i + 1` y `moving`; si es la última, `arrived`; en `LOOP`, `mark_i = (mark_i + 1) % n` y `moving`;
  - si no, **atasco**: si en los últimos `STUCK_MS` el actor no se ha movido `STUCK_M`, `mark_st = "unreachable"`; en cuanto vuelve a moverse, `moving`. `[verify partida]`: que la ruta imposible de S3 dé `unreachable` y que un ONCE normal nunca lo dé.
- **ROAM** (#13, CX-02, como `SendRoamDest` de S3): destinos deterministas en el anillo `[0.35, 0.75] × roam` alrededor de `p0`, con un generador congruencial sembrado con la suma de los caracteres de `lid`; cada destino se manda solo, como `ONCE` (`ClearWaypoints`, `AddWaypoint`, `SetWaypointBehaviour(eAIWaypointBehavior.ONCE)`). Al quedar a `< REACH_M`, `mark_st = "idle"` durante `ROAM_PAUSE_MS` y después el siguiente destino (`moving`). Si no llega en `ROAM_GIVEUP_MS`, el siguiente. `mark_i` siempre `-1`.
- **Gestos**: §5.

### 4.4 `State(lid)` (formato de F3-offline-1 §2.1)

`lid` desconocido → `"unknown_actor"`. Actor muerto o borrado (`!ai || !ai.IsAlive()`) → `[lid,null,null,null,null,null,[],-1,"idle",t_ms]`. Vivo: `[lid, cls, x_mm, y_mm, z_mm, yaw_mdeg, items, mark_i, mark_st, t_ms]` con:
- `cls` el nombre del documento (sin `eAI_`, #12), con `DSBX_Wire.WireText`;
- `x_mm`, `z_mm` con `DSBX_SceneWire.MetersToMmChecked(v, 0, DSBX_SceneConst.MAX_XZ_MM, out)`, `y_mm` con límites `±DSBX_SceneConst.MAX_Y_MM`, `yaw_mdeg` con `DSBX_SceneWire.YawDegToMdegChecked(ai.GetOrientation()[0], out)`; si alguna falla, devuelve `"bad_position"` (el núcleo salta la fila);
- `items` = el `GetType()` de cada `GetAttachmentFromIndex(i)`, cada uno con `WireText`.

### 4.5 `Stop(lid)` y `Despawn(lid)`

- `Stop`: `ClearWaypoints()` + `HALT`, `mark_i = -1`, `idle`; el gesto en curso o pedido termina en `canceled` con `cause = "stop"` y se retira la petición de Expansion (§5); los gestos aún sin disparar se descartan sin eventos.
- `Despawn`: como `Stop`; después `group.ClearWaypoints()`, `group.Delete()` (como `ReleaseActor` de S3), `g_Game.ObjectDelete(ai)` y lo quita del mapa. `lid` desconocido → `""` (idempotente: `actor.reset` repite).

## 5. Gestos y su observador (#14, #15, C3) [EXACT salvo lo marcado]

### 5.1 Biblioteca

Solo los ocho de `fixtures/catalog-m1.json` `emotes`, con su constante vanilla (`scripts/3_game/constants.c:366-407` de la build 1.30.164289), en un método con esta forma exacta (E7 la lee):

```c
	int EmoteId(string emote)
	{
		if (emote == "EmoteNod") return EmoteConstants.ID_EMOTE_NOD;
		if (emote == "EmoteShake") return EmoteConstants.ID_EMOTE_SHAKE;
		if (emote == "EmoteShrug") return EmoteConstants.ID_EMOTE_SHRUG;
		if (emote == "EmoteClap") return EmoteConstants.ID_EMOTE_CLAP;
		if (emote == "EmoteMove") return EmoteConstants.ID_EMOTE_MOVE;
		if (emote == "EmoteDown") return EmoteConstants.ID_EMOTE_DOWN;
		if (emote == "EmoteCome") return EmoteConstants.ID_EMOTE_COME;
		if (emote == "EmoteTauntThink") return EmoteConstants.ID_EMOTE_TAUNTTHINK;
		return -1;
	}
```

`RequestGesture` con un nombre que da `-1` → `"unknown_emote"`; `lid` desconocido → `"unknown_actor"`. **Decidido por Guillermo (2026-11-30)**: para v1.0 el catálogo lleva solo los ocho que certificó S3 (`qa/fixtures/s3_emotes.json`: nod, shake, shrug, clap, move, down, come, tauntthink, ids vanilla 58, 59, 60, 39, 52, 53, 54, 51). Los ocho de antes (Greeting, Point, Thumb, Surrender, Salute, Facepalm, Taunt, Heart) pasan a v1.1 en `backlog-post-v1.md`, tras certificarlos en partida.

### 5.2 Disparo

`RequestGesture` solo **encola** `(gi, emoteId, atMark, tMs)`; no emite nada. En `Tick`, un gesto encolado se dispara cuando: con `atMark >= 0`, esa marca ya contó como alcanzada (§4.3); con `tMs >= 0`, han pasado `tMs` desde la creación del actor. Además, solo si ningún otro gesto de ese actor está `requested` o `playing` (uno a la vez, en orden de `gi`).

Disparar: `ai.Expansion_SetEmote(emoteId, false, 0)` (sin `autoCancel`, como S3), evento `requested` y se anota el contador de callbacks en ese instante.

### 5.3 Observador

En el mismo fichero, como el de S3 (`DSBX_QA_W_Actor.c` de `e92fab7`): `modded class EmoteManager` que sobrescribe `CreateEmoteCallback` y, tras `super`, avisa con `m_Callback.DsbxOnBound(m_Player, this, m_CurrentGestureID, id)`; `modded class EmoteCB` que numera la instancia en `DsbxOnBound`, llama a `EnableStateChangeCallback()` y reenvía `OnStateChange` y `OnFinish(bool pCanceled)` (siempre tras `super`) a un receptor estático `DSBX_ExpEmoteHub`, cuyo receptor es el motor. Símbolos vanilla comprobados en la build 1.30.164289: `emotemanager.c:1-5` (`m_player`), `:691` (`CreateEmoteCallback`), `:118`, `:120` y `:144` (`m_Player`, `m_Callback`, `m_CurrentGestureID`); `human.c:362`, `:369`, `:426`, `:429`.

Transiciones (cada una emite su evento §2.2 de F3-offline-1 con `t_ms` del momento):

| Desde | Qué pasa | Evento |
|---|---|---|
| `requested` | `OnBound` del mismo actor, con `gestureId == emoteId` y una instancia nueva (posterior a la petición) | ninguno; el callback queda vinculado |
| `requested` (vinculado) | `OnStateChange` de `STATE_NONE` a otro estado | `playing` |
| `requested` o `playing` (vinculado) | `OnFinish(false)` | `finished` (si no hubo `playing`, el juez da `fin_sin_empezar`) |
| `requested` o `playing` (vinculado) | `OnFinish(true)` | `canceled`, `cause = "interrupted"` |
| `requested` | `START_TIMEOUT_MS` sin `playing` | `expired`, `cause = "timeout"` |
| `playing` | `PLAY_TIMEOUT_MS` sin fin | `expired`, `cause = "timeout"` |
| `requested` o `playing` | `Stop` o `Despawn` | `canceled`, `cause = "stop"` |

Tras cualquier terminal: `ai.Expansion_SetEmote(0, false, 0)` (CX-nv3: Expansion no limpia sola la petición sin `autoCancel`) y el callback se desvincula; un `OnStateChange` u `OnFinish` posterior de ese callback no emite nada. El combate no tiene regla propia: un gesto que el FSM no arranca acaba en `expired` (`agotado` para el juez), que es lo que pide C3. `[verify partida]`: que `playing` y `finished` salgan para los ocho; el caso combate de S3.

`Gestures(lid)` devuelve los eventos de ese actor desde su creación, en orden, serializados como `["act-01",0,"requested",12345,null]` (`cause` con `WireText` o `null`).

## 6. Comprobación estática `test_exp_adapter_static.py` (R26) [EXACT]

Fichero nuevo, `unittest`, solo stdlib. Reutiliza `_strip_comments`, `_find_class_body` y `_find_method_body` importándolos de `app.tests.test_mod_static` (no los copia). Cada regla es una función `check_eN(adapter_dir, core_dir) -> list[str]` (lista de violaciones) y hay una prueba por regla sobre el árbol real que exige `[]`. `adapter_dir` = `<repo>/DayZSandbox_Expansion`, `core_dir` = `<repo>/DayZSandbox`.

| Regla | Positivo (el árbol real pasa) | Qué la rompe |
|---|---|---|
| E1 forma | ficheros exactamente los de §1 bajo `DayZSandbox_Expansion/`; `$PBOPREFIX$` y `include.lst` de §3; en `config.cpp`, `requiredAddons` exactamente la lista de §3 en ese orden, `dependencies` = `{"World", "Mission"}` y `defs` con solo `worldScriptModule` y `missionScriptModule` y sus dos rutas | un fichero de más o de menos; quitar `"DayZSandbox"` o `"DayZExpansion_AI_Scripts"` de `requiredAddons` |
| E2 guarda | en cada `.c`, sin comentarios, la primera línea no vacía es `#ifdef EXPANSIONMODAI` y la última `#endif` | cualquier código fuera de la guarda |
| E3 motor | `class DSBX_ExpansionEngine : DSBX_ActorEngine`; `Name` devuelve `"expansion"` e `IsAvailable` `true`; los siete métodos de §4 con `override` | falta un `override`; `Name` devuelve otra cosa |
| E4 registro | en `modded class MissionServer`, `OnMissionStart` llama a `super.OnMissionStart();` antes de `DSBX_ActorEngineRegistry.Register(`; `OnUpdate` llama a `super.OnUpdate(timeslice);` y a `.Tick(timeslice)` | `Register` antes de `super`; sin `Tick` |
| E5 alta | en `Spawn`: `"eAI_" +`, `ConfigIsExisting`, `CreateObjectEx` con `ECE_INITAI`, `ECE_NOLIFETIME` y `ECE_NOPERSISTENCY_WORLD`, `eAIFactionPassive`, `eAIGroup.CreateGroup(` y `SetGroup(`, `CreateAttachment(` | quitar `ECE_NOLIFETIME`; no crear grupo |
| E6 prohibido | en todo el adaptador, sin comentarios: ni `GetQuasiRandom`, ni `ROAMING` (cubre `ROAMING_LOCAL`), ni `ECE_DYNAMIC_PERSISTENCY`, ni `ExpansionHumanLoadout`; y toda llamada `Expansion_SetEmote(` lleva `false` como segundo argumento | cualquiera de esos tokens; un `Expansion_SetEmote(id, true, 0)` |
| E7 gestos | los pares `(nombre, constante)` de `EmoteId` son exactamente los ocho de §5.1, los nombres son exactamente `emotes` de `fixtures/catalog-m1.json` y el método acaba en `return -1;`; `RequestGesture` contiene `"unknown_emote"` | un gesto de menos o de más, o con otra constante; un nombre que no está en el catálogo |
| E8 núcleo | en `DSBX_ActorEngine` (core), la firma `RequestGesture(string lid, int gi, string emote, int atMark, int tMs)` y `Gestures(string lid)` con cuerpo `return "";`; en `DSBX_ActorOps.Apply`, `args.g_at[gi]` y `args.g_t_ms[gi]` en la llamada a `RequestGesture`; en `ReadJson`, `engine.Gestures(` | la firma vieja; `ReadJson` con `"gestures\":[]"` fijo |
| E9 eventos | las causas que emite el adaptador son literales de `{"timeout", "interrupted", "stop"}`, y los estados de evento que aparecen como literal son un subconjunto de los seis de F3-offline-1 §2.2 | un literal `"cancelled"` o una causa con mayúsculas |

Las reglas E1-E9 se implementan buscando texto sobre el código sin comentarios, como M1-M19. Lo que necesiten de forma exacta (los cuerpos de §3, §5.1 y §2.1) ya está fijado arriba; lo demás, el implementador lo escribe como quiera mientras pase la regla.

## 7. Mutantes (antitautología, R26)

Script `mutants.py` en la carpeta del proyecto (`dayz-sandbox/f3adapt/`), no en el repo, como en F3-offline. Cada mutante copia el árbol a un temporal, aplica un cambio de texto y comprueba que **su** regla devuelve al menos una violación y que las demás siguen en `[]`:

| # | Mutación | Regla |
|---|---|---|
| X1 | `requiredAddons` sin `"DayZExpansion_AI_Scripts"` | E1 |
| X2 | un fichero `.c` de más en `scripts/4_World/` (fuera de la guarda) | E1 (y E2) |
| X3 | una función fuera del `#ifdef` al final de `DSBX_ExpMission.c` | E2 |
| X4 | `Name` devuelve `"none"` | E3 |
| X5 | `Register` antes de `super.OnMissionStart()` | E4 |
| X6 | sin `ECE_NOLIFETIME` | E5 |
| X7 | `eAIWaypointBehavior.ROAMING_LOCAL` en ROAM | E6 |
| X8 | `Expansion_SetEmote(emoteId, true, 0)` | E6 |
| X9 | `EmoteHeart` borrado de `EmoteId` | E7 |
| X10 | `EmotePoint` con `ID_EMOTE_THUMB` | E7 |
| X11 | `RequestGesture` del núcleo con la firma de tres argumentos | E8 |
| X12 | `ReadJson` con `gestures` vacío fijo | E8 |
| X13 | causa `"Timeout"` | E9 |

X2 rompe dos reglas a la vez; para ese mutante basta que falle E1.

## 8. Aceptación

- `python3 -m unittest discover -s app/tests -t app` en verde (las de hoy + E1-E9), con M18 y M19 sin editar.
- `npm run build`, `e2e_web.py` y `e2e_studio.py` en verde (no tocan nada de esto, pero son el gate).
- Los 13 mutantes de §7 mueren con su regla.
- `git diff --stat` solo toca los ficheros de §1 (más este brief).

## 9. Lo que mide la partida (para el hilo de spikes)

Antes de lanzar: el linter de Enforce (DP-14) sobre los dos PBO, con Expansion 1.9.84 cargado. Después, con la escena básica de cine (`escena-basica-cine.json`), el núcleo y este adaptador:
- el `hello` del servidor sale con `actor_engine = "expansion"` (orden de carga, §3);
- C1: las dos filas del `actor.apply` pasan `judge_identity` (sin equipo extra de Expansion tras el barrido);
- C2: ONCE llega y se queda; la marca imposible de S3 da `unreachable`, nunca un PASA; un ONCE normal nunca da `unreachable`;
- C3: los ocho gestos del catálogo, uno a uno, dan `requested`, `playing`, `finished`; un `actor.reset` en mitad de uno: el gesto no arranca más tarde (ningún `EmoteCB` nuevo de ese actor tras el reset); el reset retira el actor y su foto es vacía por contrato;
- C4: HOLD quieto 10 s; ROAM 10 min dentro del radio;
- C5: sin el PBO del adaptador, el `hello` sale con `"none"` y la escena con actores se rechaza con `expansion_unavailable`.

## 10. Riesgos y `[verify]`

- Las constantes de §4 y el atasco como señal de `unreachable` (§4.3) son de mesa: la partida los ajusta.
- `CreateAttachment` elige la ranura sola; si un preset pide dos prendas para la misma ranura, falla con `wardrobe_failed` (los cuatro presets de §4 de F3-offline-1 tienen una por ranura).
- El tamaño de la foto con muchos eventos de gesto frente a `WIRE_CAP` no se mide aquí: 16 actores con varios gestos cada uno podrían no caber en `actor.observe`. Va al bug-ledger si la partida lo enseña.
- ~~Los ocho gestos del catálogo no son los ocho que certifica S3 (§5.1).~~ Resuelto en v0.2a: el catálogo pasa a los de S3.

## 11. Reparto

- **Lane A, Grok** (`grok-4.6`): §2, §3, §4 y §5 (el núcleo y el PBO del adaptador). Lee la sonda de S3 como referencia.
- **Lane B, Gemini Argon**: §6 (`test_exp_adapter_static.py`) y el `mutants.py` de §7, sin ver el código de la lane A (escribe las reglas contra el brief; otra familia que el implementador, regla E9 de la otra cuenta).
- Fallback: el orquestador (Claude) escribe lo que una lane no entregue. Gate y mutantes, el orquestador en la nube.

## 13. Ronda de Sol 6.2 (28-nov) [EXACT]

Sol 6.2 revisó las normas y la fachada MCP en `f65927e` (resumen en la carpeta del proyecto `dayz-sandbox/f3adapt/sol/sol-resumen.md`): normas NO APTAS (N1, N3 y N9 BLOQ; N2, N4, N5, N7, N8, N10-N13 MAY; N6 MEN), MCP APTAS CON CAMBIOS (N14 y N17 MAY; N15 y N16 MEN). Guillermo dio el «retoma» el 27-nov a las 23:16 UTC: se arregla todo salvo **N12** (el tamaño de la foto frente a `WIRE_CAP`), que cambia la admisión de F3 y va en otra PR (bug-ledger, `bugs.md`). Cada regla nueva o endurecida lleva su mutante, que es el que Sol dio como superviviente.

### 13.1 Código (lane A)

- **N11.** `Stop` pone `rec.m_Behaviour = "HOLD"` antes de `CancelActive` (así `TickRoam` no vuelve a mandar destinos). En §9, el caso «reset en mitad de un gesto» se mide como «el gesto no arranca más tarde» (ningún `EmoteCB` nuevo de ese actor tras el reset), no como un evento `canceled/stop` en la foto: el reset retira el actor y su foto es vacía por contrato.
- **N14.** Descripción de `scene_validate` en `app/mcp/facade.py`: `"Valida una tanda contra el documento (esquema y reglas de edición) sin aplicarla y dice qué rechazo daría. No es la validación para aplicar al juego: esa la hace el backend al aprobar (actores, motor, cable)."` + `NOT_APPLY`.
- **N16.** Descripción de `scene_get`: `"Lee el documento de la escena (no el estado del juego) con su revisión, su hash y las últimas tandas con su autor. La observación de los actores en partida está en GET /api/actors/observation."` + `NOT_APPLY`.
- **N17.** `app/mcp/CO-10.md`: el backend HTTP en `8765` (el puerto por defecto de `server.py`) y el bridge en su `8766` por defecto: el paso 1 pasa a `--port 8765`, las URL de los pasos 2 y 5 a `:8765`, y la nota del paso 3 a `"port": 8765`.

### 13.2 Normas (lane B), en `test_exp_adapter_static.py` y `test_mod_static.py`

| Hallazgo | Regla | Qué exige (además de lo de §6) | Mutante nuevo (sobrevivía) |
|---|---|---|---|
| N1 | E1 | `requiredAddons` dentro del cuerpo de `class CfgPatches` → `class DayZSandbox_Expansion`; `dependencies` y `defs` dentro de `class CfgMods` → `class DayZSandbox_Expansion` | X14: `class CfgMods` → `class CfgWrong` |
| N2 | E2 | ningún `#else` ni `#elif` al nivel exterior de la guarda | X15: el `#endif` final de `DSBX_ExpMission.c` → `#else`, una clase, `#endif` |
| N3 | E3 | cada `override` tiene la misma lista de tipos de parámetros y el mismo tipo de retorno que el método de `DSBX_ActorEngine` del núcleo | X16: `int atMark` → `float atMark` en el `override` |
| N3 | E4 | `m_DsbxExpEngine = new DSBX_ExpansionEngine();` y `Register(m_DsbxExpEngine)` en `OnMissionStart`; en `OnUpdate`, `m_DsbxExpEngine.Tick(timeslice)` dentro de un `if (m_DsbxExpEngine)` | X17: `Register(null)`; X18: `if (!m_DsbxExpEngine)` |
| N4 | E5 | en `Spawn`, `SweepAttachments(ai);` antes del primer `CreateAttachment(`, y el tercer argumento de `CreateObjectEx` es `flags` con `int flags = ECE_PLACE_ON_SURFACE \| ECE_INITAI \| ECE_NOLIFETIME \| ECE_NOPERSISTENCY_WORLD;` | X19: sin `SweepAttachments(ai);`; X20: `CreateObjectEx(engineCls, p, ECE_PLACE_ON_SURFACE)` |
| N5 | E10 (nueva) movimiento | `Tick` llama a `TickMarks(rec, pos);`, `TickRoam(rec, pos);` y `TickGestures(rec);`; en `SetMarks`, la rama `ONCE` usa `eAIWaypointBehavior.ONCE` y la otra `eAIWaypointBehavior.LOOP`; `SendRoamDest` usa `0.35 + 0.4 *` y `rec.m_Roam * frac` | X21: sin `TickMarks(rec, pos);`; X22: LOOP → ONCE en `SetMarks`; X23: `rec.m_Roam * (1.0 + frac)` |
| N6 | X7, X8 | X7 muta `ONCE` → `ROAMING_LOCAL` en `SendRoamDest`; X8 muta `false` → `true` en el `Expansion_SetEmote` de `FireGesture` | — |
| N7 | E7 | el cuerpo de `EmoteId` es exactamente el de §5.1 salvo espacios | X24: `emote = "EmoteGreeting";` antes del primer `if` |
| N8 | E8 | la llamada exacta `engine.RequestGesture(args.a_lid, gi, args.g_emote[gi], args.g_at[gi], args.g_t_ms[gi])`, y en `ReadJson`, `engine.Gestures(lid)` dentro del bucle, después de añadir la fila | X25: `args.g_t_ms[gi] * 0`; X26: `engine.Gestures(only)` |
| N9 | E9 (reescrita) | se quita la lista global de literales. Cada llamada `Emit(` o `FinishGesture(` con estado literal lleva un par válido: `requested`, `playing` y `finished` con `""`; `canceled` y `expired` con `"interrupted"`, `"timeout"` o `"stop"`, o con la variable `cause`. En `modded class EmoteCB`, `OnStateChange` y `OnFinish` reenvían al motor (`.OnState(` y `.OnFinish(`) tras `super` | X27: sin el `.OnState(` de `OnStateChange`; X28: `Emit(rec, g.m_Gi, "playing", "")` → `"done"`; X29: el primer `FinishGesture(rec, g, "expired", "timeout")` → `""` |
| N10 | E11 (nueva) fila | en `State`, la fila se arma con `lidJson`, `clsJson`, `xJson`, `yJson`, `zJson`, `yawJson`, `itemsJson`, `miJson`, `stJson`, `tJson` en ese orden; y la fila de muerto es exactamente `"[" + lidJson + ",null,null,null,null,null,[],-1,\"idle\"," + tJson + "]"` o equivalente con el mismo texto resultante | X30: `xJson` y `zJson` cambiados de sitio |
| N11 | E12 (nueva) parada | `Stop` contiene `rec.m_Behaviour = "HOLD";` antes de `CancelActive(rec, "stop");`; `Despawn` contiene `CancelActive(rec, "stop");`, `g_Game.ObjectDelete(rec.m_Ai);` y `m_Actors.Remove(lid);` | X31: sin `CancelActive` en `Stop`; X32: sin `ObjectDelete` en `Despawn` |
| N13 | M19 | tras `peer.FinishEntry(entry, "rejected", "expansion_unavailable", "{}");` viene `return;` dentro del mismo bloque | X33: sin ese `return;` (lo corre el mutante de `test_mod_static`, como A13) |

Las reglas nuevas entran en `ALL_CHECKS` y cada una tiene su prueba sobre el árbol real. Los mutantes X14-X33 van en `plans/f3adapt-mutants.py` con el mismo criterio (muere si falla su regla y las demás no; X15 puede tumbar E2 sola). X33 se añade allí también, ejecutando `check_m19`.

### 13.3 Fachada MCP (lane B)

- **N14 y N15.** Prueba nueva en `app/tests/test_co.py`, clase `FachadaMcp`: con la escena de cine, `act-01` pasa de `ONCE` a `HOLD` dejando su gesto en `at: 2`; `scene_validate` da `ok` (es el documento) y la validación para aplicar (`validate_for_apply` con `actor_engine="expansion"`) da `actor_invalid` en `/entities/0/gestures/0/at`. Y una edición de gesto de `act-01` por `scene_ops` aceptada, más un conflicto sobre una marca de `act-01` editada antes por la persona, que vuelve `isError`, `conflict` y la tanda humana en `changes_since_last_call`.

## 12. Cambios

| Versión | Cambio |
|---|---|
| v0.1 | Borrador del 27-nov, desde S3 `e92fab7`. |
| v0.1a | Implementado el 27-nov: lane A (§2-§5) Grok `grok-4.6`, 3 min 49 s, 0,66 USD, 5 dudas en `plans/f3adapt-laneA-dudas.md`, ninguna cambia el brief; lane B (§6, §7) Gemini `gemini-4-argon-high`, 7 min 47 s, a ciegas del código de A. Las dos entregas entraron sin tocar (4bd771f). El orquestador corrigió dos cosas: E9 de la lane B marcaba como causas el literal `"null"` de `causeJson` y el estado interno `"done"` del gesto (ni uno ni otro sale en un evento), así que el regex de asignación ignora las variables `*Json` y `"done"` entra en la lista blanca; y la prueba `test_t_m18_nucleo` de `test_mod_static.py`, que muta la firma vieja de `RequestGesture`, pasa a la firma de §2.1 (§1 decía «sin editar»: la firma nueva la obliga; es la única línea cambiada). **Medido en la nube:** E1-E9 y M1-M19 en verde; los 13 mutantes de §7 mueren con su regla (`python3 plans/f3adapt-mutants.py`). |
| v0.1b | Linter de Enforce en el PC de Guillermo (con Expansion, CF y Dabs): 0 errores en los dos PBO y un aviso ES-FORMULA-TOO-COMPLEX en `State` (concatenación de 21 términos), partida en cuatro pasos sin cambiar la salida. Riesgos nuevos para §9: la marca imposible de S3 cae en el mar y el actor nada, así que puede no dar nunca `unreachable`; en ese PC Expansion Core es 1.9.85 y Animations 1.9.79, no 1.9.84. |
| v0.2 | Ronda de Sol 6.2 en §13: N1-N11, N13-N17 aplicados en código, normas, mutantes X14-X33 y fachada MCP; N12 al bug-ledger. |
| v0.2a | Decisión de Guillermo (2026-11-30): catálogo de gestos de v1.0 = los 8 de S3 (EmoteNod, EmoteShake, EmoteShrug, EmoteClap, EmoteMove, EmoteDown, EmoteCome, EmoteTauntThink); los 8 anteriores a v1.1. Cambio 1:1 de nombres en catálogo, validador, tabla `EmoteId`, tests, fixture y mutantes. |
| v0.2b | Partida del 2026-12-01 en el portátil sin cliente: hello, C1, C2 y C5 pasan; C3 (gestos en `playing` sin `finished`) y C4 (ROAM quieto) fallan. Causa más probable, por fuentes de Expansion y por S3: sin jugador cerca el actor entra en `Dormant` a los ~550 ms (`DisableSimulation(true)`) y no anda ni acaba gestos; S3 lo resolvió despertándolo (`DsbxWakeActor`). El adaptador hace lo mismo con `DsbxExpWake` (al crear, en cada `Tick` y antes de `Expansion_SetEmote`), regla E13 y mutantes X34-X37. Se repite §9 sin cliente; si C3/C4 siguen fallando, con cliente. |
| v0.2c | Partida r3 sobre 2243a33 sin cliente: hello, C1, C2, C5 y C3 (8 gestos) PASAN. C3 reset INCONCLUSO (sin identidad de actor en los EmoteCB): el adaptador imprime `[DSBX] exp_spawn lid= ent=` al crear y `[DSBX] exp_emotecb lid= ent= gesture= inst= t=` en cada EmoteCB, también de un actor ya retirado (lid `-`); el runner cruza por `ent`. C4 ROAM FALLA (9,8 m y 2 paradas en 10 min con 13 muestras): ROAM manda ahora ONCE con dos marcas (posición actual y destino), como el SendRoamDest de S3; y el juez `judge_roam` pide muestras cada ≤ 1 s (`max_gap_ms`), así que 13 muestras en 10 min no bastan para medir recorrido ni paradas. Las cotas de 40 m y 4 paradas no cambian. Regla E14, mutantes X38-X40. |
