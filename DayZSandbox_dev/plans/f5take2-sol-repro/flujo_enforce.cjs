// Ejecuta cuerpos del commit bajo Node con dobles mínimos del motor.
// Es una prueba de flujo y de reloj inyectado. No ejecuta la VM de DayZ.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const repo = path.join(__dirname, "..", "repo");
const mission = "DayZSandbox/scripts/5_Mission/";
const server = mission + "DSBX_TakeServer.c";
const client = mission + "DSBX_TakeClient.c";
const camera = mission + "DSBX_CamClient.c";
const expansion = "DayZSandbox_Expansion/scripts/4_World/DSBX_ExpEngine.c";

function method(file, name) {
  const source = fs.readFileSync(path.join(repo, file), "utf8");
  const sig = new RegExp("^\\s*(?:override )?(?:void|string|bool) " + name +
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
    .replace(/^(\s*)(?:int|float|bool|string|vector|array<Man>|PlayerBase|JsonSerializer|DSBX_\w+|eAIGroup|Param\d<[^>]+>) (\w+) =/gm, "$1let $2 =")
    .replace(/^(\s*)string (\w+);/gm, "$1let $2;")
    .replace(/new array<Man>\(\)/g, "array([])")
    .replace(/foreach \(string (\w+), DSBX_SceneState (\w+) : ([^\)]+)\)/g, "for (const [$1, $2] of $3)")
    .replace(/new (Param\d)<[^>]+>/g, "new $1")
    .replace(/\(int\)/g, "");
  return Function(...args, "with (this) {\n" + body + "\n}");
}

const array = (items) => ({
  Count: () => items.length, Get: (i) => items[i], Insert: (v) => items.push(v), Clear: () => { items.length = 0; },
});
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
  const events = [];
  const group = {
    ClearWaypoints: () => events.push(["clear"]),
    AddWaypoint: (p) => events.push(["waypoint", p]),
    SetWaypointBehaviour: (mode) => events.push(["mode", mode]),
  };
  const actor = {
    m_Ai: {
      IsAlive: () => alive, GetPosition: () => [0, 0, 0],
      DsbxExpWake() {}, DsbxIsAwake: () => true,
      GetGroup: () => withGroup ? group : null,
    },
    m_Behaviour: behaviour, m_Marks: array([[1, 0, 1]]),
    m_Gestures: array([]),
  };
  const engine = {
    m_Actors: new Map([["actor", actor]]), m_TakeFtoSaved: false, m_SavedFto: 0,
    eAIBase: {s_eAI_FTO: 2}, eAIWaypointBehavior: {HALT: "HALT", ONCE: "ONCE", LOOP: "LOOP"},
    TakePrepare: method(expansion, "TakePrepare"), TakeGo: method(expansion, "TakeGo"),
    RestoreTakeFto: method(expansion, "RestoreTakeFto"),
    Stop: method(expansion, "Stop"), IsAvailable: () => true,
    CancelActive() {}, HaltGroup() {},
  };
  engine.m_Actors.Get = engine.m_Actors.get.bind(engine.m_Actors);
  const peer = {
    NowMs: () => now, GetTickFrame: () => 42, m_Epoch: "e",
    IsLeaseExpired: (t) => t > 1000,
  };
  const g_Game = {
    RPCSingleParam(_target, type, p) { events.push([type, p]); },
    GetTickTime: () => now / 1000,
  };
  const director = {GetAllowDamage: () => true, SetAllowDamage: (v) => events.push(["damage", v])};
  const take = {
    ...rpc, m_State: "preparada", m_TakeId: "tk", m_Origin: "", m_Epoch: "e",
    m_ReadyEpoch: "e", m_ReadyTakeId: "tk", m_ReadyCamHash: "h", m_DurMs: 2000,
    m_DirectorIdentity: {GetId: () => "dir"}, m_DirectorUid: "dir",
    m_HadGo: false, m_GoFrame: 0, m_GoMs: 0, m_TMs: 0, m_DamageSaved: false, m_Director: director, m_Bad: array([]),
    m_ActorLids: array(["actor"]), NowMs: () => now, g_Game, Math: numbers,
    DSBX_Peer: {s_ServerPeer: peer}, DSBX_ActorEngineRegistry: {Get: () => engine},
    onRpc: method(server, "OnRpc"), Tick: method(server, "Tick"),
    Go: method(server, "Go"), Arm: method(server, "Arm"),
    EndTake: method(server, "EndTake"), Shutdown: method(server, "Shutdown"),
  };
  return {take, engine, actor, peer, events, alive: (v) => { alive = v; },
    now: (t) => { now = t; }};
}

