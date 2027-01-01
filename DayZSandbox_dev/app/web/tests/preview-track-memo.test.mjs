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
const {Timeline:TimelineTree}=loadModule({...React,useState:initial=>[initial,()=>{}],useEffect:()=>{},useMemo:factory=>factory()});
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

const createHookTimeline = () => {
  const hooks = [];
  let hook = 0;
  const react = {
    ...React,
    useState(initial) {
      const i = hook++;
      if (!(i in hooks)) hooks[i] = typeof initial === 'function' ? initial() : initial;
      return [hooks[i], (next) => {
        hooks[i] = typeof next === 'function' ? next(hooks[i]) : next;
      }];
    },
    useMemo(factory, deps) {
      const i = hook++;
      const cached = hooks[i];
      if (!cached || cached.deps.length !== deps.length || deps.some((dep, j) => !Object.is(dep, cached.deps[j]))) {
        hooks[i] = { deps: [...deps], value: factory() };
      }
      return hooks[i].value;
    },
    useEffect() { hook++; },
  };
  const { Timeline: HarnessTimeline, ActorTrack: HarnessActorTrack } = loadModule(react);
  const render = (props) => {
    hook = 0;
    return HarnessTimeline(props);
  };
  render.ActorTrack = HarnessActorTrack;
  return render;
};

const collectActorTracks = (node, ActorTrackType, out = []) => {
  if (Array.isArray(node)) {
    for (const child of node) collectActorTracks(child, ActorTrackType, out);
  } else if (React.isValidElement(node)) {
    if (node.type === ActorTrackType) out.push(node.props.actor);
    collectActorTracks(node.props.children, ActorTrackType, out);
  }
  return out;
};

const findRangeInput = (node) => {
  if (Array.isArray(node)) {
    for (const child of node) {
      const found = findRangeInput(child);
      if (found) return found;
    }
  } else if (React.isValidElement(node)) {
    if (node.type === 'input' && node.props.type === 'range') return node;
    const found = findRangeInput(node.props.children);
    if (found) return found;
  }
  return undefined;
};

test('Timeline dependency harness avoids kind scans across 200 same-array cursor renders', () => {
  for (const size of [100, 1000, 2000]) {
    let reads = 0;
    const entities = Array.from({ length: size }, (_, i) => ({
      id: `actor-${i}`,
      name: `Actor ${i}`,
      behaviour: 'HOLD',
      marks: [],
      gestures: [],
      get kind() { reads++; return 'actor'; },
    }));
    const doc = { entities, ambiente: { hora: 12, nubes: 0, niebla: 0, lluvia: 0 } };
    const props = { camera: { name: 'Cam', keys: [{ t: 0 }, { t: 10 }] }, doc, blocked: false };
    const render = createHookTimeline();
    let tree = render(props);
    assert.equal(reads, size);
    let output = collectActorTracks(tree, render.ActorTrack);
    assert.equal(output.length, size);
    assert.strictEqual(output[0], entities[0]);
    assert.strictEqual(output[size - 1], entities[size - 1]);
    reads = 0;
    for (let i = 0; i < 200; i++) {
      const range = findRangeInput(tree);
      assert.ok(range);
      range.props.onChange({ target: { valueAsNumber: (i % 10) + 0.25 } });
      tree = render(props);
    }
    assert.equal(reads, 0, `${size} entities were scanned on cursor-only rerenders`);
    output = collectActorTracks(tree, render.ActorTrack);
    assert.equal(output.length, size);
    for (let i = 0; i < size; i++) assert.strictEqual(output[i], entities[i]);
  }
});

