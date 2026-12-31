import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const source = readFileSync(new URL('../src/panels/HierarchyPanel.tsx', import.meta.url), 'utf8');
const transformed = ts.transpileModule(source, {compilerOptions:{module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX, esModuleInterop:true,target:ts.ScriptTarget.ES2022}}).outputText;
function fixture(entities, cameras, selectedIds=['ambiente'], hierarchyQuery='') {
  const state={doc:{entities,cameras},catalog:{caps:{}},selectedIds,hierarchyQuery,mode:'escena'};
  const refs=[];let hookIndex=0;let focused=null;let currentTree;
  const react={Fragment:Symbol('Fragment'),useRef:(v)=>{const i=hookIndex++;return refs[i]??(refs[i]={current:v});},useMemo:(fn,deps)=>{const i=hookIndex++;const prev=refs[i];if(prev&&prev.deps.length===deps.length&&deps.every((d,j)=>Object.is(d,prev.deps[j])))return prev.value;const value=fn();refs[i]={deps:[...deps],value};return value;}};
  const jsx=(type,props,key)=>({type,props,key});
  const mocks={react,'react/jsx-runtime':{jsx,jsxs:jsx},'../i18n':{tr:x=>x},'../icons':{KindGlyph:()=>null},'../store':{useStudioStore:()=>state,setState:v=>Object.assign(state,v),getDockviewApi:()=>null},'../layout':{openOrFocusPanel(){}},'../coedit':{AI_FRESH_MS:1000,formatAgo:()=>'',useCoedit:()=>({aiTouched:{}})}};
  const module={exports:{}};
  const context={module,exports:module.exports,require:n=>{assert.ok(n in mocks,n);return mocks[n];},performance:{now:()=>0},CSS:{escape:x=>x},window:{}};
  vm.runInNewContext(transformed,context);
  function collect(node,predicate,out=[]){if(Array.isArray(node)){for(const n of node)collect(n,predicate,out);}else if(node&&typeof node==='object'){if(predicate(node))out.push(node);collect(node.props?.children,predicate,out);}return out;}
  function render(){hookIndex=0;const top=module.exports.HierarchyPanel();currentTree=collect(top,n=>n.props?.role==='tree')[0];currentTree.props.ref.current={querySelector:s=>{const hit=rows().find(n=>s===`[data-tree-id="${n.props['data-tree-id']}"]`);return hit?{focus:()=>{focused=hit.props['data-tree-id'];}}:null;}};return currentTree;}
  function rows(){return collect(currentTree,n=>n.props?.role==='treeitem');}
  function arrow(key){let p=0;currentTree.props.onKeyDown({key,preventDefault:()=>p++,stopPropagation:()=>p++});assert.equal(p,2);return Array.from(state.selectedIds);}
  function tabIds(){return rows().filter(n=>n.props.tabIndex===0).map(n=>n.props['data-tree-id']||n.props['data-cam-id']);}
  render();return {state,render,rows,arrow,tabIds,get focused(){return focused;}};
}
const entity=(id,kind='objeto')=>({id,kind,name:id,cls:id});
const cam=id=>({id,name:id});
test('camera-only scene: down reaches camera, up returns to Ambiente',()=>{const f=fixture([], [cam('cam1')]);assert.deepEqual(f.arrow('ArrowDown'),['cam1']);assert.equal(f.focused,'cam1');f.render();assert.deepEqual(f.tabIds(),['cam1']);assert.deepEqual(f.arrow('ArrowUp'),['ambiente']);});
test('selected camera is the sole roving tab stop and can reach the preceding camera',()=>{const f=fixture([], [cam('cam1'),cam('cam2')],['cam2']);assert.deepEqual(f.tabIds(),['cam2']);assert.deepEqual(f.arrow('ArrowUp'),['cam1']);assert.equal(f.focused,'cam1');});
test('visible entity order transitions into cameras even when other entities are filtered',()=>{const f=fixture([entity('hidden'),entity('visible','actor')],[cam('cam1')],['visible'],'visible');assert.deepEqual(f.arrow('ArrowDown'),['cam1']);f.render();assert.deepEqual(f.arrow('ArrowUp'),['visible']);});
test('camera retains the existing mouse selector and selection',()=>{const f=fixture([entity('x')],[cam('cam1')]);const row=f.rows().find(n=>n.props['data-cam-id']==='cam1');assert.ok(row);row.props.onClick({});assert.deepEqual(Array.from(f.state.selectedIds),['cam1']);f.render();assert.deepEqual(f.tabIds(),['cam1']);});
test('without cameras entity navigation, filtering and boundary remain unchanged',()=>{const f=fixture([entity('hidden'),entity('show')],[],['ambiente'],'show');assert.deepEqual(f.arrow('ArrowDown'),['show']);f.render();assert.deepEqual(f.arrow('ArrowDown'),['show']);assert.equal(f.focused,'show');});
test('entity Shift range stays within visible entities and omits cameras',()=>{const f=fixture([entity('a'),entity('b'),entity('c')],[cam('camera')]);f.rows().find(n=>n.props['data-tree-id']==='a').props.onClick({});f.render();f.rows().find(n=>n.props['data-tree-id']==='c').props.onClick({shiftKey:true});assert.deepEqual(Array.from(f.state.selectedIds),['a','b','c']);});
test('Ctrl entity toggle retains existing selection semantics',()=>{const f=fixture([entity('a'),entity('b')],[cam('camera')]);f.rows().find(n=>n.props['data-tree-id']==='a').props.onClick({});f.render();f.rows().find(n=>n.props['data-tree-id']==='b').props.onClick({ctrlKey:true});assert.deepEqual(Array.from(f.state.selectedIds),['a','b']);f.render();f.rows().find(n=>n.props['data-tree-id']==='a').props.onClick({ctrlKey:true});assert.deepEqual(Array.from(f.state.selectedIds),['b']);});
test('last camera is the lower boundary and selection remains stable',()=>{const f=fixture([entity('a')],[cam('cam1'),cam('cam2')],['cam2']);assert.deepEqual(f.arrow('ArrowDown'),['cam2']);assert.equal(f.focused,'cam2');f.render();assert.deepEqual(f.arrow('ArrowUp'),['cam1']);});
test('after a camera click, Shift-clicking an entity does not create a camera range',()=>{const f=fixture([entity('a'),entity('b')],[cam('cam1')]);f.rows().find(n=>n.props['data-cam-id']==='cam1').props.onClick({});f.render();f.rows().find(n=>n.props['data-tree-id']==='b').props.onClick({shiftKey:true});assert.deepEqual(Array.from(f.state.selectedIds),['b']);});
test('camera then Ctrl-click entity: roving stop and arrows follow the entity just clicked',()=>{const f=fixture([entity('a'),entity('b')],[cam('cam1')]);f.rows().find(n=>n.props['data-cam-id']==='cam1').props.onClick({});f.render();f.rows().find(n=>n.props['data-tree-id']==='a').props.onClick({ctrlKey:true});assert.deepEqual(Array.from(f.state.selectedIds),['cam1','a']);f.render();assert.deepEqual(f.tabIds(),['a']);assert.deepEqual(f.arrow('ArrowDown'),['b']);assert.equal(f.focused,'b');});
test('Ctrl-deselecting the last clicked row falls back to the first selected row in tree order',()=>{const f=fixture([entity('a'),entity('b')],[cam('cam1')]);f.rows().find(n=>n.props['data-cam-id']==='cam1').props.onClick({});f.render();f.rows().find(n=>n.props['data-tree-id']==='b').props.onClick({ctrlKey:true});f.render();f.rows().find(n=>n.props['data-tree-id']==='a').props.onClick({ctrlKey:true});f.render();f.rows().find(n=>n.props['data-tree-id']==='a').props.onClick({ctrlKey:true});assert.deepEqual(Array.from(f.state.selectedIds),['cam1','b']);f.render();assert.deepEqual(f.tabIds(),['b']);});
test('filter and Shift range cross kinds in canonical visible order, not original doc order',()=>{
  const f=fixture([entity('showActor','actor'),entity('showObject'),entity('hidden','animal'),entity('showInfected','infectado'),entity('showObject2')],[cam('camera')],['ambiente'],'show');
  const pick=(id)=>f.rows().find(n=>n.props['data-tree-id']===id);
  pick('showObject').props.onClick({});f.render();
  pick('showActor').props.onClick({shiftKey:true});
  assert.deepEqual(Array.from(f.state.selectedIds),['showObject','showObject2','showInfected','showActor']);
  f.render();assert.deepEqual(f.arrow('ArrowDown'),['showObject2']);
});
