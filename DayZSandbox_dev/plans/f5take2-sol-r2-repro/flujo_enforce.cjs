// Ejecuta cuerpos del commit bajo Node con dobles mínimos del motor.
// Es una prueba de flujo y de reloj inyectado. No ejecuta la VM de DayZ.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const repo = path.join(__dirname, "..", "..", "..");
const mission = "DayZSandbox/scripts/5_Mission/";
const game = "DayZSandbox/scripts/3_Game/";
const server = mission + "DSBX_TakeServer.c";
const client = mission + "DSBX_TakeClient.c";
const camera = mission + "DSBX_CamClient.c";
const expansion = "DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c";

function method(file, name) {
  const source = fs.readFileSync(path.join(repo, file), "utf8");
  const sig = new RegExp("^\\s*(?:(?:override|protected) )?(?:(?:void|string|bool|int|float) )?" + name +
    "\\(([^)]*)\\)\\s*\\{", "m").exec(source);
  assert(sig, name + " no encontrado");
  const start = sig.index + sig[0].length;
  let depth = 1;
  let end = start;
  while (depth) {
    if (source[end] === "{") depth++;
    if (source[end] === "}") depth--;
    end++;
    assert(end <= source.length, name + " no se pudo delimitar");
  }
  const args = sig[1].trim().split(/, */).filter(Boolean).map(s => s.split(/ +/).at(-1));
  const body = source.slice(start, end - 1)
    .replace(/^(\s*)(?:int|float|bool|string|vector|array<(?:Man|vector)>|PlayerBase|JsonSerializer|DSBX_\w+|eAIGroup|Param\d<[^>]+>) (\w+) =/gm, "$1let $2 =")
    .replace(/^(\s*)string (\w+);/gm, "$1let $2;")
    .replace(/new array<(?:Man|vector)>\(\)/g, "array([])")
    .replace(/foreach \(string (\w+), DSBX_SceneState (\w+) : ([^\)]+)\)/g, "for (const [$1, $2] of $3)")
    .replace(/new (Param\d)<[^>]+>/g, "new $1")
    .replace(/\bnew DSBX_SceneGen\(/g, "newSceneGen(")
    .replace(/\bfor \(int /g, "for (let ")
    .replace(/\(int\)/g, "");
  return Function(...args, "with (this) {\n" + body + "\n}");
}

const array = (items) => ({
  Count: () => items.length, Get: (i) => items[i], Insert: (v) => items.push(v), Clear: () => { items.length = 0; },
  Find: (v) => items.indexOf(v),
});
const map = (pairs = []) => {
  const index = new Map(pairs);
  return Object.assign(index, {Get: index.get.bind(index), Set: index.set.bind(index), Contains: index.has.bind(index)});
};
const values = (a) => Array.from({length: a.Count()}, (_, i) => a.Get(i));
Number.prototype.ToString = Number.prototype.toString;
String.prototype.Length = function () { return this.length; };
String.prototype.Get = String.prototype.charAt;
String.prototype.IndexOf = String.prototype.indexOf;

let failures = 0;
function check(label, run) {
  if ((process.argv.includes("--roam") && label !== "ROAM") ||
      (!process.argv.includes("--roam") && label === "ROAM")) return;
  try {
    console.log("PASS " + label + " — " + run());
  } catch (error) {
    failures++;
    console.error("FAIL " + label + "\n" + error.stack);
  }
}
function param(...items) {
  items.forEach((v, i) => { this["param" + (i + 1)] = v; });
}
const rpc = {
  DSBX_RPC_TAKE_READY: "ready", DSBX_RPC_TAKE_CAM_ACK: "cam_ack",
  DSBX_RPC_TAKE_STOP_KEY: "stop_key", DSBX_RPC_TAKE_STOP_ACK: "stop_ack",
  DSBX_RPC_TAKE_GO: "go", DSBX_RPC_TAKE_END: "end", Param2: param, Param3: param, Param4: param,
};
const numbers = {Round: Math.round};
const msgContext = (...values) => ({
  Read: (p) => { values.forEach((v, i) => { p["param" + (i + 1)] = v; }); return true; },
});

function world(behaviour = "ONCE", withGroup = true) {
  let now = 100;
  let alive = true;
  let available = true;
  const events = [];
  const group = {
    ClearWaypoints: () => events.push(["clear"]),
    AddWaypoint: (p) => events.push(["waypoint", p]),
    SetWaypointBehaviour: (mode) => events.push(["mode", mode]),
  };
  const actor = {
    m_Lid: "actor",
    m_Ai: {
      IsAlive: () => alive, GetPosition: () => [0, 0, 0],
      DsbxExpWake() {}, DsbxIsAwake: () => true,
      GetGroup: () => withGroup ? group : null,
    },
    m_Behaviour: behaviour, m_Marks: array([[1, 0, 1]]),
    m_Gestures: array([]),
  };
  const engine = {
    m_Actors: map([["actor", actor]]), m_TakeFtoSaved: false, m_SavedFto: 0,
    eAIBase: {s_eAI_FTO: 2}, eAIWaypointBehavior: {HALT: "HALT", ONCE: "ONCE", LOOP: "LOOP"},
    RestoreTakeFto: method(expansion, "RestoreTakeFto"), HaltGroup: method(expansion, "HaltGroup"),
    TakeMarks: method(expansion, "TakeMarks"), TickRoam: method(expansion, "TickRoam"),
    SendRoamDest: method(expansion, "SendRoamDest"), DSBX_ExpConst: {REACH_M: 1.5, ROAM_GIVEUP_MS: 60000},
    NextRnd: () => 0.5, Math: {PI2: Math.PI * 2, Cos: Math.cos, Sin: Math.sin}, Vector: (...p) => p,
    NowMs: () => now, DistXZ: (p, q) => Math.hypot(p[0] - q[0], p[2] - q[2]),
    IsAvailable: () => available, CancelActive() {},
    DSBX_Wire: {WireText: JSON.stringify},
    State(id) {
      events.push(["state", id]);
      const rec = this.m_Actors.Get(id);
      if (!rec) return "unknown_actor";
      if (!rec.m_Ai || !rec.m_Ai.IsAlive()) {
        return JSON.stringify([id, null, null, null, null, null, [], -1, "idle", 0]);
      }
      return JSON.stringify([id, "clase", 0, 0, 0, 0, [], 0, "idle", 0]);
    },
  };
  for (const name of ["TakePrepare", "TakeGo", "Stop"]) {
    const body = method(expansion, name);
    engine[name] = function (...args) {
      const result = body.apply(this, args);
      events.push([name, ...args, result]);
      return result;
    };
  }
  const peer = {
    NowMs: () => now, GetTickFrame: () => 42, m_Epoch: "e",
    IsLeaseExpired: (t) => t > 1000,
  };
  const g_Game = {
    RPCSingleParam(_target, type, p) { events.push([type, p]); },
    GetTickTime: () => now / 1000,
    SurfaceY: () => 0,
  };
  engine.g_Game = g_Game;
  const identity = {GetId: () => "dir"};
  const director = {
    GetAllowDamage: () => true, SetAllowDamage: (v) => events.push(["damage", v]),
    GetIdentity: () => identity, IsAlive: () => true,
  };
  g_Game.GetPlayers = players => players.Insert(director);
  const take = {
    ...rpc, m_State: "preparada", m_TakeId: "tk", m_Origin: "", m_Epoch: "e",
    m_ReadyEpoch: "e", m_ReadyTakeId: "tk", m_ReadyCamHash: "h", m_DurMs: 2000,
    m_DirectorIdentity: identity, m_DirectorUid: "dir",
    m_HadGo: false, m_GoFrame: 0, m_GoMs: 0, m_TMs: 0, m_DamageSaved: false, m_Director: director, m_Bad: array([]),
    m_ActorLids: array(["actor"]), m_TakeSceneGen: null, m_TakeWorldGen: null,
    m_PrevTakeId: "", m_PrevHadGo: false, m_PrevSkewJson: "", m_CamLoMs: -1, m_CamHiMs: -1,
    NowMs: () => now, g_Game, Math: numbers, array, PlayerBase: {Cast: x => x},
    DSBX_Wire: {WireText: JSON.stringify},
    DSBX_TakeActorMark: function () {},
    JsonSerializer: function () {
      this.ReadFromString = (out, raw) => { Object.assign(out, JSON.parse(raw)); return true; };
    },
    DSBX_Peer: {s_ServerPeer: peer}, DSBX_ActorEngineRegistry: {Get: () => engine},
    onRpc: method(server, "OnRpc"), Tick: method(server, "Tick"),
    Prepare: method(server, "Prepare"), Go: method(server, "Go"), Arm: method(server, "Arm"),
    BuildSkewJson: method(server, "BuildSkewJson"), ReadJson: method(server, "ReadJson"),
    EndTake: method(server, "EndTake"), Shutdown: method(server, "Shutdown"),
  };
  return {take, engine, actor, peer, events, alive: (v) => { alive = v; }, available: (v) => { available = v; },
    now: (t) => { now = t; }};
}

function sceneWorld() {
  const w = world();
  Object.assign(w.take, {m_State: "ninguna", m_TakeId: "", m_ActorLids: array([])});
  const states = map();
  Object.assign(w.peer, {m_Scene: {m_Scenes: states}, m_ActorOps: {
    m_Lids: array([]), m_LidDoc: map(), m_LidRev: map(), m_LidHash: map(), array,
    Vector: (...p) => p,
    Apply: method(game + "DSBX_ActorOps.c", "Apply"),
    ReadJson: () => "{}",
    CountLidsForGeneration: method(game + "DSBX_ActorOps.c", "CountLidsForGeneration"),
    GetLidsForGeneration: method(game + "DSBX_ActorOps.c", "GetLidsForGeneration"),
  }});
  w.peer.FinishEntry = (_entry, status, reason) => assert.equal(status, "done", reason);
  w.engine.Spawn = (id) => {
    w.engine.m_Actors.Set(id, {...w.actor, m_Lid: id});
    return "";
  };
  w.engine.SetMarks = (id, marks, mode) => {
    Object.assign(w.engine.m_Actors.Get(id), {m_Marks: marks, m_Behaviour: mode});
    return "";
  };
  const noop = () => {};
  const publish = method(game + "DSBX_SceneOps.c", "StepPublish");
  const initGen = method(game + "DSBX_Scene.c", "DSBX_SceneGen");
  w.apply = (doc, rev, hash, op, ids) => {
    const state = states.Get(doc) || {
      RemovePendingOrder: noop, SetCheckpoint: noop, SetLast: noop,
    };
    states.Set(doc, state);
    publish.call({
      m_World: {GetEpoch: () => "e"}, m_OrderEpoch: "e", m_DocId: doc,
      m_TargetGenN: (state.m_GenN || 0) + 1, m_Session: "s", m_OpId: op,
      m_Rev: rev, m_DocHash: hash, m_PlanSha256: "plan", m_CheckpointRows: [],
      m_Scene: {GetSceneState: () => state, PrunePending: noop, ClearRetention: noop},
      DSBX_SceneWire: {ObsCheckpointJson: noop, SceneReadJson: noop}, FinishActive: noop,
      newSceneGen: (...args) => {
        const result = {m_Session: "", m_OpId: "", m_Rev: 0, m_Hash: "", m_PlanSha256: "", m_Spent: false};
        initGen.apply(result, args);
        return result;
      },
    }, w.peer);
    for (const id of ids) {
      w.peer.m_ActorOps.Apply(w.peer, {}, w.engine, {
        a_lid: id, a_cls: "clase", doc_id: doc, rev, hash, a_items: array([]),
        a_x_mm: 0, a_z_mm: 0, a_yaw_mdeg: 0, a_roam_mm: 0, a_behaviour: "ONCE",
        mk_x_mm: array([1000]), mk_z_mm: array([1000]),
        g_emote: array([]), g_at: array([]), g_t_ms: array([]),
      });
    }
    return state.m_Generation;
  };
  w.prepare = (id, rev = 9, hash = "actual") => w.take.Prepare(w.peer, {
    take_id: id, rev, hash, dur_ms: 2000,
  });
  w.bad = () => JSON.parse(w.take.ReadJson()).take.bad;
  return w;
}

check("SOL-02 lease en preparada", () => {
  const w = world();
  assert.equal(w.engine.TakePrepare("actor"), "");
  w.now(3000);
  w.take.Tick(0.01);
  assert.equal(w.take.m_State, "parada");
  assert.equal(w.take.m_Origin, "hombre_muerto");
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 2);
  w.take.Shutdown();
  assert.equal(w.events.filter(([type]) => type === "end").length, 1);
  return "lease → parada:hombre_muerto, FTO 2; Shutdown posterior no repite END";
});
check("SOL-02 Shutdown en preparada", () => {
  const w = world();
  w.engine.eAIBase.s_eAI_FTO = 3;
  assert.equal(w.engine.TakePrepare("actor"), "");
  w.take.Shutdown();
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 3);
  assert.equal(w.take.m_State, "parada");
  assert.equal(w.events.filter(([type]) => type === "Stop").length, 1);
  return "restaura el FTO previo (3) y llama Stop";
});
check("SOL-02 rollback parcial", () => {
  const w = sceneWorld();
  w.apply("doc", 9, "actual", "op-1", ["actor", "otro"]);
  const original = w.engine.TakePrepare;
  w.engine.TakePrepare = function (id) {
    if (id === "otro") return "unknown_actor";
    return original.call(this, id);
  };
  assert.equal(w.prepare("tk"), "");
  assert.deepEqual(w.bad(), ["marks"]);
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 2);
  assert.deepEqual(w.events.filter(([type]) => type === "Stop"), [["Stop", "actor", ""]]);
  return "falla el segundo actor → Stop solo del primero, FTO 2 y bad=[marks]";
});
check("SOL-02 lease en armada", () => {
  const w = world();
  w.engine.TakePrepare("actor");
  assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "");
  w.now(1100);
  w.take.Tick(0.01);
  w.take.EndTake("parada", "web");
  assert.equal(w.take.m_Origin, "hombre_muerto");
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 2);
  assert.deepEqual(w.events.filter(([type]) => type === "damage"), [["damage", false], ["damage", true]]);
  assert.equal(w.events.filter(([type]) => type === "end").length, 1);
  return "FTO 2, daño restaurado una vez, un TAKE_END";
});
check("SOL-01 GO abortado", () => {
  for (const cause of ["dead", "engine", "dispatch"]) {
    const w = world();
    w.engine.TakePrepare("actor");
    assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "");
    if (cause === "dead") w.alive(false);
    if (cause === "engine") w.available(false);
    if (cause === "dispatch") w.engine.TakeGo = () => "unknown_actor";
    assert.equal(w.take.Go(w.peer, {take_id: "tk"}), "actor_lost", cause);
    assert.equal(w.take.m_HadGo, false, cause);
    assert.equal(w.take.m_State, "parada", cause);
    assert.equal(w.events.some(([type]) => type === "go"), false, cause);
    assert.deepEqual(w.events.filter(([type]) => type === "damage"), [["damage", false], ["damage", true]]);
    if (cause === "dead") assert.equal(w.events.some(([type]) => type === "TakeGo"), false);
  }
  return "actor muerto, motor no disponible y fallo de despacho → actor_lost, sin TAKE_GO";
});
check("SOL-01 y SOL-10 GO sano y repetido", () => {
  const w = world();
  w.engine.TakePrepare("actor");
  assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "");
  assert.equal(w.take.Go(w.peer, {take_id: "tk"}), "");
  assert.deepEqual(w.events.at(-2), ["TakeGo", "actor", 100, ""]);
  assert.equal(w.events.at(-1)[0], "go");
  assert.equal(w.take.m_GoFrame, 42);
  assert.equal(w.take.m_GoMs, 100);
  w.now(101);
  const previous = w.events.length;
  assert.equal(w.take.Go(w.peer, {take_id: "tk"}), "");
  assert.equal(w.events.length, previous);
  assert.equal(w.take.m_GoMs, 100);
  assert.equal(w.take.m_State, "rodando");
  return "actor antes del RPC en el despacho a 100 ms / frame 42; segundo GO sin efectos";
});
check("SOL-07 acreditación HALT", () => {
  const w = world("LOOP");
  w.engine.TakePrepare("actor");
  w.engine.TakeGo("actor", 100);
  assert.deepEqual(w.events.filter(([type]) => type === "mode"), [["mode", "HALT"], ["mode", "LOOP"]]);
  assert.equal(JSON.parse(w.engine.TakeMarks("actor")).halt, 0);
  const invalid = world("ONCE", false);
  invalid.engine.TakePrepare("actor");
  invalid.engine.TakeGo("actor", 100);
  assert.equal(JSON.parse(invalid.engine.TakeMarks("actor")).halt, 0);
  assert.equal(invalid.actor.m_TakeKind, "");
  const once = world();
  once.engine.TakePrepare("actor");
  assert.equal(once.actor.m_TakeHalt, 0);
  once.engine.TakeGo("actor", 100);
  assert.deepEqual(once.events.filter(([type]) => ["mode", "clear", "waypoint"].includes(type)), [
    ["clear"], ["waypoint", [1, 0, 1]], ["mode", "HALT"], ["mode", "ONCE"],
  ]);
  assert.equal(JSON.parse(once.engine.TakeMarks("actor")).halt, 1);
  const hold = world("HOLD");
  hold.engine.TakePrepare("actor");
  hold.engine.TakeGo("actor", 100);
  assert.equal(JSON.parse(hold.engine.TakeMarks("actor")).halt, 1);
  return "LOOP y ONCE sin grupo → halt=0; ONCE precargado sin recarga y HOLD sin acción → halt=1";
});
check("SOL-03 READY en servidor", () => {
  const w = world();
  w.take.m_ReadyTakeId = "";
  w.take.m_ReadyCamHash = "";
  assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "cam_not_ready");
  w.take.onRpc(w.take.m_DirectorIdentity, "ready", msgContext("e", "tk", "h"));
  assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "");
  return "el primer ARM devuelve cam_not_ready, READY permite el segundo";
});
check("SOL-04 Fin en preparada", () => {
  const w = world();
  w.engine.TakePrepare("actor");
  w.take.onRpc(w.take.m_DirectorIdentity, "stop_key", msgContext("e", "tk"));
  assert.equal(w.take.m_State, "parada");
  assert.equal(w.take.m_Origin, "juego");
  assert.equal(w.events.at(-1)[0], "stop_ack");
  assert.deepEqual(Object.values(w.events.at(-1)[1]), ["e", "tk", "parada", "juego"]);
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 2);
  assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "bad_state");
  w.take.onRpc(w.take.m_DirectorIdentity, "stop_key", msgContext("e", "tk"));
  assert.equal(w.events.filter(([type]) => type === "end").length, 1);
  assert.equal(w.events.filter(([type]) => type === "stop_ack").length, 2);
  return "parada:juego, ACK repetible, un END y ARM posterior rechazado";
});
check("SOL-05 END natural, antes de arrancar y parada", () => {
  const w = world();
  w.engine.TakePrepare("actor");
  w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"});
  w.take.Go(w.peer, {take_id: "tk"});
  const cam = {
    m_Active: true, m_Playing: true, m_Mode: "path", m_PendingRelease: false,
    m_TakeJustStarted: false, m_T: 0, m_Dur: 2000,
    Stop() { this.m_Active = false; this.m_Playing = false; },
    ApplyAt() {}, ReassertWhileActive() {},
    Tick: method(camera, "Tick"),
  };
  const c = {
    ...rpc, m_HasLoaded: true, m_LoadedEpoch: "e", m_LoadedTakeId: "tk", m_GoPendingStart: false, m_TakeActive: true,
    ReleaseTakeCamera: () => cam.Stop(), onRpc: method(client, "OnRpc"),
  };
  w.peer.IsLeaseExpired = () => false;
  cam.Tick(1.940);
  w.now(2100);
  w.take.Tick(0.01);
  const end = w.events.find(([type]) => type === "end")[1];
  c.onRpc(null, "end", msgContext(end.param1, end.param2, end.param3, end.param4));
  assert.equal(w.take.m_State, "terminada");
  assert.equal(cam.m_T, 1940);
  assert.equal(cam.m_Active, true);
  cam.Tick(0.059);
  assert.equal(cam.m_Active, true);
  assert.equal(cam.m_T, 1999);
  cam.Tick(0.001);
  assert.equal(cam.m_Active, false);
  Object.assign(c, {m_HasLoaded: true, m_GoPendingStart: true, m_TakeActive: false});
  c.onRpc(null, "end", msgContext("e", "tk", "terminada", ""));
  assert.equal(c.m_GoPendingStart, false);
  assert.equal(c.m_HasLoaded, false);
  Object.assign(c, {m_HasLoaded: true, m_TakeActive: true});
  cam.m_Active = true;
  c.onRpc(null, "end", msgContext("e", "tk", "parada", "web"));
  assert.equal(cam.m_Active, false);
  return "END a 1940/2000 ms mantiene la cámara hasta Tick; cancela pendiente y para al instante con parada";
});



