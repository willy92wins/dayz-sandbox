import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const React = require('react');
const {renderToStaticMarkup}=require('react-dom/server');
const source = readFileSync(new URL('../src/panels/MapPreviewPanel.tsx',import.meta.url),'utf8');
const code = ts.transpileModule(source+'\nexport { ActorTrack, previousKey, Timeline };',{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX}}).outputText;
const exports = {};
const tr=(s,...args)=>s.replace(/\{(\d+)\}/g,(_,n)=>args[n]??'');
vm.runInNewContext(code,{exports,Intl,Math,require:name=>{
  if(name==='react')return React;
  if(name==='react/jsx-runtime')return require(name);
  if(name==='../i18n')return {LANG:'en',tr};
  if(name==='../icons')return {KindGlyph:()=>null};
  if(name==='../store')return {};
  if(name==='./CamerasPanel')return {fmt1:x=>Number(x).toFixed(1)};
  throw Error('unexpected import '+name);
}});
const {ActorTrack,previousKey,Timeline}=exports;
const actor={name:'Actor',x:0,z:0,behaviour:'LOOP',marks:[{x:2.8,z:0},{x:5.6,z:0}],gestures:[{emote:'Wave',at:1}]};
const markup=(actor,span)=>renderToStaticMarkup(React.createElement(ActorTrack,{actor,span}));
test('actor track uses React memo with its ordinary shallow prop comparison',()=>{
  assert.equal(ActorTrack.$$typeof,Symbol.for('react.memo'));
  assert.equal(ActorTrack.compare,null);
});
test('actor replacement and span change render corresponding track and gesture',()=>{
  const base=markup(actor,10);
  assert.match(base,/aria-label="Actor"/);
  assert.match(base,/M1/);assert.match(base,/Wave/);assert.match(base,/en bucle/);
  const changed=markup({...actor,name:'New Actor',gestures:[{emote:'Clap',at:1}]},10);
  assert.match(changed,/aria-label="New Actor"/);assert.match(changed,/Clap/);assert.doesNotMatch(changed,/Wave/);
  assert.notEqual(markup(actor,20),base);
});
const referencePrev=(keys,time)=>keys.filter((k)=>k.t<time).at(-1);
test('previousKey returns original identity with strict less-than and null results',()=>{
  const keys=[{t:0,id:'a'},{t:5,id:'b'},{t:10,id:'c'}];
  assert.strictEqual(previousKey(keys,5),keys[0]);
  assert.strictEqual(previousKey(keys,5.0001),keys[1]);
  assert.strictEqual(previousKey(keys,10),keys[1]);
  assert.strictEqual(previousKey(keys,0),undefined);
  assert.strictEqual(previousKey(keys,-Infinity),undefined);
  assert.strictEqual(previousKey(keys,NaN),undefined);
  assert.strictEqual(previousKey([],1),undefined);
});
test('previousKey handles duplicate exact and nonmonotone times without sorting',()=>{
  const duplicates=[{t:2,id:'a'},{t:2,id:'b'},{t:3,id:'c'}];
  assert.strictEqual(previousKey(duplicates,2),undefined);
  assert.strictEqual(previousKey(duplicates,3),duplicates[1]);
  const mixed=[{t:5,id:'a'},{t:1,id:'b'},{t:4,id:'c'},{t:1,id:'d'}];
  assert.strictEqual(previousKey(mixed,1),undefined);
  assert.strictEqual(previousKey(mixed,4),mixed[3]);
  assert.strictEqual(previousKey(mixed,5),mixed[3]);
  assert.strictEqual(previousKey(mixed,6),mixed[3]);
});
test('previousKey skips sparse holes, keeps original identities and leaves keys unchanged',()=>{
  const sparse=[];
  sparse[0]={t:1,id:'a'};
  sparse[3]={t:2,id:'b'};
  sparse[5]={t:4,id:'c'};
  assert.strictEqual(previousKey(sparse,4),sparse[3]);
  assert.strictEqual(previousKey(sparse,5),sparse[5]);
  assert.strictEqual(previousKey(sparse,2),sparse[0]);
  assert.strictEqual(previousKey(sparse,1),undefined);
  assert.equal(sparse.length,6);
  assert.equal(1 in sparse,false);
  assert.equal(2 in sparse,false);
  assert.equal(4 in sparse,false);
  assert.strictEqual(sparse[0].id,'a');
  assert.strictEqual(sparse[3].id,'b');
  assert.strictEqual(sparse[5].id,'c');
  const ordinary=[{t:2,id:'x'},{t:1,id:'y'}];
  const snapshot=ordinary.map((k)=>({...k}));
  previousKey(ordinary,2);
  assert.deepEqual(ordinary,snapshot);
  const frozen=Object.freeze([{t:1},{t:3}]);
  assert.strictEqual(previousKey(frozen,3),frozen[0]);
});
test('previousKey matches the filter reference across mixed sparse NaN and boundary inputs',()=>{
  const mixed=[{t:0,id:'a'},{t:2,id:'b'},{t:NaN,id:'nan'},{t:2,id:'c'},{t:-1,id:'neg'},{t:5,id:'e'}];
  const sparse=[];
  sparse[0]={t:3,id:'s0'};
  sparse[2]={t:NaN,id:'s2'};
  sparse[4]={t:1,id:'s4'};
  sparse[6]={t:3,id:'s6'};
  for(const keys of [mixed,sparse,[],[{t:1}]]){
    for(const time of [-Infinity,-1,0,1,2,2.5,3,5,6,NaN,Infinity]){
      assert.strictEqual(previousKey(keys,time),referencePrev(keys,time));
    }
  }
});
test('previousKey stops at the last matching key rather than scanning earlier keys',()=>{
  let reads=0;
  const keys=Array.from({length:100},(_,i)=>Object.freeze({get t(){reads++;return i;}}));
  const expected=keys[98];
  assert.strictEqual(previousKey(keys,99),expected);
  assert.equal(reads,2);
});
test('Timeline next selection and transport controls stay unchanged',()=>{
  const doc={entities:[],ambiente:{hora:12,nubes:0,niebla:0,lluvia:0}};
  const render=(keys)=>renderToStaticMarkup(React.createElement(Timeline,{camera:{name:'Cam',keys},doc,blocked:false}));
  const control=(html,label)=>{
    const tags=html.match(new RegExp(`<button[ \t][^>]*aria-label="${label}"[^>]*>`,'g'))??[];
    assert.equal(tags.length,1,label);
    return tags[0];
  };
  const isDisabled=(tag)=>/\sdisabled(?:=|\s|>)/.test(tag);
  const assertControls=(html,previous,next)=>{
    assert.equal(isDisabled(control(html,'Clave anterior')),previous);
    assert.equal(isDisabled(control(html,'Clave siguiente')),next);
  };
  const withNegative=render([{t:-1},{t:5}]);
  assertControls(withNegative,false,false);
  assert.match(withNegative,/>Previsualizar</);
  const atZero=render([{t:0},{t:5}]);
  assertControls(atZero,true,false);
  const noNext=render([{t:-1},{t:0}]);
  assertControls(noNext,false,true);
});