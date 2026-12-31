import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import test from 'node:test';
const require = createRequire(import.meta.url);
const ts = require('typescript');
const source = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8');
const ast = ts.createSourceFile('App.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const app = ast.statements.find(n => ts.isFunctionDeclaration(n) && n.name?.text === 'App');
assert.ok(app?.body);
const summary = app.body.statements.find(n => ts.isVariableStatement(n) &&
  n.declarationList.declarations.some(d => ts.isObjectBindingPattern(d.name) &&
    d.name.elements.some(e => e.name.getText(ast) === 'activeOpsCount')));
assert.ok(summary, 'App must derive queue summary before its view returns');
const firstViewReturn = app.body.statements.find(n => ts.isIfStatement(n) &&
  n.expression.getText(ast).includes('st.view'));
assert.ok(firstViewReturn && summary.pos < firstViewReturn.pos, 'hook must be unconditional');
const code = ts.transpileModule('function derive(st,useMemo) {\n' + summary.getText(ast) +
  '\nreturn {activeOpsCount,failingRows,latestSceneApplyRow};\n}', {
    compilerOptions:{target:ts.ScriptTarget.ES2022}
  }).outputText;
const derive = new Function(code + '\nreturn derive;')();
const row = (op_id, verb, state) => Object.freeze({op_id, verb, state});
function expected(rows) {
  const activeOpsCount=rows.filter(r=>r.state==='pendiente'||r.state==='ejecutando').length;
  const failingRows=rows.filter(r=>r.state==='fallido'||r.state==='parcial').length;
  const lastReset=rows.reduce((i,r,j)=>r.verb==='scene.reset'?j:i,-1);
  const latestSceneApplyRow=rows.slice(lastReset+1).filter(r=>r.verb==null||r.verb==='scene.apply').pop()??null;
  return {activeOpsCount,failingRows,latestSceneApplyRow};
}
function fixture(rows) {
  let prevDeps, prevValue, runs=0;
  const st={rows};
  const useMemo=(fn,deps)=>{
    if(prevDeps && deps.length===prevDeps.length && deps.every((v,i)=>Object.is(v,prevDeps[i]))) return prevValue;
    prevDeps=deps.slice();runs++;return prevValue=fn();
  };
  return {st,run:()=>derive(st,useMemo),get runs(){return runs;}};
}
function check(actual,oracle) {
  assert.equal(actual.activeOpsCount,oracle.activeOpsCount);
  assert.equal(actual.failingRows,oracle.failingRows);
  assert.equal(actual.latestSceneApplyRow,oracle.latestSceneApplyRow);
}
test('scene resets and unfinished newest legacy rows retain exact old semantics',()=>{
  const early=row('same','scene.apply','observado');
  const late=row('same',undefined,'fallido');
  const cases=[[],[early],[early,row('r','scene.reset','observado')],[early,late],
    [early,row('r','scene.reset','pendiente'),row('o','other','parcial'),late],
    [early,row('r','scene.reset','fallido'),row('p',null,'ejecutando')]];
  for(const rows of cases) check(fixture(Object.freeze(rows)).run(),expected(rows));
});
test('memo suppresses scans on unrelated renders and recomputes when rows change',()=>{
  let reads=0;
  const a=Object.freeze({op_id:'op-1',get state(){reads++;return 'pendiente';}, get verb(){reads++;return null;}});
  const f=fixture(Object.freeze([a,row('op-2','scene.apply','fallido')]));
  check(f.run(),expected(f.st.rows));
  const initial=reads;
  for(let tick=0;tick<60;tick++) {f.st.tick=tick;f.run();}
  assert.equal(reads,initial);assert.equal(f.runs,1);
  f.st.rows=Object.freeze([row('op-1','scene.reset','observado'),row('op-2',null,'observado')]);
  check(f.run(),expected(f.st.rows));assert.equal(f.runs,2);
  f.st.rows=Object.freeze([]);check(f.run(),expected(f.st.rows));assert.equal(f.runs,3);
});
test('2,000 deterministic mixed queue sequences agree by exact row identity',()=>{
  let seed=144;
  const rand=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed;};
  const verbs=[null,undefined,'scene.apply','scene.reset','other',''];
  const states=['pendiente','ejecutando','fallido','parcial','observado','other'];
  for(let i=0;i<2000;i++){
    const rows=Object.freeze(Array.from({length:rand()%80},(_,j)=>row('op-'+(j%7),verbs[(rand()>>>8)%verbs.length],states[(rand()>>>12)%states.length])));
    check(fixture(rows).run(),expected(rows));
  }
});