check("SOL-07 tope Q4 antes de efectos", () => {
  const actorIds = Array.from({length: 9}, (_, i) => "a" + (i + 1));
  const w = sceneWorld();
  w.apply("doc", 9, "actual", "op-1", actorIds);
  assert.equal(w.prepare("tk"), "too_many_actors");
  assert.equal(w.take.m_State, "ninguna");
  assert.deepEqual(w.events, []);
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 2);
  w.apply("doc", 10, "nueva", "op-2", actorIds.slice(0, 8));
  assert.equal(w.prepare("tk", 10, "nueva"), "");
  assert.deepEqual(w.bad(), []);
  assert.deepEqual(JSON.parse(w.take.BuildSkewJson()).skew.q4.map(a => a.actor_id), actorIds.slice(0, 8));
  return "9 → too_many_actors sin FTO, cambio de estado ni actores; 8 → ocho filas Q4";
});

check("SOL-06 elenco por generación", () => {
  const w = sceneWorld();
  w.apply("doc", 8, "anterior", "op-1", ["anterior"]);
  w.apply("doc", 9, "actual", "op-2", ["actor"]);
  assert.deepEqual(values(w.peer.m_ActorOps.m_Lids), ["anterior", "actor"]);
  assert.equal(w.prepare("tk"), "");
  assert.deepEqual(w.bad(), []);
  assert.deepEqual(values(w.take.m_ActorLids), ["actor"]);
  assert.equal(w.engine.m_Actors.Get("anterior").m_TakePrepared, undefined);
  assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "");
  assert.equal(w.take.Go(w.peer, {take_id: "tk"}), "");
  assert.deepEqual(JSON.parse(w.take.BuildSkewJson()).skew.q4.map(a => a.actor_id), ["actor"]);
  w.take.EndTake("parada", "web");
  assert.deepEqual(w.events.filter(([type]) => ["state", "TakePrepare", "TakeGo", "Stop"].includes(type))
    .map(([type, id]) => [type, id]), [["state", "actor"], ["TakePrepare", "actor"], ["state", "actor"],
    ["TakeGo", "actor"], ["Stop", "actor"]]);
  return "el actor anterior sigue registrado y solo el vigente entra en State, Prepare, GO, Q4 y Stop";
});

