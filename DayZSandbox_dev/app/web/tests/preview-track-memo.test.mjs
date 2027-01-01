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
const tr=(s,...args)=>s.replace(/\{(\d+)\}/g,(_,n)=>args[n]??'');
const loadModule=(reactImpl)=>{
  const exports={};
  vm.runInNewContext(code,{exports,Intl,Math,require:name=>{
    if(name==='react')return reactImpl;
    if(name==='react/jsx-runtime')return require(name);
    if(name==='../i18n')return {LANG:'en',tr};
    if(name==='../icons')return {KindGlyph:()=>null};
    if(name==='../store')return {};
    if(name==='./CamerasPanel')return {fmt1:x=>Number(x).toFixed(1)};
    throw Error('unexpected import '+name);
  }});
  return exports;
};
const {ActorTrack,previousKey,Timeline}=loadModule(React);
const {Timeline:TimelineTree}=loadModule({...React,useState:initial=>[initial,()=>{}],useEffect:()=>{}});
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
  // This component uses native buttons with an explicit aria-label or text children.
  // Inspect the initial React element tree, not attribute-like text in HTML strings.
  const visit=(node,buttons=[])=>{
    if(Array.isArray(node)){for(const child of node)visit(child,buttons);}
    else if(React.isValidElement(node)){
      const p=node.props;
      if(p.hidden||p['aria-hidden']===true||p['aria-hidden']==='true')return buttons;
      if((p.role??(node.type==='button'?'button':undefined))==='button')buttons.push(node);
      visit(p.children,buttons);
    }
    return buttons;
  };
  const text=(node)=>Array.isArray(node)?node.map(text).join(''):
    React.isValidElement(node)?text(node.props.children):
    typeof node==='string'||typeof node==='number'?String(node):'';
  const control=(tree,name)=>{
    const matches=visit(tree).filter(({props})=>String(props['aria-label']||text(props.children)).trim()===name);
    assert.equal(matches.length,1,name);
    assert.equal(matches[0].type,'button',name);
    return matches[0];
  };
  const render=(keys,blocked=false)=>{
    const props={camera:{name:'Cam',keys},doc,blocked};
    assert.match(renderToStaticMarkup(React.createElement(Timeline,props)),/>Previsualizar</);
    return TimelineTree(props);
  };
  const assertControls=(tree,previous,next,preview=false)=>{
    assert.equal(control(tree,'Clave anterior').props.disabled,previous);
    assert.equal(control(tree,'Clave siguiente').props.disabled,next);
    assert.equal(control(tree,'Previsualizar').props.disabled,preview);
  };
  assertControls(render([{t:-1},{t:5}]),false,false);
  assertControls(render([{t:0},{t:5}]),true,false);
  assertControls(render([{t:-1},{t:0}]),false,true);
  assertControls(render([{t:-1},{t:5}],true),false,false,true);
});