test('Timeline dependency harness invalidates on a new entities array and preserves actor output', () => {
  let reads = 0;
  const makeActor = (id, name) => ({
    id,
    name,
    behaviour: 'HOLD',
    marks: [],
    gestures: [],
    get kind() { reads++; return 'actor'; },
  });
  const makeAmbient = (id) => ({ id, get kind() { reads++; return 'ambiente'; } });
  const a = makeActor('a', 'Actor A');
  const b = makeActor('b', 'Actor B');
  const env = makeAmbient('env');
  let entities = [a, env, b];
  const camera = { name: 'Cam', keys: [{ t: 0 }, { t: 10 }] };
  const doc = { entities, ambiente: { hora: 12, nubes: 0, niebla: 0, lluvia: 0 } };
  const render = createHookTimeline();
  let tree = render({ camera, doc, blocked: false });
  assert.equal(reads, 3);
  let output = collectActorTracks(tree, render.ActorTrack);
  assert.equal(output.length, 2);
  assert.strictEqual(output[0], a);
  assert.strictEqual(output[1], b);
  reads = 0;
  tree = render({ camera, doc: { ...doc, ambiente: { hora: 13, nubes: 1, niebla: 2, lluvia: 3 } }, blocked: false });
  assert.equal(reads, 0);
  output = collectActorTracks(tree, render.ActorTrack);
  assert.strictEqual(output[0], a);
  assert.strictEqual(output[1], b);
  const changedA = makeActor('a', 'Actor A changed');
  const c = makeActor('c', 'Actor C');
  const env2 = makeAmbient('env2');
  entities = [c, env2, changedA];
  reads = 0;
  tree = render({ camera, doc: { ...doc, entities }, blocked: false });
  assert.equal(reads, 3);
  output = collectActorTracks(tree, render.ActorTrack);
  assert.equal(output.length, 2);
  assert.strictEqual(output[0], c);
  assert.strictEqual(output[1], changedA);
  assert.notStrictEqual(output[1], a);
  reads = 0;
  const range = findRangeInput(tree);
  assert.ok(range);
  range.props.onChange({ target: { valueAsNumber: 2.5 } });
  tree = render({ camera, doc: { ...doc, entities }, blocked: false });
  assert.equal(reads, 0);
  output = collectActorTracks(tree, render.ActorTrack);
  assert.strictEqual(output[0], c);
  assert.strictEqual(output[1], changedA);
});

const collectActorLabels = (node, out = []) => {
  if (Array.isArray(node)) {
    for (const child of node) collectActorLabels(child, out);
  } else if (React.isValidElement(node)) {
    if (node.type === 'div' && node.props.className === 'preview-labels') {
      const gather = (child) => {
        if (Array.isArray(child)) {
          for (const item of child) gather(item);
        } else if (React.isValidElement(child)) {
          if (child.type === 'div' && typeof child.props.title === 'string') out.push(child);
          gather(child.props.children);
        }
      };
      gather(node.props.children);
      return out;
    }
    collectActorLabels(node.props.children, out);
  }
  return out;
};

const collectActorTrackElements = (node, ActorTrackType, out = []) => {
  if (Array.isArray(node)) {
    for (const child of node) collectActorTrackElements(child, ActorTrackType, out);
  } else if (React.isValidElement(node)) {
    if (node.type === ActorTrackType) out.push(node);
    collectActorTrackElements(node.props.children, ActorTrackType, out);
  }
  return out;
};

const findButtonByLabel = (node, name) => {
  if (Array.isArray(node)) {
    for (const child of node) {
      const found = findButtonByLabel(child, name);
      if (found) return found;
    }
  } else if (React.isValidElement(node)) {
    if (node.type === 'button' && (node.props['aria-label'] === name || node.props.children === name)) return node;
    const found = findButtonByLabel(node.props.children, name);
    if (found) return found;
  }
  return undefined;
};

const trackedActor = (id, name, behaviour, marks, gestures) => {
  const reads = { id: 0, kind: 0, name: 0, behaviour: 0, marks: 0, gestures: 0 };
  const actor = {
    get id() { reads.id++; return id; },
    get kind() { reads.kind++; return 'actor'; },
    get name() { reads.name++; return name; },
    get behaviour() { reads.behaviour++; return behaviour; },
    get marks() { reads.marks++; return marks; },
    get gestures() { reads.gestures++; return gestures; },
  };
  return { actor, reads };
};

const resetReads = (...states) => {
  for (const { reads } of states) {
    for (const key of Object.keys(reads)) reads[key] = 0;
  }
};

const assertNoActorReads = (states, message) => {
  for (const { reads } of states) {
    assert.deepEqual(reads, { id: 0, kind: 0, name: 0, behaviour: 0, marks: 0, gestures: 0 }, message);
  }
};