check("SOL-12 sustituir la preparada con la misma generación", () => {
  const w = sceneWorld();
  const gen = w.apply("doc", 9, "actual", "op-1", ["actor"]);
  assert.equal(w.prepare("tk"), "");
  assert.deepEqual(w.bad(), []);
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 0);
  w.events.length = 0;
  assert.equal(w.prepare("tk-2"), "");
  assert.deepEqual(w.bad(), ["scene"]);
  assert.equal(gen.m_Spent, true);
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 2);
  assert.deepEqual(w.events.filter(([type]) => ["TakePrepare", "Stop", "state"].includes(type)), [["Stop", "actor", ""]]);
  assert.deepEqual(Object.values(w.events.find(([type]) => type === "end")[1]), ["e", "tk", "parada", "web"]);
  return "cierra la anterior y restaura FTO; la nueva da bad=[scene] y omite precarga";
});

check("SOL-12 repetir y reaplicar con el mismo rev/hash", () => {
  const w = sceneWorld();
  const oldGen = w.apply("doc", 9, "actual", "op-1", ["actor"]);
  assert.equal(w.prepare("tk"), "");
  assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "");
  assert.equal(w.take.Go(w.peer, {take_id: "tk"}), "");
  w.peer.IsLeaseExpired = () => false;
  w.now(2100);
  w.take.Tick(0.01);
  assert.equal(w.take.m_State, "terminada");
  assert.equal(oldGen.m_Spent, true);
  w.events.length = 0;
  assert.equal(w.prepare("tk-2"), "");
  assert.deepEqual(w.bad(), ["scene"]);
  assert.deepEqual(w.events, []);
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 2);
  const newGen = w.apply("doc", 9, "actual", "op-2", ["actor"]);
  assert.notEqual(newGen, oldGen);
  assert.equal(newGen.m_Spent, false);
  assert.equal(w.prepare("tk-3"), "");
  assert.deepEqual(w.bad(), []);
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 0);
  assert.deepEqual(w.events.filter(([type]) => type === "TakePrepare"), [["TakePrepare", "actor", ""]]);
  return "sin reaplicar → bad=[scene], sin efectos; StepPublish con mismo rev/hash → nueva generación y precarga";
});

