import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const source = readFileSync(new URL('../src/panels/ActivityPanel.tsx', import.meta.url), 'utf8');
const code = ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX,esModuleInterop:true,target:ts.ScriptTarget.ES2022}}).outputText;
const row=(op_id,state='observado',reason=op_id)=>Object.freeze({op_id,state,reason});
const fixture=rows=>{
  let parses=0, ages=0, tick=0, hook=0;
  const memo=[];
  const state={rows:Object.freeze(rows),activityFilter:'todas',sinBackend:false};
  const react={useMemo(fn,deps){
    const i=hook++, old=memo[i];
    if(old && deps.length===old.deps.length && deps.every((v,j)=>Object.is(v,old.deps[j]))) return old.value;
    const value=fn();memo[i]={deps:[...deps],value};return value;
  }};
  const jsx=(type,props,key)=>({type,props,key});
  const mocks={react,'react/jsx-runtime':{jsx,jsxs:jsx},'../i18n':{tr:x=>x},'../icons':{StatusStateIcon:()=>null},'../store':{
    useStudioStore:()=>state,setState:v=>Object.assign(state,v),isKnownState:()=>true,stateLabel:x=>x,
    opNumber:id=>{parses++;const m=/^op-(\d+)$/.exec(id);return m?parseInt(m[1],10):-1;},
    formatAge:()=>{ages++;return tick+' s';},
  }};
  const module={exports:{}};
  vm.runInNewContext(code,{module,exports:module.exports,require:n=>{assert.ok(n in mocks,n);return mocks[n];}});
  const collect=(node,out=[])=>{
    if(Array.isArray(node)){for(const n of node)collect(n,out);}
    else if(node&&typeof node==='object'){if(node.props?.['data-op-id'])out.push(node);collect(node.props?.children,out);}
    return out;
  };
  function render(){hook=0;return Array.from(collect(module.exports.ActivityPanel()),n=>({id:n.props['data-op-id'],age:n.props.children[3].props.children,reason:n.props.children[5].props.children}));}
  return {state,render,tick:v=>{tick=v},get parses(){return parses;},get ages(){return ages;}};
};
test('stable rows do not sort during age ticks, but ages keep rendering',()=>{
  let excludedReads=0;
  const excluded=Object.freeze({op_id:'op-1',get state(){excludedReads++;return 'pendiente';},reason:'op-1'});
  const f=fixture(Array.from({length:500},(_,i)=>i===0?excluded:row('op-'+(i+1),i%2?'fallido':'pendiente')));
  f.state.activityFilter='fallos';const first=f.render(),initial=f.parses,initialAges=f.ages;
  const initialExcludedReads=excludedReads;assert.equal(initialExcludedReads,2);
  assert.equal(first.length,250);assert.equal(first[0].id,'op-500');assert.ok(initial>0);
  for(let i=1;i<=59;i++){f.tick(i);const rendered=f.render();assert.equal(rendered[0].age,i+' s');assert.deepEqual(rendered.map(x=>x.id),first.map(x=>x.id));}
  assert.equal(f.parses,initial,'stable rows must not re-sort');assert.equal(f.ages-initialAges,59*250);
  assert.equal(excludedReads,initialExcludedReads,'stable filter must not reread excluded rows');
});
test('filter switches and replacement rows invalidate without changing stable tie order',()=>{
  const f=fixture([row('op-2','pendiente'),row('bad-a','fallido'),row('op-10','parcial'),row('bad-b','observado'),row('op-3','ejecutando')]);
  const ids=()=>f.render().map(x=>x.id);assert.deepEqual(ids(),['op-10','op-3','op-2','bad-a','bad-b']);
  f.state.activityFilter='en-curso';assert.deepEqual(ids(),['op-3','op-2']);
  f.state.activityFilter='fallos';assert.deepEqual(ids(),['op-10','bad-a']);
  f.state.rows=Object.freeze(f.state.rows.map(x=>x.op_id==='op-2'?row('op-2','fallido','changed'):x));
  assert.deepEqual(ids(),['op-10','op-2','bad-a']);assert.equal(f.render()[1].reason,'changed');
  f.state.rows=Object.freeze([...f.state.rows,row('op-11','fallido')]);assert.deepEqual(ids(),['op-11','op-10','op-2','bad-a']);
  f.state.rows=Object.freeze([row('op-1','fallido')]);assert.deepEqual(ids(),['op-1']);
  f.state.rows=Object.freeze([]);assert.deepEqual(ids(),[]);
});