test('Timeline reuses actor label and track element arrays on cursor-only renders', () => {
  const a = trackedActor('a', 'Ana', 'LOOP', [{ x: 2.8, z: 0 }, { x: 5.6, z: 0 }], [{ emote: 'Wave', at: 1 }]);
  const b = trackedActor('b', 'Beto', 'HOLD', [], []);
  const doc = { entities: [a.actor, b.actor], ambiente: { hora: 12, nubes: 0, niebla: 0, lluvia: 0 } };
  const props = { camera: { name: 'Cam', keys: [{ t: 0 }, { t: 10 }] }, doc, blocked: false };
  const render = createHookTimeline();
  let tree = render(props);
  for (const state of [a, b]) {
    for (const field of ['kind', 'id', 'name', 'behaviour', 'marks', 'gestures']) {
      assert.ok(state.reads[field] > 0, `initial render should read ${field}`);
    }
  }
  const labels = collectActorLabels(tree);
  const tracks = collectActorTrackElements(tree, render.ActorTrack);
  assert.equal(labels.length, 2);
  assert.equal(tracks.length, 2);
  assert.deepEqual(labels.map((element) => element.key), ['a', 'b']);
  assert.deepEqual(tracks.map((element) => element.key), ['a', 'b']);
  assert.strictEqual(tracks[0].props.actor, a.actor);
  assert.strictEqual(tracks[1].props.actor, b.actor);
  assert.equal(tracks[0].props.span, 11);
  assert.equal(tracks[1].props.span, 11);
  const html = renderToStaticMarkup(tree);
  assert.ok(html.includes('title="Repetir recorrido · 2 marcas · 1 gesto"'));
  assert.ok(html.includes('>Ana<small>Repetir recorrido · 2 marcas · 1 gesto</small>'));
  assert.ok(html.includes('>Beto<small>Quieto · 0 marcas · 0 gestos</small>'));
  assert.ok(html.includes('aria-label="Ana"'));
  assert.ok(html.includes('Wave'));
  assert.ok(html.includes('>Previsualizar<'));
  resetReads(a, b);
  for (let i = 0; i < 4; i++) {
    const range = findRangeInput(tree);
    assert.ok(range);
    const value = 1.25 + i;
    range.props.onChange({ target: { valueAsNumber: value } });
    tree = render(props);
    assert.equal(findRangeInput(tree).props.value, value);
    assertNoActorReads([a, b], 'cursor-only render read actor fields');
    const nextLabels = collectActorLabels(tree);
    const nextTracks = collectActorTrackElements(tree, render.ActorTrack);
    assert.equal(nextLabels.length, 2);
    assert.equal(nextTracks.length, 2);
    for (let j = 0; j < 2; j++) {
      assert.strictEqual(nextLabels[j], labels[j]);
      assert.strictEqual(nextTracks[j], tracks[j]);
    }
  }
});

