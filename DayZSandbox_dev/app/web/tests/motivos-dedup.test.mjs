import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';
import test from 'node:test';
const require=createRequire(import.meta.url),ts=require('typescript');
const read=name=>readFileSync(new URL('../src/'+name,import.meta.url),'utf8');
const getFns=(source,names)=>{
  const ast=ts.createSourceFile('source.tsx',source,ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
  const nodes=ast.statements.filter(n=>ts.isFunctionDeclaration(n)&&names.includes(n.name?.text));
  assert.equal(nodes.length,names.length);
  return nodes.map(n=>n.getText(ast).replace(/^export /,'')).join('\n');
};
const transpile=s=>ts.transpileModule(s,{compilerOptions:{target:ts.ScriptTarget.ES2022}}).outputText;
const dict=new Function(transpile(read('en.ts').replace(/^export /gm,''))+'\nreturn EN;')();
const translate=lang=>new Function('LANG','EN',transpile(getFns(read('i18n.ts'),['fill','tr']))+'\nreturn tr;')(lang,dict);
const getFormat=lang=>new Function('tr',transpile(getFns(read('panels/TakesPanel.tsx'),['motivoTexto','motivosTexto']))+
  '\nreturn {motivoTexto,motivosTexto};')(translate(lang));
function original(motivos,format){
  if(!motivos||motivos.length===0)return '';
  const seen=[];
  for(const m of motivos){const text=format(m);if(!seen.includes(text))seen.push(text);}
  return seen.join(' · ');
}
for(const lang of ['es','en']){
  test(lang+': exact first formatted occurrence, separator, and no mutation',()=>{
    const f=getFormat(lang);
    const cases=[undefined,[],[{tipo:'conteo',actor:'a',detalle:'falta'}],
      [{tipo:'conteo',actor:'a',detalle:'sobra'},{tipo:'conteo',actor:'a',detalle:'unrecognized'},
       {tipo:'marca',actor:'b',distancia_m:1.234},{tipo:'marca',actor:'b',distancia_m:1.231},
       {tipo:'vestuario',actor:'c'},{tipo:'vestuario',actor:'c'}],
      Array.from({length:2000},(_,i)=>({tipo:'marca',actor:'actor'+i,distancia_m:1.25})),
      Array.from({length:2000},(_,i)=>({tipo:'marca',actor:'actor'+(i%5),distancia_m:1.25})),
      Array.from({length:2000},(_,i)=>({tipo:'marca',actor:'actor'+(i<8?i:i%30),distancia_m:1.25}))];
    for(const entries of cases){
      const a=entries&&Object.freeze(entries.map(x=>Object.freeze({...x})));
      const snapshot=JSON.stringify(a);
      assert.equal(f.motivosTexto(a),original(a,f.motivoTexto));
      assert.equal(JSON.stringify(a),snapshot);
    }
  });
  test(lang+': 2,000 deterministic reason mixes match the original',()=>{
    const f=getFormat(lang);let seed=146;
    const random=()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed};
    const kinds=['conteo','personaje','vestuario','marca','lectura','muerto','otro'];
    for(let i=0;i<2000;i++){
      const a=Array.from({length:random()%80},(_,j)=>({tipo:kinds[(random()>>>8)%kinds.length],actor:'actor'+(random()%15),detalle:random()%2?'falta':'sobra',distancia_m:random()%17}));
      assert.equal(f.motivosTexto(a),original(a,f.motivoTexto));
    }
  });
}

for(const lang of ['es','en']){
  test(lang+': muerto translates with and without actor and keeps mixed dedup',()=>{
    const f=getFormat(lang);
    const withActor=lang==='es'?'actor-fixture: muerto':'actor-fixture: dead';
    const withoutActor=lang==='es'?'muerto':'dead';
    const otherActor=lang==='es'?'otro: muerto':'otro: dead';
    assert.equal(f.motivoTexto({tipo:'muerto',actor:'actor-fixture'}),withActor);
    assert.equal(f.motivoTexto({tipo:'muerto'}),withoutActor);
    assert.equal(f.motivoTexto({tipo:'desconocido',actor:'actor-fixture'}),'actor-fixture: desconocido');
    assert.equal(f.motivoTexto({tipo:'desconocido'}),'desconocido');
    const mixed=[
      {tipo:'muerto',actor:'actor-fixture'},
      {tipo:'muerto',actor:'actor-fixture'},
      {tipo:'muerto'},
      {tipo:'muerto',actor:'otro'},
      {tipo:'muerto'},
      {tipo:'muerto',actor:'otro'}
    ];
    assert.equal(f.motivosTexto(mixed),[withActor,withoutActor,otherActor].join(' · '));
  });
}