check("SOL-12 reintento de generación gastada con otra preparada", () => {
  const w = sceneWorld();
  const oldGen = w.apply("doc-a", 8, "anterior", "op-a", ["anterior"]);
  assert.equal(w.prepare("tk-a", 8, "anterior"), "");
  w.take.EndTake("parada", "web");
  assert.equal(oldGen.m_Spent, true);
  const newGen = w.apply("doc-b", 9, "actual", "op-b", ["actor"]);
  assert.equal(w.prepare("tk-b"), "");
  assert.deepEqual(w.bad(), []);
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 0);
  w.events.length = 0;
  assert.equal(w.prepare("tk-a-2", 8, "anterior"), "");
  assert.deepEqual(w.bad(), ["scene"]);
  assert.deepEqual({
    fto: w.engine.eAIBase.s_eAI_FTO,
    spent: newGen.m_Spent,
    events: w.events.map(([type, id]) => [type, typeof id === "string" ? id : id?.param2]),
  }, {fto: 0, spent: false, events: []});
  return "la solicitud gastada deja intactos el actor y FTO de la otra toma";
});

check("SOL-12 reaplicar con la toma anterior aún preparada", () => {
  const w = sceneWorld();
  const oldGen = w.apply("doc", 9, "actual", "op-1", ["actor"]);
  assert.equal(w.prepare("tk"), "");
  assert.deepEqual(w.bad(), []);
  const newGen = w.apply("doc", 9, "actual", "op-2", ["actor"]);
  assert.equal(newGen.m_Spent, false);
  assert.equal(w.engine.m_Actors.Get("actor").m_Behaviour, "ONCE");
  w.events.length = 0;
  assert.equal(w.prepare("tk-2"), "");
  assert.deepEqual(w.bad(), []);
  assert.equal(oldGen.m_Spent, true);
  assert.equal(newGen.m_Spent, false);
  assert.equal(w.engine.m_Actors.Get("actor").m_Behaviour, "ONCE",
    "el Stop de la toma antigua resuelve el mismo lid y convierte el actor de la nueva en HOLD");
  return "el actor ONCE de la generación nueva conserva su acción";
});