test('Timeline invalidates labels and tracks on entities replacement and tracks on span change', () => {
  const a = trackedActor('a', 'Ana', 'LOOP', [{ x: 2.8, z: 0 }, { x: 5.6, z: 0 }], [{ emote: 'Wave', at: 1 }]);
  const b = trackedActor('b', 'Beto', 'HOLD', [], []);
  const camera = { name: 'Cam', keys: [{ t: 0 }, { t: 10 }] };
  const doc = { entities: [a.actor, b.actor], ambiente: { hora: 12, nubes: 0, niebla: 0, lluvia: 0 } };
  const render = createHookTimeline();
  let tree = render({ camera, doc, blocked: false });
  const oldLabels = collectActorLabels(tree);
  const oldTracks = collectActorTrackElements(tree, render.ActorTrack);
  resetReads(a, b);
  const a2 = trackedActor('a', 'Ana nueva', 'LOOP', [{ x: 2.8, z: 0 }, { x: 5.6, z: 0 }], [{ emote: 'Clap', at: 1 }, { emote: 'Bow', at: 2 }]);
  const changedDoc = { ...doc, entities: [a2.actor, b.actor] };
  tree = render({ camera, doc: changedDoc, blocked: false });
  for (const state of [a2, b]) {
    for (const field of ['kind', 'id', 'name', 'behaviour', 'marks', 'gestures']) {
      assert.ok(state.reads[field] > 0, `replacement render should read ${field}`);
    }
  }
  const newLabels = collectActorLabels(tree);
  const newTracks = collectActorTrackElements(tree, render.ActorTrack);
  assert.equal(newLabels.length, 2);
  assert.equal(newTracks.length, 2);
  for (let i = 0; i < 2; i++) {
    assert.notStrictEqual(newLabels[i], oldLabels[i]);
    assert.notStrictEqual(newTracks[i], oldTracks[i]);
  }
  assert.deepEqual(newLabels.map((element) => element.key), ['a', 'b']);
  assert.deepEqual(newTracks.map((element) => element.key), ['a', 'b']);
  assert.strictEqual(newTracks[0].props.actor, a2.actor);
  assert.strictEqual(newTracks[1].props.actor, b.actor);
  const changedHtml = renderToStaticMarkup(tree);
  assert.ok(changedHtml.includes('title="Repetir recorrido · 2 marcas · 2 gestos"'));
  assert.ok(changedHtml.includes('>Ana nueva<small>Repetir recorrido · 2 marcas · 2 gestos</small>'));
  assert.ok(changedHtml.includes('Clap'));
  assert.ok(changedHtml.includes('Bow'));
  assert.equal(changedHtml.includes('Wave'), false);
  resetReads(a2, b);
  const nextCamera = { name: 'Cam', keys: [{ t: 0 }, { t: 20 }] };
  tree = render({ camera: nextCamera, doc: changedDoc, blocked: false });
  const spannedLabels = collectActorLabels(tree);
  const spannedTracks = collectActorTrackElements(tree, render.ActorTrack);
  assert.equal(spannedLabels.length, 2);
  assert.equal(spannedTracks.length, 2);
  for (let i = 0; i < 2; i++) {
    assert.strictEqual(spannedLabels[i], newLabels[i]);
    assert.notStrictEqual(spannedTracks[i], newTracks[i]);
    assert.equal(spannedTracks[i].props.span, 21);
    assert.strictEqual(spannedTracks[i].props.actor, i ? b.actor : a2.actor);
  }
  assert.deepEqual(spannedLabels.map((element) => element.key), ['a', 'b']);
  assert.deepEqual(spannedTracks.map((element) => element.key), ['a', 'b']);
  for (const state of [a2, b]) {
    assert.ok(state.reads.id > 0, 'new span should recreate track elements');
    assert.equal(state.reads.kind, 0);
    assert.equal(state.reads.name, 0);
    assert.equal(state.reads.behaviour, 0);
    assert.equal(state.reads.marks, 0);
    assert.equal(state.reads.gestures, 0);
  }
});

test('Timeline keeps empty actor lists and live cursor and transport controls working', () => {
  const doc = { entities: [], ambiente: { hora: 12, nubes: 0, niebla: 0, lluvia: 0 } };
  const camera = { name: 'Cam', keys: [{ t: 0 }, { t: 5 }, { t: 10 }] };
  const render = createHookTimeline();
  let tree = render({ camera, doc, blocked: false });
  assert.equal(collectActorLabels(tree).length, 0);
  assert.equal(collectActorTrackElements(tree, render.ActorTrack).length, 0);
  assert.equal(findRangeInput(tree).props.value, 0);
  assert.equal(findButtonByLabel(tree, 'Clave anterior').props.disabled, true);
  assert.equal(findButtonByLabel(tree, 'Clave siguiente').props.disabled, false);
  assert.equal(findButtonByLabel(tree, 'Previsualizar').props.disabled, false);
  findRangeInput(tree).props.onChange({ target: { valueAsNumber: 2.5 } });
  tree = render({ camera, doc, blocked: false });
  assert.equal(findRangeInput(tree).props.value, 2.5);
  assert.equal(findButtonByLabel(tree, 'Clave anterior').props.disabled, false);
  assert.equal(findButtonByLabel(tree, 'Clave siguiente').props.disabled, false);
  findButtonByLabel(tree, 'Clave siguiente').props.onClick();
  tree = render({ camera, doc, blocked: false });
  assert.equal(findRangeInput(tree).props.value, 5);
  assert.equal(findButtonByLabel(tree, 'Clave anterior').props.disabled, false);
  assert.equal(findButtonByLabel(tree, 'Clave siguiente').props.disabled, false);
  findButtonByLabel(tree, 'Ir al final').props.onClick();
  tree = render({ camera, doc, blocked: false });
  assert.equal(findRangeInput(tree).props.value, 10);
  assert.equal(findButtonByLabel(tree, 'Clave siguiente').props.disabled, true);
  assert.equal(collectActorLabels(tree).length, 0);
  assert.equal(collectActorTrackElements(tree, render.ActorTrack).length, 0);
});