{
  const w = world();
  assert.equal(w.engine.TakePrepare("actor"), "");
  w.now(3000);
  w.take.Tick(0.01);
  assert.equal(w.take.m_State, "preparada");
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 0);
  w.take.Shutdown();
  assert.equal(w.engine.eAIBase.s_eAI_FTO, 0);
  console.log("FTO: preparada + lease vencido + Shutdown => 0 (inicial 2)");
}
{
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
  console.log("Control positivo: armada + lease vencido => FTO 2, daño restaurado una vez, un TAKE_END");
}
{
  const w = world();
  w.engine.TakePrepare("actor");
  w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"});
  w.alive(false);
  const goActor = w.engine.TakeGo;
  w.engine.TakeGo = function (id, ms) {
    const res = goActor.call(this, id, ms);
    w.events.push(["actor", res, ms]);
    return res;
  };
  assert.equal(w.take.Go(w.peer, {take_id: "tk"}), "");
  assert.equal(w.take.m_GoFrame, 42);
  assert.deepEqual(w.events.at(-2), ["actor", "unknown_actor", 100]);
  assert.equal(w.events.at(-1)[0], "go");
  assert.equal(w.take.m_State, "rodando");
  console.log("GO: mismo frame 42, go_ms=100; actor unknown_actor → RPC GO y estado rodando");
}
{
  const w = world("LOOP");
  w.engine.TakePrepare("actor");
  w.engine.TakeGo("actor", 100);
  assert.deepEqual(w.events.slice(-2), [["mode", "HALT"], ["mode", "LOOP"]]);
  assert.equal(w.actor.m_TakeHalt, 1);
  const invalid = world("ONCE", false);
  invalid.engine.TakePrepare("actor");
  invalid.engine.TakeGo("actor", 100);
  assert.equal(invalid.actor.m_TakeHalt, 1);
  assert.equal(invalid.actor.m_TakeKind, "");
  console.log("Q4: HALT → LOOP deja halt=1; ONCE con marcas y sin grupo deja halt=1 y kind vacío");
}
{
  const w = world();
  w.take.m_ReadyTakeId = "";
  w.take.m_ReadyCamHash = "";
  assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "cam_not_ready");
  w.take.onRpc(w.take.m_DirectorIdentity, "ready", msgContext("e", "tk", "h"));
  assert.equal(w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"}), "");
  console.log("READY que llega después de ARM: requiere emitir otro ARM para armar");
}
{
  const w = world();
  w.engine.TakePrepare("actor");
  w.take.onRpc(w.take.m_DirectorIdentity, "stop_key", msgContext("e", "tk"));
  assert.equal(w.take.m_State, "preparada");
  assert.equal(w.events.some(([type]) => type === "stop_ack"), false);
  w.take.Arm(w.peer, {take_id: "tk", cam_hash: "h"});
  w.take.onRpc(w.take.m_DirectorIdentity, "stop_key", msgContext("e", "tk"));
  assert.equal(w.take.m_Origin, "juego");
  assert.equal(w.events.at(-1)[0], "stop_ack");
  console.log("Fin: preparada => no efecto ni ACK; armada => parada:juego y ACK");
}
{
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
  assert.equal(cam.m_Active, false);
  console.log("TAKE_END natural libera a t=1940/2000 ms; quedan 60 ms del camino");
}



{
  const actorIds = Array.from({length: 9}, (_, i) => "a" + (i + 1));
  const engine = {
    IsAvailable: () => true,
    TakeMarks: (id) => JSON.stringify({
      actor_id: id, kind: "move", lo_ms: 88, hi_ms: 95,
      awake: id === "a9" ? 0 : 1, fto: 0, halt: 1,
    }),
  };
  const ctx = {
    m_TakeId: "tk", m_ActorLids: array(actorIds), m_CamLoMs: 18, m_CamHiMs: 31,
    DSBX_ActorEngineRegistry: {Get: () => engine},
    DSBX_Wire: {WireText: JSON.stringify},
    DSBX_TakeActorMark: function () {},
    JsonSerializer: function () {
      this.ReadFromString = (out, raw) => { Object.assign(out, JSON.parse(raw)); return true; };
    },
  };
  Number.prototype.ToString = Number.prototype.toString;
  const report = JSON.parse(method(server, "BuildSkewJson").call(ctx)).skew;
  assert.equal(report.actors.length, 8);
  assert.equal(report.q4.length, 8);
  assert.equal(report.q4.every(a => a.awake === 1), true);
  assert.equal(report.q4.some(a => a.actor_id === "a9"), false);
  console.log("Q4: 9 entradas del adaptador → 8 en el cable; a9 con awake=0 desaparece");
}


{
  const w = world();
  const actualActor = w.engine.m_Actors.get("actor");
  const staleActor = {...actualActor};
  w.engine.m_Actors.set("anterior", staleActor);
  w.engine.State = (id) => JSON.stringify([id, "clase", 0, 0, 0, 0, [], 0, "idle", 0]);
  const actorRegistry = ["anterior", "actor"];
  w.peer.m_ActorOps = {m_Lids: array(actorRegistry)};
  w.peer.m_Scene = {m_Scenes: new Map([
    ["antigua", {m_Generation: {m_Rev: 8, m_Hash: "anterior"}}],
    ["vigente", {m_Generation: {m_Rev: 9, m_Hash: "actual"}}],
  ])};
  w.take.m_State = "ninguna";
  w.take.m_TakeId = "";
  w.take.m_ActorLids = array([]);
  w.take.PlayerBase = {Cast: (x) => x};
  w.take.array = array;
  w.take.g_Game.GetPlayers = players => players.Insert({
    IsAlive: () => true, GetIdentity: () => ({GetId: () => "dir"}),
  });
  String.prototype.Length = function () { return this.length; };
  String.prototype.Get = String.prototype.charAt;
  String.prototype.IndexOf = String.prototype.indexOf;
  const prep = method(server, "Prepare");
  assert.equal(prep.call(w.take, w.peer, {take_id: "tk", rev: 9, hash: "actual", dur_ms: 2000}), "");
  assert.equal(w.take.m_Bad.Count(), 0);
  assert.equal(w.take.m_ActorLids.Count(), 2);
  assert.equal(staleActor.m_TakePrepared, true);
  console.log("Prepare de la escena actual: precarga también al actor anterior que sigue en m_Lids");
}

{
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
  console.log("CAM_ACK: cota incoherente [-1,-1]; d1=18, d2=1, s_ack-go=32 => [18,31]");
}
{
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
  console.log("Marcas: 49→50 mm XZ => [88,95]; a 3001 ms => [-1,-1]; gesto 0→1 => [37,45]");
}