check("SOL-02 caducidad de una preparada sin precarga", () => {
  const w = sceneWorld();
  const gen = w.apply("doc", 9, "actual", "op-1", ["actor", "caído"]);
  w.engine.m_Actors.Get("caído").m_Ai = null;
  assert.equal(w.prepare("tk"), "");
  assert.deepEqual(w.bad(), ["marks"]);
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 2);
  assert.equal(w.events.some(([type]) => type === "TakePrepare"), false);
  w.now(3000);
  w.take.Tick(0.01);
  assert.deepEqual({behaviour: w.engine.m_Actors.Get("actor").m_Behaviour, spent: gen.m_Spent},
    {behaviour: "ONCE", spent: false});
  return "el lease de una toma que nunca precargó no toca al actor sano ni gasta la generación";
});

check("ROAM", () => {
  const w = world("ROAM");
  Object.assign(w.actor, {m_Roam: 10, m_P0: [0, 0, 0]});
  w.engine.SendRoamDest(w.actor);
  assert.equal(w.actor.m_MarkSt, "moving");
  w.actor.m_RoamInPause = true;
  w.actor.m_RoamPauseUntil = 90;
  w.events.length = 0;
  assert.equal(w.engine.TakePrepare("actor"), "");
  assert.deepEqual(w.events, [["clear"], ["mode", "HALT"], ["TakePrepare", "actor", ""]]);
  w.now(200);
  w.engine.TickRoam(w.actor, [0, 0, 0]);
  assert.equal(w.events.length, 3);
  assert.equal(w.actor.m_MarkSt, "idle");
  assert.equal(w.engine.TakeGo("actor", 200), "");
  assert.deepEqual(w.events.slice(3).map(([type]) => type), ["clear", "waypoint", "waypoint", "mode", "TakeGo"]);
  assert.deepEqual(w.events.at(-2), ["mode", "ONCE"]);
  assert.equal(w.actor.m_RoamSentMs, 200);
  assert.equal(w.actor.m_RoamInPause, false);
  assert.equal(w.actor.m_MarkSt, "moving");
  assert.deepEqual(JSON.parse(w.engine.TakeMarks("actor")), {
    actor_id: "actor", kind: "move", lo_ms: -1, hi_ms: -1, awake: 1, fto: 0, halt: 0,
  });
  return "HALT y ningún destino antes del GO, aun con pausa vencida; GO carga destino nuevo y publica move/halt=0";
});

