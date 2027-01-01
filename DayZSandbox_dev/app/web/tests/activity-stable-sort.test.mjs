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
  return {state,render,tick:v=>{tick=v},get parses(){return parses;},get ages(){return ages;},get sorted(){return memo[0].value;}};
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

test('replacement parses exactly once, keeps frozen duplicate-row order, and does not reparse stable rows',()=>{
  const input=Object.freeze([
    row('op-2','observado','dupe-a'),
    row('op-10','observado','ten'),
    row('bad-a','observado','invalid-a'),
    row('op-2','observado','dupe-b'),
    row('op-02','observado','leading-zero'),
    row('bad-b','observado','invalid-b'),
  ]);
  const before=input.map(x=>x.reason);
  const f=fixture(input);
  const first=f.render();
  assert.equal(f.parses,6);
  assert.deepEqual(first.map(x=>x.id),['op-10','op-2','op-2','op-02','bad-a','bad-b']);
  assert.deepEqual(first.map(x=>x.reason),['ten','dupe-a','dupe-b','leading-zero','invalid-a','invalid-b']);
  assert.deepEqual(input.map(x=>x.reason),before);
  const expected=[input[1],input[0],input[3],input[4],input[2],input[5]];
  assert.ok(expected.every((original,i)=>f.sorted[i]===original),"sort keeps exact row identities");
  const second=f.render();
  assert.deepEqual(second.map(x=>x.id),first.map(x=>x.id));
  assert.deepEqual(second.map(x=>x.reason),first.map(x=>x.reason));
  assert.equal(f.parses,6,'stable rows must not reparse');
});

test('replacement preserves Infinity tie order for long numeric IDs',()=>{
  const longA='op-'+'9'.repeat(400),longB='op-'+'8'.repeat(401);
  const input=Object.freeze([
    row('op-3','observado','three'),
    row(longA,'observado','long-a'),
    row('op-20','observado','twenty'),
    row(longB,'observado','long-b'),
    row('op-04','observado','four-leading'),
    row('op-4','observado','four'),
  ]);
  const f=fixture(input);
  const out=f.render();
  assert.equal(f.parses,6);
  assert.deepEqual(out.map(x=>x.id),[longA,longB,'op-20','op-04','op-4','op-3']);
  assert.deepEqual(out.map(x=>x.reason),['long-a','long-b','twenty','four-leading','four','three']);
});

test('replacement leaves n=0 and n=1 unchanged without parsing',()=>{
  const emptyInput=Object.freeze([]);
  const empty=fixture(emptyInput);
  assert.deepEqual(empty.render(),[]);
  assert.equal(empty.parses,0);
  const only=row('op-7','fallido','only');
  const oneInput=Object.freeze([only]);
  const one=fixture(oneInput);
  const out=one.render();
  assert.deepEqual(out.map(x=>x.id),['op-7']);
  assert.deepEqual(out.map(x=>x.reason),['only']);
  assert.equal(one.parses,0);
  assert.deepEqual(one.render().map(x=>x.id),['op-7']);
  assert.equal(one.parses,0);
});