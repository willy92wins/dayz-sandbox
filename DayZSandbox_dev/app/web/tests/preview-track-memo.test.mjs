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
const code = ts.transpileModule(source+'\nexport { ActorTrack };',{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,jsx:ts.JsxEmit.ReactJSX}}).outputText;
const exports = {};
const tr=(s,...args)=>s.replace(/\{(\d+)\}/g,(_,n)=>args[n]??'');
vm.runInNewContext(code,{exports,Intl,Math,require:name=>{
  if(name==='react')return React;
  if(name==='react/jsx-runtime')return require(name);
  if(name==='../i18n')return {LANG:'en',tr};
  if(name==='../icons'||name==='../store')return {};
  if(name==='./CamerasPanel')return {fmt1:x=>Number(x).toFixed(1)};
  throw Error('unexpected import '+name);
}});
const {ActorTrack}=exports;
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