check("Control CAM_ACK", () => {
  const w = world();
  w.take.m_HadGo = true;
  w.take.m_GoMs = 100;
  w.take.m_CamLoMs = -1;
  w.take.m_CamHiMs = -1;
  w.now(132);
  w.take.onRpc(w.take.m_DirectorIdentity, "cam_ack", msgContext("e", "tk", 40, 1));
  assert.deepEqual([w.take.m_CamLoMs, w.take.m_CamHiMs], [-1, -1]);
  w.take.onRpc(w.take.m_DirectorIdentity, "cam_ack", msgContext("e", "tk", 18, 1));
  assert.deepEqual([w.take.m_CamLoMs, w.take.m_CamHiMs], [18, 31]);
  return "cota incoherente [-1,-1]; d1=18, d2=1, s_ack-go=32 → [18,31]";
});
check("Control marcas", () => {
  const w = world();
  w.engine.NowMs = () => w.peer.NowMs();
  w.engine.DistXZ = (p, q) => Math.hypot(p[0] - q[0], p[2] - q[2]);
  w.engine.Math = numbers;
  const tick = method(expansion, "TickTakeMarks");
  w.engine.TakePrepare("actor");
  w.engine.TakeGo("actor", 100);
  w.now(188);
  tick.call(w.engine, w.actor, [0.049, 25, 0]);
  assert.equal(w.actor.m_TakeStarted, false);
  w.now(195);
  tick.call(w.engine, w.actor, [0.05, 0, 0]);
  assert.deepEqual([w.actor.m_TakeLoMs, w.actor.m_TakeHiMs], [88, 95]);
  w.engine.TakeGo("actor", 100);
  w.now(3101);
  tick.call(w.engine, w.actor, [0.05, 0, 0]);
  assert.deepEqual([w.actor.m_TakeLoMs, w.actor.m_TakeHiMs], [-1, -1]);

  w.actor.m_TakeKind = "gesture";
  w.actor.m_TakeRunning = true;
  const gesture = {m_St: "requested"};
  Object.assign(w.engine, {FindByPlayer: () => w.actor, FindBound: () => gesture, Emit() {}});
  const onState = method(expansion, "OnState");
  w.now(137);
  tick.call(w.engine, w.actor, [0, 0, 0]);
  w.now(145);
  onState.call(w.engine, w.actor.m_Ai, 1, 1, 2);
  assert.equal(w.actor.m_TakeStarted, false);
  onState.call(w.engine, w.actor.m_Ai, 1, 0, 1);
  assert.deepEqual([w.actor.m_TakeLoMs, w.actor.m_TakeHiMs], [37, 45]);
  return "49→50 mm XZ → [88,95]; a 3001 ms → [-1,-1]; gesto 0→1 → [37,45]";
});

process.exitCode = Number(failures > 0);
