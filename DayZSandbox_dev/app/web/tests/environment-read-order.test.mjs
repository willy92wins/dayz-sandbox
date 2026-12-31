import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const source = readFileSync(new URL('../src/store.ts', import.meta.url), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
function fixture() {
  const calls = [];
  const exports = {};
  const identity = text => text;
  const context = {
    exports, performance, window:{setInterval:()=>1,clearInterval(){}},
    require: name => {
      if (name === './i18n') return {tr:identity, trMsg:identity};
      if (name === 'react') return {useSyncExternalStore(){}};
      if (name === './shortcuts') return {getDefaultKeymap:()=>({}),sanitizeKeymap:x=>x};
      if (name === './layout' || name === 'dockview-react') return {};
      throw Error('unexpected import '+name);
    },
    fetch: (url, opts) => new Promise((resolve,reject) => {
      assert.equal(url, '/api/env');
      assert.equal(opts.credentials, 'same-origin');
      resolve.reject = reject;
      calls.push(resolve);
    }),
  };
  vm.runInNewContext(code,context);
  exports.resetStudioState();
  assert.equal(exports.getState().view,'studio');
  return {api:exports,calls};
}
const snapshot = match => ({ok:true,env:{label:match?'new':'old'},age_ms:1,asked:{},match,diffs:match?[]:['old'],last:null,in_flight:null});
const response = data => ({ok:true,status:200,json:async()=>data});
test('new valid response cannot be overwritten by older read',async()=>{
  const {api,calls}=fixture();
  const a=api.fetchEnvLive(),b=api.fetchEnvLive();
  calls[1](response(snapshot(true)));await b;
  calls[0](response(snapshot(false)));await a;
  assert.equal(api.getState().envLive.match,true);
});
test('late JSON completion cannot overwrite newer accepted read',async()=>{
  const {api,calls}=fixture();let parse,started;const parsing=new Promise(resolve=>{started=resolve;});
  const a=api.fetchEnvLive(),b=api.fetchEnvLive();
  calls[0]({ok:true,status:200,json:()=>new Promise(resolve=>{parse=resolve;started();})});
  await parsing;
  calls[1](response(snapshot(true)));await b;
  parse(snapshot(false));await a;
  assert.equal(api.getState().envLive.match,true);
});
test('a later unparseable response does not eclipse earlier valid read',async()=>{
  const {api,calls}=fixture();
  const a=api.fetchEnvLive(),b=api.fetchEnvLive();
  calls[1]({status:200,ok:true,json:async()=>{throw SyntaxError('invalid');}});await b;
  calls[0](response(snapshot(true)));await a;
  assert.equal(api.getState().envLive.match,true);
});
test('reset invalidates in-flight old snapshot',async()=>{
  const {api,calls}=fixture();
  const a=api.fetchEnvLive();api.resetStudioState();
  calls[0](response(snapshot(false)));await a;
  assert.equal(api.getState().envLive,null);
  const b=api.fetchEnvLive();calls[1](response(snapshot(true)));await b;
  assert.equal(api.getState().envLive.match,true);
});
test('leave studio view while read is outstanding',async()=>{
  const {api,calls}=fixture();const a=api.fetchEnvLive();
  api.setState({view:'login'});calls[0](response(snapshot(false)));await a;
  assert.equal(api.getState().envLive,null);
});
test('ordinary first valid read accepted',async()=>{
  const {api,calls}=fixture();const a=api.fetchEnvLive();
  calls[0](response(snapshot(true)));await a;
  assert.equal(api.getState().envLive.match,true);
});

test('obsolete network error cannot mark backend down after newer accepted read',async()=>{
  const {api,calls}=fixture();
  const a=api.fetchEnvLive(),b=api.fetchEnvLive();
  calls[1](response(snapshot(true)));await b;
  calls[0].reject(new Error('old network failure'));await a;
  assert.equal(api.getState().sinBackend,false);
  assert.equal(api.getState().envLive.match,true);
});
test('reset during deferred JSON invalidates snapshot',async()=>{
  const {api,calls}=fixture();let parse,started;const parsing=new Promise(resolve=>{started=resolve;});
  const a=api.fetchEnvLive();
  calls[0]({ok:true,status:200,json:()=>new Promise(resolve=>{parse=resolve;started();})});
  await parsing;
  api.resetStudioState();parse(snapshot(false));await a;
  assert.equal(api.getState().envLive,null);
});

test('later-arriving successful HTTP read recovers polling after transient failure',async()=>{
  const {api,calls}=fixture();
  const a=api.fetchEnvLive(),b=api.fetchEnvLive();
  calls[1].reject(new Error('new failure'));await b;
  calls[0](response(snapshot(false)));await a;
  assert.equal(api.getState().sinBackend,false);
  const c=api.fetchEnvLive();assert.equal(calls.length,3);calls[2](response(snapshot(true)));await c;
  assert.equal(api.getState().envLive.match,true);
});
test('unmount last watcher discards old pending snapshot',async()=>{
  const {api,calls}=fixture();
  const stop=api.watchEnvLive();stop();
  calls[0](response(snapshot(false)));
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(api.getState().envLive,null);
  const a=api.fetchEnvLive();calls[1](response(snapshot(true)));await a;
  assert.equal(api.getState().envLive.match,true);
});
test('current session expiry keeps existing login transition and ignores outstanding body',async()=>{
  const {api,calls}=fixture();
  const a=api.fetchEnvLive(),b=api.fetchEnvLive();
  calls[1]({status:401,ok:false});await b;
  assert.equal(api.getState().view,'login');
  calls[0](response(snapshot(false)));await a;
  assert.equal(api.getState().envLive,null);
  api.resetStudioState();
  const c=api.fetchEnvLive();calls[2](response(snapshot(true)));await c;
  assert.equal(api.getState().envLive.match,true);
});

test('newer structurally invalid JSON cannot eclipse valid outstanding snapshot',async()=>{
  for (const bad of [[],{}, {ok:true,match:false,diffs:null}]) {
    const {api,calls}=fixture();
    const a=api.fetchEnvLive(),b=api.fetchEnvLive();
    calls[1](response(bad));await b;calls[0](response(snapshot(true)));await a;
    assert.equal(api.getState().envLive.match,true);
  }
});
test('last watcher cleanup does not swallow current-session expiry',async()=>{
  const {api,calls}=fixture();const stop=api.watchEnvLive();stop();
  calls[0]({status:401,ok:false});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(api.getState().view,'login');
});
test('leaving and re-entering studio invalidates an outstanding read',async()=>{
  const {api,calls}=fixture();const a=api.fetchEnvLive();
  api.setState({view:'login'});api.setState({view:'studio'});
  calls[0](response(snapshot(false)));await a;
  assert.equal(api.getState().envLive,null);
});
test('legitimate empty backend snapshot is accepted',async()=>{
  const {api,calls}=fixture();const a=api.fetchEnvLive();
  calls[0](response({ok:true,env:null,asked:null,age_ms:null,match:null,diffs:[],last:null,in_flight:null}));await a;
  assert.equal(api.getState().envLive.ok,true);
  assert.equal(api.getState().envLive.match,null);
});

test('obsolete session 401 cannot invalidate a newly reset studio',async()=>{
  const {api,calls}=fixture();const a=api.fetchEnvLive();api.resetStudioState();
  const b=api.fetchEnvLive();calls[1](response(snapshot(true)));await b;
  calls[0]({status:401,ok:false});await a;
  assert.equal(api.getState().view,'studio');
  assert.equal(api.getState().envLive.match,true);
});

test('failed HTTP response with valid-shaped body cannot eclipse earlier valid read',async()=>{
  const {api,calls}=fixture();const a=api.fetchEnvLive(),b=api.fetchEnvLive();
  calls[1]({status:503,ok:false,json:async()=>({ok:true,env:null,asked:null,age_ms:null,match:null,diffs:[],last:null,in_flight:null})});await b;
  calls[0](response(snapshot(true)));await a;
  assert.equal(api.getState().envLive.match,true);
});
