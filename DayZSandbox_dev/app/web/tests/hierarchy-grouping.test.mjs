import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import test from 'node:test';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const React = require('react');
const { renderToStaticMarkup } = require('react-dom/server');
const source = readFileSync(new URL('../src/panels/HierarchyPanel.tsx', import.meta.url), 'utf8');
const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX, esModuleInterop: true } }).outputText;
function fixture(state) {
  const exports = {};
  vm.runInNewContext(code, { exports, performance, require(name) {
    if(name === 'react') return React;
    if(name === 'react/jsx-runtime') return require(name);
    if(name === '../i18n') return {tr: s => s};
    if(name === '../icons') return {KindGlyph: () => null};
    if(name === '../store') return {useStudioStore: () => state};
    if(name === '../layout') return {};
    if(name === '../coedit') return {AI_FRESH_MS: 1000, formatAgo: String, useCoedit: () => ({aiTouched: {}})};
    throw Error('unexpected import ' + name);
  }});
  return renderToStaticMarkup(React.createElement(exports.HierarchyPanel));
}
const makeState=(entities,query='',selectedIds=[],caps={},cameras=[])=>({doc:{entities,cameras},catalog:{caps},selectedIds,hierarchyQuery:query,mode:'escena'});
const ids=html=>[...html.matchAll(/data-tree-id="([^"]+)"/g)].map(m=>m[1]);
const row=(id,kind,name,cls='Class')=>({id,kind,name,cls});
test('groups stay in canonical order, stable within kind; cameras and environment unchanged',()=>{
  const entities=[row('a1','actor','Alpha'),row('o1','objeto','First'),row('x','unknown','Unknown'),row('i1','infectado','Infected'),row('o2','objeto','Second'),row('z1','animal','Animal')];
  const html=fixture(makeState(entities,'',['o2'],{objeto:2},[{id:'cam',name:'Cam'}]));
  assert.deepEqual(ids(html),['ambiente','o1','o2','i1','z1','a1','cam']);
  assert.match(html,/class="full">2 \/ 2<\/b>/);
  assert.match(html,/data-tree-id="o2" aria-selected="true" tabindex="0"/);
  assert.doesNotMatch(html,/data-tree-id="x"/);
});
test('case-insensitive trimmed search matches name, class and ID; totals and roving selection unchanged',()=>{
  const entities=[row('one','objeto','CRATE'),row('two','animal','Animal','crate_class'),row('crate3','actor','Actor'),row('no','objeto','Other')];
  const html=fixture(makeState(entities,'  CrAtE  ',['no'],{objeto:2},[{id:'cam',name:'Cam'}]));
  assert.deepEqual(ids(html),['ambiente','one','two','crate3','cam']);
  assert.match(html,/class="full">2 \/ 2<\/b>/);
  assert.match(html,/data-tree-id="ambiente" aria-selected="false" tabindex="0"/);
});
test('empty scene retains empty CTA, environment row and cameras',()=>{
  const html=fixture(makeState([],'missing',[],{},[{id:'cam',name:'Cam'}]));
  assert.deepEqual(ids(html),['ambiente','cam']);
  assert.match(html,/class="empty"/);
  assert.match(html,/class="btn primary"/);
});
test('one grouping pass avoids repeated entity and match evaluation in actual panel rendering',()=>{
  let kindReads=0,nameReads=0;
  const kinds=['objeto','infectado','animal','actor'];
  const entities=Array.from({length:1000},(_,i)=>({id:'entity'+i,cls:'Class'+i,get kind(){kindReads++;return kinds[i%4]},get name(){nameReads++;return 'item'+i}}));
  const html=fixture(makeState(entities,'item4',['entity40'],{objeto:250},[{id:'cam',name:'Camera'}]));
  assert.equal((html.match(/data-entity-id=/g)||[]).length,111);
  assert.match(html,/data-tree-id="entity40" aria-selected="true" tabindex="0"/);
  // One kind dispatch per entity plus the visible glyph's access; allow a second
  // pass only on matching rows, not another full-array scan.
  assert.ok(kindReads <= 1000 + 2*111, 'kind getter reads: '+kindReads);
  assert.ok(nameReads <= 1000 + 111, 'name getter reads: '+nameReads);
});
